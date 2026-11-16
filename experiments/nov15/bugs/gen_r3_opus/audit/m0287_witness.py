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
async def ocpe_write_edge_still_loads(dut):
    """The active compare value loads on every edge where OCPE = 0 before the edge, including the edge of the CCMR write that sets OCPE."""
    await start(dut)
    await apb_write(dut, ARR, 63)
    await apb_write(dut, CCER, 0x1)         # CC0E, rising edges
    await apb_write(dut, BDTR, 0x2000)      # MOE
    await apb_write(dut, CCMR(0), 0x1)      # capture mode, OCPE = 0
    await apb_write(dut, CTRL, 0x3)         # CEN, UDIS (no update events)
    await ClockCycles(dut.PCLK, 20)
    # pin 0 rises: the capture happens 3 edges later, one edge before the CCMR0 write below
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    await apb_write(dut, CCMR(0), 0x9)      # capture mode, OCPE = 1
    cap = await apb_read(dut, CCR(0))
    assert 0 < cap <= 63, f"CCR0={cap}"
    await apb_write(dut, CCMR(0), 0x68)     # output mode, OCPE = 1, PWM mode 1: CV0 = active value = captured CCR0
    highs = 0
    for _ in range(128):
        await FallingEdge(dut.PCLK)
        highs += int(dut.pwm_o.value) & 1
    assert highs >= 2 * cap - 2, f"pwm high {highs} of 128 cycles, CV0 should be {cap}"
