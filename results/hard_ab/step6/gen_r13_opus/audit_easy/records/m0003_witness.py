import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
STATUS = 0x18


@cocotb.test()
async def frzin_reset_value(dut):
    """FRZIN (STATUS bit 7) reads 0 during reset and on the first cycle after release."""
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = STATUS
    dut.PWDATA.value = 0
    dut.freeze_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    st = int(dut.PRDATA.value)
    assert (st >> 7) & 1 == 0, f"FRZIN during reset should be 0, STATUS=0x{st:x}"
    assert st == 0, f"STATUS during reset should be 0, got 0x{st:x}"
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    st = int(dut.PRDATA.value)
    assert (st >> 7) & 1 == 0, f"FRZIN after first edge should be 0, STATUS=0x{st:x}"
