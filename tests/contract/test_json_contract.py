from __future__ import annotations

import json
from pathlib import Path

import pytest

from reglane.models import (
    ChangeSet,
    Configuration,
    Lane,
    MatchedRule,
    Rule,
    SelectionResult,
    SourceMode,
    ValidationResult,
)
from reglane.output import (
    render_selection_json,
    render_selection_text,
    render_validation_json,
)
from reglane.selector import fail_closed, select_change_set

FIXTURES = Path(__file__).with_name("fixtures")


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@pytest.mark.parametrize(
    ("name", "result"),
    [
        (
            "selection_docs.json",
            SelectionResult(
                result="PASS",
                exit_code=0,
                lane=Lane.DOCS,
                source_mode=SourceMode.WORKING_TREE,
                changed_files=("docs/guide.md",),
                triggers=(MatchedRule("docs/guide.md", "docs_content", Lane.DOCS),),
                unknown_files=(),
                errors=(),
            ),
        ),
        (
            "selection_focused.json",
            SelectionResult(
                result="PASS",
                exit_code=0,
                lane=Lane.FOCUSED,
                source_mode=SourceMode.RANGE,
                changed_files=(".github/workflows/ci.yml", "pyproject.toml"),
                triggers=(
                    MatchedRule(".github/workflows/ci.yml", "ci_workflows", Lane.FOCUSED),
                    MatchedRule("pyproject.toml", "project_metadata", Lane.FOCUSED),
                ),
                unknown_files=(),
                errors=(),
            ),
        ),
        (
            "selection_unknown.json",
            SelectionResult(
                result="PASS",
                exit_code=0,
                lane=Lane.FULL,
                source_mode=SourceMode.OVERRIDE,
                changed_files=("mystery/unknown.bin",),
                triggers=(MatchedRule("mystery/unknown.bin", "unknown", Lane.FULL),),
                unknown_files=("mystery/unknown.bin",),
                errors=(),
            ),
        ),
        (
            "selection_noop.json",
            SelectionResult(
                result="PASS",
                exit_code=0,
                lane=Lane.NOOP,
                source_mode=SourceMode.WORKING_TREE,
                changed_files=(),
                triggers=(),
                unknown_files=(),
                errors=(),
            ),
        ),
        (
            "selection_failure.json",
            fail_closed(SourceMode.WORKING_TREE, "git_collection_failed"),
        ),
    ],
)
def test_selection_payloads_are_pinned_byte_for_byte(
    name: str,
    result: SelectionResult,
) -> None:
    assert render_selection_json(result).encode("utf-8") == _fixture(name)


@pytest.mark.parametrize(
    ("name", "result"),
    [
        (
            "validation_pass.json",
            ValidationResult(result="PASS", exit_code=0, errors=()),
        ),
        (
            "validation_failure.json",
            ValidationResult(
                result="FAIL",
                exit_code=1,
                errors=("config_invalid_schema",),
            ),
        ),
    ],
)
def test_validation_payloads_are_pinned_byte_for_byte(
    name: str,
    result: ValidationResult,
) -> None:
    assert render_validation_json(result).encode("utf-8") == _fixture(name)


def test_selection_top_level_and_trigger_field_order_is_exact() -> None:
    payload = json.loads(_fixture("selection_docs.json"))
    assert list(payload) == [
        "schema_version",
        "kind",
        "result",
        "exit_code",
        "lane",
        "source_mode",
        "changed_files",
        "triggers",
        "unknown_files",
        "errors",
    ]
    assert list(payload["triggers"][0]) == ["path", "rule", "lane"]


def test_validation_top_level_field_order_and_set_is_exact() -> None:
    payload = json.loads(_fixture("validation_pass.json"))
    assert list(payload) == ["schema_version", "kind", "result", "exit_code", "errors"]


@pytest.mark.parametrize("fixture_name", ["selection_noop.json", "selection_failure.json"])
def test_unknown_files_is_required_even_when_empty(fixture_name: str) -> None:
    assert "unknown_files" in json.loads(_fixture(fixture_name))


@pytest.mark.parametrize("source_mode", list(SourceMode))
def test_source_mode_value_set_is_locked(source_mode: SourceMode) -> None:
    result = SelectionResult(
        result="PASS",
        exit_code=0,
        lane=Lane.NOOP,
        source_mode=source_mode,
        changed_files=(),
        triggers=(),
        unknown_files=(),
        errors=(),
    )
    assert json.loads(render_selection_json(result))["source_mode"] == source_mode.value


def test_lane_value_set_and_fixed_order_are_locked() -> None:
    assert [(lane.value, lane.rank) for lane in Lane] == [
        ("noop", 0),
        ("docs", 1),
        ("syntax", 2),
        ("focused", 3),
        ("full", 4),
    ]


def test_rule_list_order_cannot_change_contract_bytes() -> None:
    rules = (
        Rule(name="low", lane=Lane.DOCS, suffixes=(".py",)),
        Rule(name="high", lane=Lane.FOCUSED, paths=("tests/example.py",)),
    )
    changes = ChangeSet(
        files=("tests/example.py",),
        base=None,
        head=None,
        source_mode=SourceMode.OVERRIDE,
    )
    first = select_change_set(
        Configuration(version=1, rules=rules),
        changes,
        config_relative_path=None,
    )
    second = select_change_set(
        Configuration(version=1, rules=tuple(reversed(rules))),
        changes,
        config_relative_path=None,
    )
    assert render_selection_json(first).encode() == render_selection_json(second).encode()


def test_unicode_is_utf8_and_not_ascii_escaped() -> None:
    result = SelectionResult(
        result="PASS",
        exit_code=0,
        lane=Lane.DOCS,
        source_mode=SourceMode.OVERRIDE,
        changed_files=("文档/说明.md",),
        triggers=(MatchedRule("文档/说明.md", "docs", Lane.DOCS),),
        unknown_files=(),
        errors=(),
    )
    encoded = render_selection_json(result).encode("utf-8")
    assert "文档/说明.md".encode() in encoded
    assert b"\\u" not in encoded
    assert encoded.endswith(b"\n") and encoded.count(b"\n") == 1


def test_repeated_json_rendering_is_byte_identical() -> None:
    expected = _fixture("selection_docs.json")
    result = SelectionResult(
        result="PASS",
        exit_code=0,
        lane=Lane.DOCS,
        source_mode=SourceMode.WORKING_TREE,
        changed_files=("docs/guide.md",),
        triggers=(MatchedRule("docs/guide.md", "docs_content", Lane.DOCS),),
        unknown_files=(),
        errors=(),
    )
    assert {render_selection_json(result).encode("utf-8") for _ in range(100)} == {expected}


def test_text_output_escapes_control_characters() -> None:
    result = SelectionResult(
        result="PASS",
        exit_code=0,
        lane=Lane.FULL,
        source_mode=SourceMode.OVERRIDE,
        changed_files=("docs/line\nbreak.md",),
        triggers=(MatchedRule("docs/line\nbreak.md", "unknown", Lane.FULL),),
        unknown_files=("docs/line\nbreak.md",),
        errors=(),
    )
    rendered = render_selection_text(result)
    assert "line\\nbreak.md" in rendered
    assert "line\nbreak.md" not in rendered
    assert len(rendered.splitlines()) == 8
