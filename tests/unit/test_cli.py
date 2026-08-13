from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from reglane import cli
from reglane.models import Lane
from reglane.runner_models import RunMode, RunResult, RunStatus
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


def test_non_dry_non_noop_dispatches_execute_mode_runner_contract(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
) -> None:
    called = False

    def execute(arguments: object) -> RunResult:
        nonlocal called
        called = True
        assert arguments.dry_run is False  # type: ignore[attr-defined]
        return RunResult(
            result=RunStatus.PASS,
            exit_code=0,
            mode=RunMode.EXECUTE,
            lane=Lane.FOCUSED,
            checks=(),
            errors=(),
        )

    monkeypatch.setattr(cli, "_run_runner", execute)
    exit_code = cli.main(["run", "--lane", "focused", "--json"])
    captured = capfd.readouterr()
    payload = json.loads(captured.out)

    assert called is True
    assert exit_code == 0
    assert payload["result"] == "PASS"
    assert payload["mode"] == "execute"
    assert captured.err == ""
