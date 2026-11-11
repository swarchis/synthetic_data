import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

# Register offsets
A_CTRL = 0x00
A_STATUS = 0x04
A_CLKDIV = 0x08
A_CSTIME = 0x0C
A_CMD = 0x10
A_ADDR = 0x14
A_LEN = 0x18
A_REMAIN = 0x1C
A_TX = 0x20
A_RX = 0x24
A_FIFOCTL = 0x28
A_ERR = 0x2C
A_PCFG = 0x30
A_PTIME = 0x34
A_PSTAT = 0x38
A_WRENOP = 0x3C
A_IE = 0x40
A_RIS = 0x44
A_MIS = 0x48

ALL_OFFS = list(range(0, 0x4C, 4))
IDLE_ADDRS = ALL_OFFS + [0x4C, 0x100, 0xFFC, 0x1004, 0xABCDE044, 0x07, 0x26, 0x1B,
                         0x7FFFF02C, 0x0000F038]
IDLE_COMBOS = [(0, 0, 1), (1, 0, 0), (1, 0, 1), (0, 1, 0), (0, 1, 1)]

# engine states
IDLE, SETUP, LOW, HIGH, TXWAIT, RXWAIT, HOLD = 0, 1, 2, 3, 4, 5, 6


def mk(opc, al=0, dummy=0, dr=0, poll=0, wren=0):
    return ((opc & 0xFF) | ((al & 3) << 8) | ((dummy & 0xF) << 10) | ((dr & 1) << 14)
            | ((poll & 1) << 15) | ((wren & 1) << 16))


class Model:
    """Cycle-accurate reference model of the specification."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.clkdiv = 0x3
        self.cstime = 0x00030101
        self.cmd = 0
        self.addr = 0
        self.lenr = 0
        self.caddr = 0
        self.clen = 0
        self.fifoctl = 0
        self.err = 0
        self.pollcfg = 0x00100005
        self.polltime = 0x0000000F
        self.pstat = 0
        self.pcount = 0
        self.tocnt = 0
        self.wrenop = 0x06
        self.ie = 0
        self.ris_s = 0
        self.pend = 0
        self.irq = 0
        self.txq = []
        self.rxq = []
        self.seq = 0
        self.abortp = 0
        self.armed = 0
        self.ic = 0
        self.tbc = 0
        self.state = IDLE
        self.timer = 0
        self.bitcnt = 0
        self.phase = 0
        self.remain = 0
        self.desel = 0
        self.cs_n = 1
        self.pol = 0
        self.txbyte = 0
        self.opc = 0
        self.ftype = 0
        self.sync1 = 0
        self.sync2 = 0
        self.sr = 0
        self.hist = [False, False, False]

    def texp(self):
        return 1 if (self.armed and self.tocnt == 0) else 0

    def ris(self):
        r = self.ris_s
        if self.err:
            r |= 0x2
        if len(self.txq) <= (self.fifoctl & 0xF):
            r |= 0x10
        if len(self.rxq) > ((self.fifoctl >> 8) & 0xF):
            r |= 0x20
        return r

    def status(self):
        txl = len(self.txq)
        rxl = len(self.rxq)
        v = 1 if self.seq else 0
        v |= (1 - self.cs_n) << 1
        v |= (1 if self.desel else 0) << 2
        v |= self.abortp << 3
        v |= self.seq << 4
        v |= self.texp() << 7
        v |= self.state << 8
        v |= self.phase << 12
        v |= txl << 16
        v |= rxl << 20
        v |= (1 if txl == 0 else 0) << 24
        v |= (1 if txl == 8 else 0) << 25
        v |= (1 if rxl == 0 else 0) << 26
        v |= (1 if rxl == 8 else 0) << 27
        return v

    def read(self, paddr):
        a = ((paddr >> 2) & 0x3FF) << 2
        if a == A_CTRL:
            return self.en | (self.cpol << 1) | (self.nostall << 2)
        if a == A_STATUS:
            return self.status()
        if a == A_CLKDIV:
            return self.clkdiv
        if a == A_CSTIME:
            return self.cstime
        if a == A_CMD:
            return self.cmd
        if a == A_ADDR:
            return self.addr
        if a == A_LEN:
            return self.lenr
        if a == A_REMAIN:
            return self.remain
        if a == A_RX:
            return self.rxq[0] if self.rxq else 0
        if a == A_FIFOCTL:
            return self.fifoctl
        if a == A_ERR:
            return self.err
        if a == A_PCFG:
            return self.pollcfg
        if a == A_PTIME:
            return self.polltime
        if a == A_PSTAT:
            return self.pstat | (self.pcount << 8) | (self.tocnt << 16)
        if a == A_WRENOP:
            return self.wrenop
        if a == A_IE:
            return self.ie
        if a == A_RIS:
            return self.ris()
        if a == A_MIS:
            return self.ris() & self.ie
        return 0

    def sck(self):
        if self.state == HIGH:
            return 1
        if self.state == LOW:
            return 0
        return self.pol

    def mosi(self):
        if self.state not in (LOW, HIGH):
            return 0
        if self.phase == 0:
            return (self.opc >> self.bitcnt) & 1
        if self.phase == 1:
            return (self.caddr >> self.bitcnt) & 1
        if self.phase == 3 and self.ftype == 2 and ((self.cmd >> 14) & 1):
            return (self.txbyte >> self.bitcnt) & 1
        return 0

    def step(self, psel, pen, pwrite, paddr, pwdata, miso):
        wr = bool(psel and pen and pwrite)
        rd = bool(psel and pen and not pwrite)
        a = ((paddr >> 2) & 0x3FF) << 2
        busy = self.seq != 0
        txl = len(self.txq)
        rxl = len(self.rxq)
        div = self.clkdiv & 0xFF
        sdly = (self.clkdiv >> 8) & 3
        su = self.cstime & 0xF
        ho = (self.cstime >> 8) & 0xF
        ds = (self.cstime >> 16) & 0xFF
        cmd = self.cmd
        addrlen = (cmd >> 8) & 3
        dummy = (cmd >> 10) & 0xF
        cdir = (cmd >> 14) & 1
        cpoll = (cmd >> 15) & 1
        presc = self.polltime & 0xFF
        tosel = (self.polltime >> 8) & 1
        tout = (self.polltime >> 16) & 0xFFFF
        pbit = (self.pollcfg >> 8) & 7
        interval = (self.pollcfg >> 16) & 0xFF
        tick = bool(self.en) and self.tbc == 0
        texp = self.texp()
        abortp = self.abortp
        st = self.state
        ft = self.ftype
        wdir = (ft == 2 and cdir == 1)
        has_addr = (ft == 2 and addrlen in (1, 2))
        has_dummy = (ft == 2 and dummy > 0)

        e = {"state": st, "timer": self.timer, "bitcnt": self.bitcnt, "phase": self.phase,
             "remain": self.remain, "cs": self.cs_n, "txbyte": self.txbyte, "opc": self.opc,
             "ftype": ft}
        ev = {"pop": False, "push": None, "txst": False, "rxst": False, "fend": False}

        def start_bit():
            e["state"] = LOW
            e["timer"] = div

        def hold():
            e["state"] = HOLD
            e["timer"] = ho

        def fetch():
            if txl > 0:
                ev["pop"] = True
                e["txbyte"] = self.txq[0]
                e["bitcnt"] = 7
                start_bit()
            else:
                e["state"] = TXWAIT
                ev["txst"] = True

        def store():
            if ft == 4:
                e["remain"] = (self.remain - 1) & 0xFFFF
                hold()
            elif rxl < 8:
                ev["push"] = self.sr
                e["remain"] = (self.remain - 1) & 0xFFFF
                if self.remain == 1:
                    hold()
                else:
                    e["bitcnt"] = 7
                    start_bit()
            else:
                e["state"] = RXWAIT
                ev["rxst"] = True

        def data_follows():
            e["phase"] = 3
            if wdir:
                fetch()
            else:
                e["bitcnt"] = 7
                start_bit()

        def dummy_follows():
            e["phase"] = 2
            e["bitcnt"] = dummy - 1
            start_bit()

        if st == IDLE:
            req = self.seq in (1, 2, 4)
            if self.seq == 2 and cdir == 1 and self.clen != 0:
                lvl_ok = txl >= ((self.fifoctl >> 16) & 0xF)
            else:
                lvl_ok = True
            if req and not abortp and self.desel == 0 and lvl_ok:
                e["cs"] = 0
                e["state"] = SETUP
                e["timer"] = su
                e["phase"] = 0
                e["bitcnt"] = 7
                e["ftype"] = self.seq
                if self.seq == 1:
                    e["remain"] = 0
                    e["opc"] = self.wrenop
                elif self.seq == 2:
                    e["remain"] = self.clen
                    e["opc"] = cmd & 0xFF
                else:
                    e["remain"] = 1
                    e["opc"] = self.pollcfg & 0xFF
        elif st == SETUP:
            if abortp:
                hold()
            elif self.timer == 0:
                start_bit()
            else:
                e["timer"] = self.timer - 1
        elif st == LOW:
            if self.timer == 0:
                e["state"] = HIGH
                e["timer"] = div
            else:
                e["timer"] = self.timer - 1
        elif st == HIGH:
            if self.timer != 0:
                e["timer"] = self.timer - 1
            elif abortp:
                hold()
            elif self.bitcnt != 0:
                e["bitcnt"] = self.bitcnt - 1
                start_bit()
            else:
                ph = self.phase
                if ph == 0:
                    if has_addr:
                        e["phase"] = 1
                        e["bitcnt"] = 23 if addrlen == 1 else 31
                        start_bit()
                    elif has_dummy:
                        dummy_follows()
                    elif self.remain != 0:
                        data_follows()
                    else:
                        hold()
                elif ph == 1:
                    if has_dummy:
                        dummy_follows()
                    elif self.remain != 0:
                        data_follows()
                    else:
                        hold()
                elif ph == 2:
                    if self.remain != 0:
                        data_follows()
                    else:
                        hold()
                else:
                    if wdir:
                        e["remain"] = (self.remain - 1) & 0xFFFF
                        if self.remain == 1:
                            hold()
                        else:
                            fetch()
                    else:
                        store()
        elif st == TXWAIT:
            if abortp:
                hold()
            else:
                fetch()
        elif st == RXWAIT:
            if abortp:
                hold()
            else:
                store()
        elif st == HOLD:
            if self.timer == 0:
                e["cs"] = 1
                e["state"] = IDLE
                ev["fend"] = True
            else:
                e["timer"] = self.timer - 1

        fe = ev["fend"]
        if fe:
            n_desel = ds
        elif self.desel != 0:
            n_desel = self.desel - 1
        else:
            n_desel = 0

        # sequencer
        cmd_wr = wr and a == A_CMD
        accept = cmd_wr and self.en == 1 and not busy
        endt = 0
        n_seq = self.seq
        n_ic = self.ic
        n_tocnt = self.tocnt
        n_armed = self.armed
        n_pstat = self.pstat
        n_pcount = self.pcount
        became3 = False
        pollstart = False
        evaluated = False
        s = self.seq
        if s == 0:
            if accept:
                n_seq = 1 if ((pwdata >> 16) & 1) else 2
        elif s == 1:
            if fe:
                if abortp:
                    endt = 8
                else:
                    n_seq = 2
            elif abortp and st == IDLE:
                endt = 8
        elif s == 2:
            if fe:
                if abortp:
                    endt = 8
                elif cpoll:
                    n_seq = 3
                    became3 = True
                    pollstart = True
                else:
                    endt = 1
            elif abortp and st == IDLE:
                endt = 8
        elif s == 3:
            if abortp:
                endt = 8
            elif texp:
                endt = 4
            elif self.ic == 0:
                n_seq = 4
        elif s == 4:
            if fe:
                if abortp:
                    endt = 8
                else:
                    evaluated = True
                    n_pstat = self.sr
                    if self.pcount != 255:
                        n_pcount = self.pcount + 1
                    if ((self.sr >> pbit) & 1) == 0:
                        endt = 1
                    elif texp:
                        endt = 4
                    else:
                        n_seq = 3
                        became3 = True
            elif abortp and st == IDLE:
                endt = 8
        if endt:
            n_seq = 0
        if accept:
            n_pcount = 0
        if became3:
            n_ic = interval
        elif tick and s == 3 and self.ic != 0:
            n_ic = self.ic - 1
        if pollstart:
            n_tocnt = tout
            n_armed = 1 if tout != 0 else 0
        elif tosel == 0:
            if tick and s in (3, 4) and self.tocnt != 0:
                n_tocnt = self.tocnt - 1
        else:
            if evaluated and self.tocnt != 0:
                n_tocnt = self.tocnt - 1

        stall = ev["txst"] or ev["rxst"]
        if endt:
            n_abortp = 0
        elif abortp:
            n_abortp = 1
        elif (wr and a == A_CTRL and ((pwdata >> 8) & 1) and busy) or (stall and self.nostall):
            n_abortp = 1
        else:
            n_abortp = 0

        # FIFOs
        tq = list(self.txq)
        if ev["pop"]:
            tq.pop(0)
        if wr and a == A_TX and txl < 8:
            tq.append(pwdata & 0xFF)
        if wr and a == A_CTRL and ((pwdata >> 9) & 1):
            tq = []
        rq = list(self.rxq)
        if rd and a == A_RX and rxl > 0:
            rq.pop(0)
        if ev["push"] is not None:
            rq.append(ev["push"])
        if wr and a == A_CTRL and ((pwdata >> 10) & 1):
            rq = []

        # errors
        eset = 0
        if cmd_wr and busy:
            eset |= 1
        if cmd_wr and not self.en:
            eset |= 2
        if wr and a == A_TX and txl == 8:
            eset |= 4
        if rd and a == A_RX and rxl == 0:
            eset |= 8
        if ev["txst"] and self.nostall:
            eset |= 16
        if ev["rxst"] and self.nostall:
            eset |= 32
        eclr = (pwdata & 0x3F) if (wr and a == A_ERR) else 0
        n_err = (self.err & ~eclr & 0x3F) | eset

        rclr = (pwdata & 0x0D) if (wr and a == A_RIS) else 0
        n_ris_s = (self.ris_s & ~rclr & 0x0D) | self.pend
        n_pend = endt
        n_irq = 1 if (self.ris() & self.ie) else 0

        n_tbc = presc if ((not self.en) or self.tbc == 0) else self.tbc - 1
        n_pol = self.cpol if self.cs_n == 1 else self.pol

        lh = (st == LOW and e["state"] == HIGH)
        cond = lh if sdly == 0 else self.hist[sdly - 1]
        n_sr = (((self.sr << 1) | self.sync2) & 0xFF) if cond else self.sr
        n_hist = [lh, self.hist[0], self.hist[1]]
        n_sync1 = miso & 1
        n_sync2 = self.sync1

        # register writes
        n_en, n_cpol, n_nostall = self.en, self.cpol, self.nostall
        n_clkdiv, n_cstime, n_cmd = self.clkdiv, self.cstime, self.cmd
        n_addr, n_len, n_caddr, n_clen = self.addr, self.lenr, self.caddr, self.clen
        n_fifoctl, n_pollcfg, n_polltime = self.fifoctl, self.pollcfg, self.polltime
        n_wrenop, n_ie = self.wrenop, self.ie
        if wr:
            if a == A_CTRL:
                n_en = pwdata & 1
                n_cpol = (pwdata >> 1) & 1
                n_nostall = (pwdata >> 2) & 1
            elif a == A_CLKDIV:
                n_clkdiv = pwdata & 0x3FF
            elif a == A_CSTIME:
                n_cstime = pwdata & 0x00FF0F0F
            elif a == A_CMD:
                if accept:
                    n_cmd = pwdata & 0x1FFFF
                    n_caddr = self.addr
                    n_clen = self.lenr
            elif a == A_ADDR:
                n_addr = pwdata & 0xFFFFFFFF
            elif a == A_LEN:
                n_len = pwdata & 0xFFFF
            elif a == A_FIFOCTL:
                n_fifoctl = pwdata & 0x000F0F0F
            elif a == A_PCFG:
                n_pollcfg = pwdata & 0x00FF07FF
            elif a == A_PTIME:
                n_polltime = pwdata & 0xFFFF01FF
            elif a == A_WRENOP:
                n_wrenop = pwdata & 0xFF
            elif a == A_IE:
                n_ie = pwdata & 0x3F

        # commit
        self.state = e["state"]
        self.timer = e["timer"]
        self.bitcnt = e["bitcnt"]
        self.phase = e["phase"]
        self.remain = e["remain"]
        self.cs_n = e["cs"]
        self.txbyte = e["txbyte"]
        self.opc = e["opc"]
        self.ftype = e["ftype"]
        self.desel = n_desel
        self.seq = n_seq
        self.ic = n_ic
        self.tocnt = n_tocnt
        self.armed = n_armed
        self.pstat = n_pstat
        self.pcount = n_pcount
        self.abortp = n_abortp
        self.txq = tq
        self.rxq = rq
        self.err = n_err
        self.ris_s = n_ris_s
        self.pend = n_pend
        self.irq = n_irq
        self.tbc = n_tbc
        self.pol = n_pol
        self.sr = n_sr
        self.hist = n_hist
        self.sync1 = n_sync1
        self.sync2 = n_sync2
        self.en, self.cpol, self.nostall = n_en, n_cpol, n_nostall
        self.clkdiv, self.cstime, self.cmd = n_clkdiv, n_cstime, n_cmd
        self.addr, self.lenr, self.caddr, self.clen = n_addr, n_len, n_caddr, n_clen
        self.fifoctl, self.pollcfg, self.polltime = n_fifoctl, n_pollcfg, n_polltime
        self.wrenop, self.ie = n_wrenop, n_ie


NAMES = ("cs_n_o", "sck_o", "mosi_o", "IRQ", "PREADY", "PRDATA")


class TB:
    def __init__(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.rng = random.Random(seed)
        self.miso_fn = None
        self.ncyc = 0
        self.last_paddr = 0

    def ctrl_bits(self):
        return self.m.en | (self.m.cpol << 1) | (self.m.nostall << 2)

    def sample(self):
        d = self.dut
        vals = []
        for h in (d.cs_n_o, d.sck_o, d.mosi_o, d.IRQ, d.PREADY, d.PRDATA):
            try:
                vals.append(int(h.value))
            except Exception:
                vals.append(-1)
        return tuple(vals)

    def compare(self, got, paddr):
        m = self.m
        exp = (m.cs_n, m.sck(), m.mosi(), m.irq, 1, m.read(paddr))
        if got != exp:
            diffs = []
            for i in range(6):
                if got[i] != exp[i]:
                    diffs.append(NAMES[i] + " got " + hex(got[i]) + " exp " + hex(exp[i]))
            msg = ("cycle " + str(self.ncyc) + " paddr " + hex(paddr) + ": " + "; ".join(diffs)
                   + " | model STATUS " + hex(m.status()) + " ERR " + hex(m.err)
                   + " RIS " + hex(m.ris()))
            assert False, msg

    async def cycle(self, psel=0, pen=0, pwrite=0, paddr=None, pwdata=None, rstn=1):
        d = self.dut
        rng = self.rng
        if paddr is None:
            paddr = rng.choice(IDLE_ADDRS)
        if pwdata is None:
            pwdata = rng.getrandbits(32)
        if self.miso_fn is None:
            miso = rng.getrandbits(1)
        else:
            miso = self.miso_fn() & 1
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwrite
        d.PADDR.value = paddr
        d.PWDATA.value = pwdata
        d.miso_i.value = miso
        d.PRESETn.value = rstn
        self.last_paddr = paddr
        await RisingEdge(d.PCLK)
        if rstn:
            self.m.step(psel, pen, pwrite, paddr, pwdata, miso)
        else:
            self.m.reset()
        await ReadOnly()
        got = self.sample()
        self.compare(got, paddr)
        self.ncyc += 1
        await FallingEdge(d.PCLK)
        return got[5]

    async def idle(self, n=1):
        for _ in range(n):
            if self.rng.random() < 0.8:
                await self.cycle(0, 0, 0)
            else:
                c = self.rng.choice(IDLE_COMBOS)
                await self.cycle(c[0], c[1], c[2])

    async def write(self, addr, data):
        await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def read(self, addr):
        await self.cycle(1, 0, 0, addr)
        return await self.cycle(1, 1, 0, addr)

    async def wait_until(self, pred, maxc):
        n = 0
        while not pred() and n < maxc:
            await self.idle(1)
            n += 1
        return pred()

    async def wait_idle(self, maxc=3000, extra=3):
        n = 0
        while self.m.seq != 0 and n < maxc:
            await self.idle(1)
            n += 1
        if self.m.seq != 0:
            await self.write(A_CTRL, self.ctrl_bits() | 0x100)
            n = 0
            while self.m.seq != 0 and n < 5000:
                await self.idle(1)
                n += 1
        await self.idle(extra)

    async def drain_rx(self):
        n = 0
        while self.m.rxq and n < 20:
            await self.read(A_RX)
            n += 1

    async def async_reset(self, hold=2):
        d = self.dut
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        await ReadOnly()
        self.compare(self.sample(), self.last_paddr)
        await Timer(1, "ns")
        for _ in range(hold):
            await self.cycle(rstn=0)


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    await RisingEdge(dut.PCLK)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def make(dut, seed):
    await start(dut)
    return TB(dut, seed)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_registers(dut):
    tb = await make(dut, 1)
    rng = tb.rng
    await tb.idle(30)
    for a in ALL_OFFS + [0x4C, 0x50, 0xFFC, 0x1004, 0xFFFFF013]:
        await tb.read(a)
    rw = (A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_FIFOCTL, A_PCFG, A_PTIME, A_WRENOP, A_IE)
    for a in rw:
        await tb.write(a, 0xFFFFFFFF)
        await tb.read(a)
    for a in (A_STATUS, A_REMAIN, A_PSTAT, A_MIS, A_RX, 0x4C, 0x80, 0xFFC, A_ERR, A_RIS):
        await tb.write(a, 0xFFFFFFFF)
        await tb.read(a)
    await tb.idle(30)
    for a in rw:
        await tb.write(a, 0)
        await tb.read(a)
    await tb.write(A_CMD, 0x1FFFF)  # EN=0 -> CMDDIS
    await tb.read(A_ERR)
    await tb.read(A_CMD)
    await tb.write(A_ERR, 0x01)
    await tb.write(A_ERR, 0x02)
    await tb.write(A_CTRL, 0xFFFFFFFE)
    await tb.read(A_CTRL)
    await tb.write(A_CTRL, 0x6)
    await tb.idle(5)
    await tb.write(A_CTRL, 0)
    for _ in range(60):
        a = rng.choice(rw)
        if rng.random() < 0.3:
            a = a | (rng.getrandbits(20) << 12) | rng.getrandbits(2)
        await tb.write(a, rng.getrandbits(32))
        await tb.read(rng.choice(IDLE_ADDRS))
        await tb.idle(rng.randint(0, 3))
    await tb.write(0x1008 | 3, 0x2A5)
    await tb.read(A_CLKDIV)
    await tb.write(A_IE, 0x3F)
    await tb.idle(30)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_fifo_basic(dut):
    tb = await make(dut, 2)
    rng = tb.rng
    await tb.write(A_FIFOCTL, 0x00000302)
    await tb.write(A_IE, 0x3F)
    for _ in range(10):
        await tb.write(A_TX, rng.getrandbits(32))
        await tb.idle(1)
    await tb.read(A_TX)
    await tb.read(A_RX)
    await tb.read(A_RX)
    await tb.write(A_ERR, 0x04)
    await tb.idle(3)
    await tb.write(A_ERR, 0x08)
    await tb.idle(3)
    await tb.write(A_CTRL, 0x200)
    for _ in range(3):
        await tb.write(A_TX, rng.getrandbits(8))
    await tb.write(A_CTRL, 0x400)
    await tb.write(A_CTRL, 0x600)
    for _ in range(25):
        await tb.write(A_FIFOCTL, rng.getrandbits(20))
        if rng.random() < 0.6:
            await tb.write(A_TX, rng.getrandbits(8))
        else:
            await tb.write(A_CTRL, rng.choice([0x0, 0x200, 0x400]))
        if rng.random() < 0.3:
            await tb.write(A_RIS, rng.getrandbits(6))
        if rng.random() < 0.3:
            await tb.write(A_ERR, rng.getrandbits(6))
        if rng.random() < 0.3:
            await tb.write(A_IE, rng.getrandbits(6))
        await tb.idle(rng.randint(0, 3))
    await tb.idle(20)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_read_ops(dut):
    tb = await make(dut, 3)
    rng = tb.rng
    await tb.write(A_PTIME, 0)
    await tb.write(A_CTRL, 1)
    await tb.write(A_IE, 0x21)
    for i in range(32):
        cpol = (i >> 4) & 1
        div = (i >> 2) & 3
        sdly = i & 3
        await tb.write(A_CTRL, 1 | (cpol << 1))
        await tb.write(A_CLKDIV, div | (sdly << 8))
        await tb.write(A_CSTIME, rng.randint(0, 3) | (rng.randint(0, 3) << 8) | (rng.randint(0, 4) << 16))
        await tb.write(A_WRENOP, rng.getrandbits(8))
        await tb.write(A_FIFOCTL, rng.getrandbits(4) << 8)
        await tb.write(A_ADDR, rng.getrandbits(32))
        await tb.write(A_LEN, rng.randint(0, 4))
        cmd = mk(rng.getrandbits(8), i % 4, rng.choice([0, 0, 1, 2, 7, 15]), 0, 0,
                 1 if rng.random() < 0.3 else 0)
        await tb.write(A_CMD, cmd)
        if i % 7 == 3:
            await tb.idle(rng.randint(5, 40))
            await tb.write(A_ADDR, rng.getrandbits(32))
            await tb.write(A_LEN, rng.randint(0, 9))
        await tb.wait_idle(4000)
        await tb.drain_rx()
        await tb.write(A_RIS, 0x0D)
    # mode switch while idle and CLKDIV changes during a frame
    await tb.write(A_CTRL, 3)
    await tb.idle(3)
    await tb.write(A_CTRL, 1)
    await tb.write(A_LEN, 2)
    await tb.write(A_CMD, mk(0x0B, 2, 3, 0))
    await tb.idle(20)
    await tb.write(A_CLKDIV, 0x102)
    await tb.idle(30)
    await tb.write(A_CTRL, 3)
    await tb.idle(20)
    await tb.write(A_CSTIME, 0x00050302)
    await tb.wait_idle(4000)
    await tb.drain_rx()
    await tb.idle(10)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_write_ops(dut):
    tb = await make(dut, 4)
    m = tb.m
    rng = tb.rng
    await tb.write(A_PTIME, 0)
    await tb.write(A_CTRL, 1)
    await tb.write(A_IE, 0x13)
    for i in range(14):
        await tb.write(A_CTRL, 1 | ((i & 1) << 1))
        await tb.write(A_CLKDIV, rng.randint(0, 3) | (rng.randint(0, 3) << 8))
        await tb.write(A_CSTIME, rng.randint(0, 3) | (rng.randint(0, 3) << 8) | (rng.randint(0, 3) << 16))
        n = rng.randint(0, 8)
        for _ in range(n):
            await tb.write(A_TX, rng.getrandbits(8))
        await tb.write(A_FIFOCTL, (rng.randint(0, n) << 16) | rng.getrandbits(4) | (rng.getrandbits(4) << 8))
        await tb.write(A_ADDR, rng.getrandbits(32))
        await tb.write(A_LEN, n)
        await tb.write(A_CMD, mk(rng.getrandbits(8), i % 4, rng.choice([0, 0, 1, 4]), 1, 0, rng.getrandbits(1)))
        await tb.wait_idle(4000)
        await tb.write(A_CTRL, 0x201)
    # TXSTART above level: waits until enough bytes
    await tb.write(A_CLKDIV, 1)
    await tb.write(A_FIFOCTL, 4 << 16)
    await tb.write(A_TX, 0x11)
    await tb.write(A_TX, 0x22)
    await tb.write(A_LEN, 3)
    await tb.write(A_CMD, mk(0x02, 1, 0, 1))
    await tb.idle(20)
    await tb.write(A_TX, 0x33)
    await tb.idle(5)
    await tb.write(A_TX, 0x44)
    await tb.wait_idle(3000)
    await tb.write(A_CTRL, 0x201)
    # TX stall with wait
    await tb.write(A_FIFOCTL, 0)
    await tb.write(A_LEN, 6)
    await tb.write(A_TX, 0xA5)
    await tb.write(A_TX, 0x3C)
    await tb.write(A_CMD, mk(0x02, 1, 0, 1))
    await tb.wait_until(lambda: m.state == TXWAIT, 1000)
    await tb.idle(20)
    for _ in range(4):
        await tb.write(A_TX, rng.getrandbits(8))
        await tb.idle(rng.randint(0, 40))
    await tb.wait_idle(3000)
    # NOSTALL: TX underrun aborts
    await tb.write(A_CTRL, 5)
    await tb.write(A_LEN, 4)
    await tb.write(A_TX, 0x5A)
    await tb.write(A_CMD, mk(0x32, 0, 0, 1))
    await tb.wait_idle(3000)
    await tb.write(A_ERR, 0x3F)
    # TXUNDR set on the same edge as an ERRSTAT clear
    await tb.write(A_LEN, 3)
    await tb.write(A_TX, 0x81)
    await tb.write(A_CMD, mk(0x12, 0, 0, 1))
    await tb.wait_until(lambda: (m.state == HIGH and m.timer == 1 and m.bitcnt == 0
                                 and m.phase == 3 and not m.txq), 1000)
    await tb.write(A_ERR, 0x10)
    await tb.wait_idle(3000)
    await tb.write(A_ERR, 0x3F)
    await tb.write(A_CTRL, 1)
    # TX flush during op
    await tb.write(A_FIFOCTL, 5 << 16)
    for _ in range(5):
        await tb.write(A_TX, rng.getrandbits(8))
    await tb.write(A_LEN, 5)
    await tb.write(A_CMD, mk(0x02, 2, 2, 1))
    await tb.idle(60)
    await tb.write(A_CTRL, 0x201)
    await tb.idle(80)
    for _ in range(5):
        await tb.write(A_TX, rng.getrandbits(8))
        await tb.idle(rng.randint(0, 20))
    await tb.wait_idle(3000)
    await tb.write(A_CTRL, 0x201)
    # continuous pushes during a long write (TXOVF vs pop on same edge)
    await tb.write(A_FIFOCTL, 0)
    await tb.write(A_CLKDIV, 0)
    for _ in range(8):
        await tb.write(A_TX, rng.getrandbits(8))
    await tb.write(A_LEN, 40)
    await tb.write(A_CMD, mk(0x02, 1, 0, 1))
    n = 0
    while m.seq and n < 600:
        await tb.write(A_TX, rng.getrandbits(8))
        if rng.random() < 0.3:
            await tb.idle(1)
        n += 1
    await tb.wait_idle(3000)
    await tb.idle(10)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_rx_ops(dut):
    tb = await make(dut, 5)
    m = tb.m
    rng = tb.rng
    await tb.write(A_PTIME, 0)
    await tb.write(A_CTRL, 1)
    await tb.write(A_IE, 0x23)
    await tb.write(A_FIFOCTL, 0x500)
    await tb.write(A_CLKDIV, 1 | (2 << 8))
    await tb.write(A_LEN, 11)
    await tb.write(A_CMD, mk(0x03, 1, 0, 0))
    await tb.wait_until(lambda: m.state == RXWAIT, 3000)
    await tb.idle(10)
    for _ in range(3):
        await tb.read(A_RX)
        await tb.idle(rng.randint(0, 30))
    await tb.wait_idle(3000)
    await tb.drain_rx()
    # RX flush mid-op
    await tb.write(A_CLKDIV, 2 | (3 << 8))
    await tb.write(A_LEN, 10)
    await tb.write(A_CMD, mk(0x0B, 1, 8, 0))
    await tb.wait_until(lambda: m.state == RXWAIT, 3000)
    await tb.idle(4)
    await tb.write(A_CTRL, 0x401)
    await tb.wait_idle(3000)
    await tb.drain_rx()
    # RX flush on store edges
    await tb.write(A_CLKDIV, 0 | (3 << 8))
    await tb.write(A_LEN, 12)
    await tb.write(A_CMD, mk(0x03, 0, 0, 0))
    n = 0
    while m.seq and n < 200:
        await tb.write(A_CTRL, 0x401)
        if rng.random() < 0.3:
            await tb.idle(1)
        n += 1
    await tb.wait_idle(3000)
    await tb.drain_rx()
    # NOSTALL: RX overrun
    await tb.write(A_CTRL, 5)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_LEN, 10)
    await tb.write(A_CMD, mk(0x03, 2, 0, 0))
    await tb.wait_idle(3000)
    await tb.drain_rx()
    await tb.write(A_ERR, 0x3F)
    await tb.write(A_CTRL, 1)
    # continuous RXDATA reads (RXUNF vs store on same edge)
    await tb.write(A_CLKDIV, 0 | (1 << 8))
    await tb.write(A_LEN, 30)
    await tb.write(A_CMD, mk(0x03, 1, 0, 0))
    n = 0
    while m.seq and n < 600:
        await tb.read(A_RX)
        if rng.random() < 0.3:
            await tb.idle(1)
        n += 1
    await tb.wait_idle(3000)
    await tb.drain_rx()
    await tb.write(A_ERR, 0x3F)
    await tb.idle(10)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_poll(dut):
    tb = await make(dut, 6)
    m = tb.m
    rng = tb.rng
    await tb.write(A_PTIME, 0)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 1)
    await tb.write(A_CSTIME, 0x00020101)
    await tb.write(A_IE, 0x0D)
    await tb.write(A_ADDR, 0x123456)
    await tb.write(A_LEN, 0)
    # done after 3 busy polls
    tb.miso_fn = lambda: 1 if m.pcount < 3 else 0
    await tb.write(A_PCFG, 0x05 | (2 << 16))
    await tb.write(A_CMD, mk(0x20, 1, 0, 1, 1, 1))
    await tb.wait_idle(4000)
    # timeout, TOSEL = 0
    tb.miso_fn = lambda: 1
    await tb.write(A_PTIME, 1 | (40 << 16))
    await tb.write(A_PCFG, 0x05 | (7 << 8) | (3 << 16))
    await tb.write(A_CMD, mk(0x20, 1, 0, 1, 1, 1))
    await tb.wait_idle(4000)
    # timeout, TOSEL = 1
    await tb.write(A_PTIME, 2 | (1 << 8) | (3 << 16))
    await tb.write(A_PCFG, 0x70 | (4 << 8) | (1 << 16))
    await tb.write(A_CMD, mk(0x06, 0, 0, 0, 1, 0))
    await tb.wait_idle(4000)
    await tb.write(A_RIS, 0xFF)
    # randomized polls
    tb.miso_fn = None
    for _ in range(8):
        await tb.write(A_PTIME, rng.randint(0, 3) | (rng.getrandbits(1) << 8) | (rng.randint(0, 30) << 16))
        await tb.write(A_PCFG, rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.randint(0, 5) << 16))
        await tb.write(A_CSTIME, rng.randint(0, 2) | (rng.randint(0, 2) << 8) | (rng.randint(0, 4) << 16))
        await tb.write(A_CLKDIV, rng.randint(0, 2) | (rng.randint(0, 3) << 8))
        dr = rng.getrandbits(1)
        ln = rng.randint(0, 2)
        await tb.write(A_LEN, ln)
        if dr:
            for _ in range(ln):
                await tb.write(A_TX, rng.getrandbits(8))
        await tb.write(A_CMD, mk(rng.getrandbits(8), rng.randint(0, 3), rng.randint(0, 3), dr, 1, rng.getrandbits(1)))
        await tb.wait_idle(5000)
        await tb.drain_rx()
        await tb.write(A_CTRL, 0x201)
    # not armed: endless polling, aborted by wait_idle
    tb.miso_fn = lambda: 1
    await tb.write(A_CLKDIV, 1)
    await tb.write(A_LEN, 0)
    await tb.write(A_PTIME, 0)
    await tb.write(A_PCFG, 0x05 | (1 << 16))
    await tb.write(A_CMD, mk(0x02, 0, 0, 1, 1, 0))
    await tb.wait_idle(700)
    # abort in PWAIT
    await tb.write(A_PTIME, 3)
    await tb.write(A_PCFG, 0x05 | (100 << 16))
    await tb.write(A_CMD, mk(0x02, 0, 0, 1, 1, 0))
    await tb.wait_until(lambda: m.seq == 3, 1000)
    await tb.idle(7)
    await tb.write(A_CTRL, 0x101)
    await tb.wait_idle(2000)
    # abort during a poll frame
    await tb.write(A_PTIME, 0)
    await tb.write(A_PCFG, 0x05)
    await tb.write(A_CMD, mk(0x02, 0, 0, 1, 1, 0))
    await tb.wait_until(lambda: m.seq == 4 and m.state == LOW, 2000)
    await tb.write(A_CTRL, 0x101)
    await tb.wait_idle(2000)
    # EN cleared during PWAIT
    await tb.write(A_PTIME, 1 | (50 << 16))
    await tb.write(A_PCFG, 0x05 | (10 << 16))
    await tb.write(A_CMD, mk(0x02, 0, 0, 1, 1, 0))
    await tb.wait_until(lambda: m.seq == 3, 1000)
    await tb.idle(3)
    await tb.write(A_CTRL, 0)
    await tb.idle(40)
    await tb.write(A_CMD, mk(0x01))
    await tb.write(A_CTRL, 1)
    await tb.idle(30)
    tb.miso_fn = lambda: 0
    await tb.wait_idle(3000)
    # COUNT saturation
    tb.miso_fn = lambda: 1
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_CSTIME, 0)
    await tb.write(A_PTIME, 0)
    await tb.write(A_PCFG, 0x05)
    await tb.write(A_CMD, mk(0x02, 0, 0, 1, 1, 0))
    await tb.wait_until(lambda: m.pcount >= 255, 12000)
    await tb.idle(120)
    tb.miso_fn = lambda: 0
    await tb.wait_idle(2000)
    await tb.write(A_LEN, 1)
    await tb.write(A_CMD, mk(0x9F))
    await tb.wait_idle(2000)
    await tb.drain_rx()
    await tb.idle(10)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_abort(dut):
    tb = await make(dut, 7)
    m = tb.m
    rng = tb.rng
    await tb.write(A_PTIME, 1)
    await tb.write(A_CTRL, 1)
    await tb.write(A_CLKDIV, 0)
    await tb.write(A_IE, 0x08)
    await tb.write(A_PCFG, 0x05 | (3 << 16))
    await tb.write(A_CTRL, 0x101)  # abort while idle: no effect
    await tb.idle(3)
    for d in range(0, 150, 3):
        await tb.write(A_CSTIME, (d % 3) | (((d // 3) % 3) << 8) | (((d // 9) % 4) << 16))
        await tb.write(A_LEN, 2)
        await tb.write(A_ADDR, rng.getrandbits(32))
        cmd = mk(0x0B, 1, 2, 0, 1 if d % 2 == 0 else 0, 1)
        await tb.write(A_CMD, cmd)
        await tb.idle(d)
        await tb.write(A_CTRL, 0x101)
        await tb.wait_idle(2000)
        await tb.drain_rx()
    # abort while waiting for start level
    await tb.write(A_FIFOCTL, 5 << 16)
    await tb.write(A_TX, 0x77)
    await tb.write(A_LEN, 3)
    await tb.write(A_CMD, mk(0x02, 1, 0, 1))
    await tb.idle(10)
    await tb.write(A_CTRL, 0x101)
    await tb.wait_idle(2000)
    # abort in TXWAIT
    await tb.write(A_FIFOCTL, 0)
    await tb.write(A_CMD, mk(0x02, 1, 0, 1))
    await tb.wait_until(lambda: m.state == TXWAIT, 2000)
    await tb.idle(20)
    await tb.write(A_CTRL, 0x101)
    await tb.wait_idle(2000)
    await tb.write(A_CTRL, 0x201)
    # abort in RXWAIT
    await tb.write(A_LEN, 10)
    await tb.write(A_CMD, mk(0x03, 1, 0, 0))
    await tb.wait_until(lambda: m.state == RXWAIT, 3000)
    await tb.idle(5)
    await tb.write(A_CTRL, 0x101)
    await tb.wait_idle(2000)
    await tb.drain_rx()
    # abort during deselect gap
    await tb.write(A_CSTIME, 0x00320101)
    await tb.write(A_LEN, 0)
    await tb.write(A_CMD, mk(0x02, 0, 0, 1, 0, 1))
    await tb.wait_until(lambda: m.seq == 2 and m.desel > 0, 2000)
    await tb.idle(5)
    await tb.write(A_CTRL, 0x101)
    await tb.wait_idle(2000)
    await tb.idle(60)
    # abort with RIS clear on the sticky set edge
    await tb.write(A_CSTIME, 0x00010101)
    await tb.write(A_CMD, mk(0x02, 0, 0, 1))
    await tb.wait_until(lambda: m.seq == 2 and m.state == SETUP, 2000)
    await tb.write(A_CTRL, 0x101)
    await tb.idle(2)
    await tb.write(A_RIS, 0x08)
    await tb.wait_idle(2000)
    await tb.idle(10)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_busy_irq(dut):
    tb = await make(dut, 8)
    m = tb.m
    rng = tb.rng
    await tb.write(A_PTIME, 0)
    await tb.write(A_CTRL, 1)
    await tb.write(A_IE, 0x3F)
    await tb.write(A_FIFOCTL, 0x0F0F)
    await tb.write(A_CLKDIV, 3)
    await tb.write(A_LEN, 3)
    await tb.write(A_CMD, mk(0x03, 1, 0, 0))
    await tb.idle(10)
    await tb.write(A_LEN, 1)
    await tb.write(A_CMD, mk(0x9F))
    await tb.idle(5)
    await tb.write(A_CTRL, 0)
    await tb.write(A_CMD, mk(0x9F))
    await tb.idle(5)
    await tb.write(A_CTRL, 1)
    await tb.wait_idle(3000)
    await tb.write(A_ERR, 0x1)
    await tb.idle(2)
    await tb.write(A_ERR, 0x2)
    await tb.write(A_RIS, 0x3F)
    await tb.drain_rx()
    # RIS clear on the edge where DONE is set
    await tb.write(A_LEN, 0)
    await tb.write(A_CMD, mk(0x06))
    await tb.wait_until(lambda: m.state == HOLD and m.timer == 0 and m.seq == 2, 2000)
    await tb.write(A_RIS, 0x01)
    await tb.idle(5)
    await tb.write(A_RIS, 0x01)
    for ie in (0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x00, 0x3F):
        await tb.write(A_IE, ie)
        await tb.write(A_FIFOCTL, rng.getrandbits(20) & 0x000F0F0F & ~(0xF << 16))
        await tb.write(A_LEN, rng.randint(0, 2))
        await tb.write(A_CMD, mk(rng.getrandbits(8), 0, 0, 0))
        await tb.idle(rng.randint(0, 20))
        if rng.random() < 0.5:
            await tb.write(A_CTRL, 0x101)
        await tb.wait_idle(2000)
        await tb.drain_rx()
        await tb.read(A_RX)
        await tb.idle(3)
        await tb.write(A_ERR, 0x3F)
        await tb.write(A_RIS, 0x0D)
    await tb.idle(10)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_async_reset(dut):
    tb = await make(dut, 9)
    m = tb.m
    rng = tb.rng
    for k in range(4):
        await tb.write(A_PTIME, 2 | (9 << 16))
        await tb.write(A_CTRL, 1 | ((k & 1) << 1))
        await tb.write(A_CLKDIV, 1 | (1 << 8))
        await tb.write(A_IE, 0x3F)
        await tb.write(A_FIFOCTL, 0x0302)
        await tb.write(A_PCFG, 0x05 | (2 << 16))
        for _ in range(3):
            await tb.write(A_TX, rng.getrandbits(8))
        await tb.write(A_LEN, 3)
        await tb.write(A_CMD, mk(0x02, 1, 1, k & 1, 1, 1))
        await tb.idle(20 + 37 * k)
        await tb.async_reset(2 + k)
        await tb.idle(30)
        for a in ALL_OFFS:
            await tb.read(a)
    await tb.write(A_PTIME, 0)
    await tb.write(A_CTRL, 1)
    await tb.write(A_LEN, 2)
    await tb.write(A_CMD, mk(0x03, 1, 0, 0))
    await tb.wait_idle(3000)
    await tb.drain_rx()
    await tb.idle(10)


async def random_traffic(tb, ncyc):
    rng = tb.rng
    m = tb.m

    def alias(a):
        if rng.random() < 0.3:
            return a | (rng.getrandbits(20) << 12) | rng.getrandbits(2)
        return a

    await tb.write(A_PTIME, rng.randint(0, 3) | (rng.getrandbits(1) << 8) | (rng.randint(0, 25) << 16))
    await tb.write(A_PCFG, rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.randint(0, 4) << 16))
    await tb.write(A_CLKDIV, rng.randint(0, 2) | (rng.randint(0, 3) << 8))
    await tb.write(A_CSTIME, rng.randint(0, 2) | (rng.randint(0, 2) << 8) | (rng.randint(0, 3) << 16))
    await tb.write(A_IE, rng.getrandbits(6))
    await tb.write(A_CTRL, 1)
    t0 = tb.ncyc
    last_idle = tb.ncyc
    while tb.ncyc - t0 < ncyc:
        if m.seq == 0:
            last_idle = tb.ncyc
        elif tb.ncyc - last_idle > 3000:
            await tb.write(A_CTRL, tb.ctrl_bits() | 0x100)
            last_idle = tb.ncyc
        r = rng.random()
        if r < 0.10:
            await tb.write(alias(A_LEN), rng.randint(0, 10))
            if rng.random() < 0.5:
                await tb.write(alias(A_ADDR), rng.getrandbits(32))
            cmd = rng.getrandbits(17)
            if rng.random() < 0.5:
                cmd = (cmd & ~(0xF << 10)) | (rng.randint(0, 3) << 10)
            await tb.write(alias(A_CMD), cmd)
        elif r < 0.25:
            await tb.write(alias(A_TX), rng.getrandbits(32))
        elif r < 0.33:
            await tb.read(alias(A_RX))
        elif r < 0.37:
            v = 1 if rng.random() < 0.9 else 0
            v |= rng.getrandbits(1) << 1
            if rng.random() < 0.2:
                v |= 4
            if rng.random() < 0.15:
                v |= 0x100
            if rng.random() < 0.1:
                v |= 0x200
            if rng.random() < 0.1:
                v |= 0x400
            await tb.write(alias(A_CTRL), v | (rng.getrandbits(16) << 16) & 0xFFFF0000)
        elif r < 0.45:
            c = rng.randint(0, 8)
            if c == 0:
                await tb.write(A_CLKDIV, rng.randint(0, 2) | (rng.randint(0, 3) << 8))
            elif c == 1:
                await tb.write(A_CSTIME, rng.randint(0, 3) | (rng.randint(0, 3) << 8) | (rng.randint(0, 5) << 16))
            elif c == 2:
                await tb.write(A_FIFOCTL, rng.getrandbits(4) | (rng.getrandbits(4) << 8) | (rng.randint(0, 9) << 16))
            elif c == 3:
                await tb.write(A_PCFG, rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.randint(0, 4) << 16))
            elif c == 4:
                await tb.write(A_PTIME, rng.randint(0, 3) | (rng.getrandbits(1) << 8) | (rng.randint(0, 15) << 16))
            elif c == 5:
                await tb.write(A_WRENOP, rng.getrandbits(8))
            elif c == 6:
                await tb.write(A_IE, rng.getrandbits(6))
            elif c == 7:
                await tb.write(A_ERR, rng.getrandbits(6))
            else:
                await tb.write(A_RIS, rng.getrandbits(6))
        elif r < 0.52:
            await tb.read(rng.choice(IDLE_ADDRS))
        else:
            await tb.idle(rng.randint(1, 12))
    await tb.wait_idle(3000)
    await tb.idle(10)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_random_a(dut):
    tb = await make(dut, 11)
    await random_traffic(tb, 9000)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_random_b(dut):
    tb = await make(dut, 12)
    await random_traffic(tb, 9000)
