"""记忆 agent 工具的离线契约测试。"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from langchain_core.tools import BaseTool
from spawn_join_personal_agent.memory import MemoryStore, memory_tools


def _tools(
    store: MemoryStore,
    *,
    auto_memory: bool = True,
    source_session: str | None = None,
) -> dict[str, BaseTool]:
    return {
        tool.name: tool
        for tool in memory_tools(
            store,
            auto_memory=auto_memory,
            source_session=source_session,
        )
    }


def _invoke(tool: BaseTool, arguments: dict[str, object]) -> str:
    return cast(str, tool.invoke(arguments))


def test_write_and_read_round_trip(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    tools = _tools(store, source_session="chat-9")

    assert set(tools) == {"memory_write", "memory_read"}
    write = tools["memory_write"]
    read = tools["memory_read"]
    assert set(write.args) == {"type", "title", "content"}
    assert set(read.args) == {"id"}

    saved = _invoke(
        write,
        {
            "type": "user",
            "title": "Prefer concise bullets",
            "content": "Use bullets.",
        },
    )
    assert saved == "saved user-prefer-concise-bullets v1"

    text = _invoke(read, {"id": "user-prefer-concise-bullets"})
    assert 'title: "Prefer concise bullets"' in text
    assert 'source_session: "chat-9"' in text
    assert "Use bullets." in text

    updated = _invoke(
        write,
        {
            "type": "user",
            "title": "Prefer concise bullets",
            "content": "Use short bullets.",
        },
    )
    assert updated == "saved user-prefer-concise-bullets v2"


def test_read_missing_returns_not_found(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    read = _tools(store)["memory_read"]

    assert _invoke(read, {"id": "user-missing"}) == "not found"


def test_tool_errors_are_stable_categories(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    tools = _tools(store)
    write = tools["memory_write"]
    read = tools["memory_read"]

    invalid_type = _invoke(
        write, {"type": "unknown", "title": "Title", "content": "Body"}
    )
    assert invalid_type.startswith("memory_invalid_type:")

    sensitive = _invoke(
        write, {"type": "user", "title": "Secret", "content": "token = abc123"}
    )
    assert sensitive.startswith("memory_sensitive:")

    bad_path = _invoke(read, {"id": "../escape"})
    assert bad_path.startswith("memory_path:")


def test_auto_memory_disabled_keeps_read_tool(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    note = store.write("project", "Context", "Body").note

    tools = _tools(store, auto_memory=False)
    assert set(tools) == {"memory_read"}
    assert _invoke(tools["memory_read"], {"id": note.id}).endswith("Body\n")


def test_unicode_errors_return_stable_categories(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    tools = _tools(store)
    note = store.write("user", "Invalid UTF-8", "Body").note
    store.path(note.id).write_bytes(b"\xff\xfe")

    read_result = _invoke(tools["memory_read"], {"id": note.id})
    assert read_result.startswith("memory_invalid_note:")
    write_result = _invoke(
        tools["memory_write"],
        {"type": "user", "title": "Invalid UTF-8", "content": "Body"},
    )
    assert write_result.startswith("memory_invalid_note:")

    bad_title = _invoke(
        tools["memory_write"],
        {
            "type": "user",
            "title": "Bad \ud800",
            "content": "Body",
        },
    )
    assert bad_title.startswith("memory_invalid_note:")

    bad_content = _invoke(
        tools["memory_write"],
        {
            "type": "user",
            "title": "Bad content",
            "content": "Body \ud800",
        },
    )
    assert bad_content.startswith("memory_invalid_note:")


def test_write_rejects_unclosed_sensitive_assignment(tmp_path: Path) -> None:
    store = MemoryStore(tmp_path / "memory")
    write = _tools(store)["memory_write"]

    result = _invoke(
        write,
        {
            "type": "user",
            "title": "Unclosed",
            "content": 'password="hunter2',
        },
    )
    assert result.startswith("memory_sensitive:")
