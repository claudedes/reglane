"""Canonical JSON v1 and deterministic text rendering."""

from __future__ import annotations

import json
import sys
from typing import Any

from reglane.models import SelectionResult, ValidationResult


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


def render_selection_json(result: SelectionResult) -> str:
    return _canonical_json(selection_payload(result))


def render_validation_json(result: ValidationResult) -> str:
    return _canonical_json(validation_payload(result))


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


def write_stdout(text: str) -> None:
    """Write exact UTF-8 bytes when a binary stdout buffer is available."""

    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        sys.stdout.write(text)
        sys.stdout.flush()
        return
    buffer.write(text.encode("utf-8"))
    buffer.flush()
