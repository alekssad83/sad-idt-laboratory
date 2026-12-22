#!/usr/bin/env python3
"""K9 v0.4 engineering high-precision Poisson exponential fit.

NON_NORMATIVE. NOT_INSTITUTIONAL_EVIDENCE. NOT_ACCEPTANCE_RESULTS.

This implementation preserves the v0.3 numerical path while replacing the
ZERO_CHI2 check with the shared bounded v0.4 proof engine.  It is deliberately
independent of R2 and never emits CERTIFIED.
"""

from __future__ import annotations

import argparse
from decimal import Decimal, DecimalException, MAX_EMAX, MIN_EMIN, localcontext
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
from typing import Iterable, Iterator

from input_adapter_v0_4 import (
    InputContractError as AdapterInputContractError,
    load_cases as load_cases_v0_4,
    parse_case as parse_case_v0_4,
)
from zero_chi2_v0_4 import PROVEN_ZERO, UNRESOLVED, prove_exact_zero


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
FINAL_STATUSES = {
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
MAX_BRACKET_EXPANSIONS = 4096
MAX_ROOT_ITERATIONS = 512


class InputContractError(ValueError):
    """Stable invalid-input signal."""


class ConvergenceError(ArithmeticError):
    """Stable non-convergence signal."""


def _decimal_string(value: Decimal) -> str:
    if not value.is_finite():
        return str(value)
    if value != 0 and (value.adjusted() > 1000 or value.adjusted() < -1000):
        return str(value)
    rendered = format(value, "f")
    if "." not in rendered:
        rendered += ".0"
    return rendered


def _binary64(value: Decimal) -> dict:
    try:
        converted = float(value)
    except (OverflowError, ValueError):
        return {"hex": None, "value": None, "status": "BINARY64_OVERFLOW"}
    if not math.isfinite(converted):
        return {"hex": None, "value": None, "status": "BINARY64_OVERFLOW"}
    return {"hex": converted.hex(), "value": repr(converted), "status": "AVAILABLE"}


def _walk_keys(value) -> Iterator[str]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _walk_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_keys(child)


def normalize_case(raw: dict) -> dict:
    """Normalize the base S1 shape and the verified REAL supplement shape."""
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


def load_cases(paths: Iterable[Path]) -> Iterator[tuple[Path, int, dict]]:
    for path in paths:
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".jsonl":
            for line_number, line in enumerate(text.splitlines(), 1):
                if line:
                    yield path, line_number, normalize_case(json.loads(line))
        else:
            yield path, 1, normalize_case(json.loads(text))


def _invalid_result(case_id: str, reason: str, precision: int) -> dict:
    return {
        "case_id": case_id,
        "classification": "NON_NORMATIVE",
        "normative_evidence": False,
        "precision": precision,
        "status": "INVALID_INPUT",
        "reason": reason,
        "certification": "NOT_CERTIFIED",
    }


def _terminal_result(case_id: str, status: str, precision: int, diagnostics: dict | None = None) -> dict:
    assert status in FINAL_STATUSES
    return {
        "case_id": case_id,
        "classification": "NON_NORMATIVE",
        "normative_evidence": False,
        "precision": precision,
        "status": status,
        "diagnostics": diagnostics or {},
        "certification": "NOT_CERTIFIED",
    }


def _parse_exact(case: dict) -> tuple[str, dict, list[str], list[int], list[Fraction]]:
    try:
        parsed = parse_case_v0_4(case)
    except AdapterInputContractError as exc:
        raise InputContractError(str(exc)) from exc
    return (
        parsed.case_id,
        parsed.metadata,
        list(parsed.time_tokens),
        list(parsed.counts),
        list(parsed.exact_times),
    )


def _moments(times: list[Decimal], observed_mean: Decimal, decay: Decimal) -> tuple[Decimal, Decimal]:
    exponents = [-decay * value for value in times]
    maximum = max(exponents)
    weights = [(value - maximum).exp() for value in exponents]
    denominator = sum(weights, Decimal(0))
    if not denominator.is_finite() or denominator <= 0:
        raise ConvergenceError("PROFILE_WEIGHT_INVALID")
    mean = sum((time * weight for time, weight in zip(times, weights)), Decimal(0)) / denominator
    second = sum((time * time * weight for time, weight in zip(times, weights)), Decimal(0)) / denominator
    derivative = second - mean * mean
    if not derivative.is_finite() or derivative <= 0:
        raise ConvergenceError("PROFILE_DERIVATIVE_INVALID")
    return observed_mean - mean, derivative


def _derivative_lower_bound(times: list[Decimal], left: Decimal, right: Decimal) -> Decimal:
    min_index = min(range(len(times)), key=times.__getitem__)
    max_index = max(range(len(times)), key=times.__getitem__)
    span = times[max_index] - times[min_index]
    endpoint_logs = [
        -left * times[min_index],
        -right * times[min_index],
        -left * times[max_index],
        -right * times[max_index],
    ]
    global_max = max(-bound * value for bound in (left, right) for value in times)
    min_log_low = min(endpoint_logs[0], endpoint_logs[1])
    max_log_low = min(endpoint_logs[2], endpoint_logs[3])
    count = Decimal(len(times))
    lower_min_weight = (min_log_low - global_max).exp() / count
    lower_max_weight = (max_log_low - global_max).exp() / count
    return lower_min_weight * lower_max_weight * span * span


def _adaptive_bracket(times: list[Decimal], observed_mean: Decimal) -> tuple[Decimal, Decimal, int]:
    zero = Decimal(0)
    score_zero, _ = _moments(times, observed_mean, zero)
    if score_zero == 0:
        return zero, zero, 0
    span = max(times) - min(times)
    if span <= 0:
        raise ConvergenceError("TIME_SPAN_INVALID")
    step = Decimal(1) / span
    expansions = 0
    if score_zero < 0:
        left = zero
        right = step
        while True:
            score, _ = _moments(times, observed_mean, right)
            if score > 0:
                return left, right, expansions
            right *= 2
            expansions += 1
            if expansions >= MAX_BRACKET_EXPANSIONS:
                raise ConvergenceError("BRACKET_EXPANSION_LIMIT")
    right = zero
    left = -step
    while True:
        score, _ = _moments(times, observed_mean, left)
        if score < 0:
            return left, right, expansions
        left *= 2
        expansions += 1
        if expansions >= MAX_BRACKET_EXPANSIONS:
            raise ConvergenceError("BRACKET_EXPANSION_LIMIT")


def _solve_root(times: list[Decimal], observed_mean: Decimal, precision: int) -> tuple[Decimal, dict]:
    left, right, expansions = _adaptive_bracket(times, observed_mean)
    if left == right:
        return left, {
            "bracket_left": _decimal_string(left),
            "bracket_right": _decimal_string(right),
            "bracket_width": "0.0",
            "root_error_bound": "0.0",
            "residual_error_bound": "0.0",
            "iterations": 0,
            "bracket_expansions": expansions,
        }
    tolerance_base = Decimal(10) ** (-(precision - 3))
    residual_trigger = Decimal(10) ** (-(precision // 2)) * max(
        Decimal(1), abs(observed_mean), max(times) - min(times)
    )
    current = (left + right) / 2
    iterations = 0
    for iterations in range(1, MAX_ROOT_ITERATIONS + 1):
        score, derivative = _moments(times, observed_mean, current)
        if score < 0:
            left = current
        elif score > 0:
            right = current
        if score == 0 or abs(score) <= residual_trigger:
            delta = tolerance_base * max(Decimal(1), abs(current))
            for _ in range(precision):
                local_left = current - delta
                local_right = current + delta
                left_score, _ = _moments(times, observed_mean, local_left)
                right_score, _ = _moments(times, observed_mean, local_right)
                if left_score <= 0 <= right_score:
                    left, right = local_left, local_right
                    break
                delta *= 10
            else:
                if score == 0:
                    raise ConvergenceError("LOCAL_BRACKET_FAILED")
        midpoint = (left + right) / 2
        tolerance = tolerance_base * max(Decimal(1), abs(midpoint))
        if right - left <= Decimal("2.01") * tolerance:
            current = midpoint
            break
        newton = current - score / derivative
        if newton <= left or newton >= right:
            current = midpoint
        else:
            current = newton
    else:
        raise ConvergenceError("ROOT_ITERATION_LIMIT")
    score, _ = _moments(times, observed_mean, current)
    derivative_lower = _derivative_lower_bound(times, left, right)
    residual_bound = abs(score) / derivative_lower if derivative_lower > 0 else Decimal("Infinity")
    bracket_bound = (right - left) / 2
    return current, {
        "bracket_left": _decimal_string(left),
        "bracket_right": _decimal_string(right),
        "bracket_width": _decimal_string(right - left),
        "root_error_bound": _decimal_string(bracket_bound),
        "residual_error_bound": _decimal_string(residual_bound),
        "derivative_lower_bound": _decimal_string(derivative_lower),
        "iterations": iterations,
        "bracket_expansions": expansions,
    }


def _fit_values(times: list[Decimal], counts: list[int], decay: Decimal) -> dict:
    total = Decimal(sum(counts))
    reference_time = min(times) if decay >= 0 else max(times)
    shifted = [value - reference_time for value in times]
    factors = [(-decay * value).exp() for value in shifted]
    denominator = sum(factors, Decimal(0))
    anchored_amplitude = total / denominator
    amplitude = anchored_amplitude * (decay * reference_time).exp()
    means = [anchored_amplitude * factor for factor in factors]
    residuals = [Decimal(count) - mean for count, mean in zip(counts, means)]
    chi2 = sum((residual * residual / mean for residual, mean in zip(residuals, means)), Decimal(0))
    dof = len(times) - 2
    chi2_per_dof = chi2 / Decimal(dof) if dof > 0 else None
    return {
        "lambda": decay,
        "A": amplitude,
        "anchored_A": anchored_amplitude,
        "anchor_t": reference_time,
        "mu": means,
        "residuals": residuals,
        "chi2": chi2,
        "chi2_per_dof": chi2_per_dof,
        "dof": dof,
    }


def _diagnostics(times: list[Decimal], counts: list[int], fit: dict) -> dict:
    chi2 = fit["chi2"]
    chi2_per_dof = fit["chi2_per_dof"]
    means = fit["mu"]
    residuals = fit["residuals"]
    decay = fit["lambda"]
    amplitude = fit["A"]
    diagnostics: dict = {}
    if chi2 > 0 and chi2_per_dof is not None and chi2_per_dof > 0:
        diagnostics["cancellation_depth"] = _decimal_string(
            Decimal("0.5") * (max(means) / chi2_per_dof).log10()
        )
        kappa = sum(
            (abs(residual) * (Decimal(2) + abs(residual) / mean)
             for residual, mean in zip(residuals, means)),
            Decimal(0),
        ) / chi2
        diagnostics["kappa_eval"] = _decimal_string(kappa)
    else:
        kappa = None
        diagnostics["cancellation_depth"] = "ZERO_CHI2"
        diagnostics["kappa_eval"] = "ZERO_CHI2"

    binary_lambda = _binary64(decay)
    binary_amplitude = _binary64(amplitude)
    diagnostics["binary64_lambda"] = binary_lambda
    diagnostics["binary64_A"] = binary_amplitude
    f_param = None
    e_param = None
    lre_param = None
    if binary_lambda["status"] == "AVAILABLE" and binary_amplitude["status"] == "AVAILABLE":
        rounded_lambda = Decimal.from_float(float(binary_lambda["value"]))
        rounded_amplitude = Decimal.from_float(float(binary_amplitude["value"]))
        rounded_means = [rounded_amplitude * (-rounded_lambda * value).exp() for value in times]
        rounded_chi2 = sum(
            ((Decimal(count) - mean) ** 2 / mean for count, mean in zip(counts, rounded_means)),
            Decimal(0),
        )
        f_param = rounded_chi2 - chi2
        e_param = abs(f_param)
        diagnostics["F_param"] = _decimal_string(f_param)
        diagnostics["E_param"] = _decimal_string(e_param)
        if chi2 > 0 and e_param > 0:
            lre_param = (chi2 / e_param).log10()
            diagnostics["LRE_param"] = _decimal_string(lre_param)
        else:
            diagnostics["LRE_param"] = "NOT_DEFINED_ZERO"
    else:
        diagnostics["F_param"] = "NOT_AVAILABLE_BINARY64_OVERFLOW"
        diagnostics["E_param"] = "NOT_AVAILABLE_BINARY64_OVERFLOW"
        diagnostics["LRE_param"] = "NOT_AVAILABLE_BINARY64_OVERFLOW"

    lre_eval = None
    if chi2 > 0 and kappa is not None:
        unit_roundoff = Decimal(2) ** Decimal(-53)
        maximum_time = max(abs(value) for value in times)
        evaluation_bound = unit_roundoff * kappa * (Decimal(1) + abs(decay) * maximum_time)
        if evaluation_bound > 0:
            lre_eval = -evaluation_bound.log10()
            diagnostics["LRE_eval"] = _decimal_string(lre_eval)
        else:
            diagnostics["LRE_eval"] = "NOT_DEFINED_ZERO"
    else:
        diagnostics["LRE_eval"] = "NOT_DEFINED_ZERO"

    if lre_param is not None and lre_eval is not None:
        prediction = min(lre_param, lre_eval)
        diagnostics["LRE_pred"] = _decimal_string(prediction)
        flags = []
        if prediction < 6:
            flags.append("BINARY64_INSUFFICIENT")
        if prediction < 0:
            flags.append("BELOW_BINARY64_FLOOR")
        diagnostics["flags"] = flags
    else:
        diagnostics["LRE_pred"] = "NOT_DEFINED"
        diagnostics["flags"] = []
    return diagnostics


def fit_at_precision(case: dict, precision: int) -> dict:
    try:
        case_id, metadata, time_tokens, counts, exact_times = _parse_exact(case)
    except InputContractError as exc:
        return _invalid_result(str(case.get("case_id", "UNKNOWN")), str(exc), precision)
    if len(counts) < 3:
        return _terminal_result(case_id, "INVALID_DOF", precision)
    total_count = sum(counts)
    if total_count == 0:
        return _terminal_result(case_id, "NONIDENTIFIABLE_ALL_ZERO", precision)
    if min(exact_times) == max(exact_times):
        return _terminal_result(case_id, "NONIDENTIFIABLE_TIME", precision)
    weighted_mean_exact = sum((time * count for time, count in zip(exact_times, counts)), Fraction(0)) / total_count
    if weighted_mean_exact <= min(exact_times) or weighted_mean_exact >= max(exact_times):
        return _terminal_result(case_id, "NO_FINITE_MLE", precision)
    arithmetic_mean_exact = sum(exact_times, Fraction(0)) / len(exact_times)
    out_of_domain = weighted_mean_exact >= arithmetic_mean_exact
    zero_proof = prove_exact_zero(exact_times, counts)
    exact_zero_relation = zero_proof.status == PROVEN_ZERO

    try:
        with localcontext() as context:
            context.prec = precision
            context.Emin = MIN_EMIN
            context.Emax = MAX_EMAX
            times = [Decimal(token) for token in time_tokens]
            total = Decimal(total_count)
            profile_shift = min(times)
            profile_times = [time - profile_shift for time in times]
            profile_observed_mean = sum(
                (time * Decimal(count) for time, count in zip(profile_times, counts)),
                Decimal(0),
            ) / total
            if out_of_domain:
                decay = Decimal(0)
                fit = _fit_values(times, counts, decay)
                root_diagnostics = {
                    "termination": "BOUNDARY_DIAGNOSTIC_ONLY",
                    "iterations": 0,
                }
                status = "OUT_OF_DECAY_DOMAIN"
            elif exact_zero_relation:
                first = 0
                second = next(i for i in range(1, len(times)) if times[i] != times[first])
                decay = (Decimal(counts[first]) / Decimal(counts[second])).ln() / (times[second] - times[first])
                fit = _fit_values(times, counts, decay)
                fit["chi2"] = Decimal(0)
                fit["chi2_per_dof"] = Decimal(0)
                fit["residuals"] = [Decimal(0) for _ in counts]
                fit["mu"] = [Decimal(value) for value in counts]
                root_diagnostics = {
                    "exact_zero_criterion": True,
                    "root_error_bound": "EXACT_ZERO_CHI2_RELATION",
                    "iterations": 0,
                }
                status = "ZERO_CHI2"
            else:
                decay, root_diagnostics = _solve_root(profile_times, profile_observed_mean, precision)
                root_diagnostics["profile_time_shift"] = _decimal_string(profile_shift)
                fit = _fit_values(times, counts, decay)
                status = "OK"
            diagnostics = _diagnostics(times, counts, fit)
            diagnostics["zero_chi2_proof"] = zero_proof.as_dict()
            diagnostics["mathematical_zero_status"] = zero_proof.status
            diagnostics["exact_zero_check_complete"] = zero_proof.status != UNRESOLVED
            diagnostics["root"] = root_diagnostics
            diagnostics["t_unit"] = metadata["t_unit"]
            diagnostics["full_chi2_label"] = "Pearson chi-square"
            diagnostics["reduced_chi2_label"] = "Pearson chi-square / (n - 2)"
            result = _terminal_result(case_id, status, precision, diagnostics)
            result["full_decimal"] = {
                "lambda": _decimal_string(fit["lambda"]),
                "A": _decimal_string(fit["A"]),
                "chi2": _decimal_string(fit["chi2"]),
                "chi2_per_dof": _decimal_string(fit["chi2_per_dof"]),
            }
            result["binary64"] = {
                "lambda": _binary64(fit["lambda"]),
                "A": _binary64(fit["A"]),
                "chi2": _binary64(fit["chi2"]),
                "chi2_per_dof": _binary64(fit["chi2_per_dof"]),
            }
            return result
    except (ConvergenceError, DecimalException, ArithmeticError, OverflowError, ValueError) as exc:
        return _terminal_result(
            case_id,
            "INCONCLUSIVE",
            precision,
            {"reason": f"{type(exc).__name__}:{exc}", "t_unit": metadata.get("t_unit")},
        )


def _agreement_lre(value_a: str, value_b: str) -> Decimal | None:
    with localcontext() as context:
        context.prec = 80
        context.Emin = MIN_EMIN
        context.Emax = MAX_EMAX
        first = Decimal(value_a)
        second = Decimal(value_b)
        if first == second:
            return Decimal("Infinity")
        scale = max(abs(first), abs(second))
        if scale == 0:
            return None
        return -(abs(first - second) / scale).log10()


def analyze_case(case: dict, repeat_precision: int = 70) -> dict:
    primary = fit_at_precision(case, 50)
    repeated = fit_at_precision(case, repeat_precision)
    self_check = {
        "classification": "SELF_CHECK_ONLY_NOT_INDEPENDENT_CERTIFICATION",
        "precision_primary": 50,
        "precision_repeat": repeat_precision,
        "status_match": primary["status"] == repeated["status"],
        "pass": False,
        "lre": {},
    }
    if self_check["status_match"]:
        if "full_decimal" not in primary and "full_decimal" not in repeated:
            self_check["pass"] = True
        elif "full_decimal" in primary and "full_decimal" in repeated:
            passed = True
            for field in ("lambda", "A", "chi2", "chi2_per_dof"):
                lre = _agreement_lre(primary["full_decimal"][field], repeated["full_decimal"][field])
                self_check["lre"][field] = "Infinity" if lre is not None and lre.is_infinite() else (
                    _decimal_string(lre) if lre is not None else "NOT_DEFINED"
                )
                if lre is not None and not lre.is_infinite() and lre < 30:
                    passed = False
            self_check["pass"] = passed
    return {
        "case_id": primary["case_id"],
        "classification": "NON_NORMATIVE",
        "not_institutional_evidence": True,
        "not_acceptance_results": True,
        "primary_50": primary,
        "repeat_70": repeated,
        "decimal_50_70_self_check": self_check,
        "certification": "NOT_CERTIFIED",
    }


def _write_jsonl_create_only(path: Path, values: Iterable[dict]) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
        for value in values:
            stream.write(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
            stream.write("\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("inputs", nargs="+", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeat-precision", type=int, default=70)
    arguments = parser.parse_args(argv)
    if arguments.repeat_precision < 70:
        raise SystemExit("repeat precision must be at least 70")

    def results() -> Iterator[dict]:
        for source, line_number, case in load_cases_v0_4(arguments.inputs):
            try:
                result = analyze_case(case, arguments.repeat_precision)
            except Exception as exc:  # fail closed per case; never emit a numeric value
                result = {
                    "case_id": str(case.get("case_id", "UNKNOWN")),
                    "classification": "NON_NORMATIVE",
                    "not_institutional_evidence": True,
                    "not_acceptance_results": True,
                    "primary_50": _terminal_result(
                        str(case.get("case_id", "UNKNOWN")),
                        "INCONCLUSIVE",
                        50,
                        {"reason": f"UNCAUGHT_GUARD:{type(exc).__name__}:{exc}"},
                    ),
                    "repeat_70": None,
                    "decimal_50_70_self_check": {"pass": False},
                    "certification": "NOT_CERTIFIED",
                }
            result["source"] = str(source)
            result["source_line"] = line_number
            yield result

    _write_jsonl_create_only(arguments.output, results())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
