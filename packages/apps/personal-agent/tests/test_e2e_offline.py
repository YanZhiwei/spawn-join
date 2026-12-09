"""离线端到端：经真实 CLI 回路跑通用户故事 US1–US4。"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool
from pytest import CaptureFixture
from spawn_join_agent_deepagents import ModelBindings
from spawn_join_personal_agent import (
    ApprovalBook,
    HostRecurringScheduleError,
    ScheduleKind,
    ScheduleService,
    ScheduleStore,
    WorkStatus,
    WorkStore,
    main,
)
from spawn_join_personal_agent.memory import MemoryStore


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "host"
    (root / "model.yaml").parent.mkdir(parents=True, exist_ok=True)
    (root / "model.yaml").write_text("schema_version: 1\n", encoding="utf-8")
    return root


def _argv(root: Path, *args: str) -> list[str]:
    return ["--root", str(root), *args]


def _feed_input(monkeypatch: pytest.MonkeyPatch, values: list[str]) -> None:
    iterator = iter(values)

    def fake_input(prompt: str = "") -> str:
        del prompt
        try:
            return next(iterator)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr("builtins.input", fake_input)


def _write_call(file_path: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "write_file",
                "args": {"file_path": file_path, "content": "note"},
                "id": f"call-{file_path.replace('/', '-')}",
                "type": "tool_call",
            }
        ],
    )


class RecordingScriptedModel(BaseChatModel):
    """记录每次模型调用消息，并按脚本返回响应。"""

    responses: list[AIMessage]
    index: int = 0
    seen: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "e2e-recording-scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        del stop, run_manager, kwargs
        self.seen.append(list(messages))
        response = self.responses[min(self.index, len(self.responses) - 1)]
        self.index += 1
        return ChatResult(generations=[ChatGeneration(message=response)])

    def bind_tools(
        self,
        tools: Sequence[dict[str, Any] | type | Callable[..., Any] | BaseTool],
        *,
        tool_choice: Any | None = None,
        **kwargs: Any,
    ) -> BaseChatModel:
        del tools, tool_choice, kwargs
        return self


def _memory_read_call(note_id: str) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "memory_read",
                "args": {"id": note_id},
                "id": "call-memory-read",
                "type": "tool_call",
            }
        ],
    )


def _memory_call() -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "memory_write",
                "args": {
                    "type": "user",
                    "title": "Prefer concise bullets",
                    "content": "Prefer concise bullet points.",
                },
                "id": "call-memory-1",
                "type": "tool_call",
            }
        ],
    )


def test_us2_chat_memory_restart_and_no_conversation_summary(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    bindings = make_models(
        make_sequence_model([_memory_call(), AIMessage(content="noted")])
    )
    _feed_input(monkeypatch, ["remember my preference", "/exit"])
    assert main(_argv(root, "chat", "--thread", "demo-memory"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "noted" in out

    store = MemoryStore(root / "workspace" / "memory")
    notes = store.list_notes()
    assert len(notes) == 1
    note = notes[0]
    assert store.index_path.is_file()
    assert store.history(note.id)
    for path in store.root.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="ignore")
            assert "remember my preference" not in text

    recording = RecordingScriptedModel(
        responses=[
            _memory_read_call(note.id),
            AIMessage(content="welcome back"),
        ]
    )
    restart = make_models(recording)
    _feed_input(monkeypatch, ["again", "/exit"])
    assert main(_argv(root, "chat", "--thread", "demo-memory"), bindings=restart) == 0
    out = capsys.readouterr().out
    assert "welcome back" in out
    assert store.read(note.id).body == note.body
    assert any(note.body in str(message.content) for message in recording.seen[-1])

    with WorkStore(root / "data" / "work.db") as work:
        first = work.get_by_idempotency_key("chat:demo-memory:1")
        second = work.get_by_idempotency_key("chat:demo-memory:2")
        assert first is not None
        assert second is not None
        assert first.status is WorkStatus.COMPLETED
        assert second.status is WorkStatus.COMPLETED
        assert first.thread_id == "demo-memory"
        assert second.thread_id == "demo-memory"


def test_us2_memory_rollback_is_visible_to_next_session(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(tmp_path)
    bindings = make_models(
        make_sequence_model([_memory_call(), AIMessage(content="noted")])
    )
    _feed_input(monkeypatch, ["remember", "/exit"])
    assert (
        main(_argv(root, "chat", "--thread", "demo-rollback"), bindings=bindings) == 0
    )

    store = MemoryStore(root / "workspace" / "memory")
    note = store.list_notes()[0]
    store.write("user", note.title, "Updated preference body.")
    rolled = store.rollback(note.id, 1)
    assert rolled.version == 3

    recording = RecordingScriptedModel(
        responses=[
            _memory_read_call(note.id),
            AIMessage(content="rolled back"),
        ]
    )
    restart = make_models(recording)
    _feed_input(monkeypatch, ["again", "/exit"])
    assert main(_argv(root, "chat", "--thread", "demo-rollback"), bindings=restart) == 0
    assert store.read(note.id).body == note.body
    assert store.index_path.read_text(encoding="utf-8").count(note.id) == 1
    assert any(note.body in str(message.content) for message in recording.seen[-1])


def test_us1_accept_run_report_completes(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "accept", "整理发票并汇总", "--key", "k1")) == 0
    capsys.readouterr()

    bindings = make_models(
        make_sequence_model([AIMessage(content="汇总完成：12 张发票")])
    )
    assert main(_argv(root, "run"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "completed" in out
    assert "汇总完成" in out

    assert main(_argv(root, "report")) == 0
    out = capsys.readouterr().out
    assert "[completed]" in out or "completed " in out
    assert "汇总完成" in out


def test_us1_idempotency_replay_leaves_one_item(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "accept", "任务A", "--key", "k1")) == 0
    capsys.readouterr()
    assert main(_argv(root, "accept", "任务B", "--key", "k1")) == 1
    capsys.readouterr()

    with WorkStore(root / "data" / "work.db") as store:
        assert store.count_by_status(WorkStatus.QUEUED) == 1


def test_us2_interrupted_run_recovered_exactly_once(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "accept", "长任务", "--key", "k1")) == 0
    capsys.readouterr()

    # 模拟进程被硬杀：工作项在存储中留在 RUNNING。
    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("k1")
        assert item is not None
        store.mark(item.id, WorkStatus.RUNNING, increment_attempt=True)

    bindings = make_models(make_sequence_model([AIMessage(content="重跑完成")]))
    assert main(_argv(root, "run"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "requeued" in out
    assert "completed" in out

    with WorkStore(root / "data" / "work.db") as store:
        recovered = store.get_by_idempotency_key("k1")
        assert recovered is not None
        assert recovered.status is WorkStatus.COMPLETED
        assert recovered.attempts == 2
        assert recovered.result_summary == "重跑完成"


def test_us3_approve_flow_executes_the_action(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "accept", "写一条笔记", "--key", "k1")) == 0
    capsys.readouterr()

    bindings = make_models(
        make_sequence_model(
            [_write_call("/notes.txt"), AIMessage(content="笔记已写入")]
        )
    )
    assert main(_argv(root, "run"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "waiting_approval" in out

    assert main(_argv(root, "due")) == 0
    out = capsys.readouterr().out
    assert "[waiting_approval]" in out

    assert main(_argv(root, "approve", "--list")) == 0
    out = capsys.readouterr().out
    assert "record" in out
    assert "write_file" in out

    with ApprovalBook(root / "data" / "approvals.db") as book:
        record_id = book.pending()[0].id

    assert main(_argv(root, "approve", "--record", record_id), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "approved" in out

    assert (root / "workspace" / "notes.txt").is_file()
    assert (root / "workspace" / "notes.txt").read_text(encoding="utf-8") == "note"

    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("k1")
        assert item is not None
        assert item.status is WorkStatus.COMPLETED


def test_us3_reject_flow_fails_without_executing(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "accept", "写一条笔记", "--key", "k1")) == 0
    capsys.readouterr()

    bindings = make_models(
        make_sequence_model([_write_call("/notes.txt"), AIMessage(content="不会执行")])
    )
    assert main(_argv(root, "run"), bindings=bindings) == 0
    capsys.readouterr()

    with ApprovalBook(root / "data" / "approvals.db") as book:
        record_id = book.pending()[0].id

    assert (
        main(
            _argv(root, "approve", "--record", record_id, "--reject"),
            bindings=bindings,
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "rejected" in out

    assert not (root / "workspace" / "notes.txt").exists()
    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("k1")
        assert item is not None
        assert item.status is WorkStatus.FAILED
        assert item.failure_category == "rejected"


@pytest.mark.parametrize("decision", ["approve", "reject", "chat"])
def test_at_plan_waits_for_approval_then_disables(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    decision: str,
) -> None:
    root = _root(tmp_path)
    data = root / "data"
    with ScheduleStore(data / "schedules.db") as schedules:
        plan = schedules.add(
            "写一条笔记",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time="2026-01-01T01:00:00+00:00",
            timezone="UTC",
            now=datetime(2026, 1, 1, 0, 0, tzinfo=UTC),
        )
    bindings = make_models(
        make_sequence_model([_write_call("/notes.txt"), AIMessage(content="done")])
    )
    assert main(_argv(root, "run"), bindings=bindings) == 0
    assert main(_argv(root, "schedule", "pause", plan.id)) == 0
    with ScheduleStore(data / "schedules.db") as schedules:
        paused = schedules.get(plan.id)
        assert paused is not None and not paused.enabled and paused.next_run_at is None
    assert main(_argv(root, "schedule", "resume", plan.id)) == 0
    for _ in range(2):
        assert main(_argv(root, "run"), bindings=bindings) == 0
        with ScheduleStore(data / "schedules.db") as schedules:
            pending = schedules.get(plan.id)
            assert (
                pending is not None and pending.enabled and pending.last_status is None
            )
        with WorkStore(data / "work.db") as work:
            [item] = work.list_all()
            assert item.status is WorkStatus.WAITING_APPROVAL
            assert item.attempts == 1
    with ApprovalBook(data / "approvals.db") as approvals:
        [record] = approvals.pending()

    if decision == "chat":
        _feed_input(monkeypatch, ["a", "/exit"])
        args = _argv(root, "chat", "--thread", record.thread_id)
    else:
        args = _argv(root, "approve", "--record", record.id)
        if decision == "reject":
            args.append("--reject")
    assert main(args, bindings=bindings) == 0

    rejected = decision == "reject"
    with ScheduleStore(data / "schedules.db") as schedules:
        result = schedules.get(plan.id)
        assert result is not None and not result.enabled and result.next_run_at is None
        assert result.last_status == ("error" if rejected else "ok")
        assert result.last_error == ("rejected" if rejected else None)
    with WorkStore(data / "work.db") as work:
        [terminal] = work.list_all()
        assert terminal.id == record.work_item_id
        assert terminal.status is (
            WorkStatus.FAILED if rejected else WorkStatus.COMPLETED
        )
    assert main(_argv(root, "schedule", "resume", plan.id)) == 1
    assert (root / "workspace" / "notes.txt").is_file() is not rejected


def test_us1_escape_write_is_confined_even_when_approved(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "accept", "写工作区外文件", "--key", "k1")) == 0
    capsys.readouterr()

    bindings = make_models(
        make_sequence_model(
            [
                _write_call("../../escape.txt"),
                AIMessage(content="写完了"),
            ]
        )
    )
    assert main(_argv(root, "run"), bindings=bindings) == 0
    capsys.readouterr()

    with ApprovalBook(root / "data" / "approvals.db") as book:
        record_id = book.pending()[0].id

    assert main(_argv(root, "approve", "--record", record_id), bindings=bindings) == 0
    capsys.readouterr()

    assert not (root / "escape.txt").exists()
    assert not (tmp_path / "escape.txt").exists()
    listed = list((root / "workspace").rglob("*"))
    assert not any(entry.name == "escape.txt" for entry in listed)


def test_us1_chat_resumes_same_thread_across_restart(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    first = make_models(make_sequence_model([AIMessage(content="first reply")]))
    _feed_input(monkeypatch, ["hello", "/exit"])
    assert main(_argv(root, "chat", "--thread", "demo"), bindings=first) == 0
    capsys.readouterr()

    second = make_models(make_sequence_model([AIMessage(content="second reply")]))
    _feed_input(monkeypatch, ["again", "/exit"])
    assert main(_argv(root, "chat", "--thread", "demo"), bindings=second) == 0
    out = capsys.readouterr().out
    assert "second reply" in out

    with WorkStore(root / "data" / "work.db") as store:
        first_item = store.get_by_idempotency_key("chat:demo:1")
        second_item = store.get_by_idempotency_key("chat:demo:2")
        assert first_item is not None
        assert second_item is not None
        assert first_item.status is WorkStatus.COMPLETED
        assert second_item.status is WorkStatus.COMPLETED
        assert first_item.thread_id == "demo"
        assert second_item.thread_id == "demo"


def test_us1_chat_inline_approval_executes_once(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    bindings = make_models(
        make_sequence_model([_write_call("/notes.txt"), AIMessage(content="done")])
    )
    _feed_input(monkeypatch, ["write a note", "a", "/exit"])

    assert (
        main(_argv(root, "chat", "--thread", "demo-approval"), bindings=bindings) == 0
    )
    out = capsys.readouterr().out
    assert "approved" in out
    assert "done" in out
    assert (root / "workspace" / "notes.txt").read_text(encoding="utf-8") == "note"

    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("chat:demo-approval:1")
        assert item is not None
        assert item.status is WorkStatus.COMPLETED
        assert store.count_by_status(WorkStatus.COMPLETED) == 1

    with ApprovalBook(root / "data" / "approvals.db") as book:
        pending = book.pending()
        assert pending == []


def _complete_item(work: WorkStore, item_id: str, summary: str) -> None:
    work.mark(item_id, WorkStatus.RUNNING)
    work.mark(item_id, WorkStatus.COMPLETED, result_summary=summary)


def test_offline_schedule_example_runs() -> None:
    example = Path(__file__).resolve().parents[1] / "examples" / "offline_schedule.py"
    result = subprocess.run(
        [sys.executable, str(example)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    output = result.stdout
    assert "schedule: added" in output
    assert "coalesce: created=1 skipped=4 occurrence=6" in output
    assert "restart: no duplicate" in output
    assert "at: completed enabled=0 next=-" in output
    assert "dst: spring-forward" in output and "delta=23h" in output
    assert "invalid: schedule_invalid" in output


def test_fake_clock_restart_and_missed_occurrence_coalescing(
    tmp_path: Path,
) -> None:
    schedules_path = tmp_path / "schedules.db"
    work_path = tmp_path / "work.db"
    now = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    with (
        ScheduleStore(schedules_path) as schedules,
        WorkStore(work_path) as work,
    ):
        schedule = schedules.add(
            "周报",
            kind=ScheduleKind.EVERY,
            series_key="weekly",
            every_seconds=3600,
            timezone="UTC",
            now=now,
        )
        service = ScheduleService(schedules, work)
        first = service.tick(now=now + timedelta(hours=1))
        assert len(first) == 1
        _complete_item(work, first[0].id, "first")
        service.record_result(
            schedule.id, status="ok", result="first", when=now + timedelta(hours=1)
        )

    with (
        ScheduleStore(schedules_path) as schedules,
        WorkStore(work_path) as work,
    ):
        service = ScheduleService(schedules, work)
        assert service.tick(now=now + timedelta(hours=1)) == []
        catchup = service.tick(now=now + timedelta(hours=6))
        assert len(catchup) == 1
        assert catchup[0].scheduled_for == "2026-01-01T06:00:00+00:00"
        assert catchup[0].occurrence_index == 6
        current = schedules.get(schedule.id)
        assert current is not None
        assert current.skipped_count == 4
        assert current.next_run_at == "2026-01-01T07:00:00+00:00"
        _complete_item(work, catchup[0].id, "catch-up")
        service.record_result(
            schedule.id, status="ok", result="catch-up", when=now + timedelta(hours=6)
        )

    with (
        ScheduleStore(schedules_path) as schedules,
        WorkStore(work_path) as work,
    ):
        assert ScheduleService(schedules, work).tick(now=now + timedelta(hours=6)) == []
        assert work.count_by_status(WorkStatus.COMPLETED) == 2


def test_fake_clock_at_and_cron_dst_flow(tmp_path: Path) -> None:
    with ScheduleStore(tmp_path / "schedules.db") as schedules:
        at_now = datetime(2026, 4, 1, 0, 0, tzinfo=UTC)
        once = schedules.add(
            "一次性",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time=(at_now + timedelta(hours=1)).isoformat(),
            timezone="UTC",
            now=at_now,
        )
        with WorkStore(tmp_path / "work.db") as work:
            service = ScheduleService(schedules, work)
            created = service.tick(now=at_now + timedelta(hours=1))
            assert len(created) == 1
            current = schedules.get(once.id)
            assert current is not None
            assert current.enabled is True and current.next_run_at is None
            assert service.tick(now=at_now + timedelta(hours=2)) == []
            assert work.count_by_status(WorkStatus.QUEUED) == 1
            _complete_item(work, created[0].id, "done")
            service.record_terminal(work.list_all()[0])
            finished = schedules.get(once.id)
            assert finished is not None and not finished.enabled

        dst_now = datetime(2026, 3, 6, 0, 0, tzinfo=UTC)
        daily = schedules.add(
            "daily",
            kind=ScheduleKind.CRON,
            series_key="dst",
            cron_expr="0 9 * * *",
            timezone="America/New_York",
            now=dst_now,
        )
        first = daily.next_after(dst_now)
        second = daily.next_after(first) if first is not None else None
        third = daily.next_after(second) if second is not None else None
        assert first == datetime(2026, 3, 6, 14, 0, tzinfo=UTC)
        assert second == datetime(2026, 3, 7, 14, 0, tzinfo=UTC)
        assert third == datetime(2026, 3, 8, 13, 0, tzinfo=UTC)
        assert third is not None and second is not None
        assert (third - second) == timedelta(hours=23)


def test_invalid_schedule_plans_are_stable(tmp_path: Path) -> None:
    now = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    with ScheduleStore(tmp_path / "schedules.db") as schedules:
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            schedules.add(
                "bad cron",
                kind=ScheduleKind.CRON,
                series_key="bad-cron",
                cron_expr="61 9 * * *",
                timezone="UTC",
                now=now,
            )
        with pytest.raises(HostRecurringScheduleError, match="schedule_timezone"):
            schedules.add(
                "bad tz",
                kind=ScheduleKind.EVERY,
                series_key="bad-tz",
                every_seconds=60,
                timezone="Not/AZone",
                now=now,
            )
        with pytest.raises(HostRecurringScheduleError, match="schedule_invalid"):
            schedules.add(
                "past at",
                kind=ScheduleKind.AT,
                series_key="past-at",
                at_time="2000-01-01T00:00:00+00:00",
                timezone="UTC",
                now=now,
            )
