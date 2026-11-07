"""Audit helper: run a (possibly patched) suite on golden in ONE simulation, like the grader does.

    docker run --rm --network none -v "$(pwd)":/work:ro -w /work rtl-env \
        python3 results/_audit_ac97_runs/terra_oc_ac97_6/run_suite.py <suite.py> [filter_regex|""] [patch key ...]

filter_regex: COCOTB_TEST_FILTER (default: all tests). Patches from patches.json entries named by key
are applied in order (each "old" must occur exactly once). Prints the full simulator log.
Optional env DESIGN=<path> to run another design file (default golden).
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/work/scripts")
from testgen import MAKEFILE, SEED

HERE = Path(__file__).resolve().parent
ROOT = Path("/work")


def main():
    code = Path(sys.argv[1]).read_text()
    filt = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
    keys = sys.argv[3:]
    if keys:
        patches = json.loads((Path(os.environ.get("PATCHES", str(HERE / "patches.json")))).read_text())
        for k in keys:
            for old, new in patches[k]:
                assert code.count(old) == 1, (k, old[:80], code.count(old))
                code = code.replace(old, new)
    work = Path(tempfile.mkdtemp())
    (work / "Makefile").write_text(MAKEFILE.format(top="ac97_top"))
    design = os.environ.get("DESIGN", str(ROOT / "designs/oc_ac97/ac97_top.v"))
    (work / "design.v").write_text(Path(design).read_text())
    (work / "test_dut.py").write_text(code)
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "LC_ALL") if k in os.environ}
    env.update(PWD=str(work), COCOTB_RANDOM_SEED=SEED, RANDOM_SEED=SEED, PYTHONDONTWRITEBYTECODE="1")
    if filt:
        env["COCOTB_TEST_FILTER"] = filt
    p = subprocess.run(["make", "VERILOG_SOURCES=" + str(work / "design.v")], cwd=work, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)
    print(p.stdout)


if __name__ == "__main__":
    main()
