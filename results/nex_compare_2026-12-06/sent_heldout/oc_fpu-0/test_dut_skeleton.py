import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10


async def start(dut):
    """Start the clock, drive inputs to idle (0; a UART rx line to 1), and wait one cycle."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    dut.rmode.value = 0
    dut.fpu_op.value = 0
    dut.opa.value = 0
    dut.opb.value = 0
    await FallingEdge(dut.clk)


@cocotb.test()
async def smoke(dut):
    """Replace or extend: check behavior from the specification."""
    await start(dut)
    await ClockCycles(dut.clk, 5)
