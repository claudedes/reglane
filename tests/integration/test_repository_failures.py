from __future__ import annotations

import subprocess
from pathlib import Path

from tests.support import (
    commit_all,
    git,
    init_repository,
    json_object,
    run_cli,
    write_config,
)


def _assert_fail_closed(
    completed: subprocess.CompletedProcess[str],
    expected_error: str,
    source_mode: str,
) -> None:
    payload = json_object(completed)
    assert completed.returncode == 1
    assert payload["result"] == "FAIL"
    assert payload["exit_code"] == 1
    assert payload["lane"] == "full"
    assert payload["source_mode"] == source_mode
    assert payload["changed_files"] == []
    assert payload["triggers"] == []
    assert payload["unknown_files"] == []
    assert payload["errors"] == [expected_error]


def test_non_git_working_tree_fails_closed(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    completed = run_cli(tmp_path, "select", "--json")
    _assert_fail_closed(completed, "git_repository_invalid", "working_tree")


def test_missing_git_executable_fails_closed(tmp_path: Path) -> None:
    write_config(tmp_path / "reglane.yml")
    completed = run_cli(tmp_path, "select", "--json", environment={"PATH": ""})
    _assert_fail_closed(completed, "git_not_found", "working_tree")


def test_missing_repository_directory_fails_closed(tmp_path: Path) -> None:
    completed = run_cli(
        tmp_path,
        "select",
        "--repo",
        str(tmp_path / "missing"),
        "--json",
    )
    _assert_fail_closed(completed, "repo_invalid", "working_tree")


def test_bare_repository_fails_closed(tmp_path: Path) -> None:
    repository = tmp_path / "bare.git"
    repository.mkdir()
    git(repository, "init", "--bare", "--quiet")
    completed = run_cli(tmp_path, "select", "--repo", str(repository), "--json")
    _assert_fail_closed(completed, "git_bare_repository", "working_tree")


def test_unborn_repository_fails_closed_instead_of_noop(tmp_path: Path) -> None:
    repository = init_repository(tmp_path / "unborn")
    write_config(repository / "reglane.yml")
    completed = run_cli(repository, "select", "--json")
    _assert_fail_closed(completed, "git_head_invalid", "working_tree")


def test_invalid_paired_ref_fails_closed_without_fallback(tmp_path: Path) -> None:
    repository = init_repository(tmp_path / "repository")
    write_config(repository / "reglane.yml")
    commit_all(repository, "baseline")
    completed = run_cli(
        repository,
        "select",
        "--base",
        "missing-ref",
        "--head",
        "HEAD",
        "--json",
    )
    _assert_fail_closed(completed, "git_ref_invalid", "range")


def test_ref_beginning_with_dash_is_rejected_before_git(tmp_path: Path) -> None:
    repository = init_repository(tmp_path / "repository")
    write_config(repository / "reglane.yml")
    commit_all(repository, "baseline")
    completed = run_cli(
        repository,
        "select",
        "--base=--dangerous",
        "--head",
        "HEAD",
        "--json",
    )
    _assert_fail_closed(completed, "git_ref_invalid", "range")


def test_invalid_configuration_fails_selection_closed(tmp_path: Path) -> None:
    repository = init_repository(tmp_path / "repository")
    (repository / "reglane.yml").write_text("version: [\n", encoding="utf-8")
    commit_all(repository, "invalid config fixture")
    completed = run_cli(repository, "select", "--json")
    _assert_fail_closed(completed, "config_invalid_yaml", "working_tree")


def test_missing_configuration_fails_selection_closed(tmp_path: Path) -> None:
    repository = init_repository(tmp_path / "repository")
    (repository / "tracked.txt").write_text("fixture\n", encoding="utf-8")
    commit_all(repository, "baseline without config")
    completed = run_cli(repository, "select", "--json")
    _assert_fail_closed(completed, "config_unreadable", "working_tree")
