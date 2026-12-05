import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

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


async def body(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 2)
    # channel 0 in capture mode (CCS = 1), everything else default
    await apb_write(dut, 0x10, 0x0001)
    # first software capture sets CC0IF; later ones are overcaptures
    await apb_write(dut, 0x0C, 0x02)
    assert (await apb_read(dut, 0x54)) & 0xF == 0
    for k in range(1, 20):
        await apb_write(dut, 0x0C, 0x02)
        sr = await apb_read(dut, 0x08)
        assert (sr >> 9) & 1 == 1, f"CC0OF not set after overcapture {k}"
        ocnt = (await apb_read(dut, 0x54)) & 0xF
        exp = min(k, 15)
        assert ocnt == exp, f"after {k} overcaptures OCNT0={ocnt}, expected {exp}"


@cocotb.test()
async def ocnt_saturates(dut):
    await with_timeout(body(dut), 100, "us")
