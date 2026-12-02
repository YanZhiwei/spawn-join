"""Safe read-only snapshots of native tools and startup results."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from langchain_core.tools import BaseTool
from spawn_join_agent_deepagents.errors import AgentConfigurationError

_ErrorStage = Literal["connect", "discover", "convert"]
_ErrorCode = Literal["timeout", "upstream_error"]


class McpConfigurationError(AgentConfigurationError):
    """MCP configuration or selection is invalid; the error contains only safe fields."""


class McpCleanupError(AgentConfigurationError):
    """Owned-resource cleanup failed; the original exception remains in the cause chain.

    When a primary error exists, this error is attached to its cause chain and
    the original cause is preserved as context.
    """


@dataclass(frozen=True, slots=True)
class McpServerReport:
    """Safe startup result for one service; zero tools can still mean success."""

    name: str
    required: bool
    status: Literal["loaded", "failed", "disabled", "not_attempted"]
    tool_count: int
    error_stage: _ErrorStage | None = None
    error_code: _ErrorCode | None = None


@dataclass(frozen=True, slots=True)
class McpLoadReport:
    """Startup results in configuration order; ready allows zero tools and does not imply continuous health."""

    status: Literal["ready", "degraded"]
    servers: tuple[McpServerReport, ...]
    tool_count: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "servers", tuple(self.servers))


class McpLoadError(AgentConfigurationError):
    """Safe service failure information with a read-only report and a separately preserved original cause."""

    def __init__(
        self,
        server: str,
        stage: _ErrorStage,
        code: _ErrorCode,
        report: McpLoadReport,
    ) -> None:
        super().__init__(f"MCP service {server!r}: {stage}/{code}")
        self.server = server
        self.stage = stage
        self.code = code
        self.report = report


@dataclass(frozen=True, slots=True)
class McpTools:
    """Outer tool collections are read-only; native tools are mutable and valid only inside the context."""

    tools: tuple[BaseTool, ...] = field(repr=False)
    toolsets: Mapping[str, tuple[BaseTool, ...]] = field(repr=False)
    report: McpLoadReport
    failures: Mapping[str, McpLoadError] = field(
        default_factory=lambda: dict[str, McpLoadError](), repr=False
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "tools", tuple(self.tools))
        object.__setattr__(
            self,
            "toolsets",
            MappingProxyType(
                {name: tuple(tools) for name, tools in self.toolsets.items()}
            ),
        )
        object.__setattr__(self, "failures", MappingProxyType(dict(self.failures)))

    def tools_for(self, name: str) -> tuple[BaseTool, ...]:
        """Return an existing toolset without connecting, refreshing tools, or invoking a model."""
        try:
            return self.toolsets[name]
        except KeyError:
            raise McpConfigurationError("MCP selection: unknown toolset") from None
