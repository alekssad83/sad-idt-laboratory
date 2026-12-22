from __future__ import annotations

import hashlib
import py_compile
import json
from dataclasses import replace
from pathlib import Path
from fractions import Fraction
import sys
from types import MappingProxyType
import zipfile

import pytest

import idt_lab._r2_worker as r2_worker
import idt_lab._ordinary_hp_worker as ordinary_hp_worker
import idt_lab._ordinary_r2_worker as ordinary_r2_worker
import idt_lab.comparison as comparison
import idt_lab.t3_integration as t3_integration
from idt_lab.admitted_case import admit_and_bind_k9_job
from idt_lab.canonical import canonical_json_bytes
from idt_lab.cli import main
from idt_lab.t3_integration import (
    LIVE_LOCK_DIAGNOSTIC,
    T3IntegrationError,
    _PrivateOrdinaryContext,
    _OrdinaryTerminalEvidence,
    _TrustedParentState,
    _combined_result,
    _comparison_input,
    _execute_stub_pair,
    _execute_private_ordinary,
    _hp_comparison_projection,
    _preflight_inactive_ordinary_requests,
    _project_inactive_ordinary_result,
    _r2_comparison_projection,
    orchestrate_job,
)
from idt_lab.comparison import (
    CertifiedInterval,
    ComparisonInput,
    LaboratoryOutcome,
    MetricDecision,
    MetricEvidence,
    compare_evidence,
)
from idt_lab.t4_reporting import validate_result
from idt_lab.subprocess_safety import ProtectedResponse, SafeFailure
from idt_lab.worker_protocol import build_request, build_response, parse_request


def _job() -> dict[str, object]:
    return {
        "format_version": "1.0",
        "instrument_id": "k9-hp-v0.4",
        "input": {
            "case_id": "T3-SYNTHETIC",
            "metadata": {"t_unit": "s"},
            "t": ["0", "1", "2"],
            "y": [3, 2, 1],
        },
    }


def _ta_p1_job() -> dict[str, object]:
    return {
        "format_version": "1.0",
        "instrument_id": "k9-hp-v0.4",
        "input": {
            "case_id": "TA-P1",
            "metadata": {"t_unit": "day"},
            "t": ["0", "1", "2", "3"],
            "y": [100, 80, 60, 40],
        },
    }


def _ta_constant_job() -> dict[str, object]:
    return {
        "format_version": "1.0",
        "instrument_id": "k9-hp-v0.4",
        "input": {
            "case_id": "TA-CONSTANT",
            "metadata": {"t_unit": "dimensionless"},
            "t": ["0", "1", "2"],
            "y": [5, 5, 5],
        },
    }


def _hp_ok(_case: dict[str, object]) -> dict[str, object]:
    return {
        "primary_50": {
            "diagnostics": {
                "exact_zero_check_complete": True,
                "mathematical_zero_status": "PROVEN_NONZERO",
                "zero_chi2_proof": {"status": "PROVEN_NONZERO"},
            },
            "full_decimal": {"lambda": "1", "A": "1", "chi2_per_dof": "1"},
            "status": "OK",
        },
        "repeat_70": {"full_decimal": {"lambda": "1", "A": "1", "chi2_per_dof": "1"}, "status": "OK"},
        "decimal_50_70_self_check": {"pass": True},
    }


def _r2_ok(case: dict[str, object]) -> dict[str, object]:
    interval = {"lo_exact": "1/1", "hi_exact": "1/1"}
    return {
        "case_id": case["case_id"],
        "exact_fit_test": {"result": False},
        "lambda": dict(interval),
        "A": dict(interval),
        "chi2_per_dof": dict(interval),
        "status": "OK",
    }


def _hp_primary_50_result(case: dict[str, object]) -> dict[str, object]:
    diagnostics = {
        "exact_zero_check_complete": True,
        "mathematical_zero_status": "PROVEN_NONZERO",
        "zero_chi2_proof": {"status": "PROVEN_NONZERO"},
    }
    return {
        "case_id": case["case_id"],
        "decimal_50_70_self_check": {"pass": True},
        "primary_50": {
            "diagnostics": diagnostics,
            "full_decimal": {
                "lambda": "1.0",
                "A": "1.0",
                "chi2_per_dof": "1.0",
            },
            "status": "OK",
        },
        "repeat_70": {
            "full_decimal": {
                "lambda": "9.0",
                "A": "9.0",
                "chi2_per_dof": "9.0",
            },
            "status": "OK",
        },
    }


def _r2_scientific_result(case: dict[str, object]) -> dict[str, object]:
    interval = {"lo_exact": "1/1", "hi_exact": "1/1"}
    return {
        "case_id": case["case_id"],
        "exact_fit_test": {"result": False},
        "lambda": dict(interval),
        "A": dict(interval),
        "chi2_per_dof": dict(interval),
        "status": "OK",
    }


def _raw_r2_zero_evidence(
    status: str,
    exact_fit_result: bool | None,
    *,
    chi2_lo: str = "1/1",
    chi2_hi: str = "1/1",
) -> dict[str, object]:
    interval = {"lo_exact": "1/1", "hi_exact": "1/1"}
    return {
        "case_id": "T3-SYNTHETIC",
        "exact_fit_test": {"result": exact_fit_result},
        "lambda": dict(interval),
        "A": dict(interval),
        "chi2_per_dof": {"lo_exact": chi2_lo, "hi_exact": chi2_hi},
        "status": status,
    }


def _projected_outcome(
    raw_r2: dict[str, object],
    *,
    hp_zero_complete: bool = True,
) -> object:
    binding = admit_and_bind_k9_job(_job())
    raw_hp = _hp_ok(json.loads(binding.canonical_projection_bytes))
    diagnostics = raw_hp["primary_50"]["diagnostics"]
    diagnostics["exact_zero_check_complete"] = hp_zero_complete
    if not hp_zero_complete:
        diagnostics["zero_chi2_proof"] = {"status": "UNRESOLVED"}
    hp_result = _hp_comparison_projection(raw_hp)
    evidence = _comparison_input(
        binding,
        hp_result,
        _r2_comparison_projection(raw_r2),
        _TrustedParentState(True, True),
    )
    return compare_evidence(evidence)


def _ordinary_projection(
    outcome: LaboratoryOutcome,
    *,
    terminal: _OrdinaryTerminalEvidence | None = None,
    hp_status: str = "OK",
    r2_status: str = "OK",
    hp_self_check: bool = True,
    missing_interval: bool = False,
) -> dict[str, object]:
    binding = admit_and_bind_k9_job(_job())
    interval = CertifiedInterval(Fraction(1), Fraction(1), "EXACT")
    metrics = {
        name: MetricEvidence(
            Fraction(1), None if missing_interval else interval, trusted=True
        )
        for name in ("lambda", "A", "chi2_per_dof")
    }
    evidence = ComparisonInput(
        hp_status=hp_status,
        r2_status=r2_status,
        hp_self_check_passed=hp_self_check,
        metrics=metrics,
    )
    canonical_job_sha256 = hashlib.sha256(
        json.dumps(_job(), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    provenance = {
        "source_git_head": "1" * 40,
        "hp_core_sha256": "2" * 64,
        "hp_worker_sha256": "3" * 64,
        "r2_core_sha256": "4" * 64,
        "r2_worker_sha256": "5" * 64,
        "raw_job_sha256": "6" * 64,
        "canonical_job_sha256": canonical_job_sha256,
        "canonical_admitted_case_sha256": binding.canonical_admitted_case_sha256,
        "case_id": binding.case_id,
    }
    return _project_inactive_ordinary_result(
        binding, {"already": "validated"}, {"already": "validated"}, outcome,
        evidence=evidence,
        terminal=terminal or _OrdinaryTerminalEvidence(
            binding_ok=True,
            pins_ok=True,
            all_required_intervals_valid=not missing_interval,
            process_group_terminal=True,
            cleanup="CONFIRMED",
        ),
        canonical_job_sha256=canonical_job_sha256,
        run_id="ordinary-run-1",
        provenance_binding=provenance,
    )


def _projection_with_exact_size(size: int) -> bytes:
    projection = {
        "case_id": "ORDINARY-SIZE-BOUNDARY",
        "metadata": {"t_unit": "x"},
        "t": ["0"],
        "y": [1],
    }
    initial = canonical_json_bytes(projection)
    projection["metadata"]["t_unit"] = "x" * (size - len(initial) + 1)
    encoded = canonical_json_bytes(projection)
    assert len(encoded) == size
    return encoded


def _ordinary_run_meta(report_root: Path, canonical_job_sha256: str) -> dict[str, object]:
    from idt_lab.t4_reporting import expected_report_id

    executable = str(Path(sys.executable).resolve())
    return {
        "schema": "idt-lab-run-meta-1",
        "format_version": 1,
        "report_id": expected_report_id(canonical_job_sha256),
        "run_id": "ordinary-private-1",
        "recorded_at_utc": "2026-11-25T00:00:00Z",
        "hostname": "stub-host",
        "report_root": str(report_root),
        "python": {
            "executable": executable,
            "resolved_executable": executable,
            "executable_sha256": "a" * 64,
            "version": "3.12.14",
            "implementation": "CPython",
            "implementation_version": "3.12.14",
            "cache_tag": "cpython-312",
            "prefix": "/usr",
            "base_prefix": "/usr",
        },
        "platform": {
            "os_name": "posix", "sys_platform": "darwin",
            "system": "Darwin", "release": "stub", "version": "stub",
            "machine": "x86_64",
        },
        "process": {
            "pid": 1, "uid": 501, "gid": 20, "cwd": "/private/tmp"
        },
    }


def _ordinary_context(tmp_path: Path, hp_worker: Path, r2_worker: Path) -> _PrivateOrdinaryContext:
    canonical_job_sha256 = hashlib.sha256(canonical_json_bytes(_job())).hexdigest()
    report_root = tmp_path / "ordinary-report"
    executable = Path(sys.executable).resolve()
    return _PrivateOrdinaryContext(
        hp_worker=hp_worker,
        r2_worker=r2_worker,
        expected_hp_worker_sha256=hashlib.sha256(hp_worker.read_bytes()).hexdigest(),
        expected_r2_worker_sha256=hashlib.sha256(r2_worker.read_bytes()).hexdigest(),
        cwd=tmp_path,
        python_executable=executable,
        timeout_seconds=3.0,
        termination_grace_seconds=0.5,
        report_root=report_root,
        run_id="ordinary-private-1",
        source_git_head="1" * 40,
        raw_job_sha256=canonical_job_sha256,
        package_sha256=None,
        python_runtime_sha256=None,
        dependency_lock_sha256=None,
        runtime_manifest_sha256="2" * 64,
        installed_wheel_sha256="3" * 64,
        interpreter_sha256="a" * 64,
        launcher_argv=(str(executable), "-I", "private-ordinary"),
        user_source_claims={},
        run_meta=_ordinary_run_meta(report_root, canonical_job_sha256),
    )


def _successful_child_record(response: bytes, worker: Path, cwd: Path) -> dict[str, object]:
    import base64

    empty_sha = hashlib.sha256(b"").hexdigest()
    return {
        "argv": [str(Path(sys.executable).resolve()), "-I", str(worker)],
        "cwd": str(cwd),
        "environment": {"LANG": "C", "LC_ALL": "C"},
        "started_at_utc": "2026-11-25T00:00:00Z",
        "ended_at_utc": "2026-11-25T00:00:01Z",
        "elapsed_monotonic_seconds": "1",
        "timeout_seconds": "3",
        "termination_grace_seconds": "0.5",
        "stdout": {
            "encoding": "base64",
            "data_base64": base64.b64encode(response).decode("ascii"),
            "captured_bytes": len(response),
            "observed_bytes_lower_bound": len(response),
            "sha256": hashlib.sha256(response).hexdigest(),
            "truncated": False,
        },
        "stderr": {
            "encoding": "base64", "data_base64": "", "captured_bytes": 0,
            "observed_bytes_lower_bound": 0, "sha256": empty_sha,
            "truncated": False,
        },
        "os_exit_code": 0,
        "timed_out": False,
        "overflow_stream": None,
        "cleanup": {
            "attempted": True, "outcome": "CONFIRMED",
            "direct_child_reaped": True, "process_group_terminal": True,
            "diagnostic": None,
        },
        "terminal_state": "SUCCESS",
        "diagnostic": None,
    }


def _failed_child_record(
    worker: Path,
    cwd: Path,
    *,
    diagnostic: str,
    terminal_state: str = "CONTROLLED_FAILURE",
    cleanup_outcome: str = "CONFIRMED",
) -> dict[str, object]:
    record = _successful_child_record(b"", worker, cwd)
    record["os_exit_code"] = 70
    record["diagnostic"] = diagnostic
    record["terminal_state"] = terminal_state
    cleanup = record["cleanup"]
    assert isinstance(cleanup, dict)
    cleanup["outcome"] = cleanup_outcome
    cleanup["process_group_terminal"] = (
        True if cleanup_outcome == "CONFIRMED" else False
    )
    cleanup["diagnostic"] = (
        None if cleanup_outcome == "CONFIRMED" else "PROCESS_GROUP_CLEANUP_FAILED"
    )
    return record


def test_inactive_ordinary_prebuilds_both_requests_once() -> None:
    projection = _projection_with_exact_size(48_000)
    preflight = _preflight_inactive_ordinary_requests(projection)
    assert preflight.failure is None
    assert type(preflight.hp_request) is bytes
    assert type(preflight.r2_request) is bytes
    assert len(preflight.hp_request) <= 65_536
    assert len(preflight.r2_request) <= 65_536


@pytest.mark.parametrize("projection_size", [49_000, 65_536, 65_537])
def test_inactive_ordinary_size_failure_is_fail_closed_before_workers(
    projection_size: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    worker_calls = {"hp": 0, "r2": 0}

    def forbidden_hp(*_args: object, **_kwargs: object) -> bytes:
        worker_calls["hp"] += 1
        raise AssertionError("HP worker reached after request preflight failure")

    def forbidden_r2(*_args: object, **_kwargs: object) -> bytes:
        worker_calls["r2"] += 1
        raise AssertionError("R2 worker reached after request preflight failure")

    monkeypatch.setattr("idt_lab.t3_integration.process_hp_request", forbidden_hp)
    monkeypatch.setattr("idt_lab.t3_integration.process_r2_request", forbidden_r2)
    preflight = _preflight_inactive_ordinary_requests(
        _projection_with_exact_size(projection_size)
    )
    assert preflight.hp_request is None and preflight.r2_request is None
    assert preflight.failure == {
        "status": "RESOURCE_LIMIT_EXCEEDED",
        "exit_code": 2,
        "diagnostic": "ORDINARY_REQUEST_SIZE_LIMIT",
        "verified": False,
        "add1_closed": False,
        "r2_normative_status": "NON_NORMATIVE",
    }
    assert worker_calls == {"hp": 0, "r2": 0}


def test_inactive_ordinary_non_size_protocol_failure_is_instrument_error() -> None:
    preflight = _preflight_inactive_ordinary_requests(b"{}")
    assert preflight.hp_request is None and preflight.r2_request is None
    assert preflight.failure == {
        "status": "INSTRUMENT_ERROR",
        "exit_code": 2,
        "diagnostic": "ORDINARY_REQUEST_PREFLIGHT_FAILED",
        "verified": False,
        "add1_closed": False,
        "r2_normative_status": "NON_NORMATIVE",
    }


def test_inactive_ordinary_request_preflight_does_not_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = 0

    def oversized(*_args: object, **_kwargs: object) -> bytes:
        nonlocal calls
        calls += 1
        from idt_lab.worker_protocol import WorkerProtocolLimitError

        raise WorkerProtocolLimitError("worker message exceeds protocol limit")

    monkeypatch.setattr("idt_lab.t3_integration.build_request", oversized)
    preflight = _preflight_inactive_ordinary_requests(
        _projection_with_exact_size(128)
    )
    assert preflight.failure is not None
    assert preflight.failure["status"] == "RESOURCE_LIMIT_EXCEEDED"
    assert calls == 1


def test_private_ordinary_executor_prebuilds_then_runs_hp_r2_and_seals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker_path = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker_path.write_bytes(b"r2-worker\n")
    context = _ordinary_context(tmp_path, hp_worker, r2_worker_path)
    events: list[str] = []
    built: dict[str, bytes] = {}
    original_build = t3_integration.build_request

    def observed_build(*args: object, **kwargs: object) -> bytes:
        instrument = kwargs["instrument_id"]
        assert isinstance(instrument, str)
        events.append(f"build:{instrument}")
        request = original_build(*args, **kwargs)  # type: ignore[arg-type]
        built[instrument] = request
        return request

    def fake_transport(
        worker: Path, request: bytes, **kwargs: object
    ) -> ProtectedResponse:
        role = "HP" if worker == hp_worker else "R2"
        events.append(f"run:{role}")
        expected = built["k9-hp-v0.4" if role == "HP" else "r2-v3"]
        assert request is expected
        parsed = parse_request(
            request,
            expected_instrument_id=("k9-hp-v0.4" if role == "HP" else "r2-v3"),
            expected_core_sha256=(
                t3_integration.HP_CORE_AGGREGATE_SHA256
                if role == "HP" else t3_integration.R2_SOURCE_SHA256
            ),
        )
        projection = json.loads(parsed.projection_bytes)
        raw = _hp_ok(projection) if role == "HP" else r2_worker_module_result(projection)
        response = build_response(
            raw,
            instrument_id=("k9-hp-v0.4" if role == "HP" else "r2-v3"),
            input_sha256=parsed.input_sha256,
            core_sha256=(
                t3_integration.HP_CORE_AGGREGATE_SHA256
                if role == "HP" else t3_integration.R2_SOURCE_SHA256
            ),
        )
        trace_sink = kwargs["trace_sink"]
        assert callable(trace_sink)
        trace_sink(_successful_child_record(response, worker, tmp_path))
        return ProtectedResponse(json.loads(response), response)

    def r2_worker_module_result(projection: dict[str, object]) -> dict[str, object]:
        return r2_worker._evidence_envelope(_r2_ok(projection))

    monkeypatch.setattr(t3_integration, "build_request", observed_build)
    monkeypatch.setattr(t3_integration, "run_protected_bytes", fake_transport)
    result = _execute_private_ordinary(_job(), context=context)
    assert events == [
        "build:k9-hp-v0.4", "build:r2-v3", "run:HP", "run:R2"
    ]
    assert result.get("execution_mode") == "ORDINARY_PROTECTED_WORKERS", result
    assert result["verified"] is False and result["add1_closed"] is False
    assert result["r2_normative_status"] == "NON_NORMATIVE"
    from idt_lab.t4_reporting import verify_report_directory

    assert verify_report_directory(context.report_root).status == "PASS"
    provenance = json.loads(
        (context.report_root / "ORDINARY_PROVENANCE.json").read_bytes()
    )
    assert set(provenance["operational_bindings_status"].values()) == {
        "CALLER_CLAIMED_UNVERIFIED"
    }
    execution = json.loads((context.report_root / "execution_log.json").read_bytes())
    assert execution["launcher_evidence_status"] == "NOT_OBSERVED_CALLER_CLAIMED"
    assert execution["launcher_os_exit_code"] is None


def test_private_ordinary_hp_failure_blocks_r2_without_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker.write_bytes(b"r2-worker\n")
    context = _ordinary_context(tmp_path, hp_worker, r2_worker)
    calls: list[Path] = []

    def fail_hp(worker: Path, _request: bytes, **_kwargs: object) -> ProtectedResponse:
        calls.append(worker)
        raise SafeFailure("CHILD_NONZERO_EXIT", child_exit_code=70)

    monkeypatch.setattr(t3_integration, "run_protected_bytes", fail_hp)
    result = _execute_private_ordinary(_job(), context=context)
    assert calls == [hp_worker]
    assert (result["status"], result["exit_code"]) == ("INSTRUMENT_ERROR", 2)
    assert not context.report_root.exists()


@pytest.mark.parametrize(
    "module",
    [ordinary_hp_worker, ordinary_r2_worker],
)
def test_ordinary_adapter_bytecode_preflight_positive_and_negative_controls(
    module: object, tmp_path: Path,
) -> None:
    source_root = tmp_path / "src"
    package = source_root / "idt_lab"
    package.mkdir(parents=True)

    module._reject_unverified_bytecode(source_root)  # type: ignore[attr-defined]

    cache = package / "__pycache__"
    cache.mkdir()
    (cache / "planted.cpython-312.pyc").write_bytes(b"untrusted-bytecode")
    with pytest.raises(ValueError, match="unverified package bytecode is present"):
        module._reject_unverified_bytecode(source_root)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "module",
    [ordinary_hp_worker, ordinary_r2_worker],
)
@pytest.mark.parametrize("broken", [False, True])
def test_ordinary_adapter_rejects_symlink_cache_directories(
    module: object, broken: bool, tmp_path: Path,
) -> None:
    source_root = tmp_path / "src"
    package = source_root / "idt_lab"
    package.mkdir(parents=True)
    target = tmp_path / "missing-cache"
    if not broken:
        target.mkdir()
    (package / "__pycache__").symlink_to(target, target_is_directory=True)

    with pytest.raises(ValueError, match="unverified package symlink is present"):
        module._reject_unverified_bytecode(source_root)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "module",
    [ordinary_hp_worker, ordinary_r2_worker],
)
def test_ordinary_adapter_rejects_symlink_package_directory(
    module: object, tmp_path: Path,
) -> None:
    source_root = tmp_path / "src"
    source_root.mkdir()
    target = tmp_path / "foreign-package"
    target.mkdir()
    (source_root / "idt_lab").symlink_to(target, target_is_directory=True)

    with pytest.raises(ValueError, match="unverified package symlink is present"):
        module._reject_unverified_bytecode(source_root)  # type: ignore[attr-defined]


def _write_adapter_import_layout(module: object, source_root: Path) -> None:
    package = source_root / "idt_lab"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(
        'raise AssertionError("package code executed during preflight")\n',
        encoding="utf-8",
    )
    dependency_names = (
        ("_hp_worker", "worker_protocol")
        if module is ordinary_hp_worker
        else ("_r2_worker", "canonical", "worker_protocol")
    )
    for name in dependency_names:
        (package / f"{name}.py").write_text(
            'raise AssertionError("submodule code executed during preflight")\n',
            encoding="utf-8",
        )


@pytest.mark.parametrize(
    "module",
    [ordinary_hp_worker, ordinary_r2_worker],
)
def test_ordinary_adapter_preimport_origin_positive_and_foreign_controls(
    module: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    trusted = tmp_path / "trusted"
    foreign = tmp_path / "foreign"
    _write_adapter_import_layout(module, trusted)
    _write_adapter_import_layout(module, foreign)

    monkeypatch.setattr(sys, "path", [str(trusted)])
    module._preflight_import_layout(trusted)  # type: ignore[attr-defined]

    monkeypatch.setattr(sys, "path", [str(foreign), str(trusted)])
    with pytest.raises(ValueError, match="idt_lab import origin mismatch"):
        module._preflight_import_layout(trusted)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "module",
    [ordinary_hp_worker, ordinary_r2_worker],
)
def test_ordinary_adapter_rejects_namespace_zip_and_sourceless_packages(
    module: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    namespace_root = tmp_path / "namespace"
    (namespace_root / "idt_lab").mkdir(parents=True)
    monkeypatch.setattr(sys, "path", [str(namespace_root)])
    with pytest.raises(ValueError, match="import loader is untrusted"):
        module._preflight_import_layout(namespace_root)  # type: ignore[attr-defined]

    zip_root = tmp_path / "package.zip"
    with zipfile.ZipFile(zip_root, "w") as archive:
        archive.writestr("idt_lab/__init__.py", "")
    monkeypatch.setattr(sys, "path", [str(zip_root)])
    with pytest.raises(ValueError, match="import loader is untrusted"):
        module._preflight_import_layout(tmp_path / "zip-install")  # type: ignore[attr-defined]

    sourceless_root = tmp_path / "sourceless"
    sourceless_package = sourceless_root / "idt_lab"
    sourceless_package.mkdir(parents=True)
    source = sourceless_package / "__init__.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    py_compile.compile(
        str(source), cfile=str(sourceless_package / "__init__.pyc"), doraise=True
    )
    source.unlink()
    monkeypatch.setattr(sys, "path", [str(sourceless_root)])
    with pytest.raises(ValueError, match="import loader is untrusted"):
        module._preflight_import_layout(sourceless_root)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "module",
    [ordinary_hp_worker, ordinary_r2_worker],
)
def test_ordinary_adapter_binds_exact_package_import_origin(
    module: object, tmp_path: Path,
) -> None:
    installed_source_root = Path(module.__file__).resolve().parent.parent  # type: ignore[attr-defined]
    module._install_runtime_dependencies(installed_source_root)  # type: ignore[attr-defined]
    module._verify_import_origin(installed_source_root)  # type: ignore[attr-defined]

    with pytest.raises(ValueError, match="idt_lab import origin"):
        module._verify_import_origin(tmp_path)  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "tamper",
    ["classification", "scientific_sha", "projection", "case_id", "input_binding"],
)
def test_private_ordinary_rejects_tampered_r2_envelope_before_comparator(
    tamper: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker_path = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker_path.write_bytes(b"r2-worker\n")
    context = _ordinary_context(tmp_path, hp_worker, r2_worker_path)
    calls: list[str] = []

    def transport(worker: Path, request: bytes, **kwargs: object) -> ProtectedResponse:
        role = "HP" if worker == hp_worker else "R2"
        calls.append(role)
        parsed = parse_request(
            request,
            expected_instrument_id=("k9-hp-v0.4" if role == "HP" else "r2-v3"),
            expected_core_sha256=(
                t3_integration.HP_CORE_AGGREGATE_SHA256
                if role == "HP" else t3_integration.R2_SOURCE_SHA256
            ),
        )
        projection = json.loads(parsed.projection_bytes)
        if role == "HP":
            result = _hp_ok(projection)
        else:
            result = r2_worker._evidence_envelope(_r2_ok(projection))
            if tamper == "classification":
                result["evidence_classification"] = "TRUSTED"
            elif tamper == "scientific_sha":
                result["scientific_result_sha256"] = "0" * 64
            elif tamper == "projection":
                result["scientific_result"] = {
                    **result["scientific_result"],  # type: ignore[dict-item]
                    "status": "OUT_OF_DECAY_DOMAIN",
                }
            elif tamper == "case_id":
                result["raw_r2_result"]["case_id"] = "OTHER"  # type: ignore[index]
        response = build_response(
            result,
            instrument_id=("k9-hp-v0.4" if role == "HP" else "r2-v3"),
            input_sha256=("f" * 64 if role == "R2" and tamper == "input_binding" else parsed.input_sha256),
            core_sha256=(
                t3_integration.HP_CORE_AGGREGATE_SHA256
                if role == "HP" else t3_integration.R2_SOURCE_SHA256
            ),
        )
        sink = kwargs["trace_sink"]
        assert callable(sink)
        sink(_successful_child_record(response, worker, tmp_path))
        return ProtectedResponse(json.loads(response), response)

    comparator_calls = 0

    def forbidden_comparator(_evidence: object) -> object:
        nonlocal comparator_calls
        comparator_calls += 1
        pytest.fail("tampered R2 evidence reached comparator")

    monkeypatch.setattr(t3_integration, "run_protected_bytes", transport)
    monkeypatch.setattr(t3_integration, "compare_evidence", forbidden_comparator)
    result = _execute_private_ordinary(_job(), context=context)
    assert calls == ["HP", "R2"] and comparator_calls == 0
    assert result["status"] == "INSTRUMENT_ERROR"
    assert result["execution_state"] == "INCOMPLETE"
    assert len(result["transport_evidence"]) == 2
    assert not context.report_root.exists()


def test_private_ordinary_worker_pin_mismatch_starts_no_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker_path = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker_path.write_bytes(b"r2-worker\n")
    context = replace(
        _ordinary_context(tmp_path, hp_worker, r2_worker_path),
        expected_r2_worker_sha256="0" * 64,
    )
    monkeypatch.setattr(
        t3_integration,
        "run_protected_bytes",
        lambda *_args, **_kwargs: pytest.fail("worker reached after pin mismatch"),
    )
    result = _execute_private_ordinary(_job(), context=context)
    assert result["diagnostic"] == "ORDINARY_WORKER_PIN_FAILED"
    assert result["execution_state"] == "NOT_STARTED"


def test_private_ordinary_r2_failure_preserves_hp_and_cleanup_without_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker_path = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker_path.write_bytes(b"r2-worker\n")
    context = _ordinary_context(tmp_path, hp_worker, r2_worker_path)
    calls: list[str] = []

    def transport(worker: Path, request: bytes, **kwargs: object) -> ProtectedResponse:
        role = "HP" if worker == hp_worker else "R2"
        calls.append(role)
        sink = kwargs["trace_sink"]
        assert callable(sink)
        if role == "R2":
            sink(_failed_child_record(worker, tmp_path, diagnostic="TIMEOUT"))
            raise SafeFailure("TIMEOUT")
        parsed = parse_request(
            request,
            expected_instrument_id="k9-hp-v0.4",
            expected_core_sha256=t3_integration.HP_CORE_AGGREGATE_SHA256,
        )
        response = build_response(
            _hp_ok(json.loads(parsed.projection_bytes)),
            instrument_id="k9-hp-v0.4",
            input_sha256=parsed.input_sha256,
            core_sha256=t3_integration.HP_CORE_AGGREGATE_SHA256,
        )
        sink(_successful_child_record(response, worker, tmp_path))
        return ProtectedResponse(json.loads(response), response)

    monkeypatch.setattr(t3_integration, "run_protected_bytes", transport)
    result = _execute_private_ordinary(_job(), context=context)
    assert calls == ["HP", "R2"]
    assert (result["status"], result["diagnostic"]) == (
        "TIMEOUT", "ORDINARY_TRANSPORT_TIMEOUT"
    )
    traces = result["transport_evidence"]
    assert isinstance(traces, list) and len(traces) == 2
    assert traces[0]["terminal_state"] == "SUCCESS"
    assert traces[1]["terminal_state"] == "CONTROLLED_FAILURE"
    assert not context.report_root.exists()


def test_private_ordinary_incomplete_cleanup_is_never_reported_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker_path = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker_path.write_bytes(b"r2-worker\n")
    context = _ordinary_context(tmp_path, hp_worker, r2_worker_path)

    def fail(worker: Path, _request: bytes, **kwargs: object) -> ProtectedResponse:
        sink = kwargs["trace_sink"]
        assert callable(sink)
        sink(_failed_child_record(
            worker,
            tmp_path,
            diagnostic="PROCESS_GROUP_CLEANUP_FAILED",
            terminal_state="INCOMPLETE",
            cleanup_outcome="FAILED",
        ))
        raise SafeFailure("PROCESS_GROUP_CLEANUP_FAILED")

    monkeypatch.setattr(t3_integration, "run_protected_bytes", fail)
    result = _execute_private_ordinary(_job(), context=context)
    assert result["status"] == "INSTRUMENT_ERROR"
    assert result["execution_state"] == "INCOMPLETE"
    cleanup = result["transport_evidence"][0]["cleanup"]
    assert cleanup["process_group_terminal"] is False
    assert not context.report_root.exists()


def test_private_ordinary_integrated_size_overflow_starts_no_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker_path = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker_path.write_bytes(b"r2-worker\n")
    context = _ordinary_context(tmp_path, hp_worker, r2_worker_path)
    worker_calls = 0

    def oversized(*_args: object, **_kwargs: object) -> bytes:
        raise t3_integration.WorkerProtocolLimitError("oversized")

    def forbidden_worker(*_args: object, **_kwargs: object) -> object:
        nonlocal worker_calls
        worker_calls += 1
        pytest.fail("worker started after size preflight failure")

    monkeypatch.setattr(t3_integration, "build_request", oversized)
    monkeypatch.setattr(t3_integration, "run_protected_bytes", forbidden_worker)
    result = _execute_private_ordinary(_job(), context=context)
    assert (result["status"], result["exit_code"]) == (
        "RESOURCE_LIMIT_EXCEEDED", 2
    )
    assert worker_calls == 0 and not context.report_root.exists()


def test_private_ordinary_report_collision_starts_no_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker_path = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker_path.write_bytes(b"r2-worker\n")
    context = _ordinary_context(tmp_path, hp_worker, r2_worker_path)
    context.report_root.mkdir()
    monkeypatch.setattr(
        t3_integration,
        "run_protected_bytes",
        lambda *_args, **_kwargs: pytest.fail("worker reached after collision"),
    )
    result = _execute_private_ordinary(_job(), context=context)
    assert result["diagnostic"] == "REPORT_ROOT_EXISTS"


def test_private_ordinary_stdout_overflow_classification_is_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    hp_worker = tmp_path / "ordinary-hp.py"
    r2_worker_path = tmp_path / "ordinary-r2.py"
    hp_worker.write_bytes(b"hp-worker\n")
    r2_worker_path.write_bytes(b"r2-worker\n")
    context = _ordinary_context(tmp_path, hp_worker, r2_worker_path)

    def overflow(worker: Path, _request: bytes, **kwargs: object) -> ProtectedResponse:
        sink = kwargs["trace_sink"]
        assert callable(sink)
        record = _failed_child_record(worker, tmp_path, diagnostic="STDOUT_LIMIT_EXCEEDED")
        record["overflow_stream"] = "stdout"
        sink(record)
        raise SafeFailure("STDOUT_LIMIT_EXCEEDED", stdout_bytes=65_537)

    monkeypatch.setattr(t3_integration, "run_protected_bytes", overflow)
    result = _execute_private_ordinary(_job(), context=context)
    assert result["diagnostic"] == "ORDINARY_TRANSPORT_STDOUT_LIMIT_EXCEEDED"
    assert result["transport_evidence"][0]["overflow_stream"] == "stdout"


def _public_runtime_profile() -> dict[str, object]:
    return {
        "schema": "idt-lab-ordinary-runtime-profile-1",
        "format_version": 1,
        "platform_runtime_profile": "macOS Intel x86_64",
        "source_git_head": "1" * 40,
        "installed_wheel_sha256": "2" * 64,
        "dependency_lock_sha256": "3" * 64,
        "runtime_manifest_sha256": "4" * 64,
        "interpreter_sha256": "5" * 64,
        "hp_worker_sha256": "6" * 64,
        "r2_worker_sha256": "7" * 64,
        "hp_core_sha256": t3_integration.HP_CORE_AGGREGATE_SHA256,
        "r2_core_sha256": t3_integration.R2_SOURCE_SHA256,
        "perf_evidence_sha256": t3_integration.ORDINARY_PERF_EVIDENCE_SHA256,
        "default_timeout_seconds": 30.0,
        "maximum_timeout_seconds": 30.0,
        "termination_grace_seconds": 0.5,
    }


def test_public_ordinary_binds_fixed_profile_and_existing_private_executor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    observed: dict[str, object] = {}

    def execute(
        job: dict[str, object], *, context: _PrivateOrdinaryContext
    ) -> dict[str, object]:
        observed["job"] = job
        observed["context"] = context
        return {"status": "ORDINARY_PASS", "exit_code": 0}

    monkeypatch.setattr(
        t3_integration, "_validated_ordinary_runtime_profile",
        _public_runtime_profile,
    )
    monkeypatch.setattr(t3_integration, "_execute_private_ordinary", execute)
    report_root = tmp_path / "public-run-001"
    raw_sha = "8" * 64
    result = t3_integration.execute_public_ordinary(
        _job(),
        raw_job_sha256=raw_sha,
        report_root=report_root,
        launcher_argv=("lab", "run", "job.json", "--report-root", str(report_root)),
    )
    assert result["status"] == "ORDINARY_PASS"
    context = observed["context"]
    assert isinstance(context, _PrivateOrdinaryContext)
    assert context.timeout_seconds == 30.0
    assert context.termination_grace_seconds == 0.5
    assert context.report_root == report_root
    assert context.run_id == "public-run-001"
    assert context.raw_job_sha256 == raw_sha
    assert context.runtime_manifest_sha256 == "4" * 64
    assert context.run_meta["run_id"] == "public-run-001"
    assert context.run_meta["report_root"] == str(report_root)
    assert not report_root.exists()


@pytest.mark.parametrize("kind", ["relative", "existing", "symlink"])
def test_public_ordinary_rejects_unsafe_report_root_before_executor(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    if kind == "relative":
        report_root = Path("relative-report")
    elif kind == "existing":
        report_root = tmp_path / "existing"
        report_root.mkdir()
    else:
        target = tmp_path / "target"
        target.mkdir()
        report_root = tmp_path / "report-link"
        report_root.symlink_to(target, target_is_directory=True)
    monkeypatch.setattr(
        t3_integration, "_validated_ordinary_runtime_profile",
        lambda: pytest.fail("profile reached after invalid report root"),
    )
    monkeypatch.setattr(
        t3_integration, "_execute_private_ordinary",
        lambda *_args, **_kwargs: pytest.fail("executor reached after invalid root"),
    )
    with pytest.raises(T3IntegrationError, match="report root"):
        t3_integration.execute_public_ordinary(
            _job(),
            raw_job_sha256="8" * 64,
            report_root=report_root,
            launcher_argv=("lab", "run"),
        )


def test_public_ordinary_production_policy_is_fixed() -> None:
    assert t3_integration.ORDINARY_DEFAULT_TIMEOUT_SECONDS == 30.0
    assert t3_integration.ORDINARY_MAXIMUM_TIMEOUT_SECONDS == 30.0
    assert t3_integration.ORDINARY_TERMINATION_GRACE_SECONDS == 0.5
    assert t3_integration.ORDINARY_PERF_EVIDENCE_SHA256 == (
        "7d74f397ba87065d1f2f6c756ac0745a1e1e7633a0cc9d08742b1595ca09374a"
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("default_timeout_seconds", 29),
        ("maximum_timeout_seconds", 31),
        ("termination_grace_seconds", 1),
        ("perf_evidence_sha256", "0" * 64),
    ],
)
def test_runtime_profile_rejects_production_policy_drift(
    field: str, value: object, monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile = _public_runtime_profile()
    profile[field] = value
    monkeypatch.setattr(
        t3_integration, "_read_ordinary_runtime_profile", lambda: profile
    )
    with pytest.raises(T3IntegrationError, match="profile binding mismatch"):
        t3_integration._validated_ordinary_runtime_profile()


def test_ordinary_adapters_reuse_frozen_loaders_without_fixed_fixture_gate(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    source_root = Path(ordinary_hp_worker.__file__).resolve().parent.parent
    monkeypatch.setattr(ordinary_hp_worker, "_reject_unverified_bytecode", lambda _root: None)
    monkeypatch.setattr(ordinary_r2_worker, "_reject_unverified_bytecode", lambda _root: None)
    ordinary_hp_worker._install_runtime_dependencies(source_root)
    ordinary_r2_worker._install_runtime_dependencies(source_root)
    projection = canonical_json_bytes(_job()["input"])
    hp_request = build_request(
        projection,
        instrument_id="k9-hp-v0.4",
        expected_core_sha256=t3_integration.HP_CORE_AGGREGATE_SHA256,
    )
    hp_checks: list[str] = []
    monkeypatch.setattr(
        ordinary_hp_worker._hp_worker,
        "_verify_frozen_source_root",
        lambda _root: hp_checks.append("verify"),
    )
    monkeypatch.setattr(
        ordinary_hp_worker._hp_worker,
        "_load_frozen_analyze_case",
        lambda _root: _hp_ok,
    )
    hp_response = ordinary_hp_worker.process_ordinary_request(
        hp_request, source_root=source_root
    )
    assert json.loads(hp_response)["instrument_id"] == "k9-hp-v0.4"
    assert hp_checks == ["verify", "verify"]

    r2_request = build_request(
        projection,
        instrument_id="r2-v3",
        expected_core_sha256=t3_integration.R2_SOURCE_SHA256,
    )
    r2_checks: list[str] = []
    monkeypatch.setattr(
        ordinary_r2_worker._r2_worker,
        "verify_r2_source",
        lambda _source: r2_checks.append("verify") or t3_integration.R2_SOURCE_SHA256,
    )
    monkeypatch.setattr(
        ordinary_r2_worker._r2_worker,
        "_load_frozen_run_case",
        lambda _source: _r2_ok,
    )
    monkeypatch.setattr(
        ordinary_r2_worker._r2_worker,
        "_reject_r2_bytecode",
        lambda _source: None,
    )
    r2_response = ordinary_r2_worker.process_ordinary_request(
        r2_request, source_path=source_root / "r2_reference_v3.py"
    )
    assert json.loads(r2_response)["instrument_id"] == "r2-v3"
    assert r2_checks == ["verify", "verify"]


def test_raw_r2_zero_chi2_requires_complete_exact_zero_evidence() -> None:
    complete = _raw_r2_zero_evidence(
        "ZERO_CHI2", True, chi2_lo="0/1", chi2_hi="0/1"
    )
    complete["chi2_exact"] = "0"
    projection = _r2_comparison_projection(complete)
    assert projection["zero_proof_complete"] is True
    assert projection["exact_fit_result"] is True

    missing_exact = dict(complete)
    missing_exact.pop("chi2_exact")
    with pytest.raises(T3IntegrationError, match="exact chi2"):
        _r2_comparison_projection(missing_exact)

    conflicting = dict(complete)
    conflicting["chi2_per_dof"] = {
        "lo_exact": "0/1",
        "hi_exact": "1/1",
    }
    with pytest.raises(T3IntegrationError, match="does not prove exact zero"):
        _r2_comparison_projection(conflicting)


@pytest.mark.parametrize("exact_fit_result", [False, None])
def test_raw_r2_ok_preserves_n23_tristate_and_uses_existing_cm1_rule11(
    exact_fit_result: bool | None,
) -> None:
    raw = _raw_r2_zero_evidence("OK", exact_fit_result)
    projection = _r2_comparison_projection(raw)
    assert projection["exact_fit_result"] is exact_fit_result
    assert projection["zero_proof_complete"] is False
    outcome = _projected_outcome(raw, hp_zero_complete=False)
    assert outcome.cm1_ok_ok_path is True
    assert (outcome.status, outcome.rule) == ("NOT_DEMONSTRATED", "11")


def test_raw_r2_ok_missing_or_nonpositive_chi2_fails_closed() -> None:
    missing = _raw_r2_zero_evidence("OK", False)
    missing["chi2_per_dof"] = {"hi_exact": "1/1"}
    with pytest.raises(T3IntegrationError, match="interval is invalid"):
        _projected_outcome(missing)

    nonpositive = _raw_r2_zero_evidence(
        "OK", False, chi2_lo="0/1", chi2_hi="1/1"
    )
    outcome = _projected_outcome(nonpositive)
    assert outcome.cm1_ok_ok_path is False
    assert (outcome.status, outcome.rule) == ("NOT_DEMONSTRATED", "11")


def test_raw_r2_zero_unresolved_never_synthesizes_complete_proof() -> None:
    raw = _raw_r2_zero_evidence(
        "ZERO_UNRESOLVED", None, chi2_lo="0/1", chi2_hi="0/1"
    )
    raw["chi2_exact"] = "0"
    raw["proof"] = "bogus proof-like metadata"
    projection = _r2_comparison_projection(raw)
    assert projection["zero_proof_complete"] is False
    outcome = _projected_outcome(raw)
    assert (outcome.status, outcome.rule, outcome.diagnostic) == (
        "NOT_DEMONSTRATED",
        "11",
        "ZERO_CLASSIFICATION_INCOMPLETE",
    )


def test_preprojected_worker_claims_are_never_trusted() -> None:
    with pytest.raises(T3IntegrationError, match="raw primary_50"):
        _hp_comparison_projection(
            {"status": "OK", "metrics": {"lambda": "1", "A": "1", "chi2_per_dof": "1"}}
        )


def test_fixed_fixture_ood_reaches_rule_14_without_numeric_criterion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding = admit_and_bind_k9_job(_ta_constant_job())
    assert binding.canonical_admitted_case_sha256 == (
        "a47f1a670d182660d103d053e82f0bfda3e97cff3c6443bfbc6313ba9dae46fb"
    )
    hp_projection = {
        "exact_zero_check_complete": True,
        "metrics": {},
        "self_check_passed": True,
        "status": "OUT_OF_DECAY_DOMAIN",
        "zero_evidence_complete": True,
    }
    r2_projection = _r2_comparison_projection(
        {"case_id": "TA-CONSTANT", "status": "OUT_OF_DECAY_DOMAIN"}
    )

    def forbidden_criterion(*_args: object, **_kwargs: object) -> object:
        pytest.fail("criterion_3a must not run for an OOD pair")

    monkeypatch.setattr(comparison, "criterion_3a", forbidden_criterion)
    evidence = _comparison_input(
        binding,
        hp_projection,
        r2_projection,
        _TrustedParentState(True, True),
    )
    outcome = compare_evidence(evidence)
    assert (outcome.status, outcome.exit_code, outcome.rule) == (
        "NOT_DEMONSTRATED", 1, "14"
    )
    assert outcome.diagnostic is None
    assert outcome.mode is None
    assert outcome.metric_decisions is None

    raw_hp = {"primary_50": {"status": "OUT_OF_DECAY_DOMAIN"}}
    raw_r2 = {
        "evidence_classification": "HISTORICAL_NON_NORMATIVE",
        "raw_r2_result": {"case_id": "TA-CONSTANT", "status": "OUT_OF_DECAY_DOMAIN"},
        "scientific_result": {"case_id": "TA-CONSTANT", "status": "OUT_OF_DECAY_DOMAIN"},
    }
    result = _combined_result(
        binding,
        raw_hp,
        raw_r2,
        outcome,
        execution_mode="SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3",
        hp_execution_status="LIVE_RESPONSE_VALIDATED",
        r2_execution_status="LIVE_RESPONSE_VALIDATED",
        evidence=evidence,
        canonical_job_sha256=(
            "5fa48cb3b6a0db75f11bcc9c1cb0c4d6f48efd5c1ababd220980e1afa24e7f41"
        ),
    )
    assert result["hp_result"] == raw_hp
    assert result["r2_result"] == raw_r2
    assert all(
        metric["criterion_3a"] is None
        and metric["diagnostic"] is None
        and metric["interval_representation"] is None
        for metric in result["metric_results"].values()
    )
    with pytest.raises(T3IntegrationError, match="raw scientific"):
        _r2_comparison_projection(
            {"status": "OK", "metrics": {"lambda": {}, "A": {}, "chi2_per_dof": {}}}
        )


@pytest.mark.parametrize("command", ["run", "reference"])
def test_public_route_admits_once_and_keeps_live_execution_locked(
    command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import idt_lab.t3_integration as integration

    real_admit = integration.admit_and_bind_k9_job
    admissions = 0

    def counted(job: dict[str, object]) -> object:
        nonlocal admissions
        admissions += 1
        return real_admit(job)

    monkeypatch.setattr(integration, "admit_and_bind_k9_job", counted)
    monkeypatch.setattr(
        integration,
        "process_hp_request",
        lambda *args, **kwargs: pytest.fail("public route must not execute HP"),
    )
    monkeypatch.setattr(
        integration,
        "process_r2_request",
        lambda *args, **kwargs: pytest.fail("public route must not execute R2"),
    )
    result = orchestrate_job(command, _job())
    assert admissions == 1
    assert result["status"] == "REFERENCE_UNAVAILABLE"
    assert result["exit_code"] == 2
    assert result["diagnostic"] == LIVE_LOCK_DIAGNOSTIC
    assert result["verified"] is False
    assert result["add1_closed"] is False
    assert result["status_only_accepted"] is False
    assert result["r2_normative_status"] == "NON_NORMATIVE"


def test_cli_reference_live_lock_remains_the_public_contract(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "job.json"
    path.write_text(json.dumps(_job()), encoding="utf-8")
    assert main(["reference", str(path)]) == 2
    record = json.loads(capsys.readouterr().err)
    assert record["status"] == "REFERENCE_UNAVAILABLE"
    assert record["diagnostic"] == LIVE_LOCK_DIAGNOSTIC
    assert record["verified"] is False


def test_public_ta_p1_reference_cannot_reach_injected_or_live_routes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import idt_lab.t3_integration as integration

    monkeypatch.setattr(
        integration,
        "_execute_reference_with_runner",
        lambda *args, **kwargs: pytest.fail("public CLI must not inject a runner"),
    )
    monkeypatch.setattr(
        integration,
        "run_gated_live_r2",
        lambda *args, **kwargs: pytest.fail("public CLI must not execute R2"),
    )
    result = orchestrate_job("reference", _ta_p1_job())
    assert result["case_id"] == "TA-P1"
    assert result["input_sha256"] == (
        "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e"
    )
    assert result["status"] == "REFERENCE_UNAVAILABLE"
    assert result["exit_code"] == 2
    assert result["verified"] is False


def test_job_and_environment_cannot_mint_one_shot_authority(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import idt_lab.t3_integration as integration

    monkeypatch.setenv("IDT_T3_LIVE_AUTHORIZATION", "claimed")
    monkeypatch.setattr(
        integration,
        "_execute_live_reference",
        lambda *args, **kwargs: pytest.fail("public job must not reach live gate"),
    )
    claimed = _ta_p1_job()
    claimed["live_authorization"] = {
        "approved_by": "claimed",
        "run_id": "claimed",
    }
    with pytest.raises(Exception):
        orchestrate_job("reference", claimed)


def test_stub_pair_uses_one_projection_for_both_workers_and_rule11(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding = admit_and_bind_k9_job(_job())
    monkeypatch.setattr(
        r2_worker,
        "ALLOWED_INPUTS",
        MappingProxyType(
            {binding.case_id: binding.canonical_admitted_case_sha256}
        ),
    )
    hp_calls: list[dict[str, object]] = []
    r2_calls: list[dict[str, object]] = []

    def hp(case: dict[str, object]) -> dict[str, object]:
        hp_calls.append(case)
        return _hp_ok(case)

    def r2(case: dict[str, object]) -> dict[str, object]:
        r2_calls.append(case)
        return _r2_ok(case)

    result = _execute_stub_pair(
        _job(),
        hp_stub=hp,
        r2_stub=r2,
        parent_state=_TrustedParentState(True, True),
    )
    expected_projection = json.loads(binding.canonical_projection_bytes)
    assert hp_calls == [expected_projection]
    assert r2_calls == [
        {
            "case_id": expected_projection["case_id"],
            "t": expected_projection["t"],
            "y": expected_projection["y"],
        }
    ]
    assert result["input_sha256"] == hashlib.sha256(
        binding.canonical_projection_bytes
    ).hexdigest()
    assert result["status"] == "NOT_DEMONSTRATED"
    assert result["rule"] == "11"
    assert result["add1_closed"] is False
    assert result["verified"] is False
    assert result["r2_normative_status"] == "NON_NORMATIVE"


def test_ta_p1_shape_uses_primary_50_not_repeat_70(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import idt_lab.t3_integration as integration

    binding = admit_and_bind_k9_job(_ta_p1_job())
    monkeypatch.setattr(
        r2_worker,
        "ALLOWED_INPUTS",
        MappingProxyType({"TA-P1": binding.canonical_admitted_case_sha256}),
    )
    real_admit = integration.admit_and_bind_k9_job
    admissions = 0

    def counted(job: dict[str, object]) -> object:
        nonlocal admissions
        admissions += 1
        return real_admit(job)

    monkeypatch.setattr(integration, "admit_and_bind_k9_job", counted)
    result = _execute_stub_pair(
        _ta_p1_job(),
        hp_stub=_hp_primary_50_result,
        r2_stub=_r2_scientific_result,
        parent_state=_TrustedParentState(True, True),
    )
    assert admissions == 1
    assert result["status"] == "NOT_DEMONSTRATED"
    assert result["rule"] == "11"
    assert result["diagnostic"] == "ADD1_NOT_CLOSED"
    assert result["hp_result"]["primary_50"]["full_decimal"]["lambda"] == "1.0"
    assert result["hp_result"]["repeat_70"]["full_decimal"]["lambda"] == "9.0"
    assert result["execution_mode"] == "INJECTED_STUB_ONLY"
    assert result["verified"] is False
    assert result["mode"] is None
    assert result["cm1_ok_ok_path"] is False
    assert result["hp_exact_zero_check_complete"] is True
    assert result["schema"] == "idt-lab-result-1"
    assert result["run_id"].startswith("STUB-")
    assert len(result["report_id"]) == 16
    assert result["input_binding"]["canonical_job_sha256"]
    assert set(result["metric_results"]) == {"lambda", "A", "chi2_per_dof"}
    assert all(
        record["criterion_3a"] == "PASS"
        for record in result["metric_results"].values()
    )


@pytest.mark.parametrize(
    ("representation", "internal_outcome", "internal_diagnostic"),
    [
        ("EXACT", "FAIL", "HP_OUTSIDE_RELATIVE_TOLERANCE"),
        ("SCI_FALLBACK", "PASS", None),
        ("SCI_FALLBACK", "NOT_DEMONSTRATED", "LIMITED_BY_REFERENCE"),
        (
            "SCI_FALLBACK",
            "REFERENCE_UNAVAILABLE",
            "NONPOSITIVE_REFERENCE_INTERVAL",
        ),
    ],
)
def test_metric_publication_preserves_all_non_fallback_fail_decisions(
    representation: str,
    internal_outcome: str,
    internal_diagnostic: str | None,
) -> None:
    binding = admit_and_bind_k9_job(_job())
    decision = MetricDecision(internal_outcome, internal_diagnostic)
    interval = CertifiedInterval(Fraction(1), Fraction(1), representation)
    evidence = ComparisonInput(
        add1_closed=False,
        metrics={
            name: MetricEvidence(Fraction(1), interval)
            for name in ("lambda", "A", "chi2_per_dof")
        },
    )
    outcome = LaboratoryOutcome(
        "NOT_DEMONSTRATED",
        1,
        "11",
        diagnostic="ADD1_NOT_CLOSED",
        metric_decisions={name: decision for name in evidence.metrics},
    )

    result = _combined_result(
        binding,
        {"status": "OK"},
        {"status": "OK"},
        outcome,
        execution_mode="INJECTED_STUB_ONLY",
        hp_execution_status="OK",
        r2_execution_status="OK",
        evidence=evidence,
        canonical_job_sha256="0" * 64,
    )

    assert result["status"] == outcome.status
    assert result["exit_code"] == outcome.exit_code
    assert result["rule"] == outcome.rule
    assert result["diagnostic"] == outcome.diagnostic
    assert all(
        metric["criterion_3a"] == internal_outcome
        and metric["diagnostic"] == internal_diagnostic
        for metric in result["metric_results"].values()
    )


def test_fallback_fail_is_requalified_only_in_published_metric_result() -> None:
    binding = admit_and_bind_k9_job(_job())
    internal = MetricDecision("FAIL", "HP_OUTSIDE_RELATIVE_TOLERANCE")
    fallback = CertifiedInterval(
        Fraction(2), Fraction(2) + Fraction(1, 10**49), "SCI_FALLBACK"
    )
    evidence = ComparisonInput(
        add1_closed=False,
        metrics={
            name: MetricEvidence(Fraction(1), fallback)
            for name in ("lambda", "A", "chi2_per_dof")
        },
    )
    outcome = LaboratoryOutcome(
        "NOT_DEMONSTRATED",
        1,
        "29",
        diagnostic="FALLBACK_MISMATCH_ADD1_NOT_CLOSED",
        metric_decisions={name: internal for name in evidence.metrics},
    )

    result = _combined_result(
        binding,
        {"status": "OK"},
        {"status": "OK"},
        outcome,
        execution_mode="INJECTED_STUB_ONLY",
        hp_execution_status="OK",
        r2_execution_status="OK",
        evidence=evidence,
        canonical_job_sha256="0" * 64,
    )

    assert all(decision is internal for decision in outcome.metric_decisions.values())
    assert all(decision.outcome == "FAIL" for decision in outcome.metric_decisions.values())
    assert result["status"] == outcome.status
    assert result["exit_code"] == outcome.exit_code
    assert result["rule"] == outcome.rule
    assert result["diagnostic"] == outcome.diagnostic
    assert all(
        metric["criterion_3a"] == "NOT_DEMONSTRATED"
        and metric["diagnostic"] == "FALLBACK_MISMATCH_ADD1_NOT_CLOSED"
        and metric["interval_representation"] == "SCI_FALLBACK"
        for metric in result["metric_results"].values()
    )


def test_job_claims_cannot_mint_parent_trust(monkeypatch: pytest.MonkeyPatch) -> None:
    binding = admit_and_bind_k9_job(_job())
    monkeypatch.setattr(
        r2_worker,
        "ALLOWED_INPUTS",
        MappingProxyType(
            {binding.case_id: binding.canonical_admitted_case_sha256}
        ),
    )
    claimed = _job()
    claimed["trusted"] = True
    claimed["provenance_ok"] = True
    claimed["input_binding_ok"] = True
    with pytest.raises(Exception):
        _execute_stub_pair(
            claimed,
            hp_stub=_hp_ok,
            r2_stub=_r2_ok,
            parent_state=_TrustedParentState(False, False),
        )


def test_malformed_stub_evidence_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    binding = admit_and_bind_k9_job(_job())
    monkeypatch.setattr(
        r2_worker,
        "ALLOWED_INPUTS",
        MappingProxyType(
            {binding.case_id: binding.canonical_admitted_case_sha256}
        ),
    )
    with pytest.raises(T3IntegrationError, match="primary_50"):
        _execute_stub_pair(
            _job(),
            hp_stub=lambda _case: {"status": "OK"},
            r2_stub=_r2_ok,
            parent_state=_TrustedParentState(True, True),
        )


@pytest.mark.parametrize(
    "forbidden",
    [
        {"trusted": True},
        {"provenance_ok": True},
        {"input_binding_ok": True},
        {"laboratory_status": "VERIFIED"},
    ],
)
def test_worker_claims_cannot_assign_laboratory_trust(
    forbidden: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    binding = admit_and_bind_k9_job(_job())
    monkeypatch.setattr(
        r2_worker,
        "ALLOWED_INPUTS",
        MappingProxyType(
            {binding.case_id: binding.canonical_admitted_case_sha256}
        ),
    )
    with pytest.raises(Exception, match="trust or status"):
        _execute_stub_pair(
            _job(),
            hp_stub=_hp_ok,
            r2_stub=lambda case: {**_r2_ok(case), **forbidden},
            parent_state=_TrustedParentState(True, True),
        )


def test_inactive_ordinary_exact_rule11_projects_ordinary_pass() -> None:
    decisions = {
        name: MetricDecision("PASS")
        for name in ("lambda", "A", "chi2_per_dof")
    }
    comparator = LaboratoryOutcome(
        "NOT_DEMONSTRATED", 1, "11", diagnostic="ADD1_NOT_CLOSED",
        hp_exact_zero_check_complete=True, metric_decisions=decisions,
    )
    result = _ordinary_projection(comparator)
    assert (result["status"], result["exit_code"]) == ("ORDINARY_PASS", 0)
    assert result["certification_status"] == "NOT_CERTIFIED"
    assert result["verified"] is False and result["add1_closed"] is False
    assert (
        result["comparator_status"], result["comparator_exit_code"],
        result["comparator_rule"], result["comparator_diagnostic"],
    ) == ("NOT_DEMONSTRATED", 1, "11", "ADD1_NOT_CLOSED")
    assert all(
        metric["criterion_3a"] == "PASS"
        for metric in result["metric_results"].values()
    )


@pytest.mark.parametrize(
    ("comparator", "expected"),
    [
        (LaboratoryOutcome("FAIL", 1, "3a", diagnostic="MISMATCH"), ("FAIL", 1)),
        (
            LaboratoryOutcome(
                "NOT_DEMONSTRATED", 1, "14", diagnostic="OUT_OF_DECAY_DOMAIN"
            ),
            ("NOT_DEMONSTRATED", 1),
        ),
        (
            LaboratoryOutcome(
                "NOT_DEMONSTRATED", 1, "12", diagnostic="REFERENCE_LIMITED"
            ),
            ("NOT_DEMONSTRATED", 1),
        ),
        (LaboratoryOutcome("VERIFIED", 0, "10"), ("INSTRUMENT_ERROR", 2)),
    ],
)
def test_inactive_ordinary_preserves_nonpass_comparator_and_policy(
    comparator: LaboratoryOutcome, expected: tuple[str, int]
) -> None:
    result = _ordinary_projection(comparator)
    assert (result["status"], result["exit_code"]) == expected
    assert result["comparator_status"] == comparator.status
    assert result["comparator_exit_code"] == comparator.exit_code
    assert result["comparator_rule"] == comparator.rule
    assert result["comparator_diagnostic"] == comparator.diagnostic
    assert result["verified"] is False and result["add1_closed"] is False


@pytest.mark.parametrize(
    "terminal",
    [
        _OrdinaryTerminalEvidence(binding_ok=False),
        _OrdinaryTerminalEvidence(pins_ok=False),
        _OrdinaryTerminalEvidence(all_required_intervals_valid=False),
        _OrdinaryTerminalEvidence(process_group_terminal=False),
        _OrdinaryTerminalEvidence(cleanup="NOT_CONFIRMED"),
    ],
)
def test_inactive_ordinary_structural_or_cleanup_failure_is_exit_two(
    terminal: _OrdinaryTerminalEvidence,
) -> None:
    comparator = LaboratoryOutcome("FAIL", 1, "3a", diagnostic="MISMATCH")
    result = _ordinary_projection(comparator, terminal=terminal)
    assert (result["status"], result["exit_code"], result["diagnostic"]) == (
        "INSTRUMENT_ERROR", 2, "ORDINARY_EVIDENCE_INVALID"
    )
    validate_result(result)


def test_inactive_ordinary_terminal_evidence_defaults_fail_closed() -> None:
    comparator = LaboratoryOutcome(
        "NOT_DEMONSTRATED", 1, "11", diagnostic="ADD1_NOT_CLOSED",
        hp_exact_zero_check_complete=True,
        metric_decisions={
            name: MetricDecision("PASS")
            for name in ("lambda", "A", "chi2_per_dof")
        },
    )
    result = _ordinary_projection(
        comparator, terminal=_OrdinaryTerminalEvidence()
    )
    assert (result["status"], result["exit_code"], result["diagnostic"]) == (
        "INSTRUMENT_ERROR", 2, "ORDINARY_EVIDENCE_INVALID"
    )
    validate_result(result)


def test_inactive_ordinary_missing_interval_is_exit_two_and_public_stays_locked(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    comparator = LaboratoryOutcome(
        "NOT_DEMONSTRATED", 1, "11", diagnostic="ADD1_NOT_CLOSED",
        metric_decisions={
            name: MetricDecision("PASS")
            for name in ("lambda", "A", "chi2_per_dof")
        },
    )
    result = _ordinary_projection(comparator, missing_interval=True)
    assert result["exit_code"] == 2

    def forbidden(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("ordinary projection reached an execution route")

    monkeypatch.setattr("idt_lab.t3_integration._execute_live_reference", forbidden)
    locked = orchestrate_job("run", _job())
    assert (locked["status"], locked["exit_code"], locked["diagnostic"]) == (
        "REFERENCE_UNAVAILABLE", 2, LIVE_LOCK_DIAGNOSTIC
    )
