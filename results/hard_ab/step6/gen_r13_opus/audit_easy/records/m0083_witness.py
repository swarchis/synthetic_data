import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, PRESC, RELOAD, STATUS, RCAUSE = 0x00, 0x08, 0x0C, 0x18, 0x28
START, UNLOCK = 0x7A3C, 0x51C7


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
async def tmo_wins_over_clear(dut):
    """PDIV = 0, RLD = 0: every edge after START is a timeout, so a TMO clear always collides with one."""
    await start(dut)
    await apb_write(dut, KEY, UNLOCK)
    await apb_write(dut, PRESC, 0)
    await apb_write(dut, RELOAD, 0)
    await ClockCycles(dut.PCLK, 3)
    st = await apb_read(dut, STATUS)
    assert st & 0x3 == 0, f"PVU/RVU should be clear, STATUS=0x{st:x}"
    await apb_write(dut, KEY, START)
    await ClockCycles(dut.PCLK, 4)
    rc = await apb_read(dut, RCAUSE)
    assert rc & 0x101 == 0x101, f"timeouts expected, RCAUSE=0x{rc:x}"
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = RCAUSE, 0x001
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)          # write edge, also a timeout edge
    await ReadOnly()
    rc = int(dut.PRDATA.value)
    assert rc & 1 == 1, f"TMO should stay 1 after a clear that collides with a timeout, RCAUSE=0x{rc:x}"
    assert (rc >> 8) & 1 == 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
