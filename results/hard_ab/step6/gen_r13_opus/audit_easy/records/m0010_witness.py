import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10
KEY, PRESC, STATUS, COUNT = 0x0, 0x8, 0x18, 0x1C
K_START, K_UNLOCK = 0x7A3C, 0x51C7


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
    await apb_write(dut, KEY, K_UNLOCK)
    await apb_write(dut, PRESC, 0)
    await ClockCycles(dut.PCLK, 3)
    st = await apb_read(dut, STATUS)
    assert st & 1 == 0, f"PVU still set: {st:#x}"
    await apb_write(dut, KEY, K_START)
    await ClockCycles(dut.PCLK, 20)
    c = await apb_read(dut, COUNT)
    # Divisor 1: every edge after START is a tick edge; at least 20 have passed.
    assert c <= 0xFFF - 20, f"COUNT={c:#x}: does not step on every edge with PDIV=0"
    assert c >= 0xFFF - 40, f"COUNT={c:#x}"


@cocotb.test()
async def divide_by_one(dut):
    await with_timeout(body(dut), 100, "us")
