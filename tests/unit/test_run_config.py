from __future__ import annotations

import stat
from pathlib import Path

import pytest

from reglane.errors import ErrorCode, OperationalError
from reglane.models import Lane
from reglane.run_config import (
    load_runner_configuration,
    normalize_runner_cwd,
    resolve_runner_config_path,
)

VALID = """\
version: 1
checks:
  config:
    argv: [trusted-tool, "&&", "资料"]
    cwd: ./src//.
    timeout_seconds: 120
  unit:
    argv: [trusted-tool, tests/unit]
lanes:
  noop: []
  docs: [config]
  syntax: [config]
  focused: [config, unit]
  full: [unit, config]
"""


def _write(tmp_path: Path, content: str) -> Path:
    path = tmp_path / "reglane-run.yml"
    path.write_text(content, encoding="utf-8")
    return path


def _error_code(tmp_path: Path, content: str) -> str:
    with pytest.raises(OperationalError) as raised:
        load_runner_configuration(_write(tmp_path, content))
    assert len(raised.value.codes) == 1
    return raised.value.codes[0]


def test_valid_runner_configuration_builds_immutable_explicit_mappings(tmp_path: Path) -> None:
    configuration = load_runner_configuration(_write(tmp_path, VALID))
    assert configuration.version == 1
    assert tuple(check.id for check in configuration.checks) == ("config", "unit")
    assert configuration.check("config").argv == ("trusted-tool", "&&", "资料")
    assert configuration.check("config").cwd == "src"
    assert configuration.check("unit").cwd == "."
    assert configuration.check("unit").timeout_seconds == 900
    assert configuration.lane_checks(Lane.FOCUSED) == ("config", "unit")
    assert configuration.lane_checks(Lane.FULL) == ("unit", "config")


@pytest.mark.parametrize(
    "content",
    [
        "version: 1\nversion: 1\nchecks: {}\nlanes: {}\n",
        "version: 1\nchecks: &checks {}\nlanes: *checks\n",
        "version: !!int '1'\nchecks: {}\nlanes: {}\n",
        "version: [\n",
    ],
)
def test_duplicate_alias_tag_and_malformed_runner_yaml_fail_closed(
    tmp_path: Path,
    content: str,
) -> None:
    assert _error_code(tmp_path, content) == ErrorCode.RUNNER_CONFIG_INVALID_YAML.value


@pytest.mark.parametrize(
    "content",
    [
        VALID + "extra: false\n",
        VALID.replace("    timeout_seconds: 120\n", "    command: echo unsafe\n", 1),
        VALID.replace("    timeout_seconds: 120\n", "    env: {TOKEN: secret}\n", 1),
        VALID.replace('    argv: [trusted-tool, "&&", "资料"]\n', "    argv: trusted-tool\n"),
        VALID.replace('    argv: [trusted-tool, "&&", "资料"]\n', "    argv: [trusted/tool]\n"),
        VALID.replace("    timeout_seconds: 120\n", "    timeout_seconds: true\n", 1),
        VALID.replace("    timeout_seconds: 120\n", "    timeout_seconds: null\n", 1),
        VALID.replace("    cwd: ./src//.\n", "    cwd: ../outside\n"),
        VALID.replace("  docs: [config]\n", "  docs: []\n"),
        VALID.replace("  focused: [config, unit]\n", "  focused: [config, config]\n"),
        VALID.replace("  full: [unit, config]\n", "  full: [missing]\n"),
    ],
)
def test_unknown_or_invalid_runner_schema_values_fail_closed(
    tmp_path: Path,
    content: str,
) -> None:
    assert _error_code(tmp_path, content) == ErrorCode.RUNNER_CONFIG_INVALID_SCHEMA.value


def test_unused_check_and_nonempty_noop_are_invalid(tmp_path: Path) -> None:
    unused = VALID.replace("  focused: [config, unit]\n", "  focused: [config]\n").replace(
        "  full: [unit, config]\n",
        "  full: [config]\n",
    )
    assert _error_code(tmp_path, unused) == ErrorCode.RUNNER_CONFIG_INVALID_SCHEMA.value

    nonempty_noop = VALID.replace("  noop: []\n", "  noop: [config]\n")
    assert _error_code(tmp_path, nonempty_noop) == ErrorCode.RUNNER_CONFIG_INVALID_SCHEMA.value


@pytest.mark.parametrize(
    "unsupported_key",
    [
        "command",
        "shell",
        "script",
        "executable",
        "env",
        "inherit_env",
        "required",
        "optional",
        "continue_on_failure",
        "depends_on",
        "platform",
        "output",
        "stdin",
    ],
)
def test_every_explicitly_unsupported_check_key_is_rejected(
    tmp_path: Path,
    unsupported_key: str,
) -> None:
    content = VALID.replace(
        "    timeout_seconds: 120\n",
        f"    {unsupported_key}: forbidden\n",
        1,
    )
    assert _error_code(tmp_path, content) == ErrorCode.RUNNER_CONFIG_INVALID_SCHEMA.value


def test_invalid_check_id_and_argv_size_limits_are_rejected(tmp_path: Path) -> None:
    invalid_id = VALID.replace("  config:\n", "  Invalid-id:\n").replace(
        "[config]",
        "[Invalid-id]",
    )
    assert _error_code(tmp_path, invalid_id) == ErrorCode.RUNNER_CONFIG_INVALID_SCHEMA.value

    too_many = ", ".join("item" for _ in range(129))
    too_many_argv = VALID.replace(
        '    argv: [trusted-tool, "&&", "资料"]',
        f"    argv: [{too_many}]",
    )
    assert _error_code(tmp_path, too_many_argv) == ErrorCode.RUNNER_CONFIG_INVALID_SCHEMA.value

    oversized_argument = "x" * 4_097
    oversized_argv = VALID.replace(
        '    argv: [trusted-tool, "&&", "资料"]',
        f"    argv: [trusted-tool, {oversized_argument}]",
    )
    assert _error_code(tmp_path, oversized_argv) == ErrorCode.RUNNER_CONFIG_INVALID_SCHEMA.value


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        (".", "."),
        (r"tests\unit", "tests/unit"),
        ("./tests//unit/.", "tests/unit"),
    ],
)
def test_runner_cwd_normalization(raw: str, normalized: str) -> None:
    assert normalize_runner_cwd(raw) == normalized


@pytest.mark.parametrize(
    "raw",
    ["", "../escape", "/absolute", r"C:\\outside", r"\\server\share", "nul\x00cwd"],
)
def test_runner_cwd_rejects_escape_and_platform_specific_spellings(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize_runner_cwd(raw)


def test_oversized_runner_configuration_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "reglane-run.yml"
    path.write_bytes(b"#" * (1_048_576 + 1))
    with pytest.raises(OperationalError) as raised:
        load_runner_configuration(path)
    assert raised.value.codes == (ErrorCode.RUNNER_CONFIG_TOO_LARGE.value,)


def test_dot_only_relative_config_reaches_regular_file_validation(tmp_path: Path) -> None:
    path = resolve_runner_config_path(".", tmp_path.resolve())
    with pytest.raises(OperationalError) as raised:
        load_runner_configuration(path)
    assert raised.value.codes == (ErrorCode.RUNNER_CONFIG_UNREADABLE.value,)


def test_runner_configuration_reparse_point_is_rejected_before_opening(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ReparseStat:
        st_mode = stat.S_IFREG | 0o600
        st_size = 0
        st_file_attributes = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)

    path = _write(tmp_path, VALID)
    monkeypatch.setattr(Path, "lstat", lambda _path: ReparseStat())
    with pytest.raises(OperationalError) as raised:
        load_runner_configuration(path)
    assert raised.value.codes == (ErrorCode.RUNNER_CONFIG_PATH_INVALID.value,)
