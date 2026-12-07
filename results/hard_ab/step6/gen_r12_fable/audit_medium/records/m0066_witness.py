import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, PRESC, RELOAD, COUNT, RSTSTAT = 0x000, 0x008, 0x00C, 0x01C, 0x020
# W1C data written on the timeout edge: REQ (bit 4)
CLR_DATA = 0x10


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
async def timeout_beats_rststat_clear(dut):
    """A timeout on the same edge as an RSTSTAT W1C write: the event has priority."""
    await start(dut)
    await apb_write(dut, KEY, 0x0C5A)       # UNLOCK
    await apb_write(dut, PRESC, 0x00)       # DIV = 0: every cycle is a tick
    await apb_write(dut, RELOAD, 40)
    await ClockCycles(dut.PCLK, 10)
    await apb_write(dut, KEY, 0xB007)       # START
    await apb_write(dut, KEY, 0x0C5A)       # UNLOCK again (timer reloaded)
    # bus idle with PADDR = COUNT; find the cycle in which CNT = 2
    dut.PADDR.value = COUNT
    found = False
    for _ in range(80):
        await FallingEdge(dut.PCLK)
        await ReadOnly()
        if int(dut.PRDATA.value) == 2:
            found = True
            break
    assert found, "COUNT never reached 2"
    await FallingEdge(dut.PCLK)             # cycle with CNT = 1: setup phase
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = RSTSTAT, CLR_DATA
    await FallingEdge(dut.PCLK)             # cycle with CNT = 0: access phase
    dut.PENABLE.value = 1
    await ReadOnly()
    assert int(dut.rst_req_o.value) == 0, "no reset event yet"
    await RisingEdge(dut.PCLK)              # write edge = timeout edge
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    await ReadOnly()
    assert int(dut.rst_req_o.value) == 1, "timeout must raise the request despite the REQ clear write"
    st = await apb_read(dut, RSTSTAT)
    assert st & 0x1 == 0x1, f"TOF must be set after timeout, RSTSTAT={st:#x}"
    assert st & 0x10 == 0x10, f"REQ must be set after timeout, RSTSTAT={st:#x}"
