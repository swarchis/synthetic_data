import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

SR = 0x08
SMCR = 0x44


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


@cocotb.test()
async def terr_is_sticky(dut):
    """A transition error sets TERR, which stays 1 until cleared."""
    await start(dut)
    await apb_write(dut, SMCR, 0b000001)  # encoder mode 1
    await ClockCycles(dut.PCLK, 4)
    assert (await apb_read(dut, SR) >> 6) & 1 == 0

    # both encoder pins change together: edges on pins 0 and 1 in the same cycle
    await FallingEdge(dut.PCLK)
    dut.cap_i.value = 0b0011
    await ClockCycles(dut.PCLK, 10)

    sr = await apb_read(dut, SR)
    assert (sr >> 6) & 1 == 1, f"TERR should stay 1 after a transition error, SR={sr:#x}"
    await ClockCycles(dut.PCLK, 10)
    sr = await apb_read(dut, SR)
    assert (sr >> 6) & 1 == 1, f"TERR should stay 1 until cleared, SR={sr:#x}"

    # a write-1 clear does clear it
    await apb_write(dut, SR, 1 << 6)
    sr = await apb_read(dut, SR)
    assert (sr >> 6) & 1 == 0, f"TERR should be cleared, SR={sr:#x}"
