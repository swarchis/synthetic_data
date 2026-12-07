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
async def relock_closes_window(dut):
    await start(dut)
    await apb_write(dut, KEY, 0x5A5A)
    sr = await apb_read(dut, SR)
    assert (sr >> 5) & 1 == 1, f"UNLK should be 1 after UNLOCK, SR={sr:#x}"
    await apb_write(dut, KEY, 0x3C3C)
    sr = await apb_read(dut, SR)
    assert (sr >> 5) & 1 == 0, f"UNLK should be 0 after RELOCK, SR={sr:#x}"
    await apb_write(dut, KEY, 0x5A5A)
    await apb_write(dut, KEY, 0x1234)
    sr = await apb_read(dut, SR)
    assert (sr >> 5) & 1 == 0, f"UNLK should be 0 after bad key, SR={sr:#x}"
