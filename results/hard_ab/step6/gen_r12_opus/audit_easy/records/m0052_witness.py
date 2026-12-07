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
async def ew_at_ewr_zero(dut):
    """With EWR = 0 the early warning comes at the tick taking CNT from 1 to 0."""
    await start(dut)
    await apb_write(dut, 0x000, 0x5A5A)   # UNLOCK
    await apb_write(dut, 0x008, 0x00)     # PR = 0
    await apb_write(dut, 0x00C, 0x005)    # RLR = 5
    await ClockCycles(dut.PCLK, 3)        # RUN = 0: every cycle is an update point
    assert await apb_read(dut, 0x008) == 0
    assert await apb_read(dut, 0x00C) == 5
    assert await apb_read(dut, 0x014) == 0
    assert await apb_read(dut, 0x024) == 0
    await apb_write(dut, 0x000, 0xC3C3)   # START
    seen = False
    for _ in range(40):
        if (await apb_read(dut, 0x024)) & 1:
            seen = True
            break
    assert seen, "EWF never set with EWR = 0"
