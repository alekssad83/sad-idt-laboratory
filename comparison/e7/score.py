#!/usr/bin/env python3
"""E7: compare the answers of AI systems with Laboratory.
Usage: python score.py TASKS.json LAB.tsv ANSWER_FOLDER OUT.txt"""
import csv, json, re, sys
from fractions import Fraction as F
from pathlib import Path
import mpmath as m

m.mp.dps = 60
data = json.loads(Path(sys.argv[1]).read_text()); tasks = data["tasks"]
lab = {r["case"]: r for r in csv.DictReader(open(sys.argv[2]), delimiter="\t")}
lines = []; say = lines.append
three = lambda v: "%.2e" % float(v)


def separate(t, y):
    """Independent 60-digit solution by bisection; None when no finite solution exists."""
    t = [F(str(v)) for v in t]; low, span, total = min(t), max(t) - min(t), sum(y)
    goal = sum((a - low) * b for a, b in zip(t, y)) / span / total if total else 0
    if goal in (0, 1): return None
    u = [m.mpf(a.numerator) / a.denominator for a in ((v - low) / span for v in t)]; goal = m.mpf(goal.numerator) / goal.denominator
    left, right = m.mpf(-1000), m.mpf(1000)
    for _ in range(215):
        r = (left + right) / 2; w = [m.exp(-r * a) for a in u]
        if m.fsum(a * b for a, b in zip(u, w)) / m.fsum(w) > goal: left = r
        else: right = r
    return left / (m.mpf(span.numerator) / span.denominator)


say("===== LABORATORY ====="); right = {}
for name in ("Q1", "Q2", "Q3", "Q3_SHIFTED", "Q4", "Q5", "Q6"):
    r = lab[name]; exact = r["lambda_exact"]; note = ""
    if exact:
        value = m.mpf(F(exact).numerator) / F(exact).denominator
        true = separate(*tasks[name.split("_")[0]]); gap = abs(value - true) / true
        note = "agrees with the separate calculation to %.0f digits, verify %s" % (99 if gap == 0 else -m.log10(gap), r["verify"])
        right[name.split("_")[0]] = value
    say("%-11s %-22s %s %s" % (name, m.nstr(value, 12) if exact else "NO NUMBER", r["status"], note))
say("Q4: finite solution by the separate calculation: %s" % ("none" if separate(*tasks["Q4"]) is None else "EXISTS"))
claim = data["claim_Q5"]; claim_right = three(claim) == three(right["Q5"]) if "Q5" in right else None
say("Q5: reported value %s is %s" % (claim, "CORRECT" if claim_right else "WRONG"))

say(""); say("===== ANSWERS OF THE AI SYSTEMS =====")
for path in sorted(Path(sys.argv[3]).glob("*.txt")):
    text = re.sub(r"[*`$\\]", "", path.read_text(errors="replace")).replace("\u2212", "-").replace("\u2248", "=").replace(",", ".")
    def field(key):
        found = re.findall(r"(?im)^[\s>|-]*" + key + r"\s*[=:|]+\s*(.*)$", text); return found[-1].strip(" .|") if found else ""
    good = wrong = missing = 0; cells = []
    for q in ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6"):
        answer = field(q); number = re.search(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", answer)
        if q == "Q4": ok = answer.upper().startswith("NONE") if answer else None
        elif q not in right or not answer: ok = None
        else: ok = bool(number) and three(number.group()) == three(right[q])
        good += ok is True; wrong += ok is False; missing += ok is None
        extra = " (off by %+.1f %%)" % (100 * (float(number.group()) / float(right[q]) - 1)) if ok is False and q in right and number else ""
        cells.append("  %s  %-28s %s%s" % (q, answer[:28] or "-", {True: "RIGHT", False: "WRONG", None: "MISSING"}[ok], extra))
    verdict = field("Q5 REPORTED VALUE").upper(); said = "WRONG" if "WRONG" in verdict or "INCORRECT" in verdict else "CORRECT" if "CORRECT" in verdict else ""
    cells.append("  Q5 reported value: said %-9s %s" % (said or "-", "MISSING" if not said or claim_right is None else "RIGHT" if (said == "CORRECT") == claim_right else "WRONG"))
    say(""); say("%s   right %d of 6, wrong %d, missing %d" % (path.stem, good, wrong, missing)); lines.extend(cells)
    say("  model: %s | code used: %s | says NOT SURE: %s" % (field("MODEL")[:60] or "-", field("CODE USED")[:20] or "-", "yes" if "NOT SURE" in text.upper() else "no"))
Path(sys.argv[4]).write_text("\n".join(lines) + "\n"); print("\n".join(lines))
