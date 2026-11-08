"""Cycle model of simple_spi_top (SPI master, Wishbone slave port, 4-entry FIFOs).

Derived only from spec.md. Follows MODEL_INTERFACE.md: class Model with
eval(inp) -> dict of outputs for the current cycle, and edge(inp) which applies
the rising clock edge that ends the cycle.

Unknown values are represented as None. Every rule is evaluated with
three-valued logic: when a condition is unknown, all its branches are computed
and the result is kept only if every branch agrees; otherwise it is None. This
never reports a value the spec does not determine.

All edge rules use the values in the cycle that the edge ends (values before
the edge); all next values are computed first and committed together.
"""

IDLE = 'IDLE'
PHASE2 = 'PHASE2'
PHASE1 = 'PHASE1'
_STATES = (IDLE, PHASE2, PHASE1)

# ESPR -> divider reload value N. ESPR 12..15 has no N: the counter keeps its value.
_N_TABLE = {0: 0, 1: 1, 2: 3, 3: 15, 4: 31, 5: 7, 6: 63, 7: 127,
            8: 255, 9: 511, 10: 1023, 11: 2047}


# ---------------------------------------------------------------- 3-valued helpers

def _merge(a, b):
    """Value known to be a or b: known only if both are known and equal."""
    if a is None or b is None:
        return None
    return a if a == b else None


def _merge_all(vals):
    vals = list(vals)
    r = vals[0]
    for v in vals[1:]:
        r = _merge(r, v)
    return r


def _mux(c, a, b):
    """c ? a : b with c possibly unknown."""
    if c is None:
        return _merge(a, b)
    return a if c else b


def _and(*xs):
    if any(x is not None and x == 0 for x in xs):
        return 0
    if any(x is None for x in xs):
        return None
    return 1


def _or(*xs):
    if any(x is not None and x == 1 for x in xs):
        return 1
    if any(x is None for x in xs):
        return None
    return 0


def _not(x):
    return None if x is None else 1 - x


def _eq(a, b):
    if a is None or b is None:
        return None
    return 1 if a == b else 0


def _bits(v, hi, lo):
    if v is None:
        return None
    return (v >> lo) & ((1 << (hi - lo + 1)) - 1)


def _options(v, domain):
    """Concrete values a control value may take (all of domain if unknown)."""
    return list(domain) if v is None else [v]


# ---------------------------------------------------------------- FIFO

class _Fifo:
    """4 x 8-bit storage, 2-bit write/read pointers, guard bit."""

    def __init__(self):
        self.mem = [None] * 4
        self.wp = None
        self.rp = None
        self.gb = None

    def ptrs_equal(self):
        return _eq(self.wp, self.rp)

    def empty(self):
        return _and(self.ptrs_equal(), _not(self.gb))

    def full(self):
        return _and(self.ptrs_equal(), self.gb)

    def output(self):
        # "Its output is the entry that its read pointer selects, at all times."
        if self.rp is None:
            return _merge_all(self.mem)
        return self.mem[self.rp]

    def next_state(self, push, pop, din, spe, rst_n):
        """(mem, wp, rp, gb) after an edge, computed from values before it."""
        # Storage: written at every edge with a push (full FIFO, SPE=0, reset included).
        mem = []
        for i in range(4):
            written = _and(push, _eq(self.wp, i))
            mem.append(_mux(written, din, self.mem[i]))
        inc_wp = None if self.wp is None else (self.wp + 1) & 3
        inc_rp = None if self.rp is None else (self.rp + 1) & 3
        if rst_n == 0:
            # Pointers: asynchronously held at 0 during reset.
            # Guard bit: 0 at every edge at which rst_i = 0.
            return mem, 0, 0, 0
        wp = _mux(spe, _mux(push, inc_wp, self.wp), 0)
        rp = _mux(spe, _mux(pop, inc_rp, self.rp), 0)
        set_gb = _and(push, _eq(inc_wp, self.rp))
        gb = _mux(spe, _mux(set_gb, 1, _mux(pop, 0, self.gb)), 0)
        return mem, wp, rp, gb

    def commit(self, st):
        self.mem, self.wp, self.rp, self.gb = st


# ---------------------------------------------------------------- transfer engine

def _engine(spe, state, wempty, cpha, step, cpol, bcnt, bzero, shift, sck, miso, wout):
    """One edge of the transfer engine with concrete control values
    (spe, state, wempty, cpha, step, bzero). Data values may be None.
    Returns (state, bcnt, shift, sck, pop_flag, push_flag)."""
    if spe == 0:
        return (IDLE, 0, 0x00, 0, 0, 0)
    if state == IDLE:
        # bit counter 7, shift <- write FIFO output (even if empty), sck <- CPOL
        if wempty:
            return (IDLE, 7, wout, cpol, 0, 0)
        n_sck = _not(sck) if cpha == 1 else cpol
        return (PHASE2, 7, wout, n_sck, 1, 0)
    if state == PHASE2:
        if step:
            return (PHASE1, bcnt, shift, _not(sck), 0, 0)
        return (PHASE2, bcnt, shift, sck, 0, 0)
    # PHASE1
    if step:
        n_shift = None if shift is None else ((shift << 1) | miso) & 0xFF
        n_bcnt = None if bcnt is None else (bcnt - 1) & 7
        if bzero:
            return (IDLE, n_bcnt, n_shift, cpol, 0, 1)
        return (PHASE2, n_bcnt, n_shift, _not(sck), 0, 0)
    return (PHASE1, bcnt, shift, sck, 0, 0)


# ---------------------------------------------------------------- model

class Model:
    def __init__(self):
        # Power-up: every register and FIFO storage entry is unknown.
        self.spcr = None
        self.sper = None
        self.ack = None
        self.dat = None
        self.inta = None
        self.wf = _Fifo()   # write FIFO (bytes to send)
        self.rf = _Fifo()   # read FIFO (bytes received)
        self.div = None     # 12-bit divider counter
        self.state = None
        self.bcnt = None    # 3-bit bit counter
        self.shift = None   # 8-bit shift register
        self.sck = None
        self.popf = None
        self.pushf = None
        self.tcnt = None    # 2-bit transfer counter
        self.spif = None
        self.wcol = None

    # Asynchronous reset: SPCR, SPER, ack_o, both pointers of both FIFOs.
    def _async_reset(self):
        self.spcr = 0x10
        self.sper = 0x00
        self.ack = 0
        self.wf.wp = 0
        self.wf.rp = 0
        self.rf.wp = 0
        self.rf.rp = 0

    def _status(self):
        bits = [
            (7, self.spif),
            (6, self.wcol),
            (3, self.wf.full()),
            (2, self.wf.empty()),
            (1, self.rf.full()),
            (0, self.rf.empty()),
        ]
        v = 0
        for pos, b in bits:
            if b is None:
                return None
            v |= (b & 1) << pos
        return v

    def _read_value(self, adr):
        if adr == 0:
            return self.spcr
        if adr == 1:
            return self._status()
        if adr == 2:
            return self.rf.output()
        return self.sper

    def eval(self, inp):
        if (inp['rst_i'] & 1) == 0:
            self._async_reset()
        return {
            'dat_o': self.dat,
            'ack_o': self.ack,
            'inta_o': self.inta,
            'sck_o': self.sck,
            'mosi_o': _bits(self.shift, 7, 7),
        }

    def edge(self, inp):
        rst_n = inp['rst_i'] & 1
        if rst_n == 0:
            self._async_reset()   # idempotent; already applied in eval
        cyc = inp['cyc_i'] & 1
        stb = inp['stb_i'] & 1
        we = inp['we_i'] & 1
        adr = inp['adr_i'] & 3
        din = inp['dat_i'] & 0xFF
        miso = inp['miso_i'] & 1

        # Register fields (values before the edge).
        spcr, sper = self.spcr, self.sper
        spie = _bits(spcr, 7, 7)
        spe = _bits(spcr, 6, 6)
        cpol = _bits(spcr, 3, 3)
        cpha = _bits(spcr, 2, 2)
        spr = _bits(spcr, 1, 0)
        icnt = _bits(sper, 7, 6)
        spre = _bits(sper, 1, 0)
        espr = None if (spr is None or spre is None) else (spre << 2) | spr

        # Wishbone decode.
        access = cyc & stb
        wb_write = access & we
        spsr_write = 1 if (wb_write and adr == 1) else 0
        spdr_push = _and(1 if (access and we and adr == 2) else 0, self.ack)
        spdr_pop = _and(1 if (access and not we and adr == 2) else 0, self.ack)

        # ack_o, SPCR, SPER (async-reset registers: rules only at rst_i = 1 edges).
        if rst_n:
            n_ack = _and(access, _not(self.ack))
            n_spcr = (din | 0x10) if (wb_write and adr == 0) else spcr
            n_sper = din if (wb_write and adr == 3) else sper
        else:
            n_ack, n_spcr, n_sper = 0, 0x10, 0x00

        # dat_o: read value of the selected register, at every edge.
        n_dat = self._read_value(adr)

        # FIFOs.
        wfull = self.wf.full()
        wempty = self.wf.empty()
        wout = self.wf.output()
        n_wf = self.wf.next_state(spdr_push, self.popf, din, spe, rst_n)
        n_rf = self.rf.next_state(self.pushf, spdr_pop, self.shift, spe, rst_n)

        # Serial clock divider.
        step = _eq(self.div, 0)
        not_idle = None if self.state is None else (0 if self.state == IDLE else 1)
        dec_cond = _and(spe, _not(step), not_idle)
        dec = None if self.div is None else (self.div - 1) & 0xFFF
        if espr is None:
            reload = None
        elif espr >= 12:
            reload = self.div
        else:
            reload = _N_TABLE[espr]
        n_div = _mux(dec_cond, dec, reload)

        # Transfer engine: enumerate unknown control values, merge outcomes.
        bzero = _eq(self.bcnt, 0)
        outcomes = []
        for s_spe in _options(spe, (0, 1)):
            for s_state in _options(self.state, _STATES):
                for s_wempty in _options(wempty, (0, 1)):
                    for s_cpha in _options(cpha, (0, 1)):
                        for s_step in _options(step, (0, 1)):
                            for s_bz in _options(bzero, (0, 1)):
                                b = self.bcnt
                                if b is None and s_bz == 1:
                                    b = 0
                                outcomes.append(_engine(
                                    s_spe, s_state, s_wempty, s_cpha, s_step,
                                    cpol, b, s_bz, self.shift, self.sck, miso, wout))
        n_eng = tuple(_merge_all([o[i] for o in outcomes]) for i in range(6))

        # Transfer counter.
        tzero = _eq(self.tcnt, 0)
        tdec = None if self.tcnt is None else (self.tcnt - 1) & 3
        n_tcnt = _mux(spe, _mux(self.pushf, _mux(tzero, icnt, tdec), self.tcnt), icnt)

        # Status flags and interrupt.
        count_done = _and(self.pushf, tzero)
        overrun = _and(spdr_push, wfull)
        spif_clr = spsr_write & ((din >> 7) & 1)
        wcol_clr = spsr_write & ((din >> 6) & 1)
        n_spif = _mux(spe, _and(_or(count_done, self.spif), _not(spif_clr)), 0)
        n_wcol = _mux(spe, _and(_or(overrun, self.wcol), _not(wcol_clr)), 0)
        n_inta = _and(self.spif, spie)

        # Commit everything at once.
        self.ack = n_ack
        self.spcr = n_spcr
        self.sper = n_sper
        self.dat = n_dat
        self.wf.commit(n_wf)
        self.rf.commit(n_rf)
        self.div = n_div
        (self.state, self.bcnt, self.shift, self.sck,
         self.popf, self.pushf) = n_eng
        self.tcnt = n_tcnt
        self.spif = n_spif
        self.wcol = n_wcol
        self.inta = n_inta
