"""Platform-independent repository path normalization and validation."""

from __future__ import annotations

import re
from collections.abc import Iterable

_DRIVE_QUALIFIED = re.compile(r"^[A-Za-z]:")
_GLOB_METACHARACTERS = frozenset("*?[]")


class InvalidRepositoryPath(ValueError):
    """A repository-relative path does not satisfy the v0.1 grammar."""


def _normalize_path_like(
    value: object,
    *,
    allow_trailing_slash: bool,
    require_trailing_slash: bool,
) -> str:
    if type(value) is not str or "\x00" in value:
        raise InvalidRepositoryPath

    posix_value = value.replace("\\", "/")
    if _DRIVE_QUALIFIED.match(posix_value) or posix_value.startswith("/"):
        raise InvalidRepositoryPath

    has_trailing_slash = posix_value.endswith("/")
    if require_trailing_slash and not has_trailing_slash:
        raise InvalidRepositoryPath
    if has_trailing_slash and not allow_trailing_slash:
        raise InvalidRepositoryPath

    segments: list[str] = []
    for segment in posix_value.split("/"):
        if segment in {"", "."}:
            continue
        if segment == "..":
            raise InvalidRepositoryPath
        segments.append(segment)

    if not segments:
        raise InvalidRepositoryPath

    normalized = "/".join(segments)
    if has_trailing_slash:
        normalized += "/"
    return normalized


def normalize_changed_path(value: object) -> str:
    """Normalize one file entry from Git or explicit override input."""

    return _normalize_path_like(
        value,
        allow_trailing_slash=False,
        require_trailing_slash=False,
    )


def normalize_changed_files(values: Iterable[object]) -> tuple[str, ...]:
    """Normalize, deduplicate, and code-point-sort a complete change set."""

    return tuple(sorted({normalize_changed_path(value) for value in values}))


def normalize_exact_path(value: object) -> str:
    """Normalize and validate an exact file matcher."""

    normalized = normalize_changed_path(value)
    if any(character in normalized for character in _GLOB_METACHARACTERS):
        raise InvalidRepositoryPath
    return normalized


def normalize_prefix(value: object) -> str:
    """Normalize and validate a repository directory prefix matcher."""

    return _normalize_path_like(
        value,
        allow_trailing_slash=True,
        require_trailing_slash=True,
    )


def normalize_suffix(value: object) -> str:
    """Validate a literal, case-sensitive suffix matcher."""

    if (
        type(value) is not str
        or not value.startswith(".")
        or "/" in value
        or "\\" in value
        or "\x00" in value
    ):
        raise InvalidRepositoryPath
    return value


def normalize_glob_pattern(value: object) -> str:
    """Normalize a supported whole-path POSIX glob pattern."""

    normalized = _normalize_path_like(
        value,
        allow_trailing_slash=True,
        require_trailing_slash=False,
    )
    if "[" in normalized or "]" in normalized:
        raise InvalidRepositoryPath
    return normalized
