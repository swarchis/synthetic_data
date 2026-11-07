"""Challenge helper: apply patches to one suite, run one test (or all tests if test == '*') on golden,
print DBG/error lines (or the full log with tail=0). Run only in the rtl-env container with --network none.
    python3 chk_run.py <run> <patches.json> <task_id> <test|*> [tail_lines]
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, "/work/scripts")
from testgen import MAKEFILE, SEED, _ports
ROOT = Path("/work")
run, pfile, uid, test = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]
tail = int(sys.argv[5]) if len(sys.argv) > 5 else 120
ans = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}[uid]
code = ans["code"]
for old, new in json.loads(pfile.read_text()).get(uid + "|" + test, []):
    assert code.count(old) == 1, (code.count(old), old[:80])
    code = code.replace(old, new)
task = ROOT / "tasks" / ans["prompt_task"]
top, _, _ = _ports(task)
work = Path(tempfile.mkdtemp())
(work / "Makefile").write_text(MAKEFILE.format(top=top))
(work / "design.v").write_text((task / "golden.v").read_text())
(work / "test_dut.py").write_text(code)
env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
env.update({"PWD": str(work), "COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "PYTHONUNBUFFERED": "1"})
if test != "*":
    env["COCOTB_TEST_FILTER"] = f"'(^|\\.)({test})\\Z'"
p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=1200)
log = p.stdout
if tail == 0:
    print(log)
else:
    lines = [l for l in log.splitlines() if "DBG" in l or "Error" in l or "FAIL" in l or "PASS" in l
             or "assert" in l]
    print("\n".join(lines[-tail:]))
