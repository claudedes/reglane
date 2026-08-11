from __future__ import annotations

from pathlib import Path

import pytest

from reglane.config import load_configuration, validate_configuration
from reglane.errors import ErrorCode, OperationalError
from reglane.models import Lane

VALID = """\
version: 1
rules:
  - name: docs_content
    lane: docs
    prefixes: ["docs/"]
    patterns: ["*.md"]
  - name: source_python
    lane: syntax
    paths: ["src/main.py"]
    suffixes: [".py"]
"""


def _write(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "reglane.yml"
    path.write_text(content, encoding="utf-8")
    return path


def test_valid_configuration_builds_immutable_models(tmp_path: Path) -> None:
    configuration = load_configuration(_write(tmp_path, VALID))
    assert configuration.version == 1
    assert tuple(rule.name for rule in configuration.rules) == ("docs_content", "source_python")
    assert configuration.rules[1].lane is Lane.SYNTAX


def test_windows_matcher_separators_are_normalized(tmp_path: Path) -> None:
    content = VALID.replace('"src/main.py"', r"'src\main.py'")
    configuration = load_configuration(_write(tmp_path, content))
    assert configuration.rules[1].paths == ("src/main.py",)


@pytest.mark.parametrize(
    "content",
    [
        "version: [\nrules: []\n",
        "version: 1\nversion: 1\nrules: []\n",
        "version: 1\nrules:\n  - name: docs\n    name: duplicate\n    lane: docs\n    paths: [a]\n",
        "!!python/object:example.Type {}\n",
    ],
)
def test_invalid_yaml_and_duplicate_keys_are_rejected(tmp_path: Path, content: str) -> None:
    result = validate_configuration(_write(tmp_path, content))
    assert result.result == "FAIL"
    assert result.errors == (ErrorCode.CONFIG_INVALID_YAML.value,)


@pytest.mark.parametrize(
    "content",
    [
        "",
        "[]\n",
        "version: true\nrules: []\n",
        "version: 2\nrules: []\n",
        "version: 1\nrules: []\n",
        "version: 1\nrules: {}\n",
        "version: 1\nrules: []\nextra: false\n",
        "version: 1\nrules:\n  - name: docs\n    lane: docs\n",
        "version: 1\nrules:\n  - name: docs\n    lane: docs\n    paths: []\n",
        "version: 1\nrules:\n  - name: docs\n    lane: noop\n    paths: [a.md]\n",
        "version: 1\nrules:\n  - name: Unknown\n    lane: docs\n    paths: [a.md]\n",
        "version: 1\nrules:\n  - name: unknown\n    lane: docs\n    paths: [a.md]\n",
        "version: 1\nrules:\n  - name: config_changed\n    lane: docs\n    paths: [a.md]\n",
        "version: 1\nrules:\n"
        "  - name: docs\n    lane: docs\n    paths: [a.md]\n    commands: [false]\n",
        "version: 1\nrules:\n  - name: docs\n    lane: docs\n    prefixes: [docs]\n",
        "version: 1\nrules:\n  - name: docs\n    lane: docs\n    suffixes: [py]\n",
        "version: 1\nrules:\n  - name: docs\n    lane: docs\n    paths: ['src/*.py']\n",
        "version: 1\nrules:\n  - name: docs\n    lane: docs\n    patterns: ['src/[ab].py']\n",
        "version: 1\nrules:\n  - name: docs\n    lane: docs\n    paths: [true]\n",
        "version: 1\nrules:\n"
        "  - name: same\n    lane: docs\n    paths: [a]\n"
        "  - name: same\n    lane: full\n    paths: [b]\n",
        "version: 1\nrules:\n  - false\n",
    ],
)
def test_invalid_schema_is_rejected(tmp_path: Path, content: str) -> None:
    result = validate_configuration(_write(tmp_path, content))
    assert result.result == "FAIL"
    assert result.errors == (ErrorCode.CONFIG_INVALID_SCHEMA.value,)


def test_missing_configuration_is_unreadable(tmp_path: Path) -> None:
    result = validate_configuration(tmp_path / "missing.yml")
    assert result.errors == (ErrorCode.CONFIG_UNREADABLE.value,)


def test_loader_raises_only_stable_operational_codes(tmp_path: Path) -> None:
    path = _write(tmp_path, "not: the schema\n")
    with pytest.raises(OperationalError) as raised:
        load_configuration(path)
    assert raised.value.codes == (ErrorCode.CONFIG_INVALID_SCHEMA.value,)
