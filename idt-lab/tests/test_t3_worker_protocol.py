from __future__ import annotations

import base64
import hashlib

import pytest

from idt_lab.canonical import canonical_json_bytes
from idt_lab.worker_protocol import (
    MAX_PROTOCOL_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    WorkerProtocolError,
    WorkerProtocolLimitError,
    WorkerRequest,
    WorkerResponse,
    build_request,
    build_response,
    decode_projection,
    encode_projection,
    parse_request,
    parse_response,
)


HP_HASH = "0" * 64
R2_HASH = "1" * 64
PROJECTION = (
    b'{"case_id":"synthetic-001","metadata":{"t_unit":"s"},'
    b'"t":["0","1","2"],"y":[3,2,1]}\n'
)
PROJECTION_HASH = hashlib.sha256(PROJECTION).hexdigest()


def _request_object(**changes: object) -> dict:
    encoded, digest = encode_projection(PROJECTION)
    value: dict[str, object] = {
        "expected_core_sha256": HP_HASH,
        "input_sha256": digest,
        "instrument_id": "k9-hp-v0.4",
        "projection_b64": encoded,
        "protocol_version": PROTOCOL_VERSION,
    }
    value.update(changes)
    return value


def _response() -> bytes:
    return build_response(
        {"status": "SYNTHETIC_ONLY"},
        instrument_id="r2-v3",
        input_sha256=PROJECTION_HASH,
        core_sha256=R2_HASH,
    )


def test_request_round_trip_preserves_exact_projection() -> None:
    encoded = build_request(
        PROJECTION,
        instrument_id="k9-hp-v0.4",
        expected_core_sha256=HP_HASH,
    )
    parsed = parse_request(
        encoded,
        expected_instrument_id="k9-hp-v0.4",
        expected_core_sha256=HP_HASH,
    )
    assert parsed.projection_bytes == PROJECTION
    assert parsed.input_sha256 == PROJECTION_HASH
    assert encoded.endswith(b"\n") and not encoded.endswith(b"\n\n")


def test_response_round_trip_checks_expected_binding() -> None:
    parsed = parse_response(
        _response(),
        expected_instrument_id="r2-v3",
        expected_input_sha256=PROJECTION_HASH,
        expected_core_sha256=R2_HASH,
    )
    assert parsed.result == {"status": "SYNTHETIC_ONLY"}


@pytest.mark.parametrize("token", ["***", "YQ", "YQ===", "é"])
def test_corrupt_or_noncanonical_base64_is_rejected(token: str) -> None:
    with pytest.raises(WorkerProtocolError, match="projection_b64"):
        decode_projection(token, PROJECTION_HASH)


def test_noncanonical_projection_is_rejected_even_with_matching_hash() -> None:
    noncanonical = b'{"case_id": "synthetic-001", "metadata":{"t_unit":"s"},"t":[],"y":[]}'
    token = base64.b64encode(noncanonical).decode("ascii")
    digest = hashlib.sha256(noncanonical).hexdigest()
    with pytest.raises(WorkerProtocolError, match="canonical"):
        decode_projection(token, digest)


def test_projection_hash_mismatch_is_rejected() -> None:
    token, _digest = encode_projection(PROJECTION)
    with pytest.raises(WorkerProtocolError, match="mismatch"):
        decode_projection(token, "f" * 64)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"protocol_version": "t3-worker-2"}, "version"),
        ({"instrument_id": "unknown"}, "instrument"),
        ({"expected_core_sha256": "2" * 64}, "core"),
        ({"extra": True}, "fields"),
    ],
)
def test_request_identity_and_fields_fail_closed(
    changes: dict[str, object], message: str
) -> None:
    data = canonical_json_bytes(_request_object(**changes))
    with pytest.raises(WorkerProtocolError, match=message):
        parse_request(
            data,
            expected_instrument_id="k9-hp-v0.4",
            expected_core_sha256=HP_HASH,
        )


def test_expected_request_identity_is_independently_checked() -> None:
    data = canonical_json_bytes(_request_object())
    with pytest.raises(WorkerProtocolError, match="instrument_id mismatch"):
        parse_request(
            data,
            expected_instrument_id="r2-v3",
            expected_core_sha256=HP_HASH,
        )
    with pytest.raises(WorkerProtocolError, match="core SHA-256 mismatch"):
        parse_request(
            data,
            expected_instrument_id="k9-hp-v0.4",
            expected_core_sha256=R2_HASH,
        )


def test_duplicate_keys_are_rejected() -> None:
    data = (
        b'{"protocol_version":"t3-worker-1","protocol_version":"t3-worker-1",'
        b'"instrument_id":"k9-hp-v0.4"}\n'
    )
    with pytest.raises(WorkerProtocolError, match="invalid JSON"):
        parse_request(
            data,
            expected_instrument_id="k9-hp-v0.4",
            expected_core_sha256=HP_HASH,
        )


@pytest.mark.parametrize(
    "data",
    [
        b"not-json\n",
        b"{}",
        b"{}\n\n",
        b"{ }\n",
        b"[]\n",
    ],
)
def test_malformed_framing_or_noncanonical_json_is_rejected(data: bytes) -> None:
    with pytest.raises(WorkerProtocolError):
        parse_request(
            data,
            expected_instrument_id="k9-hp-v0.4",
            expected_core_sha256=HP_HASH,
        )


def test_protocol_message_limit_precedes_json_parse() -> None:
    data = b"x" * (MAX_PROTOCOL_MESSAGE_BYTES + 1)
    with pytest.raises(WorkerProtocolLimitError, match="limit"):
        parse_request(
            data,
            expected_instrument_id="k9-hp-v0.4",
            expected_core_sha256=HP_HASH,
        )


def test_nonlimit_protocol_error_has_distinct_type() -> None:
    with pytest.raises(WorkerProtocolError) as captured:
        parse_request(
            b"{}\n",
            expected_instrument_id="k9-hp-v0.4",
            expected_core_sha256=HP_HASH,
        )
    assert not isinstance(captured.value, WorkerProtocolLimitError)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"protocol_version": "wrong"}, "version"),
        ({"instrument_id": "k9-hp-v0.4"}, "instrument"),
        ({"input_sha256": "2" * 64}, "input SHA-256"),
        ({"core_sha256": "3" * 64}, "core SHA-256"),
        ({"extra": None}, "fields"),
    ],
)
def test_response_identity_and_fields_fail_closed(
    changes: dict[str, object], message: str
) -> None:
    value = {
        "core_sha256": R2_HASH,
        "input_sha256": PROJECTION_HASH,
        "instrument_id": "r2-v3",
        "protocol_version": PROTOCOL_VERSION,
        "result": {"status": "SYNTHETIC_ONLY"},
    }
    value.update(changes)
    with pytest.raises(WorkerProtocolError, match=message):
        parse_response(
            canonical_json_bytes(value),
            expected_instrument_id="r2-v3",
            expected_input_sha256=PROJECTION_HASH,
            expected_core_sha256=R2_HASH,
        )


def test_result_must_be_an_object() -> None:
    value = {
        "core_sha256": R2_HASH,
        "input_sha256": PROJECTION_HASH,
        "instrument_id": "r2-v3",
        "protocol_version": PROTOCOL_VERSION,
        "result": [],
    }
    with pytest.raises(WorkerProtocolError, match="result"):
        parse_response(
            canonical_json_bytes(value),
            expected_instrument_id="r2-v3",
            expected_input_sha256=PROJECTION_HASH,
            expected_core_sha256=R2_HASH,
        )


def test_protocol_types_contain_no_trust_or_governance_fields() -> None:
    forbidden = {"trusted", "provenance_ok", "input_binding_ok"}
    assert forbidden.isdisjoint(WorkerRequest.__dataclass_fields__)
    assert forbidden.isdisjoint(WorkerResponse.__dataclass_fields__)
    source = __import__("idt_lab.worker_protocol", fromlist=["x"]).__file__
    assert source is not None
    text = open(source, encoding="utf-8").read()
    assert "ComparisonInput" not in text
    assert "LaboratoryOutcome" not in text
