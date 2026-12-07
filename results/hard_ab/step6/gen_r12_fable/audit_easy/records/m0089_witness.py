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
async def req_can_be_cleared(dut):
    """After the hold time, writing RSTSTAT.REQ = 1 clears the reset request."""
    await start(dut)
    await apb_write(dut, 0x000, 0x0C5A)       # UNLOCK
    await apb_write(dut, 0x004, 0x6)          # STRICT | RSTEN
    await apb_write(dut, 0x000, 0xB007)       # START
    await apb_write(dut, 0x000, 0x1234)       # invalid key -> KEYF reset event
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.rst_req_o.value) == 1, "reset request not raised"
    await ClockCycles(dut.PCLK, 60)           # hold counter expires (4 ticks)
    rs = await apb_read(dut, 0x020)
    assert rs & 0x10, f"REQ not set: RSTSTAT={rs:#x}"
    assert rs & 0x20 == 0, f"HOLD still set: RSTSTAT={rs:#x}"
    await apb_write(dut, 0x000, 0x0C5A)       # UNLOCK
    await apb_write(dut, 0x020, 0x1F)         # clear causes and REQ
    rs = await apb_read(dut, 0x020)
    assert rs & 0x0F == 0, f"cause flags not cleared: RSTSTAT={rs:#x}"
    assert rs & 0x10 == 0, f"REQ not cleared: RSTSTAT={rs:#x}"
    await ReadOnly()
    assert int(dut.rst_req_o.value) == 0, "rst_req_o still high"
