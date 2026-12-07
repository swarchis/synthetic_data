import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10
KEY = 0x000
WINR = 0x010
SR = 0x018
CNT = 0x01C
IFR = 0x024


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


async def body(dut):
    await start(dut)
    await apb_write(dut, KEY, 0x5A5A)
    await apb_write(dut, WINR, 0xFFE)
    await ClockCycles(dut.PCLK, 3)
    assert await apb_read(dut, WINR) == 0xFFE
    assert await apb_read(dut, IFR) == 0
    # PR = 0xFF, RLR = 0xFFF (reset): CNT stays 0xFFF for ~256 cycles after START
    await apb_write(dut, KEY, 0xC3C3)
    assert await apb_read(dut, CNT) == 0xFFF
    await apb_write(dut, KEY, 0xA5A5)  # CNT 0xFFF > WINR 0xFFE: early refresh
    ifr = await apb_read(dut, IFR)
    assert ifr & 0x2, f"EARLYF not set by early refresh, IFR={ifr:#x}"
    sr = await apb_read(dut, SR)
    assert sr & 0x40 == 0, f"early refresh must not be pending, SR={sr:#x}"


@cocotb.test()
async def early_refresh_one_above_window(dut):
    await with_timeout(body(dut), 100, "us")
