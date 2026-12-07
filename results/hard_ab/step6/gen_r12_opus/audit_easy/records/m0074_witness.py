import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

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
    dut.PWDATA.value = 0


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
async def irq_masked_by_ier(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 2)
    # Bad key -> key violation -> IFR.KEYF = 1 (CFG.KRST = 0 after reset)
    await apb_write(dut, 0x000, 0x0001)
    ifr = await apb_read(dut, 0x024)
    assert ifr == 0x8, f"IFR={ifr:#x}"
    ier = await apb_read(dut, 0x020)
    assert ier == 0, f"IER={ier:#x}"
    # IER = 0, so IRQ must stay 0. Write to an unmapped address with data 0xF.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x100, 0xF
    for i in range(2):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        assert int(dut.IRQ.value) == 0, f"IRQ=1 with IER=0 (cycle {i})"
        await FallingEdge(dut.PCLK)
        dut.PENABLE.value = 1
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    for i in range(3):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        assert int(dut.IRQ.value) == 0, f"IRQ=1 with IER=0 (after, {i})"
