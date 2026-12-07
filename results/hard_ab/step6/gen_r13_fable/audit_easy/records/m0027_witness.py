import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10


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


async def apb_read(dut, addr):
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


@cocotb.test()
async def ew_without_decrement(dut):
    """Watchdog stopped: no decrement, so no early-warning event even if CNT-1 == EWT_ACT."""
    await start(dut)
    await apb_write(dut, 0x000, 0x3C96)   # UNLOCK
    await apb_write(dut, 0x014, 0xFFE)    # EWT = 0xFFE; CNT stays 0xFFF while stopped
    await ClockCycles(dut.PCLK, 10)
    ew = await apb_read(dut, 0x014)
    assert (ew >> 16) & 0xFFF == 0xFFE, f"EWT_ACT not loaded: {ew:#x}"
    cnt = await apb_read(dut, 0x01C)
    assert cnt & 0xFFF == 0xFFF
    ist = await apb_read(dut, 0x028)
    assert ist & 1 == 0, f"INTSTAT.EW set without a decrement: {ist:#x}"
