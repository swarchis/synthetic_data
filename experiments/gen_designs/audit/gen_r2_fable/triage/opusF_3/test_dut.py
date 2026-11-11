import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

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


def mkcmd(op, alen=0, dummy=0, dirw=0, poll=0, wren=0):
    return (op & 0xFF) | ((alen & 3) << 8) | ((dummy & 0xF) << 10) | ((dirw & 1) << 14) | ((poll & 1) << 15) | ((wren & 1) << 16)


class Model:
    def __init__(self):
        self.reset()

    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.clkdiv = 3
        self.cstime = 0x00030101
        self.cmd = 0
        self.addr = 0
        self.lenr = 0
        self.cmd_addr = 0
        self.cmd_len = 0
        self.remain = 0
        self.tx = []
        self.rx = []
        self.fifoctl = 0
        self.err = 0
        self.pollcfg = 0x00100005
        self.polltime = 0x0000000F
        self.pstatus = 0
        self.pcount = 0
        self.tocnt = 0
        self.wrenop = 6
        self.ie = 0
        self.ris = 0
        self.pend = 0
        self.irq = 0
        self.seq = 0
        self.abortp = 0
        self.state = 0
        self.ptimer = 0
        self.bitcnt = 0
        self.phase = 0
        self.desel = 0
        self.cs_n = 1
        self.actpol = 0
        self.ftype = 0
        self.fop = 0
        self.txbyte = 0
        self.s1 = 0
        self.s2 = 0
        self.rxsr = 0
        self.rise = [0, 0, 0, 0]
        self.presc = 0
        self.intcnt = 0
        self.armed = 0

    def texp(self):
        return 1 if (self.armed and self.tocnt == 0) else 0

    def ris_val(self):
        v = self.ris
        if self.err:
            v |= 2
        if len(self.tx) <= (self.fifoctl & 0xF):
            v |= 0x10
        if len(self.rx) > ((self.fifoctl >> 8) & 0xF):
            v |= 0x20
        return v

    def status(self):
        txl = len(self.tx)
        rxl = len(self.rx)
        v = (1 if self.seq else 0)
        v |= (1 - self.cs_n) << 1
        v |= (1 if self.desel else 0) << 2
        v |= self.abortp << 3
        v |= self.seq << 4
        v |= self.texp() << 7
        v |= self.state << 8
        v |= self.phase << 12
        v |= txl << 16
        v |= rxl << 20
        if txl == 0:
            v |= 1 << 24
        if txl == 8:
            v |= 1 << 25
        if rxl == 0:
            v |= 1 << 26
        if rxl == 8:
            v |= 1 << 27
        return v

    def read(self, idx):
        if idx == 0:
            return self.en | (self.cpol << 1) | (self.nostall << 2)
        if idx == 1:
            return self.status()
        if idx == 2:
            return self.clkdiv
        if idx == 3:
            return self.cstime
        if idx == 4:
            return self.cmd
        if idx == 5:
            return self.addr
        if idx == 6:
            return self.lenr
        if idx == 7:
            return self.remain
        if idx == 8:
            return 0
        if idx == 9:
            return self.rx[0] if self.rx else 0
        if idx == 10:
            return self.fifoctl
        if idx == 11:
            return self.err
        if idx == 12:
            return self.pollcfg
        if idx == 13:
            return self.polltime
        if idx == 14:
            return self.pstatus | (self.pcount << 8) | (self.tocnt << 16)
        if idx == 15:
            return self.wrenop
        if idx == 16:
            return self.ie
        if idx == 17:
            return self.ris_val()
        if idx == 18:
            return self.ris_val() & self.ie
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
            return (self.fop >> self.bitcnt) & 1
        if self.phase == 1:
            return (self.cmd_addr >> self.bitcnt) & 1
        if self.phase == 3 and self.ftype == 2 and ((self.cmd >> 14) & 1):
            return (self.txbyte >> self.bitcnt) & 1
        return 0

    def step(self, psel, pen, pwr, paddr, pwdata, miso):
        idx = (paddr >> 2) & 0x3FF
        wr = bool(psel and pen and pwr)
        rdx = bool(psel and pen and not pwr)

        def W(i):
            return wr and idx == i

        seq = self.seq
        abortp = self.abortp
        state = self.state
        en = self.en
        txl = len(self.tx)
        rxl = len(self.rx)
        texp = self.texp()
        tick = (en == 1) and self.presc == 0
        div = self.clkdiv & 0xFF
        sdly = (self.clkdiv >> 8) & 3
        c_setup = self.cstime & 0xF
        c_hold = (self.cstime >> 8) & 0xF
        c_desel = (self.cstime >> 16) & 0xFF
        txstart = (self.fifoctl >> 16) & 0xF
        cmd = self.cmd
        cdir = (cmd >> 14) & 1
        alen = (cmd >> 8) & 3
        dummy = (cmd >> 10) & 0xF
        cpoll = (cmd >> 15) & 1
        ftype = self.ftype
        remain = self.remain

        n = {
            "state": state, "pt": self.ptimer, "bc": self.bitcnt, "phase": self.phase,
            "remain": remain, "cs": self.cs_n, "ftype": ftype, "fop": self.fop,
            "txbyte": self.txbyte,
        }
        ev = {"pop": False, "push": None, "txstall": False, "rxstall": False, "fend": False}

        def start_bit():
            n["state"] = 2
            n["pt"] = div

        def hold():
            n["state"] = 6
            n["pt"] = c_hold

        def fetch():
            if txl > 0:
                ev["pop"] = True
                n["txbyte"] = self.tx[0]
                n["bc"] = 7
                start_bit()
            else:
                n["state"] = 4
                ev["txstall"] = True

        def store():
            if ftype == 4:
                n["remain"] = remain - 1
                hold()
            elif rxl < 8:
                ev["push"] = self.rxsr
                n["remain"] = remain - 1
                if remain == 1:
                    hold()
                else:
                    n["bc"] = 7
                    start_bit()
            else:
                n["state"] = 5
                ev["rxstall"] = True

        wdir = ftype == 2 and cdir == 1
        has_addr = ftype == 2 and alen in (1, 2)
        has_dummy = ftype == 2 and dummy > 0

        def data_f():
            n["phase"] = 3
            if wdir:
                fetch()
            else:
                n["bc"] = 7
                start_bit()

        def addr_f():
            n["phase"] = 1
            n["bc"] = 23 if alen == 1 else 31
            start_bit()

        def dummy_f():
            n["phase"] = 2
            n["bc"] = dummy - 1
            start_bit()

        def field_end():
            ph = self.phase
            if ph == 0:
                if has_addr:
                    addr_f()
                elif has_dummy:
                    dummy_f()
                elif remain:
                    data_f()
                else:
                    hold()
            elif ph == 1:
                if has_dummy:
                    dummy_f()
                elif remain:
                    data_f()
                else:
                    hold()
            elif ph == 2:
                if remain:
                    data_f()
                else:
                    hold()
            else:
                if wdir:
                    n["remain"] = remain - 1
                    if remain == 1:
                        hold()
                    else:
                        fetch()
                else:
                    store()

        pt = self.ptimer
        if state == 0:
            if seq in (1, 2, 4) and not abortp and self.desel == 0:
                ok = True
                if seq == 2 and cdir == 1 and self.cmd_len != 0:
                    ok = txl >= txstart
                if ok:
                    n["cs"] = 0
                    n["state"] = 1
                    n["pt"] = c_setup
                    n["phase"] = 0
                    n["bc"] = 7
                    if seq == 1:
                        n["remain"] = 0
                        n["fop"] = self.wrenop
                    elif seq == 2:
                        n["remain"] = self.cmd_len
                        n["fop"] = cmd & 0xFF
                    else:
                        n["remain"] = 1
                        n["fop"] = self.pollcfg & 0xFF
                    n["ftype"] = seq
        elif state == 1:
            if abortp:
                hold()
            elif pt == 0:
                start_bit()
            else:
                n["pt"] = pt - 1
        elif state == 2:
            if pt == 0:
                n["state"] = 3
                n["pt"] = div
            else:
                n["pt"] = pt - 1
        elif state == 3:
            if pt:
                n["pt"] = pt - 1
            elif abortp:
                hold()
            elif self.bitcnt:
                n["bc"] = self.bitcnt - 1
                start_bit()
            else:
                field_end()
        elif state == 4:
            if abortp:
                hold()
            else:
                fetch()
        elif state == 5:
            if abortp:
                hold()
            else:
                store()
        elif state == 6:
            if pt == 0:
                n["cs"] = 1
                n["state"] = 0
                ev["fend"] = True
            else:
                n["pt"] = pt - 1

        fend = ev["fend"]
        n_desel = c_desel if fend else (self.desel - 1 if self.desel else 0)

        # sequencer
        n_seq = seq
        end = 0
        start_poll = False
        evaluate = False
        to_pwait = False
        err_set = 0
        cmdw = W(4)
        accepted = cmdw and en == 1 and seq == 0
        if cmdw and not accepted:
            if seq != 0:
                err_set |= 1
            if en == 0:
                err_set |= 2
        if seq == 0:
            if accepted:
                n_seq = 1 if ((pwdata >> 16) & 1) else 2
        elif seq in (1, 2, 4):
            if fend:
                if abortp:
                    end = 8
                elif seq == 1:
                    n_seq = 2
                elif seq == 2:
                    if cpoll:
                        start_poll = True
                        n_seq = 3
                    else:
                        end = 1
                else:
                    evaluate = True
                    rb = self.rxsr
                    bit = (self.pollcfg >> 8) & 7
                    if not ((rb >> bit) & 1):
                        end = 1
                    elif texp:
                        end = 4
                    else:
                        n_seq = 3
                        to_pwait = True
            elif abortp and state == 0:
                end = 8
        elif seq == 3:
            if abortp:
                end = 8
            elif texp:
                end = 4
            elif self.intcnt == 0:
                n_seq = 4
        if end:
            n_seq = 0

        # poll time base / counters
        prescv = self.polltime & 0xFF
        tosel = (self.polltime >> 8) & 1
        tmo = (self.polltime >> 16) & 0xFFFF
        n_presc = prescv if (en == 0 or self.presc == 0) else self.presc - 1
        n_int = self.intcnt
        if start_poll or to_pwait:
            n_int = (self.pollcfg >> 16) & 0xFF
        elif tick and seq == 3 and n_int:
            n_int -= 1
        n_to = self.tocnt
        n_armed = self.armed
        if start_poll:
            n_to = tmo
            n_armed = 1 if tmo else 0
        elif tosel == 0:
            if tick and seq in (3, 4) and n_to:
                n_to -= 1
        else:
            if evaluate and n_to:
                n_to -= 1
        n_pstat = self.pstatus
        n_cnt = self.pcount
        if evaluate:
            n_pstat = self.rxsr
            n_cnt = n_cnt + 1 if n_cnt < 255 else 255
        if accepted:
            n_cnt = 0

        # abort pending
        txst = ev["txstall"]
        rxst = ev["rxstall"]
        if end:
            n_ab = 0
        elif W(0) and ((pwdata >> 8) & 1) and seq != 0:
            n_ab = 1
        elif self.nostall and (txst or rxst):
            n_ab = 1
        else:
            n_ab = abortp

        # errors
        if W(8) and txl == 8:
            err_set |= 4
        rxread = rdx and idx == 9
        if rxread and rxl == 0:
            err_set |= 8
        if self.nostall and txst:
            err_set |= 16
        if self.nostall and rxst:
            err_set |= 32
        clr = (pwdata & 0x3F) if W(11) else 0
        n_err = (self.err & ~clr & 0x3F) | err_set

        # fifos
        ntx = list(self.tx)
        if ev["pop"]:
            ntx.pop(0)
        if W(8) and txl < 8:
            ntx.append(pwdata & 0xFF)
        if W(0) and ((pwdata >> 9) & 1):
            ntx = []
        nrx = list(self.rx)
        if rxread and rxl > 0:
            nrx.pop(0)
        if ev["push"] is not None:
            nrx.append(ev["push"])
        if W(0) and ((pwdata >> 10) & 1):
            nrx = []

        # interrupts
        n_irq = 1 if (self.ris_val() & self.ie) else 0
        rclr = (pwdata & 0xD) if W(17) else 0
        n_ris = (self.ris & ~rclr & 0xD) | self.pend
        n_pend = end

        # receive path
        rise = 1 if (state == 2 and n["state"] == 3) else 0
        hist = [rise] + self.rise[:3]
        n_rxsr = self.rxsr
        if hist[sdly]:
            n_rxsr = ((self.rxsr << 1) | self.s2) & 0xFF
        n_s2 = self.s1
        n_s1 = miso & 1
        n_act = self.cpol if self.cs_n else self.actpol

        # register writes
        if accepted:
            self.cmd = pwdata & 0x1FFFF
            self.cmd_addr = self.addr
            self.cmd_len = self.lenr
        if W(0):
            self.en = pwdata & 1
            self.cpol = (pwdata >> 1) & 1
            self.nostall = (pwdata >> 2) & 1
        if W(2):
            self.clkdiv = pwdata & 0x3FF
        if W(3):
            self.cstime = pwdata & 0x00FF0F0F
        if W(5):
            self.addr = pwdata & 0xFFFFFFFF
        if W(6):
            self.lenr = pwdata & 0xFFFF
        if W(10):
            self.fifoctl = pwdata & 0x000F0F0F
        if W(12):
            self.pollcfg = pwdata & 0x00FF07FF
        if W(13):
            self.polltime = pwdata & 0xFFFF01FF
        if W(15):
            self.wrenop = pwdata & 0xFF
        if W(16):
            self.ie = pwdata & 0x3F

        # commit
        self.state = n["state"]
        self.ptimer = n["pt"]
        self.bitcnt = n["bc"]
        self.phase = n["phase"]
        self.remain = n["remain"]
        self.cs_n = n["cs"]
        self.ftype = n["ftype"]
        self.fop = n["fop"]
        self.txbyte = n["txbyte"]
        self.desel = n_desel
        self.seq = n_seq
        self.abortp = n_ab
        self.presc = n_presc
        self.intcnt = n_int
        self.tocnt = n_to
        self.armed = n_armed
        self.pstatus = n_pstat
        self.pcount = n_cnt
        self.err = n_err
        self.tx = ntx
        self.rx = nrx
        self.irq = n_irq
        self.ris = n_ris
        self.pend = n_pend
        self.rise = hist
        self.rxsr = n_rxsr
        self.s2 = n_s2
        self.s1 = n_s1
        self.actpol = n_act


class H:
    def __init__(self, dut, rng):
        self.dut = dut
        self.m = Model()
        self.rng = rng
        self.miso_fn = None
        self.cyc = 0
        self.addr = STATUS
        self.noise = True
        self.last = 0

    def mangle(self, a):
        r = self.rng
        return (a & 0xFFC) | (r.getrandbits(20) << 12) | r.randrange(4)

    def obs_addr(self):
        r = self.rng
        x = r.random()
        if x < 0.35:
            idx = 1
        elif x < 0.92:
            idx = r.randrange(19)
        else:
            idx = r.randrange(19, 1024)
        return self.mangle(idx * 4)

    def check(self, addr):
        d = self.dut
        m = self.m
        idx = (addr >> 2) & 0x3FF
        exp = m.read(idx)
        got = int(d.PRDATA.value)
        self.last = got
        assert got == exp, (
            "cycle " + str(self.cyc) + ": PRDATA at offset " + hex(idx * 4) + " got " + hex(got)
            + " expected " + hex(exp) + " (model STATUS " + hex(m.status()) + ")"
        )
        checks = (
            ("cs_n_o", d.cs_n_o, m.cs_n),
            ("sck_o", d.sck_o, m.sck()),
            ("mosi_o", d.mosi_o, m.mosi()),
            ("IRQ", d.IRQ, m.irq),
            ("PREADY", d.PREADY, 1),
        )
        for name, sig, e in checks:
            v = int(sig.value)
            assert v == e, (
                "cycle " + str(self.cyc) + ": " + name + " got " + str(v) + " expected " + str(e)
                + " (model STATUS " + hex(m.status()) + ")"
            )

    async def cycle(self, psel=0, pen=0, pwr=0, addr=None, wdata=None):
        d = self.dut
        r = self.rng
        if addr is None:
            addr = self.obs_addr()
        else:
            addr = self.mangle(addr)
        if wdata is None:
            wdata = r.getrandbits(32)
        if psel == 0 and self.noise:
            pen = r.randrange(2)
            pwr = r.randrange(2)
        if self.miso_fn is None:
            miso = r.randrange(2)
        else:
            miso = self.miso_fn(self) & 1
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = wdata
        d.miso_i.value = miso
        self.addr = addr
        await ReadOnly()
        self.check(addr)
        await RisingEdge(d.PCLK)
        self.m.step(psel, pen, pwr, addr, wdata, miso)
        await FallingEdge(d.PCLK)
        self.cyc += 1

    async def wr(self, addr, data):
        await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def rd(self, addr):
        await self.cycle(1, 0, 0, addr)
        await self.cycle(1, 1, 0, addr)
        return self.last

    async def acc(self, addr, data=None, write=True):
        await self.cycle(1, 1, 1 if write else 0, addr, data)

    async def idle(self, k):
        for _ in range(k):
            await self.cycle()


async def setup(dut, seed):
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
    return H(dut, random.Random(seed))


async def service(h, maxc, tx=None, txp=0.6, rxp=0.6, rxread=True):
    r = h.rng
    tx = list(tx or [])
    k = 0
    while h.m.seq != 0:
        assert k < maxc, "operation did not finish (model STATUS " + hex(h.m.status()) + ")"
        m = h.m
        if tx and len(m.tx) < 8 and r.random() < txp:
            await h.wr(TXDATA, tx.pop(0))
            k += 2
        elif rxread and m.rx and r.random() < rxp:
            await h.rd(RXDATA)
            k += 2
        else:
            await h.cycle()
            k += 1
    return tx


async def drain(h):
    k = 0
    while h.m.rx and k < 20:
        await h.rd(RXDATA)
        k += 1


async def run_acc_until_idle(h, fn, maxc, extra=4):
    k = 0
    while h.m.seq != 0:
        assert k < maxc, "operation did not finish"
        await fn()
        k += 1
    for _ in range(extra):
        await fn()


ALL_OFFS = [i * 4 for i in range(19)]


@cocotb.test()
async def test_registers(dut):
    h = await setup(dut, 11)
    r = h.rng
    await h.idle(5)
    for off in ALL_OFFS + [0x4C, 0x50, 0x80, 0x100, 0x7FC, 0xFFC]:
        await h.rd(off)
    for rep in range(3):
        for off in [CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN, TXDATA, RXDATA, FIFOCTL, ERRSTAT,
                    POLLCFG, POLLTIME, POLLSTAT, WRENOP, IE, RIS, MIS, STATUS, 0x4C, 0xFFC]:
            await h.wr(off, r.getrandbits(32))
            await h.rd(off)
        for off in ALL_OFFS:
            await h.rd(off)
    for _ in range(10):
        await h.wr(TXDATA, r.getrandbits(32))
    await h.rd(RXDATA)
    await h.rd(RXDATA)
    await h.wr(ERRSTAT, 0)
    await h.wr(ERRSTAT, 0x4)
    await h.wr(ERRSTAT, 0x3F)
    await h.wr(IE, 0x3F)
    for _ in range(12):
        v = r.getrandbits(32)
        await h.wr(CTRL, v)
        await h.rd(CTRL)
        await h.rd(STATUS)
        await h.wr(TXDATA, r.getrandbits(8))
        await h.idle(r.randrange(1, 6))
    await h.wr(CTRL, 0x200)
    for off in ALL_OFFS:
        await h.rd(off)
    await h.idle(20)


@cocotb.test()
async def test_read_commands(dut):
    h = await setup(dut, 22)
    r = h.rng
    await h.wr(IE, 0x3F)
    for it in range(12):
        cpol = r.randrange(2)
        await h.wr(CTRL, 1 | (cpol << 1))
        await h.wr(CLKDIV, r.randrange(0, 3) | (r.randrange(4) << 8))
        await h.wr(CSTIME, r.randrange(4) | (r.randrange(4) << 8) | (r.randrange(6) << 16))
        await h.wr(FIFOCTL, r.randrange(16) | (r.randrange(16) << 8) | (r.randrange(16) << 16))
        await h.wr(ADDR, r.getrandbits(32))
        L = r.choice([0, 1, 2, 5, 9, 12])
        await h.wr(LEN, L)
        cmd = mkcmd(r.getrandbits(8), r.randrange(4), r.choice([0, 0, 1, 3, 15]), 0, 0,
                    1 if r.random() < 0.3 else 0)
        await h.wr(CMD, cmd)
        await h.wr(ADDR, r.getrandbits(32))
        await h.wr(LEN, r.getrandbits(16))
        await service(h, 6000, rxp=r.choice([0.1, 0.5, 0.9]))
        await h.idle(4)
        await drain(h)
        await h.rd(CMD)
        await h.wr(RIS, 0xF)
        await h.idle(2)


@cocotb.test()
async def test_write_commands(dut):
    h = await setup(dut, 33)
    r = h.rng
    await h.wr(IE, r.getrandbits(6))
    for it in range(12):
        await h.wr(CTRL, 1 | (r.randrange(2) << 1))
        await h.wr(CLKDIV, r.randrange(0, 3) | (r.randrange(4) << 8))
        await h.wr(CSTIME, r.randrange(4) | (r.randrange(4) << 8) | (r.randrange(6) << 16))
        L = r.choice([0, 1, 3, 8, 11])
        pre = r.randrange(0, min(L, 8) + 1)
        if L:
            txstart = r.randrange(0, min(L, 8) + 1)
        else:
            txstart = r.randrange(16)
        await h.wr(FIFOCTL, r.randrange(16) | (r.randrange(16) << 8) | (txstart << 16))
        data = [r.getrandbits(8) for _ in range(L)]
        for b in data[:pre]:
            await h.wr(TXDATA, b)
        await h.wr(ADDR, r.getrandbits(32))
        await h.wr(LEN, L)
        cmd = mkcmd(r.getrandbits(8), r.randrange(4), r.choice([0, 0, 2, 7]), 1, 0,
                    1 if r.random() < 0.3 else 0)
        await h.wr(CMD, cmd)
        await service(h, 9000, data[pre:], txp=r.choice([0.05, 0.3, 0.9]))
        await h.idle(4)
        await h.rd(REMAIN)
        await h.wr(RIS, 0xF)
        await h.wr(CTRL, 1 | 0x600)
        await h.idle(2)


@cocotb.test()
async def test_nostall(dut):
    h = await setup(dut, 44)
    r = h.rng
    await h.wr(IE, 0x3F)
    await h.wr(CLKDIV, 0)
    await h.wr(CSTIME, 0x00010101)
    # TX underrun
    await h.wr(CTRL, 1 | 4)
    await h.wr(FIFOCTL, 0)
    await h.wr(LEN, 3)
    await h.wr(TXDATA, 0x5A)
    await h.wr(ADDR, 0x123456)
    await h.wr(CMD, mkcmd(0x02, 1, 0, 1))
    await service(h, 3000)
    await h.idle(5)
    await h.rd(ERRSTAT)
    await h.wr(ERRSTAT, 0x3F)
    await h.wr(RIS, 0xF)
    # RX overrun
    await h.wr(LEN, 12)
    await h.wr(CMD, mkcmd(0x03, 0, 0, 0))
    await service(h, 3000, rxread=False)
    await h.idle(5)
    await drain(h)
    await h.wr(ERRSTAT, 0x10)
    await h.wr(ERRSTAT, 0x20)
    # NOSTALL=0: RX wait, then flush, then read
    await h.wr(CTRL, 1)
    await h.wr(LEN, 12)
    await h.wr(CMD, mkcmd(0x0B, 0, 2, 0))
    await h.idle(300)
    await h.wr(CTRL, 1 | 0x400)
    await service(h, 3000)
    await h.idle(4)
    await drain(h)
    # NOSTALL with continuous ERRSTAT clears during underrun
    await h.wr(CTRL, 1 | 4)
    await h.wr(LEN, 2)
    await h.wr(CMD, mkcmd(0x02, 0, 0, 1))
    await run_acc_until_idle(h, lambda: h.acc(ERRSTAT, 0x3F), 2000)
    await h.idle(3)
    # NOSTALL with continuous ERRSTAT clears during overrun
    await h.wr(LEN, 10)
    await h.wr(CMD, mkcmd(0x03, 0, 0, 0))
    await run_acc_until_idle(h, lambda: h.acc(ERRSTAT, 0x3F), 3000)
    await h.idle(3)
    await drain(h)
    # partial underrun with prefill
    await h.wr(LEN, 4)
    await h.wr(TXDATA, 0xC3)
    await h.wr(TXDATA, 0x3C)
    await h.wr(CMD, mkcmd(0x02, 2, 1, 1, 0, 1))
    await service(h, 3000)
    await h.idle(5)
    await h.rd(REMAIN)


@cocotb.test()
async def test_poll(dut):
    h = await setup(dut, 55)
    r = h.rng
    await h.wr(CTRL, 1)
    await h.wr(IE, 0x2D)
    await h.wr(CLKDIV, 1)
    await h.wr(CSTIME, 0x00020101)
    await h.wr(LEN, 0)
    cases = [
        # pollcfg, polltime, miso mode, cmd extra (wren)
        (0x77 | (3 << 8) | (2 << 16), 1, "count3", 1),
        (0x05 | (7 << 8) | (1 << 16), 2 | (20 << 16), "one", 0),
        (0x05 | (5 << 8) | (0 << 16), 0 | (1 << 8) | (3 << 16), "one", 1),
        (0x35 | (1 << 8) | (10 << 16), 3 | (1 << 16), "one", 0),
        (0x05 | (2 << 8) | (1 << 16), 1 | (1 << 8) | (40 << 16), "rand", 0),
        (0x70 | (6 << 8) | (3 << 16), 0, "zero", 1),
        (0x05 | (4 << 8) | (2 << 16), 0 | (6 << 16), "one", 0),
    ]
    for pcfg, ptime, mode, wren in cases:
        await h.wr(POLLCFG, pcfg)
        await h.wr(POLLTIME, ptime)
        if mode == "count3":
            h.miso_fn = lambda hh: 1 if hh.m.pcount < 3 else 0
        elif mode == "one":
            h.miso_fn = lambda hh: 1
        elif mode == "zero":
            h.miso_fn = lambda hh: 0
        else:
            h.miso_fn = None
        await h.wr(CMD, mkcmd(r.getrandbits(8), r.randrange(4), 0, 0, 1, wren))
        await service(h, 8000)
        await h.idle(4)
        await h.rd(POLLSTAT)
        await h.rd(STATUS)
        await h.wr(RIS, 0xF)
        h.miso_fn = None
    # poll after a write command with data
    await h.wr(POLLCFG, 0x05 | (0 << 8) | (1 << 16))
    await h.wr(POLLTIME, 1 | (8 << 16))
    await h.wr(LEN, 2)
    await h.wr(TXDATA, 0xA5)
    await h.wr(TXDATA, 0x5A)
    h.miso_fn = lambda hh: 1 if hh.m.pcount < 2 else 0
    await h.wr(CMD, mkcmd(0x02, 1, 0, 1, 1, 1))
    await service(h, 8000)
    h.miso_fn = None
    await h.idle(6)


@cocotb.test()
async def test_poll_count_saturation(dut):
    h = await setup(dut, 66)
    await h.wr(CTRL, 1)
    await h.wr(IE, 0x08)
    await h.wr(CLKDIV, 0)
    await h.wr(CSTIME, 0)
    await h.wr(POLLCFG, 0x05)
    await h.wr(POLLTIME, 0)
    await h.wr(LEN, 0)
    h.miso_fn = lambda hh: 1
    await h.wr(CMD, mkcmd(0x9F, 0, 0, 0, 1))
    k = 0
    while h.m.pcount < 255:
        assert k < 14000, "poll count did not reach 255"
        await h.cycle()
        k += 1
    await h.idle(110)
    await h.wr(CTRL, 1 | 0x100)
    await service(h, 500)
    await h.idle(4)
    await h.rd(POLLSTAT)
    # a new command resets COUNT
    h.miso_fn = lambda hh: 0
    await h.wr(CMD, mkcmd(0x9F, 0, 0, 0, 1))
    await service(h, 1000)
    await h.idle(4)


@cocotb.test()
async def test_abort(dut):
    h = await setup(dut, 77)
    r = h.rng
    await h.wr(IE, 0x0F)
    for it in range(25):
        cpol = r.randrange(2)
        await h.wr(CTRL, 1 | (cpol << 1))
        await h.wr(CLKDIV, r.randrange(0, 3) | (r.randrange(4) << 8))
        await h.wr(CSTIME, r.randrange(4) | (r.randrange(4) << 8) | (r.randrange(5) << 16))
        kind = r.randrange(4)
        L = r.randrange(0, 7)
        await h.wr(LEN, L)
        await h.wr(ADDR, r.getrandbits(32))
        h.miso_fn = None
        if kind == 0:
            cmd = mkcmd(r.getrandbits(8), r.randrange(4), r.randrange(4), 0, 0, r.randrange(2))
        elif kind == 1:
            pre = r.randrange(0, min(L, 8) + 1)
            for _ in range(pre):
                await h.wr(TXDATA, r.getrandbits(8))
            await h.wr(FIFOCTL, r.randrange(16) << 16)
            cmd = mkcmd(r.getrandbits(8), r.randrange(4), r.randrange(3), 1, 0, r.randrange(2))
        elif kind == 2:
            await h.wr(POLLCFG, r.getrandbits(11) | (r.randrange(4) << 16))
            await h.wr(POLLTIME, r.randrange(3))
            h.miso_fn = lambda hh: 1
            cmd = mkcmd(r.getrandbits(8), 0, 0, 0, 1, r.randrange(2))
        else:
            cmd = mkcmd(r.getrandbits(8), 0, 0, 0, 0, 1)
        await h.wr(CMD, cmd)
        await h.idle(r.randrange(0, 250))
        await h.wr(CTRL, 1 | (cpol << 1) | 0x100)
        await service(h, 3000, rxread=True)
        await h.idle(3)
        await drain(h)
        await h.wr(CTRL, 1 | 0x200)
        await h.wr(RIS, 0xF)
    h.miso_fn = None
    await h.idle(5)


@cocotb.test()
async def test_collisions(dut):
    h = await setup(dut, 88)
    r = h.rng
    await h.wr(CTRL, 1)
    await h.wr(IE, 0x3F)
    await h.wr(CLKDIV, 0)
    await h.wr(CSTIME, 0x00010000)
    # 1. continuous RIS clear around DONE
    await h.wr(LEN, 0)
    await h.wr(CMD, mkcmd(0x66))
    await run_acc_until_idle(h, lambda: h.acc(RIS, 0xD), 1000, extra=4)
    await h.idle(3)
    # 2. continuous RXDATA reads during a read op
    await h.wr(FIFOCTL, (2 << 8) | 3)
    await h.wr(LEN, 6)
    await h.wr(CMD, mkcmd(0x03, 1, 0, 0))
    await run_acc_until_idle(h, lambda: h.acc(RXDATA, write=False), 3000, extra=4)
    await h.wr(ERRSTAT, 0x3F)
    # 3. continuous TXDATA writes during a write op
    await h.wr(LEN, 10)
    await h.wr(CMD, mkcmd(0x02, 1, 0, 1))
    await run_acc_until_idle(h, lambda: h.acc(TXDATA, r.getrandbits(32)), 3000, extra=4)
    await h.wr(CTRL, 1 | 0x200)
    await h.wr(ERRSTAT, 0x3F)
    # 4. continuous CMD writes
    await h.wr(LEN, 0)
    for _ in range(150):
        await h.acc(CMD, mkcmd(r.getrandbits(8), 0, r.randrange(2), 0, 0, r.randrange(2)))
    await service(h, 2000)
    await h.wr(ERRSTAT, 0x3F)
    # 5. continuous CTRL abort writes
    await h.wr(LEN, 4)
    await h.wr(CMD, mkcmd(0x0B, 2, 3, 0))
    await h.idle(30)
    for _ in range(60):
        await h.acc(CTRL, 1 | 0x100)
    await service(h, 2000)
    await drain(h)
    # 6. alternating TX push / flush while waiting for TX data
    await h.wr(LEN, 4)
    await h.wr(FIFOCTL, 0)
    await h.wr(CTRL, 1 | 0x200)
    await h.wr(CMD, mkcmd(0x02, 0, 0, 1))
    k = 0
    while h.m.state != 4 and k < 200:
        await h.cycle()
        k += 1
    for _ in range(40):
        await h.acc(TXDATA, r.getrandbits(8))
        await h.acc(CTRL, 1 | 0x200)
    await service(h, 3000, [r.getrandbits(8) for _ in range(8)])
    await h.wr(CTRL, 1 | 0x200)
    # 7. continuous RX flush during a read op
    await h.wr(LEN, 5)
    await h.wr(CMD, mkcmd(0x03, 0, 1, 0))
    await run_acc_until_idle(h, lambda: h.acc(CTRL, 1 | 0x400), 2000, extra=2)
    # 8. abort right after accepted command (before frame starts)
    await h.wr(CSTIME, 0x00080000)
    await h.wr(LEN, 0)
    await h.wr(CMD, mkcmd(0x01))
    await h.idle(20)
    await h.wr(CMD, mkcmd(0x01, 0, 0, 0, 0, 1))
    await h.acc(CTRL, 1 | 0x100)
    await service(h, 1000)
    await h.idle(15)


@cocotb.test()
async def test_slow_clock(dut):
    h = await setup(dut, 99)
    await h.wr(IE, 0x01)
    await h.wr(CTRL, 1)
    await h.wr(CLKDIV, 0x81 | (2 << 8))
    await h.wr(CSTIME, 0x0F | (0x0F << 8) | (0xFF << 16))
    await h.wr(WRENOP, 0xA5)
    await h.wr(LEN, 0)
    await h.wr(CMD, mkcmd(0x3C, 0, 0, 0, 0, 1))
    await h.idle(400)
    await h.wr(WRENOP, 0x5A)
    await h.wr(CTRL, 1 | 2)
    await h.wr(CLKDIV, 0x40 | (1 << 8))
    await h.idle(300)
    await h.wr(CSTIME, 0x0F | (0x3 << 8) | (0xC8 << 16))
    await service(h, 12000)
    await h.idle(10)
    # mode 3 frame with large setup / hold
    await h.wr(CLKDIV, 2)
    await h.wr(CSTIME, 0x0F | (0x0E << 8) | (0x10 << 16))
    await h.wr(LEN, 2)
    await h.wr(CMD, mkcmd(0xEB, 2, 4, 0))
    await service(h, 4000)
    await h.idle(30)
    await drain(h)


@cocotb.test()
async def test_async_reset(dut):
    h = await setup(dut, 123)
    r = h.rng
    await h.wr(IE, 0x3F)
    await h.wr(CTRL, 1 | 2)
    await h.wr(CLKDIV, 1)
    await h.wr(LEN, 6)
    await h.wr(ADDR, 0xDEADBEEF)
    await h.wr(TXDATA, 0x11)
    await h.wr(CMD, mkcmd(0x0B, 2, 0, 0))
    await h.idle(120)
    await Timer(3, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    await ReadOnly()
    h.m.reset()
    h.check(h.addr)
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    h.check(h.addr)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await h.idle(10)
    for off in ALL_OFFS:
        await h.rd(off)
    await h.wr(CTRL, 1)
    await h.wr(LEN, 3)
    await h.wr(CMD, mkcmd(0x03, 1, 0, 0))
    await service(h, 3000)
    await h.idle(5)
    await drain(h)


@cocotb.test()
async def test_random_stress(dut):
    h = await setup(dut, 777)
    r = h.rng
    await h.wr(CTRL, 1)
    await h.wr(IE, r.getrandbits(6))
    c0 = h.cyc
    while h.cyc - c0 < 6000:
        a = r.random()
        if a < 0.08:
            await h.wr(CMD, r.getrandbits(17))
        elif a < 0.13:
            v = (1 if r.random() < 0.85 else 0) | (r.randrange(2) << 1)
            if r.random() < 0.2:
                v |= 4
            if r.random() < 0.06:
                v |= 0x100
            if r.random() < 0.05:
                v |= 0x200
            if r.random() < 0.05:
                v |= 0x400
            await h.wr(CTRL, v | (r.getrandbits(16) << 16 & 0xFFFF0000) | (r.getrandbits(5) << 3))
        elif a < 0.18:
            await h.wr(CLKDIV, r.randrange(3) | (r.randrange(4) << 8))
        elif a < 0.22:
            await h.wr(CSTIME, r.randrange(3) | (r.randrange(3) << 8) | (r.randrange(5) << 16))
        elif a < 0.27:
            await h.wr(LEN, r.randrange(6))
        elif a < 0.30:
            await h.wr(ADDR, r.getrandbits(32))
        elif a < 0.33:
            await h.wr(FIFOCTL, r.getrandbits(20))
        elif a < 0.36:
            await h.wr(POLLCFG, r.getrandbits(11) | (r.randrange(4) << 16))
        elif a < 0.39:
            await h.wr(POLLTIME, r.randrange(4) | (r.randrange(2) << 8) | (r.randrange(6) << 16))
        elif a < 0.41:
            await h.wr(WRENOP, r.getrandbits(8))
        elif a < 0.43:
            await h.wr(IE, r.getrandbits(6))
        elif a < 0.46:
            await h.wr(ERRSTAT, r.getrandbits(6))
        elif a < 0.49:
            await h.wr(RIS, r.getrandbits(6))
        elif a < 0.60:
            await h.wr(TXDATA, r.getrandbits(8))
        elif a < 0.72:
            await h.rd(RXDATA)
        elif a < 0.76:
            await h.rd(r.randrange(19) * 4)
        elif a < 0.80:
            for _ in range(r.randrange(2, 7)):
                b = r.randrange(5)
                if b == 0:
                    await h.acc(RXDATA, write=False)
                elif b == 1:
                    await h.acc(TXDATA, r.getrandbits(8))
                elif b == 2:
                    await h.acc(ERRSTAT, r.getrandbits(6))
                elif b == 3:
                    await h.acc(RIS, r.getrandbits(6))
                else:
                    await h.acc(STATUS, write=False)
        else:
            await h.idle(r.randrange(1, 30))
    await h.wr(CTRL, 1 | 0x100)
    await service(h, 5000)
    await h.idle(5)
