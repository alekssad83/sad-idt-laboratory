#!/usr/bin/env python3
"""An exact lower limit for lambda when Laboratory reports NO_FINITE_MLE and all events lie at the first time.
Usage: python lower_limit.py JOB.json REFUSAL.json     one job
       python lower_limit.py --simulate               error rate in six plans"""
import base64, json, math, sys
from fractions import Fraction


def limit(t, y, alpha=0.025):
    """lambda with P(all events at the first time | total) = alpha; None if this case does not apply or no limit exists."""
    first, total = min(t), sum(y)
    if not total or any(b for a, b in zip(t, y) if a != first): return None
    gaps = [float(a - first) for a in t]; n0 = gaps.count(0.0); goal = n0 * alpha ** (-1 / total)
    if len(gaps) == n0: return None
    f = lambda r: sum(math.exp(-r * g) for g in gaps) - goal     # falls with r; may be negative-lambda if few events
    low, high = -1.0, 1.0
    while f(low) < 0: low *= 2
    while f(high) > 0: high *= 2
    for _ in range(200):
        r = (low + high) / 2
        if f(r) > 0: low = r
        else: high = r
    return (low + high) / 2


if sys.argv[1] == "--simulate":
    import numpy as np
    random = np.random.default_rng(20261225)
    print("plan (A, lambda, times)      series   limit given   limit wrong, % of all series")
    for A, lam, n in ((3, 1.0, 6), (3, 2.0, 6), (6, 1.5, 6), (6, 3.0, 4), (12, 2.0, 8), (12, 4.0, 3)):
        t = np.arange(n); y = random.poisson(A * np.exp(-lam * t), (20000, n)); only = (y[:, 0] > 0) & (y[:, 1:].sum(1) == 0)
        table = {int(s): limit(list(map(int, t)), [int(s)] + [0] * (n - 1)) for s in np.unique(y[only, 0])}
        wrong = sum(table[int(s)] > lam for s in y[only, 0])
        print("A=%-3d lambda=%.1f n=%d %12d %12d %14.2f" % (A, lam, n, len(y), only.sum(), 100 * wrong / len(y)))
else:
    job = json.load(open(sys.argv[1]))["input"]; answer = json.load(open(sys.argv[2])); status = None
    for part in answer.get("transport_evidence") or []:
        if part.get("role") == "HP":
            status = json.loads(base64.b64decode(part["stdout"]["data_base64"]))["result"]["primary_50"]["status"]
    value = limit([Fraction(v) for v in job["t"]], job["y"]) if status == "NO_FINITE_MLE" else None
    print("%s: Laboratory core says %s; " % (job["case_id"], status) + ("no limit calculated" if value is None else
          "lambda is at least %.4f (95 %% interval, lower end); 1 - exp(-lambda) is at least %.2f %%" % (value, 100 * (1 - math.exp(-value)))))
