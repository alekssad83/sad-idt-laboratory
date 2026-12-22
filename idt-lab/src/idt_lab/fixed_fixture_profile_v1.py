"""Immutable fixed-fixture profile for the bounded Laboratory live rail."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
from types import MappingProxyType
from typing import Mapping

from .canonical import canonical_json_bytes


FIXTURE_SET_SCHEMA = "idt-lab-fixed-fixture-set-1"
FIXTURE_SET_VERSION = 1


@dataclass(frozen=True)
class FixedFixtureRecord:
    authority_reference: str
    canonical_sha256: str
    case_id: str
    provenance_class: str
    raw_sha256: str
    status: str


_RECORDS = (
    FixedFixtureRecord(
        "HD-LAB-S0-S1-V4-IMPLEMENTATION-001",
        "a47f1a670d182660d103d053e82f0bfda3e97cff3c6443bfbc6313ba9dae46fb",
        "TA-CONSTANT", "INTERNAL_FIXED_FIXTURE",
        "5fa48cb3b6a0db75f11bcc9c1cb0c4d6f48efd5c1ababd220980e1afa24e7f41",
        "FROZEN_INPUT_NO_RUN_GRANT",
    ),
    FixedFixtureRecord(
        "HD-LAB-S0-S1-V4-IMPLEMENTATION-001",
        "a2c64a7130dd6a5f8439b44c74fa6057fa6000c1a99d8bab0f97365566ea03b6",
        "TA-GROWTH", "INTERNAL_FIXED_FIXTURE",
        "b341245e6d20af505b378f5e7433ac425220b5ee1e240ebfaa8de1273854af38",
        "FROZEN_INPUT_NO_RUN_GRANT",
    ),
    FixedFixtureRecord(
        "HD-T3-TA-P1-LIVE-001",
        "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e",
        "TA-P1", "INTERNAL_FIXED_FIXTURE",
        "9253fb08377313b7ebc304cfba50124405ad33021f7d5c712c101f2c06e8c2c8",
        "HISTORICAL_CONSUMED_NO_REUSE",
    ),
)

FIXTURES_BY_CASE: Mapping[str, FixedFixtureRecord] = MappingProxyType(
    {record.case_id: record for record in _RECORDS}
)
FIXTURES_BY_CANONICAL_SHA256: Mapping[str, FixedFixtureRecord] = MappingProxyType(
    {record.canonical_sha256: record for record in _RECORDS}
)


def fixture_set_value() -> dict[str, object]:
    return {
        "fixtures": [
            {
                "authority_reference": record.authority_reference,
                "canonical_sha256": record.canonical_sha256,
                "case_id": record.case_id,
                "provenance_class": record.provenance_class,
                "raw_sha256": record.raw_sha256,
                "status": record.status,
            }
            for record in _RECORDS
        ],
        "schema": FIXTURE_SET_SCHEMA,
        "version": FIXTURE_SET_VERSION,
    }


FIXTURE_SET_CANONICAL_BYTES = canonical_json_bytes(fixture_set_value())
FIXTURE_SET_SHA256 = hashlib.sha256(FIXTURE_SET_CANONICAL_BYTES).hexdigest()
if len(FIXTURE_SET_CANONICAL_BYTES) != 1043 or FIXTURE_SET_SHA256 != (
    "f97a59a1cfabae18027ba96afb7880e43a0ba4ed132f2503d1ccca9c3c5f88da"
):
    raise RuntimeError("fixed fixture profile identity mismatch")


def fixed_fixture(
    *, case_id: str, canonical_sha256: str, raw_sha256: str | None = None
) -> FixedFixtureRecord:
    record = FIXTURES_BY_CANONICAL_SHA256.get(canonical_sha256)
    if record is None or record.case_id != case_id:
        raise ValueError("fixed fixture case/canonical binding mismatch")
    if raw_sha256 is not None and record.raw_sha256 != raw_sha256:
        raise ValueError("fixed fixture raw binding mismatch")
    return record


__all__ = [
    "FIXTURE_SET_CANONICAL_BYTES", "FIXTURE_SET_SCHEMA", "FIXTURE_SET_SHA256",
    "FIXTURE_SET_VERSION", "FIXTURES_BY_CASE", "FixedFixtureRecord",
    "fixed_fixture", "fixture_set_value",
]
