"""Load MCP tools from configuration; the host context owns resources."""

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from importlib import import_module
from pathlib import Path

from ._types import (
    McpCleanupError,
    McpConfigurationError,
    McpLoadError,
    McpLoadReport,
    McpServerReport,
    McpTools,
)

__all__ = [
    "McpCleanupError",
    "McpConfigurationError",
    "McpLoadError",
    "McpLoadReport",
    "McpServerReport",
    "McpTools",
    "open_mcp_tools",
]


@asynccontextmanager
async def open_mcp_tools(
    path: str | Path, *, environ: Mapping[str, str] | None = None
) -> AsyncGenerator[McpTools, None]:
    """Load native tools and own resources inside the host context.

    Install the ``mcp`` extra before use; tool calls and graph execution
    must stay inside the context. Named toolsets are assigned explicitly
    by the host.
    """
    try:
        from spawn_join_agent_deepagents.mcp._config import read_configuration
        from spawn_join_agent_deepagents.mcp._selection import select_tools
        from spawn_join_agent_deepagents.mcp._session import open_catalog

        import_module("langchain.mcp")
    except ModuleNotFoundError as exc:
        raise McpConfigurationError(
            "MCP support: install spawn-join-agent-deepagents[mcp]"
        ) from exc
    configuration = await read_configuration(path, environ=environ)
    async with open_catalog(configuration) as catalog:
        yield select_tools(
            configuration, catalog.tools, catalog.report, catalog.failures
        )
