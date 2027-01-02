"""Collect usage snapshots from streamed LangChain message chunks."""

from collections.abc import Mapping

from langchain_core.messages import AIMessageChunk

from ._invocation_metadata import (
    _cache_creation,
    _count,
    _mapping,
    _sum_reported,
)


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
                # This delta contains only cache components; the uncached part
                # is unavailable through the public LangChain seam.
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
