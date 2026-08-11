"""Exact, prefix, suffix, and POSIX glob rule matching."""

from __future__ import annotations

import re
from functools import lru_cache

from reglane.models import Rule


@lru_cache(maxsize=512)
def _compile_glob(pattern: str) -> re.Pattern[str]:
    expression: list[str] = [r"\A"]
    index = 0

    while index < len(pattern):
        if pattern.startswith("**/", index):
            expression.append(r"(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            expression.append(r".*")
            index += 2
        elif pattern[index] == "*":
            expression.append(r"[^/]*")
            index += 1
        elif pattern[index] == "?":
            expression.append(r"[^/]")
            index += 1
        else:
            expression.append(re.escape(pattern[index]))
            index += 1

    expression.append(r"\Z")
    return re.compile("".join(expression), flags=re.DOTALL)


def glob_matches(path: str, pattern: str) -> bool:
    """Return whether a normalized path matches a supported v0.1 glob."""

    return _compile_glob(pattern).fullmatch(path) is not None


def rule_matches(path: str, rule: Rule) -> bool:
    """Evaluate all matcher groups with OR semantics."""

    return (
        path in rule.paths
        or any(path.startswith(prefix) for prefix in rule.prefixes)
        or any(path.endswith(suffix) for suffix in rule.suffixes)
        or any(glob_matches(path, pattern) for pattern in rule.patterns)
    )
