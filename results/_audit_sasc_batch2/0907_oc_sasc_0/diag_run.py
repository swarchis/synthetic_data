"""Diagnostic runner for the oc_sasc#0 audit (run in the rtl-env container, --network none).

    python3 results/_audit_sasc_batch2/0907_oc_sasc_0/diag_run.py <patches.json> [diag_patches.json] [design.v]

Applies the audit patches (key "oc_sasc#0|exercise_controller"), then optional diagnostic-only
patches (same format, never part of the audit result), runs the test alone on the design
(default: the task's golden.v) with the grader's seed, and prints status plus the log tail.
"""
import json
import os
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
    ans = {json.loads(l)["task_id"]: json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()}["oc_sasc#0"]
    code = ans["code"]
    pairs = json.loads(Path(sys.argv[1]).read_text()).get(KEY, [])
    if len(sys.argv) > 2 and sys.argv[2] != "-":
        pairs = pairs + json.loads(Path(sys.argv[2]).read_text()).get(KEY, [])
    for old, new in pairs:
        assert code.count(old) == 1, f"patch text found {code.count(old)} times: {old[:80]!r}"
        code = code.replace(old, new)
    task = ROOT / "tasks" / ans["prompt_task"]
    design = Path(sys.argv[3]) if len(sys.argv) > 3 else task / "golden.v"
    top, _, _ = _ports(task)
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text(design.read_text())
    (work / "test_dut.py").write_text(code)
    env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED,
           "COCOTB_TEST_FILTER": "'(^|\\.)(exercise_controller)\\Z'"}
    r = run_once(work, [], env, 300, base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
    print("STATUS", r["status"])
    print(r["log"][-3000:])


if __name__ == "__main__":
    main()
