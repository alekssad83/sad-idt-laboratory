"""Canonical JSON rules fixed by Laboratory 1.0 A.5."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import json
from typing import Any


MAX_JSON_BYTES = 1_048_576
MAX_JSON_DEPTH = 64
MAX_JSON_NODES = 100_000
MAX_NUMBER_TOKEN_CHARS = 4_096


class CanonicalJSONError(ValueError):
    """Raised when input cannot be represented by the product JSON contract."""


class JSONResourceLimitError(CanonicalJSONError):
    """Raised when otherwise parseable input exceeds a documented T1 limit."""


def _reject_constant(value: str) -> None:
    raise CanonicalJSONError(f"non-finite JSON number is forbidden: {value}")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            diagnostic_key = json.dumps(key, ensure_ascii=True)
            raise CanonicalJSONError(f"duplicate JSON key: {diagnostic_key}")
        result[key] = value
    return result


def _parse_integer(token: str) -> int:
    if len(token) > MAX_NUMBER_TOKEN_CHARS:
        raise JSONResourceLimitError(
            f"integer token exceeds {MAX_NUMBER_TOKEN_CHARS} characters"
        )
    try:
        return int(token)
    except ValueError as exc:
        raise CanonicalJSONError("invalid JSON integer") from exc


def _parse_decimal(token: str) -> Decimal:
    if len(token) > MAX_NUMBER_TOKEN_CHARS:
        raise JSONResourceLimitError(
            f"decimal token exceeds {MAX_NUMBER_TOKEN_CHARS} characters"
        )
    try:
        value = Decimal(token)
    except (InvalidOperation, ValueError) as exc:
        raise JSONResourceLimitError(
            "decimal token exceeds the local exact-decimal representation limit"
        ) from exc
    if not value.is_finite():
        raise CanonicalJSONError("non-finite JSON number is forbidden")
    # Admission includes the ability to read our own canonical representation.
    # This check never converts through binary floating point.
    _decimal_text(value)
    return value


def _check_structural_limits(text: str) -> None:
    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise JSONResourceLimitError(
                    f"JSON nesting exceeds {MAX_JSON_DEPTH} levels"
                )
        elif character in "]}":
            depth -= 1


def _validate_unicode_scalar(value: str) -> None:
    for index, character in enumerate(value):
        codepoint = ord(character)
        if 0xD800 <= codepoint <= 0xDFFF:
            raise CanonicalJSONError(
                "JSON strings must contain Unicode scalar values; "
                f"lone surrogate U+{codepoint:04X} at string index {index}"
            )


def _validate_json_tree(value: Any) -> None:
    pending: list[tuple[Any, int]] = [(value, 0)]
    nodes = 0
    while pending:
        current, depth = pending.pop()
        nodes += 1
        if nodes > MAX_JSON_NODES:
            raise JSONResourceLimitError(
                f"JSON value exceeds {MAX_JSON_NODES} nodes"
            )
        if depth > MAX_JSON_DEPTH:
            raise JSONResourceLimitError(
                f"JSON nesting exceeds {MAX_JSON_DEPTH} levels"
            )
        if current is None or isinstance(current, (bool, int, Decimal)):
            continue
        if isinstance(current, float):
            raise CanonicalJSONError(
                "binary float is not accepted by canonical JSON; use Decimal"
            )
        if isinstance(current, str):
            _validate_unicode_scalar(current)
            continue
        if isinstance(current, list):
            pending.extend((item, depth + 1) for item in current)
            continue
        if isinstance(current, dict):
            for key, item in current.items():
                if not isinstance(key, str):
                    raise CanonicalJSONError("JSON object keys must be strings")
                _validate_unicode_scalar(key)
                pending.append((item, depth + 1))
            continue
        raise CanonicalJSONError(
            f"unsupported canonical JSON type: {type(current).__name__}"
        )


def parse_json_bytes(data: bytes) -> Any:
    """Decode exact JSON without an intermediate binary floating-point value."""

    if len(data) > MAX_JSON_BYTES:
        raise JSONResourceLimitError(
            f"JSON input exceeds {MAX_JSON_BYTES} bytes"
        )

    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CanonicalJSONError("JSON must be UTF-8") from exc
    _check_structural_limits(text)
    try:
        value = json.loads(
            text,
            object_pairs_hook=_unique_object,
            parse_float=_parse_decimal,
            parse_int=_parse_integer,
            parse_constant=_reject_constant,
        )
    except JSONResourceLimitError:
        raise
    except CanonicalJSONError:
        raise
    except (json.JSONDecodeError, TypeError, RecursionError) as exc:
        raise CanonicalJSONError(f"invalid JSON: {exc}") from exc
    _validate_json_tree(value)
    return value


def _decimal_text(value: Decimal) -> str:
    if not value.is_finite():
        raise CanonicalJSONError("non-finite Decimal is forbidden")
    if value.is_zero():
        return "0"

    parts = value.as_tuple()
    digits = "".join(str(digit) for digit in parts.digits).lstrip("0")
    exponent = parts.exponent
    while len(digits) > 1 and digits.endswith("0"):
        digits = digits[:-1]
        exponent += 1

    adjusted = exponent + len(digits) - 1
    sign = "-" if parts.sign else ""
    point = len(digits) + exponent
    if point <= 0:
        plain_length = len(sign) + 2 + (-point) + len(digits)
    elif point >= len(digits):
        plain_length = len(sign) + point
    else:
        plain_length = len(sign) + len(digits) + 1

    normalized_scientific_length = (
        len(sign)
        + len(digits)
        + (1 if len(digits) > 1 else 0)
        + 1
        + len(str(adjusted))
    )
    coefficient_scientific_length = (
        len(sign) + len(digits) + 1 + len(str(exponent))
    )
    scientific_kind, scientific_length = min(
        (
            ("scientific_normalized", normalized_scientific_length),
            ("scientific_coefficient", coefficient_scientific_length),
        ),
        key=lambda item: (item[1], item[0]),
    )

    prefer_plain = -6 <= adjusted < 21
    candidates = (
        (("plain", plain_length), (scientific_kind, scientific_length))
        if prefer_plain
        else ((scientific_kind, scientific_length), ("plain", plain_length))
    )
    selected = next(
        (kind for kind, length in candidates if length <= MAX_NUMBER_TOKEN_CHARS),
        None,
    )
    if selected is None:
        raise JSONResourceLimitError(
            "canonical decimal token exceeds "
            f"{MAX_NUMBER_TOKEN_CHARS} characters"
        )

    if selected == "plain":
        if point <= 0:
            body = "0." + ("0" * -point) + digits
        elif point >= len(digits):
            body = digits + ("0" * (point - len(digits)))
        else:
            body = digits[:point] + "." + digits[point:]
        return sign + body

    if selected == "scientific_coefficient":
        return f"{sign}{digits}e{exponent}"

    mantissa = digits[0]
    if len(digits) > 1:
        mantissa += "." + digits[1:]
    return f"{sign}{mantissa}e{adjusted}"


def _encode_json(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, Decimal):
        return _decimal_text(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(_encode_json(item) for item in value) + "]"
    if isinstance(value, dict):
        members = (
            _encode_json(key) + ":" + _encode_json(value[key])
            for key in sorted(value)
        )
        return "{" + ",".join(members) + "}"
    raise CanonicalJSONError(
        f"unsupported canonical JSON type: {type(value).__name__}"
    )


def canonical_json_bytes(value: Any) -> bytes:
    """Return sorted, compact UTF-8 JSON with exactly one trailing LF."""

    _validate_json_tree(value)
    try:
        text = _encode_json(value)
        return (text + "\n").encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise CanonicalJSONError(f"value is not canonical JSON: {exc}") from exc
