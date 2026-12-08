"""工作区隔离的文件型结构化记忆。

``MemoryStore`` 只管理 ``<workspace>/memory/``：``MEMORY.md`` 索引、
``topics/<id>.md`` 当前笔记和 ``versions/<id>/`` 历史快照。它不保存会话
摘要或完整对话，也不维护第二套数据库；路径、大小、敏感信息和版本命名
都在这里集中校验。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Literal

from langchain_core.tools import BaseTool, StructuredTool

from .errors import HostMemoryError

_MAX_BODY_BYTES = 8 * 1024
_MAX_TITLE_CHARS = 120
_MAX_ID_CHARS = 80
_SAFE_ID = re.compile(r"^[a-z0-9-]{1,80}$")
_VERSION_NAME = re.compile(r"^(\d{8}T\d{6}Z)-(\d{4})\.md$")
_SLUG_SEPARATORS = re.compile(r"[^a-z0-9]+")
_SENSITIVE_PATTERNS = (
    re.compile(r"(?i)(?<![a-z0-9])sk-[a-z0-9_-]{20,}"),
    re.compile(r"(?i)(?<![a-z0-9])ghp_[a-z0-9]{20,}"),
    re.compile(r"(?i)(?<![a-z0-9])xox[baprs]-[a-z0-9-]{10,}"),
    re.compile(r"(?i)(?<![a-z0-9])AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"(?i)[a-z0-9_]*(?:password|token|secret)\s*=\s*"
        r"(?!(?:\"\"|'')(?=\s|#|$))\S+"
    ),
)
_TYPE_ORDER = {
    "user": 0,
    "feedback": 1,
    "project": 2,
    "reference": 3,
}

MemoryErrorCategory = Literal[
    "memory_invalid_type",
    "memory_invalid_note",
    "memory_too_large",
    "memory_sensitive",
    "memory_path",
    "memory_not_found",
    "memory_store",
    "memory_history",
]


class MemoryStoreError(HostMemoryError):
    """带稳定 category 的记忆错误，供 CLI 与工具层复用。"""

    def __init__(self, category: MemoryErrorCategory, message: str) -> None:
        super().__init__(f"{category}: {message}")
        self.category: MemoryErrorCategory = category


class MemoryType(StrEnum):
    """四类长期记忆。"""

    USER = "user"
    FEEDBACK = "feedback"
    PROJECT = "project"
    REFERENCE = "reference"


@dataclass(frozen=True, slots=True)
class MemoryNote:
    """一条已解析的结构化记忆笔记。"""

    schema_version: int
    id: str
    type: MemoryType
    title: str
    created_at: str
    updated_at: str
    body: str
    source_session: str | None = None


@dataclass(frozen=True, slots=True)
class MemoryWrite:
    """一次成功写入及其版本号。"""

    note: MemoryNote
    version: int


@dataclass(frozen=True, slots=True)
class MemoryVersion:
    """一个历史版本的安全摘要。"""

    version: int
    created_at: str
    path: Path


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _slugify(title: str) -> str:
    slug = _SLUG_SEPARATORS.sub("-", title.lower()).strip("-")
    return slug


def _note_id(note_type: MemoryType, title: str) -> str:
    slug = _slugify(title)
    if not slug:
        raise MemoryStoreError(
            "memory_invalid_note", "title must contain ASCII letters or digits"
        )
    prefix = f"{note_type.value}-"
    available = _MAX_ID_CHARS - len(prefix)
    if available < 1:
        raise MemoryStoreError("memory_invalid_note", "type id prefix is too long")
    candidate = f"{prefix}{slug[:available].rstrip('-')}"
    if not _SAFE_ID.fullmatch(candidate):
        raise MemoryStoreError("memory_invalid_note", "derived id is invalid")
    return candidate


def _validate_id(note_id: object) -> str:
    if not isinstance(note_id, str) or not _SAFE_ID.fullmatch(note_id):
        raise MemoryStoreError("memory_path", "id must match [a-z0-9-]{1,80}")
    return note_id


def _require_optional_string(label: str, value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise MemoryStoreError(
            "memory_invalid_note", f"{label} must be a non-empty string or None"
        )
    return value


def _check_sensitive(*values: str) -> None:
    for value in values:
        for pattern in _SENSITIVE_PATTERNS:
            if pattern.search(value):
                raise MemoryStoreError(
                    "memory_sensitive", "content matches a sensitive pattern"
                )


def _validate_content(
    note_type: str,
    title: object,
    content: object,
    source_session: object,
) -> tuple[MemoryType, str, str, str | None]:
    try:
        parsed_type = MemoryType(note_type)
    except ValueError as exc:
        raise MemoryStoreError(
            "memory_invalid_type", f"unknown memory type: {note_type}"
        ) from exc
    if not isinstance(title, str) or not title.strip():
        raise MemoryStoreError("memory_invalid_note", "title must be non-empty")
    if len(title) > _MAX_TITLE_CHARS:
        raise MemoryStoreError(
            "memory_invalid_note", f"title exceeds {_MAX_TITLE_CHARS} characters"
        )
    if "\n" in title or "\r" in title:
        raise MemoryStoreError("memory_invalid_note", "title must be a single line")
    if not isinstance(content, str) or not content.strip():
        raise MemoryStoreError("memory_invalid_note", "content must be non-empty")
    body = content.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    try:
        title.encode("utf-8")
        body_bytes = body.encode("utf-8")
    except UnicodeError as exc:
        raise MemoryStoreError(
            "memory_invalid_note", "title/content must be valid UTF-8"
        ) from exc
    if len(body_bytes) > _MAX_BODY_BYTES:
        raise MemoryStoreError(
            "memory_too_large", f"content exceeds {_MAX_BODY_BYTES} bytes"
        )
    source = _require_optional_string("source_session", source_session)
    _check_sensitive(title, body, source or "")
    return parsed_type, title, body, source


def _scalar(value: str | None) -> str:
    return "null" if value is None else json.dumps(value, ensure_ascii=False)


def _strip_inline_comment(value: str) -> str:
    """去掉引号外的 `` #`` 注释，保留引号内的内容。

    只有 scalar 以引号开头时才进入引号模式；plain scalar 中的撇号或英寸
    符号不应阻止尾随注释的剥离。
    """

    quote: str | None = value[0] if value.startswith(('"', "'")) else None
    index = 1 if quote is not None else 0
    while index < len(value):
        char = value[index]
        if quote is not None:
            if char == "\\" and quote == '"':
                index += 2
                continue
            if char == quote:
                if quote == "'" and index + 1 < len(value) and value[index + 1] == "'":
                    index += 2
                    continue
                quote = None
        elif char == "#" and index > 0 and value[index - 1].isspace():
            return value[:index].rstrip()
        index += 1
    return value.rstrip()


def _parse_scalar(raw: str) -> str | None:
    value = _strip_inline_comment(raw.strip())
    if value in {"", "null", "~"}:
        return None
    if value.startswith('"'):
        try:
            parsed: object = json.loads(value)
        except json.JSONDecodeError as exc:
            raise MemoryStoreError(
                "memory_invalid_note", "frontmatter string is not valid JSON"
            ) from exc
        if not isinstance(parsed, str):
            raise MemoryStoreError(
                "memory_invalid_note", "frontmatter scalar must be a string"
            )
        return parsed
    if value.startswith("'") and value.endswith("'") and len(value) >= 2:
        return value[1:-1].replace("''", "'")
    return value


def _serialize_note(note: MemoryNote) -> str:
    lines = [
        "---",
        "schema_version: 1",
        f"id: {_scalar(note.id)}",
        f"type: {_scalar(note.type.value)}",
        f"title: {_scalar(note.title)}",
        f"created_at: {_scalar(note.created_at)}",
        f"updated_at: {_scalar(note.updated_at)}",
    ]
    if note.source_session is not None:
        lines.append(f"source_session: {_scalar(note.source_session)}")
    return "\n".join([*lines, "---", "", note.body, ""])


def _parse_timestamp(label: str, value: str | None) -> datetime:
    if value is None:
        raise MemoryStoreError("memory_invalid_note", f"{label} is required")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise MemoryStoreError(
            "memory_invalid_note", f"{label} must be ISO-8601"
        ) from exc
    if parsed.tzinfo is None:
        raise MemoryStoreError(
            "memory_invalid_note", f"{label} must include a timezone"
        )
    if parsed.utcoffset() != timedelta(0):
        raise MemoryStoreError("memory_invalid_note", f"{label} must be UTC")
    return parsed


def _require_root(value: object) -> Path:
    if not isinstance(value, Path):
        raise MemoryStoreError("memory_path", "root must be a pathlib.Path")
    return value


def _require_version(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise MemoryStoreError("memory_history", "version must be positive")
    return value


def _split_frontmatter(text: str, path: Path) -> tuple[dict[str, str | None], str]:
    normalized = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.startswith("---\n"):
        raise MemoryStoreError(
            "memory_invalid_note", f"{path.name}: missing frontmatter"
        )
    end = normalized.find("\n---\n", 4)
    if end < 0:
        raise MemoryStoreError(
            "memory_invalid_note", f"{path.name}: unterminated frontmatter"
        )
    fields: dict[str, str | None] = {}
    for line in normalized[4:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if ":" not in line:
            raise MemoryStoreError(
                "memory_invalid_note", f"{path.name}: malformed frontmatter line"
            )
        key, raw = line.split(":", 1)
        key = key.strip()
        if not key or key in fields:
            raise MemoryStoreError(
                "memory_invalid_note", f"{path.name}: duplicate or blank key"
            )
        fields[key] = _parse_scalar(raw)
    return fields, normalized[end + 5 :].strip("\n")


def _require_schema(fields: dict[str, str | None], path: Path) -> int:
    try:
        schema_version = int(fields["schema_version"] or "")
    except (KeyError, ValueError) as exc:
        raise MemoryStoreError(
            "memory_invalid_note", f"{path.name}: schema_version must be 1"
        ) from exc
    if schema_version != 1:
        raise MemoryStoreError(
            "memory_invalid_note", f"{path.name}: unsupported schema_version"
        )
    return schema_version


def _require_type(fields: dict[str, str | None], path: Path) -> MemoryType:
    raw_type = fields.get("type")
    try:
        return MemoryType(raw_type or "")
    except ValueError as exc:
        raise MemoryStoreError(
            "memory_invalid_type", f"{path.name}: unknown memory type"
        ) from exc


def _parse_note(text: str, path: Path) -> MemoryNote:
    fields, body = _split_frontmatter(text, path)
    schema_version = _require_schema(fields, path)
    note_type = _require_type(fields, path)
    note_id = fields.get("id")
    title = fields.get("title")
    if note_id is None or title is None:
        raise MemoryStoreError(
            "memory_invalid_note", f"{path.name}: id and title are required"
        )
    _validate_id(note_id)
    if not title.strip() or "\n" in title or len(title) > _MAX_TITLE_CHARS:
        raise MemoryStoreError("memory_invalid_note", f"{path.name}: invalid title")
    if note_id != _note_id(note_type, title):
        raise MemoryStoreError(
            "memory_invalid_note", f"{path.name}: id does not match type/title"
        )
    created_at = fields.get("created_at")
    updated_at = fields.get("updated_at")
    _parse_timestamp("created_at", created_at)
    _parse_timestamp("updated_at", updated_at)
    if not body:
        raise MemoryStoreError("memory_invalid_note", f"{path.name}: empty body")
    if len(body.encode("utf-8")) > _MAX_BODY_BYTES:
        raise MemoryStoreError("memory_too_large", f"{path.name}: body too large")
    source_session = _require_optional_string(
        "source_session", fields.get("source_session")
    )
    _check_sensitive(title, body, source_session or "")
    return MemoryNote(
        schema_version=schema_version,
        id=note_id,
        type=note_type,
        title=title,
        created_at=created_at or "",
        updated_at=updated_at or "",
        body=body,
        source_session=source_session,
    )


def _atomic_write(path: Path, text: str) -> None:
    temporary: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            delete=False,
        ) as stream:
            temporary = stream.name
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    except UnicodeError as exc:
        raise MemoryStoreError(
            "memory_invalid_note", f"cannot encode {path.name}: {exc}"
        ) from exc
    except OSError as exc:
        raise MemoryStoreError(
            "memory_store", f"cannot write {path.name}: {exc}"
        ) from exc
    finally:
        if temporary is not None:
            try:
                Path(temporary).unlink(missing_ok=True)
            except OSError:
                pass


class MemoryStore:
    """一个工作区目录下的记忆存储。

    构造时创建 ``memory/``、``topics/`` 和 ``versions/``；所有公开方法都
    只接受 note id，不接受任意路径。单写者模型与现有 WorkStore 一致。
    """

    def __init__(self, root: Path) -> None:
        self._root = _require_root(root)
        self._topics = self._root / "topics"
        self._versions = self._root / "versions"
        try:
            self._topics.mkdir(parents=True, exist_ok=True)
            self._versions.mkdir(parents=True, exist_ok=True)
            root_resolved = self._root.resolve()
            for label, directory in (
                ("topics", self._topics),
                ("versions", self._versions),
            ):
                if not directory.resolve().is_relative_to(root_resolved):
                    raise MemoryStoreError(
                        "memory_path", f"{label} escapes memory root"
                    )
        except OSError as exc:
            raise MemoryStoreError(
                "memory_store", f"cannot prepare memory layout: {exc}"
            ) from exc

    @property
    def root(self) -> Path:
        return self._root

    @property
    def index_path(self) -> Path:
        return self._root / "MEMORY.md"

    def path(self, note_id: str) -> Path:
        """返回笔记 topic 路径，不检查文件是否存在。"""

        return self._topic_path(_validate_id(note_id))

    def write(
        self,
        note_type: str,
        title: str,
        content: str,
        source_session: str | None = None,
    ) -> MemoryWrite:
        """创建或更新一条笔记，先写版本再原子替换 topic 与索引。

        三个文件各自原子替换，但跨文件不是事务；索引重建失败时已写的
        version/topic 保留，调用方可通过 rebuild_index() 修复索引。
        """

        parsed_type, clean_title, body, source = _validate_content(
            note_type, title, content, source_session
        )
        note_id = _note_id(parsed_type, clean_title)
        existing = self._read_optional(note_id)
        if existing is not None and existing.title != clean_title:
            raise MemoryStoreError(
                "memory_invalid_note",
                f"id collision: {note_id} already holds a different title",
            )
        now = _utc_now()
        updated_at = now.isoformat()
        note = MemoryNote(
            schema_version=1,
            id=note_id,
            type=parsed_type,
            title=clean_title,
            created_at=existing.created_at if existing is not None else updated_at,
            updated_at=updated_at,
            body=body,
            source_session=(
                source
                if source is not None
                else (existing.source_session if existing is not None else None)
            ),
        )
        version = self._write_version(note, now)
        _atomic_write(self._topic_path(note_id), _serialize_note(note))
        self.rebuild_index()
        return MemoryWrite(note=note, version=version)

    def read(self, note_id: str) -> MemoryNote:
        note = self._read_optional(_validate_id(note_id))
        if note is None:
            raise MemoryStoreError("memory_not_found", f"note not found: {note_id}")
        return note

    def list_notes(self) -> tuple[MemoryNote, ...]:
        notes: list[MemoryNote] = []
        try:
            paths = sorted(self._topics.glob("*.md"))
        except OSError as exc:
            raise MemoryStoreError(
                "memory_store", f"cannot list topics: {exc}"
            ) from exc
        for path in paths:
            if path.is_symlink():
                raise MemoryStoreError("memory_path", f"symlink topic: {path.name}")
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeError as exc:
                raise MemoryStoreError(
                    "memory_invalid_note", f"{path.name}: invalid UTF-8"
                ) from exc
            except OSError as exc:
                raise MemoryStoreError(
                    "memory_store", f"cannot read topic {path.name}: {exc}"
                ) from exc
            note = _parse_note(text, path)
            if note.id != path.stem:
                raise MemoryStoreError(
                    "memory_invalid_note", f"{path.name}: filename does not match id"
                )
            notes.append(note)
        return tuple(
            sorted(
                notes,
                key=lambda note: (_TYPE_ORDER[note.type.value], note.title, note.id),
            )
        )

    def rebuild_index(self) -> None:
        notes = self.list_notes()
        lines = ["# Long-term memory", ""]
        for note in notes:
            title = note.title.replace("\n", " ").replace("\r", " ")
            lines.append(f"- [{note.type.value}] {title} — `{note.id}`")
        _atomic_write(self.index_path, "\n".join(lines) + "\n")

    def history(self, note_id: str) -> tuple[MemoryVersion, ...]:
        note_id = _validate_id(note_id)
        version_files = self._version_files(note_id)
        versions: list[MemoryVersion] = []
        for index, (_, _, path) in enumerate(version_files, start=1):
            note = self._read_version(note_id, path)
            versions.append(
                MemoryVersion(version=index, created_at=note.updated_at, path=path)
            )
        return tuple(reversed(versions))

    def rollback(self, note_id: str, version: int) -> MemoryWrite:
        """把某个历史版本作为新版本写回，历史不删除。"""

        version = _require_version(version)
        note_id = _validate_id(note_id)
        version_files = self._version_files(note_id)
        if version > len(version_files):
            raise MemoryStoreError(
                "memory_history", f"version not found: {note_id} v{version}"
            )
        target = self._read_version(note_id, version_files[version - 1][2])
        now = _utc_now()
        restored = MemoryNote(
            schema_version=1,
            id=target.id,
            type=target.type,
            title=target.title,
            created_at=target.created_at,
            updated_at=now.isoformat(),
            body=target.body,
            source_session=target.source_session,
        )
        new_version = self._write_version(restored, now)
        _atomic_write(self._topic_path(restored.id), _serialize_note(restored))
        self.rebuild_index()
        return MemoryWrite(note=restored, version=new_version)

    def delete(self, note_id: str, *, purge: bool = False) -> None:
        note_id = _validate_id(note_id)
        topic = self._topic_path(note_id)
        note = self._read_optional(note_id)
        if note is None and not (purge and self._version_dir(note_id).exists()):
            raise MemoryStoreError("memory_not_found", f"note not found: {note_id}")
        if purge:
            self._purge_versions(note_id)
        try:
            topic.unlink(missing_ok=True)
        except OSError as exc:
            raise MemoryStoreError(
                "memory_store", f"cannot delete topic: {exc}"
            ) from exc
        self.rebuild_index()

    def _purge_versions(self, note_id: str) -> None:
        directory = self._version_dir(note_id)
        try:
            if directory.exists():
                shutil.rmtree(directory)
        except OSError as exc:
            raise MemoryStoreError(
                "memory_store", f"cannot purge versions: {exc}"
            ) from exc

    def _topic_path(self, note_id: str) -> Path:
        candidate = self._topics / f"{note_id}.md"
        self._ensure_contained(self._topics, candidate)
        if candidate.is_symlink():
            raise MemoryStoreError("memory_path", f"symlink topic: {note_id}")
        return candidate

    def _version_dir(self, note_id: str) -> Path:
        candidate = self._versions / note_id
        self._ensure_contained(self._versions, candidate)
        if candidate.is_symlink():
            raise MemoryStoreError(
                "memory_path", f"symlink version directory: {note_id}"
            )
        return candidate

    @staticmethod
    def _ensure_contained(base: Path, candidate: Path) -> None:
        try:
            base_resolved = base.resolve()
            candidate_resolved = candidate.resolve()
        except OSError as exc:
            raise MemoryStoreError(
                "memory_path", f"cannot resolve path: {exc}"
            ) from exc
        if not candidate_resolved.is_relative_to(base_resolved):
            raise MemoryStoreError(
                "memory_path", f"path escapes memory root: {candidate}"
            )

    def _read_version(self, note_id: str, path: Path) -> MemoryNote:
        directory = self._version_dir(note_id)
        self._ensure_contained(directory, path)
        if path.is_symlink():
            raise MemoryStoreError("memory_path", f"symlink version file: {path.name}")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError as exc:
            raise MemoryStoreError(
                "memory_history", f"version {path.name}: invalid UTF-8"
            ) from exc
        except OSError as exc:
            raise MemoryStoreError(
                "memory_history", f"cannot read version {path.name}: {exc}"
            ) from exc
        try:
            note = _parse_note(text, path)
        except MemoryStoreError as exc:
            raise MemoryStoreError(
                "memory_history", f"invalid version {path.name}: {exc}"
            ) from exc
        if note.id != note_id:
            raise MemoryStoreError(
                "memory_history",
                f"version {path.name} belongs to {note.id}, not {note_id}",
            )
        return note

    def _read_optional(self, note_id: str) -> MemoryNote | None:
        path = self._topic_path(note_id)
        if not path.exists():
            return None
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError as exc:
            raise MemoryStoreError(
                "memory_invalid_note", f"{note_id}: invalid UTF-8"
            ) from exc
        except OSError as exc:
            raise MemoryStoreError(
                "memory_store", f"cannot read topic {note_id}: {exc}"
            ) from exc
        return _parse_note(text, path)

    def _version_files(self, note_id: str) -> list[tuple[datetime, int, Path]]:
        directory = self._version_dir(note_id)
        if not directory.exists():
            return []
        if not directory.is_dir():
            raise MemoryStoreError(
                "memory_history", f"version path is not a directory: {note_id}"
            )
        try:
            paths = sorted(directory.glob("*.md"))
        except OSError as exc:
            raise MemoryStoreError(
                "memory_history", f"cannot list versions for {note_id}: {exc}"
            ) from exc
        files: list[tuple[datetime, int, Path]] = []
        for path in paths:
            if path.is_symlink():
                raise MemoryStoreError(
                    "memory_path", f"symlink version file: {path.name}"
                )
            self._ensure_contained(directory, path)
            match = _VERSION_NAME.fullmatch(path.name)
            if match is None:
                raise MemoryStoreError(
                    "memory_history", f"invalid version filename: {path.name}"
                )
            try:
                timestamp = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ")
            except ValueError as exc:
                raise MemoryStoreError(
                    "memory_history", f"invalid version timestamp: {path.name}"
                ) from exc
            files.append((timestamp, int(match.group(2)), path))
        files.sort(key=lambda item: (item[0], item[1]))
        return files

    def memory_tools(
        self,
        *,
        auto_memory: bool = True,
        source_session: str | None = None,
    ) -> tuple[BaseTool, ...]:
        """返回 agent 可用的记忆工具。

        ``auto_memory=False`` 时只返回只读工具，已有记忆仍可加载。工具参数
        只有契约中的 ``type/title/content`` 与 ``id``；路径由 store 拼接。
        """

        def _write(type: str, title: str, content: str) -> str:
            """Save one durable structured memory note."""
            try:
                result = self.write(type, title, content, source_session)
            except MemoryStoreError as exc:
                return str(exc)
            except UnicodeError as exc:
                return f"memory_invalid_note: {exc}"
            return f"saved {result.note.id} v{result.version}"

        def _read(id: str) -> str:
            """Read a memory note by its stable id."""
            try:
                note = self.read(id)
            except MemoryStoreError as exc:
                if exc.category == "memory_not_found":
                    return "not found"
                return str(exc)
            except UnicodeError as exc:
                return f"memory_invalid_note: {exc}"
            return _serialize_note(note)

        read_tool = StructuredTool.from_function(
            func=_read,
            name="memory_read",
            description=(
                "Read a durable memory note by id and return its frontmatter and body."
            ),
        )
        if not auto_memory:
            return (read_tool,)
        write_tool = StructuredTool.from_function(
            func=_write,
            name="memory_write",
            description=(
                "Save a durable structured memory note. type is user, feedback, "
                "project, or reference; title and content must be non-empty."
            ),
        )
        return (write_tool, read_tool)

    def _write_version(self, note: MemoryNote, now: datetime) -> int:
        directory = self._version_dir(note.id)
        try:
            directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise MemoryStoreError(
                "memory_store", f"cannot prepare version directory: {exc}"
            ) from exc
        existing = self._version_files(note.id)
        stamp = now.strftime("%Y%m%dT%H%M%SZ")
        same_second = [
            seq
            for timestamp, seq, _ in existing
            if timestamp.strftime("%Y%m%dT%H%M%SZ") == stamp
        ]
        sequence = max(same_second, default=0) + 1
        if sequence > 9999:
            raise MemoryStoreError("memory_history", "version sequence exhausted")
        path = directory / f"{stamp}-{sequence:04d}.md"
        _atomic_write(path, _serialize_note(note))
        return len(existing) + 1


def memory_tools(
    store: MemoryStore,
    *,
    auto_memory: bool = True,
    source_session: str | None = None,
) -> tuple[BaseTool, ...]:
    """模块级工具入口，供宿主装配使用。"""

    return store.memory_tools(
        auto_memory=auto_memory,
        source_session=source_session,
    )
