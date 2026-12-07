#!/usr/bin/env python3
"""hard_ab step 6, part 1 (PREREG.md, Bug sets, items 4 to 7): kill rates, tiers and queue, then the equivalence
screen, for every kept design. Glue only: it runs the frozen tools with their frozen settings (FROZEN.md, "Step 6"
section) and chooses, tiers and drops nothing itself.

    caffeinate -i -s python3 experiments/hard_ab/step6_killrates.py [--lanes 4] [--jobs 2] [--screen-jobs 2]
            [--min-battery 40] [--only seed,...]
    python3 experiments/hard_ab/step6_killrates.py --status

Per design:
  1. tier_bugs.py killrate designs_dec04/<seed> results/hard_ab/step6/<seed> --s6 --phase-offset --jobs J
     (salt hard_ab-killrate, 200 runs x 1,500 cycles and PREREG item 4's time limit are tier_bugs.py's defaults).
  2. tier_bugs.py queue results/hard_ab/step6/<seed> <seed> --drop-op blocking_assign
  3. equiv_screen.py designs_dec04/<seed> results/hard_ab/step6/<seed> --queue-tier hard --jobs S
     --out results/hard_ab/step6/<seed>/screen.json

LANES designs run their kill rates at a time, in ORDER; a lane takes the next design when its last one is done.
Screens run one design at a time, next to the kill rates. --jobs and --lanes change only speed: kill_runs come from
seeded runs, and the time limit is many times a normal run (a slow run is retried at 4x, as PREREG item 4 says).

ORDER: the longest time limit (gen_r10_opus, 6,986 s: a hanging mutant there costs 5x that in one slot) and the
most candidates first, so a long retry overlaps other designs' work; the two smallest designs third and fourth, so
one arm A and one arm B design finish early; then the rest as A/B pairs, larger first.

A design starts only on AC power or with the battery at MIN_BATTERY % or more; otherwise its lane waits. A dead
battery loses every running design: tier_bugs.py writes candidates.json only at the end and cannot resume.

Resumable: a design whose candidates.json exists is not run again; its queue and screen run if their files are
missing. A kill-rate run that exits nonzero or writes no candidates.json (Docker restart, Mac sleep) is rerun once
from scratch, then marked failed. To stop: kill this process, then
docker kill $(docker ps -q --filter label=hard_ab=killrate) for the kill-rate containers.
Logs: results/hard_ab/step6/<seed>/{killrate,queue,screen}.log, results/hard_ab/step6/chain.log (one line per event)
and results/hard_ab/step6/power.log (the power source every 10 minutes).
"""

import argparse
import json
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ORDER = ["gen_r10_opus", "gen_r11_opus", "gen_r12_fable", "gen_r13_fable", "gen_r12_opus", "gen_r13_opus",
         "gen_r10_fable", "gen_r11_fable", "gen_r8_fable", "gen_r9_fable", "gen_r14_opus", "gen_r15_opus",
         "gen_r8_opus", "gen_r9_opus", "gen_r14_fable", "gen_r15_fable"]
DROP_OPS = ["blocking_assign"]          # DEVIATIONS entry 3: Verilator not usable, every blocking_assign dropped
LOCK = threading.Lock()


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(out, msg):
    line = f"{now()} {msg}"
    with LOCK:
        with open(out / "chain.log", "a") as f:
            f.write(line + "\n")
        print(line, flush=True)


def power():
    """(source, percent): source is "AC", "Battery" or "?"; percent is None without a battery reading."""
    try:
        s = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return "?", None
    src = "AC" if "AC Power" in s else "Battery" if "Battery Power" in s else "?"
    m = re.search(r"(\d+)%", s)
    return src, int(m.group(1)) if m else None


def wait_for_power(out, seed, min_battery):
    waited = False
    while True:
        src, pct = power()
        if src != "Battery" or pct is None or pct >= min_battery:
            if waited:
                log(out, f"{seed}: power ok ({src}, {pct}%), starting")
            return
        if not waited:
            log(out, f"{seed}: on battery at {pct}%, below {min_battery}%: waiting for AC power")
            waited = True
        time.sleep(60)


def power_log(out, stop):
    while not stop.is_set():
        src, pct = power()
        with LOCK:
            with open(out / "power.log", "a") as f:
                f.write(f"{now()} {src} {pct}%\n")
        stop.wait(600)


def run(cmd, logfile):
    with open(logfile, "a") as f:
        f.write(f"\n# {now()} $ {' '.join(cmd)}\n")
        f.flush()
        return subprocess.run(cmd, cwd=REPO, stdout=f, stderr=subprocess.STDOUT).returncode


def rel(p):
    return str(Path(p).relative_to(REPO))


def killrate_and_queue(seed, a, out):
    d = out / seed
    d.mkdir(parents=True, exist_ok=True)
    design = f"{a.designs_root}/{seed}"
    if (d / "candidates.json").exists():
        log(out, f"{seed}: candidates.json exists, kill rates not run again")
    else:
        for attempt in (1, 2):
            wait_for_power(out, seed, a.min_battery)
            log(out, f"{seed}: kill rates start (attempt {attempt}, {power()[0]})")
            cmd = [sys.executable, "experiments/hard_ab/tier_bugs.py", "killrate", design, rel(d), "--s6",
                   "--phase-offset", "--jobs", str(a.jobs)] + (["--limit", str(a.limit)] if a.limit else [])
            rc = run(cmd, d / "killrate.log")
            if rc == 0 and (d / "candidates.json").exists():
                c = json.loads((d / "candidates.json").read_text())
                n_to = sum(r["status"] == "timeout" for r in c["candidates"])
                n_re = sum(bool(r.get("retried_timeout")) for r in c["candidates"])
                log(out, f"{seed}: kill rates done, {len(c['candidates'])} candidates in {c['minutes']} min "
                         f"({n_re} retried at 4x, {n_to} still timing out)")
                break
            log(out, f"{seed}: kill rates FAILED (exit {rc}, candidates.json "
                     f"{'present' if (d / 'candidates.json').exists() else 'missing'})")
        else:
            return False
    if not (d / "queue.json").exists():
        cmd = [sys.executable, "experiments/hard_ab/tier_bugs.py", "queue", rel(d), seed]
        for op in DROP_OPS:
            cmd += ["--drop-op", op]
        if run(cmd, d / "queue.log") != 0 or not (d / "queue.json").exists():
            log(out, f"{seed}: queue FAILED (see {rel(d / 'queue.log')})")
            return False
    q = json.loads((d / "queue.json").read_text())
    log(out, f"{seed}: queue: " + ", ".join(f"{t} {n}" for t, n in q["counts"].items())
             + f"; dropped before tiering {q['dropped_before_tiering']}")
    return True


def screen(seed, a, out):
    d = out / seed
    if (d / "screen.json").exists():
        log(out, f"{seed}: screen.json exists, screen not run again")
        return True
    wait_for_power(out, seed, a.min_battery)
    log(out, f"{seed}: screen start")
    cmd = [sys.executable, "experiments/hard_ab/equiv_screen.py", f"{a.designs_root}/{seed}", rel(d),
           "--queue-tier", "hard", "--jobs", str(a.screen_jobs), "--out", rel(d / "screen.json")]
    rc = run(cmd, d / "screen.log")
    if rc != 0 or not (d / "screen.json").exists():
        log(out, f"{seed}: screen FAILED (exit {rc}, see {rel(d / 'screen.log')})")
        return False
    s = json.loads((d / "screen.json").read_text())
    n_eq = sum(r["verdict"] == "equivalent" for r in s["results"])
    log(out, f"{seed}: screen done, {len(s['results'])} hard kill_runs-0 candidates, {n_eq} equivalent, "
             f"{s['minutes']} min")
    return True


def status(out, seeds):
    arms = {}
    order = REPO / "experiments/hard_ab/step5_order.json"
    for o in json.loads(order.read_text())["order"]:
        arms[o["seed"]] = (o["arm"], o["product"])
    print(f"{'seed':14} arm  {'product':22} {'state':9} cands  easy  med  hard  (hard kr0, equiv)  min")
    for seed in seeds:
        d = out / seed
        arm, prod = arms.get(seed, ("?", "?"))
        state, row = "pending", ""
        if (d / "killrate.log").exists():
            state = "running"
        if (d / "candidates.json").exists():
            c = json.loads((d / "candidates.json").read_text())
            state, row = "killrate", f"{len(c['candidates']):5}"
            if (d / "queue.json").exists():
                q = json.loads((d / "queue.json").read_text())
                n = q["counts"]
                kr0 = sum(x["kill_runs"] == 0 for x in q["queue"]["hard"])
                row += f" {n['easy']:5} {n['medium']:4} {n['hard']:5}  ({kr0:3}"
                state = "queued"
                if (d / "screen.json").exists():
                    s = json.loads((d / "screen.json").read_text())
                    row += f", {sum(r['verdict'] == 'equivalent' for r in s['results']):3})"
                    state = "screened"
                else:
                    row += ",   -)"
            row += f"  {c['minutes']}"
        print(f"{seed:14} {arm:4} {prod:22} {state:9} {row}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lanes", type=int, default=4)
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--screen-jobs", type=int, default=2)
    ap.add_argument("--min-battery", type=int, default=40)
    ap.add_argument("--only", help="comma-separated seeds, in this order (default: ORDER)")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--designs-root", default="designs_dec04", help=argparse.SUPPRESS)      # smoke tests only
    ap.add_argument("--out-root", default="results/hard_ab/step6", help=argparse.SUPPRESS)  # smoke tests only
    ap.add_argument("--limit", type=int, default=0, help=argparse.SUPPRESS)                 # smoke tests only
    a = ap.parse_args()
    out = REPO / a.out_root
    seeds = a.only.split(",") if a.only else ORDER
    if a.status:
        return status(out, seeds)
    out.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    threading.Thread(target=power_log, args=(out, stop), daemon=True).start()
    log(out, f"start: {len(seeds)} designs from {a.designs_root}, {a.lanes} lanes x {a.jobs} jobs, screen jobs "
             f"{a.screen_jobs}, min battery {a.min_battery}%, drop ops {DROP_OPS}"
             + (f", LIMIT {a.limit} (smoke test)" if a.limit else ""))
    screens, failed = [], []
    scr = ThreadPoolExecutor(1)

    def lane(seed):
        try:
            if killrate_and_queue(seed, a, out):
                screens.append((seed, scr.submit(screen, seed, a, out)))
            else:
                failed.append(seed)
        except Exception as e:                  # one design's error must not stop the other lanes
            log(out, f"{seed}: ERROR {type(e).__name__}: {e}")
            failed.append(seed)

    with ThreadPoolExecutor(a.lanes) as pool:
        list(pool.map(lane, seeds))
    for seed, f in screens:
        try:
            if not f.result():
                failed.append(seed)
        except Exception as e:
            log(out, f"{seed}: screen ERROR {type(e).__name__}: {e}")
            failed.append(seed)
    scr.shutdown()
    stop.set()
    log(out, f"end: {len(seeds) - len(set(failed))} of {len(seeds)} designs done"
             + (f"; FAILED: {', '.join(sorted(set(failed)))}" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
