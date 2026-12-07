import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, CFG, PR, RLR, WINR, EWR, SR, CNT, IER, IFR = 0x0, 0x4, 0x8, 0xC, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24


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
async def refresh_tick_is_not_early_warning(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 2)
    await apb_write(dut, KEY, 0x5A5A)
    await apb_write(dut, PR, 0x3F)
    await apb_write(dut, RLR, 5)
    await apb_write(dut, EWR, 4)
    await ClockCycles(dut.PCLK, 3)
    assert await apb_read(dut, PR) == 0x3F
    assert await apb_read(dut, RLR) == 5
    assert await apb_read(dut, EWR) == 4
    assert await apb_read(dut, WINR) == 0xFFF
    assert (await apb_read(dut, SR)) & 0xF == 0
    assert await apb_read(dut, IFR) == 0
    await apb_write(dut, KEY, 0xC3C3)   # START: CNT=5, prescaler 0
    await apb_write(dut, KEY, 0xA5A5)   # accepted refresh (WINR=0xFFF)
    sr = await apb_read(dut, SR)
    assert sr & 0x50 == 0x50, f"SR={sr:#x}"
    # first tick ~64 cycles after start applies the refresh; second at ~128
    await ClockCycles(dut.PCLK, 85)
    sr = await apb_read(dut, SR)
    assert sr & 0x40 == 0, f"refresh not applied, SR={sr:#x}"
    cnt = await apb_read(dut, CNT)
    assert cnt == 5, f"CNT={cnt}"
    ifr = await apb_read(dut, IFR)
    assert ifr & 1 == 0, f"EWF set on the refresh-applying tick, IFR={ifr:#x}"
    assert dut.rst_req_o.value == 0
