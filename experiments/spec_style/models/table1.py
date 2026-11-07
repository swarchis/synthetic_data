"""Cycle model of sasc_sys, written only from designs/oc_sasc/spec.md.

Interface (experiments/spec_style/README.md, "Model interface"):
  areset()            start of every cycle with rst = 0: apply the asynchronous resets
  edge(rst, inputs)   rising clock edge ending a cycle (rst = 0 means reset)
  outputs()           txd_o, rts_o, full_o, empty_o, dout_o as ints, or None if unknown

Unknown values
--------------
At power-up every register is unknown.  Control registers hold an int or None
(unknown); data registers (FIFO entries, hold_reg, rxr) hold (value, known-bit mask)
pairs, so partly known data stays partly known.

One no-reset register matters after reset: the DPLL's rxd_r1 is loaded only on a
sio_ce_x4 tick, and `change` depends on it, so the DPLL phase after reset is not fixed
by the spec until the first input edge.  Plain three-valued logic would leave the
DPLL unknown forever, so the model keeps a small set of possible states ("worlds"):
when the unknown control registers of a state allow at most SPLIT_LIMIT combinations,
the state is split into one world per combination, and identical worlds are merged.
An output is reported only when every world agrees on a known value; otherwise None.

Readings chosen where the spec is silent or loose (see also the reader's report):
  * gb (FIFO guard flag) has a reset value but is not in the asynchronous list, so it
    resets on a clock edge.  In the first cycle of a reset wp = rp = 0 already, so the
    flags show the old gb (full if gb was 1).
  * FIFO data entries have no reset and keep their write rule during reset: a write
    during reset stores into entry 0 (wp is held at 0).  Entries keep their contents
    across a reset.
  * The asynchronous reset is level-sensitive: the pointers and dpll_state stay at
    their reset values for as long as rst = 0.
  * 4-bit counters wrap mod 16 if incremented past 15.
  * Every rule reads values from before the edge: a FIFO read in the same cycle as a
    write to the same entry gets the old byte; txf_empty_r samples the flag before
    that edge's read/write.
  * Like dout_o, a never-written transmit FIFO entry is unknown; if one reaches
    hold_reg, those txd_o bits are None.
  * The prose remarks "with div0 = 0 it stays high every cycle" and "with div1 = 0 ...
    no more ticks" hold only when that value has been in place since reset; the
    tables are followed literally.
"""

SPLIT_LIMIT = 64   # split a state when its unknown control registers allow <= this many combinations
MAX_WORLDS = 128   # above this many worlds, join them back into one three-valued state

# Control registers and the number of values each can take.
CONTROL = (
    # baud generator
    ('ps', 256), ('ps_clr', 2), ('br_cnt', 256), ('br_clr', 2), ('x4_r', 2), ('x4_t', 2),
    ('sio_ce_x4', 2), ('cnt', 4), ('sio_ce_r', 2), ('sio_ce', 2),
    # FIFO pointers and guard flags (t_ = transmit FIFO, r_ = receive FIFO)
    ('t_wp', 4), ('t_rp', 4), ('t_gb', 2), ('r_wp', 4), ('r_rp', 4), ('r_gb', 2),
    # transmitter
    ('txf_empty_r', 2), ('load', 2), ('tx_bit_cnt', 16), ('shift_en', 2), ('shift_en_r', 2),
    ('txd_o', 2),
    # receiver input pipeline
    ('d0', 2), ('d1', 2), ('d2', 2), ('d3', 2), ('d4', 2), ('d5', 2), ('rxd_s', 2), ('rxd_r', 2),
    # DPLL
    ('rxd_r1', 2), ('change', 2), ('dpll_state', 4), ('ce_r1', 2), ('ce_r2', 2), ('rx_sio_ce', 2),
    # frame receiver
    ('rx_bit_cnt', 16), ('rx_go', 2), ('rx_valid', 2), ('rx_valid_r', 2), ('rts_o', 2),
)
DATA = ('t_mem', 'r_mem', 'hold_reg', 'rxr')
KEYS = tuple(k for k, _ in CONTROL) + DATA

UNKNOWN8 = (0, 0)              # (value, mask) of a fully unknown byte
DPLL_NEXT = ((1, 0), (2, 3), (3, 0), (0, 0))   # DPLL_NEXT[state][change]


# ----------------------------------------------------------------------------------
# Three-valued helpers (None = unknown)
# ----------------------------------------------------------------------------------
def _not(a):
    return None if a is None else 1 - a


def _and(a, b):
    if a == 0 or b == 0:
        return 0
    if a is None or b is None:
        return None
    return 1


def _or(a, b):
    if a == 1 or b == 1:
        return 1
    if a is None or b is None:
        return None
    return 0


def _eq(a, b):
    if a is None or b is None:
        return None
    return 1 if a == b else 0


def _ne(a, b):
    return _not(_eq(a, b))


def _inc(a, mod):
    return None if a is None else (a + 1) % mod


def _mux(sel, a, b):
    """sel ? a : b for control values."""
    if sel == 1:
        return a
    if sel == 0:
        return b
    return a if a == b else None


def _dmerge(a, b):
    """Data that is a or b: keep only the bits known and equal in both."""
    va, ma = a
    vb, mb = b
    m = ma & mb & ~(va ^ vb)
    return (va & m, m)


def _dmux(sel, a, b):
    if sel == 1:
        return a
    if sel == 0:
        return b
    return _dmerge(a, b)


def _dbit(d, i):
    v, m = d
    return (v >> i) & 1 if (m >> i) & 1 else None


# ----------------------------------------------------------------------------------
# FIFO (sasc_fifo4)
# ----------------------------------------------------------------------------------
def _flags(wp, rp, gb):
    """(empty, full)."""
    same = _eq(wp, rp)
    return _and(same, _not(gb)), _and(same, gb)


def _head(mem, rp):
    """Entry rp, combinationally."""
    if rp is not None:
        return mem[rp]
    h = mem[0]
    for e in mem[1:]:
        h = _dmerge(h, e)
    return h


def _fifo_next(wp, rp, gb, mem, we, re, din, reset):
    # Data entries have no reset: a write stores din at entry wp, also during reset.
    if we != 0:
        mem = list(mem)
        if we == 1 and wp is not None:
            mem[wp] = din
        else:   # write uncertain, or entry uncertain
            for i in ((wp,) if wp is not None else range(4)):
                mem[i] = _dmerge(mem[i], din)
        mem = tuple(mem)
    if reset:
        # wp, rp: asynchronous reset (held at 0); gb: reset on this edge.
        return 0, 0, 0, mem
    wp1 = None if wp is None else (wp + 1) & 3
    rp1 = None if rp is None else (rp + 1) & 3
    nwp = _mux(we, wp1, wp)
    nrp = _mux(re, rp1, rp)
    ngb = _mux(_and(we, _eq(wp1, rp)), 1, _mux(re, 0, gb))
    return nwp, nrp, ngb, mem


# ----------------------------------------------------------------------------------
# One world
# ----------------------------------------------------------------------------------
def _power_up():
    w = {k: None for k, _ in CONTROL}
    w['t_mem'] = (UNKNOWN8,) * 4
    w['r_mem'] = (UNKNOWN8,) * 4
    w['hold_reg'] = (0, 0)
    w['rxr'] = (0, 0)
    return w


def _async_reset(w):
    w['t_wp'] = 0
    w['t_rp'] = 0
    w['r_wp'] = 0
    w['r_rp'] = 0
    w['dpll_state'] = 1


def _dpll_next(st, ch):
    sts = range(4) if st is None else (st,)
    chs = (0, 1) if ch is None else (ch,)
    res = {DPLL_NEXT[a][b] for a in sts for b in chs}
    return res.pop() if len(res) == 1 else None


def _next(s, reset, div0, div1, loop, rxd_i, cts_i, din, we_i, re_i):
    """All registers' values after one rising edge.  `s` = values during the cycle."""
    n = {}

    # ---------------- baud generator (sasc_brg) ----------------
    ps, ps_clr = s['ps'], s['ps_clr']
    br_cnt, br_clr = s['br_cnt'], s['br_clr']
    x4_r, x4_t = s['x4_r'], s['x4_t']
    cnt, sio_ce_r = s['cnt'], s['sio_ce_r']
    sio_ce, sio_ce_x4 = s['sio_ce'], s['sio_ce_x4']

    n['ps'] = 0 if reset else _mux(ps_clr, 0, _inc(ps, 256))
    n['ps_clr'] = _eq(ps, div0)
    n['br_cnt'] = 0 if reset else _mux(br_clr, 0, _mux(ps_clr, _inc(br_cnt, 256), br_cnt))
    n['br_clr'] = _eq(br_cnt, div1)
    n['x4_r'] = br_clr
    rise = _and(br_clr, _not(x4_r))
    n['x4_t'] = rise
    n['sio_ce_x4'] = x4_t
    n['cnt'] = 0 if reset else _mux(rise, _inc(cnt, 4), cnt)
    cnt0 = _eq(cnt, 0)
    n['sio_ce_r'] = cnt0
    n['sio_ce'] = _and(cnt0, _not(sio_ce_r))

    # ---------------- transmit FIFO and transmitter ----------------
    t_empty, _t_full = _flags(s['t_wp'], s['t_rp'], s['t_gb'])
    load, shift_en, shift_en_r = s['load'], s['shift_en'], s['shift_en_r']
    txf_empty_r, tx_bit_cnt, hold = s['txf_empty_r'], s['tx_bit_cnt'], s['hold_reg']

    load_e = _and(load, sio_ce)              # also the transmit FIFO's read
    shift = _and(shift_en, sio_ce)

    n['txf_empty_r'] = 1 if reset else _mux(sio_ce, t_empty, txf_empty_r)
    n['load'] = _and(_and(_not(txf_empty_r), _not(shift_en)), _not(cts_i))
    hv, hm = _head(s['t_mem'], s['t_rp'])
    loaded = (0x200 | (hv << 1), 0x201 | (hm << 1))          # {1, head byte, 0}
    shifted = (0x200 | (hold[0] >> 1), 0x200 | (hold[1] >> 1))  # {1, hold_reg[9:1]}
    n['hold_reg'] = _dmux(load_e, loaded, _dmux(shift, shifted, hold))
    n['tx_bit_cnt'] = 9 if reset else _mux(load_e, 0, _mux(shift, _inc(tx_bit_cnt, 16), tx_bit_cnt))
    n['shift_en'] = _ne(tx_bit_cnt, 9)
    n['shift_en_r'] = 0 if reset else _mux(sio_ce, shift_en, shift_en_r)
    n['txd_o'] = 1 if reset else _mux(
        sio_ce, _mux(_or(shift_en, shift_en_r), _dbit(hold, 0), 1), s['txd_o'])
    n['t_wp'], n['t_rp'], n['t_gb'], n['t_mem'] = _fifo_next(
        s['t_wp'], s['t_rp'], s['t_gb'], s['t_mem'], we_i, load_e, din, reset)

    # ---------------- receiver input pipeline ----------------
    rxd = _mux(loop, s['txd_o'], rxd_i)
    n['d0'] = rxd
    n['d1'] = s['d0']
    n['d2'] = s['d1']
    n['d3'] = s['d2']
    n['d4'] = s['d3']
    n['d5'] = s['d4']
    n['rxd_s'] = s['d5']
    n['rxd_r'] = s['rxd_s']

    # ---------------- DPLL ----------------
    d1, rxd_s, rxd_r1 = s['d1'], s['rxd_s'], s['rxd_r1']
    change, st = s['change'], s['dpll_state']
    n['rxd_r1'] = _mux(sio_ce_x4, rxd_s, rxd_r1)
    chg = _or(_ne(d1, rxd_r1), _ne(d1, rxd_s))
    n['change'] = 0 if reset else _mux(chg, 1, _mux(sio_ce_x4, 0, change))
    n['dpll_state'] = 1 if reset else _mux(sio_ce_x4, _dpll_next(st, change), st)
    n['ce_r1'] = _eq(st, 1)
    n['ce_r2'] = s['ce_r1']
    n['rx_sio_ce'] = _and(s['ce_r1'], _not(s['ce_r2']))

    # ---------------- frame receiver and receive FIFO ----------------
    rx_go, rx_sio_ce = s['rx_go'], s['rx_sio_ce']
    rx_bit_cnt, rxr = s['rx_bit_cnt'], s['rxr']
    start = _and(_eq(s['rxd_r'], 1), _eq(rxd_s, 0))
    go = _and(_not(rx_go), start)
    smp = _and(rx_go, rx_sio_ce)
    n['rx_bit_cnt'] = 10 if reset else _mux(go, 0, _mux(smp, _inc(rx_bit_cnt, 16), rx_bit_cnt))
    n['rx_go'] = _ne(rx_bit_cnt, 10)
    if rxd_s is None:
        sv, sm = 0, 0
    else:
        sv, sm = rxd_s << 9, 0x200
    n['rxr'] = _dmux(smp, ((rxr[0] >> 1) | sv, (rxr[1] >> 1) | sm), rxr)   # {rxd_s, rxr[9:1]}
    n['rx_valid'] = _eq(rx_bit_cnt, 9)
    n['rx_valid_r'] = s['rx_valid']
    _r_empty, r_full = _flags(s['r_wp'], s['r_rp'], s['r_gb'])
    n['rts_o'] = r_full
    rx_we = _and(_and(s['rx_valid'], _not(s['rx_valid_r'])), _not(r_full))
    rdat = ((rxr[0] >> 2) & 0xFF, (rxr[1] >> 2) & 0xFF)                     # rxr[9:2]
    n['r_wp'], n['r_rp'], n['r_gb'], n['r_mem'] = _fifo_next(
        s['r_wp'], s['r_rp'], s['r_gb'], s['r_mem'], rx_we, re_i, rdat, reset)
    return n


def _world_outputs(w):
    _t_empty, t_full = _flags(w['t_wp'], w['t_rp'], w['t_gb'])
    r_empty, _r_full = _flags(w['r_wp'], w['r_rp'], w['r_gb'])
    v, m = _head(w['r_mem'], w['r_rp'])
    return (w['txd_o'], w['rts_o'], t_full, r_empty, v if m == 0xFF else None)


# ----------------------------------------------------------------------------------
# Sets of worlds
# ----------------------------------------------------------------------------------
def _key(w):
    return tuple(w[k] for k in KEYS)


def _dedupe(worlds):
    if len(worlds) < 2:
        return worlds
    seen = {}
    for w in worlds:
        seen.setdefault(_key(w), w)
    return list(seen.values())


def _split(w):
    if None not in w.values():
        return [w]
    xs = [(k, n) for k, n in CONTROL if w[k] is None]
    total = 1
    for _, n in xs:
        total *= n
        if total > SPLIT_LIMIT:
            return [w]
    out = [w]
    for k, n in xs:
        out = [dict(o, **{k: v}) for o in out for v in range(n)]
    return out


def _join(worlds):
    j = dict(worlds[0])
    for w in worlds[1:]:
        for k, _ in CONTROL:
            if j[k] != w[k]:
                j[k] = None
        for k in ('hold_reg', 'rxr'):
            j[k] = _dmerge(j[k], w[k])
        for k in ('t_mem', 'r_mem'):
            j[k] = tuple(_dmerge(a, b) for a, b in zip(j[k], w[k]))
    return j


def _in(inputs, name, mask):
    v = inputs.get(name) if hasattr(inputs, 'get') else inputs[name]
    if v is None:
        return None
    try:
        return int(v) & mask
    except (TypeError, ValueError):
        return None


class Model:
    def __init__(self):
        self.worlds = [_power_up()]

    def areset(self):
        for w in self.worlds:
            _async_reset(w)
        self.worlds = _dedupe(self.worlds)

    def edge(self, rst, inputs):
        reset = int(rst) == 0
        div0 = _in(inputs, 'div0', 0xFF)
        div1 = _in(inputs, 'div1', 0xFF)
        loop = _in(inputs, 'loop', 1)
        rxd_i = _in(inputs, 'rxd_i', 1)
        cts_i = _in(inputs, 'cts_i', 1)
        din_i = _in(inputs, 'din_i', 0xFF)
        we_i = _in(inputs, 'we_i', 1)
        re_i = _in(inputs, 're_i', 1)
        din = UNKNOWN8 if din_i is None else (din_i, 0xFF)
        new = []
        for w in self.worlds:
            if reset:
                _async_reset(w)      # rst = 0 during this cycle: async registers are held
            nw = _next(w, reset, div0, div1, loop, rxd_i, cts_i, din, we_i, re_i)
            new.extend(_split(nw))
        new = _dedupe(new)
        if len(new) > MAX_WORLDS:
            new = [_join(new)]
        self.worlds = new

    def outputs(self):
        outs = [_world_outputs(w) for w in self.worlds]
        res = {}
        for i, name in enumerate(('txd_o', 'rts_o', 'full_o', 'empty_o', 'dout_o')):
            vals = {o[i] for o in outs}
            res[name] = vals.pop() if len(vals) == 1 else None
        return res
