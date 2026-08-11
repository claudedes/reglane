from __future__ import annotations

import pytest

from reglane.paths import (
    InvalidRepositoryPath,
    normalize_changed_files,
    normalize_changed_path,
    normalize_exact_path,
    normalize_glob_pattern,
    normalize_prefix,
    normalize_suffix,
)


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        ("docs/guide.md", "docs/guide.md"),
        (r"docs\guide.md", "docs/guide.md"),
        ("./docs//guide.md", "docs/guide.md"),
        ("资料/说明.md", "资料/说明.md"),
        ("Src/Case.PY", "Src/Case.PY"),
    ],
)
def test_changed_path_normalization(raw: str, normalized: str) -> None:
    assert normalize_changed_path(raw) == normalized


@pytest.mark.parametrize(
    "raw",
    [
        "",
        ".",
        "/absolute/file.py",
        "//server/share/file.py",
        r"\\server\share\file.py",
        "C:/drive/file.py",
        "C:drive-relative.py",
        "../escape.py",
        "safe/../escape.py",
        "directory/",
        "nul\x00file.py",
    ],
)
def test_invalid_changed_paths_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidRepositoryPath):
        normalize_changed_path(raw)


def test_changed_files_are_unique_and_code_point_sorted() -> None:
    assert normalize_changed_files(("z.py", "a.py", "z.py", r"中\文.py")) == (
        "a.py",
        "z.py",
        "中/文.py",
    )


def test_exact_paths_reject_glob_metacharacters() -> None:
    with pytest.raises(InvalidRepositoryPath):
        normalize_exact_path("src/*.py")


def test_prefixes_require_and_normalize_trailing_separator() -> None:
    assert normalize_prefix("src\\generated\\") == "src/generated/"
    with pytest.raises(InvalidRepositoryPath):
        normalize_prefix("src")


@pytest.mark.parametrize("suffix", ["py", ".dir/file", r".dir\file", ".bad\x00value"])
def test_invalid_suffixes_are_rejected(suffix: str) -> None:
    with pytest.raises(InvalidRepositoryPath):
        normalize_suffix(suffix)


def test_literal_suffix_is_preserved() -> None:
    assert normalize_suffix(".PY") == ".PY"


@pytest.mark.parametrize("pattern", ["src/[ab].py", "src/a].py"])
def test_unsupported_globs_are_rejected(pattern: str) -> None:
    with pytest.raises(InvalidRepositoryPath):
        normalize_glob_pattern(pattern)


def test_glob_windows_separators_are_normalized() -> None:
    assert normalize_glob_pattern(r"src\**\*.py") == "src/**/*.py"


def test_adjacent_supported_star_tokens_are_preserved() -> None:
    assert normalize_glob_pattern("src/***.py") == "src/***.py"
