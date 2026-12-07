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
async def cnt_holds_before_start(dut):
    """Before any START, CNT keeps its reset value 0xFFF even when RLD_ACT changes."""
    await start(dut)
    await apb_write(dut, 0x000, UNLOCK)
    await apb_write(dut, 0x00C, 5)
    await wait_not_busy(dut)
    v = await apb_read(dut, 0x00C)
    assert (v >> 16) & 0xFFF == 5, "RLD_ACT should be 5"
    await ClockCycles(dut.PCLK, 5)
    st = await apb_read(dut, 0x018)
    assert st & 1 == 0, "RUN should be 0"
    c = await apb_read(dut, 0x01C)
    assert c & 0xFFF == 0xFFF, f"CNT changed before START: {c & 0xFFF:#x}"
