#!/usr/bin/env python3
"""E11, table 3 again with a better reference. Usage: python recalculate_digits.py CASE_FOLDER RESULT_FOLDER
make_cases.py calculated lambda with 60 digits but stored 50, and judge.py counted agreement with the stored value as 60 digits.
This script solves every table again with 100 digits. It was added on 2026-12-26 after the independent check; the original files are unchanged."""
import csv, statistics, sys
from fractions import Fraction
from pathlib import Path
import mpmath as m

m.mp.dps = 100; cases, results = Path(sys.argv[1]), Path(sys.argv[2]); read = lambda n: list(csv.DictReader(open(results / n), delimiter="\t")); truth = read("TRUTH.tsv"); names = list(truth[0]); G = {}
lab = {r["case"]: r for r in read("LAB.tsv")}; pair = {r["case"]: r for r in read("PAIR.tsv")}; q_ = lambda q: m.mpf(q.numerator) / q.denominator


def solve(name):
    rows = list(csv.reader(open(cases / (name + ".csv"))))[1:]; t = [Fraction(a[0]) for a in rows]; y = [int(a[1]) for a in rows]; low, width = min(t), max(t) - min(t); u = [q_((a - low) / width) for a in t]; g = m.fsum(a * b for a, b in zip(u, y)) / sum(y)
    s = lambda l: m.fsum(a * m.exp(-l * a) for a in u) / m.fsum(m.exp(-l * a) for a in u) - g; a, b = m.mpf(-1), m.mpf(1)
    while s(b) > 0: b *= 2
    while s(a) < 0: a *= 2
    for _ in range(360): c = (a + b) / 2; a, b = (c, b) if s(c) > 0 else (a, c)
    return (a + b) / 2 / q_(width)


for r in truth:
    if r[names[2]] != "yes": continue
    x = solve(r["case"]); g = G.setdefault(r[names[1]], ([], [], [])); digits = lambda v: float(-m.log10(abs(v / x - 1)))
    for k, field in enumerate(("glm_lambda", "strict_lambda")):
        if pair[r["case"]][field] not in ("", "NA"): g[k].append(digits(m.mpf(pair[r["case"]][field])))
    if lab[r["case"]]["lambda_exact"] and lab[r["case"]]["status"] == "ORDINARY_PASS": g[2].append(digits(q_(Fraction(lab[r["case"]]["lambda_exact"]))))
print("Correct digits of lambda, smallest / median, against a reference with 100 digits"); print("%-14s %-16s %-16s %s" % ("family", "glm default", "glm strict", "Laboratory (passed)"))
for f, g in G.items(): print("%-14s %-16s %-16s %s" % (f, *("%.1f / %.1f" % (min(v), statistics.median(v)) for v in g[:2]), "%.1f / %.1f (%d of 12)" % (min(g[2]), statistics.median(g[2]), len(g[2])) if g[2] else "refused all 12"))
