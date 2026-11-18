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
async def capture_update_loads_old_ccr(dut):
    """On a capture with counter reset (an update event), the active compare value takes CCR0 before the edge."""
    await start(dut)
    await apb_write(dut, CCR(0), 100)       # output mode, OCPE = 0: active value follows
    await apb_write(dut, ARR, 255)
    await apb_write(dut, CNT, 7)
    await apb_write(dut, CCMR(0), 0xD)      # capture, CRST, OCPE
    await apb_write(dut, EGR, 0x2)          # software capture: CCR0 = 7, reinit, update event
    cap = await apb_read(dut, CCR(0))
    assert cap == 7, f"CCR0={cap}"
    await apb_write(dut, CCMR(0), 0x68)     # output mode, OCPE = 1: CV0 = active value (100)
    await apb_write(dut, SR, 0x1FFF)
    await apb_write(dut, CTRL, 0x3)         # CEN, UDIS
    await ClockCycles(dut.PCLK, 40)
    cnt = await apb_read(dut, CNT)
    sr = await apb_read(dut, SR)
    assert 20 < cnt < 100, f"CNT={cnt}"
    assert sr & 0x2 == 0, f"SR={sr:#x}: no compare match expected below CV0 = 100"
