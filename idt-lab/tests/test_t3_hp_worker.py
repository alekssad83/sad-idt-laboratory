from __future__ import annotations

import builtins
import hashlib
from pathlib import Path
from types import MappingProxyType

import pytest

from idt_lab.canonical import canonical_json_bytes
import idt_lab._hp_worker as hp_worker
from idt_lab._hp_worker import (
    HP_CORE_AGGREGATE_SHA256,
    HPWorkerError,
    SEALED_HP_ORACLES,
    SealedHPOracle,
    process_live_request,
    process_request,
    run_gated_live_hp,
)
from idt_lab.subprocess_safety import ProtectedResponse
from idt_lab.worker_protocol import (
    MAX_PROTOCOL_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    build_request,
    encode_projection,
    parse_response,
)


HP_HASH = "0" * 64
OTHER_HASH = "1" * 64
PROJECTION = (
    b'{"case_id":"synthetic-001","metadata":{"t_unit":"s"},'
    b'"t":["0","1","2"],"y":[3,2,1]}\n'
)
PROJECTION_HASH = hashlib.sha256(PROJECTION).hexdigest()
SOURCE_ROOT = (Path(__file__).parents[1] / "src").resolve()


def _request() -> bytes:
    return build_request(
        PROJECTION,
        instrument_id="k9-hp-v0.4",
        expected_core_sha256=HP_HASH,
    )


def _request_object(**changes: object) -> dict[str, object]:
    projection_b64, input_hash = encode_projection(PROJECTION)
    value: dict[str, object] = {
        "expected_core_sha256": HP_HASH,
        "input_sha256": input_hash,
        "instrument_id": "k9-hp-v0.4",
        "projection_b64": projection_b64,
        "protocol_version": PROTOCOL_VERSION,
    }
    value.update(changes)
    return value


def test_stub_round_trip_preserves_binding_and_calls_once() -> None:
    calls: list[dict[str, object]] = []

    def stub(case: dict[str, object]) -> dict[str, object]:
        calls.append(case)
        return {"classification": "SYNTHETIC_STUB_ONLY"}

    response_bytes = process_request(
        _request(), actual_core_sha256=HP_HASH, analyze_case=stub
    )
    response = parse_response(
        response_bytes,
        expected_instrument_id="k9-hp-v0.4",
        expected_input_sha256=PROJECTION_HASH,
        expected_core_sha256=HP_HASH,
    )

    assert calls == [
        {
            "case_id": "synthetic-001",
            "metadata": {"t_unit": "s"},
            "t": ["0", "1", "2"],
            "y": [3, 2, 1],
        }
    ]
    assert response.result == {"classification": "SYNTHETIC_STUB_ONLY"}
    assert not hasattr(response, "trusted")
    assert not hasattr(response, "provenance_ok")
    assert not hasattr(response, "input_binding_ok")


def test_processing_does_not_import_real_hp(monkeypatch: pytest.MonkeyPatch) -> None:
    original_import = builtins.__import__

    def guarded_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "hp_v0_4" or name.endswith(".hp_v0_4"):
            raise AssertionError("real HP import is forbidden in stub tests")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    response = process_request(
        _request(),
        actual_core_sha256=HP_HASH,
        analyze_case=lambda _case: {"classification": "STUB"},
    )
    assert response.endswith(b"\n")


@pytest.mark.parametrize(
    "request_bytes",
    [
        b"not-json\n",
        b"{}\n",
        b"{}",
        b"{}\n\n",
        b"x" * (MAX_PROTOCOL_MESSAGE_BYTES + 1),
    ],
)
def test_malformed_or_oversized_request_fails_closed(request_bytes: bytes) -> None:
    called = False

    def stub(_case: dict[str, object]) -> dict[str, object]:
        nonlocal called
        called = True
        return {}

    with pytest.raises(HPWorkerError, match="protocol validation"):
        process_request(
            request_bytes, actual_core_sha256=HP_HASH, analyze_case=stub
        )
    assert called is False


@pytest.mark.parametrize(
    "changes",
    [
        {"protocol_version": "t3-worker-2"},
        {"instrument_id": "r2-v3"},
        {"input_sha256": OTHER_HASH},
        {"expected_core_sha256": OTHER_HASH},
        {"extra": True},
    ],
)
def test_identity_hash_and_field_mismatches_fail_before_stub(
    changes: dict[str, object],
) -> None:
    called = False

    def stub(_case: dict[str, object]) -> dict[str, object]:
        nonlocal called
        called = True
        return {}

    with pytest.raises(HPWorkerError, match="protocol validation"):
        process_request(
            canonical_json_bytes(_request_object(**changes)),
            actual_core_sha256=HP_HASH,
            analyze_case=stub,
        )
    assert called is False


def test_independently_supplied_core_hash_must_match_request() -> None:
    with pytest.raises(HPWorkerError, match="protocol validation"):
        process_request(
            _request(),
            actual_core_sha256=OTHER_HASH,
            analyze_case=lambda _case: {},
        )


def test_stub_exception_is_controlled_and_preserves_cause() -> None:
    failure = RuntimeError("synthetic failure")

    def stub(_case: dict[str, object]) -> dict[str, object]:
        raise failure

    with pytest.raises(HPWorkerError, match="stub execution") as caught:
        process_request(
            _request(), actual_core_sha256=HP_HASH, analyze_case=stub
        )
    assert caught.value.__cause__ is failure


def test_non_object_stub_result_fails_closed() -> None:
    with pytest.raises(HPWorkerError, match="exact object"):
        process_request(
            _request(),
            actual_core_sha256=HP_HASH,
            analyze_case=lambda _case: [],  # type: ignore[return-value]
        )


@pytest.mark.parametrize(
    "field", ["trusted", "provenance_ok", "input_binding_ok", "laboratory_status"]
)
def test_stub_cannot_assert_laboratory_trust_or_status(field: str) -> None:
    with pytest.raises(HPWorkerError, match="trust or status"):
        process_request(
            _request(),
            actual_core_sha256=HP_HASH,
            analyze_case=lambda _case: {field: True},
        )


def test_oversized_response_fails_closed() -> None:
    with pytest.raises(HPWorkerError, match="protocol validation"):
        process_request(
            _request(),
            actual_core_sha256=HP_HASH,
            analyze_case=lambda _case: {"payload": "x" * MAX_PROTOCOL_MESSAGE_BYTES},
        )


def test_source_claim_stays_untrusted_payload_data() -> None:
    response_bytes = process_request(
        _request(),
        actual_core_sha256=HP_HASH,
        analyze_case=lambda _case: {
            "classification": "STUB",
            "source_claim": "UNVERIFIED",
        },
    )
    response = parse_response(
        response_bytes,
        expected_instrument_id="k9-hp-v0.4",
        expected_input_sha256=PROJECTION_HASH,
        expected_core_sha256=HP_HASH,
    )
    assert response.result["source_claim"] == "UNVERIFIED"
    assert set(response.__dataclass_fields__) == {
        "protocol_version",
        "instrument_id",
        "input_sha256",
        "core_sha256",
        "result",
    }


def test_live_constants_bind_only_three_sealed_cases() -> None:
    assert HP_CORE_AGGREGATE_SHA256 == (
        "315b16af81bc9490b520a36b81a6ee8c31c30e15a441ee9024fc1a996540c155"
    )
    assert set(SEALED_HP_ORACLES) == {"TA-CONSTANT", "TA-GROWTH", "TA-P1"}
    assert SEALED_HP_ORACLES["TA-CONSTANT"] == SealedHPOracle(
        "TA-CONSTANT",
        "a47f1a670d182660d103d053e82f0bfda3e97cff3c6443bfbc6313ba9dae46fb",
        "6f720a8e04909a06dd0eafa23b940403b1f12ee0d21f6bfc2bdd68930d175e44",
    )
    assert SEALED_HP_ORACLES["TA-GROWTH"] == SealedHPOracle(
        "TA-GROWTH",
        "a2c64a7130dd6a5f8439b44c74fa6057fa6000c1a99d8bab0f97365566ea03b6",
        "c4b28c25e0823c09a759353a000a0d998457b987880b901f8f149de1a3d11a48",
    )
    assert SEALED_HP_ORACLES["TA-P1"] == SealedHPOracle(
        "TA-P1",
        "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e",
        "7e552240efdf7bcb46f53c2839d9760b1bc1a47c13e8501291a976a14df86288",
    )


def test_live_gate_blocks_before_core_import(monkeypatch: pytest.MonkeyPatch) -> None:
    imported = False

    def forbidden_loader(_root: Path) -> object:
        nonlocal imported
        imported = True
        raise AssertionError("loader must not run")

    monkeypatch.setattr(hp_worker, "_load_frozen_analyze_case", forbidden_loader)
    with pytest.raises(HPWorkerError, match="not authorized"):
        process_live_request(
            _request(), source_root=SOURCE_ROOT, live_execution_authorized=False
        )
    assert imported is False


def test_live_worker_rejects_unsealed_input_before_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    imported = False

    def forbidden_loader(_root: Path) -> object:
        nonlocal imported
        imported = True
        raise AssertionError("loader must not run")

    monkeypatch.setattr(hp_worker, "_load_frozen_analyze_case", forbidden_loader)
    request = build_request(
        PROJECTION,
        instrument_id="k9-hp-v0.4",
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    with pytest.raises(HPWorkerError, match="sealed live HP allowlist"):
        process_live_request(
            request, source_root=SOURCE_ROOT, live_execution_authorized=True
        )
    assert imported is False


def test_live_worker_checks_sealed_result_with_stub_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    projection = (
        b'{"case_id":"TA-CONSTANT","metadata":{"t_unit":"dimensionless"},'
        b'"t":["0","1","2"],"y":[5,5,5]}\n'
    )
    synthetic_result = {"case_id": "TA-CONSTANT", "status": "STUB_ONLY"}
    synthetic_hash = hashlib.sha256(canonical_json_bytes(synthetic_result)).hexdigest()
    monkeypatch.setattr(
        hp_worker,
        "SEALED_HP_ORACLES",
        MappingProxyType(
            {
                "TA-CONSTANT": SealedHPOracle(
                    "TA-CONSTANT", hashlib.sha256(projection).hexdigest(), synthetic_hash
                )
            }
        ),
    )
    monkeypatch.setattr(
        hp_worker,
        "_load_frozen_analyze_case",
        lambda _root: lambda _case: synthetic_result,
    )
    request = build_request(
        projection,
        instrument_id="k9-hp-v0.4",
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    response_bytes = process_live_request(
        request, source_root=SOURCE_ROOT, live_execution_authorized=True
    )
    response = parse_response(
        response_bytes,
        expected_instrument_id="k9-hp-v0.4",
        expected_input_sha256=hashlib.sha256(projection).hexdigest(),
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    assert response.result == synthetic_result


def test_live_worker_rejects_result_oracle_mismatch_with_stub_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    projection = (
        b'{"case_id":"TA-CONSTANT","metadata":{"t_unit":"dimensionless"},'
        b'"t":["0","1","2"],"y":[5,5,5]}\n'
    )
    monkeypatch.setattr(
        hp_worker,
        "_load_frozen_analyze_case",
        lambda _root: lambda _case: {
            "case_id": "TA-CONSTANT",
            "status": "WRONG_STUB_RESULT",
        },
    )
    request = build_request(
        projection,
        instrument_id="k9-hp-v0.4",
        expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
    )
    with pytest.raises(HPWorkerError, match="raw-result SHA-256"):
        process_live_request(
            request, source_root=SOURCE_ROOT, live_execution_authorized=True
        )


def test_parent_live_entrypoint_uses_byte_transport_and_checks_oracle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    projection = (
        b'{"case_id":"TA-P1","metadata":{"t_unit":"day"},'
        b'"t":["0","1","2","3"],"y":[100,80,60,40]}\n'
    )
    synthetic_result = {"case_id": "TA-P1", "status": "STUB_ONLY"}
    synthetic_hash = hashlib.sha256(canonical_json_bytes(synthetic_result)).hexdigest()
    monkeypatch.setattr(
        hp_worker,
        "SEALED_HP_ORACLES",
        MappingProxyType(
            {
                "TA-P1": SealedHPOracle(
                    "TA-P1", hashlib.sha256(projection).hexdigest(), synthetic_hash
                )
            }
        ),
    )
    observed_request: bytes | None = None

    def fake_transport(
        _worker: Path,
        request_bytes: bytes,
        *,
        cwd: Path,
        timeout_seconds: float,
        termination_grace_seconds: float,
    ) -> ProtectedResponse:
        nonlocal observed_request
        observed_request = request_bytes
        parsed = hp_worker.parse_request(
            request_bytes,
            expected_instrument_id="k9-hp-v0.4",
            expected_core_sha256=HP_CORE_AGGREGATE_SHA256,
        )
        response_bytes = hp_worker.build_response(
            synthetic_result,
            instrument_id="k9-hp-v0.4",
            input_sha256=parsed.input_sha256,
            core_sha256=HP_CORE_AGGREGATE_SHA256,
        )
        return ProtectedResponse(value={}, canonical_bytes=response_bytes)

    monkeypatch.setattr(hp_worker, "run_protected_bytes", fake_transport)
    response = run_gated_live_hp(
        projection,
        worker=Path("/synthetic/not-executed.py"),
        cwd=Path("/synthetic"),
        source_root=SOURCE_ROOT,
        timeout_seconds=1.0,
        termination_grace_seconds=0.1,
        live_execution_authorized=True,
    )
    assert observed_request is not None
    assert observed_request.endswith(b"\n")
    assert response.result == synthetic_result


def test_parent_live_entrypoint_gate_prevents_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = False

    def forbidden_transport(*_args: object, **_kwargs: object) -> object:
        nonlocal called
        called = True
        raise AssertionError("transport must not run")

    monkeypatch.setattr(hp_worker, "run_protected_bytes", forbidden_transport)
    with pytest.raises(HPWorkerError, match="not authorized"):
        run_gated_live_hp(
            PROJECTION,
            worker=Path("/synthetic/not-executed.py"),
            cwd=Path("/synthetic"),
            source_root=SOURCE_ROOT,
            timeout_seconds=1.0,
            termination_grace_seconds=0.1,
            live_execution_authorized=False,
        )
    assert called is False
