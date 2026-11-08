"""Cycle-accurate model of EF_GPIO8_APB, derived only from spec.md.

Every piece of state is kept as a (value, known_mask) pair: bit b of the
state is defined only when bit b of known_mask is 1, and value has no bits
set outside known_mask. Power-up values are undefined (known_mask = 0), and
anything computed from undefined bits stays undefined, so the model never
reports a value the spec does not determine (it reports None instead).
"""

M1 = 0x1
M8 = 0xFF
M16 = 0xFFFF
M32 = 0xFFFFFFFF

# Register offsets, compared against PADDR[15:0].
OFF_DATAI = 0x0000  # R,  8 bits, no reset: the synchronized pin inputs
OFF_DATAO = 0x0004  # RW, 8 bits, reset 0
OFF_DIR = 0x0008    # RW, 8 bits, reset 0
OFF_IM = 0xFF00     # RW, 32 bits, reset 0
OFF_MIS = 0xFF04    # R,  32 bits, combinational RIS AND IM
OFF_RIS = 0xFF08    # R,  32 bits, reset 0
OFF_IC = 0xFF0C     # W,  32 bits, reset 0 (not readable)
OFF_GCLK = 0xFF10   # RW, 1 bit, reset 0

BAD_READ = 0xDEADBEEF

UNKNOWN = (0, 0)


def _known(value, mask):
    """A fully defined value of the width given by mask."""
    return (value & mask, mask)


def _get(vk, mask):
    """Integer value if every bit in mask is defined, else None."""
    value, known = vk
    if (known & mask) != mask:
        return None
    return value & mask


class Model:
    def __init__(self):
        # Registers with asynchronous reset; undefined at power-up.
        self.datao = UNKNOWN
        self.dir = UNKNOWN
        self.im = UNKNOWN
        self.ic = UNKNOWN
        self.ris = UNKNOWN
        self.gclk = UNKNOWN
        # Input-path flops; no reset; undefined at power-up.
        self.sync1 = UNKNOWN  # first synchronizer flop of each pin
        self.sync2 = UNKNOWN  # second synchronizer flop = synchronized input
        self.prev = UNKNOWN   # previous-value flop of each pin

    # ------------------------------------------------------------------ helpers
    def _apply_reset(self):
        """DATAO, DIR, IM, IC, RIS and GCLK are 0 while PRESETn is 0."""
        self.datao = _known(0, M8)
        self.dir = _known(0, M8)
        self.im = _known(0, M32)
        self.ic = _known(0, M32)
        self.ris = _known(0, M32)
        self.gclk = _known(0, M1)

    def _mis(self):
        """MIS = RIS AND IM, bit by bit, with undefined-bit tracking."""
        rv, rk = self.ris
        iv, ik = self.im
        one = rv & rk & iv & ik & M32
        zero = ((rk & ~rv) | (ik & ~iv)) & M32
        return (one, (one | zero) & M32)

    def _conditions(self):
        """RIS conditions for the current cycle.

        Returns (known_one, known_zero) 32-bit masks; a bit in neither mask
        has an undefined condition.
        """
        sv, sk = self.sync2
        pv, pk = self.prev
        s_one = sv & sk & M8
        s_zero = ~sv & sk & M8
        p_one = pv & pk & M8
        p_zero = ~pv & pk & M8
        # bits 0..7: synchronized input is 1
        hi_one, hi_zero = s_one, s_zero
        # bits 8..15: synchronized input is 0
        lo_one, lo_zero = s_zero, s_one
        # bits 16..23: rising-edge flag (sync is 1 and previous-value flop is 0)
        re_one = s_one & p_zero
        re_zero = s_zero | p_one
        # bits 24..31: falling-edge flag (sync is 0 and previous-value flop is 1)
        fe_one = s_zero & p_one
        fe_zero = s_one | p_zero
        one = hi_one | (lo_one << 8) | (re_one << 16) | (fe_one << 24)
        zero = hi_zero | (lo_zero << 8) | (re_zero << 16) | (fe_zero << 24)
        return one & M32, zero & M32

    def _next_ris(self):
        """RIS after a rising edge with PRESETn = 1, from pre-edge values.

        Per bit: 0 if IC is 1; otherwise 1 if the condition is 1; otherwise
        the old value.
        """
        c_one, c_zero = self._conditions()
        rv, rk = self.ris
        r_one = rv & rk & M32
        r_zero = ~rv & rk & M32
        # "becomes 1 if its condition is 1; otherwise it keeps its value"
        t_one = c_one | r_one
        t_zero = c_zero & r_zero
        # "becomes 0 if the same bit of IC is 1" (highest priority)
        iv, ik = self.ic
        ic_one = iv & ik & M32
        ic_zero = ~iv & ik & M32
        n_one = ic_zero & t_one
        n_zero = ic_one | t_zero
        return (n_one, (n_one | n_zero) & M32)

    # ---------------------------------------------------------------- interface
    def eval(self, inp):
        # Asynchronous reset: takes effect as soon as PRESETn is 0.
        if (inp['PRESETn'] & 1) == 0:
            self._apply_reset()

        addr = inp['PADDR'] & M16
        mis = self._mis()

        # PRDATA is combinational, independent of PSEL/PENABLE/PWRITE.
        if addr == OFF_DATAI:
            prdata = _get(self.sync2, M8)
        elif addr == OFF_DATAO:
            prdata = _get(self.datao, M8)
        elif addr == OFF_DIR:
            prdata = _get(self.dir, M8)
        elif addr == OFF_IM:
            prdata = _get(self.im, M32)
        elif addr == OFF_MIS:
            prdata = _get(mis, M32)
        elif addr == OFF_RIS:
            prdata = _get(self.ris, M32)
        elif addr == OFF_GCLK:
            prdata = _get(self.gclk, M1)
        else:
            # IC (write-only) and every offset not in the register map.
            prdata = BAD_READ

        mis_one, mis_known = mis
        if mis_one:
            irq = 1
        elif mis_known == M32:
            irq = 0
        else:
            irq = None

        return {
            'PRDATA': prdata,
            'PREADY': 1,
            'IRQ': irq,
            'io_out': _get(self.datao, M8),
            'io_oe': _get(self.dir, M8),
        }

    def edge(self, inp):
        # Input path: no reset, shifts on every rising edge (reset or not),
        # using the values before the edge.
        next_sync1 = _known(inp['io_in'], M8)
        next_sync2 = self.sync1
        next_prev = self.sync2

        if (inp['PRESETn'] & 1) == 0:
            # Reset registers stay 0 at edges that end a reset cycle.
            self._apply_reset()
        else:
            write = ((inp['PSEL'] & 1) == 1 and (inp['PENABLE'] & 1) == 1
                     and (inp['PWRITE'] & 1) == 1)
            addr = inp['PADDR'] & M16
            wdata = inp['PWDATA'] & M32

            # Computed from pre-edge IC, RIS, synchronized input and
            # previous-value flops.
            next_ris = self._next_ris()

            next_datao = self.datao
            next_dir = self.dir
            next_im = self.im
            next_gclk = self.gclk
            next_ic = _known(0, M32)  # IC is 0 after any edge that does not write it
            if write:
                if addr == OFF_DATAO:
                    next_datao = _known(wdata, M8)
                elif addr == OFF_DIR:
                    next_dir = _known(wdata, M8)
                elif addr == OFF_IM:
                    next_im = _known(wdata, M32)
                elif addr == OFF_IC:
                    next_ic = _known(wdata, M32)
                elif addr == OFF_GCLK:
                    next_gclk = _known(wdata, M1)
                # DATAI, MIS, RIS (read-only) and unmapped offsets: no effect.

            self.datao = next_datao
            self.dir = next_dir
            self.im = next_im
            self.gclk = next_gclk
            self.ic = next_ic
            self.ris = next_ris

        self.sync1 = next_sync1
        self.sync2 = next_sync2
        self.prev = next_prev
