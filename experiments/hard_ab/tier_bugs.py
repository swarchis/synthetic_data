#!/usr/bin/env python3
"""hard_ab bug sets (PREREG.md, "Bug sets"): candidates, kill rates, tiers, queue order and the current set.

  python3 experiments/hard_ab/tier_bugs.py killrate <design_dir> <out_dir> [--s6] [--salt hard_ab-killrate]
          [--phase-offset] [--runs 200] [--cycles 1500] [--jobs 2] [--limit N] [--nov15-limit]
      Candidates (bugs.candidates) and their kill rates: scripts/diffcheck.py under the design's own diff.json.
      Runs in the rtl-env container with no network (it re-executes itself there): the repository is mounted
      read-only and only <out_dir> (inside the repository) is writable. The time limit is PREREG item 4's
      (bugs.killrate_limit): the diff.json timeout (30 s if none), scaled by the ratio of run lengths, times 3.
      --nov15-limit uses nov15's limit instead, 3x the diff.json timeout, to reproduce nov15 (check (a)).
      A timeout is retried once at 4x the limit, as nov15 did. --limit N keeps only the first N candidates.
      Writes <out_dir>/candidates.json (the limit and the rule that gave it in the header) and
      <out_dir>/sources/m####.v.
  python3 experiments/hard_ab/tier_bugs.py queue <out_dir> <seed> [--drop-op blocking_assign]
      Tiers and the audit order -> <out_dir>/queue.json.
  python3 experiments/hard_ab/tier_bugs.py current <seed> <out_json> [--tasks tasks_gen/<seed>]
      The current set: run_testgen.pick_mutants(40) over the install's bug tasks, computed without any suite.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bugs                               # noqa: E402

REPO = bugs.REPO
IMAGE = "rtl-env"


def in_container():
    return Path("/.dockerenv").exists()


def rel(p):
    return Path(p).resolve().relative_to(REPO.resolve())


def reexec_in_docker(out_dir):
    """Run this same command in the rtl-env container: repo read-only at /work, out_dir writable, no network."""
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    cmd = ["docker", "run", "--rm", "--network", "none", "--label", "hard_ab=killrate",
           "-v", f"{REPO}:/work:ro", "-v", f"{out}:/work/{rel(out)}", "-w", "/work", IMAGE,
           "python3", f"experiments/hard_ab/{Path(__file__).name}", *sys.argv[1:]]
    sys.exit(subprocess.run(cmd).returncode)


def cmd_killrate(a):
    if not in_container():
        reexec_in_docker(a.out)
    sys.path.insert(0, str(REPO / "scripts"))
    from diffcheck import diff_check
    sd = REPO / a.design
    meta = bugs.read_json(sd / "meta.json")
    top = meta["top"]
    golden = (sd / f"{top}.v").read_text()
    diff = bugs.read_json(sd / "diff.json")
    cfg = bugs.killrate_cfg(diff, a.runs, a.cycles, a.salt, a.phase_offset, a.nov15_limit)
    _, timeout_rule = bugs.killrate_limit(diff, a.runs, a.cycles, a.nov15_limit)
    cfg_dir = Path(tempfile.mkdtemp(prefix="killcfg_"))
    (cfg_dir / "diff.json").write_text(json.dumps(cfg))
    cands, skips = bugs.candidates(golden, a.s6)
    if a.limit:
        cands = cands[:a.limit]
    total, starts = bugs.phase_starts(cfg)
    print(f"{a.design}: {len(cands)} candidates (S6 {'on' if a.s6 else 'off'}), {a.runs} runs x {a.cycles} cycles, "
          f"salt {a.salt}, phase_offset {a.phase_offset}, limit {cfg['timeout']} s, {a.jobs} jobs", flush=True)
    print(f"time limit: {timeout_rule}", flush=True)

    def one(job):
        i, m, timeout = job
        t0 = time.time()
        r = diff_check(m["source"], golden, cfg_dir, timeout=timeout)
        kills = sorted({t.split(":")[-1] for t in r["failed"]})
        row = {"idx": i, "op": m["op"], "line": m["line"], "before": m["before"], "after": m["after"],
               "status": r["status"], "kill_runs": len(kills) if r["status"] in ("pass", "fail") else None,
               "runs": a.runs, "killed_by_runs": kills, "seconds": round(time.time() - t0, 1)}
        print(f"  [{i + 1}/{len(cands)}] {m['op']:<16} L{m['line']:<5} {r['status']:<13} kills {row['kill_runs']} "
              f"({row['seconds']} s)", flush=True)
        return row

    t_start = time.time()
    with ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(one, [(i, m, cfg["timeout"]) for i, m in enumerate(cands)]))
    redo = [r["idx"] for r in rows if r["status"] == "timeout"]
    if redo:
        print(f"retrying {len(redo)} timeouts with a {cfg['timeout'] * 4} s limit", flush=True)
        with ThreadPoolExecutor(a.jobs) as pool:
            again = {r["idx"]: {**r, "retried_timeout": True}
                     for r in pool.map(one, [(i, cands[i], cfg["timeout"] * 4) for i in redo])}
        rows = [again.get(r["idx"], r) for r in rows]
    out = Path(a.out)
    (out / "sources").mkdir(parents=True, exist_ok=True)
    for r, m in zip(rows, cands):
        (out / "sources" / f"m{r['idx']:04d}.v").write_text(m["source"])
    (out / "candidates.json").write_text(json.dumps({
        "seed": Path(a.design).name, "top": top, "design": a.design,
        "golden_sha256": hashlib.sha256(golden.encode()).hexdigest(), "runs": a.runs, "cycles": a.cycles,
        "salt": a.salt, "phase_offset": a.phase_offset, "s6": a.s6, "timeout": cfg["timeout"],
        "timeout_rule": timeout_rule, "nov15_limit": a.nov15_limit, "limit": a.limit,
        "schedule_cycles": total, "coverage": bugs.coverage(cfg),
        "coverage_phase0_only": bugs.coverage({**cfg, "phase_offset": False}),
        "minutes": round((time.time() - t_start) / 60, 1), "jobs": a.jobs,
        "reset_wrong_skips": skips, "candidates": rows}, indent=1) + "\n")
    print(f"wrote {out / 'candidates.json'} in {(time.time() - t_start) / 60:.1f} min", flush=True)


def cmd_queue(a):
    out = Path(a.out)
    data = bugs.read_json(out / "candidates.json")
    queue, dropped = bugs.build_queue(data["candidates"], a.seed, data["runs"], tuple(a.drop_op))
    (out / "queue.json").write_text(json.dumps({
        "seed": a.seed, "runs": data["runs"], "quota": bugs.QUOTA, "drop_ops": a.drop_op,
        "counts": {t: len(q) for t, q in queue.items()}, "dropped_before_tiering": dropped,
        "queue": queue}, indent=1) + "\n")
    print(f"{a.seed}: " + ", ".join(f"{t} {len(q)}" for t, q in queue.items()) + f"; dropped {dropped}")


def cmd_current(a):
    sys.path.insert(0, str(REPO / "scripts"))
    os.chdir(REPO)                         # run_testgen resolves config["tasks"] from the repository root
    import run_testgen
    config = {"tasks": a.tasks or f"tasks_gen/{a.seed}", "seeds": a.seed}
    with tempfile.TemporaryDirectory() as td:
        picked = run_testgen.pick_mutants(Path(td), config, 40, 4)
    Path(a.out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out_json).write_text(json.dumps(picked, indent=1) + "\n")
    print(f"{a.seed}: current set of {len(picked.get(a.seed, []))} bugs -> {a.out_json}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("killrate")
    k.add_argument("design")
    k.add_argument("out")
    k.add_argument("--s6", action="store_true")
    k.add_argument("--salt", default="hard_ab-killrate")
    k.add_argument("--phase-offset", action="store_true")
    k.add_argument("--runs", type=int, default=200)
    k.add_argument("--cycles", type=int, default=1500)
    k.add_argument("--jobs", type=int, default=2)
    k.add_argument("--limit", type=int, default=0)
    k.add_argument("--nov15-limit", action="store_true",
                   help="nov15's time limit (3x the diff.json timeout) instead of PREREG item 4's, for check (a)")
    q = sub.add_parser("queue")
    q.add_argument("out")
    q.add_argument("seed")
    q.add_argument("--drop-op", action="append", default=[])
    c = sub.add_parser("current")
    c.add_argument("seed")
    c.add_argument("out_json")
    c.add_argument("--tasks")
    a = ap.parse_args()
    {"killrate": cmd_killrate, "queue": cmd_queue, "current": cmd_current}[a.cmd](a)


if __name__ == "__main__":
    main()
