import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Event, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

CLK_NS = 10

A_CTRL = 0x00
A_CMD = 0x04
A_FMT = 0x08
A_FRAME = 0x0C
A_SLOTEN = 0x10
A_MUTE = 0x14
A_WMARK = 0x18
A_STATUS = 0x1C
A_LEVEL = 0x20
A_TXDATA = 0x24
A_RXDATA = 0x28
A_RIS = 0x2C
A_IE = 0x30
A_MIS = 0x34
A_ID = 0x38

FMT_MASK = 0x1F1F077F
ID_VAL = 0x49325331


async def setup(dut):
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
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def apb_read2(dut, addr):
    """Read returning (setup-phase value, access-phase value)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(2, "ns")
    v0 = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    v1 = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return v0, v1


async def raw_play(dut, fs, sd, times):
    """Drive bclk bits (no model). times (list) gets the sim time of each rising edge."""
    for k in range(len(fs)):
        await FallingEdge(dut.PCLK)
        dut.bclk_i.value = 0
        dut.fs_i.value = fs[k]
        dut.sd_i.value = sd[k]
        await FallingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.bclk_i.value = 1
        if times is not None:
            times.append(get_sim_time("ns"))
        await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.bclk_i.value = 0


def mkfmt(tdm, dly, fspol, fslvl, lsbf, sext, mskz, nslot, slotw, dataw):
    return (tdm | (dly << 1) | (fspol << 2) | (fslvl << 3) | (lsbf << 4) | (sext << 5)
            | (mskz << 6) | (nslot << 8) | (slotw << 16) | (dataw << 24))


# ---------------------------------------------------------------------------
# Reference model (bit-clock engine + settled PCLK view)
# ---------------------------------------------------------------------------
class Model:
    def init(self):
        self.en = 0
        self.fmt = 0x0F0F0102
        self.flen = 0x1F
        self.sloten = 0x0303
        self.mute = 0
        self.wmark = 0x0404
        self.ie = 0
        self.events = 0
        self.hold = 2
        self.txhold = 2
        self.rxhold = 2
        self.reset_core()
        self.reset_eng()
        self.reset_tx()
        self.reset_rx()

    def reset_core(self):
        self.en1 = 0
        self.en2 = 0
        self.req = 0
        self.q1 = 0
        self.q2 = 0
        self.ack = 0
        self.age = 100
        self.cfmt = 0x0F0F0102
        self.cflen = 0x1F
        self.cmute = 0
        self.txm = 0x03
        self.rxm = 0x03

    def reset_eng(self):
        self.st = 0
        self.fly = 0
        self.xfer = 0
        self.p = 0
        self.txw = 0
        self.rxw = 0
        self.uract = 0
        self.urslot = 0
        self.oract = 0
        self.orslot = 0
        self.fsprev = 0
        self.slot = 0
        self.j = 0
        self.out = (0, 0)

    def reset_tx(self):
        self.tx_mem = []
        self.tx_w = 0
        self.tx_r = 0
        self.t1 = 0
        self.t2 = 0

    def reset_rx(self):
        self.rx_words = []
        self.rx_w = 0
        self.rx_pop = 0
        self.r1 = 0
        self.r2 = 0

    def flush_tx(self):
        self.reset_tx()
        self.txhold = 2

    def flush_rx(self):
        self.reset_rx()
        self.rxhold = 2

    def srst(self):
        self.en = 0
        self.events = 0
        self.hold = 2
        self.reset_core()
        self.reset_eng()
        self.flush_tx()
        self.flush_rx()

    def pend(self):
        return 1 if self.req != self.ack else 0

    def status(self):
        return (self.st | (self.xfer << 2) | (self.fly << 3) | (self.uract << 4)
                | (self.urslot << 5) | (self.oract << 8) | (self.orslot << 9)
                | (self.pend() << 12))

    def level(self):
        return (self.tx_w - self.tx_r) | (len(self.rx_words) << 8)

    def ris(self):
        v = self.events
        if (self.tx_w - self.tx_r) <= (self.wmark & 0xF):
            v |= 1
        if len(self.rx_words) >= ((self.wmark >> 8) & 0xF):
            v |= 2
        return v

    def edge(self, fs, sd):
        held = self.hold > 0
        txh = self.txhold > 0
        rxh = self.rxhold > 0
        if held:
            self.hold -= 1
        if txh:
            self.txhold -= 1
        if rxh:
            self.rxhold -= 1
        if txh:
            tx_empty = True
        else:
            tx_empty = (self.t2 == self.tx_r)
            self.t2 = self.t1
            self.t1 = self.tx_w
        if rxh:
            rx_full = False
        else:
            rx_full = (self.rx_w - self.r2) >= 8
            self.r2 = self.r1
            self.r1 = self.rx_pop
        if held:
            return
        enb = self.en2
        self.en2 = self.en1
        self.en1 = self.en
        seen = (self.q2 != self.ack)
        qv = self.q2
        self.q2 = self.q1
        self.q1 = self.req
        self.age += 1

        st = self.st
        if st == 0:
            self.cfmt = self.fmt
            self.cflen = self.flen
            self.cmute = self.mute
            self.txm = self.sloten & 0xFF
            self.rxm = (self.sloten >> 8) & 0xFF

        f = self.cfmt
        tdm = f & 1
        L = max(self.cflen, 7) + 1
        if tdm:
            D = (f >> 1) & 1
            N = ((f >> 8) & 7) + 1
            W = ((f >> 16) & 31) + 1
            DW = min((f >> 24) & 31, (f >> 16) & 31) + 1
            actl = 0 if ((f >> 2) & 1) else 1
            pulse = not ((f >> 3) & 1)
            lsbf = (f >> 4) & 1
        else:
            D = 1
            N = 2
            W = 1
            DW = ((f >> 24) & 31) + 1
            actl = 0
            pulse = False
            lsbf = 0
        sext = (f >> 5) & 1
        mskz = (f >> 6) & 1

        act = (fs == actl)
        pact = (self.fsprev == actl)
        if pulse:
            ev = act
        else:
            ev = act and not pact
        wsr = (not tdm) and fs == 1 and self.fsprev == 0
        self.fsprev = fs

        p = self.p
        fe = (p == L - 1)
        if D:
            xp = fe
            rp = 0
        else:
            xp = (p == 0)
            rp = 1
        nst = st
        np_ = (p + 1) % L
        nfly = self.fly
        err = False
        evb = 0
        if st == 0:
            if enb:
                nst = 1
        elif st == 1:
            if not enb:
                nst = 0
            elif ev:
                nst = 2
                np_ = rp
        elif st == 2:
            if not enb:
                nst = 0
            elif ev and xp:
                nst = 3
                evb |= 0x80
            elif ev:
                np_ = rp
            elif xp:
                nst = 1
        else:
            nexp = ev and not xp
            early = nexp and not self.fly
            late = nexp and self.fly
            miss = xp and not ev
            if early:
                evb |= 0x10
            if late:
                evb |= 0x20
            if miss:
                evb |= 0x40
            err = early or late or (miss and self.fly)
            if (not enb) and fe:
                nst = 0
            elif early or late:
                nst = 2
                np_ = rp
            elif miss and self.fly:
                nst = 1
            if xp:
                nfly = 0 if ev else 1
        if nst != 3:
            nfly = 0

        apply = seen and (st != 3 or fe)
        old_rxm = self.rxm
        if apply:
            self.txm = self.sloten & 0xFF
            self.rxm = (self.sloten >> 8) & 0xFF
            self.uract = 0
            self.oract = 0
            self.ack = qv
            self.age = 0

        # receive
        if self.xfer:
            if tdm:
                s = p // W
                j = p % W
                exists = s < N
                last = (j == W - 1) or fe
            else:
                s = self.slot
                j = self.j
                exists = True
                last = fe or (s == 0 and wsr)
            if exists and ((old_rxm >> s) & 1):
                if j == 0:
                    self.rxw = 0
                if j < DW:
                    b = j if lsbf else (DW - 1 - j)
                    self.rxw = (self.rxw & ~(1 << b)) | (sd << b)
                if last and not err:
                    w = self.rxw & ((1 << DW) - 1)
                    if sext and DW < 32 and ((w >> (DW - 1)) & 1):
                        w |= (0xFFFFFFFF << DW) & 0xFFFFFFFF
                    if self.oract and s != self.orslot:
                        pass
                    elif rxh:
                        self.oract = 0
                    elif not rx_full:
                        self.rx_words.append(w)
                        self.rx_w += 1
                        self.oract = 0
                    else:
                        if not self.oract:
                            self.oract = 1
                            self.orslot = s
                            evb |= 0x08

        if nst == 3:
            nx = 1 if fe else self.xfer
        else:
            nx = 0

        out = (0, 0)
        if nx:
            if tdm:
                s2 = np_ // W
                j2 = np_ % W
                ex2 = s2 < N
                start = (j2 == 0)
            else:
                if fe:
                    s2 = 0
                    j2 = 0
                    start = True
                elif wsr:
                    s2 = 1
                    j2 = 0
                    start = True
                else:
                    s2 = self.slot
                    j2 = self.j + 1
                    start = False
                ex2 = True
                self.slot = s2
                self.j = j2
            if ex2 and ((self.txm >> s2) & 1):
                if start:
                    if self.uract and s2 != self.urslot:
                        self.txw = self.cmute
                    elif not tx_empty:
                        self.txw = self.tx_mem[self.tx_r]
                        self.tx_r += 1
                        self.uract = 0
                    else:
                        self.txw = self.cmute
                        if not self.uract:
                            self.uract = 1
                            self.urslot = s2
                            evb |= 0x04
                if j2 < DW:
                    b = j2 if lsbf else (DW - 1 - j2)
                    out = ((self.txw >> b) & 1, 1)
                else:
                    out = (0, 1)
            else:
                out = (0, mskz)

        if nst == 0:
            self.uract = 0
            self.oract = 0
        self.st = nst
        self.p = np_
        self.fly = nfly
        self.xfer = nx
        self.out = out
        self.events |= evb


def gen_vec(fmt, flen, lens, skip, h, rng):
    tdm = fmt & 1
    L = max(flen, 7) + 1
    if tdm:
        D = (fmt >> 1) & 1
        actl = 0 if ((fmt >> 2) & 1) else 1
    else:
        D = 1
        actl = 0
    lvl = (fmt >> 3) & 1
    H = h if h else L // 2
    fs = []
    sd = []
    for fi, Lf in enumerate(lens):
        for mm in range(Lf):
            g = fi + 1 if (D and mm == Lf - 1) else fi
            q = (mm + D) % Lf
            if tdm:
                if lvl:
                    a = q < 3
                else:
                    a = (q == 0)
            else:
                a = q < H
            if g in skip:
                a = False
            fs.append(actl if a else 1 - actl)
            sd.append(rng.getrandbits(1))
    return fs, sd


class Env:
    def init(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.init()
        self.rng = random.Random(seed)
        self.bits = 0

    async def wr(self, addr, data):
        m = self.m
        await apb_write(self.dut, addr, data)
        if addr == A_CTRL:
            m.en = data & 1
        elif addr == A_FMT:
            if not m.en:
                m.fmt = data & FMT_MASK
        elif addr == A_FRAME:
            if not m.en:
                m.flen = data & 0xFF
        elif addr == A_MUTE:
            if not m.en:
                m.mute = data & 0xFFFFFFFF
        elif addr == A_SLOTEN:
            if m.req == m.ack:
                m.sloten = data & 0xFFFF
                m.req += 1
        elif addr == A_WMARK:
            m.wmark = data & 0x0F0F
        elif addr == A_IE:
            m.ie = data & 0x3FF
        elif addr == A_RIS:
            m.events &= ~data
        elif addr == A_TXDATA:
            if m.tx_w - m.tx_r < 8:
                m.tx_mem.append(data & 0xFFFFFFFF)
                m.tx_w += 1
            else:
                m.events |= 0x200
        elif addr == A_CMD:
            if data & 4:
                m.srst()
            else:
                if data & 1:
                    m.flush_tx()
                if data & 2:
                    m.flush_rx()

    async def play(self, fs, sd):
        dut = self.dut
        m = self.m
        for k in range(len(fs)):
            await FallingEdge(dut.PCLK)
            dut.bclk_i.value = 0
            dut.fs_i.value = fs[k]
            dut.sd_i.value = sd[k]
            await FallingEdge(dut.PCLK)
            await FallingEdge(dut.PCLK)
            o = (int(dut.sd_o.value), int(dut.sd_oe.value))
            assert o == m.out, "bit %d: sd_o/sd_oe %s expected %s" % (self.bits, str(o), str(m.out))
            dut.bclk_i.value = 1
            m.edge(fs[k], sd[k])
            await FallingEdge(dut.PCLK)
            o2 = (int(dut.sd_o.value), int(dut.sd_oe.value))
            assert o2 == o, "bit %d: outputs changed at bclk rising edge" % self.bits
            self.bits += 1
        await FallingEdge(dut.PCLK)
        dut.bclk_i.value = 0

    async def check(self):
        dut = self.dut
        m = self.m
        await ClockCycles(dut.PCLK, 3)
        st = await apb_read(dut, A_STATUS)
        assert st == m.status(), "STATUS %s expected %s (bit %d)" % (hex(st), hex(m.status()), self.bits)
        lv = await apb_read(dut, A_LEVEL)
        assert lv == m.level(), "LEVEL %s expected %s (bit %d)" % (hex(lv), hex(m.level()), self.bits)
        ris = await apb_read(dut, A_RIS)
        assert ris == m.ris(), "RIS %s expected %s (bit %d)" % (hex(ris), hex(m.ris()), self.bits)
        mis = await apb_read(dut, A_MIS)
        assert mis == (m.ris() & m.ie), "MIS %s" % hex(mis)
        irq = int(dut.IRQ.value)
        assert irq == (1 if (m.ris() & m.ie) else 0), "IRQ %d" % irq

    async def drain(self, n):
        m = self.m
        for _ in range(n):
            v = await apb_read(self.dut, A_RXDATA)
            if m.rx_words:
                e = m.rx_words.pop(0)
                m.rx_pop += 1
                assert v == e, "RXDATA %s expected %s (bit %d)" % (hex(v), hex(e), self.bits)
            else:
                assert v == 0, "RXDATA empty read %s" % hex(v)

    async def ops(self):
        r = self.rng
        m = self.m
        k = r.choice([0, 0, 1, 1, 2, 2, 3, 4, 5, 9])
        for _ in range(k):
            await self.wr(A_TXDATA, r.getrandbits(32))
        if r.random() < 0.7:
            await self.check()
        if r.random() < 0.5:
            await self.drain(r.randint(0, len(m.rx_words) + 1))
        if r.random() < 0.08 and m.req == m.ack and m.age >= 8:
            await self.wr(A_SLOTEN, r.getrandbits(16) | r.getrandbits(16))
        if r.random() < 0.05:
            await self.wr(A_CMD, r.choice([1, 2, 3]))
        if r.random() < 0.3:
            await self.wr(A_RIS, r.getrandbits(10))

    async def walk(self, fs, sd, L):
        pos = 0
        n = len(fs)
        while pos < n:
            c = self.rng.randint(1, 2 * L)
            await self.play(fs[pos:pos + c], sd[pos:pos + c])
            pos += c
            await self.ops()

    async def phase(self, cfg, do_srst):
        fmt, flen, sloten, mute, wmark, ie, h = cfg
        dut = self.dut
        m = self.m
        r = self.rng
        await self.wr(A_FMT, fmt)
        await self.wr(A_FRAME, flen)
        await self.wr(A_MUTE, mute)
        await self.wr(A_WMARK, wmark)
        await self.wr(A_IE, ie)
        await self.wr(A_SLOTEN, sloten)
        L = max(flen, 7) + 1
        if fmt & 1:
            idle = 1 if ((fmt >> 2) & 1) else 0
        else:
            idle = 1
        await self.play([idle] * 10, [0] * 10)
        await self.check()
        for _ in range(r.randint(0, 4)):
            await self.wr(A_TXDATA, r.getrandbits(32))
        await self.wr(A_CTRL, 1)
        await self.play([idle] * 5, [1] * 5)
        await self.check()
        lens = [L] * 26
        lens[12] = L - 3
        lens[20] = L + 2
        fs, sd = gen_vec(fmt, flen, lens, {7, 16, 17}, h, r)
        await self.walk(fs, sd, L)
        await self.check()
        if do_srst:
            await self.wr(A_CMD, 4)
            assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0, "outputs not 0 after SRST"
            await self.check()
            v = await apb_read(dut, A_CTRL)
            assert v == 0, "CTRL after SRST %s" % hex(v)
            v = await apb_read(dut, A_FMT)
            assert v == m.fmt
            v = await apb_read(dut, A_FRAME)
            assert v == m.flen
            v = await apb_read(dut, A_MUTE)
            assert v == m.mute
            v = await apb_read(dut, A_SLOTEN)
            assert v == m.sloten
            await self.play([idle] * 3, [0] * 3)
            await self.check()
            await self.wr(A_CTRL, 1)
            fs, sd = gen_vec(fmt, flen, [L] * 8, set(), h, r)
            await self.walk(fs, sd, L)
            await self.check()
        await self.wr(A_CTRL, 0)
        fs, sd = gen_vec(fmt, flen, [L] * 2, set(), h, r)
        await self.play(fs + [idle] * 4, sd + [0] * 4)
        await self.check()
        await self.drain(len(m.rx_words) + 1)
        await self.wr(A_RIS, 0x3FC)
        await self.check()


async def scenario(dut, seed, cfgs):
    await setup(dut)
    env = Env()
    env.init(dut, seed)
    await env.play([0] * 4, [0] * 4)
    await env.wr(A_CTRL, 0)
    for ci in range(len(cfgs)):
        await env.phase(cfgs[ci], ci == len(cfgs) - 1)


# ---------------------------------------------------------------------------
# Directed tests
# ---------------------------------------------------------------------------
RESET_VALS = [
    (A_STATUS, 0), (A_RIS, 1), (A_MIS, 0), (A_CTRL, 0x2000), (A_CMD, 0),
    (A_FMT, 0x0F0F0102), (A_FRAME, 0x1F), (A_SLOTEN, 0x0303), (A_MUTE, 0),
    (A_WMARK, 0x0404), (A_LEVEL, 0), (A_TXDATA, 0), (A_RXDATA, 0), (A_IE, 0),
    (A_ID, ID_VAL),
]


@cocotb.test()
async def t01_reset_values(dut):
    await setup(dut)
    await Timer(1, "ns")
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0
    assert int(dut.PRDATA.value) == 0
    for addr, exp in RESET_VALS:
        v = await apb_read(dut, addr)
        assert v == exp, "reset value at %s: %s expected %s" % (hex(addr), hex(v), hex(exp))
        assert int(dut.PREADY.value) == 1
    await Timer(1, "ns")  # AUDIT FIX: let the PSEL=0 write apply before sampling PRDATA
    assert int(dut.PRDATA.value) == 0
    await ClockCycles(dut.PCLK, 10)
    # bit clock never toggled: default CLKTO = 32 has expired by now
    v = await apb_read(dut, A_STATUS)
    assert v == 0x2000, "STATUS %s" % hex(v)
    v = await apb_read(dut, A_RIS)
    assert v == 0x101, "RIS %s" % hex(v)
    v = await apb_read(dut, A_MIS)
    assert v == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0
    # detector off
    await apb_write(dut, A_CTRL, 0)
    await ClockCycles(dut.PCLK, 2)
    v = await apb_read(dut, A_STATUS)
    assert v == 0
    v = await apb_read(dut, A_RIS)
    assert v == 0x101
    await apb_write(dut, A_IE, 0x100)
    assert int(dut.IRQ.value) == 1
    v = await apb_read(dut, A_MIS)
    assert v == 0x100
    await apb_write(dut, A_RIS, 0x100)
    assert int(dut.IRQ.value) == 0
    v = await apb_read(dut, A_RIS)
    assert v == 1


@cocotb.test()
async def t02_registers(dut):
    await setup(dut)
    await apb_write(dut, A_CTRL, 0)
    for addr, mask in ((A_FMT, FMT_MASK), (A_FRAME, 0xFF), (A_MUTE, 0xFFFFFFFF),
                       (A_WMARK, 0x0F0F), (A_IE, 0x3FF)):
        for pat in (0xFFFFFFFF, 0, 0xA5A5A5A5, 0x5A5A5A5A, 0x12345678):
            await apb_write(dut, addr, pat)
            v = await apb_read(dut, addr)
            assert v == (pat & mask), "reg %s: %s expected %s" % (hex(addr), hex(v), hex(pat & mask))
    await apb_write(dut, A_IE, 0)
    # SLOTEN / PEND with stopped bit clock
    await apb_write(dut, A_SLOTEN, 0xFFFFA55A)
    v = await apb_read(dut, A_SLOTEN)
    assert v == 0xA55A
    v = await apb_read(dut, A_STATUS)
    assert v == 0x1000, "PEND expected, STATUS %s" % hex(v)
    await apb_write(dut, A_SLOTEN, 0x1234)
    v = await apb_read(dut, A_SLOTEN)
    assert v == 0xA55A, "SLOTEN write while PEND must be ignored"
    await ClockCycles(dut.PCLK, 20)
    v = await apb_read(dut, A_STATUS)
    assert v == 0x1000
    await raw_play(dut, [0] * 14, [0] * 14, None)
    await ClockCycles(dut.PCLK, 4)
    v = await apb_read(dut, A_STATUS)
    assert v == 0, "PEND should clear, STATUS %s" % hex(v)
    await apb_write(dut, A_SLOTEN, 0x1234)
    v = await apb_read(dut, A_SLOTEN)
    assert v == 0x1234
    await raw_play(dut, [0] * 14, [0] * 14, None)
    await ClockCycles(dut.PCLK, 4)
    v = await apb_read(dut, A_STATUS)
    assert v == 0
    # EN gating
    await apb_write(dut, A_FMT, 0x07070043)
    await apb_write(dut, A_FRAME, 0x40)
    await apb_write(dut, A_MUTE, 0x11112222)
    await apb_write(dut, A_CTRL, 1)
    v = await apb_read(dut, A_CTRL)
    assert v == 1
    await apb_write(dut, A_FMT, 0x1F1F077F)
    await apb_write(dut, A_FRAME, 0x99)
    await apb_write(dut, A_MUTE, 0x33334444)
    await apb_write(dut, A_WMARK, 0x0203)
    await apb_write(dut, A_IE, 0x2AA)
    assert (await apb_read(dut, A_FMT)) == 0x07070043
    assert (await apb_read(dut, A_FRAME)) == 0x40
    assert (await apb_read(dut, A_MUTE)) == 0x11112222
    assert (await apb_read(dut, A_WMARK)) == 0x0203
    assert (await apb_read(dut, A_IE)) == 0x2AA
    await apb_write(dut, A_IE, 0)
    await apb_write(dut, A_CTRL, 0)
    await apb_write(dut, A_FMT, 0x1F1F077F)
    await apb_write(dut, A_FRAME, 0x99)
    await apb_write(dut, A_MUTE, 0x33334444)
    assert (await apb_read(dut, A_FMT)) == 0x1F1F077F
    assert (await apb_read(dut, A_FRAME)) == 0x99
    assert (await apb_read(dut, A_MUTE)) == 0x33334444
    await raw_play(dut, [0] * 10, [0] * 10, None)
    await ClockCycles(dut.PCLK, 4)
    # address aliasing
    await apb_write(dut, 0xABCDE000 | (A_MUTE + 3), 0x0BADCAFE)
    assert (await apb_read(dut, A_MUTE)) == 0x0BADCAFE
    assert (await apb_read(dut, 0x50001000 + A_ID + 1)) == ID_VAL
    assert (await apb_read(dut, A_MUTE + 2)) == 0x0BADCAFE
    assert (await apb_read(dut, 0xFFFFF000 | A_FRAME)) == 0x99
    # setup / access phase read, PRDATA = 0 when PSEL = 0
    v0, v1 = await apb_read2(dut, A_ID)
    assert v0 == ID_VAL and v1 == ID_VAL
    v0, v1 = await apb_read2(dut, A_MUTE)
    assert v0 == 0x0BADCAFE and v1 == 0x0BADCAFE
    dut.PADDR.value = A_ID
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    # snapshot
    regs = (A_CTRL, A_CMD, A_FMT, A_FRAME, A_SLOTEN, A_MUTE, A_WMARK, A_STATUS, A_LEVEL,
            A_TXDATA, A_RIS, A_IE, A_MIS, A_ID)
    snap = []
    for a in regs:
        snap.append(await apb_read(dut, a))
    assert snap[0] == 0 and snap[1] == 0 and snap[7] == 0 and snap[8] == 0
    assert snap[9] == 0 and snap[10] == 1 and snap[12] == 0 and snap[13] == ID_VAL
    # unmapped reads / writes, read-only writes
    for a in (0x3C, 0x40, 0x100, 0x7FC, 0xFFC, 0x800 | A_FMT, 0x400 | A_MUTE, 0x040 | A_ID, 0x100 | A_ID):
        v = await apb_read(dut, a)
        assert v == 0, "unmapped %s reads %s" % (hex(a), hex(v))
    for a in (0x3C, 0x40 | A_MUTE, 0x800 | A_FMT, 0x100 | A_FRAME, 0x200 | A_WMARK, 0x400 | A_IE,
              0x080 | A_CTRL, 0x800 | A_SLOTEN, 0x100 | A_TXDATA, 0x200 | A_CMD,
              A_STATUS, A_LEVEL, A_RXDATA, A_MIS, A_ID):
        await apb_write(dut, a, 0xFFFFFFFF)
    # setup-only write, and PENABLE without PSEL
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = A_MUTE
    dut.PWDATA.value = 0xDEAD
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PWDATA.value = 0xBEEF
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    # reads do not modify (read of TXDATA / CMD etc.)
    for i in range(len(regs)):
        v = await apb_read(dut, regs[i])
        assert v == snap[i], "reg %s changed: %s expected %s" % (hex(regs[i]), hex(v), hex(snap[i]))
    # TXDATA / CMD read 0 even after writes
    await apb_write(dut, A_TXDATA, 0xFFFFFFFF)
    assert (await apb_read(dut, A_TXDATA)) == 0
    assert (await apb_read(dut, A_LEVEL)) == 1
    assert (await apb_read(dut, A_RXDATA)) == 0
    assert (await apb_read(dut, A_LEVEL)) == 1
    await apb_write(dut, A_CMD, 0x3)
    assert (await apb_read(dut, A_CMD)) == 0
    assert (await apb_read(dut, A_LEVEL)) == 0
    # CTRL bits
    for pat in (0xFFFFFFFF, 0x0000A502, 0x00005A00):
        await apb_write(dut, A_CTRL, pat)
        v = await apb_read(dut, A_CTRL)
        assert v == (pat & 0xFF03), "CTRL %s" % hex(v)
    await apb_write(dut, A_CTRL, 0)
    await apb_write(dut, A_MUTE, 0xCAFEF00D)
    await apb_write(dut, A_IE, 0x1)
    assert int(dut.IRQ.value) == 1
    # asynchronous reset
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PADDR.value = A_MUTE
    await Timer(2, "ns")
    assert int(dut.PRDATA.value) == 0xCAFEF00D
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0, "MUTE not reset asynchronously"
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 0
    dut.PRESETn.value = 1
    for addr, exp in RESET_VALS:
        v = await apb_read(dut, addr)
        assert v == exp, "after reset %s: %s expected %s" % (hex(addr), hex(v), hex(exp))


@cocotb.test()
async def t03_txfifo_irq(dut):
    await setup(dut)
    await apb_write(dut, A_CTRL, 0)
    assert (await apb_read(dut, A_RIS)) == 1
    await apb_write(dut, A_WMARK, 0x0004)
    assert (await apb_read(dut, A_RIS)) == 3
    await apb_write(dut, A_WMARK, 0x0904)
    assert (await apb_read(dut, A_RIS)) == 1
    await apb_write(dut, A_WMARK, 0x0804)
    assert (await apb_read(dut, A_RIS)) == 1
    await apb_write(dut, A_WMARK, 0x0104)
    assert (await apb_read(dut, A_RIS)) == 1
    await apb_write(dut, A_WMARK, 0x0404)
    for i in range(1, 9):
        await apb_write(dut, A_TXDATA, 0x1000 + i)
        v = await apb_read(dut, A_LEVEL)
        assert v == i, "TXLVL %s expected %d" % (hex(v), i)
        v = await apb_read(dut, A_RIS)
        assert v == (1 if i <= 4 else 0), "RIS %s at level %d" % (hex(v), i)
    await apb_write(dut, A_WMARK, 0x0408)
    assert (await apb_read(dut, A_RIS)) == 1
    await apb_write(dut, A_WMARK, 0x040F)
    assert (await apb_read(dut, A_RIS)) == 1
    await apb_write(dut, A_WMARK, 0x0407)
    assert (await apb_read(dut, A_RIS)) == 0
    await apb_write(dut, A_WMARK, 0x0404)
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, A_TXDATA, 99)
    assert (await apb_read(dut, A_RIS)) == 0x200
    assert (await apb_read(dut, A_LEVEL)) == 8
    await apb_write(dut, A_TXDATA, 100)
    assert (await apb_read(dut, A_RIS)) == 0x200
    assert (await apb_read(dut, A_LEVEL)) == 8
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, A_IE, 0x200)
    assert (await apb_read(dut, A_MIS)) == 0x200
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_IE, 0x001)
    assert (await apb_read(dut, A_MIS)) == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, A_IE, 0x3FF)
    assert (await apb_read(dut, A_MIS)) == 0x200
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_RIS, 0x1FF)
    assert (await apb_read(dut, A_RIS)) == 0x200
    await apb_write(dut, A_MIS, 0x3FF)
    await apb_write(dut, A_IE, 0x3FF)
    assert (await apb_read(dut, A_RIS)) == 0x200
    await apb_write(dut, A_RIS, 0x200)
    assert (await apb_read(dut, A_RIS)) == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, A_CMD, 0)
    assert (await apb_read(dut, A_LEVEL)) == 8
    await apb_write(dut, A_CMD, 2)
    assert (await apb_read(dut, A_LEVEL)) == 8
    await apb_write(dut, A_CMD, 1)
    assert (await apb_read(dut, A_LEVEL)) == 0
    assert (await apb_read(dut, A_RIS)) == 1
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_RIS, 0x3FF)
    assert (await apb_read(dut, A_RIS)) == 1
    await apb_write(dut, A_IE, 0x2)
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, A_WMARK, 0x0004)
    assert (await apb_read(dut, A_RIS)) == 3
    assert (await apb_read(dut, A_MIS)) == 2
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_WMARK, 0x0502)
    await apb_write(dut, A_IE, 0x155)
    # words written after a flush are kept
    await apb_write(dut, A_TXDATA, 1)
    await apb_write(dut, A_TXDATA, 2)
    await apb_write(dut, A_TXDATA, 3)
    assert (await apb_read(dut, A_LEVEL)) == 3
    assert (await apb_read(dut, A_RIS)) == 0
    for i in range(6):
        await apb_write(dut, A_TXDATA, i)
    assert (await apb_read(dut, A_LEVEL)) == 8
    assert (await apb_read(dut, A_RIS)) == 0x200
    # soft reset
    await apb_write(dut, A_FMT, 0x07070043)
    await apb_write(dut, A_FRAME, 0x55)
    await apb_write(dut, A_MUTE, 0x77)
    await apb_write(dut, A_SLOTEN, 0x1234)
    assert (await apb_read(dut, A_STATUS)) == 0x1000
    await apb_write(dut, A_CTRL, 0x0003)
    assert (await apb_read(dut, A_CTRL)) == 3
    await apb_write(dut, A_CMD, 4)
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0
    assert (await apb_read(dut, A_LEVEL)) == 0
    assert (await apb_read(dut, A_RIS)) == 1
    assert (await apb_read(dut, A_STATUS)) == 0
    assert (await apb_read(dut, A_CTRL)) == 2
    assert (await apb_read(dut, A_FMT)) == 0x07070043
    assert (await apb_read(dut, A_FRAME)) == 0x55
    assert (await apb_read(dut, A_MUTE)) == 0x77
    assert (await apb_read(dut, A_SLOTEN)) == 0x1234
    assert (await apb_read(dut, A_WMARK)) == 0x0502
    assert (await apb_read(dut, A_IE)) == 0x155
    assert (await apb_read(dut, A_MIS)) == 1
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_SLOTEN, 0x4321)
    assert (await apb_read(dut, A_SLOTEN)) == 0x4321
    assert (await apb_read(dut, A_STATUS)) == 0x1000
    await apb_write(dut, A_FMT, 0x0F0F0102)
    assert (await apb_read(dut, A_FMT)) == 0x0F0F0102


@cocotb.test()
async def t04_clock_loss_timing(dut):
    await setup(dut)
    await apb_write(dut, A_CTRL, 0x0500)
    await apb_write(dut, A_IE, 0x100)
    await ClockCycles(dut.PCLK, 14)
    assert int(dut.IRQ.value) == 1
    assert (await apb_read(dut, A_STATUS)) == 0x2000
    assert (await apb_read(dut, A_RIS)) == 0x101
    assert (await apb_read(dut, A_CTRL)) == 0x0500
    level = 0
    for rnd in range(2):
        if rnd == 1:
            await apb_write(dut, A_RIS, 0x100)
            assert int(dut.IRQ.value) == 0
            assert (await apb_read(dut, A_RIS)) == 1
            assert (await apb_read(dut, A_STATUS)) == 0x2000
            assert int(dut.IRQ.value) == 0
        await FallingEdge(dut.PCLK)
        level = 1 - level
        dut.bclk_i.value = level
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = A_STATUS
        for n in range(1, 15):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            v = int(dut.PRDATA.value)
            if n <= 2 or n >= 9:
                e = 0x2000
            else:
                e = 0
            assert v == e, "round %d edge %d: STATUS %s expected %s" % (rnd, n, hex(v), hex(e))
            if rnd == 1:
                irq = int(dut.IRQ.value)
                assert irq == (1 if n >= 9 else 0), "round %d edge %d: IRQ %d" % (rnd, n, irq)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
    assert (await apb_read(dut, A_RIS)) == 0x101
    # detector off
    await apb_write(dut, A_CTRL, 0)
    await ClockCycles(dut.PCLK, 2)
    assert (await apb_read(dut, A_STATUS)) == 0
    assert (await apb_read(dut, A_RIS)) == 0x101
    await apb_write(dut, A_RIS, 0x100)
    await ClockCycles(dut.PCLK, 20)
    assert (await apb_read(dut, A_RIS)) == 1
    assert (await apb_read(dut, A_STATUS)) == 0
    await apb_write(dut, A_CTRL, 0x0300)
    await ClockCycles(dut.PCLK, 12)
    assert (await apb_read(dut, A_STATUS)) == 0x2000
    assert (await apb_read(dut, A_RIS)) == 0x101
    assert int(dut.IRQ.value) == 1
    # toggling bit clock keeps CLKLOST clear
    await apb_write(dut, A_RIS, 0x100)
    await raw_play(dut, [0] * 3, [0] * 3, None)
    lost = 0
    irq = 0
    dut.PSEL.value = 1
    dut.PADDR.value = A_STATUS
    for k in range(10):
        await FallingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.bclk_i.value = 1
        await ReadOnly()
        lost |= (int(dut.PRDATA.value) >> 13) & 1
        irq |= int(dut.IRQ.value)
        await FallingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.bclk_i.value = 0
        await ReadOnly()
        lost |= (int(dut.PRDATA.value) >> 13) & 1
        irq |= int(dut.IRQ.value)
    assert lost == 0 and irq == 0, "CLKLOST while bit clock toggles"
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0


async def watch_irq(dut, rec):
    await RisingEdge(dut.IRQ)
    rec.append(get_sim_time("ns"))


async def watch_state(dut, rec):
    while True:
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        v = int(dut.PRDATA.value) & 3
        if v not in rec:
            rec[v] = get_sim_time("ns")


@cocotb.test()
async def t05_cdc_latency(dut):
    await setup(dut)
    await raw_play(dut, [0] * 4, [0] * 4, None)
    await apb_write(dut, A_CTRL, 0)
    await apb_write(dut, A_FMT, 0x07070003)
    await apb_write(dut, A_FRAME, 7)
    await apb_write(dut, A_SLOTEN, 0)
    await apb_write(dut, A_IE, 0x80)
    await apb_write(dut, A_CTRL, 1)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = A_STATUS
    irq_t = []
    st_t = {}
    cocotb.start_soon(watch_irq(dut, irq_t))
    cocotb.start_soon(watch_state(dut, st_t))
    fs = [0] * 6 + [0, 0, 0, 0, 0, 0, 0, 1] * 2 + [0] * 3
    times = []
    await raw_play(dut, fs, [0] * len(fs), times)
    await ClockCycles(dut.PCLK, 6)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert 1 in st_t and 2 in st_t and 3 in st_t, "states not reached: %s" % str(st_t)
    assert abs(st_t[1] - (times[2] + 1.5 * CLK_NS)) < 0.01, "HUNT seen at %s, edge %s" % (str(st_t[1]), str(times[2]))
    assert abs(st_t[2] - (times[13] + 1.5 * CLK_NS)) < 0.01, "LOCK seen at %s, edge %s" % (str(st_t[2]), str(times[13]))
    assert abs(st_t[3] - (times[21] + 1.5 * CLK_NS)) < 0.01, "RUN seen at %s, edge %s" % (str(st_t[3]), str(times[21]))
    assert len(irq_t) == 1, "FSACQ interrupt missing"
    assert abs(irq_t[0] - (times[21] + 2.5 * CLK_NS)) < 0.01, "IRQ at %s, edge %s" % (str(irq_t[0]), str(times[21]))
    assert (await apb_read(dut, A_STATUS)) == 0x7
    assert (await apb_read(dut, A_RIS)) == 0x81
    assert (await apb_read(dut, A_MIS)) == 0x80
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0


class Bg:
    def init(self, dut):
        self.dut = dut
        self.stop = False
        self.cnt = 0
        self.done = None

    def go(self):
        self.stop = False
        self.done = Event()
        cocotb.start_soon(self.run())

    async def run(self):
        dut = self.dut
        while not self.stop:
            await FallingEdge(dut.PCLK)
            dut.bclk_i.value = 0
            dut.fs_i.value = 1 if (self.cnt % 8) == 7 else 0
            await FallingEdge(dut.PCLK)
            await FallingEdge(dut.PCLK)
            dut.bclk_i.value = 1
            await FallingEdge(dut.PCLK)
            self.cnt += 1
        await FallingEdge(dut.PCLK)
        dut.bclk_i.value = 0
        self.done.set()

    async def halt(self):
        self.stop = True
        await self.done.wait()


@cocotb.test()
async def t06_lossrst(dut):
    await setup(dut)
    await apb_write(dut, A_CTRL, 0)
    await apb_write(dut, A_FMT, 0x07070043)
    await apb_write(dut, A_FRAME, 7)
    await apb_write(dut, A_MUTE, 0xA5)
    await apb_write(dut, A_SLOTEN, 0x0001)
    await apb_write(dut, A_IE, 0x100)
    bg = Bg()
    bg.init(dut)
    bg.go()
    await ClockCycles(dut.PCLK, 10)
    await apb_write(dut, A_CTRL, 0x0603)
    await ClockCycles(dut.PCLK, 400)
    v = await apb_read(dut, A_STATUS)
    assert v == 0x17, "STATUS %s" % hex(v)
    assert int(dut.IRQ.value) == 0
    await bg.halt()
    assert int(dut.sd_oe.value) == 1
    for n in range(1, 17):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        irq = int(dut.IRQ.value)
        oe = int(dut.sd_oe.value)
        assert irq == (1 if n >= 10 else 0), "edge %d: IRQ %d" % (n, irq)
        assert oe == (1 if n <= 10 else 0), "edge %d: sd_oe %d" % (n, oe)
        if n >= 11:
            assert int(dut.sd_o.value) == 0
    await FallingEdge(dut.PCLK)
    v = await apb_read(dut, A_STATUS)
    assert v == 0x2000, "STATUS %s" % hex(v)
    assert (await apb_read(dut, A_CTRL)) == 0x0603
    v = await apb_read(dut, A_RIS)
    assert v == 0x185, "RIS %s" % hex(v)
    await apb_write(dut, A_RIS, 0x3FC)
    assert (await apb_read(dut, A_RIS)) == 1
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0
    # restart: port re-acquires by itself (EN unchanged)
    bg.go()
    await ClockCycles(dut.PCLK, 400)
    v = await apb_read(dut, A_STATUS)
    assert v == 0x17, "STATUS %s" % hex(v)
    v = await apb_read(dut, A_RIS)
    assert v == 0x85, "RIS %s" % hex(v)
    assert int(dut.IRQ.value) == 0
    # LOSSRST = 0: state frozen while clock is lost
    await apb_write(dut, A_CTRL, 0x0601)
    await ClockCycles(dut.PCLK, 8)
    await bg.halt()
    await ClockCycles(dut.PCLK, 30)
    v = await apb_read(dut, A_STATUS)
    assert v == 0x2017, "STATUS %s" % hex(v)
    assert int(dut.sd_oe.value) == 1
    assert int(dut.IRQ.value) == 1
    v = await apb_read(dut, A_RIS)
    assert v == 0x185, "RIS %s" % hex(v)
    # setting LOSSRST while lost starts the hold
    await apb_write(dut, A_CTRL, 0x0603)
    await ClockCycles(dut.PCLK, 6)
    assert int(dut.sd_oe.value) == 0 and int(dut.sd_o.value) == 0
    v = await apb_read(dut, A_STATUS)
    assert v == 0x2000, "STATUS %s" % hex(v)
    assert (await apb_read(dut, A_CTRL)) == 0x0603
    # clearing LOSSRST and restarting
    await apb_write(dut, A_RIS, 0x3FC)
    bg.go()
    await ClockCycles(dut.PCLK, 400)
    v = await apb_read(dut, A_STATUS)
    assert v == 0x17, "STATUS %s" % hex(v)
    await bg.halt()


# ---------------------------------------------------------------------------
# Model-based scenarios
# ---------------------------------------------------------------------------
@cocotb.test()
async def t10_i2s_default_then_tdm(dut):
    cfgs = [
        (0x0F0F0102, 31, 0x0303, 0x1234ABCD, 0x0404, 0x3FF, 0),
        (mkfmt(1, 1, 0, 0, 0, 0, 0, 3, 7, 7), 31, 0x0B0D, 0xA5, 0x0302, 0x0FC, 0),
    ]
    await scenario(dut, 101, cfgs)


@cocotb.test()
async def t11_i2s24_then_tdm_d0_lsb(dut):
    cfgs = [
        (mkfmt(0, 0, 1, 1, 1, 1, 1, 5, 3, 23), 63, 0xFFFD, 0x00FFAA55, 0x0206, 0x00C, 20),
        (mkfmt(1, 0, 1, 0, 1, 1, 1, 2, 11, 9), 39, 0x0705, 0x2B3, 0x0601, 0x3FF, 0),
    ]
    await scenario(dut, 202, cfgs)


@cocotb.test()
async def t12_tdm_level_cut_then_w1(dut):
    cfgs = [
        (mkfmt(1, 1, 0, 1, 0, 1, 0, 7, 15, 31), 99, 0xFFFF, 0xDEADBEEF, 0x0404, 0x300, 0),
        (mkfmt(1, 1, 0, 0, 0, 0, 1, 7, 0, 31), 3, 0x5AE7, 0x1, 0x0803, 0x003, 0),
    ]
    await scenario(dut, 303, cfgs)


@cocotb.test()
async def t13_tdm_w32_then_single_slot(dut):
    cfgs = [
        (mkfmt(1, 0, 1, 1, 0, 1, 0, 1, 31, 31), 63, 0x0303, 0x80000001, 0x0105, 0x3FF, 0),
        (mkfmt(1, 1, 0, 0, 1, 1, 0, 0, 4, 2), 7, 0x0101, 0x5, 0x0404, 0x0F0, 0),
    ]
    await scenario(dut, 404, cfgs)


@cocotb.test()
async def t14_i2s32_right_then_tdm_cut(dut):
    cfgs = [
        (mkfmt(0, 1, 0, 0, 0, 0, 0, 1, 15, 31), 31, 0x0202, 0x0F0F1234, 0x0404, 0x3FE, 0),
        (mkfmt(1, 0, 0, 0, 0, 0, 0, 4, 6, 20), 29, 0x1F1F, 0x55, 0x0207, 0x3FF, 0),
    ]
    await scenario(dut, 505, cfgs)


@cocotb.test()
async def t15_tdm_misc(dut):
    cfgs = [
        (mkfmt(1, 1, 1, 1, 1, 0, 1, 2, 9, 5), 44, 0x0506, 0x2D, 0x0404, 0x3FF, 0),
        (mkfmt(0, 1, 0, 0, 0, 1, 0, 0, 0, 7), 23, 0x0103, 0xC3, 0x0303, 0x0FF, 9),
    ]
    await scenario(dut, 606, cfgs)
