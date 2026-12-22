"""Synthetic-only tests for byte-exact protected transport."""

from __future__ import annotations

import base64
from decimal import Decimal
import hashlib
import os
from pathlib import Path
import subprocess

import pytest

import idt_lab.subprocess_safety as safety
import idt_lab.worker_protocol as protocol


WORKER = Path(__file__).resolve().parent / "helpers" / "t3_hp_stub_worker.py"


def _run(
    tmp_path: Path,
    request: bytes,
    *,
    timeout_seconds: float = safety.TEST_TIMEOUT_SECONDS,
    transport_policy: object | None = None,
) -> safety.ProtectedResponse:
    return safety.run_protected_bytes(
        WORKER,
        request,
        cwd=tmp_path,
        timeout_seconds=timeout_seconds,
        termination_grace_seconds=0.1,
        transport_policy=transport_policy,
    )


def _assert_failure(
    tmp_path: Path,
    request: bytes,
    reason: str,
    *,
    timeout_seconds: float = safety.TEST_TIMEOUT_SECONDS,
) -> safety.SafeFailure:
    with pytest.raises(safety.SafeFailure) as caught:
        _run(tmp_path, request, timeout_seconds=timeout_seconds)
    assert caught.value.reason == reason
    return caught.value


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_request_is_transmitted_byte_for_byte(tmp_path: Path) -> None:
    request = b"echo:\x00\xff\r\n exact bytes \x80\n"
    response = _run(tmp_path, request)

    assert base64.b64decode(response.value["input_b64"], validate=True) == request
    assert response.value["input_sha256"] == hashlib.sha256(request).hexdigest()
    assert response.value["status"] == "SYNTHETIC_ONLY"
    assert response.canonical_bytes.endswith(b"\n")


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_large_duplex_exchange_does_not_deadlock(tmp_path: Path) -> None:
    response = _run(tmp_path, b"duplex:" + b"x" * 60_000)
    assert response.value == {"payload": "x" * 50_000}


def test_request_requires_exact_bytes(tmp_path: Path) -> None:
    with pytest.raises(safety.SafeFailure) as caught:
        safety.run_protected_bytes(
            WORKER,
            bytearray(b"not exact bytes"),  # type: ignore[arg-type]
            cwd=tmp_path,
        )
    assert caught.value.reason == "REQUEST_TYPE_INVALID"


def test_request_limit_fails_before_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden_popen(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("oversized request must not spawn a worker")

    monkeypatch.setattr(safety.subprocess, "Popen", forbidden_popen)
    with pytest.raises(safety.SafeFailure) as caught:
        safety.run_protected_bytes(
            WORKER,
            b"x" * (safety.MAX_REQUEST_BYTES + 1),
            cwd=tmp_path,
        )
    assert caught.value.reason == "REQUEST_LIMIT_EXCEEDED"


def _active_synthetic_policy(
    monkeypatch: pytest.MonkeyPatch,
    *,
    request_cap: int,
    projection_cap: int = 65_536,
) -> object:
    policy = protocol._TrustedTransportPolicy(
        policy_id="SYNTHETIC_BOUNDARY_TEST",
        case_id="SYNTHETIC",
        input_sha256="1" * 64,
        instrument_id="k9-hp-v0.4",
        core_sha256="2" * 64,
        caps=protocol.DirectionalCaps(
            request_cap=request_cap,
            projection_cap=projection_cap,
            stdout_cap=65_536,
            stderr_cap=16_384,
        ),
    )
    monkeypatch.setattr(
        protocol,
        "_ACTIVE_TRANSPORT_POLICIES",
        protocol.MappingProxyType({policy.policy_id: policy}),
    )
    return policy


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
@pytest.mark.parametrize("request_size", [80_368, 734_732])
def test_authorized_directional_request_caps_are_enforced_by_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request_size: int
) -> None:
    cap = 131_072 if request_size < 131_072 else 1_048_576
    policy = _active_synthetic_policy(monkeypatch, request_cap=cap)
    request = b"duplex:" + b"x" * (request_size - len(b"duplex:"))
    response = _run(tmp_path, request, transport_policy=policy)
    assert response.value == {"payload": "x" * 50_000}


def test_policy_cap_and_inactive_policy_fail_before_spawn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = _active_synthetic_policy(monkeypatch, request_cap=131_072)
    calls = 0

    def forbidden_popen(*_args: object, **_kwargs: object) -> None:
        nonlocal calls
        calls += 1
        raise AssertionError("rejected request must not spawn")

    monkeypatch.setattr(safety.subprocess, "Popen", forbidden_popen)
    with pytest.raises(safety.SafeFailure, match="REQUEST_LIMIT_EXCEEDED"):
        _run(tmp_path, b"x" * 131_073, transport_policy=policy)
    monkeypatch.setattr(
        protocol, "_ACTIVE_TRANSPORT_POLICIES", protocol.MappingProxyType({})
    )
    with pytest.raises(safety.SafeFailure, match="TRANSPORT_POLICY_INVALID"):
        _run(tmp_path, b"ok", transport_policy=policy)
    assert calls == 0


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_elevated_request_does_not_elevate_stdout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = _active_synthetic_policy(monkeypatch, request_cap=131_072)
    with pytest.raises(safety.SafeFailure) as caught:
        _run(tmp_path, b"stdout-overflow", transport_policy=policy)
    assert caught.value.reason == "STDOUT_LIMIT_EXCEEDED"
    assert caught.value.diagnostic["stdout_bytes"] == 65_537


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
@pytest.mark.parametrize(
    ("request_bytes", "reason"),
    [
        (b"invalid-utf8", "RESPONSE_INVALID"),
        (b"multiple", "MULTIPLE_OR_TRAILING_RESPONSE"),
        (b"noncanonical", "RESPONSE_NONCANONICAL"),
        (b"empty", "EMPTY_RESPONSE"),
    ],
)
def test_malformed_output_fails_closed(
    tmp_path: Path, request_bytes: bytes, reason: str
) -> None:
    _assert_failure(tmp_path, request_bytes, reason)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_nonzero_exit_is_controlled(tmp_path: Path) -> None:
    failure = _assert_failure(tmp_path, b"nonzero", "CHILD_NONZERO_EXIT")
    assert failure.diagnostic["child_exit_code"] == 7


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_stdout_overflow_is_controlled(tmp_path: Path) -> None:
    failure = _assert_failure(
        tmp_path, b"stdout-overflow", "STDOUT_LIMIT_EXCEEDED"
    )
    assert failure.diagnostic["stdout_bytes"] == safety.MAX_STDOUT_BYTES + 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_stderr_overflow_is_controlled(tmp_path: Path) -> None:
    failure = _assert_failure(
        tmp_path, b"stderr-overflow", "STDERR_LIMIT_EXCEEDED"
    )
    assert failure.diagnostic["stderr_bytes"] == safety.MAX_STDERR_BYTES + 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_nonempty_stderr_fails_closed(tmp_path: Path) -> None:
    _assert_failure(tmp_path, b"stderr", "STDERR_NOT_EMPTY")


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_timeout_is_controlled_and_worker_is_finite(tmp_path: Path) -> None:
    _assert_failure(tmp_path, b"timeout", "TIMEOUT", timeout_seconds=0.1)


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_subprocess_uses_isolated_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_popen = subprocess.Popen
    observed: list[object] = []

    def recording_popen(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
        observed.append(args[0])
        return real_popen(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(safety.subprocess, "Popen", recording_popen)
    _run(tmp_path, b"echo:isolation")
    assert observed == [[safety.sys.executable, "-I", str(WORKER)]]


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups required")
def test_existing_json_wrapper_retains_canonical_contract(tmp_path: Path) -> None:
    request = {"z": 1, "a": "value"}
    expected_request = b'{"a":"value","z":1}\n'
    response = safety.run_protected_json(WORKER, request, cwd=tmp_path)
    assert base64.b64decode(response.value["input_b64"], validate=True) == expected_request
    assert response.canonical_bytes.endswith(b"\n")


def _pure_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, response_bytes: bytes
) -> safety.ProtectedResponse:
    def finite_transport(*_args: object, **_kwargs: object) -> bytes:
        return response_bytes

    monkeypatch.setattr(safety, "_run_protected_transport", finite_transport)
    return safety.run_protected_bytes(
        Path("/synthetic/nonexistent-worker"), b"{}\n", cwd=tmp_path
    )


@pytest.mark.parametrize(
    ("response_bytes", "expected"),
    [
        (b'{"value":0.00001}\n', Decimal("1e-5")),
        (b'{"value":32e-8}\n', Decimal("3.2e-7")),
        (b'{"value":1e21}\n', Decimal("1e21")),
        (b'{"value":1e22}\n', Decimal("1e22")),
        (b'{"value":-0.00001}\n', Decimal("-1e-5")),
        (
            b'{"value":0.123456789012345678901234567890123456789}\n',
            Decimal("0.123456789012345678901234567890123456789"),
        ),
        (b'{"value":0.0001}\n', Decimal("1e-4")),
        (b'{"value":0.00010001}\n', Decimal("1.0001e-4")),
    ],
)
def test_canonical_decimal_response_preserves_exact_value_and_bytes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    response_bytes: bytes,
    expected: Decimal,
) -> None:
    response = _pure_response(tmp_path, monkeypatch, response_bytes)
    assert response.canonical_bytes == response_bytes
    assert type(response.value["value"]) is Decimal
    assert response.value["value"] == expected


def test_numeric_token_4096_is_accepted_4097_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted = b'{"value":' + (b"1" * 4096) + b"}\n"
    response = _pure_response(tmp_path, monkeypatch, accepted)
    assert response.canonical_bytes == accepted
    assert type(response.value["value"]) is int

    rejected = b'{"value":' + (b"1" * 4097) + b"}\n"
    with pytest.raises(safety.SafeFailure) as caught:
        _pure_response(tmp_path, monkeypatch, rejected)
    assert caught.value.reason == "RESPONSE_INVALID"


@pytest.mark.parametrize(
    ("response_bytes", "reason"),
    [
        (b'{"value":-0}\n', "RESPONSE_NONCANONICAL"),
        (b'{"value":1e-05}\n', "RESPONSE_NONCANONICAL"),
        (b'{"value":1e+21}\n', "RESPONSE_NONCANONICAL"),
        (b'{"value":NaN}\n', "RESPONSE_INVALID"),
        (b'{"value":Infinity}\n', "RESPONSE_INVALID"),
        (b'{"value":1,"value":2}\n', "RESPONSE_INVALID"),
        (b'{"value":1e}\n', "RESPONSE_INVALID"),
        (b'{"value":1}', "RESPONSE_FRAMING_INVALID"),
        (b'{"value":1}\n{}\n', "MULTIPLE_OR_TRAILING_RESPONSE"),
    ],
)
def test_decimal_response_negative_cases_remain_fail_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    response_bytes: bytes,
    reason: str,
) -> None:
    with pytest.raises(safety.SafeFailure) as caught:
        _pure_response(tmp_path, monkeypatch, response_bytes)
    assert caught.value.reason == reason
