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
async def reset_clears_synchronizer(dut):
    await start(dut)
    # pin 0 high for a while, so the synchronizer holds 1
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 1
    await ClockCycles(dut.PCLK, 8)
    # reset again, and drop the pin while reset is held
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.cap_i.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    # After reset the synchronizer is 0 and pin 0 stays 0, so the trigger
    # level (TS = 0, TP = 0) is never 1 and the clear latch stays 0.
    await ClockCycles(dut.PCLK, 10)
    await apb_write(dut, 0x10, 0xD0)     # CCMR0: OCCE = 1, OCM = force active
    await apb_write(dut, 0x20, 0x01)     # CCER: CC0E = 1
    await apb_write(dut, 0x48, 0x2000)   # BDTR: MOE = 1
    await ClockCycles(dut.PCLK, 3)
    await ReadOnly()
    assert int(dut.pwm_o.value) & 1 == 1, f"pwm_o={dut.pwm_o.value}: OCREF0 was cleared"
