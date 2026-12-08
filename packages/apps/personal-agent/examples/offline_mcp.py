"""离线 MCP 演示：fixture、审批拒绝/批准、degraded 与 required 失败。

需要 ``[mcp]`` extra：
    uv sync --locked --extra mcp --directory packages/apps/personal-agent
    uv run --locked --extra mcp --directory packages/apps/personal-agent python examples/offline_mcp.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import BaseTool
from spawn_join_agent_deepagents import ModelBinding, ModelBindings, ModelPurpose
from spawn_join_personal_agent import (
    AppConfig,
    ApprovalBook,
    WorkStatus,
    WorkStore,
    main,
)
from spawn_join_personal_agent.approvals import apply_decision
from spawn_join_personal_agent.chat import run_chat_turn
from spawn_join_personal_agent.host import open_host_session


def _say(text: str) -> None:
    sys.stdout.write(text + "\n")


class ScriptedModel(BaseChatModel):
    responses: list[AIMessage]
    index: int = 0

    @property
    def _llm_type(self) -> str:
        return "offline-mcp-scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        del messages, stop, run_manager, kwargs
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


def _models(responses: list[AIMessage]) -> ModelBindings:
    model = ScriptedModel(responses=responses)
    return ModelBindings(
        catalog=None,
        bindings=(
            ModelBinding(ModelPurpose.SUPERVISOR, model=model),
            ModelBinding(ModelPurpose.WORKER, model=model),
            ModelBinding(
                ModelPurpose.SUMMARIZATION,
                inherit_from=ModelPurpose.SUPERVISOR,
            ),
        ),
    )


def _fixture_path() -> Path:
    return (
        Path(__file__).resolve().parents[4]
        / "packages/infra/agent-deepagents/tests/fixtures/mcp_server.py"
    )


def _write_config(
    root: Path,
    *,
    fail: bool = False,
    optional: bool = False,
) -> Path:
    record = root / "server.record"
    args = [str(_fixture_path()), str(record), "fixture"]
    if fail:
        args.append("--fail")
    server: dict[str, object] = {
        "command": sys.executable,
        "args": args,
    }
    python_path = os.environ.get("PYTHONPATH")
    if python_path:
        server["env"] = {"PYTHONPATH": python_path}
    payload: dict[str, object] = {"mcpServers": {"local": server}}
    if optional:
        payload["spawnJoin"] = {"optionalServers": ["local"]}
    path = root / "mcp.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _config(root: Path) -> AppConfig:
    catalog = root / "model.yaml"
    catalog.write_text("schema_version: 1\n", encoding="utf-8")
    return AppConfig(
        data_dir=root / "data",
        workspace_root=root / "workspace",
        model_catalog_path=catalog,
        mcp_config_path=root / "mcp.json",
    )


def _tool_call() -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "local_echo_value",
                "args": {"value": "hello"},
                "id": "call-mcp",
                "type": "tool_call",
            }
        ],
    )


async def _exercise_approval(root: Path, *, approve: bool) -> None:
    config = _config(root)
    calls = root / "server.calls"
    thread_id = "mcp-approve" if approve else "mcp-reject"
    with (
        WorkStore(config.data_dir / "work.db") as store,
        ApprovalBook(config.data_dir / "approvals.db") as book,
    ):
        session = await open_host_session(
            config,
            models=_models([_tool_call(), AIMessage(content="done")]),
        )
        try:
            result = await run_chat_turn(
                session,
                store,
                book,
                thread_id=thread_id,
                message="call the fixture tool",
            )
            assert result.status is WorkStatus.WAITING_APPROVAL
            assert result.approval is not None
            _say("waiting_approval")
            command = apply_decision(
                store,
                book,
                record_id=result.approval.id,
                work_item_id=result.work_item_id,
                approve=approve,
            )
            await session.assembly.graph.ainvoke(
                command,
                {"configurable": {"thread_id": thread_id}},
            )
        finally:
            await session.aclose()
    if approve:
        assert calls.is_file() and "hello" in calls.read_text(encoding="utf-8")
        _say("approved: tool executed")
    else:
        assert not calls.exists()
        _say("rejected: tool not executed")


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="spawn-join-mcp-") as temporary:
        root = Path(temporary)
        _write_config(root)
        assert main(["--root", str(root), "mcp", "list"]) == 0

        asyncio.run(_exercise_approval(root, approve=False))
        asyncio.run(_exercise_approval(root, approve=True))

        optional_root = root / "optional"
        optional_root.mkdir()
        _write_config(optional_root, fail=True, optional=True)
        assert main(["--root", str(optional_root), "mcp", "list"]) == 0
        _say("optional failure: degraded")

        required_root = root / "required"
        required_root.mkdir()
        _write_config(required_root, fail=True)
        assert main(["--root", str(required_root), "mcp", "list"]) == 1
        _say("required failure: exit 1")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_demo())
