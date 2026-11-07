"""Audit probe (auditor-written, not model code) for oc_sasc#1 in
results/testgen_openai-gpt-6-luna_20261107-0815.

Replays the stimulus of the two failing tests up to their first failing assertion, on the golden RTL,
and records the baud generator internals each cycle (sampled 1 ns after each rising edge, like the suite):
brg.br_clr (prose: "stage 2 done" flag), brg.sio_ce_x4 (oversampling tick), brg.sio_ce (bit tick),
u0.txf_empty_r (prose: transmitter's empty snapshot), txd_o, full_o.

probe_a / probe_b: the suite's own settings (div0=1, div1=0).
probe_c / probe_d: identical stimulus with div1=1, to show the suite's wait windows suffice when ticks exist.
"""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, FallingEdge, Timer

TRACE = []


def val(sig):
    v = sig.value
    return int(v) if v.is_resolvable else None


async def cycle(dut):
    await RisingEdge(dut.clk)
    await Timer(1, unit="ns")
    TRACE.append(dict(
        rst=val(dut.rst), cts=val(dut.cts_i),
        br_clr=val(dut.brg.br_clr), x4=val(dut.brg.sio_ce_x4), ce=val(dut.brg.sio_ce),
        empty_r=val(dut.u0.txf_empty_r), txd=val(dut.txd_o), full=val(dut.full_o)))


# start() and push_byte() copied verbatim from the suite (only the trace hook in cycle() differs)
async def start(dut, div0=1, div1=0, loop=0):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    dut.div0.value = div0
    dut.div1.value = div1
    dut.loop.value = loop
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


async def push_byte(dut, value):
    dut.din_i.value = value
    dut.we_i.value = 1
    await cycle(dut)
    dut.we_i.value = 0
    await cycle(dut)


def summary(dut, label, post):
    """post: samples taken after reset release."""
    rises = sum(1 for a, b in zip(post, post[1:]) if a["br_clr"] == 0 and b["br_clr"] == 1)
    x4 = [k for k, s in enumerate(post) if s["x4"] == 1]
    ce = [k for k, s in enumerate(post) if s["ce"] == 1]
    info = dict(
        cycles_after_reset=len(post),
        br_clr_values=sorted({s["br_clr"] for s in post}, key=str),
        br_clr_rises=rises,
        oversampling_ticks=len(x4), bit_ticks=len(ce),
        bit_tick_spacing=sorted({b - a for a, b in zip(ce, ce[1:])}),
        txf_empty_r_values=sorted({s["empty_r"] for s in post}, key=str),
        txd_o_values=sorted({s["txd"] for s in post}, key=str),
        full_o_values=sorted({s["full"] for s in post}, key=str))
    dut._log.info(f"PROBE {label}: {info}")
    return info


async def replay_test1(dut, div1):
    """reset_and_transmit_frame up to its first failing assertion (suite line 69)."""
    TRACE.clear()
    await start(dut, div0=1, div1=div1)
    n_reset = len(TRACE) - 1          # samples up to and including the last reset-low edge
    dut.cts_i.value = 1
    await push_byte(dut, 0xA6)
    for _ in range(100):
        await cycle(dut)
    dut.cts_i.value = 0
    mark = len(TRACE)
    found_at = None
    for k in range(100):
        await cycle(dut)
        if TRACE[-1]["txd"] == 0:
            found_at = k
            break
    return TRACE[n_reset:], found_at, mark


async def replay_test2(dut, div1):
    """transmit_fifo_full_and_cts up to its first failing assertion (suite line 118)."""
    TRACE.clear()
    await start(dut, div0=1, div1=div1)
    n_reset = len(TRACE) - 1
    dut.cts_i.value = 1
    for value in (0x11, 0x22, 0x33, 0x44):
        await push_byte(dut, value)
    full_after_writes = val(dut.full_o)
    for _ in range(80):
        await cycle(dut)
    dut.cts_i.value = 0
    not_full_at = None
    for k in range(120):
        await cycle(dut)
        if TRACE[-1]["full"] == 0:
            not_full_at = k
            break
    return TRACE[n_reset:], not_full_at, full_after_writes


@cocotb.test()
async def probe_a(dut):
    post, found_at, _ = await replay_test1(dut, div1=0)
    info = summary(dut, "test1 replay div0=1 div1=0", post)
    dut._log.info(f"PROBE test1 div1=0: txd_o==0 seen in the 100-cycle window at iteration {found_at}")
    assert info["br_clr_values"] == [1] and info["br_clr_rises"] == 0
    assert info["oversampling_ticks"] == 0 and info["bit_ticks"] == 0
    assert info["txf_empty_r_values"] == [1] and info["txd_o_values"] == [1]
    assert found_at is None


@cocotb.test()
async def probe_b(dut):
    post, not_full_at, full_after_writes = await replay_test2(dut, div1=0)
    info = summary(dut, "test2 replay div0=1 div1=0", post)
    dut._log.info(f"PROBE test2 div1=0: full_o after 4 writes={full_after_writes}; "
                  f"full_o==0 seen in the 120-cycle window at iteration {not_full_at}")
    assert info["br_clr_values"] == [1] and info["br_clr_rises"] == 0
    assert info["oversampling_ticks"] == 0 and info["bit_ticks"] == 0
    assert full_after_writes == 1 and not_full_at is None


@cocotb.test()
async def probe_c(dut):
    post, found_at, _ = await replay_test1(dut, div1=1)
    summary(dut, "test1 replay div0=1 div1=1", post)
    dut._log.info(f"PROBE test1 div1=1: txd_o==0 seen in the 100-cycle window at iteration {found_at}")
    assert found_at is not None


@cocotb.test()
async def probe_d(dut):
    post, not_full_at, full_after_writes = await replay_test2(dut, div1=1)
    summary(dut, "test2 replay div0=1 div1=1", post)
    dut._log.info(f"PROBE test2 div1=1: full_o after 4 writes={full_after_writes}; "
                  f"full_o==0 seen in the 120-cycle window at iteration {not_full_at}")
    assert not_full_at is not None
