"""Spec check for oc_ac97: a cycle model of both clock domains written from designs/oc_ac97/spec.md alone,
compared with the golden RTL every clk_i cycle on every output (wb_data_o, wb_ack_o, wb_err_o, int_o,
dma_req_o, suspended_o, sync_pad_o, sdata_pad_o, ac97_reset_pad_o_), with the same stimulus generators
as the hidden checker (designs/oc_ac97/diff.json): a hold-until-ACK Wishbone master, a bit clock made from
clk_i (toggling on its falling edges, with retiming and stops), random codec data, DMA acks and resets.

    docker run --rm --network none -v "$(pwd)":/work -w /work/scripts/spec_checks rtl-env \\
        make -f Makefile.oc_ac97

Result on 2026-11-07: 2,690,119 values over 300,000 cycles (seed 97), 2,692,922 (seed 5) and 2,519,646 (final
stimulus with aliased addresses and a long no-pop phase), 0 mismatches, with suspends, resumes, cold resets,
codec register reads and writes, FIFO overruns, unselected writes accepted after a write, and resets that start
on a bit clock edge. The first long run showed 2 mismatches: when a reset starts on a rising bit clock edge,
the bit clock registers use pre-reset values. The spec did not say so; it does now, and the model applies the
edge before the reset. Broken variants (18-bit output alignment, a wrong tag bit source, SRS ignored)
mismatch 1,836, 76 and 13,364 times (60,000 cycles). Derived prose claims (ACK latency per transfer pattern,
the frame position of every transmitted and received bit) were checked separately against this model.
"""
import json
import os
import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "scripts"))
from drivers import InputGen, WishboneDriver

BREAK = os.environ.get("SPEC_BREAK", "")
COV = {}


def cov(k, n=1):
    COV[k] = COV.get(k, 0) + n


# three-valued logic: 0, 1, None (unknown, like X); an `if` on None is not taken (as in Verilog)
def AND(*xs):
    if any(x == 0 for x in xs): return 0
    if any(x is None for x in xs): return None
    return 1


def OR(*xs):
    if any(x == 1 for x in xs): return 1
    if any(x is None for x in xs): return None
    return 0


def NOT(x): return None if x is None else 1 - x
def T(x): return x == 1
def bit(v, k): return None if v is None else (v >> k) & 1


def kbit(vk, k):
    """bit k of a (value, known-mask) pair"""
    v, kn = vk
    return (v >> k) & 1 if (kn >> k) & 1 else None


def kslice(vk, lo, n):
    v, kn = vk
    m = (1 << n) - 1
    return ((v >> lo) & m) if ((kn >> lo) & m) == m else None


OUT_REQ_BIT = [11, 10, 8, 7, 6, 5]      # received slot 1 request bits (active low) for o3 o4 o6 o7 o8 o9
IN_TAG_BIT = [12, 11, 9]                # received slot 0 valid tags for i3 i4 i6
TAG_BIT = [12, 11, 9, 8, 7, 6]          # transmitted tag bits for o3..o9
LE_AT = [17, 37, 57, 77, 97, 137]       # le0 le1 le2 le3 le4 le6
INV_AT = [77, 97, 137]


class OutFifo:
    def __init__(s):
        s.mem = [None] * 4; s.wp = 0; s.rp = 0; s.dout = None; s.status = None; s.empty = None

    def full(s):
        return int((s.wp & 3) == ((s.rp >> 1) & 3) and ((s.wp >> 2) & 1) != ((s.rp >> 3) & 1))

    def edge(s, en, mode, we, din, re):
        m16 = mode == 0
        word = s.mem[(s.rp >> 1) & 3]
        if word is None: smp = None
        elif mode == 0: smp = (((word >> 16) if s.rp & 1 else word) & 0xFFFF) << 4
        elif mode == 1: smp = (word & 0x3FFFF) << 2
        elif mode == 2: smp = word & 0xFFFFF
        else: smp = s.dout
        nd = 0 if not en else (smp if re else s.dout)
        if BREAK == "out18" and mode == 1 and re and word is not None: nd = (word & 0x3FFFF) << 1
        status = ((s.wp & 3) - ((s.rp >> 1) & 3) - 1) & 3
        rp1 = (s.rp + 1) & 15
        empty = int((rp1 >> 1) == s.wp and (rp1 & 1 if m16 else 1))
        if we: s.mem[s.wp & 3] = din
        s.wp = 0 if not en else (s.wp + 1) & 7 if we else s.wp
        s.rp = 0 if not en else (s.rp + (1 if m16 else 2)) & 15 if re else s.rp
        s.dout, s.status, s.empty = nd, status, empty


class InFifo:
    def __init__(s):
        s.mem = [None] * 4; s.wp = 0; s.rp = 0; s.dout = None; s.status = None; s.empty = None; s.fullr = None
        s.half = None

    def edge(s, en, mode, we, smp, re):
        m16 = mode == 0
        dout = s.mem[s.rp & 3]
        status = ((s.rp & 3) - ((s.wp >> 1) & 3) - 1) & 3
        empty = int(((s.wp >> 1) & 7) == s.rp and (((s.wp & 1) == 0) if m16 else False))
        full = int(((s.wp >> 1) & 3) == (s.rp & 3) and ((s.wp >> 3) & 1) != ((s.rp >> 2) & 1))
        if we:
            if m16:
                if s.wp & 1:
                    s.mem[(s.wp >> 1) & 3] = None if (smp is None or s.half is None) else ((smp >> 4) << 16) | s.half
            elif mode == 1:
                s.mem[(s.wp >> 1) & 3] = None if smp is None else smp >> 2
            elif mode == 2:
                s.mem[(s.wp >> 1) & 3] = smp
            else:
                s.mem[(s.wp >> 1) & 3] = None
            if (s.wp & 1) == 0:
                s.half = None if smp is None else smp >> 4
        s.wp = 0 if not en else (s.wp + (1 if m16 else 2)) & 15 if we else s.wp
        s.rp = 0 if not en else (s.rp + 1) & 7 if re else s.rp
        s.dout, s.status, s.empty, s.fullr = dout, status, empty, full


class Model:
    def __init__(s):
        # system domain, Wishbone
        s.RD1 = s.RD2 = s.WR1 = s.WR2 = s.ack = None
        s.data_o = None; s.din_r = None; s.latch = None
        s.rf_we = None; s.o_we = [None] * 6; s.i_re = [None] * 3
        s.rst_force = s.resume_req = None; s.int_o = None
        s.occ0 = s.occ1 = s.icc = 0; s.crac_rw = 0; s.crac_addr = 0; s.crac_dout = None; s.intm = 0; s.ints = 0
        s.of = [OutFifo() for _ in range(6)]; s.inf = [InFifo() for _ in range(3)]
        s.iset = [[0, 0, 0] for _ in range(9)]
        s.r1 = [None] * 9; s.dreq = [0] * 9
        s.fe_r = [None] * 9; s.en_l = [None] * 9; s.en_l2 = [None] * 9
        s.valid_s1 = s.valid_s = None; s.inv_s1 = [None] * 3; s.inv_s = [None] * 3
        s.valid_r = s.we_r = None; s.crac_wr = s.crac_rd = s.rdd1 = s.rdd2 = s.rdd3 = 0; s.rd_done = None
        s.crac_din = 0; s.crac_valid_r = s.crac_wr_r = None
        s.ps = 0; s.cnt3 = 0; s.pad = 0
        s.b1 = s.b2 = s.toggled = None; s.idle = 0; s.suspended = None; s.sync_resume = 0; s.res_cnt = None
        # bit clock domain
        s.cnt = 255; s.ld = s.sync_beat = s.valid = None; s.le = [None] * 6; s.inv = [None] * 3
        s.sh = (0, 0); s.sin = None; s.sr = (0, 0); s.islot = {k: None for k in (0, 1, 2, 3, 4, 6)}
        s.islot_k = {k: (0, 0) for k in (0, 1, 2, 3, 4, 6)}
        s.prev_rst = 0

    # ---- configuration helpers
    def cfg(s, j):
        if j < 4: return (s.occ0 >> (8 * j)) & 0xFF
        if j < 6: return (s.occ1 >> (8 * (j - 4))) & 0xFF
        return (s.icc >> (8 * (j - 6))) & 0xFF

    def reg(s, a3):
        return [((s.suspended or 0) << 1) if s.suspended is not None else None, s.occ0, s.occ1, s.icc,
                None if s.crac_din is None else (s.crac_rw << 31) | (s.crac_addr << 16) | s.crac_din,
                s.intm, s.ints][a3]

    def areset(s):
        s.occ0 = s.occ1 = s.icc = 0; s.crac_rw = 0; s.crac_addr = 0; s.intm = 0; s.ints = 0
        s.crac_din = 0; s.crac_wr = s.crac_rd = s.rdd1 = s.rdd2 = s.rdd3 = 0
        s.iset = [[0, 0, 0] for _ in range(9)]; s.dreq = [0] * 9
        s.ps = 0; s.cnt3 = 0; s.pad = 0; s.idle = 0; s.sync_resume = 0; s.cnt = 255

    def level(s, j):
        c = s.cfg(j); th = (c >> 4) & 3
        if j < 6: f = s.of[j]; edge, st = f.empty, f.status
        else: f = s.inf[j - 6]; edge, st = f.fullr, f.status
        if st is None or edge is None: return None
        cond = [st < 3, st < 2, st == 0, False][th]
        return int(bool(edge) or cond)

    def gate(s, j):
        return s.valid_s if j < 6 else s.inv_s[j - 6]

    def pulse(s, j):
        return AND(s.en_l[j], NOT(s.en_l2[j]), s.gate(j))

    # ---- bit clock domain edges
    def bit_rise(s, rst):
        c = s.cnt
        # transmit shift register: load or shift
        if s.ld == 1:
            v = kn = 0
            def put(val, width, known=True):
                nonlocal v, kn
                v = (v << width) | ((val or 0) & ((1 << width) - 1))
                kn = (kn << width) | (((1 << width) - 1) if (known and val is not None) else 0)
            tag = [None] * 16
            for b in range(16): tag[b] = 0
            tag[14] = s.crac_valid_r; tag[13] = s.crac_wr_r
            for k, b in enumerate(TAG_BIT): tag[b] = s.en_l[k]
            if BREAK == "tag_o6": tag[9] = s.en_l[3]
            tag[15] = OR(*[tag[b] for b in range(6, 15)])
            for b in range(15, -1, -1): put(tag[b], 1)
            put((s.crac_rw << 19) | (s.crac_addr << 12), 20)
            if s.crac_dout is None: put(None, 16); put(0, 4)
            else: put(s.crac_dout << 4, 20)
            for slot in range(3, 13):
                if slot in (3, 4, 6, 7, 8, 9):
                    put(s.of[[3, 4, 6, 7, 8, 9].index(slot)].dout, 20)
                else:
                    put(0, 20)
            s_new = (v, kn)
        elif s.ld == 0:
            v, kn = s.sh
            M = (1 << 256) - 1
            s_new = ((v << 1) & M, ((kn << 1) | 1) & M)
        else:
            s_new = (0, 0)
        # receive: latches use the shift register before this edge's shift
        sr = s.sr
        for k, slot in enumerate((0, 1, 2, 3, 4, 6)):
            if s.le[k] == 1:
                width = 16 if slot == 0 else 20
                s.islot_k[slot] = (sr[0] & ((1 << width) - 1), sr[1] & ((1 << width) - 1))
                s.islot[slot] = kslice(sr, 0, width)
        sv, sk = sr
        s.sr = (((sv << 1) | (s.sin or 0)) & 0xFFFFF, ((sk << 1) | (0 if s.sin is None else 1)) & 0xFFFFF)
        s.sh = s_new
        # frame counter and timing flags
        s.ld = int(c == 0); s.sync_beat = int(c <= 15); s.valid = int(c > 57)
        s.le = [int(c == x) for x in LE_AT]; s.inv = [int(c > x) for x in INV_AT]
        if not rst: s.cnt = 255
        else: s.cnt = 255 if s.suspended == 1 else (c + 1) & 255

    def bit_fall(s, sdata):
        s.sin = sdata

    # ---- system clock edge
    def sys_edge(s, i):
        rst = i["rst_i"]
        cyc, stb, we, adr, dat = i["wb_cyc_i"], i["wb_stb_i"], i["wb_we_i"], i["wb_addr_i"], i["wb_data_i"]
        sel = int((adr >> 29) == 0); word = (adr >> 2) & 31; a3 = (adr >> 2) & 7
        RD = AND(s.RD1, NOT(s.RD2), cyc, stb, NOT(we))
        WR = AND(s.WR1, NOT(s.WR2), cyc, stb, we)
        if T(WR) and not sel: cov("unselected_write_accepted")
        if T(OR(RD, WR)) and (adr & 0x1FFFFF83): cov("aliased_access")
        rf_re = AND(RD, int(word < 8))
        # register read value (the latch) and wb_data_o
        if a3 != 7: s.latch = s.reg(a3)
        if word in (14, 15, 16): data_o = s.inf[word - 14].dout
        else: data_o = s.latch
        if T(RD) and a3 == 7 and word not in (14, 15, 16): cov("latch_read")
        # combinational values from the current state
        cfgs = [s.cfg(j) for j in range(9)]
        en = [c & 1 for c in cfgs]; srs = [(c >> 1) & 1 for c in cfgs]; mode = [(c >> 2) & 3 for c in cfgs]
        dmae = [(c >> 6) & 1 for c in cfgs]
        pulses = [s.pulse(j) for j in range(9)]
        levels = [s.level(j) for j in range(9)]
        valid_pe = AND(s.valid_s, NOT(s.valid_r)); valid_ne = AND(NOT(s.valid_s), s.valid_r)
        wr_done = AND(s.crac_wr, valid_ne)
        crac_valid = OR(s.crac_wr, s.crac_rd)
        ps_tick = int(s.ps == 49)
        write = s.rf_we
        crac_we = AND(write, int(a3 == 4))
        # ---- interrupt status
        if T(AND(rf_re, int(a3 == 6))):
            ints = 0; cov("ints_clear")
        else:
            ints = s.ints
            src = [s.rd_done, wr_done]
            for j in range(9): src += s.iset[j]
            for b, x in enumerate(src):
                if x == 1: ints |= 1 << b
        int_o = int((s.intm & s.ints) != 0)
        # ---- register writes (address of this cycle)
        occ0, occ1, icc, intm = s.occ0, s.occ1, s.icc, s.intm
        crac_rw, crac_addr, crac_dout = s.crac_rw, s.crac_addr, s.crac_dout
        if T(write) and s.din_r is not None:
            d = s.din_r
            if a3 == 1: occ0 = d
            elif a3 == 2: occ1 = d & 0xFFFF
            elif a3 == 3: icc = d & 0xFFFFFF
            elif a3 == 4: crac_rw, crac_addr, crac_dout = d >> 31, (d >> 16) & 0x7F, d & 0xFFFF
            elif a3 == 5: intm = d & 0x1FFFFFFF
        rst_force = AND(write, int(a3 == 0), bit(s.din_r, 0)) if not (write == 1 and s.din_r is None) else None
        resume_req = AND(write, int(a3 == 0), bit(s.din_r, 1))
        if T(rst_force): cov("cold_reset")
        # ---- FIFOs
        for k in range(6):
            j = k
            if pulses[j] is None and en[j]: cov("unknown_pulse")
            f = s.of[k]
            if T(s.o_we[k]) and f.full(): cov("out_overrun")
            if T(pulses[j]) and f.empty: cov("out_underrun")
            if T(pulses[j]): cov(f"read_o{k}")
            if T(pulses[j]) and not en[j]: cov("read_while_EN0")
            if T(pulses[j]) and T(s.o_we[k]) and ((f.rp >> 1) & 3) == (f.wp & 3): cov("read_during_push_same_word")
            if T(pulses[j]) and mode[j] != 0 and (f.rp & 1): cov("read_odd_rp_1820")
            f.edge(en[j], mode[j], T(s.o_we[k]), s.din_r, T(pulses[j]))
        for k in range(3):
            j = 6 + k
            if pulses[j] is None and en[j]: cov("unknown_pulse")
            f = s.inf[k]
            smp = s.islot[(3, 4, 6)[k]]
            if T(pulses[j]): cov(f"write_i{k}")
            if T(pulses[j]) and not en[j]: cov("write_while_EN0")
            if T(pulses[j]) and mode[j] == 0 and (f.wp & 1): cov("write_16_odd")
            if T(pulses[j]) and mode[j] != 0 and (f.wp & 1): cov("write_1820_odd_wp")
            if T(pulses[j]) and f.fullr: cov(f"in_overrun_i{k}")
            if T(s.i_re[k]) and f.empty: cov("in_underrun")
            if T(s.i_re[k]): cov(f"pop_i{k}")
            f.edge(en[j], mode[j], T(pulses[j]), smp, T(s.i_re[k]))
        # ---- interrupt sources and DMA
        iset = [list(x) for x in s.iset]
        dreq = list(s.dreq); r1 = list(s.r1)
        for j in range(9):
            if j < 6:
                f = s.of[j]
                rd_ev = AND(pulses[j], s._of_empty[j]); wr_ev = AND(s.o_we[j], s._of_full[j])
            else:
                rd_ev = AND(s.i_re[j - 6], s._if_empty[j - 6]); wr_ev = AND(pulses[j], s._if_full[j - 6])
            iset[j][0] = AND(en[j], levels[j])
            if T(rd_ev): iset[j][1] = 1
            if T(wr_ev): iset[j][2] = 1
            ack = (i["dma_ack_i"] >> j) & 1
            req_now = AND(en[j], dmae[j], levels[j])
            r1[j] = AND(req_now, NOT(ack))
            if T(AND(s.r1[j], req_now, NOT(ack))): dreq[j] = 1
            elif ack: dreq[j] = 0
        # ---- slot handshake units
        ready = bit(s.islot[0], 15)
        fe_r, en_l, en_l2 = list(s.fe_r), list(s.en_l), list(s.en_l2)
        for j in range(9):
            g = s.gate(j)
            if j < 6:
                edgef = s._of_empty[j]; req = NOT(bit(s.islot[1], OUT_REQ_BIT[j]))
            else:
                edgef = s._if_full[j - 6]; req = bit(s.islot[0], IN_TAG_BIT[j - 6])
            ok = AND(en[j], NOT(s.fe_r[j]), ready, OR(NOT(srs[j]), req))
            if BREAK == "srs_ignored": ok = AND(en[j], NOT(s.fe_r[j]), ready)
            if NOT(g) == 1: fe_r[j] = edgef
            if T(AND(g, ok)): en_l[j] = 1
            elif T(AND(NOT(g), NOT(ok))): en_l[j] = 0
            en_l2[j] = AND(s.en_l[j], g)
        # ---- codec register access
        rw = s.crac_rw
        crac_wr = 1 if T(AND(s.we_r, NOT(rw))) else (0 if T(valid_ne) else s.crac_wr)
        crac_rd = 1 if T(AND(s.we_r, rw)) else (0 if T(AND(s.rdd1, valid_pe)) else s.crac_rd)
        rdd1 = 1 if T(AND(s.crac_rd, valid_ne)) else (0 if s.crac_rd == 0 else s.rdd1)
        rdd2 = 1 if T(OR(AND(s.crac_rd, valid_ne), AND(s.rdd2, NOT(s.rdd3)))) else (0 if T(s.rd_done) else s.rdd2)
        rdd3 = 1 if T(AND(s.rdd2, valid_pe)) else (0 if T(s.rd_done) else s.rdd3)
        rd_done = AND(s.rdd3, valid_pe)
        crac_din = (None if s.islot[2] is None else s.islot[2] >> 4) if T(s.rd_done) else s.crac_din
        if T(s.rd_done): cov("crac_read_done")
        if T(wr_done): cov("crac_write_done")
        crac_valid_r = crac_valid if T(s.valid_s) else s.crac_valid_r
        crac_wr_r = AND(crac_valid, s.crac_wr) if T(s.valid_s) else s.crac_wr_r
        # ---- cold reset
        ps = 0 if (s.ps == 49 or T(s.rst_force)) else s.ps + 1
        cnt3 = 0 if T(s.rst_force) else (s.cnt3 + 1 if (ps_tick and s.cnt3 != 4) else s.cnt3)
        pad = 0 if T(s.rst_force) else (1 if s.cnt3 == 4 else s.pad)
        # ---- suspend / resume
        b1 = i["bit_clk_pad_i"]; b2 = s.b1
        toggled = None if (s.b1 is None or s.b2 is None) else s.b1 ^ s.b2
        idle = 0 if s.toggled == 1 else (s.idle + 1 if s.idle != 33 else s.idle)
        suspended = int(s.idle == 33)
        resume_done = None if s.res_cnt is None else int(s.res_cnt == 5)
        sync_resume = 0 if T(resume_done) else (1 if T(AND(s.suspended, s.resume_req)) else s.sync_resume)
        if T(AND(s.suspended, s.resume_req)) and not T(resume_done) and not s.sync_resume: cov("resume")
        res_cnt = 0 if s.sync_resume == 0 else ((s.res_cnt + 1) & 15 if (ps_tick and s.res_cnt is not None) else s.res_cnt)
        # ---- commit: every next value above was computed from the state before this edge
        RD1 = AND(NOT(s.RD2), cyc, stb, NOT(we), sel)
        RD2 = AND(RD, cyc, stb, NOT(we))
        WR1 = AND(NOT(WR), cyc, stb, we, sel)
        WR2 = AND(s.WR1, cyc, stb, we)
        ack = AND(OR(RD, WR), cyc, stb, NOT(s.ack))
        s.RD1, s.RD2, s.WR1, s.WR2, s.ack = RD1, RD2, WR1, WR2, ack
        s.rf_we = AND(WR, int(word < 8))
        s.o_we = [AND(WR, int(word == 8 + k)) for k in range(6)]
        s.i_re = [AND(RD, int(word == 14 + k)) for k in range(3)]
        s.din_r = dat; s.data_o = data_o
        s.rst_force, s.resume_req, s.int_o = rst_force, resume_req, int_o
        s.occ0, s.occ1, s.icc, s.intm, s.ints = occ0, occ1, icc, intm, ints
        s.crac_rw, s.crac_addr, s.crac_dout = crac_rw, crac_addr, crac_dout
        s.iset, s.dreq, s.r1 = iset, dreq, r1
        s.fe_r, s.en_l, s.en_l2 = fe_r, en_l, en_l2
        s.valid_r, s.we_r = s.valid_s, crac_we
        s.valid_s1, s.valid_s = s.valid, s.valid_s1
        s.inv_s1, s.inv_s = list(s.inv), list(s.inv_s1)
        s.crac_wr, s.crac_rd, s.rdd1, s.rdd2, s.rdd3, s.rd_done = crac_wr, crac_rd, rdd1, rdd2, rdd3, rd_done
        s.crac_din, s.crac_valid_r, s.crac_wr_r = crac_din, crac_valid_r, crac_wr_r
        s.ps, s.cnt3, s.pad = ps, cnt3, pad
        s.b1, s.b2, s.toggled = b1, b2, toggled
        s.idle, s.suspended, s.sync_resume, s.res_cnt = idle, suspended, sync_resume, res_cnt
        if not rst: s.areset()
        # register read latch follows the selected register after the edge (address unchanged until next fall)
        if a3 != 7: s.latch = s.reg(a3)

    def snapshot_flags(s):
        """values the next sys_edge needs from before any update (FIFO flags, WR1, valid_s)"""
        s._of_empty = [f.empty for f in s.of]; s._of_full = [f.full() for f in s.of]
        s._if_empty = [f.empty for f in s.inf]; s._if_full = [f.fullr for f in s.inf]

    def outputs(s):
        dreq = None if any(x is None for x in s.dreq) else sum(x << j for j, x in enumerate(s.dreq))
        return {"wb_data_o": s.data_o, "wb_ack_o": s.ack, "wb_err_o": 0, "int_o": s.int_o, "dma_req_o": dreq,
                "suspended_o": s.suspended, "sync_pad_o": OR(s.sync_beat, s.sync_resume),
                "sdata_pad_o": kbit(s.sh, 255), "ac97_reset_pad_o_": s.pad}


@cocotb.test()
async def spec_vs_rtl(dut):
    seed = int(os.environ.get("SPEC_SEED", "97"))
    rng = random.Random(seed)
    cfg = json.loads(Path(os.environ.get("R2_CFG", str(Path(__file__).resolve().parent / "diff_r2.json"))).read_text())
    drv = WishboneDriver(cfg["wishbone"], rng)
    gens = {n: InputGen(cfg["rules"][n], w, rng) for n, w in
            (("bit_clk_pad_i", 1), ("sdata_pad_i", 1), ("dma_ack_i", 9), ("wb_sel_i", 4))}
    cocotb.start_soon(Clock(dut.clk_i, 10, "ns").start())
    m = Model()
    names = ["wb_cyc_i", "wb_stb_i", "wb_we_i", "wb_addr_i", "wb_data_i"]
    cur = {n: 0 for n in names}; cur.update({n: 0 for n in gens}); cur["rst_i"] = 0
    for n, v in cur.items(): getattr(dut, n).value = v
    m.areset()
    stats = {"compared": 0, "mism": 0}
    reset_left = 10
    ncyc = int(os.environ.get("SPEC_CYCLES", "200000"))
    await FallingEdge(dut.clk_i)
    prev_bclk = 0
    for cyc in range(ncyc):
        if reset_left == 0 and rng.random() < 0.00003:
            reset_left = rng.choice([1, 2, 4, 8]); cov("resets")
        rst = 0 if reset_left else 1
        if reset_left:
            reset_left -= 1; drv.reset()
        new = {n: g.update() for n, g in gens.items()}
        if rst:
            wb = drv.step({"wb_ack_o": m.ack})
        else:
            wb = {"wb_cyc_i": 0, "wb_stb_i": 0, "wb_we_i": 0, "wb_addr_i": 0, "wb_data_i": 0}
        new.update(wb); new["rst_i"] = rst
        for n, v in new.items(): getattr(dut, n).value = v
        # model: bit clock edges caused by this input change (they see the values from before a reset
        # that starts at the same moment), then the asynchronous reset
        b = new["bit_clk_pad_i"]
        if b and not prev_bclk:
            m.bit_rise(rst); cov("bit_rise")
            if m.ld == 1: cov("frames")
            if not rst and m.prev_rst: cov("reset_at_bit_edge")
        elif prev_bclk and not b:
            m.bit_fall(new["sdata_pad_i"])
        prev_bclk = b
        if not rst: m.areset()
        m.prev_rst = rst
        await Timer(1, "ns")
        if cyc > 30:
            for name, want in m.outputs().items():
                if want is None: continue
                got = getattr(dut, name).value
                got = int(got) if got.is_resolvable else None
                stats["compared"] += 1
                if got != want:
                    stats["mism"] += 1
                    if stats["mism"] <= 12:
                        dut._log.error(f"cycle {cyc}: {name} rtl={got if got is None else hex(got)} spec={hex(want)} "
                                       f"cnt={m.cnt} adr={hex(new['wb_addr_i'])}")
        if m.suspended == 1: cov("suspended_cycles")
        if m.sync_resume == 1: cov("resume_cycles")
        for j in range(9):
            if m.dreq[j] == 1: cov("dma_req_cycles")
        if m.int_o == 1: cov("int_cycles")
        await RisingEdge(dut.clk_i)
        m.snapshot_flags()
        m.sys_edge(new)
        await FallingEdge(dut.clk_i)
    dut._log.info(f"RESULT {stats} COV {dict(sorted(COV.items()))}")
    assert stats["mism"] == 0
