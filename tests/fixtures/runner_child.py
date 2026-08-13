"""Controlled child behaviors for Runner executor tests only."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path


def _write_json(path: str, payload: object) -> None:
    Path(path).write_text(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def _emit(descriptor: int, count: int, byte: bytes) -> None:
    remaining = count
    block = byte * 8_192
    while remaining:
        chunk = block[: min(len(block), remaining)]
        written = os.write(descriptor, chunk)
        remaining -= written


def _output(stdout_count: int, stderr_count: int, invalid: bool) -> None:
    stdout_byte = b"\xff" if invalid else b"o"
    stderr_byte = b"\xfe" if invalid else b"e"
    threads = (
        threading.Thread(
            target=_emit,
            args=(sys.stdout.fileno(), stdout_count, stdout_byte),
        ),
        threading.Thread(
            target=_emit,
            args=(sys.stderr.fileno(), stderr_count, stderr_byte),
        ),
    )
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def _flood_for(seconds: float) -> None:
    threads = (
        threading.Thread(target=_emit_forever, args=(sys.stdout.fileno(), b"o"), daemon=True),
        threading.Thread(target=_emit_forever, args=(sys.stderr.fileno(), b"e"), daemon=True),
    )
    for thread in threads:
        thread.start()
    time.sleep(seconds)
    os._exit(0)


def _emit_forever(descriptor: int, byte: bytes) -> None:
    block = byte * 8_192
    while True:
        os.write(descriptor, block)


def _hold_pipe(stream_name: str, seconds: float, marker: str) -> None:
    stdout = sys.stdout if stream_name in {"stdout", "both"} else subprocess.DEVNULL
    stderr = sys.stderr if stream_name in {"stderr", "both"} else subprocess.DEVNULL
    subprocess.Popen(
        (sys.executable, __file__, "sleep-write", str(seconds), marker),
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=stderr,
        close_fds=True,
        shell=False,
    )


def main() -> int:
    action = sys.argv[1]
    arguments = sys.argv[2:]
    if action == "exit":
        return int(arguments[0])
    if action == "sleep":
        time.sleep(float(arguments[0]))
        return 0
    if action == "sleep-write":
        time.sleep(float(arguments[0]))
        Path(arguments[1]).write_text("finished\n", encoding="utf-8")
        return 0
    if action == "ignore-term":
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(float(arguments[0]))
        return 0
    if action == "ignore-term-write-after":
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(float(arguments[0]))
        Path(arguments[1]).write_text("survived\n", encoding="utf-8")
        return 0
    if action == "spawn-group-child":
        subprocess.Popen(
            (
                sys.executable,
                __file__,
                "ignore-term-write-after",
                arguments[0],
                arguments[1],
            ),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            shell=False,
        )
        time.sleep(float(arguments[2]))
        return 0
    if action == "record-args":
        _write_json(arguments[0], arguments[1:])
        return 0
    if action == "record-environment":
        _write_json(arguments[0], dict(os.environ))
        return 0
    if action == "record-stdin":
        _write_json(arguments[0], {"bytes": len(sys.stdin.buffer.read(1))})
        return 0
    if action == "write-fd":
        inherited = True
        try:
            os.write(int(arguments[1]), b"inherited")
        except OSError:
            inherited = False
        _write_json(arguments[0], {"inherited": inherited})
        return 0
    if action == "append":
        with Path(arguments[0]).open("a", encoding="utf-8") as stream:
            stream.write(arguments[1] + "\n")
        return int(arguments[2])
    if action == "output":
        _output(int(arguments[0]), int(arguments[1]), arguments[2] == "invalid")
        return int(arguments[3])
    if action == "unicode-output":
        os.write(sys.stdout.fileno(), "雪🙂".encode())
        os.write(sys.stderr.fileno(), "错误".encode())
        return 0
    if action == "flood-for":
        _flood_for(float(arguments[0]))
    if action == "hold-pipe":
        _hold_pipe(arguments[0], float(arguments[1]), arguments[2])
        return 0
    if action == "terminate-self" and hasattr(signal, "SIGTERM"):
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(1)
        return 99
    raise SystemExit(64)


if __name__ == "__main__":
    raise SystemExit(main())
