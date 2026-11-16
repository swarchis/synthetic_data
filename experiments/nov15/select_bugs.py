#!/usr/bin/env python3
"""nov15 step 3b: tier the candidates and fix the audit order (PREREG.md). Then, after the audit, freeze.

    python3 experiments/nov15/select_bugs.py queue <seed>
        experiments/nov15/bugs/<seed>/queue.json: per tier, candidates in the pre-registered audit order.
    docker run --rm --network none -v "$(pwd)":/work:ro -v "$(pwd)/experiments/nov15":/work/experiments/nov15 \
        -w /work rtl-env python3 experiments/nov15/select_bugs.py freeze <seed>
        Walks each tier's queue. A candidate is kept only if its audit record (bugs/<seed>/audit/m####.json)
        quotes a spec sentence and its witness test (bugs/<seed>/audit/m####_witness.py) passes on golden and
        fails on the mutant when run here. Stops at the quota. Writes the task folders to tasks/<seed>/,
        bugs/<seed>/mutants.json, selected.json and verify_log.json.
"""

import hashlib
import json
import random
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXP = ROOT / "experiments" / "nov15"
QUOTA = {"easy": 13, "medium": 13, "hard": 14}


def tier(kill_runs, runs):
    if kill_runs * 100 > 10 * runs:
        return "easy"
    if kill_runs * 100 >= runs:
        return "medium"
    return "hard"


def interleave(cands, rng):
    rng.shuffle(cands)
    by_op, order = defaultdict(list), []
    for c in cands:
        if c["op"] not in by_op:
            order.append(c["op"])
        by_op[c["op"]].append(c)
    out = []
    while any(by_op.values()):
        for op in order:
            if by_op[op]:
                out.append(by_op[op].pop(0))
    return out


def cmd_queue(seed):
    d = EXP / "bugs" / seed
    data = json.loads((d / "candidates.json").read_text())
    runs = data["runs"]
    by_tier = defaultdict(list)
    dropped = defaultdict(int)
    for c in data["candidates"]:
        if c["status"] not in ("pass", "fail") or c["kill_runs"] is None:
            dropped[c["status"]] += 1
            continue
        by_tier[tier(c["kill_runs"], runs)].append(c)
    queue = {}
    for t in QUOTA:
        rng = random.Random(f"nov15-{seed}-{t}")
        new = interleave([c for c in by_tier[t] if c["in_new"]], rng)
        old = interleave([c for c in by_tier[t] if not c["in_new"]], rng)
        queue[t] = [{"idx": c["idx"], "op": c["op"], "line": c["line"], "in_new": c["in_new"],
                     "kill_runs": c["kill_runs"], "before": c["before"], "after": c["after"]} for c in new + old]
    (d / "queue.json").write_text(json.dumps({"seed": seed, "runs": runs, "quota": QUOTA, "queue": queue,
                                              "dropped_before_tiering": dropped}, indent=1) + "\n")
    for t in QUOTA:
        print(f"{seed} {t:<6} {len(queue[t]):>4} candidates ({sum(c['in_new'] for c in queue[t])} in new logic)")
    print(f"dropped before tiering: {dict(dropped)}")


def cmd_freeze(seed):
    sys.path.insert(0, str(ROOT / "scripts"))
    from testgen import check_source, run_test
    d = EXP / "bugs" / seed
    q = json.loads((d / "queue.json").read_text())
    sd = ROOT / "designs_nov15" / seed
    meta = json.loads((sd / "meta.json").read_text())
    top = meta["top"]
    golden = (sd / f"{top}.v").read_text()
    audit = d / "audit"
    spec_norm = " ".join((sd / "spec.md").read_text().replace("`", "").split()).lower()

    def verify(c):
        rec_p, wit_p = audit / f"m{c['idx']:04d}.json", audit / f"m{c['idx']:04d}_witness.py"
        if not rec_p.exists():
            return {"idx": c["idx"], "verdict": "not_audited"}
        rec = json.loads(rec_p.read_text())
        if rec.get("verdict") != "keep" or not rec.get("spec_quote") or not wit_p.exists():
            return {"idx": c["idx"], "verdict": "dropped_by_audit", "reason": rec.get("reason", "")}
        norm = lambda s: " ".join(s.replace("`", "").split()).lower()
        quotes = rec["spec_quote"] if isinstance(rec["spec_quote"], list) else [rec["spec_quote"]]
        if not all(norm(x) in spec_norm for x in quotes):
            return {"idx": c["idx"], "verdict": "quote_not_in_spec"}
        src = (d / "sources" / f"m{c['idx']:04d}.v").read_text()
        test = wit_p.read_text()
        if bad := check_source(test):        # same rules as model suites: top-level ports only
            return {"idx": c["idx"], "verdict": "witness_refused", "reason": ", ".join(bad[:5])}
        g = run_test(golden, test, top)
        m = run_test(src, test, top)
        ok = g["status"] == "pass" and m["status"] == "fail"
        return {"idx": c["idx"], "verdict": "kept" if ok else "witness_failed",
                "golden": g["status"], "mutant": m["status"], "golden_failed": g["failed"][:5]}

    log, selected = [], []
    for t, n in QUOTA.items():
        kept = 0
        cands = q["queue"][t]
        # verify in order, a batch at a time, stopping once the quota is met
        i = 0
        with ThreadPoolExecutor(8) as pool:
            while kept < n and i < len(cands):
                batch = cands[i:i + 8]
                i += len(batch)
                for c, v in zip(batch, pool.map(verify, batch)):
                    if v["verdict"] == "not_audited":
                        continue
                    log.append({**v, "tier": t})
                    if v["verdict"] == "kept" and kept < n:
                        kept += 1
                        selected.append({**c, "tier": t})
        print(f"{seed} {t}: kept {kept}/{n} (looked at {i} of {len(cands)})", flush=True)

    tasks = EXP / "tasks" / seed
    if tasks.exists():
        import shutil
        shutil.rmtree(tasks)
    ids = []
    for c in selected:
        src = (d / "sources" / f"m{c['idx']:04d}.v").read_text()
        tid = "t_" + hashlib.sha1(f"{seed}\0bugfix\0{src}".encode()).hexdigest()[:10]
        c["task_id"] = tid
        ids.append(tid)
        td = tasks / tid
        (td / "tests").mkdir(parents=True)
        (td / "golden.v").write_text(golden)
        (td / "buggy.v").write_text(src)
        (td / "spec.md").write_text((sd / "spec.md").read_text())
        (td / "tests" / "diff.json").write_text((sd / "diff.json").read_text())
        rec = json.loads((audit / f"m{c['idx']:04d}.json").read_text())
        (td / "meta.json").write_text(json.dumps({
            "task_id": tid, "task_type": "bugfix", "label": c["op"], "seed": seed, "top": top,
            "bug": {"type": c["op"], "line": c["line"], "before": c["before"], "after": c["after"]},
            "tier": c["tier"], "kill_runs": c["kill_runs"], "runs": q["runs"], "in_new": c["in_new"],
            "spec_quote": rec["spec_quote"], "failing_tests": ["witness"], "source": meta.get("source", ""),
            "license": meta.get("license", ""), "generator": "nov15 select_bugs.py"}, indent=2) + "\n")
    (d / "mutants.json").write_text(json.dumps({seed: sorted(ids)}, indent=1) + "\n")
    (d / "selected.json").write_text(json.dumps(selected, indent=1) + "\n")
    (d / "verify_log.json").write_text(json.dumps(log, indent=1) + "\n")
    print(f"wrote {len(ids)} tasks to {tasks.relative_to(ROOT)}")


if __name__ == "__main__":
    {"queue": cmd_queue, "freeze": cmd_freeze}[sys.argv[1]](sys.argv[2])
