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
async def irq_one_edge_after_terr(dut):
    """IRQ is a register of the flags before the edge: it rises one edge after TERR does."""
    await start(dut)
    await apb_write(dut, IER, 0x40)          # TERRIE
    await apb_write(dut, SMCR, 0x01)         # encoder mode 1
    dut.PADDR.value = SR
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 0x3
    seen = False
    for _ in range(12):
        await FallingEdge(dut.PCLK)
        terr = (sample(dut) >> 6) & 1
        irq = int(dut.IRQ.value)
        if terr and not seen:
            seen = True
            assert irq == 0, "IRQ rose on the same edge as TERR"
            await FallingEdge(dut.PCLK)
            assert int(dut.IRQ.value) == 1, "IRQ did not rise one edge after TERR"
            break
        assert irq == 0
    assert seen, "TERR never set"
