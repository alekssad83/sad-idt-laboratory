#!/usr/bin/env python3
"""E6 part B: simulated series with a known truth. Usage: python trend.py OUT_FOLDER_EXISTING REPLICATES SEED"""
import json, sys
from pathlib import Path
import numpy as np

out, count, seed = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
PLANS = {"GROWTH": (0.3, -0.25, np.arange(1.0, 15.0)), "DECAY": (float(np.log(20.0)), 0.3, np.arange(0.0, 15.0))}


def line(t, z):
    return -np.polyfit(t, z, 1)[0]


def poisson(t, y):
    level, rate = np.log(y.mean()), 0.0          # Newton with step halving; the function is concave
    def value(a, r): return np.sum(y * (a - r * t) - np.exp(a - r * t))
    for _ in range(200):
        m = np.exp(level - rate * t)
        g = np.array([np.sum(y - m), -np.sum(t * (y - m))])
        h = np.array([[np.sum(m), -np.sum(t * m)], [-np.sum(t * m), np.sum(t * t * m)]])
        move = np.linalg.solve(h, g); size = 1.0
        while size > 1e-9 and value(level + size * move[0], rate + size * move[1]) < value(level, rate) - 1e-9:
            size /= 2
        level += size * move[0]; rate += size * move[1]
        if abs(move[1]) < 1e-13 * max(1.0, abs(rate)):
            return rate
    return float("nan")


rows = ["plan\tmethod\tused\ttrue_lambda\tmean_error_percent\trmse_percent"]
for number, (plan, (level, rate, t)) in enumerate(PLANS.items()):
    random = np.random.default_rng([seed, number]); found = {k: [] for k in ("poisson", "drop_zeros", "plus_1", "plus_half")}
    skipped = zero = made = 0
    while made < count:
        y = random.poisson(np.exp(level - rate * t)).astype(float)
        if np.sum(y > 0) < 3:
            skipped += 1; continue
        zero += bool(np.any(y == 0)); estimate = poisson(t, y)
        found["poisson"].append(estimate); found["drop_zeros"].append(line(t[y > 0], np.log(y[y > 0])))
        found["plus_1"].append(line(t, np.log(y + 1))); found["plus_half"].append(line(t, np.log(y + 0.5)))
        if made < 5:
            name = "SIM_%s_%d" % (plan, made + 1); sign = -1 if rate < 0 else 1
            job = {"format_version": "1.0", "instrument_id": "k9-hp-v0.4", "input": {"case_id": "E6-" + name,
                   "metadata": {"t_unit": "1"}, "t": [str(int(sign * v)) for v in t], "y": [int(v) for v in y]}}
            (out / (name + ".job.json")).write_text(json.dumps(job))
            with open(out / "SIM_NEWTON.tsv", "a") as f:
                f.write("%s\t%r\n" % (name, float(sign * estimate)))
        made += 1
    print("%s series=%d with_a_zero=%d skipped=%d not_converged=%d" % (plan, count, zero, skipped, int(np.isnan(found["poisson"]).sum())))
    for method, values in found.items():
        error = 100 * (np.array(values) - rate) / rate
        rows.append("%s\t%s\t%d\t%r\t%.3f\t%.3f" % (plan, method, np.sum(~np.isnan(error)), rate, np.nanmean(error), np.sqrt(np.nanmean(error ** 2))))
(out / "SIMULATION.tsv").write_text("\n".join(rows) + "\n"); print("\n".join(rows))
