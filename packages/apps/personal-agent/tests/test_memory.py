"""文件型记忆的离线测试：布局、索引、版本、回滚、安全与隔离。"""

from __future__ import annotations

import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

import pytest
from spawn_join_personal_agent.memory import (
    MemoryStore,
    MemoryStoreError,
    MemoryType,
)


def _store(tmp_path: Path) -> MemoryStore:
    return MemoryStore(tmp_path / "workspace" / "memory")


def test_write_creates_layout_index_and_version(tmp_path: Path) -> None:
    store = _store(tmp_path)
    result = store.write(
        "user",
        "Prefer concise bullet points",
        "Use bullets and British spelling.",
        source_session="chat-1",
    )

    note = result.note
    assert note.id == "user-prefer-concise-bullet-points"
    assert note.type is MemoryType.USER
    assert note.source_session == "chat-1"
    assert result.version == 1
    assert note.created_at == note.updated_at
    assert store.read(note.id) == note
    assert store.path(note.id).is_file()

    index = store.index_path.read_text(encoding="utf-8")
    assert index.startswith("# Long-term memory\n")
    assert f"- [user] Prefer concise bullet points — `{note.id}`" in index

    versions = list((store.root / "versions" / note.id).glob("*.md"))
    assert len(versions) == 1
    assert re.fullmatch(r"\d{8}T\d{6}Z-0001\.md", versions[0].name)


def test_update_preserves_created_at_and_history(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = store.write("project", "Release notes", "Version one.")
    second = store.write("project", "Release notes", "Version two.")

    assert second.note.id == first.note.id
    assert second.note.created_at == first.note.created_at
    assert second.version == 2
    assert store.read(second.note.id).body == "Version two."

    history = store.history(second.note.id)
    assert [item.version for item in history] == [2, 1]
    assert history[0].created_at == second.note.updated_at
    assert history[1].created_at == first.note.updated_at


def test_rollback_creates_new_version_without_deleting_history(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    first = store.write("feedback", "No emoji", "Avoid emoji.")
    second = store.write("feedback", "No emoji", "Emoji are fine.")
    rolled = store.rollback(first.note.id, 1)

    assert second.version == 2
    assert rolled.version == 3
    assert store.read(first.note.id).body == "Avoid emoji."
    assert [item.version for item in store.history(first.note.id)] == [3, 2, 1]


def test_delete_keeps_versions_and_purge_removes_them(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("reference", "Dashboard", "https://example.invalid").note
    store.delete(note.id)

    with pytest.raises(MemoryStoreError) as error:
        store.read(note.id)
    assert error.value.category == "memory_not_found"
    assert (store.root / "versions" / note.id).is_dir()
    assert note.id not in store.index_path.read_text(encoding="utf-8")

    again = store.write("reference", "Dashboard", "https://example.invalid").note
    store.delete(again.id, purge=True)
    assert not (store.root / "versions" / again.id).exists()

    with pytest.raises(MemoryStoreError) as missing:
        store.delete(again.id)
    assert missing.value.category == "memory_not_found"


def test_sensitive_content_is_rejected_before_writing(tmp_path: Path) -> None:
    store = _store(tmp_path)
    samples = (
        "token = abc123",
        "sk-" + "a" * 24,
        "SK-" + "A" * 24,
        "ghp_" + "A" * 24,
        "xoxb-" + "a" * 12,
        "AKIA" + "A" * 16,
        "-----BEGIN RSA PRIVATE KEY-----",
        "-----begin rsa private key-----",
        "DB_PASSWORD=hunter2",
        "api_token=abc123",
        "client_secret=abc123",
        'password="hunter2',
        "password='hunter2",
        'DB_PASSWORD="hunter2',
        "token='abc",
        'secret="abc',
        "password=\"abc'",
        "password='abc\"",
        'password=""abc',
        "password='abc # comment",
    )
    for content in samples:
        with pytest.raises(MemoryStoreError) as error:
            store.write("user", "Secret", content)
        assert error.value.category == "memory_sensitive"

    assert list((store.root / "topics").glob("*.md")) == []
    assert list((store.root / "versions").glob("*")) == []
    assert not store.index_path.exists()


def test_empty_quoted_assignments_are_not_sensitive(tmp_path: Path) -> None:
    store = _store(tmp_path)
    samples = (
        ("Empty double", 'password=""'),
        ("Empty single", "password=''"),
        ("Empty token", 'api_token=""'),
    )
    for title, body in samples:
        note = store.write("user", title, body).note
        assert store.read(note.id).body == body


def test_sensitive_pattern_does_not_reject_ordinary_sk_words(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    first = store.write("user", "Task words", "task-" + "a" * 24)
    second = store.write("user", "Risk words", "risk-" + "a" * 24)

    assert store.read(first.note.id).body.startswith("task-")
    assert store.read(second.note.id).body.startswith("risk-")


def test_invalid_fields_have_stable_categories(tmp_path: Path) -> None:
    store = _store(tmp_path)

    with pytest.raises(MemoryStoreError) as invalid_type:
        store.write("unknown", "Title", "Body")
    assert invalid_type.value.category == "memory_invalid_type"

    with pytest.raises(MemoryStoreError) as blank_title:
        store.write("user", "   ", "Body")
    assert blank_title.value.category == "memory_invalid_note"

    with pytest.raises(MemoryStoreError) as long_title:
        store.write("user", "x" * 121, "Body")
    assert long_title.value.category == "memory_invalid_note"

    with pytest.raises(MemoryStoreError) as blank_body:
        store.write("user", "Title", "   ")
    assert blank_body.value.category == "memory_invalid_note"

    with pytest.raises(MemoryStoreError) as too_large:
        store.write("user", "Title", "x" * (8 * 1024 + 1))
    assert too_large.value.category == "memory_too_large"

    with pytest.raises(MemoryStoreError) as no_ascii_slug:
        store.write("user", "!!!", "Body")
    assert no_ascii_slug.value.category == "memory_invalid_note"

    exact = store.write("user", "Exact limit", "x" * (8 * 1024))
    assert len(exact.note.body.encode("utf-8")) == 8 * 1024


def test_path_and_id_validation(tmp_path: Path) -> None:
    store = _store(tmp_path)

    for bad_id in ("../escape", "User-Upper", "a/b", ""):
        with pytest.raises(MemoryStoreError) as error:
            store.read(bad_id)
        assert error.value.category == "memory_path"


def test_source_session_rules(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Source", "Body", source_session="chat-1").note
    assert note.source_session == "chat-1"

    updated = store.write("user", "Source", "Updated body").note
    assert updated.source_session == "chat-1"

    with pytest.raises(MemoryStoreError) as sensitive_source:
        store.write(
            "user",
            "Source two",
            "Body",
            source_session="token = abc123",
        )
    assert sensitive_source.value.category == "memory_sensitive"


def test_invalid_frontmatter_fails_loudly(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Broken", "Body").note
    topic = store.path(note.id)
    topic.write_text("not frontmatter\n", encoding="utf-8")

    with pytest.raises(MemoryStoreError) as read_error:
        store.read(note.id)
    assert read_error.value.category == "memory_invalid_note"

    with pytest.raises(MemoryStoreError) as index_error:
        store.rebuild_index()
    assert index_error.value.category == "memory_invalid_note"


def test_forged_version_cannot_rollback_another_note(tmp_path: Path) -> None:
    store = _store(tmp_path)
    alpha = store.write("user", "Alpha", "alpha body").note
    beta = store.write("user", "Beta", "beta body").note
    alpha_version = next((store.root / "versions" / alpha.id).glob("*.md"))
    beta_version = next((store.root / "versions" / beta.id).glob("*.md"))
    alpha_version.write_bytes(beta_version.read_bytes())

    with pytest.raises(MemoryStoreError) as history_error:
        store.history(alpha.id)
    assert history_error.value.category == "memory_history"

    with pytest.raises(MemoryStoreError) as rollback_error:
        store.rollback(alpha.id, 1)
    assert rollback_error.value.category == "memory_history"
    assert store.read(beta.id).body == "beta body"


def test_symlinked_version_file_is_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Symlink version", "Body").note
    version = next((store.root / "versions" / note.id).glob("*.md"))
    outside = tmp_path / "outside.md"
    outside.write_text("outside", encoding="utf-8")
    version.unlink()
    try:
        version.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are not available on this host")

    with pytest.raises(MemoryStoreError) as error:
        store.history(note.id)
    assert error.value.category == "memory_path"


def test_version_directory_creation_uses_stable_error(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Directory failure", "First").note
    version_dir = store.root / "versions" / note.id
    shutil.rmtree(version_dir)
    version_dir.write_text("not a directory", encoding="utf-8")

    with pytest.raises(MemoryStoreError) as error:
        store.write("user", "Directory failure", "Second")
    assert error.value.category == "memory_store"


def test_id_collision_with_different_title_is_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    first = store.write("user", "Foo Bar", "first body").note

    with pytest.raises(MemoryStoreError) as error:
        store.write("user", "Foo-Bar", "second body")
    assert error.value.category == "memory_invalid_note"
    assert store.read(first.id).body == "first body"


def test_exact_body_limit_allows_trailing_newline(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Trailing newline", "x" * 8192 + "\n").note

    assert len(note.body.encode("utf-8")) == 8192


def test_non_utc_timestamp_is_rejected(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Timestamp", "Body").note
    topic = store.path(note.id)
    text = topic.read_text(encoding="utf-8").replace(
        note.created_at, "2026-12-06T10:15:00+05:00"
    )
    topic.write_text(text, encoding="utf-8")

    with pytest.raises(MemoryStoreError) as error:
        store.read(note.id)
    assert error.value.category == "memory_invalid_note"


def test_quoted_scalars_with_trailing_comments_are_parsed(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Quote Title", "Body", source_session="chat-1").note
    topic = store.path(note.id)
    text = topic.read_text(encoding="utf-8")
    text = text.replace('title: "Quote Title"', "title: 'Quote Title' # title note")
    text = text.replace(
        'source_session: "chat-1"',
        'source_session: "chat-1" # inline',
    )
    topic.write_text(text, encoding="utf-8")

    loaded = store.read(note.id)
    assert loaded.title == "Quote Title"
    assert loaded.source_session == "chat-1"

    text = topic.read_text(encoding="utf-8").replace(
        'source_session: "chat-1" # inline',
        "source_session: 'chat-2' # inline",
    )
    topic.write_text(text, encoding="utf-8")
    assert store.read(note.id).source_session == "chat-2"


def test_plain_scalar_comment_strips_after_apostrophe_and_inch_mark(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Plain scalar", "Body", source_session="chat-1").note
    topic = store.path(note.id)
    text = topic.read_text(encoding="utf-8")

    topic.write_text(
        text.replace(
            'source_session: "chat-1"',
            "source_session: user's-session # note",
        ),
        encoding="utf-8",
    )
    assert store.read(note.id).source_session == "user's-session"

    topic.write_text(
        text.replace(
            'source_session: "chat-1"',
            'source_session: 5" monitor # note',
        ),
        encoding="utf-8",
    )
    assert store.read(note.id).source_session == '5" monitor'


def test_crlf_body_is_normalized_and_fits_limit(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "CRLF", "a\r\nb").note
    assert note.body == "a\nb"
    assert store.read(note.id).body == "a\nb"

    limited = store.write("user", "CRLF limit", "x" * 8192 + "\r\n").note
    assert len(limited.body.encode("utf-8")) == 8192


def test_manual_frontmatter_bom_and_comments_are_tolerated(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Manual edit", "Body", source_session="chat-1").note
    topic = store.path(note.id)
    text = topic.read_text(encoding="utf-8")
    text = text.replace(
        'source_session: "chat-1"',
        "# user comment\nsource_session: chat-1 # inline comment",
    )
    topic.write_text("\ufeff" + text, encoding="utf-8")

    loaded = store.read(note.id)
    assert loaded.source_session == "chat-1"


def test_purge_works_after_manual_topic_deletion(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Manual delete", "Body").note
    store.path(note.id).unlink()

    with pytest.raises(MemoryStoreError) as missing:
        store.delete(note.id)
    assert missing.value.category == "memory_not_found"

    store.delete(note.id, purge=True)
    assert not (store.root / "versions" / note.id).exists()


def test_version_path_that_is_a_file_uses_history_category(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Version path file", "Body").note
    version_dir = store.root / "versions" / note.id
    shutil.rmtree(version_dir)
    version_dir.write_text("not a directory", encoding="utf-8")

    with pytest.raises(MemoryStoreError) as history_error:
        store.history(note.id)
    assert history_error.value.category == "memory_history"

    with pytest.raises(MemoryStoreError) as rollback_error:
        store.rollback(note.id, 1)
    assert rollback_error.value.category == "memory_history"


def test_purge_failure_keeps_topic(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Purge failure", "Body").note
    version_dir = store.root / "versions" / note.id
    shutil.rmtree(version_dir)
    version_dir.write_text("not a directory", encoding="utf-8")

    with pytest.raises(MemoryStoreError) as error:
        store.delete(note.id, purge=True)
    assert error.value.category == "memory_store"
    assert store.read(note.id).body == "Body"


def test_corrupt_version_content_uses_history_category(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Corrupt version", "Body").note
    version = next((store.root / "versions" / note.id).glob("*.md"))
    version.write_text("not a note\n", encoding="utf-8")

    with pytest.raises(MemoryStoreError) as history_error:
        store.history(note.id)
    assert history_error.value.category == "memory_history"

    with pytest.raises(MemoryStoreError) as rollback_error:
        store.rollback(note.id, 1)
    assert rollback_error.value.category == "memory_history"


def test_workspace_isolation(tmp_path: Path) -> None:
    first = MemoryStore(tmp_path / "one" / "memory")
    second = MemoryStore(tmp_path / "two" / "memory")
    first.write("user", "Shared title", "First body")
    second.write("user", "Shared title", "Second body")

    assert first.read("user-shared-title").body == "First body"
    assert second.read("user-shared-title").body == "Second body"
    assert len(first.list_notes()) == 1
    assert len(second.list_notes()) == 1


def test_index_sorting_and_rebuild(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.write("reference", "Zulu", "Body")
    store.write("project", "Alpha", "Body")
    store.write("feedback", "Beta", "Body")
    store.write("user", "Gamma", "Body")

    lines = [
        line
        for line in store.index_path.read_text(encoding="utf-8").splitlines()
        if line.startswith("- ")
    ]
    assert [line.split("]")[0] for line in lines] == [
        "- [user",
        "- [feedback",
        "- [project",
        "- [reference",
    ]

    before = store.index_path.read_text(encoding="utf-8")
    store.rebuild_index()
    assert store.index_path.read_text(encoding="utf-8") == before


def test_version_sequence_increments_within_same_second(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _store(tmp_path)
    fixed = datetime(2026, 12, 6, 10, 15, tzinfo=UTC)
    monkeypatch.setattr(
        "spawn_join_personal_agent.memory._utc_now",
        lambda: fixed,
    )

    store.write("user", "Same second", "First")
    note = store.write("user", "Same second", "Second").note
    versions = sorted((store.root / "versions" / note.id).glob("*.md"))

    assert [path.name for path in versions] == [
        "20261206T101500Z-0001.md",
        "20261206T101500Z-0002.md",
    ]


def test_rollback_rejects_invalid_version(tmp_path: Path) -> None:
    store = _store(tmp_path)
    note = store.write("user", "Version check", "Body").note

    for version in (0, -1, 99):
        with pytest.raises(MemoryStoreError) as error:
            store.rollback(note.id, version)
        assert error.value.category == "memory_history"
