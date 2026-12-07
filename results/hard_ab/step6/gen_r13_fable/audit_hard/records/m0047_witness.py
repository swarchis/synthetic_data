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
    await apb_write(dut, 0x000, 0x3C96)      # UNLOCK
    await apb_write(dut, 0x010, 0x000)       # WIN = 0
    await ClockCycles(dut.PCLK, 10)
    win = await apb_read(dut, 0x010)
    assert (win >> 16) & 0xFFF == 0, f"WIN_ACT not loaded: {win:#x}"
    await apb_write(dut, 0x000, 0xA5E1)      # START
    st = await apb_read(dut, 0x018)
    assert st & 0x1 == 1 and (st >> 4) & 1 == 0, f"STATUS {st:#x}"
    # REFRESH write edge R; the next write (one idle cycle between) has write edge R+3
    await apb_write(dut, 0x000, 0x6D2B)
    await apb_write(dut, 0x020, 0x2)         # clear EARLY on the execution edge of the early refresh
    cap = await apb_read(dut, 0x02C)
    assert (cap >> 16) & 1 == 0, f"refresh was not early: RFCAP {cap:#x}"
    st = await apb_read(dut, 0x018)
    assert (st >> 3) & 1 == 0, f"refresh still pending: STATUS {st:#x}"
    cause = await apb_read(dut, 0x020)
    assert (cause >> 1) & 1 == 1, f"CAUSE.EARLY should stay 1 on set/clear collision, CAUSE={cause:#x}"


@cocotb.test()
async def early_set_wins_over_clear(dut):
    await with_timeout(body(dut), 10, "us")
