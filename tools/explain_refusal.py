#!/usr/bin/env python3
"""Explain why Laboratory 1.0 refused a job.
Usage: lab run JOB.json --report-root NEW_FOLDER 2> refusal.json ; python explain_refusal.py refusal.json
Publication add-on. It only reads the first core's own answer, which Laboratory stores
in encoded form while showing the general message INSTRUMENT_ERROR.
Exit code 0: the first core names a property of the data (no solution exists, or fewer than three points). 1: any other case."""
import base64, json, sys

MEANING = {
    "NO_FINITE_MLE": "NO SOLUTION EXISTS for these data. All events lie at the first or at the last time,\n"
                     "so lambda runs to infinity. A finite lambda from another program is not a property of the data.",
    "INVALID_DOF": "TOO FEW POINTS: Laboratory requires three. Two points can have a finite lambda, but the fit cannot be tested.",
    "NONIDENTIFIABLE_ALL_ZERO": "NO SOLUTION EXISTS: all counts are zero.",
    "INCONCLUSIVE": "The calculation failed; this does NOT mean that no solution exists. If the times start far from\n"
                    "zero (years, timestamps), subtract the first time, divide by the step and run again.",
    "OK": "The first core found a solution, but the result could not be completed. One known cause: the times\n"
          "start far from zero and A becomes too large. Then subtract the first time and run again;\n"
          "lambda does not change. Another known cause: counts around 1e308.",
}
answer = json.loads(open(sys.argv[1]).read())
if answer.get("status") != "INSTRUMENT_ERROR":
    print("Status %s, domain %s: this is not an INSTRUMENT_ERROR." % (answer.get("status"), answer.get("domain_status"))); sys.exit(1)
status = None
for part in answer.get("transport_evidence") or []:
    if part.get("role") == "HP":
        try:
            result = json.loads(base64.b64decode(part["stdout"]["data_base64"]))["result"]
            pair = result["primary_50"]["status"], result["repeat_70"]["status"]
            status = pair[0] if pair[0] == pair[1] else None
        except (KeyError, TypeError, ValueError):
            pass
print("First core status:", status or "not available")
print(MEANING.get(status, "No explanation is known for this case."))
sys.exit(0 if status in ("NO_FINITE_MLE", "NONIDENTIFIABLE_ALL_ZERO", "INVALID_DOF") else 1)
