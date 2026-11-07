"""Run one test of a model-written suite on a chosen design (golden, or a variant that encodes an alternative
reading of the prose spec), optionally with patches. Same mechanics as scripts/patch_rerun.py; only the design
file differs. Model-written code: run ONLY in the no-network container.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env python3 \
        results/_audit_sasc_prose/challenge_luna_oc_sasc_2/run_on_design.py <run> <id> <test> <design.v> [patches.json]
"""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "scripts")
from sim import run_once
from testgen import MAKEFILE, SEED, _ports

run, uid, test, design = sys.argv[1:5]
pairs = json.loads(Path(sys.argv[5]).read_text())[f"{uid}|{test}"] if len(sys.argv) > 5 else []
answer = next(json.loads(l) for l in (Path(run) / "answers.jsonl").read_text().splitlines()
              if json.loads(l)["task_id"] == uid)
code = answer["code"]
for old, new in pairs:
    assert code.count(old) == 1, f"patch text found {code.count(old)} times: {old!r}"
    code = code.replace(old, new)
top, _, _ = _ports(Path("tasks") / answer["prompt_task"])
work = Path(tempfile.mkdtemp())
(work / "Makefile").write_text(MAKEFILE.format(top=top))
(work / "design.v").write_text(Path(design).read_text())
(work / "test_dut.py").write_text(code)
env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "COCOTB_TEST_FILTER": f"'(^|\\.)({test})\\Z'"}
r = run_once(work, [], env, 120, base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
print(f"{r['status']:5} {uid} {test} on {design} with {len(pairs)} patch(es)")
if r["status"] != "pass":
    i = r["log"].find("Error")
    print("      ", r["log"][max(0, i - 200):i + 400].replace("\n", "\n       "))
