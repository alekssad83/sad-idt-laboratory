"""Bounded T3 orchestration with certified live execution locked by default.

The public reference route performs one T2 admission and exposes only a
truthful fail-closed result.  The separate public ORDINARY caller binds the
existing private executor to an installed runtime profile and fixed production
resource limits without granting certified authority.  Importing
this module may non-computationally import frozen HP through the existing T2
adapter.  The private stub route exists only for pure module tests: it sends
the same immutable projection through in-process HP and R2 request processors
with injected stubs, then constructs exact comparator evidence.  It does not
call ``hp_v0_4.analyze_case`` or either live entrypoint.  A second pure route
replays the sealed TA-P1 R2 response through an explicitly injected runner.
The corresponding private live boundary wires HP, R2 and the existing
comparator, but remains non-executable until a separately authorized launcher
invokes it.  The boundary atomically consumes one durable guard before HP; R2
cannot run after HP failure.  No public input can authorize that capability.
"""

from __future__ import annotations

from dataclasses import dataclass
import base64
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import errno
import fcntl
from fractions import Fraction
import hashlib
from importlib.resources import files
import math
import os
from pathlib import Path
import platform
import socket
import stat
import sys
import time
from typing import Callable, Mapping

from ._hp_worker import (
    HP_CORE_AGGREGATE_SHA256,
    process_request as process_hp_request,
    run_verified_live_hp,
)
from ._r2_worker import (
    R2_SOURCE_SHA256,
    _contains_forbidden_assertion,
    process_request as process_r2_request,
    run_gated_live_r2,
    scientific_result_projection,
)
from .fixed_fixture_profile_v1 import (
    FIXTURE_SET_SHA256,
    fixed_fixture,
)
from .admitted_case import AdmittedCaseBinding, admit_and_bind_k9_job
from .canonical import canonical_json_bytes, parse_json_bytes
from .comparison import (
    ComparisonInput,
    LaboratoryOutcome,
    MetricEvidence,
    certify_interval,
    compare_evidence,
)
from .contracts import (
    EXIT_NOT_PERFORMED,
    EXIT_OK,
    FORMAT_VERSION,
    TA_P1_HISTORICAL_R2_WORKER_SHA256,
    TA_P1_CASE_ID,
    TA_P1_INPUT_SHA256,
    TA_P1_R2_CORE_SHA256,
    TA_P1_R2_WORKER_SHA256,
    TA_P1_SCIENTIFIC_RESULT_SHA256,
)
from .t4_reporting import (
    INSTRUMENT_RESULTS_SCHEMA,
    ReportingError,
    create_sealed_ordinary_report,
    expected_report_id,
    validate_execution_child_record,
    validate_ordinary_provenance,
    validate_run_meta,
    verify_report_directory,
)
from .subprocess_safety import (
    SafeFailure,
    _bound_transport_trace_sink,
    run_protected_bytes,
)
from .worker_protocol import (
    PROTOCOL_VERSION,
    WorkerProtocolError,
    WorkerProtocolLimitError,
    WorkerResponse,
    build_request,
    parse_response,
)


HP_INSTRUMENT_ID = "k9-hp-v0.4"
R2_INSTRUMENT_ID = "r2-v3"
LIVE_LOCK_DIAGNOSTIC = "LIVE_EXECUTION_NOT_AUTHORIZED"
ORDINARY_DEFAULT_TIMEOUT_SECONDS = 30.0
ORDINARY_MAXIMUM_TIMEOUT_SECONDS = 30.0
ORDINARY_TERMINATION_GRACE_SECONDS = 0.5
ORDINARY_PERF_EVIDENCE_SHA256 = (
    "7d74f397ba87065d1f2f6c756ac0745a1e1e7633a0cc9d08742b1595ca09374a"
)
_ORDINARY_RUNTIME_PROFILE_RELATIVE = Path(
    "share/idt-lab/ordinary-runtime-profile.json"
)
TA_P1_HP_WORKER_SHA256 = (
    "5d3e6ba416bd2a9e6257385c52073d4db0d1ef7689e0c207ce1f1500e251bf3f"
)
FIXED_FIXTURE_R2_WORKER_SHA256 = (
    "2e26df8e4963f240d4cc04c32b5c31d379eb8cf7262d21a6b3763bad41bb4088"
)
FIXED_FIXTURE_PROFILE_SHA256 = (
    "49a3f3c7555742e8132cc5424820549b4316520216b87b3d5b35c2e003500c8e"
)
_METRICS = ("lambda", "A", "chi2_per_dof")
_SEALED_RESOURCE = "instrument_cards/r2-v3-ta-p1-sealed.json"
_SEALED_RELATIVE_WIDTHS = {
    "lambda": "4.86173e-63",
    "A": "1.62568e-63",
    "chi2_per_dof": "1.68504e-61",
}
_FORBIDDEN_REFERENCE_FIELDS = frozenset(
    {
        "ComparisonInput",
        "VERIFIED",
        "input_binding_ok",
        "laboratory_status",
        "provenance_ok",
        "trusted",
        "verified",
    }
)

class T3IntegrationError(ValueError):
    """Pure integration evidence is malformed or internally inconsistent."""


class _GuardAlreadyClaimedError(T3IntegrationError):
    """This invocation lost the atomic one-shot guard claim."""


class _GuardClaimedExecutionError(T3IntegrationError):
    """A failure occurred after this invocation won the atomic guard claim."""

    def __init__(self, failure: Exception) -> None:
        super().__init__(str(failure))
        self.failure = failure


def _is_sha256(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _is_git_sha1(value: object) -> bool:
    return (
        type(value) is str
        and len(value) == 40
        and all(character in "0123456789abcdef" for character in value)
    )


def _bounded_regular_sha256(path: Path, *, maximum_bytes: int = 1_048_576) -> str:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    except OSError as exc:
        raise T3IntegrationError("synthetic worker path is missing or unsafe") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > maximum_bytes:
            raise T3IntegrationError("synthetic worker source is unsafe")
        digest = hashlib.sha256()
        remaining = metadata.st_size
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            digest.update(chunk)
            remaining -= len(chunk)
        if remaining:
            raise T3IntegrationError("synthetic worker source changed while reading")
        return digest.hexdigest()
    finally:
        os.close(descriptor)


@dataclass(frozen=True)
class _OneShotReferenceCapability:
    """Inactive envelope for a future separately authorized trusted launcher.

    The authority record identifies *who approved* the run. The remaining
    fields bind *what may run* and where its CREATE_ONLY guard/evidence would
    live. Constructing this value does not grant authority and cannot consume
    a run. Only the private trusted-launcher seam can pass it to the live
    boundary, which performs the authoritative one-shot claim; public input,
    CLI arguments and environment variables cannot do so.
    """

    authority_record_path: Path
    authority_record_sha256: str
    decision_id: str
    decision_path: Path
    decision_sha256: str
    approved_by: str
    run_id: str
    run_root: Path
    baseline_git_head: str
    installed_package_sha256: str
    input_sha256: str
    hp_core_sha256: str
    hp_worker_sha256: str
    core_sha256: str
    worker_sha256: str
    sealed_result_sha256: str | None
    hp_worker_path: Path
    hp_source_root: Path
    worker_path: Path
    cwd: Path
    evidence_directory: Path
    guard_path: Path
    result_path: Path
    outcome_path: Path
    timeout_seconds: float
    termination_grace_seconds: float
    execution_class: str = "LIVE_QUALIFIED_HP_R2_T3"
    approval_path: Path | None = None
    approval_sha256: str | None = None
    case_id: str = TA_P1_CASE_ID
    job_bytes_sha256: str | None = None
    fixture_set_sha256: str | None = None
    fixture_profile_sha256: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "authority_record_sha256",
            "decision_sha256",
            "installed_package_sha256",
            "input_sha256",
            "hp_core_sha256",
            "hp_worker_sha256",
            "core_sha256",
            "worker_sha256",
        ):
            if not _is_sha256(getattr(self, name)):
                raise TypeError(f"{name} must be a lowercase SHA-256")
        for name in (
            "sealed_result_sha256", "job_bytes_sha256",
            "fixture_set_sha256", "fixture_profile_sha256",
        ):
            value = getattr(self, name)
            if value is not None and not _is_sha256(value):
                raise TypeError(f"{name} must be a lowercase SHA-256 or null")
        if type(self.case_id) is not str or not self.case_id:
            raise TypeError("case_id must be a nonempty string")
        if self.approval_sha256 is not None and not _is_sha256(
            self.approval_sha256
        ):
            raise TypeError("approval_sha256 must be a lowercase SHA-256")
        if self.approval_path is not None and (
            not isinstance(self.approval_path, Path)
            or not self.approval_path.is_absolute()
        ):
            raise TypeError("approval_path must be an absolute Path")
        if not _is_git_sha1(self.baseline_git_head):
            raise TypeError("baseline_git_head must be a lowercase Git SHA-1")
        for name in ("approved_by", "decision_id", "run_id"):
            value = getattr(self, name)
            if type(value) is not str or not value or len(value) > 256:
                raise TypeError(f"{name} must be a bounded nonempty string")
        if self.execution_class != "LIVE_QUALIFIED_HP_R2_T3":
            raise ValueError("live capability execution_class is invalid")
        for name in (
            "authority_record_path",
            "decision_path",
            "hp_worker_path",
            "hp_source_root",
            "worker_path",
            "cwd",
            "run_root",
            "evidence_directory",
            "guard_path",
            "result_path",
            "outcome_path",
        ):
            value = getattr(self, name)
            if not isinstance(value, Path) or not value.is_absolute():
                raise TypeError(f"{name} must be an absolute Path")
        if self.run_root.name != self.run_id:
            raise ValueError("run_root name must equal run_id")
        expected_paths = {
            "authority_record_path": self.run_root / "AUTHORITY_RECORD.json",
            "evidence_directory": self.run_root / "EVIDENCE",
            "guard_path": self.run_root / "EVIDENCE" / "RUN_GUARD.json",
            "result_path": self.run_root / "EVIDENCE" / "RESULT.json",
            "outcome_path": self.run_root / "EVIDENCE" / "OUTCOME.json",
        }
        for name, expected in expected_paths.items():
            if getattr(self, name) != expected:
                raise ValueError(f"{name} does not match the fixed run layout")
        if len({self.guard_path, self.result_path, self.outcome_path}) != 3:
            raise ValueError("durable paths must be distinct")
        if (
            type(self.timeout_seconds) not in {int, float}
            or not math.isfinite(self.timeout_seconds)
            or self.timeout_seconds <= 0
            or type(self.termination_grace_seconds) not in {int, float}
            or not math.isfinite(self.termination_grace_seconds)
            or self.termination_grace_seconds < 0
        ):
            raise ValueError("live R2 limits must be finite explicit inputs")


@dataclass(frozen=True)
class _SyntheticReferenceContext:
    """Explicit non-live identity for bounded fake-worker product tests."""

    authority_record_sha256: str
    decision_id: str
    decision_sha256: str
    run_id: str
    baseline_git_head: str
    installed_package_sha256: str
    hp_core_sha256: str
    hp_worker_sha256: str
    core_sha256: str
    worker_sha256: str
    execution_class: str = "SYNTHETIC_T4_FAKE_WORKERS"

    def __post_init__(self) -> None:
        for name in (
            "authority_record_sha256", "decision_sha256",
            "installed_package_sha256", "hp_core_sha256",
            "hp_worker_sha256", "core_sha256", "worker_sha256",
        ):
            if not _is_sha256(getattr(self, name)):
                raise TypeError(f"{name} must be a lowercase SHA-256")
        if not _is_git_sha1(self.baseline_git_head):
            raise TypeError("baseline_git_head must be a lowercase Git SHA-1")
        for name in ("decision_id", "run_id"):
            value = getattr(self, name)
            if type(value) is not str or not value or len(value) > 256:
                raise TypeError(f"{name} must be a bounded nonempty string")
        if self.execution_class != "SYNTHETIC_T4_FAKE_WORKERS":
            raise ValueError("synthetic context execution_class is invalid")


# There is deliberately no module-global authorization token or activation
# state.  A future run-specific launcher must execute in a dedicated isolated
# process, validate independently pinned authority, and call the private live
# boundary below.  That boundary performs the single durable O_EXCL claim
# immediately before transport.  Python code already executing in that same
# process is inside the trust boundary; this module makes no claim of resisting
# arbitrary hostile same-process code.


@dataclass(frozen=True)
class _ReferenceRunnerOutput:
    """Test-only parent observation returned by an injected finite runner."""

    response_bytes: bytes
    worker_sha256: str

    def __post_init__(self) -> None:
        if type(self.response_bytes) is not bytes:
            raise TypeError("response_bytes must be exact bytes")
        if type(self.worker_sha256) is not str:
            raise TypeError("worker_sha256 must be an exact string")


@dataclass(frozen=True)
class _TrustedParentState:
    """Test-only simulation of independently established parent gates.

    This object is never populated from a job and is not accepted by the CLI.
    It deliberately has no ADD-1 or status-only switches.
    """

    provenance_ok: bool
    input_binding_ok: bool

    def __post_init__(self) -> None:
        if type(self.provenance_ok) is not bool:
            raise TypeError("provenance_ok must be an exact boolean")
        if type(self.input_binding_ok) is not bool:
            raise TypeError("input_binding_ok must be an exact boolean")


@dataclass(frozen=True)
class _OrdinaryTerminalEvidence:
    """Already-observed non-scientific terminal facts for pure projection."""

    binding_ok: bool = False
    pins_ok: bool = False
    all_required_intervals_valid: bool = False
    process_group_terminal: bool = False
    cleanup: str = "NOT_CONFIRMED"

    def __post_init__(self) -> None:
        for name in (
            "binding_ok", "pins_ok", "all_required_intervals_valid",
            "process_group_terminal",
        ):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be an exact boolean")
        if self.cleanup not in {"CONFIRMED", "NOT_CONFIRMED"}:
            raise TypeError("cleanup must be a supported terminal state")


@dataclass(frozen=True)
class _OrdinaryRequestPreflight:
    """Prebuilt ordinary requests or one non-executable failure result."""

    hp_request: bytes | None
    r2_request: bytes | None
    failure: dict[str, object] | None


def _preflight_inactive_ordinary_requests(
    projection: bytes,
) -> _OrdinaryRequestPreflight:
    """Serialize both ordinary requests before any worker can be invoked."""

    try:
        hp_request = build_request(
            projection,
            instrument_id=HP_INSTRUMENT_ID,
            expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
        )
        r2_request = build_request(
            projection,
            instrument_id=R2_INSTRUMENT_ID,
            expected_core_sha256=R2_SOURCE_SHA256,
        )
    except WorkerProtocolError as exc:
        resource_limit = isinstance(exc, WorkerProtocolLimitError)
        return _OrdinaryRequestPreflight(
            hp_request=None,
            r2_request=None,
            failure={
                "status": (
                    "RESOURCE_LIMIT_EXCEEDED"
                    if resource_limit
                    else "INSTRUMENT_ERROR"
                ),
                "exit_code": EXIT_NOT_PERFORMED,
                "diagnostic": (
                    "ORDINARY_REQUEST_SIZE_LIMIT"
                    if resource_limit
                    else "ORDINARY_REQUEST_PREFLIGHT_FAILED"
                ),
                "verified": False,
                "add1_closed": False,
                "r2_normative_status": "NON_NORMATIVE",
            },
        )
    return _OrdinaryRequestPreflight(
        hp_request=hp_request,
        r2_request=r2_request,
        failure=None,
    )


def _locked_result(command: str, binding: AdmittedCaseBinding) -> dict[str, object]:
    return {
        "add1_closed": False,
        "case_id": binding.case_id,
        "command": command,
        "diagnostic": LIVE_LOCK_DIAGNOSTIC,
        "exit_code": EXIT_NOT_PERFORMED,
        "format_version": FORMAT_VERSION,
        "hp_execution_status": "NOT_AUTHORIZED",
        "input_sha256": binding.canonical_admitted_case_sha256,
        "r2_execution_status": "NOT_AUTHORIZED",
        "r2_normative_status": "NON_NORMATIVE",
        "status": "REFERENCE_UNAVAILABLE",
        "status_only_accepted": False,
        "verified": False,
    }


def orchestrate_job(command: str, job: dict[str, object]) -> dict[str, object]:
    """Admit exactly once and return the public fail-closed live lock."""

    if command not in {"run", "reference"}:
        raise T3IntegrationError("unsupported T3 product command")
    binding = admit_and_bind_k9_job(job)
    return _locked_result(command, binding)


def _sealed_reference_bytes() -> bytes:
    data = files("idt_lab").joinpath(_SEALED_RESOURCE).read_bytes()
    if hashlib.sha256(data).hexdigest() != TA_P1_SCIENTIFIC_RESULT_SHA256:
        raise T3IntegrationError("sealed R2 resource SHA-256 mismatch")
    try:
        value = parse_json_bytes(data)
    except Exception as exc:
        raise T3IntegrationError("sealed R2 resource is invalid JSON") from exc
    if type(value) is not dict or canonical_json_bytes(value) != data:
        raise T3IntegrationError("sealed R2 resource is not canonical JSON")
    if value.get("case_id") != TA_P1_CASE_ID or value.get("status") != "OK":
        raise T3IntegrationError("sealed R2 resource identity mismatch")
    for metric, expected_width in _SEALED_RELATIVE_WIDTHS.items():
        interval = value.get(metric)
        if type(interval) is not dict or interval.get("rel_width") != expected_width:
            raise T3IntegrationError("sealed R2 interval width mismatch")
        if (
            type(interval.get("lo_exact")) is not str
            or type(interval.get("hi_exact")) is not str
        ):
            raise T3IntegrationError("sealed R2 exact interval is missing")
    return data


def _require_ta_p1_binding(binding: AdmittedCaseBinding) -> None:
    if binding.case_id != TA_P1_CASE_ID:
        raise T3IntegrationError("reference case is not sealed TA-P1")
    if binding.canonical_admitted_case_sha256 != TA_P1_INPUT_SHA256:
        raise T3IntegrationError("reference input SHA-256 mismatch")


def _contains_forbidden_reference_claim(value: object) -> bool:
    if type(value) is dict:
        if _FORBIDDEN_REFERENCE_FIELDS.intersection(value):
            return True
        return any(
            _contains_forbidden_reference_claim(item) for item in value.values()
        )
    if type(value) is list:
        return any(_contains_forbidden_reference_claim(item) for item in value)
    return False


def _validate_reference_response(
    binding: AdmittedCaseBinding,
    response: WorkerResponse,
    *,
    observed_worker_sha256: str,
    expected_worker_sha256: str = TA_P1_R2_WORKER_SHA256,
    fixed_fixture_mode: bool = False,
) -> dict[str, object]:
    if type(response) is not WorkerResponse:
        raise T3IntegrationError("R2 runner returned an invalid response type")
    if response.protocol_version != PROTOCOL_VERSION:
        raise T3IntegrationError("R2 protocol version mismatch")
    if response.instrument_id != R2_INSTRUMENT_ID:
        raise T3IntegrationError("R2 instrument identity mismatch")
    if response.input_sha256 != binding.canonical_admitted_case_sha256:
        raise T3IntegrationError("R2 response input SHA-256 mismatch")
    if response.core_sha256 != TA_P1_R2_CORE_SHA256:
        raise T3IntegrationError("R2 response core SHA-256 mismatch")
    if observed_worker_sha256 != expected_worker_sha256:
        raise T3IntegrationError("R2 worker SHA-256 mismatch")
    if _contains_forbidden_reference_claim(response.result):
        raise T3IntegrationError("R2 response asserts forbidden Laboratory status")
    if response.result.get("evidence_classification") != "HISTORICAL_NON_NORMATIVE":
        raise T3IntegrationError("R2 evidence classification mismatch")
    if fixed_fixture_mode:
        scientific = response.result.get("scientific_result")
        raw = response.result.get("raw_r2_result")
        claimed = response.result.get("scientific_result_sha256")
        if type(scientific) is not dict or type(raw) is not dict:
            raise T3IntegrationError("R2 fixed-fixture evidence is incomplete")
        scientific_bytes = canonical_json_bytes(scientific)
        if hashlib.sha256(scientific_bytes).hexdigest() != claimed:
            raise T3IntegrationError("R2 fixed-fixture scientific SHA-256 mismatch")
        if (
            scientific.get("case_id") != binding.case_id
            or raw.get("case_id") != binding.case_id
            or scientific.get("status") != "OUT_OF_DECAY_DOMAIN"
            or raw.get("status") != "OUT_OF_DECAY_DOMAIN"
            or scientific_result_projection(raw) != scientific
        ):
            raise T3IntegrationError("R2 fixed-fixture identity/status mismatch")
        return scientific
    if (
        response.result.get("scientific_result_sha256")
        != TA_P1_SCIENTIFIC_RESULT_SHA256
    ):
        raise T3IntegrationError("R2 scientific result SHA-256 claim mismatch")
    scientific = response.result.get("scientific_result")
    if type(scientific) is not dict:
        raise T3IntegrationError("R2 scientific result is missing")
    scientific_bytes = canonical_json_bytes(scientific)
    if (
        hashlib.sha256(scientific_bytes).hexdigest()
        != TA_P1_SCIENTIFIC_RESULT_SHA256
    ):
        raise T3IntegrationError("R2 scientific result SHA-256 mismatch")
    if scientific_bytes != _sealed_reference_bytes():
        raise T3IntegrationError("R2 result differs from sealed TA-P1 evidence")
    return scientific


def _reference_product_result(
    binding: AdmittedCaseBinding, scientific_result: dict[str, object]
) -> dict[str, object]:
    return {
        "add1_closed": False,
        "case_id": binding.case_id,
        "command": "reference",
        "execution_mode": "INJECTED_STUB_ONLY",
        "exit_code": EXIT_OK,
        "format_version": FORMAT_VERSION,
        "input_sha256": binding.canonical_admitted_case_sha256,
        "r2_core_sha256": TA_P1_R2_CORE_SHA256,
        "r2_execution_status": "SEALED_RESPONSE_REPRODUCED_WITH_STUB",
        "r2_normative_status": "NON_NORMATIVE",
        "r2_worker_sha256": TA_P1_R2_WORKER_SHA256,
        "sealed_source_historical_worker_sha256": (
            TA_P1_HISTORICAL_R2_WORKER_SHA256
        ),
        "scientific_result": scientific_result,
        "scientific_result_sha256": TA_P1_SCIENTIFIC_RESULT_SHA256,
        "status": "SEALED_REFERENCE_REPRODUCED",
        "status_only_accepted": False,
        "verified": False,
    }


def _execute_reference_with_runner(
    job: dict[str, object],
    *,
    runner: Callable[[bytes], _ReferenceRunnerOutput],
) -> dict[str, object]:
    """Exercise TA-P1 orchestration with one explicit non-scientific runner."""

    if not callable(runner):
        raise T3IntegrationError("reference runner must be callable")
    binding = admit_and_bind_k9_job(job)
    _require_ta_p1_binding(binding)
    try:
        output = runner(binding.canonical_projection_bytes)
        if type(output) is not _ReferenceRunnerOutput:
            raise T3IntegrationError("reference runner output is invalid")
        response = parse_response(
            output.response_bytes,
            expected_instrument_id=R2_INSTRUMENT_ID,
            expected_input_sha256=binding.canonical_admitted_case_sha256,
            expected_core_sha256=TA_P1_R2_CORE_SHA256,
        )
        scientific = _validate_reference_response(
            binding,
            response,
            observed_worker_sha256=output.worker_sha256,
        )
    except T3IntegrationError:
        raise
    except Exception as exc:
        raise T3IntegrationError("reference runner failed closed") from exc
    return _reference_product_result(binding, scientific)


def _execute_live_reference(
    job: dict[str, object],
    *,
    authorization: _OneShotReferenceCapability | None,
    hp_worker: Path,
    hp_source_root: Path,
    worker: Path,
    cwd: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
    trace_sink: Callable[[dict[str, object]], None] | None = None,
) -> dict[str, object]:
    """Claim once, then execute pinned HP, R2 and the existing comparator."""

    if type(authorization) is not _OneShotReferenceCapability:
        raise T3IntegrationError("live HP/R2 reference execution is not authorized")
    _require_live_capability_bindings(
        authorization,
        hp_worker=hp_worker,
        hp_source_root=hp_source_root,
        worker=worker,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        termination_grace_seconds=termination_grace_seconds,
    )
    binding = admit_and_bind_k9_job(job)
    fixed_mode = authorization.fixture_set_sha256 is not None
    if fixed_mode:
        if authorization.job_bytes_sha256 is None:
            raise T3IntegrationError("fixed-fixture canonical job binding is missing")
        canonical_job_sha256 = hashlib.sha256(canonical_json_bytes(job)).hexdigest()
        try:
            fixed_fixture(
                case_id=binding.case_id,
                canonical_sha256=binding.canonical_admitted_case_sha256,
                raw_sha256=canonical_job_sha256,
            )
        except ValueError as exc:
            raise T3IntegrationError("fixed-fixture binding mismatch") from exc
        if canonical_job_sha256 != authorization.job_bytes_sha256:
            raise T3IntegrationError("fixed-fixture job SHA-256 mismatch")
    else:
        _require_ta_p1_binding(binding)
    if (
        hashlib.sha256(binding.canonical_projection_bytes).hexdigest()
        != authorization.input_sha256
    ):
        raise T3IntegrationError("live capability canonical input mismatch")
    _consume_durable_one_shot_guard(authorization)
    try:
        def child_trace(role: str) -> Callable[[dict[str, object]], None] | None:
            if trace_sink is None:
                return None

            def receive(record: dict[str, object]) -> None:
                trace_sink(
                    {
                        "record_schema": "idt-lab-execution-child-1",
                        "role": role,
                        **record,
                    }
                )

            return receive

        with _bound_transport_trace_sink(child_trace("HP")):
            hp_response = run_verified_live_hp(
                binding.canonical_projection_bytes,
                worker=hp_worker,
                expected_worker_sha256=TA_P1_HP_WORKER_SHA256,
                cwd=cwd,
                source_root=hp_source_root,
                timeout_seconds=float(timeout_seconds),
                termination_grace_seconds=float(termination_grace_seconds),
                live_execution_authorized=True,
            )
        hp_result = _validate_hp_response(
            binding,
            hp_response,
            observed_worker_sha256=authorization.hp_worker_sha256,
            expected_worker_sha256=authorization.hp_worker_sha256,
        )
        with _bound_transport_trace_sink(child_trace("R2")):
            r2_response = run_gated_live_r2(
                binding.canonical_projection_bytes,
                worker=worker,
                expected_worker_sha256=authorization.worker_sha256,
                cwd=cwd,
                timeout_seconds=float(timeout_seconds),
                termination_grace_seconds=float(termination_grace_seconds),
                live_execution_authorized=True,
            )
        scientific = _validate_reference_response(
            binding,
            r2_response,
            observed_worker_sha256=authorization.worker_sha256,
            expected_worker_sha256=authorization.worker_sha256,
            fixed_fixture_mode=fixed_mode,
        )
        hp_projection = _hp_comparison_projection(hp_result)
        r2_projection = _r2_comparison_projection(scientific)
        evidence = _comparison_input(
            binding,
            hp_projection,
            r2_projection,
            _TrustedParentState(True, True),
        )
        outcome = compare_evidence(evidence)
        return _combined_result(
            binding,
            hp_result,
            r2_response.result,
            outcome,
            execution_mode="SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3",
            hp_execution_status="LIVE_RESPONSE_VALIDATED",
            r2_execution_status="LIVE_RESPONSE_VALIDATED",
            evidence=evidence,
            authorization=authorization,
            r2_projection=r2_projection,
            canonical_job_sha256=hashlib.sha256(
                canonical_json_bytes(job)
            ).hexdigest(),
        )
    except Exception as exc:
        raise _GuardClaimedExecutionError(exc) from exc


def _execute_synthetic_reference_pair(
    job: dict[str, object],
    *,
    context: _SyntheticReferenceContext,
    hp_worker: Path,
    worker: Path,
    cwd: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
    trace_sink: Callable[[dict[str, object]], None] | None = None,
) -> dict[str, object]:
    """Run bounded fake workers without entering or weakening the live boundary."""

    if type(context) is not _SyntheticReferenceContext:
        raise T3IntegrationError("synthetic execution context is invalid")
    if (
        context.hp_core_sha256 != HP_CORE_AGGREGATE_SHA256
        or context.core_sha256 != R2_SOURCE_SHA256
        or _bounded_regular_sha256(hp_worker) != context.hp_worker_sha256
        or _bounded_regular_sha256(worker) != context.worker_sha256
    ):
        raise T3IntegrationError("synthetic worker identity mismatch")
    if (
        type(timeout_seconds) not in {int, float}
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
        or type(termination_grace_seconds) not in {int, float}
        or not math.isfinite(termination_grace_seconds)
        or termination_grace_seconds < 0
    ):
        raise T3IntegrationError("synthetic resource limits are invalid")
    binding = admit_and_bind_k9_job(job)
    _require_ta_p1_binding(binding)

    def child_trace(role: str) -> Callable[[dict[str, object]], None] | None:
        if trace_sink is None:
            return None

        def receive(record: dict[str, object]) -> None:
            trace_sink(
                {"record_schema": "idt-lab-execution-child-1", "role": role, **record}
            )

        return receive

    hp_request = build_request(
        binding.canonical_projection_bytes,
        instrument_id=HP_INSTRUMENT_ID,
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    hp_response = parse_response(
        run_protected_bytes(
            hp_worker,
            hp_request,
            cwd=cwd,
            timeout_seconds=float(timeout_seconds),
            termination_grace_seconds=float(termination_grace_seconds),
            trace_sink=child_trace("HP"),
        ).canonical_bytes,
        expected_instrument_id=HP_INSTRUMENT_ID,
        expected_input_sha256=binding.canonical_admitted_case_sha256,
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    hp_result = _validate_hp_response(
        binding,
        hp_response,
        observed_worker_sha256=context.hp_worker_sha256,
        expected_worker_sha256=context.hp_worker_sha256,
    )

    r2_request = build_request(
        binding.canonical_projection_bytes,
        instrument_id=R2_INSTRUMENT_ID,
        expected_core_sha256=R2_SOURCE_SHA256,
    )
    r2_response = parse_response(
        run_protected_bytes(
            worker,
            r2_request,
            cwd=cwd,
            timeout_seconds=float(timeout_seconds),
            termination_grace_seconds=float(termination_grace_seconds),
            trace_sink=child_trace("R2"),
        ).canonical_bytes,
        expected_instrument_id=R2_INSTRUMENT_ID,
        expected_input_sha256=binding.canonical_admitted_case_sha256,
        expected_core_sha256=R2_SOURCE_SHA256,
    )
    scientific = _validate_reference_response(
        binding,
        r2_response,
        observed_worker_sha256=context.worker_sha256,
        expected_worker_sha256=context.worker_sha256,
    )
    hp_projection = _hp_comparison_projection(hp_result)
    r2_projection = _r2_comparison_projection(scientific)
    evidence = _comparison_input(
        binding, hp_projection, r2_projection, _TrustedParentState(True, True)
    )
    outcome = compare_evidence(evidence)
    return _combined_result(
        binding,
        hp_result,
        r2_response.result,
        outcome,
        execution_mode="SYNTHETIC_T4_FAKE_WORKERS",
        hp_execution_status="SYNTHETIC_RESPONSE_VALIDATED",
        r2_execution_status="SYNTHETIC_RESPONSE_VALIDATED",
        evidence=evidence,
        authorization=context,
        r2_projection=r2_projection,
        canonical_job_sha256=hashlib.sha256(canonical_json_bytes(job)).hexdigest(),
    )


def _require_live_capability_bindings(
    capability: _OneShotReferenceCapability,
    *,
    hp_worker: Path,
    hp_source_root: Path,
    worker: Path,
    cwd: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
) -> None:
    expected = {
        "hp_core_sha256": HP_CORE_AGGREGATE_SHA256,
        "core_sha256": TA_P1_R2_CORE_SHA256,
        "execution_class": "LIVE_QUALIFIED_HP_R2_T3",
        "hp_worker_sha256": TA_P1_HP_WORKER_SHA256,
    }
    if capability.fixture_set_sha256 is None:
        expected.update({
            "case_id": TA_P1_CASE_ID,
            "input_sha256": TA_P1_INPUT_SHA256,
            "sealed_result_sha256": TA_P1_SCIENTIFIC_RESULT_SHA256,
            "worker_sha256": TA_P1_R2_WORKER_SHA256,
        })
    else:
        if (
            capability.fixture_set_sha256 != FIXTURE_SET_SHA256
            or capability.fixture_profile_sha256 != FIXED_FIXTURE_PROFILE_SHA256
            or capability.job_bytes_sha256 is None
            or capability.sealed_result_sha256 is not None
            or capability.worker_sha256 != FIXED_FIXTURE_R2_WORKER_SHA256
        ):
            raise T3IntegrationError("fixed-fixture capability identity mismatch")
        try:
            record = fixed_fixture(
                case_id=capability.case_id,
                canonical_sha256=capability.input_sha256,
                raw_sha256=capability.job_bytes_sha256,
            )
        except ValueError as exc:
            raise T3IntegrationError("fixed-fixture capability binding mismatch") from exc
        if record.status != "FROZEN_INPUT_NO_RUN_GRANT":
            raise T3IntegrationError("fixed fixture is not eligible for a new grant")
        if (
            capability.timeout_seconds != 30
            or capability.termination_grace_seconds != 0.5
        ):
            raise T3IntegrationError("fixed-fixture capability time bounds mismatch")
    for name, value in expected.items():
        if getattr(capability, name) != value:
            raise T3IntegrationError(f"live capability {name} mismatch")
    if (
        hp_worker != capability.hp_worker_path
        or hp_source_root != capability.hp_source_root
        or worker != capability.worker_path
        or cwd != capability.cwd
    ):
        raise T3IntegrationError("live capability execution path mismatch")
    if (
        type(timeout_seconds) not in {int, float}
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
        or type(termination_grace_seconds) not in {int, float}
        or not math.isfinite(termination_grace_seconds)
        or termination_grace_seconds < 0
    ):
        raise T3IntegrationError("live capability resource limits are invalid")
    if (
        timeout_seconds != capability.timeout_seconds
        or termination_grace_seconds != capability.termination_grace_seconds
    ):
        raise T3IntegrationError("live capability resource limit mismatch")


def _open_directory_without_symlinks(path: Path) -> int:
    """Open one absolute directory component-by-component without following links."""

    required = ("O_CLOEXEC", "O_DIRECTORY", "O_NOFOLLOW")
    if any(not hasattr(os, name) for name in required):
        raise T3IntegrationError("durable no-symlink directory traversal unsupported")
    candidate = Path(path)
    if not candidate.is_absolute() or ".." in candidate.parts:
        raise T3IntegrationError("durable evidence directory path is unsafe")
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        descriptor = os.open("/", flags)
    except OSError as exc:
        raise T3IntegrationError("durable root directory could not be opened") from exc
    try:
        root_metadata = os.fstat(descriptor)
        if (
            not stat.S_ISDIR(root_metadata.st_mode)
            or root_metadata.st_uid not in {0, os.geteuid()}
            or root_metadata.st_mode & 0o022
        ):
            raise T3IntegrationError("durable path component permissions are unsafe")
        for component in candidate.parts[1:]:
            if not component or component in {".", ".."}:
                raise T3IntegrationError("durable evidence directory path is unsafe")
            try:
                child = os.open(component, flags, dir_fd=descriptor)
            except OSError as exc:
                raise T3IntegrationError(
                    "durable evidence directory is missing or unsafe"
                ) from exc
            os.close(descriptor)
            descriptor = child
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISDIR(metadata.st_mode)
                or metadata.st_uid not in {0, os.geteuid()}
                or metadata.st_mode & 0o022
            ):
                raise T3IntegrationError(
                    "durable path component permissions are unsafe"
                )
        metadata = os.fstat(descriptor)
        if metadata.st_uid != os.geteuid():
            raise T3IntegrationError("durable final directory ownership mismatch")
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _guard_record(capability: _OneShotReferenceCapability) -> bytes:
    record: dict[str, object] = {
            "authority_record_sha256": capability.authority_record_sha256,
            "approval_sha256": capability.approval_sha256,
            "baseline_git_head": capability.baseline_git_head,
            "case_id": capability.case_id,
            "core_sha256": capability.core_sha256,
            "decision_id": capability.decision_id,
            "decision_sha256": capability.decision_sha256,
            "input_sha256": capability.input_sha256,
            "hp_core_sha256": capability.hp_core_sha256,
            "hp_worker_sha256": capability.hp_worker_sha256,
            "installed_package_sha256": capability.installed_package_sha256,
            "outcome_path": str(capability.outcome_path),
            "result_path": str(capability.result_path),
            "run_id": capability.run_id,
            "run_root": str(capability.run_root),
            "schema": (
                "idt-lab-fixed-fixture-consumed-guard-1"
                if capability.fixture_set_sha256 is not None
                else "idt-t3-ta-p1-consumed-guard-1"
            ),
            "state": "CONSUMED_BEFORE_EXECUTION",
            "worker_sha256": capability.worker_sha256,
        }
    if capability.fixture_set_sha256 is None:
        record["sealed_result_sha256"] = capability.sealed_result_sha256
    else:
        record["fixture_profile_sha256"] = capability.fixture_profile_sha256
        record["fixture_set_sha256"] = capability.fixture_set_sha256
        record["job_bytes_sha256"] = capability.job_bytes_sha256
    return canonical_json_bytes(record)


def _sync_regular_file(descriptor: int) -> None:
    """Request the strongest supported flush; hardware still defines limits."""

    try:
        os.fsync(descriptor)
        if sys.platform == "darwin":
            operation = getattr(fcntl, "F_FULLFSYNC", None)
            if operation is None:
                raise T3IntegrationError("Darwin F_FULLFSYNC is unavailable")
            fcntl.fcntl(descriptor, operation)
    except T3IntegrationError:
        raise
    except OSError as exc:
        raise T3IntegrationError("durable full file sync failed") from exc


def _consume_durable_one_shot_guard(
    capability: _OneShotReferenceCapability,
) -> None:
    """Atomically and durably consume exactly one approved execution attempt."""

    if capability.guard_path.parent != capability.evidence_directory:
        raise T3IntegrationError("durable guard path escapes evidence directory")
    required = ("O_CLOEXEC", "O_NOFOLLOW")
    if any(not hasattr(os, name) for name in required):
        raise T3IntegrationError("durable one-shot guard flags unsupported")
    directory = _open_directory_without_symlinks(capability.evidence_directory)
    descriptor: int | None = None
    claimed = False
    payload = _guard_record(capability)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW
        try:
            descriptor = os.open(
                capability.guard_path.name,
                flags,
                0o600,
                dir_fd=directory,
            )
        except OSError as exc:
            if exc.errno == errno.EEXIST:
                raise _GuardAlreadyClaimedError(
                    "durable one-shot guard already exists"
                ) from exc
            raise T3IntegrationError(
                "durable one-shot guard cannot be created"
            ) from exc
        claimed = True
        try:
            view = memoryview(payload)
            while view:
                written = os.write(descriptor, view)
                if written <= 0:
                    raise OSError("short guard write")
                view = view[written:]
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_nlink != 1
                or metadata.st_uid != os.geteuid()
            ):
                raise T3IntegrationError("durable one-shot guard identity mismatch")
            _sync_regular_file(descriptor)
        except OSError as exc:
            raise T3IntegrationError("durable one-shot guard write failed") from exc
        finally:
            os.close(descriptor)
            descriptor = None
        try:
            os.fsync(directory)
        except OSError as exc:
            raise T3IntegrationError("durable one-shot guard directory fsync failed") from exc
        try:
            read_descriptor = os.open(
                capability.guard_path.name,
                os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW,
                dir_fd=directory,
            )
            try:
                chunks: list[bytes] = []
                while True:
                    chunk = os.read(read_descriptor, 65_536)
                    if not chunk:
                        break
                    chunks.append(chunk)
            finally:
                os.close(read_descriptor)
        except OSError as exc:
            raise T3IntegrationError("durable one-shot guard read-back failed") from exc
        if b"".join(chunks) != payload:
            raise T3IntegrationError("durable one-shot guard read-back mismatch")
    except Exception as exc:
        if claimed:
            raise _GuardClaimedExecutionError(exc) from exc
        raise
    finally:
        if descriptor is not None:
            os.close(descriptor)
        os.close(directory)


def _require_durable_guard_consumed(
    capability: _OneShotReferenceCapability,
) -> None:
    """Require the exact immutable guard before any transport invocation."""

    directory = _open_directory_without_symlinks(capability.evidence_directory)
    try:
        try:
            descriptor = os.open(
                capability.guard_path.name,
                os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW,
                dir_fd=directory,
            )
        except OSError as exc:
            raise T3IntegrationError("durable one-shot guard is missing") from exc
        try:
            metadata = os.fstat(descriptor)
            if (
                not stat.S_ISREG(metadata.st_mode)
                or metadata.st_nlink != 1
                or metadata.st_uid != os.geteuid()
                or stat.S_IMODE(metadata.st_mode) != 0o600
            ):
                raise T3IntegrationError("durable one-shot guard metadata mismatch")
            chunks: list[bytes] = []
            while True:
                chunk = os.read(descriptor, 65_536)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            os.close(descriptor)
        if b"".join(chunks) != _guard_record(capability):
            raise T3IntegrationError("durable one-shot guard content mismatch")
    finally:
        os.close(directory)


def _exact_decimal(token: object, name: str) -> Fraction:
    if type(token) is not str or not token or len(token) > 4096:
        raise T3IntegrationError(f"{name} must be a bounded decimal string")
    try:
        value = Decimal(token)
    except InvalidOperation as exc:
        raise T3IntegrationError(f"{name} is not an exact decimal") from exc
    if not value.is_finite():
        raise T3IntegrationError(f"{name} must be finite")
    return Fraction(value)


def _exact_bool(value: object, name: str) -> bool:
    if type(value) is not bool:
        raise T3IntegrationError(f"{name} must be an exact boolean")
    return value


def _exact_status(value: object, name: str) -> str:
    if type(value) is not str or not value:
        raise T3IntegrationError(f"{name} must be a nonempty string")
    return value


def _metric_mapping(value: object, name: str) -> Mapping[str, object]:
    if type(value) is not dict:
        raise T3IntegrationError(f"{name} metrics must be an exact object")
    if set(value) != set(_METRICS):
        raise T3IntegrationError(f"{name} metrics are incomplete")
    return value


def _hp_comparison_projection(value: dict[str, object]) -> dict[str, object]:
    """Project only explicitly reported HP primary_50 evidence."""

    if "primary_50" not in value:
        raise T3IntegrationError(
            "HP raw primary_50 evidence is required; projected evidence is untrusted"
        )
    primary = value.get("primary_50")
    self_check = value.get("decimal_50_70_self_check")
    if type(primary) is not dict or type(self_check) is not dict:
        raise T3IntegrationError("HP primary_50 evidence is incomplete")
    decimals = primary.get("full_decimal")
    diagnostics = primary.get("diagnostics")
    if type(decimals) is not dict or not set(_METRICS).issubset(decimals):
        raise T3IntegrationError("HP primary_50 decimal evidence is incomplete")
    if type(diagnostics) is not dict:
        raise T3IntegrationError("HP primary_50 diagnostics are incomplete")
    exact_zero_complete = _exact_bool(
        diagnostics.get("exact_zero_check_complete"),
        "HP primary_50 exact-zero check",
    )
    zero_proof = diagnostics.get("zero_chi2_proof")
    if type(zero_proof) is not dict or type(zero_proof.get("status")) is not str:
        raise T3IntegrationError("HP explicit zero proof is incomplete")
    mathematical_zero = diagnostics.get("mathematical_zero_status")
    if type(mathematical_zero) is not str:
        raise T3IntegrationError("HP mathematical-zero status is incomplete")
    zero_evidence_complete = zero_proof["status"] == mathematical_zero and (
        mathematical_zero in {"PROVEN_ZERO", "PROVEN_NONZERO"}
    )
    return {
        "exact_zero_check_complete": exact_zero_complete,
        "metrics": {name: decimals[name] for name in _METRICS},
        "self_check_passed": _exact_bool(
            self_check.get("pass"), "HP decimal self-check"
        ),
        "status": _exact_status(primary.get("status"), "HP primary_50 status"),
        "zero_evidence_complete": zero_evidence_complete,
    }


def _r2_comparison_projection(value: dict[str, object]) -> dict[str, object]:
    """Project certified exact endpoints from a complete R2 scientific result."""

    status = _exact_status(value.get("status"), "R2 status")
    if status == "OUT_OF_DECAY_DOMAIN":
        return {
            "exact_fit_evidence_present": False,
            "exact_fit_result": None,
            "metrics": {},
            "status": status,
            "zero_proof_complete": False,
        }
    if "metrics" in value:
        raise T3IntegrationError(
            "R2 raw scientific evidence is required; projected evidence is untrusted"
        )
    metrics: dict[str, object] = {}
    for name in _METRICS:
        interval = value.get(name)
        if type(interval) is not dict:
            raise T3IntegrationError(f"R2 {name} interval is missing")
        metrics[name] = {
            "lo_exact": interval.get("lo_exact"),
            "hi_exact": interval.get("hi_exact"),
            "lo_sci": interval.get("lo_sci"),
            "hi_sci": interval.get("hi_sci"),
        }
    exact_fit = value.get("exact_fit_test")
    if type(exact_fit) is not dict or "result" not in exact_fit:
        raise T3IntegrationError("R2 exact-fit evidence is incomplete")
    exact_fit_result = exact_fit["result"]
    if exact_fit_result is not None and type(exact_fit_result) is not bool:
        raise T3IntegrationError("R2 exact-fit result must be boolean or null")

    zero_proof_complete = False
    if status == "ZERO_CHI2":
        chi2_interval = value["chi2_per_dof"]
        try:
            certified_chi2 = certify_interval(
                chi2_interval["lo_exact"],  # type: ignore[arg-type]
                chi2_interval["hi_exact"],  # type: ignore[arg-type]
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise T3IntegrationError(
                "R2 ZERO_CHI2 exact interval is incomplete"
            ) from exc
        if (
            exact_fit_result is not True
            or _exact_decimal(value.get("chi2_exact"), "R2 exact chi2") != 0
            or certified_chi2.representation != "EXACT"
            or certified_chi2.lower != 0
            or certified_chi2.upper != 0
        ):
            raise T3IntegrationError(
                "R2 ZERO_CHI2 evidence does not prove exact zero"
            )
        zero_proof_complete = True
    elif status == "OK" and exact_fit_result is True:
        raise T3IntegrationError("R2 OK contradicts an exact-fit result")
    elif status == "ZERO_UNRESOLVED" and exact_fit_result is not None:
        raise T3IntegrationError(
            "R2 ZERO_UNRESOLVED contradicts a completed exact-fit result"
        )

    return {
        "exact_fit_evidence_present": True,
        "exact_fit_result": exact_fit_result,
        "metrics": metrics,
        "status": status,
        "zero_proof_complete": zero_proof_complete,
    }


def _validate_hp_response(
    binding: AdmittedCaseBinding,
    response: WorkerResponse,
    *,
    observed_worker_sha256: str,
    expected_worker_sha256: str = TA_P1_HP_WORKER_SHA256,
) -> dict[str, object]:
    if type(response) is not WorkerResponse:
        raise T3IntegrationError("HP runner returned an invalid response type")
    if response.protocol_version != PROTOCOL_VERSION:
        raise T3IntegrationError("HP protocol version mismatch")
    if response.instrument_id != HP_INSTRUMENT_ID:
        raise T3IntegrationError("HP instrument identity mismatch")
    if response.input_sha256 != binding.canonical_admitted_case_sha256:
        raise T3IntegrationError("HP response input SHA-256 mismatch")
    if response.core_sha256 != HP_CORE_AGGREGATE_SHA256:
        raise T3IntegrationError("HP response core SHA-256 mismatch")
    if observed_worker_sha256 != expected_worker_sha256:
        raise T3IntegrationError("HP worker SHA-256 mismatch")
    if response.result.get("case_id") not in {None, binding.case_id}:
        raise T3IntegrationError("HP result case ID mismatch")
    _hp_comparison_projection(response.result)
    return response.result


def _validate_ordinary_r2_response(
    binding: AdmittedCaseBinding,
    response: WorkerResponse,
    *,
    observed_worker_sha256: str,
    expected_worker_sha256: str,
) -> tuple[dict[str, object], dict[str, object]]:
    """Validate the complete historical/non-normative R2 evidence envelope."""

    if type(response) is not WorkerResponse:
        raise T3IntegrationError("R2 runner returned an invalid response type")
    if (
        response.protocol_version != PROTOCOL_VERSION
        or response.instrument_id != R2_INSTRUMENT_ID
        or response.input_sha256 != binding.canonical_admitted_case_sha256
        or response.core_sha256 != R2_SOURCE_SHA256
        or observed_worker_sha256 != expected_worker_sha256
    ):
        raise T3IntegrationError("R2 response binding mismatch")
    envelope = response.result
    if set(envelope) != {
        "evidence_classification",
        "raw_r2_result",
        "scientific_result",
        "scientific_result_sha256",
    }:
        raise T3IntegrationError("R2 evidence envelope fields are invalid")
    if envelope.get("evidence_classification") != "HISTORICAL_NON_NORMATIVE":
        raise T3IntegrationError("R2 evidence classification is invalid")
    raw = envelope.get("raw_r2_result")
    scientific = envelope.get("scientific_result")
    scientific_sha256 = envelope.get("scientific_result_sha256")
    if type(raw) is not dict or type(scientific) is not dict:
        raise T3IntegrationError("R2 evidence payload is invalid")
    if _contains_forbidden_assertion(raw) or _contains_forbidden_assertion(scientific):
        raise T3IntegrationError("R2 evidence contains forbidden claims")
    projected = scientific_result_projection(raw)
    if canonical_json_bytes(projected) != canonical_json_bytes(scientific):
        raise T3IntegrationError("R2 scientific projection mismatch")
    if (
        not _is_sha256(scientific_sha256)
        or hashlib.sha256(canonical_json_bytes(scientific)).hexdigest()
        != scientific_sha256
    ):
        raise T3IntegrationError("R2 scientific result SHA-256 mismatch")
    if raw.get("case_id") != binding.case_id or scientific.get("case_id") != binding.case_id:
        raise T3IntegrationError("R2 evidence case ID mismatch")
    _r2_comparison_projection(scientific)
    return envelope, scientific


def _comparison_input_from_validated_bindings(
    binding: AdmittedCaseBinding,
    hp_result: dict[str, object],
    r2_result: dict[str, object],
    *,
    provenance_ok: bool,
    input_binding_ok: bool,
) -> ComparisonInput:
    if type(provenance_ok) is not bool or type(input_binding_ok) is not bool:
        raise T3IntegrationError("comparison binding facts must be exact booleans")
    trusted = provenance_ok and input_binding_ok
    hp_status = _exact_status(hp_result.get("status"), "HP status")
    r2_status = _exact_status(r2_result.get("status"), "R2 status")
    if hp_status == r2_status == "OUT_OF_DECAY_DOMAIN":
        return ComparisonInput(
            provenance_ok=provenance_ok,
            input_binding_ok=input_binding_ok,
            hp_status=hp_status,
            r2_status=r2_status,
            parent_status=binding.parent_status,
            hp_self_check_passed=_exact_bool(
                hp_result.get("self_check_passed"), "HP self-check"
            ),
            hp_exact_zero_check_complete=_exact_bool(
                hp_result.get("exact_zero_check_complete"), "HP exact-zero check"
            ),
            hp_zero_evidence_complete=_exact_bool(
                hp_result.get("zero_evidence_complete"), "HP zero evidence"
            ),
            r2_zero_proof_complete=False,
            r2_exact_fit_evidence_present=False,
            r2_exact_fit_result=None,
            metrics={},
        )
    hp_metrics = _metric_mapping(hp_result.get("metrics"), "HP")
    r2_metrics = _metric_mapping(r2_result.get("metrics"), "R2")
    metrics: dict[str, MetricEvidence] = {}
    for name in _METRICS:
        interval_value = r2_metrics[name]
        if type(interval_value) is not dict:
            raise T3IntegrationError(f"R2 {name} interval must be an exact object")
        permitted = {"lo_exact", "hi_exact", "lo_sci", "hi_sci"}
        if not {"lo_exact", "hi_exact"}.issubset(interval_value):
            raise T3IntegrationError(f"R2 {name} exact endpoints are required")
        if not set(interval_value).issubset(permitted):
            raise T3IntegrationError(f"R2 {name} interval fields are invalid")
        try:
            interval = certify_interval(
                interval_value["lo_exact"],  # type: ignore[arg-type]
                interval_value["hi_exact"],  # type: ignore[arg-type]
                lo_sci=interval_value.get("lo_sci"),  # type: ignore[arg-type]
                hi_sci=interval_value.get("hi_sci"),  # type: ignore[arg-type]
            )
        except (TypeError, ValueError) as exc:
            raise T3IntegrationError(f"R2 {name} interval is invalid") from exc
        metrics[name] = MetricEvidence(
            hp_value=_exact_decimal(hp_metrics[name], f"HP {name}"),
            interval=interval,
            trusted=trusted,
        )

    return ComparisonInput(
        provenance_ok=provenance_ok,
        input_binding_ok=input_binding_ok,
        hp_status=hp_status,
        r2_status=r2_status,
        parent_status=binding.parent_status,
        hp_self_check_passed=_exact_bool(
            hp_result.get("self_check_passed"), "HP self-check"
        ),
        hp_exact_zero_check_complete=_exact_bool(
            hp_result.get("exact_zero_check_complete"), "HP exact-zero check"
        ),
        hp_zero_evidence_complete=_exact_bool(
            hp_result.get("zero_evidence_complete"), "HP zero evidence"
        ),
        r2_zero_proof_complete=_exact_bool(
            r2_result.get("zero_proof_complete"), "R2 zero proof"
        ),
        r2_exact_fit_evidence_present=_exact_bool(
            r2_result.get("exact_fit_evidence_present"), "R2 exact-fit evidence"
        ),
        r2_exact_fit_result=(
            _exact_bool(r2_result.get("exact_fit_result"), "R2 exact-fit result")
            if r2_result.get("exact_fit_result") is not None
            else None
        ),
        add1_closed=False,
        status_only_accepted=False,
        metrics=metrics,
    )


def _comparison_input(
    binding: AdmittedCaseBinding,
    hp_result: dict[str, object],
    r2_result: dict[str, object],
    parent: _TrustedParentState,
) -> ComparisonInput:
    """Test/synthetic compatibility wrapper for explicitly injected facts."""

    if type(parent) is not _TrustedParentState:
        raise T3IntegrationError("trusted parent simulation is invalid")
    return _comparison_input_from_validated_bindings(
        binding,
        hp_result,
        r2_result,
        provenance_ok=parent.provenance_ok,
        input_binding_ok=parent.input_binding_ok,
    )


def _combined_result(
    binding: AdmittedCaseBinding,
    hp_result: dict[str, object],
    r2_result: dict[str, object],
    outcome: LaboratoryOutcome,
    *,
    execution_mode: str,
    hp_execution_status: str,
    r2_execution_status: str,
    evidence: ComparisonInput,
    authorization: _OneShotReferenceCapability | _SyntheticReferenceContext | None = None,
    r2_projection: Mapping[str, object] | None = None,
    canonical_job_sha256: str | None = None,
) -> dict[str, object]:
    if canonical_job_sha256 is None:
        raise T3IntegrationError("canonical job SHA-256 is required")
    report_id = expected_report_id(canonical_job_sha256)
    run_id = (
        authorization.run_id
        if authorization is not None
        else f"STUB-{report_id}"
    )
    metric_decisions = outcome.metric_decisions or {}
    metric_results: dict[str, object] = {}
    for name in _METRICS:
        metric = evidence.metrics.get(name)
        decision = metric_decisions.get(name)
        if not isinstance(metric, MetricEvidence) or metric.interval is None:
            metric_results[name] = {
                "hp_primary_50_exact": None,
                "r2_lo_exact": None,
                "r2_hi_exact": None,
                "r2_lo_display": None,
                "r2_hi_display": None,
                "interval_representation": None,
                "criterion_3a": None,
                "diagnostic": None,
            }
            continue
        published_outcome = None if decision is None else decision.outcome
        published_diagnostic = None if decision is None else decision.diagnostic
        if (
            decision is not None
            and decision.outcome == "FAIL"
            and metric.interval.representation == "SCI_FALLBACK"
            and not evidence.add1_closed
        ):
            published_outcome = "NOT_DEMONSTRATED"
            published_diagnostic = "FALLBACK_MISMATCH_ADD1_NOT_CLOSED"
        source_interval = None
        if r2_projection is not None:
            projected_metrics = r2_projection.get("metrics")
            if isinstance(projected_metrics, Mapping):
                candidate = projected_metrics.get(name)
                if isinstance(candidate, Mapping):
                    source_interval = candidate
        metric_results[name] = {
            "hp_primary_50_exact": (
                None
                if metric.hp_value is None
                else f"{metric.hp_value.numerator}/{metric.hp_value.denominator}"
            ),
            "r2_lo_exact": (
                f"{metric.interval.lower.numerator}/{metric.interval.lower.denominator}"
            ),
            "r2_hi_exact": (
                f"{metric.interval.upper.numerator}/{metric.interval.upper.denominator}"
            ),
            "r2_lo_display": (
                None if source_interval is None else source_interval.get("lo_sci")
            ),
            "r2_hi_display": (
                None if source_interval is None else source_interval.get("hi_sci")
            ),
            "interval_representation": metric.interval.representation,
            "criterion_3a": published_outcome,
            "diagnostic": published_diagnostic,
        }
    authority_binding = None
    if authorization is not None:
        authority_binding = {
            "authority_sha256": authorization.authority_record_sha256,
            "decision_id": authorization.decision_id,
            "decision_sha256": authorization.decision_sha256,
            "source_git_head": authorization.baseline_git_head,
            "installed_wheel_sha256": authorization.installed_package_sha256,
            "hp_core_sha256": authorization.hp_core_sha256,
            "hp_worker_sha256": authorization.hp_worker_sha256,
            "r2_core_sha256": authorization.core_sha256,
            "r2_worker_sha256": authorization.worker_sha256,
        }
    return {
        "add1_closed": False,
        "case_id": binding.case_id,
        "command": "reference",
        "diagnostic": outcome.diagnostic,
        "execution_class": (
            authorization.execution_class
            if authorization is not None
            else "SYNTHETIC_IN_PROCESS_STUB"
        ),
        "execution_mode": execution_mode,
        "exit_code": outcome.exit_code,
        "format_version": FORMAT_VERSION,
        "schema": "idt-lab-result-1",
        "report_id": report_id,
        "run_id": run_id,
        "hp_core_sha256": HP_CORE_AGGREGATE_SHA256,
        "hp_execution_status": hp_execution_status,
        "hp_result": hp_result,
        "hp_worker_sha256": (
            authorization.hp_worker_sha256
            if authorization is not None
            else TA_P1_HP_WORKER_SHA256
        ),
        "input_sha256": binding.canonical_admitted_case_sha256,
        "input_binding": {
            "canonical_admitted_case_sha256": (
                binding.canonical_admitted_case_sha256
            ),
            "canonical_job_sha256": canonical_job_sha256,
            "case_id": binding.case_id,
        },
        "authority_binding": authority_binding,
        "mode": outcome.mode,
        "cm1_ok_ok_path": outcome.cm1_ok_ok_path,
        "hp_exact_zero_check_complete": (
            outcome.hp_exact_zero_check_complete
        ),
        "metric_results": metric_results,
        "r2_core_sha256": R2_SOURCE_SHA256,
        "r2_execution_status": r2_execution_status,
        "r2_normative_status": "NON_NORMATIVE",
        "r2_result": r2_result,
        "r2_worker_sha256": (
            authorization.worker_sha256
            if authorization is not None
            else TA_P1_R2_WORKER_SHA256
        ),
        "rule": outcome.rule,
        "status": outcome.status,
        "status_only_accepted": False,
        "verified": False,
    }


def _project_inactive_ordinary_result(
    binding: AdmittedCaseBinding,
    hp_result: Mapping[str, object],
    r2_result: Mapping[str, object],
    outcome: LaboratoryOutcome,
    *,
    evidence: ComparisonInput,
    terminal: _OrdinaryTerminalEvidence,
    canonical_job_sha256: str,
    run_id: str,
    provenance_binding: Mapping[str, object],
    r2_projection: Mapping[str, object] | None = None,
    execution_mode: str = "INACTIVE_ORDINARY_PROJECTION",
) -> dict[str, object]:
    """Project validated evidence into the inactive ordinary result contract.

    This is deliberately a pure, private boundary.  It neither admits a job
    nor invokes workers, the comparator, a launcher, or a guard.  Public
    ``orchestrate_job`` remains the deny-only route above.
    """

    if not _is_sha256(canonical_job_sha256):
        raise T3IntegrationError("ordinary canonical job SHA-256 is invalid")
    if type(run_id) is not str or not run_id or len(run_id) > 256:
        raise T3IntegrationError("ordinary run ID is invalid")
    if execution_mode not in {
        "INACTIVE_ORDINARY_PROJECTION", "ORDINARY_PROTECTED_WORKERS"
    }:
        raise T3IntegrationError("ordinary execution mode is invalid")
    required_provenance = {
        "source_git_head", "hp_core_sha256", "hp_worker_sha256",
        "r2_core_sha256", "r2_worker_sha256", "raw_job_sha256",
        "canonical_job_sha256", "canonical_admitted_case_sha256", "case_id",
    }
    if set(provenance_binding) != required_provenance:
        raise T3IntegrationError("ordinary provenance binding is invalid")
    if (
        not _is_git_sha1(provenance_binding["source_git_head"])
        or any(
            not _is_sha256(provenance_binding[name])
            for name in required_provenance
            - {"source_git_head", "case_id"}
        )
        or provenance_binding["canonical_job_sha256"] != canonical_job_sha256
        or provenance_binding["canonical_admitted_case_sha256"]
        != binding.canonical_admitted_case_sha256
        or provenance_binding["case_id"] != binding.case_id
    ):
        raise T3IntegrationError("ordinary provenance binding mismatch")

    metric_decisions = outcome.metric_decisions or {}
    metric_results: dict[str, object] = {}
    for name in _METRICS:
        metric = evidence.metrics.get(name)
        decision = metric_decisions.get(name)
        source_interval = None
        if r2_projection is not None:
            projected_metrics = r2_projection.get("metrics")
            if isinstance(projected_metrics, Mapping):
                candidate = projected_metrics.get(name)
                if isinstance(candidate, Mapping):
                    source_interval = candidate
        if not isinstance(metric, MetricEvidence) or metric.interval is None:
            metric_results[name] = {
                "hp_primary_50_exact": None,
                "r2_lo_exact": None,
                "r2_hi_exact": None,
                "r2_lo_display": None,
                "r2_hi_display": None,
                "interval_representation": None,
                "criterion_3a": None if decision is None else decision.outcome,
                "diagnostic": None if decision is None else decision.diagnostic,
            }
            continue
        metric_results[name] = {
            "hp_primary_50_exact": (
                None
                if metric.hp_value is None
                else f"{metric.hp_value.numerator}/{metric.hp_value.denominator}"
            ),
            "r2_lo_exact": (
                f"{metric.interval.lower.numerator}/{metric.interval.lower.denominator}"
            ),
            "r2_hi_exact": (
                f"{metric.interval.upper.numerator}/{metric.interval.upper.denominator}"
            ),
            "r2_lo_display": (
                None if source_interval is None else source_interval.get("lo_sci")
            ),
            "r2_hi_display": (
                None if source_interval is None else source_interval.get("hi_sci")
            ),
            "interval_representation": metric.interval.representation,
            "criterion_3a": None if decision is None else decision.outcome,
            "diagnostic": None if decision is None else decision.diagnostic,
        }

    domain_status = (
        evidence.hp_status
        if evidence.hp_status == evidence.r2_status
        else "STATUS_MISMATCH"
    )
    all_metric_pass = (
        set(metric_decisions) == set(_METRICS)
        and all(metric_decisions[name].outcome == "PASS" for name in _METRICS)
    )
    structural_failure = (
        not terminal.binding_ok
        or not terminal.pins_ok
        or not terminal.all_required_intervals_valid
        or not terminal.process_group_terminal
        or terminal.cleanup != "CONFIRMED"
    )
    if structural_failure:
        status, exit_code, diagnostic = (
            "INSTRUMENT_ERROR", 2, "ORDINARY_EVIDENCE_INVALID"
        )
    elif outcome.status == "VERIFIED":
        status, exit_code, diagnostic = (
            "INSTRUMENT_ERROR", 2, "ORDINARY_SCIENTIFIC_STATUS_FORBIDDEN"
        )
    elif outcome.status == "FAIL":
        status, exit_code, diagnostic = "FAIL", 1, outcome.diagnostic
    elif (
        outcome.status == "NOT_DEMONSTRATED"
        and outcome.exit_code == 1
        and outcome.rule == "11"
        and outcome.diagnostic == "ADD1_NOT_CLOSED"
        and domain_status == "OK"
        and evidence.hp_self_check_passed is True
        and terminal.all_required_intervals_valid
        and all_metric_pass
        and terminal.process_group_terminal
        and terminal.cleanup == "CONFIRMED"
    ):
        status, exit_code, diagnostic = "ORDINARY_PASS", 0, None
    elif outcome.status == "NOT_DEMONSTRATED":
        status, exit_code, diagnostic = "NOT_DEMONSTRATED", 1, outcome.diagnostic
    else:
        status, exit_code, diagnostic = outcome.status, 2, outcome.diagnostic

    return {
        "schema": "idt-lab-result-1",
        "format_version": FORMAT_VERSION,
        "report_id": expected_report_id(canonical_job_sha256),
        "run_id": run_id,
        "case_id": binding.case_id,
        "command": "ordinary",
        "status": status,
        "exit_code": exit_code,
        "rule": outcome.rule,
        "diagnostic": diagnostic,
        "verified": False,
        "mode": outcome.mode,
        "cm1_ok_ok_path": outcome.cm1_ok_ok_path,
        "hp_exact_zero_check_complete": outcome.hp_exact_zero_check_complete,
        "add1_closed": False,
        "status_only_accepted": False,
        "r2_normative_status": "NON_NORMATIVE",
        "input_binding": {
            "canonical_job_sha256": canonical_job_sha256,
            "canonical_admitted_case_sha256": binding.canonical_admitted_case_sha256,
            "case_id": binding.case_id,
        },
        "provenance_binding": dict(provenance_binding),
        "metric_results": metric_results,
        "execution_class": "ORDINARY_NOT_CERTIFIED",
        "execution_mode": execution_mode,
        "certification_status": "NOT_CERTIFIED",
        "domain_status": domain_status,
        "hp_self_check": evidence.hp_self_check_passed is True,
        "comparator_status": outcome.status,
        "comparator_exit_code": outcome.exit_code,
        "comparator_rule": outcome.rule,
        "comparator_diagnostic": outcome.diagnostic,
    }


@dataclass(frozen=True)
class _PrivateOrdinaryContext:
    """Non-authorizing operational inputs for the private ordinary boundary."""

    hp_worker: Path
    r2_worker: Path
    expected_hp_worker_sha256: str
    expected_r2_worker_sha256: str
    cwd: Path
    python_executable: Path
    timeout_seconds: float
    termination_grace_seconds: float
    report_root: Path
    run_id: str
    source_git_head: str
    raw_job_sha256: str
    package_sha256: str | None
    python_runtime_sha256: str | None
    dependency_lock_sha256: str | None
    runtime_manifest_sha256: str
    installed_wheel_sha256: str
    interpreter_sha256: str
    launcher_argv: tuple[str, ...]
    user_source_claims: dict[str, object]
    run_meta: dict[str, object]


_ORDINARY_RUNTIME_PROFILE_KEYS = frozenset(
    {
        "schema",
        "format_version",
        "platform_runtime_profile",
        "source_git_head",
        "installed_wheel_sha256",
        "dependency_lock_sha256",
        "runtime_manifest_sha256",
        "interpreter_sha256",
        "hp_worker_sha256",
        "r2_worker_sha256",
        "hp_core_sha256",
        "r2_core_sha256",
        "perf_evidence_sha256",
        "default_timeout_seconds",
        "maximum_timeout_seconds",
        "termination_grace_seconds",
    }
)


def _ordinary_runtime_profile_path() -> Path:
    prefix = Path(sys.prefix)
    if not prefix.is_absolute() or prefix.resolve(strict=True) != prefix:
        raise T3IntegrationError("ordinary runtime prefix is invalid")
    path = prefix / _ORDINARY_RUNTIME_PROFILE_RELATIVE
    parent = path.parent
    while parent != prefix:
        try:
            mode = os.lstat(parent).st_mode
        except OSError as exc:
            raise T3IntegrationError(
                "ordinary runtime profile parent is unavailable"
            ) from exc
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise T3IntegrationError("ordinary runtime profile parent is unsafe")
        parent = parent.parent
    return path


def _read_ordinary_runtime_profile() -> dict[str, object]:
    path = _ordinary_runtime_profile_path()
    try:
        descriptor = os.open(
            path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
        )
    except OSError as exc:
        raise T3IntegrationError("ordinary runtime profile is unavailable") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > 16_384:
            raise T3IntegrationError("ordinary runtime profile is unsafe")
        chunks: list[bytes] = []
        remaining = metadata.st_size
        while remaining:
            chunk = os.read(descriptor, min(remaining, 16_384))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        after = os.fstat(descriptor)
        if remaining or (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
        ) != (
            metadata.st_dev,
            metadata.st_ino,
            metadata.st_size,
            metadata.st_mtime_ns,
        ):
            raise T3IntegrationError("ordinary runtime profile changed while reading")
        data = b"".join(chunks)
    finally:
        os.close(descriptor)
    try:
        value = parse_json_bytes(data)
    except Exception as exc:
        raise T3IntegrationError("ordinary runtime profile is invalid") from exc
    if (
        type(value) is not dict
        or set(value) != _ORDINARY_RUNTIME_PROFILE_KEYS
        or canonical_json_bytes(value) != data
    ):
        raise T3IntegrationError("ordinary runtime profile is invalid")
    return value


def _validated_ordinary_runtime_profile() -> dict[str, object]:
    profile = _read_ordinary_runtime_profile()
    sha_fields = _ORDINARY_RUNTIME_PROFILE_KEYS.intersection(
        {
            "installed_wheel_sha256",
            "dependency_lock_sha256",
            "runtime_manifest_sha256",
            "interpreter_sha256",
            "hp_worker_sha256",
            "r2_worker_sha256",
            "hp_core_sha256",
            "r2_core_sha256",
            "perf_evidence_sha256",
        }
    )
    if (
        any(type(profile[name]) is bool for name in profile)
        or profile["schema"] != "idt-lab-ordinary-runtime-profile-1"
        or profile["format_version"] != 1
        or profile["platform_runtime_profile"] != "macOS Intel x86_64"
        or not _is_git_sha1(profile["source_git_head"])
        or any(not _is_sha256(profile[name]) for name in sha_fields)
        or profile["hp_core_sha256"] != HP_CORE_AGGREGATE_SHA256
        or profile["r2_core_sha256"] != R2_SOURCE_SHA256
        or profile["perf_evidence_sha256"] != ORDINARY_PERF_EVIDENCE_SHA256
        or profile["default_timeout_seconds"]
        != ORDINARY_DEFAULT_TIMEOUT_SECONDS
        or profile["maximum_timeout_seconds"]
        != ORDINARY_MAXIMUM_TIMEOUT_SECONDS
        or profile["termination_grace_seconds"]
        != ORDINARY_TERMINATION_GRACE_SECONDS
        or sys.platform != "darwin"
        or platform.machine() != "x86_64"
    ):
        raise T3IntegrationError("ordinary runtime profile binding mismatch")
    package_root = Path(__file__).resolve(strict=True).parent
    prefix = Path(sys.prefix).resolve(strict=True)
    try:
        package_root.relative_to(prefix)
    except ValueError as exc:
        raise T3IntegrationError("ordinary package is outside the runtime") from exc
    interpreter = Path(sys.executable).resolve(strict=True)
    if (
        _bounded_regular_sha256(interpreter, maximum_bytes=64 * 1_048_576)
        != profile["interpreter_sha256"]
    ):
        raise T3IntegrationError("ordinary interpreter binding mismatch")
    return profile


def _validate_new_report_root(report_root: Path) -> Path:
    root = Path(report_root)
    if (
        not root.is_absolute()
        or ".." in root.parts
        or root.name in {"", ".", ".."}
        or os.path.lexists(root)
    ):
        raise T3IntegrationError("ordinary report root is invalid")
    parent = root.parent
    while True:
        try:
            mode = os.lstat(parent).st_mode
        except OSError as exc:
            raise T3IntegrationError("ordinary report parent is unavailable") from exc
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise T3IntegrationError("ordinary report parent is unsafe")
        if parent == parent.parent:
            break
        parent = parent.parent
    return root


def _public_ordinary_run_meta(
    report_root: Path,
    *,
    run_id: str,
    canonical_job_sha256: str,
    interpreter_sha256: str,
) -> dict[str, object]:
    executable = Path(sys.executable)
    resolved_executable = executable.resolve(strict=True)
    return {
        "schema": "idt-lab-run-meta-1",
        "format_version": 1,
        "report_id": expected_report_id(canonical_job_sha256),
        "run_id": run_id,
        "recorded_at_utc": datetime.now(timezone.utc).isoformat().replace(
            "+00:00", "Z"
        ),
        "hostname": socket.gethostname(),
        "report_root": str(report_root),
        "python": {
            "executable": str(executable),
            "resolved_executable": str(resolved_executable),
            "executable_sha256": interpreter_sha256,
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "implementation_version": platform.python_version(),
            "cache_tag": sys.implementation.cache_tag or "unavailable",
            "prefix": str(Path(sys.prefix).resolve(strict=True)),
            "base_prefix": str(Path(sys.base_prefix).resolve(strict=True)),
        },
        "platform": {
            "os_name": os.name,
            "sys_platform": sys.platform,
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
        },
        "process": {
            "pid": os.getpid(),
            "uid": os.getuid() if hasattr(os, "getuid") else None,
            "gid": os.getgid() if hasattr(os, "getgid") else None,
            "cwd": str(Path.cwd().resolve(strict=True)),
        },
    }


def execute_public_ordinary(
    job: dict[str, object],
    *,
    raw_job_sha256: str,
    report_root: Path,
    launcher_argv: tuple[str, ...],
) -> dict[str, object]:
    """Bind the public command to the fixed production ORDINARY profile."""

    if not _is_sha256(raw_job_sha256) or not launcher_argv or any(
        type(item) is not str or not item for item in launcher_argv
    ):
        raise T3IntegrationError("ordinary caller binding is invalid")
    root = _validate_new_report_root(report_root)
    profile = _validated_ordinary_runtime_profile()
    package_root = Path(__file__).resolve(strict=True).parent
    hp_worker = package_root / "_ordinary_hp_worker.py"
    r2_worker = package_root / "_ordinary_r2_worker.py"
    interpreter = Path(sys.executable).resolve(strict=True)
    canonical_job_sha256 = hashlib.sha256(canonical_json_bytes(job)).hexdigest()
    run_id = root.name
    context = _PrivateOrdinaryContext(
        hp_worker=hp_worker,
        r2_worker=r2_worker,
        expected_hp_worker_sha256=str(profile["hp_worker_sha256"]),
        expected_r2_worker_sha256=str(profile["r2_worker_sha256"]),
        cwd=root.parent,
        python_executable=interpreter,
        timeout_seconds=ORDINARY_DEFAULT_TIMEOUT_SECONDS,
        termination_grace_seconds=ORDINARY_TERMINATION_GRACE_SECONDS,
        report_root=root,
        run_id=run_id,
        source_git_head=str(profile["source_git_head"]),
        raw_job_sha256=raw_job_sha256,
        package_sha256=str(profile["installed_wheel_sha256"]),
        python_runtime_sha256=str(profile["interpreter_sha256"]),
        dependency_lock_sha256=str(profile["dependency_lock_sha256"]),
        runtime_manifest_sha256=str(profile["runtime_manifest_sha256"]),
        installed_wheel_sha256=str(profile["installed_wheel_sha256"]),
        interpreter_sha256=str(profile["interpreter_sha256"]),
        launcher_argv=launcher_argv,
        user_source_claims={},
        run_meta=_public_ordinary_run_meta(
            root,
            run_id=run_id,
            canonical_job_sha256=canonical_job_sha256,
            interpreter_sha256=str(profile["interpreter_sha256"]),
        ),
    )
    return _execute_private_ordinary(job, context=context)


def _ordinary_failure(
    status: str,
    diagnostic: str,
    *,
    children: tuple[dict[str, object], ...] = (),
) -> dict[str, object]:
    failure: dict[str, object] = {
        "status": status,
        "exit_code": EXIT_NOT_PERFORMED,
        "diagnostic": diagnostic,
        "verified": False,
        "add1_closed": False,
        "r2_normative_status": "NON_NORMATIVE",
        "execution_state": "INCOMPLETE" if children else "NOT_STARTED",
        "transport_evidence": [dict(child) for child in children],
    }
    return failure


def _empty_execution_stream() -> dict[str, object]:
    return {
        "encoding": "base64",
        "data_base64": base64.b64encode(b"").decode("ascii"),
        "captured_bytes": 0,
        "observed_bytes_lower_bound": 0,
        "sha256": hashlib.sha256(b"").hexdigest(),
        "truncated": False,
    }


def _ordinary_terminal_evidence(
    children: list[dict[str, object]],
) -> _OrdinaryTerminalEvidence:
    if len(children) != 2 or {child.get("role") for child in children} != {"HP", "R2"}:
        return _OrdinaryTerminalEvidence()
    try:
        for child in children:
            validate_execution_child_record(child)
        success = all(child.get("terminal_state") == "SUCCESS" for child in children)
        cleanup = all(
            isinstance(child.get("cleanup"), dict)
            and child["cleanup"].get("outcome") == "CONFIRMED"  # type: ignore[union-attr]
            for child in children
        )
        terminal = all(
            isinstance(child.get("cleanup"), dict)
            and child["cleanup"].get("process_group_terminal") is True  # type: ignore[union-attr]
            for child in children
        )
    except Exception:
        return _OrdinaryTerminalEvidence()
    return _OrdinaryTerminalEvidence(
        binding_ok=success,
        pins_ok=success,
        all_required_intervals_valid=False,
        process_group_terminal=terminal,
        cleanup="CONFIRMED" if cleanup else "NOT_CONFIRMED",
    )


def _execute_private_ordinary(
    job: dict[str, object], *, context: _PrivateOrdinaryContext
) -> dict[str, object]:
    """Run the non-public ordinary HP/R2 boundary and seal its T4 report."""

    if type(context) is not _PrivateOrdinaryContext:
        raise T3IntegrationError("ordinary execution context is invalid")
    if (
        type(context.timeout_seconds) not in {int, float}
        or not math.isfinite(context.timeout_seconds)
        or context.timeout_seconds <= 0
        or type(context.termination_grace_seconds) not in {int, float}
        or not math.isfinite(context.termination_grace_seconds)
        or context.termination_grace_seconds < 0
    ):
        raise T3IntegrationError("ordinary resource limits are invalid")
    if context.report_root.exists() or context.report_root.is_symlink():
        return _ordinary_failure("INSTRUMENT_ERROR", "REPORT_ROOT_EXISTS")

    binding = admit_and_bind_k9_job(job)
    canonical_job_sha256 = hashlib.sha256(canonical_json_bytes(job)).hexdigest()
    preflight = _preflight_inactive_ordinary_requests(
        binding.canonical_projection_bytes
    )
    if preflight.failure is not None:
        return preflight.failure
    assert type(preflight.hp_request) is bytes
    assert type(preflight.r2_request) is bytes

    try:
        hp_worker_sha256 = _bounded_regular_sha256(context.hp_worker)
        r2_worker_sha256 = _bounded_regular_sha256(context.r2_worker)
    except Exception:
        return _ordinary_failure("INSTRUMENT_ERROR", "ORDINARY_WORKER_PIN_FAILED")
    if (
        hp_worker_sha256 != context.expected_hp_worker_sha256
        or r2_worker_sha256 != context.expected_r2_worker_sha256
    ):
        return _ordinary_failure("INSTRUMENT_ERROR", "ORDINARY_WORKER_PIN_FAILED")

    provenance_binding = {
        "source_git_head": context.source_git_head,
        "hp_core_sha256": HP_CORE_AGGREGATE_SHA256,
        "hp_worker_sha256": hp_worker_sha256,
        "r2_core_sha256": R2_SOURCE_SHA256,
        "r2_worker_sha256": r2_worker_sha256,
        "raw_job_sha256": context.raw_job_sha256,
        "canonical_job_sha256": canonical_job_sha256,
        "canonical_admitted_case_sha256": binding.canonical_admitted_case_sha256,
        "case_id": binding.case_id,
    }
    provenance = {
        "schema": "idt-lab-ordinary-provenance-1",
        "format_version": 1,
        "execution_class": "ORDINARY_NOT_CERTIFIED",
        "certified_authority_present": False,
        **provenance_binding,
        "package_sha256": context.package_sha256,
        "python_runtime_sha256": context.python_runtime_sha256,
        "dependency_lock_sha256": context.dependency_lock_sha256,
        "user_source_claims": dict(context.user_source_claims),
        "user_source_claims_status": "CLAIMED_UNVERIFIED",
        "operational_bindings_status": {
            name: "CALLER_CLAIMED_UNVERIFIED"
            for name in (
                "source_git_head",
                "package_sha256",
                "python_runtime_sha256",
                "dependency_lock_sha256",
                "runtime_manifest_sha256",
                "installed_wheel_sha256",
                "interpreter_sha256",
                "launcher_argv",
            )
        },
    }
    validate_ordinary_provenance(provenance)
    validate_run_meta(context.run_meta)
    if (
        context.run_meta.get("run_id") != context.run_id
        or context.run_meta.get("report_root") != str(context.report_root)
    ):
        raise T3IntegrationError("ordinary run metadata binding mismatch")

    children: list[dict[str, object]] = []

    def child_trace(role: str) -> Callable[[dict[str, object]], None]:
        def receive(record: dict[str, object]) -> None:
            children.append(
                {
                    "record_schema": "idt-lab-execution-child-1",
                    "role": role,
                    **record,
                }
            )
        return receive

    started = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    started_monotonic = time.monotonic()
    try:
        hp_protected = run_protected_bytes(
            context.hp_worker,
            preflight.hp_request,
            cwd=context.cwd,
            timeout_seconds=float(context.timeout_seconds),
            termination_grace_seconds=float(context.termination_grace_seconds),
            trace_sink=child_trace("HP"),
            python_executable=context.python_executable,
        )
        hp_response = parse_response(
            hp_protected.canonical_bytes,
            expected_instrument_id=HP_INSTRUMENT_ID,
            expected_input_sha256=binding.canonical_admitted_case_sha256,
            expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
        )
        hp_result = _validate_hp_response(
            binding,
            hp_response,
            observed_worker_sha256=_bounded_regular_sha256(context.hp_worker),
            expected_worker_sha256=hp_worker_sha256,
        )
        r2_protected = run_protected_bytes(
            context.r2_worker,
            preflight.r2_request,
            cwd=context.cwd,
            timeout_seconds=float(context.timeout_seconds),
            termination_grace_seconds=float(context.termination_grace_seconds),
            trace_sink=child_trace("R2"),
            python_executable=context.python_executable,
        )
        r2_response = parse_response(
            r2_protected.canonical_bytes,
            expected_instrument_id=R2_INSTRUMENT_ID,
            expected_input_sha256=binding.canonical_admitted_case_sha256,
            expected_core_sha256=R2_SOURCE_SHA256,
        )
        if _bounded_regular_sha256(context.r2_worker) != r2_worker_sha256:
            raise T3IntegrationError("R2 ordinary worker SHA-256 changed")
        r2_envelope, scientific_r2_result = _validate_ordinary_r2_response(
            binding,
            r2_response,
            observed_worker_sha256=_bounded_regular_sha256(context.r2_worker),
            expected_worker_sha256=r2_worker_sha256,
        )
        hp_projection = _hp_comparison_projection(hp_result)
        r2_projection = _r2_comparison_projection(scientific_r2_result)
        evidence = _comparison_input_from_validated_bindings(
            binding,
            hp_projection,
            r2_projection,
            provenance_ok=True,
            input_binding_ok=True,
        )
        outcome = compare_evidence(evidence)
    except SafeFailure as exc:
        status = "TIMEOUT" if exc.reason == "TIMEOUT" else "INSTRUMENT_ERROR"
        return _ordinary_failure(
            status,
            f"ORDINARY_TRANSPORT_{exc.reason}",
            children=tuple(children),
        )
    except Exception:
        return _ordinary_failure(
            "INSTRUMENT_ERROR",
            "ORDINARY_EXECUTION_FAILED",
            children=tuple(children),
        )

    terminal = _ordinary_terminal_evidence(children)
    if not (
        terminal.binding_ok
        and terminal.pins_ok
        and terminal.process_group_terminal
        and terminal.cleanup == "CONFIRMED"
    ):
        return _ordinary_failure(
            "INSTRUMENT_ERROR",
            "ORDINARY_EVIDENCE_INVALID",
            children=tuple(children),
        )
    terminal = _OrdinaryTerminalEvidence(
        binding_ok=True,
        pins_ok=True,
        all_required_intervals_valid=all(
            metric.interval is not None for metric in evidence.metrics.values()
        ),
        process_group_terminal=terminal.process_group_terminal,
        cleanup=terminal.cleanup,
    )
    result = _project_inactive_ordinary_result(
        binding,
        hp_result,
        r2_response.result,
        outcome,
        evidence=evidence,
        terminal=terminal,
        canonical_job_sha256=canonical_job_sha256,
        run_id=context.run_id,
        provenance_binding=provenance_binding,
        r2_projection=r2_projection,
        execution_mode="ORDINARY_PROTECTED_WORKERS",
    )
    instrument_results = {
        "schema": INSTRUMENT_RESULTS_SCHEMA,
        "format_version": 1,
        "report_id": result["report_id"],
        "run_id": result["run_id"],
        "case_id": result["case_id"],
        "input_binding": result["input_binding"],
        "provenance_binding": provenance_binding,
        "result_sha256": hashlib.sha256(canonical_json_bytes(result)).hexdigest(),
        "execution_class": "ORDINARY_NOT_CERTIFIED",
        "execution_mode": "ORDINARY_PROTECTED_WORKERS",
        "instruments": {
            "HP": {
                "instrument_id": HP_INSTRUMENT_ID,
                "core_sha256": HP_CORE_AGGREGATE_SHA256,
                "worker_sha256": hp_worker_sha256,
                "execution_status": "ORDINARY_RESPONSE_VALIDATED",
                "raw_result": hp_result,
            },
            "R2": {
                "instrument_id": R2_INSTRUMENT_ID,
                "core_sha256": R2_SOURCE_SHA256,
                "worker_sha256": r2_worker_sha256,
                "execution_status": "ORDINARY_RESPONSE_VALIDATED",
                "raw_result": r2_envelope,
            },
        },
    }
    ended = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    execution_log = {
        "schema": "idt-lab-execution-log-1",
        "format_version": 1,
        "report_id": result["report_id"],
        "run_id": context.run_id,
        "launcher_argv": list(context.launcher_argv),
        "cwd": str(context.cwd),
        "interpreter_sha256": context.interpreter_sha256,
        "source_git_head": context.source_git_head,
        "runtime_manifest_sha256": context.runtime_manifest_sha256,
        "installed_wheel_sha256": context.installed_wheel_sha256,
        "started_at_utc": started,
        "ended_at_utc": ended,
        "elapsed_monotonic_seconds": format(
            time.monotonic() - started_monotonic, ".17g"
        ),
        "launcher_stdout": _empty_execution_stream(),
        "launcher_stderr": _empty_execution_stream(),
        "launcher_os_exit_code": None,
        "launcher_evidence_status": "NOT_OBSERVED_CALLER_CLAIMED",
        "children": children,
        "comparator_status": outcome.status,
        "comparator_exit_code": outcome.exit_code,
        "terminal_state": "SUCCESS",
        "diagnostic": outcome.diagnostic,
    }
    try:
        create_sealed_ordinary_report(
            context.report_root,
            result=result,
            run_meta=context.run_meta,
            execution_log=execution_log,
            instrument_results=instrument_results,
            provenance=provenance,
        )
    except ReportingError as exc:
        if str(exc) == "REPORT_ROOT_EXISTS":
            return _ordinary_failure(
                "INSTRUMENT_ERROR",
                "REPORT_ROOT_EXISTS",
                children=tuple(children),
            )
        raise
    if verify_report_directory(context.report_root).status != "PASS":
        raise T3IntegrationError("ordinary report self-verification failed")
    return result


def _execute_stub_pair(
    job: dict[str, object],
    *,
    hp_stub: Callable[[dict[str, object]], dict[str, object]],
    r2_stub: Callable[[dict[str, object]], dict[str, object]],
    parent_state: _TrustedParentState,
) -> dict[str, object]:
    """Run injected stubs in-process; never invoke live entrypoints or transport."""

    binding = admit_and_bind_k9_job(job)
    projection = binding.canonical_projection_bytes
    input_hash = binding.canonical_admitted_case_sha256

    hp_request = build_request(
        projection,
        instrument_id=HP_INSTRUMENT_ID,
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    hp_response_bytes = process_hp_request(
        hp_request,
        actual_core_sha256=HP_CORE_AGGREGATE_SHA256,
        analyze_case=hp_stub,
    )
    hp_response = parse_response(
        hp_response_bytes,
        expected_instrument_id=HP_INSTRUMENT_ID,
        expected_input_sha256=input_hash,
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )

    r2_request = build_request(
        projection,
        instrument_id=R2_INSTRUMENT_ID,
        expected_core_sha256=R2_SOURCE_SHA256,
    )
    r2_response_bytes = process_r2_request(r2_request, run_case=r2_stub)
    r2_response = parse_response(
        r2_response_bytes,
        expected_instrument_id=R2_INSTRUMENT_ID,
        expected_input_sha256=input_hash,
        expected_core_sha256=R2_SOURCE_SHA256,
    )

    scientific_r2_result = r2_response.result.get("scientific_result")
    if type(scientific_r2_result) is not dict:
        raise T3IntegrationError("R2 scientific result is missing")
    hp_projection = _hp_comparison_projection(hp_response.result)
    r2_projection = _r2_comparison_projection(scientific_r2_result)
    evidence = _comparison_input(
        binding,
        hp_projection,
        r2_projection,
        parent_state,
    )
    outcome = compare_evidence(evidence)
    return _combined_result(
        binding,
        hp_response.result,
        r2_response.result,
        outcome,
        execution_mode="INJECTED_STUB_ONLY",
        hp_execution_status="STUB_RESPONSE_VALIDATED",
        r2_execution_status="STUB_RESPONSE_VALIDATED",
        evidence=evidence,
        r2_projection=r2_projection,
        canonical_job_sha256=hashlib.sha256(
            canonical_json_bytes(job)
        ).hexdigest(),
    )


__all__ = [
    "LIVE_LOCK_DIAGNOSTIC",
    "T3IntegrationError",
    "orchestrate_job",
]
