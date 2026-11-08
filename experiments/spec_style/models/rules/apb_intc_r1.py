"""
Cycle-accurate model of apb_intc (APB interrupt controller) at its default
parameters: NUM_SRC = 8, PRIO_BITS = 3, so IDW = clog2(NUM_SRC + 1) = 4.

Interface (MODEL_INTERFACE.md):
  eval(inp) -> dict with the value of every output port in the current cycle
               (after the inputs were applied, before the rising edge)
  edge(inp) -> state update at the rising edge that ends the cycle

Reset is synchronous (only edge() acts on PRESETn). At power-up every stored
value is undefined; unknown state is kept as None and propagated so that an
output is reported as None whenever the spec does not determine it.
"""

from itertools import product

# --------------------------------------------------------------------------
# Parameters (defaults) and derived constants
# --------------------------------------------------------------------------
NUM_SRC = 8
PRIO_BITS = 3


def clog2(n):
    """Ceiling of log2(n), n >= 1."""
    return (n - 1).bit_length()


IDW = clog2(NUM_SRC + 1)                    # 4
PRIO_MAX = (1 << PRIO_BITS) - 1             # 7: largest priority / threshold
SRC_MASK = (1 << NUM_SRC) - 1               # 0xFF
NUM_PRIO_WORDS = (NUM_SRC + 7) // 8         # ceil(NUM_SRC / 8) = 1
ID_VALUE = (0x1C0D0000 + (PRIO_BITS << 8) + NUM_SRC) & 0xFFFFFFFF  # 0x1C0D0308

# --------------------------------------------------------------------------
# Register map
# --------------------------------------------------------------------------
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
A_PRIO0 = 0x40

# PRIO_k word address -> k, for k = 0 .. ceil(NUM_SRC/8) - 1
PRIO_WORD = {A_PRIO0 + 4 * k: k for k in range(NUM_PRIO_WORDS)}

REG_ADDRS = frozenset([A_CTRL, A_ENABLE, A_TRIGGER, A_PENDING, A_FORCE,
                       A_THRESHOLD, A_CLAIM, A_INSERVICE, A_STATUS,
                       A_ID]) | frozenset(PRIO_WORD)
RO_ADDRS = frozenset([A_INSERVICE, A_STATUS, A_ID])


# --------------------------------------------------------------------------
# Unknown-value helpers
# --------------------------------------------------------------------------
def tv(fn, *args):
    """Evaluate fn on 1-bit arguments, any of which may be None (unknown).

    Each unknown argument is tried as 0 and as 1 (unknowns treated as
    independent, which can only over-approximate the reachable results).
    Returns the result when every completion agrees, otherwise None.
    """
    unknown = [k for k, a in enumerate(args) if a is None]
    if not unknown:
        return fn(*args)
    vals = list(args)
    result = None
    for n, combo in enumerate(product((0, 1), repeat=len(unknown))):
        for k, v in zip(unknown, combo):
            vals[k] = v
        r = fn(*vals)
        if n == 0:
            result = r
        elif r != result:
            return None
    return result


def pack(fields, width):
    """Field k goes to bits [k*width +: width]; None if any field is unknown."""
    value = 0
    for k, f in enumerate(fields):
        if f is None:
            return None
        value |= f << (k * width)
    return value


# --------------------------------------------------------------------------
# Next-state functions of one source (all arguments are known bits here)
# --------------------------------------------------------------------------
def _eligible(pend, en, insv):
    # eligible: pending flag 1, ENABLE bit 1, in-service flag 0
    return pend & en & (insv ^ 1)


def _req_set(trig, req, prev):
    # level (TRIGGER = 0): request is 1
    # rising edge (TRIGGER = 1): request is 1 and previous request is 0
    if trig == 0 and req == 1:
        return 1
    if trig == 1 and req == 1 and prev == 0:
        return 1
    return 0


def _pend_next(set_req, set_force, clr_w1c, clr_claim, cur):
    # set has priority over clear; otherwise keep
    if set_req or set_force:
        return 1
    if clr_w1c or clr_claim:
        return 0
    return cur


def _insv_next(claim, complete, cur):
    # a cycle is never both a read (claim) and a write (complete)
    if claim:
        return 1
    if complete:
        return 0
    return cur


# --------------------------------------------------------------------------
# Input decode (pure function of the inputs of the cycle)
# --------------------------------------------------------------------------
def _decode(inp):
    presetn = int(inp['PRESETn']) & 1
    psel = int(inp['PSEL']) & 1
    penable = int(inp['PENABLE']) & 1
    pwrite = int(inp['PWRITE']) & 1
    paddr = int(inp['PADDR']) & 0xFF
    pwdata = int(inp['PWDATA']) & 0xFFFFFFFF
    irq_src = int(inp['irq_src']) & SRC_MASK

    access = psel == 1 and penable == 1
    err = access and (paddr % 4 != 0
                      or paddr not in REG_ADDRS
                      or (pwrite == 1 and paddr in RO_ADDRS))
    rd = access and not err and pwrite == 0
    wr = access and not err and pwrite == 1
    return {
        'presetn': presetn, 'paddr': paddr, 'pwdata': pwdata,
        'irq_src': irq_src, 'err': err, 'rd': rd, 'wr': wr,
    }


# --------------------------------------------------------------------------
# Model
# --------------------------------------------------------------------------
class Model:
    def __init__(self):
        # Power-up: every stored value is undefined.
        self.gen = None                      # CTRL.GEN
        self.thr = None                      # THRESHOLD
        self.en = [None] * NUM_SRC           # ENABLE bits
        self.trig = [None] * NUM_SRC         # TRIGGER bits
        self.prio = [None] * NUM_SRC         # priorities
        self.pend = [None] * NUM_SRC         # pending flags
        self.insv = [None] * NUM_SRC         # in-service flags
        self.req1 = [None] * NUM_SRC         # first request register
        self.req2 = [None] * NUM_SRC         # second: the "request"
        self.req3 = [None] * NUM_SRC         # third: the "previous request"

    # ---------------------------------------------------------------- reset
    def _reset(self):
        self.gen = 0
        self.thr = 0
        self.en = [0] * NUM_SRC
        self.trig = [0] * NUM_SRC
        self.prio = [0] * NUM_SRC
        self.pend = [0] * NUM_SRC
        self.insv = [0] * NUM_SRC
        self.req1 = [0] * NUM_SRC
        self.req2 = [0] * NUM_SRC
        self.req3 = [0] * NUM_SRC

    # ---------------------------------------------------- interrupt select
    def _select(self):
        """Return (irq, irq_id, possible).

        possible is the set of irq_id values reachable over all completions
        of unknown state (0 stands for irq = 0). With fully known state it
        holds exactly one value.
        """
        elig = [tv(_eligible, self.pend[i], self.en[i], self.insv[i])
                for i in range(NUM_SRC)]
        gen, thr, prio = self.gen, self.thr, self.prio
        possible = set()

        # irq = 0 is reachable when GEN may be 0, or THRESHOLD may be the
        # maximum value, or no source that is surely eligible has a known
        # priority above THRESHOLD (unknown eligibility -> 0, unknown
        # priority -> 0).
        if (gen != 1 or thr is None
                or not any(elig[i] == 1 and prio[i] is not None
                           and prio[i] > thr for i in range(NUM_SRC))):
            possible.add(0)

        # irq = 1 with irq_id = c + 1 is reachable when GEN may be 1, source
        # c may be eligible and, with its priority as high as possible,
        # THRESHOLD as low as possible and every other surely eligible
        # source's priority as low as possible (other unknown eligibilities
        # -> 0), c is the best source and beats THRESHOLD.
        if gen != 0:
            tmin = 0 if thr is None else thr
            for c in range(NUM_SRC):
                if elig[c] == 0:
                    continue
                pc = PRIO_MAX if prio[c] is None else prio[c]
                if pc <= tmin:
                    continue
                beaten = False
                for j in range(NUM_SRC):
                    if j == c or elig[j] != 1:
                        continue
                    pj = 0 if prio[j] is None else prio[j]
                    # higher priority wins; on a tie the lower number wins
                    if pj > pc or (pj == pc and j < c):
                        beaten = True
                        break
                if not beaten:
                    possible.add(c + 1)

        if possible == {0}:
            irq = 0
        elif 0 in possible:
            irq = None
        else:
            irq = 1
        irq_id = next(iter(possible)) if len(possible) == 1 else None
        return irq, irq_id, possible

    # ----------------------------------------------------------- read data
    def _read_value(self, addr, irq, irq_id):
        if addr == A_CTRL:
            return self.gen
        if addr == A_ENABLE:
            return pack(self.en, 1)
        if addr == A_TRIGGER:
            return pack(self.trig, 1)
        if addr == A_PENDING:
            return pack(self.pend, 1)
        if addr == A_FORCE:
            return 0
        if addr == A_THRESHOLD:
            return self.thr
        if addr == A_CLAIM:
            return irq_id
        if addr == A_INSERVICE:
            return pack(self.insv, 1)
        if addr == A_STATUS:
            if irq is None or irq_id is None:
                return None
            return irq | (irq_id << 8)
        if addr == A_ID:
            return ID_VALUE
        if addr in PRIO_WORD:
            k = PRIO_WORD[addr]
            fields = [self.prio[8 * k + j] for j in range(8)
                      if 8 * k + j < NUM_SRC]
            return pack(fields, 4)
        raise AssertionError('read of non-register address %#x' % addr)

    # ------------------------------------------------------------------ eval
    def eval(self, inp):
        d = _decode(inp)
        irq, irq_id, _ = self._select()
        prdata = self._read_value(d['paddr'], irq, irq_id) if d['rd'] else 0
        return {
            'PRDATA': prdata,
            'PREADY': 1,
            'PSLVERR': 1 if d['err'] else 0,
            'irq': irq,
            'irq_id': irq_id,
        }

    # ------------------------------------------------------------------ edge
    def edge(self, inp):
        d = _decode(inp)
        if d['presetn'] == 0:
            # Synchronous reset: every stored value becomes 0, no other rule.
            self._reset()
            return

        paddr, pwdata, rd, wr = d['paddr'], d['pwdata'], d['rd'], d['wr']
        # Every rule uses the values before this edge.
        irq, irq_id, possible = self._select()

        # Claim: a read of CLAIM in a cycle with irq = 1 claims source
        # irq_id - 1.
        claim = [0] * NUM_SRC
        if rd and paddr == A_CLAIM:
            for i in range(NUM_SRC):
                if (i + 1) not in possible:
                    claim[i] = 0
                elif possible == {i + 1}:
                    claim[i] = 1
                else:
                    claim[i] = None

        force = pwdata if (wr and paddr == A_FORCE) else 0
        w1c = pwdata if (wr and paddr == A_PENDING) else 0
        complete = wr and paddr == A_CLAIM

        new_pend = []
        new_insv = []
        for i in range(NUM_SRC):
            set_req = tv(_req_set, self.trig[i], self.req2[i], self.req3[i])
            new_pend.append(tv(_pend_next, set_req, (force >> i) & 1,
                               (w1c >> i) & 1, claim[i], self.pend[i]))
            comp = 1 if (complete and pwdata == i + 1) else 0
            new_insv.append(tv(_insv_next, claim[i], comp, self.insv[i]))

        new_req1 = [(d['irq_src'] >> i) & 1 for i in range(NUM_SRC)]
        new_req2 = list(self.req1)
        new_req3 = list(self.req2)

        new_gen, new_thr = self.gen, self.thr
        new_en, new_trig, new_prio = list(self.en), list(self.trig), list(self.prio)
        if wr:
            if paddr == A_CTRL:
                new_gen = pwdata & 1
            elif paddr == A_ENABLE:
                new_en = [(pwdata >> i) & 1 for i in range(NUM_SRC)]
            elif paddr == A_TRIGGER:
                new_trig = [(pwdata >> i) & 1 for i in range(NUM_SRC)]
            elif paddr == A_THRESHOLD:
                new_thr = pwdata & PRIO_MAX
            elif paddr in PRIO_WORD:
                k = PRIO_WORD[paddr]
                for j in range(8):
                    s = 8 * k + j
                    if s < NUM_SRC:
                        new_prio[s] = (pwdata >> (4 * j)) & PRIO_MAX

        self.gen, self.thr = new_gen, new_thr
        self.en, self.trig, self.prio = new_en, new_trig, new_prio
        self.pend, self.insv = new_pend, new_insv
        self.req1, self.req2, self.req3 = new_req1, new_req2, new_req3
