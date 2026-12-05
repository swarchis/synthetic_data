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
async def overcapture_count_saturates(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, 0x10, 0x1)    # CCMR0: input capture
    # first software capture sets CC0IF; each later one is an overcapture
    for i in range(16):
        await apb_write(dut, 0x0C, 0x02)
    ocnt = await apb_read(dut, 0x54)
    assert ocnt & 0xF == 15, f"OCNT0 after 15 overcaptures = {ocnt & 0xF}"
    for i in range(3):
        await apb_write(dut, 0x0C, 0x02)
        ocnt = await apb_read(dut, 0x54)
        assert ocnt & 0xF == 15, f"OCNT0 must stay 15, got {ocnt & 0xF}"
    sr = await apb_read(dut, 0x08)
    assert (sr >> 9) & 1 == 1
