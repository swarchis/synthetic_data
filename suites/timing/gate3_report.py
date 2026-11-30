#!/usr/bin/env python3
"""Write suites/timing/GATE3.md from the calibration records and the grader's own result files.

Every verdict input is checked against the task's current files: a grading counts only if both result.json
files (reference = the golden file, broken = the public file) were made with the task's current task.json, on
its hidden seeds and target, from exactly the file that was meant to be graded (calibrate.check_result).
"""

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

SUITE = Path(__file__).resolve().parent
CAL = SUITE / "runs" / "calibration"
sys.path.insert(0, str(SUITE))
from calibrate import check_result  # noqa: E402


def broken_median(task_id):
    p = CAL / "broken" / f"task_{task_id}" / "fmax.json"
    return statistics.median(json.loads(p.read_text())["fmax"].values()) if p.exists() else None


def results(row):
    """(reference result, broken result, problem): the two grader results if they are valid for the task."""
    t = SUITE / "tasks" / row["task_id"]
    task = json.loads((t / "hidden" / "task.json").read_text())
    f = task["files"][0]
    out, why = {}, []
    for who, src in (("reference", SUITE.parents[1] / "designs" / task["design"] / f), ("broken", t / "public" / f)):
        p = CAL / "gradetime" / row["task_id"] / who / "result.json"
        if not p.exists():
            why.append(f"{who}: no result")
            continue
        g = json.loads(p.read_text())
        bad = check_result(g, t, src.read_text())
        if bad:
            why.append(f"{who}: {bad}")
        else:
            out[who] = g
    return out.get("reference"), out.get("broken"), "; ".join(why)


def timing_only(g):
    sub = g.get("subscores") or {}
    return g.get("pass") is False and g.get("failed_at") == "fmax" and sub.get("function_rtl") is True \
        and sub.get("function_gls") is not False


def seconds(g):
    return round(sum(v.get("total", 0) for v in (g.get("seconds") or {}).values())) if g else None


def main():
    rows = json.loads((SUITE / "tasks" / "calibration.json").read_text())
    dropped = json.loads((SUITE / "tasks" / "dropped.json").read_text()) if (SUITE / "tasks" / "dropped.json").exists() else {}
    rows = [r for r in rows if r["task_id"] not in dropped]
    on_disk = {t.name for t in (SUITE / "tasks").glob("tm_*") if (t / "hidden" / "meta.json").exists() and t.name not in dropped}
    kept = [r for r in rows if r["keep"]]
    res = {r["task_id"]: results(r) for r in kept}
    graded = [r for r in kept if res[r["task_id"]][0] and res[r["task_id"]][1]]
    ref_ok = sum(1 for r in graded if res[r["task_id"]][0].get("pass") is True)
    brk_fail = sum(1 for r in graded if res[r["task_id"]][1].get("pass") is False)
    brk_timing = sum(1 for r in graded if timing_only(res[r["task_id"]][1]))
    seeds = [tuple(json.loads((SUITE / "tasks" / r["task_id"] / "hidden" / "task.json").read_text())["pnr"]["seeds"])
             for r in kept]
    designs, tiers = Counter(r["design"] for r in kept), Counter(r["tier"] for r in kept)
    versions = Counter(g.get("grader") for r in graded for g in res[r["task_id"]][:2])
    checks = {"40 to 60 tasks": 40 <= len(kept) <= 60, "4+ designs": len(designs) >= 4, "3 tiers": len(tiers) >= 3,
              "every generated task calibrated": on_disk <= {r["task_id"] for r in rows},
              "every task graded on its current files": len(graded) == len(kept),
              "reference passes on its hidden seeds": ref_ok == len(graded),
              "broken fails": brk_fail == len(graded),
              "broken fails on timing only (every behavior check passes)": brk_timing == len(graded),
              "no hidden-seed set shared between tasks": len(set(seeds)) == len(seeds)}
    passed = all(checks.values())
    L = ["# GATE 3: calibration", "",
         f"Verdict: **{'PASS' if passed else 'FAIL'}**. {len(kept)} tasks over {len(designs)} designs "
         f"({', '.join(f'{d} {n}' for d, n in sorted(designs.items()))}) and {len(tiers)} tiers "
         f"({', '.join(f'{t} {n}' for t, n in sorted(tiers.items()))}). Through the full grader on each task's own hidden "
         f"seeds: reference passes {ref_ok}/{len(graded)}, broken fails {brk_fail}/{len(graded)} (on timing only: "
         f"{brk_timing}/{len(graded)}). Grader versions: "
         f"{', '.join(f'{v} ({n} gradings)' for v, n in versions.items()) or '-'}.", "",
         "Checks: " + "; ".join(f"{k} {'yes' if v else 'NO'}" for k, v in checks.items()) + ".", "",
         "Rule: K = 5 hidden seeds, margin m = 0.10 (pass if median >= T and worst >= 0.9 T). T_hi = 5th percentile, over "
         "20,000 random 5-seed sets from the reference's 100 seeds, of s = min(median, worst / 0.9): the reference "
         "passes >= 95% of hidden-seed sets for any T <= T_hi. T_lo = s of the best 5 of 20 seeds of the broken design "
         "and of every partial fix (each break alone, for multi-break tasks): no seed set of those passes for T > T_lo. "
         "T = T_lo + 0.6 (T_hi - T_lo). The target T is public (TASK.md and spec.md); the margin and the seeds are "
         "hidden. Hidden seeds: 5 per task from 10000-99999, drawn with secrets.SystemRandom (not reproducible from "
         "the code, no set shared between tasks) and redrawn until the reference passes on that exact set. A grading "
         "counts only if its result.json was made from the task's current task.json, seeds, target and file. Fmax in "
         "MHz; grading time in seconds (sum of both containers' stage times, measured with 3 gradings in parallel).", "",
         "| Task | Design | Tier | Breaks | Ref median (100 seeds) | Broken median (20 seeds) | T_lo | T_hi | Target | "
         "Ref on hidden seeds (median / worst) | Broken on hidden seeds (median) | Broken passes behavior checks | "
         "Grading time ref / broken (s) |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(rows, key=lambda r: (r["design"], r["tier"], r["task_id"])):
        ref, brk, why = res.get(r["task_id"], (None, None, "not kept"))
        bm = broken_median(r["task_id"])
        rf, bf = (ref or {}).get("fmax") or {}, (brk or {}).get("fmax") or {}
        beh = "-"
        if brk:
            sub = brk.get("subscores") or {}
            beh = "yes" if sub.get("function_rtl") is True and sub.get("function_gls") is not False else "NO"
        L.append(f"| {r['task_id']} | {r['design']} | {r['tier']} | {r['breaks']} | {r['golden_median']:.2f} | "
                 f"{bm:.2f} | {r['t_lo']:.2f} | {r['t_hi']:.2f} | "
                 f"{r['target_mhz'] if r['keep'] else 'not kept'} | "
                 + (f"{rf['median']:.2f} / {rf['worst']:.2f}" if rf else (why or "-")) + " | "
                 + (f"{bf['median']:.2f}" if bf else "-") + f" | {beh} | {seconds(ref) or '-'} / {seconds(brk) or '-'} |")
    if dropped:
        L += ["", "Dropped after the task audits (not counted above):"] + [f"- {k}: {v}" for k, v in dropped.items()]
    if graded:
        t = [seconds(g) for r in graded for g in res[r["task_id"]][:2]]
        L += ["", f"Grading time over {len(t)} gradings: median {statistics.median(t):.0f} s, max {max(t):.0f} s."]
    (SUITE / "GATE3.md").write_text("\n".join(L) + "\n")
    print("\n".join(L[:5]))


if __name__ == "__main__":
    main()
