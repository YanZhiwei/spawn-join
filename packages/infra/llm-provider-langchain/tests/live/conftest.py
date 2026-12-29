"""Run live tests on one AnyIO-managed asyncio loop and isolate diagnostics."""

import asyncio
import logging
import warnings
from collections.abc import AsyncIterator, Iterator
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from typing import cast

import pytest
from langchain_core.language_models import BaseChatModel

from spawn_join_llm_provider import ProtocolKind

from ._support import LiveModel, configured_model, fail, own_clients, request_failure


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
async def live_clients(anyio_backend: str) -> AsyncIterator[AsyncExitStack]:
    clients = AsyncExitStack()
    try:
        yield clients
    finally:
        try:
            async with asyncio.timeout(5):
                await clients.aclose()
        except Exception as exc:  # noqa: BLE001
            fail(f"Live client cleanup failed: {type(exc).__name__}")


@pytest.fixture
def live_model(
    request: pytest.FixtureRequest, live_clients: AsyncExitStack
) -> LiveModel:
    if not request.config.getoption("--run-live"):
        pytest.skip("Live calls require --run-live.")
    path = cast("str | None", request.config.getoption("--live-model-file"))
    alias = cast("str | None", request.config.getoption("--live-model"))
    env_file = cast("Path | None", request.config.getoption("--live-env-file"))

    @asynccontextmanager
    async def open_model(
        protocol: ProtocolKind, *, capability: str | None
    ) -> AsyncIterator[BaseChatModel]:
        model = None
        try:
            model, timeout = configured_model(
                protocol, path, alias, env_file, capability
            )
            restore_redirects = own_clients(model, live_clients)
            try:
                async with asyncio.timeout(timeout):
                    yield model
            finally:
                restore_redirects()
        except Exception as exc:  # noqa: BLE001
            request_failure(exc, model)

    return open_model


@pytest.fixture(autouse=True)
def isolated_live_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in (
        "LANGCHAIN_TRACING",
        "LANGCHAIN_TRACING_V2",
        "LANGSMITH_TRACING",
        "LANGSMITH_TRACING_V2",
        "ANTHROPIC_OPEN_TELEMETRY",
        "ANTHROPIC_OPEN_TELEMETRY_PROPAGATION",
    ):
        monkeypatch.setenv(name, "false")
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_CUSTOM_HEADERS", raising=False)
    previous_disable = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        with warnings.catch_warnings():
            # SDK/Pydantic warnings can include raw response field values.
            warnings.simplefilter("ignore")
            yield
    finally:
        logging.disable(previous_disable)
