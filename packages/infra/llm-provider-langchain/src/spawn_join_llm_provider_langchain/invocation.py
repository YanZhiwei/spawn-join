"""Opt-in invocation details alongside a native LangChain response."""

from collections.abc import AsyncGenerator, Mapping
from contextlib import aclosing
from dataclasses import dataclass
from time import perf_counter
from typing import Any, cast

from langchain_core.language_models import BaseChatModel, LanguageModelInput
from langchain_core.messages import AIMessage, AIMessageChunk, message_chunk_to_message
from langchain_core.runnables import RunnableConfig

from spawn_join_llm_provider import ProtocolKind

from ._invocation_metadata import _details, _mapping
from ._stream_options import (
    _prepare_stream_kwargs,
    _regular_model,
    _streaming_disabled,
    _without_stream_options,
)
from ._stream_usage import _anthropic_stream_usage


@dataclass(frozen=True, slots=True, kw_only=True)
class InvocationDetails:
    """Usage, timing, and identifiers observed for one invocation."""

    protocol: ProtocolKind
    duration_ms: float
    ttft_ms: float | None = None
    session_id: str | None = None
    request_id: str | None = None
    response_id: str | None = None
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    reasoning_tokens: int | None = None
    cache_hit_rate: float | None = None
    finish_reason: str | None = None
    response_status: str | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class InvocationResult:
    """The model's assistant message and details from the same invocation."""

    message: AIMessage
    details: InvocationDetails


async def ainvoke_with_details(
    model: BaseChatModel,
    input: LanguageModelInput,
    *,
    protocol: ProtocolKind,
    session_id: str | None = None,
    stream: bool = False,
    config: RunnableConfig | None = None,
    **kwargs: Any,
) -> InvocationResult:
    """Invoke a model with its configured protocol and return observed details.

    With ``stream=True``, consume the stream and return the combined answer.
    Caller choices take precedence over model stream options. The default path
    uses native ``ainvoke`` with its cache and model- or callback-driven streaming.
    When streaming is disabled, the regular request omits streaming-only options.
    Missing usage and upstream identifiers are ``None``.
    """
    started_at = perf_counter()
    ttft_ms = None
    usage_for_details: Mapping[object, object] | None = None
    streaming_disabled = _streaming_disabled(model, kwargs)
    if stream and not streaming_disabled:
        stream_kwargs = _prepare_stream_kwargs(model, protocol, kwargs)
        stream_model = model
        model_kwargs = getattr(model, "model_kwargs", {})
        if protocol is not ProtocolKind.ANTHROPIC_MESSAGES and isinstance(
            model_kwargs, Mapping
        ):
            cleaned_model_kwargs = dict(model_kwargs)
            changed = False
            if "stream_usage" in cleaned_model_kwargs:
                cleaned_model_kwargs.pop("stream_usage")
                changed = True
            call_extra = kwargs.get("extra_body")
            extra_has_stream_options = isinstance(call_extra, Mapping) and (
                "stream_options" in call_extra
            )
            model_stream_options_null = (
                "stream_options" in model_kwargs
                and model_kwargs.get("stream_options") is None
            )
            clear_model_options = (
                extra_has_stream_options
                or ("stream_options" in kwargs and kwargs["stream_options"] is None)
                or model_stream_options_null
            )
            if clear_model_options and "stream_options" in cleaned_model_kwargs:
                cleaned_model_kwargs.pop("stream_options")
                changed = True
            if "extra_body" in kwargs and "extra_body" in cleaned_model_kwargs:
                cleaned_model_kwargs.pop("extra_body")
                changed = True
            if changed or "extra_body" in kwargs or clear_model_options:
                update: dict[str, object] = {"model_kwargs": cleaned_model_kwargs}
                if "extra_body" in kwargs:
                    update["extra_body"] = None
                stream_model = model.model_copy(update=update)
        iterator = cast(
            AsyncGenerator[AIMessageChunk, None],
            stream_model.astream(input, config=config, **stream_kwargs),
        )
        chunks: list[AIMessageChunk] = []
        async with aclosing(iterator):
            async for chunk in iterator:
                if not isinstance(chunk, AIMessage):
                    raise TypeError(
                        "Chat model stream must yield AIMessageChunk or AIMessage"
                    )
                if not isinstance(chunk, AIMessageChunk):
                    message = chunk
                    break
                if ttft_ms is None and chunk.text.strip():
                    ttft_ms = (perf_counter() - started_at) * 1000
                chunks.append(chunk)
            else:
                if not chunks:
                    raise ValueError("No generation chunks were returned")
                message = cast(
                    AIMessage, message_chunk_to_message(chunks[0] + chunks[1:])
                )
                if protocol is ProtocolKind.ANTHROPIC_MESSAGES and (
                    usage := _anthropic_stream_usage(chunks)
                ):
                    usage_for_details = usage
                    if usage.get("input_tokens") is not None:
                        message = message.model_copy(update={"usage_metadata": usage})
                    else:
                        # Native UsageMetadata requires a complete integer
                        # input/total shape. Keep unknown totals in details and
                        # omit the invalid or inflated native record.
                        message = message.model_copy(update={"usage_metadata": None})
    elif streaming_disabled:
        regular_kwargs = _without_stream_options(kwargs)
        model_kwargs = _mapping(getattr(model, "model_kwargs", None))
        provider_stream_default = (
            protocol is not ProtocolKind.ANTHROPIC_MESSAGES
            and getattr(model, "streaming", None) is True
        )
        if stream or model_kwargs.get("stream", provider_stream_default):
            # Provider defaults can still request streaming after LangChain opts out.
            regular_kwargs["stream"] = False
        regular_model = _regular_model(model)
        message = await regular_model.ainvoke(input, config=config, **regular_kwargs)
    else:
        message = await model.ainvoke(input, config=config, **kwargs)

    if not isinstance(message, AIMessage):
        raise TypeError("Chat model response must be an AIMessage")
    duration_ms = (perf_counter() - started_at) * 1000
    return InvocationResult(
        message=message,
        details=_details(
            message,
            protocol,
            duration_ms,
            ttft_ms,
            session_id,
            usage_override=usage_for_details,
        ),
    )
