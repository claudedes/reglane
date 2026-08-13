# RegLane

RegLane is a small, deterministic, offline-first CLI that classifies a declared repository
change set and selects the strictest required regression lane. The frozen v0.1 surface selects a
lane; it does not define or run the checks represented by that lane. The separate Runner
executes an explicit, trusted check plan or preflights it without starting child processes.

The normative behavior is defined by [`docs/spec-v0.1.md`](docs/spec-v0.1.md) for selection and
[`docs/spec-v0.2-runner.md`](docs/spec-v0.2-runner.md) for Runner v0.2.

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

The v0.1 selector remains separate from Runner configuration and command planning. It never loads
`reglane-run.yml`, maps checks, or executes a check.

## Implemented Runner v0.2

Runner policy lives in a separate strict `reglane-run.yml`, never in `reglane.yml`. Runner accepts
an explicit lane, validates the complete configuration, builds its explicit ordered mapping, and
preflights every repository/cwd/PATH/executable boundary before any check starts.

```console
reglane run --lane focused --repo . --config reglane-run.yml
reglane run --lane focused --repo . --config reglane-run.yml --json
reglane run --lane focused --repo . --config reglane-run.yml --dry-run
reglane run --lane focused --repo . --config reglane-run.yml --dry-run --json
```

Execute mode runs required checks sequentially in declared order and continues after ordinary
non-zero exits or completed timeouts. Every check uses its literal argv with `shell=False`, the
exact preflight-resolved native executable, a freshly revalidated cwd, DEVNULL stdin, closed
unrelated descriptors or handles, and a constructed minimal child environment.

Stdout and stderr are drained concurrently as opaque bytes. Each stream retains at most 65,536
bytes in memory, reports metadata only, continues draining after truncation, and has a one-second
post-reap EOF bound.
Every check has a finite timeout (900 seconds by default, configurable from 1 through 3,600
seconds). Child output bodies are never printed or serialized.

`--dry-run` starts no child process: it does not invoke Git, a shell, test tool, executable probe,
or helper command. It reports `DRY_RUN` only after all static preflight checks succeed. `noop`
always has zero checks and does not require PATH or executable preflight.

Runner configuration is command-execution authority and must be trusted for the invocation's
privilege level. Runner is not a sandbox and cannot make repository code safe. A valid `noop`
execute invocation returns a zero-check `PASS`. See [`examples/reglane-run.yml`](examples/reglane-run.yml)
for a config example.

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

Runner JSON is a separate `kind: "run"` contract. Payloads contain only lane, safe check metadata,
statuses, bounded output metadata, and stable error codes; they never contain argv values,
configuration locations, environment values, absolute paths, or child output.

Runner JSON serialization and field order are canonical. Real execution status and output metadata
depend on the process and host and are not promised to be byte-identical across executions.

## Security and privacy

RegLane reads the selected local configuration and, in Git modes, inspects local Git state. It
invokes Git with an argument vector and `shell=False`, consumes NUL-delimited path output, and
disables external diff and text-conversion helpers. Selection configuration is parsed as safe plain
YAML data and cannot request command execution.

Runner loads only its separately selected `reglane-run.yml`. It rejects duplicate keys, unknown
fields, aliases, tags, unsafe configuration paths, cwd escapes, repository-contained PATH entries,
and repository-contained executable targets. It does not inherit arbitrary parent environment
values, invoke a shell, decode child output, or claim full process-tree supervision on Windows.

RegLane does not make network calls, contact remotes, collect telemetry, or persist repository
data. See [`SECURITY.md`](SECURITY.md) for reporting guidance.

## Dogfooding in this repository

This repository's GitHub Actions workflow uses RegLane to select the minimum CI lane for pull
requests. It compares the pull request base and head commits, records the selection JSON as an
artifact and step summary, and runs fixed workflow jobs conditionally. Pushes to `main` always run
the full Windows, macOS, and Linux validation matrix.

This is this repository's CI integration only. It still uses the v0.1 selector and does not invoke
the Runner, and no reusable GitHub Action has been published.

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

## Deliberately out of scope

Runner v0.2 adds no shell command strings, network access, plugins, remote configuration,
environment overlays, secrets manager, retries, parallel/DAG execution, container orchestration,
sandboxing, raw-output artifacts, or CI workflow adoption.

## License

RegLane is licensed under the [Apache License 2.0](LICENSE). Runtime third-party licensing is
recorded in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
