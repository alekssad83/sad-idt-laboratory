#!/usr/bin/env python3
"""compare_smoke_001.py — пробный прогон программ сравнения на данных Melissa (MEL001).
Только считает и печатает. Ничего не пишет на диск, сеть не использует.
Автор: Claude (чат), 2026-12-02. Задача TASK-CC-LAB-1.0-COMPARE-ENV-001.
"""
import math, shutil, subprocess, sys, platform
from decimal import Decimal, getcontext

T_STR = ['0', '14', '26', '43', '49', '77', '91', '106', '123', '155', '170', '189']
Y_INT = [540000, 248400, 180000, 120000, 110400, 51740, 33000, 16744, 8653, 3022, 2764, 1343]
# λ из Лаборатории 1.0 (HP, TEST-RUNS-001, MEL001): 15783930900049290761623338223189854851454645151181 / 5e50
getcontext().prec = 80
LAB = Decimal(15783930900049290761623338223189854851454645151181) / (Decimal(5) * Decimal(10) ** 50)

def lre(x):
    """Число верных значащих цифр относительно λ Лаборатории (McCullough, 1998)."""
    d = abs(Decimal(repr(float(x))) - LAB) / LAB if not isinstance(x, Decimal) else abs(x - LAB) / LAB
    return 99.0 if d == 0 else float(-d.log10())

out = []
def row(name, lam, extra=''):
    if lam is None:
        out.append(f'{name:44s} | НЕТ   | {extra}')
    else:
        out.append(f'{name:44s} | λ = {lam!s:<24s} | верных знаков {lre(lam):5.1f} | T½ = {math.log(2)/float(lam):.6f} д {extra}')

print('python', sys.version.split()[0], platform.platform())
print('Эталон (Лаборатория 1.0, HP):', LAB)

try:
    import numpy as np
    T = np.array([float(t) for t in T_STR]); Y = np.array([float(y) for y in Y_INT])
    print('numpy', np.__version__)
except Exception as e:
    print('numpy НЕТ', type(e).__name__); sys.exit(2)

# 1. statsmodels: пуассоновская GLM, настройки по умолчанию
try:
    import statsmodels, statsmodels.api as sm
    X = np.column_stack([np.ones_like(T), -T])
    res = sm.GLM(Y, X, family=sm.families.Poisson()).fit()
    row(f'statsmodels {statsmodels.__version__} GLM Poisson', res.params[1], f'| SE = {res.bse[1]:.6g}')
except Exception as e:
    row('statsmodels GLM Poisson', None, f'{type(e).__name__}: {e}')

# 2. iminuit: то же правдоподобие, MIGRAD
try:
    import iminuit
    from iminuit import Minuit
    def nll(logA, lam):
        mu = np.exp(logA - lam * T)
        return float(np.sum(mu - Y * np.log(mu)))
    m = Minuit(nll, logA=math.log(Y[0]), lam=0.01)
    m.errordef = Minuit.LIKELIHOOD
    m.migrad()
    row(f'iminuit {iminuit.__version__} MIGRAD', m.values['lam'], f'| SE = {m.errors["lam"]:.6g} | valid={m.valid}')
except Exception as e:
    row('iminuit MIGRAD', None, f'{type(e).__name__}: {e}')

# 3. SciPy: minimize по умолчанию и curve_fit по умолчанию (МНК — другой метод)
try:
    import scipy
    from scipy import optimize
    f = lambda p: float(np.sum(np.exp(p[0] - p[1] * T)) - np.sum(Y * (p[0] - p[1] * T)))
    r = optimize.minimize(f, [math.log(Y[0]), 0.01])
    row(f'scipy {scipy.__version__} minimize (по умолчанию)', r.x[1])
    p, _ = optimize.curve_fit(lambda t, A, l: A * np.exp(-l * t), T, Y, p0=[Y[0], 0.01])
    row(f'scipy {scipy.__version__} curve_fit (МНК, другой метод)', p[1])
except Exception as e:
    row('scipy', None, f'{type(e).__name__}: {e}')

# 4. mpmath: независимый расчёт на 60 знаков
try:
    import mpmath
    from mpmath import mp, mpf
    mp.dps = 60
    Tm = [mpf(t) for t in T_STR]; Ym = [mpf(y) for y in Y_INT]
    tby = sum(t * y for t, y in zip(Tm, Ym)) / sum(Ym)
    g = lambda lam: sum(t * mp.exp(-lam * t) for t in Tm) / sum(mp.exp(-lam * t) for t in Tm) - tby
    lam = mp.findroot(g, mpf('0.0315'))
    row(f'mpmath {mpmath.__version__} (60 знаков)', Decimal(mp.nstr(lam, 55)))
except Exception as e:
    row('mpmath', None, f'{type(e).__name__}: {e}')

# 5. python-flint (Arb): только проверка, что библиотека работает
try:
    import flint
    flint.ctx.prec = 200
    v = flint.arb('0.0315678618') * 21
    out.append(f'{"python-flint " + flint.__version__ + " (Arb)":44s} | работает: exp(-0.66…) = {(-v).exp().str(20)}')
except Exception as e:
    out.append(f'{"python-flint (Arb)":44s} | НЕТ   | {type(e).__name__}: {e}')

# 6. R: glm(family = poisson), настройки по умолчанию
rs = shutil.which('Rscript')
if rs:
    expr = ('t<-c(' + ','.join(T_STR) + ');y<-c(' + ','.join(map(str, Y_INT)) + ');'
            'm<-glm(y~t,family=poisson);cat(sprintf("%.17g %.6g %s", -coef(m)[[2]], '
            'sqrt(vcov(m)[2,2]), R.version.string))')
    try:
        p = subprocess.run([rs, '-e', expr], capture_output=True, text=True, timeout=120)
        parts = p.stdout.strip().split(' ', 2)
        row('R glm(family=poisson)', float(parts[0]), f'| SE = {parts[1]} | {parts[2]}')
    except Exception as e:
        row('R glm(family=poisson)', None, f'{type(e).__name__}: {e}')
else:
    row('R glm(family=poisson)', None, 'Rscript не найден')

print('\n'.join(out))
