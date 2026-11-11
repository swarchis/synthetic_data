import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

A_CTRL = 0x00
A_CLKDIV = 0x04
A_CSTIME = 0x08
A_CMD = 0x0C
A_ADDR = 0x10
A_LEN = 0x14
A_TXDATA = 0x18
A_RXDATA = 0x1C
A_STATUS = 0x20
A_POLLCFG = 0x24
A_POLLSTAT = 0x28
A_INTEN = 0x2C
A_INTSTAT = 0x30
A_ERRSRC = 0x34
A_ID = 0x38

P_SETUP = 0
P_A = 1
P_B = 2
P_PAUSE = 3
P_HOLD = 4

RESET_VALS = [
    (0x00, 0), (0x04, 4), (0x08, 0x00030101), (0x0C, 0), (0x10, 0), (0x14, 0),
    (0x18, 0), (0x1C, 0), (0x20, 0x28), (0x24, 0x01000000), (0x28, 0), (0x2C, 0),
    (0x30, 0), (0x34, 0), (0x38, 0x53460102), (0x3C, 0), (0x40, 0), (0xFFC, 0),
]


def cmdw(op, amode=0, dummy=0, dw=0, poll=0, go=1):
    return (op & 0xFF) | (amode << 8) | (dummy << 12) | (dw << 16) | (poll << 17) | (go << 31)


def cstime(css, csh, csd):
    return css | (csh << 8) | (csd << 16)


def pollcfg(bit, pol, maxpoll, interval):
    return bit | (pol << 3) | (maxpoll << 8) | (interval << 16)


class Model:
    def reset(self):
        self.n = 0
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
        self.dcount = 0
        self.plast = 0
        self.pcount = 0
        self.cs = 1
        self.sck = 0
        self.mosi = 0
        self.s1 = 0
        self.s2 = 0
        self.r_plus_d = -1
        self.wait_until = -1
        self.phase = P_SETUP
        self.cnt = 0
        self.next_tick = -1
        self.T = 1
        self.f_csh = 0
        self.f_csd = 0
        self.f_mode = 0
        self.f_late = 0
        self.aborted = False
        self.pre = []
        self.pre_idx = 0
        self.in_data = False
        self.bitcnt = 0
        self.bytes_left = 0
        self.shift = 0
        self.txbyte = 0
        self.c_opcode = 0
        self.c_amode = 0
        self.c_dummy = 0
        self.c_dir = 0
        self.c_poll = 0
        self.c_addr = 0
        self.c_len = 0
        self.c_pbit = 0
        self.c_ppol = 0
        self.c_pmax = 0
        self.c_pint = 0
        self.seterr = 0
        self.ev_done = False
        self.ev_tmo = False
        self.rx_push = None
        self.tx_pop = False
        self.x_txl = 0
        self.x_rxl = 0
        self.x_rx_pop = False
        self.x_rxclr = False
        self.x_miso = 0

    def intstat(self):
        return self.done | ((1 if self.err else 0) << 1) | (self.timeout << 2)

    def prdata(self, paddr):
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
            lt = len(self.tx)
            lr = len(self.rx)
            v = self.busy | (self.stall << 1)
            if lt == 8:
                v |= 4
            if lt == 0:
                v |= 8
            if lr == 8:
                v |= 16
            if lr == 0:
                v |= 32
            return v | (lt << 8) | (lr << 12) | (self.dcount << 16)
        if idx == 9:
            return self.pollcfg
        if idx == 10:
            return self.plast | (self.pcount << 8)
        if idx == 11:
            return self.inten
        if idx == 12:
            return self.intstat()
        if idx == 13:
            return self.err
        if idx == 14:
            return 0x53460102
        return 0

    def begin_frame(self, n):
        self.cs = 0
        self.T = self.div + 1
        self.f_csh = self.csh
        self.f_csd = self.csd
        self.f_mode = self.mode
        self.f_late = self.late
        self.phase = P_SETUP
        self.cnt = self.css + 1
        self.next_tick = n + self.T
        self.aborted = False
        pre = [(self.c_opcode >> (7 - i)) & 1 for i in range(8)]
        if self.c_amode == 1:
            pre += [(self.c_addr >> (23 - i)) & 1 for i in range(24)]
        elif self.c_amode == 2:
            pre += [(self.c_addr >> (31 - i)) & 1 for i in range(32)]
        pre += [0] * self.c_dummy
        self.pre = pre
        self.pre_idx = 0
        self.in_data = False
        self.bitcnt = 0
        self.bytes_left = 1 if self.c_poll else self.c_len
        self.stall = 0

    def advance(self):
        if self.pre_idx < len(self.pre):
            self.mosi = self.pre[self.pre_idx]
            self.pre_idx += 1
            self.sck = 0
            self.phase = P_A
        elif self.in_data:
            if self.c_poll or not self.c_dir:
                self.mosi = 0
            else:
                self.mosi = (self.txbyte >> (7 - self.bitcnt)) & 1
            self.sck = 0
            self.phase = P_A
        elif self.bytes_left > 0:
            if self.c_poll:
                ok = True
            elif self.c_dir:
                ok = self.x_txl > 0
            else:
                lvl = self.x_rxl
                if self.rx_push is not None and lvl < 8:
                    lvl += 1
                if self.x_rx_pop:
                    lvl -= 1
                if self.x_rxclr:
                    lvl = 0
                ok = lvl < 8
            if ok:
                self.bytes_left -= 1
                self.in_data = True
                self.bitcnt = 0
                self.shift = 0
                self.stall = 0
                if self.c_dir and not self.c_poll:
                    self.tx_pop = True
                    self.txbyte = self.tx[0]
                    self.mosi = (self.txbyte >> 7) & 1
                else:
                    self.mosi = 0
                self.sck = 0
                self.phase = P_A
            else:
                self.phase = P_PAUSE
                self.sck = self.f_mode
                self.stall = 1
        else:
            self.phase = P_HOLD
            self.cnt = self.f_csh + 1
            self.sck = self.f_mode

    def rise(self, n):
        self.cs = 1
        self.sck = self.mode
        self.mosi = 0
        self.stall = 0
        d = (self.f_csd + 1) * self.T
        self.r_plus_d = n + d
        if self.aborted:
            self.busy = 0
            self.seterr |= 16
        elif not self.c_poll:
            self.busy = 0
            self.ev_done = True
        else:
            if ((self.plast >> self.c_pbit) & 1) == self.c_ppol:
                self.busy = 0
                self.ev_done = True
            elif self.c_pmax != 0 and self.pcount == self.c_pmax:
                self.busy = 0
                self.ev_tmo = True
            else:
                self.wait_until = n + max(d, self.c_pint)

    def tick(self, n):
        ph = self.phase
        if ph == P_SETUP:
            self.cnt -= 1
            if self.cnt == 0:
                self.advance()
        elif ph == P_A:
            self.sck = 1
            if not self.f_late:
                self.shift = ((self.shift << 1) | self.x_miso) & 0xFF
            self.phase = P_B
        elif ph == P_B:
            if self.f_late:
                self.shift = ((self.shift << 1) | self.x_miso) & 0xFF
            if self.in_data:
                self.bitcnt += 1
                if self.bitcnt == 8:
                    self.in_data = False
                    self.dcount = (self.dcount + 1) & 0xFFFF
                    if self.c_poll:
                        self.plast = self.shift
                        self.pcount = (self.pcount + 1) & 0xFF
                    elif not self.c_dir:
                        self.rx_push = self.shift
            self.advance()
        elif ph == P_PAUSE:
            self.advance()
        else:
            self.cnt -= 1
            if self.cnt == 0:
                self.rise(n)

    def step(self, psel, pen, pwrite, paddr, d, miso):
        n = self.n
        acc = bool(psel and pen)
        wr = acc and bool(pwrite)
        rd = acc and not pwrite
        idx = (paddr >> 2) & 0x3FF
        abort = wr and idx == 0 and bool((d >> 10) & 1)
        txclr = wr and idx == 0 and (bool((d >> 8) & 1) or abort)
        rxclr = wr and idx == 0 and (bool((d >> 9) & 1) or abort)
        tx_push = wr and idx == 6
        rx_rd = rd and idx == 7
        go = wr and idx == 3 and bool((d >> 31) & 1)
        irq_next = 1 if (self.intstat() & self.inten) else 0
        txl = len(self.tx)
        rxl = len(self.rx)
        self.seterr = 0
        if tx_push and txl == 8:
            self.seterr |= 1
        if rx_rd and rxl == 0:
            self.seterr |= 2
        rx_pop = rx_rd and rxl > 0
        self.ev_done = False
        self.ev_tmo = False
        self.rx_push = None
        self.tx_pop = False
        self.x_txl = txl
        self.x_rxl = rxl
        self.x_rx_pop = rx_pop
        self.x_rxclr = rxclr
        self.x_miso = self.s2
        busy0 = self.busy
        bad = (not self.en) or (((d >> 8) & 3) == 3)
        if go:
            if busy0:
                self.seterr |= 4
            elif bad:
                self.seterr |= 8
        if self.cs:
            self.sck = self.mode
            if busy0:
                if abort:
                    self.busy = 0
                    self.seterr |= 16
                elif n >= self.wait_until:
                    self.begin_frame(n)
            elif go and not bad:
                self.busy = 1
                self.dcount = 0
                self.pcount = 0
                self.c_opcode = d & 0xFF
                self.c_amode = (d >> 8) & 3
                self.c_dummy = (d >> 12) & 15
                self.c_dir = (d >> 16) & 1
                self.c_poll = (d >> 17) & 1
                self.c_addr = self.addr
                self.c_len = self.len
                self.c_pbit = self.pollcfg & 7
                self.c_ppol = (self.pollcfg >> 3) & 1
                self.c_pmax = (self.pollcfg >> 8) & 0xFF
                self.c_pint = (self.pollcfg >> 16) & 0xFFFF
                self.wait_until = self.r_plus_d
        else:
            skip = False
            if abort:
                self.aborted = True
                if self.phase != P_HOLD:
                    self.phase = P_HOLD
                    self.cnt = self.f_csh + 1
                    self.sck = self.f_mode
                    self.next_tick = n + self.T
                    self.stall = 0
                    skip = True
            if not skip and n == self.next_tick:
                self.next_tick += self.T
                self.tick(n)
        # FIFOs
        if self.tx_pop:
            self.tx.pop(0)
        if tx_push and txl < 8:
            self.tx.append(d & 0xFF)
        if txclr:
            self.tx = []
        if rx_pop:
            self.rx.pop(0)
        if self.rx_push is not None and rxl < 8:
            self.rx.append(self.rx_push)
        if rxclr:
            self.rx = []
        # register writes
        if wr:
            if idx == 0:
                self.en = d & 1
                self.mode = (d >> 1) & 1
                self.late = (d >> 2) & 1
            elif idx == 1:
                self.div = d & 0xFF
            elif idx == 2:
                self.css = d & 15
                self.csh = (d >> 8) & 15
                self.csd = (d >> 16) & 15
            elif idx == 3:
                self.opcode = d & 0xFF
                self.amode = (d >> 8) & 3
                self.dummy = (d >> 12) & 15
                self.dir = (d >> 16) & 1
                self.poll = (d >> 17) & 1
            elif idx == 4:
                self.addr = d & 0xFFFFFFFF
            elif idx == 5:
                self.len = d & 0xFFFF
            elif idx == 9:
                self.pollcfg = d & 0xFFFFFF0F
            elif idx == 11:
                self.inten = d & 7
            elif idx == 12:
                if d & 1:
                    self.done = 0
                if d & 4:
                    self.timeout = 0
            elif idx == 13:
                self.err &= ~(d & 0x1F)
        if self.ev_done:
            self.done = 1
        if self.ev_tmo:
            self.timeout = 1
        self.err |= self.seterr
        self.irq = irq_next
        self.s2 = self.s1
        self.s1 = miso
        self.n = n + 1


MON_LIST = ([0x20] * 9 + [0x28, 0x28, 0x30, 0x30, 0x34, 0x34, 0x1C, 0x1C, 0x1C]
            + [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x24, 0x2C, 0x38]
            + [0x3C, 0x40, 0x120, 0xFFC, 0x800, 0x41C, 0x220, 0x060])


class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.miso_p = 0.5
        self.noise = False
        self.cyc = 0

    def al(self, a):
        return a | (self.rng.getrandbits(20) << 12) | self.rng.getrandbits(2)

    def mon_addr(self):
        a = self.rng.choice(MON_LIST)
        if self.rng.random() < 0.3:
            a = self.al(a)
        return a

    def check(self, paddr):
        dut = self.dut
        m = self.m
        got = (int(dut.cs_n_o.value), int(dut.sck_o.value), int(dut.mosi_o.value),
               int(dut.IRQ.value), int(dut.PREADY.value))
        exp = (m.cs, m.sck, m.mosi, m.irq, 1)
        assert got == exp, "cycle %d: (cs,sck,mosi,irq,pready) got %s expected %s" % (
            self.cyc, str(got), str(exp))
        pr = int(dut.PRDATA.value)
        ex = m.prdata(paddr)
        assert pr == ex, "cycle %d: PRDATA at 0x%08x got 0x%08x expected 0x%08x" % (
            self.cyc, paddr, pr, ex)
        return pr

    async def cycle(self, psel=0, pen=0, pwrite=0, paddr=None, pwdata=0):
        dut = self.dut
        await FallingEdge(dut.PCLK)
        if paddr is None:
            paddr = self.mon_addr()
            if self.noise and self.rng.random() < 0.15:
                pen = 1
                pwrite = self.rng.getrandbits(1)
                paddr = self.rng.choice([A_CTRL, A_RXDATA, A_TXDATA, A_CMD, A_INTSTAT, A_ERRSRC])
                pwdata = self.rng.choice([0x80000405, 0x701, 0x1F, 0xFFFFFFFF])
        miso = 1 if self.rng.random() < self.miso_p else 0
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwrite
        dut.PADDR.value = paddr
        dut.PWDATA.value = pwdata
        dut.miso_i.value = miso
        await ReadOnly()
        pr = self.check(paddr)
        await RisingEdge(dut.PCLK)
        self.m.step(psel, pen, pwrite, paddr, pwdata, miso)
        self.cyc += 1
        return pr

    async def write(self, addr, data, setup=True):
        if setup:
            await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def read(self, addr, setup=True):
        if setup:
            await self.cycle(1, 0, 0, addr, 0)
        return await self.cycle(1, 1, 0, addr, 0)

    async def idle(self, n):
        for i in range(n):
            await self.cycle()

    async def wait_not_busy(self, maxc):
        for i in range(maxc):
            if not self.m.busy:
                return
            await self.cycle()

    async def finish(self, maxc):
        await self.wait_not_busy(maxc)
        if not self.m.busy:
            return
        m = self.m
        await self.write(A_CTRL, 0x400 | m.en | (m.mode << 1) | (m.late << 2))
        await self.wait_not_busy(9000)

    async def service(self, maxc):
        m = self.m
        c = 0
        while m.busy and c < maxc:
            if m.stall and m.c_dir:
                await self.write(A_TXDATA, self.rng.getrandbits(8))
                c += 2
            elif m.stall:
                await self.read(A_RXDATA)
                c += 2
            else:
                await self.cycle()
                c += 1
        await self.finish(10)

    async def drain_rx(self, extra=0):
        for i in range(10):
            if not self.m.rx:
                break
            await self.read(A_RXDATA)
        for i in range(extra):
            await self.read(A_RXDATA)


async def make_tb(dut, seed):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    tb = TB()
    tb.setup(dut, seed)
    return tb


@cocotb.test()
async def test_reset_and_registers(dut):
    tb = await make_tb(dut, 1)
    r = tb.rng
    await tb.idle(3)
    for a, v in RESET_VALS:
        if a in (0x30, 0x34):
            v = 2  # AUDIT FIX: the earlier read transfer of RXDATA (0x1C, FIFO empty) set ERRSRC.RXUNF
        got = await tb.read(a)
        assert got == v, "reset value at 0x%x: got 0x%x expected 0x%x" % (a, got, v)
    for a in range(0, 0x40, 4):
        for lo in (1, 2, 3):
            await tb.read(a | lo | (r.getrandbits(20) << 12))
    regs = [A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_POLLCFG, A_INTEN, A_CMD, A_CTRL,
            A_RXDATA, A_STATUS, A_POLLSTAT, A_ID, 0x3C, 0x40, 0x100, 0x404, 0xFFC,
            0x104, 0x808, 0x210, 0x424, 0x82C]
    for pat in (0xFFFFFFFF, 0xAAAAAAAA, 0x55555555, r.getrandbits(32), 0):
        for a in regs:
            d = pat
            if a == A_CMD:
                d &= 0x7FFFFFFF
            if a == A_CTRL:
                d &= 0xFFFFF8FF
            aa = a
            if r.random() < 0.5:
                aa = tb.al(a)
            await tb.write(aa, d)
            await tb.read(aa)
        for a in range(0, 0x40, 4):
            await tb.read(a)
        await tb.idle(4)
    # non-transfer cycles must not write
    await tb.cycle(0, 1, 1, A_CLKDIV, 0x77)
    await tb.cycle(1, 0, 1, A_CLKDIV, 0x66)
    await tb.cycle(0, 0, 1, A_CLKDIV, 0x55)
    await tb.cycle(1, 1, 0, A_CLKDIV, 0x44)
    await tb.read(A_CLKDIV)
    await tb.idle(5)


@cocotb.test()
async def test_basic_frames(dut):
    tb = await make_tb(dut, 101)
    r = tb.rng
    await tb.write(A_INTEN, 1)
    await tb.write(A_CTRL, 1)
    await tb.write(A_LEN, 1)
    await tb.write(A_CMD, cmdw(0x9F))
    await tb.finish(3000)
    await tb.read(A_RXDATA)
    await tb.write(A_INTSTAT, 1)
    k = 0
    for mode in (0, 1):
        for late in (0, 1):
            for amode in (0, 1, 2):
                for dw in (0, 1):
                    div = (0, 1, 2, 4, 3, 1)[k % 6]
                    await tb.write(A_CTRL, 1 | (mode << 1) | (late << 2))
                    await tb.write(A_CLKDIV, div)
                    await tb.write(A_CSTIME, cstime(r.randint(0, 3), r.randint(0, 3), r.randint(0, 3)))
                    await tb.write(A_ADDR, r.getrandbits(32))
                    nb = r.randint(1, 4)
                    await tb.write(A_LEN, nb)
                    if dw:
                        for i in range(nb):
                            await tb.write(A_TXDATA, r.getrandbits(8))
                    dummy = (0, 1, 2, 5, 15, 3, 8)[k % 7]
                    await tb.write(A_CMD, cmdw(r.getrandbits(8), amode, dummy, dw))
                    await tb.finish(3000)
                    await tb.idle(2)
                    if not dw:
                        for i in range(nb):
                            await tb.read(A_RXDATA)
                    await tb.write(A_INTSTAT, 1)
                    k += 1
    # LEN = 0 commands in both directions
    for dw in (0, 1):
        await tb.write(A_LEN, 0)
        await tb.write(A_CLKDIV, 0)
        await tb.write(A_CMD, cmdw(0x06, 0, 2, dw))
        await tb.finish(500)
    await tb.idle(5)


@cocotb.test()
async def test_div255(dut):
    tb = await make_tb(dut, 7)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 255)
    await tb.write(A_CSTIME, cstime(0, 0, 0))
    await tb.write(A_INTEN, 7)
    await tb.write(A_CMD, cmdw(0xA5))
    await tb.wait_not_busy(6000)
    await tb.write(A_CMD, cmdw(0x5A))
    await tb.idle(300)
    await tb.write(A_CTRL, 0x401)
    await tb.wait_not_busy(1000)
    await tb.idle(5)


@cocotb.test()
async def test_long_len(dut):
    tb = await make_tb(dut, 8)
    r = tb.rng
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_CSTIME, cstime(0, 0, 0))
    await tb.write(A_LEN, 0x0103)
    await tb.write(A_CMD, cmdw(0x03, 1, 0, 0))
    c = 0
    while tb.m.busy and c < 9000:
        if tb.m.rx and r.random() < 0.3:
            await tb.read(A_RXDATA)
            c += 2
        else:
            await tb.cycle()
            c += 1
    await tb.finish(10)
    await tb.drain_rx(1)
    # write direction, 0x101 bytes
    await tb.write(A_LEN, 0x0101)
    await tb.write(A_CMD, cmdw(0x02, 0, 0, 1))
    c = 0
    while tb.m.busy and c < 9000:
        if len(tb.m.tx) < 8 and r.random() < 0.3:
            await tb.write(A_TXDATA, r.getrandbits(8))
            c += 2
        else:
            await tb.cycle()
            c += 1
    await tb.finish(10)
    await tb.idle(5)


@cocotb.test()
async def test_poll_basic(dut):
    tb = await make_tb(dut, 202)
    r = tb.rng
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_INTEN, 5)
    tb.miso_p = 1.0
    await tb.write(A_CMD, cmdw(0x05, poll=1))
    await tb.idle(700)
    tb.miso_p = 0.0
    await tb.finish(1500)
    await tb.write(A_INTSTAT, 5)
    for i in range(32):
        bit = i % 8
        pol = (i >> 3) & 1
        tb.miso_p = r.choice([0.3, 0.5, 0.7])
        maxpoll = r.choice([0, 1, 2, 3, 5])
        interval = r.choice([0, 1, 2, 7, 20])
        await tb.write(A_CTRL, 1 | (r.getrandbits(2) << 1))
        await tb.write(A_CLKDIV, r.choice([0, 0, 1]))
        await tb.write(A_CSTIME, cstime(r.randint(0, 2), r.randint(0, 2), r.randint(0, 3)))
        await tb.write(A_LEN, r.choice([0, 1, 5]))
        await tb.write(A_ADDR, r.getrandbits(32))
        await tb.write(A_POLLCFG, pollcfg(bit, pol, maxpoll, interval) | (r.getrandbits(4) << 4))
        await tb.write(A_CMD, cmdw(r.getrandbits(8), r.choice([0, 0, 1, 2]),
                                   r.choice([0, 0, 1, 4]), r.getrandbits(1), 1))
        if i % 3 == 0:
            await tb.idle(20)
            await tb.write(A_POLLCFG, r.getrandbits(32))
            await tb.write(A_LEN, 3)
        await tb.finish(1200)
        await tb.write(A_INTSTAT, r.choice([1, 4, 5]))
        await tb.read(A_POLLSTAT)
    await tb.idle(5)


@cocotb.test()
async def test_poll_count_wrap(dut):
    tb = await make_tb(dut, 203)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_CSTIME, cstime(0, 0, 0))
    await tb.write(A_INTEN, 7)
    await tb.write(A_POLLCFG, pollcfg(7, 1, 0, 0))
    tb.miso_p = 0.0
    await tb.write(A_CMD, cmdw(0x05, poll=1))
    for i in range(12000):
        if tb.m.dcount >= 259 or not tb.m.busy:
            break
        await tb.cycle()
    tb.miso_p = 1.0
    await tb.finish(300)
    await tb.idle(5)


@cocotb.test()
async def test_poll_maxpoll255_and_interval(dut):
    tb = await make_tb(dut, 204)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_CSTIME, cstime(0, 0, 0))
    await tb.write(A_INTEN, 4)
    await tb.write(A_POLLCFG, pollcfg(3, 0, 255, 0))
    tb.miso_p = 1.0
    await tb.write(A_CMD, cmdw(0x70, poll=1))
    await tb.finish(12000)
    await tb.write(A_INTSTAT, 4)
    # long interval
    await tb.write(A_POLLCFG, pollcfg(0, 0, 2, 0x1234))
    await tb.write(A_CMD, cmdw(0x05, poll=1))
    await tb.finish(6500)
    await tb.write(A_INTSTAT, 4)
    # deselect time longer than interval
    await tb.write(A_CLKDIV, 1)
    await tb.write(A_CSTIME, cstime(0, 1, 7))
    await tb.write(A_POLLCFG, pollcfg(0, 0, 3, 5))
    await tb.write(A_CMD, cmdw(0x05, poll=1))
    await tb.finish(1000)
    # maxpoll 1
    await tb.write(A_POLLCFG, pollcfg(0, 0, 1, 5))
    await tb.write(A_CMD, cmdw(0x05, poll=1))
    await tb.finish(1000)
    await tb.idle(5)


@cocotb.test()
async def test_abort_sweep_read(dut):
    tb = await make_tb(dut, 11)
    r = tb.rng
    await tb.write(A_INTEN, 7)
    for div, mode, late, top in ((1, 0, 0, 84), (0, 1, 1, 46)):
        ctrl = 1 | (mode << 1) | (late << 2)
        await tb.write(A_CTRL, ctrl)
        await tb.write(A_CLKDIV, div)
        await tb.write(A_CSTIME, cstime(1, 1, 1))
        await tb.write(A_LEN, 1)
        for d in range(0, top):
            await tb.write(A_CMD, cmdw(0x9F, 0, 1, 0))
            await tb.idle(d)
            await tb.write(A_CTRL, 0x400 | ctrl, setup=False)
            await tb.write(A_CMD, cmdw(0x0B, 0, 0, 0), setup=(d % 2 == 0))
            await tb.finish(400)
            await tb.write(A_ERRSRC, (0x1F, 0x10, 0x04, 0x14)[d % 4])
            if d % 3 == 0:
                await tb.write(A_INTSTAT, 1)
    await tb.idle(5)


@cocotb.test()
async def test_abort_sweep_write_and_poll(dut):
    tb = await make_tb(dut, 12)
    r = tb.rng
    await tb.write(A_INTEN, 2)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_CSTIME, cstime(1, 2, 1))
    await tb.write(A_LEN, 2)
    for d in range(0, 46):
        await tb.write(A_TXDATA, r.getrandbits(8))
        await tb.write(A_CMD, cmdw(0xFF, 0, 0, 1))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x401, setup=False)
        await tb.finish(200)
        if d % 2:
            await tb.write(A_ERRSRC, 0x10)
    # abort with no command: only flushes
    await tb.write(A_TXDATA, 0x12)
    await tb.write(A_CTRL, 0x401)
    await tb.idle(3)
    await tb.write(A_ERRSRC, 0x1F)
    # polling
    tb.miso_p = 0.0
    await tb.write(A_CSTIME, cstime(0, 1, 2))
    await tb.write(A_POLLCFG, pollcfg(0, 1, 0, 9))
    await tb.write(A_LEN, 0)
    for d in range(0, 96):
        await tb.write(A_CMD, cmdw(0x05, poll=1))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x401, setup=False)
        await tb.write(A_CMD, cmdw(0x04), setup=(d % 2 == 0))
        await tb.finish(200)
        await tb.write(A_ERRSRC, 0x1F)
    await tb.idle(5)


@cocotb.test()
async def test_rx_backpressure(dut):
    tb = await make_tb(dut, 21)
    r = tb.rng
    await tb.write(A_CTRL, 1)
    await tb.write(A_CSTIME, cstime(0, 0, 0))
    await tb.write(A_INTEN, 3)
    for div, ds in ((0, list(range(0, 22))), (1, [0, 1, 2, 3] + list(range(26, 38)))):
        await tb.write(A_CLKDIV, div)
        await tb.write(A_LEN, 10)
        for d in ds:
            await tb.write(A_CMD, cmdw(0x03))
            for i in range(1500):
                if len(tb.m.rx) >= 7:
                    break
                await tb.cycle()
            await tb.idle(d)
            await tb.read(A_RXDATA, setup=False)
            await tb.service(2000)
            await tb.drain_rx(d % 2)
            await tb.write(A_ERRSRC, 0x1F)
    # RXCLR around the push edge
    await tb.write(A_CLKDIV, 0)
    for d in range(8, 22):
        await tb.write(A_CMD, cmdw(0x03))
        for i in range(1500):
            if len(tb.m.rx) >= 7:
                break
            await tb.cycle()
        await tb.idle(d)
        await tb.write(A_CTRL, 0x201, setup=False)
        await tb.service(2000)
        await tb.drain_rx(0)
    # RXUNF read racing with the first push
    await tb.write(A_LEN, 1)
    for d in range(28, 39):
        await tb.write(A_CMD, cmdw(0x03))
        await tb.idle(d)
        await tb.read(A_RXDATA, setup=False)
        await tb.finish(200)
        await tb.drain_rx(1)
        await tb.write(A_ERRSRC, 0x02)
    # stall for a long time, mode 3
    await tb.write(A_CTRL, 3)
    await tb.write(A_CLKDIV, 2)
    await tb.write(A_LEN, 9)
    await tb.write(A_CMD, cmdw(0x0B, 1, 3))
    await tb.idle(700)
    await tb.service(2000)
    await tb.drain_rx(1)
    await tb.idle(5)


@cocotb.test()
async def test_tx_backpressure(dut):
    tb = await make_tb(dut, 22)
    r = tb.rng
    await tb.write(A_CTRL, 1)
    await tb.write(A_CSTIME, cstime(0, 0, 0))
    await tb.write(A_INTEN, 3)
    await tb.write(A_LEN, 3)
    for div in (0, 1):
        await tb.write(A_CLKDIV, div)
        for d in range(0, 16 * (div + 1) + 6):
            await tb.write(A_TXDATA, r.getrandbits(8))
            await tb.write(A_CMD, cmdw(0x02, 0, 0, 1))
            for i in range(300):
                if not tb.m.tx:
                    break
                await tb.cycle()
            await tb.idle(d)
            await tb.write(A_TXDATA, r.getrandbits(8), setup=False)
            await tb.idle(r.randint(0, 5))
            await tb.service(600)
    # TXCLR around the decision edges
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_LEN, 2)
    for d in range(13, 38):
        await tb.write(A_TXDATA, r.getrandbits(8))
        await tb.write(A_TXDATA, r.getrandbits(8))
        await tb.write(A_CMD, cmdw(0x02, 0, 0, 1))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x101, setup=False)
        await tb.service(600)
        await tb.write(A_CTRL, 0x101)
    # TXOVF racing with a pop
    for d in range(13, 23):
        for i in range(8):
            await tb.write(A_TXDATA, r.getrandbits(8), setup=(i == 0))
        await tb.write(A_CMD, cmdw(0x02, 0, 0, 1))
        await tb.idle(d)
        await tb.write(A_TXDATA, r.getrandbits(8), setup=False)
        await tb.finish(300)
        await tb.read(A_STATUS)
        await tb.write(A_CTRL, 0x101)
        await tb.write(A_ERRSRC, 0x01)
    # overflow when idle
    for i in range(11):
        await tb.write(A_TXDATA, 0x30 + i)
    await tb.write(A_LEN, 8)
    await tb.write(A_CMD, cmdw(0x02, 0, 0, 1))
    await tb.finish(600)
    # long stall on empty TX in mode 3 with LATE
    await tb.write(A_CTRL, 7)
    await tb.write(A_CLKDIV, 2)
    await tb.write(A_LEN, 2)
    await tb.write(A_CMD, cmdw(0xAD, 0, 0, 1))
    await tb.idle(300)
    await tb.service(600)
    await tb.idle(5)


@cocotb.test()
async def test_flag_races(dut):
    tb = await make_tb(dut, 31)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_CSTIME, cstime(0, 0, 0))
    await tb.write(A_LEN, 0)
    await tb.write(A_INTEN, 7)
    await tb.write(A_CMD, cmdw(0x01))
    await tb.finish(100)
    for d in range(13, 23):
        await tb.write(A_CMD, cmdw(0x01))
        await tb.idle(d)
        await tb.write(A_INTSTAT, 7, setup=False)
        await tb.finish(100)
        await tb.idle(3)
    for d in range(13, 24):
        await tb.write(A_CMD, cmdw(0x01))
        await tb.idle(d)
        await tb.write(A_CMD, cmdw(0x80), setup=False)
        await tb.finish(100)
        await tb.write(A_ERRSRC, 0x04)
        await tb.write(A_INTSTAT, 1)
    # TIMEOUT race
    tb.miso_p = 0.0
    await tb.write(A_POLLCFG, pollcfg(0, 1, 1, 5))
    await tb.write(A_CMD, cmdw(0x05, poll=1))
    await tb.finish(100)
    for d in range(29, 40):
        await tb.write(A_CMD, cmdw(0x05, poll=1))
        await tb.idle(d)
        await tb.write(A_INTSTAT, 5, setup=False)
        await tb.finish(100)
        await tb.idle(3)
    # DONE race for polling match
    tb.miso_p = 1.0
    for d in range(29, 40):
        await tb.write(A_CMD, cmdw(0x05, poll=1))
        await tb.idle(d)
        await tb.write(A_INTSTAT, 5, setup=False)
        await tb.finish(100)
        await tb.idle(3)
    # ABORTED race
    await tb.write(A_CSTIME, cstime(0, 3, 0))
    for k in range(0, 8):
        await tb.write(A_CMD, cmdw(0x01))
        await tb.idle(6)
        await tb.write(A_CTRL, 0x401, setup=False)
        await tb.idle(k)
        await tb.write(A_ERRSRC, 0x1F, setup=False)
        await tb.finish(100)
        await tb.idle(3)
    # INTEN gating of each flag
    for en in range(8):
        await tb.write(A_INTEN, en)
        await tb.idle(3)
    await tb.write(A_ERRSRC, 0x1F)
    for en in range(8):
        await tb.write(A_INTEN, en)
        await tb.idle(3)
    await tb.write(A_INTSTAT, 2)
    await tb.write(A_INTSTAT, 1)
    for en in range(8):
        await tb.write(A_INTEN, en)
        await tb.idle(3)
    await tb.idle(5)


@cocotb.test()
async def test_errors(dut):
    tb = await make_tb(dut, 41)
    await tb.write(A_INTEN, 2)
    # BADCMD with EN = 0, fields still stored
    await tb.write(A_CMD, cmdw(0x9F, 1, 5, 1, 1))
    await tb.idle(4)
    await tb.read(A_CMD)
    await tb.read(A_ERRSRC)
    await tb.write(A_ERRSRC, 0x08)
    await tb.idle(3)
    await tb.write(A_CTRL, 1)
    # BADCMD with AMODE = 3
    await tb.write(A_CMD, cmdw(0x9F, 3, 0, 0))
    await tb.idle(4)
    await tb.read(A_CMD)
    # RXUNF
    await tb.read(A_RXDATA)
    await tb.idle(2)
    # TXOVF
    for i in range(10):
        await tb.write(A_TXDATA, 0xA0 + i)
    await tb.idle(2)
    # CMDBUSY (also with AMODE = 3 and EN = 0 while busy)
    await tb.write(A_LEN, 3)
    await tb.write(A_CMD, cmdw(0x02, 0, 0, 1))
    await tb.write(A_CMD, cmdw(0x77, 3, 2, 0))
    await tb.read(A_ERRSRC)
    # clear one at a time
    for b in (0x01, 0x02, 0x04, 0x08, 0x10):
        await tb.write(A_ERRSRC, b)
        await tb.read(A_ERRSRC)
        await tb.read(A_INTSTAT)
    await tb.write(A_CTRL, 0)
    await tb.write(A_CMD, cmdw(0x66, 0, 0, 0))
    await tb.finish(1000)
    await tb.read(A_ERRSRC)
    await tb.write(A_INTSTAT, 2)
    await tb.write(A_ERRSRC, 0)
    await tb.read(A_INTSTAT)
    # EN=0 does not affect a running command; start then disable
    await tb.write(A_CTRL, 1)
    await tb.write(A_LEN, 1)
    await tb.write(A_CMD, cmdw(0x9F, 0, 0, 0))
    await tb.write(A_CTRL, 0)
    await tb.finish(1000)
    await tb.write(A_CMD, cmdw(0x9F, 0, 0, 0))
    await tb.idle(5)
    await tb.read(A_RXDATA)
    await tb.read(A_RXDATA)
    await tb.write(A_ERRSRC, 0x1F)
    await tb.write(A_INTSTAT, 7)
    await tb.idle(5)


@cocotb.test()
async def test_deselect_and_capture(dut):
    tb = await make_tb(dut, 303)
    r = tb.rng
    await tb.write(A_CTRL, 1)
    await tb.write(A_LEN, 0)
    for d in range(0, 18):
        await tb.write(A_CTRL, 1)
        await tb.write(A_CLKDIV, 1)
        await tb.write(A_CSTIME, cstime(0, 0, 5))
        await tb.idle(14)
        await tb.write(A_CMD, cmdw(0x3C))
        if d % 2:
            await tb.idle(d)
            await tb.write(A_CSTIME, cstime(2, 1, 0))
            await tb.write(A_CLKDIV, 0)
            await tb.write(A_CTRL, 1 | (r.getrandbits(2) << 1))
        await tb.wait_not_busy(300)
        await tb.idle(d)
        await tb.write(A_CMD, cmdw(0xC3), setup=(d % 3 != 0))
        await tb.finish(300)
    for k in range(4):
        for which in range(3):
            await tb.write(A_CTRL, 1)
            await tb.write(A_CLKDIV, 2)
            await tb.write(A_CSTIME, cstime(1, 1, 1))
            await tb.idle(12)
            await tb.write(A_CMD, cmdw(0x81))
            await tb.idle(k)
            if which == 0:
                await tb.write(A_CLKDIV, 0, setup=False)
            elif which == 1:
                await tb.write(A_CSTIME, cstime(0, 3, 4), setup=False)
            else:
                await tb.write(A_CTRL, 7, setup=False)
            await tb.finish(400)
            await tb.write(A_CMD, cmdw(0x18), setup=False)
            await tb.finish(400)
    # mode toggling while idle and while waiting
    for i in range(4):
        await tb.write(A_CTRL, 1 | ((i & 1) << 1))
        await tb.idle(3)
    # maximum CSS / CSH / CSD
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_CSTIME, cstime(15, 15, 15))
    await tb.idle(20)
    await tb.write(A_CMD, cmdw(0x42))
    await tb.finish(300)
    await tb.write(A_CMD, cmdw(0x24), setup=False)
    await tb.write(A_CTRL, 3)
    await tb.finish(300)
    await tb.write(A_CSTIME, cstime(8, 4, 8))
    await tb.write(A_CMD, cmdw(0x24))
    await tb.finish(300)
    await tb.write(A_CMD, cmdw(0x24))
    await tb.finish(300)
    await tb.idle(5)


async def hard_reset_check(tb):
    dut = tb.dut
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.miso_i.value = 0
    await Timer(1, "ns")
    assert int(dut.cs_n_o.value) == 1, "cs_n_o not reset asynchronously"
    assert int(dut.sck_o.value) == 0, "sck_o not reset asynchronously"
    assert int(dut.mosi_o.value) == 0, "mosi_o not reset asynchronously"
    assert int(dut.IRQ.value) == 0, "IRQ not reset asynchronously"
    assert int(dut.PREADY.value) == 1
    for a, v in RESET_VALS:
        dut.PADDR.value = a
        await Timer(1, "ns")
        got = int(dut.PRDATA.value)
        assert got == v, "in reset, reg 0x%x reads 0x%x expected 0x%x" % (a, got, v)
    for a, d, ra, rv in ((A_CLKDIV, 0xAA, A_CLKDIV, 4), (A_TXDATA, 0x55, A_STATUS, 0x28),
                         (A_CTRL, 0x7, A_CTRL, 0), (A_INTEN, 0x7, A_INTEN, 0)):
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 1
        dut.PENABLE.value = 1
        dut.PWRITE.value = 1
        dut.PADDR.value = a
        dut.PWDATA.value = d
        await RisingEdge(dut.PCLK)
        await Timer(1, "ns")
        dut.PADDR.value = ra
        await Timer(1, "ns")
        got = int(dut.PRDATA.value)
        assert got == rv, "write during reset changed reg 0x%x: 0x%x" % (ra, got)
        assert int(dut.cs_n_o.value) == 1
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == 0
        assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.PRESETn.value = 1
    tb.m.reset()


@cocotb.test()
async def test_async_reset(dut):
    tb = await make_tb(dut, 55)
    r = tb.rng
    await tb.write(A_INTEN, 7)
    await tb.write(A_CMD, cmdw(0x00))
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 1)
    await tb.write(A_ADDR, 0xFFFFFFFF)
    await tb.write(A_POLLCFG, 0x12345678)
    await tb.write(A_LEN, 4)
    await tb.write(A_TXDATA, 0xFF)
    await tb.write(A_TXDATA, 0xFF)
    await tb.write(A_CMD, cmdw(0xFF, 2, 0, 1))
    for i in range(300):
        if tb.m.cs == 0 and tb.m.sck == 1 and tb.m.mosi == 1 and tb.m.irq == 1 and i > 20:
            break
        await tb.cycle()
    await hard_reset_check(tb)
    await tb.idle(3)
    for a, v in RESET_VALS:
        await tb.read(a)
    # normal operation after reset
    await tb.write(A_CTRL, 3)
    await tb.write(A_INTEN, 7)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_LEN, 10)
    await tb.write(A_CMD, cmdw(0x03, 1, 1, 0))
    for i in range(600):
        if tb.m.stall:
            break
        await tb.cycle()
    await tb.read(A_RXDATA)
    await tb.read(A_RXDATA)
    await tb.read(A_RXDATA)
    await tb.read(A_RXDATA)
    await tb.finish(300)
    await tb.idle(3)
    await hard_reset_check(tb)
    await tb.idle(3)
    await tb.write(A_CTRL, 1)
    await tb.write(A_LEN, 2)
    await tb.write(A_CMD, cmdw(0x9F))
    await tb.finish(1000)
    await tb.drain_rx(1)
    # reset while waiting between polls
    tb.miso_p = 1.0
    await tb.write(A_POLLCFG, pollcfg(0, 0, 0, 50))
    await tb.write(A_CMD, cmdw(0x05, poll=1))
    for i in range(600):
        if tb.m.cs == 1 and tb.m.pcount == 1:
            break
        await tb.cycle()
    await tb.idle(5)
    await hard_reset_check(tb)
    await tb.idle(3)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CMD, cmdw(0x9F))
    await tb.finish(1000)
    await tb.idle(5)


async def soak(tb, iters, divs):
    r = tb.rng
    tb.noise = True
    for i in range(iters):
        x = r.random()
        su = r.random() < 0.7
        if i % 400 == 0:
            tb.miso_p = r.choice([0.5, 0.5, 0.2, 0.8])
        if x < 0.14:
            c = cmdw(r.getrandbits(8), r.choice([0, 0, 0, 1, 1, 2, 2, 2, 3]),
                     r.choice([0, 0, 0, 1, 2, 3, 7, 15]), r.getrandbits(1),
                     1 if r.random() < 0.25 else 0)
            c |= r.getrandbits(32) & 0x7FFC0C00
            await tb.write(tb.al(A_CMD), c, setup=su)
        elif x < 0.30:
            for k in range(r.randint(1, 4)):
                await tb.write(tb.al(A_TXDATA), r.getrandbits(32), setup=(su or k == 0))
        elif x < 0.46:
            for k in range(r.randint(1, 3)):
                await tb.read(tb.al(A_RXDATA), setup=(su or k == 0))
        elif x < 0.52:
            v = (1 if r.random() < 0.92 else 0) | (r.getrandbits(2) << 1)
            y = r.random()
            if y < 0.08:
                v |= 0x100
            elif y < 0.16:
                v |= 0x200
            elif y < 0.30:
                v |= 0x400
            elif y < 0.33:
                v |= 0x300
            v |= r.getrandbits(32) & 0xFFFFF8F8
            await tb.write(tb.al(A_CTRL), v, setup=su)
        elif x < 0.56:
            await tb.write(A_CLKDIV, r.choice(divs) | (r.getrandbits(24) << 8), setup=su)
        elif x < 0.60:
            await tb.write(A_CSTIME, cstime(r.randint(0, 3), r.randint(0, 3), r.randint(0, 4))
                           | (r.getrandbits(12) << 20), setup=su)
        elif x < 0.64:
            await tb.write(A_LEN, r.choice([0, 1, 1, 2, 3, 5, 9, 12]), setup=su)
        elif x < 0.67:
            await tb.write(A_ADDR, r.getrandbits(32), setup=su)
        elif x < 0.71:
            await tb.write(A_POLLCFG, pollcfg(r.randint(0, 7), r.getrandbits(1),
                                              r.choice([0, 1, 2, 3]), r.choice([0, 1, 3, 10, 30]))
                           | (r.getrandbits(4) << 4), setup=su)
        elif x < 0.75:
            await tb.write(A_INTEN, r.getrandbits(32), setup=su)
        elif x < 0.79:
            await tb.write(A_INTSTAT, r.getrandbits(3), setup=su)
        elif x < 0.83:
            await tb.write(A_ERRSRC, r.getrandbits(5), setup=su)
        elif x < 0.88:
            await tb.read(tb.al(r.choice([0, 4, 8, 12, 16, 20, 24, 32, 36, 40, 44, 48, 52, 56,
                                          0x3C, 0x120, 0x41C, 0x81C])), setup=su)
        elif x < 0.90:
            await tb.write(r.choice([A_RXDATA, A_STATUS, A_POLLSTAT, A_ID, 0x3C, 0x100, 0x418,
                                     0x80C, 0x400, 0x234]), r.getrandbits(32), setup=su)
        else:
            await tb.idle(r.randint(1, 40))
    tb.noise = False
    await tb.finish(2000)
    await tb.drain_rx(1)
    await tb.idle(5)


@cocotb.test()
async def test_random_soak_fast(dut):
    tb = await make_tb(dut, 9001)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await soak(tb, 5000, [0, 0, 0, 1])


@cocotb.test()
async def test_random_soak_mixed(dut):
    tb = await make_tb(dut, 9002)
    await tb.write(A_CTRL, 1)
    await soak(tb, 5000, [0, 1, 1, 2, 3])


@cocotb.test()
async def test_random_soak_third(dut):
    tb = await make_tb(dut, 9003)
    await tb.write(A_CTRL, 5)
    await tb.write(A_CLKDIV, 1)
    await soak(tb, 3500, [0, 0, 1, 2])
