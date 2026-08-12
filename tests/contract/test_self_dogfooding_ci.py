from __future__ import annotations

import pytest
import yaml

from tests.support import PROJECT_ROOT, json_object, run_cli


def test_repository_dogfooding_config_validates_through_the_cli() -> None:
    completed = run_cli(
        PROJECT_ROOT,
        "validate-config",
        "--config",
        "reglane.yml",
        "--json",
    )
    assert completed.returncode == 0
    assert completed.stdout == (
        '{"schema_version":"1","kind":"validation","result":"PASS","exit_code":0,"errors":[]}\n'
    )


def test_repository_runner_config_validates_through_noop_dry_run() -> None:
    completed = run_cli(
        PROJECT_ROOT,
        "run",
        "--lane",
        "noop",
        "--dry-run",
        "--json",
        environment={"PATH": ""},
    )
    assert completed.returncode == 0
    assert completed.stdout == (
        '{"schema_version":"1","kind":"run","result":"DRY_RUN","exit_code":0,'
        '"mode":"dry_run","lane":"noop","checks":[],"errors":[]}\n'
    )
    assert completed.stderr == ""


@pytest.mark.parametrize(
    ("changed_file", "lane", "rule", "unknown_files"),
    [
        ("docs/guide.md", "docs", "documentation", []),
        ("README.md", "docs", "documentation", []),
        ("src/reglane/selector.py", "full", "source_code", []),
        ("src/reglane/git.py", "full", "source_code", []),
        ("tests/contract/test_json_contract.py", "focused", "test_suite", []),
        ("examples/reglane.yml", "focused", "example_configuration", []),
        (".github/workflows/ci.yml", "full", "ci_workflows", []),
        ("pyproject.toml", "full", "critical_repository_controls", []),
        ("unclassified/payload.bin", "full", "unknown", ["unclassified/payload.bin"]),
        ("reglane.yml", "full", "config_changed", []),
        ("reglane-run.yml", "full", "unknown", ["reglane-run.yml"]),
    ],
)
def test_repository_dogfooding_config_classifies_declared_paths(
    changed_file: str,
    lane: str,
    rule: str,
    unknown_files: list[str],
) -> None:
    completed = run_cli(
        PROJECT_ROOT,
        "select",
        "--repo",
        ".",
        "--config",
        "reglane.yml",
        "--changed-file",
        changed_file,
        "--json",
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["result"] == "PASS"
    assert payload["lane"] == lane
    assert payload["source_mode"] == "override"
    assert payload["unknown_files"] == unknown_files
    assert payload["triggers"] == [{"path": changed_file, "rule": rule, "lane": lane}]


def test_ci_workflow_is_valid_yaml_and_preserves_dogfooding_guards() -> None:
    workflow = yaml.load(
        (PROJECT_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(workflow, dict)
    assert {"pull_request", "push"}.issubset(workflow["on"])
    assert "pull_request_target" not in workflow["on"]

    jobs = workflow["jobs"]
    selection = jobs["selection"]
    assert selection["outputs"]["lane"] == "${{ steps.select.outputs.lane }}"
    selection_script = selection["steps"][2]["run"]
    assert 'audit_file="$RUNNER_TEMP/reglane-selection.json"' in selection_script
    assert "reglane select --repo . --config reglane.yml --base" in selection_script
    assert '--head "$REGLANE_HEAD_SHA" --json' in selection_script
    assert 'cat "$RUNNER_TEMP/reglane-selection.json"' in selection["steps"][3]["run"]
    assert selection["steps"][4]["with"]["path"] == "${{ runner.temp }}/reglane-selection.json"

    matrix_jobs = [
        name
        for name, definition in jobs.items()
        if isinstance(definition.get("strategy"), dict) and "matrix" in definition["strategy"]
    ]
    assert matrix_jobs == ["full"]
    assert jobs["full"]["strategy"]["matrix"]["os"] == [
        "ubuntu-latest",
        "macos-latest",
        "windows-latest",
    ]
    assert "needs.selection.result != 'success'" in jobs["full"]["if"]
    assert "needs.selection.outputs.lane == 'full'" in jobs["full"]["if"]
    for lane in ("docs", "syntax", "focused", "noop"):
        assert "needs.selection.result == 'success'" in jobs[lane]["if"]
        assert f"needs.selection.outputs.lane == '{lane}'" in jobs[lane]["if"]
