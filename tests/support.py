"""Cross-platform helpers for local-only CLI and Git integration fixtures."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).parents[1]


def run_cli(
    cwd: Path,
    *arguments: str,
    environment: dict[str, str] | None = None,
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


def json_object(completed: subprocess.CompletedProcess[str]) -> dict[str, Any]:
    import json

    return json.loads(completed.stdout)
