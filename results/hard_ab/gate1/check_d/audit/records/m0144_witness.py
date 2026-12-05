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
async def immediate_load_full_16_bits(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, 0x50, 0x10)     # XCR: PSCIM = 1
    await apb_write(dut, 0x28, 0x8000)   # immediate load of 0x8000 (CEN = 0)
    psc = await apb_read(dut, 0x28)
    assert psc == 0x8000, f"PSC={psc:#x}"
    await apb_write(dut, 0x00, 0x01)     # CEN = 1
    await ClockCycles(dut.PCLK, 200)
    cnt = await apb_read(dut, 0x24)
    # with active prescaler 0x8000 the first tick needs 32769 clock pulses
    assert cnt == 0, f"CNT={cnt}: active prescaler value is not 0x8000"
