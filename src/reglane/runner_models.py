"""Immutable models for RegLane Runner planning and execution."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal

from reglane.models import Lane


class RunMode(StrEnum):
    """The requested Runner mode."""

    EXECUTE = "execute"
    DRY_RUN = "dry_run"


class RunStatus(StrEnum):
    """The aggregate status of a Runner invocation."""

    PASS = "PASS"
    FAIL = "FAIL"
    DRY_RUN = "DRY_RUN"


class CheckStatus(StrEnum):
    """The status of one planned check."""

    PASS = "PASS"
    FAIL = "FAIL"
    TIMEOUT = "TIMEOUT"
    ERROR = "ERROR"
    PLANNED = "PLANNED"
    NOT_RUN = "NOT_RUN"


@dataclass(frozen=True, slots=True)
class CheckDefinition:
    """One validated check declaration from ``reglane-run.yml``."""

    id: str
    argv: tuple[str, ...]
    cwd: str
    timeout_seconds: int


@dataclass(frozen=True, slots=True)
class LaneChecks:
    """The explicit, ordered check IDs for one fixed lane."""

    lane: Lane
    check_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RunnerConfiguration:
    """A fully validated immutable Runner configuration."""

    version: Literal[1]
    checks: tuple[CheckDefinition, ...]
    lanes: tuple[LaneChecks, ...]

    def check(self, check_id: str) -> CheckDefinition:
        """Return a declared check whose existence was validated at load time."""

        for definition in self.checks:
            if definition.id == check_id:
                return definition
        raise KeyError(check_id)

    def lane_checks(self, lane: Lane) -> tuple[str, ...]:
        """Return the explicit mapping for one fixed lane."""

        for mapping in self.lanes:
            if mapping.lane is lane:
                return mapping.check_ids
        raise KeyError(lane)


@dataclass(frozen=True, slots=True)
class PlannedCheck:
    """A check selected into an ordered execution plan."""

    id: str
    argv: tuple[str, ...]
    cwd: str
    timeout_seconds: int


@dataclass(frozen=True, slots=True)
class ExecutionPlan:
    """The exact finite plan for one explicit lane."""

    lane: Lane
    checks: tuple[PlannedCheck, ...]


@dataclass(frozen=True, slots=True)
class PreparedEnvironment:
    """A private child-environment model retained only in process memory."""

    path_entries: tuple[Path, ...]
    values: tuple[tuple[str, str], ...]
    private_root: Path

    def as_dict(self) -> dict[str, str]:
        """Return a fresh mapping with the fixed values prepared for every child."""

        return dict(self.values)


@dataclass(frozen=True, slots=True)
class PreparedCheck:
    """A statically preflighted check with resolved filesystem boundaries."""

    check: PlannedCheck
    executable: Path
    cwd: Path
    cwd_identity: tuple[int, int]
    executable_identity: tuple[int, int, int, int]
    cwd_descriptor: int | None


@dataclass(frozen=True, slots=True)
class OutputSummary:
    """Bounded child-stream metadata without any retained output body."""

    bytes_captured: int
    truncated: bool


@dataclass(frozen=True, slots=True)
class CheckResult:
    """The safe serialized result for one planned check."""

    id: str
    cwd: str
    timeout_seconds: int
    status: CheckStatus
    exit_code: int | None
    timed_out: bool
    stdout: OutputSummary
    stderr: OutputSummary
    error_code: str | None


@dataclass(frozen=True, slots=True)
class RunResult:
    """The canonical Runner result family, independent from selection JSON."""

    result: RunStatus
    exit_code: int
    mode: RunMode
    lane: Lane
    checks: tuple[CheckResult, ...]
    errors: tuple[str, ...]
