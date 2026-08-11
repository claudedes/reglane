from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.support import json_object, run_cli, write_config


def test_version_needs_neither_configuration_nor_git(tmp_path: Path) -> None:
    completed = run_cli(tmp_path, "--version", environment={"PATH": ""})
    assert completed.returncode == 0
    assert completed.stdout == "reglane 0.1.0\n"
    assert completed.stderr == ""


def test_validate_config_json_has_validation_contract(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    completed = run_cli(tmp_path, "validate-config", "--json")
    assert completed.returncode == 0
    assert completed.stdout == (
        '{"schema_version":"1","kind":"validation","result":"PASS","exit_code":0,"errors":[]}\n'
    )
    assert completed.stderr == ""


def test_validate_config_text_handles_invalid_config_without_details(tmp_path: Path) -> None:
    (tmp_path / "reglane.yml").write_text("rules: [\n", encoding="utf-8")
    completed = run_cli(tmp_path, "validate-config")
    assert completed.returncode == 1
    assert completed.stdout == 'result: FAIL\nexit_code: 1\nerrors: ["config_invalid_yaml"]\n'
    assert str(tmp_path) not in completed.stdout


def test_override_mode_works_without_git_and_replaces_collection(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    completed = run_cli(
        tmp_path,
        "select",
        "--changed-file",
        "docs/guide.md",
        "--json",
        environment={"PATH": ""},
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["source_mode"] == "override"
    assert payload["lane"] == "docs"
    assert payload["changed_files"] == ["docs/guide.md"]


def test_override_can_explicitly_include_a_normally_ignored_path(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    (tmp_path / ".gitignore").write_text("*.ignored\n", encoding="utf-8")
    (tmp_path / "declared.ignored").write_text("fixture\n", encoding="utf-8")
    completed = run_cli(
        tmp_path,
        "select",
        "--changed-file",
        "declared.ignored",
        "--json",
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["changed_files"] == ["declared.ignored"]
    assert payload["unknown_files"] == ["declared.ignored"]


def test_override_windows_and_posix_paths_classify_identically(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    posix = run_cli(
        tmp_path,
        "select",
        "--changed-file",
        "src/module.py",
        "--json",
    )
    windows = run_cli(
        tmp_path,
        "select",
        "--changed-file",
        r"src\module.py",
        "--json",
    )
    assert posix.returncode == windows.returncode == 0
    assert posix.stdout == windows.stdout


def test_override_unknown_is_successful_full(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    completed = run_cli(
        tmp_path,
        "select",
        "--changed-file",
        "unknown/data.bin",
        "--json",
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["result"] == "PASS"
    assert payload["lane"] == "full"
    assert payload["unknown_files"] == ["unknown/data.bin"]


def test_effective_configuration_change_is_builtin_full(tmp_path: Path) -> None:
    write_config(tmp_path / "custom.yml")
    completed = run_cli(
        tmp_path,
        "select",
        "--config",
        "custom.yml",
        "--changed-file",
        "custom.yml",
        "--json",
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["lane"] == "full"
    assert payload["triggers"] == [{"path": "custom.yml", "rule": "config_changed", "lane": "full"}]
    assert payload["unknown_files"] == []


@pytest.mark.parametrize(
    "invalid_path",
    ["../escape.py", "/private/location.py", "C:/private/location.py", "folder/", ""],
)
def test_override_invalid_path_is_fail_closed(tmp_path: Path, invalid_path: str) -> None:
    write_config(tmp_path / "reglane.yml")
    completed = run_cli(
        tmp_path,
        "select",
        "--changed-file",
        invalid_path,
        "--json",
    )
    payload = json_object(completed)
    assert completed.returncode == 1
    assert payload == {
        "schema_version": "1",
        "kind": "selection",
        "result": "FAIL",
        "exit_code": 1,
        "lane": "full",
        "source_mode": "override",
        "changed_files": [],
        "triggers": [],
        "unknown_files": [],
        "errors": ["path_invalid"],
    }


@pytest.mark.parametrize(
    "arguments",
    [
        ("select", "--base", "HEAD"),
        ("select", "--head", "HEAD"),
        ("select", "--base", "HEAD", "--head", "HEAD", "--changed-file", "a.py"),
    ],
)
def test_incompatible_source_flags_are_parser_errors(
    tmp_path: Path,
    arguments: tuple[str, ...],
) -> None:
    completed = run_cli(tmp_path, *arguments)
    assert completed.returncode == 2
    assert completed.stdout == ""
    assert "error:" in completed.stderr


def test_json_is_byte_identical_across_repeated_processes(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    arguments = (
        "select",
        "--changed-file",
        "资料/说明.md",
        "--changed-file",
        "tests/test_资料.py",
        "--json",
    )
    outputs = [run_cli(tmp_path, *arguments).stdout.encode("utf-8") for _ in range(10)]
    assert len(set(outputs)) == 1
    assert outputs[0].endswith(b"\n")
    assert outputs[0].count(b"\n") == 1


def test_text_output_escapes_control_characters(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    completed = run_cli(
        tmp_path,
        "select",
        "--changed-file",
        "docs/line\nbreak.md",
    )
    assert completed.returncode == 0
    assert "line\\nbreak.md" in completed.stdout
    assert len(completed.stdout.splitlines()) == 8


def test_failures_do_not_leak_paths_refs_git_diagnostics_or_environment(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    secret = "REGLANE_PRIVATE_SENTINEL_7f41"
    completed = run_cli(
        tmp_path,
        "select",
        "--base",
        secret,
        "--head",
        "HEAD",
        "--json",
        environment={"REGLANE_TEST_SECRET": secret},
    )
    payload = json.loads(completed.stdout)
    assert completed.returncode == 1
    assert payload["lane"] == "full"
    assert payload["changed_files"] == []
    assert secret not in completed.stdout
    assert str(tmp_path) not in completed.stdout
    assert completed.stderr == ""
