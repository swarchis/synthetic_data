"""Cycle model of sasc_sys, written only from designs/oc_sasc/spec.md (the register-table spec).

Interface (experiments/spec_style/README.md, "Model interface"):
    Model().areset()            start of every cycle with rst = 0: asynchronous resets
    Model().edge(rst, inputs)   rising edge that ends the cycle; inputs = div0, div1, loop,
                                rxd_i, cts_i, din_i, we_i, re_i during that cycle
    Model().outputs()           txd_o, rts_o, full_o, empty_o, dout_o for the current cycle
                                (int, or None when the spec does not determine the value)

Value domain
------------
Every register holds an int, or None while its value is unknown (power-up value of a register
that has not been reset / written yet). hold_reg and rxr are tuples of bits, index i = bit i.
FIFO data entries are ints, or None if never written (or written with unknown data).
Logic on unknowns is pessimistic: a result is known only if it is the same for every possible
value of the unknown inputs (e.g. 0 AND unknown = 0).

Worlds
------
A no-reset control bit that is still unknown after reset (in practice rxd_r1, which only gets a
value at the first sio_ce_x4 tick after reset, and which feeds `change` and so the DPLL phase)
would make the whole receive path unknown under plain pessimistic logic, although the DPLL
re-synchronises at the first received edge. So, on non-reset edges, the model splits the state
into concrete "worlds", one per possible value of each unknown 1-bit (or 2-bit) control
register, steps each world, and merges identical worlds again. An output is reported only when
every world gives the same known value. The number of worlds is capped; past the cap the
remaining unknowns are simply carried as None (sound, just less precise).

Readings chosen where the spec is silent or loose
-------------------------------------------------
- Every next value uses the pre-edge values of all registers (nonblocking semantics). In the
  first reset cycle the synchronous-reset registers still hold their old values, so the no-reset
  registers see those old values at the first reset edge.
- Asynchronous reset covers only wp/rp of both FIFOs and dpll_state; gb and change reset on the
  first rising edge in reset (so in the cycle rst falls, full_o = old TX gb, empty_o = not old RX gb).
- FIFO data entries keep their write rule during reset: a write in reset stores into entry 0
  (wp held at 0) without moving wp; entries keep their contents across reset.
- All registers and FIFO entries are unknown at power-up.
- 4-bit counters (tx_bit_cnt, rx_bit_cnt) wrap modulo 16.
- {a, b, c} is Verilog MSB-first concatenation: hold_reg[0] = start bit, hold_reg[8:1] = byte.
- The BRG follows the table, not the "In words" summary, where they disagree (div0 or div1
  changed to 0 mid-run).
"""

# --------------------------------------------------------------------------------------------
# three-valued helpers (None = unknown)
# --------------------------------------------------------------------------------------------


def _not(a):
    return None if a is None else 1 - a


def _and(*xs):
    r = 1
    for x in xs:
        if x == 0:
            return 0
        if x is None:
            r = None
    return r


def _or(*xs):
    r = 0
    for x in xs:
        if x == 1:
            return 1
        if x is None:
            r = None
    return r


def _eq(a, b):
    if a is None or b is None:
        return None
    return 1 if a == b else 0


def _ne(a, b):
    if a is None or b is None:
        return None
    return 1 if a != b else 0


def _merge(a, b):
    """Value that may be a or b."""
    return a if a == b else None


def _mux(c, a, b):
    """c ? a : b for scalars."""
    if c == 1:
        return a
    if c == 0:
        return b
    return a if a == b else None


def _merge_t(a, b):
    return tuple(x if x == y else None for x, y in zip(a, b))


def _mux_t(c, a, b):
    """c ? a : b for bit tuples (bitwise merge when c is unknown)."""
    if c == 1:
        return a
    if c == 0:
        return b
    return _merge_t(a, b)


def _inc(a, mod):
    return None if a is None else (a + 1) % mod


def _int_to_bits(v, n):
    if v is None:
        return (None,) * n
    return tuple((v >> i) & 1 for i in range(n))


def _bits_to_int(bits):
    v = 0
    for i, b in enumerate(bits):
        if b is None:
            return None
        v |= b << i
    return v


def _sel(mem, idx):
    """mem[idx]; idx unknown -> value only if all entries agree."""
    if idx is not None:
        return mem[idx]
    v = mem[0]
    for x in mem[1:]:
        if x != v:
            return None
    return v


def _in(v, width):
    """Normalise an input value (None, or anything not convertible to int, is unknown)."""
    if v is None:
        return None
    try:
        return int(v) & ((1 << width) - 1)
    except (TypeError, ValueError):
        return None


# DPLL next-state table: (state, change) -> next state
_DPLL = {
    (0, 0): 1, (0, 1): 0,
    (1, 0): 2, (1, 1): 3,
    (2, 0): 3, (2, 1): 0,
    (3, 0): 0, (3, 1): 0,
}


def _dpll_next(st, ch):
    if st is None:
        return None
    if ch is None:
        return _merge(_DPLL[(st, 0)], _DPLL[(st, 1)])
    return _DPLL[(st, ch)]


# --------------------------------------------------------------------------------------------
# state
# --------------------------------------------------------------------------------------------

FIELDS = (
    # baud generator (sasc_brg)
    'ps', 'ps_clr', 'br_cnt', 'br_clr', 'x4_r', 'x4_t', 'sio_ce_x4', 'cnt', 'sio_ce_r', 'sio_ce',
    # transmit FIFO
    'tf_mem', 'tf_wp', 'tf_rp', 'tf_gb',
    # receive FIFO
    'rf_mem', 'rf_wp', 'rf_rp', 'rf_gb',
    # transmitter
    'txf_empty_r', 'load', 'hold_reg', 'tx_bit_cnt', 'shift_en', 'shift_en_r', 'txd_o',
    # receiver input pipeline
    'd', 'rxd_s', 'rxd_r',
    # DPLL
    'rxd_r1', 'change', 'dpll_state', 'ce_r1', 'ce_r2', 'rx_sio_ce',
    # frame receiver
    'rx_bit_cnt', 'rx_go', 'rxr', 'rx_valid', 'rx_valid_r', 'rts_o',
)


def _power_up_state():
    s = {f: None for f in FIELDS}
    s['tf_mem'] = (None,) * 4
    s['rf_mem'] = (None,) * 4
    s['hold_reg'] = (None,) * 10
    s['rxr'] = (None,) * 10
    s['d'] = (None,) * 6
    return s


def _key(s):
    return tuple(s[f] for f in FIELDS)


def _merge_states(a, b):
    """State that may be a or b (used only if rst itself is unknown)."""
    m = {}
    for f in FIELDS:
        x, y = a[f], b[f]
        if isinstance(x, tuple):
            m[f] = _merge_t(x, y)
        else:
            m[f] = _merge(x, y)
    return m


# control registers that may be split into concrete worlds when unknown, in priority order:
# (field, tuple index or None, number of values)
_FORKABLE = (
    [('rxd_r1', None, 2), ('change', None, 2), ('dpll_state', None, 4),
     ('txd_o', None, 2), ('rxd_s', None, 2), ('rxd_r', None, 2)]
    + [('d', i, 2) for i in range(6)]
    + [('ce_r1', None, 2), ('ce_r2', None, 2), ('rx_sio_ce', None, 2), ('rx_go', None, 2),
       ('rx_valid', None, 2), ('rx_valid_r', None, 2),
       ('ps_clr', None, 2), ('br_clr', None, 2), ('x4_r', None, 2), ('x4_t', None, 2),
       ('sio_ce_x4', None, 2), ('cnt', None, 4), ('sio_ce_r', None, 2), ('sio_ce', None, 2),
       ('txf_empty_r', None, 2), ('load', None, 2), ('shift_en', None, 2),
       ('shift_en_r', None, 2),
       ('tf_gb', None, 2), ('rf_gb', None, 2),
       ('tf_wp', None, 4), ('tf_rp', None, 4), ('rf_wp', None, 4), ('rf_rp', None, 4)]
)

MAX_WORLDS = 16


def _first_unknown(s):
    for f, i, n in _FORKABLE:
        v = s[f] if i is None else s[f][i]
        if v is None:
            return f, i, n
    return None


def _with(s, f, i, v):
    t = dict(s)
    if i is None:
        t[f] = v
    else:
        lst = list(t[f])
        lst[i] = v
        t[f] = tuple(lst)
    return t


def _dedup(worlds):
    seen = {}
    for w in worlds:
        k = _key(w)
        if k not in seen:
            seen[k] = w
    return list(seen.values())


def _expand(worlds):
    """Split worlds on unknown control registers, up to MAX_WORLDS."""
    done = []
    todo = list(worlds)
    while todo:
        w = todo.pop()
        u = _first_unknown(w)
        if u is None:
            done.append(w)
            continue
        f, i, n = u
        if len(done) + len(todo) + n > MAX_WORLDS:
            done.append(w)          # keep the unknowns as None in this world
            continue
        for v in range(n):
            todo.append(_with(w, f, i, v))
    return _dedup(done)


# --------------------------------------------------------------------------------------------
# one rising clock edge for one world
# --------------------------------------------------------------------------------------------


def _fifo(mem, wp, rp, gb, we, re, din, in_reset):
    """sasc_fifo4 on one edge. Data entries have no reset (they keep their write rule in reset);
    wp/rp are held at 0 by the asynchronous reset; gb resets synchronously."""
    if we != 0:                                   # write (1) or maybe-write (None)
        m = list(mem)
        if wp is None:
            for k in range(4):
                m[k] = _merge(m[k], din)
        elif we == 1:
            m[wp] = din
        else:
            m[wp] = _merge(m[wp], din)
        mem = tuple(m)
    if in_reset:
        return mem, 0, 0, 0
    wp1 = _inc(wp, 4)
    n_wp = _mux(we, wp1, wp)
    n_rp = _mux(re, _inc(rp, 4), rp)
    n_gb = _mux(_and(we, _eq(wp1, rp)), 1, _mux(re, 0, gb))
    return mem, n_wp, n_rp, n_gb


def _step(s, rst, inp):
    if rst is None:
        return _merge_states(_step(s, 0, inp), _step(s, 1, inp))
    in_reset = (rst == 0)

    div0 = _in(inp.get('div0'), 8)
    div1 = _in(inp.get('div1'), 8)
    loop = _in(inp.get('loop'), 1)
    rxd_i = _in(inp.get('rxd_i'), 1)
    cts_i = _in(inp.get('cts_i'), 1)
    din_i = _in(inp.get('din_i'), 8)
    we_i = _in(inp.get('we_i'), 1)
    re_i = _in(inp.get('re_i'), 1)

    # ---- combinational values of the current cycle ----
    tf_same = _eq(s['tf_wp'], s['tf_rp'])
    tf_empty = _and(tf_same, _not(s['tf_gb']))
    rf_same = _eq(s['rf_wp'], s['rf_rp'])
    rf_full = _and(rf_same, s['rf_gb'])
    tf_head = _sel(s['tf_mem'], s['tf_rp'])

    sio_ce = s['sio_ce']
    load_e = _and(s['load'], sio_ce)                    # transmit FIFO read
    rx_we = _and(s['rx_valid'], _not(s['rx_valid_r']), _not(rf_full))
    rx_data = _bits_to_int(s['rxr'][2:10])              # rxr[9:2], rxr[2] = bit 0
    rxd = _mux(loop, s['txd_o'], rxd_i)
    start = _and(_eq(s['rxd_r'], 1), _eq(s['rxd_s'], 0))

    n = {}

    # ---- baud generator ----
    ps_clr = s['ps_clr']
    br_clr = s['br_clr']
    n['ps'] = 0 if in_reset else _mux(ps_clr, 0, _inc(s['ps'], 256))
    n['ps_clr'] = _eq(s['ps'], div0)
    n['br_cnt'] = 0 if in_reset else _mux(
        br_clr, 0, _mux(ps_clr, _inc(s['br_cnt'], 256), s['br_cnt']))
    n['br_clr'] = _eq(s['br_cnt'], div1)
    n['x4_r'] = br_clr
    rise = _and(br_clr, _not(s['x4_r']))
    n['x4_t'] = rise
    n['sio_ce_x4'] = s['x4_t']
    n['cnt'] = 0 if in_reset else _mux(rise, _inc(s['cnt'], 4), s['cnt'])
    cnt0 = _eq(s['cnt'], 0)
    n['sio_ce_r'] = cnt0
    n['sio_ce'] = _and(cnt0, _not(s['sio_ce_r']))

    # ---- transmitter ----
    n['txf_empty_r'] = 1 if in_reset else _mux(sio_ce, tf_empty, s['txf_empty_r'])
    n['load'] = _and(_not(s['txf_empty_r']), _not(s['shift_en']), _not(cts_i))
    shift = _and(s['shift_en'], sio_ce)
    hr = s['hold_reg']
    loaded = (0,) + _int_to_bits(tf_head, 8) + (1,)     # {1, head byte, 0}
    shifted = hr[1:] + (1,)                             # {1, hold_reg[9:1]}
    n['hold_reg'] = _mux_t(load_e, loaded, _mux_t(shift, shifted, hr))
    n['tx_bit_cnt'] = 9 if in_reset else _mux(
        load_e, 0, _mux(shift, _inc(s['tx_bit_cnt'], 16), s['tx_bit_cnt']))
    n['shift_en'] = _ne(s['tx_bit_cnt'], 9)
    n['shift_en_r'] = 0 if in_reset else _mux(sio_ce, s['shift_en'], s['shift_en_r'])
    n['txd_o'] = 1 if in_reset else _mux(
        sio_ce, _mux(_or(s['shift_en'], s['shift_en_r']), hr[0], 1), s['txd_o'])

    # ---- receiver input pipeline (no reset) ----
    d = s['d']
    n['d'] = (rxd,) + d[:5]
    n['rxd_s'] = d[5]
    n['rxd_r'] = s['rxd_s']

    # ---- DPLL ----
    x4 = s['sio_ce_x4']
    n['rxd_r1'] = _mux(x4, s['rxd_s'], s['rxd_r1'])
    chg = _or(_ne(d[1], s['rxd_r1']), _ne(d[1], s['rxd_s']))
    n['change'] = 0 if in_reset else _mux(chg, 1, _mux(x4, 0, s['change']))
    if in_reset:
        n['dpll_state'] = 1                             # held by the asynchronous reset
    else:
        n['dpll_state'] = _mux(x4, _dpll_next(s['dpll_state'], s['change']), s['dpll_state'])
    n['ce_r1'] = _eq(s['dpll_state'], 1)
    n['ce_r2'] = s['ce_r1']
    n['rx_sio_ce'] = _and(s['ce_r1'], _not(s['ce_r2']))

    # ---- frame receiver ----
    rx_go = s['rx_go']
    rx_shift = _and(rx_go, s['rx_sio_ce'])
    n['rx_bit_cnt'] = 10 if in_reset else _mux(
        _and(_not(rx_go), start), 0,
        _mux(rx_shift, _inc(s['rx_bit_cnt'], 16), s['rx_bit_cnt']))
    n['rx_go'] = _ne(s['rx_bit_cnt'], 10)
    n['rxr'] = _mux_t(rx_shift, s['rxr'][1:] + (s['rxd_s'],), s['rxr'])
    n['rx_valid'] = _eq(s['rx_bit_cnt'], 9)
    n['rx_valid_r'] = s['rx_valid']
    n['rts_o'] = rf_full

    # ---- FIFOs ----
    (n['tf_mem'], n['tf_wp'], n['tf_rp'], n['tf_gb']) = _fifo(
        s['tf_mem'], s['tf_wp'], s['tf_rp'], s['tf_gb'], we_i, load_e, din_i, in_reset)
    (n['rf_mem'], n['rf_wp'], n['rf_rp'], n['rf_gb']) = _fifo(
        s['rf_mem'], s['rf_wp'], s['rf_rp'], s['rf_gb'], rx_we, re_i, rx_data, in_reset)

    return n


def _outputs(s):
    tf_same = _eq(s['tf_wp'], s['tf_rp'])
    rf_same = _eq(s['rf_wp'], s['rf_rp'])
    return {
        'txd_o': s['txd_o'],
        'rts_o': s['rts_o'],
        'full_o': _and(tf_same, s['tf_gb']),
        'empty_o': _and(rf_same, _not(s['rf_gb'])),
        'dout_o': _sel(s['rf_mem'], s['rf_rp']),
    }


# --------------------------------------------------------------------------------------------
# harness interface
# --------------------------------------------------------------------------------------------


class Model:
    def __init__(self):
        self.worlds = [_power_up_state()]

    def areset(self):
        """rst = 0 during this cycle: FIFO pointers and dpll_state reset at once."""
        new = []
        for w in self.worlds:
            t = dict(w)
            t['tf_wp'] = 0
            t['tf_rp'] = 0
            t['rf_wp'] = 0
            t['rf_rp'] = 0
            t['dpll_state'] = 1
            new.append(t)
        self.worlds = _dedup(new)

    def edge(self, rst, inputs):
        try:
            rst = int(rst) & 1
        except (TypeError, ValueError):
            rst = None
        worlds = self.worlds
        if rst == 1:
            worlds = _expand(worlds)
        self.worlds = _dedup([_step(w, rst, inputs) for w in worlds])

    def outputs(self):
        res = None
        for w in self.worlds:
            o = _outputs(w)
            if res is None:
                res = dict(o)
            else:
                for k, v in o.items():
                    if res[k] != v:
                        res[k] = None
        return res
