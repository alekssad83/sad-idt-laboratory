from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

import pytest

from idt_lab.comparison import (
    _relative_criterion,
    CertifiedInterval,
    ComparisonError,
    ComparisonInput,
    MAX_EXACT_COMPONENT_BITS,
    MAX_EXACT_TOKEN_CHARS,
    MAX_SCI_EXPONENT_ABS,
    MAX_SCI_TOKEN_CHARS,
    MetricEvidence,
    OMITTED_SIZE_LITERAL,
    R2_INTERVAL_EXPORT_DIGITS,
    SCI_SIGNIFICANT_DIGITS,
    certify_interval,
    compare_evidence,
    criterion_3a,
    parent_predicate,
    parse_exact_rational,
    parse_sci_outward,
)


def _point(value: int | Fraction) -> CertifiedInterval:
    exact = Fraction(value)
    return CertifiedInterval(exact, exact, "EXACT")


def _metrics(
    *,
    lambda_hp: Fraction = Fraction(2),
    lambda_interval: CertifiedInterval | None = None,
    a_hp: Fraction = Fraction(3),
    a_interval: CertifiedInterval | None = None,
    chi2_hp: Fraction = Fraction(1),
    chi2_interval: CertifiedInterval | None = None,
) -> dict[str, MetricEvidence]:
    return {
        "lambda": MetricEvidence(lambda_hp, lambda_interval or _point(2)),
        "A": MetricEvidence(a_hp, a_interval or _point(3)),
        "chi2_per_dof": MetricEvidence(
            chi2_hp, chi2_interval or _point(1)
        ),
    }


def _ok(**changes: object) -> ComparisonInput:
    values: dict[str, object] = {
        "hp_status": "OK",
        "r2_status": "OK",
        "hp_self_check_passed": True,
        "hp_exact_zero_check_complete": True,
        "hp_zero_evidence_complete": True,
        "r2_exact_fit_evidence_present": True,
        "r2_exact_fit_result": False,
        "add1_closed": True,
        "metrics": _metrics(),
    }
    values.update(changes)
    return ComparisonInput(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("token", "expected"),
    [("0/1", Fraction(0)), ("1/2", Fraction(1, 2)), ("-7/3", Fraction(-7, 3))],
)
def test_exact_rational_valid(token: str, expected: Fraction) -> None:
    assert parse_exact_rational(token) == expected


@pytest.mark.parametrize(
    "token",
    [
        "-0/1",
        "0/2",
        "2/4",
        "+1/2",
        "01/2",
        "1/02",
        "1/0",
        "1/-2",
        "1.0/2",
        " 1/2",
        "1/2\n",
        "é/1",
    ],
)
def test_exact_rational_rejects_noncanonical_tokens(token: str) -> None:
    with pytest.raises(ComparisonError):
        parse_exact_rational(token)


def test_exact_component_bit_boundaries() -> None:
    admitted = str(1 << (MAX_EXACT_COMPONENT_BITS - 1)) + "/1"
    rejected = str(1 << MAX_EXACT_COMPONENT_BITS) + "/1"
    assert parse_exact_rational(admitted).numerator.bit_length() == 4096
    with pytest.raises(ComparisonError, match="bit limit"):
        parse_exact_rational(rejected)


def test_exact_token_length_limit_precedes_integer_conversion() -> None:
    token = "1" * (MAX_EXACT_TOKEN_CHARS + 1) + "/1"
    with pytest.raises(ComparisonError, match="token limit"):
        parse_exact_rational(token)


def test_numeric_policy_constants_are_separate() -> None:
    assert SCI_SIGNIFICANT_DIGITS == 50
    assert R2_INTERVAL_EXPORT_DIGITS == 50
    assert MAX_SCI_EXPONENT_ABS == 1234
    assert MAX_SCI_TOKEN_CHARS == 58


def test_sci_zero_has_one_exact_form() -> None:
    assert parse_sci_outward("0") == CertifiedInterval(
        Fraction(0), Fraction(0), "SCI_FALLBACK"
    )
    for token in ("-0", "0.0", "0e0"):
        with pytest.raises(ComparisonError):
            parse_sci_outward(token)


def test_sci_positive_and_negative_are_outward() -> None:
    positive = "1." + "0" * 49 + "e0"
    negative = "-1." + "0" * 49 + "e0"
    unit = Fraction(1, 10**49)
    assert parse_sci_outward(positive) == CertifiedInterval(
        Fraction(1), Fraction(1) + unit, "SCI_FALLBACK"
    )
    assert parse_sci_outward(negative) == CertifiedInterval(
        -Fraction(1) - unit, -Fraction(1), "SCI_FALLBACK"
    )


def test_sci_maximum_length_and_exponent_are_admitted() -> None:
    token = "-1." + "0" * 49 + "e-1234"
    assert len(token) == MAX_SCI_TOKEN_CHARS
    interval = parse_sci_outward(token)
    assert interval.lower < interval.upper < 0


@pytest.mark.parametrize("exponent", ["1", "42", "1234"])
def test_sci_positive_exponents_are_admitted(exponent: str) -> None:
    token = "1." + "0" * 49 + "e" + exponent
    interval = parse_sci_outward(token)
    assert interval.lower == 10 ** int(exponent)
    assert interval.upper > interval.lower


@pytest.mark.parametrize(
    "token",
    [
        "1." + "0" * 48 + "e0",
        "1." + "0" * 50 + "e0",
        "+1." + "0" * 49 + "e0",
        "1." + "0" * 49 + "E0",
        "1." + "0" * 49 + "e+1",
        "1." + "0" * 49 + "e-0",
        "1." + "0" * 49 + "e00",
        "1." + "0" * 49 + "e1235",
        "1." + "0" * 49 + "e-1235",
        "NaN",
        "Infinity",
    ],
)
def test_sci_rejects_malformed_or_out_of_range(token: str) -> None:
    with pytest.raises(ComparisonError):
        parse_sci_outward(token)


def test_exact_first_ignores_unused_sci() -> None:
    interval = certify_interval("1/2", "3/2", lo_sci="bad", hi_sci="bad")
    assert interval == CertifiedInterval(Fraction(1, 2), Fraction(3, 2), "EXACT")


def test_fallback_reconstructs_both_endpoints_when_one_is_omitted() -> None:
    lo_sci = "1." + "0" * 49 + "e0"
    hi_sci = "2." + "0" * 49 + "e0"
    interval = certify_interval(
        OMITTED_SIZE_LITERAL,
        "2/1",
        lo_sci=lo_sci,
        hi_sci=hi_sci,
    )
    assert interval.representation == "SCI_FALLBACK"
    assert interval.lower == 1
    assert interval.upper == Fraction(2) + Fraction(1, 10**49)


def test_fallback_fails_closed_without_both_sci_endpoints() -> None:
    with pytest.raises(ComparisonError, match="both _sci"):
        certify_interval(OMITTED_SIZE_LITERAL, OMITTED_SIZE_LITERAL, lo_sci="0")


def test_interval_order_is_checked() -> None:
    with pytest.raises(ComparisonError, match="lower"):
        certify_interval("2/1", "1/1")


def test_criterion_3a_exact_point_passes() -> None:
    assert criterion_3a(Fraction(2), _point(2), strictly_positive=True).outcome == "PASS"


def test_criterion_3a_outside_interval_fails_before_width() -> None:
    interval = CertifiedInterval(Fraction(1), Fraction(2), "EXACT")
    decision = criterion_3a(Fraction(3), interval, strictly_positive=True)
    assert decision.outcome == "FAIL"


def test_criterion_3a_positive_interval_containing_zero_is_limited() -> None:
    interval = CertifiedInterval(Fraction(-1, 10**40), Fraction(1), "EXACT")
    decision = criterion_3a(Fraction(1, 2), interval, strictly_positive=True)
    assert decision.outcome == "NOT_DEMONSTRATED"
    assert decision.diagnostic == "REFERENCE_INTERVAL_CROSSES_ZERO"


def test_criterion_3a_zero_branch_uses_scale_one() -> None:
    narrow = CertifiedInterval(-Fraction(1, 10**31), Fraction(1, 10**31), "EXACT")
    wide = CertifiedInterval(-Fraction(1, 10**29), Fraction(1, 10**29), "EXACT")
    assert criterion_3a(Fraction(0), narrow, strictly_positive=False, scale=Fraction(1)).outcome == "PASS"
    assert criterion_3a(Fraction(0), wide, strictly_positive=False, scale=Fraction(1)).outcome == "NOT_DEMONSTRATED"


def test_criterion_3a_width_precondition_does_not_replace_actual_h() -> None:
    delta = Fraction(1, 10**30)
    interval = CertifiedInterval(Fraction(1), Fraction(1) + 2 * delta, "EXACT")
    midpoint = Fraction(1) + delta
    assert criterion_3a(midpoint, interval, strictly_positive=True).outcome == "PASS"
    assert criterion_3a(Fraction(1), interval, strictly_positive=True).outcome == "NOT_DEMONSTRATED"


def test_relative_d2_and_signed_mirror_are_not_demonstrated() -> None:
    delta = Fraction(1, 10**30)
    positive_a = Fraction(1)
    positive_b = positive_a + 2 * delta
    positive_h = positive_b + delta + delta**2
    positive = _relative_criterion(positive_h, positive_a, positive_b)

    negative_a = -positive_b
    negative_b = -positive_a
    negative_h = negative_a - delta - delta**2
    negative = _relative_criterion(negative_h, negative_a, negative_b)

    assert (positive.outcome, positive.diagnostic) == (
        "NOT_DEMONSTRATED",
        "NUMERIC_NOT_DEMONSTRATED",
    )
    assert (negative.outcome, negative.diagnostic) == (
        "NOT_DEMONSTRATED",
        "NUMERIC_NOT_DEMONSTRATED",
    )


def test_relative_exact_pass_and_fail_thresholds() -> None:
    delta = Fraction(1, 10**30)
    point = Fraction(1)
    assert _relative_criterion(point + delta, point, point).outcome == "PASS"
    assert _relative_criterion(point - delta, point, point).outcome == "PASS"

    lower = Fraction(1)
    upper = lower + 2 * delta
    at_upper_fail_threshold = upper + delta * abs(upper)
    at_lower_fail_threshold = lower - delta * abs(lower)
    assert (
        _relative_criterion(at_upper_fail_threshold, lower, upper).outcome
        == "NOT_DEMONSTRATED"
    )
    assert (
        _relative_criterion(at_lower_fail_threshold, lower, upper).outcome
        == "NOT_DEMONSTRATED"
    )
    assert (
        _relative_criterion(
            at_upper_fail_threshold + delta**3, lower, upper
        ).outcome
        == "FAIL"
    )
    assert (
        _relative_criterion(
            at_lower_fail_threshold - delta**3, lower, upper
        ).outcome
        == "FAIL"
    )


def test_relative_width_boundary_scaling_reflection_and_tiny_values() -> None:
    delta = Fraction(1, 10**30)
    epsilon = delta**2
    narrow_upper = Fraction(1) + 2 * delta - epsilon
    wide_upper = Fraction(1) + 2 * delta + epsilon
    narrow_midpoint = (Fraction(1) + narrow_upper) / 2
    wide_midpoint = (Fraction(1) + wide_upper) / 2
    assert (
        _relative_criterion(narrow_midpoint, Fraction(1), narrow_upper).outcome
        == "PASS"
    )
    wide = _relative_criterion(wide_midpoint, Fraction(1), wide_upper)
    assert (wide.outcome, wide.diagnostic) == (
        "NOT_DEMONSTRATED",
        "LIMITED_BY_REFERENCE",
    )

    scale = Fraction(1, 10**1000)
    lower = scale
    upper = scale * (1 + 2 * delta)
    midpoint = (lower + upper) / 2
    assert _relative_criterion(midpoint, lower, upper).outcome == "PASS"
    assert _relative_criterion(-midpoint, -upper, -lower).outcome == "PASS"


@pytest.mark.parametrize("base", [Fraction(1), Fraction(2), Fraction(3)])
@pytest.mark.parametrize("direction", [-1, 1])
def test_relative_scale_appropriate_1e_minus_25_perturbations_fail(
    base: Fraction, direction: int
) -> None:
    perturbation = base * Fraction(1, 10**25)
    hp_value = base + direction * perturbation
    assert _relative_criterion(hp_value, base, base).outcome == "FAIL"


def test_historical_ta_p1_metrics_pass_but_add1_keeps_rule11() -> None:
    intervals = {
        "lambda": CertifiedInterval(
            Fraction(
                "935302469050113770741858315464717737142607865097347827775951934017146217213100781935067171062210697155475735680072475590312789889633880286044215295/3196670515523576044934755563308202297086564498088930458479776726656380660551439995003193449537015778467662777468320381844938727095591204153641140224"
            ),
            Fraction(
                "935302469050113770741858315464717737142607865097347827775951938564334931525683312254233598241267679324884615614081450654155603775282207093031053313/3196670515523576044934755563308202297086564498088930458479776726656380660551439995003193449537015778467662777468320381844938727095591204153641140224"
            ),
            "EXACT",
        ),
        "A": CertifiedInterval(
            Fraction(
                "27494693693474019732832394521277103392651358405652647046052602284893501842608574741979794637315823/266998379490113760299377713271194014325338065294581596243380200977777465722580068752870260867072"
            ),
            Fraction(
                "879830198191168631450636624680867308564843468980884705473683274546920960165233349139155603081224923/8543948143683640329580086824678208458410818089426611079788166431288878903122562200091848347746304"
            ),
            "EXACT",
        ),
        "chi2_per_dof": CertifiedInterval(
            Fraction(
                "4448494019091479349060531728388880555201848296958629661317803224278504591755803370282969622517949/17087896287367280659160173649356416916821636178853222159576332862577757806245124400183696695492608"
            ),
            Fraction(
                "4448494019091479349060531728388880555201848296958629661317803973870825326804760960093576318244527/17087896287367280659160173649356416916821636178853222159576332862577757806245124400183696695492608"
            ),
            "EXACT",
        ),
    }
    hp_values = {
        "lambda": Fraction("0.29258644721378878670833273256087775733194463003416"),
        "A": Fraction("102.97700587539361862145281443907640997736788782113"),
        "chi2_per_dof": Fraction(
            "0.26033011578962804437192408447836196414242200250690"
        ),
    }
    for name in ("lambda", "A", "chi2_per_dof"):
        assert (
            criterion_3a(
                hp_values[name],
                intervals[name],
                strictly_positive=name in {"lambda", "A"},
                scale=Fraction(1) if name == "chi2_per_dof" else None,
            ).outcome
            == "PASS"
        )

    metrics = {
        name: MetricEvidence(hp_values[name], intervals[name])
        for name in ("lambda", "A", "chi2_per_dof")
    }
    outcome = compare_evidence(_ok(metrics=metrics, add1_closed=False))
    assert (outcome.status, outcome.exit_code, outcome.rule) == (
        "NOT_DEMONSTRATED",
        1,
        "11",
    )
    assert outcome.diagnostic == "ADD1_NOT_CLOSED"


@dataclass(frozen=True)
class _Case:
    counts: tuple[int, ...]
    exact_times: tuple[Fraction, ...]


@pytest.mark.parametrize("size", [0, 1, 2])
def test_parent_invalid_dof_has_first_priority(size: int) -> None:
    case = _Case((0,) * size, (Fraction(0),) * size)
    assert parent_predicate(case) == "INVALID_DOF"


def test_parent_predicate_intersection_priority() -> None:
    all_zero_equal_time = _Case((0, 0, 0), (Fraction(1),) * 3)
    nonzero_equal_time = _Case((1, 2, 3), (Fraction(1),) * 3)
    ordinary = _Case((1, 0, 2), (Fraction(0), Fraction(1), Fraction(2)))
    assert parent_predicate(all_zero_equal_time) == "NONIDENTIFIABLE_ALL_ZERO"
    assert parent_predicate(nonzero_equal_time) == "NONIDENTIFIABLE_TIME"
    assert parent_predicate(ordinary) is None


def test_rule16b_requires_parent_hp_r2_triple_match() -> None:
    result = compare_evidence(
        ComparisonInput(
            hp_status="NONIDENTIFIABLE_ALL_ZERO",
            r2_status="NONIDENTIFIABLE_ALL_ZERO",
            parent_status="NONIDENTIFIABLE_ALL_ZERO",
            hp_self_check_passed=True,
            status_only_accepted=True,
        )
    )
    assert (result.status, result.exit_code, result.rule, result.mode) == (
        "VERIFIED",
        0,
        "16b",
        "STATUS_ONLY",
    )


def test_rule16a_parent_divergence_is_controlled_error() -> None:
    result = compare_evidence(
        ComparisonInput(
            hp_status="INVALID_DOF",
            r2_status="INVALID_DOF",
            parent_status=None,
            hp_self_check_passed=True,
        )
    )
    assert result.rule == "16a"
    assert result.status == "INSTRUMENT_ERROR"
    assert result.diagnostic == "PARENT_PREDICATE_DIVERGENCE"


def test_parent_status_only_negative_cross_product() -> None:
    allowlist = (
        "INVALID_DOF",
        "NONIDENTIFIABLE_ALL_ZERO",
        "NONIDENTIFIABLE_TIME",
    )
    for scientific_status in allowlist:
        for parent_status in (None, *allowlist, "NO_FINITE_MLE"):
            result = compare_evidence(
                ComparisonInput(
                    hp_status=scientific_status,
                    r2_status=scientific_status,
                    parent_status=parent_status,
                    hp_self_check_passed=True,
                    status_only_accepted=True,
                )
            )
            expected = (
                ("VERIFIED", 0, "16b")
                if parent_status == scientific_status
                else ("INSTRUMENT_ERROR", 2, "16a")
            )
            assert (result.status, result.exit_code, result.rule) == expected

    for hp_status in allowlist:
        for r2_status in allowlist:
            if hp_status == r2_status:
                continue
            result = compare_evidence(
                ComparisonInput(
                    hp_status=hp_status,
                    r2_status=r2_status,
                    parent_status=hp_status,
                    hp_self_check_passed=True,
                    status_only_accepted=True,
                )
            )
            assert (result.status, result.exit_code, result.rule) == (
                "FAIL",
                1,
                "10",
            )


@pytest.mark.parametrize(
    "scientific_status",
    ["INVALID_DOF", "NONIDENTIFIABLE_ALL_ZERO", "NONIDENTIFIABLE_TIME"],
)
def test_rule16b_requires_separate_human_acceptance(
    scientific_status: str,
) -> None:
    blocked = compare_evidence(
        ComparisonInput(
            hp_status=scientific_status,
            r2_status=scientific_status,
            parent_status=scientific_status,
            hp_self_check_passed=True,
            status_only_accepted=False,
        )
    )
    assert (blocked.status, blocked.exit_code, blocked.rule) == (
        "NOT_DEMONSTRATED",
        1,
        "16b-GATE",
    )
    assert blocked.diagnostic == "STATUS_ONLY_NOT_ACCEPTED"


def test_no_finite_mle_is_not_status_only_verified() -> None:
    result = compare_evidence(
        ComparisonInput(
            hp_status="NO_FINITE_MLE",
            r2_status="NO_FINITE_MLE",
            parent_status="NO_FINITE_MLE",
            hp_self_check_passed=True,
        )
    )
    assert (result.status, result.exit_code, result.rule) == (
        "NOT_DEMONSTRATED",
        1,
        "15",
    )


def test_status_mismatch_precedes_self_check() -> None:
    result = compare_evidence(
        ComparisonInput(
            hp_status="INVALID_DOF",
            r2_status="NONIDENTIFIABLE_TIME",
            hp_self_check_passed=False,
        )
    )
    assert (result.status, result.rule) == ("FAIL", "10")


def test_first_match_security_priority() -> None:
    admission = compare_evidence(
        ComparisonInput(
            admission_failure="RESOURCE_LIMIT_EXCEEDED",
            provenance_ok=False,
            timed_out=True,
        )
    )
    provenance = compare_evidence(
        ComparisonInput(provenance_ok=False, timed_out=True)
    )
    timeout = compare_evidence(
        ComparisonInput(timed_out=True, hp_child_ok=False)
    )
    hp_failure = compare_evidence(
        ComparisonInput(hp_child_ok=False, r2_child_ok=False)
    )
    assert (admission.rule, admission.status, admission.exit_code) == (
        "1",
        "RESOURCE_LIMIT_EXCEEDED",
        2,
    )
    assert (provenance.rule, provenance.status, provenance.exit_code) == (
        "2",
        "REFERENCE_UNAVAILABLE",
        2,
    )
    assert (timeout.rule, timeout.status, timeout.exit_code) == (
        "3",
        "TIMEOUT",
        2,
    )
    assert (hp_failure.rule, hp_failure.status, hp_failure.exit_code) == (
        "4",
        "INSTRUMENT_ERROR",
        2,
    )


def test_cm1_positive_path_preserves_hp_zero_evidence() -> None:
    evidence = _ok(
        hp_exact_zero_check_complete=False,
        hp_zero_evidence_complete=False,
    )
    result = compare_evidence(evidence)
    assert result.status == "VERIFIED"
    assert result.rule == "30"
    assert result.cm1_ok_ok_path is True
    assert evidence.hp_exact_zero_check_complete is False


def test_cm1_nonpositive_or_incomplete_proof_cannot_verify() -> None:
    evidence = _ok(
        hp_exact_zero_check_complete=False,
        hp_zero_evidence_complete=False,
        r2_exact_fit_evidence_present=False,
    )
    result = compare_evidence(evidence)
    assert (result.status, result.rule) == ("NOT_DEMONSTRATED", "11")
    assert result.cm1_ok_ok_path is False


def test_cm1_does_not_hide_trusted_metric_mismatch() -> None:
    evidence = _ok(
        hp_exact_zero_check_complete=False,
        hp_zero_evidence_complete=False,
        metrics=_metrics(a_hp=Fraction(4), a_interval=_point(3)),
    )
    result = compare_evidence(evidence)
    assert (result.status, result.rule) == ("FAIL", "25")
    assert result.cm1_ok_ok_path is True


def test_incomplete_zero_evidence_precedes_zero_family_mismatch() -> None:
    result = compare_evidence(
        ComparisonInput(
            hp_status="ZERO_CHI2",
            r2_status="OK",
            hp_self_check_passed=True,
        )
    )
    assert (result.status, result.rule) == ("NOT_DEMONSTRATED", "11")


def test_completed_zero_family_mismatch_fails() -> None:
    result = compare_evidence(
        ComparisonInput(
            hp_status="ZERO_CHI2",
            r2_status="OK",
            hp_self_check_passed=True,
            hp_exact_zero_check_complete=True,
            hp_zero_evidence_complete=True,
            r2_exact_fit_evidence_present=True,
            r2_exact_fit_result=False,
            metrics=_metrics(),
        )
    )
    assert (result.status, result.rule) == ("FAIL", "12")


def test_metric_mismatch_precedes_missing_a_reference() -> None:
    metrics = _metrics(lambda_hp=Fraction(9), lambda_interval=_point(2))
    metrics["A"] = MetricEvidence(Fraction(3), None)
    result = compare_evidence(_ok(metrics=metrics, only_ln_a=True))
    assert (result.status, result.rule) == ("FAIL", "25")


def test_missing_reference_is_fail_closed() -> None:
    metrics = _metrics()
    metrics["lambda"] = MetricEvidence(Fraction(2), None)
    result = compare_evidence(_ok(metrics=metrics))
    assert (result.status, result.exit_code, result.rule) == (
        "REFERENCE_UNAVAILABLE",
        2,
        "26",
    )


def test_limited_reference_never_verifies() -> None:
    interval = CertifiedInterval(Fraction(1), Fraction(2), "EXACT")
    result = compare_evidence(
        _ok(metrics=_metrics(lambda_hp=Fraction(3, 2), lambda_interval=interval))
    )
    assert (result.status, result.rule) == ("NOT_DEMONSTRATED", "29")


def test_no_untrusted_or_malformed_path_produces_verified() -> None:
    cases = [
        _ok(provenance_ok=False),
        _ok(input_binding_ok=False),
        _ok(hp_child_ok=False),
        _ok(r2_child_ok=False),
        _ok(hp_self_check_passed=False),
        _ok(metrics={}),
    ]
    assert all(compare_evidence(case).status != "VERIFIED" for case in cases)


def _zero_chi2(**changes: object) -> ComparisonInput:
    values: dict[str, object] = {
        "hp_status": "ZERO_CHI2",
        "r2_status": "ZERO_CHI2",
        "hp_self_check_passed": True,
        "hp_exact_zero_check_complete": True,
        "hp_zero_evidence_complete": True,
        "r2_zero_proof_complete": True,
        "add1_closed": True,
        "metrics": _metrics(chi2_hp=Fraction(0), chi2_interval=_point(0)),
    }
    values.update(changes)
    return ComparisonInput(**values)  # type: ignore[arg-type]


def test_m1_sci_fallback_requires_independent_add1_closure() -> None:
    unit = Fraction(1, 10**49)
    fallback = CertifiedInterval(Fraction(1), Fraction(1) + unit, "SCI_FALLBACK")
    metrics = _metrics(lambda_hp=Fraction(1), lambda_interval=fallback)
    blocked = compare_evidence(_ok(metrics=metrics, add1_closed=False))
    admitted = compare_evidence(_ok(metrics=metrics, add1_closed=True))
    assert (blocked.status, blocked.rule, blocked.diagnostic) == (
        "NOT_DEMONSTRATED",
        "11",
        "ADD1_NOT_CLOSED",
    )
    assert (admitted.status, admitted.rule) == ("VERIFIED", "30")


@pytest.mark.parametrize(
    ("factory", "verified_rule"), [(_ok, "30"), (_zero_chi2, "23")]
)
def test_add1_blocks_exact_numeric_verified(
    factory: object, verified_rule: str
) -> None:
    blocked = compare_evidence(factory(add1_closed=False))  # type: ignore[operator]
    admitted = compare_evidence(factory(add1_closed=True))  # type: ignore[operator]
    assert (blocked.status, blocked.exit_code, blocked.rule) == (
        "NOT_DEMONSTRATED",
        1,
        "11",
    )
    assert blocked.diagnostic == "ADD1_NOT_CLOSED"
    assert (admitted.status, admitted.exit_code, admitted.rule) == (
        "VERIFIED",
        0,
        verified_rule,
    )


@pytest.mark.parametrize("exact_fit_result", [False, None])
def test_fallback_cannot_open_cm1_before_add1(
    exact_fit_result: bool | None,
) -> None:
    chi_fallback = CertifiedInterval(
        Fraction(1), Fraction(1) + Fraction(1, 10**49), "SCI_FALLBACK"
    )
    metrics = _metrics(chi2_hp=Fraction(1), chi2_interval=chi_fallback)
    blocked = compare_evidence(
        _ok(
            hp_exact_zero_check_complete=False,
            hp_zero_evidence_complete=False,
            r2_exact_fit_result=exact_fit_result,
            add1_closed=False,
            metrics=metrics,
        )
    )
    admitted = compare_evidence(
        _ok(
            hp_exact_zero_check_complete=False,
            hp_zero_evidence_complete=False,
            r2_exact_fit_result=exact_fit_result,
            add1_closed=True,
            metrics=metrics,
        )
    )
    assert (blocked.status, blocked.rule, blocked.cm1_ok_ok_path) == (
        "NOT_DEMONSTRATED",
        "11",
        False,
    )
    assert (admitted.status, admitted.rule, admitted.cm1_ok_ok_path) == (
        "VERIFIED",
        "30",
        True,
    )


def test_fallback_cannot_open_zero_completeness_before_add1() -> None:
    fallback = CertifiedInterval(Fraction(0), Fraction(0), "SCI_FALLBACK")
    metrics = _metrics(
        lambda_hp=Fraction(2),
        chi2_hp=Fraction(0),
        chi2_interval=fallback,
    )
    result = compare_evidence(_zero_chi2(metrics=metrics, add1_closed=False))
    assert (result.status, result.rule, result.diagnostic) == (
        "NOT_DEMONSTRATED",
        "11",
        "ZERO_CLASSIFICATION_INCOMPLETE",
    )


@pytest.mark.parametrize("add1_closed", [False, True])
def test_chi2_fallback_has_no_special_rule11_bypass(
    add1_closed: bool,
) -> None:
    chi_fallback = CertifiedInterval(
        Fraction(1), Fraction(1) + Fraction(1, 10**49), "SCI_FALLBACK"
    )
    metrics = _metrics(
        lambda_hp=Fraction(9),
        lambda_interval=_point(2),
        chi2_hp=Fraction(1),
        chi2_interval=chi_fallback,
    )
    result = compare_evidence(_ok(metrics=metrics, add1_closed=add1_closed))
    expected = (
        ("FAIL", 1, "25", None)
        if add1_closed
        else (
            "NOT_DEMONSTRATED",
            1,
            "11",
            "ZERO_CLASSIFICATION_INCOMPLETE",
        )
    )
    assert (
        result.status,
        result.exit_code,
        result.rule,
        result.diagnostic,
    ) == expected


@pytest.mark.parametrize(
    ("factory", "expected_rule"), [(_ok, "29"), (_zero_chi2, "22")]
)
def test_unpermitted_fallback_metric_cannot_create_fail_or_misleading_diagnostic(
    factory: object, expected_rule: str
) -> None:
    fallback = CertifiedInterval(Fraction(1), Fraction(2), "SCI_FALLBACK")
    metrics = _metrics(
        lambda_hp=Fraction(9),
        lambda_interval=fallback,
        chi2_hp=Fraction(0) if factory is _zero_chi2 else Fraction(1),
        chi2_interval=_point(0) if factory is _zero_chi2 else _point(1),
    )
    result = compare_evidence(  # type: ignore[operator]
        factory(metrics=metrics, add1_closed=False)
    )
    assert (
        result.status,
        result.exit_code,
        result.rule,
        result.diagnostic,
    ) == (
        "NOT_DEMONSTRATED",
        1,
        expected_rule,
        "FALLBACK_MISMATCH_ADD1_NOT_CLOSED",
    )


@pytest.mark.parametrize("add1_closed", [False, True])
@pytest.mark.parametrize(
    ("factory", "changes"),
    [
        (
            _ok,
            {
                "hp_exact_zero_check_complete": False,
                "hp_zero_evidence_complete": False,
                "r2_exact_fit_result": True,
            },
        ),
        (_zero_chi2, {"r2_zero_proof_complete": False}),
    ],
)
def test_rule11_precedes_exact_mismatch_for_ordinary_incomplete_zero_evidence(
    add1_closed: bool,
    factory: object,
    changes: dict[str, object],
) -> None:
    metrics = _metrics(
        lambda_hp=Fraction(9),
        lambda_interval=_point(2),
        chi2_hp=Fraction(0) if factory is _zero_chi2 else Fraction(1),
        chi2_interval=_point(0) if factory is _zero_chi2 else _point(1),
    )
    evidence = factory(  # type: ignore[operator]
        add1_closed=add1_closed,
        metrics=metrics,
        **changes,
    )
    result = compare_evidence(evidence)
    assert (
        result.rule,
        result.status,
        result.exit_code,
        result.diagnostic,
    ) == (
        "11",
        "NOT_DEMONSTRATED",
        1,
        "ZERO_CLASSIFICATION_INCOMPLETE",
    )


@pytest.mark.parametrize("add1_closed", [False, True])
@pytest.mark.parametrize("factory", [_ok, _zero_chi2])
def test_rule11_precedes_m4_for_ordinary_incomplete_zero_evidence(
    add1_closed: bool, factory: object
) -> None:
    metrics = _metrics(
        lambda_hp=Fraction(-1),
        lambda_interval=CertifiedInterval(Fraction(-2), Fraction(0), "EXACT"),
        chi2_hp=Fraction(0) if factory is _zero_chi2 else Fraction(1),
        chi2_interval=_point(0) if factory is _zero_chi2 else _point(1),
    )
    changes: dict[str, object] = (
        {"r2_zero_proof_complete": False}
        if factory is _zero_chi2
        else {
            "hp_exact_zero_check_complete": False,
            "hp_zero_evidence_complete": False,
            "r2_exact_fit_result": True,
        }
    )
    evidence = factory(  # type: ignore[operator]
        add1_closed=add1_closed,
        metrics=metrics,
        **changes,
    )
    result = compare_evidence(evidence)
    assert (
        result.rule,
        result.status,
        result.exit_code,
        result.diagnostic,
    ) == (
        "11",
        "NOT_DEMONSTRATED",
        1,
        "ZERO_CLASSIFICATION_INCOMPLETE",
    )


@pytest.mark.parametrize(
    ("interval", "expected"),
    [
        (
            CertifiedInterval(Fraction(-1), Fraction(1), "SCI_FALLBACK"),
            ("NOT_DEMONSTRATED", 1, "REFERENCE_INTERVAL_CROSSES_ZERO"),
        ),
        (
            CertifiedInterval(Fraction(-2), Fraction(0), "SCI_FALLBACK"),
            ("REFERENCE_UNAVAILABLE", 2, "NONPOSITIVE_REFERENCE_INTERVAL"),
        ),
    ],
)
def test_m4_remains_active_for_trusted_fallback_before_add1(
    interval: CertifiedInterval, expected: tuple[str, int, str]
) -> None:
    result = compare_evidence(
        _ok(
            metrics=_metrics(lambda_hp=Fraction(9), lambda_interval=interval),
            add1_closed=False,
        )
    )
    assert (result.status, result.exit_code, result.diagnostic) == expected


@pytest.mark.parametrize("factory", [_ok, _zero_chi2])
def test_m4_crossing_zero_never_fails_or_verifies(factory: object) -> None:
    crossing = CertifiedInterval(Fraction(-1), Fraction(1), "EXACT")
    metrics = _metrics(
        lambda_hp=Fraction(2),
        lambda_interval=crossing,
        chi2_hp=Fraction(0) if factory is _zero_chi2 else Fraction(1),
        chi2_interval=_point(0) if factory is _zero_chi2 else _point(1),
    )
    result = factory(metrics=metrics)  # type: ignore[operator]
    outcome = compare_evidence(result)
    assert (outcome.status, outcome.exit_code) == ("NOT_DEMONSTRATED", 1)
    assert outcome.diagnostic == "REFERENCE_INTERVAL_CROSSES_ZERO"


@pytest.mark.parametrize(
    ("factory", "expected_rule"), [(_ok, "24-M4"), (_zero_chi2, "17-M4")]
)
def test_m1_tiny_crossing_lambda_uses_m4_not_numeric_fail(
    factory: object, expected_rule: str
) -> None:
    tiny = Fraction(1, 10**40)
    crossing = CertifiedInterval(-tiny, tiny, "EXACT")
    metrics = _metrics(
        lambda_hp=Fraction(1),
        lambda_interval=crossing,
        chi2_hp=Fraction(0) if factory is _zero_chi2 else Fraction(1),
        chi2_interval=_point(0) if factory is _zero_chi2 else _point(1),
    )
    outcome = compare_evidence(factory(metrics=metrics))  # type: ignore[operator]
    assert (outcome.status, outcome.exit_code, outcome.rule) == (
        "NOT_DEMONSTRATED",
        1,
        expected_rule,
    )
    assert outcome.diagnostic == "REFERENCE_INTERVAL_CROSSES_ZERO"


@pytest.mark.parametrize("hp_zero_complete", [False, True])
@pytest.mark.parametrize("representation", ["EXACT", "SCI_FALLBACK"])
@pytest.mark.parametrize("add1_closed", [False, True])
def test_b1_rule11_precedes_negative_chi_reference_for_ok_ok(
    hp_zero_complete: bool,
    representation: str,
    add1_closed: bool,
) -> None:
    negative = CertifiedInterval(Fraction(-2), Fraction(-1), representation)
    metrics = _metrics(
        chi2_hp=Fraction(1, 2),
        chi2_interval=negative,
    )
    outcome = compare_evidence(
        _ok(
            metrics=metrics,
            add1_closed=add1_closed,
            hp_exact_zero_check_complete=hp_zero_complete,
            hp_zero_evidence_complete=hp_zero_complete,
        )
    )
    assert (
        outcome.status,
        outcome.exit_code,
        outcome.rule,
        outcome.diagnostic,
        outcome.cm1_ok_ok_path,
    ) == (
        "NOT_DEMONSTRATED",
        1,
        "11",
        "ZERO_CLASSIFICATION_INCOMPLETE",
        False,
    )


def test_b1_m2_remains_after_rule11_when_zero_gate_is_complete() -> None:
    negative = CertifiedInterval(Fraction(-2), Fraction(-1), "EXACT")
    metrics = _metrics(
        chi2_hp=Fraction(0),
        chi2_interval=negative,
    )
    outcome = compare_evidence(_zero_chi2(metrics=metrics))
    assert (
        outcome.status,
        outcome.exit_code,
        outcome.rule,
        outcome.diagnostic,
    ) == (
        "REFERENCE_UNAVAILABLE",
        2,
        "17-M2",
        "NEGATIVE_CHI2_REFERENCE_INTERVAL",
    )


def test_b1_first_match_matrix_has_independent_literal_oracle() -> None:
    negative_exact = CertifiedInterval(Fraction(-2), Fraction(-1), "EXACT")
    negative_fallback = CertifiedInterval(
        Fraction(-2), Fraction(-1), "SCI_FALLBACK"
    )
    cases = (
        (
            _ok(
                add1_closed=False,
                metrics=_metrics(chi2_interval=negative_exact),
            ),
            ("NOT_DEMONSTRATED", 1, "11", "ZERO_CLASSIFICATION_INCOMPLETE"),
        ),
        (
            _ok(
                add1_closed=False,
                hp_exact_zero_check_complete=False,
                hp_zero_evidence_complete=False,
                metrics=_metrics(chi2_interval=negative_exact),
            ),
            ("NOT_DEMONSTRATED", 1, "11", "ZERO_CLASSIFICATION_INCOMPLETE"),
        ),
        (
            _ok(
                add1_closed=False,
                metrics=_metrics(chi2_interval=negative_fallback),
            ),
            ("NOT_DEMONSTRATED", 1, "11", "ZERO_CLASSIFICATION_INCOMPLETE"),
        ),
        (
            _zero_chi2(
                metrics=_metrics(
                    chi2_hp=Fraction(0),
                    chi2_interval=negative_exact,
                )
            ),
            (
                "REFERENCE_UNAVAILABLE",
                2,
                "17-M2",
                "NEGATIVE_CHI2_REFERENCE_INTERVAL",
            ),
        ),
    )
    actual = tuple(
        (
            result.status,
            result.exit_code,
            result.rule,
            result.diagnostic,
        )
        for result in (compare_evidence(evidence) for evidence, _ in cases)
    )
    expected = tuple(expected_outcome for _, expected_outcome in cases)
    assert actual == expected


def test_m4_keeps_priority_over_m2_after_completed_zero_gate() -> None:
    metrics = _metrics(
        lambda_hp=Fraction(-1),
        lambda_interval=CertifiedInterval(Fraction(-2), Fraction(-1), "EXACT"),
        chi2_hp=Fraction(0),
        chi2_interval=CertifiedInterval(Fraction(-2), Fraction(-1), "EXACT"),
    )
    outcome = compare_evidence(_zero_chi2(metrics=metrics))
    assert (outcome.status, outcome.exit_code, outcome.rule) == (
        "REFERENCE_UNAVAILABLE",
        2,
        "17-M4",
    )
    assert outcome.diagnostic == "NONPOSITIVE_REFERENCE_INTERVAL"


def test_chi2_zero_containing_interval_keeps_absolute_containment() -> None:
    delta = Fraction(1, 10**30)
    interval = CertifiedInterval(-delta / 2, delta / 2, "EXACT")
    passed = criterion_3a(
        Fraction(0), interval, strictly_positive=False, scale=Fraction(1)
    )
    failed = criterion_3a(
        2 * delta, interval, strictly_positive=False, scale=Fraction(1)
    )
    assert passed.outcome == "PASS"
    assert (failed.outcome, failed.diagnostic) == (
        "FAIL",
        "HP_OUTSIDE_CERTIFIED_INTERVAL",
    )


@pytest.mark.parametrize(
    ("factory", "expected_rule"), [(_ok, "29"), (_zero_chi2, "22")]
)
def test_relative_indeterminate_uses_numeric_diagnostic_not_limited_reference(
    factory: object, expected_rule: str
) -> None:
    delta = Fraction(1, 10**30)
    lower = Fraction(1)
    upper = lower + 2 * delta
    hp_value = upper + delta + delta**2
    metrics = _metrics(
        lambda_hp=hp_value,
        lambda_interval=CertifiedInterval(lower, upper, "EXACT"),
        chi2_hp=Fraction(0) if factory is _zero_chi2 else Fraction(1),
        chi2_interval=_point(0) if factory is _zero_chi2 else _point(1),
    )
    outcome = compare_evidence(factory(metrics=metrics))  # type: ignore[operator]
    assert (outcome.status, outcome.exit_code, outcome.rule) == (
        "NOT_DEMONSTRATED",
        1,
        expected_rule,
    )
    assert outcome.diagnostic == "NUMERIC_NOT_DEMONSTRATED"


def test_m4_nonpositive_interval_has_priority_over_crossing_interval() -> None:
    metrics = _metrics(
        lambda_hp=Fraction(7),
        lambda_interval=CertifiedInterval(Fraction(-1), Fraction(1), "EXACT"),
        a_hp=Fraction(-1),
        a_interval=CertifiedInterval(Fraction(-2), Fraction(0), "EXACT"),
    )
    result = compare_evidence(_ok(metrics=metrics))
    assert (result.status, result.exit_code, result.rule) == (
        "REFERENCE_UNAVAILABLE",
        2,
        "24-M4",
    )
    assert result.diagnostic == "NONPOSITIVE_REFERENCE_INTERVAL"


def test_negative_positive_metric_interval_cannot_verify() -> None:
    negative = CertifiedInterval(Fraction(-2), Fraction(-1), "EXACT")
    result = compare_evidence(
        _ok(metrics=_metrics(lambda_hp=Fraction(-3, 2), lambda_interval=negative))
    )
    assert (result.status, result.exit_code) == ("REFERENCE_UNAVAILABLE", 2)


@pytest.mark.parametrize(
    ("hp_status", "r2_status"),
    [
        ("ZERO_UNRESOLVED", "ZERO_UNRESOLVED"),
        ("ZERO_UNRESOLVED", "OK"),
        ("OK", "ZERO_UNRESOLVED"),
    ],
)
def test_zero_unresolved_is_always_incomplete(
    hp_status: str, r2_status: str
) -> None:
    result = compare_evidence(
        _ok(
            hp_status=hp_status,
            r2_status=r2_status,
            r2_zero_proof_complete=True,
        )
    )
    assert (result.status, result.rule, result.diagnostic) == (
        "NOT_DEMONSTRATED",
        "11",
        "ZERO_CLASSIFICATION_INCOMPLETE",
    )


@pytest.mark.parametrize("factory, rule", [(_ok, "24"), (_zero_chi2, "17")])
def test_invalid_hp_metric_is_controlled_instrument_error(
    factory: object, rule: str
) -> None:
    metrics = _metrics()
    metrics["lambda"] = MetricEvidence("not-a-fraction", _point(2))  # type: ignore[arg-type]
    evidence = factory(metrics=metrics)  # type: ignore[operator]
    result = compare_evidence(evidence)
    assert (result.status, result.exit_code, result.rule) == (
        "INSTRUMENT_ERROR",
        2,
        rule,
    )


def test_original_hp_zero_flag_is_preserved_in_every_outcome() -> None:
    false_result = compare_evidence(_ok(hp_exact_zero_check_complete=False))
    true_result = compare_evidence(_ok(hp_exact_zero_check_complete=True))
    assert false_result.hp_exact_zero_check_complete is False
    assert true_result.hp_exact_zero_check_complete is True


@pytest.mark.parametrize(
    "changes",
    [
        {"provenance_ok": 1},
        {"timed_out": 0},
        {"hp_self_check_passed": 1},
        {"r2_exact_fit_result": 0},
        {"add1_closed": 1},
        {"status_only_accepted": 1},
        {"metrics": {"lambda": MetricEvidence(Fraction(1), _point(1), 1)}},
    ],
)
def test_flags_require_strict_boolean_types(changes: dict[str, object]) -> None:
    result = compare_evidence(_ok(**changes))
    assert (result.status, result.exit_code, result.rule) == (
        "INSTRUMENT_ERROR",
        2,
        "4",
    )
    assert result.diagnostic is not None
    assert "strict boolean" in result.diagnostic


@pytest.mark.parametrize("exact_fit_result", [False, None])
def test_r2_positive_proof_accepts_false_and_none(
    exact_fit_result: bool | None,
) -> None:
    result = compare_evidence(
        _ok(
            hp_exact_zero_check_complete=False,
            hp_zero_evidence_complete=False,
            r2_exact_fit_result=exact_fit_result,
        )
    )
    assert (result.status, result.rule, result.cm1_ok_ok_path) == (
        "VERIFIED",
        "30",
        True,
    )


def test_exact_fit_true_does_not_open_cm1() -> None:
    result = compare_evidence(
        _ok(
            hp_exact_zero_check_complete=False,
            hp_zero_evidence_complete=False,
            r2_exact_fit_result=True,
        )
    )
    assert (result.status, result.exit_code, result.rule) == (
        "NOT_DEMONSTRATED",
        1,
        "11",
    )
    assert result.cm1_ok_ok_path is False


@pytest.mark.parametrize("admission_failure", ["UNKNOWN", "", "TIMEOUT"])
def test_unknown_admission_failure_is_controlled(
    admission_failure: str,
) -> None:
    result = compare_evidence(
        ComparisonInput(admission_failure=admission_failure)
    )
    assert (result.status, result.exit_code, result.rule) == (
        "INSTRUMENT_ERROR",
        2,
        "1",
    )
    assert result.diagnostic == "UNSUPPORTED_ADMISSION_FAILURE"


def test_non_string_admission_failure_is_controlled() -> None:
    result = compare_evidence(
        ComparisonInput(admission_failure=object())  # type: ignore[arg-type]
    )
    assert (result.status, result.exit_code, result.rule) == (
        "INSTRUMENT_ERROR",
        2,
        "4",
    )
    assert result.diagnostic is not None
    assert "admission_failure" in result.diagnostic


def test_criterion_3a_nonpositive_reference_is_fail_closed_before_hp_position() -> None:
    negative = CertifiedInterval(Fraction(-2), Fraction(-1), "EXACT")
    crossing = CertifiedInterval(Fraction(-1), Fraction(1), "EXACT")
    assert criterion_3a(
        Fraction(4), negative, strictly_positive=True
    ).outcome == "REFERENCE_UNAVAILABLE"
    assert criterion_3a(
        Fraction(4), crossing, strictly_positive=True
    ).outcome == "NOT_DEMONSTRATED"


def test_first_match_rules_5_through_9_and_13_through_14() -> None:
    cases = [
        (ComparisonInput(hp_status="OK", r2_child_ok=False), "5"),
        (ComparisonInput(hp_status="INVALID_INPUT", r2_status="OK"), "6"),
        (ComparisonInput(hp_status="OK", r2_status="INVALID_INPUT"), "7"),
        (ComparisonInput(hp_status="OK", r2_status="INCONCLUSIVE"), "8"),
        (ComparisonInput(hp_status="INCONCLUSIVE", r2_status="OK"), "9"),
        (
            ComparisonInput(
                hp_status="INVALID_DOF",
                r2_status="INVALID_DOF",
                parent_status="INVALID_DOF",
            ),
            "13",
        ),
        (
            ComparisonInput(
                hp_status="OUT_OF_DECAY_DOMAIN",
                r2_status="OUT_OF_DECAY_DOMAIN",
                hp_self_check_passed=True,
            ),
            "14",
        ),
    ]
    assert [compare_evidence(case).rule for case, _ in cases] == [
        expected for _, expected in cases
    ]


def test_zero_chi2_rules_17_through_23() -> None:
    bad_hp = _metrics(chi2_hp=Fraction(0), chi2_interval=_point(0))
    bad_hp["lambda"] = MetricEvidence(None, _point(2))

    mismatch = _metrics(
        lambda_hp=Fraction(9),
        lambda_interval=_point(2),
        chi2_hp=Fraction(0),
        chi2_interval=_point(0),
    )
    missing_lambda = _metrics(chi2_hp=Fraction(0), chi2_interval=_point(0))
    missing_lambda["lambda"] = MetricEvidence(Fraction(2), None)
    missing_a = _metrics(chi2_hp=Fraction(0), chi2_interval=_point(0))
    missing_a["A"] = MetricEvidence(Fraction(3), None)
    limited = _metrics(
        lambda_hp=Fraction(3, 2),
        lambda_interval=CertifiedInterval(Fraction(1), Fraction(2), "EXACT"),
        chi2_hp=Fraction(0),
        chi2_interval=_point(0),
    )
    cases = [
        (_zero_chi2(metrics=bad_hp), "17"),
        (_zero_chi2(metrics=mismatch), "18"),
        (_zero_chi2(metrics=missing_lambda), "19"),
        (_zero_chi2(metrics=missing_a, only_ln_a=True), "20"),
        (_zero_chi2(metrics=missing_a), "21"),
        (_zero_chi2(metrics=limited), "22"),
        (_zero_chi2(), "23"),
    ]
    assert [compare_evidence(case).rule for case, _ in cases] == [
        expected for _, expected in cases
    ]


def test_ok_rules_24_through_30() -> None:
    bad_hp = _metrics()
    bad_hp["lambda"] = MetricEvidence(None, _point(2))
    mismatch = _metrics(lambda_hp=Fraction(9), lambda_interval=_point(2))
    missing_lambda = _metrics()
    missing_lambda["lambda"] = MetricEvidence(Fraction(2), None)
    missing_a = _metrics()
    missing_a["A"] = MetricEvidence(Fraction(3), None)
    limited = _metrics(
        lambda_hp=Fraction(3, 2),
        lambda_interval=CertifiedInterval(Fraction(1), Fraction(2), "EXACT"),
    )
    cases = [
        (_ok(metrics=bad_hp), "24"),
        (_ok(metrics=mismatch), "25"),
        (_ok(metrics=missing_lambda), "26"),
        (_ok(metrics=missing_a, only_ln_a=True), "27"),
        (_ok(metrics=missing_a), "28"),
        (_ok(metrics=limited), "29"),
        (_ok(), "30"),
    ]
    assert [compare_evidence(case).rule for case, _ in cases] == [
        expected for _, expected in cases
    ]


_HP_STATUS_MATRIX_ORDER = (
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
)
_R2_STATUS_MATRIX_ORDER = (*_HP_STATUS_MATRIX_ORDER, "R2_TIMEOUT")

# Independent, literal oracle derived from the frozen first-match table.  It
# deliberately does not reproduce the implementation's branching.  Columns
# follow _R2_STATUS_MATRIX_ORDER and rows follow _HP_STATUS_MATRIX_ORDER.
_STATUS_PAIR_ORACLE = (
    ("HINV", "HINV", "HINV", "HINV", "HINV", "HINV", "HINV", "HINV", "HINV", "HINV", "TO"),
    ("RINV", "SO", "MIS", "MIS", "MIS", "MIS", "MIS", "MIS", "RINC", "MIS", "TO"),
    ("RINV", "MIS", "SO", "MIS", "MIS", "MIS", "MIS", "MIS", "RINC", "MIS", "TO"),
    ("RINV", "MIS", "MIS", "SO", "MIS", "MIS", "MIS", "MIS", "RINC", "MIS", "TO"),
    ("RINV", "MIS", "MIS", "MIS", "NFM", "MIS", "MIS", "MIS", "RINC", "MIS", "TO"),
    ("RINV", "MIS", "MIS", "MIS", "MIS", "OOD", "MIS", "MIS", "RINC", "MIS", "TO"),
    ("RINV", "MIS", "MIS", "MIS", "MIS", "MIS", "ZNUM", "ZU", "RINC", "ZM", "TO"),
    ("RINV", "MIS", "MIS", "MIS", "MIS", "MIS", "ZU", "ZU", "RINC", "ZU", "TO"),
    ("RINV", "HINC", "HINC", "HINC", "HINC", "HINC", "HINC", "HINC", "RINC", "HINC", "TO"),
    ("RINV", "MIS", "MIS", "MIS", "MIS", "MIS", "ZM", "ZU", "RINC", "ONUM", "TO"),
)

_FIXED_ORACLE_OUTCOMES = {
    "TO": ("3", "TIMEOUT", 2, None),
    "HINV": ("6", "INVALID_INPUT", 2, "ADMISSION_DIVERGENCE"),
    "RINV": (
        "7",
        "REFERENCE_UNAVAILABLE",
        2,
        "REFERENCE_ADMISSION_DIVERGENCE",
    ),
    "RINC": ("8", "REFERENCE_UNAVAILABLE", 2, None),
    "HINC": ("9", "INSTRUMENT_INCONCLUSIVE", 2, None),
    "MIS": ("10", "FAIL", 1, None),
    "ZU": ("11", "NOT_DEMONSTRATED", 1, "ZERO_CLASSIFICATION_INCOMPLETE"),
    "ZM": ("12", "FAIL", 1, None),
    "OOD": ("14", "NOT_DEMONSTRATED", 1, None),
    "NFM": ("15", "NOT_DEMONSTRATED", 1, None),
}

_GOVERNED_ORACLE_OUTCOMES = {
    ("SO", False): (
        "16b-GATE",
        "NOT_DEMONSTRATED",
        1,
        "STATUS_ONLY_NOT_ACCEPTED",
    ),
    ("SO", True): ("16b", "VERIFIED", 0, None),
    ("ZNUM", False): ("11", "NOT_DEMONSTRATED", 1, "ADD1_NOT_CLOSED"),
    ("ZNUM", True): ("23", "VERIFIED", 0, None),
    ("ONUM", False): ("11", "NOT_DEMONSTRATED", 1, "ADD1_NOT_CLOSED"),
    ("ONUM", True): ("30", "VERIFIED", 0, None),
}


def _expected_status_pair(
    hp_status: str,
    r2_status: str,
    *,
    add1_closed: bool,
    status_only_accepted: bool,
) -> tuple[str, str, int, str | None]:
    try:
        row = _HP_STATUS_MATRIX_ORDER.index(hp_status)
        column = _R2_STATUS_MATRIX_ORDER.index(r2_status)
    except ValueError as exc:
        raise AssertionError(
            f"unclassified admitted pair: {hp_status}, {r2_status}"
        ) from exc
    code = _STATUS_PAIR_ORACLE[row][column]
    if code == "SO":
        return _GOVERNED_ORACLE_OUTCOMES[(code, status_only_accepted)]
    if code in {"ZNUM", "ONUM"}:
        return _GOVERNED_ORACLE_OUTCOMES[(code, add1_closed)]
    return _FIXED_ORACLE_OUTCOMES[code]


def test_full_hp_r2_status_cross_product() -> None:
    allowlist = {
        "INVALID_DOF",
        "NONIDENTIFIABLE_ALL_ZERO",
        "NONIDENTIFIABLE_TIME",
    }
    for add1_closed in (False, True):
        for status_only_accepted in (False, True):
            for hp_status in _HP_STATUS_MATRIX_ORDER:
                for r2_status in _R2_STATUS_MATRIX_ORDER:
                    zero_case = hp_status == r2_status == "ZERO_CHI2"
                    metrics = (
                        _metrics(chi2_hp=Fraction(0), chi2_interval=_point(0))
                        if zero_case
                        else _metrics()
                    )
                    result = compare_evidence(
                        ComparisonInput(
                            hp_status=hp_status,
                            r2_status=r2_status,
                            parent_status=(
                                hp_status if hp_status in allowlist else None
                            ),
                            hp_self_check_passed=True,
                            hp_exact_zero_check_complete=True,
                            hp_zero_evidence_complete=True,
                            r2_zero_proof_complete=True,
                            r2_exact_fit_evidence_present=True,
                            r2_exact_fit_result=False,
                            add1_closed=add1_closed,
                            status_only_accepted=status_only_accepted,
                            metrics=metrics,
                        )
                    )
                    expected = _expected_status_pair(
                        hp_status,
                        r2_status,
                        add1_closed=add1_closed,
                        status_only_accepted=status_only_accepted,
                    )
                    assert (
                        result.rule,
                        result.status,
                        result.exit_code,
                        result.diagnostic,
                    ) == expected


def test_rule31_is_defensive_and_unreachable_for_current_known_statuses() -> None:
    with pytest.raises(AssertionError, match="unclassified"):
        _expected_status_pair(
            "FUTURE_HP_STATUS",
            "FUTURE_R2_STATUS",
            add1_closed=True,
            status_only_accepted=True,
        )
