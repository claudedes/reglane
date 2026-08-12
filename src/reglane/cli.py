"""Command-line parsing, dispatch, and fail-closed exit handling."""

from __future__ import annotations

import argparse
import os
from collections.abc import Sequence
from pathlib import Path

from reglane import __version__
from reglane.config import validate_configuration
from reglane.errors import ErrorCode
from reglane.models import Lane, SourceMode, ValidationResult
from reglane.output import (
    render_run_json,
    render_run_text,
    render_selection_json,
    render_selection_text,
    render_validation_json,
    render_validation_text,
    write_stdout,
)
from reglane.planner import fail_closed_run, plan_runner_invocation
from reglane.runner_models import RunMode, RunResult
from reglane.selector import fail_closed, run_selection


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reglane", allow_abbrev=False)
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_parser = subparsers.add_parser("validate-config", allow_abbrev=False)
    validate_parser.add_argument("--config", default="reglane.yml")
    validate_parser.add_argument("--json", action="store_true")

    select_parser = subparsers.add_parser("select", allow_abbrev=False)
    select_parser.add_argument("--repo", default=".")
    select_parser.add_argument("--config", default="reglane.yml")
    select_parser.add_argument("--base")
    select_parser.add_argument("--head")
    select_parser.add_argument("--changed-file", dest="changed_files", action="append")
    select_parser.add_argument("--json", action="store_true")

    run_parser = subparsers.add_parser("run", allow_abbrev=False)
    run_parser.add_argument("--lane", choices=tuple(lane.value for lane in Lane), required=True)
    run_parser.add_argument("--repo", default=".")
    run_parser.add_argument("--config", default="reglane-run.yml")
    run_parser.add_argument("--dry-run", action="store_true")
    run_parser.add_argument("--json", action="store_true")
    return parser


def _source_mode(parser: argparse.ArgumentParser, arguments: argparse.Namespace) -> SourceMode:
    has_base = arguments.base is not None
    has_head = arguments.head is not None
    has_override = arguments.changed_files is not None

    if has_base != has_head:
        parser.error("--base and --head must be supplied together")
    if has_override and (has_base or has_head):
        parser.error("--changed-file cannot be combined with --base or --head")
    if has_override:
        return SourceMode.OVERRIDE
    if has_base:
        return SourceMode.RANGE
    return SourceMode.WORKING_TREE


def _validation_path(config_value: str) -> Path | None:
    try:
        return Path(os.path.abspath(config_value))
    except (OSError, TypeError, ValueError):
        return None


def _run_validation(arguments: argparse.Namespace) -> ValidationResult:
    config_path = _validation_path(arguments.config)
    if config_path is None:
        return ValidationResult(
            result="FAIL",
            exit_code=1,
            errors=(ErrorCode.CONFIG_UNREADABLE.value,),
        )
    return validate_configuration(config_path)


def _run_runner(arguments: argparse.Namespace) -> RunResult:
    return plan_runner_invocation(
        repository=arguments.repo,
        config_value=arguments.config,
        lane=Lane(arguments.lane),
        dry_run=arguments.dry_run,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the RegLane CLI and return its documented process exit code."""

    parser = _build_parser()
    arguments = parser.parse_args(argv)

    if arguments.command == "validate-config":
        try:
            result = _run_validation(arguments)
        except Exception:
            result = ValidationResult(
                result="FAIL",
                exit_code=3,
                errors=(ErrorCode.INTERNAL_ERROR.value,),
            )
        rendered = (
            render_validation_json(result) if arguments.json else render_validation_text(result)
        )
        write_stdout(rendered)
        return result.exit_code

    if arguments.command == "run":
        lane = Lane(arguments.lane)
        if lane is not Lane.NOOP and not arguments.dry_run:
            parser.error("--dry-run is required for non-noop lanes")
        mode = RunMode.DRY_RUN if arguments.dry_run else RunMode.EXECUTE
        try:
            result = _run_runner(arguments)
        except Exception:
            result = fail_closed_run(
                mode,
                lane,
                ErrorCode.INTERNAL_ERROR,
                exit_code=3,
            )
        rendered = render_run_json(result) if arguments.json else render_run_text(result)
        write_stdout(rendered)
        return result.exit_code

    source_mode = _source_mode(parser, arguments)
    try:
        selection = run_selection(
            repo=arguments.repo,
            config_value=arguments.config,
            source_mode=source_mode,
            base=arguments.base,
            head=arguments.head,
            changed_files=tuple(arguments.changed_files or ()),
        )
    except Exception:
        selection = fail_closed(
            source_mode,
            ErrorCode.INTERNAL_ERROR,
            exit_code=3,
        )
    rendered = (
        render_selection_json(selection) if arguments.json else render_selection_text(selection)
    )
    write_stdout(rendered)
    return selection.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
