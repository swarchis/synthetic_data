import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY, PRESC, RELOAD, WINDOW, STATUS, COUNT, RSTSTAT = 0x0, 0x8, 0xC, 0x10, 0x18, 0x1C, 0x20
UNLOCK, START, REFRESH = 0x0C5A, 0xB007, 0xFEED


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


async def peek(dut, addr):
    """Combinational read in the current cycle (call after a FallingEdge)."""
    dut.PADDR.value = addr
    await ReadOnly()
    v = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    return v


async def wait_status(dut, mask, val, limit=3000):
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = STATUS
        await ReadOnly()
        if (int(dut.PRDATA.value) & mask) == val:
            return
    assert False, "timeout waiting for status"


@cocotb.test()
async def window_boundary(dut):
    await start(dut)
    await apb_write(dut, KEY, UNLOCK)
    await apb_write(dut, PRESC, 0xFF)
    await apb_write(dut, RELOAD, 0x101)
    await apb_write(dut, WINDOW, 0x100)
    # wait until PRESC and RELOAD have been applied (PBUSY, RBUSY clear)
    await wait_status(dut, 0x30, 0x00)
    await apb_write(dut, KEY, START)
    # wait for the load (RUN=1, PEND=0, WBUSY=0); WINDOW is applied there
    await wait_status(dut, 0x45, 0x01)
    await FallingEdge(dut.PCLK)
    c = await peek(dut, COUNT)
    assert c == 0x101, f"COUNT = {c:#x}"
    s = await peek(dut, STATUS)
    assert (s >> 8) & 1 == 0, f"WOPEN set with CNT=0x101 > WIN=0x100 (STATUS={s:#x})"
    assert int(dut.rst_req_o.value) == 0
    await apb_write(dut, KEY, REFRESH)
    dut.PADDR.value = RSTSTAT
    await ReadOnly()
    r = int(dut.PRDATA.value)
    assert r & 0x2, f"early refresh not flagged: RSTSTAT={r:#x}"
    assert int(dut.rst_req_o.value) == 1, "rst_req_o not raised by early refresh"
