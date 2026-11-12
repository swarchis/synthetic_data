import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10


async def start(dut):
    """Start the clock, drive inputs to idle (0; a UART rx line to 1), hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.wb_rst_i.value = 0
    dut.wb_adr_i.value = 0
    dut.wb_dat_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_stb_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.stretch_en.value = 0
    dut.ext_scl_low.value = 0
    dut.ext_sda_low.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1


@cocotb.test()
async def smoke(dut):
    """Replace or extend: check behavior from the specification."""
    await start(dut)
    await ClockCycles(dut.clk, 5)
