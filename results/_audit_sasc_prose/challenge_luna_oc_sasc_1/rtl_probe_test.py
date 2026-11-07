"""Challenge probe (my code, not model code) for oc_sasc#1 in results/testgen_openai-gpt-6-luna_20261107-0815.

Replays the stimulus of the suite's two failing tests on the GOLDEN RTL with the suite's own cycle()
mechanics (sample 1 ns after each rising edge), keeps going for a long horizon past each failing
assertion's window, and records the baud generator internals. Settings come from env PROBE_DIV0/PROBE_DIV1.
Prints one PROBE line per test.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

DIV0 = int(os.environ.get("PROBE_DIV0", "1"))
DIV1 = int(os.environ.get("PROBE_DIV1", "0"))
HORIZON = int(os.environ.get("PROBE_HORIZON", "5000"))
S = {}


def v(sig):
    x = sig.value
    return int(x) if x.is_resolvable else None


async def cycle(dut):
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    if S.get("on"):
        S["br_clr"].add(v(dut.brg.br_clr))
        S["br_cnt"].add(v(dut.brg.br_cnt))
        S["rises"] += int(v(dut.brg.br_clr) == 1 and S["prev"] == 0)
        S["prev"] = v(dut.brg.br_clr)
        S["x4"] += int(v(dut.brg.sio_ce_x4) == 1)
        S["ce"] += int(v(dut.brg.sio_ce) == 1)
        S["empty_r"].add(v(dut.u0.txf_empty_r))


async def start(dut, div0, div1):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    dut.div0.value = div0
    dut.div1.value = div1
    dut.loop.value = 0
    dut.rxd_i.value = 1
    dut.cts_i.value = 0
    dut.din_i.value = 0
    dut.we_i.value = 0
    dut.re_i.value = 0
    dut.rst.value = 0
    for _ in range(8):
        await cycle(dut)
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await cycle(dut)
    S.clear()
    S.update(on=True, br_clr=set(), br_cnt=set(), rises=0, prev=v(dut.brg.br_clr), x4=0, ce=0, empty_r=set())


async def push_byte(dut, value):
    dut.din_i.value = value
    dut.we_i.value = 1
    await cycle(dut)
    dut.we_i.value = 0
    await cycle(dut)


def report(dut, name, extra):
    info = dict(div0=DIV0, div1=DIV1, horizon=HORIZON, br_clr_values=sorted(S["br_clr"], key=str),
                br_cnt_values=sorted(S["br_cnt"], key=str)[:6], br_clr_rises=S["rises"],
                sio_ce_x4_pulses=S["x4"], sio_ce_pulses=S["ce"], txf_empty_r_values=sorted(S["empty_r"], key=str), **extra)
    dut._log.info(f"PROBE {name}: {info}")


@cocotb.test()
async def replay_test1(dut):
    await start(dut, DIV0, DIV1)
    ok = [v(dut.txd_o) == 1, v(dut.empty_o) == 1, v(dut.full_o) == 0]
    dut.cts_i.value = 1
    await push_byte(dut, 0xA6)
    for _ in range(100):
        await cycle(dut)
        ok.append(v(dut.txd_o) == 1)
    dut.cts_i.value = 0
    found = None
    for k in range(100 + HORIZON):
        await cycle(dut)
        if v(dut.txd_o) == 0:
            found = k
            break
    report(dut, "reset_and_transmit_frame", dict(checks_before_line69_pass=all(ok), txd0_at_iteration=found,
                                                 line69_passes=found is not None and found < 100))


@cocotb.test()
async def replay_test2(dut):
    await start(dut, DIV0, DIV1)
    dut.cts_i.value = 1
    for value in (0x11, 0x22, 0x33, 0x44):
        await push_byte(dut, value)
    ok = [v(dut.full_o) == 1, v(dut.txd_o) == 1]
    for _ in range(80):
        await cycle(dut)
        ok += [v(dut.full_o) == 1, v(dut.txd_o) == 1]
    dut.cts_i.value = 0
    found = None
    for k in range(120 + HORIZON):
        await cycle(dut)
        if v(dut.full_o) == 0:
            found = k
            break
    report(dut, "transmit_fifo_full_and_cts", dict(checks_before_line118_pass=all(ok), full0_at_iteration=found,
                                                   line118_passes=found is not None and found < 120))
