# Contributing to RegLane

Thank you for helping improve RegLane. Keep proposals small, deterministic, offline-first, and
within the currently documented scope.

## Development setup

Use Python 3.11 or newer in an isolated environment:

```console
python -m venv .venv
python -m pip install -e ".[dev]"
```

Run every validation layer before submitting a change:

```console
python -m ruff format --check .
python -m ruff check .
python -m pytest tests/unit
python -m pytest tests/contract
python -m pytest tests/integration
python -m build
```

## Change guidelines

- Read `AGENTS.md` and the relevant specification before editing.
- Preserve canonical JSON field order, stable error codes, and fail-closed behavior.
- Add or update tests at the appropriate unit, contract, and integration layer.
- Do not add command execution or network behavior under the guise of selection.
- Document any new runtime dependency and its license in `THIRD_PARTY_NOTICES.md`.
- Do not include credentials, private repository references, host paths, user data, or generated
  build artifacts.

Changes to the normative v0.1 specification must be reviewed separately from implementation
changes. A PR implementing v0.1 must not silently redefine the specification.

## Commit and pull request hygiene

Use a focused imperative commit subject. In the pull request, describe scope, security impact,
tests run, deterministic-output impact, and anything not verified. Keep unrelated refactors out of
the change.

By participating, you agree to follow `CODE_OF_CONDUCT.md`.

