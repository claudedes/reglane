from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.support import json_object, make_trusted_toolchain, run_cli, write_runner_config


def _repository_with_runner_config(tmp_path: Path) -> tuple[Path, Path, str]:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "tests").mkdir()
    toolchain, executable = make_trusted_toolchain(tmp_path)
    write_runner_config(repository / "reglane-run.yml", executable=executable)
    return repository, toolchain, executable


def _environment(toolchain: Path) -> dict[str, str]:
    return {
        "PATH": str(toolchain),
        "REGLANE_RUNNER_SECRET": "runner-secret-must-not-leak",
        "CI_TOKEN": "must-not-reach-checks",
    }


@pytest.mark.parametrize(
    ("lane", "check_ids"),
    [
        ("docs", ["config"]),
        ("syntax", ["config"]),
        ("focused", ["config", "unit"]),
        ("full", ["config", "unit"]),
    ],
)
def test_run_dry_run_cli_resolves_each_explicit_lane(
    tmp_path: Path,
    lane: str,
    check_ids: list[str],
) -> None:
    repository, toolchain, _executable = _repository_with_runner_config(tmp_path)
    completed = run_cli(
        repository,
        "run",
        "--lane",
        lane,
        "--dry-run",
        "--json",
        environment=_environment(toolchain),
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert completed.stderr == ""
    assert payload["kind"] == "run"
    assert payload["result"] == "DRY_RUN"
    assert payload["mode"] == "dry_run"
    assert payload["lane"] == lane
    assert [check["id"] for check in payload["checks"]] == check_ids
    assert all(check["status"] == "PLANNED" for check in payload["checks"])


def test_noop_dry_run_succeeds_without_path(tmp_path: Path) -> None:
    repository, _toolchain, _executable = _repository_with_runner_config(tmp_path)
    completed = run_cli(
        repository,
        "run",
        "--lane",
        "noop",
        "--dry-run",
        "--json",
        environment={"PATH": ""},
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload == {
        "schema_version": "1",
        "kind": "run",
        "result": "DRY_RUN",
        "exit_code": 0,
        "mode": "dry_run",
        "lane": "noop",
        "checks": [],
        "errors": [],
    }


def test_runner_cli_dry_run_is_canonical_for_fixed_preflight_state_and_private(
    tmp_path: Path,
) -> None:
    repository, toolchain, executable = _repository_with_runner_config(tmp_path)
    arguments = ("run", "--lane", "focused", "--dry-run", "--json")
    outputs = [
        run_cli(repository, *arguments, environment=_environment(toolchain)).stdout.encode("utf-8")
        for _ in range(10)
    ]
    assert len(set(outputs)) == 1
    assert outputs[0].endswith(b"\n") and outputs[0].count(b"\n") == 1
    text = outputs[0].decode("utf-8")
    assert str(repository) not in text
    assert str(toolchain) not in text
    assert executable not in text
    assert "runner-secret-must-not-leak" not in text
    assert "must-not-reach-checks" not in text


def test_explicit_external_trusted_config_controls_dry_run_plan(tmp_path: Path) -> None:
    repository = tmp_path / "untrusted-repository"
    repository.mkdir()
    (repository / "tests").mkdir()
    toolchain, executable = make_trusted_toolchain(tmp_path)
    write_runner_config(repository / "reglane-run.yml", executable="missing-untrusted-tool")

    trusted_directory = tmp_path / "trusted-base"
    trusted_directory.mkdir()
    trusted_config = trusted_directory / "reglane-run.yml"
    write_runner_config(trusted_config, executable=executable)
    completed = run_cli(
        repository,
        "run",
        "--repo",
        str(repository),
        "--config",
        str(trusted_config),
        "--lane",
        "docs",
        "--dry-run",
        "--json",
        environment=_environment(toolchain),
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["result"] == "DRY_RUN"
    assert [check["id"] for check in payload["checks"]] == ["config"]


def test_missing_explicit_trusted_config_never_falls_back_to_repository_copy(
    tmp_path: Path,
) -> None:
    repository, toolchain, _executable = _repository_with_runner_config(tmp_path)
    completed = run_cli(
        repository,
        "run",
        "--config",
        str(tmp_path / "missing-trusted-config.yml"),
        "--lane",
        "docs",
        "--dry-run",
        "--json",
        environment=_environment(toolchain),
    )
    payload = json_object(completed)
    assert completed.returncode == 1
    assert payload["checks"] == []
    assert payload["errors"] == ["runner_config_unreadable"]


def test_non_dry_non_noop_cli_returns_real_execution_result(tmp_path: Path) -> None:
    repository, toolchain, _executable = _repository_with_runner_config(tmp_path)
    completed = run_cli(
        repository,
        "run",
        "--lane",
        "docs",
        "--json",
        environment=_environment(toolchain),
    )
    payload = json_object(completed)
    assert completed.returncode == 1
    assert completed.stderr == ""
    assert payload["mode"] == "execute"
    assert payload["checks"][0]["status"] == "ERROR"
    assert payload["checks"][0]["error_code"] == "process_spawn_failed"


def test_noop_execute_succeeds_without_path(tmp_path: Path) -> None:
    repository, _toolchain, _executable = _repository_with_runner_config(tmp_path)
    completed = run_cli(
        repository,
        "run",
        "--lane",
        "noop",
        "--json",
        environment={"PATH": ""},
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["result"] == "PASS"
    assert payload["mode"] == "execute"
    assert payload["lane"] == "noop"
    assert payload["checks"] == []
    assert payload["errors"] == []
    assert completed.stderr == ""


@pytest.mark.parametrize(
    "arguments",
    [
        ("run", "--lane", "docs", "--base", "HEAD"),
        ("run", "--lane", "docs", "--changed-file", "docs/guide.md"),
        ("run", "--lane", "docs", "--shell"),
        ("run", "--lane", "unknown", "--dry-run"),
    ],
)
def test_run_rejects_selection_and_execution_flags_at_parse_time(
    tmp_path: Path,
    arguments: tuple[str, ...],
) -> None:
    completed = run_cli(tmp_path, *arguments)
    assert completed.returncode == 2
    assert completed.stdout == ""
    assert "error:" in completed.stderr


def test_runner_text_output_never_contains_argv_or_environment_values(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository_with_runner_config(tmp_path)
    completed = run_cli(
        repository,
        "run",
        "--lane",
        "focused",
        "--dry-run",
        environment=_environment(toolchain),
    )
    assert completed.returncode == 0
    assert "result: DRY_RUN" in completed.stdout
    assert executable not in completed.stdout
    assert str(repository) not in completed.stdout
    assert "runner-secret-must-not-leak" not in completed.stdout
    assert completed.stderr == ""


def test_invalid_runner_config_is_json_fail_closed_without_path_leakage(tmp_path: Path) -> None:
    repository, toolchain, _executable = _repository_with_runner_config(tmp_path)
    config = repository / "reglane-run.yml"
    config.write_text("version: [\n", encoding="utf-8")
    completed = run_cli(
        repository,
        "run",
        "--lane",
        "docs",
        "--dry-run",
        "--json",
        environment=_environment(toolchain),
    )
    payload = json.loads(completed.stdout)
    assert completed.returncode == 1
    assert payload["result"] == "FAIL"
    assert payload["checks"] == []
    assert payload["errors"] == ["runner_config_invalid_yaml"]
    assert str(repository) not in completed.stdout
    assert str(toolchain) not in completed.stdout


def test_invalid_runner_repository_is_json_fail_closed(tmp_path: Path) -> None:
    missing = tmp_path / "missing-repository"
    completed = run_cli(
        tmp_path,
        "run",
        "--repo",
        str(missing),
        "--lane",
        "docs",
        "--dry-run",
        "--json",
    )
    payload = json_object(completed)
    assert completed.returncode == 1
    assert payload["checks"] == []
    assert payload["errors"] == ["repo_invalid"]
    assert str(missing) not in completed.stdout
