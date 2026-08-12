"""Strict loading and validation for the separate Runner configuration."""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path
from typing import Any

import yaml
from yaml.constructor import ConstructorError
from yaml.events import AliasEvent
from yaml.nodes import MappingNode
from yaml.resolver import BaseResolver

from reglane.errors import ErrorCode, OperationalError
from reglane.models import Lane
from reglane.runner_models import CheckDefinition, LaneChecks, RunnerConfiguration

_CONFIG_LIMIT_BYTES = 1_048_576
_TOP_LEVEL_KEYS = frozenset({"version", "checks", "lanes"})
_CHECK_KEYS = frozenset({"argv", "cwd", "timeout_seconds"})
_CHECK_ID = re.compile(r"^[a-z][a-z0-9_]{0,63}$", re.ASCII)
_DRIVE_QUALIFIED = re.compile(r"^[A-Za-z]:")
_FIXED_LANES = (Lane.NOOP, Lane.DOCS, Lane.SYNTAX, Lane.FOCUSED, Lane.FULL)
_LANES_BY_VALUE = {lane.value: lane for lane in _FIXED_LANES}
_DEFAULT_TIMEOUT_SECONDS = 900
_WINDOWS_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)


class _RunnerSafeLoader(yaml.SafeLoader):
    """SafeLoader variant that rejects duplicate mapping keys."""


def _construct_unique_mapping(
    loader: _RunnerSafeLoader,
    node: MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as exc:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found an unhashable key",
                key_node.start_mark,
            ) from exc
        if duplicate:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found a duplicate key",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_RunnerSafeLoader.add_constructor(
    BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


class _InvalidSchema(ValueError):
    """The parsed plain YAML values do not satisfy the Runner schema."""


class _InvalidYaml(ValueError):
    """The YAML uses a prohibited syntactic feature."""


def _is_drive_qualified(value: str) -> bool:
    return _DRIVE_QUALIFIED.match(value) is not None


def _is_unc(value: str) -> bool:
    return value.startswith("//") or value.startswith("\\\\")


def _is_absolute_path_syntax(value: str) -> bool:
    return value.startswith(("/", "\\")) or _is_unc(value) or os.path.isabs(value)


def _contained_by(candidate: Path, root: Path) -> bool:
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def _is_link_or_reparse(file_stat: os.stat_result) -> bool:
    """Identify a final config-file link without resolving through it."""

    attributes = getattr(file_stat, "st_file_attributes", 0)
    return stat.S_ISLNK(file_stat.st_mode) or bool(attributes & _WINDOWS_REPARSE_POINT)


def _normalize_relative_config_path(value: object) -> str:
    """Validate a repository-relative POSIX ``--config`` value."""

    if type(value) is not str or not value or "\x00" in value:
        raise _InvalidSchema
    if "\\" in value or _is_absolute_path_syntax(value) or _is_drive_qualified(value):
        raise _InvalidSchema

    parts: list[str] = []
    for part in value.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            raise _InvalidSchema
        parts.append(part)
    return "/".join(parts) if parts else "."


def resolve_runner_config_path(config_value: object, repository_root: Path) -> Path:
    """Resolve a safe Runner-config source without exposing its location."""

    if type(config_value) is not str or not config_value or "\x00" in config_value:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_PATH_INVALID)

    try:
        raw_path = Path(config_value)
        if raw_path.is_absolute():
            return raw_path
        if (
            _is_drive_qualified(config_value)
            or _is_unc(config_value)
            or config_value.startswith("\\")
        ):
            raise _InvalidSchema

        normalized = _normalize_relative_config_path(config_value)
        candidate = repository_root.joinpath(*normalized.split("/"))
        resolved = candidate.resolve(strict=False)
        if not _contained_by(resolved, repository_root):
            raise _InvalidSchema
        return candidate
    except (OSError, RuntimeError, TypeError, ValueError, _InvalidSchema) as exc:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_PATH_INVALID) from exc


def _read_configuration_bytes(path: Path) -> bytes:
    """Read one non-symlink regular configuration file exactly once."""

    try:
        initial_stat = path.lstat()
    except (OSError, ValueError) as exc:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_UNREADABLE) from exc
    if _is_link_or_reparse(initial_stat):
        raise OperationalError(ErrorCode.RUNNER_CONFIG_PATH_INVALID)
    if not stat.S_ISREG(initial_stat.st_mode):
        raise OperationalError(ErrorCode.RUNNER_CONFIG_UNREADABLE)
    if initial_stat.st_size > _CONFIG_LIMIT_BYTES:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_TOO_LARGE)

    flags = os.O_RDONLY
    nofollow = getattr(os, "O_NOFOLLOW", 0)
    if nofollow:
        flags |= nofollow
    try:
        descriptor = os.open(path, flags)
    except (OSError, ValueError) as exc:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_UNREADABLE) from exc

    try:
        with os.fdopen(descriptor, "rb") as stream:
            opened_stat = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened_stat.st_mode):
                raise OperationalError(ErrorCode.RUNNER_CONFIG_UNREADABLE)
            if not os.path.samestat(initial_stat, opened_stat):
                raise OperationalError(ErrorCode.RUNNER_CONFIG_PATH_INVALID)
            if opened_stat.st_size > _CONFIG_LIMIT_BYTES:
                raise OperationalError(ErrorCode.RUNNER_CONFIG_TOO_LARGE)
            data = stream.read(_CONFIG_LIMIT_BYTES + 1)
    except OperationalError:
        raise
    except (OSError, ValueError) as exc:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_UNREADABLE) from exc

    if len(data) > _CONFIG_LIMIT_BYTES:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_TOO_LARGE)
    return data


def _reject_non_plain_yaml(text: str) -> None:
    """Reject aliases, anchors, and explicit tags before object construction."""

    try:
        for event in yaml.parse(text, Loader=_RunnerSafeLoader):
            if isinstance(event, AliasEvent):
                raise _InvalidYaml
            if (
                getattr(event, "anchor", None) is not None
                or getattr(event, "tag", None) is not None
            ):
                raise _InvalidYaml
    except yaml.YAMLError as exc:
        raise _InvalidYaml from exc


def normalize_runner_cwd(value: object) -> str:
    """Normalize a check cwd into a repository-relative POSIX directory path."""

    if type(value) is not str or not value or "\x00" in value:
        raise _InvalidSchema

    posix_value = value.replace("\\", "/")
    if _is_absolute_path_syntax(posix_value) or _is_drive_qualified(posix_value):
        raise _InvalidSchema

    parts: list[str] = []
    for part in posix_value.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            raise _InvalidSchema
        parts.append(part)
    return "/".join(parts) if parts else "."


def _validate_executable_token(value: str) -> None:
    if (
        value in {".", ".."}
        or "/" in value
        or "\\" in value
        or _is_drive_qualified(value)
        or _is_unc(value)
    ):
        raise _InvalidSchema


def _validate_argv(value: object) -> tuple[str, ...]:
    if type(value) is not list or not 1 <= len(value) <= 128:
        raise _InvalidSchema
    if any(type(item) is not str or not item or "\x00" in item for item in value):
        raise _InvalidSchema

    encoded_lengths: list[int] = []
    for item in value:
        try:
            encoded = item.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise _InvalidSchema from exc
        if len(encoded) > 4_096:
            raise _InvalidSchema
        encoded_lengths.append(len(encoded))
    if sum(encoded_lengths) + len(value) - 1 > 32 * 1_024:
        raise _InvalidSchema

    argv = tuple(value)
    _validate_executable_token(argv[0])
    return argv


def _validate_timeout(value: object) -> int:
    if type(value) is not int or not 1 <= value <= 3_600:
        raise _InvalidSchema
    return value


def _validate_check(check_id: object, value: object) -> CheckDefinition:
    if type(check_id) is not str or _CHECK_ID.fullmatch(check_id) is None:
        raise _InvalidSchema
    if type(value) is not dict or any(type(key) is not str for key in value):
        raise _InvalidSchema
    if "argv" not in value or not set(value).issubset(_CHECK_KEYS):
        raise _InvalidSchema

    argv = _validate_argv(value["argv"])
    cwd = normalize_runner_cwd(value.get("cwd", "."))
    timeout_seconds = (
        _DEFAULT_TIMEOUT_SECONDS
        if "timeout_seconds" not in value
        else _validate_timeout(value["timeout_seconds"])
    )
    return CheckDefinition(
        id=check_id,
        argv=argv,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
    )


def _validate_lane_list(
    lane: Lane,
    value: object,
    known_check_ids: set[str],
) -> tuple[str, ...]:
    if type(value) is not list:
        raise _InvalidSchema
    if lane is Lane.NOOP:
        if value:
            raise _InvalidSchema
        return ()
    if not value or any(type(check_id) is not str for check_id in value):
        raise _InvalidSchema
    if len(set(value)) != len(value) or any(check_id not in known_check_ids for check_id in value):
        raise _InvalidSchema
    return tuple(value)


def _validate_document(document: object) -> RunnerConfiguration:
    if type(document) is not dict or any(type(key) is not str for key in document):
        raise _InvalidSchema
    if set(document) != _TOP_LEVEL_KEYS or type(document["version"]) is not int:
        raise _InvalidSchema
    if document["version"] != 1:
        raise _InvalidSchema

    raw_checks = document["checks"]
    if type(raw_checks) is not dict or not raw_checks:
        raise _InvalidSchema
    checks = tuple(_validate_check(check_id, value) for check_id, value in raw_checks.items())
    check_ids = {definition.id for definition in checks}
    if len(check_ids) != len(checks):
        raise _InvalidSchema

    raw_lanes = document["lanes"]
    if type(raw_lanes) is not dict or any(type(key) is not str for key in raw_lanes):
        raise _InvalidSchema
    if set(raw_lanes) != set(_LANES_BY_VALUE):
        raise _InvalidSchema

    lane_mappings = tuple(
        LaneChecks(
            lane=lane,
            check_ids=_validate_lane_list(lane, raw_lanes[lane.value], check_ids),
        )
        for lane in _FIXED_LANES
    )
    referenced = {
        check_id
        for mapping in lane_mappings
        if mapping.lane is not Lane.NOOP
        for check_id in mapping.check_ids
    }
    if referenced != check_ids:
        raise _InvalidSchema
    return RunnerConfiguration(version=1, checks=checks, lanes=lane_mappings)


def load_runner_configuration(path: Path) -> RunnerConfiguration:
    """Load one strict Runner configuration from its already selected file."""

    data = _read_configuration_bytes(path)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_INVALID_YAML) from exc

    try:
        _reject_non_plain_yaml(text)
        document = yaml.load(text, Loader=_RunnerSafeLoader)
    except (_InvalidYaml, RecursionError, yaml.YAMLError) as exc:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_INVALID_YAML) from exc

    try:
        return _validate_document(document)
    except _InvalidSchema as exc:
        raise OperationalError(ErrorCode.RUNNER_CONFIG_INVALID_SCHEMA) from exc
