"""多轮对话的单轮运行器。

对话复用 ``WorkStore`` 作为唯一工作项存储、``ApprovalBook`` 作为唯一审批
存储，以及 LangGraph checkpointer 作为唯一会话历史存储。每轮用户消息对应
一个工作项，``thread_id`` 在轮次之间共享；本模块不创建第二套聊天状态。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from langchain_core.messages import AIMessage, HumanMessage
from spawn_join_agent_deepagents import PendingInterrupt, pending_interrupts

from .approvals import ApprovalBook, ApprovalRecord, pause_for_approval
from .errors import HostConfigError
from .host import HostSession
from .work.models import WorkStatus
from .work.store import WorkStore

_SUMMARY_LIMIT = 200


@dataclass(frozen=True, slots=True)
class ChatTurnResult:
    """一轮对话的持久化结果。

    ``status`` 只会是 ``completed``、``waiting_approval`` 或 ``failed``；
    ``approval`` 仅在暂停时存在；``output`` 是最终摘要或已流式输出的文本；
    ``sink_error`` 记录显示回调自身的异常，不影响已消费的图运行。
    """

    work_item_id: str
    thread_id: str
    turn_index: int
    status: WorkStatus
    output: str
    approval: ApprovalRecord | None = None
    failure_category: str | None = None
    sink_error: str | None = None


def _require_non_empty(label: str, value: object) -> None:
    """拒绝非字符串或空白输入，抛出稳定、可断言的错误。"""

    if not isinstance(value, str) or not value.strip():
        raise HostConfigError(f"{label}: must be a non-empty string")


def next_turn_index(store: WorkStore, thread_id: str) -> int:
    """返回该 thread 下一轮的 1-based 序号。

    序号只用于构造 ``chat:<thread>:<turn>`` 幂等键；它从已持久化的工作项
    推导，因此重启后继续追加轮次不会复用键。
    """

    _require_non_empty("thread_id", thread_id)
    prefix = f"chat:{thread_id}:"
    highest = 0
    for item in store.list_all():
        if item.thread_id != thread_id or not item.idempotency_key.startswith(prefix):
            continue
        suffix = item.idempotency_key[len(prefix) :]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return highest + 1


def _assistant_text(update: object) -> str:
    """从一次 ``stream_mode="updates"`` 片段中提取 assistant 文本。"""

    if not isinstance(update, Mapping):
        return ""
    parts: list[str] = []
    for value in cast("Mapping[str, object]", update).values():
        if not isinstance(value, Mapping):
            continue
        messages = cast("Mapping[str, object]", value).get("messages")
        if not isinstance(messages, Sequence) or isinstance(messages, (str, bytes)):
            continue
        for message in cast("Sequence[object]", messages):
            if isinstance(message, AIMessage) and isinstance(message.content, str):
                parts.append(message.content)
    return "".join(parts)


class _StreamState:
    """流式过程中需要跨异常保留的可变状态。"""

    def __init__(self) -> None:
        self.pending: PendingInterrupt | None = None
        self.streamed: list[str] = []
        self.sink_error: str | None = None


def _validated_turn_index(value: object) -> int:
    """把运行时输入收窄为从 1 开始的 int，拒绝 bool/float/字符串。"""

    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise HostConfigError("turn_index: must be a positive integer")
    return value


async def _stream_chat_updates(
    graph: Any,
    graph_config: dict[str, Any],
    message: str,
    on_text: Callable[[str], None] | None,
    state: _StreamState,
) -> None:
    """消费一次图更新流；部分文本和回调错误保留在 ``state`` 中。"""

    async for update in graph.astream(
        {"messages": [HumanMessage(content=message)]},
        graph_config,
        stream_mode="updates",
        version="v1",
    ):
        text = _assistant_text(update)
        if text:
            state.streamed.append(text)
            if on_text is not None:
                try:
                    on_text(text)
                except Exception as exc:
                    if state.sink_error is None:
                        state.sink_error = type(exc).__name__
        found = pending_interrupts(update)
        if found:
            state.pending = found[0]


async def run_chat_turn(
    session: HostSession,
    store: WorkStore,
    book: ApprovalBook,
    *,
    thread_id: str,
    message: str,
    turn_index: int | None = None,
    on_text: Callable[[str], None] | None = None,
) -> ChatTurnResult:
    """执行一轮用户消息并持久化完成、暂停或失败。

    每次调用先以 ``chat:<thread>:<turn>`` 幂等键接收一个工作项，再流式
    驱动共享 thread 的图。中断时通过 ``pause_for_approval`` 持久化审批并
    返回暂停结果；成功时持久化最后一条 assistant 摘要；异常时持久化
    ``failure_category=异常类型名``。图异常不会创建第二套状态或丢弃工作项。
    """

    _require_non_empty("thread_id", thread_id)
    _require_non_empty("message", message)
    if turn_index is None:
        turn_index = next_turn_index(store, thread_id)
    else:
        turn_index = _validated_turn_index(turn_index)

    idempotency_key = f"chat:{thread_id}:{turn_index}"
    item = store.accept(message, idempotency_key=idempotency_key, thread_id=thread_id)
    store.mark(item.id, WorkStatus.RUNNING, increment_attempt=True)

    graph: Any = session.assembly.graph
    graph_config: dict[str, Any] = {"configurable": {"thread_id": thread_id}}
    stream = _StreamState()
    try:
        await _stream_chat_updates(graph, graph_config, message, on_text, stream)

        if stream.pending is not None:
            record = pause_for_approval(
                store,
                book,
                work_item_id=item.id,
                thread_id=thread_id,
                interrupt=stream.pending,
            )
            return ChatTurnResult(
                work_item_id=item.id,
                thread_id=thread_id,
                turn_index=turn_index,
                status=WorkStatus.WAITING_APPROVAL,
                output="".join(stream.streamed),
                approval=record,
                sink_error=stream.sink_error,
            )

        state: Any = await graph.aget_state(graph_config)
        messages: Any = state.values.get("messages") or []
        summary = str(messages[-1].content)[:_SUMMARY_LIMIT] if messages else ""
        completed = store.mark(
            item.id,
            WorkStatus.COMPLETED,
            result_summary=summary or "completed",
        )
        return ChatTurnResult(
            work_item_id=completed.id,
            thread_id=thread_id,
            turn_index=turn_index,
            status=WorkStatus.COMPLETED,
            output=summary or "".join(stream.streamed),
            sink_error=stream.sink_error,
        )
    except asyncio.CancelledError:
        store.mark(item.id, WorkStatus.QUEUED)
        raise
    except Exception as exc:
        failed = store.mark(
            item.id,
            WorkStatus.FAILED,
            failure_category=type(exc).__name__,
        )
        return ChatTurnResult(
            work_item_id=failed.id,
            thread_id=thread_id,
            turn_index=turn_index,
            status=WorkStatus.FAILED,
            output="".join(stream.streamed),
            failure_category=failed.failure_category,
            sink_error=stream.sink_error,
        )
