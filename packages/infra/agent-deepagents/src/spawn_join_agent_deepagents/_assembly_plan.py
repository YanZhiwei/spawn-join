"""One validated assembly plan shared by building and reporting.

The plan owns the default-subagent, memory, skills, and rubric decisions. The
graph builder and the safe report consume the same values, so a policy change
cannot silently update only one of them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from deepagents import MemoryMiddleware, RubricMiddleware
from deepagents.backends.protocol import BackendProtocol
from deepagents.middleware.filesystem import FilesystemPermission
from langchain.agents.middleware.types import AgentMiddleware

from .context_sources import MemoryConfiguration, SkillsConfiguration
from .diagnostics import ContextReport
from .errors import (
    MiddlewareConfigurationError,
    RubricConfigurationError,
    SubagentConfigurationError,
)
from .models import ModelPurpose
from .recovery import validate_checkpointer_value, validate_interrupt_checkpointer
from .rubric import RubricConfiguration
from .subagents import (
    DEFAULT_GENERAL_PURPOSE_NAME,
    AsyncSubAgentDefinition,
    CompiledSubAgentDefinition,
    SubAgentDefinition,
    validate_experimental_async_subagents,
    validate_experimental_fork,
    validate_unique_subagent_names,
)

if TYPE_CHECKING:
    from .supervisor import SupervisorSpec

MiddlewareType = AgentMiddleware[Any, Any, Any]


@dataclass(frozen=True, slots=True)
class DefaultSubagentPlan:
    """Whether the package or upstream owns the implicit general-purpose worker."""

    controlled: bool
    upstream: bool


@dataclass(frozen=True, slots=True)
class MemoryPlan:
    """Memory sources, the optional package middleware, and their ownership."""

    sources: tuple[str, ...] | None
    middleware: MiddlewareType | None
    source_count: int
    cache_prefix: bool
    managed_by: str


@dataclass(frozen=True, slots=True)
class SkillsPlan:
    """Skills sources forwarded to upstream and their ownership."""

    sources: tuple[str, ...] | None
    source_count: int
    managed_by: str


@dataclass(frozen=True, slots=True)
class RubricPlan:
    """The rubric configuration, its optional middleware, and native instances."""

    config: RubricConfiguration | None
    middleware: MiddlewareType | None
    native_middlewares: tuple[RubricMiddleware, ...]
    enabled: bool


@dataclass(frozen=True, slots=True)
class AssemblyPlan:
    """Immutable decisions consumed by the graph builder and the report."""

    default_subagent: DefaultSubagentPlan
    memory: MemoryPlan
    skills: SkillsPlan
    rubric: RubricPlan
    context: ContextReport
    extra_reserved: frozenset[str]


def plan_default_subagent(spec: SupervisorSpec) -> DefaultSubagentPlan:
    """Decide once whether the package controls the default subagent."""

    raw_definitions: Sequence[object] = cast(Sequence[object], spec.subagents)
    has_general_purpose = any(
        isinstance(
            definition,
            (SubAgentDefinition, CompiledSubAgentDefinition, AsyncSubAgentDefinition),
        )
        and definition.name == DEFAULT_GENERAL_PURPOSE_NAME
        and not isinstance(definition, AsyncSubAgentDefinition)
        for definition in raw_definitions
    )
    return DefaultSubagentPlan(
        controlled=spec.control_default_subagent and not has_general_purpose,
        upstream=not spec.control_default_subagent and not has_general_purpose,
    )


def validate_subagents(
    spec: SupervisorSpec,
    default_subagent: DefaultSubagentPlan,
) -> None:
    """Validate the declared subagent shapes before resolving any model."""

    raw_definitions: Sequence[object] = cast(Sequence[object], spec.subagents)
    for definition in raw_definitions:
        if not isinstance(
            definition,
            (
                SubAgentDefinition,
                CompiledSubAgentDefinition,
                AsyncSubAgentDefinition,
            ),
        ):
            raise SubagentConfigurationError(
                "subagents: unsupported subagent definition of type "
                f"{type(definition).__name__}"
            )
    validate_unique_subagent_names(spec.subagents)
    validate_experimental_async_subagents(
        spec.subagents,
        allow_experimental_async_subagents=(spec.allow_experimental_async_subagents),
    )
    validate_experimental_fork(
        spec.subagents,
        allow_experimental_fork=spec.allow_experimental_fork,
    )
    declarative_names = {
        definition.name
        for definition in spec.subagents
        if isinstance(definition, SubAgentDefinition)
    }
    if default_subagent.controlled:
        declarative_names.add(DEFAULT_GENERAL_PURPOSE_NAME)
    compiled_names = {
        definition.name
        for definition in spec.subagents
        if not isinstance(definition, SubAgentDefinition)
    }
    spec.middleware.validate_for_subagents(
        declarative_names=declarative_names,
        compiled_names=compiled_names,
    )
    validate_checkpointer_value(spec.checkpointer)
    validate_interrupt_checkpointer(
        spec.checkpointer,
        interrupt_configured(spec),
    )


def worker_required(
    spec: SupervisorSpec,
    default_subagent: DefaultSubagentPlan,
) -> bool:
    """Return whether a WORKER purpose binding is required for this assembly."""

    if default_subagent.controlled:
        return True
    return any(
        isinstance(definition, SubAgentDefinition)
        and definition.model is None
        and definition.model_purpose == ModelPurpose.WORKER
        for definition in spec.subagents
    )


def plan_rubric(spec: SupervisorSpec) -> RubricPlan:
    """Validate rubric inputs once and build the package-owned middleware."""

    native_middlewares = _native_rubric_middlewares(spec)
    config = spec.rubric
    if config is not None and native_middlewares:
        raise RubricConfigurationError(
            "rubric: configure either rubric=... or a native RubricMiddleware, not both"
        )
    if native_middlewares and not spec.allow_experimental_rubric:
        raise RubricConfigurationError(
            "rubric: native RubricMiddleware requires allow_experimental_rubric=True"
        )
    if config is None:
        return RubricPlan(
            config=None,
            middleware=None,
            native_middlewares=native_middlewares,
            enabled=bool(native_middlewares),
        )
    if not spec.allow_experimental_rubric:
        raise RubricConfigurationError(
            "rubric: rubric grading requires allow_experimental_rubric=True"
        )
    return RubricPlan(
        config=config,
        middleware=_build_rubric_middleware(config),
        native_middlewares=native_middlewares,
        enabled=True,
    )


def build_assembly_plan(
    spec: SupervisorSpec,
    backend: BackendProtocol,
    *,
    default_subagent: DefaultSubagentPlan,
    rubric: RubricPlan,
) -> AssemblyPlan:
    """Complete the plan after validation and model resolution."""

    memory = _memory_plan(spec, backend)
    skills = _skills_plan(spec)
    extra_reserved: frozenset[str] = (
        frozenset({"MemoryMiddleware"})
        if memory.middleware is not None
        else frozenset()
    )
    return AssemblyPlan(
        default_subagent=default_subagent,
        memory=memory,
        skills=skills,
        rubric=rubric,
        context=ContextReport(
            memory_source_count=memory.source_count,
            memory_cache_prefix=memory.cache_prefix,
            memory_managed_by=memory.managed_by,
            skills_source_count=skills.source_count,
            skills_managed_by=skills.managed_by,
        ),
        extra_reserved=extra_reserved,
    )


def interrupt_configured(spec: SupervisorSpec) -> bool:
    """Return whether any supervisor or declarative worker can interrupt."""

    if spec.interrupt_on:
        return True
    if _has_permission_interrupt(spec.permissions):
        return True
    for definition in spec.subagents:
        if not isinstance(definition, SubAgentDefinition):
            continue
        if definition.interrupt_on:
            return True
        effective_permissions = (
            definition.permissions
            if definition.permissions is not None
            else spec.permissions
        )
        if _has_permission_interrupt(effective_permissions):
            return True
    return False


def _has_permission_interrupt(
    permissions: Sequence[FilesystemPermission] | None,
) -> bool:
    return permissions is not None and any(
        permission.mode == "interrupt" for permission in permissions
    )


def _memory_plan(spec: SupervisorSpec, backend: BackendProtocol) -> MemoryPlan:
    sources: tuple[str, ...] | None = None
    middleware: MiddlewareType | None = None
    source_count = 0
    cache_prefix = True
    managed_by = "absent"

    if isinstance(spec.memory, MemoryConfiguration):
        source_count = spec.memory.source_count
        cache_prefix = spec.memory.cache_memory_prefix
        if spec.memory.cache_memory_prefix:
            sources = tuple(spec.memory.sources)
            managed_by = "upstream"
        else:
            if any(
                item.name == "MemoryMiddleware" for item in spec.middleware.supervisor
            ):
                raise MiddlewareConfigurationError(
                    "middleware.supervisor: MemoryMiddleware is reserved when "
                    "memory.cache_memory_prefix=False"
                )
            middleware = MemoryMiddleware(
                backend=backend,
                sources=list(spec.memory.sources),
                add_cache_control=False,
            )
            managed_by = "package"
    elif spec.memory is not None:
        sources = tuple(spec.memory)
        source_count = len(spec.memory)
        managed_by = "upstream"

    return MemoryPlan(
        sources=sources,
        middleware=middleware,
        source_count=source_count,
        cache_prefix=cache_prefix,
        managed_by=managed_by,
    )


def _skills_plan(spec: SupervisorSpec) -> SkillsPlan:
    if isinstance(spec.skills, SkillsConfiguration):
        return SkillsPlan(
            sources=tuple(spec.skills.sources),
            source_count=spec.skills.source_count,
            managed_by="upstream",
        )
    if spec.skills is not None:
        return SkillsPlan(
            sources=tuple(spec.skills),
            source_count=len(spec.skills),
            managed_by="upstream",
        )
    return SkillsPlan(sources=None, source_count=0, managed_by="absent")


def _native_rubric_middlewares(
    spec: SupervisorSpec,
) -> tuple[RubricMiddleware, ...]:
    scoped = [
        spec.middleware.supervisor,
        spec.middleware.workers,
        *spec.middleware.worker_overrides.values(),
    ]
    found = [
        item for group in scoped for item in group if isinstance(item, RubricMiddleware)
    ]
    found.extend(
        item
        for definition in spec.subagents
        if isinstance(definition, SubAgentDefinition)
        for item in definition.middleware
        if isinstance(item, RubricMiddleware)
    )
    return tuple(found)


def _build_rubric_middleware(config: RubricConfiguration) -> MiddlewareType:
    return RubricMiddleware(
        model=config.model,
        system_prompt=config.system_prompt,
        tools=list(config.tools),
        max_iterations=config.max_iterations,
        on_evaluation=config.on_evaluation,
    )
