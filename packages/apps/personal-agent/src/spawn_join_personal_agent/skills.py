"""工作区技能目录的来源配置。

技能内容由 DeepAgents 按需加载；宿主只负责确保工作区内的 ``skills/``
目录存在，并把稳定的虚拟来源 ``/skills`` 交给装配层。这里不读取技能
文件，也不把技能可见性当作权限授予。
"""

from __future__ import annotations

from pathlib import Path

from spawn_join_agent_deepagents import SkillsConfiguration

from .errors import HostConfigError


def _require_path(value: object) -> Path:
    if not isinstance(value, Path):
        raise HostConfigError("skills root: must be a pathlib.Path")
    return value


def _is_link(root: Path) -> bool:
    if not root.exists():
        return False
    try:
        return root.resolve() != root.parent.resolve() / root.name
    except OSError:
        return True


def skills_configuration(root: Path) -> SkillsConfiguration:
    """确保 ``<workspace>/skills`` 存在并返回其装配来源。"""

    root = _require_path(root)
    if _is_link(root):
        raise HostConfigError(f"skills root: must not be a link or junction: {root}")
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HostConfigError(f"skills root: cannot prepare directory: {exc}") from exc
    if _is_link(root):
        raise HostConfigError(f"skills root: must not be a link or junction: {root}")
    if not root.is_dir():
        raise HostConfigError(f"skills root: not a directory: {root}")
    return SkillsConfiguration(sources=("/skills",))
