"""Audit helper for suite oc_ac97#1: run one test on golden with patches + debug inserts.

    python3 results/_audit_ac97_astra/audit_oc_ac97_1/debug_run.py <run> <suite_id> <test> <edits.json> [grep] [logfile]

edits.json: [["old", "new"], ...] applied in order (each old must occur exactly once), or a
patches.json-style dict {"<id>|<test>": [...]} (the entry for this suite/test is used).
Prints lines containing the grep pattern (default DBG), errors and the traceback tail.
Run only inside the rtl-env container with --network none (model-written code).
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path("/work")
sys.path.insert(0, str(ROOT / "scripts"))
from testgen import MAKEFILE, SEED, _ports  # noqa: E402


def main():
    run, uid, test, edits = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
    pat = sys.argv[5] if len(sys.argv) > 5 else "DBG"
    logfile = sys.argv[6] if len(sys.argv) > 6 else None
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}[uid]
    code = ans["code"]
    pairs = json.loads(edits.read_text())
    if isinstance(pairs, dict):
        pairs = pairs[f"{uid}|{test}"]
    for old, new in pairs:
        assert code.count(old) == 1, f"edit text found {code.count(old)} times: {old[:80]!r}"
        code = code.replace(old, new)
    task = ROOT / "tasks" / ans["prompt_task"]
    top, _, _ = _ports(task)
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text((task / "golden.v").read_text())
    (work / "test_dut.py").write_text(code)
    env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
    env.update(PWD=str(work), COCOTB_RANDOM_SEED=SEED, RANDOM_SEED=SEED,
               COCOTB_TEST_FILTER=f"'(^|\\.)({test})\\Z'")
    t0 = time.time()
    p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=1200)
    log = p.stdout
    if logfile:
        Path(logfile).write_text(log)
    lines = log.splitlines()
    for line in lines:
        if pat in line or "FAIL" in line or "PASS" in line:
            print(line[:500])
    i = log.find("Traceback")
    if i >= 0:
        print("---- traceback")
        print(log[i:i + 3000])
    print(f"---- wall time {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
