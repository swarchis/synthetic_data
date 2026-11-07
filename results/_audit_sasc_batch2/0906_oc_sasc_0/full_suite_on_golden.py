"""Run the WHOLE model suite (oc_sasc#0, run 0906) on golden, unpatched and with patches.json applied.
Run only in the rtl-env container with --network none (model-written code):
    cd /Users/swarchisk./Downloads/rtl-env && docker run --rm --network none -v "$(pwd)":/work -w /work rtl-env \
        python3 results/_audit_sasc_batch2/0906_oc_sasc_0/full_suite_on_golden.py
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path("/work")
sys.path.insert(0, str(ROOT / "scripts"))
from sim import run_once  # noqa: E402
from testgen import MAKEFILE, SEED  # noqa: E402

HERE = ROOT / "results/_audit_sasc_batch2/0906_oc_sasc_0"
code = (HERE / "suite_original.py").read_text()
pairs = json.loads((HERE / "patches.json").read_text())["oc_sasc#0|external_receive_fifo_and_framing"]
patched = code
for old, new in pairs:
    assert patched.count(old) == 1
    patched = patched.replace(old, new)
for name, src in (("unpatched", code), ("patched", patched)):
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top="sasc_sys"))
    (work / "design.v").write_text((ROOT / "tasks/t_02de34460d/golden.v").read_text())
    (work / "test_dut.py").write_text(src)
    r = run_once(work, [], {"COCOTB_RANDOM_SEED": SEED, "RANDOM_SEED": SEED}, 300,
                 base_env={k: os.environ[k] for k in ("PATH", "HOME") if k in os.environ})
    print(f"{name:9} status={r['status']} passed={r['passed']} failed={r['failed']}")
