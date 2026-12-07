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
async def freeze_sync_latency(dut):
    """freeze_i sampled at edge k shows in SR.FRZ only in the cycle ending at edge k + 2."""
    await start(dut)
    await apb_write(dut, 0x000, 0x5A5A)   # UNLOCK
    await apb_write(dut, 0x004, 0x03)     # CFG: FRZEN=1, ERST=1
    assert await apb_read(dut, 0x004) == 0x03
    # Hold an SR read (setup cycle, PSEL=1 PWRITE=0) so PRDATA shows SR every cycle.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = 0x018
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    assert (int(dut.PRDATA.value) >> 7) & 1 == 0
    dut.freeze_i.value = 1
    await RisingEdge(dut.PCLK)            # edge k samples freeze_i = 1
    await ReadOnly()
    v1 = (int(dut.PRDATA.value) >> 7) & 1  # cycle ending at edge k+1
    await RisingEdge(dut.PCLK)            # edge k+1
    await ReadOnly()
    v2 = (int(dut.PRDATA.value) >> 7) & 1  # cycle ending at edge k+2
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert v1 == 0, "SR.FRZ rose one cycle too early"
    assert v2 == 1, "SR.FRZ not 1 in the cycle ending at edge k+2"
