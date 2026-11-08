"""Cycle model of apb_intc (APB interrupt controller), default parameters.

NUM_SRC = 8, PRIO_BITS = 3, IDW = clog2(NUM_SRC + 1) = 4.

State is tracked per field. A value of None means "unknown" (power-up state
before the first reset, or anything derived from it). Outputs that depend on
an unknown value are reported as None. After the first reset edge every stored
value is 0, so from then on everything is known.

Interface (MODEL_INTERFACE.md):
  eval(inp) -> dict of every output port for the current cycle
  edge(inp) -> apply the rising edge that ends the current cycle
"""

NUM_SRC = 8
PRIO_BITS = 3


def _clog2(n):
    """Ceiling log2 for n >= 1 (Verilog $clog2 semantics)."""
    r = 0
    while (1 << r) < n:
        r += 1
    return r


IDW = _clog2(NUM_SRC + 1)              # 4 at defaults
PRIO_MAX = (1 << PRIO_BITS) - 1        # 7 at defaults
NUM_PRIO_WORDS = (NUM_SRC + 7) // 8    # ceil(NUM_SRC / 8) = 1 at defaults
MASK32 = 0xFFFFFFFF
SRC_MASK = (1 << NUM_SRC) - 1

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

PRIO_ADDRS = [A_PRIO_BASE + 4 * k for k in range(NUM_PRIO_WORDS)]
VALID_ADDRS = set([A_CTRL, A_ENABLE, A_TRIGGER, A_PENDING, A_FORCE,
                   A_THRESHOLD, A_CLAIM, A_INSERVICE, A_STATUS, A_ID]
                  + PRIO_ADDRS)
READ_ONLY_ADDRS = set([A_INSERVICE, A_STATUS, A_ID])
ID_VALUE = (0x1C0D0000 + (PRIO_BITS << 8) + NUM_SRC) & MASK32  # 0x1C0D0308


def _poss(v):
    """Possible values of a 1-bit value that may be unknown (None)."""
    return (0, 1) if v is None else (v,)


def _only(outcomes):
    """The single value in a set of possible outcomes, or None if ambiguous."""
    return next(iter(outcomes)) if len(outcomes) == 1 else None


def _pack(bits):
    """Pack a per-source list of 1-bit values into an int; None if any unknown."""
    v = 0
    for i, b in enumerate(bits):
        if b is None:
            return None
        v |= (b & 1) << i
    return v


class Model:
    def __init__(self):
        n = NUM_SRC
        # Every stored value is undefined at power-up.
        self.gen = None
        self.enable = [None] * n
        self.trigger = [None] * n
        self.threshold = None
        self.prio = [None] * n
        self.pending = [None] * n
        self.inservice = [None] * n
        self.req1 = [None] * n   # first request register (samples irq_src)
        self.req2 = [None] * n   # second: "request"
        self.req3 = [None] * n   # third: "previous request"

    # ------------------------------------------------------------------
    # APB decode: depends on inputs only.
    # ------------------------------------------------------------------
    @staticmethod
    def _decode(inp):
        psel = int(inp['PSEL']) & 1
        penable = int(inp['PENABLE']) & 1
        pwrite = int(inp['PWRITE']) & 1
        paddr = int(inp['PADDR']) & 0xFF
        pwdata = int(inp['PWDATA']) & MASK32
        access = (psel == 1 and penable == 1)
        err = False
        if access:
            if (paddr & 3) != 0:
                err = True
            elif paddr not in VALID_ADDRS:
                err = True
            elif pwrite == 1 and paddr in READ_ONLY_ADDRS:
                err = True
        is_read = access and (not err) and pwrite == 0
        is_write = access and (not err) and pwrite == 1
        return access, err, is_read, is_write, paddr, pwdata

    # ------------------------------------------------------------------
    # Interrupt selection: depends on stored values only.
    # ------------------------------------------------------------------
    def _elig(self, i):
        p, e, s = self.pending[i], self.enable[i], self.inservice[i]
        if p == 0 or e == 0 or s == 1:
            return 0
        if p == 1 and e == 1 and s == 0:
            return 1
        return None

    def _pmin(self, i):
        return 0 if self.prio[i] is None else self.prio[i]

    def _pmax(self, i):
        return PRIO_MAX if self.prio[i] is None else self.prio[i]

    def _irq(self):
        """Return (irq, irq_id); each is None when the state does not determine it.

        Exact over all completions of unknown stored values (unknown fields are
        independent), so with fully known state this is the plain rule:
        irq = GEN and some eligible source and best priority > THRESHOLD;
        irq_id = best ID (i + 1) if irq else 0; best = highest priority,
        ties to the lowest-numbered source.
        """
        elig = [self._elig(i) for i in range(NUM_SRC)]
        cands = [i for i in range(NUM_SRC) if elig[i] != 0]
        if self.threshold is None:
            tmin, tmax = 0, PRIO_MAX
        else:
            tmin = tmax = self.threshold
        can1 = (self.gen != 0) and any(self._pmax(c) > tmin for c in cands)
        can0 = (self.gen != 1) or not any(
            elig[d] == 1 and self._pmin(d) > tmax for d in range(NUM_SRC))
        if not can1:
            return 0, 0
        if can0:
            return None, None
        # irq is 1 in every completion: is the best source the same in all?
        for b in range(NUM_SRC):
            if elig[b] != 1 or self.prio[b] is None:
                continue
            pb = self.prio[b]
            wins = True
            for c in cands:
                if c < b and self._pmax(c) >= pb:
                    wins = False
                    break
                if c > b and self._pmax(c) > pb:
                    wins = False
                    break
            if wins:
                return 1, b + 1
        return 1, None

    # ------------------------------------------------------------------
    # Register read values (values of the current cycle).
    # ------------------------------------------------------------------
    def _read_value(self, paddr, irq, irq_id):
        if paddr == A_CTRL:
            return self.gen
        if paddr == A_ENABLE:
            return _pack(self.enable)
        if paddr == A_TRIGGER:
            return _pack(self.trigger)
        if paddr == A_PENDING:
            return _pack(self.pending)
        if paddr == A_FORCE:
            return 0
        if paddr == A_THRESHOLD:
            return self.threshold
        if paddr == A_CLAIM:
            return irq_id
        if paddr == A_INSERVICE:
            return _pack(self.inservice)
        if paddr == A_STATUS:
            if irq is None or irq_id is None:
                return None
            return (irq & 1) | ((irq_id & 0xFF) << 8)
        if paddr == A_ID:
            return ID_VALUE
        if paddr in PRIO_ADDRS:
            k = (paddr - A_PRIO_BASE) // 4
            v = 0
            for j in range(8):
                s = 8 * k + j
                if s < NUM_SRC:
                    p = self.prio[s]
                    if p is None:
                        return None
                    v |= (p & PRIO_MAX) << (4 * j)
            return v
        return 0  # not reached: only called for valid reads

    # ------------------------------------------------------------------
    # Harness interface
    # ------------------------------------------------------------------
    def eval(self, inp):
        access, err, is_read, _is_write, paddr, _pwdata = self._decode(inp)
        irq, irq_id = self._irq()
        prdata = self._read_value(paddr, irq, irq_id) if is_read else 0
        pslverr = 1 if (access and err) else 0
        return {
            'PRDATA': prdata,
            'PREADY': 1,
            'PSLVERR': pslverr,
            'irq': irq,
            'irq_id': irq_id,
        }

    def _reset(self):
        n = NUM_SRC
        self.gen = 0
        self.enable = [0] * n
        self.trigger = [0] * n
        self.threshold = 0
        self.prio = [0] * n
        self.pending = [0] * n
        self.inservice = [0] * n
        self.req1 = [0] * n
        self.req2 = [0] * n
        self.req3 = [0] * n

    def edge(self, inp):
        # Synchronous reset: on an edge with PRESETn = 0 every stored value
        # becomes 0 and no other rule applies.
        if (int(inp['PRESETn']) & 1) == 0:
            self._reset()
            return

        access, err, is_read, is_write, paddr, pwdata = self._decode(inp)
        irq_src = int(inp['irq_src']) & SRC_MASK

        # All rules use the values before the edge.
        irq, irq_id = self._irq()
        elig = [self._elig(i) for i in range(NUM_SRC)]

        # Claim: a read of CLAIM in a cycle with irq = 1 claims source irq_id.
        claim = [0] * NUM_SRC
        if is_read and paddr == A_CLAIM:
            if irq == 1 and irq_id is not None:
                claim[irq_id - 1] = 1
            elif irq is None or irq == 1:
                for i in range(NUM_SRC):
                    claim[i] = 0 if elig[i] == 0 else None

        wr_force = is_write and paddr == A_FORCE
        wr_pending = is_write and paddr == A_PENDING
        wr_claim = is_write and paddr == A_CLAIM

        new_pending = list(self.pending)
        new_inservice = list(self.inservice)
        for i in range(NUM_SRC):
            force_i = 1 if (wr_force and (pwdata >> i) & 1) else 0
            w1c_i = 1 if (wr_pending and (pwdata >> i) & 1) else 0

            # Pending: set has priority over clear; otherwise hold.
            outs = set()
            for trig in _poss(self.trigger[i]):
                for req in _poss(self.req2[i]):
                    for prev in _poss(self.req3[i]):
                        set_c = ((trig == 0 and req == 1)
                                 or (trig == 1 and req == 1 and prev == 0)
                                 or force_i == 1)
                        for cl in _poss(claim[i]):
                            clr_c = (w1c_i == 1) or (cl == 1)
                            for old in _poss(self.pending[i]):
                                outs.add(1 if set_c else (0 if clr_c else old))
            new_pending[i] = _only(outs)

            # In-service: claim sets, complete (write of CLAIM with PWDATA equal
            # to the 32-bit ID) clears, otherwise hold.
            complete_i = 1 if (wr_claim and pwdata == i + 1) else 0
            outs = set()
            for cl in _poss(claim[i]):
                for old in _poss(self.inservice[i]):
                    outs.add(1 if cl == 1 else (0 if complete_i else old))
            new_inservice[i] = _only(outs)

        # Configuration registers.
        new_gen = self.gen
        new_enable = list(self.enable)
        new_trigger = list(self.trigger)
        new_threshold = self.threshold
        new_prio = list(self.prio)
        if is_write:
            if paddr == A_CTRL:
                new_gen = pwdata & 1
            elif paddr == A_ENABLE:
                new_enable = [(pwdata >> i) & 1 for i in range(NUM_SRC)]
            elif paddr == A_TRIGGER:
                new_trigger = [(pwdata >> i) & 1 for i in range(NUM_SRC)]
            elif paddr == A_THRESHOLD:
                new_threshold = pwdata & PRIO_MAX
            elif paddr in PRIO_ADDRS:
                k = (paddr - A_PRIO_BASE) // 4
                for j in range(8):
                    s = 8 * k + j
                    if s < NUM_SRC:
                        new_prio[s] = (pwdata >> (4 * j)) & PRIO_MAX

        # Request pipeline: first <- irq_src bit, second <- first, third <- second.
        new_req1 = [(irq_src >> i) & 1 for i in range(NUM_SRC)]
        new_req2 = list(self.req1)
        new_req3 = list(self.req2)

        self.gen = new_gen
        self.enable = new_enable
        self.trigger = new_trigger
        self.threshold = new_threshold
        self.prio = new_prio
        self.pending = new_pending
        self.inservice = new_inservice
        self.req1 = new_req1
        self.req2 = new_req2
        self.req3 = new_req3
