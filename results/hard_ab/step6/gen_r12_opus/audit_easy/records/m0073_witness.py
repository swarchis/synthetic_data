import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, CFG, SR, IER, IFR, RSTSR = 0x000, 0x004, 0x018, 0x020, 0x024, 0x028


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
async def ifr_clear_uses_write_data(dut):
    await start(dut)
    await apb_write(dut, KEY, 0x1234)
    ifr = await apb_read(dut, IFR)
    assert ifr == 0x8, f"IFR.KEYF should be set, IFR={ifr:#x}"
    await apb_write(dut, IFR, 0x8)
    ifr = await apb_read(dut, IFR)
    assert ifr == 0x0, f"writing 1 to IFR.KEYF should clear it, IFR={ifr:#x}"
    await apb_write(dut, KEY, 0x1234)
    await apb_write(dut, IER, 0x8)
    await apb_write(dut, IFR, 0x0)
    ifr = await apb_read(dut, IFR)
    assert ifr == 0x8, f"writing 0 to IFR must leave KEYF set, IFR={ifr:#x}"
