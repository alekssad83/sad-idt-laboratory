#!/usr/bin/env python3
"""compare_tools_001.py — E1 и E3: сырые результаты Python-программ (statsmodels, iminuit, SciPy).
Ничего не оценивает: только записывает, что каждая программа вернула, с предупреждениями и ошибками.
Оценка (верные знаки, классы исхода) — отдельным шагом по протоколу E1–E3 v0.1.
Также пишет CSV для R (E3), чтобы R читал те же данные.
Запуск: python compare_tools_001.py CRD_DIR E3_DIR OUT_DIR
Автор: Claude (чат), 2026-12-02.
"""
import json, sys, os, glob, math, time, warnings, traceback
import numpy as np

CRD, E3, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(os.path.join(OUT, 'e3_csv'), exist_ok=True)

def cases():
    for p in sorted(glob.glob(os.path.join(CRD, '*.job.json'))):
        j = json.load(open(p))['input']
        # как прочитал бы обычный пользователь из CSV: строка -> float (огромные числа -> inf)
        yield j['case_id'], [float(s) for s in j['t']], [float(str(v)) for v in j['y']]
    tin = json.load(open(os.path.join(E3, 'E3_TOOL_INPUTS.json')))
    for cid in sorted(tin):
        t = [float(v) for v in tin[cid]['t']]; y = [float(v) for v in tin[cid]['y']]
        with open(os.path.join(OUT, 'e3_csv', cid + '.csv'), 'w') as f:
            f.write('t,y\n')
            for a, b in zip(tin[cid]['t'], tin[cid]['y']):
                b = {'nan': 'NaN', 'inf': 'Inf', '-inf': '-Inf'}.get(b, b)
                f.write(f'{a!r},{b}\n')
        yield cid, t, y

def start(T, Y):
    span = float(np.max(T) - np.min(T)) if len(T) else 1.0
    lam0 = 1.0 / span if span > 0 else 0.01
    m = float(np.mean(Y)) if len(Y) else 0.0
    lnA0 = math.log(m + 1.0) if (m == m and m > -1 and math.isfinite(m)) else 0.0
    return lnA0, lam0

def run(tool, fn):
    rec = dict(tool=tool, status='OK', **{k: '' for k in ('lambda', 'lnA', 'se_lambda', 'flags', 'warnings', 'error')})
    t0 = time.perf_counter()
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter('always')
        try:
            out = fn()
            rec.update({k: (repr(v) if isinstance(v, float) else str(v)) for k, v in out.items()})
        except Exception as ex:
            rec['status'] = 'ERROR'
            rec['error'] = f'{type(ex).__name__}: {ex}'.replace('\t', ' ').replace('\n', ' ')[:400]
        msgs = []
        for x in w:
            m = f'{x.category.__name__}: {x.message}'.replace('\t', ' ').replace('\n', ' ')[:200]
            if m not in msgs: msgs.append(m)
        rec['warnings'] = ' | '.join(msgs)[:1500]
    rec['seconds'] = f'{time.perf_counter() - t0:.4f}'
    return rec

def tools(T, Y):
    T = np.asarray(T, dtype=float); Y = np.asarray(Y, dtype=float)
    lnA0, lam0 = start(T, Y)
    nll = lambda lnA, lam: float(np.sum(np.exp(lnA - lam * T) - Y * (lnA - lam * T)))
    res = []
    def sm_glm():
        import statsmodels.api as sm
        X = np.column_stack([np.ones_like(T), -T])
        r = sm.GLM(Y, X, family=sm.families.Poisson()).fit()
        return {'lambda': float(r.params[1]), 'lnA': float(r.params[0]), 'se_lambda': float(r.bse[1]),
                'flags': f'converged={getattr(r, "converged", "?")}'}
    def im():
        from iminuit import Minuit
        m = Minuit(nll, lnA=lnA0, lam=lam0)
        m.errordef = Minuit.LIKELIHOOD
        m.migrad(); m.hesse()
        return {'lambda': float(m.values['lam']), 'lnA': float(m.values['lnA']), 'se_lambda': float(m.errors['lam']),
                'flags': f'valid={m.valid}; edm={m.fmin.edm:.3g}'}
    def sp_min():
        from scipy import optimize
        r = optimize.minimize(lambda p: nll(p[0], p[1]), [lnA0, lam0])
        return {'lambda': float(r.x[1]), 'lnA': float(r.x[0]), 'flags': f'success={r.success}; nit={r.nit}; {r.message}'}
    def sp_cf():
        from scipy import optimize
        p, cov = optimize.curve_fit(lambda t, A, l: A * np.exp(-l * t), T, Y, p0=[max(float(np.max(Y)) if len(Y) else 1.0, 1.0), lam0])
        return {'lambda': float(p[1]), 'lnA': float(math.log(p[0])) if p[0] > 0 else float('nan'),
                'se_lambda': float(math.sqrt(cov[1, 1])) if np.all(np.isfinite(cov)) else float('nan'), 'flags': 'МНК без весов (другой метод)'}
    for name, fn in (('statsmodels_GLM', sm_glm), ('iminuit_MIGRAD', im), ('scipy_minimize', sp_min), ('scipy_curve_fit_LSQ', sp_cf)):
        res.append(run(name, fn))
    return res

cols = ['case', 'n', 'tool', 'status', 'lambda', 'lnA', 'se_lambda', 'flags', 'warnings', 'error', 'seconds']
with open(os.path.join(OUT, 'PY_RESULTS.tsv'), 'w') as f:
    f.write('\t'.join(cols) + '\n')
    for cid, t, y in cases():
        for r in tools(t, y):
            r.update(case=cid, n=len(t))
            f.write('\t'.join(str(r.get(c, '')) for c in cols) + '\n')
        print(cid, 'готово', flush=True)
vers = {}
for mod in ('numpy', 'scipy', 'statsmodels', 'iminuit'):
    try: vers[mod] = __import__(mod).__version__
    except Exception: vers[mod] = 'НЕТ'
json.dump({'python': sys.version.split()[0], **vers}, open(os.path.join(OUT, 'PY_VERSIONS.json'), 'w'))
print('versions', vers)
