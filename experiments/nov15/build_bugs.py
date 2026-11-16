#!/usr/bin/env python3
"""nov15 step 3a: subtle-bug candidates and their constrained-random kill rates. No models involved.

Runs inside the rtl-env container (no network), repo mounted read-only at /work and experiments/nov15 writable:

    docker run --rm --network none -v "$(pwd)":/work:ro -v "$(pwd)/experiments/nov15":/work/experiments/nov15 \
        -w /work rtl-env python3 experiments/nov15/build_bugs.py <seed> [--runs 200] [--cycles 1500] [--jobs 8]

For designs_nov15/<seed>/<top>.v:
  1. every mutant scripts/inject_subtle.py makes (dropped condition, priority swap, off-by-one, stage swap,
     truncated width, missing reset, blocking assignment), deduplicated by source text
  2. in_new: the mutated line lies in RTL that differs from the original designs/<seed>/<top>.v (difflib)
  3. kill rate: the differential check against golden under the design's own diff.json stimulus (legal APB
     traffic and pin rules only), with --runs independent random runs of --cycles cycles each and a fixed
     salt, so the numbers are reproducible. kill_runs = runs in which any output differs from golden.
Writes experiments/nov15/bugs/<seed>/candidates.json. Selection happens later (select_bugs.py) under the
pre-registered rules in experiments/nov15/PREREG.md.
"""

import argparse
import difflib
import json
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from diffcheck import diff_check          # noqa: E402
from inject_subtle import mutate_subtle   # noqa: E402

OUT = ROOT / "experiments" / "nov15" / "bugs"


def changed_lines(orig, new):
    """1-based line numbers of `new` that are not unchanged lines of `orig`."""
    a, b = orig.splitlines(), new.splitlines()
    out = set()
    for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("replace", "insert"):
            out.update(range(j1 + 1, j2 + 1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("seed")
    ap.add_argument("--runs", type=int, default=200)
    ap.add_argument("--cycles", type=int, default=1500)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0, help="only the first N candidates (timing test)")
    ap.add_argument("--src", default="designs_nov15", help="folder holding <seed>/ (designs for a dry run)")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--retry-timeouts", action="store_true", help="rerun only the candidates that timed out")
    a = ap.parse_args()

    sd = ROOT / a.src / a.seed
    meta = json.loads((sd / "meta.json").read_text())
    top = meta["top"]
    golden = (sd / f"{top}.v").read_text()
    orig = (ROOT / "designs" / a.seed / f"{top}.v").read_text()
    new_lines = changed_lines(orig, golden)

    cfg = json.loads((sd / "diff.json").read_text())
    cfg.update(runs=a.runs, cycles=a.cycles, salt="nov15-killrate", phases=cfg.get("phases"))
    cfg["timeout"] = max(cfg.get("timeout", 30), int(cfg.get("timeout", 30) * a.runs * a.cycles
                                                       / max(cfg.get("runs", 1) * cfg.get("cycles", 1), 1) * 3))
    cfg_dir = Path(tempfile.mkdtemp(prefix="killcfg_"))
    (cfg_dir / "diff.json").write_text(json.dumps(cfg))

    seen, cands = set(), []
    for m in mutate_subtle(golden)[0]:
        if m["source"] in seen or m["source"] == golden:
            continue
        seen.add(m["source"])
        cands.append(m)
    if a.limit:
        cands = cands[:a.limit]
    print(f"{a.seed}: {len(cands)} subtle candidates, {len(new_lines)} new/changed RTL lines; "
          f"{a.runs} runs x {a.cycles} cycles each", flush=True)

    def one(i_m):
        i, m = i_m
        r = diff_check(m["source"], golden, cfg_dir, timeout=cfg["timeout"])
        kills = sorted({t.split(":")[-1] for t in r["failed"]})
        row = {"idx": i, "op": m["op"], "line": m["line"], "before": m["before"], "after": m["after"],
               "in_new": m["line"] in new_lines, "status": r["status"],
               "kill_runs": len(kills) if r["status"] in ("pass", "fail") else None, "runs": a.runs,
               "killed_by_runs": kills}
        print(f"  [{i + 1}/{len(cands)}] {m['op']:<16} L{m['line']:<5} {'new' if row['in_new'] else 'old'} "
              f"{r['status']:<13} kills {row['kill_runs']}", flush=True)
        return row, m["source"]

    out = Path(a.out) / a.seed
    if a.retry_timeouts:              # same candidates, same stimulus; only the time limit is longer
        data = json.loads((out / "candidates.json").read_text())
        cfg["timeout"] *= 4
        redo = [r for r in data["candidates"] if r["status"] == "timeout"]
        print(f"retrying {len(redo)} timeouts with a {cfg['timeout']} s limit", flush=True)
        with ThreadPoolExecutor(a.jobs) as pool:
            new = list(pool.map(one, [(r["idx"], cands[r["idx"]]) for r in redo]))
        by_idx = {r["idx"]: {**r, "retried_timeout": True} for r, _ in new}
        data["candidates"] = [by_idx.get(r["idx"], r) for r in data["candidates"]]
        (out / "candidates.json").write_text(json.dumps(data, indent=1) + "\n")
        shutil.rmtree(cfg_dir, ignore_errors=True)
        print(f"updated {out / 'candidates.json'}")
        return
    with ThreadPoolExecutor(a.jobs) as pool:
        res = list(pool.map(one, enumerate(cands)))
    if out.exists():
        shutil.rmtree(out)
    (out / "sources").mkdir(parents=True)
    for row, src in res:
        (out / "sources" / f"m{row['idx']:04d}.v").write_text(src)
    (out / "candidates.json").write_text(json.dumps({
        "seed": a.seed, "top": top, "runs": a.runs, "cycles": a.cycles, "salt": cfg["salt"],
        "candidates": [r for r, _ in res]}, indent=1) + "\n")
    shutil.rmtree(cfg_dir, ignore_errors=True)
    print(f"wrote {out / 'candidates.json'}")


if __name__ == "__main__":
    main()
