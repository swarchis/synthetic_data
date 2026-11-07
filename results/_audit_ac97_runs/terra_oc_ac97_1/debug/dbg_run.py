"""Debug runner (audit helper): apply patches to one suite's code, run one test alone on golden,
print the full log (tail=0) or the DBG/error lines. Run only in the rtl-env container with --network none.
    python3 dbg_run.py <run> <patches.json> <key> [tail_lines]
"""
import json, os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, "/work/scripts")
from testgen import MAKEFILE, SEED, _ports
ROOT = Path("/work")
run, pfile, key = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
tail = int(sys.argv[4]) if len(sys.argv) > 4 else 80
uid, test = key.split("|")
ans = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}[uid]
code = ans["code"]
for old, new in json.loads(pfile.read_text()).get(key, []):
    assert code.count(old) == 1, (code.count(old), old[:80])
    code = code.replace(old, new)
task = ROOT / "tasks" / ans["prompt_task"]
top, _, _ = _ports(task)
work = Path(tempfile.mkdtemp())
(work / "Makefile").write_text(MAKEFILE.format(top=top))
(work / "design.v").write_text((task / "golden.v").read_text())
(work / "test_dut.py").write_text(code)
env = {k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ}
env.update({"PWD": str(work), "COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "PYTHONUNBUFFERED": "1",
            "COCOTB_TEST_FILTER": f"'(^|\\.)({test})\\Z'"})
p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
log = p.stdout
if tail == 0:
    print(log)
else:
    lines = [l for l in log.splitlines() if "DBG" in l or "Error" in l or "FAIL" in l or "PASS" in l]
    print("\n".join(lines[-tail:]))
