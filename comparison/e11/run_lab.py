#!/usr/bin/env python3
"""E11: run Laboratory once on every job. Usage: python run_lab.py LAB EXPLAIN CASE_FOLDER NEW_OUT_FOLDER"""
import json, subprocess, sys, time
from pathlib import Path

lab, explain, cases, out = map(Path, sys.argv[1:]); out.mkdir(); out = out.resolve()
rows = ["case\texit\tstatus\tdomain\tlambda_exact\tchi2_exact\tverify\tfirst_core\tseconds\tdiagnostic"]
for job in sorted(cases.glob("*.job.json")):
    name = job.name[:-9]; folder = out / name; folder.mkdir(); begin = time.time()
    run = subprocess.run([str(lab), "run", str(job.resolve()), "--report-root", str(folder / "report")],
                         capture_output=True, stdin=subprocess.DEVNULL)
    seconds = time.time() - begin
    (folder / "stdout.json").write_bytes(run.stdout); (folder / "stderr.json").write_bytes(run.stderr)
    try:
        answer = json.loads(run.stdout if run.returncode == 0 else run.stderr)
    except ValueError:
        answer = {"status": "NO_JSON"}
    metrics = answer.get("metric_results") or {}
    def value(key): return str((metrics.get(key) or {}).get("hp_primary_50_exact") or "")
    check = "-"
    if (folder / "report").is_dir():
        check = "PASS" if subprocess.run([str(lab), "verify", str(folder / "report")], capture_output=True).returncode == 0 else "FAIL"
    core = "-"
    if run.returncode != 0:
        said = subprocess.run([sys.executable, str(explain), str(folder / "stderr.json")], capture_output=True, text=True).stdout
        core = said.split("First core status:")[1].split("\n")[0].strip() if "First core status:" in said else "-"
    rows.append("\t".join(map(str, (name, run.returncode, answer.get("status"), answer.get("domain_status"), value("lambda"),
                value("chi2_per_dof"), check, core, "%.1f" % seconds, " ".join(str(answer.get("diagnostic") or "").split())[:150]))))
    print(rows[-1][:260], flush=True)
(out / "LAB.tsv").write_text("\n".join(rows) + "\n")
