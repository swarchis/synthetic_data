"""Cycle model of EF_GPIO8_APB (8-bit GPIO with interrupts, APB slave).

Derived only from spec.md, following MODEL_INTERFACE.md.

Timing (spec line 23): every edge rule uses the values of the cycle that the
edge ends (values before the edge). edge() therefore computes every next value
from the old state and the inputs of the ending cycle, then commits them.

Reset (spec "Reset"): DATAO, DIR, IM, IC, RIS, GCLK clear asynchronously as soon
as PRESETn is 0 (applied in eval), stay 0 at edges that end a PRESETn=0 cycle,
and follow their update rules only at edges that end a PRESETn=1 cycle. The
input-path flops (both synchronizer flops and the previous-value flop, all of
which the spec describes under "Input path") have no reset and update on every
edge.

Unknown values: power-up values are undefined. Each undefined bit is treated as
an unknown but definite 0 or 1. An output is reported only when it has the same
value for every possible combination of those bits; otherwise it is None.
  * DATAO, DIR, IM, IC, GCLK are (value, known_mask) pairs. Their bits never
    combine with each other, so per-bit tracking is exact for them.
  * Pin i's input-path flops and its four RIS bits (i, 8+i, 16+i, 24+i) only
    interact with each other, with known inputs and with the same-numbered IC
    bits. For each pin the model keeps the set of possible tuples
    (sync1, sync2, prev, RIS[i], RIS[8+i], RIS[16+i], RIS[24+i]).
    The possible whole-design states are the product of these per-pin sets, so
    every output can be decided exactly pin by pin.
"""

import itertools

_M8 = 0xFF
_M32 = 0xFFFFFFFF

# Register offsets, compared with PADDR[15:0].
_OFF_DATAI = 0x0000  # R,  8 bits, no reset (synchronized inputs)
_OFF_DATAO = 0x0004  # RW, 8 bits
_OFF_DIR = 0x0008    # RW, 8 bits
_OFF_IM = 0xFF00     # RW, 32 bits
_OFF_MIS = 0xFF04    # R,  32 bits, RIS & IM
_OFF_RIS = 0xFF08    # R,  32 bits
_OFF_IC = 0xFF0C     # W,  32 bits (not readable)
_OFF_GCLK = 0xFF10   # RW, 1 bit

_BAD_READ = 0xDEADBEEF

# Indices in a pin-state tuple.
_S1, _S2, _PV = 0, 1, 2  # first sync flop, second sync flop, previous-value flop
_R0 = 3                  # RIS[i], RIS[8+i], RIS[16+i], RIS[24+i] at 3..6

_ALL_PIN_STATES = frozenset(itertools.product((0, 1), repeat=7))


def _pin_bits(i):
    """RIS/IM/IC/MIS bit numbers belonging to pin i: high, low, rise, fall."""
    return (i, 8 + i, 16 + i, 24 + i)


def _bit_options(reg, bit):
    """Possible values of one bit of a (value, known_mask) register."""
    value, known = reg
    if (known >> bit) & 1:
        return ((value >> bit) & 1,)
    return (0, 1)


def _known_value(reg, width_mask):
    """Value of a (value, known_mask) register, or None if any bit is unknown."""
    value, known = reg
    if (known & width_mask) == width_mask:
        return value & width_mask
    return None


def _assemble(per_pin_tuples):
    """Build a 32-bit RIS/MIS-layout word from eight (hi, lo, rise, fall) tuples."""
    word = 0
    for i, quad in enumerate(per_pin_tuples):
        for j, bit in enumerate(quad):
            word |= (bit & 1) << (8 * j + i)
    return word


def _port(inp, name, mask):
    return int(inp[name]) & mask


class Model:
    def __init__(self):
        # Power-up: every register and flop undefined.
        self.DATAO = (0, 0)
        self.DIR = (0, 0)
        self.IM = (0, 0)
        self.IC = (0, 0)
        self.GCLK = (0, 0)
        self.pins = [_ALL_PIN_STATES for _ in range(8)]

    # ------------------------------------------------------------------ reset
    def _clear_regs(self):
        self.DATAO = (0, _M8)
        self.DIR = (0, _M8)
        self.IM = (0, _M32)
        self.IC = (0, _M32)
        self.GCLK = (0, 1)

    def _clear_ris(self):
        # RIS is cleared; the input-path flops keep their values.
        self.pins = [frozenset(st[:_R0] + (0, 0, 0, 0) for st in states)
                     for states in self.pins]

    # ------------------------------------------------------------------- eval
    def eval(self, inp):
        if _port(inp, "PRESETn", 1) == 0:
            # Asynchronous reset: takes effect as soon as PRESETn is 0.
            self._clear_regs()
            self._clear_ris()
        addr = _port(inp, "PADDR", _M32) & 0xFFFF
        return {
            "PRDATA": self._prdata(addr),
            "PREADY": 1,
            "IRQ": self._irq(),
            "io_out": _known_value(self.DATAO, _M8),
            "io_oe": _known_value(self.DIR, _M8),
        }

    # ------------------------------------------------------------------- edge
    def edge(self, inp):
        in_reset = _port(inp, "PRESETn", 1) == 0
        io_in = _port(inp, "io_in", _M8)
        write = (_port(inp, "PSEL", 1) and _port(inp, "PENABLE", 1)
                 and _port(inp, "PWRITE", 1))
        addr = _port(inp, "PADDR", _M32) & 0xFFFF
        wdata = _port(inp, "PWDATA", _M32)

        ic_old = self.IC  # RIS uses IC before the edge

        new_pins = []
        for i in range(8):
            x = (io_in >> i) & 1
            ic_opts = [_bit_options(ic_old, b) for b in _pin_bits(i)]
            nxt = set()
            for st in self.pins[i]:
                s1, s2, pv = st[_S1], st[_S2], st[_PV]
                # Input path, every edge, reset or not:
                # sync1 <- io_in[i], sync2 <- sync1, prev <- sync2.
                path = (x, s1, s2)
                if in_reset:
                    nxt.add(path + (0, 0, 0, 0))
                    continue
                rise = s2 & (1 - pv)
                fall = (1 - s2) & pv
                cond = (s2, 1 - s2, rise, fall)
                choices = []
                for c, old, opts in zip(cond, st[_R0:], ic_opts):
                    # IC bit 1 -> 0; else condition 1 -> 1; else keep.
                    choices.append(tuple(sorted(
                        {0 if icb else (1 if c else old) for icb in opts})))
                for ris4 in itertools.product(*choices):
                    nxt.add(path + ris4)
            new_pins.append(frozenset(nxt))

        if in_reset:
            self._clear_regs()
        else:
            if write and addr == _OFF_DATAO:
                self.DATAO = (wdata & _M8, _M8)
            if write and addr == _OFF_DIR:
                self.DIR = (wdata & _M8, _M8)
            if write and addr == _OFF_IM:
                self.IM = (wdata, _M32)
            if write and addr == _OFF_GCLK:
                self.GCLK = (wdata & 1, 1)
            # IC takes PWDATA when written, otherwise becomes 0.
            if write and addr == _OFF_IC:
                self.IC = (wdata, _M32)
            else:
                self.IC = (0, _M32)

        self.pins = new_pins

    # ---------------------------------------------------------------- outputs
    def _prdata(self, addr):
        if addr == _OFF_DATAI:
            return self._datai()
        if addr == _OFF_DATAO:
            return _known_value(self.DATAO, _M8)
        if addr == _OFF_DIR:
            return _known_value(self.DIR, _M8)
        if addr == _OFF_IM:
            return _known_value(self.IM, _M32)
        if addr == _OFF_MIS:
            return self._mis()
        if addr == _OFF_RIS:
            return self._ris()
        if addr == _OFF_GCLK:
            return _known_value(self.GCLK, 1)
        # IC (access W) and every value that is not an offset.
        return _BAD_READ

    def _datai(self):
        word = 0
        for i, states in enumerate(self.pins):
            vals = {st[_S2] for st in states}
            if len(vals) != 1:
                return None
            word |= next(iter(vals)) << i
        return word

    def _ris(self):
        quads = []
        for states in self.pins:
            vals = {st[_R0:] for st in states}
            if len(vals) != 1:
                return None
            quads.append(next(iter(vals)))
        return _assemble(quads)

    def _pin_masked(self, i):
        """Set of possible (RIS & IM) bit tuples for pin i."""
        im_opts = [_bit_options(self.IM, b) for b in _pin_bits(i)]
        out = set()
        for st in self.pins[i]:
            ris4 = st[_R0:]
            for m in itertools.product(*im_opts):
                out.add(tuple(r & k for r, k in zip(ris4, m)))
        return out

    def _mis(self):
        quads = []
        for i in range(8):
            vals = self._pin_masked(i)
            if len(vals) != 1:
                return None
            quads.append(next(iter(vals)))
        return _assemble(quads)

    def _irq(self):
        # IRQ = OR over pins of (any MIS bit of that pin). Pins are independent.
        all_can_be_zero_only = True
        for i in range(8):
            poss = {1 if any(t) else 0 for t in self._pin_masked(i)}
            if poss == {1}:
                return 1
            if 1 in poss:
                all_can_be_zero_only = False
        return 0 if all_can_be_zero_only else None
