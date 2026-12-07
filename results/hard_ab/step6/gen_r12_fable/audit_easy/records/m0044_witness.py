import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

KEY = 0x000
RELOAD = 0x00C
EWARN = 0x014
COUNT = 0x01C
INTFLAG = 0x024


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.freeze_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def apb_write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def peek(dut, addr):
    """Combinational PRDATA peek with PSEL = 0 (no side effects)."""
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await ReadOnly()
    return int(dut.PRDATA.value)


@cocotb.test()
async def ewarn_point(dut):
    await start(dut)
    await apb_write(dut, KEY, 0x0C5A)
    await apb_write(dut, RELOAD, 20)
    await apb_write(dut, EWARN, 10)
    await ClockCycles(dut.PCLK, 10)       # let RELOAD apply (DIV = 3 by default)
    await apb_write(dut, KEY, 0xB007)     # START: next tick loads 20, EWARN applies
    found = False
    for _ in range(200):
        c = await peek(dut, COUNT)
        if c == 10:
            found = True
            break
        assert c > 10, f"counter skipped 10, CNT={c}"
    assert found, "counter never reached 10"
    # DIV = 3: CNT holds 10 for 4 cycles; this is the next cycle, still CNT = 10
    f = await peek(dut, INTFLAG)
    c = await peek(dut, COUNT)
    assert c == 10, f"CNT moved to {c} unexpectedly"
    assert f & 1, f"EWF not set once CNT reached EWT, INTFLAG={f:#x}"
