#!/usr/bin/env python3
"""Print the main numbers of a sealed report in plain form.
Usage: python show_result.py REPORT_FOLDER
Publication add-on. The sealed report stays the only authoritative output."""
import json, sys
from decimal import Decimal, localcontext
from fractions import Fraction
from pathlib import Path

result = json.loads((Path(sys.argv[1]) / "result.json").read_text())
metrics = result["metric_results"]


def number(name):
    value = metrics[name]["hp_primary_50_exact"]
    if value is None:
        return None
    exact = Fraction(value)
    with localcontext() as context:
        context.prec = 50
        return Decimal(exact.numerator) / Decimal(exact.denominator)


print("domain status      :", result["domain_status"])
print("exit code          :", result["exit_code"])
rate, amplitude, quality = number("lambda"), number("A"), number("chi2_per_dof")
if rate is None:
    print("No estimate was issued for these data.")
    sys.exit(0)
print("lambda             :", rate)
print("A                  :", amplitude)
print("chi2 / (n - 2)     :", quality)
if rate > 0:
    print("half-life ln2/lambda: %.12g" % (Decimal(2).ln() / rate))
print()
print("The digits show how exactly the formula was evaluated,")
print("not how precisely the data determine lambda.")
if quality > 2:
    print("CAUTION: chi2/(n-2) is far above 1. The scatter is larger than Poisson")
    print("counting allows, so this model does not describe these data well.")
    print("(Rule of thumb of this script, not a check made by Laboratory 1.0.)")
