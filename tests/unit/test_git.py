from __future__ import annotations

from pathlib import Path

import pytest

from reglane import git
from reglane.errors import ErrorCode, OperationalError


def test_name_status_parser_supports_add_modify_delete_type_and_rename() -> None:
    output = (
        b"A\x00added.py\x00"
        b"M\x00modified.py\x00"
        b"D\x00deleted.py\x00"
        b"T\x00typed-entry\x00"
        b"R100\x00old.py\x00new.py\x00"
    )
    assert git._parse_name_status(output) == (
        "added.py",
        "modified.py",
        "deleted.py",
        "typed-entry",
        "old.py",
        "new.py",
    )


def test_name_status_parser_accepts_tab_variant_without_line_parsing() -> None:
    output = "M\tunicode/资料.md\x00".encode()
    assert git._parse_name_status(output) == ("unicode/资料.md",)


@pytest.mark.parametrize(
    "output",
    [
        b"M\nfile.py\n",
        b"U\x00conflicted.py\x00",
        b"C100\x00old.py\x00new.py\x00",
        b"R101\x00old.py\x00new.py\x00",
        b"R100\x00only-old.py\x00",
        b"M\x00\x00",
    ],
)
def test_malformed_or_unsupported_status_fails_collection(output: bytes) -> None:
    with pytest.raises(OperationalError) as raised:
        git._parse_name_status(output)
    assert raised.value.codes == (ErrorCode.GIT_COLLECTION_FAILED.value,)


def test_invalid_utf8_git_path_fails_path_validation() -> None:
    with pytest.raises(OperationalError) as raised:
        git._parse_path_list(b"bad-\xff-name\x00")
    assert raised.value.codes == (ErrorCode.PATH_INVALID.value,)


def test_symlink_and_submodule_statuses_are_paths_only() -> None:
    paths = git._parse_name_status(b"M\x00links/current\x00M\x00vendor/component\x00")
    assert paths == ("links/current", "vendor/component")


@pytest.mark.parametrize("ref", ["", "--dangerous", "bad\x00ref"])
def test_unsafe_refs_are_rejected_before_git(ref: str, monkeypatch: pytest.MonkeyPatch) -> None:
    invoked = False

    def unexpected_git(_cwd: Path, _arguments: tuple[str, ...]) -> object:
        nonlocal invoked
        invoked = True
        raise AssertionError

    monkeypatch.setattr(git, "_run_git", unexpected_git)
    with pytest.raises(OperationalError) as raised:
        git._resolve_commit(Path("."), ref, ErrorCode.GIT_REF_INVALID)
    assert raised.value.codes == (ErrorCode.GIT_REF_INVALID.value,)
    assert not invoked
