import random
from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
OFF, HUNT, LOCK, RUN = 0, 1, 2, 3
M32 = 0xFFFFFFFF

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

ROT = [A_RIS, A_LEVEL, A_RXDATA, A_MIS]


class Cfg:
    pass


def decode(fmt, flen):
    c = Cfg()
    c.tdm = fmt & 1
    c.D = ((fmt >> 1) & 1) if c.tdm else 1
    c.active = (0 if ((fmt >> 2) & 1) else 1) if c.tdm else 0
    c.level = ((fmt >> 3) & 1) if c.tdm else 1
    c.lsbf = ((fmt >> 4) & 1) if c.tdm else 0
    c.sext = (fmt >> 5) & 1
    c.mskz = (fmt >> 6) & 1
    c.N = (((fmt >> 8) & 7) + 1) if c.tdm else 2
    slotw = (fmt >> 16) & 31
    dataw = (fmt >> 24) & 31
    c.W = slotw + 1
    c.DW = (min(dataw, slotw) + 1) if c.tdm else (dataw + 1)
    c.L = max(flen & 0xFF, 7) + 1
    return c


def mkfmt(tdm=1, dly=1, fspol=0, fslvl=0, lsbf=0, sext=0, mskz=0, nslot=1, slotw=15, dataw=15):
    return (tdm | (dly << 1) | (fspol << 2) | (fslvl << 3) | (lsbf << 4) | (sext << 5)
            | (mskz << 6) | (nslot << 8) | (slotw << 16) | (dataw << 24))


def sync_step(q, cur):
    out = q[1]
    q[1] = q[0]
    q[0] = cur
    return out


class Model:
    def reset_all(self):
        self.ctrl = 0x2000
        self.fmt = 0x0F0F0102
        self.frame = 0x1F
        self.sloten = 0x0303
        self.mute = 0
        self.wmark = 0x404
        self.ie = 0
        self.sticky = 0
        self.clklost = 0
        self.txq = deque()
        self.rxq = deque()
        self.core_reset()

    def core_reset(self):
        self.en_sync = [0, 0]
        self.req_sync = [0, 0]
        self.sl_req = 0
        self.sl_applied = 0
        self.cfmt = 0x0F0F0102
        self.cflen = 0x1F
        self.cmute = 0
        self.atx = 3
        self.arx = 3
        self.flush_tx()
        self.flush_rx()
        self.engine_reset()

    def engine_reset(self):
        self.st = OFF
        self.fly = 0
        self.xfer = 0
        self.p = 0
        self.txw = 0
        self.rxw = 0
        self.uract = 0
        self.urslot = 0
        self.oract = 0
        self.orslot = 0
        self.fs_prev = 0
        self.exp_out = (0, 0)
        self.cslot = None
        self.cj = 0

    def flush_tx(self):
        self.txq.clear()
        self.tx_wr = 0
        self.tx_rd = 0
        self.txhold = 2
        self.tx_sync = [0, 0]

    def flush_rx(self):
        self.rxq.clear()
        self.rx_wr = 0
        self.rx_pops = 0
        self.rxhold = 2
        self.rx_sync = [0, 0]

    def srst(self):
        self.ctrl &= 0xFF02
        self.sticky = 0
        self.core_reset()

    def status(self):
        pend = 1 if self.sl_req != self.sl_applied else 0
        return (self.st | (self.xfer << 2) | (self.fly << 3) | (self.uract << 4)
                | (self.urslot << 5) | (self.oract << 8) | (self.orslot << 9)
                | (pend << 12) | (self.clklost << 13))

    def ris(self):
        txwm = self.wmark & 0xF
        rxwm = (self.wmark >> 8) & 0xF
        v = self.sticky
        if len(self.txq) <= txwm:
            v |= 1
        if len(self.rxq) >= rxwm:
            v |= 2
        return v

    def peekval(self, addr):
        a = addr & 0xFFC
        if a == A_CTRL:
            return self.ctrl
        if a == A_FMT:
            return self.fmt
        if a == A_FRAME:
            return self.frame
        if a == A_SLOTEN:
            return self.sloten
        if a == A_MUTE:
            return self.mute
        if a == A_WMARK:
            return self.wmark
        if a == A_STATUS:
            return self.status()
        if a == A_LEVEL:
            return len(self.txq) | (len(self.rxq) << 8)
        if a == A_RXDATA:
            return self.rxq[0] if len(self.rxq) else 0
        if a == A_RIS:
            return self.ris()
        if a == A_IE:
            return self.ie
        if a == A_MIS:
            return self.ris() & self.ie
        if a == A_ID:
            return 0x49325331
        return 0

    def read(self, addr):
        v = self.peekval(addr)
        if (addr & 0xFFC) == A_RXDATA and len(self.rxq):
            self.rxq.popleft()
            self.rx_pops += 1
        return v

    def write(self, addr, data):
        a = addr & 0xFFC
        data &= M32
        en = self.ctrl & 1
        if a == A_CTRL:
            self.ctrl = data & 0xFF03
        elif a == A_CMD:
            if data & 4:
                self.srst()
            else:
                if data & 1:
                    self.flush_tx()
                if data & 2:
                    self.flush_rx()
        elif a == A_FMT:
            if not en:
                self.fmt = data & 0x1F1F077F
        elif a == A_FRAME:
            if not en:
                self.frame = data & 0xFF
        elif a == A_SLOTEN:
            if self.sl_req == self.sl_applied:
                self.sloten = data & 0xFFFF
                self.sl_req += 1
        elif a == A_MUTE:
            if not en:
                self.mute = data
        elif a == A_WMARK:
            self.wmark = data & 0xF0F
        elif a == A_TXDATA:
            if len(self.txq) < 8:
                self.txq.append(data)
                self.tx_wr += 1
            else:
                self.sticky |= 0x200
        elif a == A_RIS:
            self.sticky &= ~(data & 0x3FC)
        elif a == A_IE:
            self.ie = data & 0x3FF

    def step(self, fs, sdi):
        enb = sync_step(self.en_sync, self.ctrl & 1)
        req_seen = sync_step(self.req_sync, self.sl_req)
        if self.txhold > 0:
            self.txhold -= 1
            self.tx_sync = [0, 0]
            tx_seen = 0
        else:
            tx_seen = sync_step(self.tx_sync, self.tx_wr)
        if self.rxhold > 0:
            self.rxhold -= 1
            self.rx_sync = [0, 0]
            rx_seen = 0
            rx_held = True
        else:
            rx_seen = sync_step(self.rx_sync, self.rx_pops)
            rx_held = False

        st = self.st
        if st == OFF:
            self.cfmt = self.fmt
            self.cflen = self.frame
            self.cmute = self.mute
            self.atx = self.sloten & 0xFF
            self.arx = (self.sloten >> 8) & 0xFF
        c = decode(self.cfmt, self.cflen)
        L = c.L
        is_act = (fs == c.active)
        prev_act = (self.fs_prev == c.active)
        event = is_act and ((not c.level) or (not prev_act))
        ws_rise = (not c.tdm) and fs == 1 and self.fs_prev == 0
        self.fs_prev = fs
        p = self.p
        frame_end = (p == L - 1)
        expected = frame_end if c.D else (p == 0)

        old_arx = self.arx
        if req_seen != self.sl_applied and (st != RUN or frame_end):
            self.atx = self.sloten & 0xFF
            self.arx = (self.sloten >> 8) & 0xFF
            self.uract = 0
            self.oract = 0
            self.sl_applied = req_seen

        ev = 0
        realign = False
        nst = st
        early = False
        late = False
        miss = False
        fly_before = self.fly
        if st == OFF:
            if enb:
                nst = HUNT
        elif st == HUNT:
            if not enb:
                nst = OFF
            elif event:
                nst = LOCK
                realign = True
        elif st == LOCK:
            if not enb:
                nst = OFF
            elif event:
                if expected:
                    nst = RUN
                    ev |= 0x80
                else:
                    realign = True
            elif expected:
                nst = HUNT
        else:
            if event and not expected:
                if self.fly:
                    late = True
                    ev |= 0x20
                else:
                    early = True
                    ev |= 0x10
            if expected and not event:
                miss = True
                ev |= 0x40
            if (not enb) and frame_end:
                nst = OFF
            elif early or late:
                nst = LOCK
                realign = True
            elif miss and self.fly:
                nst = HUNT
            if expected:
                self.fly = 0 if event else 1
        if nst != RUN:
            self.fly = 0

        if realign:
            np_ = 0 if c.D else 1
        else:
            np_ = (p + 1) % L

        # receive
        if self.xfer and self.cslot is not None and ((old_arx >> self.cslot) & 1):
            j = self.cj
            if j == 0:
                self.rxw = 0
            if j < c.DW:
                bp = j if c.lsbf else (c.DW - 1 - j)
                self.rxw = (self.rxw & ~(1 << bp)) | ((sdi & 1) << bp)
            if c.tdm:
                last = (j == c.W - 1) or frame_end
            else:
                last = frame_end or (self.cslot == 0 and ws_rise)
            if last and not (early or late or (miss and fly_before)):
                w = self.rxw & M32
                if c.sext and c.DW < 32 and ((w >> (c.DW - 1)) & 1):
                    w |= (M32 << c.DW) & M32
                s = self.cslot
                if self.oract and s != self.orslot:
                    pass
                elif rx_held or (self.rx_wr - rx_seen) < 8:
                    if not rx_held:
                        self.rxq.append(w)
                        self.rx_wr += 1
                    self.oract = 0
                else:
                    if not self.oract:
                        self.oract = 1
                        self.orslot = s
                        ev |= 0x08

        # xfer
        if nst == RUN:
            nxfer = 1 if frame_end else self.xfer
        else:
            nxfer = 0

        # transmit decision for next bit
        if nxfer:
            if c.tdm:
                s = np_ // c.W
                if s < c.N:
                    ns = s
                    nj = np_ % c.W
                else:
                    ns = None
                    nj = 0
            else:
                if frame_end:
                    ns = 0
                    nj = 0
                elif ws_rise and self.cslot == 0:
                    ns = 1
                    nj = 0
                else:
                    ns = self.cslot
                    nj = self.cj + 1
            txen = (ns is not None) and ((self.atx >> ns) & 1)
            if txen and nj == 0:
                if self.uract and ns != self.urslot:
                    self.txw = self.cmute
                elif tx_seen != self.tx_rd:
                    self.txw = self.txq.popleft()
                    self.tx_rd += 1
                    self.uract = 0
                else:
                    self.txw = self.cmute
                    if not self.uract:
                        self.uract = 1
                        self.urslot = ns
                        ev |= 0x04
            if txen:
                if nj < c.DW:
                    bp = nj if c.lsbf else (c.DW - 1 - nj)
                    out = (1, (self.txw >> bp) & 1)
                else:
                    out = (1, 0)
            else:
                out = (c.mskz, 0)
        else:
            ns = None
            nj = 0
            out = (0, 0)

        if nst == OFF:
            self.uract = 0
            self.oract = 0
        self.st = nst
        self.p = np_
        self.xfer = nxfer
        self.cslot = ns
        self.cj = nj
        self.sticky |= ev
        self.exp_out = out


def new_model():
    m = Model()
    m.reset_all()
    return m


def init_inputs(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0


async def raw_wr(dut, addr, data):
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


async def raw_rd(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await ReadOnly()
    v0 = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    v1 = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    assert v0 == v1, "setup/access PRDATA differ at 0x%x: 0x%08x 0x%08x" % (addr, v0, v1)
    return v1


class Env:
    def restore(self):
        dut = self.dut
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = self.paddr

    async def reset(self, start_clock=True):
        dut = self.dut
        if start_clock:
            cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
        init_inputs(dut)
        dut.PRESETn.value = 0
        await ClockCycles(dut.PCLK, 2)
        await FallingEdge(dut.PCLK)
        dut.PRESETn.value = 1
        self.m.reset_all()
        self.paddr = A_STATUS
        self.restore()
        await self.wr(A_CTRL, 0)
        await self.idle(6)

    def chk_peek(self, where):
        if not self.chk:
            return
        dut = self.dut
        m = self.m
        got = int(dut.PRDATA.value)
        exp = m.peekval(self.paddr)
        assert got == exp, "peek(%s) 0x%02x got 0x%08x exp 0x%08x at bit %d" % (
            where, self.paddr, got, exp, self.nbits)
        irq = 1 if (m.ris() & m.ie) else 0
        assert int(dut.IRQ.value) == irq, "IRQ got %d exp %d at bit %d" % (
            int(dut.IRQ.value), irq, self.nbits)
        assert int(dut.PREADY.value) == 1

    def chk_out(self):
        dut = self.dut
        got = (int(dut.sd_oe.value), int(dut.sd_o.value))
        assert got == self.m.exp_out, "sd_oe/sd_o got %s exp %s at bit %d" % (
            str(got), str(self.m.exp_out), self.nbits)
        return got

    async def bit(self, fs, sdi=0):
        dut = self.dut
        m = self.m
        dut.bclk_i.value = 0
        dut.fs_i.value = fs
        dut.sd_i.value = sdi
        for _ in range(self.lo):
            await FallingEdge(dut.PCLK)
        got = self.chk_out()
        self.chk_peek("lo")
        self.paddr = ROT[self.rot]
        self.rot = (self.rot + 1) % len(ROT)
        dut.PADDR.value = self.paddr
        dut.bclk_i.value = 1
        m.step(fs, sdi)
        for _ in range(self.hi):
            await FallingEdge(dut.PCLK)
        again = (int(dut.sd_oe.value), int(dut.sd_o.value))
        assert again == got, "sd outputs changed at a rising bclk edge (bit %d)" % self.nbits
        self.chk_peek("hi")
        self.paddr = A_STATUS
        dut.PADDR.value = self.paddr
        self.nbits += 1
        return got

    async def bit_timed(self, fs, sdi, addr):
        dut = self.dut
        m = self.m
        dut.bclk_i.value = 0
        dut.fs_i.value = fs
        dut.sd_i.value = sdi
        for _ in range(3):
            await FallingEdge(dut.PCLK)
        self.chk_out()
        self.chk_peek("lo")
        dut.PADDR.value = addr
        dut.bclk_i.value = 1
        m.step(fs, sdi)
        vals = []
        for _ in range(3):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            vals.append(int(dut.PRDATA.value))
        await FallingEdge(dut.PCLK)
        self.paddr = A_STATUS
        dut.PADDR.value = self.paddr
        self.nbits += 1
        return vals

    async def low(self, fs, sdi=0):
        dut = self.dut
        dut.bclk_i.value = 0
        dut.fs_i.value = fs
        dut.sd_i.value = sdi
        for _ in range(3):
            await FallingEdge(dut.PCLK)
        self.chk_out()

    def inactive(self):
        return 1 - decode(self.m.fmt, self.m.frame).active

    async def idle(self, n, fs=None):
        if fs is None:
            fs = self.inactive()
        for _ in range(n):
            await self.bit(fs, 0)

    async def wr(self, addr, data):
        await raw_wr(self.dut, addr, data)
        self.m.write(addr, data)
        self.restore()

    async def rd(self, addr):
        v = await raw_rd(self.dut, addr)
        exp = self.m.read(addr)
        self.restore()
        assert v == exp, "read 0x%03x got 0x%08x exp 0x%08x (bit %d)" % (addr, v, exp, self.nbits)
        return v

    async def peek_now(self, addr):
        dut = self.dut
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = addr
        await ReadOnly()
        v = int(dut.PRDATA.value)
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = self.paddr
        exp = self.m.peekval(addr)
        assert v == exp, "peek 0x%03x got 0x%08x exp 0x%08x" % (addr, v, exp)
        return v

    async def check_all(self):
        for a in (A_STATUS, A_RIS, A_MIS, A_LEVEL, A_CTRL, A_CMD, A_FMT, A_FRAME, A_SLOTEN,
                  A_MUTE, A_WMARK, A_TXDATA, A_IE, A_ID, 0x3C, 0x40, 0x80, 0x100, 0x200,
                  0x400, 0x800, 0xFFC):
            await self.rd(a)
        await self.peek_now(A_RXDATA)
        irq = 1 if (self.m.ris() & self.m.ie) else 0
        assert int(self.dut.IRQ.value) == irq


def new_env(dut):
    e = Env()
    e.dut = dut
    e.m = new_model()
    e.paddr = A_STATUS
    e.rot = 0
    e.chk = True
    e.nbits = 0
    e.lo = 3
    e.hi = 3
    return e


async def frames(env, n, rng, width=None, modes=None, act=None, flip=0.0, p0=0):
    c = decode(env.m.fmt, env.m.frame)
    L = c.L
    ps = (L - 1) if c.D else 0
    if width is None:
        if not c.tdm:
            width = L // 2
        elif c.level:
            width = max(1, L // 2)
        else:
            width = 1
    ina = 1 - c.active
    for f in range(n):
        mode = modes.get(f) if modes else None
        for p in range(p0 if f == 0 else 0, L):
            base = ((p - ps) % L) < width
            if mode is None:
                on = base
            elif mode[0] == "none":
                on = False
            elif mode[0] == "all":
                on = True
            elif mode[0] == "shift":
                on = ((p - ps - mode[1]) % L) < width
            else:
                on = (base != (p == mode[1]))
            fs = c.active if on else ina
            if flip and rng.random() < flip:
                fs ^= 1
            await env.bit(fs, rng.getrandbits(1))
            if act is not None:
                await act()


def mk_act(env, rng, ptx, prx, pmisc=0.0, psl=0.0, pfl=0.0):
    async def act():
        r = rng.random()
        if r < ptx:
            await env.wr(A_TXDATA, rng.getrandbits(32))
            return
        r -= ptx
        if r < prx:
            await env.rd(A_RXDATA)
            return
        r -= prx
        if r < pmisc:
            k = rng.randrange(4)
            if k == 0:
                await env.wr(A_WMARK, (rng.randrange(16) << 8) | rng.randrange(16))
            elif k == 1:
                await env.wr(A_IE, rng.getrandbits(10))
            elif k == 2:
                await env.wr(A_RIS, rng.getrandbits(10))
            else:
                await env.rd(rng.choice([A_STATUS, A_LEVEL, A_RIS, A_MIS, A_CTRL, A_SLOTEN, A_FMT]))
            return
        r -= pmisc
        if r < psl:
            await env.wr(A_SLOTEN, rng.getrandbits(16))
            return
        r -= psl
        if r < pfl:
            await env.wr(A_CMD, rng.choice([1, 2, 3]))
    return act


async def stop(env, rng):
    await env.wr(A_CTRL, 0)
    for _ in range(3):
        if env.m.st == OFF:
            break
        await frames(env, 1, rng)
    await env.idle(4)
    guard = 0
    while len(env.m.rxq) and guard < 10:
        await env.rd(A_RXDATA)
        guard += 1
    await env.rd(A_RXDATA)
    await env.check_all()


def slot_counts(fmt, flen, sloten):
    c = decode(fmt, flen)
    if c.tdm:
        ex = [s for s in range(c.N) if s * c.W < c.L]
    else:
        ex = [0, 1]
    ntx = sum(1 for s in ex if (sloten >> s) & 1)
    nrx = sum(1 for s in ex if (sloten >> (8 + s)) & 1)
    return c.L, ntx, nrx


async def run_cfg(env, rng, fmt, flen, sloten, nfr=None, ftx=1.0, frx=1.0, width=None,
                  modes=None, flip=0.0, pmisc=0.02, psl=0.0, pfl=0.0, pre_tx=2, mute=None):
    if mute is None:
        mute = rng.getrandbits(32)
    await env.wr(A_FMT, fmt)
    await env.wr(A_FRAME, flen)
    await env.wr(A_MUTE, mute)
    await env.wr(A_SLOTEN, sloten)
    if rng.random() < 0.5:
        await env.wr(A_CMD, 1)
    await env.idle(4)
    await env.wr(A_IE, rng.getrandbits(10))
    for _ in range(pre_tx):
        await env.wr(A_TXDATA, rng.getrandbits(32))
    L, ntx, nrx = slot_counts(fmt, flen, sloten)
    if nfr is None:
        nfr = max(6, min(30, 360 // L))
    ptx = min(0.6, ftx * ntx / L)
    prx = min(0.6, frx * nrx / L)
    await env.wr(A_CTRL, 1)
    act = mk_act(env, rng, ptx, prx, pmisc, psl, pfl)
    await frames(env, nfr, rng, width=width, modes=modes, act=act, flip=flip)
    await stop(env, rng)


# ----------------------------------------------------------------------------
# tests
# ----------------------------------------------------------------------------

@cocotb.test()
async def test_reset_values(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    init_inputs(dut)
    dut.PADDR.value = A_ID
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    assert int(dut.PRDATA.value) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    dut.PSEL.value = 1
    await FallingEdge(dut.PCLK)
    assert int(dut.PRDATA.value) == 0x49325331
    dut.PSEL.value = 0
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0
    exp = [(A_STATUS, 0), (A_RIS, 1), (A_MIS, 0), (A_LEVEL, 0), (A_CTRL, 0x2000), (A_CMD, 0),
           (A_FMT, 0x0F0F0102), (A_FRAME, 0x1F), (A_SLOTEN, 0x0303), (A_MUTE, 0),
           (A_WMARK, 0x0404), (A_TXDATA, 0), (A_RXDATA, 0), (A_IE, 0), (A_ID, 0x49325331),
           (0x3C, 0), (0x40, 0), (0x138, 0), (0x838, 0), (0xFFC, 0), (0x400, 0), (0x208, 0)]
    for a, v in exp:
        got = await raw_rd(dut, a)
        assert got == v, "reset value 0x%03x got 0x%08x exp 0x%08x" % (a, got, v)
        await Timer(1, "ns")  # AUDIT FIX: let the PSEL=0 write apply before sampling PRDATA
        assert int(dut.PRDATA.value) == 0
        assert int(dut.IRQ.value) == 0
    # default CLKTO = 32, bit clock never toggled: clock loss is flagged
    await ClockCycles(dut.PCLK, 40)
    assert (await raw_rd(dut, A_STATUS)) == 0x2000
    assert (await raw_rd(dut, A_RIS)) == 0x101
    assert (await raw_rd(dut, A_MIS)) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0


@cocotb.test()
async def test_regs(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(11)
    await env.check_all()
    for a in (A_FMT, A_FRAME, A_MUTE, A_WMARK, A_IE):
        for d in (0xFFFFFFFF, 0, 0xAAAAAAAA, 0x55555555, rng.getrandbits(32)):
            await env.wr(a, d)
            await env.rd(a)
    for b in range(32):
        await env.wr(A_FMT, 1 << b)
        await env.rd(A_FMT)
        await env.wr(A_MUTE, 1 << b)
        await env.rd(A_MUTE)
    for b in range(12):
        await env.wr(A_FRAME, 1 << b)
        await env.rd(A_FRAME)
        await env.wr(A_WMARK, 1 << b)
        await env.rd(A_WMARK)
        await env.wr(A_IE, 1 << b)
        await env.rd(A_IE)
    await env.wr(A_FMT, 0x0F0F0102)
    await env.wr(A_IE, 0)
    # CTRL (bit clock just toggled so large timeouts do not expire)
    await env.idle(2)
    await env.wr(A_CTRL, 0xFFFFFFFE)
    await env.rd(A_CTRL)
    await env.wr(A_CTRL, 0xAA00)
    await env.rd(A_CTRL)
    await env.wr(A_CTRL, 0x5502)
    await env.rd(A_CTRL)
    await env.wr(A_CTRL, 0)
    await env.rd(A_CTRL)
    await env.idle(2)
    # SLOTEN and PEND with the bit clock stopped
    await env.wr(A_SLOTEN, 0xFFFFA5C3)
    await env.rd(A_SLOTEN)
    await env.rd(A_STATUS)
    await env.wr(A_SLOTEN, 0x1234)
    await env.rd(A_SLOTEN)
    await env.rd(A_STATUS)
    await env.idle(5)
    await env.rd(A_STATUS)
    await env.wr(A_SLOTEN, 0x5A3C)
    await env.rd(A_SLOTEN)
    await env.idle(5)
    # write gating by EN
    await env.wr(A_FRAME, 0x2F)
    await env.wr(A_MUTE, 0x13572468)
    await env.wr(A_CTRL, 1)
    await env.wr(A_FMT, 0x12345678)
    await env.wr(A_FRAME, 0x80)
    await env.wr(A_MUTE, 0xDEADBEEF)
    await env.wr(A_WMARK, 0xFFFFFFFF)
    await env.wr(A_IE, 0x2A8)
    await env.check_all()
    await env.idle(5)
    await env.wr(A_SLOTEN, 0x0F0F)
    await env.idle(5)
    await env.check_all()
    await env.wr(A_CTRL, 0)
    await env.idle(5)
    await env.wr(A_FMT, 0x12345678)
    await env.wr(A_FRAME, 0x80)
    await env.wr(A_MUTE, 0xDEADBEEF)
    await env.check_all()
    # read-only and unmapped writes
    for a in (A_STATUS, A_LEVEL, A_RXDATA, A_MIS, A_ID, 0x3C, 0x40, 0xFFC, 0x100, 0x108, 0x114,
              0x414, 0x814, 0x218, 0x430, 0x80C, 0x210, 0x900):
        await env.wr(a, 0xFFFFFFFF)
    await env.wr(A_RIS, 0xFFFFFFFF)
    await env.idle(5)
    await env.check_all()
    # address decode: only [11:2]
    await env.wr(0xABCDE000 | A_MUTE | 3, 0xCAFEF00D)
    await env.rd(A_MUTE)
    await env.rd(0x7FFFF000 | A_MUTE | 2)
    await env.wr(0x00013000 | A_WMARK | 1, 0x0305)
    await env.rd(A_WMARK)
    await env.rd(0xFFFFF000 | A_ID | 3)
    for a in (A_CTRL, A_FMT, A_FRAME, A_SLOTEN, A_MUTE, A_WMARK, A_STATUS, A_RIS, A_IE, A_ID):
        await env.rd(a | 0x100)
        await env.rd(a | 0x800)
        await env.rd(a | 0x40)
        await env.rd(a | 0x400)
    # random register traffic, constant frame sync
    addrs = [A_CTRL, A_CMD, A_FMT, A_FRAME, A_SLOTEN, A_MUTE, A_WMARK, A_STATUS, A_LEVEL,
             A_TXDATA, A_RXDATA, A_RIS, A_IE, A_MIS, A_ID, 0x3C, 0x7C]
    for i in range(260):
        k = rng.randrange(13)
        d = rng.getrandbits(32)
        if k == 0:
            await env.wr(A_CTRL, d & 0xFFFF00FF)
        elif k == 1:
            await env.wr(A_CMD, d & 0xFFFFFFFB)
        elif k == 2:
            await env.wr(A_FMT, d)
        elif k == 3:
            await env.wr(A_FRAME, d)
        elif k == 4:
            await env.wr(A_SLOTEN, d)
        elif k == 5:
            await env.wr(A_MUTE, d)
        elif k == 6:
            await env.wr(A_WMARK, d)
        elif k == 7:
            await env.wr(A_IE, d)
        elif k == 8:
            await env.wr(A_RIS, d)
        elif k == 9:
            await env.wr(A_TXDATA, d)
        elif k == 10:
            await env.rd(rng.choice(addrs) | (rng.getrandbits(20) << 12) | rng.randrange(4))
        else:
            await env.idle(rng.randrange(1, 4), 0)
    await env.wr(A_CTRL, 0)
    await env.idle(5, 0)
    await env.check_all()


@cocotb.test()
async def test_clkloss(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    init_inputs(dut)
    dut.PSEL.value = 1
    dut.PADDR.value = A_STATUS
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    for k in range(1, 38):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        v = int(dut.PRDATA.value)
        exp = 0x2000 if k >= 33 else 0
        assert v == exp, "CLKLOST after reset: edge %d got 0x%x" % (k, v)
        assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    assert (await raw_rd(dut, A_RIS)) == 0x101
    assert (await raw_rd(dut, A_MIS)) == 0
    await raw_wr(dut, A_IE, 0x100)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    assert (await raw_rd(dut, A_MIS)) == 0x100
    await raw_wr(dut, A_RIS, 0x100)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    assert (await raw_rd(dut, A_RIS)) == 1
    assert (await raw_rd(dut, A_STATUS)) == 0x2000
    for clkto, level in ((3, 1), (1, 0), (6, 1)):
        await raw_wr(dut, A_CTRL, clkto << 8)
        assert (await raw_rd(dut, A_CTRL)) == (clkto << 8)
        assert (await raw_rd(dut, A_STATUS)) == 0x2000
        assert (await raw_rd(dut, A_RIS)) == 1
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 1
        dut.PADDR.value = A_STATUS
        dut.bclk_i.value = level
        for k in range(1, clkto + 8):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            lost = 1 if (k < 3 or k >= clkto + 4) else 0
            v = int(dut.PRDATA.value)
            assert v == (lost << 13), "CLKTO=%d edge %d got 0x%x" % (clkto, k, v)
            irq = 1 if k >= clkto + 4 else 0
            assert int(dut.IRQ.value) == irq, "CLKTO=%d edge %d IRQ" % (clkto, k)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        assert (await raw_rd(dut, A_RIS)) == 0x101
        await raw_wr(dut, A_RIS, 0x100)
        await FallingEdge(dut.PCLK)
        assert int(dut.IRQ.value) == 0
    # detector off
    await raw_wr(dut, A_CTRL, 0)
    await ClockCycles(dut.PCLK, 2)
    assert (await raw_rd(dut, A_STATUS)) == 0
    assert (await raw_rd(dut, A_RIS)) == 1
    await ClockCycles(dut.PCLK, 20)
    assert (await raw_rd(dut, A_STATUS)) == 0
    assert (await raw_rd(dut, A_RIS)) == 1
    # detector on again: lost at once, CLKLOSS set again
    await raw_wr(dut, A_CTRL, 0x0200)
    await ClockCycles(dut.PCLK, 3)
    assert (await raw_rd(dut, A_STATUS)) == 0x2000
    assert (await raw_rd(dut, A_RIS)) == 0x101
    assert int(dut.IRQ.value) == 1
    # running clock (half period 3T): CLKTO=2 never loses, CLKTO=1 does
    run = [True]

    async def toggler():
        lvl = int(dut.bclk_i.value)
        while run[0]:
            for _ in range(3):
                await FallingEdge(dut.PCLK)
            lvl ^= 1
            dut.bclk_i.value = lvl

    cocotb.start_soon(toggler())
    await ClockCycles(dut.PCLK, 12)
    await raw_wr(dut, A_RIS, 0x100)
    for _ in range(40):
        await FallingEdge(dut.PCLK)
        assert int(dut.IRQ.value) == 0
    assert (await raw_rd(dut, A_STATUS)) == 0
    assert (await raw_rd(dut, A_RIS)) == 1
    await raw_wr(dut, A_CTRL, 0x0100)
    await ClockCycles(dut.PCLK, 12)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    assert ((await raw_rd(dut, A_RIS)) & 0x100) == 0x100
    await raw_wr(dut, A_CTRL, 0x0200)
    await ClockCycles(dut.PCLK, 12)
    await raw_wr(dut, A_RIS, 0x100)
    for _ in range(30):
        await FallingEdge(dut.PCLK)
        assert int(dut.IRQ.value) == 0
    run[0] = False
    await ClockCycles(dut.PCLK, 5)
    # reset with the bit clock high: a transition is seen at the third edge
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.bclk_i.value = 1
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = A_STATUS
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    assert int(dut.PRDATA.value) == 0
    dut.PRESETn.value = 1
    for k in range(1, 40):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        v = int(dut.PRDATA.value)
        exp = 0x2000 if k >= 36 else 0
        assert v == exp, "CLKLOST after reset (bclk high): edge %d got 0x%x" % (k, v)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    assert (await raw_rd(dut, A_RIS)) == 0x101


@cocotb.test()
async def test_latency(dut):
    env = new_env(dut)
    await env.reset()
    m = env.m
    # PEND clears from the second PCLK edge after the applying edge
    await env.wr(A_SLOTEN, 0x0303)
    await env.bit(1, 0)
    await env.bit(1, 0)
    b = m.peekval(A_STATUS)
    v = await env.bit_timed(1, 0, A_STATUS)
    a = m.peekval(A_STATUS)
    assert v == [b, a, a], "PEND latency %s exp %s" % (str(v), str([b, a, a]))
    for i in range(4):
        await env.wr(A_TXDATA, 0x8001 + i * 0x1111)
    await env.wr(A_CTRL, 1)
    for _ in range(8):
        if m.st == HUNT:
            break
        await env.bit(1, 0)
    await env.bit(1, 0)
    b = m.peekval(A_STATUS)
    v = await env.bit_timed(0, 1, A_STATUS)
    a = m.peekval(A_STATUS)
    assert v == [b, a, a], "STATUS latency %s exp %s" % (str(v), str([b, a, a]))
    for p in range(31):
        await env.bit(0 if p < 15 else 1, p & 1)
    b = m.peekval(A_RIS)
    v = await env.bit_timed(0, 0, A_RIS)
    a = m.peekval(A_RIS)
    e = [b, (b & 0x3FC) | (a & 3), a]
    assert v == e, "RIS latency %s exp %s" % (str(v), str(e))
    for p in range(15):
        await env.bit(0, 1)
    b = m.peekval(A_LEVEL)
    v = await env.bit_timed(1, 1, A_LEVEL)
    a = m.peekval(A_LEVEL)
    assert v == [b, a, a], "LEVEL latency %s exp %s" % (str(v), str([b, a, a]))
    for p in range(16, 31):
        await env.bit(1, p & 1)
    b = m.peekval(A_STATUS)
    v = await env.bit_timed(0, 1, A_STATUS)
    a = m.peekval(A_STATUS)
    assert v == [b, a, a]
    for p in range(31):
        await env.bit(0 if p < 15 else 1, (p >> 1) & 1)
    b = m.peekval(A_RIS)
    v = await env.bit_timed(0, 0, A_RIS)
    a = m.peekval(A_RIS)
    e = [b, (b & 0x3FC) | (a & 3), a]
    assert v == e, "RIS latency (TXUR) %s exp %s" % (str(v), str(e))
    for p in range(31):
        await env.bit(0 if p < 15 else 1, 1)
    b = m.peekval(A_STATUS)
    v = await env.bit_timed(1, 1, A_STATUS)
    a = m.peekval(A_STATUS)
    assert v == [b, a, a]
    rng = random.Random(5)
    await stop(env, rng)


@cocotb.test()
async def test_i2s(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(21)
    cfgs = [
        (0x0F0F0102, 31, 0x0303, None),
        (mkfmt(tdm=0, dly=0, fspol=1, fslvl=0, lsbf=1, nslot=7, slotw=3, dataw=23, sext=1), 63, 0x0303, 32),
        (mkfmt(tdm=0, dataw=31, mskz=1), 47, 0x0303, 20),
        (mkfmt(tdm=0, dataw=7, mskz=1, sext=1), 31, 0x0201, 16),
        (mkfmt(tdm=0, dataw=11, sext=1, nslot=0, slotw=0), 31, 0xFD02, 10),
        (mkfmt(tdm=0, dataw=15, mskz=0), 31, 0x0001, 16),
        (mkfmt(tdm=0, dataw=19, mskz=1, sext=1), 7, 0x0303, 3),
    ]
    for fmt, flen, sl, width in cfgs:
        await run_cfg(env, rng, fmt, flen, sl, nfr=12, width=width,
                      ftx=rng.uniform(0.6, 1.4), frx=rng.uniform(0.6, 1.4))


TDM_A = [
    (dict(dly=1, nslot=1, slotw=15, dataw=15), 31, 0x0303, None),
    (dict(dly=0, lsbf=1, nslot=3, slotw=7, dataw=7), 31, 0x0F0F, None),
    (dict(dly=1, fspol=1, fslvl=1, sext=1, mskz=1, nslot=7, slotw=3, dataw=31), 39, 0xA5FF, 8),
    (dict(dly=0, fspol=1, sext=1, nslot=2, slotw=11, dataw=9), 31, 0x0707, None),
    (dict(dly=1, nslot=7, slotw=0, dataw=5), 3, 0xFFFF, None),
    (dict(dly=0, fslvl=1, lsbf=1, sext=1, nslot=1, slotw=31, dataw=31), 63, 0x0303, 32),
]

TDM_B = [
    (dict(dly=1, nslot=0, slotw=19, dataw=19, sext=1), 15, 0x0101, None),
    (dict(dly=0, fslvl=1, lsbf=1, sext=1, mskz=1, nslot=4, slotw=6, dataw=4), 32, 0x1F1F, 3),
    (dict(dly=1, nslot=7, slotw=15, dataw=11, mskz=1), 39, 0xFFFF, None),
    (dict(dly=1, mskz=1, nslot=3, slotw=7, dataw=7), 31, 0x0000, None),
    (dict(dly=0, mskz=0, nslot=3, slotw=7, dataw=5, lsbf=1), 35, 0x050A, None),
    (dict(dly=1, fspol=1, nslot=1, slotw=7, dataw=3, sext=1), 0, 0x0303, None),
    (dict(dly=0, fspol=0, fslvl=1, nslot=5, slotw=4, dataw=4, mskz=1), 29, 0x3F15, 29),
]


@cocotb.test()
async def test_tdm_a(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(31)
    for kw, flen, sl, width in TDM_A:
        await run_cfg(env, rng, mkfmt(**kw), flen, sl, width=width,
                      ftx=rng.uniform(0.6, 1.4), frx=rng.uniform(0.6, 1.4))


@cocotb.test()
async def test_tdm_b(dut):
    env = new_env(dut)
    env.lo = 2
    await env.reset()
    rng = random.Random(32)
    for kw, flen, sl, width in TDM_B:
        await run_cfg(env, rng, mkfmt(**kw), flen, sl, width=width,
                      ftx=rng.uniform(0.6, 1.4), frx=rng.uniform(0.6, 1.4))


@cocotb.test()
async def test_tdm_long(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(33)
    await run_cfg(env, rng, mkfmt(dly=1, mskz=1, nslot=7, slotw=31, dataw=23, sext=1), 255, 0x8181,
                  nfr=6, ftx=1.2, frx=1.2)
    await run_cfg(env, rng, mkfmt(dly=0, nslot=7, slotw=31, dataw=31), 127, 0xFFFF,
                  nfr=6, ftx=1.0, frx=1.0)


def err_modes(L, ps):
    mid = (ps + L // 2) % L
    return {5: ("extra", mid), 9: ("none",), 12: ("shift", 3), 15: ("none",), 16: ("none",),
            19: ("all",), 22: ("shift", L - 2), 25: ("extra", ps), 28: ("extra", (ps + 1) % L),
            31: ("shift", 1), 32: ("none",), 33: ("shift", L // 2)}


@cocotb.test()
async def test_fs_errors(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(41)
    cfgs = [
        (0x0F0F0102, 31, 0x0303, None),
        (mkfmt(dly=1, nslot=2, slotw=7, dataw=7), 23, 0x0707, None),
        (mkfmt(dly=0, nslot=2, slotw=7, dataw=7, mskz=1), 23, 0x0707, None),
        (mkfmt(dly=1, fspol=1, fslvl=1, nslot=1, slotw=11, dataw=11, sext=1), 23, 0x0303, 6),
        (mkfmt(dly=0, fslvl=1, nslot=5, slotw=3, dataw=3, lsbf=1), 23, 0x3F3F, 12),
        (mkfmt(dly=0, fspol=1, nslot=0, slotw=7, dataw=7), 7, 0x0101, None),
    ]
    for fmt, flen, sl, width in cfgs:
        c = decode(fmt, flen)
        ps = (c.L - 1) if c.D else 0
        await run_cfg(env, rng, fmt, flen, sl, nfr=37, width=width, modes=err_modes(c.L, ps),
                      ftx=1.0, frx=1.0)
    # two-bit wide pulses never qualify in pulse mode
    await run_cfg(env, rng, mkfmt(dly=1, nslot=1, slotw=7, dataw=7), 15, 0x0303, nfr=8, width=2)
    await run_cfg(env, rng, mkfmt(dly=0, nslot=1, slotw=7, dataw=7), 15, 0x0303, nfr=8, width=3)


@cocotb.test()
async def test_fifo(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(51)
    for i in range(10):
        await env.wr(A_TXDATA, rng.getrandbits(32))
        await env.rd(A_LEVEL)
        await env.rd(A_RIS)
    await env.wr(A_IE, 0x200)
    await env.idle(2)
    await env.wr(A_RIS, 0x200)
    await env.idle(2)
    for wm in (0x0008, 0x0007, 0x000F, 0x0000, 0x0900, 0x0800, 0x0100, 0x0F0F, 0x0404):
        await env.wr(A_WMARK, wm)
        await env.rd(A_RIS)
        await env.wr(A_IE, 3)
        await env.idle(1)
        await env.wr(A_IE, 1)
        await env.idle(1)
        await env.wr(A_IE, 2)
        await env.idle(1)
    await env.wr(A_IE, 0x3FF)
    await env.wr(A_CTRL, 1)
    await frames(env, 10, rng)
    await env.check_all()
    for wm in (0x0800, 0x0900, 0x0700, 0x0008):
        await env.wr(A_WMARK, wm)
        await env.idle(1, 0)
        await env.rd(A_RIS)
    # idle() above used a constant sync level; realign with clean frames
    await env.wr(A_RIS, 0x3FC)
    await frames(env, 4, rng)
    for i in range(9):
        await env.rd(A_RXDATA)
    await frames(env, 4, rng, act=mk_act(env, rng, 0.08, 0.02))
    await stop(env, rng)
    # flush with the port off
    for i in range(5):
        await env.wr(A_TXDATA, rng.getrandbits(32))
    await env.rd(A_LEVEL)
    await env.wr(A_CMD, 1)
    await env.rd(A_LEVEL)
    await env.rd(A_RIS)
    w = [rng.getrandbits(32) for _ in range(3)]
    for x in w:
        await env.wr(A_TXDATA, x)
    await env.rd(A_LEVEL)
    await env.wr(A_CTRL, 1)
    await frames(env, 6, rng)
    await env.rd(A_LEVEL)
    await env.wr(A_CMD, 2)
    await env.rd(A_LEVEL)
    await env.rd(A_RXDATA)
    await frames(env, 3, rng)
    await env.wr(A_CMD, 3)
    await env.check_all()
    await frames(env, 3, rng, act=mk_act(env, rng, 0.06, 0.03))
    await stop(env, rng)


@cocotb.test()
async def test_underrun_overrun(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(61)
    fmt = mkfmt(dly=1, nslot=3, slotw=7, dataw=7, sext=1)
    await run_cfg(env, rng, fmt, 31, 0x0F0F, nfr=45, ftx=0.25, frx=0.25, pmisc=0.03)
    await run_cfg(env, rng, fmt, 31, 0x0F0F, nfr=25, ftx=3.0, frx=0.5, pmisc=0.03)
    await run_cfg(env, rng, 0x0F0F0102, 31, 0x0303, nfr=30, ftx=0.3, frx=0.3, pmisc=0.03)
    fmt = mkfmt(dly=0, nslot=7, slotw=3, dataw=3, lsbf=1, mskz=1)
    await run_cfg(env, rng, fmt, 31, 0xFFFF, nfr=40, ftx=0.3, frx=0.3, pmisc=0.03)


@cocotb.test()
async def test_slot_mask(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(71)
    fmt = mkfmt(dly=1, nslot=7, slotw=3, dataw=3, mskz=0)
    await run_cfg(env, rng, fmt, 31, 0xFFFF, nfr=40, ftx=0.7, frx=0.7, psl=0.03)
    fmt = mkfmt(dly=0, nslot=3, slotw=7, dataw=7, mskz=1, lsbf=1)
    await run_cfg(env, rng, fmt, 35, 0x0F0F, nfr=35, ftx=0.5, frx=0.5, psl=0.04)
    await run_cfg(env, rng, 0x0F0F0142, 31, 0x0303, nfr=35, ftx=0.6, frx=0.6, psl=0.04)
    # directed: PEND, ignored second write, application at the frame end
    await env.wr(A_FMT, mkfmt(dly=1, nslot=3, slotw=7, dataw=7, mskz=1))
    await env.wr(A_FRAME, 31)
    await env.wr(A_SLOTEN, 0x0F0F)
    await env.idle(4)
    await env.wr(A_IE, 0x3FF)
    for i in range(8):
        await env.wr(A_TXDATA, rng.getrandbits(32))
    await env.wr(A_CTRL, 1)
    await frames(env, 4, rng)
    await env.wr(A_SLOTEN, 0x0305)
    await env.rd(A_STATUS)
    await env.rd(A_SLOTEN)
    await env.wr(A_SLOTEN, 0xFFFF)
    await env.rd(A_SLOTEN)
    await frames(env, 3, rng, act=mk_act(env, rng, 0.05, 0.05))
    await env.rd(A_STATUS)
    await env.wr(A_SLOTEN, 0x0000)
    await frames(env, 3, rng)
    await env.wr(A_SLOTEN, 0x0A0A)
    await frames(env, 3, rng, act=mk_act(env, rng, 0.05, 0.02))
    await stop(env, rng)


@cocotb.test()
async def test_flush_running(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(81)
    fmt = mkfmt(dly=1, nslot=3, slotw=7, dataw=7)
    await run_cfg(env, rng, fmt, 31, 0x0F0F, nfr=45, ftx=1.2, frx=0.9, pfl=0.02)
    await run_cfg(env, rng, 0x0F0F0102, 31, 0x0303, nfr=35, ftx=1.2, frx=0.7, pfl=0.02)
    fmt = mkfmt(dly=0, nslot=7, slotw=3, dataw=3, sext=1)
    await run_cfg(env, rng, fmt, 31, 0xFFFF, nfr=40, ftx=0.8, frx=0.5, pfl=0.03)


@cocotb.test()
async def test_clock_loss_engine(dut):
    env = new_env(dut)
    await env.reset()
    m = env.m
    rng = random.Random(77)
    clkto = 30
    await env.wr(A_FMT, 0x0F0F0142)
    await env.wr(A_MUTE, 0xFFFFFFFF)
    await env.idle(2, 1)
    await env.wr(A_CTRL, (clkto << 8) | 1)
    await env.idle(3, 1)
    await frames(env, 4, rng)
    last = await env.bit(0, 1)
    base = m.status()
    for q in range(4, clkto + 16):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        st = int(dut.PRDATA.value)
        outs = (int(dut.sd_oe.value), int(dut.sd_o.value))
        exp = base | (0x2000 if q >= clkto + 4 else 0)
        assert st == exp, "no-LOSSRST: edge %d STATUS 0x%x exp 0x%x" % (q, st, exp)
        assert outs == last, "no-LOSSRST: outputs changed at edge %d" % q
        assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    m.clklost = 1
    m.sticky |= 0x100
    await env.rd(A_RIS)
    await env.rd(A_STATUS)
    await env.rd(A_CTRL)
    m.clklost = 0
    await frames(env, 3, rng, p0=1)
    await env.wr(A_RIS, 0x3FC)
    await env.wr(A_CTRL, (clkto << 8) | 3)
    await frames(env, 2, rng)
    for i in range(3):
        await env.wr(A_TXDATA, 0x1234 + 0x1111 * i)
    last = await env.bit(0, 0)
    base = m.status()
    for q in range(4, clkto + 16):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        st = int(dut.PRDATA.value)
        outs = (int(dut.sd_oe.value), int(dut.sd_o.value))
        if q < clkto + 4:
            assert st == base, "LOSSRST: edge %d STATUS 0x%x" % (q, st)
            assert outs == last
        elif q == clkto + 4:
            assert st == (base | 0x2000), "LOSSRST: edge %d STATUS 0x%x" % (q, st)
            assert outs == last, "engine hold began too early"
        elif q < clkto + 7:
            assert (st & 0x2000) == 0x2000
            assert outs == (0, 0), "engine hold did not clear outputs at edge %d" % q
        else:
            assert st == 0x2000, "LOSSRST: edge %d STATUS 0x%x" % (q, st)
            assert outs == (0, 0)
    await FallingEdge(dut.PCLK)
    m.engine_reset()
    m.clklost = 1
    m.sticky |= 0x100
    await env.rd(A_LEVEL)
    await env.rd(A_RIS)
    await env.rd(A_STATUS)
    await env.rd(A_CTRL)
    m.clklost = 0
    env.chk = False
    await env.idle(8, 1)
    env.chk = True
    await env.idle(2, 1)
    await frames(env, 5, rng)
    await env.rd(A_LEVEL)
    await env.rd(A_RIS)
    await stop(env, rng)


@cocotb.test()
async def test_soft_reset(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(91)
    fmt = mkfmt(dly=1, mskz=1, nslot=3, slotw=7, dataw=7)
    await env.wr(A_FMT, fmt)
    await env.wr(A_FRAME, 31)
    await env.wr(A_MUTE, 0xFF)
    await env.wr(A_SLOTEN, 0x0F0F)
    await env.idle(4)
    await env.wr(A_WMARK, 0x0302)
    await env.wr(A_IE, 0x3FF)
    for i in range(5):
        await env.wr(A_TXDATA, rng.getrandbits(32))
    await env.wr(A_CTRL, 1)
    await frames(env, 6, rng)
    await env.wr(A_SLOTEN, 0x0303)
    await env.rd(A_STATUS)
    for i in range(3):
        await env.wr(A_TXDATA, rng.getrandbits(32))
    await env.rd(A_RIS)
    await env.rd(A_LEVEL)
    await env.wr(A_CMD, 4)
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0, "SRST must clear outputs at once"
    await env.check_all()
    await env.idle(6)
    await env.check_all()
    await env.wr(A_SLOTEN, 0x0505)
    await env.idle(4)
    for i in range(4):
        await env.wr(A_TXDATA, rng.getrandbits(32))
    await env.wr(A_CTRL, 1)
    await frames(env, 6, rng, act=mk_act(env, rng, 0.06, 0.04))
    # soft reset in the low phase of the bit clock, together with the flush bits
    await env.low(env.inactive(), 1)
    await env.wr(A_CMD, 7)
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0
    await env.check_all()
    await env.idle(6)
    await env.check_all()
    await run_cfg(env, rng, 0x0F0F0102, 31, 0x0303, nfr=8)
    await run_cfg(env, rng, fmt, 31, 0x0F0F, nfr=8)
    # soft reset while the port is still off / hunting
    await env.wr(A_CTRL, 1)
    await env.idle(5)
    await env.wr(A_CMD, 4)
    await env.check_all()
    await env.idle(6)
    await env.check_all()


@cocotb.test()
async def test_hard_reset_midrun(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(95)
    fmt = mkfmt(dly=1, mskz=1, nslot=1, slotw=15, dataw=15)
    await env.wr(A_FMT, fmt)
    await env.wr(A_FRAME, 39)
    await env.wr(A_MUTE, 0xFFFFFFFF)
    await env.wr(A_WMARK, 0x0102)
    await env.wr(A_IE, 0x3FF)
    await env.wr(A_SLOTEN, 0x0301)
    await env.idle(4)
    for i in range(6):
        await env.wr(A_TXDATA, rng.getrandbits(32) | 0x8001)
    await env.wr(A_CTRL, 1)
    await frames(env, 5, rng)
    await env.bit(0, 1)
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0, "reset must clear outputs at once"
    assert int(dut.IRQ.value) == 0
    assert int(dut.PRDATA.value) == 0
    assert int(dut.PREADY.value) == 1
    for a, v in ((A_CTRL, 0x2000), (A_FMT, 0x0F0F0102), (A_FRAME, 0x1F), (A_SLOTEN, 0x0303),
                 (A_MUTE, 0), (A_WMARK, 0x0404), (A_IE, 0), (A_RIS, 1), (A_LEVEL, 0),
                 (A_STATUS, 0), (A_MIS, 0), (A_RXDATA, 0)):
        dut.PADDR.value = a
        await FallingEdge(dut.PCLK)
        got = int(dut.PRDATA.value)
        assert got == v, "in reset 0x%02x got 0x%08x exp 0x%08x" % (a, got, v)
        assert int(dut.IRQ.value) == 0
        assert int(dut.sd_o.value) == 0 and int(dut.sd_oe.value) == 0
    await env.reset(start_clock=False)
    await env.check_all()
    await run_cfg(env, rng, 0x0F0F0102, 31, 0x0303, nfr=8)
    await run_cfg(env, rng, fmt, 39, 0x0303, nfr=8)


@cocotb.test()
async def test_random_formats(dut):
    env = new_env(dut)
    await env.reset()
    rng = random.Random(1234)
    for i in range(16):
        tdm = 1 if rng.random() < 0.85 else 0
        slotw = rng.choice([0, 1, 3, 7, 11, 15, 23, 31, rng.randrange(32)])
        fmt = mkfmt(tdm=tdm, dly=rng.getrandbits(1), fspol=rng.getrandbits(1),
                    fslvl=rng.getrandbits(1), lsbf=rng.getrandbits(1), sext=rng.getrandbits(1),
                    mskz=rng.getrandbits(1), nslot=rng.randrange(8), slotw=slotw,
                    dataw=rng.randrange(32))
        flen = rng.choice([0, 5, 7, 8, 15, 23, 31, 39, 47, 63, rng.randrange(8, 80)])
        sl = rng.choice([rng.getrandbits(16), 0xFFFF, rng.getrandbits(16) | 0x0101])
        c = decode(fmt, flen)
        width = None
        if c.level:
            width = rng.randrange(1, c.L)
        flip = 0.004 if (i % 3) == 2 else 0.0
        await run_cfg(env, rng, fmt, flen, sl, width=width, flip=flip,
                      ftx=rng.uniform(0.5, 1.5), frx=rng.uniform(0.5, 1.5))


@cocotb.test()
async def test_stress(dut):
    env = new_env(dut)
    env.hi = 4
    await env.reset()
    rng = random.Random(4321)
    cfgs = [
        (mkfmt(dly=1, nslot=3, slotw=7, dataw=5, sext=1), 31, 0x0F0F, None),
        (0x0F0F0122, 31, 0x0303, None),
        (mkfmt(dly=0, nslot=7, slotw=3, dataw=3, mskz=1, lsbf=1), 35, 0xFFFF, None),
        (mkfmt(dly=1, fslvl=1, fspol=1, nslot=2, slotw=9, dataw=7, mskz=1), 31, 0x0707, 5),
    ]
    for fmt, flen, sl, width in cfgs:
        await run_cfg(env, rng, fmt, flen, sl, nfr=40, width=width, flip=0.004,
                      ftx=rng.uniform(0.6, 1.3), frx=rng.uniform(0.6, 1.3),
                      pmisc=0.03, psl=0.015, pfl=0.008)
