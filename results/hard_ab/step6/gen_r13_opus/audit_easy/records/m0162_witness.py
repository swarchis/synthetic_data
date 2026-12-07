import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10
KEY, PRESC, RELOAD, WINDOW = 0x000, 0x008, 0x00C, 0x010
RCAUSE = 0x028
UNLOCK, START, REFRESH = 0x51C7, 0x7A3C, 0xB4E2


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
    """Combinational read while idle (PSEL=0); call after a FallingEdge."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


@cocotb.test()
async def req_cleared_by_w1c(dut):
    await start(dut)
    await apb_write(dut, KEY, UNLOCK)
    await apb_write(dut, PRESC, 7)
    await apb_write(dut, RELOAD, 100)
    await apb_write(dut, WINDOW, 0)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, KEY, START)
    await apb_write(dut, KEY, REFRESH)
    rc = await peek(dut, RCAUSE)
    assert rc & 2, "EARLY should be set"
    assert int(dut.rst_req_o.value) == 1, "early refresh should raise rst_req_o"
    await apb_write(dut, RCAUSE, 0x100)
    rc = await peek(dut, RCAUSE)
    assert (rc >> 8) & 1 == 0, "REQ should read 0 after writing 1 to it"
    assert int(dut.rst_req_o.value) == 0, "writing 1 to REQ should clear rst_req_o"
