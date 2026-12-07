import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10
KEY = 0x000
WINDOW = 0x010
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
async def reset_event_wins_over_req_clear(dut):
    """Early refresh and a CAUSE write clearing REQ on the same edge: REQ is 1 after the edge."""
    await start(dut)
    await apb_write(dut, KEY, 0x3C96)  # UNLOCK
    await apb_write(dut, WINDOW, 0)  # WIN_ACT = 0: window closed while CNT > 0
    await ClockCycles(dut.PCLK, 8)
    v, _ = await apb_read(dut, WINDOW)
    assert (v >> 16) & 0xFFF == 0, f"WIN_ACT {v:#x}"
    await apb_write(dut, KEY, 0xA5E1)  # START, CNT = 0xFFF
    # REFRESH write edge R; its execution edge R+3 is an early refresh (reset event).
    await apb_write(dut, KEY, 0x6D2B)
    # Next write edge is R+3: write 1 to REQ on it.
    after, req = await apb_write(dut, CAUSE, 0x8)
    assert after & 0x2 == 0x2, f"CAUSE.EARLY not set: {after:#x}"
    assert after & 0x8 == 0x8, f"CAUSE.REQ cleared despite same-edge reset event: CAUSE={after:#x}"
    assert req == 1, "rst_req_o is 0 after same-edge reset event and REQ clear"
    await ClockCycles(dut.PCLK, 3)
    await ReadOnly()
    assert int(dut.rst_req_o.value) == 1, "rst_req_o dropped"
