import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10

CTRL, SR, EGR, CCMR0, CCER, CNT, CCR0 = 0x00, 0x08, 0x0C, 0x10, 0x20, 0x24, 0x30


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
    # channel 0: capture mode, OCPE = 0, rising edges of pin 0, ICF = 0, CKD = 0
    await apb_write(dut, CCMR0, 0x01)
    await apb_write(dut, CCER, 0x1)
    await apb_write(dut, CNT, 77)
    await ClockCycles(dut.PCLK, 5)
    # pin 0 rises before edge R1; S0 = 1 after R2, F0 = 1 after R3,
    # rising pin edge in the cycle ending at R4 -> capture on R4 (CCR0 = 77).
    await FallingEdge(dut.PCLK)  # before R1
    dut.cap_i.value = 1
    await FallingEdge(dut.PCLK)  # before R2
    await FallingEdge(dut.PCLK)  # before R3
    await FallingEdge(dut.PCLK)  # before R4: setup cycle of CCMR0 write
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = CCMR0, 0x08  # output mode, OCPE = 1
    await FallingEdge(dut.PCLK)  # before R5: access cycle, write on R5
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    # OCPE was 0 before R5, so the active compare value took CCR0 (77) on R5.
    assert await apb_read(dut, CCR0) == 77
    await apb_write(dut, CNT, 60)
    await apb_write(dut, SR, 0x1FFF)
    assert (await apb_read(dut, SR)) & 0x2 == 0
    await apb_write(dut, CTRL, 0x01)
    await ClockCycles(dut.PCLK, 40)
    sr = await apb_read(dut, SR)
    assert sr & 0x2 == 0x2, "CC0IF not set: active compare value should be 77"


@cocotb.test()
async def witness(dut):
    await with_timeout(body(dut), 100, "us")
