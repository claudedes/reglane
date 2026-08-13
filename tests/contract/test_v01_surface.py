from __future__ import annotations

import ast
from pathlib import Path

from tests.support import PROJECT_ROOT, run_cli

EXPECTED_MODULES = {
    "__init__.py",
    "cli.py",
    "config.py",
    "errors.py",
    "executor.py",
    "git.py",
    "matcher.py",
    "models.py",
    "output.py",
    "paths.py",
    "planner.py",
    "run_config.py",
    "runner_models.py",
    "selector.py",
}


def test_v01_selection_surface_stays_separate_from_runner_planning_modules() -> None:
    modules = {path.name for path in (PROJECT_ROOT / "src" / "reglane").glob("*.py")}
    assert modules == EXPECTED_MODULES
    assert "runner.py" not in modules


def test_cli_still_rejects_the_legacy_runner_command_name(tmp_path: Path) -> None:
    completed = run_cli(tmp_path, "runner")
    assert completed.returncode == 2
    assert completed.stdout == ""


def test_command_configuration_is_rejected_and_never_executed(tmp_path: Path) -> None:
    marker = tmp_path / "must-not-exist"
    config = tmp_path / "reglane.yml"
    config.write_text(
        "version: 1\n"
        "rules:\n"
        "  - name: prohibited\n"
        "    lane: full\n"
        "    paths: [safe.txt]\n"
        f"    command: ['touch {marker}']\n",
        encoding="utf-8",
    )
    completed = run_cli(tmp_path, "validate-config", "--json")
    assert completed.returncode == 1
    assert completed.stdout == (
        '{"schema_version":"1","kind":"validation","result":"FAIL","exit_code":1,'
        '"errors":["config_invalid_schema"]}\n'
    )
    assert not marker.exists()


def test_runner_configuration_cannot_be_interpreted_as_selection_configuration(
    tmp_path: Path,
) -> None:
    (tmp_path / "reglane.yml").write_text(
        "version: 1\n"
        "checks:\n"
        "  config:\n"
        "    argv: [trusted-tool]\n"
        "lanes:\n"
        "  noop: []\n"
        "  docs: [config]\n"
        "  syntax: [config]\n"
        "  focused: [config]\n"
        "  full: [config]\n",
        encoding="utf-8",
    )
    completed = run_cli(tmp_path, "validate-config", "--json")
    assert completed.returncode == 1
    assert completed.stdout == (
        '{"schema_version":"1","kind":"validation","result":"FAIL","exit_code":1,'
        '"errors":["config_invalid_schema"]}\n'
    )


def test_runtime_imports_have_no_network_clients() -> None:
    forbidden_roots = {"aiohttp", "http", "httpx", "requests", "socket", "urllib"}
    imported_roots: set[str] = set()
    for path in (PROJECT_ROOT / "src" / "reglane").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported_roots.update(alias.name.partition(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported_roots.add(node.module.partition(".")[0])
    assert imported_roots.isdisjoint(forbidden_roots)


def test_subprocess_is_confined_to_explicit_git_and_runner_execution_modules() -> None:
    modules_importing_subprocess: set[str] = set()
    for path in (PROJECT_ROOT / "src" / "reglane").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(
            isinstance(node, ast.Import) and any(alias.name == "subprocess" for alias in node.names)
            for node in ast.walk(tree)
        ):
            modules_importing_subprocess.add(path.name)
    assert modules_importing_subprocess == {"executor.py", "git.py"}
