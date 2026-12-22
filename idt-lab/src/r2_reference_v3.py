#!/usr/bin/env python3
"""K9 v0.3 — independent guaranteed interval reference R2 (Claude Code, session 1). Version 3: (v2) Fraction midpoint in Newton heuristic; (v3) huge |lambda*tmin| reported via certified ln A (binary64 overflow/underflow) instead of expanding exp.

Specification: K9 v0.3 TZ v1.4.1 (§4 model, §5 statuses, §8 R2).
Classification of every result produced by this module:
    NON_NORMATIVE / NOT_INSTITUTIONAL_EVIDENCE / NOT_ACCEPTANCE_RESULTS

Arithmetic
----------
* Inputs are parsed exactly: t from decimal strings into fractions.Fraction,
  y as non-negative Python ints.  No float is used anywhere in the
  certification path (floats appear only in float(Fraction) for the final
  binary64 rounding check, which CPython performs correctly rounded).
* Interval endpoints are dyadic rationals m / 2**P held as Python ints
  ("fixed point at P fractional bits").  Every operation rounds the lower
  endpoint down (floor) and the upper endpoint up (ceil): outward rounding.
  Endpoints are reported as exact fractions.Fraction values.
* exp(x) for rational x: argument halving x -> x/2**s with x/2**s <= 1/2,
  Taylor series with lower/upper tracks and a proven remainder bound
  (remainder <= 2 * next term because r <= 1/2), then s squarings.
  exp(-x) = 1 / exp(x) with outward rounding.
* ln(x) (only for the exact-zero pre-filter): x = m * 2**k with m in
  [3/4, 3/2), ln m = 2 atanh((m-1)/(m+1)), ln 2 = 2 atanh(1/3), series with
  proven geometric tail bound.

Root
----
S(lambda) is strictly increasing (S' = weighted variance of t > 0), so a
bracket [a, b] with certified S(a) < 0 < S(b) contains the unique root.
Newton steps on interval midpoints are only a search heuristic; the
certificate is the sign change, evaluated with guaranteed enclosures.
A, mu_i and chi^2 are then evaluated with lambda ranging over the whole
bracket, so the true values at the exact MLE are inside the reported
intervals.
"""
from fractions import Fraction
import hashlib
import json
import re
import time

CLASSIFICATION = ["NON_NORMATIVE", "NOT_INSTITUTIONAL_EVIDENCE", "NOT_ACCEPTANCE_RESULTS"]
DEC_RE = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$")
INV_LN2_UP = Fraction(14427, 10000)          # > 1/ln 2 = 1.442695...
P_LADDER = (256, 512, 1024)                  # relative working bits
TARGET_REL_BITS = 110                        # required relative width 2**-110 (~1.3e-33)


# ----------------------------------------------------------------------------
# outward-rounded integer helpers
# ----------------------------------------------------------------------------
def fdiv(a, b):
    """floor(a / b) for b > 0."""
    return a // b


def cdiv(a, b):
    """ceil(a / b) for b > 0."""
    return -((-a) // b)


def fl_shift(a, k):
    return a >> k


def cl_shift(a, k):
    return -((-a) >> k)


# ----------------------------------------------------------------------------
# certified exp and ln on rationals
# ----------------------------------------------------------------------------
def _exp_pos(num, den, P):
    """Bounds (lo, hi) with lo <= exp(num/den) * 2**P <= hi, for num/den >= 0."""
    if num == 0:
        return (1 << P, 1 << P)
    s = 0
    while 2 * num > den << s:                 # need x / 2**s <= 1/2
        s += 1
    PP = P + s + 24
    d = den << s
    rl = fdiv(num << PP, d)
    rh = cdiv(num << PP, d)
    one = 1 << PP
    sl, sh = one, one
    tl, th = one, one
    k = 0
    while True:
        k += 1
        tl = fdiv(tl * rl, k << PP)
        th = cdiv(th * rh, k << PP)
        sl += tl
        sh += th
        if th <= 1:
            break
    # remainder after term k: R <= 2 * r^(k+1)/(k+1)! <= th (r <= 1/2, k+1 >= 2); +1 for safety
    sh += th + 1
    for _ in range(s):
        sl = fdiv(sl * sl, one)
        sh = cdiv(sh * sh, one)
    return (fl_shift(sl, PP - P), cl_shift(sh, PP - P))


def exp_bounds(x, P):
    """Bounds (lo, hi) at scale 2**P with lo <= exp(x)*2**P <= hi, x a Fraction."""
    num, den = x.numerator, x.denominator
    if num >= 0:
        return _exp_pos(num, den, P)
    lo, hi = _exp_pos(-num, den, P)
    return (fdiv(1 << (2 * P), hi), cdiv(1 << (2 * P), lo))


def _atanh_pos(z, P):
    """Bounds of atanh(z)*2**P for 0 <= z <= 1/5, z a Fraction."""
    if z == 0:
        return (0, 0)
    PP = P + 24
    one = 1 << PP
    zl = fdiv(z.numerator << PP, z.denominator)
    zh = cdiv(z.numerator << PP, z.denominator)
    z2l = fdiv(zl * zl, one)
    z2h = cdiv(zh * zh, one)
    pl, ph = zl, zh                            # z^(2j+1)
    sl, sh = zl, zh
    j = 0
    while True:
        j += 1
        pl = fdiv(pl * z2l, one)
        ph = cdiv(ph * z2h, one)
        sl += fdiv(pl, 2 * j + 1)
        sh += cdiv(ph, 2 * j + 1)
        if ph <= 1:
            break
    # tail sum_{i>j} z^(2i+1)/(2i+1) <= z^(2j+3)/((2j+3)(1-z^2)) <= ph (z^2 <= 1/25)
    sh += ph + 1
    return (fl_shift(sl, 24), cl_shift(sh, 24))


_LN2 = {}


def ln2_bounds(P):
    if P not in _LN2:
        lo, hi = _atanh_pos(Fraction(1, 3), P)
        _LN2[P] = (2 * lo, 2 * hi)
    return _LN2[P]


def ln_bounds(x, P):
    """Bounds of ln(x)*2**P for rational x > 0."""
    num, den = x.numerator, x.denominator
    k = num.bit_length() - den.bit_length()
    m = Fraction(num, den) / (Fraction(2) ** k)
    while m >= Fraction(3, 2):
        m /= 2
        k += 1
    while m < Fraction(3, 4):
        m *= 2
        k -= 1
    z = (m - 1) / (m + 1)                      # |z| <= 1/5
    al, ah = _atanh_pos(abs(z), P)
    if z < 0:
        al, ah = -ah, -al
    l2l, l2h = ln2_bounds(P)
    if k >= 0:
        kl, kh = k * l2l, k * l2h
    else:
        kl, kh = k * l2h, k * l2l
    return (kl + 2 * al, kh + 2 * ah)


# ----------------------------------------------------------------------------
# input parsing and exact pre-checks (§4, §5 rows 1-6)
# ----------------------------------------------------------------------------
def parse_case(obj):
    """Return (t list of Fraction, y list of int) or raise ValueError (INVALID_INPUT)."""
    t_raw, y_raw = obj.get("t"), obj.get("y")
    if not isinstance(t_raw, list) or not isinstance(y_raw, list) or len(t_raw) != len(y_raw):
        raise ValueError("t/y missing or length mismatch")
    t = []
    for s in t_raw:
        if not isinstance(s, str) or not DEC_RE.match(s.strip()):
            raise ValueError(f"t not an exact finite decimal string: {s!r}")
        t.append(Fraction(s.strip()))
    y = []
    for v in y_raw:
        if isinstance(v, bool) or not isinstance(v, int):
            raise ValueError(f"y not an integer: {v!r}")
        if v < 0:
            raise ValueError(f"y negative: {v!r}")
        y.append(v)
    return t, y


def exact_prechecks(t, y):
    n = len(t)
    if n < 3:
        return "INVALID_DOF", {}
    Y = sum(y)
    if Y == 0:
        return "NONIDENTIFIABLE_ALL_ZERO", {}
    if all(ti == t[0] for ti in t):
        return "NONIDENTIFIABLE_TIME", {}
    tbar_y = sum(ti * yi for ti, yi in zip(t, y)) / Y
    tbar = sum(t) / n
    info = {"Y": Y, "tbar_y": tbar_y, "tbar": tbar, "tmin": min(t), "tmax": max(t)}
    if tbar_y <= min(t) or tbar_y >= max(t):
        return "NO_FINITE_MLE", info
    if tbar_y >= tbar:
        return "OUT_OF_DECAY_DOMAIN", info
    return None, info


# ----------------------------------------------------------------------------
# exact-fit (ZERO_CHI2) criterion, §8
# ----------------------------------------------------------------------------
EXACT_POW_BIT_LIMIT = 20_000_000


def exact_fit(t, y, P=256):
    """Return (True, detail) if proven exact fit, (False, detail) if proven not, (None, detail) undecided."""
    if any(v == 0 for v in y):
        return False, "some y_i = 0"
    i1 = 0
    i2 = next(i for i in range(len(t)) if t[i] != t[i1])
    t1, t2, y1, y2 = t[i1], t[i2], y[i1], y[i2]
    # interval pre-filter: L_i = (t2-t1) ln(yi/y1) - (ti-t1) ln(y2/y1) must be 0 for every i
    for PP in (P, 4 * P):
        lq_l, lq_h = ln_bounds(Fraction(y2, y1), PP)
        undecided = False
        for ti, yi in zip(t, y):
            a_l, a_h = ln_bounds(Fraction(yi, y1), PP)
            c1, c2 = t2 - t1, ti - t1
            v1 = sorted([c1 * a_l, c1 * a_h])
            v2 = sorted([c2 * lq_l, c2 * lq_h])
            L_lo, L_hi = v1[0] - v2[1], v1[1] - v2[0]
            # bounds are scaled by 2**PP; add 2 ulps * (|c1|+|c2|) slack implicitly covered by outward bounds
            if L_lo > 0 or L_hi < 0:
                return False, f"interval log test excludes collinearity at point t={ti}"
            undecided = undecided or True
        # all intervals contain 0: try exact integer test
        break
    Q = 1
    for ti in t:
        Q = Q * ti.denominator // _gcd(Q, ti.denominator)
    d = [int((ti - t1) * Q) for ti in t]
    g = 0
    for di in d:
        g = _gcd(g, abs(di))
    a = [di // g for di in d]
    a2 = a[i2]
    for ai, yi in zip(a, y):
        bits = max(abs(a2) * max(yi, y1).bit_length(), abs(ai) * max(y2, y1).bit_length())
        if bits > EXACT_POW_BIT_LIMIT:
            return None, "exact power test too large"
        if Fraction(yi, y1) ** a2 != Fraction(y2, y1) ** ai:
            return False, "exact integer power test fails"
    return True, f"exact integer power test holds for all i (reference points {i1},{i2})"


def _gcd(a, b):
    while b:
        a, b = b, a % b
    return a


# ----------------------------------------------------------------------------
# guaranteed evaluation of the model sums for lambda in an interval
# ----------------------------------------------------------------------------
class Model:
    def __init__(self, t, y):
        self.t, self.y, self.n = t, y, len(t)
        self.tmin = min(t)
        u = [ti - self.tmin for ti in t]
        Q = 1
        for ui in u:
            Q = Q * ui.denominator // _gcd(Q, ui.denominator)
        self.Q = Q                               # lambda = lam_U * Q  (lam_U per 1/Q time unit)
        U = [int(ui * Q) for ui in u]
        order = sorted(range(self.n), key=lambda i: U[i])
        self.groups = []                         # (U value, [y_i ...]) in increasing U
        for i in order:
            if self.groups and self.groups[-1][0] == U[i]:
                self.groups[-1][1].append(y[i])
            else:
                self.groups.append((U[i], [y[i]]))
        self.Umax = self.groups[-1][0]
        self.Y = sum(y)
        self.Ubar_y = Fraction(sum(Ui * yi for Ui, ys in self.groups for yi in ys), self.Y)

    def precision(self, P_rel, lam_hi):
        rng = 0
        if lam_hi > 0:
            rng = int(cdiv((lam_hi * self.Umax * INV_LN2_UP).numerator, (lam_hi * self.Umax * INV_LN2_UP).denominator))
        return P_rel + rng + 64

    def exps(self, lam_lo, lam_hi, P):
        """Interval bounds of exp(-lam*U) for every group, lam in [lam_lo, lam_hi] (Fractions)."""
        Ll = Fraction(fdiv(lam_lo.numerator << P, lam_lo.denominator), 1 << P)
        Lh = Fraction(cdiv(lam_hi.numerator << P, lam_hi.denominator), 1 << P)
        one = 1 << P
        # e1 bounds for exp(-lam * 1): lower uses largest lam, upper smallest lam
        e1l = exp_bounds(-Lh, P)[0]
        e1h = exp_bounds(-Ll, P)[1]
        pw = [(e1l, e1h)]                        # exp(-lam * 2**j)
        out = []
        cur = (one, one)
        prevU = 0
        cache = {}
        for Ui, ys in self.groups:
            dlt = Ui - prevU
            if dlt:
                if dlt not in cache:
                    fl_, fh_ = one, one
                    j, dd = 0, dlt
                    while dd:
                        while j >= len(pw):
                            a, b = pw[-1]
                            pw.append((fdiv(a * a, one), cdiv(b * b, one)))
                        if dd & 1:
                            a, b = pw[j]
                            fl_, fh_ = fdiv(fl_ * a, one), cdiv(fh_ * b, one)
                        dd >>= 1
                        j += 1
                    cache[dlt] = (fl_, fh_)
                fl_, fh_ = cache[dlt]
                cur = (fdiv(cur[0] * fl_, one), cdiv(cur[1] * fh_, one))
            out.append(cur)
            prevU = Ui
        return out

    def score(self, lam, P):
        """Guaranteed interval of S_U(lam) (S in 1/Q units; same sign as S) plus Newton data."""
        E = self.exps(lam, lam, P)
        D_l = sum(len(ys) * e[0] for (Ui, ys), e in zip(self.groups, E))
        D_h = sum(len(ys) * e[1] for (Ui, ys), e in zip(self.groups, E))
        N_l = sum(len(ys) * Ui * e[0] for (Ui, ys), e in zip(self.groups, E))
        N_h = sum(len(ys) * Ui * e[1] for (Ui, ys), e in zip(self.groups, E))
        if D_l <= 0:
            return None
        S_lo = self.Ubar_y - Fraction(N_h, D_l)
        S_hi = self.Ubar_y - Fraction(N_l, D_h)
        # midpoint data for a Newton step (heuristic only)
        D_m = Fraction(D_l + D_h, 2)
        N_m = Fraction(N_l + N_h, 2)
        M_m = Fraction(sum(len(ys) * Ui * Ui * (e[0] + e[1]) for (Ui, ys), e in zip(self.groups, E)), 2)
        m1 = N_m / D_m
        var = M_m / D_m - m1 * m1
        return S_lo, S_hi, self.Ubar_y - m1, var


def quantize(x, bits):
    """Round a positive/negative Fraction to a dyadic with about `bits` significant bits."""
    if x == 0:
        return Fraction(0)
    mag = abs(x)
    e = mag.numerator.bit_length() - mag.denominator.bit_length()
    k = bits - e
    if k >= 0:
        return Fraction(round(x * (1 << k)), 1 << k)
    return Fraction(round(x / (1 << -k)) * (1 << -k))


def find_root(model, P_rel, positive=True, deadline=None):
    """Certified bracket [a, b] with S(a) < 0 < S(b). Returns (a, b, evaluations) or (None, reason, evals)."""
    evals = 0
    span = model.Umax
    if positive:
        a = Fraction(0)                          # S(0) < 0 exactly (pre-check)
        b = Fraction(1, span)
        while True:
            P = model.precision(P_rel, b)
            r = model.score(b, P)
            evals += 1
            if r is not None and r[0] > 0:
                break
            if r is not None and r[1] < 0:
                a = b
            b *= 2
            if b * span > 1_000_000:
                return None, "upper bracket not found", evals
    else:
        b = Fraction(0)                          # S(0) > 0 when tbar_y > tbar
        a = -Fraction(1, span)
        while True:
            P = model.precision(P_rel, Fraction(0))
            r = model.score(a, P)
            evals += 1
            if r is not None and r[1] < 0:
                break
            if r is not None and r[0] > 0:
                b = a
            a *= 2
            if -a * span > 1_000_000:
                return None, "lower bracket not found", evals
    lam = (a + b) / 2
    target = Fraction(1, 1 << (P_rel - 40))
    for _ in range(400):
        if deadline and time.monotonic() > deadline:
            return None, "deadline", evals
        P = model.precision(P_rel, max(b, Fraction(0)))
        r = model.score(lam, P)
        evals += 1
        if r is None:
            return None, "evaluation failed", evals
        S_lo, S_hi, S_mid, var = r
        if S_hi < 0:
            a = lam
        elif S_lo > 0:
            b = lam
        else:
            break                                # lam within enclosure resolution of the root
        if (b - a) <= target * max(abs(a), abs(b)):
            break
        step = S_mid / var if var > 0 else None
        nxt = quantize(lam - step, P_rel) if step is not None else None
        if nxt is None or not (a < nxt < b) or abs(nxt - lam) > (b - a) / 2:
            nxt = (a + b) / 2
        lam = nxt
    # certify a narrow bracket around lam
    delta = max(abs(lam), Fraction(1, 1 << 64) / span) * Fraction(1, 1 << (P_rel - 48))
    for _ in range(12):
        lo, hi = lam - delta, lam + delta
        if positive and lo <= 0:
            lo = lam / 2
        P = model.precision(P_rel, max(hi, Fraction(0)))
        rl, rh = model.score(lo, P), model.score(hi, P)
        evals += 2
        if rl and rh and rl[1] < 0 and rh[0] > 0:
            return (lo, hi), "certified", evals
        delta *= 1 << 16
    if a is not None and b is not None:
        P = model.precision(P_rel, max(b, Fraction(0)))
        ra, rb = model.score(a, P), model.score(b, P)
        evals += 2
        if ra and rb and ra[1] < 0 and rb[0] > 0:
            return (a, b), "certified (wide bracket)", evals
    return None, "sign change not certified", evals


def enclose_outputs(model, lam_lo, lam_hi, P_rel):
    """Guaranteed intervals of lambda, A and chi^2/dof for lambda* in [lam_lo, lam_hi] (lam in 1/Q units)."""
    P = model.precision(P_rel, max(lam_hi, Fraction(0)))
    one = 1 << P
    E = model.exps(lam_lo, lam_hi, P)
    D_l = sum(len(ys) * e[0] for (Ui, ys), e in zip(model.groups, E))
    D_h = sum(len(ys) * e[1] for (Ui, ys), e in zip(model.groups, E))
    if D_l <= 0:
        return None
    # A' = Y / D  (shifted amplitude, scale 2**P); D is at scale 2**P
    Al = fdiv(model.Y << (2 * P), D_h)
    Ah = cdiv(model.Y << (2 * P), D_l)
    chi_l, chi_h = 0, 0
    for (Ui, ys), e in zip(model.groups, E):
        mu_l = fdiv(Al * e[0], one)
        mu_h = cdiv(Ah * e[1], one)
        if mu_l <= 0:
            return None
        for yi in ys:
            yP = yi << P
            r_l, r_h = yP - mu_h, yP - mu_l
            if r_l >= 0:
                q_l, q_h = r_l * r_l, r_h * r_h
            elif r_h <= 0:
                q_l, q_h = r_h * r_h, r_l * r_l
            else:
                q_l, q_h = 0, max(r_l * r_l, r_h * r_h)
            chi_l += fdiv(q_l, mu_h)
            chi_h += cdiv(q_h, mu_l)
    dof = model.n - 2
    chi = (Fraction(chi_l, one) / dof, Fraction(chi_h, one) / dof)
    lam = (lam_lo * model.Q, lam_hi * model.Q)
    A = (Fraction(Al, one), Fraction(Ah, one))
    A_range = None
    if model.tmin != 0:                          # back-transform A = A' * exp(lambda * tmin)
        xs = sorted([lam[0] * model.tmin, lam[1] * model.tmin])
        if abs(xs[0]) > 600 or abs(xs[1]) > 600:
            # do not expand exp of huge arguments: certify ln A = ln A' + lambda*tmin instead
            la = ln_bounds(A[0], P)[0], ln_bounds(A[1], P)[1]
            lnA = (Fraction(la[0], one) + xs[0], Fraction(la[1], one) + xs[1])
            if lnA[0] > 710:                     # 710 > ln(2**1024) = 709.78...
                A_range = ("OVERFLOW_BINARY64", lnA)
            elif lnA[1] < -746:                  # -746 < ln(2**-1075) = -745.13...
                A_range = ("UNDERFLOW_BINARY64", lnA)
            else:
                el = exp_bounds(xs[0], P)[0]
                eh = exp_bounds(xs[1], P)[1]
                A = (A[0] * Fraction(el, one), A[1] * Fraction(eh, one))
        else:
            el = exp_bounds(xs[0], P)[0]
            eh = exp_bounds(xs[1], P)[1]
            A = (A[0] * Fraction(el, one), A[1] * Fraction(eh, one))
    out = {"lambda": lam, "A": A, "chi2_per_dof": chi, "P_bits": P}
    if A_range:
        out["A_out_of_binary64"] = A_range
    return out


def rel_width(iv):
    lo, hi = iv
    if lo <= 0 <= hi:
        return None
    return (hi - lo) / min(abs(lo), abs(hi))


def round_binary64(iv):
    """Certified correctly rounded binary64 if both endpoints round to the same double."""
    lo, hi = iv
    a, b = float(lo), float(hi)                  # CPython int/int true division is correctly rounded
    if a == b:
        return {"status": "CORRECTLY_ROUNDED", "value": a, "repr": repr(a), "hex": a.hex()}
    return {"status": "INCONCLUSIVE", "lo_double": repr(a), "hi_double": repr(b)}


def frac_str(x, digits=45):
    """Decimal rendering of a Fraction truncated (lower endpoint: down, upper: up) — display only."""
    return f"{x.numerator}/{x.denominator}" if x.denominator < (1 << 64) and x.numerator < (1 << 64) else _sci(x, digits)


def _sci(x, digits):
    if x == 0:
        return "0"
    s = "-" if x < 0 else ""
    x = abs(x)
    e = len(str(x.numerator)) - len(str(x.denominator))
    m = x / (Fraction(10) ** e)
    while m >= 10:
        m /= 10
        e += 1
    while m < 1:
        m *= 10
        e -= 1
    q = m.numerator * 10 ** (digits - 1) // m.denominator
    ds = str(q)
    return f"{s}{ds[0]}.{ds[1:]}e{e}"


# ----------------------------------------------------------------------------
# top level
# ----------------------------------------------------------------------------
def run_case(obj, deadline_s=None):
    t0 = time.monotonic()
    deadline = (t0 + deadline_s) if deadline_s else None
    res = {"case_id": obj.get("case_id"), "classification": CLASSIFICATION}
    try:
        t, y = parse_case(obj)
    except (ValueError, ZeroDivisionError) as exc:
        res.update(status="INVALID_INPUT", detail=str(exc))
        return _done(res, t0)
    res["n"] = len(t)
    status, info = exact_prechecks(t, y)
    if status in ("INVALID_DOF", "NONIDENTIFIABLE_ALL_ZERO", "NONIDENTIFIABLE_TIME", "NO_FINITE_MLE"):
        res.update(status=status, proof="exact rational pre-check (§4/§5)",
                   tbar_y=str(info.get("tbar_y")) if info else None)
        return _done(res, t0)
    if status == "OUT_OF_DECAY_DOMAIN":
        res.update(status=status, proof=f"exact: tbar_y={info['tbar_y']} >= tbar={info['tbar']}",
                   acceptance="diagnostic only (H-09)")
        if info["tbar_y"] == info["tbar"]:
            Y, n = info["Y"], len(t)
            A = Fraction(Y, n)
            chi = sum((Fraction(v) - A) ** 2 / A for v in y) / (n - 2)
            res["diagnostic"] = {"lambda_exact": "0", "A_exact": str(A), "chi2_per_dof_exact": str(chi)}
        else:
            model = Model(t, y)
            br, why, ev = find_root(model, P_LADDER[0], positive=False, deadline=deadline)
            if br:
                out = enclose_outputs(model, br[0], br[1], P_LADDER[0])
                res["diagnostic"] = _fmt(out) if out else {"note": "enclosure failed"}
            else:
                res["diagnostic"] = {"note": why}
        return _done(res, t0)
    # status 7: exact fit
    ef, ef_detail = exact_fit(t, y)
    res["exact_fit_test"] = {"result": ef, "detail": ef_detail}
    if ef is True:
        i2 = next(i for i in range(len(t)) if t[i] != t[0])
        P = P_LADDER[0] + 64
        l_lo, l_hi = ln_bounds(Fraction(y[0], y[i2]), P)
        dt = t[i2] - t[0]
        lam = sorted([Fraction(l_lo, 1 << P) / dt, Fraction(l_hi, 1 << P) / dt])
        if t[0] == 0:
            A = (Fraction(y[0]), Fraction(y[0]))
        else:
            xs = sorted([lam[0] * t[0], lam[1] * t[0]])
            A = (y[0] * Fraction(exp_bounds(xs[0], P)[0], 1 << P), y[0] * Fraction(exp_bounds(xs[1], P)[1], 1 << P))
        out = {"lambda": tuple(lam), "A": A, "chi2_per_dof": (Fraction(0), Fraction(0)), "P_bits": P}
        res.update(status="ZERO_CHI2", proof="exact integer criterion (§8): all y>0 and (yi/y1)^(t2-t1) = (y2/y1)^(ti-t1)",
                   chi2_exact="0", **_fmt(out))
        return _done(res, t0)
    model = Model(t, y)
    last = None
    for P_rel in P_LADDER:
        br, why, ev = find_root(model, P_rel, positive=True, deadline=deadline)
        res.setdefault("attempts", []).append({"P_rel": P_rel, "root": why, "evaluations": ev})
        if not br:
            if why == "deadline":
                res.update(status="R2_TIMEOUT")
                return _done(res, t0)
            continue
        out = enclose_outputs(model, br[0], br[1], P_rel)
        if out is None:
            continue
        last = (out, br)
        kk = ("lambda", "chi2_per_dof") if "A_out_of_binary64" in out else ("lambda", "A", "chi2_per_dof")
        w = {k: rel_width(out[k]) for k in kk}
        widths_ok = all(v is not None and v <= Fraction(1, 1 << TARGET_REL_BITS) for v in w.values())
        rounds_ok = all(round_binary64(out[k])["status"] == "CORRECTLY_ROUNDED" for k in kk
                        if rel_width(out[k]) is not None)
        if widths_ok and rounds_ok:
            break
    if last is None:
        res.update(status="INCONCLUSIVE", detail="root bracket or enclosure not certified at any precision")
        return _done(res, t0)
    out, br = last
    chi_lo, chi_hi = out["chi2_per_dof"]
    if chi_lo <= 0 <= chi_hi:
        res.update(status="ZERO_UNRESOLVED" if ef is not False else "INCONCLUSIVE",
                   detail="chi2 interval contains 0", **_fmt(out))
        return _done(res, t0)
    kk = ("lambda", "chi2_per_dof") if "A_out_of_binary64" in out else ("lambda", "A", "chi2_per_dof")
    widths_ok = all((rel_width(out[k]) or 1) <= Fraction(1, 1 << TARGET_REL_BITS) for k in kk)
    res.update(status="OK" if widths_ok else "INCONCLUSIVE",
               proof="sign change of strictly increasing S on certified bracket; outward-rounded enclosures",
               root_bracket_lambda=[_sci(br[0] * model.Q, 50), _sci(br[1] * model.Q, 50)], **_fmt(out))
    return _done(res, t0)


def _fmt(out):
    d = {"P_bits_final": out["P_bits"]}
    keys = ("lambda", "A", "chi2_per_dof")
    if "A_out_of_binary64" in out:
        kind, lnA = out["A_out_of_binary64"]
        d["A"] = {"status": kind, "ln_A_lo": _sci(lnA[0], 50), "ln_A_hi": _sci(lnA[1], 50),
                  "binary64": {"status": kind, "value": "inf" if kind.startswith("OVER") else "0.0",
                               "proof": "certified ln A interval outside binary64 range"}}
        keys = ("lambda", "chi2_per_dof")
    for k in keys:
        lo, hi = out[k]
        rw = rel_width((lo, hi))
        d[k] = {"lo": _sci(lo, 50), "hi": _sci(hi, 50),
                "lo_exact": f"{lo.numerator}/{lo.denominator}" if lo.denominator.bit_length() < 4000 else "omitted(size)",
                "hi_exact": f"{hi.numerator}/{hi.denominator}" if hi.denominator.bit_length() < 4000 else "omitted(size)",
                "rel_width": _sci(rw, 6) if rw is not None else ("0" if lo == hi else "contains_0"),
                "binary64": round_binary64((lo, hi)) if (lo != 0 or hi != 0) else {"status": "EXACT_ZERO", "value": 0.0, "repr": "0.0"}}
    return d


def _done(res, t0):
    res["seconds"] = round(time.monotonic() - t0, 4)
    return res


def code_sha256():
    with open(__file__, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


if __name__ == "__main__":
    import sys
    for line in sys.stdin:
        if line.strip():
            print(json.dumps(run_case(json.loads(line)), ensure_ascii=False))
