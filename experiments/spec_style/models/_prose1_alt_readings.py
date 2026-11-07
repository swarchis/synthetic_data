"""Diagnostic copy of prose1.py (not a model under test): the same model, plus alternative readings of the
spec selected with the PROBE environment variable (comma-separated). With PROBE unset it is prose1.py exactly.
Used to see whether the check can tell the readings apart and which one the RTL follows. Readings:
  width5 / txw5 / rxw5      bit counters 5 bits wide (both / transmit / receive) instead of 4
  resetvals                 literal "using the reset values of the rest": not-reset logic sees the reset values of
                            the synchronously reset registers in every reset cycle, the first one included
  rv_<reg>                  the same, one register at a time (c1 c2 rc snap tx_bc txd wasbusy chg rx_bc tx_wf rx_wf)
  resetvals_out             full_o / empty_o use the wrapped flag's reset value during reset
  txd_async, wf_async       txd_o / wrapped flags reset asynchronously
  wf_postread               wrapped flag compares with the read pointer after a same-edge read
  rem_new, chg_new          change flag compares with the newly stored line / phase steps on the new change flag
  mux_after                 one delay chain per source, loop selects at the end
  func_wins                 frame/receive start and shifts beat the synchronous reset of the bit counters
  wasbusy_tick              bit ticks during reset still update the "was busy" condition
  rx_full_re                a same-cycle re_i pop makes room for a received byte
  no_mem_write_in_reset     FIFO entries are not written while rst is low
Run (from the repo root; .env is not mounted):
  docker run --rm --network none -e MODEL_FILE=/work/experiments/spec_style/models/_prose1_alt_readings.py \
    -e PROBE=resetvals -e SPEC_CYCLES=200000 -e COCOTB_RESULTS_FILE=/tmp/results.xml -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$(pwd)/experiments/spec_style":/work/experiments/spec_style:ro \
    -v "$(pwd)/scripts/spec_checks":/work/scripts/spec_checks:ro -v "$(pwd)/designs/oc_sasc":/work/designs/oc_sasc:ro \
    -w /work/experiments/spec_style rtl-env make -f Makefile.check_sasc SIM_BUILD=/tmp/sb_p1alt
Results (seed 77 unless noted): none 0; resetvals 23,548; rv_rc 29,097; rv_c1 21,511; rv_c2 155; other rv_* 0;
txd_async 14; wf_async 21; resetvals_out 21; wf_postread 500; rem_new 150,980; chg_new 144,020; mux_after 74,245;
func_wins 4,050; width5 0 (seed 2: 926, seed 3: 455); wasbusy_tick 0 (seed 2: 16, seed 6: 9,085);
no_mem_write_in_reset 0 (seed 4: 510); rx_full_re 0 on seeds 77 and 1-6.
"""
"""Cycle model of sasc_sys, written only from experiments/spec_style/oc_sasc_prose.md.

Interface (README, "Model interface"):
  Model.areset()           asynchronous resets; called at the start of every cycle with rst = 0
  Model.edge(rst, inputs)  the rising clock edge that ends the current cycle
  Model.outputs()          outputs during the current cycle; None where the value is unknown

Notation used in the comments: X[n] is the value of register X during cycle n (set by the edge
that ends cycle n-1).  Every rule of the spec is written as "next value = f(current values,
current inputs)".

Unknown values
--------------
Every register is unknown at power-up.  Data registers (FIFO entries, the transmit frame
register, the receive register, the receiver's input chain) carry per-bit / per-entry None.
Control registers use three-valued logic, and in addition, whenever a one-bit or small control
register is unknown at an edge, the model splits into "worlds", one per possible value (capped).
This matters mainly for the PLL's remembered line value, which is never reset: treating it as a
plain X would make the PLL phase unknown forever, while in fact every possible starting value
leads to the same behaviour once the PLL has seen an edge.  An output is reported only when all
worlds agree on a known value.

Readings chosen where the spec is silent or loose
-------------------------------------------------
* FIFO wrapped flag: synchronous reset (only the pointers are asynchronous), so in the first
  cycle of a reset full_o / empty_o use zeroed pointers with the old flag.
* FIFO entries keep working during reset: a write during reset stores at entry 0.
* Wrapped flag is set when (write pointer + 1) equals the read pointer's current value (before a
  read on the same edge).
* Transmit and receive bit counters are 4 bits (wrap 15 -> 0); this only shows after a reset so
  short that the one-cycle-late busy / receiving copies (not reset) push a counter past 9 / 10.
* txd_o ("1 after reset") and the "was busy at the previous bit tick" condition ("false right
  after reset") are synchronous resets.  Synchronous reset wins over every functional update.
* One-cycle-late signals (stage done flags, rise detection, tick pipelines, request, busy,
  receiving, phase-1 history, bit-counter-9 history, rts_o) are not reset and run during reset.
* Change flag compares early line with the stored remembered value (the one from the previous
  oversampling tick), also on an oversampling-tick edge; the phase step uses the change flag's
  value in that cycle (before its own update).
* The loop multiplexer is in front of the 8-stage input chain.
* A received byte is dropped when the receive FIFO is full in that cycle, even if re_i pops in
  the same cycle.
"""

_CAP = 64  # maximum number of worlds

# PROBE: comma-separated alternative readings (diagnostic copy, not the author's model)
import os as _os
PROBE = set(x for x in _os.environ.get("PROBE", "").split(",") if x)
_TXMOD = 32 if ('width5' in PROBE or 'txw5' in PROBE) else 16
_RXMOD = 32 if ('width5' in PROBE or 'rxw5' in PROBE) else 16

# ---------------------------------------------------------------------------
# Three-valued helpers (0, 1, None = unknown)
# ---------------------------------------------------------------------------


def _not(a):
    return None if a is None else 1 - a


def _and(*xs):
    unknown = False
    for x in xs:
        if x is None:
            unknown = True
        elif not x:
            return 0
    return None if unknown else 1


def _or(*xs):
    unknown = False
    for x in xs:
        if x is None:
            unknown = True
        elif x:
            return 1
    return None if unknown else 0


def _eq(a, b):
    if a is None or b is None:
        return None
    return 1 if a == b else 0


def _merge(a, b):
    """The value a register has when it is either a or b."""
    if a == b:
        return a
    if isinstance(a, tuple) and isinstance(b, tuple):
        return tuple(x if x == y else None for x, y in zip(a, b))
    return None


def _mux(sel, a, b):
    """sel ? a : b"""
    if sel is None:
        return _merge(a, b)
    return a if sel else b


def _inc(a, mod):
    return None if a is None else (a + 1) % mod


def _to_int(bits):
    """bits: tuple, LSB first; None if any bit unknown."""
    v = 0
    for i, b in enumerate(bits):
        if b is None:
            return None
        v |= b << i
    return v


def _read(mem, ptr):
    if ptr is not None:
        return mem[ptr]
    v = mem[0]
    for x in mem[1:]:
        v = _merge(v, x)
    return v


def _frame_load(byte):
    """{1 (stop), byte, 0 (start)}, start bit at the low end; tuple LSB first."""
    if byte is None:
        return (0,) + (None,) * 8 + (1,)
    return (0,) + tuple((byte >> i) & 1 for i in range(8)) + (1,)


def _phase_step(p, chg):
    if p is None:
        return None
    if chg is None:
        return _merge(_phase_step(p, 0), _phase_step(p, 1))
    if not chg:
        return (p + 1) % 4          # 1 -> 2 -> 3 -> 0 -> 1
    return 3 if p == 1 else 0       # 0->0, 1->3, 2->0, 3->0


def _fifo_next(wp, rp, wf, mem, we, din, re, rstn):
    """One edge of a 4-entry FIFO.  Pointers are reset asynchronously (held at 0 while rst is
    low, see Model.areset); the wrapped flag is reset synchronously; entries are never reset and
    are written during reset too (at the reset value of the write pointer)."""
    if 'no_mem_write_in_reset' in PROBE and rstn == 0:
        we = 0 if we is not None else None
    if we == 1 and wp is not None:
        if mem[wp] != din:
            mem = mem[:wp] + (din,) + mem[wp + 1:]
    elif we != 0:  # write enable unknown, or write pointer unknown
        m = list(mem)
        for i in (range(4) if wp is None else (wp,)):
            m[i] = _merge(m[i], din)
        mem = tuple(m)
    wp1 = _inc(wp, 4)
    nwp = _mux(rstn, _mux(we, wp1, wp), 0)
    nrp = _mux(rstn, _mux(re, _inc(rp, 4), rp), 0)
    # wrapped flag: 1 on a write whose advanced write pointer would equal the (current) read
    # pointer; otherwise a read clears it; otherwise it holds.
    rp_cmp = _mux(re, _inc(rp, 4), rp) if 'wf_postread' in PROBE else rp
    nwf = _mux(rstn, _mux(_and(we, _eq(wp1, rp_cmp)), 1, _mux(re, 0, wf)), 0)
    return nwp, nrp, nwf, mem


# ---------------------------------------------------------------------------
# State of one world
# ---------------------------------------------------------------------------

_FIELDS = (
    # transmit FIFO / receive FIFO: write ptr, read ptr, wrapped flag, entries (tuple of 4)
    'tx_wp', 'tx_rp', 'tx_wf', 'tx_mem',
    'rx_wp', 'rx_rp', 'rx_wf', 'rx_mem',
    # baud generator
    'c1',    # stage 1 counter (reset 0)
    'd1',    # stage 1 done flag: d1[n] = (c1[n-1] == div0[n-1])            (not reset)
    'c2',    # stage 2 counter (reset 0)
    'd2',    # stage 2 done flag: d2[n] = (c2[n-1] == div1[n-1])            (not reset)
    'd2p',   # d2 one cycle earlier, for rise detection                      (not reset)
    'r1',    # rise one cycle earlier                                        (not reset)
    'r2',    # rise two cycles earlier = oversampling tick                   (not reset)
    'rc',    # 2-bit rise counter (reset 0)
    'z1',    # (rc == 0) one cycle earlier                                   (not reset)
    'z2',    # (rc == 0) two cycles earlier                                  (not reset)
    # transmitter
    'snap',     # snapshot of tx FIFO empty flag, 1 = empty (reset: empty)
    'req',      # frame requested this cycle                                 (not reset)
    'busy',     # busy[n] = (tx_bc[n-1] != 9)                                (not reset)
    'tx_bc',    # transmit bit counter (reset 9)
    'frame',    # 10-bit frame register, tuple LSB first                     (not reset)
    'txd',      # txd_o register (reset 1)
    'wasbusy',  # busy in the cycle of the previous bit tick (false after reset)
    # receiver
    'chain',    # input history: chain[k] = receiver input k+1 cycles ago    (not reset)
    'rem',      # line at the most recent oversampling tick                  (not reset)
    'chg',      # PLL change flag (reset 0)
    'phase',    # PLL phase 0..3 (asynchronous reset to 1)
    'h1', 'h2', 'h3',  # (phase == 1) one, two, three cycles earlier         (not reset)
    'rx_bc',     # receive bit counter (reset 10)
    'receiving', # receiving[n] = (rx_bc[n-1] != 10)                         (not reset)
    'rx_reg',    # 10-bit receive register, tuple LSB first                  (not reset)
    'e9a',       # (rx_bc == 9) one cycle earlier                            (not reset)
    'e9b',       # (rx_bc == 9) two cycles earlier                           (not reset)
    'rts',       # rts_o register: rx FIFO full one cycle late               (not reset)
) + (('chain_t', 'chain_r') if 'mux_after' in PROBE else ())

# Control registers on which a world may be split when they are unknown.
_SPLIT_BITS = ('tx_wf', 'rx_wf', 'd1', 'd2', 'd2p', 'r1', 'r2', 'z1', 'z2', 'snap', 'req',
               'busy', 'wasbusy', 'rem', 'chg', 'h1', 'h2', 'h3', 'receiving', 'e9a', 'e9b')
_SPLIT_CHAIN = (1, 6, 7)  # early line, line, previous line
_SPLIT_SMALL = (('tx_wp', 4), ('tx_rp', 4), ('rx_wp', 4), ('rx_rp', 4), ('rc', 4),
                ('phase', 4), ('tx_bc', _TXMOD), ('rx_bc', _RXMOD))


class _World(object):
    __slots__ = _FIELDS

    def copy(self):
        w = _World()
        for f in _FIELDS:
            setattr(w, f, getattr(self, f))
        return w

    def key(self):
        return tuple(getattr(self, f) for f in _FIELDS)


def _power_up():
    w = _World()
    for f in _FIELDS:
        setattr(w, f, None)
    w.tx_mem = (None,) * 4
    w.rx_mem = (None,) * 4
    w.frame = (None,) * 10
    w.rx_reg = (None,) * 10
    w.chain = (None,) * 8
    if 'mux_after' in PROBE:
        w.chain_t = (None,) * 8
        w.chain_r = (None,) * 8
    return w


def _split(w, budget):
    pending = []
    for f in _SPLIT_BITS:
        if getattr(w, f) is None:
            pending.append((f, None, (0, 1)))
    for i in _SPLIT_CHAIN:
        if w.chain[i] is None:
            pending.append(('chain', i, (0, 1)))
    for f, n in _SPLIT_SMALL:
        if getattr(w, f) is None:
            pending.append((f, None, tuple(range(n))))
    if not pending:
        return [w]
    total = 1
    for _, _, dom in pending:
        total *= len(dom)
    if total > budget:
        return [w]  # too many: stay three-valued
    out = [w]
    for f, i, dom in pending:
        nxt = []
        for x in out:
            for v in dom:
                y = x.copy()
                if i is None:
                    setattr(y, f, v)
                else:
                    c = list(y.chain)
                    c[i] = v
                    y.chain = tuple(c)
                nxt.append(y)
        out = nxt
    return out


def _outputs(w):
    return {
        'txd_o': w.txd,
        'rts_o': w.rts,
        'full_o': _and(_eq(w.tx_wp, w.tx_rp), w.tx_wf),
        'empty_o': _and(_eq(w.rx_wp, w.rx_rp), _not(w.rx_wf)),
        # dout_o: entry at the read pointer; None if never written (or written with unknown bits)
        'dout_o': _read(w.rx_mem, w.rx_rp),
    }


def _step(w, rstn, div0, div1, loop, rxd, cts, din, we, re):
    """Next state at the rising edge that ends the current cycle.  rstn: 1 = running,
    0 = reset (synchronous resets apply; asynchronous ones are held)."""
    n = _World()
    if 'resetvals' in PROBE and rstn == 0:
        # literal "using the reset values of the rest": logic that is not reset sees the reset
        # values of the synchronously reset registers in every reset cycle, the first included
        w = w.copy()
        w.c1 = 0; w.c2 = 0; w.rc = 0; w.snap = 1; w.tx_bc = 9; w.txd = 1; w.wasbusy = 0
        w.chg = 0; w.rx_bc = 10; w.tx_wf = 0; w.rx_wf = 0
    _rv = [x[3:] for x in PROBE if x.startswith('rv_')]
    if _rv and rstn == 0:
        # same literal reading, one synchronously reset register at a time
        w = w.copy()
        _vals = {'c1': 0, 'c2': 0, 'rc': 0, 'snap': 1, 'tx_bc': 9, 'txd': 1, 'wasbusy': 0,
                 'chg': 0, 'rx_bc': 10, 'tx_wf': 0, 'rx_wf': 0}
        for _r in _rv:
            setattr(w, _r, _vals[_r])

    # ---------------- FIFO status in this cycle
    tx_empty = _and(_eq(w.tx_wp, w.tx_rp), _not(w.tx_wf))
    tx_out = _read(w.tx_mem, w.tx_rp)
    rx_full = _and(_eq(w.rx_wp, w.rx_rp), w.rx_wf)

    # ---------------- baud generator
    rise = _and(w.d2, _not(w.d2p))       # stage 2 done high now, low in the previous cycle
    os_tick = w.r2                       # oversampling tick: two cycles after a rise
    bit_tick = _and(w.z1, _not(w.z2))    # rc read 0 last cycle, did not read 0 the cycle before
    n.d1 = _eq(w.c1, div0)
    n.d2 = _eq(w.c2, div1)
    n.d2p = w.d2
    n.r1 = rise
    n.r2 = w.r1
    n.z1 = _eq(w.rc, 0)
    n.z2 = w.z1
    n.c1 = _mux(rstn, _mux(w.d1, 0, _inc(w.c1, 256)), 0)
    n.c2 = _mux(rstn, _mux(w.d2, 0, _mux(w.d1, _inc(w.c2, 256), w.c2)), 0)
    n.rc = _mux(rstn, _mux(rise, _inc(w.rc, 4), w.rc), 0)

    # ---------------- transmitter
    start = _and(w.req, bit_tick)                  # frame starts on this edge
    shift = _and(bit_tick, w.busy, _not(start))
    n.req = _and(_not(w.snap), _not(w.busy), _not(cts))
    n.busy = _not(_eq(w.tx_bc, 9))
    n.frame = _mux(start, _frame_load(tx_out),
                   _mux(shift, w.frame[1:] + (1,), w.frame))
    n.snap = _mux(rstn, _mux(bit_tick, tx_empty, w.snap), 1)
    if 'func_wins' in PROBE:   # functional update beats synchronous reset on the same edge
        n.tx_bc = _mux(start, 0, _mux(shift, _inc(w.tx_bc, _TXMOD), _mux(rstn, w.tx_bc, 9)))
    else:
        n.tx_bc = _mux(rstn, _mux(start, 0, _mux(shift, _inc(w.tx_bc, _TXMOD), w.tx_bc)), 9)
    n.txd = _mux(rstn,
                 _mux(bit_tick, _mux(_or(w.busy, w.wasbusy), w.frame[0], 1), w.txd),
                 1)
    if 'wasbusy_tick' in PROBE:  # bit ticks during reset still update it
        n.wasbusy = _mux(bit_tick, w.busy, _mux(rstn, w.wasbusy, 0))
    else:
        n.wasbusy = _mux(rstn, _mux(bit_tick, w.busy, w.wasbusy), 0)
    n.tx_wp, n.tx_rp, n.tx_wf, n.tx_mem = _fifo_next(
        w.tx_wp, w.tx_rp, w.tx_wf, w.tx_mem, we, din, start, rstn)

    # ---------------- receiver
    rx_in = _mux(loop, w.txd, rxd)
    early = w.chain[1]   # input 2 cycles earlier
    line = w.chain[6]    # input 7 cycles earlier
    prev = w.chain[7]    # input 8 cycles earlier
    n.chain = (rx_in,) + w.chain[:7]
    if 'mux_after' in PROBE:   # one chain per source, loop selects at the end
        n.chain_t = (w.txd,) + w.chain_t[:7]
        n.chain_r = (rxd,) + w.chain_r[:7]
        early = _mux(loop, w.chain_t[1], w.chain_r[1])
        line = _mux(loop, w.chain_t[6], w.chain_r[6])
        prev = _mux(loop, w.chain_t[7], w.chain_r[7])

    # clock recovery
    n.rem = _mux(os_tick, line, w.rem)
    rem_cmp = _mux(os_tick, line, w.rem) if 'rem_new' in PROBE else w.rem
    diff = _or(_not(_eq(early, line)), _not(_eq(early, rem_cmp)))
    n.chg = _mux(rstn, _mux(diff, 1, _mux(os_tick, 0, w.chg)), 0)
    chg_for_phase = n.chg if 'chg_new' in PROBE else w.chg
    n.phase = _mux(rstn, _mux(os_tick, _phase_step(w.phase, chg_for_phase), w.phase), 1)
    n.h1 = _eq(w.phase, 1)
    n.h2 = w.h1
    n.h3 = w.h2
    strobe = _and(w.h2, _not(w.h3))  # phase was 1 two cycles ago and not 1 three cycles ago

    # frames
    start_rx = _and(_not(w.receiving), _not(line), prev)
    shift_rx = _and(_not(start_rx), w.receiving, strobe)
    if 'func_wins' in PROBE:
        n.rx_bc = _mux(start_rx, 0, _mux(shift_rx, _inc(w.rx_bc, _RXMOD), _mux(rstn, w.rx_bc, 10)))
    else:
        n.rx_bc = _mux(rstn, _mux(start_rx, 0, _mux(shift_rx, _inc(w.rx_bc, _RXMOD), w.rx_bc)), 10)
    n.receiving = _not(_eq(w.rx_bc, 10))
    n.rx_reg = _mux(shift_rx, w.rx_reg[1:] + (line,), w.rx_reg)
    n.e9a = _eq(w.rx_bc, 9)
    n.e9b = w.e9a
    if 'rx_full_re' in PROBE:  # a same-cycle re_i pop makes room
        rx_we = _and(w.e9a, _not(w.e9b), _or(_not(rx_full), re))
    else:
        rx_we = _and(w.e9a, _not(w.e9b), _not(rx_full))
    rx_data = _to_int(w.rx_reg[2:])  # bits 9..2
    n.rx_wp, n.rx_rp, n.rx_wf, n.rx_mem = _fifo_next(
        w.rx_wp, w.rx_rp, w.rx_wf, w.rx_mem, rx_we, rx_data, re, rstn)
    n.rts = rx_full
    return n


def _in(inputs, name, mask):
    v = inputs.get(name)
    if v is None:
        return None
    try:
        return int(v) & mask
    except (TypeError, ValueError):
        return None


class Model(object):
    def __init__(self):
        self.worlds = [_power_up()]

    def _dedupe(self, worlds):
        if len(worlds) == 1:
            return worlds
        seen = {}
        for w in worlds:
            k = w.key()
            if k not in seen:
                seen[k] = w
        return list(seen.values())

    def areset(self):
        self._rst = True
        # FIFO pointers and the PLL phase are reset as soon as rst goes low.
        for w in self.worlds:
            w.tx_wp = w.tx_rp = 0
            w.rx_wp = w.rx_rp = 0
            w.phase = 1
            if 'txd_async' in PROBE:
                w.txd = 1
            if 'wf_async' in PROBE:
                w.tx_wf = w.rx_wf = 0
        self.worlds = self._dedupe(self.worlds)

    def edge(self, rst, inputs):
        rstn = None if rst is None else (1 if int(rst) else 0)
        div0 = _in(inputs, 'div0', 0xFF)
        div1 = _in(inputs, 'div1', 0xFF)
        loop = _in(inputs, 'loop', 1)
        rxd = _in(inputs, 'rxd_i', 1)
        cts = _in(inputs, 'cts_i', 1)
        din = _in(inputs, 'din_i', 0xFF)
        we = _in(inputs, 'we_i', 1)
        re = _in(inputs, 're_i', 1)
        out = []
        remaining = len(self.worlds)
        for w in self.worlds:
            remaining -= 1
            budget = _CAP - len(out) - remaining
            for x in _split(w, budget):
                out.append(_step(x, rstn, div0, div1, loop, rxd, cts, din, we, re))
        self.worlds = self._dedupe(out)
        self._rst = False

    def outputs(self):
        res = None
        for w in self.worlds:
            o = _outputs(w)
            if 'resetvals_out' in PROBE and getattr(self, '_rst', False):
                # outputs combinational in the wrapped flag use its reset value (0) during reset
                o['full_o'] = 0
                o['empty_o'] = 1
            if res is None:
                res = o
            else:
                for k in res:
                    if res[k] != o[k]:
                        res[k] = None
        return res
