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


def _mapping(value: object) -> Mapping[object, object]:
    return value if isinstance(value, Mapping) else {}


def _count(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _sum_reported(values: Mapping[object, object], *keys: str) -> int | None:
    counts = [count for key in keys if (count := _count(values.get(key))) is not None]
    return sum(counts) if counts else None


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _request_id(response: Mapping[object, object]) -> str | None:
    headers = _mapping(response.get("headers"))
    for key, value in headers.items():
        if (
            isinstance(key, str)
            and key.lower() in {"x-request-id", "request-id"}
            and (request_id := _text(value))
        ):
            return request_id
    return None


def _finish_reason(
    protocol: ProtocolKind, response: Mapping[object, object]
) -> str | None:
    if protocol is ProtocolKind.RESPONSES:
        return _text(_mapping(response.get("incomplete_details")).get("reason"))
    if protocol is ProtocolKind.ANTHROPIC_MESSAGES:
        return _text(response.get("stop_reason"))
    return _text(response.get("finish_reason"))


def _cache_creation(input_details: Mapping[object, object]) -> int | None:
    reported = _sum_reported(
        input_details,
        "cache_creation",
        "priority_cache_creation",
        "flex_cache_creation",
    )
    # Anthropic may report creation tokens only as a TTL breakdown.
    by_ttl = _sum_reported(
        input_details, "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens"
    )
    if reported is None:
        return by_ttl
    if by_ttl is None:
        return reported
    return max(reported, by_ttl)


def _details(
    message: AIMessage,
    protocol: ProtocolKind,
    duration_ms: float,
    ttft_ms: float | None,
    session_id: str | None,
    usage_override: Mapping[object, object] | None,
) -> InvocationDetails:
    usage = usage_override if usage_override is not None else message.usage_metadata
    response = _mapping(message.response_metadata)
    input_details = _mapping(usage.get("input_token_details") if usage else None)
    output_details = _mapping(usage.get("output_token_details") if usage else None)
    input_tokens = _count(usage.get("input_tokens")) if usage else None
    output_tokens = _count(usage.get("output_tokens")) if usage else None
    raw_usage = response.get("token_usage")
    if protocol is ProtocolKind.CHAT_COMPLETIONS and isinstance(raw_usage, Mapping):
        # The OpenAI adapter can synthesize zero for absent counters.
        input_tokens = _count(raw_usage.get("prompt_tokens"))
        output_tokens = _count(raw_usage.get("completion_tokens"))
    cache_read = _sum_reported(
        input_details, "cache_read", "priority_cache_read", "flex_cache_read"
    )
    cache_hit_rate = (
        cache_read / input_tokens
        if input_tokens and cache_read is not None and cache_read <= input_tokens
        else None
    )
    return InvocationDetails(
        protocol=protocol,
        duration_ms=duration_ms,
        ttft_ms=ttft_ms,
        session_id=session_id,
        request_id=_request_id(response),
        response_id=_text(response.get("id")),
        model=_text(response.get("model_name")) or _text(response.get("model")),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read,
        cache_creation_tokens=_cache_creation(input_details),
        reasoning_tokens=_sum_reported(
            output_details, "reasoning", "priority_reasoning", "flex_reasoning"
        ),
        cache_hit_rate=cache_hit_rate,
        finish_reason=_finish_reason(protocol, response),
        response_status=(
            _text(response.get("status"))
            if protocol is ProtocolKind.RESPONSES
            else None
        ),
    )


def _streaming_disabled(model: BaseChatModel, kwargs: Mapping[str, object]) -> bool:
    disabled = getattr(model, "disable_streaming", False)
    if disabled is True or (disabled == "tool_calling" and bool(kwargs.get("tools"))):
        return True
    fields = getattr(model, "model_fields_set", set())
    return "streaming" in fields and getattr(model, "streaming", None) is False


def _prepare_stream_kwargs(
    model: BaseChatModel,
    protocol: ProtocolKind,
    kwargs: Mapping[str, object],
) -> dict[str, Any]:
    prepared = dict(kwargs)
    if protocol is not ProtocolKind.CHAT_COMPLETIONS:
        return prepared

    model_kwargs = getattr(model, "model_kwargs", {})
    model_options = (
        model_kwargs.get("stream_options")
        if isinstance(model_kwargs, Mapping)
        else None
    )
    call_options_present = "stream_options" in prepared
    call_options = prepared.get("stream_options")
    model_extra = (
        model_kwargs.get("extra_body")
        if isinstance(model_kwargs, Mapping) and "extra_body" in model_kwargs
        else getattr(model, "extra_body", None)
    )
    call_extra_present = "extra_body" in prepared
    call_extra = prepared.get("extra_body")
    effective_source = call_extra if call_extra_present else model_extra
    clear_model_options = call_options_present and call_options is None
    if (
        clear_model_options
        and not call_extra_present
        and isinstance(model_extra, Mapping)
        and "stream_options" in model_extra
    ):
        # The SDK merges extra_body into the final payload after top-level options.
        effective_source = {
            key: value for key, value in model_extra.items() if key != "stream_options"
        }
        prepared["extra_body"] = effective_source
    effective_extra_has_option = (
        isinstance(effective_source, Mapping) and "stream_options" in effective_source
    )
    effective_extra_options = (
        effective_source.get("stream_options")
        if isinstance(effective_source, Mapping)
        else None
    )
    explicit_usage = prepared.get("stream_usage")
    if effective_extra_has_option and effective_extra_options is None:
        if not isinstance(call_options, Mapping) and not isinstance(
            explicit_usage, bool
        ):
            # Preserve an explicit nested null when no more-specific caller
            # option exists. The SDK will serialize it unchanged.
            prepared.pop("stream_options", None)
            return prepared
        # A concrete caller choice can replace the nested null before the SDK's
        # late extra-body merge.
        effective_extra_options = {}
    configured_model_usage = (
        model_kwargs.get("stream_usage") if isinstance(model_kwargs, Mapping) else None
    )
    model_fields = getattr(model, "model_fields_set", set())
    if configured_model_usage is None and "stream_usage" in model_fields:
        configured_model_usage = getattr(model, "stream_usage", None)

    if clear_model_options and not isinstance(effective_extra_options, Mapping):
        # LangChain dereferences null stream_options. Remove the call key and
        # remove the model default in the stream-model copy; no extra-body
        # stream option should be synthesized.
        prepared.pop("stream_options", None)
        prepared["stream_usage"] = (
            explicit_usage if isinstance(explicit_usage, bool) else False
        )
        return prepared

    if isinstance(effective_extra_options, Mapping):
        effective_extra = dict(cast(Mapping[object, object], effective_source))
        effective_stream_options: dict[object, object] = {}
        if not clear_model_options and isinstance(model_options, Mapping):
            effective_stream_options.update(model_options)
        effective_stream_options.update(effective_extra_options)
        if isinstance(call_options, Mapping):
            effective_stream_options.update(call_options)
        if isinstance(explicit_usage, bool):
            effective_stream_options["include_usage"] = explicit_usage
        elif (
            not clear_model_options
            and "include_usage" not in effective_stream_options
            and isinstance(configured_model_usage, bool)
        ):
            effective_stream_options["include_usage"] = configured_model_usage
        effective_extra["stream_options"] = effective_stream_options
        prepared["extra_body"] = effective_extra
        prepared.pop("stream_options", None)
        prepared["stream_usage"] = False
        return prepared

    if isinstance(call_options, Mapping):
        preserved: dict[object, object] = {}
        if isinstance(model_options, Mapping):
            preserved.update(model_options)
        preserved.update(call_options)
        if isinstance(explicit_usage, bool):
            preserved["include_usage"] = explicit_usage
        elif "include_usage" not in preserved and isinstance(
            configured_model_usage, bool
        ):
            preserved["include_usage"] = configured_model_usage
        prepared["stream_options"] = preserved
        prepared["stream_usage"] = False
        return prepared

    if isinstance(model_options, Mapping):
        preserved = dict(model_options)
        if isinstance(explicit_usage, bool):
            preserved["include_usage"] = explicit_usage
        elif "include_usage" not in preserved and isinstance(
            configured_model_usage, bool
        ):
            preserved["include_usage"] = configured_model_usage
        prepared["stream_options"] = preserved
        prepared["stream_usage"] = False
        return prepared

    if isinstance(explicit_usage, bool):
        prepared["stream_usage"] = explicit_usage
    elif isinstance(configured_model_usage, bool):
        prepared["stream_usage"] = configured_model_usage
    return prepared


def _without_stream_extra(extra_body: object) -> object:
    stream_keys = {"stream", "stream_usage", "stream_options"}
    if isinstance(extra_body, Mapping) and stream_keys.intersection(extra_body):
        return {
            key: value for key, value in extra_body.items() if key not in stream_keys
        }
    return extra_body


def _without_stream_options(options: Mapping[str, object]) -> dict[str, Any]:
    prepared: dict[str, Any] = {
        key: value
        for key, value in options.items()
        if key not in {"stream_usage", "stream_options"}
    }
    if "extra_body" in prepared:
        prepared["extra_body"] = _without_stream_extra(prepared["extra_body"])
    return prepared


def _regular_model(model: BaseChatModel) -> BaseChatModel:
    update: dict[str, object] = {}
    model_kwargs = _mapping(getattr(model, "model_kwargs", None))
    cleaned_kwargs = _without_stream_options(cast(Mapping[str, object], model_kwargs))
    if len(cleaned_kwargs) != len(model_kwargs) or cleaned_kwargs.get(
        "extra_body"
    ) is not model_kwargs.get("extra_body"):
        update["model_kwargs"] = cleaned_kwargs
    extra_body = getattr(model, "extra_body", None)
    cleaned_extra = _without_stream_extra(extra_body)
    if cleaned_extra is not extra_body:
        update["extra_body"] = cleaned_extra
    return model.model_copy(update=update) if update else model


def _input_detail_total(details: Mapping[object, object]) -> int:
    cache_read = (
        _sum_reported(details, "cache_read", "priority_cache_read", "flex_cache_read")
        or 0
    )
    cache_creation = _cache_creation(details) or 0
    return cache_read + cache_creation


def _anthropic_stream_usage(
    chunks: list[AIMessageChunk],
) -> dict[object, object] | None:
    """Build usage from Anthropic's cumulative per-delta snapshots.

    LangChain adds chunk usage when it merges messages, but Anthropic's
    ``message_delta`` usage is cumulative. The latest reported value wins and
    omitted nested fields remain from the last snapshot that supplied them.
    """
    snapshots = [chunk.usage_metadata for chunk in chunks if chunk.usage_metadata]
    if not snapshots:
        return None

    base_input_tokens: int | None = None
    cache_creation_seen = False
    output_tokens = 0
    input_details: dict[object, object] = {}
    output_details: dict[object, object] = {}
    for snapshot in snapshots:
        current_input = _count(snapshot.get("input_tokens"))
        current_input_details = _mapping(snapshot.get("input_token_details"))
        current_detail_total = _input_detail_total(current_input_details)
        if _cache_creation(current_input_details) is not None:
            cache_creation_seen = True
        if current_input is not None:
            if current_input > current_detail_total:
                base_input_tokens = current_input - current_detail_total
            elif current_input == 0 and not current_input_details:
                # Anthropic's output-only delta is normalized to zero input.
                pass
            elif base_input_tokens is None and current_input == current_detail_total:
                # This delta contains only cache components; the uncached part is
                # unavailable through the public LangChain seam.
                pass
        if current_input_details:
            input_details.update(current_input_details)

        current_output = _count(snapshot.get("output_tokens"))
        if current_output is not None and not (
            current_output == 0 and output_tokens > 0
        ):
            output_tokens = current_output
        current_output_details = _mapping(snapshot.get("output_token_details"))
        if current_output_details:
            output_details.update(current_output_details)

    has_cache_read = (
        _sum_reported(
            input_details, "cache_read", "priority_cache_read", "flex_cache_read"
        )
        is not None
    )
    input_tokens = (
        base_input_tokens + _input_detail_total(input_details)
        if base_input_tokens is not None and has_cache_read and cache_creation_seen
        else None
    )
    usage: dict[object, object] = {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": (
            input_tokens + output_tokens if input_tokens is not None else output_tokens
        ),
    }
    if input_details:
        usage["input_token_details"] = dict(input_details)
    if output_details:
        usage["output_token_details"] = dict(output_details)
    return usage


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
