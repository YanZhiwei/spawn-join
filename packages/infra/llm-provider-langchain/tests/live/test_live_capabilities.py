"""Optional, single-request smoke tests for explicitly configured capabilities."""

from typing import Literal

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from pydantic import BaseModel, ConfigDict

from spawn_join_llm_provider import ProtocolKind

from ._support import LiveModel, fail

pytestmark = pytest.mark.anyio


class LookupStatus(BaseModel):
    """Look up the status of a synthetic reference."""

    reference: str


class StatusResult(BaseModel):
    """A status value from a small closed set."""

    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal["ready", "waiting"]


async def test_tool_calling(live_model: LiveModel) -> None:
    async with live_model(
        ProtocolKind.CHAT_COMPLETIONS, capability="tool_calling"
    ) as model:
        await _check_tool_call(model)


async def test_responses_tool_calling(live_model: LiveModel) -> None:
    async with live_model(
        ProtocolKind.RESPONSES, capability="responses_tool_calling"
    ) as model:
        await _check_tool_call(model)


async def test_anthropic_messages_tool_calling(live_model: LiveModel) -> None:
    async with live_model(
        ProtocolKind.ANTHROPIC_MESSAGES, capability="anthropic_messages_tool_calling"
    ) as model:
        await _check_tool_call(model)


async def _check_tool_call(model: BaseChatModel) -> None:
    response = await model.bind_tools(
        [LookupStatus], tool_choice="LookupStatus"
    ).ainvoke("Look up the status of the synthetic reference demo-42.")
    if (
        not isinstance(response, AIMessage)
        or response.invalid_tool_calls
        or len(response.tool_calls) != 1
    ):
        fail("Live check failed: expected exactly one valid tool call")
    call = response.tool_calls[0]
    if call["name"] != "LookupStatus" or call["args"] != {"reference": "demo-42"}:
        fail("Live check failed: tool call name or arguments did not match")


async def test_structured_output(live_model: LiveModel) -> None:
    async with live_model(
        ProtocolKind.CHAT_COMPLETIONS, capability="structured_output"
    ) as model:
        # Binding the native format directly prevents LangChain's model-name fallback to tools.
        response = await model.bind(
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "StatusResult",
                    "schema": StatusResult.model_json_schema(),
                    "strict": True,
                },
            },
        ).ainvoke("Return a status of ready or waiting for a synthetic job.")
        if (
            not isinstance(response, AIMessage)
            or response.tool_calls
            or response.invalid_tool_calls
        ):
            fail(
                "Live check failed: expected an assistant response with native structured output"
            )
        StatusResult.model_validate_json(response.text)
