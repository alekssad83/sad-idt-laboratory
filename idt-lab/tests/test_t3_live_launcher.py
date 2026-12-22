from __future__ import annotations

import base64
import csv
from dataclasses import replace
import hashlib
import inspect
import io
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import zipfile

import pytest

import idt_lab.t3_integration as integration
import idt_lab.t3_live_launcher as launcher
from idt_lab.canonical import canonical_json_bytes, parse_json_bytes
from idt_lab.subprocess_safety import SafeFailure, run_protected_json
from idt_lab.t3_integration import T3IntegrationError


EXAMPLE_PATH = Path(__file__).parents[1] / "examples" / "k9_synthetic.json"
SOURCE_ROOT = Path(__file__).parents[1] / "src"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _authority_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict[str, object], dict[str, object]]:
    run_id = "TA-P1-ONE-SHOT-TEST"
    root = tmp_path / run_id
    evidence = root / "EVIDENCE"
    venv = root / "venv"
    site = venv / "lib" / "python3.12" / "site-packages"
    package = site / "idt_lab"
    evidence.mkdir(parents=True)
    package.mkdir(parents=True)

    source_head = "7d92385e311c024fc1cd2f72013172269d7db1bb"
    files = {
        "decision_path": (tmp_path / "HUMAN_DECISION.md", b"synthetic decision\n"),
        "launcher_path": (root / "TRUSTED_LAUNCHER.py", b"# pinned launcher\n"),
        "build_report_path": (
            root / "BUILD_REPORT.txt",
            f"GIT_HEAD={source_head}\n".encode("ascii"),
        ),
        "core_path": (site / "r2_reference_v3.py", b"synthetic core\n"),
        "hp_worker_path": (package / "_hp_worker.py", b"synthetic HP worker\n"),
        "worker_path": (package / "_r2_worker.py", b"synthetic worker\n"),
        "sealed_result_path": (
            package / "instrument_cards" / "sealed.json",
            b"synthetic sealed evidence\n",
        ),
        "installed_wheel_path": (root / "idt_lab.whl", b"synthetic wheel\n"),
        "python_resolved_executable": (
            venv / "bin" / "python3.12-real",
            b"synthetic python\n",
        ),
        "pyvenv_cfg_path": (venv / "pyvenv.cfg", b"home = synthetic\n"),
    }
    for path, data in files.values():
        _write(path, data)
    python_path = venv / "bin" / "python"
    python_path.symlink_to("python3.12-real")
    job_bytes = canonical_json_bytes(parse_json_bytes(EXAMPLE_PATH.read_bytes()))
    input_path = root / "TA-P1.input.json"
    _write(input_path, job_bytes)
    imports = {
        "idt_lab": package / "__init__.py",
        "idt_lab._hp_worker": files["hp_worker_path"][0],
        "idt_lab._r2_worker": files["worker_path"][0],
        "r2_reference_v3": files["core_path"][0],
    }
    for path in imports.values():
        if not path.exists():
            _write(path, b"synthetic import\n")

    input_sha = "1" * 64
    core_sha = _sha(files["core_path"][1])
    worker_sha = _sha(files["worker_path"][1])
    hp_worker_sha = _sha(files["hp_worker_path"][1])
    sealed_sha = _sha(files["sealed_result_path"][1])
    hp_source_root = root / "hp-source"
    hp_source_root.mkdir()
    monkeypatch.setattr(launcher, "TA_P1_INPUT_SHA256", input_sha)
    monkeypatch.setattr(launcher, "TA_P1_R2_CORE_SHA256", core_sha)
    monkeypatch.setattr(launcher, "TA_P1_R2_WORKER_SHA256", worker_sha)
    monkeypatch.setattr(launcher, "TA_P1_SCIENTIFIC_RESULT_SHA256", sealed_sha)
    monkeypatch.setattr(launcher, "TA_P1_HP_WORKER_SHA256", hp_worker_sha)
    monkeypatch.setattr(launcher, "HP_CORE_AGGREGATE_SHA256", "2" * 64)
    monkeypatch.setattr(
        launcher,
        "build_hp_core_manifest",
        lambda _root: SimpleNamespace(aggregate_sha256="2" * 64),
    )

    authority_path = root / "AUTHORITY_RECORD.json"
    approval_path = root / "APPROVAL.json"
    value: dict[str, object] = {
        "add1_closed": False,
        "approval_path": str(approval_path),
        "approval_sha256": "0" * 64,
        "approved_by": "Human",
        "authority_record_path": str(authority_path),
        "authority_schema": launcher.AUTHORITY_SCHEMA,
        "build_report_path": str(files["build_report_path"][0]),
        "build_report_sha256": _sha(files["build_report_path"][1]),
        "case_id": "TA-P1",
        "core_path": str(files["core_path"][0]),
        "core_sha256": core_sha,
        "cwd": str(root),
        "decision_id": "HD-T3-TA-P1-LIVE-TEST",
        "decision_path": str(files["decision_path"][0]),
        "decision_sha256": _sha(files["decision_path"][1]),
        "evidence_directory": str(evidence),
        "execution_class": "LIVE_QUALIFIED_HP_R2_T3",
        "guard_path": str(evidence / "RUN_GUARD.json"),
        "hp_core_sha256": "2" * 64,
        "hp_source_root": str(hp_source_root),
        "hp_worker_path": str(files["hp_worker_path"][0]),
        "hp_worker_sha256": hp_worker_sha,
        "import_origins": {key: str(path) for key, path in imports.items()},
        "input_path": str(input_path),
        "input_sha256": input_sha,
        "installed_package_root": str(package),
        "installed_wheel_path": str(files["installed_wheel_path"][0]),
        "installed_wheel_sha256": _sha(files["installed_wheel_path"][1]),
        "job_bytes_sha256": _sha(job_bytes),
        "launcher_path": str(files["launcher_path"][0]),
        "launcher_sha256": _sha(files["launcher_path"][1]),
        "live_scope": "TA_P1_HP_R2_T3",
        "one_shot_count": 1,
        "outcome_path": str(evidence / "OUTCOME.json"),
        "python_executable": str(python_path),
        "python_executable_link_target": "python3.12-real",
        "python_executable_sha256": _sha(files["python_resolved_executable"][1]),
        "python_resolved_executable": str(files["python_resolved_executable"][0]),
        "pyvenv_cfg_path": str(files["pyvenv_cfg_path"][0]),
        "pyvenv_cfg_sha256": _sha(files["pyvenv_cfg_path"][1]),
        "result_path": str(evidence / "RESULT.json"),
        "run_id": run_id,
        "run_root": str(root),
        "runtime_wheels": [
            {
                "name": "idt-lab",
                "path": str(files["installed_wheel_path"][0]),
                "sha256": _sha(files["installed_wheel_path"][1]),
                "version": "0.1.0",
            }
        ],
        "sealed_result_path": str(files["sealed_result_path"][0]),
        "sealed_result_sha256": sealed_sha,
        "site_packages_root": str(site),
        "source_git_head": source_head,
        "termination_grace_seconds": "0.5",
        "timeout_seconds": "900",
        "venv_root": str(venv),
        "verified_available": False,
        "worker_path": str(files["worker_path"][0]),
        "worker_sha256": worker_sha,
    }
    approval = {
        "approval_schema": launcher.APPROVAL_SCHEMA,
        "decision_id": value["decision_id"],
        "approved_by": "Human",
        "approved_scope": value["live_scope"],
        "run_id": value["run_id"],
        "case_id": value["case_id"],
        "input_sha256": value["input_sha256"],
        "source_git_head": value["source_git_head"],
        "installed_wheel_sha256": value["installed_wheel_sha256"],
        "launcher_sha256": value["launcher_sha256"],
        "timeout_seconds": value["timeout_seconds"],
        "termination_grace_seconds": value["termination_grace_seconds"],
        "run_once_no_retry": True,
        "add1_closed": False,
        "t3_accepted": False,
        "r2_normative": False,
        "verified_available": False,
        "limitations": ["SYNTHETIC_TEST_ONLY"],
    }
    approval_path.write_bytes(canonical_json_bytes(approval))
    value["approval_sha256"] = _sha(approval_path.read_bytes())
    authority_path.write_bytes(canonical_json_bytes(value))
    pins: dict[str, object] = {
        "authority_record_path": authority_path,
        "expected_authority_sha256": _sha(authority_path.read_bytes()),
        "decision_path": files["decision_path"][0],
        "expected_decision_sha256": value["decision_sha256"],
        "expected_decision_id": value["decision_id"],
        "expected_run_id": run_id,
        "expected_run_root": root,
        "launcher_path": files["launcher_path"][0],
        "expected_launcher_sha256": value["launcher_sha256"],
    }
    return value, pins


def _fixed_fixture_authority(value: dict[str, object]) -> dict[str, object]:
    fixed = dict(value)
    fixed.pop("sealed_result_path")
    fixed.pop("sealed_result_sha256")
    fixed.update(
        {
            "authority_schema": launcher.FIXED_FIXTURE_AUTHORITY_SCHEMA,
            "case_id": "TA-CONSTANT",
            "fixture_profile_sha256": launcher.FIXED_FIXTURE_PROFILE_SHA256,
            "fixture_set_sha256": launcher.FIXTURE_SET_SHA256,
            "input_sha256": (
                "a47f1a670d182660d103d053e82f0bfda3e97cff3c6443bfbc6313ba9dae46fb"
            ),
            "job_bytes_sha256": (
                "5fa48cb3b6a0db75f11bcc9c1cb0c4d6f48efd5c1ababd220980e1afa24e7f41"
            ),
            "live_scope": "FIXED_FIXTURE_HP_R2_T3",
            "termination_grace_seconds": "0.5",
            "timeout_seconds": "30",
            "worker_sha256": launcher.FIXED_FIXTURE_R2_WORKER_SHA256,
        }
    )
    return fixed


def _capability(tmp_path: Path) -> integration._OneShotReferenceCapability:
    run_id = "GUARD-TEST"
    root = tmp_path / run_id
    evidence = root / "EVIDENCE"
    evidence.mkdir(parents=True)
    return integration._OneShotReferenceCapability(
        authority_record_path=root / "AUTHORITY_RECORD.json",
        authority_record_sha256="1" * 64,
        decision_id="HD-TEST",
        decision_path=tmp_path / "decision.md",
        decision_sha256="2" * 64,
        approved_by="Human",
        run_id=run_id,
        run_root=root,
        baseline_git_head="1" * 40,
        installed_package_sha256="3" * 64,
        input_sha256=integration.TA_P1_INPUT_SHA256,
        hp_core_sha256=integration.HP_CORE_AGGREGATE_SHA256,
        hp_worker_sha256=integration.TA_P1_HP_WORKER_SHA256,
        core_sha256=integration.TA_P1_R2_CORE_SHA256,
        worker_sha256=integration.TA_P1_R2_WORKER_SHA256,
        sealed_result_sha256=integration.TA_P1_SCIENTIFIC_RESULT_SHA256,
        hp_worker_path=tmp_path / "hp-worker.py",
        hp_source_root=tmp_path / "hp-source",
        worker_path=tmp_path / "worker.py",
        cwd=tmp_path,
        evidence_directory=evidence,
        guard_path=evidence / "RUN_GUARD.json",
        result_path=evidence / "RESULT.json",
        outcome_path=evidence / "OUTCOME.json",
        timeout_seconds=900,
        termination_grace_seconds=0.5,
    )


def test_production_entry_has_no_injectable_validator_or_token() -> None:
    parameters = inspect.signature(launcher._execute_pinned_ta_p1_authority).parameters
    assert "runtime_validator" not in parameters
    source = Path(launcher.__file__).read_text(encoding="utf-8")
    assert "_TRUSTED_LAUNCHER_TOKEN" not in source
    assert "_ACTIVE_LIVE_REFERENCE_AUTHORIZATION" not in source
    assert "def main(" not in source
    assert "os.environ" not in source
    assert launcher.__all__ == []


def test_live_capability_and_boundary_reject_synthetic_execution_class(
    tmp_path: Path,
) -> None:
    capability = _capability(tmp_path)
    with pytest.raises(ValueError, match="execution_class"):
        replace(capability, execution_class="SYNTHETIC_T4_FAKE_WORKERS")
    live_source = inspect.getsource(integration._execute_live_reference)
    assert "SYNTHETIC_T4_FAKE_WORKERS" not in live_source
    assert "run_verified_live_hp" in live_source
    assert "run_gated_live_r2" in live_source


def test_worker_source_bytes_match_current_fixed_fixture_pin_without_monkeypatch() -> None:
    package_root = Path(integration.__file__).resolve().parent
    assert _sha((package_root / "_hp_worker.py").read_bytes()) == (
        integration.TA_P1_HP_WORKER_SHA256
    )
    assert _sha((package_root / "_r2_worker.py").read_bytes()) == (
        integration.FIXED_FIXTURE_R2_WORKER_SHA256
    )
    assert integration.TA_P1_R2_WORKER_SHA256 == (
        "30f24b777e3799d7fa199a8ac52c573cdd2e9c50859e5e5e6c74c72d26c2330a"
    )


def test_real_launcher_protocol_passes_pins_and_fails_before_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, pins = _authority_fixture(tmp_path, monkeypatch)
    launcher_path = Path(str(value["launcher_path"]))
    wrapper = f"""from pathlib import Path
import sys
sys.path.insert(0, {str(SOURCE_ROOT)!r})
from idt_lab.t3_live_launcher import _execute_pinned_ta_p1_authority
if len(sys.argv) != 3:
    raise SystemExit(64)
_execute_pinned_ta_p1_authority(
    authority_record_path=Path({str(pins['authority_record_path'])!r}),
    expected_authority_sha256=sys.argv[1],
    decision_path=Path({str(pins['decision_path'])!r}),
    expected_decision_sha256={str(pins['expected_decision_sha256'])!r},
    expected_decision_id={str(pins['expected_decision_id'])!r},
    expected_run_id={str(pins['expected_run_id'])!r},
    expected_run_root=Path({str(pins['expected_run_root'])!r}),
    launcher_path=Path(__file__),
    expected_launcher_sha256=sys.argv[2],
)
""".encode("utf-8")
    launcher_path.write_bytes(wrapper)
    value.update(
        {
            "input_sha256": integration.TA_P1_INPUT_SHA256,
            "core_sha256": integration.TA_P1_R2_CORE_SHA256,
            "worker_sha256": integration.TA_P1_R2_WORKER_SHA256,
            "sealed_result_sha256": integration.TA_P1_SCIENTIFIC_RESULT_SHA256,
            "hp_core_sha256": integration.HP_CORE_AGGREGATE_SHA256,
            "hp_worker_sha256": integration.TA_P1_HP_WORKER_SHA256,
            "launcher_sha256": _sha(wrapper),
        }
    )
    approval_path = Path(str(value["approval_path"]))
    approval = json.loads(approval_path.read_bytes())
    for name in (
        "input_sha256", "source_git_head", "installed_wheel_sha256",
        "launcher_sha256", "timeout_seconds", "termination_grace_seconds",
    ):
        approval[name] = value[name]
    approval_bytes = canonical_json_bytes(approval)
    approval_path.write_bytes(approval_bytes)
    value["approval_sha256"] = _sha(approval_bytes)
    authority_path = Path(str(value["authority_record_path"]))
    authority_bytes = canonical_json_bytes(value)
    authority_path.write_bytes(authority_bytes)
    authority_sha = _sha(authority_bytes)
    approval_path.write_bytes(approval_bytes + b" ")
    records: list[dict[str, object]] = []
    with pytest.raises(SafeFailure, match="CHILD_NONZERO_EXIT"):
        run_protected_json(
            launcher_path,
            {"schema": "idt-lab-launcher-invocation-1"},
            cwd=Path(str(value["run_root"])),
            python_executable=Path(sys.executable),
            script_arguments=(authority_sha, str(value["launcher_sha256"])),
            trace_sink=records.append,
        )
    assert len(records) == 1
    assert records[0]["argv"][-2:] == [authority_sha, value["launcher_sha256"]]
    assert records[0]["terminal_state"] == "CONTROLLED_FAILURE"
    assert not Path(str(value["guard_path"])).exists()


def test_success_persists_result_and_terminal_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, pins = _authority_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(launcher, "_default_runtime_validator", lambda _value: None)

    traces: list[dict[str, object]] = []

    def stub_live(*_args: object, **kwargs: object) -> dict[str, object]:
        capability = kwargs["authorization"]
        kwargs["trace_sink"]({"role": "HP", "terminal_state": "SUCCESS"})
        integration._consume_durable_one_shot_guard(capability)
        return {
            "add1_closed": False,
            "execution_class": "LIVE_QUALIFIED_HP_R2_T3",
            "execution_mode": "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3",
            "r2_normative_status": "NON_NORMATIVE",
            "verified": False,
        }

    monkeypatch.setattr(launcher, "_execute_live_reference", stub_live)
    result = launcher._execute_pinned_ta_p1_authority(
        **pins, trace_sink=traces.append
    )
    assert result["verified"] is False
    outcome = parse_json_bytes(Path(str(value["outcome_path"])).read_bytes())
    assert outcome["state"] == "COMPLETED_SUCCESS"
    assert outcome["verified"] is False
    assert Path(str(value["guard_path"])).is_file()
    assert Path(str(value["result_path"])).is_file()
    assert traces == [{"role": "HP", "terminal_state": "SUCCESS"}]


def test_report_envelope_owns_and_requires_both_child_traces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def stub_execution(**kwargs: object) -> dict[str, object]:
        sink = kwargs["trace_sink"]
        sink({"record_schema": "idt-lab-execution-child-1", "role": "HP"})
        sink({"record_schema": "idt-lab-execution-child-1", "role": "R2"})
        return {"status": "NOT_DEMONSTRATED", "verified": False}

    monkeypatch.setattr(
        launcher, "_execute_pinned_ta_p1_authority", stub_execution
    )
    envelope = launcher._execute_pinned_ta_p1_report_envelope(pin="value")
    assert envelope["schema"] == "idt-lab-trusted-launcher-output-1"
    assert [record["role"] for record in envelope["children"]] == ["HP", "R2"]

    def incomplete(**kwargs: object) -> dict[str, object]:
        kwargs["trace_sink"](
            {"record_schema": "idt-lab-execution-child-1", "role": "HP"}
        )
        return {"status": "NOT_DEMONSTRATED", "verified": False}

    monkeypatch.setattr(
        launcher, "_execute_pinned_ta_p1_authority", incomplete
    )
    with pytest.raises(T3IntegrationError, match="complete HP/R2"):
        launcher._execute_pinned_ta_p1_report_envelope(pin="value")


def test_worker_failure_persists_failure_outcome_and_consumes_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, pins = _authority_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(launcher, "_default_runtime_validator", lambda _value: None)

    def fail_after_claim(*_args: object, **kwargs: object) -> object:
        integration._consume_durable_one_shot_guard(kwargs["authorization"])
        failure = TimeoutError("synthetic")
        raise integration._GuardClaimedExecutionError(failure) from failure

    monkeypatch.setattr(launcher, "_execute_live_reference", fail_after_claim)
    with pytest.raises(TimeoutError):
        launcher._execute_pinned_ta_p1_authority(**pins)
    outcome = parse_json_bytes(Path(str(value["outcome_path"])).read_bytes())
    assert outcome["state"] == "COMPLETED_FAILURE"
    assert outcome["diagnostic"] == "TimeoutError"
    assert Path(str(value["guard_path"])).exists()
    with pytest.raises(T3IntegrationError, match="already exists"):
        launcher._execute_pinned_ta_p1_authority(**pins)


def test_concurrent_launcher_loser_never_writes_winner_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, pins = _authority_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(launcher, "_default_runtime_validator", lambda _value: None)
    real_initial_state = launcher._assert_initial_durable_state
    both_validated = threading.Barrier(2)
    winner_entered_transport = threading.Event()
    release_winner = threading.Event()
    loser_finished = threading.Event()
    lock = threading.Lock()
    transport_calls = 0
    results: list[dict[str, object]] = []
    failures: list[Exception] = []

    def synchronized_initial_state(capability: object) -> None:
        real_initial_state(capability)
        both_validated.wait(timeout=5)

    def stub_live(*_args: object, **kwargs: object) -> dict[str, object]:
        nonlocal transport_calls
        integration._consume_durable_one_shot_guard(kwargs["authorization"])
        with lock:
            transport_calls += 1
        winner_entered_transport.set()
        if not release_winner.wait(timeout=5):
            raise TimeoutError("test did not release synthetic transport")
        return {
            "add1_closed": False,
            "execution_class": "LIVE_QUALIFIED_HP_R2_T3",
            "execution_mode": "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3",
            "r2_normative_status": "NON_NORMATIVE",
            "verified": False,
        }

    def invoke() -> None:
        try:
            results.append(launcher._execute_pinned_ta_p1_authority(**pins))
        except Exception as exc:
            failures.append(exc)
            loser_finished.set()

    monkeypatch.setattr(
        launcher, "_assert_initial_durable_state", synchronized_initial_state
    )
    monkeypatch.setattr(launcher, "_execute_live_reference", stub_live)
    threads = [threading.Thread(target=invoke) for _ in range(2)]
    for thread in threads:
        thread.start()
    assert winner_entered_transport.wait(timeout=5)
    assert loser_finished.wait(timeout=5)
    guard_path = Path(str(value["guard_path"]))
    guard_before_release = guard_path.read_bytes()
    assert not Path(str(value["result_path"])).exists()
    assert not Path(str(value["outcome_path"])).exists()
    release_winner.set()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()

    assert transport_calls == 1
    assert len(results) == 1
    assert len(failures) == 1
    assert isinstance(failures[0], integration._GuardAlreadyClaimedError)
    assert guard_path.read_bytes() == guard_before_release
    outcome = parse_json_bytes(Path(str(value["outcome_path"])).read_bytes())
    assert outcome["state"] == "COMPLETED_SUCCESS"
    assert Path(str(value["result_path"])).is_file()


@pytest.mark.parametrize(
    "pin,bad",
    [
        ("expected_decision_sha256", "0" * 64),
        ("expected_decision_id", "WRONG"),
        ("expected_run_id", "WRONG"),
        ("expected_launcher_sha256", "0" * 64),
        ("expected_authority_sha256", "0" * 64),
    ],
)
def test_external_pin_mismatch_fails_before_runtime(
    pin: str, bad: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _value, pins = _authority_fixture(tmp_path, monkeypatch)
    pins[pin] = bad
    monkeypatch.setattr(
        launcher,
        "_default_runtime_validator",
        lambda _value: pytest.fail("pin mismatch must precede runtime"),
    )
    with pytest.raises(T3IntegrationError):
        launcher._execute_pinned_ta_p1_authority(**pins)


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("run_id", "WRONG"),
        ("launcher_sha256", "0" * 64),
        ("run_once_no_retry", False),
        ("t3_accepted", True),
    ],
)
def test_approval_mismatch_fails_before_runtime_and_guard(
    field: str, bad: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, pins = _authority_fixture(tmp_path, monkeypatch)
    approval_path = Path(str(value["approval_path"]))
    approval = parse_json_bytes(approval_path.read_bytes())
    approval[field] = bad
    approval_path.write_bytes(canonical_json_bytes(approval))
    value["approval_sha256"] = _sha(approval_path.read_bytes())
    authority_path = Path(str(value["authority_record_path"]))
    authority_path.write_bytes(canonical_json_bytes(value))
    pins["expected_authority_sha256"] = _sha(authority_path.read_bytes())
    monkeypatch.setattr(
        launcher, "_default_runtime_validator",
        lambda _value: pytest.fail("approval mismatch must precede runtime"),
    )
    with pytest.raises(T3IntegrationError, match="approval"):
        launcher._execute_pinned_ta_p1_authority(**pins)
    assert not Path(str(value["guard_path"])).exists()


@pytest.mark.parametrize(
    "field,bad,match",
    [
        ("authority_schema", "wrong", "schema"),
        ("approved_by", "self", "approver"),
        ("case_id", "TA-GROWTH", "case ID"),
        ("execution_class", "STUB", "execution class"),
        ("one_shot_count", True, "one-shot"),
        ("verified_available", True, "status promotion"),
        ("source_git_head", "0" * 39, "source_git_head"),
    ],
)
def test_wrong_authority_fields_fail_closed(
    field: str, bad: object, match: str, tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    value, _pins = _authority_fixture(tmp_path, monkeypatch)
    value[field] = bad
    with pytest.raises(T3IntegrationError, match=match):
        launcher._validate_static_authority(value)


def test_fixed_fixture_authority_schema_is_exact_and_lifecycle_bounded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy, _pins = _authority_fixture(tmp_path, monkeypatch)
    fixed = _fixed_fixture_authority(legacy)
    launcher._validate_static_authority(fixed)
    assert set(fixed) == launcher._FIXED_FIXTURE_AUTHORITY_KEYS

    for field in ("fixture_set_sha256", "fixture_profile_sha256"):
        invalid = dict(fixed)
        invalid[field] = "0" * 64
        with pytest.raises(T3IntegrationError, match="profile identity"):
            launcher._validate_static_authority(invalid)

    cross_paired = dict(fixed)
    cross_paired["case_id"] = "TA-GROWTH"
    with pytest.raises(T3IntegrationError, match="binding mismatch"):
        launcher._validate_static_authority(cross_paired)

    consumed = dict(fixed)
    consumed.update(
        {
            "case_id": "TA-P1",
            "input_sha256": (
                "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e"
            ),
            "job_bytes_sha256": (
                "9253fb08377313b7ebc304cfba50124405ad33021f7d5c712c101f2c06e8c2c8"
            ),
        }
    )
    with pytest.raises(T3IntegrationError, match="lifecycle status denied"):
        launcher._validate_static_authority(consumed)

    extra = dict(fixed)
    extra["caller_authority"] = True
    forged_path = tmp_path / "forged.json"
    forged_bytes = canonical_json_bytes(extra)
    forged_path.write_bytes(forged_bytes)
    with pytest.raises(T3IntegrationError, match="schema fields mismatch"):
        launcher._load_authority(
            forged_path,
            _sha(forged_bytes),
        )


def test_fixed_fixture_installed_profile_substitution_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy, _pins = _authority_fixture(tmp_path, monkeypatch)
    fixed = _fixed_fixture_authority(legacy)
    worker_path = Path(str(fixed["worker_path"]))
    worker_path.write_bytes(
        (Path(integration.__file__).parent / "_r2_worker.py").read_bytes()
    )
    package_root = Path(str(fixed["installed_package_root"]))
    substituted_profile = package_root / "fixed_fixture_profile_v1.py"
    substituted_profile.write_bytes(b"# substituted profile\n")
    monkeypatch.setattr(
        launcher._fixed_fixture_profile,
        "__file__",
        str(substituted_profile),
    )
    with pytest.raises(T3IntegrationError, match="installed profile mismatch"):
        launcher._verify_bound_files(
            fixed,
            launcher_path=Path(str(fixed["launcher_path"])),
            expected_launcher_sha256=str(fixed["launcher_sha256"]),
            decision_path=Path(str(fixed["decision_path"])),
            expected_decision_sha256=str(fixed["decision_sha256"]),
        )


@pytest.mark.parametrize(
    "token,name,positive",
    [
        (True, "timeout", True), ("nan", "timeout", True),
        ("Infinity", "timeout", True), ("0", "timeout", True),
        ("-1", "timeout", True), ("0.1", "timeout", True),
        ("-0.5", "grace", False),
    ],
)
def test_invalid_numeric_values_fail_closed(token: object, name: str, positive: bool) -> None:
    with pytest.raises(T3IntegrationError):
        launcher._exact_limit(token, name, positive=positive)


def test_noncanonical_input_fails_before_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, pins = _authority_fixture(tmp_path, monkeypatch)
    job_path = Path(str(value["input_path"]))
    job = parse_json_bytes(job_path.read_bytes())
    noncanonical = json.dumps(job, indent=2).encode("utf-8")
    job_path.write_bytes(noncanonical)
    value["job_bytes_sha256"] = _sha(noncanonical)
    authority = Path(str(value["authority_record_path"]))
    authority.write_bytes(canonical_json_bytes(value))
    pins["expected_authority_sha256"] = _sha(authority.read_bytes())
    monkeypatch.setattr(launcher, "_default_runtime_validator", lambda _value: None)
    with pytest.raises(T3IntegrationError, match="not canonical"):
        launcher._execute_pinned_ta_p1_authority(**pins)
    assert not Path(str(value["guard_path"])).exists()


def test_o_excl_race_has_one_winner(tmp_path: Path) -> None:
    capability = _capability(tmp_path)
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def contender() -> None:
        barrier.wait()
        try:
            integration._consume_durable_one_shot_guard(capability)
        except T3IntegrationError:
            outcomes.append("blocked")
        else:
            outcomes.append("won")

    threads = [threading.Thread(target=contender) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["blocked", "won"]
    integration._require_durable_guard_consumed(capability)


def test_crash_after_consumption_is_indeterminate_and_not_reusable(tmp_path: Path) -> None:
    capability = _capability(tmp_path)
    integration._consume_durable_one_shot_guard(capability)
    assert capability.guard_path.exists()
    assert not capability.outcome_path.exists()
    with pytest.raises(T3IntegrationError, match="already exists"):
        integration._consume_durable_one_shot_guard(capability)


def test_darwin_full_sync_failure_leaves_consumed_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capability = _capability(tmp_path)
    monkeypatch.setattr(integration.sys, "platform", "darwin")
    monkeypatch.setattr(
        integration.fcntl,
        "fcntl",
        lambda *_args: (_ for _ in ()).throw(OSError("forced full sync failure")),
    )
    with pytest.raises(T3IntegrationError, match="full file sync"):
        integration._consume_durable_one_shot_guard(capability)
    assert capability.guard_path.exists()
    with pytest.raises(T3IntegrationError, match="already exists"):
        integration._consume_durable_one_shot_guard(capability)


def test_fsync_failure_leaves_consumed_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capability = _capability(tmp_path)
    monkeypatch.setattr(integration.sys, "platform", "linux")
    monkeypatch.setattr(
        integration.os,
        "fsync",
        lambda *_args: (_ for _ in ()).throw(OSError("forced fsync failure")),
    )
    with pytest.raises(T3IntegrationError, match="full file sync"):
        integration._consume_durable_one_shot_guard(capability)
    assert capability.guard_path.exists()


def test_result_sync_failure_is_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capability = _capability(tmp_path)
    monkeypatch.setattr(
        launcher,
        "_sync_regular_file",
        lambda *_args: (_ for _ in ()).throw(T3IntegrationError("forced sync")),
    )
    with pytest.raises(T3IntegrationError, match="forced sync"):
        launcher._write_durable_create_only(
            capability.result_path,
            capability.evidence_directory,
            b"synthetic result\n",
            diagnostic="result",
        )
    assert capability.result_path.exists()


def test_terminal_outcome_failure_preserves_consumed_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, pins = _authority_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(launcher, "_default_runtime_validator", lambda _value: None)
    def successful_after_claim(
        *_args: object, **kwargs: object
    ) -> dict[str, object]:
        integration._consume_durable_one_shot_guard(kwargs["authorization"])
        return {
            "add1_closed": False,
            "execution_class": "LIVE_QUALIFIED_HP_R2_T3",
            "execution_mode": "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3",
            "r2_normative_status": "NON_NORMATIVE",
            "verified": False,
        }

    monkeypatch.setattr(
        launcher, "_execute_live_reference", successful_after_claim
    )
    real_write = launcher._write_durable_create_only

    def fail_outcome(
        path: Path, evidence: Path, data: bytes, *, diagnostic: str
    ) -> None:
        if diagnostic == "outcome":
            raise T3IntegrationError("forced outcome failure")
        real_write(path, evidence, data, diagnostic=diagnostic)

    monkeypatch.setattr(launcher, "_write_durable_create_only", fail_outcome)
    with pytest.raises(T3IntegrationError, match="terminal outcome"):
        launcher._execute_pinned_ta_p1_authority(**pins)
    assert Path(str(value["guard_path"])).exists()
    assert Path(str(value["result_path"])).exists()
    assert not Path(str(value["outcome_path"])).exists()


@pytest.mark.parametrize("target", ["parent", "leaf"])
def test_symlink_components_are_rejected(target: str, tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    if target == "parent":
        link = tmp_path / "linked"
        link.symlink_to(real, target_is_directory=True)
        path = link / "evidence"
        (real / "evidence").mkdir()
    else:
        destination = tmp_path / "destination"
        destination.mkdir()
        path = tmp_path / "linked-evidence"
        path.symlink_to(destination, target_is_directory=True)
    with pytest.raises(T3IntegrationError, match="missing or unsafe"):
        descriptor = integration._open_directory_without_symlinks(path)
        os.close(descriptor)


def test_group_world_writable_component_is_rejected(tmp_path: Path) -> None:
    unsafe = tmp_path / "unsafe"
    unsafe.mkdir()
    unsafe.chmod(0o777)
    try:
        with pytest.raises(T3IntegrationError, match="permissions are unsafe"):
            descriptor = integration._open_directory_without_symlinks(unsafe)
            os.close(descriptor)
    finally:
        unsafe.chmod(0o700)


def _synthetic_wheel(path: Path, *, damage_record: bool = False) -> str:
    member = "demo/__init__.py"
    data = b"VALUE = 1\n"
    digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode("ascii")
    if damage_record:
        digest = "0" * len(digest)
    record_path = "demo-1.0.dist-info/RECORD"
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow([member, "sha256=" + digest, str(len(data))])
    writer.writerow([record_path, "", ""])
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(member, data)
        archive.writestr(record_path, output.getvalue().encode("utf-8"))
    return _sha(path.read_bytes())


def test_wheel_record_is_verified_and_mismatch_fails(tmp_path: Path) -> None:
    good = tmp_path / "good.whl"
    good_sha = _synthetic_wheel(good)
    assert launcher._wheel_record(good, good_sha) == {
        "demo/__init__.py": (_sha(b"VALUE = 1\n"), 10)
    }
    bad = tmp_path / "bad.whl"
    bad_sha = _synthetic_wheel(bad, damage_record=True)
    with pytest.raises(T3IntegrationError, match="RECORD verification"):
        launcher._wheel_record(bad, bad_sha)
    with pytest.raises(T3IntegrationError, match="wheel SHA-256"):
        launcher._wheel_record(good, "0" * 64)


def _synthetic_installed_distribution(
    site_packages: Path, *, name: str, bad_record_hash: bool = False
) -> tuple[dict[str, object], dict[str, tuple[str, int]], Path]:
    package_data = b"VALUE = 1\n"
    metadata_data = (
        f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n".encode()
    )
    package_path = site_packages / name / "__init__.py"
    dist_info = site_packages / f"{name}-1.0.dist-info"
    metadata_path = dist_info / "METADATA"
    record_path = dist_info / "RECORD"
    _write(package_path, package_data)
    _write(metadata_path, metadata_data)

    def record_digest(data: bytes) -> str:
        encoded = base64.urlsafe_b64encode(hashlib.sha256(data).digest())
        return encoded.rstrip(b"=").decode("ascii")

    package_digest = "0" * 43 if bad_record_hash else record_digest(package_data)
    output = io.StringIO()
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        [f"{name}/__init__.py", f"sha256={package_digest}", len(package_data)]
    )
    writer.writerow(
        [
            f"{name}-1.0.dist-info/METADATA",
            f"sha256={record_digest(metadata_data)}",
            len(metadata_data),
        ]
    )
    writer.writerow([f"{name}-1.0.dist-info/RECORD", "", ""])
    _write(record_path, output.getvalue().encode())
    payload = {
        f"{name}/__init__.py": (_sha(package_data), len(package_data)),
        f"{name}-1.0.dist-info/METADATA": (
            _sha(metadata_data),
            len(metadata_data),
        ),
    }
    return {"name": name, "version": "1.0"}, payload, package_path


def test_installed_distribution_record_authentic_positive_and_negative(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    venv = tmp_path / "venv"
    site_packages = venv / "lib" / "python3.12" / "site-packages"
    good_wheel, good_payload, good_package = _synthetic_installed_distribution(
        site_packages, name="record_good"
    )
    monkeypatch.syspath_prepend(str(site_packages))
    launcher._verify_installed_distribution(good_wheel, good_payload, venv)

    good_package.write_bytes(b"VALUE = 2\n")
    with pytest.raises(T3IntegrationError, match="payload mismatch"):
        launcher._verify_installed_distribution(good_wheel, good_payload, venv)

    bad_wheel, bad_payload, _bad_package = _synthetic_installed_distribution(
        site_packages, name="record_bad", bad_record_hash=True
    )
    with pytest.raises(T3IntegrationError, match="RECORD digest mismatch"):
        launcher._verify_installed_distribution(bad_wheel, bad_payload, venv)


def test_python_symlink_and_venv_identity_are_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, _pins = _authority_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(launcher.sys, "executable", value["python_executable"])
    monkeypatch.setattr(launcher.sys, "prefix", value["venv_root"])
    monkeypatch.setattr(launcher.sys, "base_prefix", str(tmp_path / "base"))
    launcher._verify_python_executable(value, Path(str(value["venv_root"])))
    value["python_executable_link_target"] = "wrong"
    with pytest.raises(T3IntegrationError, match="symlink identity"):
        launcher._verify_python_executable(value, Path(str(value["venv_root"])))


def _homebrew_python_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict[str, object], Path, Path, Path, dict[str, str]]:
    prefix = tmp_path / "usr/local"
    cellar = prefix / "Cellar"
    python_root = cellar / "python@3.12/3.12.14"
    framework = python_root / "Frameworks/Python.framework/Versions/3.12/Python"
    resolved = python_root / "Frameworks/Python.framework/Versions/3.12/bin/python3.12"
    opt = prefix / "opt"
    opt_link = opt / "python@3.12"
    venv = tmp_path / "runtime-venv"
    bin_root = venv / "bin"
    bin_root.mkdir(parents=True)
    framework.parent.mkdir(parents=True)
    resolved.parent.mkdir(parents=True)
    opt.mkdir(parents=True)
    framework.write_bytes(b"synthetic framework\n")
    resolved.write_bytes(b"synthetic python\n")
    opt_link.symlink_to("../Cellar/python@3.12/3.12.14")
    secondary = bin_root / "python3.12"
    secondary.symlink_to(opt_link / "bin/python3.12")
    python = bin_root / "python"
    python.symlink_to("python3.12")
    cellar.chmod(0o775)
    opt.chmod(0o775)
    for path in (
        cellar / "python@3.12",
        python_root,
        python_root / "Frameworks",
        python_root / "Frameworks/Python.framework",
        python_root / "Frameworks/Python.framework/Versions",
        python_root / "Frameworks/Python.framework/Versions/3.12",
    ):
        path.chmod(0o755)
    framework.chmod(0o755)
    resolved.chmod(0o755)

    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_PREFIX", prefix)
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_CELLAR", cellar)
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_PYTHON_ROOT", python_root)
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_OPT", opt)
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_OPT_LINK", opt_link)
    monkeypatch.setattr(
        launcher,
        "_TA_P1_HOMEBREW_OPT_LINK_TARGET",
        "../Cellar/python@3.12/3.12.14",
    )
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_PYTHON", resolved)
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_FRAMEWORK", framework)
    python_sha = _sha(resolved.read_bytes())
    framework_sha = _sha(framework.read_bytes())
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_PYTHON_SHA256", python_sha)
    monkeypatch.setattr(
        launcher, "_TA_P1_HOMEBREW_FRAMEWORK_SHA256", framework_sha
    )
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_PREFIX_UID", os.geteuid())
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_PREFIX_GID", os.getgid())
    monkeypatch.setattr(launcher, "_TA_P1_HOMEBREW_ADMIN_GID", os.getgid())
    monkeypatch.setattr(launcher.sys, "executable", str(python))
    monkeypatch.setattr(launcher.sys, "prefix", str(venv))
    monkeypatch.setattr(launcher.sys, "base_prefix", str(tmp_path / "base"))

    outputs = {
        "dscl": (
            "GroupMembers: "
            + " ".join(sorted(launcher._TA_P1_HOMEBREW_ADMIN_GUIDS))
            + "\nGroupMembership: aleksei root\n"
            + f"PrimaryGroupID: {os.getgid()}\n"
        ),
        "member": "user is a member of the group\n",
        "ls": "drwxr-xr-x 1 synthetic admin 0 Jan 1 00:00 path\n",
    }

    def identity_command(arguments: tuple[str, ...]) -> str:
        if arguments[0] == "/usr/bin/dscl":
            return outputs["dscl"]
        if arguments[0] == "/usr/bin/dsmemberutil":
            return outputs["member"]
        if arguments[0] == "/bin/ls":
            return outputs["ls"]
        if arguments[0] == "/usr/bin/otool":
            path = Path(arguments[-1])
            if path == resolved:
                dependencies = [str(framework), "/usr/lib/libSystem.B.dylib"]
            else:
                dependencies = [
                    str(
                        opt_link
                        / "Frameworks/Python.framework/Versions/3.12/Python"
                    ),
                    "/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation",
                    "/usr/lib/libSystem.B.dylib",
                ]
            return str(path) + ":\n" + "".join(
                f"\t{item} (compatibility version 1.0.0, current version 1.0.0)\n"
                for item in dependencies
            )
        raise AssertionError(arguments)

    monkeypatch.setattr(launcher, "_identity_command", identity_command)
    authority: dict[str, object] = {
        "source_git_head": launcher._TA_P1_HOMEBREW_SOURCE_HEAD,
        "python_executable_sha256": python_sha,
    }
    return authority, python, resolved, venv, outputs


def test_ta_p1_homebrew_python_exception_is_exact_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    authority, python, resolved, venv, _outputs = _homebrew_python_fixture(
        tmp_path, monkeypatch
    )
    assert launcher._verify_ta_p1_homebrew_python(
        authority, python, resolved, venv
    ) == resolved.read_bytes()

    authority["source_git_head"] = "0" * 40
    with pytest.raises(T3IntegrationError, match="does not match TA-P1 pins"):
        launcher._verify_ta_p1_homebrew_python(authority, python, resolved, venv)


@pytest.mark.parametrize(
    "failure", ["world_write", "acl", "nested", "member", "hash", "path"]
)
def test_ta_p1_homebrew_python_exception_rejects_identity_drift(
    failure: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    authority, python, resolved, venv, outputs = _homebrew_python_fixture(
        tmp_path, monkeypatch
    )
    if failure == "world_write":
        launcher._TA_P1_HOMEBREW_CELLAR.chmod(0o777)
    elif failure == "acl":
        outputs["ls"] += " 0: group:everyone allow write\n"
    elif failure == "nested":
        outputs["dscl"] += "NestedGroups: DEADBEEF-DEAD-BEEF-DEAD-BEEFDEADBEEF\n"
    elif failure == "member":
        outputs["dscl"] = outputs["dscl"].replace(
            "GroupMembership: aleksei root", "GroupMembership: aleksei root other"
        )
    elif failure == "hash":
        authority["python_executable_sha256"] = "0" * 64
    else:
        resolved = tmp_path / "other-python"
    with pytest.raises(T3IntegrationError):
        launcher._verify_ta_p1_homebrew_python(authority, python, resolved, venv)


def test_python_exception_cannot_replace_general_validator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, _pins = _authority_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        launcher,
        "_verify_ta_p1_homebrew_python",
        lambda *_args: pytest.fail("safe path must not use Homebrew exception"),
    )
    monkeypatch.setattr(launcher.sys, "executable", value["python_executable"])
    monkeypatch.setattr(launcher.sys, "prefix", value["venv_root"])
    monkeypatch.setattr(launcher.sys, "base_prefix", str(tmp_path / "base"))
    launcher._verify_python_executable(value, Path(str(value["venv_root"])))


def test_import_origin_mismatch_fails_after_runtime_closure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    value, _pins = _authority_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(launcher, "_verify_python_executable", lambda *_args: None)

    class Distribution:
        metadata = {"Name": "idt-lab"}
        version = "0.1.0"

    monkeypatch.setattr(
        launcher.importlib.metadata,
        "distributions",
        lambda **_kwargs: [Distribution()],
    )
    monkeypatch.setattr(launcher, "_wheel_record", lambda *_args: {})
    monkeypatch.setattr(
        launcher, "_verify_installed_distribution", lambda *_args: None
    )

    class Spec:
        origin = str(tmp_path / "wrong" / "module.py")

    monkeypatch.setattr(launcher.importlib.util, "find_spec", lambda _name: Spec())
    with pytest.raises(T3IntegrationError, match="import origin mismatch"):
        launcher._default_runtime_validator(value)


def test_status_promotion_is_rejected() -> None:
    for key, value in (
        ("verified", True),
        ("add1_closed", True),
        ("r2_normative_status", "NORMATIVE"),
    ):
        result = {
            "add1_closed": False,
            "execution_class": "LIVE_QUALIFIED_HP_R2_T3",
            "execution_mode": "SEPARATELY_AUTHORIZED_LIVE_HP_R2_T3",
            "r2_normative_status": "NON_NORMATIVE",
            "verified": False,
        }
        result[key] = value
        with pytest.raises(T3IntegrationError, match="status promotion"):
            launcher._assert_non_normative_result(result)
