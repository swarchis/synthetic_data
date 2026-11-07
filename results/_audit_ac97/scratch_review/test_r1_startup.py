"""Mimic diff_test.py startup exactly: inputs written at each clk_i falling edge, rst_i first then bit_clk_pad_i
(InputGen 'clock' with half=1 toggles every cycle starting with a rise at cycle 0); reset cycles 0-3."""
import json
import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge

sys.path.insert(0, "/work/scripts")
from drivers import InputGen


def val(s):
    v = s.value
    return int(v) if v.is_resolvable else None


@cocotb.test()
async def startup(dut):
    cfg = json.loads(Path("/work/designs/oc_ac97/diff.json").read_text())
    g = InputGen(cfg["rules"]["bit_clk_pad_i"], 1, random.Random(1))
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    for n in ["wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i", "wb_sel_i", "dma_ack_i", "bit_clk_pad_i",
              "sdata_pad_i"]:
        getattr(dut, n).value = 0
    await FallingEdge(dut.clk_i)
    rises = 0
    prev = 0
    for cyc in range(14):
        rst = 0 if cyc < 4 else 1
        dut.rst_i.value = rst
        b = g.update()
        dut.bit_clk_pad_i.value = b
        rose = b == 1 and prev == 0
        prev = b
        await RisingEdge(dut.clk_i)
        if rst and rose:
            rises += 1
        dut._log.info(f"cycle {cyc}: rst_i={rst} bit_clk={b} {'RISE' if rose else '    '} -> frame counter={val(dut.u2.cnt)} "
                      f"sync_pad_o={val(dut.sync_pad_o)} (rising bclk edges with rst_i=1 so far: {rises})")
        await FallingEdge(dut.clk_i)
