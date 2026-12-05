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
async def trigger_start_beats_one_pulse_stop(dut):
    """SMS = 110, OPM = 1: a TG write in the cycle of the last wrap keeps CEN = 1."""
    await start(dut)
    await apb_write(dut, 0x44, 0x6)   # SMCR: SMS = 110 (trigger mode)
    await apb_write(dut, 0x2C, 5)     # ARR = 5, ARPE = 0, PSC = 0, RCR = 0

    # CTRL write: CEN = 1, OPM = 1, edge-aligned up counting. Its edge is E0.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x00, 0x9
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)        # E0: CEN becomes 1, CNT = 0
    await FallingEdge(dut.PCLK)       # inside cycle E0..E1
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0

    # Steps at E1..E5 bring CNT to 5; the step at E6 is an overflow with REP = 0
    # (a last wrap). Make the cycle E5..E6 the access cycle of a TG write.
    for _ in range(4):
        await FallingEdge(dut.PCLK)   # ends inside cycle E4..E5
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x0C, 0x20   # EGR: TG
    await FallingEdge(dut.PCLK)       # inside cycle E5..E6
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)        # E6: last wrap and trigger event
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0

    ctrl = await apb_read(dut, 0x00)
    assert ctrl & 1 == 1, "CEN should stay 1: trigger start has priority over one-pulse stop (CTRL=%#x)" % ctrl
    c1 = await apb_read(dut, 0x24)
    c2 = await apb_read(dut, 0x24)
    assert c1 != c2, "counter should keep counting after the trigger start (CNT %d, %d)" % (c1, c2)
