import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY = 0x000
EVCNT = 0x030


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
    """APB read; returns (value returned, PRDATA just after the read edge)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    after = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value, after


@cocotb.test()
async def nref_restarts_at_one(dut):
    """Accepted refresh on the EVCNT read edge: NREF is 1 after the edge."""
    await start(dut)
    await apb_write(dut, KEY, 0xA5E1)  # START; WIN_ACT = 0xFFF so every refresh is accepted
    await apb_write(dut, KEY, 0x6D2B)  # accepted refresh -> NREF = 1
    await ClockCycles(dut.PCLK, 6)
    await apb_write(dut, KEY, 0x6D2B)  # accepted refresh -> NREF = 2
    await ClockCycles(dut.PCLK, 6)
    # REFRESH write edge R; the EVCNT read edge below is R+3, its execution edge.
    await apb_write(dut, KEY, 0x6D2B)
    before, after = await apb_read(dut, EVCNT)
    assert before & 0xFF == 2, f"read returned NREF {before & 0xFF}, expected 2"
    assert after & 0xFF == 1, f"NREF after same-edge read and increment is {after & 0xFF}, expected 1"
    await ClockCycles(dut.PCLK, 4)
    v, _ = await apb_read(dut, EVCNT)
    assert v & 0xFF == 1, f"next read returned NREF {v & 0xFF}, expected 1"
