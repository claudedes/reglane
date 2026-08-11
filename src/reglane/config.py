"""Safe YAML loading and strict RegLane v1 schema validation."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode
from yaml.resolver import BaseResolver

from reglane.errors import ErrorCode, OperationalError
from reglane.models import Configuration, Lane, Rule, ValidationResult
from reglane.paths import (
    InvalidRepositoryPath,
    normalize_exact_path,
    normalize_glob_pattern,
    normalize_prefix,
    normalize_suffix,
)

_TOP_LEVEL_KEYS = frozenset({"version", "rules"})
_RULE_KEYS = frozenset({"name", "lane", "paths", "prefixes", "suffixes", "patterns"})
_MATCHER_KEYS = ("paths", "prefixes", "suffixes", "patterns")
_RESERVED_RULE_NAMES = frozenset({"unknown", "config_changed"})
_RULE_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$", re.ASCII)
_RULE_LANES = {
    "docs": Lane.DOCS,
    "syntax": Lane.SYNTAX,
    "focused": Lane.FOCUSED,
    "full": Lane.FULL,
}


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """SafeLoader variant that rejects duplicate mapping keys."""


def _construct_unique_mapping(
    loader: _UniqueKeySafeLoader,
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


_UniqueKeySafeLoader.add_constructor(
    BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


class _InvalidSchema(ValueError):
    pass


def _matcher_values(rule_data: dict[Any, Any], key: str) -> tuple[str, ...]:
    if key not in rule_data:
        return ()

    raw_values = rule_data[key]
    if type(raw_values) is not list or not raw_values:
        raise _InvalidSchema
    if any(type(value) is not str for value in raw_values):
        raise _InvalidSchema

    normalizer = {
        "paths": normalize_exact_path,
        "prefixes": normalize_prefix,
        "suffixes": normalize_suffix,
        "patterns": normalize_glob_pattern,
    }[key]
    try:
        return tuple(normalizer(value) for value in raw_values)
    except InvalidRepositoryPath as exc:
        raise _InvalidSchema from exc


def _validate_rule(raw_rule: object, names: set[str]) -> Rule:
    if type(raw_rule) is not dict:
        raise _InvalidSchema
    if any(type(key) is not str for key in raw_rule):
        raise _InvalidSchema
    if not {"name", "lane"}.issubset(raw_rule) or not set(raw_rule).issubset(_RULE_KEYS):
        raise _InvalidSchema

    name = raw_rule["name"]
    lane_name = raw_rule["lane"]
    if (
        type(name) is not str
        or _RULE_NAME.fullmatch(name) is None
        or name in _RESERVED_RULE_NAMES
        or name in names
    ):
        raise _InvalidSchema
    if type(lane_name) is not str or lane_name not in _RULE_LANES:
        raise _InvalidSchema

    matchers = {key: _matcher_values(raw_rule, key) for key in _MATCHER_KEYS}
    if not any(matchers.values()):
        raise _InvalidSchema

    names.add(name)
    return Rule(
        name=name,
        lane=_RULE_LANES[lane_name],
        paths=matchers["paths"],
        prefixes=matchers["prefixes"],
        suffixes=matchers["suffixes"],
        patterns=matchers["patterns"],
    )


def _validate_document(document: object) -> Configuration:
    if type(document) is not dict:
        raise _InvalidSchema
    if any(type(key) is not str for key in document) or set(document) != _TOP_LEVEL_KEYS:
        raise _InvalidSchema
    if type(document["version"]) is not int or document["version"] != 1:
        raise _InvalidSchema

    raw_rules = document["rules"]
    if type(raw_rules) is not list or not raw_rules:
        raise _InvalidSchema

    names: set[str] = set()
    rules = tuple(_validate_rule(raw_rule, names) for raw_rule in raw_rules)
    return Configuration(version=1, rules=rules)


def load_configuration(path: Path) -> Configuration:
    """Load one configuration or raise an expected stable-code failure."""

    try:
        with path.open("r", encoding="utf-8") as stream:
            document = yaml.load(stream, Loader=_UniqueKeySafeLoader)
    except UnicodeError as exc:
        raise OperationalError(ErrorCode.CONFIG_INVALID_YAML) from exc
    except (OSError, ValueError) as exc:
        raise OperationalError(ErrorCode.CONFIG_UNREADABLE) from exc
    except yaml.YAMLError as exc:
        raise OperationalError(ErrorCode.CONFIG_INVALID_YAML) from exc

    try:
        return _validate_document(document)
    except _InvalidSchema as exc:
        raise OperationalError(ErrorCode.CONFIG_INVALID_SCHEMA) from exc


def validate_configuration(path: Path) -> ValidationResult:
    """Return the command-specific validation result model."""

    try:
        load_configuration(path)
    except OperationalError as exc:
        return ValidationResult(result="FAIL", exit_code=1, errors=exc.codes)
    return ValidationResult(result="PASS", exit_code=0, errors=())
