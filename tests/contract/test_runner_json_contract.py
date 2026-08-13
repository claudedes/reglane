from __future__ import annotations

import json
from pathlib import Path

from reglane.errors import RUNNER_ERROR_CODES
from reglane.models import Lane
from reglane.output import render_run_json
from reglane.runner_models import (
    CheckResult,
    CheckStatus,
    OutputSummary,
    RunMode,
    RunResult,
    RunStatus,
)

FIXTURES = Path(__file__).with_name("fixtures")


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def _summary() -> OutputSummary:
    return OutputSummary(bytes_captured=0, truncated=False)


def _focused_dry_run() -> RunResult:
    return RunResult(
        result=RunStatus.DRY_RUN,
        exit_code=0,
        mode=RunMode.DRY_RUN,
        lane=Lane.FOCUSED,
        checks=(
            CheckResult(
                id="config",
                cwd=".",
                timeout_seconds=120,
                status=CheckStatus.PLANNED,
                exit_code=None,
                timed_out=False,
                stdout=_summary(),
                stderr=_summary(),
                error_code=None,
            ),
            CheckResult(
                id="unit",
                cwd="tests",
                timeout_seconds=300,
                status=CheckStatus.PLANNED,
                exit_code=None,
                timed_out=False,
                stdout=_summary(),
                stderr=_summary(),
                error_code=None,
            ),
        ),
        errors=(),
    )


def test_runner_dry_run_payload_is_pinned_byte_for_byte() -> None:
    assert render_run_json(_focused_dry_run()).encode("utf-8") == _fixture(
        "runner_dry_run_focused.json"
    )


def test_runner_preflight_failure_payload_is_pinned_byte_for_byte() -> None:
    result = RunResult(
        result=RunStatus.FAIL,
        exit_code=1,
        mode=RunMode.DRY_RUN,
        lane=Lane.FOCUSED,
        checks=(
            CheckResult(
                id="config",
                cwd=".",
                timeout_seconds=120,
                status=CheckStatus.NOT_RUN,
                exit_code=None,
                timed_out=False,
                stdout=_summary(),
                stderr=_summary(),
                error_code="not_run_preflight",
            ),
            CheckResult(
                id="unit",
                cwd="tests",
                timeout_seconds=300,
                status=CheckStatus.ERROR,
                exit_code=None,
                timed_out=False,
                stdout=_summary(),
                stderr=_summary(),
                error_code="executable_not_found",
            ),
        ),
        errors=("executable_not_found",),
    )
    assert render_run_json(result).encode("utf-8") == _fixture("runner_preflight_failure.json")


def test_runner_execute_failure_payload_is_pinned_byte_for_byte() -> None:
    result = RunResult(
        result=RunStatus.FAIL,
        exit_code=1,
        mode=RunMode.EXECUTE,
        lane=Lane.DOCS,
        checks=(
            CheckResult(
                id="config",
                cwd=".",
                timeout_seconds=120,
                status=CheckStatus.FAIL,
                exit_code=1,
                timed_out=False,
                stdout=OutputSummary(bytes_captured=32, truncated=False),
                stderr=OutputSummary(bytes_captured=64, truncated=False),
                error_code="check_exit_nonzero",
            ),
        ),
        errors=("check_exit_nonzero",),
    )
    assert render_run_json(result).encode("utf-8") == _fixture("runner_execute_failure.json")


def test_runner_json_field_sets_and_order_are_exact() -> None:
    payload = json.loads(_fixture("runner_dry_run_focused.json"))
    assert list(payload) == [
        "schema_version",
        "kind",
        "result",
        "exit_code",
        "mode",
        "lane",
        "checks",
        "errors",
    ]
    assert list(payload["checks"][0]) == [
        "id",
        "cwd",
        "timeout_seconds",
        "status",
        "exit_code",
        "timed_out",
        "stdout",
        "stderr",
        "error_code",
    ]
    assert list(payload["checks"][0]["stdout"]) == ["bytes_captured", "truncated"]
    assert list(payload["checks"][0]["stderr"]) == ["bytes_captured", "truncated"]


def test_runner_dry_run_rendering_is_canonical_and_does_not_serialize_argv() -> None:
    outputs = {render_run_json(_focused_dry_run()).encode("utf-8") for _ in range(100)}
    assert outputs == {_fixture("runner_dry_run_focused.json")}
    payload = next(iter(outputs))
    assert payload.endswith(b"\n") and payload.count(b"\n") == 1
    assert b"argv" not in payload
    assert b"trusted-tool" not in payload


def test_runner_enum_value_sets_are_locked() -> None:
    assert [mode.value for mode in RunMode] == ["execute", "dry_run"]
    assert [status.value for status in RunStatus] == ["PASS", "FAIL", "DRY_RUN"]
    assert [status.value for status in CheckStatus] == [
        "PASS",
        "FAIL",
        "TIMEOUT",
        "ERROR",
        "PLANNED",
        "NOT_RUN",
    ]


def test_runner_error_code_set_is_closed_and_exact() -> None:
    assert {
        "repo_invalid",
        "runner_config_unreadable",
        "runner_config_path_invalid",
        "runner_config_too_large",
        "runner_config_invalid_yaml",
        "runner_config_invalid_schema",
        "environment_invalid",
        "check_cwd_invalid",
        "executable_not_found",
        "executable_untrusted",
        "process_spawn_failed",
        "process_terminated",
        "check_exit_nonzero",
        "check_timeout",
        "timeout_termination_failed",
        "output_capture_failed",
        "not_run_preflight",
        "not_run_timeout_termination",
        "not_run_internal",
        "internal_error",
    } == RUNNER_ERROR_CODES
