"""MCP host policy tests using in-memory safe reports and fake tools."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import BaseTool, StructuredTool
from spawn_join_agent_deepagents import ModelBindings
from spawn_join_agent_deepagents.mcp import (
    McpConfigurationError,
    McpLoadError,
    McpLoadReport,
    McpServerReport,
    McpTools,
)
from spawn_join_personal_agent import AppConfig, ApprovalBook, WorkStatus, WorkStore
from spawn_join_personal_agent.approvals import apply_decision
from spawn_join_personal_agent.chat import run_chat_turn
from spawn_join_personal_agent.errors import HostMcpError
from spawn_join_personal_agent.host import open_host_session
from spawn_join_personal_agent.mcp_host import (
    MCP_INSTALL_HINT,
    approval_policy_for_mcp,
    mcp_configured,
    open_mcp,
    report_lines,
    summary_line,
    supervisor_tools,
    tool_names,
)


def _echo(text: str) -> str:
    return text


def _tool(name: str) -> BaseTool:
    return StructuredTool.from_function(
        _echo,
        name=name,
        description=f"Echo {name}",
    )


def _tools(
    *,
    names: tuple[str, ...] = ("remote_search",),
    status: str = "ready",
    servers: tuple[McpServerReport, ...] | None = None,
) -> McpTools:
    tools = tuple(_tool(name) for name in names)
    if servers is None:
        servers = (
            McpServerReport(
                name="local",
                required=True,
                status="loaded",
                tool_count=len(tools),
            ),
        )
    report = McpLoadReport(
        status=status,  # type: ignore[arg-type]
        servers=servers,
        tool_count=len(tools),
    )
    return McpTools(
        tools=tools,
        toolsets={"supervisor": tools},
        report=report,
    )


def test_mcp_configured_requires_an_existing_file(tmp_path: Path) -> None:
    config = tmp_path / "mcp.json"
    assert mcp_configured(None) is False
    assert mcp_configured(config) is False
    assert mcp_configured(tmp_path) is False
    config.write_text('{"mcpServers": {}}', encoding="utf-8")
    assert mcp_configured(config) is True


def test_supervisor_toolset_and_names() -> None:
    tools = _tools(names=("remote_search", "remote_write"))

    assert supervisor_tools(tools) == tools.tools_for("supervisor")
    assert tool_names(tools) == ("remote_search", "remote_write")


def test_approval_policy_gates_mcp_and_builtins_then_subtracts() -> None:
    tools = _tools()

    policy = approval_policy_for_mcp(tools)
    assert policy == {
        "write_file": True,
        "edit_file": True,
        "delete": True,
        "remote_search": True,
    }
    assert "memory_write" not in policy

    relaxed = approval_policy_for_mcp(
        tools, auto_approve=("remote_search", "write_file")
    )
    assert relaxed == {"edit_file": True, "delete": True}


def test_reserved_mcp_tool_names_are_rejected() -> None:
    for name in ("write_file", "edit_file", "delete", "memory_write", "memory_read"):
        tools = _tools(names=(name,))
        with pytest.raises(HostMcpError, match="conflicts with host tools"):
            supervisor_tools(tools)
        with pytest.raises(HostMcpError, match="conflicts with host tools"):
            approval_policy_for_mcp(tools)


def test_safe_report_lines_and_summary() -> None:
    servers = (
        McpServerReport(
            name="local",
            required=True,
            status="loaded",
            tool_count=2,
        ),
        McpServerReport(
            name="remote",
            required=False,
            status="failed",
            tool_count=0,
            error_stage="connect",
            error_code="timeout",
        ),
    )
    tools = _tools(names=("one", "two"), status="degraded", servers=servers)
    report = tools.report

    lines = report_lines(report)
    assert lines[0] == "service local required=yes status=loaded tools=2"
    assert "service remote required=no status=failed tools=0" in lines[1]
    assert "stage=connect" in lines[1]
    assert "code=timeout" in lines[1]
    assert "API_KEY" not in "\n".join(lines)
    assert summary_line(report) == "mcp: degraded (2 tools, 1 failed optional)"


def test_open_mcp_rejects_missing_file(tmp_path: Path) -> None:
    async def scenario() -> None:
        with pytest.raises(HostMcpError, match="does not exist"):
            async with open_mcp(tmp_path / "missing.json"):
                pass

    asyncio.run(scenario())


def test_real_stdio_fixture_loads_and_invokes(tmp_path: Path) -> None:
    _extra_available()
    fixture = (
        Path(__file__).resolve().parents[4]
        / "packages/infra/agent-deepagents/tests/fixtures/mcp_server.py"
    )
    record = tmp_path / "server.record"
    config_path = tmp_path / "mcp.json"
    server: dict[str, object] = {
        "command": sys.executable,
        "args": [str(fixture), str(record), "fixture"],
    }
    python_path = os.environ.get("PYTHONPATH")
    if python_path:
        server["env"] = {"PYTHONPATH": python_path}
    config_path.write_text(
        json.dumps({"mcpServers": {"local": server}}),
        encoding="utf-8",
    )

    async def scenario() -> None:
        async with open_mcp(config_path) as loaded:
            assert loaded.report.status == "ready"
            tool = next(
                item
                for item in supervisor_tools(loaded)
                if item.name.endswith("echo_value")
            )
            result = await tool.ainvoke({"value": "hello"})
            assert "fixture:hello" in str(result)
        assert record.is_file()

    asyncio.run(scenario())


def _fixture_path() -> Path:
    return (
        Path(__file__).resolve().parents[4]
        / "packages/infra/agent-deepagents/tests/fixtures/mcp_server.py"
    )


def _fixture_config(
    tmp_path: Path,
    *,
    fail: bool = False,
    optional: bool = False,
) -> Path:
    record = tmp_path / "server.record"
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
    path = tmp_path / "mcp.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _extra_available() -> None:
    pytest.importorskip("fastmcp")
    pytest.importorskip("mcp")
    pytest.importorskip("langchain.mcp")


def test_real_fixture_optional_failure_degrades(tmp_path: Path) -> None:
    _extra_available()

    async def scenario() -> None:
        config = _fixture_config(tmp_path, fail=True, optional=True)
        async with open_mcp(config) as loaded:
            assert loaded.report.status == "degraded"
            assert loaded.report.servers[0].status == "failed"
            assert loaded.report.servers[0].error_stage == "connect"

    asyncio.run(scenario())


def test_real_fixture_required_failure_raises(tmp_path: Path) -> None:
    _extra_available()

    async def scenario() -> None:
        config = _fixture_config(tmp_path, fail=True)
        with pytest.raises(HostMcpError) as error:
            async with open_mcp(config):
                pass
        assert isinstance(error.value.__cause__, McpLoadError)

    asyncio.run(scenario())


def test_real_fixture_tool_is_gated_and_reject_executes_nothing(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
) -> None:
    _extra_available()
    config_path = _fixture_config(tmp_path)
    catalog = tmp_path / "model.yaml"
    catalog.write_text("schema_version: 1\n", encoding="utf-8")
    config = AppConfig(
        data_dir=tmp_path / "data",
        workspace_root=tmp_path / "workspace",
        model_catalog_path=catalog,
        mcp_config_path=config_path,
    )
    call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "local_echo_value",
                "args": {"value": "blocked"},
                "id": "call-mcp-reject",
                "type": "tool_call",
            }
        ],
    )
    bindings: ModelBindings = make_models(
        make_sequence_model([call, AIMessage(content="done")])
    )
    calls = tmp_path / "server.calls"

    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            session = await open_host_session(config, models=bindings)
            try:
                assert session.spec.interrupt_on is not None
                assert session.spec.interrupt_on["local_echo_value"] is True
                result = await run_chat_turn(
                    session,
                    store,
                    book,
                    thread_id="mcp-reject",
                    message="call the tool",
                )
                assert result.status is WorkStatus.WAITING_APPROVAL
                assert result.approval is not None
                command = apply_decision(
                    store,
                    book,
                    record_id=result.approval.id,
                    work_item_id=result.work_item_id,
                    approve=False,
                )
                await session.assembly.graph.ainvoke(
                    command,
                    {"configurable": {"thread_id": "mcp-reject"}},
                )
                assert not calls.exists()
            finally:
                await session.aclose()

    asyncio.run(scenario())


def test_real_fixture_tool_approval_executes(
    tmp_path: Path,
    make_sequence_model: Callable[[list[AIMessage]], BaseChatModel],
    make_models: Callable[[BaseChatModel], ModelBindings],
) -> None:
    _extra_available()
    config_path = _fixture_config(tmp_path)
    catalog = tmp_path / "model.yaml"
    catalog.write_text("schema_version: 1\n", encoding="utf-8")
    config = AppConfig(
        data_dir=tmp_path / "data",
        workspace_root=tmp_path / "workspace",
        model_catalog_path=catalog,
        mcp_config_path=config_path,
    )
    call = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "local_echo_value",
                "args": {"value": "hello"},
                "id": "call-mcp-approve",
                "type": "tool_call",
            }
        ],
    )
    bindings: ModelBindings = make_models(
        make_sequence_model([call, AIMessage(content="done")])
    )
    calls = tmp_path / "server.calls"

    async def scenario() -> None:
        with (
            WorkStore(tmp_path / "work.db") as store,
            ApprovalBook(tmp_path / "approvals.db") as book,
        ):
            session = await open_host_session(config, models=bindings)
            try:
                result = await run_chat_turn(
                    session,
                    store,
                    book,
                    thread_id="mcp-approve",
                    message="call the tool",
                )
                assert result.status is WorkStatus.WAITING_APPROVAL
                assert result.approval is not None
                command = apply_decision(
                    store,
                    book,
                    record_id=result.approval.id,
                    work_item_id=result.work_item_id,
                    approve=True,
                )
                await session.assembly.graph.ainvoke(
                    command,
                    {"configurable": {"thread_id": "mcp-approve"}},
                )
                assert calls.is_file()
                assert "hello" in calls.read_text(encoding="utf-8")
            finally:
                await session.aclose()

    asyncio.run(scenario())


def test_open_mcp_missing_extra_has_install_hint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "mcp.json"
    config.write_text('{"mcpServers": {}}', encoding="utf-8")

    @asynccontextmanager
    async def failing(path: Path) -> AsyncGenerator[McpTools, None]:
        del path
        raise McpConfigurationError(
            "MCP support: install spawn-join-agent-deepagents[mcp]"
        )
        yield _tools()  # pragma: no cover

    monkeypatch.setattr(
        "spawn_join_agent_deepagents.mcp.open_mcp_tools",
        failing,
    )

    async def scenario() -> None:
        with pytest.raises(HostMcpError) as error:
            async with open_mcp(config):
                pass
        message = str(error.value)
        assert "spawn-join-personal-agent[mcp]" in message
        assert MCP_INSTALL_HINT in message

    asyncio.run(scenario())
