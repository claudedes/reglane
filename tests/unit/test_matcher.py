from __future__ import annotations

from reglane.matcher import glob_matches, rule_matches
from reglane.models import Lane, Rule


def test_star_does_not_cross_directory_boundaries() -> None:
    assert glob_matches("guide.md", "*.md")
    assert not glob_matches("docs/guide.md", "*.md")


def test_question_mark_matches_one_non_separator() -> None:
    assert glob_matches("src/a.py", "src/?.py")
    assert not glob_matches("src/ab.py", "src/?.py")
    assert not glob_matches("src/a/b.py", "src/?.py")


def test_double_star_crosses_directories() -> None:
    assert glob_matches("src/deep/module.py", "src/**.py")
    assert glob_matches("src/module.py", "src/**/*.py")
    assert glob_matches("src/deep/module.py", "src/**/*.py")


def test_double_star_slash_matches_zero_or_more_directory_segments() -> None:
    assert glob_matches("file.py", "**/file.py")
    assert glob_matches("a/b/file.py", "**/file.py")


def test_double_star_matches_newline_characters_in_valid_paths() -> None:
    assert glob_matches("docs/line\nbreak.md", "**/*.md")


def test_glob_is_a_case_sensitive_whole_path_match() -> None:
    assert glob_matches("Docs/Guide.md", "Docs/*.md")
    assert not glob_matches("docs/Guide.md", "Docs/*.md")
    assert not glob_matches("prefix/Docs/Guide.md", "Docs/*.md")


def test_rule_matcher_groups_are_or_based() -> None:
    rule = Rule(
        name="source",
        lane=Lane.SYNTAX,
        paths=("special.txt",),
        prefixes=("src/",),
        suffixes=(".py",),
        patterns=("config/*.toml",),
    )
    assert rule_matches("special.txt", rule)
    assert rule_matches("src/data.bin", rule)
    assert rule_matches("tests/test_any.py", rule)
    assert rule_matches("config/tool.toml", rule)
    assert not rule_matches("assets/image.png", rule)


def test_workflow_directory_matches_prefix() -> None:
    rule = Rule(name="ci", lane=Lane.FOCUSED, prefixes=(".github/workflows/",))
    assert rule_matches(".github/workflows/ci.yml", rule)
    assert not rule_matches(".github/workflows", rule)
