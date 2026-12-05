import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.cap_i.value = 0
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


async def body(dut):
    await start(dut)
    await apb_write(dut, 0x2C, 1000)         # ARR = 1000
    await apb_write(dut, 0x50, 0x10)         # PSCIM = 1
    await apb_write(dut, 0x28, 1)            # PSC = 1 while CEN = 0: immediate load
    await apb_write(dut, 0x00, 0x1)          # CEN = 1
    dut.PADDR.value = 0x24                   # PRDATA shows CNT
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    c0 = int(dut.PRDATA.value)
    await ClockCycles(dut.PCLK, 40)
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    c1 = int(dut.PRDATA.value)
    assert c1 - c0 == 20, f"counter advanced {c1 - c0} in 40 cycles with prescaler 1 (expected 20)"


@cocotb.test()
async def immediate_prescaler_load(dut):
    await with_timeout(body(dut), 100, "us")
