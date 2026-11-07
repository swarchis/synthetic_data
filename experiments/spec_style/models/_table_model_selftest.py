"""Spec check for oc_sasc: a cycle model written from designs/oc_sasc/spec.md alone, compared with the
golden RTL every cycle on txd_o, rts_o, full_o, empty_o and dout_o (when the model knows it), with
random divider settings, real serial frames on rxd_i (near and off the bit rate), loopback, cts_i,
FIFO overflow/underflow and random resets.

    docker run --rm --network none -v "$(pwd)":/work -w /work/scripts/spec_checks rtl-env \\
        make -f Makefile.oc_sasc

Result on 2026-11-06: 998,557 values compared over 200,000 cycles (37 resets, every DPLL state seen with
and without a detected change, both FIFOs full, overflow and underflow), 0 mismatches. Broken variants:
DPLL change ignoring rxd_r1, 150,980 mismatches; txf_empty_r updated every cycle, 16,066; cts_i ignored,
85,585 (60,000 cycles). Dropping shift_en_r from the txd_o rule gives 0: in that slot hold_reg[0] is
always the stop bit (1), so the term never changes txd_o; that variant is equivalent, not a blind spot.
While writing this check, two prose sentences in the spec were found wrong (tick spacing with div0 = 0,
br_clr high time) and fixed; the register tables were right.
"""
import os
import random


BREAK = os.environ.get("SPEC_BREAK", "")
COV = {}   # deliberately broken rule, to show the check has teeth


class Fifo:
    def __init__(s):
        s.mem = [None] * 4; s.wp = s.rp = 0; s.gb = 0

    def areset(s):
        s.wp = s.rp = 0

    @property
    def empty(s): return int(s.wp == s.rp and not s.gb)

    @property
    def full(s): return int(s.wp == s.rp and s.gb)

    @property
    def head(s): return s.mem[s.rp]

    def edge(s, r, we, din, re):
        gb = 0 if not r else 1 if (we and (s.wp + 1) % 4 == s.rp) else 0 if re else s.gb
        if we: s.mem[s.wp] = din
        if not r: s.wp = s.rp = 0
        else:
            if we: s.wp = (s.wp + 1) % 4
            if re: s.rp = (s.rp + 1) % 4
        s.gb = gb


class Model:
    def __init__(s):
        s.T, s.R = Fifo(), Fifo()
        z = 0
        # brg
        s.ps = s.br_cnt = s.cnt = z; s.ps_clr = s.br_clr = s.x4_r = s.x4_t = s.x4 = s.sio_ce_r = s.sio_ce = z
        # tx
        s.txf_empty_r = 1; s.load = 0; s.hold = [None] * 10; s.tx_bit_cnt = 9; s.shift_en = 0; s.shift_en_r = 0; s.txd = 1
        # rx
        s.d = [1] * 6; s.rxd_s = s.rxd_r = 1; s.rxd_r1 = None; s.change = 0; s.dpll = 1
        s.ce_r1 = s.ce_r2 = s.rx_sio_ce = 0
        s.rx_bit_cnt = 10; s.rx_go = 0; s.rxr = [None] * 10; s.rx_valid = s.rx_valid_r = 0; s.rts = 0

    def areset(s):
        s.T.areset(); s.R.areset(); s.dpll = 1

    def edge(s, r, i):
        T, R = s.T, s.R
        n = {}
        # baud generator
        n["ps"] = 0 if not r else 0 if s.ps_clr else (s.ps + 1) & 255
        n["ps_clr"] = int(s.ps == i["div0"])
        n["br_cnt"] = 0 if not r else 0 if s.br_clr else (s.br_cnt + 1) & 255 if s.ps_clr else s.br_cnt
        n["br_clr"] = int(s.br_cnt == i["div1"])
        n["x4_r"] = s.br_clr
        rise = int(s.br_clr and not s.x4_r)
        n["x4_t"] = rise
        n["x4"] = s.x4_t
        n["cnt"] = 0 if not r else (s.cnt + 1) & 3 if rise else s.cnt
        n["sio_ce_r"] = int(s.cnt == 0)
        n["sio_ce"] = int(s.cnt == 0 and not s.sio_ce_r)
        # transmitter
        load_e = s.load and s.sio_ce
        n["txf_empty_r"] = 1 if not r else (T.empty if (s.sio_ce or BREAK == "empty_ungated") else s.txf_empty_r)
        n["load"] = int(not s.txf_empty_r and not s.shift_en and not (i["cts_i"] and BREAK != "no_cts"))
        if load_e:
            h = T.head
            n["hold"] = [0] + ([None] * 8 if h is None else [(h >> k) & 1 for k in range(8)]) + [1]
        elif s.shift_en and s.sio_ce:
            n["hold"] = s.hold[1:] + [1]
        n["tx_bit_cnt"] = 9 if not r else 0 if load_e else (s.tx_bit_cnt + 1) & 15 if (s.shift_en and s.sio_ce) else s.tx_bit_cnt
        n["shift_en"] = int(s.tx_bit_cnt != 9)
        n["shift_en_r"] = 0 if not r else (s.shift_en if s.sio_ce else s.shift_en_r)
        if BREAK == "txd_no_r": n["txd"] = 1 if not r else ((s.hold[0] if s.shift_en else 1) if s.sio_ce else s.txd)
        else: n["txd"] = 1 if not r else ((s.hold[0] if (s.shift_en or s.shift_en_r) else 1) if s.sio_ce else s.txd)
        # receiver
        rxd = s.txd if i["loop"] else i["rxd_i"]
        n["d"] = [rxd] + s.d[:5]; n["rxd_s"] = s.d[5]; n["rxd_r"] = s.rxd_s
        n["rxd_r1"] = s.rxd_s if s.x4 else s.rxd_r1
        diff = (s.rxd_r1 is not None and s.d[1] != s.rxd_r1) or s.d[1] != s.rxd_s
        if BREAK == "change_no_r1": diff = s.d[1] != s.rxd_s
        n["change"] = 0 if not r else 1 if diff else 0 if s.x4 else s.change
        nxt = {0: (1, 0), 1: (2, 3), 2: (3, 0), 3: (0, 0)}[s.dpll][s.change]
        if s.x4 and r: COV[f"dpll{s.dpll}c{s.change}"] = COV.get(f"dpll{s.dpll}c{s.change}", 0) + 1
        if T.full: COV["txfull"] = COV.get("txfull", 0) + 1
        if R.full: COV["rxfull"] = COV.get("rxfull", 0) + 1
        if i["we_i"] and T.full: COV["we_full"] = COV.get("we_full", 0) + 1
        if i["re_i"] and R.empty: COV["re_empty"] = COV.get("re_empty", 0) + 1
        if s.rx_valid and not s.rx_valid_r and R.full: COV["rx_drop"] = COV.get("rx_drop", 0) + 1
        if s.load and i["cts_i"]: COV["cts_block"] = COV.get("cts_block", 0) + 1
        n["dpll"] = 1 if not r else nxt if s.x4 else s.dpll
        n["ce_r1"] = int(s.dpll == 1); n["ce_r2"] = s.ce_r1; n["rx_sio_ce"] = int(s.ce_r1 and not s.ce_r2)
        start = s.rxd_r == 1 and s.rxd_s == 0
        sh = s.rx_go and s.rx_sio_ce
        n["rx_bit_cnt"] = 10 if not r else 0 if (not s.rx_go and start) else (s.rx_bit_cnt + 1) & 15 if sh else s.rx_bit_cnt
        n["rx_go"] = int(s.rx_bit_cnt != 10)
        if sh: n["rxr"] = s.rxr[1:] + [s.rxd_s]
        n["rx_valid"] = int(s.rx_bit_cnt == 9); n["rx_valid_r"] = s.rx_valid
        n["rts"] = R.full
        rx_we = s.rx_valid and not s.rx_valid_r and not R.full
        bits = s.rxr[2:10]
        rdin = None if None in bits else sum(b << k for k, b in enumerate(bits))
        T.edge(r, i["we_i"], i["din_i"], load_e)
        R.edge(r, rx_we, rdin, i["re_i"])
        if not r: s.dpll = 1
        for k, v in n.items(): setattr(s, k, v)
        if not r: s.dpll = 1
        return load_e, rx_we

    def outputs(s):
        return {"txd_o": s.txd, "rts_o": s.rts, "full_o": s.T.full, "empty_o": s.R.empty, "dout_o": s.R.head}


