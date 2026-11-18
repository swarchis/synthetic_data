#!/usr/bin/env python3
"""nov15 step 5 helper: run one model suite on the golden design and print each failing test's full traceback.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 experiments/nov15/audit_golden.py <run_dir> <task_id> [--only test_name ...] [--design path.v]

<task_id> is the suite id in answers.jsonl (for example gen_r2_fable#3). The design is
designs_nov15/<seed>/<top>.v unless --design is given (to try a suite against a spec-fixed copy).
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from testgen import MAKEFILE, SEED  # noqa: E402

run_dir, tid = Path(sys.argv[1]), sys.argv[2]
only = sys.argv[sys.argv.index("--only") + 1:] if "--only" in sys.argv else []
seed = tid.split("#")[0]
top = json.loads((ROOT / "designs_nov15" / seed / "meta.json").read_text())["top"]
design = Path(sys.argv[sys.argv.index("--design") + 1]) if "--design" in sys.argv else \
    ROOT / "designs_nov15" / seed / f"{top}.v"
code = next(json.loads(l)["code"] for l in (run_dir / "answers.jsonl").read_text().splitlines()
            if l.strip() and json.loads(l)["task_id"] == tid)

work = Path(tempfile.mkdtemp(prefix="audit_"))
try:
    (work / "Makefile").write_text(MAKEFILE.format(top=top))
    (work / "design.v").write_text(design.read_text())
    (work / "test_dut.py").write_text(code)
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "VIRTUAL_ENV", "PYTHONHOME") if k in os.environ}
    env.update(PWD=str(work), COCOTB_RANDOM_SEED=SEED, RANDOM_SEED=SEED, PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run(["make"], cwd=work, env=env, capture_output=True, text=True, timeout=900)
    res = work / "results.xml"
    if not res.exists():
        print("NO RESULTS (compile error?)\n" + (p.stdout + p.stderr)[-4000:])
        sys.exit(1)
    for case in ET.parse(res).iter("testcase"):
        bad = case.find("failure") if case.find("failure") is not None else case.find("error")
        if only and case.get("name") not in only:
            continue
        print(f"{case.get('name')}: {'FAIL' if bad is not None else 'pass'}")
        if bad is not None:
            print("   " + (bad.get("message") or "")[:600])
            print("   " + (bad.text or "").strip().replace("\n", "\n   ")[-3000:])
finally:
    shutil.rmtree(work, ignore_errors=True)
