"""AppConfig 边界校验的离线测试。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from spawn_join_personal_agent import (
    AppConfig,
    HostConfigError,
    default_data_dir,
)


def test_default_data_dir_uses_localappdata_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert default_data_dir() == tmp_path / "spawn-join" / "personal-agent"


def test_default_data_dir_uses_xdg_on_linux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert default_data_dir() == tmp_path / "spawn-join" / "personal-agent"


def test_default_data_dir_uses_application_support_on_macos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert default_data_dir() == (
        tmp_path / "Library" / "Application Support" / "spawn-join" / "personal-agent"
    )


def _write_catalog(tmp_path: Path) -> Path:
    catalog = tmp_path / "model.yaml"
    catalog.write_text("schema_version: 1\n", encoding="utf-8")
    return catalog


def test_default_data_dir_windows_falls_back_without_localappdata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert default_data_dir() == (
        tmp_path / "AppData" / "Local" / "spawn-join" / "personal-agent"
    )


def test_default_data_dir_linux_falls_back_without_xdg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert default_data_dir() == (
        tmp_path / ".local" / "share" / "spawn-join" / "personal-agent"
    )


def test_accepts_valid_configuration(tmp_path: Path) -> None:
    config = AppConfig(
        data_dir=tmp_path / "data",
        workspace_root=tmp_path / "workspace",
        model_catalog_path=_write_catalog(tmp_path),
    )

    assert config.max_concurrency == 2
    assert config.work_deadline_seconds is None
    assert config.mcp_config_path is None
    assert config.auto_memory is True
    assert config.auto_approve_tools == ()
    assert config.memory_root == tmp_path / "workspace" / "memory"
    assert config.skills_root == tmp_path / "workspace" / "skills"


def test_accepts_mcp_config_and_auto_approve_tools(tmp_path: Path) -> None:
    mcp = tmp_path / "mcp.json"
    mcp.write_text('{"mcpServers": {}}', encoding="utf-8")
    config = AppConfig(
        data_dir=tmp_path / "data",
        workspace_root=tmp_path / "workspace",
        model_catalog_path=_write_catalog(tmp_path),
        mcp_config_path=mcp,
        auto_memory=False,
        auto_approve_tools=("read_file",),
    )

    assert config.mcp_config_path == mcp
    assert config.auto_memory is False
    assert config.auto_approve_tools == ("read_file",)


def test_rejects_missing_mcp_config(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="mcp_config_path"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            mcp_config_path=tmp_path / "missing.json",
        )


def test_rejects_non_path_mcp_config(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="mcp_config_path"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            mcp_config_path=str(tmp_path / "mcp.json"),  # type: ignore[arg-type]
        )


def test_rejects_non_bool_auto_memory(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="auto_memory"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            auto_memory=1,  # type: ignore[arg-type]
        )


def test_rejects_invalid_auto_approve_tools(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="auto_approve_tools"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            auto_approve_tools=("",),  # type: ignore[arg-type]
        )
    with pytest.raises(HostConfigError, match="duplicate"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            auto_approve_tools=("read_file", "read_file"),
        )


def test_rejects_missing_model_catalog(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="model_catalog_path"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=tmp_path / "missing.yaml",
        )


def test_rejects_non_path_input(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="data_dir"):
        AppConfig(
            data_dir=str(tmp_path),  # type: ignore[arg-type]
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
        )


def test_rejects_zero_concurrency(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="max_concurrency"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            max_concurrency=0,
        )


def test_rejects_boolean_concurrency(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="max_concurrency"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            max_concurrency=True,  # type: ignore[arg-type]
        )


def test_rejects_non_positive_deadline(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="work_deadline_seconds"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            work_deadline_seconds=0.0,
        )


def test_rejects_non_numeric_deadline(tmp_path: Path) -> None:
    with pytest.raises(HostConfigError, match="work_deadline_seconds"):
        AppConfig(
            data_dir=tmp_path / "data",
            workspace_root=tmp_path / "workspace",
            model_catalog_path=_write_catalog(tmp_path),
            work_deadline_seconds="120",  # type: ignore[arg-type]
        )
