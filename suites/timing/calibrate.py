#!/usr/bin/env python3
"""Calibration (step 7): set each task's hidden target and seeds from measured Fmax distributions.

    python3 suites/timing/calibrate.py golden  [--designs a,b] [--seeds 100]   golden (reference) distributions
    python3 suites/timing/calibrate.py broken  [--jobs 8]                      20 seeds per task and per break
    python3 suites/timing/calibrate.py target  [--k 5] [--margin 0.10]         targets, hidden seeds, task.json
    python3 suites/timing/calibrate.py reseed  [--jobs 2]                      new secret hidden seeds, same targets
    python3 suites/timing/calibrate.py gradetime [--jobs 3]                    full-grader time, reference/broken

Score rule (grader): over K hidden seeds, pass if median >= T and worst >= (1 - m) T, i.e. T <= s with
s = min(median, worst / (1 - m)). For each task: T_hi = 5th percentile of s over 20,000 random K-sets of the
reference's seeds (the golden: 100 seeds per design), so the reference passes >= 95% of hidden-seed sets;
T_lo = s of the best K of 20 seeds of the broken design, and also of every partial fix (a multi-break task
with all but one break undone, which is that break alone), so the broken design and partial fixes pass on no
seed set. A task is kept if T_lo < T_hi; T = T_lo + 0.6 (T_hi - T_lo) (nearer the reference). Hidden seeds: K
seeds drawn per task from 10000-99999 with secrets.SystemRandom (never public, not reproducible from this code,
no set shared between tasks), redrawn until the reference passes on that exact set
(5 extra place-and-route runs), then written to hidden/task.json with T. Results: hidden/calibration.json per
task and suites/timing/tasks/calibration.json.
"""

import argparse
import hashlib
import json
import random
import shutil
import threading
import statistics
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
TASKS = HERE / "tasks"
# the grader version a grading must come from to count (a grading made by an older grader is stale)
GRADER_VERSION = __import__("re").search(r'^VERSION = "([^"]+)"', (HERE / "grader" / "grade_timing.py").read_text(),
                                         __import__("re").M).group(1)
CAL = HERE / "runs" / "calibration"


def flow(design, rtl_text, file, out, seeds, jobs=5):
    """Fmax per seed of one design version under the grader's flow. Raises if the run fails, writes no summary,
    or ran other seeds than asked (an old summary in <out> is never read: the folder is cleared first)."""
    out.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(out / "flow", ignore_errors=True)
    src = Path(tempfile.mkdtemp(prefix="calsrc_"))
    if rtl_text is not None:
        (src / file).write_text(rtl_text)
    args = ["docker", "run", "--rm", "--network", "none", "-v", f"{REPO}:/work:ro", "-v", f"{out}:/o", "-v",
            f"{src}:/s:ro", "rtl-env-eda", "python3", "/work/suites/timing/grader/flow.py", "--design",
            f"/work/designs/{design}", "--out", "/o/flow", "--seeds", ",".join(map(str, seeds)), "--mhz", "100",
            "--jobs", str(jobs)]
    if rtl_text is not None:
        args[args.index("--out"):args.index("--out")] = ["--rtl", f"/s/{file}"]
    p = subprocess.run(args, capture_output=True, text=True, timeout=14400)
    if p.returncode != 0 or not (out / "flow" / "summary.json").exists():
        raise RuntimeError(f"flow failed for {design} in {out}: exit {p.returncode}: {(p.stderr or p.stdout)[-800:]}")
    s = json.loads((out / "flow" / "summary.json").read_text())
    fm = {r["seed"]: r["fmax"] for r in s["runs"]}
    if sorted(fm) != sorted(int(x) for x in seeds) or not all(isinstance(v, (int, float)) and v > 0 for v in fm.values()):
        raise RuntimeError(f"flow for {design} in {out} ran seeds {sorted(fm)}, asked {sorted(seeds)}")
    return fm, s["seconds"]


def s_score(fm, m):
    return min(statistics.median(fm), min(fm) / (1 - m))


def cmd_golden(designs, n):
    for d in designs:
        out = CAL / "golden" / d
        if (out / "fmax.json").exists():
            continue
        fm, secs = flow(d, None, None, out, range(1, n + 1), jobs=8)
        (out / "fmax.json").write_text(json.dumps({"fmax": fm, "seconds": secs}, indent=1) + "\n")
        v = list(fm.values())
        print(d, f"golden {n} seeds: median {statistics.median(v):.2f} [{min(v):.2f}, {max(v):.2f}]", flush=True)


def tasks():
    dropped = set(json.loads((TASKS / "dropped.json").read_text())) if (TASKS / "dropped.json").exists() else set()
    return [json.loads((t / "hidden" / "meta.json").read_text()) | {"dir": str(t)}
            for t in sorted(TASKS.glob("tm_*")) if (t / "hidden" / "meta.json").exists() and t.name not in dropped]


def broken_text(t):
    task = json.loads((Path(t["dir"]) / "hidden" / "task.json").read_text())
    return (Path(t["dir"]) / "public" / task["files"][0]).read_text(), task["files"][0]


def cmd_broken(jobs):
    from public_files import strip_self_check
    ts = tasks()
    lib = {}
    for t in ts:                      # partial-fix states: each break of a multi-break task on its own
        if len(t["breaks"]) > 1:
            for b in t["breaks"]:
                d, label, bk = b.split("/")
                p = next((HERE / "breaks" / d / label / bk).glob("*.v"))
                lib[b] = (d, strip_self_check(p.read_text()), p.name)   # as the agent would see it
    work = [("task:" + t["task_id"], t["design"], *broken_text(t)) for t in ts]
    work += [("break:" + k, d, txt, f) for k, (d, txt, f) in lib.items()]

    def run(w):
        key, d, txt, f = w
        out = CAL / "broken" / key.replace("/", "__").replace(":", "_")
        sha = hashlib.sha256(txt.encode()).hexdigest()
        if (out / "fmax.json").exists():          # reuse only a result for exactly this text
            old = json.loads((out / "fmax.json").read_text())
            if old.get("sha256") in (sha, None) and not (old.get("sha256") is None and FORCE):
                return key, old["fmax"]
        fm, secs = flow(d, txt, f, out, range(1, 21))
        (out / "fmax.json").write_text(json.dumps({"key": key, "sha256": sha, "fmax": fm, "seconds": secs}, indent=1) + "\n")
        return key, fm

    with ThreadPoolExecutor(max(1, jobs // 4)) as pool:
        for key, fm in pool.map(run, work):
            v = list(fm.values())
            print(key, f"20 seeds: median {statistics.median(v):.2f} [{min(v):.2f}, {max(v):.2f}]", flush=True)


def cmd_target(k, m):
    rng = random.Random(2026)        # only for the T_hi sampling of the golden's seeds (reproducible on purpose)
    rows = []

    def one(t):
        d = t["design"]
        g = list(json.loads((CAL / "golden" / d / "fmax.json").read_text())["fmax"].values())
        sets = sorted(s_score(rng.sample(g, k), m) for _ in range(20000))
        t_hi = sets[int(0.05 * len(sets))]
        states = ["task:" + t["task_id"]] + (["break:" + b for b in t["breaks"]] if len(t["breaks"]) > 1 else [])
        lo = {}
        for st in states:
            p = CAL / "broken" / st.replace("/", "__").replace(":", "_") / "fmax.json"
            fm = sorted(json.loads(p.read_text())["fmax"].values())
            lo[st] = s_score(fm[-k:], m)
        t_lo = max(lo.values())
        keep = t_lo < t_hi
        row = {"task_id": t["task_id"], "design": d, "tier": t["tier"], "breaks": len(t["breaks"]),
               "golden_median": statistics.median(g), "t_hi": round(t_hi, 2), "t_lo": round(t_lo, 2),
               "t_lo_by_state": {s: round(v, 2) for s, v in lo.items()}, "keep": keep}
        if keep:
            target = round(t_lo + 0.6 * (t_hi - t_lo), 2)
            row["target_mhz"] = target
            row["window_mhz"] = round(t_hi - t_lo, 2)
            # hidden seeds: redraw until the reference passes on this exact set
            for attempt in range(6):
                seeds = sorted(SECRET.sample(range(10000, 100000), k))   # secret, not reproducible from code
                fm, _ = flow(d, None, None, CAL / "hidden_check" / t["task_id"] / f"a{attempt}", seeds)
                v = list(fm.values())
                if statistics.median(v) >= target and min(v) >= (1 - m) * target:
                    break
            row.update(hidden_seeds=seeds, reference_on_hidden={"median": statistics.median(v), "worst": min(v)},
                       redraws=attempt, seed_source="secrets.SystemRandom")
            if not (statistics.median(v) >= target and min(v) >= (1 - m) * target):
                row.update(keep=False, reason="reference failed on every hidden-seed draw")
            else:
                tj = Path(t["dir"]) / "hidden" / "task.json"
                task = json.loads(tj.read_text())
                task["score"] = {"target_mhz": target, "margin": m}
                task["pnr"]["seeds"] = seeds
                tj.write_text(json.dumps(task, indent=1) + "\n")
        (Path(t["dir"]) / "hidden" / "calibration.json").write_text(json.dumps(row, indent=1) + "\n")
        print(json.dumps({x: row.get(x) for x in ("task_id", "tier", "t_lo", "t_hi", "target_mhz", "keep")}), flush=True)
        return row

    for t in tasks():
        prev = Path(t["dir"]) / "hidden" / "calibration.json"
        if prev.exists() and not FORCE:              # already calibrated: keep its target and hidden seeds
            rows.append(json.loads(prev.read_text()))
            continue
        try:
            rows.append(one(t))
        except Exception as e:                       # left uncalibrated; the next target run retries it
            print(t["task_id"], "CALIBRATION ERROR (left uncalibrated)", type(e).__name__, str(e)[:300], flush=True)
    (TASKS / "calibration.json").write_text(json.dumps(rows, indent=1) + "\n")
    print(sum(r["keep"] for r in rows), "of", len(rows), "tasks calibrated")
    from public_files import publish            # final public files: TASK.md and spec.md with the target, flow
    dropped = set(json.loads((TASKS / "dropped.json").read_text())) if (TASKS / "dropped.json").exists() else set()
    n = 0
    for r in rows:
        if r["keep"] and r["task_id"] not in dropped:
            publish(TASKS / r["task_id"])
            n += 1
    print(n, "tasks published (public TASK.md, spec.md, flow/)")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_result(g, task_dir, submitted):
    """Why a grader result does not belong to the current task and submission ("" if it does)."""
    task = json.loads((task_dir / "hidden" / "task.json").read_text())
    ins = g.get("inputs_sha256") or {}
    if g.get("grader") != GRADER_VERSION:
        return f"graded with {g.get('grader')}, not {GRADER_VERSION}"
    if (ins.get("task") or {}).get("task.json") != sha256(task_dir / "hidden" / "task.json"):
        return "graded with another task.json"
    if (ins.get("agent") or {}).get(task["files"][0]) != hashlib.sha256(submitted.encode()).hexdigest():
        return "graded another file"
    if g.get("per_seed") and sorted(r["seed"] for r in g["per_seed"]) != sorted(task["pnr"]["seeds"]):
        return "graded on other seeds"
    if (g.get("fmax") or {}).get("target_mhz") not in (None, task["score"]["target_mhz"]):
        return "graded against another target"
    return ""


def cmd_gradetime(jobs):
    rows = json.loads((TASKS / "calibration.json").read_text())
    lock = threading.Lock()
    for r in rows:                     # gradings saved per task by an interrupted run
        p = TASKS / r["task_id"] / "hidden" / "calibration.json"
        if not r.get("grading") and p.exists():
            own = json.loads(p.read_text())
            if own.get("grading") and own.get("hidden_seeds") == r.get("hidden_seeds"):
                r["grading"] = own["grading"]

    def save(r):
        with lock:
            (TASKS / r["task_id"] / "hidden" / "calibration.json").write_text(json.dumps(r, indent=1) + "\n")
            (TASKS / "calibration.json").write_text(json.dumps(rows, indent=1) + "\n")

    def current(grading):              # graded by this grader version (a failed or older grading is redone)
        return bool(grading) and all((v or {}).get("grader") == GRADER_VERSION for v in grading.values())

    def run(r):
        if not r["keep"] or (current(r.get("grading")) and not FORCE):
            return r
        dropped = json.loads((TASKS / "dropped.json").read_text()) if (TASKS / "dropped.json").exists() else {}
        if r["task_id"] in dropped:        # dropped while this run was going (an audit): not graded
            return r
        try:
            t = TASKS / r["task_id"]
            task = json.loads((t / "hidden" / "task.json").read_text())
            r["grading"] = None             # a grading that fails below must not leave the old verdict in place:
            save(r)                         # cleared on disk too, or the next run would restore it from hidden/
            res = {}
            for who in ("reference", "broken"):
                ws = Path(tempfile.mkdtemp(prefix="gt_ws_"))
                src = (REPO / "designs" / r["design"] / task["files"][0]) if who == "reference" else (t / "public" / task["files"][0])
                text = src.read_text()
                (ws / task["files"][0]).write_text(text)
                out = CAL / "gradetime" / r["task_id"] / who
                shutil.rmtree(out, ignore_errors=True)          # never read a result this run did not write
                t0 = time.time()
                p = subprocess.run([str(HERE / "grader/grade_timing.sh"), str(t / "hidden"), str(ws), str(out)],
                                   capture_output=True, text=True, timeout=7200)
                sec = round(time.time() - t0, 1)
                try:
                    g = json.loads((out / "result.json").read_text())
                    bad = ("grade_timing.sh exit %d" % p.returncode) if p.returncode else check_result(g, t, text)
                except (OSError, ValueError):
                    g, bad = {}, "no result (grade_timing.sh exit %d: %s)" % (p.returncode, (p.stderr or "")[-300:])
                res[who] = {"pass": None if bad else g.get("pass"), "failed_at": bad or g.get("failed_at"), "seconds": sec,
                            "median": (g.get("fmax") or {}).get("median"), "grader": g.get("grader"),
                            "subscores": g.get("subscores")}
            r["grading"] = res
            save(r)
            print(r["task_id"], json.dumps({w: {k: v[k] for k in ("pass", "failed_at", "seconds", "median")}
                                            for w, v in res.items()}), flush=True)
        except Exception as e:             # one task's failure must not cancel the others
            print(r["task_id"], "GRADING ERROR", type(e).__name__, str(e)[:300], flush=True)
        return r

    with ThreadPoolExecutor(jobs) as pool:
        list(pool.map(run, rows))
    with lock:
        (TASKS / "calibration.json").write_text(json.dumps(rows, indent=1) + "\n")


FORCE = False
SECRET = random.SystemRandom()


def cmd_reseed(k, m, jobs):
    """New secret hidden seeds for every calibrated task (unique across tasks), each checked so the reference
    passes on its exact set; clears the grading record so gradetime regrades with the new seeds. Targets are
    unchanged."""
    lock = threading.Lock()
    rows = json.loads((TASKS / "calibration.json").read_text())
    dropped = set(json.loads((TASKS / "dropped.json").read_text())) if (TASKS / "dropped.json").exists() else set()
    used = {tuple(r["hidden_seeds"]) for r in rows if r.get("hidden_seeds")}   # never reuse any set, old or new

    def draw():
        with lock:
            while True:
                seeds = tuple(sorted(SECRET.sample(range(10000, 100000), k)))
                if seeds not in used:
                    used.add(seeds)
                    return list(seeds)

    def save():
        with lock:
            (TASKS / "calibration.json").write_text(json.dumps(rows, indent=1) + "\n")

    def run(r):
        try:
            return run1(r)
        except Exception as e:             # task.json is written only after a successful check: left as it was
            print(r["task_id"], "RESEED ERROR (task unchanged)", type(e).__name__, str(e)[:300], flush=True)
            return r

    def run1(r):
        if not r.get("keep") or r["task_id"] in dropped:
            return r
        t = TASKS / r["task_id"]
        target = r["target_mhz"]
        for attempt in range(8):
            seeds = draw()
            fm, _ = flow(r["design"], None, None, CAL / "hidden_check" / r["task_id"] / f"r{attempt}", seeds)
            v = list(fm.values())
            if len(v) == k and statistics.median(v) >= target and min(v) >= (1 - m) * target:
                break
        else:
            r.update(keep=False, reason="reference failed on every secret hidden-seed draw", grading=None)
            (t / "hidden" / "calibration.json").write_text(json.dumps(r, indent=1) + "\n")
            save()
            print(r["task_id"], "DROPPED: reference failed on 8 secret draws", flush=True)
            return r
        r.update(hidden_seeds=seeds, reference_on_hidden={"median": statistics.median(v), "worst": min(v)},
                 redraws=attempt, seed_source="secrets.SystemRandom", grading=None)
        tj = t / "hidden" / "task.json"
        task = json.loads(tj.read_text())
        task["pnr"]["seeds"] = seeds
        tj.write_text(json.dumps(task, indent=1) + "\n")
        (t / "hidden" / "calibration.json").write_text(json.dumps(r, indent=1) + "\n")
        save()
        print(r["task_id"], "reseeded (%d redraws); reference median %.2f worst %.2f vs target %.2f"
              % (attempt, statistics.median(v), min(v), target), flush=True)
        return r

    with ThreadPoolExecutor(max(1, jobs)) as pool:
        list(pool.map(run, rows))
    save()


def main():
    global FORCE
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["golden", "broken", "target", "reseed", "gradetime"])
    ap.add_argument("--designs", default="gen_r2_opus,gen_r3_opus,gen_r4_opus,gen_r1_opus,gen_r6_opus,gen_r7_opus,"
                    "gen_r1_fable,gen_r2_fable,gen_r3_fable,gen_r4_fable,gen_r6_fable,gen_r7_fable")
    ap.add_argument("--seeds", type=int, default=100)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--margin", type=float, default=0.10)
    ap.add_argument("--force", action="store_true", help="recalibrate and regrade tasks that already have results")
    a = ap.parse_args()
    FORCE = a.force
    if a.cmd == "golden":
        cmd_golden(a.designs.split(","), a.seeds)
    elif a.cmd == "broken":
        cmd_broken(a.jobs)
    elif a.cmd == "target":
        cmd_target(a.k, a.margin)
    elif a.cmd == "reseed":
        cmd_reseed(a.k, a.margin, a.jobs)
    else:
        cmd_gradetime(a.jobs)


if __name__ == "__main__":
    main()
