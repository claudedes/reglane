# RegLane Bootstrap Spec v0.1

## 1. Project Definition

RegLane is a **deterministic**, **offline-first**, **configuration-driven**, **fail-closed** regression test lane selector CLI.

Its purpose is to inspect a declared repository change set and select the minimum regression lane required for that change set.

RegLane does not depend on:

- AI / LLM
- network
- telemetry
- user accounts
- cloud services
- persistent database

Python version requirement:

- Python 3.11+

Core idea:

1. Collect changed files from Git or from an explicit override input.
2. Normalize every input to a repository-relative POSIX path.
3. Match each valid path against configuration rules.
4. Resolve the strictest required lane.
5. Emit deterministic JSON or text output.

RegLane selects a lane only. A lane is not a command list, and v0.1 does not execute checks.

---

## 2. v0.1 Scope

v0.1 includes only the first milestone implementation:

- configuration loading and strict validation
- Git changed-file collection
- path normalization and validation
- rule matching
- lane resolution
- fail-closed failure handling
- deterministic JSON and text output
- CLI command set
- unit and contract tests

v0.1 explicitly does **not** implement:

- an execution runner
- test command mapping
- arbitrary command execution from configuration
- third-party test orchestration
- external integrations

A future `runner.py` module is out of scope for v0.1 and must not affect its CLI, JSON, or runtime behavior.

---

## 3. Lane Model

Lane ordering is fixed and cannot be changed by configuration:

- `noop = 0`
- `docs = 1`
- `syntax = 2`
- `focused = 3`
- `full = 4`

Lane meanings:

- `noop`: collection completed successfully and confirmed that there are no changed files.
- `docs`: the repository-defined documentation-check scope is the minimum required scope.
- `syntax`: the repository-defined syntax or static-check scope is the minimum required scope.
- `focused`: the repository-defined targeted regression scope is the minimum required scope.
- `full`: the repository-defined full regression scope is required.

RegLane does not define, map, or execute the checks represented by these labels.

Resolution rules:

- Every collected changed path is classified independently after normalization.
- Multiple changed paths can map to different lanes.
- A path may match multiple rules.
- The final lane is the highest lane across all applicable matches.
- Rule order and matcher order must never reduce the final lane.
- A path with no matching configured rule resolves to `full`.
- A successfully collected empty change set resolves to `noop`.
- A configuration, collection, parsing, or path-validation failure returns `FAIL` with lane `full`; it must never return `noop`.
- The effective configuration file, when it is itself a changed repository file, always resolves to `full` through a built-in rule that configuration cannot lower.

---

## 4. Configuration Schema (`reglane.yml` v1)

Default configuration file: `reglane.yml`.

### 4.1 Minimal schema

```yaml
version: 1
rules:
  - name: docs_content
    lane: docs
    prefixes:
      - "docs/"
    patterns:
      - "*.md"
  - name: source_python
    lane: syntax
    prefixes:
      - "src/"
    suffixes:
      - ".py"
  - name: test_files
    lane: focused
    prefixes:
      - "tests/"
  - name: project_metadata
    lane: focused
    paths:
      - "pyproject.toml"
  - name: ci_workflows
    lane: focused
    prefixes:
      - ".github/workflows/"
```

The matcher groups in `docs_content` and `source_python` are intentionally OR-based. For example, `source_python` matches a path below `src/` or a path ending in `.py`.

### 4.2 Top-level schema

The top-level YAML value must be a mapping with exactly these keys:

- `version` (required): integer `1`.
- `rules` (required): a non-empty list of rule mappings.

`schema_id`, `paths.repo_root`, `strip_prefix`, a configurable lane map, and extension switches such as `allow_unknown_keys` are not part of v0.1. They must be rejected as unknown keys.

### 4.3 Rule schema

Each rule mapping may contain only these keys:

- `name` (required): a unique ASCII identifier matching `^[a-z][a-z0-9_]{0,63}$`.
- `lane` (required): one of `docs`, `syntax`, `focused`, or `full`.
- `paths` (optional): non-empty list of exact repository-relative file paths.
- `prefixes` (optional): non-empty list of repository-relative directory prefixes.
- `suffixes` (optional): non-empty list of literal file suffixes.
- `patterns` (optional): non-empty list of POSIX path glob patterns.

`noop` is not a valid rule lane. It is produced only by a successfully empty change set.

Each rule must define at least one matcher list. Empty matcher lists, an empty rule, duplicate rule names, duplicate YAML mapping keys, unknown keys, invalid scalar types, and invalid lane values are validation errors. The names `unknown` and `config_changed` are reserved for built-in triggers and cannot be used by rules.

Matcher value rules:

- `paths` are exact, normalized repository-relative file paths. They cannot end with `/` or contain glob metacharacters.
- `prefixes` are normalized repository-relative directory prefixes and must end with `/`. A prefix matches when the normalized file path starts with that prefix.
- `suffixes` are literal, case-sensitive endings. They must start with `.` and cannot contain `/` or `\\`.
- `patterns` are case-sensitive, whole-path POSIX globs. `*` matches zero or more non-`/` characters, `?` matches exactly one non-`/` character, and `**` matches zero or more characters including `/`. `**/` also matches zero or more complete directory segments. Character-class syntax and escaping are not supported in v0.1; `[` or `]` makes a pattern invalid.

For one rule, every configured matcher list is OR-based: a file matches the rule when any value in any matcher list matches. A matching rule contributes its lane once per path. There is no matcher priority.

Path matching is always case-sensitive. Normalization changes separators and removes syntactic redundancy only; it never case-folds or changes Unicode normalization.

### 4.4 Invalid configuration behavior

Configuration is parsed with a safe YAML parser that detects duplicate mapping keys and accepted only as plain mappings, lists, strings, and integers that satisfy this schema.

- Unknown configuration keys are validation errors.
- Duplicate rule names are validation errors.
- A malformed or unsupported glob is a validation error.
- A missing, unreadable, malformed, or invalid configuration is an operational failure.
- `validate-config` returns `FAIL` with exit code `1` for an invalid configuration.
- `select` returns `FAIL`, lane `full`, and exit code `1` for an invalid configuration.
- JSON error entries are stable error codes only. Raw YAML exceptions and filesystem paths must not be serialized.

Configuration contains mapping data only. It cannot request command execution or change fixed lane ordering.

---

## 5. Data Models

### 5.1 `Lane`

- Type: enum.
- Values: `noop`, `docs`, `syntax`, `focused`, `full`.
- Comparison uses the fixed numeric ordering in section 3.

### 5.2 `Rule`

- `name: str`
- `lane: Lane`
- `paths: tuple[str, ...]`
- `prefixes: tuple[str, ...]`
- `suffixes: tuple[str, ...]`
- `patterns: tuple[str, ...]`

All matcher tuples may be empty after validation except that they cannot all be empty for the same rule.

### 5.3 `ChangeSet`

- `files: tuple[str, ...]`: normalized, unique, code-point-sorted repository-relative paths.
- `base: str | None`: supplied range base, if source mode is `range`.
- `head: str | None`: supplied range head, if source mode is `range`.
- `source_mode: "range" | "working_tree" | "override"`.

`ChangeSet` exists only after successful collection. Collection failures are represented by `SelectionResult.errors`, not by a partial change set.

### 5.4 `MatchedRule`

- `path: str`
- `rule: str`
- `lane: Lane`

The reserved rule names `unknown` and `config_changed` identify built-in triggers rather than configuration rules.

### 5.5 `SelectionResult`

- `result: "PASS" | "FAIL"`
- `exit_code: int`
- `lane: Lane`
- `source_mode: "range" | "working_tree" | "override"`
- `changed_files: tuple[str, ...]`
- `triggers: tuple[MatchedRule, ...]`
- `unknown_files: tuple[str, ...]`
- `errors: tuple[str, ...]`: stable error codes only.

On a selection failure, `lane` is always `full`. `changed_files`, `triggers`, and `unknown_files` are empty rather than partial.

### 5.6 `Configuration`

- `version: Literal[1]`
- `rules: tuple[Rule, ...]`

The fail-closed policy and lane ordering are fixed program behavior, not configurable fields.

### 5.7 `ValidationResult`

- `result: "PASS" | "FAIL"`
- `exit_code: int`
- `errors: tuple[str, ...]`: stable error codes only.

`ValidationResult` is used by `validate-config`; it intentionally has no lane or changed-file fields.

---

## 6. Selection Algorithm (deterministic)

### 6.1 High-level pseudocode

```text
function select(args):
    mode = validate_invocation_and_choose_source_mode(args)
    # Parser-level invocation errors exit 2 before a SelectionResult exists.

    context = resolve_selection_root(args.repo, mode)
    # In Git modes, context is the Git worktree root.
    # In override mode, context is the supplied directory or current directory.
    # A context-resolution failure returns fail_closed(mode, error_code).

    config_path = resolve_config_path(args.config, context)
    config = load_and_validate_config(config_path)
    if config failed:
        return fail_closed(mode, config_error_codes)

    config_relative_path = path_relative_to_context_if_inside(config_path, context)

    changes = collect_changes(args, context, mode)
    if collection failed:
        return fail_closed(mode, collection_error_codes)

    chosen_lane = noop
    triggers = []
    unknown = []

    for path in changes.files:
        # files is already normalized, unique, and code-point sorted.
        if path == config_relative_path:
            chosen_lane = max_lane(chosen_lane, full)
            triggers.append(MatchedRule(path, "config_changed", full))
            continue

        matches = [rule for rule in config.rules if rule_matches(path, rule)]
        if matches is empty:
            chosen_lane = max_lane(chosen_lane, full)
            unknown.append(path)
            triggers.append(MatchedRule(path, "unknown", full))
            continue

        for rule in matches:
            chosen_lane = max_lane(chosen_lane, rule.lane)
            triggers.append(MatchedRule(path, rule.name, rule.lane))

    if changes.files is empty:
        chosen_lane = noop

    return success(
        lane=chosen_lane,
        source_mode=changes.source_mode,
        changed_files=changes.files,
        triggers=sort_by(path, lane_rank, rule),
        unknown_files=sort_unique(unknown),
        errors=[]
    )

function fail_closed(mode, error_codes):
    return SelectionResult(
        result=FAIL,
        exit_code=1,
        lane=full,
        source_mode=mode,
        changed_files=[],
        triggers=[],
        unknown_files=[],
        errors=sort_unique(error_codes)
    )
```

No invalid path may be silently skipped. A collection record that cannot be normalized or parsed is a collection failure and uses `fail_closed`.

### 6.2 Change source and Git collection semantics

Exactly one source mode applies to `select`:

- `range`: both `--base <ref>` and `--head <ref>` are supplied. RegLane compares those two resolved commit trees only. It does not include staged, unstaged, untracked, or ignored files.
- `working_tree`: neither range flags nor `--changed-file` is supplied. RegLane unions tracked staged changes, tracked unstaged changes, and untracked non-ignored files.
- `override`: one or more `--changed-file <path>` values are supplied. These values are the complete authoritative input change set. RegLane does not invoke Git collection in this mode.

`--base` and `--head` must be supplied together. `--changed-file` cannot be combined with either range flag. These are invocation errors with exit code `2`.

For `range` mode, both refs must resolve to commits before diff collection. Invalid or unavailable refs are collection failures; RegLane does not fall back to the working tree.

For `working_tree` mode, RegLane collects:

- staged tracked changes by comparing `HEAD` with the index;
- unstaged tracked changes by comparing the index with the working tree;
- untracked files reported by Git after standard ignore rules are applied.

Ignored untracked files are deliberately excluded from the default working-tree change set. A caller that needs an ignored path classified must supply it explicitly through `--changed-file`.

Git status treatment:

- `A`, `M`, `D`, and type changes contribute their reported file path.
- `R` contributes both the source path and destination path.
- A rename reported as a delete plus an add produces the same two-path classification.
- Unmerged, malformed, or unsupported status records are collection failures.

Git collection must use NUL-delimited output, never line-delimited quoted paths. It must not invoke an external diff or text-conversion helper. All Git arguments are passed as an argument vector with `shell=False`.

`--repo` may point at a directory at or below a non-bare Git worktree. In Git modes, RegLane discovers the worktree root and emits paths relative to that root. In override mode, `--repo` names only the existing directory that defines repository-relative input and the default configuration location; it need not be a Git repository.

Detached `HEAD` is supported when it resolves to a commit. A missing Git executable, missing repository directory, non-Git directory in a Git mode, bare repository, unborn or unresolved `HEAD` in working-tree mode, invalid ref, or Git command failure is a collection failure and resolves to `FAIL` with lane `full`.

### 6.3 Path normalization and matching

All change and configuration path matchers use repository-relative POSIX strings.

Normalization rules:

- Convert `\\` separators to `/`.
- Collapse duplicate `/` separators and remove `.` segments.
- Reject an empty path after normalization.
- Reject a changed-file path ending in `/`, because change sets contain files rather than directories.
- Reject any absolute POSIX path, drive-qualified path, UNC path, NUL byte, or `..` segment.
- Preserve letter case and Unicode code points exactly. Do not case-fold, resolve symlinks, or apply Unicode normalization.

The same normalizer applies to explicit changed files and configuration path-like matcher values, with the matcher-specific trailing-slash rules in section 4. A rule is evaluated against the complete normalized file path. Exact paths, prefixes, suffixes, and glob patterns are all OR-based within a rule; matching has no priority.

Git stores a symlink as a path entry. RegLane classifies that entry path only and never resolves its target. A submodule pointer change is likewise classified as its own path only; RegLane does not recurse into another repository.

### 6.4 Unknown, zero-change, and configuration-file behavior

- A changed path with no configured match is appended to `unknown_files` and produces the built-in `unknown` trigger at lane `full`.
- `unknown_files` contains exactly the normalized changed files with no configured match, sorted and deduplicated.
- A successful empty `ChangeSet` produces `PASS`, lane `noop`, and empty arrays.
- A failure to collect or normalize a change set never produces `noop`.
- If the effective configuration file is inside the selection root and appears in `ChangeSet.files`, it produces the built-in `config_changed` trigger at lane `full`. Configured rules are not evaluated for that path.

### 6.5 Failure handling and deterministic assembly

- Expected failures use stable error codes such as `config_invalid_yaml`, `config_invalid_schema`, `git_ref_invalid`, `git_collection_failed`, or `path_invalid`.
- Raw exception text, Git stderr, config filenames, repository locations, refs, and environment data are not included in JSON output.
- Arrays are deduplicated and sorted by Unicode code point. Triggers are sorted by `(path, lane rank, rule)`.
- The fixed lane ordering is the only lane comparison mechanism.
- No source-mode fallback, rule order, filesystem case behavior, locale, clock, network state, or host metadata may affect a selection result for the same declared inputs.

---

## 7. CLI Contract

### 7.1 Supported commands

- `reglane --version`
- `reglane validate-config [--config <path>] [--json]`
- `reglane select [--repo <path>] [--config <path>] [--base <ref> --head <ref>] [--changed-file <path> ...] [--json]`

`reglane --version` writes one stable version line to stdout, exits `0`, and does not read configuration or invoke Git.

### 7.2 Flags and source selection

- `--repo`: existing directory used to find the Git worktree in Git modes, or the selection root in override mode. It defaults to the current directory.
- `--config`: configuration file. For `select`, a relative value resolves against the selection root and defaults to `reglane.yml` in that root. For `validate-config`, a relative value resolves against the current directory and has the same default filename.
- `--base`: range base ref. It is valid only with `--head`.
- `--head`: range head ref. It is valid only with `--base`.
- `--changed-file`: repeatable repository-relative path. One or more values select override mode and replace, rather than merge with, automatic Git collection.
- `--json`: emit the command-specific JSON v1 payload.

The selector uses working-tree mode when none of `--base`, `--head`, and `--changed-file` is supplied. A ref beginning with `-` or containing a NUL byte is invalid before invoking Git.

### 7.3 Exit codes

- `0`: command completed successfully. A successful selection can have any lane, including `full` or `noop`.
- `1`: expected operational failure. This includes invalid or unreadable configuration, invalid resolved refs, Git collection failure, repository failure, or invalid change path. `select` fails closed to lane `full`.
- `2`: parser-level invocation error, including invalid command syntax, incompatible source flags, or a missing required flag value.
- `3`: unexpected internal failure. A parsed `select --json` request must still emit a fail-closed selection payload with error code `internal_error`.

### 7.4 Output behavior

- For a validly parsed command with `--json`, stdout contains exactly one UTF-8 JSON object and no other stdout text.
- Expected operational errors are represented by JSON error codes; raw subprocess and parser text are not included in that payload.
- Text mode prints a compact summary and uses a deterministic escaped representation for control characters in paths. It must not print absolute filesystem locations, raw Git stderr, or environment values.
- Parser-level invocation errors write diagnostics to stderr and return `2`. JSON output is not guaranteed when parsing itself fails.

---

## 8. JSON Contract

### 8.1 General rules

All JSON v1 payloads are canonical UTF-8 JSON: Unicode is emitted without ASCII escaping, insignificant whitespace is omitted, trigger-object keys are emitted as `path`, `rule`, `lane`, and one final LF terminates the object. Top-level keys are emitted in the order documented below. Arrays use the ordering rules in section 6.5. The examples are formatted only for readability.

No JSON payload may contain timestamps, durations, absolute filesystem paths, hostnames, usernames, random identifiers, environment values, raw exception text, raw Git output, or command mappings.

The common envelope for all successful parses with `--json` is:

- `schema_version`: exactly `"1"`.
- `kind`: `"selection"` or `"validation"`.
- `result`: `"PASS"` or `"FAIL"`.
- `exit_code`: the process exit code.
- `errors`: sorted array of stable error-code strings; empty on success.

`kind` is required so a saved JSON payload is self-describing without relying on the invoking command.

### 8.2 Selection payload

A selection payload contains exactly these top-level fields in this order:

- `schema_version`
- `kind`
- `result`
- `exit_code`
- `lane`
- `source_mode`
- `changed_files`
- `triggers`
- `unknown_files`
- `errors`

Field meanings:

- `lane`: one of the five fixed lane names. It is `full` for a failed selection.
- `source_mode`: `range`, `working_tree`, or `override`.
- `changed_files`: normalized, unique, sorted changed paths. It is empty on a selection failure.
- `triggers`: sorted objects with exactly `path`, `rule`, and `lane`. It is empty on a selection failure.
- `unknown_files`: required for every selection payload. It is the sorted set of unmatched paths on a successful selection and is empty when no unmatched paths are known or the selection fails.

### 8.3 Validation payload

A validation payload contains exactly these top-level fields in this order:

- `schema_version`
- `kind`
- `result`
- `exit_code`
- `errors`

It has no lane, change-set, trigger, or source-mode fields because it performs no selection.

### 8.4 Example payloads

#### A) docs

```json
{
  "schema_version": "1",
  "kind": "selection",
  "result": "PASS",
  "exit_code": 0,
  "lane": "docs",
  "source_mode": "working_tree",
  "changed_files": ["docs/guide.md"],
  "triggers": [
    {"path": "docs/guide.md", "rule": "docs_content", "lane": "docs"}
  ],
  "unknown_files": [],
  "errors": []
}
```

#### B) focused

```json
{
  "schema_version": "1",
  "kind": "selection",
  "result": "PASS",
  "exit_code": 0,
  "lane": "focused",
  "source_mode": "range",
  "changed_files": [".github/workflows/ci.yml", "pyproject.toml"],
  "triggers": [
    {"path": ".github/workflows/ci.yml", "rule": "ci_workflows", "lane": "focused"},
    {"path": "pyproject.toml", "rule": "project_metadata", "lane": "focused"}
  ],
  "unknown_files": [],
  "errors": []
}
```

#### C) full / unknown

```json
{
  "schema_version": "1",
  "kind": "selection",
  "result": "PASS",
  "exit_code": 0,
  "lane": "full",
  "source_mode": "override",
  "changed_files": ["mystery/unknown.bin"],
  "triggers": [
    {"path": "mystery/unknown.bin", "rule": "unknown", "lane": "full"}
  ],
  "unknown_files": ["mystery/unknown.bin"],
  "errors": []
}
```

#### D) noop

```json
{
  "schema_version": "1",
  "kind": "selection",
  "result": "PASS",
  "exit_code": 0,
  "lane": "noop",
  "source_mode": "working_tree",
  "changed_files": [],
  "triggers": [],
  "unknown_files": [],
  "errors": []
}
```

#### E) fail-closed selection

```json
{
  "schema_version": "1",
  "kind": "selection",
  "result": "FAIL",
  "exit_code": 1,
  "lane": "full",
  "source_mode": "working_tree",
  "changed_files": [],
  "triggers": [],
  "unknown_files": [],
  "errors": ["git_collection_failed"]
}
```

#### F) validation

```json
{
  "schema_version": "1",
  "kind": "validation",
  "result": "PASS",
  "exit_code": 0,
  "errors": []
}
```

---

## 9. Security Requirements

- Parse YAML with a safe parser and accept only the documented plain-data schema.
- Do not construct arbitrary objects from YAML.
- Do not execute configuration values, tests, or user-supplied commands.
- Invoke only the local Git executable through an explicit argument vector with `shell=False`.
- Reject unsafe ref values before invoking Git and never interpolate refs or paths into a shell command.
- Use NUL-delimited Git output and disable external-diff and text-conversion behavior.
- Do not make network calls or perform remote Git operations.
- Do not dump environment values or require a privileged CI environment.
- Emit repository-relative paths only; never serialize absolute filesystem locations or raw external diagnostics.
- Reject traversal-like and absolute change paths rather than resolving them through the filesystem.
- Do not resolve symlinks while normalizing or matching paths.

v0.1 has no runner and no configuration-driven command execution. Its only side effects are reading the selected configuration, inspecting local Git state when Git mode is used, and writing the requested CLI output.

---

## 10. Package Architecture

```
src/reglane/
├── __init__.py
├── cli.py
├── config.py
├── models.py
├── git.py
├── paths.py
├── matcher.py
├── selector.py
├── output.py
└── errors.py

tests/
├── unit/
└── contract/
```

`runner.py` is a future module and is intentionally absent from the v0.1 package architecture.

### Module responsibilities

- `cli.py`: argument parsing, source-mode selection, dispatch, and exit-code handling.
- `config.py`: safe configuration loading and strict schema validation.
- `models.py`: lane, rule, change-set, result, and trigger data structures.
- `git.py`: local Git context discovery and NUL-delimited change collection.
- `paths.py`: platform-independent normalization and path validation.
- `matcher.py`: exact, prefix, suffix, and glob matching.
- `selector.py`: built-in safeguards and highest-lane resolution.
- `output.py`: deterministic JSON and text rendering.
- `errors.py`: stable expected error codes and typed internal failures.

---

## 11. Test Matrix

The test matrix combines selection, contract, security, and cross-platform requirements.

### 11.1 Unit test coverage

1. docs only resolves to `docs`.
2. source only resolves to `syntax`.
3. docs plus source resolves to the higher lane.
4. multiple rules matching one path produce one trigger per matching rule.
5. multiple paths and multiple rules always select the highest lane.
6. an unknown path resolves to `full` and is present in `unknown_files`.
7. successful empty collection resolves to `noop`.
8. failed Git collection resolves to `FAIL` and lane `full`, never `noop`.
9. malformed YAML is a validation failure.
10. unknown top-level or rule key is a validation failure.
11. duplicate rule names, empty rules, empty matcher lists, invalid lane, and invalid glob are validation failures.
12. Windows separators normalize to the same classification as POSIX separators.
13. path matching remains case-sensitive and preserves input case.
14. absolute, traversal-like, empty, directory-like, and NUL-containing changed-file inputs fail closed.
15. renamed files classify both source and destination paths, including a high-risk source renamed to a lower-risk destination.
16. deleted files classify the removed path.
17. newly added files classify the added path.
18. staged and unstaged tracked changes are both included in working-tree mode.
19. untracked non-ignored files are included and ignored untracked files are excluded in working-tree mode.
20. a changed effective configuration file resolves to `full` independently of configured rules.
21. `.github/workflows/ci.yml` matches a prefix rule rather than an exact directory path.
22. Unicode file names retain their Unicode code points and are serialized deterministically.
23. symlink and submodule path entries are classified without target traversal or recursion.
24. repeated selection over the same declared inputs produces byte-identical JSON.
25. JSON and text failure output contain no absolute filesystem location, raw Git diagnostic, environment value, or command mapping; text mode escapes control characters in paths.
26. `--changed-file` replaces Git collection and cannot be combined with `--base` or `--head`.
27. one of `--base` or `--head` alone is an invocation error; invalid paired refs fail closed.
28. detached `HEAD` succeeds when resolvable; non-Git, bare, and unborn-repository working-tree modes fail closed.

### 11.2 Contract tests

- Validate exact JSON field sets, field order, value sets, and UTF-8 serialization for selection and validation payloads.
- Validate `unknown_files` is present in every selection JSON payload, including `noop` and failure payloads.
- Validate `source_mode` reports `range`, `working_tree`, or `override` correctly.
- Validate stable ordering of `changed_files`, `unknown_files`, triggers, and error codes.
- Validate rule-list order cannot change lane resolution or JSON ordering.
- Validate operational failures produce only stable error codes and a fail-closed selection payload.
- Validate that v0.1 exposes no runner command, command list, or configuration command execution.

### 11.3 Integration behavior

- A temporary local Git repository covers `A`, `M`, `D`, and `R` records without any remote interaction.
- `select --base <ref> --head <ref>` reads committed range changes only.
- default `select` unions staged, unstaged, and untracked non-ignored changes.
- `select --changed-file <path>` works without a Git repository when a selection root and configuration are available.
- `validate-config --json` and `select --json` conform to their separate JSON v1 payloads.
- Windows, macOS, and Linux CI exercise the same fixture inputs and compare classification results.

---

## 12. Definition of Done (PR #1)

Release condition for v0.1:

- package installs cleanly
- `reglane --version` works
- `reglane validate-config` works for valid and invalid configuration
- `reglane select` works in text and JSON modes
- unit tests pass
- contract tests pass
- lint passes
- build succeeds
- CI passes on Windows, macOS, and Linux for the documented cross-platform fixtures
- deterministic JSON v1 contracts are locked and pinned
- README accurately distinguishes implemented and planned functionality
- no runner, command mapping, arbitrary command execution, network call, or hidden runtime side effect exists in v0.1

---

## 13. Future Work (Not in v0.1)

- runner implementation and command orchestration
- reusable workflow integration
- package publishing workflow
- dependency graph and vulnerability gates
- advanced escalation policy
- SARIF output support
- AI-assisted explanation text

---

## 14. Self-Consistency Constraints (for public repository handoff)

- This document is normative for v0.1 selection behavior.
- No product-specific names, source-history references, business-domain semantics, local-machine locations, or internal test names may appear.
- No user data, credentials, host information, or environment values may appear in examples or output contracts.
- No unverified source claim or copied implementation is implied by this specification.
- Future work must not be treated as an implementation requirement for PR #1.
