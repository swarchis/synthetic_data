import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY = 0x000
PRESC = 0x008
RELOAD = 0x00C
CAUSE = 0x020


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
    """APB write; returns PRDATA and rst_req_o sampled just after the write edge."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    after = int(dut.PRDATA.value)
    req = int(dut.rst_req_o.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    return after, req


async def apb_read(dut, addr):
    """APB read; returns (value returned, PRDATA just after the read edge)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    after = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value, after


@cocotb.test()
async def timeout_wins_over_to_clear(dut):
    """Timeout event and a CAUSE write clearing TO on the same edge: TO is 1 after the edge."""
    await start(dut)
    await apb_write(dut, KEY, 0x3C96)  # UNLOCK
    await apb_write(dut, PRESC, 1)  # ratio 3
    await ClockCycles(dut.PCLK, 8)
    await apb_write(dut, RELOAD, 0)  # RLD_ACT = 0
    await ClockCycles(dut.PCLK, 8)
    v, _ = await apb_read(dut, PRESC)
    assert (v >> 16) & 0xF == 1, f"DIV_ACT {v:#x}"
    v, _ = await apb_read(dut, RELOAD)
    assert (v >> 16) & 0xFFF == 0, f"RLD_ACT {v:#x}"
    # START at edge S: CNT = 0, PSC = 0. Tick edges (timeouts) at S+3, S+6, ...
    after, _ = await apb_write(dut, KEY, 0xA5E1)
    # Next write edge is S+3, a timeout event; write 1 to TO on it.
    after, _ = await apb_write(dut, CAUSE, 0x1)
    assert after & 0x1 == 1, f"CAUSE.TO cleared despite same-edge timeout: CAUSE={after:#x}"
