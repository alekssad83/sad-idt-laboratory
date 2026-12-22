#!/usr/bin/env python3
"""Turn a two-column table (header: t,y) into a Laboratory 1.0 job file.

Usage: python csv_to_job.py DATA.csv NEW_JOB.json [--unit day] [--id NAME]
t: plain decimal number, no exponent. y: non-negative whole count.
Publication add-on; nothing is corrected silently, a bad line stops the script.
"""
import argparse, csv, json, re, sys
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
p.add_argument("table", type=Path); p.add_argument("job", type=Path)
p.add_argument("--unit", default="unit"); p.add_argument("--id")
a = p.parse_args()
with open(a.table, newline="", encoding="utf-8-sig") as stream:
    rows = list(csv.reader(stream))
if not rows or [cell.strip().lower() for cell in rows[0]] != ["t", "y"]:
    sys.exit("STOP: the first line must be: t,y")
times, counts = [], []
for number, row in enumerate(rows[1:], 2):
    if not row or not any(cell.strip() for cell in row):
        continue
    cells = [cell.strip() for cell in row]
    if len(cells) != 2 or not re.fullmatch(r"[+-]?\d+(\.\d+)?", cells[0], re.ASCII):
        sys.exit("STOP: line %d: time must be a plain decimal number" % number)
    if not re.fullmatch(r"\d+", cells[1], re.ASCII):
        sys.exit("STOP: line %d: count must be a non-negative whole number" % number)
    times.append(cells[0]); counts.append(int(cells[1]))
job = {"format_version": "1.0", "instrument_id": "k9-hp-v0.4",
       "input": {"case_id": a.id or a.table.stem, "metadata": {"t_unit": a.unit}, "t": times, "y": counts}}
with open(a.job, "x", encoding="ascii") as stream:
    json.dump(job, stream)
print("JOB_CREATED: %s, %d points" % (a.job, len(times)))
