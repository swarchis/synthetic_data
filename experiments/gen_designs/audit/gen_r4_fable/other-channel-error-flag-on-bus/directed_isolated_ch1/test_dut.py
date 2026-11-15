# Directed: ch1 integration/recovery with one 9-cycle dominant pulse; print per-edge state.
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer
from cocotb.utils import get_sim_time

B = 0x100


def now():
    return int(get_sim_time("ns")) // 10


async def rd(dut, a):
    dut.PADDR.value = a
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def wr(dut, a, d):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1; dut.PENABLE.value = 0; dut.PWRITE.value = 1
    dut.PADDR.value = a; dut.PWDATA.value = d
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0


async def setup(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, "ns").start())
    dut.PSEL.value = 0; dut.PENABLE.value = 0; dut.PWRITE.value = 0
    dut.PADDR.value = 0; dut.PWDATA.value = 0; dut.can_rx_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def scenario(dut, tec, delay):
    await wr(dut, B + 0x00, 1)
    await wr(dut, B + 0x10, tec)
    await wr(dut, B + 0x00, 0)
    w = now()
    while now() < w + delay:
        await FallingEdge(dut.PCLK)
    n = now()
    dut.can_rx_i.value = 0
    for _ in range(9):
        await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    rows = []
    while now() < n + 130:
        await FallingEdge(dut.PCLK)
        e = await rd(dut, B + 0x10)
        s = await rd(dut, B + 0x08)
        rows.append((now() - n, (e >> 24) & 0x7F, (s >> 16) & 0xF, (s >> 7) & 1))
    first = next((r for r in rows if (tec >= 256 and r[1] >= 1) or (tec < 256 and r[2] == 1)), None)
    dut._log.info("tec=%d delay=%d (dominant edge at W+%d mod 9 = %d): first change at n+%s  row=%s",
                  tec, delay, delay + 3, (delay + 3) % 9, first[0] if first else None, first)
    return first[0] if first else None


@cocotb.test()
async def recovery_vs_integration(dut):
    await setup(dut)
    res = {}
    for tec in (256, 0):
        for delay in (30, 50, 31, 32, 33, 34, 35, 36, 37, 38):
            res[(tec, delay)] = await scenario(dut, tec, delay)
    dut._log.info("RESULT %s", res)
