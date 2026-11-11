from random import Random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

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
ID_VAL = 0x53460102

IDLE, WAIT, SETUP, CELL, PAUSE, HOLD = range(6)


def cmdw(op, am=0, dm=0, dr=0, poll=0, go=1):
    return (op & 0xFF) | (am << 8) | (dm << 12) | (dr << 16) | (poll << 17) | (go << 31)


# ---------------------------------------------------------------- model
class Model:
    def reset(self):
        self.en = 0
        self.mode = 0
        self.late = 0
        self.div = 4
        self.cstime = 0x30101
        self.cmd = 0
        self.addr = 0
        self.len = 0
        self.pollcfg = 0x01000000
        self.inten = 0
        self.done = 0
        self.tmo = 0
        self.err = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.busy = 0
        self.stall = 0
        self.stall_x = False
        self.dcount = 0
        self.pcount = 0
        self.plast = 0
        self.sck = 0
        self.cs = 1
        self.mosi = 0
        self.s1 = 0
        self.s2 = 0
        self.phase = IDLE
        self.edge = 0
        self.last_rise = None
        self.last_d = 0
        self.target = 0
        self.aborted = False
        self.cnt = 0
        self.hc = 0
        self.t = 1
        self.css = 0
        self.csh = 0
        self.csd = 0
        self.fmode = 0
        self.flate = 0
        self.c_op = 0
        self.c_amode = 0
        self.c_dummy = 0
        self.c_dir = 0
        self.c_poll = 0
        self.c_addr = 0
        self.c_len = 0
        self.c_bit = 0
        self.c_pol = 0
        self.c_maxpoll = 0
        self.c_interval = 0
        self.abits = 0
        self.pre = 0
        self.nbytes = 0
        self.pos = 0
        self.indata = False
        self.db = 0
        self.bi = 0
        self.half = 0
        self.shift = 0
        self.dbyte = 0
        self.o_tx = []
        self.o_rx = []
        self.c_rx_pop = False
        self.c_rxflush = False
        self.c_omode = 0
        self.c_s2 = 0
        self.c_E = 0
        self.e_pop = False
        self.e_push = None
        self.e_done = 0
        self.e_tmo = 0
        self.e_abt = 0

    def status(self):
        tl = len(self.tx)
        rl = len(self.rx)
        v = self.busy | (self.stall << 1)
        v |= (1 if tl == 8 else 0) << 2
        v |= (1 if tl == 0 else 0) << 3
        v |= (1 if rl == 8 else 0) << 4
        v |= (1 if rl == 0 else 0) << 5
        v |= tl << 8
        v |= rl << 12
        v |= self.dcount << 16
        return v

    def prdata(self, paddr):
        a = (paddr >> 2) & 0x3FF
        if a == 0:
            return self.en | (self.mode << 1) | (self.late << 2)
        if a == 1:
            return self.div
        if a == 2:
            return self.cstime
        if a == 3:
            return self.cmd
        if a == 4:
            return self.addr
        if a == 5:
            return self.len
        if a == 7:
            return self.rx[0] if self.rx else 0
        if a == 8:
            return self.status()
        if a == 9:
            return self.pollcfg
        if a == 10:
            return self.plast | (self.pcount << 8)
        if a == 11:
            return self.inten
        if a == 12:
            return self.done | ((1 if self.err else 0) << 1) | (self.tmo << 2)
        if a == 13:
            return self.err
        if a == 14:
            return ID_VAL
        return 0

    def edges_to_rise(self):
        if self.phase != HOLD:
            return None
        return (self.t - self.cnt) + (self.csh - self.hc) * self.t

    # --- engine helpers
    def end_cmd(self):
        self.busy = 0
        self.phase = IDLE
        self.aborted = False

    def go_hold(self):
        self.phase = HOLD
        self.hc = 0
        self.sck = self.fmode

    def pre_bit(self, p):
        if p < 8:
            return (self.c_op >> (7 - p)) & 1
        p -= 8
        if p < self.abits:
            return (self.c_addr >> (self.abits - 1 - p)) & 1
        return 0

    def start_pre_cell(self):
        self.phase = CELL
        self.half = 0
        self.sck = 0
        self.mosi = self.pre_bit(self.pos)

    def start_data_cell(self):
        self.phase = CELL
        self.half = 0
        self.sck = 0
        if self.c_dir == 1 and self.c_poll == 0:
            self.mosi = (self.dbyte >> (7 - self.bi)) & 1
        else:
            self.mosi = 0

    def sample(self):
        if self.indata:
            self.shift = ((self.shift << 1) | self.c_s2) & 0xFF

    def decide(self):
        ok = True
        dbyte = 0
        if self.c_poll:
            ok = True
        elif self.c_dir == 1:
            if len(self.o_tx) > 0:
                ok = True
                self.e_pop = True
                dbyte = self.o_tx[0]
            else:
                ok = False
        else:
            lvl = len(self.o_rx)
            if self.c_rxflush:
                after = 0
            else:
                after = lvl
                if self.c_rx_pop and lvl > 0:
                    after -= 1
                if self.e_push is not None and lvl < 8:
                    after += 1
            ok = after < 8
        if ok:
            if self.phase == PAUSE:
                self.stall = 0
                self.stall_x = False
            self.dbyte = dbyte
            self.bi = 0
            self.shift = 0
            self.indata = True
            self.start_data_cell()
        else:
            self.phase = PAUSE
            self.sck = self.fmode
            self.stall = 1
            self.stall_x = False

    def end_cell(self):
        if not self.indata:
            self.pos += 1
            if self.pos < self.pre:
                self.start_pre_cell()
            elif self.nbytes > 0:
                self.db = 0
                self.decide()
            else:
                self.go_hold()
        else:
            self.bi += 1
            if self.bi < 8:
                self.start_data_cell()
            else:
                self.dcount = (self.dcount + 1) & 0xFFFF
                if self.c_poll:
                    self.plast = self.shift & 0xFF
                    self.pcount = (self.pcount + 1) & 0xFF
                elif self.c_dir == 0:
                    self.e_push = self.shift & 0xFF
                self.db += 1
                if self.db < self.nbytes:
                    self.decide()
                else:
                    self.go_hold()

    def frame_end(self):
        E = self.c_E
        self.cs = 1
        self.sck = self.c_omode
        self.mosi = 0
        self.last_rise = E
        self.last_d = (self.csd + 1) * self.t
        if self.aborted:
            self.e_abt = 1
            self.end_cmd()
        elif not self.c_poll:
            self.e_done = 1
            self.end_cmd()
        elif ((self.plast >> self.c_bit) & 1) == self.c_pol:
            self.e_done = 1
            self.end_cmd()
        elif self.c_maxpoll != 0 and self.pcount == self.c_maxpoll:
            self.e_tmo = 1
            self.end_cmd()
        else:
            self.phase = WAIT
            self.target = E + max(self.last_d, self.c_interval)

    def tick(self):
        ph = self.phase
        if ph == SETUP:
            self.hc += 1
            if self.hc == self.css + 1:
                self.pos = 0
                self.indata = False
                self.start_pre_cell()
        elif ph == CELL:
            if self.half == 0:
                self.half = 1
                self.sck = 1
                if not self.flate:
                    self.sample()
            else:
                if self.flate:
                    self.sample()
                self.end_cell()
        elif ph == PAUSE:
            self.decide()
        elif ph == HOLD:
            self.hc += 1
            if self.hc == self.csh + 1:
                self.frame_end()

    def start_cmd(self, wd, E):
        self.busy = 1
        self.dcount = 0
        self.pcount = 0
        self.c_op = wd & 0xFF
        self.c_amode = (wd >> 8) & 3
        self.c_dummy = (wd >> 12) & 0xF
        self.c_dir = (wd >> 16) & 1
        self.c_poll = (wd >> 17) & 1
        self.c_addr = self.addr
        self.c_len = self.len
        pc = self.pollcfg
        self.c_bit = pc & 7
        self.c_pol = (pc >> 3) & 1
        self.c_maxpoll = (pc >> 8) & 0xFF
        self.c_interval = (pc >> 16) & 0xFFFF
        self.abits = 24 if self.c_amode == 1 else (32 if self.c_amode == 2 else 0)
        self.pre = 8 + self.abits + self.c_dummy
        self.nbytes = 1 if self.c_poll else self.c_len
        self.phase = WAIT
        self.aborted = False
        if self.last_rise is None:
            self.target = E + 1
        else:
            self.target = max(E + 1, self.last_rise + self.last_d)

    def step(self, psel, pen, pwr, paddr, wd, miso):
        self.edge += 1
        E = self.edge
        wd &= 0xFFFFFFFF
        a = (paddr >> 2) & 0x3FF
        wr = bool(psel and pen and pwr)
        rd = bool(psel and pen and not pwr)
        o_en = self.en
        o_mode = self.mode
        o_late = self.late
        o_div = self.div
        o_cst = self.cstime
        o_busy = self.busy
        self.o_tx = list(self.tx)
        self.o_rx = list(self.rx)
        irq_next = 1 if ((self.done and (self.inten & 1)) or (self.err and (self.inten & 2))
                         or (self.tmo and (self.inten & 4))) else 0
        self.c_s2 = self.s2
        self.s2 = self.s1
        self.s1 = miso
        ctrlw = wr and a == 0
        txclr = ctrlw and ((wd >> 8) & 1) == 1
        rxclr = ctrlw and ((wd >> 9) & 1) == 1
        abort = ctrlw and ((wd >> 10) & 1) == 1
        self.c_rx_pop = rd and a == 7
        self.c_rxflush = rxclr or abort
        self.c_omode = o_mode
        self.c_E = E
        self.e_pop = False
        self.e_push = None
        self.e_done = 0
        self.e_tmo = 0
        self.e_abt = 0
        set_err = 0

        ph = self.phase
        if ph == IDLE or ph == WAIT:
            self.sck = o_mode
            if ph == WAIT:
                if abort:
                    self.e_abt = 1
                    self.end_cmd()
                elif E >= self.target:
                    self.cs = 0
                    self.t = o_div + 1
                    self.css = o_cst & 0xF
                    self.csh = (o_cst >> 8) & 0xF
                    self.csd = (o_cst >> 16) & 0xF
                    self.fmode = o_mode
                    self.flate = o_late
                    self.phase = SETUP
                    self.cnt = 0
                    self.hc = 0
                    self.indata = False
        else:
            if abort and ph != HOLD:
                if ph == PAUSE:
                    self.stall_x = True
                self.phase = HOLD
                self.cnt = 0
                self.hc = 0
                self.sck = self.fmode
                self.aborted = True
            else:
                if abort:
                    self.aborted = True
                self.cnt += 1
                if self.cnt >= self.t:
                    self.cnt = 0
                    self.tick()

        if wr and a == 3:
            self.cmd = wd & 0x3F3FF
            if (wd >> 31) & 1:
                if o_busy:
                    set_err |= 4
                elif (not o_en) or ((wd >> 8) & 3) == 3:
                    set_err |= 8
                else:
                    self.start_cmd(wd, E)

        # TX FIFO
        lvl = len(self.o_tx)
        new = list(self.o_tx)
        if self.e_pop:
            new.pop(0)
        if wr and a == 6:
            if lvl == 8:
                set_err |= 1
            else:
                new.append(wd & 0xFF)
        if txclr or abort:
            new = []
        self.tx = new
        # RX FIFO
        lvl = len(self.o_rx)
        new = list(self.o_rx)
        if self.c_rx_pop:
            if lvl == 0:
                set_err |= 2
            else:
                new.pop(0)
        if self.e_push is not None and lvl < 8:
            new.append(self.e_push)
        if rxclr or abort:
            new = []
        self.rx = new

        clr_i = (wd & 5) if (wr and a == 12) else 0
        clr_e = (wd & 0x1F) if (wr and a == 13) else 0
        if self.e_done:
            self.done = 1
        elif clr_i & 1:
            self.done = 0
        if self.e_tmo:
            self.tmo = 1
        elif clr_i & 4:
            self.tmo = 0
        set_err |= self.e_abt << 4
        self.err = ((self.err & ~clr_e) | set_err) & 0x1F

        if wr:
            if a == 0:
                self.en = wd & 1
                self.mode = (wd >> 1) & 1
                self.late = (wd >> 2) & 1
            elif a == 1:
                self.div = wd & 0xFF
            elif a == 2:
                self.cstime = wd & 0xF0F0F
            elif a == 4:
                self.addr = wd
            elif a == 5:
                self.len = wd & 0xFFFF
            elif a == 9:
                self.pollcfg = wd & 0xFFFFFF0F
            elif a == 11:
                self.inten = wd & 7
        self.irq = irq_next


# ---------------------------------------------------------------- harness
async def start(dut):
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


class TB:
    def init(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = Random(seed)
        self.cur_addr = 0
        self.ncyc = 0
        self.miso_fn = None

    def mon_addr(self):
        r = self.rng
        x = r.random()
        if x < 0.5:
            off = r.choice((STATUS, INTSTAT, ERRSRC, POLLSTAT, RXDATA, STATUS, CTRL))
        elif x < 0.9:
            off = r.randrange(0, 0x40, 4)
        else:
            off = r.randrange(0x40, 0x1000, 4)
        if r.random() < 0.2:
            off |= r.getrandbits(20) << 12
        if r.random() < 0.2:
            off |= r.randrange(4)
        return off

    def mk_addr(self, off):
        r = self.rng
        if r.random() < 0.2:
            off |= r.getrandbits(20) << 12
        if r.random() < 0.2:
            off |= r.randrange(4)
        return off

    def check(self):
        d = self.dut
        m = self.m
        got = (int(d.sck_o.value), int(d.cs_n_o.value), int(d.mosi_o.value),
               int(d.IRQ.value), int(d.PREADY.value))
        exp = (m.sck, m.cs, m.mosi, m.irq, 1)
        assert got == exp, ("cycle " + str(self.ncyc) + ": (sck,cs_n,mosi,irq,pready) got "
                            + str(got) + " expected " + str(exp) + " phase " + str(m.phase))
        pr = int(d.PRDATA.value)
        ep = m.prdata(self.cur_addr)
        mask = 0xFFFFFFFF
        if m.stall_x and ((self.cur_addr >> 2) & 0x3FF) == 8:
            mask &= ~2
        assert ((pr ^ ep) & mask) == 0, ("cycle " + str(self.ncyc) + ": PRDATA at addr "
                                         + hex(self.cur_addr) + " got " + hex(pr)
                                         + " expected " + hex(ep))
        return pr

    async def cycle(self, psel=None, pen=0, pwr=0, addr=None, wd=None):
        r = self.rng
        if psel is None:
            psel, pen = r.choice(((0, 0), (0, 0), (0, 0), (1, 0), (0, 1)))
            pwr = r.randrange(2)
        if addr is None:
            addr = self.mon_addr()
        if wd is None:
            wd = r.getrandbits(32)
        miso = self.miso_fn() if self.miso_fn is not None else r.randrange(2)
        d = self.dut
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = wd
        d.miso_i.value = miso
        self.cur_addr = addr
        await RisingEdge(d.PCLK)
        self.m.step(psel, pen, pwr, addr, wd, miso)
        await FallingEdge(d.PCLK)
        self.ncyc += 1
        return self.check()

    async def wr(self, off, data):
        addr = self.mk_addr(off)
        data &= 0xFFFFFFFF
        await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def rd(self, off):
        addr = self.mk_addr(off)
        v = await self.cycle(1, 0, 0, addr)
        await self.cycle(1, 1, 0, addr)
        return v

    async def idle(self, n):
        for _ in range(n):
            await self.cycle()

    async def wait_until(self, fn, maxc, what="condition"):
        n = 0
        while not fn():
            await self.cycle()
            n += 1
            assert n <= maxc, "timeout waiting for " + what

    async def wait_idle(self, maxc=20000):
        await self.wait_until(lambda: not self.m.busy, maxc, "idle")

    async def drain(self):
        n = 0
        while self.m.rx:
            await self.rd(RXDATA)
            n += 1
            assert n < 100


async def tb_start(dut, seed):
    await start(dut)
    tb = TB()
    tb.init(dut, seed)
    tb.check()
    return tb


async def config(tb, div=0, css=0, csh=0, csd=0, mode=0, late=0, en=1):
    await tb.wr(CLKDIV, div | (tb.rng.getrandbits(24) << 8))
    await tb.wr(CSTIME, css | (csh << 8) | (csd << 16))
    await tb.wr(CTRL, en | (mode << 1) | (late << 2))


# ---------------------------------------------------------------- tests
@cocotb.test()
async def test_registers(dut):
    tb = await tb_start(dut, 11)
    r = tb.rng
    await tb.idle(4)
    for off in range(0, 0x40, 4):
        await tb.rd(off)
    for a in (0x1038, 0xFFFFF038, 0x3B, 0x800, 0xFFC, 0x3C, 0x21, 0x22, 0x23):
        await tb.rd(a)
    for off in (CLKDIV, CSTIME, ADDR, LEN, POLLCFG, INTEN, CTRL):
        for _ in range(3):
            v = r.getrandbits(32)
            if off == CTRL:
                v &= ~0x400
            await tb.wr(off, v)
            await tb.rd(off)
        await tb.wr(off, 0xFFFFFFFF if off != CTRL else 0xFFFFF8FF)
        await tb.rd(off)
        await tb.wr(off, 0)
        await tb.rd(off)
    for _ in range(4):
        await tb.wr(CMD, r.getrandbits(32) & 0x7FFFFFFF)
        await tb.rd(CMD)
    await tb.wr(CMD, 0x7FFFFFFF)
    await tb.rd(CMD)
    # writes to read-only / unmapped
    await tb.wr(ADDR, 0x12345678)
    for off in (STATUS, POLLSTAT, IDREG, RXDATA, 0x3C, 0x40, 0x100, 0xFFC):
        await tb.wr(off, 0xFFFFFFFF)
        for o2 in range(0, 0x40, 4):
            await tb.cycle(0, 0, 0, o2)
    # setup-only / non-access cycles with write must have no effect
    for off in (CLKDIV, ADDR, INTEN, TXDATA):
        await tb.cycle(1, 0, 1, off, 0xFFFFFFFF)
        await tb.cycle(0, 1, 1, off, 0xFFFFFFFF)
        await tb.rd(off)
    # BADCMD with EN=0
    await tb.wr(CTRL, 0)
    await tb.wr(LEN, 0)
    await tb.wr(CMD, cmdw(0x9F))
    await tb.rd(ERRSRC)
    await tb.wr(CTRL, 1)
    await tb.wr(CMD, cmdw(0x9F, 3))
    await tb.rd(CMD)
    await tb.rd(INTSTAT)
    await tb.wr(ERRSRC, 0)
    await tb.wr(INTSTAT, 0x2)
    await tb.wr(ERRSRC, 0x8)
    await tb.rd(INTSTAT)
    # mode toggling while idle: sck follows one cycle later
    for v in (2, 0, 2, 2, 0, 6, 1):
        await tb.wr(CTRL, v)
        await tb.idle(2)
    await tb.wr(CTRL, 0)
    await tb.idle(3)


@cocotb.test()
async def test_errors_irq(dut):
    tb = await tb_start(dut, 9)
    await tb.wr(INTEN, 2)
    await tb.rd(RXDATA)
    await tb.idle(3)
    await tb.wr(ERRSRC, 0x1D)
    await tb.idle(2)
    await tb.wr(ERRSRC, 2)
    await tb.idle(2)
    for i in range(10):
        await tb.wr(TXDATA, 0xA0 + i)
        await tb.rd(STATUS)
    await tb.wr(TXDATA, 0x55)
    await tb.wr(CTRL, 0x100)
    await tb.rd(STATUS)
    await tb.wr(CMD, cmdw(1))
    await tb.wr(CTRL, 1)
    await tb.wr(CMD, cmdw(1, 3))
    await tb.wr(LEN, 0)
    await config(tb, div=1, css=2, csh=2, csd=1)
    await tb.wr(CMD, cmdw(0x9F))
    await tb.wr(CMD, cmdw(0x9F))
    await tb.wr(CMD, cmdw(0x9F, 3, 0, 0, 0, 0))
    await tb.wait_idle()
    await tb.rd(CMD)
    for ie in (1, 0, 4, 7, 3, 2, 0):
        await tb.wr(INTEN, ie)
        await tb.idle(2)
    await tb.wr(INTEN, 7)
    await tb.wr(INTSTAT, 4)
    await tb.idle(2)
    await tb.wr(INTSTAT, 1)
    await tb.idle(2)
    await tb.wr(ERRSRC, 0x10)
    await tb.wr(ERRSRC, 0x0F)
    await tb.idle(3)
    # RX/TX clear through CTRL bits keep EN/MODE/LATE
    for i in range(5):
        await tb.wr(TXDATA, i)
    await tb.wr(CTRL, 0x207)
    await tb.rd(CTRL)
    await tb.wr(CTRL, 0x103)
    await tb.rd(STATUS)
    await tb.idle(3)


async def run_read(tb, op, am, dm, ln, rdprob):
    r = tb.rng
    await tb.wr(ADDR, r.getrandbits(32))
    await tb.wr(LEN, ln)
    await tb.wr(CMD, cmdw(op, am, dm, 0, 0))
    n = 0
    while tb.m.busy:
        if tb.m.rx and r.random() < rdprob:
            await tb.rd(RXDATA)
        else:
            await tb.cycle()
        n += 1
        assert n < 30000
    await tb.drain()
    await tb.wr(INTSTAT, 1)


async def run_write(tb, op, am, dm, ln, prefill, pushprob):
    r = tb.rng
    await tb.wr(ADDR, r.getrandbits(32))
    await tb.wr(LEN, ln)
    pushed = 0
    for _ in range(min(prefill, ln)):
        await tb.wr(TXDATA, r.getrandbits(32))
        pushed += 1
    await tb.wr(CMD, cmdw(op, am, dm, 1, 0))
    n = 0
    while tb.m.busy:
        if pushed < ln and len(tb.m.tx) < 8 and r.random() < pushprob:
            await tb.wr(TXDATA, r.getrandbits(32))
            pushed += 1
        else:
            await tb.cycle()
        n += 1
        assert n < 30000
    await tb.wr(INTSTAT, 1)


@cocotb.test()
async def test_read_cmds(dut):
    tb = await tb_start(dut, 21)
    await tb.wr(INTEN, 1)
    cfgs = [
        (0, 0, 0, 0, 0, 0, 0x03, 1, 0, 4),
        (1, 1, 2, 3, 1, 0, 0x0B, 1, 8, 3),
        (2, 3, 0, 0, 0, 1, 0x13, 2, 0, 2),
        (0, 0, 1, 1, 1, 1, 0x6B, 2, 15, 5),
        (3, 2, 1, 0, 0, 0, 0x9F, 0, 0, 3),
        (0, 15, 15, 15, 0, 1, 0x5A, 0, 3, 1),
        (1, 0, 0, 0, 1, 0, 0x03, 1, 0, 0),
        (0, 1, 0, 2, 0, 0, 0x0C, 0, 2, 10),
    ]
    for (div, css, csh, csd, mode, late, op, am, dm, ln) in cfgs:
        await config(tb, div, css, csh, csd, mode, late)
        await run_read(tb, op, am, dm, ln, 0.1)
    # back-to-back commands without gap
    await config(tb, 0, 0, 0, 4, 0, 0)
    for k in range(4):
        await tb.wr(LEN, 1)
        await tb.wr(CMD, cmdw(0x03 + k, 0, 0, 0, 0))
        await tb.wait_idle()
        await tb.drain()


@cocotb.test()
async def test_write_cmds(dut):
    tb = await tb_start(dut, 31)
    await tb.wr(INTEN, 3)
    cfgs = [
        (0, 0, 0, 0, 0, 0, 0x02, 1, 0, 4, 4),
        (1, 1, 1, 1, 1, 0, 0x32, 2, 2, 6, 2),
        (2, 0, 2, 0, 0, 1, 0x12, 0, 0, 3, 0),
        (0, 2, 0, 3, 1, 1, 0x06, 0, 0, 0, 0),
        (0, 0, 0, 0, 0, 0, 0x02, 1, 4, 12, 8),
        (3, 0, 0, 0, 1, 0, 0xD8, 2, 0, 2, 2),
    ]
    for (div, css, csh, csd, mode, late, op, am, dm, ln, pre) in cfgs:
        await config(tb, div, css, csh, csd, mode, late)
        await run_write(tb, op, am, dm, ln, pre, 0.08)
        await tb.idle(3)


@cocotb.test()
async def test_backpressure(dut):
    tb = await tb_start(dut, 41)
    r = tb.rng
    await tb.wr(INTEN, 1)
    # read stalls with full RX FIFO
    await config(tb, 2, 0, 1, 0, 0, 0)
    await tb.wr(LEN, 14)
    await tb.wr(CMD, cmdw(0x03, 0, 0, 0, 0))
    await tb.wait_until(lambda: tb.m.stall == 1, 3000, "stall")
    await tb.idle(20)
    while tb.m.busy:
        if tb.m.rx and r.random() < 0.15:
            await tb.rd(RXDATA)
        else:
            await tb.cycle()
    await tb.drain()
    # mode 3 read with late sampling and rxclr while stalled
    await config(tb, 1, 1, 0, 1, 1, 1)
    await tb.wr(LEN, 11)
    await tb.wr(CMD, cmdw(0x0B, 1, 8, 0, 0))
    await tb.wait_until(lambda: tb.m.stall == 1, 3000, "stall")
    await tb.idle(7)
    await tb.wr(CTRL, 0x203)
    await tb.wait_idle()
    await tb.drain()
    # write stalls with empty TX FIFO
    await config(tb, 1, 0, 0, 0, 0, 0)
    await tb.wr(LEN, 6)
    await tb.wr(CMD, cmdw(0x02, 0, 0, 1, 0))
    await tb.wait_until(lambda: tb.m.stall == 1, 3000, "stall")
    for _ in range(6):
        await tb.idle(r.randint(0, 25))
        await tb.wr(TXDATA, r.getrandbits(8))
    await tb.wait_idle()
    # write: TXCLR while running (byte taken at flush edge still sent)
    await tb.wr(LEN, 5)
    for i in range(3):
        await tb.wr(TXDATA, 0xC3 ^ i)
    await tb.wr(CMD, cmdw(0x02, 0, 0, 1, 0))
    await tb.idle(30)
    st = int(dut.u_eng.state.value); dc = int(dut.u_eng.dcount.value); tl = int(dut.u_txf.level.value)
    print(f"AUDIT before TXCLR: engine state={st} dcount={dc} txlvl={tl}")
    await tb.wr(CTRL, 0x101)
    await tb.idle(30)
    for i in range(4):
        await tb.wr(TXDATA, 0x5A + i)
        await tb.idle(5)
    await tb.idle(200)
    st = int(dut.u_eng.state.value); dc = int(dut.u_eng.dcount.value); tl = int(dut.u_txf.level.value)
    print(f"AUDIT after 4 pushes + 200 cycles: engine state={st} stall={int(dut.u_eng.stall.value)} dcount={dc} txlvl={tl} model_busy={tb.m.busy}")
    await tb.wr(TXDATA, 0x77)  # AUDIT FIX: TXCLR flushed all 3 bytes before the first data byte, so LEN=5 needs a 5th byte
    await tb.wait_idle()
    await tb.wr(CTRL, 0x101)


@cocotb.test()
async def test_poll(dut):
    tb = await tb_start(dut, 51)
    r = tb.rng
    await tb.wr(INTEN, 7)
    await config(tb, 1, 0, 1, 2, 0, 0)
    for i in range(8):
        await config(tb, r.choice((0, 1, 2)), r.randrange(3), r.randrange(3), r.randrange(4),
                     r.randrange(2), r.randrange(2))
        bit = r.randrange(8)
        pol = r.randrange(2)
        iv = r.choice((0, 3, 25, 70))
        mp = r.choice((0, 0, 2, 3))
        await tb.wr(POLLCFG, bit | (pol << 3) | (mp << 8) | (iv << 16) | 0xF0)
        await tb.wr(LEN, r.randrange(4))
        await tb.wr(CMD, cmdw(0x05, r.choice((0, 1, 2)), r.choice((0, 2)), r.randrange(2), 1))
        await tb.idle(5)
        await tb.wr(POLLCFG, r.getrandbits(8) << 8)
        await tb.wait_idle(10000)
        await tb.rd(POLLSTAT)
        await tb.wr(INTSTAT, 5)
    # timeout
    tb.miso_fn = lambda: 0
    await config(tb, 0, 0, 0, 1, 0, 0)
    await tb.wr(POLLCFG, 0 | (1 << 3) | (3 << 8) | (5 << 16))
    await tb.wr(CMD, cmdw(0x05, 0, 0, 0, 1))
    await tb.wait_idle()
    await tb.idle(4)
    await tb.wr(INTSTAT, 4)
    # immediate match
    tb.miso_fn = lambda: 1
    await tb.wr(POLLCFG, 5 | (1 << 3) | (1 << 8))
    await tb.wr(CMD, cmdw(0x05, 0, 0, 0, 1))
    await tb.wait_idle()
    # MAXPOLL=1 no match -> timeout after one read
    tb.miso_fn = lambda: 0
    await tb.wr(POLLCFG, 7 | (1 << 3) | (1 << 8) | (2 << 16))
    await tb.wr(CMD, cmdw(0x05, 1, 1, 0, 1))
    await tb.wait_idle()
    # match on pol=0 with miso 0
    await tb.wr(POLLCFG, 3 | (0 << 3) | (4 << 8))
    await tb.wr(CMD, cmdw(0x05, 0, 0, 0, 1))
    await tb.wait_idle()
    tb.miso_fn = None
    await tb.idle(5)


@cocotb.test()
async def test_poll_wrap(dut):
    tb = await tb_start(dut, 61)
    tb.miso_fn = lambda: 0
    await config(tb, 0, 0, 0, 0, 0, 0)
    await tb.wr(POLLCFG, 0 | (1 << 3) | (0 << 8) | (0 << 16))
    await tb.wr(INTEN, 7)
    await tb.wr(CMD, cmdw(0x05, 0, 0, 0, 1))
    await tb.wait_until(lambda: tb.m.dcount >= 259, 12000, "wrap")
    await tb.idle(10)
    await tb.wr(CTRL, 0x401)
    await tb.wait_idle()
    await tb.idle(3)


@cocotb.test()
async def test_abort_sweep(dut):
    tb = await tb_start(dut, 71)
    r = tb.rng
    await tb.wr(INTEN, 7)
    # read, T=1
    await config(tb, 0, 1, 1, 6, 0, 0)
    await tb.wr(LEN, 1)
    for k in range(0, 48):
        await tb.wr(CMD, cmdw(0x03, 0, 1, 0, 0))
        await tb.idle(k)
        await tb.wr(CTRL, 0x401)
        await tb.wait_idle(500)
        await tb.wr(ERRSRC, 0x1F)
        await tb.wr(INTSTAT, 5)
        await tb.drain()
    # write with stall, T=2, mode 3
    await config(tb, 1, 0, 2, 2, 1, 1)
    await tb.wr(LEN, 2)
    for k in range(0, 80, 2):
        await tb.wr(TXDATA, r.getrandbits(8))
        await tb.wr(CMD, cmdw(0x02, 0, 0, 1, 0))
        await tb.idle(k)
        await tb.wr(CTRL, 0x403)
        await tb.wait_idle(800)
        await tb.wr(ERRSRC, 0x1F)
        await tb.wr(INTSTAT, 5)
        await tb.wr(CTRL, 0x103)
    # polling, never matching
    tb.miso_fn = lambda: 0
    await config(tb, 0, 0, 1, 0, 0, 1)
    await tb.wr(POLLCFG, 0 | (1 << 3) | (3 << 8) | (10 << 16))
    for k in range(0, 150, 3):
        await tb.wr(CMD, cmdw(0x05, 0, 0, 0, 1))
        await tb.idle(k)
        await tb.wr(CTRL, 0x401)
        await tb.wait_idle(800)
        await tb.wr(ERRSRC, 0x1F)
        await tb.wr(INTSTAT, 5)
    tb.miso_fn = None
    # abort while idle: only flushes
    for i in range(3):
        await tb.wr(TXDATA, i)
    await tb.wr(CTRL, 0x401)
    await tb.idle(3)


@cocotb.test()
async def test_coincidence(dut):
    tb = await tb_start(dut, 81)
    r = tb.rng
    await tb.wr(INTEN, 7)
    await config(tb, 0, 0, 1, 0, 0, 0)
    await tb.wr(LEN, 0)
    # DONE set vs clear at same edge
    for k in range(0, 26):
        await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
        await tb.idle(k)
        await tb.wr(INTSTAT, 1)
        await tb.wait_idle()
        await tb.idle(2)
        await tb.wr(INTSTAT, 1)
    # targeted: clear exactly at rise, abort exactly at rise
    for csh in (1, 3):
        await config(tb, 1, 0, csh, 0, 0, 0)
        await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
        await tb.wait_until(lambda: tb.m.edges_to_rise() == 2, 2000, "rise")
        await tb.wr(INTSTAT, 1)
        await tb.idle(3)
        await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
        await tb.wait_until(lambda: tb.m.edges_to_rise() == 2, 2000, "rise")
        await tb.wr(CTRL, 0x401)
        await tb.idle(3)
        await tb.wr(ERRSRC, 0x10)
        await tb.wr(INTSTAT, 1)
    # abort exactly at would-be frame start
    await config(tb, 0, 0, 0, 15, 0, 0)
    await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
    await tb.wait_idle()
    await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
    await tb.wait_until(lambda: tb.m.phase == WAIT and tb.m.target - tb.m.edge == 2, 200, "fall")
    await tb.wr(CTRL, 0x401)
    await tb.idle(20)
    # ABORTED set vs clear
    await config(tb, 0, 0, 2, 0, 0, 0)
    for k in range(0, 8):
        await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
        await tb.idle(5)
        await tb.wr(CTRL, 0x401)
        await tb.idle(k)
        await tb.wr(ERRSRC, 0x10)
        await tb.wait_idle()
        await tb.wr(ERRSRC, 0x1F)
    # start vs deselect time
    await config(tb, 1, 0, 0, 5, 0, 0)
    for k in range(0, 16):
        await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
        await tb.wait_idle()
        await tb.idle(k)
    # CMDBUSY at the end edge
    await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
    await tb.wait_until(lambda: tb.m.edges_to_rise() == 2, 2000, "rise")
    await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
    await tb.wait_idle()
    await tb.wr(ERRSRC, 0x1F)
    # TX push near decision edges
    await config(tb, 1, 0, 0, 0, 0, 0)
    await tb.wr(LEN, 2)
    for k in range(30, 45):
        await tb.wr(CMD, cmdw(0x02, 0, 0, 1, 0))
        await tb.idle(k)
        await tb.wr(TXDATA, r.getrandbits(8))
        await tb.idle(r.randint(0, 6))
        await tb.wr(TXDATA, r.getrandbits(8))
        await tb.wait_idle()
    # TX push when full at the pop edge (TXOVF)
    await tb.wr(LEN, 3)
    for k in range(28, 40):
        for i in range(8):
            await tb.wr(TXDATA, i)
        await tb.wr(CMD, cmdw(0x02, 0, 0, 1, 0))
        await tb.idle(k)
        await tb.wr(TXDATA, 0xEE)
        await tb.wait_idle()
        await tb.wr(CTRL, 0x101)
        await tb.wr(ERRSRC, 0x1F)
    # RX read at stall ticks
    await config(tb, 2, 0, 0, 0, 0, 0)
    await tb.wr(LEN, 9)
    for k in range(0, 8):
        await tb.wr(CMD, cmdw(0x03, 0, 0, 0, 0))
        await tb.wait_until(lambda: tb.m.stall == 1, 3000, "stall")
        await tb.idle(k)
        await tb.rd(RXDATA)
        await tb.wait_idle()
        await tb.drain()
    # RX read sweep near the byte that fills the FIFO
    await config(tb, 0, 0, 0, 0, 0, 1)
    await tb.wr(LEN, 9)
    for k in range(120, 160, 2):
        await tb.wr(CMD, cmdw(0x03, 0, 0, 0, 0))
        await tb.idle(k)
        await tb.rd(RXDATA)
        await tb.wait_until(lambda: (not tb.m.busy) or tb.m.stall == 1, 3000, "x")
        await tb.drain()
        await tb.wait_idle()
        await tb.drain()


@cocotb.test()
async def test_slow_and_long(dut):
    tb = await tb_start(dut, 91)
    await tb.wr(INTEN, 1)
    await config(tb, 255, 0, 0, 0, 1, 0)
    await tb.wr(LEN, 0)
    await tb.wr(CMD, cmdw(0xA5, 0, 0, 0, 0))
    await tb.wait_idle(6000)
    await config(tb, 0, 15, 15, 15, 0, 1)
    await tb.wr(LEN, 2)
    await tb.wr(CMD, cmdw(0x3B, 2, 15, 0, 0))
    await tb.wait_idle()
    await tb.drain()
    await config(tb, 5, 2, 1, 0, 0, 0)
    await tb.wr(LEN, 1)
    await tb.wr(TXDATA, 0x96)
    await tb.wr(CMD, cmdw(0x02, 1, 0, 1, 0))
    # registers written during the frame must not affect it
    await tb.idle(30)
    await tb.wr(CLKDIV, 0)
    await tb.wr(CSTIME, 0x0F0F0F)
    await tb.wr(CTRL, 7)
    await tb.wr(ADDR, 0xFFFFFFFF)
    await tb.wait_idle()
    await tb.idle(5)


@cocotb.test()
async def test_async_reset(dut):
    tb = await tb_start(dut, 101)
    d = dut
    await tb.wr(INTEN, 7)
    await tb.wr(LEN, 0)
    await config(tb, 0, 0, 0, 3, 1, 0)
    await tb.wr(CMD, cmdw(0x06, 0, 0, 0, 0))
    await tb.wait_idle()
    for i in range(3):
        await tb.wr(TXDATA, i)
    await tb.wr(LEN, 4)
    await tb.wr(CMD, cmdw(0x03, 1, 0, 0, 0))
    await tb.idle(25)
    # asynchronous reset in the middle of a frame
    await Timer(2, "ns")
    d.PRESETn.value = 0
    tb.m.reset()
    await Timer(1, "ns")
    tb.check()
    for off in (STATUS, CSTIME, CLKDIV, POLLCFG, INTSTAT, IDREG):
        await FallingEdge(d.PCLK)
        d.PADDR.value = off
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PWDATA.value = 0xFFFFFFFF
        tb.cur_addr = off
        await Timer(1, "ns")
        tb.check()
        await RisingEdge(d.PCLK)
        await Timer(1, "ns")
        tb.check()
    await FallingEdge(d.PCLK)
    d.PSEL.value = 0
    d.PENABLE.value = 0
    d.PWRITE.value = 0
    tb.check()
    d.PRESETn.value = 1
    await tb.idle(3)
    for off in range(0, 0x3C, 4):
        await tb.rd(off)
    await config(tb, 0, 0, 0, 0, 0, 0)
    await tb.wr(LEN, 1)
    await tb.wr(CMD, cmdw(0x03, 0, 0, 0, 0))
    await tb.wait_idle()
    await tb.drain()


async def random_ops(tb, ncycles):
    r = tb.rng
    end = tb.ncyc + ncycles
    while tb.ncyc < end:
        m = tb.m
        x = r.random()
        if x < 0.14:
            if m.busy and r.random() < 0.8:
                await tb.idle(r.randint(1, 10))
                continue
            poll = 1 if r.random() < 0.25 else 0
            am = r.choices((0, 1, 2, 3), (4, 3, 3, 1))[0]
            dm = r.choice((0, 0, 1, 2, 3, 8, 15))
            if r.random() < 0.5:
                await tb.wr(LEN, r.choice((0, 1, 2, 3, 5, 9, 12)) | (r.getrandbits(16) << 16))
            if r.random() < 0.4:
                await tb.wr(ADDR, r.getrandbits(32))
            if poll and r.random() < 0.6:
                await tb.wr(POLLCFG, r.getrandbits(8) | (r.choice((0, 1, 2, 3, 5)) << 8)
                            | (r.choice((0, 1, 2, 5, 20, 60)) << 16))
            wd = cmdw(r.getrandbits(8), am, dm, r.randrange(2), poll, 1)
            wd |= r.getrandbits(32) & 0x7FFC0C00
            await tb.wr(CMD, wd)
        elif x < 0.30:
            if len(m.tx) < 8 or r.random() < 0.2:
                await tb.wr(TXDATA, r.getrandbits(32))
        elif x < 0.46:
            if m.rx or r.random() < 0.1:
                await tb.rd(RXDATA)
        elif x < 0.51:
            y = r.random()
            if y < 0.3:
                await tb.wr(CLKDIV, r.choice((0, 0, 1, 2, 3)) | (r.getrandbits(24) << 8))
            elif y < 0.6:
                await tb.wr(CSTIME, r.getrandbits(32))
            else:
                v = (1 if r.random() < 0.9 else 0) | (r.randrange(4) << 1)
                if r.random() < 0.1:
                    v |= 0x100
                if r.random() < 0.1:
                    v |= 0x200
                if r.random() < 0.06:
                    v |= 0x400
                await tb.wr(CTRL, v | (r.getrandbits(21) << 11))
        elif x < 0.57:
            y = r.random()
            if y < 0.3:
                await tb.wr(INTEN, r.getrandbits(32))
            elif y < 0.65:
                await tb.wr(INTSTAT, r.getrandbits(32))
            else:
                await tb.wr(ERRSRC, r.getrandbits(32))
        elif x < 0.60:
            await tb.wr(POLLCFG, r.getrandbits(16) | (r.choice((0, 1, 3, 30)) << 16))
        elif x < 0.70:
            await tb.rd(r.randrange(0, 0x40, 4))
        else:
            await tb.idle(r.randint(1, 30))
    await tb.wr(CTRL, 0x401)
    await tb.wait_idle()
    await tb.idle(5)


@cocotb.test()
async def test_random_a(dut):
    tb = await tb_start(dut, 1234)
    await config(tb, 0, 0, 0, 0, 0, 0)
    await tb.wr(INTEN, 7)
    await random_ops(tb, 15000)


@cocotb.test()
async def test_random_b(dut):
    tb = await tb_start(dut, 98765)
    await config(tb, 1, 1, 1, 1, 1, 1)
    await tb.wr(INTEN, 5)
    await random_ops(tb, 15000)
