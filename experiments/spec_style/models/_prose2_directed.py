"""HELPER, not a reader model. Directed RTL checks of a spec gap that the random stimulus of
check_model_sasc.py never reaches: the width of the transmit and receive bit counters.

A 1-cycle reset pulse placed so that a bit tick (TX) or a sample strobe (RX) falls in the cycle right
after it, while a frame is in flight, pushes a bit counter past its reset value (busy / receiving are
one-cycle-late copies and still say "busy" in that cycle). What follows depends on the counter width.
Each scenario compares the RTL every cycle (from cycle 17, as the harness does) with prose2.py and with
_prose2_alt_readings.py variants, and logs the RTL's internal bit counters.

  cd <repo> && docker run --rm --network none -e PYTHONPATH=/work/experiments/spec_style/models \
      -v "$(pwd)":/work -w /work/experiments/spec_style rtl-env make -f Makefile.check_sasc \
      SIM_BUILD=/tmp/sb_dir COCOTB_TEST_MODULES=_prose2_directed COCOTB_RESULTS_FILE=/tmp/r.xml
"""
import importlib.util
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

HERE = os.path.dirname(os.path.abspath(__file__))
OUTS = ("txd_o", "rts_o", "full_o", "empty_o", "dout_o")
NAMES = ("div0", "div1", "loop", "rxd_i", "cts_i", "din_i", "we_i", "re_i")
VARIANTS = ("cnt_unbounded",)


def _load(fname, alt):
    os.environ["PROSE2_ALT"] = alt
    spec = importlib.util.spec_from_file_location(f"dm_{fname[:-3]}_{alt or 'base'}", os.path.join(HERE, fname))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Model()


def _val(h):
    v = h.value
    return int(v) if v.is_resolvable else None


def _internals(dut):
    b, u = dut.brg, dut.u0
    return {"cnt": _val(b.cnt), "sio_ce_r": _val(b.sio_ce_r), "sio_ce": _val(b.sio_ce),
            "tx_bit_cnt": _val(u.tx_bit_cnt), "shift_en": _val(u.shift_en),
            "rx_bit_cnt": _val(u.rx_bit_cnt), "rx_go": _val(u.rx_go),
            "r1": _val(u.rx_sio_ce_r1), "r2": _val(u.rx_sio_ce_r2), "rx_sio_ce": _val(u.rx_sio_ce)}


async def _scenario(dut, ctl, ncyc):
    clk = cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    models = {"prose2": _load("prose2.py", "")}
    for a in VARIANTS:
        models[a] = _load("_prose2_alt_readings.py", a)
    inp = dict(div0=1, div1=1, loop=1, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0)
    mism = {k: 0 for k in models}
    first = {k: [] for k in models}
    trace = []
    for k in NAMES:
        getattr(dut, k).value = inp[k]
    dut.rst.value = 0
    for m in models.values():
        m.areset()
    await FallingEdge(dut.clk)
    for cyc in range(ncyc):
        x = _internals(dut)
        rst = ctl(cyc, x, inp)
        for k in NAMES:
            getattr(dut, k).value = inp[k]
        dut.rst.value = rst
        if not rst:
            for m in models.values():
                m.areset()
        await Timer(1, "ns")
        rtl = {k: _val(getattr(dut, k)) for k in OUTS}
        if cyc > 16:
            for name, m in models.items():
                o = m.outputs()
                for k in OUTS:
                    if o[k] is not None and o[k] != rtl[k]:
                        mism[name] += 1
                        if len(first[name]) < 5:
                            first[name].append(f"cycle {cyc}: {k} rtl={rtl[k]} model={o[k]}")
        trace.append((cyc, rst, x, rtl))
        await RisingEdge(dut.clk)
        for m in models.values():
            m.edge(rst, dict(inp))
        await FallingEdge(dut.clk)
    clk.cancel()
    return mism, first, trace


def _report(dut, tag, fired, mism, first, trace, key):
    log = dut._log
    log.info(f"[{tag}] 1-cycle reset in cycle {fired}")
    seq, last = [], None
    for cyc, rst, x, rtl in trace:
        if fired is not None and cyc >= fired and x[key] != last:
            seq.append(f"{cyc}:{x[key]}")
            last = x[key]
    log.info(f"[{tag}] RTL {key} (cycle:value at each change from the pulse on): {' '.join(seq[:40])}")
    tx, last = [], None
    for cyc, rst, x, rtl in trace:
        if fired is not None and cyc >= fired - 30 and rtl["txd_o"] != last:
            tx.append(f"{cyc}:{rtl['txd_o']}")
            last = rtl["txd_o"]
    log.info(f"[{tag}] RTL txd_o (cycle:value at each change, from 30 cycles before the pulse): {' '.join(tx[:40])}")
    for name in mism:
        log.info(f"[{tag}] DIRECTED {name}: {mism[name]} mismatches; first: {first[name]}")


@cocotb.test()
async def tx_counter_past_9(dut):
    st = {"fired": None}

    def ctl(cyc, x, inp):
        inp["we_i"] = 0
        if cyc < 8:
            return 0
        if cyc == 20:                             # the frame to interrupt
            inp["we_i"], inp["din_i"] = 1, 0x00
        if st["fired"] is not None and cyc == st["fired"] + 3:
            inp["we_i"], inp["din_i"] = 1, 0xC3   # queued after the pulse (the pulse empties the FIFO)
        if (st["fired"] is None and x["tx_bit_cnt"] in (2, 3, 4, 5)
                and x["cnt"] == 0 and x["sio_ce_r"] == 0):  # => bit tick in the next cycle
            st["fired"] = cyc
            return 0
        return 1

    mism, first, trace = await _scenario(dut, ctl, 1500)
    _report(dut, "TX", st["fired"], mism, first, trace, "tx_bit_cnt")
    assert st["fired"] is not None


@cocotb.test()
async def rx_counter_past_10(dut):
    st = {"fired": None}

    def ctl(cyc, x, inp):
        inp["we_i"] = 0
        if cyc < 8:
            return 0
        if cyc == 20:
            inp["we_i"], inp["din_i"] = 1, 0x00   # looped back into the receiver (loop = 1)
        if (st["fired"] is None and x["rx_bit_cnt"] in (2, 3, 4, 5)
                and x["r1"] == 1 and x["r2"] == 0):  # => sample strobe in the next cycle
            st["fired"] = cyc
            return 0
        return 1

    mism, first, trace = await _scenario(dut, ctl, 1500)
    _report(dut, "RX", st["fired"], mism, first, trace, "rx_bit_cnt")
    assert st["fired"] is not None
