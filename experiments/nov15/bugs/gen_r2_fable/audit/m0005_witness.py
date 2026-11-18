import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10

CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18
TXDATA, RXDATA, STATUS, WMARK, AUXOP, POLLCFG = 0x1C, 0x20, 0x24, 0x28, 0x2C, 0x30
POLLIVL, POLLTMO, POLLSTAT, POLLTMR, ERRSTAT, RIS = 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48
IE, MIS, XCTRL, XSTAT = 0x4C, 0x50, 0x54, 0x58


async def start(dut):
    """Start the clock, drive inputs to idle, hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def apb_write(dut, addr, data):
    """One APB write (setup, then access); returns after the access cycle's rising edge."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def apb_read(dut, addr):
    """One APB read; returns PRDATA sampled in the access cycle (side effects happen at its end)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def wait_idle(dut, limit=20000):
    """Poll STATUS until BUSY = 0; returns the number of polls."""
    for n in range(limit):
        if (await apb_read(dut, STATUS)) & 1 == 0:
            return n
    assert False, "operation did not finish"


async def wait_status(dut, pred, limit=20000):
    for _ in range(limit):
        s = await apb_read(dut, STATUS)
        if pred(s):
            return s
    assert False, "status condition not reached"


@cocotb.test()
async def miso_two_flop_latency(dut):
    await start(dut)                          # miso_i = 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = STATUS                  # PRDATA shows STATUS without a transfer
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    assert (int(dut.PRDATA.value) >> 6) & 1 == 1
    dut.miso_i.value = 0
    await RisingEdge(dut.PCLK)                # edge A: first flop takes 0
    await FallingEdge(dut.PCLK)
    assert (int(dut.PRDATA.value) >> 6) & 1 == 1, "STATUS.MISO must still be 1 one edge after miso_i fell"
    await RisingEdge(dut.PCLK)                # edge B: second flop takes 0
    await FallingEdge(dut.PCLK)
    assert (int(dut.PRDATA.value) >> 6) & 1 == 0, "STATUS.MISO must be 0 two edges after miso_i fell"
    dut.miso_i.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    assert (int(dut.PRDATA.value) >> 6) & 1 == 0
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    assert (int(dut.PRDATA.value) >> 6) & 1 == 1
