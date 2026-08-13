"""Execution planning, filesystem preflight, and Runner orchestration."""

from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import replace
from pathlib import Path, PureWindowsPath

from reglane.errors import ErrorCode, OperationalError, stable_error_codes
from reglane.models import Lane
from reglane.run_config import (
    load_runner_configuration,
    normalize_runner_cwd,
    resolve_runner_config_path,
)
from reglane.runner_models import (
    CheckResult,
    CheckStatus,
    ExecutionPlan,
    OutputSummary,
    PlannedCheck,
    PreparedCheck,
    PreparedEnvironment,
    RunMode,
    RunnerConfiguration,
    RunResult,
    RunStatus,
)

_WINDOWS_EXECUTABLE_SUFFIXES = (".COM", ".EXE")
_WINDOWS_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)


def _contained_by(candidate: Path, root: Path) -> bool:
    try:
        candidate.relative_to(root)
    except ValueError:
        return False
    return True


def resolve_repository_root(value: object) -> Path:
    """Resolve one existing directory into the canonical Runner boundary."""

    try:
        candidate = Path(value)
        if not candidate.is_dir():
            raise OperationalError(ErrorCode.REPO_INVALID)
        return candidate.resolve(strict=True)
    except OperationalError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise OperationalError(ErrorCode.REPO_INVALID) from exc


def build_execution_plan(configuration: RunnerConfiguration, lane: Lane) -> ExecutionPlan:
    """Build the exact, ordered plan for one already validated fixed lane."""

    return ExecutionPlan(
        lane=lane,
        checks=tuple(
            PlannedCheck(
                id=definition.id,
                argv=definition.argv,
                cwd=definition.cwd,
                timeout_seconds=definition.timeout_seconds,
            )
            for check_id in configuration.lane_checks(lane)
            for definition in (configuration.check(check_id),)
        ),
    )


def _path_has_dot_segments(value: str, *, is_windows: bool) -> bool:
    normalized = value.replace("\\", "/") if is_windows else value
    return any(part in {".", ".."} for part in normalized.split("/"))


def _path_is_absolute(value: str, *, is_windows: bool) -> bool:
    if is_windows:
        return PureWindowsPath(value).is_absolute()
    return Path(value).is_absolute()


def _validated_path_entries(
    path_value: object,
    repository_root: Path,
    *,
    is_windows: bool,
) -> tuple[Path, ...]:
    """Validate and canonically resolve the only inherited child value: PATH."""

    if type(path_value) is not str:
        raise OperationalError(ErrorCode.ENVIRONMENT_INVALID)
    separator = ";" if is_windows else os.pathsep
    raw_entries = path_value.split(separator)
    if not raw_entries or any(
        not entry
        or not _path_is_absolute(entry, is_windows=is_windows)
        or _path_has_dot_segments(entry, is_windows=is_windows)
        for entry in raw_entries
    ):
        raise OperationalError(ErrorCode.ENVIRONMENT_INVALID)

    resolved_entries: list[Path] = []
    for entry in raw_entries:
        try:
            candidate = Path(entry)
            resolved = candidate.resolve(strict=True)
            if not resolved.is_dir() or _contained_by(resolved, repository_root):
                raise OperationalError(ErrorCode.ENVIRONMENT_INVALID)
        except OperationalError:
            raise
        except (OSError, RuntimeError, ValueError) as exc:
            raise OperationalError(ErrorCode.ENVIRONMENT_INVALID) from exc
        resolved_entries.append(resolved)
    return tuple(resolved_entries)


def _is_link_or_reparse(file_stat: os.stat_result) -> bool:
    attributes = getattr(file_stat, "st_file_attributes", 0)
    return stat.S_ISLNK(file_stat.st_mode) or bool(attributes & _WINDOWS_REPARSE_POINT)


def _remove_private_entry(path: Path, root_device: int) -> None:
    file_stat = path.lstat()
    if _is_link_or_reparse(file_stat):
        if stat.S_ISDIR(file_stat.st_mode):
            path.rmdir()
        else:
            path.unlink()
        return
    if stat.S_ISDIR(file_stat.st_mode):
        if file_stat.st_dev != root_device:
            raise OSError("private directory contains a mount boundary")
        with os.scandir(path) as entries:
            for entry in entries:
                _remove_private_entry(Path(entry.path), root_device)
        path.rmdir()
        return
    path.unlink()


def cleanup_private_environment(environment: PreparedEnvironment) -> bool:
    """Remove only entries below the private root without following links."""

    try:
        root = environment.private_root
        root_stat = root.lstat()
        if not stat.S_ISDIR(root_stat.st_mode) or _is_link_or_reparse(root_stat):
            return False
        with os.scandir(root) as entries:
            for entry in entries:
                _remove_private_entry(Path(entry.path), root_stat.st_dev)
        root.rmdir()
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def _create_private_root(repository_root: Path, *, is_windows: bool) -> Path:
    try:
        private_root = Path(tempfile.mkdtemp(prefix="reglane-run-"))
        resolved = private_root.resolve(strict=True)
        if _contained_by(resolved, repository_root):
            environment = PreparedEnvironment((), (), private_root)
            cleanup_private_environment(environment)
            raise OperationalError(ErrorCode.ENVIRONMENT_INVALID)
        if not is_windows:
            os.chmod(resolved, 0o700)
            if stat.S_IMODE(resolved.lstat().st_mode) & 0o077:
                environment = PreparedEnvironment((), (), resolved)
                cleanup_private_environment(environment)
                raise OperationalError(ErrorCode.ENVIRONMENT_INVALID)
        return resolved
    except OperationalError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise OperationalError(ErrorCode.ENVIRONMENT_INVALID) from exc


def create_private_environment(
    repository_root: Path,
    parent_environment: Mapping[str, str] | None = None,
    *,
    is_windows: bool | None = None,
) -> PreparedEnvironment:
    """Construct the minimal child environment without starting a process."""

    parent = os.environ if parent_environment is None else parent_environment
    windows = os.name == "nt" if is_windows is None else is_windows
    path_entries = _validated_path_entries(
        parent.get("PATH"),
        repository_root,
        is_windows=windows,
    )
    private_root = _create_private_root(repository_root, is_windows=windows)
    try:
        home = private_root / "home"
        temporary = private_root / "tmp"
        home.mkdir(mode=0o700)
        temporary.mkdir(mode=0o700)
        path_separator = ";" if windows else os.pathsep
        values: list[tuple[str, str]] = [
            ("PATH", path_separator.join(os.fspath(entry) for entry in path_entries)),
        ]
        if windows:
            for name in ("SystemRoot", "WINDIR"):
                value = parent.get(name)
                if type(value) is str and value:
                    values.append((name, value))
            values.extend(
                (
                    ("PATHEXT", ".COM;.EXE"),
                    ("HOME", os.fspath(home)),
                    ("USERPROFILE", os.fspath(home)),
                    ("APPDATA", os.fspath(home)),
                    ("LOCALAPPDATA", os.fspath(home)),
                    ("TEMP", os.fspath(temporary)),
                    ("TMP", os.fspath(temporary)),
                )
            )
        else:
            values.extend((("HOME", os.fspath(home)), ("TMPDIR", os.fspath(temporary))))
        return PreparedEnvironment(
            path_entries=path_entries,
            values=tuple(values),
            private_root=private_root,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        cleanup_private_environment(PreparedEnvironment(path_entries, (), private_root))
        raise OperationalError(ErrorCode.ENVIRONMENT_INVALID) from exc


def resolve_check_cwd(repository_root: Path, cwd: object) -> Path:
    """Resolve one normalized cwd and reject any filesystem escape."""

    try:
        normalized = normalize_runner_cwd(cwd)
        candidate = (
            repository_root
            if normalized == "."
            else repository_root.joinpath(*normalized.split("/"))
        )
        resolved = candidate.resolve(strict=True)
        if not resolved.is_dir() or not _contained_by(resolved, repository_root):
            raise OperationalError(ErrorCode.CHECK_CWD_INVALID)
        return resolved
    except OperationalError:
        raise
    except (OSError, RuntimeError, TypeError, ValueError) as exc:
        raise OperationalError(ErrorCode.CHECK_CWD_INVALID) from exc


def windows_executable_candidates(token: str) -> tuple[str, ...]:
    """Return the fixed Windows executable names or reject script suffixes."""

    suffix = PureWindowsPath(token).suffix
    if suffix:
        if suffix.casefold() not in {".com", ".exe"}:
            raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED)
        return (token,)
    return tuple(f"{token}{suffix}" for suffix in _WINDOWS_EXECUTABLE_SUFFIXES)


def resolve_executable(
    token: str,
    path_entries: tuple[Path, ...],
    repository_root: Path,
    *,
    is_windows: bool | None = None,
) -> Path:
    """Resolve a bare executable only through the validated external PATH."""

    windows = os.name == "nt" if is_windows is None else is_windows
    names = windows_executable_candidates(token) if windows else (token,)
    for directory in path_entries:
        for name in names:
            candidate = directory / name
            try:
                candidate.lstat()
            except FileNotFoundError:
                continue
            except (OSError, RuntimeError, ValueError) as exc:
                raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED) from exc
            try:
                resolved = candidate.resolve(strict=True)
                file_stat = resolved.stat()
            except (OSError, RuntimeError, ValueError) as exc:
                raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED) from exc
            if (
                not stat.S_ISREG(file_stat.st_mode)
                or not os.access(resolved, os.X_OK)
                or _contained_by(resolved, repository_root)
            ):
                raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED)
            return resolved
    raise OperationalError(ErrorCode.EXECUTABLE_NOT_FOUND)


def _cwd_identity(path: Path) -> tuple[int, int]:
    try:
        file_stat = path.stat()
    except (OSError, RuntimeError, ValueError) as exc:
        raise OperationalError(ErrorCode.CHECK_CWD_INVALID) from exc
    return (file_stat.st_dev, file_stat.st_ino)


def _open_cwd_descriptor(path: Path) -> tuple[tuple[int, int], int | None]:
    """Pin one POSIX cwd object and return its non-inheritable descriptor."""

    if os.name == "nt":
        return _cwd_identity(path), None

    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    descriptor: int | None = None
    try:
        descriptor = os.open(path, flags)
        os.set_inheritable(descriptor, False)
        held_stat = os.fstat(descriptor)
        held_identity = (held_stat.st_dev, held_stat.st_ino)
        if not stat.S_ISDIR(held_stat.st_mode) or _cwd_identity(path) != held_identity:
            raise OperationalError(ErrorCode.CHECK_CWD_INVALID)
        return held_identity, descriptor
    except OperationalError:
        if descriptor is not None:
            os.close(descriptor)
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        if descriptor is not None:
            with suppress(OSError):
                os.close(descriptor)
        raise OperationalError(ErrorCode.CHECK_CWD_INVALID) from exc


def cleanup_prepared_checks(prepared_checks: tuple[PreparedCheck, ...]) -> bool:
    """Close runtime-only cwd descriptors retained by static preflight."""

    succeeded = True
    for prepared in prepared_checks:
        if prepared.cwd_descriptor is None:
            continue
        try:
            os.close(prepared.cwd_descriptor)
        except OSError:
            succeeded = False
    return succeeded


def _executable_identity(path: Path) -> tuple[int, int, int, int]:
    try:
        file_stat = path.stat()
    except FileNotFoundError as exc:
        raise OperationalError(ErrorCode.EXECUTABLE_NOT_FOUND) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED) from exc
    return (
        file_stat.st_dev,
        file_stat.st_ino,
        file_stat.st_size,
        file_stat.st_mtime_ns,
    )


def revalidate_prepared_check(
    prepared: PreparedCheck,
    repository_root: Path,
) -> PreparedCheck:
    """Revalidate exact cwd and executable objects immediately before spawn."""

    current_cwd = resolve_check_cwd(repository_root, prepared.check.cwd)
    current_identity = _cwd_identity(current_cwd)
    if current_cwd != prepared.cwd:
        raise OperationalError(ErrorCode.CHECK_CWD_INVALID)
    if prepared.cwd_descriptor is None:
        if current_identity != prepared.cwd_identity:
            raise OperationalError(ErrorCode.CHECK_CWD_INVALID)
    else:
        try:
            held_stat = os.fstat(prepared.cwd_descriptor)
        except OSError as exc:
            raise OperationalError(ErrorCode.CHECK_CWD_INVALID) from exc
        held_identity = (held_stat.st_dev, held_stat.st_ino)
        if (
            not stat.S_ISDIR(held_stat.st_mode)
            or held_identity != prepared.cwd_identity
            or current_identity != held_identity
        ):
            raise OperationalError(ErrorCode.CHECK_CWD_INVALID)

    executable = prepared.executable
    try:
        link_stat = executable.lstat()
    except FileNotFoundError as exc:
        raise OperationalError(ErrorCode.EXECUTABLE_NOT_FOUND) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED) from exc
    if _is_link_or_reparse(link_stat):
        raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED)
    try:
        resolved = executable.resolve(strict=True)
        file_stat = resolved.stat()
    except FileNotFoundError as exc:
        raise OperationalError(ErrorCode.EXECUTABLE_NOT_FOUND) from exc
    except (OSError, RuntimeError, ValueError) as exc:
        raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED) from exc
    if (
        resolved != executable
        or not stat.S_ISREG(file_stat.st_mode)
        or not os.access(resolved, os.X_OK)
        or _contained_by(resolved, repository_root)
        or _executable_identity(resolved) != prepared.executable_identity
    ):
        raise OperationalError(ErrorCode.EXECUTABLE_UNTRUSTED)
    return prepared


def _static_preflight(
    plan: ExecutionPlan,
    repository_root: Path,
    environment: PreparedEnvironment,
) -> tuple[tuple[PreparedCheck, ...], tuple[tuple[str, str], ...]]:
    """Preflight every planned check before any future process could start."""

    prepared: list[PreparedCheck] = []
    failures: list[tuple[str, str]] = []
    descriptor: int | None = None
    try:
        for check in plan.checks:
            try:
                cwd = resolve_check_cwd(repository_root, check.cwd)
                executable = resolve_executable(
                    check.argv[0],
                    environment.path_entries,
                    repository_root,
                )
            except OperationalError as exc:
                failures.append((check.id, exc.codes[0]))
                continue

            descriptor = None
            try:
                executable_identity = _executable_identity(executable)
                cwd_identity, descriptor = _open_cwd_descriptor(cwd)
                prepared.append(
                    PreparedCheck(
                        check=check,
                        executable=executable,
                        cwd=cwd,
                        cwd_identity=cwd_identity,
                        executable_identity=executable_identity,
                        cwd_descriptor=descriptor,
                    )
                )
                descriptor = None
            except OperationalError as exc:
                if descriptor is not None:
                    os.close(descriptor)
                failures.append((check.id, exc.codes[0]))
    except Exception:
        if descriptor is not None:
            with suppress(OSError):
                os.close(descriptor)
        cleanup_prepared_checks(tuple(prepared))
        raise
    return tuple(prepared), tuple(failures)


def _empty_output() -> OutputSummary:
    return OutputSummary(bytes_captured=0, truncated=False)


def _check_result(
    check: PlannedCheck,
    status: CheckStatus,
    error_code: str | None,
) -> CheckResult:
    return CheckResult(
        id=check.id,
        cwd=check.cwd,
        timeout_seconds=check.timeout_seconds,
        status=status,
        exit_code=None,
        timed_out=False,
        stdout=_empty_output(),
        stderr=_empty_output(),
        error_code=error_code,
    )


def _result(
    *,
    status: RunStatus,
    exit_code: int,
    mode: RunMode,
    lane: Lane,
    checks: tuple[CheckResult, ...] = (),
    errors: tuple[str, ...] = (),
) -> RunResult:
    return RunResult(
        result=status,
        exit_code=exit_code,
        mode=mode,
        lane=lane,
        checks=checks,
        errors=stable_error_codes(*errors),
    )


def fail_closed_run(
    mode: RunMode,
    lane: Lane,
    *error_codes: ErrorCode | str,
    exit_code: int = 1,
) -> RunResult:
    """Build a no-plan Runner failure without exposing filesystem details."""

    return _result(
        status=RunStatus.FAIL,
        exit_code=exit_code,
        mode=mode,
        lane=lane,
        errors=stable_error_codes(*error_codes),
    )


def _environment_failure(plan: ExecutionPlan, mode: RunMode) -> RunResult:
    return _result(
        status=RunStatus.FAIL,
        exit_code=1,
        mode=mode,
        lane=plan.lane,
        checks=tuple(
            _check_result(check, CheckStatus.ERROR, ErrorCode.ENVIRONMENT_INVALID.value)
            for check in plan.checks
        ),
        errors=(ErrorCode.ENVIRONMENT_INVALID.value,),
    )


def _preflight_failure(
    plan: ExecutionPlan,
    mode: RunMode,
    failures: tuple[tuple[str, str], ...],
) -> RunResult:
    failure_codes = dict(failures)
    return _result(
        status=RunStatus.FAIL,
        exit_code=1,
        mode=mode,
        lane=plan.lane,
        checks=tuple(
            _check_result(check, CheckStatus.ERROR, failure_codes[check.id])
            if check.id in failure_codes
            else _check_result(
                check,
                CheckStatus.NOT_RUN,
                ErrorCode.NOT_RUN_PREFLIGHT.value,
            )
            for check in plan.checks
        ),
        errors=stable_error_codes(*(code for _check_id, code in failures)),
    )


def _dry_run_result(plan: ExecutionPlan) -> RunResult:
    return _result(
        status=RunStatus.DRY_RUN,
        exit_code=0,
        mode=RunMode.DRY_RUN,
        lane=plan.lane,
        checks=tuple(_check_result(check, CheckStatus.PLANNED, None) for check in plan.checks),
    )


def _noop_result(mode: RunMode, lane: Lane) -> RunResult:
    return _result(
        status=RunStatus.DRY_RUN if mode is RunMode.DRY_RUN else RunStatus.PASS,
        exit_code=0,
        mode=mode,
        lane=lane,
    )


def _internal_preflight_failure(plan: ExecutionPlan, mode: RunMode) -> RunResult:
    """Fail closed while retaining a plan that could not be fully prepared."""

    return _result(
        status=RunStatus.FAIL,
        exit_code=3,
        mode=mode,
        lane=plan.lane,
        checks=tuple(
            _check_result(check, CheckStatus.NOT_RUN, ErrorCode.NOT_RUN_INTERNAL.value)
            for check in plan.checks
        ),
        errors=(ErrorCode.INTERNAL_ERROR.value,),
    )


def internal_run_failure(result: RunResult) -> RunResult:
    """Convert a safely assembled result into the documented internal-failure form."""

    checks = tuple(
        replace(
            check,
            status=CheckStatus.NOT_RUN,
            error_code=ErrorCode.NOT_RUN_INTERNAL.value,
        )
        if check.status is CheckStatus.PLANNED
        else check
        for check in result.checks
    )
    return _result(
        status=RunStatus.FAIL,
        exit_code=3,
        mode=result.mode,
        lane=result.lane,
        checks=checks,
        errors=stable_error_codes(*result.errors, ErrorCode.INTERNAL_ERROR),
    )


def plan_runner_invocation(
    *,
    repository: object,
    config_value: object,
    lane: Lane,
    dry_run: bool,
    parent_environment: Mapping[str, str] | None = None,
) -> RunResult:
    """Load, preflight, and optionally execute one Runner invocation."""

    mode = RunMode.DRY_RUN if dry_run else RunMode.EXECUTE
    try:
        repository_root = resolve_repository_root(repository)
    except OperationalError as exc:
        return fail_closed_run(mode, lane, *exc.codes)

    try:
        config_path = resolve_runner_config_path(config_value, repository_root)
        configuration = load_runner_configuration(config_path)
    except OperationalError as exc:
        return fail_closed_run(mode, lane, *exc.codes)

    plan = build_execution_plan(configuration, lane)
    if not plan.checks:
        return _noop_result(mode, lane)

    try:
        environment = create_private_environment(repository_root, parent_environment)
    except OperationalError:
        return _environment_failure(plan, mode)
    except Exception:
        return _internal_preflight_failure(plan, mode)

    result: RunResult | None = None
    prepared: tuple[PreparedCheck, ...] = ()
    try:
        try:
            prepared, failures = _static_preflight(plan, repository_root, environment)
        except Exception:
            result = _internal_preflight_failure(plan, mode)
        else:
            if failures:
                result = _preflight_failure(plan, mode, failures)
            elif dry_run:
                result = _dry_run_result(plan)
            else:
                from reglane.executor import execute_plan

                result = execute_plan(
                    plan=plan,
                    prepared_checks=prepared,
                    repository_root=repository_root,
                    environment=environment,
                )
    finally:
        prepared_cleanup_ok = cleanup_prepared_checks(prepared)
        environment_cleanup_ok = cleanup_private_environment(environment)
        if result is not None and not (prepared_cleanup_ok and environment_cleanup_ok):
            result = internal_run_failure(result)
    if result is None:
        raise RuntimeError
    return result
