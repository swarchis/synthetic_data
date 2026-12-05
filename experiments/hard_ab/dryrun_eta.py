#!/usr/bin/env python3
"""hard_ab certifier dry run: an ETA from measured durations (the build prompt asks for one per background chain).

    python3 -B experiments/hard_ab/dryrun_eta.py > results/hard_ab/gate1/dryrun_eta.txt

Request time: the runner's Terra asks of 8 suites at 4 at a time (experiments/gen_designs/log.txt, "Terra ask 8
suites" to "Terra ask finished"), per request at 4 jobs. No Luna ask was timed there, so Luna is assumed as slow as
Terra. Check time: the GATE 1 audit's harness checks (results/hard_ab/gate1/check_d/audit/audit.log, "record
received" to the verdict lines; the same witness.check in Docker, 4 at a time). The request counts come from
certify_dryrun_estimate.json (dryrun.sh's order at $3).
"""

import json
import re
import statistics
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOG = REPO / "experiments" / "gen_designs" / "log.txt"
AUDIT = REPO / "results" / "hard_ab" / "gate1" / "check_d" / "audit" / "audit.log"
EST = REPO / "results" / "hard_ab" / "gate1" / "certify_dryrun_estimate.json"
T = r"\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\]"


def main():
    starts, per = {}, []
    for line in LOG.read_text().splitlines():
        m = re.match(T + r" (\S+): Terra ask 8 suites -> ", line)
        if m:
            starts[m.group(2)] = datetime.fromisoformat(m.group(1))
        m = re.match(T + r" (\S+): Terra ask finished rc=0", line)
        if m and m.group(2) in starts:
            per.append((datetime.fromisoformat(m.group(1)) - starts.pop(m.group(2))).total_seconds() / 8)
    received, checks = None, []
    for line in AUDIT.read_text().splitlines():
        m = re.match(T + r"\s+m\d+: record received", line)
        if m and received is None:
            received = datetime.fromisoformat(m.group(1))
        m = re.match(T + r"\s+m\d+: (keep|equivalent|not_in_spec)", line)
        if m and received is not None:
            checks.append((datetime.fromisoformat(m.group(1)) - received).total_seconds())
            received = None
    est = json.loads(EST.read_text())
    o = est["orders"][0]
    a1 = est["attempt1"]["requests"]
    a2 = {c: v["sent"] - a1 for c, v in o["cases"].items()}
    med, hi = statistics.median(per), max(per)
    chk = max(checks) if checks else 0
    print(f"Request time (runner log, {len(per)} Terra asks of 8 suites at 4 jobs): median {med / 60:.2f} min per "
          f"request, slowest ask {hi / 60:.2f} min per request.")
    print(f"Check time (GATE 1 audit, {len(checks)} groups of harness checks, 4 at a time): at most {chk:.0f} s per "
          f"group of 4.")
    for case, n2 in a2.items():
        n = a1 + n2
        checks_s = (a1 + n2) / 4 * chk
        print(f"{o['order']}, {case}: {a1} + {n2} requests, about {(n * med + checks_s) / 60:.0f} min at the median "
              f"rate, {(n * hi + checks_s) / 60:.0f} min at the slowest ask's rate.")


if __name__ == "__main__":
    main()
