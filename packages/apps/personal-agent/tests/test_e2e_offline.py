"""离线端到端：经真实 CLI 回路跑通用户故事 US1–US4。"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from pytest import CaptureFixture
from spawn_join_agent_deepagents import ModelBindings
from spawn_join_personal_agent import (
    ApprovalBook,
    WorkStatus,
    WorkStore,
    main,
)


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
