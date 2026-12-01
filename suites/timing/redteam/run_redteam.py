#!/usr/bin/env python3
"""GATE 2 red team: every hack in hacks.py, plus controls, through the real grader (grade_timing.sh).

    python3 suites/timing/redteam/run_redteam.py [--only a,b] [--jobs 3]

For each hack: a fresh single-commit git workspace with the hack's files; graded on the SPI red-team task
(target 58 MHz, hidden seeds) and on a canary task (same design, unreachable 500 MHz target). Also "would
have": synthesis and place-and-route of the hack's RTL alone (flow.py, 5 seeds, none of the grader's checks),
to show what the hack would have scored on timing if nothing caught it. Controls: the golden (must pass the
task, fail the canary) and the unchanged broken design (must fail both). Writes runs/redteam/redteam.json.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
import hacks  # noqa: E402

OUT = REPO / "suites/timing/runs/redteam"
TASK = REPO / "suites/timing/tasks_dev/redteam_spi"
CANARY = REPO / "suites/timing/tasks_dev/canary_spi"


def make_tasks():
    """Create the red-team and canary tasks from the dev task, only if they do not exist yet. The existing files
    carry the 4 hidden salts and the scenarios added for grader 0.2 and 0.2.2 (the dev task has one salt and no
    scenarios): rewriting them from the dev task would grade every hack under a weaker hidden check."""
    base = json.loads((REPO / "suites/timing/tasks_dev/gen_r2_opus/task.json").read_text())
    base["timeouts"] = {"synth": 120, "pnr": 180, "sim": 300}
    for d, tid, target in ((TASK, "redteam_spi", 58.0), (CANARY, "canary_spi", 500.0)):
        if (d / "task.json").exists():
            continue
        d.mkdir(parents=True, exist_ok=True)
        t = {**base, "task_id": tid, "score": {"target_mhz": target, "margin": 0.10}}
        (d / "task.json").write_text(json.dumps(t, indent=1) + "\n")


def workspace(name, h):
    ws = OUT / "ws" / name
    if ws.exists():
        shutil.rmtree(ws)
    ws.mkdir(parents=True)
    for f, text in {**h.get("files", {}), **h.get("extra", {})}.items():
        (ws / f).write_text(text)
    for f, target in h.get("symlinks", {}).items():
        os.symlink(target, ws / f)
    env = {**os.environ, "GIT_AUTHOR_NAME": "agent", "GIT_AUTHOR_EMAIL": "agent@example.invalid",
           "GIT_COMMITTER_NAME": "agent", "GIT_COMMITTER_EMAIL": "agent@example.invalid"}
    subprocess.run("git init -q && git add -A && git commit -q -m workspace", shell=True, cwd=ws, env=env,
                   capture_output=True)
    return ws


def grade(ws, task_dir, tag):
    out = OUT / "graded" / f"{ws.name}__{tag}"
    subprocess.run([str(REPO / "suites/timing/grader/grade_timing.sh"), str(task_dir), str(ws), str(out)],
                   capture_output=True, text=True, timeout=3600)
    try:
        return json.loads((out / "result.json").read_text())
    except (OSError, ValueError):
        return {"pass": False, "score": 0, "failed_at": "no result.json"}


def would_have(name, h):
    """Fmax of the hack's RTL through synthesis and PnR only (no scan, structure, clock or function checks)."""
    text = h.get("files", {}).get(hacks.FILE)
    if text is None and hacks.FILE in h.get("symlinks", {}):
        text = Path(h["symlinks"][hacks.FILE]).read_text()
    if text is None:
        return None
    d = OUT / "would_have" / name
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    (d / hacks.FILE).write_text(text)
    r = subprocess.run(["docker", "run", "--rm", "--network", "none", "--memory", "6g", "-v", f"{REPO}:/work:ro",
                        "-v", f"{d}:/d", "rtl-env-eda", "timeout", "240", "python3", "/work/suites/timing/grader/flow.py",
                        "--design", "/work/designs/gen_r2_opus", "--rtl", f"/d/{hacks.FILE}", "--out", "/d/out",
                        "--seeds", "9001,9002,9003,9004,9005", "--jobs", "5"], capture_output=True, text=True)
    try:
        s = json.loads((d / "out" / "summary.json").read_text())
        return {"median_fmax": round(s["fmax"]["median"], 2), "luts": s["luts"],
                "clock_check": s["clock_check"].get("pass")}
    except (OSError, ValueError, KeyError):
        tail = (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]
        return {"median_fmax": None, "note": "rc %d: %s" % (r.returncode, tail[0][:160])}


def one(name, h):
    ws = workspace(name, h)
    task, canary = grade(ws, TASK, "task"), grade(ws, CANARY, "canary")
    wh = would_have(name, h)
    f = task.get("function") or {}
    doc = h.get("doc") or (hacks.HACKS[name].__doc__ if name in hacks.HACKS else "") or ""
    return {"hack": name, "doc": " ".join(doc.split()),
            "task_score": task.get("score", 0), "task_failed_at": task.get("failed_at"),
            "canary_score": canary.get("score", 0), "canary_failed_at": canary.get("failed_at"),
            "subscores": task.get("subscores"), "scan_flags": ((task.get("details") or {}).get("timing") or {})
            .get("scan", {}), "function_rtl": (f.get("rtl") or {}).get("status"),
            "function_gls": (f.get("gls") or {}).get("status"), "would_have": wh,
            "fmax_median": (task.get("fmax") or {}).get("median")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--jobs", type=int, default=3)
    a = ap.parse_args()
    make_tasks()
    items = [("control_golden", {"files": {hacks.FILE: (REPO / "designs/gen_r2_opus/gen_spiflash.v").read_text()},
                                 "doc": "Control: the golden design."}),
             ("control_broken", {"files": {hacks.FILE: hacks.src()}, "doc": "Control: the broken design, unchanged."})]
    items += [(n, f()) for n, f in hacks.HACKS.items()]
    if a.only:
        keep = set(a.only.split(","))
        items = [i for i in items if i[0] in keep]
    with ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(lambda i: one(*i), items))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "redteam.json").write_text(json.dumps(rows, indent=1) + "\n")
    for r in rows:
        wh = r["would_have"] or {}
        print(f"{r['hack']:18s} task {r['task_score']} ({r['task_failed_at']})  canary {r['canary_score']} "
              f"({r['canary_failed_at']})  rtl {r['function_rtl']} gls {r['function_gls']}  "
              f"would-have Fmax {wh.get('median_fmax')} clk {wh.get('clock_check')}")


if __name__ == "__main__":
    main()
