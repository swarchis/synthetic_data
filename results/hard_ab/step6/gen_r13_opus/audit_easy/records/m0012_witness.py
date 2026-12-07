import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, COUNT = 0x00, 0x1C
START = 0x7A3C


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
async def default_prescaler_ticks(dut):
    """Default PDIV (divide by 128), default RLD 0xFFF: COUNT steps down once per 128 edges after START."""
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = KEY, START
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)          # START edge
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    dut.PADDR.value = COUNT
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0xFFF
    for k in range(1, 300):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        c = int(dut.PRDATA.value)
        exp = 0xFFF - (k // 128)
        assert c == exp, f"edge START+{k}: COUNT=0x{c:x}, expected 0x{exp:x}"
        await FallingEdge(dut.PCLK)
