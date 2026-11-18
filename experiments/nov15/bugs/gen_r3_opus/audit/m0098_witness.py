import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
CTRL, IER, SR, EGR, CCER, CNT, PSC, ARR = 0x00, 0x04, 0x08, 0x0C, 0x20, 0x24, 0x28, 0x2C
RCR, SMCR, BDTR, CTRL2, XCR, OCNT, REP = 0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58


def CCMR(n):
    return 0x10 + 4 * n


def CCR(n):
    return 0x30 + 4 * n


async def start(dut):
    """Start the clock, drive inputs to idle, hold reset for 2 cycles, then release it."""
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
    """One APB write (setup, then access); returns at the falling edge after the access cycle's rising edge."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def apb_read(dut, addr):
    """One APB read; returns PRDATA sampled in the access cycle (side effects happen at its end)."""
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
async def immediate_load_wins_over_update(dut):
    """An immediate prescaler load on the edge of an update event (reset-mode trigger) wins over PSC."""
    await start(dut)
    await apb_write(dut, XCR, 0x10)         # PSCIM
    await apb_write(dut, SMCR, 0x4)         # reset mode, trigger = pin 0
    await ClockCycles(dut.PCLK, 3)
    # pin 0 rises: trigger rising edge in the cycle ending 3 edges later, the same edge
    # as the PSC write below (CEN = 0, so an immediate prescaler load)
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)
    await apb_write(dut, PSC, 0x8000)
    sr = await apb_read(dut, SR)
    assert sr & 0x1, f"SR={sr:#x}: the trigger reinitialization must be an update event on that edge"
    await apb_write(dut, CTRL, 0x1)
    await ClockCycles(dut.PCLK, 30)
    cnt = await apb_read(dut, CNT)
    assert cnt == 0, f"CNT={cnt}: the active prescaler value must be 0x8000 (the immediate load wins)"
