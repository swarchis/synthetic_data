"""Challenger probe (not model code). On the golden RTL, run the model's own initialize() and enqueue()
(copied verbatim from oc_sasc#6) and log the baud generator's internal state every cycle, from the first
reset edge on. Shows when the stage 2 done flag (brg.br_clr) goes high and whether it ever falls again,
and counts oversampling ticks, bit ticks, frame starts (u0.load_e), txd_o toggles and rts_o after reset.
Internal names are used only here, by the checker, never by the suite under audit."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10


# ---- verbatim from the model's suite (oc_sasc#6) ----
async def initialize(dut):
    """Start the clock, reset the design, and select internal loopback."""
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())

    dut.div0.value = 0
    dut.div1.value = 0
    dut.loop.value = 1
    dut.rxd_i.value = 1
    dut.cts_i.value = 0
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    dut.rst.value = 0

    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")


async def enqueue(dut, value):
    await FallingEdge(dut.clk)
    dut.din_i.value = value
    dut.we_i.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    dut.we_i.value = 0
# ---- end verbatim ----


def v(sig):
    s = sig.value
    return int(s) if s.is_resolvable else "x"


def snap(dut):
    b, u = dut.brg, dut.u0
    return (f"rst={v(dut.rst)} ps={v(b.ps)} ps_clr={v(b.ps_clr)} br_cnt={v(b.br_cnt)} br_clr={v(b.br_clr)} "
            f"x4_r={v(b.sio_ce_x4_r)} x4_t={v(b.sio_ce_x4_t)} x4={v(b.sio_ce_x4)} cnt={v(b.cnt)} "
            f"ce_r={v(b.sio_ce_r)} ce={v(b.sio_ce)} txd={v(dut.txd_o)} full={v(dut.full_o)} rts={v(dut.rts_o)}")


async def monitor(dut, log, stats, n):
    for k in range(n):
        await RisingEdge(dut.clk)
        await Timer(1, unit="ns")
        log.append(f"cyc{k:4d} " + snap(dut))
        if v(dut.rst) == 1:
            b, u = dut.brg, dut.u0
            stats["x4"] += v(b.sio_ce_x4) == 1
            stats["ce"] += v(b.sio_ce) == 1
            stats["br_clr_low"] += v(b.br_clr) == 0
            stats["load_e"] += v(u.load_e) == 1
            stats["rts"] = max(stats["rts"], v(dut.rts_o) if v(dut.rts_o) != "x" else 0)
            t = v(dut.txd_o)
            stats["txd_toggles"] += t != stats["last_txd"]
            stats["last_txd"] = t


async def run(dut, label, cts_hold):
    log = []
    stats = dict(x4=0, ce=0, br_clr_low=0, load_e=0, rts=0, txd_toggles=0, last_txd=1)
    cocotb.start_soon(monitor(dut, log, stats, 3300))
    await initialize(dut)
    if cts_hold:
        dut.cts_i.value = 1
    for val in (0x00, 0xA5, 0x3C, 0xFF) if cts_hold else (0x12, 0x80, 0x5A, 0xE7):
        await enqueue(dut, val)
    if cts_hold:
        await ClockCycles(dut.clk, 100)
        dut.cts_i.value = 0
    await ClockCycles(dut.clk, 3100)
    for line in log[:14]:
        dut._log.info(f"PROBE {label} {line}")
    dut._log.info(f"PROBE {label} ... last: {log[-1]}")
    dut._log.info(f"PROBE {label} TOTALS after reset release ({len(log)} cycles logged): oversampling ticks="
                  f"{stats['x4']} bit ticks={stats['ce']} cycles with br_clr=0: {stats['br_clr_low']} "
                  f"frame starts={stats['load_e']} txd_o toggles={stats['txd_toggles']} rts_o ever 1={stats['rts']}")


@cocotb.test()
async def probe_test1_sequence(dut):
    await run(dut, "T1(cts held, div0=0 div1=0)", True)


@cocotb.test()
async def probe_test2_sequence(dut):
    await run(dut, "T2(div0=0 div1=0)", False)
