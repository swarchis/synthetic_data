"""Cycle model of simple_spi_top (SPI master, Wishbone slave port, two 4-entry FIFOs).

Written only from spec.md, following MODEL_INTERFACE.md.

Unknown values
--------------
At power-up every register and FIFO storage entry is unknown.
* 1-bit registers, pointers, counters, state and SPCR/SPER hold None when unknown.
* 8-bit data (FIFO storage entries, the shift register, dat_o) is a pair
  (value, known_mask), so single bits can be known while others are not.
* When a rule depends on a condition whose value is unknown, every possible
  outcome is computed and a result (bit) is known only if all outcomes agree.
* An output is reported as None when any of its bits is unknown.

Timing
------
eval(inp): applies the asynchronous reset (rst_i = 0) to SPCR, SPER, ack_o and
the four FIFO pointers, then reports the registered outputs.
edge(inp): computes every next value from the values of the cycle that the
edge ends (values before the edge), then commits them all at once.
"""

IDLE, PHASE2, PHASE1 = 0, 1, 2

# Divider reload value N for ESPR 0..11. ESPR 12..15 has no reload value.
N_TABLE = (0, 1, 3, 15, 31, 7, 63, 127, 255, 511, 1023, 2047)

UNK8 = (0, 0)  # 8-bit value with no known bit


# ---------------------------------------------------------------- helpers

def k8(v):
    """Fully known 8-bit value."""
    return (v & 0xFF, 0xFF)


def merge(a, b):
    """Combine two possible outcomes: known only where both agree."""
    if isinstance(a, tuple):
        va, ma = a
        vb, mb = b
        m = ma & mb & ~(va ^ vb) & 0xFF
        return (va & m, m)
    if a is None or b is None:
        return None
    return a if a == b else None


def merge_dict(a, b):
    return {k: merge(a[k], b[k]) for k in a}


def mux(c, a, b):
    """c ? a : b, with an unknown c giving the merge of both outcomes."""
    if c is None:
        return merge(a, b)
    return a if c else b


def t_not(a):
    return None if a is None else (0 if a else 1)


def t_and(*xs):
    unknown = False
    for x in xs:
        if x is None:
            unknown = True
        elif not x:
            return 0
    return None if unknown else 1


def t_or(*xs):
    unknown = False
    for x in xs:
        if x is None:
            unknown = True
        elif x:
            return 1
    return None if unknown else 0


def t_eq(a, b):
    if a is None or b is None:
        return None
    return 1 if a == b else 0


def field(reg, lsb, width):
    if reg is None:
        return None
    return (reg >> lsb) & ((1 << width) - 1)


def bits8(bits):
    """(value, mask) from a list of 8 tri-state bits, index = bit number."""
    v = m = 0
    for i, b in enumerate(bits):
        if b is not None:
            m |= 1 << i
            if b:
                v |= 1 << i
    return (v, m)


# ---------------------------------------------------------------- FIFO

class Fifo:
    """4 x 8-bit storage, 2-bit write and read pointers, guard bit."""

    def __init__(self):
        self.mem = [UNK8] * 4
        self.wp = None
        self.rp = None
        self.guard = None

    def async_reset(self):
        self.wp = 0
        self.rp = 0

    def output(self):
        """Entry selected by the read pointer, at all times."""
        if self.rp is None:
            r = self.mem[0]
            for e in self.mem[1:]:
                r = merge(r, e)
            return r
        return self.mem[self.rp]

    def empty(self):
        return t_and(t_eq(self.wp, self.rp), t_not(self.guard))

    def full(self):
        return t_and(t_eq(self.wp, self.rp), self.guard)

    def next(self, rst, spe, push, pop, data):
        """Next (mem, wp, rp, guard) from the values before the edge."""
        # Storage: written at every edge with a push (also with SPE = 0 or
        # rst_i = 0), at the entry that the write pointer selects.
        mem = list(self.mem)
        for i in range(4):
            sel = t_and(push, t_eq(self.wp, i))
            mem[i] = mux(sel, data, self.mem[i])

        wp_inc = None if self.wp is None else (self.wp + 1) & 3
        rp_inc = None if self.rp is None else (self.rp + 1) & 3

        # Pointers: held at 0 by the asynchronous reset while rst_i = 0;
        # otherwise 0 if SPE = 0, else advance on push/pop, else keep.
        if rst == 0:
            wp, rp = 0, 0
        else:
            wp = mux(spe, mux(push, wp_inc, self.wp), 0)
            rp = mux(spe, mux(pop, rp_inc, self.rp), 0)

        # Guard bit: first rule that applies.
        guard = mux(t_or(t_not(rst), t_not(spe)), 0,
                    mux(t_and(push, t_eq(wp_inc, self.rp)), 1,
                        mux(pop, 0, self.guard)))
        return mem, wp, rp, guard

    def commit(self, nxt):
        self.mem, self.wp, self.rp, self.guard = nxt


# ---------------------------------------------------------------- transfer engine

def engine_spe1(state, step, wempty, wout, cpol, cpha, sck, bcnt, sreg, miso):
    """Next engine values for SPE = 1 and a known state."""
    if state == IDLE:
        ne = t_not(wempty)  # write FIFO not empty
        return dict(
            state=mux(ne, PHASE2, IDLE),
            bcnt=7,
            sreg=wout,  # whether or not the write FIFO is empty
            sck=mux(t_and(ne, cpha), t_not(sck), cpol),
            popf=ne,
            pushf=0,
        )
    if state == PHASE2:
        return dict(
            state=mux(step, PHASE1, PHASE2),
            bcnt=bcnt,
            sreg=sreg,
            sck=mux(step, t_not(sck), sck),
            popf=0,
            pushf=0,
        )
    # PHASE1
    last = t_eq(bcnt, 0)  # bit counter was 0 before the edge
    shifted = (((sreg[0] << 1) | miso) & 0xFF, ((sreg[1] << 1) | 1) & 0xFF)
    bdec = None if bcnt is None else (bcnt - 1) & 7
    return dict(
        state=mux(step, mux(last, IDLE, PHASE2), PHASE1),
        bcnt=mux(step, bdec, bcnt),
        sreg=mux(step, shifted, sreg),
        sck=mux(step, mux(last, cpol, t_not(sck)), sck),
        popf=0,
        pushf=t_and(step, last),
    )


def engine_next(spe, state, step, wempty, wout, cpol, cpha, sck, bcnt, sreg, miso):
    def with_spe(s):
        if s == 0:
            return dict(state=IDLE, bcnt=0, sreg=k8(0), sck=0, popf=0, pushf=0)
        if state is None:
            r = None
            for st in (IDLE, PHASE2, PHASE1):
                x = engine_spe1(st, step, wempty, wout, cpol, cpha, sck, bcnt, sreg, miso)
                r = x if r is None else merge_dict(r, x)
            return r
        return engine_spe1(state, step, wempty, wout, cpol, cpha, sck, bcnt, sreg, miso)

    if spe is None:
        return merge_dict(with_spe(0), with_spe(1))
    return with_spe(spe)


# ---------------------------------------------------------------- model

class Model:
    def __init__(self):
        # Wishbone / registers
        self.spcr = None
        self.sper = None
        self.ack = None
        self.dat_o = UNK8
        self.inta = None
        # FIFOs
        self.wf = Fifo()  # write FIFO (bytes to send)
        self.rf = Fifo()  # read FIFO (bytes received)
        # divider
        self.dc = None
        # transfer engine
        self.state = None
        self.bcnt = None
        self.sreg = UNK8
        self.sck = None
        self.popf = None
        self.pushf = None
        # transfer counter and status flags
        self.tcnt = None
        self.spif = None
        self.wcol = None

    # asynchronous reset: SPCR, SPER, ack_o and the FIFO pointers
    def _async(self, inp):
        if (int(inp['rst_i']) & 1) == 0:
            self.spcr = 0x10
            self.sper = 0x00
            self.ack = 0
            self.wf.async_reset()
            self.rf.async_reset()

    def _outputs(self):
        dv, dm = self.dat_o
        sv, sm = self.sreg
        return {
            'dat_o': dv if dm == 0xFF else None,
            'ack_o': self.ack,
            'inta_o': self.inta,
            'sck_o': self.sck,
            'mosi_o': ((sv >> 7) & 1) if (sm & 0x80) else None,
        }

    def eval(self, inp):
        self._async(inp)
        return self._outputs()

    def edge(self, inp):
        self._async(inp)

        rst = int(inp['rst_i']) & 1
        cyc = int(inp['cyc_i']) & 1
        stb = int(inp['stb_i']) & 1
        we = int(inp['we_i']) & 1
        adr = int(inp['adr_i']) & 3
        din = int(inp['dat_i']) & 0xFF
        miso = int(inp['miso_i']) & 1
        acc = cyc & stb

        # ---- values of the cycle (before the edge)
        spcr, sper = self.spcr, self.sper
        spie = field(spcr, 7, 1)
        spe = field(spcr, 6, 1)
        cpol = field(spcr, 3, 1)
        cpha = field(spcr, 2, 1)
        spr = field(spcr, 0, 2)
        icnt = field(sper, 6, 2)
        spre = field(sper, 0, 2)
        espr = None if (spr is None or spre is None) else (spre << 2) | spr

        ack = self.ack
        a2 = 1 if (acc and adr == 2) else 0
        spdr_push = t_and(a2, we, ack)
        spdr_pop = t_and(a2, 1 - we, ack)
        spsr_write = 1 if (acc and we and adr == 1) else 0

        wf, rf = self.wf, self.rf
        w_empty, w_full = wf.empty(), wf.full()
        r_empty, r_full = rf.empty(), rf.full()
        w_out = wf.output()
        r_out = rf.output()

        step = t_eq(self.dc, 0)

        # ---- Wishbone registers
        ack_n = 0 if rst == 0 else t_and(acc, t_not(ack))

        if adr == 0:
            rd = UNK8 if spcr is None else k8(spcr)
        elif adr == 1:
            rd = bits8([r_empty, r_full, w_empty, w_full, 0, 0, self.wcol, self.spif])
        elif adr == 2:
            rd = r_out
        else:
            rd = UNK8 if sper is None else k8(sper)
        dat_n = rd

        if rst == 0:
            spcr_n, sper_n = 0x10, 0x00
        else:
            spcr_n = (din | 0x10) if (acc and we and adr == 0) else spcr
            sper_n = din if (acc and we and adr == 3) else sper

        # ---- FIFOs
        wf_n = wf.next(rst, spe, spdr_push, self.popf, k8(din))
        rf_n = rf.next(rst, spe, self.pushf, spdr_pop, self.sreg)

        # ---- serial clock divider
        dc = self.dc
        dec_cond = t_and(spe, t_not(t_eq(dc, 0)), t_not(t_eq(self.state, IDLE)))
        dc_dec = None if dc is None else (dc - 1) & 0xFFF
        if espr is None:
            dc_reload = None
        elif espr >= 12:
            dc_reload = dc
        else:
            dc_reload = N_TABLE[espr]
        dc_n = mux(dec_cond, dc_dec, dc_reload)

        # ---- transfer engine
        eng = engine_next(spe, self.state, step, w_empty, w_out, cpol, cpha,
                          self.sck, self.bcnt, self.sreg, miso)

        # ---- transfer counter
        tc = self.tcnt
        tc_dec = None if tc is None else (tc - 1) & 3
        tc_on_push = mux(t_eq(tc, 0), icnt, tc_dec)
        tcnt_n = mux(spe, mux(self.pushf, tc_on_push, tc), icnt)

        # ---- status flags and interrupt
        count_done = t_and(self.pushf, t_eq(tc, 0))
        overrun = t_and(spdr_push, w_full)
        spif_clr = 1 if (spsr_write and (din >> 7) & 1) else 0
        wcol_clr = 1 if (spsr_write and (din >> 6) & 1) else 0
        spif_n = mux(spe, t_and(t_or(count_done, self.spif), 1 - spif_clr), 0)
        wcol_n = mux(spe, t_and(t_or(overrun, self.wcol), 1 - wcol_clr), 0)
        inta_n = t_and(self.spif, spie)

        # ---- commit
        self.ack = ack_n
        self.dat_o = dat_n
        self.spcr = spcr_n
        self.sper = sper_n
        wf.commit(wf_n)
        rf.commit(rf_n)
        self.dc = dc_n
        self.state = eng['state']
        self.bcnt = eng['bcnt']
        self.sreg = eng['sreg']
        self.sck = eng['sck']
        self.popf = eng['popf']
        self.pushf = eng['pushf']
        self.tcnt = tcnt_n
        self.spif = spif_n
        self.wcol = wcol_n
        self.inta = inta_n
