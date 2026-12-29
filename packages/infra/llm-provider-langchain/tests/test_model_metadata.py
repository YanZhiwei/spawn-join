"""Tests for model.yaml v2 and optional metadata snapshots."""

import json
from pathlib import Path
from typing import cast

import pytest
from pydantic import ValidationError

from spawn_join_llm_provider import ConfigurationError
from spawn_join_llm_provider_langchain import ModelCatalog, load_model_catalog


def _write(tmp_path: Path, text: str, name: str = "model.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _model_v2(*, fast_metadata_ref: str = "openai/gpt-5") -> str:
    return f"""\
schema_version: 2
default: fast
models:
  fast:
    protocol: chat_completions
    endpoint: https://api.example.com/v1
    model: gpt-5
    api_key_env: FAST_API_KEY
    metadata_ref: {fast_metadata_ref}
    metadata_source:
      models.dev:
        provider: openai
        model: gpt-5
  fast-backup:
    protocol: chat_completions
    endpoint: https://backup.example.com/v1
    model: gpt-5
    api_key_env: BACKUP_API_KEY
    metadata_ref: openai/gpt-5
    metadata_source:
      models.dev:
        provider: backup
        model: gpt-5
"""


def _snapshot() -> dict[str, object]:
    return {
        "schema_version": 1,
        "sources": {
            "models.dev": {
                "url": "https://models.dev/catalog.json",
                "revision": "sha256:" + "b" * 64,
                "fetched_at": "2026-11-02T10:00:00Z",
                "license": "MIT",
            }
        },
        "models": {
            "openai/gpt-5": {
                "name": "GPT-5",
                "type": "chat",
                "modalities": {"input": ["text"], "output": ["text"]},
                "limits": {"context": 400000, "output": 128000},
            }
        },
        "channels": {
            "fast": {
                "base_model": "openai/gpt-5",
                "source": {
                    "id": "models.dev",
                    "provider": "openai",
                    "model": "gpt-5",
                },
                "pricing": {
                    "currency": "USD",
                    "rates": [
                        {
                            "modality": "text",
                            "direction": "input",
                            "unit": "per_million_tokens",
                            "amount": 1.25,
                        }
                    ],
                },
            },
            "fast-backup": {
                "base_model": "openai/gpt-5",
                "source": {
                    "id": "models.dev",
                    "provider": "backup",
                    "model": "gpt-5",
                },
                "pricing": {
                    "currency": "USD",
                    "rates": [
                        {
                            "modality": "text",
                            "direction": "input",
                            "unit": "per_million_tokens",
                            "amount": 1.8,
                        }
                    ],
                },
            },
        },
    }


def _write_snapshot(tmp_path: Path) -> Path:
    path = tmp_path / "model-metadata.json"
    path.write_text(json.dumps(_snapshot()), encoding="utf-8")
    return path


def test_v1_without_metadata_file_preserves_behavior(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """\
schema_version: 1
models:
  fast:
    protocol: chat_completions
    endpoint: https://api.example.com/v1
    model: gpt-test
    api_key_env: FAST_API_KEY
""",
    )

    catalog = load_model_catalog(path, env_file=None)
    summary = catalog.models[0]

    assert summary.metadata_ref is None
    assert summary.metadata is None
    assert summary.metadata_source == {}


def test_v2_exposes_references_without_snapshot(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2())

    catalog = load_model_catalog(path, env_file=None)
    fast = catalog.models[0]

    assert fast.metadata_ref == "openai/gpt-5"
    assert fast.metadata is None
    assert fast.metadata_source["models.dev"].provider == "openai"
    assert fast.metadata_source["models.dev"].model == "gpt-5"


@pytest.mark.parametrize("use_loader", [False, True])
@pytest.mark.parametrize(
    ("source", "provider", "model", "field"),
    [
        ("BAD SOURCE", "openai", "gpt-5", ""),
        ("", "openai", "gpt-5", ""),
        ("models.dev", "", "gpt-5", ".models.dev.provider"),
        ("models.dev", " private-provider ", "gpt-5", ".models.dev.provider"),
        ("models.dev", "openai", "", ".models.dev.model"),
        ("models.dev", "openai", " private-model ", ".models.dev.model"),
    ],
)
def test_metadata_source_validation_has_safe_path_and_cause(
    tmp_path: Path,
    use_loader: bool,
    source: str,
    provider: str,
    model: str,
    field: str,
) -> None:
    text = _model_v2().replace("models.dev:", f"{source!r}:")
    text = text.replace("provider: openai", f"provider: {provider!r}")
    text = text.replace("        model: gpt-5\n", f"        model: {model!r}\n")
    path = _write(tmp_path, text)
    loader = load_model_catalog if use_loader else ModelCatalog.from_file

    with pytest.raises(ConfigurationError) as excinfo:
        loader(path, env_file=None)

    assert str(excinfo.value) == (
        f"models.fast.metadata_source{field}: invalid source reference"
    )
    assert isinstance(excinfo.value.__cause__, ValidationError)


@pytest.mark.parametrize(
    ("original", "replacement", "field", "reason"),
    [
        ("provider: openai", "provider: 123", ".provider", "must be a string"),
        (
            "        model: gpt-5\n",
            "        model: false\n",
            ".model",
            "must be a string",
        ),
        ("provider: openai", "provider: null", ".provider", "must be a string"),
        ("        provider: openai\n", "", "", "missing"),
        ("provider: openai", "unexpected: openai", "", "unknown"),
    ],
)
def test_metadata_source_schema_errors_keep_single_path(
    tmp_path: Path, original: str, replacement: str, field: str, reason: str
) -> None:
    path = _write(tmp_path, _model_v2().replace(original, replacement))

    with pytest.raises(ConfigurationError) as excinfo:
        load_model_catalog(path, env_file=None)

    message = str(excinfo.value)
    assert message.startswith(f"models.fast.metadata_source.models.dev{field}:")
    assert message.count("models.fast.metadata_source") == 1
    assert reason in message


def test_metadata_source_preserves_internal_whitespace(tmp_path: Path) -> None:
    text = _model_v2().replace("provider: openai", "provider: example provider")
    text = text.replace("        model: gpt-5\n", "        model: example model\n")

    catalog = load_model_catalog(_write(tmp_path, text), env_file=None)

    reference = catalog.models[0].metadata_source["models.dev"]
    assert reference.provider == "example provider"
    assert reference.model == "example model"


def test_snapshot_resolves_shared_and_channel_metadata(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2())
    snapshot = _write_snapshot(tmp_path)

    catalog = ModelCatalog.from_file(path, env_file=None, metadata_file=snapshot)
    fast, backup = catalog.models

    assert fast.metadata is not None
    assert fast.metadata.name == "GPT-5"
    assert fast.metadata.pricing is not None
    assert fast.metadata.pricing.rates[0].amount == 1.25
    assert backup.metadata is not None
    assert backup.metadata.pricing is not None
    assert backup.metadata.pricing.rates[0].amount == 1.8


def test_shared_metadata_is_used_without_a_channel_override(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2())
    snapshot = _snapshot()
    snapshot["channels"] = {}
    metadata_file = _write(tmp_path, json.dumps(snapshot), "model-metadata.json")

    catalog = ModelCatalog.from_file(path, env_file=None, metadata_file=metadata_file)
    metadata = catalog.get("fast").metadata

    assert metadata is not None
    assert metadata.name == "GPT-5"
    assert metadata.pricing is None


def test_empty_metadata_source_reports_entry_path(tmp_path: Path) -> None:
    text = _model_v2().replace(
        "    metadata_source:\n"
        "      models.dev:\n"
        "        provider: openai\n"
        "        model: gpt-5\n",
        "    metadata_source: {}\n",
    )

    with pytest.raises(
        ConfigurationError, match=r"models\.fast\.metadata_source: must not be empty"
    ):
        load_model_catalog(_write(tmp_path, text), env_file=None)


def test_inline_metadata_wins_over_snapshot(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        _model_v2().replace(
            "    metadata_source:\n"
            "      models.dev:\n"
            "        provider: openai\n"
            "        model: gpt-5\n",
            "    metadata_source:\n"
            "      models.dev:\n"
            "        provider: openai\n"
            "        model: gpt-5\n"
            "    metadata:\n"
            "      pricing:\n"
            "        currency: USD\n"
            "        rates:\n"
            "          - modality: text\n"
            "            direction: input\n"
            "            unit: per_million_tokens\n"
            "            amount: 0.5\n",
        ),
    )
    snapshot = _write_snapshot(tmp_path)

    catalog = ModelCatalog.from_file(path, env_file=None, metadata_file=snapshot)
    fast = catalog.models[0]

    assert fast.metadata is not None
    assert fast.metadata.pricing is not None
    assert fast.metadata.pricing.rates[0].amount == 0.5


@pytest.mark.parametrize("has_shared_model", [True, False], ids=["present", "missing"])
def test_channel_base_model_mismatch_names_snapshot_path(
    tmp_path: Path, has_shared_model: bool
) -> None:
    path = _write(tmp_path, _model_v2(fast_metadata_ref="openai/other"))
    snapshot_data = _snapshot()
    if has_shared_model:
        models = cast("dict[str, object]", snapshot_data["models"])
        models["openai/other"] = models["openai/gpt-5"]
    snapshot = tmp_path / "model-metadata.json"
    snapshot.write_text(json.dumps(snapshot_data), encoding="utf-8")

    catalog = ModelCatalog.from_file(path, env_file=None, metadata_file=snapshot)
    with pytest.raises(ConfigurationError) as excinfo:
        _ = catalog.models

    assert str(excinfo.value) == (
        f"metadata file {snapshot}: models.fast.metadata_ref: metadata channel "
        "base_model 'openai/gpt-5' does not match 'openai/other'"
    )


def test_missing_channel_and_shared_model_returns_no_metadata(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2(fast_metadata_ref="openai/other"))
    snapshot_data = _snapshot()
    channels = cast("dict[str, object]", snapshot_data["channels"])
    del channels["fast"]
    snapshot = tmp_path / "model-metadata.json"
    snapshot.write_text(json.dumps(snapshot_data), encoding="utf-8")

    catalog = ModelCatalog.from_file(path, env_file=None, metadata_file=snapshot)
    assert catalog.get("fast").metadata is None


def test_unsupported_snapshot_version_names_path(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2())
    snapshot_data = _snapshot()
    snapshot_data["schema_version"] = 2
    snapshot = tmp_path / "model-metadata.json"
    snapshot.write_text(json.dumps(snapshot_data), encoding="utf-8")

    with pytest.raises(ConfigurationError) as excinfo:
        ModelCatalog.from_file(path, env_file=None, metadata_file=snapshot)

    message = str(excinfo.value)
    assert str(snapshot) in message
    assert "only version 1" in message


def test_unknown_snapshot_field_names_path(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2())
    snapshot_data = _snapshot()
    snapshot_data["unexpected"] = True
    snapshot = tmp_path / "model-metadata.json"
    snapshot.write_text(json.dumps(snapshot_data), encoding="utf-8")

    with pytest.raises(ConfigurationError) as excinfo:
        ModelCatalog.from_file(path, env_file=None, metadata_file=snapshot)

    message = str(excinfo.value)
    assert str(snapshot) in message
    assert "unknown field" in message


def test_invalid_utf8_snapshot_names_path(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2())
    snapshot = tmp_path / "model-metadata.json"
    snapshot.write_bytes(b"\xff\xfe\x00")

    with pytest.raises(ConfigurationError) as excinfo:
        ModelCatalog.from_file(path, env_file=None, metadata_file=snapshot)

    message = str(excinfo.value)
    assert str(snapshot) in message
    assert "not valid UTF-8" in message


def test_inline_metadata_limit_error_contains_entry_path(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """\
schema_version: 2
models:
  fast:
    protocol: chat_completions
    endpoint: https://api.example.com/v1
    model: gpt-5
    api_key_env: FAST_API_KEY
    metadata_ref: openai/gpt-5
    metadata_source:
      models.dev:
        provider: openai
        model: gpt-5
    metadata:
      limits:
        context: -1
""",
    )

    with pytest.raises(ConfigurationError) as excinfo:
        load_model_catalog(path, env_file=None)

    message = str(excinfo.value)
    assert "models.fast.metadata" in message
    assert "context" in message


def test_missing_metadata_file_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2())

    with pytest.raises(ConfigurationError, match="cannot be read"):
        ModelCatalog.from_file(
            path,
            env_file=None,
            metadata_file=tmp_path / "missing.json",
        )


def test_malformed_snapshot_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, _model_v2())
    snapshot = tmp_path / "model-metadata.json"
    snapshot.write_text("{not-json", encoding="utf-8")

    with pytest.raises(ConfigurationError, match="not valid JSON"):
        ModelCatalog.from_file(path, env_file=None, metadata_file=snapshot)


def test_v1_rejects_v2_fields(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        _model_v2().replace("schema_version: 2", "schema_version: 1", 1),
    )

    with pytest.raises(ConfigurationError, match="unknown field"):
        load_model_catalog(path, env_file=None)


def test_metadata_source_requires_metadata_ref(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        """\
schema_version: 2
models:
  fast:
    protocol: chat_completions
    endpoint: https://api.example.com/v1
    model: gpt-test
    api_key_env: FAST_API_KEY
    metadata_source:
      models.dev:
        provider: openai
        model: gpt-test
""",
    )

    with pytest.raises(ConfigurationError, match="metadata_ref is required"):
        load_model_catalog(path, env_file=None)
