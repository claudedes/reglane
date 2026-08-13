"""Bounded, argv-only child-process execution for RegLane Runner."""

from __future__ import annotations

import ctypes
import errno
import os
import signal
import subprocess
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from reglane.errors import ErrorCode, OperationalError, stable_error_codes
from reglane.planner import revalidate_prepared_check
from reglane.runner_models import (
    CheckResult,
    CheckStatus,
    ExecutionPlan,
    OutputSummary,
    PlannedCheck,
    PreparedCheck,
    PreparedEnvironment,
    RunMode,
    RunResult,
    RunStatus,
)

_OUTPUT_CAP_BYTES = 65_536
_READ_SIZE = 16_384
_POST_REAP_EOF_SECONDS = 1.0
_TERMINATION_GRACE_SECONDS = 5.0
_TERMINATION_KILL_SECONDS = 5.0
_POLL_SECONDS = 0.02
_CAPTURE_SHUTDOWN_SECONDS = 0.1
_WINDOWS_THREAD_TERMINATE = 0x0001
_WINDOWS_ERROR_NOT_FOUND = 1168


def _cancel_windows_synchronous_io(thread: threading.Thread) -> bool:
    """Cancel a Windows pipe read issued by one dedicated drain thread."""

    if os.name != "nt":
        return True
    native_id = thread.native_id
    if native_id is None:
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_thread = kernel32.OpenThread
        open_thread.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
        open_thread.restype = ctypes.c_void_p
        cancel_io = kernel32.CancelSynchronousIo
        cancel_io.argtypes = (ctypes.c_void_p,)
        cancel_io.restype = ctypes.c_int
        close_handle = kernel32.CloseHandle
        close_handle.argtypes = (ctypes.c_void_p,)
        close_handle.restype = ctypes.c_int
        thread_handle = open_thread(_WINDOWS_THREAD_TERMINATE, False, native_id)
        if not thread_handle:
            return False
        try:
            if cancel_io(thread_handle):
                return True
            return ctypes.get_last_error() == _WINDOWS_ERROR_NOT_FOUND
        finally:
            close_handle(thread_handle)
    except (AttributeError, OSError, TypeError, ValueError):
        return False


class _StreamCapture:
    """Drain one binary pipe without retaining or decoding its byte content."""

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self._descriptor = stream.fileno()
        self._lock = threading.Lock()
        self._done = threading.Event()
        self._closing = threading.Event()
        self._retained = bytearray()
        self._truncated = False
        self._failed = False
        self._started = False
        self._closed = False
        if os.name != "nt":
            os.set_blocking(self._descriptor, False)
        self._thread = threading.Thread(target=self._drain, daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._started = True

    def _drain(self) -> None:
        try:
            while not self._closing.is_set():
                try:
                    data = os.read(self._descriptor, _READ_SIZE)
                except BlockingIOError:
                    self._closing.wait(_POLL_SECONDS)
                    continue
                if not data:
                    break
                if self._closing.is_set():
                    break
                with self._lock:
                    remaining = _OUTPUT_CAP_BYTES - len(self._retained)
                    retained = min(remaining, len(data))
                    self._retained.extend(data[:retained])
                    if retained != len(data):
                        self._truncated = True
        except OSError:
            if not self._closing.is_set():
                with self._lock:
                    self._failed = True
                    self._truncated = True
        except Exception:
            with self._lock:
                self._failed = True
                self._truncated = True
        finally:
            self._done.set()

    @property
    def done(self) -> bool:
        return self._done.is_set()

    def wait(self, timeout: float) -> None:
        self._done.wait(timeout)

    def request_stop(self, *, truncate_open: bool) -> None:
        """Request a drain stop without waiting on a synchronous pipe read."""

        if truncate_open and not self._done.is_set():
            with self._lock:
                self._truncated = True
        self._closing.set()
        if (
            os.name == "nt"
            and self._started
            and not self._done.is_set()
            and not _cancel_windows_synchronous_io(self._thread)
        ):
            with self._lock:
                self._failed = True

    def close_endpoint(self) -> None:
        """Close the parent pipe endpoint after any blocking read was canceled."""

        if self._closed:
            return
        try:
            self._stream.close()
        except (OSError, ValueError):
            with self._lock:
                self._failed = True
        finally:
            self._closed = True

    def finalize(self, deadline: float) -> None:
        """Bound thread shutdown and fail closed if capture cannot converge."""

        if not self._started:
            return
        self._done.wait(max(0.0, deadline - time.monotonic()))
        self._thread.join(timeout=max(0.0, deadline - time.monotonic()))
        if self._thread.is_alive():
            with self._lock:
                self._failed = True

    def summary(self) -> OutputSummary:
        with self._lock:
            return OutputSummary(
                bytes_captured=len(self._retained),
                truncated=self._truncated,
            )

    def discard(self) -> None:
        with self._lock:
            self._retained.clear()

    @property
    def failed(self) -> bool:
        with self._lock:
            return self._failed

    @property
    def stopped(self) -> bool:
        return not self._started or not self._thread.is_alive()


class _CapturePair:
    """Coordinate independent stdout/stderr drains under one post-reap deadline."""

    def __init__(self, stdout: BinaryIO, stderr: BinaryIO) -> None:
        self.stdout = _StreamCapture(stdout)
        self.stderr = _StreamCapture(stderr)
        self._reaped_at: float | None = None

    def start(self) -> None:
        self.stdout.start()
        try:
            self.stderr.start()
        except Exception:
            deadline = time.monotonic() + _CAPTURE_SHUTDOWN_SECONDS
            self.stdout.request_stop(truncate_open=True)
            self.stdout.close_endpoint()
            self.stdout.finalize(deadline)
            raise

    def mark_reaped(self, when: float | None = None) -> None:
        if self._reaped_at is None:
            self._reaped_at = time.monotonic() if when is None else when

    def enforce_post_reap_bound(self, now: float | None = None) -> None:
        if self._reaped_at is None:
            return
        current = time.monotonic() if now is None else now
        if current < self._reaped_at + _POST_REAP_EOF_SECONDS:
            return
        self._request_shutdown(truncate_open=True)

    def _request_shutdown(self, *, truncate_open: bool) -> None:
        self.stdout.request_stop(truncate_open=truncate_open)
        self.stderr.request_stop(truncate_open=truncate_open)
        self.stdout.close_endpoint()
        self.stderr.close_endpoint()

    def _finalize_shutdown(self, deadline: float) -> None:
        self.stdout.finalize(deadline)
        self.stderr.finalize(deadline)

    def finish(self) -> tuple[OutputSummary, OutputSummary, bool]:
        if self._reaped_at is None:
            self.mark_reaped()
        assert self._reaped_at is not None
        deadline = self._reaped_at + _POST_REAP_EOF_SECONDS
        drain_deadline = max(
            self._reaped_at,
            deadline - _CAPTURE_SHUTDOWN_SECONDS,
        )
        while not (self.stdout.done and self.stderr.done):
            remaining = drain_deadline - time.monotonic()
            if remaining <= 0:
                break
            self.stdout.wait(min(_POLL_SECONDS, remaining))
            self.stderr.wait(min(_POLL_SECONDS, max(0.0, drain_deadline - time.monotonic())))
        self._request_shutdown(truncate_open=True)
        self._finalize_shutdown(deadline)
        stdout = self.stdout.summary()
        stderr = self.stderr.summary()
        failed = self.failed
        self.stdout.discard()
        self.stderr.discard()
        return stdout, stderr, failed

    def abort(self) -> tuple[OutputSummary, OutputSummary, bool]:
        deadline = time.monotonic() + _CAPTURE_SHUTDOWN_SECONDS
        self._request_shutdown(truncate_open=True)
        self._finalize_shutdown(deadline)
        stdout = self.stdout.summary()
        stderr = self.stderr.summary()
        failed = self.failed
        self.stdout.discard()
        self.stderr.discard()
        return stdout, stderr, failed

    @property
    def failed(self) -> bool:
        return self.stdout.failed or self.stderr.failed

    @property
    def safe_to_continue(self) -> bool:
        return self.stdout.stopped and self.stderr.stopped


@dataclass(frozen=True, slots=True)
class _CheckExecution:
    result: CheckResult
    stop_reason: ErrorCode | None = None
    internal_failure: bool = False


def _empty_output() -> OutputSummary:
    return OutputSummary(bytes_captured=0, truncated=False)


def _check_result(
    prepared: PreparedCheck,
    *,
    status: CheckStatus,
    exit_code: int | None,
    timed_out: bool,
    stdout: OutputSummary | None = None,
    stderr: OutputSummary | None = None,
    error_code: ErrorCode | str | None,
) -> CheckResult:
    stable_code = error_code.value if isinstance(error_code, ErrorCode) else error_code
    return CheckResult(
        id=prepared.check.id,
        cwd=prepared.check.cwd,
        timeout_seconds=prepared.check.timeout_seconds,
        status=status,
        exit_code=exit_code,
        timed_out=timed_out,
        stdout=_empty_output() if stdout is None else stdout,
        stderr=_empty_output() if stderr is None else stderr,
        error_code=stable_code,
    )


def _not_run_result(prepared: PreparedCheck, reason: ErrorCode) -> CheckResult:
    return _check_result(
        prepared,
        status=CheckStatus.NOT_RUN,
        exit_code=None,
        timed_out=False,
        error_code=reason,
    )


def _not_run_planned(check: PlannedCheck, reason: ErrorCode) -> CheckResult:
    return CheckResult(
        id=check.id,
        cwd=check.cwd,
        timeout_seconds=check.timeout_seconds,
        status=CheckStatus.NOT_RUN,
        exit_code=None,
        timed_out=False,
        stdout=_empty_output(),
        stderr=_empty_output(),
        error_code=reason.value,
    )


def _spawn_process(
    prepared: PreparedCheck,
    environment: PreparedEnvironment,
) -> subprocess.Popen[bytes]:
    kwargs: dict[str, object] = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(
        prepared.check.argv,
        executable=os.fspath(prepared.executable),
        cwd=prepared.cwd,
        env=environment.as_dict(),
        shell=False,
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=False,
        bufsize=0,
        **kwargs,
    )


def _poll_direct_child(
    process: subprocess.Popen[bytes],
    capture: _CapturePair,
) -> int | None:
    return_code = process.poll()
    if return_code is not None:
        capture.mark_reaped()
    return return_code


def _posix_group_exists(process_group: int) -> bool:
    try:
        os.killpg(process_group, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError as exc:
        return exc.errno != errno.ESRCH
    return True


def _send_posix_group_signal(process_group: int, signal_number: int) -> None:
    try:
        os.killpg(process_group, signal_number)
    except ProcessLookupError:
        return
    except OSError:
        return


def _bounded_poll(
    process: subprocess.Popen[bytes],
    capture: _CapturePair,
    deadline: float,
) -> int | None:
    while True:
        return_code = _poll_direct_child(process, capture)
        now = time.monotonic()
        capture.enforce_post_reap_bound(now)
        if return_code is not None or now >= deadline:
            return return_code
        time.sleep(min(_POLL_SECONDS, deadline - now))


def _terminate_posix(
    process: subprocess.Popen[bytes],
    capture: _CapturePair,
) -> tuple[bool, int | None]:
    process_group = process.pid
    return_code = _poll_direct_child(process, capture)
    if return_code is None or _posix_group_exists(process_group):
        _send_posix_group_signal(process_group, signal.SIGTERM)

    grace_deadline = time.monotonic() + _TERMINATION_GRACE_SECONDS
    while True:
        return_code = _poll_direct_child(process, capture)
        group_exists = _posix_group_exists(process_group)
        now = time.monotonic()
        capture.enforce_post_reap_bound(now)
        if return_code is not None and not group_exists:
            return True, return_code
        if now >= grace_deadline:
            break
        time.sleep(min(_POLL_SECONDS, grace_deadline - now))

    if _posix_group_exists(process_group):
        _send_posix_group_signal(process_group, signal.SIGKILL)
    return_code = _poll_direct_child(process, capture)
    if return_code is not None:
        return True, return_code
    return_code = _bounded_poll(
        process,
        capture,
        time.monotonic() + _TERMINATION_KILL_SECONDS,
    )
    return return_code is not None, return_code


def _terminate_windows(
    process: subprocess.Popen[bytes],
    capture: _CapturePair,
) -> tuple[bool, int | None]:
    return_code = _poll_direct_child(process, capture)
    if return_code is not None:
        return True, return_code
    break_signal = getattr(signal, "CTRL_BREAK_EVENT", None)
    if break_signal is not None:
        with suppress(OSError, ValueError):
            process.send_signal(break_signal)
    with suppress(OSError, ValueError):
        process.terminate()
    return_code = _bounded_poll(
        process,
        capture,
        time.monotonic() + _TERMINATION_GRACE_SECONDS,
    )
    if return_code is not None:
        return True, return_code
    with suppress(OSError, ValueError):
        process.kill()
    return_code = _bounded_poll(
        process,
        capture,
        time.monotonic() + _TERMINATION_KILL_SECONDS,
    )
    return return_code is not None, return_code


def _terminate_timed_out_process(
    process: subprocess.Popen[bytes],
    capture: _CapturePair,
) -> tuple[bool, int | None]:
    if os.name == "nt":
        return _terminate_windows(process, capture)
    return _terminate_posix(process, capture)


def _emergency_reap(process: subprocess.Popen[bytes], capture: _CapturePair) -> int | None:
    """Best-effort cleanup after an unexpected internal execution failure."""

    try:
        return_code = _poll_direct_child(process, capture)
        if return_code is None:
            if os.name == "nt":
                process.kill()
            else:
                _send_posix_group_signal(process.pid, signal.SIGKILL)
            return_code = _bounded_poll(
                process,
                capture,
                time.monotonic() + _TERMINATION_KILL_SECONDS,
            )
        return return_code
    except Exception:
        return None


def _emergency_reap_without_capture(process: subprocess.Popen[bytes]) -> None:
    """Bound a child whose capture setup failed before drain coordination existed."""

    try:
        if process.poll() is None:
            if os.name == "nt":
                process.kill()
            else:
                _send_posix_group_signal(process.pid, signal.SIGKILL)
            with suppress(subprocess.TimeoutExpired, OSError, ValueError):
                process.wait(timeout=_TERMINATION_KILL_SECONDS)
    except Exception:
        pass
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            with suppress(OSError, ValueError):
                stream.close()


def _completed_result(
    prepared: PreparedCheck,
    return_code: int,
    stdout: OutputSummary,
    stderr: OutputSummary,
) -> CheckResult:
    if return_code == 0:
        return _check_result(
            prepared,
            status=CheckStatus.PASS,
            exit_code=0,
            timed_out=False,
            stdout=stdout,
            stderr=stderr,
            error_code=None,
        )
    if os.name != "nt" and return_code < 0:
        return _check_result(
            prepared,
            status=CheckStatus.ERROR,
            exit_code=None,
            timed_out=False,
            stdout=stdout,
            stderr=stderr,
            error_code=ErrorCode.PROCESS_TERMINATED,
        )
    return _check_result(
        prepared,
        status=CheckStatus.FAIL,
        exit_code=return_code,
        timed_out=False,
        stdout=stdout,
        stderr=stderr,
        error_code=ErrorCode.CHECK_EXIT_NONZERO,
    )


def _execute_one_check(
    prepared: PreparedCheck,
    environment: PreparedEnvironment,
) -> _CheckExecution:
    try:
        process = _spawn_process(prepared, environment)
    except FileNotFoundError:
        return _CheckExecution(
            _check_result(
                prepared,
                status=CheckStatus.ERROR,
                exit_code=None,
                timed_out=False,
                error_code=ErrorCode.EXECUTABLE_NOT_FOUND,
            )
        )
    except (OSError, ValueError):
        return _CheckExecution(
            _check_result(
                prepared,
                status=CheckStatus.ERROR,
                exit_code=None,
                timed_out=False,
                error_code=ErrorCode.PROCESS_SPAWN_FAILED,
            )
        )

    deadline = time.monotonic() + prepared.check.timeout_seconds
    if process.stdout is None or process.stderr is None:
        _emergency_reap_without_capture(process)
        return _CheckExecution(
            _check_result(
                prepared,
                status=CheckStatus.ERROR,
                exit_code=None,
                timed_out=False,
                error_code=ErrorCode.INTERNAL_ERROR,
            ),
            stop_reason=ErrorCode.INTERNAL_ERROR,
            internal_failure=True,
        )

    try:
        capture = _CapturePair(process.stdout, process.stderr)
        capture.start()
    except Exception:
        _emergency_reap_without_capture(process)
        return _CheckExecution(
            _check_result(
                prepared,
                status=CheckStatus.ERROR,
                exit_code=None,
                timed_out=False,
                error_code=ErrorCode.INTERNAL_ERROR,
            ),
            stop_reason=ErrorCode.INTERNAL_ERROR,
            internal_failure=True,
        )
    timed_out = False
    termination_failed = False
    return_code: int | None = None
    try:
        try:
            return_code = process.wait(timeout=max(0.0, deadline - time.monotonic()))
            capture.mark_reaped()
        except subprocess.TimeoutExpired:
            timed_out = True
            reaped, return_code = _terminate_timed_out_process(process, capture)
            termination_failed = not reaped
    except Exception:
        return_code = _emergency_reap(process, capture)
        if return_code is not None:
            capture.mark_reaped()
            stdout, stderr, _capture_failed = capture.finish()
        else:
            stdout, stderr, _capture_failed = capture.abort()
        return _CheckExecution(
            _check_result(
                prepared,
                status=CheckStatus.ERROR,
                exit_code=None,
                timed_out=False,
                stdout=stdout,
                stderr=stderr,
                error_code=ErrorCode.INTERNAL_ERROR,
            ),
            stop_reason=ErrorCode.INTERNAL_ERROR,
            internal_failure=True,
        )

    if termination_failed:
        stdout, stderr, _capture_failed = capture.abort()
        return _CheckExecution(
            _check_result(
                prepared,
                status=CheckStatus.ERROR,
                exit_code=None,
                timed_out=True,
                stdout=stdout,
                stderr=stderr,
                error_code=ErrorCode.TIMEOUT_TERMINATION_FAILED,
            ),
            stop_reason=ErrorCode.TIMEOUT_TERMINATION_FAILED,
        )

    assert return_code is not None
    capture.mark_reaped()
    stdout, stderr, capture_failed = capture.finish()
    if capture_failed:
        unsafe_capture = not capture.safe_to_continue
        portable_exit = return_code if not timed_out and return_code >= 0 else None
        return _CheckExecution(
            _check_result(
                prepared,
                status=CheckStatus.ERROR,
                exit_code=portable_exit,
                timed_out=timed_out,
                stdout=stdout,
                stderr=stderr,
                error_code=ErrorCode.OUTPUT_CAPTURE_FAILED,
            ),
            stop_reason=ErrorCode.INTERNAL_ERROR if unsafe_capture else None,
            internal_failure=unsafe_capture,
        )
    if timed_out:
        return _CheckExecution(
            _check_result(
                prepared,
                status=CheckStatus.TIMEOUT,
                exit_code=None,
                timed_out=True,
                stdout=stdout,
                stderr=stderr,
                error_code=ErrorCode.CHECK_TIMEOUT,
            )
        )
    return _CheckExecution(_completed_result(prepared, return_code, stdout, stderr))


def _run_result(
    plan: ExecutionPlan,
    checks: list[CheckResult],
    errors: list[str],
    *,
    internal_failure: bool = False,
) -> RunResult:
    passed = len(checks) == len(plan.checks) and all(
        check.status is CheckStatus.PASS for check in checks
    )
    return RunResult(
        result=RunStatus.PASS if passed and not internal_failure else RunStatus.FAIL,
        exit_code=3 if internal_failure else (0 if passed else 1),
        mode=RunMode.EXECUTE,
        lane=plan.lane,
        checks=tuple(checks),
        errors=stable_error_codes(*errors),
    )


def execute_plan(
    *,
    plan: ExecutionPlan,
    prepared_checks: tuple[PreparedCheck, ...],
    repository_root: Path,
    environment: PreparedEnvironment,
) -> RunResult:
    """Execute every prepared check sequentially and aggregate stable results."""

    checks: list[CheckResult] = []
    errors: list[str] = []
    if len(prepared_checks) != len(plan.checks):
        checks.extend(_not_run_planned(check, ErrorCode.NOT_RUN_INTERNAL) for check in plan.checks)
        return _run_result(
            plan,
            checks,
            [ErrorCode.INTERNAL_ERROR.value],
            internal_failure=True,
        )

    for index, prepared in enumerate(prepared_checks):
        try:
            current = revalidate_prepared_check(prepared, repository_root)
        except OperationalError as exc:
            code = exc.codes[0]
            checks.append(
                _check_result(
                    prepared,
                    status=CheckStatus.ERROR,
                    exit_code=None,
                    timed_out=False,
                    error_code=code,
                )
            )
            errors.append(code)
            continue
        except Exception:
            checks.extend(
                _not_run_result(item, ErrorCode.NOT_RUN_INTERNAL)
                for item in prepared_checks[index:]
            )
            errors.append(ErrorCode.INTERNAL_ERROR.value)
            return _run_result(plan, checks, errors, internal_failure=True)

        try:
            outcome = _execute_one_check(current, environment)
        except Exception:
            checks.extend(
                _not_run_result(item, ErrorCode.NOT_RUN_INTERNAL)
                for item in prepared_checks[index:]
            )
            errors.append(ErrorCode.INTERNAL_ERROR.value)
            return _run_result(plan, checks, errors, internal_failure=True)
        checks.append(outcome.result)
        if outcome.result.error_code is not None:
            errors.append(outcome.result.error_code)
        if outcome.stop_reason is None:
            continue

        reason = (
            ErrorCode.NOT_RUN_INTERNAL
            if outcome.internal_failure
            else ErrorCode.NOT_RUN_TIMEOUT_TERMINATION
        )
        if outcome.internal_failure:
            errors.append(ErrorCode.INTERNAL_ERROR.value)
        checks.extend(_not_run_result(item, reason) for item in prepared_checks[index + 1 :])
        return _run_result(plan, checks, errors, internal_failure=outcome.internal_failure)

    return _run_result(plan, checks, errors)
