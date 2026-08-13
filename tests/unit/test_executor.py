from __future__ import annotations

import errno
import json
import os
import shutil
import stat
import time
from pathlib import Path

import pytest

from reglane import executor, planner
from reglane.errors import ErrorCode
from reglane.models import Lane
from reglane.planner import plan_runner_invocation
from reglane.runner_models import CheckStatus, RunStatus
from tests.support import (
    install_runner_child,
    python_toolchain,
    write_execution_runner_config,
)


def _parent_environment(toolchain: Path | str) -> dict[str, str]:
    environment = {
        "PATH": os.fspath(toolchain),
        "REGLANE_TEST_SECRET": "must-not-reach-child",
        "CI_TOKEN": "fake-ci-token",
        "GITHUB_TOKEN": "fake-github-token",
        "AWS_SECRET_ACCESS_KEY": "fake-aws-secret",
        "AZURE_CLIENT_SECRET": "fake-azure-secret",
        "GOOGLE_APPLICATION_CREDENTIALS": "fake-google-credentials",
        "OPENAI_API_KEY": "fake-openai-key",
        "SSH_AUTH_SOCK": "fake-ssh-socket",
        "PYTHONPATH": "must-not-reach-child",
        "ComSpec": "must-not-reach-child",
    }
    if os.name == "nt":
        for name in ("SystemRoot", "WINDIR"):
            value = os.environ.get(name)
            if value:
                environment[name] = value
    return environment


def _repository(tmp_path: Path) -> tuple[Path, Path, str]:
    repository = tmp_path / "repository"
    repository.mkdir()
    install_runner_child(repository)
    toolchain, executable = python_toolchain()
    return repository, toolchain, executable


def _definition(
    executable: str,
    *arguments: str,
    cwd: str = ".",
    timeout: int = 5,
    script: str = "runner_child.py",
) -> dict[str, object]:
    return {
        "argv": [executable, script, *arguments],
        "cwd": cwd,
        "timeout_seconds": timeout,
    }


def _run(
    repository: Path,
    toolchain: Path,
    *,
    lane: Lane = Lane.FULL,
) -> object:
    return plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=lane,
        dry_run=False,
        parent_environment=_parent_environment(toolchain),
    )


def test_one_passing_check_executes_and_returns_pass(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"passing": _definition(executable, "exit", "0")},
    )

    result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    assert result.exit_code == 0
    assert result.errors == ()
    assert result.checks[0].status is CheckStatus.PASS
    assert result.checks[0].exit_code == 0


def test_native_spawn_uses_exact_executable_argv_and_process_boundary_flags(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    arguments = ("record-args", "spawn.json", "literal value", "&&")
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"spawn": _definition(executable, *arguments)},
    )
    original = executor.subprocess.Popen
    observed: dict[str, object] = {}

    def recording_popen(*args: object, **kwargs: object) -> object:
        observed["args"] = args
        observed["kwargs"] = kwargs
        return original(*args, **kwargs)

    monkeypatch.setattr(executor.subprocess, "Popen", recording_popen)

    result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    passed_argv = observed["args"][0]  # type: ignore[index]
    kwargs = observed["kwargs"]
    assert passed_argv == (executable, "runner_child.py", *arguments)
    assert kwargs["executable"] == os.fspath((toolchain / executable).resolve(strict=True))  # type: ignore[index]
    assert kwargs["shell"] is False  # type: ignore[index]
    assert kwargs["close_fds"] is True  # type: ignore[index]
    assert kwargs["stdin"] is executor.subprocess.DEVNULL  # type: ignore[index]
    assert kwargs["stdout"] is executor.subprocess.PIPE  # type: ignore[index]
    assert kwargs["stderr"] is executor.subprocess.PIPE  # type: ignore[index]
    assert kwargs["text"] is False  # type: ignore[index]
    child_environment = kwargs["env"]  # type: ignore[index]
    assert "REGLANE_TEST_SECRET" not in child_environment
    if os.name == "nt":
        assert kwargs["creationflags"] == executor.subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[index]
        assert "start_new_session" not in kwargs
    else:
        assert kwargs["start_new_session"] is True  # type: ignore[index]
        assert "creationflags" not in kwargs


def test_timeout_deadline_starts_when_spawn_returns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"deadline": _definition(executable, "exit", "0", timeout=1)},
    )
    original_spawn = executor._spawn_process
    original_start = executor._CapturePair.start
    observed: dict[str, float] = {}

    def recording_spawn(*args: object, **kwargs: object) -> object:
        process = original_spawn(*args, **kwargs)  # type: ignore[arg-type]
        observed["spawned_at"] = time.monotonic()
        original_wait = process.wait

        def recording_wait(timeout: float | None = None) -> int:
            assert timeout is not None
            observed["wait_timeout"] = timeout
            observed["wait_started_at"] = time.monotonic()
            return original_wait(timeout=timeout)

        process.wait = recording_wait  # type: ignore[method-assign]
        return process

    def delayed_capture_start(self: object) -> None:
        time.sleep(0.2)
        original_start(self)  # type: ignore[arg-type]

    monkeypatch.setattr(executor, "_spawn_process", recording_spawn)
    monkeypatch.setattr(executor._CapturePair, "start", delayed_capture_start)

    result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    capture_setup_elapsed = observed["wait_started_at"] - observed["spawned_at"]
    assert capture_setup_elapsed >= 0.15
    assert observed["wait_timeout"] + capture_setup_elapsed == pytest.approx(1.0, abs=0.1)


def test_checks_execute_in_order_and_continue_after_nonzero_exit(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    checks = {
        "first": _definition(executable, "append", "order.txt", "first", "7"),
        "second": _definition(executable, "append", "order.txt", "second", "0"),
    }
    write_execution_runner_config(repository / "reglane-run.yml", checks)

    result = _run(repository, toolchain)

    assert (repository / "order.txt").read_text(encoding="utf-8") == "first\nsecond\n"
    assert [check.status for check in result.checks] == [CheckStatus.FAIL, CheckStatus.PASS]
    assert result.checks[0].exit_code == 7
    assert result.checks[0].error_code == ErrorCode.CHECK_EXIT_NONZERO.value
    assert result.result is RunStatus.FAIL
    assert result.exit_code == 1
    assert result.errors == (ErrorCode.CHECK_EXIT_NONZERO.value,)


def test_shell_metacharacters_quotes_spaces_and_unicode_are_literal_argv(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    literal_arguments = [
        "space value",
        "雪",
        "&&",
        "||",
        "|",
        ">",
        "<",
        ";",
        "$()",
        "`touch shell-side-effect`",
        "*.py",
        "'single quotes'",
        '"double quotes"',
    ]
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "literal": _definition(
                executable,
                "record-args",
                "arguments.json",
                *literal_arguments,
            )
        },
    )

    result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    assert (
        json.loads((repository / "arguments.json").read_text(encoding="utf-8")) == literal_arguments
    )
    assert not (repository / "shell-side-effect").exists()


def test_child_environment_is_minimal_private_and_secret_free(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "environment": _definition(
                executable,
                "record-environment",
                "environment.json",
            )
        },
    )

    result = _run(repository, toolchain)
    child = json.loads((repository / "environment.json").read_text(encoding="utf-8"))

    assert result.result is RunStatus.PASS
    assert child["PATH"] == os.fspath(toolchain)
    prohibited_names = {
        "REGLANE_TEST_SECRET",
        "CI_TOKEN",
        "GITHUB_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "AZURE_CLIENT_SECRET",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "OPENAI_API_KEY",
        "SSH_AUTH_SOCK",
        "PYTHONPATH",
    }
    assert prohibited_names.isdisjoint(child)
    assert "ComSpec" not in child and "COMSPEC" not in child
    assert "must-not-reach-child" not in child.values()
    assert "fake-ci-token" not in child.values()
    assert not Path(child["HOME"]).is_relative_to(repository)
    if os.name == "nt":
        assert child["PATHEXT"] == ".COM;.EXE"
        assert child["USERPROFILE"] == child["HOME"]
        assert child["TEMP"] == child["TMP"]
        assert not Path(child["TEMP"]).is_relative_to(repository)
    else:
        assert not Path(child["TMPDIR"]).is_relative_to(repository)


def test_child_stdin_is_devnull(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"stdin": _definition(executable, "record-stdin", "stdin.json")},
    )

    result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    assert json.loads((repository / "stdin.json").read_text(encoding="utf-8")) == {"bytes": 0}


def test_unrelated_inheritable_descriptor_is_closed_in_child(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    marker = repository / "unrelated-handle.txt"
    with marker.open("wb") as unrelated:
        os.set_inheritable(unrelated.fileno(), True)
        write_execution_runner_config(
            repository / "reglane-run.yml",
            {
                "handles": _definition(
                    executable,
                    "write-fd",
                    "handle.json",
                    str(unrelated.fileno()),
                )
            },
        )

        result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    assert marker.read_bytes() == b""
    assert json.loads((repository / "handle.json").read_text(encoding="utf-8")) == {
        "inherited": False
    }


@pytest.mark.parametrize(
    ("byte_count", "truncated"),
    [(65_536, False), (65_537, True)],
)
def test_output_cap_is_exact_per_stream(
    tmp_path: Path,
    byte_count: int,
    truncated: bool,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "output": _definition(
                executable,
                "output",
                str(byte_count),
                str(byte_count),
                "valid",
                "0",
            )
        },
    )

    result = _run(repository, toolchain)
    check = result.checks[0]

    assert result.result is RunStatus.PASS
    assert check.stdout.bytes_captured == 65_536
    assert check.stderr.bytes_captured == 65_536
    assert check.stdout.truncated is truncated
    assert check.stderr.truncated is truncated


def test_both_streams_flood_concurrently_without_deadlock(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "flood": _definition(
                executable,
                "output",
                "400000",
                "400000",
                "valid",
                "0",
            )
        },
    )

    result = _run(repository, toolchain)
    check = result.checks[0]

    assert result.result is RunStatus.PASS
    assert check.stdout.bytes_captured == check.stderr.bytes_captured == 65_536
    assert check.stdout.truncated and check.stderr.truncated


def test_invalid_utf8_is_opaque_metadata_only(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "invalid": _definition(
                executable,
                "output",
                "17",
                "19",
                "invalid",
                "0",
            )
        },
    )

    result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    assert result.checks[0].stdout.bytes_captured == 17
    assert result.checks[0].stderr.bytes_captured == 19


@pytest.mark.parametrize(("stdout_count", "stderr_count"), [(23, 0), (0, 29)])
def test_stdout_and_stderr_are_captured_independently(
    tmp_path: Path,
    stdout_count: int,
    stderr_count: int,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "one_stream": _definition(
                executable,
                "output",
                str(stdout_count),
                str(stderr_count),
                "valid",
                "0",
            )
        },
    )

    result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    assert result.checks[0].stdout.bytes_captured == stdout_count
    assert result.checks[0].stderr.bytes_captured == stderr_count


def test_unicode_output_is_counted_as_opaque_utf8_bytes(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"unicode": _definition(executable, "unicode-output")},
    )

    result = _run(repository, toolchain)

    assert result.result is RunStatus.PASS
    assert result.checks[0].stdout.bytes_captured == len("雪🙂".encode())
    assert result.checks[0].stderr.bytes_captured == len("错误".encode())


def test_output_capture_failure_has_priority_and_later_checks_continue(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    checks = {
        "first": _definition(executable, "exit", "0"),
        "second": _definition(executable, "exit", "0"),
    }
    write_execution_runner_config(repository / "reglane-run.yml", checks)
    original_finish = executor._CapturePair.finish
    starts = 0
    original_spawn = executor._spawn_process

    def failed_finish(self: object) -> tuple[object, object, bool]:
        stdout, stderr, _failed = original_finish(self)  # type: ignore[arg-type]
        return stdout, stderr, True

    def counted_spawn(*args: object, **kwargs: object) -> object:
        nonlocal starts
        starts += 1
        return original_spawn(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(executor._CapturePair, "finish", failed_finish)
    monkeypatch.setattr(executor, "_spawn_process", counted_spawn)

    result = _run(repository, toolchain)

    assert starts == 2
    assert [check.status for check in result.checks] == [CheckStatus.ERROR, CheckStatus.ERROR]
    assert all(check.exit_code == 0 for check in result.checks)
    assert {check.error_code for check in result.checks} == {ErrorCode.OUTPUT_CAPTURE_FAILED.value}
    assert result.errors == (ErrorCode.OUTPUT_CAPTURE_FAILED.value,)


def test_unstopped_capture_thread_fails_internal_and_stops_later_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    checks = {
        "first": _definition(executable, "exit", "0"),
        "later": _definition(executable, "append", "later.txt", "ran", "0"),
    }
    write_execution_runner_config(repository / "reglane-run.yml", checks)
    original_finish = executor._CapturePair.finish

    def failed_finish(self: object) -> tuple[object, object, bool]:
        stdout, stderr, _failed = original_finish(self)  # type: ignore[arg-type]
        return stdout, stderr, True

    monkeypatch.setattr(executor._CapturePair, "finish", failed_finish)
    monkeypatch.setattr(
        executor._CapturePair,
        "safe_to_continue",
        property(lambda _self: False),
    )

    result = _run(repository, toolchain)

    assert result.exit_code == 3
    assert result.errors == (
        ErrorCode.INTERNAL_ERROR.value,
        ErrorCode.OUTPUT_CAPTURE_FAILED.value,
    )
    assert result.checks[0].error_code == ErrorCode.OUTPUT_CAPTURE_FAILED.value
    assert result.checks[1].status is CheckStatus.NOT_RUN
    assert result.checks[1].error_code == ErrorCode.NOT_RUN_INTERNAL.value
    assert not (repository / "later.txt").exists()


def test_output_capture_failure_outranks_completed_timeout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"timeout": _definition(executable, "sleep", "10", timeout=1)},
    )
    original_finish = executor._CapturePair.finish

    def failed_finish(self: object) -> tuple[object, object, bool]:
        stdout, stderr, _failed = original_finish(self)  # type: ignore[arg-type]
        return stdout, stderr, True

    monkeypatch.setattr(executor._CapturePair, "finish", failed_finish)

    result = _run(repository, toolchain)

    assert result.checks[0].status is CheckStatus.ERROR
    assert result.checks[0].timed_out is True
    assert result.checks[0].exit_code is None
    assert result.checks[0].error_code == ErrorCode.OUTPUT_CAPTURE_FAILED.value


def test_timeout_is_normalized_and_later_check_runs(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    checks = {
        "timeout": _definition(executable, "sleep", "10", timeout=1),
        "later": _definition(executable, "append", "later.txt", "ran", "0"),
    }
    write_execution_runner_config(repository / "reglane-run.yml", checks)

    result = _run(repository, toolchain)

    assert result.checks[0].status is CheckStatus.TIMEOUT
    assert result.checks[0].exit_code is None
    assert result.checks[0].timed_out is True
    assert result.checks[0].error_code == ErrorCode.CHECK_TIMEOUT.value
    assert result.checks[1].status is CheckStatus.PASS
    assert (repository / "later.txt").read_text(encoding="utf-8") == "ran\n"


def test_timeout_while_flooding_still_caps_and_drains_both_streams(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"timeout": _definition(executable, "flood-for", "5", timeout=1)},
    )

    result = _run(repository, toolchain)
    check = result.checks[0]

    assert check.status is CheckStatus.TIMEOUT
    assert check.stdout.bytes_captured == check.stderr.bytes_captured == 65_536
    assert check.stdout.truncated and check.stderr.truncated


@pytest.mark.skipif(os.name == "nt", reason="POSIX TERM-to-KILL escalation")
def test_posix_timeout_escalates_when_direct_child_ignores_sigterm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"timeout": _definition(executable, "ignore-term", "10", timeout=1)},
    )
    monkeypatch.setattr(executor, "_TERMINATION_GRACE_SECONDS", 0.1)

    started = time.monotonic()
    result = _run(repository, toolchain)

    assert time.monotonic() - started < 3
    assert result.checks[0].status is CheckStatus.TIMEOUT


@pytest.mark.skipif(os.name == "nt", reason="POSIX same-group descendant semantics")
def test_posix_kills_same_group_descendant_after_direct_child_exits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "timeout": _definition(
                executable,
                "spawn-group-child",
                "1.5",
                "descendant-survived.txt",
                "10",
                timeout=1,
            )
        },
    )
    monkeypatch.setattr(executor, "_TERMINATION_GRACE_SECONDS", 0.1)

    result = _run(repository, toolchain)
    time.sleep(0.6)

    assert result.checks[0].status is CheckStatus.TIMEOUT
    assert not (repository / "descendant-survived.txt").exists()


@pytest.mark.parametrize("stream_name", ["stdout", "stderr", "both"])
def test_post_reap_descendant_pipe_eof_is_bounded_to_one_second(
    tmp_path: Path,
    stream_name: str,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    marker = repository / f"{stream_name}-descendant-finished.txt"
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {
            "pipe": _definition(
                executable,
                "hold-pipe",
                stream_name,
                "1.25",
                marker.name,
            )
        },
    )

    started = time.monotonic()
    result = _run(repository, toolchain)
    elapsed = time.monotonic() - started

    assert elapsed < 2.5
    assert result.result is RunStatus.PASS
    if stream_name in {"stdout", "both"}:
        assert result.checks[0].stdout.truncated is True
    if stream_name in {"stderr", "both"}:
        assert result.checks[0].stderr.truncated is True
    descendant_deadline = time.monotonic() + 2
    while not marker.exists() and time.monotonic() < descendant_deadline:
        time.sleep(0.02)
    assert marker.read_text(encoding="utf-8") == "finished\n"


@pytest.mark.parametrize("mutation", ["delete", "replace", "symlink_escape"])
def test_cwd_change_after_static_preflight_fails_before_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    work = repository / "work"
    work.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"cwd": _definition(executable, "exit", "0", cwd="work", script="../runner_child.py")},
    )
    original = executor.execute_plan
    original_spawn = executor._spawn_process
    starts = 0

    def recording_spawn(*args: object, **kwargs: object) -> object:
        nonlocal starts
        starts += 1
        return original_spawn(*args, **kwargs)  # type: ignore[arg-type]

    def mutate_then_execute(**kwargs: object) -> object:
        work.rmdir()
        if mutation == "replace":
            work.mkdir()
        elif mutation == "symlink_escape":
            try:
                work.symlink_to(outside, target_is_directory=True)
            except OSError:
                pytest.skip("directory symlink creation is unavailable")
        return original(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(executor, "execute_plan", mutate_then_execute)
    monkeypatch.setattr(executor, "_spawn_process", recording_spawn)

    result = _run(repository, toolchain)

    assert result.checks[0].status is CheckStatus.ERROR
    assert result.checks[0].error_code == ErrorCode.CHECK_CWD_INVALID.value
    assert starts == 0


@pytest.mark.skipif(os.name == "nt", reason="POSIX cwd descriptors are not used on Windows")
@pytest.mark.parametrize("outcome", ["pass", "replace"])
def test_posix_cwd_descriptor_is_non_inheritable_and_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    work = repository / "work"
    work.mkdir()
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"cwd": _definition(executable, "exit", "0", cwd="work", script="../runner_child.py")},
    )
    opened: list[int] = []
    original_open = planner._open_cwd_descriptor

    def recording_open(path: Path) -> tuple[tuple[int, int], int | None]:
        identity, descriptor = original_open(path)
        assert descriptor is not None
        assert not os.get_inheritable(descriptor)
        opened.append(descriptor)
        return identity, descriptor

    monkeypatch.setattr(planner, "_open_cwd_descriptor", recording_open)
    if outcome == "replace":
        original_execute = executor.execute_plan

        def replace_then_execute(**kwargs: object) -> object:
            work.rmdir()
            work.mkdir()
            return original_execute(**kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(executor, "execute_plan", replace_then_execute)

    result = _run(repository, toolchain)

    expected = CheckStatus.PASS if outcome == "pass" else CheckStatus.ERROR
    assert result.checks[0].status is expected
    assert opened
    for descriptor in opened:
        with pytest.raises(OSError) as raised:
            os.fstat(descriptor)
        assert raised.value.errno == errno.EBADF


@pytest.mark.parametrize(
    ("mutation", "expected"),
    [
        ("delete", ErrorCode.EXECUTABLE_NOT_FOUND.value),
        ("replace", ErrorCode.EXECUTABLE_UNTRUSTED.value),
        ("symlink", ErrorCode.EXECUTABLE_UNTRUSTED.value),
    ],
)
def test_executable_change_after_static_preflight_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutation: str,
    expected: str,
) -> None:
    repository, _toolchain, _executable = _repository(tmp_path)
    source = Path(os.sys.executable).resolve(strict=True)
    toolchain = tmp_path / "copied-toolchain"
    toolchain.mkdir()
    token = "trusted-python.exe" if os.name == "nt" else "trusted-python"
    copied = toolchain / token
    shutil.copy2(source, copied)
    if os.name != "nt":
        copied.chmod(copied.stat().st_mode | stat.S_IXUSR)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"changed": _definition(token, "exit", "0")},
    )
    original = executor.execute_plan

    def mutate_then_execute(**kwargs: object) -> object:
        copied.unlink()
        if mutation == "replace":
            copied.write_bytes(b"replacement")
            if os.name != "nt":
                copied.chmod(copied.stat().st_mode | stat.S_IXUSR)
        elif mutation == "symlink":
            try:
                copied.symlink_to(source)
            except OSError:
                pytest.skip("executable symlink creation is unavailable")
        return original(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(executor, "execute_plan", mutate_then_execute)

    result = _run(repository, toolchain)

    assert result.checks[0].status is CheckStatus.ERROR
    assert result.checks[0].error_code == expected


def test_missing_exact_executable_does_not_repeat_path_lookup(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, real_toolchain, executable = _repository(tmp_path)
    first_toolchain = tmp_path / "first-toolchain"
    first_toolchain.mkdir()
    first = first_toolchain / executable
    shutil.copy2(Path(os.sys.executable).resolve(strict=True), first)
    if os.name != "nt":
        first.chmod(first.stat().st_mode | stat.S_IXUSR)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"exact": _definition(executable, "exit", "0")},
    )
    original = executor.execute_plan

    def remove_first_then_execute(**kwargs: object) -> object:
        first.unlink()
        return original(**kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(executor, "execute_plan", remove_first_then_execute)
    path = os.pathsep.join((os.fspath(first_toolchain), os.fspath(real_toolchain)))
    result = plan_runner_invocation(
        repository=repository,
        config_value="reglane-run.yml",
        lane=Lane.FULL,
        dry_run=False,
        parent_environment=_parent_environment(path),
    )

    assert result.checks[0].error_code == ErrorCode.EXECUTABLE_NOT_FOUND.value


def test_spawn_failure_is_stable_and_does_not_expose_exception(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"spawn": _definition(executable, "exit", "0")},
    )

    def denied(*_args: object, **_kwargs: object) -> object:
        raise PermissionError("sensitive platform diagnostic")

    monkeypatch.setattr(executor, "_spawn_process", denied)

    result = _run(repository, toolchain)

    assert result.checks[0].status is CheckStatus.ERROR
    assert result.checks[0].error_code == ErrorCode.PROCESS_SPAWN_FAILED.value
    assert result.errors == (ErrorCode.PROCESS_SPAWN_FAILED.value,)


def test_simulated_termination_failure_stops_later_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    checks = {
        "timeout": _definition(executable, "sleep", "10", timeout=1),
        "later": _definition(executable, "append", "later.txt", "ran", "0"),
    }
    write_execution_runner_config(repository / "reglane-run.yml", checks)

    def simulated_failure(process: object, capture: object) -> tuple[bool, None]:
        process.kill()  # type: ignore[attr-defined]
        process.wait(timeout=5)  # type: ignore[attr-defined]
        capture.mark_reaped()  # type: ignore[attr-defined]
        return False, None

    monkeypatch.setattr(executor, "_terminate_timed_out_process", simulated_failure)

    result = _run(repository, toolchain)

    assert result.checks[0].status is CheckStatus.ERROR
    assert result.checks[0].timed_out is True
    assert result.checks[0].error_code == ErrorCode.TIMEOUT_TERMINATION_FAILED.value
    assert result.checks[1].status is CheckStatus.NOT_RUN
    assert result.checks[1].error_code == ErrorCode.NOT_RUN_TIMEOUT_TERMINATION.value
    assert not (repository / "later.txt").exists()


def test_capture_setup_internal_failure_reaps_child_and_stops_later_checks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    checks = {
        "active": _definition(executable, "sleep", "10"),
        "later": _definition(executable, "append", "later.txt", "ran", "0"),
    }
    write_execution_runner_config(repository / "reglane-run.yml", checks)

    def fail_start(_self: object) -> None:
        raise RuntimeError("capture internals unavailable")

    monkeypatch.setattr(executor._CapturePair, "start", fail_start)

    result = _run(repository, toolchain)

    assert result.exit_code == 3
    assert result.errors == (ErrorCode.INTERNAL_ERROR.value,)
    assert result.checks[0].status is CheckStatus.ERROR
    assert result.checks[0].error_code == ErrorCode.INTERNAL_ERROR.value
    assert result.checks[1].status is CheckStatus.NOT_RUN
    assert result.checks[1].error_code == ErrorCode.NOT_RUN_INTERNAL.value
    assert not (repository / "later.txt").exists()


def test_private_environment_cleanup_failure_preserves_completed_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"passing": _definition(executable, "exit", "0")},
    )
    original_cleanup = planner.cleanup_private_environment

    def cleanup_then_report_failure(environment: object) -> bool:
        assert original_cleanup(environment)  # type: ignore[arg-type]
        return False

    monkeypatch.setattr(planner, "cleanup_private_environment", cleanup_then_report_failure)

    result = _run(repository, toolchain)

    assert result.result is RunStatus.FAIL
    assert result.exit_code == 3
    assert result.checks[0].status is CheckStatus.PASS
    assert result.errors == (ErrorCode.INTERNAL_ERROR.value,)


@pytest.mark.parametrize(
    ("outcome", "expected_exit"),
    [
        ("pass", 0),
        ("fail", 1),
        ("timeout", 1),
        ("spawn_failure", 1),
        ("internal_failure", 3),
    ],
)
def test_private_environment_is_removed_after_every_execution_outcome(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
    expected_exit: int,
) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    arguments = (
        ("sleep", "10") if outcome == "timeout" else ("exit", "7" if outcome == "fail" else "0")
    )
    timeout = 1 if outcome == "timeout" else 5
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"cleanup": _definition(executable, *arguments, timeout=timeout)},
    )
    original_create = planner.create_private_environment
    private_roots: list[Path] = []

    def recording_create(*args: object, **kwargs: object) -> object:
        environment = original_create(*args, **kwargs)  # type: ignore[arg-type]
        private_roots.append(environment.private_root)
        return environment

    monkeypatch.setattr(planner, "create_private_environment", recording_create)
    if outcome == "spawn_failure":

        def fail_spawn(*_args: object, **_kwargs: object) -> object:
            raise PermissionError

        monkeypatch.setattr(executor, "_spawn_process", fail_spawn)
    elif outcome == "internal_failure":

        def fail_capture(_self: object) -> None:
            raise RuntimeError

        monkeypatch.setattr(executor._CapturePair, "start", fail_capture)

    result = _run(repository, toolchain)

    assert result.exit_code == expected_exit
    assert len(private_roots) == 1
    assert not private_roots[0].exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX signal return-code normalization")
def test_abnormal_signal_termination_is_normalized(tmp_path: Path) -> None:
    repository, toolchain, executable = _repository(tmp_path)
    write_execution_runner_config(
        repository / "reglane-run.yml",
        {"signal": _definition(executable, "terminate-self")},
    )

    result = _run(repository, toolchain)

    assert result.checks[0].status is CheckStatus.ERROR
    assert result.checks[0].exit_code is None
    assert result.checks[0].error_code == ErrorCode.PROCESS_TERMINATED.value
