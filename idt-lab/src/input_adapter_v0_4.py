#!/usr/bin/env python3
"""Shared K9 v0.4 input normalization and exact-decimal parsing."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import json
import math
from pathlib import Path
import re
from typing import Iterable, Iterator


DECIMAL_TOKEN = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)\Z")
FORBIDDEN_REFERENCE_KEYS = {
    "A",
    "amplitude",
    "chi2",
    "chi_square",
    "expected_A",
    "expected_chi2",
    "expected_lambda",
    "lambda",
    "reference_A",
    "reference_chi2",
    "reference_lambda",
}


class InputContractError(ValueError):
    """Stable invalid-input signal."""


class Binary64InputError(ArithmeticError):
    """Stable FAST conversion failure."""


@dataclass(frozen=True)
class ParsedCase:
    case_id: str
    metadata: dict
    time_tokens: tuple[str, ...]
    counts: tuple[int, ...]
    exact_times: tuple[Fraction, ...]

    @property
    def t_unit(self) -> str:
        return self.metadata["t_unit"]

    def exact_shifted_times(self) -> tuple[Fraction, ...]:
        anchor = min(self.exact_times)
        return tuple(value - anchor for value in self.exact_times)

    def binary64_shifted_times(self) -> tuple[float, ...]:
        """Shift exactly first, then convert each exact difference to binary64."""
        exact_shifted = self.exact_shifted_times()
        try:
            converted = tuple(float(value) for value in exact_shifted)
        except (OverflowError, ValueError) as exc:
            raise Binary64InputError("TIME_CONVERSION_NONFINITE") from exc
        if not all(math.isfinite(value) for value in converted):
            raise Binary64InputError("TIME_CONVERSION_NONFINITE")
        mapping: dict[Fraction, float] = {}
        for exact, binary in zip(exact_shifted, converted):
            previous = mapping.setdefault(exact, binary)
            if previous != binary:
                raise Binary64InputError("NONDETERMINISTIC_TIME_CONVERSION")
        if len(set(exact_shifted)) != len(set(converted)):
            raise Binary64InputError("TIME_DISTINGUISHABILITY_LOSS")
        return converted


def _walk_keys(value) -> Iterator[str]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _walk_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_keys(child)


def normalize_case(raw: dict) -> dict:
    """Normalize the base K9 shape and the verified REAL wrapper shape."""
    if not isinstance(raw, dict):
        raise InputContractError("CASE_NOT_OBJECT")
    if raw.get("schema") == "idt-k9-v0.3-real-input-1":
        try:
            source = raw["source"]
            mapping = raw["mapping"]
            payload = raw["input"]
            return {
                "case_id": raw["case_id"],
                "metadata": {
                    "set": "REAL",
                    "contract_expectation": "VALID",
                    "t_unit": payload["t_unit"],
                    "y_unit": payload["y_unit"],
                    "source_sha256": source["sha256"],
                    "source_path": source["path"],
                    "mapping_t": mapping["t"],
                    "mapping_y": mapping["y"],
                },
                "t": payload["t_decimal_strings"],
                "y": payload["y_nonnegative_integers"],
            }
        except (KeyError, TypeError) as exc:
            raise InputContractError("REAL_WRAPPER_INVALID") from exc
    if set(raw) != {"case_id", "metadata", "t", "y"}:
        raise InputContractError("UNEXPECTED_TOP_LEVEL_FIELDS")
    return raw


def parse_case(raw: dict) -> ParsedCase:
    case = normalize_case(raw)
    case_id = case.get("case_id")
    metadata = case.get("metadata")
    times = case.get("t")
    counts = case.get("y")
    if not isinstance(case_id, str) or not case_id:
        raise InputContractError("CASE_ID_INVALID")
    if not isinstance(metadata, dict):
        raise InputContractError("METADATA_INVALID")
    if not isinstance(metadata.get("t_unit"), str) or not metadata["t_unit"]:
        raise InputContractError("TIME_UNIT_MISSING")
    if not isinstance(times, list) or not isinstance(counts, list) or len(times) != len(counts):
        raise InputContractError("T_Y_SHAPE_MISMATCH")
    if any(key in FORBIDDEN_REFERENCE_KEYS for key in _walk_keys(case)):
        raise InputContractError("FORBIDDEN_REFERENCE_FIELD")
    if not all(isinstance(token, str) and DECIMAL_TOKEN.fullmatch(token) for token in times):
        raise InputContractError("TIME_TOKEN_INVALID")
    if not all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in counts):
        raise InputContractError("COUNT_INVALID")
    try:
        exact_times = tuple(Fraction(token) for token in times)
    except (ValueError, ZeroDivisionError) as exc:
        raise InputContractError("TIME_TOKEN_INVALID") from exc
    return ParsedCase(case_id, dict(metadata), tuple(times), tuple(counts), exact_times)


def load_cases(paths: Iterable[Path]) -> Iterator[tuple[Path, int, dict]]:
    for path in paths:
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".jsonl":
            for line_number, line in enumerate(text.splitlines(), 1):
                if line:
                    yield path, line_number, normalize_case(json.loads(line))
        else:
            yield path, 1, normalize_case(json.loads(text))


__all__ = [
    "Binary64InputError",
    "InputContractError",
    "ParsedCase",
    "load_cases",
    "normalize_case",
    "parse_case",
]
