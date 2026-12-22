#!/usr/bin/env python3
"""Bounded exact ZERO_CHI2 proof engine for K9 v0.4.

The module uses only exact integer and rational arithmetic.  A positive result
or a negative result is a proof; exhaustion of a declared resource budget is
reported as UNRESOLVED.  No floating-point logarithm, factorization, or giant
power construction is used.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
from typing import Iterable


PROVEN_ZERO = "PROVEN_ZERO"
PROVEN_NONZERO = "PROVEN_NONZERO"
UNRESOLVED = "UNRESOLVED"


@dataclass(frozen=True)
class ResourceLimits:
    max_items: int = 1000
    max_input_bits: int = 4096
    max_intermediate_bits: int = 8192
    max_exponent: int = 1_000_000
    max_operations: int = 100_000


DEFAULT_LIMITS = ResourceLimits()


@dataclass(frozen=True)
class ProofResult:
    status: str
    reason: str
    operations: int
    proof_steps: tuple[str, ...]

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "reason": self.reason,
            "operations": self.operations,
            "proof_steps": list(self.proof_steps),
        }


class _ResourceLimit(Exception):
    pass


class _Budget:
    def __init__(self, limits: ResourceLimits) -> None:
        self.limits = limits
        self.operations = 0

    def charge(self, amount: int = 1) -> None:
        self.operations += amount
        if self.operations > self.limits.max_operations:
            raise _ResourceLimit("OPERATION_LIMIT")

    def check_integer(self, value: int) -> None:
        if abs(value).bit_length() > self.limits.max_intermediate_bits:
            raise _ResourceLimit("INTERMEDIATE_BIT_LIMIT")


def _bounded_power_compare(base: int, exponent: int, target: int, budget: _Budget) -> int:
    """Compare base**exponent with target without constructing a value above target."""
    if exponent < 0 or base < 0 or target < 0:
        raise ValueError("nonnegative integers required")
    result = 1
    factor = base
    remaining = exponent
    while remaining:
        budget.charge()
        if remaining & 1:
            if factor and result > target // factor:
                return 1
            result *= factor
            budget.check_integer(result)
        remaining >>= 1
        if remaining:
            if factor and factor > target // factor:
                factor = target + 1
            else:
                factor *= factor
                budget.check_integer(factor)
    return (result > target) - (result < target)


def _perfect_nth_root(value: int, exponent: int, budget: _Budget) -> int | None:
    if value < 0 or exponent <= 0:
        raise ValueError("positive root exponent and nonnegative value required")
    if value in (0, 1) or exponent == 1:
        return value
    if exponent >= value.bit_length():
        return None
    root_bits = (value.bit_length() + exponent - 1) // exponent
    low = 1
    high = min(value, 1 << root_bits)
    while low <= high:
        budget.charge()
        middle = (low + high) // 2
        comparison = _bounded_power_compare(middle, exponent, value, budget)
        if comparison == 0:
            return middle
        if comparison < 0:
            low = middle + 1
        else:
            high = middle - 1
    return None


def _rational_perfect_root(value: Fraction, exponent: int, budget: _Budget) -> Fraction | None:
    numerator = _perfect_nth_root(value.numerator, exponent, budget)
    if numerator is None:
        return None
    denominator = _perfect_nth_root(value.denominator, exponent, budget)
    if denominator is None:
        return None
    return Fraction(numerator, denominator)


def _nontrivial_power_impossible(value: Fraction, root_exponent: int) -> bool:
    """Use 2**k > max(num, den) without constructing 2**k."""
    if value == 1:
        return False
    maximum = max(value.numerator, value.denominator)
    return root_exponent >= maximum.bit_length()


def _prove_ratio_relation(
    ratio_at_point: Fraction,
    reference_ratio: Fraction,
    numerator: int,
    denominator: int,
    budget: _Budget,
) -> tuple[bool | None, str]:
    """Prove u**denominator == v**numerator for reduced nonnegative q."""
    if numerator == 0:
        return (ratio_at_point == 1), "ZERO_TIME_OFFSET"
    if ratio_at_point == 1 or reference_ratio == 1:
        return (
            ratio_at_point == 1 and reference_ratio == 1,
            "UNIT_RATIO_SPECIAL_CASE",
        )
    # Apply the lemma to reference_ratio**numerator == ratio_at_point**denominator.
    # A rational witness w must satisfy reference_ratio=w**denominator and
    # ratio_at_point=w**numerator.
    if _nontrivial_power_impossible(reference_ratio, denominator):
        return False, "REFERENCE_NOT_REQUIRED_POWER_BY_SIZE"
    if _nontrivial_power_impossible(ratio_at_point, numerator):
        return False, "POINT_NOT_REQUIRED_POWER_BY_SIZE"
    if numerator > budget.limits.max_exponent or denominator > budget.limits.max_exponent:
        return None, "EXPONENT_LIMIT"

    reference_root = _rational_perfect_root(reference_ratio, denominator, budget)
    if reference_root is None:
        return False, "REFERENCE_NOT_PERFECT_RATIONAL_POWER"
    point_root = _rational_perfect_root(ratio_at_point, numerator, budget)
    if point_root is None:
        return False, "POINT_NOT_PERFECT_RATIONAL_POWER"
    return reference_root == point_root, "COMMON_RATIONAL_ROOT_COMPARISON"


def prove_exact_zero(
    exact_times: Iterable[Fraction],
    counts: Iterable[int],
    limits: ResourceLimits = DEFAULT_LIMITS,
) -> ProofResult:
    """Return a bounded proof result for exact exponential interpolation."""
    times = list(exact_times)
    observed = list(counts)
    budget = _Budget(limits)
    steps: list[str] = []
    try:
        if len(times) != len(observed) or not times:
            return ProofResult(PROVEN_NONZERO, "SHAPE_MISMATCH_OR_EMPTY", 0, ())
        if len(times) > limits.max_items:
            return ProofResult(UNRESOLVED, "ITEM_LIMIT", 0, ())
        if any(not isinstance(value, Fraction) for value in times):
            return ProofResult(PROVEN_NONZERO, "NON_RATIONAL_TIME", 0, ())
        if any(not isinstance(value, int) or isinstance(value, bool) for value in observed):
            return ProofResult(PROVEN_NONZERO, "NONINTEGER_COUNT", 0, ())
        if any(value <= 0 for value in observed):
            return ProofResult(PROVEN_NONZERO, "NONPOSITIVE_COUNT", 0, ())

        for value in times:
            if max(abs(value.numerator).bit_length(), value.denominator.bit_length()) > limits.max_input_bits:
                return ProofResult(UNRESOLVED, "TIME_INPUT_BIT_LIMIT", 0, ())
        if any(value.bit_length() > limits.max_input_bits for value in observed):
            return ProofResult(UNRESOLVED, "COUNT_INPUT_BIT_LIMIT", 0, ())

        ordered = sorted(zip(times, observed, range(len(times))), key=lambda item: (item[0], item[2]))
        unique: list[tuple[Fraction, int]] = []
        for time_value, count, _ in ordered:
            budget.charge()
            if unique and time_value == unique[-1][0]:
                if count != unique[-1][1]:
                    return ProofResult(
                        PROVEN_NONZERO,
                        "REPEATED_TIME_UNEQUAL_COUNTS",
                        budget.operations,
                        tuple(steps),
                    )
                continue
            unique.append((time_value, count))
        steps.append("Repeated times were grouped and required equal counts.")
        if len(unique) < 2:
            return ProofResult(UNRESOLVED, "INSUFFICIENT_DISTINCT_TIMES", budget.operations, tuple(steps))

        anchor_time, anchor_count = unique[0]
        reference_time, reference_count = unique[1]
        time_span = reference_time - anchor_time
        reference_ratio = Fraction(reference_count, anchor_count)
        for time_value, count in unique:
            budget.charge()
            relative = (time_value - anchor_time) / time_span
            if relative < 0:
                return ProofResult(UNRESOLVED, "ORDERING_INVARIANT_FAILED", budget.operations, tuple(steps))
            numerator = relative.numerator
            denominator = relative.denominator
            if math.gcd(numerator, denominator) != 1:
                return ProofResult(UNRESOLVED, "EXPONENT_REDUCTION_FAILED", budget.operations, tuple(steps))
            ratio = Fraction(count, anchor_count)
            relation, reason = _prove_ratio_relation(
                ratio, reference_ratio, numerator, denominator, budget
            )
            steps.append(
                f"t={time_value}: (y/y0)^{denominator}=(y1/y0)^{numerator}: {reason}"
            )
            if relation is None:
                return ProofResult(UNRESOLVED, reason, budget.operations, tuple(steps))
            if not relation:
                return ProofResult(PROVEN_NONZERO, reason, budget.operations, tuple(steps))
        steps.append("All exact rational power relations have a common rational-root witness.")
        return ProofResult(PROVEN_ZERO, "ALL_RELATIONS_PROVED", budget.operations, tuple(steps))
    except _ResourceLimit as exc:
        return ProofResult(UNRESOLVED, str(exc), budget.operations, tuple(steps))


__all__ = [
    "DEFAULT_LIMITS",
    "PROVEN_NONZERO",
    "PROVEN_ZERO",
    "ProofResult",
    "ResourceLimits",
    "UNRESOLVED",
    "prove_exact_zero",
]
