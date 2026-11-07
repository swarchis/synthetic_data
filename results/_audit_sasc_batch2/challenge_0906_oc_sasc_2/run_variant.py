"""Run one test of the model's UNPATCHED oc_sasc#2 suite on golden and on a variant of golden in which
the FIFO "wrapped" flag (gb) is reset asynchronously like the pointers (the model's reading: "The
pointers and wrapped flags reset asynchronously", suite line 107). Everything else is unchanged.
Same harness as scripts/patch_rerun.py. Model-written code: run only in the no-network container:

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_batch2/challenge_0906_oc_sasc_2/run_variant.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from sim import run_once                    # noqa: E402
from testgen import MAKEFILE, SEED, _ports  # noqa: E402

RUN = ROOT / "results" / "testgen_openai-gpt-6.1-terra_20261107-0906"
TEST = "fifo_pointer_and_reset_test"
answer = [json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()
          if json.loads(l)["task_id"] == "oc_sasc#2"][0]
task = ROOT / "tasks" / answer["prompt_task"]
golden = (task / "golden.v").read_text()

OLD = "always @(posedge clk)\n\tif(!rst)\t\t\tgb <= 1'b0;"
NEW = "always @(posedge clk or negedge rst)\n\tif(!rst)\t\t\tgb <= 1'b0;"
assert golden.count(OLD) == 1, golden.count(OLD)
variants = {"golden": golden, "gb_async_reset": golden.replace(OLD, NEW)}

top, _, _ = _ports(task)
for name, design in variants.items():
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text(design)
    (work / "test_dut.py").write_text(answer["code"])          # unpatched model code
    env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED, "COCOTB_TEST_FILTER": f"'(^|\\.)({TEST})\\Z'"}
    r = run_once(work, [], env, 120, base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
    print(f"{name:16} {TEST}: {r['status']}")
    if r["status"] != "pass":
        i = r["log"].find("Error")
        print("    ", r["log"][max(0, i - 200):i + 200].replace("\n", "\n     "))
