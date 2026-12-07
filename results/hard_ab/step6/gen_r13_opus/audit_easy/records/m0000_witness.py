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
    dut.freeze_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def frzin_after_edge(dut):
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return (int(dut.PRDATA.value) >> 7) & 1


@cocotb.test()
async def frzin_two_stage_latency(dut):
    await start(dut)
    dut.PADDR.value = 0x018  # PRDATA shows STATUS combinationally
    await ClockCycles(dut.PCLK, 4)
    await FallingEdge(dut.PCLK)
    dut.freeze_i.value = 1
    # edge t samples freeze_i = 1: FRZIN still 0 after edge t, 1 after edge t+1
    assert await frzin_after_edge(dut) == 0, "FRZIN rose one edge too early"
    assert await frzin_after_edge(dut) == 1, "FRZIN not 1 after edge t+1"
    await FallingEdge(dut.PCLK)
    dut.freeze_i.value = 0
    assert await frzin_after_edge(dut) == 1, "FRZIN fell one edge too early"
    assert await frzin_after_edge(dut) == 0, "FRZIN not 0 after edge t+1"
