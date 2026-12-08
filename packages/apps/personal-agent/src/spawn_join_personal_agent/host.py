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
from dataclasses import dataclass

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
from .errors import HostConfigError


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

    async def aclose(self) -> None:
        """关闭宿主自有的 checkpointer 连接；可重复调用。"""

        await self.connection.close()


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

    ``interrupt_on`` 未显式提供时使用 ``default_gated_tool_policy()``；
    ``tools``/``memory``/``skills``/``system_prompt`` 是可选的扩展接缝，
    默认保持空配置。
    """

    resolved_memory = _normalize_memory(memory)
    resolved_skills = _normalize_skills(skills)
    try:
        config.workspace_root.mkdir(parents=True, exist_ok=True)
        config.data_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HostConfigError(f"host: cannot prepare directories: {exc}") from exc
    backend = FilesystemBackend(root_dir=config.workspace_root, virtual_mode=True)
    connection = await aiosqlite.connect(config.data_dir / "threads.db")
    checkpointer = AsyncSqliteSaver(connection, serde=strict_msgpack_serializer())
    gated = default_gated_tool_policy() if interrupt_on is None else interrupt_on
    spec = SupervisorSpec(
        models=models,
        backend=backend,
        permissions=workspace_permissions(),
        interrupt_on=gated,
        checkpointer=checkpointer,
        tools=tools,
        memory=resolved_memory,
        skills=resolved_skills,
        system_prompt=system_prompt,
        name=name,
    )
    assembly = build_supervisor(spec)
    return HostSession(
        spec=spec,
        assembly=assembly,
        backend=backend,
        checkpointer=checkpointer,
        connection=connection,
    )
