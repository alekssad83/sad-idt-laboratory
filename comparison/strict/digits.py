#!/usr/bin/env python3
"""E5: count correct digits of lambda. Usage: python digits.py REFERENCE_V2.tsv RESULT.tsv..."""
import csv, sys
from decimal import Decimal, getcontext
from statistics import median
getcontext().prec = 80
reference = {r["case_id"]: Decimal(r["lambda_60"]) for r in csv.DictReader(open(sys.argv[1]), delimiter="\t")}
table = {}
for name in sys.argv[2:]:
    for row in csv.DictReader(open(name), delimiter="\t", quoting=csv.QUOTE_NONE):
        digits = None
        if row["status"] == "OK":
            value, true = Decimal(row["lambda"]), reference[row["case"]]
            if value.is_finite():
                error = abs(value - true) / true
                digits = 60.0 if error == 0 else max(0.0, min(60.0, float(-error.log10())))
        table.setdefault(row["tool"], {})[row["case"]] = digits
tools = list(table)
print("\t".join(["case"] + tools))
for case in sorted(reference):
    print("\t".join([case] + ["-" if table[t].get(case) is None else "%.1f" % table[t][case] for t in tools]))
for tool in tools:
    values = [v for v in table[tool].values() if v is not None]
    ordinary = [v for c, v in table[tool].items() if v is not None and c[4:6] in ("L1", "L2")]
    print("SUMMARY %s results=%d min=%.1f median=%.1f max=%.1f min_level_1_2=%.1f"
          % (tool, len(values), min(values), median(values), max(values), min(ordinary)))
