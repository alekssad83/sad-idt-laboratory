from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from idt_lab import t4_reporting as reporting
from idt_lab.canonical import canonical_json_bytes
from idt_lab.t4_reporting import (
    ReportingError,
    capture_and_seal_report,
    capture_bounded_launcher,
    create_sealed_ordinary_report,
    create_sealed_report,
    deterministic_report_markdown,
    expected_report_id,
    finalize_sealed_report,
    prepare_report_directory,
    validate_execution_child_record,
    validate_execution_log,
    validate_result,
    verify_report_directory,
)


EMPTY_SHA = hashlib.sha256(b"").hexdigest()
FAKE_LAUNCHER = Path(__file__).parent / "helpers" / "t4_fake_launcher.py"
EXAMPLE_PATH = Path(__file__).parents[1] / "examples" / "k9_synthetic.json"
SOURCE_ROOT = Path(__file__).parents[1] / "src"
SEALED_R2 = SOURCE_ROOT / "idt_lab" / "instrument_cards" / "r2-v3-ta-p1-sealed.json"


def _stream() -> dict[str, object]:
    return {
        "encoding": "base64", "data_base64": "", "captured_bytes": 0,
        "observed_bytes_lower_bound": 0, "sha256": EMPTY_SHA,
        "truncated": False,
    }


def _child(role: str) -> dict[str, object]:
    return {
        "record_schema": "idt-lab-execution-child-1", "role": role,
        "argv": ["/usr/bin/python3", "-I", f"/{role.lower()}-worker.py"],
        "cwd": "/private/tmp", "environment": {"LANG": "C", "LC_ALL": "C"},
        "started_at_utc": "2026-11-15T00:00:00Z",
        "ended_at_utc": "2026-11-15T00:00:01Z",
        "elapsed_monotonic_seconds": "1", "timeout_seconds": "900",
        "termination_grace_seconds": "0.5", "stdout": _stream(),
        "stderr": _stream(), "os_exit_code": 0, "timed_out": False,
        "overflow_stream": None,
        "cleanup": {"attempted": True, "outcome": "CONFIRMED",
                    "direct_child_reaped": True, "process_group_terminal": True,
                    "diagnostic": None},
        "terminal_state": "SUCCESS", "diagnostic": None,
    }


def _records(root: Path) -> tuple[dict[str, object], dict[str, object], dict[str, object]]:
    report_id = expected_report_id("1" * 64)
    binding = {"canonical_job_sha256": "1" * 64,
               "canonical_admitted_case_sha256": "2" * 64,
               "case_id": "TA-P1"}
    authority = {
        "authority_sha256": "3" * 64, "decision_id": "HD-TEST",
        "decision_sha256": "4" * 64, "source_git_head": "5" * 40,
        "installed_wheel_sha256": "6" * 64, "hp_core_sha256": "7" * 64,
        "hp_worker_sha256": "8" * 64, "r2_core_sha256": "9" * 64,
        "r2_worker_sha256": "a" * 64,
    }
    metric = {"hp_primary_50_exact": "1/1", "r2_lo_exact": "1/1",
              "r2_hi_exact": "1/1", "r2_lo_display": None,
              "r2_hi_display": None, "interval_representation": "EXACT",
              "criterion_3a": "PASS", "diagnostic": None}
    result = {
        "schema": "idt-lab-result-1", "format_version": "1.0",
        "report_id": report_id, "run_id": "run-1", "case_id": "TA-P1",
        "command": "reference", "status": "NOT_DEMONSTRATED", "exit_code": 1,
        "rule": "11", "diagnostic": "ADD1_NOT_CLOSED", "verified": False,
        "mode": None, "cm1_ok_ok_path": False,
        "execution_class": "SYNTHETIC_T4_FAKE_WORKERS",
        "execution_mode": "SYNTHETIC_T4_FAKE_WORKERS",
        "hp_exact_zero_check_complete": True, "add1_closed": False,
        "status_only_accepted": False, "r2_normative_status": "NON_NORMATIVE",
        "input_binding": binding, "authority_binding": authority,
        "metric_results": {"lambda": dict(metric), "A": dict(metric),
                           "chi2_per_dof": dict(metric)},
    }
    run_meta = {
        "schema": "idt-lab-run-meta-1", "format_version": 1,
        "report_id": report_id, "run_id": "run-1",
        "recorded_at_utc": "2026-11-15T00:00:02Z", "hostname": "synthetic",
        "report_root": str(root),
        "python": {"executable": "/usr/bin/python3", "resolved_executable": "/usr/bin/python3",
                   "executable_sha256": "4" * 64, "version": "3.12.14",
                   "implementation": "CPython", "implementation_version": "3.12.14",
                   "cache_tag": "cpython-312", "prefix": "/usr", "base_prefix": "/usr"},
        "platform": {"os_name": "posix", "sys_platform": "darwin", "system": "Darwin",
                     "release": "synthetic", "version": "synthetic", "machine": "x86_64"},
        "process": {"pid": 1, "uid": 501, "gid": 20, "cwd": "/private/tmp"},
    }
    execution = {
        "schema": "idt-lab-execution-log-1", "format_version": 1,
        "report_id": report_id, "run_id": "run-1",
        "launcher_argv": ["/usr/bin/python3", "-I", "/launcher.py"],
        "cwd": "/private/tmp", "interpreter_sha256": "4" * 64,
        "source_git_head": "5" * 40, "runtime_manifest_sha256": "b" * 64,
        "installed_wheel_sha256": "6" * 64,
        "started_at_utc": "2026-11-15T00:00:00Z",
        "ended_at_utc": "2026-11-15T00:00:02Z",
        "elapsed_monotonic_seconds": "2", "launcher_stdout": _stream(),
        "launcher_stderr": _stream(), "launcher_os_exit_code": 1,
        "children": [_child("HP"), _child("R2")],
        "comparator_status": "NOT_DEMONSTRATED", "comparator_exit_code": 1,
        "terminal_state": "COMPLETED", "diagnostic": "ADD1_NOT_CLOSED",
    }
    return result, run_meta, execution


def _instrument_results(result: dict[str, object]) -> dict[str, object]:
    authority = result["authority_binding"]
    assert isinstance(authority, dict)
    return {
        "schema": "idt-lab-instrument-results-1", "format_version": 1,
        "report_id": result["report_id"], "run_id": result["run_id"],
        "case_id": result["case_id"], "input_binding": result["input_binding"],
        "authority_binding": authority,
        "result_sha256": hashlib.sha256(canonical_json_bytes(result)).hexdigest(),
        "execution_class": result["execution_class"],
        "execution_mode": result["execution_mode"],
        "instruments": {
            "HP": {"instrument_id": "k9-hp-v0.4", "core_sha256": authority["hp_core_sha256"],
                   "worker_sha256": authority["hp_worker_sha256"],
                   "execution_status": "SYNTHETIC_RESPONSE_VALIDATED",
                   "raw_result": {"case_id": "TA-P1", "synthetic": True}},
            "R2": {"instrument_id": "r2-v3", "core_sha256": authority["r2_core_sha256"],
                   "worker_sha256": authority["r2_worker_sha256"],
                   "execution_status": "SYNTHETIC_RESPONSE_VALIDATED",
                   "raw_result": {"case_id": "TA-P1", "synthetic": True}},
        },
    }


def _ordinary_records(
    root: Path,
) -> tuple[
    dict[str, object], dict[str, object], dict[str, object],
    dict[str, object], dict[str, object],
]:
    authorized, run_meta, execution = _records(root)
    binding = authorized["input_binding"]
    assert isinstance(binding, dict)
    provenance_binding = {
        "source_git_head": "5" * 40,
        "hp_core_sha256": "7" * 64,
        "hp_worker_sha256": "8" * 64,
        "r2_core_sha256": "9" * 64,
        "r2_worker_sha256": "a" * 64,
        "raw_job_sha256": "0" * 64,
        "canonical_job_sha256": binding["canonical_job_sha256"],
        "canonical_admitted_case_sha256": binding["canonical_admitted_case_sha256"],
        "case_id": binding["case_id"],
    }
    result = {
        key: value
        for key, value in authorized.items()
        if key != "authority_binding"
    }
    result.update(
        {
            "command": "ordinary",
            "status": "ORDINARY_PASS",
            "exit_code": 0,
            "diagnostic": None,
            "execution_class": "ORDINARY_NOT_CERTIFIED",
            "execution_mode": "INACTIVE_ORDINARY_PROJECTION",
            "provenance_binding": provenance_binding,
            "certification_status": "NOT_CERTIFIED",
            "domain_status": "OK",
            "hp_self_check": True,
            "comparator_status": "NOT_DEMONSTRATED",
            "comparator_exit_code": 1,
            "comparator_rule": "11",
            "comparator_diagnostic": "ADD1_NOT_CLOSED",
        }
    )
    execution = dict(execution)
    execution["comparator_status"] = "NOT_DEMONSTRATED"
    execution["comparator_exit_code"] = 1
    execution["diagnostic"] = "ADD1_NOT_CLOSED"
    execution["launcher_os_exit_code"] = None
    execution["launcher_evidence_status"] = "NOT_OBSERVED_CALLER_CLAIMED"
    instruments = {
        "schema": "idt-lab-instrument-results-1",
        "format_version": 1,
        "report_id": result["report_id"],
        "run_id": result["run_id"],
        "case_id": result["case_id"],
        "input_binding": result["input_binding"],
        "provenance_binding": provenance_binding,
        "result_sha256": hashlib.sha256(canonical_json_bytes(result)).hexdigest(),
        "execution_class": "ORDINARY_NOT_CERTIFIED",
        "execution_mode": "INACTIVE_ORDINARY_PROJECTION",
        "instruments": {
            "HP": {
                "instrument_id": "k9-hp-v0.4",
                "core_sha256": provenance_binding["hp_core_sha256"],
                "worker_sha256": provenance_binding["hp_worker_sha256"],
                "execution_status": "ORDINARY_RESPONSE_VALIDATED",
                "raw_result": {"case_id": "TA-P1", "status": "OK"},
            },
            "R2": {
                "instrument_id": "r2-v3",
                "core_sha256": provenance_binding["r2_core_sha256"],
                "worker_sha256": provenance_binding["r2_worker_sha256"],
                "execution_status": "ORDINARY_RESPONSE_VALIDATED",
                "raw_result": {"case_id": "TA-P1", "status": "OK"},
            },
        },
    }
    provenance = {
        "schema": "idt-lab-ordinary-provenance-1",
        "format_version": 1,
        "execution_class": "ORDINARY_NOT_CERTIFIED",
        "certified_authority_present": False,
        **provenance_binding,
        "package_sha256": None,
        "python_runtime_sha256": None,
        "dependency_lock_sha256": None,
        "user_source_claims": {"dataset": "user supplied"},
        "user_source_claims_status": "CLAIMED_UNVERIFIED",
        "operational_bindings_status": {
            name: "CALLER_CLAIMED_UNVERIFIED"
            for name in (
                "source_git_head", "package_sha256", "python_runtime_sha256",
                "dependency_lock_sha256", "runtime_manifest_sha256",
                "installed_wheel_sha256", "interpreter_sha256", "launcher_argv",
            )
        },
    }
    return result, run_meta, execution, instruments, provenance


def _combined_result(result: dict[str, object]) -> dict[str, object]:
    instruments = _instrument_results(result)["instruments"]
    assert isinstance(instruments, dict)
    hp, r2 = instruments["HP"], instruments["R2"]
    assert isinstance(hp, dict) and isinstance(r2, dict)
    binding = result["input_binding"]
    assert isinstance(binding, dict)
    return {
        **result,
        "hp_core_sha256": hp["core_sha256"],
        "hp_execution_status": hp["execution_status"], "hp_result": hp["raw_result"],
        "hp_worker_sha256": hp["worker_sha256"],
        "input_sha256": binding["canonical_admitted_case_sha256"],
        "r2_core_sha256": r2["core_sha256"],
        "r2_execution_status": r2["execution_status"], "r2_result": r2["raw_result"],
        "r2_worker_sha256": r2["worker_sha256"],
    }


def test_certified_execution_log_rejects_ordinary_only_launcher_field(
    tmp_path: Path,
) -> None:
    _result, _run_meta, execution = _records(tmp_path / "certified")
    execution["launcher_evidence_status"] = "NOT_OBSERVED_CALLER_CLAIMED"
    with pytest.raises(ReportingError, match="EXECUTION_LOG_FIELDS_INVALID"):
        validate_execution_log(execution)


def _seal(
    root: Path, *, write: bool = True
) -> tuple[bytes, bytes, dict[str, object], dict[str, object], dict[str, object]]:
    result, run_meta, execution = _records(root)
    approval = {
        "approval_schema": "idt-lab-pre-run-approval-1", "decision_id": "HD-TEST",
        "approved_by": "Human", "approved_scope": "SYNTHETIC_T4_FAKE_WORKERS",
        "run_id": "run-1", "case_id": "TA-P1", "input_sha256": "2" * 64,
        "source_git_head": "5" * 40, "installed_wheel_sha256": "6" * 64,
        "launcher_sha256": "c" * 64, "timeout_seconds": "900",
        "termination_grace_seconds": "0.5", "run_once_no_retry": True,
        "add1_closed": False, "t3_accepted": False, "r2_normative": False,
        "verified_available": False, "limitations": ["SYNTHETIC_TEST_ONLY"],
    }
    approval_bytes = canonical_json_bytes(approval)
    p = lambda name: str(root / name)
    authority = {
        "add1_closed": False, "approval_path": p("APPROVAL.json"),
        "approval_sha256": hashlib.sha256(approval_bytes).hexdigest(),
        "approved_by": "Human", "authority_record_path": p("AUTHORITY_RECORD.json"),
        "authority_schema": "idt-t3-ta-p1-live-authority-4",
        "build_report_path": p("BUILD_REPORT.txt"), "build_report_sha256": "d" * 64,
        "case_id": "TA-P1", "core_path": p("r2_reference_v3.py"),
        "core_sha256": "9" * 64, "cwd": str(root), "decision_id": "HD-TEST",
        "decision_path": p("DECISION.md"), "decision_sha256": "4" * 64,
        "evidence_directory": p("EVIDENCE"), "execution_class": "SYNTHETIC_T4_FAKE_WORKERS",
        "guard_path": p("EVIDENCE/RUN_GUARD.json"), "hp_core_sha256": "7" * 64,
        "hp_source_root": p("hp-source"), "hp_worker_path": p("_hp_worker.py"),
        "hp_worker_sha256": "8" * 64,
        "import_origins": {"idt_lab": p("idt_lab/__init__.py"),
                           "idt_lab._hp_worker": p("idt_lab/_hp_worker.py"),
                           "idt_lab._r2_worker": p("idt_lab/_r2_worker.py"),
                           "r2_reference_v3": p("r2_reference_v3.py")},
        "input_path": p("TA-P1.input.json"), "input_sha256": "2" * 64,
        "installed_package_root": p("site-packages/idt_lab"),
        "installed_wheel_path": p("idt_lab.whl"), "installed_wheel_sha256": "6" * 64,
        "job_bytes_sha256": "1" * 64, "launcher_path": p("TRUSTED_LAUNCHER.py"),
        "launcher_sha256": "c" * 64, "live_scope": "SYNTHETIC_T4_FAKE_WORKERS",
        "one_shot_count": 1, "outcome_path": p("EVIDENCE/OUTCOME.json"),
        "python_executable": "/usr/bin/python3", "python_executable_link_target": "python3",
        "python_executable_sha256": "4" * 64, "python_resolved_executable": "/usr/bin/python3",
        "pyvenv_cfg_path": p("pyvenv.cfg"), "pyvenv_cfg_sha256": "f" * 64,
        "result_path": p("EVIDENCE/RESULT.json"), "run_id": "run-1",
        "run_root": str(root),
        "runtime_wheels": [{"name": "idt-lab", "path": p("idt_lab.whl"),
                            "sha256": "6" * 64, "version": "0.1.0"}],
        "sealed_result_path": p("sealed.json"), "sealed_result_sha256": "1" * 64,
        "site_packages_root": p("site-packages"), "source_git_head": "5" * 40,
        "termination_grace_seconds": "0.5", "timeout_seconds": "900",
        "venv_root": p("venv"), "verified_available": False,
        "worker_path": p("_r2_worker.py"), "worker_sha256": "a" * 64,
    }
    authority_bytes = canonical_json_bytes(authority)
    result["authority_binding"] = {
        "authority_sha256": hashlib.sha256(authority_bytes).hexdigest(),
        "decision_id": "HD-TEST", "decision_sha256": "4" * 64,
        "source_git_head": "5" * 40, "installed_wheel_sha256": "6" * 64,
        "hp_core_sha256": "7" * 64, "hp_worker_sha256": "8" * 64,
        "r2_core_sha256": "9" * 64, "r2_worker_sha256": "a" * 64,
    }
    if write:
        create_sealed_report(
            root, approval_bytes=approval_bytes, authority_bytes=authority_bytes,
            result=result, run_meta=run_meta, execution_log=execution,
            instrument_results=_instrument_results(result),
        )
    return approval_bytes, authority_bytes, result, run_meta, execution


def _approval_bytes() -> bytes:
    approval = {
        "approval_schema": "idt-lab-pre-run-approval-1", "decision_id": "HD-TEST",
        "approved_by": "Human", "approved_scope": "SYNTHETIC_T4_FAKE_WORKERS",
        "run_id": "run-1", "case_id": "TA-P1", "input_sha256": "2" * 64,
        "source_git_head": "5" * 40, "installed_wheel_sha256": "6" * 64,
        "launcher_sha256": "c" * 64, "timeout_seconds": "900",
        "termination_grace_seconds": "0.5", "run_once_no_retry": True,
        "add1_closed": False, "t3_accepted": False, "r2_normative": False,
        "verified_available": False, "limitations": ["SYNTHETIC_TEST_ONLY"],
    }
    return canonical_json_bytes(approval)


def test_fixed_fixture_authority_is_exactly_pinned_without_reinterpreting_v4(
    tmp_path: Path,
) -> None:
    approval_bytes, authority_bytes, result, _run_meta, _execution = _seal(
        tmp_path, write=False
    )
    approval = json.loads(approval_bytes)
    authority = json.loads(authority_bytes)
    authority.pop("sealed_result_path")
    authority.pop("sealed_result_sha256")
    authority.update(
        {
            "authority_schema": reporting.FIXED_FIXTURE_AUTHORITY_SCHEMA,
            "case_id": "TA-CONSTANT",
            "fixture_profile_sha256": reporting.FIXED_FIXTURE_PROFILE_SHA256,
            "fixture_set_sha256": reporting.FIXED_FIXTURE_SET_SHA256,
            "input_sha256": (
                "a47f1a670d182660d103d053e82f0bfda3e97cff3c6443bfbc6313ba9dae46fb"
            ),
            "job_bytes_sha256": (
                "5fa48cb3b6a0db75f11bcc9c1cb0c4d6f48efd5c1ababd220980e1afa24e7f41"
            ),
            "execution_class": "LIVE_QUALIFIED_HP_R2_T3",
            "live_scope": "FIXED_FIXTURE_HP_R2_T3",
            "timeout_seconds": "30",
        }
    )
    approval.update(
        {
            "approved_scope": authority["live_scope"],
            "case_id": authority["case_id"],
            "input_sha256": authority["input_sha256"],
            "timeout_seconds": authority["timeout_seconds"],
        }
    )
    approval_bytes = canonical_json_bytes(approval)
    authority["approval_sha256"] = hashlib.sha256(approval_bytes).hexdigest()
    authority_bytes = canonical_json_bytes(authority)
    result["execution_class"] = "LIVE_QUALIFIED_HP_R2_T3"
    result["execution_mode"] = "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3"
    result["input_binding"].update(
        {
            "case_id": authority["case_id"],
            "canonical_admitted_case_sha256": authority["input_sha256"],
            "canonical_job_sha256": authority["job_bytes_sha256"],
        }
    )
    result["authority_binding"]["authority_sha256"] = hashlib.sha256(
        authority_bytes
    ).hexdigest()

    reporting._validate_approval_authority(
        approval,
        authority,
        approval_bytes=approval_bytes,
        authority_bytes=authority_bytes,
        result=result,
    )

    for field in ("fixture_profile_sha256", "fixture_set_sha256"):
        forged = dict(authority)
        forged[field] = "0" * 64
        forged_bytes = canonical_json_bytes(forged)
        result["authority_binding"]["authority_sha256"] = hashlib.sha256(
            forged_bytes
        ).hexdigest()
        with pytest.raises(ReportingError, match="FIXED_FIXTURE_BINDING"):
            reporting._validate_approval_authority(
                approval,
                forged,
                approval_bytes=approval_bytes,
                authority_bytes=forged_bytes,
                result=result,
            )


def _rewrite_sums(root: Path) -> None:
    names = sorted(path.name for path in root.iterdir() if path.name != "SHA256SUMS")
    data = b"".join(
        f"{hashlib.sha256((root / name).read_bytes()).hexdigest()}  {name}\n".encode()
        for name in names
    )
    (root / "SHA256SUMS").write_bytes(data)


def _replace_payload_and_rehash(root: Path, name: str, data: bytes) -> None:
    (root / name).write_bytes(data)
    manifest_path = root / "REPORT_MANIFEST.json"
    manifest = json.loads(manifest_path.read_bytes())
    for record in manifest["artifacts"]:
        if record["name"] == name:
            record["size"] = len(data)
            record["sha256"] = hashlib.sha256(data).hexdigest()
            break
    else:
        raise AssertionError(f"manifest record missing for {name}")
    manifest_path.write_bytes(canonical_json_bytes(manifest))
    _rewrite_sums(root)


def _rebuild_manifest_and_sums(
    root: Path, result: dict[str, object]
) -> None:
    manifest_path = root / "REPORT_MANIFEST.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest.update({
        "report_id": result["report_id"],
        "run_id": result["run_id"],
        "case_id": result["case_id"],
        "input_binding": result["input_binding"],
        "authority_binding": result["authority_binding"],
    })
    for record in manifest["artifacts"]:
        payload = (root / record["name"]).read_bytes()
        record["size"] = len(payload)
        record["sha256"] = hashlib.sha256(payload).hexdigest()
    manifest_path.write_bytes(canonical_json_bytes(manifest))
    _rewrite_sums(root)


def _relabel_synthetic_report_as_live(root: Path) -> str:
    """Consistently reseal fixture bytes as LIVE without executing anything."""

    original_anchor = hashlib.sha256(
        (root / "SHA256SUMS").read_bytes()
    ).hexdigest()
    approval = json.loads((root / "APPROVAL.json").read_bytes())
    authority = json.loads((root / "AUTHORITY_RECORD.json").read_bytes())
    result = json.loads((root / "result.json").read_bytes())
    instruments = json.loads((root / "instrument_results.json").read_bytes())

    approval["approved_scope"] = "TA_P1_HP_R2_T3"
    approval["limitations"] = ["INTEGRITY_TEST_ONLY", "NO_LIVE_EXECUTION"]
    approval_bytes = canonical_json_bytes(approval)
    authority["approval_sha256"] = hashlib.sha256(approval_bytes).hexdigest()
    authority["execution_class"] = "LIVE_QUALIFIED_HP_R2_T3"
    authority["live_scope"] = "TA_P1_HP_R2_T3"
    authority_bytes = canonical_json_bytes(authority)

    result["execution_class"] = "LIVE_QUALIFIED_HP_R2_T3"
    result["execution_mode"] = "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3"
    result["authority_binding"]["authority_sha256"] = hashlib.sha256(
        authority_bytes
    ).hexdigest()

    instruments["authority_binding"] = result["authority_binding"]
    instruments["execution_class"] = result["execution_class"]
    instruments["execution_mode"] = result["execution_mode"]
    instruments["result_sha256"] = hashlib.sha256(
        canonical_json_bytes(result)
    ).hexdigest()
    for instrument in instruments["instruments"].values():
        instrument["execution_status"] = "LIVE_RESPONSE_VALIDATED"

    (root / "APPROVAL.json").write_bytes(approval_bytes)
    (root / "AUTHORITY_RECORD.json").write_bytes(authority_bytes)
    (root / "result.json").write_bytes(canonical_json_bytes(result))
    (root / "report.md").write_bytes(deterministic_report_markdown(result))
    (root / "instrument_results.json").write_bytes(
        canonical_json_bytes(instruments)
    )
    _rebuild_manifest_and_sums(root, result)
    return original_anchor


def _promote_scientific_status_and_reseal(root: Path) -> None:
    result = json.loads((root / "result.json").read_bytes())
    instruments = json.loads((root / "instrument_results.json").read_bytes())
    execution = json.loads((root / "execution_log.json").read_bytes())
    result.update({
        "status": "VERIFIED",
        "exit_code": 0,
        "verified": True,
        "add1_closed": True,
        "status_only_accepted": True,
        "r2_normative_status": "NORMATIVE",
    })
    execution["comparator_status"] = "VERIFIED"
    execution["comparator_exit_code"] = 0
    instruments["result_sha256"] = hashlib.sha256(
        canonical_json_bytes(result)
    ).hexdigest()
    (root / "result.json").write_bytes(canonical_json_bytes(result))
    (root / "report.md").write_bytes(deterministic_report_markdown(result))
    (root / "execution_log.json").write_bytes(canonical_json_bytes(execution))
    (root / "instrument_results.json").write_bytes(
        canonical_json_bytes(instruments)
    )
    _rebuild_manifest_and_sums(root, result)


def test_sealed_report_round_trip_and_create_only(tmp_path: Path) -> None:
    root = tmp_path / "report"
    _seal(root)
    verified = verify_report_directory(root)
    assert (verified.status, verified.exit_code, verified.diagnostic) == (
        "PASS", 0, "INTEGRITY_VERIFIED"
    )
    with pytest.raises(ReportingError, match="EXISTS"):
        _seal(root)


def test_approval_is_persisted_before_finalization(tmp_path: Path) -> None:
    root = tmp_path / "prepared"
    approval_bytes = _approval_bytes()
    prepare_report_directory(root, approval_bytes=approval_bytes)
    assert [path.name for path in root.iterdir()] == ["APPROVAL.json"]
    assert (root / "APPROVAL.json").read_bytes() == approval_bytes

    result, run_meta, execution = _records(root)
    execution["terminal_state"] = "INCOMPLETE"
    with pytest.raises(ReportingError, match="INCOMPLETE_EXECUTION_NOT_SEALABLE"):
        finalize_sealed_report(
            root, authority_bytes=b"{}\n", result=result,
            run_meta=run_meta, execution_log=execution,
            instrument_results=_instrument_results(result),
        )
    assert [path.name for path in root.iterdir()] == ["APPROVAL.json"]


def test_occupied_and_concurrent_report_roots_are_create_only(tmp_path: Path) -> None:
    occupied = tmp_path / "occupied"
    occupied.mkdir()
    with pytest.raises(ReportingError, match="REPORT_ROOT_EXISTS"):
        prepare_report_directory(occupied, approval_bytes=_approval_bytes())

    concurrent = tmp_path / "concurrent"
    def attempt() -> str:
        try:
            prepare_report_directory(concurrent, approval_bytes=_approval_bytes())
        except ReportingError as exc:
            return str(exc)
        return "CREATED"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = sorted(executor.map(lambda _item: attempt(), range(2)))
    assert outcomes == ["CREATED", "REPORT_ROOT_EXISTS"]
    assert (concurrent / "APPROVAL.json").read_bytes() == _approval_bytes()


def test_changed_extra_and_incomplete_reports_fail_closed(tmp_path: Path) -> None:
    changed = tmp_path / "changed"
    _seal(changed)
    (changed / "report.md").write_bytes(b"changed\n")
    assert verify_report_directory(changed).status == "FAIL"

    extra = tmp_path / "extra"
    _seal(extra)
    (extra / "extra.txt").write_bytes(b"extra")
    assert verify_report_directory(extra).status == "FAIL"

    incomplete = tmp_path / "incomplete"
    incomplete.mkdir()
    (incomplete / "result.json").write_bytes(b"{}\n")
    result = verify_report_directory(incomplete)
    assert (result.status, result.exit_code) == ("INDETERMINATE", 2)

    legacy = tmp_path / "legacy"
    legacy.mkdir()
    for name in ("RUN_GUARD.json", "RESULT.json", "OUTCOME.json"):
        (legacy / name).write_bytes(b"{}\n")
    result = verify_report_directory(legacy)
    assert (result.status, result.exit_code, result.diagnostic) == (
        "INDETERMINATE", 2, "LEGACY_LIMITED_EVIDENCE"
    )
    (legacy / "HUMAN_LIVE_APPROVAL_RECORD.txt").write_text(
        "post-execution preservation metadata\n", encoding="utf-8"
    )
    (legacy / "EXECUTION_LOG_GAP.txt").write_text(
        "historical process log unavailable\n", encoding="utf-8"
    )
    result = verify_report_directory(legacy)
    assert (result.status, result.diagnostic) == (
        "INDETERMINATE", "LEGACY_LIMITED_EVIDENCE"
    )

    partial_legacy = tmp_path / "partial-legacy"
    partial_legacy.mkdir()
    (partial_legacy / "RESULT.json").write_bytes(b"{}\n")
    result = verify_report_directory(partial_legacy)
    assert (result.status, result.diagnostic) == (
        "INDETERMINATE", "INCOMPLETE_NO_SHA256SUMS"
    )


@pytest.mark.parametrize(
    "name",
    ["result.json", "run_meta.json", "execution_log.json", "instrument_results.json"],
)
def test_noncanonical_product_json_fails_after_consistent_rehash(
    tmp_path: Path, name: str
) -> None:
    root = tmp_path / name.replace(".", "-")
    _seal(root)
    value = json.loads((root / name).read_bytes())
    noncanonical = json.dumps(
        value, allow_nan=False, ensure_ascii=False, indent=2, sort_keys=False
    ).encode("utf-8") + b"\n"
    assert noncanonical != canonical_json_bytes(value)
    _replace_payload_and_rehash(root, name, noncanonical)
    verified = verify_report_directory(root)
    assert (verified.status, verified.exit_code) == ("FAIL", 1)
    assert verified.diagnostic.endswith("_NONCANONICAL")


def test_report_verdict_text_tamper_fails_after_consistent_rehash(
    tmp_path: Path,
) -> None:
    root = tmp_path / "report-text-tamper"
    _seal(root)
    changed = (root / "report.md").read_bytes().replace(
        b"status=NOT_DEMONSTRATED", b"status=PASS"
    )
    _replace_payload_and_rehash(root, "report.md", changed)
    verified = verify_report_directory(root)
    assert (verified.status, verified.diagnostic) == (
        "FAIL", "REPORT_MARKDOWN_MISMATCH"
    )


def test_external_sha256_anchor_detects_consistent_internal_reseal(
    tmp_path: Path,
) -> None:
    root = tmp_path / "external-anchor"
    _seal(root)
    original_anchor = hashlib.sha256(
        (root / "SHA256SUMS").read_bytes()
    ).hexdigest()
    assert verify_report_directory(
        root, expected_sha256=original_anchor
    ).status == "PASS"

    run_meta = json.loads((root / "run_meta.json").read_bytes())
    run_meta["hostname"] = "consistent-local-reseal"
    _replace_payload_and_rehash(
        root, "run_meta.json", canonical_json_bytes(run_meta)
    )
    assert verify_report_directory(root).status == "PASS"
    anchored = verify_report_directory(root, expected_sha256=original_anchor)
    assert (anchored.status, anchored.diagnostic) == (
        "FAIL", "EXTERNAL_SHA256_MISMATCH"
    )


def test_external_sha256_anchor_rejects_invalid_hex(tmp_path: Path) -> None:
    root = tmp_path / "invalid-anchor"
    _seal(root)
    verified = verify_report_directory(root, expected_sha256="not-a-sha256")
    assert (verified.status, verified.diagnostic) == (
        "FAIL", "EXPECTED_SHA256_INVALID"
    )


def test_live_integrity_requires_matching_external_anchor(tmp_path: Path) -> None:
    root = tmp_path / "live-anchor-policy"
    _seal(root)
    original_synthetic_anchor = _relabel_synthetic_report_as_live(root)
    live_anchor = hashlib.sha256((root / "SHA256SUMS").read_bytes()).hexdigest()

    unanchored = verify_report_directory(root)
    assert (unanchored.status, unanchored.exit_code, unanchored.diagnostic) == (
        "INDETERMINATE", 2, "LIVE_EXTERNAL_ANCHOR_REQUIRED"
    )
    anchored = verify_report_directory(root, expected_sha256=live_anchor)
    assert (anchored.status, anchored.exit_code, anchored.diagnostic) == (
        "PASS", 0, "INTEGRITY_VERIFIED"
    )
    for wrong_anchor in ("0" * 64, original_synthetic_anchor):
        wrong = verify_report_directory(root, expected_sha256=wrong_anchor)
        assert (wrong.status, wrong.exit_code, wrong.diagnostic) == (
            "FAIL", 1, "EXTERNAL_SHA256_MISMATCH"
        )


@pytest.mark.parametrize("execution_class", ["SYNTHETIC", "LIVE"])
def test_scientific_status_promotion_fails_after_consistent_reseal(
    tmp_path: Path, execution_class: str
) -> None:
    root = tmp_path / f"forbidden-promotion-{execution_class.lower()}"
    _seal(root)
    if execution_class == "LIVE":
        _relabel_synthetic_report_as_live(root)
    _promote_scientific_status_and_reseal(root)
    anchor = hashlib.sha256((root / "SHA256SUMS").read_bytes()).hexdigest()

    for expected in (None, anchor):
        verified = verify_report_directory(root, expected_sha256=expected)
        assert (verified.status, verified.exit_code, verified.diagnostic) == (
            "FAIL", 1, "RESULT_SCIENTIFIC_STATUS_FORBIDDEN"
        )


def test_malformed_live_report_is_fail_without_anchor(tmp_path: Path) -> None:
    root = tmp_path / "malformed-live"
    _seal(root)
    _relabel_synthetic_report_as_live(root)
    _replace_payload_and_rehash(root, "result.json", b"{}\n")
    verified = verify_report_directory(root)
    assert (verified.status, verified.exit_code) == ("FAIL", 1)


def test_self_verification_anchors_exact_created_sums(tmp_path: Path) -> None:
    root = tmp_path / "live-self-verification"
    _seal(root)
    _relabel_synthetic_report_as_live(root)
    assert verify_report_directory(root).status == "INDETERMINATE"

    verified = reporting._self_verify_finalized_report(root)
    assert (verified.status, verified.exit_code, verified.diagnostic) == (
        "PASS", 0, "INTEGRITY_VERIFIED"
    )


def test_symlink_and_child_record_inconsistency_fail_closed(tmp_path: Path) -> None:
    root = tmp_path / "unsafe"
    _seal(root)
    (root / "report.md").unlink()
    (root / "report.md").symlink_to(root / "result.json")
    assert verify_report_directory(root).status == "FAIL"

    child = _child("HP")
    child["timed_out"] = True
    child["terminal_state"] = "SUCCESS"
    with pytest.raises(ReportingError, match="SUCCESS"):
        validate_execution_child_record(child)

    child = _child("HP")
    child["cleanup"] = dict(child["cleanup"], outcome="FAILED",
                            process_group_terminal=False,
                            diagnostic="PROCESS_GROUP_CLEANUP_FAILED")
    child["terminal_state"] = "INCOMPLETE"
    child["diagnostic"] = "PROCESS_GROUP_CLEANUP_FAILED"
    validate_execution_child_record(child)
    child["terminal_state"] = "SUCCESS"
    with pytest.raises(ReportingError, match="SUCCESS"):
        validate_execution_child_record(child)


def test_future_schema_is_indeterminate(tmp_path: Path) -> None:
    root = tmp_path / "future"
    _seal(root)
    manifest_path = root / "REPORT_MANIFEST.json"
    manifest = __import__("json").loads(manifest_path.read_bytes())
    manifest["schema"] = "idt-lab-report-manifest-2"
    manifest_path.write_bytes(canonical_json_bytes(manifest))
    _rewrite_sums(root)
    result = verify_report_directory(root)
    assert (result.status, result.exit_code, result.diagnostic) == (
        "INDETERMINATE", 2, "UNSUPPORTED_MANIFEST_SCHEMA"
    )


def test_duplicate_sums_and_symlink_component_fail_closed(tmp_path: Path) -> None:
    duplicate = tmp_path / "duplicate"
    _seal(duplicate)
    sums = duplicate / "SHA256SUMS"
    sums.write_bytes(sums.read_bytes() + sums.read_bytes().splitlines(keepends=True)[0])
    assert verify_report_directory(duplicate).status == "FAIL"

    real_parent = tmp_path / "real-parent"
    real_parent.mkdir()
    report = real_parent / "report"
    _seal(report)
    link_parent = tmp_path / "link-parent"
    link_parent.symlink_to(real_parent, target_is_directory=True)
    assert verify_report_directory(link_parent / "report").status == "FAIL"


def test_arbitrary_approval_is_rejected_before_root_creation(tmp_path: Path) -> None:
    root = tmp_path / "bad-approval"
    approval = __import__("json").loads(_approval_bytes())
    approval["approved_by"] = "arbitrary"
    with pytest.raises(ReportingError, match="APPROVAL_IDENTITY_INVALID"):
        prepare_report_directory(root, approval_bytes=canonical_json_bytes(approval))
    assert not root.exists()


def test_parent_capture_separates_success_and_os_failure(tmp_path: Path) -> None:
    success = capture_bounded_launcher(
        FAKE_LAUNCHER, cwd=tmp_path, timeout_seconds=3,
        termination_grace_seconds=0.5, synthetic_request={"mode": "success"},
    )
    assert success.response == {"status": "SYNTHETIC"}
    assert success.failure is None
    assert success.process_record["os_exit_code"] == 0
    assert success.process_record["terminal_state"] == "SUCCESS"

    failure = capture_bounded_launcher(
        FAKE_LAUNCHER, cwd=tmp_path, timeout_seconds=3,
        termination_grace_seconds=0.5, synthetic_request={"mode": "stderr"},
    )
    assert failure.response is None
    assert failure.failure == "CHILD_NONZERO_EXIT"
    assert failure.process_record["os_exit_code"] == 7
    assert failure.process_record["terminal_state"] == "CONTROLLED_FAILURE"


def test_parent_capture_is_bounded_on_launcher_overflow(tmp_path: Path) -> None:
    captured = capture_bounded_launcher(
        FAKE_LAUNCHER, cwd=tmp_path, timeout_seconds=3,
        termination_grace_seconds=0.5, synthetic_request={"mode": "overflow"},
    )
    assert captured.response is None
    assert captured.failure == "STDOUT_LIMIT_EXCEEDED"
    assert captured.process_record["stdout"]["captured_bytes"] == 65_536
    assert captured.process_record["stdout"]["truncated"] is True

    with pytest.raises(ReportingError, match="LAUNCHER_RESPONSE_NONCANONICAL"):
        capture_bounded_launcher(
            FAKE_LAUNCHER, cwd=tmp_path, timeout_seconds=3,
            termination_grace_seconds=0.5,
            synthetic_request={"mode": "noncanonical"},
        )


def test_product_path_captures_trusted_envelope_and_seals_report(
    tmp_path: Path,
) -> None:
    root = tmp_path / "product-report"
    approval, authority, result, run_meta, _execution = _seal(root, write=False)
    authority_value = json.loads(authority)
    executable = Path(sys.executable)
    executable_sha = hashlib.sha256(executable.read_bytes()).hexdigest()
    authority_value["python_executable"] = str(executable)
    authority_value["python_resolved_executable"] = str(executable.resolve())
    authority_value["python_executable_sha256"] = executable_sha
    authority_value["launcher_path"] = str(FAKE_LAUNCHER)
    authority_value["launcher_sha256"] = hashlib.sha256(
        FAKE_LAUNCHER.read_bytes()
    ).hexdigest()
    approval_value = json.loads(approval)
    approval_value["launcher_sha256"] = authority_value["launcher_sha256"]
    approval = canonical_json_bytes(approval_value)
    authority_value["approval_sha256"] = hashlib.sha256(approval).hexdigest()
    authority = canonical_json_bytes(authority_value)
    result["authority_binding"]["authority_sha256"] = hashlib.sha256(authority).hexdigest()
    envelope = {
        "schema": "idt-lab-trusted-launcher-output-1",
        "result": _combined_result(result),
        "children": [_child("HP"), _child("R2")],
    }
    verified = capture_and_seal_report(
        root,
        approval_bytes=approval,
        authority_bytes=authority,
        launcher=FAKE_LAUNCHER,
        cwd=tmp_path,
        timeout_seconds=3,
        termination_grace_seconds=0.5,
        run_meta=run_meta,
        interpreter_sha256=executable_sha,
        source_git_head="5" * 40,
        runtime_manifest_sha256="b" * 64,
        installed_wheel_sha256="6" * 64,
        synthetic_request={"mode": "envelope", "envelope": envelope},
    )
    assert (verified.status, verified.exit_code) == ("PASS", 0)
    assert verify_report_directory(root).status == "PASS"


def test_report_id_run_id_job_and_verdict_bindings_fail_closed(
    tmp_path: Path,
) -> None:
    root = tmp_path / "report-id"
    _approval, _authority, result, _run_meta, _execution = _seal(
        root, write=False
    )
    result["report_id"] = "0" * 16
    with pytest.raises(ReportingError, match="RESULT_REPORT_ID_INVALID"):
        validate_result(result)

    run_root = tmp_path / "run-mismatch"
    approval, authority, result, run_meta, execution = _seal(
        run_root, write=False
    )
    result["run_id"] = "wrong-run"
    run_meta["run_id"] = "wrong-run"
    execution["run_id"] = "wrong-run"
    with pytest.raises(ReportingError, match="RESULT_AUTHORITY_BINDING_MISMATCH"):
        create_sealed_report(
            run_root, approval_bytes=approval, authority_bytes=authority,
            result=result, run_meta=run_meta, execution_log=execution,
            instrument_results=_instrument_results(result),
        )

    job_root = tmp_path / "job-mismatch"
    approval, authority, result, run_meta, execution = _seal(
        job_root, write=False
    )
    result["input_binding"]["canonical_job_sha256"] = "e" * 64
    result["report_id"] = expected_report_id("e" * 64)
    with pytest.raises(ReportingError, match="RESULT_AUTHORITY_BINDING_MISMATCH"):
        create_sealed_report(
            job_root, approval_bytes=approval, authority_bytes=authority,
            result=result, run_meta=run_meta, execution_log=execution,
            instrument_results=_instrument_results(result),
        )

    verdict_root = tmp_path / "verdict-mismatch"
    approval, authority, result, run_meta, execution = _seal(
        verdict_root, write=False
    )
    execution["comparator_status"] = "PASS"
    create_sealed_report(
        verdict_root, approval_bytes=approval, authority_bytes=authority,
        result=result, run_meta=run_meta, execution_log=execution,
        instrument_results=_instrument_results(result),
    )
    verified = verify_report_directory(verdict_root)
    assert (verified.status, verified.diagnostic) == (
        "FAIL", "PRODUCT_VERDICT_MISMATCH"
    )


@pytest.mark.parametrize(
    ("execution_class", "execution_mode"),
    [
        ("SYNTHETIC_T4_FAKE_WORKERS", "SYNTHETIC_T4_FAKE_WORKERS"),
        ("LIVE_QUALIFIED_HP_R2_T3", "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3"),
    ],
)
def test_ordinary_pass_is_rejected_outside_ordinary_class_at_all_t4_entries(
    tmp_path: Path, execution_class: str, execution_mode: str,
) -> None:
    root = tmp_path / execution_class
    _seal(root)
    result = json.loads((root / "result.json").read_bytes())
    result.update({
        "status": "ORDINARY_PASS",
        "exit_code": 0,
        "execution_class": execution_class,
        "execution_mode": execution_mode,
    })

    with pytest.raises(ReportingError, match="RESULT_ORDINARY_STATUS_FORBIDDEN"):
        validate_result(result)
    with pytest.raises(ReportingError, match="RESULT_ORDINARY_STATUS_FORBIDDEN"):
        reporting.split_combined_result(_combined_result(result))

    _replace_payload_and_rehash(
        root, "result.json", canonical_json_bytes(result)
    )
    verified = verify_report_directory(root)
    assert (verified.status, verified.diagnostic) == (
        "FAIL", "RESULT_ORDINARY_STATUS_FORBIDDEN"
    )


def test_report_markdown_is_deterministic_across_local_metadata(
    tmp_path: Path,
) -> None:
    first = tmp_path / "first"
    second = tmp_path / "second"
    _seal(first)
    _seal(second)
    assert (first / "report.md").read_bytes() == (second / "report.md").read_bytes()
    assert str(first).encode() not in (first / "report.md").read_bytes()


def test_instrument_results_tamper_fails_after_consistent_rehash(
    tmp_path: Path,
) -> None:
    root = tmp_path / "instrument-tamper"
    _seal(root)
    artifact_path = root / "instrument_results.json"
    artifact = json.loads(artifact_path.read_bytes())
    artifact["result_sha256"] = "0" * 64
    artifact_bytes = canonical_json_bytes(artifact)
    artifact_path.write_bytes(artifact_bytes)
    manifest_path = root / "REPORT_MANIFEST.json"
    manifest = json.loads(manifest_path.read_bytes())
    for record in manifest["artifacts"]:
        if record["name"] == "instrument_results.json":
            record["size"] = len(artifact_bytes)
            record["sha256"] = hashlib.sha256(artifact_bytes).hexdigest()
    manifest_path.write_bytes(canonical_json_bytes(manifest))
    _rewrite_sums(root)
    verified = verify_report_directory(root)
    assert (verified.status, verified.diagnostic) == (
        "FAIL", "INSTRUMENT_RESULTS_BINDING_MISMATCH"
    )


def _write_synthetic_protocol_workers(root: Path) -> tuple[Path, Path]:
    hp = root / "hp_worker.py"
    r2 = root / "r2_worker.py"
    common = (
        "import hashlib,json,sys\n"
        f"sys.path.insert(0,{str(SOURCE_ROOT)!r})\n"
        "from idt_lab.canonical import canonical_json_bytes,parse_json_bytes\n"
        "from idt_lab.worker_protocol import parse_request,build_response\n"
        "request_bytes=sys.stdin.buffer.read()\n"
    )
    hp.write_text(
        common
        + "request=parse_request(request_bytes,expected_instrument_id='k9-hp-v0.4',expected_core_sha256='315b16af81bc9490b520a36b81a6ee8c31c30e15a441ee9024fc1a996540c155')\n"
        + "result={'case_id':'TA-P1','decimal_50_70_self_check':{'pass':True},'primary_50':{'diagnostics':{'exact_zero_check_complete':True,'mathematical_zero_status':'PROVEN_NONZERO','zero_chi2_proof':{'status':'PROVEN_NONZERO'}},'full_decimal':{'lambda':'2.9258644721378878670833273256087775733194463003409e-1','A':'1.0297700587539361862145281443907640997736788782112e2','chi2_per_dof':'2.6033011578962804437192408447836196414242200250697e-1'},'status':'OK'},'repeat_70':{'full_decimal':{},'status':'SYNTHETIC_NOT_USED'}}\n"
        + "sys.stdout.buffer.write(build_response(result,instrument_id='k9-hp-v0.4',input_sha256=request.input_sha256,core_sha256='315b16af81bc9490b520a36b81a6ee8c31c30e15a441ee9024fc1a996540c155'))\n",
        encoding="utf-8",
    )
    r2.write_text(
        common
        + "request=parse_request(request_bytes,expected_instrument_id='r2-v3',expected_core_sha256='76db9ce807f17f3954913db44d1e0a357395b285f900a58d4d4f7f042eb59c26')\n"
        + f"scientific=parse_json_bytes(open({str(SEALED_R2)!r},'rb').read())\n"
        + "result={'evidence_classification':'HISTORICAL_NON_NORMATIVE','raw_r2_result':scientific,'scientific_result':scientific,'scientific_result_sha256':hashlib.sha256(canonical_json_bytes(scientific)).hexdigest()}\n"
        + "sys.stdout.buffer.write(build_response(result,instrument_id='r2-v3',input_sha256=request.input_sha256,core_sha256='76db9ce807f17f3954913db44d1e0a357395b285f900a58d4d4f7f042eb59c26'))\n",
        encoding="utf-8",
    )
    return hp, r2


def test_true_end_to_end_fake_workers_real_combined_result_and_verify(
    tmp_path: Path,
) -> None:
    hp_worker, r2_worker = _write_synthetic_protocol_workers(tmp_path)
    job = json.loads(EXAMPLE_PATH.read_bytes())
    job_bytes = canonical_json_bytes(job)
    input_sha = "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e"
    run_id = "T4-SYNTHETIC-E2E"
    run_root = tmp_path / run_id
    evidence = run_root / "EVIDENCE"
    evidence.mkdir(parents=True)
    report_root = tmp_path / "sealed-report"
    approval, authority, _template, run_meta, _execution = _seal(report_root, write=False)
    approval_value = json.loads(approval)
    authority_value = json.loads(authority)
    executable = Path(sys.executable)
    executable_sha = hashlib.sha256(executable.read_bytes()).hexdigest()
    launcher_sha = hashlib.sha256(FAKE_LAUNCHER.read_bytes()).hexdigest()
    source_head = "fdf7475e99644ed4deac2f78984c76ef075947fa"
    wheel_sha = "6" * 64
    approval_value.update({
        "run_id": run_id, "input_sha256": input_sha,
        "source_git_head": source_head, "installed_wheel_sha256": wheel_sha,
        "launcher_sha256": launcher_sha,
    })
    approval = canonical_json_bytes(approval_value)
    authority_value.update({
        "approval_path": str(run_root / "APPROVAL.json"),
        "approval_sha256": hashlib.sha256(approval).hexdigest(),
        "authority_record_path": str(run_root / "AUTHORITY_RECORD.json"),
        "cwd": str(tmp_path), "decision_path": str(tmp_path / "decision.md"),
        "evidence_directory": str(evidence),
        "execution_class": "SYNTHETIC_T4_FAKE_WORKERS",
        "guard_path": str(evidence / "RUN_GUARD.json"),
        "hp_core_sha256": "315b16af81bc9490b520a36b81a6ee8c31c30e15a441ee9024fc1a996540c155",
        "hp_source_root": str(tmp_path), "hp_worker_path": str(hp_worker),
        "hp_worker_sha256": hashlib.sha256(hp_worker.read_bytes()).hexdigest(),
        "core_sha256": "76db9ce807f17f3954913db44d1e0a357395b285f900a58d4d4f7f042eb59c26",
        "input_sha256": input_sha, "job_bytes_sha256": hashlib.sha256(job_bytes).hexdigest(),
        "launcher_path": str(FAKE_LAUNCHER), "launcher_sha256": launcher_sha,
        "outcome_path": str(evidence / "OUTCOME.json"),
        "python_executable": str(executable),
        "python_resolved_executable": str(executable.resolve()),
        "python_executable_sha256": executable_sha,
        "result_path": str(evidence / "RESULT.json"), "run_id": run_id,
        "run_root": str(run_root), "source_git_head": source_head,
        "sealed_result_sha256": "2b3bbf5c48d0f79803a0d975ac87356e635777253587971f5ea426d3fd34cac7",
        "installed_wheel_sha256": wheel_sha,
        "worker_path": str(r2_worker),
        "worker_sha256": hashlib.sha256(r2_worker.read_bytes()).hexdigest(),
    })
    authority = canonical_json_bytes(authority_value)
    authority_sha = hashlib.sha256(authority).hexdigest()
    capability = {
        "authority_record_sha256": authority_sha,
        "decision_id": authority_value["decision_id"],
        "decision_sha256": authority_value["decision_sha256"],
        "run_id": run_id,
        "baseline_git_head": source_head, "installed_package_sha256": wheel_sha,
        "hp_core_sha256": authority_value["hp_core_sha256"],
        "hp_worker_sha256": authority_value["hp_worker_sha256"],
        "core_sha256": authority_value["core_sha256"],
        "worker_sha256": authority_value["worker_sha256"],
    }
    run_meta.update({"report_id": expected_report_id(hashlib.sha256(job_bytes).hexdigest()),
                     "run_id": run_id, "report_root": str(report_root)})
    run_meta["python"].update({"executable": str(executable),
                               "resolved_executable": str(executable.resolve()),
                               "executable_sha256": executable_sha})
    verified = capture_and_seal_report(
        report_root, approval_bytes=approval, authority_bytes=authority,
        launcher=FAKE_LAUNCHER, cwd=tmp_path, timeout_seconds=10,
        termination_grace_seconds=0.5, run_meta=run_meta,
        interpreter_sha256=executable_sha, source_git_head=source_head,
        runtime_manifest_sha256="b" * 64, installed_wheel_sha256=wheel_sha,
        synthetic_request={"mode": "true_e2e", "source_root": str(SOURCE_ROOT),
                           "capability": capability, "job": job,
                           "hp_worker": str(hp_worker),
                           "r2_worker": str(r2_worker), "cwd": str(tmp_path),
                           "timeout_seconds": 3.0,
                           "termination_grace_seconds": 0.5},
    )
    assert verified.status == "PASS"
    assert verify_report_directory(report_root).status == "PASS"
    assert (report_root / "instrument_results.json").is_file()
    sealed_result = json.loads((report_root / "result.json").read_bytes())
    sealed_instruments = json.loads(
        (report_root / "instrument_results.json").read_bytes()
    )
    sealed_authority = json.loads(
        (report_root / "AUTHORITY_RECORD.json").read_bytes()
    )
    for value in (sealed_result, sealed_instruments, sealed_authority):
        assert value["execution_class"] == "SYNTHETIC_T4_FAKE_WORKERS"
    assert sealed_result["execution_mode"] == "SYNTHETIC_T4_FAKE_WORKERS"
    assert sealed_instruments["execution_mode"] == "SYNTHETIC_T4_FAKE_WORKERS"


def test_ordinary_report_round_trip_exact_set_and_external_anchor(
    tmp_path: Path,
) -> None:
    root = tmp_path / "ordinary"
    result, run_meta, execution, instruments, provenance = _ordinary_records(root)
    create_sealed_ordinary_report(
        root, result=result, run_meta=run_meta, execution_log=execution,
        instrument_results=instruments, provenance=provenance,
    )
    assert {path.name for path in root.iterdir()} == {
        "result.json", "report.md", "run_meta.json", "execution_log.json",
        "instrument_results.json", "ORDINARY_PROVENANCE.json",
        "REPORT_MANIFEST.json", "SHA256SUMS",
    }
    assert not (root / "APPROVAL.json").exists()
    assert not (root / "AUTHORITY_RECORD.json").exists()
    anchor = hashlib.sha256((root / "SHA256SUMS").read_bytes()).hexdigest()
    verified = verify_report_directory(root, expected_sha256=anchor)
    assert (verified.status, verified.exit_code, verified.diagnostic) == (
        "PASS", 0, "INTEGRITY_VERIFIED"
    )
    assert json.loads((root / "result.json").read_bytes())["comparator_rule"] == "11"


def test_protected_ordinary_mode_is_integrity_only_and_certified_unchanged(
    tmp_path: Path,
) -> None:
    root = tmp_path / "ordinary-protected"
    result, run_meta, execution, instruments, provenance = _ordinary_records(root)
    result["execution_mode"] = "ORDINARY_PROTECTED_WORKERS"
    instruments["execution_mode"] = "ORDINARY_PROTECTED_WORKERS"
    instruments["result_sha256"] = hashlib.sha256(
        canonical_json_bytes(result)
    ).hexdigest()
    create_sealed_ordinary_report(
        root, result=result, run_meta=run_meta, execution_log=execution,
        instrument_results=instruments, provenance=provenance,
    )
    verified = verify_report_directory(root)
    assert (verified.status, verified.diagnostic) == (
        "PASS", "INTEGRITY_VERIFIED"
    )
    assert json.loads((root / "result.json").read_bytes())["verified"] is False

    certified = tmp_path / "certified"
    _seal(certified)
    certified_result = json.loads((certified / "result.json").read_bytes())
    assert certified_result["execution_mode"] == "SYNTHETIC_T4_FAKE_WORKERS"
    assert verify_report_directory(certified).status == "PASS"


def test_ordinary_consistent_reseal_is_caught_by_external_anchor_and_policy(
    tmp_path: Path,
) -> None:
    root = tmp_path / "ordinary"
    result, run_meta, execution, instruments, provenance = _ordinary_records(root)
    create_sealed_ordinary_report(
        root, result=result, run_meta=run_meta, execution_log=execution,
        instrument_results=instruments, provenance=provenance,
    )
    original_anchor = hashlib.sha256((root / "SHA256SUMS").read_bytes()).hexdigest()
    result["verified"] = True
    _replace_payload_and_rehash(root, "result.json", canonical_json_bytes(result))
    assert verify_report_directory(root).status == "FAIL"
    anchored = verify_report_directory(root, expected_sha256=original_anchor)
    assert (anchored.status, anchored.diagnostic) == (
        "FAIL", "EXTERNAL_SHA256_MISMATCH"
    )


@pytest.mark.parametrize(
    "target_class",
    ["LIVE_QUALIFIED_HP_R2_T3", "SYNTHETIC_T4_FAKE_WORKERS"],
)
def test_ordinary_coherent_class_relabel_is_rejected(
    tmp_path: Path, target_class: str,
) -> None:
    root = tmp_path / target_class
    result, run_meta, execution, instruments, provenance = _ordinary_records(root)
    create_sealed_ordinary_report(
        root, result=result, run_meta=run_meta, execution_log=execution,
        instrument_results=instruments, provenance=provenance,
    )
    result["execution_class"] = target_class
    result["execution_mode"] = (
        "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3"
        if target_class == "LIVE_QUALIFIED_HP_R2_T3"
        else "SYNTHETIC_T4_FAKE_WORKERS"
    )
    _replace_payload_and_rehash(root, "result.json", canonical_json_bytes(result))
    assert verify_report_directory(root).status == "FAIL"


@pytest.mark.parametrize(
    "source_class",
    ["SYNTHETIC_T4_FAKE_WORKERS", "LIVE_QUALIFIED_HP_R2_T3"],
)
def test_authorized_file_set_cannot_be_relabelled_ordinary(
    tmp_path: Path, source_class: str,
) -> None:
    root = tmp_path / source_class
    _seal(root)
    result = json.loads((root / "result.json").read_bytes())
    result["execution_class"] = "ORDINARY_NOT_CERTIFIED"
    result["execution_mode"] = "INACTIVE_ORDINARY_PROJECTION"
    _replace_payload_and_rehash(root, "result.json", canonical_json_bytes(result))
    assert verify_report_directory(root).status == "FAIL"


def test_ordinary_result_and_report_are_independent_of_run_metadata(
    tmp_path: Path,
) -> None:
    roots = (tmp_path / "one", tmp_path / "two")
    sealed: list[tuple[bytes, bytes]] = []
    for index, root in enumerate(roots, start=1):
        result, run_meta, execution, instruments, provenance = _ordinary_records(root)
        run_meta["hostname"] = f"host-{index}"
        run_meta["process"]["pid"] = index
        create_sealed_ordinary_report(
            root, result=result, run_meta=run_meta, execution_log=execution,
            instrument_results=instruments, provenance=provenance,
        )
        sealed.append(((root / "result.json").read_bytes(), (root / "report.md").read_bytes()))
    assert sealed[0] == sealed[1]
