"""个人智能体宿主的应用配置。

``AppConfig`` 是宿主侧配置的公共边界对象：它在校验阶段就急切校验
路径与调度约束，让后续阶段只接收已收窄的类型化输入。凭据从不属于
配置：模型认证保留在环境中，由 ``spawn-join-llm-provider-langchain``
解析（ADR-0008 环境边界）。

校验辅助函数有意接收 ``object``：它们在边界处收窄无类型的动态输入
（Constitution IV），同时避免类型检查器对静态可证明的 isinstance
调用报错。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from .errors import HostConfigError

_MIN_CONCURRENCY = 1


def default_data_dir() -> Path:
    """Return the platform-appropriate host data root.

    Windows uses ``%LOCALAPPDATA%``, macOS ``Application Support``, and Linux
    ``$XDG_DATA_HOME`` (falling back to ``~/.local/share``). Callers may still
    pass an explicit ``--root``; this function only supplies the default.
    """

    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        root = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return root / "spawn-join" / "personal-agent"


def _require_path(label: str, value: object) -> None:
    """拒绝非 Path 输入，抛出稳定、可断言的错误。"""

    if not isinstance(value, Path):
        raise HostConfigError(f"{label}: must be a pathlib.Path")


def _require_optional_path(label: str, value: object) -> None:
    """允许 None；非 None 时必须是存在的常规文件。"""

    if value is None:
        return
    _require_path(label, value)
    assert isinstance(value, Path)
    if not value.is_file():
        raise HostConfigError(f"{label}: file does not exist: {value}")


def _require_bool(label: str, value: object) -> None:
    """拒绝非 bool 输入（bool 是 int 的子类，需精确判断）。"""

    if not isinstance(value, bool):
        raise HostConfigError(f"{label}: must be a bool")


def _require_tool_tuple(label: str, value: object) -> None:
    """校验自动放宽工具列表；调用方必须传入不可变 tuple。"""

    if not isinstance(value, tuple):
        raise HostConfigError(f"{label}: must be a tuple of tool names")
    seen: set[str] = set()
    for name in cast(tuple[object, ...], value):
        if not isinstance(name, str) or not name.strip():
            raise HostConfigError(
                f"{label}: every tool name must be a non-empty string"
            )
        if name in seen:
            raise HostConfigError(f"{label}: duplicate tool name: {name}")
        seen.add(name)


def _require_positive_int(label: str, value: object) -> None:
    """拒绝非 int、bool 或低于下限的并发输入。"""

    if not isinstance(value, int) or isinstance(value, bool):
        raise HostConfigError(f"{label}: must be an int")
    if value < _MIN_CONCURRENCY:
        raise HostConfigError(f"{label}: must be at least {_MIN_CONCURRENCY}")


def _require_positive_number_or_none(label: str, value: object) -> None:
    """拒绝非数值（或非正数）的 deadline 输入；None 表示禁用。"""

    if value is None:
        return
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise HostConfigError(f"{label}: must be a number or None")
    if value <= 0:
        raise HostConfigError(f"{label}: must be greater than 0")


@dataclass(frozen=True, slots=True)
class AppConfig:
    """已校验的宿主应用配置。

    字段:
        data_dir: 宿主自有持久化（SQLite 数据库）所在目录。
        workspace_root: 唯一允许 agent 文件副作用的目录树。
        model_catalog_path: 经 ``ModelCatalog`` 消费的模型目录文件路径；
            凭据来自环境。
        max_concurrency: 同时处于 running 的工作项上限。
        work_deadline_seconds: 单个工作项一次运行的可选总 deadline；
            ``None`` 表示禁用 deadline。
        mcp_config_path: 可选的 MCP 配置文件路径；``None`` 表示不启用
            MCP，显式提供的路径必须存在。
        auto_memory: 是否允许 agent 自动写入工作区记忆。
        auto_approve_tools: 启动时自动放宽审批的工具名 tuple；默认为空。
    """

    data_dir: Path
    workspace_root: Path
    model_catalog_path: Path
    max_concurrency: int = 2
    work_deadline_seconds: float | None = None
    mcp_config_path: Path | None = None
    auto_memory: bool = True
    auto_approve_tools: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for label, value in (
            ("data_dir", self.data_dir),
            ("workspace_root", self.workspace_root),
            ("model_catalog_path", self.model_catalog_path),
        ):
            _require_path(label, value)
        if not self.model_catalog_path.is_file():
            raise HostConfigError(
                f"model_catalog_path: file does not exist: "
                f"{self.model_catalog_path}"
            )
        _require_positive_int("max_concurrency", self.max_concurrency)
        _require_positive_number_or_none(
            "work_deadline_seconds", self.work_deadline_seconds
        )
        _require_optional_path("mcp_config_path", self.mcp_config_path)
        _require_bool("auto_memory", self.auto_memory)
        _require_tool_tuple("auto_approve_tools", self.auto_approve_tools)

    @property
    def memory_root(self) -> Path:
        """当前工作区的记忆目录（`<workspace>/memory/`）。"""

        return self.workspace_root / "memory"

    @property
    def skills_root(self) -> Path:
        """当前工作区的技能目录（`<workspace>/skills/`）。"""

        return self.workspace_root / "skills"
