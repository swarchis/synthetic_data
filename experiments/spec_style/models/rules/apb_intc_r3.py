"""Cycle model of apb_intc (APB interrupt controller), default parameters.

NUM_SRC = 8, PRIO_BITS = 3, IDW = clog2(NUM_SRC + 1) = 4.

State that the spec leaves undefined (power-up, before the first reset) is
kept as None, per bit / per field.  Every output that depends on an unknown
value is reported as None.  After any reset edge every stored value is 0, so
from then on all outputs are fully determined.
"""

NUM_SRC = 8
PRIO_BITS = 3


def _clog2(x):
    """Ceiling of log2(x) for x >= 1."""
    n = 0
    while (1 << n) < x:
        n += 1
    return n


IDW = _clog2(NUM_SRC + 1)
PRIO_MAX = (1 << PRIO_BITS) - 1
SRC_MASK = (1 << NUM_SRC) - 1
DATA_MASK = 0xFFFFFFFF
ADDR_MASK = 0xFF
NUM_PRIO_WORDS = (NUM_SRC + 7) // 8          # ceil(NUM_SRC / 8)
ID_VALUE = (0x1C0D0000 + (PRIO_BITS << 8) + NUM_SRC) & DATA_MASK

A_CTRL = 0x00
A_ENABLE = 0x04
A_TRIGGER = 0x08
A_PENDING = 0x0C
A_FORCE = 0x10
A_THRESHOLD = 0x14
A_CLAIM = 0x18
A_INSERVICE = 0x1C
A_STATUS = 0x20
A_ID = 0x24
A_PRIO_BASE = 0x40
A_PRIO = tuple(A_PRIO_BASE + 4 * k for k in range(NUM_PRIO_WORDS))

VALID_ADDRS = frozenset(
    (A_CTRL, A_ENABLE, A_TRIGGER, A_PENDING, A_FORCE, A_THRESHOLD,
     A_CLAIM, A_INSERVICE, A_STATUS, A_ID) + A_PRIO)
RO_ADDRS = frozenset((A_INSERVICE, A_STATUS, A_ID))


# ---------------------------------------------------------------------------
# Three-valued helpers: values are 0, 1 or None (unknown).
# ---------------------------------------------------------------------------
def _not(a):
    return None if a is None else 1 - a


def _and(*xs):
    if any(x == 0 for x in xs):
        return 0
    if all(x == 1 for x in xs):
        return 1
    return None


def _or(*xs):
    if any(x == 1 for x in xs):
        return 1
    if all(x == 0 for x in xs):
        return 0
    return None


def _gt(p, t):
    """Unsigned p > t, where either may be unknown."""
    if p is not None and t is not None:
        return 1 if p > t else 0
    if p == 0:              # 0 > t is false for every t
        return 0
    if t == PRIO_MAX:       # p > max is false for every p
        return 0
    return None


def _next_flag(set_c, clr_c, old):
    """Flag after an edge: 1 if set_c, else 0 if clr_c, else old."""
    if set_c == 1:
        return 1
    outcomes = set()
    for s in ((0, 1) if set_c is None else (set_c,)):
        for c in ((0, 1) if clr_c is None else (clr_c,)):
            for o in ((0, 1) if old is None else (old,)):
                outcomes.add(1 if s else (0 if c else o))
    return outcomes.pop() if len(outcomes) == 1 else None


def _pack(bits):
    """List of per-bit values (bit i at index i) -> int, or None if any unknown."""
    v = 0
    for i, b in enumerate(bits):
        if b is None:
            return None
        v |= b << i
    return v


def _bits(value, n):
    return [(value >> i) & 1 for i in range(n)]


class _Cycle(object):
    """Decoded APB inputs of one cycle."""
    __slots__ = ("presetn", "pwrite", "paddr", "pwdata", "irq_src",
                 "access", "err", "rd", "wr")

    def __init__(self, inp):
        self.presetn = int(inp.get("PRESETn", 0)) & 1
        psel = int(inp.get("PSEL", 0)) & 1
        penable = int(inp.get("PENABLE", 0)) & 1
        self.pwrite = int(inp.get("PWRITE", 0)) & 1
        self.paddr = int(inp.get("PADDR", 0)) & ADDR_MASK
        self.pwdata = int(inp.get("PWDATA", 0)) & DATA_MASK
        self.irq_src = int(inp.get("irq_src", 0)) & SRC_MASK
        self.access = bool(psel and penable)
        self.err = self.access and (
            (self.paddr % 4) != 0
            or self.paddr not in VALID_ADDRS
            or (self.pwrite == 1 and self.paddr in RO_ADDRS))
        self.rd = self.access and not self.err and self.pwrite == 0
        self.wr = self.access and not self.err and self.pwrite == 1


class Model:
    def __init__(self):
        n = NUM_SRC
        # Stored values; all undefined at power-up.
        self.gen = None                 # CTRL.GEN
        self.thr = None                 # THRESHOLD
        self.en = [None] * n            # ENABLE bits
        self.trig = [None] * n          # TRIGGER bits
        self.prio = [None] * n          # per-source priority
        self.pend = [None] * n          # pending flags
        self.ins = [None] * n           # in-service flags
        self.req1 = [None] * n          # request register 1 (samples irq_src)
        self.req2 = [None] * n          # request register 2 ("request")
        self.req3 = [None] * n          # request register 3 ("previous request")

    # -- combinational selection -------------------------------------------
    def _select(self):
        """Return (irq, irq_id, above) for the current state.

        above[i] = source i is eligible and its priority exceeds THRESHOLD
        (0 / 1 / None).  A source can only be claimed when above[i] may be 1.
        """
        n = NUM_SRC
        elig = [_and(self.pend[i], self.en[i], _not(self.ins[i]))
                for i in range(n)]
        above = [_and(elig[i], _gt(self.prio[i], self.thr)) for i in range(n)]
        # irq = GEN and the best eligible priority > THRESHOLD, which equals
        # GEN and (some eligible source has priority > THRESHOLD).
        irq = _and(self.gen, _or(*above))
        if irq == 0:
            return 0, 0, above
        if irq is None:
            return None, None, above
        # irq is certainly 1: find the best source if it is determined.
        best = None
        for i in range(n):
            if elig[i] == 1 and self.prio[i] is not None:
                if best is None or self.prio[i] > self.prio[best]:
                    best = i
        if best is None:
            return 1, None, above
        pb = self.prio[best]
        for j in range(n):
            if j == best or elig[j] == 0:
                continue
            pj = self.prio[j]
            if pj is None:
                if not (pb == PRIO_MAX and j > best):
                    return 1, None, above
            elif pj > pb or (pj == pb and j < best):
                return 1, None, above
        return 1, best + 1, above

    # -- register read values ----------------------------------------------
    def _read_value(self, addr, irq, irq_id):
        if addr == A_CTRL:
            return self.gen
        if addr == A_ENABLE:
            return _pack(self.en)
        if addr == A_TRIGGER:
            return _pack(self.trig)
        if addr == A_PENDING:
            return _pack(self.pend)
        if addr == A_FORCE:
            return 0
        if addr == A_THRESHOLD:
            return self.thr
        if addr == A_CLAIM:
            return irq_id
        if addr == A_INSERVICE:
            return _pack(self.ins)
        if addr == A_STATUS:
            if irq is None or irq_id is None:
                return None
            return (irq & 1) | (irq_id << 8)
        if addr == A_ID:
            return ID_VALUE
        if addr in A_PRIO:
            k = (addr - A_PRIO_BASE) // 4
            v = 0
            for j in range(8):
                s = 8 * k + j
                if s < NUM_SRC:
                    p = self.prio[s]
                    if p is None:
                        return None
                    v |= p << (4 * j)
            return v
        return 0  # not reached: invalid addresses are errors, never reads

    # -- harness interface -------------------------------------------------
    def eval(self, inp):
        c = _Cycle(inp)
        irq, irq_id, _ = self._select()
        prdata = self._read_value(c.paddr, irq, irq_id) if c.rd else 0
        return {
            "PRDATA": prdata,
            "PREADY": 1,
            "PSLVERR": 1 if c.err else 0,
            "irq": irq,
            "irq_id": irq_id,
        }

    def edge(self, inp):
        c = _Cycle(inp)
        n = NUM_SRC

        if c.presetn == 0:
            # Synchronous reset: every stored value becomes 0, nothing else.
            self.gen = 0
            self.thr = 0
            self.en = [0] * n
            self.trig = [0] * n
            self.prio = [0] * n
            self.pend = [0] * n
            self.ins = [0] * n
            self.req1 = [0] * n
            self.req2 = [0] * n
            self.req3 = [0] * n
            return

        # Everything below uses the values of the cycle the edge ends.
        irq, irq_id, above = self._select()
        wr_addr = c.paddr if c.wr else None
        wdata = c.pwdata

        # Claim: a read of CLAIM in a cycle with irq = 1 claims source irq_id.
        claim = [0] * n
        if c.rd and c.paddr == A_CLAIM:
            for i in range(n):
                if irq == 0:
                    claim[i] = 0
                elif irq == 1 and irq_id is not None:
                    claim[i] = 1 if irq_id == i + 1 else 0
                else:
                    claim[i] = 0 if above[i] == 0 else None

        # Pending flags: set beats clear beats hold.
        new_pend = []
        for i in range(n):
            # (TRIGGER=0 and req) or (TRIGGER=1 and req and not prev)
            #   == req and (not TRIGGER or not prev)
            hw_set = _and(self.req2[i],
                          _or(_not(self.trig[i]), _not(self.req3[i])))
            force_set = 1 if (wr_addr == A_FORCE and (wdata >> i) & 1) else 0
            set_c = _or(hw_set, force_set)
            w1c = 1 if (wr_addr == A_PENDING and (wdata >> i) & 1) else 0
            clr_c = _or(w1c, claim[i])
            new_pend.append(_next_flag(set_c, clr_c, self.pend[i]))

        # In-service flags: claim sets, write of CLAIM with matching ID clears.
        new_ins = []
        for i in range(n):
            complete = 1 if (wr_addr == A_CLAIM and wdata == i + 1) else 0
            new_ins.append(_next_flag(claim[i], complete, self.ins[i]))

        # Configuration registers.
        if wr_addr == A_CTRL:
            self.gen = wdata & 1
        elif wr_addr == A_ENABLE:
            self.en = _bits(wdata, n)
        elif wr_addr == A_TRIGGER:
            self.trig = _bits(wdata, n)
        elif wr_addr == A_THRESHOLD:
            self.thr = wdata & PRIO_MAX
        elif wr_addr in A_PRIO:
            k = (wr_addr - A_PRIO_BASE) // 4
            new_prio = list(self.prio)
            for j in range(8):
                s = 8 * k + j
                if s < n:
                    new_prio[s] = (wdata >> (4 * j)) & PRIO_MAX
            self.prio = new_prio

        # Request registers shift (old values feed the next stage).
        self.req3 = list(self.req2)
        self.req2 = list(self.req1)
        self.req1 = _bits(c.irq_src, n)

        self.pend = new_pend
        self.ins = new_ins
