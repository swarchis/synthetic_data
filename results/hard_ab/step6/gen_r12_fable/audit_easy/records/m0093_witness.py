import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly

CLK_NS = 10
CTRL = 0x4


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.freeze_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


@cocotb.test()
async def ctrl_reset_value(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = CTRL
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert v == 0x4, f"CTRL after reset = {v:#x}, expected 0x4"
