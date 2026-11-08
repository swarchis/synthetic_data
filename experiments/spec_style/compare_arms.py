"""Compare spec-only suite scores between two spec versions of the same chips (same hidden bugs, same grading).

    python3 experiments/spec_style/compare_arms.py experiments/spec_style/rules_runs.json

rules_runs.json: {"<seed>": {"terra": [run dirs], "luna": [run dirs]}} for the rules-only arm. The original arm is
results/reported_runs.json. For each chip and model: mean strict score, mean partial score, suites passing golden.
Pooled over chips: the mean difference with a permutation test that shuffles the arm labels only within each chip
(so differences between chips cannot create an effect), and a stratified bootstrap 95% interval.
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def suites(runs, seed):
    out = []
    for r in runs:
        for line in (ROOT / "results" / r / "results.jsonl").read_text().splitlines():
            row = json.loads(line)
            if row.get("seed") == seed and row.get("task_type") == "suite":
                out.append({"strict": row.get("score", 0.0), "partial": row.get("partial_score", 0.0),
                            "status": row.get("status")})
    return out


def mean(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def pooled(pairs, key, iters=20000, seed=1):
    """pairs: {chip: (orig scores, rules scores)}. Returns (diff, p, lo, hi), diff = rules - original."""
    def stat(p):
        a = [x for o, _ in p.values() for x in o]
        b = [x for _, r in p.values() for x in r]
        return mean(b) - mean(a)
    obs = stat(pairs)
    rng = random.Random(seed)
    hits = 0
    for _ in range(iters):
        q = {}
        for c, (o, r) in pairs.items():
            allx = o + r
            rng.shuffle(allx)
            q[c] = (allx[:len(o)], allx[len(o):])
        if abs(stat(q)) >= abs(obs) - 1e-12:
            hits += 1
    boots = []
    for _ in range(iters // 4):
        q = {c: ([rng.choice(o) for _ in o], [rng.choice(r) for _ in r]) for c, (o, r) in pairs.items()}
        boots.append(stat(q))
    boots.sort()
    return obs, (hits + 1) / (iters + 1), boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots)) - 1]


def main():
    rules = json.loads(Path(sys.argv[1]).read_text())
    orig = json.loads((ROOT / "results" / "reported_runs.json").read_text())["runs"]
    for model in ("terra", "luna"):
        print(f"\n{model}: original spec vs rules-only spec (strict mean / partial mean / suites passing golden)")
        pairs_s, pairs_p = {}, {}
        for seed, arms in rules.items():
            if not arms.get(model):
                continue
            o, r = suites(orig[seed][model], seed), suites(arms[model], seed)
            if not o or not r:
                continue
            pairs_s[seed] = ([x["strict"] for x in o], [x["strict"] for x in r])
            pairs_p[seed] = ([x["partial"] for x in o], [x["partial"] for x in r])
            pg = lambda xs: sum(1 for x in xs if x["status"] == "graded")
            print(f"  {seed:10s} original {100*mean(pairs_s[seed][0]):5.1f}% / {100*mean(pairs_p[seed][0]):5.1f}% / "
                  f"{pg(o)}/{len(o)}   rules {100*mean(pairs_s[seed][1]):5.1f}% / {100*mean(pairs_p[seed][1]):5.1f}% / "
                  f"{pg(r)}/{len(r)}")
        if pairs_s:
            for name, pairs in (("strict", pairs_s), ("partial", pairs_p)):
                d, p, lo, hi = pooled(pairs, name)
                a = mean([x for o, _ in pairs.values() for x in o])
                b = mean([x for _, r in pairs.values() for x in r])
                print(f"  pooled {name}: original {100*a:.1f}% -> rules {100*b:.1f}% (difference {100*d:+.1f} points, "
                      f"95% interval {100*lo:+.1f} to {100*hi:+.1f}; permutation p = {p:.4f}, within-chip shuffles)")


if __name__ == "__main__":
    main()
