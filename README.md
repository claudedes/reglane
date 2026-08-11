# RegLane

RegLane is a small, deterministic, offline-first CLI that classifies a declared repository
change set and selects the strictest required regression lane. Version 0.1 selects a lane; it
does not define or run the checks represented by that lane.

The normative v0.1 behavior is defined by [`docs/spec-v0.1.md`](docs/spec-v0.1.md).

## Implemented in v0.1

- Strict, duplicate-key-aware YAML configuration validation
- Git commit-range and working-tree change collection
- Explicit changed-file override mode, including use outside a Git repository
- Repository-relative POSIX path normalization and validation
- Exact, prefix, suffix, and supported POSIX glob matching
- Fixed `noop < docs < syntax < focused < full` resolution
- Fail-closed selection failures at lane `full`
- Canonical JSON v1 and deterministic text output
- `reglane --version`, `reglane validate-config`, and `reglane select`

RegLane has no runner, command mappings, arbitrary command execution, remote integration,
network call, telemetry, AI integration, dependency graph, or SARIF output in v0.1.

## Requirements and installation

- Python 3.11 or newer
- Git available locally for range and working-tree modes

Install from a local checkout:

```console
python -m pip install .
reglane --version
```

No package-publishing workflow is included in v0.1.

## Configuration

The default file is `reglane.yml`. The top-level mapping has exactly `version` and `rules`.
Matcher groups within one rule are OR-based.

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
    lane: full
    prefixes:
      - "src/"
    suffixes:
      - ".py"
  - name: test_files
    lane: focused
    prefixes:
      - "tests/"
```

See [`examples/reglane.yml`](examples/reglane.yml) for the complete example. Unknown keys,
duplicate mapping keys, unsupported globs, empty matcher lists, invalid paths, and invalid lanes
are rejected.

## Usage

Validate configuration:

```console
reglane validate-config --config examples/reglane.yml
reglane validate-config --config examples/reglane.yml --json
```

Select from the current working tree. This unions staged tracked, unstaged tracked, and untracked
non-ignored files:

```console
reglane select --repo . --config examples/reglane.yml
reglane select --repo . --config examples/reglane.yml --json
```

Select from two commit trees only:

```console
reglane select --repo . --base BASE_REF --head HEAD_REF --json
```

Classify an authoritative explicit set without invoking Git collection:

```console
reglane select \
  --repo . \
  --config examples/reglane.yml \
  --changed-file docs/guide.md \
  --changed-file src/reglane/selector.py \
  --json
```

`--base` and `--head` must be supplied together. They cannot be combined with
`--changed-file`.

## Selection behavior

Each normalized path is matched independently. Every matching rule contributes its lane, and the
highest lane wins. A path with no matching rule produces the built-in `unknown` trigger at
`full`. A successfully empty change set produces `noop`. If the effective configuration file is
itself changed, the built-in `config_changed` trigger forces `full`.

Configuration, collection, parsing, and path-validation failures emit stable error codes and fail
closed to `full`; partial changed-file data is not returned.

Canonical JSON is one UTF-8 object followed by one LF. It contains no timestamps, host metadata,
absolute paths, environment values, raw Git diagnostics, or raw parser exceptions.

## Security and privacy

RegLane reads the selected local configuration and, in Git modes, inspects local Git state. It
invokes Git with an argument vector and `shell=False`, consumes NUL-delimited path output, and
disables external diff and text-conversion helpers. Configuration is parsed as safe plain YAML
data and cannot request command execution.

RegLane does not make network calls, contact remotes, collect telemetry, or persist repository
data. See [`SECURITY.md`](SECURITY.md) for reporting guidance.

## Dogfooding in this repository

This repository's GitHub Actions workflow uses RegLane to select the minimum CI lane for pull
requests. It compares the pull request base and head commits, records the selection JSON as an
artifact and step summary, and runs fixed workflow jobs conditionally. Pushes to `main` always run
the full Windows, macOS, and Linux validation matrix.

This is this repository's CI integration only. RegLane v0.1 still selects labels and never runs
test commands, and no reusable GitHub Action has been published.

## Development

```console
python -m pip install -e ".[dev]"
python -m ruff format --check .
python -m ruff check .
python -m pytest tests/unit
python -m pytest tests/contract
python -m pytest tests/integration
python -m build
```

See [`CONTRIBUTING.md`](CONTRIBUTING.md) before proposing changes.

## Planned, not implemented

Future work may include a runner, reusable workflow integration, package publishing, dependency
and vulnerability gates, advanced escalation policy, SARIF, and AI-assisted explanation. None of
those capabilities is part of v0.1.

## License

RegLane is licensed under the [Apache License 2.0](LICENSE). Runtime third-party licensing is
recorded in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
