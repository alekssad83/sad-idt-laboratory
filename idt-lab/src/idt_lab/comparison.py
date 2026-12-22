"""Pure T3 interval certification and deterministic comparison logic.

This module deliberately performs no instrument execution, filesystem access,
or scientific fitting.  It consumes already-admitted exact values and
validated evidence structures.  R2 remains non-normative and arbitrary R2
input remains prohibited.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from fractions import Fraction
import math
import re
from types import MappingProxyType
from typing import Protocol


MAX_EXACT_COMPONENT_BITS = 4_096
MAX_EXACT_TOKEN_CHARS = 2_470
SCI_SIGNIFICANT_DIGITS = 50
MAX_SCI_EXPONENT_ABS = 1_234
MAX_SCI_TOKEN_CHARS = 58
R2_INTERVAL_EXPORT_DIGITS = 50
OMITTED_SIZE_LITERAL = "omitted(size)"
CRITERION_DELTA = Fraction(1, 10**30)

_EXACT_RATIONAL = re.compile(r"-?(0|[1-9][0-9]*)/[1-9][0-9]*\Z", re.ASCII)
_SCI_NONZERO = re.compile(
    r"(-?)([1-9])\.([0-9]{49})e(0|-?[1-9][0-9]{0,3})\Z", re.ASCII
)

HP_KNOWN_STATUSES = frozenset(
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
R2_KNOWN_STATUSES = frozenset(HP_KNOWN_STATUSES | {"R2_TIMEOUT"})
SCIENTIFIC_DECISION_STATUSES = frozenset(
    {
        "INVALID_DOF",
        "NONIDENTIFIABLE_ALL_ZERO",
        "NONIDENTIFIABLE_TIME",
        "NO_FINITE_MLE",
        "OUT_OF_DECAY_DOMAIN",
        "ZERO_CHI2",
        "ZERO_UNRESOLVED",
        "OK",
    }
)
ZERO_FAMILY = frozenset({"OK", "ZERO_CHI2", "ZERO_UNRESOLVED"})
STATUS_ONLY_CANDIDATES = frozenset(
    {
        "INVALID_DOF",
        "NONIDENTIFIABLE_ALL_ZERO",
        "NONIDENTIFIABLE_TIME",
        "NO_FINITE_MLE",
    }
)
STATUS_ONLY_ALLOWLIST_1_0 = frozenset(
    {"INVALID_DOF", "NONIDENTIFIABLE_ALL_ZERO", "NONIDENTIFIABLE_TIME"}
)
MANDATORY_METRICS = ("lambda", "A", "chi2_per_dof")


class ComparisonError(ValueError):
    """The supplied evidence is malformed and cannot support a result."""


@dataclass(frozen=True)
class CertifiedInterval:
    lower: Fraction
    upper: Fraction
    representation: str

    def __post_init__(self) -> None:
        if not isinstance(self.lower, Fraction) or not isinstance(
            self.upper, Fraction
        ):
            raise ComparisonError("interval endpoints must be exact Fractions")
        if self.lower > self.upper:
            raise ComparisonError("interval lower endpoint exceeds upper endpoint")
        if self.representation not in {"EXACT", "SCI_FALLBACK"}:
            raise ComparisonError("unsupported interval representation")


@dataclass(frozen=True)
class MetricEvidence:
    hp_value: Fraction | None
    interval: CertifiedInterval | None
    trusted: bool = True


@dataclass(frozen=True)
class MetricDecision:
    outcome: str
    diagnostic: str | None = None


class ParsedCaseLike(Protocol):
    counts: Sequence[int]
    exact_times: Sequence[Fraction]


@dataclass(frozen=True)
class ComparisonInput:
    """Already-bound evidence for the pure first-match state machine."""

    admission_failure: str | None = None
    provenance_ok: bool = True
    input_binding_ok: bool = True
    timed_out: bool = False
    hp_child_ok: bool = True
    r2_child_ok: bool = True
    hp_status: str | None = None
    r2_status: str | None = None
    parent_status: str | None = None
    hp_self_check_passed: bool | None = None
    hp_exact_zero_check_complete: bool = False
    hp_zero_evidence_complete: bool = False
    r2_zero_proof_complete: bool = False
    r2_exact_fit_evidence_present: bool = False
    r2_exact_fit_result: bool | None = None
    only_ln_a: bool = False
    add1_closed: bool = False
    status_only_accepted: bool = False
    metrics: Mapping[str, MetricEvidence] = field(default_factory=dict)


@dataclass(frozen=True)
class LaboratoryOutcome:
    status: str
    exit_code: int
    rule: str
    mode: str | None = None
    diagnostic: str | None = None
    cm1_ok_ok_path: bool = False
    hp_exact_zero_check_complete: bool | None = None
    metric_decisions: Mapping[str, MetricDecision] | None = None


def parse_exact_rational(token: str) -> Fraction:
    """Parse one canonical bounded rational endpoint."""

    if not isinstance(token, str) or not token.isascii():
        raise ComparisonError("exact endpoint must be an ASCII string")
    if len(token) > MAX_EXACT_TOKEN_CHARS:
        raise ComparisonError("exact endpoint exceeds token limit")
    if _EXACT_RATIONAL.fullmatch(token) is None:
        raise ComparisonError("exact endpoint grammar is invalid")
    numerator_text, denominator_text = token.split("/", 1)
    numerator = int(numerator_text)
    denominator = int(denominator_text)
    if numerator == 0 and token != "0/1":
        raise ComparisonError("zero exact endpoint must be 0/1")
    if math.gcd(abs(numerator), denominator) != 1:
        raise ComparisonError("exact endpoint must be reduced")
    if (
        abs(numerator).bit_length() > MAX_EXACT_COMPONENT_BITS
        or denominator.bit_length() > MAX_EXACT_COMPONENT_BITS
    ):
        raise ComparisonError("exact endpoint exceeds component bit limit")
    return Fraction(numerator, denominator)


def _power_of_ten(exponent: int) -> Fraction:
    if exponent >= 0:
        return Fraction(10**exponent, 1)
    return Fraction(1, 10 ** (-exponent))


def parse_sci_outward(token: str) -> CertifiedInterval:
    """Reconstruct the exact outward enclosure of one frozen ``_sci`` token."""

    if token == "0":
        return CertifiedInterval(Fraction(0), Fraction(0), "SCI_FALLBACK")
    if not isinstance(token, str) or not token.isascii():
        raise ComparisonError("_sci token must be an ASCII string")
    if len(token) > MAX_SCI_TOKEN_CHARS:
        raise ComparisonError("_sci token exceeds token limit")
    match = _SCI_NONZERO.fullmatch(token)
    if match is None:
        raise ComparisonError("_sci grammar is invalid")
    sign, first_digit, trailing_digits, exponent_text = match.groups()
    exponent = int(exponent_text)
    if abs(exponent) > MAX_SCI_EXPONENT_ABS:
        raise ComparisonError("_sci exponent exceeds limit")
    significand = int(first_digit + trailing_digits)
    if sign:
        significand = -significand
    unit = _power_of_ten(exponent - (SCI_SIGNIFICANT_DIGITS - 1))
    truncated = significand * unit
    if truncated > 0:
        lower, upper = truncated, truncated + unit
    else:
        lower, upper = truncated - unit, truncated
    return CertifiedInterval(lower, upper, "SCI_FALLBACK")


def certify_interval(
    lo_exact: str,
    hi_exact: str,
    *,
    lo_sci: str | None = None,
    hi_sci: str | None = None,
) -> CertifiedInterval:
    """Apply exact-first, all-or-nothing fallback interval policy."""

    omitted = (lo_exact == OMITTED_SIZE_LITERAL, hi_exact == OMITTED_SIZE_LITERAL)
    if not any(omitted):
        lower = parse_exact_rational(lo_exact)
        upper = parse_exact_rational(hi_exact)
        return CertifiedInterval(lower, upper, "EXACT")

    # A present exact endpoint must still be structurally valid, but both
    # endpoints are reconstructed from _sci to prevent mixed evidence.
    if not omitted[0]:
        parse_exact_rational(lo_exact)
    if not omitted[1]:
        parse_exact_rational(hi_exact)
    if lo_sci is None or hi_sci is None:
        raise ComparisonError("both _sci endpoints are required for fallback")
    lower_enclosure = parse_sci_outward(lo_sci)
    upper_enclosure = parse_sci_outward(hi_sci)
    return CertifiedInterval(
        lower_enclosure.lower,
        upper_enclosure.upper,
        "SCI_FALLBACK",
    )


def _relative_criterion(
    hp_value: Fraction, lower: Fraction, upper: Fraction
) -> MetricDecision:
    """Classify the approved relative branch using exact rational arithmetic."""

    magnitude = min(abs(lower), abs(upper))
    uncertainty = max(hp_value - lower, upper - hp_value)
    if uncertainty <= CRITERION_DELTA * magnitude:
        return MetricDecision("PASS")
    if (
        hp_value < lower
        and lower - hp_value > CRITERION_DELTA * abs(lower)
    ) or (
        hp_value > upper
        and hp_value - upper > CRITERION_DELTA * abs(upper)
    ):
        return MetricDecision("FAIL", "HP_OUTSIDE_RELATIVE_TOLERANCE")
    if upper - lower > 2 * CRITERION_DELTA * magnitude:
        return MetricDecision("NOT_DEMONSTRATED", "LIMITED_BY_REFERENCE")
    return MetricDecision("NOT_DEMONSTRATED", "NUMERIC_NOT_DEMONSTRATED")


def criterion_3a(
    hp_value: Fraction,
    interval: CertifiedInterval,
    *,
    strictly_positive: bool,
    scale: Fraction | None = None,
) -> MetricDecision:
    """Evaluate A.5 criterion 3a with ADD-1 using exact arithmetic."""

    if not isinstance(hp_value, Fraction):
        raise ComparisonError("HP value must be an exact Fraction")
    lower, upper = interval.lower, interval.upper
    if strictly_positive and upper <= 0:
        return MetricDecision("REFERENCE_UNAVAILABLE", "NONPOSITIVE_REFERENCE_INTERVAL")
    if strictly_positive and lower <= 0 < upper:
        return MetricDecision("NOT_DEMONSTRATED", "REFERENCE_INTERVAL_CROSSES_ZERO")
    if not strictly_positive and upper < 0:
        return MetricDecision("REFERENCE_UNAVAILABLE", "NEGATIVE_CHI2_REFERENCE_INTERVAL")
    contains_zero = lower <= 0 <= upper
    if contains_zero:
        if strictly_positive:
            return MetricDecision("NOT_DEMONSTRATED", "LIMITED_BY_REFERENCE")
        if hp_value < lower or hp_value > upper:
            return MetricDecision("FAIL", "HP_OUTSIDE_CERTIFIED_INTERVAL")
        if not isinstance(scale, Fraction) or scale <= 0:
            raise ComparisonError("a positive exact scale is required")
        uncertainty = max(hp_value - lower, upper - hp_value)
        if uncertainty <= CRITERION_DELTA * scale:
            return MetricDecision("PASS")
        return MetricDecision("NOT_DEMONSTRATED", "LIMITED_BY_REFERENCE")
    return _relative_criterion(hp_value, lower, upper)


def parent_predicate(case: ParsedCaseLike) -> str | None:
    """Check the three exact status-only predicates in their frozen order."""

    counts = tuple(case.counts)
    exact_times = tuple(case.exact_times)
    if len(counts) != len(exact_times):
        raise ComparisonError("admitted case has inconsistent series lengths")
    if not all(isinstance(value, int) and not isinstance(value, bool) and value >= 0 for value in counts):
        raise ComparisonError("admitted counts are invalid")
    if not all(isinstance(value, Fraction) for value in exact_times):
        raise ComparisonError("admitted exact times are invalid")
    if len(counts) < 3:
        return "INVALID_DOF"
    if all(value == 0 for value in counts):
        return "NONIDENTIFIABLE_ALL_ZERO"
    if all(value == exact_times[0] for value in exact_times):
        return "NONIDENTIFIABLE_TIME"
    return None


def _outcome(
    status: str,
    exit_code: int,
    rule: str,
    *,
    mode: str | None = None,
    diagnostic: str | None = None,
    cm1: bool = False,
    metric_decisions: Mapping[str, MetricDecision] | None = None,
) -> LaboratoryOutcome:
    frozen = (
        None
        if metric_decisions is None
        else MappingProxyType(dict(metric_decisions))
    )
    return LaboratoryOutcome(
        status, exit_code, rule, mode, diagnostic, cm1, None, frozen
    )


def _trusted_metric(evidence: ComparisonInput, name: str) -> MetricEvidence | None:
    metric = evidence.metrics.get(name)
    if (
        not isinstance(metric, MetricEvidence)
        or not isinstance(metric.interval, CertifiedInterval)
        or metric.trusted is not True
    ):
        return None
    return metric


def _r2_strict_positive_proof(evidence: ComparisonInput) -> bool:
    metric = _trusted_metric(evidence, "chi2_per_dof")
    return bool(
        evidence.r2_status == "OK"
        and evidence.r2_exact_fit_evidence_present
        and (
            evidence.r2_exact_fit_result is False
            or evidence.r2_exact_fit_result is None
        )
        and metric is not None
        and metric.interval is not None
        and metric.interval.lower > 0
    )


def _metric_definitive_fail(evidence: ComparisonInput) -> bool:
    for name in MANDATORY_METRICS:
        metric = _trusted_metric(evidence, name)
        if (
            metric is not None
            and metric.hp_value is not None
            and metric.interval is not None
            and (
                metric.interval.representation != "SCI_FALLBACK"
                or evidence.add1_closed
            )
            and criterion_3a(
                metric.hp_value,
                metric.interval,
                strictly_positive=name in {"lambda", "A"},
                scale=Fraction(1) if name == "chi2_per_dof" else None,
            ).outcome
            == "FAIL"
        ):
            return True
    return False


def _hp_metric_missing(evidence: ComparisonInput) -> bool:
    return any(
        not isinstance(evidence.metrics.get(name), MetricEvidence)
        or not isinstance(evidence.metrics[name].hp_value, Fraction)
        for name in MANDATORY_METRICS
    )


def _reference_metric_missing(evidence: ComparisonInput, name: str) -> bool:
    return _trusted_metric(evidence, name) is None


def _m4_positive_interval_gate(evidence: ComparisonInput) -> MetricDecision:
    """Apply the Human-approved lambda/A sign gate before mismatch rules."""

    intervals = []
    for name in ("lambda", "A"):
        metric = _trusted_metric(evidence, name)
        if metric is not None:
            intervals.append(metric.interval)
    if any(interval.upper <= 0 for interval in intervals):
        return MetricDecision(
            "REFERENCE_UNAVAILABLE", "NONPOSITIVE_REFERENCE_INTERVAL"
        )
    if any(interval.lower <= 0 < interval.upper for interval in intervals):
        return MetricDecision(
            "NOT_DEMONSTRATED", "REFERENCE_INTERVAL_CROSSES_ZERO"
        )
    return MetricDecision("PASS")


def _chi2_reference_gate(evidence: ComparisonInput) -> MetricDecision:
    """Reject a trusted, mathematically impossible negative chi2 interval."""

    metric = _trusted_metric(evidence, "chi2_per_dof")
    if metric is not None and metric.interval.upper < 0:
        return MetricDecision(
            "REFERENCE_UNAVAILABLE", "NEGATIVE_CHI2_REFERENCE_INTERVAL"
        )
    return MetricDecision("PASS")


def _metric_uses_sci_fallback(evidence: ComparisonInput, name: str) -> bool:
    metric = _trusted_metric(evidence, name)
    return bool(
        metric is not None and metric.interval.representation == "SCI_FALLBACK"
    )


def _proof_metric_permitted(evidence: ComparisonInput, name: str) -> bool:
    """Gate only the fallback metric on which the claimed proof depends."""

    return evidence.add1_closed or not _metric_uses_sci_fallback(evidence, name)


def _validate_evidence_types(evidence: ComparisonInput) -> None:
    """Reject ambiguous truthy values and malformed evidence deterministically."""

    if not isinstance(evidence, ComparisonInput):
        raise ComparisonError("comparison evidence has an invalid type")
    strict_bool_fields = (
        "provenance_ok",
        "input_binding_ok",
        "timed_out",
        "hp_child_ok",
        "r2_child_ok",
        "hp_exact_zero_check_complete",
        "hp_zero_evidence_complete",
        "r2_zero_proof_complete",
        "r2_exact_fit_evidence_present",
        "only_ln_a",
        "add1_closed",
        "status_only_accepted",
    )
    for name in strict_bool_fields:
        if type(getattr(evidence, name)) is not bool:
            raise ComparisonError(f"{name} must be a strict boolean")
    for name in ("hp_self_check_passed", "r2_exact_fit_result"):
        value = getattr(evidence, name)
        if value is not None and type(value) is not bool:
            raise ComparisonError(f"{name} must be a strict boolean or null")
    for name in ("admission_failure", "hp_status", "r2_status", "parent_status"):
        value = getattr(evidence, name)
        if value is not None and not isinstance(value, str):
            raise ComparisonError(f"{name} must be a string or null")
    if not isinstance(evidence.metrics, Mapping):
        raise ComparisonError("metrics must be a mapping")
    for name, metric in evidence.metrics.items():
        if not isinstance(name, str) or not isinstance(metric, MetricEvidence):
            raise ComparisonError("metric evidence is malformed")
        if type(metric.trusted) is not bool:
            raise ComparisonError("metric trusted flag must be a strict boolean")


def _numeric_metrics_pass(
    evidence: ComparisonInput, *, zero_chi2: bool
) -> tuple[MetricDecision, Mapping[str, MetricDecision]]:
    decisions: dict[str, MetricDecision] = {}
    for name in MANDATORY_METRICS:
        metric = _trusted_metric(evidence, name)
        if metric is None or metric.hp_value is None or metric.interval is None:
            raise ComparisonError("mandatory metric evidence is incomplete")
        decisions[name] = criterion_3a(
                metric.hp_value,
                metric.interval,
                strictly_positive=name in {"lambda", "A"},
                scale=Fraction(1) if name == "chi2_per_dof" else None,
            )
    if zero_chi2:
        chi2 = _trusted_metric(evidence, "chi2_per_dof")
        assert chi2 is not None and chi2.interval is not None
        if chi2.interval.lower != 0 or chi2.interval.upper != 0:
            return (
                MetricDecision("NOT_DEMONSTRATED", "LIMITED_BY_REFERENCE"),
                MappingProxyType(decisions),
            )
    for decision in decisions.values():
        if decision.outcome == "REFERENCE_UNAVAILABLE":
            return decision, MappingProxyType(decisions)
    for decision in decisions.values():
        if decision.outcome == "FAIL":
            return decision, MappingProxyType(decisions)
    for decision in decisions.values():
        if decision.outcome != "PASS":
            return decision, MappingProxyType(decisions)
    return MetricDecision("PASS"), MappingProxyType(decisions)


def _compare_validated_evidence(evidence: ComparisonInput) -> LaboratoryOutcome:
    """Apply the deterministic first-match table to type-checked evidence."""

    if evidence.admission_failure is not None:
        if evidence.admission_failure not in {
            "INVALID_INPUT",
            "RESOURCE_LIMIT_EXCEEDED",
        }:
            return _outcome(
                "INSTRUMENT_ERROR",
                2,
                "1",
                diagnostic="UNSUPPORTED_ADMISSION_FAILURE",
            )
        return _outcome(evidence.admission_failure, 2, "1")
    if not evidence.provenance_ok or not evidence.input_binding_ok:
        return _outcome("REFERENCE_UNAVAILABLE", 2, "2")
    if evidence.timed_out or evidence.r2_status == "R2_TIMEOUT":
        return _outcome("TIMEOUT", 2, "3")
    if (
        not evidence.hp_child_ok
        or evidence.hp_status is None
        or evidence.hp_status not in HP_KNOWN_STATUSES
    ):
        return _outcome("INSTRUMENT_ERROR", 2, "4")
    if (
        not evidence.r2_child_ok
        or evidence.r2_status is None
        or evidence.r2_status not in R2_KNOWN_STATUSES
    ):
        return _outcome("REFERENCE_UNAVAILABLE", 2, "5")
    hp_status = evidence.hp_status
    r2_status = evidence.r2_status
    if hp_status == "INVALID_INPUT":
        return _outcome("INVALID_INPUT", 2, "6", diagnostic="ADMISSION_DIVERGENCE")
    if r2_status == "INVALID_INPUT":
        return _outcome(
            "REFERENCE_UNAVAILABLE", 2, "7", diagnostic="REFERENCE_ADMISSION_DIVERGENCE"
        )
    if r2_status == "INCONCLUSIVE":
        return _outcome("REFERENCE_UNAVAILABLE", 2, "8")
    if hp_status == "INCONCLUSIVE":
        return _outcome("INSTRUMENT_INCONCLUSIVE", 2, "9")
    if (
        hp_status != r2_status
        and hp_status in SCIENTIFIC_DECISION_STATUSES
        and r2_status in SCIENTIFIC_DECISION_STATUSES
        and (hp_status not in ZERO_FAMILY or r2_status not in ZERO_FAMILY)
    ):
        return _outcome("FAIL", 1, "10")

    if hp_status == "ZERO_UNRESOLVED" or r2_status == "ZERO_UNRESOLVED":
        return _outcome(
            "NOT_DEMONSTRATED",
            1,
            "11",
            diagnostic="ZERO_CLASSIFICATION_INCOMPLETE",
        )

    zero_proof_metric_permitted = _proof_metric_permitted(
        evidence, "chi2_per_dof"
    )
    r2_positive = (
        _r2_strict_positive_proof(evidence) and zero_proof_metric_permitted
    )
    hp_zero_complete = bool(
        evidence.hp_exact_zero_check_complete
        and evidence.hp_zero_evidence_complete
    )
    r2_zero_complete = (
        r2_positive
        if r2_status == "OK"
        else evidence.r2_zero_proof_complete and zero_proof_metric_permitted
    )
    cm1 = bool(
        hp_status == "OK"
        and r2_status == "OK"
        and not evidence.hp_exact_zero_check_complete
        and r2_positive
    )
    zero_gate = (hp_zero_complete and r2_zero_complete) or cm1

    if (
        hp_status in ZERO_FAMILY
        and r2_status in ZERO_FAMILY
        and not zero_gate
    ):
        return _outcome(
            "NOT_DEMONSTRATED",
            1,
            "11",
            diagnostic="ZERO_CLASSIFICATION_INCOMPLETE",
        )
    if hp_status in ZERO_FAMILY and r2_status in ZERO_FAMILY and hp_status != r2_status:
        return _outcome("FAIL", 1, "12", cm1=cm1)
    if evidence.hp_self_check_passed is not True:
        return _outcome("INSTRUMENT_ERROR", 2, "13", cm1=cm1)
    if hp_status == r2_status == "OUT_OF_DECAY_DOMAIN":
        return _outcome("NOT_DEMONSTRATED", 1, "14")
    if hp_status == r2_status and hp_status in (
        STATUS_ONLY_CANDIDATES - STATUS_ONLY_ALLOWLIST_1_0
    ):
        return _outcome("NOT_DEMONSTRATED", 1, "15")
    if hp_status == r2_status and hp_status in STATUS_ONLY_ALLOWLIST_1_0:
        if evidence.parent_status != hp_status:
            return _outcome(
                "INSTRUMENT_ERROR",
                2,
                "16a",
                diagnostic="PARENT_PREDICATE_DIVERGENCE",
            )
        if not evidence.status_only_accepted:
            return _outcome(
                "NOT_DEMONSTRATED",
                1,
                "16b-GATE",
                mode="STATUS_ONLY",
                diagnostic="STATUS_ONLY_NOT_ACCEPTED",
            )
        return _outcome("VERIFIED", 0, "16b", mode="STATUS_ONLY")

    if hp_status == r2_status == "ZERO_CHI2":
        if _hp_metric_missing(evidence):
            return _outcome("INSTRUMENT_ERROR", 2, "17")
        m4 = _m4_positive_interval_gate(evidence)
        # Implementation-only sublabels preserve the normative position of
        # M-4; they do not add rules to the frozen first-match table.
        if m4.outcome == "REFERENCE_UNAVAILABLE":
            return _outcome(
                "REFERENCE_UNAVAILABLE", 2, "17-M4", diagnostic=m4.diagnostic
            )
        if m4.outcome == "NOT_DEMONSTRATED":
            return _outcome(
                "NOT_DEMONSTRATED", 1, "17-M4", diagnostic=m4.diagnostic
            )
        chi2_gate = _chi2_reference_gate(evidence)
        if chi2_gate.outcome == "REFERENCE_UNAVAILABLE":
            return _outcome(
                "REFERENCE_UNAVAILABLE",
                2,
                "17-M2",
                diagnostic=chi2_gate.diagnostic,
            )
        if _metric_definitive_fail(evidence):
            return _outcome("FAIL", 1, "18")
        if any(_reference_metric_missing(evidence, name) for name in ("lambda", "chi2_per_dof")):
            return _outcome("REFERENCE_UNAVAILABLE", 2, "19")
        if evidence.only_ln_a and _reference_metric_missing(evidence, "A"):
            return _outcome("NOT_DEMONSTRATED", 1, "20")
        if _reference_metric_missing(evidence, "A"):
            return _outcome("REFERENCE_UNAVAILABLE", 2, "21")
        decision, metric_decisions = _numeric_metrics_pass(
            evidence, zero_chi2=True
        )
        if decision.outcome != "PASS":
            diagnostic = decision.diagnostic
            if (
                not evidence.add1_closed
                and decision.outcome == "FAIL"
                and any(
                    _metric_uses_sci_fallback(evidence, name)
                    for name in MANDATORY_METRICS
                )
            ):
                diagnostic = "FALLBACK_MISMATCH_ADD1_NOT_CLOSED"
            return _outcome(
                "NOT_DEMONSTRATED", 1, "22", diagnostic=diagnostic,
                metric_decisions=metric_decisions,
            )
        if not evidence.add1_closed:
            return _outcome(
                "NOT_DEMONSTRATED", 1, "11", diagnostic="ADD1_NOT_CLOSED",
                metric_decisions=metric_decisions,
            )
        return _outcome(
            "VERIFIED", 0, "23", mode="NUMERIC",
            metric_decisions=metric_decisions,
        )

    if hp_status == r2_status == "OK":
        if _hp_metric_missing(evidence):
            return _outcome("INSTRUMENT_ERROR", 2, "24", cm1=cm1)
        m4 = _m4_positive_interval_gate(evidence)
        # See the implementation-only sublabel note in the ZERO_CHI2 branch.
        if m4.outcome == "REFERENCE_UNAVAILABLE":
            return _outcome(
                "REFERENCE_UNAVAILABLE",
                2,
                "24-M4",
                diagnostic=m4.diagnostic,
                cm1=cm1,
            )
        if m4.outcome == "NOT_DEMONSTRATED":
            return _outcome(
                "NOT_DEMONSTRATED",
                1,
                "24-M4",
                diagnostic=m4.diagnostic,
                cm1=cm1,
            )
        chi2_gate = _chi2_reference_gate(evidence)
        if chi2_gate.outcome == "REFERENCE_UNAVAILABLE":
            return _outcome(
                "REFERENCE_UNAVAILABLE",
                2,
                "24-M2",
                diagnostic=chi2_gate.diagnostic,
                cm1=cm1,
            )
        if _metric_definitive_fail(evidence):
            return _outcome("FAIL", 1, "25", cm1=cm1)
        if any(_reference_metric_missing(evidence, name) for name in ("lambda", "chi2_per_dof")):
            return _outcome("REFERENCE_UNAVAILABLE", 2, "26", cm1=cm1)
        if evidence.only_ln_a and _reference_metric_missing(evidence, "A"):
            return _outcome("NOT_DEMONSTRATED", 1, "27", cm1=cm1)
        if _reference_metric_missing(evidence, "A"):
            return _outcome("REFERENCE_UNAVAILABLE", 2, "28", cm1=cm1)
        decision, metric_decisions = _numeric_metrics_pass(
            evidence, zero_chi2=False
        )
        if decision.outcome != "PASS":
            diagnostic = decision.diagnostic
            if (
                not evidence.add1_closed
                and decision.outcome == "FAIL"
                and any(
                    _metric_uses_sci_fallback(evidence, name)
                    for name in MANDATORY_METRICS
                )
            ):
                diagnostic = "FALLBACK_MISMATCH_ADD1_NOT_CLOSED"
            return _outcome(
                "NOT_DEMONSTRATED",
                1,
                "29",
                diagnostic=diagnostic,
                cm1=cm1,
                metric_decisions=metric_decisions,
            )
        if not evidence.add1_closed:
            return _outcome(
                "NOT_DEMONSTRATED",
                1,
                "11",
                diagnostic="ADD1_NOT_CLOSED",
                cm1=cm1,
                metric_decisions=metric_decisions,
            )
        return _outcome(
            "VERIFIED", 0, "30", mode="NUMERIC", cm1=cm1,
            metric_decisions=metric_decisions,
        )

    return _outcome(
        "REFERENCE_UNAVAILABLE",
        2,
        "31",
        diagnostic="UNMAPPED_STATUS_COMBINATION",
        cm1=cm1,
    )


def compare_evidence(evidence: ComparisonInput) -> LaboratoryOutcome:
    """Validate evidence and preserve the original HP zero-check diagnostic."""

    try:
        _validate_evidence_types(evidence)
    except ComparisonError as exc:
        original_zero_flag = (
            evidence.hp_exact_zero_check_complete
            if isinstance(evidence, ComparisonInput)
            and type(evidence.hp_exact_zero_check_complete) is bool
            else None
        )
        return replace(
            _outcome(
                "INSTRUMENT_ERROR",
                2,
                "4",
                diagnostic=f"MALFORMED_COMPARISON_EVIDENCE: {exc}",
            ),
            hp_exact_zero_check_complete=original_zero_flag,
        )
    result = _compare_validated_evidence(evidence)
    return replace(
        result,
        hp_exact_zero_check_complete=evidence.hp_exact_zero_check_complete,
    )


__all__ = [
    "CertifiedInterval",
    "ComparisonError",
    "ComparisonInput",
    "CRITERION_DELTA",
    "LaboratoryOutcome",
    "MAX_EXACT_COMPONENT_BITS",
    "MAX_EXACT_TOKEN_CHARS",
    "MAX_SCI_EXPONENT_ABS",
    "MAX_SCI_TOKEN_CHARS",
    "MetricDecision",
    "MetricEvidence",
    "OMITTED_SIZE_LITERAL",
    "R2_INTERVAL_EXPORT_DIGITS",
    "SCI_SIGNIFICANT_DIGITS",
    "STATUS_ONLY_ALLOWLIST_1_0",
    "certify_interval",
    "compare_evidence",
    "criterion_3a",
    "parent_predicate",
    "parse_exact_rational",
    "parse_sci_outward",
]
