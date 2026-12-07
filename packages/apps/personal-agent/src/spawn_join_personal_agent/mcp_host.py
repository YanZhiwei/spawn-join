"""App-side MCP wiring: optional loading, safe reports, and approval policy.

MCP protocol, configuration parsing, tool conversion, and connection cleanup
remain owned by ``spawn-join-agent-deepagents.mcp``. This module only decides
when to load, which supervisor toolset to use, and how those tools map onto the
host's approval policy. No MCP import happens for an unconfigured host.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from langchain_core.tools import BaseTool

from .approvals import default_gated_tool_policy
from .errors import HostMcpError

if TYPE_CHECKING:
    from spawn_join_agent_deepagents.mcp import McpLoadReport, McpTools

MCP_INSTALL_HINT = (
    "install spawn-join-personal-agent[mcp] or " "spawn-join-agent-deepagents[mcp]"
)

RESERVED_HOST_TOOL_NAMES = frozenset(
    {"write_file", "edit_file", "delete", "memory_write", "memory_read"}
)


def mcp_configured(path: Path | None) -> bool:
    """MCP is enabled only when a real configuration file is present."""

    return path is not None and path.is_file()


def _require_path(value: object) -> Path:
    if not isinstance(value, Path):
        raise HostMcpError("mcp config: must be a pathlib.Path")
    return value


@asynccontextmanager
async def open_mcp(path: Path) -> AsyncGenerator[McpTools, None]:
    """Open the optional MCP context with stable host errors.

    The caller owns the context and must keep graph execution inside it.
    """

    path = _require_path(path)
    if not path.is_file():
        raise HostMcpError(f"mcp config: file does not exist: {path}")
    try:
        from spawn_join_agent_deepagents.mcp import (
            McpCleanupError,
            McpConfigurationError,
            McpLoadError,
            open_mcp_tools,
        )
    except ModuleNotFoundError as exc:
        raise HostMcpError(f"mcp: {MCP_INSTALL_HINT}") from exc
    try:
        async with open_mcp_tools(path) as tools:
            yield tools
    except (McpConfigurationError, McpLoadError, McpCleanupError) as exc:
        message = str(exc)
        if "install" in message.lower():
            message = f"{message}; {MCP_INSTALL_HINT}"
        raise HostMcpError(message) from exc


def supervisor_tools(tools: McpTools) -> tuple[BaseTool, ...]:
    """Return the configured supervisor toolset, never a new selection."""

    selected = tools.tools_for("supervisor")
    collisions = sorted(
        tool.name for tool in selected if tool.name in RESERVED_HOST_TOOL_NAMES
    )
    if collisions:
        raise HostMcpError(
            "mcp tool name conflicts with host tools: " + ", ".join(collisions)
        )
    return selected


def tool_names(tools: McpTools) -> tuple[str, ...]:
    return tuple(tool.name for tool in supervisor_tools(tools))


def approval_policy_for_mcp(
    tools: McpTools,
    *,
    auto_approve: Sequence[str] = (),
) -> dict[str, bool]:
    """Default-gate built-ins and every MCP tool, then subtract auto-approvals."""

    policy = dict(default_gated_tool_policy())
    for tool in supervisor_tools(tools):
        policy[tool.name] = True
    for name in auto_approve:
        policy.pop(name, None)
    return policy


def report_lines(report: McpLoadReport) -> tuple[str, ...]:
    """Render a safe report containing only names, status, counts, and safe codes."""

    lines: list[str] = []
    for server in report.servers:
        line = (
            f"service {server.name} required={'yes' if server.required else 'no'} "
            f"status={server.status} tools={server.tool_count}"
        )
        if server.error_stage is not None:
            line += f" stage={server.error_stage}"
        if server.error_code is not None:
            line += f" code={server.error_code}"
        lines.append(line)
    return tuple(lines)


def summary_line(report: McpLoadReport) -> str:
    failed_optional = sum(
        1
        for server in report.servers
        if server.status == "failed" and not server.required
    )
    suffix = f", {failed_optional} failed optional" if failed_optional else ""
    return f"mcp: {report.status} ({report.tool_count} tools{suffix})"
