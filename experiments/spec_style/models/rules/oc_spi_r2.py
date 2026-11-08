"""Cycle model of simple_spi_top (SPI master, Wishbone slave, 4-entry FIFOs).

Derived only from spec.md. Interface per MODEL_INTERFACE.md.

Unknown tracking:
  * 1-bit and small multi-bit registers: int, or None when unknown.
  * 8-bit data values (FIFO storage, shift register, dat_o): a tuple
    (value, known_mask). A bit is known when its mask bit is 1; unknown
    bits are kept 0 in value.
  * When a control value is unknown, every possible outcome is computed and
    the results are merged: a result bit is known only if all outcomes agree.
"""

import itertools

IDLE, PHASE2, PHASE1 = 0, 1, 2

# ESPR 0..11 -> reload value N; ESPR 12..15 have no N (divider keeps value).
_N_TABLE = (0, 1, 3, 15, 31, 7, 63, 127, 255, 511, 1023, 2047)

_UNK8 = (0, 0)


# ---------------------------------------------------------------------------
# three-valued helpers (0, 1, None)
# ---------------------------------------------------------------------------
def _not(a):
    return None if a is None else 1 - a


def _and(a, b):
    if a == 0 or b == 0:
        return 0
    if a == 1 and b == 1:
        return 1
    return None


def _or(a, b):
    if a == 1 or b == 1:
        return 1
    if a == 0 and b == 0:
        return 0
    return None


def _eq(a, b):
    if a is None or b is None:
        return None
    return 1 if a == b else 0


def _bitof(x, i):
    return None if x is None else (x >> i) & 1


def _inc2(p):
    return None if p is None else (p + 1) & 3


# ---------------------------------------------------------------------------
# 8-bit (value, known_mask) helpers
# ---------------------------------------------------------------------------
def _k8(x):
    return _UNK8 if x is None else (x & 0xFF, 0xFF)


def _bmerge(a, b):
    m = a[1] & b[1] & ~(a[0] ^ b[0]) & 0xFF
    return (a[0] & m, m)


def _bit8(b, i):
    return (b[0] >> i) & 1 if (b[1] >> i) & 1 else None


def _out8(b):
    return b[0] if b[1] == 0xFF else None


def _from_bits(bits):
    """bits[i] is bit i (0, 1 or None)."""
    v = m = 0
    for i, x in enumerate(bits):
        if x is not None:
            m |= 1 << i
            v |= (x & 1) << i
    return (v, m)


def _merge(a, b):
    if isinstance(a, tuple):
        return _bmerge(a, b)
    if a is None or b is None or a != b:
        return None
    return a


def _mux(sel, a, b):
    """sel ? a : b, with an unknown sel merging both."""
    if sel == 1:
        return a
    if sel == 0:
        return b
    return _merge(a, b)


def _choices(x, domain):
    return domain if x is None else (x,)


# ---------------------------------------------------------------------------
# FIFO
# ---------------------------------------------------------------------------
class _Fifo:
    def __init__(self):
        self.st = [_UNK8] * 4   # storage entries 0..3
        self.wp = None          # 2-bit write pointer
        self.rp = None          # 2-bit read pointer
        self.g = None           # guard bit

    def flags(self):
        eq = _eq(self.wp, self.rp)
        empty = _and(eq, _not(self.g))
        full = _and(eq, self.g)
        return empty, full

    def out(self):
        if self.rp is not None:
            return self.st[self.rp]
        r = self.st[0]
        for e in self.st[1:]:
            r = _bmerge(r, e)
        return r

    def next(self, rst, spe, push, pop, data):
        """Next (storage, wp, rp, guard) from pre-edge values."""
        st = list(self.st)
        # Storage: written at every edge with a push (SPE and rst_i ignored).
        if push != 0:
            if push == 1 and self.wp is not None:
                st[self.wp] = data
            else:
                targets = range(4) if self.wp is None else (self.wp,)
                for t in targets:
                    st[t] = _bmerge(st[t], data)
        if rst == 0:
            # Pointers held at 0 by the asynchronous reset; guard rule gives 0.
            return st, 0, 0, 0
        wp = _mux(spe, _mux(push, _inc2(self.wp), self.wp), 0)
        rp = _mux(spe, _mux(pop, _inc2(self.rp), self.rp), 0)
        c_full = _and(push, _eq(_inc2(self.wp), self.rp))
        g = _mux(_not(spe), 0, _mux(c_full, 1, _mux(pop, 0, self.g)))
        return st, wp, rp, g


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------
class Model:
    def __init__(self):
        # Wishbone side
        self.spcr = None
        self.sper = None
        self.ack = None
        self.dat = _UNK8
        self.inta = None
        # FIFOs
        self.wf = _Fifo()
        self.rf = _Fifo()
        # divider
        self.div = None
        # transfer engine
        self.state = None
        self.bcnt = None
        self.sr = _UNK8
        self.sck = None
        self.popf = None
        self.pushf = None
        # transfer counter and flags
        self.tcnt = None
        self.spif = None
        self.wcol = None

    # -- asynchronous reset (rst_i = 0) ------------------------------------
    def _async_reset(self):
        self.spcr = 0x10
        self.sper = 0x00
        self.ack = 0
        for f in (self.wf, self.rf):
            f.wp = 0
            f.rp = 0

    # -- outputs -------------------------------------------------------------
    def eval(self, inp):
        if (inp['rst_i'] & 1) == 0:
            self._async_reset()
        return {
            'dat_o': _out8(self.dat),
            'ack_o': self.ack,
            'inta_o': self.inta,
            'sck_o': self.sck,
            'mosi_o': _bit8(self.sr, 7),
        }

    # -- transfer engine, one fully-resolved case ---------------------------
    def _te(self, spe, state, step, ne, cpha, bz, cpol, wf_out, miso):
        """Returns (state, bcnt, sr, sck, popf, pushf) after the edge."""
        if spe == 0:
            return (IDLE, 0, (0, 0xFF), 0, 0, 0)
        sck = self.sck
        if state == IDLE:
            if ne == 1:
                nsck = _not(sck) if cpha == 1 else cpol
                return (PHASE2, 7, wf_out, nsck, 1, 0)
            return (IDLE, 7, wf_out, cpol, 0, 0)
        if state == PHASE2:
            if step == 1:
                return (PHASE1, self.bcnt, self.sr, _not(sck), 0, 0)
            return (PHASE2, self.bcnt, self.sr, sck, 0, 0)
        # PHASE1
        if step == 1:
            v, m = self.sr
            nsr = (((v << 1) | miso) & 0xFF, ((m << 1) | 1) & 0xFF)
            if bz == 1:
                # bit counter was 0: wraps to 7, transfer ends
                return (IDLE, 7, nsr, cpol, 0, 1)
            nb = None if self.bcnt is None else (self.bcnt - 1) & 7
            return (PHASE2, nb, nsr, _not(sck), 0, 0)
        return (PHASE1, self.bcnt, self.sr, sck, 0, 0)

    # -- rising edge ------------------------------------------------------------
    def edge(self, inp):
        rst = inp['rst_i'] & 1
        if rst == 0:
            self._async_reset()   # idempotent; eval already applied it
        cyc = inp['cyc_i'] & 1
        stb = inp['stb_i'] & 1
        we = inp['we_i'] & 1
        adr = inp['adr_i'] & 3
        din = inp['dat_i'] & 0xFF
        miso = inp['miso_i'] & 1

        # ---- pre-edge values -------------------------------------------------
        spcr, sper = self.spcr, self.sper
        spie = _bitof(spcr, 7)
        spe = _bitof(spcr, 6)
        cpol = _bitof(spcr, 3)
        cpha = _bitof(spcr, 2)
        spr = None if spcr is None else spcr & 3
        icnt = None if sper is None else (sper >> 6) & 3
        spre = None if sper is None else sper & 3
        espr = None if (spr is None or spre is None) else (spre << 2) | spr

        access = cyc & stb
        wr = access & we
        rd = access & (1 - we)
        spdr_push = _and(1 if (wr and adr == 2) else 0, self.ack)
        spdr_pop = _and(1 if (rd and adr == 2) else 0, self.ack)
        spsr_write = 1 if (wr and adr == 1) else 0
        spif_clr = spsr_write & ((din >> 7) & 1)
        wcol_clr = spsr_write & ((din >> 6) & 1)

        wf, rf = self.wf, self.rf
        wf_empty, wf_full = wf.flags()
        rf_empty, rf_full = rf.flags()
        wf_out = wf.out()
        rf_out = rf.out()

        # ---- Wishbone registers ----------------------------------------------
        if rst == 0:
            n_spcr, n_sper, n_ack = 0x10, 0x00, 0
        else:
            n_spcr = (din | 0x10) if (wr and adr == 0) else spcr
            n_sper = din if (wr and adr == 3) else sper
            n_ack = _and(access, _not(self.ack))

        if adr == 0:
            n_dat = _k8(spcr)
        elif adr == 1:
            n_dat = _from_bits([rf_empty, rf_full, wf_empty, wf_full,
                                0, 0, self.wcol, self.spif])
        elif adr == 2:
            n_dat = rf_out
        else:
            n_dat = _k8(sper)

        n_inta = _and(self.spif, spie)

        # ---- serial clock divider ----------------------------------------
        div = self.div
        step = None if div is None else (1 if div == 0 else 0)
        not_idle = None if self.state is None else (1 if self.state != IDLE else 0)
        dec_cond = _and(spe, _and(_not(step), not_idle))
        if espr is None:
            reload = None
        elif espr >= 12:
            reload = div
        else:
            reload = _N_TABLE[espr]
        n_div = _mux(dec_cond, None if div is None else div - 1, reload)

        # ---- transfer engine -----------------------------------------------
        ne = _not(wf_empty)
        bz = _eq(self.bcnt, 0)
        res = None
        for c in itertools.product(_choices(spe, (0, 1)),
                                   _choices(self.state, (IDLE, PHASE2, PHASE1)),
                                   _choices(step, (0, 1)),
                                   _choices(ne, (0, 1)),
                                   _choices(cpha, (0, 1)),
                                   _choices(bz, (0, 1))):
            r = self._te(c[0], c[1], c[2], c[3], c[4], c[5], cpol, wf_out, miso)
            res = r if res is None else tuple(_merge(x, y) for x, y in zip(res, r))
        n_state, n_bcnt, n_sr, n_sck, n_popf, n_pushf = res

        # ---- FIFOs ---------------------------------------------------------
        n_wf = wf.next(rst, spe, spdr_push, self.popf, _k8(din))
        n_rf = rf.next(rst, spe, self.pushf, spdr_pop, self.sr)

        # ---- transfer counter, SPIF, WCOL ----------------------------------
        tc = self.tcnt
        tz = _eq(tc, 0)
        tdec = None if tc is None else (tc - 1) & 3
        n_tcnt = _mux(spe, _mux(self.pushf, _mux(tz, icnt, tdec), tc), icnt)

        count_done = _and(self.pushf, tz)
        overrun = _and(spdr_push, wf_full)
        n_spif = _mux(spe, _and(_or(count_done, self.spif), _not(spif_clr)), 0)
        n_wcol = _mux(spe, _and(_or(overrun, self.wcol), _not(wcol_clr)), 0)

        # ---- commit ----------------------------------------------------------
        self.spcr, self.sper, self.ack = n_spcr, n_sper, n_ack
        self.dat = n_dat
        self.inta = n_inta
        self.div = n_div
        self.state, self.bcnt, self.sr = n_state, n_bcnt, n_sr
        self.sck, self.popf, self.pushf = n_sck, n_popf, n_pushf
        self.wf.st, self.wf.wp, self.wf.rp, self.wf.g = n_wf
        self.rf.st, self.rf.wp, self.rf.rp, self.rf.g = n_rf
        self.tcnt = n_tcnt
        self.spif, self.wcol = n_spif, n_wcol
