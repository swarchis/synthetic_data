import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, PRESC, RELOAD, STATUS = 0x0, 0x8, 0xC, 0x18
UNLOCK = 0x0C5A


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
    dut.PADDR.value = addr
    await ReadOnly()
    v = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    return v


async def wait_status(dut, mask, val, limit=3000):
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = STATUS
        await ReadOnly()
        if (int(dut.PRDATA.value) & mask) == val:
            return
    assert False, "timeout waiting for status"


@cocotb.test()
async def write_on_apply_keeps_busy(dut):
    await start(dut)
    await apb_write(dut, KEY, UNLOCK)
    await apb_write(dut, PRESC, 0x00)
    await wait_status(dut, 0x30, 0x00)
    await ClockCycles(dut.PCLK, 3)
    # DIV = 0, FRZ = 0: every edge is a tick edge, so the RELOAD write edge
    # is also its apply event.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = RELOAD, 0x123
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    s = await peek(dut, STATUS)
    assert (s >> 5) & 1 == 1, f"RBUSY not set after write on tick edge (STATUS={s:#x})"
    s = await peek(dut, STATUS)
    assert (s >> 5) & 1 == 0, f"RBUSY not cleared at next tick (STATUS={s:#x})"
