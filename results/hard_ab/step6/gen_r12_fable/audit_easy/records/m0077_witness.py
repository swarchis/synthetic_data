import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

KEY = 0x000
INTFLAG = 0x024
INTEN = 0x028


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
async def irq_masked(dut):
    await start(dut)
    # invalid key: sets INTFLAG.KEYERR; INTEN stays 0
    await apb_write(dut, KEY, 0x1234)
    v = await apb_read(dut, INTFLAG)
    assert v & 0x2, f"KEYERR not set, INTFLAG={v:#x}"
    # idle bus (PSEL = 0) with all-ones write data: IRQ must stay 0, INTEN = 0
    await FallingEdge(dut.PCLK)
    dut.PWDATA.value = 0xFFFFFFFF
    for i in range(6):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        assert int(dut.IRQ.value) == 0, f"IRQ high while INTEN = 0 (cycle {i})"
    v = await apb_read(dut, INTEN)
    assert v == 0, f"INTEN changed to {v:#x}"
