from __future__ import annotations

from pathlib import Path

import pytest

from reglane.errors import ErrorCode, OperationalError
from reglane.models import ChangeSet, Configuration, Lane, Rule, SourceMode
from reglane.output import render_selection_json
from reglane.selector import fail_closed, run_selection, select_change_set
from tests.support import write_config


@pytest.fixture
def configuration() -> Configuration:
    return Configuration(
        version=1,
        rules=(
            Rule(name="docs", lane=Lane.DOCS, prefixes=("docs/",), patterns=("*.md",)),
            Rule(name="python", lane=Lane.SYNTAX, prefixes=("src/",), suffixes=(".py",)),
            Rule(name="tests", lane=Lane.FOCUSED, prefixes=("tests/",)),
            Rule(name="critical", lane=Lane.FULL, paths=("critical.lock",)),
        ),
    )


def _changes(*paths: str, mode: SourceMode = SourceMode.OVERRIDE) -> ChangeSet:
    return ChangeSet(files=tuple(sorted(set(paths))), base=None, head=None, source_mode=mode)


@pytest.mark.parametrize(
    ("paths", "lane"),
    [
        (("docs/guide.md",), Lane.DOCS),
        (("src/main.py",), Lane.SYNTAX),
        (("docs/guide.md", "src/main.py"), Lane.SYNTAX),
        (("src/main.py", "tests/test_main.py"), Lane.FOCUSED),
        (("docs/guide.md", "critical.lock"), Lane.FULL),
    ],
)
def test_highest_lane_is_selected(
    configuration: Configuration,
    paths: tuple[str, ...],
    lane: Lane,
) -> None:
    result = select_change_set(configuration, _changes(*paths), config_relative_path=None)
    assert result.result == "PASS"
    assert result.lane is lane


def test_one_trigger_is_emitted_for_each_matching_rule(configuration: Configuration) -> None:
    result = select_change_set(
        configuration,
        _changes("tests/test_selector.py"),
        config_relative_path=None,
    )
    assert [(trigger.rule, trigger.lane) for trigger in result.triggers] == [
        ("python", Lane.SYNTAX),
        ("tests", Lane.FOCUSED),
    ]
    assert result.lane is Lane.FOCUSED


def test_unknown_path_is_full_and_reported(configuration: Configuration) -> None:
    result = select_change_set(
        configuration,
        _changes("mystery/data.bin"),
        config_relative_path=None,
    )
    assert result.lane is Lane.FULL
    assert result.unknown_files == ("mystery/data.bin",)
    assert result.triggers[0].rule == "unknown"


def test_empty_success_is_noop(configuration: Configuration) -> None:
    result = select_change_set(configuration, _changes(), config_relative_path=None)
    assert result.result == "PASS"
    assert result.lane is Lane.NOOP
    assert result.changed_files == result.triggers == result.unknown_files == ()


def test_configuration_change_uses_only_builtin_full_trigger(
    configuration: Configuration,
) -> None:
    result = select_change_set(
        configuration,
        _changes("reglane.yml"),
        config_relative_path="reglane.yml",
    )
    assert result.lane is Lane.FULL
    assert [(trigger.rule, trigger.lane) for trigger in result.triggers] == [
        ("config_changed", Lane.FULL)
    ]
    assert result.unknown_files == ()


def test_triggers_and_unknown_files_are_stably_sorted(configuration: Configuration) -> None:
    result = select_change_set(
        configuration,
        _changes("z.bin", "tests/z.py", "a.bin"),
        config_relative_path=None,
    )
    assert result.changed_files == ("a.bin", "tests/z.py", "z.bin")
    assert result.unknown_files == ("a.bin", "z.bin")
    assert [
        (trigger.path, trigger.lane.rank, trigger.rule) for trigger in result.triggers
    ] == sorted((trigger.path, trigger.lane.rank, trigger.rule) for trigger in result.triggers)


def test_rule_order_cannot_change_result_or_json(configuration: Configuration) -> None:
    changes = _changes("tests/example.py", "docs/guide.md")
    first = select_change_set(configuration, changes, config_relative_path=None)
    reversed_config = Configuration(version=1, rules=tuple(reversed(configuration.rules)))
    second = select_change_set(reversed_config, changes, config_relative_path=None)
    assert first == second
    assert render_selection_json(first).encode() == render_selection_json(second).encode()


def test_fail_closed_never_exposes_partial_state() -> None:
    result = fail_closed(
        SourceMode.WORKING_TREE,
        ErrorCode.PATH_INVALID,
        ErrorCode.GIT_COLLECTION_FAILED,
        ErrorCode.PATH_INVALID,
    )
    assert result.result == "FAIL"
    assert result.exit_code == 1
    assert result.lane is Lane.FULL
    assert result.changed_files == result.triggers == result.unknown_files == ()
    assert result.errors == ("git_collection_failed", "path_invalid")


def test_git_collection_failure_is_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_config(tmp_path / "reglane.yml")
    monkeypatch.setattr("reglane.selector.git.discover_worktree", lambda _repo: tmp_path)

    def fail_collection(_root: Path) -> ChangeSet:
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)

    monkeypatch.setattr("reglane.selector.git.collect_working_tree_changes", fail_collection)
    result = run_selection(
        repo=str(tmp_path),
        config_value="reglane.yml",
        source_mode=SourceMode.WORKING_TREE,
    )
    assert result.result == "FAIL"
    assert result.lane is Lane.FULL
    assert result.errors == ("git_collection_failed",)


@pytest.mark.parametrize(
    "invalid_path",
    ["", "../escape.py", "/absolute.py", "directory/", "nul\x00file.py"],
)
def test_override_invalid_paths_fail_closed(tmp_path: Path, invalid_path: str) -> None:
    write_config(tmp_path / "reglane.yml")
    result = run_selection(
        repo=str(tmp_path),
        config_value="reglane.yml",
        source_mode=SourceMode.OVERRIDE,
        changed_files=("docs/valid.md", invalid_path),
    )
    assert result.result == "FAIL"
    assert result.lane is Lane.FULL
    assert result.changed_files == ()
    assert result.errors == ("path_invalid",)
