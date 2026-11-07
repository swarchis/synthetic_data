"""Run the model's UNPATCHED oc_sasc#0 suite (run 0906), all four tests in one simulation as in grading, on
golden and on two variants of golden that each encode an alternative reading of the prose stage-2 sentence
("On each edge the second counter is cleared if its own flag is high, and otherwise counts up by one when the
stage 1 done flag is high in that cycle"):
  gate_clear : the trailing "when the stage 1 done flag is high" also gates the clear
               (br_cnt cleared only on an edge where ps_clr AND br_clr are high)
  gate_all   : stage 2 (br_cnt and br_clr) only updates on edges where ps_clr is high
Nothing else changes. Same harness as scripts/patch_rerun.py. Optional argv[1] = period to substitute for the
suite's "period = 80" (default: unpatched).
Model-written code: run only in the no-network container:
    cd /Users/swarchisk./Downloads/rtl-env && docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 -B results/_audit_sasc_batch2/challenge_0906_oc_sasc_0/run_variants.py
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
answer = [json.loads(l) for l in (RUN / "answers.jsonl").read_text().splitlines()
          if json.loads(l)["task_id"] == "oc_sasc#0"][0]
task = ROOT / "tasks" / answer["prompt_task"]
golden = (task / "golden.v").read_text()
code = answer["code"]
if len(sys.argv) > 1:
    old = "    period = 80\n    b.rxd = 0"
    assert code.count(old) == 1
    code = code.replace(old, f"    period = {int(sys.argv[1])}\n    b.rxd = 0")

CNT_OLD = "\tif(br_clr)\tbr_cnt <= 8'h0;\n\telse\n\tif(ps_clr)\tbr_cnt <= br_cnt + 8'h1;"
CNT_NEW = "\tif(ps_clr & br_clr)\tbr_cnt <= 8'h0;\n\telse\n\tif(ps_clr)\tbr_cnt <= br_cnt + 8'h1;"
CLR_OLD = "\tbr_clr <= (br_cnt == div1);"
CLR_NEW = "\tif(ps_clr) br_clr <= (br_cnt == div1);"
assert golden.count(CNT_OLD) == 1 and golden.count(CLR_OLD) == 1
variants = {
    "golden": golden,
    "gate_clear": golden.replace(CNT_OLD, CNT_NEW),
    "gate_all": golden.replace(CNT_OLD, CNT_NEW).replace(CLR_OLD, CLR_NEW),
}

top, _, _ = _ports(task)
print(f"suite: oc_sasc#0 (0906), period = {sys.argv[1] if len(sys.argv) > 1 else '80 (unpatched)'}")
for name, design in variants.items():
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text(design)
    (work / "test_dut.py").write_text(code)
    env = {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED}
    r = run_once(work, [], env, 300, base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
    print(f"{name:11} status={r['status']:5} passed={r['passed']} failed={r['failed']}")
    log = r["log"]
    start = 0
    while True:
        i = log.find("AssertionError", start)
        if i < 0:
            break
        j = log.find("\n", log.find("\n", i) + 1)
        print("     ", log[i:j].replace("\n", " | ")[:200])
        start = i + 1
