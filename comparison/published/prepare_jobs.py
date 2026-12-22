#!/usr/bin/env python3
"""Download the E4 data (fixed versions, checked SHA-256) and write job files.
Usage: python prepare_jobs.py NEW_FOLDER      (needs: pyreadr, pandas)"""
import csv, hashlib, json, sys, urllib.request
from pathlib import Path

here, out = Path(__file__).resolve().parent, Path(sys.argv[1])
out.mkdir()


def write(case, unit, times, counts):
    job = {"format_version": "1.0", "instrument_id": "k9-hp-v0.4",
           "input": {"case_id": case, "metadata": {"t_unit": unit}, "t": times, "y": counts}}
    (out / (case + ".job.json")).write_text(json.dumps(job))
    print("%s n=%d sum=%d" % (case, len(times), sum(counts)))


def plain(value, sign):
    text = repr(round(float(value), 6))
    if "e" in text or "n" in text:
        sys.exit("STOP: unusual number " + text)
    text = text[:-2] if text.endswith(".0") else text
    return text if sign == "1" or float(text) == 0 else "-" + text


for row in csv.DictReader(open(here / "SOURCES.tsv"), delimiter="\t"):
    with urllib.request.urlopen(row["url"], timeout=60) as answer:
        data = answer.read()
    if hashlib.sha256(data).hexdigest() != row["sha256"]:
        sys.exit("STOP: the downloaded file has changed: " + row["url"])
    name = out / ("source_" + row["case"] + Path(row["url"]).suffix)
    name.write_bytes(data)
    if name.suffix == ".rda":
        import pyreadr
        table = next(iter(pyreadr.read_r(str(name)).values()))
    else:
        import pandas
        table = pandas.read_csv(name)
    counts = [int(v) for v in table[row["y_column"]]]
    if [float(v) for v in table[row["y_column"]]] != [float(v) for v in counts]:
        sys.exit("STOP: a count is not a whole number: " + row["case"])
    write(row["case"], row["unit"], [plain(v, row["sign_of_t"]) for v in table[row["x_column"]]], counts)
    name.unlink()
rows = list(csv.DictReader(open(here / "XRAY.csv")))
write("XRAY", "6 minutes", [r["t"] for r in rows], [int(r["y"]) for r in rows])
