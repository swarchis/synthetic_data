import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
UNLOCK = 0x3C96
START = 0xA5E1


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
async def ew_on_count_to_zero(dut):
    """EWT_ACT = 0 (reset value): the early-warning event occurs on the decrement that takes CNT to 0."""
    await start(dut)
    await apb_write(dut, 0x000, UNLOCK)
    await apb_write(dut, 0x008, 0)      # ratio 2
    await apb_write(dut, 0x00C, 3)      # reload value 3
    await wait_not_busy(dut)
    v = await apb_read(dut, 0x014)
    assert (v >> 16) & 0xFFF == 0, "EWT_ACT should be 0"
    v = await apb_read(dut, 0x00C)
    assert (v >> 16) & 0xFFF == 3, "RLD_ACT should be 3"
    await apb_write(dut, 0x028, 0x3F)
    assert (await apb_read(dut, 0x028)) & 1 == 0
    await apb_write(dut, 0x000, START)
    # CNT = 3 after START, ratio 2: CNT reaches 0 within about 8 cycles.
    await ClockCycles(dut.PCLK, 40)
    v = await apb_read(dut, 0x028)
    assert v & 1 == 1, f"INTSTAT.EW not set after CNT decremented to 0 (INTSTAT={v:#x})"
