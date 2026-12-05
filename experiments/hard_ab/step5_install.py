#!/usr/bin/env python3
"""hard_ab step 5: rerun the runner's gate and install on a fixed design (PREREG "Fixes": after a design's last fix,
check_design.sh is rerun on the fixed files, and tasks_gen/<seed> is rebuilt by build_tasks.py through do_install's
staging path, with the same rule: at least 40 caught, pool at least 40). Free: simulation only.

    python3 -B experiments/hard_ab/step5_install.py <seed> --fixed <folder> [--tag <name>] [--dry]

<folder> holds the fixed spec.md, <top>.v and diff.json; meta.json comes from designs_dec04/<seed>. The round's top
and pins come from experiments/gen_designs/runner.py's ROUNDS (read, not imported).
1. Gate: a sandbox laid out like the runner's (<seed>.v, spec.md, diff.json, meta.json) under
   <root>/<seed>/install_<tag>/sandbox; experiments/gen_designs/check_design.sh <sandbox> <seed> <top> <pins> with
   GEN_CHECK_JOBS=8, as do_gate runs it. It passes on exit 0 with a last "RESULT: PASS" line.
2. Install: staging (<top>.v, spec.md, diff.json, meta.json) mounted as designs/<seed>, build_tasks.py <seed> --out
   tasks_gen/_staging_<seed> --jobs 6 in the rtl-env container with do_install's mounts and flags; counts from
   summary.txt as the runner's summary_counts reads them; it passes with caught >= 40 and pool >= 40.
3. Only if both pass and not --dry: designs/<seed> becomes the staging files and tasks_gen/<seed> the new build (as
   do_install swaps them), and designs_dec04/<seed>'s spec.md, <top>.v and diff.json become the fixed ones.
   Otherwise nothing outside <root> changes, and tasks_gen/_staging_<seed> is removed.
Writes results/hard_ab/step5/<seed>/install_<tag>.json: times, gate result, counts, and sha256 before and after.
"""

import argparse
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RUNNER = REPO / "experiments" / "gen_designs" / "runner.py"
CHECK = REPO / "experiments" / "gen_designs" / "check_design.sh"
ROOT = Path("/Users/Shared/rtl-env-gen/hard_ab_step5")
OUT = REPO / "results" / "hard_ab" / "step5"
BUILD_JOBS = 6                                # runner.py: GRADE_JOBS, BUILD_JOBS = 6, 6


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def rounds():
    tree = ast.parse(RUNNER.read_text())
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "ROUNDS" for t in n.targets):
            return ast.literal_eval(n.value)
    sys.exit("runner.py has no ROUNDS")


def summary_counts(tasks_dir):
    """runner.py's summary_counts: caught single bugs (bugfix kept + capped) and the hidden-bug pool."""
    text = (tasks_dir / "summary.txt").read_text()
    row = next(l for l in text.splitlines() if l.split() and l.split()[0] not in ("seed", "TOTAL", "by"))
    made, nocomp, hang, survived, capped, bugfix, m2, m3, m4, comp, mod, total = map(int, row.split()[1:13])
    return {"made": made, "no_compile": nocomp, "hang": hang, "survived": survived, "caught": bugfix + capped,
            "bugfix": bugfix, "multibug": m2 + m3 + m4, "pool": bugfix + m2 + m3 + m4, "total_tasks": total}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seed")
    ap.add_argument("--fixed", required=True)
    ap.add_argument("--tag", default="fix1")
    ap.add_argument("--root", default=str(ROOT))
    ap.add_argument("--dry", action="store_true", help="gate and build only; change nothing outside --root")
    a = ap.parse_args()
    seed, fixed = a.seed, Path(a.fixed)
    rnd = next((r for r in rounds() if seed.startswith(f"gen_r{r['round']}_")), None)
    if rnd is None:
        sys.exit(f"{seed}: no runner round")
    top, pins = rnd["top"], rnd["pins"]
    dec = REPO / "designs_dec04" / seed
    names = ["spec.md", f"{top}.v", "diff.json"]
    if any(not (fixed / n).is_file() for n in names):
        sys.exit(f"{fixed} must hold {', '.join(names)}")
    work = Path(a.root) / seed / f"install_{a.tag}"
    if work.exists():
        sys.exit(f"{work} exists: pick another --tag")
    sb, staging = work / "sandbox", work / "staging"
    sb.mkdir(parents=True)
    staging.mkdir()
    shutil.copyfile(fixed / f"{top}.v", sb / f"{seed}.v")
    shutil.copyfile(fixed / f"{top}.v", staging / f"{top}.v")
    for n in ("spec.md", "diff.json"):
        shutil.copyfile(fixed / n, sb / n)
        shutil.copyfile(fixed / n, staging / n)
    shutil.copyfile(dec / "meta.json", sb / "meta.json")
    shutil.copyfile(dec / "meta.json", staging / "meta.json")
    rec = {"seed": seed, "tag": a.tag, "dry": a.dry, "top": top, "pins": pins, "started": now(),
           "fixed": {n: sha(fixed / n) for n in names},
           "before": {f"designs_dec04/{seed}/{n}": sha(dec / n) for n in names}
           | {f"designs/{seed}/{n}": sha(REPO / "designs" / seed / n) for n in names}}
    out_json = OUT / seed / f"install_{a.tag}.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)

    def finish(ok, why):
        rec.update(ok=ok, why=why, finished=now())
        out_json.write_text(json.dumps(rec, indent=1) + "\n")
        print(f"{seed} install_{a.tag}: {'PASS' if ok else 'FAIL'}: {why}")
        sys.exit(0 if ok else 1)

    t0 = time.time()
    p = subprocess.run([str(CHECK), str(sb), seed, top, pins], capture_output=True, text=True, timeout=1400,
                       env=dict(os.environ, GEN_MODE="step5", GEN_CHECK_JOBS="8"))
    out = p.stdout + p.stderr
    (work / "gate.txt").write_text(out)
    last = [l for l in out.splitlines() if l.startswith("RESULT:")]
    rec["gate"] = {"rc": p.returncode, "result": last[-1] if last else None, "minutes": round((time.time() - t0) / 60, 1)}
    if not (p.returncode == 0 and last and last[-1].startswith("RESULT: PASS")):
        finish(False, f"gate: rc {p.returncode}, {last[-1] if last else 'no RESULT line'}")

    tmp = REPO / "tasks_gen" / f"_staging_{seed}"
    if tmp.exists():
        shutil.rmtree(tmp)
    t0 = time.time()
    cmd = ["docker", "run", "--rm", "--name", f"step5build_{seed}_{os.getpid()}", "--label", "gen_mode=step5",
           "--label", f"gen_seed={seed}", "--network", "none", "-e", "PYTHONDONTWRITEBYTECODE=1",
           "-v", f"{REPO}/scripts:/work/scripts:ro", "-v", f"{staging}:/work/designs/{seed}:ro",
           "-v", f"{REPO}/tasks_gen:/work/tasks_gen", "-w", "/work", "rtl-env", "python3",
           "scripts/build_tasks.py", seed, "--out", f"/work/tasks_gen/_staging_{seed}", "--jobs", str(BUILD_JOBS)]
    b = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    (work / "build.txt").write_text(b.stdout + b.stderr)
    try:
        counts = summary_counts(tmp)
    except Exception as e:                       # noqa: BLE001  any missing or malformed summary is a failed build
        shutil.rmtree(tmp, ignore_errors=True)
        rec["build"] = {"rc": b.returncode, "minutes": round((time.time() - t0) / 60, 1)}
        finish(False, f"build rc {b.returncode}, no summary ({e})")
    rec["build"] = {"rc": b.returncode, "minutes": round((time.time() - t0) / 60, 1), **counts}
    if counts["caught"] < 40 or counts["pool"] < 40:
        shutil.rmtree(tmp, ignore_errors=True)
        finish(False, f"build gave {counts['caught']} caught / {counts['pool']} pool (< 40)")
    if a.dry:
        shutil.rmtree(tmp, ignore_errors=True)
        finish(True, f"dry: gate passes, build gives {counts['caught']} caught / {counts['pool']} pool; nothing swapped")
    dest, tasks = REPO / "designs" / seed, REPO / "tasks_gen" / seed
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(staging, dest)
    if tasks.exists():
        shutil.rmtree(tasks)
    tmp.rename(tasks)
    for n in names:
        shutil.copyfile(fixed / n, dec / n)
    rec["after"] = {f"designs_dec04/{seed}/{n}": sha(dec / n) for n in names} \
        | {f"designs/{seed}/{n}": sha(dest / n) for n in names}
    finish(True, f"installed: {counts['caught']} caught, pool {counts['pool']}, {counts['survived']} survived")


if __name__ == "__main__":
    main()
