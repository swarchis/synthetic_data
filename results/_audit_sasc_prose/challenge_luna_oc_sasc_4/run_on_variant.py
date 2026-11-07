"""Run one model-written test, unmodified (or with patches), on a design file of my choosing.

Mirrors scripts/patch_rerun.py rerun(), but the design is given on the command line instead of the
task's golden.v, so a suite can be run on an RTL variant that implements an alternative reading of the
prose spec. Model-written code: run ONLY in the no-network container, e.g.

  docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env python3 \
      results/_audit_sasc_prose/challenge_luna_oc_sasc_4/run_on_variant.py \
      results/testgen_openai-gpt-6-luna_20261107-0815 'oc_sasc#4' serial_fifo_and_baud_checks <design.v> [patches.json]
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


def main():
    run, uid, test, design = Path(sys.argv[1]), sys.argv[2], sys.argv[3], Path(sys.argv[4])
    pairs = []
    if len(sys.argv) > 5:
        pairs = json.loads(Path(sys.argv[5]).read_text()).get(f"{uid}|{test}", [])
    answers = {json.loads(l)["task_id"]: json.loads(l) for l in (run / "answers.jsonl").read_text().splitlines()}
    answer = answers[uid]
    code = answer["code"]
    for old, new in pairs:
        assert code.count(old) == 1, old
        code = code.replace(old, new)
    task = ROOT / "tasks" / answer["prompt_task"]
    top, _, _ = _ports(task)
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text(design.read_text())
    (work / "test_dut.py").write_text(code)
    env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "COCOTB_TEST_FILTER": f"'(^|\\.)({test})\\Z'"}
    r = run_once(work, [], env, 120, base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
    print(f"{r['status']:5} {uid} {test} on {design.name} ({len(pairs)} patch(es))")
    if r["status"] != "pass":
        i = r["log"].find("Error")
        print("      ", r["log"][max(0, i - 400):i + 400].replace("\n", "\n       "))


if __name__ == "__main__":
    main()
