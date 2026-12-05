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


async def pwm_bit(dut, n):
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    return (int(dut.pwm_o.value) >> n) & 1


@cocotb.test()
async def com_same_edge_as_ccmr_write(dut):
    """A COM event loads the active output mode from OCM as it is before the edge."""
    await start(dut)
    await apb_write(dut, 0x44, 0x08)        # SMCR: SMS=000, TS=1, TP=0
    await apb_write(dut, 0x4C, 0x3)         # CTRL2: CCPC=1, CCUS=1
    await apb_write(dut, 0x20, 0x1)         # CCER: CC0E=1, CC0P=0
    await apb_write(dut, 0x10, 0x50)        # CCMR0: output, OCM=101 force active
    await apb_write(dut, 0x48, 1 << 13)     # BDTR: MOE=1
    await apb_write(dut, 0x0C, 0x40)        # EGR: COMG
    await ClockCycles(dut.PCLK, 3)
    assert await pwm_bit(dut, 0) == 1, "force active after COM should drive pin 0 high"
    # Raise trigger pin 1. Sampled by the first synchronizer flop at e0, S1 = 1 at e1,
    # F1 = 1 at e2, so the cycle ending at e3 has a trigger rising edge (a COM event).
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 0x2
    await FallingEdge(dut.PCLK)
    # setup cycle ends at e2, access cycle ends at e3 (the COM edge)
    await apb_write(dut, 0x10, 0x40)        # CCMR0: OCM=100 force inactive
    sr = await apb_read(dut, 0x08)
    assert (sr >> 7) & 1 == 1, "COMIF should be set by the trigger COM event"
    for _ in range(4):
        assert await pwm_bit(dut, 0) == 1, "COM loaded the new OCM instead of the value before the edge"
