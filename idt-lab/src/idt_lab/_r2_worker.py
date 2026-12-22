"""Fail-closed worker foundation for the historical, non-normative R2 v3.

Pure tests inject a finite stub.  The historical ``run_case`` is imported only
by ``process_live_request`` after an explicit gate and exact source checks.
Protocol hashes establish technical binding only; they do not establish trust,
provenance, Laboratory status, or scientific correctness.
"""

from __future__ import annotations

import sys

# The protected transport invokes ``python -I`` without ``-B``.  Set this
# before any Laboratory or scientific-module imports.
sys.dont_write_bytecode = True

from collections.abc import Callable, Mapping
from decimal import Decimal
import hashlib
import importlib
import importlib.util
import os
from pathlib import Path
import stat
from types import MappingProxyType
from typing import Any

from idt_lab.canonical import CanonicalJSONError, canonical_json_bytes, parse_json_bytes
from idt_lab.subprocess_safety import ProtectedResponse, run_protected_bytes
from idt_lab.fixed_fixture_profile_v1 import FIXTURES_BY_CASE
from idt_lab.worker_protocol import (
    MAX_PROTOCOL_MESSAGE_BYTES,
    WorkerResponse,
    WorkerProtocolError,
    build_request,
    build_response,
    parse_request,
    parse_response,
    resolve_transport_policy,
    transport_policy_caps,
)


R2_INSTRUMENT_ID = "r2-v3"
R2_SOURCE_SHA256 = "76db9ce807f17f3954913db44d1e0a357395b285f900a58d4d4f7f042eb59c26"
R2_SOURCE_SIZE_BYTES = 26_418
TA_P1_INPUT_SHA256 = "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e"
ALLOWED_INPUTS: Mapping[str, str] = MappingProxyType(
    {case_id: record.canonical_sha256 for case_id, record in FIXTURES_BY_CASE.items()}
)

_MAX_SOURCE_BYTES = 1_048_576
_FORBIDDEN_RESULT_FIELDS = frozenset(
    {"ComparisonInput", "VERIFIED", "input_binding_ok", "laboratory_status", "provenance_ok", "trusted"}
)


class R2WorkerError(ValueError):
    """The R2 boundary rejected an unsafe or inconsistent operation."""


def _read_regular_file(path: Path, *, maximum_bytes: int) -> bytes:
    candidate = Path(path)
    if not candidate.is_absolute():
        raise R2WorkerError("R2 source path must be absolute")
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_CLOEXEC"):
        raise R2WorkerError("safe R2 source verification is unsupported")
    try:
        descriptor = os.open(candidate, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise R2WorkerError("R2 source is missing or unsafe") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise R2WorkerError("R2 source is not a regular file")
        if metadata.st_size > maximum_bytes:
            raise R2WorkerError("R2 source exceeds identity limit")
        chunks: list[bytes] = []
        remaining = metadata.st_size
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b"".join(chunks)
        if len(content) != metadata.st_size:
            raise R2WorkerError("R2 source changed while reading")
        return content
    except OSError as exc:
        raise R2WorkerError("R2 source could not be read") from exc
    finally:
        os.close(descriptor)


def verify_r2_source(source_path: Path) -> str:
    """Verify the exact historical source without importing or executing it."""

    content = _read_regular_file(Path(source_path), maximum_bytes=_MAX_SOURCE_BYTES)
    if len(content) != R2_SOURCE_SIZE_BYTES:
        raise R2WorkerError("R2 source size mismatch")
    digest = hashlib.sha256(content).hexdigest()
    if digest != R2_SOURCE_SHA256:
        raise R2WorkerError("R2 source SHA-256 mismatch")
    return digest


def _reject_r2_bytecode(source_path: Path) -> None:
    cache = Path(source_path).parent / "__pycache__"
    try:
        if cache.exists() and any(
            candidate.name.startswith("r2_reference_v3.")
            and candidate.name.endswith((".pyc", ".pyo"))
            for candidate in cache.iterdir()
        ):
            raise R2WorkerError("unverified R2 bytecode is present")
    except OSError as exc:
        raise R2WorkerError("R2 bytecode preflight could not be completed") from exc


def _require_live_gate(live_execution_authorized: bool) -> None:
    if type(live_execution_authorized) is not bool or not live_execution_authorized:
        raise R2WorkerError("live R2 execution is not authorized")


def _validate_allowed_projection(projection: object, input_sha256: str) -> dict[str, Any]:
    if type(projection) is not dict:
        raise R2WorkerError("canonical projection must be an exact object")
    case_id = projection.get("case_id")
    if type(case_id) is not str or case_id not in ALLOWED_INPUTS:
        raise R2WorkerError("case is not in the fixed R2 allowlist")
    if ALLOWED_INPUTS[case_id] != input_sha256:
        raise R2WorkerError("canonical projection SHA-256 is not allowlisted")
    metadata = projection.get("metadata")
    if type(metadata) is not dict or type(metadata.get("t_unit")) is not str:
        raise R2WorkerError("projection metadata is malformed")
    times, counts = projection.get("t"), projection.get("y")
    if type(times) is not list or not all(type(value) is str for value in times):
        raise R2WorkerError("R2 times must be exact decimal strings")
    if type(counts) is not list or not all(type(value) is int and value >= 0 for value in counts):
        raise R2WorkerError("R2 counts must be nonnegative exact integers")
    if len(times) != len(counts):
        raise R2WorkerError("R2 time/count lengths differ")
    # t_unit remains bound in the admitted projection and its hash.  Historical
    # R2 accepts only case_id/t/y and has no independent unit-validation API.
    return {"case_id": case_id, "t": list(times), "y": list(counts)}


def _contains_forbidden_assertion(value: object) -> bool:
    if type(value) is dict:
        if _FORBIDDEN_RESULT_FIELDS.intersection(value):
            return True
        return any(_contains_forbidden_assertion(item) for item in value.values())
    if type(value) is list:
        return any(_contains_forbidden_assertion(item) for item in value)
    return False


def scientific_result_projection(raw_result: dict[str, Any]) -> dict[str, Any]:
    """Remove only operational timing from a complete raw R2 result."""

    if type(raw_result) is not dict:
        raise R2WorkerError("R2 result must be an exact object")
    projected = {key: value for key, value in raw_result.items() if key != "seconds"}
    # Canonicalization validates the full retained evidence tree.
    canonical_json_bytes(projected)
    return projected


def _canonicalize_r2_json_value(value: object) -> Any:
    """Map finite binary64 output to its exact shortest decimal JSON value."""

    if value is None or type(value) in (bool, int, str, Decimal):
        return value
    if type(value) is float:
        if not (value == value and value not in (float("inf"), float("-inf"))):
            raise R2WorkerError("R2 result contains a non-finite float")
        return Decimal(repr(value))
    if type(value) is list:
        return [_canonicalize_r2_json_value(item) for item in value]
    if type(value) is dict:
        if not all(type(key) is str for key in value):
            raise R2WorkerError("R2 result contains a non-string key")
        return {key: _canonicalize_r2_json_value(item) for key, item in value.items()}
    raise R2WorkerError("R2 result contains an unsupported JSON value")


def _evidence_envelope(raw_result: dict[str, Any]) -> dict[str, Any]:
    if _contains_forbidden_assertion(raw_result):
        raise R2WorkerError("R2 result must not assert Laboratory trust or status")
    canonical_raw = _canonicalize_r2_json_value(raw_result)
    if type(canonical_raw) is not dict:
        raise R2WorkerError("R2 result must be an exact object")
    scientific = scientific_result_projection(canonical_raw)
    return {
        "evidence_classification": "HISTORICAL_NON_NORMATIVE",
        "raw_r2_result": canonical_raw,
        "scientific_result": scientific,
        "scientific_result_sha256": hashlib.sha256(canonical_json_bytes(scientific)).hexdigest(),
    }


def process_request(
    request_bytes: bytes,
    *,
    run_case: Callable[[dict[str, Any]], dict[str, Any]],
    transport_policy: object | None = None,
) -> bytes:
    """Process one allowlisted request using an explicitly injected R2 stub."""

    try:
        request = parse_request(
            request_bytes,
            expected_instrument_id=R2_INSTRUMENT_ID,
            expected_core_sha256=R2_SOURCE_SHA256,
            transport_policy=transport_policy,
        )
        projection = parse_json_bytes(request.projection_bytes)
        r2_case = _validate_allowed_projection(projection, request.input_sha256)
        raw_result = run_case(r2_case)
        if type(raw_result) is not dict:
            raise R2WorkerError("R2 stub result must be an exact object")
        if raw_result.get("case_id") != r2_case["case_id"]:
            raise R2WorkerError("R2 result case_id mismatch")
        return build_response(
            _evidence_envelope(raw_result),
            instrument_id=R2_INSTRUMENT_ID,
            input_sha256=request.input_sha256,
            core_sha256=R2_SOURCE_SHA256,
            transport_policy=transport_policy,
        )
    except R2WorkerError:
        raise
    except (WorkerProtocolError, CanonicalJSONError) as exc:
        raise R2WorkerError("R2 worker protocol validation failed") from exc
    except Exception as exc:
        raise R2WorkerError("R2 stub execution failed") from exc


def _load_frozen_run_case(source_path: Path) -> Callable[[dict[str, Any]], dict[str, Any]]:
    expected = Path(source_path)
    verify_r2_source(expected)
    if "r2_reference_v3" in sys.modules:
        raise R2WorkerError("R2 module was loaded before identity checks")
    specification = importlib.util.find_spec("r2_reference_v3")
    if specification is None or specification.origin is None:
        raise R2WorkerError("R2 module is not importable in isolation")
    if Path(specification.origin).resolve() != expected.resolve():
        raise R2WorkerError("R2 import origin mismatch")
    module = importlib.import_module("r2_reference_v3")
    if Path(getattr(module, "__file__", "")).resolve() != expected.resolve():
        raise R2WorkerError("loaded R2 origin mismatch")
    run_case = getattr(module, "run_case", None)
    if not callable(run_case):
        raise R2WorkerError("historical R2 run_case is unavailable")
    verify_r2_source(expected)
    return run_case


def process_live_request(
    request_bytes: bytes,
    *,
    source_path: Path,
    live_execution_authorized: bool,
    transport_policy_id: str | None = None,
) -> bytes:
    """Gated future live branch; this task does not invoke it."""

    _require_live_gate(live_execution_authorized)
    source = Path(source_path)
    verify_r2_source(source)
    _reject_r2_bytecode(source)
    policy = resolve_transport_policy(
        transport_policy_id,
        instrument_id=R2_INSTRUMENT_ID,
        core_sha256=R2_SOURCE_SHA256,
    )
    request = parse_request(
        request_bytes,
        expected_instrument_id=R2_INSTRUMENT_ID,
        expected_core_sha256=R2_SOURCE_SHA256,
        transport_policy=policy,
    )
    projection = parse_json_bytes(request.projection_bytes)
    _validate_allowed_projection(projection, request.input_sha256)
    run_case = _load_frozen_run_case(source)
    response = process_request(
        request_bytes, run_case=run_case, transport_policy=policy
    )
    verify_r2_source(source)
    return response


def run_gated_live_r2(
    projection_bytes: bytes,
    *,
    worker: Path,
    expected_worker_sha256: str,
    cwd: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
    live_execution_authorized: bool,
    transport_policy_id: str | None = None,
) -> WorkerResponse:
    """Future parent boundary using the existing byte-exact transport.

    Timeout and grace are mandatory caller inputs and establish no production
    defaults.  Successful transport remains historical/non-normative evidence.
    """

    _require_live_gate(live_execution_authorized)
    policy = resolve_transport_policy(
        transport_policy_id,
        instrument_id=R2_INSTRUMENT_ID,
        core_sha256=R2_SOURCE_SHA256,
    )
    worker_path = Path(worker)
    worker_bytes = _read_regular_file(worker_path, maximum_bytes=_MAX_SOURCE_BYTES)
    actual_worker_sha256 = hashlib.sha256(worker_bytes).hexdigest()
    if actual_worker_sha256 != expected_worker_sha256:
        raise R2WorkerError("R2 worker source SHA-256 mismatch")
    request_bytes = build_request(
        projection_bytes,
        instrument_id=R2_INSTRUMENT_ID,
        expected_core_sha256=R2_SOURCE_SHA256,
        transport_policy=policy,
    )
    input_sha256 = hashlib.sha256(projection_bytes).hexdigest()
    if policy is None:
        protected: ProtectedResponse = run_protected_bytes(
            worker_path,
            request_bytes,
            cwd=cwd,
            timeout_seconds=timeout_seconds,
            termination_grace_seconds=termination_grace_seconds,
        )
    else:
        protected = run_protected_bytes(
            worker_path,
            request_bytes,
            cwd=cwd,
            timeout_seconds=timeout_seconds,
            termination_grace_seconds=termination_grace_seconds,
            transport_policy=policy,
        )
    response = parse_response(
        protected.canonical_bytes,
        expected_instrument_id=R2_INSTRUMENT_ID,
        expected_input_sha256=input_sha256,
        expected_core_sha256=R2_SOURCE_SHA256,
        transport_policy=policy,
    )
    if hashlib.sha256(
        _read_regular_file(worker_path, maximum_bytes=_MAX_SOURCE_BYTES)
    ).hexdigest() != actual_worker_sha256:
        raise R2WorkerError("R2 worker source changed during execution")
    return response


def main() -> int:
    """Bounded executable entrypoint; every failure is silent and nonzero."""

    try:
        if len(sys.argv) == 1:
            policy_id = None
        elif len(sys.argv) == 3 and sys.argv[1] == "--transport-policy":
            policy_id = sys.argv[2]
        else:
            return 64
        worker_path = Path(sys.argv[0])
        if not worker_path.is_absolute() or worker_path.resolve() != Path(__file__).resolve():
            return 64
        worker_sha256 = hashlib.sha256(
            _read_regular_file(worker_path, maximum_bytes=_MAX_SOURCE_BYTES)
        ).hexdigest()
        policy = resolve_transport_policy(
            policy_id,
            instrument_id=R2_INSTRUMENT_ID,
            core_sha256=R2_SOURCE_SHA256,
        )
        caps = transport_policy_caps(policy)
        request_bytes = sys.stdin.buffer.read(caps.request_cap + 1)
        if len(request_bytes) > caps.request_cap:
            return 65
        source_path = worker_path.parent.parent / "r2_reference_v3.py"
        response = process_live_request(
            request_bytes,
            source_path=source_path,
            live_execution_authorized=True,
            transport_policy_id=policy_id,
        )
        if hashlib.sha256(
            _read_regular_file(worker_path, maximum_bytes=_MAX_SOURCE_BYTES)
        ).hexdigest() != worker_sha256:
            return 70
        sys.stdout.buffer.write(response)
        sys.stdout.buffer.flush()
        return 0
    except BaseException:
        return 70


__all__ = [
    "ALLOWED_INPUTS",
    "R2_INSTRUMENT_ID",
    "R2_SOURCE_SHA256",
    "R2WorkerError",
    "process_live_request",
    "process_request",
    "run_gated_live_r2",
    "scientific_result_projection",
    "verify_r2_source",
]


if __name__ == "__main__":
    raise SystemExit(main())
