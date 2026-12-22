"""Protocol boundary and gated live foundation for the frozen HP worker.

This module deliberately has no automatic production entry point.
``process_request`` never imports HP and accepts an explicitly injected
callable so that the protocol boundary can be tested without scientific
execution.  The live functions remain behind an exact boolean gate and bind
only three sealed fixtures.  Hashes establish message and oracle consistency
only; they do not establish provenance, trust, or scientific verification.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import importlib
import importlib.util
import os
from pathlib import Path
import stat
import sys
from types import MappingProxyType
from typing import Any


_RUNTIME_DEPENDENCIES_READY = False

if __package__:
    from idt_lab.canonical import (
        CanonicalJSONError,
        canonical_json_bytes,
        parse_json_bytes,
    )
    from idt_lab.hp_core_identity import build_hp_core_manifest
    from idt_lab.subprocess_safety import ProtectedResponse, run_protected_bytes
    from idt_lab.worker_protocol import (
        WorkerResponse,
        WorkerProtocolError,
        build_request,
        build_response,
        parse_request,
        parse_response,
        resolve_transport_policy,
        transport_policy_caps,
    )

    _RUNTIME_DEPENDENCIES_READY = True


HP_INSTRUMENT_ID = "k9-hp-v0.4"
HP_CORE_AGGREGATE_SHA256 = (
    "315b16af81bc9490b520a36b81a6ee8c31c30e15a441ee9024fc1a996540c155"
)
_MAX_WORKER_MESSAGE_BYTES = 65_536
_MAX_WORKER_SOURCE_BYTES = 1_048_576


@dataclass(frozen=True)
class SealedHPOracle:
    """Technical binding for one previously sealed HP test case."""

    case_id: str
    input_sha256: str
    raw_result_sha256: str


SEALED_HP_ORACLES = MappingProxyType(
    {
        "TA-CONSTANT": SealedHPOracle(
            case_id="TA-CONSTANT",
            input_sha256=(
                "a47f1a670d182660d103d053e82f0bfda3e97cff3c6443bfbc6313ba9dae46fb"
            ),
            raw_result_sha256=(
                "6f720a8e04909a06dd0eafa23b940403b1f12ee0d21f6bfc2bdd68930d175e44"
            ),
        ),
        "TA-GROWTH": SealedHPOracle(
            case_id="TA-GROWTH",
            input_sha256=(
                "a2c64a7130dd6a5f8439b44c74fa6057fa6000c1a99d8bab0f97365566ea03b6"
            ),
            raw_result_sha256=(
                "c4b28c25e0823c09a759353a000a0d998457b987880b901f8f149de1a3d11a48"
            ),
        ),
        "TA-P1": SealedHPOracle(
            case_id="TA-P1",
            input_sha256=(
                "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e"
            ),
            raw_result_sha256=(
                "7e552240efdf7bcb46f53c2839d9760b1bc1a47c13e8501291a976a14df86288"
            ),
        ),
    }
)

_FORBIDDEN_RESULT_FIELDS = frozenset(
    {
        "input_binding_ok",
        "laboratory_status",
        "provenance_ok",
        "trusted",
    }
)


class HPWorkerError(ValueError):
    """The stub worker boundary rejected a request or synthetic result."""


def _install_runtime_dependencies() -> None:
    """Import installed-package dependencies after executable preflight."""

    global _RUNTIME_DEPENDENCIES_READY
    global CanonicalJSONError, canonical_json_bytes, parse_json_bytes
    global build_hp_core_manifest
    global ProtectedResponse, run_protected_bytes
    global WorkerResponse, WorkerProtocolError
    global build_request, build_response, parse_request, parse_response
    global resolve_transport_policy, transport_policy_caps

    if _RUNTIME_DEPENDENCIES_READY:
        return
    from idt_lab.canonical import (
        CanonicalJSONError as canonical_error,
        canonical_json_bytes as canonical_bytes,
        parse_json_bytes as parse_bytes,
    )
    from idt_lab.hp_core_identity import build_hp_core_manifest as build_manifest
    from idt_lab.subprocess_safety import (
        ProtectedResponse as protected_response,
        run_protected_bytes as protected_bytes,
    )
    from idt_lab.worker_protocol import (
        WorkerProtocolError as protocol_error,
        WorkerResponse as worker_response,
        build_request as make_request,
        build_response as make_response,
        parse_request as read_request,
        parse_response as read_response,
        resolve_transport_policy as resolve_policy,
        transport_policy_caps as policy_caps,
    )

    CanonicalJSONError = canonical_error
    canonical_json_bytes = canonical_bytes
    parse_json_bytes = parse_bytes
    build_hp_core_manifest = build_manifest
    ProtectedResponse = protected_response
    run_protected_bytes = protected_bytes
    WorkerProtocolError = protocol_error
    WorkerResponse = worker_response
    build_request = make_request
    build_response = make_response
    parse_request = read_request
    parse_response = read_response
    resolve_transport_policy = resolve_policy
    transport_policy_caps = policy_caps
    _RUNTIME_DEPENDENCIES_READY = True


def _read_regular_file_sha256(path: Path) -> str:
    """Hash one bounded regular file without following its final component."""

    candidate = Path(path)
    if not candidate.is_absolute():
        raise HPWorkerError("worker path must be absolute")
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_CLOEXEC"):
        raise HPWorkerError("safe worker identity check is unsupported")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        descriptor = os.open(candidate, flags)
    except OSError as exc:
        raise HPWorkerError("worker path is missing or unsafe") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise HPWorkerError("worker path is not a regular file")
        if metadata.st_size > _MAX_WORKER_SOURCE_BYTES:
            raise HPWorkerError("worker source exceeds identity limit")
        remaining = metadata.st_size + 1
        chunks: list[bytes] = []
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        content = b"".join(chunks)
        if len(content) != metadata.st_size:
            raise HPWorkerError("worker source changed while reading")
        return hashlib.sha256(content).hexdigest()
    except OSError as exc:
        raise HPWorkerError("worker source could not be read") from exc
    finally:
        os.close(descriptor)


def _reject_unverified_bytecode(source_root: Path) -> None:
    """Reject local bytecode before any installed Laboratory module import."""

    package_root = source_root / "idt_lab"
    try:
        for directory, directory_names, file_names in os.walk(
            package_root, followlinks=False
        ):
            directory_names[:] = [
                name
                for name in directory_names
                if not Path(directory, name).is_symlink()
            ]
            if any(name.endswith((".pyc", ".pyo")) for name in file_names):
                raise HPWorkerError("unverified package bytecode is present")
        top_cache = source_root / "__pycache__"
        if top_cache.exists():
            for candidate in top_cache.iterdir():
                if candidate.name.startswith(
                    ("hp_v0_4.", "input_adapter_v0_4.", "zero_chi2_v0_4.")
                ) and candidate.name.endswith((".pyc", ".pyo")):
                    raise HPWorkerError("unverified frozen-core bytecode is present")
    except OSError as exc:
        raise HPWorkerError("bytecode preflight could not be completed") from exc


def _require_sha256(value: str, name: str) -> str:
    if (
        type(value) is not str
        or len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise HPWorkerError(f"{name} must be lowercase SHA-256")
    return value


def _require_live_gate(live_execution_authorized: bool) -> None:
    if type(live_execution_authorized) is not bool or not live_execution_authorized:
        raise HPWorkerError("live HP execution is not authorized")


def _sealed_oracle(case_id: object, input_sha256: str) -> SealedHPOracle:
    if type(case_id) is not str or case_id not in SEALED_HP_ORACLES:
        raise HPWorkerError("case is not in the sealed live HP allowlist")
    oracle = SEALED_HP_ORACLES[case_id]
    if input_sha256 != oracle.input_sha256:
        raise HPWorkerError("canonical input SHA-256 does not match sealed fixture")
    return oracle


def _verify_result_oracle(result: dict[str, Any], oracle: SealedHPOracle) -> None:
    if result.get("case_id") != oracle.case_id:
        raise HPWorkerError("HP result case_id does not match sealed fixture")
    result_bytes = canonical_json_bytes(result)
    if hashlib.sha256(result_bytes).hexdigest() != oracle.raw_result_sha256:
        raise HPWorkerError("HP result does not match sealed raw-result SHA-256")


def _verify_frozen_source_root(source_root: Path) -> None:
    manifest = build_hp_core_manifest(source_root)
    if manifest.aggregate_sha256 != HP_CORE_AGGREGATE_SHA256:
        raise HPWorkerError("frozen HP aggregate identity mismatch")


def _load_frozen_analyze_case(
    source_root: Path,
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """Load HP only after exact source identity and import-origin checks."""

    expected = {
        name: source_root.joinpath(f"{name}.py").resolve()
        for name in ("hp_v0_4", "input_adapter_v0_4", "zero_chi2_v0_4")
    }
    for module_name, expected_path in expected.items():
        if module_name in sys.modules:
            raise HPWorkerError("frozen HP module was loaded before identity checks")
        specification = importlib.util.find_spec(module_name)
        if specification is None or specification.origin is None:
            raise HPWorkerError("frozen HP module is not importable in isolation")
        if Path(specification.origin).resolve() != expected_path:
            raise HPWorkerError("frozen HP import origin mismatch")

    module = importlib.import_module("hp_v0_4")
    for module_name, expected_path in expected.items():
        loaded = sys.modules.get(module_name)
        if loaded is None or Path(getattr(loaded, "__file__", "")).resolve() != expected_path:
            raise HPWorkerError("loaded HP module origin mismatch")
    analyze_case = getattr(module, "analyze_case", None)
    if not callable(analyze_case):
        raise HPWorkerError("frozen HP analyze_case is unavailable")
    _verify_frozen_source_root(source_root)
    return analyze_case


def process_request(
    request_bytes: bytes,
    *,
    actual_core_sha256: str,
    analyze_case: Callable[[dict[str, Any]], dict[str, Any]],
    transport_policy: object | None = None,
) -> bytes:
    """Process one bounded request using an explicitly injected HP stub.

    ``actual_core_sha256`` is supplied by a future, separately authorized core
    identity verifier.  It is compared with the request and echoed in the
    response, but is not interpreted here as proof of trust or provenance.
    """

    try:
        request = parse_request(
            request_bytes,
            expected_instrument_id=HP_INSTRUMENT_ID,
            expected_core_sha256=actual_core_sha256,
            transport_policy=transport_policy,
        )
        projection = parse_json_bytes(request.projection_bytes)
        if type(projection) is not dict:
            raise HPWorkerError("canonical projection must be an exact object")

        result = analyze_case(projection)
        if type(result) is not dict:
            raise HPWorkerError("HP stub result must be an exact object")
        forbidden = _FORBIDDEN_RESULT_FIELDS.intersection(result)
        if forbidden:
            raise HPWorkerError(
                "HP result must not assert Laboratory trust or status fields"
            )

        return build_response(
            result,
            instrument_id=HP_INSTRUMENT_ID,
            input_sha256=request.input_sha256,
            core_sha256=actual_core_sha256,
            transport_policy=transport_policy,
        )
    except HPWorkerError:
        raise
    except WorkerProtocolError as exc:
        raise HPWorkerError("HP worker protocol validation failed") from exc
    except CanonicalJSONError as exc:
        raise HPWorkerError("HP worker projection decoding failed") from exc
    except Exception as exc:
        raise HPWorkerError("HP stub execution failed") from exc


def process_live_request(
    request_bytes: bytes,
    *,
    source_root: Path,
    live_execution_authorized: bool,
    transport_policy_id: str | None = None,
) -> bytes:
    """Execute one sealed request after explicit gate and frozen-core checks.

    This function does not assign Laboratory trust or status.  Its import of
    the scientific core occurs only after every non-computational gate passes.
    """

    _require_live_gate(live_execution_authorized)
    root = Path(source_root)
    _verify_frozen_source_root(root)
    policy = resolve_transport_policy(
        transport_policy_id,
        instrument_id=HP_INSTRUMENT_ID,
        core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    try:
        request = parse_request(
            request_bytes,
            expected_instrument_id=HP_INSTRUMENT_ID,
            expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
            transport_policy=policy,
        )
        projection = parse_json_bytes(request.projection_bytes)
    except (WorkerProtocolError, CanonicalJSONError) as exc:
        raise HPWorkerError("live HP request validation failed") from exc
    if type(projection) is not dict:
        raise HPWorkerError("canonical projection must be an exact object")
    oracle = _sealed_oracle(projection.get("case_id"), request.input_sha256)
    analyze_case = _load_frozen_analyze_case(root)

    def analyze_sealed(case: dict[str, Any]) -> dict[str, Any]:
        result = analyze_case(case)
        if type(result) is not dict:
            raise HPWorkerError("HP result must be an exact object")
        _verify_result_oracle(result, oracle)
        return result

    response = process_request(
        request_bytes,
        actual_core_sha256=HP_CORE_AGGREGATE_SHA256,
        analyze_case=analyze_sealed,
        transport_policy=policy,
    )
    _verify_frozen_source_root(root)
    return response


def run_gated_live_hp(
    projection_bytes: bytes,
    *,
    worker: Path,
    cwd: Path,
    source_root: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
    live_execution_authorized: bool,
    transport_policy_id: str | None = None,
) -> WorkerResponse:
    """Run a separately authorized sealed HP worker via byte-exact transport.

    Timeout values are mandatory caller inputs: this module does not establish
    a production timeout policy.  A successful return remains non-normative.
    """

    _require_live_gate(live_execution_authorized)
    _verify_frozen_source_root(Path(source_root))
    policy = resolve_transport_policy(
        transport_policy_id,
        instrument_id=HP_INSTRUMENT_ID,
        core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    try:
        projection = parse_json_bytes(projection_bytes)
    except CanonicalJSONError as exc:
        raise HPWorkerError("live HP projection decoding failed") from exc
    if type(projection) is not dict:
        raise HPWorkerError("canonical projection must be an exact object")
    input_sha256 = hashlib.sha256(projection_bytes).hexdigest()
    oracle = _sealed_oracle(projection.get("case_id"), input_sha256)
    try:
        request_bytes = build_request(
            projection_bytes,
            instrument_id=HP_INSTRUMENT_ID,
            expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
            transport_policy=policy,
        )
        if policy is None:
            protected: ProtectedResponse = run_protected_bytes(
                worker,
                request_bytes,
                cwd=cwd,
                timeout_seconds=timeout_seconds,
                termination_grace_seconds=termination_grace_seconds,
            )
        else:
            protected = run_protected_bytes(
                worker,
                request_bytes,
                cwd=cwd,
                timeout_seconds=timeout_seconds,
                termination_grace_seconds=termination_grace_seconds,
                transport_policy=policy,
            )
        response = parse_response(
            protected.canonical_bytes,
            expected_instrument_id=HP_INSTRUMENT_ID,
            expected_input_sha256=oracle.input_sha256,
            expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
            transport_policy=policy,
        )
        _verify_result_oracle(response.result, oracle)
        return response
    except WorkerProtocolError as exc:
        raise HPWorkerError("live HP response validation failed") from exc


def run_verified_live_hp(
    projection_bytes: bytes,
    *,
    worker: Path,
    expected_worker_sha256: str,
    cwd: Path,
    source_root: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
    live_execution_authorized: bool,
    transport_policy_id: str | None = None,
) -> WorkerResponse:
    """Bind the exact worker file around the existing protected transport."""

    _require_live_gate(live_execution_authorized)
    expected = _require_sha256(expected_worker_sha256, "expected_worker_sha256")
    worker_path = Path(worker)
    if _read_regular_file_sha256(worker_path) != expected:
        raise HPWorkerError("worker source SHA-256 mismatch")
    response = run_gated_live_hp(
        projection_bytes,
        worker=worker_path,
        cwd=cwd,
        source_root=source_root,
        timeout_seconds=timeout_seconds,
        termination_grace_seconds=termination_grace_seconds,
        live_execution_authorized=True,
        transport_policy_id=transport_policy_id,
    )
    if _read_regular_file_sha256(worker_path) != expected:
        raise HPWorkerError("worker source changed during execution")
    return response


def main() -> int:
    """Bounded installed-package entrypoint; all failures remain silent/nonzero."""

    try:
        if len(sys.argv) == 1:
            policy_id = None
        elif len(sys.argv) == 3 and sys.argv[1] == "--transport-policy":
            policy_id = sys.argv[2]
        else:
            return 64
        worker_path = Path(sys.argv[0])
        if not worker_path.is_absolute():
            return 64
        module_path = Path(__file__)
        if worker_path.resolve() != module_path.resolve():
            return 64
        worker_sha256 = _read_regular_file_sha256(worker_path)
        source_root = worker_path.parent.parent
        _reject_unverified_bytecode(source_root)
        sys.dont_write_bytecode = True
        _install_runtime_dependencies()

        policy = resolve_transport_policy(
            policy_id,
            instrument_id=HP_INSTRUMENT_ID,
            core_sha256=HP_CORE_AGGREGATE_SHA256,
        )
        caps = transport_policy_caps(policy)

        request_bytes = sys.stdin.buffer.read(caps.request_cap + 1)
        if len(request_bytes) > caps.request_cap:
            return 65
        response_bytes = process_live_request(
            request_bytes,
            source_root=source_root,
            live_execution_authorized=True,
            transport_policy_id=policy_id,
        )
        if _read_regular_file_sha256(worker_path) != worker_sha256:
            return 70
        sys.stdout.buffer.write(response_bytes)
        sys.stdout.buffer.flush()
        return 0
    except BaseException:
        return 70


__all__ = [
    "HP_CORE_AGGREGATE_SHA256",
    "HP_INSTRUMENT_ID",
    "HPWorkerError",
    "SEALED_HP_ORACLES",
    "SealedHPOracle",
    "process_live_request",
    "process_request",
    "run_gated_live_hp",
    "run_verified_live_hp",
]


if __name__ == "__main__":
    raise SystemExit(main())
