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
    # Reset values: WIN_ACT = 0xFFF (window always open), RLD_ACT = 0xFFF,
    # ratio 8, so no timeout for ~32k cycles. Issue 300 accepted refreshes
    # without reading EVCNT.
    await apb_write(dut, 0x000, 0xA5E1)  # START
    for _ in range(300):
        await apb_write(dut, 0x000, 0x6D2B)  # REFRESH
        await ClockCycles(dut.PCLK, 4)       # past the execution edge
        st = await apb_read(dut, 0x018)
        assert (st >> 3) & 1 == 0, "RFPEND still set"
    ev = await apb_read(dut, 0x030)
    nref = ev & 0xFF
    nevt = (ev >> 8) & 0xFF
    assert nevt == 0, f"NEVT={nevt}, expected 0"
    assert nref == 255, f"NREF={nref}, expected saturation at 255"


@cocotb.test()
async def nref_saturates(dut):
    await with_timeout(body(dut), 100, "ms")
