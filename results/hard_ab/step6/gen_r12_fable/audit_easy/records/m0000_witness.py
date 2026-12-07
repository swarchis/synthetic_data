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
async def freeze_two_stage_latency(dut):
    """FRZ follows freeze_i through two flip-flops: it rises after the second edge."""
    await start(dut)
    await apb_write(dut, 0x000, 0x0C5A)       # UNLOCK
    await apb_write(dut, 0x004, 0x5)          # FRZEN | RSTEN
    dut.PADDR.value = 0x018                   # STATUS, read combinationally
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    assert (int(dut.PRDATA.value) >> 3) & 1 == 0, "FRZ set before freeze_i"
    await FallingEdge(dut.PCLK)
    dut.freeze_i.value = 1                    # high before edge t
    await RisingEdge(dut.PCLK)                # edge t
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    frz = (int(dut.PRDATA.value) >> 3) & 1
    assert frz == 0, "FRZ rose one edge after freeze_i (expected two)"
    await RisingEdge(dut.PCLK)                # edge t + 1
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    frz = (int(dut.PRDATA.value) >> 3) & 1
    assert frz == 1, "FRZ did not rise two edges after freeze_i"
