"""Consume the public LangChain stream and require usable text."""

import pytest

from spawn_join_llm_provider import ProtocolKind

from ._support import PROMPT, LiveModel, require_stream_text

pytestmark = pytest.mark.anyio


async def test_chat_completions(live_model: LiveModel) -> None:
    async with live_model(ProtocolKind.CHAT_COMPLETIONS, capability=None) as model:
        await require_stream_text(model.astream(PROMPT))


async def test_responses(live_model: LiveModel) -> None:
    async with live_model(ProtocolKind.RESPONSES, capability=None) as model:
        await require_stream_text(model.astream(PROMPT))


async def test_anthropic_messages(live_model: LiveModel) -> None:
    async with live_model(ProtocolKind.ANTHROPIC_MESSAGES, capability=None) as model:
        await require_stream_text(model.astream(PROMPT))
