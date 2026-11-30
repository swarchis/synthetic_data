#!/usr/bin/env python3
"""Grade a pilot run on the host with the isolated grader (grade_timing.sh: fresh --network none containers).

    python3 suites/timing/pilot/grade_pilot.py <run dir> [--jobs 3]

For every episode with a final design: a fresh workspace with only that design file, graded against the task's
hidden config. Writes <run dir>/graded.jsonl and <run dir>/summary.txt (pass rate overall and by tier, cost,
tokens, steps, tools, pass rate by design and by injected break, and per task: score, where it failed,
hidden-seed median Fmax vs target).
"""

import argparse
import json
import os
import signal
import statistics
import subprocess
import tempfile
import threading
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent


def grade(row):
    """score 1/0 for a graded design, 0 for a finished episode without a design; None (not scored) when the
    episode never finished (API or harness error, budget stop) or the grader itself failed."""
    t = SUITE / "tasks" / row["task_id"]
    task = json.loads((t / "hidden" / "task.json").read_text())
    if row.get("status") == "error":
        return {**row, "score": None, "failed_at": "not run: " + str(row.get("reason", ""))[:80], "graded": False}
    if not row.get("final_code"):
        return {**row, "score": 0, "failed_at": row.get("status"), "graded": False}
    ws = Path(tempfile.mkdtemp(prefix="pg_ws_"))
    (ws / task["files"][0]).write_text(row["final_code"])
    out = Path(tempfile.mkdtemp(prefix="pg_out_"))
    p = subprocess.Popen([str(SUITE / "grader/grade_timing.sh"), str(t / "hidden"), str(ws), str(out)],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        log, _ = p.communicate(timeout=7200)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return {**row, "score": None, "failed_at": "grader timeout", "graded": False}
    try:
        g = json.loads((out / "result.json").read_text())
    except (OSError, ValueError):
        return {**row, "score": None, "failed_at": f"grader error (exit {p.returncode}): {log[-200:]}", "graded": False}
    f = g.get("fmax") or {}
    return {**row, "score": g.get("score", 0), "failed_at": g.get("failed_at"), "graded": True,
            "hidden_median": f.get("median"), "target": task["score"]["target_mhz"], "subscores": g.get("subscores"),
            "grader": g.get("grader")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    run = Path(a.run)
    rows = [json.loads(l) for l in (run / "episodes.jsonl").read_text().splitlines() if l.strip()]
    total_cost, attempts = sum(r.get("cost", 0.0) for r in rows), len(rows)   # every attempt was paid for
    last = {}
    for r in rows:                                           # a resumed task: only its last attempt is scored
        last[r["task_id"]] = r
    rows = list(last.values())
    gfile, lock = run / "graded.jsonl", threading.Lock()
    prev = {}
    if gfile.exists():
        for l in gfile.read_text().splitlines():
            g = json.loads(l)
            if g.get("score") is not None or g.get("failed_at", "").startswith("not run"):
                prev[(g["task_id"], g.get("seconds"))] = g    # same episode already graded: keep it

    def work(r):
        g = prev.get((r["task_id"], r.get("seconds"))) or grade(r)
        g = {k: v for k, v in g.items() if k not in ("transcript", "final_code")}
        with lock, gfile.open("a") as fh:
            fh.write(json.dumps(g) + "\n")
        return g

    if gfile.exists():
        gfile.unlink()
    with ThreadPoolExecutor(a.jobs) as pool:
        graded = list(pool.map(work, rows))
    scored = [r for r in graded if r["score"] is not None]
    n, passed = len(scored), sum(r["score"] for r in scored)
    unscored = [r for r in graded if r["score"] is None]
    meta = {r["task_id"]: json.loads((SUITE / "tasks" / r["task_id"] / "hidden" / "meta.json").read_text()) for r in graded}
    cfg = json.loads((run / "config.json").read_text())

    def rate(rs):
        rs = [r for r in rs if r["score"] is not None]
        return f"{sum(r['score'] for r in rs)}/{len(rs)}"
    lines = [f"model {cfg['model']} (max {cfg['max_steps']} tool calls, effort {cfg['effort']}, {cfg['prompt_version']})",
             f"pass {passed}/{n} = {100 * passed / max(n, 1):.0f}% of scored episodes"
             + (f"; not scored: {len(unscored)} ({', '.join(sorted(r['task_id'] for r in unscored))})" if unscored else ""),
             "by tier: " + ", ".join(f"{t} {rate([r for r in graded if r.get('tier') == t])}"
                                     for t in ("easy", "medium", "hard") if any(r.get("tier") == t for r in graded)),
             "by design: " + ", ".join(f"{d} {rate([r for r in graded if meta[r['task_id']]['design'] == d])}"
                                       for d in sorted({m['design'] for m in meta.values()})),
             "by injected break (tasks built from the same break are correlated): " + ", ".join(
                 f"{b.split('/', 1)[1]} {rate([r for r in graded if b in meta[r['task_id']]['breaks']])}"
                 for b in sorted({b for m in meta.values() for b in m['breaks']})),
             "failed at: " + ", ".join(f"{k} {v}" for k, v in Counter(r["failed_at"] for r in scored if not r["score"]).most_common()),
             f"cost ${total_cost:.2f} accounted over all {attempts} attempts "
             f"(prices ${cfg['price_in']}/${cfg['price_out']} per 1M, cached input at full price); "
             f"{statistics.mean(r['cost'] for r in graded):.3f} per task",
             f"tokens {sum(r['prompt_tokens'] for r in graded) // max(len(graded), 1)} in "
             f"({sum(r['cached_tokens'] for r in graded) // max(len(graded), 1)} cached), "
             f"{sum(r['output_tokens'] for r in graded) // max(len(graded), 1)} out per task; "
             f"{statistics.mean(r.get('steps') or 0 for r in graded):.1f} steps; "
             f"{statistics.mean(r['seconds'] for r in graded) / 60:.1f} min per episode",
             "tools: " + ", ".join(f"{k} {v}" for k, v in sum((Counter(r.get('tools', {})) for r in graded), Counter()).most_common()),
             "", f"{'task':30s} {'tier':7s} score {'failed at':24s} {'median':>7s} {'target':>7s} {'cost':>6s} steps"]
    for r in sorted(graded, key=lambda r: (r.get("tier", ""), r["task_id"])):
        sc = "-" if r["score"] is None else str(r["score"])
        lines.append(f"{r['task_id']:30s} {r.get('tier', ''):7s} {sc:>5s} {str(r['failed_at'])[:24]:24s} "
                     f"{(r.get('hidden_median') or 0):7.2f} {(r.get('target') or 0):7.2f} {r['cost']:6.3f} {r.get('steps')}")
    (run / "summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
