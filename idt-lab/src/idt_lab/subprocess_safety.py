"""Bounded, fail-closed subprocess transport for the T4-pre fake-worker gate.

This module is deliberately generic.  It does not import or invoke HP or R2,
does not assign Laboratory exit codes, and does not establish production
timeout policy.  Its process-group containment does not cover descendants that
deliberately escape the worker group with ``setsid()`` or ``setpgid()``.
"""

from __future__ import annotations

from dataclasses import dataclass
import base64
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import selectors
import signal
import stat
import subprocess
import sys
import time
from typing import Any, Callable

from .canonical import CanonicalJSONError, canonical_json_bytes, parse_json_bytes
from .worker_protocol import (
    WorkerProtocolError,
    transport_policy_caps,
    transport_policy_id,
)


MAX_REQUEST_BYTES = 65_536
MAX_STDOUT_BYTES = 65_536
MAX_STDERR_BYTES = 16_384
TEST_TIMEOUT_SECONDS = 3.0
TERMINATION_GRACE_SECONDS = 0.5

_ACTIVE_TRACE_SINK: ContextVar[
    Callable[[dict[str, object]], None] | None
] = ContextVar("idt_lab_transport_trace_sink", default=None)


@contextmanager
def _bound_transport_trace_sink(
    trace_sink: Callable[[dict[str, object]], None] | None,
):
    """Bind one parent-owned trace sink without changing frozen worker APIs."""

    token = _ACTIVE_TRACE_SINK.set(trace_sink)
    try:
        yield
    finally:
        _ACTIVE_TRACE_SINK.reset(token)

_READ_CHUNK = 8_192
_PROC_FILE_LIMIT = 65_536
_TERMINAL_LINUX_STATES = frozenset({"X", "Z"})


class SafeFailure(RuntimeError):
    """Controlled generic failure with a bounded, non-secret diagnostic."""

    def __init__(
        self,
        reason: str,
        *,
        child_exit_code: int | None = None,
        stdout_bytes: int = 0,
        stderr_bytes: int = 0,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.diagnostic = {
            "child_exit_code": child_exit_code,
            "reason": reason,
            "status": "SAFE_FAILURE",
            "stderr_bytes": min(stderr_bytes, MAX_STDERR_BYTES + 1),
            "stdout_bytes": min(stdout_bytes, MAX_STDOUT_BYTES + 1),
        }


@dataclass(frozen=True)
class ProtectedResponse:
    """A validated response and its deterministic canonical representation."""

    value: dict[str, Any]
    canonical_bytes: bytes


@dataclass(frozen=True)
class _LinuxTask:
    """Identity and state parsed from one Linux /proc task record."""

    tid: int
    state: str
    process_group: int
    session: int
    starttime: int


@dataclass(frozen=True)
class _LinuxLeaderIdentity:
    """Stable identity retained while the direct child remains unreaped."""

    pid: int
    process_group: int
    session: int
    starttime: int
    pid_namespace: tuple[int, int]


class _ProcSnapshotIncomplete(RuntimeError):
    """The Linux process view was not complete enough to prove cleanup."""


def _reject_constant(token: str) -> None:
    raise ValueError(f"non-finite JSON constant: {token}")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _canonical_json_line(value: Any) -> bytes:
    try:
        text = json.dumps(
            value,
            allow_nan=False,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise SafeFailure("REQUEST_SERIALIZATION_FAILED") from exc
    encoded = text.encode("utf-8") + b"\n"
    if len(encoded) > MAX_REQUEST_BYTES:
        raise SafeFailure("REQUEST_LIMIT_EXCEEDED")
    return encoded


def _validate_path(path: Path, *, directory: bool) -> Path:
    candidate = Path(path)
    if not candidate.is_absolute():
        raise SafeFailure("PATH_NOT_ABSOLUTE")
    try:
        mode = os.lstat(candidate).st_mode
    except OSError as exc:
        raise SafeFailure("PATH_UNAVAILABLE") from exc
    expected = stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)
    if stat.S_ISLNK(mode) or not expected:
        raise SafeFailure("PATH_TYPE_REJECTED")
    return candidate


def _probe_process_group(process_group: int) -> tuple[bool, OSError | None]:
    """Return conservative group existence and any inconclusive probe error."""

    try:
        os.killpg(process_group, 0)
    except ProcessLookupError:
        return False, None
    except OSError as exc:
        return True, exc
    return True, None


def _wait_for_group_absence(
    process_group: int, timeout: float
) -> tuple[bool, OSError | None]:
    """Wait a bounded interval for a process group to disappear."""

    deadline = time.monotonic() + max(0.0, timeout)
    last_error: OSError | None = None
    while True:
        exists, probe_error = _probe_process_group(process_group)
        if probe_error is not None:
            last_error = probe_error
        if not exists:
            return True, last_error
        if time.monotonic() >= deadline:
            return False, last_error
        time.sleep(0.01)


def _validate_sigchld_disposition() -> None:
    """Require default child-reaping semantics before creating a worker."""

    if not hasattr(signal, "SIGCHLD"):
        raise SafeFailure("SIGCHLD_DISPOSITION_UNSUPPORTED")
    try:
        disposition = signal.getsignal(signal.SIGCHLD)
    except (OSError, ValueError) as exc:
        raise SafeFailure("SIGCHLD_DISPOSITION_UNSUPPORTED") from exc
    if disposition != signal.SIG_DFL:
        raise SafeFailure("SIGCHLD_DISPOSITION_UNSUPPORTED")


def _read_proc_bytes(path: str) -> bytes:
    """Read one small procfs record without following a final symlink."""

    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags)
    try:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, min(_READ_CHUNK, _PROC_FILE_LIMIT + 1 - total))
            if not chunk:
                return b"".join(chunks)
            chunks.append(chunk)
            total += len(chunk)
            if total > _PROC_FILE_LIMIT:
                raise _ProcSnapshotIncomplete("proc record exceeds limit")
    finally:
        os.close(fd)


def _parse_linux_stat(data: bytes, expected_tid: int) -> _LinuxTask:
    """Parse identity fields while allowing spaces and ')' inside comm."""

    if not data or len(data) > _PROC_FILE_LIMIT:
        raise _ProcSnapshotIncomplete("invalid stat record size")
    first_space = data.find(b" ")
    open_paren = data.find(b"(", first_space + 1)
    close_paren = data.rfind(b") ")
    if first_space <= 0 or open_paren != first_space + 1 or close_paren < open_paren:
        raise _ProcSnapshotIncomplete("malformed stat comm field")
    try:
        parsed_tid = int(data[:first_space].decode("ascii"))
        fields = data[close_paren + 2 :].split()
        if len(fields) < 20:
            raise ValueError("stat record is truncated")
        state = fields[0].decode("ascii")
        process_group = int(fields[2].decode("ascii"))
        session = int(fields[3].decode("ascii"))
        starttime = int(fields[19].decode("ascii"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise _ProcSnapshotIncomplete("invalid stat field") from exc
    if parsed_tid != expected_tid or len(state) != 1:
        raise _ProcSnapshotIncomplete("stat identity mismatch")
    return _LinuxTask(
        tid=parsed_tid,
        state=state,
        process_group=process_group,
        session=session,
        starttime=starttime,
    )


def _read_linux_stat(path: str, expected_tid: int) -> _LinuxTask:
    try:
        return _parse_linux_stat(_read_proc_bytes(path), expected_tid)
    except FileNotFoundError as exc:
        raise _ProcSnapshotIncomplete("proc task disappeared") from exc
    except OSError as exc:
        raise _ProcSnapshotIncomplete("proc task is unreadable") from exc


def _pid_namespace_identity(pid: int | str) -> tuple[int, int]:
    try:
        namespace = os.stat(f"/proc/{pid}/ns/pid")
    except OSError as exc:
        raise _ProcSnapshotIncomplete("PID namespace is unreadable") from exc
    return namespace.st_dev, namespace.st_ino


def _validate_linux_proc_visibility() -> tuple[int, int]:
    """Reject known restricted procfs views; unknown visibility fails closed."""

    try:
        mountinfo = _read_proc_bytes("/proc/self/mountinfo")
    except (OSError, _ProcSnapshotIncomplete) as exc:
        raise _ProcSnapshotIncomplete("procfs mount metadata unavailable") from exc
    proc_mounts = []
    for raw_line in mountinfo.splitlines():
        left, separator, right = raw_line.partition(b" - ")
        if not separator:
            raise _ProcSnapshotIncomplete("malformed mountinfo")
        left_fields = left.split()
        right_fields = right.split()
        if len(left_fields) < 6 or len(right_fields) < 3:
            raise _ProcSnapshotIncomplete("malformed mountinfo fields")
        if left_fields[4] == b"/proc" and right_fields[0] == b"proc":
            proc_mounts.append((left_fields[5], right_fields[2]))
    if len(proc_mounts) != 1:
        raise _ProcSnapshotIncomplete("unambiguous procfs mount not found")
    options = b",".join(proc_mounts[0]).split(b",")
    if any(option.startswith(b"hidepid=") for option in options):
        raise _ProcSnapshotIncomplete("restricted procfs visibility")

    self_pid = os.getpid()
    self_task = _read_linux_stat("/proc/self/stat", self_pid)
    if (
        self_task.process_group != os.getpgrp()
        or self_task.session != os.getsid(0)
    ):
        raise _ProcSnapshotIncomplete("procfs identity is inconsistent")
    return _pid_namespace_identity("self")


def _capture_linux_leader_identity(pid: int) -> _LinuxLeaderIdentity:
    parent_namespace = _validate_linux_proc_visibility()
    leader = _read_linux_stat(f"/proc/{pid}/stat", pid)
    leader_namespace = _pid_namespace_identity(pid)
    if leader.process_group != pid or leader.session != pid:
        raise _ProcSnapshotIncomplete("worker is not its session leader")
    if leader_namespace != parent_namespace:
        raise _ProcSnapshotIncomplete("worker uses another PID namespace")
    return _LinuxLeaderIdentity(
        pid=pid,
        process_group=leader.process_group,
        session=leader.session,
        starttime=leader.starttime,
        pid_namespace=leader_namespace,
    )


def _verify_linux_leader_identity(identity: _LinuxLeaderIdentity) -> None:
    leader = _read_linux_stat(f"/proc/{identity.pid}/stat", identity.pid)
    current_namespace = _pid_namespace_identity(identity.pid)
    if (
        leader.process_group != identity.process_group
        or leader.session != identity.session
        or leader.starttime != identity.starttime
        or current_namespace != identity.pid_namespace
    ):
        raise _ProcSnapshotIncomplete("worker leader identity changed")


def _scan_linux_session(session_id: int) -> tuple[_LinuxTask, ...]:
    """Return every visible thread in one session or fail the whole snapshot."""

    try:
        process_entries = tuple(os.scandir("/proc"))
    except OSError as exc:
        raise _ProcSnapshotIncomplete("cannot enumerate procfs") from exc

    members: list[_LinuxTask] = []
    for entry in process_entries:
        if not entry.name.isascii() or not entry.name.isdecimal():
            continue
        pid = int(entry.name)
        try:
            process = _read_linux_stat(f"/proc/{pid}/stat", pid)
        except _ProcSnapshotIncomplete as exc:
            if isinstance(exc.__cause__, FileNotFoundError):
                raise
            raise
        if process.session != session_id:
            continue
        try:
            task_entries = tuple(os.scandir(f"/proc/{pid}/task"))
        except OSError as exc:
            raise _ProcSnapshotIncomplete("cannot enumerate session tasks") from exc
        for task_entry in task_entries:
            if not task_entry.name.isascii() or not task_entry.name.isdecimal():
                raise _ProcSnapshotIncomplete("unexpected task entry")
            tid = int(task_entry.name)
            task = _read_linux_stat(f"/proc/{pid}/task/{tid}/stat", tid)
            if task.session != session_id:
                raise _ProcSnapshotIncomplete("task session changed during scan")
            members.append(task)
    return tuple(sorted(members, key=lambda task: (task.tid, task.starttime)))


def _terminal_linux_snapshot(tasks: tuple[_LinuxTask, ...]) -> bool:
    return bool(tasks) and all(task.state in _TERMINAL_LINUX_STATES for task in tasks)


def _linux_cleanup_failure(cause: BaseException | None = None) -> None:
    failure = SafeFailure("PROCESS_GROUP_CLEANUP_FAILED")
    if cause is not None:
        raise failure from cause
    raise failure


def _terminate_process_group_linux(
    process: subprocess.Popen[bytes],
    grace_seconds: float,
    identity: _LinuxLeaderIdentity,
) -> None:
    """TERM, mandatory KILL attempt, session proof, then bounded leader reap."""

    if process.returncode is not None:
        _linux_cleanup_failure()
    stage_seconds = max(0.1, grace_seconds)
    started = time.monotonic()
    grace_deadline = started + max(0.0, grace_seconds)
    cleanup_deadline = grace_deadline + 2 * stage_seconds

    try:
        _verify_linux_leader_identity(identity)
        os.killpg(identity.process_group, signal.SIGTERM)
    except ProcessLookupError:
        # The mandatory attempt was made; final session proof remains required.
        pass
    except (OSError, _ProcSnapshotIncomplete) as exc:
        _linux_cleanup_failure(exc)

    while time.monotonic() < grace_deadline:
        time.sleep(min(0.01, grace_deadline - time.monotonic()))

    # KILL is a required barrier even if an earlier observation found zombies.
    # It is never sent after leader identity becomes uncertain.
    try:
        _verify_linux_leader_identity(identity)
        os.killpg(identity.process_group, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except (OSError, _ProcSnapshotIncomplete) as exc:
        _linux_cleanup_failure(exc)

    previous_terminal: tuple[tuple[int, int, int, int], ...] | None = None
    while time.monotonic() < cleanup_deadline:
        try:
            tasks = _scan_linux_session(identity.session)
        except _ProcSnapshotIncomplete:
            previous_terminal = None
            time.sleep(min(0.01, max(0.0, cleanup_deadline - time.monotonic())))
            continue
        if _terminal_linux_snapshot(tasks):
            current = tuple(
                (task.tid, task.starttime, task.process_group, task.session)
                for task in tasks
            )
            if current == previous_terminal:
                break
            previous_terminal = current
        else:
            previous_terminal = None
        time.sleep(min(0.01, max(0.0, cleanup_deadline - time.monotonic())))
    else:
        _linux_cleanup_failure()

    remaining = cleanup_deadline - time.monotonic()
    if remaining <= 0:
        _linux_cleanup_failure()
    try:
        process.wait(timeout=remaining)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _linux_cleanup_failure(exc)
    # No PID/PGID/proc operation is permitted after this reap.


def _terminate_process_group_posix(
    process: subprocess.Popen[bytes], grace_seconds: float
) -> None:
    """Preserve the previously accepted non-Linux POSIX cleanup behavior.

    Signals are sent only while the direct child has not been reaped, so its
    numeric PID cannot be reused as an unrelated process-group identifier.
    After reaping, the group is only probed; an unconfirmed post-condition is a
    controlled cleanup failure.
    """

    process_group = process.pid
    signal_error: OSError | None = None

    # A non-None returncode means Popen has already reaped the direct child.
    # Never signal its old numeric PGID in that state: it may have been reused.
    if process.returncode is None:
        try:
            os.killpg(process_group, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError as exc:
            signal_error = exc

        group_absent, probe_error = _wait_for_group_absence(
            process_group, grace_seconds
        )
        if probe_error is not None:
            signal_error = probe_error

        if not group_absent:
            try:
                os.killpg(process_group, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except OSError as exc:
                signal_error = exc

        try:
            process.wait(timeout=max(0.1, grace_seconds))
        except subprocess.TimeoutExpired:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            except OSError as exc:
                signal_error = exc
            try:
                process.wait(timeout=max(0.1, grace_seconds))
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise SafeFailure("PROCESS_GROUP_CLEANUP_FAILED") from exc
        except OSError as exc:
            raise SafeFailure("PROCESS_GROUP_CLEANUP_FAILED") from exc

    group_absent, probe_error = _wait_for_group_absence(
        process_group, max(0.1, grace_seconds)
    )
    if probe_error is not None:
        signal_error = probe_error
    if not group_absent:
        failure = SafeFailure("PROCESS_GROUP_CLEANUP_FAILED")
        if signal_error is not None:
            raise failure from signal_error
        raise failure


def _terminate_process_group(
    process: subprocess.Popen[bytes],
    grace_seconds: float,
    linux_identity: _LinuxLeaderIdentity | None = None,
) -> None:
    if sys.platform.startswith("linux"):
        if linux_identity is None:
            _linux_cleanup_failure()
        _terminate_process_group_linux(process, grace_seconds, linux_identity)
        return
    _terminate_process_group_posix(process, grace_seconds)


def _close_pipe(pipe: Any) -> None:
    if pipe is not None and not pipe.closed:
        try:
            pipe.close()
        except OSError:
            pass


def _read_bounded(fd: int, buffer: bytearray, maximum: int) -> bytes:
    remaining_probe = maximum - len(buffer) + 1
    size = max(1, min(_READ_CHUNK, remaining_probe))
    return os.read(fd, size)


def _parse_response(data: bytes) -> ProtectedResponse:
    if not data:
        raise SafeFailure("EMPTY_RESPONSE")
    if not data.endswith(b"\n") or data.endswith(b"\n\n"):
        raise SafeFailure("RESPONSE_FRAMING_INVALID", stdout_bytes=len(data))
    payload = data[:-1]
    if b"\n" in payload or b"\r" in payload:
        raise SafeFailure("MULTIPLE_OR_TRAILING_RESPONSE", stdout_bytes=len(data))
    try:
        value = parse_json_bytes(data)
        canonical = canonical_json_bytes(value)
    except CanonicalJSONError as exc:
        raise SafeFailure("RESPONSE_INVALID", stdout_bytes=len(data)) from exc
    if not isinstance(value, dict):
        raise SafeFailure("RESPONSE_INVALID", stdout_bytes=len(data))
    return ProtectedResponse(value=value, canonical_bytes=canonical)


def _run_protected_transport(
    worker: Path,
    request_bytes: bytes,
    *,
    cwd: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
    transport_policy: object | None = None,
    trace_sink: Callable[[dict[str, object]], None] | None = None,
    python_executable: Path | None = None,
    script_arguments: tuple[str, ...] = (),
) -> bytes:
    """Transport already-bounded bytes and return exact captured stdout."""
    if os.name != "posix" or not hasattr(os, "killpg"):
        raise SafeFailure("PLATFORM_UNSUPPORTED")
    if timeout_seconds <= 0 or not math.isfinite(timeout_seconds):
        raise SafeFailure("TIMEOUT_INVALID")
    if termination_grace_seconds < 0 or not math.isfinite(
        termination_grace_seconds
    ):
        raise SafeFailure("TERMINATION_GRACE_INVALID")
    executable = str(python_executable) if python_executable is not None else sys.executable
    if not os.path.isabs(executable):
        raise SafeFailure("INTERPRETER_NOT_ABSOLUTE")
    if (
        type(script_arguments) is not tuple
        or any(
            type(argument) is not str
            or not argument
            or len(argument.encode("utf-8")) > 4096
            or "\x00" in argument
            for argument in script_arguments
        )
    ):
        raise SafeFailure("SCRIPT_ARGUMENTS_INVALID")

    worker_path = _validate_path(Path(worker), directory=False)
    cwd_path = _validate_path(Path(cwd), directory=True)
    _validate_sigchld_disposition()
    try:
        policy_id = transport_policy_id(transport_policy)
        caps = transport_policy_caps(transport_policy)
    except WorkerProtocolError as exc:
        raise SafeFailure("TRANSPORT_POLICY_INVALID") from exc

    process: subprocess.Popen[bytes] | None = None
    linux_identity: _LinuxLeaderIdentity | None = None
    selector: selectors.BaseSelector | None = None
    cleanup_attempted = False
    cleanup_confirmed = False
    stdout_buffer = bytearray()
    stderr_buffer = bytearray()
    input_offset = 0
    streams_open = {"stdout": True, "stderr": True}
    started_at = datetime.now(timezone.utc)
    started_monotonic = time.monotonic()
    worker_command: list[str] = []
    trace_error: Exception | None = None

    try:
        worker_command = [executable, "-I", str(worker_path), *script_arguments]
        if policy_id is not None:
            worker_command.extend(["--transport-policy", policy_id])
        process = subprocess.Popen(
            worker_command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(cwd_path),
            env={"LANG": "C", "LC_ALL": "C"},
            shell=False,
            close_fds=True,
            start_new_session=True,
        )
        if sys.platform.startswith("linux"):
            try:
                linux_identity = _capture_linux_leader_identity(process.pid)
            except _ProcSnapshotIncomplete as exc:
                raise SafeFailure("PROCESS_GROUP_CLEANUP_FAILED") from exc
        if process.stdin is None or process.stdout is None or process.stderr is None:
            raise SafeFailure("PIPE_SETUP_FAILED")

        deadline = time.monotonic() + timeout_seconds
        selector = selectors.DefaultSelector()
        for pipe in (process.stdin, process.stdout, process.stderr):
            os.set_blocking(pipe.fileno(), False)
        selector.register(process.stdin, selectors.EVENT_WRITE, "stdin")
        selector.register(process.stdout, selectors.EVENT_READ, "stdout")
        selector.register(process.stderr, selectors.EVENT_READ, "stderr")

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise SafeFailure(
                    "TIMEOUT",
                    stdout_bytes=len(stdout_buffer),
                    stderr_bytes=len(stderr_buffer),
                )

            events = selector.select(min(remaining, 0.05))
            for key, _mask in events:
                stream = key.data
                pipe = key.fileobj
                fd = pipe.fileno()
                if stream == "stdin":
                    try:
                        written = os.write(fd, request_bytes[input_offset:])
                    except BlockingIOError:
                        continue
                    except BrokenPipeError:
                        written = 0
                        input_offset = len(request_bytes)
                    else:
                        input_offset += written
                    if input_offset >= len(request_bytes) or written == 0:
                        selector.unregister(pipe)
                        _close_pipe(pipe)
                else:
                    target = stdout_buffer if stream == "stdout" else stderr_buffer
                    maximum = (
                        caps.stdout_cap if stream == "stdout" else caps.stderr_cap
                    )
                    try:
                        chunk = _read_bounded(fd, target, maximum)
                    except BlockingIOError:
                        continue
                    if not chunk:
                        selector.unregister(pipe)
                        _close_pipe(pipe)
                        streams_open[stream] = False
                        continue
                    target.extend(chunk)
                    if len(target) > maximum:
                        reason = (
                            "STDOUT_LIMIT_EXCEEDED"
                            if stream == "stdout"
                            else "STDERR_LIMIT_EXCEEDED"
                        )
                        raise SafeFailure(
                            reason,
                            stdout_bytes=len(stdout_buffer),
                            stderr_bytes=len(stderr_buffer),
                        )

            if not streams_open["stdout"] and not streams_open["stderr"]:
                break

        # Keep the direct child unreaped until the complete group has received
        # bounded cleanup signals.  This retains ownership of its numeric PID
        # and prevents signalling a reused PGID.
        cleanup_attempted = True
        _terminate_process_group(process, termination_grace_seconds, linux_identity)
        cleanup_confirmed = True
        exit_code = process.returncode
        if exit_code is None:
            raise SafeFailure("PROCESS_GROUP_CLEANUP_FAILED")
        if exit_code != 0:
            raise SafeFailure(
                "CHILD_NONZERO_EXIT",
                child_exit_code=exit_code,
                stdout_bytes=len(stdout_buffer),
                stderr_bytes=len(stderr_buffer),
            )
        if stderr_buffer:
            raise SafeFailure(
                "STDERR_NOT_EMPTY",
                stdout_bytes=len(stdout_buffer),
                stderr_bytes=len(stderr_buffer),
            )

        return bytes(stdout_buffer)
    except SafeFailure as exc:
        if process is not None and not cleanup_attempted:
            cleanup_attempted = True
            try:
                _terminate_process_group(
                    process, termination_grace_seconds, linux_identity
                )
                cleanup_confirmed = True
            except SafeFailure as cleanup_failure:
                raise cleanup_failure from exc
        raise
    except (KeyboardInterrupt, SystemExit) as exc:
        if process is not None and not cleanup_attempted:
            cleanup_attempted = True
            try:
                _terminate_process_group(
                    process, termination_grace_seconds, linux_identity
                )
                cleanup_confirmed = True
            except SafeFailure as cleanup_failure:
                raise cleanup_failure from exc
        raise
    except BaseException as exc:
        if process is not None and not cleanup_attempted:
            cleanup_attempted = True
            try:
                _terminate_process_group(
                    process, termination_grace_seconds, linux_identity
                )
                cleanup_confirmed = True
            except SafeFailure as cleanup_failure:
                raise cleanup_failure from exc
        raise SafeFailure(
            "PARENT_FAILURE",
            stdout_bytes=len(stdout_buffer),
            stderr_bytes=len(stderr_buffer),
        ) from exc
    finally:
        if trace_sink is not None:
            failure = sys.exc_info()[1]
            reason = failure.reason if isinstance(failure, SafeFailure) else None
            stdout_prefix = bytes(stdout_buffer[: caps.stdout_cap])
            stderr_prefix = bytes(stderr_buffer[: caps.stderr_cap])
            overflow_stream = (
                "stdout" if reason == "STDOUT_LIMIT_EXCEEDED" else
                "stderr" if reason == "STDERR_LIMIT_EXCEEDED" else None
            )
            return_code = None if process is None else process.returncode
            cleanup_outcome = (
                "NOT_REQUIRED" if process is None else
                "CONFIRMED" if cleanup_confirmed and return_code is not None else
                "FAILED"
            )
            ended_at = datetime.now(timezone.utc)
            record: dict[str, object] = {
                "argv": list(worker_command),
                "cwd": str(cwd_path),
                "environment": {"LANG": "C", "LC_ALL": "C"},
                "started_at_utc": started_at.isoformat().replace("+00:00", "Z"),
                "ended_at_utc": ended_at.isoformat().replace("+00:00", "Z"),
                "elapsed_monotonic_seconds": format(
                    time.monotonic() - started_monotonic, ".17g"
                ),
                "timeout_seconds": format(timeout_seconds, ".17g"),
                "termination_grace_seconds": format(
                    termination_grace_seconds, ".17g"
                ),
                "stdout": {
                    "encoding": "base64",
                    "data_base64": base64.b64encode(stdout_prefix).decode("ascii"),
                    "captured_bytes": len(stdout_prefix),
                    "observed_bytes_lower_bound": len(stdout_buffer),
                    "sha256": hashlib.sha256(stdout_prefix).hexdigest(),
                    "truncated": len(stdout_buffer) > len(stdout_prefix),
                },
                "stderr": {
                    "encoding": "base64",
                    "data_base64": base64.b64encode(stderr_prefix).decode("ascii"),
                    "captured_bytes": len(stderr_prefix),
                    "observed_bytes_lower_bound": len(stderr_buffer),
                    "sha256": hashlib.sha256(stderr_prefix).hexdigest(),
                    "truncated": len(stderr_buffer) > len(stderr_prefix),
                },
                "os_exit_code": return_code,
                "timed_out": reason == "TIMEOUT",
                "overflow_stream": overflow_stream,
                "cleanup": {
                    "attempted": cleanup_attempted,
                    "outcome": cleanup_outcome,
                    "direct_child_reaped": (
                        None if process is None else return_code is not None
                    ),
                    "process_group_terminal": (
                        None if process is None else
                        cleanup_outcome == "CONFIRMED"
                    ),
                    "diagnostic": (
                        None if cleanup_outcome != "FAILED" else
                        "PROCESS_GROUP_CLEANUP_FAILED"
                    ),
                },
                "terminal_state": (
                    "SUCCESS" if failure is None else
                    "CONTROLLED_FAILURE" if cleanup_outcome != "FAILED" else
                    "INCOMPLETE"
                ),
                "diagnostic": reason,
            }
            try:
                trace_sink(record)
            except Exception as exc:
                trace_error = exc
        if selector is not None:
            selector.close()
        if process is not None:
            _close_pipe(process.stdin)
            _close_pipe(process.stdout)
            _close_pipe(process.stderr)
        if trace_error is not None:
            raise SafeFailure("TRACE_SINK_FAILED") from trace_error


def run_protected_json(
    worker: Path,
    request: dict[str, Any],
    *,
    cwd: Path,
    timeout_seconds: float = TEST_TIMEOUT_SECONDS,
    termination_grace_seconds: float = TERMINATION_GRACE_SECONDS,
    trace_sink: Callable[[dict[str, object]], None] | None = None,
    python_executable: Path | None = None,
    script_arguments: tuple[str, ...] = (),
) -> ProtectedResponse:
    """Run one isolated fake worker using bounded concurrent pipe I/O.

    This function is POSIX-only and fails closed elsewhere.  ``timeout_seconds``
    and all byte limits are test-only T4-pre parameters.
    """

    request_bytes = _canonical_json_line(request)
    effective_trace_sink = (
        trace_sink if trace_sink is not None else _ACTIVE_TRACE_SINK.get()
    )
    response_bytes = _run_protected_transport(
        worker,
        request_bytes,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        termination_grace_seconds=termination_grace_seconds,
        transport_policy=None,
        trace_sink=effective_trace_sink,
        python_executable=python_executable,
        script_arguments=script_arguments,
    )
    return _parse_response(response_bytes)


def run_protected_bytes(
    worker: Path,
    request_bytes: bytes,
    *,
    cwd: Path,
    timeout_seconds: float = TEST_TIMEOUT_SECONDS,
    termination_grace_seconds: float = TERMINATION_GRACE_SECONDS,
    transport_policy: object | None = None,
    trace_sink: Callable[[dict[str, object]], None] | None = None,
    python_executable: Path | None = None,
    script_arguments: tuple[str, ...] = (),
) -> ProtectedResponse:
    """Transport exact request bytes to one isolated synthetic worker.

    No request decoding or reserialization occurs.  The timeout and byte limits
    remain test-only T4-pre parameters and do not establish production policy.
    """

    if type(request_bytes) is not bytes:
        raise SafeFailure("REQUEST_TYPE_INVALID")
    try:
        caps = transport_policy_caps(transport_policy)
    except WorkerProtocolError as exc:
        raise SafeFailure("TRANSPORT_POLICY_INVALID") from exc
    if len(request_bytes) > caps.request_cap:
        raise SafeFailure("REQUEST_LIMIT_EXCEEDED")
    effective_trace_sink = (
        trace_sink if trace_sink is not None else _ACTIVE_TRACE_SINK.get()
    )
    response_bytes = _run_protected_transport(
        worker,
        request_bytes,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        termination_grace_seconds=termination_grace_seconds,
        transport_policy=transport_policy,
        trace_sink=effective_trace_sink,
        python_executable=python_executable,
        script_arguments=script_arguments,
    )
    response = _parse_response(response_bytes)
    if response.canonical_bytes != response_bytes:
        raise SafeFailure("RESPONSE_NONCANONICAL", stdout_bytes=len(response_bytes))
    return response


__all__ = [
    "MAX_REQUEST_BYTES",
    "MAX_STDERR_BYTES",
    "MAX_STDOUT_BYTES",
    "ProtectedResponse",
    "SafeFailure",
    "TERMINATION_GRACE_SECONDS",
    "TEST_TIMEOUT_SECONDS",
    "run_protected_bytes",
    "run_protected_json",
]
