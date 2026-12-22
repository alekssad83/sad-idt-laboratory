#!/usr/bin/env python3
"""crd_certify_001.py — сертификация эталонных наборов CRD v0.1 тремя независимыми способами.
M1: decimal (стандартная библиотека Python), 130 знаков + число цифр наибольшего счёта; бисекция + Ньютон.
M2: mpmath, 120 знаков + число цифр наибольшего счёта; findroot (метод Андерсона), своя вилка.
M3: python-flint (Arb), шаровая арифметика от 640 бит (больше для огромных счётов); строгая бисекция по знаку.
Ответ λ сертифицируется, только если строгая вилка M3 уже 1e-60 (относительно),
а M1 и M2 лежат внутри неё и расходятся меньше чем на 1e-60.
Запуск: python3 crd_certify_001.py CRD_DIR OUT_DIR
Автор: Claude (чат), 2026-12-02. Протокол: PROTOCOL_E1_E3_v0_1.
"""
import json, sys, os, glob, platform
from decimal import Decimal, getcontext, localcontext

CRD, OUT = sys.argv[1], sys.argv[2]
os.makedirs(OUT, exist_ok=True)

def load(p):
    j = json.load(open(p))['input']
    return j['case_id'], j['t'], [int(v) for v in j['y']]

# ---------------- M1: decimal ----------------
def m1(t_str, y, prec=None):
    if prec is None: prec = 130 + max(len(str(v)) for v in y)
    with localcontext() as c:
        c.prec = prec
        T = [Decimal(s) for s in t_str]; tmin = min(T); U = [v - tmin for v in T]
        Y = [Decimal(v) for v in y]; S = sum(Y)
        tby = sum(u * v for u, v in zip(U, Y)) / S
        def g(lam):
            e = [(-lam * u).exp() for u in U]; s0 = sum(e)
            m = sum(u * w for u, w in zip(U, e)) / s0
            v = sum(u * u * w for u, w in zip(U, e)) / s0 - m * m
            return m - tby, -v
        assert g(Decimal(0))[0] > 0, 'вне области распада'
        lo, hi = Decimal(0), Decimal(1) / max(U)
        while g(hi)[0] > 0: hi *= 2
        for _ in range(60):
            mid = (lo + hi) / 2
            if g(mid)[0] > 0: lo = mid
            else: hi = mid
        lam = (lo + hi) / 2; tol = Decimal(10) ** (-(prec - 15))
        for _ in range(200):
            f, d = g(lam); step = f / d; new = lam - step
            if not (lo <= new <= hi):
                new = (lo + hi) / 2
            fn = g(new)[0]
            if fn > 0: lo = new
            else: hi = new
            if abs(new - lam) <= tol * abs(new): lam = new; break
            lam = new
        e = [(-lam * u).exp() for u in U]
        lnAp = S.ln() - sum(e).ln(); lnA = lnAp + lam * tmin
        mu = [(lnAp - lam * u).exp() for u in U]
        chi2 = sum((v - m) ** 2 / m for v, m in zip(Y, mu))
        ll = sum((v * m.ln() if v != 0 else Decimal(0)) - m for v, m in zip(Y, mu))
        Iaa = sum(mu); Ial = -sum(m * tt for m, tt in zip(mu, T)); Ill = sum(m * tt * tt for m, tt in zip(mu, T))
        det = Iaa * Ill - Ial * Ial
        return dict(lam=lam, lnA=lnA, chi2=chi2, chi2dof=chi2 / (len(Y) - 2), ll=ll,
                    se_lam=(Iaa / det).sqrt(), se_lnA=(Ill / det).sqrt())

# ---------------- M2: mpmath ----------------
def m2(t_str, y):
    from mpmath import mp, mpf
    mp.dps = 120 + max(len(str(v)) for v in y)
    T = [mpf(s) for s in t_str]; tmin = min(T); U = [v - tmin for v in T]
    Y = [mpf(v) for v in y]; S = mp.fsum(Y)
    tby = mp.fsum(u * v for u, v in zip(U, Y)) / S
    g = lambda lam: mp.fsum(u * mp.exp(-lam * u) for u in U) / mp.fsum(mp.exp(-lam * u) for u in U) - tby
    lo, hi = mpf(0), mpf(1) / max(U)
    while g(hi) > 0: hi *= 2
    lam = mp.findroot(g, (lo, hi), solver='anderson', tol=mpf(10) ** (-(mp.dps - 10)), maxsteps=500)
    e = [mp.exp(-lam * u) for u in U]
    lnAp = mp.log(S) - mp.log(mp.fsum(e)); lnA = lnAp + lam * tmin
    mu = [mp.exp(lnAp - lam * u) for u in U]
    chi2 = mp.fsum((v - m) ** 2 / m for v, m in zip(Y, mu))
    ll = mp.fsum((v * mp.log(m) if v != 0 else 0) - m for v, m in zip(Y, mu))
    Iaa = mp.fsum(mu); Ial = -mp.fsum(m * tt for m, tt in zip(mu, T)); Ill = mp.fsum(m * tt * tt for m, tt in zip(mu, T))
    det = Iaa * Ill - Ial * Ial
    nd = mp.dps - 10
    d = lambda x: Decimal(mp.nstr(x, nd, strip_zeros=False, min_fixed=-1, max_fixed=-1))
    return dict(lam=d(lam), lnA=d(lnA), chi2=d(chi2), chi2dof=d(chi2 / (len(Y) - 2)), ll=d(ll),
                se_lam=d(mp.sqrt(Iaa / det)), se_lnA=d(mp.sqrt(Ill / det)))

# ---------------- M3: Arb (строгая вилка) ----------------
def m3(t_str, y, prec=None):
    import flint
    from flint import arb
    if prec is None: prec = 640 + int(3.33 * max(len(str(v)) for v in y))
    flint.ctx.prec = prec
    T = [arb(s) for s in t_str]
    tmin_s = min(t_str, key=Decimal); tmin = arb(tmin_s)
    U = [v - tmin for v in T]
    Y = [arb(v) for v in y]; S = sum(Y, arb(0))
    tby = sum((u * v for u, v in zip(U, Y)), arb(0)) / S
    def g(lam):
        e = [(-lam * u).exp() for u in U]
        return sum((u * w for u, w in zip(U, e)), arb(0)) / sum(e, arb(0)) - tby
    lo = arb(0)
    if not (g(lo) > 0): return dict(error='g(0) не доказано > 0')
    umax = max(Decimal(s) for s in t_str) - Decimal(tmin_s)
    hi = arb(1) / arb(str(umax)); hi = arb(hi.mid())
    k = 0
    while not (g(hi) < 0):
        hi = hi * 2; k += 1
        if k > 4000: return dict(error='не найдена правая граница')
    it = 0; undecided = 0
    while it < 600:
        it += 1
        mid = (lo + hi) / 2
        gm = g(mid)
        if gm > 0: lo = mid
        elif gm < 0: hi = mid
        else:
            undecided = 1; break
        if (hi - lo) < arb('1e-75') * lo: break
    s = lambda x, n=90: x.mid().str(n, radius=False)
    res = dict(lam_lo=s(lo), lam_hi=s(hi), iterations=it, undecided=undecided,
               rel_width=s((hi - lo) / lo, 5), prec=prec)
    try:
        L = arb(((lo + hi) / 2).mid(), ((hi - lo) / 2).mid())
        assert (L - lo).rad() is not None
        e = [(-L * u).exp() for u in U]
        lnAp = S.log() - sum(e, arb(0)).log(); lnA = lnAp + L * tmin
        mu = [(lnAp - L * u).exp() for u in U]
        chi2 = sum(((v - m) ** 2 / m for v, m in zip(Y, mu)), arb(0))
        res.update(lnA_ball=lnA.str(60), chi2_ball=chi2.str(60), _lnA=lnA, _chi2=chi2, _lo=lo, _hi=hi)
    except Exception as ex:
        res.update(ball_error=f'{type(ex).__name__}: {ex}', _lo=lo, _hi=hi)
    return res

def sig(x, n=40):
    with localcontext() as c:
        c.prec = n
        return str(+x)

rows = []; details = {}
versions = {'python': sys.version.split()[0], 'platform': platform.platform()}
for mod in ('mpmath', 'flint', 'numpy'):
    try:
        versions[mod] = __import__(mod).__version__
    except Exception as ex:
        versions[mod] = 'НЕТ'
for p in sorted(glob.glob(os.path.join(CRD, '*.job.json'))):
    cid, t, y = load(p)
    rec = {'case_id': cid}
    try: r1 = m1(t, y); rec['M1'] = {k: str(v) for k, v in r1.items()}
    except Exception as ex: r1 = None; rec['M1_error'] = f'{type(ex).__name__}: {ex}'
    try: r2 = m2(t, y); rec['M2'] = {k: str(v) for k, v in r2.items()}
    except Exception as ex: r2 = None; rec['M2_error'] = f'{type(ex).__name__}: {ex}'
    try: r3 = m3(t, y); rec['M3'] = {k: v for k, v in r3.items() if not k.startswith('_')}
    except Exception as ex: r3 = None; rec['M3_error'] = f'{type(ex).__name__}: {ex}'
    status = 'NOT_CERTIFIED'; why = []
    lam_c = lnA_c = chi2_c = ''
    if r1 and r2:
        d12 = abs(r1['lam'] - r2['lam']) / r1['lam']
        rec['M1_M2_rel_diff_lambda'] = str(d12)
        if d12 > Decimal('1e-60'): why.append('M1 и M2 расходятся по λ')
    else:
        why.append('нет M1 или M2')
    if r3 and '_lo' in r3 and r1 and r2:
        from flint import arb
        lo, hi = r3['_lo'], r3['_hi']
        inside = all(arb(str(r['lam'])) >= lo and arb(str(r['lam'])) <= hi for r in (r1, r2))
        rec['M1_M2_inside_M3'] = inside
        if not inside: why.append('M1 или M2 вне строгой вилки M3')
        if Decimal(r3['rel_width']) > Decimal('1e-60'): why.append('вилка M3 шире 1e-60')
        if '_lnA' in r3:
            okA = all(arb(str(r['lnA'])) in r3['_lnA'] for r in (r1, r2)) if hasattr(r3['_lnA'], '__contains__') else None
            rec['lnA_inside_M3_ball'] = okA
    else:
        why.append('нет строгой вилки M3')
    if not why:
        status = 'CERTIFIED'
        lam_c = sig((Decimal(r3['lam_lo']) + Decimal(r3['lam_hi'])) / 2)
    if r1 and r2:
        if not lam_c: lam_c = sig(r1['lam']) + ' (не сертифицировано)'
        lnA_c = sig(r1['lnA']) if abs(r1['lnA'] - r2['lnA']) <= Decimal('1e-45') * abs(r1['lnA']) else 'M1≠M2'
        chi2_c = sig(r1['chi2']) if abs(r1['chi2'] - r2['chi2']) <= Decimal('1e-45') * abs(r1['chi2']) else 'M1≠M2'
    rec['status'] = status; rec['why_not'] = why
    details[cid] = rec
    se_l = sig(r1['se_lam'], 30) if r1 else ''
    se_a = sig(r1['se_lnA'], 30) if r1 else ''
    chi2dof = sig(r1['chi2dof'], 30) if r1 else ''
    rows.append([cid, len(t), status, lam_c, lnA_c, chi2_c, chi2dof, se_l, se_a,
                 rec.get('M1_M2_rel_diff_lambda', ''), (r3 or {}).get('rel_width', ''), '; '.join(why)])
    print(cid, status, lam_c, '|', '; '.join(why), flush=True)

with open(os.path.join(OUT, 'CERTIFIED_VALUES.tsv'), 'w') as f:
    f.write('case_id\tn\tstatus\tlambda_40\tlnA_40\tchi2_40\tchi2_per_dof_30\tse_lambda_30\tse_lnA_30\tM1_M2_rel_diff\tM3_rel_width\twhy_not\n')
    for r in rows: f.write('\t'.join(map(str, r)) + '\n')
json.dump({'versions': versions, 'cases': details}, open(os.path.join(OUT, 'CERTIFY_DETAILS.json'), 'w'), ensure_ascii=False, indent=1, default=str)
print('versions', versions)
print('CERTIFIED:', sum(1 for r in rows if r[2] == 'CERTIFIED'), 'из', len(rows))
