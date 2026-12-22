#!/usr/bin/env python3
"""Run the 36 prepared jobs once each and compare with the author's Mac.

Usage: python run_lab_suite.py LAB COMPARISON_DIR EXPECTED.json NEW_OUT_DIR
Every run is recorded. Nothing is repeated. Exit 0 only if all runs agree
with the expected exit code, status, domain status and exact numbers.
"""
import json, os, subprocess, sys, time
from pathlib import Path

lab, comparison, expected_path, out = map(Path, sys.argv[1:])
expected = json.loads(expected_path.read_text())["cases"]
out.mkdir()
out = out.resolve()
jobs = [("CRD-" + p.name[:-9], p) for p in sorted((comparison / "crd/v0.1").glob("*.job.json"))]
jobs += [(p.name[:-9], p) for p in sorted((comparison / "e3/v0.1").glob("*.job.json"))]
if {name for name, _ in jobs} != set(expected):
    sys.exit("STOP: the job list differs from the expected list")
rows = ["case\texit\tstatus\tdomain\tseconds\tverify\tagrees\tdifference"]
bad = 0
for name, job in jobs:
    folder = out / name
    folder.mkdir()
    started = time.monotonic()
    run = subprocess.run([str(lab), "run", str(job.resolve()), "--report-root", str(folder / "report")],
                         capture_output=True, stdin=subprocess.DEVNULL)
    seconds = time.monotonic() - started
    (folder / "stdout.json").write_bytes(run.stdout)
    (folder / "stderr.json").write_bytes(run.stderr)
    try:
        answer = json.loads(run.stdout if run.returncode == 0 else run.stderr)
    except ValueError:
        answer = {}
    verify = "-"
    if (folder / "report").is_dir():
        check = subprocess.run([str(lab), "verify", str(folder / "report")], capture_output=True)
        verify = "PASS" if check.returncode == 0 else "FAIL"
    got = {"exit": run.returncode, "status": answer.get("status"),
           "domain_status": answer.get("domain_status"), "metric_results": answer.get("metric_results")}
    want = expected[name]
    difference = [key for key in got if got[key] != want[key]]
    if verify == "FAIL":
        difference.append("verify")
    bad += bool(difference)
    rows.append("\t".join(map(str, [name, got["exit"], got["status"], got["domain_status"] or "-",
                                    "%.2f" % seconds, verify, "NO" if difference else "YES",
                                    ",".join(difference) or "-"])))
    print(rows[-1], flush=True)
total = "TOTAL=%d AGREE=%d DIFFER=%d" % (len(jobs), len(jobs) - bad, bad)
(out / "SUITE.tsv").write_text("\n".join(rows) + "\n")
(out / "TOTAL.txt").write_text(total + "\n")
print(total)
sys.exit(1 if bad else 0)
