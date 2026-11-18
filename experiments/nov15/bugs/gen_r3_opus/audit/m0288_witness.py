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
async def com_uses_ocm_before_edge(dut):
    """A COM event loads the active output mode from OCM as it is before the edge, even if CCMR0 is written on that edge."""
    await start(dut)
    await apb_write(dut, CCMR(0), 0x40)     # OCM = force inactive (CCPC = 0: active copy follows)
    await apb_write(dut, CCER, 0x1)         # CC0E (active copy follows)
    await apb_write(dut, BDTR, 0x2000)      # MOE
    await apb_write(dut, CTRL2, 0x3)        # CCPC, CCUS: a trigger event is a COM event
    await ClockCycles(dut.PCLK, 3)
    # pin 0 rises: synchronizer (2 edges), filter (1 edge) -> trigger rising edge in the
    # cycle ending 3 edges after the pin is driven; the CCMR0 write ends on that same edge
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)
    await apb_write(dut, CCMR(0), 0x50)     # OCM = force active, written on the COM edge
    await ClockCycles(dut.PCLK, 4)
    sr = await apb_read(dut, SR)
    assert sr & 0x80, f"SR={sr:#x}: COMIF expected"
    v = int(dut.pwm_o.value)
    assert v & 1 == 0, f"pwm_o={v:#x}: active output mode must still be force inactive"
