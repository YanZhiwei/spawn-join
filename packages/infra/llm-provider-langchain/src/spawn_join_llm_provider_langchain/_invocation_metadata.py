"""Normalize response metadata and token usage for one invocation."""

from collections.abc import Mapping
from typing import TYPE_CHECKING

from langchain_core.messages import AIMessage

from spawn_join_llm_provider import ProtocolKind

if TYPE_CHECKING:
    from .invocation import InvocationDetails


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
) -> "InvocationDetails":
    from .invocation import InvocationDetails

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
