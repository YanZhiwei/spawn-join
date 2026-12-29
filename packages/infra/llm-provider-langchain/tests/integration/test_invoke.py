"""通过已安装的开发工具包核对模型目录模型的请求和响应。"""

import asyncio
import json
from pathlib import Path
from queue import SimpleQueue

import pytest
from langchain_core.messages import AIMessage

from spawn_join_llm_provider import ProtocolKind
from spawn_join_llm_provider_langchain import load_model_catalog

_FIXTURES = Path(__file__).with_name("fixtures")


@pytest.fixture
def provider_response(protocol: ProtocolKind) -> bytes:
    return (_FIXTURES / protocol.value / "text.json").read_bytes()


@pytest.mark.parametrize(
    ("protocol", "base_path", "request_path", "token_field", "anthropic_version"),
    [
        pytest.param(
            ProtocolKind.CHAT_COMPLETIONS,
            "/proxy/v1",
            "/proxy/v1/chat/completions",
            "max_completion_tokens",
            None,
            id="chat-completions",
        ),
        pytest.param(
            ProtocolKind.RESPONSES,
            "/proxy/v1",
            "/proxy/v1/responses",
            "max_output_tokens",
            None,
            id="responses",
        ),
        pytest.param(
            ProtocolKind.ANTHROPIC_MESSAGES,
            "/proxy",
            "/proxy/v1/messages",
            "max_tokens",
            None,
            id="anthropic-messages",
        ),
        pytest.param(
            ProtocolKind.ANTHROPIC_MESSAGES,
            "/proxy",
            "/proxy/v1/messages",
            "max_tokens",
            "2023-06-01",
            id="anthropic-messages-version-override",
        ),
    ],
)
def test_catalog_model_invokes_provider(
    protocol: ProtocolKind,
    base_path: str,
    request_path: str,
    token_field: str,
    anthropic_version: str | None,
    provider_url: str,
    provider_requests: SimpleQueue[tuple[str, dict[str, str], bytes]],
    tmp_path: Path,
) -> None:
    model_file = tmp_path / "model.yaml"
    version_option = (
        f'      anthropic_version: "{anthropic_version}"\n'
        if anthropic_version is not None
        else ""
    )
    model_file.write_text(
        f"""\
schema_version: 1
default: local
models:
  local:
    protocol: {protocol.value}
    endpoint: {provider_url}{base_path}
    model: integration-test-model
    api_key_env: TEST_PROVIDER_API_KEY
    timeout_seconds: 5
    max_retries: 0
    options:
      max_output_tokens: 32
{version_option}""",
        encoding="utf-8",
    )
    api_key = "synthetic-provider-test-key"
    catalog = load_model_catalog(model_file, env_file=None)
    model = catalog.create_chat_model(environ={"TEST_PROVIDER_API_KEY": api_key})

    response = asyncio.run(model.ainvoke("Say hello."))

    assert provider_requests.qsize() == 1
    path, headers, raw_body = provider_requests.get_nowait()
    assert path == request_path
    if anthropic_version is not None:
        assert headers["anthropic-version"] == anthropic_version
    if protocol is ProtocolKind.ANTHROPIC_MESSAGES and "x-api-key" in headers:
        assert headers["x-api-key"] == api_key
    else:
        assert headers["authorization"] == f"Bearer {api_key}"
    body: object = json.loads(raw_body)
    assert isinstance(body, dict)
    assert body["model"] == "integration-test-model"
    assert body[token_field] == 32
    assert "anthropic_version" not in body
    assert isinstance(response, AIMessage)
    assert response.text == "Hello from the local provider."
    assert response.usage_metadata is not None
    assert response.usage_metadata["input_tokens"] == 3
    assert response.usage_metadata["output_tokens"] == 7
    response_metadata = response.response_metadata
    if protocol is ProtocolKind.ANTHROPIC_MESSAGES:
        assert response_metadata["stop_reason"] == "end_turn"
    elif protocol is ProtocolKind.RESPONSES:
        assert response_metadata["status"] == "completed"
    else:
        assert response_metadata["finish_reason"] == "stop"
