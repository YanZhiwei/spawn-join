"""宿主装配接线的离线测试：资源、装配与冒烟执行。"""

from __future__ import annotations

import asyncio

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import StructuredTool
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from spawn_join_agent_deepagents import (
    MemoryConfiguration,
    ModelBindings,
    SkillsConfiguration,
)
from spawn_join_personal_agent import AppConfig, HostConfigError, HostSession
from spawn_join_personal_agent.host import (
    open_host_session,
    strict_msgpack_serializer,
    workspace_permissions,
)


async def _open_session(
    config: AppConfig,
    models: ModelBindings,
    *,
    interrupt_on: dict[str, bool] | None = None,
) -> HostSession:
    return await open_host_session(config, models=models, interrupt_on=interrupt_on)


def test_open_host_session_wires_confinement(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await _open_session(host_config, host_models)
        await session.aclose()

        assert session.backend.cwd == host_config.workspace_root
        assert session.spec.name == "personal-agent"
        permissions = session.spec.permissions
        assert permissions is not None
        assert tuple(permissions) == workspace_permissions()
        assert session.spec.tools == ()
        assert session.spec.checkpointer is session.checkpointer
        assert session.spec.backend is session.backend

    asyncio.run(scenario())


def test_open_host_session_reports_filesystem_backend(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await _open_session(host_config, host_models)
        await session.aclose()

        report = session.assembly.report
        assert report.resources.backend_kind == "filesystem"
        assert report.resources.permissions.allow == 1
        assert report.resources.permissions.deny == 0
        assert report.resources.permissions.interrupt == 0

    asyncio.run(scenario())


def test_checkpointer_uses_strict_serializer(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await _open_session(host_config, host_models)
        await session.aclose()

        serde = session.checkpointer.serde
        assert isinstance(serde, JsonPlusSerializer)
        assert serde.pickle_fallback is False
        strict = strict_msgpack_serializer()
        sample = {"kind": "host", "count": 2}
        assert serde.dumps_typed(sample) == strict.dumps_typed(sample)
        assert strict.loads_typed(strict.dumps_typed(sample)) == sample

    asyncio.run(scenario())


def test_directories_created_on_demand(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        assert not host_config.workspace_root.exists()
        assert not host_config.data_dir.exists()

        session = await _open_session(host_config, host_models)
        await session.aclose()

        assert host_config.workspace_root.is_dir()
        assert host_config.data_dir.is_dir()

    asyncio.run(scenario())


def test_interrupt_on_mapping_is_passed_through(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await _open_session(
            host_config, host_models, interrupt_on={"write_file": True}
        )
        await session.aclose()

        assert session.spec.interrupt_on == {"write_file": True}

    asyncio.run(scenario())


def test_default_gated_policy_and_optional_seams(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        def _echo(text: str) -> str:
            return text

        echo = StructuredTool.from_function(
            _echo,
            name="echo",
            description="Echo text back.",
        )
        memory = MemoryConfiguration(sources=("/memory/MEMORY.md",))
        skills = SkillsConfiguration(sources=("/skills",))
        session = await open_host_session(
            host_config,
            models=host_models,
            tools=(echo,),
            memory=memory,
            skills=skills,
            system_prompt="Prefer memory_write for durable notes.",
        )
        try:
            assert dict(session.spec.interrupt_on or {}) == {
                "write_file": True,
                "edit_file": True,
                "delete": True,
            }
            assert session.spec.tools == (echo,)
            assert session.spec.memory is memory
            assert session.spec.skills is skills
            assert session.spec.system_prompt == (
                "Prefer memory_write for durable notes."
            )
            assert session.assembly.report.context.memory_source_count == 1
            assert session.assembly.report.context.skills_source_count == 1
        finally:
            await session.aclose()

    asyncio.run(scenario())


def test_default_optional_seams_remain_empty(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await _open_session(host_config, host_models)
        try:
            assert session.spec.tools == ()
            assert session.spec.memory is None
            assert session.spec.skills is None
            assert session.spec.system_prompt is None
        finally:
            await session.aclose()

    asyncio.run(scenario())


def test_raw_memory_and_skills_sequences_are_normalized(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await open_host_session(
            host_config,
            models=host_models,
            memory=("/memory/MEMORY.md",),
            skills=["/skills"],
        )
        try:
            memory = session.spec.memory
            skills = session.spec.skills
            assert isinstance(memory, MemoryConfiguration)
            assert tuple(memory.sources) == ("/memory/MEMORY.md",)
            assert isinstance(skills, SkillsConfiguration)
            assert tuple(skills.sources) == ("/skills",)
        finally:
            await session.aclose()

    asyncio.run(scenario())


def test_invalid_memory_and_skills_sources_raise_config_error(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        with pytest.raises(HostConfigError, match="memory"):
            await open_host_session(
                host_config,
                models=host_models,
                memory="/memory/MEMORY.md",
            )
        with pytest.raises(HostConfigError, match="skills"):
            await open_host_session(host_config, models=host_models, skills="/skills")
        with pytest.raises(HostConfigError, match="memory"):
            await open_host_session(host_config, models=host_models, memory=())
        with pytest.raises(HostConfigError, match="memory"):
            await open_host_session(host_config, models=host_models, memory=(" ",))
        with pytest.raises(HostConfigError, match="memory"):
            await open_host_session(
                host_config,
                models=host_models,
                memory=("/a", "/a"),
            )
        with pytest.raises(HostConfigError, match="skills"):
            await open_host_session(host_config, models=host_models, skills=())
        with pytest.raises(HostConfigError, match="skills"):
            await open_host_session(host_config, models=host_models, skills=(" ",))
        with pytest.raises(HostConfigError, match="skills"):
            await open_host_session(
                host_config,
                models=host_models,
                skills=("/s", "/s"),
            )

    asyncio.run(scenario())


def test_explicit_empty_interrupt_mapping_disables_gating(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await open_host_session(
            host_config, models=host_models, interrupt_on={}
        )
        try:
            assert dict(session.spec.interrupt_on or {}) == {}
        finally:
            await session.aclose()

    asyncio.run(scenario())


def test_offline_assembly_smoke_with_thread_state(
    host_config: AppConfig, host_models: ModelBindings, fake_response: str
) -> None:
    async def scenario() -> None:
        session = await _open_session(host_config, host_models)
        try:
            graph_config = {"configurable": {"thread_id": "smoke-thread-1"}}
            first = await session.assembly.graph.ainvoke(
                {"messages": [HumanMessage(content="记住：偏好深色模式")]},
                graph_config,
            )
            second = await session.assembly.graph.ainvoke(
                {"messages": [HumanMessage(content="我上一条说了什么？")]},
                graph_config,
            )

            assert str(first["messages"][-1].content) == fake_response
            messages = second["messages"]
            assert str(messages[-1].content) == fake_response
            assert len(messages) >= 2
        finally:
            await session.aclose()

    asyncio.run(scenario())


def test_aclose_is_repeatable(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await _open_session(host_config, host_models)

        await session.aclose()
        await session.aclose()

    asyncio.run(scenario())
