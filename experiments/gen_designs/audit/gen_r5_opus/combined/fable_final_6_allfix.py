import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

CTRL, CMD, FMT, FRAME, SLOTEN, MUTE, WMARK, STATUS = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
LEVEL, TXDATA, RXDATA, RIS, IE, MIS, ID = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38
FMT_RST = 0x0F0F0102
FMT_MASK = 0x1F1F077F
ID_VAL = 0x49325331
OFF, HUNT, LOCK, RUN = 0, 1, 2, 3


async def start(dut, bclk=0):
    """Start the clock, drive inputs to idle, hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.bclk_i.value = bclk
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


async def raw_bit(dut, fs, sd=0):
    dut.fs_i.value = fs
    dut.sd_i.value = sd
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0


def mkfmt(tdm=0, dly=1, fspol=0, fslvl=0, lsbf=0, sext=0, mskz=0, nslot=1, slotw=15, dataw=15):
    return (tdm | dly << 1 | fspol << 2 | fslvl << 3 | lsbf << 4 | sext << 5 | mskz << 6
            | nslot << 8 | slotw << 16 | dataw << 24)


# --------------------------------------------------------------------------
# Reference model (bit-clock engine evaluated per bclk rising edge; PCLK side
# is assumed settled because the testbench pauses bclk around APB accesses).
# --------------------------------------------------------------------------
class Model:
    def setup(self):
        self.k = 0
        self.ctrl = 0x2000
        self.en = 0
        self.fmt = FMT_RST
        self.frame = 0x1F
        self.sloten = 0x0303
        self.mute = 0
        self.wmark = 0x0404
        self.ie = 0
        self.events = 0
        self.bc_reset()
        return self

    def bc_reset(self):
        k = self.k
        self.hold_until = k + 2
        self.vis_min = k + 5
        self.tx_min = k + 5
        self.rx_hold_until = k + 2
        self.en_hist = [0, 0]
        self.c_fmt = FMT_RST
        self.c_frame = 0x1F
        self.c_mute = 0
        self.txmask = 0x03
        self.rxmask = 0x03
        self.state = OFF
        self.fly = 0
        self.xfer = 0
        self.p = 0
        self.slot = None
        self.j = 0
        self.txword = 0
        self.rxword = 0
        self.uract = 0
        self.urslot = 0
        self.oract = 0
        self.orslot = 0
        self.fs_prev = 0
        self.tx = []
        self.rx_words = []
        self.rx_cnt = 0
        self.rx_pops = []
        self.upd = None

    # ---- PCLK side ----
    def write(self, addr, data):
        a = addr & 0xFFC
        k = self.k
        if a == CTRL:
            self.ctrl = data & 0xFF03
            self.en = data & 1
        elif a == CMD:
            if data & 4:
                self.bc_reset()
                self.en = 0
                self.ctrl &= ~1
                self.events = 0
            else:
                if data & 1:
                    self.tx = []
                    self.tx_min = k + 5
                if data & 2:
                    self.rx_words = []
                    self.rx_cnt = 0
                    self.rx_pops = []
                    self.rx_hold_until = k + 2
        elif a == FMT:
            if not self.en:
                self.fmt = data & FMT_MASK
        elif a == FRAME:
            if not self.en:
                self.frame = data & 0xFF
        elif a == SLOTEN:
            if self.upd is None:
                self.sloten = data & 0xFFFF
                self.upd = max(k + 3, self.vis_min)
        elif a == MUTE:
            if not self.en:
                self.mute = data & 0xFFFFFFFF
        elif a == WMARK:
            self.wmark = data & 0x0F0F
        elif a == TXDATA:
            if len(self.tx) < 8:
                self.tx.append([data & 0xFFFFFFFF, max(k + 3, self.tx_min)])
            else:
                self.events |= 0x200
        elif a == RIS:
            self.events &= ~(data & 0x3FC)
        elif a == IE:
            self.ie = data & 0x3FF

    def rxpop(self):
        if self.rx_words:
            w = self.rx_words.pop(0)
            self.rx_pops.append(self.k + 3)
            return w
        return 0

    def status(self):
        return (self.state | self.xfer << 2 | self.fly << 3 | self.uract << 4 | self.urslot << 5
                | self.oract << 8 | self.orslot << 9 | (1 << 12 if self.upd is not None else 0))

    def level(self):
        return len(self.tx) | len(self.rx_words) << 8

    def live(self):
        txwm = self.wmark & 0xF
        rxwm = (self.wmark >> 8) & 0xF
        return (1 if len(self.tx) <= txwm else 0) | (2 if len(self.rx_words) >= rxwm else 0)

    def ris(self):
        return self.events | self.live()

    def quiet(self):
        return self.state == OFF and self.en_hist == [0, 0] and self.upd is None and self.en == 0

    # ---- bit-clock side ----
    def go_off(self):
        self.state = OFF
        self.fly = 0
        self.xfer = 0
        self.uract = 0
        self.oract = 0

    def decode(self):
        f = self.c_fmt
        self.tdm = f & 1
        self.D = ((f >> 1) & 1) if self.tdm else 1
        self.fspol = (f >> 2) & 1
        self.fslvl = (f >> 3) & 1
        self.lsbf = ((f >> 4) & 1) if self.tdm else 0
        self.sext = (f >> 5) & 1
        self.mskz = (f >> 6) & 1
        self.N = (((f >> 8) & 7) + 1) if self.tdm else 2
        self.W = ((f >> 16) & 31) + 1
        dataw = (f >> 24) & 31
        self.DW = (min(dataw, self.W - 1) + 1) if self.tdm else dataw + 1
        self.L = max(self.c_frame & 0xFF, 7) + 1

    def commit(self, s, k):
        dw = self.DW
        w = self.rxword & ((1 << dw) - 1)
        if self.sext and dw < 32 and (w >> (dw - 1)) & 1:
            w |= (0xFFFFFFFF << dw) & 0xFFFFFFFF
        if self.oract and s != self.orslot:
            return
        held = k <= self.rx_hold_until
        if held or self.rx_cnt < 8:
            if not held:
                self.rx_cnt += 1
                self.rx_words.append(w)
            self.oract = 0
        else:
            if not self.oract:
                self.oract = 1
                self.orslot = s
                self.events |= 0x08

    def decide(self, fe, ws_rise, k):
        if not self.xfer:
            return (0, 0)
        if self.tdm:
            pos = self.p
            if pos < self.N * self.W:
                self.slot = pos // self.W
                self.j = pos % self.W
            else:
                self.slot = None
                self.j = 0
        else:
            if fe:
                self.slot = 0
                self.j = 0
            elif ws_rise:
                self.slot = 1
                self.j = 0
            else:
                self.j += 1
        s = self.slot
        if s is None or not (self.txmask >> s) & 1:
            return (0, self.mskz)
        if self.j == 0:
            if self.uract and s != self.urslot:
                self.txword = self.c_mute
            elif self.tx and self.tx[0][1] <= k:
                self.txword = self.tx.pop(0)[0]
                self.uract = 0
            else:
                self.txword = self.c_mute
                if not self.uract:
                    self.uract = 1
                    self.urslot = s
                    self.events |= 0x04
        if self.j < self.DW:
            b = self.j if self.lsbf else self.DW - 1 - self.j
            return ((self.txword >> b) & 1, 1)
        return (0, 1)

    def edge(self, fs, sd):
        self.k += 1
        k = self.k
        if k <= self.hold_until:
            return (0, 0)
        enb = self.en_hist[0]
        self.en_hist = [self.en_hist[1], self.en]
        while self.rx_pops and self.rx_pops[0] <= k:
            self.rx_pops.pop(0)
            self.rx_cnt -= 1
        prev = self.fs_prev
        self.fs_prev = fs
        st = self.state
        upd_ready = self.upd is not None and k >= self.upd
        if st == OFF:
            self.c_fmt = self.fmt
            self.c_frame = self.frame
            self.c_mute = self.mute
            self.txmask = self.sloten & 0xFF
            self.rxmask = (self.sloten >> 8) & 0xFF
            if upd_ready:
                self.upd = None
            self.go_off()
            if enb:
                self.state = HUNT
            return (0, 0)
        self.decode()
        L = self.L
        act = (0 if self.fspol else 1) if self.tdm else 0
        is_act = fs == act
        was_act = prev == act
        if self.tdm and not self.fslvl:
            ev = is_act
        else:
            ev = is_act and not was_act
        ws_rise = (not self.tdm) and fs == 1 and prev == 0
        fe = self.p == L - 1
        exp = fe if self.D else self.p == 0
        realign = 0 if self.D else 1
        old_rxmask = self.rxmask
        if upd_ready and (st != RUN or fe):
            self.txmask = self.sloten & 0xFF
            self.rxmask = (self.sloten >> 8) & 0xFF
            self.uract = 0
            self.oract = 0
            self.upd = None
        if st == HUNT:
            if not enb:
                self.go_off()
            elif ev:
                self.state = LOCK
                self.p = realign
            return (0, 0)
        if st == LOCK:
            if not enb:
                self.go_off()
                return (0, 0)
            if ev and exp:
                self.state = RUN
                self.events |= 0x80
                self.p = (self.p + 1) % L
                self.xfer = 1 if fe else 0
                self.fly = 0
                return self.decide(fe, ws_rise, k)
            if ev:
                self.p = realign
            elif exp:
                self.state = HUNT
            else:
                self.p = (self.p + 1) % L
            return (0, 0)
        # RUN
        early = ev and (not exp) and not self.fly
        late = ev and (not exp) and self.fly
        miss = exp and not ev
        if early:
            self.events |= 0x10
        if late:
            self.events |= 0x20
        if miss:
            self.events |= 0x40
        err = early or late or (miss and self.fly)
        s = self.slot
        if self.xfer and s is not None and (old_rxmask >> s) & 1:
            j = self.j
            if j == 0:
                self.rxword = 0
            if j < self.DW:
                b = j if self.lsbf else self.DW - 1 - j
                self.rxword |= (sd & 1) << b
            if self.tdm:
                last = (j == self.W - 1) or fe
            else:
                last = fe or (s == 0 and ws_rise)
            if last and not err:
                self.commit(s, k)
        if (not enb) and fe:
            nxt = OFF
        elif early or late:
            nxt = LOCK
        elif miss and self.fly:
            nxt = HUNT
        else:
            nxt = RUN
        if nxt == RUN:
            if exp:
                self.fly = 0 if ev else 1
            if fe:
                self.xfer = 1
        else:
            self.fly = 0
            self.xfer = 0
        if nxt == LOCK:
            self.p = realign
        else:
            self.p = (self.p + 1) % L
        self.state = nxt
        if nxt == OFF:
            self.go_off()
        if nxt != RUN:
            return (0, 0)
        return self.decide(fe, ws_rise, k)


# --------------------------------------------------------------------------
# Testbench wrapper
# --------------------------------------------------------------------------
class TB:
    def setup(self, dut):
        self.dut = dut
        self.m = Model().setup()
        self.last = (0, 0)
        return self

    async def init(self):
        await start(self.dut)
        await self.wr(CTRL, 0)

    def outs(self):
        return (int(self.dut.sd_o.value), int(self.dut.sd_oe.value))

    async def wr(self, addr, data):
        await apb_write(self.dut, addr, data)
        self.m.write(addr, data)

    async def rd(self, addr):
        v = await apb_read(self.dut, addr)
        if (addr & 0xFFC) == RXDATA:
            exp = self.m.rxpop()
            assert v == exp, f"RXDATA got {v:#x} exp {exp:#x}"
        return v

    async def bit(self, fs, sd, mid=None):
        d = self.dut
        d.fs_i.value = fs
        d.sd_i.value = sd
        await FallingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        d.bclk_i.value = 1
        exp = self.m.edge(fs, sd)
        if mid is None:
            await FallingEdge(d.PCLK)
            await FallingEdge(d.PCLK)
        else:
            await mid()
        got = self.outs()
        assert got == self.last, f"sd_o/sd_oe changed before bclk fall: {got} vs {self.last} k={self.m.k}"
        d.bclk_i.value = 0
        await Timer(1, "ns")
        got = self.outs()
        assert got == exp, f"sd_o/sd_oe got {got} exp {exp} at edge {self.m.k}"
        self.last = exp

    async def bit_probe(self, fs, sd, addr):
        m = self.m
        d = self.dut
        old = (m.status(), m.level(), m.ris(), m.events)
        samples = []

        async def mid():
            d.PSEL.value = 1
            d.PENABLE.value = 0
            d.PWRITE.value = 0
            d.PADDR.value = addr
            for _ in range(3):
                await RisingEdge(d.PCLK)
                await ReadOnly()
                samples.append((int(d.PRDATA.value), int(d.IRQ.value)))
            await FallingEdge(d.PCLK)
            d.PSEL.value = 0

        await self.bit(fs, sd, mid=mid)
        new = (m.status(), m.level(), m.ris(), m.events)
        ris_seq = [old[2], old[3] | (new[2] & 3), new[2]]
        if addr == STATUS:
            exp = [old[0], new[0], new[0]]
        elif addr == LEVEL:
            exp = [old[1], new[1], new[1]]
        else:
            exp = ris_seq
        for i in range(3):
            assert samples[i][0] == exp[i], \
                f"probe {addr:#x} sample {i}: got {samples[i][0]:#x} exp {exp[i]:#x} k={m.k}"
            irq = 1 if (ris_seq[i] & m.ie) else 0
            assert samples[i][1] == irq, f"IRQ probe sample {i}: got {samples[i][1]} exp {irq} k={m.k}"

    async def check_all(self):
        m = self.m
        v = await self.rd(STATUS)
        assert v == m.status(), f"STATUS got {v:#x} exp {m.status():#x} k={m.k}"
        v = await self.rd(LEVEL)
        assert v == m.level(), f"LEVEL got {v:#x} exp {m.level():#x} k={m.k}"
        v = await self.rd(RIS)
        assert v == m.ris(), f"RIS got {v:#x} exp {m.ris():#x} k={m.k}"
        v = await self.rd(MIS)
        assert v == (m.ris() & m.ie), f"MIS got {v:#x}"
        irq = 1 if (m.ris() & m.ie) else 0
        assert int(self.dut.IRQ.value) == irq, "IRQ mismatch"
        assert int(self.dut.PREADY.value) == 1

    async def check_cfg(self):
        m = self.m
        assert await self.rd(CTRL) == m.ctrl
        assert await self.rd(FMT) == m.fmt
        assert await self.rd(FRAME) == m.frame
        assert await self.rd(SLOTEN) == m.sloten
        assert await self.rd(MUTE) == m.mute
        assert await self.rd(WMARK) == m.wmark
        assert await self.rd(IE) == m.ie


class Stim:
    def setup(self, tb, rng):
        m = tb.m
        f = m.fmt
        self.rng = rng
        self.tdm = f & 1
        self.L = max(m.frame & 0xFF, 7) + 1
        d = ((f >> 1) & 1) if self.tdm else 1
        self.sync_q = self.L - 1 if d else 0
        self.act = (0 if (f >> 2) & 1 else 1) if self.tdm else 0
        self.pulse = bool(self.tdm) and not ((f >> 3) & 1)
        self.q = rng.randrange(self.L)
        self.skip = False
        self.half = rng.randint(1, self.L - 1)
        return self

    def next_fs(self, p_skip):
        rel = (self.q - self.sync_q) % self.L
        if rel == 0:
            self.skip = self.rng.random() < p_skip
            if self.rng.random() < 0.15:
                self.half = self.rng.randint(1, self.L - 1)
        if self.skip:
            a = False
        elif self.pulse:
            a = rel == 0
        else:
            a = rel < self.half
        self.q = (self.q + 1) % self.L
        return self.act if a else 1 - self.act

    def jump(self):
        self.q = self.sync_q


async def rand_op(tb, rng):
    m = tb.m
    hi = (rng.getrandbits(20) << 12) if rng.random() < 0.3 else 0
    lo = rng.getrandbits(2) if rng.random() < 0.3 else 0
    al = hi | lo
    if not m.en and rng.random() < 0.3:
        await tb.wr(CTRL, 1)
        return
    r = rng.random()
    if r < 0.33:
        await tb.wr(TXDATA | al, rng.getrandbits(32))
    elif r < 0.60:
        await tb.rd(RXDATA | al)
    elif r < 0.75:
        await tb.check_all()
    elif r < 0.80:
        await tb.wr(RIS | al, rng.getrandbits(10))
    elif r < 0.835:
        await tb.wr(CTRL, m.en ^ 1)
    elif r < 0.855:
        await tb.wr(CMD, rng.randint(1, 3))
    elif r < 0.895:
        v = rng.choice([0x0303, 0xFFFF, 0x0101, 0x0202, 0x0000, 0x00FF, 0xFF00,
                        rng.getrandbits(16), rng.getrandbits(16), rng.getrandbits(16)])
        await tb.wr(SLOTEN | al, v)
    elif r < 0.925:
        if rng.random() < 0.5:
            await tb.wr(WMARK, rng.getrandbits(12))
        else:
            await tb.wr(IE, rng.getrandbits(10))
    elif r < 0.95:
        if m.en:
            await tb.wr(FMT, rng.getrandbits(32))
            await tb.wr(FRAME, rng.getrandbits(8))
            await tb.wr(MUTE, rng.getrandbits(32))
            await tb.check_cfg()
        else:
            await tb.wr(RXDATA, rng.getrandbits(32))
            await tb.wr(STATUS, rng.getrandbits(32))
    elif r < 0.97:
        await tb.check_cfg()
    else:
        await tb.wr(RXDATA | al, rng.getrandbits(32))
        assert await tb.rd(TXDATA | al) == 0
        assert await tb.rd(CMD) == 0


async def stream(tb, rng, stim, nbits, p_skip, p_jump, p_op, p_probe):
    for _ in range(nbits):
        fs = stim.next_fs(p_skip)
        sd = rng.getrandbits(1)
        if rng.random() < p_probe:
            await tb.bit_probe(fs, sd, rng.choice([STATUS, LEVEL, RIS]))
        else:
            await tb.bit(fs, sd)
        if rng.random() < p_jump:
            stim.jump()
        if rng.random() < p_op:
            await rand_op(tb, rng)


async def shutdown(tb, rng, stim):
    if tb.m.en:
        await tb.wr(CTRL, 0)
    n = 0
    while not tb.m.quiet():
        await tb.bit(stim.next_fs(0), rng.getrandbits(1))
        n += 1
        assert n < 3000, "port did not go OFF"
    await tb.check_all()
    while tb.m.rx_words:
        await tb.rd(RXDATA)
    await tb.rd(RXDATA)
    await tb.check_all()


async def segment(tb, rng, fmt, frame, sloten, mute=None, nbits=1500, p_skip=0.05, p_jump=None,
                  p_op=0.2, p_probe=0.04, prefill=0, wmark=None, ie=None):
    m = tb.m
    assert m.quiet()
    if mute is None:
        mute = rng.getrandbits(32)
    if wmark is None:
        wmark = rng.choice([0x0404, 0x0404, rng.getrandbits(12)])
    if ie is None:
        ie = rng.choice([0x3FC, 0x3FF, 0, rng.getrandbits(10)])
    await tb.wr(FMT, fmt)
    await tb.wr(FRAME, frame)
    await tb.wr(MUTE, mute)
    await tb.wr(SLOTEN, sloten)
    await tb.wr(WMARK, wmark)
    await tb.wr(IE, ie)
    await tb.check_cfg()
    for _ in range(prefill):
        await tb.wr(TXDATA, rng.getrandbits(32))
    await tb.wr(CTRL, 1)
    stim = Stim().setup(tb, rng)
    if p_jump is None:
        p_jump = 0.15 / stim.L
    await stream(tb, rng, stim, nbits, p_skip, p_jump, p_op, p_probe)
    await shutdown(tb, rng, stim)


async def run_cfgs(dut, seed, cfgs):
    rng = random.Random(seed)
    tb = TB().setup(dut)
    await tb.init()
    for c in cfgs:
        await segment(tb, rng, **c)


def rand_cfg(rng):
    tdm = 1 if rng.random() < 0.7 else 0
    slotw = rng.choice([0, 1, 3, 4, 7, 7, 11, 15, 15, 23, 31, rng.randrange(32)])
    dataw = rng.choice([slotw, rng.randrange(32), rng.randrange(32)])
    nslot = rng.randrange(8)
    flen = rng.choice([0, 7, 8, 15, 19, 23, 31, 31, 47, 63, rng.randrange(100), rng.randrange(100)])
    fmt = tdm | rng.getrandbits(6) << 1 | nslot << 8 | slotw << 16 | dataw << 24
    sloten = rng.choice([0x0303, 0xFFFF, 0x0F0F, rng.getrandbits(16), rng.getrandbits(16)])
    L = max(flen, 7) + 1
    return dict(fmt=fmt, frame=flen, sloten=sloten, nbits=max(700, 14 * L),
                prefill=rng.randint(0, 8), p_op=rng.choice([0.1, 0.2, 0.3]))


# --------------------------------------------------------------------------
# Directed tests (PCLK domain)
# --------------------------------------------------------------------------
@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0
    assert int(dut.PRDATA.value) == 0
    exp = [(STATUS, 0), (RIS, 1), (CTRL, 0x2000), (CMD, 0), (FMT, FMT_RST), (FRAME, 0x1F),
           (SLOTEN, 0x0303), (MUTE, 0), (WMARK, 0x0404), (LEVEL, 0), (TXDATA, 0), (RXDATA, 0),
           (IE, 0), (MIS, 0), (ID, ID_VAL)]
    for a, v in exp:
        got = await apb_read(dut, a)
        assert got == v, f"reset value at {a:#x}: {got:#x} != {v:#x}"
        assert int(dut.PREADY.value) == 1
        await Timer(1, "ns")  # AUDIT FIX: let the PSEL=0 write apply before sampling PRDATA
        assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0


@cocotb.test()
async def test_reg_rw(dut):
    await start(dut)
    await apb_write(dut, CTRL, 0xFFFFFFFE)
    assert await apb_read(dut, CTRL) == 0xFF02
    await apb_write(dut, CTRL, 0)
    assert await apb_read(dut, CTRL) == 0
    for v in [0xFFFFFFFF, 0, 0xA5A5A5A5, 0x5A5A5A5A, FMT_RST]:
        await apb_write(dut, FMT, v)
        assert await apb_read(dut, FMT) == v & FMT_MASK
    for v in [0xFFFFFFFF, 0x103, 0, 0x1F]:
        await apb_write(dut, FRAME, v)
        assert await apb_read(dut, FRAME) == v & 0xFF
    for v in [0xFFFFFFFF, 0xDEADBEEF, 0x12345678]:
        await apb_write(dut, MUTE, v)
        assert await apb_read(dut, MUTE) == v
    await apb_write(dut, WMARK, 0xFFFFFFFF)
    assert await apb_read(dut, WMARK) == 0x0F0F
    assert await apb_read(dut, RIS) == 1
    await apb_write(dut, IE, 0xFFFFFFFF)
    assert await apb_read(dut, IE) == 0x3FF
    assert await apb_read(dut, MIS) == 1
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, WMARK, 0x0A05)
    assert await apb_read(dut, WMARK) == 0x0A05
    await apb_write(dut, IE, 0x155)
    assert await apb_read(dut, IE) == 0x155
    assert await apb_read(dut, MIS) == 1
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, IE, 0x2)
    assert await apb_read(dut, MIS) == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, WMARK, 0)
    assert await apb_read(dut, RIS) == 3
    assert await apb_read(dut, MIS) == 2
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, WMARK, 0x0900)
    assert await apb_read(dut, RIS) == 1
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, RIS, 0x3FF)
    assert await apb_read(dut, RIS) == 1
    # read-only registers ignore writes
    for a in [STATUS, LEVEL, MIS, ID, RXDATA]:
        await apb_write(dut, a, 0xFFFFFFFF)
    assert await apb_read(dut, STATUS) == 0
    assert await apb_read(dut, LEVEL) == 0
    assert await apb_read(dut, MIS) == 0
    assert await apb_read(dut, ID) == ID_VAL
    assert await apb_read(dut, RXDATA) == 0
    assert await apb_read(dut, LEVEL) == 0
    # write-only registers
    await apb_write(dut, TXDATA, 0xFFFFFFFF)
    assert await apb_read(dut, TXDATA) == 0
    assert await apb_read(dut, LEVEL) == 1
    await apb_write(dut, CMD, 0)
    assert await apb_read(dut, CMD) == 0
    assert await apb_read(dut, LEVEL) == 1
    await apb_write(dut, CMD, 1)
    assert await apb_read(dut, CMD) == 0
    assert await apb_read(dut, LEVEL) == 0
    await apb_write(dut, TXDATA, 0x1)
    await apb_write(dut, CMD, 0xFFFFFFF8)
    assert await apb_read(dut, LEVEL) == 1
    await apb_write(dut, CMD, 2)
    assert await apb_read(dut, LEVEL) == 1
    # unmapped offsets
    await apb_write(dut, IE, 0)
    for a in [0x3C, 0x40, 0x44, 0x80, 0x100, 0x200, 0x400, 0x800, 0x7FC, 0xFFC, 0x818, 0x42C]:
        await apb_write(dut, a, 0xFFFFFFFF)
        assert await apb_read(dut, a) == 0, f"unmapped {a:#x}"
    assert await apb_read(dut, CTRL) == 0
    assert await apb_read(dut, FMT) == FMT_RST
    assert await apb_read(dut, FRAME) == 0x1F
    assert await apb_read(dut, MUTE) == 0x12345678
    assert await apb_read(dut, WMARK) == 0x0900
    assert await apb_read(dut, IE) == 0
    assert await apb_read(dut, LEVEL) == 1
    assert await apb_read(dut, RIS) == 0  # AUDIT FIX: TXLVL=1 > TXWM=0, RXWM=9 > 8 (spec 304-305, 315)
    assert await apb_read(dut, SLOTEN) == 0x0303
    assert await apb_read(dut, STATUS) == 0
    # address aliasing
    await apb_write(dut, 0xABCDE01B, 0x0703)
    assert await apb_read(dut, WMARK) == 0x0703
    assert await apb_read(dut, 0x5501A) == 0x0703
    await apb_write(dut, 0x16, 0xCAFEF00D)
    assert await apb_read(dut, MUTE) == 0xCAFEF00D
    assert await apb_read(dut, 0xFFFFF03B) == ID_VAL
    assert await apb_read(dut, 0x39) == ID_VAL
    # PRDATA gating
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = ID
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 1
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == ID_VAL
    dut.PADDR.value = MUTE
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0xCAFEF00D
    dut.PADDR.value = 0x3C
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    # SLOTEN / PEND with stopped bit clock
    await apb_write(dut, SLOTEN, 0xFFFFFFFF)
    assert await apb_read(dut, SLOTEN) == 0xFFFF
    assert await apb_read(dut, STATUS) == 0x1000
    await apb_write(dut, SLOTEN, 0)
    assert await apb_read(dut, SLOTEN) == 0xFFFF
    assert await apb_read(dut, STATUS) == 0x1000
    await apb_write(dut, CMD, 4)
    assert await apb_read(dut, STATUS) == 0
    assert await apb_read(dut, SLOTEN) == 0xFFFF
    assert await apb_read(dut, LEVEL) == 0
    await apb_write(dut, SLOTEN, 0x1234)
    assert await apb_read(dut, SLOTEN) == 0x1234
    assert await apb_read(dut, STATUS) == 0x1000


@cocotb.test()
async def test_cfg_lock(dut):
    await start(dut)
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, FMT, 0x0A0B0355)
    await apb_write(dut, FRAME, 0x44)
    await apb_write(dut, MUTE, 0x11112222)
    await apb_write(dut, CTRL, 1)
    assert await apb_read(dut, CTRL) == 1
    await apb_write(dut, FMT, 0xFFFFFFFF)
    await apb_write(dut, FRAME, 0xFF)
    await apb_write(dut, MUTE, 0xFFFFFFFF)
    assert await apb_read(dut, FMT) == 0x0A0B0355
    assert await apb_read(dut, FRAME) == 0x44
    assert await apb_read(dut, MUTE) == 0x11112222
    await apb_write(dut, WMARK, 0x0102)
    await apb_write(dut, IE, 0x2AA)
    await apb_write(dut, SLOTEN, 0xBEEF)
    assert await apb_read(dut, WMARK) == 0x0102
    assert await apb_read(dut, IE) == 0x2AA
    assert await apb_read(dut, SLOTEN) == 0xBEEF
    await apb_write(dut, CTRL, 3)
    assert await apb_read(dut, CTRL) == 3
    await apb_write(dut, FMT, 0)
    assert await apb_read(dut, FMT) == 0x0A0B0355
    await apb_write(dut, CTRL, 2)
    await apb_write(dut, FMT, 0x01020304)
    await apb_write(dut, FRAME, 0x09)
    await apb_write(dut, MUTE, 0x33334444)
    assert await apb_read(dut, FMT) == 0x01020304
    assert await apb_read(dut, FRAME) == 0x09
    assert await apb_read(dut, MUTE) == 0x33334444
    assert int(dut.sd_oe.value) == 0
    assert int(dut.sd_o.value) == 0


@cocotb.test()
async def test_fifo_pclk_side(dut):
    tb = TB().setup(dut)
    await tb.init()
    await tb.check_all()
    assert await tb.rd(RXDATA) == 0
    await tb.check_all()
    for i in range(8):
        await tb.wr(TXDATA, 0x1000 + i)
        await tb.check_all()
        assert await tb.rd(LEVEL) == i + 1
    assert await tb.rd(RIS) == 0
    await tb.wr(IE, 0x200)
    assert int(dut.IRQ.value) == 0
    # overflow: check TXOVF/IRQ set right at the write's edge
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = TXDATA, 0xBAD
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    assert int(dut.IRQ.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    tb.m.write(TXDATA, 0xBAD)
    await tb.check_all()
    assert await tb.rd(RIS) == 0x200
    assert await tb.rd(LEVEL) == 8
    for wm in [0x0000, 0x0007, 0x0008, 0x000F, 0x0100, 0x0800, 0x0900, 0x0F0F, 0x0404]:
        await tb.wr(WMARK, wm)
        await tb.check_all()
    for ie in [0x3FF, 0x1, 0x2, 0x1FF, 0x200, 0]:
        await tb.wr(IE, ie)
        await tb.check_all()
    await tb.wr(IE, 0x200)
    await tb.wr(RIS, 0x1FF)
    await tb.check_all()
    assert await tb.rd(RIS) == 0x200
    await tb.wr(RIS, 0x200)
    await tb.check_all()
    assert await tb.rd(RIS) == 0
    await tb.wr(CMD, 2)
    await tb.check_all()
    assert await tb.rd(LEVEL) == 8
    await tb.wr(CMD, 1)
    await tb.check_all()
    assert await tb.rd(LEVEL) == 0
    assert await tb.rd(RIS) == 1
    await tb.wr(TXDATA, 5)
    await tb.wr(TXDATA, 6)
    await tb.wr(CMD, 3)
    await tb.check_all()
    assert await tb.rd(LEVEL) == 0
    await tb.wr(TXDATA, 7)
    await tb.check_all()
    await tb.check_cfg()


@cocotb.test()
async def test_sloten_pend(dut):
    tb = TB().setup(dut)
    await tb.init()
    for _ in range(8):
        await tb.bit(0, 0)
    await tb.check_all()
    await tb.wr(SLOTEN, 0x1234)
    assert await tb.rd(STATUS) == 0x1000
    await tb.wr(SLOTEN, 0xFFFF)
    assert await tb.rd(SLOTEN) == 0x1234
    await tb.bit(0, 0)
    assert await tb.rd(STATUS) == 0x1000
    await tb.bit_probe(0, 0, STATUS)
    assert await tb.rd(STATUS) == 0x1000
    await tb.bit_probe(0, 0, STATUS)
    assert await tb.rd(STATUS) == 0
    await tb.wr(SLOTEN, 0x0F0F)
    assert await tb.rd(SLOTEN) == 0x0F0F
    await tb.check_all()
    # SRST clears PEND with the bit clock stopped
    await tb.wr(CMD, 4)
    await tb.check_all()
    assert await tb.rd(STATUS) == 0
    await tb.wr(SLOTEN, 0x0303)
    assert await tb.rd(SLOTEN) == 0x0303
    for _ in range(8):
        await tb.bit(0, 0)
        await tb.check_all()
    assert await tb.rd(STATUS) == 0


# --------------------------------------------------------------------------
# Clock-loss detector
# --------------------------------------------------------------------------
@cocotb.test()
async def test_clkloss_default(dut):
    await start(dut)
    dut.PSEL.value = 1
    dut.PADDR.value = STATUS
    for mm in range(1, 40):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        exp = 0x2000 if mm >= 33 else 0
        assert int(dut.PRDATA.value) == exp, f"CLKLOST at edge {mm}"
        assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert await apb_read(dut, RIS) == 0x101
    assert await apb_read(dut, CTRL) == 0x2000
    assert int(dut.sd_oe.value) == 0


@cocotb.test()
async def test_clkloss_bclk_high_at_reset(dut):
    await start(dut, bclk=1)
    dut.PSEL.value = 1
    dut.PADDR.value = STATUS
    for mm in range(1, 42):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        exp = 0x2000 if mm >= 36 else 0
        assert int(dut.PRDATA.value) == exp, f"CLKLOST at edge {mm}"
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert await apb_read(dut, RIS) == 0x101


@cocotb.test()
async def test_clkloss_timing(dut):
    await start(dut)
    await apb_write(dut, CTRL, 0x2800)
    await apb_write(dut, IE, 0x100)
    b = 0
    for _ in range(6):
        await FallingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        b ^= 1
        dut.bclk_i.value = b
    await apb_write(dut, RIS, 0x100)
    assert await apb_read(dut, RIS) == 1
    assert await apb_read(dut, STATUS) == 0
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 1
    dut.PSEL.value = 1
    dut.PADDR.value = STATUS
    for mm in range(1, 51):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        lost = 1 if mm >= 44 else 0
        assert int(dut.PRDATA.value) == (0x2000 if lost else 0), f"CLKLOST edge {mm}"
        assert int(dut.IRQ.value) == lost, f"IRQ edge {mm}"
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0
    for mm in range(1, 6):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        assert int(dut.PRDATA.value) == (0x2000 if mm < 3 else 0), f"CLKLOST clear edge {mm}"
        assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert await apb_read(dut, RIS) == 0x101
    await apb_write(dut, RIS, 0x100)
    assert await apb_read(dut, RIS) == 1
    assert int(dut.IRQ.value) == 0
    # lost again
    await ClockCycles(dut.PCLK, 50)
    assert await apb_read(dut, STATUS) == 0x2000
    assert await apb_read(dut, RIS) == 0x101
    assert int(dut.IRQ.value) == 1
    # detector off
    await apb_write(dut, CTRL, 0)
    assert await apb_read(dut, STATUS) == 0
    await apb_write(dut, RIS, 0x100)
    await ClockCycles(dut.PCLK, 60)
    assert await apb_read(dut, RIS) == 1
    assert await apb_read(dut, STATUS) == 0
    # short timeout
    await apb_write(dut, CTRL, 0x0300)
    await ClockCycles(dut.PCLK, 12)
    assert await apb_read(dut, STATUS) == 0x2000
    assert await apb_read(dut, RIS) == 0x101
    assert await apb_read(dut, CTRL) == 0x0300
    assert int(dut.sd_oe.value) == 0


async def to_run_ones(tb, rng, ctrl, fmt):
    await tb.wr(FMT, fmt)
    for _ in range(8):
        await tb.wr(TXDATA, 0xFFFFFFFF)
    await tb.wr(CTRL, ctrl)
    stim = Stim().setup(tb, rng)
    stim.half = 16
    n = 0
    while not (tb.m.state == RUN and tb.m.xfer):
        await tb.bit(stim.next_fs(0), rng.getrandbits(1))
        n += 1
        assert n < 300
    return stim


@cocotb.test()
async def test_lossrst(dut):
    rng = random.Random(77)
    tb = TB().setup(dut)
    await tb.init()
    await tb.wr(IE, 0x100)
    stim = await to_run_ones(tb, rng, 1, mkfmt(mskz=1))
    await tb.wr(CTRL, 0x2803)
    n = 0
    while True:
        await tb.bit(stim.next_fs(0), 1)
        n += 1
        if tb.last == (1, 1):
            break
        assert n < 100
    old = tb.m.status()
    assert (old & 7) == 7
    d = dut
    d.PSEL.value = 1
    d.PADDR.value = STATUS
    for mm in range(1, 51):
        await RisingEdge(d.PCLK)
        await ReadOnly()
        st = int(d.PRDATA.value)
        lost = 1 if mm >= 44 else 0
        assert (st >> 13) & 1 == lost, f"CLKLOST edge {mm}"
        assert (st >> 12) & 1 == 0
        sd = (int(d.sd_o.value), int(d.sd_oe.value))
        assert sd == ((1, 1) if mm <= 44 else (0, 0)), f"sd at edge {mm}: {sd}"
        assert (st & 0xFFF) == (old if mm <= 46 else 0), f"STATUS at edge {mm}: {st:#x}"
        assert int(d.IRQ.value) == lost
    await FallingEdge(d.PCLK)
    d.PSEL.value = 0
    assert await apb_read(dut, CTRL) == 0x2803
    assert (await apb_read(dut, RIS)) & 0x100
    assert await apb_read(dut, STATUS) == 0x2000
    # restart the bit clock
    await raw_bit(dut, 1)
    for _ in range(6):
        await FallingEdge(d.PCLK)
    await raw_bit(dut, 1)
    await raw_bit(dut, 1)
    assert await apb_read(dut, STATUS) == 0
    assert (int(d.sd_o.value), int(d.sd_oe.value)) == (0, 0)
    await raw_bit(dut, 1)
    assert await apb_read(dut, STATUS) == 1
    q = 16
    for _ in range(32 * 4):
        await raw_bit(dut, 0 if (q % 32) < 16 else 1)
        q += 1
    await Timer(1, "ns")
    st = await apb_read(dut, STATUS)
    assert (st & 0xF) == 7, f"STATUS after restart {st:#x}"
    assert (st >> 12) == 0
    assert int(d.sd_oe.value) == 1
    assert await apb_read(dut, CTRL) == 0x2803


@cocotb.test()
async def test_lossrst_disabled_keeps_running(dut):
    """Clock loss with LOSSRST = 0: engine freezes, outputs and STATUS keep values."""
    rng = random.Random(78)
    tb = TB().setup(dut)
    await tb.init()
    stim = await to_run_ones(tb, rng, 1, mkfmt(mskz=1))
    await tb.wr(CTRL, 0x0501)
    n = 0
    while True:
        await tb.bit(stim.next_fs(0), 1)
        n += 1
        if tb.last == (1, 1):
            break
        assert n < 100
    old = tb.m.status()
    await ClockCycles(dut.PCLK, 30)
    await FallingEdge(dut.PCLK)
    assert tb.outs() == (1, 1)
    assert await apb_read(dut, STATUS) == (old | 0x2000)
    assert (await apb_read(dut, RIS)) & 0x100
    assert await apb_read(dut, LEVEL) == tb.m.level()
    await tb.wr(CTRL, 0x0001)
    await tb.wr(RIS, 0x100)
    await tb.check_all()
    # resume: the frozen engine continues exactly where it stopped
    for _ in range(200):
        await tb.bit(stim.next_fs(0), rng.getrandbits(1))
    await tb.check_all()
    await shutdown(tb, rng, stim)


# --------------------------------------------------------------------------
# Soft reset / hard reset during operation
# --------------------------------------------------------------------------
@cocotb.test()
async def test_srst(dut):
    rng = random.Random(91)
    tb = TB().setup(dut)
    await tb.init()
    await tb.wr(MUTE, 0x1234ABCD)
    await tb.wr(WMARK, 0x0302)
    await tb.wr(IE, 0x80)
    stim = await to_run_ones(tb, rng, 3, mkfmt(mskz=1, sext=1))
    n = 0
    while True:
        await tb.bit(stim.next_fs(0), 1)
        n += 1
        if tb.last == (1, 1) and n >= 40:
            break
        assert n < 120
    await tb.check_all()
    assert tb.m.events & 0x80
    assert int(dut.IRQ.value) == 1
    d = dut
    await FallingEdge(d.PCLK)
    d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 1, 0, 1
    d.PADDR.value, d.PWDATA.value = CMD, 4
    await FallingEdge(d.PCLK)
    d.PENABLE.value = 1
    assert tb.outs() == (1, 1)
    await RisingEdge(d.PCLK)
    await ReadOnly()
    assert tb.outs() == (0, 0)
    assert int(d.IRQ.value) == 0
    await FallingEdge(d.PCLK)
    d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 0, 0, 0
    tb.m.write(CMD, 4)
    tb.last = (0, 0)
    assert await tb.rd(CTRL) == 2
    assert await tb.rd(STATUS) == 0
    assert await tb.rd(LEVEL) == 0
    assert await tb.rd(RIS) == 1
    assert await tb.rd(RXDATA) == 0
    await tb.check_all()
    await tb.check_cfg()
    assert await tb.rd(MUTE) == 0x1234ABCD
    assert await tb.rd(WMARK) == 0x0302
    assert await tb.rd(IE) == 0x80
    assert await tb.rd(FMT) == mkfmt(mskz=1, sext=1)
    # the port stays OFF until re-enabled
    for _ in range(80):
        await tb.bit(stim.next_fs(0), 1)
    await tb.check_all()
    assert await tb.rd(STATUS) == 0
    for _ in range(4):
        await tb.wr(TXDATA, rng.getrandbits(32))
    await tb.wr(CTRL, 3)
    await stream(tb, rng, stim, 900, 0.03, 0.004, 0.2, 0.05)
    await shutdown(tb, rng, stim)


@cocotb.test()
async def test_srst_immediately_reenable(dut):
    """SRST followed at once by re-enable and data: checks hold release timing via the model."""
    rng = random.Random(92)
    tb = TB().setup(dut)
    await tb.init()
    stim = await to_run_ones(tb, rng, 1, mkfmt(mskz=0))
    for _ in range(50):
        await tb.bit(stim.next_fs(0), rng.getrandbits(1))
    await tb.wr(CMD, 4)
    tb.last = (0, 0)
    await Timer(1, "ns")
    assert tb.outs() == (0, 0)
    await tb.check_all()
    for _ in range(3):
        await tb.wr(TXDATA, rng.getrandbits(32))
    await tb.wr(SLOTEN, 0x0303)
    await tb.wr(CTRL, 1)
    for _ in range(10):
        await tb.bit_probe(stim.next_fs(0), rng.getrandbits(1), STATUS)
        await tb.check_all()
    await stream(tb, rng, stim, 600, 0.0, 0.0, 0.2, 0.1)
    await shutdown(tb, rng, stim)


@cocotb.test()
async def test_preset_midrun(dut):
    rng = random.Random(93)
    tb = TB().setup(dut)
    await tb.init()
    await tb.wr(IE, 0x80)
    await tb.wr(MUTE, 0x55AA55AA)
    stim = await to_run_ones(tb, rng, 1, mkfmt(mskz=1))
    n = 0
    while True:
        await tb.bit(stim.next_fs(0), 1)
        n += 1
        if tb.last == (1, 1) and n >= 20:
            break
        assert n < 120
    await tb.check_all()
    assert int(dut.IRQ.value) == 1
    d = dut
    await FallingEdge(d.PCLK)
    d.PRESETn.value = 0
    await Timer(1, "ns")
    assert tb.outs() == (0, 0)
    assert int(d.IRQ.value) == 0
    assert int(d.PREADY.value) == 1
    d.PSEL.value = 1
    for a, v in [(FMT, FMT_RST), (IE, 0), (RIS, 1), (LEVEL, 0), (MUTE, 0), (STATUS, 0), (CTRL, 0x2000)]:
        d.PADDR.value = a
        await Timer(1, "ns")
        assert int(d.PRDATA.value) == v, f"in reset {a:#x}"
    await RisingEdge(d.PCLK)
    await FallingEdge(d.PCLK)
    assert int(d.PRDATA.value) == 0x2000
    assert tb.outs() == (0, 0)
    d.PSEL.value = 0
    d.PRESETn.value = 1
    tb.m = Model().setup()
    tb.last = (0, 0)
    await tb.wr(CTRL, 0)
    await tb.check_all()
    await tb.check_cfg()
    await segment(tb, rng, FMT_RST, 0x1F, 0x0303, nbits=1000, prefill=4)


# --------------------------------------------------------------------------
# Latency / same-edge set-clear
# --------------------------------------------------------------------------
@cocotb.test()
async def test_w1c_set_wins(dut):
    rng = random.Random(5)
    tb = TB().setup(dut)
    await tb.init()
    await tb.wr(IE, 0x80)
    await tb.wr(CTRL, 1)
    stim = Stim().setup(tb, rng)
    stim.half = 16
    d = dut
    seen = []

    async def mid():
        await FallingEdge(d.PCLK)
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 1, 0, 1
        d.PADDR.value, d.PWDATA.value = RIS, 0x80
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        seen.append(int(d.IRQ.value))
        await RisingEdge(d.PCLK)
        await ReadOnly()
        seen.append(int(d.IRQ.value))
        await FallingEdge(d.PCLK)
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 0, 0, 0

    done = False
    for _ in range(300):
        fs = stim.next_fs(0)
        m = tb.m
        entry = (m.state == LOCK and m.p == 31 and fs == 0 and m.fs_prev == 1 and m.en_hist[0] == 1)
        if entry:
            await tb.bit(fs, 0, mid=mid)
            done = True
            break
        await tb.bit(fs, 0)
    assert done
    assert seen == [0, 1], f"IRQ around set/clear edge: {seen}"
    assert tb.m.events & 0x80
    await tb.check_all()
    assert (await tb.rd(RIS)) & 0x80
    await tb.wr(RIS, 0x80)
    await tb.check_all()
    assert not (await tb.rd(RIS)) & 0x80
    for _ in range(100):
        await tb.bit(stim.next_fs(0), 1)
    await tb.check_all()
    await shutdown(tb, rng, stim)


@cocotb.test()
async def test_probe_all(dut):
    rng = random.Random(11)
    tb = TB().setup(dut)
    await tb.init()
    await segment(tb, rng, FMT_RST, 0x1F, 0x0303, mute=0xA5A55A5A, nbits=450, p_skip=0.08,
                  p_op=0.15, p_probe=1.0, prefill=4, wmark=0x0102, ie=0x0FC)
    await segment(tb, rng, mkfmt(tdm=1, dly=0, nslot=3, slotw=3, dataw=3, mskz=1), 0x0F, 0x0F0F,
                  nbits=450, p_skip=0.08, p_op=0.2, p_probe=1.0, prefill=8, wmark=0x0104, ie=0x3FF)


# --------------------------------------------------------------------------
# Model-checked streams
# --------------------------------------------------------------------------
@cocotb.test()
async def test_i2s_default(dut):
    rng = random.Random(1001)
    tb = TB().setup(dut)
    await tb.init()
    # default register values, no reconfiguration at all
    for _ in range(4):
        await tb.wr(TXDATA, rng.getrandbits(32))
    await tb.wr(CTRL, 1)
    stim = Stim().setup(tb, rng)
    stim.half = 16
    await stream(tb, rng, stim, 1200, 0.0, 0.0, 0.2, 0.03)
    await shutdown(tb, rng, stim)
    await segment(tb, rng, FMT_RST, 0x1F, 0x0303, nbits=2200, prefill=2)


@cocotb.test()
async def test_i2s_no_service(dut):
    """Underrun and overrun recovery with no / little FIFO service."""
    rng = random.Random(1002)
    tb = TB().setup(dut)
    await tb.init()
    await segment(tb, rng, mkfmt(dataw=7, sext=1), 0x0F, 0x0303, mute=0xFFFFFF5A, nbits=700,
                  p_skip=0.0, p_jump=0.0, p_op=0.02, prefill=3, ie=0x0C)
    await segment(tb, rng, mkfmt(dataw=11, mskz=1), 0x17, 0x0303, nbits=900,
                  p_skip=0.03, p_op=0.06, prefill=8)
    await segment(tb, rng, mkfmt(tdm=1, nslot=3, slotw=7, dataw=7), 0x1F, 0x0F0F, nbits=900,
                  p_skip=0.02, p_op=0.05, prefill=8)


@cocotb.test()
async def test_i2s_variants(dut):
    await run_cfgs(dut, 2002, [
        dict(fmt=mkfmt(dataw=23, sext=1, mskz=1), frame=63, sloten=0x0101, nbits=1500, prefill=3),
        dict(fmt=mkfmt(dataw=31, nslot=7, slotw=3, fspol=1, fslvl=1, lsbf=1, dly=0), frame=31,
             sloten=0x0203, nbits=1300, prefill=5),
        dict(fmt=mkfmt(dataw=7, sext=1), frame=15, sloten=0x0302, nbits=1000),
        dict(fmt=mkfmt(dataw=4, mskz=1, sext=1), frame=3, sloten=0xFFFF, nbits=700, prefill=8),
        dict(fmt=mkfmt(dataw=15), frame=31, sloten=0xFCFC, nbits=400),
    ])


@cocotb.test()
async def test_tdm_a(dut):
    await run_cfgs(dut, 3003, [
        dict(fmt=mkfmt(tdm=1, dly=1, nslot=3, slotw=7, dataw=7), frame=31, sloten=0x0F0F,
             nbits=1800, prefill=8, p_op=0.3),
        dict(fmt=mkfmt(tdm=1, dly=0, fspol=1, fslvl=1, lsbf=1, mskz=1, nslot=2, slotw=4, dataw=3),
             frame=19, sloten=0x0705, nbits=1600, prefill=4),
        dict(fmt=mkfmt(tdm=1, dly=0, nslot=3, slotw=7, dataw=5, sext=1), frame=31, sloten=0x0B0D,
             nbits=1200, prefill=4, p_op=0.3),
    ])


@cocotb.test()
async def test_tdm_b(dut):
    await run_cfgs(dut, 4004, [
        dict(fmt=mkfmt(tdm=1, dly=1, sext=1, nslot=7, slotw=15, dataw=31), frame=99, sloten=0xFFFF,
             nbits=2000, prefill=8, p_op=0.3),
        dict(fmt=mkfmt(tdm=1, dly=0, nslot=7, slotw=0, dataw=9), frame=3, sloten=0xFFFF,
             nbits=900, prefill=8, p_op=0.3),
        dict(fmt=mkfmt(tdm=1, dly=1, lsbf=1, sext=1, nslot=1, slotw=31, dataw=31), frame=63,
             sloten=0x0303, nbits=1400, prefill=4),
    ])


@cocotb.test()
async def test_tdm_c(dut):
    await run_cfgs(dut, 5005, [
        dict(fmt=mkfmt(tdm=1, dly=1, fslvl=1, nslot=0, slotw=11, dataw=9, sext=1), frame=23,
             sloten=0x0101, nbits=1200, prefill=2),
        dict(fmt=mkfmt(tdm=1, dly=0, fspol=1, nslot=1, slotw=31, dataw=19, mskz=1), frame=39,
             sloten=0x0303, nbits=1300, prefill=2),
        dict(fmt=mkfmt(tdm=1, dly=1, fspol=1, fslvl=1, lsbf=1, sext=1, nslot=5, slotw=5, dataw=2),
             frame=29, sloten=0x2A15, nbits=1300, prefill=6),
        dict(fmt=mkfmt(tdm=1, dly=1, nslot=2, slotw=9, dataw=9), frame=7, sloten=0x0707,
             nbits=700, prefill=6),
    ])


@cocotb.test()
async def test_long_frames(dut):
    await run_cfgs(dut, 6006, [
        dict(fmt=mkfmt(dataw=31, sext=1), frame=255, sloten=0x0303, nbits=3600, prefill=6,
             p_op=0.05),
        dict(fmt=mkfmt(tdm=1, dly=0, fslvl=1, nslot=7, slotw=31, dataw=23, sext=1, mskz=1),
             frame=255, sloten=0xFFFF, nbits=3600, prefill=8, p_op=0.06),
    ])


@cocotb.test()
async def test_clean_streams(dut):
    """No frame-sync errors: steady data flow in several formats."""
    await run_cfgs(dut, 7007, [
        dict(fmt=mkfmt(tdm=1, dly=1, nslot=1, slotw=15, dataw=15), frame=31, sloten=0x0303,
             nbits=1000, p_skip=0.0, p_jump=0.0, prefill=4, p_op=0.2),
        dict(fmt=mkfmt(tdm=1, dly=0, lsbf=1, nslot=3, slotw=7, dataw=6, sext=1), frame=39,
             sloten=0x0F0F, nbits=1000, p_skip=0.0, p_jump=0.0, prefill=8, p_op=0.3),
        dict(fmt=mkfmt(dataw=19, sext=1), frame=47, sloten=0x0303, nbits=1000, p_skip=0.0,
             p_jump=0.0, prefill=4, p_op=0.15),
    ])


async def random_run(dut, seed, nseg):
    rng = random.Random(seed)
    tb = TB().setup(dut)
    await tb.init()
    for _ in range(nseg):
        c = rand_cfg(rng)
        await segment(tb, rng, **c)


@cocotb.test()
async def test_random_1(dut):
    await random_run(dut, 11111, 5)


@cocotb.test()
async def test_random_2(dut):
    await random_run(dut, 22222, 5)


@cocotb.test()
async def test_random_3(dut):
    await random_run(dut, 33333, 5)
