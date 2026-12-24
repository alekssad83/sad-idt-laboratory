#!/usr/bin/env python3
"""E11 judge. Usage: python judge.py CASE_FOLDER PAIR.tsv FACTORS.tsv LAB.tsv OUT.txt"""
import csv, statistics, sys
import mpmath as m
m.mp.dps = 70
cases, pair, factors, lab, out = sys.argv[1:]
read = lambda f: list(csv.DictReader(open(f), delimiter="\t", quoting=csv.QUOTE_NONE))
truth = read(cases + "/TRUTH.tsv"); P = {x["case"]: x for x in read(pair)}; L = {x["case"]: x for x in read(lab)}; lines = []


def say(*a): lines.append(" ".join(map(str, a))); print(lines[-1])
def digits(text, true):
    if not text: return None
    true = m.mpf(true); gap = abs(m.mpf(text) - true) / abs(true)
    return 60.0 if gap == 0 else max(0.0, float(-m.log10(gap)))
def package(x, way="default"): return {"TRUE": "no", "FALSE": "yes"}.get(x[way + "_outcome"], "?")
def laboratory(x):
    if x["status"] == "ORDINARY_PASS": return "yes"
    return {"NO_FINITE_MLE": "no", "NONIDENTIFIABLE_ALL_ZERO": "no", "OK": "yes"}.get(x["first_core"], "?")


families = list(dict.fromkeys(x["family"] for x in truth))
say("1. Does a finite estimate exist? right / wrong / no answer")
say("%-15s %-8s %-18s %-18s" % ("family", "exists", "detectseparation", "Laboratory"))
wrong = {}; total = {"package": [0, 0, 0], "lab": [0, 0, 0]}
for f in families:
    for e in ("yes", "no"):
        rows = [x for x in truth if x["family"] == f and x["exists"] == e]; cell = {}
        for who, ask in (("package", lambda n: package(P[n])), ("lab", lambda n: laboratory(L[n]))):
            got = [ask(x["case"]) for x in rows]; c = [got.count(e), sum(g not in (e, "?") for g in got), got.count("?")]
            cell[who] = c; total[who] = [a + b for a, b in zip(total[who], c)]
            wrong[f, e, who] = [x["case"] for x, g in zip(rows, got) if g not in (e, "?")]
        say("%-15s %-8s %-18s %-18s" % (f, e, " / ".join(map(str, cell["package"])), " / ".join(map(str, cell["lab"]))))
say("%-15s %-8s %-18s %-18s" % ("all", "", " / ".join(map(str, total["package"])), " / ".join(map(str, total["lab"]))))
say(); say("The other two methods of the package, wrong answers:", {w: sum(package(P[x["case"]], w) not in (x["exists"], "?") for x in truth) for w in ("lp_primal", "lp_dual")},
    "no answer:", {w: sum(package(P[x["case"]], w) == "?" for x in truth) for w in ("lp_primal", "lp_dual")})

say(); say("2. Tables without an estimate for which the package says that one exists")
for x in truth:
    if x["case"] in wrong[x["family"], x["exists"], "package"]:
        p = P[x["case"]]; say("%-14s truth=%s S=%-10s time column: %-18s glm: lambda=%s converged=%s %s" % (x["case"], x["exists"], x["S"], p["default_time_class"], p["glm_lambda"], p["glm_converged"], p["glm_notes"][:70]))
rule = [x for x in truth if x["exists"] == "no"]
say("Set by set, the wrong answers are exactly the tables with S <= 1e-4:", sorted(x["case"] for x in rule if float(x["S"]) <= 1e-4) == sorted(c for f in families for c in wrong[f, "no", "package"]))
fooled = [x["case"] for x in rule if package(P[x["case"]]) == "yes" and P[x["case"]]["glm_converged"] == "TRUE" and P[x["case"]]["glm_lambda"]]
say("Pair prints a lambda that does not exist, and glm reports convergence:", len(fooled), "of", len(rule), "; without any warning:", sum(not P[c]["glm_notes"] for c in fooled))
say("Laboratory prints a lambda that does not exist:", sum(L[x["case"]]["status"] == "ORDINARY_PASS" for x in rule), "of", len(rule))

say(); say("3. The number lambda, tables with an estimate: correct digits, smallest / median")
say("%-15s %-16s %-16s %-24s" % ("family", "glm default", "glm strict", "Laboratory (passed)")); D = {}
for f in families:
    rows = [x for x in truth if x["family"] == f and x["exists"] == "yes"]; text = []
    for k in ("glm_lambda", "strict_lambda"):
        got = [digits(P[x["case"]][k], x["lambda"]) for x in rows]; D[f, k] = [g for g in got if g is not None]
        text.append("%.1f / %.1f" % (min(D[f, k]), statistics.median(D[f, k])) + ("" if None not in got else " (%d)" % len(D[f, k])) if D[f, k] else "no number")
    got = [digits(L[x["case"]]["lambda_exact"], x["lambda"]) for x in rows if L[x["case"]]["status"] == "ORDINARY_PASS"]; D[f, "lab"] = got
    text.append("%.1f / %.1f (%d of 12)" % (min(got), statistics.median(got), len(got)) if got else "refused all 12"); say("%-15s %-16s %-16s %-24s" % (f, *text))

say(); say("4. Unusable inputs"); given = 0; labgiven = 0
for c in sorted(L):
    if c.startswith("bad-"):
        p = P[c]; given += bool(p["glm_lambda"]); labgiven += L[c]["status"] == "ORDINARY_PASS"
        say("%-17s Laboratory: %-22s package: %-6s glm: lambda=%s converged=%s %s" % (c, L[c]["status"], p["default_outcome"], p["glm_lambda"] or "-", p["glm_converged"], p["glm_notes"][:60]))

say(); say("5. Several factors (the package alone)"); K = read(factors)
for k in K: say("%-30s infinite=%s answer=%s" % (k["problem"], k["truth_infinite"], k["answer"]))
speed = statistics.median(float(P[x["case"]]["seconds"]) for x in truth), statistics.median(float(L[x["case"]]["seconds"]) for x in truth)
say(); say("6. Median seconds per table, on different machines: pair %.3f, Laboratory %.1f" % speed)

S = {x["case"]: float(x["S"]) for x in truth}; W = lambda f, e="no": wrong[f, e, "package"]; none = lambda f: [x["case"] for x in truth if x["family"] == f and x["exists"] == "no"]
right = lambda f: all(package(P[x["case"]]) == x["exists"] for x in truth if x["family"] == f)
shifted = [f for f in families if f.endswith("_shifted")]; small = [d for f in ("small",) for d in D[f, "glm_lambda"]]
checks = [("H11.1", all(right(f) for f in ("small", "edge", "bigcounts", "microstep", "year"))),
    ("H11.2", sorted(W("mjd")) == sorted(c for c in none("mjd") if S[c] <= 1e-4) and len(W("mjd")) > 0),
    ("H11.3", len(W("jd")) == 12), ("H11.4", len(W("unix")) == 12 and all(P[c]["default_time_class"] == "aliased" for c in none("unix"))),
    ("H11.5", all(right(f) for f in shifted)),
    ("H11.6", total["lab"][1] == 0 and all(laboratory(L[x["case"]]) == "no" for x in rule)),
    ("H11.7", not any(D[f, "lab"] for f in ("mjd", "jd", "unix"))),
    ("H11.8", all(len(D[f, "lab"]) == 12 and min(D[f, "lab"]) >= 40 for f in shifted)),
    ("H11.9", statistics.median(small) < 13 and statistics.median(D["small", "strict_lambda"]) >= 14),
    ("H11.10", labgiven == 0 and given >= 1), ("H11.11", len(K) == 5 and all(k["truth_infinite"] == k["answer"] for k in K)), ("H11.12", speed[0] < speed[1])]
say(); say("Expectations:"); [say(n, "yes" if ok else "NO") for n, ok in checks]; say("%d of %d as expected" % (sum(ok for _, ok in checks), len(checks)))
open(out, "w").write("\n".join(lines) + "\n")
