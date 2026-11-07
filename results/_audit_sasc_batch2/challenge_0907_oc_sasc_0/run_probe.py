"""Diagnostic runner for the challenge of the oc_sasc#0 audit. Run in the rtl-env container, --network none.

    python3 results/_audit_sasc_batch2/challenge_0907_oc_sasc_0/run_probe.py <design: golden|buggy> <patches.json> [more.json ...]

Applies the patches (key "oc_sasc#0|exercise_controller", each old text must be unique) to the model's
suite in answers.jsonl, runs exercise_controller alone on the task's golden.v or buggy.v with the grader's
seed, and prints status, the first error, and log lines tagged PRE/POST/XLOG/RSTLOG/NCHK.
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from sim import run_once  # noqa: E402
from testgen import MAKEFILE, SEED, _ports  # noqa: E402

RUN = ROOT / "results" / "testgen_openai-gpt-6.1-terra_20261107-0907"
KEY = "oc_sasc#0|exercise_controller"


def main():
    which = sys.argv[1]
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()}["oc_sasc#0"]
    code = ans["code"]
    for f in sys.argv[2:]:
        for old, new in json.loads(Path(f).read_text()).get(KEY, []):
            assert code.count(old) == 1, f"{f}: patch text found {code.count(old)} times: {old[:80]!r}"
            code = code.replace(old, new)
    task = ROOT / "tasks" / ans["prompt_task"]
    top, _, _ = _ports(task)
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text((task / f"{which}.v").read_text())
    (work / "test_dut.py").write_text(code)
    env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED,
           "COCOTB_TEST_FILTER": "'(^|\\.)(exercise_controller)\\Z'"}
    r = run_once(work, [], env, 300, base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
    print("DESIGN", which, "PATCHES", sys.argv[2:])
    print("STATUS", r["status"])
    m = re.search(r"(AssertionError[^\n]*|\w+Error: [^\n]*)", r["log"])
    print("FIRST_ERROR", m.group(1)[:300] if m else "")
    for line in r["log"].splitlines():
        if re.search(r"\b(PRE|POST|XLOG|RSTLOG|NCHK)\b", line):
            print("   ", line.strip()[:600])


if __name__ == "__main__":
    main()
