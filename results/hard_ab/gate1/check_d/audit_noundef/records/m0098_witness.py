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
async def immediate_psc_load_wins_over_update(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, 0x50, 0x10)   # XCR: PSCIM = 1
    await apb_write(dut, 0x44, 0x04)   # SMCR: reset mode, TS = 0, TP = 0
    await ClockCycles(dut.PCLK, 4)
    assert await apb_read(dut, 0x08) & 1 == 0
    # pin 0 rises before edge E1; the trigger rising edge is in cycle E3->E4
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)   # after E1
    await FallingEdge(dut.PCLK)   # after E2: setup phase
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x28, 3
    await FallingEdge(dut.PCLK)   # after E3: access phase (cycle E3->E4 has the trigger edge)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    sr = await apb_read(dut, 0x08)
    assert sr & 1 == 1, "update event from reset-mode trigger expected on the PSC write edge"
    assert await apb_read(dut, 0x28) == 3
    await apb_write(dut, 0x00, 0x01)   # CEN = 1
    c0 = await apb_read(dut, 0x24)
    await ClockCycles(dut.PCLK, 40)
    c1 = await apb_read(dut, 0x24)
    diff = c1 - c0
    assert 9 <= diff <= 12, f"expected prescale by 4, got CNT delta {diff} over ~42 cycles"
