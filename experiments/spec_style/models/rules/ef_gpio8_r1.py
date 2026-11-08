"""Cycle model of EF_GPIO8_APB, written only from spec.md and MODEL_INTERFACE.md.

State
-----
Resettable registers DATAO, DIR, IM, IC, GCLK: an int, or None while unknown
(power-up, before the first reset or a full-width write).

Per-pin state (the input path plus that pin's four RIS bits) is kept as the
exact set of states the pin can be in. One state is a tuple
    (s1, s2, pv, ris)
  s1  : first synchronizer flop
  s2  : second synchronizer flop = the pin's synchronized input (DATAI bit)
  pv  : previous-value flop
  ris : 4-bit value packing RIS bits i, 8+i, 16+i, 24+i (bit 0..3 of ris)
The input-path flops have undefined power-up values and no reset, so they start
as "any value". The unknowns of different pins are independent, so the set of
possible design states is the product of the per-pin sets. An output is
reported as a number only when it has the same value in every possible design
state; otherwise it is None.
"""

ADDR_DATAI = 0x0000
ADDR_DATAO = 0x0004
ADDR_DIR = 0x0008
ADDR_IM = 0xFF00
ADDR_MIS = 0xFF04
ADDR_RIS = 0xFF08
ADDR_IC = 0xFF0C
ADDR_GCLK = 0xFF10

BAD_READ = 0xDEADBEEF
MASK8 = 0xFF
MASK16 = 0xFFFF
MASK32 = 0xFFFFFFFF
NPINS = 8


def _nibble(word, i):
    """Bits i, 8+i, 16+i, 24+i of a 32-bit word, packed into bits 0..3."""
    return (((word >> i) & 1)
            | (((word >> (8 + i)) & 1) << 1)
            | (((word >> (16 + i)) & 1) << 2)
            | (((word >> (24 + i)) & 1) << 3))


def _unnibble(nib, i):
    """Place a packed 4-bit value back at bits i, 8+i, 16+i, 24+i."""
    return (((nib & 1) << i)
            | (((nib >> 1) & 1) << (8 + i))
            | (((nib >> 2) & 1) << (16 + i))
            | (((nib >> 3) & 1) << (24 + i)))


def _cond(s2, pv):
    """RIS set conditions for one pin, packed like _nibble.

    bit 0 (RIS i)    : synchronized input is 1
    bit 1 (RIS 8+i)  : synchronized input is 0
    bit 2 (RIS 16+i) : rising-edge flag  = s2 == 1 and pv == 0
    bit 3 (RIS 24+i) : falling-edge flag = s2 == 0 and pv == 1
    """
    rise = s2 & (1 - pv)
    fall = (1 - s2) & pv
    return s2 | ((1 - s2) << 1) | (rise << 2) | (fall << 3)


def _bit(inp, name):
    return int(inp[name]) & 1


class Model:
    def __init__(self):
        # Resettable registers: undefined at power-up.
        self.datao = None
        self.dir = None
        self.im = None
        self.ic = None
        self.gclk = None
        # Every flop of every pin (and RIS) undefined at power-up.
        anything = frozenset((s1, s2, pv, r)
                             for s1 in (0, 1)
                             for s2 in (0, 1)
                             for pv in (0, 1)
                             for r in range(16))
        self.pins = [anything] * NPINS

    # ------------------------------------------------------------------ reset
    def _apply_reset(self):
        """Asynchronous reset: DATAO, DIR, IM, IC, RIS, GCLK -> 0.
        The input-path flops (s1, s2, pv) are not affected."""
        self.datao = 0
        self.dir = 0
        self.im = 0
        self.ic = 0
        self.gclk = 0
        self.pins = [frozenset((s1, s2, pv, 0) for (s1, s2, pv, _r) in ws)
                     for ws in self.pins]

    # ------------------------------------------------------- derived values
    def _datai(self):
        val = 0
        for i, ws in enumerate(self.pins):
            vals = {w[1] for w in ws}
            if len(vals) != 1:
                return None
            val |= vals.pop() << i
        return val

    def _ris(self):
        val = 0
        for i, ws in enumerate(self.pins):
            vals = {w[3] for w in ws}
            if len(vals) != 1:
                return None
            val |= _unnibble(vals.pop(), i)
        return val

    def _mis_options(self, i):
        """Possible packed MIS values (RIS AND IM) for pin i's four bits."""
        ris_vals = {w[3] for w in self.pins[i]}
        if self.im is None:
            masks = range(16)          # IM bits unknown, independent
        else:
            masks = (_nibble(self.im, i),)
        return {r & m for r in ris_vals for m in masks}

    def _mis(self):
        val = 0
        for i in range(NPINS):
            opts = self._mis_options(i)
            if len(opts) != 1:
                return None
            val |= _unnibble(opts.pop(), i)
        return val

    def _irq(self):
        """IRQ = OR of all MIS bits. Pins are independent, so IRQ is known 1
        if some pin's MIS bits are nonzero in every possible state, known 0
        if every pin's MIS bits are zero in every possible state."""
        maybe_one = False
        for i in range(NPINS):
            opts = {o != 0 for o in self._mis_options(i)}
            if opts == {True}:
                return 1
            if True in opts:
                maybe_one = True
        return None if maybe_one else 0

    def _prdata(self, paddr):
        a = paddr & MASK16
        if a == ADDR_DATAI:
            return self._datai()
        if a == ADDR_DATAO:
            return self.datao
        if a == ADDR_DIR:
            return self.dir
        if a == ADDR_IM:
            return self.im
        if a == ADDR_MIS:
            return self._mis()
        if a == ADDR_RIS:
            return self._ris()
        if a == ADDR_GCLK:
            return self.gclk
        # IC (write-only) and every non-offset value.
        return BAD_READ

    # -------------------------------------------------------------- interface
    def eval(self, inp):
        if _bit(inp, 'PRESETn') == 0:
            self._apply_reset()
        return {
            'PRDATA': self._prdata(int(inp['PADDR'])),
            'PREADY': 1,
            'IRQ': self._irq(),
            'io_out': self.datao,
            'io_oe': self.dir,
        }

    def edge(self, inp):
        presetn = _bit(inp, 'PRESETn')
        if presetn == 0:
            # Registers are held at 0 (idempotent if eval already did it).
            self._apply_reset()
        io_in = int(inp['io_in']) & MASK8

        # All right-hand sides below use the values before the edge.
        ic_old = self.ic

        new_pins = []
        for i, ws in enumerate(self.pins):
            d = (io_in >> i) & 1
            if presetn:
                ic_opts = range(16) if ic_old is None else (_nibble(ic_old, i),)
            nws = set()
            for (s1, s2, pv, r) in ws:
                # Input path: shifts on every edge, reset or not.
                ns1, ns2, npv = d, s1, s2
                if presetn:
                    c = _cond(s2, pv)
                    for icn in ic_opts:
                        # IC bit 1 -> 0; else condition 1 -> 1; else keep.
                        nr = (~icn) & 0xF & (c | r)
                        nws.add((ns1, ns2, npv, nr))
                else:
                    nws.add((ns1, ns2, npv, 0))
            new_pins.append(frozenset(nws))
        self.pins = new_pins

        if presetn:
            wr = (_bit(inp, 'PSEL') and _bit(inp, 'PENABLE')
                  and _bit(inp, 'PWRITE'))
            a = int(inp['PADDR']) & MASK16
            wd = int(inp['PWDATA']) & MASK32
            if wr and a == ADDR_DATAO:
                self.datao = wd & MASK8
            if wr and a == ADDR_DIR:
                self.dir = wd & MASK8
            if wr and a == ADDR_IM:
                self.im = wd
            if wr and a == ADDR_GCLK:
                self.gclk = wd & 1
            # IC: takes the write, otherwise becomes 0 at every edge.
            self.ic = wd if (wr and a == ADDR_IC) else 0
        # else: all resettable registers already 0 and stay 0.
