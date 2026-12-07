import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, CTRL, IEN, RCAUSE = 0x000, 0x004, 0x024, 0x028
K_START, K_UNLOCK, K_REFRESH = 0x7A3C, 0x51C7, 0xB4E2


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
async def dbl_cleared_only_by_rcause_write(dut):
    await start(dut)
    await apb_write(dut, KEY, K_UNLOCK)
    await apb_write(dut, CTRL, 0x2)  # DBLV = 1
    await apb_write(dut, KEY, K_START)
    await apb_write(dut, KEY, K_REFRESH)  # accepted (WIN = 0xFFF)
    await apb_write(dut, KEY, K_REFRESH)  # double refresh -> DBL violation
    rc = await apb_read(dut, RCAUSE)
    assert (rc >> 2) & 1 == 1, f"DBL not set: RCAUSE={rc:#x}"
    assert (rc >> 8) & 1 == 1, f"REQ not set: RCAUSE={rc:#x}"
    await apb_write(dut, IEN, 0x4)  # a write to IEN with bit 2 set; not an RCAUSE write
    rc = await apb_read(dut, RCAUSE)
    assert (rc >> 2) & 1 == 1, f"DBL cleared by a non-RCAUSE write: RCAUSE={rc:#x}"
