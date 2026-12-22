#!/usr/bin/env python3
"""Run Laboratory once on each E4 job and compare with the printed numbers.
Usage: python check_published.py LAB JOB_FOLDER NEW_OUT_FOLDER
Exit 0 when every job was run and recorded, whatever the outcome."""
import csv, json, subprocess, sys
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from fractions import Fraction
from pathlib import Path

lab, jobs, out = map(Path, sys.argv[1:])
here = Path(__file__).resolve().parent
sign = {r["case"]: r["sign_of_t"] for r in csv.DictReader(open(here / "SOURCES.tsv"), delimiter="\t")}
out.mkdir(); out = out.resolve()


def number(text):
    value = Fraction(text)
    with localcontext() as context:
        context.prec = 50
        return Decimal(value.numerator) / Decimal(value.denominator)


def compare(value, printed, places):
    rounded = value.quantize(Decimal(1).scaleb(-int(places)), rounding=ROUND_HALF_EVEN)
    return "%s | printed %s | rounded %s | %s" % (value, printed, rounded,
                                                  "SAME" if rounded == Decimal(printed) else "DIFFERENT")


lines = []
for row in csv.DictReader(open(here / "PUBLISHED.tsv"), delimiter="\t"):
    case, folder = row["case"], out / row["case"]
    folder.mkdir()
    job = jobs / (case + ".job.json")
    run = subprocess.run([str(lab), "run", str(job.resolve()), "--report-root", str(folder / "report")],
                         capture_output=True, stdin=subprocess.DEVNULL)
    (folder / "stdout.json").write_bytes(run.stdout); (folder / "stderr.json").write_bytes(run.stderr)
    answer = json.loads(run.stdout if run.returncode == 0 else run.stderr)
    lines += ["", "%s  exit=%d status=%s domain=%s n=%d" % (case, run.returncode, answer.get("status"),
              answer.get("domain_status"), len(json.loads(job.read_text())["input"]["y"])),
              "  method in the source: " + row["method"]]
    metrics = answer.get("metric_results") or {}
    if not metrics or metrics["lambda"]["hp_primary_50_exact"] is None:
        lines.append("  NO ESTIMATE")
        continue
    check = subprocess.run([str(lab), "verify", str(folder / "report")], capture_output=True)
    rate = number(metrics["lambda"]["hp_primary_50_exact"])
    slope = rate if sign.get(case) == "-1" else rate.copy_negate()
    with localcontext() as context:
        context.prec = 50
        intercept = number(metrics["A"]["hp_primary_50_exact"]).ln()
    lines += ["  slope b     : " + compare(slope, row["slope"], row["digits_after_point_slope"]),
              "  intercept a : " + compare(intercept, row["intercept"], row["digits_after_point_intercept"]),
              "  (b - printed b) / printed SE: %.3f" % ((slope - Decimal(row["slope"])) / Decimal(row["slope_se"])),
              "  chi2/(n-2)  : %.4f" % number(metrics["chi2_per_dof"]["hp_primary_50_exact"]),
              "  verify      : " + ("PASS" if check.returncode == 0 else "FAIL")]
text = "\n".join(lines[1:]) + "\n"
(out / "E4_RESULTS.txt").write_text(text)
print(text)
