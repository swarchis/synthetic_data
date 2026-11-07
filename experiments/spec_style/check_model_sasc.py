"""Run an independently written cycle model of oc_sasc against the golden RTL.

MODEL_FILE names a Python file that defines class Model with areset(), edge(rst, inputs) and outputs() (see
experiments/spec_style/README.md). The stimulus is exactly that of scripts/spec_checks/test_oc_sasc_spec.py (same
generator and seed); the verified reference model there runs alongside only to pace the serial input at the
current bit period. Compared every cycle: txd_o, rts_o, full_o, empty_o, dout_o (an output the model under test
reports as None is not compared).

    docker run --rm --network none -e MODEL_FILE=/work/<path> -v "$(pwd)":/work \
        -w /work/experiments/spec_style rtl-env make -f Makefile.check_sasc
"""
import importlib.util
import os
import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "spec_checks"))
import test_oc_sasc_spec as ref          # noqa: E402  (pacing only)

_spec = importlib.util.spec_from_file_location("user_model", os.environ["MODEL_FILE"])
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

Stim = ref.Stim


@cocotb.test()
async def model_vs_rtl(dut):
    rng = random.Random(int(os.environ.get("SPEC_SEED", "77")))
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    pace, m, st = ref.Model(), _mod.Model(), Stim(rng)
    names = ["div0", "div1", "loop", "rxd_i", "cts_i", "din_i", "we_i", "re_i"]
    stats = {"compared": 0, "mism": 0, "resets": 0, "by_output": {}}
    last_ce, period = 0, 40
    reset_left = 8
    i = st.step(period)
    for k in names: getattr(dut, k).value = i[k]
    dut.rst.value = 0; m.areset(); pace.areset()
    await FallingEdge(dut.clk)
    ncyc = int(os.environ.get("SPEC_CYCLES", "200000"))
    first = []
    for cyc in range(ncyc):
        if reset_left == 0 and rng.random() < 0.0002:
            reset_left = rng.choice([1, 2, 3, 8]); stats["resets"] += 1
        rst = 0 if reset_left > 0 else 1
        if reset_left: reset_left -= 1
        i = st.step(period)
        for k in names: getattr(dut, k).value = i[k]
        dut.rst.value = rst
        if not rst: m.areset(); pace.areset()
        await Timer(1, "ns")
        if cyc > 16:
            outs = m.outputs()
            for name in ("txd_o", "rts_o", "full_o", "empty_o", "dout_o"):
                want = outs.get(name)
                if want is None: continue
                got = getattr(dut, name).value
                got = int(got) if got.is_resolvable else None
                stats["compared"] += 1
                if got != want:
                    stats["mism"] += 1
                    stats["by_output"][name] = stats["by_output"].get(name, 0) + 1
                    if len(first) < 15:
                        first.append(f"cycle {cyc}: {name} rtl={got} model={want} div={i['div0']},{i['div1']} "
                                     f"loop={i['loop']} cts={i['cts_i']} rst={rst}")
        await RisingEdge(dut.clk)
        if pace.sio_ce:
            period = max(4, cyc - last_ce); last_ce = cyc
        pace.edge(rst, dict(i))
        m.edge(rst, dict(i))
        await FallingEdge(dut.clk)
    for line in first: dut._log.error(line)
    dut._log.info(f"RESULT {stats}")
    assert stats["mism"] == 0
