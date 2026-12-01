"""Shared deterministic helpers for the agent package tests."""

from __future__ import annotations

from typing import Any

from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from spawn_join_agent_deepagents.models import (
    ModelBinding,
    ModelBindings,
    ModelPurpose,
)


class MarkerMiddleware(AgentMiddleware[Any, Any, Any]):
    """A minimal middleware with a stable name for scope tests."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self._name = name

    @property
    def name(self) -> str:
        return self._name


class RecordingMiddleware(MarkerMiddleware):
    """Record before_model calls to prove where a middleware executes."""

    def __init__(self, name: str, events: list[str]) -> None:
        super().__init__(name)
        self._events = events

    def before_model(
        self,
        state: Any,
        runtime: Any,
    ) -> dict[str, Any] | None:
        del state, runtime
        self._events.append(self.name)
        return None


def make_bindings(
    supervisor: BaseChatModel,
    worker: BaseChatModel | None = None,
    *,
    include_summarization: bool = True,
    require_summarization: bool = True,
    require_worker: bool | None = None,
) -> ModelBindings:
    """Build the common purpose bindings used by offline assembly tests."""

    bindings = [ModelBinding(ModelPurpose.SUPERVISOR, model=supervisor)]
    if worker is not None:
        bindings.append(ModelBinding(ModelPurpose.WORKER, model=worker))
    if include_summarization:
        bindings.append(
            ModelBinding(
                ModelPurpose.SUMMARIZATION,
                inherit_from=ModelPurpose.SUPERVISOR,
            )
        )
    return ModelBindings(
        catalog=None,
        bindings=tuple(bindings),
        require_summarization=require_summarization,
        require_worker=require_worker,
    )


def task_call(subagent: str, description: str, call_id: str) -> AIMessage:
    """Build a native task tool call for one subagent."""

    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": "task",
                "args": {
                    "description": description,
                    "subagent_type": subagent,
                },
                "id": call_id,
                "type": "tool_call",
            }
        ],
    )
