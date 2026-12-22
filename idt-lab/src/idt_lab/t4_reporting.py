"""T4 sealed reporting and integrity-only verification.

This module never imports scientific cores, workers, the comparator, or the
live launcher.  PASS means byte and binding integrity only; it is not a
scientific or authorship claim.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import hashlib
import os
from pathlib import Path
import re
import stat
from typing import Mapping

from .canonical import canonical_json_bytes, parse_json_bytes


RESULT_SCHEMA = "idt-lab-result-1"
EXECUTION_LOG_SCHEMA = "idt-lab-execution-log-1"
CHILD_RECORD_SCHEMA = "idt-lab-execution-child-1"
RUN_META_SCHEMA = "idt-lab-run-meta-1"
MANIFEST_SCHEMA = "idt-lab-report-manifest-1"
APPROVAL_SCHEMA = "idt-lab-pre-run-approval-1"
AUTHORITY_V4_SCHEMA = "idt-t3-ta-p1-live-authority-4"
FIXED_FIXTURE_AUTHORITY_SCHEMA = "idt-lab-fixed-fixture-live-authority-1"
FIXED_FIXTURE_SET_SHA256 = (
    "f97a59a1cfabae18027ba96afb7880e43a0ba4ed132f2503d1ccca9c3c5f88da"
)
FIXED_FIXTURE_PROFILE_SHA256 = (
    "49a3f3c7555742e8132cc5424820549b4316520216b87b3d5b35c2e003500c8e"
)
INSTRUMENT_RESULTS_SCHEMA = "idt-lab-instrument-results-1"
ORDINARY_PROVENANCE_SCHEMA = "idt-lab-ordinary-provenance-1"

MAX_REPORT_FILES = 16
MAX_REPORT_FILE_BYTES = 16_777_216
MAX_REPORT_TOTAL_BYTES = 67_108_864
MAX_REPORT_NAME_BYTES = 255

_SHA256 = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_AUTHORIZED_EXPECTED_FILES = frozenset(
    {
        "APPROVAL.json",
        "AUTHORITY_RECORD.json",
        "result.json",
        "report.md",
        "run_meta.json",
        "execution_log.json",
        "instrument_results.json",
        "REPORT_MANIFEST.json",
        "SHA256SUMS",
    }
)
_AUTHORIZED_MANIFEST_PAYLOAD_FILES = _AUTHORIZED_EXPECTED_FILES - {
    "REPORT_MANIFEST.json",
    "SHA256SUMS",
}
_ORDINARY_EXPECTED_FILES = frozenset(
    {
        "result.json",
        "report.md",
        "run_meta.json",
        "execution_log.json",
        "instrument_results.json",
        "ORDINARY_PROVENANCE.json",
        "REPORT_MANIFEST.json",
        "SHA256SUMS",
    }
)
_ORDINARY_MANIFEST_PAYLOAD_FILES = _ORDINARY_EXPECTED_FILES - {
    "REPORT_MANIFEST.json",
    "SHA256SUMS",
}
_APPROVAL_KEYS = {
    "approval_schema", "decision_id", "approved_by", "approved_scope",
    "run_id", "case_id", "input_sha256", "source_git_head",
    "installed_wheel_sha256", "launcher_sha256", "timeout_seconds",
    "termination_grace_seconds", "run_once_no_retry", "add1_closed",
    "t3_accepted", "r2_normative", "verified_available", "limitations",
}
_AUTHORITY_KEYS = {
    "add1_closed", "approval_path", "approval_sha256", "approved_by",
    "authority_record_path", "authority_schema", "build_report_path",
    "build_report_sha256", "case_id", "core_path", "core_sha256", "cwd",
    "decision_id", "decision_path", "decision_sha256", "evidence_directory",
    "execution_class", "guard_path", "hp_core_sha256", "hp_source_root",
    "hp_worker_path", "hp_worker_sha256", "import_origins", "input_path",
    "input_sha256", "installed_package_root", "installed_wheel_path",
    "installed_wheel_sha256", "job_bytes_sha256", "launcher_path",
    "launcher_sha256", "live_scope", "one_shot_count", "outcome_path",
    "python_executable", "python_executable_link_target",
    "python_executable_sha256", "python_resolved_executable", "pyvenv_cfg_path",
    "pyvenv_cfg_sha256", "result_path", "run_id", "run_root", "runtime_wheels",
    "sealed_result_path", "sealed_result_sha256", "site_packages_root",
    "source_git_head", "termination_grace_seconds", "timeout_seconds",
    "venv_root", "verified_available", "worker_path", "worker_sha256",
}
_FIXED_FIXTURE_AUTHORITY_KEYS = (
    _AUTHORITY_KEYS - {"sealed_result_path", "sealed_result_sha256"}
) | {"fixture_profile_sha256", "fixture_set_sha256"}


def _authority_keys(authority: object) -> set[str]:
    if type(authority) is not dict:
        raise ReportingError("AUTHORITY_FIELDS_INVALID")
    schema = authority.get("authority_schema")
    if schema == AUTHORITY_V4_SCHEMA:
        return _AUTHORITY_KEYS
    if schema == FIXED_FIXTURE_AUTHORITY_SCHEMA:
        return _FIXED_FIXTURE_AUTHORITY_KEYS
    raise ReportingError("AUTHORITY_SCHEMA_INVALID")


@dataclass(frozen=True)
class VerificationResult:
    status: str
    exit_code: int
    diagnostic: str
    report_id: str | None = None
    run_id: str | None = None


@dataclass(frozen=True)
class LauncherCapture:
    response: Mapping[str, object] | None
    process_record: Mapping[str, object]
    failure: str | None


class ReportingError(ValueError):
    """The candidate report cannot be written or verified safely."""


def capture_bounded_launcher(
    launcher: Path,
    *,
    cwd: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
    synthetic_request: Mapping[str, object] | None = None,
    python_executable: Path | None = None,
    launcher_arguments: tuple[str, ...] = (),
) -> LauncherCapture:
    """Capture one launcher child through the existing bounded transport.

    The optional request exists only for synthetic tests. A production trusted
    launcher is self-contained and may ignore the canonical stdin record.
    """

    from .subprocess_safety import SafeFailure, run_protected_json

    traces: list[dict[str, object]] = []
    request = dict(
        synthetic_request or {"schema": "idt-lab-launcher-invocation-1"}
    )
    try:
        protected = run_protected_json(
            Path(launcher),
            request,
            cwd=Path(cwd),
            timeout_seconds=timeout_seconds,
            termination_grace_seconds=termination_grace_seconds,
            trace_sink=traces.append,
            python_executable=python_executable,
            script_arguments=launcher_arguments,
        )
        stdout_record = traces[0].get("stdout") if traces else None
        if type(stdout_record) is not dict:
            raise ReportingError("LAUNCHER_STDOUT_TRACE_MISSING")
        try:
            captured_stdout = base64.b64decode(
                stdout_record["data_base64"], validate=True
            )
        except Exception as exc:
            raise ReportingError("LAUNCHER_STDOUT_TRACE_INVALID") from exc
        if captured_stdout != protected.canonical_bytes:
            raise ReportingError("LAUNCHER_RESPONSE_NONCANONICAL")
        response: Mapping[str, object] | None = protected.value
        failure = None
    except SafeFailure as exc:
        response = None
        failure = exc.reason
    if len(traces) != 1:
        raise ReportingError("LAUNCHER_TERMINAL_TRACE_MISSING")
    return LauncherCapture(response, traces[0], failure)


def capture_and_seal_report(
    report_root: Path,
    *,
    approval_bytes: bytes,
    authority_bytes: bytes,
    launcher: Path,
    cwd: Path,
    timeout_seconds: float,
    termination_grace_seconds: float,
    run_meta: dict[str, object],
    interpreter_sha256: str,
    source_git_head: str,
    runtime_manifest_sha256: str,
    installed_wheel_sha256: str,
    synthetic_request: Mapping[str, object] | None = None,
) -> VerificationResult:
    """Run one trusted launcher child and seal its complete product evidence."""

    try:
        authority = parse_json_bytes(authority_bytes)
    except Exception as exc:
        raise ReportingError("AUTHORITY_MALFORMED") from exc
    if type(authority) is not dict or not _exact_keys(
        authority, _authority_keys(authority)
    ):
        raise ReportingError("AUTHORITY_FIELDS_INVALID")
    execution_class = authority["execution_class"]
    if execution_class not in _EXECUTION_CLASS_MODES:
        raise ReportingError("AUTHORITY_EXECUTION_CLASS_INVALID")
    if execution_class == "LIVE_QUALIFIED_HP_R2_T3" and synthetic_request is not None:
        raise ReportingError("LIVE_SYNTHETIC_REQUEST_FORBIDDEN")
    python_executable = Path(str(authority["python_executable"]))
    if not python_executable.is_absolute() or ".." in python_executable.parts:
        raise ReportingError("AUTHORITY_PYTHON_PATH_INVALID")
    try:
        resolved_python = python_executable.resolve(strict=True)
    except OSError as exc:
        raise ReportingError("AUTHORITY_PYTHON_UNAVAILABLE") from exc
    if str(resolved_python) != authority["python_resolved_executable"]:
        raise ReportingError("AUTHORITY_PYTHON_RESOLUTION_MISMATCH")
    if _sha256_regular_file(resolved_python) != authority["python_executable_sha256"]:
        raise ReportingError("AUTHORITY_PYTHON_SHA_MISMATCH")
    if interpreter_sha256 != authority["python_executable_sha256"]:
        raise ReportingError("INTERPRETER_AUTHORITY_BINDING_MISMATCH")
    authority_launcher = Path(str(authority["launcher_path"]))
    if Path(launcher) != authority_launcher:
        raise ReportingError("AUTHORITY_LAUNCHER_PATH_MISMATCH")
    if _sha256_regular_file(authority_launcher) != authority["launcher_sha256"]:
        raise ReportingError("AUTHORITY_LAUNCHER_SHA_MISMATCH")
    launcher_arguments = (
        (
            hashlib.sha256(authority_bytes).hexdigest(),
            str(authority["launcher_sha256"]),
        )
        if execution_class == "LIVE_QUALIFIED_HP_R2_T3"
        else ()
    )
    prepare_report_directory(report_root, approval_bytes=approval_bytes)
    capture = capture_bounded_launcher(
        launcher,
        cwd=cwd,
        timeout_seconds=timeout_seconds,
        termination_grace_seconds=termination_grace_seconds,
        synthetic_request=synthetic_request,
        python_executable=python_executable,
        launcher_arguments=launcher_arguments,
    )
    if capture.failure is not None or capture.response is None:
        raise ReportingError(f"LAUNCHER_CONTROLLED_FAILURE:{capture.failure}")
    envelope = capture.response
    if set(envelope) != {"schema", "result", "children"} or envelope.get("schema") != "idt-lab-trusted-launcher-output-1":
        raise ReportingError("LAUNCHER_ENVELOPE_INVALID")
    combined_result = envelope["result"]
    children = envelope["children"]
    if type(combined_result) is not dict or type(children) is not list:
        raise ReportingError("LAUNCHER_ENVELOPE_INVALID")
    result, instrument_results = split_combined_result(combined_result)
    if len(children) != 2:
        raise ReportingError("EXECUTION_CHILD_SET_INVALID")
    for child in children:
        validate_execution_child_record(child)
    if {child["role"] for child in children} != {"HP", "R2"}:
        raise ReportingError("EXECUTION_CHILD_SET_INVALID")
    process = capture.process_record
    execution_log = {
        "schema": EXECUTION_LOG_SCHEMA,
        "format_version": 1,
        "report_id": result.get("report_id"),
        "run_id": result.get("run_id"),
        "launcher_argv": process.get("argv"),
        "cwd": process.get("cwd"),
        "interpreter_sha256": interpreter_sha256,
        "source_git_head": source_git_head,
        "runtime_manifest_sha256": runtime_manifest_sha256,
        "installed_wheel_sha256": installed_wheel_sha256,
        "started_at_utc": process.get("started_at_utc"),
        "ended_at_utc": process.get("ended_at_utc"),
        "elapsed_monotonic_seconds": process.get("elapsed_monotonic_seconds"),
        "launcher_stdout": process.get("stdout"),
        "launcher_stderr": process.get("stderr"),
        "launcher_os_exit_code": process.get("os_exit_code"),
        "children": children,
        "comparator_status": result.get("status"),
        "comparator_exit_code": result.get("exit_code"),
        "terminal_state": "COMPLETED",
        "diagnostic": result.get("diagnostic"),
    }
    finalize_sealed_report(
        report_root,
        authority_bytes=authority_bytes,
        result=result,
        run_meta=run_meta,
        execution_log=execution_log,
        instrument_results=instrument_results,
    )
    verified = _self_verify_finalized_report(report_root)
    if verified.status != "PASS":
        raise ReportingError(f"SEALED_REPORT_READBACK_FAILED:{verified.diagnostic}")
    return verified


def _result(status: str, diagnostic: str, *, report_id: str | None = None,
            run_id: str | None = None) -> VerificationResult:
    codes = {"PASS": 0, "FAIL": 1, "INDETERMINATE": 2}
    return VerificationResult(status, codes[status], diagnostic, report_id, run_id)


def _is_sha(value: object) -> bool:
    return type(value) is str and _SHA256.fullmatch(value) is not None


def _sha256_regular_file(path: Path) -> str:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    except OSError as exc:
        raise ReportingError("AUTHORITY_PYTHON_UNAVAILABLE") from exc
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ReportingError("AUTHORITY_PYTHON_UNSAFE")
        digest = hashlib.sha256()
        while True:
            chunk = os.read(descriptor, 65_536)
            if not chunk:
                break
            digest.update(chunk)
        return digest.hexdigest()
    finally:
        os.close(descriptor)


def _bounded_string(value: object, *, maximum: int = 4096) -> bool:
    return type(value) is str and 0 < len(value) <= maximum


def _decimal_string(value: object, *, positive: bool) -> bool:
    if type(value) is not str or not value or len(value) > 128:
        return False
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    return number.is_finite() and (number > 0 if positive else number >= 0)


def _absolute_path(value: object) -> bool:
    return _bounded_string(value) and Path(value).is_absolute() and ".." not in Path(value).parts


def _exact_keys(value: object, keys: set[str]) -> bool:
    return type(value) is dict and set(value) == keys


def _validate_approval(value: object, *, approval_bytes: bytes) -> None:
    if not _exact_keys(value, _APPROVAL_KEYS):
        raise ReportingError("APPROVAL_FIELDS_INVALID")
    assert isinstance(value, dict)
    if value["approval_schema"] != APPROVAL_SCHEMA:
        raise ReportingError("APPROVAL_SCHEMA_INVALID")
    if canonical_json_bytes(value) != approval_bytes:
        raise ReportingError("APPROVAL_NONCANONICAL")
    for name in ("decision_id", "approved_scope", "run_id", "case_id"):
        if not _bounded_string(value[name], maximum=256):
            raise ReportingError("APPROVAL_IDENTITY_INVALID")
    if value["approved_by"] != "Human":
        raise ReportingError("APPROVAL_IDENTITY_INVALID")
    for name in ("input_sha256", "installed_wheel_sha256", "launcher_sha256"):
        if not _is_sha(value[name]):
            raise ReportingError("APPROVAL_SHA_INVALID")
    if (
        type(value["source_git_head"]) is not str
        or re.fullmatch(r"[0-9a-f]{40}", value["source_git_head"]) is None
    ):
        raise ReportingError("APPROVAL_HEAD_INVALID")
    if not _decimal_string(value["timeout_seconds"], positive=True) or not _decimal_string(
        value["termination_grace_seconds"], positive=False
    ):
        raise ReportingError("APPROVAL_LIMIT_INVALID")
    expected_policy = {
        "run_once_no_retry": True,
        "add1_closed": False,
        "t3_accepted": False,
        "r2_normative": False,
        "verified_available": False,
    }
    if any(value[name] is not expected for name, expected in expected_policy.items()):
        raise ReportingError("APPROVAL_POLICY_INVALID")
    limitations = value["limitations"]
    if (
        type(limitations) is not list
        or not limitations
        or any(not _bounded_string(item, maximum=1024) for item in limitations)
    ):
        raise ReportingError("APPROVAL_LIMITATIONS_INVALID")


_STREAM_KEYS = {
    "encoding", "data_base64", "captured_bytes", "observed_bytes_lower_bound",
    "sha256", "truncated",
}
_CLEANUP_KEYS = {
    "attempted", "outcome", "direct_child_reaped", "process_group_terminal",
    "diagnostic",
}
_CHILD_KEYS = {
    "record_schema", "role", "argv", "cwd", "environment", "started_at_utc",
    "ended_at_utc", "elapsed_monotonic_seconds", "timeout_seconds",
    "termination_grace_seconds", "stdout", "stderr", "os_exit_code",
    "timed_out", "overflow_stream", "cleanup", "terminal_state", "diagnostic",
}


def validate_execution_child_record(value: object) -> None:
    if not _exact_keys(value, _CHILD_KEYS):
        raise ReportingError("CHILD_FIELDS_INVALID")
    assert isinstance(value, dict)
    if value["record_schema"] != CHILD_RECORD_SCHEMA or value["role"] not in {"HP", "R2"}:
        raise ReportingError("CHILD_IDENTITY_INVALID")
    argv = value["argv"]
    if type(argv) is not list or not argv or any(not _bounded_string(item) for item in argv):
        raise ReportingError("CHILD_ARGV_INVALID")
    if not _absolute_path(value["cwd"]):
        raise ReportingError("CHILD_CWD_INVALID")
    if value["environment"] != {"LANG": "C", "LC_ALL": "C"}:
        raise ReportingError("CHILD_ENVIRONMENT_INVALID")
    incomplete = value["terminal_state"] == "INCOMPLETE"
    for name in ("started_at_utc",):
        if not _bounded_string(value[name], maximum=64) or not str(value[name]).endswith("Z"):
            raise ReportingError("CHILD_TIME_INVALID")
    if value["ended_at_utc"] is not None and (
        not _bounded_string(value["ended_at_utc"], maximum=64)
        or not str(value["ended_at_utc"]).endswith("Z")
    ):
        raise ReportingError("CHILD_TIME_INVALID")
    if value["ended_at_utc"] is None and not incomplete:
        raise ReportingError("CHILD_TIME_MISSING")
    if value["elapsed_monotonic_seconds"] is not None and not _decimal_string(
        value["elapsed_monotonic_seconds"], positive=False
    ):
        raise ReportingError("CHILD_ELAPSED_INVALID")
    if value["elapsed_monotonic_seconds"] is None and not incomplete:
        raise ReportingError("CHILD_ELAPSED_MISSING")
    if not _decimal_string(value["timeout_seconds"], positive=True) or not _decimal_string(
        value["termination_grace_seconds"], positive=False
    ):
        raise ReportingError("CHILD_LIMIT_INVALID")
    for name in ("stdout", "stderr"):
        stream = value[name]
        if not _exact_keys(stream, _STREAM_KEYS):
            raise ReportingError("CHILD_STREAM_FIELDS_INVALID")
        assert isinstance(stream, dict)
        if stream["encoding"] != "base64" or type(stream["truncated"]) is not bool:
            raise ReportingError("CHILD_STREAM_ENCODING_INVALID")
        if type(stream["captured_bytes"]) is not int or stream["captured_bytes"] < 0:
            raise ReportingError("CHILD_STREAM_COUNT_INVALID")
        if type(stream["observed_bytes_lower_bound"]) is not int or stream["observed_bytes_lower_bound"] < stream["captured_bytes"]:
            raise ReportingError("CHILD_STREAM_COUNT_INVALID")
        try:
            decoded = base64.b64decode(stream["data_base64"], validate=True)
        except Exception as exc:
            raise ReportingError("CHILD_STREAM_BASE64_INVALID") from exc
        if len(decoded) != stream["captured_bytes"] or hashlib.sha256(decoded).hexdigest() != stream["sha256"]:
            raise ReportingError("CHILD_STREAM_BINDING_INVALID")
        if (stream["observed_bytes_lower_bound"] != stream["captured_bytes"]) != stream["truncated"]:
            raise ReportingError("CHILD_STREAM_TRUNCATION_INVALID")
    if value["os_exit_code"] is not None and type(value["os_exit_code"]) is not int:
        raise ReportingError("CHILD_EXIT_INVALID")
    if value["os_exit_code"] is None and not incomplete:
        raise ReportingError("CHILD_EXIT_MISSING")
    if type(value["timed_out"]) is not bool or value["overflow_stream"] not in {None, "stdout", "stderr"}:
        raise ReportingError("CHILD_FAILURE_FLAGS_INVALID")
    cleanup = value["cleanup"]
    if not _exact_keys(cleanup, _CLEANUP_KEYS):
        raise ReportingError("CHILD_CLEANUP_FIELDS_INVALID")
    assert isinstance(cleanup, dict)
    if type(cleanup["attempted"]) is not bool or cleanup["outcome"] not in {"NOT_REQUIRED", "CONFIRMED", "FAILED"}:
        raise ReportingError("CHILD_CLEANUP_INVALID")
    for name in ("direct_child_reaped", "process_group_terminal"):
        if cleanup[name] is not None and type(cleanup[name]) is not bool:
            raise ReportingError("CHILD_CLEANUP_INVALID")
    if cleanup["diagnostic"] is not None and not _bounded_string(cleanup["diagnostic"]):
        raise ReportingError("CHILD_CLEANUP_INVALID")
    if value["terminal_state"] not in {"SUCCESS", "CONTROLLED_FAILURE", "INCOMPLETE"}:
        raise ReportingError("CHILD_TERMINAL_STATE_INVALID")
    if value["diagnostic"] is not None and not _bounded_string(value["diagnostic"]):
        raise ReportingError("CHILD_DIAGNOSTIC_INVALID")
    if value["overflow_stream"] is not None and not value[value["overflow_stream"]]["truncated"]:
        raise ReportingError("CHILD_OVERFLOW_INVALID")
    if value["terminal_state"] == "SUCCESS" and (
        value["os_exit_code"] != 0 or value["timed_out"] or value["overflow_stream"] is not None
        or cleanup["outcome"] != "CONFIRMED" or cleanup["direct_child_reaped"] is not True
        or cleanup["process_group_terminal"] is not True or value["diagnostic"] is not None
    ):
        raise ReportingError("CHILD_SUCCESS_NOT_PROVEN")
    if cleanup["outcome"] == "FAILED" and value["terminal_state"] != "INCOMPLETE":
        raise ReportingError("CHILD_CLEANUP_FAIL_NOT_INCOMPLETE")


_RUN_META_KEYS = {
    "schema", "format_version", "report_id", "run_id", "recorded_at_utc",
    "hostname", "report_root", "python", "platform", "process",
}
_PYTHON_KEYS = {
    "executable", "resolved_executable", "executable_sha256", "version",
    "implementation", "implementation_version", "cache_tag", "prefix", "base_prefix",
}
_PLATFORM_KEYS = {"os_name", "sys_platform", "system", "release", "version", "machine"}
_PROCESS_KEYS = {"pid", "uid", "gid", "cwd"}


def validate_run_meta(value: object) -> None:
    if not _exact_keys(value, _RUN_META_KEYS):
        raise ReportingError("RUN_META_FIELDS_INVALID")
    assert isinstance(value, dict)
    if value["schema"] != RUN_META_SCHEMA or value["format_version"] != 1:
        raise ReportingError("RUN_META_SCHEMA_INVALID")
    for name in ("report_id", "run_id", "hostname"):
        if not _bounded_string(value[name], maximum=256):
            raise ReportingError("RUN_META_IDENTITY_INVALID")
    if not _bounded_string(value["recorded_at_utc"], maximum=64) or not str(value["recorded_at_utc"]).endswith("Z"):
        raise ReportingError("RUN_META_TIME_INVALID")
    if not _absolute_path(value["report_root"]):
        raise ReportingError("RUN_META_ROOT_INVALID")
    python = value["python"]
    if not _exact_keys(python, _PYTHON_KEYS):
        raise ReportingError("RUN_META_PYTHON_FIELDS_INVALID")
    assert isinstance(python, dict)
    for name in _PYTHON_KEYS - {"executable_sha256"}:
        if not _bounded_string(python[name]):
            raise ReportingError("RUN_META_PYTHON_INVALID")
    for name in ("executable", "resolved_executable", "prefix", "base_prefix"):
        if not _absolute_path(python[name]):
            raise ReportingError("RUN_META_PYTHON_PATH_INVALID")
    if not _is_sha(python["executable_sha256"]):
        raise ReportingError("RUN_META_PYTHON_SHA_INVALID")
    platform = value["platform"]
    if not _exact_keys(platform, _PLATFORM_KEYS) or any(not _bounded_string(platform[name]) for name in _PLATFORM_KEYS):
        raise ReportingError("RUN_META_PLATFORM_INVALID")
    process = value["process"]
    if not _exact_keys(process, _PROCESS_KEYS):
        raise ReportingError("RUN_META_PROCESS_FIELDS_INVALID")
    assert isinstance(process, dict)
    if type(process["pid"]) is not int or process["pid"] <= 0 or not _absolute_path(process["cwd"]):
        raise ReportingError("RUN_META_PROCESS_INVALID")
    for name in ("uid", "gid"):
        if process[name] is not None and (type(process[name]) is not int or process[name] < 0):
            raise ReportingError("RUN_META_PROCESS_INVALID")


_AUTHORIZED_RESULT_KEYS = {
    "schema", "format_version", "report_id", "run_id", "case_id", "command",
    "status", "exit_code", "rule", "diagnostic", "verified", "mode",
    "cm1_ok_ok_path", "hp_exact_zero_check_complete", "add1_closed",
    "status_only_accepted", "r2_normative_status", "input_binding",
    "authority_binding", "metric_results", "execution_class", "execution_mode",
}
_ORDINARY_RESULT_KEYS = (
    _AUTHORIZED_RESULT_KEYS - {"authority_binding"}
) | {
    "provenance_binding", "certification_status", "domain_status",
    "hp_self_check", "comparator_status", "comparator_exit_code",
    "comparator_rule", "comparator_diagnostic",
}
_INPUT_BINDING_KEYS = {
    "canonical_job_sha256", "canonical_admitted_case_sha256", "case_id"
}
_AUTHORITY_BINDING_KEYS = {
    "authority_sha256", "decision_id", "decision_sha256", "source_git_head",
    "installed_wheel_sha256", "hp_core_sha256", "hp_worker_sha256",
    "r2_core_sha256", "r2_worker_sha256",
}
_PROVENANCE_BINDING_KEYS = {
    "source_git_head", "hp_core_sha256", "hp_worker_sha256",
    "r2_core_sha256", "r2_worker_sha256", "raw_job_sha256",
    "canonical_job_sha256", "canonical_admitted_case_sha256", "case_id",
}
_METRIC_KEYS = {
    "hp_primary_50_exact", "r2_lo_exact", "r2_hi_exact", "r2_lo_display",
    "r2_hi_display", "interval_representation", "criterion_3a", "diagnostic",
}
_COMBINED_RESULT_KEYS = _AUTHORIZED_RESULT_KEYS | {
    "hp_core_sha256", "hp_execution_status", "hp_result",
    "hp_worker_sha256", "input_sha256", "r2_core_sha256",
    "r2_execution_status", "r2_result", "r2_worker_sha256",
}
_AUTHORIZED_INSTRUMENT_RESULTS_KEYS = {
    "schema", "format_version", "report_id", "run_id", "case_id",
    "input_binding", "authority_binding", "result_sha256", "execution_class",
    "execution_mode", "instruments",
}
_ORDINARY_INSTRUMENT_RESULTS_KEYS = (
    _AUTHORIZED_INSTRUMENT_RESULTS_KEYS - {"authority_binding"}
) | {"provenance_binding"}
_INSTRUMENT_ENTRY_KEYS = {
    "instrument_id", "core_sha256", "worker_sha256", "execution_status",
    "raw_result",
}
_EXECUTION_CLASS_MODES = {
    "LIVE_QUALIFIED_HP_R2_T3": "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3",
    "SYNTHETIC_T4_FAKE_WORKERS": "SYNTHETIC_T4_FAKE_WORKERS",
}
_ORDINARY_EXECUTION_MODES = frozenset(
    {"INACTIVE_ORDINARY_PROJECTION", "ORDINARY_PROTECTED_WORKERS"}
)
_RESULT_STATUS_EXIT_CODES = {
    "ORDINARY_PASS": 0,
    "VERIFIED": 0,
    "FAIL": 1,
    "NOT_DEMONSTRATED": 1,
    "INVALID_INPUT": 2,
    "RESOURCE_LIMIT_EXCEEDED": 2,
    "REFERENCE_UNAVAILABLE": 2,
    "TIMEOUT": 2,
    "INSTRUMENT_ERROR": 2,
    "INSTRUMENT_INCONCLUSIVE": 2,
}


def expected_report_id(canonical_job_sha256: str) -> str:
    if not _is_sha(canonical_job_sha256):
        raise ReportingError("REPORT_ID_JOB_SHA_INVALID")
    identity = {
        "canonical_job_sha256": canonical_job_sha256,
        "format_version": "1.0",
        "reference_instrument_id": "r2-v3",
        "working_instrument_id": "k9-hp-v0.4",
    }
    return hashlib.sha256(canonical_json_bytes(identity)).hexdigest()[:16]


def split_combined_result(
    value: object,
) -> tuple[dict[str, object], dict[str, object]]:
    """Separate raw instrument evidence from the frozen result schema."""

    if type(value) is not dict or set(value) != _COMBINED_RESULT_KEYS:
        raise ReportingError("COMBINED_RESULT_FIELDS_INVALID")
    combined = value
    result = {name: combined[name] for name in _AUTHORIZED_RESULT_KEYS}
    validate_result(result)
    input_binding = result["input_binding"]
    authority = result["authority_binding"]
    assert isinstance(input_binding, dict)
    if combined["input_sha256"] != input_binding["canonical_admitted_case_sha256"]:
        raise ReportingError("INSTRUMENT_INPUT_BINDING_MISMATCH")
    if type(authority) is not dict:
        raise ReportingError("INSTRUMENT_AUTHORITY_BINDING_INVALID")
    for prefix in ("hp", "r2"):
        if combined[f"{prefix}_core_sha256"] != authority[f"{prefix}_core_sha256"]:
            raise ReportingError("INSTRUMENT_AUTHORITY_BINDING_MISMATCH")
        if combined[f"{prefix}_worker_sha256"] != authority[f"{prefix}_worker_sha256"]:
            raise ReportingError("INSTRUMENT_AUTHORITY_BINDING_MISMATCH")
        if type(combined[f"{prefix}_result"]) is not dict:
            raise ReportingError("INSTRUMENT_RAW_RESULT_INVALID")
        if not _bounded_string(combined[f"{prefix}_execution_status"], maximum=256):
            raise ReportingError("INSTRUMENT_EXECUTION_STATUS_INVALID")
    if not _bounded_string(combined["execution_mode"], maximum=256):
        raise ReportingError("INSTRUMENT_EXECUTION_MODE_INVALID")
    instrument_results = {
        "schema": INSTRUMENT_RESULTS_SCHEMA,
        "format_version": 1,
        "report_id": result["report_id"],
        "run_id": result["run_id"],
        "case_id": result["case_id"],
        "input_binding": result["input_binding"],
        "authority_binding": result["authority_binding"],
        "result_sha256": hashlib.sha256(canonical_json_bytes(result)).hexdigest(),
        "execution_class": combined["execution_class"],
        "execution_mode": combined["execution_mode"],
        "instruments": {
            "HP": {
                "instrument_id": "k9-hp-v0.4",
                "core_sha256": combined["hp_core_sha256"],
                "worker_sha256": combined["hp_worker_sha256"],
                "execution_status": combined["hp_execution_status"],
                "raw_result": combined["hp_result"],
            },
            "R2": {
                "instrument_id": "r2-v3",
                "core_sha256": combined["r2_core_sha256"],
                "worker_sha256": combined["r2_worker_sha256"],
                "execution_status": combined["r2_execution_status"],
                "raw_result": combined["r2_result"],
            },
        },
    }
    validate_instrument_results(instrument_results, result=result)
    return result, instrument_results


def validate_instrument_results(
    value: object, *, result: Mapping[str, object]
) -> None:
    ordinary = result.get("execution_class") == "ORDINARY_NOT_CERTIFIED"
    expected_keys = (
        _ORDINARY_INSTRUMENT_RESULTS_KEYS
        if ordinary
        else _AUTHORIZED_INSTRUMENT_RESULTS_KEYS
    )
    if not _exact_keys(value, expected_keys):
        raise ReportingError("INSTRUMENT_RESULTS_FIELDS_INVALID")
    assert isinstance(value, dict)
    if value["schema"] != INSTRUMENT_RESULTS_SCHEMA or value["format_version"] != 1:
        raise ReportingError("INSTRUMENT_RESULTS_SCHEMA_INVALID")
    for name in ("report_id", "run_id", "case_id"):
        if value[name] != result[name]:
            raise ReportingError("INSTRUMENT_RESULTS_IDENTITY_MISMATCH")
    binding_name = "provenance_binding" if ordinary else "authority_binding"
    if (
        value["input_binding"] != result["input_binding"]
        or value[binding_name] != result[binding_name]
        or value["result_sha256"]
        != hashlib.sha256(canonical_json_bytes(result)).hexdigest()
    ):
        raise ReportingError("INSTRUMENT_RESULTS_BINDING_MISMATCH")
    if (
        value["execution_class"] != result["execution_class"]
        or value["execution_mode"] != result["execution_mode"]
        or (
            value["execution_mode"] not in _ORDINARY_EXECUTION_MODES
            if ordinary
            else (
                _EXECUTION_CLASS_MODES.get(value["execution_class"])
                != value["execution_mode"]
            )
        )
    ):
        raise ReportingError("INSTRUMENT_EXECUTION_CLASS_MISMATCH")
    instruments = value["instruments"]
    if type(instruments) is not dict or set(instruments) != {"HP", "R2"}:
        raise ReportingError("INSTRUMENT_RESULTS_SET_INVALID")
    identity_binding = result[binding_name]
    assert isinstance(identity_binding, dict)
    expected_execution_status = (
        "ORDINARY_RESPONSE_VALIDATED"
        if ordinary
        else (
            "LIVE_RESPONSE_VALIDATED"
            if value["execution_class"] == "LIVE_QUALIFIED_HP_R2_T3"
            else "SYNTHETIC_RESPONSE_VALIDATED"
        )
    )
    identities = {"HP": ("k9-hp-v0.4", "hp"), "R2": ("r2-v3", "r2")}
    for role, (instrument_id, prefix) in identities.items():
        entry = instruments[role]
        if not _exact_keys(entry, _INSTRUMENT_ENTRY_KEYS):
            raise ReportingError("INSTRUMENT_RESULT_FIELDS_INVALID")
        assert isinstance(entry, dict)
        if (
            entry["instrument_id"] != instrument_id
            or entry["core_sha256"] != identity_binding[f"{prefix}_core_sha256"]
            or entry["worker_sha256"] != identity_binding[f"{prefix}_worker_sha256"]
            or entry["execution_status"] != expected_execution_status
            or type(entry["raw_result"]) is not dict
        ):
            raise ReportingError("INSTRUMENT_RESULT_BINDING_INVALID")
    if len(canonical_json_bytes(value)) > MAX_REPORT_FILE_BYTES:
        raise ReportingError("INSTRUMENT_RESULTS_SIZE_EXCEEDED")


def validate_result(value: object) -> None:
    ordinary = (
        type(value) is dict
        and value.get("execution_class") == "ORDINARY_NOT_CERTIFIED"
    )
    expected_keys = _ORDINARY_RESULT_KEYS if ordinary else _AUTHORIZED_RESULT_KEYS
    if not _exact_keys(value, expected_keys):
        raise ReportingError("RESULT_FIELDS_INVALID")
    assert isinstance(value, dict)
    if value["schema"] != RESULT_SCHEMA or value["format_version"] != "1.0":
        raise ReportingError("RESULT_SCHEMA_INVALID")
    for name in ("report_id", "run_id", "case_id", "command", "status", "rule", "r2_normative_status"):
        if not _bounded_string(value[name], maximum=256):
            raise ReportingError("RESULT_IDENTITY_INVALID")
    if type(value["exit_code"]) is not int or value["exit_code"] not in {0, 1, 2}:
        raise ReportingError("RESULT_EXIT_INVALID")
    if _RESULT_STATUS_EXIT_CODES.get(value["status"]) != value["exit_code"]:
        raise ReportingError("RESULT_STATUS_EXIT_MISMATCH")
    if value["diagnostic"] is not None and not _bounded_string(value["diagnostic"]):
        raise ReportingError("RESULT_DIAGNOSTIC_INVALID")
    for name in ("verified", "cm1_ok_ok_path", "add1_closed", "status_only_accepted"):
        if type(value[name]) is not bool:
            raise ReportingError("RESULT_BOOLEAN_INVALID")
    if value["mode"] is not None and not _bounded_string(value["mode"], maximum=128):
        raise ReportingError("RESULT_MODE_INVALID")
    if value["hp_exact_zero_check_complete"] is not None and type(value["hp_exact_zero_check_complete"]) is not bool:
        raise ReportingError("RESULT_ZERO_FLAG_INVALID")
    if (
        value["status"] == "VERIFIED"
        or value["verified"] is not False
        or value["add1_closed"] is not False
        or value["status_only_accepted"] is not False
        or value["r2_normative_status"] != "NON_NORMATIVE"
    ):
        raise ReportingError("RESULT_SCIENTIFIC_STATUS_FORBIDDEN")
    if not ordinary and value["status"] == "ORDINARY_PASS":
        raise ReportingError("RESULT_ORDINARY_STATUS_FORBIDDEN")
    if (
        ordinary and value["execution_mode"] not in _ORDINARY_EXECUTION_MODES
    ) or (
        not ordinary
        and _EXECUTION_CLASS_MODES.get(value["execution_class"])
        != value["execution_mode"]
    ):
        raise ReportingError("RESULT_EXECUTION_CLASS_MISMATCH")
    binding = value["input_binding"]
    if not _exact_keys(binding, _INPUT_BINDING_KEYS):
        raise ReportingError("RESULT_INPUT_BINDING_INVALID")
    assert isinstance(binding, dict)
    if binding["case_id"] != value["case_id"] or not _is_sha(binding["canonical_job_sha256"]) or not _is_sha(binding["canonical_admitted_case_sha256"]):
        raise ReportingError("RESULT_INPUT_BINDING_INVALID")
    if value["report_id"] != expected_report_id(binding["canonical_job_sha256"]):
        raise ReportingError("RESULT_REPORT_ID_INVALID")
    if ordinary:
        provenance = value["provenance_binding"]
        if not _exact_keys(provenance, _PROVENANCE_BINDING_KEYS):
            raise ReportingError("RESULT_PROVENANCE_BINDING_INVALID")
        assert isinstance(provenance, dict)
        for name in _PROVENANCE_BINDING_KEYS - {"source_git_head", "case_id"}:
            if not _is_sha(provenance[name]):
                raise ReportingError("RESULT_PROVENANCE_BINDING_INVALID")
        if (
            type(provenance["source_git_head"]) is not str
            or re.fullmatch(r"[0-9a-f]{40}", provenance["source_git_head"]) is None
            or provenance["case_id"] != value["case_id"]
            or provenance["canonical_job_sha256"]
            != binding["canonical_job_sha256"]
            or provenance["canonical_admitted_case_sha256"]
            != binding["canonical_admitted_case_sha256"]
            or value["certification_status"] != "NOT_CERTIFIED"
            or type(value["hp_self_check"]) is not bool
            or not _bounded_string(value["domain_status"], maximum=256)
            or not _bounded_string(value["comparator_status"], maximum=256)
            or type(value["comparator_exit_code"]) is not int
            or value["comparator_exit_code"] not in {0, 1, 2}
            or not _bounded_string(value["comparator_rule"], maximum=256)
            or (
                value["comparator_diagnostic"] is not None
                and not _bounded_string(value["comparator_diagnostic"])
            )
        ):
            raise ReportingError("RESULT_ORDINARY_POLICY_INVALID")
        ordinary_pass = (
            value["status"] == "ORDINARY_PASS"
            and value["exit_code"] == 0
        )
        exact_pass = (
            value["comparator_status"] == "NOT_DEMONSTRATED"
            and value["comparator_exit_code"] == 1
            and value["comparator_rule"] == "11"
            and value["comparator_diagnostic"] == "ADD1_NOT_CLOSED"
            and value["domain_status"] == "OK"
            and value["hp_self_check"] is True
        )
        if ordinary_pass and not exact_pass:
            raise ReportingError("RESULT_ORDINARY_PASS_INVALID")
    else:
        authority = value["authority_binding"]
        if not _exact_keys(authority, _AUTHORITY_BINDING_KEYS):
            raise ReportingError("RESULT_AUTHORITY_BINDING_INVALID")
        assert isinstance(authority, dict)
        for name in _AUTHORITY_BINDING_KEYS - {"decision_id", "source_git_head"}:
            if not _is_sha(authority[name]):
                raise ReportingError("RESULT_AUTHORITY_BINDING_INVALID")
        if not _bounded_string(authority["decision_id"], maximum=256) or type(authority["source_git_head"]) is not str or re.fullmatch(r"[0-9a-f]{40}", authority["source_git_head"]) is None:
            raise ReportingError("RESULT_AUTHORITY_BINDING_INVALID")
    metrics = value["metric_results"]
    if type(metrics) is not dict or set(metrics) != {"lambda", "A", "chi2_per_dof"}:
        raise ReportingError("RESULT_METRICS_INVALID")
    for record in metrics.values():
        if not _exact_keys(record, _METRIC_KEYS):
            raise ReportingError("RESULT_METRIC_FIELDS_INVALID")
        assert isinstance(record, dict)
        for name in ("hp_primary_50_exact", "r2_lo_exact", "r2_hi_exact", "r2_lo_display", "r2_hi_display", "diagnostic"):
            if record[name] is not None and not _bounded_string(record[name]):
                raise ReportingError("RESULT_METRIC_VALUE_INVALID")
        if record["interval_representation"] not in {None, "EXACT"}:
            raise ReportingError("RESULT_METRIC_REPRESENTATION_INVALID")
        if record["criterion_3a"] not in {None, "PASS", "FAIL", "NOT_DEMONSTRATED", "REFERENCE_UNAVAILABLE"}:
            raise ReportingError("RESULT_METRIC_DECISION_INVALID")
    if ordinary and value["status"] == "ORDINARY_PASS" and any(
        record["criterion_3a"] != "PASS" for record in metrics.values()
    ):
        raise ReportingError("RESULT_ORDINARY_PASS_INVALID")


_ORDINARY_PROVENANCE_KEYS = {
    "schema", "format_version", "execution_class",
    "certified_authority_present", "source_git_head", "package_sha256",
    "python_runtime_sha256", "dependency_lock_sha256", "hp_core_sha256",
    "hp_worker_sha256", "r2_core_sha256", "r2_worker_sha256",
    "raw_job_sha256", "canonical_job_sha256",
    "canonical_admitted_case_sha256", "case_id", "user_source_claims",
    "user_source_claims_status", "operational_bindings_status",
}


def validate_ordinary_provenance(value: object) -> None:
    if not _exact_keys(value, _ORDINARY_PROVENANCE_KEYS):
        raise ReportingError("ORDINARY_PROVENANCE_FIELDS_INVALID")
    assert isinstance(value, dict)
    if (
        value["schema"] != ORDINARY_PROVENANCE_SCHEMA
        or value["format_version"] != 1
        or value["execution_class"] != "ORDINARY_NOT_CERTIFIED"
        or value["certified_authority_present"] is not False
        or value["user_source_claims_status"] != "CLAIMED_UNVERIFIED"
        or type(value["source_git_head"]) is not str
        or re.fullmatch(r"[0-9a-f]{40}", value["source_git_head"]) is None
        or not _bounded_string(value["case_id"], maximum=256)
        or type(value["user_source_claims"]) is not dict
        or value["operational_bindings_status"] != {
            name: "CALLER_CLAIMED_UNVERIFIED"
            for name in (
                "source_git_head", "package_sha256", "python_runtime_sha256",
                "dependency_lock_sha256", "runtime_manifest_sha256",
                "installed_wheel_sha256", "interpreter_sha256", "launcher_argv",
            )
        }
    ):
        raise ReportingError("ORDINARY_PROVENANCE_POLICY_INVALID")
    required_hashes = {
        "hp_core_sha256", "hp_worker_sha256", "r2_core_sha256",
        "r2_worker_sha256", "raw_job_sha256", "canonical_job_sha256",
        "canonical_admitted_case_sha256",
    }
    optional_hashes = {
        "package_sha256", "python_runtime_sha256", "dependency_lock_sha256",
    }
    if any(not _is_sha(value[name]) for name in required_hashes) or any(
        value[name] is not None and not _is_sha(value[name])
        for name in optional_hashes
    ):
        raise ReportingError("ORDINARY_PROVENANCE_SHA_INVALID")
    if len(canonical_json_bytes(value["user_source_claims"])) > 65_536:
        raise ReportingError("ORDINARY_PROVENANCE_CLAIMS_TOO_LARGE")


_EXECUTION_KEYS = {
    "schema", "format_version", "report_id", "run_id", "launcher_argv", "cwd",
    "interpreter_sha256", "source_git_head", "runtime_manifest_sha256",
    "installed_wheel_sha256", "started_at_utc", "ended_at_utc",
    "elapsed_monotonic_seconds", "launcher_stdout", "launcher_stderr",
    "launcher_os_exit_code", "children", "comparator_status",
    "comparator_exit_code", "terminal_state", "diagnostic",
}
_ORDINARY_EXECUTION_KEYS = _EXECUTION_KEYS | {"launcher_evidence_status"}


def _validate_stream(stream: object) -> None:
    if not _exact_keys(stream, _STREAM_KEYS):
        raise ReportingError("EXECUTION_STREAM_FIELDS_INVALID")
    assert isinstance(stream, dict)
    try:
        decoded = base64.b64decode(stream["data_base64"], validate=True)
    except Exception as exc:
        raise ReportingError("EXECUTION_STREAM_BASE64_INVALID") from exc
    if (
        stream["encoding"] != "base64"
        or type(stream["captured_bytes"]) is not int
        or stream["captured_bytes"] < 0
        or type(stream["observed_bytes_lower_bound"]) is not int
        or stream["observed_bytes_lower_bound"] < stream["captured_bytes"]
        or type(stream["truncated"]) is not bool
        or len(decoded) != stream["captured_bytes"]
        or hashlib.sha256(decoded).hexdigest() != stream["sha256"]
        or ((stream["observed_bytes_lower_bound"] != stream["captured_bytes"]) != stream["truncated"])
    ):
        raise ReportingError("EXECUTION_STREAM_INVALID")


def validate_execution_log(value: object, *, ordinary: bool = False) -> None:
    if type(ordinary) is not bool:
        raise ReportingError("EXECUTION_LOG_MODE_INVALID")
    expected_keys = _ORDINARY_EXECUTION_KEYS if ordinary else _EXECUTION_KEYS
    if not _exact_keys(value, expected_keys):
        raise ReportingError("EXECUTION_LOG_FIELDS_INVALID")
    assert isinstance(value, dict)
    if value["schema"] != EXECUTION_LOG_SCHEMA or value["format_version"] != 1:
        raise ReportingError("EXECUTION_LOG_SCHEMA_INVALID")
    if ordinary and value["launcher_evidence_status"] not in {
        "OBSERVED", "NOT_OBSERVED_CALLER_CLAIMED"
    }:
        raise ReportingError("EXECUTION_LOG_LAUNCHER_EVIDENCE_INVALID")
    for name in ("report_id", "run_id", "comparator_status", "terminal_state"):
        if not _bounded_string(value[name], maximum=256):
            raise ReportingError("EXECUTION_LOG_IDENTITY_INVALID")
    argv = value["launcher_argv"]
    if type(argv) is not list or not argv or any(not _bounded_string(item) for item in argv):
        raise ReportingError("EXECUTION_LOG_ARGV_INVALID")
    if not _absolute_path(value["cwd"]):
        raise ReportingError("EXECUTION_LOG_CWD_INVALID")
    for name in ("interpreter_sha256", "runtime_manifest_sha256", "installed_wheel_sha256"):
        if not _is_sha(value[name]):
            raise ReportingError("EXECUTION_LOG_SHA_INVALID")
    if type(value["source_git_head"]) is not str or re.fullmatch(r"[0-9a-f]{40}", value["source_git_head"]) is None:
        raise ReportingError("EXECUTION_LOG_HEAD_INVALID")
    for name in ("started_at_utc", "ended_at_utc"):
        if value[name] is not None and (not _bounded_string(value[name], maximum=64) or not str(value[name]).endswith("Z")):
            raise ReportingError("EXECUTION_LOG_TIME_INVALID")
    if not _decimal_string(value["elapsed_monotonic_seconds"], positive=False):
        raise ReportingError("EXECUTION_LOG_ELAPSED_INVALID")
    _validate_stream(value["launcher_stdout"])
    _validate_stream(value["launcher_stderr"])
    for name in ("launcher_os_exit_code", "comparator_exit_code"):
        if value[name] is not None and type(value[name]) is not int:
            raise ReportingError("EXECUTION_LOG_EXIT_INVALID")
    if (
        ordinary
        and value["launcher_evidence_status"] == "NOT_OBSERVED_CALLER_CLAIMED"
        and value["launcher_os_exit_code"] is not None
    ):
        raise ReportingError("EXECUTION_LOG_LAUNCHER_EVIDENCE_INVALID")
    if value["diagnostic"] is not None and not _bounded_string(value["diagnostic"]):
        raise ReportingError("EXECUTION_LOG_DIAGNOSTIC_INVALID")
    children = value["children"]
    if type(children) is not list or len(children) != 2:
        raise ReportingError("EXECUTION_CHILD_SET_INVALID")
    for child in children:
        validate_execution_child_record(child)
    if {child["role"] for child in children} != {"HP", "R2"}:
        raise ReportingError("EXECUTION_CHILD_SET_INVALID")


def _validate_approval_authority(
    approval: object, authority: object, *, approval_bytes: bytes,
    authority_bytes: bytes, result: Mapping[str, object],
) -> None:
    _validate_approval(approval, approval_bytes=approval_bytes)
    if not _exact_keys(authority, _authority_keys(authority)):
        raise ReportingError("AUTHORITY_FIELDS_INVALID")
    assert isinstance(approval, dict) and isinstance(authority, dict)
    if authority["execution_class"] not in _EXECUTION_CLASS_MODES:
        raise ReportingError("AUTHORITY_EXECUTION_CLASS_INVALID")
    if canonical_json_bytes(authority) != authority_bytes:
        raise ReportingError("AUTHORITY_NONCANONICAL")
    approval_sha = hashlib.sha256(approval_bytes).hexdigest()
    authority_sha = hashlib.sha256(authority_bytes).hexdigest()
    if authority["approval_sha256"] != approval_sha:
        raise ReportingError("APPROVAL_SHA_MISMATCH")
    if approval["approved_by"] != "Human" or authority["approved_by"] != "Human":
        raise ReportingError("APPROVAL_IDENTITY_INVALID")
    matching = {
        "decision_id": "decision_id", "run_id": "run_id", "case_id": "case_id",
        "input_sha256": "input_sha256", "source_git_head": "source_git_head",
        "installed_wheel_sha256": "installed_wheel_sha256",
        "launcher_sha256": "launcher_sha256", "timeout_seconds": "timeout_seconds",
        "termination_grace_seconds": "termination_grace_seconds",
    }
    if any(approval[left] != authority[right] for left, right in matching.items()):
        raise ReportingError("APPROVAL_AUTHORITY_BINDING_MISMATCH")
    expected_scope = (
        "FIXED_FIXTURE_HP_R2_T3"
        if authority["authority_schema"] == FIXED_FIXTURE_AUTHORITY_SCHEMA
        else (
            "TA_P1_HP_R2_T3"
            if authority["execution_class"] == "LIVE_QUALIFIED_HP_R2_T3"
            else "SYNTHETIC_T4_FAKE_WORKERS"
        )
    )
    if authority["authority_schema"] == FIXED_FIXTURE_AUTHORITY_SCHEMA and (
        authority["execution_class"] != "LIVE_QUALIFIED_HP_R2_T3"
        or authority["fixture_set_sha256"] != FIXED_FIXTURE_SET_SHA256
        or authority["fixture_profile_sha256"] != FIXED_FIXTURE_PROFILE_SHA256
    ):
        raise ReportingError("AUTHORITY_FIXED_FIXTURE_BINDING_INVALID")
    if (
        approval["approved_scope"] != authority["live_scope"]
        or authority["live_scope"] != expected_scope
        or approval["run_once_no_retry"] is not True
        or authority["one_shot_count"] != 1
        or approval["add1_closed"] is not False
        or approval["t3_accepted"] is not False
        or approval["r2_normative"] is not False
        or approval["verified_available"] is not False
        or authority["add1_closed"] is not False
        or authority["verified_available"] is not False
        or type(approval["limitations"]) is not list
        or not approval["limitations"]
    ):
        raise ReportingError("APPROVAL_POLICY_INVALID")
    binding = result["authority_binding"]
    input_binding = result["input_binding"]
    assert isinstance(binding, dict) and isinstance(input_binding, dict)
    expected = {
        "authority_sha256": authority_sha,
        "decision_id": authority["decision_id"],
        "decision_sha256": authority["decision_sha256"],
        "source_git_head": authority["source_git_head"],
        "installed_wheel_sha256": authority["installed_wheel_sha256"],
        "hp_core_sha256": authority["hp_core_sha256"],
        "hp_worker_sha256": authority["hp_worker_sha256"],
        "r2_core_sha256": authority["core_sha256"],
        "r2_worker_sha256": authority["worker_sha256"],
    }
    if binding != expected or input_binding["case_id"] != authority["case_id"] or input_binding["canonical_admitted_case_sha256"] != authority["input_sha256"]:
        raise ReportingError("RESULT_AUTHORITY_BINDING_MISMATCH")
    if (
        result["run_id"] != authority["run_id"]
        or input_binding["canonical_job_sha256"] != authority["job_bytes_sha256"]
        or result["execution_class"] != authority["execution_class"]
        or _EXECUTION_CLASS_MODES.get(authority["execution_class"])
        != result["execution_mode"]
    ):
        raise ReportingError("RESULT_AUTHORITY_BINDING_MISMATCH")


def _open_directory(path: Path) -> int:
    if not path.is_absolute() or ".." in path.parts:
        raise ReportingError("UNSAFE_REPORT_PATH")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
    descriptor = os.open("/", flags)
    try:
        for component in path.parts[1:]:
            child = os.open(component, flags, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        return descriptor
    except BaseException:
        os.close(descriptor)
        raise


def _read_member(directory: int, name: str) -> bytes:
    descriptor = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=directory)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_REPORT_FILE_BYTES:
            raise ReportingError("REPORT_MEMBER_UNSAFE")
        chunks: list[bytes] = []
        remaining = metadata.st_size
        while remaining:
            chunk = os.read(descriptor, min(65_536, remaining))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        data = b"".join(chunks)
        if len(data) != metadata.st_size:
            raise ReportingError("REPORT_MEMBER_CHANGED")
        return data
    finally:
        os.close(descriptor)


def _member_names(directory: int) -> set[str]:
    names = set(os.listdir(directory))
    if len(names) > MAX_REPORT_FILES:
        raise ReportingError("REPORT_MEMBER_COUNT_EXCEEDED")
    for name in names:
        if not name or name in {".", ".."} or "/" in name or len(name.encode()) > MAX_REPORT_NAME_BYTES:
            raise ReportingError("REPORT_MEMBER_NAME_INVALID")
        metadata = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(metadata.st_mode):
            raise ReportingError("REPORT_MEMBER_UNSAFE")
    return names


def _parse_sums(data: bytes, expected_files: frozenset[str]) -> dict[str, str]:
    try:
        lines = data.decode("ascii").splitlines()
    except UnicodeError as exc:
        raise ReportingError("SHA256SUMS_INVALID") from exc
    result: dict[str, str] = {}
    for line in lines:
        if len(line) < 67 or line[64:66] != "  ":
            raise ReportingError("SHA256SUMS_INVALID")
        digest, name = line[:64], line[66:]
        if not _is_sha(digest) or name in result or name == "SHA256SUMS" or name not in expected_files:
            raise ReportingError("SHA256SUMS_INVALID")
        result[name] = digest
    if set(result) != expected_files - {"SHA256SUMS"}:
        raise ReportingError("SHA256SUMS_SET_MISMATCH")
    return result


def _verify_ordinary_contents(contents: Mapping[str, bytes]) -> VerificationResult:
    sums = _parse_sums(contents["SHA256SUMS"], _ORDINARY_EXPECTED_FILES)
    for name, digest in sums.items():
        if hashlib.sha256(contents[name]).hexdigest() != digest:
            raise ReportingError("SHA256_MISMATCH")
    parsed = {
        name: parse_json_bytes(contents[name])
        for name in (
            "result.json", "run_meta.json", "execution_log.json",
            "instrument_results.json", "ORDINARY_PROVENANCE.json",
            "REPORT_MANIFEST.json",
        )
    }
    for name, value in parsed.items():
        if canonical_json_bytes(value) != contents[name]:
            raise ReportingError(f"{name.upper().replace('.', '_')}_NONCANONICAL")
    result_value = parsed["result.json"]
    run_meta = parsed["run_meta.json"]
    execution = parsed["execution_log.json"]
    instruments = parsed["instrument_results.json"]
    provenance = parsed["ORDINARY_PROVENANCE.json"]
    manifest = parsed["REPORT_MANIFEST.json"]
    validate_result(result_value)
    validate_run_meta(run_meta)
    validate_execution_log(execution, ordinary=True)
    validate_instrument_results(instruments, result=result_value)
    validate_ordinary_provenance(provenance)
    if contents["report.md"] != deterministic_report_markdown(result_value):
        raise ReportingError("REPORT_MARKDOWN_MISMATCH")
    if execution["terminal_state"] == "INCOMPLETE":
        return _result(
            "INDETERMINATE", "INCOMPLETE_EXECUTION",
            report_id=result_value["report_id"], run_id=result_value["run_id"],
        )
    if set(manifest) != {
        "schema", "format_version", "report_id", "run_id", "case_id",
        "input_binding", "provenance_binding", "execution_class", "artifacts",
    }:
        raise ReportingError("MANIFEST_FIELDS_INVALID")
    if manifest["schema"] != MANIFEST_SCHEMA or manifest["format_version"] != 1:
        return _result("INDETERMINATE", "UNSUPPORTED_MANIFEST_SCHEMA")
    if manifest["execution_class"] != "ORDINARY_NOT_CERTIFIED":
        raise ReportingError("MANIFEST_EXECUTION_CLASS_MISMATCH")
    artifacts = manifest["artifacts"]
    if type(artifacts) is not list:
        raise ReportingError("MANIFEST_ARTIFACTS_INVALID")
    artifact_map: dict[str, dict[str, object]] = {}
    for item in artifacts:
        if type(item) is not dict or set(item) != {"name", "size", "sha256"}:
            raise ReportingError("MANIFEST_ARTIFACT_INVALID")
        name = item["name"]
        if name in artifact_map or name not in _ORDINARY_MANIFEST_PAYLOAD_FILES:
            raise ReportingError("MANIFEST_ARTIFACT_INVALID")
        if type(item["size"]) is not int or item["size"] < 0 or not _is_sha(item["sha256"]):
            raise ReportingError("MANIFEST_ARTIFACT_INVALID")
        artifact_map[name] = item
    if set(artifact_map) != _ORDINARY_MANIFEST_PAYLOAD_FILES:
        raise ReportingError("MANIFEST_ARTIFACT_SET_MISMATCH")
    for name, item in artifact_map.items():
        if (
            len(contents[name]) != item["size"]
            or hashlib.sha256(contents[name]).hexdigest() != item["sha256"]
        ):
            raise ReportingError("MANIFEST_ARTIFACT_BINDING_MISMATCH")
    report_id, run_id = manifest["report_id"], manifest["run_id"]
    if any(
        value.get("report_id") != report_id or value.get("run_id") != run_id
        for value in (result_value, run_meta, execution, instruments)
    ):
        raise ReportingError("CROSS_BINDING_MISMATCH")
    provenance_binding = {
        name: provenance[name] for name in _PROVENANCE_BINDING_KEYS
    }
    if (
        result_value["case_id"] != manifest["case_id"]
        or result_value["input_binding"] != manifest["input_binding"]
        or result_value["provenance_binding"] != manifest["provenance_binding"]
        or result_value["provenance_binding"] != provenance_binding
        or provenance["execution_class"] != result_value["execution_class"]
        or execution["source_git_head"] != provenance["source_git_head"]
        or execution.get("launcher_evidence_status")
        != "NOT_OBSERVED_CALLER_CLAIMED"
        or execution["comparator_status"] != result_value["comparator_status"]
        or execution["comparator_exit_code"] != result_value["comparator_exit_code"]
        or execution["diagnostic"] != result_value["comparator_diagnostic"]
    ):
        raise ReportingError("CROSS_BINDING_MISMATCH")
    return _result("PASS", "INTEGRITY_VERIFIED", report_id=report_id, run_id=run_id)


def verify_report_directory(
    path: Path, *, expected_sha256: str | None = None
) -> VerificationResult:
    """Verify one supported sealed report without importing scientific code."""

    if expected_sha256 is not None and not _is_sha(expected_sha256):
        return _result("FAIL", "EXPECTED_SHA256_INVALID")
    try:
        directory = _open_directory(Path(path))
    except Exception:
        return _result("FAIL", "REPORT_DIRECTORY_UNSAFE")
    try:
        try:
            names = _member_names(directory)
        except Exception:
            return _result("FAIL", "REPORT_MEMBER_UNSAFE")
        if "SHA256SUMS" not in names:
            if expected_sha256 is not None:
                return _result("FAIL", "EXTERNAL_SHA256SUMS_MISSING")
            legacy_names = {"RUN_GUARD.json", "RESULT.json", "OUTCOME.json"}
            if legacy_names.issubset(names):
                return _result("INDETERMINATE", "LEGACY_LIMITED_EVIDENCE")
            return _result("INDETERMINATE", "INCOMPLETE_NO_SHA256SUMS")
        if names not in {_AUTHORIZED_EXPECTED_FILES, _ORDINARY_EXPECTED_FILES}:
            return _result("FAIL", "REPORT_MEMBER_SET_MISMATCH")
        try:
            contents = {name: _read_member(directory, name) for name in names}
            if (
                expected_sha256 is not None
                and hashlib.sha256(contents["SHA256SUMS"]).hexdigest()
                != expected_sha256
            ):
                raise ReportingError("EXTERNAL_SHA256_MISMATCH")
            if sum(map(len, contents.values())) > MAX_REPORT_TOTAL_BYTES:
                raise ReportingError("REPORT_TOTAL_SIZE_EXCEEDED")
            if names == _ORDINARY_EXPECTED_FILES:
                return _verify_ordinary_contents(contents)
            sums = _parse_sums(contents["SHA256SUMS"], _AUTHORIZED_EXPECTED_FILES)
            for name, digest in sums.items():
                if hashlib.sha256(contents[name]).hexdigest() != digest:
                    raise ReportingError("SHA256_MISMATCH")
            manifest = parse_json_bytes(contents["REPORT_MANIFEST.json"])
            if type(manifest) is not dict or canonical_json_bytes(manifest) != contents["REPORT_MANIFEST.json"]:
                raise ReportingError("MANIFEST_NONCANONICAL")
            if set(manifest) != {"schema", "format_version", "report_id", "run_id", "case_id", "input_binding", "authority_binding", "artifacts"}:
                raise ReportingError("MANIFEST_FIELDS_INVALID")
            if manifest["schema"] != MANIFEST_SCHEMA or manifest["format_version"] != 1:
                return _result("INDETERMINATE", "UNSUPPORTED_MANIFEST_SCHEMA")
            artifacts = manifest["artifacts"]
            if type(artifacts) is not list:
                raise ReportingError("MANIFEST_ARTIFACTS_INVALID")
            artifact_map: dict[str, dict[str, object]] = {}
            for item in artifacts:
                if type(item) is not dict or set(item) != {"name", "size", "sha256"}:
                    raise ReportingError("MANIFEST_ARTIFACT_INVALID")
                name = item["name"]
                if name in artifact_map or name not in _AUTHORIZED_MANIFEST_PAYLOAD_FILES:
                    raise ReportingError("MANIFEST_ARTIFACT_INVALID")
                if type(item["size"]) is not int or item["size"] < 0 or not _is_sha(item["sha256"]):
                    raise ReportingError("MANIFEST_ARTIFACT_INVALID")
                artifact_map[name] = item
            if set(artifact_map) != _AUTHORIZED_MANIFEST_PAYLOAD_FILES:
                raise ReportingError("MANIFEST_ARTIFACT_SET_MISMATCH")
            for name, item in artifact_map.items():
                if len(contents[name]) != item["size"] or hashlib.sha256(contents[name]).hexdigest() != item["sha256"]:
                    raise ReportingError("MANIFEST_ARTIFACT_BINDING_MISMATCH")
            result_value = parse_json_bytes(contents["result.json"])
            run_meta = parse_json_bytes(contents["run_meta.json"])
            execution = parse_json_bytes(contents["execution_log.json"])
            instrument_results = parse_json_bytes(contents["instrument_results.json"])
            approval = parse_json_bytes(contents["APPROVAL.json"])
            authority = parse_json_bytes(contents["AUTHORITY_RECORD.json"])
            canonical_records = {
                "result.json": result_value,
                "run_meta.json": run_meta,
                "execution_log.json": execution,
                "instrument_results.json": instrument_results,
            }
            for name, value in canonical_records.items():
                if canonical_json_bytes(value) != contents[name]:
                    raise ReportingError(f"{name.upper().replace('.', '_')}_NONCANONICAL")
            validate_result(result_value)
            validate_run_meta(run_meta)
            validate_execution_log(execution)
            validate_instrument_results(instrument_results, result=result_value)
            if contents["report.md"] != deterministic_report_markdown(result_value):
                raise ReportingError("REPORT_MARKDOWN_MISMATCH")
            if execution["terminal_state"] == "INCOMPLETE":
                return _result(
                    "INDETERMINATE",
                    "INCOMPLETE_EXECUTION",
                    report_id=result_value["report_id"],
                    run_id=result_value["run_id"],
                )
            _validate_approval_authority(
                approval, authority,
                approval_bytes=contents["APPROVAL.json"],
                authority_bytes=contents["AUTHORITY_RECORD.json"],
                result=result_value,
            )
            report_id = manifest["report_id"]
            run_id = manifest["run_id"]
            if any(value.get("report_id") != report_id or value.get("run_id") != run_id for value in (result_value, run_meta, execution, instrument_results)):
                raise ReportingError("CROSS_BINDING_MISMATCH")
            if (
                execution["comparator_status"] != result_value["status"]
                or execution["comparator_exit_code"] != result_value["exit_code"]
            ):
                raise ReportingError("PRODUCT_VERDICT_MISMATCH")
            if result_value.get("case_id") != manifest["case_id"] or result_value.get("input_binding") != manifest["input_binding"] or result_value.get("authority_binding") != manifest["authority_binding"]:
                raise ReportingError("CROSS_BINDING_MISMATCH")
            if (
                result_value["execution_class"] == "LIVE_QUALIFIED_HP_R2_T3"
                and expected_sha256 is None
            ):
                return _result(
                    "INDETERMINATE",
                    "LIVE_EXTERNAL_ANCHOR_REQUIRED",
                    report_id=report_id,
                    run_id=run_id,
                )
            return _result("PASS", "INTEGRITY_VERIFIED", report_id=report_id, run_id=run_id)
        except ReportingError as exc:
            return _result("FAIL", str(exc))
        except Exception:
            return _result("FAIL", "REPORT_MALFORMED")
    finally:
        os.close(directory)


def deterministic_report_markdown(result: Mapping[str, object]) -> bytes:
    """Render only deterministic result fields."""

    if result.get("execution_class") == "ORDINARY_NOT_CERTIFIED":
        fields = (
            "report_id", "run_id", "case_id", "execution_class",
            "certification_status", "verified", "status", "exit_code",
            "domain_status", "hp_self_check", "comparator_status",
            "comparator_exit_code", "comparator_rule", "comparator_diagnostic",
        )
        lines = ["# IDT Laboratory 1.0 ordinary report", ""]
        lines.extend(f"{name}={result.get(name)}" for name in fields)
        metrics = result.get("metric_results")
        if isinstance(metrics, Mapping):
            for name in ("lambda", "A", "chi2_per_dof"):
                lines.append(
                    f"metric.{name}="
                    + canonical_json_bytes(metrics.get(name)).decode("utf-8")
                )
        lines.extend(
            (
                "integrity_scope=REPORT_BYTES_AND_BINDINGS_ONLY",
                "scientific_limitation=NOT_CERTIFIED_NOT_VERIFIED",
            )
        )
        return ("\n".join(lines) + "\n").encode("utf-8")
    fields = ("report_id", "run_id", "case_id", "status", "exit_code", "rule", "diagnostic", "verified")
    lines = ["# IDT Laboratory 1.0 report", ""]
    lines.extend(f"{name}={result.get(name)}" for name in fields)
    return ("\n".join(lines) + "\n").encode("utf-8")


def _write_exclusive(directory: int, name: str, data: bytes) -> None:
    descriptor = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    try:
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            if written <= 0:
                raise ReportingError("REPORT_SHORT_WRITE")
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if _read_member(directory, name) != data:
        raise ReportingError("REPORT_READBACK_MISMATCH")


def create_sealed_report(
    report_root: Path, *, approval_bytes: bytes, authority_bytes: bytes,
    result: dict[str, object], run_meta: dict[str, object],
    execution_log: dict[str, object], instrument_results: dict[str, object],
) -> None:
    """Synthetic convenience path: prepare then finalize without execution."""

    prepare_report_directory(report_root, approval_bytes=approval_bytes)
    finalize_sealed_report(
        report_root, authority_bytes=authority_bytes, result=result,
        run_meta=run_meta, execution_log=execution_log,
        instrument_results=instrument_results,
    )


def create_sealed_ordinary_report(
    report_root: Path, *, result: dict[str, object], run_meta: dict[str, object],
    execution_log: dict[str, object], instrument_results: dict[str, object],
    provenance: dict[str, object],
) -> None:
    """Create one inactive ordinary integrity report without live authority."""

    root = Path(report_root)
    if not root.is_absolute() or ".." in root.parts:
        raise ReportingError("UNSAFE_REPORT_PATH")
    validate_result(result)
    validate_run_meta(run_meta)
    validate_execution_log(execution_log, ordinary=True)
    validate_instrument_results(instrument_results, result=result)
    validate_ordinary_provenance(provenance)
    if result["execution_class"] != "ORDINARY_NOT_CERTIFIED":
        raise ReportingError("ORDINARY_EXECUTION_CLASS_REQUIRED")
    if execution_log["terminal_state"] == "INCOMPLETE":
        raise ReportingError("INCOMPLETE_EXECUTION_NOT_SEALABLE")
    provenance_binding = {
        name: provenance[name] for name in _PROVENANCE_BINDING_KEYS
    }
    if (
        result["provenance_binding"] != provenance_binding
        or execution_log["source_git_head"] != provenance["source_git_head"]
        or execution_log.get("launcher_evidence_status")
        != "NOT_OBSERVED_CALLER_CLAIMED"
        or execution_log["comparator_status"] != result["comparator_status"]
        or execution_log["comparator_exit_code"] != result["comparator_exit_code"]
        or execution_log["diagnostic"] != result["comparator_diagnostic"]
    ):
        raise ReportingError("ORDINARY_CROSS_BINDING_MISMATCH")
    try:
        os.mkdir(root, 0o700)
    except FileExistsError as exc:
        raise ReportingError("REPORT_ROOT_EXISTS") from exc
    directory = _open_directory(root)
    try:
        payloads = {
            "result.json": canonical_json_bytes(result),
            "report.md": deterministic_report_markdown(result),
            "run_meta.json": canonical_json_bytes(run_meta),
            "execution_log.json": canonical_json_bytes(execution_log),
            "instrument_results.json": canonical_json_bytes(instrument_results),
            "ORDINARY_PROVENANCE.json": canonical_json_bytes(provenance),
        }
        for name in sorted(payloads):
            _write_exclusive(directory, name, payloads[name])
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "format_version": 1,
            "report_id": result["report_id"],
            "run_id": result["run_id"],
            "case_id": result["case_id"],
            "input_binding": result["input_binding"],
            "provenance_binding": result["provenance_binding"],
            "execution_class": result["execution_class"],
            "artifacts": [
                {
                    "name": name, "size": len(payloads[name]),
                    "sha256": hashlib.sha256(payloads[name]).hexdigest(),
                }
                for name in sorted(payloads)
            ],
        }
        manifest_bytes = canonical_json_bytes(manifest)
        _write_exclusive(directory, "REPORT_MANIFEST.json", manifest_bytes)
        sealed = {**payloads, "REPORT_MANIFEST.json": manifest_bytes}
        sums = b"".join(
            f"{hashlib.sha256(sealed[name]).hexdigest()}  {name}\n".encode("ascii")
            for name in sorted(sealed)
        )
        _write_exclusive(directory, "SHA256SUMS", sums)
        os.fsync(directory)
    finally:
        os.close(directory)


def prepare_report_directory(report_root: Path, *, approval_bytes: bytes) -> None:
    """Create REPORT_ROOT and its immutable approval before any execution."""

    root = Path(report_root)
    if not root.is_absolute() or ".." in root.parts:
        raise ReportingError("UNSAFE_REPORT_PATH")
    try:
        approval = parse_json_bytes(approval_bytes)
    except Exception as exc:
        raise ReportingError("APPROVAL_MALFORMED") from exc
    _validate_approval(approval, approval_bytes=approval_bytes)
    try:
        os.mkdir(root, 0o700)
    except FileExistsError as exc:
        raise ReportingError("REPORT_ROOT_EXISTS") from exc
    directory = _open_directory(root)
    try:
        _write_exclusive(directory, "APPROVAL.json", approval_bytes)
        os.fsync(directory)
    finally:
        os.close(directory)


def finalize_sealed_report(
    report_root: Path, *, authority_bytes: bytes, result: dict[str, object],
    run_meta: dict[str, object], execution_log: dict[str, object],
    instrument_results: dict[str, object],
) -> None:
    """Finalize an exclusively prepared report; SHA256SUMS is always last."""

    root = Path(report_root)
    if not root.is_absolute() or ".." in root.parts:
        raise ReportingError("UNSAFE_REPORT_PATH")
    validate_result(result)
    validate_run_meta(run_meta)
    validate_execution_log(execution_log)
    validate_instrument_results(instrument_results, result=result)
    if execution_log["terminal_state"] == "INCOMPLETE":
        raise ReportingError("INCOMPLETE_EXECUTION_NOT_SEALABLE")
    try:
        authority = parse_json_bytes(authority_bytes)
    except Exception as exc:
        raise ReportingError("AUTHORITY_MALFORMED") from exc
    directory = _open_directory(root)
    try:
        if _member_names(directory) != {"APPROVAL.json"}:
            raise ReportingError("PREPARED_REPORT_STATE_INVALID")
        approval_bytes = _read_member(directory, "APPROVAL.json")
        approval = parse_json_bytes(approval_bytes)
        _validate_approval_authority(
            approval, authority, approval_bytes=approval_bytes,
            authority_bytes=authority_bytes, result=result,
        )
        payloads = {
            "AUTHORITY_RECORD.json": authority_bytes,
            "result.json": canonical_json_bytes(result),
            "report.md": deterministic_report_markdown(result),
            "run_meta.json": canonical_json_bytes(run_meta),
            "execution_log.json": canonical_json_bytes(execution_log),
            "instrument_results.json": canonical_json_bytes(instrument_results),
        }
        for name in sorted(payloads):
            _write_exclusive(directory, name, payloads[name])
        manifest_payloads = {"APPROVAL.json": approval_bytes, **payloads}
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "format_version": 1,
            "report_id": result["report_id"],
            "run_id": result["run_id"],
            "case_id": result["case_id"],
            "input_binding": result["input_binding"],
            "authority_binding": result["authority_binding"],
            "artifacts": [
                {"name": name, "size": len(manifest_payloads[name]), "sha256": hashlib.sha256(manifest_payloads[name]).hexdigest()}
                for name in sorted(manifest_payloads)
            ],
        }
        manifest_bytes = canonical_json_bytes(manifest)
        _write_exclusive(directory, "REPORT_MANIFEST.json", manifest_bytes)
        sealed = {
            **manifest_payloads,
            "REPORT_MANIFEST.json": manifest_bytes,
        }
        sums = b"".join(
            f"{hashlib.sha256(sealed[name]).hexdigest()}  {name}\n".encode("ascii")
            for name in sorted(sealed)
        )
        _write_exclusive(directory, "SHA256SUMS", sums)
        os.fsync(directory)
    finally:
        os.close(directory)


def _self_verify_finalized_report(report_root: Path) -> VerificationResult:
    """Verify exact created bytes without claiming external anchor provenance."""

    directory = _open_directory(Path(report_root))
    try:
        sums_sha256 = hashlib.sha256(_read_member(directory, "SHA256SUMS")).hexdigest()
    finally:
        os.close(directory)
    return verify_report_directory(report_root, expected_sha256=sums_sha256)


__all__ = [
    "APPROVAL_SCHEMA", "AUTHORITY_V4_SCHEMA", "CHILD_RECORD_SCHEMA",
    "FIXED_FIXTURE_AUTHORITY_SCHEMA",
    "EXECUTION_LOG_SCHEMA", "MANIFEST_SCHEMA", "RESULT_SCHEMA",
    "RUN_META_SCHEMA", "INSTRUMENT_RESULTS_SCHEMA", "ORDINARY_PROVENANCE_SCHEMA",
    "LauncherCapture", "ReportingError", "VerificationResult",
    "capture_and_seal_report", "capture_bounded_launcher", "create_sealed_report",
    "create_sealed_ordinary_report", "deterministic_report_markdown",
    "expected_report_id", "split_combined_result", "validate_instrument_results",
    "finalize_sealed_report", "prepare_report_directory",
    "validate_execution_child_record", "validate_execution_log",
    "validate_ordinary_provenance", "validate_result", "validate_run_meta",
    "verify_report_directory",
]
