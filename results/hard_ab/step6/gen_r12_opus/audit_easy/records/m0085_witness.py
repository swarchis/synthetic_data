import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10
KEY, CFG, PR, RLR, WINR, EWR, SR, CNT, IER, IFR, RSTSR = 0x0, 0x4, 0x8, 0xC, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28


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
    await apb_write(dut, RLR, 0x00A)
    await apb_write(dut, WINR, 0x009)
    await ClockCycles(dut.PCLK, 3)
    assert (await apb_read(dut, RLR)) == 0x00A
    assert (await apb_read(dut, WINR)) == 0x009
    await apb_write(dut, KEY, 0xC3C3)          # START: CNT = 10; PR = 0xFF so no tick for 256 cycles
    assert (await apb_read(dut, CNT)) == 0x00A
    await apb_write(dut, KEY, 0xA5A5)          # REFRESH with CNT = 10 > WINR = 9: early
    sr = await apb_read(dut, SR)
    ifr = await apb_read(dut, IFR)
    assert ifr & 0x2, f"EARLYF should be set, IFR={ifr:#x}"
    assert (sr & 0x40) == 0, f"early refresh must be discarded (RFP = 0), SR={sr:#x}"


@cocotb.test()
async def early_refresh_discarded(dut):
    await with_timeout(body(dut), 100, "us")
