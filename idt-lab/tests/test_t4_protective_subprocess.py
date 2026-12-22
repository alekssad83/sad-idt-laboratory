"""Isolated fake-worker tests for the bounded T4-pre subprocess primitive."""

from __future__ import annotations

from enum import Enum
import errno
import math
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

import pytest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import idt_lab.subprocess_safety as safety  # noqa: E402


WORKER = Path(__file__).resolve().parent / "helpers" / "t4_fake_worker.py"
DESCENDANT_STARTED = "descendant-started"
DESCENDANT_RELEASE = "descendant-release"
DESCENDANT_SURVIVED = "descendant-survived"
DESCENDANT_EXPIRED = "descendant-expired"
MARKER_OBSERVATION_GRACE_SECONDS = 0.5
MAX_MARKER_OBSERVATION_SECONDS = 6.0


class DescendantOutcome(Enum):
    STOPPED = "STOPPED"
    SURVIVED = "SURVIVED"
    EXPIRED = "EXPIRED"
    UNCONFIRMED = "UNCONFIRMED"


def _run(tmp_path: Path, mode: str, *, payload: object = None) -> safety.ProtectedResponse:
    return safety.run_protected_json(
        WORKER,
        {"mode": mode, "payload": payload},
        cwd=tmp_path,
    )


def _assert_failure(
    tmp_path: Path, mode: str, expected: str
) -> safety.SafeFailure:
    with pytest.raises(safety.SafeFailure) as captured:
        _run(tmp_path, mode)
    assert captured.value.reason == expected
    assert captured.value.diagnostic["status"] == "SAFE_FAILURE"
    return captured.value


def _classify_descendant(
    tmp_path: Path,
    *,
    release: bool,
    cleanup_confirmed: bool,
) -> DescendantOutcome:
    started = tmp_path / DESCENDANT_STARTED
    survived = tmp_path / DESCENDANT_SURVIVED
    expired = tmp_path / DESCENDANT_EXPIRED
    if not started.is_file():
        return DescendantOutcome.UNCONFIRMED
    try:
        child_deadline = float(started.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DescendantOutcome.UNCONFIRMED
    if not math.isfinite(child_deadline):
        return DescendantOutcome.UNCONFIRMED

    now = time.monotonic()
    required_end = child_deadline + MARKER_OBSERVATION_GRACE_SECONDS
    bounded_end = min(required_end, now + MAX_MARKER_OBSERVATION_SECONDS)
    if release:
        (tmp_path / DESCENDANT_RELEASE).write_text("release", encoding="utf-8")

    while True:
        survived_exists = survived.is_file()
        expired_exists = expired.is_file()
        if survived_exists and expired_exists:
            return DescendantOutcome.UNCONFIRMED
        if survived_exists:
            return DescendantOutcome.SURVIVED
        if expired_exists:
            return DescendantOutcome.EXPIRED
        if time.monotonic() >= bounded_end:
            if bounded_end < required_end:
                return DescendantOutcome.UNCONFIRMED
            if cleanup_confirmed:
                return DescendantOutcome.STOPPED
            return DescendantOutcome.UNCONFIRMED
        time.sleep(0.01)


def _assert_spawned_descendant_was_stopped(tmp_path: Path) -> None:
    outcome = _classify_descendant(
        tmp_path,
        release=True,
        cleanup_confirmed=True,
    )
    assert outcome is DescendantOutcome.STOPPED, (
        f"expected protective stop, observed {outcome.value}"
    )


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_success_is_canonical_and_deterministic(tmp_path: Path) -> None:
    first = _run(tmp_path, "success", payload={"z": 1, "a": "value"})
    second = _run(tmp_path, "success", payload={"z": 1, "a": "value"})
    expected = b'{"echo":{"a":"value","z":1},"status":"OK"}\n'
    assert first.value == {"echo": {"a": "value", "z": 1}, "status": "OK"}
    assert first.canonical_bytes == expected
    assert second.canonical_bytes == expected


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_trace_sink_captures_bounded_process_facts(tmp_path: Path) -> None:
    records: list[dict[str, object]] = []
    result = safety.run_protected_json(
        WORKER, {"mode": "success", "payload": None}, cwd=tmp_path,
        trace_sink=records.append,
    )
    assert result.value["status"] == "OK"
    assert len(records) == 1
    record = records[0]
    assert record["os_exit_code"] == 0
    assert record["timed_out"] is False
    assert record["overflow_stream"] is None
    assert record["terminal_state"] == "SUCCESS"
    assert record["cleanup"]["outcome"] == "CONFIRMED"


def test_parent_bound_trace_sink_preserves_frozen_worker_api(tmp_path: Path) -> None:
    records: list[dict[str, object]] = []
    with safety._bound_transport_trace_sink(records.append):
        response = safety.run_protected_json(
            WORKER, {"mode": "success", "payload": {"ok": True}}, cwd=tmp_path
        )
    assert response.value == {"status": "OK", "echo": {"ok": True}}
    assert len(records) == 1
    assert records[0]["terminal_state"] == "SUCCESS"
    assert records[0]["environment"] == {"LANG": "C", "LC_ALL": "C"}


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_trace_overflow_retains_only_bounded_prefix(tmp_path: Path) -> None:
    records: list[dict[str, object]] = []
    with pytest.raises(safety.SafeFailure, match="STDOUT_LIMIT_EXCEEDED"):
        safety.run_protected_json(
            WORKER, {"mode": "stdout_overflow", "payload": None}, cwd=tmp_path,
            trace_sink=records.append,
        )
    assert len(records) == 1
    stream = records[0]["stdout"]
    assert stream["captured_bytes"] == safety.MAX_STDOUT_BYTES
    assert stream["observed_bytes_lower_bound"] == safety.MAX_STDOUT_BYTES + 1
    assert stream["truncated"] is True
    assert records[0]["overflow_stream"] == "stdout"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_trace_timeout_and_nonzero_are_terminal_controlled_failures(
    tmp_path: Path,
) -> None:
    timeout_records: list[dict[str, object]] = []
    with pytest.raises(safety.SafeFailure, match="TIMEOUT"):
        safety.run_protected_json(
            WORKER, {"mode": "timeout", "payload": None}, cwd=tmp_path,
            trace_sink=timeout_records.append,
        )
    assert timeout_records[0]["timed_out"] is True
    assert timeout_records[0]["cleanup"]["outcome"] == "CONFIRMED"
    assert timeout_records[0]["terminal_state"] == "CONTROLLED_FAILURE"

    nonzero_records: list[dict[str, object]] = []
    with pytest.raises(safety.SafeFailure, match="CHILD_NONZERO_EXIT"):
        safety.run_protected_json(
            WORKER, {"mode": "nonzero", "payload": None}, cwd=tmp_path,
            trace_sink=nonzero_records.append,
        )
    assert nonzero_records[0]["os_exit_code"] == 7
    assert nonzero_records[0]["terminal_state"] == "CONTROLLED_FAILURE"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_cleanup_failure_trace_is_failed_and_incomplete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    records: list[dict[str, object]] = []

    def fail_cleanup(*_args: object, **_kwargs: object) -> None:
        raise safety.SafeFailure("PROCESS_GROUP_CLEANUP_FAILED")

    monkeypatch.setattr(safety, "_terminate_process_group", fail_cleanup)
    with pytest.raises(safety.SafeFailure, match="PROCESS_GROUP_CLEANUP_FAILED"):
        safety.run_protected_json(
            WORKER, {"mode": "success", "payload": None}, cwd=tmp_path,
            trace_sink=records.append,
        )
    assert records[0]["cleanup"]["outcome"] == "FAILED"
    assert records[0]["cleanup"]["diagnostic"] == "PROCESS_GROUP_CLEANUP_FAILED"
    assert records[0]["terminal_state"] == "INCOMPLETE"


def test_interrupt_after_direct_child_reap_never_confirms_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    records: list[dict[str, object]] = []

    def interrupt_after_reap(
        process: object, *_args: object, **_kwargs: object
    ) -> None:
        process.wait(timeout=3)  # type: ignore[attr-defined]
        raise KeyboardInterrupt

    monkeypatch.setattr(safety, "_terminate_process_group", interrupt_after_reap)
    with pytest.raises(KeyboardInterrupt):
        safety.run_protected_json(
            WORKER,
            {"mode": "success", "payload": {"ok": True}},
            cwd=tmp_path,
            trace_sink=records.append,
        )
    assert len(records) == 1
    assert records[0]["cleanup"] == {
        "attempted": True,
        "outcome": "FAILED",
        "direct_child_reaped": True,
        "process_group_terminal": False,
        "diagnostic": "PROCESS_GROUP_CLEANUP_FAILED",
    }
    assert records[0]["terminal_state"] == "INCOMPLETE"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_trace_sink_failure_is_fail_closed(tmp_path: Path) -> None:
    def reject_trace(_record: dict[str, object]) -> None:
        raise RuntimeError("synthetic sink failure")

    with pytest.raises(safety.SafeFailure, match="TRACE_SINK_FAILED"):
        safety.run_protected_json(
            WORKER, {"mode": "success", "payload": None}, cwd=tmp_path,
            trace_sink=reject_trace,
        )


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_request_limit_is_fail_closed_before_spawn(tmp_path: Path) -> None:
    with pytest.raises(safety.SafeFailure, match="REQUEST_LIMIT_EXCEEDED") as captured:
        _run(tmp_path, "success", payload="x" * safety.MAX_REQUEST_BYTES)
    assert captured.value.reason == "REQUEST_LIMIT_EXCEEDED"


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_nonzero_exit_is_controlled(tmp_path: Path) -> None:
    failure = _assert_failure(tmp_path, "nonzero", "CHILD_NONZERO_EXIT")
    assert failure.diagnostic["child_exit_code"] == 7


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_invalid_utf8_is_rejected(tmp_path: Path) -> None:
    _assert_failure(tmp_path, "invalid_utf8", "RESPONSE_INVALID")


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_multiple_json_outputs_are_rejected(tmp_path: Path) -> None:
    _assert_failure(tmp_path, "multiple_json", "MULTIPLE_OR_TRAILING_RESPONSE")


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_stdout_limit_terminates_worker(tmp_path: Path) -> None:
    failure = _assert_failure(tmp_path, "stdout_overflow", "STDOUT_LIMIT_EXCEEDED")
    assert failure.diagnostic["stdout_bytes"] == safety.MAX_STDOUT_BYTES + 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_stderr_limit_terminates_worker(tmp_path: Path) -> None:
    failure = _assert_failure(tmp_path, "stderr_overflow", "STDERR_LIMIT_EXCEEDED")
    assert failure.diagnostic["stderr_bytes"] == safety.MAX_STDERR_BYTES + 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_nonempty_stderr_fails_even_with_valid_stdout(tmp_path: Path) -> None:
    _assert_failure(tmp_path, "stderr_nonempty", "STDERR_NOT_EMPTY")


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_timeout_is_controlled_and_bounded(tmp_path: Path) -> None:
    started = time.monotonic()
    _assert_failure(tmp_path, "timeout", "TIMEOUT")
    elapsed = time.monotonic() - started
    assert elapsed >= safety.TEST_TIMEOUT_SECONDS
    assert elapsed < safety.TEST_TIMEOUT_SECONDS + 2.0


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_timeout_cleans_process_group_descendant(tmp_path: Path) -> None:
    _assert_failure(tmp_path, "spawn_descendant_timeout", "TIMEOUT")
    _assert_spawned_descendant_was_stopped(tmp_path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_parent_exception_cleans_process_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_factory = selectors.DefaultSelector
    selector_instances: list[ExplodingSelector] = []

    class ExplodingSelector:
        def __init__(self) -> None:
            self.inner = real_factory()
            self.handshake_seen = False
            selector_instances.append(self)

        def register(self, *args: object, **kwargs: object) -> object:
            return self.inner.register(*args, **kwargs)

        def unregister(self, *args: object, **kwargs: object) -> object:
            return self.inner.unregister(*args, **kwargs)

        def select(self, timeout: float | None = None) -> object:
            if self.handshake_seen:
                time.sleep(0.2)
                raise RuntimeError("deterministic parent failure")
            events = self.inner.select(timeout)
            if any(key.data == "stdout" for key, _mask in events):
                self.handshake_seen = True
            return events

        def close(self) -> None:
            self.inner.close()

    monkeypatch.setattr(safety.selectors, "DefaultSelector", ExplodingSelector)
    _assert_failure(tmp_path, "spawn_descendant_parent_failure", "PARENT_FAILURE")
    assert selector_instances[0].handshake_seen
    _assert_spawned_descendant_was_stopped(tmp_path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_exited_child_descendant_holding_pipes_is_cleaned(tmp_path: Path) -> None:
    _assert_failure(tmp_path, "exit_descendant_holds_pipes", "TIMEOUT")
    _assert_spawned_descendant_was_stopped(tmp_path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_exited_child_descendant_using_devnull_is_cleaned(tmp_path: Path) -> None:
    response = _run(tmp_path, "exit_descendant_devnull")
    assert response.value == {"status": "OK"}
    _assert_spawned_descendant_was_stopped(tmp_path)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_descendant_marker_positive_control(tmp_path: Path) -> None:
    request = b'{"mode":"marker_positive_control","payload":null}\n'
    completed = subprocess.run(
        [sys.executable, "-I", str(WORKER)],
        input=request,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=tmp_path,
        check=False,
        timeout=3.0,
    )
    assert completed.returncode == 0
    assert completed.stdout == b'{"status":"OK"}\n'
    assert completed.stderr == b""
    assert _classify_descendant(
        tmp_path,
        release=True,
        cleanup_confirmed=False,
    ) is DescendantOutcome.SURVIVED


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_descendant_expiry_is_not_counted_as_protective_stop(tmp_path: Path) -> None:
    request = b'{"mode":"marker_positive_control","payload":null}\n'
    completed = subprocess.run(
        [sys.executable, "-I", str(WORKER)],
        input=request,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=tmp_path,
        check=False,
        timeout=3.0,
    )
    assert completed.returncode == 0
    assert _classify_descendant(
        tmp_path,
        release=False,
        cleanup_confirmed=False,
    ) is DescendantOutcome.EXPIRED


def test_missing_descendant_evidence_is_unconfirmed(tmp_path: Path) -> None:
    assert _classify_descendant(
        tmp_path,
        release=False,
        cleanup_confirmed=False,
    ) is DescendantOutcome.UNCONFIRMED


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_sigterm_ignoring_worker_is_escalated_to_sigkill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_killpg = safety.os.killpg
    signals_sent: list[int] = []

    def recording_killpg(process_group: int, selected_signal: int) -> None:
        if selected_signal != 0:
            signals_sent.append(selected_signal)
        real_killpg(process_group, selected_signal)

    monkeypatch.setattr(safety.os, "killpg", recording_killpg)
    _assert_failure(tmp_path, "ignore_sigterm", "TIMEOUT")
    assert signal.SIGTERM in signals_sent
    assert signal.SIGKILL in signals_sent


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_unconfirmed_cleanup_is_controlled_and_preserves_original_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def denied_group_operation(process_group: int, selected_signal: int) -> None:
        del process_group, selected_signal
        raise OSError(errno.EINVAL, "deterministic group-operation failure")

    monkeypatch.setattr(safety.os, "killpg", denied_group_operation)

    with pytest.raises(safety.SafeFailure) as captured:
        safety.run_protected_json(
            WORKER,
            {"mode": "stdout_overflow", "payload": None},
            cwd=tmp_path,
            termination_grace_seconds=0.0,
        )

    assert captured.value.reason == "PROCESS_GROUP_CLEANUP_FAILED"
    assert isinstance(captured.value.__cause__, safety.SafeFailure)
    assert captured.value.__cause__.reason == "STDOUT_LIMIT_EXCEEDED"


@pytest.mark.parametrize(
    "disposition",
    [signal.SIG_IGN, lambda _signum, _frame: None],
    ids=["ignored", "custom-handler"],
)
def test_nondefault_sigchld_is_rejected_before_spawn(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    disposition: object,
) -> None:
    monkeypatch.setattr(safety.signal, "getsignal", lambda _signal: disposition)

    def forbidden_popen(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("worker must not be spawned")

    monkeypatch.setattr(safety.subprocess, "Popen", forbidden_popen)
    with pytest.raises(safety.SafeFailure) as captured:
        _run(tmp_path, "success")
    assert captured.value.reason == "SIGCHLD_DISPOSITION_UNSUPPORTED"


def test_approved_test_only_constants() -> None:
    assert safety.MAX_REQUEST_BYTES == 65_536
    assert safety.MAX_STDOUT_BYTES == 65_536
    assert safety.MAX_STDERR_BYTES == 16_384
    assert safety.TEST_TIMEOUT_SECONDS == 3.0
    assert safety.TERMINATION_GRACE_SECONDS == 0.5


def test_linux_stat_parser_handles_closing_parenthesis_in_comm() -> None:
    tail = "S 1 731 731 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 987654 0"
    task = safety._parse_linux_stat(f"731 (a)b c) {tail}\n".encode(), 731)
    assert task.state == "S"
    assert task.process_group == 731
    assert task.session == 731
    assert task.starttime == 987654


@pytest.mark.parametrize(
    "record",
    [b"", b"12 missing-fields\n", b"12 (name) S 1 12\n"],
)
def test_linux_stat_parser_rejects_incomplete_records(record: bytes) -> None:
    with pytest.raises(safety._ProcSnapshotIncomplete):
        safety._parse_linux_stat(record, 12)


class _FakeLinuxProcess:
    def __init__(self, events: list[object]) -> None:
        self.pid = 731
        self.returncode: int | None = None
        self.events = events

    def wait(self, timeout: float) -> int:
        assert timeout > 0
        self.events.append("wait")
        self.returncode = -signal.SIGKILL
        return self.returncode


class _DeterministicClock:
    def __init__(self) -> None:
        self.now = 100.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, duration: float) -> None:
        self.now += max(duration, 0.001)


def _linux_identity() -> safety._LinuxLeaderIdentity:
    return safety._LinuxLeaderIdentity(
        pid=731,
        process_group=731,
        session=731,
        starttime=12345,
        pid_namespace=(1, 2),
    )


def _linux_task(
    tid: int,
    state: str,
    *,
    process_group: int = 731,
    starttime: int | None = None,
) -> safety._LinuxTask:
    return safety._LinuxTask(
        tid=tid,
        state=state,
        process_group=process_group,
        session=731,
        starttime=tid if starttime is None else starttime,
    )


def _install_linux_cleanup_fakes(
    monkeypatch: pytest.MonkeyPatch,
    snapshots: list[object],
) -> tuple[_FakeLinuxProcess, list[object]]:
    events: list[object] = []
    clock = _DeterministicClock()
    process = _FakeLinuxProcess(events)
    index = 0

    def verify(_identity: safety._LinuxLeaderIdentity) -> None:
        events.append("verify")

    def killpg(_group: int, selected_signal: int) -> None:
        events.append(selected_signal)

    def scan(_session: int) -> tuple[safety._LinuxTask, ...]:
        nonlocal index
        events.append("scan")
        selected = snapshots[min(index, len(snapshots) - 1)]
        index += 1
        if isinstance(selected, BaseException):
            raise selected
        return selected  # type: ignore[no-any-return]

    monkeypatch.setattr(safety, "_verify_linux_leader_identity", verify)
    monkeypatch.setattr(safety, "_scan_linux_session", scan)
    monkeypatch.setattr(safety.os, "killpg", killpg)
    monkeypatch.setattr(safety.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(safety.time, "sleep", clock.sleep)
    return process, events


def test_linux_cleanup_kills_before_terminal_proof_and_never_after_reap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    terminal = (_linux_task(731, "Z"),)
    process, events = _install_linux_cleanup_fakes(
        monkeypatch, [terminal, terminal]
    )
    safety._terminate_process_group_linux(process, 0.05, _linux_identity())
    assert events[:4] == ["verify", signal.SIGTERM, "verify", signal.SIGKILL]
    assert events[-1] == "wait"
    assert signal.SIGKILL in events[: events.index("wait")]
    assert events[events.index("wait") + 1 :] == []


@pytest.mark.parametrize(
    "snapshots",
    [
        # A creator appears between terminal observations and remains live.
        [
            (_linux_task(731, "Z"),),
            (_linux_task(731, "Z"), _linux_task(900, "S")),
        ],
        # A live descendant is in another process group of the same session.
        [
            (
                _linux_task(731, "Z"),
                _linux_task(901, "S", process_group=901),
            )
        ],
        # Uninterruptible sleep is not terminal.
        [(_linux_task(731, "Z"), _linux_task(902, "D"))],
        # An incomplete proc view never proves cleanup.
        [safety._ProcSnapshotIncomplete("incomplete test snapshot")],
    ],
    ids=["concurrent-creator", "other-process-group", "D-state", "incomplete-proc"],
)
def test_linux_cleanup_fails_closed_without_complete_terminal_session(
    monkeypatch: pytest.MonkeyPatch,
    snapshots: list[object],
) -> None:
    process, events = _install_linux_cleanup_fakes(monkeypatch, snapshots)
    with pytest.raises(safety.SafeFailure, match="PROCESS_GROUP_CLEANUP_FAILED"):
        safety._terminate_process_group_linux(process, 0.0, _linux_identity())
    assert signal.SIGTERM in events
    assert signal.SIGKILL in events
    assert "wait" not in events


def test_linux_cleanup_accepts_consistent_slow_zombies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    zombies = (
        _linux_task(731, "Z"),
        _linux_task(903, "Z", process_group=903),
    )
    process, events = _install_linux_cleanup_fakes(
        monkeypatch, [zombies, zombies]
    )
    safety._terminate_process_group_linux(process, 0.0, _linux_identity())
    assert events[-1] == "wait"
