#!/usr/bin/env python3
"""E11 tables, jobs and the truth. Usage: python make_cases.py NEW_FOLDER SEED"""
import json, math, random, sys
from fractions import Fraction as F
from pathlib import Path
import mpmath as m

m.mp.dps = 60
out = Path(sys.argv[1]); out.mkdir(); r = random.Random(int(sys.argv[2]))
START = {"small": lambda: 0, "edge": lambda: 0, "bigcounts": lambda: 0, "microstep": lambda: 0, "year": lambda: r.randint(1990, 2015),
         "mjd": lambda: r.randint(60000, 61000), "jd": lambda: r.randint(2460000, 2461000), "unix": lambda: 1760000000 + r.randint(0, 10 ** 6)}


def draw(mu):
    if mu > 400: return max(0, round(r.gauss(mu, math.sqrt(mu))))
    k, p, stop = 0, r.random(), math.exp(-mu)
    while p > stop: k += 1; p *= r.random()
    return k


def exists(t, y):
    """A finite estimate exists unless all events lie at the first or all at the last time."""
    used = {a for a, b in zip(t, y) if b}
    return len(used) > 0 and used != {min(t)} and used != {max(t)}


def solve(t, y):
    """lambda with 60 digits: weighted mean time equals the mean time of the model."""
    base = min(t); s = [m.mpf((a - base).numerator) / (a - base).denominator for a in t]; n = sum(y)
    mean = m.fsum(a * b for a, b in zip(s, y)) / n; top = max(s)
    def gap(x):
        w = [m.exp(-x * a / top) for a in s]
        return m.fsum(a * b for a, b in zip(s, w)) / m.fsum(w) - mean
    lo, hi = m.mpf(-1), m.mpf(1)
    while gap(lo) < 0: lo *= 2
    while gap(hi) > 0: hi *= 2
    for _ in range(230):
        mid = (lo + hi) / 2
        if gap(mid) > 0: lo = mid
        else: hi = mid
    return (lo + hi) / 2 / top


def text(v):
    if v.denominator == 1: return str(v.numerator)
    return "%d.%06d" % divmod(int(v * 10 ** 6), 10 ** 6)


def save(name, t, y):
    (out / (name + ".csv")).write_text("t,y\n" + "".join("%s,%s\n" % p for p in zip(t, y)))
    (out / (name + ".job.json")).write_text(json.dumps({"format_version": "1.0", "instrument_id": "k9-hp-v0.4",
        "input": {"case_id": "E11-" + name, "metadata": {"t_unit": "1"}, "t": list(t), "y": list(y)}}))


truth = ["case\tfamily\texists\tlambda\tS"]
for family, start in START.items():
    for k in range(24):
        want = k % 2 == 0; step = F(1, 10 ** 6) if family == "microstep" else F(1)
        while True:
            n = 4 if k < 4 else r.randint(4, 14); first = start(); t = [first + i * step for i in range(n)]
            if not want: y = [r.randint(1, 10 ** (15 if family == "bigcounts" else 9 if family == "edge" else 3))] + [0] * (n - 1)
            elif family == "edge": y = [r.randint(1, 10 ** 6)] + [0] * (n - 1); y[r.randint(1, n - 1)] = 1
            else:
                size = r.uniform(1e14, 9e14) if family == "bigcounts" else r.uniform(20, 2000); rate = r.uniform(.05, .8)
                y = [draw(size * math.exp(-rate * i)) for i in range(n)]
            if exists(t, y) != want: continue
            lam = solve(t, y) if want else None
            if want and lam <= 0: continue
            break
        top = max(t); S = float(sum(a - t[0] for a in t) / top)
        name = "%s-%02d" % (family, k + 1); forms = [("", t)]
        if family in ("year", "mjd", "jd", "unix"): forms.append(("_shifted", [a - t[0] for a in t]))
        for suffix, tt in forms:
            full = name.replace(family, family + suffix); save(full, [text(a) for a in tt], y)
            truth.append("%s\t%s\t%s\t%s\t%.6g" % (full, family + suffix, "yes" if want else "no", m.nstr(lam, 50) if want else "",
                                                 float(sum(a - tt[0] for a in tt) / max(tt))))
(out / "TRUTH.tsv").write_text("\n".join(truth) + "\n")

bad = {"negative": (["0", "1", "2", "3"], ["9", "-5", "2", "1"]), "fractional": (["0", "1", "2", "3"], ["9", "4.5", "2", "1"]),
       "missing": (["0", "1", "2", "3"], ["9", "NA", "2", "1"]), "infinite": (["0", "1", "2", "3"], ["9", "Inf", "2", "1"]),
       "text": (["0", "1", "2", "3"], ["9", "4a", "2", "1"]), "empty": ([], []), "one_point": (["0"], ["9"]),
       "all_zero": (["0", "1", "2", "3"], ["0"] * 4), "equal_times": (["2"] * 4, ["9", "4", "2", "1"])}
for name, (t, y) in bad.items():
    name = "bad-" + name
    (out / (name + ".csv")).write_text("t,y\n" + "".join("%s,%s\n" % p for p in zip(t, y)))
    raw = ",".join({"NA": "NaN", "Inf": "Infinity", "4a": '"4a"'}.get(v, v) for v in y)
    (out / (name + ".job.json")).write_text('{"format_version":"1.0","instrument_id":"k9-hp-v0.4","input":{"case_id":"E11-%s","metadata":{"t_unit":"1"},"t":%s,"y":[%s]}}'
                                          % (name, json.dumps(t), raw))
print(len(truth) - 1, "tables,", len(bad), "unusable inputs")
