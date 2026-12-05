import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10

CTRL, SR, EGR, CCMR0, CNT, CCR0 = 0x00, 0x08, 0x0C, 0x10, 0x24, 0x30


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
    # output mode, OCPE = 1; CCR0 = 1000, UG loads the active compare value
    await apb_write(dut, CCMR0, 0x08)
    await apb_write(dut, CCR0, 1000)
    await apb_write(dut, EGR, 0x01)
    # capture mode with CRST = 1, OCPE = 1
    await apb_write(dut, CCMR0, 0x0D)
    await apb_write(dut, CNT, 50)
    # software capture: capture + reinitialization (update event) on the same edge.
    # The active compare value takes CCR0 before the edge (1000).
    await apb_write(dut, EGR, 0x02)
    # back to output mode, OCPE = 1
    await apb_write(dut, CCMR0, 0x08)
    assert await apb_read(dut, CCR0) == 50
    await apb_write(dut, CNT, 0)
    await apb_write(dut, SR, 0x1FFF)
    assert (await apb_read(dut, SR)) & 0x2 == 0
    await apb_write(dut, CTRL, 0x01)
    await ClockCycles(dut.PCLK, 150)
    sr = await apb_read(dut, SR)
    cnt = await apb_read(dut, CNT)
    assert cnt < 900, f"cnt {cnt}"
    assert sr & 0x2 == 0, "CC0IF set: compare matched captured value, active compare value should be 1000"
    await ClockCycles(dut.PCLK, 1000)
    sr = await apb_read(dut, SR)
    assert sr & 0x2 == 0x2, "CC0IF should be set after CNT passed 1000"


@cocotb.test()
async def witness(dut):
    await with_timeout(body(dut), 100, "us")
