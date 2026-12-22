"""Isolated fake child used only by the T4-pre protective-subprocess tests."""

from __future__ import annotations

import json
from pathlib import Path
import signal
import subprocess
import sys
import time


MAX_REQUEST_BYTES = 65_536
DESCENDANT_MAX_LIFETIME_SECONDS = 5.0


def _canonical_line(value: object) -> bytes:
    return (
        json.dumps(
            value,
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        + b"\n"
    )


def _spawn_marker_descendant(*, inherit_output: bool = False) -> bool:
    script = (
        "import pathlib,time; "
        "started=pathlib.Path('descendant-started'); "
        "release=pathlib.Path('descendant-release'); "
        "survived=pathlib.Path('descendant-survived'); "
        "expired=pathlib.Path('descendant-expired'); "
        f"deadline=time.monotonic()+{DESCENDANT_MAX_LIFETIME_SECONDS!r}; "
        "started.write_text(str(deadline), encoding='utf-8'); "
        "\nwhile not release.exists() and time.monotonic()<deadline: time.sleep(0.01)\n"
        "if release.exists(): survived.write_text('alive', encoding='utf-8')\n"
        "else: expired.write_text('expired', encoding='utf-8')"
    )
    subprocess.Popen(
        [sys.executable, "-I", "-c", script],
        stdin=subprocess.DEVNULL,
        stdout=None if inherit_output else subprocess.DEVNULL,
        stderr=None if inherit_output else subprocess.DEVNULL,
        close_fds=True,
    )
    deadline = time.monotonic() + 2.0
    started = Path("descendant-started")
    while not started.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    return started.is_file()


def main() -> int:
    data = sys.stdin.buffer.readline(MAX_REQUEST_BYTES + 2)
    if len(data) > MAX_REQUEST_BYTES or not data.endswith(b"\n"):
        return 64
    try:
        request = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 65
    mode = request.get("mode")

    if mode == "success":
        sys.stdout.buffer.write(
            _canonical_line({"echo": request.get("payload"), "status": "OK"})
        )
        return 0
    if mode == "nonzero":
        return 7
    if mode == "invalid_utf8":
        sys.stdout.buffer.write(b"\xff\n")
        return 0
    if mode == "multiple_json":
        sys.stdout.buffer.write(b'{"one":1}\n{"two":2}\n')
        return 0
    if mode == "stdout_overflow":
        sys.stdout.buffer.write(b"x" * 65_537)
        sys.stdout.buffer.flush()
        time.sleep(10)
        return 0
    if mode == "stderr_overflow":
        sys.stderr.buffer.write(b"x" * 16_385)
        sys.stderr.buffer.flush()
        time.sleep(10)
        return 0
    if mode == "stderr_nonempty":
        sys.stderr.buffer.write(b"warning\n")
        sys.stdout.buffer.write(_canonical_line({"status": "OK"}))
        return 0
    if mode == "timeout":
        time.sleep(10)
        return 0
    if mode == "ignore_sigterm":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(10)
        return 0
    if mode == "spawn_descendant_timeout":
        if not _spawn_marker_descendant():
            return 70
        time.sleep(10)
        return 0
    if mode == "spawn_descendant_parent_failure":
        if not _spawn_marker_descendant():
            return 70
        sys.stdout.buffer.write(b"READY\n")
        sys.stdout.buffer.flush()
        time.sleep(10)
        return 0
    if mode == "exit_descendant_holds_pipes":
        if not _spawn_marker_descendant(inherit_output=True):
            return 70
        sys.stdout.buffer.write(_canonical_line({"status": "OK"}))
        return 0
    if mode == "exit_descendant_devnull":
        if not _spawn_marker_descendant():
            return 70
        sys.stdout.buffer.write(_canonical_line({"status": "OK"}))
        return 0
    if mode == "marker_positive_control":
        if not _spawn_marker_descendant():
            return 70
        sys.stdout.buffer.write(_canonical_line({"status": "OK"}))
        return 0

    sys.stdout.buffer.write(_canonical_line({"status": "UNKNOWN_MODE"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
