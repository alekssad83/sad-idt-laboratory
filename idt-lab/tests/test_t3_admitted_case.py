from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from fractions import Fraction
import hashlib
from pathlib import Path

import pytest

from input_adapter_v0_4 import ParsedCase

from idt_lab.admitted_case import (
    CLAIMED_UNVERIFIED,
    admit_and_bind_k9_job,
    bind_admitted_case,
)
from idt_lab.instruments import k9_hp_v0_4 as adapter


ROOT = Path(__file__).resolve().parents[1]
FROZEN_SOURCE_HASHES = {
    "hp_v0_4.py": "005f5a08ca03f94b88f2b7e130e251f04a29473cea51becd9e11a8352d8a7fca",
    "input_adapter_v0_4.py": "578ce5afd418a95d79d391e1f85c0ac88c653122438a3bce6212325310736277",
    "zero_chi2_v0_4.py": "6629c85166f699c832975414c4f2ac8374c23b7297b1af835f459ce47a4570ab",
}
GOVERNANCE_FIELDS = {
    "add1_closed",
    "status_only_accepted",
    "trusted",
    "provenance_ok",
    "input_binding_ok",
    "parent_status",
    "hp_zero_evidence_complete",
    "r2_zero_proof_complete",
}


def _job(payload: dict) -> dict:
    return {
        "format_version": "1.0",
        "instrument_id": "k9-hp-v0.4",
        "input": payload,
    }


def _base_case() -> dict:
    return {
        "case_id": "base-001",
        "metadata": {"t_unit": "s"},
        "t": ["2.00", "+0", "1.0"],
        "y": [7, 5, 3],
    }


def _real_case() -> dict:
    return {
        "schema": "idt-k9-v0.3-real-input-1",
        "case_id": "real-001",
        "source": {"path": "frozen/source.csv", "sha256": "a" * 64},
        "mapping": {"t": "elapsed_s", "y": "counts"},
        "input": {
            "t_unit": "s",
            "y_unit": "count",
            "t_decimal_strings": ["0.00", "1.0", "+2.000"],
            "y_nonnegative_integers": [11, 9, 4],
        },
    }


def _admit_without_hp(
    monkeypatch: pytest.MonkeyPatch, payload: dict
):
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: pytest.fail("analyze_case must not be called by admission"),
    )
    return adapter.admit_k9_job(_job(payload))


def _atomic_without_hp(
    monkeypatch: pytest.MonkeyPatch, payload: dict
):
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: pytest.fail("analyze_case must not be called by binding"),
    )
    return admit_and_bind_k9_job(_job(payload))


def test_base_projection_uses_exact_admitted_tokens_and_independent_oracle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding = _atomic_without_hp(monkeypatch, _base_case())
    expected = (
        b'{"case_id":"base-001","metadata":{"t_unit":"s"},'
        b'"t":["2.00","+0","1.0"],"y":[7,5,3]}\n'
    )
    assert binding.time_tokens == ("2.00", "+0", "1.0")
    assert binding.counts == (7, 5, 3)
    assert binding.canonical_projection_bytes == expected
    assert binding.canonical_projection_bytes.endswith(b"\n")
    assert binding.canonical_admitted_case_sha256 == hashlib.sha256(expected).hexdigest()
    assert binding.canonical_admitted_case_sha256 == (
        "7f9778b0f3b207eea9eb8242cd1e14af702aef22c5993b19ec451e6ec6653a34"
    )
    assert binding.parent_status is None
    assert binding.input_shape == "BASE"


def test_real_wrapper_projection_and_source_provenance_are_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    binding = _atomic_without_hp(monkeypatch, _real_case())
    expected = (
        b'{"case_id":"real-001","metadata":{"t_unit":"s"},'
        b'"t":["0.00","1.0","+2.000"],"y":[11,9,4]}\n'
    )
    assert binding.canonical_projection_bytes == expected
    assert binding.canonical_admitted_case_sha256 == (
        "e098f1ae8c7aea5914580dda07e8dae91d5dc403ca94bb33581942b3e48e22a1"
    )
    assert binding.input_shape == "REAL_WRAPPER"
    assert binding.source_provenance.verification_status == CLAIMED_UNVERIFIED
    assert binding.source_provenance.dataset_kind == "REAL"
    assert binding.source_provenance.source_path == "frozen/source.csv"
    assert binding.source_provenance.source_sha256 == "a" * 64
    assert binding.source_provenance.mapping_t == "elapsed_s"
    assert binding.source_provenance.mapping_y == "counts"
    assert binding.canonical_admitted_case_sha256 != "a" * 64


def test_binding_is_immutable_after_source_payload_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _base_case()
    parsed = _admit_without_hp(monkeypatch, payload)
    binding = bind_admitted_case(parsed, input_shape="BASE")
    before = binding.canonical_projection_bytes
    payload["case_id"] = "mutated"
    payload["metadata"]["t_unit"] = "ms"
    payload["t"].reverse()
    payload["y"].append(999)
    parsed.metadata["t_unit"] = "days"
    assert binding.case_id == "base-001"
    assert binding.t_unit == "s"
    assert binding.time_tokens == ("2.00", "+0", "1.0")
    assert binding.counts == (7, 5, 3)
    assert binding.canonical_projection_bytes == before
    with pytest.raises(FrozenInstanceError):
        binding.case_id = "forbidden"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        binding.source_provenance.source_path = "forbidden"  # type: ignore[misc]


def test_untrusted_governance_fields_do_not_enter_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _base_case()
    payload["metadata"].update({name: True for name in GOVERNANCE_FIELDS})
    binding = bind_admitted_case(
        _admit_without_hp(monkeypatch, payload), input_shape="BASE"
    )
    assert (GOVERNANCE_FIELDS - {"parent_status"}).isdisjoint(
        binding.__dataclass_fields__
    )
    assert binding.parent_status is None
    projection_text = binding.canonical_projection_bytes.decode("utf-8")
    assert all(name not in projection_text for name in GOVERNANCE_FIELDS)

    for name in GOVERNANCE_FIELDS:
        invalid = _base_case()
        invalid[name] = True
        with pytest.raises(adapter.K9InputError, match="UNEXPECTED_TOP_LEVEL_FIELDS"):
            adapter.admit_k9_job(_job(invalid))


@pytest.mark.parametrize(
    ("times", "counts", "expected"),
    [
        (["0", "1"], [1, 1], "INVALID_DOF"),
        (["0", "1", "2"], [0, 0, 0], "NONIDENTIFIABLE_ALL_ZERO"),
        (["1", "1", "1"], [3, 2, 1], "NONIDENTIFIABLE_TIME"),
        (["0", "1", "2"], [3, 2, 1], None),
    ],
)
def test_parent_predicate_uses_the_same_snapshot(
    monkeypatch: pytest.MonkeyPatch,
    times: list[str],
    counts: list[int],
    expected: str | None,
) -> None:
    payload = _base_case()
    payload["t"] = times
    payload["y"] = counts
    binding = bind_admitted_case(
        _admit_without_hp(monkeypatch, payload), input_shape="BASE"
    )
    assert binding.parent_status == expected


def test_atomic_path_calls_existing_admission_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = adapter.admit_k9_job
    calls = 0

    def counted(job: dict):
        nonlocal calls
        calls += 1
        return original(job)

    monkeypatch.setattr(adapter, "admit_k9_job", counted)
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: pytest.fail("HP must not run during atomic binding"),
    )
    binding = admit_and_bind_k9_job(_job(_base_case()))
    assert calls == 1
    assert binding.input_shape == "BASE"


def test_atomic_path_admits_an_independent_job_snapshot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _base_case()
    job = _job(payload)
    original = adapter.admit_k9_job

    def mutate_original_then_admit(snapshot: dict):
        assert snapshot is not job
        assert snapshot["input"] is not payload
        payload["case_id"] = "mutated-after-snapshot"
        payload["t"].reverse()
        payload["y"].append(999)
        return original(snapshot)

    monkeypatch.setattr(adapter, "admit_k9_job", mutate_original_then_admit)
    monkeypatch.setattr(
        adapter,
        "analyze_case",
        lambda value: pytest.fail("HP must not run during atomic binding"),
    )
    binding = admit_and_bind_k9_job(job)
    assert binding.case_id == "base-001"
    assert binding.time_tokens == ("2.00", "+0", "1.0")
    assert binding.counts == (7, 5, 3)
    assert binding.canonical_admitted_case_sha256 == (
        "7f9778b0f3b207eea9eb8242cd1e14af702aef22c5993b19ec451e6ec6653a34"
    )


def test_p1_rejects_time_token_exact_value_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed = _admit_without_hp(monkeypatch, _base_case())
    forged = replace(parsed, exact_times=(Fraction(99),) + parsed.exact_times[1:])
    with pytest.raises(ValueError, match="disagree"):
        bind_admitted_case(forged, input_shape="BASE")


def test_p2_rejects_inconsistent_series_lengths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed = _admit_without_hp(monkeypatch, _base_case())
    forged = replace(parsed, exact_times=parsed.exact_times[:-1])
    with pytest.raises(ValueError, match="lengths"):
        bind_admitted_case(forged, input_shape="BASE")


def test_review014_p2_rejects_user_tuple_subclass_before_iteration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class UserTuple(tuple):
        def __iter__(self):
            raise AssertionError("subclass iterator must not be trusted")

    parsed = _admit_without_hp(monkeypatch, _base_case())
    forged = replace(parsed, time_tokens=UserTuple(parsed.time_tokens))
    with pytest.raises(TypeError, match="exact tuple"):
        bind_admitted_case(forged, input_shape="BASE")


def test_review014_p3_rejects_fraction_subclass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class UserFraction(Fraction):
        pass

    parsed = _admit_without_hp(monkeypatch, _base_case())
    forged = replace(
        parsed,
        exact_times=(UserFraction(parsed.exact_times[0]),) + parsed.exact_times[1:],
    )
    with pytest.raises(ValueError, match="disagree"):
        bind_admitted_case(forged, input_shape="BASE")


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("case_id", type("UserStr", (str,), {})("base-001"), "case_id"),
        ("counts", (type("UserInt", (int,), {})(7), 5, 3), "count"),
    ],
)
def test_scientific_scalar_subclasses_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    value: object,
    message: str,
) -> None:
    parsed = _admit_without_hp(monkeypatch, _base_case())
    forged = replace(parsed, **{field: value})
    with pytest.raises(ValueError, match=message):
        bind_admitted_case(forged, input_shape="BASE")


def test_metadata_and_input_shape_subclasses_are_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class UserDict(dict):
        pass

    class UserStr(str):
        pass

    parsed = _admit_without_hp(monkeypatch, _base_case())
    with pytest.raises(TypeError, match="exact dict"):
        bind_admitted_case(
            replace(parsed, metadata=UserDict(parsed.metadata)), input_shape="BASE"
        )
    with pytest.raises(ValueError, match="input_shape"):
        bind_admitted_case(parsed, input_shape=UserStr("BASE"))  # type: ignore[arg-type]


@pytest.mark.parametrize("t_unit", [None, "", True, 1])
def test_p4_rejects_invalid_t_unit(t_unit: object) -> None:
    parsed = ParsedCase(
        case_id="forged",
        metadata={"t_unit": t_unit},
        time_tokens=("0", "1", "2"),
        counts=(3, 2, 1),
        exact_times=(Fraction(0), Fraction(1), Fraction(2)),
    )
    with pytest.raises(ValueError, match="t_unit"):
        bind_admitted_case(parsed, input_shape="BASE")


def test_p5_base_source_claims_are_not_promoted_to_real_provenance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _base_case()
    payload["metadata"].update(
        {
            "set": "REAL",
            "source_path": "claimed.csv",
            "source_sha256": "f" * 64,
            "mapping_t": "t",
            "mapping_y": "y",
            "trusted": True,
            "provenance_ok": True,
        }
    )
    binding = _atomic_without_hp(monkeypatch, payload)
    assert binding.input_shape == "BASE"
    assert binding.source_provenance.verification_status == CLAIMED_UNVERIFIED
    assert binding.source_provenance.dataset_kind is None
    assert binding.source_provenance.source_path is None
    assert binding.source_provenance.source_sha256 is None
    assert not hasattr(binding, "trusted")
    assert not hasattr(binding, "provenance_ok")


def test_real_source_trust_claims_remain_unverified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = _real_case()
    payload["source"].update(
        {"trusted": True, "provenance_ok": True, "verification_status": "VERIFIED"}
    )
    binding = _atomic_without_hp(monkeypatch, payload)
    assert binding.input_shape == "REAL_WRAPPER"
    assert binding.source_provenance.verification_status == CLAIMED_UNVERIFIED
    assert not hasattr(binding.source_provenance, "trusted")
    assert not hasattr(binding.source_provenance, "provenance_ok")


def test_t2_resource_limits_remain_in_force_before_binding(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    oversized_points = {
        "case_id": "too-many",
        "metadata": {"t_unit": "s"},
        "t": ["0"] * (adapter.MAX_POINTS + 1),
        "y": [0] * (adapter.MAX_POINTS + 1),
    }
    with pytest.raises(adapter.K9ResourceLimitError, match="point count"):
        _admit_without_hp(monkeypatch, oversized_points)

    oversized_token = _base_case()
    oversized_token["t"][0] = "0" * (adapter.MAX_TIME_TOKEN_CHARS + 1)
    with pytest.raises(adapter.K9ResourceLimitError, match="time token"):
        _admit_without_hp(monkeypatch, oversized_token)

    oversized_count = _base_case()
    oversized_count["y"][0] = 1 << adapter.MAX_INTEGER_BITS
    with pytest.raises(adapter.K9ResourceLimitError, match="count"):
        _admit_without_hp(monkeypatch, oversized_count)


def test_frozen_t2_c1_sources_are_unchanged() -> None:
    for name, expected in FROZEN_SOURCE_HASHES.items():
        actual = hashlib.sha256((ROOT / "src" / name).read_bytes()).hexdigest()
        assert actual == expected


def test_admission_module_has_no_r2_or_comparison_input_dependency() -> None:
    source = (ROOT / "src" / "idt_lab" / "admitted_case.py").read_text(
        encoding="utf-8"
    )
    assert "ComparisonInput" not in source
    assert "analyze_case" not in source
    assert "r2_" not in source.lower()
