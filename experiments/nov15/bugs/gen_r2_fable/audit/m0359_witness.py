import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10

CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN, TXDATA = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
RXDATA, STATUS, WMARK, AUXOP, POLLCFG, POLLIVL, POLLTMO = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38
POLLSTAT, POLLTMR, ERRSTAT, RIS, IE, MIS, XCTRL, XSTAT = 0x3C, 0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58


async def start(dut):
    """Start the clock, drive inputs to idle, hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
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
    """One APB read; returns PRDATA (as int, or -1 if it has X/Z bits) sampled in the access cycle."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    v = dut.PRDATA.value
    value = int(v) if v.is_resolvable else -1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def peek(dut, addr):
    """PRDATA for addr without a read transfer (PRDATA is combinational)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    dut.PADDR.value = addr
    await ReadOnly()
    v = dut.PRDATA.value
    value = int(v) if v.is_resolvable else -1
    await FallingEdge(dut.PCLK)
    return value


async def wait_ris(dut, mask, limit=20000):
    for _ in range(limit):
        v = await peek(dut, RIS)
        if v >= 0 and (v & mask):
            return v
    assert False, f"RIS bit mask {mask:#x} never set"


async def wait_idle(dut, limit=20000):
    for _ in range(limit):
        v = await peek(dut, STATUS)
        if v >= 0 and not (v & 1):
            return v
    assert False, "operation never ended"


@cocotb.test()
async def xstat_resets_to_zero(dut):
    """XSTAT reset value is 0x00000000 and nothing sets it while idle."""
    await start(dut)
    await ClockCycles(dut.PCLK, 3)
    v = await apb_read(dut, XSTAT)
    assert v == 0, f"XSTAT after reset = {v:#x} (-1 means X/Z), expected 0"
    await ClockCycles(dut.PCLK, 10)
    v = await apb_read(dut, XSTAT)
    assert v == 0, f"XSTAT while idle = {v:#x}, expected 0"
