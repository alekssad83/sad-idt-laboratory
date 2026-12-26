#!/usr/bin/env python3
"""E8: the test of all intervals together, made after the comparison. Usage: python joint_test.py results/e8-2026-12-23
The n decays of 2026 are multinomial with the shares p predicted by lambda of 2022. The uncertainty of lambda is added to
the covariance: V = n (diag p - p p') + n^2 var(lambda) p' p'^T, with p' = dp/dlambda. (y - n p)' V^- (y - n p) is compared
with chi-square, number of intervals minus 1. Added on 2026-12-26, because the release gave the two p values without their method."""
import json, sys
from pathlib import Path
import numpy as np
from scipy.optimize import brentq
from scipy.stats import chi2

for window in ("MAIN", "WIDE"):
    old, new = (json.loads((Path(sys.argv[1]) / ("Y%d_%s.job.json" % (year, window))).read_text())["input"] for year in (2022, 2026))
    t = np.array([float(v) for v in old["t"]]); y0, y = np.array(old["y"]), np.array(new["y"]); n = y.sum()
    share = lambda l: np.exp(-l * (t - t[0])) / np.exp(-l * (t - t[0])).sum()
    lam = brentq(lambda l: (t * share(l)).sum() - (t * y0).sum() / y0.sum(), -5, 5, xtol=1e-15); p = share(lam); mean = (t * p).sum(); var = 1 / (y0.sum() * ((t * t * p).sum() - mean ** 2)); slope = -p * (t - mean)
    V = n * (np.diag(p) - np.outer(p, p)) + n ** 2 * var * np.outer(slope, slope); d = (y - n * p)[:-1]; q = d @ np.linalg.solve(V[:-1, :-1], d)
    print("%s: lambda 2022 = %.6f, statistic %.4f with %d degrees of freedom, p = %.4f" % (window, lam, q, len(t) - 1, chi2.sf(q, len(t) - 1)))
