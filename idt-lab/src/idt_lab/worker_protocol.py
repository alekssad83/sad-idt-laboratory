"""Pure, fail-closed envelopes for future T3 worker communication.

This module performs no process creation and no scientific computation.
Hash echoes prove only protocol consistency; they do not establish worker
identity, provenance, trust, or successful scientific execution.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import re
from types import MappingProxyType
from typing import Any

from .canonical import CanonicalJSONError, canonical_json_bytes, parse_json_bytes


PROTOCOL_VERSION = "t3-worker-1"
MAX_PROTOCOL_MESSAGE_BYTES = 65_536
MAX_PROJECTION_BYTES = 65_536
MAX_TRUSTED_DIRECTION_BYTES = 1_048_576
INSTRUMENT_IDS = frozenset({"k9-hp-v0.4", "r2-v3"})

_SHA256 = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_REQUEST_FIELDS = frozenset(
    {
        "protocol_version",
        "instrument_id",
        "projection_b64",
        "input_sha256",
        "expected_core_sha256",
    }
)
_RESPONSE_FIELDS = frozenset(
    {
        "protocol_version",
        "instrument_id",
        "input_sha256",
        "core_sha256",
        "result",
    }
)


class WorkerProtocolError(ValueError):
    """A worker message is malformed, noncanonical, or inconsistently bound."""


class WorkerProtocolLimitError(WorkerProtocolError):
    """A projection or complete protocol message exceeds its active cap."""


@dataclass(frozen=True)
class DirectionalCaps:
    """Independent byte ceilings; possession does not authorize a policy."""

    request_cap: int = MAX_PROTOCOL_MESSAGE_BYTES
    projection_cap: int = MAX_PROJECTION_BYTES
    stdout_cap: int = MAX_PROTOCOL_MESSAGE_BYTES
    stderr_cap: int = 16_384

    def __post_init__(self) -> None:
        for name, value in (
            ("request_cap", self.request_cap),
            ("projection_cap", self.projection_cap),
            ("stdout_cap", self.stdout_cap),
            ("stderr_cap", self.stderr_cap),
        ):
            if type(value) is not int or value <= 0 or value > MAX_TRUSTED_DIRECTION_BYTES:
                raise WorkerProtocolError(f"{name} is outside the trusted hard ceiling")


LEGACY_DIRECTIONAL_CAPS = DirectionalCaps()
K9_OPEN_001_CANDIDATE_CAPS = DirectionalCaps(
    request_cap=131_072,
    projection_cap=65_536,
    stdout_cap=65_536,
    stderr_cap=16_384,
)
REAL_CANDIDATE_CAPS = DirectionalCaps(
    request_cap=1_048_576,
    projection_cap=786_432,
    stdout_cap=65_536,
    stderr_cap=16_384,
)


@dataclass(frozen=True)
class _TrustedTransportPolicy:
    """One internally registered binding; never decoded from worker JSON."""

    policy_id: str
    case_id: str
    input_sha256: str
    instrument_id: str
    core_sha256: str
    caps: DirectionalCaps

    def __post_init__(self) -> None:
        if type(self.policy_id) is not str or re.fullmatch(r"[A-Z0-9_-]{1,64}", self.policy_id) is None:
            raise WorkerProtocolError("transport policy_id is invalid")
        if type(self.case_id) is not str or not self.case_id:
            raise WorkerProtocolError("transport policy case_id is invalid")
        _require_sha256(self.input_sha256, "transport policy input_sha256")
        _require_instrument_id(self.instrument_id)
        _require_sha256(self.core_sha256, "transport policy core_sha256")
        if type(self.caps) is not DirectionalCaps:
            raise WorkerProtocolError("transport policy caps are invalid")


# Deliberately empty.  K9/REAL candidate caps above are design constants only.
_ACTIVE_TRANSPORT_POLICIES: Mapping[str, _TrustedTransportPolicy] = MappingProxyType({})


@dataclass(frozen=True)
class WorkerRequest:
    protocol_version: str
    instrument_id: str
    projection_bytes: bytes
    input_sha256: str
    expected_core_sha256: str


@dataclass(frozen=True)
class WorkerResponse:
    protocol_version: str
    instrument_id: str
    input_sha256: str
    core_sha256: str
    result: dict[str, Any]


def _require_exact_string(value: object, name: str) -> str:
    if type(value) is not str:
        raise WorkerProtocolError(f"{name} must be an exact string")
    return value


def _require_sha256(value: object, name: str) -> str:
    token = _require_exact_string(value, name)
    if _SHA256.fullmatch(token) is None:
        raise WorkerProtocolError(f"{name} must be lowercase SHA-256")
    return token


def _require_instrument_id(value: object) -> str:
    instrument_id = _require_exact_string(value, "instrument_id")
    if instrument_id not in INSTRUMENT_IDS:
        raise WorkerProtocolError("instrument_id is unsupported")
    return instrument_id


def resolve_transport_policy(
    policy_id: str | None, *, instrument_id: str, core_sha256: str
) -> _TrustedTransportPolicy | None:
    """Resolve only an internally registered policy and bind its core identity."""

    instrument = _require_instrument_id(instrument_id)
    core = _require_sha256(core_sha256, "core_sha256")
    if policy_id is None:
        return None
    if type(policy_id) is not str:
        raise WorkerProtocolError("transport policy_id must be an exact string")
    policy = _ACTIVE_TRANSPORT_POLICIES.get(policy_id)
    if policy is None:
        raise WorkerProtocolError("transport policy is inactive or unknown")
    if policy.instrument_id != instrument or policy.core_sha256 != core:
        raise WorkerProtocolError("transport policy instrument/core mismatch")
    return policy


def transport_policy_id(policy: object | None) -> str | None:
    if policy is None:
        return None
    if type(policy) is not _TrustedTransportPolicy:
        raise WorkerProtocolError("transport policy capability is invalid")
    if _ACTIVE_TRANSPORT_POLICIES.get(policy.policy_id) is not policy:
        raise WorkerProtocolError("transport policy capability is not active")
    return policy.policy_id


def transport_policy_caps(policy: object | None) -> DirectionalCaps:
    transport_policy_id(policy)
    return LEGACY_DIRECTIONAL_CAPS if policy is None else policy.caps


def _verify_policy_binding(
    policy: object | None, *, case_id: object, input_sha256: str
) -> None:
    transport_policy_id(policy)
    if policy is None:
        return
    if type(case_id) is not str or case_id != policy.case_id:
        raise WorkerProtocolError("transport policy case_id mismatch")
    if input_sha256 != policy.input_sha256:
        raise WorkerProtocolError("transport policy input SHA-256 mismatch")


def _parse_canonical_message(data: bytes, *, maximum_bytes: int) -> dict[str, Any]:
    if type(data) is not bytes:
        raise WorkerProtocolError("worker message must be exact bytes")
    if len(data) > maximum_bytes:
        raise WorkerProtocolLimitError("worker message exceeds protocol limit")
    if not data.endswith(b"\n") or data.endswith(b"\n\n"):
        raise WorkerProtocolError("worker message must have exactly one trailing LF")
    try:
        value = parse_json_bytes(data)
        if type(value) is not dict:
            raise WorkerProtocolError("worker message must be an object")
        if canonical_json_bytes(value) != data:
            raise WorkerProtocolError("worker message is not canonical JSON")
    except CanonicalJSONError as exc:
        raise WorkerProtocolError("worker message is invalid JSON") from exc
    return value


def _validate_projection(value: object) -> None:
    if type(value) is not dict or set(value) != {"case_id", "metadata", "t", "y"}:
        raise WorkerProtocolError("projection structure is invalid")
    if type(value["case_id"]) is not str or not value["case_id"]:
        raise WorkerProtocolError("projection case_id is invalid")
    metadata = value["metadata"]
    if type(metadata) is not dict or set(metadata) != {"t_unit"}:
        raise WorkerProtocolError("projection metadata is invalid")
    if type(metadata["t_unit"]) is not str or not metadata["t_unit"]:
        raise WorkerProtocolError("projection t_unit is invalid")
    times, counts = value["t"], value["y"]
    if type(times) is not list or type(counts) is not list or len(times) != len(counts):
        raise WorkerProtocolError("projection series shape is invalid")
    if not all(type(token) is str for token in times):
        raise WorkerProtocolError("projection time token is invalid")
    if not all(type(count) is int and count >= 0 for count in counts):
        raise WorkerProtocolError("projection count is invalid")


def encode_projection(
    projection_bytes: bytes, *, transport_policy: object | None = None
) -> tuple[str, str]:
    """Validate and encode exact canonical projection bytes."""

    if type(projection_bytes) is not bytes:
        raise WorkerProtocolError("projection must be exact bytes")
    caps = transport_policy_caps(transport_policy)
    if len(projection_bytes) > caps.projection_cap:
        raise WorkerProtocolLimitError("projection exceeds protocol limit")
    try:
        projection = parse_json_bytes(projection_bytes)
        if canonical_json_bytes(projection) != projection_bytes:
            raise WorkerProtocolError("projection is not canonical JSON")
    except CanonicalJSONError as exc:
        raise WorkerProtocolError("projection is invalid JSON") from exc
    _validate_projection(projection)
    encoded = base64.b64encode(projection_bytes).decode("ascii")
    digest = hashlib.sha256(projection_bytes).hexdigest()
    _verify_policy_binding(
        transport_policy, case_id=projection["case_id"], input_sha256=digest
    )
    return encoded, digest


def decode_projection(
    encoded: object,
    expected_sha256: object,
    *,
    transport_policy: object | None = None,
) -> bytes:
    """Strictly decode, canonicalize, and bind projection bytes to SHA-256."""

    token = _require_exact_string(encoded, "projection_b64")
    expected = _require_sha256(expected_sha256, "input_sha256")
    try:
        raw = token.encode("ascii")
        projection_bytes = base64.b64decode(raw, validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError) as exc:
        raise WorkerProtocolError("projection_b64 is invalid") from exc
    if base64.b64encode(projection_bytes) != raw:
        raise WorkerProtocolError("projection_b64 is noncanonical")
    _encoded, actual = encode_projection(
        projection_bytes, transport_policy=transport_policy
    )
    if actual != expected:
        raise WorkerProtocolError("projection SHA-256 mismatch")
    return projection_bytes


def build_request(
    projection_bytes: bytes,
    *,
    instrument_id: str,
    expected_core_sha256: str,
    transport_policy: object | None = None,
) -> bytes:
    """Build one bounded canonical request without assigning trust."""

    instrument = _require_instrument_id(instrument_id)
    core_hash = _require_sha256(expected_core_sha256, "expected_core_sha256")
    caps = transport_policy_caps(transport_policy)
    if transport_policy is not None:
        if transport_policy.instrument_id != instrument or transport_policy.core_sha256 != core_hash:
            raise WorkerProtocolError("transport policy instrument/core mismatch")
    projection_b64, input_hash = encode_projection(
        projection_bytes, transport_policy=transport_policy
    )
    message = canonical_json_bytes(
        {
            "expected_core_sha256": core_hash,
            "input_sha256": input_hash,
            "instrument_id": instrument,
            "projection_b64": projection_b64,
            "protocol_version": PROTOCOL_VERSION,
        }
    )
    if len(message) > caps.request_cap:
        raise WorkerProtocolLimitError("worker message exceeds protocol limit")
    return message


def parse_request(
    data: bytes,
    *,
    expected_instrument_id: str,
    expected_core_sha256: str,
    transport_policy: object | None = None,
) -> WorkerRequest:
    """Parse and independently compare the request's expected identities."""

    expected_instrument = _require_instrument_id(expected_instrument_id)
    expected_core = _require_sha256(expected_core_sha256, "expected_core_sha256")
    caps = transport_policy_caps(transport_policy)
    if transport_policy is not None:
        if transport_policy.instrument_id != expected_instrument or transport_policy.core_sha256 != expected_core:
            raise WorkerProtocolError("transport policy instrument/core mismatch")
    value = _parse_canonical_message(
        data, maximum_bytes=caps.request_cap
    )
    if set(value) != _REQUEST_FIELDS:
        raise WorkerProtocolError("request fields are invalid")
    if value["protocol_version"] != PROTOCOL_VERSION:
        raise WorkerProtocolError("protocol version mismatch")
    instrument = _require_instrument_id(value["instrument_id"])
    if instrument != expected_instrument:
        raise WorkerProtocolError("instrument_id mismatch")
    core_hash = _require_sha256(value["expected_core_sha256"], "expected_core_sha256")
    if core_hash != expected_core:
        raise WorkerProtocolError("expected core SHA-256 mismatch")
    projection = decode_projection(
        value["projection_b64"],
        value["input_sha256"],
        transport_policy=transport_policy,
    )
    return WorkerRequest(
        protocol_version=PROTOCOL_VERSION,
        instrument_id=instrument,
        projection_bytes=projection,
        input_sha256=_require_sha256(value["input_sha256"], "input_sha256"),
        expected_core_sha256=core_hash,
    )


def build_response(
    result: dict[str, Any],
    *,
    instrument_id: str,
    input_sha256: str,
    core_sha256: str,
    transport_policy: object | None = None,
) -> bytes:
    """Build a bounded response whose hashes remain untrusted echoes."""

    if type(result) is not dict:
        raise WorkerProtocolError("result must be an exact object")
    instrument = _require_instrument_id(instrument_id)
    input_hash = _require_sha256(input_sha256, "input_sha256")
    core_hash = _require_sha256(core_sha256, "core_sha256")
    caps = transport_policy_caps(transport_policy)
    if transport_policy is not None:
        if transport_policy.instrument_id != instrument or transport_policy.core_sha256 != core_hash:
            raise WorkerProtocolError("transport policy instrument/core mismatch")
        _verify_policy_binding(
            transport_policy,
            case_id=transport_policy.case_id,
            input_sha256=input_hash,
        )
    message = canonical_json_bytes(
        {
            "core_sha256": core_hash,
            "input_sha256": input_hash,
            "instrument_id": instrument,
            "protocol_version": PROTOCOL_VERSION,
            "result": result,
        }
    )
    if len(message) > caps.stdout_cap:
        raise WorkerProtocolLimitError("worker message exceeds protocol limit")
    return message


def parse_response(
    data: bytes,
    *,
    expected_instrument_id: str,
    expected_input_sha256: str,
    expected_core_sha256: str,
    transport_policy: object | None = None,
) -> WorkerResponse:
    """Validate response binding without treating worker claims as trust."""

    expected_instrument = _require_instrument_id(expected_instrument_id)
    expected_input = _require_sha256(expected_input_sha256, "input_sha256")
    expected_core = _require_sha256(expected_core_sha256, "core_sha256")
    caps = transport_policy_caps(transport_policy)
    if transport_policy is not None:
        if transport_policy.instrument_id != expected_instrument or transport_policy.core_sha256 != expected_core:
            raise WorkerProtocolError("transport policy instrument/core mismatch")
        _verify_policy_binding(
            transport_policy,
            case_id=transport_policy.case_id,
            input_sha256=expected_input,
        )
    value = _parse_canonical_message(
        data, maximum_bytes=caps.stdout_cap
    )
    if set(value) != _RESPONSE_FIELDS:
        raise WorkerProtocolError("response fields are invalid")
    if value["protocol_version"] != PROTOCOL_VERSION:
        raise WorkerProtocolError("protocol version mismatch")
    instrument = _require_instrument_id(value["instrument_id"])
    if instrument != expected_instrument:
        raise WorkerProtocolError("instrument_id mismatch")
    input_hash = _require_sha256(value["input_sha256"], "input_sha256")
    if input_hash != expected_input:
        raise WorkerProtocolError("response input SHA-256 mismatch")
    core_hash = _require_sha256(value["core_sha256"], "core_sha256")
    if core_hash != expected_core:
        raise WorkerProtocolError("response core SHA-256 mismatch")
    result = value["result"]
    if type(result) is not dict:
        raise WorkerProtocolError("response result must be an object")
    return WorkerResponse(
        protocol_version=PROTOCOL_VERSION,
        instrument_id=instrument,
        input_sha256=input_hash,
        core_sha256=core_hash,
        result=result,
    )


__all__ = [
    "DirectionalCaps",
    "INSTRUMENT_IDS",
    "K9_OPEN_001_CANDIDATE_CAPS",
    "LEGACY_DIRECTIONAL_CAPS",
    "MAX_PROJECTION_BYTES",
    "MAX_PROTOCOL_MESSAGE_BYTES",
    "MAX_TRUSTED_DIRECTION_BYTES",
    "PROTOCOL_VERSION",
    "REAL_CANDIDATE_CAPS",
    "WorkerProtocolError",
    "WorkerProtocolLimitError",
    "WorkerRequest",
    "WorkerResponse",
    "build_request",
    "build_response",
    "decode_projection",
    "encode_projection",
    "parse_request",
    "parse_response",
    "resolve_transport_policy",
    "transport_policy_caps",
    "transport_policy_id",
]
