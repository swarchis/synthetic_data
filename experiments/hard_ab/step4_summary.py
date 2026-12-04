#!/usr/bin/env python3
"""hard_ab step 4 summary: what the runner did with the 16 hard_ab seeds, from its own state.json.

    python3 experiments/hard_ab/step4_summary.py        (markdown on stdout; step4.sh saves it)

Per seed: stage, arm, generator calls (minutes, timed out or failed), GATES retries, the installed version's
counts (caught bugs, bug-task pool, survivors) and the time from the first generator call to install. Designs the
runner dropped are listed with its notes; they are reported, never regenerated.
"""

import json
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STATE = REPO / "experiments" / "gen_designs" / "state.json"
BRIEFS = Path(__file__).resolve().parent / "briefs.json"


def parse(t):
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(t, fmt)
        except (TypeError, ValueError):
            pass
    return None


def main():
    st = json.loads(STATE.read_text())
    rounds = {r["round"]: r for r in json.loads(BRIEFS.read_text())["rounds"]}
    run = st.get("runs", {}).get("hard_ab", {})
    print("# hard_ab step 4: generation summary\n")
    print(f"- Written {datetime.now().astimezone().isoformat(timespec='seconds')} from `experiments/gen_designs/state.json`.")
    print(f"- Run `hard_ab` started {run.get('started')}; plan-limit waits used {st.get('limit_waits', 0)}; "
          f"stopped: {st.get('stopped')}.\n")
    print("| Seed | Arm | Product | Stage | Generator calls (min) | GATES retries | Lines | Caught | Pool | "
          "Survived | Hours to install |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    counts, dropped = {}, []
    for rnd in sorted(rounds):
        r = rounds[rnd]
        for g in ("opus", "fable"):
            seed = f"gen_r{rnd}_{g}"
            d = st["designs"].get(seed)
            if d is None:
                print(f"| `{seed}` | {r['arm']} | {r['product']} | not started | | | | | | | |")
                continue
            calls = ", ".join(f"{c['minutes']:.0f}{' timeout' if c.get('timed_out') else ''}"
                              f"{'' if c.get('ok') else ' failed'}" for c in d.get("gen_calls", []))
            v = d["versions"][-1] if d.get("versions") else {}
            t0 = parse(d["gen_calls"][0]["start"]) if d.get("gen_calls") else None
            t1 = parse(v.get("installed")) if v else None
            hours = f"{(t1 - t0).total_seconds() / 3600:.1f}" if t0 and t1 else ""
            print(f"| `{seed}` | {r['arm']} | {r['product']} | {d['stage']} | {calls} | {d.get('gate_retries_total', 0)} "
                  f"| {v.get('lines', '')} | {v.get('caught', '')} | {v.get('pool', '')} | {v.get('survived', '')} "
                  f"| {hours} |")
            counts[(r["arm"], d["stage"])] = counts.get((r["arm"], d["stage"]), 0) + 1
            if d["stage"] == "dropped":
                dropped.append((seed, d.get("notes", []), d.get("last_gate", "")))
    print("\n## Stages per arm\n")
    for (arm, stage), n in sorted(counts.items()):
        print(f"- Arm {arm}, {stage}: {n}")
    if dropped:
        print("\n## Dropped (reported, not regenerated)\n")
        for seed, notes, gate in dropped:
            print(f"- `{seed}`: last gate {gate!r}; notes {notes}")


if __name__ == "__main__":
    main()
