#!/usr/bin/env python3
"""Print the totals of one exported CSV-S file (one run).

Usage:  python3 scripts/sum_scalars.py check_b.csv
Totals: sum over nodes of each counter, number of informed nodes, and
T = largest firstReceptionTime among informed nodes, in ms.
"""
import csv
import math
import sys
from collections import defaultdict

COUNTERS = ["sent", "received", "duplicates", "lost", "crashed",
            "late", "wrong", "byzantine", "informed"]

runs = defaultdict(lambda: defaultdict(float))
times = defaultdict(list)

with open(sys.argv[1], newline="") as f:
    for row in csv.DictReader(f):
        name, run = row["name"], row["run"]
        try:
            value = float(row["value"])
        except ValueError:
            continue
        if name in COUNTERS:
            runs[run][name] += value
        elif name == "firstReceptionTime" and not math.isnan(value):
            times[run].append(value)

for run in sorted(runs):
    totals = {k: int(runs[run].get(k, 0)) for k in COUNTERS}
    t_ms = round(max(times[run]) * 1000, 3) if times[run] else None
    print(run)
    print("  " + ", ".join(f"{k}={v}" for k, v in totals.items()))
    print(f"  T = {t_ms} ms")
