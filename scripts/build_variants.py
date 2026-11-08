"""Area-focused test-writing variants: hidden bugs only in one feature area of a design.

    python3 scripts/build_variants.py <seed> [--per-area 40] [--max-sim 160] [--jobs 8] [--areas a,b]

Run it in the rtl-env container (it simulates), e.g.
    docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env python3 scripts/build_variants.py ef_uart

Reads designs/<seed>/variants.json:
    {"seed": "...", "areas": [{"id", "title", "focus", "ranges": [[first_line, last_line], ...]}, ...]}
For each area, every single-edit mutant (inject.mutate) whose edited line lies in the area's ranges is a
candidate. Candidates are tried in an order that cycles through the bug types (each type sampled evenly over its
lines) and run through the seed's hidden checks, exactly as build_tasks.py does; a mutant the checks catch is
kept, one they miss is logged as a survivor. Stops when --per-area mutants are kept per area (spread over bug
types) or --max-sim have been simulated. Every simulated mutant is cached in the area folder, so a rerun
resimulates nothing.

Writes tasks_variants/<seed>/<area>/t_<id>/ in the usual task format (meta.json adds "variant" and the area's
focus), plus area.json (the definition used) and survivors.txt. tasks/ and the hidden bugs of every earlier run are
untouched.
"""

import argparse
import hashlib
import json
import random
import shutil
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from build_tasks import bug_info, load_seed, test_source, write_task  # noqa: E402
from inject import mutate  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tasks_variants"
GENERATOR = "build_variants.py v1"


def in_ranges(line, ranges):
    return any(a <= line <= b for a, b in ranges)


def order(cands, salt):
    """Cycle through bug types; within a type, a fixed pseudo-random order (seeded by the area), so the first
    candidates tried are spread over the area's lines."""
    by_op = defaultdict(list)
    for m in cands:
        by_op[m["op"]].append(m)
    queues = {}
    for op, v in by_op.items():
        v = sorted(v, key=lambda m: (m["line"], m["after"]))
        random.Random(f"{salt}:{op}").shuffle(v)
        queues[op] = v
    out, i = [], 0
    while any(i < len(q) for q in queues.values()):
        for op in sorted(queues):
            if i < len(queues[op]):
                out.append(queues[op][i])
        i += 1
    return out


def key(m):
    return f"{m['line']}|{m['op']}|{m['after']}"


def build_area(seed_dir, meta, golden, design, area, muts, args):
    area_dir = OUT / seed_dir.name / area["id"]
    area_dir.mkdir(parents=True, exist_ok=True)
    (area_dir / "area.json").write_text(json.dumps(area, indent=1) + "\n")
    cache_file = area_dir / "simulated.jsonl"
    cache = {}
    if cache_file.exists():
        for l in cache_file.read_text().splitlines():
            r = json.loads(l)
            cache[r["key"]] = r
    cands = order([m for m in muts if in_ranges(m["line"], area["ranges"])], f"{seed_dir.name}/{area['id']}")
    limit = meta.get("build", {}).get("timeout", 30)
    caught = [m for m in cands if cache.get(key(m), {}).get("status") == "fail"]
    tried = sum(1 for m in cands if key(m) in cache)
    print(f"  {area['id']}: {len(cands)} candidates; {tried} simulated before, {len(caught)} caught", flush=True)
    todo = [m for m in cands if key(m) not in cache]
    batch = max(1, args.jobs * 2)
    with ThreadPoolExecutor(args.jobs) as pool:
        while todo and len(caught) < args.per_area and tried < args.max_sim:
            chunk, todo = todo[:min(batch, args.max_sim - tried)], todo[min(batch, args.max_sim - tried):]
            for m, r in zip(chunk, pool.map(lambda m: test_source(m["source"], seed_dir, design, limit), chunk)):
                row = {"key": key(m), "line": m["line"], "op": m["op"], "before": m["before"], "after": m["after"],
                       "status": r["status"], "failed": r["failed"][:6]}
                cache[row["key"]] = row
                with cache_file.open("a") as f:
                    f.write(json.dumps(row) + "\n")
                if r["status"] == "fail":
                    caught.append(m)
            tried += len(chunk)
            print(f"    {area['id']}: {tried} simulated, {len(caught)} caught", flush=True)
    # keep up to per_area, spread over bug types
    by_op = defaultdict(list)
    for m in caught:
        by_op[m["op"]].append(m)
    kept, i = [], 0
    while len(kept) < args.per_area and any(i < len(v) for v in by_op.values()):
        for op in sorted(by_op):
            if i < len(by_op[op]) and len(kept) < args.per_area:
                kept.append(by_op[op][i])
        i += 1
    for old in area_dir.glob("t_*"):
        shutil.rmtree(old)
    for m in kept:
        digest = hashlib.sha1(f"{seed_dir.name}\0variant\0{area['id']}\0{m['source']}".encode()).hexdigest()
        t = {"task_type": "bugfix", "label": m["op"], "source": m["source"], "bug": bug_info(m),
             "failing_tests": cache[key(m)]["failed"], "seed_dir": seed_dir, "meta": meta, "golden": golden,
             "task_id": f"t_{digest[:10]}", "generator": GENERATOR}
        write_task(t, root=area_dir)
        mf = area_dir / t["task_id"] / "meta.json"
        info = json.loads(mf.read_text())
        info["variant"] = f"{seed_dir.name}/{area['id']}"
        mf.write_text(json.dumps(info, indent=2) + "\n")
    surv = [r for r in cache.values() if r["status"] == "pass" and in_ranges(r["line"], area["ranges"])]
    (area_dir / "survivors.txt").write_text("".join(f"L{r['line']} {r['op']}: {r['before']}  ->  {r['after']}\n"
                                                    for r in sorted(surv, key=lambda r: r["line"])))
    other = sum(1 for r in cache.values() if r["status"] not in ("pass", "fail"))
    stats = {"area": area["id"], "candidates": len(cands), "simulated": tried, "caught": len(caught),
             "survivors": len(surv), "other_status": other, "kept": len(kept),
             "kept_by_type": {op: sum(1 for m in kept if m["op"] == op) for op in sorted(by_op)}}
    (area_dir / "stats.json").write_text(json.dumps(stats, indent=1) + "\n")
    print(f"  {area['id']}: kept {len(kept)} ({stats['kept_by_type']})", flush=True)
    return stats


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seed")
    ap.add_argument("--per-area", type=int, default=40)
    ap.add_argument("--max-sim", type=int, default=160, help="at most this many mutants simulated per area")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--areas", help="comma-separated area ids (default: all)")
    args = ap.parse_args()
    seed_dir = ROOT / "designs" / args.seed
    meta, design = load_seed(seed_dir)
    golden = design.read_text()
    spec = json.loads((seed_dir / "variants.json").read_text())
    muts, _ = mutate(golden)
    areas = spec["areas"] if not args.areas else [a for a in spec["areas"] if a["id"] in args.areas.split(",")]
    ids = [a["id"] for a in spec["areas"]]
    assert len(ids) == len(set(ids)), "duplicate area ids"
    all_ranges = sorted(r for a in spec["areas"] for r in a["ranges"])
    for (a1, b1), (a2, b2) in zip(all_ranges, all_ranges[1:]):
        assert b1 < a2, f"overlapping ranges {a1}-{b1} and {a2}-{b2}"
    print(f"{args.seed}: {len(muts)} mutants in the design; areas {[a['id'] for a in areas]}", flush=True)
    stats = [build_area(seed_dir, meta, golden, design, a, muts, args) for a in areas]
    print(json.dumps(stats, indent=1))


if __name__ == "__main__":
    main()
