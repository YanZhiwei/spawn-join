"""Exercise the live entry point with real SDKs and a test-owned HTTP server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from typing import cast

import pytest
import yaml

_PACKAGE = Path(__file__).resolve().parents[2]
_FIXTURES = Path(__file__).with_name("fixtures")
_LIVE = "tests/live"
_KEY = "synthetic-live-runner-key"
_PROTOCOLS = ("chat_completions", "responses", "anthropic_messages")
RunPytest = Callable[[list[str], dict[str, str]], subprocess.CompletedProcess[str]]


def _tool_response(response: bytes, protocol: str) -> bytes:
    document = json.loads(response)
    arguments = {"reference": "demo-42"}
    if protocol == "responses":
        document["output"] = [
            {
                "id": "fc_local",
                "call_id": "call_local",
                "type": "function_call",
                "name": "LookupStatus",
                "arguments": json.dumps(arguments),
                "status": "completed",
            }
        ]
    elif protocol == "anthropic_messages":
        document["stop_reason"] = "tool_use"
        document["content"] = [
            {
                "id": "toolu_local",
                "type": "tool_use",
                "name": "LookupStatus",
                "input": arguments,
            }
        ]
    else:
        choice = document["choices"][0]
        choice["finish_reason"] = "tool_calls"
        choice["message"].update(
            content=None,
            tool_calls=[
                {
                    "id": "call_local",
                    "type": "function",
                    "function": {
                        "name": "LookupStatus",
                        "arguments": json.dumps(arguments),
                    },
                }
            ],
        )
    return json.dumps(document).encode()


def _frames(protocol: str, empty: bool) -> list[bytes]:
    text = "" if empty else "Hello from the local provider."
    if protocol == "chat_completions":
        chunks = [
            {
                "choices": [
                    {"index": 0, "delta": {"content": text}, "finish_reason": None}
                ]
            },
            {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
        ]
        return [
            *(f"data: {json.dumps(chunk)}\n\n".encode() for chunk in chunks),
            b"data: [DONE]\n\n",
        ]
    if protocol == "responses":
        response = json.loads((_FIXTURES / protocol / "text.json").read_text())
        response["output"][0]["content"][0]["text"] = text
        item = response["output"][0]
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
            {"type": "response.completed", "response": response},
        ]
    else:
        message = json.loads((_FIXTURES / protocol / "text.json").read_text())
        events = [
            {
                "type": "message_start",
                "message": {**message, "content": [], "stop_reason": None},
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
            {
                "type": "message_delta",
                "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                "usage": {"output_tokens": 7},
            },
            {"type": "message_stop"},
        ]
    return [
        f"event: {event['type']}\ndata: {json.dumps({**event, 'sequence_number': index})}\n\n".encode()
        for index, event in enumerate(events)
    ]


@dataclass
class LocalProvider:
    url: str
    mode: str
    requests: list[tuple[str, dict[str, object], str]]
    peer_disconnected: Event


@pytest.fixture
def provider() -> Iterator[LocalProvider]:
    state = LocalProvider("", "success", [], Event())

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = cast(
                "dict[str, object]",
                json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
            )
            key = self.headers.get("x-api-key") or self.headers.get("Authorization", "")
            state.requests.append((self.path, body, key))
            protocol = (
                "responses"
                if self.path.endswith("/responses")
                else (
                    "anthropic_messages"
                    if self.path.endswith("/messages")
                    else "chat_completions"
                )
            )
            streaming = body.get("stream") is True
            status = {
                "auth": 401,
                "rate_limit": 429,
                "redirect": 307,
                "invalid": 400,
            }.get(state.mode, 200)
            if status == 307 and not self.path.startswith("/redirected"):
                self.send_response(307)
                self.send_header("Location", f"/redirected{self.path}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if status == 307:
                status = 200
            self.send_response(status)
            self.send_header(
                "Content-Type",
                (
                    "text/event-stream"
                    if streaming and status == 200
                    else "application/json"
                ),
            )
            self.send_header("Connection", "close")
            if status != 200:
                self.send_header(
                    (
                        "request-id"
                        if protocol == "anthropic_messages"
                        else "x-request-id"
                    ),
                    f"req_{_KEY}" if state.mode == "rate_limit" else "req_synthetic123",
                )
            self.end_headers()
            try:
                if status != 200:
                    error = {"message": "private-provider-body"}
                    if state.mode == "invalid":
                        error["type"] = "invalid_request_error"
                    else:
                        error["code"] = (
                            "invalid_api_key"
                            if state.mode == "auth"
                            else f"private-code-{_KEY}"
                        )
                    self.wfile.write(
                        json.dumps({"type": "error", "error": error}).encode()
                    )
                elif not streaming:
                    response = (_FIXTURES / protocol / "text.json").read_bytes()
                    if state.mode == "malformed_usage":
                        document = json.loads(response)
                        document["usage"][
                            "input_tokens"
                        ] = "synthetic-private-response-value"
                        response = json.dumps(document).encode()
                    if state.mode == "tool_calling":
                        response = _tool_response(response, protocol)
                    elif state.mode in {"structured_output", "invalid_schema"}:
                        document = json.loads(response)
                        message = document["choices"][0]["message"]
                        status_text = (
                            "ready"
                            if state.mode == "structured_output"
                            else "private-invalid-status"
                        )
                        message["content"] = json.dumps({"status": status_text})
                        response = json.dumps(document).encode()
                    self.wfile.write(response)
                else:
                    frames = _frames(protocol, state.mode == "empty")
                    if state.mode == "missing_terminal":
                        frames = frames[:-1]
                    elif state.mode in {"broken", "slow"}:
                        frames = frames[:1]
                    for frame in frames:
                        self.wfile.write(frame)
                        self.wfile.flush()
                    if state.mode == "broken":
                        self.wfile.write(b"data: private-malformed-event\n\n")
                    elif state.mode == "slow":
                        for _ in range(30):
                            time.sleep(0.05)
                            self.wfile.write(b": keep-alive\n\n")
                            self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                state.peer_disconnected.set()
            finally:
                self.close_connection = True

        def log_message(self, format: str, *args: object) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        state.url = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield state
        finally:
            server.shutdown()
            thread.join()


def _environment(overrides: dict[str, str]) -> dict[str, str]:
    system_keys = {
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "PATHEXT",
        "TEMP",
        "TMP",
        "LOCALAPPDATA",
        "APPDATA",
        "USERPROFILE",
        "HOME",
    }
    environment = {
        key: value for key, value in os.environ.items() if key in system_keys
    }
    environment.update(
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_PLUGINS="anyio.pytest_plugin",
        NO_PROXY="127.0.0.1,localhost",
    )
    return {**environment, **overrides}


@pytest.fixture
def run_pytest() -> RunPytest:
    def run(
        args: list[str], overrides: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-q", *args],
            cwd=_PACKAGE,
            env=_environment(overrides),
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=40,
            check=False,
        )

    return run


def _catalog(tmp_path: Path, provider: LocalProvider) -> Path:
    models = {
        protocol: {
            "protocol": protocol,
            "endpoint": (
                provider.url
                if protocol == "anthropic_messages"
                else f"{provider.url}/v1"
            ),
            "model": "integration-test-model",
            "api_key_env": "LIVE_TEST_KEY",
            "timeout_seconds": 3,
            "max_retries": 0,
            "options": {"max_output_tokens": 64},
        }
        for protocol in _PROTOCOLS
    }
    path = tmp_path / "model with spaces.yaml"
    path.write_text(
        yaml.safe_dump(
            {"schema_version": 1, "default": "chat_completions", "models": models}
        ),
        encoding="utf-8",
    )
    return path


def _node(streaming: bool, protocol: str) -> str:
    filename = "test_live_streaming.py" if streaming else "test_live_invoke.py"
    return f"{_LIVE}/{filename}::test_{protocol}"


def _output(result: subprocess.CompletedProcess[str]) -> str:
    return result.stdout + result.stderr


@pytest.mark.parametrize("bad_path", [False, True])
def test_disabled_live_ignores_keys_and_config(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
    bad_path: bool,
) -> None:
    config = tmp_path / "absent.yaml" if bad_path else _catalog(tmp_path, provider)
    result = run_pytest(
        [_LIVE, "--live-model-file", str(config)], {"LIVE_TEST_KEY": _KEY}
    )
    assert result.returncode == 0, _output(result)
    assert "10 skipped" in result.stdout
    assert provider.requests == []


def test_live_collect_only_does_not_load_config(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
) -> None:
    result = run_pytest(
        [
            _LIVE,
            "--run-live",
            "--collect-only",
            "--live-model-file",
            str(tmp_path / "absent.yaml"),
        ],
        {},
    )
    assert result.returncode == 0, _output(result)
    assert "10 tests collected" in result.stdout
    assert provider.requests == []


def test_all_protocols_invoke_and_stream_share_one_session(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
) -> None:
    result = run_pytest(
        [_LIVE, "--run-live", "--live-model-file", str(_catalog(tmp_path, provider))],
        {"LIVE_TEST_KEY": _KEY},
    )
    assert result.returncode == 0, _output(result)
    assert "6 passed" in result.stdout and "4 skipped" in result.stdout
    assert len(provider.requests) == 6
    for path, budget_field in (
        ("/v1/chat/completions", "max_completion_tokens"),
        ("/v1/responses", "max_output_tokens"),
        ("/v1/messages", "max_tokens"),
    ):
        bodies = [
            body for request_path, body, _ in provider.requests if request_path == path
        ]
        assert [body.get("stream") is True for body in bodies] == [False, True]
        assert all(body.get(budget_field) == 64 for body in bodies)
    assert all(
        body.get("model") == "integration-test-model"
        for _, body, _ in provider.requests
    )
    assert all(_KEY in key for _, _, key in provider.requests)


@pytest.mark.parametrize(
    "problem",
    [
        "no_file",
        "absent_file",
        "malformed",
        "no_key",
        "empty_key",
        "padded_key",
        "unknown_model",
        "wrong_protocol",
        "retries",
        "no_budget",
        "large_budget",
        "large_timeout",
    ],
)
def test_live_preflight_fails_without_request(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
    problem: str,
) -> None:
    config = _catalog(tmp_path, provider)
    document = yaml.safe_load(config.read_text())
    entry = document["models"]["chat_completions"]
    environment = {"LIVE_TEST_KEY": _KEY}
    args = [_node(False, "chat_completions"), "--run-live"]
    if problem != "no_file":
        args.extend(["--live-model-file", str(config)])
    if problem == "absent_file":
        config.unlink()
    elif problem == "malformed":
        config.write_text(
            f"schema_version: 1\nmodels: !private-inline-key {provider.url}\n",
            encoding="utf-8",
        )
    else:
        if problem == "no_key":
            environment.clear()
        elif problem == "empty_key":
            environment["LIVE_TEST_KEY"] = ""
        elif problem == "padded_key":
            environment["LIVE_TEST_KEY"] = f" {_KEY} "
        elif problem == "unknown_model":
            args.extend(["--live-model", provider.url])
        elif problem == "wrong_protocol":
            entry["protocol"] = "responses"
        elif problem == "retries":
            entry["max_retries"] = 1
        elif problem == "no_budget":
            del entry["options"]
        elif problem == "large_budget":
            entry["options"]["max_output_tokens"] = 4097
        elif problem == "large_timeout":
            entry["timeout_seconds"] = 121
        if problem != "absent_file":
            config.write_text(yaml.safe_dump(document), encoding="utf-8")
    result = run_pytest(args, environment)
    output = _output(result)
    assert result.returncode != 0, output
    assert "Live configuration" in output
    assert _KEY not in output
    assert "private-inline-key" not in output
    assert provider.url not in output
    assert provider.requests == []


@pytest.mark.parametrize(
    ("protocol", "capability", "mode", "expected_path", "tool_choice"),
    [
        (
            "chat_completions",
            "tool_calling",
            "tool_calling",
            "/v1/chat/completions",
            {"type": "function", "function": {"name": "LookupStatus"}},
        ),
        (
            "chat_completions",
            "tool_calling",
            "success",
            "/v1/chat/completions",
            {"type": "function", "function": {"name": "LookupStatus"}},
        ),
        (
            "responses",
            "responses_tool_calling",
            "tool_calling",
            "/v1/responses",
            {"type": "function", "name": "LookupStatus"},
        ),
        (
            "anthropic_messages",
            "anthropic_messages_tool_calling",
            "tool_calling",
            "/v1/messages",
            {"type": "tool", "name": "LookupStatus"},
        ),
        (
            "chat_completions",
            "structured_output",
            "structured_output",
            "/v1/chat/completions",
            None,
        ),
        (
            "chat_completions",
            "structured_output",
            "invalid_schema",
            "/v1/chat/completions",
            None,
        ),
    ],
)
def test_live_capability_uses_one_native_request(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
    protocol: str,
    capability: str,
    mode: str,
    expected_path: str,
    tool_choice: dict[str, object] | None,
) -> None:
    provider.mode = mode
    config = _catalog(tmp_path, provider)
    document = yaml.safe_load(config.read_text(encoding="utf-8"))
    entry = document["models"][protocol].copy()
    if capability == "structured_output":
        # LangChain's with_structured_output would fall back for this model name.
        entry["model"] = "gpt-4"
    document["models"][capability] = entry
    config.write_text(yaml.safe_dump(document), encoding="utf-8")
    result = run_pytest(
        [
            f"{_LIVE}/test_live_capabilities.py::test_{capability}",
            "--run-live",
            "--live-single",
            "--live-model-file",
            str(config),
        ],
        {"LIVE_TEST_KEY": _KEY},
    )
    expected_exit = 0 if mode in {"tool_calling", "structured_output"} else 1
    assert result.returncode == expected_exit, _output(result)
    [(path, body, _)] = provider.requests
    assert path == expected_path
    if tool_choice is not None:
        assert body["tool_choice"] == tool_choice
    else:
        response_format = cast("dict[str, object]", body["response_format"])
        schema = cast("dict[str, object]", response_format["json_schema"])
        assert "tools" not in body and response_format["type"] == "json_schema"
        assert schema["strict"] is True
    assert "private-invalid-status" not in _output(result)


def test_unconfigured_capability_does_not_send_a_request(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
) -> None:
    result = run_pytest(
        [
            f"{_LIVE}/test_live_capabilities.py::test_tool_calling",
            "-rs",
            "--run-live",
            "--live-single",
            "--live-model-file",
            str(_catalog(tmp_path, provider)),
        ],
        {"LIVE_TEST_KEY": _KEY},
    )
    assert result.returncode == 1, _output(result)
    assert "Add the tool_calling catalog entry" in _output(result)
    assert not provider.requests


def test_only_selected_alias_requires_credentials(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
) -> None:
    config = _catalog(tmp_path, provider)
    document = yaml.safe_load(config.read_text())
    document["models"]["fast"] = document["models"].pop("chat_completions")
    document["default"] = "fast"
    for name in ("responses", "anthropic_messages"):
        document["models"][name]["api_key_env"] = "UNSELECTED_MISSING_KEY"
    config.write_text(yaml.safe_dump(document), encoding="utf-8")
    result = run_pytest(
        [
            _node(False, "chat_completions"),
            "--run-live",
            "--live-model-file",
            str(config),
            "--live-model",
            "fast",
        ],
        {"LIVE_TEST_KEY": _KEY},
    )
    assert result.returncode == 0, _output(result)
    assert "1 passed" in result.stdout
    assert len(provider.requests) == 1


@pytest.mark.parametrize("mode", ["auth", "rate_limit", "redirect", "invalid"])
def test_provider_error_is_failed_once_and_redacted(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
    mode: str,
) -> None:
    provider.mode = mode
    protocol = "anthropic_messages" if mode == "invalid" else "chat_completions"
    result = run_pytest(
        [
            _node(False, protocol),
            "--run-live",
            "--live-model-file",
            str(_catalog(tmp_path, provider)),
        ],
        {"LIVE_TEST_KEY": _KEY},
    )
    output = _output(result)
    assert result.returncode != 0, output
    assert "Live request failed" in output
    assert len(provider.requests) == 1
    if mode == "auth":
        assert "HTTP 401 code=invalid_api_key request_id=req_synthetic123" in output
    elif mode == "invalid":
        assert (
            "HTTP 400 code=invalid_request_error request_id=req_synthetic123" in output
        )
    elif mode == "rate_limit":
        assert "HTTP 429" in output
        assert "code=" not in output and "request_id=" not in output
    assert not any(
        value in output for value in (_KEY, provider.url, "private-provider-body")
    )


def test_live_does_not_print_raw_sdk_warning_fields(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
) -> None:
    provider.mode = "malformed_usage"
    result = run_pytest(
        [
            _node(False, "anthropic_messages"),
            "--run-live",
            "--live-model-file",
            str(_catalog(tmp_path, provider)),
        ],
        {"LIVE_TEST_KEY": _KEY},
    )
    assert len(provider.requests) == 1
    assert "Pydantic serializer warnings" not in _output(result)
    assert "synthetic-private-response-value" not in _output(result)


@pytest.mark.parametrize("mode", ["empty", "broken", "slow"])
def test_invalid_stream_or_deadline_fails_once(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
    mode: str,
) -> None:
    provider.mode = mode
    config = _catalog(tmp_path, provider)
    args = [
        _node(True, "chat_completions"),
        "--run-live",
        "--live-model-file",
        str(config),
    ]
    environment = {"LIVE_TEST_KEY": _KEY}
    if mode == "slow":
        config.write_text(
            config.read_text().replace("timeout_seconds: 3", "timeout_seconds: 0.4"),
            encoding="utf-8",
        )
    result = run_pytest(args, environment)
    output = _output(result)
    assert result.returncode != 0, output
    assert "Live" in output
    assert len(provider.requests) == 1
    if mode == "slow":
        assert "TimeoutError" in output
        assert provider.peer_disconnected.wait(timeout=2)
    assert not any(
        value in output for value in (_KEY, provider.url, "private-malformed-event")
    )


def test_smoke_accepts_usable_sdk_text_without_inspecting_wire_terminator(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
) -> None:
    provider.mode = "missing_terminal"
    result = run_pytest(
        [
            _node(True, "responses"),
            "--run-live",
            "--live-model-file",
            str(_catalog(tmp_path, provider)),
        ],
        {"LIVE_TEST_KEY": _KEY},
    )
    assert result.returncode == 0, _output(result)
    assert "1 passed" in result.stdout
    assert len(provider.requests) == 1


def test_ide_single_selection_rejects_whole_file_without_request(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
) -> None:
    result = run_pytest(
        [
            f"{_LIVE}/test_live_invoke.py",
            "--run-live",
            "--live-single",
            "--live-model-file",
            str(_catalog(tmp_path, provider)),
        ],
        {"LIVE_TEST_KEY": _KEY},
    )
    assert result.returncode == pytest.ExitCode.USAGE_ERROR, _output(result)
    assert "Select exactly one live test function" in _output(result)
    assert not provider.requests


@pytest.mark.parametrize("mark", ["skip", "xfail"])
def test_enabled_run_cannot_pass_only_skipped_or_xpassed_cases(
    tmp_path: Path,
    provider: LocalProvider,
    run_pytest: RunPytest,
    mark: str,
) -> None:
    plugin = tmp_path / "skip_live_case.py"
    plugin.write_text(
        f'import pytest\ndef pytest_collection_modifyitems(items):\n    for item in items:\n        item.add_marker(pytest.mark.{mark}(reason="external selection"))\n',
        encoding="utf-8",
    )
    result = run_pytest(
        [
            _node(False, "chat_completions"),
            "--run-live",
            "--live-model-file",
            str(_catalog(tmp_path, provider)),
            "-p",
            "skip_live_case",
        ],
        {"LIVE_TEST_KEY": _KEY, "PYTHONPATH": str(tmp_path)},
    )
    assert result.returncode != 0, _output(result)
    assert "no live test completed successfully" in _output(result)


def test_enabled_run_without_live_cases_is_not_success(run_pytest: RunPytest) -> None:
    result = run_pytest(["tests/test_public_api.py", "--run-live"], {})
    assert result.returncode != 0, _output(result)
    assert "no live test completed successfully" in _output(result)


@pytest.mark.parametrize(
    "key_source", ["process", "process_with_unreadable_file", "file", "missing"]
)
def test_zed_equivalent_uv_command_uses_repository_root_paths(
    tmp_path: Path,
    provider: LocalProvider,
    key_source: str,
) -> None:
    config = _catalog(tmp_path, provider)
    env_file = tmp_path / "optional credentials.env"
    if key_source == "file":
        env_file.write_text(f"LIVE_TEST_KEY={_KEY}\n", encoding="utf-8")
    if key_source == "process_with_unreadable_file":
        env_file.mkdir()
    overrides = {"LIVE_TEST_KEY": _KEY} if key_source.startswith("process") else {}
    repository = _PACKAGE.parents[2]
    target = f"packages/infra/llm-provider-langchain/{_node(False, 'chat_completions')}"
    result = subprocess.run(
        [
            "uv",
            "run",
            "--locked",
            "--no-sync",
            "--project",
            "packages/infra/llm-provider-langchain",
            "--no-env-file",
            "pytest",
            target,
            "-q",
            "-m",
            "live",
            "--run-live",
            "--live-single",
            "--live-env-file",
            str(env_file),
            "--live-model-file",
            str(config),
        ],
        cwd=repository,
        env=_environment(overrides),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=40,
        check=False,
    )
    if key_source == "missing":
        assert result.returncode != 0, _output(result)
        assert "api_key_env" in _output(result)
        assert provider.requests == []
    else:
        assert result.returncode == 0, _output(result)
        assert "1 passed" in result.stdout
        assert len(provider.requests) == 1
