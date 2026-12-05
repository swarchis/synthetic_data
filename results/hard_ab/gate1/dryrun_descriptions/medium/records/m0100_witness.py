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
    dut.cap_i.value = 0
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


async def toggler(dut, n):
    v = 0
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        v ^= 1
        dut.cap_i.value = v


@cocotb.test()
async def rep_write_wins_over_reinit(dut):
    await start(dut)
    # channel 0: capture mode with counter reset on capture, both edges, enabled
    await apb_write(dut, 0x10, 0x5)
    await apb_write(dut, 0x20, 0x5)
    # pin 0 toggles every cycle -> a capture, hence a reinitialization, on every edge
    cocotb.start_soon(toggler(dut, 200))
    await ClockCycles(dut.PCLK, 10)
    # REP write on an edge that also has a reinitialization: the write wins
    await apb_write(dut, 0x58, 0x55)
    # sample REP right after the write's edge (PADDR still selects REP)
    dut.PADDR.value = 0x58
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert v == 0x55, f"REP right after the write should be 0x55, got {v:#x}"
