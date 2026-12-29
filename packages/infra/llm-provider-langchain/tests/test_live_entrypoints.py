"""Verify the IDE and CI entry points consume the same live test contract."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from spawn_join_llm_provider import ProtocolKind, ResponsesOptions
from spawn_join_llm_provider_langchain import ModelCatalog

_REPOSITORY = Path(__file__).resolve().parents[4]
_PACKAGE = _REPOSITORY / "packages/infra/llm-provider-langchain"
_WORKFLOW = _REPOSITORY / ".github/workflows/llm-provider-live.yml"


def test_zed_live_task_selects_current_case_without_overriding_gutter() -> None:
    tasks = json.loads((_REPOSITORY / ".zed/tasks.json").read_text(encoding="utf-8"))
    task = next(task for task in tasks if task["label"] == "LLM live: current test")
    assert task["command"] == "uv"
    assert task["cwd"] == "$ZED_WORKTREE_ROOT"
    assert task["allow_concurrent_runs"] is False
    assert task["use_new_terminal"] is False
    assert not task.get("tags")
    assert not task.get("env")
    args = task["args"]
    assert args[:3] == ["run", "--locked", "--no-sync"]
    assert args[args.index("--project") + 1] == "packages/infra/llm-provider-langchain"
    assert "--no-env-file" in args
    assert (
        args[args.index("--live-env-file") + 1]
        == "$ZED_WORKTREE_ROOT/packages/infra/llm-provider-langchain/.env"
    )
    assert (
        args[args.index("--live-model-file") + 1]
        == "$ZED_WORKTREE_ROOT/packages/infra/llm-provider-langchain/tests/live/model.local.yaml"
    )
    target = "$ZED_CUSTOM_PYTHON_TEST_TARGET"
    assert target in args
    assert "--run-live" in args and "--live-single" in args
    assert args[args.index("-m") + 1] == "live"

    [debug] = json.loads((_REPOSITORY / ".zed/debug.json").read_text(encoding="utf-8"))
    assert debug["adapter"] == "Debugpy" and debug["request"] == "launch"
    assert debug["module"] == "pytest"
    assert debug["python"] == "$ZED_CUSTOM_PYTHON_ACTIVE_ZED_TOOLCHAIN"
    assert debug["justMyCode"] is False
    assert debug["cwd"] == task["cwd"] and not debug.get("env")
    assert debug["args"] == args[args.index(target) :]


def test_ci_live_calls_are_manual_scoped_and_serial() -> None:
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    assert set(workflow["on"]) == {"workflow_dispatch"}
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert inputs["protocol"]["options"] == [
        protocol.value for protocol in ProtocolKind
    ]
    assert inputs["model"]["required"] is True
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["concurrency"]["cancel-in-progress"] is False
    job = workflow["jobs"]["live"]
    guard = next(
        step for step in job["steps"] if step.get("id") == "require-trusted-ref"
    )
    assert "github.event.repository.default_branch" in guard["env"]["TRUSTED_REF"]
    assert '"$GITHUB_REF"' in guard["run"] and '"$TRUSTED_REF"' in guard["run"]
    assert "exit 1" in guard["run"]
    assert job["environment"] == "llm-live"
    assert (
        job["defaults"]["run"]["working-directory"]
        == "packages/infra/llm-provider-langchain"
    )
    run = next(step for step in job["steps"] if step.get("id") == "run-live")
    secret = run["env"]["LIVE_API_KEY"]
    assert (
        "secrets[inputs.protocol == 'anthropic_messages' && 'ANTHROPIC_API_KEY' || 'OPENAI_API_KEY']"
        in secret
    )
    assert '"tests/live/test_live_invoke.py::test_${LIVE_PROTOCOL}"' in run["run"]
    assert '"tests/live/test_live_streaming.py::test_${LIVE_PROTOCOL}"' in run["run"]
    assert "--run-live" in run["run"]
    assert '--live-model-file "$LIVE_MODEL_FILE"' in run["run"]
    assert "LIVE_API_KEY" not in job.get("env", {})
    assert "LIVE_ENDPOINT" not in job.get("env", {})
    prepare = next(step for step in job["steps"] if step.get("id") == "prepare-live")
    assert "secrets[" in prepare["env"]["LIVE_ENDPOINT"]


@pytest.mark.parametrize("protocol", list(ProtocolKind))
def test_ci_config_generation_preserves_input_as_data(
    tmp_path: Path,
    protocol: ProtocolKind,
) -> None:
    workflow = yaml.safe_load(_WORKFLOW.read_text(encoding="utf-8"))
    step = next(
        step
        for step in workflow["jobs"]["live"]["steps"]
        if step.get("id") == "prepare-live"
    )
    script = step["run"].split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    model = 'model with spaces"; $(echo should-not-execute)'
    output = tmp_path / "generated model.yaml"
    environment = {
        key: value
        for key, value in os.environ.items()
        if key in {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP"}
    }
    environment.update(
        LIVE_PROTOCOL=protocol.value,
        LIVE_MODEL=model,
        LIVE_ENDPOINT="https://proxy.example.test/v1",
        LIVE_MODEL_FILE=str(output),
        LIVE_API_KEY="synthetic-ci-secret",
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=_PACKAGE,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    catalog = ModelCatalog.from_file(output, env_file=None)
    assert catalog.names == (protocol.value,)
    summary = catalog.get(protocol.value)
    assert summary.model == model
    assert summary.endpoint == environment["LIVE_ENDPOINT"]
    assert summary.protocol is protocol
    assert summary.timeout_seconds == 30
    assert summary.max_retries == 0
    assert summary.options is not None and summary.options.max_output_tokens == 256
    if isinstance(summary.options, ResponsesOptions):
        assert summary.options.store is False
    assert "synthetic-ci-secret" not in output.read_text(encoding="utf-8")
    assert "synthetic-ci-secret" not in result.stdout + result.stderr
