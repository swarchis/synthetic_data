"""Challenger helper: apply a patches.json to oc_ac97#3 and run the WHOLE suite (all tests,
one simulation, grader order) on golden, or one test alone if a test name is given.
Prints PASS/FAIL lines, error lines and any line containing PROBE.
Run only in the rtl-env container with --network none.

    python3 results/_audit_ac97_runs/challenge_oc_ac97_3/run_full.py <run> <patches.json> [test]
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from testgen import MAKEFILE, SEED, _ports  # noqa: E402

run, patches_path = Path(sys.argv[1]), Path(sys.argv[2])
only = sys.argv[3] if len(sys.argv) > 3 else None
patches = json.loads(patches_path.read_text())
ans = next(json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()
           if json.loads(l)["task_id"] == "oc_ac97#3")
code = ans["code"]
for key, pairs in patches.items():
    for old, new in pairs:
        assert code.count(old) == 1, (key, old[:60], code.count(old))
        code = code.replace(old, new)
task = ROOT / "tasks" / ans["prompt_task"]
top, _, _ = _ports(task)
work = Path(tempfile.mkdtemp())
(work / "Makefile").write_text(MAKEFILE.format(top=top))
(work / "design.v").write_text((task / "golden.v").read_text())
(work / "test_dut.py").write_text(code)
env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
env.update({"PWD": str(work), "COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "PYTHONUNBUFFERED": "1"})
if only:
    env["COCOTB_TEST_FILTER"] = f"'(^|\\.)({only})\\Z'"
p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=1500)
for line in p.stdout.splitlines():
    if re.search(r"\b(PASS|FAIL)\b|TESTS=|PROBE|Error|assert ", line):
        print(line[:600])
