#!/usr/bin/env python3
"""E6: Python programs on the E6 tables, default and strict settings. Usage: python others.py CASE_FOLDER OUT.tsv"""
import csv, math, sys, warnings
from pathlib import Path
import numpy as np


def nll(p, t, y):
    eta = p[0] - p[1] * t
    return float(np.sum(np.exp(eta) - y * eta))


def begin(t, y):
    # Same start for SciPy and iminuit: straight line through ln y of the non-zero counts, otherwise a flat line.
    use = y > 0
    if len(set(t[use])) > 1:
        slope, level = np.polyfit(t[use], np.log(y[use]), 1)
        return [float(level), float(-slope)]
    return [math.log(max(float(np.mean(y)), 1e-3)), 0.0]


def statsmodels(t, y, strict):
    import statsmodels.api as sm
    model = sm.GLM(y, np.column_stack([np.ones_like(t), -t]), family=sm.families.Poisson())
    fit = model.fit(tol=1e-14, maxiter=200) if strict else model.fit()
    return fit.params[1], fit.converged


def scipy_minimize(t, y, strict):
    from scipy.optimize import minimize
    fit = minimize(nll, begin(t, y), args=(t, y), **({"options": {"gtol": 1e-12, "maxiter": 2000}} if strict else {}))
    return fit.x[1], fit.success


def iminuit(t, y, strict):
    from iminuit import Minuit
    fit = Minuit(lambda p: nll(p, t, y), begin(t, y)); fit.errordef = Minuit.LIKELIHOOD
    if strict:
        fit.strategy = 2; fit.tol = 1e-8
    fit.migrad()
    return fit.values[1], fit.valid


def sklearn(t, y, strict):
    from sklearn.linear_model import PoissonRegressor
    extra = {"solver": "newton-cholesky", "tol": 1e-14, "max_iter": 1000} if strict else {}
    fit = PoissonRegressor(alpha=0, **extra).fit(-t[:, None], y)
    return fit.coef_[0], True      # this program has no success flag; it warns instead


rows = ["case\ttool\tsetting\tlambda\tsays_ok\twarnings\terror"]
for path in sorted(Path(sys.argv[1]).glob("*.csv")):
    table = list(csv.DictReader(open(path)))
    t = np.array([float(r["t"]) for r in table]); y = np.array([float(r["y"]) for r in table])
    for tool in (statsmodels, scipy_minimize, iminuit, sklearn):
        for strict in (False, True):
            with warnings.catch_warnings(record=True) as seen:
                warnings.simplefilter("always")
                try:
                    value, ok = tool(t, y, strict); cells = [repr(float(value)), str(bool(ok))]; error = ""
                except Exception as problem:
                    cells = ["", "False"]; error = " ".join(("%s: %s" % (type(problem).__name__, problem)).split())[:160]
            names = sorted({w.category.__name__ + ": " + " ".join(str(w.message).split())[:90] for w in seen
                            if not issubclass(w.category, (DeprecationWarning, FutureWarning))})
            rows.append("\t".join([path.stem, tool.__name__, "strict" if strict else "default"] + cells + [" | ".join(names), error]))
Path(sys.argv[2]).write_text("\n".join(rows) + "\n")
