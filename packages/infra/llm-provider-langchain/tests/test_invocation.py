"""Contract tests for opt-in invocation details at the LangChain boundary."""

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any, cast

import pytest
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import Field

from spawn_join_llm_provider import ProtocolKind
from spawn_join_llm_provider_langchain import ainvoke_with_details


class ScriptedModel(BaseChatModel):
    message: AIMessage = AIMessage(content="answer")
    chunks: tuple[AIMessageChunk, ...] = ()
    error: Exception | None = None
    wait_after_chunks: bool = False
    closed: bool = False
    received_stream_usage: Any = None
    received_stream_options: Any = None
    received_generate_kwargs: dict[str, Any] = Field(default_factory=dict)
    received_extra_body: Any = None
    extra_body: dict[str, Any] | None = None
    model_kwargs: dict[str, Any] = Field(default_factory=dict)
    stream_usage: bool | None = None

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: object = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.received_generate_kwargs = dict(kwargs)
        self.received_extra_body = kwargs.get("extra_body")
        if self.error is not None:
            raise self.error
        return ChatResult(generations=[ChatGeneration(message=self.message)])

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: object = None,
        **kwargs: Any,
    ) -> Iterator[ChatGenerationChunk]:
        raise AssertionError("Expected async streaming")

    async def _astream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: object = None,
        **kwargs: Any,
    ) -> AsyncIterator[ChatGenerationChunk]:
        try:
            self.received_stream_usage = kwargs.get("stream_usage")
            self.received_stream_options = kwargs.get("stream_options")
            self.received_extra_body = kwargs.get("extra_body")
            for chunk in self.chunks:
                yield ChatGenerationChunk(message=chunk)
            if self.wait_after_chunks:
                task = asyncio.current_task()
                if task is None:
                    raise RuntimeError("stream test must run in an asyncio task")
                task.cancel()
                await asyncio.sleep(0)
            if self.error is not None:
                raise self.error
        finally:
            self.closed = True


def test_optional_fields_and_ids_are_independent() -> None:
    model = ScriptedModel(message=AIMessage(content="answer", id="local-message"))
    result = asyncio.run(
        ainvoke_with_details(model, "prompt", protocol=ProtocolKind.CHAT_COMPLETIONS)
    )
    assert result.message.text == "answer"
    details = result.details
    assert details.duration_ms >= 0
    assert details.input_tokens is None
    assert details.output_tokens is None
    assert details.cache_read_tokens is None
    assert details.cache_creation_tokens is None
    assert details.reasoning_tokens is None
    assert details.cache_hit_rate is None
    assert details.ttft_ms is None
    assert details.response_id is None
    assert details.request_id is None
    assert details.session_id is None
    assert details.model is None


@pytest.mark.parametrize(
    ("input_tokens", "cache_read", "rate"), [(0, 0, None), (4, 0, 0.0), (4, 8, None)]
)
def test_zero_and_inconsistent_usage(
    input_tokens: int, cache_read: int, rate: float | None
) -> None:
    model = ScriptedModel(
        message=AIMessage(
            content="answer",
            usage_metadata={
                "input_tokens": input_tokens,
                "output_tokens": 0,
                "total_tokens": input_tokens,
                "input_token_details": {"cache_read": cache_read},
            },
            response_metadata={
                "id": "resp_synthetic",
                "status": "incomplete",
                "incomplete_details": {"reason": "max_output_tokens"},
                "headers": {
                    "authorization": "ignored",
                    "X-Request-ID": "req_synthetic",
                },
            },
        )
    )
    result = asyncio.run(
        ainvoke_with_details(
            model, "prompt", protocol=ProtocolKind.RESPONSES, session_id="app-session"
        )
    )
    details = result.details
    assert details.input_tokens == input_tokens
    assert details.output_tokens == 0
    assert details.cache_read_tokens == cache_read
    assert details.cache_hit_rate == rate
    assert details.request_id == "req_synthetic"
    assert details.response_id == "resp_synthetic"
    assert details.session_id == "app-session"
    assert details.response_status == "incomplete"
    assert details.finish_reason == "max_output_tokens"


def test_stream_aggregates_tools_and_takes_usage_from_final_chunk() -> None:
    model = ScriptedModel(
        chunks=(
            AIMessageChunk(content=[{"type": "reasoning", "reasoning": "hidden"}]),
            AIMessageChunk(content=[{"type": "text", "text": "shown"}]),
            AIMessageChunk(
                content=[],
                tool_call_chunks=[
                    {"name": "lookup", "args": "{", "id": "call_1", "index": 0}
                ],
            ),
            AIMessageChunk(
                content=[],
                tool_call_chunks=[{"name": None, "args": "}", "id": None, "index": 0}],
            ),
            AIMessageChunk(
                content=[],
                usage_metadata={
                    "input_tokens": 4,
                    "output_tokens": 2,
                    "total_tokens": 6,
                },
            ),
        )
    )
    result = asyncio.run(
        ainvoke_with_details(
            model, "prompt", protocol=ProtocolKind.RESPONSES, stream=True
        )
    )
    assert result.message.text == "shown"
    assert result.message.tool_calls[0]["id"] == "call_1"
    assert result.message.tool_calls[0]["args"] == {}
    assert result.details.input_tokens == 4
    assert result.details.output_tokens == 2
    assert result.details.ttft_ms is not None
    assert 0 <= result.details.ttft_ms <= result.details.duration_ms
    assert model.closed


def test_no_first_text_for_empty_text_or_model_stream_fallback() -> None:
    for model in (
        ScriptedModel(chunks=(AIMessageChunk(content=" "),)),
        ScriptedModel(disable_streaming=True),
    ):
        result = asyncio.run(
            ainvoke_with_details(
                model, "prompt", protocol=ProtocolKind.ANTHROPIC_MESSAGES, stream=True
            )
        )
        assert result.details.ttft_ms is None


@pytest.mark.parametrize("stream", [False, True])
def test_native_errors_propagate(stream: bool) -> None:
    error = RuntimeError("provider failure")
    model = ScriptedModel(chunks=(AIMessageChunk(content="partial"),), error=error)
    with pytest.raises(RuntimeError) as captured:
        asyncio.run(
            ainvoke_with_details(
                model, "prompt", protocol=ProtocolKind.RESPONSES, stream=stream
            )
        )
    assert captured.value is error
    assert model.closed is stream


def test_cancelled_stream_is_closed() -> None:
    model = ScriptedModel(
        chunks=(AIMessageChunk(content="partial"),), wait_after_chunks=True
    )
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            ainvoke_with_details(
                model, "prompt", protocol=ProtocolKind.RESPONSES, stream=True
            )
        )
    assert model.closed


def test_direct_usage_edge_cases_and_protocol_mapping() -> None:
    message = AIMessage(
        content="answer",
        usage_metadata={
            "input_tokens": 20,
            "output_tokens": 4,
            "total_tokens": 24,
            "input_token_details": {
                "cache_read": 12,
                "cache_creation": 3,
                "priority_cache_read": 3,
                "flex_cache_creation": 2,
                "ephemeral_5m_input_tokens": 5,
                "ephemeral_1h_input_tokens": 7,
            },
            "output_token_details": {
                "reasoning": 1,
                "priority_reasoning": 2,
                "flex_reasoning": 3,
            },
        },
        response_metadata={
            "finish_reason": "stop",
            "model_name": "actual-model",
            "headers": {"Request-ID": "header-id"},
        },
    )
    result = asyncio.run(
        ainvoke_with_details(
            ScriptedModel(message=message),
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
        )
    )
    details = result.details
    assert details.input_tokens == 20
    assert details.cache_read_tokens == 15
    assert details.cache_creation_tokens == 12
    assert details.reasoning_tokens == 6
    assert details.cache_hit_rate == 0.75
    assert details.model == "actual-model"
    assert details.request_id == "header-id"
    assert details.ttft_ms is None


def test_anthropic_ttl_without_generic_creation_and_unknown_chat_usage() -> None:
    message = AIMessage(
        content="answer",
        usage_metadata={
            "input_tokens": 15,
            "output_tokens": 2,
            "total_tokens": 17,
            "input_token_details": {
                "ephemeral_5m_input_tokens": 5,
                "ephemeral_1h_input_tokens": 4,
            },
        },
        response_metadata={"stop_reason": "end_turn"},
    )
    anthropic = asyncio.run(
        ainvoke_with_details(
            ScriptedModel(message=message),
            "prompt",
            protocol=ProtocolKind.ANTHROPIC_MESSAGES,
        )
    )
    assert anthropic.details.cache_creation_tokens == 9
    assert anthropic.details.cache_read_tokens is None
    assert anthropic.details.cache_hit_rate is None
    assert anthropic.details.finish_reason == "end_turn"
    chat_message = AIMessage(
        content="answer",
        response_metadata={
            "token_usage": {"prompt_tokens": None, "completion_tokens": -1},
            "finish_reason": "stop",
        },
    )
    chat = asyncio.run(
        ainvoke_with_details(
            ScriptedModel(message=chat_message),
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
        )
    )
    assert chat.details.input_tokens is None
    assert chat.details.output_tokens is None
    assert chat.details.response_status is None


def test_anthropic_stream_unknown_and_restored_input_usage() -> None:
    missing = ScriptedModel(
        chunks=(
            AIMessageChunk(content="answer"),
            AIMessageChunk(
                content="",
                usage_metadata={
                    "input_tokens": 0,
                    "output_tokens": 20,
                    "total_tokens": 20,
                    "input_token_details": {},
                },
            ),
        )
    )
    result = asyncio.run(
        ainvoke_with_details(
            missing, "prompt", protocol=ProtocolKind.ANTHROPIC_MESSAGES, stream=True
        )
    )
    assert result.details.input_tokens is None
    assert result.details.output_tokens == 20
    assert result.details.cache_read_tokens is None
    assert result.details.cache_hit_rate is None

    restored = ScriptedModel(
        chunks=(
            AIMessageChunk(
                content="",
                usage_metadata={
                    "input_tokens": 100,
                    "output_tokens": 0,
                    "total_tokens": 100,
                    "input_token_details": {
                        "cache_read": 80,
                        "cache_creation": 5,
                    },
                },
            ),
            AIMessageChunk(content="answer"),
            AIMessageChunk(
                content="",
                usage_metadata={
                    "input_tokens": 0,
                    "output_tokens": 20,
                    "total_tokens": 20,
                },
            ),
        )
    )
    result = asyncio.run(
        ainvoke_with_details(
            restored, "prompt", protocol=ProtocolKind.ANTHROPIC_MESSAGES, stream=True
        )
    )
    assert result.details.input_tokens == 100
    assert result.details.cache_read_tokens == 80
    assert result.details.cache_hit_rate == 0.8


def test_chat_completions_stream_options_are_forwarded_unchanged() -> None:
    default = ScriptedModel(chunks=(AIMessageChunk(content="answer"),))
    asyncio.run(
        ainvoke_with_details(
            default, "prompt", protocol=ProtocolKind.CHAT_COMPLETIONS, stream=True
        )
    )
    assert default.received_stream_usage is None
    assert default.received_stream_options is None

    native = ScriptedModel(chunks=(AIMessageChunk(content="answer"),))
    asyncio.run(
        ainvoke_with_details(
            native,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_options={"include_usage": False},
        )
    )
    assert native.received_stream_usage is False
    assert native.received_stream_options == {"include_usage": False}

    explicit = ScriptedModel(chunks=(AIMessageChunk(content="answer"),))
    asyncio.run(
        ainvoke_with_details(
            explicit,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_usage=True,
        )
    )
    assert explicit.received_stream_usage is True


def test_stream_option_siblings_survive_explicit_usage() -> None:
    model = ScriptedModel(chunks=(AIMessageChunk(content="answer"),))
    asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_usage=True,
            stream_options={"include_usage": False, "include_obfuscation": True},
        )
    )
    assert model.received_stream_usage is False
    assert model.received_stream_options == {
        "include_usage": True,
        "include_obfuscation": True,
    }


def test_first_class_extra_body_stream_options_without_call_mapping() -> None:
    model = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        extra_body={
            "stream_options": {"include_usage": False, "include_obfuscation": True}
        },
    )
    result = asyncio.run(
        ainvoke_with_details(
            model, "prompt", protocol=ProtocolKind.CHAT_COMPLETIONS, stream=True
        )
    )
    assert result.message.text == "answer"


def test_nested_extra_body_null_is_preserved_without_call_choice() -> None:
    from spawn_join_llm_provider_langchain.invocation import _prepare_stream_kwargs

    model = ScriptedModel(
        model_kwargs={"stream_options": {"include_usage": True}},
        extra_body={"stream_options": None, "model_hint": "preserved"},
    )
    prepared = _prepare_stream_kwargs(model, ProtocolKind.CHAT_COMPLETIONS, {})
    assert "stream_options" not in prepared

    cleared = _prepare_stream_kwargs(
        model, ProtocolKind.CHAT_COMPLETIONS, {"stream_options": None}
    )
    assert "stream_options" not in cleared
    assert cleared["extra_body"] == {"model_hint": "preserved"}
    assert model.extra_body == {"stream_options": None, "model_hint": "preserved"}


def test_explicit_extra_body_none_clears_model_stream_options() -> None:
    model = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        model_kwargs={"stream_options": {"include_usage": True}},
    )
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            extra_body=None,
        )
    )
    assert result.message.text == "answer"


def test_explicit_stream_options_none_clears_model_options() -> None:
    model = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        model_kwargs={"stream_options": {"include_usage": True}},
    )
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_options=None,
        )
    )
    assert result.message.text == "answer"


def test_call_stream_options_win_over_model_stream_usage() -> None:
    model = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        model_kwargs={"stream_options": {"include_usage": True}},
        stream_usage=False,
    )
    asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
        )
    )
    assert model.received_stream_options == {"include_usage": True}
    assert model.received_stream_usage is False

    configured_call = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        model_kwargs={"stream_usage": True},
    )
    result = asyncio.run(
        ainvoke_with_details(
            configured_call,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_options={"include_obfuscation": False},
        )
    )
    assert result.message.text == "answer"


def test_explicit_model_field_precedence_helper() -> None:
    from spawn_join_llm_provider_langchain.invocation import _prepare_stream_kwargs

    model = ScriptedModel(
        model_kwargs={"stream_options": {"include_usage": True}},
        stream_usage=False,
    )
    model.model_fields_set.add("stream_usage")
    prepared = _prepare_stream_kwargs(model, ProtocolKind.CHAT_COMPLETIONS, {})
    assert prepared["stream_options"] == {"include_usage": True}


def test_stream_option_source_merge_branches() -> None:
    from spawn_join_llm_provider_langchain.invocation import _prepare_stream_kwargs

    model = ScriptedModel(
        model_kwargs={
            "stream_options": {"model_option": True},
            "stream_usage": True,
        }
    )
    prepared = _prepare_stream_kwargs(
        model,
        ProtocolKind.CHAT_COMPLETIONS,
        {
            "stream_options": {"call_option": True},
            "extra_body": {"stream_options": {"extra_option": True}},
        },
    )
    assert prepared["extra_body"]["stream_options"] == {
        "model_option": True,
        "extra_option": True,
        "call_option": True,
        "include_usage": True,
    }
    call_only = _prepare_stream_kwargs(
        model,
        ProtocolKind.CHAT_COMPLETIONS,
        {"stream_options": {"call_option": True}},
    )
    assert call_only["stream_options"] == {
        "model_option": True,
        "call_option": True,
        "include_usage": True,
    }


def test_model_kwargs_stream_usage_is_forwarded_without_leaking_to_sdk_payload() -> (
    None
):
    model = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        model_kwargs={"stream_usage": True},
    )
    asyncio.run(
        ainvoke_with_details(
            model, "prompt", protocol=ProtocolKind.CHAT_COMPLETIONS, stream=True
        )
    )
    assert model.received_stream_usage is None
    assert model.chunks[0].text == "answer"

    configured = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        model_kwargs={
            "stream_options": {"include_obfuscation": False},
            "stream_usage": True,
        },
    )
    result = asyncio.run(
        ainvoke_with_details(
            configured,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
        )
    )
    assert result.message.text == "answer"


def test_model_stream_options_are_merged_without_losing_siblings() -> None:
    model = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        model_kwargs={"stream_options": {"include_obfuscation": False}},
        stream_usage=True,
    )
    model.model_fields_set.add("stream_usage")
    asyncio.run(
        ainvoke_with_details(
            model, "prompt", protocol=ProtocolKind.CHAT_COMPLETIONS, stream=True
        )
    )
    assert model.received_stream_usage is False
    assert model.received_stream_options == {
        "include_usage": True,
        "include_obfuscation": False,
    }


def test_extra_body_stream_options_are_merged_and_cleaned() -> None:
    model = ScriptedModel(
        chunks=(AIMessageChunk(content="answer"),),
        model_kwargs={
            "extra_body": {
                "stream_options": {"include_obfuscation": False},
                "model_field": "model-value",
            }
        },
        stream_usage=True,
    )
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_usage=True,
            stream_options={"include_obfuscation": True},
            extra_body={
                "stream_options": {"include_usage": False},
                "call_field": "call-value",
            },
        )
    )
    assert result.message.text == "answer"


def test_extra_body_stream_options_are_removed_from_regular_fallback() -> None:
    model = ScriptedModel(
        disable_streaming=True,
        model_kwargs={
            "extra_body": {
                "stream_options": {"include_usage": True},
                "model_field": "preserved",
            }
        },
    )
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            extra_body={"stream_options": {"include_usage": True}},
        )
    )
    assert result.message.text == "answer"

    with_call_field = ScriptedModel(disable_streaming=True)
    result = asyncio.run(
        ainvoke_with_details(
            with_call_field,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            extra_body={
                "stream_options": {"include_usage": True},
                "call_field": "preserved",
            },
        )
    )
    assert result.message.text == "answer"

    model_only_stream_options = ScriptedModel(
        disable_streaming=True,
        model_kwargs={"extra_body": {"stream_options": {"include_usage": True}}},
    )
    result = asyncio.run(
        ainvoke_with_details(
            model_only_stream_options,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
        )
    )
    assert result.message.text == "answer"


def test_first_class_extra_body_is_removed_from_regular_fallback() -> None:
    model = ScriptedModel(
        disable_streaming=True,
        extra_body={"stream_options": {"include_usage": True}},
    )
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
        )
    )
    assert result.message.text == "answer"


def test_model_stream_options_are_removed_from_regular_fallback() -> None:
    model = ScriptedModel(
        disable_streaming=True,
        model_kwargs={"stream_options": {"include_usage": True}},
    )
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
        )
    )
    assert result.message.text == "answer"


def test_tool_calling_streaming_opt_out_uses_regular_invoke() -> None:
    model = ScriptedModel(disable_streaming="tool_calling")
    asyncio.run(
        ainvoke_with_details(
            model,
            "prompt",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_usage=True,
            stream_options={"include_usage": True},
            tools=[{"type": "function", "function": {"name": "lookup"}}],
        )
    )
    assert model.received_generate_kwargs["stream"] is False
    assert "stream_usage" not in model.received_generate_kwargs
    assert "stream_options" not in model.received_generate_kwargs


def test_anthropic_partial_snapshot_branches() -> None:
    model = ScriptedModel(
        chunks=(
            AIMessageChunk(
                content="answer",
                usage_metadata={
                    "input_tokens": 15,
                    "output_tokens": 1,
                    "total_tokens": 16,
                },
            ),
            AIMessageChunk(
                content="",
                usage_metadata={
                    "input_tokens": 0,
                    "output_tokens": 20,
                    "total_tokens": 20,
                },
            ),
        )
    )
    result = asyncio.run(
        ainvoke_with_details(
            model, "prompt", protocol=ProtocolKind.ANTHROPIC_MESSAGES, stream=True
        )
    )
    assert result.details.input_tokens is None
    assert result.details.output_tokens == 20

    cache_only = ScriptedModel(
        chunks=(
            AIMessageChunk(
                content="answer",
                usage_metadata={
                    "input_tokens": 80,
                    "output_tokens": 20,
                    "total_tokens": 100,
                    "input_token_details": {"cache_read": 80},
                },
            ),
        )
    )
    result = asyncio.run(
        ainvoke_with_details(
            cache_only,
            "prompt",
            protocol=ProtocolKind.ANTHROPIC_MESSAGES,
            stream=True,
        )
    )
    assert result.details.input_tokens is None
    assert result.details.cache_read_tokens == 80
    assert result.details.cache_hit_rate is None


def test_anthropic_cumulative_stream_usage_uses_latest_snapshot() -> None:
    model = ScriptedModel(
        chunks=(
            AIMessageChunk(
                content="answer",
                usage_metadata={
                    "input_tokens": 100,
                    "output_tokens": 12,
                    "total_tokens": 112,
                    "input_token_details": {
                        "cache_read": 80,
                        "cache_creation": 5,
                    },
                    "output_token_details": {"reasoning": 4},
                },
            ),
            AIMessageChunk(
                content="",
                usage_metadata={
                    "input_tokens": 0,
                    "output_tokens": 20,
                    "total_tokens": 20,
                    "input_token_details": {},
                    "output_token_details": {"reasoning": 7},
                },
            ),
        )
    )
    result = asyncio.run(
        ainvoke_with_details(
            model, "prompt", protocol=ProtocolKind.ANTHROPIC_MESSAGES, stream=True
        )
    )
    assert result.details.input_tokens == 100
    assert result.details.output_tokens == 20
    assert result.details.cache_read_tokens == 80
    assert result.details.cache_creation_tokens == 5
    assert result.details.reasoning_tokens == 7


def test_cache_creation_without_ttl_breakdown() -> None:
    message = AIMessage(
        content="answer",
        usage_metadata={
            "input_tokens": 10,
            "output_tokens": 2,
            "total_tokens": 12,
            "input_token_details": {"cache_creation": 4},
        },
    )
    result = asyncio.run(
        ainvoke_with_details(
            ScriptedModel(message=message),
            "prompt",
            protocol=ProtocolKind.ANTHROPIC_MESSAGES,
        )
    )
    assert result.details.cache_creation_tokens == 4


def test_non_message_stream_chunk_is_rejected() -> None:
    with pytest.raises(TypeError, match="AIMessageChunk or AIMessage"):
        asyncio.run(
            ainvoke_with_details(
                cast(BaseChatModel, RunnableLambda(lambda value, **_: value)),
                "prompt",
                protocol=ProtocolKind.RESPONSES,
                stream=True,
            )
        )


def test_non_message_model_result_is_rejected() -> None:
    with pytest.raises(TypeError, match="AIMessage"):
        asyncio.run(
            ainvoke_with_details(
                cast(BaseChatModel, RunnableLambda(lambda value, **_: value)),
                "prompt",
                protocol=ProtocolKind.RESPONSES,
            )
        )


def test_empty_stream_raises_native_value_error() -> None:
    with pytest.raises(ValueError, match="No generation chunks"):
        asyncio.run(
            ainvoke_with_details(
                ScriptedModel(),
                "prompt",
                protocol=ProtocolKind.RESPONSES,
                stream=True,
            )
        )
