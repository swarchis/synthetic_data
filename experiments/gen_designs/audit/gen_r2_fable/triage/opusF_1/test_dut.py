import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 50

CTRL = 0x00
STATUS = 0x04
CLKDIV = 0x08
CSTIME = 0x0C
CMD = 0x10
ADDR = 0x14
LEN = 0x18
REMAIN = 0x1C
TXDATA = 0x20
RXDATA = 0x24
FIFOCTL = 0x28
ERRSTAT = 0x2C
POLLCFG = 0x30
POLLTIME = 0x34
POLLSTAT = 0x38
WRENOP = 0x3C
IE = 0x40
RIS = 0x44
MIS = 0x48

FULL = [STATUS, RIS, ERRSTAT, POLLSTAT, REMAIN, RXDATA, MIS]
LIGHT = [STATUS, POLLSTAT]
ROT = [CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, TXDATA, FIFOCTL, POLLCFG, POLLTIME,
       WRENOP, IE, 0x4C, 0xFFC, 0x1004, 0xABCDE047, 0x7, 0x3FE8, 0x80]
NOISE = [CMD, CTRL, TXDATA, RXDATA, ERRSTAT, RIS, ADDR, CLKDIV, LEN]


def mkcmd(op, alen=0, dummy=0, dirw=0, poll=0, wren=0):
    return ((op & 0xFF) | ((alen & 3) << 8) | ((dummy & 15) << 10)
            | ((dirw & 1) << 14) | ((poll & 1) << 15) | ((wren & 1) << 16))


class Model:
    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.div = 3
        self.sdly = 0
        self.setup = 1
        self.hold = 1
        self.desel = 3
        self.cmd = 0
        self.addr = 0
        self.len = 0
        self.caddr = 0
        self.clen = 0
        self.txthr = 0
        self.rxthr = 0
        self.txstart = 0
        self.err = 0
        self.pop = 5
        self.pbit = 0
        self.pint = 0x10
        self.presc = 15
        self.tosel = 0
        self.tmo = 0
        self.pstat = 0
        self.pcount = 0
        self.tocnt = 0
        self.wrenop = 6
        self.ie = 0
        self.ris = 0
        self.pend = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.seq = 0
        self.abortp = 0
        self.state = 0
        self.pt = 0
        self.bc = 0
        self.phase = 0
        self.remain = 0
        self.dcnt = 0
        self.cs_n = 1
        self.actpol = 0
        self.txbyte = 0
        self.fop = 0
        self.fkind = 0
        self.fdir = 0
        self.s1 = 0
        self.s2 = 0
        self.rxsr = 0
        self.hist = [0, 0, 0]
        self.tb = 0
        self.icnt = 0
        self.armed = 0

    def risv(self):
        v = self.ris
        if self.err:
            v |= 2
        if len(self.tx) <= self.txthr:
            v |= 0x10
        if len(self.rx) > self.rxthr:
            v |= 0x20
        return v

    def status(self):
        txl = len(self.tx)
        rxl = len(self.rx)
        texp = 1 if (self.armed and self.tocnt == 0) else 0
        v = (1 if self.seq else 0) | ((1 - self.cs_n) << 1) | ((1 if self.dcnt else 0) << 2)
        v |= (self.abortp << 3) | (self.seq << 4) | (texp << 7)
        v |= (self.state << 8) | (self.phase << 12)
        v |= (txl << 16) | (rxl << 20)
        v |= (1 if txl == 0 else 0) << 24
        v |= (1 if txl == 8 else 0) << 25
        v |= (1 if rxl == 0 else 0) << 26
        v |= (1 if rxl == 8 else 0) << 27
        return v

    def read(self, addr):
        i = (addr >> 2) & 0x3FF
        if i == 0:
            return self.en | (self.cpol << 1) | (self.nostall << 2)
        if i == 1:
            return self.status()
        if i == 2:
            return self.div | (self.sdly << 8)
        if i == 3:
            return self.setup | (self.hold << 8) | (self.desel << 16)
        if i == 4:
            return self.cmd
        if i == 5:
            return self.addr
        if i == 6:
            return self.len
        if i == 7:
            return self.remain
        if i == 8:
            return 0
        if i == 9:
            return self.rx[0] if self.rx else 0
        if i == 10:
            return self.txthr | (self.rxthr << 8) | (self.txstart << 16)
        if i == 11:
            return self.err
        if i == 12:
            return self.pop | (self.pbit << 8) | (self.pint << 16)
        if i == 13:
            return self.presc | (self.tosel << 8) | (self.tmo << 16)
        if i == 14:
            return self.pstat | (self.pcount << 8) | (self.tocnt << 16)
        if i == 15:
            return self.wrenop
        if i == 16:
            return self.ie
        if i == 17:
            return self.risv()
        if i == 18:
            return self.risv() & self.ie
        return 0

    def sck(self):
        if self.state == 3:
            return 1
        if self.state == 2:
            return 0
        return self.actpol

    def mosi(self):
        if self.state not in (2, 3):
            return 0
        if self.phase == 0:
            return (self.fop >> self.bc) & 1
        if self.phase == 1:
            return (self.caddr >> self.bc) & 1
        if self.phase == 3 and self.fdir:
            return (self.txbyte >> self.bc) & 1
        return 0

    def step(self, psel, pen, pwr, paddr, pwdata, miso):
        idx = (paddr >> 2) & 0x3FF
        acc = psel == 1 and pen == 1
        wi = idx if (acc and pwr == 1) else -1
        rdrx = acc and pwr == 0 and idx == 9
        busy = self.seq != 0
        txl = len(self.tx)
        rxl = len(self.rx)
        texp = self.armed == 1 and self.tocnt == 0
        ab = self.abortp
        st = self.state
        pt = self.pt
        fk = self.fkind
        alen = ((self.cmd >> 8) & 3) if fk == 2 else 0
        dummy = ((self.cmd >> 10) & 15) if fk == 2 else 0
        n = {}
        ev = {"pop": 0, "push": -1, "txs": 0, "rxs": 0, "fe": 0}

        def start_bit():
            n["state"] = 2
            n["pt"] = self.div

        def enter_hold():
            n["state"] = 6
            n["pt"] = self.hold

        def fetch():
            if txl > 0:
                ev["pop"] = 1
                n["txbyte"] = self.tx[0]
                n["bc"] = 7
                start_bit()
            else:
                n["state"] = 4
                ev["txs"] = 1

        def store():
            if fk == 4:
                n["rem"] = (self.remain - 1) & 0xFFFF
                enter_hold()
            elif rxl < 8:
                ev["push"] = self.rxsr
                n["rem"] = (self.remain - 1) & 0xFFFF
                if self.remain == 1:
                    enter_hold()
                else:
                    n["bc"] = 7
                    start_bit()
            else:
                n["state"] = 5
                ev["rxs"] = 1

        def field_end():
            ph = self.phase
            if ph == 0 and alen in (1, 2):
                n["phase"] = 1
                n["bc"] = 23 if alen == 1 else 31
                start_bit()
            elif ph <= 1 and dummy > 0:
                n["phase"] = 2
                n["bc"] = dummy - 1
                start_bit()
            elif ph <= 2:
                if self.remain != 0:
                    n["phase"] = 3
                    if self.fdir:
                        fetch()
                    else:
                        n["bc"] = 7
                        start_bit()
                else:
                    enter_hold()
            elif self.fdir:
                n["rem"] = (self.remain - 1) & 0xFFFF
                if self.remain == 1:
                    enter_hold()
                else:
                    fetch()
            else:
                store()

        # ---------------- frame engine
        if st == 0:
            req = self.seq in (1, 2, 4)
            lvl_ok = True
            if self.seq == 2 and ((self.cmd >> 14) & 1) and self.clen != 0:
                lvl_ok = txl >= self.txstart
            if req and ab == 0 and self.dcnt == 0 and lvl_ok:
                k = self.seq
                n["cs"] = 0
                n["state"] = 1
                n["pt"] = self.setup
                n["phase"] = 0
                n["bc"] = 7
                n["fkind"] = k
                if k == 1:
                    n["fop"] = self.wrenop
                    n["rem"] = 0
                elif k == 2:
                    n["fop"] = self.cmd & 0xFF
                    n["rem"] = self.clen
                else:
                    n["fop"] = self.pop
                    n["rem"] = 1
                n["fdir"] = 1 if (k == 2 and ((self.cmd >> 14) & 1)) else 0
        elif st == 1:
            if ab:
                enter_hold()
            elif pt == 0:
                start_bit()
            else:
                n["pt"] = pt - 1
        elif st == 2:
            if pt == 0:
                n["state"] = 3
                n["pt"] = self.div
            else:
                n["pt"] = pt - 1
        elif st == 3:
            if pt != 0:
                n["pt"] = pt - 1
            elif ab:
                enter_hold()
            elif self.bc != 0:
                n["bc"] = self.bc - 1
                start_bit()
            else:
                field_end()
        elif st == 4:
            if ab:
                enter_hold()
            else:
                fetch()
        elif st == 5:
            if ab:
                enter_hold()
            else:
                store()
        elif st == 6:
            if pt == 0:
                n["cs"] = 1
                n["state"] = 0
                ev["fe"] = 1
            else:
                n["pt"] = pt - 1

        # ---------------- sequencer
        fe = ev["fe"]
        s = self.seq
        accepted = wi == 4 and self.en == 1 and not busy
        ends = 0
        nseq = s
        startpoll = 0
        evaluate = 0
        reint = 0
        if s == 0:
            if accepted:
                nseq = 1 if ((pwdata >> 16) & 1) else 2
        elif s == 1:
            if fe:
                if ab:
                    ends = 8
                else:
                    nseq = 2
            elif ab and st == 0:
                ends = 8
        elif s == 2:
            if fe:
                if ab:
                    ends = 8
                elif (self.cmd >> 15) & 1:
                    startpoll = 1
                    nseq = 3
                else:
                    ends = 1
            elif ab and st == 0:
                ends = 8
        elif s == 3:
            if ab:
                ends = 8
            elif texp:
                ends = 4
            elif self.icnt == 0:
                nseq = 4
        elif s == 4:
            if fe:
                if ab:
                    ends = 8
                else:
                    evaluate = 1
                    if ((self.rxsr >> self.pbit) & 1) == 0:
                        ends = 1
                    elif texp:
                        ends = 4
                    else:
                        nseq = 3
                        reint = 1
            elif ab and st == 0:
                ends = 8
        if ends:
            nseq = 0

        abreq = wi == 0 and ((pwdata >> 8) & 1) and busy
        stallab = self.nostall and (ev["txs"] or ev["rxs"])
        if ends:
            nab = 0
        else:
            nab = 1 if (ab or abreq or stallab) else 0

        # ---------------- poll time base, interval, timeout
        tick = self.en == 1 and self.tb == 0
        ntb = self.presc if (self.en == 0 or self.tb == 0) else self.tb - 1
        nicnt = self.icnt
        if startpoll or reint:
            nicnt = self.pint
        elif tick and s == 3 and self.icnt:
            nicnt = self.icnt - 1
        ntocnt = self.tocnt
        narmed = self.armed
        if startpoll:
            ntocnt = self.tmo
            narmed = 1 if self.tmo else 0
        elif self.tosel == 0:
            if tick and s in (3, 4) and self.tocnt:
                ntocnt = self.tocnt - 1
        else:
            if evaluate and self.tocnt:
                ntocnt = self.tocnt - 1
        if accepted:
            npc = 0
        elif evaluate:
            npc = min(255, self.pcount + 1)
        else:
            npc = self.pcount
        npst = self.rxsr if evaluate else self.pstat

        # ---------------- errors / interrupts
        eset = 0
        if wi == 4 and busy:
            eset |= 1
        if wi == 4 and self.en == 0:
            eset |= 2
        if wi == 8 and txl == 8:
            eset |= 4
        if rdrx and rxl == 0:
            eset |= 8
        if self.nostall and ev["txs"]:
            eset |= 16
        if self.nostall and ev["rxs"]:
            eset |= 32
        eclr = (pwdata & 0x3F) if wi == 11 else 0
        nerr = (self.err & ~eclr) | eset
        rclr = (pwdata & 0xD) if wi == 17 else 0
        nris = (self.ris & ~rclr) | self.pend
        nirq = 1 if (self.risv() & self.ie) else 0

        # ---------------- fifos
        ntx = list(self.tx)
        if ev["pop"]:
            ntx.pop(0)
        if wi == 8 and txl < 8:
            ntx.append(pwdata & 0xFF)
        if wi == 0 and ((pwdata >> 9) & 1):
            ntx = []
        nrx = list(self.rx)
        if rdrx and rxl > 0:
            nrx.pop(0)
        if ev["push"] >= 0:
            nrx.append(ev["push"])
        if wi == 0 and ((pwdata >> 10) & 1):
            nrx = []

        # ---------------- receive path
        tnow = 1 if (st == 2 and pt == 0) else 0
        k = self.sdly
        sh = tnow if k == 0 else self.hist[k - 1]
        nrxsr = (((self.rxsr << 1) | self.s2) & 0xFF) if sh else self.rxsr
        nhist = [tnow, self.hist[0], self.hist[1]]
        ns2 = self.s1
        ns1 = miso & 1

        nact = self.cpol if self.cs_n == 1 else self.actpol
        if fe:
            ndc = self.desel
        elif self.dcnt:
            ndc = self.dcnt - 1
        else:
            ndc = 0

        # ---------------- commit
        self.state = n.get("state", st)
        self.pt = n.get("pt", pt)
        self.bc = n.get("bc", self.bc)
        self.phase = n.get("phase", self.phase)
        self.remain = n.get("rem", self.remain)
        self.cs_n = n.get("cs", self.cs_n)
        self.txbyte = n.get("txbyte", self.txbyte)
        self.fop = n.get("fop", self.fop)
        self.fkind = n.get("fkind", self.fkind)
        self.fdir = n.get("fdir", self.fdir)
        self.seq = nseq
        self.abortp = nab
        self.pend = ends
        self.tb = ntb
        self.icnt = nicnt
        self.tocnt = ntocnt
        self.armed = narmed
        self.pcount = npc
        self.pstat = npst
        self.err = nerr
        self.ris = nris
        self.irq = nirq
        self.tx = ntx
        self.rx = nrx
        self.rxsr = nrxsr
        self.hist = nhist
        self.s2 = ns2
        self.s1 = ns1
        self.actpol = nact
        self.dcnt = ndc

        if wi == 0:
            self.en = pwdata & 1
            self.cpol = (pwdata >> 1) & 1
            self.nostall = (pwdata >> 2) & 1
        elif wi == 2:
            self.div = pwdata & 0xFF
            self.sdly = (pwdata >> 8) & 3
        elif wi == 3:
            self.setup = pwdata & 15
            self.hold = (pwdata >> 8) & 15
            self.desel = (pwdata >> 16) & 0xFF
        elif wi == 4:
            if accepted:
                self.cmd = pwdata & 0x1FFFF
                self.caddr = self.addr
                self.clen = self.len
        elif wi == 5:
            self.addr = pwdata & 0xFFFFFFFF
        elif wi == 6:
            self.len = pwdata & 0xFFFF
        elif wi == 10:
            self.txthr = pwdata & 15
            self.rxthr = (pwdata >> 8) & 15
            self.txstart = (pwdata >> 16) & 15
        elif wi == 12:
            self.pop = pwdata & 0xFF
            self.pbit = (pwdata >> 8) & 7
            self.pint = (pwdata >> 16) & 0xFF
        elif wi == 13:
            self.presc = pwdata & 0xFF
            self.tosel = (pwdata >> 8) & 1
            self.tmo = (pwdata >> 16) & 0xFFFF
        elif wi == 15:
            self.wrenop = pwdata & 0xFF
        elif wi == 16:
            self.ie = pwdata & 0x3F


class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.mode = "rand"
        self.noise = True
        self.probes = FULL
        self.rotate = True
        self.rot = 0
        self.n = 0

    def next_miso(self):
        if self.mode == "zero":
            return 0
        if self.mode == "one":
            return 1
        return self.rng.getrandbits(1)

    def cmp(self, name, h, exp):
        got = int(h.value)
        if got != exp:
            raise AssertionError("cycle %d %s: got %s expected %s (model STATUS %s)" % (
                self.n, name, hex(got), hex(exp), hex(self.m.status())))

    async def check(self):
        dut = self.dut
        m = self.m
        await Timer(1, "ns")
        self.cmp("cs_n_o", dut.cs_n_o, m.cs_n)
        self.cmp("sck_o", dut.sck_o, m.sck())
        self.cmp("mosi_o", dut.mosi_o, m.mosi())
        self.cmp("IRQ", dut.IRQ, m.irq)
        self.cmp("PREADY", dut.PREADY, 1)
        addrs = list(self.probes)
        if self.rotate:
            addrs.append(ROT[self.rot % len(ROT)])
            self.rot += 1
        for a in addrs:
            dut.PADDR.value = a
            await Timer(1, "ns")
            self.cmp("PRDATA[" + hex(a) + "]", dut.PRDATA, m.read(a))

    async def cycle(self, psel=0, pen=0, pwr=0, paddr=STATUS, pwdata=0):
        dut = self.dut
        paddr &= 0xFFFFFFFF
        pwdata &= 0xFFFFFFFF
        miso = self.next_miso()
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwr
        dut.PADDR.value = paddr
        dut.PWDATA.value = pwdata
        dut.miso_i.value = miso
        await RisingEdge(dut.PCLK)
        self.m.step(psel, pen, pwr, paddr, pwdata, miso)
        self.n += 1
        await self.check()
        await FallingEdge(dut.PCLK)

    async def idle(self, k=1):
        for _ in range(k):
            if self.noise and self.rng.random() < 0.3:
                c = self.rng.choice(((0, 0, 0), (0, 1, 1), (1, 0, 1), (0, 1, 0), (1, 0, 0), (0, 0, 1)))
                await self.cycle(c[0], c[1], c[2], self.rng.choice(NOISE), self.rng.getrandbits(32))
            else:
                await self.cycle()

    async def write(self, addr, data):
        await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def read(self, addr):
        await self.cycle(1, 0, 0, addr, 0)
        await self.cycle(1, 1, 0, addr, 0)

    async def abort(self):
        m = self.m
        await self.write(CTRL, m.en | (m.cpol << 1) | (m.nostall << 2) | 0x100)

    async def wait_for(self, fn, limit):
        k = 0
        while not fn() and k < limit:
            await self.idle(1)
            k += 1

    async def drain(self, limit=4000):
        k = 0
        while self.m.seq != 0 and k < limit:
            if self.m.state == 5 and len(self.m.rx) == 8:
                await self.read(RXDATA)
                k += 2
            elif self.m.state == 4 and len(self.m.tx) == 0:
                await self.write(TXDATA, self.rng.getrandbits(8))
                k += 2
            else:
                await self.idle(1)
                k += 1
        if self.m.seq != 0:
            await self.abort()
            k = 0
            while self.m.seq != 0 and k < 4000:
                await self.idle(1)
                k += 1
        await self.idle(2)

    async def areset(self):
        dut = self.dut
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        await Timer(7, "ns")
        dut.PRESETn.value = 0
        self.m.reset()
        await self.check()
        await RisingEdge(dut.PCLK)
        await self.check()
        await FallingEdge(dut.PCLK)
        dut.PRESETn.value = 1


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


async def mk(dut, seed):
    tb = TB()
    tb.setup(dut, seed)
    await start(dut)
    return tb


@cocotb.test()
async def test_regs(dut):
    tb = await mk(dut, 11)
    rng = tb.rng
    await tb.idle(3)
    addrs = [CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN, TXDATA, RXDATA, FIFOCTL, ERRSTAT,
             POLLCFG, POLLTIME, POLLSTAT, WRENOP, IE, RIS, MIS, STATUS, 0x4C, 0x200, 0xFFC]
    for a in addrs:
        for v in (rng.getrandbits(32), 0xFFFFFFFF, 0, rng.getrandbits(32)):
            await tb.write(a, v)
            await tb.idle(1)
    for v in (0xFFFFFFFF, 0, 0x5, 0x2, 0x4, 0x701, 0xF8, 0x0):
        await tb.write(CTRL, v)
        await tb.idle(2)
    await tb.write(0xFFFFF000 | CLKDIV | 3, 0x1FF)
    await tb.write(0x80000000 | CSTIME | 2, 0xFFFFFFFF)
    await tb.write(0x00001000 | IE, 0x3F)
    await tb.write(0x7FFFF000 | ERRSTAT | 1, 0x3F)
    await tb.idle(3)
    await tb.write(CLKDIV, 0x100)
    await tb.write(CSTIME, 0x00020101)
    await tb.write(LEN, 0)
    await tb.write(ADDR, 0x89ABCDEF)
    await tb.write(CTRL, 1)
    await tb.write(CMD, mkcmd(0x9F, 1, 2) | 0xFFFE0000)
    await tb.drain()
    await tb.write(CMD, mkcmd(0x02, 2, 3, 1, 0, 1))
    await tb.drain()
    await tb.write(CMD, mkcmd(0x35, 3, 0))
    await tb.drain()
    await tb.write(RIS, 0xFFFFFFFF)
    await tb.idle(3)


@cocotb.test()
async def test_fifo(dut):
    tb = await mk(dut, 22)
    rng = tb.rng
    await tb.write(IE, 0x3F)
    await tb.write(FIFOCTL, 0x00000203)
    for i in range(10):
        await tb.write(TXDATA, rng.getrandbits(32))
        if i % 3 == 0:
            await tb.idle(1)
    await tb.read(RXDATA)
    await tb.read(RXDATA)
    await tb.write(ERRSTAT, 0x4)
    await tb.idle(2)
    await tb.write(RIS, 0x3F)
    await tb.write(ERRSTAT, 0x3F)
    for t in range(10):
        await tb.write(FIFOCTL, t | ((9 - t) << 8))
        await tb.write(CTRL, 0x200 if t == 4 else 0)
        await tb.write(TXDATA, t)
    await tb.write(CTRL, 0x600)
    await tb.idle(2)
    tb.mode = "rand"
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, 0)
    await tb.write(LEN, 10)
    await tb.write(CMD, mkcmd(0x03))
    await tb.wait_for(lambda: tb.m.state == 5, 1500)
    await tb.idle(4)
    for t in range(10):
        await tb.write(FIFOCTL, t << 8)
    for _ in range(3):
        await tb.read(RXDATA)
    await tb.drain()
    for _ in range(9):
        await tb.read(RXDATA)
    await tb.write(ERRSTAT, 0x3F)
    # TX contents through a write frame
    for v in (0x11, 0x22, 0x33):
        await tb.write(TXDATA, v)
    await tb.write(CTRL, 0x201)
    for v in (0xA5, 0x3C, 0xF0):
        await tb.write(TXDATA, v)
    await tb.write(LEN, 3)
    await tb.write(CMD, mkcmd(0x02, 0, 0, 1))
    await tb.drain()
    await tb.write(CTRL, 0x601)
    await tb.idle(3)


@cocotb.test()
async def test_read_frames(dut):
    tb = await mk(dut, 101)
    rng = tb.rng
    await tb.write(IE, 0x2D)
    await tb.idle(2)
    for k in range(14):
        cpol = k & 1
        big = (k == 6)
        div = 6 if big else rng.choice([0, 0, 0, 1, 1, 2, 3])
        sdly = k % 4
        await tb.write(CTRL, 0x401 | (cpol << 1))
        await tb.write(CLKDIV, div | (sdly << 8) | (rng.getrandbits(22) << 10))
        await tb.write(CSTIME, rng.randint(0, 4) | (rng.randint(0, 4) << 8) | (rng.choice([0, 1, 3, 9]) << 16))
        alen = 1 if big else (k // 2) % 4
        dummy = 1 if big else rng.choice([0, 1, 3, 15])
        ln = 1 if big else rng.randint(0, 8)
        await tb.write(FIFOCTL, rng.getrandbits(32))
        await tb.write(ADDR, rng.getrandbits(32))
        await tb.write(LEN, ln | (rng.getrandbits(16) << 16))
        await tb.write(CMD, mkcmd(rng.getrandbits(8), alen, dummy) | (rng.getrandbits(15) << 17))
        await tb.write(ADDR, rng.getrandbits(32))
        await tb.write(LEN, rng.getrandbits(16))
        await tb.drain(6000)
        for _ in range(rng.randint(0, ln + 1)):
            await tb.read(RXDATA)
        await tb.write(RIS, 0xF)
        await tb.write(ERRSTAT, 0x3F)


@cocotb.test()
async def test_write_frames(dut):
    tb = await mk(dut, 202)
    rng = tb.rng
    await tb.write(IE, 0x31)
    for k in range(12):
        cpol = (k >> 1) & 1
        await tb.write(CTRL, 0x601 | (cpol << 1))
        await tb.write(CLKDIV, rng.choice([0, 0, 1, 2]) | (rng.randint(0, 3) << 8))
        await tb.write(CSTIME, rng.randint(0, 3) | (rng.randint(0, 3) << 8) | (rng.choice([0, 2, 5]) << 16))
        ln = rng.randint(0, 9)
        txstart = rng.randint(0, 8)
        await tb.write(FIFOCTL, rng.randint(0, 15) | (rng.randint(0, 8) << 8) | (txstart << 16))
        pre = rng.randint(0, min(ln, 8))
        for _ in range(pre):
            await tb.write(TXDATA, rng.getrandbits(8))
        await tb.write(ADDR, rng.getrandbits(32))
        await tb.write(LEN, ln)
        await tb.write(CMD, mkcmd(rng.getrandbits(8), k % 4, rng.choice([0, 0, 2, 7]), 1))
        pushes = pre
        guard = 0
        while tb.m.seq != 0 and guard < 3000:
            gap = rng.randint(1, 12)
            await tb.idle(gap)
            guard += gap
            if pushes < 12 and tb.m.seq != 0:
                await tb.write(TXDATA, rng.getrandbits(8))
                pushes += 1
                guard += 2
        await tb.drain()
        await tb.write(RIS, 0xF)
        await tb.write(ERRSTAT, 0x3F)


@cocotb.test()
async def test_poll(dut):
    tb = await mk(dut, 44)
    rng = tb.rng
    await tb.write(IE, 0x0D)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 0x100)
    await tb.write(CSTIME, 0x00020100)
    # write enable frame then command frame
    await tb.write(WRENOP, 0xA5)
    await tb.write(CMD, mkcmd(0xC7, wren=1))
    await tb.write(WRENOP, 0x3C)
    await tb.drain()
    await tb.write(RIS, 0x1)
    # WREN + write + poll, random status
    tb.mode = "rand"
    await tb.write(POLLCFG, 0x05 | (3 << 8) | (2 << 16))
    await tb.write(POLLTIME, 1)
    await tb.write(TXDATA, 0x11)
    await tb.write(TXDATA, 0x22)
    await tb.write(ADDR, 0x00ABCDEF)
    await tb.write(LEN, 2)
    await tb.write(CMD, mkcmd(0x02, 1, 0, 1, 1, 1))
    await tb.drain()
    # timeout with TOSEL=0
    tb.mode = "one"
    await tb.write(POLLCFG, 0x05 | (7 << 8) | (1 << 16))
    await tb.write(POLLTIME, 2 | (40 << 16))
    await tb.write(CMD, mkcmd(0xD8, 0, 0, 0, 1, 0))
    await tb.drain()
    # timeout with TOSEL=1
    await tb.write(POLLTIME, 0 | (1 << 8) | (3 << 16))
    await tb.write(CMD, mkcmd(0x20, 1, 0, 0, 1, 1))
    await tb.drain()
    await tb.idle(5)
    # TEXP during poll frame but status bit 0 -> DONE
    tb.mode = "zero"
    await tb.write(POLLCFG, 0x05)
    await tb.write(POLLTIME, 0 | (2 << 16))
    await tb.write(CMD, mkcmd(0x21, 0, 0, 0, 1))
    await tb.drain()
    # TEXP during poll frame and bit 1 -> TIMEOUT at evaluation
    tb.mode = "one"
    await tb.write(POLLTIME, 0 | (20 << 16))
    await tb.write(CMD, mkcmd(0x22, 0, 0, 0, 1))
    await tb.drain()
    # no timeout, random status, POLLCFG changed while running
    tb.mode = "rand"
    await tb.write(POLLTIME, 3)
    await tb.write(CMD, mkcmd(0x60, 0, 0, 0, 1))
    for _ in range(6):
        await tb.idle(rng.randint(5, 30))
        await tb.write(POLLCFG, rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.randint(0, 3) << 16))
    await tb.drain()
    # EN toggled during PWAIT, CMD while busy and disabled, PRESC change
    tb.mode = "one"
    await tb.write(POLLCFG, 0x05 | (8 << 16))
    await tb.write(POLLTIME, 1 | (100 << 16))
    await tb.write(CMD, mkcmd(0x05, poll=1))
    await tb.wait_for(lambda: tb.m.seq == 3, 500)
    await tb.idle(3)
    await tb.write(CTRL, 0)
    await tb.idle(25)
    await tb.write(CMD, mkcmd(0x77))
    await tb.write(CTRL, 1)
    await tb.idle(30)
    await tb.write(POLLTIME, 0 | (100 << 16))
    await tb.idle(20)
    tb.mode = "zero"
    await tb.drain()
    await tb.write(ERRSTAT, 0x3F)
    # RIS clear on the same edge as the sticky set
    tb.mode = "one"
    await tb.write(RIS, 0xD)
    await tb.write(POLLCFG, 0x05 | (200 << 16))
    await tb.write(POLLTIME, 0)
    await tb.write(CMD, mkcmd(0x05, poll=1))
    await tb.wait_for(lambda: tb.m.seq == 3, 500)
    await tb.idle(4)
    await tb.abort()
    await tb.write(RIS, 0x8)
    await tb.idle(2)
    await tb.write(RIS, 0x8)
    await tb.idle(2)
    # accepted CMD clears COUNT
    tb.mode = "rand"
    await tb.write(CMD, mkcmd(0x9F))
    await tb.drain()


@cocotb.test()
async def test_poll_count_sat(dut):
    tb = await mk(dut, 88)
    tb.noise = False
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, 0)
    await tb.write(POLLCFG, 0x05)
    await tb.write(POLLTIME, 0)
    await tb.write(IE, 0x1)
    tb.mode = "one"
    await tb.write(CMD, mkcmd(0x05, poll=1))
    tb.probes = LIGHT
    tb.rotate = False
    await tb.wait_for(lambda: tb.m.pcount == 255, 12000)
    await tb.idle(90)
    tb.probes = FULL
    tb.rotate = True
    tb.mode = "zero"
    await tb.drain()
    await tb.write(CMD, mkcmd(0x9F))
    await tb.drain()


@cocotb.test()
async def test_stall(dut):
    tb = await mk(dut, 33)
    rng = tb.rng
    await tb.write(IE, 0x3F)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, 0x00020101)
    # TX stall, waiting
    await tb.write(TXDATA, 0xA1)
    await tb.write(ADDR, 0x0055AA33)
    await tb.write(LEN, 5)
    await tb.write(CMD, mkcmd(0x02, 1, 0, 1))
    for _ in range(4):
        await tb.wait_for(lambda: tb.m.state == 4 or tb.m.seq == 0, 2000)
        await tb.idle(rng.randint(1, 20))
        await tb.write(TXDATA, rng.getrandbits(8))
    await tb.drain()
    # TX stall, NOSTALL set while waiting
    await tb.write(TXDATA, 0x5E)
    await tb.write(LEN, 3)
    await tb.write(CMD, mkcmd(0x32, 0, 2, 1))
    await tb.wait_for(lambda: tb.m.state == 4, 2000)
    await tb.idle(6)
    await tb.write(CTRL, 5)
    await tb.drain()
    await tb.write(ERRSTAT, 0x3F)
    await tb.write(RIS, 0xF)
    # NOSTALL from start with TXSTART
    await tb.write(FIFOCTL, (2 << 16) | 0x0503)
    await tb.write(TXDATA, 1)
    await tb.write(TXDATA, 2)
    await tb.write(LEN, 5)
    await tb.write(CMD, mkcmd(0x12, 2, 0, 1, 0, 1))
    await tb.drain()
    await tb.write(ERRSTAT, 0x10)
    await tb.write(RIS, 0xF)
    # RX stall, waiting
    await tb.write(CTRL, 0x401)
    await tb.write(FIFOCTL, 0x0400)
    await tb.write(LEN, 11)
    await tb.write(CMD, mkcmd(0x0B, 1, 8))
    await tb.wait_for(lambda: tb.m.state == 5, 3000)
    await tb.idle(15)
    await tb.read(RXDATA)
    await tb.read(RXDATA)
    await tb.wait_for(lambda: tb.m.state == 5 or tb.m.seq == 0, 3000)
    await tb.idle(5)
    for _ in range(4):
        await tb.read(RXDATA)
    await tb.drain()
    for _ in range(9):
        await tb.read(RXDATA)
    # RX flush during a read
    await tb.write(LEN, 14)
    await tb.write(CMD, mkcmd(0x03, 1))
    for _ in range(6):
        await tb.idle(rng.randint(3, 40))
        await tb.write(CTRL, 0x401)
    await tb.drain()
    # NOSTALL RX overrun
    await tb.write(CTRL, 0x405)
    await tb.write(LEN, 10)
    await tb.write(CMD, mkcmd(0x03))
    await tb.drain()
    await tb.write(ERRSTAT, 0x3F)
    await tb.write(RIS, 0xF)
    # poll frame with RX FIFO full: no stall
    await tb.write(CTRL, 0x401)
    await tb.write(LEN, 8)
    await tb.write(CMD, mkcmd(0x03))
    await tb.drain()
    await tb.write(POLLTIME, 0)
    await tb.write(POLLCFG, 0x05)
    tb.mode = "rand"
    await tb.write(LEN, 0)
    await tb.write(CMD, mkcmd(0x05, poll=1))
    await tb.drain()
    await tb.idle(3)


@cocotb.test()
async def test_abort(dut):
    tb = await mk(dut, 55)
    rng = tb.rng
    await tb.write(IE, 0x0F)
    await tb.write(CTRL, 1)
    await tb.abort()
    await tb.idle(3)
    for t in range(22):
        nost = 1 if t % 6 == 5 else 0
        await tb.write(CTRL, 0x601 | (rng.randint(0, 1) << 1) | (nost << 2))
        await tb.write(CLKDIV, rng.randint(0, 2) | (rng.randint(0, 3) << 8))
        await tb.write(CSTIME, rng.randint(0, 3) | (rng.randint(0, 3) << 8) | (rng.choice([0, 1, 4, 9]) << 16))
        await tb.write(POLLCFG, rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.randint(0, 6) << 16))
        await tb.write(POLLTIME, rng.randint(0, 3) | (rng.randint(0, 1) << 8) | (rng.choice([0, 0, 5, 30]) << 16))
        tb.mode = rng.choice(["one", "one", "rand"])
        dirw = rng.randint(0, 1)
        ln = rng.randint(0, 4)
        if dirw:
            for _ in range(rng.randint(0, ln)):
                await tb.write(TXDATA, rng.getrandbits(8))
        await tb.write(FIFOCTL, rng.randint(0, 3) << 16)
        await tb.write(ADDR, rng.getrandbits(32))
        await tb.write(LEN, ln)
        await tb.write(CMD, mkcmd(rng.getrandbits(8), rng.randint(0, 3), rng.choice([0, 0, 3]),
                                  dirw, rng.randint(0, 1), rng.randint(0, 1)))
        await tb.idle(rng.randint(0, 160))
        await tb.abort()
        if rng.random() < 0.3:
            await tb.idle(rng.randint(0, 4))
            await tb.abort()
        await tb.drain(3000)
        await tb.write(RIS, 0xF)
        await tb.write(ERRSTAT, 0x3F)
    # abort in SETUP
    tb.mode = "rand"
    await tb.write(CTRL, 0x601)
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, 0x0003010C)
    await tb.write(LEN, 2)
    await tb.write(CMD, mkcmd(0x9F))
    await tb.wait_for(lambda: tb.m.state == 1, 100)
    await tb.abort()
    await tb.drain()
    # abort in the deselect gap between WREN and CMD frames
    await tb.write(CSTIME, 0x00280000)
    await tb.write(CMD, mkcmd(0x06, wren=1))
    await tb.wait_for(lambda: tb.m.seq == 2, 300)
    await tb.idle(3)
    await tb.abort()
    await tb.idle(1)
    # abort in WREN while waiting for deselect
    await tb.write(CMD, mkcmd(0x06, wren=1))
    await tb.idle(2)
    await tb.abort()
    await tb.drain()
    # abort in a long HIGH/LOW phase
    await tb.write(CSTIME, 0x00010101)
    await tb.write(CLKDIV, 9)
    await tb.write(CMD, mkcmd(0x0B, 1))
    await tb.idle(25)
    await tb.abort()
    await tb.drain()
    # abort in TXWAIT
    await tb.write(CLKDIV, 0)
    await tb.write(LEN, 3)
    await tb.write(CMD, mkcmd(0x02, 0, 0, 1))
    await tb.wait_for(lambda: tb.m.state == 4, 300)
    await tb.idle(5)
    await tb.abort()
    await tb.drain()
    await tb.idle(3)


@cocotb.test()
async def test_cmd_err(dut):
    tb = await mk(dut, 66)
    await tb.write(IE, 0x02)
    await tb.write(CMD, mkcmd(0x9F))
    await tb.idle(3)
    await tb.write(ERRSTAT, 0x1)
    await tb.idle(1)
    await tb.write(ERRSTAT, 0x2)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 2)
    await tb.write(CSTIME, 0x00040202)
    await tb.write(ADDR, 0x12345678)
    await tb.write(LEN, 3)
    await tb.write(CMD, mkcmd(0x0B, 2, 4))
    await tb.idle(10)
    await tb.write(CMD, mkcmd(0x55))
    await tb.write(ADDR, 0xFFFFFFFF)
    await tb.write(LEN, 0)
    await tb.write(CTRL, 0)
    await tb.write(CMD, mkcmd(0x66))
    await tb.drain()
    await tb.write(CMD, mkcmd(0x44))
    await tb.write(ERRSTAT, 0x3F)
    await tb.write(CTRL, 1)
    await tb.write(CMD, mkcmd(0x44, 1))
    await tb.drain()
    # poll count then reset by accepted CMD
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, 0)
    await tb.write(POLLTIME, 0)
    await tb.write(POLLCFG, 0x05)
    tb.mode = "one"
    await tb.write(CMD, mkcmd(0x05, poll=1))
    await tb.wait_for(lambda: tb.m.pcount >= 3, 1000)
    tb.mode = "zero"
    await tb.drain()
    await tb.idle(3)
    await tb.write(CMD, mkcmd(0x9F))
    await tb.drain()


@cocotb.test()
async def test_async_reset(dut):
    tb = await mk(dut, 77)
    rng = tb.rng
    for _ in range(3):
        await tb.write(IE, 0x3F)
        await tb.write(CTRL, 0x3)
        await tb.write(CLKDIV, 0x101)
        await tb.write(CSTIME, 0x00050202)
        await tb.write(POLLTIME, 1 | (50 << 16))
        await tb.write(TXDATA, 0x5A)
        await tb.write(TXDATA, 0xC3)
        await tb.write(LEN, 2)
        await tb.write(ADDR, rng.getrandbits(32))
        await tb.write(CMD, mkcmd(0x02, 2, 1, 1, 1, 1))
        await tb.idle(rng.randint(5, 150))
        await tb.areset()
        await tb.idle(5)
    await tb.write(CTRL, 1)
    await tb.write(LEN, 2)
    await tb.write(CMD, mkcmd(0x03, 1))
    await tb.drain()


@cocotb.test()
async def test_random(dut):
    tb = await mk(dut, 99)
    rng = tb.rng
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, 0x00010101)
    await tb.write(POLLTIME, 1 | (20 << 16))
    await tb.write(POLLCFG, 0x05 | (1 << 16))
    await tb.write(IE, rng.getrandbits(6))
    while tb.n < 6500:
        r = rng.random()
        if r < 0.22:
            await tb.idle(rng.randint(1, 25))
        elif r < 0.34:
            await tb.write(TXDATA, rng.getrandbits(32))
        elif r < 0.44:
            await tb.read(RXDATA)
        elif r < 0.58:
            if rng.random() < 0.5:
                await tb.write(ADDR, rng.getrandbits(32))
            if rng.random() < 0.6:
                await tb.write(LEN, rng.choice([0, 1, 2, 3, 5, 8, 12]))
            c = mkcmd(rng.getrandbits(8), rng.randint(0, 3), rng.choice([0, 0, 1, 2, 5]),
                      rng.randint(0, 1), 1 if rng.random() < 0.3 else 0,
                      1 if rng.random() < 0.3 else 0)
            await tb.write(CMD, c | (rng.getrandbits(15) << 17))
        elif r < 0.64:
            v = (1 if rng.random() < 0.9 else 0) | (rng.randint(0, 1) << 1)
            if rng.random() < 0.15:
                v |= 4
            if rng.random() < 0.2:
                v |= 0x100
            if rng.random() < 0.06:
                v |= 0x200
            if rng.random() < 0.08:
                v |= 0x400
            v |= rng.getrandbits(5) << 3
            v |= rng.getrandbits(20) << 11
            await tb.write(CTRL, v)
        elif r < 0.68:
            await tb.write(CLKDIV, rng.randint(0, 3) | (rng.randint(0, 3) << 8))
        elif r < 0.71:
            await tb.write(CSTIME, rng.randint(0, 3) | (rng.randint(0, 3) << 8) | (rng.randint(0, 6) << 16))
        elif r < 0.75:
            await tb.write(FIFOCTL, rng.randint(0, 15) | (rng.randint(0, 15) << 8)
                           | (rng.choice([0, 0, 1, 2, 4, 8, 9]) << 16))
        elif r < 0.78:
            await tb.write(POLLCFG, rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.randint(0, 5) << 16))
        elif r < 0.81:
            await tb.write(POLLTIME, rng.randint(0, 3) | (rng.randint(0, 1) << 8)
                           | (rng.choice([0, 3, 10, 40]) << 16))
        elif r < 0.84:
            await tb.write(IE, rng.getrandbits(32))
        elif r < 0.87:
            await tb.write(RIS, rng.getrandbits(32))
        elif r < 0.90:
            await tb.write(ERRSTAT, rng.getrandbits(32))
        elif r < 0.92:
            await tb.write(WRENOP, rng.getrandbits(32))
        elif r < 0.96:
            tb.mode = rng.choice(["zero", "one", "rand", "rand"])
        else:
            await tb.write(rng.choice([STATUS, REMAIN, POLLSTAT, MIS, 0x4C, 0x7F0, RXDATA]),
                           rng.getrandbits(32))
    await tb.write(CTRL, 1)
    await tb.drain()
