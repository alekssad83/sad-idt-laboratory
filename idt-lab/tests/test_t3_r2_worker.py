from __future__ import annotations

import builtins
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import MappingProxyType

import pytest

from idt_lab.canonical import canonical_json_bytes
import idt_lab._r2_worker as r2_worker
from idt_lab import fixed_fixture_profile_v1 as fixture_profile
import idt_lab.worker_protocol as protocol
from idt_lab._r2_worker import (
    R2_SOURCE_SHA256,
    R2WorkerError,
    process_live_request,
    process_request,
    scientific_result_projection,
    verify_r2_source,
)
from idt_lab.worker_protocol import (
    DirectionalCaps,
    K9_OPEN_001_CANDIDATE_CAPS,
    MAX_PROTOCOL_MESSAGE_BYTES,
    MAX_TRUSTED_DIRECTION_BYTES,
    REAL_CANDIDATE_CAPS,
    WorkerProtocolError,
    build_request,
    parse_request,
    parse_response,
)


SYNTHETIC_PROJECTION = (
    b'{"case_id":"TA-P1","metadata":{"t_unit":"day"},'
    b'"t":["0","1","2","3"],"y":[100,80,60,40]}\n'
)
SYNTHETIC_HASH = hashlib.sha256(SYNTHETIC_PROJECTION).hexdigest()
SOURCE_PATH = (Path(__file__).parents[1] / "src" / "r2_reference_v3.py").resolve()


@pytest.fixture
def synthetic_allowlist(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        r2_worker, "ALLOWED_INPUTS", MappingProxyType({"TA-P1": SYNTHETIC_HASH})
    )


def _request(projection: bytes = SYNTHETIC_PROJECTION) -> bytes:
    return build_request(
        projection,
        instrument_id="r2-v3",
        expected_core_sha256=R2_SOURCE_SHA256,
    )


def _projection_with_size(size: int, case_id: str) -> bytes:
    prefix = (
        b'{"case_id":'
        + canonical_json_bytes(case_id)[:-1]
        + b',"metadata":{"t_unit":"day"},"t":["'
    )
    suffix = b'"],"y":[0]}\n'
    padding = size - len(prefix) - len(suffix)
    assert padding >= 0
    result = prefix + b"1" * padding + suffix
    assert len(result) == size
    return result


def _activate_policy(
    monkeypatch: pytest.MonkeyPatch,
    *,
    policy_id: str,
    case_id: str,
    input_sha256: str,
    instrument_id: str,
    core_sha256: str,
    caps: DirectionalCaps,
) -> object:
    policy = protocol._TrustedTransportPolicy(
        policy_id=policy_id,
        case_id=case_id,
        input_sha256=input_sha256,
        instrument_id=instrument_id,
        core_sha256=core_sha256,
        caps=caps,
    )
    monkeypatch.setattr(
        protocol,
        "_ACTIVE_TRANSPORT_POLICIES",
        MappingProxyType({policy_id: policy}),
    )
    return policy


def test_candidate_profiles_are_disabled_and_defaults_unchanged() -> None:
    assert dict(protocol._ACTIVE_TRANSPORT_POLICIES) == {}
    assert protocol.LEGACY_DIRECTIONAL_CAPS == DirectionalCaps(
        request_cap=65_536,
        projection_cap=65_536,
        stdout_cap=65_536,
        stderr_cap=16_384,
    )
    assert K9_OPEN_001_CANDIDATE_CAPS == DirectionalCaps(
        request_cap=131_072,
        projection_cap=65_536,
        stdout_cap=65_536,
        stderr_cap=16_384,
    )
    assert REAL_CANDIDATE_CAPS == DirectionalCaps(
        request_cap=1_048_576,
        projection_cap=786_432,
        stdout_cap=65_536,
        stderr_cap=16_384,
    )


@pytest.mark.parametrize(
    ("projection_size", "instrument_id", "request_size", "caps"),
    [
        (60_084, "k9-hp-v0.4", 80_368, K9_OPEN_001_CANDIDATE_CAPS),
        (60_084, "r2-v3", 80_363, K9_OPEN_001_CANDIDATE_CAPS),
        (550_857, "k9-hp-v0.4", 734_732, REAL_CANDIDATE_CAPS),
        (550_857, "r2-v3", 734_727, REAL_CANDIDATE_CAPS),
    ],
)
def test_exact_candidate_envelope_sizes_require_internal_binding(
    monkeypatch: pytest.MonkeyPatch,
    projection_size: int,
    instrument_id: str,
    request_size: int,
    caps: DirectionalCaps,
) -> None:
    case_id = "K9-OPEN-001" if projection_size == 60_084 else "REAL"
    projection = _projection_with_size(projection_size, case_id)
    core = R2_SOURCE_SHA256 if instrument_id == "r2-v3" else "2" * 64
    policy = _activate_policy(
        monkeypatch,
        policy_id="SYNTHETIC_SIZE_PROFILE",
        case_id=case_id,
        input_sha256=hashlib.sha256(projection).hexdigest(),
        instrument_id=instrument_id,
        core_sha256=core,
        caps=caps,
    )
    request = build_request(
        projection,
        instrument_id=instrument_id,
        expected_core_sha256=core,
        transport_policy=policy,
    )
    assert len(request) == request_size
    parsed = parse_request(
        request,
        expected_instrument_id=instrument_id,
        expected_core_sha256=core,
        transport_policy=policy,
    )
    assert parsed.projection_bytes == projection


def test_directional_caps_and_policy_binding_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(WorkerProtocolError, match="hard ceiling"):
        DirectionalCaps(request_cap=MAX_TRUSTED_DIRECTION_BYTES + 1)
    projection = _projection_with_size(65_537, "BOUNDARY")
    policy = _activate_policy(
        monkeypatch,
        policy_id="SYNTHETIC_PROJECTION_CAP",
        case_id="BOUNDARY",
        input_sha256=hashlib.sha256(projection).hexdigest(),
        instrument_id="r2-v3",
        core_sha256=R2_SOURCE_SHA256,
        caps=DirectionalCaps(request_cap=131_072, projection_cap=65_536),
    )
    with pytest.raises(WorkerProtocolError, match="projection exceeds"):
        build_request(
            projection,
            instrument_id="r2-v3",
            expected_core_sha256=R2_SOURCE_SHA256,
            transport_policy=policy,
        )
    with pytest.raises(WorkerProtocolError, match="input SHA-256 mismatch"):
        _activate_policy(
            monkeypatch,
            policy_id="SYNTHETIC_WRONG_HASH",
            case_id="BOUNDARY",
            input_sha256="0" * 64,
            instrument_id="r2-v3",
            core_sha256=R2_SOURCE_SHA256,
            caps=DirectionalCaps(request_cap=131_072, projection_cap=131_072),
        )
        build_request(
            projection,
            instrument_id="r2-v3",
            expected_core_sha256=R2_SOURCE_SHA256,
            transport_policy=protocol._ACTIVE_TRANSPORT_POLICIES[
                "SYNTHETIC_WRONG_HASH"
            ],
        )


def test_request_json_cannot_supply_or_activate_transport_policy() -> None:
    forged = canonical_json_bytes(
        {
            "expected_core_sha256": R2_SOURCE_SHA256,
            "input_sha256": SYNTHETIC_HASH,
            "instrument_id": "r2-v3",
            "projection_b64": "e30K",
            "protocol_version": "t3-worker-1",
            "transport_policy_id": "REAL",
        }
    )
    with pytest.raises(WorkerProtocolError, match="request fields are invalid"):
        parse_request(
            forged,
            expected_instrument_id="r2-v3",
            expected_core_sha256=R2_SOURCE_SHA256,
        )
    with pytest.raises(WorkerProtocolError, match="inactive or unknown"):
        protocol.resolve_transport_policy(
            "REAL", instrument_id="r2-v3", core_sha256=R2_SOURCE_SHA256
        )


def test_fixed_allowlist_is_derived_from_exact_immutable_profile() -> None:
    assert dict(r2_worker.ALLOWED_INPUTS) == {
        "TA-CONSTANT": "a47f1a670d182660d103d053e82f0bfda3e97cff3c6443bfbc6313ba9dae46fb",
        "TA-GROWTH": "a2c64a7130dd6a5f8439b44c74fa6057fa6000c1a99d8bab0f97365566ea03b6",
        "TA-P1": "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e",
    }
    assert len(fixture_profile.FIXTURE_SET_CANONICAL_BYTES) == 1043
    assert fixture_profile.FIXTURE_SET_SHA256 == (
        "f97a59a1cfabae18027ba96afb7880e43a0ba4ed132f2503d1ccca9c3c5f88da"
    )
    assert fixture_profile.FIXTURE_SET_CANONICAL_BYTES.endswith(b"\n")
    with pytest.raises(TypeError):
        fixture_profile.FIXTURES_BY_CASE["FORGED"] = (  # type: ignore[index]
            fixture_profile.FIXTURES_BY_CASE["TA-P1"]
        )


def test_fixed_fixture_lookup_denies_unknown_cross_pair_and_consumed_grant() -> None:
    constant = fixture_profile.fixed_fixture(
        case_id="TA-CONSTANT",
        canonical_sha256=r2_worker.ALLOWED_INPUTS["TA-CONSTANT"],
        raw_sha256="5fa48cb3b6a0db75f11bcc9c1cb0c4d6f48efd5c1ababd220980e1afa24e7f41",
    )
    assert constant.status == "FROZEN_INPUT_NO_RUN_GRANT"
    with pytest.raises(ValueError, match="case/canonical"):
        fixture_profile.fixed_fixture(
            case_id="TA-GROWTH",
            canonical_sha256=constant.canonical_sha256,
        )
    with pytest.raises(ValueError, match="raw binding"):
        fixture_profile.fixed_fixture(
            case_id=constant.case_id,
            canonical_sha256=constant.canonical_sha256,
            raw_sha256="0" * 64,
        )
    historical = fixture_profile.fixed_fixture(
        case_id="TA-P1",
        canonical_sha256=r2_worker.ALLOWED_INPUTS["TA-P1"],
    )
    assert historical.status == "HISTORICAL_CONSUMED_NO_REUSE"


def test_profile_import_does_not_import_workers_or_science_cores() -> None:
    source_root = Path(__file__).parents[1] / "src"
    program = (
        "import json,sys;"
        f"sys.path.insert(0,{str(source_root)!r});"
        "import idt_lab.fixed_fixture_profile_v1;"
        "print(json.dumps(sorted(name for name in sys.modules if "
        "name in {'hp_v0_4','r2_reference_v3','idt_lab._hp_worker','idt_lab._r2_worker'})))"
    )
    completed = subprocess.run(
        [sys.executable, "-I", "-B", "-c", program],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == []


def test_stub_round_trip_preserves_raw_and_projects_seconds(
    synthetic_allowlist: None,
) -> None:
    calls: list[dict[str, object]] = []
    raw = {
        "attempts": [{"P_rel": 256, "root": "synthetic"}],
        "case_id": "TA-P1",
        "diagnostic": {"note": "retained"},
        "seconds": 0.125,
        "status": "STUB_ONLY",
    }

    def stub(case: dict[str, object]) -> dict[str, object]:
        calls.append(case)
        return raw

    response_bytes = process_request(_request(), run_case=stub)
    response = parse_response(
        response_bytes,
        expected_instrument_id="r2-v3",
        expected_input_sha256=SYNTHETIC_HASH,
        expected_core_sha256=R2_SOURCE_SHA256,
    )
    assert calls == [
        {"case_id": "TA-P1", "t": ["0", "1", "2", "3"], "y": [100, 80, 60, 40]}
    ]
    expected_raw = dict(raw, seconds=Decimal("0.125"))
    assert response.result["raw_r2_result"] == expected_raw
    scientific = response.result["scientific_result"]
    assert scientific == scientific_result_projection(raw)
    assert "seconds" not in scientific
    assert scientific["diagnostic"] == {"note": "retained"}
    assert response.result["scientific_result_sha256"] == hashlib.sha256(
        canonical_json_bytes(scientific)
    ).hexdigest()
    assert response.result["evidence_classification"] == "HISTORICAL_NON_NORMATIVE"
    assert not {"trusted", "provenance_ok", "input_binding_ok", "laboratory_status"}.intersection(response.result)


def test_stub_path_never_imports_or_executes_real_r2(
    monkeypatch: pytest.MonkeyPatch, synthetic_allowlist: None
) -> None:
    original_import = builtins.__import__

    def guarded_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "r2_reference_v3" or name.endswith(".r2_reference_v3"):
            raise AssertionError("real R2 import is forbidden in stub tests")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    called = 0

    def stub(_case: dict[str, object]) -> dict[str, object]:
        nonlocal called
        called += 1
        return {"case_id": "TA-P1", "status": "STUB_ONLY"}

    assert process_request(_request(), run_case=stub).endswith(b"\n")
    assert called == 1


@pytest.mark.parametrize(
    "request_bytes",
    [b"not-json\n", b"{}\n", b"{}", b"{}\n\n", b"x" * (MAX_PROTOCOL_MESSAGE_BYTES + 1)],
)
def test_malformed_and_oversized_requests_fail_before_stub(request_bytes: bytes) -> None:
    called = False

    def stub(_case: dict[str, object]) -> dict[str, object]:
        nonlocal called
        called = True
        return {}

    with pytest.raises(R2WorkerError, match="protocol validation"):
        process_request(request_bytes, run_case=stub)
    assert called is False


def test_wrong_case_and_non_allowlisted_projection_fail_before_stub(
    synthetic_allowlist: None,
) -> None:
    wrong_case = (
        b'{"case_id":"TA-GROWTH","metadata":{"t_unit":"day"},'
        b'"t":["0","1","2"],"y":[1,2,3]}\n'
    )
    called = False

    def stub(_case: dict[str, object]) -> dict[str, object]:
        nonlocal called
        called = True
        return {}

    with pytest.raises(R2WorkerError, match="fixed R2 allowlist"):
        process_request(_request(wrong_case), run_case=stub)
    assert called is False
    monkey_allowlist = MappingProxyType({"TA-P1": "0" * 64})
    original = r2_worker.ALLOWED_INPUTS
    try:
        r2_worker.ALLOWED_INPUTS = monkey_allowlist
        with pytest.raises(R2WorkerError, match="not allowlisted"):
            process_request(_request(), run_case=stub)
    finally:
        r2_worker.ALLOWED_INPUTS = original
    assert called is False


def test_bad_core_hash_and_instrument_fail_before_stub(
    synthetic_allowlist: None,
) -> None:
    called = False

    def stub(_case: dict[str, object]) -> dict[str, object]:
        nonlocal called
        called = True
        return {}

    for request in (
        build_request(SYNTHETIC_PROJECTION, instrument_id="r2-v3", expected_core_sha256="0" * 64),
        build_request(SYNTHETIC_PROJECTION, instrument_id="k9-hp-v0.4", expected_core_sha256=R2_SOURCE_SHA256),
    ):
        with pytest.raises(R2WorkerError, match="protocol validation"):
            process_request(request, run_case=stub)
    assert called is False


def test_stub_failure_nonobject_missing_case_and_oversized_response_are_controlled(
    synthetic_allowlist: None,
) -> None:
    failure = RuntimeError("synthetic failure")

    def broken(_case: dict[str, object]) -> dict[str, object]:
        raise failure

    with pytest.raises(R2WorkerError, match="stub execution") as caught:
        process_request(_request(), run_case=broken)
    assert caught.value.__cause__ is failure
    with pytest.raises(R2WorkerError, match="exact object"):
        process_request(_request(), run_case=lambda _case: [])  # type: ignore[return-value]
    with pytest.raises(R2WorkerError, match="case_id mismatch"):
        process_request(_request(), run_case=lambda _case: {"status": "MISSING"})
    with pytest.raises(R2WorkerError, match="protocol validation"):
        process_request(
            _request(),
            run_case=lambda _case: {"case_id": "TA-P1", "payload": "x" * MAX_PROTOCOL_MESSAGE_BYTES},
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"case_id": "TA-P1", "trusted": True},
        {"case_id": "TA-P1", "diagnostic": {"provenance_ok": True}},
        {"case_id": "TA-P1", "laboratory_status": "VERIFIED"},
    ],
)
def test_stub_cannot_promote_trust_or_laboratory_status(
    payload: dict[str, object], synthetic_allowlist: None
) -> None:
    with pytest.raises(R2WorkerError, match="trust or status"):
        process_request(_request(), run_case=lambda _case: payload)


def test_live_gate_blocks_before_source_import(monkeypatch: pytest.MonkeyPatch) -> None:
    loaded = False

    def forbidden_loader(_path: Path) -> object:
        nonlocal loaded
        loaded = True
        raise AssertionError("loader must not run")

    monkeypatch.setattr(r2_worker, "_load_frozen_run_case", forbidden_loader)
    with pytest.raises(R2WorkerError, match="not authorized"):
        process_live_request(
            b"{}\n", source_path=SOURCE_PATH, live_execution_authorized=False
        )
    assert loaded is False


def test_source_identity_accepts_exact_copy_and_rejects_corruption_and_symlink(
    tmp_path: Path,
) -> None:
    assert verify_r2_source(SOURCE_PATH) == R2_SOURCE_SHA256
    damaged = tmp_path / "r2_reference_v3.py"
    damaged.write_bytes(SOURCE_PATH.read_bytes() + b"\n")
    with pytest.raises(R2WorkerError, match="size mismatch"):
        verify_r2_source(damaged)
    linked = tmp_path / "linked.py"
    linked.symlink_to(SOURCE_PATH)
    with pytest.raises(R2WorkerError, match="missing or unsafe"):
        verify_r2_source(linked)


def test_import_origin_mismatch_fails_before_import(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Specification:
        origin = "/not/the/frozen/r2_reference_v3.py"

    monkeypatch.setattr(r2_worker.importlib.util, "find_spec", lambda _name: Specification())
    with pytest.raises(R2WorkerError, match="import origin mismatch"):
        r2_worker._load_frozen_run_case(SOURCE_PATH)


def test_main_failure_is_nonzero_and_emits_no_scientific_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(r2_worker.sys, "argv", ["relative-worker.py"])
    assert r2_worker.main() == 64
