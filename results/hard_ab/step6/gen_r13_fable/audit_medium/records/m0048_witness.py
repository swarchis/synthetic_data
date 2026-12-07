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


async def body(dut):
    await start(dut)
    await apb_write(dut, 0x000, 0x3C96)  # UNLOCK
    await apb_write(dut, 0x00C, 0x000)  # RELOAD = 0 (loads while RUN = 0)
    await ClockCycles(dut.PCLK, 8)
    await apb_write(dut, 0x000, 0xA5E1)  # START; default ratio 8
    await ClockCycles(dut.PCLK, 40)  # several timeout events: TO and MULT set

    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x020
    await ReadOnly()
    cause = int(dut.PRDATA.value)
    assert cause & 0x5 == 0x5, f"expected TO and MULT set before test: CAUSE={cause:#x}"

    # Watch PSC (combinational PRDATA on COUNT) to find the cycle before a tick.
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x01C
    found = False
    for _ in range(40):
        await ReadOnly()
        val = int(dut.PRDATA.value)
        psc = (val >> 16) & 0xFF
        cnt = val & 0xFFF
        await FallingEdge(dut.PCLK)
        if psc == 5:
            found = True
            break
    assert found, "PSC never observed at 5"
    assert cnt == 0, f"CNT expected 0 with RELOAD 0, got {cnt}"
    # Now in the cycle with PSC = 6: setup cycle ends at the edge with PSC 6,
    # access cycle ends at the edge with PSC 7 before it -> tick edge, timeout.
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = 0x020, 0x4  # clear MULT
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)  # write edge == timeout event edge
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    await ReadOnly()
    cause = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x01C
    await ReadOnly()
    psc_after = (int(dut.PRDATA.value) >> 16) & 0xFF
    assert psc_after == 1, f"write edge was not a tick edge (PSC={psc_after})"
    assert cause & 0x1, f"CAUSE.TO expected 1: CAUSE={cause:#x}"
    assert cause & 0x4, (
        f"CAUSE.MULT must stay 1 when a reset event and a clearing write share an edge: CAUSE={cause:#x}"
    )


@cocotb.test()
async def mult_collision(dut):
    await with_timeout(body(dut), 20, "us")
