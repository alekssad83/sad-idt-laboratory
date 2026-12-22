"""Immutable binding of one T2-admitted K9 case for later T3 integration."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import hashlib
from typing import Literal

from input_adapter_v0_4 import DECIMAL_TOKEN, ParsedCase

from .canonical import canonical_json_bytes
from .comparison import parent_predicate
from .instruments import k9_hp_v0_4 as _k9_adapter


InputShape = Literal["BASE", "REAL_WRAPPER"]
CLAIMED_UNVERIFIED = "CLAIMED_UNVERIFIED"


@dataclass(frozen=True)
class SourceProvenance:
    """Unverified source claims copied separately from scientific input."""

    verification_status: str
    dataset_kind: str | None
    source_path: str | None
    source_sha256: str | None
    mapping_t: str | None
    mapping_y: str | None


@dataclass(frozen=True)
class AdmittedCaseBinding:
    """A deep-immutable snapshot made from a single admitted ``ParsedCase``."""

    case_id: str
    t_unit: str
    time_tokens: tuple[str, ...]
    counts: tuple[int, ...]
    exact_times: tuple[Fraction, ...]
    canonical_projection_bytes: bytes
    canonical_admitted_case_sha256: str
    parent_status: str | None
    input_shape: InputShape
    source_provenance: SourceProvenance


@dataclass(frozen=True)
class _ParsedSnapshot:
    case_id: object
    metadata: dict[object, object]
    time_tokens: tuple[object, ...]
    counts: tuple[object, ...]
    exact_times: tuple[object, ...]


def _optional_string(metadata: dict[object, object], key: str) -> str | None:
    value = metadata.get(key)
    return value if type(value) is str else None


def _snapshot_parsed_case(parsed: ParsedCase) -> _ParsedSnapshot:
    if type(parsed) is not ParsedCase:
        raise TypeError("parsed must be an exact ParsedCase")
    if type(parsed.metadata) is not dict:
        raise TypeError("admitted metadata must be an exact dict")
    if type(parsed.time_tokens) is not tuple:
        raise TypeError("admitted time_tokens must be an exact tuple")
    if type(parsed.counts) is not tuple:
        raise TypeError("admitted counts must be an exact tuple")
    if type(parsed.exact_times) is not tuple:
        raise TypeError("admitted exact_times must be an exact tuple")

    # Copy every container before inspecting scientific values. Exact tuples
    # are immutable, but generator copies ensure the binding owns its tuples.
    return _ParsedSnapshot(
        case_id=parsed.case_id,
        metadata=dict(parsed.metadata),
        time_tokens=tuple(item for item in parsed.time_tokens),
        counts=tuple(item for item in parsed.counts),
        exact_times=tuple(item for item in parsed.exact_times),
    )


def _validate_snapshot(snapshot: _ParsedSnapshot) -> None:
    if type(snapshot.case_id) is not str or not snapshot.case_id:
        raise ValueError("admitted case_id is invalid")
    t_unit = snapshot.metadata.get("t_unit")
    if type(t_unit) is not str or not t_unit:
        raise ValueError("admitted t_unit is invalid")
    if not (
        len(snapshot.time_tokens) == len(snapshot.counts) == len(snapshot.exact_times)
    ):
        raise ValueError("admitted series lengths are inconsistent")
    if len(snapshot.counts) > _k9_adapter.MAX_POINTS:
        raise ValueError("admitted point count exceeds T2 limit")

    for token, exact_time in zip(snapshot.time_tokens, snapshot.exact_times):
        if (
            type(token) is not str
            or len(token) > _k9_adapter.MAX_TIME_TOKEN_CHARS
            or DECIMAL_TOKEN.fullmatch(token) is None
        ):
            raise ValueError("admitted time token is invalid")
        if type(exact_time) is not Fraction or exact_time != Fraction(token):
            raise ValueError("admitted time token and exact time disagree")
        if (
            exact_time.numerator.bit_length() > _k9_adapter.MAX_INTEGER_BITS
            or exact_time.denominator.bit_length() > _k9_adapter.MAX_INTEGER_BITS
        ):
            raise ValueError("admitted exact time exceeds T2 limit")

    for count in snapshot.counts:
        if (
            type(count) is not int
            or count < 0
            or count.bit_length() > _k9_adapter.MAX_INTEGER_BITS
        ):
            raise ValueError("admitted count is invalid")


def bind_admitted_case(
    parsed: ParsedCase, *, input_shape: InputShape
) -> AdmittedCaseBinding:
    """Bind a T2-admitted case without re-admission or scientific execution."""

    if type(input_shape) is not str or input_shape not in {"BASE", "REAL_WRAPPER"}:
        raise ValueError("input_shape is invalid")
    snapshot = _snapshot_parsed_case(parsed)
    _validate_snapshot(snapshot)

    case_id = snapshot.case_id
    t_unit = snapshot.metadata["t_unit"]
    time_tokens = snapshot.time_tokens
    counts = snapshot.counts
    exact_times = snapshot.exact_times
    projection = {
        "case_id": case_id,
        "metadata": {"t_unit": t_unit},
        "t": list(time_tokens),
        "y": list(counts),
    }
    canonical_bytes = canonical_json_bytes(projection)

    # Only the frozen adapter's normalized source descriptors are retained.
    # They remain descriptive and are never inferred from the projection hash.
    metadata = snapshot.metadata
    source_provenance = SourceProvenance(
        verification_status=CLAIMED_UNVERIFIED,
        dataset_kind=(
            _optional_string(metadata, "set")
            if input_shape == "REAL_WRAPPER"
            else None
        ),
        source_path=(
            _optional_string(metadata, "source_path")
            if input_shape == "REAL_WRAPPER"
            else None
        ),
        source_sha256=(
            _optional_string(metadata, "source_sha256")
            if input_shape == "REAL_WRAPPER"
            else None
        ),
        mapping_t=(
            _optional_string(metadata, "mapping_t")
            if input_shape == "REAL_WRAPPER"
            else None
        ),
        mapping_y=(
            _optional_string(metadata, "mapping_y")
            if input_shape == "REAL_WRAPPER"
            else None
        ),
    )

    predicate_view = _PredicateView(counts=counts, exact_times=exact_times)
    return AdmittedCaseBinding(
        case_id=case_id,
        t_unit=t_unit,
        time_tokens=time_tokens,
        counts=counts,
        exact_times=exact_times,
        canonical_projection_bytes=canonical_bytes,
        canonical_admitted_case_sha256=hashlib.sha256(canonical_bytes).hexdigest(),
        parent_status=parent_predicate(predicate_view),
        input_shape=input_shape,
        source_provenance=source_provenance,
    )


def _input_shape(job: dict[str, object]) -> InputShape:
    payload = job.get("input")
    if isinstance(payload, dict) and payload.get("schema") == "idt-k9-v0.3-real-input-1":
        return "REAL_WRAPPER"
    return "BASE"


def _snapshot_json_value(value: object) -> object:
    value_type = type(value)
    if value is None or value_type in {bool, int, str, Decimal}:
        return value
    if value_type is list:
        return [_snapshot_json_value(item) for item in value]
    if value_type is dict:
        result: dict[str, object] = {}
        for key, item in value.items():
            if type(key) is not str:
                raise TypeError("job object keys must be exact strings")
            result[key] = _snapshot_json_value(item)
        return result
    raise TypeError("job contains a non-canonical or subclassed value")


def admit_and_bind_k9_job(job: dict[str, object]) -> AdmittedCaseBinding:
    """Atomically admit once and bind the resulting immutable snapshot."""

    if type(job) is not dict:
        raise TypeError("job must be an exact dict")
    try:
        snapshot = _snapshot_json_value(job)
    except RecursionError as exc:
        raise ValueError("job snapshot nesting is excessive") from exc
    if type(snapshot) is not dict:  # Defensive: exact input dict must remain one.
        raise TypeError("job snapshot is invalid")
    input_shape = _input_shape(snapshot)
    parsed = _k9_adapter.admit_k9_job(snapshot)
    return bind_admitted_case(parsed, input_shape=input_shape)


@dataclass(frozen=True)
class _PredicateView:
    counts: tuple[int, ...]
    exact_times: tuple[Fraction, ...]


__all__ = [
    "AdmittedCaseBinding",
    "CLAIMED_UNVERIFIED",
    "SourceProvenance",
    "admit_and_bind_k9_job",
    "bind_admitted_case",
]
