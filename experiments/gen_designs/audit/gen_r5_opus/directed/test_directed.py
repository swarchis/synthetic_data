"""Directed checks on gen_r5_opus golden for the audited causes. Inputs change only after FallingEdge(PCLK)."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

CTRL, RIS, WMARK, LEVEL, TXDATA, IE, MIS, ID = 0x00, 0x2C, 0x18, 0x20, 0x24, 0x30, 0x34, 0x38


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, "ns").start())
    for s in ("PSEL", "PENABLE", "PWRITE", "PADDR", "PWDATA", "bclk_i", "fs_i", "sd_i", "PRESETn"):
        getattr(dut, s).value = 0
    for _ in range(2):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def wr(dut, a, d):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value, dut.PADDR.value, dut.PWDATA.value = 1, 0, 1, a, d
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def rd(dut, a):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value, dut.PADDR.value = 1, 0, 0, a
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, "ns")
    v = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return v


@cocotb.test()
async def prdata_gating_vs_sample_time(dut):
    """Spec 37: PRDATA = 0 while PSEL = 0. Sampling in the same step as the PSEL=0 write sees the old value."""
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PADDR.value = 1, ID
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    same_step = int(dut.PRDATA.value)
    await Timer(1, "ns")
    after = int(dut.PRDATA.value)
    dut._log.info("PRDATA same step as PSEL<=0: %#x; 1 ns later: %#x; PSEL=%d", same_step, after, int(dut.PSEL.value))
    assert same_step == 0x49325331   # stale: the write to PSEL has not been applied yet
    assert after == 0


@cocotb.test()
async def clkloss_after_reset_idle_bclk(dut):
    """Spec 45 (CLKTO reset 0x20), 287, 312: bclk idle since reset -> RIS.CLKLOSS sets at the 33rd PCLK edge."""
    await start(dut)
    # hold PSEL on RIS (setup phase only: no side effects) and log when bit 8 appears
    dut.PSEL.value, dut.PADDR.value = 1, RIS  # same falling edge at which PRESETn rose; k=1 is the first rising edge after
    first = None
    for k in range(1, 60):
        await RisingEdge(dut.PCLK)
        await Timer(1, "ns")
        v = int(dut.PRDATA.value)
        if first is None and (v >> 8) & 1:
            first = k
    dut.PSEL.value = 0
    dut._log.info("RIS.CLKLOSS first readable after PCLK rising edge #%s after PRESETn rose", first)
    assert first == 33


@cocotb.test()
async def clkloss_on_ctrl_write_after_idle(dut):
    """Spec 287: CTRL=0 early, long idle, then CLKTO=8 written -> CLKLOSS sets at once though bclk never ran."""
    await start(dut)
    await wr(dut, CTRL, 0)
    for _ in range(40):
        await FallingEdge(dut.PCLK)
    assert (await rd(dut, RIS)) >> 8 & 1 == 0
    await wr(dut, CTRL, 0x0803)
    v = await rd(dut, RIS)
    dut._log.info("RIS right after CTRL=0x0803 with bclk idle: %#x", v)
    assert (v >> 8) & 1 == 1
    # bclk starts: CLKLOST clears but the sticky RIS bit stays until W1C
    for _ in range(4):
        await FallingEdge(dut.PCLK)
        dut.bclk_i.value = 1
        for _ in range(4):
            await FallingEdge(dut.PCLK)
        dut.bclk_i.value = 0
        for _ in range(3):
            await FallingEdge(dut.PCLK)
    st = await rd(dut, 0x1C)
    v = await rd(dut, RIS)
    dut._log.info("after bclk runs: STATUS=%#x RIS=%#x", st, v)
    assert (st >> 13) & 1 == 0 and (v >> 8) & 1 == 1


@cocotb.test()
async def live_req_bits(dut):
    """Spec 304-305, 315: TXREQ = TXLVL <= TXWM; RXWM > 8 -> RXREQ = 0."""
    await start(dut)
    await wr(dut, CTRL, 0)  # no clock loss
    await wr(dut, WMARK, 0xFFFFFFFF)  # TXWM=15, RXWM=15
    await wr(dut, IE, 0xFFFFFFFF)
    a = (await rd(dut, RIS), await rd(dut, MIS))
    await wr(dut, TXDATA, 1)
    await wr(dut, WMARK, 0x0900)  # TXWM=0, RXWM=9
    b = (await rd(dut, LEVEL), await rd(dut, RIS))
    dut._log.info("WMARK=0xF0F: RIS=%#x MIS=%#x | WMARK=0x900 TXLVL=1: LEVEL=%#x RIS=%#x", *a, *b)
    assert a == (1, 1)
    assert b == (1, 0)
    await wr(dut, CTRL, 0xFFFF00FC)
    c = await rd(dut, CTRL)
    dut._log.info("CTRL after writing 0xFFFF00FC: %#x", c)
    assert c == 0
