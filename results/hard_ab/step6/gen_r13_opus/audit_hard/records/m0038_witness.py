import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10


class Ctr:
    def __init__(self):
        self.n = 0


async def count_edges(dut, ctr):
    while True:
        await RisingEdge(dut.PCLK)
        if int(dut.PRESETn.value) == 1:
            ctr.n += 1


async def start(dut, ctr):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.freeze_i.value = 0
    dut.PRESETn.value = 0
    cocotb.start_soon(count_edges(dut, ctr))
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def wait_after_edge(dut, ctr, n):
    """Return in the falling half of the cycle that starts with edge n."""
    # Called in a falling half-cycle; the counter is stable there.
    while ctr.n < n:
        await FallingEdge(dut.PCLK)
    assert ctr.n == n


async def write_at(dut, ctr, edge, addr, data):
    """APB write whose access phase completes on edge `edge`."""
    await wait_after_edge(dut, ctr, edge - 2)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    assert ctr.n == edge
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def peek(dut, addr):
    """Combinational PRDATA for addr in the current cycle (no transfer)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def body(dut):
    ctr = Ctr()
    await start(dut, ctr)
    S = 4
    await write_at(dut, ctr, S, 0x000, 0x7A3C)        # START; PDIV=7 -> D=128, ticks at S+128, S+256
    await write_at(dut, ctr, S + 2, 0x000, 0x51C7)    # UNLOCK
    await write_at(dut, ctr, S + 4, 0x010, 0x000)     # WINDOW holding = 0, WVU = 1
    st = await peek(dut, 0x18)
    assert st & 0x4, f"WVU expected 1, STATUS={st:#x}"
    # Edge S+128 is the first tick edge: WIN active becomes 0, COUNT 4095 -> 4094.
    # REFRESH judged on that edge with COUNT=4095 <= WIN=4095: accepted, RFP=1.
    await write_at(dut, ctr, S + 128, 0x000, 0xB4E2)
    st = await peek(dut, 0x18)
    assert st & 0x10, f"RFP expected 1, STATUS={st:#x}"
    assert (st & 0x4) == 0, f"WVU expected 0, STATUS={st:#x}"
    rf = await peek(dut, 0x2C)
    assert (rf >> 12) & 3 == 1, f"RFCAP={rf:#x}"
    assert int(dut.rst_req_o.value) == 0
    # Second REFRESH before the next tick: double refresh (RFP=1), DBLV=0 -> no violation.
    await write_at(dut, ctr, S + 130, 0x000, 0xB4E2)
    rf = await peek(dut, 0x2C)
    assert (rf >> 12) & 3 == 3, f"RFCAP={rf:#x}"
    fl = await peek(dut, 0x20)
    assert fl & 0x2, f"DRIF expected 1, IFLAG={fl:#x}"
    for _ in range(4):
        await ReadOnly()
        assert int(dut.rst_req_o.value) == 0, "double refresh with DBLV=0 must not request a reset"
        await FallingEdge(dut.PCLK)
    rc = await peek(dut, 0x28)
    assert rc == 0, f"RCAUSE={rc:#x}"


@cocotb.test()
async def double_refresh_after_window_shrinks(dut):
    await with_timeout(body(dut), 100, "us")
