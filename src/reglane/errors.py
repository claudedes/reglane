"""Stable operational error codes and typed failures."""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    """Stable codes that may be serialized in RegLane output."""

    CONFIG_UNREADABLE = "config_unreadable"
    CONFIG_INVALID_YAML = "config_invalid_yaml"
    CONFIG_INVALID_SCHEMA = "config_invalid_schema"
    RUNNER_CONFIG_UNREADABLE = "runner_config_unreadable"
    RUNNER_CONFIG_PATH_INVALID = "runner_config_path_invalid"
    RUNNER_CONFIG_TOO_LARGE = "runner_config_too_large"
    RUNNER_CONFIG_INVALID_YAML = "runner_config_invalid_yaml"
    RUNNER_CONFIG_INVALID_SCHEMA = "runner_config_invalid_schema"
    REPO_INVALID = "repo_invalid"
    GIT_NOT_FOUND = "git_not_found"
    GIT_REPOSITORY_INVALID = "git_repository_invalid"
    GIT_BARE_REPOSITORY = "git_bare_repository"
    GIT_HEAD_INVALID = "git_head_invalid"
    GIT_REF_INVALID = "git_ref_invalid"
    GIT_COLLECTION_FAILED = "git_collection_failed"
    PATH_INVALID = "path_invalid"
    ENVIRONMENT_INVALID = "environment_invalid"
    CHECK_CWD_INVALID = "check_cwd_invalid"
    EXECUTABLE_NOT_FOUND = "executable_not_found"
    EXECUTABLE_UNTRUSTED = "executable_untrusted"
    NOT_RUN_PREFLIGHT = "not_run_preflight"
    NOT_RUN_INTERNAL = "not_run_internal"
    INTERNAL_ERROR = "internal_error"


def stable_error_codes(*codes: ErrorCode | str) -> tuple[str, ...]:
    """Return unique error codes in deterministic code-point order."""

    return tuple(sorted({code.value if isinstance(code, ErrorCode) else code for code in codes}))


class OperationalError(Exception):
    """An expected failure whose serialized form contains stable codes only."""

    def __init__(self, *codes: ErrorCode | str) -> None:
        self.codes = stable_error_codes(*codes)
        super().__init__(*self.codes)
