#!/usr/bin/env python3
"""Count the audit records under results/hard_ab/gate1 (tests/ aside) by folder and verdict, and list every keep
record whose input_limits is not empty (DEVIATIONS entry 4, "Not checked by code"). Free, read-only.

    python3 -B experiments/hard_ab/keep_limits.py | tee results/hard_ab/gate1/keep_limits.log

The dry run's descriptions come from check_d/audit (hard) and dryrun_descriptions/medium (medium).
"""

import json
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
G1 = REPO / "results" / "hard_ab" / "gate1"
DRYRUN = ("check_d/audit", "dryrun_descriptions/medium")


def main():
    counts, limited, bad = Counter(), [], []
    for p in sorted(G1.rglob("records/*.json")):
        rel = p.relative_to(G1)
        if rel.parts[0] == "tests":
            continue
        folder = str(rel.parent.parent)
        try:
            r = json.loads(p.read_text())
        except ValueError as e:
            bad.append(f"{rel}: {e}")
            continue
        counts[(folder, r.get("verdict"))] += 1
        if r.get("verdict") == "keep" and r.get("input_limits"):
            limited.append(str(rel))
    for (folder, verdict), n in sorted(counts.items()):
        print(f"{folder}: {verdict} {n}")
    keep = sum(n for (f, v), n in counts.items() if v == "keep")
    dry = sum(n for (f, v), n in counts.items() if v == "keep" and f in DRYRUN)
    print(f"keep records: {keep} ({dry} in {' and '.join(DRYRUN)}, the dry run's); "
          f"with a non-empty input_limits: {len(limited)} {limited}")
    if bad:
        print(f"unreadable: {bad}")


if __name__ == "__main__":
    main()
