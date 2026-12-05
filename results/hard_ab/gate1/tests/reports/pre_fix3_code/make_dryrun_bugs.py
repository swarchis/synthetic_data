#!/usr/bin/env python3
"""hard_ab certifier dry-run bug list (PREREG.md, "Certificates (S2, paid)"): nov15's 22 kept medium and hard bugs of
gen_r3_opus, each with the new automated auditor's effect text, never nov15's.

    python3 experiments/hard_ab/make_dryrun_bugs.py > results/hard_ab/gate1/certify_dryrun_bugs.log

A bug is included when the new auditor's record for it (check (d)'s audit for hard bugs, dryrun_descriptions/medium
for medium bugs) has verdict "keep" and passes the record check (quotes found in spec.md, description clean). Its
witness outcome is reported, not required. The list puts the 13 bugs whose operators S6 keeps first (hard first),
so that attempt 2, which the $3 cap may cut short, reaches them first. Writes results/hard_ab/gate1/
certify_dryrun_bugs.json.

It writes nothing and exits 1 unless both audits have finished: each records dir needs summary.json with
selection_complete true (for an --only run, every listed candidate done instead), and every bug the list needs must
be done in its state.json. Bugs not audited yet are reported apart from bugs that were audited and not kept.
"""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import audit_check                                    # noqa: E402

G1 = REPO / "results" / "hard_ab" / "gate1"
NOV = REPO / "experiments" / "nov15" / "bugs" / "gen_r3_opus"
DESIGN = REPO / "designs_nov15" / "gen_r3_opus"
RECORDS = {"hard": G1 / "check_d" / "audit", "medium": G1 / "dryrun_descriptions" / "medium"}
S6_DROPPED = ("reset_missing", "blocking_assign")


def read(p):
    return json.loads(p.read_text()) if p.exists() else None


def unfinished(d, summ, state):
    """Why the audit in records dir d has not finished: [] when it has."""
    name = d.relative_to(REPO) if d.is_relative_to(REPO) else d
    if summ is None:
        return [f"{name}: no summary.json, the audit has not finished"]
    only = (summ.get("settings") or {}).get("only")         # audit.py --only, as given: "16,98"
    if only:
        left = [i for i in (int(x) for x in (only if isinstance(only, list) else str(only).split(",")))
                if (state["candidates"].get(str(i)) or {}).get("status") != "done"]
        return [f"{name}: --only run, listed candidates not done: {left}"] if left else []
    if "selection_complete" not in summ:
        return [f"{name}: summary.json has the old format, with no selection_complete"]
    return [] if summ["selection_complete"] is True else [f"{name}: summary.json says the selection is not complete"]


def main():
    top = json.loads((DESIGN / "meta.json").read_text())["top"]
    ctx = audit_check.Context((DESIGN / f"{top}.v").read_text(), (DESIGN / "spec.md").read_text(), top)
    sel = [r for r in json.loads((NOV / "selected.json").read_text()) if r["tier"] in ("medium", "hard")]
    sel.sort(key=lambda r: (r["op"] in S6_DROPPED, r["tier"] != "hard", r["idx"]))
    states, problems = {}, []
    for tier, d in RECORDS.items():
        states[tier] = read(d / "state.json") or {"candidates": {}}
        problems += unfinished(d, read(d / "summary.json"), states[tier])
    out, not_yet, not_kept = [], [], []
    for r in sel:
        d = RECORDS[r["tier"]]
        c = states[r["tier"]]["candidates"].get(str(r["idx"]))
        if (c or {}).get("status") != "done":
            not_yet.append((r, f"status {c.get('status')}" if c else "not in its audit's state.json"))
            continue
        o = c.get("outcome") or {}
        rp = d / "records" / f"m{r['idx']:04d}.json"
        rec = json.loads(rp.read_text()) if rp.exists() else None
        probs = audit_check.record_problems(rec, ctx) if rec else ["no record"]
        if rec is None or rec.get("verdict") != "keep" or probs:
            not_kept.append((r, rec.get("verdict") if rec else None, probs))
            continue
        out.append({"key": f"gen_r3_opus/m{r['idx']:04d}", "design": "designs_nov15/gen_r3_opus",
                    "bugs": "experiments/nov15/bugs/gen_r3_opus", "idx": r["idx"], "tier": r["tier"], "op": r["op"],
                    "s6_kept_op": r["op"] not in S6_DROPPED, "effect": rec["effect"],
                    "auditor_witness_ok": bool(o.get("kept"))})
    if problems or not_yet:
        print("REFUSED: certify_dryrun_bugs.json was not written. It needs both audits finished and every bug done:")
        for p in problems:
            print(f"  {p}")
    else:
        (G1 / "certify_dryrun_bugs.json").write_text(json.dumps(out, indent=1) + "\n")
        print(f"{len(out)} of {len(sel)} bugs have a new auditor description that passes the check "
              f"({sum(b['s6_kept_op'] for b in out)} of them with operators S6 keeps; "
              f"{sum(b['auditor_witness_ok'] for b in out)} with a working auditor witness)")
    for r, why in not_yet:
        print(f"  not audited yet m{r['idx']:04d} ({r['tier']}, {r['op']}): {why}")
    for r, verdict, probs in not_kept:
        print(f"  audited, not kept m{r['idx']:04d} ({r['tier']}, {r['op']}): auditor verdict {verdict}; {probs[:1]}")
    if problems or not_yet:
        sys.exit(f"REFUSED: certify_dryrun_bugs.json not written ({len(problems)} audit problem(s), "
                 f"{len(not_yet)} bug(s) not audited yet)")


if __name__ == "__main__":
    main()
