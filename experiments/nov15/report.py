#!/usr/bin/env python3
"""nov15 step 6: numbers for RESULTS.md (the analysis fixed in PREREG.md).

    python3 experiments/nov15/report.py [--stage final|pre_fix]  > experiments/nov15/numbers.md

Reads results/nov15/<seed>/<solver>/testgen_*/ (results.jsonl, answers.jsonl, superseded_*), the frozen bug
tiers (experiments/nov15/bugs/<seed>/selected.json), and the original-design runs for comparison
(results/gen/final on the hard-designs branch via git, results/gen/rerun_20261114 and rerun_20261115).
"""

import json
import random
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
EXP = REPO / "experiments" / "nov15"
SEEDS = ["gen_r2_fable", "gen_r3_opus"]
SOLVERS = ["terra", "opus", "fable"]
NAMES = {"terra": "GPT-6.1 Terra", "opus": "Claude Opus 5.5", "fable": "Claude Fable 5.2"}
BRANCH = "origin/hard-designs"
ORIG_FINAL = {
    ("gen_r2_fable", "terra"): "results/gen/final/gen_r2_fable/terra/testgen_openai-gpt-6.1-terra_20261111-1132",
    ("gen_r2_fable", "opus"): "results/gen/final/gen_r2_fable/testgen_claude-claude-opus-5-5_20261111-053207",
    ("gen_r2_fable", "fable"): "results/gen/final/gen_r2_fable/testgen_claude-claude-fable-5-2_20261111-053207",
    ("gen_r3_opus", "terra"): "results/gen/final/gen_r3_opus/terra/testgen_openai-gpt-6.1-terra_20261113-0325",
    ("gen_r3_opus", "opus"): "results/gen/final/gen_r3_opus/testgen_claude-claude-opus-5-5_20261112-212531",
    ("gen_r3_opus", "fable"): "results/gen/final/gen_r3_opus/testgen_claude-claude-fable-5-2_20261112-212531",
}


def rows_of(text):
    out = []
    for line in text.splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def last_per_task(rows):
    d = {}
    for r in rows:
        d[r["task_id"]] = r
    return list(d.values())


def nov15_runs(stage):
    """(seed, solver) -> (results rows, answer rows). stage pre_fix: suites as first graded, before reruns."""
    out = {}
    for seed in SEEDS:
        for solver in SOLVERS:
            dirs = sorted((REPO / "results" / "nov15" / seed / solver).glob("testgen_*"))
            if not dirs:
                continue
            d = dirs[-1]
            res = rows_of((d / "results.jsonl").read_text()) if (d / "results.jsonl").exists() else []
            ans = rows_of((d / "answers.jsonl").read_text()) if (d / "answers.jsonl").exists() else []
            if stage == "pre_fix":
                for name, target in (("superseded_results.jsonl", res), ("superseded_answers.jsonl", ans)):
                    if (d / name).exists():
                        old = {r["task_id"]: r for r in rows_of((d / name).read_text())}
                        target[:] = [old.get(r["task_id"], r) for r in target] + \
                            [r for t, r in old.items() if t not in {x["task_id"] for x in target}]
            out[(seed, solver)] = (last_per_task(res), last_per_task(ans))
    return out


def orig_runs():
    out = {}
    for (seed, solver), path in ORIG_FINAL.items():
        try:
            txt = subprocess.run(["git", "show", f"{BRANCH}:{path}/results.jsonl"], cwd=REPO, capture_output=True,
                                 text=True, check=True).stdout
            out.setdefault((seed, solver), {})["final"] = last_per_task(rows_of(txt))
        except subprocess.CalledProcessError:
            pass
    for tag in ("rerun_20261114", "rerun_20261115"):
        for seed in SEEDS:
            for solver in SOLVERS:
                for f in sorted((REPO / "results" / "gen" / tag / seed / solver).glob("testgen_*/results.jsonl")):
                    out.setdefault((seed, solver), {})[tag] = last_per_task(rows_of(f.read_text()))
    return out


def lenient_rows(rows):
    return [r for r in rows if r["status"] == "graded"]


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def boot_ci(xs, n=10000, seed=0):
    if not xs:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    ms = sorted(mean([rng.choice(xs) for _ in xs]) for _ in range(n))
    return ms[int(0.025 * n)], ms[int(0.975 * n) - 1]


def pct(x):
    return "n/a" if x != x else f"{100 * x:.1f}%"


def ci(xs):
    lo, hi = boot_ci(xs)
    return "n/a" if lo != lo else f"{100 * lo:.0f}–{100 * hi:.0f}"


def tiers(seed):
    sel = json.loads((EXP / "bugs" / seed / "selected.json").read_text())
    return {c["task_id"]: c["tier"] for c in sel}


def main():
    stage = sys.argv[sys.argv.index("--stage") + 1] if "--stage" in sys.argv else "final"
    runs = nov15_runs(stage)
    tier_of = {s: tiers(s) for s in SEEDS}
    print(f"## nov15 numbers (stage: {stage})\n")

    print("### Per model, both designs pooled (95% bootstrap CI over suites)\n")
    print("| Model | Suites | Strict | 95% CI | Lenient (golden-passing suites) | 95% CI | Partial | Golden-fail rate | Cut-off rate | Cut-off lost |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for solver in SOLVERS:
        res = [r for s in SEEDS for r in runs.get((s, solver), ([], []))[0]]
        ans = [a for s in SEEDS for a in runs.get((s, solver), ([], []))[1]]
        if not res:
            continue
        strict = [r["score"] for r in res]
        len_ = [r["score"] for r in lenient_rows(res)]
        fg = sum(r["status"] == "fails_golden" for r in res)
        cut = sum(bool(a.get("cut_off") or a.get("hit_token_limit")) for a in ans)
        lost = sum(1 for a in ans if (a.get("cut_off") or a.get("hit_token_limit")) and a.get("code_parses") is False)
        print(f"| {NAMES[solver]} | {len(res)} | {pct(mean(strict))} | {ci(strict)} | {pct(mean(len_))} "
              f"({len(len_)} suites) | {ci(len_)} | {pct(mean([r['partial_score'] for r in res]))} | "
              f"{fg}/{len(res)} | {cut}/{len(ans)} | {lost} |")

    print("\n### Catch rate per tier (golden-passing suites; share of that tier's bugs caught)\n")
    print("| Model | Design | Easy | Medium | Hard |")
    print("|---|---|---|---|---|")
    for solver in SOLVERS:
        for seed in SEEDS + ["both"]:
            seeds = SEEDS if seed == "both" else [seed]
            cells = []
            for t in ("easy", "medium", "hard"):
                caught = total = 0
                for s in seeds:
                    ids = [i for i, tt in tier_of[s].items() if tt == t]
                    for r in lenient_rows(runs.get((s, solver), ([], []))[0]):
                        total += len(ids)
                        caught += len(set(r.get("killed", [])) & set(ids))
                cells.append(f"{pct(caught / total) if total else 'n/a'}")
            print(f"| {NAMES[solver]} | {seed} | " + " | ".join(cells) + " |")
    for s in SEEDS:
        c = defaultdict(int)
        for t in tier_of[s].values():
            c[t] += 1
        print(f"\n{s}: bugs per tier {dict(c)}", end="")
    print("\n")

    print("### Per design (hardest first by mean strict over models)\n")
    order = sorted(SEEDS, key=lambda s: mean([mean([r["score"] for r in runs[(s, m)][0]]) for m in SOLVERS
                                              if (s, m) in runs and runs[(s, m)][0]]))
    print("| Design | Model | Strict | 95% CI | Lenient | Partial | Fails golden | Cut off |")
    print("|---|---|---|---|---|---|---|---|")
    for s in order:
        for solver in SOLVERS:
            if (s, solver) not in runs:
                continue
            res, ans = runs[(s, solver)]
            strict = [r["score"] for r in res]
            len_ = [r["score"] for r in lenient_rows(res)]
            print(f"| {s} | {NAMES[solver]} | {pct(mean(strict))} | {ci(strict)} | {pct(mean(len_))} | "
                  f"{pct(mean([r['partial_score'] for r in res]))} | "
                  f"{sum(r['status'] == 'fails_golden' for r in res)}/{len(res)} | "
                  f"{sum(bool(a.get('cut_off') or a.get('hit_token_limit')) for a in ans)}/{len(ans)} |")

    print("\n### Side by side: original designs vs nov15 (strict / lenient)\n")
    orig = orig_runs()
    print("| Design | Model | Original final run | Original rerun 11-14 | Original rerun 11-15 | nov15 |")
    print("|---|---|---|---|---|---|")
    for s in SEEDS:
        for solver in SOLVERS:
            cells = []
            for tag in ("final", "rerun_20261114", "rerun_20261115"):
                rs = orig.get((s, solver), {}).get(tag)
                cells.append(f"{pct(mean([r['score'] for r in rs]))} / {pct(mean([r['score'] for r in lenient_rows(rs)]))}"
                             if rs else "not run")
            rs = runs.get((s, solver), ([], []))[0]
            cells.append(f"{pct(mean([r['score'] for r in rs]))} / {pct(mean([r['score'] for r in lenient_rows(rs)]))}"
                         if rs else "not run")
            print(f"| {s} | {NAMES[solver]} | " + " | ".join(cells) + " |")
    print("\nPooled per model (both designs):\n")
    print("| Model | Original (all original runs pooled) strict | 95% CI | nov15 strict | 95% CI |")
    print("|---|---|---|---|---|")
    for solver in SOLVERS:
        o = [r["score"] for s in SEEDS for rs in orig.get((s, solver), {}).values() for r in rs]
        n = [r["score"] for s in SEEDS for r in runs.get((s, solver), ([], []))[0]]
        print(f"| {NAMES[solver]} | {pct(mean(o))} ({len(o)} suites) | {ci(o)} | {pct(mean(n))} | {ci(n)} |")


if __name__ == "__main__":
    main()
