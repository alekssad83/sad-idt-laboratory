#!/usr/bin/env python3
"""E9, the check of the forecast. Needs only Python 3.8 or later.

    python3 check_e9.py 2027Q1.csv 2027Q1_count.txt

It reads the catalogue of USGS, the number of events that USGS gives for the same
query, and the forecast. It prints the result. It does not use the network and
writes no file. How the two input files are fetched and published:
AMENDMENT_2026-12-27.md."""
import csv, datetime as dt, hashlib, io, json, re, sys
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

PREDICTION = Path(__file__).resolve().parents[2] / "results" / "e9-2026-12-23" / "PREDICTION.json"
PREDICTION_SHA256 = "cb870d49d5e8bf19199190d4c6fc88a1038c31d6ebf79132273e8f77514fb68d"
START, END = "2027-01-01", "2027-04-01"


def stop(text):
    sys.exit("STOP, no result: " + text)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def moment(text):
    """A real UTC time, or None."""
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?Z", text): return None
    for form in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return dt.datetime.strptime(text, form)
        except ValueError:
            pass


def table(data, announced):
    """Every row must be a whole, different event of the query, and their number the one that USGS gives."""
    try:
        rows = list(csv.reader(io.StringIO(data.decode("utf-8"), newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error) as problem:
        stop("the catalogue is not a CSV table (%s)" % problem)
    if not data.endswith(b"\n") or not rows: stop("the catalogue is cut off")
    head, rows = rows[0], rows[1:]
    if any(head.count(name) != 1 for name in ("time", "mag", "id", "type")): stop("the catalogue has other columns")
    if not re.fullmatch(rb"[0-9]+\s*", announced): stop("the count file is not a number")
    if len(rows) != int(announced): stop("the catalogue has %d rows, USGS counts %d" % (len(rows), int(announced)))
    if not rows: stop("the catalogue has no events, which cannot be right for a whole quarter")
    first, last = moment(START + "T00:00:00Z"), moment(END + "T00:00:00Z")   # USGS includes the end itself
    out, ids, before = [], set(), first
    for number, row in enumerate(rows, 2):
        if len(row) != len(head): stop("line %d of the catalogue is not whole" % number)
        r = dict(zip(head, row)); time = moment(r["time"])
        if not re.fullmatch(r"\S+", r["id"]): stop("line %d of the catalogue has no proper id" % number)
        if r["id"] in ids: stop("line %d of the catalogue repeats the event %s" % (number, r["id"]))
        if time is None or not before <= time <= last: stop("line %d of the catalogue has a wrong time or is out of order" % number)
        if not re.fullmatch(r"[0-9](\.[0-9]+)?", r["mag"]) or Decimal(r["mag"]) < Decimal("4.95"): stop("line %d of the catalogue has a wrong magnitude" % number)
        if r["type"] != "earthquake": stop("line %d of the catalogue is not an earthquake" % number)
        ids.add(r["id"]); before = time; out.append(r)
    return out


def classes(rows):
    """The rules of quake.py: magnitude to one decimal, halves up, six classes. Each id occurs once, see table()."""
    y = [0] * 6
    for r in rows:
        tenths = int(Decimal(r["mag"]).quantize(Decimal("0.1"), ROUND_HALF_UP) * 10)
        if START <= r["time"][:10] < END and tenths >= 55: y[min((tenths - 55) // 5, 5)] += 1
    return y


def main():
    if len(sys.argv) != 3: sys.exit(__doc__)
    if dt.datetime.now(dt.timezone.utc).date() < dt.date(2027, 4, 15): stop("the check is allowed from 2027-04-15")
    try:                                             # each file is read once; what is read is what is checked and used
        catalogue, announced, prediction = (Path(p).read_bytes() for p in (sys.argv[1], sys.argv[2], PREDICTION))
    except OSError as problem:
        stop(str(problem))
    if sha(prediction) != PREDICTION_SHA256: stop("PREDICTION.json is not the published forecast")
    rows = table(catalogue, announced); y = classes(rows); p = json.loads(prediction); good = 0
    lines = ["===== E9. FORECAST MADE %s UTC, CHECKED =====" % p["made_at_utc"][:19],
             "forecast SHA-256    " + sha(prediction), "catalogue SHA-256   " + sha(catalogue),
             "catalogue rows      %d, as counted by USGS" % len(rows), "",
             "magnitude      observed   middle   95 % band            plain average"]
    line = "%-13s %9d %8.0f   %4.0f - %-4.0f %-8s %9.1f"
    for i, name in enumerate(p["classes"]):
        ok = p["low"][i] <= y[i] <= p["high"][i]; good += ok
        lines.append(line % (name, y[i], p["median"][i], p["low"][i], p["high"][i], "inside" if ok else "OUTSIDE", p["average"][i]))
    low, middle, high = p["all_6_and_more"]; large = sum(y[1:]); ok = low <= large <= high
    lines.append(line % ("all 6.0+", large, middle, low, high, "inside" if ok else "OUTSIDE", sum(p["average"][1:])))
    lines += ["", "H9.5 at least 5 of 6 classes inside:   %s (%d of 6)" % ("YES" if good >= 5 else "NO", good),
              "H9.6 all of 6.0 and more inside:       %s" % ("YES" if ok else "NO")]
    print("\n".join(lines))


if __name__ == "__main__":
    main()
