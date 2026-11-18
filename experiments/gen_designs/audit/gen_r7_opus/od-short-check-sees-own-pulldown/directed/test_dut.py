"""Directed: RESET with no device (ow_i = 1 always), FILT = 0. Log the edge-by-edge drive, filtered level and
STATUS around the release (tick G+H) and the short check (G+H+SI). Spec lines 224-242, 247, 333-336."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly

async def wr(dut, a, v):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1; dut.PENABLE.value = 0; dut.PWRITE.value = 1; dut.PADDR.value = a; dut.PWDATA.value = v
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0; dut.PADDR.value = 0x10

async def run(dut, od, div):
    await wr(dut, 0x08, div)
    await wr(dut, 0x0C, 0x4000)            # FILT = 0
    await wr(dut, 0x04, od | ((~od & 15) << 4))
    await wr(dut, 0x14, 0xFFF)
    # CMD write; its access edge is edge 0 below
    dut.PSEL.value = 1; dut.PENABLE.value = 0; dut.PWRITE.value = 1; dut.PADDR.value = 0; dut.PWDATA.value = 1
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0; dut.PADDR.value = 0x10
    rel = (10 + 280) if od else 480
    rows = []
    for e in range(1, 60000):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        st = int(dut.PRDATA.value)
        rows.append((e, int(dut.ow_oe.value), int(dut.ow_o.value), int(dut.u_inpath.line.value), st))
        if not (st & 1):
            break
        await FallingEdge(dut.PCLK)
    # print the window around the release
    pr = [r for r in rows if r[1] == 1 and r[2] == 0]
    last_pd = pr[-1][0]
    for r in rows:
        if last_pd - 1 <= r[0] <= last_pd + 8 or r is rows[-1]:
            dut._log.info("od=%d div=%#06x edge %4d  oe=%d o=%d STATUS=%#07x BUSY=%d SHORT=%d PRES=%d LINE=%d",
                          od, div, r[0], r[1], r[2], r[4], r[4] & 1, (r[4] >> 2) & 1, (r[4] >> 1) & 1, (r[4] >> 6) & 1)
    return rows[-1]

@cocotb.test()
async def short_check_fast_tick(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PRESETn.value = 0; dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0; dut.PWDATA.value = 0; dut.ow_i.value = 1
    for _ in range(3):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    res = {}
    for od, div in ((0, 0x0000), (1, 0x0000), (1, 0x0100), (1, 0x1863)):
        last = await run(dut, od, div)
        res[(od, div)] = (last[0], (last[4] >> 2) & 1, (last[4] >> 1) & 1)
        dut._log.info("RESULT od=%d div=%#06x end edge %d SHORT=%d", od, div, last[0], (last[4] >> 2) & 1)
    assert res[(0, 0)][1] == 0           # standard, tick = 1 cycle: SI = 8 ticks, no short
    assert res[(1, 0)][1] == 1           # overdrive, tick = 1 cycle: SI = 3 ticks < own-pulldown latency
    assert res[(1, 0)][0] == 294           # edge 1 = command start edge = tick 0, so edge 294 = tick 293 = G+H+SI
    assert res[(1, 0x100)][1] == 0       # overdrive, tick = 2 cycles: no short
    assert res[(1, 0x1863)][1] == 0      # reset divisors: no short
