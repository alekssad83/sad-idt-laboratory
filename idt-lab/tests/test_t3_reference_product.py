from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
import hashlib
from importlib.resources import files
import inspect
import json
from pathlib import Path

import pytest

import idt_lab.t3_integration as integration
from idt_lab._hp_worker import HP_CORE_AGGREGATE_SHA256
from idt_lab._r2_worker import process_request
from idt_lab.admitted_case import admit_and_bind_k9_job
from idt_lab.canonical import canonical_json_bytes, parse_json_bytes
from idt_lab.cli import main
from idt_lab.contracts import (
    TA_P1_INPUT_SHA256,
    TA_P1_R2_CORE_SHA256,
    TA_P1_R2_WORKER_SHA256,
    TA_P1_SCIENTIFIC_RESULT_SHA256,
)
from idt_lab.subprocess_safety import SafeFailure
from idt_lab.t3_integration import (
    T3IntegrationError,
    _OneShotReferenceCapability,
    _ReferenceRunnerOutput,
    _execute_live_reference,
    _execute_reference_with_runner,
)
from idt_lab.worker_protocol import build_request, build_response, parse_response


EXAMPLE_PATH = Path(__file__).parents[1] / "examples" / "k9_synthetic.json"
SEALED_PATH = (
    Path(__file__).parents[1]
    / "src"
    / "idt_lab"
    / "instrument_cards"
    / "r2-v3-ta-p1-sealed.json"
)
CARD_PATH = (
    Path(__file__).parents[1]
    / "src"
    / "idt_lab"
    / "instrument_cards"
    / "r2-v3.json"
)


def _job() -> dict[str, object]:
    value = parse_json_bytes(EXAMPLE_PATH.read_bytes())
    assert type(value) is dict
    return value


def _sealed_result() -> dict[str, object]:
    value = parse_json_bytes(SEALED_PATH.read_bytes())
    assert type(value) is dict
    return value


def _capability(tmp_path: Path) -> _OneShotReferenceCapability:
    run_id = "TA-P1-ONE-SHOT-FUTURE"
    run_root = tmp_path / run_id
    evidence = run_root / "EVIDENCE"
    return _OneShotReferenceCapability(
        authority_record_path=run_root / "AUTHORITY_RECORD.json",
        authority_record_sha256="1" * 64,
        decision_id="HD-T3-TEST",
        decision_path=tmp_path / "HUMAN_DECISION.md",
        decision_sha256="3" * 64,
        approved_by="Human",
        run_id=run_id,
        run_root=run_root,
        baseline_git_head="1966b11e4805721482e7cbd75ccda21b544e11ef",
        installed_package_sha256="2" * 64,
        input_sha256=TA_P1_INPUT_SHA256,
        hp_core_sha256=HP_CORE_AGGREGATE_SHA256,
        hp_worker_sha256=integration.TA_P1_HP_WORKER_SHA256,
        core_sha256=TA_P1_R2_CORE_SHA256,
        worker_sha256=TA_P1_R2_WORKER_SHA256,
        sealed_result_sha256=TA_P1_SCIENTIFIC_RESULT_SHA256,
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


def _worker_response(
    projection: bytes,
    *,
    scientific: dict[str, object] | None = None,
    response_input_sha256: str = TA_P1_INPUT_SHA256,
    response_core_sha256: str = TA_P1_R2_CORE_SHA256,
    claimed_result_sha256: str = TA_P1_SCIENTIFIC_RESULT_SHA256,
) -> bytes:
    if scientific is None:
        scientific = _sealed_result()
    result = {
        "evidence_classification": "HISTORICAL_NON_NORMATIVE",
        "raw_r2_result": {**scientific, "seconds": Decimal("0.001")},
        "scientific_result": scientific,
        "scientific_result_sha256": claimed_result_sha256,
    }
    return build_response(
        result,
        instrument_id="r2-v3",
        input_sha256=response_input_sha256,
        core_sha256=response_core_sha256,
    )


def _hp_response(projection: bytes) -> object:
    result = {
        "primary_50": {
            "diagnostics": {"exact_zero_check_complete": True,
                            "mathematical_zero_status": "PROVEN_NONZERO",
                            "zero_chi2_proof": {"status": "PROVEN_NONZERO"}},
            "full_decimal": {"lambda": "1", "A": "1", "chi2_per_dof": "1"},
            "status": "OK"},
        "repeat_70": {"full_decimal": {"lambda": "1", "A": "1", "chi2_per_dof": "1"}, "status": "OK"},
        "decimal_50_70_self_check": {"pass": True},
    }
    digest = hashlib.sha256(projection).hexdigest()
    return parse_response(
        build_response(
            result,
            instrument_id="k9-hp-v0.4",
            input_sha256=digest,
            core_sha256=HP_CORE_AGGREGATE_SHA256,
        ),
        expected_instrument_id="k9-hp-v0.4",
        expected_input_sha256=digest,
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )


def _live_arguments(capability: _OneShotReferenceCapability) -> dict[str, object]:
    return {
        "authorization": capability,
        "hp_worker": capability.hp_worker_path,
        "hp_source_root": capability.hp_source_root,
        "worker": capability.worker_path,
        "cwd": capability.cwd,
        "timeout_seconds": capability.timeout_seconds,
        "termination_grace_seconds": capability.termination_grace_seconds,
    }


def _real_stub_runner(projection: bytes) -> _ReferenceRunnerOutput:
    request = build_request(
        projection,
        instrument_id="r2-v3",
        expected_core_sha256=TA_P1_R2_CORE_SHA256,
    )

    def finite_stub(case: dict[str, object]) -> dict[str, object]:
        result = deepcopy(_sealed_result())
        result["seconds"] = Decimal("0.001")
        assert case == {
            "case_id": "TA-P1",
            "t": ["0", "1", "2", "3"],
            "y": [100, 80, 60, 40],
        }
        return result

    return _ReferenceRunnerOutput(
        process_request(request, run_case=finite_stub),
        TA_P1_R2_WORKER_SHA256,
    )


def _contains_key(value: object, forbidden: set[str]) -> bool:
    if type(value) is dict:
        return bool(forbidden.intersection(value)) or any(
            _contains_key(item, forbidden) for item in value.values()
        )
    if type(value) is list:
        return any(_contains_key(item, forbidden) for item in value)
    return False


def _verify_sha256_manifest(root: Path, name: str) -> None:
    for line in (root / name).read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        digest, relative = line.split("  ", 1)
        assert hashlib.sha256((root / relative).read_bytes()).hexdigest() == digest


def test_archived_ta_p1_evidence_replays_read_only_with_primary_50() -> None:
    hp_root = Path(
        "/Users/aleksei/IDT_ARCHIVE/K9/T3_HP_FIRST_LIVE_031_20261103"
    )
    r2_root = Path(
        "/Users/aleksei/IDT_ARCHIVE/K9/T3_R2_FIRST_LIVE_038_20261103"
    )
    if not hp_root.is_dir() or not r2_root.is_dir():
        pytest.skip("ARCHIVED_REPLAY=BLOCKED: local archive is unavailable")
    _verify_sha256_manifest(hp_root, "MANIFEST_SHA256SUMS_033")
    _verify_sha256_manifest(r2_root, "MANIFEST_SHA256SUMS_038")

    hp_bytes = (hp_root / "TA-P1.raw_result.json").read_bytes()
    r2_bytes = (r2_root / "TA-P1.scientific_result.json").read_bytes()
    hp_projection = (hp_root / "TA-P1.projection.json").read_bytes()
    r2_projection = (r2_root / "TA-P1.projection.json").read_bytes()
    assert hashlib.sha256(hp_bytes).hexdigest() == (
        "7e552240efdf7bcb46f53c2839d9760b1bc1a47c13e8501291a976a14df86288"
    )
    assert hashlib.sha256(r2_bytes).hexdigest() == TA_P1_SCIENTIFIC_RESULT_SHA256
    assert hp_projection == r2_projection
    assert hashlib.sha256(hp_projection).hexdigest() == TA_P1_INPUT_SHA256

    hp_metadata = json.loads(
        (hp_root / "TA-P1.execution_metadata.json").read_bytes()
    )
    r2_metadata = json.loads(
        (r2_root / "TA-P1.execution_metadata.json").read_bytes()
    )
    assert hp_metadata["input_sha256"] == TA_P1_INPUT_SHA256
    assert hp_metadata["persisted_raw_result_sha256"] == hashlib.sha256(
        hp_bytes
    ).hexdigest()
    assert hp_metadata["verified"] is False
    assert r2_metadata["input_sha256"] == TA_P1_INPUT_SHA256
    assert r2_metadata["scientific_result_sha256"] == hashlib.sha256(
        r2_bytes
    ).hexdigest()

    hp_result = json.loads(hp_bytes)
    r2_result = json.loads(r2_bytes)
    binding = admit_and_bind_k9_job(_job())
    assert binding.canonical_projection_bytes == hp_projection
    evidence = integration._comparison_input(
        binding,
        integration._hp_comparison_projection(hp_result),
        integration._r2_comparison_projection(r2_result),
        integration._TrustedParentState(True, True),
    )
    primary = hp_result["primary_50"]["full_decimal"]
    repeat = hp_result["repeat_70"]["full_decimal"]
    for name in ("lambda", "A", "chi2_per_dof"):
        assert evidence.metrics[name].hp_value == Fraction(Decimal(primary[name]))
        assert evidence.metrics[name].hp_value != Fraction(Decimal(repeat[name]))
        interval = evidence.metrics[name].interval
        assert interval is not None and interval.representation == "EXACT"
    outcome = integration.compare_evidence(evidence)
    assert (outcome.status, outcome.rule, outcome.diagnostic, outcome.exit_code) == (
        "NOT_DEMONSTRATED",
        "11",
        "ADD1_NOT_CLOSED",
        1,
    )


def test_sealed_resource_is_byte_exact_and_preserves_intervals() -> None:
    data = SEALED_PATH.read_bytes()
    packaged = files("idt_lab").joinpath(
        "instrument_cards/r2-v3-ta-p1-sealed.json"
    ).read_bytes()
    assert data == packaged == canonical_json_bytes(parse_json_bytes(data))
    assert hashlib.sha256(data).hexdigest() == TA_P1_SCIENTIFIC_RESULT_SHA256
    result = _sealed_result()
    assert result["case_id"] == "TA-P1"
    assert result["status"] == "OK"
    assert result["lambda"]["rel_width"] == "4.86173e-63"
    assert result["A"]["rel_width"] == "1.62568e-63"
    assert result["chi2_per_dof"]["rel_width"] == "1.68504e-61"
    for metric in ("lambda", "A", "chi2_per_dof"):
        assert type(result[metric]["lo_exact"]) is str
        assert type(result[metric]["hi_exact"]) is str


def test_card_records_current_identity_and_historical_provenance() -> None:
    card = json.loads(CARD_PATH.read_text(encoding="utf-8"))
    sealed = card["sealed_reference"]
    assert sealed["case_id"] == "TA-P1"
    assert sealed["input_sha256"] == TA_P1_INPUT_SHA256
    assert sealed["scientific_result_sha256"] == TA_P1_SCIENTIFIC_RESULT_SHA256
    assert sealed["current_execution_worker_sha256"] == TA_P1_R2_WORKER_SHA256
    assert sealed["historical_source_worker_sha256"] == (
        "deefa7485d90f72779bf3b140ffcb1bec7b1d1e08d0a4459e778e503024e536a"
    )
    assert sealed["status"] == "HISTORICAL_NON_NORMATIVE"


def test_reference_stub_admits_once_and_invokes_one_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_admit = integration.admit_and_bind_k9_job
    admissions = 0
    projections: list[bytes] = []

    def counted(job: dict[str, object]) -> object:
        nonlocal admissions
        admissions += 1
        return real_admit(job)

    def runner(projection: bytes) -> _ReferenceRunnerOutput:
        projections.append(projection)
        return _real_stub_runner(projection)

    monkeypatch.setattr(integration, "admit_and_bind_k9_job", counted)
    monkeypatch.setattr(
        integration,
        "process_hp_request",
        lambda *args, **kwargs: pytest.fail("sealed reference must not call HP"),
    )
    monkeypatch.setattr(
        integration,
        "compare_evidence",
        lambda *args, **kwargs: pytest.fail("lab reference must not call comparator"),
    )
    result = _execute_reference_with_runner(_job(), runner=runner)
    assert admissions == 1
    assert len(projections) == 1
    assert hashlib.sha256(projections[0]).hexdigest() == TA_P1_INPUT_SHA256
    assert result["status"] == "SEALED_REFERENCE_REPRODUCED"
    assert result["execution_mode"] == "INJECTED_STUB_ONLY"
    assert result["r2_normative_status"] == "NON_NORMATIVE"
    assert result["add1_closed"] is False
    assert result["status_only_accepted"] is False
    assert result["verified"] is False
    assert result["scientific_result_sha256"] == TA_P1_SCIENTIFIC_RESULT_SHA256
    assert not _contains_key(
        result,
        {"trusted", "provenance_ok", "input_binding_ok", "laboratory_status"},
    )


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda job: job["input"].__setitem__("case_id", "TA-GROWTH"), "not sealed"),
        (lambda job: job["input"]["y"].__setitem__(3, 41), "input SHA-256"),
    ],
)
def test_wrong_case_or_input_fails_before_runner(
    mutate: object, message: str
) -> None:
    job = _job()
    mutate(job)  # type: ignore[operator]
    called = False

    def runner(_projection: bytes) -> _ReferenceRunnerOutput:
        nonlocal called
        called = True
        raise AssertionError("runner must not be called")

    with pytest.raises(T3IntegrationError, match=message):
        _execute_reference_with_runner(job, runner=runner)
    assert called is False


@pytest.mark.parametrize(
    "response_input,response_core,worker",
    [
        ("0" * 64, TA_P1_R2_CORE_SHA256, TA_P1_R2_WORKER_SHA256),
        (TA_P1_INPUT_SHA256, "0" * 64, TA_P1_R2_WORKER_SHA256),
        (TA_P1_INPUT_SHA256, TA_P1_R2_CORE_SHA256, "0" * 64),
    ],
)
def test_wrong_response_or_worker_hash_fails_closed(
    response_input: str, response_core: str, worker: str
) -> None:
    def runner(projection: bytes) -> _ReferenceRunnerOutput:
        return _ReferenceRunnerOutput(
            _worker_response(
                projection,
                response_input_sha256=response_input,
                response_core_sha256=response_core,
            ),
            worker,
        )

    with pytest.raises(T3IntegrationError):
        _execute_reference_with_runner(_job(), runner=runner)


def test_wrong_claimed_or_actual_result_hash_fails_closed() -> None:
    def wrong_claim(projection: bytes) -> _ReferenceRunnerOutput:
        return _ReferenceRunnerOutput(
            _worker_response(projection, claimed_result_sha256="0" * 64),
            TA_P1_R2_WORKER_SHA256,
        )

    damaged = _sealed_result()
    damaged["status"] = "DAMAGED"

    def wrong_result(projection: bytes) -> _ReferenceRunnerOutput:
        return _ReferenceRunnerOutput(
            _worker_response(projection, scientific=damaged),
            TA_P1_R2_WORKER_SHA256,
        )

    for runner in (wrong_claim, wrong_result):
        with pytest.raises(T3IntegrationError, match="result"):
            _execute_reference_with_runner(_job(), runner=runner)


@pytest.mark.parametrize(
    "response",
    [
        b"not-json\n",
        b"{}\n",
        b'{ "protocol_version":"t3-worker-1"}\n',
        b"x" * 65_537,
    ],
)
def test_malformed_noncanonical_and_oversized_responses_fail_closed(
    response: bytes,
) -> None:
    with pytest.raises(T3IntegrationError, match="runner failed closed"):
        _execute_reference_with_runner(
            _job(),
            runner=lambda _projection: _ReferenceRunnerOutput(
                response, TA_P1_R2_WORKER_SHA256
            ),
        )


@pytest.mark.parametrize("reason", ["NONZERO_EXIT", "STDERR_NOT_EMPTY", "TIMEOUT"])
def test_transport_failures_from_runner_fail_closed(reason: str) -> None:
    def runner(_projection: bytes) -> _ReferenceRunnerOutput:
        raise SafeFailure(reason)

    with pytest.raises(T3IntegrationError, match="runner failed closed") as caught:
        _execute_reference_with_runner(_job(), runner=runner)
    assert isinstance(caught.value.__cause__, SafeFailure)
    assert caught.value.__cause__.reason == reason


def test_live_boundary_is_default_deny_before_transport(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        integration,
        "run_gated_live_r2",
        lambda *args, **kwargs: pytest.fail("live transport must remain locked"),
    )
    with pytest.raises(T3IntegrationError, match="not authorized"):
        _execute_live_reference(
            _job(),
            authorization=object(),
            hp_worker=tmp_path / "hp-worker.py",
            hp_source_root=tmp_path / "hp-source",
            worker=tmp_path / "worker.py",
            cwd=tmp_path,
            timeout_seconds=900,
            termination_grace_seconds=0.5,
        )
    signature = inspect.signature(_execute_live_reference)
    assert signature.parameters["timeout_seconds"].default is inspect.Parameter.empty
    assert (
        signature.parameters["termination_grace_seconds"].default
        is inspect.Parameter.empty
    )


def test_valid_capability_is_claimed_once_and_sequential_replay_is_blocked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    capability = _capability(tmp_path)
    capability.evidence_directory.mkdir(parents=True)
    calls = 0
    order: list[str] = []

    def stub_hp(projection: bytes, **_kwargs: object) -> object:
        order.append("HP")
        assert capability.guard_path.is_file()
        return _hp_response(projection)

    def stub_transport(projection: bytes, **_kwargs: object) -> object:
        nonlocal calls
        order.append("R2")
        calls += 1
        assert capability.guard_path.is_file()
        return parse_response(
            _worker_response(projection),
            expected_instrument_id="r2-v3",
            expected_input_sha256=TA_P1_INPUT_SHA256,
            expected_core_sha256=TA_P1_R2_CORE_SHA256,
        )

    monkeypatch.setattr(integration, "run_gated_live_r2", stub_transport)
    monkeypatch.setattr(
        integration,
        "run_verified_live_hp",
        stub_hp,
    )
    result = _execute_live_reference(
        _job(),
        **_live_arguments(capability),
    )
    assert result["verified"] is False
    assert order == ["HP", "R2"]
    assert result["hp_execution_status"] == "LIVE_RESPONSE_VALIDATED"
    assert result["r2_execution_status"] == "LIVE_RESPONSE_VALIDATED"
    assert result["run_id"] == capability.run_id
    assert result["input_binding"]["canonical_job_sha256"]
    assert len(result["report_id"]) == 16
    assert calls == 1
    with pytest.raises(T3IntegrationError, match="durable one-shot guard"):
        _execute_live_reference(
            _job(),
            **_live_arguments(capability),
        )
    assert calls == 1


def test_hp_failure_consumes_guard_and_prevents_r2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    capability = _capability(tmp_path)
    capability.evidence_directory.mkdir(parents=True)

    def fail_hp(_projection: bytes, **_kwargs: object) -> object:
        assert capability.guard_path.is_file()
        raise TimeoutError("synthetic HP timeout")

    monkeypatch.setattr(integration, "run_verified_live_hp", fail_hp)
    monkeypatch.setattr(
        integration,
        "run_gated_live_r2",
        lambda *_args, **_kwargs: pytest.fail("R2 must not run after HP failure"),
    )
    monkeypatch.setattr(
        integration,
        "compare_evidence",
        lambda *_args, **_kwargs: pytest.fail("comparator must not run"),
    )
    with pytest.raises(integration._GuardClaimedExecutionError) as caught:
        _execute_live_reference(_job(), **_live_arguments(capability))
    assert isinstance(caught.value.failure, TimeoutError)
    assert capability.guard_path.is_file()


def test_r2_failure_consumes_guard_and_prevents_comparator(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    capability = _capability(tmp_path)
    capability.evidence_directory.mkdir(parents=True)
    monkeypatch.setattr(
        integration,
        "run_verified_live_hp",
        lambda projection, **_kwargs: _hp_response(projection),
    )
    monkeypatch.setattr(
        integration,
        "run_gated_live_r2",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            TimeoutError("synthetic R2 timeout")
        ),
    )
    monkeypatch.setattr(
        integration,
        "compare_evidence",
        lambda *_args, **_kwargs: pytest.fail("comparator must not run"),
    )
    with pytest.raises(integration._GuardClaimedExecutionError) as caught:
        _execute_live_reference(_job(), **_live_arguments(capability))
    assert isinstance(caught.value.failure, TimeoutError)
    assert capability.guard_path.is_file()


def test_concurrent_replay_has_one_transport_winner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import threading

    capability = _capability(tmp_path)
    capability.evidence_directory.mkdir(parents=True)
    start = threading.Barrier(2)
    lock = threading.Lock()
    calls = 0
    outcomes: list[str] = []

    def stub_transport(projection: bytes, **_kwargs: object) -> object:
        nonlocal calls
        with lock:
            calls += 1
        return parse_response(
            _worker_response(projection),
            expected_instrument_id="r2-v3",
            expected_input_sha256=TA_P1_INPUT_SHA256,
            expected_core_sha256=TA_P1_R2_CORE_SHA256,
        )

    def contender() -> None:
        start.wait()
        try:
            _execute_live_reference(
                _job(),
                **_live_arguments(capability),
            )
        except T3IntegrationError:
            outcomes.append("blocked")
        else:
            outcomes.append("won")

    monkeypatch.setattr(integration, "run_gated_live_r2", stub_transport)
    monkeypatch.setattr(
        integration,
        "run_verified_live_hp",
        lambda projection, **_kwargs: _hp_response(projection),
    )
    threads = [threading.Thread(target=contender) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(outcomes) == ["blocked", "won"]
    assert calls == 1


@pytest.mark.parametrize(
    "field,value,message",
    [
        ("input_sha256", "0" * 64, "input_sha256"),
        ("hp_core_sha256", "0" * 64, "hp_core_sha256"),
        ("hp_worker_sha256", "0" * 64, "hp_worker_sha256"),
        ("core_sha256", "0" * 64, "core_sha256"),
        ("worker_sha256", "0" * 64, "worker_sha256"),
        ("sealed_result_sha256", "0" * 64, "sealed_result_sha256"),
    ],
)
def test_wrong_capability_binding_fails_before_guard_or_transport(
    field: str,
    value: str,
    message: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    capability = replace(_capability(tmp_path), **{field: value})
    monkeypatch.setattr(
        integration,
        "_consume_durable_one_shot_guard",
        lambda *_args: pytest.fail("wrong binding must fail before guard"),
    )
    monkeypatch.setattr(
        integration,
        "run_gated_live_r2",
        lambda *args, **kwargs: pytest.fail("wrong binding must not run R2"),
    )
    with pytest.raises(T3IntegrationError, match=message):
        _execute_live_reference(
            _job(),
            **_live_arguments(capability),
        )


def test_historical_ta_p1_cannot_reuse_fixed_fixture_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    capability = replace(
        _capability(tmp_path),
        worker_sha256=integration.FIXED_FIXTURE_R2_WORKER_SHA256,
        sealed_result_sha256=None,
        case_id="TA-P1",
        job_bytes_sha256=(
            "9253fb08377313b7ebc304cfba50124405ad33021f7d5c712c101f2c06e8c2c8"
        ),
        fixture_set_sha256=integration.FIXTURE_SET_SHA256,
        fixture_profile_sha256=integration.FIXED_FIXTURE_PROFILE_SHA256,
    )
    monkeypatch.setattr(
        integration,
        "_consume_durable_one_shot_guard",
        lambda *_args: pytest.fail("consumed fixture must fail before guard"),
    )
    with pytest.raises(T3IntegrationError, match="not eligible for a new grant"):
        _execute_live_reference(_job(), **_live_arguments(capability))


def test_capability_paths_and_limits_are_exact_bindings(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    capability = _capability(tmp_path)
    monkeypatch.setattr(
        integration,
        "_consume_durable_one_shot_guard",
        lambda *_args: pytest.fail("mismatch must fail before guard"),
    )
    with pytest.raises(T3IntegrationError, match="execution path"):
        _execute_live_reference(
            _job(),
            authorization=capability,
            hp_worker=capability.hp_worker_path,
            hp_source_root=capability.hp_source_root,
            worker=tmp_path / "other-worker.py",
            cwd=capability.cwd,
            timeout_seconds=capability.timeout_seconds,
            termination_grace_seconds=capability.termination_grace_seconds,
        )


@pytest.mark.parametrize(
    "timeout,grace",
    [
        (True, 0.5),
        (900, False),
        (float("nan"), 0.5),
        (float("inf"), 0.5),
        (0, 0.5),
        (-1, 0.5),
        (900, float("nan")),
        (900, float("inf")),
        (900, -0.5),
    ],
)
def test_invalid_direct_limits_fail_before_guard(
    timeout: object,
    grace: object,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    capability = _capability(tmp_path)
    monkeypatch.setattr(
        integration,
        "_consume_durable_one_shot_guard",
        lambda *_args: pytest.fail("invalid limits must fail before guard"),
    )
    with pytest.raises(T3IntegrationError, match="resource limits"):
        _execute_live_reference(
            _job(),
            authorization=capability,
            hp_worker=capability.hp_worker_path,
            hp_source_root=capability.hp_source_root,
            worker=capability.worker_path,
            cwd=capability.cwd,
            timeout_seconds=timeout,  # type: ignore[arg-type]
            termination_grace_seconds=grace,  # type: ignore[arg-type]
        )
    with pytest.raises(T3IntegrationError, match="resource limit"):
        _execute_live_reference(
            _job(),
            authorization=capability,
            hp_worker=capability.hp_worker_path,
            hp_source_root=capability.hp_source_root,
            worker=capability.worker_path,
            cwd=capability.cwd,
            timeout_seconds=5,
            termination_grace_seconds=capability.termination_grace_seconds,
        )


def test_public_cli_reference_remains_locked(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(
        integration,
        "run_gated_live_r2",
        lambda *args, **kwargs: pytest.fail("public CLI must not execute R2"),
    )
    assert main(["reference", str(EXAMPLE_PATH)]) == 2
    result = json.loads(capsys.readouterr().err)
    assert result["status"] == "REFERENCE_UNAVAILABLE"
    assert result["diagnostic"] == "LIVE_EXECUTION_NOT_AUTHORIZED"
    assert result["r2_execution_status"] == "NOT_AUTHORIZED"
    assert result["verified"] is False
