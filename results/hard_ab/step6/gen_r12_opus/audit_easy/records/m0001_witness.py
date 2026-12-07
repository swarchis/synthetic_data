import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10
KEY = 0x000
CFG = 0x004
SR = 0x018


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
    await apb_write(dut, KEY, 0x5A5A)
    await apb_write(dut, CFG, 0x01)
    assert await apb_read(dut, CFG) == 0x01
    await ClockCycles(dut.PCLK, 2)
    # raise freeze_i before edge k and keep SR selected for reading
    await FallingEdge(dut.PCLK)
    dut.freeze_i.value = 1
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = SR
    await RisingEdge(dut.PCLK)  # edge k: freeze_i = 1 sampled
    await ReadOnly()
    v1 = int(dut.PRDATA.value)
    assert v1 & 0x80 == 0, f"FRZ visible one cycle too early, SR={v1:#x}"
    await RisingEdge(dut.PCLK)  # edge k+1: cycle ending at k+2 sees freeze_i of edge k
    await ReadOnly()
    v2 = int(dut.PRDATA.value)
    assert v2 & 0x80 == 0x80, f"FRZ not set two edges after freeze_i, SR={v2:#x}"
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0


@cocotb.test()
async def freeze_sync_latency(dut):
    await with_timeout(body(dut), 100, "us")
