from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from tests.support import (
    install_runner_child,
    json_object,
    python_toolchain,
    run_cli,
    write_execution_runner_config,
)


def _repository(tmp_path: Path) -> tuple[Path, Path, str]:
    repository = tmp_path / "repository"
    repository.mkdir()
    install_runner_child(repository)
    toolchain, executable = python_toolchain()
    return repository, toolchain, executable


def _environment(toolchain: Path) -> dict[str, str]:
    return {
        "PATH": os.fspath(toolchain),
        "REGLANE_CLI_SECRET": "must-not-leak",
        "CI_TOKEN": "fake-ci-token-must-not-leak",
    }


def _definition(
    executable: str,
    *arguments: str,
    timeout: int = 5,
) -> dict[str, object]:
    return {
        "argv": [executable, "runner_child.py", *arguments],
        "timeout_seconds": timeout,
    }


@pytest.mark.parametrize(
    ("lane", "expected_ids"),
    [
        ("docs", ["docs_check"]),
        ("syntax", ["syntax_check"]),
        ("focused", ["focused_check"]),
        ("full", ["full_check", "docs_check"]),
    ],
)
def test_cli_real_execute_supports_every_non_noop_lane(
    tmp_path: Path,
    lane: str,
    expected_ids: list[str],
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    checks = {
        "docs_check": _definition(executable, "exit", "0"),
        "syntax_check": _definition(executable, "output", "3", "5", "valid", "0"),
        "focused_check": _definition(executable, "exit", "0"),
        "full_check": _definition(executable, "exit", "0"),
    }
    lanes = {
        "noop": [],
        "docs": ["docs_check"],
        "syntax": ["syntax_check"],
        "focused": ["focused_check"],
        "full": ["full_check", "docs_check"],
    }
    write_execution_runner_config(repository / "reglane-run.yml", checks, lanes=lanes)

    completed = run_cli(
        repository,
        "run",
        "--lane",
        lane,
        "--json",
        environment=_environment(toolchain),
    )
    payload = json_object(completed)

    assert completed.returncode == 0
    assert completed.stderr == ""
    assert payload["result"] == "PASS"
    assert payload["mode"] == "execute"
    assert [check["id"] for check in payload["checks"]] == expected_ids
    assert all(check["status"] == "PASS" for check in payload["checks"])


def test_cli_json_is_one_canonical_payload_without_child_output_or_leakage(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "failure": _definition(
                executable,
                "output",
                "37",
                "41",
                "invalid",
                "9",
            )
        },
    )

    completed = run_cli(
        repository,
        "run",
        "--lane",
        "full",
        "--json",
        environment=_environment(toolchain),
    )
    payload = json_object(completed)

    assert completed.returncode == 1
    assert completed.stderr == ""
    assert completed.stdout.endswith("\n") and completed.stdout.count("\n") == 1
    assert payload["result"] == "FAIL"
    assert payload["checks"][0]["status"] == "FAIL"
    assert payload["checks"][0]["exit_code"] == 9
    assert payload["checks"][0]["stdout"] == {"bytes_captured": 37, "truncated": False}
    assert payload["checks"][0]["stderr"] == {"bytes_captured": 41, "truncated": False}
    prohibited = (
        str(repository),
        str(toolchain),
        executable,
        "runner_child.py",
        "must-not-leak",
        "fake-ci-token-must-not-leak",
        "\ufffd",
    )
    assert not any(value in completed.stdout for value in prohibited)


def test_cli_text_mode_also_suppresses_child_stdout_and_stderr(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "output": _definition(
                executable,
                "output",
                "13",
                "17",
                "valid",
                "0",
            )
        },
    )

    completed = run_cli(
        repository,
        "run",
        "--lane",
        "docs",
        environment=_environment(toolchain),
    )

    assert completed.returncode == 0
    assert "result: PASS" in completed.stdout
    assert '"bytes_captured":13' in completed.stdout
    assert '"bytes_captured":17' in completed.stdout
    assert "o" * 13 not in completed.stdout
    assert "e" * 17 not in completed.stdout
    assert completed.stderr == ""


def test_cli_dry_run_keeps_zero_child_side_effect_after_execution_is_enabled(
    tmp_path: Path,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "sentinel": _definition(
                executable,
                "record-args",
                "dry-run-sentinel.json",
                "must-not-run",
            )
        },
    )

    completed = run_cli(
        repository,
        "run",
        "--lane",
        "full",
        "--dry-run",
        "--json",
        environment=_environment(toolchain),
    )

    assert completed.returncode == 0
    assert json_object(completed)["result"] == "DRY_RUN"
    assert not (repository / "dry-run-sentinel.json").exists()


def test_cli_external_trusted_config_controls_real_execution(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "untrusted": _definition(
                executable,
                "record-args",
                "untrusted-sentinel.json",
                "must-not-run",
            )
        },
    )
    trusted = tmp_path / "trusted-base"
    trusted.mkdir()
    trusted_config = trusted / "reglane-run.yml"
    write_execution_runner_config(
        trusted_config,
        {"trusted": _definition(executable, "exit", "0")},
    )

    completed = run_cli(
        repository,
        "run",
        "--repo",
        str(repository),
        "--config",
        str(trusted_config),
        "--lane",
        "full",
        "--json",
        environment=_environment(toolchain),
    )
    payload = json_object(completed)

    assert completed.returncode == 0
    assert [check["id"] for check in payload["checks"]] == ["trusted"]
    assert not (repository / "untrusted-sentinel.json").exists()


@pytest.mark.parametrize("stream_name", ["stdout", "stderr", "both"])
def test_cli_post_reap_pipe_bound_has_outer_hang_protection(
    tmp_path: Path,
    stream_name: str,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    marker = repository / f"{stream_name}-descendant-finished.txt"
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "pipe": _definition(
                executable,
                "hold-pipe",
                stream_name,
                "1.25",
                marker.name,
            )
        },
    )

    started = time.monotonic()
    completed = run_cli(
        repository,
        "run",
        "--lane",
        "full",
        "--json",
        environment=_environment(toolchain),
        timeout=5,
    )
    elapsed = time.monotonic() - started
    payload = json.loads(completed.stdout)

    assert elapsed < 3
    assert completed.returncode == 0
    if stream_name in {"stdout", "both"}:
        assert payload["checks"][0]["stdout"]["truncated"] is True
    if stream_name in {"stderr", "both"}:
        assert payload["checks"][0]["stderr"]["truncated"] is True
    descendant_deadline = time.monotonic() + 2
    while not marker.exists() and time.monotonic() < descendant_deadline:
        time.sleep(0.02)
    assert marker.read_text(encoding="utf-8") == "finished\n"


def test_cli_timeout_maps_to_expected_operational_exit_one(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"timeout": _definition(executable, "sleep", "10", timeout=1)},
    )

    completed = run_cli(
        repository,
        "run",
        "--lane",
        "docs",
        "--json",
        environment=_environment(toolchain),
        timeout=5,
    )
    payload = json_object(completed)

    assert completed.returncode == 1
    assert payload["exit_code"] == 1
    assert payload["checks"][0]["status"] == "TIMEOUT"
    assert payload["checks"][0]["timed_out"] is True
    assert payload["checks"][0]["error_code"] == "check_timeout"
