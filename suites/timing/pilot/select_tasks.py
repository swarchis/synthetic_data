#!/usr/bin/env python3
"""Pick the pilot's tasks from the calibrated suite: up to N tasks, spread over tiers (easy, medium, hard as
evenly as the suite allows), within a tier round-robin over designs, and at each pick the task that shares the
fewest injected breaks with the tasks already picked (tasks built from the same break have correlated outcomes;
grade_pilot.py also reports per break). Writes pilot_tasks.txt.

    python3 suites/timing/pilot/select_tasks.py [--n 20]
"""

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=20)
    a = ap.parse_args()
    dropped = json.loads((SUITE / "tasks" / "dropped.json").read_text()) if (SUITE / "tasks" / "dropped.json").exists() else {}
    rows = [r for r in json.loads((SUITE / "tasks" / "calibration.json").read_text()) if r["task_id"] not in dropped
            and r["keep"] and (r.get("grading") or {}).get("reference", {}).get("pass") is True
            and (r.get("grading") or {}).get("broken", {}).get("pass") is False
            and (r.get("grading") or {}).get("broken", {}).get("failed_at") == "fmax"]
    if not rows:
        sys.exit("no task qualifies (graded, reference passes, broken fails on timing only)")
    breaks = {r["task_id"]: set(json.loads((SUITE / "tasks" / r["task_id"] / "hidden" / "meta.json").read_text())["breaks"])
              for r in rows}
    by = defaultdict(lambda: defaultdict(list))
    for r in sorted(rows, key=lambda r: r["task_id"]):
        by[r["tier"]][r["design"]].append(r["task_id"])
    tiers = [t for t in ("easy", "medium", "hard") if t in by]
    quota = {t: a.n // len(tiers) + (1 if i < a.n % len(tiers) else 0) for i, t in enumerate(tiers)}
    picked, used = [], set()

    def take(t, d):                 # the task of this design and tier sharing the fewest breaks with those picked
        x = min(by[t][d], key=lambda x: (len(breaks[x] & used), x))
        by[t][d].remove(x)
        used.update(breaks[x])
        picked.append((t, d, x))

    for t in sorted(tiers, key=lambda t: -("easy", "medium", "hard").index(t)):   # multi-break tiers first
        designs = sorted(by[t])
        while sum(1 for p in picked if p[0] == t) < quota[t] and any(by[t][d] for d in designs):
            for d in sorted(designs, key=lambda d: min((len(breaks[x] & used) for x in by[t][d]), default=99)):
                if by[t][d] and sum(1 for p in picked if p[0] == t) < quota[t]:
                    take(t, d)
    while len(picked) < a.n and any(by[t][d] for t in tiers for d in by[t]):      # a tier short of tasks:
        t = min((t for t in tiers if any(by[t].values())),                         # the extra pick goes to the
                key=lambda t: (sum(1 for p in picked if p[0] == t), tiers.index(t)))  # tier with the fewest picks
        d = min((d for d in by[t] if by[t][d]), key=lambda d: (min(len(breaks[x] & used) for x in by[t][d]), d))
        take(t, d)
    if len(picked) < a.n:
        print(f"warning: only {len(picked)} tasks qualify (asked for {a.n})")
    picked.sort(key=lambda p: (("easy", "medium", "hard").index(p[0]), p[1], p[2]))
    shared = sum(1 for i, p in enumerate(picked) if any(breaks[p[2]] & breaks[q[2]] for q in picked[:i] + picked[i + 1:]))
    (HERE / "pilot_tasks.txt").write_text("".join(f"{x}  # {t} {d}\n" for t, d, x in picked))
    print(f"{len(picked)} tasks:", {t: sum(1 for p in picked if p[0] == t) for t in tiers},
          f"designs {len({p[1] for p in picked})}, distinct breaks {len(used)}, tasks sharing a break with another {shared}")


if __name__ == "__main__":
    main()
