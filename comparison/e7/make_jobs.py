#!/usr/bin/env python3
"""E7: job files. Usage: python make_jobs.py TASKS.json NEW_FOLDER"""
import json, sys
from pathlib import Path
tasks = json.loads(Path(sys.argv[1]).read_text())["tasks"]; out = Path(sys.argv[2]); out.mkdir()
t, y = tasks["Q3"]; tasks["Q3_SHIFTED"] = ([v - t[0] for v in t], y)
for name, (t, y) in tasks.items():
    (out / (name + ".job.json")).write_text(json.dumps({"format_version": "1.0", "instrument_id": "k9-hp-v0.4",
        "input": {"case_id": "E7-" + name, "metadata": {"t_unit": "1"}, "t": [str(v) for v in t], "y": y}}))
