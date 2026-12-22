#!/usr/bin/env python3
"""compare_e2_001.py — E2: зависимость ответа от выбора метода (симуляция), протокол E1–E3 v0.1, раздел 5.
Три схемы × 1000 повторов; зёрна 20261202000 + 1000·номер_схемы + номер_повтора.
Методы: правдоподобие (statsmodels GLM); МНК без весов; χ² Неймана (σ = √max(y,1)); прямая по ln y без весов
(только y > 0); прямая по ln y с весами y (np.polyfit с w = √y, то есть вес квадрата невязки = y).
Запуск: python compare_e2_001.py OUT_DIR    Автор: Claude (чат), 2026-12-02.
"""
import sys, os, math, warnings
import numpy as np
from scipy import optimize
import statsmodels.api as sm

OUT = sys.argv[1]; os.makedirs(OUT, exist_ok=True)
DESIGNS = [('D1', 5e5, 0.032, np.arange(0, 181, 15, dtype=float)),
           ('D2', 20.0, 0.15, np.arange(0, 40, dtype=float)),
           ('D3', 1000.0, 0.002, np.arange(0, 21, dtype=float))]
R = 1000

def in_domain(t, y):
    S = y.sum()
    if len(t) < 3 or S <= 0 or len(set(t[y > 0])) < 2: return False
    tby = (t * y).sum() / S
    return t.min() < tby < t.mean()

def est(t, y):
    out = {}
    lam0 = 1.0 / (t.max() - t.min())
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')
        try:
            r = sm.GLM(y, np.column_stack([np.ones_like(t), -t]), family=sm.families.Poisson()).fit()
            out['MLE'] = (r.params[1], r.bse[1])
        except Exception: out['MLE'] = (np.nan, np.nan)
        f = lambda tt, A, l: A * np.exp(-l * tt)
        try: out['LSQ'] = (optimize.curve_fit(f, t, y, p0=[max(y.max(), 1.0), lam0], maxfev=20000)[0][1], np.nan)
        except Exception: out['LSQ'] = (np.nan, np.nan)
        try: out['Neyman'] = (optimize.curve_fit(f, t, y, p0=[max(y.max(), 1.0), lam0], sigma=np.sqrt(np.maximum(y, 1.0)), maxfev=20000)[0][1], np.nan)
        except Exception: out['Neyman'] = (np.nan, np.nan)
        pos = y > 0
        if pos.sum() >= 2 and len(set(t[pos])) >= 2:
            out['LogLin'] = (-np.polyfit(t[pos], np.log(y[pos]), 1)[0], np.nan)
            out['LogLinW'] = (-np.polyfit(t[pos], np.log(y[pos]), 1, w=np.sqrt(y[pos]))[0], np.nan)
        else:
            out['LogLin'] = out['LogLinW'] = (np.nan, np.nan)
    return out

METHODS = ['MLE', 'LSQ', 'Neyman', 'LogLin', 'LogLinW']
raw = open(os.path.join(OUT, 'E2_RAW.tsv'), 'w')
raw.write('design\trep\tseed\tin_domain\t' + '\t'.join(METHODS) + '\tMLE_se\n')
summary = []
for di, (name, A, lam, t) in enumerate(DESIGNS, start=1):
    vals = {m: [] for m in METHODS}; cover = []; excluded = 0
    for k in range(R):
        seed = 20261202000 + 1000 * di + k
        y = np.random.default_rng(seed).poisson(A * np.exp(-lam * t)).astype(float)
        ok = in_domain(t, y)
        if not ok:
            excluded += 1
            raw.write(f'{name}\t{k}\t{seed}\tFalse' + '\t' * (len(METHODS) + 1) + '\n'); continue
        e = est(t, y)
        for m in METHODS: vals[m].append(e[m][0])
        se = e['MLE'][1]
        if np.isfinite(e['MLE'][0]) and np.isfinite(se): cover.append(abs(e['MLE'][0] - lam) <= 1.96 * se)
        raw.write(f'{name}\t{k}\t{seed}\tTrue\t' + '\t'.join(repr(float(e[m][0])) for m in METHODS) + f'\t{float(se)!r}\n')
    for m in METHODS:
        v = np.array(vals[m], dtype=float); good = v[np.isfinite(v)]
        fail = len(v) - len(good)
        bias = good.mean() / lam - 1 if len(good) else np.nan
        sd = good.std(ddof=1) / lam if len(good) > 1 else np.nan
        rmse = math.sqrt(np.mean((good - lam) ** 2)) / lam if len(good) else np.nan
        cov = float(np.mean(cover)) if (m == 'MLE' and cover) else np.nan
        summary.append([name, A, lam, len(t), R, excluded, m, len(good), fail, bias, sd, rmse, cov])
raw.close()
with open(os.path.join(OUT, 'E2_SUMMARY.tsv'), 'w') as f:
    f.write('design\tA\tlambda\tn_points\treps\texcluded_out_of_domain\tmethod\tn_ok\tn_fail\trel_bias\trel_sd\trel_rmse\twald95_coverage\n')
    for r in summary: f.write('\t'.join(repr(x) if isinstance(x, float) else str(x) for x in r) + '\n')
for r in summary: print(r[0], r[6], 'n_ok', r[7], 'bias %+.4f' % r[9], 'rmse %.4f' % r[11], '' if r[12] != r[12] else 'cov %.3f' % r[12])
