import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

CTRL = 0x00
CLKDIV = 0x04
CSTIME = 0x08
CMD = 0x0C
ADDR = 0x10
LEN = 0x14
TXDATA = 0x18
RXDATA = 0x1C
STATUS = 0x20
POLLCFG = 0x24
POLLSTAT = 0x28
INTEN = 0x2C
INTSTAT = 0x30
ERRSRC = 0x34
IDREG = 0x38

ABORT = 1 << 10
TXCLR = 1 << 8
RXCLR = 1 << 9


def cst(css, csh, csd):
    return (css & 15) | ((csh & 15) << 8) | ((csd & 15) << 16)


def mkcmd(op, amode=0, dummy=0, d=0, poll=0, go=1):
    return (op & 0xFF) | (amode << 8) | (dummy << 12) | (d << 16) | (poll << 17) | (go << 31)


def mkpoll(bit=0, pol=0, maxpoll=0, interval=0):
    return (bit & 7) | ((pol & 1) << 3) | ((maxpoll & 0xFF) << 8) | ((interval & 0xFFFF) << 16)


def sv(h):
    try:
        return int(h.value)
    except Exception:
        return -1


# ---------------------------------------------------------------------------
# Cycle-accurate reference model (from the specification)
# ---------------------------------------------------------------------------
class Model:
    def reset(self):
        self.shift = 0  # AUDIT FIX
        self.en = 0
        self.mode = 0
        self.late = 0
        self.div = 4
        self.css = 1
        self.csh = 1
        self.csd = 3
        self.opcode = 0
        self.amode = 0
        self.dummy = 0
        self.dir = 0
        self.poll = 0
        self.addr = 0
        self.len = 0
        self.pollcfg = 0x01000000
        self.inten = 0
        self.done = 0
        self.timeout = 0
        self.err = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.busy = 0
        self.stall = 0
        self.stall_unk = False
        self.dcount = 0
        self.last = 0
        self.count = 0
        self.sck = 0
        self.cs = 1
        self.mosi = 0
        self.s1 = 0
        self.s2 = 0
        self.st = 'IDLE'
        self.fall_ok = 0
        self.fall_at = 0
        self.c_poll = 0
        self.c_dir = 0
        self.c_maxpoll = 0
        self.aborted = False

    def status(self):
        tl = len(self.tx)
        rl = len(self.rx)
        v = self.busy | (self.stall << 1)
        if tl == 8:
            v |= 4
        if tl == 0:
            v |= 8
        if rl == 8:
            v |= 16
        if rl == 0:
            v |= 32
        v |= (tl << 8) | (rl << 12) | (self.dcount << 16)
        return v

    def read(self, paddr):
        reg = (paddr >> 2) & 0x3FF
        if reg == 0:
            return self.en | (self.mode << 1) | (self.late << 2)
        if reg == 1:
            return self.div
        if reg == 2:
            return self.css | (self.csh << 8) | (self.csd << 16)
        if reg == 3:
            return self.opcode | (self.amode << 8) | (self.dummy << 12) | (self.dir << 16) | (self.poll << 17)
        if reg == 4:
            return self.addr
        if reg == 5:
            return self.len
        if reg == 7:
            return self.rx[0] if self.rx else 0
        if reg == 8:
            return self.status()
        if reg == 9:
            return self.pollcfg
        if reg == 10:
            return self.last | (self.count << 8)
        if reg == 11:
            return self.inten
        if reg == 12:
            return self.done | ((1 if self.err else 0) << 1) | (self.timeout << 2)
        if reg == 13:
            return self.err
        if reg == 14:
            return 0x53460102
        return 0

    # ---- engine helpers -------------------------------------------------
    def try_byte(self):
        b = 0
        if self.c_poll:
            ok = True
        elif self.c_dir:
            ok = len(self.tx) > 0
            if ok:
                b = self.tx[0]
                self.tx_pop = True
        else:
            if self.rx_flush_now:
                lvl = 0
            else:
                lvl = len(self.rx)
                if self.rx_push is not None:
                    lvl += 1
                if self.rx_pop_now and self.rx:
                    lvl -= 1
            ok = lvl < 8
        if ok:
            self.st = 'CELL'
            self.in_data = True
            self.bitcnt = 0
            self.shift = 0
            self.txbyte = b
            self.sck = 0
            self.mosi = (b >> 7) & 1
            self.phase = 0
            self.stall = 0
        else:
            self.st = 'PAUSE'
            self.stall = 1
            self.sck = self.cmode

    def next_elem(self):
        if self.hidx < len(self.hbits):
            self.st = 'CELL'
            self.in_data = False
            self.sck = 0
            self.mosi = self.hbits[self.hidx]
            self.hidx += 1
            self.phase = 0
        elif self.bytes_left > 0:
            self.try_byte()
        else:
            self.st = 'HOLD'
            self.sck = self.cmode
            self.hp = self.ccsh + 1

    def rise(self):
        n = self.n
        self.cs = 1
        self.mosi = 0
        self.sck = self.t_mode
        dd = (self.ccsd + 1) * self.cT
        self.fall_ok = n + dd
        self.stall_unk = False
        if self.aborted:
            self.e_err |= 16
            self.busy = 0
            self.st = 'IDLE'
        elif not self.c_poll:
            self.e_done = 1
            self.busy = 0
            self.st = 'IDLE'
        else:
            if ((self.last >> self.c_bit) & 1) == self.c_pol:
                self.e_done = 1
                self.busy = 0
                self.st = 'IDLE'
            elif self.c_maxpoll != 0 and self.count == self.c_maxpoll:
                self.e_to = 1
                self.busy = 0
                self.st = 'IDLE'
            else:
                self.st = 'WAIT'
                self.fall_at = n + max(dd, self.c_interval)

    def tick(self):
        st = self.st
        miso = self.t_miso
        if st == 'SETUP':
            self.hp -= 1
            if self.hp == 0:
                self.next_elem()
        elif st == 'CELL':
            if self.phase == 0:
                self.sck = 1
                self.phase = 1
                if not self.clate:
                    self.shift = ((self.shift << 1) | miso) & 0xFF
            else:
                if self.clate:
                    self.shift = ((self.shift << 1) | miso) & 0xFF
                if self.in_data:
                    self.bitcnt += 1
                    if self.bitcnt == 8:
                        self.dcount = (self.dcount + 1) & 0xFFFF
                        if self.c_poll:
                            self.last = self.shift
                            self.count = (self.count + 1) & 0xFF
                        elif not self.c_dir:
                            self.rx_push = self.shift
                        self.bytes_left -= 1
                        self.in_data = False
                        self.next_elem()
                    else:
                        self.sck = 0
                        self.mosi = (self.txbyte >> (7 - self.bitcnt)) & 1
                        self.phase = 0
                else:
                    self.next_elem()
        elif st == 'PAUSE':
            self.try_byte()
        elif st == 'HOLD':
            self.hp -= 1
            if self.hp == 0:
                self.rise()

    def step(self, psel, pen, pwr, paddr, pwdata, miso):
        self.n += 1
        n = self.n
        acc = bool(psel and pen)
        wr = acc and bool(pwr)
        rd = acc and not pwr
        reg = (paddr >> 2) & 0x3FF
        irq_next = 0
        if (self.done and (self.inten & 1)) or (self.err and (self.inten & 2)) or (self.timeout and (self.inten & 4)):
            irq_next = 1
        self.t_miso = self.s2
        self.s2 = self.s1
        self.s1 = miso
        ctrl_wr = wr and reg == 0
        abort = ctrl_wr and bool((pwdata >> 10) & 1)
        tx_flush = ctrl_wr and (bool((pwdata >> 8) & 1) or abort)
        rx_flush = ctrl_wr and (bool((pwdata >> 9) & 1) or abort)
        tx_push = wr and reg == 6
        rx_pop = rd and reg == 7
        go = wr and reg == 3 and bool((pwdata >> 31) & 1)
        mode0 = self.mode
        self.t_mode = mode0
        self.e_done = 0
        self.e_to = 0
        self.e_err = 0
        self.tx_pop = False
        self.rx_push = None
        self.rx_flush_now = rx_flush
        self.rx_pop_now = rx_pop

        if self.cs == 1:
            self.sck = mode0
        if go and self.busy:
            self.e_err |= 4

        st = self.st
        if st == 'IDLE':
            if go:
                am = (pwdata >> 8) & 3
                if (not self.en) or am == 3:
                    self.e_err |= 8
                else:
                    self.busy = 1
                    self.dcount = 0
                    self.count = 0
                    op = pwdata & 0xFF
                    self.c_dir = (pwdata >> 16) & 1
                    self.c_poll = (pwdata >> 17) & 1
                    dummy = (pwdata >> 12) & 15
                    bits = [(op >> (7 - i)) & 1 for i in range(8)]
                    if am == 1:
                        bits += [(self.addr >> (23 - i)) & 1 for i in range(24)]
                    elif am == 2:
                        bits += [(self.addr >> (31 - i)) & 1 for i in range(32)]
                    bits += [0] * dummy
                    self.hbits = bits
                    self.c_len = self.len
                    self.c_bit = self.pollcfg & 7
                    self.c_pol = (self.pollcfg >> 3) & 1
                    self.c_maxpoll = (self.pollcfg >> 8) & 0xFF
                    self.c_interval = (self.pollcfg >> 16) & 0xFFFF
                    self.st = 'WAIT'
                    self.fall_at = max(n + 1, self.fall_ok)
        elif st == 'WAIT':
            if abort:
                self.busy = 0
                self.e_err |= 16
                self.st = 'IDLE'
            elif n >= self.fall_at:
                self.cs = 0
                self.sck = mode0
                self.cT = self.div + 1
                self.ccss = self.css
                self.ccsh = self.csh
                self.ccsd = self.csd
                self.cmode = mode0
                self.clate = self.late
                self.st = 'SETUP'
                self.hp = self.ccss + 1
                self.tick_cnt = self.cT
                self.aborted = False
                self.hidx = 0
                self.bytes_left = 1 if self.c_poll else self.c_len
                self.in_data = False
        else:
            if abort and st != 'HOLD':
                self.st = 'HOLD'
                self.hp = self.ccsh + 1
                self.tick_cnt = self.cT
                self.sck = self.cmode
                self.aborted = True
                if self.stall:
                    self.stall = 0
                    self.stall_unk = True
            else:
                if abort:
                    self.aborted = True
                self.tick_cnt -= 1
                if self.tick_cnt == 0:
                    self.tick_cnt = self.cT
                    self.tick()

        # TX FIFO
        if tx_push and len(self.tx) == 8:
            self.e_err |= 1
        if tx_flush:
            self.tx = []
        else:
            full = len(self.tx) == 8
            if self.tx_pop:
                self.tx = self.tx[1:]
            if tx_push and not full:
                self.tx = self.tx + [pwdata & 0xFF]
        # RX FIFO
        if rx_pop and len(self.rx) == 0:
            self.e_err |= 2
        if rx_flush:
            self.rx = []
        else:
            emp = len(self.rx) == 0
            fullr = len(self.rx) == 8
            if rx_pop and not emp:
                self.rx = self.rx[1:]
            if self.rx_push is not None and not fullr:
                self.rx = self.rx + [self.rx_push]

        # registers
        clr_done = 0
        clr_to = 0
        clr_err = 0
        if wr:
            if reg == 0:
                self.en = pwdata & 1
                self.mode = (pwdata >> 1) & 1
                self.late = (pwdata >> 2) & 1
            elif reg == 1:
                self.div = pwdata & 0xFF
            elif reg == 2:
                self.css = pwdata & 15
                self.csh = (pwdata >> 8) & 15
                self.csd = (pwdata >> 16) & 15
            elif reg == 3:
                self.opcode = pwdata & 0xFF
                self.amode = (pwdata >> 8) & 3
                self.dummy = (pwdata >> 12) & 15
                self.dir = (pwdata >> 16) & 1
                self.poll = (pwdata >> 17) & 1
            elif reg == 4:
                self.addr = pwdata & 0xFFFFFFFF
            elif reg == 5:
                self.len = pwdata & 0xFFFF
            elif reg == 9:
                self.pollcfg = pwdata & 0xFFFFFF0F
            elif reg == 11:
                self.inten = pwdata & 7
            elif reg == 12:
                clr_done = pwdata & 1
                clr_to = (pwdata >> 2) & 1
            elif reg == 13:
                clr_err = pwdata & 0x1F
        if self.e_done:
            self.done = 1
        elif clr_done:
            self.done = 0
        if self.e_to:
            self.timeout = 1
        elif clr_to:
            self.timeout = 0
        self.err = (self.err & ~clr_err & 0x1F) | self.e_err
        self.irq = irq_next


# ---------------------------------------------------------------------------
# Environment: drives the DUT, steps the model, compares every cycle
# ---------------------------------------------------------------------------
class Env:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.n = 0
        self.m.reset()
        self.rng = random.Random(seed)
        self.miso_p = 0.5
        self.junk = True
        self.cycles = 0
        self.cur_paddr = 0
        self.p_tx = 0.5
        self.p_rx = 0.5

    async def init(self):
        d = self.dut
        cocotb.start_soon(Clock(d.PCLK, CLK_NS, "ns").start())
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        d.PRESETn.value = 0
        await ClockCycles(d.PCLK, 2)
        await FallingEdge(d.PCLK)
        self.cur_paddr = 0
        self.check(0)
        d.PRESETn.value = 1

    def idle_addr(self):
        r = self.rng
        x = r.random()
        if x < 0.30:
            reg = 8
        elif x < 0.40:
            reg = 10
        elif x < 0.50:
            reg = 12
        elif x < 0.58:
            reg = 13
        elif x < 0.68:
            reg = 7
        elif x < 0.95:
            reg = r.randrange(15)
        else:
            reg = r.randrange(15, 1024)
        return (r.getrandbits(20) << 12) | (reg << 2) | r.randrange(4)

    def check(self, paddr):
        d = self.dut
        m = self.m
        got = (sv(d.sck_o), sv(d.cs_n_o), sv(d.mosi_o), sv(d.IRQ), sv(d.PREADY))
        exp = (m.sck, m.cs, m.mosi, m.irq, 1)
        assert got == exp, "pins (sck,cs_n,mosi,irq,pready) got %s exp %s at cycle %d" % (
            str(got), str(exp), self.cycles)
        pr = sv(d.PRDATA)
        ex = m.read(paddr)
        mask = 0xFFFFFFFF
        if m.stall_unk and ((paddr >> 2) & 0x3FF) == 8:
            mask ^= 2
        assert pr >= 0 and (pr & mask) == (ex & mask), "PRDATA addr %08x got %08x exp %08x at cycle %d" % (
            paddr, pr if pr >= 0 else 0xDEADDEAD, ex, self.cycles)
        return pr

    async def cycle(self, psel=0, pen=0, pwr=0, paddr=None, pwdata=None):
        d = self.dut
        r = self.rng
        if paddr is None:
            paddr = self.idle_addr()
            if self.junk and r.random() < 0.12:
                if r.random() < 0.5:
                    psel, pen = 0, 1
                else:
                    psel, pen = 1, 0
                pwr = r.getrandbits(1)
        if pwdata is None:
            pwdata = r.getrandbits(32)
        miso = 1 if r.random() < self.miso_p else 0
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = paddr
        d.PWDATA.value = pwdata
        d.miso_i.value = miso
        await RisingEdge(d.PCLK)
        self.m.step(psel, pen, pwr, paddr, pwdata, miso)
        await FallingEdge(d.PCLK)
        self.cycles += 1
        self.cur_paddr = paddr
        return self.check(paddr)

    async def idle(self, n=1):
        for _ in range(n):
            await self.cycle()

    async def write(self, addr, data, setup=True):
        if setup:
            await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def read(self, addr, setup=True):
        v = None
        if setup:
            v = await self.cycle(1, 0, 0, addr)
        await self.cycle(1, 1, 0, addr)
        return v

    async def sweep(self):
        r = self.rng
        for reg in list(range(16)) + [16, 0x3FF, 0x200, 0x155]:
            await self.cycle(paddr=(r.getrandbits(20) << 12) | (reg << 2) | r.randrange(4))

    async def finish(self, extra=3, service=True, limit=30000):
        m = self.m
        r = self.rng
        k = 0
        while m.busy:
            k += 1
            if k > limit:
                await self.write(CTRL, (m.en | (m.mode << 1) | (m.late << 2)) | ABORT)
                k = 0
                continue
            if service and not m.c_poll:
                if m.c_dir and len(m.tx) < 8 and r.random() < self.p_tx:
                    await self.write(TXDATA, r.getrandbits(8))
                    continue
                if (not m.c_dir) and m.rx and r.random() < self.p_rx:
                    await self.read(RXDATA)
                    continue
            await self.idle(1)
        if extra:
            await self.idle(extra)

    async def drain(self):
        k = 0
        while self.m.rx and k < 10:
            await self.read(RXDATA)
            k += 1

    async def reset(self, high=False, cycles=2):
        d = self.dut
        if high:
            d.PSEL.value = 0
            d.PENABLE.value = 0
            await RisingEdge(d.PCLK)
        d.PRESETn.value = 0
        await ReadOnly()
        self.m.reset()
        self.check(self.cur_paddr)
        await FallingEdge(d.PCLK)
        self.check(self.cur_paddr)
        seq = [(CLKDIV, 0x77), (CMD, 0x800000FF), (TXDATA, 0x5A), (CTRL, 0x7), (INTEN, 7), (RXDATA, 0)]
        for i in range(cycles):
            pa, pd = seq[i % len(seq)]
            d.PSEL.value = 1
            d.PENABLE.value = 1
            d.PWRITE.value = 1 if pa != RXDATA else 0
            d.PADDR.value = pa
            d.PWDATA.value = pd
            d.miso_i.value = 0
            await RisingEdge(d.PCLK)
            await FallingEdge(d.PCLK)
            self.cur_paddr = pa
            self.check(pa)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PRESETn.value = 1


async def new_env(dut, seed):
    env = Env()
    env.setup(dut, seed)
    await env.init()
    return env


# ---------------------------------------------------------------------------
# Directed tests
# ---------------------------------------------------------------------------
@cocotb.test()
async def test_reset_and_registers(dut):
    env = await new_env(dut, 101)
    await env.sweep()
    for a in (CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, TXDATA, RXDATA, STATUS, POLLCFG, POLLSTAT,
              INTEN, INTSTAT, ERRSRC, IDREG, 0x3C):
        env.junk = False
        await env.cycle(paddr=a)
    env.junk = True
    for val in (0xFFFFFFFF, 0, 0xA5A5A5A5, 0x5A5A5A5A, 0x00FF00FF, 0xFF00FF00):
        for a in (CLKDIV, CSTIME, ADDR, LEN, POLLCFG, INTEN):
            await env.write(a, val)
        await env.sweep()
    for val in (0x7FFFFDFF, 0x7FFFFFFF, 0, 0x00021234, 0x00010155, 0x7FFC0C00, 0x0000F2AA):
        await env.write(CMD, val)
        await env.sweep()
    for val in (7, 0xFFFFF8FF, 5, 2, 0xFFFFFFFF, 0, 4, 0xFFFFF8F8, 1):
        await env.write(CTRL, val)
        await env.sweep()
    for a in (RXDATA, STATUS, POLLSTAT, IDREG, 0x3C, 0x40, 0x100, 0xFFC, 0x800, 0x404, 0x80C):
        await env.write(a, 0xFFFFFFFF)
    await env.sweep()
    # RXDATA write is not a read transfer; RXDATA read on empty sets RXUNF
    await env.read(RXDATA)
    await env.sweep()
    await env.write(INTSTAT, 2)
    await env.write(INTEN, 2)
    await env.idle(3)
    await env.write(ERRSRC, 0x1D)
    await env.idle(2)
    await env.write(ERRSRC, 0x02)
    await env.idle(3)
    # aliasing
    await env.write(0xABCDE007, 0x33)
    await env.write(0x00001012, 0xCAFEF00D)
    await env.sweep()
    # TXDATA
    await env.write(TXDATA, 0x1AB)
    await env.write(0x7701A, 0x3C)
    await env.sweep()
    # BADCMD: EN=0
    await env.write(CTRL, 0)
    await env.write(CMD, mkcmd(0x03))
    await env.idle(3)
    await env.write(ERRSRC, 0x08)
    # BADCMD: AMODE=3 with EN=1
    await env.write(CTRL, 1)
    await env.write(CMD, mkcmd(0x03, amode=3))
    await env.idle(3)
    await env.sweep()
    # individual error bits
    for i in range(10):
        await env.write(TXDATA, i)
    await env.read(RXDATA)
    await env.sweep()
    for b in (1, 2, 4, 8, 16):
        await env.write(ERRSRC, 0)
        await env.write(ERRSRC, b)
        await env.cycle(paddr=ERRSRC)
        await env.cycle(paddr=INTSTAT)
    for v in range(8):
        await env.write(INTEN, v)
        await env.idle(2)
    await env.write(CTRL, 1 | TXCLR)
    await env.sweep()
    # real reads of all registers
    for reg in range(16):
        await env.read(reg << 2)
    await env.reset()
    await env.sweep()
    await env.idle(5)


@cocotb.test()
async def test_frames_modes(dut):
    env = await new_env(dut, 202)
    r = env.rng
    m = env.m
    await env.write(INTEN, 1)
    i = 0
    for mode in (0, 1):
        for late in (0, 1):
            for amode in (0, 1, 2):
                for d in (0, 1):
                    await env.write(CTRL, 1 | (mode << 1) | (late << 2))
                    if i > 0:
                        await env.write(CLKDIV, 4 if i % 6 == 0 else (i % 3))
                        await env.write(CSTIME, cst(i % 4, (i * 3) % 5, i % 3))
                    await env.write(ADDR, r.getrandbits(32))
                    nb = 1 + i % 3
                    await env.write(LEN, nb)
                    if d:
                        for _ in range(nb):
                            await env.write(TXDATA, r.getrandbits(8))
                    await env.write(CMD, mkcmd(r.getrandbits(8), amode, dummy=(i % 4), d=d))
                    await env.finish()
                    await env.drain()
                    await env.write(INTSTAT, 1)
                    i += 1
    # fixed patterns for opcode / address
    await env.write(CTRL, 1)
    await env.write(CLKDIV, 0)
    await env.write(CSTIME, cst(0, 0, 0))
    for (op, ad) in ((0x80, 0x80000001), (0x01, 0x00800100), (0xFF, 0xFFFFFFFF), (0x00, 0), (0xAA, 0x55AA33CC)):
        for amode in (0, 1, 2):
            await env.write(ADDR, ad)
            await env.write(LEN, 1)
            await env.write(TXDATA, op ^ 0x5A)
            await env.write(CMD, mkcmd(op, amode, d=1))
            await env.finish()
    # extremes of CSS/CSH/CSD/DUMMY
    await env.write(CSTIME, cst(15, 15, 15))
    await env.write(LEN, 0)
    await env.write(CMD, mkcmd(0x35, 0, dummy=15))
    await env.finish(extra=0)
    await env.write(CMD, mkcmd(0x36, 1, dummy=14), setup=False)
    await env.finish()
    await env.sweep()
    assert m.busy == 0


@cocotb.test()
async def test_abort_sweep_read(dut):
    env = await new_env(dut, 303)
    await env.write(CTRL, 1)
    await env.write(CLKDIV, 1)
    await env.write(CSTIME, cst(1, 1, 1))
    await env.write(LEN, 1)
    await env.write(INTEN, 7)
    for k in range(0, 80):
        await env.write(CMD, mkcmd(0x9F), setup=bool(k & 1))
        await env.idle(k)
        await env.write(CTRL, 1 | ABORT, setup=False)
        if k % 3 == 0:
            await env.write(CMD, mkcmd(0x0B), setup=False)
        elif k % 3 == 1:
            await env.idle(k % 7)
            await env.write(CMD, mkcmd(0x0B), setup=False)
        await env.finish()
        await env.drain()
        if k % 4 == 0:
            await env.write(ERRSRC, 0x1F)
            await env.write(INTSTAT, 5)
    await env.sweep()


@cocotb.test()
async def test_abort_sweep_write_poll(dut):
    env = await new_env(dut, 404)
    await env.write(CTRL, 1 | 2)
    await env.write(CLKDIV, 0)
    await env.write(CSTIME, cst(1, 1, 0))
    await env.write(LEN, 2)
    await env.write(INTEN, 2)
    # write command with one byte: pauses before second byte
    for k in range(0, 48):
        await env.write(TXDATA, 0xC3 ^ k)
        await env.write(CMD, mkcmd(0x02, d=1))
        await env.idle(k)
        await env.write(CTRL, 3 | ABORT, setup=False)
        await env.idle(6)
        await env.finish(service=False, limit=200)
        if k % 5 == 0:
            await env.write(ERRSRC, 0x1F)
    # polling command: never matches (miso 0, POL 1), no limit
    env.miso_p = 0
    await env.write(CSTIME, cst(0, 0, 0))
    await env.write(POLLCFG, mkpoll(0, 1, 0, 5))
    for k in range(0, 82):
        await env.write(CMD, mkcmd(0x05, poll=1))
        await env.idle(k)
        await env.write(CTRL, 3 | ABORT, setup=False)
        await env.idle(4)
        await env.finish(limit=200)
        if k % 5 == 0:
            await env.write(ERRSRC, 0x1F)
    # abort while idle only flushes
    for i in range(3):
        await env.write(TXDATA, i)
    await env.write(CTRL, 1 | ABORT)
    await env.sweep()


@cocotb.test()
async def test_deselect_sweep(dut):
    env = await new_env(dut, 505)
    await env.write(CTRL, 1)
    await env.write(LEN, 0)
    for (div, csd) in ((1, 0), (1, 3), (0, 15), (2, 1)):
        await env.write(CLKDIV, div)
        await env.write(CSTIME, cst(0, 0, csd))
        await env.idle(70)
        t = div + 1
        flen = 18 * t
        dd = (csd + 1) * t
        for j in range(flen - 6, flen + dd + 4):
            await env.write(CMD, mkcmd(0x06))
            changed = (j & 1) == 1
            if changed:
                await env.write(CSTIME, cst(0, 0, (csd + 5) & 15))
                await env.write(CLKDIV, div + 1)
                jj = max(0, j - 4)
            else:
                jj = j
            await env.idle(jj)
            await env.write(CMD, mkcmd(0x04), setup=False)
            await env.finish(extra=0)
            if env.m.err:
                await env.write(ERRSRC, 0x1F)
            if changed:
                await env.write(CSTIME, cst(0, 0, csd))
                await env.write(CLKDIV, div)
            await env.idle(70)
    await env.sweep()


@cocotb.test()
async def test_capture_at_frame_start(dut):
    env = await new_env(dut, 606)
    await env.write(CTRL, 1)
    await env.write(CLKDIV, 1)
    await env.write(CSTIME, cst(1, 1, 1))
    await env.write(LEN, 1)
    variants = [
        (CLKDIV, 0, 1), (CLKDIV, 3, 1),
        (CSTIME, cst(3, 0, 4), cst(1, 1, 1)), (CSTIME, cst(0, 3, 0), cst(1, 1, 1)),
        (CTRL, 3, 1), (CTRL, 5, 1), (CTRL, 7, 1),
    ]
    for (a, v, rest) in variants:
        # first frame after long idle: write lands at the falling edge of cs_n
        await env.idle(12)
        await env.write(CMD, mkcmd(0x3B))
        await env.write(a, v, setup=False)
        await env.finish()
        await env.drain()
        await env.write(a, rest)
        await env.idle(12)
        for j in range(0, 6):
            await env.write(CMD, mkcmd(0x3B))
            await env.finish(extra=0)
            await env.write(CMD, mkcmd(0x6B), setup=False)
            await env.idle(j)
            await env.write(a, v, setup=False)
            await env.finish()
            await env.drain()
            await env.write(a, rest)
            await env.idle(12)
    # sck follows MODE while idle / waiting / mid-frame
    for v in (3, 1, 3, 3, 1, 7, 5, 1):
        await env.write(CTRL, v)
        await env.idle(2)
    await env.write(CSTIME, cst(1, 1, 15))
    await env.write(CMD, mkcmd(0x11))
    for v in (3, 1, 3, 1, 3, 1, 3, 1, 3, 1):
        await env.write(CTRL, v)
        await env.idle(5)
    await env.finish(extra=0)
    await env.write(CMD, mkcmd(0x12), setup=False)
    for v in (3, 1, 3, 1, 3, 1, 3, 1, 3, 1, 3, 1):
        await env.write(CTRL, v)
        await env.idle(3)
    # EN cleared during a command has no effect on it
    await env.write(CTRL, 0)
    await env.finish()
    await env.write(CMD, mkcmd(0x12))
    await env.idle(4)
    await env.sweep()


@cocotb.test()
async def test_w1c_races_and_irq(dut):
    env = await new_env(dut, 707)
    await env.write(CTRL, 1)
    await env.write(CLKDIV, 0)
    await env.write(CSTIME, cst(0, 0, 0))
    await env.write(INTEN, 7)
    await env.write(LEN, 0)
    # DONE
    await env.write(CMD, mkcmd(0x06))
    await env.finish()
    for j in range(0, 26):
        await env.write(CMD, mkcmd(0x06))
        await env.idle(j)
        await env.write(INTSTAT, 1 if j % 5 else 3, setup=False)
        await env.finish()
        await env.idle(2)
    await env.write(INTSTAT, 6)
    await env.idle(3)
    await env.write(INTSTAT, 0)
    await env.idle(2)
    for v in range(8):
        await env.write(INTEN, v)
        await env.idle(2)
    await env.write(INTSTAT, 1)
    await env.write(INTEN, 7)
    # TIMEOUT
    env.miso_p = 0
    await env.write(POLLCFG, mkpoll(2, 1, 1, 3))
    await env.write(CMD, mkcmd(0x05, poll=1))
    await env.finish()
    for j in range(0, 26):
        await env.write(CMD, mkcmd(0x05, poll=1))
        await env.idle(j)
        await env.write(INTSTAT, 4, setup=False)
        await env.finish()
        await env.idle(2)
    await env.write(INTSTAT, 3)
    await env.idle(3)
    for v in range(8):
        await env.write(INTEN, v)
        await env.idle(2)
    await env.write(INTSTAT, 4)
    await env.write(INTEN, 7)
    # ABORTED
    for j in range(0, 10):
        await env.write(CMD, mkcmd(0x06))
        await env.write(CTRL, 1 | ABORT)
        await env.finish()
        await env.write(CMD, mkcmd(0x06))
        await env.write(CTRL, 1 | ABORT)
        await env.idle(j)
        await env.write(ERRSRC, 0x10, setup=False)
        await env.finish()
        await env.idle(2)
    for v in range(8):
        await env.write(INTEN, v)
        await env.idle(2)
    # CMDBUSY
    await env.write(INTEN, 2)
    await env.write(ERRSRC, 0x1F)
    await env.write(CMD, mkcmd(0x06))
    await env.write(CMD, mkcmd(0x77, amode=3, dummy=3, d=1))
    await env.finish()
    await env.sweep()
    await env.write(ERRSRC, 0x1B)
    await env.idle(2)
    await env.write(ERRSRC, 0x04)
    await env.idle(3)
    # polling with random data and DONE
    env.miso_p = 0.5
    for bit in range(8):
        await env.write(POLLCFG, mkpoll(bit, bit & 1, 3, 2))
        await env.write(CMD, mkcmd(0x05, poll=1))
        await env.finish()
        await env.write(INTSTAT, 5)
    await env.sweep()


@cocotb.test()
async def test_backpressure(dut):
    env = await new_env(dut, 808)
    r = env.rng
    await env.write(CTRL, 1)
    await env.write(CLKDIV, 1)
    await env.write(CSTIME, cst(0, 0, 0))
    # TX overflow / RX underflow while idle
    for i in range(11):
        await env.write(TXDATA, 0x10 + i)
        await env.cycle(paddr=STATUS)
    await env.write(CTRL, 1 | TXCLR)
    await env.read(RXDATA)
    await env.sweep()
    await env.write(ERRSRC, 0x1F)
    # read command, no service: fills RX then pauses
    await env.write(LEN, 12)
    await env.write(CMD, mkcmd(0x03, amode=1))
    await env.idle(420)
    for off in range(6):
        await env.read(RXDATA)
        await env.idle(37 + off)
    await env.write(CTRL, 1 | RXCLR)
    await env.idle(50)
    await env.finish()
    await env.drain()
    # continuous back-to-back RXDATA reads during a read command
    await env.write(LEN, 6)
    await env.write(CMD, mkcmd(0x03))
    for i in range(240):
        await env.cycle(1, 1, 0, RXDATA)
    await env.finish()
    await env.write(ERRSRC, 0x1F)
    # starved write command
    await env.write(LEN, 5)
    await env.write(CMD, mkcmd(0x02, d=1))
    await env.idle(60)
    for off in range(5):
        await env.write(TXDATA, r.getrandbits(8))
        await env.idle(40 + off)
    await env.finish()
    # full TX FIFO with continuous pushes while command pops
    for i in range(8):
        await env.write(TXDATA, 0xA0 + i)
    await env.write(LEN, 12)
    await env.write(CMD, mkcmd(0x02, d=1))
    for i in range(330):
        await env.cycle(1, 1, 1, TXDATA, r.getrandbits(8))
    await env.finish()
    await env.write(CTRL, 1 | TXCLR | RXCLR)
    await env.write(ERRSRC, 0x1F)
    # T = 1 from here
    await env.write(CLKDIV, 0)
    # TXCLR / TXDATA write sweep across decision edges
    await env.write(LEN, 3)
    for k in range(0, 40):
        await env.write(TXDATA, 0x81 ^ k)
        await env.write(CMD, mkcmd(0x02, d=1))
        await env.idle(k)
        if k & 1:
            await env.write(CTRL, 1 | TXCLR, setup=False)
        else:
            await env.write(TXDATA, 0x3C ^ k, setup=False)
        await env.idle(5)
        await env.finish()
        await env.write(CTRL, 1 | TXCLR)
    # RXCLR / RXDATA read sweep across the decision edge with a nearly-full RX FIFO
    for op in (0, 1):
        for k in range(27, 40):
            await env.write(CTRL, 1 | RXCLR)
            await env.write(LEN, 7)
            await env.write(CMD, mkcmd(0x03))
            await env.finish(service=False, limit=400)
            await env.write(LEN, 3)
            await env.write(CMD, mkcmd(0x03))
            await env.idle(k)
            if op:
                await env.write(CTRL, 1 | RXCLR, setup=False)
            else:
                await env.read(RXDATA, setup=False)
            await env.idle(4)
            await env.finish()
    await env.sweep()


@cocotb.test()
async def test_polling(dut):
    env = await new_env(dut, 909)
    await env.write(CTRL, 1)
    await env.write(CLKDIV, 0)
    await env.write(CSTIME, cst(0, 0, 0))
    await env.write(INTEN, 5)
    # default POLLCFG (interval 0x100), two reads then timeout cannot happen (MAXPOLL 0): match on 2nd
    env.miso_p = 1
    await env.write(CMD, mkcmd(0x05, poll=1))
    await env.idle(150)
    env.miso_p = 0
    await env.finish(limit=1500)
    await env.write(INTSTAT, 5)
    # immediate match, each polarity
    env.miso_p = 1
    await env.write(POLLCFG, mkpoll(3, 1, 0, 0))
    await env.write(CMD, mkcmd(0x05, poll=1))
    await env.finish()
    env.miso_p = 0
    await env.write(POLLCFG, mkpoll(7, 0, 1, 0))
    await env.write(CMD, mkcmd(0x05, poll=1))
    await env.finish()
    await env.sweep()
    # timeout after 3 reads, interval 20
    await env.write(POLLCFG, mkpoll(0, 1, 3, 20))
    await env.write(CMD, mkcmd(0x05, poll=1))
    await env.idle(10)
    await env.write(POLLCFG, mkpoll(0, 0, 1, 1))   # no effect on the running command
    await env.write(LEN, 9)
    await env.finish()
    await env.sweep()
    await env.write(INTSTAT, 5)
    # interval smaller than the deselect time, with per-frame recapture
    await env.write(CLKDIV, 1)
    await env.write(CSTIME, cst(1, 0, 5))
    await env.write(POLLCFG, mkpoll(1, 1, 4, 5))
    await env.write(CMD, mkcmd(0x05, amode=1, dummy=2, d=1, poll=1))
    await env.write(TXDATA, 0x99)
    await env.idle(60)
    await env.write(CLKDIV, 0)
    await env.write(CTRL, 7)
    await env.idle(100)
    await env.write(CSTIME, cst(0, 2, 0))
    await env.write(CTRL, 1)
    await env.finish()
    await env.sweep()
    await env.write(CTRL, 1 | TXCLR)
    await env.write(INTSTAT, 5)
    # interval sweep around D
    await env.write(CLKDIV, 1)
    await env.write(CSTIME, cst(0, 0, 2))
    for iv in range(0, 10):
        await env.write(POLLCFG, mkpoll(4, 1, 2, iv))
        await env.write(CMD, mkcmd(0x05, poll=1))
        await env.finish()
    # random data, every bit, both lates
    env.miso_p = 0.5
    await env.write(CLKDIV, 0)
    for i in range(48):
        await env.write(CTRL, 1 | ((i & 1) << 2) | (((i >> 1) & 1) << 1))
        await env.write(POLLCFG, mkpoll(i % 8, (i // 8) & 1, 1 + i % 4, i % 5))
        await env.write(CMD, mkcmd(0x05 + i, poll=1, d=i & 1))
        await env.finish(extra=1)
        if i % 3 == 0:
            await env.write(INTSTAT, 5)
    # COUNT wraps with MAXPOLL = 0
    env.miso_p = 0
    await env.write(CTRL, 1)
    await env.write(CSTIME, cst(0, 0, 0))
    await env.write(POLLCFG, mkpoll(5, 1, 0, 0))
    await env.write(CMD, mkcmd(0x05, poll=1))
    await env.idle(5100)
    env.miso_p = 1
    await env.finish(limit=500)
    await env.sweep()


@cocotb.test()
async def test_long_transfers(dut):
    env = await new_env(dut, 1010)
    env.p_rx = 1.0
    env.p_tx = 1.0
    await env.write(CTRL, 1 | 4)
    await env.write(CLKDIV, 0)
    await env.write(CSTIME, cst(0, 0, 0))
    await env.write(LEN, 0xFFFF0104)
    await env.write(CMD, mkcmd(0x0B, amode=2, dummy=1))
    await env.finish(limit=40000)
    await env.drain()
    await env.sweep()
    await env.write(CTRL, 1)
    await env.write(LEN, 0x0102)
    await env.write(CMD, mkcmd(0x02, amode=1, d=1))
    await env.finish(limit=40000)
    await env.sweep()
    # LEN = 0 write command leaves TX FIFO alone
    await env.write(TXDATA, 0x42)
    await env.write(LEN, 0)
    await env.write(CMD, mkcmd(0x02, d=1))
    await env.finish()
    await env.sweep()


@cocotb.test()
async def test_div255(dut):
    env = await new_env(dut, 1111)
    await env.write(CTRL, 1)
    await env.write(CLKDIV, 0xFFFFFFFF)
    await env.write(CSTIME, cst(0, 0, 0))
    await env.write(LEN, 0)
    await env.write(CMD, mkcmd(0xA5))
    await env.finish(extra=0, limit=6000)
    await env.write(CMD, mkcmd(0x5A), setup=False)
    await env.idle(300)
    await env.write(CTRL, 1 | ABORT)
    await env.finish(limit=1000)
    await env.sweep()


@cocotb.test()
async def test_reset_midflight(dut):
    env = await new_env(dut, 1212)
    await env.write(CTRL, 7)
    await env.write(INTEN, 7)
    for i in range(3):
        await env.write(TXDATA, 0x60 + i)
    await env.write(ADDR, 0xFFFFFFFF)
    await env.write(LEN, 4)
    await env.write(CMD, mkcmd(0xFF, amode=1))
    await env.idle(47)
    await env.reset()
    await env.sweep()
    await env.write(CTRL, 1)
    await env.write(CLKDIV, 0)
    await env.write(LEN, 2)
    await env.write(CMD, mkcmd(0xF2, d=1))
    await env.idle(60)
    await env.reset(high=True, cycles=4)
    await env.sweep()
    await env.write(CTRL, 1)
    await env.write(LEN, 2)
    await env.write(CMD, mkcmd(0x03))
    await env.finish(service=False)
    await env.read(RXDATA)
    await env.write(CMD, mkcmd(0x03, amode=3))
    await env.idle(3)
    await env.reset(high=True, cycles=1)
    await env.sweep()
    # deselect history is cleared by reset
    await env.write(CTRL, 3)
    await env.write(CSTIME, cst(0, 0, 15))
    await env.write(CLKDIV, 3)
    await env.write(LEN, 0)
    await env.write(CMD, mkcmd(0x06))
    await env.finish(extra=0)
    await env.reset(cycles=1)
    await env.write(CTRL, 1)
    await env.write(CMD, mkcmd(0x06))
    await env.finish()
    # reset during poll wait
    env.miso_p = 0
    await env.write(POLLCFG, mkpoll(0, 1, 0, 50))
    await env.write(CLKDIV, 0)
    await env.write(CMD, mkcmd(0x05, poll=1))
    await env.idle(60)
    await env.reset(cycles=6)
    await env.sweep()
    await env.idle(10)


# ---------------------------------------------------------------------------
# Constrained random tests
# ---------------------------------------------------------------------------
OPS = ['idle', 'div', 'cst', 'ctrl', 'len', 'addr', 'pollcfg', 'go', 'tx', 'rx',
       'inten', 'intclr', 'errclr', 'ro', 'reset']
WTS = [20, 3, 3, 6, 4, 2, 4, 10, 8, 8, 2, 3, 3, 1, 0.15]


async def random_run(dut, seed, ncyc, divs, p_poll, lens):
    env = await new_env(dut, seed)
    r = env.rng
    m = env.m

    def al(a):
        if r.random() < 0.3:
            return (r.getrandbits(20) << 12) | a | r.randrange(4)
        return a

    await env.write(CTRL, 1)
    await env.write(CLKDIV, r.choice(divs))
    last_go = env.cycles
    while env.cycles < ncyc:
        if r.random() < 0.03:
            env.miso_p = r.choice([0, 1, 0.5, 0.5, 0.2, 0.8])
        su = r.random() > 0.15
        wr_busy = m.busy and (not m.c_poll) and m.c_dir
        rd_busy = m.busy and (not m.c_poll) and (not m.c_dir)
        if not m.busy:
            last_go = env.cycles
        if m.busy and env.cycles - last_go > 1500:
            await env.write(CTRL, m.en | (m.mode << 1) | (m.late << 2) | ABORT)
            last_go = env.cycles
            continue
        if wr_busy and not m.tx and r.random() < 0.6:
            op = 'tx'
        elif rd_busy and len(m.rx) >= 6 and r.random() < 0.6:
            op = 'rx'
        elif (not m.busy) and r.random() < 0.35:
            op = 'go'
        else:
            op = r.choices(OPS, weights=WTS)[0]

        if op == 'idle':
            await env.idle(r.randint(1, 20))
        elif op == 'div':
            await env.write(al(CLKDIV), r.choice(divs) | (r.getrandbits(24) << 8), su)
        elif op == 'cst':
            f = []
            for _ in range(3):
                if r.random() < 0.1:
                    f.append(r.randrange(16))
                else:
                    f.append(r.choice([0, 0, 1, 1, 2, 3]))
            g = r.getrandbits(32) & 0xFFF0F0F0
            await env.write(al(CSTIME), cst(f[0], f[1], f[2]) | g, su)
        elif op == 'ctrl':
            en = 1 if r.random() < 0.92 else 0
            mode = m.mode if r.random() < 0.5 else r.getrandbits(1)
            late = m.late if r.random() < 0.5 else r.getrandbits(1)
            v = en | (mode << 1) | (late << 2) | (r.getrandbits(32) & 0xFFFFF8F8)
            if r.random() < 0.1:
                v |= TXCLR
            if r.random() < 0.1:
                v |= RXCLR
            if r.random() < 0.12:
                v |= ABORT
            await env.write(al(CTRL), v, su)
        elif op == 'len':
            await env.write(al(LEN), r.choice(lens) | (r.getrandbits(16) << 16), su)
        elif op == 'addr':
            await env.write(al(ADDR), r.getrandbits(32), su)
        elif op == 'pollcfg':
            v = mkpoll(r.randrange(8), r.getrandbits(1), r.choice([0, 1, 2, 3, 4]), r.randint(0, 30))
            v |= r.getrandbits(4) << 4
            await env.write(al(POLLCFG), v, su)
        elif op == 'go':
            amode = 3 if r.random() < 0.06 else r.choice([0, 0, 1, 2])
            dummy = r.choice([0, 0, 0, 1, 2, 3, 7, 15])
            poll = 1 if r.random() < p_poll else 0
            go = 1 if r.random() < 0.9 else 0
            v = mkcmd(r.getrandbits(8), amode, dummy, r.getrandbits(1), poll, go)
            v |= r.getrandbits(32) & 0x7FFC0C00
            await env.write(al(CMD), v, su)
        elif op == 'tx':
            for _ in range(r.randint(1, 10)):
                await env.write(al(TXDATA), r.getrandbits(32), r.random() > 0.15)
        elif op == 'rx':
            for _ in range(r.randint(1, 10)):
                await env.read(al(RXDATA), r.random() > 0.15)
        elif op == 'inten':
            await env.write(al(INTEN), r.getrandbits(32), su)
        elif op == 'intclr':
            await env.write(al(INTSTAT), r.getrandbits(3) | (r.getrandbits(29) << 3), su)
        elif op == 'errclr':
            await env.write(al(ERRSRC), r.getrandbits(5) | (r.getrandbits(27) << 5), su)
        elif op == 'ro':
            a = r.choice([RXDATA, STATUS, POLLSTAT, IDREG, 0x3C, r.randrange(15, 1024) << 2])
            await env.write(al(a), r.getrandbits(32), su)
        elif op == 'reset':
            await env.reset(high=r.random() < 0.5, cycles=r.randint(1, 4))
            await env.write(CTRL, 1 | (r.getrandbits(2) << 1))
            await env.write(CLKDIV, r.choice(divs))
    await env.finish(limit=3000)
    await env.sweep()


@cocotb.test()
async def test_random_t1(dut):
    await random_run(dut, 9001, 11000, [0], 0.2, [0, 1, 1, 2, 3, 5, 9, 12, 17])


@cocotb.test()
async def test_random_mixed(dut):
    await random_run(dut, 9002, 11000, [0, 0, 0, 1, 1, 2, 3], 0.2, [0, 1, 1, 2, 3, 5, 9, 12])


@cocotb.test()
async def test_random_t2(dut):
    await random_run(dut, 9003, 11000, [1, 1, 0, 2], 0.15, [0, 1, 2, 3, 4, 10, 11])


@cocotb.test()
async def test_random_poll_heavy(dut):
    await random_run(dut, 9004, 11000, [0, 0, 1], 0.6, [0, 1, 2, 3])


@cocotb.test()
async def test_random_long_data(dut):
    await random_run(dut, 9005, 11000, [0, 0, 1], 0.1, [8, 9, 10, 12, 16, 20, 30])
