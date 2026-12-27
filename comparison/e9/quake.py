#!/usr/bin/env python3
"""E9. Usage:
python quake.py fetch NEW_FOLDER                     USGS catalogue 2006 to 2026-10-01
python quake.py jobs FOLDER NEW_JOB_FOLDER
python quake.py forecast FOLDER JOBS LAB.tsv OUT_FOLDER
python quake.py check PREDICTION.json OUT_FOLDER     only from 2027-04-15"""
import csv, datetime as dt, hashlib, json, math, sys, time, urllib.request
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from pathlib import Path
import numpy as np

URL = ("https://earthquake.usgs.gov/fdsnws/event/1/query?format=csv&eventtype=earthquake&minmagnitude=4.95"
       "&orderby=time-asc&starttime=%s&endtime=%s")
CLASSES = ["5.5-5.9", "6.0-6.4", "6.5-6.9", "7.0-7.4", "7.5-7.9", "8.0 and more"]


def fetch(start, end, path):
    for attempt in range(5):
        try:
            data = urllib.request.urlopen(URL % (start, end), timeout=120).read(); break
        except OSError as problem:
            if attempt == 4: sys.exit("STOP: USGS not reachable: %s" % problem)
            time.sleep(20)
    if not data.startswith(b"time,"): sys.exit("STOP: unexpected answer from USGS")
    rows = data.count(b"\n") - 1
    if rows >= 19999: sys.exit("STOP: answer may be cut off")
    path.write_bytes(data); print(path.name, rows, "rows", hashlib.sha256(data).hexdigest())


def read(paths):
    out, seen = [], set()
    for p in paths:
        for r in csv.DictReader(open(p, encoding="utf-8")):
            if r["id"] in seen: continue
            seen.add(r["id"]); out.append((r["time"][:10], int(Decimal(r["mag"]).quantize(Decimal("0.1"), ROUND_HALF_UP) * 10)))
    return out                                      # magnitude in tenths


def quarters(first, last):
    edges = [dt.date(y, m, 1) for y in range(first, last + 1) for m in (1, 4, 7, 10)] + [dt.date(last + 1, 1, 1)]
    return list(zip(edges, edges[1:]))


def classes(events):
    y = np.zeros(6, int)
    for _, m in events:
        if m >= 55: y[min((m - 55) // 5, 5)] += 1
    return y


def between(events, a, b):
    return [e for e in events if a.isoformat() <= e[0] < b.isoformat()]


mode = sys.argv[1]
if mode == "fetch":
    out = Path(sys.argv[2]); out.mkdir()
    for year in range(2006, 2027):
        fetch("%d-01-01" % year, "%d-01-01" % (year + 1) if year < 2026 else "2026-10-01", out / ("%d.csv" % year))

elif mode == "jobs":
    events = between(read(sorted(Path(sys.argv[2]).glob("20*.csv"))), dt.date(2006, 1, 1), dt.date(2026, 1, 1)); out = Path(sys.argv[3]); out.mkdir()
    for name, start in (("M55", 55), ("M50", 50)):
        edges = range(start, 95, 5); y = [sum(e <= m < e + 5 for _, m in events) for e in edges]
        if sum(y) != sum(m >= start for _, m in events): sys.exit("STOP: event above 9.4")
        (out / (name + ".job.json")).write_text(json.dumps({"format_version": "1.0", "instrument_id": "k9-hp-v0.4",
            "input": {"case_id": "E9-" + name, "metadata": {"t_unit": "1"}, "t": ["%.1f" % (e / 10) for e in edges], "y": y}}))
        print(name, y)

elif mode == "forecast":
    folder, jobs, out = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[5]); events = read(sorted(folder.glob("20*.csv")))
    lab = {r["case"]: r for r in csv.DictReader(open(sys.argv[4]), delimiter="\t")}; lines = []; say = lines.append; rate = {}
    say("===== E9. EARTHQUAKES BY MAGNITUDE, WORLD, 2006-2025 =====")
    for name in ("M55", "M50"):
        d = json.loads((jobs / (name + ".job.json")).read_text())["input"]; t = np.array([float(v) for v in d["t"]]); y = np.array(d["y"], float); r = lab[name]
        if not r["lambda_exact"]: say("%s: Laboratory gave no lambda (%s)" % (name, r["status"])); continue
        lam = float(Fraction(r["lambda_exact"])); w = np.exp(-lam * (t - t[0])); p = w / w.sum(); mean = (p * t).sum()
        se = 1 / math.sqrt(y.sum() * (p * (t - mean) ** 2).sum()); rate[name] = lam, se; use = y > 0
        line = -np.polyfit(t[use], np.log10(y[use]), 1)[0]; b, sb = lam / math.log(10), se / math.log(10)
        say("%s events %d  counts %s" % (name, y.sum(), " ".join("%d" % v for v in y)))
        say("    Laboratory: lambda %.6f, b = %.4f +- %.4f, chi2/(n-2) %.2f, verify %s" % (lam, b, sb, float(Fraction(r["chi2_exact"])), r["verify"]))
        say("    straight line through logarithms: b = %.4f, difference %+.1f standard errors" % (line, (line - b) / sb))
    if "M55" not in rate: sys.exit("STOP: no forecast without lambda")
    lam, se = rate["M55"]; random = np.random.default_rng(20270101); history = [classes(between(events, a, b)) for a, b in quarters(2006, 2025)]
    days = np.array([(b - a).days for a, b in quarters(2006, 2025)]); totals = np.array([h.sum() for h in history]) * 90 / days
    n = np.rint(random.choice(totals, 100000)).astype(int); r = random.normal(lam, se, 100000)
    p = (1 - np.exp(-r / 2))[:, None] * np.exp(-r[:, None] / 2 * np.arange(5)); p = np.column_stack([p, 1 - p.sum(1)])
    draws = random.multinomial(n, p); large = draws[:, 1:].sum(1)
    low, mid, high = np.percentile(draws, [2.5, 50, 97.5], axis=0); l6, m6, h6 = np.percentile(large, [2.5, 50, 97.5])
    average = (np.array(history) * 90 / days[:, None]).mean(0)
    answer = {"made_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(), "from": "2027-01-01", "to": "2027-04-01", "lambda": lam, "classes": CLASSES,
              "low": low.tolist(), "median": mid.tolist(), "high": high.tolist(), "average": average.tolist(),
              "all_6_and_more": [l6, m6, h6], "chance_of_8_or_more": float((draws[:, 5] > 0).mean())}
    (out / "PREDICTION.json").write_text(json.dumps(answer, indent=1))
    say(""); say("FORECAST for 2027-01-01 to 2027-03-31 (UTC), whole world, made %s UTC" % answer["made_at_utc"][:19])
    say("   magnitude       median   95 % band     plain average")
    for i, c in enumerate(CLASSES): say("   %-13s %7.0f   %4.0f - %-4.0f   %9.1f" % (c, mid[i], low[i], high[i], average[i]))
    say("   %-13s %7.0f   %4.0f - %-4.0f   %9.1f" % ("all 6.0+", m6, l6, h6, average[1:].sum()))
    say("   chance of at least one earthquake of 8.0 or more: %.0f %%" % (100 * answer["chance_of_8_or_more"]))
    say(""); say("CHECK ON THE PAST: 2026, not used for the fit, but already over"); good = 0
    for a, b in quarters(2026, 2026)[:3]:
        y = classes(between(events, a, b)); ok = (y >= low) & (y <= high); good += ok.sum()
        say("   from %s: %s   all 6.0+: %d %s" % (a, "  ".join("%d%s" % (v, "" if k else " OUTSIDE") for v, k in zip(y, ok)), y[1:].sum(), "inside" if l6 <= y[1:].sum() <= h6 else "OUTSIDE"))
    say("   inside the bands: %d of 18" % good)
    (out / "E9_FORECAST.txt").write_text("\n".join(lines) + "\n"); print("\n".join(lines))

else:
    if dt.datetime.now(dt.timezone.utc).date() < dt.date(2027, 4, 15): sys.exit("STOP: the check is allowed from 2027-04-15")
    p, out = json.loads(Path(sys.argv[2]).read_text()), Path(sys.argv[3]); fetch(p["from"], p["to"], out / "2027Q1.csv")
    y = classes(between(read([out / "2027Q1.csv"]), dt.date(2027, 1, 1), dt.date(2027, 4, 1))); lines = ["===== E9. FORECAST MADE %s UTC, CHECKED =====" % p["made_at_utc"][:19]]
    for i, c in enumerate(CLASSES): lines.append("%-13s forecast %5.0f (%.0f - %.0f)  observed %4d  %s" % (c, p["median"][i], p["low"][i], p["high"][i], y[i], "inside" if p["low"][i] <= y[i] <= p["high"][i] else "OUTSIDE"))
    l6, m6, h6 = p["all_6_and_more"]; v = y[1:].sum(); lines.append("%-13s forecast %5.0f (%.0f - %.0f)  observed %4d  %s" % ("all 6.0+", m6, l6, h6, v, "inside" if l6 <= v <= h6 else "OUTSIDE"))
    (out / "E9_CHECK.txt").write_text("\n".join(lines) + "\n"); print("\n".join(lines))
