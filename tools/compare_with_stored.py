#!/usr/bin/env python3
"""Compare a new comparison run with the stored results of 2026-12-02.
Usage: python compare_with_stored.py NEW_DIR STORED_DIR
Reports every difference except run time. Never fails the run by itself."""
import csv, sys
from pathlib import Path
new, old = map(Path, sys.argv[1:])
for name, keys in (("PY_RESULTS.tsv", ("case", "tool")), ("R_RESULTS.tsv", ("case",)),
                   ("E2_SUMMARY.tsv", ("design", "method")), ("CERTIFIED_VALUES.tsv", ("case_id",))):
    if not (new / name).is_file():
        continue
    a, b = ([row for row in csv.DictReader(open(d / name), delimiter="\t", quoting=csv.QUOTE_NONE)] for d in (new, old))
    index = {tuple(r[k] for k in keys): r for r in b}
    same = 0
    for row in a:
        key = tuple(row[k] for k in keys)
        before = index.pop(key, None)
        changed = ["NEW_ROW"] if before is None else [k for k in row if k != "seconds" and row[k] != before[k]]
        same += not changed
        for k in changed:
            print("DIFF", name, "/".join(key), k, "" if before is None else "%s -> %s" % (before[k][:60], row[k][:60]))
    print("%s: rows=%d identical=%d missing=%d" % (name, len(a), same, len(index)))
