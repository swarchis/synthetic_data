"""Challenger helper for suite oc_ac97#1: run ac97_comprehensive on golden with text edits applied.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_ac97_astra/challenge_oc_ac97_1/run_edits.py <edits.json> [grep]

edits.json: [["old", "new"], ...] applied in order; each old text must occur exactly once.
Prints lines containing the grep pattern (default PRB), PASS/FAIL lines and the traceback tail.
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

RUN = ROOT / "results/testgen_openai-gpt-6-astra_20261107-0852"
UID = "oc_ac97#1"
TEST = "ac97_comprehensive"


def main():
    edits = json.loads(Path(sys.argv[1]).read_text())
    pat = sys.argv[2] if len(sys.argv) > 2 else "PRB"
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()}[UID]
    code = ans["code"]
    for old, new in edits:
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
               COCOTB_TEST_FILTER=f"'(^|\\.)({TEST})\\Z'")
    t0 = time.time()
    p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=1200)
    log = p.stdout
    for line in log.splitlines():
        if pat in line or "FAIL" in line or "PASS" in line:
            print(line[:400])
    i = log.find("Traceback")
    if i >= 0:
        print("---- traceback")
        print(log[i:i + 2500])
    print(f"---- wall time {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
