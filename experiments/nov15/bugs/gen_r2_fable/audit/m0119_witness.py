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


async def driver(dut, rec, rng):
    """At every falling edge: record sck_o / cs_n_o (values after the preceding rising edge) and
    drive a new pseudo-random miso_i bit (the value before the next rising edge)."""
    while True:
        await FallingEdge(dut.PCLK)
        rec["sck"].append(int(dut.sck_o.value))
        rec["cs"].append(int(dut.cs_n_o.value))
        v = rng.randint(0, 1)
        dut.miso_i.value = v
        rec["miso"].append(v)


def expected(rec, n0, d, nbytes):
    """Per spec: midpoint at edge m (SCK rises), sample on edge m + D = second flop before that edge
    = miso_i before edge m + D - 2. rec index j: sck[j] is after edge j, miso[j] is before edge j + 1."""
    sck, cs, miso = rec["sck"], rec["cs"], rec["miso"]
    mids = [j for j in range(max(n0, 1), len(sck)) if sck[j] == 1 and sck[j - 1] == 0 and cs[j] == 0]
    data = mids[8:8 + 8 * nbytes]
    out = []
    for b in range(nbytes):
        v = 0
        for m in data[8 * b:8 * b + 8]:
            v = (v << 1) | miso[m + d - 3]
        out.append(v)
    return out


@cocotb.test()
async def miso_sample_delay(dut):
    await start(dut)
    rec = {"sck": [], "cs": [], "miso": []}
    cocotb.start_soon(driver(dut, rec, random.Random(7)))
    await apb_write(dut, CTRL, 1)
    for div in (0, 1):
        for d in (0, 1, 2, 3):
            await apb_write(dut, CLKDIV, (d << 8) | div)
            await apb_write(dut, CTRL, 0x21)           # EN, RX flush
            await apb_write(dut, LEN, 4)
            n0 = len(rec["sck"])
            await apb_write(dut, CMD, 0x03)            # opcode, then 4 receive bytes
            await wait_idle(dut)
            await ClockCycles(dut.PCLK, 6)
            got = [await apb_read(dut, RXDATA) for _ in range(4)]
            exp = expected(rec, n0, d, 4)
            assert got == exp, f"DIV={div} RXDLY={d}: got {[hex(x) for x in got]} expected {[hex(x) for x in exp]}"
