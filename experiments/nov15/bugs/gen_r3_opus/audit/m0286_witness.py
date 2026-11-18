import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
CTRL, IER, SR, EGR = 0x00, 0x04, 0x08, 0x0C
CCMR0, CCMR1, CCMR2, CCMR3 = 0x10, 0x14, 0x18, 0x1C
CCER, CNT, PSC, ARR = 0x20, 0x24, 0x28, 0x2C
CCR0, CCR1, CCR2, CCR3 = 0x30, 0x34, 0x38, 0x3C
RCR, SMCR, BDTR, CTRL2, XCR, OCNT, REP = 0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58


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
    """One APB write (setup, then access); returns after the access cycle's rising edge."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def apb_read(dut, addr):
    """One APB read; returns PRDATA sampled in the access cycle (must be fully 0/1)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    raw = dut.PRDATA.value
    assert raw.is_resolvable, f"PRDATA of 0x{addr:02x} is not 0/1: {raw}"
    value = int(raw)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def write_with_pin_edge(dut, pins, addr, data):
    """Drive cap_i to `pins` so that the resulting filtered pin edge (ICF = 0, CKD = 0:
    2 synchronizer edges + 1 filter edge) is in the access cycle of this APB write."""
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = pins
    await FallingEdge(dut.PCLK)
    await apb_write(dut, addr, data)


def sample(dut):
    raw = dut.PRDATA.value
    assert raw.is_resolvable, f"PRDATA not 0/1: {raw}"
    return int(raw)


@cocotb.test()
async def ocref_follows_ccs_before_edge(dut):
    """Pair 0 complementary, DTG = 40. Channel 0 force active, then CCS = 1 (OCREF -> 0 one edge after the
    write), then CCS = 0 frozen. Pin 1 (complementary level) rises 42 edges after the CCS = 1 write."""
    await start(dut)
    await apb_write(dut, CTRL2, 0x04)        # PAIR0
    await apb_write(dut, CCER, 0x11)         # CC0E, CC1E
    await apb_write(dut, BDTR, 0x2000 | 40)  # MOE, DTG = 40
    await apb_write(dut, CCMR0, 0x50)        # force active
    await ClockCycles(dut.PCLK, 60)
    await FallingEdge(dut.PCLK)
    assert int(dut.pwm_o.value) & 3 == 1, f"pwm_o = {dut.pwm_o.value}"
    await apb_write(dut, CCMR0, 0x01)        # CCS = 1 (edge W)
    await apb_write(dut, CCMR0, 0x00)        # CCS = 0, frozen (edge W + 3)
    n = 3
    while n < 80:
        await FallingEdge(dut.PCLK)
        n += 1
        if int(dut.pwm_o.value) & 2:
            break
    assert n == 42, f"pin 1 rose {n} edges after the CCS write, expected 42"
