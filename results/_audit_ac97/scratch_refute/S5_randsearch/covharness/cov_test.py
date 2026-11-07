"""Coverage wrapper around the unchanged diff_test.run_one: same stimulus and same output
comparison, plus a monitor that counts S5 events in the candidate (u_dut_cov) vs golden (u_ref_cov).
Sampled at ReadOnly after each clk_i falling edge, i.e. the values the next rising edge will see."""
import json
import os

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly

from diff_test import CFG, run_one


def v(sig):
    x = sig.value
    return int(x) if x.is_resolvable else None


async def monitor(dut, st):
    clk = dut.clk_i
    d, r = dut.u_dut_cov.u15, dut.u_ref_cov.u15
    prev_rst, infected, prev_crac_rd = None, False, None
    while True:
        await FallingEdge(clk)
        await ReadOnly()
        rst = v(dut.rst_i)
        m1, g1 = v(d.rdd1), v(r.rdd1)
        st["cycles"] += 1
        if rst == 0:
            if prev_rst == 1:
                st["resets"] += 1
                infected = False
                if prev_crac_rd == 1:
                    st["resets_during_read"] += 1
            if m1 == 1 and g1 == 0 and not infected:
                st["infected_resets"] += 1
                infected = True
        elif rst == 1:
            if prev_rst == 0:
                st["releases"] += 1
                if m1 == 1:
                    st["stale_rdd1_at_first_edge"] += 1
                    co = v(d.crac_out)
                    rd_set = v(d.crac_we_r) == 1 and co is not None and (co >> 31) & 1 == 1
                    if v(d.valid_pe) == 1 and not rd_set:
                        st["prop_attempts"] += 1
            elif prev_rst == 1 and m1 != g1:
                st["rdd1_persist"] += 1
            if v(r.crac_rd_done) == 1:
                st["rd_done"] += 1
            if v(r.rdd1) == 1:
                st["rdd1_high_cycles"] += 1
        prev_crac_rd = v(r.crac_rd)
        prev_rst = rst


def _make(run):
    async def test(dut):
        keys = ["cycles", "resets", "resets_during_read", "infected_resets", "releases",
                "stale_rdd1_at_first_edge", "prop_attempts", "rdd1_persist", "rd_done", "rdd1_high_cycles"]
        st = {k: 0 for k in keys}
        cocotb.start_soon(monitor(dut, st))
        try:
            await run_one(dut, run)
        finally:
            out = os.environ.get("COV_OUT")
            if out:
                with open(f"{out}_run{run}.json", "w") as f:
                    json.dump(st, f)
    test.__name__ = test.__qualname__ = f"cov_run_{run}"
    return cocotb.test()(test)


for _k in range(CFG.get("runs", 3)):
    globals()[f"cov_run_{_k}"] = _make(_k)
