"""Product contracts for the T1 scaffold and T2 K9 working instrument."""

from __future__ import annotations

import hashlib
import json
from importlib.resources import files
import os
from pathlib import Path
import stat
from typing import Any

from jsonschema import Draft202012Validator

from .canonical import (
    MAX_JSON_BYTES,
    CanonicalJSONError,
    JSONResourceLimitError,
    _check_structural_limits,
    parse_json_bytes,
)


FORMAT_VERSION = "1.0"
EXIT_OK = 0
EXIT_CHECK_FAILED = 1
EXIT_NOT_PERFORMED = 2

TA_P1_CASE_ID = "TA-P1"
TA_P1_INPUT_SHA256 = (
    "aab150a89ec9544d3db373a98877982642ce62b71a9cecf6b749280ae50adc5e"
)
TA_P1_R2_CORE_SHA256 = (
    "76db9ce807f17f3954913db44d1e0a357395b285f900a58d4d4f7f042eb59c26"
)
TA_P1_R2_WORKER_SHA256 = (
    "30f24b777e3799d7fa199a8ac52c573cdd2e9c50859e5e5e6c74c72d26c2330a"
)
TA_P1_HISTORICAL_R2_WORKER_SHA256 = (
    "deefa7485d90f72779bf3b140ffcb1bec7b1d1e08d0a4459e778e503024e536a"
)
TA_P1_SCIENTIFIC_RESULT_SHA256 = (
    "2b3bbf5c48d0f79803a0d975ac87356e635777253587971f5ea426d3fd34cac7"
)

INSTRUMENTS = (
    {
        "id": "k9-hp-v0.4",
        "implementation_status": "IMPLEMENTED",
        "live_execution_status": "NOT_AUTHORIZED",
        "reference_status": "REFERENCE_UNAVAILABLE",
        "role": "WORKING_INSTRUMENT",
    },
    {
        "id": "r2-v3",
        "implementation_status": "IMPLEMENTED",
        "live_execution_status": "NOT_AUTHORIZED",
        "reference_status": "SEALED_TA_P1_AVAILABLE_LIVE_LOCKED",
        "sealed_case_id": TA_P1_CASE_ID,
        "sealed_input_sha256": TA_P1_INPUT_SHA256,
        "sealed_result_sha256": TA_P1_SCIENTIFIC_RESULT_SHA256,
        "sealed_source_classification": "HISTORICAL_NON_NORMATIVE",
        "scientific_classification": "NON_NORMATIVE",
        "role": "REFERENCE_INSTRUMENT",
    },
)


class JobValidationError(ValueError):
    """A job is unreadable or does not satisfy the frozen T1 schema."""


class JobResourceLimitError(ValueError):
    """A syntactically valid input cannot be admitted within T1 resource limits."""


class _RawIntegerToken(str):
    """Unconverted JSON integer token used only by the K9 resource preflight."""


class _RawDecimalToken(str):
    """Unconverted JSON decimal token used only by the K9 resource preflight."""


def _reject_preflight_constant(token: str) -> None:
    raise ValueError(f"invalid JSON constant: {token}")


def _k9_raw_series(value: Any) -> tuple[Any, Any] | None:
    if not isinstance(value, dict) or value.get("instrument_id") != "k9-hp-v0.4":
        return None
    payload = value.get("input")
    if not isinstance(payload, dict):
        return None
    if payload.get("schema") == "idt-k9-v0.3-real-input-1":
        wrapped = payload.get("input")
        if not isinstance(wrapped, dict):
            return None
        return wrapped.get("t_decimal_strings"), wrapped.get(
            "y_nonnegative_integers"
        )
    return payload.get("t"), payload.get("y")


def _preflight_k9_resource_tokens(data: bytes) -> None:
    """Reject oversized K9 tokens before CPython or K9 performs numeric parsing.

    This is a resource-only pass through the standard-library JSON decoder. It
    deliberately leaves every numeric token as text. The authoritative parse,
    duplicate-key checks, schema validation, and numeric semantics remain in
    ``parse_json_bytes`` and the frozen K9 input adapter.
    """

    try:
        value = json.loads(
            data,
            parse_int=_RawIntegerToken,
            parse_float=_RawDecimalToken,
            parse_constant=_reject_preflight_constant,
        )
    except (UnicodeDecodeError, ValueError, TypeError):
        return
    series = _k9_raw_series(value)
    if series is None:
        return
    times, counts = series
    if isinstance(times, list):
        for token in times:
            if isinstance(token, str) and len(token) > 4_096:
                raise JobResourceLimitError(
                    "time token exceeds 4096 characters"
                )
    if isinstance(counts, list):
        for count in counts:
            if isinstance(count, _RawIntegerToken):
                digits = count.removeprefix("-")
                # Every integer with more than 1234 decimal digits necessarily
                # exceeds 4096 bits. The 1234-digit boundary is checked exactly
                # after the authoritative, still-safe integer conversion.
                if len(digits) > 1_234:
                    raise JobResourceLimitError(
                        "count exceeds 4096-bit admission limit"
                    )


def job_schema() -> dict[str, Any]:
    resource = files("idt_lab").joinpath("schemas/job.schema.json")
    return json.loads(resource.read_text(encoding="utf-8"))


def validate_job(value: Any) -> dict[str, Any]:
    errors = sorted(
        Draft202012Validator(job_schema()).iter_errors(value),
        key=lambda error: tuple(str(item) for item in error.absolute_path),
    )
    if errors:
        detail = "; ".join(error.message for error in errors)
        raise JobValidationError(detail)
    if not isinstance(value, dict):  # Kept explicit for the public type contract.
        raise JobValidationError("job must be an object")
    return value


def load_job_with_raw_sha256(
    path: str | Path, *, k9_resource_preflight: bool = False
) -> tuple[dict[str, Any], str]:
    candidate = Path(path)
    try:
        before = os.lstat(candidate)
        if not stat.S_ISREG(before.st_mode):
            raise JobValidationError(
                "unsupported job file type; a regular file is required"
            )
        if before.st_size > MAX_JSON_BYTES:
            raise JobResourceLimitError(
                f"job exceeds the {MAX_JSON_BYTES}-byte input limit"
            )
        required_flags = {
            name: getattr(os, name, None)
            for name in ("O_NONBLOCK", "O_NOFOLLOW", "O_CLOEXEC")
        }
        missing_flags = [
            name for name, value in required_flags.items() if value is None
        ]
        if missing_flags:
            raise JobValidationError(
                "safe file opening is unavailable; missing POSIX flags: "
                + ", ".join(missing_flags)
            )
        flags = os.O_RDONLY
        for value in required_flags.values():
            assert value is not None
            flags |= value
        descriptor = os.open(candidate, flags)
    except OSError as exc:
        raise JobValidationError(f"cannot read job: {exc}") from exc

    try:
        opened = os.fstat(descriptor)
        if not stat.S_ISREG(opened.st_mode):
            raise JobValidationError(
                "unsupported opened job file type; a regular file is required"
            )
        if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
            raise JobValidationError("job file changed between validation and open")
        if opened.st_size > MAX_JSON_BYTES:
            raise JobResourceLimitError(
                f"job exceeds the {MAX_JSON_BYTES}-byte input limit"
            )

        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(
                descriptor,
                min(65_536, MAX_JSON_BYTES + 1 - total),
            )
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
            if total > MAX_JSON_BYTES:
                raise JobResourceLimitError(
                    f"job exceeds the {MAX_JSON_BYTES}-byte input limit"
                )

        after = os.fstat(descriptor)
        if not stat.S_ISREG(after.st_mode) or (
            after.st_dev,
            after.st_ino,
            after.st_size,
            after.st_mtime_ns,
        ) != (
            opened.st_dev,
            opened.st_ino,
            opened.st_size,
            opened.st_mtime_ns,
        ):
            raise JobValidationError("job file changed while it was being read")
        data = b"".join(chunks)
    except OSError as exc:
        raise JobValidationError(f"cannot read job: {exc}") from exc
    finally:
        os.close(descriptor)

    try:
        structural_text = data.decode("utf-8")
    except UnicodeDecodeError:
        # The authoritative parser below supplies the established T1
        # INVALID_INPUT diagnostic for malformed UTF-8.
        structural_text = None
    if structural_text is not None:
        try:
            _check_structural_limits(structural_text)
        except JSONResourceLimitError as exc:
            raise JobResourceLimitError(str(exc)) from exc

    if k9_resource_preflight:
        _preflight_k9_resource_tokens(data)
    try:
        value = parse_json_bytes(data)
    except JSONResourceLimitError as exc:
        raise JobResourceLimitError(str(exc)) from exc
    except CanonicalJSONError as exc:
        raise JobValidationError(str(exc)) from exc
    return validate_job(value), hashlib.sha256(data).hexdigest()


def load_job(
    path: str | Path, *, k9_resource_preflight: bool = False
) -> dict[str, Any]:
    value, _raw_sha256 = load_job_with_raw_sha256(
        path, k9_resource_preflight=k9_resource_preflight
    )
    return value
