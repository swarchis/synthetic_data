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
async def synchronizer_resets_to_zero(dut):
    """The synchronizer resets to 0: a break enabled right after reset on a low pin never sets BIF."""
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
    # setup phase in the first cycle after reset, access in the next: BKE = 1 (pin 0, BKP = 0)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = BDTR, 0x100
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    await ClockCycles(dut.PCLK, 5)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = SR
    await ReadOnly()
    v = dut.PRDATA.value
    assert v.is_resolvable, f"SR reads {v}: every SR bit must be defined"
    assert int(v) == 0, f"SR={int(v):#x}: pin 0 is low, no break"
