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


async def apb_read(dut, addr, wdata=0):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    dut.PWDATA.value = wdata
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


@cocotb.test()
async def start_pattern_outside_key_write(dut):
    """A START pattern on PWDATA in a non-KEY access must not start the watchdog."""
    await start(dut)
    await ClockCycles(dut.PCLK, 3)
    st = await apb_read(dut, 0x018)
    assert st & 1 == 0, f"RUN set after reset: STATUS={st:#x}"
    # Read with START pattern on PWDATA (reads have no side effect)
    await apb_read(dut, 0x018, wdata=0xB007)
    # Write START pattern to INTEN (not KEY)
    await apb_write(dut, 0x028, 0xB007)
    dut.PWDATA.value = 0
    await ClockCycles(dut.PCLK, 2)
    st = await apb_read(dut, 0x018)
    assert st & 1 == 0, f"watchdog started without a START key: STATUS={st:#x}"
    ie = await apb_read(dut, 0x028)
    assert ie == 0x07, f"INTEN={ie:#x}"
