"""Directed checks for prose1 (diagnostic, not a model): a 1-cycle reset taken mid-frame, timed so the first cycle after
it has a bit tick (TX) or a sample strobe (RX). Compares RTL with prose1 (4-bit counters), a copy of prose1
with 5-bit bit counters (probe 'width5') and the verified table-spec model (ref). Also checks, over 116 random resets, that a bit tick
occurs in cycle R1+2 (R1 = first reset cycle) exactly when the rise counter was not 0 in R1.
Run (from the repo root; .env is not mounted):
  docker run --rm --network none -e PYTHONPATH=/work/experiments/spec_style/models \
    -e COCOTB_RESULTS_FILE=/tmp/results.xml -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$(pwd)/experiments/spec_style":/work/experiments/spec_style:ro \
    -v "$(pwd)/scripts/spec_checks":/work/scripts/spec_checks:ro -v "$(pwd)/designs/oc_sasc":/work/designs/oc_sasc:ro \
    -w /work/experiments/spec_style rtl-env make -f Makefile.check_sasc COCOTB_TEST_MODULES=_prose1_directed \
    SIM_BUILD=/tmp/sb_p1d
Result 2026-11-07: TX reset at cycle 151, RTL transmit counter 9,10..15,0..9 (busy 16 bit times), next frame's start
bit at cycle 561 (RTL, prose1, ref) vs 945 (5-bit copy, 431 mismatches); RX reset at 274, counter 10,11..15,0..10,
junk byte written at 611 vs 995 (384 mismatches); tick restart 116/116."""
import importlib.util, os, random, sys
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

sys.path.insert(0, "/work/scripts/spec_checks")
import test_oc_sasc_spec as ref  # noqa: E402


def load(path, name, probe):
    os.environ["PROBE"] = probe
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


P1 = load("/work/experiments/spec_style/models/prose1.py", "prose1_m", "")
W5 = load("/work/experiments/spec_style/models/_prose1_alt_readings.py", "probe_w5", "width5")
NAMES = ["div0", "div1", "loop", "rxd_i", "cts_i", "din_i", "we_i", "re_i"]
OUTS = ("txd_o", "rts_o", "full_o", "empty_o", "dout_o")


def sig(h):
    v = h.value
    return int(v) if v.is_resolvable else None


async def run(dut, scen, ncyc):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    models = {"prose1": P1.Model(), "width5": W5.Model(), "ref": ref.Model()}
    mism = {k: 0 for k in models}; comp = {k: 0 for k in models}; first = {k: [] for k in models}
    trace = {k: [] for k in ("rtl",) + tuple(models)}   # (cycle, output, value) changes
    last = {k: {} for k in trace}
    rst, i = scen(-1, dut)
    for k in NAMES: getattr(dut, k).value = i[k]
    dut.rst.value = 0
    for m in models.values(): m.areset()
    await FallingEdge(dut.clk)
    for cyc in range(ncyc):
        rst, i = scen(cyc, dut)
        for k in NAMES: getattr(dut, k).value = i[k]
        dut.rst.value = rst
        if not rst:
            for m in models.values(): m.areset()
        await Timer(1, "ns")
        rtl = {n: sig(getattr(dut, n)) for n in OUTS}
        for n in ("txd_o", "empty_o"):
            if last["rtl"].get(n) != rtl[n]: trace["rtl"].append((cyc, n, rtl[n])); last["rtl"][n] = rtl[n]
        for k, m in models.items():
            o = m.outputs()
            for n in ("txd_o", "empty_o"):
                if last[k].get(n) != o.get(n): trace[k].append((cyc, n, o.get(n))); last[k][n] = o.get(n)
            if cyc > 16:
                for n in OUTS:
                    want = o.get(n)
                    if want is None: continue
                    comp[k] += 1
                    if rtl[n] != want:
                        mism[k] += 1
                        if len(first[k]) < 4: first[k].append(f"cycle {cyc}: {n} rtl={rtl[n]} {k}={want}")
        await RisingEdge(dut.clk)
        for m in models.values(): m.edge(rst, dict(i))
        await FallingEdge(dut.clk)
    return mism, comp, first, trace


def base():
    return {"div0": 1, "div1": 1, "loop": 0, "rxd_i": 1, "cts_i": 0, "din_i": 0, "we_i": 0, "re_i": 0}


@cocotb.test()
async def tx_short_reset(dut):
    st = {"prev_cnt": None, "rst_at": None, "log": []}

    def scen(cyc, dut):
        i = base()
        if cyc < 8: return 0, i
        cnt = sig(dut.brg.cnt); tbc = sig(dut.u0.tx_bit_cnt)
        rst = 1
        if cyc == 40: i["we_i"] = 1; i["din_i"] = 0x00
        if st["rst_at"] is None and cyc > 40 and tbc is not None and 2 <= tbc <= 7 \
                and cnt == 0 and st["prev_cnt"] not in (0, None):
            rst = 0; st["rst_at"] = cyc
        if st["rst_at"] is not None and cyc in (st["rst_at"] + 5, st["rst_at"] + 6):
            i["we_i"] = 1; i["din_i"] = 0x5A
        if st["rst_at"] is not None and cyc >= st["rst_at"] and sig(dut.brg.sio_ce) == 1:
            st["log"].append((cyc, tbc, sig(dut.u0.shift_en)))
        st["prev_cnt"] = cnt
        return rst, i

    mism, comp, first, trace = await run(dut, scen, 1400)
    dut._log.info(f"TX reset at cycle {st['rst_at']}; RTL bit ticks after it (cycle, tx_bit_cnt, shift_en): {st['log'][:40]}")
    for k in mism: dut._log.info(f"TX {k}: compared {comp[k]} mismatches {mism[k]} first {first[k]}")
    for k in trace: dut._log.info(f"TX {k} txd_o changes: {[(c, v) for c, n, v in trace[k] if n == 'txd_o']}")


@cocotb.test()
async def rx_short_reset(dut):
    st = {"rst_at": None, "frame": [], "left": 0, "ticks": [], "bitlen": None, "log": []}

    def scen(cyc, dut):
        i = base()
        if cyc < 8: return 0, i
        rst = 1
        if sig(dut.brg.sio_ce) == 1: st["ticks"].append(cyc)
        if st["bitlen"] is None and len(st["ticks"]) >= 3:
            st["bitlen"] = st["ticks"][-1] - st["ticks"][-2]
        if cyc == 200:
            st["frame"] = [0] * 9 + [1]   # start, 0x00, stop
            st["left"] = 0
        if st["rst_at"] is None and st["frame"] is not None:
            if st["left"] <= 0 and st["frame"]:
                st["cur"] = st["frame"].pop(0); st["left"] = st["bitlen"]
            if st["left"] > 0:
                i["rxd_i"] = st["cur"]; st["left"] -= 1
        rbc = sig(dut.u0.rx_bit_cnt); r1 = sig(dut.u0.rx_sio_ce_r1); r2 = sig(dut.u0.rx_sio_ce_r2)
        if st["rst_at"] is None and cyc > 200 and rbc is not None and 2 <= rbc <= 7 and r1 == 1 and r2 == 0:
            rst = 0; st["rst_at"] = cyc; st["frame"] = []; i["rxd_i"] = 1
        if st["rst_at"] is not None:
            i["rxd_i"] = 1
            if sig(dut.u0.rx_sio_ce) == 1: st["log"].append((cyc, rbc))
        return rst, i

    mism, comp, first, trace = await run(dut, scen, 1400)
    dut._log.info(f"RX bit period {st['bitlen']}, reset at cycle {st['rst_at']}; RTL strobes after it (cycle, rx_bit_cnt): {st['log'][:40]}")
    for k in mism: dut._log.info(f"RX {k}: compared {comp[k]} mismatches {mism[k]} first {first[k]}")
    for k in trace: dut._log.info(f"RX {k} empty_o changes: {[(c, v) for c, n, v in trace[k] if n == 'empty_o']}")


@cocotb.test()
async def tick_restart(dut):
    rng = random.Random(5)
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    for k, v in dict(div0=1, div1=1, loop=0, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0).items():
        getattr(dut, k).value = v
    dut.rst.value = 0
    await FallingEdge(dut.clk)
    hist = []          # per cycle: (rst, cnt, sio_ce)
    left, r1s = 8, []
    for cyc in range(30000):
        if left == 0 and cyc > 50 and rng.random() < 0.004:
            left = rng.choice([1, 2, 3, 8]); r1s.append((cyc, left))
        rst = 0 if left else 1
        if left: left -= 1
        if cyc % 997 == 0:
            dut.div0.value = rng.choice([0, 1, 2, 3]); dut.div1.value = rng.choice([1, 2, 3])
        dut.rst.value = rst
        await Timer(1, "ns")
        hist.append((rst, sig(dut.brg.cnt), sig(dut.brg.sio_ce)))
        await FallingEdge(dut.clk)
    agree = disagree = 0; tick_in_reset = 0; examples = []
    for c, L in r1s:
        if c + 2 >= len(hist): continue
        want = int(hist[c][1] != 0)
        got = hist[c + 2][2]
        if got == want: agree += 1
        else:
            disagree += 1
            if len(examples) < 5: examples.append((c, L, hist[c - 2:c + 4]))
        if want and L >= 3: tick_in_reset += 1
    dut._log.info(f"TICKRESTART resets={len(r1s)} agree={agree} disagree={disagree} "
                  f"(tick inside the reset for L>=3: {tick_in_reset}) examples={examples}")
    nz = sum(1 for c, L in r1s if hist[c][1] != 0)
    dut._log.info(f"TICKRESTART resets with rise counter != 0 in R1: {nz}; by length: "
                  f"{ {L: sum(1 for c, l in r1s if l == L) for L in (1, 2, 3, 8)} }")
