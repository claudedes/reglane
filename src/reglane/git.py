"""Safe, local-only Git context discovery and changed-file collection."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from reglane.errors import ErrorCode, OperationalError
from reglane.models import ChangeSet, SourceMode
from reglane.paths import InvalidRepositoryPath, normalize_changed_files

_OBJECT_ID = re.compile(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})")
_RENAME_STATUS = re.compile(rb"R(?:[0-9]{1,3})?")
_DIFF_OPTIONS = (
    "--name-status",
    "-z",
    "--find-renames",
    "--no-ext-diff",
    "--no-textconv",
    "--ignore-submodules=none",
    "--submodule=short",
)


@dataclass(frozen=True, slots=True)
class _GitResult:
    returncode: int
    stdout: bytes


def _run_git(cwd: Path, arguments: tuple[str, ...]) -> _GitResult:
    command = ("git", "--no-pager", *arguments)
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
            shell=False,
        )
    except FileNotFoundError as exc:
        raise OperationalError(ErrorCode.GIT_NOT_FOUND) from exc
    except OSError as exc:
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED) from exc
    return _GitResult(returncode=completed.returncode, stdout=completed.stdout)


def _single_line(output: bytes) -> bytes:
    if output.endswith(b"\n"):
        output = output[:-1]
    if output.endswith(b"\r"):
        output = output[:-1]
    if not output or b"\n" in output or b"\r" in output or b"\x00" in output:
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
    return output


def discover_worktree(repository_directory: Path) -> Path:
    """Discover the non-bare worktree root for a directory at or below it."""

    bare = _run_git(repository_directory, ("rev-parse", "--is-bare-repository"))
    if bare.returncode != 0:
        raise OperationalError(ErrorCode.GIT_REPOSITORY_INVALID)
    bare_value = _single_line(bare.stdout)
    if bare_value == b"true":
        raise OperationalError(ErrorCode.GIT_BARE_REPOSITORY)
    if bare_value != b"false":
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)

    inside = _run_git(repository_directory, ("rev-parse", "--is-inside-work-tree"))
    if inside.returncode != 0 or _single_line(inside.stdout) != b"true":
        raise OperationalError(ErrorCode.GIT_REPOSITORY_INVALID)

    root_result = _run_git(repository_directory, ("rev-parse", "--show-toplevel"))
    if root_result.returncode != 0:
        raise OperationalError(ErrorCode.GIT_REPOSITORY_INVALID)
    root_bytes = _single_line(root_result.stdout)
    try:
        root = Path(os.path.abspath(os.fsdecode(root_bytes)))
    except (OSError, ValueError) as exc:
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED) from exc
    if not root.is_dir():
        raise OperationalError(ErrorCode.GIT_REPOSITORY_INVALID)
    return root


def _validate_ref(ref: str) -> None:
    if not ref or ref.startswith("-") or "\x00" in ref:
        raise OperationalError(ErrorCode.GIT_REF_INVALID)


def _resolve_commit(root: Path, ref: str, failure_code: ErrorCode) -> str:
    _validate_ref(ref)
    result = _run_git(root, ("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"))
    if result.returncode != 0:
        raise OperationalError(failure_code)
    object_id = _single_line(result.stdout)
    if _OBJECT_ID.fullmatch(object_id) is None:
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
    return object_id.decode("ascii")


def _decode_path(raw_path: bytes) -> str:
    try:
        return raw_path.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise OperationalError(ErrorCode.PATH_INVALID) from exc


def _rename_path_count(status: bytes) -> int:
    if status in {b"A", b"M", b"D", b"T"}:
        return 1
    if _RENAME_STATUS.fullmatch(status) is not None:
        if len(status) > 1 and int(status[1:]) > 100:
            raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
        return 2
    raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)


def _parse_name_status(output: bytes) -> tuple[str, ...]:
    if not output:
        return ()
    if not output.endswith(b"\x00"):
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)

    records = output[:-1].split(b"\x00")
    paths: list[str] = []
    index = 0
    while index < len(records):
        status_record = records[index]
        index += 1
        first_path: bytes | None = None
        if b"\t" in status_record:
            status, first_path = status_record.split(b"\t", 1)
        else:
            status = status_record

        path_count = _rename_path_count(status)
        raw_paths: list[bytes] = []
        if first_path is not None:
            raw_paths.append(first_path)
        remaining = path_count - len(raw_paths)
        if remaining < 0 or index + remaining > len(records):
            raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
        raw_paths.extend(records[index : index + remaining])
        index += remaining
        if len(raw_paths) != path_count or any(not raw_path for raw_path in raw_paths):
            raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
        paths.extend(_decode_path(raw_path) for raw_path in raw_paths)
    return tuple(paths)


def _parse_path_list(output: bytes) -> tuple[str, ...]:
    if not output:
        return ()
    if not output.endswith(b"\x00"):
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
    raw_paths = output[:-1].split(b"\x00")
    if any(not raw_path for raw_path in raw_paths):
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
    return tuple(_decode_path(raw_path) for raw_path in raw_paths)


def _normalized_git_paths(paths: tuple[str, ...]) -> tuple[str, ...]:
    try:
        return normalize_changed_files(paths)
    except InvalidRepositoryPath as exc:
        raise OperationalError(ErrorCode.PATH_INVALID) from exc


def _diff_paths(root: Path, arguments: tuple[str, ...]) -> tuple[str, ...]:
    result = _run_git(root, ("diff", *_DIFF_OPTIONS, *arguments))
    if result.returncode != 0:
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
    return _parse_name_status(result.stdout)


def collect_range_changes(root: Path, *, base: str, head: str) -> ChangeSet:
    """Collect paths differing between two resolved commit trees only."""

    base_object = _resolve_commit(root, base, ErrorCode.GIT_REF_INVALID)
    head_object = _resolve_commit(root, head, ErrorCode.GIT_REF_INVALID)
    paths = _diff_paths(root, (base_object, head_object, "--"))
    return ChangeSet(
        files=_normalized_git_paths(paths),
        base=base,
        head=head,
        source_mode=SourceMode.RANGE,
    )


def collect_working_tree_changes(root: Path) -> ChangeSet:
    """Union staged, unstaged, and untracked non-ignored working-tree paths."""

    head_object = _resolve_commit(root, "HEAD", ErrorCode.GIT_HEAD_INVALID)
    staged = _diff_paths(root, ("--cached", head_object, "--"))
    unstaged = _diff_paths(root, ("--",))

    untracked_result = _run_git(root, ("ls-files", "--others", "--exclude-standard", "-z", "--"))
    if untracked_result.returncode != 0:
        raise OperationalError(ErrorCode.GIT_COLLECTION_FAILED)
    untracked = _parse_path_list(untracked_result.stdout)

    return ChangeSet(
        files=_normalized_git_paths((*staged, *unstaged, *untracked)),
        base=None,
        head=None,
        source_mode=SourceMode.WORKING_TREE,
    )
