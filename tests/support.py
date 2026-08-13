"""Cross-platform helpers for local-only CLI and Git integration fixtures."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).parents[1]
RUNNER_CHILD_FIXTURE = PROJECT_ROOT / "tests" / "fixtures" / "runner_child.py"


def run_cli(
    cwd: Path,
    *arguments: str,
    environment: dict[str, str] | None = None,
    timeout: float = 20.0,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    source_path = str(PROJECT_ROOT / "src")
    existing_pythonpath = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        source_path
        if not existing_pythonpath
        else os.pathsep.join((source_path, existing_pythonpath))
    )
    if environment:
        env.update(environment)
    return subprocess.run(
        (sys.executable, "-m", "reglane.cli", *arguments),
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
        shell=False,
        timeout=timeout,
    )


def git(cwd: Path, *arguments: str, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ("git", *arguments),
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=check,
        shell=False,
    )


def init_repository(path: Path) -> Path:
    path.mkdir()
    git(path, "init", "--quiet")
    git(path, "config", "user.name", "RegLane Tests")
    git(path, "config", "user.email", "reglane@example.invalid")
    return path


def commit_all(path: Path, message: str) -> str:
    git(path, "add", "--all")
    git(path, "commit", "--quiet", "-m", message)
    return git(path, "rev-parse", "HEAD").stdout.decode("ascii").strip()


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def write_config(path: Path, *, rules: str | None = None) -> None:
    rule_text = (
        rules
        or """\
  - name: docs_content
    lane: docs
    prefixes: ["docs/"]
    patterns: ["*.md"]
  - name: source_python
    lane: syntax
    prefixes: ["src/"]
    suffixes: [".py"]
  - name: test_files
    lane: focused
    prefixes: ["tests/"]
  - name: project_metadata
    lane: focused
    paths: ["pyproject.toml"]
  - name: ci_workflows
    lane: focused
    prefixes: [".github/workflows/"]
"""
    )
    write_text(path, f"version: 1\nrules:\n{rule_text}")


def write_runner_config(path: Path, *, executable: str = "trusted-tool") -> None:
    write_text(
        path,
        "version: 1\n"
        "checks:\n"
        "  config:\n"
        "    argv:\n"
        f"      - {executable}\n"
        "      - --literal\n"
        "    timeout_seconds: 120\n"
        "  unit:\n"
        "    argv:\n"
        f"      - {executable}\n"
        "      - tests/unit\n"
        "    cwd: tests\n"
        "    timeout_seconds: 300\n"
        "lanes:\n"
        "  noop: []\n"
        "  docs: [config]\n"
        "  syntax: [config]\n"
        "  focused: [config, unit]\n"
        "  full: [config, unit]\n",
    )


def make_trusted_toolchain(directory: Path) -> tuple[Path, str]:
    """Create a filesystem-only executable fixture outside a test repository."""

    toolchain = directory / "toolchain"
    toolchain.mkdir()
    executable = "trusted-tool"
    name = f"{executable}.EXE" if os.name == "nt" else executable
    tool = toolchain / name
    tool.write_bytes(b"fixture")
    if os.name != "nt":
        tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    return toolchain, executable


def python_toolchain() -> tuple[Path, str]:
    """Return the current native interpreter's resolved external toolchain."""

    executable = Path(sys.executable).resolve(strict=True)
    return executable.parent, executable.name


def install_runner_child(repository: Path) -> Path:
    """Place the controlled helper in a temporary repository workspace."""

    target = repository / "runner_child.py"
    target.write_bytes(RUNNER_CHILD_FIXTURE.read_bytes())
    return target


def write_execution_runner_config(
    path: Path,
    checks: dict[str, dict[str, Any]],
    *,
    lanes: dict[str, list[str]] | None = None,
) -> None:
    """Write a strict JSON-as-YAML Runner fixture with explicit lane mappings."""

    check_ids = list(checks)
    lane_mapping = lanes or {
        "noop": [],
        "docs": check_ids,
        "syntax": check_ids,
        "focused": check_ids,
        "full": check_ids,
    }
    write_text(
        path,
        json.dumps(
            {"version": 1, "checks": checks, "lanes": lane_mapping},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n",
    )


def json_object(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    import json

    return json.loads(completed.stdout)
