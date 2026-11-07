"""Challenger helper: run oc_ac97#2 (or one/several of its tests) on golden with text edits, print key lines.

    python3 results/_audit_ac97_astra/challenge_oc_ac97_2/run_edits.py <test-regex|ALL> <edits.json> [grep]

edits.json: [["old", "new"], ...] applied in order to the model's code (each old must occur exactly once).
Run only inside the rtl-env container with --network none (model-written code).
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

RUN = ROOT / "results/testgen_openai-gpt-6-astra_20261107-0852"
UID = "oc_ac97#2"


def main():
    test, edits = sys.argv[1], Path(sys.argv[2])
    pat = sys.argv[3] if len(sys.argv) > 3 else "DBG"
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()}[UID]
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
    env.update(PWD=str(work), COCOTB_RANDOM_SEED=SEED, RANDOM_SEED=SEED)
    if test != "ALL":
        env["COCOTB_TEST_FILTER"] = f"'(^|\\.)({test})\\Z'"
    p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=900)
    for line in p.stdout.splitlines():
        if (pat in line or "Error" in line or "FAIL" in line or "PASS" in line or "assert" in line
                or "TESTS=" in line):
            print(line[:400])


if __name__ == "__main__":
    main()
