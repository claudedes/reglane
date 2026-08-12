"""Canonical JSON v1 and deterministic text rendering."""

from __future__ import annotations

import json
import sys
from typing import Any

from reglane.models import SelectionResult, ValidationResult
from reglane.runner_models import RunResult


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"


def selection_payload(result: SelectionResult) -> dict[str, Any]:
    """Assemble the exact ordered JSON v1 selection object."""

    return {
        "schema_version": "1",
        "kind": "selection",
        "result": result.result,
        "exit_code": result.exit_code,
        "lane": result.lane.value,
        "source_mode": result.source_mode.value,
        "changed_files": list(result.changed_files),
        "triggers": [
            {"path": trigger.path, "rule": trigger.rule, "lane": trigger.lane.value}
            for trigger in result.triggers
        ],
        "unknown_files": list(result.unknown_files),
        "errors": list(result.errors),
    }


def validation_payload(result: ValidationResult) -> dict[str, Any]:
    """Assemble the exact ordered JSON v1 validation object."""

    return {
        "schema_version": "1",
        "kind": "validation",
        "result": result.result,
        "exit_code": result.exit_code,
        "errors": list(result.errors),
    }


def _output_summary_payload(bytes_captured: int, truncated: bool) -> dict[str, Any]:
    return {
        "bytes_captured": bytes_captured,
        "truncated": truncated,
    }


def run_payload(result: RunResult) -> dict[str, Any]:
    """Assemble the exact ordered Runner JSON v1 object."""

    return {
        "schema_version": "1",
        "kind": "run",
        "result": result.result.value,
        "exit_code": result.exit_code,
        "mode": result.mode.value,
        "lane": result.lane.value,
        "checks": [
            {
                "id": check.id,
                "cwd": check.cwd,
                "timeout_seconds": check.timeout_seconds,
                "status": check.status.value,
                "exit_code": check.exit_code,
                "timed_out": check.timed_out,
                "stdout": _output_summary_payload(
                    check.stdout.bytes_captured,
                    check.stdout.truncated,
                ),
                "stderr": _output_summary_payload(
                    check.stderr.bytes_captured,
                    check.stderr.truncated,
                ),
                "error_code": check.error_code,
            }
            for check in result.checks
        ],
        "errors": list(result.errors),
    }


def render_selection_json(result: SelectionResult) -> str:
    return _canonical_json(selection_payload(result))


def render_validation_json(result: ValidationResult) -> str:
    return _canonical_json(validation_payload(result))


def render_run_json(result: RunResult) -> str:
    return _canonical_json(run_payload(result))


def _text_value(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def render_selection_text(result: SelectionResult) -> str:
    """Render a compact summary with JSON-style control-character escaping."""

    triggers = [
        {"path": trigger.path, "rule": trigger.rule, "lane": trigger.lane.value}
        for trigger in result.triggers
    ]
    lines = (
        f"result: {result.result}",
        f"exit_code: {result.exit_code}",
        f"lane: {result.lane.value}",
        f"source_mode: {result.source_mode.value}",
        f"changed_files: {_text_value(list(result.changed_files))}",
        f"triggers: {_text_value(triggers)}",
        f"unknown_files: {_text_value(list(result.unknown_files))}",
        f"errors: {_text_value(list(result.errors))}",
    )
    return "\n".join(lines) + "\n"


def render_validation_text(result: ValidationResult) -> str:
    lines = (
        f"result: {result.result}",
        f"exit_code: {result.exit_code}",
        f"errors: {_text_value(list(result.errors))}",
    )
    return "\n".join(lines) + "\n"


def render_run_text(result: RunResult) -> str:
    """Render only safe, Runner-owned plan and result metadata."""

    payload = run_payload(result)
    lines = (
        f"result: {payload['result']}",
        f"exit_code: {payload['exit_code']}",
        f"mode: {payload['mode']}",
        f"lane: {payload['lane']}",
        f"checks: {_text_value(payload['checks'])}",
        f"errors: {_text_value(payload['errors'])}",
    )
    return "\n".join(lines) + "\n"


def write_stdout(text: str) -> None:
    """Write exact UTF-8 bytes when a binary stdout buffer is available."""

    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        sys.stdout.write(text)
        sys.stdout.flush()
        return
    buffer.write(text.encode("utf-8"))
    buffer.flush()
