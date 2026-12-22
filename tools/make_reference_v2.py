#!/usr/bin/env python3
"""Write reference values with 60 significant digits from CERTIFY_DETAILS.json.

Why: in CERTIFIED_VALUES.tsv (2026-12-02) the column lambda_40 holds only 28
digits, because the midpoint was computed with Python's default precision.
The full values were kept in CERTIFY_DETAILS.json; nothing is recomputed here.
Usage: python make_reference_v2.py CERTIFY_DETAILS.json OUT.tsv
"""
import json, sys
from decimal import Decimal, getcontext, localcontext

getcontext().prec = 500
cases = json.load(open(sys.argv[1]))["cases"]
cases = cases if isinstance(cases, list) else list(cases.values())


def digits(value, n=60):
    with localcontext() as context:
        context.prec = n
        return str(+value)


rows = ["case_id\tlambda_60\tlnA_60\tchi2_per_dof_60"]
for case in sorted(cases, key=lambda item: item["case_id"]):
    first, second = case["M1"], case["M2"]
    for key in ("lam", "lnA", "chi2dof"):
        a, b = Decimal(first[key]), Decimal(second[key])
        if abs(a - b) > abs(a) * Decimal("1e-62"):
            sys.exit("STOP: the two methods disagree: %s %s" % (case["case_id"], key))
    if not Decimal(case["M3"]["lam_lo"]) <= Decimal(first["lam"]) <= Decimal(case["M3"]["lam_hi"]):
        sys.exit("STOP: outside the proven interval: " + case["case_id"])
    rows.append("\t".join([case["case_id"]] + [digits(Decimal(first[k])) for k in ("lam", "lnA", "chi2dof")]))
open(sys.argv[2], "x").write("\n".join(rows) + "\n")
print("REFERENCE_V2 cases=%d" % (len(rows) - 1))
