from __future__ import annotations

import os
from pathlib import Path

import pytest

from reglane.git import collect_range_changes
from tests.support import (
    commit_all,
    git,
    init_repository,
    json_object,
    run_cli,
    write_config,
    write_text,
)


def _baseline_repository(tmp_path: Path) -> tuple[Path, str]:
    repository = init_repository(tmp_path / "repository")
    write_config(repository / "reglane.yml")
    write_text(repository / ".gitignore", "*.ignored\n")
    write_text(repository / "docs/guide.md", "first\n")
    write_text(repository / "src/deleted.py", "deleted content\n")
    write_text(repository / "src/staged.py", "staged first\n")
    write_text(repository / "tests/risky.py", "rename source\n")
    return repository, commit_all(repository, "baseline")


def test_range_collects_git_add_modify_delete_and_both_rename_paths(tmp_path: Path) -> None:
    repository, base = _baseline_repository(tmp_path)
    write_text(repository / "docs/guide.md", "second\n")
    write_text(repository / "src/added.py", "new and distinct\n")
    (repository / "src/deleted.py").unlink()
    git(repository, "mv", "tests/risky.py", "docs/risky.md")
    head = commit_all(repository, "A M D R")

    changes = collect_range_changes(repository, base=base, head=head)
    assert changes.files == (
        "docs/guide.md",
        "docs/risky.md",
        "src/added.py",
        "src/deleted.py",
        "tests/risky.py",
    )

    completed = run_cli(
        repository,
        "select",
        "--base",
        base,
        "--head",
        head,
        "--json",
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["source_mode"] == "range"
    assert payload["changed_files"] == list(changes.files)
    assert payload["lane"] == "focused"
    assert {trigger["path"] for trigger in payload["triggers"]} == set(changes.files)


def test_range_uses_committed_trees_and_excludes_working_state(tmp_path: Path) -> None:
    repository, base = _baseline_repository(tmp_path)
    write_text(repository / "docs/guide.md", "committed change\n")
    head = commit_all(repository, "range head")
    write_text(repository / "src/staged.py", "working only\n")
    write_text(repository / "tests/untracked.py", "working only\n")

    completed = run_cli(
        repository,
        "select",
        "--base",
        base,
        "--head",
        head,
        "--json",
    )
    payload = json_object(completed)
    assert payload["changed_files"] == ["docs/guide.md"]
    assert payload["lane"] == "docs"


def test_working_tree_unions_staged_unstaged_and_untracked_but_not_ignored(
    tmp_path: Path,
) -> None:
    repository, _base = _baseline_repository(tmp_path)
    write_text(repository / "src/staged.py", "staged second\n")
    git(repository, "add", "src/staged.py")
    write_text(repository / "docs/guide.md", "unstaged second\n")
    write_text(repository / "tests/untracked.py", "untracked\n")
    write_text(repository / "scratch.ignored", "ignored\n")

    completed = run_cli(repository, "select", "--json")
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["source_mode"] == "working_tree"
    assert payload["changed_files"] == [
        "docs/guide.md",
        "src/staged.py",
        "tests/untracked.py",
    ]
    assert "scratch.ignored" not in payload["changed_files"]
    assert payload["lane"] == "focused"


def test_clean_working_tree_is_successful_noop(tmp_path: Path) -> None:
    repository, _base = _baseline_repository(tmp_path)
    completed = run_cli(repository, "select", "--json")
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["result"] == "PASS"
    assert payload["lane"] == "noop"
    assert payload["changed_files"] == []
    assert payload["unknown_files"] == []


def test_repo_may_point_below_worktree_root(tmp_path: Path) -> None:
    repository, _base = _baseline_repository(tmp_path)
    nested = repository / "nested" / "directory"
    nested.mkdir(parents=True)
    completed = run_cli(repository, "select", "--repo", str(nested), "--json")
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["lane"] == "noop"


def test_detached_head_is_supported_when_resolvable(tmp_path: Path) -> None:
    repository, base = _baseline_repository(tmp_path)
    git(repository, "checkout", "--quiet", "--detach", base)
    write_text(repository / "docs/guide.md", "detached change\n")
    completed = run_cli(repository, "select", "--json")
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["lane"] == "docs"
    assert payload["changed_files"] == ["docs/guide.md"]


def test_external_diff_and_textconv_helpers_are_disabled(tmp_path: Path) -> None:
    repository, base = _baseline_repository(tmp_path)
    write_text(repository / ".gitattributes", "docs/guide.md diff=unsafe\n")
    git(repository, "config", "diff.unsafe.textconv", "reglane-command-that-must-not-run")
    git(repository, "config", "diff.external", "reglane-command-that-must-not-run")
    write_text(repository / "docs/guide.md", "helper-free change\n")
    head = commit_all(repository, "helper-free range")

    completed = run_cli(
        repository,
        "select",
        "--base",
        base,
        "--head",
        head,
        "--json",
        environment={"GIT_EXTERNAL_DIFF": "reglane-command-that-must-not-run"},
    )
    payload = json_object(completed)
    assert completed.returncode == 0
    assert payload["result"] == "PASS"
    assert "docs/guide.md" in payload["changed_files"]


@pytest.mark.skipif(os.name == "nt", reason="Windows symlink creation requires host privileges")
def test_symlink_entry_is_classified_without_following_target(tmp_path: Path) -> None:
    repository = init_repository(tmp_path / "repository")
    write_config(repository / "reglane.yml")
    write_text(repository / "targets/first.txt", "first\n")
    write_text(repository / "targets/second.txt", "second\n")
    (repository / "links").mkdir()
    os.symlink("../targets/first.txt", repository / "links/current")
    base = commit_all(repository, "symlink baseline")
    (repository / "links/current").unlink()
    os.symlink("../targets/second.txt", repository / "links/current")
    head = commit_all(repository, "change symlink entry")

    changes = collect_range_changes(repository, base=base, head=head)
    assert changes.files == ("links/current",)


def test_submodule_pointer_is_classified_without_recursion(tmp_path: Path) -> None:
    component = init_repository(tmp_path / "component")
    write_text(component / "payload.txt", "one\n")
    first_pointer = commit_all(component, "component one")
    write_text(component / "payload.txt", "two\n")
    second_pointer = commit_all(component, "component two")

    repository = init_repository(tmp_path / "repository")
    write_config(repository / "reglane.yml")
    commit_all(repository, "main baseline")
    git(
        repository,
        "update-index",
        "--add",
        "--cacheinfo",
        f"160000,{first_pointer},vendor/component",
    )
    git(repository, "commit", "--quiet", "-m", "add component pointer")
    base = git(repository, "rev-parse", "HEAD").stdout.decode().strip()
    git(
        repository,
        "update-index",
        "--cacheinfo",
        f"160000,{second_pointer},vendor/component",
    )
    git(repository, "commit", "--quiet", "-m", "update component pointer")
    head = git(repository, "rev-parse", "HEAD").stdout.decode().strip()

    changes = collect_range_changes(repository, base=base, head=head)
    assert changes.files == ("vendor/component",)


@pytest.mark.skipif(os.name == "nt", reason="Win32 filenames cannot contain newline characters")
def test_nul_delimited_collection_preserves_newline_in_filename(tmp_path: Path) -> None:
    repository, _base = _baseline_repository(tmp_path)
    write_text(repository / "docs/line\nbreak.md", "newline path\n")
    completed = run_cli(repository, "select", "--json")
    payload = json_object(completed)
    assert completed.returncode == 0
    assert "docs/line\nbreak.md" in payload["changed_files"]
