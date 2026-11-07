"""Challenger helper: run one test (or the whole suite when test is '-') of a suite on golden, with edits.

    python3 results/_audit_ac97_runs/challenge_oc_ac97_12/run_one.py <run> <suite_id> <test|-> <edits.json> [grep]

edits.json: [["old", "new"], ...] applied in order (each old must occur exactly once); [] = original suite.
Prints log lines containing the grep pattern (default CHK), traceback lines, and PASS/FAIL lines.
Run only inside the rtl-env container with --network none (model-written code); writes only to a temp dir.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path("/work")
sys.path.insert(0, str(ROOT / "scripts"))
from testgen import MAKEFILE, SEED, _ports  # noqa: E402


def main():
    run, uid, test, edits = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
    pat = sys.argv[5] if len(sys.argv) > 5 else "CHK"
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}[uid]
    code = ans["code"]
    for old, new in json.loads(edits.read_text()):
        assert code.count(old) == 1, f"edit text found {code.count(old)} times: {old[:80]!r}"
        code = code.replace(old, new)
    task = ROOT / "tasks" / ans["prompt_task"]
    top, _, _ = _ports(task)
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text((task / "golden.v").read_text())
    (work / "test_dut.py").write_text(code)
    env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
    env.update(PWD=str(work), COCOTB_RANDOM_SEED=SEED, RANDOM_SEED=SEED, PYTHONDONTWRITEBYTECODE="1")
    if test != "-":
        env["COCOTB_TEST_FILTER"] = f"'(^|\\.)({test})\\Z'"
    p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=1800)
    for line in p.stdout.splitlines():
        if (pat in line or "test_dut.py" in line or "Error" in line or " PASS " in line
                or " FAIL " in line or "TESTS=" in line):
            print(line[:500])


if __name__ == "__main__":
    main()
