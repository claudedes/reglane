from __future__ import annotations

import os
from pathlib import Path

import pytest

from reglane import planner
from reglane.errors import ErrorCode, OperationalError
from reglane.models import Lane
from reglane.output import render_run_json
from reglane.planner import (
    cleanup_private_environment,
    create_private_environment,
    plan_runner_invocation,
    resolve_check_cwd,
    windows_executable_candidates,
)
from reglane.runner_models import CheckStatus, RunMode, RunStatus
from tests.support import make_trusted_toolchain, write_runner_config, write_text


def _repository_with_config(tmp_path: Path) -> tuple[Path, Path, str]:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "tests").mkdir()
    toolchain, executable = make_trusted_toolchain(tmp_path)
    write_runner_config(repository / "reglane-run.yml", executable=executable)
    return repository, toolchain, executable


def _environment(toolchain: Path) -> dict[str, str]:
    return {"PATH": str(toolchain), "REGLANE_TEST_SECRET": "must-not-leak"}


def test_valid_config_resolves_exact_ordered_explicit_plan(tmp_path: Path) -> None:
    repository, toolchain, _executable = _repository_with_config(tmp_path)
    focused = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    docs = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.DOCS,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert focused.result is RunStatus.DRY_RUN
    assert focused.mode is RunMode.DRY_RUN
    assert [check.id for check in focused.checks] == ["config", "unit"]
    assert [check.status for check in focused.checks] == [CheckStatus.PLANNED, CheckStatus.PLANNED]
    assert [check.id for check in docs.checks] == ["config"]
    assert all(check.cwd in {".", "tests"} for check in focused.checks)


def test_check_mapping_order_cannot_change_plan_or_dry_run_json(tmp_path: Path) -> None:
    repository = tmp_path / "repository"
    repository.mkdir()
    toolchain, executable = make_trusted_toolchain(tmp_path)
    first = f"""\
version: 1
checks:
  alpha:
    argv: [{executable}, alpha]
  beta:
    argv: [{executable}, beta]
lanes:
  noop: []
  docs: [alpha]
  syntax: [alpha]
  focused: [beta, alpha]
  full: [beta, alpha]
"""
    second = f"""\
version: 1
checks:
  beta:
    argv: [{executable}, beta]
  alpha:
    argv: [{executable}, alpha]
lanes:
  noop: []
  docs: [alpha]
  syntax: [alpha]
  focused: [beta, alpha]
  full: [beta, alpha]
"""
    config = repository / "reglane-run.yml"
    write_text(config, first)
    first_result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    write_text(config, second)
    second_result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert [check.id for check in first_result.checks] == ["beta", "alpha"]
    assert render_run_json(first_result) == render_run_json(second_result)


def test_noop_skips_environment_and_executable_preflight(tmp_path: Path) -> None:
    repository, _toolchain, _executable = _repository_with_config(tmp_path)
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.NOOP,
        dry_run=True,
        parent_environment={},
    )
    assert result.result is RunStatus.DRY_RUN
    assert result.exit_code == 0
    assert result.checks == ()
    assert result.errors == ()


def test_noop_execute_starts_zero_processes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, _toolchain, _executable = _repository_with_config(tmp_path)
    starts = 0

    def prohibited(*_arguments: object, **_kwargs: object) -> object:
        nonlocal starts
        starts += 1
        raise AssertionError("noop must not spawn")

    monkeypatch.setattr("reglane.executor.subprocess.Popen", prohibited)
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.NOOP,
        dry_run=False,
        parent_environment={},
    )

    assert result.result is RunStatus.PASS
    assert result.exit_code == 0
    assert result.checks == ()
    assert result.errors == ()
    assert starts == 0


def test_constructed_environment_excludes_parent_values_and_is_outside_repository(
    tmp_path: Path,
) -> None:
    repository, toolchain, _executable = _repository_with_config(tmp_path)
    environment = create_private_environment(
        repository,
        {
            "PATH": str(toolchain),
            "CI_TOKEN": "must-not-inherit",
            "PYTHONPATH": "must-not-inherit",
            "HOME": "must-not-inherit",
        },
    )
    try:
        values = environment.as_dict()
        assert "CI_TOKEN" not in values
        assert "PYTHONPATH" not in values
        assert "must-not-inherit" not in values.values()
        assert str(repository) not in values["HOME"]
        if os.name == "nt":
            assert values["PATHEXT"] == ".COM;.EXE"
            assert values["TEMP"] == values["TMP"]
            assert values["USERPROFILE"] == values["HOME"]
        else:
            assert set(values) == {"PATH", "HOME", "TMPDIR"}
    finally:
        assert cleanup_private_environment(environment)


def test_missing_executable_fails_before_any_check_can_start(tmp_path: Path) -> None:
    repository, toolchain, _executable = _repository_with_config(tmp_path)
    config = repository / "reglane-run.yml"
    content = config.read_text(encoding="utf-8").replace(
        "- trusted-tool\n      - tests/unit",
        "- missing-tool\n      - tests/unit",
    )
    config.write_text(content, encoding="utf-8")
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert result.result is RunStatus.FAIL
    assert result.errors == (ErrorCode.EXECUTABLE_NOT_FOUND.value,)
    assert result.checks[0].status is CheckStatus.NOT_RUN
    assert result.checks[0].error_code == ErrorCode.NOT_RUN_PREFLIGHT.value
    assert result.checks[1].status is CheckStatus.ERROR
    assert result.checks[1].error_code == ErrorCode.EXECUTABLE_NOT_FOUND.value


def test_repository_path_entry_is_rejected_for_every_planned_check(tmp_path: Path) -> None:
    repository, _toolchain, _executable = _repository_with_config(tmp_path)
    (repository / "toolchain").mkdir()
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment={"PATH": str(repository / "toolchain")},
    )
    assert result.result is RunStatus.FAIL
    assert result.errors == (ErrorCode.ENVIRONMENT_INVALID.value,)
    assert {check.status for check in result.checks} == {CheckStatus.ERROR}


@pytest.mark.parametrize("path_value", ["", "relative-toolchain", "/tmp/../tmp"])
def test_empty_relative_or_dot_segment_path_is_fail_closed(
    tmp_path: Path,
    path_value: str,
) -> None:
    repository, _toolchain, _executable = _repository_with_config(tmp_path)
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.DOCS,
        dry_run=True,
        parent_environment={"PATH": path_value},
    )
    assert result.errors == (ErrorCode.ENVIRONMENT_INVALID.value,)
    assert result.checks[0].status is CheckStatus.ERROR


def test_cwd_symlink_escape_is_fail_closed(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("Windows symlink creation depends on host policy")
    repository, toolchain, _executable = _repository_with_config(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (repository / "tests").rmdir()
    os.symlink(outside, repository / "tests")
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert result.result is RunStatus.FAIL
    assert result.errors == (ErrorCode.CHECK_CWD_INVALID.value,)
    assert result.checks[0].status is CheckStatus.NOT_RUN
    assert result.checks[1].status is CheckStatus.ERROR


def test_config_path_traversal_and_config_symlink_are_rejected(tmp_path: Path) -> None:
    repository, toolchain, _executable = _repository_with_config(tmp_path)
    traversal = plan_runner_invocation(
        repository=repository,
        config_value="../outside.yml",
        lane=Lane.DOCS,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert traversal.errors == (ErrorCode.RUNNER_CONFIG_PATH_INVALID.value,)

    if os.name == "nt":
        return
    external = tmp_path / "external-run.yml"
    external.write_text(
        (repository / "reglane-run.yml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    (repository / "reglane-run.yml").unlink()
    os.symlink(external, repository / "reglane-run.yml")
    symlink = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.DOCS,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert symlink.errors == (ErrorCode.RUNNER_CONFIG_PATH_INVALID.value,)


def test_executable_symlink_into_repository_is_untrusted(tmp_path: Path) -> None:
    if os.name == "nt":
        pytest.skip("Windows symlink creation depends on host policy")
    repository, toolchain, executable = _repository_with_config(tmp_path)
    repository_tool = repository / executable
    write_text(repository_tool, "fixture\n")
    repository_tool.chmod(repository_tool.stat().st_mode | 0o100)
    (toolchain / executable).unlink()
    os.symlink(repository_tool, toolchain / executable)
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.DOCS,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert result.errors == (ErrorCode.EXECUTABLE_UNTRUSTED.value,)
    assert result.checks[0].error_code == ErrorCode.EXECUTABLE_UNTRUSTED.value


def test_non_regular_executable_candidate_is_untrusted(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository_with_config(tmp_path)
    tool = toolchain / (f"{executable}.EXE" if os.name == "nt" else executable)
    tool.unlink()
    tool.mkdir()
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.DOCS,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert result.errors == (ErrorCode.EXECUTABLE_UNTRUSTED.value,)


def test_windows_executable_suffix_policy_is_platform_independent() -> None:
    assert windows_executable_candidates("trusted-tool") == (
        "trusted-tool.COM",
        "trusted-tool.EXE",
    )
    assert windows_executable_candidates("trusted-tool.ExE") == ("trusted-tool.ExE",)
    with pytest.raises(OperationalError) as raised:
        windows_executable_candidates("trusted-tool.CmD")
    assert raised.value.codes == (ErrorCode.EXECUTABLE_UNTRUSTED.value,)
    with pytest.raises(OperationalError) as raised:
        windows_executable_candidates("trusted-tool.BaT")
    assert raised.value.codes == (ErrorCode.EXECUTABLE_UNTRUSTED.value,)


def test_cwd_resolution_rejects_traversal_and_accepts_nested_directory(tmp_path: Path) -> None:
    repository, _toolchain, _executable = _repository_with_config(tmp_path)
    assert resolve_check_cwd(repository, "tests") == (repository / "tests").resolve()
    with pytest.raises(OperationalError) as raised:
        resolve_check_cwd(repository, "../outside")
    assert raised.value.codes == (ErrorCode.CHECK_CWD_INVALID.value,)


def test_dry_run_result_is_canonical_for_fixed_preflight_state_and_private(tmp_path: Path) -> None:
    repository, toolchain, _executable = _repository_with_config(tmp_path)
    first = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    second = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    first_json = render_run_json(first)
    assert first_json.encode("utf-8") == render_run_json(second).encode("utf-8")
    assert str(repository) not in first_json
    assert str(toolchain) not in first_json
    assert "must-not-leak" not in first_json
    assert "trusted-tool" not in first_json
    assert "&&" not in first_json


def test_planner_execute_mode_reaches_process_spawn_and_returns_stable_failure(
    tmp_path: Path,
) -> None:
    repository, toolchain, _executable = _repository_with_config(tmp_path)
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.DOCS,
        dry_run=False,
        parent_environment=_environment(toolchain),
    )
    assert result.result is RunStatus.FAIL
    assert result.checks[0].status is CheckStatus.ERROR
    assert result.checks[0].error_code == ErrorCode.PROCESS_SPAWN_FAILED.value


def test_unexpected_static_preflight_failure_preserves_not_run_plan(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, _executable = _repository_with_config(tmp_path)

    def unexpected(*_arguments: object, **_kwargs: object) -> object:
        raise RuntimeError("must not escape into product output")

    monkeypatch.setattr(planner, "_static_preflight", unexpected)
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FOCUSED,
        dry_run=True,
        parent_environment=_environment(toolchain),
    )
    assert result.result is RunStatus.FAIL
    assert result.exit_code == 3
    assert result.errors == (ErrorCode.INTERNAL_ERROR.value,)
    assert [check.status for check in result.checks] == [CheckStatus.NOT_RUN, CheckStatus.NOT_RUN]
    assert {check.error_code for check in result.checks} == {ErrorCode.NOT_RUN_INTERNAL.value}
