import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

IDLE, SETUP, LOW, HIGH, TXWAIT, RXWAIT, HOLD = 0, 1, 2, 3, 4, 5, 6

MAPPED = [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24,
          0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48]
UNMAPPED = [0x4C, 0x50, 0x80, 0x100, 0x404, 0x7FC, 0x800, 0xFFC]


class Model:
    """Cycle-accurate reference model written from the specification."""

    def reset(m):
        m.en = 0
        m.cpol = 0
        m.nostall = 0
        m.clkdiv = 3
        m.cstime = 0x030101
        m.cmd = 0
        m.addr = 0
        m.lenr = 0
        m.fifoctl = 0
        m.pollcfg = 0x100005
        m.polltime = 0xF
        m.wrenop = 6
        m.ie = 0
        m.err = 0
        m.sticky = 0
        m.pend = 0
        m.tx = []
        m.rx = []
        m.seq = 0
        m.abortp = 0
        m.cmd_addr = 0
        m.cmd_len = 0
        m.state = 0
        m.ptimer = 0
        m.bitcnt = 0
        m.phase = 0
        m.remain = 0
        m.desel = 0
        m.cs_n = 1
        m.actpol = 0
        m.fop = 0
        m.ftype = 0
        m.txbyte = 0
        m.s1 = 0
        m.s2 = 0
        m.rxsr = 0
        m.hist = [False, False, False, False]
        m.pcnt = 0
        m.interval = 0
        m.tocnt = 0
        m.armed = 0
        m.pstat = 0
        m.pcount = 0
        m.irq = 0

    def ris(m):
        v = m.sticky
        if m.err:
            v |= 0x02
        if len(m.tx) <= (m.fifoctl & 0xF):
            v |= 0x10
        if len(m.rx) > ((m.fifoctl >> 8) & 0xF):
            v |= 0x20
        return v

    def status(m):
        txl = len(m.tx)
        rxl = len(m.rx)
        v = 1 if m.seq != 0 else 0
        v |= (1 - m.cs_n) << 1
        v |= (1 if m.desel != 0 else 0) << 2
        v |= m.abortp << 3
        v |= m.seq << 4
        v |= (1 if (m.armed and m.tocnt == 0) else 0) << 7
        v |= m.state << 8
        v |= m.phase << 12
        v |= txl << 16
        v |= rxl << 20
        v |= (1 if txl == 0 else 0) << 24
        v |= (1 if txl == 8 else 0) << 25
        v |= (1 if rxl == 0 else 0) << 26
        v |= (1 if rxl == 8 else 0) << 27
        return v

    def read(m, paddr):
        i = (paddr >> 2) & 0x3FF
        if i == 0:
            return m.en | (m.cpol << 1) | (m.nostall << 2)
        if i == 1:
            return m.status()
        if i == 2:
            return m.clkdiv
        if i == 3:
            return m.cstime
        if i == 4:
            return m.cmd
        if i == 5:
            return m.addr
        if i == 6:
            return m.lenr
        if i == 7:
            return m.remain
        if i == 8:
            return 0
        if i == 9:
            return m.rx[0] if m.rx else 0
        if i == 10:
            return m.fifoctl
        if i == 11:
            return m.err
        if i == 12:
            return m.pollcfg
        if i == 13:
            return m.polltime
        if i == 14:
            return (m.tocnt << 16) | (m.pcount << 8) | m.pstat
        if i == 15:
            return m.wrenop
        if i == 16:
            return m.ie
        if i == 17:
            return m.ris()
        if i == 18:
            return m.ris() & m.ie
        return 0

    def sck(m):
        if m.state == HIGH:
            return 1
        if m.state == LOW:
            return 0
        return m.actpol

    def mosi(m):
        if m.state == LOW or m.state == HIGH:
            if m.phase == 0:
                return (m.fop >> m.bitcnt) & 1
            if m.phase == 1:
                return (m.cmd_addr >> m.bitcnt) & 1
            if m.phase == 3 and m.ftype == 2 and ((m.cmd >> 14) & 1):
                return (m.txbyte >> m.bitcnt) & 1
        return 0

    def step(m, psel, pen, pwrite, paddr, pwdata, miso):
        idx = (paddr >> 2) & 0x3FF
        wr = bool(psel and pen and pwrite)
        rdx = bool(psel and pen and not pwrite)

        def W(i):
            return wr and idx == i

        # ---- pre-edge values
        en, cpol, nostall = m.en, m.cpol, m.nostall
        clkdiv, cstime, cmd = m.clkdiv, m.cstime, m.cmd
        fifoctl, pollcfg, polltime, wrenop, ie = m.fifoctl, m.pollcfg, m.polltime, m.wrenop, m.ie
        seq, abortp, state, ptimer = m.seq, m.abortp, m.state, m.ptimer
        bitcnt, phase, remain, desel = m.bitcnt, m.phase, m.remain, m.desel
        cs_n, rxsr, s1, s2 = m.cs_n, m.rxsr, m.s1, m.s2
        interval, tocnt, armed, pcnt = m.interval, m.tocnt, m.armed, m.pcnt
        cmd_len, pcount, pend = m.cmd_len, m.pcount, m.pend
        addr_r, len_r, err, sticky = m.addr, m.lenr, m.err, m.sticky
        txlvl = len(m.tx)
        rxlvl = len(m.rx)
        tx0 = m.tx[0] if txlvl else 0
        texp = bool(armed and tocnt == 0)
        tick = bool(en and pcnt == 0)
        ris_pre = m.ris()

        div = clkdiv & 0xFF
        sdly = (clkdiv >> 8) & 3
        t_setup = cstime & 0xF
        t_hold = (cstime >> 8) & 0xF
        t_desel = (cstime >> 16) & 0xFF
        c_op = cmd & 0xFF
        alen = (cmd >> 8) & 3
        dummy = (cmd >> 10) & 0xF
        cdir = (cmd >> 14) & 1
        cpoll = (cmd >> 15) & 1
        txstart = (fifoctl >> 16) & 0xF
        is_cmd = seq == 2
        is_poll = seq == 4

        ev = {"pop": False, "push": None, "txstall": False, "rxstall": False,
              "strobe": False, "fend": False}

        def start_bit():
            m.state = LOW
            m.ptimer = div

        def enter_hold():
            m.state = HOLD
            m.ptimer = t_hold

        def fetch():
            if txlvl > 0:
                ev["pop"] = True
                m.txbyte = tx0
                m.bitcnt = 7
                start_bit()
            else:
                m.state = TXWAIT
                ev["txstall"] = True

        def store():
            if is_poll:
                m.remain = (remain - 1) & 0xFFFF
                enter_hold()
            else:
                if rxlvl < 8:
                    ev["push"] = rxsr
                    m.remain = (remain - 1) & 0xFFFF
                    if remain == 1:
                        enter_hold()
                    else:
                        m.bitcnt = 7
                        start_bit()
                else:
                    m.state = RXWAIT
                    ev["rxstall"] = True

        def data_follows():
            m.phase = 3
            if is_cmd and cdir:
                fetch()
            else:
                m.bitcnt = 7
                start_bit()

        def dummy_follows():
            m.phase = 2
            m.bitcnt = dummy - 1
            start_bit()

        has_dummy = is_cmd and dummy != 0

        # ---- frame engine
        if state == IDLE:
            req = seq in (1, 2, 4)
            lvl_ok = True
            if seq == 2 and cdir and cmd_len != 0:
                lvl_ok = txlvl >= txstart
            if req and not abortp and desel == 0 and lvl_ok:
                m.cs_n = 0
                m.state = SETUP
                m.ptimer = t_setup
                m.phase = 0
                m.bitcnt = 7
                m.ftype = seq
                if seq == 1:
                    m.remain = 0
                    m.fop = wrenop
                elif seq == 2:
                    m.remain = cmd_len
                    m.fop = c_op
                else:
                    m.remain = 1
                    m.fop = pollcfg & 0xFF
        elif state == SETUP:
            if abortp:
                enter_hold()
            elif ptimer == 0:
                start_bit()
            else:
                m.ptimer = ptimer - 1
        elif state == LOW:
            if ptimer == 0:
                m.state = HIGH
                m.ptimer = div
                ev["strobe"] = True
            else:
                m.ptimer = ptimer - 1
        elif state == HIGH:
            if ptimer != 0:
                m.ptimer = ptimer - 1
            elif abortp:
                enter_hold()
            elif bitcnt != 0:
                m.bitcnt = bitcnt - 1
                start_bit()
            else:
                if phase == 0:
                    if is_cmd and alen in (1, 2):
                        m.phase = 1
                        m.bitcnt = 23 if alen == 1 else 31
                        start_bit()
                    elif has_dummy:
                        dummy_follows()
                    elif remain != 0:
                        data_follows()
                    else:
                        enter_hold()
                elif phase == 1:
                    if has_dummy:
                        dummy_follows()
                    elif remain != 0:
                        data_follows()
                    else:
                        enter_hold()
                elif phase == 2:
                    if remain != 0:
                        data_follows()
                    else:
                        enter_hold()
                else:
                    if is_cmd and cdir:
                        m.remain = (remain - 1) & 0xFFFF
                        if remain == 1:
                            enter_hold()
                        else:
                            fetch()
                    else:
                        store()
        elif state == TXWAIT:
            if abortp:
                enter_hold()
            else:
                fetch()
        elif state == RXWAIT:
            if abortp:
                enter_hold()
            else:
                store()
        else:  # HOLD
            if ptimer == 0:
                m.cs_n = 1
                m.state = IDLE
                ev["fend"] = True
            else:
                m.ptimer = ptimer - 1

        fend = ev["fend"]
        if fend:
            m.desel = t_desel
        elif desel != 0:
            m.desel = desel - 1

        # ---- poll timers (defaults; sequencer loads override below)
        if (not en) or pcnt == 0:
            m.pcnt = polltime & 0xFF
        else:
            m.pcnt = pcnt - 1
        if tick and seq == 3 and interval != 0:
            m.interval = interval - 1
        tosel = (polltime >> 8) & 1
        if tosel == 0 and tick and seq in (3, 4) and tocnt != 0:
            m.tocnt = tocnt - 1

        # ---- sequencer
        errset = 0
        end = 0
        p_interval = (pollcfg >> 16) & 0xFF
        if seq == 0:
            if W(4) and en:
                m.cmd = pwdata & 0x1FFFF
                m.cmd_addr = addr_r
                m.cmd_len = len_r
                m.pcount = 0
                m.seq = 1 if (pwdata >> 16) & 1 else 2
        elif seq == 3:
            if abortp:
                end = 8
            elif texp:
                end = 4
            elif interval == 0:
                m.seq = 4
        else:
            if fend:
                if abortp:
                    end = 8
                elif seq == 1:
                    m.seq = 2
                elif seq == 2:
                    if cpoll:
                        m.seq = 3
                        m.interval = p_interval
                        m.tocnt = (polltime >> 16) & 0xFFFF
                        m.armed = 1 if m.tocnt != 0 else 0
                    else:
                        end = 1
                else:
                    m.pstat = rxsr
                    if pcount != 255:
                        m.pcount = pcount + 1
                    if tosel == 1 and tocnt != 0:
                        m.tocnt = tocnt - 1
                    pbit = (pollcfg >> 8) & 7
                    if ((rxsr >> pbit) & 1) == 0:
                        end = 1
                    elif texp:
                        end = 4
                    else:
                        m.seq = 3
                        m.interval = p_interval
            elif abortp and state == IDLE:
                end = 8

        if W(4):
            if seq != 0:
                errset |= 1
            if not en:
                errset |= 2

        # ---- abort pending
        na = abortp
        if W(0) and ((pwdata >> 8) & 1) and seq != 0:
            na = 1
        if ev["txstall"] and nostall:
            na = 1
            errset |= 0x10
        if ev["rxstall"] and nostall:
            na = 1
            errset |= 0x20
        if end:
            na = 0
            m.seq = 0
        m.abortp = na
        m.pend = end

        # ---- TX FIFO
        ntx = list(m.tx)
        if ev["pop"]:
            ntx.pop(0)
        if W(8):
            if txlvl == 8:
                errset |= 4
            else:
                ntx.append(pwdata & 0xFF)
        if W(0) and ((pwdata >> 9) & 1):
            ntx = []
        m.tx = ntx

        # ---- RX FIFO
        nrx = list(m.rx)
        if rdx and idx == 9:
            if rxlvl == 0:
                errset |= 8
            else:
                nrx.pop(0)
        if ev["push"] is not None:
            nrx.append(ev["push"])
        if W(0) and ((pwdata >> 10) & 1):
            nrx = []
        m.rx = nrx

        # ---- error flags / interrupts
        clr = (pwdata & 0x3F) if W(11) else 0
        m.err = (err & ~clr & 0x3F) | errset
        sclr = (pwdata & 0x0D) if W(17) else 0
        m.sticky = (sticky & ~sclr & 0x0D) | pend
        m.irq = 1 if (ris_pre & ie) else 0

        # ---- receive path
        hist = [ev["strobe"], m.hist[0], m.hist[1], m.hist[2]]
        if hist[sdly]:
            m.rxsr = ((rxsr << 1) | s2) & 0xFF
        m.hist = hist
        m.s2 = s1
        m.s1 = miso

        # ---- active polarity
        if cs_n == 1:
            m.actpol = cpol

        # ---- plain register writes
        if W(0):
            m.en = pwdata & 1
            m.cpol = (pwdata >> 1) & 1
            m.nostall = (pwdata >> 2) & 1
        if W(2):
            m.clkdiv = pwdata & 0x3FF
        if W(3):
            m.cstime = pwdata & 0xFF0F0F
        if W(5):
            m.addr = pwdata & 0xFFFFFFFF
        if W(6):
            m.lenr = pwdata & 0xFFFF
        if W(10):
            m.fifoctl = pwdata & 0xF0F0F
        if W(12):
            m.pollcfg = pwdata & 0xFF07FF
        if W(13):
            m.polltime = pwdata & 0xFFFF01FF
        if W(15):
            m.wrenop = pwdata & 0xFF
        if W(16):
            m.ie = pwdata & 0x3F


BASE = dict(div=2, setup=2, hold=2, desel=4, lenmax=6, presc=2, interval=3, timeout=5,
            p_poll=0.3, p_wren=0.3, p_nostall=0.2, p_dir=0.5, maxc=500,
            w_abort=0.3, w_idle=50, w_tx=10, w_rx=10, misow=[3, 2, 1, 1, 2],
            dummy_full=0.3)


def prof(**kw):
    p = dict(BASE)
    p.update(kw)
    return p


async def init(dut):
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


class Env:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.ncyc = 0
        self.miso_mode = 0
        self.miso = 0
        self.miso_hold = 0

    # ------------------------------------------------------------ basics
    def next_miso(self):
        rng = self.rng
        mode = self.miso_mode
        if mode == 0:
            return rng.getrandbits(1)
        if mode == 1:
            if self.miso_hold == 0:
                self.miso = rng.getrandbits(1)
                self.miso_hold = rng.randint(1, 8)
            self.miso_hold -= 1
            return self.miso
        if mode == 2:
            return 1
        if mode == 3:
            return 0
        return 1 if rng.random() < 0.9 else 0

    def idle_addr(self):
        rng = self.rng
        r = rng.random()
        if r < 0.45:
            a = 0x04
        elif r < 0.93:
            a = rng.choice(MAPPED)
        else:
            a = rng.choice(UNMAPPED)
        if rng.random() < 0.3:
            a |= (rng.getrandbits(20) << 12) | rng.getrandbits(2)
        return a

    def check(self, paddr):
        d = self.dut
        m = self.m
        got = (int(d.cs_n_o.value), int(d.sck_o.value), int(d.mosi_o.value),
               int(d.IRQ.value), int(d.PREADY.value), int(d.PRDATA.value))
        exp = (m.cs_n, m.sck(), m.mosi(), m.irq, 1, m.read(paddr))
        assert got == exp, (
            f"cycle {self.ncyc}: (cs_n,sck,mosi,irq,pready,prdata@{paddr:#x}) "
            f"got {got[:5]} {got[5]:#010x} expected {exp[:5]} {exp[5]:#010x}")

    async def cyc(self, psel=0, pen=0, pwrite=0, paddr=None, pwdata=0):
        d = self.dut
        rng = self.rng
        if paddr is None:
            paddr = self.idle_addr()
            r = rng.random()
            if r < 0.12:
                pen = rng.getrandbits(1)
                pwrite = rng.getrandbits(1)
                pwdata = rng.getrandbits(32)
            elif r < 0.17:
                psel = 1
                pwrite = rng.getrandbits(1)
                pwdata = rng.getrandbits(32)
        miso = self.next_miso()
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwrite
        d.PADDR.value = paddr
        d.PWDATA.value = pwdata
        d.miso_i.value = miso
        await RisingEdge(d.PCLK)
        self.m.step(psel, pen, pwrite, paddr, pwdata, miso)
        await FallingEdge(d.PCLK)
        self.ncyc += 1
        self.check(paddr)

    async def wr(self, addr, data, fast=False):
        if not fast:
            await self.cyc(1, 0, 1, addr, data)
        await self.cyc(1, 1, 1, addr, data)

    async def rd(self, addr, fast=False):
        if not fast:
            await self.cyc(1, 0, 0, addr, 0)
        await self.cyc(1, 1, 0, addr, 0)

    def ctrl_bits(self):
        m = self.m
        return m.en | (m.cpol << 1) | (m.nostall << 2)

    def junk(self, val, mask):
        if self.rng.random() < 0.5:
            return val | (self.rng.getrandbits(32) & ~mask & 0xFFFFFFFF)
        return val

    async def wait_idle(self, extra=6):
        m = self.m
        n = 0
        while m.seq != 0 and n < 8000:
            if n == 700 or n == 4000:
                await self.wr(0x00, self.ctrl_bits() | 0x100)
            else:
                await self.cyc()
            n += 1
        for _ in range(extra):
            await self.cyc()

    # ------------------------------------------------------------ directed op
    async def op(self, cmd, addr=0, length=0, tx=(), maxc=3000, rxp=0.2, txp=0.0,
                 abort_at=None):
        m = self.m
        rng = self.rng
        await self.wr(0x14, addr)
        await self.wr(0x18, length)
        for b in tx:
            await self.wr(0x20, b)
        await self.wr(0x10, cmd)
        c0 = self.ncyc
        while m.seq != 0 or m.pend:
            n = self.ncyc - c0
            if n > maxc:
                break
            if abort_at is not None and n >= abort_at:
                await self.wr(0x00, self.ctrl_bits() | 0x100)
                abort_at = None
                continue
            r = rng.random()
            if r < rxp and len(m.rx) > 0:
                await self.rd(0x24)
            elif r < rxp + txp and len(m.tx) < 8:
                await self.wr(0x20, rng.getrandbits(8))
            else:
                await self.cyc()
        await self.wait_idle()

    async def drain(self):
        n = 0
        while len(self.m.rx) > 0 and n < 12:
            await self.rd(0x24)
            n += 1

    # ------------------------------------------------------------ random generators
    def g_clkdiv(self, p, keep_sdly):
        rng = self.rng
        div = rng.randint(0, p["div"])
        if keep_sdly:
            sd = (self.m.clkdiv >> 8) & 3
        else:
            sd = rng.randint(0, 3)
        return div | (sd << 8)

    def g_cstime(self, p):
        rng = self.rng
        return (rng.randint(0, p["setup"]) | (rng.randint(0, p["hold"]) << 8)
                | (rng.randint(0, p["desel"]) << 16))

    def g_fifoctl(self):
        rng = self.rng
        txthr = rng.choice([0, 0, 1, 2, 3, 4, 5, 7, 8, 9, 15])
        rxthr = rng.choice([0, 0, 1, 2, 3, 4, 5, 7, 8, 9, 15])
        txstart = rng.choice([0, 0, 0, 0, 1, 1, 2, 3, 4, 8, 9])
        return txthr | (rxthr << 8) | (txstart << 16)

    def g_pollcfg(self, p):
        rng = self.rng
        return rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.randint(0, p["interval"]) << 16)

    def g_polltime(self, p):
        rng = self.rng
        to = 0 if rng.random() < 0.2 else rng.randint(1, p["timeout"])
        return rng.randint(0, p["presc"]) | (rng.getrandbits(1) << 8) | (to << 16)

    def g_cmd(self, p):
        rng = self.rng
        if rng.random() < p["dummy_full"]:
            dummy = rng.randint(0, 15)
        else:
            dummy = rng.choice([0, 0, 0, 1, 2, 3])
        v = rng.getrandbits(8) | (rng.randint(0, 3) << 8) | (dummy << 10)
        if rng.random() < p["p_dir"]:
            v |= 1 << 14
        if rng.random() < p["p_poll"]:
            v |= 1 << 15
        if rng.random() < p["p_wren"]:
            v |= 1 << 16
        return v

    async def cfg_one(self, p, which, idle):
        rng = self.rng
        if which == 0:
            await self.wr(0x08, self.junk(self.g_clkdiv(p, not idle), 0x3FF))
        elif which == 1:
            await self.wr(0x0C, self.junk(self.g_cstime(p), 0xFF0F0F))
        elif which == 2:
            await self.wr(0x28, self.junk(self.g_fifoctl(), 0xF0F0F))
        elif which == 3:
            await self.wr(0x30, self.junk(self.g_pollcfg(p), 0xFF07FF))
        elif which == 4:
            await self.wr(0x34, self.junk(self.g_polltime(p), 0xFFFF01FF))
        elif which == 5:
            await self.wr(0x3C, self.junk(rng.getrandbits(8), 0xFF))
        elif which == 6:
            await self.wr(0x14, rng.getrandbits(32))
        elif which == 7:
            await self.wr(0x18, self.junk(rng.randint(0, p["lenmax"]), 0xFFFF))
        else:
            await self.wr(0x40, self.junk(rng.getrandbits(6), 0x3F))

    async def config(self, p):
        rng = self.rng
        en = 1 if rng.random() < 0.93 else 0
        nostall = 1 if rng.random() < p["p_nostall"] else 0
        ctrl = en | (rng.getrandbits(1) << 1) | (nostall << 2)
        await self.wr(0x00, self.junk(ctrl, 0x707))
        order = list(range(9))
        rng.shuffle(order)
        for w in order:
            if rng.random() < 0.6:
                idle = self.m.seq == 0 and self.m.state == IDLE
                await self.cfg_one(p, w, idle)

    async def rand_action(self, p):
        rng = self.rng
        m = self.m
        fast = rng.random() < 0.35
        names = ["idle", "tx", "txburst", "rx", "rxburst", "abort", "flush", "ctrl",
                 "ris", "err", "cmd", "ie", "cfg", "ro", "rdany"]
        weights = [p["w_idle"], p["w_tx"], 1.5, p["w_rx"], 1.5, p["w_abort"], 0.5, 0.5,
                   2, 2, 0.5, 1, 1, 0.5, 1]
        a = rng.choices(names, weights)[0]
        if a == "idle":
            await self.cyc()
        elif a == "tx":
            await self.wr(0x20, rng.getrandbits(32), fast)
        elif a == "txburst":
            for _ in range(rng.randint(2, 10)):
                await self.wr(0x20, rng.getrandbits(32), True)
        elif a == "rx":
            await self.rd(0x24, fast)
        elif a == "rxburst":
            for _ in range(rng.randint(2, 10)):
                await self.rd(0x24, True)
        elif a == "abort":
            v = self.ctrl_bits() | 0x100
            if rng.random() < 0.1:
                v |= rng.choice([0x200, 0x400])
            await self.wr(0x00, self.junk(v, 0x707), fast)
        elif a == "flush":
            v = self.ctrl_bits() | rng.choice([0x200, 0x400, 0x600])
            await self.wr(0x00, self.junk(v, 0x707), fast)
        elif a == "ctrl":
            en = m.en ^ (1 if rng.random() < 0.2 else 0)
            cp = m.cpol ^ (1 if rng.random() < 0.5 else 0)
            ns = m.nostall ^ (1 if rng.random() < 0.4 else 0)
            await self.wr(0x00, en | (cp << 1) | (ns << 2), fast)
        elif a == "ris":
            await self.wr(0x44, self.junk(rng.getrandbits(6), 0x3F), fast)
        elif a == "err":
            await self.wr(0x2C, self.junk(rng.getrandbits(6), 0x3F), fast)
        elif a == "cmd":
            await self.wr(0x10, self.g_cmd(p), fast)
        elif a == "ie":
            await self.wr(0x40, rng.getrandbits(6), fast)
        elif a == "cfg":
            await self.cfg_one(p, rng.randint(0, 8), False)
        elif a == "ro":
            await self.wr(rng.choice([0x04, 0x1C, 0x24, 0x38, 0x48, 0x4C, 0x60, 0x7FC, 0xFFC]),
                          rng.getrandbits(32), fast)
        else:
            await self.rd(rng.choice(MAPPED + UNMAPPED), fast)

    async def run_op(self, p):
        rng = self.rng
        m = self.m
        await self.wait_idle()
        self.miso_mode = rng.choices([0, 1, 2, 3, 4], p["misow"])[0]
        if rng.random() < 0.85:
            await self.config(p)
        for _ in range(rng.choice([0, 0, 1, 2, 3, 5, 8, 9])):
            await self.wr(0x20, rng.getrandbits(32), True)
        await self.wr(0x10, self.junk(self.g_cmd(p), 0x1FFFF), rng.random() < 0.3)
        c0 = self.ncyc
        lim = rng.randint(p["maxc"] // 4, p["maxc"])
        while self.ncyc - c0 < lim:
            if m.seq == 0 and m.pend == 0 and rng.random() < 0.3:
                break
            await self.rand_action(p)


async def make(dut, seed):
    env = Env()
    env.setup(dut, seed)
    await init(dut)
    return env


async def random_test(dut, seed, p, total):
    env = await make(dut, seed)
    while env.ncyc < total:
        await env.run_op(p)
    await env.wait_idle()


# ====================================================================== tests

@cocotb.test()
async def t01_reset_values(dut):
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
    ref = Model()
    ref.reset()
    # writes while in reset must have no effect
    for a, v in ((0x08, 0x3FF), (0x20, 0xAB), (0x00, 0x7), (0x40, 0x3F)):
        dut.PSEL.value = 1
        dut.PENABLE.value = 1
        dut.PWRITE.value = 1
        dut.PADDR.value = a
        dut.PWDATA.value = v
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    for a in MAPPED + UNMAPPED + [0x1004, 0xABCDE00B]:
        dut.PADDR.value = a
        await Timer(1, "ns")
        assert int(dut.PRDATA.value) == ref.read(a), f"reset value at {a:#x}"
        assert int(dut.cs_n_o.value) == 1
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == 0
        assert int(dut.IRQ.value) == 0
        assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    env = Env()
    env.setup(dut, 11)
    for a in MAPPED + UNMAPPED + [0x1004, 0xABCDE00B, 0x2007, 0xFFFFF044]:
        await env.cyc(0, 0, 0, a, 0)
    # full read transfers of every register (only RXDATA has a side effect)
    for a in MAPPED + UNMAPPED:
        await env.rd(a)
    # write/readback of every register with all ones and patterns
    for v in (0xFFFFFFFF, 0xA5A5A5A5, 0x5A5A5A5A, 0):
        for a in (0x08, 0x0C, 0x14, 0x18, 0x28, 0x30, 0x34, 0x3C, 0x40, 0x04, 0x1C,
                  0x38, 0x48, 0x4C, 0xFFC, 0x44, 0x2C):
            await env.wr(a, v)
            for b in MAPPED:
                await env.cyc(0, 0, 0, b, 0)
    await env.wr(0x00, 0xFFFFF8FF)
    for b in MAPPED:
        await env.cyc(0, 0, 0, b, 0)
    await env.wr(0x00, 0)
    for _ in range(40):
        await env.cyc()


@cocotb.test()
async def t02_basic_default(dut):
    env = await make(dut, 21)
    for _ in range(20):
        await env.cyc()
    await env.wr(0x10, 0x9F)          # disabled -> CMDDIS
    for _ in range(4):
        await env.cyc()
    await env.wr(0x40, 0x3F)
    await env.wr(0x2C, 0x02)
    await env.wr(0x00, 0x01)
    await env.op(0x9F)
    await env.wr(0x44, 0x01)
    await env.op(0x03 | (1 << 8), addr=0xA5C3F1, length=4, rxp=0.05)
    await env.drain()
    await env.rd(0x24)                # underflow
    await env.wr(0x2C, 0x08)
    await env.op(0x02 | (2 << 8) | (1 << 14), addr=0x12345678, length=3,
                 tx=[0xDE, 0xAD, 0xBE])
    await env.op(0x0B | (1 << 8) | (8 << 10), addr=0x00FF55AA, length=3, rxp=0.3)
    await env.op(0x0C | (3 << 8) | (5 << 10), addr=0xFFFFFFFF, length=2, rxp=0.0)
    await env.wr(0x44, 0x0F)
    # mode 3
    await env.wr(0x00, 0x03)
    await env.op(0x02 | (1 << 8) | (1 << 14) | (1 << 16), addr=0x810203, length=2,
                 tx=[0x81, 0x7E])
    await env.wr(0x00, 0x01)
    # wren + write + poll with default poll settings
    await env.op(0x02 | (1 << 8) | (1 << 14) | (1 << 15) | (1 << 16), addr=0x000100,
                 length=2, tx=[0x55, 0xAA], maxc=6000)
    # TX overflow and flush
    for i in range(10):
        await env.wr(0x20, 0x30 + i)
    await env.wr(0x00, 0x201)
    await env.wr(0x2C, 0x3F)
    # RX full stall then drain
    await env.op(0x03 | (1 << 8), addr=0x123456, length=10, rxp=0.0, maxc=1200)
    for _ in range(12):
        await env.rd(0x24)
    await env.wr(0x00, 0x401)
    # CMD while busy
    await env.wr(0x18, 2)
    await env.wr(0x10, 0x03)
    await env.wr(0x10, 0x05)
    await env.wait_idle()
    # abort while waiting for TX data
    await env.op(0x02 | (1 << 14), length=3, maxc=400, abort_at=150)
    # NOSTALL underrun
    await env.wr(0x00, 0x05)
    await env.op(0x02 | (1 << 14), length=3, tx=[0x11], maxc=1500)
    await env.wr(0x2C, 0x3F)
    await env.wr(0x44, 0x0F)
    # NOSTALL overrun
    await env.op(0x03, length=10, rxp=0.0, maxc=2500)
    await env.wr(0x00, 0x601)
    for _ in range(20):
        await env.cyc()


@cocotb.test()
async def t03_poll_count_saturation(dut):
    env = await make(dut, 31)
    m = env.m
    await env.wr(0x00, 0x01)
    await env.wr(0x08, 0x000)
    await env.wr(0x0C, 0x000000)
    await env.wr(0x30, 0x000005)
    await env.wr(0x34, 0x00000000)
    await env.wr(0x40, 0x05)
    env.miso_mode = 2
    await env.wr(0x10, 0x8005)
    n = 0
    while m.pcount != 255 and n < 12000:
        await env.cyc()
        n += 1
    for _ in range(150):
        await env.cyc()
    env.miso_mode = 3
    n = 0
    while (m.seq != 0 or m.pend) and n < 600:
        await env.cyc()
        n += 1
    await env.wait_idle()
    # TOSEL = 1 timeout by number of polls
    env.miso_mode = 2
    await env.wr(0x34, 0x00030100)
    await env.wr(0x30, 0x00010705)
    await env.op(0x18005, maxc=1500)
    # TOSEL = 0 timeout by ticks
    await env.wr(0x34, 0x00090002)
    await env.wr(0x30, 0x00020305)
    await env.op(0x8005, maxc=1500)
    await env.wr(0x44, 0x0F)
    env.miso_mode = 0
    await env.op(0x8005, maxc=1500)
    for _ in range(20):
        await env.cyc()


@cocotb.test()
async def t04_wide_fields(dut):
    env = await make(dut, 41)
    await env.wr(0x00, 0x01)
    await env.wr(0x40, 0x3F)
    await env.wr(0x0C, 0xFF0F0F)
    await env.wr(0x08, 0x205)
    await env.op(0x10000 | 0x06, maxc=1500)
    await env.wr(0x0C, 0x020101)
    await env.wr(0x08, 0x185)
    await env.op(0x9F, maxc=3500)
    await env.wr(0x08, 0x300)
    await env.op(0x03, length=0xA5C3, rxp=0.3, maxc=600, abort_at=300)
    await env.wr(0x00, 0x601)
    await env.wr(0x44, 0x0F)
    await env.wr(0x30, 0x00C80705)
    await env.wr(0x34, 0xBEEF0001)
    await env.op(0x8005, maxc=1800, abort_at=1200)
    env.miso_mode = 2
    await env.wr(0x34, 0x00030190)
    await env.wr(0x30, 0x00020005)
    await env.op(0x8005, maxc=4000)
    env.miso_mode = 0
    await env.wr(0x44, 0x0F)
    await env.wr(0x08, 0x000)
    await env.wr(0x0C, 0x000000)
    await env.op(0x03 | (1 << 8), addr=0xC0FFEE, length=0x0105, rxp=0.5, maxc=9000)
    await env.wr(0x00, 0x601)
    await env.wr(0x28, 0x030402)
    await env.op(0x02 | (2 << 8) | (1 << 14), addr=0xDEADBEEF, length=0x0102, txp=0.5,
                 maxc=9000)
    for _ in range(20):
        await env.cyc()


@cocotb.test()
async def t05_async_reset_mid_operation(dut):
    env = await make(dut, 51)
    m = env.m
    for rnd in range(3):
        await env.wr(0x00, 0x03)
        await env.wr(0x40, 0x3F)
        await env.wr(0x28, 0x000203)
        await env.wr(0x3C, 0xA5)
        for i in range(4):
            await env.wr(0x20, 0xC0 + i)
        await env.wr(0x14, 0xFFFFFFFF)
        await env.wr(0x18, 6)
        await env.wr(0x10, 0xFF | (2 << 8) | (1 << 14) | (1 << 16) if rnd != 1 else 0xFF | (1 << 8))
        for _ in range(30 + 37 * rnd):
            await env.cyc()
        await Timer(3, "ns")
        dut.PRESETn.value = 0
        dut.miso_i.value = 0
        await Timer(1, "ns")
        m.reset()
        assert int(dut.cs_n_o.value) == 1
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == 0
        assert int(dut.IRQ.value) == 0
        dut.PSEL.value = 1
        dut.PENABLE.value = 1
        dut.PWRITE.value = 1
        dut.PADDR.value = 0x08
        dut.PWDATA.value = 0x3FF
        await RisingEdge(dut.PCLK)
        await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        for a in MAPPED + [0x4C]:
            dut.PADDR.value = a
            await Timer(1, "ns")
            assert int(dut.PRDATA.value) == m.read(a), f"reset value at {a:#x}"
            assert int(dut.cs_n_o.value) == 1
            assert int(dut.sck_o.value) == 0
            assert int(dut.mosi_o.value) == 0
            assert int(dut.IRQ.value) == 0
        await FallingEdge(dut.PCLK)
        dut.PRESETn.value = 1
        for _ in range(10):
            await env.cyc()
        await env.wr(0x00, 0x01)
        await env.op(0x03 | (1 << 8), addr=0x0F0F0F, length=2, rxp=0.2)
        await env.drain()


@cocotb.test()
async def t06_random_fast(dut):
    await random_test(dut, 601, prof(), 9000)


@cocotb.test()
async def t07_random_poll(dut):
    await random_test(dut, 702, prof(p_poll=0.9, p_wren=0.5, lenmax=2, maxc=700,
                                     misow=[3, 3, 1, 1, 3], dummy_full=0.1), 9000)


@cocotb.test()
async def t08_random_nostall(dut):
    await random_test(dut, 803, prof(p_nostall=0.7, w_idle=70, w_tx=6, w_rx=6,
                                     lenmax=10, p_poll=0.2), 8000)


@cocotb.test()
async def t09_random_wide(dut):
    await random_test(dut, 904, prof(div=9, setup=15, hold=15, desel=30, presc=20,
                                     interval=8, timeout=12, lenmax=4, maxc=2500,
                                     p_poll=0.4), 9000)


@cocotb.test()
async def t10_random_abort(dut):
    await random_test(dut, 1005, prof(w_abort=3.0, p_poll=0.5, p_wren=0.5, lenmax=8,
                                      div=3, maxc=400), 8000)


@cocotb.test()
async def t11_random_data(dut):
    await random_test(dut, 1106, prof(div=0, setup=1, hold=1, desel=2, lenmax=24,
                                      w_idle=30, w_tx=20, w_rx=20, p_poll=0.15,
                                      p_wren=0.2, maxc=900), 9000)


@cocotb.test()
async def t12_random_mixed(dut):
    await random_test(dut, 1207, prof(div=1, p_poll=0.5, p_nostall=0.3, w_abort=1.0,
                                      lenmax=5, interval=2, timeout=3, presc=1,
                                      maxc=450), 8000)
