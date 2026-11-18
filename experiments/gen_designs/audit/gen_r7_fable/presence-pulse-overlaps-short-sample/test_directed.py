"""Directed test on golden: bus reset with ow_i held at 1 (no device), D = DIVOD/DIVSTD as given.
Logs, relative to the RESET acceptance edge a: pulldown release edge, edge at which STATUS.LINE (= F) returns to 1,
and STATUS at the short sample edge. Inputs change only after FallingEdge(PCLK)."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


async def step(dut, addr=4, write=None, ow=1):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PSEL.value = int(write is not None)
    dut.PENABLE.value = int(write is not None)
    dut.PWRITE.value = int(write is not None)
    dut.PWDATA.value = write or 0
    dut.ow_i.value = ow
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return int(dut.PRDATA.value), int(dut.ow_oe.value), int(dut.ow_o.value)


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0; dut.PWDATA.value = 0; dut.ow_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    for _ in range(3):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def run_reset(dut, od, div, presence_from=None, n=1000):
    await step(dut, 0x14, write=div)
    await step(dut, 0x18, write=div)
    await step(dut, 0x08, write=od | ((od ^ 15) << 4))
    await step(dut, 0x0C, write=0x1FFF)
    for _ in range(5):
        await step(dut)
    await step(dut, 0x00, write=1)          # edge a = 0
    release = line_up = end = None
    trace = {}
    prev_low = True
    for t in range(1, n):
        ow = 0 if presence_from is not None and presence_from <= t <= presence_from + 70 else 1
        s, oe, o = await step(dut, ow=ow)
        low = (oe, o) == (1, 0)
        trace[t] = (s & 1, (s >> 4) & 1, (s >> 5) & 1, (s >> 6) & 1)
        if release is None and oe == 1 and not low:
            pass
        if release is None and not low and prev_low and t > 5:
            release = t
        if release is not None and line_up is None and (s >> 4) & 1:
            line_up = t
        if not (s & 1) and end is None:
            end = t
            break
        prev_low = low
    return release, line_up, end, trace


@cocotb.test()
async def od_d0_vs_d1(dut):
    await start(dut)
    for od, div, short_tick in ((1, 0, 292), (1, 1, 292), (0, 0, 487)):
        release, line_up, end, tr = await run_reset(dut, od, div)
        short_edge = (short_tick + 1) * (div + 1)
        b, line, pres, sh = tr[short_edge]
        dut._log.info(f"OD={od} D={div}: release edge a+{release}, LINE back to 1 at a+{line_up}, "
                      f"short sample edge a+{short_edge}: after it BUSY={b} LINE={line} PRES={pres} SHORT={sh}; "
                      f"BUSY clears at a+{end}")
        if od == 1 and div == 0:
            assert (release, line_up, end) == (290, 293, 293) and sh == 1   # own release not yet in F -> short
        else:
            assert sh == 0 and b == 1


@cocotb.test()
async def presence_before_short_sample(dut):
    """Standard, D = 0: release edge a+480, short sample edge a+488 (end of tick 487)."""
    await start(dut)
    for pfrom in (484, 485, 486, 489):
        release, line_up, end, tr = await run_reset(dut, 0, 0, presence_from=pfrom)
        b, line, pres, sh = tr[488]
        dut._log.info(f"ow_i low from step a+{pfrom}: after a+488 BUSY={b} SHORT={sh} PRES={pres}; BUSY clears at a+{end}")
        if pfrom <= 485:
            assert sh == 1 and end == 488
        else:
            assert sh == 0 and b == 1 and tr[550][2] == 1
