"""Tests for model file parsing and catalog resolution."""

import os
import re
from pathlib import Path

import pytest
from langchain_anthropic import ChatAnthropic
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

from spawn_join_llm_provider import ConfigurationError
from spawn_join_llm_provider_langchain import ModelCatalog, load_model_catalog
from spawn_join_llm_provider_langchain.model_file._yaml import (
    load_yaml_document,  # pyright: ignore[reportPrivateUsage]
)

FIXTURES = Path(__file__).parent / "fixtures"


def _write(tmp_path: Path, text: str, name: str = "model.yaml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_load_yaml_document_accepts_utf8_bom(tmp_path: Path) -> None:
    path = _write(tmp_path, "\ufeffschema_version: 1\n")

    assert load_yaml_document(path) == {"schema_version": 1}


def test_load_yaml_document_rejects_duplicate_keys() -> None:
    path = FIXTURES / "model-invalid-duplicate.yaml"

    with pytest.raises(ConfigurationError) as excinfo:
        load_yaml_document(path)

    message = str(excinfo.value)
    assert "duplicate key" in message
    assert "line 9" in message
    assert "column 3" in message
    assert "fast" not in message


def test_nested_duplicate_key_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "schema_version: 1\n"
        "models:\n"
        "  fast:\n"
        "    options:\n"
        "      temperature: 0.2\n"
        "      temperature: 0.3\n",
    )

    with pytest.raises(ConfigurationError) as excinfo:
        load_yaml_document(path)

    message = str(excinfo.value)
    assert "duplicate key" in message
    assert "line 6" in message
    assert "temperature" not in message


def test_duplicate_key_inside_sequence_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "items:\n  - name: a\n    name: b\n")

    with pytest.raises(ConfigurationError) as excinfo:
        load_yaml_document(path)

    message = str(excinfo.value)
    assert "duplicate key" in message
    assert "line 3" in message
    assert "name" not in message


def test_recursive_alias_is_rejected(tmp_path: Path) -> None:
    path = _write(tmp_path, "value: &a [*a]\n")

    with pytest.raises(ConfigurationError, match="recursive alias"):
        load_yaml_document(path)


def test_yaml_allows_reusing_a_nonrecursive_alias(tmp_path: Path) -> None:
    path = _write(tmp_path, "primary: &options {stop: [end]}\nbackup: *options\n")

    assert load_yaml_document(path) == {
        "primary": {"stop": ["end"]},
        "backup": {"stop": ["end"]},
    }


def test_yaml_rejects_an_unhashable_mapping_key(tmp_path: Path) -> None:
    path = _write(tmp_path, "? [one, two]\n: value\n")

    with pytest.raises(ConfigurationError, match="not valid YAML at line"):
        load_yaml_document(path)


def test_non_utf8_file_reports_path(tmp_path: Path) -> None:
    path = tmp_path / "invalid.yaml"
    path.write_bytes(b"\xff\xfe\x00")

    with pytest.raises(ConfigurationError) as excinfo:
        load_yaml_document(path)

    message = str(excinfo.value)
    assert "not valid UTF-8" in message
    assert str(path) in message


def test_yaml_syntax_error_does_not_echo_content(tmp_path: Path) -> None:
    path = _write(tmp_path, "schema_version: 1\nmodels: [sk-sentinel\n")

    with pytest.raises(ConfigurationError) as excinfo:
        load_yaml_document(path)

    message = str(excinfo.value)
    assert "not valid YAML" in message
    assert re.search(r"at line \d+, column \d+", message) is not None
    assert "sk-sentinel" not in message


def test_missing_file_reports_path(tmp_path: Path) -> None:
    path = tmp_path / "missing.yaml"

    with pytest.raises(ConfigurationError) as excinfo:
        load_yaml_document(path)

    assert str(path) in str(excinfo.value)


def test_non_mapping_document_is_returned_for_schema_validation(
    tmp_path: Path,
) -> None:
    document = load_yaml_document(_write(tmp_path, "- one\n- two\n"))

    assert document == ["one", "two"]


@pytest.mark.parametrize("content", ["null\n", ""])
def test_null_document_is_returned_for_schema_validation(
    tmp_path: Path, content: str
) -> None:
    document = load_yaml_document(_write(tmp_path, content))

    assert document is None


def _catalog(
    tmp_path: Path,
    text: str,
    *,
    env_file: str | Path | None = None,
) -> ModelCatalog:
    return load_model_catalog(_write(tmp_path, text), env_file=env_file)


def _single_model_yaml(
    *,
    extra: str = "",
    key: str = "OPENAI_API_KEY",
    protocol: str = "chat_completions",
    endpoint: str = "https://api.example.com/v1",
) -> str:
    return (
        "schema_version: 1\n"
        "models:\n"
        "  fast:\n"
        f"    protocol: {protocol}\n"
        f"    endpoint: {endpoint}\n"
        "    model: gpt-test\n"
        f"    api_key_env: {key}\n"
        f"{extra}"
    )


def _multi_model_yaml() -> str:
    return (
        "schema_version: 1\n"
        "default: fast\n"
        "models:\n"
        "  fast:\n"
        "    protocol: chat_completions\n"
        "    endpoint: https://api.example.com/v1\n"
        "    model: gpt-test\n"
        "    api_key_env: OPENAI_API_KEY\n"
        "  claude:\n"
        "    protocol: anthropic_messages\n"
        "    endpoint: https://api.anthropic.com\n"
        "    model: claude-test\n"
        "    api_key_env: ANTHROPIC_API_KEY\n"
    )


def test_catalog_rejects_padded_key_with_entry_context(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, _single_model_yaml())
    key = " synthetic-padded-key "

    with pytest.raises(
        ConfigurationError, match=r"models\.fast: API key must be non-empty"
    ) as excinfo:
        catalog.create_chat_model(environ={"OPENAI_API_KEY": key})

    assert isinstance(excinfo.value.__cause__, ConfigurationError)
    assert key.strip() not in str(excinfo.value)


def test_single_model_without_default(tmp_path: Path) -> None:
    catalog = _catalog(
        tmp_path,
        _single_model_yaml(
            extra="    timeout_seconds: 12\n    max_retries: 2\n",
        ),
    )

    assert catalog.default_name == "fast"
    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "gpt-test"
    assert model.openai_api_base == "https://api.example.com/v1"
    assert model.request_timeout == 12.0
    assert model.max_retries == 2


def test_multiple_models_use_default_and_name(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, _multi_model_yaml())

    default_model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})
    claude = catalog.create_chat_model(
        "claude", environ={"ANTHROPIC_API_KEY": "sk-ant-test"}
    )

    assert isinstance(default_model, ChatOpenAI)
    assert default_model.model_name == "gpt-test"
    assert isinstance(claude, ChatAnthropic)
    assert claude.model == "claude-test"


def test_unknown_model_lists_available_names(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, _multi_model_yaml())

    with pytest.raises(ConfigurationError) as excinfo:
        catalog.create_chat_model("missing", environ={})

    message = str(excinfo.value)
    assert "Unknown model" in message
    assert "fast" in message
    assert "claude" in message


def test_model_names_are_case_sensitive(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, _multi_model_yaml())

    with pytest.raises(ConfigurationError, match="Unknown model"):
        catalog.create_chat_model("Fast", environ={"OPENAI_API_KEY": "sk-test"})


def test_unknown_protocol_reports_entry_path(tmp_path: Path) -> None:
    text = _single_model_yaml().replace("chat_completions", "grpc", 1)

    with pytest.raises(ConfigurationError) as excinfo:
        _catalog(tmp_path, text)

    message = str(excinfo.value)
    assert "models.fast.protocol" in message
    assert "unsupported protocol" in message


def test_invalid_endpoint_reports_entry_path(tmp_path: Path) -> None:
    text = _single_model_yaml().replace(
        "https://api.example.com/v1", "ftp://example.com"
    )

    with pytest.raises(ConfigurationError) as excinfo:
        _catalog(tmp_path, text)

    assert "models.fast" in str(excinfo.value)


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("timeout_seconds", "true", "must be a number"),
        ("max_retries", "true", "must be an integer"),
    ],
)
def test_boolean_is_rejected_for_numeric_fields(
    tmp_path: Path,
    field: str,
    value: str,
    expected: str,
) -> None:
    text = _single_model_yaml(extra=f"    {field}: {value}\n")

    with pytest.raises(ConfigurationError, match=expected):
        _catalog(tmp_path, text)


def test_missing_api_key_reports_variable_name(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, _single_model_yaml(key="MISSING_KEY"))

    with pytest.raises(ConfigurationError) as excinfo:
        catalog.create_chat_model(environ={})

    message = str(excinfo.value)
    assert "MISSING_KEY" in message
    assert "not set" in message


def test_empty_api_key_is_rejected(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, _single_model_yaml(key="EMPTY_KEY"))

    with pytest.raises(ConfigurationError) as excinfo:
        catalog.create_chat_model(environ={"EMPTY_KEY": "   "})

    assert "EMPTY_KEY is empty" in str(excinfo.value)


def test_environ_mapping_supplies_api_key(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, _single_model_yaml(key="INJECTED_KEY"))

    model = catalog.create_chat_model(environ={"INJECTED_KEY": "sk-injected"})

    assert isinstance(model, ChatOpenAI)
    assert isinstance(model.openai_api_key, SecretStr)
    assert model.openai_api_key.get_secret_value() == "sk-injected"


def test_os_environ_is_not_modified(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CATALOG_TEST_KEY", "sk-test")
    before = dict(os.environ)
    catalog = _catalog(tmp_path, _single_model_yaml(key="CATALOG_TEST_KEY"))

    catalog.create_chat_model()

    assert dict(os.environ) == before


def test_literal_api_key_field_is_rejected(tmp_path: Path) -> None:
    text = _single_model_yaml(extra="    api_key: sk-sentinel\n")

    with pytest.raises(ConfigurationError) as excinfo:
        _catalog(tmp_path, text)

    message = str(excinfo.value)
    assert "unknown field(s): api_key" in message
    assert "sk-sentinel" not in message


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("3", "only versions 1 and 2"),
        ("true", "must be an integer"),
    ],
)
def test_schema_version_is_validated(
    tmp_path: Path,
    value: str,
    expected: str,
) -> None:
    text = _single_model_yaml().replace(
        "schema_version: 1", f"schema_version: {value}", 1
    )

    with pytest.raises(ConfigurationError, match=expected):
        _catalog(tmp_path, text)


def test_models_must_not_be_empty(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="at least one model"):
        _catalog(tmp_path, "schema_version: 1\nmodels: {}\n")


def test_default_is_required_for_multiple_models(tmp_path: Path) -> None:
    text = _multi_model_yaml().replace("default: fast\n", "", 1)

    with pytest.raises(ConfigurationError, match="required when multiple"):
        _catalog(tmp_path, text)


def test_default_must_reference_existing_model(tmp_path: Path) -> None:
    text = _multi_model_yaml().replace("default: fast", "default: missing", 1)

    with pytest.raises(ConfigurationError, match="unknown model"):
        _catalog(tmp_path, text)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ('""', "non-empty"),
        ('"   "', "non-empty"),
        ('"bad\\u0007name"', "control characters"),
        ("123", "must be a string"),
    ],
)
def test_display_name_is_validated(
    tmp_path: Path,
    value: str,
    expected: str,
) -> None:
    text = _single_model_yaml(extra=f"    display_name: {value}\n")

    with pytest.raises(ConfigurationError, match=expected):
        _catalog(tmp_path, text)


def test_non_mapping_root_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="<root>: must be a mapping"):
        _catalog(tmp_path, "- one\n")


def test_explicit_null_default_is_rejected(tmp_path: Path) -> None:
    text = _single_model_yaml().replace(
        "schema_version: 1\n", "schema_version: 1\ndefault: null\n", 1
    )

    with pytest.raises(ConfigurationError, match="must be a string"):
        _catalog(tmp_path, text)


@pytest.mark.parametrize(
    ("extra", "expected"),
    [
        ("    timeout_seconds: 0\n", "timeout_seconds must be finite and positive"),
        ("    max_retries: -1\n", "max_retries must be non-negative"),
    ],
)
def test_invalid_numeric_values_are_rejected(
    tmp_path: Path,
    extra: str,
    expected: str,
) -> None:
    with pytest.raises(ConfigurationError, match=expected):
        _catalog(tmp_path, _single_model_yaml(extra=extra))


def test_api_key_env_must_be_a_valid_name(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="valid environment variable name"):
        _catalog(tmp_path, _single_model_yaml(key="OPENAI-API-KEY"))


def test_environ_mapping_replaces_process_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-process")
    catalog = _catalog(tmp_path, _single_model_yaml())

    with pytest.raises(ConfigurationError, match="not set"):
        catalog.create_chat_model(environ={})


def test_anthropic_entry_maps_timeout_and_retries(tmp_path: Path) -> None:
    text = _multi_model_yaml().replace(
        "    model: claude-test\n",
        "    model: claude-test\n    timeout_seconds: 45\n    max_retries: 2\n",
        1,
    )
    catalog = _catalog(tmp_path, text)

    claude = catalog.create_chat_model(
        "claude", environ={"ANTHROPIC_API_KEY": "sk-ant-test"}
    )

    assert isinstance(claude, ChatAnthropic)
    assert claude.default_request_timeout == 45.0
    assert claude.max_retries == 2


def test_chat_completions_options_are_mapped(tmp_path: Path) -> None:
    extra = (
        "    options:\n"
        "      temperature: 0.2\n"
        "      max_output_tokens: 1024\n"
        "      top_p: 0.9\n"
        '      stop: ["\\n\\n", "END"]\n'
        "      seed: 42\n"
    )
    catalog = _catalog(tmp_path, _single_model_yaml(extra=extra))

    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatOpenAI)
    assert model.temperature == 0.2
    assert model.max_tokens == 1024
    assert model.top_p == 0.9
    assert model.stop == ["\n\n", "END"]
    assert model.seed == 42


@pytest.mark.parametrize("schema_version", [1, 2])
def test_chat_completions_reasoning_effort_is_mapped(
    tmp_path: Path,
    schema_version: int,
) -> None:
    text = (
        f"schema_version: {schema_version}\n"
        "models:\n"
        "  fast:\n"
        "    protocol: chat_completions\n"
        "    endpoint: https://api.example.com/v1\n"
        "    model: gpt-test\n"
        "    api_key_env: OPENAI_API_KEY\n"
        "    options:\n"
        "      reasoning_effort: high\n"
    )
    catalog = _catalog(tmp_path, text)

    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatOpenAI)
    assert model.reasoning_effort == "high"


@pytest.mark.parametrize(
    "protocol",
    ["chat_completions", "responses", "anthropic_messages"],
)
def test_reasoning_effort_null_is_rejected(
    tmp_path: Path,
    protocol: str,
) -> None:
    extra = "    options:\n      reasoning_effort: null\n"

    with pytest.raises(
        ConfigurationError,
        match=r"options\.reasoning_effort",
    ):
        _catalog(
            tmp_path,
            _single_model_yaml(protocol=protocol, extra=extra),
        )


def test_model_catalog_from_file_maps_reasoning_effort(tmp_path: Path) -> None:
    extra = "    options:\n      reasoning_effort: medium\n"
    path = _write(tmp_path, _single_model_yaml(extra=extra))

    model = ModelCatalog.from_file(path).create_chat_model(
        environ={"OPENAI_API_KEY": "sk-test"}
    )

    assert isinstance(model, ChatOpenAI)
    assert model.reasoning_effort == "medium"


def test_model_catalog_from_file_maps_anthropic_reasoning_effort(
    tmp_path: Path,
) -> None:
    text = (
        "schema_version: 2\n"
        "models:\n"
        "  fast:\n"
        "    protocol: anthropic_messages\n"
        "    endpoint: https://api.example.com/v1\n"
        "    model: claude-test\n"
        "    api_key_env: OPENAI_API_KEY\n"
        "    options:\n"
        "      reasoning_effort: medium\n"
    )
    path = _write(tmp_path, text)

    model = ModelCatalog.from_file(path).create_chat_model(
        environ={"OPENAI_API_KEY": "sk-test"}
    )

    assert isinstance(model, ChatAnthropic)
    assert model.reasoning_effort == "medium"


def test_responses_options_are_mapped(tmp_path: Path) -> None:
    extra = (
        "    options:\n"
        "      temperature: 0.1\n"
        "      max_output_tokens: 2048\n"
        "      top_p: 0.8\n"
        "      store: false\n"
        "      reasoning_effort: medium\n"
        "      truncation: disabled\n"
    )
    catalog = _catalog(
        tmp_path,
        _single_model_yaml(protocol="responses", extra=extra),
    )

    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatOpenAI)
    assert model.use_responses_api is True
    assert model.temperature == 0.1
    assert model.max_tokens == 2048
    assert model.top_p == 0.8
    assert model.store is False
    assert model.reasoning_effort == "medium"
    assert model.truncation == "disabled"


@pytest.mark.parametrize("schema_version", [1, 2])
def test_anthropic_reasoning_effort_is_mapped(
    tmp_path: Path,
    schema_version: int,
) -> None:
    text = (
        f"schema_version: {schema_version}\n"
        "models:\n"
        "  fast:\n"
        "    protocol: anthropic_messages\n"
        "    endpoint: https://api.example.com/v1\n"
        "    model: claude-test\n"
        "    api_key_env: OPENAI_API_KEY\n"
        "    options:\n"
        "      reasoning_effort: high\n"
    )
    catalog = _catalog(tmp_path, text)

    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatAnthropic)
    assert model.reasoning_effort == "high"


def test_anthropic_options_are_mapped(tmp_path: Path) -> None:
    extra = (
        "    options:\n"
        "      temperature: 0.5\n"
        "      max_output_tokens: 4096\n"
        "      top_p: 0.7\n"
        "      top_k: 10\n"
        '      stop_sequences: ["\\n\\n"]\n'
        "      thinking:\n"
        "        mode: budget\n"
        "        budget_tokens: 2048\n"
    )
    catalog = _catalog(
        tmp_path,
        _single_model_yaml(
            protocol="anthropic_messages",
            endpoint="https://api.anthropic.com",
            key="ANTHROPIC_API_KEY",
            extra=extra,
        ),
    )

    model = catalog.create_chat_model(environ={"ANTHROPIC_API_KEY": "sk-ant-test"})

    assert isinstance(model, ChatAnthropic)
    assert model.temperature == 0.5
    assert model.max_tokens == 4096
    assert model.top_p == 0.7
    assert model.top_k == 10
    assert model.stop_sequences == ["\n\n"]
    assert model.thinking == {"type": "enabled", "budget_tokens": 2048}


def test_option_from_another_protocol_is_rejected(tmp_path: Path) -> None:
    extra = "    options:\n      store: false\n"

    with pytest.raises(ConfigurationError, match="unknown field"):
        _catalog(tmp_path, _single_model_yaml(extra=extra))


def test_unknown_option_is_rejected(tmp_path: Path) -> None:
    extra = "    options:\n      temperature_v2: 0.2\n"

    with pytest.raises(ConfigurationError, match="unknown field"):
        _catalog(tmp_path, _single_model_yaml(extra=extra))


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        (
            "      thinking:\n"
            "        mode: budget\n"
            "        budget_tokens: 2048\n",
            "max_output_tokens is required",
        ),
        (
            "      max_output_tokens: 2048\n"
            "      thinking:\n"
            "        mode: budget\n"
            "        budget_tokens: 2048\n",
            "must be less than max_output_tokens",
        ),
        (
            "      max_output_tokens: 4096\n"
            "      thinking:\n"
            "        mode: adaptive\n"
            "        budget_tokens: 2048\n",
            "not allowed for adaptive",
        ),
        (
            "      max_output_tokens: 4096\n"
            "      thinking:\n"
            "        mode: other\n",
            "must be 'budget', 'adaptive', or 'disabled'",
        ),
    ],
)
def test_thinking_rules_are_enforced(
    tmp_path: Path,
    options: str,
    expected: str,
) -> None:
    extra = "    options:\n" + options

    with pytest.raises(ConfigurationError, match=expected):
        _catalog(
            tmp_path,
            _single_model_yaml(
                protocol="anthropic_messages",
                endpoint="https://api.anthropic.com",
                key="ANTHROPIC_API_KEY",
                extra=extra,
            ),
        )


def test_stop_must_be_a_list(tmp_path: Path) -> None:
    extra = '    options:\n      stop: "x"\n'

    with pytest.raises(ConfigurationError, match="must be a list of strings"):
        _catalog(tmp_path, _single_model_yaml(extra=extra))


def test_adaptive_thinking_is_mapped(tmp_path: Path) -> None:
    extra = (
        "    options:\n"
        "      max_output_tokens: 4096\n"
        "      thinking:\n"
        "        mode: adaptive\n"
    )
    catalog = _catalog(
        tmp_path,
        _single_model_yaml(
            protocol="anthropic_messages",
            endpoint="https://api.anthropic.com",
            key="ANTHROPIC_API_KEY",
            extra=extra,
        ),
    )

    model = catalog.create_chat_model(environ={"ANTHROPIC_API_KEY": "sk-ant-test"})

    assert isinstance(model, ChatAnthropic)
    assert model.thinking == {"type": "adaptive"}


@pytest.mark.parametrize("schema_version", [1, 2])
def test_disabled_thinking_is_mapped(
    tmp_path: Path,
    schema_version: int,
) -> None:
    text = (
        f"schema_version: {schema_version}\n"
        "models:\n"
        "  fast:\n"
        "    protocol: anthropic_messages\n"
        "    endpoint: https://api.example.com/v1\n"
        "    model: claude-test\n"
        "    api_key_env: OPENAI_API_KEY\n"
        "    options:\n"
        "      thinking:\n"
        "        mode: disabled\n"
    )
    catalog = _catalog(tmp_path, text)

    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatAnthropic)
    assert model.thinking == {"type": "disabled"}


@pytest.mark.parametrize("schema_version", [1, 2])
@pytest.mark.parametrize(
    "budget",
    ["        budget_tokens: 2048\n", "        budget_tokens: null\n"],
)
def test_disabled_thinking_rejects_budget(
    tmp_path: Path,
    schema_version: int,
    budget: str,
) -> None:
    text = (
        f"schema_version: {schema_version}\n"
        "models:\n"
        "  fast:\n"
        "    protocol: anthropic_messages\n"
        "    endpoint: https://api.example.com/v1\n"
        "    model: claude-test\n"
        "    api_key_env: OPENAI_API_KEY\n"
        "    options:\n"
        "      thinking:\n"
        "        mode: disabled\n"
        f"{budget}"
    )

    with pytest.raises(ConfigurationError, match=r"budget_tokens"):
        _catalog(tmp_path, text)


def test_model_catalog_from_file_maps_disabled_thinking(tmp_path: Path) -> None:
    text = (
        "schema_version: 2\n"
        "models:\n"
        "  fast:\n"
        "    protocol: anthropic_messages\n"
        "    endpoint: https://api.example.com/v1\n"
        "    model: claude-test\n"
        "    api_key_env: OPENAI_API_KEY\n"
        "    options:\n"
        "      thinking:\n"
        "        mode: disabled\n"
    )
    path = _write(tmp_path, text)

    model = ModelCatalog.from_file(path).create_chat_model(
        environ={"OPENAI_API_KEY": "sk-test"}
    )

    assert isinstance(model, ChatAnthropic)
    assert model.thinking == {"type": "disabled"}


def test_thinking_must_be_a_mapping(tmp_path: Path) -> None:
    extra = "    options:\n      thinking: adaptive\n"

    with pytest.raises(ConfigurationError, match="must be a mapping"):
        _catalog(
            tmp_path,
            _single_model_yaml(
                protocol="anthropic_messages",
                endpoint="https://api.anthropic.com",
                key="ANTHROPIC_API_KEY",
                extra=extra,
            ),
        )


def test_thinking_unknown_field_is_rejected(tmp_path: Path) -> None:
    extra = (
        "    options:\n"
        "      max_output_tokens: 4096\n"
        "      thinking:\n"
        "        mode: adaptive\n"
        "        extra: true\n"
    )

    with pytest.raises(ConfigurationError, match="unknown field"):
        _catalog(
            tmp_path,
            _single_model_yaml(
                protocol="anthropic_messages",
                endpoint="https://api.anthropic.com",
                key="ANTHROPIC_API_KEY",
                extra=extra,
            ),
        )


def test_option_error_path_is_not_duplicated(tmp_path: Path) -> None:
    extra = "    options:\n      temperature: high\n"

    with pytest.raises(ConfigurationError) as excinfo:
        _catalog(tmp_path, _single_model_yaml(extra=extra))

    assert str(excinfo.value).count("models.fast.options") == 1


def test_model_summaries_expose_display_names_and_order(tmp_path: Path) -> None:
    text = _multi_model_yaml().replace(
        "    model: gpt-test\n",
        "    model: gpt-test\n    display_name: GPT Test Mini\n",
        1,
    )
    catalog = _catalog(tmp_path, text)

    summaries = [(item.name, item.model, item.display_name) for item in catalog.models]

    assert summaries == [
        ("fast", "gpt-test", "GPT Test Mini"),
        ("claude", "claude-test", "claude"),
    ]


def test_duplicate_display_names_are_allowed(tmp_path: Path) -> None:
    text = (
        _multi_model_yaml()
        .replace(
            "    model: gpt-test\n",
            "    model: gpt-test\n    display_name: Shared Name\n",
            1,
        )
        .replace(
            "    model: claude-test\n",
            "    model: claude-test\n    display_name: Shared Name\n",
            1,
        )
    )
    catalog = _catalog(tmp_path, text)

    assert [item.display_name for item in catalog.models] == [
        "Shared Name",
        "Shared Name",
    ]


def test_catalog_repr_hides_keys_and_endpoints(tmp_path: Path) -> None:
    catalog = _catalog(tmp_path, _multi_model_yaml())

    text = repr(catalog)

    assert "fast" in text
    assert "claude" in text
    assert "OPENAI_API_KEY" not in text
    assert "ANTHROPIC_API_KEY" not in text
    assert "api.example.com" not in text
    assert "sk-" not in text


def test_display_name_cannot_be_used_for_lookup(tmp_path: Path) -> None:
    text = _single_model_yaml(extra="    display_name: Friendly Name\n")
    catalog = _catalog(tmp_path, text)

    with pytest.raises(ConfigurationError, match="Unknown model"):
        catalog.create_chat_model(
            "Friendly Name", environ={"OPENAI_API_KEY": "sk-test"}
        )


def test_display_name_cannot_be_used_as_default(tmp_path: Path) -> None:
    text = _single_model_yaml(extra="    display_name: Friendly Name\n").replace(
        "schema_version: 1\n",
        "schema_version: 1\ndefault: Friendly Name\n",
        1,
    )

    with pytest.raises(ConfigurationError, match="unknown model"):
        _catalog(tmp_path, text)


def _write_env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def test_env_file_supplies_api_key(tmp_path: Path) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())
    env_path = _write_env(tmp_path, "OPENAI_API_KEY=sk-from-file\n")
    catalog = load_model_catalog(catalog_path, env_file=env_path)

    model = catalog.create_chat_model(environ={})

    assert isinstance(model, ChatOpenAI)
    assert isinstance(model.openai_api_key, SecretStr)
    assert model.openai_api_key.get_secret_value() == "sk-from-file"


def test_process_env_wins_over_env_file(tmp_path: Path) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())
    env_path = _write_env(tmp_path, "OPENAI_API_KEY=sk-from-file\n")
    catalog = load_model_catalog(catalog_path, env_file=str(env_path))

    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-from-process"})

    assert isinstance(model, ChatOpenAI)
    assert isinstance(model.openai_api_key, SecretStr)
    assert model.openai_api_key.get_secret_value() == "sk-from-process"


def test_empty_process_value_does_not_fall_back_to_env_file(
    tmp_path: Path,
) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())
    env_path = _write_env(tmp_path, "OPENAI_API_KEY=sk-from-file\n")
    catalog = load_model_catalog(catalog_path, env_file=env_path)

    with pytest.raises(ConfigurationError, match="is empty"):
        catalog.create_chat_model(environ={"OPENAI_API_KEY": "   "})


def test_missing_key_mentions_env_file(tmp_path: Path) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())
    env_path = _write_env(tmp_path, "UNRELATED=value\n")
    catalog = load_model_catalog(catalog_path, env_file=env_path)

    with pytest.raises(ConfigurationError) as excinfo:
        catalog.create_chat_model(environ={})

    message = str(excinfo.value)
    assert "OPENAI_API_KEY" in message
    assert str(env_path) in message


def test_missing_env_file_is_rejected(tmp_path: Path) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())

    with pytest.raises(ConfigurationError, match="Env file not found"):
        load_model_catalog(catalog_path, env_file=tmp_path / "missing.env")


def test_env_file_is_not_read_when_disabled(tmp_path: Path) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())
    _write_env(tmp_path, "OPENAI_API_KEY=sk-from-file\n")
    catalog = load_model_catalog(catalog_path, env_file=None)

    with pytest.raises(ConfigurationError, match="not set"):
        catalog.create_chat_model(environ={})


def test_empty_env_file_value_is_rejected(tmp_path: Path) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())
    env_path = _write_env(tmp_path, "OPENAI_API_KEY=\n")
    catalog = load_model_catalog(catalog_path, env_file=env_path)

    with pytest.raises(ConfigurationError, match="is empty"):
        catalog.create_chat_model(environ={})


def test_env_file_creation_does_not_modify_os_environ(tmp_path: Path) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())
    env_path = _write_env(tmp_path, "OPENAI_API_KEY=sk-from-file\n")
    before = dict(os.environ)
    catalog = load_model_catalog(catalog_path, env_file=env_path)

    catalog.create_chat_model(environ={})

    assert dict(os.environ) == before


def test_env_file_does_not_interpolate_process_values(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("T007_SENTINEL", "sk-from-process")
    catalog_path = _write(tmp_path, _single_model_yaml())
    env_path = _write_env(tmp_path, "OPENAI_API_KEY=${T007_SENTINEL}\n")
    catalog = load_model_catalog(catalog_path, env_file=env_path)

    model = catalog.create_chat_model(environ={})

    assert isinstance(model, ChatOpenAI)
    assert isinstance(model.openai_api_key, SecretStr)
    assert model.openai_api_key.get_secret_value() == "${T007_SENTINEL}"


def test_model_catalog_from_file_classmethod(tmp_path: Path) -> None:
    catalog = ModelCatalog.from_file(
        _write(tmp_path, _single_model_yaml()), env_file=None
    )

    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "gpt-test"


def test_from_file_defaults_to_cwd_model_yaml(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "model.yaml").write_text(_single_model_yaml(), encoding="utf-8")

    catalog = ModelCatalog.from_file(env_file=None)
    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "gpt-test"


def test_default_env_file_is_loaded_from_cwd(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "model.yaml").write_text(_single_model_yaml(), encoding="utf-8")
    _write_env(tmp_path, "OPENAI_API_KEY=sk-from-default-env\n")

    catalog = ModelCatalog.from_file()
    model = catalog.create_chat_model(environ={})

    assert isinstance(model, ChatOpenAI)
    assert isinstance(model.openai_api_key, SecretStr)
    assert model.openai_api_key.get_secret_value() == "sk-from-default-env"


def test_missing_default_env_file_is_ignored(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "model.yaml").write_text(_single_model_yaml(), encoding="utf-8")

    catalog = ModelCatalog.from_file()

    with pytest.raises(ConfigurationError, match="not set"):
        catalog.create_chat_model(environ={})


def test_env_file_none_disables_default(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "model.yaml").write_text(_single_model_yaml(), encoding="utf-8")
    _write_env(tmp_path, "OPENAI_API_KEY=sk-from-default-env\n")

    catalog = ModelCatalog.from_file(env_file=None)

    with pytest.raises(ConfigurationError, match="not set"):
        catalog.create_chat_model(environ={})


def test_process_env_precedes_default_env_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "model.yaml").write_text(_single_model_yaml(), encoding="utf-8")
    _write_env(tmp_path, "OPENAI_API_KEY=sk-from-file\n")

    catalog = ModelCatalog.from_file()
    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-from-process"})

    assert isinstance(model, ChatOpenAI)
    assert isinstance(model.openai_api_key, SecretStr)
    assert model.openai_api_key.get_secret_value() == "sk-from-process"


def test_repository_fixture_catalog_loads() -> None:
    catalog = load_model_catalog(FIXTURES / "model.yaml", env_file=None)

    assert catalog.default_name == "fast"
    assert [item.name for item in catalog.models] == ["fast", "claude"]
    assert [item.display_name for item in catalog.models] == [
        "GPT Test Mini",
        "Claude Test",
    ]

    model = catalog.create_chat_model(environ={"OPENAI_API_KEY": "sk-test"})

    assert isinstance(model, ChatOpenAI)
    assert model.model_name == "gpt-test-mini"


def test_unsafe_yaml_tag_is_rejected(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "schema_version: 1\nmodels: !!python/object:os.system {}\n",
    )

    with pytest.raises(ConfigurationError, match="not valid YAML"):
        load_model_catalog(path)


def test_missing_required_entry_field_is_reported(tmp_path: Path) -> None:
    text = _single_model_yaml().replace(
        "    endpoint: https://api.example.com/v1\n", "", 1
    )

    with pytest.raises(ConfigurationError, match="missing required field"):
        _catalog(tmp_path, text)


def test_missing_required_top_level_field_is_reported(tmp_path: Path) -> None:
    with pytest.raises(ConfigurationError, match="missing required field"):
        _catalog(tmp_path, "schema_version: 1\n")


def test_non_utf8_env_file_is_rejected(tmp_path: Path) -> None:
    catalog_path = _write(tmp_path, _single_model_yaml())
    env_path = tmp_path / "invalid.env"
    env_path.write_bytes(b"\xff\xfe\x00")

    with pytest.raises(ConfigurationError, match="Env file could not be read"):
        load_model_catalog(catalog_path, env_file=env_path)
