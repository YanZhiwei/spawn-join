"""包清单、可选 extra 与错误分类的离线契约测试。"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import cast

from spawn_join_personal_agent.errors import (
    HostError,
    HostMcpError,
    HostMemoryError,
    HostRecurringScheduleError,
    HostSchedulingError,
)


def _as_dict(value: object) -> dict[str, object]:
    assert isinstance(value, dict)
    return cast("dict[str, object]", value)


def _as_list(value: object) -> list[object]:
    assert isinstance(value, list)
    return cast("list[object]", value)


def _manifest() -> dict[str, object]:
    path = Path(__file__).resolve().parents[1] / "pyproject.toml"
    return _as_dict(tomllib.loads(path.read_text(encoding="utf-8")))


def _project() -> dict[str, object]:
    return _as_dict(_manifest()["project"])


def test_runtime_dependencies_include_schedule_libraries() -> None:
    dependencies = _as_list(_project()["dependencies"])
    assert any(str(item).startswith("croniter>=") for item in dependencies)
    assert any(str(item).startswith("tzlocal>=") for item in dependencies)


def test_mcp_extra_declares_agent_mcp_support() -> None:
    extras = _as_dict(_project()["optional-dependencies"])
    mcp = _as_list(extras["mcp"])
    assert any(
        str(item).startswith("spawn-join-agent-deepagents[mcp]>=") for item in mcp
    )


def test_distribution_identity_and_console_script() -> None:
    project = _project()
    assert project["name"] == "spawn-join-personal-agent"
    scripts = _as_dict(project["scripts"])
    assert scripts == {
        "spawn-join-personal-agent": "spawn_join_personal_agent.cli:main"
    }


def test_package_ships_py_typed_marker() -> None:
    tool = _as_dict(_manifest()["tool"])
    setuptools = _as_dict(tool["setuptools"])
    package_data = _as_dict(setuptools["package-data"])
    assert package_data["spawn_join_personal_agent"] == ["py.typed"]
    marker = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "spawn_join_personal_agent"
        / "py.typed"
    )
    assert marker.is_file()


def test_mcp_extra_stays_optional() -> None:
    project = _project()
    dependencies = _as_list(project["dependencies"])
    assert not any(str(item).startswith(("fastmcp", "mcp")) for item in dependencies)
    extras = _as_dict(project["optional-dependencies"])
    assert set(extras) == {"mcp"}


def test_package_keeps_python_311_floor() -> None:
    assert _project()["requires-python"] == ">=3.11"


def test_new_schedule_errors_stay_distinct_categories() -> None:
    for category in (HostMemoryError, HostMcpError, HostRecurringScheduleError):
        assert issubclass(category, HostError)
        assert category is not HostError
    assert not issubclass(HostRecurringScheduleError, HostSchedulingError)
    assert not issubclass(HostSchedulingError, HostRecurringScheduleError)
