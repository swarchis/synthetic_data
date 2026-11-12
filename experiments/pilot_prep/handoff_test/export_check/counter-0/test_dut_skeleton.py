import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10


async def start(dut):
    """Start the clock, drive inputs to idle (0; a UART rx line to 1), hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, 2)
    await FallingEdge(dut.clk)
    dut.rst.value = 0


@cocotb.test()
async def smoke(dut):
    """Replace or extend: check behavior from the specification."""
    await start(dut)
    await ClockCycles(dut.clk, 5)
