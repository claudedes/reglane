from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from reglane import cli
from tests.support import make_trusted_toolchain, write_runner_config


def test_unexpected_select_failure_is_json_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    def unexpected(**_arguments: object) -> object:
        raise RuntimeError("sensitive internal detail")

    monkeypatch.setattr(cli, "run_selection", unexpected)
    exit_code = cli.main(["select", "--changed-file", "safe.py", "--json"])
    captured = capfd.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 3
    assert payload["result"] == "FAIL"
    assert payload["lane"] == "full"
    assert payload["source_mode"] == "override"
    assert payload["errors"] == ["internal_error"]
    assert "sensitive internal detail" not in captured.out
    assert captured.err == ""


def test_unexpected_validation_failure_uses_validation_contract(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "_run_validation", lambda _arguments: 1 / 0)
    exit_code = cli.main(["validate-config", "--json"])
    captured = capfd.readouterr()
    assert exit_code == 3
    assert json.loads(captured.out) == {
        "schema_version": "1",
        "kind": "validation",
        "result": "FAIL",
        "exit_code": 3,
        "errors": ["internal_error"],
    }


def test_unexpected_runner_failure_uses_the_runner_contract(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    def unexpected(_arguments: object) -> object:
        raise RuntimeError("sensitive runner detail")

    monkeypatch.setattr(cli, "_run_runner", unexpected)
    exit_code = cli.main(["run", "--lane", "docs", "--dry-run", "--json"])
    captured = capfd.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 3
    assert payload["kind"] == "run"
    assert payload["mode"] == "dry_run"
    assert payload["lane"] == "docs"
    assert payload["result"] == "FAIL"
    assert payload["errors"] == ["internal_error"]
    assert "sensitive runner detail" not in captured.out
    assert captured.err == ""


def test_dry_run_intercepts_zero_subprocess_creations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "tests").mkdir()
    toolchain, executable = make_trusted_toolchain(tmp_path)
    write_runner_config(repository / "reglane-run.yml", executable=executable)
    monkeypatch.setenv("PATH", str(toolchain))

    starts = 0

    def prohibited(*_arguments: object, **_kwargs: object) -> object:
        nonlocal starts
        starts += 1
        raise AssertionError("dry-run must not create a subprocess")

    monkeypatch.setattr(subprocess, "Popen", prohibited)
    monkeypatch.setattr(subprocess, "run", prohibited)
    exit_code = cli.main(
        [
            "run",
            "--repo",
            str(repository),
            "--config",
            "reglane-run.yml",
            "--lane",
            "focused",
            "--dry-run",
            "--json",
        ]
    )
    payload = json.loads(capfd.readouterr().out)
    assert exit_code == 0
    assert payload["result"] == "DRY_RUN"
    assert starts == 0


def test_non_dry_non_noop_is_usage_error_before_runner_contract(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    starts = 0

    def prohibited(*_arguments: object, **_kwargs: object) -> object:
        nonlocal starts
        starts += 1
        raise AssertionError("PR #4 must not create a subprocess")

    def runner_must_not_be_called(_arguments: object) -> object:
        raise AssertionError("usage rejection must precede Runner RunResult construction")

    monkeypatch.setattr(subprocess, "Popen", prohibited)
    monkeypatch.setattr(subprocess, "run", prohibited)
    monkeypatch.setattr(cli, "_run_runner", runner_must_not_be_called)
    with pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "run",
                "--repo",
                str(tmp_path / "not-read"),
                "--lane",
                "focused",
                "--json",
            ]
        )
    captured = capfd.readouterr()
    assert raised.value.code == 2
    assert captured.out == ""
    assert "usage:" in captured.err
    assert "--dry-run is required for non-noop lanes" in captured.err
    assert starts == 0
