"""Exercise invocation details through real SDKs and local HTTP/SSE responses."""

import asyncio
import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import SimpleQueue
from threading import Thread
from typing import Any

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_core.caches import InMemoryCache
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tracers.log_stream import LogStreamCallbackHandler
from langchain_openai import ChatOpenAI

from spawn_join_llm_provider import ProtocolKind
from spawn_join_llm_provider_langchain import (
    ChatModelConfig,
    ainvoke_with_details,
    create_chat_model,
)

_FIXTURES = Path(__file__).with_name("fixtures")
_API_PATHS = {
    ProtocolKind.CHAT_COMPLETIONS: "/v1/chat/completions",
    ProtocolKind.RESPONSES: "/v1/responses",
    ProtocolKind.ANTHROPIC_MESSAGES: "/v1/messages",
}


def _document(protocol: ProtocolKind) -> dict[str, object]:
    return json.loads(
        (_FIXTURES / protocol.value / "text.json").read_text(encoding="utf-8")
    )


def _usage(protocol: ProtocolKind) -> dict[str, object]:
    if protocol is ProtocolKind.CHAT_COMPLETIONS:
        return {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "total_tokens": 120,
            "prompt_tokens_details": {"cached_tokens": 80, "cache_write_tokens": 5},
            "completion_tokens_details": {"reasoning_tokens": 7},
        }
    if protocol is ProtocolKind.RESPONSES:
        return {
            "input_tokens": 100,
            "output_tokens": 20,
            "total_tokens": 120,
            "input_tokens_details": {"cached_tokens": 80, "cache_write_tokens": 5},
            "output_tokens_details": {"reasoning_tokens": 7},
        }
    return {
        "input_tokens": 15,
        "output_tokens": 20,
        "cache_read_input_tokens": 80,
        "cache_creation_input_tokens": 5,
        "output_tokens_details": {"thinking_tokens": 7},
    }


def _variant_usage(protocol: ProtocolKind, variant: str) -> dict[str, object]:
    usage = _usage(protocol)
    if variant in {"missing_input", "zero_input"}:
        field = (
            "prompt_tokens"
            if protocol is ProtocolKind.CHAT_COMPLETIONS
            else "input_tokens"
        )
        usage[field] = 0 if variant == "zero_input" else None
        if variant == "missing_input":
            usage.pop(field)
    elif variant in {"missing_output", "zero_output"}:
        field = (
            "completion_tokens"
            if protocol is ProtocolKind.CHAT_COMPLETIONS
            else "output_tokens"
        )
        usage[field] = 0 if variant == "zero_output" else None
        if variant == "missing_output":
            usage.pop(field)
    elif variant == "anthropic_zero":
        usage = {
            "input_tokens": 0,
            "output_tokens": 20,
            "output_tokens_details": {"thinking_tokens": 7},
        }
    return usage


def _response(protocol: ProtocolKind, variant: str) -> dict[str, object]:
    response = _document(protocol)
    response["usage"] = _variant_usage(protocol, variant)
    if protocol is ProtocolKind.RESPONSES:
        response["status"] = "incomplete"
        response["incomplete_details"] = {"reason": "max_output_tokens"}
    elif protocol is ProtocolKind.ANTHROPIC_MESSAGES:
        # Anthropic input_tokens excludes cache tokens; the adapter normalizes totals.
        response["usage"] = _variant_usage(protocol, variant)
    return response


def _anthropic_events(
    response: dict[str, object], variant: str
) -> list[dict[str, object]]:
    text = "Hello from the local provider."
    message_start_usage = {
        "input_tokens": 15,
        "output_tokens": 1,
        "cache_read_input_tokens": 80,
        "cache_creation_input_tokens": 5,
    }
    events: list[dict[str, object]] = [
        {
            "type": "message_start",
            "message": {
                **response,
                "content": [],
                "stop_reason": None,
                "usage": message_start_usage,
            },
        },
        {
            "type": "content_block_start",
            "index": 0,
            "content_block": {"type": "text", "text": ""},
        },
        {
            "type": "content_block_delta",
            "index": 0,
            "delta": {"type": "text_delta", "text": text},
        },
        {"type": "content_block_stop", "index": 0},
    ]
    if variant == "anthropic_output_only":
        events.append(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {
                    "output_tokens": 20,
                    "output_tokens_details": {"thinking_tokens": 7},
                },
            }
        )
    elif variant == "anthropic_cache_only":
        events.append(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {
                    "output_tokens": 20,
                    "cache_read_input_tokens": 80,
                    "output_tokens_details": {"thinking_tokens": 7},
                },
            }
        )
    elif variant == "anthropic_base_only":
        events.append(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {
                    "input_tokens": 15,
                    "output_tokens": 20,
                    "cache_creation_input_tokens": 5,
                    "output_tokens_details": {"thinking_tokens": 7},
                },
            }
        )
    elif variant == "anthropic_output_omitted":
        events.extend(
            [
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": None, "stop_sequence": None},
                    "usage": {
                        "input_tokens": 15,
                        "output_tokens": 12,
                        "cache_read_input_tokens": 80,
                        "cache_creation_input_tokens": 5,
                        "output_tokens_details": {"thinking_tokens": 4},
                    },
                },
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {
                        "input_tokens": 15,
                        "output_tokens": 0,
                        "cache_read_input_tokens": 80,
                        "cache_creation_input_tokens": 5,
                    },
                },
            ]
        )
    elif variant == "anthropic_cumulative":
        events.extend(
            [
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": None, "stop_sequence": None},
                    "usage": {
                        "input_tokens": 15,
                        "output_tokens": 12,
                        "cache_read_input_tokens": 80,
                        "cache_creation_input_tokens": 5,
                        "output_tokens_details": {"thinking_tokens": 4},
                    },
                },
                {
                    "type": "message_delta",
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {
                        "output_tokens": 20,
                        "output_tokens_details": {"thinking_tokens": 7},
                    },
                },
            ]
        )
    else:
        events.append(
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {
                    "input_tokens": 15,
                    "output_tokens": 20,
                    "cache_read_input_tokens": 80,
                    "cache_creation_input_tokens": 5,
                    "output_tokens_details": {"thinking_tokens": 7},
                },
            }
        )
    events.append({"type": "message_stop"})
    return events


def _frames(protocol: ProtocolKind, variant: str) -> list[bytes]:
    response = _response(protocol, variant)
    usage = response["usage"]
    assert isinstance(usage, dict)
    text = "Hello from the local provider."
    if protocol is ProtocolKind.CHAT_COMPLETIONS:
        chunks = [
            {
                "choices": [
                    {"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}
                ]
            },
            {
                "choices": [
                    {"index": 0, "delta": {"content": text}, "finish_reason": None}
                ]
            },
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            {"choices": [], "usage": usage},
        ]
        return [
            *(f"data: {json.dumps(chunk)}\n\n".encode() for chunk in chunks),
            b"data: [DONE]\n\n",
        ]
    if protocol is ProtocolKind.RESPONSES:
        output = response.get("output")
        if (
            not isinstance(output, list)
            or not output
            or not isinstance(output[0], dict)
        ):
            raise AssertionError("Responses fixture output must contain one mapping")
        item = output[0]
        content = item.get("content")
        if (
            not isinstance(content, list)
            or not content
            or not isinstance(content[0], dict)
        ):
            raise AssertionError("Responses fixture output must contain content")
        content[0]["text"] = text
        events = [
            {
                "type": "response.created",
                "response": {**response, "status": "in_progress", "output": []},
            },
            {
                "type": "response.output_item.added",
                "output_index": 0,
                "item": {**item, "content": [], "status": "in_progress"},
            },
            {
                "type": "response.content_part.added",
                "item_id": item["id"],
                "output_index": 0,
                "content_index": 0,
                "part": {"type": "output_text", "text": "", "annotations": []},
            },
            {
                "type": "response.output_text.delta",
                "item_id": item["id"],
                "output_index": 0,
                "content_index": 0,
                "delta": text,
            },
            {"type": "response.output_item.done", "output_index": 0, "item": item},
            {"type": "response.incomplete", "response": response},
        ]
        return [
            f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode() for e in events
        ]
    return [
        f"event: {event['type']}\ndata: {json.dumps({**event, 'sequence_number': index})}\n\n".encode()
        for index, event in enumerate(_anthropic_events(response, variant))
    ]


@pytest.fixture
def local_provider(
    monkeypatch: pytest.MonkeyPatch,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> Iterator[str]:
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("LANGSMITH_TRACING_V2", "false")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS", raising=False)

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                self.send_error(411)
                return
            body = self.rfile.read(int(raw_length))
            provider_requests.put(
                (self.path, {k.lower(): v for k, v in self.headers.items()}, body)
            )
            if self.path not in _API_PATHS.values():
                self.send_error(404)
                return
            protocol = next(k for k, v in _API_PATHS.items() if v == self.path)
            payload = json.loads(body)
            model_name = str(payload.get("model", ""))
            variant = (
                model_name.removeprefix("integration-test-model-")
                if model_name.startswith("integration-test-model-")
                else ""
            )
            if (
                variant == "strict_fallback"
                and not payload.get("stream")
                and "stream_options" in payload
            ):
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            try:
                if payload.get("stream"):
                    frames = _frames(protocol, variant)
                    content_type = "text/event-stream"
                else:
                    frames = [json.dumps(_response(protocol, variant)).encode()]
                    content_type = "application/json"
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(sum(map(len, frames))))
                self.send_header("x-request-id", "req_local")
                self.send_header("request-id", "req_local")
                self.end_headers()
                for frame in frames:
                    self.wfile.write(frame)
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def _model(
    protocol: ProtocolKind,
    local_provider: str,
    *,
    model_name: str,
) -> BaseChatModel:
    model = create_chat_model(
        ChatModelConfig(
            protocol=protocol,
            endpoint=(
                f"{local_provider}/v1"
                if protocol is not ProtocolKind.ANTHROPIC_MESSAGES
                else local_provider
            ),
            model=model_name,
            timeout_seconds=5,
        ),
        api_key="synthetic-provider-test-key",
    )
    if protocol is not ProtocolKind.ANTHROPIC_MESSAGES:
        assert isinstance(model, ChatOpenAI)
        model.include_response_headers = True
    return model


@pytest.mark.parametrize("protocol", list(ProtocolKind))
@pytest.mark.parametrize("stream", [False, True], ids=["invoke", "stream"])
def test_protocol_usage_outcome_and_streaming(
    protocol: ProtocolKind,
    stream: bool,
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    model = _model(protocol, local_provider, model_name="integration-test-model")
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "Say hello.",
            protocol=protocol,
            session_id="caller-session",
            stream=stream,
            max_tokens=32,
        )
    )
    path, _headers, body = provider_requests.get_nowait()
    assert path == _API_PATHS[protocol]
    assert json.loads(body).get("stream", False) is stream
    assert result.message.text == "Hello from the local provider."
    details = result.details
    assert details.protocol is protocol
    assert details.input_tokens == 100
    assert details.output_tokens == 20
    assert details.cache_read_tokens == 80
    assert details.cache_creation_tokens == 5
    assert details.reasoning_tokens == 7
    assert details.cache_hit_rate == pytest.approx(0.8)
    assert details.session_id == "caller-session"
    assert details.request_id == (
        "req_local" if protocol is not ProtocolKind.ANTHROPIC_MESSAGES else None
    )
    expected_response_ids = {
        (ProtocolKind.CHAT_COMPLETIONS, False): "chatcmpl-local",
        (ProtocolKind.CHAT_COMPLETIONS, True): None,
        (ProtocolKind.RESPONSES, False): "resp_local",
        (ProtocolKind.RESPONSES, True): "resp_local",
        (ProtocolKind.ANTHROPIC_MESSAGES, False): "msg_local",
        (ProtocolKind.ANTHROPIC_MESSAGES, True): None,
    }
    assert details.response_id == expected_response_ids[(protocol, stream)]
    assert details.duration_ms >= 0
    assert (details.ttft_ms is not None) is stream
    if details.ttft_ms is not None:
        assert 0 <= details.ttft_ms <= details.duration_ms
    if protocol is ProtocolKind.CHAT_COMPLETIONS:
        assert details.finish_reason == "stop"
        assert details.response_status is None
    elif protocol is ProtocolKind.RESPONSES:
        assert details.finish_reason == "max_output_tokens"
        assert details.response_status == "incomplete"
    else:
        assert details.finish_reason == "end_turn"
        assert details.response_status is None


@pytest.mark.parametrize("protocol", list(ProtocolKind))
@pytest.mark.parametrize("model_streaming", [False, True])
def test_regular_invocation_reuses_native_cache(
    protocol: ProtocolKind,
    model_streaming: bool,
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    model = _model(protocol, local_provider, model_name="integration-test-model")
    assert isinstance(model, (ChatOpenAI, ChatAnthropic))
    model.streaming = model_streaming
    model.cache = InMemoryCache()

    async def invoke_both() -> None:
        await model.ainvoke("Say hello.", max_tokens=32)
        cached = await model.ainvoke("Say hello.", max_tokens=32)
        result = await ainvoke_with_details(
            model, "Say hello.", protocol=protocol, stream=False, max_tokens=32
        )
        assert result.message.text == cached.text == "Hello from the local provider."
        assert result.message.response_metadata == cached.response_metadata
        assert result.message.usage_metadata == cached.usage_metadata
        assert result.details.ttft_ms is None

    asyncio.run(invoke_both())
    path, _headers, body = provider_requests.get_nowait()
    assert path == _API_PATHS[protocol]
    assert json.loads(body).get("stream", False) is model_streaming
    assert provider_requests.empty()


def test_callback_streaming_preserves_native_options_and_cache(
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    protocol = ProtocolKind.CHAT_COMPLETIONS
    model = _model(protocol, local_provider, model_name="integration-test-model")
    model.cache = InMemoryCache()
    options = {"include_usage": False, "include_obfuscation": False}

    async def invoke_with_callbacks() -> None:
        await model.ainvoke(
            "Say hello.",
            config={"callbacks": [LogStreamCallbackHandler()]},
            stream_options=options,
        )
        path, _headers, body = provider_requests.get_nowait()
        assert path == _API_PATHS[protocol]
        payload = json.loads(body)
        assert payload["stream"] is True
        assert payload["stream_options"] == options

        cached = await ainvoke_with_details(
            model,
            "Say hello.",
            protocol=protocol,
            config={"callbacks": [LogStreamCallbackHandler()]},
            stream_options=options,
        )
        assert cached.message.text == "Hello from the local provider."
        assert cached.details.ttft_ms is None
        assert provider_requests.empty()

        await ainvoke_with_details(
            model,
            "Say hello again.",
            protocol=protocol,
            config={"callbacks": [LogStreamCallbackHandler()]},
            stream_options=options,
        )
        path, _headers, body = provider_requests.get_nowait()
        assert path == _API_PATHS[protocol]
        payload = json.loads(body)
        assert payload["stream"] is True
        assert payload["stream_options"] == options
        assert provider_requests.empty()

    asyncio.run(invoke_with_callbacks())


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("provider_stream_default", [False, True])
def test_streaming_disabled_strips_model_stream_options(
    stream: bool,
    provider_stream_default: bool,
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    protocol = ProtocolKind.CHAT_COMPLETIONS
    model = _model(
        protocol, local_provider, model_name="integration-test-model-strict_fallback"
    )
    assert isinstance(model, ChatOpenAI)
    model.disable_streaming = True
    model.model_kwargs = {"stream_options": {"include_usage": True}}
    if provider_stream_default:
        model.model_kwargs["stream"] = True
    model.extra_body = {
        "stream_options": {"include_obfuscation": False},
        "model_hint": "preserved",
    }
    result = asyncio.run(
        ainvoke_with_details(model, "Say hello.", protocol=protocol, stream=stream)
    )
    path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert path == _API_PATHS[protocol]
    assert payload.get("stream", False) is False
    assert "stream_options" not in payload
    assert payload["model_hint"] == "preserved"
    assert result.message.text == "Hello from the local provider."
    assert result.details.ttft_ms is None
    assert model.model_kwargs["stream_options"] == {"include_usage": True}
    assert model.model_kwargs.get("stream", False) is provider_stream_default
    assert model.extra_body["stream_options"] == {"include_obfuscation": False}
    assert provider_requests.empty()


def test_chat_completions_streaming_disabled_fallback_uses_regular_request(
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    model = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(model, ChatOpenAI)
    model.disable_streaming = True
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert payload.get("stream", False) is False
    assert "stream_usage" not in payload
    assert "stream_options" not in payload
    assert result.message.text == "Hello from the local provider."
    assert result.details.ttft_ms is None

    model = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(model, ChatOpenAI)
    model.streaming = False
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_usage=True,
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert payload.get("stream", False) is False
    assert "stream_usage" not in payload
    assert "stream_options" not in payload
    assert result.message.text == "Hello from the local provider."
    assert result.details.ttft_ms is None

    responses = _model(
        ProtocolKind.RESPONSES,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(responses, ChatOpenAI)
    responses.disable_streaming = True
    result = asyncio.run(
        ainvoke_with_details(
            responses,
            "Say hello.",
            protocol=ProtocolKind.RESPONSES,
            stream=True,
            stream_usage=True,
            stream_options={"include_usage": True},
            max_tokens=32,
        )
    )
    path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert path == _API_PATHS[ProtocolKind.RESPONSES]
    assert payload.get("stream", False) is False
    assert "stream_usage" not in payload
    assert "stream_options" not in payload
    assert result.details.ttft_ms is None

    responses.model_kwargs = {"stream_usage": True}
    result = asyncio.run(
        ainvoke_with_details(
            responses,
            "Say hello.",
            protocol=ProtocolKind.RESPONSES,
            stream=True,
            max_tokens=32,
        )
    )
    path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert path == _API_PATHS[ProtocolKind.RESPONSES]
    assert payload.get("stream", False) is False
    assert "stream_usage" not in payload
    assert result.details.ttft_ms is None

    responses_stream = _model(
        ProtocolKind.RESPONSES,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(responses_stream, ChatOpenAI)
    responses_stream.model_kwargs = {"stream_options": {"include_obfuscation": False}}
    asyncio.run(
        ainvoke_with_details(
            responses_stream,
            "Say hello.",
            protocol=ProtocolKind.RESPONSES,
            stream=True,
            extra_body={"call_hint": "kept"},
            max_tokens=32,
        )
    )
    response_path, _headers, response_body = provider_requests.get_nowait()
    response_payload = json.loads(response_body)
    assert response_path == _API_PATHS[ProtocolKind.RESPONSES]
    assert response_payload["stream_options"] == {"include_obfuscation": False}
    assert response_payload["call_hint"] == "kept"


def test_model_configured_stream_options_are_preserved_on_fallback_and_stream(
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    fallback = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model-strict_fallback",
    )
    assert isinstance(fallback, ChatOpenAI)
    fallback.disable_streaming = True
    fallback.model_kwargs = {
        "stream_options": {"include_usage": True, "include_obfuscation": False}
    }
    result = asyncio.run(
        ainvoke_with_details(
            fallback,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert payload.get("stream", False) is False
    assert "stream_options" not in payload
    assert result.details.ttft_ms is None

    fallback_call = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model-strict_fallback",
    )
    assert isinstance(fallback_call, ChatOpenAI)
    fallback_call.disable_streaming = True
    result = asyncio.run(
        ainvoke_with_details(
            fallback_call,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            extra_body={"stream_options": {"include_usage": True}},
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert payload.get("stream", False) is False
    assert "stream_options" not in payload
    assert result.details.ttft_ms is None

    configured = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(configured, ChatOpenAI)
    configured.model_kwargs = {
        "stream_options": {"include_usage": True, "include_obfuscation": False}
    }
    configured.stream_usage = True
    asyncio.run(
        ainvoke_with_details(
            configured,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    assert json.loads(body)["stream_options"] == {
        "include_usage": True,
        "include_obfuscation": False,
    }

    extra_configured = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(extra_configured, ChatOpenAI)
    extra_configured.model_kwargs = {
        "extra_body": {
            "stream_options": {"include_usage": True, "include_obfuscation": False}
        }
    }
    extra_configured.stream_usage = True
    asyncio.run(
        ainvoke_with_details(
            extra_configured,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    assert json.loads(body)["stream_options"] == {
        "include_usage": True,
        "include_obfuscation": False,
    }

    extra_call = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(extra_call, ChatOpenAI)
    asyncio.run(
        ainvoke_with_details(
            extra_call,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_usage=True,
            stream_options={"include_obfuscation": False},
            extra_body={"stream_options": {"include_usage": False}},
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    assert json.loads(body)["stream_options"] == {
        "include_usage": True,
        "include_obfuscation": False,
    }

    cleared = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(cleared, ChatOpenAI)
    cleared.extra_body = {
        "stream_options": {"include_usage": True},
        "model_hint": "must-disappear",
    }
    asyncio.run(
        ainvoke_with_details(
            cleared,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            extra_body=None,
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    cleared_payload = json.loads(body)
    assert "model_hint" not in cleared_payload
    assert "stream_options" not in cleared_payload

    null_with_sibling = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(null_with_sibling, ChatOpenAI)
    null_with_sibling.model_kwargs = {"stream_options": {"include_usage": True}}
    null_with_sibling.stream_usage = True
    asyncio.run(
        ainvoke_with_details(
            null_with_sibling,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_options=None,
            extra_body={"stream_options": {"include_obfuscation": False}},
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    assert json.loads(body)["stream_options"] == {"include_obfuscation": False}

    nested_model_null = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(nested_model_null, ChatOpenAI)
    nested_model_null.extra_body = {
        "stream_options": None,
        "model_hint": "model-null",
    }
    asyncio.run(
        ainvoke_with_details(
            nested_model_null,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_options={"include_usage": False, "include_obfuscation": False},
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    nested_model_payload = json.loads(body)
    assert nested_model_payload["stream_options"] == {
        "include_usage": False,
        "include_obfuscation": False,
    }
    assert nested_model_payload["model_hint"] == "model-null"

    nested_call_null = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(nested_call_null, ChatOpenAI)
    asyncio.run(
        ainvoke_with_details(
            nested_call_null,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_usage=True,
            extra_body={
                "stream_options": None,
                "call_hint": "call-null",
            },
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    nested_call_payload = json.loads(body)
    assert nested_call_payload["stream_options"] == {"include_usage": True}
    assert nested_call_payload["call_hint"] == "call-null"

    bare_null = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(bare_null, ChatOpenAI)
    bare_null.extra_body = {
        "stream_options": None,
        "model_hint": "bare-null",
    }
    asyncio.run(
        ainvoke_with_details(
            bare_null,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    bare_payload = json.loads(body)
    assert bare_payload["stream_options"] is None
    assert bare_payload["model_hint"] == "bare-null"

    sibling_call = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(sibling_call, ChatOpenAI)
    sibling_call.stream_usage = True
    asyncio.run(
        ainvoke_with_details(
            sibling_call,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_options={"include_obfuscation": False},
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    assert json.loads(body)["stream_options"] == {
        "include_usage": True,
        "include_obfuscation": False,
    }

    explicit_false = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    assert isinstance(explicit_false, ChatOpenAI)
    explicit_false.stream_usage = False
    asyncio.run(
        ainvoke_with_details(
            explicit_false,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            stream_options={"include_usage": True, "include_obfuscation": False},
            max_tokens=32,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    assert json.loads(body)["stream_options"] == {
        "include_usage": True,
        "include_obfuscation": False,
    }


@pytest.mark.parametrize("model_source", ["extra_body", "model_kwargs"])
def test_stream_options_null_clears_inherited_extra_body_options(
    model_source: str,
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    protocol = ProtocolKind.CHAT_COMPLETIONS
    model = _model(protocol, local_provider, model_name="integration-test-model")
    assert isinstance(model, ChatOpenAI)
    extra_body = {"stream_options": {"include_usage": True}, "model_hint": "preserved"}
    if model_source == "extra_body":
        model.extra_body = extra_body
    else:
        model.model_kwargs = {"extra_body": extra_body}
    asyncio.run(
        ainvoke_with_details(
            model, "Say hello.", protocol=protocol, stream=True, stream_options=None
        )
    )
    path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert path == _API_PATHS[protocol]
    assert payload["stream"] is True
    assert "stream_options" not in payload
    assert payload["model_hint"] == "preserved"
    assert extra_body["stream_options"] == {"include_usage": True}


@pytest.mark.parametrize(
    ("kwargs", "expected_stream_options"),
    [
        ({}, None),
        ({"stream_usage": True}, {"include_usage": True}),
        ({"stream_options": {"include_usage": False}}, {"include_usage": False}),
        (
            {"stream_options": {"include_usage": True, "include_obfuscation": True}},
            {"include_usage": True, "include_obfuscation": True},
        ),
        ({"stream_usage": False}, None),
    ],
    ids=[
        "default",
        "stream-usage",
        "native-option",
        "native-sibling",
        "explicit-false",
    ],
)
def test_chat_completions_streaming_options_are_not_overridden(
    kwargs: dict[str, Any],
    expected_stream_options: dict[str, bool] | None,
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    model = _model(
        ProtocolKind.CHAT_COMPLETIONS,
        local_provider,
        model_name="integration-test-model",
    )
    asyncio.run(
        ainvoke_with_details(
            model,
            "Say hello.",
            protocol=ProtocolKind.CHAT_COMPLETIONS,
            stream=True,
            max_tokens=32,
            **kwargs,
        )
    )
    _path, _headers, body = provider_requests.get_nowait()
    payload = json.loads(body)
    assert payload.get("stream", False) is True
    assert payload.get("stream_options") == expected_stream_options


@pytest.mark.parametrize(
    "protocol", [ProtocolKind.CHAT_COMPLETIONS, ProtocolKind.RESPONSES]
)
@pytest.mark.parametrize("stream", [False, True], ids=["invoke", "stream"])
@pytest.mark.parametrize(
    ("variant", "field", "expected_invoke"),
    [
        ("missing_input", "input_tokens", None),
        ("zero_input", "input_tokens", 0),
        ("missing_output", "output_tokens", None),
        ("zero_output", "output_tokens", 0),
    ],
)
def test_openai_missing_and_zero_usage_follow_availability_contract(
    protocol: ProtocolKind,
    stream: bool,
    variant: str,
    field: str,
    expected_invoke: int | None,
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    model = _model(
        protocol,
        local_provider,
        model_name=f"integration-test-model-{variant}",
    )
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "Say hello.",
            protocol=protocol,
            stream=stream,
            max_tokens=32,
        )
    )
    provider_requests.get_nowait()
    expected = (
        expected_invoke
        if protocol is ProtocolKind.CHAT_COMPLETIONS and not stream
        else 0
    )
    assert getattr(result.details, field) == expected


def test_anthropic_complete_message_fallback_preserves_explicit_zero(
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    model = _model(
        ProtocolKind.ANTHROPIC_MESSAGES,
        local_provider,
        model_name="integration-test-model-anthropic_zero",
    )
    model.disable_streaming = True
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "Say hello.",
            protocol=ProtocolKind.ANTHROPIC_MESSAGES,
            stream=True,
            max_tokens=32,
        )
    )
    provider_requests.get_nowait()
    assert result.details.input_tokens == 0
    assert result.details.output_tokens == 20
    assert result.details.ttft_ms is None


@pytest.mark.parametrize(
    (
        "variant",
        "input_tokens",
        "cache_read",
        "cache_creation",
        "output_tokens",
        "reasoning",
    ),
    [
        ("anthropic_output_only", None, None, None, 20, 7),
        ("anthropic_cache_only", None, 80, None, 20, 7),
        ("anthropic_base_only", None, None, 5, 20, 7),
        ("anthropic_output_omitted", 100, 80, 5, 12, 4),
        ("anthropic_cumulative", 100, 80, 5, 20, 7),
    ],
)
def test_anthropic_stream_usage_uses_available_cumulative_snapshots(
    variant: str,
    input_tokens: int | None,
    cache_read: int | None,
    cache_creation: int | None,
    output_tokens: int,
    reasoning: int,
    local_provider: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
) -> None:
    model = _model(
        ProtocolKind.ANTHROPIC_MESSAGES,
        local_provider,
        model_name=f"integration-test-model-{variant}",
    )
    result = asyncio.run(
        ainvoke_with_details(
            model,
            "Say hello.",
            protocol=ProtocolKind.ANTHROPIC_MESSAGES,
            stream=True,
            max_tokens=32,
        )
    )
    provider_requests.get_nowait()
    details = result.details
    AIMessage.model_validate(result.message.model_dump())
    assert details.input_tokens == input_tokens
    assert details.cache_read_tokens == cache_read
    assert details.cache_creation_tokens == cache_creation
    assert details.cache_hit_rate == (
        pytest.approx(cache_read / input_tokens)
        if input_tokens and cache_read is not None
        else None
    )
    assert details.output_tokens == output_tokens
    assert details.reasoning_tokens == reasoning
    assert details.ttft_ms is not None
