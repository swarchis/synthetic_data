import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

CLK_NS = 20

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
IDR = 0x38

GO = 1 << 31
DIRW = 1 << 16
POLL = 1 << 17

ALL = [CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, TXDATA, RXDATA, STATUS, POLLCFG,
       POLLSTAT, INTEN, INTSTAT, ERRSRC, IDR]
UNMAPPED = [0x3C, 0x40, 0x60, 0x78, 0xB8, 0x138, 0x238, 0x438, 0x838, 0xFFC, 0x820, 0x7FC]
IDLE_ADDRS = UNMAPPED + [STATUS, STATUS, IDR]
SWEEP = [STATUS, POLLSTAT, INTSTAT, ERRSRC, RXDATA]
ROT = [CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, TXDATA, POLLCFG, INTEN, IDR]
LIGHT = [STATUS, POLLSTAT, INTSTAT, ERRSRC]


def val(h):
    try:
        return int(h.value)
    except Exception:
        return -1


class Model:
    t = 0
    in_reset = False

    def reset(self):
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
        self.pbit = 0
        self.ppol = 0
        self.maxpoll = 0
        self.interval = 0x0100
        self.inten = 0
        self.done = 0
        self.timeout = 0
        self.err = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.busy = 0
        self.stall = 0
        self.stall_x = False
        self.dcount = 0
        self.last = 0
        self.count = 0
        self.sck = 0
        self.cs = 1
        self.mosi = 0
        self.s1 = 0
        self.s2 = 0
        self.state = 'IDLE'
        self.min_fall = 0
        self.safe_at = 0
        self.fall_at = 0
        self.phase = 'H'
        self.hp = 0
        self.tick_at = -1
        self.T = 1
        self.k_css = 0
        self.k_csh = 0
        self.k_csd = 0
        self.k_mode = 0
        self.k_late = 0
        self.aborted = False
        self.hdr = []
        self.hdr_pos = 0
        self.bytes_left = 0
        self.in_data = False
        self.bitidx = 0
        self.cur = 0
        self.shift = 0
        self.c_dir = 0
        self.c_poll = 0
        self.c_len = 0
        self.c_bit = 0
        self.c_pol = 0
        self.c_max = 0
        self.c_int = 0
        self.x_um = 0
        self.x_txl = 0
        self.x_rxl = 0
        self.x_rx_read = False
        self.x_rxclr = False
        self.x_tx_pop = False
        self.x_rx_push = None
        self.x_set_err = 0
        self.x_set_done = 0
        self.x_set_to = 0

    def read(self, paddr):
        idx = (paddr >> 2) & 0x3FF
        if idx == 0:
            return self.en | (self.mode << 1) | (self.late << 2)
        if idx == 1:
            return self.div
        if idx == 2:
            return self.css | (self.csh << 8) | (self.csd << 16)
        if idx == 3:
            return (self.opcode | (self.amode << 8) | (self.dummy << 12)
                    | (self.dir << 16) | (self.poll << 17))
        if idx == 4:
            return self.addr
        if idx == 5:
            return self.len
        if idx == 7:
            return self.rx[0] if self.rx else 0
        if idx == 8:
            tl = len(self.tx)
            rl = len(self.rx)
            v = self.busy | (self.stall << 1)
            if tl == 8:
                v |= 4
            if tl == 0:
                v |= 8
            if rl == 8:
                v |= 0x10
            if rl == 0:
                v |= 0x20
            v |= (tl << 8) | (rl << 12) | (self.dcount << 16)
            return v
        if idx == 9:
            return self.pbit | (self.ppol << 3) | (self.maxpoll << 8) | (self.interval << 16)
        if idx == 10:
            return self.last | (self.count << 8)
        if idx == 11:
            return self.inten
        if idx == 12:
            return self.done | ((1 if self.err else 0) << 1) | (self.timeout << 2)
        if idx == 13:
            return self.err
        if idx == 14:
            return 0x53460102
        return 0

    def start_cell(self, bit):
        self.sck = 0
        self.mosi = bit
        self.phase = 'A'

    def next_item(self):
        self.in_data = False
        if self.hdr_pos < len(self.hdr):
            b = self.hdr[self.hdr_pos]
            self.hdr_pos += 1
            self.start_cell(b)
            return
        if self.bytes_left > 0:
            ok = True
            byte = 0
            if self.c_poll:
                pass
            elif self.c_dir:
                ok = self.x_txl > 0
                if ok:
                    byte = self.tx[0]
                    self.x_tx_pop = True
            else:
                if self.x_rxclr:
                    post = 0
                else:
                    post = self.x_rxl
                    if self.x_rx_push is not None and self.x_rxl < 8:
                        post += 1
                    if self.x_rx_read and self.x_rxl > 0:
                        post -= 1
                ok = post < 8
            if ok:
                self.stall = 0
                self.in_data = True
                self.bitidx = 0
                self.cur = byte
                self.start_cell((byte >> 7) & 1)
            else:
                self.phase = 'P'
                self.stall = 1
                self.sck = self.k_mode
        else:
            self.phase = 'H'
            self.hp = self.k_csh + 1
            self.sck = self.k_mode

    def rise(self, E):
        self.cs = 1
        self.sck = self.mode
        self.mosi = 0
        self.stall_x = False
        D = (self.k_csd + 1) * self.T
        self.min_fall = E + D
        if self.aborted:
            self.busy = 0
            self.x_set_err |= 16
            self.state = 'IDLE'
        elif not self.c_poll:
            self.busy = 0
            self.x_set_done = 1
            self.state = 'IDLE'
        else:
            if ((self.last >> self.c_bit) & 1) == self.c_pol:
                self.busy = 0
                self.x_set_done = 1
                self.state = 'IDLE'
            elif self.c_max != 0 and self.count == self.c_max:
                self.busy = 0
                self.x_set_to = 1
                self.state = 'IDLE'
            else:
                self.state = 'WAIT'
                self.fall_at = E + max(D, self.c_int)

    def tick(self, E):
        ph = self.phase
        if ph == 'S':
            self.hp -= 1
            if self.hp == 0:
                self.next_item()
        elif ph == 'A':
            self.sck = 1
            if not self.k_late:
                self.shift = ((self.shift << 1) | self.x_um) & 0xFF
            self.phase = 'B'
        elif ph == 'B':
            if self.k_late:
                self.shift = ((self.shift << 1) | self.x_um) & 0xFF
            if self.in_data:
                self.bitidx += 1
                if self.bitidx == 8:
                    self.dcount = (self.dcount + 1) & 0xFFFF
                    if self.c_poll:
                        self.last = self.shift
                        self.count = (self.count + 1) & 0xFF
                    elif not self.c_dir:
                        self.x_rx_push = self.shift
                    self.bytes_left -= 1
                    self.next_item()
                else:
                    self.start_cell((self.cur >> (7 - self.bitidx)) & 1)
            else:
                self.next_item()
        elif ph == 'P':
            self.next_item()
        else:
            self.hp -= 1
            if self.hp == 0:
                self.rise(E)

    def step(self, psel, pen, pwr, paddr, pwdata, miso):
        E = self.t
        self.t += 1
        if self.in_reset:
            self.reset()
            return
        wr = bool(psel and pen and pwr)
        rd = bool(psel and pen and not pwr)
        idx = (paddr >> 2) & 0x3FF
        pw = pwdata & 0xFFFFFFFF
        intstat = self.done | ((1 if self.err else 0) << 1) | (self.timeout << 2)
        new_irq = 1 if (intstat & self.inten) else 0
        txl = len(self.tx)
        rxl = len(self.rx)
        tx_write = wr and idx == 6
        rx_read = rd and idx == 7
        ctrl_w = wr and idx == 0
        txclr = bool(ctrl_w and (pw >> 8) & 1)
        rxclr = bool(ctrl_w and (pw >> 9) & 1)
        abort = bool(ctrl_w and (pw >> 10) & 1)
        go = bool(wr and idx == 3 and (pw >> 31) & 1)
        busy_pre = self.busy
        self.x_um = self.s2
        self.x_txl = txl
        self.x_rxl = rxl
        self.x_rx_read = rx_read
        self.x_rxclr = rxclr
        self.x_tx_pop = False
        self.x_rx_push = None
        self.x_set_err = 0
        self.x_set_done = 0
        self.x_set_to = 0

        if self.cs == 1:
            self.sck = self.mode
            if self.state == 'WAIT':
                if abort:
                    self.state = 'IDLE'
                    self.busy = 0
                    self.x_set_err |= 16
                    self.safe_at = max(self.safe_at, self.fall_at)
                elif E >= self.fall_at:
                    self.cs = 0
                    self.T = self.div + 1
                    self.k_css = self.css
                    self.k_csh = self.csh
                    self.k_csd = self.csd
                    self.k_mode = self.mode
                    self.k_late = self.late
                    self.phase = 'S'
                    self.hp = self.css + 1
                    self.tick_at = E + self.T
                    self.aborted = False
                    self.hdr_pos = 0
                    self.bytes_left = 1 if self.c_poll else self.c_len
                    self.in_data = False
                    self.state = 'FRAME'
        else:
            if abort and self.phase != 'H':
                if self.stall:
                    self.stall_x = True
                self.stall = 0
                self.phase = 'H'
                self.hp = self.k_csh + 1
                self.sck = self.k_mode
                self.tick_at = E + self.T
                self.aborted = True
            else:
                if abort:
                    self.aborted = True
                if E == self.tick_at:
                    self.tick_at += self.T
                    self.tick(E)

        if go:
            if busy_pre:
                self.x_set_err |= 4
            elif (not self.en) or ((pw >> 8) & 3) == 3:
                self.x_set_err |= 8
            else:
                self.busy = 1
                self.dcount = 0
                self.count = 0
                op = pw & 0xFF
                am = (pw >> 8) & 3
                du = (pw >> 12) & 0xF
                hdr = [(op >> (7 - i)) & 1 for i in range(8)]
                if am == 1:
                    hdr += [(self.addr >> (23 - i)) & 1 for i in range(24)]
                elif am == 2:
                    hdr += [(self.addr >> (31 - i)) & 1 for i in range(32)]
                hdr += [0] * du
                self.hdr = hdr
                self.c_dir = (pw >> 16) & 1
                self.c_poll = (pw >> 17) & 1
                self.c_len = self.len
                self.c_bit = self.pbit
                self.c_pol = self.ppol
                self.c_max = self.maxpoll
                self.c_int = self.interval
                self.state = 'WAIT'
                self.fall_at = max(E + 1, self.min_fall)

        # FIFOs
        if tx_write and txl == 8:
            self.x_set_err |= 1
        if self.x_tx_pop:
            self.tx.pop(0)
        if tx_write and txl < 8:
            self.tx.append(pw & 0xFF)
        if txclr or abort:
            self.tx = []
        if rx_read:
            if rxl == 0:
                self.x_set_err |= 2
            else:
                self.rx.pop(0)
        if self.x_rx_push is not None and rxl < 8:
            self.rx.append(self.x_rx_push)
        if rxclr or abort:
            self.rx = []

        # registers
        if wr:
            if idx == 0:
                self.en = pw & 1
                self.mode = (pw >> 1) & 1
                self.late = (pw >> 2) & 1
            elif idx == 1:
                self.div = pw & 0xFF
            elif idx == 2:
                self.css = pw & 0xF
                self.csh = (pw >> 8) & 0xF
                self.csd = (pw >> 16) & 0xF
            elif idx == 3:
                self.opcode = pw & 0xFF
                self.amode = (pw >> 8) & 3
                self.dummy = (pw >> 12) & 0xF
                self.dir = (pw >> 16) & 1
                self.poll = (pw >> 17) & 1
            elif idx == 4:
                self.addr = pw
            elif idx == 5:
                self.len = pw & 0xFFFF
            elif idx == 9:
                self.pbit = pw & 7
                self.ppol = (pw >> 3) & 1
                self.maxpoll = (pw >> 8) & 0xFF
                self.interval = (pw >> 16) & 0xFFFF
            elif idx == 11:
                self.inten = pw & 7
            elif idx == 12:
                if pw & 1:
                    self.done = 0
                if pw & 4:
                    self.timeout = 0
            elif idx == 13:
                self.err &= ~(pw & 0x1F)
        if self.x_set_done:
            self.done = 1
        if self.x_set_to:
            self.timeout = 1
        self.err |= self.x_set_err
        self.irq = new_irq
        self.s2 = self.s1
        self.s1 = miso


class TB:
    def al(self, a):
        return a | (self.rng.getrandbits(20) << 12) | self.rng.getrandbits(2)

    def check_pr(self, addr):
        m = self.m
        exp = m.read(addr)
        got = val(self.dut.PRDATA)
        if m.stall_x and ((addr >> 2) & 0x3FF) == 8 and got >= 0:
            got &= ~2
            exp &= ~2
        assert got == exp, "cycle %d: PRDATA @0x%x got 0x%x exp 0x%x" % (self.ncyc, addr, got, exp)

    def check(self, addr):
        d = self.dut
        m = self.m
        got = (val(d.cs_n_o), val(d.sck_o), val(d.mosi_o), val(d.IRQ), val(d.PREADY))
        exp = (m.cs, m.sck, m.mosi, m.irq, 1)
        assert got == exp, "cycle %d: cs/sck/mosi/irq/pready got %s exp %s" % (self.ncyc, got, exp)
        self.check_pr(addr)

    async def cycle(self, psel=0, pen=0, pwr=0, addr=None, wdata=0, rst=None):
        d = self.dut
        m = self.m
        r = self.rng
        await FallingEdge(d.PCLK)
        if rst is not None:
            d.PRESETn.value = rst
            if rst == 0:
                m.reset()
                m.in_reset = True
            else:
                m.in_reset = False
        if addr is None:
            if self.light:
                addr = LIGHT[self.ncyc % len(LIGHT)]
            else:
                addr = self.al(r.choice(IDLE_ADDRS))
        if m.in_reset:
            miso = 0
        elif self.miso == 'rand':
            miso = r.getrandbits(1)
        else:
            miso = self.miso
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = wdata
        d.miso_i.value = miso
        self.cur_addr = addr
        await Timer(1, "ns")
        self.check(addr)
        if not self.light:
            for a in SWEEP:
                aa = self.al(a)
                d.PADDR.value = aa
                await Timer(1, "ns")
                self.check_pr(aa)
            aa = self.al(ROT[self.ncyc % len(ROT)])
            d.PADDR.value = aa
            await Timer(1, "ns")
            self.check_pr(aa)
            d.PADDR.value = addr
        m.step(psel, pen, pwr, addr, wdata, miso)
        self.ncyc += 1

    async def idle(self, n=1):
        for _ in range(n):
            await self.cycle()

    async def wr(self, addr, data):
        a = self.al(addr)
        await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)

    async def wr1(self, addr, data):
        a = self.al(addr)
        await self.cycle(1, 1, 1, a, data)

    async def rd(self, addr):
        a = self.al(addr)
        await self.cycle(1, 0, 0, a)
        v = self.m.read(a)
        await self.cycle(1, 1, 0, a)
        return v

    async def rd1(self, addr):
        a = self.al(addr)
        await self.cycle(1, 1, 0, a)

    async def until(self, pred, limit=20000):
        n = 0
        while (not pred(self.m)) and n < limit:
            await self.cycle()
            n += 1
        return pred(self.m)

    async def go(self, word):
        m = self.m
        if not m.busy:
            while m.t < m.safe_at:
                await self.cycle()
        await self.wr(CMD, word | GO)

    async def finish(self, limit=30000):
        m = self.m
        n = 0
        while m.busy:
            n += 1
            if n > limit:
                await self.wr(CTRL, 0x401)
                continue
            if m.stall and m.c_dir and not m.tx:
                await self.wr(TXDATA, self.rng.getrandbits(8))
            elif m.stall and (not m.c_dir) and len(m.rx) == 8:
                await self.rd(RXDATA)
            else:
                await self.cycle()

    async def drain(self):
        n = 0
        while self.m.rx and n < 20:
            await self.rd(RXDATA)
            n += 1

    async def cfg(self, div, css, csh, csd, mode=0, late=0, en=1):
        await self.wr(CTRL, en | (mode << 1) | (late << 2))
        await self.wr(CLKDIV, div)
        await self.wr(CSTIME, css | (csh << 8) | (csd << 16))

    async def async_reset(self, ops=()):
        self.dut.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.m.in_reset = True
        self.check(self.cur_addr)
        await self.cycle()
        for (a, w, dta) in ops:
            await self.cycle(1, 1, w, a, dta)
        await self.cycle()
        await self.cycle(rst=1)


async def init(dut, seed, miso='rand'):
    tb = TB()
    tb.dut = dut
    tb.m = Model()
    tb.rng = random.Random(seed)
    tb.miso = miso
    tb.light = False
    tb.ncyc = 0
    tb.cur_addr = 0
    tb.m.reset()
    tb.m.in_reset = True
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await tb.cycle()
    await tb.cycle()
    await tb.cycle(rst=1)
    await tb.cycle()
    return tb


async def run_cmd(tb, word, addr=0, length=0, ntx=0):
    r = tb.rng
    await tb.wr(ADDR, addr)
    await tb.wr(LEN, length)
    for _ in range(ntx):
        await tb.wr(TXDATA, r.getrandbits(8))
    await tb.go(word)
    await tb.finish()
    await tb.idle(r.randint(0, 3))
    await tb.drain()


def p_fall(m):
    return m.state == 'WAIT' and m.cs == 1 and m.fall_at <= m.t


def p_rise(m):
    return m.cs == 0 and m.phase == 'H' and m.hp == 1 and m.tick_at == m.t


def p_dec(j):
    def f(m):
        return (m.cs == 0 and m.phase == 'B' and m.hdr_pos == len(m.hdr)
                and ((not m.in_data) or m.bitidx == 7)
                and m.bytes_left > (1 if m.in_data else 0)
                and m.tick_at - m.t == j)
    return f


def p_bend(j):
    def f(m):
        return (m.cs == 0 and m.phase == 'B' and m.in_data and m.bitidx == 7
                and m.tick_at - m.t == j)
    return f


def p_pause(j):
    def f(m):
        return m.cs == 0 and m.phase == 'P' and m.tick_at - m.t == j
    return f


# ---------------------------------------------------------------- tests

@cocotb.test()
async def test_reg_access(dut):
    tb = await init(dut, 11)
    r = tb.rng
    await tb.idle(3)
    for a in ALL:
        if a != RXDATA:
            await tb.rd(a)
    for a in UNMAPPED:
        await tb.rd(a)
    for a in (STATUS, POLLSTAT, IDR, 0x3C, 0xFFC, 0x40, 0x800, 0x438, RXDATA):
        await tb.wr(a, 0xFFFFFFFF)
        await tb.idle(1)
    for a in (CLKDIV, CSTIME, ADDR, LEN, POLLCFG, INTEN, CMD, CTRL):
        for b in range(32):
            await tb.wr(a, 1 << b)
            await tb.rd(a)
        await tb.finish()
    pats = [0xFFFFFFFF, 0xA5A5A5A5, 0x5A5A5A5A, 0, r.getrandbits(32), r.getrandbits(32),
            r.getrandbits(32), 0xFFFFFFFF, 0]
    for p in pats:
        for a in (CLKDIV, CSTIME, ADDR, LEN, POLLCFG, INTEN, CMD, CTRL):
            v = p
            if a == CMD and p != 0xFFFFFFFF:
                v = p & ~GO
            await tb.wr(a, v)
            await tb.rd(a)
        await tb.finish()
    await tb.wr(ERRSRC, 0x1F)
    await tb.wr(CTRL, 1)
    await tb.wr(TXDATA, 0x3C)
    for (ps, pe) in ((0, 1), (1, 0), (0, 0)):
        await tb.cycle(ps, pe, 1, TXDATA, 0x5A)
        await tb.cycle(ps, pe, 1, CMD, GO | 0x9F)
        await tb.cycle(ps, pe, 0, RXDATA)
        await tb.cycle(ps, pe, 1, CTRL, 0x707)
        await tb.cycle(ps, pe, 1, ERRSRC, 0x1F)
        await tb.cycle(ps, pe, 1, CLKDIV, 0x77)
        await tb.cycle(ps, pe, 1, INTEN, 0x7)
        await tb.idle(2)
    await tb.idle(4)


@cocotb.test()
async def test_errors_irq(dut):
    tb = await init(dut, 12)
    await tb.wr(CTRL, 0)
    await tb.go(0x05)                     # BADCMD (EN=0)
    for i in range(8):
        await tb.wr(INTEN, i)
        await tb.idle(2)
    await tb.wr(INTEN, 2)
    await tb.wr(ERRSRC, 0x17)
    await tb.idle(2)
    await tb.wr(ERRSRC, 0x08)
    await tb.idle(3)
    await tb.wr(CTRL, 1)
    await tb.go(0x305)                    # BADCMD (AMODE=3)
    await tb.wr(INTSTAT, 7)
    await tb.rd(INTSTAT)
    await tb.rd(RXDATA)                   # RXUNF
    for i in range(10):
        await tb.wr(TXDATA, 0x10 + i)     # TXOVF twice
    await tb.wr(ERRSRC, 0)
    for b in range(5):
        await tb.wr(ERRSRC, 1 << b)
        await tb.rd(INTSTAT)
        await tb.idle(1)
    await tb.wr(LEN, 1)
    await tb.go(0x9F)
    await tb.idle(3)
    await tb.go(0x9F)                     # CMDBUSY
    await tb.go(0x39F)                    # CMDBUSY (not BADCMD)
    await tb.idle(5)
    await tb.wr(ERRSRC, 4)
    await tb.wr(CTRL, 0x401)              # abort
    await tb.finish()
    await tb.idle(4)
    await tb.rd(ERRSRC)
    await tb.wr(INTEN, 7)
    await tb.wr(ERRSRC, 0x10)
    await tb.idle(3)
    await tb.wr(LEN, 0)
    await tb.go(0x06)
    await tb.finish()
    await tb.idle(4)
    await tb.wr(INTEN, 6)
    await tb.idle(2)
    await tb.wr(INTEN, 1)
    await tb.idle(2)
    await tb.wr(INTSTAT, 4)
    await tb.idle(2)
    await tb.wr(INTSTAT, 2)
    await tb.idle(2)
    await tb.wr(INTSTAT, 1)
    await tb.idle(4)
    await tb.wr(CTRL, 0x400)              # abort while idle: only flush
    await tb.idle(3)


@cocotb.test()
async def test_basic_default(dut):
    tb = await init(dut, 13)
    await tb.wr(CTRL, 1)
    await tb.wr(INTEN, 1)
    await run_cmd(tb, 0x9F, 0, 3)
    await run_cmd(tb, 0x02 | (1 << 8) | DIRW, 0xA5C3F0, 2, 2)
    await run_cmd(tb, 0x6B | (2 << 8) | (3 << 12), 0x81C35A7E, 1)
    await tb.wr(INTSTAT, 1)
    await tb.idle(3)


@cocotb.test()
async def test_basic_modes(dut):
    tb = await init(dut, 14)
    r = tb.rng
    await tb.wr(INTEN, 7)
    for mode in (0, 1):
        for late in (0, 1):
            for div in (1, 0, 2):
                await tb.cfg(div, r.randint(0, 2), r.randint(0, 2), r.randint(0, 2), mode, late)
                await run_cmd(tb, r.getrandbits(8) | (1 << 8) | (2 << 12), r.getrandbits(32), 2)
                await tb.wr(LEN, 3)
                for _ in range(3):
                    await tb.wr1(TXDATA, r.getrandbits(8))
                await tb.go(r.getrandbits(8) | DIRW | (2 << 8))
                await tb.finish()
                await tb.go(0xFF)
                await tb.finish()
                await tb.wr(INTSTAT, 1)


@cocotb.test()
async def test_fifo(dut):
    tb = await init(dut, 15)
    r = tb.rng
    await tb.cfg(0, 0, 0, 0)
    for i in range(8):
        await tb.wr(TXDATA, 0xA0 + i)
    await tb.wr(TXDATA, 0xEE)
    await tb.wr1(TXDATA, 0xEF)
    await tb.wr(CTRL, 0x201)
    await tb.idle(1)
    await tb.wr(CTRL, 0x101)
    await tb.idle(1)
    for i in range(3):
        await tb.wr(TXDATA, 0x30 + i)
    await tb.wr(CTRL, 0x001)
    await tb.wr(CTRL, 0x401)
    for i in range(8):
        await tb.wr1(TXDATA, r.getrandbits(8))
    await tb.wr(LEN, 5)
    await tb.go(0x02 | DIRW)
    await tb.finish()
    await tb.wr(LEN, 4)
    await tb.go(0x02 | DIRW)
    await tb.until(lambda m: m.stall == 1, 500)
    await tb.idle(20)
    await tb.finish()
    # read with backpressure
    await tb.wr(LEN, 11)
    await tb.go(0x03)
    await tb.until(lambda m: m.stall == 1, 1000)
    await tb.idle(15)
    await tb.cycle(0, 1, 0, RXDATA)
    await tb.cycle(1, 0, 0, RXDATA)
    await tb.cycle(1, 1, 1, RXDATA, 0xFF)
    await tb.idle(5)
    await tb.rd(RXDATA)
    await tb.idle(40)
    await tb.finish()
    await tb.idle(3)
    await tb.rd(RXDATA)
    await tb.wr(TXDATA, 0x77)
    await tb.wr(CTRL, 0x201)
    await tb.idle(2)
    await tb.wr(LEN, 3)
    await tb.go(0x0B | (1 << 8))
    await tb.finish()
    await tb.drain()
    await tb.rd(RXDATA)
    await tb.rd(RXDATA)
    await tb.wr(LEN, 9)
    await tb.go(0x03)
    await tb.finish()
    await tb.wr(CTRL, 0x101)
    await tb.idle(2)
    await tb.wr(CTRL, 0x401)
    await tb.idle(3)


@cocotb.test()
async def test_aligned_tx(dut):
    tb = await init(dut, 16)
    r = tb.rng
    await tb.cfg(1, 0, 0, 0)
    await tb.wr(INTEN, 7)
    for j in (0, 1):
        # empty FIFO, TXDATA write around the decision edge
        await tb.wr(LEN, 2)
        await tb.go(0x02 | DIRW)
        await tb.until(p_dec(j), 500)
        await tb.wr1(TXDATA, 0xC3)
        await tb.until(p_dec(j), 500)
        await tb.wr1(TXDATA, 0x3D)
        await tb.finish()
        # TXCLR at decision edge with one byte
        await tb.wr(TXDATA, 0x96)
        await tb.go(0x02 | DIRW)
        await tb.until(p_dec(j), 500)
        await tb.wr1(CTRL, 0x101)
        await tb.until(p_pause(j), 500)
        await tb.wr1(TXDATA, 0x5B)
        await tb.until(p_pause(j), 500)
        await tb.wr1(CTRL, 0x101)
        await tb.idle(7)
        await tb.finish()
        # full FIFO with write at decision edge
        await tb.wr(CTRL, 0x401)
        for i in range(8):
            await tb.wr1(TXDATA, r.getrandbits(8))
        await tb.wr(LEN, 4)
        await tb.go(0x02 | DIRW | (1 << 12))
        await tb.until(p_dec(j), 500)
        await tb.wr1(TXDATA, 0xE1)
        await tb.until(p_dec(j), 500)
        await tb.wr1(TXDATA, 0xE2)
        await tb.until(p_dec(j), 500)
        await tb.wr1(TXDATA, 0xE3)
        await tb.wr1(TXDATA, 0xE4)
        await tb.finish()
        await tb.wr(CTRL, 0x401)
        await tb.wr(ERRSRC, 0x1F)
        await tb.wr(INTSTAT, 5)


@cocotb.test()
async def test_aligned_rx(dut):
    tb = await init(dut, 17)
    await tb.cfg(1, 0, 0, 0)
    for j in (0, 1):
        for late in (0, 1):
            await tb.wr(CTRL, 0x401 | (late << 2))
            await tb.wr(LEN, 8)
            await tb.go(0x03)
            await tb.finish()
            await tb.wr(LEN, 4)
            await tb.go(0x03)
            await tb.until(p_dec(j), 500)
            await tb.rd1(RXDATA)
            await tb.until(p_dec(j), 500)
            await tb.rd1(RXDATA)
            await tb.until(p_pause(j), 600)
            await tb.rd1(RXDATA)
            await tb.until(p_pause(j), 600)
            await tb.wr1(CTRL, 0x201 | (late << 2))
            await tb.finish()
            await tb.idle(2)
            # empty FIFO: read transfer at the edge a byte is pushed
            await tb.wr(CTRL, 0x201 | (late << 2))
            await tb.wr(LEN, 2)
            await tb.go(0x03)
            await tb.until(p_bend(j), 500)
            await tb.rd1(RXDATA)
            await tb.until(p_bend(j), 500)
            await tb.rd1(RXDATA)
            await tb.finish()
            await tb.idle(2)
            # RXCLR at byte end
            await tb.go(0x03)
            await tb.until(p_bend(j), 500)
            await tb.wr1(CTRL, 0x201 | (late << 2))
            await tb.finish()
            await tb.drain()
            await tb.wr(ERRSRC, 0x1F)


@cocotb.test()
async def test_aligned_flags(dut):
    tb = await init(dut, 18)
    await tb.cfg(1, 0, 1, 0)
    await tb.wr(INTEN, 7)
    await tb.go(0x06)
    await tb.finish()
    await tb.idle(2)
    await tb.go(0x06)
    await tb.until(p_rise, 500)
    await tb.wr1(INTSTAT, 1)            # clear at set edge: stays set
    await tb.idle(3)
    await tb.wr(INTSTAT, 4)
    await tb.wr(INTSTAT, 1)
    await tb.idle(2)
    # ABORTED set vs clear
    await tb.go(0x06)
    await tb.idle(5)
    await tb.wr(CTRL, 0x401)
    await tb.wr(ERRSRC, 0x10)
    await tb.until(p_rise, 500)
    await tb.wr1(ERRSRC, 0x1F)
    await tb.idle(3)
    await tb.wr(ERRSRC, 0x0F)
    await tb.wr(ERRSRC, 0x10)
    # TIMEOUT set vs clear
    tb.miso = 0
    await tb.wr(POLLCFG, 0 | (1 << 3) | (1 << 8) | (3 << 16))
    await tb.go(0x05 | POLL)
    await tb.until(p_rise, 500)
    await tb.wr1(INTSTAT, 4)
    await tb.idle(3)
    await tb.wr(INTSTAT, 1)
    await tb.wr(INTSTAT, 2)
    await tb.wr(INTSTAT, 4)
    await tb.idle(2)
    tb.miso = 'rand'
    # CTRL / CLKDIV / CSTIME write at the fall edge are not captured
    await tb.wr(LEN, 1)
    await tb.go(0x0B)
    await tb.until(p_fall, 100)
    await tb.wr1(CTRL, 7)
    await tb.finish()
    await tb.go(0x0B)
    await tb.until(p_fall, 100)
    await tb.wr1(CLKDIV, 3)
    await tb.finish()
    await tb.go(0x0B)
    await tb.until(p_fall, 100)
    await tb.wr1(CSTIME, 0x020203)
    await tb.idle(3)
    await tb.wr(CLKDIV, 0)
    await tb.wr(CSTIME, 0x050100)
    await tb.finish()
    # mode write at rise edge and while idle
    await tb.go(0x0B)
    await tb.until(p_rise, 800)
    await tb.wr1(CTRL, 1)
    await tb.idle(3)
    await tb.wr(CTRL, 3)
    await tb.idle(3)
    await tb.wr1(CTRL, 1)
    await tb.wr1(CTRL, 3)
    await tb.wr1(CTRL, 5)
    await tb.idle(3)
    await tb.drain()
    # EN cleared mid-command, config changes mid-command
    await tb.cfg(1, 1, 0, 5, 1, 0)
    await tb.wr(ADDR, 0x12345678)
    await tb.wr(LEN, 2)
    await tb.wr(TXDATA, 0xAA)
    await tb.wr(TXDATA, 0x55)
    await tb.go(0x02 | DIRW | (2 << 8))
    await tb.wr(CTRL, 0)
    await tb.wr(ADDR, 0xFFFFFFFF)
    await tb.wr(LEN, 0)
    await tb.wr(CMD, 0x3FFFF & ~0x300)
    await tb.wr(CLKDIV, 7)
    await tb.wr(CSTIME, 0x0F0F0F)
    await tb.finish()
    await tb.go(0x06)                   # BADCMD (EN=0)
    await tb.idle(3)
    # deselect time vs start
    await tb.cfg(1, 0, 0, 5)
    await tb.wr(LEN, 0)
    await tb.go(0x06)
    await tb.finish()
    for gap in range(0, 15):
        await tb.idle(gap)
        await tb.go(0x06)
        await tb.finish()
    # deselect uses values captured by the ended frame
    await tb.go(0x06)
    await tb.idle(4)
    await tb.wr(CSTIME, 0)
    await tb.wr(CLKDIV, 0)
    await tb.finish()
    await tb.go(0x06)
    await tb.finish()
    await tb.go(0x06)
    await tb.finish()
    await tb.idle(3)


async def abort_sweep(tb, word, nk, ntx):
    r = tb.rng
    for k in range(nk):
        await tb.wr(CTRL, 0x401 | ((k & 3) << 1))
        await tb.wr(ERRSRC, 0x1F)
        await tb.wr(INTSTAT, 5)
        for _ in range(ntx):
            await tb.wr1(TXDATA, r.getrandbits(8))
        await tb.go(word)
        await tb.idle(k)
        await tb.wr1(CTRL, 0x401 | (((k >> 1) & 3) << 1))
        await tb.finish()
        await tb.idle(r.randint(0, 2))


@cocotb.test()
async def test_abort_sweep_write(dut):
    tb = await init(dut, 19)
    await tb.cfg(1, 0, 1, 1)
    await tb.wr(INTEN, 7)
    await tb.wr(LEN, 2)
    await abort_sweep(tb, 0xA5 | DIRW, 76, 1)


@cocotb.test()
async def test_abort_sweep_read(dut):
    tb = await init(dut, 20)
    await tb.cfg(0, 1, 1, 2)
    await tb.wr(INTEN, 7)
    await tb.wr(LEN, 2)
    await abort_sweep(tb, 0x5A, 58, 0)


@cocotb.test()
async def test_abort_sweep_poll(dut):
    tb = await init(dut, 21, 0)
    await tb.cfg(0, 0, 0, 1)
    await tb.wr(INTEN, 7)
    await tb.wr(POLLCFG, 0 | (1 << 3) | (2 << 8) | (6 << 16))
    await abort_sweep(tb, 0x05 | POLL, 82, 0)


@cocotb.test()
async def test_poll(dut):
    tb = await init(dut, 22)
    r = tb.rng
    await tb.cfg(0, 0, 0, 0)
    await tb.wr(INTEN, 7)
    await tb.wr(LEN, 5)
    await tb.wr(TXDATA, 0x11)
    await tb.wr(TXDATA, 0x22)
    for bit in range(8):
        for pol in (0, 1):
            await tb.wr(POLLCFG, bit | (pol << 3) | (r.getrandbits(4) << 4) | (3 << 8)
                        | (r.choice([0, 1, 2, 5]) << 16))
            await tb.go(0x05 | POLL | (r.getrandbits(1) << 16))
            await tb.finish()
            await tb.wr(INTSTAT, 5)
    for (miso, pol, mx, itv) in ((0, 1, 1, 0), (0, 1, 4, 9), (1, 1, 4, 9), (1, 0, 2, 1),
                                 (0, 0, 2, 1), (1, 0, 1, 300)):
        tb.miso = miso
        await tb.wr(POLLCFG, 5 | (pol << 3) | (mx << 8) | (itv << 16))
        await tb.go(0x05 | POLL)
        await tb.finish()
        await tb.idle(2)
        await tb.wr(INTSTAT, 5)
    # interval versus deselect time
    tb.miso = 0
    await tb.cfg(1, 0, 0, 7)
    for itv in (5, 15, 16, 17, 0):
        await tb.wr(POLLCFG, 1 | (1 << 3) | (2 << 8) | (itv << 16))
        await tb.go(0x05 | POLL)
        await tb.finish()
        await tb.wr(INTSTAT, 5)
    # frames recapture timing and mode, with address and dummy
    await tb.cfg(1, 1, 1, 0, 1, 1)
    await tb.wr(ADDR, 0xC0FFEE11)
    await tb.wr(POLLCFG, 7 | (1 << 3) | (0 << 8) | (4 << 16))
    await tb.go(0x70 | POLL | (1 << 8) | (2 << 12))
    await tb.idle(20)
    await tb.wr(CLKDIV, 0)
    await tb.wr(POLLCFG, 7 | (0 << 3) | (1 << 8))
    await tb.until(lambda m: m.count == 1, 2000)
    await tb.idle(3)
    await tb.wr(CSTIME, 0x010200)
    await tb.wr(CTRL, 1)
    await tb.until(lambda m: m.count == 2, 2000)
    await tb.wr(CTRL, 5)
    await tb.wr(CLKDIV, 2)
    await tb.until(lambda m: m.count == 4, 4000)
    tb.miso = 1
    await tb.finish()
    await tb.idle(3)
    tb.miso = 'rand'
    await tb.wr(ADDR, r.getrandbits(32))
    await tb.cfg(0, 0, 0, 0)
    await tb.wr(POLLCFG, 3 | (1 << 3) | (0 << 8) | (2 << 16))
    await tb.go(0x35 | POLL | (2 << 8) | (1 << 12))
    await tb.finish()
    # abort while waiting between polls
    tb.miso = 0
    await tb.wr(POLLCFG, 0 | (1 << 3) | (0 << 8) | (12 << 16))
    await tb.go(0x05 | POLL)
    await tb.until(lambda m: m.count == 2 and m.cs == 1, 2000)
    await tb.idle(4)
    await tb.wr(CTRL, 0x401)
    await tb.idle(3)
    await tb.go(0x05 | POLL)
    await tb.until(lambda m: m.count == 1 and m.cs == 1, 2000)
    await tb.wr(CTRL, 0x401)
    await tb.idle(20)
    await tb.wr(ERRSRC, 0x1F)
    await tb.idle(3)


@cocotb.test()
async def test_poll_long(dut):
    tb = await init(dut, 23, 0)
    await tb.cfg(0, 0, 0, 0)
    await tb.wr(INTEN, 5)
    await tb.wr(POLLCFG, 2 | (1 << 3) | (0 << 8) | (0 << 16))
    tb.light = True
    await tb.go(0x05 | POLL)
    await tb.until(lambda m: m.dcount >= 258 and m.count == 2, 12000)
    tb.miso = 1
    await tb.finish()
    await tb.idle(4)
    await tb.wr(INTSTAT, 5)
    tb.miso = 0
    await tb.wr(POLLCFG, 2 | (1 << 3) | (255 << 8) | (1 << 16))
    await tb.go(0x05 | POLL)
    await tb.finish()
    await tb.idle(4)
    await tb.wr(INTSTAT, 5)
    await tb.wr(POLLCFG, 6 | (1 << 3) | (2 << 8) | (0x2003 << 16))
    await tb.go(0x05 | POLL)
    await tb.finish()
    await tb.idle(4)
    tb.light = False
    await tb.idle(4)


@cocotb.test()
async def test_long(dut):
    tb = await init(dut, 24)
    r = tb.rng
    await tb.wr(INTEN, 7)
    # large half-period
    await tb.cfg(255, 0, 0, 0)
    tb.light = True
    await tb.go(0x9F)
    await tb.finish()
    await tb.wr(CLKDIV, 0)
    await tb.go(0x06)
    await tb.finish()
    await tb.idle(3)
    tb.light = False
    # large setup / hold / deselect
    await tb.cfg(3, 15, 15, 15)
    await tb.go(0x81)
    await tb.finish()
    await tb.go(0x7E)
    await tb.finish()
    await tb.cfg(15, 0, 0, 15)
    tb.light = True
    await tb.go(0x06)
    await tb.finish()
    await tb.wr(CLKDIV, 0)
    await tb.wr(CSTIME, 0x000800)
    await tb.go(0x06)
    await tb.finish()
    tb.light = False
    await tb.go(0x06)
    await tb.finish()
    # 15 dummy cells, 4 address bytes, write
    await tb.cfg(0, 2, 8, 1, 1, 0)
    await run_cmd(tb, 0xEB | (2 << 8) | (15 << 12) | DIRW, 0xDEADBEEF, 1, 1)
    await run_cmd(tb, 0xEB | (1 << 8) | (15 << 12), 0x00FF00FF, 1, 0)
    # long read
    await tb.cfg(0, 0, 0, 0, 0, 1)
    await tb.wr(LEN, 300)
    tb.light = True
    await tb.go(0x03)
    n = 0
    while tb.m.busy and n < 20000:
        n += 1
        if tb.m.rx and r.random() < 0.2:
            await tb.rd(RXDATA)
        else:
            await tb.cycle()
    await tb.finish()
    await tb.drain()
    tb.light = False
    await tb.idle(4)


@cocotb.test()
async def test_reset_mid(dut):
    tb = await init(dut, 25)
    r = tb.rng
    preds = [
        lambda m: m.cs == 0 and m.sck == 1 and m.mosi == 1 and m.phase == 'B',
        lambda m: m.stall == 1,
        lambda m: m.cs == 0 and m.phase == 'S',
        lambda m: m.cs == 0 and m.phase == 'H' and m.busy == 1,
        lambda m: m.busy == 0 and m.irq == 1,
        lambda m: m.cs == 0 and m.phase == 'A' and m.in_data,
    ]
    for i, p in enumerate(preds):
        await tb.wr(CTRL, 3 | ((i & 1) << 2))
        await tb.wr(CLKDIV, 1)
        await tb.wr(CSTIME, 0x050201)
        await tb.wr(INTEN, 7)
        await tb.wr(ADDR, 0xFFFFFFFF)
        await tb.wr(POLLCFG, 0xFFFFFFFF)
        await tb.rd(RXDATA)                      # RXUNF -> IRQ
        if i == 4:
            await tb.wr(LEN, 3)
            await tb.go(0xFF | (1 << 8))
        else:
            await tb.wr(LEN, 3)
            await tb.wr(TXDATA, 0xFF)
            await tb.go(0xFF | DIRW | (1 << 8))
        await tb.until(p, 3000)
        await tb.idle(i % 2)
        await tb.async_reset(((CLKDIV, 1, 0x33), (TXDATA, 1, 0x44), (CMD, 1, GO | 0x9F),
                              (CTRL, 1, 0x7), (RXDATA, 0, 0)))
        for a in ALL:
            if a != RXDATA:
                await tb.rd(a)
        await tb.go(0x06)                        # BADCMD: EN reset to 0
        await tb.wr(ERRSRC, 0x1F)
        await tb.wr(CTRL, 1)
        await run_cmd(tb, 0x9F | (r.getrandbits(1) << 16), 0, 1, 1)
        await tb.idle(2)
    # reset while waiting for deselect, then immediate start
    await tb.cfg(1, 0, 0, 15)
    await tb.go(0x06)
    await tb.finish()
    await tb.go(0x06)
    await tb.idle(3)
    await tb.async_reset()
    await tb.wr(CTRL, 1)
    await tb.go(0x06)
    await tb.finish()
    await tb.idle(3)


async def stress(dut, seed, iters, divmax):
    tb = await init(dut, seed)
    r = tb.rng
    m = tb.m
    for it in range(iters):
        en = 0 if r.random() < 0.08 else 1
        await tb.wr(CTRL, en | (r.getrandbits(2) << 1))
        await tb.wr(CLKDIV, r.randint(0, divmax))
        await tb.wr(CSTIME, r.randint(0, 3) | (r.randint(0, 3) << 8) | (r.randint(0, 4) << 16))
        await tb.wr(INTEN, r.getrandbits(3))
        await tb.wr(ADDR, r.getrandbits(32))
        await tb.wr(LEN, r.choice([0, 1, 1, 2, 2, 3, 9]))
        poll = 1 if r.random() < 0.25 else 0
        if poll:
            await tb.wr(POLLCFG, r.getrandbits(4) | (r.choice([0, 1, 2, 3]) << 8)
                        | (r.choice([0, 1, 3, 7, 20]) << 16))
        for _ in range(r.randint(0, 9)):
            await tb.wr1(TXDATA, r.getrandbits(8))
        amode = r.choice([0, 0, 1, 2]) if r.random() > 0.05 else 3
        word = (r.getrandbits(8) | (amode << 8) | (r.choice([0, 0, 1, 2, 15]) << 12)
                | (r.getrandbits(1) << 16) | (poll << 17))
        await tb.go(word)
        n = 0
        while m.busy and n < 500:
            n += 1
            x = r.random()
            w = tb.wr1 if r.random() < 0.5 else tb.wr
            if x < 0.45:
                await tb.idle(r.randint(1, 4))
            elif x < 0.60:
                await w(TXDATA, r.getrandbits(8))
            elif x < 0.75:
                if r.random() < 0.5:
                    await tb.rd1(RXDATA)
                else:
                    await tb.rd(RXDATA)
            elif x < 0.78:
                await w(CTRL, r.getrandbits(3) | (r.getrandbits(2) << 8))
            elif x < 0.80:
                await w(CTRL, r.getrandbits(3) | 0x400 | (r.getrandbits(2) << 8))
            elif x < 0.83:
                await tb.wr(CMD, GO | (r.getrandbits(18) & ~0x20000))
            elif x < 0.86:
                await w(CLKDIV, r.randint(0, divmax))
            elif x < 0.88:
                await w(CSTIME, r.randint(0, 3) | (r.randint(0, 3) << 8) | (r.randint(0, 4) << 16))
            elif x < 0.92:
                if r.random() < 0.5:
                    await w(INTSTAT, r.getrandbits(3))
                else:
                    await w(ERRSRC, r.getrandbits(5))
            elif x < 0.95:
                await w(INTEN, r.getrandbits(3))
            else:
                a = r.choice([ADDR, LEN, CMD])
                v = r.getrandbits(32)
                if a == CMD:
                    v &= ~GO
                if a == LEN:
                    v &= 0xFFFF0003
                await w(a, v)
        await tb.finish()
        await tb.idle(r.randint(0, 6))
        for _ in range(r.randint(0, 9)):
            await tb.rd(RXDATA)
        if r.random() < 0.3:
            await tb.wr(ERRSRC, 0x1F)
            await tb.wr(INTSTAT, 5)
        if r.random() < 0.2:
            await tb.wr(CTRL, 0x300 | en)
    await tb.idle(5)


@cocotb.test()
async def test_stress_a(dut):
    await stress(dut, 101, 22, 1)


@cocotb.test()
async def test_stress_b(dut):
    await stress(dut, 102, 22, 2)


@cocotb.test()
async def test_stress_c(dut):
    await stress(dut, 103, 18, 3)


@cocotb.test()
async def test_stress_d(dut):
    await stress(dut, 104, 24, 0)
