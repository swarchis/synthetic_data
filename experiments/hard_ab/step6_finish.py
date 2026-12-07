#!/usr/bin/env python3
"""hard_ab step 6, the end (PREREG.md, Bug sets, "Task layout" and "Frozen per design"; build prompt step 6): per
design, once step6_select.py has written its selected.json and step6_current_killrates.py its killrates.json:
  1. step6_tasks.py build <seed>   (results/hard_ab/tasks_tiered/<seed>/, mutants_tiered.json, frozen_bugs.json)
  2. step6_tasks.py check --only <seed>
  3. a FROZEN.md section for the design (freeze.py): step6_tasks.py freeze-list's files, with the spec.md and
     golden hashes that check compared every task folder against.
Designs go one at a time, in step6_killrates.ORDER as they become ready; a design whose build or check fails is
logged and left unfrozen (no solver call can use it: step7_solve.py's preflight needs its section). When every
design is frozen, or nothing upstream is running any more, it writes the GATE 3 report (gate3_report.py) and ends.

    caffeinate -i -s python3 experiments/hard_ab/step6_finish.py
Log: results/hard_ab/step6/finish.log
"""

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import step6_tasks as T                          # noqa: E402
from step6_killrates import ORDER               # noqa: E402

STEP6 = REPO / "results" / "hard_ab" / "step6"
FROZEN = HERE / "FROZEN.md"
POLL = 60
UPSTREAM = (r"experiments/hard_ab/step6_killrates\.py", r"experiments/hard_ab/step6_select\.py",
            r"experiments/hard_ab/step6_current_killrates\.py")


def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def log(msg):
    line = f"{now()} {msg}"
    with open(STEP6 / "finish.log", "a") as f:
        f.write(line + "\n")
    print(line, flush=True)


def title(seed):
    return f"Step 6: {seed}'s bug sets (before its first solver call)"


def frozen(seed):
    return f"\n## {title(seed)}\n" in FROZEN.read_text()


def ready(seed):
    """step6_select.py wrote selected.json (after drops.json) and step6_current_killrates.py killrates.json; a file
    read while it is written does not parse."""
    try:
        return all(json.loads(p.read_text()) is not None
                   for p in (STEP6 / seed / "drops.json", STEP6 / seed / "selected.json",
                             STEP6 / "current_kr" / seed / "killrates.json"))
    except (OSError, ValueError):
        return False


def upstream_running():
    """A Python process running one of the step 6 scripts (not a shell line that only names one)."""
    for pat in UPSTREAM:
        p = subprocess.run(["pgrep", "-f", rf"^[^ ]*[Pp]ython[0-9.]*( -[^ ]+)* ([^ ]*/)?{pat}( |$)"],
                           capture_output=True, text=True)
        if p.stdout.split():
            return True
    return False


def run(cmd, logname):
    with open(STEP6 / seed_log(logname), "a") as f:
        f.write(f"\n# {now()} $ {' '.join(cmd)}\n")
        f.flush()
        return subprocess.run(cmd, cwd=REPO, stdout=f, stderr=subprocess.STDOUT).returncode


def seed_log(name):
    return f"finish_{name}.log"


def finish(seed):
    if not (T.TIERED / seed).exists():
        rc = run([sys.executable, "experiments/hard_ab/step6_tasks.py", "build", seed], seed)
        if rc != 0:
            log(f"{seed}: build FAILED (exit {rc}); see results/hard_ab/step6/{seed_log(seed)}")
            return False
    probs = T.check_seed(seed)
    if probs:
        log(f"{seed}: check FAILED: {probs[:5]}")
        return False
    sd, top = T.design_files(seed)
    fb = json.loads((STEP6 / seed / "frozen_bugs.json").read_text())
    cur = [r["tier"] for r in fb["current"]]
    tie = [r["tier"] for r in fb["tiered"]]
    note = (f"step6_tasks.py check passed at {now()}: spec.md and golden.v of the prompt task "
            f"({fb['prompt_task']}, byte-identical in both task folders), of the current set's {len(cur)} task folders and of "
            f"the tiered set's {len(tie)} equal designs_dec04/{seed}/spec.md (sha256 {T.sha(sd / 'spec.md')}) and "
            f"{top}.v (sha256 {T.sha(sd / f'{top}.v')}); every buggy.v has the sha256 frozen_bugs.json lists. "
            f"Current set: " + ", ".join(f"{t} {cur.count(t)}" for t in ("easy", "medium", "hard"))
            + f", untiered {cur.count(None)}. Tiered set: "
            + ", ".join(f"{t} {tie.count(t)}" for t in ("easy", "medium", "hard")) + " (quotas 13, 13, 14).")
    rc = run([sys.executable, "experiments/hard_ab/freeze.py", title(seed), "--note", note, *T.freeze_paths(seed)],
             seed)
    if rc != 0 or not frozen(seed):
        log(f"{seed}: freeze FAILED (exit {rc})")
        return False
    log(f"{seed}: built, checked and frozen; tiered easy/medium/hard "
        + "/".join(str(tie.count(t)) for t in ("easy", "medium", "hard")))
    return True


def main():
    log(f"start: {sum(frozen(s) for s in ORDER)} of {len(ORDER)} designs already frozen")
    failed = set()
    while True:
        todo = [s for s in ORDER if not frozen(s) and s not in failed]
        if not todo:
            break
        did = False
        for s in todo:
            if ready(s):
                did = True
                if not finish(s):
                    failed.add(s)
        if did:
            continue
        if not upstream_running():
            log(f"nothing upstream is running; not ready: {[s for s in todo if not ready(s)]}")
            break
        time.sleep(POLL)
    rc = subprocess.run([sys.executable, "experiments/hard_ab/gate3_report.py"], cwd=REPO,
                        capture_output=True, text=True).returncode
    done = [s for s in ORDER if frozen(s)]
    log(f"end: {len(done)} of {len(ORDER)} designs frozen" + (f"; FAILED: {sorted(failed)}" if failed else "")
        + f"; GATE 3 report {'written' if rc == 0 else f'FAILED (exit {rc})'}: results/hard_ab/gate3/GATE3.md")
    sys.exit(0 if len(done) == len(ORDER) and rc == 0 else 1)


if __name__ == "__main__":
    main()
