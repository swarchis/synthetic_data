import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
UNLOCK = 0x3C96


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


async def wait_not_busy(dut):
    for _ in range(100):
        st = await apb_read(dut, 0x018)
        if (st >> 8) & 0xF == 0:
            return
    assert False, "busy flags never cleared"


@cocotb.test()
async def window_takes_12_bits(dut):
    """An accepted WINDOW write stores the low 12 bits of PWDATA in WIN, then in WIN_ACT."""
    await start(dut)
    await apb_write(dut, 0x000, UNLOCK)
    await apb_write(dut, 0x010, 0xABC)
    v = await apb_read(dut, 0x010)
    assert v & 0xFFF == 0xABC, f"WIN = {v & 0xFFF:#x}, expected 0xabc"
    await wait_not_busy(dut)
    v = await apb_read(dut, 0x010)
    assert v == 0x0ABC0ABC, f"WINDOW = {v:#010x}, expected 0x0abc0abc"
