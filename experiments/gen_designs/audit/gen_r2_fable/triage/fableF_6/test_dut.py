import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

(A_CTRL, A_STATUS, A_CLKDIV, A_CSTIME, A_CMD, A_ADDR, A_LEN, A_REMAIN, A_TX, A_RX,
 A_FIFOCTL, A_ERR, A_POLLCFG, A_POLLTIME, A_POLLSTAT, A_WRENOP, A_IE, A_RIS,
 A_MIS) = range(0, 0x4C, 4)

ALLREGS = list(range(0, 0x4C, 4))
UNMAPPED = [0x4C, 0x50, 0x80, 0x100, 0x104, 0x410, 0x424, 0x804, 0x844, 0xFFC]

OBS = ([A_STATUS] * 10 + [A_REMAIN] * 3 + [A_POLLSTAT] * 3 + [A_RIS] * 3 + [A_ERR] * 2
       + [A_RX] * 2 + [A_MIS, A_CMD, A_CTRL, A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_TX,
                       A_FIFOCTL, A_POLLCFG, A_POLLTIME, A_WRENOP, A_IE,
                       0x4C, 0x104, 0x804, 0xFFC, 0x424])


def mkcmd(op, al=0, du=0, wr=0, poll=0, wren=0):
    return ((op & 0xFF) | (int(al) << 8) | (int(du) << 10) | (int(wr) << 14)
            | (int(poll) << 15) | (int(wren) << 16))


# ----------------------------------------------------------------------------
# Reference model (cycle accurate, follows the specification rule by rule)
# ----------------------------------------------------------------------------
class Model:
    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.clkdiv = 3
        self.cstime = 0x030101
        self.cmd = 0
        self.addr = 0
        self.lenr = 0
        self.fifoctl = 0
        self.errstat = 0
        self.pollcfg = 0x100005
        self.polltime = 0xF
        self.wrenop = 6
        self.ie = 0
        self.ris = 0
        self.irq = 0
        self.seq = 0
        self.abortp = 0
        self.caddr = 0
        self.clen = 0
        self.pstat = 0
        self.pcount = 0
        self.tocnt = 0
        self.armed = 0
        self.ivl = 0
        self.pend = 0
        self.state = 0
        self.timer = 0
        self.bitcnt = 0
        self.phase = 0
        self.remain = 0
        self.desel = 0
        self.csn = 1
        self.pol = 0
        self.txbyte = 0
        self.fop = 0
        self.shreg = 0
        self.s1 = 0
        self.s2 = 0
        self.d1 = 0
        self.d2 = 0
        self.d3 = 0
        self.presc = 0
        self.tx = []
        self.rx = []

    def sck(self):
        if self.state == 3:
            return 1
        if self.state == 2:
            return 0
        return self.pol

    def mosi(self):
        if self.state in (2, 3):
            if self.phase == 0:
                return (self.fop >> self.bitcnt) & 1
            if self.phase == 1:
                return (self.caddr >> self.bitcnt) & 1
            if self.phase == 3 and self.seq == 2 and ((self.cmd >> 14) & 1):
                return (self.txbyte >> self.bitcnt) & 1
        return 0

    def risfull(self):
        v = self.ris & 0xD
        if self.errstat:
            v |= 2
        if len(self.tx) <= (self.fifoctl & 0xF):
            v |= 0x10
        if len(self.rx) > ((self.fifoctl >> 8) & 0xF):
            v |= 0x20
        return v

    def status(self):
        txl = len(self.tx)
        rxl = len(self.rx)
        v = 1 if self.seq != 0 else 0
        v |= (1 - self.csn) << 1
        v |= (1 if self.desel != 0 else 0) << 2
        v |= self.abortp << 3
        v |= self.seq << 4
        v |= (1 if (self.armed and self.tocnt == 0) else 0) << 7
        v |= self.state << 8
        v |= self.phase << 12
        v |= txl << 16
        v |= rxl << 20
        v |= (1 if txl == 0 else 0) << 24
        v |= (1 if txl == 8 else 0) << 25
        v |= (1 if rxl == 0 else 0) << 26
        v |= (1 if rxl == 8 else 0) << 27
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
        if idx == 9:
            return self.rx[0] if self.rx else 0
        if idx == 10:
            return self.fifoctl
        if idx == 11:
            return self.errstat
        if idx == 12:
            return self.pollcfg
        if idx == 13:
            return self.polltime
        if idx == 14:
            return self.pstat | (self.pcount << 8) | (self.tocnt << 16)
        if idx == 15:
            return self.wrenop
        if idx == 16:
            return self.ie
        if idx == 17:
            return self.risfull()
        if idx == 18:
            return self.risfull() & self.ie
        return 0

    def step(self, psel, pen, pwrite, paddr, pwdata, miso):
        wr = bool(psel and pen and pwrite)
        rd = bool(psel and pen and not pwrite)
        idx = (paddr >> 2) & 0x3FF

        seq = self.seq
        abortp = self.abortp
        state = self.state
        timer = self.timer
        bitcnt = self.bitcnt
        phase = self.phase
        remain = self.remain
        desel = self.desel
        csn = self.csn
        en = self.en
        cpol = self.cpol
        nostall = self.nostall
        div = self.clkdiv & 0xFF
        sdly = (self.clkdiv >> 8) & 3
        t_setup = self.cstime & 0xF
        t_hold = (self.cstime >> 8) & 0xF
        t_desel = (self.cstime >> 16) & 0xFF
        cmd = self.cmd
        c_alen = (cmd >> 8) & 3
        c_dummy = (cmd >> 10) & 0xF
        c_dir = (cmd >> 14) & 1
        c_poll = (cmd >> 15) & 1
        txlvl = len(self.tx)
        rxlvl = len(self.rx)
        txstart = (self.fifoctl >> 16) & 0xF
        p_op = self.pollcfg & 0xFF
        p_bit = (self.pollcfg >> 8) & 7
        p_ivl = (self.pollcfg >> 16) & 0xFF
        presc_r = self.polltime & 0xFF
        tosel = (self.polltime >> 8) & 1
        tmo = (self.polltime >> 16) & 0xFFFF
        busy = seq != 0
        tocnt = self.tocnt
        texp = bool(self.armed and tocnt == 0)
        shreg = self.shreg
        irq_next = 1 if (self.risfull() & self.ie) else 0
        is_cmd = seq == 2
        is_poll = seq == 4
        wdir = bool(is_cmd and c_dir)
        has_dummy = bool(is_cmd and c_dummy != 0)
        frame_end = (state == 6 and timer == 0)
        rise = 1 if (state == 2 and timer == 0) else 0
        fl = {"err": 0, "txpop": False, "rxpush": False, "abort": False}
        me = self

        def startbit():
            me.state = 2
            me.timer = div

        def hold():
            me.state = 6
            me.timer = t_hold

        def fetch():
            if txlvl > 0:
                fl["txpop"] = True
                me.txbyte = me.tx[0]
                me.bitcnt = 7
                startbit()
            else:
                me.state = 4
                if nostall:
                    fl["err"] |= 0x10
                    fl["abort"] = True

        def store():
            if is_poll:
                me.remain = (remain - 1) & 0xFFFF
                hold()
            elif rxlvl < 8:
                fl["rxpush"] = True
                me.remain = (remain - 1) & 0xFFFF
                if remain == 1:
                    hold()
                else:
                    me.bitcnt = 7
                    startbit()
            else:
                me.state = 5
                if nostall:
                    fl["err"] |= 0x20
                    fl["abort"] = True

        def data():
            me.phase = 3
            if wdir:
                fetch()
            else:
                me.bitcnt = 7
                startbit()

        def dummy():
            me.phase = 2
            me.bitcnt = c_dummy - 1
            startbit()

        # ---------------- frame engine ----------------
        if state == 0:
            need = bool(is_cmd and c_dir and self.clen != 0)
            if seq in (1, 2, 4) and not abortp and desel == 0 and ((not need) or txlvl >= txstart):
                self.csn = 0
                self.state = 1
                self.timer = t_setup
                self.phase = 0
                self.bitcnt = 7
                if seq == 1:
                    self.remain = 0
                    self.fop = self.wrenop
                elif seq == 2:
                    self.remain = self.clen
                    self.fop = cmd & 0xFF
                else:
                    self.remain = 1
                    self.fop = p_op
        elif state == 1:
            if abortp:
                hold()
            elif timer == 0:
                startbit()
            else:
                self.timer = timer - 1
        elif state == 2:
            if timer == 0:
                self.state = 3
                self.timer = div
            else:
                self.timer = timer - 1
        elif state == 3:
            if timer != 0:
                self.timer = timer - 1
            elif abortp:
                hold()
            elif bitcnt != 0:
                self.bitcnt = bitcnt - 1
                startbit()
            else:
                if phase == 0:
                    if is_cmd and c_alen in (1, 2):
                        self.phase = 1
                        self.bitcnt = 23 if c_alen == 1 else 31
                        startbit()
                    elif has_dummy:
                        dummy()
                    elif remain != 0:
                        data()
                    else:
                        hold()
                elif phase == 1:
                    if has_dummy:
                        dummy()
                    elif remain != 0:
                        data()
                    else:
                        hold()
                elif phase == 2:
                    if remain != 0:
                        data()
                    else:
                        hold()
                else:
                    if wdir:
                        self.remain = (remain - 1) & 0xFFFF
                        if remain == 1:
                            hold()
                        else:
                            fetch()
                    else:
                        store()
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
            if timer == 0:
                self.csn = 1
                self.state = 0
                self.desel = t_desel
            else:
                self.timer = timer - 1

        if (not frame_end) and desel != 0:
            self.desel = desel - 1
        if csn == 1:
            self.pol = cpol

        # ---------------- receive path ----------------
        taps = (rise, self.d1, self.d2, self.d3)
        if taps[sdly]:
            self.shreg = ((shreg << 1) | self.s2) & 0xFF
        self.d3 = self.d2
        self.d2 = self.d1
        self.d1 = rise
        self.s2 = self.s1
        self.s1 = 1 if miso else 0

        # ---------------- poll time base ----------------
        tick = bool(en and self.presc == 0)
        if (not en) or self.presc == 0:
            self.presc = presc_r
        else:
            self.presc -= 1

        # ---------------- sequencer ----------------
        cmd_wr = wr and idx == 4
        end = 0
        if seq == 0:
            if cmd_wr and en:
                self.cmd = pwdata & 0x1FFFF
                self.caddr = self.addr
                self.clen = self.lenr
                self.pcount = 0
                self.seq = 1 if ((pwdata >> 16) & 1) else 2
        elif seq == 3:
            if abortp:
                end = 3
            elif texp:
                end = 2
            elif self.ivl == 0:
                self.seq = 4
            if tick and self.ivl != 0:
                self.ivl -= 1
        else:
            if frame_end:
                if abortp:
                    end = 3
                elif seq == 1:
                    self.seq = 2
                elif seq == 2:
                    if c_poll:
                        self.seq = 3
                        self.ivl = p_ivl
                        self.tocnt = tmo
                        self.armed = 1 if tmo != 0 else 0
                    else:
                        end = 1
                else:
                    self.pstat = shreg
                    if self.pcount != 255:
                        self.pcount += 1
                    if tosel and tocnt != 0:
                        self.tocnt = tocnt - 1
                    if not ((shreg >> p_bit) & 1):
                        end = 1
                    elif texp:
                        end = 2
                    else:
                        self.seq = 3
                        self.ivl = p_ivl
            elif abortp and state == 0:
                end = 3
        if (not tosel) and tick and seq in (3, 4) and tocnt != 0:
            self.tocnt = tocnt - 1

        if end:
            self.seq = 0
            self.abortp = 0
        else:
            if fl["abort"] or (wr and idx == 0 and ((pwdata >> 8) & 1) and busy):
                self.abortp = 1

        # ---------------- interrupts ----------------
        ris = self.ris
        if wr and idx == 17:
            ris &= ~(pwdata & 0xD)
        if self.pend:
            ris |= (0, 1, 4, 8)[self.pend]
        self.ris = ris & 0xD
        self.pend = end
        self.irq = irq_next

        # ---------------- errors ----------------
        err = fl["err"]
        if cmd_wr:
            if busy:
                err |= 1
            if not en:
                err |= 2
        if wr and idx == 8 and txlvl == 8:
            err |= 4
        if rd and idx == 9 and rxlvl == 0:
            err |= 8
        e = self.errstat
        if wr and idx == 11:
            e &= ~(pwdata & 0x3F)
        self.errstat = (e | err) & 0x3F

        # ---------------- FIFOs ----------------
        if fl["txpop"]:
            self.tx.pop(0)
        if wr and idx == 8 and txlvl < 8:
            self.tx.append(pwdata & 0xFF)
        if wr and idx == 0 and ((pwdata >> 9) & 1):
            self.tx = []
        if rd and idx == 9 and rxlvl > 0:
            self.rx.pop(0)
        if fl["rxpush"]:
            self.rx.append(shreg)
        if wr and idx == 0 and ((pwdata >> 10) & 1):
            self.rx = []

        # ---------------- plain registers ----------------
        if wr:
            if idx == 0:
                self.en = pwdata & 1
                self.cpol = (pwdata >> 1) & 1
                self.nostall = (pwdata >> 2) & 1
            elif idx == 2:
                self.clkdiv = pwdata & 0x3FF
            elif idx == 3:
                self.cstime = pwdata & 0xFF0F0F
            elif idx == 5:
                self.addr = pwdata & 0xFFFFFFFF
            elif idx == 6:
                self.lenr = pwdata & 0xFFFF
            elif idx == 10:
                self.fifoctl = pwdata & 0xF0F0F
            elif idx == 12:
                self.pollcfg = pwdata & 0xFF07FF
            elif idx == 13:
                self.polltime = pwdata & 0xFFFF01FF
            elif idx == 15:
                self.wrenop = pwdata & 0xFF
            elif idx == 16:
                self.ie = pwdata & 0x3F


# ----------------------------------------------------------------------------
# Bench: drives the DUT and the model in lock step, compares every cycle
# ----------------------------------------------------------------------------
def prof(**kw):
    p = dict(acts=('idle', 'fake', 'push', 'pop', 'cmd', 'cfg', 'abort', 'flush', 'clr'),
             wts=[30, 6, 14, 10, 12, 10, 1, 1, 3],
             divs=(0, 0, 0, 1, 1, 2, 3), lens=(0, 1, 1, 2, 2, 3, 4, 6, 9, 12),
             txstart=(0, 0, 0, 1, 2, 3, 9),
             dirw=0.5, poll=0.3, wren=0.3, en=0.93, nostall=0.25, cmdbusy=0.1,
             feed=0.5, rxhi=5, drain=0.4, wd=1500, b2b=0.3,
             tmo=(0, 1, 2, 3, 5, 9), ivl=(0, 0, 1, 2, 4), presc=(0, 0, 1, 2, 5))
    p.update(kw)
    return p


class Bench:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.miso_p = 0.5
        self.miso_fix = None
        self.miso_v = 0
        self.miso_left = 0
        self.cyc = 0
        self.busy_cyc = 0
        self.idle_cyc = 0
        self.paddr = 0
        self.last = 0

    def deco(self, addr):
        return (addr & 0xFFC) | (self.rng.getrandbits(20) << 12) | self.rng.getrandbits(2)

    def obs_addr(self):
        return self.deco(self.rng.choice(OBS))

    def next_miso(self):
        if self.miso_fix is not None:
            return self.miso_fix
        if self.miso_left <= 0:
            self.miso_v = 1 if self.rng.random() < self.miso_p else 0
            self.miso_left = self.rng.choice((1, 1, 1, 2, 3, 8, 20))
        self.miso_left -= 1
        return self.miso_v

    def check(self, paddr, tag):
        dut = self.dut
        m = self.m
        exp = (m.sck(), m.csn, m.mosi(), m.irq, 1, m.read((paddr >> 2) & 0x3FF))
        got = (int(dut.sck_o.value), int(dut.cs_n_o.value), int(dut.mosi_o.value),
               int(dut.IRQ.value), int(dut.PREADY.value), int(dut.PRDATA.value))
        self.last = got[5]
        assert got == exp, (
            f"mismatch ({tag}) cyc={self.cyc} paddr={hex(paddr & 0xFFC)} "
            f"(sck,csn,mosi,irq,pready,prdata) got={got[:5]}+{hex(got[5])} "
            f"exp={exp[:5]}+{hex(exp[5])}")

    async def tick(self, psel=0, pen=0, pwrite=0, paddr=None, pwdata=0):
        dut = self.dut
        m = self.m
        if paddr is None:
            paddr = self.obs_addr()
        miso = self.next_miso()
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwrite
        dut.PADDR.value = paddr
        dut.PWDATA.value = pwdata
        dut.miso_i.value = miso
        self.paddr = paddr
        await Timer(2, "ns")
        self.check(paddr, "pre")
        m.step(psel, pen, pwrite, paddr, pwdata, miso)
        await FallingEdge(dut.PCLK)
        self.cyc += 1
        if m.seq != 0:
            self.busy_cyc += 1
        else:
            self.busy_cyc = 0
        if m.seq == 0 and m.state == 0:
            self.idle_cyc += 1
        else:
            self.idle_cyc = 0
        self.check(paddr, "post")
        return self.last

    async def idle(self, n):
        for k in range(n):
            await self.tick()

    async def peek(self, addr):
        return await self.tick(0, 0, 0, addr, 0)

    async def write(self, addr, data):
        a = self.deco(addr)
        data &= 0xFFFFFFFF
        await self.tick(1, 0, 1, a, data)
        await self.tick(1, 1, 1, a, data)

    async def read(self, addr):
        a = self.deco(addr)
        await self.tick(1, 0, 0, a, 0)
        await self.tick(1, 1, 0, a, 0)

    def ctrlv(self, extra=0, junk=True):
        m = self.m
        v = m.en | (m.cpol << 1) | (m.nostall << 2) | extra
        if junk:
            v |= (self.rng.getrandbits(21) << 11) | (self.rng.getrandbits(5) << 3)
        return v

    async def cfg(self, en=1, cpol=0, nostall=0, div=0, sdly=0, setup=0, hold=0, desel=0):
        await self.idle(4)
        await self.write(A_CTRL, en | (cpol << 1) | (nostall << 2))
        await self.write(A_CLKDIV, div | (sdly << 8))
        await self.write(A_CSTIME, setup | (hold << 8) | (desel << 16))

    async def finish(self, tx=(), limit=3000, pop=True):
        m = self.m
        tx = list(tx)
        t0 = self.cyc
        while m.seq != 0 and self.cyc - t0 < limit:
            if tx and len(m.tx) < 8 and self.rng.random() < 0.5:
                await self.write(A_TX, tx.pop(0))
            elif pop and m.rx and self.rng.random() < 0.3:
                await self.read(A_RX)
            else:
                await self.tick()
        if m.seq != 0:
            await self.write(A_CTRL, self.ctrlv(0x100))
            t0 = self.cyc
            while m.seq != 0 and self.cyc - t0 < 3000:
                await self.tick()
        await self.idle(4)

    async def op(self, cmd, addr=0, length=0, tx=(), limit=3000, pop=True, pre=8):
        tx = list(tx)
        await self.write(A_ADDR, addr)
        await self.write(A_LEN, length)
        k = 0
        while tx and k < pre and len(self.m.tx) < 8:
            await self.write(A_TX, tx.pop(0))
            k += 1
        await self.write(A_CMD, cmd)
        await self.finish(tx, limit, pop)

    async def drain(self):
        k = 0
        while self.m.rx and k < 10:
            await self.read(A_RX)
            k += 1

    async def cleanup(self, flush=0x600):
        if flush:
            await self.write(A_CTRL, self.ctrlv(flush))
        await self.write(A_ERR, 0x3F)
        await self.write(A_RIS, 0xF)

    async def reset_pulse(self, mid):
        dut = self.dut
        r = self.rng
        m = self.m
        if mid:
            dut.PSEL.value = 0
            dut.PENABLE.value = 0
            await RisingEdge(dut.PCLK)
            await Timer(2, "ns")
        dut.PRESETn.value = 0
        m.reset()
        await Timer(1, "ns")
        self.check(self.paddr, "rst-async")
        if mid:
            await FallingEdge(dut.PCLK)
            self.check(self.paddr, "rst")
        for k in range(r.randrange(1, 4)):
            pa = self.deco(r.choice(ALLREGS))
            dut.PSEL.value = 1
            dut.PENABLE.value = 1
            dut.PWRITE.value = r.getrandbits(1)
            dut.PADDR.value = pa
            dut.PWDATA.value = r.getrandbits(32)
            dut.miso_i.value = 1
            self.paddr = pa
            await FallingEdge(dut.PCLK)
            self.check(pa, "rst-hold")
        dut.PRESETn.value = 1
        self.busy_cyc = 0
        self.idle_cyc = 0

    # ---------------- random stimulus ----------------
    def rand_cmd(self, p):
        r = self.rng
        opc = r.getrandbits(8)
        al = r.choice((0, 0, 1, 1, 2, 2, 3))
        du = r.choice((0, 0, 0, 1, 2, 3, 7, 8, 15, r.randrange(16)))
        v = mkcmd(opc, al, du, r.random() < p['dirw'], r.random() < p['poll'],
                  r.random() < p['wren'])
        return v | (r.getrandbits(15) << 17)

    def rand_cfg(self, p):
        r = self.rng
        m = self.m
        k = r.randrange(12)
        if k == 0:
            sd = r.randrange(4) if self.idle_cyc >= 8 else ((m.clkdiv >> 8) & 3)
            return A_CLKDIV, r.choice(p['divs']) | (sd << 8) | (r.getrandbits(22) << 10)
        if k == 1:
            v = (r.choice((0, 0, 1, 2, 3)) | (r.choice((0, 0, 1, 2, 3)) << 8)
                 | (r.choice((0, 0, 1, 2, 5)) << 16))
            v |= (r.getrandbits(4) << 4) | (r.getrandbits(4) << 12) | (r.getrandbits(8) << 24)
            return A_CSTIME, v
        if k == 2:
            return A_ADDR, r.getrandbits(32)
        if k == 3 or k == 10:
            return A_LEN, r.choice(p['lens']) | (r.getrandbits(16) << 16)
        if k == 4:
            v = (r.choice((0, 1, 2, 4, 7, 8, r.randrange(16)))
                 | (r.choice((0, 1, 3, 6, 7, 8, r.randrange(16))) << 8)
                 | (r.choice(p['txstart']) << 16))
            v |= (r.getrandbits(4) << 4) | (r.getrandbits(4) << 12) | (r.getrandbits(12) << 20)
            return A_FIFOCTL, v
        if k == 5:
            v = r.getrandbits(8) | (r.randrange(8) << 8) | (r.choice(p['ivl']) << 16)
            v |= (r.getrandbits(5) << 11) | (r.getrandbits(8) << 24)
            return A_POLLCFG, v
        if k == 6:
            v = r.choice(p['presc']) | (r.getrandbits(1) << 8) | (r.choice(p['tmo']) << 16)
            v |= r.getrandbits(7) << 9
            return A_POLLTIME, v
        if k == 7:
            return A_WRENOP, r.getrandbits(32)
        if k == 8:
            return A_IE, r.getrandbits(32)
        if k == 9:
            v = (int(r.random() < p['en']) | (r.getrandbits(1) << 1)
                 | (int(r.random() < p['nostall']) << 2))
            v |= (r.getrandbits(21) << 11) | (r.getrandbits(5) << 3)
            return A_CTRL, v
        return (r.choice((A_STATUS, A_REMAIN, A_POLLSTAT, A_MIS, A_RX, 0x4C, 0x100, 0x810,
                          0x420, 0x444)), r.getrandbits(32))

    async def agent(self, ncyc, p):
        r = self.rng
        m = self.m
        stop = self.cyc + ncyc
        while self.cyc < stop:
            if m.seq != 0 and self.busy_cyc > p['wd']:
                await self.write(A_CTRL, self.ctrlv(0x100))
                await self.idle(r.randrange(2, 30))
                continue
            x = r.random()
            if m.state == 4 and x < p['feed']:
                await self.write(A_TX, r.getrandbits(8))
                continue
            if len(m.rx) >= p['rxhi'] and x < p['drain']:
                await self.read(A_RX)
                continue
            a = r.choices(p['acts'], p['wts'])[0]
            if a == 'idle':
                await self.idle(r.randrange(1, 5))
            elif a == 'fake':
                ps, pe = r.choice(((1, 0), (0, 1), (0, 0)))
                ad = r.choice((A_CTRL, A_CMD, A_TX, A_RX, A_ERR, A_RIS, A_IE, A_LEN))
                await self.tick(ps, pe, r.getrandbits(1), self.deco(ad), r.getrandbits(32))
            elif a == 'push':
                if r.random() < p['b2b']:
                    for k in range(r.randrange(1, 5)):
                        await self.tick(1, 1, 1, self.deco(A_TX), r.getrandbits(32))
                else:
                    await self.write(A_TX, r.getrandbits(32))
            elif a == 'pop':
                if r.random() < p['b2b']:
                    for k in range(r.randrange(1, 4)):
                        await self.tick(1, 1, 0, self.deco(A_RX), r.getrandbits(32))
                else:
                    await self.read(A_RX)
            elif a == 'cmd':
                if m.seq != 0 and r.random() > p['cmdbusy']:
                    await self.tick()
                    continue
                if m.seq == 0:
                    if (not m.en) and r.random() < 0.7:
                        await self.write(A_CTRL, self.ctrlv(0) | 1)
                    if r.random() < 0.7:
                        await self.write(A_LEN, r.choice(p['lens']) | (r.getrandbits(16) << 16))
                    if r.random() < 0.5:
                        await self.write(A_ADDR, r.getrandbits(32))
                await self.write(A_CMD, self.rand_cmd(p))
            elif a == 'cfg':
                ad, v = self.rand_cfg(p)
                await self.write(ad, v)
            elif a == 'abort':
                await self.write(A_CTRL, self.ctrlv(0x100 | r.choice((0, 0, 0, 0x200, 0x400))))
            elif a == 'flush':
                await self.write(A_CTRL, self.ctrlv(r.choice((0x200, 0x400, 0x600))))
            else:
                await self.write(r.choice((A_ERR, A_RIS)), r.getrandbits(32))


async def boot(dut, seed, miso_p=0.5):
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
    b = Bench()
    b.setup(dut, seed)
    b.miso_p = miso_p
    b.check(0, "boot")
    dut.PRESETn.value = 1
    return b


RESET_VALUES = {
    0x00: 0, 0x04: 0x05000000, 0x08: 3, 0x0C: 0x00030101, 0x10: 0, 0x14: 0, 0x18: 0,
    0x1C: 0, 0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0x00100005, 0x34: 0x0000000F,
    0x38: 0, 0x3C: 6, 0x40: 0, 0x44: 0x10, 0x48: 0,
}


# ----------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_values(dut):
    b = await boot(dut, 1)
    await b.idle(2)
    assert int(dut.sck_o.value) == 0
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    for a in ALLREGS:
        v = await b.peek(a)
        assert v == RESET_VALUES[a], f"reset value at {hex(a)}: {hex(v)}"
        v = await b.peek(a | 0xABCDE003)
        assert v == RESET_VALUES[a], f"reset value (aliased) at {hex(a)}: {hex(v)}"
    for a in UNMAPPED:
        v = await b.peek(a)
        assert v == 0, f"unmapped {hex(a)} reads {hex(v)}"
    await b.idle(20)


@cocotb.test()
async def test_register_access(dut):
    b = await boot(dut, 2)
    r = b.rng
    rw = [A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_FIFOCTL, A_POLLCFG, A_POLLTIME, A_WRENOP, A_IE]
    ro = [A_STATUS, A_REMAIN, A_POLLSTAT, A_MIS, A_RX]
    for pat in (0xFFFFFFFF, 0xAAAAAAAA, 0x55555555, 0x00000000, 0x12345678, 0xFEDCBA98):
        for a in rw + ro + UNMAPPED:
            await b.write(a, pat)
        for a in ALLREGS + UNMAPPED:
            await b.peek(a)
            await b.peek(b.deco(a))
        # CTRL without command bits
        await b.write(A_CTRL, pat & ~0x701)
        await b.peek(A_CTRL)
    # single-bit walks
    for a in rw:
        for bit in range(32):
            await b.write(a, 1 << bit)
            await b.peek(a)
    for bit in range(32):
        if bit in (0,):
            continue
        await b.write(A_CTRL, 1 << bit)
        await b.peek(A_CTRL)
        await b.peek(A_STATUS)
    # no-transfer cycles must not write
    for a in rw + [A_CTRL, A_TX, A_CMD]:
        await b.tick(1, 0, 1, a, 0xFFFFFFFF)
        await b.tick(0, 1, 1, a, 0xFFFFFFFF)
        await b.tick(0, 0, 1, a, 0xFFFFFFFF)
        await b.peek(a)
        await b.peek(A_STATUS)
        await b.peek(A_ERR)
    # CMD with EN=0 is refused
    await b.write(A_CTRL, 0)
    await b.write(A_CMD, 0x1FFFF)
    await b.peek(A_CMD)
    await b.peek(A_ERR)
    await b.write(A_ERR, 0x2)
    # sane configuration then an accepted CMD with reserved bits set
    await b.write(A_IE, 0x3F)
    await b.write(A_FIFOCTL, 0)
    await b.write(A_POLLTIME, 0x000F)
    await b.cfg(div=0, setup=0, hold=0, desel=0)
    await b.write(A_LEN, 0)
    await b.write(A_CMD, 0xFFFE0000 | mkcmd(0x9F, 3, 0, 0, 0, 0))
    await b.peek(A_CMD)
    await b.finish(limit=500)
    await b.peek(A_CMD)
    await b.write(A_CMD, mkcmd(0x5A, 0, 3, 1, 0, 1))
    await b.finish(limit=500)
    for a in ALLREGS:
        await b.peek(a)
    await b.idle(10)
    assert r is not None


@cocotb.test()
async def test_basic_frames(dut):
    b = await boot(dut, 11)
    r = random.Random(1234)
    await b.write(A_IE, 0x3F)
    for i in range(30):
        div = r.choice((0, 0, 1, 1, 2, 3))
        await b.cfg(cpol=i & 1, div=div, sdly=r.randrange(4), setup=r.choice((0, 1, 2, 15)),
                    hold=r.choice((0, 1, 3, 15)), desel=r.choice((0, 1, 4)))
        al = r.randrange(4)
        du = r.choice((0, 0, 1, 2, 9, 15))
        wr = r.getrandbits(1)
        n = r.choice((0, 1, 2, 3, 9))
        tx = [r.getrandbits(8) for k in range(n)] if wr else []
        await b.op(mkcmd(r.getrandbits(8), al, du, wr, 0, r.random() < 0.3),
                   r.getrandbits(32), n, tx)
        await b.drain()
        if i % 5 == 0:
            await b.write(A_RIS, 0xF)
    # specific patterns on the pins
    await b.cfg(cpol=0, div=1, sdly=0, setup=1, hold=1, desel=1)
    for opc, ad, al in ((0xFF, 0xFFFFFFFF, 2), (0x00, 0x00000000, 2), (0xA5, 0x80000001, 2),
                        (0x5A, 0x00800001, 1), (0x81, 0xFF7FFFFE, 1), (0x01, 0x12345678, 2)):
        b.miso_fix = opc & 1
        await b.op(mkcmd(opc, al, 0, 0, 0, 0), ad, 1)
        await b.drain()
    b.miso_fix = None
    for byte in (0x80, 0x01, 0xFF, 0x00, 0xC3):
        await b.op(mkcmd(0x02, 1, 0, 1, 0, 0), 0x00ABCDEF, 2, [byte, byte ^ 0xFF])
    await b.idle(10)


async def poll_case(b, pc_op, bit, ivl, presc, tosel, tmo, miso0, sw, miso1, cmd, length=0,
                    tx=(), limit=1200):
    await b.write(A_POLLCFG, pc_op | (bit << 8) | (ivl << 16))
    await b.write(A_POLLTIME, presc | (tosel << 8) | (tmo << 16))
    await b.write(A_LEN, length)
    for v in tx:
        await b.write(A_TX, v)
    b.miso_fix = miso0
    await b.write(A_CMD, cmd)
    await b.idle(sw)
    b.miso_fix = miso1
    await b.finish(limit=limit)
    await b.drain()
    await b.peek(A_POLLSTAT)
    await b.peek(A_RIS)
    await b.write(A_RIS, 0xF)


@cocotb.test()
async def test_polling(dut):
    b = await boot(dut, 21, 0.8)
    await b.write(A_IE, 0x3F)
    await b.cfg(div=0, setup=0, hold=1, desel=1)
    pc = mkcmd(0x9F, 0, 0, 0, 1, 0)
    pw = mkcmd(0x02, 1, 0, 1, 1, 1)
    await poll_case(b, 0x05, 0, 0, 0, 0, 0, 0, 0, 0, pc)
    await poll_case(b, 0x05, 0, 2, 3, 0, 5, 1, 0, 1, pc)
    await poll_case(b, 0x70, 7, 1, 1, 1, 3, 1, 0, 1, pc)
    await poll_case(b, 0x05, 0, 1, 0, 1, 1, 1, 0, 1, pw, 2, [0x11, 0x22])
    await poll_case(b, 0x05, 3, 2, 2, 0, 0, 1, 150, 0, pc)
    await poll_case(b, 0x05, 0, 0, 0, 0, 1, 1, 0, 1, pc)
    await poll_case(b, 0x05, 0, 3, 2, 0, 2, 1, 0, 1, pw, 1, [0x33])
    await poll_case(b, 0x05, 0, 0, 0, 1, 2, 1, 0, 1, pc)
    await poll_case(b, 0x05, 5, 1, 0, 0, 0, 0, 0, 0, pc)     # armed cleared again
    await poll_case(b, 0x05, 0, 4, 1, 0, 30, 1, 0, 1, pc)
    await poll_case(b, 0x05, 0, 0, 2, 1, 4, 1, 100, 0, pc)
    for bit in range(8):
        await poll_case(b, 0xA0 + bit, bit, 1, 1, bit & 1, 6, None, 0, None,
                        mkcmd(0x20 + bit, 0, 0, 0, 1, bit & 1), 1)
    for bit in range(8):
        # only the selected bit low / only the selected bit high patterns via random stretches
        await poll_case(b, 0x05, bit, 0, 0, 1, 9, None, 0, None, pc)
    # EN cleared during PWAIT stops the time base
    await b.write(A_POLLCFG, 0x05 | (10 << 16))
    await b.write(A_POLLTIME, 2 | (3 << 16))
    b.miso_fix = 1
    await b.write(A_LEN, 0)
    await b.write(A_CMD, pc)
    await b.idle(30)
    await b.write(A_CTRL, 0)
    await b.idle(60)
    await b.write(A_CMD, pc)        # busy and disabled: both error flags
    await b.idle(5)
    await b.write(A_CTRL, 1)
    await b.finish(limit=1500)
    b.miso_fix = None
    await b.cleanup()
    # different clocking / sample delays
    for sd in range(4):
        for dv in (0, 1, 2):
            await b.cfg(cpol=sd & 1, div=dv, sdly=sd, setup=1, hold=0, desel=0)
            await poll_case(b, 0x05, sd, 1, 1, dv & 1, 4, None, 0, None,
                            mkcmd(0x03, 0, 0, 0, 1, 0), 2)
    await b.idle(10)


@cocotb.test()
async def test_wide_values(dut):
    b = await boot(dut, 51)
    await b.write(A_IE, 0x3F)
    # DIV = 255, abort after a few cycles
    await b.cfg(div=255, setup=0, hold=0, desel=0)
    await b.write(A_CMD, mkcmd(0xAA))
    await b.idle(30)
    await b.write(A_CTRL, b.ctrlv(0x100))
    await b.finish(limit=1500)
    await b.cleanup()
    # DESEL = 255 and 0x80 between WREN and command frame
    await b.cfg(div=0, setup=0, hold=0, desel=255)
    await b.op(mkcmd(0x9F, 0, 0, 0, 0, 1), 0, 0)
    await b.cfg(div=0, setup=0, hold=0, desel=0x80)
    await b.op(mkcmd(0x9F, 0, 0, 0, 0, 1), 0, 0)
    await b.cfg(div=0, setup=0, hold=0, desel=40)
    await b.write(A_CMD, mkcmd(0x11))
    while b.m.seq != 0 and b.cyc < 100000:
        await b.tick()
    await b.write(A_CMD, mkcmd(0x22))      # must wait for deselect time
    await b.finish(limit=500)
    # SETUP / HOLD maximum
    await b.cfg(div=1, setup=15, hold=15, desel=3)
    await b.op(mkcmd(0x0B, 1, 8, 0, 0, 1), 0x123456, 2)
    await b.drain()
    # 16-bit LEN: big values, aborted
    await b.cfg(div=0, setup=0, hold=0, desel=0)
    await b.write(A_ADDR, 0)
    await b.write(A_LEN, 0xFFFF)
    await b.write(A_CMD, mkcmd(0x03))
    for k in range(60):
        await b.read(A_RX)
    await b.write(A_CTRL, b.ctrlv(0x100))
    await b.finish(limit=300)
    await b.cleanup()
    await b.write(A_LEN, 0x8000)
    for k in range(3):
        await b.write(A_TX, 0x40 + k)
    await b.write(A_CMD, mkcmd(0x02, 0, 0, 1))
    await b.idle(90)
    await b.write(A_CTRL, b.ctrlv(0x100))
    await b.finish(limit=300)
    await b.cleanup()
    # LEN crossing a byte boundary, completed
    await b.write(A_LEN, 0x0101)
    await b.write(A_CMD, mkcmd(0x03))
    t0 = b.cyc
    while b.m.seq != 0 and b.cyc - t0 < 9000:
        if b.m.rx:
            await b.read(A_RX)
        else:
            await b.tick(0, 0, 0, A_REMAIN, 0)
    await b.finish(limit=100)
    await b.drain()
    await b.cleanup()
    # INTERVAL = 255
    b.miso_fix = 1
    await poll_case(b, 0x05, 0, 255, 0, 0, 0, 1, 330, 0, mkcmd(0x9F, 0, 0, 0, 1, 0))
    # PRESC = 255
    await poll_case(b, 0x05, 0, 1, 255, 0, 2, 1, 0, 1, mkcmd(0x9F, 0, 0, 0, 1, 0), limit=2500)
    # 16-bit timeout counter
    await poll_case(b, 0x05, 0, 0, 0, 0, 0x0101, 1, 0, 1, mkcmd(0x9F, 0, 0, 0, 1, 0),
                    limit=1500)
    await poll_case(b, 0x05, 0, 3, 0, 0, 0xFFFF, 1, 0, 1, mkcmd(0x9F, 0, 0, 0, 1, 0),
                    limit=150)
    await poll_case(b, 0x05, 0, 3, 0, 1, 0x8000, 1, 0, 1, mkcmd(0x9F, 0, 0, 0, 1, 0),
                    limit=150)
    await b.cleanup()
    # POLLSTAT.COUNT saturation
    await b.write(A_POLLCFG, 0x05)
    await b.write(A_POLLTIME, 0)
    b.miso_fix = 1
    await b.write(A_CMD, mkcmd(0x9F, 0, 0, 0, 1, 0))
    t0 = b.cyc
    while b.m.pcount < 255 and b.m.seq != 0 and b.cyc - t0 < 12000:
        await b.tick(0, 0, 0, A_POLLSTAT, 0)
    await b.idle(130)
    b.miso_fix = 0
    await b.finish(limit=300)
    b.miso_fix = None
    await b.peek(A_POLLSTAT)
    await b.write(A_CMD, mkcmd(0x9F))      # COUNT cleared on accepted CMD
    await b.finish(limit=300)
    await b.idle(5)


@cocotb.test()
async def test_fifo_and_errors(dut):
    b = await boot(dut, 41)
    await b.write(A_IE, 0x3F)
    await b.read(A_RX)                       # underflow
    await b.idle(2)
    await b.write(A_ERR, 0x08)
    for i in range(10):
        await b.write(A_TX, 0x10 + i)
        await b.write(A_FIFOCTL, (i % 9) | ((8 - i % 9) << 8))
        await b.idle(1)
    for thr in range(16):
        await b.write(A_FIFOCTL, thr | (thr << 8))
        await b.idle(1)
    await b.write(A_ERR, 0x3B)
    await b.write(A_ERR, 0x04)
    await b.write(A_CMD, mkcmd(0x02, 0, 0, 1))     # EN = 0
    await b.idle(2)
    await b.write(A_CTRL, 0x400)
    await b.write(A_CTRL, 0x200)
    await b.write(A_ERR, 0x3F)
    await b.write(A_FIFOCTL, 0)
    await b.cfg(div=0, setup=0, hold=0, desel=0)
    # abort bit with BUSY=0 does nothing
    await b.write(A_CTRL, 0x101)
    await b.idle(3)
    # 8-byte write, bytes in order
    await b.op(mkcmd(0x02, 1, 0, 1), 0x0055AA, 8, [1, 2, 4, 8, 0x10, 0x20, 0x40, 0x80])
    # 12-byte write with slow feeding (TX stalls)
    await b.op(mkcmd(0x02, 0, 0, 1), 0, 12, [0xF0 + k for k in range(12)], pre=2)
    # read 8 bytes without popping, then thresholds
    await b.op(mkcmd(0x03, 1), 0x000100, 8, pop=False)
    for thr in range(10):
        await b.write(A_FIFOCTL, thr << 8)
        await b.idle(1)
    for i in range(10):
        await b.read(A_RX)
        await b.write(A_FIFOCTL, (7 - i % 8) << 8)
        await b.idle(1)
    await b.write(A_ERR, 0x3F)
    # read 11 bytes without popping: RX stall, then drain
    await b.write(A_LEN, 11)
    await b.write(A_CMD, mkcmd(0x03))
    await b.idle(260)
    await b.write(A_CMD, mkcmd(0x03))          # CMDBUSY
    await b.finish(limit=1500)
    await b.drain()
    await b.write(A_ERR, 0x01)
    # NOSTALL: TX underrun and RX overrun
    await b.cfg(nostall=1, div=0)
    await b.op(mkcmd(0x02, 0, 0, 1), 0, 3, [0x77])
    await b.cleanup()
    await b.op(mkcmd(0x03), 0, 10, pop=False)
    await b.cleanup()
    # switch NOSTALL on while waiting
    await b.cfg(nostall=0, div=0)
    await b.write(A_LEN, 2)
    await b.write(A_CMD, mkcmd(0x02, 0, 0, 1))
    await b.idle(40)
    await b.write(A_CTRL, 0x5)
    await b.finish(limit=300)
    await b.cleanup()
    # TXSTART
    await b.cfg(div=0)
    await b.write(A_FIFOCTL, 3 << 16)
    await b.write(A_LEN, 4)
    await b.write(A_CMD, mkcmd(0x02, 0, 0, 1))
    await b.idle(10)
    for k in range(3):
        await b.write(A_TX, 0x30 + k)
        await b.idle(5)
    await b.finish([0x99], limit=600)
    await b.op(mkcmd(0x03), 0, 2)              # read ignores TXSTART
    await b.drain()
    await b.op(mkcmd(0x04, 0, 0, 1), 0, 0)     # zero-length write ignores TXSTART
    await b.write(A_FIFOCTL, 8 << 16)
    await b.op(mkcmd(0x02, 0, 0, 1), 0, 8, [k for k in range(8)])
    await b.write(A_FIFOCTL, 12 << 16)
    await b.op(mkcmd(0x02, 0, 0, 1), 0, 1, [k for k in range(8)], limit=60)
    await b.cleanup()
    await b.idle(10)


@cocotb.test()
async def test_abort_sweep_write(dut):
    b = await boot(dut, 31)
    await b.write(A_IE, 0x3F)
    await b.cfg(cpol=0, div=0, setup=1, hold=1, desel=2)
    for d in range(0, 78):
        await b.write(A_LEN, 2)
        await b.write(A_TX, 0xA5 ^ d)
        await b.write(A_CMD, mkcmd(0x02, 0, 2, 1, 0, 1))
        await b.idle(d)
        await b.write(A_CTRL, b.ctrlv(0x100))
        await b.finish(limit=200)
        await b.cleanup()
    await b.idle(5)


@cocotb.test()
async def test_abort_sweep_poll(dut):
    b = await boot(dut, 32)
    await b.write(A_IE, 0x3F)
    await b.cfg(cpol=1, div=0, setup=0, hold=0, desel=1)
    await b.write(A_POLLCFG, 0x05 | (1 << 16))
    b.miso_fix = 1
    for d in range(0, 92):
        await b.write(A_POLLTIME, 1 | ((d & 1) << 8))
        await b.write(A_LEN, 1)
        await b.write(A_CMD, mkcmd(0x05, 0, 0, 0, 1, 0))
        await b.idle(d)
        await b.write(A_CTRL, b.ctrlv(0x100))
        await b.finish(limit=200)
        await b.cleanup()
    # abort around a timeout ending
    for d in range(0, 30):
        await b.write(A_POLLTIME, 0 | ((d & 1) << 8) | (2 << 16))
        await b.write(A_LEN, 0)
        await b.write(A_CMD, mkcmd(0x05, 0, 0, 0, 1, 0))
        await b.idle(40 + d)
        await b.write(A_CTRL, b.ctrlv(0x100))
        await b.finish(limit=300)
        await b.write(A_RIS, 0xF)
    b.miso_fix = None
    # RX full: abort in / around RXWAIT
    await b.cfg(cpol=0, div=0, setup=0, hold=0, desel=0)
    await b.op(mkcmd(0x03), 0, 8, pop=False)
    for d in range(0, 44, 1):
        await b.write(A_LEN, 1)
        await b.write(A_CMD, mkcmd(0x03))
        await b.idle(d)
        await b.write(A_CTRL, b.ctrlv(0x100))
        await b.finish(limit=200, pop=False)
        await b.cleanup(flush=0)
    await b.idle(5)


@cocotb.test()
async def test_coincidence_sweeps(dut):
    b = await boot(dut, 33)
    await b.write(A_IE, 0x3F)
    await b.cfg(div=0, setup=0, hold=0, desel=0)
    # RIS clear / abort / CMD write around the end of a short operation
    for d in range(10, 27):
        for what in range(3):
            await b.write(A_LEN, 0)
            await b.write(A_CMD, mkcmd(0x66))
            await b.idle(d)
            if what == 0:
                await b.write(A_RIS, 0xF)
            elif what == 1:
                await b.write(A_CTRL, b.ctrlv(0x100))
            else:
                await b.write(A_CMD, mkcmd(0x99))
            await b.finish(limit=200)
            await b.idle(3)
            await b.cleanup()
    # ERRSTAT clear around a NOSTALL TX stall
    await b.cfg(nostall=1, div=0)
    for d in range(10, 27):
        await b.write(A_LEN, 1)
        await b.write(A_CMD, mkcmd(0x02, 0, 0, 1))
        await b.idle(d)
        await b.write(A_ERR, 0x3F)
        await b.finish(limit=200)
        await b.cleanup()
    # ERRSTAT clear around a NOSTALL RX stall (RX FIFO kept full)
    await b.cfg(nostall=0, div=0)
    await b.op(mkcmd(0x03), 0, 8, pop=False)
    await b.cfg(nostall=1, div=0)
    for d in range(26, 42):
        await b.write(A_LEN, 1)
        await b.write(A_CMD, mkcmd(0x03))
        await b.idle(d)
        await b.write(A_ERR, 0x3F)
        await b.finish(limit=200, pop=False)
        await b.cleanup(flush=0)
    await b.cleanup()
    await b.cfg(nostall=0, div=0)
    # TX flush during a write
    for d in range(12, 42):
        await b.write(A_LEN, 2)
        await b.write(A_TX, 0xC0 | d)
        await b.write(A_TX, 0x3F ^ d)
        await b.write(A_CMD, mkcmd(0x02, 0, 0, 1))
        await b.idle(d)
        await b.write(A_CTRL, b.ctrlv(0x200))
        await b.finish(limit=80)
        await b.cleanup()
    # RX flush during a read
    for d in range(28, 58):
        await b.write(A_LEN, 2)
        await b.write(A_CMD, mkcmd(0x03))
        await b.idle(d)
        await b.write(A_CTRL, b.ctrlv(0x400))
        await b.finish(limit=120, pop=False)
        await b.idle(2)
        await b.peek(A_RX)
        await b.cleanup()
    # TXDATA write at level 8 around the engine's fetch
    for d in range(8, 30):
        await b.write(A_LEN, 3)
        for k in range(8):
            await b.tick(1, 1, 1, A_TX, 0x80 + k + d)
        await b.write(A_CMD, mkcmd(0x02, 0, 0, 1))
        await b.idle(d)
        await b.tick(1, 1, 1, A_TX, 0xEE)
        await b.finish(limit=200)
        await b.cleanup()
    # RXDATA pop on an empty FIFO around the engine's store
    for d in range(26, 44):
        await b.write(A_LEN, 2)
        await b.write(A_CMD, mkcmd(0x03))
        await b.idle(d)
        await b.tick(1, 1, 0, A_RX, 0)
        await b.finish(limit=200, pop=False)
        await b.cleanup()
    await b.idle(5)


@cocotb.test()
async def test_rx_full_pop_sweep(dut):
    b = await boot(dut, 34)
    await b.write(A_IE, 0x3F)
    await b.cfg(div=0, setup=0, hold=0, desel=0)
    for lvl in (7, 8):
        for d in range(0, 19):
            await b.write(A_LEN, 10)
            await b.write(A_CMD, mkcmd(0x03))
            t0 = b.cyc
            while len(b.m.rx) < lvl and b.m.seq != 0 and b.cyc - t0 < 400:
                await b.tick()
            await b.idle(d)
            await b.tick(1, 1, 0, A_RX, 0)
            await b.idle(20)
            await b.finish(limit=600)
            await b.drain()
            await b.cleanup()
    await b.idle(5)


@cocotb.test()
async def test_reset_mid_operation(dut):
    b = await boot(dut, 77)
    p = prof(poll=0.5, wren=0.5, wd=600)
    for i in range(10):
        await b.write(A_IE, 0x3F)
        await b.write(A_CTRL, 1 | ((i & 1) << 1))
        await b.write(A_TX, 0x5A)
        await b.write(A_LEN, 3)
        await b.write(A_ADDR, 0xDEADBEEF)
        await b.write(A_CMD, mkcmd(0xC3, 2, 3, i & 1, 1, 1))
        await b.agent(40 + 37 * i, p)
        await b.reset_pulse(i & 1)
        for a in ALLREGS:
            v = await b.peek(a)
            assert v == RESET_VALUES[a], f"after reset {hex(a)} = {hex(v)}"
        await b.idle(6)
        await b.agent(150, p)
        await b.reset_pulse((i >> 1) & 1)
        await b.idle(3)
    await b.idle(10)


async def random_run(dut, seed, ncyc, miso_p, p):
    b = await boot(dut, seed, miso_p)
    await b.idle(2)
    await b.write(A_CTRL, 1)
    await b.write(A_CLKDIV, 0)
    await b.write(A_IE, b.rng.getrandbits(6))
    await b.agent(ncyc, p)
    # let things settle, still compared against the model
    await b.finish(limit=500)
    for a in ALLREGS:
        await b.peek(a)


@cocotb.test()
async def test_random_default(dut):
    await random_run(dut, 101, 8000, 0.5, prof())


@cocotb.test()
async def test_random_poll(dut):
    await random_run(dut, 102, 8000, 0.75,
                     prof(poll=0.85, wren=0.5, lens=(0, 0, 1, 1, 2, 3), wd=900,
                          wts=[30, 5, 10, 10, 14, 14, 1, 1, 3]))


@cocotb.test()
async def test_random_stall(dut):
    await random_run(dut, 103, 8000, 0.5,
                     prof(feed=0.05, drain=0.05, rxhi=8, nostall=0.5, wd=400,
                          wts=[30, 5, 6, 5, 14, 10, 1, 1, 4], lens=(1, 2, 3, 4, 9, 12, 20)))


@cocotb.test()
async def test_random_write(dut):
    await random_run(dut, 104, 8000, 0.5,
                     prof(dirw=0.9, b2b=0.6, poll=0.2, nostall=0.15,
                          wts=[25, 5, 25, 4, 12, 9, 1, 2, 3], txstart=(0, 0, 1, 2, 4, 8, 9)))


@cocotb.test()
async def test_random_read(dut):
    await random_run(dut, 105, 9000, 0.5,
                     prof(dirw=0.1, b2b=0.5, poll=0.2, divs=(0, 0, 1, 2, 3, 4, 6),
                          wts=[25, 5, 4, 22, 12, 12, 1, 1, 3], rxhi=7, drain=0.3, wd=2500))


@cocotb.test()
async def test_random_abort(dut):
    await random_run(dut, 106, 8000, 0.6,
                     prof(cmdbusy=0.5, en=0.75, poll=0.5, wren=0.5,
                          wts=[22, 6, 10, 8, 16, 12, 6, 4, 5], wd=700))


@cocotb.test()
async def test_random_mixed(dut):
    await random_run(dut, 107, 8000, 0.65,
                     prof(poll=0.5, wren=0.4, nostall=0.35, divs=(0, 0, 1, 1, 2),
                          tmo=(0, 1, 1, 2, 3, 4), presc=(0, 0, 0, 1, 3),
                          wts=[28, 6, 14, 12, 14, 12, 2, 2, 4], wd=1000))
