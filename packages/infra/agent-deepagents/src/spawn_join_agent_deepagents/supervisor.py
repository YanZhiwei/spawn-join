"""Native supervisor assembly from explicit product contracts."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, cast

import deepagents
from deepagents import DeepAgentState
from deepagents.backends import StateBackend
from deepagents.backends.protocol import BackendProtocol
from deepagents.middleware.filesystem import FilesystemPermission
from deepagents.middleware.subagents import (
    GENERAL_PURPOSE_SUBAGENT,
    CompiledSubAgent,
    SubAgent,
)
from deepagents.middleware.summarization import create_summarization_middleware
from langchain.agents.middleware import InterruptOnConfig
from langchain_core.messages import SystemMessage
from langgraph.cache.base import BaseCache
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.store.base import BaseStore

from ._assembly_plan import (
    AssemblyPlan,
    MiddlewareType,
    build_assembly_plan,
    plan_default_subagent,
    plan_rubric,
    validate_subagents,
    worker_required,
)
from ._reporting import build_report
from .context_sources import MemoryConfiguration, SkillsConfiguration
from .diagnostics import (
    AssemblyReport,
    DelegationDiagnosticsMiddleware,
    DiagnosticEmitter,
    DiagnosticsConfig,
    SubagentReport,
)
from .errors import (
    AgentConfigurationError,
    ModelBindingError,
    ProfileConfigurationError,
)
from .execution import (
    DelegationConfiguration,
    DelegationController,
    DelegationPolicyMiddleware,
)
from .middleware import (
    MiddlewareConfiguration,
)
from .middleware.llm_error_normalization import LLMErrorNormalizationMiddleware
from .models import (
    ModelBindings,
    ModelPurpose,
    ResolvedModelBindings,
)
from .profiles import ProfilesConfiguration
from .recovery import checkpointer_present
from .rubric import RubricConfiguration
from .subagents import (
    DEFAULT_GENERAL_PURPOSE_NAME,
    AsyncSubAgentDefinition,
    CompiledSubAgentDefinition,
    ResponseFormatLike,
    SubAgentDefinition,
    SubAgentDefinitionLike,
    SubAgentKind,
    SubAgentMode,
    ToolLike,
)

CheckpointerType = BaseCheckpointSaver[Any] | bool | None

# The upstream signature is partially typed; isolate that boundary here.
_create_deep_agent: Any = cast(
    Any,
    deepagents.create_deep_agent,  # pyright: ignore[reportUnknownMemberType]
)


@dataclass(frozen=True, slots=True)
class SupervisorSpec:
    """Validated inputs for one supervisor graph construction."""

    models: ModelBindings
    tools: Sequence[ToolLike] = ()
    system_prompt: str | SystemMessage | None = None
    subagents: Sequence[SubAgentDefinitionLike] = ()
    control_default_subagent: bool = True
    middleware: MiddlewareConfiguration = field(default_factory=MiddlewareConfiguration)
    delegation: DelegationConfiguration | None = None
    diagnostics: DiagnosticsConfig | None = None
    allow_experimental_fork: bool = False
    allow_experimental_async_subagents: bool = False
    allow_experimental_profiles: bool = False
    profiles: ProfilesConfiguration | None = None
    backend: BackendProtocol | None = None
    store: BaseStore | None = None
    checkpointer: CheckpointerType = None
    interrupt_on: Mapping[str, bool | InterruptOnConfig] | None = None
    state_schema: type[DeepAgentState] | None = None
    context_schema: type[Any] | None = None
    response_format: ResponseFormatLike | None = None
    permissions: Sequence[FilesystemPermission] | None = None
    skills: Sequence[str] | SkillsConfiguration | None = None
    memory: Sequence[str] | MemoryConfiguration | None = None
    cache: BaseCache[Any] | None = None
    name: str | None = None
    debug: bool = False
    normalize_llm_errors: bool = True
    allow_experimental_rubric: bool = field(default=False, kw_only=True)
    rubric: RubricConfiguration | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        object.__setattr__(self, "tools", tuple(self.tools))
        object.__setattr__(self, "subagents", tuple(self.subagents))
        if self.interrupt_on is not None:
            object.__setattr__(
                self,
                "interrupt_on",
                MappingProxyType(dict(self.interrupt_on)),
            )
        if self.permissions is not None:
            object.__setattr__(self, "permissions", tuple(self.permissions))
        skills = self.skills
        if skills is not None and not isinstance(skills, SkillsConfiguration):
            object.__setattr__(self, "skills", tuple(skills))
        memory = self.memory
        if memory is not None and not isinstance(memory, MemoryConfiguration):
            object.__setattr__(self, "memory", tuple(memory))


@dataclass(frozen=True, slots=True)
class SupervisorAssembly:
    """The native graph, its safe report, and the reusable execution seam."""

    graph: Any
    report: AssemblyReport
    delegation_controller: DelegationController | None = None


@dataclass(frozen=True, slots=True)
class NativeSubagents:
    """Native subagent payloads and the safe report material for them."""

    definitions: tuple[Any, ...]
    reports: tuple[SubagentReport, ...]
    per_subagent: Mapping[str, tuple[str, ...]]


def build_supervisor(spec: SupervisorSpec) -> SupervisorAssembly:
    """Validate the spec and assemble exactly one native supervisor graph."""

    default_subagent = plan_default_subagent(spec)
    validate_subagents(spec, default_subagent)
    rubric = plan_rubric(spec)
    worker_requirement = spec.models.require_worker
    if worker_requirement is None:
        worker_requirement = worker_required(spec, default_subagent)
    resolved = spec.models.resolve(require_worker=worker_requirement)

    backend = spec.backend if spec.backend is not None else StateBackend()
    plan = build_assembly_plan(
        spec,
        backend,
        default_subagent=default_subagent,
        rubric=rubric,
    )
    summary = _summary_middleware(resolved, backend)
    profiles = _apply_profiles(spec, plan.extra_reserved)
    controller = _delegation_controller(spec)
    supervisor_middleware = _supervisor_middleware(
        spec,
        plan,
        summary,
        controller,
    )
    native = _native_subagents(
        spec,
        plan,
        resolved,
        summary,
    )
    graph = _create_graph(
        spec=spec,
        resolved=resolved,
        backend=backend,
        supervisor_middleware=supervisor_middleware,
        native_subagents=list(native.definitions),
        memory_list=_optional_list(plan.memory.sources),
        skills_list=_optional_list(plan.skills.sources),
    )
    report = build_report(
        spec,
        plan,
        native.reports,
        native.per_subagent,
        supervisor_middleware,
        summary,
        profiles,
    )
    return SupervisorAssembly(
        graph=graph,
        report=report,
        delegation_controller=controller,
    )


def _apply_profiles(
    spec: SupervisorSpec,
    extra_reserved: Collection[str],
) -> ProfilesConfiguration | None:
    if spec.profiles is None:
        return None
    if not spec.allow_experimental_profiles:
        raise ProfileConfigurationError(
            "profiles: harness/provider profiles require "
            "allow_experimental_profiles=True"
        )
    spec.profiles.apply(extra_reserved=extra_reserved)
    return spec.profiles


def _summary_middleware(
    resolved: ResolvedModelBindings,
    backend: BackendProtocol,
) -> MiddlewareType | None:
    if resolved.summarization is None:
        return None
    return create_summarization_middleware(resolved.summarization, backend)


def _delegation_controller(
    spec: SupervisorSpec,
) -> DelegationController | None:
    if spec.delegation is None:
        return None
    return spec.delegation.controller or DelegationController(spec.delegation.policy)


def _supervisor_middleware(
    spec: SupervisorSpec,
    plan: AssemblyPlan,
    summary: MiddlewareType | None,
    controller: DelegationController | None,
) -> list[MiddlewareType]:
    middleware: list[MiddlewareType] = []
    if spec.normalize_llm_errors:
        middleware.append(LLMErrorNormalizationMiddleware())
    middleware.extend(spec.middleware.supervisor)
    if summary is not None:
        middleware.append(summary)
    if plan.memory.middleware is not None:
        middleware.append(plan.memory.middleware)
    if plan.rubric.middleware is not None:
        middleware.append(plan.rubric.middleware)
    emitter = (
        DiagnosticEmitter(spec.diagnostics, spec.name)
        if spec.diagnostics is not None
        else None
    )
    if emitter is not None:
        middleware.append(DelegationDiagnosticsMiddleware(emitter))
    if controller is not None:
        middleware.append(DelegationPolicyMiddleware(controller, emitter))
    return middleware


def _declarative_middleware(
    definition: SubAgentDefinition,
    spec: SupervisorSpec,
    summary: MiddlewareType | None,
) -> tuple[MiddlewareType, ...]:
    middleware: list[MiddlewareType] = []
    if spec.normalize_llm_errors:
        middleware.append(LLMErrorNormalizationMiddleware())
    middleware.extend(definition.middleware)
    middleware.extend(spec.middleware.workers)
    middleware.extend(spec.middleware.worker_overrides.get(definition.name, ()))
    if summary is not None:
        middleware.append(summary)
    return tuple(middleware)


def _model_for_purpose(
    resolved: ResolvedModelBindings,
    purpose: ModelPurpose,
) -> Any:
    model = resolved.by_purpose.get(purpose)
    if model is None:
        raise ModelBindingError(
            f"models.{purpose}: no resolved model for the subagent purpose"
        )
    return model


def _native_declarative(
    definition: SubAgentDefinition,
    resolved: ResolvedModelBindings,
    middleware: tuple[MiddlewareType, ...],
) -> SubAgent:
    model = (
        definition.model
        if definition.model is not None
        else _model_for_purpose(resolved, definition.model_purpose)
    )
    native: dict[str, Any] = {
        "name": definition.name,
        "description": definition.description,
        "model": model,
        "middleware": list(middleware),
        "mode": definition.mode.value,
    }
    if definition.system_prompt is not None:
        native["system_prompt"] = definition.system_prompt
    if definition.tools is not None:
        native["tools"] = list(definition.tools)
    if definition.interrupt_on is not None:
        native["interrupt_on"] = dict(definition.interrupt_on)
    if definition.response_format is not None:
        native["response_format"] = definition.response_format
    if definition.skills is not None:
        native["skills"] = list(definition.skills)
    if definition.permissions is not None:
        native["permissions"] = list(definition.permissions)
    return cast(SubAgent, native)


def _native_compiled(definition: CompiledSubAgentDefinition) -> CompiledSubAgent:
    native: dict[str, Any] = {
        "name": definition.name,
        "description": definition.description,
        "runnable": definition.runnable,
        "mode": definition.mode.value,
    }
    return cast(CompiledSubAgent, native)


def _native_async(definition: AsyncSubAgentDefinition) -> dict[str, Any]:
    native: dict[str, Any] = {
        "name": definition.name,
        "description": definition.description,
        "graph_id": definition.graph_id,
        "update_strategy": definition.update_strategy,
        "mode": definition.mode.value,
    }
    if definition.url is not None:
        native["url"] = definition.url
    if definition.headers is not None:
        native["headers"] = dict(definition.headers)
    if definition.webhook is not None:
        native["webhook"] = definition.webhook
    if definition.notify_parent is not None:
        native["notify_parent"] = definition.notify_parent
    return native


def _declarative_report(
    definition: SubAgentDefinition,
    middleware: tuple[MiddlewareType, ...],
    *,
    warnings: tuple[str, ...] = (),
) -> SubagentReport:
    model_source = (
        f"injected:{type(definition.model).__name__}"
        if definition.model is not None
        else f"purpose:{definition.model_purpose}"
    )
    return SubagentReport(
        name=definition.name,
        kind=SubAgentKind.DECLARATIVE,
        mode=definition.mode,
        model_source=model_source,
        middleware_names=tuple(item.name for item in middleware),
        availability=(
            "experimental" if definition.mode == SubAgentMode.FORK else "available"
        ),
        warnings=warnings,
    )


def _compiled_report(definition: CompiledSubAgentDefinition) -> SubagentReport:
    return SubagentReport(
        name=definition.name,
        kind=SubAgentKind.COMPILED,
        mode=definition.mode,
        model_source="compiled",
        availability=(
            "experimental" if definition.mode == SubAgentMode.FORK else "available"
        ),
    )


def _async_report(definition: AsyncSubAgentDefinition) -> SubagentReport:
    return SubagentReport(
        name=definition.name,
        kind=SubAgentKind.ASYNC,
        mode=definition.mode,
        model_source=f"remote:{definition.graph_id}",
        availability="experimental",
        warnings=(
            "async subagents require a remote Agent Protocol server and the "
            "async execution path",
        ),
    )


def _default_general_purpose_definition(
    spec: SupervisorSpec,
) -> SubAgentDefinition:
    raw: Mapping[str, object] = cast(Mapping[str, object], GENERAL_PURPOSE_SUBAGENT)
    description = raw.get("description")
    system_prompt = raw.get("system_prompt")
    if not isinstance(description, str) or not isinstance(system_prompt, str):
        raise AgentConfigurationError(
            "supervisor: upstream general-purpose definition is incomplete"
        )
    skills: tuple[str, ...] | None = None
    if isinstance(spec.skills, SkillsConfiguration):
        skills = tuple(spec.skills.sources)
    elif spec.skills is not None:
        skills = tuple(spec.skills)
    return SubAgentDefinition(
        name=DEFAULT_GENERAL_PURPOSE_NAME,
        description=description,
        system_prompt=system_prompt,
        model_purpose=ModelPurpose.WORKER,
        skills=skills,
    )


def _native_subagents(
    spec: SupervisorSpec,
    plan: AssemblyPlan,
    resolved: ResolvedModelBindings,
    summary: MiddlewareType | None,
) -> NativeSubagents:
    definitions: list[SubAgentDefinitionLike] = list(spec.subagents)
    controlled_default = plan.default_subagent.controlled
    if controlled_default:
        definitions.insert(0, _default_general_purpose_definition(spec))
    native: list[Any] = []
    reports: list[SubagentReport] = []
    per_subagent: dict[str, tuple[str, ...]] = {}
    for definition in definitions:
        if isinstance(definition, SubAgentDefinition):
            middleware = _declarative_middleware(definition, spec, summary)
            native.append(_native_declarative(definition, resolved, middleware))
            reports.append(
                _declarative_report(
                    definition,
                    middleware,
                    warnings=(
                        (
                            "package-controlled default subagent; "
                            "uses the WORKER purpose and worker middleware",
                        )
                        if controlled_default
                        and definition.name == DEFAULT_GENERAL_PURPOSE_NAME
                        else ()
                    ),
                )
            )
            per_subagent[definition.name] = tuple(item.name for item in middleware)
        elif isinstance(definition, CompiledSubAgentDefinition):
            native.append(_native_compiled(definition))
            reports.append(_compiled_report(definition))
            per_subagent[definition.name] = ()
        else:
            native.append(_native_async(definition))
            reports.append(_async_report(definition))
            per_subagent[definition.name] = ()
    return NativeSubagents(
        definitions=tuple(native),
        reports=tuple(reports),
        per_subagent=MappingProxyType(per_subagent),
    )


def _create_graph(
    *,
    spec: SupervisorSpec,
    resolved: ResolvedModelBindings,
    backend: BackendProtocol,
    supervisor_middleware: list[MiddlewareType],
    native_subagents: list[Any],
    memory_list: list[str] | None,
    skills_list: list[str] | None,
) -> Any:
    try:
        return _create_deep_agent(
            model=resolved.supervisor,
            tools=list(spec.tools),
            system_prompt=spec.system_prompt,
            middleware=cast(Any, supervisor_middleware),
            subagents=native_subagents,
            backend=backend,
            checkpointer=(
                spec.checkpointer if checkpointer_present(spec.checkpointer) else None
            ),
            store=spec.store,
            interrupt_on=(
                None if spec.interrupt_on is None else dict(spec.interrupt_on)
            ),
            state_schema=spec.state_schema,
            context_schema=spec.context_schema,
            response_format=cast(Any, spec.response_format),
            permissions=(None if spec.permissions is None else list(spec.permissions)),
            skills=skills_list,
            memory=memory_list,
            cache=spec.cache,
            name=spec.name,
            debug=spec.debug,
        )
    except Exception as exc:
        raise AgentConfigurationError(
            "supervisor: upstream graph assembly failed"
        ) from exc


def _optional_list(values: tuple[str, ...] | None) -> list[str] | None:
    return None if values is None else list(values)
