"""Non-computational Laboratory adapter for the frozen K9 HP v0.4 source."""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Any

from hp_v0_4 import analyze_case
from input_adapter_v0_4 import InputContractError, ParsedCase, parse_case

from idt_lab.contracts import FORMAT_VERSION


INSTRUMENT_ID = "k9-hp-v0.4"
MAX_POINTS = 31_114
MAX_TIME_TOKEN_CHARS = 4_096
MAX_INTEGER_BITS = 4_096
KNOWN_K9_STATUSES = frozenset(
    {
        "INVALID_INPUT",
        "INVALID_DOF",
        "NONIDENTIFIABLE_ALL_ZERO",
        "NONIDENTIFIABLE_TIME",
        "NO_FINITE_MLE",
        "OUT_OF_DECAY_DOMAIN",
        "ZERO_CHI2",
        "ZERO_UNRESOLVED",
        "INCONCLUSIVE",
        "OK",
    }
)


class K9InputError(ValueError):
    """The Laboratory job or K9 payload violates the input contract."""


class K9ResourceLimitError(ValueError):
    """An otherwise structured K9 payload exceeds T2 admission limits."""


def load_instrument_card() -> dict[str, Any]:
    resource = files("idt_lab").joinpath("instrument_cards/k9-hp-v0.4.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def _validate_job_envelope(job: dict[str, Any]) -> dict[str, Any]:
    if set(job) != {"format_version", "instrument_id", "input"}:
        raise K9InputError("job must contain exactly format_version, instrument_id, input")
    if job["format_version"] != FORMAT_VERSION:
        raise K9InputError(f"format_version must be {FORMAT_VERSION}")
    if job["instrument_id"] != INSTRUMENT_ID:
        raise K9InputError(f"instrument_id must be {INSTRUMENT_ID}")
    payload = job["input"]
    if not isinstance(payload, dict):
        raise K9InputError("input must be an object")
    return payload


def _admit_payload(payload: dict[str, Any]) -> ParsedCase:
    raw_times: Any
    raw_counts: Any
    if payload.get("schema") == "idt-k9-v0.3-real-input-1":
        wrapped = payload.get("input")
        if isinstance(wrapped, dict):
            raw_times = wrapped.get("t_decimal_strings")
            raw_counts = wrapped.get("y_nonnegative_integers")
        else:
            raw_times = raw_counts = None
    else:
        raw_times = payload.get("t")
        raw_counts = payload.get("y")

    if isinstance(raw_times, list):
        for token in raw_times:
            if isinstance(token, str) and len(token) > MAX_TIME_TOKEN_CHARS:
                raise K9ResourceLimitError(
                    f"time token exceeds {MAX_TIME_TOKEN_CHARS} characters"
                )
    if isinstance(raw_counts, list):
        for count in raw_counts:
            if (
                isinstance(count, int)
                and not isinstance(count, bool)
                and count.bit_length() > MAX_INTEGER_BITS
            ):
                raise K9ResourceLimitError(
                    f"count exceeds {MAX_INTEGER_BITS}-bit admission limit"
                )

    try:
        parsed = parse_case(payload)
    except InputContractError as exc:
        raise K9InputError(str(exc)) from exc

    if len(parsed.counts) > MAX_POINTS:
        raise K9ResourceLimitError(f"point count exceeds {MAX_POINTS}")
    for token in parsed.time_tokens:
        if len(token) > MAX_TIME_TOKEN_CHARS:
            raise K9ResourceLimitError(
                f"time token exceeds {MAX_TIME_TOKEN_CHARS} characters"
            )
    for count in parsed.counts:
        if count.bit_length() > MAX_INTEGER_BITS:
            raise K9ResourceLimitError(
                f"count exceeds {MAX_INTEGER_BITS}-bit admission limit"
            )
    for exact_time in parsed.exact_times:
        if (
            exact_time.numerator.bit_length() > MAX_INTEGER_BITS
            or exact_time.denominator.bit_length() > MAX_INTEGER_BITS
        ):
            raise K9ResourceLimitError(
                f"exact time exceeds {MAX_INTEGER_BITS}-bit admission limit"
            )
    return parsed


def admit_k9_job(job: dict[str, Any]) -> ParsedCase:
    """Return one admitted K9 case without invoking the scientific core."""

    payload = _validate_job_envelope(job)
    return _admit_payload(payload)


def _laboratory_status(instrument_status: str) -> str:
    if instrument_status == "INVALID_INPUT":
        return "INVALID_INPUT"
    if instrument_status == "INCONCLUSIVE":
        return "INSTRUMENT_INCONCLUSIVE"
    return "REFERENCE_UNAVAILABLE"


def execute_k9_hp(job: dict[str, Any]) -> dict[str, Any]:
    """Admit an exact payload, invoke frozen K9, and package its unchanged result."""

    payload = _validate_job_envelope(job)
    _admit_payload(payload)
    result = analyze_case(payload)
    primary = result.get("primary_50")
    if not isinstance(primary, dict) or not isinstance(primary.get("status"), str):
        raise RuntimeError("K9 HP returned an invalid result envelope")
    instrument_status = primary["status"]
    if instrument_status not in KNOWN_K9_STATUSES:
        return {
            "format_version": FORMAT_VERSION,
            "instrument_id": INSTRUMENT_ID,
            "instrument_result": None,
            "instrument_status": instrument_status,
            "status": "INSTRUMENT_ERROR",
            "verified": False,
        }
    return {
        "format_version": FORMAT_VERSION,
        "instrument_id": INSTRUMENT_ID,
        "instrument_result": result,
        "instrument_status": instrument_status,
        "status": _laboratory_status(instrument_status),
        "verified": False,
    }
