"""Safe assembly reports and warnings built from one assembly plan."""

from __future__ import annotations

from collections.abc import Mapping
from importlib.metadata import version
from typing import TYPE_CHECKING

import deepagents

from ._assembly_plan import (
    AssemblyPlan,
    MiddlewareType,
    RubricPlan,
    interrupt_configured,
)
from .backends import backend_kind, permission_report
from .diagnostics import (
    AssemblyReport,
    DelegationReport,
    ProfileReport,
    ResourceReport,
    RubricReport,
    SubagentReport,
)
from .middleware import LLM_ERROR_MIDDLEWARE_NAME, MiddlewareScopeReport
from .models import ModelBindings, ModelPurpose
from .recovery import checkpointer_present
from .subagents import (
    DEFAULT_GENERAL_PURPOSE_NAME,
    AsyncSubAgentDefinition,
    CompiledSubAgentDefinition,
    SubAgentDefinition,
    SubAgentKind,
    SubAgentMode,
)

if TYPE_CHECKING:
    from .profiles import ProfilesConfiguration
    from .supervisor import SupervisorSpec

_UPSTREAM_GENERAL_PURPOSE_MIDDLEWARE = (
    "FilesystemMiddleware",
    "SummarizationMiddleware",
    "PatchToolCallsMiddleware",
)


def build_report(
    spec: SupervisorSpec,
    plan: AssemblyPlan,
    subagent_reports: tuple[SubagentReport, ...],
    per_subagent: Mapping[str, tuple[str, ...]],
    supervisor_middleware: list[MiddlewareType],
    summary: MiddlewareType | None,
    profiles: ProfilesConfiguration | None,
) -> AssemblyReport:
    """Build the immutable report from the same plan used to build the graph."""

    warnings = _report_warnings(spec, plan, summary)
    reports = list(subagent_reports)
    per_subagent_report = dict(per_subagent)
    if plan.default_subagent.upstream:
        reports.insert(
            0,
            SubagentReport(
                name=DEFAULT_GENERAL_PURPOSE_NAME,
                kind=SubAgentKind.UPSTREAM_DEFAULT,
                mode=SubAgentMode.ISOLATED,
                model_source="upstream:supervisor",
                middleware_names=_UPSTREAM_GENERAL_PURPOSE_MIDDLEWARE,
                availability="available",
                warnings=(
                    "upstream-owned; WORKER binding and workers middleware "
                    "do not apply",
                ),
            ),
        )
        per_subagent_report = {
            DEFAULT_GENERAL_PURPOSE_NAME: _UPSTREAM_GENERAL_PURPOSE_MIDDLEWARE,
            **per_subagent_report,
        }
    replaced_defaults: list[str] = []
    if summary is not None:
        replaced_defaults.append("SummarizationMiddleware")
    worker_names: list[str] = []
    if spec.normalize_llm_errors:
        worker_names.append(LLM_ERROR_MIDDLEWARE_NAME)
    worker_names.extend(item.name for item in spec.middleware.workers)
    middleware = MiddlewareScopeReport(
        supervisor_names=tuple(item.name for item in supervisor_middleware),
        worker_names=tuple(worker_names),
        per_subagent=per_subagent_report,
        replaced_defaults=tuple(replaced_defaults),
        warnings=warnings,
    )
    interrupts = interrupt_configured(spec)
    delegation = None
    if spec.delegation is not None:
        delegation = DelegationReport(
            max_concurrency=spec.delegation.policy.max_concurrency,
            max_queue=spec.delegation.policy.max_queue,
            deadline_seconds=spec.delegation.policy.deadline_seconds,
            controller_reused=spec.delegation.controller is not None,
            execution_mode="async",
            warnings=("governed delegation requires ainvoke/astream",),
        )
    experimental_features: list[str] = []
    if any(definition.mode == SubAgentMode.FORK for definition in spec.subagents):
        experimental_features.append("forked_subagents")
    if any(
        isinstance(definition, AsyncSubAgentDefinition) for definition in spec.subagents
    ):
        experimental_features.append("async_subagents")
    if profiles is not None:
        experimental_features.append("harness_profiles")
    if plan.rubric.enabled:
        experimental_features.append("rubric")
    return AssemblyReport(
        package_version=version("spawn-join-agent-deepagents"),
        deepagents_version=deepagents.__version__,
        supervisor_name=spec.name,
        models=_model_source_labels(spec.models),
        subagents=tuple(reports),
        middleware=middleware,
        delegation=delegation,
        resources=ResourceReport(
            backend="host" if spec.backend is not None else "default_state",
            backend_kind=backend_kind(spec.backend),
            store="host" if spec.store is not None else "absent",
            checkpointer=(
                "host" if checkpointer_present(spec.checkpointer) else "absent"
            ),
            interrupt_configured=interrupts,
            thread_id_required=interrupts,
            permissions=permission_report(spec.permissions),
        ),
        context=plan.context,
        profiles=ProfileReport(
            harness_keys=profiles.harness_keys if profiles is not None else (),
            provider_keys=profiles.provider_keys if profiles is not None else (),
        ),
        rubric=_rubric_report(plan.rubric),
        warnings=warnings,
        experimental_features=tuple(experimental_features),
        diagnostics_enabled=spec.diagnostics is not None,
    )


def _model_source_labels(
    bindings: ModelBindings,
) -> Mapping[ModelPurpose, str]:
    labels: dict[ModelPurpose, str] = {}
    for binding in bindings.bindings:
        if binding.model is not None:
            labels[binding.purpose] = f"injected:{type(binding.model).__name__}"
        elif binding.catalog is not None:
            labels[binding.purpose] = f"catalog:{binding.catalog}"
        elif binding.inherit_from is not None:
            labels[binding.purpose] = f"inherited:{binding.inherit_from}"
    return labels


def _subagent_warnings(
    spec: SupervisorSpec,
    plan: AssemblyPlan,
) -> list[str]:
    warnings: list[str] = []
    declarative_count = sum(
        isinstance(definition, SubAgentDefinition) for definition in spec.subagents
    )
    if plan.default_subagent.controlled:
        declarative_count += 1
    compiled_count = sum(
        isinstance(definition, CompiledSubAgentDefinition)
        for definition in spec.subagents
    )
    async_count = sum(
        isinstance(definition, AsyncSubAgentDefinition) for definition in spec.subagents
    )
    if (compiled_count or async_count) and spec.middleware.workers:
        if async_count == 0:
            warnings.append(
                "middleware.workers: compiled subagents own their middleware "
                "and are not modified"
            )
        else:
            warnings.append(
                "middleware.workers: compiled/async subagents own their "
                "execution and do not receive injected worker middleware"
            )
    if spec.middleware.workers and declarative_count == 0:
        warnings.append("middleware.workers: no declarative subagents are registered")
    if spec.normalize_llm_errors and (compiled_count or async_count):
        warnings.append(
            "middleware.llm_errors: compiled/async subagents own their middleware "
            "and are not normalized"
        )
    return warnings


def _management_warnings(
    spec: SupervisorSpec,
    plan: AssemblyPlan,
) -> list[str]:
    warnings: list[str] = []
    if plan.memory.middleware is not None:
        warnings.append(
            "memory: the package adds MemoryMiddleware and passes memory=None "
            "because cache_memory_prefix=False"
        )
        if any(definition.mode == SubAgentMode.FORK for definition in spec.subagents):
            warnings.append(
                "memory: package-managed memory is not inherited by fork "
                "subagents; the upstream memory= path is disabled"
            )
    if spec.profiles is not None:
        warnings.append(
            "profiles: DeepAgents harness/provider profiles are beta and are "
            "registered process-wide before assembly"
        )
    if plan.rubric.enabled:
        warnings.append(
            "rubric: DeepAgents rubric grading is beta and activates only when "
            "the invocation supplies a rubric in state"
        )
    if any(
        isinstance(definition, AsyncSubAgentDefinition) for definition in spec.subagents
    ):
        warnings.append(
            "async subagents are beta remote Agent Protocol workers and require "
            "the async execution path"
        )
    return warnings


def _report_warnings(
    spec: SupervisorSpec,
    plan: AssemblyPlan,
    summary: MiddlewareType | None,
) -> tuple[str, ...]:
    warnings: list[str] = []
    if summary is None:
        warnings.append(
            "models.summarization: no explicit summarization binding; the "
            "upstream default may use the supervisor model"
        )
    warnings.extend(_subagent_warnings(spec, plan))
    if plan.default_subagent.upstream:
        warnings.append(
            "general-purpose: upstream-owned default uses the supervisor model; "
            "the WORKER binding and workers middleware do not apply"
        )
    if spec.diagnostics is not None and spec.diagnostics.async_callback is not None:
        warnings.append(
            "diagnostics: async callback is awaited only with ainvoke/astream; "
            "sync execution uses the sync callback only"
        )
    warnings.extend(_management_warnings(spec, plan))
    return tuple(warnings)


def _rubric_report(plan: RubricPlan) -> RubricReport:
    if plan.config is not None:
        return RubricReport(
            enabled=True,
            max_iterations=plan.config.max_iterations,
            model_source=plan.config.model_source,
            tool_count=plan.config.tool_count,
        )
    native_rubric = plan.native_middlewares[0] if plan.native_middlewares else None
    if native_rubric is None:
        return RubricReport()
    # deepagents 0.7.x stores native rubric tools on the private ``_tools``
    # slot; prefer a public ``tools`` attribute if upstream adds one.
    tools = getattr(native_rubric, "tools", None)
    if tools is None:
        tools = getattr(native_rubric, "_tools", ())
    return RubricReport(
        enabled=True,
        max_iterations=int(getattr(native_rubric, "max_iterations", 0) or 0),
        model_source="host_middleware",
        tool_count=len(tuple(tools or ())),
    )
