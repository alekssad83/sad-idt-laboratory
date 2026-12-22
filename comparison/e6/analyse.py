#!/usr/bin/env python3
"""E6: put everything together. Usage: python analyse.py CASE_FOLDER OTHERS_PY.tsv OTHERS_R.tsv LAB.tsv OUT.txt"""
import csv, json, sys
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path
import mpmath as m
import numpy as np

m.mp.dps = 80
folder = Path(sys.argv[1])
read = lambda p: list(csv.DictReader(open(p), delimiter="\t", quoting=csv.QUOTE_NONE))
cases = {r["case"]: r for r in read(folder / "CASES.tsv")}
lab = {r["case"]: r for r in read(sys.argv[4])}
others = defaultdict(dict)
for r in read(sys.argv[2]) + read(sys.argv[3]):
    others[r["case"]][r["tool"], r["setting"]] = r
lines = []; say = lines.append
mp = lambda x: m.mpf(x.numerator) / x.denominator


def data(name):
    d = json.loads((folder / (name + ".job.json")).read_text())["input"]
    return [F(v) for v in d["t"]], [int(v) for v in d["y"]]


def reference(name):
    """None when no finite solution exists (exact test), otherwise lambda to about 70 digits by bisection."""
    t, y = data(name); low, high = min(t), max(t); total = sum(y)
    if not total or sum(b * (a - low) for a, b in zip(t, y)) in (0, total * (high - low)):
        return None
    span = high - low; groups = defaultdict(int)
    for a in t:
        groups[(a - low) / span] += 1
    groups = [(mp(a), n) for a, n in groups.items()]
    goal = mp(sum(b * (a - low) for a, b in zip(t, y)) / span / total)
    def mean(r):
        w = [(a, n * m.exp(-r * a)) for a, n in groups]
        return m.fsum(a * b for a, b in w) / m.fsum(b for _, b in w)
    left, right = m.mpf(-1), m.mpf(1)
    while mean(left) < goal: left *= 2
    while mean(right) > goal: right *= 2
    for _ in range(270):
        middle = (left + right) / 2
        if mean(middle) > goal: left = middle
        else: right = middle
    return (left + right) / 2 / mp(span)


def digits(value, true):
    error = abs(value - true) / abs(true)
    return 99.0 if error == 0 else max(0.0, float(-m.log10(error)))


def text(r):
    if not r["lambda"] or r["lambda"] in ("nan", "inf", "-inf"): return "no number"
    mark = [] if r["says_ok"] == "True" else ["says NOT ok"]
    if r["warnings"]: mark.append("warns")
    return "%.6g (%s)" % (float(r["lambda"]), ", ".join(mark) or "NO WARNING")


def lab_text(name):
    r = lab[name]
    return ("lambda %s" % m.nstr(mp(F(r["lambda_exact"])), 12) if r["lambda_exact"] else "NO ESTIMATE") + \
        "  [exit %s, %s, %s, verify %s]" % (r["exit"], r["status"], r["domain"], r["verify"])


say("===== A. ANSWER ASKED FOR WHERE NONE EXISTS =====")
silent = defaultdict(int); flagged = defaultdict(int); wrong_lab = none = 0
for name, c in cases.items():
    if not c["group"].startswith("A"): continue
    true = reference(name); exists = true is not None
    if exists != (c["group"] == "A_EXISTS"): sys.exit("STOP: wrong group " + name)
    say(""); say("%s  n=%s events=%s  finite solution: %s" % (name, c["n"], c["sum_y"], m.nstr(true, 15) if exists else "DOES NOT EXIST"))
    say("  %-15s %s" % ("Laboratory", lab_text(name)))
    if exists and lab[name]["lambda_exact"]: say("  %-15s correct digits: %.1f" % ("", digits(mp(F(lab[name]["lambda_exact"])), true)))
    if not exists: none += 1; wrong_lab += bool(lab[name]["lambda_exact"])
    for tool in sorted({k[0] for k in others[name]}):
        a, b = others[name][tool, "default"], others[name][tool, "strict"]
        say("  %-15s default: %-32s strict: %s" % (tool, text(a), text(b)))
        if not exists and text(a) != "no number":
            (silent if text(a).endswith("(NO WARNING)") else flagged)[tool] += 1
say(""); say("SUMMARY A: false numbers in %d cases without a solution, default settings" % none)
say("  Laboratory      %d" % wrong_lab)
for tool in sorted({k[0] for v in others.values() for k in v}):
    say("  %-15s %d  (without any warning: %d)" % (tool, silent[tool] + flagged[tool], silent[tool]))

say(""); say("===== B. TREND LINE THROUGH LOGARITHMS, REPAIRED =====")
for name, c in cases.items():
    if c["group"] != "B": continue
    t, y = data(name); T = np.array([float(v) for v in t]); Y = np.array(y, float); true = reference(name)
    say(""); say("%s  n=%d zeros=%d  Laboratory: %s" % (name, len(y), int(np.sum(Y == 0)), lab_text(name)))
    if lab[name]["lambda_exact"]: say("  Laboratory, correct digits: %.1f   chi2/(n-2) %.2f" % (digits(mp(F(lab[name]["lambda_exact"])), true), float(F(lab[name]["chi2_exact"]))))
    center = T - T.mean(); mu = np.exp(-float(true) * center); mu *= Y.sum() / mu.sum()
    se = float(1 / np.sqrt(np.sum(mu * (center - np.sum(mu * center) / mu.sum()) ** 2)))
    say("  Poisson slope %.6f, standard error %.6f" % (float(true), se))
    for method, use, z in (("drop zeros", Y > 0, Y), ("add 1", Y >= 0, Y + 1), ("add 0.5", Y >= 0, Y + 0.5)):
        slope = -np.polyfit(center[use], np.log(z[use]), 1)[0]
        say("  trend line, %-10s %.6f  difference %+.1f %%  = %+.2f standard errors" % (method, slope, 100 * (slope / float(true) - 1), (slope - float(true)) / se))
say(""); say((folder / "SIMULATION.tsv").read_text().rstrip())
worst = 99.0; answered = 0
for row in (folder / "SIM_NEWTON.tsv").read_text().split("\n")[:-1]:
    name, value = row.split("\t"); exact = lab[name]["lambda_exact"]
    if exact: answered += 1; worst = min(worst, digits(m.mpf(value), mp(F(exact))))
say("Simulated series run by Laboratory: %d answered; the fast solver agrees with it to at least %.1f digits" % (answered, worst))

say(""); say("===== C. TIMES FAR FROM ZERO, REPAIRED =====")
for name, c in cases.items():
    if c["group"] != "C_RAW": continue
    fixed, step = c["partner"], F(c["step"]); true = reference(name)
    if digits(reference(fixed) / mp(step), true) < 60: sys.exit("STOP: repair changes the answer " + name)
    say(""); say("%s -> %s  true lambda %s" % (name, fixed, m.nstr(true, 15)))
    def show(value, scale): return "no number" if value is None else "%.1f digits" % digits(value / scale, true)
    def lab_value(n): return mp(F(lab[n]["lambda_exact"])) if lab[n]["lambda_exact"] else None
    say("  %-15s before: %-14s after: %s" % ("Laboratory", show(lab_value(name), 1), show(lab_value(fixed), mp(step))))
    for tool in sorted({k[0] for k in others[name]}):
        for setting in ("default", "strict"):
            a, b = others[name][tool, setting], others[fixed][tool, setting]
            def number(r): return None if text(r) == "no number" else m.mpf(r["lambda"])
            say("  %-15s before: %-14s after: %-14s %s; before: %s" % (tool, show(number(a), 1), show(number(b), mp(step)), setting,
                "no number" if number(a) is None else text(a).split("(", 1)[1][:-1]))
Path(sys.argv[5]).write_text("\n".join(lines) + "\n"); print("\n".join(lines))
