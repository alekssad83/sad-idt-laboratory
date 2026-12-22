#!/usr/bin/env python3
"""E5: Python programs with the strict settings fixed in PROTOCOL_E4_E5.md.
Usage: python strict_tools.py CRD_FOLDER OUT.tsv"""
import json, sys, warnings
from pathlib import Path
import mpmath
import numpy as np


def start(t, y):
    use = y > 0
    slope, level = np.polyfit(t[use], np.log(y[use]), 1, w=np.sqrt(y[use]))
    return np.array([level, -slope])


def score(p, t, y):
    m = np.exp(p[0] - p[1] * t)
    return np.array([np.sum(m - y), np.sum(t * (y - m))])


def slopes(p, t, y):
    m = np.exp(p[0] - p[1] * t)
    return np.array([[np.sum(m), -np.sum(t * m)], [-np.sum(t * m), np.sum(t * t * m)]])


def use_statsmodels(t, y, *_):
    import statsmodels.api as sm
    fit = sm.GLM(y, np.column_stack([np.ones_like(t), -t]), family=sm.families.Poisson()).fit(tol=1e-14, maxiter=200)
    return repr(float(fit.params[1])), "converged=%s" % fit.converged


def use_scipy(t, y, *_):
    from scipy.optimize import root
    fit = root(score, start(t, y), args=(t, y), jac=slopes, tol=1e-14)
    return repr(float(fit.x[1])), "success=%s" % fit.success


def use_iminuit(t, y, *_):
    from iminuit import Minuit
    fit = Minuit(lambda p: float(np.sum(np.exp(p[0] - p[1] * t) - y * (p[0] - p[1] * t))), start(t, y),
                 grad=lambda p: score(p, t, y))
    fit.errordef = Minuit.LIKELIHOOD; fit.strategy = 2; fit.tol = 1e-8
    fit.migrad()
    return repr(float(fit.values[1])), "valid=%s" % fit.valid


def use_sklearn(t, y, *_):
    from sklearn.linear_model import PoissonRegressor
    fit = PoissonRegressor(alpha=0, solver="newton-cholesky", tol=1e-14, max_iter=1000).fit(-t[:, None], y)
    return repr(float(fit.coef_[0])), "iterations=%s" % fit.n_iter_


def use_mpmath(t, y, t_text, y_int):
    first = start(t, y)[1]
    with mpmath.workdps(60):
        T, Y = [mpmath.mpf(v) for v in t_text], [mpmath.mpf(v) for v in y_int]
        low, total = min(T), mpmath.fsum(Y)
        mean = mpmath.fsum(a * b for a, b in zip(T, Y)) / total - low

        def equation(rate):
            weights = [mpmath.exp(-rate * (a - low)) for a in T]
            return mpmath.fsum((a - low) * w for a, w in zip(T, weights)) / mpmath.fsum(weights) - mean
        rate = mpmath.findroot(equation, mpmath.mpf(float(first)))
        return mpmath.nstr(rate, 55), "ok"


rows = ["case\ttool\tstatus\tlambda\tflags\terror"]
for path in sorted(Path(sys.argv[1]).glob("*.job.json")):
    data = json.loads(path.read_text())["input"]
    t = np.array([float(v) for v in data["t"]]); y = np.array([float(str(v)) for v in data["y"]])
    for name, tool in (("statsmodels", use_statsmodels), ("scipy_root", use_scipy), ("iminuit", use_iminuit),
                       ("sklearn", use_sklearn), ("mpmath_60", use_mpmath)):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                value, flags = tool(t, y, data["t"], data["y"]); row = [data["case_id"], name, "OK", value, flags, ""]
            except Exception as problem:
                row = [data["case_id"], name, "ERROR", "", "", " ".join(("%s: %s" % (type(problem).__name__, problem)).split())[:200]]
        rows.append("\t".join(row))
Path(sys.argv[2]).write_text("\n".join(rows) + "\n")
