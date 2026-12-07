import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, with_timeout

CLK_NS = 10

A_KEY = 0x000
A_PRESC = 0x008
A_WINDOW = 0x010
A_STATUS = 0x018
A_COUNT = 0x01C
A_IFLAG = 0x020
A_RCAUSE = 0x028
A_RFCAP = 0x02C

K_START = 0x7A3C
K_UNLOCK = 0x51C7
K_REFRESH = 0xB4E2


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
    """Setup on next falling edge, access on the following; returns right after the write edge."""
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
    # Divisor 4 (PDIV = 2); RUN = 0 so it transfers on the next edge.
    await apb_write(dut, A_KEY, K_UNLOCK)
    await apb_write(dut, A_PRESC, 2)
    await ClockCycles(dut.PCLK, 2)
    st = await apb_read(dut, A_STATUS)
    assert st & 1 == 0, f"PVU still set: {st:#x}"
    await apb_write(dut, A_KEY, K_START)
    await apb_write(dut, A_KEY, K_UNLOCK)

    # Find a tick edge by watching COUNT (PRDATA is combinational, bus idle).
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A_COUNT
    await ReadOnly()
    prev = int(dut.PRDATA.value)
    changed = False
    for _ in range(20):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        cur = int(dut.PRDATA.value)
        if cur != prev:
            changed = True
            break
    assert changed, "COUNT never changed"
    # Now just after tick edge T0. Tick edges are T0 + 4k.
    await ClockCycles(dut.PCLK, 3)  # at rising edge T0+3
    # WINDOW write edge T0+5 -> WVU=1, transfer on the next tick edge T0+8.
    await apb_write(dut, A_WINDOW, 0)
    # Write edge T0+8 (tick edge and WIN transfer edge). Judged with
    # active WIN = 0xFFF -> accepted refresh; RFP becomes 1, and the active
    # WIN becomes 0 on the same edge, so COUNT is now above the active WIN.
    await apb_write(dut, A_KEY, K_REFRESH)
    # Second refresh: write edge T0+11, before the next tick edge T0+12.
    await apb_write(dut, A_KEY, K_REFRESH)

    st = await apb_read(dut, A_STATUS)
    cap = await apb_read(dut, A_RFCAP)
    iflag = await apb_read(dut, A_IFLAG)
    rc = await apb_read(dut, A_RCAUSE)
    dut._log.info(f"STATUS={st:#x} RFCAP={cap:#x} IFLAG={iflag:#x} RCAUSE={rc:#x}")
    assert (st >> 2) & 1 == 0, f"WVU should be clear after transfer: {st:#x}"
    assert (iflag >> 1) & 1 == 1, f"DRIF should be set by the double refresh: {iflag:#x}"
    res = (cap >> 12) & 3
    assert res == 3, f"RFCAP.RES should be 3 (double refresh), got {res} (RFCAP={cap:#x})"
    assert rc == 0, f"No violation expected (DBLV=0): RCAUSE={rc:#x}"


@cocotb.test()
async def double_refresh_while_count_above_window(dut):
    await with_timeout(body(dut), 100, "us")
