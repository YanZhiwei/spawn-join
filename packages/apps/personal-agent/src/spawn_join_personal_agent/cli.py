"""个人智能体宿主的命令行接口。

七个子命令驱动可持久化的工作回路：``accept`` 录入目标，``due`` 列出
未完成项，``run`` 执行一个有界调度周期（先恢复被中断的运行），
``serve`` 常驻执行并在 SIGINT/SIGTERM 时优雅停止，``chat`` 启动或继续对话（``--thread`` 共用 checkpointer），``report`` 展示结果，
``approve`` 列出或决定 pending 的 HITL 请求。
模型绑定是宿主自有的资源：默认从模型目录构造（ADR-0008 环境边界），
``main`` 的 ``bindings`` 参数是离线/替代执行的显式注入接缝。

退出码：0 成功；宿主错误为 1（stderr 带稳定的 ``personal-agent:``
前缀）；用法错误同为 1。
"""

from __future__ import annotations

import argparse
import asyncio
import re
import signal
import sys
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from langchain_core.messages import HumanMessage
from spawn_join_agent_deepagents import (
    ModelBinding,
    ModelBindings,
    ModelPurpose,
    pending_interrupts,
)
from spawn_join_agent_deepagents.mcp import McpLoadError

from spawn_join_llm_provider import ConfigurationError
from spawn_join_llm_provider_langchain import ModelCatalog

from .approvals import (
    ApprovalBook,
    ApprovalRecord,
    apply_decision,
    pause_for_approval,
)
from .chat import ChatTurnResult, run_chat_turn
from .config import AppConfig, default_data_dir
from .errors import HostError, HostMcpError, HostRecurringScheduleError
from .host import _workspace_path  # pyright: ignore[reportPrivateUsage]
from .host import (
    HostSession,
    open_host_session,
)
from .mcp_host import open_mcp, report_lines, summary_line
from .memory import MemoryStore, MemoryStoreError
from .schedule import Schedule, ScheduleKind, ScheduleService, ScheduleStore
from .scheduler import Scheduler
from .work.models import WorkItem, WorkStatus
from .work.store import WorkStore

_DEFAULT_ROOT = default_data_dir()

_SUMMARY_LIMIT = 200

_SECRET_NAME = (
    r"[a-z0-9_.-]*(?:password|passwd|token|secret|"
    r"api[_-]?key|access[_-]?key|apikey|authorization|"
    r"secret[_-]?key|private[_-]?key|signing[_-]?key|"
    r"encryption[_-]?key|session[_-]?key|client[_-]?secret|"
    r"access[_-]?token|refresh[_-]?token)"
)

_SECRET_PATTERNS = (
    (
        re.compile(
            r"(?is)-----BEGIN [A-Z0-9 ]*(?:PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----"
            r".*?-----END [A-Z0-9 ]*(?:PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----"
        ),
        "[redacted]",
    ),
    (
        # 运行时可能把摘要截断到 200 字符，END 行可能已丢失。
        re.compile(
            r"(?is)-----BEGIN [A-Z0-9 ]*"
            r"(?:PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----.*$"
        ),
        "[redacted]",
    ),
    (
        re.compile(
            r"(?i)(?<![a-z0-9])"
            r"(?:sk-[a-z0-9_-]{20,}|ghp_[a-z0-9]{20,}|github_pat_[a-z0-9_]{20,}"
            r"|xox[baprs]-[a-z0-9-]{10,}|AKIA[0-9A-Z]{16})"
        ),
        "[redacted]",
    ),
    (
        re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/\s@?#]+@"),
        r"\1[redacted]@",
    ),
    (
        re.compile(r"(?im)\b((?:proxy-)?authorization[ \t]*[:=][ \t]*)[^\r\n]*"),
        r"\1[redacted]",
    ),
    (
        # 块标量可能带注释、缩进指示符或空行；失败关闭到字段末尾。
        re.compile(rf"(?is)([\"']?{_SECRET_NAME}[\"']?[ \t]*[:=][ \t]*[|>]).*$"),
        r"\1 [redacted]",
    ),
    (
        re.compile(
            rf"""(?ix)(["']?{_SECRET_NAME}["']?\s*[:=]\s*)"""
            r"""("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|[^\s,;}]+)"""
        ),
        r"\1[redacted]",
    ),
)


def _redact(text: str) -> str:
    """遮蔽报告中常见的凭据形态；报告不是秘密的持久化通道。"""

    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


class _ArgumentParser(argparse.ArgumentParser):
    """把 argparse 用法错误映射为退出码 1 的解析器。"""

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: error: {message}\n")


def _write(text: str, *, error: bool = False) -> None:
    """向 stdout 或 stderr 写一行面向用户的文本（不用 print、不记日志）。"""

    stream = sys.stderr if error else sys.stdout
    stream.write(text if text.endswith("\n") else text + "\n")


def _announce_auto_approve(tools: tuple[str, ...]) -> None:
    """启动时打印实际放宽的 gated 工具列表。"""

    _write("auto-approve: " + (", ".join(tools) if tools else "none"))


def _add_policy_arguments(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--auto-approve-tool",
        action="append",
        default=[],
        metavar="NAME",
        help="Relax approval for one named tool; repeatable",
    )
    command.add_argument(
        "--no-auto-memory",
        action="store_true",
        help="Disable automatic memory writes for this invocation",
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="personal-agent")
    parser.add_argument(
        "--root",
        type=Path,
        default=_DEFAULT_ROOT,
        help="Host data root (data/, workspace/, model.yaml)",
    )
    parser.add_argument(
        "--model-catalog",
        type=Path,
        default=None,
        help="Model catalog path; defaults to <root>/model.yaml",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    accept = subparsers.add_parser("accept", help="Record a new work item")
    accept.add_argument("goal", help="Natural-language goal for the agent")
    accept.add_argument(
        "--key",
        default=None,
        help="Idempotency key; defaults to a fresh UUID",
    )
    accept.add_argument(
        "--due",
        default=None,
        help="ISO-8601 UTC time when the item becomes runnable",
    )

    subparsers.add_parser("due", help="List unfinished work items")

    run = subparsers.add_parser("run", help="Run one bounded due cycle")
    run.add_argument(
        "--max-concurrency",
        type=int,
        default=2,
        help="Maximum simultaneously running items",
    )
    run.add_argument(
        "--deadline",
        type=float,
        default=None,
        help="Total runtime budget per item in seconds",
    )
    run.add_argument(
        "--supervisor-model",
        default="supervisor",
        help="Catalog entry used for the supervisor purpose",
    )
    run.add_argument(
        "--worker-model",
        default="worker",
        help="Catalog entry used for the worker purpose",
    )
    _add_policy_arguments(run)

    serve = subparsers.add_parser("serve", help="Run the continuous work loop")
    serve.add_argument(
        "--max-concurrency",
        type=int,
        default=2,
        help="Maximum simultaneously running items",
    )
    serve.add_argument(
        "--deadline",
        type=float,
        default=None,
        help="Total runtime budget per item in seconds",
    )
    serve.add_argument(
        "--supervisor-model",
        default="supervisor",
        help="Catalog entry used for the supervisor purpose",
    )
    serve.add_argument(
        "--worker-model",
        default="worker",
        help="Catalog entry used for the worker purpose",
    )
    serve.add_argument(
        "--poll-interval",
        type=float,
        default=1.0,
        help="Seconds between scheduling cycles",
    )
    serve.add_argument(
        "--max-cycles",
        type=int,
        default=None,
        help="Stop after N cycles (smoke/testing bound; default runs until stopped)",
    )
    _add_policy_arguments(serve)

    chat = subparsers.add_parser("chat", help="Start or resume a conversation")
    chat.add_argument(
        "--thread",
        default=None,
        help="Checkpointer thread id; defaults to a fresh UUID",
    )
    chat.add_argument(
        "--supervisor-model",
        default="supervisor",
        help="Catalog entry used for the supervisor purpose",
    )
    chat.add_argument(
        "--worker-model",
        default="worker",
        help="Catalog entry used for the worker purpose",
    )
    _add_policy_arguments(chat)

    memory = subparsers.add_parser("memory", help="Inspect workspace memory")
    memory_sub = memory.add_subparsers(dest="memory_command", required=True)
    memory_sub.add_parser("list", help="List memory notes")
    memory_show = memory_sub.add_parser("show", help="Show one memory note")
    memory_show.add_argument("id")
    memory_history = memory_sub.add_parser("history", help="List note versions")
    memory_history.add_argument("id")
    memory_rollback = memory_sub.add_parser("rollback", help="Roll a note back")
    memory_rollback.add_argument("id")
    memory_rollback.add_argument("--version", type=int, required=True)
    memory_delete = memory_sub.add_parser("delete", help="Delete a memory note")
    memory_delete.add_argument("id")
    memory_delete.add_argument("--purge", action="store_true")
    memory_path = memory_sub.add_parser("path", help="Print the topic path")
    memory_path.add_argument("id")

    mcp = subparsers.add_parser("mcp", help="Inspect MCP services")
    mcp_sub = mcp.add_subparsers(dest="mcp_command", required=True)
    mcp_sub.add_parser("list", help="Show safe MCP service status")

    schedule = subparsers.add_parser("schedule", help="Manage recurring plans")
    schedule_sub = schedule.add_subparsers(dest="schedule_command", required=True)
    schedule_add = schedule_sub.add_parser("add", help="Create a recurring plan")
    schedule_add.add_argument("goal", help="Natural-language goal for each occurrence")
    kind = schedule_add.add_mutually_exclusive_group(required=True)
    kind.add_argument(
        "--at", default=None, help="One-time timezone-aware ISO-8601 time"
    )
    kind.add_argument(
        "--every",
        dest="every_seconds",
        type=float,
        default=None,
        help="Fixed interval in seconds",
    )
    kind.add_argument(
        "--cron", dest="cron_expr", default=None, help="5-field cron expression"
    )
    schedule_add.add_argument(
        "--tz", default=None, help="IANA timezone; defaults to the local IANA zone"
    )
    schedule_add.add_argument(
        "--key", default=None, help="Idempotency key; defaults to a fresh UUID"
    )
    schedule_add.add_argument(
        "--deadline",
        type=float,
        default=None,
        help="Optional occurrence budget in seconds",
    )
    schedule_list = schedule_sub.add_parser("list", help="List plans")
    schedule_list.add_argument(
        "--all", action="store_true", help="Include paused and completed plans"
    )
    for action, help_text in (
        ("show", "Show one plan"),
        ("pause", "Pause a plan"),
        ("resume", "Resume a plan"),
        ("remove", "Remove a plan"),
    ):
        command = schedule_sub.add_parser(action, help=help_text)
        command.add_argument("id")

    report = subparsers.add_parser("report", help="Show outcomes")
    report.add_argument(
        "--status",
        default=None,
        help="Only show items with this status",
    )

    approve = subparsers.add_parser("approve", help="Decide pending requests")
    approve.add_argument(
        "--list",
        action="store_true",
        dest="list_records",
        help="List pending approval records",
    )
    approve.add_argument("--record", default=None, help="Approval record id")
    approve.add_argument(
        "--reject",
        action="store_true",
        help="Reject instead of approve",
    )
    approve.add_argument("--message", default=None, help="Rejection message")
    return parser


def _app_config(args: argparse.Namespace) -> AppConfig:
    model_catalog = args.model_catalog
    if model_catalog is None:
        model_catalog = args.root / "model.yaml"
    mcp_path = args.root / "mcp.json"
    auto_approve = tuple(getattr(args, "auto_approve_tool", ()) or ())
    return AppConfig(
        data_dir=args.root / "data",
        workspace_root=args.root / "workspace",
        model_catalog_path=model_catalog,
        mcp_config_path=mcp_path if mcp_path.is_file() else None,
        auto_memory=not bool(getattr(args, "no_auto_memory", False)),
        auto_approve_tools=auto_approve,
    )


def _catalog_bindings(config: AppConfig, args: argparse.Namespace) -> ModelBindings:
    """从模型目录构造生产模型绑定（ADR-0008）。"""

    try:
        catalog = ModelCatalog.from_file(str(config.model_catalog_path))
    except ConfigurationError as exc:
        raise HostError(f"model catalog: {exc}") from exc
    return ModelBindings(
        catalog=catalog,
        bindings=(
            ModelBinding(ModelPurpose.SUPERVISOR, catalog=args.supervisor_model),
            ModelBinding(ModelPurpose.WORKER, catalog=args.worker_model),
            ModelBinding(
                ModelPurpose.SUMMARIZATION,
                inherit_from=ModelPurpose.SUPERVISOR,
            ),
        ),
    )


def _describe(item: WorkItem) -> str:
    """为工作项生成一行稳定、不含秘密的状态描述。"""

    summary = _redact(item.result_summary or "")
    if item.status is WorkStatus.COMPLETED:
        return f"completed {item.id} attempts={item.attempts}: {summary}"
    if item.status is WorkStatus.FAILED:
        category = _redact(item.failure_category or "error")
        return (
            f"failed {item.id} attempts={item.attempts} category={category}: {summary}"
        )
    if item.status is WorkStatus.WAITING_APPROVAL:
        return (
            f"waiting_approval {item.id} attempts={item.attempts}: needs human decision"
        )
    return (
        f"{item.status.value} {item.id} attempts={item.attempts}: "
        f"{_redact(item.goal)[:60]}"
    )


def _accept(config: AppConfig, args: argparse.Namespace) -> int:
    due_at: str | None = None
    if args.due is not None:
        try:
            parsed_due = datetime.fromisoformat(str(args.due))
            if parsed_due.tzinfo is None:
                parsed_due = parsed_due.replace(tzinfo=UTC)
            due_at = parsed_due.astimezone(UTC).isoformat()
        except (ValueError, OverflowError) as exc:
            raise HostError("--due: must be an ISO-8601 datetime") from exc
    key = str(args.key) if args.key else uuid.uuid4().hex
    with WorkStore(config.data_dir / "work.db") as store:
        item = store.accept(str(args.goal), idempotency_key=key, due_at=due_at)
    _write(f"accepted {item.id} key={key}")
    return 0


def _due(config: AppConfig) -> int:
    with WorkStore(config.data_dir / "work.db") as store:
        items = store.pending_recovery()
    for item in items:
        due = item.due_at or "-"
        _write(f"[{item.status.value}] {item.id} due={due} {_redact(item.goal)[:60]}")
    _write(f"due: {len(items)} unfinished item(s)")
    return 0


def _mcp(root: Path, args: argparse.Namespace) -> int:
    if str(args.mcp_command) != "list":
        raise HostError(f"mcp: unknown command: {args.mcp_command}")
    path = root / "mcp.json"
    if not path.is_file():
        _write("mcp: not configured")
        return 0

    async def run() -> int:
        async with open_mcp(path) as tools:
            for line in report_lines(tools.report):
                _write(line)
            _write(summary_line(tools.report))
        return 0

    try:
        return asyncio.run(run())
    except HostMcpError as exc:
        cause = exc.__cause__
        if isinstance(cause, McpLoadError):
            for line in report_lines(cause.report):
                _write(line)
            _write(summary_line(cause.report))
        raise


def _schedule_line(item: Schedule) -> str:
    return (
        f"{item.id} kind={item.kind.value} next={item.next_run_at or '-'} "
        f"enabled={int(item.enabled)} last={item.last_status or '-'} "
        f"skipped={item.skipped_count} goal={_redact(item.goal)}"
    )


def _schedule_detail(item: Schedule) -> list[str]:
    if item.kind.value == "at":
        timing = f"at={item.at_time}"
    elif item.kind.value == "every":
        timing = f"every={item.every_seconds}"
    else:
        timing = f"cron={item.cron_expr}"
    return [
        f"id={item.id} series_key={item.series_key}",
        f"kind={item.kind.value} goal={_redact(item.goal)}",
        f"timezone={item.timezone} {timing}",
        f"anchor={item.anchor_at} next={item.next_run_at or '-'}",
        f"enabled={int(item.enabled)} skipped={item.skipped_count}",
        f"deadline={item.deadline_seconds if item.deadline_seconds is not None else '-'}",
        f"created={item.created_at} updated={item.updated_at}",
        f"last_run={item.last_run_at or '-'} last_status={item.last_status or '-'}",
        f"last_error={_redact(item.last_error or '-')}",
        f"last_result={_redact(item.last_result or '-')}",
    ]


def _schedule_add(store: ScheduleStore, args: argparse.Namespace) -> int:
    kind = (
        "at"
        if args.at is not None
        else "every" if args.every_seconds is not None else "cron"
    )
    item = store.add(
        str(args.goal),
        kind=kind,
        series_key=(str(args.key) if args.key is not None else uuid.uuid4().hex),
        at_time=args.at,
        every_seconds=args.every_seconds,
        cron_expr=args.cron_expr,
        timezone=args.tz,
        deadline_seconds=args.deadline,
    )
    _write(f"schedule: added {item.id} kind={item.kind.value} next={item.next_run_at}")
    return 0


def _schedule_list(store: ScheduleStore, args: argparse.Namespace) -> int:
    items = store.list_all() if args.all else store.list_enabled()
    if not items:
        _write("schedule: none")
        return 0
    for item in items:
        _write(_schedule_line(item))
    _write(f"schedule: {len(items)} plan(s)")
    return 0


def _schedule_manage(
    store: ScheduleStore, action: str, schedule_id: str, *, data_dir: Path
) -> int:
    if action == "show":
        item = store.get(schedule_id)
        if item is None:
            raise HostRecurringScheduleError(
                f"schedule_invalid: not found: {schedule_id}"
            )
        for line in _schedule_detail(item):
            _write(line)
        return 0
    if action == "pause":
        item = store.pause(schedule_id)
        _write(f"schedule: paused {item.id} enabled=0")
        return 0
    if action == "resume":
        plan = store.get(schedule_id)
        if plan is not None and plan.kind is ScheduleKind.AT:
            with WorkStore(data_dir / "work.db") as work:
                item = ScheduleService(store, work).resume(schedule_id)
        else:
            item = store.resume(schedule_id)
        _write(f"schedule: resumed {item.id} enabled=1")
        return 0
    if action == "remove":
        removed = store.remove(schedule_id)
        _write(
            f"schedule: removed {schedule_id}"
            if removed
            else f"schedule: already absent {schedule_id}"
        )
        return 0
    raise HostError(f"schedule: unknown command: {action}")


def _schedule(root: Path, args: argparse.Namespace) -> int:
    action = str(args.schedule_command)
    data_dir = root / "data"
    with ScheduleStore(data_dir / "schedules.db") as store:
        if action == "add":
            return _schedule_add(store, args)
        if action == "list":
            return _schedule_list(store, args)
        return _schedule_manage(store, action, str(args.id), data_dir=data_dir)


def _memory(root: Path, args: argparse.Namespace) -> int:
    workspace = root / "workspace"
    memory_root = _workspace_path(workspace, workspace / "memory", "memory root")
    store = MemoryStore(memory_root)
    action = str(args.memory_command)
    if action == "list":
        notes = store.list_notes()
        for note in notes:
            _write(f"{note.id} {note.type.value} {note.title} {note.updated_at}")
        _write(f"memory: {len(notes)} note(s)")
        return 0
    note_id = str(args.id)
    if action == "show":
        note = store.read(note_id)
        _write(store.path(note.id).read_text(encoding="utf-8"))
        return 0
    if action == "history":
        has_topic = store.path(note_id).exists()
        has_versions = (store.root / "versions" / note_id).is_dir()
        if not has_topic and not has_versions:
            raise MemoryStoreError("memory_not_found", f"note not found: {note_id}")
        versions = store.history(note_id)
        for version in versions:
            _write(f"v{version.version} {version.created_at}")
        _write(f"history: {len(versions)} version(s)")
        return 0
    if action == "rollback":
        result = store.rollback(note_id, int(args.version))
        _write(f"rolled back {note_id} to v{args.version} as v{result.version}")
        return 0
    if action == "delete":
        store.delete(note_id, purge=bool(args.purge))
        _write(f"deleted {note_id}" + (" (purged)" if args.purge else ""))
        return 0
    if action == "path":
        store.read(note_id)
        _write(str(store.path(note_id).resolve()))
        return 0
    raise HostError(f"memory: unknown command: {action}")


def _report(config: AppConfig, args: argparse.Namespace) -> int:
    with (
        WorkStore(config.data_dir / "work.db") as store,
        ScheduleStore(config.data_dir / "schedules.db") as schedules,
    ):
        items = store.list_all()
        plans = schedules.list_all()
    memory_root = _workspace_path(
        config.workspace_root, config.workspace_root / "memory", "memory root"
    )
    notes = MemoryStore(memory_root).list_notes()
    status = str(args.status) if args.status else None
    shown = 0
    for item in items:
        if status is not None and item.status.value != status:
            continue
        _write(_describe(item))
        shown += 1
    for plan in plans:
        if plan.kind.value == "at":
            timing = f"at={plan.at_time}"
        elif plan.kind.value == "every":
            timing = f"every={plan.every_seconds}"
        else:
            timing = f"cron={plan.cron_expr}"
        _write(
            f"[scheduled] {plan.id} kind={plan.kind.value} {timing} "
            f"next={plan.next_run_at or '-'} last={plan.last_status or '-'} "
            f"error={_redact(plan.last_error or '-')} "
            f"skipped={plan.skipped_count} goal={_redact(plan.goal)[:60]}"
        )
    _write(f"[memory] {len(notes)} note(s)")
    _write(f"report: {shown} item(s)")
    return 0


async def _drive_to_outcome(
    session: HostSession,
    store: WorkStore,
    book: ApprovalBook,
    *,
    item_id: str,
    thread_id: str,
    invoke_input: Any,
) -> str:
    """把一次图运行流式驱动到暂停或已持久化的完成。

    在做出任何决定之前必须完整消费 update 流：提前 break 会中断底层
    运行及其 checkpoint。中断使工作项暂停等待审批；否则最后一条
    assistant 消息成为已持久化的结果摘要。
    """

    graph: Any = session.assembly.graph
    graph_config: dict[str, Any] = {"configurable": {"thread_id": thread_id}}
    pending = None
    async for update in graph.astream(
        invoke_input, graph_config, stream_mode="updates", version="v1"
    ):
        found = pending_interrupts(update)
        if found:
            pending = found[0]
    if pending is not None:
        pause_for_approval(
            store,
            book,
            work_item_id=item_id,
            thread_id=thread_id,
            interrupt=pending,
        )
        return "paused"
    state: Any = await graph.aget_state(graph_config)
    messages: Any = state.values.get("messages") or []
    summary = str(messages[-1].content)[:_SUMMARY_LIMIT] if messages else ""
    store.mark(item_id, WorkStatus.COMPLETED, result_summary=summary or "completed")
    return "completed"


def _make_scheduler(
    store: WorkStore,
    args: argparse.Namespace,
    schedule_service: ScheduleService | None = None,
) -> Scheduler:
    return Scheduler(
        store,
        max_concurrency=int(args.max_concurrency),
        deadline_seconds=(float(args.deadline) if args.deadline is not None else None),
        schedule_service=schedule_service,
    )


async def _execute_work_item(
    session: HostSession,
    store: WorkStore,
    book: ApprovalBook,
    item: WorkItem,
) -> None:
    thread_id = item.thread_id or f"work-{item.id}"
    await _drive_to_outcome(
        session,
        store,
        book,
        item_id=item.id,
        thread_id=thread_id,
        invoke_input={"messages": [HumanMessage(content=item.goal)]},
    )


async def _run(
    config: AppConfig,
    bindings: ModelBindings | None,
    args: argparse.Namespace,
) -> int:
    models = bindings if bindings is not None else _catalog_bindings(config, args)
    with (
        WorkStore(config.data_dir / "work.db") as store,
        ApprovalBook(config.data_dir / "approvals.db") as book,
        ScheduleStore(config.data_dir / "schedules.db") as schedules,
    ):
        schedule_service = ScheduleService(schedules, store)
        scheduler = _make_scheduler(store, args, schedule_service)
        requeued = await scheduler.recover_interrupted()
        session = await open_host_session(config, models=models, interrupt_on=None)
        try:
            _announce_auto_approve(session.auto_approved_tools)
            outcomes = await scheduler.run_due(
                lambda item: _execute_work_item(session, store, book, item)
            )
        finally:
            await session.aclose()
    for item in requeued:
        _write(f"requeued {item.id}: interrupted run recovered")
    for item in outcomes:
        _write(_describe(item))
    _write(f"run: {len(outcomes)} item(s) processed")
    return 0


async def _serve(
    config: AppConfig,
    bindings: ModelBindings | None,
    args: argparse.Namespace,
    *,
    stop: asyncio.Event | None = None,
) -> int:
    poll_interval = float(args.poll_interval)
    if not poll_interval > 0:
        raise HostError("--poll-interval: must be > 0")
    max_cycles = int(args.max_cycles) if args.max_cycles is not None else None
    if max_cycles is not None and max_cycles < 1:
        raise HostError("--max-cycles: must be >= 1")
    models = bindings if bindings is not None else _catalog_bindings(config, args)
    stop = stop or asyncio.Event()
    processed = 0
    cycles = 0
    with (
        WorkStore(config.data_dir / "work.db") as store,
        ApprovalBook(config.data_dir / "approvals.db") as book,
        ScheduleStore(config.data_dir / "schedules.db") as schedules,
    ):
        schedule_service = ScheduleService(schedules, store)
        scheduler = _make_scheduler(store, args, schedule_service)
        requeued = await scheduler.recover_interrupted()
        session = await open_host_session(config, models=models, interrupt_on=None)
        try:
            _announce_auto_approve(session.auto_approved_tools)
            while not stop.is_set():
                outcomes = await scheduler.run_due(
                    lambda item: _execute_work_item(session, store, book, item)
                )
                processed += len(outcomes)
                cycles += 1
                for item in outcomes:
                    _write(_describe(item))
                if max_cycles is not None and cycles >= max_cycles:
                    break
                try:
                    await asyncio.wait_for(stop.wait(), timeout=poll_interval)
                except TimeoutError:
                    continue
        finally:
            await session.aclose()
    for item in requeued:
        _write(f"requeued {item.id}: interrupted run recovered")
    _write(f"serve: {cycles} cycle(s), {processed} item(s) processed")
    return 0


async def _serve_with_signals(
    config: AppConfig,
    bindings: ModelBindings | None,
    args: argparse.Namespace,
) -> int:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    installed: list[int] = []
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stop.set)
        except (NotImplementedError, RuntimeError, AttributeError):
            continue
        installed.append(signum)
    try:
        return await _serve(config, bindings, args, stop=stop)
    finally:
        for signum in installed:
            loop.remove_signal_handler(signum)


def _record_approval_outcome(data_dir: Path, store: WorkStore, item_id: str) -> None:
    item = store.get(item_id)
    if item is not None and item.schedule_id is not None:
        with ScheduleStore(data_dir / "schedules.db") as schedules:
            ScheduleService(schedules, store).record_terminal(item)


async def _approve(
    config: AppConfig,
    bindings: ModelBindings | None,
    args: argparse.Namespace,
) -> int:
    with (
        WorkStore(config.data_dir / "work.db") as store,
        ApprovalBook(config.data_dir / "approvals.db") as book,
    ):
        if args.list_records:
            for record in book.pending():
                names = ",".join(
                    str(action.get("name", "?")) for action in record.actions
                )
                _write(
                    f"record {record.id} work={record.work_item_id} "
                    f"thread={record.thread_id} actions={names}"
                )
            _write(f"approve: {len(book.pending())} pending record(s)")
            return 0
        if not args.record:
            raise HostError("approve: --record or --list is required")
        record = book.get(str(args.record))
        if record is None:
            raise HostError(f"approve: unknown record: {args.record}")
        if bindings is None and not args.reject:
            raise HostError("approve: model bindings are required for approval resume")
        command = apply_decision(
            store,
            book,
            record_id=record.id,
            work_item_id=record.work_item_id,
            approve=not args.reject,
            message=str(args.message) if args.message else None,
        )
        if args.reject:
            _record_approval_outcome(config.data_dir, store, record.work_item_id)
            _write(f"rejected {record.work_item_id}: no action executed")
            return 0
        assert bindings is not None
        try:
            session = await open_host_session(
                config, models=bindings, interrupt_on=None
            )
            try:
                outcome = await _drive_to_outcome(
                    session,
                    store,
                    book,
                    item_id=record.work_item_id,
                    thread_id=record.thread_id,
                    invoke_input=command,
                )
            finally:
                await session.aclose()
        except Exception as exc:
            item = store.get(record.work_item_id)
            failure = type(exc).__name__
            if item is not None and item.status is WorkStatus.RUNNING:
                store.mark(item.id, WorkStatus.FAILED, failure_category=failure)
            _write(f"approve: work failed: {failure}", error=True)
            return 1
        finally:
            _record_approval_outcome(config.data_dir, store, record.work_item_id)
        _write(f"approved {record.work_item_id}: {outcome}")
    return 0


def _stream_chunk(text: str) -> None:
    """原样输出一段流式 assistant 文本并立即刷新。"""

    sys.stdout.write(text)
    sys.stdout.flush()


class _ChatSink:
    """收集一轮流式文本，同时原样输出到终端。"""

    def __init__(self) -> None:
        self.chunks: list[str] = []

    def __call__(self, text: str) -> None:
        self.chunks.append(text)
        _stream_chunk(text)


class _ChatState:
    """一次 chat 进程内跨轮次保留的失败标记。"""

    def __init__(self) -> None:
        self.failed = False


def _ask_approval(record: ApprovalRecord) -> str | None:
    """显示待审批动作并读取 inline 决定；EOF 返回 None。"""

    _write(f"approval required: {record.id}")
    for index, action in enumerate(record.actions, start=1):
        _write(f"  {index}. {action.get('name', '?')}")
    while True:
        try:
            answer = input("approve/reject> ")
        except EOFError:
            return None
        normalized = answer.strip().lower()
        if normalized in {"a", "approve", "y", "yes"}:
            return "approve"
        if normalized in {"r", "reject", "n", "no"}:
            return "reject"
        if normalized in {"/exit", "exit", "quit"}:
            return None
        _write("please answer 'approve' or 'reject'")


def _pending_for_item(book: ApprovalBook, work_item_id: str) -> ApprovalRecord | None:
    records = [
        record for record in book.pending() if record.work_item_id == work_item_id
    ]
    return records[-1] if records else None


async def _resolve_approval(
    session: HostSession,
    store: WorkStore,
    book: ApprovalBook,
    record: ApprovalRecord,
    state: _ChatState,
) -> str:
    """inline 决定一个审批；批准后继续运行直到下次暂停或完成。"""

    current = record
    while True:
        decision = _ask_approval(current)
        if decision is None:
            return "exit"
        if decision == "reject":
            apply_decision(
                store,
                book,
                record_id=current.id,
                work_item_id=current.work_item_id,
                approve=False,
                message="rejected interactively",
            )
            _write(f"rejected {current.work_item_id}: no action executed")
            return "rejected"
        command = apply_decision(
            store,
            book,
            record_id=current.id,
            work_item_id=current.work_item_id,
            approve=True,
        )
        try:
            outcome = await _drive_to_outcome(
                session,
                store,
                book,
                item_id=current.work_item_id,
                thread_id=current.thread_id,
                invoke_input=command,
            )
        except asyncio.CancelledError:
            store.mark(current.work_item_id, WorkStatus.QUEUED)
            raise
        except Exception as exc:
            state.failed = True
            failed = store.mark(
                current.work_item_id,
                WorkStatus.FAILED,
                failure_category=type(exc).__name__,
            )
            _write(
                f"chat: turn failed: {failed.failure_category or 'error'}",
                error=True,
            )
            return "failed"
        _write(f"approved {current.work_item_id}: {outcome}")
        if outcome == "completed":
            item = store.get(current.work_item_id)
            if item is not None and item.result_summary:
                _write(item.result_summary)
        if outcome != "paused":
            return outcome
        next_record = _pending_for_item(book, current.work_item_id)
        if next_record is None:
            raise HostError("chat: approval pause without a pending record")
        current = next_record


async def _resolve_thread_approvals(
    session: HostSession,
    store: WorkStore,
    book: ApprovalBook,
    thread_id: str,
    state: _ChatState,
    *,
    data_dir: Path,
) -> bool:
    """处理该 thread 在重启前遗留的 pending 审批；False 表示用户退出。"""

    for record in [item for item in book.pending() if item.thread_id == thread_id]:
        item = store.get(record.work_item_id)
        if item is None or item.status is not WorkStatus.WAITING_APPROVAL:
            book.record_decision(record.id, "rejected")
            _write(f"chat: closed stale approval {record.id}")
            continue
        outcome = await _resolve_approval(session, store, book, record, state)
        _record_approval_outcome(data_dir, store, record.work_item_id)
        if outcome == "exit":
            return False
    return True


async def _handle_turn_result(
    session: HostSession,
    store: WorkStore,
    book: ApprovalBook,
    result: ChatTurnResult,
    sink: _ChatSink,
    state: _ChatState,
) -> bool:
    """展示一轮结果并处理 inline 审批；False 表示用户退出。"""

    if result.output and not sink.chunks:
        _write(result.output)
    else:
        _write("")
    if result.sink_error:
        _write(f"chat: display error: {result.sink_error}", error=True)
    if result.status is WorkStatus.FAILED:
        state.failed = True
        _write(
            f"chat: turn failed: {result.failure_category or 'error'}",
            error=True,
        )
        return True
    if result.status is WorkStatus.WAITING_APPROVAL:
        if result.approval is None:
            raise HostError("chat: missing approval record")
        outcome = await _resolve_approval(session, store, book, result.approval, state)
        return outcome != "exit"
    return True


async def _chat_turn_loop(
    session: HostSession,
    store: WorkStore,
    book: ApprovalBook,
    thread_id: str,
    state: _ChatState,
) -> None:
    while True:
        try:
            message = input("you> ")
        except EOFError:
            return
        if message.strip() == "/exit":
            return
        if not message.strip():
            continue
        sink = _ChatSink()
        result = await run_chat_turn(
            session,
            store,
            book,
            thread_id=thread_id,
            message=message,
            on_text=sink,
        )
        if not await _handle_turn_result(session, store, book, result, sink, state):
            return


async def _chat(
    config: AppConfig,
    bindings: ModelBindings | None,
    args: argparse.Namespace,
) -> int:
    models = bindings if bindings is not None else _catalog_bindings(config, args)
    thread_arg = args.thread
    if thread_arg is not None and not str(thread_arg).strip():
        raise HostError("--thread: must be a non-empty string")
    thread_id = str(thread_arg) if thread_arg else uuid.uuid4().hex
    state = _ChatState()
    with (
        WorkStore(config.data_dir / "work.db") as store,
        ApprovalBook(config.data_dir / "approvals.db") as book,
    ):
        session = await open_host_session(config, models=models, interrupt_on=None)
        try:
            _announce_auto_approve(session.auto_approved_tools)
            _write(f"chat: thread={thread_id}")
            if not await _resolve_thread_approvals(
                session, store, book, thread_id, state, data_dir=config.data_dir
            ):
                return 1 if state.failed else 0
            await _chat_turn_loop(session, store, book, thread_id, state)
        finally:
            await session.aclose()
    return 1 if state.failed else 0


def _run_chat_interactive(
    config: AppConfig,
    bindings: ModelBindings | None,
    args: argparse.Namespace,
) -> int:
    try:
        return asyncio.run(_chat(config, bindings, args))
    except KeyboardInterrupt:
        _write("personal-agent: chat interrupted", error=True)
        return 130


def _dispatch(
    config: AppConfig,
    bindings: ModelBindings | None,
    args: argparse.Namespace,
) -> int:
    if args.command == "accept":
        return _accept(config, args)
    if args.command == "due":
        return _due(config)
    if args.command == "report":
        return _report(config, args)
    if args.command == "run":
        return asyncio.run(_run(config, bindings, args))
    if args.command == "serve":
        try:
            return asyncio.run(_serve_with_signals(config, bindings, args))
        except KeyboardInterrupt:
            _write("personal-agent: stopped")
            return 130
    if args.command == "chat":
        return _run_chat_interactive(config, bindings, args)
    if args.command == "approve":
        return asyncio.run(_approve(config, bindings, args))
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    bindings: ModelBindings | None = None,
) -> int:
    """运行 CLI；``bindings`` 是显式的模型注入接缝。"""

    parser = _build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "memory":
            return _memory(Path(args.root), args)
        if args.command == "mcp":
            return _mcp(Path(args.root), args)
        if args.command == "schedule":
            return _schedule(Path(args.root), args)
        config = _app_config(args)
        return _dispatch(config, bindings, args)
    except HostError as exc:
        _write(f"personal-agent: {exc}", error=True)
        return 1
