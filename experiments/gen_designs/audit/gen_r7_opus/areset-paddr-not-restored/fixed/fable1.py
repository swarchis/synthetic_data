import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

A_CMD, A_CFG, A_DIV, A_LINE, A_STATUS, A_INTF, A_INTE = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18
A_TX, A_RX, A_BCNT, A_CRC, A_RDATA, A_CTRL = 0x1C, 0x20, 0x24, 0x28, 0x2C, 0x30
MAPPED = [A_CMD, A_CFG, A_DIV, A_LINE, A_STATUS, A_INTF, A_INTE, A_TX, A_RX, A_BCNT, A_CRC, A_RDATA, A_CTRL]
PROBE = [A_CMD, A_CFG, A_CFG, A_DIV, A_LINE, A_INTE, A_TX, A_RX, A_RX, A_BCNT, A_BCNT, A_CRC, A_CRC,
         A_CRC, A_RDATA, A_RDATA, A_RDATA, A_CTRL, 0x34, 0x38, 0x3C, 0x50, 0x10010, 0x8024,
         0xFFFF002B, 0x2D, 0xABCD0006, 0x122, 0x4008, 0x10014]

IDLE, LEAD, RST, WAIT, SLOT, TWAIT, SWAIT = 0, 1, 2, 3, 4, 5, 6
W1, RD, W0 = 0, 1, 2

PAR = (
    {"A": 6, "B": 64, "C": 60, "D": 10, "E": 9, "F": 55, "G": 0, "H": 480, "SI": 8, "I": 70, "J": 410},
    {"A": 4, "B": 30, "C": 30, "D": 10, "E": 4, "F": 28, "G": 10, "H": 280, "SI": 3, "I": 34, "J": 160},
)


class Model:
    def reset(self):
        self.op = 0
        self.data = 0
        self.cfg = 0
        self.div_std = 99
        self.div_od = 24
        self.filt = 3
        self.tmo = 64
        self.inte = 0
        self.intf = 0
        self.bcnt = 0
        self.crc = 0
        self.rdata = 0
        self.busy = 0
        self.pres = 0
        self.short = 0
        self.sbr = 0
        self.tsb = 0
        self.dir = 0
        self.spuon = 0
        self.rwait = 0
        self.fstall = 0
        self.oe = 0
        self.o = 0
        self.pcnt = 0
        self.s1 = 1
        self.s2 = 1
        self.fl = 1
        self.fc = 0
        self.tx = []
        self.rx = []
        self.irq = 0
        self.st = IDLE
        self.k = 0
        self.t = 0
        self.nslot = 0
        self.cur = 0
        self.stype = RD
        self.pend = 0
        self.mask = False
        self.nbyte = 0
        self.age = 0
        self.ev = set()

    def clone(self):
        n = Model()
        n.op = self.op
        n.data = self.data
        n.cfg = self.cfg
        n.div_std = self.div_std
        n.div_od = self.div_od
        n.filt = self.filt
        n.tmo = self.tmo
        n.inte = self.inte
        n.intf = self.intf
        n.bcnt = self.bcnt
        n.crc = self.crc
        n.rdata = self.rdata
        n.busy = self.busy
        n.pres = self.pres
        n.short = self.short
        n.sbr = self.sbr
        n.tsb = self.tsb
        n.dir = self.dir
        n.spuon = self.spuon
        n.rwait = self.rwait
        n.fstall = self.fstall
        n.oe = self.oe
        n.o = self.o
        n.pcnt = self.pcnt
        n.s1 = self.s1
        n.s2 = self.s2
        n.fl = self.fl
        n.fc = self.fc
        n.tx = list(self.tx)
        n.rx = list(self.rx)
        n.irq = self.irq
        n.st = self.st
        n.k = self.k
        n.t = self.t
        n.nslot = self.nslot
        n.cur = self.cur
        n.stype = self.stype
        n.pend = self.pend
        n.mask = self.mask
        n.nbyte = self.nbyte
        n.age = self.age
        n.ev = set()
        return n

    # ---------------- engine helpers ----------------
    def end_cmd(self, flags):
        self.busy = 0
        self.st = IDLE
        self.pend |= 1 | flags
        self.ev.add("end")

    def due(self):
        self.k = 0
        self.check()

    def check(self):
        self.ev.add("check")
        if self.c_fl:
            self.rwait = 0
            self.start_slot()
        elif self.k >= self.c_tmo:
            self.rwait = 0
            self.ev.add("tout")
            self.end_cmd(0x8)
        else:
            self.rwait = 1
            self.st = WAIT

    def start_slot(self):
        op = self.op
        n = self.nslot
        if op == 2:
            self.stype = RD if (self.data & 1) else W0
        elif op == 3:
            self.stype = W1 if ((self.data >> n) & 1) else W0
        elif op == 4:
            self.stype = RD
        elif op == 5:
            if n < 2:
                self.stype = RD
            else:
                self.stype = W1 if self.dir else W0
        else:
            self.stype = RD if ((self.cur >> n) & 1) else W0
        self.st = SLOT
        self.t = 0
        self.oe = 1
        self.o = 0
        self.ev.add("slot")

    def crc_upd(self, b):
        f = (self.crc & 1) ^ b
        self.crc = (self.crc >> 1) ^ (0x8C if f else 0)

    def slot_tick(self):
        p = self.c_p
        self.t += 1
        t = self.t
        ty = self.stype
        op = self.op
        n = self.nslot
        rel = p["C"] if ty == W0 else p["A"]
        samp = p["A"] + p["E"]
        if ty == W1:
            end = p["A"] + p["B"]
        elif ty == RD:
            end = p["A"] + p["E"] + p["F"]
        else:
            end = p["C"] + p["D"]
        last = (op == 2) or (op == 3 and n == 7)
        if t == rel:
            self.ev.add("rel")
            if last and self.c_spu:
                self.oe = 1
                self.o = 1
                self.spuon = 1
                self.ev.add("spu")
            elif self.c_apu:
                self.oe = 1
                self.o = 1
            else:
                self.oe = 0
                self.o = 0
        if t == rel + 2 and not self.spuon:
            self.oe = 0
            self.o = 0
        if t == samp:
            self.ev.add("samp")
            s = self.c_fl
            if op == 2:
                self.sbr = s
            elif op == 3:
                self.rdata = (self.rdata >> 1) | (s << 7)
                self.crc_upd((self.data >> n) & 1)
            elif op == 4 or op == 6:
                self.rdata = (self.rdata >> 1) | (s << 7)
                self.crc_upd(s)
            elif op == 5:
                if n == 0:
                    self.sbr = s
                elif n == 1:
                    self.tsb = s
                    if self.sbr:
                        self.dir = 1
                    elif s:
                        self.dir = 0
                    else:
                        self.dir = self.data & 1
        if t == end:
            self.ev.add("send")
            if op == 6:
                if n == 7:
                    self.store()
                else:
                    self.nslot = n + 1
                    self.due()
            elif op == 2 or (op == 5 and n == 2) or ((op == 3 or op == 4) and n == 7):
                self.end_cmd(0)
            else:
                self.nslot = n + 1
                self.due()

    def store(self):
        self.ev.add("store")
        if self.c_rxl == 4:
            if self.c_stall:
                self.fstall = 1
                self.st = SWAIT
            else:
                self.fstall = 0
                self.end_cmd(0x20)
        else:
            self.x_rxpush = self.rdata
            was = self.bcnt
            self.bcnt = (was - 1) & 0xFF
            self.fstall = 0
            if was == 1:
                self.end_cmd(0)
            else:
                self.take()

    def take(self):
        self.ev.add("take")
        if self.c_txl == 0:
            if self.c_stall:
                self.fstall = 1
                self.st = TWAIT
            else:
                self.fstall = 0
                self.end_cmd(0x10)
        else:
            self.cur = self.tx[0]
            self.x_txpop = True
            self.fstall = 0
            self.nslot = 0
            self.nbyte += 1
            self.due()

    def rst_act(self):
        p = self.c_p
        t = self.t
        g = p["G"]
        gh = g + p["H"]
        if t == g:
            self.oe = 1
            self.o = 0
        if t == gh:
            if self.c_apu:
                self.oe = 1
                self.o = 1
            else:
                self.oe = 0
                self.o = 0
        if t == gh + 2:
            self.oe = 0
            self.o = 0
        if t == gh + p["SI"]:
            self.ev.add("short")
            self.short = 1 - self.c_fl
            if not self.c_fl:
                self.end_cmd(0x4)
                return
        if t == gh + p["I"]:
            self.ev.add("presamp")
            self.pres = 1 - self.c_fl
            if self.pres:
                self.pend |= 0x2
        if t == gh + p["I"] + p["J"]:
            self.end_cmd(0)

    # ---------------- one clock edge ----------------
    def step(self, ow, psel, pen, pw, addr, wd):
        ev = set()
        self.ev = ev
        busy0 = self.busy
        txl = len(self.tx)
        rxl = len(self.rx)
        cfg0 = self.cfg
        od = cfg0 & 1
        div = self.div_od if od else self.div_std
        filt0 = self.filt
        self.c_fl = self.fl
        self.c_txl = txl
        self.c_rxl = rxl
        self.c_tmo = self.tmo
        self.c_spu = (cfg0 >> 1) & 1
        self.c_apu = (cfg0 >> 2) & 1
        self.c_stall = (cfg0 >> 3) & 1
        self.c_p = PAR[od]
        self.x_txpop = False
        self.x_rxpush = None
        acc = (psel == 1 and pen == 1)
        sel = ((addr >> 6) & 0x3FF) == 0
        word = (addr >> 2) & 0xF
        wr = acc and pw == 1 and sel
        rd = acc and pw == 0 and sel
        abort = wr and word == 12 and (wd & 1) == 1
        setf = self.pend
        self.pend = 0
        if rxl > 0:
            setf |= 0x400
        if txl == 0:
            setf |= 0x800
        clr = 0
        self.irq = 1 if (self.intf & self.inte) else 0
        if busy0:
            self.age += 1

        # input path
        bus = ow if not (self.oe and not self.o) else 0
        s2o = self.s2
        self.s2 = self.s1
        self.s1 = bus
        if s2o == self.fl:
            self.fc = 0
        elif self.fc >= filt0:
            self.fl = s2o
            self.fc = 0
        else:
            self.fc += 1

        # timebase
        tick = False
        if abort or not busy0:
            self.pcnt = 0
        elif self.pcnt >= div:
            tick = True
            self.pcnt = 0
        else:
            self.pcnt += 1

        # engine
        if busy0 and (not abort) and tick:
            ev.add("tick")
            st = self.st
            if st == LEAD:
                ev.add("cstart")
                if self.op == 1:
                    self.st = RST
                    self.t = 0
                    self.rst_act()
                elif self.op == 6:
                    self.take()
                else:
                    self.nslot = 0
                    self.due()
            elif st == RST:
                self.t += 1
                self.rst_act()
            elif st == WAIT:
                self.k += 1
                self.check()
            elif st == SLOT:
                self.slot_tick()
            elif st == TWAIT:
                self.take()
            elif st == SWAIT:
                self.store()

        # APB
        tx_push = None
        tx_flush = False
        rx_pop = False
        rx_flush = False
        if wr:
            if word == 0:
                op = wd & 0xF
                if (not busy0) and 1 <= op <= 6 and not (op == 6 and self.bcnt == 0):
                    self.op = op
                    self.data = (wd >> 8) & 0xFF
                    self.busy = 1
                    self.st = LEAD
                    self.mask = False
                    self.nbyte = 0
                    self.age = 0
                    self.k = 0
                    self.t = 0
                    self.nslot = 0
                    if self.spuon:
                        self.spuon = 0
                        self.oe = 0
                        self.o = 0
                        self.cfg &= 0xD
                    if op == 1:
                        self.pres = 0
                        self.short = 0
                        self.cfg &= 0xD
                else:
                    setf |= 0x80
            elif word == 1:
                if (not busy0) and ((wd >> 4) & 0xF) == ((~wd) & 0xF):
                    self.cfg = wd & 0xF
                    if self.spuon and not (wd & 2):
                        self.spuon = 0
                        self.oe = 0
                        self.o = 0
                else:
                    setf |= 0x80
            elif word == 2:
                self.div_std = wd & 0xFF
                self.div_od = (wd >> 8) & 0xFF
            elif word == 3:
                self.filt = wd & 0xF
                self.tmo = (wd >> 8) & 0xFF
            elif word == 5:
                clr = wd & 0xFFF
            elif word == 6:
                self.inte = wd & 0xFFF
            elif word == 7:
                tx_push = wd & 0xFF
            elif word == 9:
                if not busy0:
                    self.bcnt = wd & 0xFF
            elif word == 10:
                self.crc = wd & 0xFF
            elif word == 12:
                if wd & 1:
                    if busy0:
                        setf |= 0x40
                        self.busy = 0
                        self.st = IDLE
                        self.mask = True
                        self.rwait = 0
                        self.fstall = 0
                    self.spuon = 0
                    self.oe = 0
                    self.o = 0
                    self.cfg &= 0xD
                    tx_flush = True
                if wd & 2:
                    tx_flush = True
                if wd & 4:
                    rx_flush = True
        if rd and word == 8:
            if rxl > 0:
                rx_pop = True
            else:
                setf |= 0x200

        # FIFOs
        ntx = self.tx
        if self.x_txpop:
            ntx = ntx[1:]
        if tx_push is not None:
            if txl < 4:
                ntx = ntx + [tx_push]
            else:
                setf |= 0x100
        if tx_flush:
            ntx = []
        self.tx = ntx
        nrx = self.rx
        if rx_pop:
            nrx = nrx[1:]
        if self.x_rxpush is not None:
            nrx = nrx + [self.x_rxpush]
        if rx_flush:
            nrx = []
        self.rx = nrx

        self.intf = ((self.intf & ~clr) | setf) & 0xFFF

    def status(self):
        return (self.busy | (self.pres << 1) | (self.short << 2) | (self.sbr << 3) | (self.tsb << 4)
                | (self.dir << 5) | (self.fl << 6) | (self.spuon << 7) | (len(self.tx) << 8)
                | (len(self.rx) << 12) | (self.rwait << 16) | (self.fstall << 17))

    def prdata(self, addr):
        if (addr >> 6) & 0x3FF:
            return 0
        w = (addr >> 2) & 0xF
        if w == 0:
            return (self.data << 8) | self.op
        if w == 1:
            return self.cfg
        if w == 2:
            return (self.div_od << 8) | self.div_std
        if w == 3:
            return (self.tmo << 8) | self.filt
        if w == 4:
            return self.status()
        if w == 5:
            return self.intf
        if w == 6:
            return self.inte
        if w == 8:
            return self.rx[0] if self.rx else 0
        if w == 9:
            return self.bcnt
        if w == 10:
            return self.crc
        if w == 11:
            return self.rdata
        return 0


class TB:
    def setup(self, dut):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.ow_fn = None
        self.rng = random.Random(20240611)
        self.n = 0

    def chk_pins(self):
        d = self.dut
        m = self.m
        got = (int(d.ow_oe.value), int(d.ow_o.value), int(d.spu_o.value), int(d.IRQ.value), int(d.PREADY.value))
        exp = (m.oe, m.o, m.spuon, m.irq, 1)
        assert got == exp, "cycle %d pins (oe,o,spu,irq,pready) got %s exp %s" % (self.n, str(got), str(exp))

    def chk_rd(self, addr):
        got = int(self.dut.PRDATA.value)
        exp = self.m.prdata(addr)
        if self.m.mask and ((addr >> 6) & 0x3FF) == 0 and ((addr >> 2) & 0xF) == 4:
            got &= ~0x30000
            exp &= ~0x30000
        assert got == exp, "cycle %d PRDATA[0x%x] got 0x%x exp 0x%x" % (self.n, addr, got, exp)

    async def reset(self):
        d = self.dut
        cocotb.start_soon(Clock(d.PCLK, CLK_NS, "ns").start())
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.ow_i.value = 1
        d.PRESETn.value = 0
        await ClockCycles(d.PCLK, 2)
        await Timer(1, "ns")
        self.m.reset()
        self.chk_pins()
        self.chk_rd(0)
        for a in (A_STATUS, A_DIV, A_LINE):
            d.PADDR.value = a
            await Timer(1, "ns")
            self.chk_rd(a)
        await FallingEdge(d.PCLK)
        d.PRESETn.value = 1

    async def areset(self, ow_during=0):
        d = self.dut
        await Timer(2, "ns")
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.ow_i.value = ow_during
        d.PADDR.value = A_STATUS
        await Timer(1, "ns")
        self.m.reset()
        self.chk_pins()
        self.chk_rd(A_STATUS)
        for i in range(2):
            await RisingEdge(d.PCLK)
            await Timer(1, "ns")
            self.chk_pins()
            self.chk_rd(A_STATUS)
            for a in (A_INTF, A_CFG, A_DIV):
                d.PADDR.value = a
                await Timer(1, "ns")
                self.chk_rd(a)
            d.PADDR.value = A_STATUS  # FIX: the loop left PADDR = DIV, so the next chk_rd(A_STATUS) read DIV through the combinational PRDATA (spec 53-55)
            await FallingEdge(d.PCLK)
        d.PRESETn.value = 1

    async def step(self, psel=0, pen=0, pw=0, addr=None, wd=0):
        d = self.dut
        m = self.m
        ow = self.ow_fn(m) if self.ow_fn is not None else 1
        if addr is None:
            addr = self.rng.choice(PROBE)
            psel = 0
            pen = self.rng.getrandbits(1)
            pw = self.rng.getrandbits(1)
            wd = self.rng.getrandbits(32)
        d.ow_i.value = ow
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pw
        d.PADDR.value = addr
        d.PWDATA.value = wd
        await RisingEdge(d.PCLK)
        m.step(ow, psel, pen, pw, addr, wd)
        self.n += 1
        await Timer(1, "ns")
        self.chk_pins()
        self.chk_rd(addr)
        d.PADDR.value = A_STATUS
        await Timer(1, "ns")
        self.chk_rd(A_STATUS)
        d.PADDR.value = A_INTF
        await Timer(1, "ns")
        self.chk_rd(A_INTF)
        a = self.rng.choice(PROBE)
        d.PADDR.value = a
        await Timer(1, "ns")
        self.chk_rd(a)
        await FallingEdge(d.PCLK)

    async def steps(self, n):
        for i in range(n):
            await self.step()

    async def write(self, addr, data):
        await self.step(1, 0, 1, addr, data)
        await self.step(1, 1, 1, addr, data)

    async def read(self, addr):
        await self.step(1, 0, 0, addr, 0)
        await self.step(1, 1, 0, addr, 0)

    async def idle(self, extra=4, limit=12000):
        n = 0
        while self.m.busy:
            await self.step()
            n += 1
            if n > limit:
                await self.write(A_CTRL, 1)
                break
        await self.steps(extra)

    async def until(self, pred, limit=12000):
        n = 0
        while not pred(self.m) and n < limit:
            await self.step()
            n += 1

    async def ahead(self, name, n=2, skip=0, limit=8000):
        for i in range(limit):
            c = self.m.clone()
            for j in range(n):
                ow = self.ow_fn(c) if self.ow_fn is not None else 1
                c.step(ow, 0, 0, 0, 0, 0)
            if name in c.ev:
                if skip == 0:
                    return
                skip -= 1
            if not self.m.busy:
                return
            await self.step()


# ---------------------------------------------------------------- helpers
def cfgw(v):
    return (((~v) & 0xF) << 4) | (v & 0xF)


async def new(dut):
    tb = TB()
    tb.setup(dut)
    await tb.reset()
    return tb


async def conf(tb, div=0, filt=3, tmo=64, cfg=0, divod=None, inte=None):
    if divod is None:
        divod = div
    await tb.write(A_DIV, (divod << 8) | div)
    await tb.write(A_LINE, (tmo << 8) | filt)
    await tb.write(A_CFG, cfgw(cfg))
    if inte is not None:
        await tb.write(A_INTE, inte)


async def cmd(tb, op, data=0):
    junk = (tb.rng.getrandbits(16) << 16) | (tb.rng.getrandbits(4) << 4)
    await tb.write(A_CMD, ((data & 0xFF) << 8) | (op & 0xF) | junk)


async def clr(tb, v=0xFFF):
    await tb.write(A_INTF, v)


async def go(tb, op, data=0, extra=4):
    await cmd(tb, op, data)
    await tb.idle(extra)
    await clr(tb)


async def push(tb, *bs):
    for b in bs:
        await tb.write(A_TX, (b & 0xFF) | (tb.rng.getrandbits(24) << 8))


def const(b):
    return lambda m: b


def bits_of(byte):
    return lambda m: (byte >> m.nslot) & 1


def slave(fn, L):
    def f(m):
        if m.st == SLOT and m.t < L and fn(m) == 0:
            return 0
        return 1
    return f


def bslave(byts, L):
    return slave(lambda m: (byts[(m.nbyte - 1) % len(byts)] >> m.nslot) & 1, L)


def presence(lo, hi):
    return lambda m: 0 if (m.st == RST and lo <= m.t < hi) else 1


def low_pre(T):
    return lambda m: 0 if (m.busy == 0 or m.age < T) else 1


async def run_pre(tb, T, op, data):
    tb.ow_fn = low_pre(T)
    await tb.steps(8)
    await cmd(tb, op, data)
    await tb.idle(0)
    tb.ow_fn = None
    await tb.steps(8)
    await clr(tb)


# ---------------------------------------------------------------- tests
@cocotb.test()
async def t01_registers(dut):
    tb = await new(dut)
    await tb.steps(6)
    for a in MAPPED + [0x34, 0x38, 0x3C, 0x40, 0x44, 0x1000, 0x8010, 0x10020]:
        await tb.read(a)
    await tb.steps(2)
    await clr(tb, 0xFFFFFFFF)
    await tb.steps(2)
    await tb.write(A_DIV, 0xA5F01234)
    await tb.write(A_LINE, 0xFFFFFFFF)
    await tb.write(A_LINE, 0x5A5A1235)
    await tb.write(A_INTE, 0xFFFFFFFF)
    await tb.steps(3)
    await tb.write(A_INTE, 0xFFFFF000)
    await tb.steps(3)
    await tb.write(A_BCNT, 0xFFFFF1A5)
    await tb.write(A_CRC, 0xABC3C7)
    await tb.steps(2)
    for v in range(16):
        await tb.write(A_CFG, cfgw(v) | (tb.rng.getrandbits(24) << 8))
        await tb.step()
        for b in range(4):
            await tb.write(A_CFG, cfgw((v + 5) & 0xF) ^ (1 << (4 + b)))
            await clr(tb, 0x80)
    for v in (0x00, 0xFF, 0x55, 0xAA, 0x33):
        await tb.write(A_CFG, v)
    await tb.write(A_CFG, cfgw(0))
    await clr(tb)
    # read-only and unmapped writes
    for a in (A_STATUS, A_RDATA, A_RX, 0x34, 0x38, 0x3C, 0x40 | A_DIV, 0x8000 | A_LINE, 0x100 | A_INTE,
              0x40 | A_CRC, 0x80 | A_BCNT, 0x400 | A_TX, 0x40 | A_CFG, 0x1000 | A_CMD, 0x40 | A_CTRL):
        await tb.write(a, 0xFFFFFF0F if (a & 0x3C) == A_CFG else 0xFFFFFFFF)
        await tb.step()
    # aliases
    await tb.write(0xABCD0000 | A_DIV | 3, 0x0302)
    await tb.write(0x00010000 | A_LINE | 1, 0x2001)
    await tb.write(0xFFFF0000 | A_CRC | 2, 0x77)
    await tb.read(0x55550000 | A_CRC | 3)
    # PSEL = 0 / setup only
    await tb.step(0, 1, 1, A_DIV, 0xFFFF)
    await tb.step(0, 1, 1, A_CTRL, 0x7)
    await tb.step(0, 1, 0, A_RX, 0)
    await tb.step(0, 1, 1, A_TX, 0x12)
    await tb.step(1, 0, 1, A_DIV, 0x1111)
    await tb.step()
    await tb.step(1, 0, 1, A_TX, 0x34)
    await tb.step()
    await tb.step(1, 0, 0, A_RX, 0)
    await tb.steps(2)
    # invalid commands
    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        await tb.write(A_CMD, (0x55 << 8) | op)
        await tb.step()
        await clr(tb, 0x80)
    await tb.write(A_BCNT, 0)
    await tb.write(A_CMD, 0x1206)
    await tb.steps(2)
    await tb.write(A_INTF, 0)
    await tb.write(A_INTF, 0x7F)
    await clr(tb, 0x80)
    # FIFOs
    for i in range(6):
        await tb.write(A_TX, 0x100 | (0x11 * (i + 1)))
    await tb.steps(2)
    await clr(tb, 0x900)
    await tb.steps(2)
    await tb.write(A_CTRL, 4)
    await tb.write(A_CTRL, 0)
    await tb.write(A_CTRL, 0xFFFFFFF8)
    await tb.write(A_CTRL, 2)
    await tb.steps(2)
    await push(tb, 1, 2)
    await tb.write(A_CTRL, 1)
    await tb.steps(2)
    await push(tb, 3)
    await tb.write(A_CTRL, 6)
    await tb.read(A_RX)
    await tb.read(A_RX)
    await tb.steps(2)
    # flags and IRQ
    await tb.write(A_CFG, 0x00)
    for i in range(5):
        await push(tb, i)
    await tb.read(A_RX)
    for i in range(12):
        await tb.write(A_INTE, 1 << i)
        await tb.steps(2)
    await tb.write(A_INTE, 0xFFF)
    await tb.steps(2)
    await clr(tb)
    await tb.steps(3)
    await tb.write(A_CTRL, 2)
    await tb.steps(3)
    await clr(tb, 0x800)
    await tb.steps(2)
    await push(tb, 9)
    await clr(tb, 0x800)
    await tb.steps(3)
    await tb.write(A_INTE, 0)
    await tb.steps(3)


@cocotb.test()
async def t02_reset_std(dut):
    tb = await new(dut)
    await conf(tb, div=0, filt=3, cfg=0, inte=0x7)
    await go(tb, 1, 0x5A)
    tb.ow_fn = presence(490, 650)
    await go(tb, 1, 0xAB)
    tb.ow_fn = lambda m: 0 if m.busy else 1
    await go(tb, 1)
    tb.ow_fn = None
    await tb.steps(8)
    await conf(tb, div=0, filt=3, cfg=4, inte=0x2)
    tb.ow_fn = presence(520, 560)
    await go(tb, 1)
    await conf(tb, div=0, filt=0, cfg=0, inte=0x4)
    for thr in (484, 485):
        tb.ow_fn = lambda m, thr=thr: 0 if (m.st == RST and m.t < thr) else 1
        await cmd(tb, 1)
        await tb.until(lambda m: (not m.busy) or m.t >= 492)
        if tb.m.busy:
            await tb.write(A_CTRL, 1)
        await tb.steps(4)
        await clr(tb)
    for thr in (546, 547):
        tb.ow_fn = lambda m, thr=thr: 0 if (m.st == RST and m.t >= thr) else 1
        await cmd(tb, 1)
        await tb.until(lambda m: (not m.busy) or m.t >= 553)
        if tb.m.busy:
            await tb.write(A_CTRL, 1)
        await tb.steps(4)
        await clr(tb)


@cocotb.test()
async def t03_reset_od(dut):
    tb = await new(dut)
    await conf(tb, div=1, filt=0, cfg=1, inte=0x1)
    await go(tb, 1)
    tb.ow_fn = presence(296, 340)
    await go(tb, 1)
    for hi in (644, 645):
        tb.ow_fn = lambda m, hi=hi: 0 if (m.st == RST and 600 <= (m.t * 2 + m.pcnt) < hi) else 1
        await cmd(tb, 1)
        await tb.until(lambda m: (not m.busy) or m.t >= 326)
        if tb.m.busy:
            await tb.write(A_CTRL, 1)
        await tb.steps(4)
        await clr(tb)
    tb.ow_fn = lambda m: 0 if m.busy else 1
    await go(tb, 1)
    tb.ow_fn = None
    await tb.steps(6)
    await conf(tb, div=1, filt=2, cfg=5, inte=0x6)
    tb.ow_fn = presence(300, 330)
    await go(tb, 1)
    tb.ow_fn = None
    await conf(tb, div=0, filt=0, cfg=1)
    await go(tb, 1)


@cocotb.test()
async def t04_bit(dut):
    tb = await new(dut)
    await tb.write(A_INTE, 0x1)
    for cfg in (0, 4, 2, 6, 1, 5, 3, 7):
        od = cfg & 1
        for (data, sb) in ((1, 1), (1, 0), (0, 1)):
            await conf(tb, div=0, filt=1 if od else 3, cfg=cfg)
            tb.ow_fn = slave(const(sb), 15 if od else 30)
            await go(tb, 2, data | (tb.rng.getrandbits(7) << 1))
    await conf(tb, div=0, filt=0, cfg=0)
    for L in (11, 12, 13, 14, 15):
        tb.ow_fn = slave(const(0), L)
        await go(tb, 2, 1)
    for d in (1, 2, 3, 7):
        await conf(tb, div=d, filt=3, cfg=0)
        tb.ow_fn = slave(const(0), 30)
        await go(tb, 2, 1)
    await conf(tb, div=9, divod=3, filt=2, cfg=1)
    tb.ow_fn = slave(const(0), 12)
    await go(tb, 2, 1)
    await go(tb, 2, 0)


@cocotb.test()
async def t05_write(dut):
    tb = await new(dut)
    await tb.write(A_INTE, 0x1)
    runs = ((0, 3, 0xA5, None, None), (4, 3, 0x00, 0xFF, None), (2, 3, 0xFF, None, None),
            (6, 3, 0x7E, 0x5A, None), (1, 1, 0x3C, None, None), (3, 1, 0x81, None, None),
            (5, 1, 0x5A, 0x01, None), (0, 3, 0xF0, 0x00, slave(bits_of(0x3C), 30)))
    for (cfg, filt, data, seed, fn) in runs:
        await conf(tb, div=0, filt=filt, cfg=cfg)
        if seed is not None:
            await tb.write(A_CRC, seed)
        tb.ow_fn = fn
        await go(tb, 3, data)


@cocotb.test()
async def t06_read(dut):
    tb = await new(dut)
    await tb.write(A_INTE, 0x1)
    for (cfg, filt, byte) in ((0, 3, 0xC3), (4, 3, 0x5A), (1, 1, 0x96), (3, 1, 0x0F)):
        await conf(tb, div=0, filt=filt, cfg=cfg)
        tb.ow_fn = slave(bits_of(byte), 15 if (cfg & 1) else 30)
        await go(tb, 4, tb.rng.getrandbits(8))
    tb.ow_fn = None
    await go(tb, 2, 1)
    await tb.steps(4)
    await tb.write(A_CRC, 0)
    await go(tb, 2, 0)


@cocotb.test()
async def t07_triplet(dut):
    tb = await new(dut)
    await conf(tb, div=0, filt=3, cfg=0, inte=0x1)
    for (i, c, d, third) in ((0, 0, 0, 1), (0, 0, 1, 0), (0, 1, 1, 1), (1, 0, 0, 0), (1, 1, 0, 1)):
        tb.ow_fn = slave(lambda m, i=i, c=c, third=third: (i, c, third)[m.nslot % 3], 30)
        await go(tb, 5, d | (tb.rng.getrandbits(7) << 1))
    await conf(tb, div=0, filt=1, cfg=5)
    for v in range(8):
        i = (v >> 2) & 1
        c = (v >> 1) & 1
        d = v & 1
        tb.ow_fn = slave(lambda m, i=i, c=c: (i, c, 1)[m.nslot % 3], 15)
        await go(tb, 5, d)
    await conf(tb, div=1, filt=1, cfg=3)
    tb.ow_fn = slave(lambda m: (0, 0, 1)[m.nslot % 3], 15)
    await go(tb, 5, 0xFE)
    await go(tb, 2, 1)
    tb.ow_fn = None
    await go(tb, 5, 1)


@cocotb.test()
async def t08_wait_timeout(dut):
    tb = await new(dut)
    await conf(tb, div=1, filt=1, tmo=5, cfg=0, inte=0x9)
    for T in range(5, 16):
        await run_pre(tb, T, 2, 1)
    await conf(tb, div=1, filt=1, tmo=0, cfg=0)
    await run_pre(tb, 1, 2, 1)
    await run_pre(tb, 0, 2, 1)
    await go(tb, 2, 1)
    await conf(tb, div=0, filt=15, tmo=0, cfg=0)
    await go(tb, 3, 0x00)
    await go(tb, 2, 0)
    await go(tb, 2, 1)
    await conf(tb, div=0, filt=15, tmo=64, cfg=4)
    await go(tb, 3, 0x0A)
    await conf(tb, div=0, filt=0, tmo=255, cfg=0)
    for T in (251, 252, 253, 254):
        await run_pre(tb, T, 2, 1)
    # TMO / FILT writes during a wait
    for (pre, mode) in ((20, 0), (21, 0), (20, 1), (21, 1), (20, 2), (21, 2)):
        await conf(tb, div=1, filt=1, tmo=200, cfg=0)
        tb.ow_fn = low_pre(100000)
        await tb.steps(8)
        await cmd(tb, 3, 0x55)
        await tb.steps(pre)
        if mode == 0:
            await tb.write(A_LINE, (3 << 8) | 1)
        else:
            await tb.write(A_LINE, ((tb.m.k + mode) << 8) | 1)
        await tb.idle(0)
        tb.ow_fn = None
        await tb.steps(8)
        await clr(tb)
    await conf(tb, div=1, filt=10, tmo=200, cfg=0)
    tb.ow_fn = low_pre(20)
    await tb.steps(16)
    await cmd(tb, 2, 1)
    await tb.steps(26)
    await tb.write(A_LINE, (200 << 8) | 2)
    await tb.idle(0)
    tb.ow_fn = None
    await tb.steps(16)
    await clr(tb)
    # waits in the middle of a command
    for N in (4, 20):
        await conf(tb, div=0, filt=3, tmo=10, cfg=2)
        tb.ow_fn = lambda m, N=N: 0 if ((m.st == SLOT and m.nslot == 3 and m.t >= 20)
                                        or (m.st == WAIT and m.k < N)) else 1
        await go(tb, 3, 0xFF)
        await tb.steps(3)
    tb.ow_fn = None
    await conf(tb, div=0, filt=3, tmo=10, cfg=2)
    await go(tb, 2, 1)
    await go(tb, 2, 1)


@cocotb.test()
async def t09_block(dut):
    tb = await new(dut)
    m = tb.m
    await conf(tb, div=0, filt=1, cfg=1, inte=0x31)
    # A: three bytes
    await push(tb, 0xFF, 0xA5, 0x00)
    await tb.write(A_BCNT, 3)
    tb.ow_fn = bslave([0x3C, 0xFF, 0x81], 15)
    await go(tb, 6, 0x77)
    await tb.read(A_RX)
    await tb.read(A_RX)
    # B: TXUR at start
    await tb.write(A_BCNT, 2)
    await go(tb, 6)
    # C: TXUR after one byte
    await push(tb, 0x5A)
    await go(tb, 6)
    # D: RX overrun
    await push(tb, 1, 2, 3, 4, 5)
    await tb.write(A_BCNT, 3)
    tb.ow_fn = bslave([0xF0, 0x0F, 0xAA], 15)
    await go(tb, 6)
    for i in range(5):
        await tb.read(A_RX)
    await clr(tb)
    # F: BCNT 0 rejected
    await tb.write(A_BCNT, 0)
    await cmd(tb, 6)
    await tb.steps(2)
    await clr(tb)
    # G: STALL = 1 with waits
    await conf(tb, div=0, filt=1, cfg=9, inte=0x400)
    await tb.write(A_BCNT, 6)
    tb.ow_fn = bslave([0xFF, 0x12, 0xFF, 0xE7], 15)
    await cmd(tb, 6)
    await tb.steps(20)
    await tb.write(A_BCNT, 0x55)
    await tb.write(A_CMD, 0x0003)
    await tb.write(A_CFG, cfgw(0))
    w = 0
    nb = 0
    guard = 0
    while m.busy and guard < 5000:
        guard += 1
        if m.fstall:
            w += 1
        else:
            w = 0
        if w >= 7 and m.st == TWAIT:
            await push(tb, 0x10 + 0x21 * nb)
            nb += 1
            w = 0
        elif w >= 9 and m.st == SWAIT:
            await tb.read(A_RX)
            w = 0
        else:
            await tb.step()
    await tb.idle(4)
    await clr(tb)
    # H4: pop on the store edge with RX full (STALL = 1)
    await push(tb, 0x0F)
    await tb.write(A_BCNT, 1)
    await cmd(tb, 6)
    await tb.ahead("store")
    await tb.read(A_RX)
    await tb.idle(4)
    await clr(tb)
    # H8: STALL = 0, RX full, pop on the store edge
    await conf(tb, div=0, filt=1, cfg=1, inte=0x20)
    await push(tb, 0xF1)
    await tb.write(A_BCNT, 1)
    await cmd(tb, 6)
    await tb.ahead("store")
    await tb.read(A_RX)
    await tb.idle(4)
    await clr(tb)
    # H5: pop and store together, not full
    await conf(tb, div=0, filt=1, cfg=9, inte=0x1)
    await tb.read(A_RX)
    await push(tb, 0xF0)
    await tb.write(A_BCNT, 1)
    await cmd(tb, 6)
    await tb.ahead("store")
    await tb.read(A_RX)
    await tb.idle(4)
    await clr(tb)
    await tb.write(A_CTRL, 4)
    # H1: push on the edge of a failing take
    await push(tb, 0xAA)
    await tb.write(A_BCNT, 2)
    await cmd(tb, 6)
    await tb.ahead("store")
    await tb.write(A_TX, 0x77)
    await tb.idle(4)
    await clr(tb)
    # H2: TX flush on a take edge
    await push(tb, 0x01, 0xFE, 0x03)
    await tb.write(A_BCNT, 2)
    await cmd(tb, 6)
    await tb.ahead("store")
    await tb.write(A_CTRL, 2)
    await tb.idle(4)
    await clr(tb)
    # TX flush on the command start edge
    await conf(tb, div=1, filt=1, cfg=9)
    await push(tb, 0xC3, 0x44)
    await tb.write(A_BCNT, 1)
    await cmd(tb, 6)
    await tb.ahead("take")
    await tb.write(A_CTRL, 2)
    await tb.idle(4)
    await clr(tb)
    # H3: RX flush on the store edge
    await conf(tb, div=0, filt=1, cfg=9)
    await push(tb, 0x33)
    await tb.write(A_BCNT, 1)
    await cmd(tb, 6)
    await tb.ahead("store")
    await tb.write(A_CTRL, 4)
    await tb.idle(4)
    await clr(tb)
    # H6: abort on the store edge
    await push(tb, 0x81, 0x18)
    await tb.write(A_BCNT, 2)
    await cmd(tb, 6)
    await tb.ahead("store")
    await tb.write(A_CTRL, 1)
    await tb.idle(4)
    await clr(tb)
    # H7: abort on the take edge at command start
    await conf(tb, div=1, filt=1, cfg=9)
    await push(tb, 0x66)
    await cmd(tb, 6)
    await tb.ahead("take")
    await tb.write(A_CTRL, 1)
    await tb.idle(4)
    await clr(tb)
    # abort while a take waits
    await tb.write(A_BCNT, 1)
    await cmd(tb, 6)
    await tb.steps(12)
    await tb.write(A_CTRL, 5)
    await tb.steps(4)
    # standard speed byte with active pullup
    await conf(tb, div=0, filt=3, cfg=12, inte=0x1)
    await push(tb, 0xB2)
    await tb.write(A_BCNT, 1)
    await tb.write(A_CRC, 0)
    tb.ow_fn = bslave([0xDB], 30)
    await go(tb, 6)
    await tb.read(A_RX)
    await tb.steps(2)


async def abort_at(tb, op, data, name, n, skip, ctrl):
    await cmd(tb, op, data)
    await tb.ahead(name, n, skip)
    await tb.write(A_CTRL, ctrl)
    await tb.idle(6)
    await clr(tb)


@cocotb.test()
async def t10_abort(dut):
    tb = await new(dut)
    await conf(tb, div=7, filt=1, cfg=4, inte=0x7F)
    await cmd(tb, 3, 0xA5)
    await tb.steps(3)
    await tb.write(A_CTRL, 1)
    await tb.steps(4)
    await clr(tb)
    await conf(tb, div=1, filt=1, cfg=4)
    ctrls = (1, 3, 5, 7)
    pts = (("slot", 2, 0), ("slot", 1, 0), ("rel", 2, 0), ("rel", 1, 0), ("samp", 2, 0), ("samp", 1, 0),
           ("send", 2, 0), ("rel", 2, 1), ("samp", 2, 1))
    i = 0
    for (name, n, skip) in pts:
        await push(tb, 0x40 + i)
        await abort_at(tb, 3, 0xA5, name, n, skip, ctrls[i % 4])
        i += 1
    for (name, n) in (("spu", 2), ("spu", 1), ("end", 2), ("end", 1), ("end", 3)):
        await conf(tb, div=1, filt=1, cfg=2)
        await push(tb, 0x60 + i)
        await abort_at(tb, 2, 1, name, n, 0, ctrls[i % 4])
        i += 1
    await conf(tb, div=1, filt=1, cfg=6)
    await go(tb, 2, 0)
    await tb.steps(5)
    await tb.write(A_CTRL, 1)
    await tb.steps(4)
    await go(tb, 2, 1)
    # timeouts and waits
    await conf(tb, div=1, filt=1, tmo=3, cfg=0)
    for (name, n, skip) in (("tout", 2, 0), ("tout", 1, 0), ("check", 2, 1)):
        tb.ow_fn = low_pre(1000000)
        await tb.steps(8)
        await cmd(tb, 2, 1)
        await tb.ahead(name, n, skip)
        await tb.write(A_CTRL, 1)
        await tb.steps(4)
        tb.ow_fn = None
        await tb.steps(8)
        await clr(tb)
    await go(tb, 2, 1)
    # reset
    await conf(tb, div=0, filt=0, cfg=0)
    await cmd(tb, 1)
    await tb.steps(40)
    await tb.write(A_CTRL, 1)
    await tb.steps(6)
    await clr(tb)
    for n in (2, 1):
        tb.ow_fn = presence(500, 600)
        await abort_at(tb, 1, 0, "presamp", n, 0, 1)
    for n in (2, 1):
        tb.ow_fn = lambda m: 0 if m.st == RST else 1
        await abort_at(tb, 1, 0, "short", n, 0, 1)
    tb.ow_fn = None
    await tb.steps(6)
    await go(tb, 2, 1)


@cocotb.test()
async def t11_collisions(dut):
    tb = await new(dut)
    await conf(tb, div=1, filt=1, cfg=0, inte=0x1)
    tb.ow_fn = slave(const(0), 30)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 2)
    await tb.write(A_CMD, 0x1203)
    await tb.idle(4)
    await clr(tb)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 1)
    await tb.write(A_CMD, 0x0002)
    await tb.idle(4)
    await clr(tb)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 2)
    await tb.write(A_CFG, cfgw(4))
    await tb.idle(4)
    await clr(tb)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 1)
    await tb.write(A_CFG, cfgw(4))
    await tb.idle(4)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 2)
    await tb.write(A_BCNT, 7)
    await tb.idle(4)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 1)
    await tb.write(A_BCNT, 9)
    await tb.idle(4)
    await clr(tb)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 2)
    await tb.write(A_INTF, 0xFFF)
    await tb.steps(4)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 1)
    await tb.write(A_INTF, 0xFFF)
    await tb.steps(4)
    await clr(tb)
    await cmd(tb, 2, 1)
    await tb.ahead("end", 1)
    await tb.step()
    await tb.write(A_INTF, 0x001)
    await tb.steps(4)
    # CRC writes around sample edges
    tb.ow_fn = None
    await tb.write(A_CRC, 0x5A)
    await cmd(tb, 3, 0xC5)
    await tb.ahead("samp", 2, 1)
    await tb.write(A_CRC, 0x00)
    await tb.ahead("samp", 1, 1)
    await tb.write(A_CRC, 0xFF)
    await tb.ahead("samp", 3, 1)
    await tb.write(A_CRC, 0x33)
    await tb.ahead("samp", 2)
    await tb.write(A_CRC, 0x80)
    await tb.idle(4)
    await clr(tb)
    # DIV writes during a command
    await conf(tb, div=7, filt=1, cfg=0)
    await cmd(tb, 2, 1)
    await tb.steps(5)
    await tb.write(A_DIV, (9 << 8) | 2)
    await tb.steps(7)
    await tb.write(A_DIV, (0 << 8) | 2)
    await tb.steps(5)
    await tb.write(A_DIV, 0x0005)
    await tb.steps(9)
    await tb.write(A_DIV, 0x0000)
    await tb.steps(11)
    await tb.write(A_DIV, 0x0003)
    await tb.idle(4)
    await clr(tb)
    await conf(tb, div=7, divod=6, filt=1, cfg=1)
    await cmd(tb, 2, 0)
    await tb.steps(4)
    await tb.write(A_DIV, (6 << 8) | 0)
    await tb.steps(10)
    await tb.write(A_DIV, (1 << 8) | 7)
    await tb.idle(4)
    await clr(tb)
    # LINE and other writes during a command
    await conf(tb, div=1, filt=6, cfg=0, inte=0x180)
    await cmd(tb, 3, 0x0F)
    await tb.steps(20)
    await tb.write(A_LINE, (64 << 8) | 0)
    await tb.steps(30)
    await tb.write(A_CMD, 0x0002)
    await tb.write(A_CFG, cfgw(5))
    await tb.steps(20)
    for i in range(5):
        await tb.write(A_TX, 0xA0 + i)
    await tb.write(A_INTE, 0x1)
    await tb.write(A_INTF, 0x180)
    await tb.write(A_BCNT, 0x42)
    await tb.steps(50)
    await tb.write(A_LINE, (64 << 8) | 15)
    await tb.steps(150)
    await tb.write(A_LINE, (2 << 8) | 3)
    await tb.read(A_RX)
    await tb.idle(4)
    await clr(tb)


@cocotb.test()
async def t12_divisors(dut):
    tb = await new(dut)
    await tb.write(A_INTE, 0x1)
    # reset-value divisors
    await tb.write(A_CFG, cfgw(1))
    tb.ow_fn = slave(const(0), 15)
    await go(tb, 2, 1)
    tb.ow_fn = None
    await tb.write(A_CFG, cfgw(0))
    await cmd(tb, 2, 1)
    await tb.steps(750)
    await tb.write(A_CTRL, 1)
    await tb.steps(4)
    await clr(tb)
    await tb.write(A_DIV, (255 << 8) | 3)
    await go(tb, 2, 1)
    await tb.write(A_CFG, cfgw(1))
    await cmd(tb, 2, 1)
    await tb.steps(300)
    await tb.write(A_CTRL, 1)
    await tb.steps(4)
    await clr(tb)
    await tb.write(A_DIV, (1 << 8) | 255)
    await go(tb, 2, 0)
    await tb.write(A_CFG, cfgw(0))
    await cmd(tb, 2, 0)
    await tb.steps(262)
    await tb.write(A_CTRL, 1)
    await tb.steps(4)
    await clr(tb)
    await tb.write(A_DIV, (1 << 8) | 2)
    await go(tb, 2, 1)
    await tb.write(A_CFG, cfgw(1))
    await go(tb, 2, 1)
    await tb.write(A_DIV, (4 << 8) | 0)
    await go(tb, 2, 0)
    await tb.write(A_CFG, cfgw(4))
    await go(tb, 2, 0)


@cocotb.test()
async def t13_strong_pullup(dut):
    tb = await new(dut)
    await conf(tb, div=0, filt=1, cfg=3, inte=0x80)
    tb.ow_fn = slave(bits_of(0x69), 15)
    await go(tb, 4)
    tb.ow_fn = slave(const(0), 15)
    await go(tb, 5, 1)
    await push(tb, 0x99)
    await tb.write(A_BCNT, 1)
    tb.ow_fn = None
    await go(tb, 6)
    await go(tb, 2, 1)
    await tb.steps(5)
    await tb.write(A_CFG, cfgw(7))
    await tb.steps(2)
    await tb.write(A_CFG, 0x33)
    await tb.steps(2)
    await tb.write(A_CMD, 0x0100)
    await tb.write(A_BCNT, 0)
    await tb.write(A_CMD, 0x0006)
    await tb.steps(2)
    await clr(tb)
    await tb.write(A_CFG, cfgw(5))
    await tb.steps(4)
    await conf(tb, div=0, filt=1, cfg=3)
    await go(tb, 2, 0)
    await tb.steps(3)
    await go(tb, 2, 1)
    await conf(tb, div=0, filt=1, cfg=3)
    await cmd(tb, 1)
    await tb.steps(30)
    await tb.write(A_CTRL, 1)
    await tb.steps(3)
    await conf(tb, div=0, filt=3, cfg=2)
    await go(tb, 3, 0x80)
    await tb.steps(3)
    await cmd(tb, 1)
    await tb.steps(20)
    await tb.write(A_CTRL, 1)
    await tb.steps(3)
    await clr(tb)
    await conf(tb, div=0, filt=1, cfg=3)
    await go(tb, 2, 1)
    await tb.write(A_CTRL, 1)
    await tb.steps(4)
    await conf(tb, div=0, filt=1, cfg=7)
    await go(tb, 3, 0x7F)
    await tb.write(A_CTRL, 2)
    await tb.write(A_CTRL, 4)
    await tb.steps(3)
    await tb.areset(1)
    await tb.steps(5)
    await conf(tb, div=0, filt=1, cfg=1)
    await go(tb, 2, 1)


@cocotb.test()
async def t14_async_reset(dut):
    tb = await new(dut)
    await conf(tb, div=1, filt=2, tmo=9, cfg=4, inte=0xFFF)
    await tb.write(A_BCNT, 5)
    await tb.write(A_CRC, 0x9D)
    await push(tb, 0x11, 0x22)
    await cmd(tb, 3, 0x00)
    await tb.steps(9)
    await tb.areset(0)
    await tb.steps(8)
    await conf(tb, div=0, filt=3, cfg=0, inte=0x1)
    tb.ow_fn = presence(490, 600)
    await cmd(tb, 1)
    await tb.until(lambda m: m.t >= 560 or not m.busy)
    await tb.areset(0)
    tb.ow_fn = None
    await tb.steps(8)
    await conf(tb, div=0, filt=1, cfg=9)
    await push(tb, 0xA7)
    await tb.write(A_BCNT, 2)
    await cmd(tb, 6)
    await tb.until(lambda m: m.fstall == 1 or not m.busy)
    await tb.steps(5)
    await tb.areset(1)
    await tb.steps(4)
    await conf(tb, div=0, filt=3, cfg=0)
    await go(tb, 2, 1)
    await go(tb, 3, 0x5C)


@cocotb.test()
async def t15_filter(dut):
    tb = await new(dut)
    rng = random.Random(99)
    for filt in (0, 1, 2, 3, 5, 8, 15):
        await tb.write(A_LINE, (64 << 8) | filt)
        seq = []
        for n in (filt - 1, filt, filt + 1, filt + 2, filt + 4):
            if n < 1:
                n = 1
            seq.extend([0] * n)
            seq.extend([1] * (filt + 6))
        seq.extend([0] * (filt + 8))
        for n in (filt - 1, filt, filt + 1, filt + 2, filt + 4):
            if n < 1:
                n = 1
            seq.extend([1] * n)
            seq.extend([0] * (filt + 6))
        seq.extend([1] * (filt + 8))
        idx = [0]

        def f(m, seq=seq, idx=idx):
            v = seq[idx[0]] if idx[0] < len(seq) else 1
            idx[0] += 1
            return v
        tb.ow_fn = f
        await tb.steps(len(seq) + 4)
    # FILT rewritten while the filter counts
    for (f1, pre, f2) in ((15, 8, 2), (15, 3, 7), (2, 1, 9), (9, 9, 0), (12, 12, 12), (6, 5, 5)):
        tb.ow_fn = None
        await tb.write(A_LINE, (64 << 8) | f1)
        await tb.steps(20)
        tb.ow_fn = const(0)
        await tb.steps(pre)
        await tb.write(A_LINE, (64 << 8) | f2)
        await tb.steps(22)
        tb.ow_fn = const(1)
        await tb.steps(pre + 1)
        await tb.write(A_LINE, (64 << 8) | f1)
        await tb.steps(22)
    state = [1]

    def g(m):
        if rng.random() < 0.2:
            state[0] ^= 1
        return state[0]
    tb.ow_fn = g
    for i in range(30):
        await tb.write(A_LINE, (rng.getrandbits(8) << 8) | rng.choice((0, 1, 2, 3, 4, 6, 15)) | 0xF0)
        await tb.steps(rng.randint(5, 35))


@cocotb.test()
async def t16_random(dut):
    tb = await new(dut)
    m = tb.m
    rng = random.Random(4242)

    async def rand_op(busy_ctx):
        r = rng.randrange(13)
        if r == 0:
            await tb.write(A_TX, rng.getrandbits(8))
        elif r == 1:
            await tb.read(A_RX)
        elif r == 2:
            await tb.write(A_INTF, rng.getrandbits(12))
        elif r == 3:
            await tb.write(A_INTE, rng.getrandbits(12))
        elif r == 4:
            await tb.write(A_CRC, rng.getrandbits(8))
        elif r == 5:
            await tb.write(A_DIV, (rng.choice((0, 1, 2, 3)) << 8) | rng.choice((0, 1, 2, 3)))
        elif r == 6:
            await tb.write(A_LINE, (rng.choice((0, 1, 3, 9, 64)) << 8) | rng.choice((0, 1, 2, 3, 5)))
        elif r == 7:
            await tb.write(A_BCNT, rng.randrange(4))
        elif r == 8:
            await tb.write(A_CMD, (rng.getrandbits(8) << 8) | rng.randrange(16))
        elif r == 9:
            v = rng.randrange(16)
            await tb.write(A_CFG, cfgw(v) if rng.random() < 0.8 else rng.getrandbits(8))
        elif r == 10:
            if rng.random() < 0.3:
                await tb.write(A_CTRL, rng.randrange(8))
            else:
                await tb.read(rng.choice(MAPPED))
        elif r == 11:
            await tb.write(A_TX, rng.getrandbits(8))
            await tb.write(A_TX, rng.getrandbits(8))
        else:
            await tb.read(A_RX)

    for it in range(45):
        cfg = rng.randrange(16)
        if rng.random() < 0.6:
            cfg |= 1
        od = cfg & 1
        div = rng.choice((0, 0, 0, 1, 1, 2, 3))
        filt = rng.choice((0, 1, 2, 3, 3, 6))
        tmo = rng.choice((0, 2, 5, 64, 64))
        await conf(tb, div=div, divod=rng.choice((0, 0, 1, 2)), filt=filt, tmo=tmo, cfg=cfg,
                   inte=rng.getrandbits(12))
        await tb.write(A_BCNT, rng.randrange(4))
        for i in range(rng.randrange(4)):
            await tb.write(A_TX, rng.getrandbits(8))
        byts = [rng.getrandbits(8) for i in range(4)]
        L = rng.choice((0, 8, 15, 30, 45, 90))
        pg = rng.choice((0.0, 0.0, 0.01, 0.05))
        plo = rng.randrange(280, 520)
        phi = plo + rng.randrange(0, 200)

        def f(mm, byts=byts, L=L, pg=pg, plo=plo, phi=phi):
            if mm.st == SLOT and mm.t < L and ((byts[mm.nbyte % 4] >> mm.nslot) & 1) == 0:
                return 0
            if mm.st == RST and plo <= mm.t < phi:
                return 0
            if rng.random() < pg:
                return 0
            return 1
        tb.ow_fn = f
        op = rng.choice((1, 2, 2, 3, 3, 4, 5, 5, 6, 6, 6, 0, 9))
        await cmd(tb, op, rng.getrandbits(8))
        n = 0
        while m.busy and n < 900:
            if rng.random() < 0.012:
                await rand_op(True)
                n += 2
            else:
                await tb.step()
                n += 1
        if m.busy:
            await tb.write(A_CTRL, rng.choice((1, 3, 5, 7)))
        await tb.steps(3)
        for i in range(rng.randrange(4)):
            await rand_op(False)
            await tb.steps(rng.randrange(3))
        await tb.idle(2, 900)
        tb.ow_fn = None
        await tb.steps(8)
        await clr(tb)
