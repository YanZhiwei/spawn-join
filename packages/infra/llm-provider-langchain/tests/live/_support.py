"""Model setup, resource ownership and safe diagnostics for live smoke tests."""

from __future__ import annotations

import os
import re
from collections.abc import AsyncGenerator, AsyncIterator, Callable, Iterator, Mapping
from contextlib import AbstractAsyncContextManager, AsyncExitStack, aclosing
from pathlib import Path
from typing import NoReturn, Protocol, cast

import pytest
from dotenv import dotenv_values
from langchain_anthropic import ChatAnthropic
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_openai import ChatOpenAI

from spawn_join_llm_provider import ConfigurationError, ProtocolKind
from spawn_join_llm_provider_langchain import ModelCatalog

PROMPT = "Reply with one brief greeting."


class LiveModel(Protocol):
    def __call__(
        self, protocol: ProtocolKind, *, capability: str | None
    ) -> AbstractAsyncContextManager[BaseChatModel]: ...


_SAFE_CODES = frozenset(
    {
        "invalid_api_key",
        "authentication_error",
        "invalid_request_error",
        "permission_error",
        "not_found_error",
        "model_not_found",
        "rate_limit_error",
        "rate_limit_exceeded",
        "insufficient_quota",
        "overloaded_error",
        "invalid_value",
        "unsupported_parameter",
        "context_length_exceeded",
        "request_too_large",
        "billing_error",
        "api_error",
    }
)
_REQUEST_ID = re.compile(r"req[_-][A-Za-z0-9_-]{1,92}")


class _CredentialEnvironment(Mapping[str, str]):
    """Load the optional file only when the catalog needs a key absent from the process."""

    def __init__(self, env_file: Path) -> None:
        self._env_file = env_file

    def _file_values(self) -> dict[str, str]:
        if not self._env_file.exists():
            return {}
        return {
            key: value
            for key, value in dotenv_values(
                self._env_file, encoding="utf-8-sig", interpolate=False
            ).items()
            if value is not None
        }

    def __getitem__(self, key: str) -> str:
        return os.environ[key] if key in os.environ else self._file_values()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(os.environ.keys() | self._file_values().keys())

    def __len__(self) -> int:
        return len(os.environ.keys() | self._file_values().keys())


def fail(message: str) -> NoReturn:
    raise pytest.fail.Exception(message, pytrace=False) from None


def configured_model(
    protocol: ProtocolKind,
    path: str | None,
    alias: str | None,
    env_file: Path | None,
    capability: str | None,
) -> tuple[BaseChatModel, float]:
    if not path:
        fail("Live configuration: --live-model-file is required with --run-live")
    try:
        catalog = ModelCatalog.from_file(path, env_file=None)
    except ConfigurationError:
        fail(
            "Live configuration: --live-model-file must point to a readable, valid model catalog"
        )
    name = alias if alias is not None else capability or protocol.value
    if name not in catalog:
        if alias is None and capability is not None:
            pytest.skip(f"Add the {capability} catalog entry or pass --live-model.")
        fail(
            "Live configuration: catalog lacks the selected protocol entry or --live-model alias"
        )
    summary = catalog.get(name)
    if summary.protocol is not protocol:
        fail(
            "Live configuration: selected entry protocol does not match this test function"
        )
    if summary.max_retries != 0:
        fail("Live configuration: max_retries must be 0")
    timeout = summary.timeout_seconds
    if timeout is None or not 0 < timeout <= 120:
        fail("Live configuration: timeout_seconds must be in (0, 120]")
    tokens = summary.options.max_output_tokens if summary.options is not None else None
    if tokens is None or not 1 <= tokens <= 4096:
        fail(
            "Live configuration: options.max_output_tokens must be explicit and in [1, 4096]"
        )
    environ = None if env_file is None else _CredentialEnvironment(env_file)
    try:
        return catalog.create_chat_model(name, environ=environ), timeout
    except (ConfigurationError, OSError, UnicodeError):
        fail(
            "Live configuration: set a nonblank, unpadded key for the selected entry's api_key_env in the process environment or --live-env-file"
        )


def own_clients(model: BaseChatModel, cleanup: AsyncExitStack) -> Callable[[], None]:
    # The locked adapters share HTTP clients. Close SDK roots on the session loop.
    if isinstance(model, ChatOpenAI):
        if model.root_client is not None:
            cleanup.callback(model.root_client.close)
        root = model.root_async_client
    elif isinstance(model, ChatAnthropic):
        root = model._async_client  # Lazily creates only the async SDK client.
    else:
        fail("Live check failed: unsupported chat model")
    if root is None:
        fail("Live check failed: SDK async client is unavailable")
    cleanup.push_async_callback(root.close)
    transport = root._client  # SDK transport owns redirect policy.
    redirects = transport.follow_redirects
    transport.follow_redirects = False

    def restore_redirects() -> None:
        transport.follow_redirects = redirects

    return restore_redirects


def request_failure(exc: Exception, model: BaseChatModel | None) -> NoReturn:
    fields = [f"Live request failed: {type(exc).__name__}"]
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and 100 <= status <= 599:
        fields.append(f"HTTP {status}")
    body = getattr(exc, "body", None)
    code = getattr(exc, "code", None) or getattr(exc, "type", None)
    if code is None and isinstance(body, dict):
        error = body.get("error", body)
        if isinstance(error, dict):
            code = error.get("code") or error.get("type")
    request_id = getattr(exc, "request_id", None)
    secret = getattr(model, "openai_api_key", None) or getattr(
        model, "anthropic_api_key", None
    )
    key = secret.get_secret_value() if secret else ""
    if isinstance(code, str) and code in _SAFE_CODES and (not key or key not in code):
        fields.append(f"code={code}")
    if (
        isinstance(request_id, str)
        and _REQUEST_ID.fullmatch(request_id)
        and (not key or key not in request_id)
    ):
        fields.append(f"request_id={request_id}")
    fail(" ".join(fields))


def require_text(message: AIMessage) -> None:
    if not isinstance(message, AIMessage) or not message.text.strip():
        fail("Live check failed: expected an assistant message with visible text")


async def require_stream_text(chunks: AsyncIterator[AIMessageChunk]) -> None:
    has_text = False
    # The locked BaseChatModel implementation returns an async generator.
    async with aclosing(cast("AsyncGenerator[AIMessageChunk, None]", chunks)):
        async for chunk in chunks:
            if not isinstance(chunk, AIMessageChunk):
                fail("Live check failed: expected an assistant message chunk")
            has_text |= bool(chunk.text.strip())
    if not has_text:
        fail("Live check failed: stream contained no visible text")
