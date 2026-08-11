"""Fail-closed selection orchestration and highest-lane resolution."""

from __future__ import annotations

import os
from pathlib import Path

from reglane import git
from reglane.config import load_configuration
from reglane.errors import ErrorCode, OperationalError, stable_error_codes
from reglane.matcher import rule_matches
from reglane.models import (
    ChangeSet,
    Configuration,
    Lane,
    MatchedRule,
    SelectionResult,
    SourceMode,
)
from reglane.paths import InvalidRepositoryPath, normalize_changed_files, normalize_changed_path


def fail_closed(
    source_mode: SourceMode,
    *error_codes: ErrorCode | str,
    exit_code: int = 1,
) -> SelectionResult:
    """Build a failure result without exposing partial collection state."""

    return SelectionResult(
        result="FAIL",
        exit_code=exit_code,
        lane=Lane.FULL,
        source_mode=source_mode,
        changed_files=(),
        triggers=(),
        unknown_files=(),
        errors=stable_error_codes(*error_codes),
    )


def select_change_set(
    configuration: Configuration,
    changes: ChangeSet,
    *,
    config_relative_path: str | None,
) -> SelectionResult:
    """Classify a successfully collected and normalized change set."""

    chosen_lane = Lane.NOOP
    triggers: list[MatchedRule] = []
    unknown_files: list[str] = []

    for path in changes.files:
        if path == config_relative_path:
            chosen_lane = max(chosen_lane, Lane.FULL)
            triggers.append(MatchedRule(path=path, rule="config_changed", lane=Lane.FULL))
            continue

        matching_rules = [rule for rule in configuration.rules if rule_matches(path, rule)]
        if not matching_rules:
            chosen_lane = max(chosen_lane, Lane.FULL)
            unknown_files.append(path)
            triggers.append(MatchedRule(path=path, rule="unknown", lane=Lane.FULL))
            continue

        for rule in matching_rules:
            chosen_lane = max(chosen_lane, rule.lane)
            triggers.append(MatchedRule(path=path, rule=rule.name, lane=rule.lane))

    sorted_triggers = tuple(
        sorted(triggers, key=lambda trigger: (trigger.path, trigger.lane.rank, trigger.rule))
    )
    return SelectionResult(
        result="PASS",
        exit_code=0,
        lane=chosen_lane,
        source_mode=changes.source_mode,
        changed_files=changes.files,
        triggers=sorted_triggers,
        unknown_files=tuple(sorted(set(unknown_files))),
        errors=(),
    )


def _existing_directory(value: str | os.PathLike[str]) -> Path:
    try:
        directory = Path(os.path.abspath(os.fspath(value)))
        if not directory.is_dir():
            raise OperationalError(ErrorCode.REPO_INVALID)
    except (OSError, ValueError, TypeError) as exc:
        raise OperationalError(ErrorCode.REPO_INVALID) from exc
    return directory


def _configuration_path(config_value: str, context: Path) -> Path:
    try:
        if os.path.isabs(config_value):
            return Path(os.path.abspath(config_value))
        return Path(os.path.abspath(os.path.join(context, config_value)))
    except (OSError, ValueError, TypeError) as exc:
        raise OperationalError(ErrorCode.CONFIG_UNREADABLE) from exc


def _config_path_inside_context(config_path: Path, context: Path) -> str | None:
    try:
        relative = os.path.relpath(config_path, context)
    except (OSError, ValueError):
        return None

    if relative == os.pardir or relative.startswith(os.pardir + os.sep) or os.path.isabs(relative):
        return None
    try:
        return normalize_changed_path(relative)
    except InvalidRepositoryPath:
        return None


def _override_changes(values: tuple[str, ...]) -> ChangeSet:
    try:
        files = normalize_changed_files(values)
    except InvalidRepositoryPath as exc:
        raise OperationalError(ErrorCode.PATH_INVALID) from exc
    return ChangeSet(files=files, base=None, head=None, source_mode=SourceMode.OVERRIDE)


def run_selection(
    *,
    repo: str,
    config_value: str,
    source_mode: SourceMode,
    base: str | None = None,
    head: str | None = None,
    changed_files: tuple[str, ...] = (),
) -> SelectionResult:
    """Resolve context, load configuration, collect changes, and select a lane."""

    try:
        requested_directory = _existing_directory(repo)
        context = (
            requested_directory
            if source_mode is SourceMode.OVERRIDE
            else git.discover_worktree(requested_directory)
        )
        config_path = _configuration_path(config_value, context)
        configuration = load_configuration(config_path)
        config_relative_path = _config_path_inside_context(config_path, context)

        if source_mode is SourceMode.OVERRIDE:
            changes = _override_changes(changed_files)
        elif source_mode is SourceMode.RANGE:
            if base is None or head is None:
                raise RuntimeError("range mode requires parsed base and head values")
            changes = git.collect_range_changes(context, base=base, head=head)
        else:
            changes = git.collect_working_tree_changes(context)

        return select_change_set(
            configuration,
            changes,
            config_relative_path=config_relative_path,
        )
    except OperationalError as exc:
        return fail_closed(source_mode, *exc.codes)
