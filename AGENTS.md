# RegLane Agent Rules

These rules apply to the entire repository.

## Normative source

- `docs/spec-v0.1.md` is the frozen normative specification for v0.1.
- Do not modify that specification while implementing or fixing PR #1.
- If an actual contradiction or blocking ambiguity is found, identify the conflicting sections and
  stop only the affected work instead of inventing behavior.

## v0.1 scope boundary

- Keep the package limited to the modules listed in specification section 10.
- Do not add a runner, command mappings, configuration-driven execution, network or telemetry,
  publishing automation, reusable action packaging, AI integration, dependency graphs, or SARIF.
- Prefer Python's standard library. Any runtime dependency requires a documented license review.
- Do not read or copy implementation from another project or private repository.

## Before modifying code

State the requirement understanding, planned files, files intentionally left unchanged, success
criteria, risks, and validation commands.

## Implementation constraints

- Python 3.11+ is the minimum supported runtime.
- Treat all configuration, collection, parsing, and path errors as fail-closed where specified.
- Never include absolute paths, environment values, raw exception text, raw Git diagnostics, or
  host details in product output.
- Git subprocesses must use explicit argument vectors, `shell=False`, NUL-delimited path output,
  and no external diff or text conversion.
- Preserve deterministic ordering and canonical JSON byte output.

## Required validation

Run formatter, linter, unit tests, contract tests, integration tests, package build and artifact
inspection, isolated wheel installation, installed entry-point smoke tests, deterministic output
checks, Git A/M/D/R and working-tree coverage, fail-closed checks, leakage scans, and runtime
license review. Do not claim completion while a required check is failing.

