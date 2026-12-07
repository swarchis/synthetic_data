import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10


@cocotb.test()
async def sr_reset_value(dut):
    """SR resets to 0x00: no busy bits during reset or right after it."""
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x018
    dut.PWDATA.value = 0
    dut.freeze_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert v == 0, f"SR during reset reads 0x{v:02x}, expected 0x00"
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    # first cycle after reset release: setup cycle of an SR read
    await Timer(1, "ns")
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert v == 0, f"SR in first cycle after reset reads 0x{v:02x}, expected 0x00"
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert v == 0, f"SR read reads 0x{v:02x}, expected 0x00"
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
