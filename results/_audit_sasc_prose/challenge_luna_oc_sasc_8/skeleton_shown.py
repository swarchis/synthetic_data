import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10


async def start(dut):
    """Start the clock, drive inputs to idle (0; a UART rx line to 1), hold reset for 8 cycles, then release it."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.div0.value = 0
    dut.div1.value = 0
    dut.loop.value = 0
    dut.rxd_i.value = 1
    dut.cts_i.value = 0
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    dut.rst.value = 0
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.rst.value = 1


@cocotb.test()
async def smoke(dut):
    """Replace or extend: check behavior from the specification."""
    await start(dut)
    await ClockCycles(dut.clk, 5)
