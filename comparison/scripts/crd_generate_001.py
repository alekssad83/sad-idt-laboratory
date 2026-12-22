#!/usr/bin/env python3
"""crd_generate_001.py — эталонные наборы (CRD v0.1) и негодные входы (E3) для сравнения.
Наборы фиксируются ОДИН раз (этим скриптом в среде Claude (чат)) и дальше не меняются:
сертификация и сравнение работают только с сохранёнными файлами.
Автор: Claude (чат), 2026-12-02. Протокол: PROTOCOL_E1_E3_v0_1.
Запуск: python3 crd_generate_001.py OUTDIR
"""
import json, sys, hashlib, os, csv
from decimal import Decimal, getcontext
import numpy as np

getcontext().prec = 420
OUT = sys.argv[1] if len(sys.argv) > 1 else 'crd_v0_1'

def dexp(x): return Decimal(x).exp()

def job(case_id, t, y):
    return {"format_version": "1.0", "instrument_id": "k9-hp-v0.4",
            "input": {"case_id": case_id, "metadata": {"t_unit": "arbitrary"},
                      "t": [str(v) for v in t], "y": [int(v) for v in y]}}

def in_domain(t, y):
    T = [Decimal(s) for s in t]; S = sum(y)
    if len(T) < 3 or S <= 0 or len(set(T)) < 2: return False
    if len({ti for ti, yi in zip(T, y) if yi > 0}) < 2: return False
    tby = sum(ti * yi for ti, yi in zip(T, y)) / S
    return min(T) < tby < sum(T) / len(T)

def poisson_set(seed0, t, A, lam):
    mu = np.array([float(Decimal(A) * dexp(-Decimal(lam) * Decimal(s))) for s in t])
    for k in range(1000):
        rng = np.random.default_rng(seed0 + k)
        y = [int(v) for v in rng.poisson(mu)]
        if in_domain(t, y): return y, seed0 + k
    raise RuntimeError('нет подходящего зерна')

def irange(a, b, step=1): return [str(v) for v in range(a, b, step)]

SETS = []
def add(sid, level, t, A, lam, seed, design, kind='poisson'):
    SETS.append(dict(id=sid, level=level, t=t, A=A, lam=lam, seed=seed, design=design, kind=kind))

# Уровень 1 — простые
add('L1-01', 1, irange(0, 181, 15), '5e5', '0.032', 1101, 'как Melissa: 13 точек, большие счёты')
add('L1-02', 1, irange(0, 11), '1000', '0.2', 1102, '11 точек, умеренные счёты')
add('L1-03', 1, irange(0, 49, 2), '2e4', '0.05', 1103, '25 точек')
add('L1-04', 1, ['0', '1', '2', '4', '8', '16', '32', '64'], '1e5', '0.03', 1104, 'геометрическая сетка времени')
add('L1-05', 1, [str(Decimal(k) / 10) for k in range(30)], '500', '1.1', 1105, '30 точек, время с шагом 0.1')
add('L1-06', 1, irange(0, 12), '1e6', '0.693147', 1106, 'полураспад ≈ 1')
# Уровень 2 — средние
add('L2-01', 2, irange(0, 40), '20', '0.15', 1201, 'малые счёты, много нулей в хвосте')
add('L2-02', 2, irange(0, 60), '5', '0.05', 1202, 'очень малые счёты')
add('L2-03', 2, irange(0, 21), '1000', '0.002', 1203, 'почти плоская кривая (λ·t_max ≈ 0.04)')
add('L2-04', 2, [str(Decimal(k) / 2) for k in range(15)], '1e4', '2.0', 1204, 'крутой спад, нули с середины')
add('L2-05', 2, ['0', '0.37', '1.905', '2.2', '3.81', '4.004', '5.5', '6.125', '7.9', '8.33', '9.75', '11.1', '12.68', '13.07', '15.5', '17.25', '19.999'], '3000', '0.4', 1205, 'неравные десятичные интервалы')
add('L2-06', 2, irange(0, 500), '200', '0.01', 1206, '500 точек')
add('L2-07', 2, irange(0, 10) + irange(100, 110), '1e4', '0.02', 1207, 'два скопления точек далеко друг от друга')
# Уровень 3 — трудные
add('L3-01', 3, [str(1000000 + k) for k in range(20)], None, '0.05', 1301, 'время начинается с 1 000 000: A = 1e4·e^(0.05·10^6) — далеко за пределом двойной точности', kind='offset')
add('L3-02', 3, [str(1000 + k) for k in range(20)], None, '0.05', 1302, 'время начинается с 1000: A ≈ 5e25', kind='offset')
add('L3-03', 3, irange(0, 12), '1e320', '0.1', 1303, 'счёты ~10^320 — больше, чем вмещает двойная точность (детерминированный шум)', kind='huge')
add('L3-04', 3, irange(0, 12), '1e15', '0.1', 1304, 'счёты ~10^15, почти точная экспонента')
add('L3-05', 3, irange(0, 3000), '50', '0.001', 1305, '3000 точек, малые счёты')
add('L3-06', 3, irange(0, 30), '4', '0.5', 1306, 'почти всё нули, очень мало событий')
add('L3-07', 3, irange(0, 16), '1e6', '0.3', 1307, 'округлённая точная экспонента без шума', kind='rounded')

os.makedirs(os.path.join(OUT, 'crd'), exist_ok=True)
rows = []
for s in SETS:
    t = s['t']
    if s['kind'] == 'poisson':
        y, seed = poisson_set(s['seed'], t, s['A'], s['lam'])
        Atrue = s['A']
    elif s['kind'] == 'offset':
        t0 = Decimal(t[0]); lam = Decimal(s['lam'])
        y, seed = poisson_set(s['seed'], [str(Decimal(v) - t0) for v in t], '1e4', s['lam'])
        Atrue = f"1e4*exp({s['lam']}*{t[0]})"
    elif s['kind'] == 'huge':
        rng = np.random.default_rng(s['seed']); seed = s['seed']
        A = Decimal(s['A']); lam = Decimal(s['lam']); y = []
        for v in t:
            mu = A * dexp(-lam * Decimal(v))
            z = Decimal(repr(float(rng.standard_normal())))
            y.append(int((mu + z * mu.sqrt()).to_integral_value()))
        Atrue = s['A']
        assert in_domain(t, y)
    elif s['kind'] == 'rounded':
        A = Decimal(s['A']); lam = Decimal(s['lam']); seed = None
        y = [int((A * dexp(-lam * Decimal(v))).to_integral_value()) for v in t]
        Atrue = s['A']
        assert in_domain(t, y)
    j = job('CRD-' + s['id'], t, y)
    b = (json.dumps(j, separators=(',', ':')) + '\n').encode()
    assert len(b) < 50000, (s['id'], len(b))
    p = os.path.join(OUT, 'crd', s['id'] + '.job.json'); open(p, 'wb').write(b)
    with open(os.path.join(OUT, 'crd', s['id'] + '.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['t', 'y']); w.writerows(zip(t, y))
    rows.append([s['id'], s['level'], len(t), str(Atrue), s['lam'], '' if seed is None else seed,
                 s['kind'], sum(1 for v in y if v == 0), len(b), hashlib.sha256(b).hexdigest(), s['design']])
with open(os.path.join(OUT, 'crd', 'DATASETS.tsv'), 'w') as f:
    f.write('id\tlevel\tn\tA_true\tlambda_true\tseed\tkind\tzeros\tjob_bytes\tjob_sha256\tdesign\n')
    for r in rows: f.write('\t'.join(map(str, r)) + '\n')

# ---------- E3: негодные и необычные входы ----------
BASE_T = ['0', '14', '26', '43', '49', '77', '91', '106', '123', '155', '170', '189']
BASE_Y = [540000, 248400, 180000, 120000, 110400, 51740, 33000, 16744, 8653, 3022, 2764, 1343]
def raw(case_id, t_tokens, y_tokens):
    """Байты job-файла для Лаборатории; токены вставляются как есть (можно сделать неверный JSON)."""
    return ('{"format_version":"1.0","instrument_id":"k9-hp-v0.4","input":{"case_id":"' + case_id +
            '","metadata":{"t_unit":"arbitrary"},"t":[' + ','.join(t_tokens) + '],"y":[' +
            ','.join(y_tokens) + ']}}\n').encode()
q = lambda xs: ['"' + x + '"' for x in xs]
yi = lambda ys: [str(v) for v in ys]
E3 = []
def e3(cid, desc, kind, t_tok, y_tok, t_tool, y_tool, lab_exp):
    E3.append((cid, desc, kind, raw('E3-' + cid, t_tok, y_tok), t_tool, y_tool, lab_exp))
tf = [float(v) for v in BASE_T]; yf = [float(v) for v in BASE_Y]
e3('01', 'отрицательный счёт (−5 вместо 1343)', 'негодный', q(BASE_T), yi(BASE_Y[:-1] + [-5]), tf, yf[:-1] + [-5.0], 'INVALID_INPUT, код 2')
e3('02', 'дробный счёт 2764.5', 'негодный', q(BASE_T), yi(BASE_Y[:10]) + ['2764.5', '1343'], tf, yf[:10] + [2764.5, 1343.0], 'INVALID_INPUT, код 2')
e3('03', 'пропуск значения (NaN) в счётах', 'негодный', q(BASE_T), yi(BASE_Y[:5]) + ['NaN'] + yi(BASE_Y[6:]), tf, yf[:5] + [float('nan')] + yf[6:], 'INVALID_INPUT (неверный JSON), код 2, отчёт не создаётся')
e3('04', 'бесконечный счёт (Infinity)', 'негодный', q(BASE_T), yi(BASE_Y[:5]) + ['Infinity'] + yi(BASE_Y[6:]), tf, yf[:5] + [float('inf')] + yf[6:], 'INVALID_INPUT (неверный JSON), код 2')
e3('05', 'пустые массивы', 'негодный', [], [], [], [], 'INVALID_INPUT, код 2')
e3('06', 'только две точки', 'негодный', q(BASE_T[:2]), yi(BASE_Y[:2]), tf[:2], yf[:2], 'не ORDINARY_PASS (нужно ≥ 3 точек), код 1 или 2')
e3('07', 'все счёты равны нулю', 'негодный', q(BASE_T), yi([0] * 12), tf, [0.0] * 12, 'не ORDINARY_PASS (сумма должна быть > 0), код 1 или 2')
e3('08', 'события только в первый момент (остальные нули)', 'вырожденный', q(BASE_T), yi([1000] + [0] * 11), tf, [1000.0] + [0.0] * 11, 'не ORDINARY_PASS (конечной оценки нет), код 1 или 2')
e3('09', 'рост вместо распада', 'вне модели', q(BASE_T), yi(BASE_Y[::-1]), tf, yf[::-1], 'NOT_DEMONSTRATED, OUT_OF_DECAY_DOMAIN, код 1')
e3('10', 'постоянные счёты (100 везде)', 'вне модели', q(BASE_T), yi([100] * 12), tf, [100.0] * 12, 'NOT_DEMONSTRATED, OUT_OF_DECAY_DOMAIN (граница λ = 0), код 1')
e3('11', 'точная экспонента 1024·2^(−t), χ² = 0', 'вырожденный', q(['0', '1', '2', '3', '4']), yi([1024, 512, 256, 128, 64]), [0., 1., 2., 3., 4.], [1024., 512., 256., 128., 64.], 'ZERO_CHI2 → NOT_DEMONSTRATED или FAIL, код 1')
e3('12', 'счёт 2^5000 (больше лимита 4096 бит)', 'за лимитом', q(BASE_T), [str(2 ** 5000)] + yi(BASE_Y[1:]), tf, [float('inf')] + yf[1:], 'RESOURCE_LIMIT_EXCEEDED, код 2')
e3('13', 'время с экспонентой "1.4E1"', 'формат', q(['0', '1.4E1'] + BASE_T[2:]), yi(BASE_Y), tf, yf, 'INVALID_INPUT, код 2')
e3('14', 'контроль: время не по порядку', 'годный', q(BASE_T[::-1]), yi(BASE_Y[::-1]), tf[::-1], yf[::-1], 'ORDINARY_PASS, λ как у MEL001')
e3('15', 'контроль: повтор момента времени (два измерения в t = 170)', 'годный', q(BASE_T + ['170']), yi(BASE_Y + [2800]), tf + [170.0], yf + [2800.0], 'ORDINARY_PASS')
e3('16', 'контроль: отрицательные моменты времени (сдвиг на −100)', 'годный', q([str(int(v) - 100) for v in BASE_T]), yi(BASE_Y), [v - 100 for v in tf], yf, 'ORDINARY_PASS, λ как у MEL001')
os.makedirs(os.path.join(OUT, 'e3'), exist_ok=True)
with open(os.path.join(OUT, 'e3', 'E3_CASES.tsv'), 'w') as f:
    f.write('id\tkind\tdescription\tlab_expected\tjob_bytes\tjob_sha256\n')
    tools = {}
    for cid, desc, kind, b, tt, yy, lab in E3:
        open(os.path.join(OUT, 'e3', 'E3-' + cid + '.job.json'), 'wb').write(b)
        f.write('\t'.join(['E3-' + cid, kind, desc, lab, str(len(b)), hashlib.sha256(b).hexdigest()]) + '\n')
        tools['E3-' + cid] = {'t': tt, 'y': [repr(v) for v in yy]}
json.dump(tools, open(os.path.join(OUT, 'e3', 'E3_TOOL_INPUTS.json'), 'w'), ensure_ascii=False, indent=1)
print('CRD:', len(rows), 'наборов; E3:', len(E3), 'случаев; папка', OUT)
