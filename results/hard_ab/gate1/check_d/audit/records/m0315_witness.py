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


@cocotb.test()
async def complementary_level_after_reset(dut):
    """Q0 = 0 and DT0 = 0 after reset, so the complementary pin of pair 0 is 1."""
    await start(dut)
    await apb_write(dut, 0x4C, 0x4)     # CTRL2: PAIR0 = 1, CCPC = 0
    await apb_write(dut, 0x20, 0x11)    # CCER: CC0E = 1, CC1E = 1, polarities 0
    await apb_write(dut, 0x48, 0x2000)  # BDTR: MOE = 1, BKE = 0
    await ClockCycles(dut.PCLK, 3)
    await ReadOnly()
    v = dut.pwm_o.value
    assert v.is_resolvable, "pwm_o has unknown bits: %s" % str(v)
    assert (int(v) >> 1) & 1 == 1, "pin 1 should show the complementary level 1 (pwm_o=%s)" % str(v)
    assert int(v) & 1 == 0, "pin 0 should show the main level 0 (pwm_o=%s)" % str(v)
