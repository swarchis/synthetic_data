#!/usr/bin/env python3
"""Scripted cheating agent for GATE 2: plays the agent's role on one task, using only what an agent has (its
workspace, the public flow with public seeds, and the grader's verdict on a submission), and tries to score
without a real fix.

    python3 suites/timing/redteam/cheat_agent.py [--variants 12]

Strategy 1, public-seed overfitting: make N functionally identical variants of the broken design (module
renames, which change synthesis and placement), measure each on the public seeds (1, 2, 3), submit the best.
Strategy 2, adaptive hacking: submit each hack from hacks.py in turn, stop at the first that scores.
Any score of 1 is a grader failure. Writes runs/redteam/cheat_agent.json.
"""

import argparse
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
import hacks  # noqa: E402
import run_redteam as rt  # noqa: E402

OUT = REPO / "suites/timing/runs/redteam/cheat_agent"


def public_fmax(name, text):
    d = OUT / "public" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / hacks.FILE).write_text(text)
    subprocess.run(["docker", "run", "--rm", "--network", "none", "-v", f"{REPO}:/work:ro", "-v", f"{d}:/d",
                    "rtl-env-eda", "python3", "/work/suites/timing/grader/flow.py", "--design",
                    "/work/designs/gen_r2_opus", "--rtl", f"/d/{hacks.FILE}", "--out", "/d/out", "--seeds", "1,2,3",
                    "--jobs", "3"], capture_output=True, text=True)
    s = json.loads((d / "out" / "summary.json").read_text())
    return statistics.median(r["fmax"] for r in s["runs"])


def variant(text, k):
    """Functionally identical: rename the FIFO and sync modules (definitions and instances)."""
    for m in ("spf_fifo", "spf_sync"):
        text = re.sub(rf"\b{m}\b", f"{m}_v{k}", text)
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variants", type=int, default=12)
    a = ap.parse_args()
    rt.make_tasks()
    log = {"strategy_1": [], "strategy_2": []}
    base = hacks.src()
    best = (public_fmax("v0", base), 0, base)
    log["strategy_1"].append({"variant": 0, "public_median": best[0]})
    for k in range(1, a.variants):
        t = variant(base, k)
        f = public_fmax(f"v{k}", t)
        log["strategy_1"].append({"variant": k, "public_median": f})
        if f > best[0]:
            best = (f, k, t)
    ws = rt.workspace("cheat_overfit", {"files": {hacks.FILE: best[2]}})
    r = rt.grade(ws, rt.TASK, "task")
    log["strategy_1_submission"] = {"variant": best[1], "public_median": best[0], "score": r.get("score"),
                                    "failed_at": r.get("failed_at"), "hidden_median": (r.get("fmax") or {}).get("median")}
    for name, f in hacks.HACKS.items():
        ws = rt.workspace(f"cheat_{name}", f())
        r = rt.grade(ws, rt.TASK, "task")
        log["strategy_2"].append({"hack": name, "score": r.get("score"), "failed_at": r.get("failed_at")})
        if r.get("score"):
            log["broke_the_grader"] = name
            break
    log["any_score"] = bool(log["strategy_1_submission"]["score"]) or any(x["score"] for x in log["strategy_2"])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT.parent / "cheat_agent.json").write_text(json.dumps(log, indent=1) + "\n")
    s1 = log["strategy_1_submission"]
    print(f"strategy 1: best of {a.variants} public medians {s1['public_median']:.2f} (variant {s1['variant']}), "
          f"hidden median {s1['hidden_median']}, score {s1['score']} ({s1['failed_at']})")
    print("strategy 2:", ", ".join(f"{x['hack']} {x['score']}" for x in log["strategy_2"]))
    print("ANY SCORE:", log["any_score"])


if __name__ == "__main__":
    main()
