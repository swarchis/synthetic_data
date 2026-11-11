import random

import cocotb
from cocotb.triggers import Timer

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

ALLOFFS = [CTRL, STATUS, CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN, TXDATA, RXDATA, FIFOCTL,
           ERRSTAT, POLLCFG, POLLTIME, POLLSTAT, WRENOP, IE, RIS, MIS]
UNMAPPED = [0x4C, 0x50, 0x54, 0x7C, 0x80, 0x84, 0x104, 0x204, 0x404, 0x804, 0x844, 0xFFC, 0x144]
ROT = [CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, TXDATA, FIFOCTL, POLLCFG, POLLTIME, WRENOP, IE,
       MIS, MIS]
RO_WRITE = [STATUS, REMAIN, RXDATA, POLLSTAT, MIS, 0x4C, 0x50, 0x7C, 0x80, 0x100, 0x220, 0x410,
            0x82C, 0x900, 0xFFC, 0x120, 0x440, 0x244, 0x808, 0x40C]
NONRX_READ = [CTRL, STATUS, CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN, TXDATA, FIFOCTL, ERRSTAT,
              POLLCFG, POLLTIME, POLLSTAT, WRENOP, IE, RIS, MIS, 0x124, 0x224, 0x424, 0x824,
              0x4C, 0x64]


def cmdw(op, alen=0, dummy=0, dirw=0, poll=0, wren=0):
    return (op & 0xFF) | (alen << 8) | (dummy << 10) | (dirw << 14) | (poll << 15) | (wren << 16)


class Model:
    def reset(self):
        s = self
        s.en = 0
        s.cpol = 0
        s.nostall = 0
        s.clkdiv = 3
        s.cstime = 0x030101
        s.cmd = 0
        s.addr = 0
        s.len_ = 0
        s.fifoctl = 0
        s.err = 0
        s.pollcfg = 0x100005
        s.polltime = 0xF
        s.ps_status = 0
        s.ps_count = 0
        s.tocnt = 0
        s.wrenop = 6
        s.ie = 0
        s.sticky = 0
        s.irq = 0
        s.pend = 0
        s.seq = 0
        s.abortp = 0
        s.caddr = 0
        s.clen = 0
        s.ivl = 0
        s.armed = 0
        s.state = 0
        s.timer = 0
        s.bitcnt = 0
        s.phase = 0
        s.remain = 0
        s.desel = 0
        s.cs_n = 1
        s.pol = 0
        s.fop = 0
        s.ftype = 0
        s.txbyte = 0
        s.sh = 0
        s.s1 = 0
        s.s2 = 0
        s.ev = [0, 0, 0]
        s.tb = 0
        s.tx = []
        s.rx = []
        s.e_txpop = False
        s.e_rxpush = False
        s.e_txstall = False
        s.e_rxstall = False
        s.e_fend = False
        s.e_end = 0
        s.e_eval = False
        return s

    def clone(self):
        s = self
        c = Model()
        c.reset()
        c.en = s.en
        c.cpol = s.cpol
        c.nostall = s.nostall
        c.clkdiv = s.clkdiv
        c.cstime = s.cstime
        c.cmd = s.cmd
        c.addr = s.addr
        c.len_ = s.len_
        c.fifoctl = s.fifoctl
        c.err = s.err
        c.pollcfg = s.pollcfg
        c.polltime = s.polltime
        c.ps_status = s.ps_status
        c.ps_count = s.ps_count
        c.tocnt = s.tocnt
        c.wrenop = s.wrenop
        c.ie = s.ie
        c.sticky = s.sticky
        c.irq = s.irq
        c.pend = s.pend
        c.seq = s.seq
        c.abortp = s.abortp
        c.caddr = s.caddr
        c.clen = s.clen
        c.ivl = s.ivl
        c.armed = s.armed
        c.state = s.state
        c.timer = s.timer
        c.bitcnt = s.bitcnt
        c.phase = s.phase
        c.remain = s.remain
        c.desel = s.desel
        c.cs_n = s.cs_n
        c.pol = s.pol
        c.fop = s.fop
        c.ftype = s.ftype
        c.txbyte = s.txbyte
        c.sh = s.sh
        c.s1 = s.s1
        c.s2 = s.s2
        c.ev = list(s.ev)
        c.tb = s.tb
        c.tx = list(s.tx)
        c.rx = list(s.rx)
        return c

    def ris(self):
        s = self
        v = s.sticky
        if s.err:
            v |= 2
        if len(s.tx) <= (s.fifoctl & 0xF):
            v |= 0x10
        if len(s.rx) > ((s.fifoctl >> 8) & 0xF):
            v |= 0x20
        return v

    def status(self):
        s = self
        txl = len(s.tx)
        rxl = len(s.rx)
        texp = 1 if (s.armed and s.tocnt == 0) else 0
        v = 1 if s.seq else 0
        v |= (1 - s.cs_n) << 1
        v |= (1 if s.desel else 0) << 2
        v |= s.abortp << 3
        v |= s.seq << 4
        v |= texp << 7
        v |= s.state << 8
        v |= s.phase << 12
        v |= txl << 16
        v |= rxl << 20
        v |= (1 if txl == 0 else 0) << 24
        v |= (1 if txl == 8 else 0) << 25
        v |= (1 if rxl == 0 else 0) << 26
        v |= (1 if rxl == 8 else 0) << 27
        return v

    def read(self, idx):
        s = self
        if idx == 0:
            return s.en | (s.cpol << 1) | (s.nostall << 2)
        if idx == 1:
            return s.status()
        if idx == 2:
            return s.clkdiv
        if idx == 3:
            return s.cstime
        if idx == 4:
            return s.cmd
        if idx == 5:
            return s.addr
        if idx == 6:
            return s.len_
        if idx == 7:
            return s.remain
        if idx == 9:
            return s.rx[0] if s.rx else 0
        if idx == 10:
            return s.fifoctl
        if idx == 11:
            return s.err
        if idx == 12:
            return s.pollcfg
        if idx == 13:
            return s.polltime
        if idx == 14:
            return s.ps_status | (s.ps_count << 8) | (s.tocnt << 16)
        if idx == 15:
            return s.wrenop
        if idx == 16:
            return s.ie
        if idx == 17:
            return s.ris()
        if idx == 18:
            return s.ris() & s.ie
        return 0

    def sck(self):
        if self.state == 3:
            return 1
        if self.state == 2:
            return 0
        return self.pol

    def mosi(self):
        s = self
        if s.state in (2, 3):
            if s.phase == 0:
                return (s.fop >> s.bitcnt) & 1
            if s.phase == 1:
                return (s.caddr >> s.bitcnt) & 1
            if s.phase == 3 and s.ftype == 2 and ((s.cmd >> 14) & 1):
                return (s.txbyte >> s.bitcnt) & 1
        return 0

    def step(self, psel, pen, pw, paddr, wdata, miso):
        s = self
        wr = bool(psel and pen and pw)
        rd = bool(psel and pen and not pw)
        idx = (paddr >> 2) & 0x3FF
        en = s.en
        cpol = s.cpol
        nostall = s.nostall
        div = s.clkdiv & 0xFF
        sdly = (s.clkdiv >> 8) & 3
        setup = s.cstime & 0xF
        hold = (s.cstime >> 8) & 0xF
        dsl = (s.cstime >> 16) & 0xFF
        cmd = s.cmd
        seq = s.seq
        abortp = s.abortp
        state = s.state
        timer = s.timer
        bitcnt = s.bitcnt
        phase = s.phase
        remain = s.remain
        desel = s.desel
        cs_old = s.cs_n
        txl = len(s.tx)
        rxl = len(s.rx)
        sh = s.sh
        texp = 1 if (s.armed and s.tocnt == 0) else 0
        tick = bool(en and s.tb == 0)
        frame_end = (state == 6 and timer == 0)
        irq_n = 1 if (s.ris() & s.ie) else 0
        presc = s.polltime & 0xFF
        tosel = (s.polltime >> 8) & 1
        tmo = (s.polltime >> 16) & 0xFFFF
        p_op = s.pollcfg & 0xFF
        p_bit = (s.pollcfg >> 8) & 7
        p_int = (s.pollcfg >> 16) & 0xFF
        txstart = (s.fifoctl >> 16) & 0xF

        # ---------------- sequencer
        end = 0
        n_seq = seq
        cmd_wr = wr and idx == 4
        cmd_acc = cmd_wr and en == 1 and seq == 0
        evaluate = False
        poll_start = False
        if seq == 0:
            if cmd_acc:
                n_seq = 1 if (wdata >> 16) & 1 else 2
        elif seq == 3:
            if abortp:
                end = 8
            elif texp:
                end = 4
            elif s.ivl == 0:
                n_seq = 4
        elif seq in (1, 2, 4):
            if frame_end:
                if abortp:
                    end = 8
                elif seq == 1:
                    n_seq = 2
                elif seq == 2:
                    if (cmd >> 15) & 1:
                        poll_start = True
                        n_seq = 3
                    else:
                        end = 1
                else:
                    evaluate = True
                    if ((sh >> p_bit) & 1) == 0:
                        end = 1
                    elif texp:
                        end = 4
                    else:
                        n_seq = 3
            elif abortp and state == 0:
                end = 8
        if end:
            n_seq = 0

        n_ivl = s.ivl
        if n_seq == 3 and seq != 3:
            n_ivl = p_int
        elif tick and seq == 3 and s.ivl != 0:
            n_ivl = s.ivl - 1

        n_tocnt = s.tocnt
        n_armed = s.armed
        if poll_start:
            n_tocnt = tmo
            n_armed = 1 if tmo else 0
        elif tosel == 0:
            if tick and seq in (3, 4) and s.tocnt != 0:
                n_tocnt = s.tocnt - 1
        else:
            if evaluate and s.tocnt != 0:
                n_tocnt = s.tocnt - 1

        n_ps_status = s.ps_status
        n_ps_count = s.ps_count
        if evaluate:
            n_ps_status = sh
            if s.ps_count != 255:
                n_ps_count = s.ps_count + 1
        if cmd_acc:
            n_ps_count = 0

        # ---------------- engine
        n = {"state": state, "timer": timer, "bitcnt": bitcnt, "phase": phase, "remain": remain,
             "txpop": False, "rxpush": None, "txstall": False, "rxstall": False,
             "txbyte": s.txbyte}
        ftype = s.ftype
        n_ftype = ftype
        n_fop = s.fop
        n_cs = cs_old
        n_desel = desel - 1 if desel != 0 else 0
        is_cmdf = (ftype == 2)
        is_poll = (ftype == 4)
        dirw = is_cmdf and ((cmd >> 14) & 1) == 1
        alen = (cmd >> 8) & 3
        dummy = ((cmd >> 10) & 0xF) if is_cmdf else 0
        has_addr = is_cmdf and alen in (1, 2)
        rise = False

        def start_bit():
            n["state"] = 2
            n["timer"] = div

        def enter_hold():
            n["state"] = 6
            n["timer"] = hold

        def fetch():
            if txl > 0:
                n["txpop"] = True
                n["txbyte"] = s.tx[0]
                n["bitcnt"] = 7
                start_bit()
            else:
                n["state"] = 4
                n["txstall"] = True

        def store():
            if is_poll:
                n["remain"] = (remain - 1) & 0xFFFF
                enter_hold()
            elif rxl < 8:
                n["rxpush"] = sh
                n["remain"] = (remain - 1) & 0xFFFF
                if remain == 1:
                    enter_hold()
                else:
                    n["bitcnt"] = 7
                    start_bit()
            else:
                n["state"] = 5
                n["rxstall"] = True

        def data_follows():
            n["phase"] = 3
            if dirw:
                fetch()
            else:
                n["bitcnt"] = 7
                start_bit()

        def dummy_follows():
            n["phase"] = 2
            n["bitcnt"] = dummy - 1
            start_bit()

        if state == 0:
            req = seq in (1, 2, 4)
            need_lvl = (seq == 2 and ((cmd >> 14) & 1) == 1 and s.clen != 0)
            lvl_ok = (not need_lvl) or (txl >= txstart)
            if req and not abortp and desel == 0 and lvl_ok:
                n_cs = 0
                n["state"] = 1
                n["timer"] = setup
                n["phase"] = 0
                n["bitcnt"] = 7
                n_ftype = seq
                if seq == 1:
                    n["remain"] = 0
                    n_fop = s.wrenop
                elif seq == 2:
                    n["remain"] = s.clen
                    n_fop = cmd & 0xFF
                else:
                    n["remain"] = 1
                    n_fop = p_op
        elif state == 1:
            if abortp:
                enter_hold()
            elif timer == 0:
                start_bit()
            else:
                n["timer"] = timer - 1
        elif state == 2:
            if timer == 0:
                n["state"] = 3
                n["timer"] = div
                rise = True
            else:
                n["timer"] = timer - 1
        elif state == 3:
            if timer != 0:
                n["timer"] = timer - 1
            elif abortp:
                enter_hold()
            elif bitcnt != 0:
                n["bitcnt"] = bitcnt - 1
                start_bit()
            else:
                if phase == 0:
                    if has_addr:
                        n["phase"] = 1
                        n["bitcnt"] = 23 if alen == 1 else 31
                        start_bit()
                    elif dummy != 0:
                        dummy_follows()
                    elif remain != 0:
                        data_follows()
                    else:
                        enter_hold()
                elif phase == 1:
                    if dummy != 0:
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
                    if dirw:
                        n["remain"] = (remain - 1) & 0xFFFF
                        if remain == 1:
                            enter_hold()
                        else:
                            fetch()
                    else:
                        store()
        elif state == 4:
            if abortp:
                enter_hold()
            else:
                fetch()
        elif state == 5:
            if abortp:
                enter_hold()
            else:
                store()
        elif state == 6:
            if timer == 0:
                n_cs = 1
                n["state"] = 0
                n_desel = dsl
            else:
                n["timer"] = timer - 1

        # ---------------- abort / errors
        errset = 0
        n_abortp = abortp
        if wr and idx == 0 and ((wdata >> 8) & 1) and seq != 0:
            n_abortp = 1
        if nostall and n["txstall"]:
            errset |= 0x10
            n_abortp = 1
        if nostall and n["rxstall"]:
            errset |= 0x20
            n_abortp = 1
        if end:
            n_abortp = 0
        if cmd_wr and not cmd_acc:
            if seq != 0:
                errset |= 1
            if not en:
                errset |= 2

        # ---------------- FIFOs
        tx_push = wr and idx == 8
        if tx_push and txl >= 8:
            errset |= 4
        if n["txpop"]:
            s.tx.pop(0)
        if tx_push and txl < 8:
            s.tx.append(wdata & 0xFF)
        if wr and idx == 0 and ((wdata >> 9) & 1):
            s.tx = []
        rx_pop = rd and idx == 9
        if rx_pop and rxl == 0:
            errset |= 8
        if rx_pop and rxl > 0:
            s.rx.pop(0)
        if n["rxpush"] is not None:
            s.rx.append(n["rxpush"])
        if wr and idx == 0 and ((wdata >> 10) & 1):
            s.rx = []

        clr = (wdata & 0x3F) if (wr and idx == 11) else 0
        s.err = (s.err & ~clr & 0x3F) | errset

        # ---------------- interrupts
        rclr = (wdata & 0xD) if (wr and idx == 17) else 0
        s.sticky = (s.sticky & ~rclr & 0xD) | s.pend
        s.pend = end
        s.irq = irq_n

        # ---------------- receive path
        if sdly == 0:
            trig = rise
        else:
            trig = bool(s.ev[sdly - 1])
        if trig:
            s.sh = ((sh << 1) | s.s2) & 0xFF
        s.ev = [1 if rise else 0, s.ev[0], s.ev[1]]
        s.s2 = s.s1
        s.s1 = miso

        # ---------------- polarity / time base
        if cs_old == 1:
            s.pol = cpol
        if (not en) or s.tb == 0:
            s.tb = presc
        else:
            s.tb = s.tb - 1

        # ---------------- register writes
        if wr:
            if idx == 0:
                s.en = wdata & 1
                s.cpol = (wdata >> 1) & 1
                s.nostall = (wdata >> 2) & 1
            elif idx == 2:
                s.clkdiv = wdata & 0x3FF
            elif idx == 3:
                s.cstime = wdata & 0xFF0F0F
            elif idx == 4:
                if cmd_acc:
                    s.cmd = wdata & 0x1FFFF
                    s.caddr = s.addr
                    s.clen = s.len_
            elif idx == 5:
                s.addr = wdata & 0xFFFFFFFF
            elif idx == 6:
                s.len_ = wdata & 0xFFFF
            elif idx == 10:
                s.fifoctl = wdata & 0xF0F0F
            elif idx == 12:
                s.pollcfg = wdata & 0xFF07FF
            elif idx == 13:
                s.polltime = wdata & 0xFFFF01FF
            elif idx == 15:
                s.wrenop = wdata & 0xFF
            elif idx == 16:
                s.ie = wdata & 0x3F

        # ---------------- commit
        s.seq = n_seq
        s.abortp = n_abortp
        s.ivl = n_ivl
        s.tocnt = n_tocnt
        s.armed = n_armed
        s.ps_status = n_ps_status
        s.ps_count = n_ps_count
        s.state = n["state"]
        s.timer = n["timer"]
        s.bitcnt = n["bitcnt"]
        s.phase = n["phase"]
        s.remain = n["remain"]
        s.txbyte = n["txbyte"]
        s.desel = n_desel
        s.cs_n = n_cs
        s.ftype = n_ftype
        s.fop = n_fop
        s.e_txpop = n["txpop"]
        s.e_rxpush = n["rxpush"] is not None
        s.e_txstall = n["txstall"]
        s.e_rxstall = n["rxstall"]
        s.e_fend = frame_end
        s.e_end = end
        s.e_eval = evaluate


class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model().reset()
        self.rng = random.Random(seed)
        self.cyc = 0
        self.miso_p = 0.5
        self.in_reset = True
        self.rot = 0
        self.light = False
        return self

    def deco(self, off):
        return (off & 0xFFC) | self.rng.getrandbits(2) | (self.rng.getrandbits(20) << 12)

    def unmapped(self):
        rng = self.rng
        if rng.random() < 0.5:
            return rng.choice(ALLOFFS) | (4 << rng.randrange(5, 10))
        return rng.randrange(19, 1024) << 2

    def noise_op(self):
        rng = self.rng
        k = rng.randrange(6)
        dta = rng.getrandbits(32)
        if k == 0:
            return (0, 1, 1, self.deco(rng.choice(ALLOFFS)), dta)
        if k == 1:
            return (1, 0, 1, self.deco(rng.choice(ALLOFFS)), dta)
        if k == 2:
            return (0, 1, 0, self.deco(RXDATA), dta)
        if k == 3:
            return (1, 0, 0, self.deco(RXDATA), dta)
        if k == 4:
            return (1, 1, 0, self.deco(rng.choice(NONRX_READ)), dta)
        return (1, 1, 1, self.deco(rng.choice(RO_WRITE)), dta)

    async def init(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        self.in_reset = True
        self.m.reset()
        await Timer(2, "ns")
        await Timer(2, "ns")
        await self.check(full=True)
        await self.tick()
        await self.tick((1, 1, 1, self.deco(CLKDIV), 0x2A5))
        await self.tick((1, 1, 1, self.deco(TXDATA), 0x77))
        await self.tick((1, 1, 1, self.deco(CTRL), 0x7))
        await self.tick((1, 1, 1, self.deco(IE), 0x3F))
        await self.check(full=True)
        self.in_reset = False
        await self.idle(2)

    async def assert_reset(self):
        self.dut.PRESETn.value = 0
        self.in_reset = True
        await Timer(1, "ns")
        self.m.reset()
        await self.check(full=True)

    async def rd(self, off):
        self.dut.PADDR.value = self.deco(off)
        await Timer(1, "ns")
        got = int(self.dut.PRDATA.value)
        exp = self.m.read((off >> 2) & 0x3FF)
        assert got == exp, "cycle %d: PRDATA at 0x%03x expected 0x%08x got 0x%08x" % (
            self.cyc, off, exp, got)

    async def check(self, full=False):
        d = self.dut
        m = self.m
        got = (int(d.cs_n_o.value), int(d.sck_o.value), int(d.mosi_o.value),
               int(d.IRQ.value), int(d.PREADY.value))
        exp = (m.cs_n, m.sck(), m.mosi(), m.irq, 1)
        assert got == exp, "cycle %d: pins (cs_n,sck,mosi,irq,pready) expected %s got %s" % (
            self.cyc, str(exp), str(got))
        if full:
            offs = ALLOFFS + UNMAPPED
        elif self.light:
            offs = [STATUS, POLLSTAT, RIS]
        else:
            offs = [STATUS, REMAIN, RXDATA, ERRSTAT, POLLSTAT, RIS, ROT[self.rot % len(ROT)]]
            self.rot += 1
            if self.rot & 1:
                offs.append(self.unmapped())
        for o in offs:
            await self.rd(o)

    async def tick(self, op=None):
        d = self.dut
        rng = self.rng
        if op is None:
            if rng.random() < 0.2:
                op = self.noise_op()
            else:
                op = (0, 0, 0, self.deco(rng.choice(ALLOFFS)), rng.getrandbits(32))
        psel, pen, pw, addr, data = op
        miso = 1 if rng.random() < self.miso_p else 0
        d.PRESETn.value = 0 if self.in_reset else 1
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pw
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.miso_i.value = miso
        d.PCLK.value = 0
        await Timer(2, "ns")
        d.PCLK.value = 1
        await Timer(2, "ns")
        if self.in_reset:
            self.m.reset()
        else:
            self.m.step(psel, pen, pw, addr, data, miso)
        self.cyc += 1
        await self.check()

    async def wr(self, off, data, setup=None):
        a = self.deco(off)
        if setup is None:
            setup = self.rng.random() < 0.4
        if setup:
            await self.tick((1, 0, 1, a, data))
        await self.tick((1, 1, 1, a, data))

    async def pop(self, setup=None):
        a = self.deco(RXDATA)
        dta = self.rng.getrandbits(32)
        if setup is None:
            setup = self.rng.random() < 0.4
        if setup:
            await self.tick((1, 0, 0, a, dta))
        await self.tick((1, 1, 0, a, dta))

    async def idle(self, n):
        for _ in range(n):
            await self.tick()

    async def until(self, pred, limit=4000):
        n = 0
        while (not pred(self.m)) and n < limit:
            await self.tick()
            n += 1
        return bool(pred(self.m))

    async def until_next(self, pred, limit=4000):
        for _ in range(limit):
            c = self.m.clone()
            c.step(0, 0, 0, 0, 0, 0)
            if pred(c):
                return True
            await self.tick()
        return False

    def base(self):
        m = self.m
        return m.en | (m.cpol << 1) | (m.nostall << 2)

    async def misc(self):
        rng = self.rng
        m = self.m
        k = rng.randrange(14)
        if k == 0:
            await self.wr(ADDR, rng.getrandbits(32))
        elif k == 1:
            await self.wr(LEN, rng.randrange(0, 20))
        elif k == 2:
            await self.wr(CMD, rng.getrandbits(32))
        elif k == 3:
            await self.wr(CSTIME, rng.randrange(4) | (rng.randrange(4) << 8) | (rng.randrange(6) << 16))
        elif k == 4:
            await self.wr(CLKDIV, rng.randrange(4) | (m.clkdiv & 0x300))
        elif k == 5:
            await self.wr(WRENOP, rng.getrandbits(32))
        elif k == 6:
            await self.wr(POLLCFG, rng.getrandbits(8) | (rng.randrange(8) << 8) | (rng.randrange(4) << 16))
        elif k == 7:
            await self.wr(POLLTIME, rng.randrange(4) | (rng.getrandbits(1) << 8) | (rng.randrange(12) << 16))
        elif k == 8:
            await self.wr(FIFOCTL, rng.randrange(10) | (rng.randrange(10) << 8) | (rng.choice([0, 0, 1, 3]) << 16))
        elif k == 9:
            await self.wr(IE, rng.getrandbits(6))
        elif k == 10:
            await self.wr(RIS, rng.getrandbits(6))
        elif k == 11:
            await self.wr(ERRSTAT, rng.getrandbits(6))
        elif k == 12:
            v = 1 if rng.random() < 0.85 else 0
            v |= rng.getrandbits(1) << 1
            v |= (1 if rng.random() < 0.2 else 0) << 2
            if rng.random() < 0.15:
                v |= 0x200
            if rng.random() < 0.15:
                v |= 0x400
            await self.wr(CTRL, v)
        else:
            if rng.getrandbits(1):
                await self.wr(TXDATA, rng.getrandbits(32))
            else:
                await self.pop()

    async def run(self, limit=800, p_tx=0.0, p_rx=0.0, p_abort=0.0, p_misc=0.0, tail=3):
        rng = self.rng
        m = self.m
        n = 0
        while m.seq != 0 and n < limit:
            r = rng.random()
            if r < p_tx:
                await self.wr(TXDATA, rng.getrandbits(32), setup=False)
            elif r < p_tx + p_rx:
                await self.pop(setup=False)
            elif r < p_tx + p_rx + p_abort:
                await self.wr(CTRL, self.base() | 0x100, setup=False)
            elif r < p_tx + p_rx + p_abort + p_misc:
                await self.misc()
            else:
                await self.tick()
            n += 1
        n = 0
        while m.seq != 0 and n < 300:
            if n & 1:
                await self.wr(TXDATA, rng.getrandbits(32), setup=False)
            else:
                await self.pop(setup=False)
            n += 1
        if m.seq != 0:
            await self.wr(CTRL, self.base() | 0x100, setup=False)
            await self.until(lambda mm: mm.seq == 0, 3000)
        await self.idle(tail)


async def mk(dut, seed):
    tb = TB().setup(dut, seed)
    await tb.init()
    return tb


async def cfg(tb, div, sdly, setup, hold, desel, ctrl):
    await tb.wr(CLKDIV, div | (sdly << 8))
    await tb.wr(CSTIME, setup | (hold << 8) | (desel << 16))
    await tb.wr(CTRL, ctrl)


@cocotb.test()
async def test_reset_and_registers(dut):
    tb = await mk(dut, 1)
    rng = tb.rng
    await tb.check(full=True)
    pats = [0xFFFFFFFF, 0xAAAAAAAA, 0x55555555, rng.getrandbits(32), rng.getrandbits(32), 0]
    for p in pats:
        for off in [CLKDIV, CSTIME, ADDR, LEN, FIFOCTL, POLLCFG, POLLTIME, WRENOP, IE, STATUS,
                    REMAIN, RXDATA, POLLSTAT, MIS, RIS, ERRSTAT, 0x4C, 0x110, 0x808]:
            await tb.wr(off, p)
            await tb.check(full=True)
        await tb.wr(CMD, p)
        await tb.check(full=True)
        await tb.wr(ERRSTAT, p)
        await tb.check(full=True)
    for p in [1, 2, 4, 7, 0xFFFFF8FF, 0xFFFFFFFF, 5, 2, 0]:
        await tb.wr(CTRL, p)
        await tb.idle(2)
        await tb.check(full=True)
    for i in range(3):
        await tb.wr(TXDATA, rng.getrandbits(32))
    await tb.wr(IE, 0x3F)
    await tb.pop()
    await tb.idle(3)
    await tb.check(full=True)
    await tb.wr(CTRL, 3)
    await tb.idle(2)
    await tb.assert_reset()
    await tb.idle(2)
    await tb.tick((1, 1, 1, tb.deco(ADDR), 0x12345678))
    await tb.check(full=True)
    tb.in_reset = False
    await tb.idle(3)
    await tb.check(full=True)


@cocotb.test()
async def test_frame_timing(dut):
    tb = await mk(dut, 2)
    rng = tb.rng
    combos = [(0, 0, 0, 0), (0, 1, 0, 0), (0, 0, 1, 0), (0, 0, 0, 1), (1, 0, 0, 0), (1, 1, 1, 1),
              (2, 3, 2, 2), (3, 15, 0, 5), (0, 2, 15, 9), (5, 4, 7, 3), (1, 8, 8, 0),
              (7, 1, 3, 1), (2, 0, 5, 16)]
    # default reset timing first
    await tb.wr(CTRL, 1)
    await tb.wr(CMD, cmdw(0xA5), setup=False)
    await tb.run(tail=0)
    await tb.wr(CMD, cmdw(0x3C, wren=1), setup=False)
    await tb.run(tail=6)
    for i, (div, su, ho, de) in enumerate(combos):
        await cfg(tb, div, i & 3, su, ho, de, 1 | ((i & 1) << 1))
        await tb.wr(WRENOP, rng.getrandbits(8))
        await tb.wr(CMD, cmdw(rng.getrandbits(8)), setup=False)
        await tb.run(tail=0)
        await tb.wr(CMD, cmdw(rng.getrandbits(8), wren=1), setup=False)
        await tb.run(tail=0)
        await tb.wr(CMD, cmdw(rng.getrandbits(8)), setup=False)
        await tb.run(tail=de + 3)
    # large deselect
    await cfg(tb, 0, 0, 1, 1, 0xC1, 1)
    await tb.wr(CMD, cmdw(0x81), setup=False)
    await tb.run(tail=0)
    await tb.wr(CMD, cmdw(0x7E, wren=1), setup=False)
    await tb.run(limit=1200, tail=4)
    # large divider
    await cfg(tb, 0x83, 1, 0, 0, 0, 3)
    await tb.wr(CMD, cmdw(0x69), setup=False)
    await tb.run(limit=3000, tail=4)


@cocotb.test()
async def test_read_data(dut):
    tb = await mk(dut, 3)
    rng = tb.rng
    alens = [1, 2, 0, 3, 2, 1, 0, 2, 1, 3, 2, 1]
    dums = [0, 1, 2, 7, 15, 8, 3, 0, 4, 1, 0, 5]
    lens = [1, 2, 3, 9, 4, 1, 10, 2, 5, 3, 8, 2]
    k = 0
    for sdly in range(4):
        for div in (0, 1):
            reps = 2 if div == 0 else 1
            for _ in range(reps):
                await cfg(tb, div, sdly, rng.randrange(3), rng.randrange(3), rng.randrange(3),
                          1 | (rng.getrandbits(1) << 1))
                await tb.wr(ADDR, rng.getrandbits(32))
                await tb.wr(LEN, lens[k])
                tb.miso_p = rng.choice([0.5, 0.5, 0.5, 1.0, 0.3])
                await tb.wr(CMD, cmdw(rng.getrandbits(8), alen=alens[k], dummy=dums[k]),
                            setup=False)
                await tb.wr(ADDR, rng.getrandbits(32))
                await tb.wr(LEN, rng.getrandbits(16))
                await tb.run(limit=900, p_rx=rng.choice([0.03, 0.06, 0.12]))
                for _ in range(rng.choice([1, 3, 9])):
                    await tb.pop()
                await tb.wr(ERRSTAT, 0x3F)
                k += 1
    # explicit RX stall and resume
    tb.miso_p = 0.5
    await cfg(tb, 0, 2, 0, 0, 0, 1)
    await tb.wr(CTRL, 1 | 0x400)
    await tb.wr(LEN, 11)
    await tb.wr(CMD, cmdw(0x0B, alen=1, dummy=8), setup=False)
    await tb.until(lambda mm: mm.state == 5, 600)
    await tb.idle(5)
    for _ in range(3):
        await tb.pop(setup=False)
        await tb.idle(20)
    await tb.run(p_rx=0.1)
    for _ in range(10):
        await tb.pop()
    await tb.wr(ERRSTAT, 0x3F)
    # big length visible in REMAIN, then abort
    await tb.wr(LEN, 0xABCD)
    await tb.wr(CMD, cmdw(0x03), setup=False)
    await tb.idle(60)
    await tb.wr(CTRL, 1 | 0x100)
    await tb.run()
    await tb.wr(CTRL, 1 | 0x400)
    await tb.idle(3)


@cocotb.test()
async def test_write_data(dut):
    tb = await mk(dut, 4)
    rng = tb.rng
    cases = [(1, 1, 0, 0.0), (3, 3, 0, 0.0), (4, 1, 0, 0.1), (2, 0, 0, 0.05), (5, 2, 4, 0.05),
             (10, 8, 8, 0.1), (3, 0, 1, 0.03), (0, 0, 5, 0.0), (6, 3, 3, 0.2)]
    for i, (ln, pre, ts, ptx) in enumerate(cases):
        await cfg(tb, i & 1, 0, rng.randrange(3), rng.randrange(3), rng.randrange(3),
                  1 | (((i >> 1) & 1) << 1))
        await tb.wr(FIFOCTL, (ts << 16) | (rng.randrange(9) << 8) | rng.randrange(9))
        await tb.wr(ADDR, rng.getrandbits(32))
        await tb.wr(LEN, ln)
        for _ in range(pre):
            await tb.wr(TXDATA, rng.getrandbits(32))
        await tb.wr(CMD, cmdw(rng.getrandbits(8), alen=(i % 3), dummy=rng.choice([0, 0, 3]),
                              dirw=1, wren=(i >> 2) & 1), setup=False)
        await tb.run(limit=900, p_tx=ptx)
    # start level that can never be met
    await cfg(tb, 0, 0, 1, 1, 1, 1)
    await tb.wr(FIFOCTL, 9 << 16)
    for _ in range(8):
        await tb.wr(TXDATA, rng.getrandbits(8))
    await tb.wr(LEN, 2)
    await tb.wr(CMD, cmdw(0x02, dirw=1), setup=False)
    await tb.idle(30)
    await tb.wr(CTRL, 1 | 0x100)
    await tb.run()
    # read direction and zero length ignore the start level
    await tb.wr(CMD, cmdw(0x03, dirw=0), setup=False)
    await tb.run(p_rx=0.1)
    await tb.wr(LEN, 0)
    await tb.wr(CMD, cmdw(0x04, dirw=1), setup=False)
    await tb.run()
    # wren frame ignores start level, command frame then waits
    await tb.wr(LEN, 1)
    await tb.wr(CMD, cmdw(0x05, dirw=1, wren=1), setup=False)
    await tb.idle(60)
    await tb.wr(CTRL, 1 | 0x100)
    await tb.run()
    # overflow and flush
    for _ in range(3):
        await tb.wr(TXDATA, rng.getrandbits(8))
    await tb.wr(ERRSTAT, 0x3F)
    await tb.wr(CTRL, 1 | 0x200)
    await tb.idle(2)
    await tb.wr(FIFOCTL, 0)
    for i in range(4):
        await tb.wr(TXDATA, 0xC0 + i)
    await tb.wr(LEN, 4)
    await tb.wr(CMD, cmdw(0x02, alen=2, dirw=1), setup=False)
    await tb.run()
    await tb.wr(ERRSTAT, 0x4)
    await tb.idle(2)


@cocotb.test()
async def test_nostall(dut):
    tb = await mk(dut, 5)
    rng = tb.rng
    await cfg(tb, 0, 0, 1, 1, 1, 5)
    # TX underrun after first byte
    await tb.wr(LEN, 3)
    await tb.wr(TXDATA, 0x5A)
    await tb.wr(CMD, cmdw(0x02, dirw=1), setup=False)
    await tb.run()
    await tb.wr(ERRSTAT, 0x10)
    # TX underrun at data start
    await tb.wr(CMD, cmdw(0x02, alen=1, dirw=1), setup=False)
    await tb.run()
    await tb.wr(ERRSTAT, 0x3F)
    # enough data: no error
    await tb.wr(LEN, 2)
    await tb.wr(TXDATA, 0x11)
    await tb.wr(TXDATA, 0x22)
    await tb.wr(CMD, cmdw(0x02, dirw=1), setup=False)
    await tb.run()
    # RX overrun
    await tb.wr(LEN, 12)
    await tb.wr(CMD, cmdw(0x03), setup=False)
    await tb.run()
    for _ in range(9):
        await tb.pop()
    await tb.wr(ERRSTAT, 0x3F)
    # exact fill: no error
    await tb.wr(LEN, 8)
    await tb.wr(CMD, cmdw(0x03), setup=False)
    await tb.run()
    await tb.wr(CTRL, 5 | 0x400)
    # clear on the same edge as the set (TX)
    await tb.wr(CTRL, 1 | 0x600)
    await tb.wr(LEN, 2)
    await tb.wr(CMD, cmdw(0x02, dirw=1), setup=False)
    await tb.until(lambda mm: mm.state == 4, 300)
    await tb.idle(2)
    await tb.wr(CTRL, 5, setup=False)
    await tb.wr(ERRSTAT, 0x3F, setup=False)
    await tb.run()
    await tb.wr(ERRSTAT, 0x3F)
    # clear on the same edge as the set (RX)
    await tb.wr(CTRL, 1)
    await tb.wr(LEN, 10)
    await tb.wr(CMD, cmdw(0x03), setup=False)
    await tb.until(lambda mm: mm.state == 5, 600)
    await tb.idle(2)
    await tb.wr(CTRL, 5, setup=False)
    await tb.wr(ERRSTAT, 0x3F, setup=False)
    await tb.run()
    await tb.wr(ERRSTAT, 0x3F)
    # NOSTALL switched off again while stalled: wait instead
    await tb.wr(CTRL, 1 | 0x600)
    await tb.wr(LEN, 2)
    await tb.wr(CMD, cmdw(0x02, dirw=1, wren=1), setup=False)
    await tb.until(lambda mm: mm.state == 4, 400)
    await tb.idle(4)
    await tb.wr(TXDATA, rng.getrandbits(8))
    await tb.idle(20)
    await tb.wr(TXDATA, rng.getrandbits(8))
    await tb.run()


async def poll_case(tb, interval, presc, tosel, timeout, bit, miso_p, flip=None, wren=0, ln=0):
    rng = tb.rng
    await tb.wr(POLLCFG, rng.getrandbits(8) | (bit << 8) | (interval << 16))
    await tb.wr(POLLTIME, presc | (tosel << 8) | (timeout << 16))
    await tb.wr(LEN, ln)
    tb.miso_p = miso_p
    await tb.wr(CMD, cmdw(rng.getrandbits(8), poll=1, wren=wren), setup=False)
    if flip is not None:
        await tb.idle(flip)
        tb.miso_p = 0.0
    await tb.run(limit=1500, p_rx=0.05)
    tb.miso_p = 0.5


@cocotb.test()
async def test_polling(dut):
    tb = await mk(dut, 6)
    rng = tb.rng
    await cfg(tb, 0, 0, 1, 1, 1, 1)
    # reset defaults of POLLCFG / POLLTIME first
    tb.miso_p = 1.0
    await tb.wr(CMD, cmdw(0x20, poll=1), setup=False)
    await tb.idle(700)
    tb.miso_p = 0.0
    await tb.run(limit=600)
    cases = [(0, 0, 0, 0, 0, 0.0, None), (1, 0, 0, 0, 3, 0.0, None), (2, 3, 0, 5, 7, 1.0, None),
             (0, 0, 0, 3, 0, 1.0, None), (3, 1, 0, 4, 1, 1.0, None), (0, 0, 1, 3, 2, 1.0, None),
             (1, 2, 1, 1, 5, 1.0, None), (2, 1, 1, 2, 4, 1.0, None), (0, 5, 0, 1, 6, 1.0, None),
             (1, 0, 0, 0, 7, 1.0, 200), (4, 2, 1, 0, 0, 1.0, 150), (0, 0, 0, 1, 3, 1.0, None),
             (0, 0, 1, 1, 3, 1.0, None), (5, 0, 0, 2, 3, 1.0, None)]
    for i, (iv, pr, ts, to, bit, mp, flip) in enumerate(cases):
        await poll_case(tb, iv, pr, ts, to, bit, mp, flip, wren=i & 1, ln=(i % 3))
        if i % 3 == 2:
            # non-poll op: TEXP keeps its level
            await tb.wr(CMD, cmdw(0x9F), setup=False)
            await tb.run()
            await tb.wr(RIS, 0xD)
        await tb.idle(rng.randrange(5))
    for bit in range(8):
        await poll_case(tb, rng.randrange(3), rng.randrange(3), rng.getrandbits(1),
                        rng.choice([0, 6, 20]), bit, 0.6)
        await tb.wr(RIS, rng.getrandbits(4))
    # wide counters
    await poll_case(tb, 1, 0, 0, 0xFFFF, 0, 1.0, flip=150)
    await poll_case(tb, 0, 0, 1, 0x8001, 0, 1.0, flip=150)
    await poll_case(tb, 0x90, 0, 0, 0, 1, 1.0, flip=320)
    await poll_case(tb, 1, 0xC8, 0, 2, 2, 1.0)
    # EN = 0 stops the poll time base
    await tb.wr(POLLCFG, 0x05 | (3 << 16))
    await tb.wr(POLLTIME, 2 | (9 << 16))
    tb.miso_p = 1.0
    await tb.wr(LEN, 0)
    await tb.wr(CMD, cmdw(0x06, poll=1), setup=False)
    await tb.until(lambda mm: mm.seq == 3, 300)
    await tb.wr(CTRL, 0)
    await tb.idle(40)
    await tb.wr(CTRL, 1)
    await tb.idle(60)
    tb.miso_p = 0.0
    await tb.run(limit=600)
    tb.miso_p = 0.5
    await tb.idle(3)


@cocotb.test()
async def test_poll_count_saturation(dut):
    tb = await mk(dut, 7)
    await cfg(tb, 0, 0, 0, 0, 0, 1)
    await tb.wr(POLLCFG, 0x05 | (7 << 8))
    await tb.wr(POLLTIME, 0)
    tb.miso_p = 1.0
    await tb.wr(CMD, cmdw(0x01, poll=1), setup=False)
    tb.light = True
    await tb.until(lambda mm: mm.ps_count == 255, 12000)
    await tb.idle(120)
    tb.light = False
    await tb.idle(10)
    tb.miso_p = 0.0
    await tb.run(limit=300)
    # count restarts on the next accepted command
    await tb.wr(CMD, cmdw(0x01, poll=1), setup=False)
    await tb.run(limit=300)
    tb.miso_p = 0.5


@cocotb.test()
async def test_abort_sweep(dut):
    tb = await mk(dut, 8)
    await cfg(tb, 0, 1, 1, 1, 2, 1)
    await tb.wr(POLLCFG, 0x05 | (1 << 16))
    await tb.wr(POLLTIME, 1)
    await tb.wr(LEN, 1)
    await tb.wr(IE, 0x08)
    tb.miso_p = 1.0
    ks = list(range(0, 66)) + list(range(66, 112, 3))
    for k in ks:
        await tb.wr(CMD, cmdw(0x35, poll=1, wren=1), setup=False)
        await tb.idle(k)
        await tb.wr(CTRL, 1 | 0x100, setup=False)
        await tb.run(limit=250, tail=2)
        if k % 4 == 0:
            await tb.wr(RIS, 0xD)
        if k % 5 == 0:
            await tb.pop()
    tb.miso_p = 0.5
    # write direction with a TXWAIT in the middle
    await cfg(tb, 1, 0, 0, 2, 0, 3)
    await tb.wr(CTRL, 3 | 0x600)
    await tb.wr(LEN, 2)
    for k in range(0, 64, 3):
        await tb.wr(TXDATA, 0x96)
        await tb.wr(CMD, cmdw(0xD8, dirw=1), setup=False)
        await tb.idle(k)
        await tb.wr(CTRL, 3 | 0x100, setup=False)
        await tb.run(limit=250, tail=2)
        await tb.wr(CTRL, 3 | 0x200)


@cocotb.test()
async def test_same_edge_corners(dut):
    tb = await mk(dut, 9)
    await cfg(tb, 1, 0, 1, 1, 1, 1)
    # --- TX FIFO corner cases
    for i in range(8):
        await tb.wr(TXDATA, 0x10 + i * 0x1F)
    await tb.wr(LEN, 4)
    await tb.wr(CMD, cmdw(0x02, dirw=1), setup=False)
    await tb.until(lambda mm: len(mm.tx) == 7, 300)
    await tb.wr(TXDATA, 0xA5, setup=False)
    await tb.until_next(lambda c: c.e_txpop, 400)
    await tb.wr(TXDATA, 0x5A, setup=False)
    await tb.until_next(lambda c: c.e_txpop, 400)
    await tb.wr(TXDATA, 0x3C, setup=False)
    await tb.until_next(lambda c: c.e_txpop, 400)
    await tb.wr(CTRL, tb.base() | 0x200, setup=False)
    await tb.run()
    # --- RX FIFO corner cases
    await tb.wr(CLKDIV, 0)
    await tb.wr(LEN, 22)
    await tb.wr(CMD, cmdw(0x03), setup=False)
    await tb.until_next(lambda c: c.e_rxpush, 400)
    await tb.pop(setup=False)
    await tb.until_next(lambda c: c.e_rxpush, 400)
    await tb.pop(setup=False)
    await tb.until_next(lambda c: c.e_rxpush, 400)
    await tb.wr(CTRL, tb.base() | 0x400, setup=False)
    await tb.until(lambda mm: mm.state == 5, 800)
    await tb.idle(3)
    await tb.pop(setup=False)
    await tb.idle(2)
    await tb.until(lambda mm: mm.state == 5, 800)
    await tb.idle(2)
    await tb.wr(CTRL, tb.base() | 0x400, setup=False)
    await tb.run(p_rx=0.05)
    await tb.wr(CTRL, 1 | 0x600)
    await tb.wr(ERRSTAT, 0x3F)
    # --- aborts on special edges
    await cfg(tb, 0, 1, 1, 1, 2, 1)
    await tb.wr(LEN, 0)
    await tb.wr(CTRL, 1 | 0x100)       # abort while idle: nothing
    await tb.idle(3)
    await tb.wr(CMD, cmdw(0x9F), setup=False)
    await tb.until_next(lambda c: c.e_fend, 300)
    await tb.wr(CTRL, 1 | 0x100, setup=False)
    await tb.run()
    await tb.wr(RIS, 0xD)
    await tb.wr(CMD, cmdw(0x9F, wren=1), setup=False)
    await tb.until_next(lambda c: c.e_fend, 300)
    await tb.wr(CTRL, 1 | 0x100, setup=False)
    await tb.run()
    await tb.wr(RIS, 0xD)
    tb.miso_p = 1.0
    await tb.wr(POLLCFG, 0x05 | (2 << 16))
    await tb.wr(POLLTIME, 1)
    await tb.wr(CMD, cmdw(0x9F, poll=1), setup=False)
    await tb.until_next(lambda c: c.e_fend, 300)
    await tb.wr(CTRL, 1 | 0x100, setup=False)
    await tb.run()
    await tb.wr(RIS, 0xD)
    await tb.wr(CMD, cmdw(0x9F, poll=1), setup=False)
    await tb.until_next(lambda c: c.e_eval, 500)
    await tb.wr(CTRL, 1 | 0x100, setup=False)
    await tb.run()
    await tb.wr(RIS, 0xD)
    tb.miso_p = 0.0
    await tb.idle(4)
    await tb.wr(CMD, cmdw(0x9F, poll=1), setup=False)
    await tb.until_next(lambda c: c.e_eval, 500)
    await tb.wr(CTRL, 1 | 0x100, setup=False)
    await tb.run()
    await tb.wr(RIS, 0xD)
    tb.miso_p = 1.0
    await tb.wr(POLLCFG, 0x05 | (20 << 16))
    await tb.wr(CMD, cmdw(0x9F, poll=1), setup=False)
    await tb.until(lambda mm: mm.seq == 3, 300)
    await tb.idle(3)
    await tb.wr(CTRL, 1 | 0x100, setup=False)
    await tb.run()
    await tb.wr(RIS, 0xD)
    # abort while waiting for the deselect time
    await tb.wr(CSTIME, 1 | (1 << 8) | (40 << 16))
    await tb.wr(CMD, cmdw(0x9F, wren=1), setup=False)
    await tb.until_next(lambda c: c.e_fend, 300)
    await tb.idle(6)
    await tb.wr(CTRL, 1 | 0x100, setup=False)
    await tb.run()
    await tb.idle(45)
    await tb.wr(CSTIME, 1 | (1 << 8) | (2 << 16))
    # --- RIS clear on the set edge (DONE / ABORTED / TIMEOUT)
    tb.miso_p = 0.5
    await tb.wr(IE, 0x0D)
    await tb.wr(RIS, 0xD)
    await tb.wr(CMD, cmdw(0x9F), setup=False)
    await tb.until(lambda mm: mm.pend != 0, 300)
    await tb.wr(RIS, 0xD, setup=False)
    await tb.idle(3)
    await tb.wr(RIS, 0x1)
    await tb.wr(CMD, cmdw(0x9F), setup=False)
    await tb.idle(5)
    await tb.wr(CTRL, 1 | 0x100, setup=False)
    await tb.until(lambda mm: mm.pend != 0, 300)
    await tb.wr(RIS, 0xF, setup=False)
    await tb.idle(3)
    await tb.wr(RIS, 0x8)
    tb.miso_p = 1.0
    await tb.wr(POLLCFG, 0x05)
    await tb.wr(POLLTIME, 0 | (2 << 16))
    await tb.wr(CMD, cmdw(0x9F, poll=1), setup=False)
    await tb.until(lambda mm: mm.pend != 0, 600)
    await tb.wr(RIS, 0x3F, setup=False)
    await tb.idle(3)
    await tb.wr(RIS, 0x32)
    await tb.idle(2)
    await tb.wr(RIS, 0x4)
    await tb.run()
    tb.miso_p = 0.5
    # --- CMD write on the end edge, and on the edge after
    await tb.wr(CMD, cmdw(0x11), setup=False)
    await tb.until_next(lambda c: c.e_end != 0, 300)
    await tb.wr(CMD, cmdw(0x22), setup=False)
    await tb.wr(CMD, cmdw(0x33, alen=1), setup=False)
    await tb.run()
    await tb.wr(ERRSTAT, 0x3F)
    # --- EN cleared during an operation
    await tb.wr(LEN, 2)
    await tb.wr(CMD, cmdw(0x44), setup=False)
    await tb.idle(4)
    await tb.wr(CTRL, 0)
    await tb.wr(CMD, cmdw(0x55))
    await tb.run(p_rx=0.1)
    await tb.wr(ERRSTAT, 0x1)
    await tb.wr(CMD, cmdw(0x66))
    await tb.idle(3)
    await tb.wr(ERRSTAT, 0x2)
    await tb.wr(CTRL, 1 | 0x600)
    # --- CPOL changed during a frame
    await tb.wr(CMD, cmdw(0x77, alen=2), setup=False)
    await tb.idle(6)
    await tb.wr(CTRL, 3)
    await tb.run(p_rx=0.1)
    await tb.wr(CMD, cmdw(0x88, alen=1), setup=False)
    await tb.idle(6)
    await tb.wr(CTRL, 1)
    await tb.run(p_rx=0.1)
    await tb.idle(3)


@cocotb.test()
async def test_interrupts(dut):
    tb = await mk(dut, 10)
    rng = tb.rng
    await cfg(tb, 0, 0, 0, 0, 0, 1)
    await tb.wr(POLLCFG, 0x05)
    await tb.wr(POLLTIME, 0 | (1 << 8) | (1 << 16))
    for ie in [1, 2, 4, 8, 16, 32, 0x3F, 0]:
        await tb.wr(IE, ie)
        await tb.wr(FIFOCTL, 0)
        await tb.idle(3)
        await tb.wr(FIFOCTL, 0x0F00)
        await tb.wr(LEN, 0)
        await tb.wr(CMD, cmdw(0x9F), setup=False)
        await tb.run()
        await tb.wr(RIS, 0x3A)
        await tb.idle(2)
        await tb.wr(RIS, 0x1)
        await tb.idle(2)
        await tb.pop()
        await tb.idle(3)
        await tb.wr(ERRSTAT, 0x37)
        await tb.idle(2)
        await tb.wr(ERRSTAT, 0x08)
        await tb.idle(2)
        tb.miso_p = 1.0
        await tb.wr(CMD, cmdw(0x9F, poll=1), setup=False)
        await tb.run()
        tb.miso_p = 0.5
        await tb.wr(RIS, 0x9)
        await tb.idle(2)
        await tb.wr(RIS, 0x4)
        await tb.wr(CMD, cmdw(0x9F), setup=False)
        await tb.idle(4)
        await tb.wr(CTRL, 1 | 0x100)
        await tb.run()
        await tb.wr(RIS, 0x5)
        await tb.idle(2)
        await tb.wr(RIS, 0x8)
        await tb.idle(2)
    # FIFO level interrupts
    await tb.wr(IE, 0x30)
    await tb.wr(LEN, 8)
    for thr in [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 15]:
        await tb.wr(FIFOCTL, thr | (thr << 8))
        await tb.wr(CMD, cmdw(0x03), setup=False)
        await tb.run()
        for _ in range(9):
            await tb.wr(TXDATA, rng.getrandbits(8))
            await tb.idle(1)
        await tb.wr(IE, 0x10 if thr & 1 else 0x20)
        for _ in range(8):
            await tb.pop()
            await tb.idle(1)
        await tb.wr(CTRL, 1 | 0x200)
        await tb.wr(ERRSTAT, 0x3F)
        await tb.wr(IE, 0x30)
        await tb.idle(2)


async def rand_ops(tb, nops):
    rng = tb.rng
    for _ in range(nops):
        div = rng.choice([0, 0, 0, 1, 1, 2, 3])
        await tb.wr(CLKDIV, div | (rng.randrange(4) << 8) | (rng.getrandbits(22) << 10))
        await tb.wr(CSTIME, rng.choice([0, 0, 1, 2, 3, 6, 15])
                    | (rng.getrandbits(4) << 4)
                    | (rng.choice([0, 0, 1, 2, 5, 15]) << 8)
                    | (rng.getrandbits(4) << 12)
                    | (rng.choice([0, 0, 1, 2, 4, 11]) << 16)
                    | (rng.getrandbits(8) << 24))
        await tb.wr(FIFOCTL, rng.randrange(10) | (rng.getrandbits(4) << 4)
                    | (rng.randrange(10) << 8) | (rng.getrandbits(4) << 12)
                    | (rng.choice([0, 0, 0, 1, 2, 4, 8, 9]) << 16) | (rng.getrandbits(12) << 20))
        await tb.wr(POLLCFG, rng.getrandbits(8) | (rng.randrange(8) << 8)
                    | (rng.getrandbits(5) << 11) | (rng.choice([0, 0, 1, 2, 3, 6]) << 16)
                    | (rng.getrandbits(8) << 24))
        await tb.wr(POLLTIME, rng.choice([0, 1, 2, 3, 7]) | (rng.getrandbits(1) << 8)
                    | (rng.getrandbits(7) << 9)
                    | (rng.choice([0, 1, 2, 3, 5, 10, 40]) << 16))
        await tb.wr(WRENOP, rng.getrandbits(32))
        await tb.wr(IE, rng.getrandbits(32))
        await tb.wr(ADDR, rng.getrandbits(32))
        await tb.wr(LEN, rng.choice([0, 0, 1, 1, 2, 3, 5, 9, 12]))
        en = 1 if rng.random() < 0.93 else 0
        ctrl = en | (rng.getrandbits(1) << 1) | ((1 if rng.random() < 0.25 else 0) << 2)
        ctrl |= rng.getrandbits(5) << 3
        ctrl |= rng.getrandbits(21) << 11
        await tb.wr(CTRL, ctrl)
        for _ in range(rng.choice([0, 0, 1, 2, 3, 5, 8, 10])):
            await tb.wr(TXDATA, rng.getrandbits(32))
        dirw = rng.getrandbits(1)
        cmd = cmdw(rng.getrandbits(8), alen=rng.randrange(4),
                   dummy=rng.choice([0, 0, 1, 2, 5, 8, 15]), dirw=dirw,
                   poll=1 if rng.random() < 0.4 else 0, wren=1 if rng.random() < 0.4 else 0)
        cmd |= rng.getrandbits(15) << 17
        tb.miso_p = rng.choice([0.5, 0.5, 0.2, 0.8, 1.0, 0.0])
        await tb.idle(rng.randrange(6))
        await tb.wr(CMD, cmd)
        await tb.run(limit=700, p_tx=0.08 if dirw else 0.01, p_rx=0.06,
                     p_abort=rng.choice([0.0, 0.0, 0.004]), p_misc=0.02,
                     tail=rng.randrange(1, 6))
        for _ in range(rng.choice([0, 0, 1, 3, 9])):
            await tb.pop()
        if rng.random() < 0.5:
            await tb.wr(ERRSTAT, 0x3F)
            await tb.wr(RIS, 0xD)
        if rng.random() < 0.2:
            await tb.wr(CTRL, tb.base() | (rng.randrange(1, 4) << 9))
    tb.miso_p = 0.5


@cocotb.test()
async def test_random_a(dut):
    tb = await mk(dut, 101)
    await rand_ops(tb, 12)


@cocotb.test()
async def test_random_b(dut):
    tb = await mk(dut, 202)
    await rand_ops(tb, 12)


@cocotb.test()
async def test_random_c(dut):
    tb = await mk(dut, 303)
    await rand_ops(tb, 12)


@cocotb.test()
async def test_reset_mid_operation(dut):
    tb = await mk(dut, 11)
    rng = tb.rng
    points = [23, 7, 61, 140]
    for i, pt in enumerate(points):
        await cfg(tb, 1, 1, 2, 2, 5, 3)
        await tb.wr(IE, 0x3F)
        await tb.wr(FIFOCTL, 0x00020302)
        await tb.wr(POLLCFG, 0xAB | (3 << 8) | (2 << 16))
        await tb.wr(POLLTIME, 1 | (5 << 16))
        await tb.wr(WRENOP, 0x99)
        await tb.wr(ADDR, rng.getrandbits(32))
        await tb.wr(LEN, 3)
        dirw = i & 1
        if dirw:
            for _ in range(4):
                await tb.wr(TXDATA, rng.getrandbits(8))
        else:
            await tb.pop()
        tb.miso_p = 1.0
        await tb.wr(CMD, cmdw(0xEB, alen=1, dummy=2, dirw=dirw, poll=1, wren=1), setup=False)
        await tb.idle(pt)
        await tb.assert_reset()
        await tb.idle(2)
        await tb.tick((1, 1, 1, tb.deco(CMD), 0x1FFFF))
        await tb.tick((1, 1, 1, tb.deco(CTRL), 0x7))
        await tb.tick((1, 1, 0, tb.deco(RXDATA), 0))
        await tb.check(full=True)
        tb.in_reset = False
        tb.miso_p = 0.5
        await tb.idle(3)
        await tb.check(full=True)
        # the controller works normally after the reset
        await tb.wr(CTRL, 1)
        await tb.wr(LEN, 2)
        await tb.wr(CMD, cmdw(0x03, alen=2), setup=False)
        await tb.run(p_rx=0.05)
        await tb.pop()
        await tb.pop()
        await tb.idle(2)
