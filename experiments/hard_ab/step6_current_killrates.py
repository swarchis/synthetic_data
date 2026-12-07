#!/usr/bin/env python3
"""hard_ab step 6: kill rates of each design's current set (PREREG.md, Bug sets, "Frozen per design": the current set's
bugs also get kill rates by the same procedure, so both sets can be shown by tier; that does not change the current
set, and a bug whose kill rate cannot be measured, after a compile error or a second timeout, stays in it, untiered).

The procedure is tier_bugs.py killrate's, with its frozen settings: scripts/diffcheck.py under the design's own
diff.json (bugs.killrate_cfg), 200 runs x 1,500 cycles, salt hard_ab-killrate, phase_offset on, PREREG item 4's time
limit (bugs.killrate_limit), one retry at 4x for a timeout, the tier by bugs.tier. The only difference: the sources
are the current-set tasks' buggy.v (tasks_gen/<seed>/<task>/buggy.v; results/hard_ab/step6/current/<seed>.json lists
them), not the single-edit candidates.

    python3 experiments/hard_ab/step6_current_killrates.py run <seed> [--jobs 2]
        One design, in the rtl-env container with no network (it re-executes itself there: the repository read-only,
        only results/hard_ab/step6/current_kr/<seed>/ writable). Writes current_kr/<seed>/killrates.json.
    caffeinate -i -s python3 experiments/hard_ab/step6_current_killrates.py chain [--lanes 4] [--jobs 2]
        Every design without killrates.json, in step6_killrates.ORDER. A design starts only while fewer than LANES
        kill-rate runs (step6_killrates.py's and this chain's together) are going, so it uses the CPU that
        step6_killrates.py leaves free and never runs more sims than it does. Log: current_kr/chain.log.
"""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import bugs                                       # noqa: E402

IMAGE = "rtl-env"
RUNS, CYCLES, SALT = 200, 1500, "hard_ab-killrate"       # tier_bugs.py killrate's defaults (FROZEN.md, Step 6)
STEP6 = REPO / "results" / "hard_ab" / "step6"
LABEL = "hard_ab=killrate_current"


def in_container():
    return Path("/.dockerenv").exists()


def rel(p):
    return str(Path(p).resolve().relative_to(REPO.resolve()))


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def cmd_run(a):
    out = REPO / a.out_root / a.seed if a.out_root else STEP6 / "current_kr" / a.seed
    if not in_container():
        out.mkdir(parents=True, exist_ok=True)
        cmd = ["docker", "run", "--rm", "--network", "none", "--label", LABEL, "-v", f"{REPO}:/work:ro",
               "-v", f"{out}:/work/{rel(out)}", "-w", "/work", IMAGE, "python3",
               f"experiments/hard_ab/{Path(__file__).name}", *sys.argv[1:]]
        sys.exit(subprocess.run(cmd).returncode)
    sys.path.insert(0, str(REPO / "scripts"))
    from diffcheck import diff_check
    sd = REPO / a.designs_root / a.seed
    top = bugs.read_json(sd / "meta.json")["top"]
    golden = (sd / f"{top}.v").read_text()
    diff = bugs.read_json(sd / "diff.json")
    cfg = bugs.killrate_cfg(diff, RUNS, CYCLES, SALT, True, False)
    _, rule = bugs.killrate_limit(diff, RUNS, CYCLES, False)
    cfg_dir = Path(tempfile.mkdtemp(prefix="killcfg_"))
    (cfg_dir / "diff.json").write_text(json.dumps(cfg))
    picked = bugs.read_json(REPO / a.current)[a.seed]
    if a.limit:
        picked = picked[:a.limit]
    tasks = REPO / a.tasks_root / a.seed
    srcs = {t: (tasks / t / "buggy.v").read_text() for t in picked}
    metas = {t: bugs.read_json(tasks / t / "meta.json") for t in picked}
    print(f"{a.seed}: current set of {len(picked)} bugs, {RUNS} runs x {CYCLES} cycles, salt {SALT}, phase_offset "
          f"True, limit {cfg['timeout']} s, {a.jobs} jobs\ntime limit: {rule}", flush=True)

    def one(job):
        t, timeout = job
        t0 = time.time()
        r = diff_check(srcs[t], golden, cfg_dir, timeout=timeout)
        kills = sorted({x.split(":")[-1] for x in r["failed"]})
        kr = len(kills) if r["status"] in ("pass", "fail") else None
        row = {"task": t, "label": metas[t].get("label"), "task_type": metas[t].get("task_type"),
               "buggy_sha256": hashlib.sha256(srcs[t].encode()).hexdigest(), "status": r["status"],
               "kill_runs": kr, "runs": RUNS, "tier": bugs.tier(kr, RUNS) if kr is not None else None,
               "killed_by_runs": kills, "seconds": round(time.time() - t0, 1)}
        print(f"  {t} {str(metas[t].get('label')):<18} {r['status']:<13} kills {kr} ({row['seconds']} s)", flush=True)
        return row

    t_start = time.time()
    with ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(one, [(t, cfg["timeout"]) for t in picked]))
    redo = [r["task"] for r in rows if r["status"] == "timeout"]
    if redo:
        print(f"retrying {len(redo)} timeouts with a {cfg['timeout'] * 4} s limit", flush=True)
        with ThreadPoolExecutor(a.jobs) as pool:
            again = {r["task"]: {**r, "retried_timeout": True}
                     for r in pool.map(one, [(t, cfg["timeout"] * 4) for t in redo])}
        rows = [again.get(r["task"], r) for r in rows]
    dest = out / "killrates.json"
    dest.write_text(json.dumps({
        "seed": a.seed, "design": f"{a.designs_root}/{a.seed}", "current": a.current,
        "golden_sha256": hashlib.sha256(golden.encode()).hexdigest(), "runs": RUNS, "cycles": CYCLES, "salt": SALT,
        "phase_offset": True, "timeout": cfg["timeout"], "timeout_rule": rule, "limit": a.limit,
        "minutes": round((time.time() - t_start) / 60, 1), "jobs": a.jobs,
        "tiers": {t: sum(r["tier"] == t for r in rows) for t in (*bugs.TIERS, None)},
        "bugs": rows}, indent=1) + "\n")
    print(f"wrote {dest} in {(time.time() - t_start) / 60:.1f} min", flush=True)


def running(label):
    p = subprocess.run(["docker", "ps", "-q", "--filter", f"label={label}"], capture_output=True, text=True)
    return len(p.stdout.split()) if p.returncode == 0 else None


def cmd_chain(a):
    from step6_killrates import ORDER
    root = STEP6 / "current_kr"
    root.mkdir(parents=True, exist_ok=True)

    def log(msg):
        with open(root / "chain.log", "a") as f:
            f.write(f"{now()} {msg}\n")
        print(f"{now()} {msg}", flush=True)

    todo = [s for s in ORDER if not (root / s / "killrates.json").exists()]
    log(f"start: {len(todo)} designs, at most {a.lanes} kill-rate runs at a time with step6_killrates.py's, "
        f"{a.jobs} jobs each")
    procs, failed, free_polls = {}, [], 0
    while todo or procs:
        for s, p in list(procs.items()):
            if p.poll() is not None:
                del procs[s]
                ok = p.returncode == 0 and (root / s / "killrates.json").exists()
                if ok:
                    k = json.loads((root / s / "killrates.json").read_text())
                    log(f"{s}: done in {k['minutes']} min, tiers {k['tiers']}")
                else:
                    log(f"{s}: FAILED (exit {p.returncode})")
                    failed.append(s)
        main, mine = running("hard_ab=killrate"), running(LABEL)
        free = main is not None and mine is not None and main + max(mine, len(procs)) < a.lanes
        free_polls = free_polls + 1 if free else 0        # two polls in a row: not the gap between two designs
        if todo and free_polls >= 2:
            free_polls = 0
            s = todo.pop(0)
            (root / s).mkdir(parents=True, exist_ok=True)
            logf = open(root / s / "run.log", "a")
            procs[s] = subprocess.Popen([sys.executable, str(Path(__file__)), "run", s, "--jobs", str(a.jobs)],
                                        cwd=REPO, stdout=logf, stderr=subprocess.STDOUT)
            log(f"{s}: start ({main} step6_killrates.py runs going)")
            continue
        time.sleep(30)
    log(f"end: {len(ORDER) - len(failed)} designs with current-set kill rates" +
        (f"; FAILED: {failed}" if failed else ""))
    sys.exit(1 if failed else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("seed")
    r.add_argument("--jobs", type=int, default=2)
    r.add_argument("--designs-root", default="designs_dec04", help=argparse.SUPPRESS)              # smoke tests
    r.add_argument("--tasks-root", default="tasks_gen", help=argparse.SUPPRESS)                    # smoke tests
    r.add_argument("--current", default=None, help=argparse.SUPPRESS)                               # smoke tests
    r.add_argument("--out-root", default=None, help=argparse.SUPPRESS)                              # smoke tests
    r.add_argument("--limit", type=int, default=0, help=argparse.SUPPRESS)                          # smoke tests
    c = sub.add_parser("chain")
    c.add_argument("--lanes", type=int, default=4)
    c.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    if a.cmd == "run":
        a.current = a.current or f"results/hard_ab/step6/current/{a.seed}.json"
        cmd_run(a)
    else:
        cmd_chain(a)


if __name__ == "__main__":
    main()
