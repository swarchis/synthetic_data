"""Cycle model of sasc_sys, written only from experiments/spec_style/oc_sasc_prose.md.

Interface (README "Model interface"):
    areset()            start of every cycle with rst = 0: apply the asynchronous resets
    edge(rst, inputs)   rising edge that ends the current cycle
    outputs()           txd_o, rts_o, full_o, empty_o, dout_o of the current cycle (None = unknown)

Conventions
-----------
* A cycle is the time between two rising edges. Every register holds its value for a whole cycle;
  edge() computes the values for the next cycle from the values (and inputs) of the current one.
* Unknown values are None. Registers that are not reset start as None and become known as known
  values flow into them. Multi-bit data registers (frame register, receive register, FIFO entries)
  are tuples of bits, index 0 = LSB, so a partly known value stays partly known.
* Control logic is evaluated in 3-valued logic (a 0 on an AND input wins over None, etc.).
* The PLL's remembered line value is never reset, so right after reset the change flag depends on a
  value nobody knows. Instead of letting that None spread through the whole receiver, the model keeps
  one complete copy of the design per possible value ("worlds") and reports an output only when all
  worlds agree. The same is done for the receiver's line taps if they are ever unknown outside reset.
  Identical worlds are merged after every edge: there are two from reset release until the first
  edge on the receiver's line forces both PLLs to the same phase, and one after that.

Reset (spec "Reset")
--------------------
* Asynchronous (applied in areset() and held through the edge): both FIFOs' write and read pointers,
  the PLL phase.
* Synchronous (take their reset value at each rising edge while rst = 0, keep their old value in the
  first cycle of a reset): FIFO wrapped flags, both baud counters, the rise counter, the transmit
  empty snapshot, the transmit bit counter, txd_o, the "was busy at the previous bit tick" flag, the
  PLL change flag, the receive bit counter.
* Everything else (done flags, tick pipelines, busy, request, frame register, the receive input
  chain, the PLL remembered value, the strobe pipeline, receiving, the write-strobe pipeline, receive
  register, FIFO entries, rts_o) is not reset and keeps operating during reset.
"""

# ----------------------------------------------------------------------------------------------
# 3-valued helpers (values are 0, 1, ints, None)
# ----------------------------------------------------------------------------------------------


def _not(a):
    return None if a is None else 1 - a


def _and(*xs):
    res = 1
    for x in xs:
        if x == 0:
            return 0
        if x is None:
            res = None
    return res


def _or(*xs):
    res = 0
    for x in xs:
        if x == 1:
            return 1
        if x is None:
            res = None
    return res


def _eq(a, b):
    if a is None or b is None:
        return None
    return 1 if a == b else 0


def _ne(a, b):
    return _not(_eq(a, b))


def _mux(sel, a, b):
    """sel ? a : b for scalars."""
    if sel == 1:
        return a
    if sel == 0:
        return b
    return a if (a is not None and a == b) else None


def _bmux(sel, a, b):
    """sel ? a : b for bit tuples (bitwise merge when sel is unknown)."""
    if sel == 1:
        return a
    if sel == 0:
        return b
    return tuple(x if (x is not None and x == y) else None for x, y in zip(a, b))


def _inc(a, mask):
    return None if a is None else (a + 1) & mask


def _bits(v, n):
    if v is None:
        return (None,) * n
    v = int(v)
    return tuple((v >> i) & 1 for i in range(n))


def _int(bits):
    if any(b is None for b in bits):
        return None
    return sum(b << i for i, b in enumerate(bits))


def _bit(v):
    """Normalise a 1-bit input."""
    if v is None:
        return None
    return int(v) & 1


# PLL phase transitions, indexed by the current phase.
_PT_NOCHG = (1, 2, 3, 0)  # change flag 0: 1->2->3->0->1
_PT_CHG = (0, 3, 0, 0)  # change flag 1: 0->0, 1->3, 2->0, 3->0


def _ptab(phase, chg):
    ps = (0, 1, 2, 3) if phase is None else (phase,)
    cs = (0, 1) if chg is None else (chg,)
    res = {(_PT_CHG if c else _PT_NOCHG)[p] for p in ps for c in cs}
    return res.pop() if len(res) == 1 else None


def _entry(mem, ptr):
    """FIFO output: the entry at the pointer (merged over all entries if the pointer is unknown)."""
    if ptr is not None:
        return mem[ptr]
    out = mem[0]
    for e in mem[1:]:
        out = _bmux(None, out, e)
    return out


def _fifo_next(rst, wp, rp, wr, mem, we, din, re):
    """One edge of a 4-entry FIFO (spec "FIFOs").

    Entries are not reset: a write stores din at the write pointer's entry on every edge, also during
    reset (the pointers are then held at 0 by the asynchronous reset). Pointers: async reset, so held
    at 0 through an edge with rst = 0. Wrapped flag: sync reset; set by a write whose advanced write
    pointer equals the (current) read pointer, else cleared by a read, else held. Writes into a full
    FIFO and reads from an empty one are carried out anyway.
    """
    new = list(mem)
    if we != 0:
        for i in range(4):
            hit = _and(we, _eq(wp, i))
            if hit == 1:
                new[i] = din
            elif hit is None:
                new[i] = _bmux(None, din, mem[i])
    nwp = _mux(rst, _mux(we, _inc(wp, 3), wp), 0)
    nrp = _mux(rst, _mux(re, _inc(rp, 3), rp), 0)
    setc = _and(we, _eq(_inc(wp, 3), rp))
    nwr = _mux(rst, _mux(setc, 1, _mux(re, 0, wr)), 0)
    return nwp, nrp, nwr, tuple(new)


# ----------------------------------------------------------------------------------------------
# One complete copy of the design state
# ----------------------------------------------------------------------------------------------

_FIELDS = (
    # baud generator
    "c1",  # stage 1 counter (8 bit, sync reset 0)
    "d1",  # stage 1 done flag = (c1 == div0) one cycle late (not reset)
    "c2",  # stage 2 counter (8 bit, sync reset 0)
    "d2",  # stage 2 done flag = (c2 == div1) one cycle late (not reset)
    "d2p",  # d2 one cycle late, for rise detection (not reset)
    "r1",  # rise one cycle late (not reset)
    "r2",  # rise two cycles late = oversampling tick (not reset)
    "c4",  # rise counter (2 bit, sync reset 0)
    "z1",  # (c4 == 0) one cycle late (not reset)
    "z2",  # (c4 == 0) two cycles late (not reset)
    # transmitter
    "snap",  # snapshot of transmit FIFO empty (sync reset 1 = empty)
    "busy",  # (tbc != 9) one cycle late (not reset)
    "req",  # frame request (not reset)
    "frame",  # 10-bit frame register (not reset), bit tuple
    "tbc",  # transmit bit counter (4 bit, sync reset 9)
    "busy_r",  # busy in the cycle of the previous bit tick (sync reset 0)
    "txd",  # txd_o (sync reset 1)
    "tx_wp",
    "tx_rp",  # transmit FIFO pointers (async reset 0)
    "tx_wr",  # transmit FIFO wrapped flag (sync reset 0)
    "tx_mem",  # transmit FIFO entries (not reset)
    # receiver
    "chain",  # chain[k] = receiver input k+1 cycles ago (not reset)
    "mem",  # PLL: line at the most recent oversampling tick (not reset)
    "chg",  # PLL change flag (sync reset 0)
    "phase",  # PLL phase (async reset 1)
    "s1",
    "s2",
    "s3",  # (phase == 1) 1, 2, 3 cycles late (not reset)
    "rbc",  # receive bit counter (4 bit, sync reset 10)
    "recv",  # receiving = (rbc != 10) one cycle late (not reset)
    "rxr",  # 10-bit receive register (not reset), bit tuple
    "v1",
    "v2",  # (rbc == 9) 1 and 2 cycles late (not reset)
    "rx_wp",
    "rx_rp",  # receive FIFO pointers (async reset 0)
    "rx_wr",  # receive FIFO wrapped flag (sync reset 0)
    "rx_mem",  # receive FIFO entries (not reset)
    "rts",  # rts_o = receive FIFO full one cycle late (not reset)
)

_OUTS = ("txd_o", "rts_o", "full_o", "empty_o", "dout_o")

# Receiver input-chain taps
_EARLY = 1  # input 2 cycles earlier
_LINE = 6  # input 7 cycles earlier
_PREV = 7  # input 8 cycles earlier


class _World:
    __slots__ = _FIELDS

    def __init__(self):
        for f in _FIELDS:
            setattr(self, f, None)
        self.frame = (None,) * 10
        self.rxr = (None,) * 10
        self.chain = (None,) * 8
        self.tx_mem = ((None,) * 8,) * 4
        self.rx_mem = ((None,) * 8,) * 4

    def key(self):
        return tuple(getattr(self, f) for f in _FIELDS)

    def clone(self):
        w = _World.__new__(_World)
        for f in _FIELDS:
            setattr(w, f, getattr(self, f))
        return w

    # -- asynchronous reset ---------------------------------------------------------------------
    def areset(self):
        self.tx_wp = 0
        self.tx_rp = 0
        self.rx_wp = 0
        self.rx_rp = 0
        self.phase = 1

    # -- outputs of the current cycle -----------------------------------------------------------
    def outputs(self):
        tx_eq = _eq(self.tx_wp, self.tx_rp)
        rx_eq = _eq(self.rx_wp, self.rx_rp)
        return {
            "txd_o": self.txd,
            "rts_o": self.rts,
            "full_o": _and(tx_eq, self.tx_wr),
            "empty_o": _and(rx_eq, _not(self.rx_wr)),
            "dout_o": _int(_entry(self.rx_mem, self.rx_rp)),
        }

    # -- rising edge ------------------------------------------------------------------------------
    def edge(self, rst, inp):
        rst = _bit(rst)
        div0 = inp.get("div0")
        div1 = inp.get("div1")
        div0 = None if div0 is None else int(div0) & 0xFF
        div1 = None if div1 is None else int(div1) & 0xFF
        loop = _bit(inp.get("loop"))
        rxd = _bit(inp.get("rxd_i"))
        cts = _bit(inp.get("cts_i"))
        din = _bits(inp.get("din_i"), 8)
        we = _bit(inp.get("we_i"))
        re = _bit(inp.get("re_i"))

        def rv(reset_value, normal):
            # rst = 0 -> reset value, rst = 1 -> normal next value
            return _mux(rst, normal, reset_value)

        # ---- combinational values of the current cycle ----
        rise = _and(self.d2, _not(self.d2p))
        os_tick = self.r2
        bit_tick = _and(self.z1, _not(self.z2))

        tx_eq = _eq(self.tx_wp, self.tx_rp)
        tx_empty = _and(tx_eq, _not(self.tx_wr))
        tx_out = _entry(self.tx_mem, self.tx_rp)
        start = _and(self.req, bit_tick)  # a frame starts on this edge
        shift_tx = _and(bit_tick, self.busy, _not(start))

        rx_eq = _eq(self.rx_wp, self.rx_rp)
        rx_full = _and(rx_eq, self.rx_wr)
        early = self.chain[_EARLY]
        line = self.chain[_LINE]
        prev = self.chain[_PREV]
        strobe = _and(self.s2, _not(self.s3))
        start_rx = _and(_not(self.recv), _eq(line, 0), _eq(prev, 1))
        shift_rx = _and(self.recv, strobe, _not(start_rx))
        valid = _and(self.v1, _not(self.v2))
        rx_we = _and(valid, _not(rx_full))
        rx_din = self.rxr[2:10]  # bits 9..2 of the receive register -> byte bits 7..0
        rin = _mux(loop, self.txd, rxd)  # receiver input

        # ---- baud generator ----
        n_c1 = rv(0, _mux(self.d1, 0, _inc(self.c1, 0xFF)))
        n_d1 = _eq(self.c1, div0)
        n_c2 = rv(0, _mux(self.d2, 0, _mux(self.d1, _inc(self.c2, 0xFF), self.c2)))
        n_d2 = _eq(self.c2, div1)
        n_d2p = self.d2
        n_r1 = rise
        n_r2 = self.r1
        n_c4 = rv(0, _mux(rise, _inc(self.c4, 3), self.c4))
        n_z1 = _eq(self.c4, 0)
        n_z2 = self.z1

        # ---- transmitter ----
        n_snap = rv(1, _mux(bit_tick, tx_empty, self.snap))
        n_busy = _ne(self.tbc, 9)
        n_req = _and(_not(self.snap), _not(self.busy), _not(cts))
        loaded = (0,) + tuple(tx_out) + (1,)  # {1 stop, byte, 0 start}, start bit at bit 0
        shifted = self.frame[1:] + (1,)  # shift down, 1 enters at the top
        n_frame = _bmux(start, loaded, _bmux(shift_tx, shifted, self.frame))
        n_tbc = rv(9, _mux(start, 0, _mux(shift_tx, _inc(self.tbc, 0xF), self.tbc)))
        n_busy_r = rv(0, _mux(bit_tick, self.busy, self.busy_r))
        tx_bit = _mux(_or(self.busy, self.busy_r), self.frame[0], 1)
        n_txd = rv(1, _mux(bit_tick, tx_bit, self.txd))
        n_tx = _fifo_next(rst, self.tx_wp, self.tx_rp, self.tx_wr, self.tx_mem, we, din, start)

        # ---- receiver ----
        n_chain = (rin,) + self.chain[:7]
        n_mem = _mux(os_tick, line, self.mem)
        diff = _or(_ne(early, line), _ne(early, self.mem))
        n_chg = rv(0, _mux(diff, 1, _mux(os_tick, 0, self.chg)))
        n_phase = rv(1, _mux(os_tick, _ptab(self.phase, self.chg), self.phase))
        n_s1 = _eq(self.phase, 1)
        n_s2 = self.s1
        n_s3 = self.s2
        n_recv = _ne(self.rbc, 10)
        n_rbc = rv(10, _mux(start_rx, 0, _mux(shift_rx, _inc(self.rbc, 0xF), self.rbc)))
        n_rxr = _bmux(shift_rx, self.rxr[1:] + (line,), self.rxr)
        n_v1 = _eq(self.rbc, 9)
        n_v2 = self.v1
        n_rx = _fifo_next(rst, self.rx_wp, self.rx_rp, self.rx_wr, self.rx_mem, rx_we, rx_din, re)
        n_rts = rx_full

        # ---- commit ----
        self.c1, self.d1, self.c2, self.d2, self.d2p = n_c1, n_d1, n_c2, n_d2, n_d2p
        self.r1, self.r2, self.c4, self.z1, self.z2 = n_r1, n_r2, n_c4, n_z1, n_z2
        self.snap, self.busy, self.req, self.frame = n_snap, n_busy, n_req, n_frame
        self.tbc, self.busy_r, self.txd = n_tbc, n_busy_r, n_txd
        self.tx_wp, self.tx_rp, self.tx_wr, self.tx_mem = n_tx
        self.chain, self.mem, self.chg, self.phase = n_chain, n_mem, n_chg, n_phase
        self.s1, self.s2, self.s3 = n_s1, n_s2, n_s3
        self.rbc, self.recv, self.rxr, self.v1, self.v2 = n_rbc, n_recv, n_rxr, n_v1, n_v2
        self.rx_wp, self.rx_rp, self.rx_wr, self.rx_mem = n_rx
        self.rts = n_rts


# ----------------------------------------------------------------------------------------------
# Public model
# ----------------------------------------------------------------------------------------------


class Model:
    # Upper bound on the number of worlds kept; beyond it unknowns just stay None.
    MAX_WORLDS = 64

    def __init__(self):
        self._worlds = [_World()]

    # Split worlds on unknown single bits that steer the receiver's control logic. Only done
    # outside reset: during reset the change flag and the receive bit counter are forced.
    def _split(self):
        out = []
        pending = list(self._worlds)
        while pending:
            w = pending.pop()
            target = None
            if w.mem is None:
                target = ("mem", None)
            else:
                for k in (_EARLY, _LINE, _PREV):
                    if w.chain[k] is None:
                        target = ("chain", k)
                        break
            if target is None or len(out) + len(pending) + 2 > self.MAX_WORLDS:
                out.append(w)
                continue
            for v in (0, 1):
                c = w.clone()
                if target[0] == "mem":
                    c.mem = v
                else:
                    ch = list(c.chain)
                    ch[target[1]] = v
                    c.chain = tuple(ch)
                pending.append(c)
        self._worlds = out

    def _dedupe(self):
        seen = {}
        for w in self._worlds:
            seen.setdefault(w.key(), w)
        self._worlds = list(seen.values())

    def areset(self):
        for w in self._worlds:
            w.areset()
        self._dedupe()

    def edge(self, rst, inputs):
        if rst == 1:
            self._split()
        for w in self._worlds:
            w.edge(rst, inputs)
        self._dedupe()

    def outputs(self):
        outs = [w.outputs() for w in self._worlds]
        res = {}
        for k in _OUTS:
            vals = {o[k] for o in outs}
            res[k] = vals.pop() if len(vals) == 1 else None
        return res
