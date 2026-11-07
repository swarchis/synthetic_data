"""HELPER, not a reader model: cocotb probes of the golden RTL, used to confirm the mechanism behind the
alternative readings tested with _table2_alt_readings.py. Run from experiments/spec_style with

    docker run --rm --network none -e PYTHONPATH=/work/experiments/spec_style/models -e PROBE=<name> ... \
        -v "$(pwd)":/work -w /work/experiments/spec_style rtl-env \
        make -f Makefile.check_sasc COCOTB_TEST_MODULES=_table2_probe

PROBE=replay  replays the exact check_model_sasc.py stimulus (SPEC_SEED, default 77) and prints every reset and
              divider change, plus RTL internals, table2's state and the TABLE2_ALT model's state for cycles
              W0..W1.
PROBE=brg     directed runs of the baud generator with div0 or div1 switched to 0 mid-run.
"""
import importlib.util
import os
import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts" / "spec_checks"))
import test_oc_sasc_spec as ref          # noqa: E402  (stimulus and pacing, as in check_model_sasc.py)

PROBE = os.environ.get("PROBE", "")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _v(h):
    try:
        return int(h.value)
    except ValueError:
        return "x"


RTL_SIGS = [("rst", None), ("ps", "brg.ps"), ("ps_clr", "brg.ps_clr"), ("br_cnt", "brg.br_cnt"),
            ("br_clr", "brg.br_clr"), ("x4", "brg.sio_ce_x4"), ("cnt", "brg.cnt"), ("sio_ce", "brg.sio_ce"),
            ("txf_e_r", "u0.txf_empty_r"), ("load", "u0.load"), ("tx_bc", "u0.tx_bit_cnt"),
            ("sh_en", "u0.shift_en"), ("sh_en_r", "u0.shift_en_r"), ("hold", "u0.hold_reg"), ("txd", "u0.txd_o"),
            ("tf_wp", "u0.tx_fifo.wp"), ("tf_rp", "u0.tx_fifo.rp"), ("tf_gb", "u0.tx_fifo.gb"),
            ("rx_bc", "u0.rx_bit_cnt"), ("rx_go", "u0.rx_go"), ("rx_v", "u0.rx_valid"), ("rx_vr", "u0.rx_valid_r"),
            ("rf_wp", "u0.rx_fifo.wp"), ("rf_rp", "u0.rx_fifo.rp"), ("rf_gb", "u0.rx_fifo.gb"), ("rts", "u0.rts_o")]
MODEL_FIELDS = {"ps": "ps", "ps_clr": "ps_clr", "br_cnt": "br_cnt", "br_clr": "br_clr", "x4": "sio_ce_x4",
                "cnt": "cnt", "sio_ce": "sio_ce", "txf_e_r": "txf_empty_r", "load": "load", "tx_bc": "tx_bit_cnt",
                "sh_en": "shift_en", "sh_en_r": "shift_en_r", "txd": "txd_o", "tf_wp": "tf_wp", "tf_rp": "tf_rp",
                "tf_gb": "tf_gb", "rx_bc": "rx_bit_cnt", "rx_go": "rx_go", "rx_v": "rx_valid",
                "rx_vr": "rx_valid_r", "rf_wp": "rf_wp", "rf_rp": "rf_rp", "rf_gb": "rf_gb", "rts": "rts_o"}


def _get(dut, path):
    h = dut
    for p in path.split("."):
        h = getattr(h, p)
    return _v(h)


def _mstate(m):
    if len(m.worlds) != 1:
        return f"({len(m.worlds)} worlds)"
    w = m.worlds[0]
    out = []
    for k, f in MODEL_FIELDS.items():
        v = w[f]
        out.append(f"{k}={'?' if v is None else v}")
    hr = w["hold_reg"]
    out.append("hold=" + "".join("?" if b is None else str(b) for b in reversed(hr)))
    return " ".join(out)


@cocotb.test(skip=PROBE != "replay")
async def replay(dut):
    seed = int(os.environ.get("SPEC_SEED", "77"))
    w0, w1 = int(os.environ.get("W0", "0")), int(os.environ.get("W1", "-1"))
    alt_name = os.environ.get("TABLE2_ALT", "")
    t2 = _load("_probe_table2", HERE / "table2.py")
    alt = _load("_probe_alt", HERE / "_table2_alt_readings.py") if alt_name else None
    rng = random.Random(seed)
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    pace, m, st = ref.Model(), t2.Model(), ref.Stim(rng)
    ma = alt.Model() if alt else None
    names = ["div0", "div1", "loop", "rxd_i", "cts_i", "din_i", "we_i", "re_i"]
    last_ce, period = 0, 40
    reset_left = 8
    i = st.step(period)
    for k in names: getattr(dut, k).value = i[k]
    dut.rst.value = 0; m.areset(); pace.areset()
    if ma: ma.areset()
    await FallingEdge(dut.clk)
    prev = dict(i)
    for cyc in range(int(os.environ.get("SPEC_CYCLES", "200000"))):
        if reset_left == 0 and rng.random() < 0.0002:
            reset_left = rng.choice([1, 2, 3, 8])
            dut._log.info(f"RESET of {reset_left} cycle(s) starts at cycle {cyc}")
        rst = 0 if reset_left > 0 else 1
        if reset_left: reset_left -= 1
        i = st.step(period)
        for k in ("div0", "div1"):
            if i[k] != prev[k]:
                dut._log.info(f"cycle {cyc}: {k} {prev[k]} -> {i[k]}")
        prev = dict(i)
        for k in names: getattr(dut, k).value = i[k]
        dut.rst.value = rst
        if not rst:
            m.areset(); pace.areset()
            if ma: ma.areset()
        await Timer(1, "ns")
        if w0 <= cyc <= w1:
            vals = []
            for n, p in RTL_SIGS:
                v = rst if p is None else _get(dut, p)
                if n == "hold" and v != "x":
                    v = format(v, "010b")
                vals.append(f"{n}={v}")
            rtl = " ".join(vals)
            ins = " ".join(f"{k}={i[k]}" for k in ("div0", "div1", "loop", "cts_i", "we_i", "re_i"))
            dut._log.info(f"c{cyc} IN  {ins}")
            dut._log.info(f"c{cyc} RTL {rtl}")
            dut._log.info(f"c{cyc} T2  {_mstate(m)}")
            if ma: dut._log.info(f"c{cyc} ALT {_mstate(ma)}")
        await RisingEdge(dut.clk)
        if pace.sio_ce:
            period = max(4, cyc - last_ce); last_ce = cyc
        pace.edge(rst, dict(i))
        m.edge(rst, dict(i))
        if ma: ma.edge(rst, dict(i))
        await FallingEdge(dut.clk)
        if w1 >= 0 and cyc > w1:
            break


async def _reset(dut, div0, div1, n=8):
    for k, v in (("loop", 0), ("rxd_i", 1), ("cts_i", 1), ("din_i", 0), ("we_i", 0), ("re_i", 0)):
        getattr(dut, k).value = v
    dut.div0.value = div0; dut.div1.value = div1
    dut.rst.value = 0
    for _ in range(n):
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 1


async def _record(dut, ncyc, sigs):
    """Sample sigs in each of the next ncyc cycles (after the falling edge), return {sig: [values]}."""
    rec = {s: [] for s in sigs}
    for _ in range(ncyc):
        await Timer(1, "ns")
        for s in sigs:
            rec[s].append(_get(dut, s))
        await FallingEdge(dut.clk)
    return rec


def _runs(seq):
    """Run-length summary of a 0/1 list."""
    out, cur, n = [], seq[0], 0
    for v in seq:
        if v == cur:
            n += 1
        else:
            out.append(f"{cur}x{n}"); cur, n = v, 1
    out.append(f"{cur}x{n}")
    return " ".join(out)


@cocotb.test(skip=PROBE != "brg")
async def brg(dut):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    await FallingEdge(dut.clk)
    log = dut._log.info
    # A: div0 = 0 from reset
    await _reset(dut, 0, 2)
    r = await _record(dut, 40, ["brg.ps", "brg.ps_clr"])
    log(f"A div0=0 from reset: ps_clr {_runs(r['brg.ps_clr'])}")
    # B: div0 5 -> 0 mid-run, at 8 different phases
    for k in range(8):
        await _reset(dut, 5, 2)
        await _record(dut, 100 + k, ["brg.ps"])
        before = (_get(dut, "brg.ps"), _get(dut, "brg.ps_clr"))
        dut.div0.value = 0
        r = await _record(dut, 600, ["brg.ps", "brg.ps_clr"])
        pc = r["brg.ps_clr"]
        log(f"B div0 5->0 at (ps,ps_clr)={before}: ps_clr {_runs(pc)[:120]} ... last 12 ps_clr {pc[-12:]} ps {r['brg.ps'][-12:]}")
    # C: div1 2 -> 0 mid-run, div0 = 0 from reset (ps_clr stuck high), at 6 phases
    for k in range(6):
        await _reset(dut, 0, 2)
        await _record(dut, 100 + k, ["brg.br_cnt"])
        before = (_get(dut, "brg.br_cnt"), _get(dut, "brg.br_clr"), _get(dut, "brg.ps_clr"))
        dut.div1.value = 0
        r = await _record(dut, 600, ["brg.sio_ce_x4", "brg.sio_ce", "brg.br_clr"])
        x4 = r["brg.sio_ce_x4"]
        log(f"C div0=0, div1 2->0 at (br_cnt,br_clr,ps_clr)={before}: x4 ticks in next 600 cycles: {sum(x4)} "
            f"(first at +{x4.index(1) if 1 in x4 else '-'}), sio_ce ticks: {sum(r['brg.sio_ce'])}, "
            f"last 12 br_clr {r['brg.br_clr'][-12:]}")
    # D: div1 2 -> 0 mid-run, div0 = 1, at 8 phases
    for k in range(8):
        await _reset(dut, 1, 2)
        await _record(dut, 100 + k, ["brg.br_cnt"])
        before = (_get(dut, "brg.br_cnt"), _get(dut, "brg.br_clr"), _get(dut, "brg.ps_clr"))
        dut.div1.value = 0
        r = await _record(dut, 600, ["brg.sio_ce_x4", "brg.sio_ce"])
        x4 = r["brg.sio_ce_x4"]
        ticks = [j for j, v in enumerate(x4) if v]
        log(f"D div0=1, div1 2->0 at (br_cnt,br_clr,ps_clr)={before}: x4 ticks at +{ticks}, sio_ce ticks: {sum(r['brg.sio_ce'])}")
    # E: div1 = 0 from reset (div0 = 0 and div0 = 1)
    for d0 in (0, 1):
        await _reset(dut, d0, 0)
        r = await _record(dut, 600, ["brg.sio_ce_x4"])
        log(f"E div0={d0}, div1=0 from reset: x4 ticks in 600 cycles after reset: {sum(r['brg.sio_ce_x4'])}")
