import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
KEY, PRESC, RELOAD = 0x000, 0x008, 0x00C
COUNT, RCAUSE = 0x01C, 0x028
UNLOCK, START = 0x51C7, 0x7A3C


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
async def timeout_beats_req_clear(dut):
    await start(dut)
    R = 10
    await apb_write(dut, KEY, UNLOCK)
    await apb_write(dut, PRESC, 0)
    await apb_write(dut, RELOAD, R)
    await ClockCycles(dut.PCLK, 3)
    # START write; edge S is its write edge
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = KEY, START
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)          # edge S: COUNT = R
    await FallingEdge(dut.PCLK)         # cycle ending with edge S+1
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    for _ in range(R - 1):
        await FallingEdge(dut.PCLK)
    # cycle ending with edge S+R: COUNT should be 1
    cnt = await peek(dut, COUNT)
    assert cnt == 1, f"COUNT={cnt}, expected 1"
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = RCAUSE, 0x100
    await FallingEdge(dut.PCLK)         # cycle ending with edge S+R+1: COUNT = 0
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)          # edge S+R+1: timeout and REQ clear together
    await ReadOnly()
    assert int(dut.rst_req_o.value) == 1, "timeout on the same edge as a REQ clear must leave REQ = 1"
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    rc = await peek(dut, RCAUSE)
    assert rc & 1, "TMO should be 1"
    assert (rc >> 8) & 1, "REQ should be 1"
    cnt = await peek(dut, COUNT)
    assert cnt == R, f"COUNT={cnt}, expected reload {R} after timeout"
