"""个人智能体宿主的 supervisor 装配。

宿主拥有全部资源：受限工作区 backend、显式权限策略、strict-msgpack
SQLite checkpointer 和模型绑定。``spawn-join-agent-deepagents`` 的
``build_supervisor`` 始终是唯一装配权威（ADR-0010）；本模块只校验宿主
输入、接线上游 ``SupervisorSpec``，并返回一个由调用方负责关闭的
session。凭据不经过这里：模型以已构造好的 ``BaseChatModel`` 实例或
调用方自有的目录绑定形式进入（ADR-0008 环境边界）。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import aiosqlite
from deepagents.backends import FilesystemBackend
from deepagents.middleware.filesystem import FilesystemPermission
from langchain_core.messages import SystemMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from spawn_join_agent_deepagents import (
    ContextConfigurationError,
    MemoryConfiguration,
    ModelBindings,
    SkillsConfiguration,
    SupervisorAssembly,
    SupervisorSpec,
    build_supervisor,
)

from .approvals import default_gated_tool_policy
from .config import AppConfig
from .errors import HostConfigError, HostMcpError
from .mcp_host import approval_policy_for_mcp, open_mcp, supervisor_tools
from .memory import MemoryStore, memory_tools
from .skills import skills_configuration

if TYPE_CHECKING:
    from spawn_join_agent_deepagents.mcp import McpLoadReport

_RESERVED_NATIVE_TOOLS = frozenset({"read_file", "ls", "glob", "grep"})

DEFAULT_SYSTEM_PROMPT = (
    "You are SpawnJoin Personal Agent. Use memory_write for durable, structured "
    "preferences, corrections, project context, and references in this workspace. "
    "Read memory with memory_read; never edit files under memory/ with edit_file. "
    "Work only inside the workspace and ask for approval before protected actions."
)

READ_ONLY_MEMORY_PROMPT = (
    "You are SpawnJoin Personal Agent. Automatic memory writes are disabled; use "
    "memory_read to consult existing workspace memory. Work only inside the "
    "workspace and ask for approval before protected actions."
)


def workspace_permissions() -> tuple[FilesystemPermission, ...]:
    """把受限工作区策略表达为显式权限规则。

    工作区内允许读写。越界由 backend 自身阻断：它以虚拟路径守卫构造，
    拒绝穿越（``..``）、``~`` 以及工作区根之外的绝对路径。
    """

    return (
        FilesystemPermission(operations=["read", "write"], paths=["/**"], mode="allow"),
    )


def strict_msgpack_serializer() -> JsonPlusSerializer:
    """返回 strict checkpointer 序列化器。

    ``allowed_msgpack_modules=None`` 把反序列化限制在框架安全的
    msgpack 类型白名单内——与文档化的 ``LANGGRAPH_STRICT_MSGPACK``
    开关等价——且不修改进程级全局环境状态。Pickle 回退保持禁用。
    """

    return JsonPlusSerializer(allowed_msgpack_modules=None, pickle_fallback=False)


def _normalize_memory(
    value: Sequence[str] | MemoryConfiguration | None,
) -> MemoryConfiguration | None:
    """在宿主边界把原始 memory 源归一化为已校验配置。"""

    if value is None or isinstance(value, MemoryConfiguration):
        return value
    if isinstance(value, str):
        raise HostConfigError("memory: expected a sequence of paths, not a string")
    try:
        return MemoryConfiguration(sources=value)
    except ContextConfigurationError as exc:
        raise HostConfigError(f"memory: {exc}") from exc


def _normalize_skills(
    value: Sequence[str] | SkillsConfiguration | None,
) -> SkillsConfiguration | None:
    """在宿主边界把原始 skills 源归一化为已校验配置。"""

    if value is None or isinstance(value, SkillsConfiguration):
        return value
    if isinstance(value, str):
        raise HostConfigError("skills: expected a sequence of paths, not a string")
    try:
        return SkillsConfiguration(sources=value)
    except ContextConfigurationError as exc:
        raise HostConfigError(f"skills: {exc}") from exc


def _workspace_path(workspace_root: Path, candidate: Path, label: str) -> Path:
    """校验子路径位于工作区且不是符号链接/junction。"""

    try:
        root = workspace_root.resolve()
        resolved = candidate.resolve()
    except OSError as exc:
        raise HostConfigError(f"{label}: cannot resolve path: {exc}") from exc
    if not resolved.is_relative_to(root):
        raise HostConfigError(f"{label}: escapes workspace root: {candidate}")
    if candidate.exists():
        expected = candidate.parent.resolve() / candidate.name
        if resolved != expected:
            raise HostConfigError(f"{label}: must not be a link or junction")
    return candidate


async def _open_mcp_layer(
    stack: AsyncExitStack, config: AppConfig
) -> tuple[McpLoadReport | None, tuple[BaseTool, ...], Mapping[str, bool] | None]:
    """Open MCP inside the host stack and compute its safe contribution."""

    if config.mcp_config_path is None:
        return None, (), None
    mcp_tools = await stack.enter_async_context(open_mcp(config.mcp_config_path))
    selected = supervisor_tools(mcp_tools)
    native_collisions = sorted(
        tool.name for tool in selected if tool.name in _RESERVED_NATIVE_TOOLS
    )
    if native_collisions:
        raise HostMcpError(
            "mcp tool name conflicts with native tools: " + ", ".join(native_collisions)
        )
    policy = approval_policy_for_mcp(mcp_tools, auto_approve=())
    return mcp_tools.report, selected, policy


def _duplicate_tool_names(tools: Sequence[BaseTool]) -> tuple[str, ...]:
    names = [tool.name for tool in tools]
    return tuple(sorted({name for name in names if names.count(name) > 1}))


def _resolve_gated_policy(
    config: AppConfig,
    interrupt_on: Mapping[str, bool] | None,
    mcp_policy: Mapping[str, bool] | None,
) -> tuple[Mapping[str, bool], tuple[str, ...]]:
    """选择审批策略，并返回实际被放宽的工具名。"""

    if interrupt_on is not None:
        return interrupt_on, ()
    baseline = (
        dict(mcp_policy)
        if mcp_policy is not None
        else dict(default_gated_tool_policy())
    )
    approved = tuple(
        sorted(name for name in config.auto_approve_tools if baseline.get(name, False))
    )
    return {name: True for name in baseline if name not in approved}, approved


@dataclass(frozen=True, slots=True)
class HostSession:
    """装配好的 supervisor 加上本宿主拥有的资源。

    关闭由调用方负责（``aclose`` 幂等）；原生图本身不拥有任何宿主
    资源（ADR-0010 资源所有权）。
    """

    spec: SupervisorSpec
    assembly: SupervisorAssembly
    backend: FilesystemBackend
    checkpointer: AsyncSqliteSaver
    connection: aiosqlite.Connection
    exit_stack: AsyncExitStack | None = None
    mcp_report: McpLoadReport | None = None
    auto_approved_tools: tuple[str, ...] = ()

    async def aclose(self) -> None:
        """关闭宿主自有的 checkpointer 与 MCP 资源；可重复调用。"""

        try:
            await self.connection.close()
        finally:
            if self.exit_stack is not None:
                await self.exit_stack.aclose()


async def open_host_session(
    config: AppConfig,
    *,
    models: ModelBindings,
    interrupt_on: Mapping[str, bool] | None = None,
    tools: Sequence[BaseTool] = (),
    memory: Sequence[str] | MemoryConfiguration | None = None,
    skills: Sequence[str] | SkillsConfiguration | None = None,
    system_prompt: str | SystemMessage | None = None,
    name: str = "personal-agent",
) -> HostSession:
    """用宿主自有资源装配原生 supervisor 图。

    工作区与数据目录按需创建；backend 把 agent 文件副作用限制在工作区
    根内；checkpointer 以严格反序列化白名单把 thread 状态持久化到数据
    目录下；默认不暴露任何 shell 执行工具。

    When ``interrupt_on`` is omitted, the host uses the MCP policy when configured,
    otherwise the default built-in policy, subtracting ``config.auto_approve_tools``.
    ``tools``/``memory``/``skills``/``system_prompt`` 是可选的扩展接缝。
    默认加载工作区 ``/memory/MEMORY.md`` 与 ``/skills``，并注入记忆工具；
    ``auto_memory=False`` 时只注入只读工具与只读提示。
    """

    resolved_memory = _normalize_memory(memory)
    resolved_skills = _normalize_skills(skills)
    try:
        config.workspace_root.mkdir(parents=True, exist_ok=True)
        config.data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HostConfigError(f"host: cannot prepare directories: {exc}") from exc
    memory_root = _workspace_path(
        config.workspace_root, config.memory_root, "memory root"
    )
    skills_root = _workspace_path(
        config.workspace_root, config.skills_root, "skills root"
    )
    memory_store = MemoryStore(memory_root)
    if config.auto_memory or not memory_store.index_path.exists():
        memory_store.rebuild_index()
    if resolved_memory is None:
        resolved_memory = MemoryConfiguration(sources=("/memory/MEMORY.md",))
    default_skills = skills_configuration(skills_root)
    if resolved_skills is None:
        resolved_skills = default_skills
    reserved = {"memory_write", "memory_read"}
    collisions = sorted(tool.name for tool in tools if tool.name in reserved)
    if collisions:
        raise HostConfigError(
            "tools: reserved memory tool names: " + ", ".join(collisions)
        )
    injected = memory_tools(memory_store, auto_memory=config.auto_memory)
    prompt = system_prompt
    if prompt is None:
        prompt = (
            DEFAULT_SYSTEM_PROMPT if config.auto_memory else READ_ONLY_MEMORY_PROMPT
        )
    stack = AsyncExitStack()
    connection: aiosqlite.Connection | None = None
    try:
        mcp_report, mcp_selected, mcp_policy = await _open_mcp_layer(stack, config)
        all_tools = (*tools, *injected, *mcp_selected)
        duplicates = _duplicate_tool_names(all_tools)
        if duplicates:
            raise HostConfigError(
                "tools: duplicate tool names: " + ", ".join(duplicates)
            )
        backend = FilesystemBackend(root_dir=config.workspace_root, virtual_mode=True)
        connection = await aiosqlite.connect(config.data_dir / "threads.db")
        checkpointer = AsyncSqliteSaver(connection, serde=strict_msgpack_serializer())
        gated, auto_approved = _resolve_gated_policy(config, interrupt_on, mcp_policy)
        spec = SupervisorSpec(
            models=models,
            backend=backend,
            permissions=workspace_permissions(),
            interrupt_on=gated,
            checkpointer=checkpointer,
            tools=all_tools,
            memory=resolved_memory,
            skills=resolved_skills,
            system_prompt=prompt,
            name=name,
        )
        assembly = build_supervisor(spec)
    except BaseException:
        try:
            if connection is not None:
                await connection.close()
        finally:
            await stack.aclose()
        raise
    return HostSession(
        spec=spec,
        assembly=assembly,
        backend=backend,
        checkpointer=checkpointer,
        connection=connection,
        exit_stack=stack if config.mcp_config_path is not None else None,
        mcp_report=mcp_report,
        auto_approved_tools=auto_approved,
    )
