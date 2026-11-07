"""Build a golden-vs-variant differential bench that runs the checker's own loop (scripts/diff_test.py,
scripts/drivers.py) with one forced reset at the falling edge inside the ACK cycle of a chosen write.

Variant ("design.v", instance u_dut): ac97_rf chooses the write target from the ACCEPT-cycle address
(wadr = adr registered one edge earlier) instead of the address present at the write edge. This is the
"transfer's own address" reading. Reads (rf_dout mux, INTS clear) are untouched.
Golden ("ref.v", instance u_ref): the unmodified RTL, modules renamed with diffcheck.rename_modules.
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path("/work")
sys.path.insert(0, str(ROOT / "scripts"))
from diffcheck import rename_modules, wrapper  # noqa: E402
from grade import interface  # noqa: E402

HERE = ROOT / "scratch_review/f4_refute"
OUT = HERE / "work"
OUT.mkdir(parents=True, exist_ok=True)
gold = (ROOT / "designs/oc_ac97/ac97_top.v").read_text()

alt = gold
pat = "rf_we & (adr[2:0]=="
assert alt.count(pat) == 8, alt.count(pat)
alt = alt.replace(pat, "rf_we & (wadr[2:0]==")
anchor = "reg\t\tresume_req;\n"
assert alt.count(anchor) == 1
alt = alt.replace(anchor, anchor + "reg\t[3:0]\twadr;\nalways @(posedge clk) wadr <= adr;\n")
(OUT / "design.v").write_text(alt)
(OUT / "ref.v").write_text(rename_modules(gold, "__ref"))
(OUT / "diff_top.v").write_text(wrapper(gold, "ac97_top", "__ref", ""))

cfg = json.loads((ROOT / "designs/oc_ac97/diff.json").read_text())
ports, _ = interface(gold)["ac97_top"]
cfg["inputs"] = [n for n, (d, _) in ports.items() if d == "input"]
cfg["outputs"] = [n for n, (d, _) in ports.items() if d == "output"]
cfg["inputs_rules"] = cfg.get("rules", {})
import os  # noqa: E402
if os.environ.get("F4_REAL") != "1":       # F4_REAL=1 keeps the hidden check's reset rate, cycles and runs
    cfg["reset"]["random_rate"] = 0.0      # only the forced reset (plus the power-up reset)
    cfg["cycles"] = 9000
    cfg["runs"] = 1
(OUT / "diff_run.json").write_text(json.dumps(cfg))
shutil.copy(ROOT / "scripts/drivers.py", OUT / "drivers.py")
shutil.copy(HERE / "f4_hook.py", OUT / "f4_hook.py")

src = (ROOT / "scripts/diff_test.py").read_text()


def sub(old, new):
    global src
    assert src.count(old) == 1, old
    src = src.replace(old, new)


sub("from drivers import AhbLiteDriver, ApbDriver, InputGen, WishboneDriver, make_rng\n",
    "from drivers import AhbLiteDriver, ApbDriver, InputGen, WishboneDriver, make_rng\nimport f4_hook\n")
sub("    started = False          # compare only after the first reset has taken effect\n",
    "    F4 = f4_hook.Hook(dut, OUTPUTS)\n    started = False          # compare only after the first reset has taken effect\n")
sub("            if reset_left == 0 and started and rng.random() < RESET.get(\"random_rate\", 0.0):\n"
    "                reset_left = rng.randrange(1, 3)\n",
    "            if reset_left == 0 and started and F4.want(apb, cycle):\n"
    "                reset_left = F4.rlen\n"
    "            elif reset_left == 0 and started and rng.random() < RESET.get(\"random_rate\", 0.0):\n"
    "                reset_left = rng.randrange(1, 3)\n")
sub("                if apb:\n                    apb.reset()\n",
    "                if apb and not F4.skip_driver_reset(cycle):\n                    apb.reset()\n"
    "            if apb:\n                F4.deferred_reset(apb, cycle)\n")
sub("            compare_now(dut, cycle, env, run, history)\n",
    "            F4.compare(cycle, env)\n")
sub("            await FallingEdge(getattr(dut, CLOCK[\"name\"]))\n\n\ndef _make(run):",
    "            await FallingEdge(getattr(dut, CLOCK[\"name\"]))\n    F4.report()\n\n\ndef _make(run):")
(OUT / "diff_test.py").write_text(src)

(OUT / "Makefile").write_text("""SIM ?= icarus
TOPLEVEL_LANG = verilog
VERILOG_SOURCES = $(PWD)/design.v $(PWD)/ref.v $(PWD)/diff_top.v
COCOTB_TOPLEVEL = diff_top
COCOTB_TEST_MODULES = diff_test
include $(shell cocotb-config --makefiles)/Makefile.sim
""")
print("built", OUT)
