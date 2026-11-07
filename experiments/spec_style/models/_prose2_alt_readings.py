"""HELPER, not a reader model: prose2.py with switchable ALTERNATIVE readings of spec points that
prose2's author flagged as ambiguous. PROSE2_ALT=comma-separated names (see ALT_NAMES); empty = prose2.
Used only to test whether the check stimulus would catch a reader who chose the other reading.

Original docstring follows.
Cycle model of sasc_sys, written from experiments/spec_style/oc_sasc_prose.md alone.

Interface (README "Model interface"):
  areset()           start of every cycle with rst = 0: apply the asynchronous resets
  edge(rst, inputs)  rising clock edge that ends the current cycle
  outputs()          txd_o, rts_o, full_o, empty_o, dout_o of the current cycle,
                     None where the value is unknown

Representation
  * A register holds an int, or None when its value is unknown (power-up, never reset).
  * Data registers whose bits can be known or unknown separately (FIFO entries, the
    10-bit transmit frame register, the 10-bit receive register) are (value, mask)
    pairs: bit i is known when mask bit i is 1.
  * Logic on unknowns is three-valued (0 AND x = 0, 1 OR x = 1, mux of equal values is
    that value, everything else unknown).
  * The PLL's remembered line value is never reset, so after power-up it is a truly
    unknown bit that steers the change flag and so the PLL phase. Plain three-valued
    logic would lose the link between successive phase values and wrongly report the
    sample strobe (and everything after it) as unknown. So the model keeps a small set
    of "worlds": after every edge, a world whose remembered value is unknown is split
    into one where it is 0 and one where it is 1. An output is reported only when all
    worlds agree on it; otherwise it is None.

Naming (cycle t = the cycle that the next edge ends; "x_n" = value after that edge)
  ps, ps_clr      stage 1 counter and "stage 1 done" flag
  br, br_clr      stage 2 counter and "stage 2 done" flag
  br_clr_d        stage 2 done flag one cycle earlier (for rise detection)
  rise_d1/2       rise delayed by 1 / 2 cycles; rise_d2 is the oversampling tick
  cnt             2-bit rise counter; z1 = (cnt == 0) one cycle ago, z2 = two cycles ago
  snap            transmitter's snapshot of "transmit FIFO empty" (1 = empty)
  req, busy       registered "frame requested" / "transmitter busy"
  txcnt, frame    transmit bit counter, 10-bit frame register
  txd             txd_o register
  wbp             "transmitter was busy in the cycle of the previous bit tick"
  h[k]            receiver input k cycles ago (k = 1..8): early = h[2], line = h[7],
                  previous line = h[8]
  rem             value of line at the most recent oversampling tick
  chg, phase      PLL change flag and phase
  ph1/2/3         (phase == 1) 1 / 2 / 3 cycles ago
  rxcnt, rcv      receive bit counter, registered "receiving"
  rxreg           10-bit receive register
  r9_1/2          (rxcnt == 9) 1 / 2 cycles ago
  rts             rts_o register (receive FIFO full one cycle late)
"""

import os
ALT_NAMES = {"wrap_async", "txd_async", "txd_noreset", "wbp_noreset", "chg_line_rem", "phase_new_chg",
             "cnt_unbounded", "flags_reset", "pop_makes_room", "rem_new", "txd_new_frame"}
ALT = set(filter(None, os.environ.get("PROSE2_ALT", "").split(",")))
assert ALT <= ALT_NAMES, ALT - ALT_NAMES

# ----------------------------------------------------------------------------------
# three-valued helpers
# ----------------------------------------------------------------------------------


def _bit(x):
    return None if x is None else (int(x) & 1)


def _byte(x):
    return None if x is None else (int(x) & 0xFF)


def NOT(a):
    return None if a is None else (0 if a else 1)


def AND(*xs):
    unknown = False
    for x in xs:
        if x is None:
            unknown = True
        elif not x:
            return 0
    return None if unknown else 1


def OR(*xs):
    unknown = False
    for x in xs:
        if x is None:
            unknown = True
        elif x:
            return 1
    return None if unknown else 0


def EQ(a, b):
    if a is None or b is None:
        return None
    return 1 if a == b else 0


def NE(a, b):
    if a is None or b is None:
        return None
    return 0 if a == b else 1


def MUX(sel, a, b):
    """sel ? a : b for scalars (int or None)."""
    if sel is None:
        return a if (a is not None and a == b) else None
    return a if sel else b


def INC(x, mod):
    return None if x is None else (x + 1) % mod


# bit vectors as (value, mask)
_UNK8 = (0, 0)
_UNK10 = (0, 0)


def VEC(x, width):
    if x is None:
        return (0, 0)
    full = (1 << width) - 1
    return (x & full, full)


def VMUX(sel, a, b):
    if sel is None:
        m = a[1] & b[1] & ~(a[0] ^ b[0])
        return (a[0] & m, m)
    return a if sel else b


def VBIT(v, i):
    return (v[0] >> i) & 1 if (v[1] >> i) & 1 else None


def VINT(v, width):
    full = (1 << width) - 1
    return v[0] if (v[1] & full) == full else None


def _fifo_out(mem, rp):
    """Entry at the read pointer (all entries merged when the pointer is unknown)."""
    if rp is not None:
        return mem[rp]
    out = mem[0]
    for e in mem[1:]:
        out = VMUX(None, out, e)
    return out


def _fifo_next(wp, rp, wr, mem, we, wdata, re, R):
    """One edge of a 4-entry FIFO.

    Entries are not reset: a write stores at the write pointer even during reset.
    Pointers: asynchronous reset (held at 0 while R). Wrapped flag: synchronous reset.
    Wrapped flag: set by a write whose advanced write pointer equals the read pointer;
    otherwise cleared by a read; otherwise kept.
    """
    new_mem = tuple(VMUX(AND(we, EQ(wp, i)), wdata, mem[i]) for i in range(4))
    wp_n = MUX(R, 0, MUX(we, INC(wp, 4), wp))
    rp_n = MUX(R, 0, MUX(re, INC(rp, 4), rp))
    wrap_set = AND(we, EQ(INC(wp, 4), rp))
    wr_n = MUX(R, 0, MUX(wrap_set, 1, MUX(re, 0, wr)))
    return wp_n, rp_n, wr_n, new_mem


def _phase_next(p, c):
    """PLL phase step at an oversampling tick.

    change = 0: 1->2->3->0->1.  change = 1: 0->0, 1->3, 2->0, 3->0.
    """
    if p is None:
        return None
    step0 = (p + 1) & 3
    step1 = 3 if p == 1 else 0
    return MUX(c, step1, step0)


# ----------------------------------------------------------------------------------
# one world: the full design state with three-valued values
# ----------------------------------------------------------------------------------

_FIELDS = (
    # baud generator
    'ps', 'ps_clr', 'br', 'br_clr', 'br_clr_d', 'rise_d1', 'rise_d2', 'cnt', 'z1', 'z2',
    # transmit FIFO
    'tx_wp', 'tx_rp', 'tx_wr', 'tx_mem',
    # receive FIFO
    'rx_wp', 'rx_rp', 'rx_wr', 'rx_mem',
    # transmitter
    'snap', 'req', 'busy', 'txcnt', 'frame', 'txd', 'wbp',
    # receiver
    'h', 'rem', 'chg', 'phase', 'ph1', 'ph2', 'ph3', 'rxcnt', 'rcv', 'rxreg',
    'r9_1', 'r9_2', 'rts',
)

_VEC_FIELDS = ('frame', 'rxreg')
_VECTUPLE_FIELDS = ('tx_mem', 'rx_mem')
_TUPLE_FIELDS = ('h',)


class _World(object):
    __slots__ = _FIELDS

    def __init__(self, src=None):
        if src is not None:
            for f in _FIELDS:
                setattr(self, f, getattr(src, f))
            return
        # power-up: everything unknown
        for f in _FIELDS:
            setattr(self, f, None)
        self.tx_mem = (_UNK8,) * 4
        self.rx_mem = (_UNK8,) * 4
        self.frame = _UNK10
        self.rxreg = _UNK10
        self.h = (None,) * 9  # index 0 unused

    def key(self):
        return tuple(getattr(self, f) for f in _FIELDS)

    # -- asynchronous reset: FIFO pointers and PLL phase ------------------------------
    def areset(self):
        self.tx_wp = 0
        self.tx_rp = 0
        self.rx_wp = 0
        self.rx_rp = 0
        self.phase = 1
        if "wrap_async" in ALT:   # wrapped flag counted among the async-reset "FIFO pointers"
            self.tx_wr = 0
            self.rx_wr = 0
        if "txd_async" in ALT:    # txd_o set to 1 asynchronously
            self.txd = 1

    # -- outputs of the current cycle --------------------------------------------------
    def outputs(self):
        tx_full = AND(EQ(self.tx_wp, self.tx_rp), self.tx_wr)
        rx_empty = AND(EQ(self.rx_wp, self.rx_rp), NOT(self.rx_wr))
        dout = VINT(_fifo_out(self.rx_mem, self.rx_rp), 8)
        return {
            'txd_o': self.txd,
            'rts_o': self.rts,
            'full_o': tx_full,
            'empty_o': rx_empty,
            'dout_o': dout,
        }

    # -- rising clock edge -------------------------------------------------------------
    def edge(self, rst, inp):
        rst = _bit(rst)
        if rst == 0:
            # asynchronous resets are held for the whole cycle
            self.areset()
        R = NOT(rst)  # 1 = reset active on this edge

        div0 = _byte(inp.get('div0'))
        div1 = _byte(inp.get('div1'))
        loop = _bit(inp.get('loop'))
        rxd = _bit(inp.get('rxd_i'))
        cts = _bit(inp.get('cts_i'))
        din = _byte(inp.get('din_i'))
        we = _bit(inp.get('we_i'))
        re = _bit(inp.get('re_i'))

        # ---------------- signals of the current cycle ----------------
        rise = AND(self.br_clr, NOT(self.br_clr_d))       # stage 2 done: low -> high
        os_tick = self.rise_d2                             # rise two cycles ago
        bit_tick = AND(self.z1, NOT(self.z2))              # cnt==0 last cycle, !=0 before
        strobe = AND(self.ph2, NOT(self.ph3))              # phase==1 2 ago, !=1 3 ago

        early = self.h[2]
        line = self.h[7]
        prev = self.h[8]
        rin = MUX(loop, self.txd, rxd)                     # receiver input this cycle

        tx_eq = EQ(self.tx_wp, self.tx_rp)
        tx_empty = AND(tx_eq, NOT(self.tx_wr))
        rx_eq = EQ(self.rx_wp, self.rx_rp)
        rx_full = AND(rx_eq, self.rx_wr)

        # transmitter
        start = AND(self.req, bit_tick)                    # frame starts on this edge
        tx_shift = AND(bit_tick, self.busy, NOT(start))
        tx_byte = _fifo_out(self.tx_mem, self.tx_rp)

        # receiver
        start_det = AND(NOT(self.rcv), NOT(line), prev)   # not receiving, line 0, prev 1
        rx_shift = AND(NOT(start_det), self.rcv, strobe)
        if "pop_makes_room" in ALT:   # a same-cycle re_i pop makes room
            rx_we = AND(self.r9_1, NOT(self.r9_2), NOT(AND(rx_full, NOT(re))))
        else:
            rx_we = AND(self.r9_1, NOT(self.r9_2), NOT(rx_full))
        rx_data = ((self.rxreg[0] >> 2) & 0xFF, (self.rxreg[1] >> 2) & 0xFF)

        # ---------------- baud generator ----------------
        ps_n = MUX(R, 0, MUX(self.ps_clr, 0, INC(self.ps, 256)))
        ps_clr_n = EQ(self.ps, div0)
        if "flags_reset" in ALT:      # stage done flags also cleared by reset
            ps_clr_n = MUX(R, 0, ps_clr_n)
        br_n = MUX(R, 0, MUX(self.br_clr, 0, MUX(self.ps_clr, INC(self.br, 256), self.br)))
        br_clr_n = EQ(self.br, div1)
        if "flags_reset" in ALT:
            br_clr_n = MUX(R, 0, br_clr_n)
        br_clr_d_n = self.br_clr
        rise_d1_n = rise
        rise_d2_n = self.rise_d1
        cnt_n = MUX(R, 0, MUX(rise, INC(self.cnt, 4), self.cnt))
        z1_n = EQ(self.cnt, 0)
        z2_n = self.z1

        # ---------------- FIFOs ----------------
        tx_wp_n, tx_rp_n, tx_wr_n, tx_mem_n = _fifo_next(
            self.tx_wp, self.tx_rp, self.tx_wr, self.tx_mem,
            we, VEC(din, 8), start, R)
        rx_wp_n, rx_rp_n, rx_wr_n, rx_mem_n = _fifo_next(
            self.rx_wp, self.rx_rp, self.rx_wr, self.rx_mem,
            rx_we, rx_data, re, R)

        # ---------------- transmitter ----------------
        snap_n = MUX(R, 1, MUX(bit_tick, tx_empty, self.snap))
        req_n = AND(NOT(self.snap), NOT(self.busy), NOT(cts))
        busy_n = NE(self.txcnt, 9)
        load = (0x200 | (tx_byte[0] << 1), 0x201 | (tx_byte[1] << 1))  # {1, byte, 0}
        shifted = ((self.frame[0] >> 1) | 0x200, (self.frame[1] >> 1) | 0x200)
        frame_n = VMUX(start, load, VMUX(tx_shift, shifted, self.frame))
        CM = (1 << 30) if "cnt_unbounded" in ALT else 16   # bit counter width
        txcnt_n = MUX(R, 9, MUX(start, 0, MUX(tx_shift, INC(self.txcnt, CM), self.txcnt)))
        txd_bt = MUX(OR(self.busy, self.wbp), VBIT(self.frame, 0), 1)
        if "txd_new_frame" in ALT:    # low bit of the frame register after this edge
            txd_bt = MUX(OR(self.busy, self.wbp), VBIT(frame_n, 0), 1)
        if "txd_noreset" in ALT:      # txd_o not reset at all
            txd_n = MUX(bit_tick, txd_bt, self.txd)
        else:
            txd_n = MUX(R, 1, MUX(bit_tick, txd_bt, self.txd))
        if "wbp_noreset" in ALT:      # "busy at previous bit tick" history not reset
            wbp_n = MUX(bit_tick, self.busy, self.wbp)
        else:
            wbp_n = MUX(R, 0, MUX(bit_tick, self.busy, self.wbp))

        # ---------------- receiver ----------------
        h_n = (None, rin) + self.h[1:8]
        rem_n = MUX(os_tick, line, self.rem)
        if "chg_line_rem" in ALT:     # parse: early != line OR line != remembered
            diff = OR(NE(early, line), NE(line, self.rem))
        elif "rem_new" in ALT:        # remembered value as updated on this same edge
            diff = OR(NE(early, line), NE(early, rem_n))
        else:
            diff = OR(NE(early, line), NE(early, self.rem))
        chg_n = MUX(R, 0, MUX(diff, 1, MUX(os_tick, 0, self.chg)))
        steer = chg_n if "phase_new_chg" in ALT else self.chg   # change flag after / before the edge
        phase_n = MUX(R, 1, MUX(os_tick, _phase_next(self.phase, steer), self.phase))
        ph1_n = EQ(self.phase, 1)
        ph2_n = self.ph1
        ph3_n = self.ph2
        rxcnt_n = MUX(R, 10, MUX(start_det, 0, MUX(rx_shift, INC(self.rxcnt, CM), self.rxcnt)))
        rcv_n = NE(self.rxcnt, 10)
        if line is None:
            top = (0, 0)
        else:
            top = ((line & 1) << 9, 1 << 9)
        rx_sh = ((self.rxreg[0] >> 1) | top[0], (self.rxreg[1] >> 1) | top[1])
        rxreg_n = VMUX(rx_shift, rx_sh, self.rxreg)
        r9_1_n = EQ(self.rxcnt, 9)
        r9_2_n = self.r9_1
        rts_n = rx_full

        # ---------------- commit ----------------
        self.ps, self.ps_clr = ps_n, ps_clr_n
        self.br, self.br_clr, self.br_clr_d = br_n, br_clr_n, br_clr_d_n
        self.rise_d1, self.rise_d2 = rise_d1_n, rise_d2_n
        self.cnt, self.z1, self.z2 = cnt_n, z1_n, z2_n
        self.tx_wp, self.tx_rp, self.tx_wr, self.tx_mem = tx_wp_n, tx_rp_n, tx_wr_n, tx_mem_n
        self.rx_wp, self.rx_rp, self.rx_wr, self.rx_mem = rx_wp_n, rx_rp_n, rx_wr_n, rx_mem_n
        self.snap, self.req, self.busy = snap_n, req_n, busy_n
        self.txcnt, self.frame, self.txd, self.wbp = txcnt_n, frame_n, txd_n, wbp_n
        self.h, self.rem, self.chg, self.phase = h_n, rem_n, chg_n, phase_n
        self.ph1, self.ph2, self.ph3 = ph1_n, ph2_n, ph3_n
        self.rxcnt, self.rcv, self.rxreg = rxcnt_n, rcv_n, rxreg_n
        self.r9_1, self.r9_2, self.rts = r9_1_n, r9_2_n, rts_n


def _join(worlds):
    """One world that over-approximates all given worlds (unknown where they differ)."""
    out = _World(worlds[0])
    for f in _FIELDS:
        vals = [getattr(w, f) for w in worlds]
        if all(v == vals[0] for v in vals):
            continue
        if f in _VEC_FIELDS:
            acc = vals[0]
            for v in vals[1:]:
                acc = VMUX(None, acc, v)
            setattr(out, f, acc)
        elif f in _VECTUPLE_FIELDS:
            merged = []
            for i in range(len(vals[0])):
                acc = vals[0][i]
                for v in vals[1:]:
                    acc = VMUX(None, acc, v[i])
                merged.append(acc)
            setattr(out, f, tuple(merged))
        elif f in _TUPLE_FIELDS:
            merged = []
            for i in range(len(vals[0])):
                col = [v[i] for v in vals]
                merged.append(col[0] if all(c == col[0] for c in col) else None)
            setattr(out, f, tuple(merged))
        else:
            setattr(out, f, None)
    return out


class Model(object):
    MAX_WORLDS = 16

    def __init__(self):
        self.worlds = [_World()]

    def areset(self):
        for w in self.worlds:
            w.areset()
        self._dedupe()

    def edge(self, rst, inputs):
        nxt = []
        for w in self.worlds:
            w.edge(rst, inputs)
            if w.rem is None:
                for v in (0, 1):
                    c = _World(w)
                    c.rem = v
                    nxt.append(c)
            else:
                nxt.append(w)
        self.worlds = nxt
        self._dedupe()

    def outputs(self):
        outs = [w.outputs() for w in self.worlds]
        res = {}
        for k in ('txd_o', 'rts_o', 'full_o', 'empty_o', 'dout_o'):
            v0 = outs[0][k]
            if v0 is not None and all(o[k] == v0 for o in outs[1:]):
                res[k] = int(v0)
            else:
                res[k] = None
        return res

    def _dedupe(self):
        seen = {}
        for w in self.worlds:
            seen.setdefault(w.key(), w)
        ws = list(seen.values())
        if len(ws) > self.MAX_WORLDS:
            ws = [_join(ws)]
        self.worlds = ws
