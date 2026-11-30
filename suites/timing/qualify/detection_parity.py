#!/usr/bin/env python3
"""Does the APB wait mode catch as many bugs as the default check? (host side; starts rtl-env-eda containers)

    python3 suites/timing/qualify/detection_parity.py <design> [--tasks 40] [--max-waits 2] [--runs-factor 1]
                                                       [--jobs 8] [--seed 11]

For a sample of the design's bug tasks (tasks_gen/<design>/t_*/buggy.v of task_type bugfix), runs the differential check three ways: default mode; wait mode with the buggy design as is
(a candidate that never waits); wait mode with the buggy design behind the keyed shim (a candidate that waits
0..N cycles per address and direction). A bug counts as detected when the check fails. Wait mode passes the
bar when both wait-mode columns detect at least as many bugs as default mode. Writes
suites/timing/qualify/<design>_detection.json with per-task results.
"""

import argparse
import json
import random
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]


def check(cand, golden, cfg_dir):
    r = subprocess.run(["docker", "run", "--rm", "--network", "none", "-v", f"{REPO / 'scripts'}:/scripts:ro",
                        "-v", f"{cand.parent}:/c:ro", "-v", f"{golden.parent}:/g:ro", "-v", f"{cfg_dir}:/cfg:ro",
                        "rtl-env-eda", "python3", "/scripts/diffcheck.py", f"/c/{cand.name}", f"/g/{golden.name}",
                        "/cfg"], capture_output=True, text=True, timeout=7200)
    line = next((l for l in r.stdout.splitlines() if l.startswith('{"status"')), None)
    j = json.loads(line) if line else {"status": "no_result"}
    mm = next((l.strip() for l in (r.stdout + r.stderr).splitlines() if "cycle" in l and "output" in l), None)
    return {"status": j.get("status"), "failed_runs": len(j.get("failed", [])), "first": mm}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("design")
    ap.add_argument("--tasks", type=int, default=40)
    ap.add_argument("--max-waits", type=int, default=2)
    ap.add_argument("--runs-factor", type=float, default=1.0)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    design_dir = REPO / "designs" / a.design
    def is_bugfix(p):
        try:
            return json.loads((p / "meta.json").read_text()).get("task_type") == "bugfix"
        except (OSError, ValueError):
            return False
    tasks = sorted(p for p in (REPO / "tasks_gen" / a.design).glob("t_*") if (p / "buggy.v").exists()
                   and (p / "tests" / "diff.json").exists() and is_bugfix(p))
    tasks = random.Random(a.seed).sample(tasks, min(a.tasks, len(tasks)))
    work = Path(tempfile.mkdtemp(prefix=f"parity_{a.design}_"))
    base = json.loads((design_dir / "diff.json").read_text())
    cfgs = {}
    for mode in ("default", "wait"):
        c = json.loads(json.dumps(base))
        c["runs"] = max(1, round(c.get("runs", 8) * (a.runs_factor if mode == "wait" else 1)))
        c["timeout"] = max(c.get("timeout", 0), 1800) * (a.max_waits + 2)
        if mode == "wait":
            c.setdefault("apb", {})["max_waits"] = a.max_waits
        d = work / f"cfg_{mode}"
        d.mkdir()
        (d / "diff.json").write_text(json.dumps(c))
        cfgs[mode] = d
    jobs = []
    for t in tasks:
        sd = work / t.name
        subprocess.run(["python3", str(HERE / "make_shims.py"), str(design_dir), str(sd), "--max-waits",
                        str(a.max_waits), "--src", str(t / "buggy.v"), "--modes", "keyed"], check=True,
                       capture_output=True, env={"RTL_ENV_SCRIPTS": str(REPO / "scripts"), "PATH": "/usr/bin:/bin"})
        gold = t / "golden.v"
        jobs += [(t.name, "default", t / "buggy.v", gold, cfgs["default"]),
                 (t.name, "wait", t / "buggy.v", gold, cfgs["wait"]),
                 (t.name, "wait_keyed", sd / "keyed.v", gold, cfgs["wait"])]
    t0 = time.time()
    with ThreadPoolExecutor(a.jobs) as pool:
        out = list(pool.map(lambda j: (j[0], j[1], check(j[2], j[3], j[4])), jobs))
    per = {}
    for name, mode, r in out:
        per.setdefault(name, {})[mode] = r
    det = {m: sum(1 for v in per.values() if v[m]["status"] != "pass") for m in ("default", "wait", "wait_keyed")}
    flips = {n: {m: v[m]["status"] for m in v} for n, v in per.items()
             if v["default"]["status"] != "pass" and any(v[m]["status"] == "pass" for m in ("wait", "wait_keyed"))}
    rec = {"design": a.design, "tasks": len(tasks), "max_waits": a.max_waits, "runs_factor": a.runs_factor,
           "detected": det, "pass": det["wait"] >= det["default"] and det["wait_keyed"] >= det["default"],
           "missed_in_wait_mode": flips, "seconds": round(time.time() - t0, 1), "per_task": per}
    (HERE / f"{a.design}_detection.json").write_text(json.dumps(rec, indent=1) + "\n")
    print(json.dumps({k: rec[k] for k in ("design", "tasks", "runs_factor", "detected", "pass", "seconds")}))
    for n, v in flips.items():
        print("  missed:", n, v, per[n]["default"]["first"])


if __name__ == "__main__":
    main()
