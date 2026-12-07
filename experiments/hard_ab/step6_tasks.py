#!/usr/bin/env python3
"""hard_ab step 6, the end (PREREG.md, Bug sets, "Task layout" and "Frozen per design"): each design's tiered tasks
folder and the bug lists that FROZEN.md hashes before the first solver call.

    python3 experiments/hard_ab/step6_tasks.py build <seed> [--rebuild]
    python3 experiments/hard_ab/step6_tasks.py check [--only seed,...]
    python3 experiments/hard_ab/step6_tasks.py freeze-list [--only seed,...]

build, from results/hard_ab/step6/<seed>/selected.json (step6_select.py) and current_kr/<seed>/killrates.json:
  - results/hard_ab/tasks_tiered/<seed>/: a byte-identical copy of the current set's prompt_task folder (the first bug
    task of tasks_gen/<seed>, which run_testgen.py's suite mode asks with), plus one t_* folder per tiered bug, as
    nov15's select_bugs.py writes them: golden.v, buggy.v, spec.md, tests/diff.json from designs_dec04/<seed>, and
    meta.json. The task id is nov15's: "t_" + sha1(seed, "bugfix", source)[:10]. tasks_gen/<seed> is not changed.
  - results/hard_ab/step6/<seed>/mutants_tiered.json: {seed: [task ids]}, the tiered set's mutants.json for grading
    (the current set's is results/hard_ab/step6/current/<seed>.json).
  - results/hard_ab/step6/<seed>/frozen_bugs.json: each set's bug list with task id, tier, kill rate, operator, line,
    before and after, and the sha256 of each buggy source (a current-set bug whose kill rate could not be measured
    has tier null).
  It refuses to overwrite an existing tasks folder unless --rebuild, which PREREG allows only for a logged tool fix
  before any solver call.
check: for every design, the tasks folders that solvers and the grader read against the final design files: spec.md
and golden.v of both prompt_task copies and of every tiered task equal designs_dec04/<seed>; the prompt_task copy is
byte-identical to tasks_gen's; every listed task id exists, with its buggy.v's sha256 as in frozen_bugs.json.
freeze-list: the files to hash in FROZEN.md, one per line (for experiments/hard_ab/freeze.py).
"""

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "scripts"))
import bugs                                       # noqa: E402  TIERS
from step6_killrates import ORDER                 # noqa: E402

STEP6 = REPO / "results" / "hard_ab" / "step6"
TIERED = REPO / "results" / "hard_ab" / "tasks_tiered"
DESIGNS = REPO / "designs_dec04"
TASKS_GEN = REPO / "tasks_gen"


def read(p):
    return json.loads(Path(p).read_text())


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def rel(p):
    return str(Path(p).resolve().relative_to(REPO.resolve()))


def prompt_task(seed):
    """The task run_testgen.py's suite mode asks with: bug_tasks(config)[seed][0] over tasks_gen/<seed>."""
    import os
    import run_testgen
    cwd = os.getcwd()
    os.chdir(REPO)                       # run_testgen resolves config["tasks"] from the repository root
    try:
        return run_testgen.bug_tasks({"tasks": f"tasks_gen/{seed}", "seeds": seed})[seed][0].name
    finally:
        os.chdir(cwd)


def design_files(seed):
    sd = DESIGNS / seed
    top = read(sd / "meta.json")["top"]
    return sd, top


def bug_rows_current(seed):
    kr = {b["task"]: b for b in read(STEP6 / "current_kr" / seed / "killrates.json")["bugs"]}
    rows = []
    for t in read(STEP6 / "current" / f"{seed}.json")[seed]:
        m = read(TASKS_GEN / seed / t / "meta.json")
        k = kr[t]
        edits = m.get("bugs") or [m["bug"]]
        rows.append({"task_id": t, "task_type": m["task_type"], "tier": k["tier"], "kill_runs": k["kill_runs"],
                     "runs": k["runs"], "kill_rate": None if k["kill_runs"] is None else k["kill_runs"] / k["runs"],
                     "status": k["status"], "operator": m.get("label"),
                     "edits": [{"type": e.get("type"), "line": e.get("line"), "before": e.get("before"),
                                "after": e.get("after")} for e in edits],
                     "buggy_sha256": sha(TASKS_GEN / seed / t / "buggy.v")})
        if rows[-1]["buggy_sha256"] != k["buggy_sha256"]:
            sys.exit(f"{seed} {t}: buggy.v changed since its kill rate was measured")
    return rows


def task_id(seed, src):
    return "t_" + hashlib.sha1(f"{seed}\0bugfix\0{src}".encode()).hexdigest()[:10]


def cmd_build(a):
    seed = a.seed
    sel = read(STEP6 / seed / "selected.json")
    if not (STEP6 / "current_kr" / seed / "killrates.json").exists():
        sys.exit(f"{seed}: no current-set kill rates yet (step6_current_killrates.py)")
    dest = TIERED / seed
    if dest.exists():
        if not a.rebuild:
            sys.exit(f"{rel(dest)} exists; --rebuild replaces it (PREREG: only for a logged tool fix, before any "
                     f"solver call)")
        shutil.rmtree(dest)
        print(f"{seed}: --rebuild: removed {rel(dest)}")
    sd, top = design_files(seed)
    golden, spec, diff = (sd / f"{top}.v").read_text(), (sd / "spec.md").read_text(), (sd / "diff.json").read_text()
    meta_d = read(sd / "meta.json")
    pt = prompt_task(seed)
    status = {r["idx"]: r["status"] for r in read(STEP6 / seed / "candidates.json")["candidates"]}
    shutil.copytree(TASKS_GEN / seed / pt, dest / pt)
    ids, tiered = [], []
    for t in bugs.TIERS:
        for c in sel["selected"][t]:
            src = (STEP6 / seed / "sources" / f"m{c['idx']:04d}.v").read_text()
            if hashlib.sha256(src.encode()).hexdigest() != c["source_sha256"]:
                sys.exit(f"{seed} m{c['idx']:04d}: source changed since selection")
            tid = task_id(seed, src)
            if tid == pt or tid in ids:
                sys.exit(f"{seed} m{c['idx']:04d}: task id {tid} is taken (the prompt task or another bug)")
            td = dest / tid
            (td / "tests").mkdir(parents=True)
            (td / "golden.v").write_text(golden)
            (td / "buggy.v").write_text(src)
            (td / "spec.md").write_text(spec)
            (td / "tests" / "diff.json").write_text(diff)
            (td / "meta.json").write_text(json.dumps({
                "task_id": tid, "task_type": "bugfix", "label": c["op"], "seed": seed, "top": top,
                "bug": {"type": c["op"], "line": c["line"], "before": c["before"], "after": c["after"]},
                "tier": t, "kill_runs": c["kill_runs"], "runs": c["runs"], "candidate": f"m{c['idx']:04d}",
                "spec_quote": c["record"].get("spec_quote"), "certificate": c["certificate"],
                "failing_tests": ["witness"], "source": meta_d.get("source", ""),
                "license": meta_d.get("license", ""), "generator": "hard_ab step6_tasks.py"}, indent=2) + "\n")
            ids.append(tid)
            tiered.append({"task_id": tid, "task_type": "bugfix", "tier": t, "kill_runs": c["kill_runs"],
                           "runs": c["runs"], "kill_rate": c["kill_runs"] / c["runs"], "status": status[c["idx"]],
                           "operator": c["op"], "candidate": f"m{c['idx']:04d}",
                           "edits": [{"type": c["op"], "line": c["line"], "before": c["before"],
                                      "after": c["after"]}],
                           "buggy_sha256": hashlib.sha256(src.encode()).hexdigest()})
    (STEP6 / seed / "mutants_tiered.json").write_text(json.dumps({seed: sorted(ids)}, indent=1) + "\n")
    (STEP6 / seed / "frozen_bugs.json").write_text(json.dumps({
        "seed": seed, "prompt_task": pt, "tiered_tasks": rel(dest), "current_tasks": f"tasks_gen/{seed}",
        "current": bug_rows_current(seed), "tiered": tiered}, indent=1) + "\n")
    print(f"{seed}: {rel(dest)}: prompt task {pt} + {len(ids)} tiered tasks "
          + ", ".join(f"{t} {len(sel['selected'][t])}" for t in bugs.TIERS))


def check_seed(seed):
    probs = []
    sd, top = design_files(seed)
    g, s = sha(sd / f"{top}.v"), sha(sd / "spec.md")
    fb = read(STEP6 / seed / "frozen_bugs.json")
    pt = fb["prompt_task"]
    if pt != prompt_task(seed):
        probs.append(f"prompt task {pt} is no longer tasks_gen's first bug task ({prompt_task(seed)})")
    a, b = TASKS_GEN / seed / pt, TIERED / seed / pt
    fa = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
    fbb = sorted(p.relative_to(b) for p in b.rglob("*") if p.is_file())
    if fa != fbb or any(sha(a / f) != sha(b / f) for f in fa):
        probs.append(f"tasks_tiered/{seed}/{pt} is not a byte-identical copy of tasks_gen/{seed}/{pt}")
    for root, rows in ((TASKS_GEN / seed, fb["current"]), (TIERED / seed, fb["tiered"])):
        for t in [pt] + [r["task_id"] for r in rows]:
            td = root / t
            if not td.is_dir():
                probs.append(f"{rel(td)} missing")
                continue
            if sha(td / "golden.v") != g or sha(td / "spec.md") != s:
                probs.append(f"{rel(td)}: golden.v or spec.md differs from designs_dec04/{seed}")
        for r in rows:
            if (root / r["task_id"]).is_dir() and sha(root / r["task_id"] / "buggy.v") != r["buggy_sha256"]:
                probs.append(f"{rel(root / r['task_id'])}/buggy.v differs from frozen_bugs.json")
    mt = read(STEP6 / seed / "mutants_tiered.json")[seed]
    if sorted(mt) != sorted(r["task_id"] for r in fb["tiered"]):
        probs.append("mutants_tiered.json and frozen_bugs.json list different tiered tasks")
    extra = sorted(p.name for p in (TIERED / seed).iterdir() if p.name not in set(mt) | {pt})
    if extra:
        probs.append(f"tasks_tiered/{seed} holds other folders: {extra[:5]}")
    cur = read(STEP6 / "current" / f"{seed}.json")[seed]
    if sorted(cur) != sorted(r["task_id"] for r in fb["current"]):
        probs.append("current/<seed>.json and frozen_bugs.json list different current tasks")
    return probs


def seeds_of(a):
    return a.only.split(",") if a.only else ORDER


def cmd_check(a):
    bad = 0
    for seed in seeds_of(a):
        if not (STEP6 / seed / "frozen_bugs.json").exists():
            print(f"{seed}: not built")
            bad += 1
            continue
        probs = check_seed(seed)
        print(f"{seed}: " + ("ok" if not probs else "PROBLEMS:\n  " + "\n  ".join(probs)))
        bad += bool(probs)
    sys.exit(1 if bad else 0)


def freeze_paths(seed):
    """The files and folders FROZEN.md hashes for one design before its first solver call (repo-relative)."""
    d = STEP6 / seed
    fb = read(d / "frozen_bugs.json")
    out = [d / f for f in ("candidates.json", "queue.json", "screen.json", "selected.json", "drops.json",
                           "mutants_tiered.json", "frozen_bugs.json")]
    out += [STEP6 / "current" / f"{seed}.json", STEP6 / "current_kr" / seed / "killrates.json"]
    out += [TIERED / seed, TASKS_GEN / seed / fb["prompt_task"], DESIGNS / seed]
    return [rel(p) for p in out]


def cmd_freeze_list(a):
    print("\n".join(p for seed in seeds_of(a) for p in freeze_paths(seed)))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("seed")
    b.add_argument("--rebuild", action="store_true")
    for name in ("check", "freeze-list"):
        p = sub.add_parser(name)
        p.add_argument("--only")
    a = ap.parse_args()
    {"build": cmd_build, "check": cmd_check, "freeze-list": cmd_freeze_list}[a.cmd](a)


if __name__ == "__main__":
    main()
