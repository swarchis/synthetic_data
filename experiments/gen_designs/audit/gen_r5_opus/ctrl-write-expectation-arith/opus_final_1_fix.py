import random
from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
HALF = 40
M32 = 0xFFFFFFFF

CTRL, CMD, FMT, FRAME, SLOTEN, MUTE, WMARK, STATUS = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
LEVEL, TXDATA, RXDATA, RIS, IE, MIS, ID = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38

OFF, HUNT, LOCK, RUN = 0, 1, 2, 3
EVBIT = {"TXUR": 2, "RXOR": 3, "FSEARLY": 4, "FSLATE": 5, "FSMISS": 6, "FSACQ": 7}


# ---------------------------------------------------------------- basic helpers
async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def apb_write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def apb_peek(dut, addr, cycles):
    """Hold a setup phase (no access) and sample PRDATA after several edges."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    vals = []
    for _ in range(cycles):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        vals.append(int(dut.PRDATA.value))
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    return vals


async def monitor(dut, addr, n, bclk=None):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    if bclk is not None:
        dut.bclk_i.value = bclk
    rec = []
    for _ in range(n):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        rec.append((int(dut.PRDATA.value), int(dut.sd_oe.value), int(dut.sd_o.value), int(dut.IRQ.value)))
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    return rec


# ---------------------------------------------------------------- model
class Cfg:
    def __init__(self, fmt, frame, mute):
        self.tdm = fmt & 1
        self.L = max(frame & 0xFF, 7) + 1
        self.mute = mute & M32
        self.sext = (fmt >> 5) & 1
        self.mskz = (fmt >> 6) & 1
        slotw = (fmt >> 16) & 31
        dataw = (fmt >> 24) & 31
        if self.tdm:
            self.D = (fmt >> 1) & 1
            self.act = 0 if (fmt >> 2) & 1 else 1
            self.level = (fmt >> 3) & 1
            self.lsb = (fmt >> 4) & 1
            self.N = ((fmt >> 8) & 7) + 1
            self.W = slotw + 1
            self.DW = min(dataw, slotw) + 1
        else:
            self.D = 1
            self.act = 0
            self.level = 1
            self.lsb = 0
            self.N = 2
            self.W = 1
            self.DW = dataw + 1


class Model:
    def __init__(self):
        self.fmt = 0x0F0F0102
        self.frame = 0x1F
        self.mute = 0
        self.sloten = 0x0303
        self.wmark = 0x0404
        self.ie = 0
        self.en = 0
        self.edge = 0
        self.hold_until = 2
        self.tx_hold = 2
        self.rx_hold = 2
        self.cfg = Cfg(self.fmt, self.frame, self.mute)
        self.txmask = 0x03
        self.rxmask = 0x03
        self.events = set()
        self.txq = deque()
        self.rx_store = []
        self.rx_pops = []
        self.rd = 0
        self.pend_vis = None
        self.s1 = 0
        self.s2 = 0
        self.reset_engine()

    def reset_engine(self):
        self.state = OFF
        self.p = 0
        self.xfer = 0
        self.fly = 0
        self.prev_fs = 0
        self.slot = 0
        self.j = 0
        self.idle = False
        self.word = 0
        self.rxw = 0
        self.uract = 0
        self.urslot = 0
        self.oract = 0
        self.orslot = 0
        self.out = (0, 0)

    def txflush(self):
        self.txq.clear()
        self.tx_hold = self.edge + 2

    def rxflush(self):
        self.rx_store = []
        self.rx_pops = []
        self.rd = 0
        self.rx_hold = self.edge + 2

    def srst(self):
        self.hold_until = self.edge + 2
        self.en = 0
        self.pend_vis = None
        self.s1 = 0
        self.s2 = 0
        self.reset_engine()
        self.txflush()
        self.rxflush()
        self.events.clear()

    def vis(self, hold):
        return max(self.edge + 3, self.hold_until + 3, hold + 3)

    def status(self):
        return (self.state | (self.xfer << 2) | (self.fly << 3) | (self.uract << 4)
                | ((self.urslot & 7) << 5) | (self.oract << 8) | ((self.orslot & 7) << 9)
                | ((1 if self.pend_vis is not None else 0) << 12))

    def exp_ris(self, txl, rxl):
        txwm = self.wmark & 0xF
        rxwm = (self.wmark >> 8) & 0xF
        r = (1 if txl <= txwm else 0) | ((1 if rxl >= rxwm else 0) << 1)
        for e in self.events:
            r |= 1 << EVBIT[e]
        return r

    def commit(self, s, k):
        c = self.cfg
        msk = (1 << c.DW) - 1
        w = self.rxw & msk
        if c.sext and (w >> (c.DW - 1)) & 1:
            w |= M32 & ~msk
        if self.oract and s != self.orslot:
            return
        if k <= self.rx_hold:
            self.oract = 0
            return
        used = len(self.rx_store) - sum(1 for v in self.rx_pops if v <= k)
        if used < 8:
            self.rx_store.append(w)
            self.oract = 0
        elif not self.oract:
            self.oract = 1
            self.orslot = s
            self.events.add("RXOR")

    def load(self, s, k):
        c = self.cfg
        if self.uract and s != self.urslot:
            self.word = c.mute
        elif self.txq and self.txq[0][1] <= k:
            self.word = self.txq.popleft()[0]
            self.uract = 0
        else:
            self.word = c.mute
            if not self.uract:
                self.uract = 1
                self.urslot = s
                self.events.add("TXUR")

    def step(self, fs, sd):
        self.edge += 1
        k = self.edge
        if k <= self.hold_until:
            self.reset_engine()
            self.s1 = 0
            self.s2 = 0
            return
        enb = self.s2
        self.s2 = self.s1
        self.s1 = self.en
        st = self.state
        if st == OFF:
            self.cfg = Cfg(self.fmt, self.frame, self.mute)
            self.txmask = self.sloten & 0xFF
            self.rxmask = (self.sloten >> 8) & 0xFF
        c = self.cfg
        ev = False
        wsr = False
        if st != OFF:
            if fs == c.act:
                ev = (not c.level) or (self.prev_fs != c.act)
            wsr = (not c.tdm) and fs == 1 and self.prev_fs == 0
        self.prev_fs = fs
        inframe = st in (LOCK, RUN)
        frame_end = inframe and self.p == c.L - 1
        expected = inframe and self.p == (c.L - 1 if c.D else 0)
        nxt = st
        realign = False
        early = late = miss = False
        if st == OFF:
            if enb:
                nxt = HUNT
        elif st == HUNT:
            if not enb:
                nxt = OFF
            elif ev:
                nxt = LOCK
                realign = True
        elif st == LOCK:
            if not enb:
                nxt = OFF
            elif ev and expected:
                nxt = RUN
                self.events.add("FSACQ")
            elif ev:
                realign = True
            elif expected:
                nxt = HUNT
        else:
            if ev and not expected:
                if self.fly:
                    late = True
                    self.events.add("FSLATE")
                else:
                    early = True
                    self.events.add("FSEARLY")
            if expected and not ev:
                miss = True
                self.events.add("FSMISS")
            if (not enb) and frame_end:
                nxt = OFF
            elif early or late:
                nxt = LOCK
                realign = True
            elif miss and self.fly:
                nxt = HUNT
        block = early or late or (miss and self.fly)
        apply = self.pend_vis is not None and k >= self.pend_vis and (st != RUN or frame_end)
        if apply:
            self.uract = 0
            self.oract = 0
        # receive (old RX mask)
        if self.xfer and (not self.idle) and self.slot < c.N and (self.rxmask >> self.slot) & 1:
            if self.j == 0:
                self.rxw = 0
            if self.j < c.DW:
                idx = self.j if c.lsb else c.DW - 1 - self.j
                self.rxw |= (sd & 1) << idx
            if c.tdm:
                last = self.j == c.W - 1 or self.p == c.L - 1
            else:
                last = frame_end or (self.slot == 0 and wsr)
            if last and not block:
                self.commit(self.slot, k)
        if apply:
            self.txmask = self.sloten & 0xFF
            self.rxmask = (self.sloten >> 8) & 0xFF
            self.pend_vis = None
        if nxt == RUN:
            if st == RUN:
                nfly = (0 if ev else 1) if expected else self.fly
            else:
                nfly = 0
            nxfer = 1 if frame_end else self.xfer
        else:
            nfly = 0
            nxfer = 0
        if realign:
            np_ = 0 if c.D else 1
        elif inframe:
            np_ = (self.p + 1) % c.L
        else:
            np_ = self.p
        if c.tdm:
            if np_ < c.N * c.W:
                nslot, nj, nidle = np_ // c.W, np_ % c.W, False
            else:
                nslot, nj, nidle = 0, 0, True
        else:
            nidle = False
            if np_ == 0:
                nslot, nj = 0, 0
            elif wsr and not frame_end:
                nslot, nj = 1, 0
            else:
                nslot, nj = self.slot, self.j + 1
        self.state, self.fly, self.xfer, self.p = nxt, nfly, nxfer, np_
        self.slot, self.j, self.idle = nslot, nj, nidle
        if nxt == OFF:
            self.uract = 0
            self.oract = 0
        txen = (not nidle) and nslot < c.N and (self.txmask >> nslot) & 1
        if nxfer and txen and nj == 0:
            self.load(nslot, k)
        if not nxfer:
            self.out = (0, 0)
        elif not txen:
            self.out = (c.mskz, 0)
        elif nj < c.DW:
            idx = nj if c.lsb else c.DW - 1 - nj
            self.out = (1, (self.word >> idx) & 1)
        else:
            self.out = (1, 0)


# ---------------------------------------------------------------- testbench helpers
async def wr(dut, m, addr, data):
    await apb_write(dut, addr, data)
    a = addr & 0xFFC
    if a == CTRL:
        m.en = data & 1
    elif a == FMT:
        if not m.en:
            m.fmt = data & 0x1F1F077F
    elif a == FRAME:
        if not m.en:
            m.frame = data & 0xFF
    elif a == MUTE:
        if not m.en:
            m.mute = data & M32
    elif a == SLOTEN:
        if m.pend_vis is None:
            m.sloten = data & 0xFFFF
            m.pend_vis = m.vis(0)
    elif a == WMARK:
        m.wmark = data & 0x0F0F
    elif a == IE:
        m.ie = data & 0x3FF
    elif a == TXDATA:
        if len(m.txq) < 8:
            m.txq.append((data & M32, m.vis(m.tx_hold)))
    elif a == CMD:
        if data & 4:
            m.srst()
        else:
            if data & 1:
                m.txflush()
            if data & 2:
                m.rxflush()


async def push_tx(dut, m, words):
    for i, w in enumerate(words):
        addr = TXDATA + (0x5000 if i % 3 == 1 else 0) + (i % 4)
        await wr(dut, m, addr, w)


async def run(dut, m, fs, sd, a, b, mism, until=None, compare=True):
    await FallingEdge(dut.PCLK)
    i = a
    while i < b:
        dut.fs_i.value = fs[i]
        dut.sd_i.value = sd[i]
        await Timer(HALF, "ns")
        got = (int(dut.sd_oe.value), int(dut.sd_o.value))
        if compare and got != m.out:
            mism.append(("pre", i, m.edge + 1, m.state, m.out, got))
        dut.bclk_i.value = 1
        m.step(fs[i], sd[i])
        await Timer(HALF, "ns")
        got2 = (int(dut.sd_oe.value), int(dut.sd_o.value))
        if compare and got2 != got:
            mism.append(("high", i, m.edge, got, got2))
        dut.bclk_i.value = 0
        i += 1
        if until is not None and until(m):
            break
    return i


async def check_state(dut, m, mism, tag=""):
    assert not mism, f"{tag} sd_o/sd_oe mismatches: {mism[:8]}"
    await ClockCycles(dut.PCLK, 8)
    got = (int(dut.sd_oe.value), int(dut.sd_o.value))
    assert got == m.out, f"{tag} frozen outputs {got} expected {m.out}"
    st = await apb_read(dut, STATUS)
    assert (st & 0x1FFF) == m.status(), f"{tag} STATUS {st:#x} expected {m.status():#x}"
    lv = await apb_read(dut, LEVEL)
    txl = len(m.txq)
    rxl = len(m.rx_store) - m.rd
    assert lv == (txl | (rxl << 8)), f"{tag} LEVEL {lv:#x} expected tx {txl} rx {rxl}"
    ris = await apb_read(dut, RIS)
    exp = m.exp_ris(txl, rxl)
    assert (ris & 0x2FF) == exp, f"{tag} RIS {ris:#x} expected {exp:#x} ({sorted(m.events)})"
    mis = await apb_read(dut, MIS)
    assert (mis & 0x2FF) == (exp & m.ie & 0x2FF), f"{tag} MIS {mis:#x}"
    if not (m.ie & 0x100):
        assert int(dut.IRQ.value) == (1 if (exp & m.ie) else 0), f"{tag} IRQ"
    await apb_write(dut, RIS, 0x3FC)
    m.events.clear()


async def read_rx(dut, m, tag=""):
    n = len(m.rx_store) - m.rd
    if n:
        vals = await apb_peek(dut, RXDATA, 3)
        assert vals == [m.rx_store[m.rd]] * 3, f"{tag} RXDATA peek {vals} expected {m.rx_store[m.rd]:#x}"
        await apb_write(dut, RXDATA, 0x12345678)
    for i in range(n):
        addr = RXDATA if i % 2 == 0 else (RXDATA | 0x3000 | 3)
        v = await apb_read(dut, addr)
        assert v == m.rx_store[m.rd], f"{tag} RX word {i}: {v:#x} expected {m.rx_store[m.rd]:#x}"
        m.rd += 1
        m.rx_pops.append(m.edge + 3)
    v = await apb_read(dut, RXDATA)
    assert v == 0, f"{tag} empty RXDATA read {v:#x}"
    lv = await apb_read(dut, LEVEL)
    assert ((lv >> 8) & 0xF) == 0, f"{tag} RXLVL after reading all {lv:#x}"


def i2s_stream(runs, idle=12):
    fs = [1] * idle
    for lo, hi in runs:
        fs += [0] * lo + [1] * hi
    return fs


def tdm_stream(act, L, nframes, win=0, drop=(), extra=(), idle=12):
    inact = 1 - act
    fs = [inact] * (idle + nframes * L + 4)
    for f in range(nframes):
        if f in drop:
            continue
        e = idle + f * L
        for t in range(max(win, 1)):
            fs[e + t] = act
    for e in extra:
        fs[e] = act
    return fs


async def run_flow(dut, seed, fmt, frame, sloten, mute, fs, nseg=3, wmark=0x0404, ie=0x2FE):
    await start(dut)
    m = Model()
    rnd = random.Random(seed)
    await wr(dut, m, IE, ie)
    await wr(dut, m, WMARK, wmark)
    await wr(dut, m, FMT, fmt)
    await wr(dut, m, FRAME, frame)
    await wr(dut, m, SLOTEN, sloten)
    await wr(dut, m, MUTE, mute)
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(8)])
    await wr(dut, m, CTRL, 0x2001)
    sd = [rnd.getrandbits(1) for _ in fs]
    mism = []
    n = len(fs)
    pos = 0
    for s in range(nseg):
        b = n * (s + 1) // nseg
        pos = await run(dut, m, fs, sd, pos, b, mism)
        await check_state(dut, m, mism, f"seg{s}")
        await read_rx(dut, m, f"seg{s}")
        await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(8 - len(m.txq))])
    return m


async def tdm_flow(dut, seed, fmt, frame, sloten, nframes, win=0, nseg=3, mute=0x5A5A1234,
                   wmark=0x0404, drop=(), extra=()):
    c = Cfg(fmt, frame, 0)
    fs = tdm_stream(c.act, c.L, nframes, win, drop, extra)
    await run_flow(dut, seed, fmt, frame, sloten, mute, fs, nseg, wmark)


# ---------------------------------------------------------------- register tests
@cocotb.test(timeout_time=2, timeout_unit="ms")
async def reset_values(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0
    assert int(dut.PRDATA.value) == 0
    exp = [(STATUS, 0), (RIS, 1), (CTRL, 0x2000), (CMD, 0), (FMT, 0x0F0F0102), (FRAME, 0x1F),
           (SLOTEN, 0x0303), (MUTE, 0), (WMARK, 0x0404), (LEVEL, 0), (TXDATA, 0), (RXDATA, 0),
           (IE, 0), (MIS, 0), (ID, 0x49325331), (0x3C, 0), (0x40, 0), (0xFFC, 0), (0x800, 0),
           (0x1038, 0x49325331), (0x3B, 0x49325331)]
    for a, v in exp:
        r = await apb_read(dut, a)
        assert r == v, f"addr {a:#x}: {r:#x} expected {v:#x}"
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = ID
    dut.PSEL.value = 0
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    assert int(dut.PREADY.value) == 1
    vals = await apb_peek(dut, ID, 2)
    assert vals == [0x49325331] * 2


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def register_access(dut):
    await start(dut)
    await apb_write(dut, CTRL, 0xFFFFFFFF)
    assert await apb_read(dut, CTRL) == 0xFF03
    await apb_write(dut, FMT, 0x12345678)
    assert await apb_read(dut, FMT) == 0x0F0F0102
    await apb_write(dut, FRAME, 0xAB)
    assert await apb_read(dut, FRAME) == 0x1F
    await apb_write(dut, MUTE, 0x5555AAAA)
    assert await apb_read(dut, MUTE) == 0
    await apb_write(dut, SLOTEN, 0xFFFFA55A)
    assert await apb_read(dut, SLOTEN) == 0xA55A
    assert (await apb_read(dut, STATUS)) & 0x1FFF == 0x1000
    await apb_write(dut, SLOTEN, 0x1234)
    assert await apb_read(dut, SLOTEN) == 0xA55A
    await apb_write(dut, CTRL, 0xFFFF00FC)
    assert await apb_read(dut, CTRL) == 0x0000  # AUDIT FIX: PWDATA[15:8]=0x00, [1:0]=0 (spec 45)
    await apb_write(dut, CTRL, 0)
    assert await apb_read(dut, CTRL) == 0
    for v in (0xFFFFFFFF, 0, 0xA5A5A5A5, 0x5A5A5A5A):
        await apb_write(dut, FMT, v)
        assert await apb_read(dut, FMT) == v & 0x1F1F077F
    await apb_write(dut, FRAME, 0xFFFFFFFF)
    assert await apb_read(dut, FRAME) == 0xFF
    await apb_write(dut, FRAME, 0x103)
    assert await apb_read(dut, FRAME) == 0x03
    await apb_write(dut, MUTE, 0xDEADBEEF)
    assert await apb_read(dut, MUTE) == 0xDEADBEEF
    await apb_write(dut, WMARK, 0xFFFFFFFF)
    assert await apb_read(dut, WMARK) == 0x0F0F
    await apb_write(dut, IE, 0xFFFFFFFF)
    assert await apb_read(dut, IE) == 0x3FF
    assert int(dut.IRQ.value) == 1
    ris = await apb_read(dut, RIS)
    mis = await apb_read(dut, MIS)
    assert (mis & 0x2FF) == (ris & 0x2FF)
    assert (ris & 0x2FF) == 0x1
    await apb_write(dut, IE, 0)
    assert int(dut.IRQ.value) == 0
    # read-only and write-only targets
    for a in (STATUS, LEVEL, ID, MIS, RXDATA, 0x3C, 0x100):
        await apb_write(dut, a, 0xFFFFFFFF)
    await apb_write(dut, RIS, 0x3)
    assert await apb_read(dut, ID) == 0x49325331
    assert await apb_read(dut, LEVEL) == 0
    assert (await apb_read(dut, STATUS)) & 0x1FFF == 0x1000
    assert await apb_read(dut, 0x3C) == 0
    assert await apb_read(dut, 0x100) == 0
    assert (await apb_read(dut, RIS)) & 0x2FF == 0x1
    # address aliasing
    await apb_write(dut, 0xABCDE000 | WMARK | 3, 0x0302)
    assert await apb_read(dut, WMARK) == 0x0302
    assert await apb_read(dut, 0x1018 | 2) == 0x0302
    # soft reset effects on PCLK side
    await apb_write(dut, CTRL, 0x1203)
    for i in range(9):
        await apb_write(dut, TXDATA, i)
    assert (await apb_read(dut, RIS)) & 0x200 == 0x200
    assert (await apb_read(dut, LEVEL)) == 8
    await apb_write(dut, CMD, 0x4)
    assert await apb_read(dut, CTRL) == 0x1202
    assert (await apb_read(dut, STATUS)) & 0x1FFF == 0
    assert await apb_read(dut, LEVEL) == 0
    assert (await apb_read(dut, RIS)) & 0x2FF == 0x1
    assert await apb_read(dut, SLOTEN) == 0xA55A
    assert await apb_read(dut, MUTE) == 0xDEADBEEF
    assert await apb_read(dut, WMARK) == 0x0302
    await apb_write(dut, SLOTEN, 0x0F0E)
    assert await apb_read(dut, SLOTEN) == 0x0F0E


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def tx_fifo_and_irq(dut):
    await start(dut)
    for i in range(8):
        await apb_write(dut, TXDATA + (0x4000 if i % 2 else 0), 0x1000 + i)
        assert await apb_read(dut, LEVEL) == i + 1
        assert (await apb_read(dut, RIS)) & 3 == (1 if i + 1 <= 4 else 0)
    assert (await apb_read(dut, RIS)) & 0x200 == 0
    await apb_write(dut, TXDATA, 0xDEAD)
    assert await apb_read(dut, LEVEL) == 8
    assert (await apb_read(dut, RIS)) & 0x2FF == 0x200
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, IE, 0x200)
    assert int(dut.IRQ.value) == 1
    assert (await apb_read(dut, MIS)) == 0x200
    await apb_write(dut, RIS, 0x2FF)
    assert (await apb_read(dut, RIS)) & 0x2FF == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, WMARK, 0x0008)
    assert (await apb_read(dut, RIS)) & 3 == 3
    await apb_write(dut, IE, 0x3)
    assert int(dut.IRQ.value) == 1
    assert (await apb_read(dut, MIS)) == 3
    await apb_write(dut, WMARK, 0x0907)
    assert (await apb_read(dut, RIS)) & 3 == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, WMARK, 0x0F0F)
    assert (await apb_read(dut, RIS)) & 3 == 1
    await apb_write(dut, WMARK, 0x0108)
    assert (await apb_read(dut, RIS)) & 3 == 1
    await apb_write(dut, CMD, 0)
    assert await apb_read(dut, LEVEL) == 8
    await apb_write(dut, CMD, 2)
    assert await apb_read(dut, LEVEL) == 8
    await apb_write(dut, CMD, 1)
    assert await apb_read(dut, LEVEL) == 0
    await apb_write(dut, WMARK, 0x0404)
    assert (await apb_read(dut, RIS)) & 3 == 1
    assert await apb_read(dut, RXDATA) == 0
    assert await apb_read(dut, LEVEL) == 0
    await apb_write(dut, TXDATA, 5)
    await apb_write(dut, TXDATA, 6)
    assert await apb_read(dut, LEVEL) == 2


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def clock_loss_detector(dut):
    await start(dut)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = STATUS
    rec = []
    for _ in range(40):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        rec.append((int(dut.PRDATA.value) >> 13) & 1)
    assert rec == [0] * 32 + [1] * 8, f"CLKLOST after reset: {rec}"
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert (await apb_read(dut, RIS)) & 0x100 == 0x100
    await apb_write(dut, IE, 0x100)
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, RIS, 0x100)
    assert (await apb_read(dut, RIS)) & 0x100 == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, CTRL, 0x0500)
    rec = await monitor(dut, STATUS, 14, bclk=1)
    got = [(r[0] >> 13) & 1 for r in rec]
    assert got == [1, 1, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1], f"CLKLOST after toggle: {got}"
    await apb_write(dut, RIS, 0x100)
    rec = await monitor(dut, RIS, 14, bclk=0)
    got = [(r[0] >> 8) & 1 for r in rec]
    irq = [r[3] for r in rec]
    assert got == [0] * 8 + [1] * 6, f"RIS.CLKLOSS after toggle: {got}"
    assert irq == got
    await apb_write(dut, RIS, 0x100)
    await apb_write(dut, CTRL, 0x0000)
    await ClockCycles(dut.PCLK, 3)
    assert (await apb_read(dut, STATUS)) & 0x2000 == 0
    await ClockCycles(dut.PCLK, 60)
    assert (await apb_read(dut, STATUS)) & 0x2000 == 0
    assert (await apb_read(dut, RIS)) & 0x100 == 0
    await apb_write(dut, CTRL, 0x0300)
    await ClockCycles(dut.PCLK, 3)
    assert (await apb_read(dut, STATUS)) & 0x2000 == 0x2000
    assert (await apb_read(dut, RIS)) & 0x100 == 0x100
    # reset with bclk high
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = STATUS
    rec = []
    for _ in range(40):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        rec.append((int(dut.PRDATA.value) >> 13) & 1)
    assert rec == [0] * 35 + [1] * 5, f"CLKLOST after reset with bclk high: {rec}"
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0


# ---------------------------------------------------------------- I2S flows
@cocotb.test(timeout_time=5, timeout_unit="ms")
async def i2s_basic(dut):
    await run_flow(dut, 1, 0x0F0F0102, 0x1F, 0x0303, 0xA5A5C3C3, i2s_stream([(16, 16)] * 9), 3)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def i2s_ignored_fields_asym(dut):
    await run_flow(dut, 2, 0x17030574, 0x2F, 0x8102, 0x00ABCDEF, i2s_stream([(20, 28)] * 8), 3,
                   wmark=0x0201)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def i2s_ws_variation(dut):
    runs = [(16, 16), (16, 16), (10, 22), (31, 1), (1, 31), (16, 16), (2, 30), (30, 2), (16, 16), (16, 16)]
    await run_flow(dut, 3, 0x13000022, 0x1F, 0x0303, 0x80000001, i2s_stream(runs), 3)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def i2s_short_frame(dut):
    await run_flow(dut, 4, 0x0F0F0142, 0x02, 0x0103, 0x0000F00F, i2s_stream([(4, 4)] * 30), 3)


# ---------------------------------------------------------------- TDM flows
@cocotb.test(timeout_time=5, timeout_unit="ms")
async def tdm_basic(dut):
    await tdm_flow(dut, 10, 0x0F0F0303, 63, 0x0F0F, 8)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def tdm_level_d0_lsb(dut):
    await tdm_flow(dut, 11, 0x0507077D, 63, 0x5AA5, 8, win=10, wmark=0x0306)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def tdm_idle_bits(dut):
    await tdm_flow(dut, 12, 0x1F090247, 39, 0x4785, 10)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def tdm_cut_slot(dut):
    await tdm_flow(dut, 13, 0x13170109, 39, 0x0303, 10, win=5)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def tdm_one_bit_slots(dut):
    await tdm_flow(dut, 14, 0x00000723, 3, 0xFFFF, 30, nseg=3, mute=0x1)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def tdm_single_slot_32(dut):
    await tdm_flow(dut, 15, 0x1F1F0033, 32, 0x0101, 10)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def tdm_slot_beyond_frame(dut):
    await tdm_flow(dut, 16, 0x0B0B0303, 31, 0x0C0F, 12)


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def tdm_long_frame(dut):
    await tdm_flow(dut, 17, 0x1F1F0703, 0xFF, 0x1881, 4, nseg=2)


# ---------------------------------------------------------------- frame-sync errors
@cocotb.test(timeout_time=8, timeout_unit="ms")
async def err_tdm_d1(dut):
    L = 32
    await tdm_flow(dut, 20, 0x0F0F0103, 0x1F, 0x0303, 21, nseg=5,
                   drop=(4, 8, 9, 15, 16), extra=(12 + 12 * L + 16, 12 + 16 * L - 3))


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def err_tdm_d0(dut):
    L = 16
    await tdm_flow(dut, 21, 0x07070101, 0x0F, 0x0303, 16, nseg=4,
                   drop=(4, 8, 9), extra=(12 + 12 * L + 8,))


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def err_i2s(dut):
    runs = ([(16, 16)] * 3 + [(48, 16)] + [(16, 16)] * 2 + [(16, 10)] + [(16, 16)] * 2
            + [(48, 16), (16, 15)] + [(16, 16)] * 2 + [(80, 16)] + [(16, 16)] * 3)
    await run_flow(dut, 22, 0x0F0F0102, 0x1F, 0x0303, 0x0BADF00D, i2s_stream(runs), 5)


# ---------------------------------------------------------------- control scenarios
@cocotb.test(timeout_time=8, timeout_unit="ms")
async def slot_mask_update(dut):
    await start(dut)
    m = Model()
    rnd = random.Random(30)
    await wr(dut, m, IE, 0x2FE)
    await wr(dut, m, MUTE, 0x77665544)
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(2)])
    await wr(dut, m, CTRL, 0x2001)
    fs = i2s_stream([(16, 16)] * 10)
    sd = [rnd.getrandbits(1) for _ in fs]
    mism = []
    pos = await run(dut, m, fs, sd, 0, 12 + 32 * 3 + 5, mism)
    await check_state(dut, m, mism, "a")
    await wr(dut, m, SLOTEN, 0x0102)
    await wr(dut, m, SLOTEN, 0x0303)
    assert await apb_read(dut, SLOTEN) == 0x0102
    await check_state(dut, m, mism, "b")
    pos = await run(dut, m, fs, sd, pos, 12 + 32 * 5 + 3, mism)
    await check_state(dut, m, mism, "c")
    await read_rx(dut, m, "c")
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(3)])
    await wr(dut, m, SLOTEN, 0x0301)
    pos = await run(dut, m, fs, sd, pos, len(fs), mism)
    await check_state(dut, m, mism, "d")
    await read_rx(dut, m, "d")


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def disable_and_format_change(dut):
    await start(dut)
    m = Model()
    rnd = random.Random(31)
    await wr(dut, m, IE, 0x2FE)
    await wr(dut, m, MUTE, 0x0F0F00FF)
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(8)])
    await wr(dut, m, CTRL, 0x2001)
    fs = i2s_stream([(16, 16)] * 16)
    sd = [rnd.getrandbits(1) for _ in fs]
    mism = []
    pos = await run(dut, m, fs, sd, 0, 12 + 32 * 2 + 7, mism)
    await check_state(dut, m, mism, "a")
    await wr(dut, m, FMT, 0x17000062)
    await wr(dut, m, MUTE, 0x11111111)
    assert await apb_read(dut, FMT) == 0x0F0F0102
    assert await apb_read(dut, MUTE) == 0x0F0F00FF
    await wr(dut, m, CTRL, 0x2000)
    await wr(dut, m, FMT, 0x17000062)
    await wr(dut, m, MUTE, 0xCAFEBABE)
    assert await apb_read(dut, FMT) == 0x17000062
    pos = await run(dut, m, fs, sd, pos, pos + 100, mism)
    await check_state(dut, m, mism, "b")
    await read_rx(dut, m, "b")
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(8 - len(m.txq))])
    await wr(dut, m, CTRL, 0x2001)
    pos = await run(dut, m, fs, sd, pos, len(fs) - 100, mism)
    await check_state(dut, m, mism, "c")
    await read_rx(dut, m, "c")
    pos = await run(dut, m, fs, sd, pos, len(fs), mism)
    await check_state(dut, m, mism, "d")
    await read_rx(dut, m, "d")


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def fifo_flush(dut):
    await start(dut)
    m = Model()
    rnd = random.Random(32)
    await wr(dut, m, IE, 0x2FE)
    await wr(dut, m, MUTE, 0x31415926)
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(8)])
    await wr(dut, m, CTRL, 0x2001)
    fs = i2s_stream([(16, 16)] * 9)
    sd = [rnd.getrandbits(1) for _ in fs]
    mism = []
    pos = await run(dut, m, fs, sd, 0, 12 + 32 * 3 + 5, mism)
    await check_state(dut, m, mism, "a")
    lv = await apb_read(dut, LEVEL)
    assert (lv >> 8) & 0xF > 0 and (lv & 0xF) > 0
    await wr(dut, m, CMD, 0x3)
    assert await apb_read(dut, LEVEL) == 0
    assert await apb_read(dut, RXDATA) == 0
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(2)])
    pos = await run(dut, m, fs, sd, pos, 12 + 32 * 6, mism)
    await check_state(dut, m, mism, "b")
    await read_rx(dut, m, "b")
    await wr(dut, m, CMD, 0x1)
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(4)])
    pos = await run(dut, m, fs, sd, pos, len(fs), mism)
    await check_state(dut, m, mism, "c")
    await read_rx(dut, m, "c")


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def soft_reset(dut):
    await start(dut)
    m = Model()
    rnd = random.Random(33)
    await wr(dut, m, IE, 0x2FE)
    await wr(dut, m, WMARK, 0x0302)
    await wr(dut, m, MUTE, 0x13572468)
    await wr(dut, m, SLOTEN, 0x0103)
    await push_tx(dut, m, [M32] * 4 + [rnd.getrandbits(32) for _ in range(4)])
    await wr(dut, m, CTRL, 0x5A01)
    fs = i2s_stream([(16, 16)] * 14)
    sd = [rnd.getrandbits(1) for _ in fs]
    mism = []
    pos = await run(dut, m, fs, sd, 0, len(fs), mism,
                    until=lambda mm: mm.edge >= 98 and mm.out == (1, 1))
    assert not mism, f"mismatches {mism[:8]}"
    await ClockCycles(dut.PCLK, 8)
    assert int(dut.sd_oe.value) == 1 and int(dut.sd_o.value) == 1
    assert (await apb_read(dut, RIS)) & 0x80 == 0x80
    assert (await apb_read(dut, LEVEL)) >> 8 > 0
    await wr(dut, m, CMD, 0x4)
    assert int(dut.sd_oe.value) == 0 and int(dut.sd_o.value) == 0
    assert await apb_read(dut, CTRL) == 0x5A00
    assert (await apb_read(dut, STATUS)) & 0x1FFF == 0
    assert await apb_read(dut, LEVEL) == 0
    assert (await apb_read(dut, RIS)) & 0x2FF == 0x1
    assert (await apb_read(dut, MIS)) & 0x2FF == 0
    assert int(dut.IRQ.value) == 0
    assert await apb_read(dut, FMT) == 0x0F0F0102
    assert await apb_read(dut, FRAME) == 0x1F
    assert await apb_read(dut, SLOTEN) == 0x0103
    assert await apb_read(dut, MUTE) == 0x13572468
    assert await apb_read(dut, WMARK) == 0x0302
    assert await apb_read(dut, IE) == 0x2FE
    assert await apb_read(dut, RXDATA) == 0
    pos = await run(dut, m, fs, sd, pos, pos + 64, mism)
    await check_state(dut, m, mism, "off")
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(8)])
    await wr(dut, m, CTRL, 0x5A01)
    pos = await run(dut, m, fs, sd, pos, len(fs), mism)
    await check_state(dut, m, mism, "after")
    await read_rx(dut, m, "after")


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def lossrst_hold(dut):
    await start(dut)
    m = Model()
    rnd = random.Random(34)
    await push_tx(dut, m, [M32] * 8)
    await wr(dut, m, CTRL, 0x2001)
    fs = i2s_stream([(16, 16)] * 14)
    sd = [rnd.getrandbits(1) for _ in fs]
    mism = []
    pos = await run(dut, m, fs, sd, 0, len(fs), mism,
                    until=lambda mm: mm.edge >= 60 and mm.out == (1, 1))
    assert not mism, f"mismatches {mism[:8]}"
    await apb_write(dut, CTRL, 0x2003)
    rec = await monitor(dut, STATUS, 80)
    q = None
    for i, r in enumerate(rec):
        if (r[0] >> 13) & 1:
            q = i
            break
    assert q is not None and q >= 1 and q + 3 < len(rec), "CLKLOST not seen"
    assert rec[q - 1][0] & 3 == 3 and rec[q - 1][1] == 1
    assert rec[q][1] == 1 and rec[q][2] == 1 and rec[q][0] & 3 == 3
    assert rec[q + 1][1] == 0 and rec[q + 1][2] == 0, f"hold not applied: {rec[q:q + 3]}"
    assert rec[q + 1][0] & 3 == 3 and rec[q + 2][0] & 3 == 3
    assert rec[q + 3][0] & 0x1FFF == 0, f"STATUS after hold {rec[q + 3][0]:#x}"
    for r in rec[q + 1:]:
        assert r[1] == 0 and r[2] == 0
    assert (await apb_read(dut, RIS)) & 0x100 == 0x100
    assert await apb_read(dut, CTRL) == 0x2003
    await apb_write(dut, RIS, 0x3FC)
    pos = await run(dut, m, fs, sd, pos, len(fs), mism, compare=False)
    await ClockCycles(dut.PCLK, 6)
    st = await apb_read(dut, STATUS)
    assert st & 3 == 3, f"port did not resume RUN: {st:#x}"
    assert (await apb_read(dut, RIS)) & 0x80 == 0x80


@cocotb.test(timeout_time=8, timeout_unit="ms")
async def async_reset(dut):
    await start(dut)
    m = Model()
    rnd = random.Random(35)
    await wr(dut, m, IE, 0x080)
    await push_tx(dut, m, [M32] * 8)
    await wr(dut, m, CTRL, 0x2001)
    fs = i2s_stream([(16, 16)] * 6)
    sd = [rnd.getrandbits(1) for _ in fs]
    mism = []
    await run(dut, m, fs, sd, 0, len(fs), mism, until=lambda mm: mm.edge >= 60 and mm.out == (1, 1))
    assert not mism, f"mismatches {mism[:8]}"
    await ClockCycles(dut.PCLK, 6)
    assert int(dut.IRQ.value) == 1
    assert int(dut.sd_oe.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.sd_oe.value) == 0 and int(dut.sd_o.value) == 0
    assert int(dut.IRQ.value) == 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert (await apb_read(dut, STATUS)) & 0x1FFF == 0
    assert (await apb_read(dut, RIS)) & 0x2FF == 0x1
    assert await apb_read(dut, CTRL) == 0x2000
    assert await apb_read(dut, LEVEL) == 0
    assert await apb_read(dut, IE) == 0
    m = Model()
    await wr(dut, m, IE, 0x2FE)
    await push_tx(dut, m, [rnd.getrandbits(32) for _ in range(8)])
    await wr(dut, m, CTRL, 0x2001)
    fs = i2s_stream([(16, 16)] * 6)
    sd = [rnd.getrandbits(1) for _ in fs]
    mism = []
    await run(dut, m, fs, sd, 0, len(fs), mism)
    await check_state(dut, m, mism, "after reset")
    await read_rx(dut, m, "after reset")
