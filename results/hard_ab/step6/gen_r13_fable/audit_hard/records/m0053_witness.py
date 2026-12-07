import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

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


async def body(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 2)
    await apb_write(dut, 0x000, 0x3C96)  # UNLOCK
    await apb_write(dut, 0x008, 0x0)     # DIV = 0 -> ratio 2
    await apb_write(dut, 0x00C, 0x000)   # RLD = 0
    await ClockCycles(dut.PCLK, 10)      # both loads complete while stopped
    st = await apb_read(dut, 0x018)
    assert (st >> 8) & 0xF == 0, "busy flags still set"
    assert (await apb_read(dut, 0x00C)) == 0x00000000
    assert ((await apb_read(dut, 0x008)) >> 16) & 0xF == 0
    await apb_write(dut, 0x000, 0xA5E1)  # START: CNT = 0, timeout on every tick
    await ClockCycles(dut.PCLK, 700)     # about 350 timeout events
    ev = await apb_read(dut, 0x030)
    nevt = (ev >> 8) & 0xFF
    assert nevt == 255, f"NEVT={nevt}, expected saturation at 255"
    cause = await apb_read(dut, 0x020)
    assert cause & 1 == 1, "CAUSE.TO not set"


@cocotb.test()
async def nevt_saturates(dut):
    await with_timeout(body(dut), 100, "ms")
