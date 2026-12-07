"""多轮对话运行器的离线测试：工作项、流式输出、审批与失败。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from langchain_core.tools import BaseTool
from spawn_join_agent_deepagents import ModelBindings
from spawn_join_personal_agent import (
    AppConfig,
    ApprovalBook,
    HostConfigError,
    HostSession,
    WorkStatus,
    WorkStore,
)
from spawn_join_personal_agent.chat import next_turn_index, run_chat_turn
from spawn_join_personal_agent.host import open_host_session


def _write_call() -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "write_file",
                "args": {"file_path": "/notes.txt", "content": "note"},
                "id": "call-write-1",
                "type": "tool_call",
            }
        ],
    )


def _models(
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    responses: list[AIMessage],
) -> ModelBindings:
    return make_models(make_sequence_model(responses))


class _ExplodingModel(BaseChatModel):
    """在生成阶段抛出稳定异常的模型。"""

    @property
    def _llm_type(self) -> str:
        return "spawn-join-host-exploding"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        del messages, stop, run_manager, kwargs
        msg = "boom"
        raise RuntimeError(msg)

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: Any | None = None,
        **kwargs: Any,
    ) -> BaseChatModel:
        del tools, tool_choice, kwargs
        return self


class _FakeGraph:
    """可控的图替身：流式一条消息，可选状态失败或取消阻塞。"""

    def __init__(
        self,
        *,
        text: str = "partial",
        state_error: bool = False,
        block: bool = False,
    ) -> None:
        self.text = text
        self.state_error = state_error
        self.block = block
        self.emitted = asyncio.Event()
        self.consumed_updates = 0

    async def astream(
        self, *args: object, **kwargs: object
    ) -> AsyncIterator[dict[str, object]]:
        del args, kwargs
        self.consumed_updates += 1
        yield {"model": {"messages": [AIMessage(content=self.text)]}}
        self.emitted.set()
        if self.block:
            await asyncio.Event().wait()

    async def aget_state(self, config: object) -> object:
        del config
        if self.state_error:
            msg = "state unavailable"
            raise RuntimeError(msg)
        return SimpleNamespace(values={"messages": [AIMessage(content=self.text)]})


def _session_with_graph(graph: _FakeGraph) -> HostSession:
    return cast(HostSession, SimpleNamespace(assembly=SimpleNamespace(graph=graph)))


def test_post_stream_state_failure_persists_failed(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            result = await run_chat_turn(
                _session_with_graph(_FakeGraph(text="partial", state_error=True)),
                store,
                book,
                thread_id="t-state",
                message="hi",
            )

            assert result.status is WorkStatus.FAILED
            assert result.output == "partial"
            assert result.failure_category == "RuntimeError"
            failed = store.get(result.work_item_id)
            assert failed is not None
            assert failed.status is WorkStatus.FAILED
            assert failed.failure_category == "RuntimeError"

    asyncio.run(scenario())


def test_sink_failure_does_not_abort_turn(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            graph = _FakeGraph(text="done")
            seen: list[str] = []

            def broken_sink(text: str) -> None:
                seen.append(text)
                msg = "sink failed"
                raise RuntimeError(msg)

            result = await run_chat_turn(
                _session_with_graph(graph),
                store,
                book,
                thread_id="t-sink",
                message="hi",
                on_text=broken_sink,
            )

            assert result.status is WorkStatus.COMPLETED
            assert result.output == "done"
            assert result.sink_error == "RuntimeError"
            assert graph.consumed_updates == 1
            assert seen == ["done"]
            completed = store.get(result.work_item_id)
            assert completed is not None
            assert completed.status is WorkStatus.COMPLETED

    asyncio.run(scenario())


def test_cancellation_requeues_turn(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            graph = _FakeGraph(text="partial", block=True)
            task = asyncio.create_task(
                run_chat_turn(
                    _session_with_graph(graph),
                    store,
                    book,
                    thread_id="t-cancel",
                    message="hi",
                )
            )
            await graph.emitted.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

            item = store.get_by_idempotency_key("chat:t-cancel:1")
            assert item is not None
            assert item.status is WorkStatus.QUEUED

    asyncio.run(scenario())


def test_explicit_turn_index_is_persisted(tmp_path: Path) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            result = await run_chat_turn(
                _session_with_graph(_FakeGraph(text="explicit")),
                store,
                book,
                thread_id="t-explicit",
                message="hi",
                turn_index=7,
            )

            assert result.turn_index == 7
            item = store.get(result.work_item_id)
            assert item is not None
            assert item.idempotency_key == "chat:t-explicit:7"

    asyncio.run(scenario())


@pytest.mark.parametrize("value", [0, -1, True, 1.0, "2"])
def test_rejects_invalid_explicit_turn_index(tmp_path: Path, value: object) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            with pytest.raises(HostConfigError, match="turn_index"):
                await run_chat_turn(
                    _session_with_graph(_FakeGraph()),
                    store,
                    book,
                    thread_id="t-invalid",
                    message="hi",
                    turn_index=cast(int, value),
                )
            assert store.list_all() == []

    asyncio.run(scenario())


def test_chat_turn_streams_and_persists_completion(
    tmp_path: Path,
    host_config: AppConfig,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            session = await open_host_session(
                host_config,
                models=_models(
                    make_sequence_model, make_models, [AIMessage(content="hello")]
                ),
            )
            chunks: list[str] = []
            try:
                result = await run_chat_turn(
                    session,
                    store,
                    book,
                    thread_id="t-1",
                    message="hi",
                    on_text=chunks.append,
                )
            finally:
                await session.aclose()

            assert result.status is WorkStatus.COMPLETED
            assert result.output == "hello"
            assert "hello" in chunks
            item = store.get(result.work_item_id)
            assert item is not None
            assert item.status is WorkStatus.COMPLETED
            assert item.result_summary == "hello"
            assert item.thread_id == "t-1"
            assert item.idempotency_key == "chat:t-1:1"

    asyncio.run(scenario())


def test_chat_turn_persists_approval_pause(
    tmp_path: Path,
    host_config: AppConfig,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            session = await open_host_session(
                host_config,
                models=_models(
                    make_sequence_model,
                    make_models,
                    [_write_call(), AIMessage(content="done")],
                ),
                interrupt_on={"write_file": True},
            )
            try:
                result = await run_chat_turn(
                    session,
                    store,
                    book,
                    thread_id="t-approval",
                    message="write a note",
                )
            finally:
                await session.aclose()

            assert result.status is WorkStatus.WAITING_APPROVAL
            assert result.approval is not None
            assert result.approval.decision == "pending"
            assert result.approval.actions[0]["name"] == "write_file"
            item = store.get(result.work_item_id)
            assert item is not None
            assert item.status is WorkStatus.WAITING_APPROVAL
            assert item.thread_id == "t-approval"
            assert book.get(result.approval.id) == result.approval

    asyncio.run(scenario())


def test_chat_turn_persists_stable_failure_category(
    tmp_path: Path,
    host_config: AppConfig,
    make_models: Callable[[BaseChatModel], ModelBindings],
) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            session = await open_host_session(
                host_config, models=make_models(_ExplodingModel())
            )
            try:
                result = await run_chat_turn(
                    session,
                    store,
                    book,
                    thread_id="t-failure",
                    message="fail",
                )
            finally:
                await session.aclose()

            assert result.status is WorkStatus.FAILED
            assert result.failure_category == "LLMCallError"
            failed = store.get(result.work_item_id)
            assert failed is not None
            assert failed.status is WorkStatus.FAILED
            assert failed.failure_category == result.failure_category

    asyncio.run(scenario())


def test_next_turn_index_uses_shared_thread_history(tmp_path: Path) -> None:
    with WorkStore(tmp_path / "work.db") as store:
        store.accept("first", idempotency_key="chat:t-1:1", thread_id="t-1")
        store.accept("second", idempotency_key="chat:t-1:4", thread_id="t-1")
        store.accept("other", idempotency_key="chat:t-2:9", thread_id="t-2")

        assert next_turn_index(store, "t-1") == 5
        assert next_turn_index(store, "t-2") == 10
        assert next_turn_index(store, "t-new") == 1


def test_chat_turns_share_thread_and_increment_keys(
    tmp_path: Path,
    host_config: AppConfig,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            session = await open_host_session(
                host_config,
                models=_models(
                    make_sequence_model,
                    make_models,
                    [AIMessage(content="one"), AIMessage(content="two")],
                ),
            )
            try:
                first = await run_chat_turn(
                    session, store, book, thread_id="t-shared", message="one"
                )
                second = await run_chat_turn(
                    session, store, book, thread_id="t-shared", message="two"
                )
            finally:
                await session.aclose()

            assert first.turn_index == 1
            assert second.turn_index == 2
            first_item = store.get(first.work_item_id)
            second_item = store.get(second.work_item_id)
            assert first_item is not None
            assert second_item is not None
            assert first_item.idempotency_key == "chat:t-shared:1"
            assert second_item.idempotency_key == "chat:t-shared:2"
            assert first_item.thread_id == "t-shared"
            assert second_item.thread_id == "t-shared"
            assert store.count_by_status(WorkStatus.COMPLETED) == 2

    asyncio.run(scenario())


def test_turn_index_continues_after_session_restart(
    tmp_path: Path,
    host_config: AppConfig,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
) -> None:
    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            first_session = await open_host_session(
                host_config,
                models=_models(
                    make_sequence_model, make_models, [AIMessage(content="one")]
                ),
            )
            try:
                first = await run_chat_turn(
                    first_session,
                    store,
                    book,
                    thread_id="t-restart",
                    message="one",
                )
            finally:
                await first_session.aclose()

            second_session = await open_host_session(
                host_config,
                models=_models(
                    make_sequence_model, make_models, [AIMessage(content="two")]
                ),
            )
            try:
                second = await run_chat_turn(
                    second_session,
                    store,
                    book,
                    thread_id="t-restart",
                    message="two",
                )
            finally:
                await second_session.aclose()

            assert first.turn_index == 1
            assert second.turn_index == 2
            item = store.get_by_idempotency_key("chat:t-restart:2")
            assert item is not None
            assert item.status is WorkStatus.COMPLETED
            assert item.thread_id == "t-restart"

    asyncio.run(scenario())
