"""CLI 冒烟测试：子命令、输出与稳定退出码。"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool, StructuredTool
from pytest import CaptureFixture
from spawn_join_agent_deepagents import ModelBindings, PendingInterrupt
from spawn_join_agent_deepagents.mcp import (
    McpLoadError,
    McpLoadReport,
    McpServerReport,
    McpTools,
)
from spawn_join_personal_agent import (
    ApprovalBook,
    ScheduleKind,
    ScheduleService,
    ScheduleStore,
    WorkStatus,
    WorkStore,
    main,
)
from spawn_join_personal_agent.approvals import pause_for_approval
from spawn_join_personal_agent.cli import _serve  # pyright: ignore[reportPrivateUsage]
from spawn_join_personal_agent.config import AppConfig
from spawn_join_personal_agent.errors import HostMcpError
from spawn_join_personal_agent.memory import MemoryStore


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "host"
    catalog = root / "model.yaml"
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text("schema_version: 1\n", encoding="utf-8")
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


class _ScriptedModel(BaseChatModel):
    """按脚本返回消息，达到 fail_after 后抛出稳定异常。"""

    responses: list[AIMessage]
    fail_after: int
    calls: int = 0

    @property
    def _llm_type(self) -> str:
        return "spawn-join-host-scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        del messages, stop, run_manager, kwargs
        if self.calls >= self.fail_after:
            msg = "boom"
            raise RuntimeError(msg)
        response = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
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


def _link_dir(link: Path, target: Path) -> bool:
    try:
        link.symlink_to(target, target_is_directory=True)
        return True
    except OSError:
        if os.name != "nt":
            return False
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def _mcp_tools(*, status: str = "ready", required: bool = True) -> McpTools:
    def _echo(text: str) -> str:
        return text

    tool = StructuredTool.from_function(_echo, name="remote_search", description="Echo")
    report = McpLoadReport(
        status=status,  # type: ignore[arg-type]
        servers=(
            McpServerReport(
                name="local",
                required=required,
                status="loaded" if status == "ready" else "failed",
                tool_count=1,
                error_stage=None if status == "ready" else "connect",
                error_code=None if status == "ready" else "timeout",
            ),
        ),
        tool_count=1,
    )
    return McpTools(
        tools=(tool,),
        toolsets={"supervisor": (tool,)},
        report=report,
    )


def _mcp_opener(
    tools: McpTools,
) -> Callable[[Path], AbstractAsyncContextManager[McpTools]]:
    @asynccontextmanager
    async def _open(path: Path) -> AsyncGenerator[McpTools, None]:
        del path
        yield tools

    def opener(path: Path) -> AbstractAsyncContextManager[McpTools]:
        del path
        return _open(Path())

    return opener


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


def test_accept_then_due_and_report(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)

    assert main(_argv(root, "accept", "整理发票", "--key", "k1")) == 0
    assert main(_argv(root, "accept", "第二件事", "--key", "k2")) == 0

    out = capsys.readouterr().out
    assert "key=k1" in out

    assert main(_argv(root, "due")) == 0
    out = capsys.readouterr().out
    assert "[queued]" in out
    assert "unfinished item(s)" in out

    assert main(_argv(root, "report")) == 0
    out = capsys.readouterr().out
    assert "report: 2 item(s)" in out


def test_accept_replay_rejected_with_stable_error(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)

    assert main(_argv(root, "accept", "任务A", "--key", "k1")) == 0
    capsys.readouterr()

    assert main(_argv(root, "accept", "任务B", "--key", "k1")) == 1
    err = capsys.readouterr().err
    assert err.startswith("personal-agent:")
    assert "idempotency_key" in err

    with WorkStore(root / "data" / "work.db") as store:
        assert store.count_by_status(WorkStatus.QUEUED) == 1


def test_accept_rejects_blank_goal(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    root = _root(tmp_path)

    assert main(_argv(root, "accept", "   ", "--key", "k1")) == 1
    err = capsys.readouterr().err
    assert "goal" in err


def test_accept_rejects_bad_due(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    root = _root(tmp_path)

    assert main(_argv(root, "accept", "任务A", "--key", "k1", "--due", "nope")) == 1
    err = capsys.readouterr().err
    assert "--due" in err


def test_missing_catalog_fails_with_stable_error(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = tmp_path / "host"
    root.mkdir()

    assert main(_argv(root, "accept", "任务A")) == 1
    err = capsys.readouterr().err
    assert "personal-agent:" in err


def test_empty_due_and_report_succeed(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)

    assert main(_argv(root, "due")) == 0
    out = capsys.readouterr().out
    assert "0 unfinished item(s)" in out

    assert main(_argv(root, "report")) == 0
    out = capsys.readouterr().out
    assert "0 item(s)" in out


def test_approve_requires_record_or_list(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)

    assert main(_argv(root, "approve")) == 1
    err = capsys.readouterr().err
    assert "--record or --list" in err


def test_approve_unknown_record_fails_stably(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)

    assert main(_argv(root, "approve", "--record", "missing-id")) == 1
    err = capsys.readouterr().err
    assert "unknown record" in err


def test_run_without_bindings_fails_stably(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    root.mkdir(exist_ok=True)
    (root / "model.yaml").write_text("schema_version: 1\n", encoding="utf-8")
    assert main(_argv(root, "accept", "任务A", "--key", "k1")) == 0
    capsys.readouterr()

    assert main(_argv(root, "run")) == 1
    err = capsys.readouterr().err
    assert "personal-agent:" in err


def test_help_uses_product_name(capsys: CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    assert "usage: personal-agent " in capsys.readouterr().out


def test_usage_error_exits_one() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["--no-such-flag"])
    assert excinfo.value.code == 1


def test_run_with_injected_bindings_smoke(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "accept", "总结一句话", "--key", "k1")) == 0
    capsys.readouterr()

    bindings = make_models(make_sequence_model([AIMessage(content="整理完成：1 项")]))

    assert main(_argv(root, "run"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "completed" in out
    assert "1 item(s) processed" in out


def test_report_includes_schedules_memory_and_redacts_secrets(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    secret_sk = "sk-" + "a" * 24
    secret_ghp = "ghp_" + "b" * 24
    secret_pem = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        "MIIBprivatekeybody\n"
        "-----END RSA PRIVATE KEY-----"
    )
    secret_json = '{"password": "json-hunter2"}'
    secret_api = "api_key=api-hunter4"
    secret_url = "https://alice:url-hunter6@example.com/path"
    benign_url = "https://example.com?email=user@example.com"
    secret_pg = "postgresql://user:pg-hunter7@db.example/app"
    secret_redis = "redis://:redis-hunter10@example.com:6379/0"
    secret_amqp = "amqp://:amqp-hunter11@example.com/vhost"
    secret_key = "secret_key=secret-hunter8"
    secret_pat = "github_pat_" + "c" * 24
    secret_quoted = 'password="correct horse battery staple"'
    benign = "basic configuration is safe"
    with WorkStore(root / "data" / "work.db") as store:
        completed = store.accept("完成", idempotency_key="report-ok")
        store.mark(completed.id, WorkStatus.RUNNING, increment_attempt=True)
        store.mark(
            completed.id,
            WorkStatus.COMPLETED,
            result_summary=(
                f"done {benign} {benign_url} {secret_sk} {secret_ghp} "
                f"{secret_pem} {secret_json} {secret_api} {secret_url} "
                f"{secret_pg} {secret_redis} {secret_amqp} {secret_key} "
                f"{secret_pat} {secret_quoted}"
            ),
        )
        failed = store.accept("失败", idempotency_key="report-fail")
        store.mark(failed.id, WorkStatus.RUNNING, increment_attempt=True)
        store.mark(
            failed.id,
            WorkStatus.FAILED,
            failure_category="timeout",
            result_summary=secret_ghp,
        )
    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        plan = schedules.add(
            "报告计划",
            kind=ScheduleKind.EVERY,
            series_key="report-plan",
            every_seconds=3600,
            timezone="UTC",
            now=datetime(2026, 1, 1, tzinfo=UTC),
        )
        schedules.record_result(
            plan.id,
            status="error",
            result=f"plan {secret_ghp} {secret_pem}",
            error=f"password=hunter2 {secret_json}",
            when=datetime(2026, 1, 1, 1, tzinfo=UTC),
        )
    MemoryStore(root / "workspace" / "memory").write(
        "user", "Report note", "a normal note"
    )

    assert main(_argv(root, "report")) == 0
    out = capsys.readouterr().out
    assert "attempts=1" in out
    assert "category=timeout" in out
    assert "[scheduled]" in out and "next=" in out and "last=error" in out
    assert "skipped=0" in out
    assert "[memory] 1 note(s)" in out
    assert "report: 2 item(s)" in out
    assert secret_sk not in out
    assert secret_ghp not in out
    assert secret_pem not in out
    assert "MIIBprivatekeybody" not in out
    assert "-----BEGIN RSA PRIVATE KEY-----" not in out
    assert "MIIB" not in out
    assert "json-hunter2" not in out
    assert "api-hunter4" not in out
    assert "url-hunter6" not in out
    assert benign_url in out
    assert "pg-hunter7" not in out
    assert "redis-hunter10" not in out
    assert "amqp-hunter11" not in out
    assert "secret-hunter8" not in out
    assert secret_pat not in out
    assert "correct horse battery staple" not in out
    assert "hunter2" not in out
    assert benign in out
    assert "[redacted]" in out

    assert main(_argv(root, "report", "--status", "failed")) == 0
    out = capsys.readouterr().out
    assert "category=timeout" in out
    assert f"completed {completed.id}" not in out
    assert "[scheduled]" in out and "[memory] 1 note(s)" in out


@pytest.mark.parametrize(
    ("header", "secret"),
    [
        ("Authorization: Bearer bearer-hunter5", "bearer-hunter5"),
        ("Authorization: Token token-hunter12", "token-hunter12"),
        ("Authorization: JWT jwt-hunter13", "jwt-hunter13"),
        (
            "Authorization: AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE/20260101 "
            "Signature=aws-signature-hunter14",
            "aws-signature-hunter14",
        ),
        ("Authorization: Digest digest-hunter16", "digest-hunter16"),
        ("Authorization: ApiKey api-hunter17", "api-hunter17"),
        ("Authorization: Custom custom-hunter18", "custom-hunter18"),
        ("Proxy-Authorization: Token proxy-hunter15", "proxy-hunter15"),
    ],
)
def test_report_redacts_authorization_schemes(
    tmp_path: Path, capsys: CaptureFixture[str], header: str, secret: str
) -> None:
    root = _root(tmp_path)
    with WorkStore(root / "data" / "work.db") as store:
        item = store.accept("auth", idempotency_key="report-auth")
        store.mark(item.id, WorkStatus.RUNNING, increment_attempt=True)
        store.mark(item.id, WorkStatus.COMPLETED, result_summary=header)
    assert main(_argv(root, "report")) == 0
    out = capsys.readouterr().out
    assert secret not in out
    assert "[redacted]" in out


def test_report_redacts_truncated_pem(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    long_pem = (
        "-----BEGIN RSA PRIVATE KEY-----\n"
        + "MIIB"
        + "x" * 400
        + "\n"
        + "-----END RSA PRIVATE KEY-----"
    )
    with WorkStore(root / "data" / "work.db") as store:
        item = store.accept("pem", idempotency_key="report-pem")
        store.mark(item.id, WorkStatus.RUNNING, increment_attempt=True)
        store.mark(
            item.id,
            WorkStatus.COMPLETED,
            result_summary=("prefix " + long_pem)[:200],
        )
    assert main(_argv(root, "report")) == 0
    out = capsys.readouterr().out
    assert "-----BEGIN RSA PRIVATE KEY-----" not in out
    assert "MIIB" not in out
    assert "[redacted]" in out


@pytest.mark.parametrize(
    ("summary", "secret"),
    [
        ("password: | # comment\n  comment-hunter", "comment-hunter"),
        ("password: |2\n  indent-hunter", "indent-hunter"),
        (
            "password: |\n  first-hunter\n\n  second-hunter",
            "second-hunter",
        ),
        ("password: >\n  folded-hunter", "folded-hunter"),
    ],
)
def test_report_redacts_yaml_block_scalar_variants(
    tmp_path: Path, capsys: CaptureFixture[str], summary: str, secret: str
) -> None:
    root = _root(tmp_path)
    with WorkStore(root / "data" / "work.db") as store:
        item = store.accept("yaml", idempotency_key="report-yaml")
        store.mark(item.id, WorkStatus.RUNNING, increment_attempt=True)
        store.mark(item.id, WorkStatus.COMPLETED, result_summary=summary)
    assert main(_argv(root, "report")) == 0
    out = capsys.readouterr().out
    assert secret not in out
    assert "[redacted]" in out


def test_report_rejects_junction_memory_root(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    workspace = root / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside-report-memory"
    outside.mkdir()
    if not _link_dir(workspace / "memory", outside):
        pytest.skip("directory links are not available on this host")

    assert main(_argv(root, "report")) == 1
    err = capsys.readouterr().err
    assert "memory root" in err
    assert not (outside / "topics").exists()
    assert not (outside / "versions").exists()


def test_run_processes_due_schedule_and_records_result(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    now = datetime.now(UTC)
    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        schedule = schedules.add(
            "整理计划任务",
            kind=ScheduleKind.AT,
            series_key="cli-schedule",
            at_time=(now - timedelta(hours=1)).isoformat(),
            timezone="UTC",
            now=now - timedelta(hours=2),
        )
    bindings = make_models(make_sequence_model([AIMessage(content="计划完成")]))

    capsys.readouterr()
    assert main(_argv(root, "run"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "completed" in out
    assert "1 item(s) processed" in out
    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        updated = schedules.get(schedule.id)
    assert updated is not None
    assert updated.last_status == "ok"
    assert updated.last_result == "计划完成"
    assert updated.enabled is False
    assert updated.next_run_at is None


def test_schedule_cli_round_trip(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    root = _root(tmp_path)
    assert (
        main(
            _argv(
                root,
                "schedule",
                "add",
                "整理周报",
                "--cron",
                "0 9 * * 1",
                "--tz",
                "Asia/Shanghai",
                "--key",
                "weekly",
                "--deadline",
                "30",
            )
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "schedule: added" in out and "kind=cron" in out
    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        item = schedules.get_by_series_key("weekly")
    assert item is not None
    schedule_id = item.id
    assert item.deadline_seconds == 30

    assert main(_argv(root, "schedule", "list")) == 0
    out = capsys.readouterr().out
    assert schedule_id in out and "kind=cron" in out and "schedule: 1 plan(s)" in out

    assert main(_argv(root, "schedule", "show", schedule_id)) == 0
    out = capsys.readouterr().out
    assert "series_key=weekly" in out
    assert "timezone=Asia/Shanghai" in out
    assert "cron=0 9 * * 1" in out
    assert "deadline=30" in out
    assert "created=" in out and "updated=" in out

    assert main(_argv(root, "schedule", "pause", schedule_id)) == 0
    assert main(_argv(root, "schedule", "pause", schedule_id)) == 0
    capsys.readouterr()
    assert main(_argv(root, "schedule", "list")) == 0
    assert "schedule: none" in capsys.readouterr().out
    assert main(_argv(root, "schedule", "list", "--all")) == 0
    assert schedule_id in capsys.readouterr().out

    assert main(_argv(root, "schedule", "resume", schedule_id)) == 0
    assert main(_argv(root, "schedule", "remove", schedule_id)) == 0
    assert main(_argv(root, "schedule", "remove", schedule_id)) == 0
    out = capsys.readouterr().out
    assert "already absent" in out


def test_schedule_cli_requires_exactly_one_kind(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    with pytest.raises(SystemExit) as missing:
        main(_argv(root, "schedule", "add", "x", "--tz", "UTC"))
    assert missing.value.code == 1
    with pytest.raises(SystemExit) as two_kinds:
        main(
            _argv(
                root,
                "schedule",
                "add",
                "x",
                "--at",
                "2099-01-01T00:00:00+00:00",
                "--every",
                "60",
                "--tz",
                "UTC",
            )
        )
    assert two_kinds.value.code == 1


def test_schedule_cli_rejects_invalid_plan_and_duplicate_key(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    assert (
        main(
            _argv(
                root,
                "schedule",
                "add",
                "past",
                "--at",
                "2000-01-01T00:00:00+00:00",
                "--tz",
                "UTC",
            )
        )
        == 1
    )
    assert "schedule_invalid" in capsys.readouterr().err
    assert (
        main(
            _argv(
                root,
                "schedule",
                "add",
                "bad cron",
                "--cron",
                "61 9 * * *",
                "--tz",
                "UTC",
            )
        )
        == 1
    )
    assert "schedule_invalid" in capsys.readouterr().err
    assert (
        main(
            _argv(
                root,
                "schedule",
                "add",
                "bad tz",
                "--every",
                "60",
                "--tz",
                "Not/AZone",
            )
        )
        == 1
    )
    assert "schedule_timezone" in capsys.readouterr().err
    assert (
        main(
            _argv(
                root,
                "schedule",
                "add",
                "dup",
                "--every",
                "60",
                "--tz",
                "UTC",
                "--key",
                "dup",
            )
        )
        == 0
    )
    capsys.readouterr()
    assert (
        main(
            _argv(
                root,
                "schedule",
                "add",
                "dup again",
                "--every",
                "60",
                "--tz",
                "UTC",
                "--key",
                "dup",
            )
        )
        == 1
    )
    assert "schedule_duplicate" in capsys.readouterr().err


def test_schedule_cli_rejects_empty_key_and_completed_at_resume(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    assert (
        main(
            _argv(
                root,
                "schedule",
                "add",
                "empty",
                "--every",
                "60",
                "--tz",
                "UTC",
                "--key",
                "",
            )
        )
        == 1
    )
    assert "schedule_invalid" in capsys.readouterr().err

    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        plan = schedules.add(
            "once",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time="2099-01-01T00:00:00+00:00",
            timezone="UTC",
            now=datetime(2026, 1, 1, tzinfo=UTC),
        )
        schedules.record_result(plan.id, status="ok")
    assert main(_argv(root, "schedule", "resume", plan.id)) == 1
    assert "schedule_invalid" in capsys.readouterr().err


def test_schedule_resume_reconciles_at_terminal_writeback(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    data = root / "data"
    due = datetime(2026, 1, 1, 1, tzinfo=UTC)
    with (
        ScheduleStore(data / "schedules.db") as schedules,
        WorkStore(data / "work.db") as work,
    ):
        plan = schedules.add(
            "once",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time=due.isoformat(),
            timezone="UTC",
            now=due - timedelta(hours=1),
        )
        [item] = ScheduleService(schedules, work).tick(now=due)
        schedules.pause(plan.id)
        work.mark(item.id, WorkStatus.RUNNING)
        terminal = work.mark(item.id, WorkStatus.FAILED, failure_category="boom")

    assert main(_argv(root, "schedule", "resume", plan.id)) == 1
    assert "at plan already completed" in capsys.readouterr().err
    with ScheduleStore(data / "schedules.db") as schedules:
        result = schedules.get(plan.id)
        assert result is not None and not result.enabled
        assert result.last_error == "boom" and result.last_run_at == terminal.updated_at
    with WorkStore(data / "work.db") as work:
        assert work.list_all() == [terminal]


@pytest.mark.parametrize(
    ("kind", "schedule_args"),
    [
        (ScheduleKind.EVERY, {"every_seconds": 60.0}),
        (ScheduleKind.CRON, {"cron_expr": "0 9 * * *"}),
    ],
)
def test_recurring_schedule_resume_does_not_open_work_store(
    tmp_path: Path,
    kind: ScheduleKind,
    schedule_args: dict[str, Any],
) -> None:
    root = _root(tmp_path)
    data = root / "data"
    with ScheduleStore(data / "schedules.db") as schedules:
        plan = schedules.add(
            "repeat", kind=kind, series_key="repeat", timezone="UTC", **schedule_args
        )
        schedules.pause(plan.id)
    (data / "work.db").mkdir()

    assert main(_argv(root, "schedule", "resume", plan.id)) == 0
    with ScheduleStore(data / "schedules.db") as schedules:
        resumed = schedules.get(plan.id)
        assert resumed is not None and resumed.enabled


def test_accept_rejects_extreme_due_stably(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    assert (
        main(
            _argv(
                root,
                "accept",
                "extreme",
                "--key",
                "extreme",
                "--due",
                "9999-12-31T23:59:59-23:59",
            )
        )
        == 1
    )
    assert "--due" in capsys.readouterr().err


def test_due_listing_redacts_secret_goal(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    secret = "sk-" + "d" * 24
    assert main(_argv(root, "accept", f"goal {secret}", "--key", "secret-goal")) == 0
    capsys.readouterr()
    assert main(_argv(root, "due")) == 0
    out = capsys.readouterr().out
    assert secret not in out
    assert "[redacted]" in out


def test_schedule_show_and_list_redact_fields(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    secret_sk = "sk-" + "e" * 24
    secret_ghp = "ghp_" + "f" * 24
    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        plan = schedules.add(
            f"goal {secret_sk}",
            kind=ScheduleKind.EVERY,
            series_key="redacted-plan",
            every_seconds=3600,
            timezone="UTC",
            now=datetime(2026, 1, 1, tzinfo=UTC),
        )
        schedules.record_result(
            plan.id,
            status="error",
            result=f"result {secret_ghp}",
            error=f"error {secret_sk}",
            when=datetime(2026, 1, 1, 1, tzinfo=UTC),
        )
    assert main(_argv(root, "schedule", "show", plan.id)) == 0
    show_out = capsys.readouterr().out
    assert secret_sk not in show_out
    assert secret_ghp not in show_out
    assert "[redacted]" in show_out
    assert main(_argv(root, "schedule", "list", "--all")) == 0
    list_out = capsys.readouterr().out
    assert secret_sk not in list_out
    assert "[redacted]" in list_out


def test_accept_normalizes_due_to_utc(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    assert (
        main(
            _argv(
                root,
                "accept",
                "due",
                "--key",
                "due-key",
                "--due",
                "2026-12-07T09:00:00+08:00",
            )
        )
        == 0
    )
    capsys.readouterr()
    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("due-key")
    assert item is not None
    assert item.due_at == "2026-12-07T01:00:00+00:00"


def test_schedule_cli_missing_show_pause_and_remove_behavior(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "schedule", "show", "missing")) == 1
    assert "schedule_invalid" in capsys.readouterr().err
    assert main(_argv(root, "schedule", "pause", "missing")) == 1
    assert main(_argv(root, "schedule", "resume", "missing")) == 1
    assert main(_argv(root, "schedule", "remove", "missing")) == 0
    assert "already absent" in capsys.readouterr().out


def test_schedule_cli_defaults_key_and_local_timezone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "spawn_join_personal_agent.schedule.tzlocal.get_localzone",
        lambda: ZoneInfo("Asia/Shanghai"),
    )
    root = _root(tmp_path)
    assert main(_argv(root, "schedule", "add", "默认", "--every", "3600")) == 0
    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        items = schedules.list_all()
    assert len(items) == 1
    assert items[0].timezone == "Asia/Shanghai"
    assert len(items[0].series_key) == 32


def test_serve_ticks_due_schedule_and_records_result(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    now = datetime.now(UTC)
    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        schedule = schedules.add(
            "serve 计划任务",
            kind=ScheduleKind.AT,
            series_key="serve-schedule",
            at_time=(now - timedelta(hours=1)).isoformat(),
            timezone="UTC",
            now=now - timedelta(hours=2),
        )
    bindings = make_models(make_sequence_model([AIMessage(content="serve 完成")]))

    capsys.readouterr()
    assert (
        main(
            _argv(root, "serve", "--max-cycles", "1", "--poll-interval", "0.01"),
            bindings=bindings,
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "completed" in out
    assert "serve: 1 cycle(s), 1 item(s) processed" in out
    with ScheduleStore(root / "data" / "schedules.db") as schedules:
        updated = schedules.get(schedule.id)
    assert updated is not None
    assert updated.last_status == "ok"
    assert updated.last_result == "serve 完成"
    assert updated.enabled is False


def test_serve_bounded_smoke_with_injected_bindings(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "accept", "总结一句话", "--key", "k1")) == 0
    capsys.readouterr()

    bindings = make_models(make_sequence_model([AIMessage(content="整理完成：1 项")]))

    assert (
        main(
            _argv(root, "serve", "--max-cycles", "1", "--poll-interval", "0.01"),
            bindings=bindings,
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "completed" in out
    assert "serve: 1 cycle(s), 1 item(s) processed" in out


def test_serve_rejects_invalid_poll_interval(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "serve", "--poll-interval", "0")) == 1
    err = capsys.readouterr().err
    assert "--poll-interval" in err


def test_serve_rejects_zero_cycles(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    root = _root(tmp_path)
    assert main(_argv(root, "serve", "--max-cycles", "0")) == 1
    err = capsys.readouterr().err
    assert "--max-cycles" in err


def test_serve_stops_when_event_is_set(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
) -> None:
    root = _root(tmp_path)
    config = AppConfig(
        data_dir=root / "data",
        workspace_root=root / "workspace",
        model_catalog_path=root / "model.yaml",
    )
    bindings = make_models(make_sequence_model([]))
    args = argparse.Namespace(
        max_concurrency=1,
        deadline=None,
        supervisor_model="supervisor",
        worker_model="worker",
        poll_interval=0.01,
        max_cycles=None,
    )
    stop = asyncio.Event()
    stop.set()
    assert asyncio.run(_serve(config, bindings, args, stop=stop)) == 0


def test_memory_cli_round_trip(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    root = _root(tmp_path)
    store = MemoryStore(root / "workspace" / "memory")
    note = store.write("user", "CLI note", "first body", source_session="chat").note

    assert main(_argv(root, "memory", "list")) == 0
    out = capsys.readouterr().out
    assert f"{note.id} user CLI note" in out
    assert "1 note(s)" in out

    assert main(_argv(root, "memory", "show", note.id)) == 0
    out = capsys.readouterr().out
    assert "schema_version: 1" in out
    assert "first body" in out

    store.write("user", "CLI note", "second body")
    assert main(_argv(root, "memory", "history", note.id)) == 0
    out = capsys.readouterr().out
    assert "v2" in out
    assert "v1" in out
    assert "2 version(s)" in out

    assert main(_argv(root, "memory", "rollback", note.id, "--version", "1")) == 0
    out = capsys.readouterr().out
    assert "as v3" in out
    assert store.read(note.id).body == "first body"

    assert main(_argv(root, "memory", "path", note.id)) == 0
    out = capsys.readouterr().out.strip()
    assert Path(out).is_file()

    assert main(_argv(root, "memory", "delete", note.id, "--purge")) == 0
    out = capsys.readouterr().out
    assert "purged" in out
    assert main(_argv(root, "memory", "show", note.id)) == 1
    err = capsys.readouterr().err
    assert "memory_not_found" in err


def test_memory_cli_rejects_invalid_version_and_missing_note(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    store = MemoryStore(root / "workspace" / "memory")
    note = store.write("user", "CLI invalid", "body").note

    assert main(_argv(root, "memory", "rollback", note.id, "--version", "0")) == 1
    err = capsys.readouterr().err
    assert "memory_history" in err

    assert main(_argv(root, "memory", "rollback", note.id, "--version", "99")) == 1
    err = capsys.readouterr().err
    assert "memory_history" in err

    assert main(_argv(root, "memory", "show", "user-missing")) == 1
    err = capsys.readouterr().err
    assert "memory_not_found" in err

    assert main(_argv(root, "memory", "history", "user-missing")) == 1
    err = capsys.readouterr().err
    assert "memory_not_found" in err

    assert main(_argv(root, "memory", "path", "user-missing")) == 1
    err = capsys.readouterr().err
    assert "memory_not_found" in err


def test_memory_cli_does_not_require_model_catalog(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = tmp_path / "bare"
    root.mkdir()

    assert main(_argv(root, "memory", "list")) == 0
    out = capsys.readouterr().out
    assert "0 note(s)" in out


def test_memory_cli_rejects_junction_memory_root(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    root = _root(tmp_path)
    workspace = root / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside-memory"
    outside.mkdir()
    if not _link_dir(workspace / "memory", outside):
        pytest.skip("directory links are not available on this host")

    assert main(_argv(root, "memory", "list")) == 1
    err = capsys.readouterr().err
    assert "memory root" in err
    assert not (outside / "MEMORY.md").exists()


def test_mcp_list_not_configured(tmp_path: Path, capsys: CaptureFixture[str]) -> None:
    root = _root(tmp_path)

    assert main(_argv(root, "mcp", "list")) == 0
    out = capsys.readouterr().out
    assert "mcp: not configured" in out


def test_mcp_list_uses_safe_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    (root / "mcp.json").write_text('{"mcpServers": {}}', encoding="utf-8")
    monkeypatch.setattr(
        "spawn_join_personal_agent.cli.open_mcp",
        _mcp_opener(_mcp_tools()),
    )

    assert main(_argv(root, "mcp", "list")) == 0
    out = capsys.readouterr().out
    assert "service local required=yes status=loaded tools=1" in out
    assert "mcp: ready (1 tools)" in out


def test_mcp_list_degraded_exits_zero(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    (root / "mcp.json").write_text('{"mcpServers": {}}', encoding="utf-8")
    monkeypatch.setattr(
        "spawn_join_personal_agent.cli.open_mcp",
        _mcp_opener(_mcp_tools(status="degraded", required=False)),
    )

    assert main(_argv(root, "mcp", "list")) == 0
    out = capsys.readouterr().out
    assert "required=no" in out
    assert "code=timeout" in out
    assert "1 failed optional" in out


def test_mcp_list_required_failure_exits_one(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    (root / "mcp.json").write_text('{"mcpServers": {}}', encoding="utf-8")

    report = _mcp_tools(status="degraded").report

    @asynccontextmanager
    async def failing(path: Path) -> AsyncGenerator[McpTools, None]:
        del path
        load_error = McpLoadError("local", "connect", "timeout", report)
        raise HostMcpError(str(load_error)) from load_error
        yield _mcp_tools()  # pragma: no cover

    def opener(path: Path) -> AbstractAsyncContextManager[McpTools]:
        del path
        return failing(Path())

    monkeypatch.setattr("spawn_join_personal_agent.cli.open_mcp", opener)
    assert main(_argv(root, "mcp", "list")) == 1
    captured = capsys.readouterr()
    assert "service local" in captured.out
    assert "code=timeout" in captured.out
    assert "MCP service" in captured.err


def test_mcp_list_without_model_catalog(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = tmp_path / "bare"
    root.mkdir()
    (root / "mcp.json").write_text('{"mcpServers": {}}', encoding="utf-8")
    monkeypatch.setattr(
        "spawn_join_personal_agent.cli.open_mcp",
        _mcp_opener(_mcp_tools()),
    )

    assert main(_argv(root, "mcp", "list")) == 0
    out = capsys.readouterr().out
    assert "mcp: ready" in out


def test_mcp_list_missing_extra_hint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    (root / "mcp.json").write_text('{"mcpServers": {}}', encoding="utf-8")

    @asynccontextmanager
    async def failing(path: Path) -> AsyncGenerator[McpTools, None]:
        del path
        raise HostMcpError("MCP support: install spawn-join-personal-agent[mcp]")
        yield _mcp_tools()  # pragma: no cover

    def opener(path: Path) -> AbstractAsyncContextManager[McpTools]:
        del path
        return failing(Path())

    monkeypatch.setattr("spawn_join_personal_agent.cli.open_mcp", opener)
    assert main(_argv(root, "mcp", "list")) == 1
    err = capsys.readouterr().err
    assert "spawn-join-personal-agent[mcp]" in err


def test_chat_completes_and_persists_turn(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    _feed_input(monkeypatch, ["", "hi", "/exit"])
    bindings = make_models(make_sequence_model([AIMessage(content="hello")]))

    assert main(_argv(root, "chat", "--thread", "t-chat"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "chat: thread=t-chat" in out
    assert "hello" in out

    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("chat:t-chat:1")
        assert item is not None
        assert item.status is WorkStatus.COMPLETED
        assert item.thread_id == "t-chat"
        assert item.result_summary == "hello"
        assert store.count_by_status(WorkStatus.COMPLETED) == 1


def test_chat_eof_and_exit_command_return_zero(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(tmp_path)
    bindings = make_models(make_sequence_model([AIMessage(content="unused")]))

    _feed_input(monkeypatch, [])
    assert main(_argv(root, "chat", "--thread", "t-eof"), bindings=bindings) == 0

    _feed_input(monkeypatch, ["/exit"])
    assert main(_argv(root, "chat", "--thread", "t-exit"), bindings=bindings) == 0

    with WorkStore(root / "data" / "work.db") as store:
        assert store.list_all() == []


def test_chat_inline_approve_executes_action(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    _feed_input(monkeypatch, ["write a note", "a", "/exit"])
    bindings = make_models(
        make_sequence_model([_write_call(), AIMessage(content="done")])
    )

    assert main(_argv(root, "chat", "--thread", "t-approve"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "write_file" in out
    assert "approved" in out
    assert "done" in out
    assert (root / "workspace" / "notes.txt").read_text(encoding="utf-8") == "note"

    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("chat:t-approve:1")
        assert item is not None
        assert item.status is WorkStatus.COMPLETED
        assert store.count_by_status(WorkStatus.COMPLETED) == 1


def test_chat_inline_reject_does_not_execute(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    _feed_input(monkeypatch, ["write a note", "r", "/exit"])
    bindings = make_models(
        make_sequence_model([_write_call(), AIMessage(content="not used")])
    )

    assert main(_argv(root, "chat", "--thread", "t-reject"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "rejected" in out
    assert not (root / "workspace" / "notes.txt").exists()

    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("chat:t-reject:1")
        assert item is not None
        assert item.status is WorkStatus.FAILED
        assert item.failure_category == "rejected"


def test_chat_auto_approve_tool_executes_only_named_tool(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    bindings = make_models(
        make_sequence_model([_write_call(), AIMessage(content="done")])
    )
    _feed_input(monkeypatch, ["write a note", "/exit"])

    assert (
        main(
            _argv(
                root,
                "chat",
                "--thread",
                "t-auto-approve",
                "--auto-approve-tool",
                "write_file",
            ),
            bindings=bindings,
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "auto-approve: write_file" in out
    assert "approval required" not in out
    assert (root / "workspace" / "notes.txt").read_text(encoding="utf-8") == "note"

    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("chat:t-auto-approve:1")
        assert item is not None
        assert item.status is WorkStatus.COMPLETED


def test_chat_auto_approve_other_tool_keeps_write_file_gated(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    bindings = make_models(
        make_sequence_model([_write_call(), AIMessage(content="done")])
    )
    _feed_input(monkeypatch, ["write a note", "r", "/exit"])

    assert (
        main(
            _argv(
                root, "chat", "--thread", "t-auto-other", "--auto-approve-tool", "other"
            ),
            bindings=bindings,
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "auto-approve: none" in out
    assert "rejected" in out
    assert not (root / "workspace" / "notes.txt").exists()


def test_chat_pending_approval_survives_restart(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    first_bindings = make_models(
        make_sequence_model([_write_call(), AIMessage(content="done")])
    )
    _feed_input(monkeypatch, ["write a note"])
    assert (
        main(_argv(root, "chat", "--thread", "t-restart"), bindings=first_bindings) == 0
    )
    capsys.readouterr()

    with ApprovalBook(root / "data" / "approvals.db") as book:
        pending = book.pending()
        assert len(pending) == 1
        record_id = pending[0].id

    assert not (root / "workspace" / "notes.txt").exists()

    second_bindings = make_models(make_sequence_model([AIMessage(content="done")]))
    _feed_input(monkeypatch, ["a", "/exit"])
    assert (
        main(_argv(root, "chat", "--thread", "t-restart"), bindings=second_bindings)
        == 0
    )
    out = capsys.readouterr().out
    assert "approval required" in out
    assert "approved" in out
    assert (root / "workspace" / "notes.txt").read_text(encoding="utf-8") == "note"

    with ApprovalBook(root / "data" / "approvals.db") as book:
        record = book.get(record_id)
        assert record is not None
        assert record.decision == "approved"


def test_chat_sigint_returns_130(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    bindings = make_models(make_sequence_model([AIMessage(content="unused")]))

    def interrupt(prompt: str = "") -> str:
        del prompt
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)

    assert main(_argv(root, "chat", "--thread", "t-sigint"), bindings=bindings) == 130
    err = capsys.readouterr().err
    assert "chat interrupted" in err


def test_chat_approval_resume_failure_persists_and_exits_one(
    tmp_path: Path,
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    bindings = make_models(_ScriptedModel(responses=[_write_call()], fail_after=1))
    _feed_input(monkeypatch, ["write a note", "a", "/exit"])

    assert (
        main(_argv(root, "chat", "--thread", "t-resume-fail"), bindings=bindings) == 1
    )
    captured = capsys.readouterr()
    assert "turn failed" in captured.err
    assert (root / "workspace" / "notes.txt").read_text(encoding="utf-8") == "note"

    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("chat:t-resume-fail:1")
        assert item is not None
        assert item.status is WorkStatus.FAILED
        assert item.failure_category is not None


def test_at_plan_disables_when_approval_resume_fails(
    tmp_path: Path,
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    data = root / "data"
    with ScheduleStore(data / "schedules.db") as schedules:
        plan = schedules.add(
            "write a note",
            kind=ScheduleKind.AT,
            series_key="once",
            at_time="2026-01-01T01:00:00+00:00",
            timezone="UTC",
            now=datetime(2026, 1, 1, tzinfo=UTC),
        )
    bindings = make_models(_ScriptedModel(responses=[_write_call()], fail_after=1))
    assert main(_argv(root, "run"), bindings=bindings) == 0
    with ApprovalBook(data / "approvals.db") as book:
        [record] = book.pending()

    assert main(_argv(root, "approve", "--record", record.id), bindings=bindings) == 1
    assert "approve: work failed: LLMCallError" in capsys.readouterr().err
    with ScheduleStore(data / "schedules.db") as schedules:
        result = schedules.get(plan.id)
        assert result is not None and not result.enabled and result.next_run_at is None
        assert result.last_status == "error"
        assert result.last_error == "LLMCallError"
    with WorkStore(data / "work.db") as store:
        [failed] = store.list_all()
        assert failed.id == record.work_item_id and failed.status is WorkStatus.FAILED

    assert main(_argv(root, "run"), bindings=bindings) == 0
    assert "0 item(s) processed" in capsys.readouterr().out
    with WorkStore(data / "work.db") as store:
        assert store.list_all() == [failed]


def test_chat_initial_turn_failure_returns_one(
    tmp_path: Path,
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    bindings = make_models(_ScriptedModel(responses=[], fail_after=0))
    _feed_input(monkeypatch, ["fail", "/exit"])

    assert main(_argv(root, "chat", "--thread", "t-fail"), bindings=bindings) == 1
    err = capsys.readouterr().err
    assert "turn failed" in err

    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("chat:t-fail:1")
        assert item is not None
        assert item.status is WorkStatus.FAILED


def test_chat_stale_pending_is_closed_without_transition(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    with (
        WorkStore(root / "data" / "work.db") as store,
        ApprovalBook(root / "data" / "approvals.db") as book,
    ):
        item = store.accept(
            "stale", idempotency_key="chat:t-stale:1", thread_id="t-stale"
        )
        store.mark(item.id, WorkStatus.RUNNING)
        record = pause_for_approval(
            store,
            book,
            work_item_id=item.id,
            thread_id="t-stale",
            interrupt=PendingInterrupt(
                id="int-stale",
                value={"action_requests": [{"name": "write_file", "args": {}}]},
            ),
        )
        store.mark(item.id, WorkStatus.FAILED, failure_category="test")

    bindings = make_models(make_sequence_model([AIMessage(content="unused")]))
    _feed_input(monkeypatch, ["/exit"])
    assert main(_argv(root, "chat", "--thread", "t-stale"), bindings=bindings) == 0
    out = capsys.readouterr().out
    assert "closed stale approval" in out

    with ApprovalBook(root / "data" / "approvals.db") as book:
        stored = book.get(record.id)
        assert stored is not None
        assert stored.decision == "rejected"
    with WorkStore(root / "data" / "work.db") as store:
        item = store.get_by_idempotency_key("chat:t-stale:1")
        assert item is not None
        assert item.status is WorkStatus.FAILED
        assert item.failure_category == "test"


def test_chat_exit_at_approval_prompt_leaves_pending(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = _root(tmp_path)
    bindings = make_models(
        make_sequence_model([_write_call(), AIMessage(content="unused")])
    )
    _feed_input(monkeypatch, ["write a note", "/exit"])

    assert (
        main(_argv(root, "chat", "--thread", "t-exit-approval"), bindings=bindings) == 0
    )
    with ApprovalBook(root / "data" / "approvals.db") as book:
        assert len(book.pending()) == 1
    assert not (root / "workspace" / "notes.txt").exists()


def test_chat_rejects_empty_thread(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
    capsys: CaptureFixture[str],
) -> None:
    root = _root(tmp_path)
    bindings = make_models(make_sequence_model([AIMessage(content="unused")]))

    assert main(_argv(root, "chat", "--thread", ""), bindings=bindings) == 1
    err = capsys.readouterr().err
    assert "--thread" in err
