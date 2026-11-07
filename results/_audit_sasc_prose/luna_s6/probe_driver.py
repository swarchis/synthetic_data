"""Run probe_test.py on the golden RTL of the task (auditor code).

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/luna_s6/probe_driver.py
"""
import sys
from pathlib import Path

sys.path.insert(0, "scripts")
from testgen import run_test  # noqa: E402

here = Path(__file__).parent
r = run_test(Path("tasks/t_02de34460d/golden.v").read_text(), (here / "probe_test.py").read_text(), "sasc_sys")
print(r["status"], r["passed"], r["failed"])
print("\n".join(l for l in r["log"].splitlines() if "PROBE" in l or "Error" in l))
