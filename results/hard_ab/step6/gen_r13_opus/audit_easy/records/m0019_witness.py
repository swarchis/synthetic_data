import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, Timer


@cocotb.test()
async def status_reset_value(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x018  # PRDATA shows STATUS combinationally
    dut.PWDATA.value = 0
    dut.freeze_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert v == 0, f"STATUS during reset = {v:#x}, expected 0"
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await Timer(1, "ns")
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert v == 0, f"STATUS before first edge after reset = {v:#x}, expected 0"
