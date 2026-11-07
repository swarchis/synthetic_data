"""Run rtl_probe_test.py on the task's golden RTL and print the PROBE lines (challenger code).

    docker run --rm --network none -v "$(pwd)/scripts":/work/scripts:ro -v "$(pwd)/tasks":/work/tasks:ro \
        -v "$(pwd)/results":/work/results:ro -w /work rtl-env \
        python3 results/_audit_sasc_prose/challenge_luna_oc_sasc_6/rtl_probe_driver.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "scripts")
from testgen import MAKEFILE  # noqa: E402

here = Path(__file__).parent
work = Path(tempfile.mkdtemp(prefix="probe_"))
(work / "Makefile").write_text(MAKEFILE.format(top="sasc_sys"))
(work / "design.v").write_text(Path("tasks/t_02de34460d/golden.v").read_text())
(work / "test_dut.py").write_text((here / "rtl_probe_test.py").read_text())
env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL", "VIRTUAL_ENV", "PYTHONHOME") if k in os.environ}
env.update(PWD=str(work), PYTHONDONTWRITEBYTECODE="1", COCOTB_RANDOM_SEED="12345")
p = subprocess.run(["make", f"VERILOG_SOURCES={work / 'design.v'}"], cwd=work, env=env,
                   capture_output=True, text=True, timeout=300)
out = p.stdout + p.stderr
lines = [l for l in out.splitlines() if "PROBE" in l or "Error" in l or "FAIL" in l or "PASS" in l]
print("\n".join(l[l.find("PROBE"):] if "PROBE" in l else l for l in lines))
if not lines:
    print(out[-4000:])
