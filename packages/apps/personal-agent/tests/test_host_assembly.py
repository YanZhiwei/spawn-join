"""宿主装配接线的离线测试：资源、装配与冒烟执行。"""

from __future__ import annotations

import asyncio
import os
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool, StructuredTool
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


def _tool_names(session: HostSession) -> set[str]:
    return {tool.name for tool in session.spec.tools if isinstance(tool, BaseTool)}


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


def test_memory_root_junction_outside_workspace_is_rejected(
    tmp_path: Path, host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        host_config.workspace_root.mkdir(parents=True, exist_ok=True)
        outside = tmp_path / "outside-memory"
        outside.mkdir()
        if not _link_dir(host_config.memory_root, outside):
            pytest.skip("directory links are not available on this host")
        with pytest.raises(HostConfigError, match="memory root"):
            await _open_session(host_config, host_models)

    asyncio.run(scenario())


def test_skills_root_junction_outside_workspace_is_rejected(
    tmp_path: Path, host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        host_config.workspace_root.mkdir(parents=True, exist_ok=True)
        outside = tmp_path / "outside-skills"
        outside.mkdir()
        if not _link_dir(host_config.skills_root, outside):
            pytest.skip("directory links are not available on this host")
        with pytest.raises(HostConfigError, match="skills root"):
            await _open_session(host_config, host_models)

    asyncio.run(scenario())


def test_auto_memory_disabled_does_not_rewrite_existing_index(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        from spawn_join_personal_agent.memory import MemoryStore

        store = MemoryStore(host_config.memory_root)
        store.write("user", "Existing", "Body")
        sentinel = store.index_path.read_text(encoding="utf-8") + "SENTINEL\n"
        store.index_path.write_text(sentinel, encoding="utf-8")
        config = replace(host_config, auto_memory=False)
        session = await _open_session(config, host_models)
        try:
            assert store.index_path.read_text(encoding="utf-8") == sentinel
        finally:
            await session.aclose()

    asyncio.run(scenario())


def test_reserved_memory_tool_names_are_rejected(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        def _echo(text: str) -> str:
            return text

        collision = StructuredTool.from_function(
            _echo,
            name="memory_write",
            description="Echo",
        )
        with pytest.raises(HostConfigError, match="reserved memory tool"):
            await open_host_session(
                host_config,
                models=host_models,
                tools=(collision,),
            )

    asyncio.run(scenario())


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
        assert _tool_names(session) == {"memory_write", "memory_read"}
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
            assert echo in session.spec.tools
            assert {"memory_write", "memory_read"} <= _tool_names(session)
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


def test_default_memory_skills_and_prompt(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        session = await _open_session(host_config, host_models)
        try:
            assert _tool_names(session) == {"memory_write", "memory_read"}
            memory = session.spec.memory
            skills = session.spec.skills
            assert isinstance(memory, MemoryConfiguration)
            assert tuple(memory.sources) == ("/memory/MEMORY.md",)
            assert isinstance(skills, SkillsConfiguration)
            assert tuple(skills.sources) == ("/skills",)
            assert isinstance(session.spec.system_prompt, str)
            assert "memory_write" in session.spec.system_prompt
            assert (host_config.memory_root / "MEMORY.md").is_file()
            assert host_config.skills_root.is_dir()
            assert session.assembly.report.context.memory_source_count == 1
            assert session.assembly.report.context.skills_source_count == 1
        finally:
            await session.aclose()

    asyncio.run(scenario())


def test_auto_memory_disabled_keeps_read_only_tool(
    host_config: AppConfig, host_models: ModelBindings
) -> None:
    async def scenario() -> None:
        config = replace(host_config, auto_memory=False)
        session = await _open_session(config, host_models)
        try:
            assert _tool_names(session) == {"memory_read"}
            assert isinstance(session.spec.system_prompt, str)
            assert "disabled" in session.spec.system_prompt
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
