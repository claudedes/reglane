"""Immutable data models for RegLane v0.1."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from functools import total_ordering
from typing import Literal


@total_ordering
class Lane(Enum):
    """A fixed regression lane ordered from least to most strict."""

    NOOP = "noop"
    DOCS = "docs"
    SYNTAX = "syntax"
    FOCUSED = "focused"
    FULL = "full"

    @property
    def rank(self) -> int:
        return ("noop", "docs", "syntax", "focused", "full").index(self.value)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Lane):
            return NotImplemented
        return self.rank < other.rank


class SourceMode(Enum):
    """The authoritative source used to produce a change set."""

    RANGE = "range"
    WORKING_TREE = "working_tree"
    OVERRIDE = "override"


@dataclass(frozen=True, slots=True)
class Rule:
    name: str
    lane: Lane
    paths: tuple[str, ...] = ()
    prefixes: tuple[str, ...] = ()
    suffixes: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ChangeSet:
    files: tuple[str, ...]
    base: str | None
    head: str | None
    source_mode: SourceMode


@dataclass(frozen=True, slots=True)
class MatchedRule:
    path: str
    rule: str
    lane: Lane


@dataclass(frozen=True, slots=True)
class SelectionResult:
    result: Literal["PASS", "FAIL"]
    exit_code: int
    lane: Lane
    source_mode: SourceMode
    changed_files: tuple[str, ...]
    triggers: tuple[MatchedRule, ...]
    unknown_files: tuple[str, ...]
    errors: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Configuration:
    version: Literal[1]
    rules: tuple[Rule, ...]


@dataclass(frozen=True, slots=True)
class ValidationResult:
    result: Literal["PASS", "FAIL"]
    exit_code: int
    errors: tuple[str, ...]
