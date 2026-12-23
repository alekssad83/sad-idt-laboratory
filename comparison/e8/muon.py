#!/usr/bin/env python3
"""E8 part A. Usage:
python muon.py jobs NAME NEW_JOB_FOLDER DATA_FILES...
python muon.py predict LAB_2022.tsv JOBS_2022 OUT.json
python muon.py compare PREDICTION.json LAB_2022.tsv LAB_2026.tsv JOBS_2022 JOBS_2026 OUT.txt"""
import csv, json, sys
from fractions import Fraction
from pathlib import Path
import numpy as np

PLANS = {"MAIN": (2600, 12), "WIDE": (1000, 14)}      # start in ns, number of bins of 500 ns
KNOWN = 2.197


def lab(path):
    return {r["case"]: r for r in csv.DictReader(open(path), delimiter="\t")}


def rate(row):
    return float(Fraction(row["lambda_exact"])) if row["lambda_exact"] else None


def counts(folder, plan):
    d = json.loads(next(Path(folder).glob("*_%s.job.json" % plan)).read_text())["input"]
    return np.array([float(v) for v in d["t"]]), np.array(d["y"], float)


def share(lam, t):
    w = np.exp(-lam * (t - t[0])); return w / w.sum()


def error(lam, t, n, flat=0.0):
    """Standard error of lambda from the Fisher information for n decays plus a known flat background per bin."""
    m = n * share(lam, t); mean = np.sum(m * t) / m.sum()
    if not flat: return 1 / np.sqrt(np.sum(m * (t - mean) ** 2))
    g = np.array([m / n, -m * (t - mean)]); return np.sqrt(np.linalg.inv((g / (m + flat)) @ g.T)[1, 1])


def with_background(t, y, flat):
    from scipy.optimize import minimize
    def f(p):
        mu = np.exp(p[0] - p[1] * (t - t[0])) + flat; return np.sum(mu - y * np.log(mu))
    r = minimize(f, [np.log(max(y[0] - flat, 1)), 0.45], method="Nelder-Mead", options={"xatol": 1e-10, "fatol": 1e-10, "maxiter": 20000})
    return r.x[1], float(np.sum(np.exp(r.x[0] - r.x[1] * (t - t[0]))))


if sys.argv[1] == "jobs":
    name, out = sys.argv[2], Path(sys.argv[3]); out.mkdir()
    times = np.array([int(line.split()[0]) for f in sys.argv[4:] for line in open(f) if line.strip()])
    late = int(np.sum((times >= 12000) & (times < 20000)))
    (out / "LATE.json").write_text(json.dumps({"rows": len(times), "below_20000": int(np.sum(times < 20000)), "from_12000_to_20000": late}))
    for plan, (start, bins) in PLANS.items():
        y = [int(np.sum((times >= start + 500 * i) & (times < start + 500 * (i + 1)))) for i in range(bins)]
        t = ["%.2f" % ((start + 500 * i + 250) / 1000) for i in range(bins)]
        (out / ("%s_%s.job.json" % (name, plan))).write_text(json.dumps({"format_version": "1.0", "instrument_id": "k9-hp-v0.4",
            "input": {"case_id": "E8-%s-%s" % (name, plan), "metadata": {"t_unit": "us"}, "t": t, "y": y}}))
        print(name, plan, "decays", sum(y), "counts", y)

elif sys.argv[1] == "predict":
    results = lab(sys.argv[2]); answer = {}; random = np.random.default_rng(20261223)
    for plan in PLANS:
        t, y = counts(sys.argv[3], plan); lam = rate(results["Y2022_" + plan])
        if lam is None: sys.exit("STOP: Laboratory gave no lambda for 2022 " + plan)
        se = error(lam, t, y.sum())
        answer[plan] = {"lambda_2022": lam, "standard_error": se, "lifetime_2022": 1 / lam, "share": share(lam, t).tolist(),
                        "simulated_lambda": random.normal(lam, se, 20000).tolist()}
        print("%s  lambda %.5f +- %.5f per us, lifetime %.3f us" % (plan, lam, se, 1 / lam))
        for a, b in zip(t, answer[plan]["share"]): print("   bin %.1f-%.1f us: predicted share %.2f %%" % (a - .25, a + .25, 100 * b))
    Path(sys.argv[4]).write_text(json.dumps(answer))

else:
    prediction = json.loads(Path(sys.argv[2]).read_text()); first, second = lab(sys.argv[3]), lab(sys.argv[4]); lines = []; say = lines.append
    random = np.random.default_rng(20261224)
    say("===== A. MUON DECAY: 2022 DATA PREDICT 2026 DATA =====")
    for plan, (start, bins) in PLANS.items():
        p = prediction[plan]; (t, old), (t, new) = counts(sys.argv[5], plan), counts(sys.argv[6], plan); n = int(new.sum())
        draws = np.array([random.multinomial(n, share(v, t)) for v in p["simulated_lambda"]])
        low, high = np.percentile(draws, [2.5, 97.5], axis=0); inside = (new >= low) & (new <= high)
        say(""); say("%s window %.1f-%.1f us, decays: 2022 %d, 2026 %d" % (plan, start / 1000, start / 1000 + bins / 2, old.sum(), n))
        say("   time, us    predicted   95 % band      observed")
        for i in range(bins):
            say("   %4.1f-%4.1f  %9.1f   %5.0f - %-5.0f  %7d   %s" % (t[i] - .25, t[i] + .25, n * p["share"][i], low[i], high[i], new[i], "inside" if inside[i] else "OUTSIDE"))
        say("   inside the band: %d of %d" % (inside.sum(), bins))
        a, b = first["Y2022_" + plan], second["Y2026_" + plan]; la, lb = rate(a), rate(b)
        for year, r, lam, y, folder in ((2022, a, la, old, sys.argv[5]), (2026, b, lb, new, sys.argv[6])):
            if lam is None: say("   %d: Laboratory gave no lambda (%s)" % (year, r["status"])); continue
            se = error(lam, t, y.sum())
            say("   %d Laboratory: lambda %.6f +- %.6f, lifetime %.3f +- %.3f us, chi2/(n-2) %.2f, verify %s" % (year, lam, se, 1 / lam, se / lam ** 2, float(Fraction(r["chi2_exact"])), r["verify"]))
            flat = json.loads((Path(folder) / "LATE.json").read_text())["from_12000_to_20000"] / 16
            fit, muons = with_background(t, y, flat); fe = error(fit, t, muons, flat)
            say("        with %.2f background counts per bin (separate fit): lifetime %.3f +- %.3f us, %+.1f standard errors from %.3f" % (flat, 1 / fit, fe / fit ** 2, (1 / fit - KNOWN) / (fe / fit ** 2), KNOWN))
        if la and lb: say("   difference of lambda 2026 - 2022: %+.2f standard errors" % ((lb - la) / np.hypot(error(la, t, old.sum()), error(lb, t, n))))
    Path(sys.argv[7]).write_text("\n".join(lines) + "\n"); print("\n".join(lines))
