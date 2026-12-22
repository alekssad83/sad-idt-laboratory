#!/usr/bin/env python3
"""E6: write job files and t,y tables.
Usage: python make_cases.py NEW_FOLDER REPO_ROOT PUBLISHED_JOBS      (real cases)
       python make_cases.py NEW_FOLDER --toy                         (invented numbers, script test only)"""
import csv, json, sys
from pathlib import Path

out = Path(sys.argv[1]); out.mkdir(); toy = sys.argv[2] == "--toy"
rows = ["case\tgroup\tn\tsum_y\tstep\tpartner"]


def case(name, group, t, y, step="1", partner=""):
    t, y = [str(v) for v in t], [int(v) for v in y]
    job = {"format_version": "1.0", "instrument_id": "k9-hp-v0.4",
           "input": {"case_id": "E6-" + name, "metadata": {"t_unit": "1"}, "t": t, "y": y}}
    (out / (name + ".job.json")).write_text(json.dumps(job))
    (out / (name + ".csv")).write_text("t,y\n" + "".join("%s,%d\n" % p for p in zip(t, y)))
    rows.append("\t".join(map(str, (name, group, len(t), sum(y), step, partner))))


def trial(name, group, vaccine, n_vaccine, placebo, n_placebo):
    # One row per participant: t = 0 placebo, t = 1 vaccine; y = 1 for a case. lambda = ln(risk ratio placebo/vaccine).
    case(name, group, [0] * n_placebo + [1] * n_vaccine,
         [1] * placebo + [0] * (n_placebo - placebo) + [1] * vaccine + [0] * (n_vaccine - vaccine))


def growth(name, group, start, step, k, y, partner):
    # Growing counts: the job uses t = -time. Text arithmetic in quarters of a unit keeps the numbers exact.
    from decimal import Decimal
    t = [-(Decimal(start) + Decimal(step) * i) for i in k]
    case(name, group, [format(v + 0, "f") for v in t], y, step, partner)


if toy:
    trial("TRIAL_A", "A_NONE", 0, 31, 5, 29); trial("TRIAL_ONE", "A_EXISTS", 1, 31, 5, 29)
    case("ONLY_FIRST", "A_NONE", range(5), [9, 0, 0, 0, 0]); case("ONLY_LAST", "A_NONE", range(5), [0, 0, 0, 0, 9])
    series = [1, 0, 2, 5, 4, 11, 13]
    case("ZEROS_DEATHS", "B", [-i for i in range(1, 8)], series)
else:
    root, jobs = Path(sys.argv[2]), Path(sys.argv[3])
    trial("TRIAL_A", "A_NONE", 0, 1005, 16, 978)
    trial("TRIAL_B", "A_NONE", 0, 1119, 18, 1110)
    trial("TRIAL_ONE", "A_EXISTS", 1, 1005, 16, 978)
    case("ONLY_FIRST", "A_NONE", range(8), [12] + [0] * 7)
    case("ONLY_LAST", "A_NONE", range(8), [0] * 7 + [12])
    case("ALL_ZERO", "A_NONE", range(8), [0] * 8)
    case("NEAR", "A_EXISTS", range(8), [12, 1] + [0] * 6)
    series = [int(r["y"]) for r in csv.DictReader(open(Path(__file__).parent / "AIDS_DEATHS.csv"))]
    case("ZEROS_DEATHS", "B", [-i for i in range(1, 15)], series)
    for name in ("ELEPHANTS", "CRABS"):
        data = json.loads((jobs / (name + ".job.json")).read_text())["input"]
        case("ZEROS_" + name, "B", data["t"], data["y"])
    table = list(csv.DictReader(open(root / "comparison/crd/v0.1/L3-01.csv")))
    first = min(int(r["t"]) for r in table)
    case("MILLION_RAW", "C_RAW", [r["t"] for r in table], [r["y"] for r in table], "1", "MILLION_FIXED")
    case("MILLION_FIXED", "C_FIXED", [int(r["t"]) - first for r in table], [r["y"] for r in table])
k = range(len(series))
growth("YEAR_RAW", "C_RAW", "1983", "0.25", k, series, "TIME_FIXED")
growth("UNIX_RAW", "C_RAW", "410227200", "7889400", k, series, "TIME_FIXED")
growth("TIME_FIXED", "C_FIXED", "0", "1", k, series, "")
(out / "CASES.tsv").write_text("\n".join(rows) + "\n"); print("\n".join(rows))
