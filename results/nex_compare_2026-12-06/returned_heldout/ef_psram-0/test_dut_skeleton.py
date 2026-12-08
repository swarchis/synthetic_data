import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10


async def start(dut):
    """Start the clock, drive inputs to idle (0; a UART rx line to 1), hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.HCLK, CLK_NS, "ns").start())
    dut.HSEL.value = 0
    dut.HADDR.value = 0
    dut.HWDATA.value = 0
    dut.HTRANS.value = 0
    dut.HSIZE.value = 0
    dut.HWRITE.value = 0
    dut.HREADY.value = 0
    dut.din.value = 0
    dut.HRESETn.value = 0
    await ClockCycles(dut.HCLK, 2)
    await FallingEdge(dut.HCLK)
    dut.HRESETn.value = 1


@cocotb.test()
async def smoke(dut):
    """Replace or extend: check behavior from the specification."""
    await start(dut)
    await ClockCycles(dut.HCLK, 5)
