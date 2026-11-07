"""Replay the stimulus of oc_sasc#2 :: fifo_pointer_and_reset_test on the verified cycle model
(scripts/spec_checks/test_oc_sasc_spec.py, class Model) and print what the model predicts at every
assertion, original expectation vs model value. Pure Python, no simulator.

    python3 results/_audit_sasc_batch2/0906_oc_sasc_2/replay_model.py
"""
import sys
import types
from pathlib import Path
from random import Random

# stub cocotb so the spec-check module imports without a simulator
cb = types.ModuleType("cocotb"); cb.test = lambda *a, **k: (lambda f: f)
clk = types.ModuleType("cocotb.clock"); clk.Clock = object
trg = types.ModuleType("cocotb.triggers"); trg.FallingEdge = trg.RisingEdge = trg.Timer = object
sys.modules.update({"cocotb": cb, "cocotb.clock": clk, "cocotb.triggers": trg})
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "spec_checks"))
from test_oc_sasc_spec import Model  # noqa: E402

m = Model()
inp = {"div0": 3, "div1": 2, "loop": 0, "rxd_i": 1, "cts_i": 1, "din_i": 0, "we_i": 0, "re_i": 0}
rst = 0
bad = []


def set_rst(v):
    global rst
    rst = v
    if not v:
        m.areset()          # pointers and DPLL phase: asynchronous


def tick(n=1):
    for _ in range(n):
        if not rst:
            m.areset()
        m.edge(rst, dict(inp))


def check(line, name, want_orig, want_patched=None):
    got = m.outputs()[name]
    exp = want_orig if want_patched is None else want_patched
    tag = "" if got == want_orig else "   <-- original expectation differs"
    print(f"line {line:3} {name:8} model={got} original_expect={want_orig}"
          + ("" if want_patched is None else f" patched_expect={want_patched}") + tag)
    if got != exp:
        bad.append((line, name, got, exp))


# reset()
set_rst(0); tick(12); set_rst(1); tick(20)
check(28, "txd_o", 1); check(29, "full_o", 0); check(30, "empty_o", 1)

rng = Random(2107)
write_pointer = wrapped = 0
loop_fail = 0
for cycle in range(100):
    write = 1 if cycle < 12 else rng.randrange(2)
    inp["we_i"] = write; inp["din_i"] = rng.randrange(256)
    tick()
    if write:
        write_pointer = (write_pointer + 1) & 3
        if write_pointer == 0:
            wrapped = 1
    ef = int(write_pointer == 0 and wrapped == 1)
    o = m.outputs()
    if o["full_o"] != ef or o["txd_o"] != 1:
        loop_fail += 1
print(f"lines 103-104 loop: {loop_fail} mismatches over 100 cycles; model gb={m.T.gb} wp={m.T.wp} rp={m.T.rp}; test 'wrapped'={wrapped}")
inp["we_i"] = 0

set_rst(0)   # 1 ns later, before any rising edge
print(f"after async reset: TX wp={m.T.wp} rp={m.T.rp} gb={m.T.gb}")
check(110, "full_o", 0, wrapped)
check(111, "empty_o", 1)
tick(10); set_rst(1); tick(20)

lf = 0
for read_number in range(1, 13):
    inp["re_i"] = 1; tick(); inp["re_i"] = 0
    o = m.outputs()
    lf += o["empty_o"] != int(read_number % 4 == 0) or o["rts_o"] != 0
print(f"lines 119-120 loop: {lf} mismatches over 12 reads")

set_rst(0)
check(125, "empty_o", 1)
tick(10); set_rst(1); tick(10)
check(129, "empty_o", 1); check(130, "full_o", 0)
print("RESULT", "all patched expectations match the model" if not bad and not loop_fail and not lf else f"mismatches {bad}")
