"""Same flow as scripts/diffcheck.diff_check (same diff_test.py/drivers.py, same rename and wrapper
functions), but with a fixed instance tag (_cov) and cov_test.py as the test module, so a monitor can
count S5 events. Usage (in the container): python3 cov_diffcheck.py <cand.v> <golden.v> <cfg_dir> <cov_out_prefix>"""
import json, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, "/work/scripts")
from diffcheck import rename_modules, wrapper, first_mismatch
from grade import interface
from sim import run_once

HERE = Path(__file__).parent
MAKEFILE = """SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = $(PWD)/design.v $(PWD)/ref.v $(PWD)/diff_top.v
COCOTB_TOPLEVEL = diff_top
COCOTB_TEST_MODULES = cov_test
include $(shell cocotb-config --makefiles)/Makefile.sim
"""
cand, gold = Path(sys.argv[1]).read_text(), Path(sys.argv[2]).read_text()
cfg_dir, cov_out = Path(sys.argv[3]), sys.argv[4]
cfg = json.loads((cfg_dir / "diff.json").read_text())
top = cfg["top"]
ports, _ = interface(gold)[top]
cfg["inputs"] = [n for n, (d, _) in ports.items() if d == "input"]
cfg["outputs"] = [n for n, (d, _) in ports.items() if d == "output"]
cfg["inputs_rules"] = cfg.get("rules", {})
work = Path(tempfile.mkdtemp(prefix="s5cov_"))
try:
    (work / "design.v").write_text(cand)
    (work / "ref.v").write_text(rename_modules(gold, "__ref_cov"))
    (work / "diff_top.v").write_text(wrapper(gold, top, "__ref_cov", "_cov"))
    (work / "diff_run.json").write_text(json.dumps(cfg))
    (work / "Makefile").write_text(MAKEFILE)
    for f in ("diff_test.py", "drivers.py"):
        shutil.copy(Path("/work/scripts") / f, work)
    shutil.copy(HERE / "cov_test.py", work)
    r = run_once(work, ["SIM_BUILD=sim_build_default"], {"RTL_PARAMS": "{}", "COMPILE_ARGS": "", "COV_OUT": cov_out},
                 max(900, cfg.get("timeout", 0)), sources=("design.v", "ref.v", "diff_top.v"))
    print(json.dumps({k: v for k, v in r.items() if k != "log"}))
    if r["status"] != "pass":
        print(first_mismatch(r["log"]) or r["log"][-1500:])
finally:
    shutil.rmtree(work, ignore_errors=True)
