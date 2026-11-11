import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

A_CTRL = 0x00
A_STATUS = 0x04
A_CLKDIV = 0x08
A_CSTIME = 0x0C
A_CMD = 0x10
A_ADDR = 0x14
A_LEN = 0x18
A_REMAIN = 0x1C
A_TXDATA = 0x20
A_RXDATA = 0x24
A_FIFOCTL = 0x28
A_ERRSTAT = 0x2C
A_POLLCFG = 0x30
A_POLLTIME = 0x34
A_POLLSTAT = 0x38
A_WRENOP = 0x3C
A_IE = 0x40
A_RIS = 0x44
A_MIS = 0x48

RW_MASK = {
    A_CLKDIV: 0x3FF,
    A_CSTIME: 0xFF0F0F,
    A_ADDR: 0xFFFFFFFF,
    A_LEN: 0xFFFF,
    A_FIFOCTL: 0x0F0F0F,
    A_POLLCFG: 0xFF07FF,
    A_POLLTIME: 0xFFFF01FF,
    A_WRENOP: 0xFF,
    A_IE: 0x3F,
}
RW_RESET = {
    A_CLKDIV: 0x3,
    A_CSTIME: 0x030101,
    A_ADDR: 0,
    A_LEN: 0,
    A_FIFOCTL: 0,
    A_POLLCFG: 0x100005,
    A_POLLTIME: 0xF,
    A_WRENOP: 0x6,
    A_IE: 0,
}

OBS = [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28, 0x2C,
       0x30, 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48, 0x4C, 0x50, 0x80, 0x100, 0x400,
       0x800, 0xFFC]


def mkcmd(op, al=0, dm=0, dirw=0, poll=0, wren=0):
    return (op & 0xFF) | (al << 8) | (dm << 10) | (dirw << 14) | (poll << 15) | (wren << 16)


class Model:
    def __init__(self):
        self.reset()

    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.rw = dict(RW_RESET)
        self.cmd = 0
        self.cmd_addr = 0
        self.cmd_len = 0
        self.err = 0
        self.ris_st = 0
        self.pend = 0
        self.irq = 0
        self.seq = 0
        self.abortp = 0
        self.state = 0
        self.timer = 0
        self.bitcnt = 0
        self.phase = 0
        self.remain = 0
        self.desel = 0
        self.cs_n = 1
        self.pol = 0
        self.opcode = 0
        self.txbyte = 0
        self.ftype = 0
        self.rxsh = 0
        self.s1 = 0
        self.s2 = 0
        self.lh = [False, False, False]
        self.tx = []
        self.rx = []
        self.presc = 0
        self.interval = 0
        self.tocnt = 0
        self.armed = 0
        self.pstatus = 0
        self.pcount = 0

    def texp(self):
        return 1 if (self.armed and self.tocnt == 0) else 0

    def ris(self):
        fc = self.rw[A_FIFOCTL]
        v = self.ris_st
        if self.err:
            v |= 2
        if len(self.tx) <= (fc & 0xF):
            v |= 0x10
        if len(self.rx) > ((fc >> 8) & 0xF):
            v |= 0x20
        return v

    def mis(self):
        return self.ris() & self.rw[A_IE]

    def sck(self):
        if self.state == 3:
            return 1
        if self.state == 2:
            return 0
        return self.pol

    def mosi(self):
        if self.state not in (2, 3):
            return 0
        if self.phase == 0:
            return (self.opcode >> self.bitcnt) & 1
        if self.phase == 1:
            return (self.cmd_addr >> self.bitcnt) & 1
        if self.phase == 3 and self.ftype == 2 and ((self.cmd >> 14) & 1):
            return (self.txbyte >> self.bitcnt) & 1
        return 0

    def status(self):
        tl = len(self.tx)
        rl = len(self.rx)
        v = 1 if self.seq else 0
        v |= (1 - self.cs_n) << 1
        v |= (1 if self.desel else 0) << 2
        v |= self.abortp << 3
        v |= self.seq << 4
        v |= self.texp() << 7
        v |= self.state << 8
        v |= self.phase << 12
        v |= tl << 16
        v |= rl << 20
        v |= (1 if tl == 0 else 0) << 24
        v |= (1 if tl == 8 else 0) << 25
        v |= (1 if rl == 0 else 0) << 26
        v |= (1 if rl == 8 else 0) << 27
        return v

    def read(self, paddr):
        off = paddr & 0xFFC
        if off == A_CTRL:
            return self.en | (self.cpol << 1) | (self.nostall << 2)
        if off == A_STATUS:
            return self.status()
        if off in RW_MASK:
            return self.rw[off]
        if off == A_CMD:
            return self.cmd
        if off == A_REMAIN:
            return self.remain
        if off == A_TXDATA:
            return 0
        if off == A_RXDATA:
            return self.rx[0] if self.rx else 0
        if off == A_ERRSTAT:
            return self.err
        if off == A_POLLSTAT:
            return self.pstatus | (self.pcount << 8) | (self.tocnt << 16)
        if off == A_RIS:
            return self.ris()
        if off == A_MIS:
            return self.mis()
        return 0

    def step(self, psel, pen, pwr, paddr, pwdata, miso):
        off = paddr & 0xFFC
        wr = bool(psel) and bool(pen) and bool(pwr)
        rd = bool(psel) and bool(pen) and not pwr
        wo = off if wr else -1
        rw = self.rw
        txlvl = len(self.tx)
        rxlvl = len(self.rx)
        div = rw[A_CLKDIV] & 0xFF
        sdly = (rw[A_CLKDIV] >> 8) & 3
        cst = rw[A_CSTIME]
        setup = cst & 0xF
        hold = (cst >> 8) & 0xF
        deselv = (cst >> 16) & 0xFF
        txstart = (rw[A_FIFOCTL] >> 16) & 0xF
        pc = rw[A_POLLCFG]
        pt = rw[A_POLLTIME]
        texp = self.texp()
        busy = self.seq != 0
        tick = bool(self.en) and self.presc == 0
        new_irq = 1 if self.mis() else 0
        cmd = self.cmd
        st = self.state
        ftype = self.ftype
        dirw = (ftype == 2) and ((cmd >> 14) & 1) == 1
        al = (cmd >> 8) & 3
        has_addr = (ftype == 2) and al in (1, 2)
        dummy = ((cmd >> 10) & 0xF) if ftype == 2 else 0

        n = {'state': st, 'timer': self.timer, 'bitcnt': self.bitcnt, 'phase': self.phase,
             'remain': self.remain, 'txbyte': self.txbyte, 'cs_n': self.cs_n,
             'opcode': self.opcode, 'ftype': self.ftype}
        ev = {'pop': False, 'push': None, 'txst': False, 'rxst': False, 'fe': False}

        def start_bit():
            n['state'] = 2
            n['timer'] = div

        def enter_hold():
            n['state'] = 6
            n['timer'] = hold

        def fetch():
            if txlvl > 0:
                ev['pop'] = True
                n['txbyte'] = self.tx[0]
                n['bitcnt'] = 7
                start_bit()
            else:
                n['state'] = 4
                ev['txst'] = True

        def store():
            if ftype == 4:
                n['remain'] = (self.remain - 1) & 0xFFFF
                enter_hold()
            elif rxlvl < 8:
                ev['push'] = self.rxsh
                n['remain'] = (self.remain - 1) & 0xFFFF
                if self.remain == 1:
                    enter_hold()
                else:
                    n['bitcnt'] = 7
                    start_bit()
            else:
                n['state'] = 5
                ev['rxst'] = True

        def data_follows():
            n['phase'] = 3
            if dirw:
                fetch()
            else:
                n['bitcnt'] = 7
                start_bit()

        def after_addr():
            if dummy:
                n['phase'] = 2
                n['bitcnt'] = dummy - 1
                start_bit()
            elif self.remain:
                data_follows()
            else:
                enter_hold()

        def field_end():
            p = self.phase
            if p == 0:
                if has_addr:
                    n['phase'] = 1
                    n['bitcnt'] = 23 if al == 1 else 31
                    start_bit()
                else:
                    after_addr()
            elif p == 1:
                after_addr()
            elif p == 2:
                if self.remain:
                    data_follows()
                else:
                    enter_hold()
            else:
                if dirw:
                    n['remain'] = (self.remain - 1) & 0xFFFF
                    if self.remain == 1:
                        enter_hold()
                    else:
                        fetch()
                else:
                    store()

        if st == 0:
            s = self.seq
            if s in (1, 2, 4) and not self.abortp and self.desel == 0:
                ok = True
                if s == 2 and ((cmd >> 14) & 1) and self.cmd_len != 0:
                    ok = txlvl >= txstart
                if ok:
                    n['cs_n'] = 0
                    n['state'] = 1
                    n['timer'] = setup
                    n['phase'] = 0
                    n['bitcnt'] = 7
                    if s == 1:
                        n['remain'] = 0
                        n['opcode'] = rw[A_WRENOP] & 0xFF
                    elif s == 2:
                        n['remain'] = self.cmd_len
                        n['opcode'] = cmd & 0xFF
                    else:
                        n['remain'] = 1
                        n['opcode'] = pc & 0xFF
                    n['ftype'] = s
        elif st == 1:
            if self.abortp:
                enter_hold()
            elif self.timer == 0:
                start_bit()
            else:
                n['timer'] = self.timer - 1
        elif st == 2:
            if self.timer == 0:
                n['state'] = 3
                n['timer'] = div
            else:
                n['timer'] = self.timer - 1
        elif st == 3:
            if self.timer:
                n['timer'] = self.timer - 1
            elif self.abortp:
                enter_hold()
            elif self.bitcnt:
                n['bitcnt'] = self.bitcnt - 1
                start_bit()
            else:
                field_end()
        elif st == 4:
            if self.abortp:
                enter_hold()
            else:
                fetch()
        elif st == 5:
            if self.abortp:
                enter_hold()
            else:
                store()
        elif st == 6:
            if self.timer == 0:
                n['cs_n'] = 1
                n['state'] = 0
                ev['fe'] = True
            else:
                n['timer'] = self.timer - 1

        fe = ev['fe']
        n_desel = deselv if fe else (self.desel - 1 if self.desel else 0)

        # sequencer
        cmd_wr = wo == A_CMD
        accept = cmd_wr and bool(self.en) and not busy
        s = self.seq
        n_seq = s
        end = 0
        poll_start = False
        evaluate = False
        if s == 0:
            if accept:
                n_seq = 1 if ((pwdata >> 16) & 1) else 2
        elif s in (1, 2, 4):
            if fe:
                if self.abortp:
                    end = 8
                elif s == 1:
                    n_seq = 2
                elif s == 2:
                    if (cmd >> 15) & 1:
                        n_seq = 3
                        poll_start = True
                    else:
                        end = 1
                else:
                    evaluate = True
            elif self.abortp and st == 0:
                end = 8
        elif s == 3:
            if self.abortp:
                end = 8
            elif texp:
                end = 4
            elif self.interval == 0:
                n_seq = 4

        n_pstatus = self.pstatus
        n_pcount = self.pcount
        if evaluate:
            byte = self.rxsh
            n_pstatus = byte
            n_pcount = min(self.pcount + 1, 255)
            if ((byte >> ((pc >> 8) & 7)) & 1) == 0:
                end = 1
            elif texp:
                end = 4
            else:
                n_seq = 3
        if accept:
            n_pcount = 0
        if end:
            n_seq = 0

        n_interval = self.interval
        if s == 3 and tick and n_interval:
            n_interval -= 1
        if n_seq == 3 and s != 3:
            n_interval = (pc >> 16) & 0xFF

        n_tocnt = self.tocnt
        n_armed = self.armed
        if ((pt >> 8) & 1) == 0:
            if tick and s in (3, 4) and n_tocnt:
                n_tocnt -= 1
        else:
            if evaluate and n_tocnt:
                n_tocnt -= 1
        if poll_start:
            n_tocnt = (pt >> 16) & 0xFFFF
            n_armed = 1 if n_tocnt else 0

        n_abortp = self.abortp
        if wo == A_CTRL and ((pwdata >> 8) & 1) and busy:
            n_abortp = 1
        if self.nostall and (ev['txst'] or ev['rxst']):
            n_abortp = 1
        if end:
            n_abortp = 0

        n_err = self.err
        if wo == A_ERRSTAT:
            n_err &= (~pwdata) & 0x3F
        if cmd_wr and busy:
            n_err |= 1
        if cmd_wr and not self.en:
            n_err |= 2
        if wo == A_TXDATA and txlvl == 8:
            n_err |= 4
        if rd and off == A_RXDATA and rxlvl == 0:
            n_err |= 8
        if self.nostall and ev['txst']:
            n_err |= 16
        if self.nostall and ev['rxst']:
            n_err |= 32

        n_ris = self.ris_st
        if wo == A_RIS:
            n_ris &= ~(pwdata & 0xD)
        n_ris |= self.pend
        n_pend = end

        ntx = list(self.tx)
        if ev['pop']:
            ntx.pop(0)
        if wo == A_TXDATA and txlvl < 8:
            ntx.append(pwdata & 0xFF)
        if wo == A_CTRL and ((pwdata >> 9) & 1):
            ntx = []
        nrx = list(self.rx)
        if rd and off == A_RXDATA and rxlvl > 0:
            nrx.pop(0)
        if ev['push'] is not None:
            nrx.append(ev['push'])
        if wo == A_CTRL and ((pwdata >> 10) & 1):
            nrx = []

        if (not self.en) or self.presc == 0:
            n_presc = pt & 0xFF
        else:
            n_presc = self.presc - 1

        n_pol = self.cpol if self.cs_n else self.pol

        lh_ev = (st == 2 and self.timer == 0)
        cond = lh_ev if sdly == 0 else self.lh[sdly - 1]
        n_rxsh = (((self.rxsh << 1) | self.s2) & 0xFF) if cond else self.rxsh

        if accept:
            self.cmd = pwdata & 0x1FFFF
            self.cmd_addr = rw[A_ADDR]
            self.cmd_len = rw[A_LEN]
        if wo == A_CTRL:
            self.en = pwdata & 1
            self.cpol = (pwdata >> 1) & 1
            self.nostall = (pwdata >> 2) & 1
        if wo in RW_MASK:
            rw[wo] = pwdata & RW_MASK[wo]

        self.state = n['state']
        self.timer = n['timer']
        self.bitcnt = n['bitcnt']
        self.phase = n['phase']
        self.remain = n['remain']
        self.txbyte = n['txbyte']
        self.cs_n = n['cs_n']
        self.opcode = n['opcode']
        self.ftype = n['ftype']
        self.desel = n_desel
        self.seq = n_seq
        self.abortp = n_abortp
        self.pstatus = n_pstatus
        self.pcount = n_pcount
        self.interval = n_interval
        self.tocnt = n_tocnt
        self.armed = n_armed
        self.err = n_err
        self.ris_st = n_ris
        self.pend = n_pend
        self.tx = ntx
        self.rx = nrx
        self.presc = n_presc
        self.pol = n_pol
        self.rxsh = n_rxsh
        self.s2 = self.s1
        self.s1 = miso & 1
        self.lh = [lh_ev, self.lh[0], self.lh[1]]
        self.irq = new_irq


class TB:
    def __init__(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.rng = random.Random(seed)
        self.miso = 'rand'
        self.ncyc = 0
        self.obs_i = 0

    def check(self, paddr):
        d = self.dut
        m = self.m
        exp = m.read(paddr)
        got = int(d.PRDATA.value)
        assert got == exp, "cycle %d PRDATA[%s]: got %s exp %s" % (
            self.ncyc, hex(paddr & 0xFFC), hex(got), hex(exp))
        assert int(d.PREADY.value) == 1, "cycle %d PREADY" % self.ncyc
        assert int(d.cs_n_o.value) == m.cs_n, "cycle %d cs_n_o got %d exp %d" % (
            self.ncyc, int(d.cs_n_o.value), m.cs_n)
        assert int(d.sck_o.value) == m.sck(), "cycle %d sck_o got %d exp %d" % (
            self.ncyc, int(d.sck_o.value), m.sck())
        assert int(d.mosi_o.value) == m.mosi(), "cycle %d mosi_o got %d exp %d" % (
            self.ncyc, int(d.mosi_o.value), m.mosi())
        assert int(d.IRQ.value) == m.irq, "cycle %d IRQ got %d exp %d" % (
            self.ncyc, int(d.IRQ.value), m.irq)

    async def cycle(self, psel, pen, pwr, paddr, pwdata):
        d = self.dut
        if self.miso == 'rand':
            mi = self.rng.getrandbits(1)
        else:
            mi = self.miso
        psel = int(psel)
        pen = int(pen)
        pwr = int(pwr)
        paddr &= 0xFFFFFFFF
        pwdata &= 0xFFFFFFFF
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = paddr
        d.PWDATA.value = pwdata
        d.miso_i.value = mi
        await ReadOnly()
        self.check(paddr)
        self.m.step(psel, pen, pwr, paddr, pwdata, mi)
        self.ncyc += 1
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)

    def junk_addr(self, off):
        r = self.rng
        return (off & 0xFFC) | (r.getrandbits(20) << 12) | r.randrange(4)

    async def wr(self, addr, data):
        a = self.junk_addr(addr)
        await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)

    async def rd(self, addr):
        a = self.junk_addr(addr)
        dd = self.rng.getrandbits(32)
        await self.cycle(1, 0, 0, a, dd)
        v = self.m.read(a)
        await self.cycle(1, 1, 0, a, dd)
        return v

    async def idle(self, nc=1):
        r = self.rng
        for _ in range(nc):
            self.obs_i += 1
            if self.obs_i % 2:
                off = A_STATUS
            else:
                off = r.choice(OBS)
            a = self.junk_addr(off)
            psel = 1 if r.random() < 0.3 else 0
            pen = r.getrandbits(1)
            pwr = r.getrandbits(1)
            if psel and pen:
                pwr = 0
                if off == A_RXDATA:
                    psel = 0
            await self.cycle(psel, pen, pwr, a, r.getrandbits(32))

    async def wait_for(self, pred, maxc=3000):
        for _ in range(maxc):
            if pred(self.m):
                return True
            await self.idle(1)
        return pred(self.m)

    async def wait_idle(self, maxc=4000):
        ok = await self.wait_for(lambda m: m.seq == 0 and m.state == 0, maxc)
        if not ok:
            await self.wr(A_CTRL, 0x101 | (self.m.cpol << 1))
            await self.wait_for(lambda m: m.seq == 0 and m.state == 0, maxc)
        await self.idle(3)

    async def drain_rx(self, extra=0):
        nn = len(self.m.rx) + extra
        for _ in range(nn):
            await self.rd(A_RXDATA)

    async def async_reset(self):
        d = self.dut
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = A_STATUS
        await Timer(2, "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.check(A_STATUS)
        await RisingEdge(d.PCLK)
        await ReadOnly()
        self.check(A_STATUS)
        await FallingEdge(d.PCLK)
        self.check(A_STATUS)
        d.PRESETn.value = 1


async def make_tb(dut, seed):
    tb = TB(dut, seed)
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
    return tb


@cocotb.test()
async def test_registers(dut):
    tb = await make_tb(dut, 101)
    r = tb.rng
    await tb.idle(4)
    for off in OBS:
        await tb.rd(off)
    for _ in range(3):
        for a in RW_MASK:
            await tb.wr(a, r.getrandbits(32))
            await tb.rd(a)
        await tb.wr(A_CTRL, r.getrandbits(32) & ~0x700)
        await tb.rd(A_CTRL)
        await tb.idle(3)
    await tb.wr(A_CTRL, 0)
    for a in (A_STATUS, A_REMAIN, A_POLLSTAT, A_MIS, A_RXDATA, 0x4C, 0x100, 0xFFC):
        await tb.wr(a, r.getrandbits(32))
        await tb.rd(A_STATUS)
    await tb.wr(A_CMD, 0x1FFFF)
    await tb.rd(A_CMD)
    await tb.rd(A_ERRSTAT)
    await tb.wr(A_ERRSTAT, 0x1)
    await tb.wr(A_ERRSTAT, 0x3E)
    for i in range(10):
        await tb.wr(A_TXDATA, 0xA0 + i)
        await tb.rd(A_STATUS)
    await tb.wr(A_ERRSTAT, 0x4)
    await tb.wr(A_CTRL, 0x200 | 0x7)
    await tb.rd(A_CTRL)
    await tb.wr(A_CTRL, 0x400)
    await tb.rd(A_RXDATA)
    await tb.rd(A_ERRSTAT)
    await tb.wr(A_RIS, 0x3F)
    await tb.wr(A_IE, 0x3F)
    await tb.idle(5)
    await tb.wr(A_ERRSTAT, 0x3F)
    await tb.idle(5)
    await tb.wr(A_IE, 0)
    await tb.idle(5)


@cocotb.test()
async def test_read_frames(dut):
    tb = await make_tb(dut, 202)
    r = tb.rng
    await tb.wr(A_CTRL, 1)
    cfgs = [(0, 0, 0, 0, 0, 1, 8, 4), (1, 1, 2, 1, 3, 2, 0, 3), (2, 2, 1, 3, 0, 0, 3, 2),
            (0, 3, 1, 0, 2, 1, 1, 5), (3, 0, 0, 2, 1, 3, 0, 1), (0, 1, 0, 0, 0, 0, 0, 0),
            (1, 3, 4, 4, 5, 2, 15, 8), (0, 2, 0, 0, 0, 1, 2, 7), (2, 0, 3, 0, 9, 0, 0, 1)]
    for (dv, sd, su, ho, de, al, dm, ln) in cfgs:
        await tb.wr(A_CLKDIV, dv | (sd << 8))
        await tb.wr(A_CSTIME, su | (ho << 8) | (de << 16))
        await tb.wr(A_ADDR, r.getrandbits(32))
        await tb.wr(A_LEN, ln)
        await tb.wr(A_CMD, mkcmd(r.getrandbits(8), al, dm, 0))
        await tb.idle(3)
        await tb.wr(A_ADDR, r.getrandbits(32))
        await tb.wr(A_LEN, r.getrandbits(16))
        await tb.wait_idle()
        await tb.drain_rx(1)
        await tb.wr(A_ERRSTAT, 0x3F)
        await tb.idle(4)


@cocotb.test()
async def test_write_frames(dut):
    tb = await make_tb(dut, 303)
    r = tb.rng
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_CLKDIV, 1)
    await tb.wr(A_CSTIME, 0x010101)
    for i in range(3):
        await tb.wr(A_TXDATA, r.getrandbits(8))
    await tb.wr(A_LEN, 3)
    await tb.wr(A_ADDR, r.getrandbits(32))
    await tb.wr(A_CMD, mkcmd(0x02, 1, 2, 1))
    await tb.wait_idle()
    # stall path with overflow
    await tb.wr(A_CLKDIV, 0)
    await tb.wr(A_LEN, 11)
    for i in range(9):
        await tb.wr(A_TXDATA, r.getrandbits(8))
    await tb.wr(A_CMD, mkcmd(0x12, 2, 0, 1))
    await tb.wait_for(lambda m: m.state == 4, 2000)
    await tb.idle(20)
    for i in range(2):
        await tb.wr(A_TXDATA, r.getrandbits(8))
        await tb.idle(r.randrange(1, 30))
    for i in range(2):
        await tb.wr(A_TXDATA, r.getrandbits(8))
    await tb.wait_idle()
    await tb.wr(A_CTRL, 0x201)
    # continuous pushes during fetch at DIV 0
    await tb.wr(A_LEN, 10)
    await tb.wr(A_CMD, mkcmd(0x32, 0, 0, 1))
    for i in range(14):
        await tb.wr(A_TXDATA, r.getrandbits(8))
        await tb.idle(r.randrange(0, 12))
    await tb.wait_idle()
    await tb.wr(A_CTRL, 0x201)
    # TXSTART
    await tb.wr(A_FIFOCTL, (4 << 16) | 2 | (1 << 8))
    await tb.wr(A_LEN, 2)
    await tb.wr(A_CMD, mkcmd(0x02, 1, 0, 1))
    await tb.idle(20)
    await tb.wr(A_TXDATA, 0x5A)
    await tb.idle(10)
    for i in range(2):
        await tb.wr(A_TXDATA, r.getrandbits(8))
        await tb.idle(3)
    await tb.wr(A_TXDATA, 0xC3)
    await tb.wait_idle()
    # txstart unreachable, abort
    await tb.wr(A_FIFOCTL, (9 << 16))
    for i in range(8):
        await tb.wr(A_TXDATA, i)
    await tb.wr(A_LEN, 1)
    await tb.wr(A_CMD, mkcmd(0x02, 0, 0, 1))
    await tb.idle(30)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    # write with LEN 0 ignores TXSTART
    await tb.wr(A_LEN, 0)
    await tb.wr(A_CMD, mkcmd(0x06, 1, 1, 1))
    await tb.wait_idle()
    await tb.wr(A_FIFOCTL, 0)
    await tb.wr(A_CTRL, 0x201)
    await tb.idle(5)


@cocotb.test()
async def test_rx_stall_flush(dut):
    tb = await make_tb(dut, 404)
    r = tb.rng
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_CLKDIV, 0x100)
    await tb.wr(A_CSTIME, 0x020000)
    await tb.wr(A_FIFOCTL, (3 << 8) | 5)
    await tb.wr(A_IE, 0x30)
    await tb.wr(A_LEN, 12)
    await tb.wr(A_CMD, mkcmd(0x03, 1, 0, 0))
    await tb.wait_for(lambda m: m.state == 5, 3000)
    await tb.idle(20)
    for i in range(3):
        await tb.rd(A_RXDATA)
    await tb.idle(40)
    for i in range(9):
        await tb.rd(A_RXDATA)
        await tb.idle(r.randrange(0, 20))
    await tb.wait_idle()
    await tb.drain_rx(1)
    # flush during op
    await tb.wr(A_LEN, 6)
    await tb.wr(A_CMD, mkcmd(0x0B, 1, 8, 0))
    await tb.wait_for(lambda m: len(m.rx) >= 2, 3000)
    await tb.wr(A_CTRL, 0x401)
    await tb.idle(15)
    await tb.wr(A_CTRL, 0x601)
    await tb.wait_idle()
    await tb.drain_rx(2)
    # sweep flush around store edges
    await tb.wr(A_CLKDIV, 0)
    for d in range(0, 20):
        await tb.wr(A_LEN, 3)
        await tb.wr(A_CMD, mkcmd(0x03, 0, 0, 0))
        await tb.idle(14 + d)
        await tb.wr(A_CTRL, 0x401)
        await tb.wait_idle()
        await tb.drain_rx()


@cocotb.test()
async def test_nostall(dut):
    tb = await make_tb(dut, 505)
    await tb.wr(A_CTRL, 5)
    await tb.wr(A_CLKDIV, 0)
    await tb.wr(A_CSTIME, 0x010100)
    await tb.wr(A_IE, 0x0F)
    await tb.wr(A_TXDATA, 0x81)
    await tb.wr(A_LEN, 3)
    await tb.wr(A_CMD, mkcmd(0x02, 1, 0, 1, wren=1))
    await tb.wait_idle()
    await tb.idle(5)
    await tb.wr(A_LEN, 10)
    await tb.wr(A_CMD, mkcmd(0x03, 0, 2, 0))
    await tb.wait_idle()
    await tb.drain_rx()
    await tb.wr(A_ERRSTAT, 0x10)
    await tb.wr(A_RIS, 0x8)
    await tb.idle(4)
    await tb.wr(A_ERRSTAT, 0x20)
    await tb.idle(4)
    # NOSTALL toggled during stall
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_LEN, 2)
    await tb.wr(A_CMD, mkcmd(0x02, 0, 0, 1))
    await tb.wait_for(lambda m: m.state == 4, 500)
    await tb.idle(5)
    await tb.wr(A_CTRL, 5)
    await tb.wait_idle()
    await tb.wr(A_ERRSTAT, 0x3F)
    await tb.idle(5)


@cocotb.test()
async def test_poll(dut):
    tb = await make_tb(dut, 606)
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_CLKDIV, 0)
    await tb.wr(A_CSTIME, 0x010000)
    await tb.wr(A_IE, 0x0D)
    # 1: not armed, poll until bit clears
    await tb.wr(A_POLLCFG, 0x05 | (0 << 8) | (2 << 16))
    await tb.wr(A_POLLTIME, 1)
    await tb.wr(A_ADDR, 0x123456)
    await tb.wr(A_LEN, 0)
    tb.miso = 1
    await tb.wr(A_CMD, mkcmd(0x20, 1, 0, 0, poll=1, wren=1))
    await tb.idle(400)
    tb.miso = 0
    await tb.wait_idle()
    # 2: timeout with TOSEL=0
    tb.miso = 1
    await tb.wr(A_POLLTIME, 0 | (30 << 16))
    await tb.wr(A_CMD, mkcmd(0xD8, 2, 0, 0, 1, 1))
    await tb.wait_idle()
    await tb.wr(A_LEN, 0)
    await tb.wr(A_CMD, mkcmd(0x66))
    await tb.wait_idle()
    # 3: TOSEL=1
    await tb.wr(A_POLLCFG, 0x70 | (6 << 8) | (1 << 16))
    await tb.wr(A_POLLTIME, 2 | (1 << 8) | (3 << 16))
    await tb.wr(A_CMD, mkcmd(0xC7, 0, 0, 0, 1, 0))
    await tb.wait_idle()
    # 4: random miso
    tb.miso = 'rand'
    await tb.wr(A_POLLCFG, 0x35 | (7 << 8) | (0 << 16))
    await tb.wr(A_POLLTIME, (100 << 16))
    for i in range(4):
        await tb.wr(A_CMD, mkcmd(0x60, 0, 0, 0, 1, i & 1))
        await tb.wait_idle()
    # 5: EN toggle during PWAIT
    tb.miso = 1
    await tb.wr(A_POLLCFG, 0x05 | (1 << 8) | (3 << 16))
    await tb.wr(A_POLLTIME, 2 | (1 << 8) | (50 << 16))
    await tb.wr(A_CMD, mkcmd(0x60, 0, 0, 0, 1, 0))
    await tb.wait_for(lambda m: m.seq == 3, 500)
    await tb.wr(A_CTRL, 0)
    await tb.idle(50)
    await tb.wr(A_CMD, mkcmd(0x11))
    await tb.wr(A_CTRL, 1)
    await tb.idle(80)
    tb.miso = 0
    await tb.wait_idle()
    # 6: timeout expires in PWAIT with TOSEL 0 and long interval
    tb.miso = 1
    await tb.wr(A_POLLCFG, 0x05 | (20 << 16))
    await tb.wr(A_POLLTIME, 1 | (12 << 16))
    await tb.wr(A_CMD, mkcmd(0x60, 0, 0, 0, 1, 0))
    await tb.wait_idle()
    # 7: TOSEL=1 timeout 1
    await tb.wr(A_POLLCFG, 0x05 | (0 << 16))
    await tb.wr(A_POLLTIME, 0 | (1 << 8) | (1 << 16))
    await tb.wr(A_CMD, mkcmd(0x60, 0, 0, 0, 1, 0))
    await tb.wait_idle()
    await tb.wr(A_RIS, 0xD)
    await tb.idle(5)


@cocotb.test()
async def test_poll_count_saturate(dut):
    tb = await make_tb(dut, 707)
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_CLKDIV, 0)
    await tb.wr(A_CSTIME, 0)
    await tb.wr(A_POLLCFG, 0x05)
    await tb.wr(A_POLLTIME, 0)
    tb.miso = 1
    await tb.wr(A_CMD, mkcmd(0x60, 0, 0, 0, 1, 0))
    await tb.wait_for(lambda m: m.pcount == 255, 12000)
    await tb.idle(100)
    tb.miso = 0
    await tb.wait_idle()
    await tb.wr(A_CMD, mkcmd(0x60))
    await tb.wait_idle()


@cocotb.test()
async def test_aborts(dut):
    tb = await make_tb(dut, 808)
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_IE, 0x08)
    # abort with BUSY=0
    await tb.wr(A_CTRL, 0x101)
    await tb.idle(4)
    # SETUP
    await tb.wr(A_CLKDIV, 1)
    await tb.wr(A_CSTIME, 0x03020F)
    await tb.wr(A_LEN, 2)
    await tb.wr(A_CMD, mkcmd(0x03, 1))
    await tb.wait_for(lambda m: m.state == 1, 200)
    await tb.idle(2)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    await tb.wr(A_RIS, 0xF)
    # mid address (LOW)
    await tb.wr(A_CSTIME, 0x020101)
    await tb.wr(A_LEN, 4)
    await tb.wr(A_CMD, mkcmd(0x0B, 2, 4))
    await tb.wait_for(lambda m: m.phase == 1 and m.state == 2, 500)
    await tb.idle(3)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    # TXWAIT
    await tb.wr(A_CTRL, 0x201)
    await tb.wr(A_FIFOCTL, 1 << 16)
    await tb.wr(A_TXDATA, 0x77)
    await tb.wr(A_LEN, 3)
    await tb.wr(A_CMD, mkcmd(0x02, 1, 0, 1))
    await tb.wait_for(lambda m: m.state == 4, 1000)
    await tb.idle(5)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    # RXWAIT
    await tb.drain_rx()
    await tb.wr(A_LEN, 12)
    await tb.wr(A_CMD, mkcmd(0x03, 0, 0, 0))
    await tb.wait_for(lambda m: m.state == 5, 2000)
    await tb.idle(5)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    await tb.drain_rx()
    # PWAIT
    tb.miso = 1
    await tb.wr(A_POLLCFG, 0x05 | (200 << 16))
    await tb.wr(A_POLLTIME, 3)
    await tb.wr(A_LEN, 0)
    await tb.wr(A_CMD, mkcmd(0x20, 0, 0, 0, 1, 0))
    await tb.wait_for(lambda m: m.seq == 3, 500)
    await tb.idle(10)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    # poll frame
    await tb.wr(A_POLLCFG, 0x05 | (0 << 16))
    await tb.wr(A_CMD, mkcmd(0x20, 0, 0, 0, 1, 0))
    await tb.wait_for(lambda m: m.seq == 4 and m.state == 3, 500)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    tb.miso = 'rand'
    # IDLE waiting deselect
    await tb.wr(A_CSTIME, 0x3C0101)
    await tb.wr(A_CMD, mkcmd(0x20, 1, 0, 0, 0, 1))
    await tb.wait_for(lambda m: m.seq == 2, 500)
    await tb.idle(2)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    # abort during WREN frame LOW
    await tb.wr(A_CSTIME, 0x020101)
    await tb.wr(A_CMD, mkcmd(0x20, 1, 0, 0, 0, 1))
    await tb.wait_for(lambda m: m.seq == 1 and m.state == 2, 500)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    # abort in HOLD
    await tb.wr(A_CSTIME, 0x010A00)
    await tb.wr(A_CMD, mkcmd(0x04))
    await tb.wait_for(lambda m: m.state == 6, 500)
    await tb.wr(A_CTRL, 0x101)
    await tb.wait_idle()
    # abort while EN=0
    await tb.wr(A_CSTIME, 0x020101)
    await tb.wr(A_LEN, 3)
    await tb.wr(A_CMD, mkcmd(0x03, 1))
    await tb.wr(A_CTRL, 0)
    await tb.idle(10)
    await tb.wr(A_CTRL, 0x100)
    await tb.wait_idle()
    await tb.wr(A_CTRL, 1)
    await tb.drain_rx(1)
    await tb.wr(A_RIS, 0xF)
    await tb.idle(5)


@cocotb.test()
async def test_sweeps(dut):
    tb = await make_tb(dut, 909)
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_CLKDIV, 0)
    await tb.wr(A_CSTIME, 0x020101)
    await tb.wr(A_POLLCFG, 0x05 | (1 << 16))
    await tb.wr(A_POLLTIME, 1 | (40 << 16))
    await tb.wr(A_IE, 0x0D)
    await tb.wr(A_LEN, 1)
    for d in range(0, 44):
        await tb.wr(A_CMD, mkcmd(0x9F, 0, 0, 0, poll=d % 2, wren=1 if d % 3 == 0 else 0))
        await tb.idle(d)
        await tb.wr(A_CTRL, 0x101)
        await tb.wait_idle()
        await tb.drain_rx()
        await tb.wr(A_RIS, 0xD)
    for d in range(0, 44):
        await tb.wr(A_CMD, mkcmd(0x9F, 0, 0, 0, poll=d % 2, wren=1 if d % 3 == 1 else 0))
        await tb.idle(d)
        await tb.wr(A_RIS, 0xD)
        await tb.wait_idle()
        await tb.drain_rx()
    for d in range(0, 44):
        await tb.wr(A_CMD, mkcmd(0x9F, 0, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.wr(A_CMD, mkcmd(0x05, 0, 0, 0, d % 2, 0))
        await tb.wait_idle()
        await tb.wait_idle()
        await tb.drain_rx()
        await tb.wr(A_ERRSTAT, 1)


@cocotb.test()
async def test_cpol(dut):
    tb = await make_tb(dut, 1010)
    await tb.wr(A_CTRL, 3)
    await tb.idle(3)
    await tb.wr(A_CLKDIV, 0x201)
    await tb.wr(A_CSTIME, 0x020202)
    await tb.wr(A_LEN, 2)
    await tb.wr(A_ADDR, 0xA5C3F00F)
    await tb.wr(A_CMD, mkcmd(0x6B, 2, 2, 0))
    await tb.idle(30)
    await tb.wr(A_CTRL, 1)
    await tb.wait_idle()
    await tb.idle(3)
    await tb.wr(A_CTRL, 3)
    await tb.wr(A_TXDATA, 0x3C)
    await tb.wr(A_LEN, 1)
    await tb.wr(A_CMD, mkcmd(0x02, 1, 0, 1, 0, 1))
    await tb.idle(10)
    await tb.wr(A_CTRL, 1)
    await tb.idle(10)
    await tb.wr(A_CTRL, 3)
    await tb.wait_idle()
    await tb.drain_rx()
    await tb.wr(A_CTRL, 1)
    await tb.idle(5)


@cocotb.test()
async def test_errors_irq(dut):
    tb = await make_tb(dut, 1111)
    await tb.wr(A_IE, 0x02)
    await tb.wr(A_CMD, mkcmd(0x05))
    await tb.idle(3)
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_CLKDIV, 2)
    await tb.wr(A_LEN, 1)
    await tb.wr(A_CMD, mkcmd(0x05))
    await tb.wr(A_CMD, mkcmd(0x06))
    await tb.wr(A_CTRL, 0)
    await tb.wr(A_CMD, mkcmd(0x07))
    await tb.wr(A_ERRSTAT, 0x1)
    await tb.idle(3)
    await tb.wr(A_CTRL, 1)
    await tb.wait_idle()
    await tb.wr(A_ERRSTAT, 0x2)
    await tb.rd(A_RXDATA)
    await tb.rd(A_RXDATA)
    await tb.wr(A_ERRSTAT, 0x37)
    await tb.idle(3)
    await tb.wr(A_ERRSTAT, 0x08)
    for ie in (0x01, 0x04, 0x08, 0x10, 0x20, 0x3F, 0):
        await tb.wr(A_IE, ie)
        await tb.wr(A_FIFOCTL, (ie & 7) | ((ie & 3) << 8))
        for i in range(3):
            await tb.wr(A_TXDATA, i)
        await tb.wr(A_LEN, 3)
        await tb.wr(A_CMD, mkcmd(0x03, 0, 0, 0))
        await tb.wait_idle()
        await tb.wr(A_RIS, 0x3F)
        await tb.drain_rx()
        await tb.wr(A_CTRL, 0x201)
        await tb.idle(3)
    await tb.wr(A_FIFOCTL, 0x0808)
    await tb.idle(4)


@cocotb.test()
async def test_async_reset(dut):
    tb = await make_tb(dut, 1212)
    await tb.wr(A_CTRL, 7)
    await tb.wr(A_IE, 0x3F)
    await tb.wr(A_CLKDIV, 1)
    await tb.wr(A_LEN, 4)
    await tb.wr(A_CMD, mkcmd(0x03, 1, 0, 0, 1, 1))
    await tb.idle(37)
    await tb.async_reset()
    await tb.idle(5)
    for off in OBS:
        await tb.rd(off)
    await tb.wr(A_CTRL, 1)
    await tb.wr(A_LEN, 2)
    await tb.wr(A_CMD, mkcmd(0x03, 1, 0, 0))
    await tb.wait_idle()
    await tb.drain_rx()


async def random_op(tb):
    r = tb.rng
    m = tb.m
    nost = 1 if r.random() < 0.2 else 0
    cp = r.getrandbits(1)
    await tb.wr(A_CTRL, 1 | (cp << 1) | (nost << 2))
    await tb.wr(A_CLKDIV, r.choice([0, 0, 1, 2, 3]) | (r.randrange(4) << 8))
    await tb.wr(A_CSTIME, r.randrange(5) | (r.randrange(5) << 8) | (r.randrange(8) << 16)
                | (r.getrandbits(4) << 4) | (r.getrandbits(4) << 12) | (r.getrandbits(8) << 24))
    await tb.wr(A_FIFOCTL, r.randrange(9) | (r.randrange(9) << 8) | (r.randrange(6) << 16))
    await tb.wr(A_POLLCFG, r.getrandbits(8) | (r.randrange(8) << 8) | (r.randrange(4) << 16))
    await tb.wr(A_POLLTIME, r.randrange(4) | (r.getrandbits(1) << 8) | (r.randrange(25) << 16))
    if r.random() < 0.3:
        await tb.wr(A_WRENOP, r.getrandbits(8))
    await tb.wr(A_IE, r.getrandbits(6))
    await tb.wr(A_ADDR, r.getrandbits(32))
    ln = r.choice([0, 1, 2, 3, 5, 8, 10, 13])
    await tb.wr(A_LEN, ln)
    dirw = r.getrandbits(1)
    if dirw:
        for _ in range(r.randrange(9)):
            await tb.wr(A_TXDATA, r.getrandbits(8))
    dm = r.choice([0, 0, 1, 2, 4, 8, 15])
    poll = 1 if r.random() < 0.3 else 0
    wren = 1 if r.random() < 0.3 else 0
    cmd = mkcmd(r.getrandbits(8), r.randrange(4), dm, dirw, poll, wren) | (r.getrandbits(15) << 17)
    await tb.wr(A_CMD, cmd)
    for _ in range(250):
        if m.seq == 0 and m.state == 0:
            break
        x = r.random()
        if x < 0.50:
            await tb.idle(r.randrange(1, 6))
        elif x < 0.65:
            await tb.wr(A_TXDATA, r.getrandbits(8))
        elif x < 0.77:
            await tb.rd(A_RXDATA)
        elif x < 0.79:
            ab = 1 if r.random() < 0.4 else 0
            await tb.wr(A_CTRL, (1 if r.random() < 0.85 else 0) | (r.getrandbits(1) << 1)
                        | (nost << 2) | (ab << 8) | ((1 if r.random() < 0.2 else 0) << 9)
                        | ((1 if r.random() < 0.2 else 0) << 10))
        elif x < 0.82:
            await tb.wr(A_ERRSTAT, r.getrandbits(6))
        elif x < 0.85:
            await tb.wr(A_RIS, r.getrandbits(32))
        elif x < 0.87:
            await tb.wr(A_CMD, mkcmd(r.getrandbits(8), r.randrange(4), r.randrange(3), 0, 0, 0))
        elif x < 0.90:
            await tb.wr(A_CLKDIV, r.randrange(4) | (r.randrange(4) << 8))
        elif x < 0.93:
            await tb.wr(A_CSTIME, r.randrange(5) | (r.randrange(5) << 8) | (r.randrange(8) << 16))
        elif x < 0.95:
            await tb.wr(A_ADDR, r.getrandbits(32))
            await tb.wr(A_LEN, r.randrange(20))
        elif x < 0.97:
            await tb.wr(A_POLLTIME, r.randrange(4) | (r.getrandbits(1) << 8) | (r.randrange(25) << 16))
        else:
            await tb.wr(A_FIFOCTL, r.randrange(9) | (r.randrange(9) << 8) | (r.randrange(6) << 16))
    await tb.wr(A_CTRL, 1 | (cp << 1) | (nost << 2))
    await tb.wait_idle(600)
    if m.seq != 0 or m.state != 0:
        await tb.wr(A_CTRL, 0x101)
        await tb.wait_idle()
    await tb.drain_rx(1 if r.random() < 0.3 else 0)
    if r.random() < 0.4:
        await tb.wr(A_CTRL, 0x201)


@cocotb.test()
async def test_random(dut):
    tb = await make_tb(dut, 1313)
    for _ in range(40):
        await random_op(tb)
    await tb.idle(10)


@cocotb.test()
async def test_random2(dut):
    tb = await make_tb(dut, 1414)
    for i in range(30):
        await random_op(tb)
        if i == 15:
            await tb.async_reset()
            await tb.idle(3)
    await tb.idle(10)
