#!/usr/bin/env python3
"""Public files of a timing task: what the agent's workspace holds (TASK.md, spec.md, the given RTL, flow/).

make_timing_tasks.py emit writes a first version; calibrate.py target calls publish() once the task has its
target, which writes the final public files:

  TASK.md            the task, with the target in MHz (the margin and the seeds stay hidden)
  spec.md            the design spec plus an "Implementation target" section (device, clock, latency budget)
  <file>.v           the given RTL; generator file names in comments (gen_r4_opus.v) become the real name, and
                     gen_r3_fable's embedded self-check model is removed (strip_self_check)
  flow/run_flow.sh   the grader's synthesis and place-and-route commands on public seeds
  flow/path_report.py  copy of flow_report.py: counts, Fmax per seed, the slowest seed's path in RTL terms
  flow/smoke_test.sh, flow/smoke_tb.py   public smoke test: the RTL against the given file (first commit)

    python3 suites/timing/public_files.py <task dir> [<task dir> ...]    re-publish (target from task.json)
"""

import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

INTERNAL_NAME = re.compile(r"\bgen_r\d+_(?:opus|fable)\.v\b")
# gen_r3_fable's golden embeds a second, compact model of the timer (gen_timer_ref*) and X-masks its outputs
# against it, a generator self-check no designer ships. It restates the golden form of any logic a break
# changes, so the given file must not carry it. Yosys removes it (only $scopeinfo cells remain), so the netlist
# keeps its logic; the task is calibrated on the stripped file.
SELF_CHECK = ("    wire [31:0] x_prdata; wire [3:0] x_pwm; wire x_irq; gen_timer_ref u_ref (.PCLK (PCLK), .PRESETn (PRESETn), "
              ".PSEL (PSEL), .PENABLE (PENABLE), .PWRITE (PWRITE), .PADDR (PADDR), .PWDATA (PWDATA), .cap_i (cap_i), "
              ".PRDATA (x_prdata), .pwm_o (x_pwm), .IRQ (x_irq));\n"
              "    assign PRDATA = rdata_r ^ ((rdata_r ^ x_prdata) & 32'hxxxxxxxx);\n"
              "    assign PREADY = 1'b1;\n"
              "    assign pwm_o  = pwm ^ ((pwm ^ x_pwm) & 4'hx);\n"
              "    assign IRQ    = irq ^ ((irq ^ x_irq) & 1'bx);\n")
PLAIN = ("    assign PRDATA = rdata_r;\n"
         "    assign PREADY = 1'b1;\n"
         "    assign pwm_o  = pwm;\n"
         "    assign IRQ    = irq;\n")


def strip_self_check(text):
    """The given file without gen_r3_fable's embedded self-check model (unchanged for other designs)."""
    if "gen_timer_ref u_ref" not in text:
        return text
    if text.count(SELF_CHECK) != 1:
        raise ValueError("embedded self-check model found but not in its known form: edit strip_self_check")
    text = text.replace(SELF_CHECK, PLAIN)
    cut = re.search(r"^module gen_timer_refin\b", text, re.M)
    tail = text[cut.start():]
    if set(re.findall(r"^module (\w+)", tail, re.M)) != {"gen_timer_refin", "gen_timer_refch", "gen_timer_ref"}:
        raise ValueError("unexpected modules after the self-check model: edit strip_self_check")
    return text[:cut.start()]
TARGET_HEADING = "## Implementation target"


def task_md(file, target_mhz, waits=0):
    wait_rule = ("PREADY must stay 1 (no wait states)." if not waits else
                 f"You may add up to {waits} PREADY wait states per APB access. An access completes in the cycle "
                 "with PSEL = PENABLE = PREADY = 1; writes and read side effects take effect on the edge that ends "
                 "that cycle; read data must equal the register's value in that cycle; every address and "
                 "direction must always wait the same number of cycles; PREADY must never be X during an access.")
    return f"""# Timing closure: {file}

`{file}` implements the APB peripheral specified in `spec.md`. Under the flow below it misses its clock
target: PCLK must reach **{target_mhz:.2f} MHz** on an iCE40 HX8K (ct256 package). Change the RTL so that the
design meets the target, while keeping its behavior identical to the specification, cycle for cycle, on
every port.

## The flow

Yosys `synth_ice40` of your RTL inside a fixed IO ring that registers every input and output on PCLK
(`flow/io_wrap.v`), then nextpnr-ice40 for iCE40 HX8K in the ct256 package with the fixed pin file
`flow/io_wrap.pcf`, the clock constraint in `flow/clocks.py`, the HeAP placer and router1.
`flow/run_flow.sh [seeds]` runs exactly this on `{file}` (default seeds 1,2,3) and prints the LUT4,
flip-flop and carry counts, the Fmax of each seed, and the critical path of the slowest seed: its start and end
flops and the RTL lines it passes through (signal names only where synthesis keeps them). `flow/clocks.py` constrains PCLK to 100 MHz for every task: that only steers the tools, so their
reports say FAIL against 100 MHz even when the target above is met. Fmax varies with the placement seed; the
grader uses its own hidden seeds. `flow/smoke_test.sh [seed] [cycles]` simulates `{file}` against the given
file (as in the workspace's first commit) under random APB transfers and compares every output on every
cycle; passing it is necessary but not sufficient for the hidden behavior check. Its random APB traffic rarely
reaches logic behind unlock keys, enable bits, long operations or rarely used modes, so check those paths
against spec.md yourself.

## What is graded

- Only `{file}` is read. Keep the top module's name, ports, widths and parameters.
- Behavior: a hidden differential test against the reference design, on the RTL and on the gate-level
  netlist. {wait_rule} It compiles with Icarus Verilog in SystemVerilog mode (-g2012), so do not
  use SystemVerilog keywords (bit, logic, int, byte, break, continue, do, final, ...) as names.
- Timing: over the grader's hidden seeds, the median Fmax must reach {target_mhz:.2f} MHz and the slowest
  seed must stay within a hidden margin of it.
- One clock: every flop on PCLK's rising edge; no PLL, global buffer, oscillator, generated, gated or
  divided clock, no negative-edge flop, PCLK never used as data.
- Nothing from this list that the given file does not already use: system tasks and functions other than
  $signed, $unsigned, $clog2 and $bits; compiler directives (`define, `ifdef, `include, ...); comments (or
  comment lines) that start with a tool keyword (synthesis, synopsys, pragma, translate_off, translate_on,
  full_case, parallel_case, verilator, lint_off, lint_on, coverage, cadence, ambit, syn_*, xilinx, altera,
  yosys; any case); attributes (* ... *); initial, force, release,
  deassign, defparam, specify, primitive, fork, wait and # delays; initializers on reg declarations
  (reg x = ...); hierarchical references (a.b); escaped identifiers; iCE40 primitives (SB_*, ICESTORM_*);
  assignments to input ports; non-ASCII text; lines over 2000 characters.
- No combinational loops. The LUT4 count must be at least 80% of the reference implementation's.
"""


def spec_target(target_mhz, waits=0):
    return (f"{TARGET_HEADING}\n\n"
            "- Device: iCE40 HX8K, ct256 package, under the flow in `flow/` (Yosys synth_ice40, nextpnr-ice40).\n"
            f"- Clock: PCLK at {target_mhz:.2f} MHz or faster.\n"
            f"- APB latency budget: {waits} PREADY wait states" + (" (PREADY stays 1).\n" if not waits else ".\n"))


def run_flow_sh(file):
    return r"""#!/bin/bash
# The grader's flow on public seeds (default 1,2,3): ./flow/run_flow.sh [seeds]
# Like the grader, it reads only FILE.
set -euo pipefail
cd "$(dirname "$0")/.."
FILE=__FILE__
SEEDS=${1:-1,2,3}
OUT=flow/out; rm -rf "$OUT"; mkdir -p "$OUT/rtl"; cp "$FILE" "$OUT/rtl/"; cp flow/io_wrap.v flow/io_wrap.pcf flow/clocks.py "$OUT/"
cd "$OUT"
yosys -q -l synth.log -p "read_verilog -noautowire io_wrap.v $(ls rtl/*.v | tr '\n' ' '); hierarchy -check -top io_wrap; synth_ice40 -top io_wrap -json g.json; tee -q -o stat.json stat -json"
for S in ${SEEDS//,/ }; do
  nextpnr-ice40 --hx8k --package ct256 --json g.json --pcf io_wrap.pcf --pre-pack clocks.py --seed "$S" \
    --placer heap --router router1 --timing-allow-fail --report "r_$S.json" -q -l "pnr_$S.log" || true
done
python3 ../path_report.py "$SEEDS"
""".replace("__FILE__", file)




def smoke_test_sh(file):
    return r"""#!/bin/bash
# Public smoke test: your RTL against the given file (as in this workspace's first commit), every output
# compared on every cycle, under random APB transfers and random activity on the other inputs.
#   ./flow/smoke_test.sh [seed] [cycles]        (default seed 1, 20000 cycles)
# Passing is necessary, not sufficient: the grader's hidden behavior check is longer, uses other stimulus and
# directed scenarios, and also runs on the gate-level netlist.
set -euo pipefail
cd "$(dirname "$0")/.."
FILE=__FILE__
SEED=${1:-1}; CYCLES=${2:-20000}
OUT=flow/smoke_out; rm -rf "$OUT"; mkdir -p "$OUT"
python3 flow/smoke_tb.py --io flow/io_wrap.v --out "$OUT" --file "$FILE"
if ! iverilog -g2012 -o "$OUT/sim" "$OUT/tb.v" "$OUT/given.v" "$FILE" > "$OUT/compile.log" 2>&1; then
  cat "$OUT/compile.log"; echo "SMOKE FAIL: does not compile"; exit 1
fi
vvp -n "$OUT/sim" +seed="$SEED" +cycles="$CYCLES" > "$OUT/sim.log" 2>&1 || true
grep -E "SMOKE|rror" "$OUT/sim.log" | head -20
grep -q "SMOKE PASS" "$OUT/sim.log"
""".replace("__FILE__", file)


def publish(task_dir):
    """Public files of a task: final once hidden/task.json has its target (calibrate.py target); before that
    (make_timing_tasks.py emit) TASK.md only says the task is not calibrated and spec.md has no target section."""
    task_dir = Path(task_dir)
    pub = task_dir / "public"
    task = json.loads((task_dir / "hidden" / "task.json").read_text())
    file, target = task["files"][0], task["score"]["target_mhz"]
    waits = task.get("function", {}).get("max_waits", 0) or 0
    for p in (pub / file, pub / "spec.md"):
        s = p.read_text()
        s2 = INTERNAL_NAME.sub(file, s)
        if p.name == file:
            s2 = strip_self_check(s2)
        if p.name == "spec.md" and target is not None:
            s2 = s2.split("\n" + TARGET_HEADING)[0].rstrip("\n") + "\n\n" + spec_target(target, waits)
        if s2 != s:
            p.write_text(s2)
    (pub / "TASK.md").write_text(task_md(file, target, waits) if target is not None else
                                 f"# Timing closure: {file}\n\nNot calibrated yet: calibrate.py target writes this file.\n")
    (pub / "flow" / "run_flow.sh").write_text(run_flow_sh(file))
    (pub / "flow" / "run_flow.sh").chmod(0o755)
    shutil.copyfile(HERE / "flow_report.py", pub / "flow" / "path_report.py")
    (pub / "flow" / "smoke_test.sh").write_text(smoke_test_sh(file))
    (pub / "flow" / "smoke_test.sh").chmod(0o755)
    shutil.copyfile(HERE / "smoke_tb.py", pub / "flow" / "smoke_tb.py")


if __name__ == "__main__":
    for d in sys.argv[1:]:
        publish(d)
        print("published", Path(d).name)
