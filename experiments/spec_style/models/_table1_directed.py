"""HELPER, not a reader model. Directed RTL checks of the corner cases table1's author flagged, which the random
stimulus of check_model_sasc.py rarely or never reaches. table1.py (or MODEL_FILE) and the verified reference model
(scripts/spec_checks/test_oc_sasc_spec.py) run alongside and are compared with the RTL every cycle where they know
an output; RTL internals are logged to confirm each mechanism.

  S1   div0 set to 0 / lowered below ps while running: ps_clr pattern (spec prose says "stays high every cycle")
  S2   div1 set to 0 while running: sio_ce_x4 ticks afterwards (spec prose says "at most one tick")
  S3   gb resets on the clock edge: full_o = 1 / empty_o = 0 in the first cycle of a reset
  S4   a receive FIFO write during reset lands in entry 0 (visible on dout_o after the reset)
  S5   1-cycle reset mid-frame at 240 offsets: tx_bit_cnt / rx_bit_cnt run past 9 / 10 and wrap mod 16
  S6   write to a full transmit FIFO in its load cycle: old byte sent, FIFO then reports empty

Result on 2026-11-07: 0 mismatches for table1 and for the reference model (1,222,312 values compared each).

  cd <repo> && docker run --rm --network none -e PYTHONPATH=/work/experiments/spec_style/models \
      -e PYTHONDONTWRITEBYTECODE=1 -v "$(pwd)":/work:ro -w /work/experiments/spec_style rtl-env \
      make -f Makefile.check_sasc SIM_BUILD=/tmp/sb_t1dir COCOTB_TEST_MODULES=_table1_directed \
      COCOTB_RESULTS_FILE=/tmp/r.xml
"""
import importlib.util
import os
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "scripts" / "spec_checks"))
import test_oc_sasc_spec as ref  # noqa: E402


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


um = _load(os.environ.get("MODEL_FILE", str(HERE / "table1.py")), "user_model")

OUTS = ("txd_o", "rts_o", "full_o", "empty_o", "dout_o")
NAMES = ["div0", "div1", "loop", "rxd_i", "cts_i", "din_i", "we_i", "re_i"]
INTERNAL = ("brg.ps", "brg.ps_clr", "brg.br_cnt", "brg.br_clr", "brg.sio_ce_x4", "brg.sio_ce", "brg.cnt",
            "u0.tx_bit_cnt", "u0.rx_bit_cnt", "u0.shift_en", "u0.rx_go", "u0.load", "u0.rx_valid",
            "u0.rx_valid_r", "u0.txf_empty_r", "u0.tx_fifo.gb", "u0.tx_fifo.wp", "u0.tx_fifo.rp",
            "u0.rx_fifo.gb", "u0.rx_fifo.wp", "u0.rx_fifo.rp")


def rv(h):
    try:
        return int(h.value)
    except (ValueError, TypeError):
        return None


class Bench:
    def __init__(s, dut):
        s.dut = dut
        s.models = {"user": um.Model(), "ref": ref.Model()}
        s.inp = dict(div0=1, div1=1, loop=0, rxd_i=1, cts_i=0, din_i=0, we_i=0, re_i=0)
        s.cyc = 0
        s.compare = False
        s.stats = {n: {"compared": 0, "mism": 0} for n in s.models}
        s.first = []
        s.scen = ""

    def peek(s, path):
        h = s.dut
        for p in path.split("."):
            h = getattr(h, p)
        return rv(h)

    async def step(s, rst=1, **pulse):
        i = dict(s.inp)
        i.update(pulse)
        for k in NAMES:
            getattr(s.dut, k).value = i[k]
        s.dut.rst.value = rst
        if not rst:
            for m in s.models.values():
                m.areset()
        await Timer(1, "ns")
        snap = {o: rv(getattr(s.dut, o)) for o in OUTS}
        for sig in INTERNAL:
            snap[sig] = s.peek(sig)
        snap["model"] = {n: m.outputs() for n, m in s.models.items()}
        if s.compare:
            for n, outs in snap["model"].items():
                for o in OUTS:
                    want = outs.get(o)
                    if want is None:
                        continue
                    s.stats[n]["compared"] += 1
                    if snap[o] != want:
                        s.stats[n]["mism"] += 1
                        if len(s.first) < 40:
                            s.first.append(f"[{s.scen}] cyc {s.cyc} {n}: {o} rtl={snap[o]} model={want} rst={rst}")
        await RisingEdge(s.dut.clk)
        for m in s.models.values():
            m.edge(rst, dict(i))
        await FallingEdge(s.dut.clk)
        s.cyc += 1
        return snap

    async def run(s, n):
        return [await s.step() for _ in range(n)]

    async def reset(s, n=8):
        return [await s.step(rst=0) for _ in range(n)]


def bits(seq):
    return "".join("x" if v is None else str(v) for v in seq)


@cocotb.test()
async def directed(dut):
    cocotb.start_soon(Clock(dut.clk, 10, "ns").start())
    b = Bench(dut)
    log = dut._log.info
    for k in NAMES:
        getattr(dut, k).value = b.inp[k]
    dut.rst.value = 0
    for m in b.models.values():
        m.areset()
    await FallingEdge(dut.clk)
    await b.reset(10)
    await b.run(10)
    b.compare = True

    # ---------------- S1: div0 changed to 0 at runtime -------------------------------------------
    for target in (3, 1):
        b.scen = f"S1 div0 2->0 when ps={target}"
        b.inp.update(div0=2, div1=1, loop=0, cts_i=0)
        await b.reset(8)
        await b.run(30)
        for _ in range(20):
            if b.peek("brg.ps") == target:
                break
            await b.step()
        b.inp["div0"] = 0
        sn = await b.run(700)
        pc = [x["brg.ps_clr"] for x in sn]
        first1 = pc.index(1) if 1 in pc else None
        log(f"{b.scen}: ps_clr first 16 = {bits(pc[:16])}; first 1 at +{first1}; ones in 700 = {sum(pc)}; "
            f"last 24 = {bits(pc[-24:])}")
    b.scen = "S1c div0 9->2 when ps=5"
    b.inp.update(div0=9, div1=1, loop=0, cts_i=0)
    await b.reset(8)
    await b.run(30)
    for _ in range(30):
        if b.peek("brg.ps") == 5:
            break
        await b.step()
    b.inp["div0"] = 2
    sn = await b.run(400)
    pc = [x["brg.ps_clr"] for x in sn]
    ones = [k for k, v in enumerate(pc) if v]
    log(f"{b.scen}: first ps_clr pulses after the change at +{ones[:5]}; spacing afterwards {[b2 - a for a, b2 in zip(ones[1:6], ones[2:7])]}")
    b.scen = "S1 div0=0 since reset"
    b.inp.update(div0=0, div1=1)
    await b.reset(8)
    sn = await b.run(100)
    pc = [x["brg.ps_clr"] for x in sn]
    log(f"{b.scen}: ps_clr over 100 cycles after reset = {bits(pc[:40])}... ones = {sum(pc)}/100")

    # ---------------- S2: div1 changed to 0 at runtime -------------------------------------------
    for d1old in (1, 2):
        res = []
        for ph in range(6):
            b.scen = f"S2a div0=0 since reset, div1 {d1old}->0 phase {ph}"
            b.inp.update(div0=0, div1=d1old)
            await b.reset(8)
            await b.run(40 + ph)
            b.inp["div1"] = 0
            sn = await b.run(700)
            x4 = [x["brg.sio_ce_x4"] for x in sn]
            ce = [x["brg.sio_ce"] for x in sn]
            res.append((ph, sum(x4[:200]), sum(x4[500:700]), sum(ce[500:700]), bits([x["brg.br_clr"] for x in sn[680:692]])))
        log(f"S2a div0=0 since reset, div1 {d1old}->0: (phase, x4 ticks in first 200 cycles after change, "
            f"x4 ticks in cycles 500-699, sio_ce ticks in 500-699, br_clr at 680..691) = {res}")
    for div0 in (1, 2):
        summary = []
        for ph in range(10):
            b.scen = f"S2b div0={div0} div1 2->0 phase {ph}"
            b.inp.update(div0=div0, div1=2)
            await b.reset(8)
            await b.run(40 + ph)
            b.inp["div1"] = 0
            sn = await b.run(1500)
            ticks = [k for k, x in enumerate(sn) if x["brg.sio_ce_x4"]]
            summary.append((ph, len(ticks), ticks[-1] if ticks else None))
        log(f"S2b div0={div0}, div1 2->0 at 10 phases: (phase, ticks after change, last tick at +cycles) = {summary}")
    res = []
    for ph in range(8):
        b.scen = f"S2d div0 2->0 while running, then div1 1->0 phase {ph}"
        b.inp.update(div0=2, div1=1)
        await b.reset(8)
        await b.run(30)
        b.inp["div0"] = 0
        sn = await b.run(300)
        pc = bits([x["brg.ps_clr"] for x in sn[-8:]])
        for _ in range(ph):
            await b.step()
        b.inp["div1"] = 0
        sn = await b.run(800)
        x4 = [x["brg.sio_ce_x4"] for x in sn]
        res.append((ph, pc, sum(x4[:200]), sum(x4[600:800])))
    log(f"S2d div0 set to 0 while running (ps_clr pattern before div1 change), then div1 1->0: "
        f"(phase, ps_clr last 8 cycles before, x4 ticks first 200 cycles, x4 ticks cycles 600-799) = {res}")
    b.scen = "S2c div1=0 since reset"
    b.inp.update(div0=1, div1=0)
    await b.reset(8)
    sn = await b.run(300)
    log(f"{b.scen}: sio_ce_x4 ticks in 300 cycles after reset = {sum(x['brg.sio_ce_x4'] for x in sn)}")

    # ---------------- S3: gb resets on the clock edge (phantom full during the first reset cycle) -----
    b.scen = "S3 tx FIFO gb=1 with pointers apart, 1-cycle reset"
    b.inp.update(div0=1, div1=1, cts_i=1, loop=0)
    await b.reset(8)
    await b.run(30)
    for v in (0x11, 0x22, 0x33, 0x44, 0x55):
        s = await b.step(we_i=1, din_i=v)
        await b.run(2)
    s0 = (await b.run(2))[-1]
    sr = await b.reset(1)
    sa = await b.run(3)
    log(f"{b.scen}: before reset full_o={s0['full_o']} (wp={s0['u0.tx_fifo.wp']} rp={s0['u0.tx_fifo.rp']} "
        f"gb={s0['u0.tx_fifo.gb']}); reset cycle full_o={sr[0]['full_o']} (wp={sr[0]['u0.tx_fifo.wp']} "
        f"rp={sr[0]['u0.tx_fifo.rp']} gb={sr[0]['u0.tx_fifo.gb']}), user model={sr[0]['model']['user']['full_o']}; "
        f"after reset full_o={[x['full_o'] for x in sa]}")

    b.scen = "S3b rx FIFO full, 1-cycle reset"
    b.inp.update(div0=0, div1=1, cts_i=0, loop=1, re_i=0)
    await b.reset(8)
    await b.run(20)
    for v in (0xA1, 0xB2, 0xC3, 0xD4):
        await b.step(we_i=1, din_i=v)
    for _ in range(4000):
        s = await b.step()
        if s["rts_o"] == 1:
            break
    await b.run(3)
    sr = await b.reset(1)
    sa = await b.run(3)
    log(f"{b.scen}: reset cycle empty_o={sr[0]['empty_o']} rts_o={sr[0]['rts_o']} (gb={sr[0]['u0.rx_fifo.gb']}), "
        f"user model empty_o={sr[0]['model']['user']['empty_o']}; after: empty_o={[x['empty_o'] for x in sa]} "
        f"rts_o={[x['rts_o'] for x in sa]}")

    # ---------------- S4: a receive FIFO write during reset lands in entry 0 ------------------------
    b.scen = "S4 rx write during reset"
    b.inp.update(div0=0, div1=1, cts_i=0, loop=1, re_i=0)
    await b.reset(8)
    await b.run(20)
    await b.step(we_i=1, din_i=0x3C)
    for _ in range(4000):
        s = await b.step()
        if s["empty_o"] == 0:
            break
    s = await b.step(re_i=1)
    log(f"{b.scen}: first byte dout_o={s['dout_o']:#x} popped (entry 0 keeps it)")
    await b.step(we_i=1, din_i=0xA5)
    hit = False
    for _ in range(4000):
        if b.peek("u0.rx_valid") == 1 and b.peek("u0.rx_valid_r") == 0:
            hit = True
            break
        await b.step()
    sr = await b.reset(1)
    sa = await b.run(3)
    log(f"{b.scen}: rx_we cycle found={hit}; after 1-cycle reset dout_o={sa[0]['dout_o']:#x} empty_o={sa[0]['empty_o']} "
        f"(0xa5 = the write during reset went to entry 0; 0x3c = it did not); user model dout_o="
        f"{sa[0]['model']['user']['dout_o']}")

    # ---------------- S5: one-cycle reset mid-frame; 4-bit counter wrap ------------------------------
    tx_w = rx_w = 0
    for off in range(0, 240):
        b.scen = f"S5 off={off}"
        b.inp.update(div0=0, div1=1, cts_i=0, loop=1, re_i=0)
        await b.reset(8)
        await b.run(10)
        await b.step(we_i=1, din_i=(0x5A + 7 * off) & 0xFF)
        for _ in range(off):
            await b.step()
        await b.reset(1)
        sn = await b.run(700)
        tx_w += max(x["u0.tx_bit_cnt"] for x in sn) > 9
        rx_w += max(x["u0.rx_bit_cnt"] for x in sn) > 10
    log(f"S5: 1-cycle reset at 240 offsets into a looped-back frame: RTL tx_bit_cnt went past 9 at {tx_w} offsets, "
        f"rx_bit_cnt past 10 at {rx_w} offsets")

    # ---------------- S6: write to a full transmit FIFO in its load cycle ----------------------------
    b.scen = "S6 write full tx FIFO in load cycle"
    b.inp.update(div0=0, div1=1, cts_i=1, loop=0, re_i=0)
    await b.reset(8)
    await b.run(20)
    for v in (0x11, 0x22, 0x33, 0x44):
        await b.step(we_i=1, din_i=v)
    await b.run(40)
    b.inp["cts_i"] = 0
    for _ in range(400):
        if b.peek("u0.load") == 1 and b.peek("brg.sio_ce") == 1:
            break
        await b.step()
    s = await b.step(we_i=1, din_i=0x99)
    sn = await b.run(800)
    # one txd_o value per bit: txd_o changes only at the edge closing a sio_ce cycle
    bitv = [sn[k + 1]["txd_o"] for k in range(len(sn) - 1) if sn[k]["brg.sio_ce"]]
    frames, k = [], 0
    while k < len(bitv):
        if bitv[k] == 0 and k + 9 < len(bitv):
            byte = sum(bitv[k + 1 + j] << j for j in range(8))
            frames.append(f"{byte:#04x}/stop={bitv[k + 9]}")
            k += 10
        else:
            k += 1
    log(f"{b.scen}: load_e cycle full_o={s['full_o']} (wp={s['u0.tx_fifo.wp']} rp={s['u0.tx_fifo.rp']} "
        f"gb={s['u0.tx_fifo.gb']}); after: full_o={sn[0]['full_o']} wp={sn[0]['u0.tx_fifo.wp']} "
        f"rp={sn[0]['u0.tx_fifo.rp']} gb={sn[0]['u0.tx_fifo.gb']}; frames sent in 800 cycles = {frames}")

    for line in b.first:
        dut._log.error(line)
    log(f"STATS {b.stats}")
    assert all(v["mism"] == 0 for v in b.stats.values())
