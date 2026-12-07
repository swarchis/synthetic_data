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


@cocotb.test()
async def active_reset_values(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 2)
    p = await apb_read(dut, 0x008)
    assert p == (4 << 16) | 4, f"PRESC reset {p:#x}"
    r = await apb_read(dut, 0x00C)
    assert r == (0xFFF << 16) | 0xFFF, f"RELOAD reset {r:#x}"
    w = await apb_read(dut, 0x010)
    assert w == (0xFFF << 16) | 0xFFF, f"WINDOW reset {w:#x}"
    e = await apb_read(dut, 0x014)
    assert e == 0, f"EWARN reset {e:#x}"
