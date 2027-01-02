"""Prepare stream options and regular-call fallbacks for LangChain models."""

from collections.abc import Mapping
from typing import Any, cast

from langchain_core.language_models import BaseChatModel

from spawn_join_llm_provider import ProtocolKind

from ._invocation_metadata import _mapping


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
