import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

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

ALL_ADDRS = list(range(0, 0x4C, 4)) + [0x4C, 0x50]
CFG_NAMES = ["ctrl", "clkdiv", "cstime", "fifoctl", "pollcfg", "polltime",
             "wrenop", "ie", "addr", "len"]


# ----------------------------------------------------------------------------
# Cycle-accurate reference model (built from the specification)
# ----------------------------------------------------------------------------
class Model:
    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.clkdiv = 3
        self.cstime = 0x00030101
        self.cmd = 0
        self.addr = 0
        self.len = 0
        self.fifoctl = 0
        self.errstat = 0
        self.pollcfg = 0x00100005
        self.polltime = 0xF
        self.wrenop = 6
        self.ie = 0
        self.ris = 0
        self.pstatus = 0
        self.pcount = 0
        self.tocnt = 0
        self.armed = 0
        self.tx = []
        self.rx = []
        self.seq = 0
        self.abortp = 0
        self.cmd_addr = 0
        self.cmd_len = 0
        self.state = 0
        self.ptimer = 0
        self.bitcnt = 0
        self.phase = 0
        self.remain = 0
        self.desel = 0
        self.cs_n = 1
        self.actpol = 0
        self.txbyte = 0
        self.opcode = 0
        self.ftype = 0
        self.s1 = 0
        self.s2 = 0
        self.shift = 0
        self.hist = [False, False, False]
        self.presc = 0
        self.interval = 0
        self.irq = 0
        self.pend = 0
        self.p_div = 0
        self.p_hold = 0
        self.p_txlvl = 0
        self.p_rxlvl = 0
        self.p_shift = 0
        self.t_pop = False
        self.t_push = None
        self.t_err = 0
        self.t_stall = False

    # ---- visible values
    def ris_val(self):
        f = self.fifoctl
        v = self.ris
        if self.errstat:
            v |= 2
        if len(self.tx) <= (f & 0xF):
            v |= 0x10
        if len(self.rx) > ((f >> 8) & 0xF):
            v |= 0x20
        return v

    def texp(self):
        return 1 if (self.armed and self.tocnt == 0) else 0

    def status(self):
        txl = len(self.tx)
        rxl = len(self.rx)
        v = 1 if self.seq != 0 else 0
        v |= (0 if self.cs_n else 1) << 1
        v |= (1 if self.desel != 0 else 0) << 2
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

    def prdata(self, paddr):
        idx = (paddr >> 2) & 0x3FF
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
            return self.len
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
        if self.state in (2, 3):
            if self.phase == 0:
                return (self.opcode >> self.bitcnt) & 1
            if self.phase == 1:
                return (self.cmd_addr >> self.bitcnt) & 1
            if self.phase == 3 and self.ftype == 2 and ((self.cmd >> 14) & 1):
                return (self.txbyte >> self.bitcnt) & 1
        return 0

    # ---- engine helpers
    def start_bit(self):
        self.state = 2
        self.ptimer = self.p_div

    def enter_hold(self):
        self.state = 6
        self.ptimer = self.p_hold

    def fetch(self):
        if self.p_txlvl > 0:
            self.t_pop = True
            self.txbyte = self.tx[0]
            self.bitcnt = 7
            self.start_bit()
        else:
            self.state = 4
            if self.nostall:
                self.t_err |= 0x10
                self.t_stall = True

    def store(self):
        if self.ftype == 4:
            self.remain = (self.remain - 1) & 0xFFFF
            self.enter_hold()
        elif self.p_rxlvl < 8:
            self.t_push = self.p_shift
            was = self.remain
            self.remain = (was - 1) & 0xFFFF
            if was == 1:
                self.enter_hold()
            else:
                self.bitcnt = 7
                self.start_bit()
        else:
            self.state = 5
            if self.nostall:
                self.t_err |= 0x20
                self.t_stall = True

    def data_follows(self, dirw):
        self.phase = 3
        if dirw:
            self.fetch()
        else:
            self.bitcnt = 7
            self.start_bit()

    def dummy_follows(self, dummy):
        self.phase = 2
        self.bitcnt = dummy - 1
        self.start_bit()

    def end_field(self):
        iscmd = self.ftype == 2
        al = (self.cmd >> 8) & 3
        dummy = ((self.cmd >> 10) & 0xF) if iscmd else 0
        dirw = iscmd and ((self.cmd >> 14) & 1) == 1
        ph = self.phase
        if ph == 0:
            if iscmd and al in (1, 2):
                self.phase = 1
                self.bitcnt = 23 if al == 1 else 31
                self.start_bit()
            elif dummy:
                self.dummy_follows(dummy)
            elif self.remain != 0:
                self.data_follows(dirw)
            else:
                self.enter_hold()
        elif ph == 1:
            if dummy:
                self.dummy_follows(dummy)
            elif self.remain != 0:
                self.data_follows(dirw)
            else:
                self.enter_hold()
        elif ph == 2:
            if self.remain != 0:
                self.data_follows(dirw)
            else:
                self.enter_hold()
        else:
            if dirw:
                was = self.remain
                self.remain = (was - 1) & 0xFFFF
                if was == 1:
                    self.enter_hold()
                else:
                    self.fetch()
            else:
                self.store()

    # ---- one rising edge
    def step(self, psel, pen, pwr, paddr, pwdata, miso):
        idx = (paddr >> 2) & 0x3FF
        wr = bool(psel and pen and pwr)
        rd = bool(psel and pen and not pwr)
        seq = self.seq
        st = self.state
        ab = self.abortp
        busy = seq != 0
        self.p_txlvl = len(self.tx)
        self.p_rxlvl = len(self.rx)
        self.p_div = self.clkdiv & 0xFF
        sdly = (self.clkdiv >> 8) & 3
        setup = self.cstime & 0xF
        self.p_hold = (self.cstime >> 8) & 0xF
        deselv = (self.cstime >> 16) & 0xFF
        self.p_shift = self.shift
        texp = self.texp()
        irq_n = 1 if (self.ris_val() & self.ie) else 0
        tick = bool(self.en and self.presc == 0)
        cs_pre = self.cs_n
        desel_pre = self.desel
        pbit = (self.pollcfg >> 8) & 7
        pint = (self.pollcfg >> 16) & 0xFF
        presc_v = self.polltime & 0xFF
        tosel = (self.polltime >> 8) & 1
        tmo = (self.polltime >> 16) & 0xFFFF
        txstart = (self.fifoctl >> 16) & 0xF
        en_pre = self.en
        self.t_pop = False
        self.t_push = None
        self.t_err = 0
        self.t_stall = False
        frame_end = False
        rise = False

        # ---------------- frame engine
        if st == 0:
            req = seq in (1, 2, 4)
            lvl_ok = True
            if seq == 2 and ((self.cmd >> 14) & 1) and self.cmd_len != 0:
                lvl_ok = self.p_txlvl >= txstart
            if req and not ab and desel_pre == 0 and lvl_ok:
                self.cs_n = 0
                self.state = 1
                self.ptimer = setup
                self.phase = 0
                self.bitcnt = 7
                self.ftype = seq
                if seq == 1:
                    self.remain = 0
                    self.opcode = self.wrenop
                elif seq == 2:
                    self.remain = self.cmd_len
                    self.opcode = self.cmd & 0xFF
                else:
                    self.remain = 1
                    self.opcode = self.pollcfg & 0xFF
        elif st == 1:
            if ab:
                self.enter_hold()
            elif self.ptimer == 0:
                self.start_bit()
            else:
                self.ptimer -= 1
        elif st == 2:
            if self.ptimer == 0:
                self.state = 3
                self.ptimer = self.p_div
                rise = True
            else:
                self.ptimer -= 1
        elif st == 3:
            if self.ptimer != 0:
                self.ptimer -= 1
            elif ab:
                self.enter_hold()
            elif self.bitcnt != 0:
                self.bitcnt -= 1
                self.start_bit()
            else:
                self.end_field()
        elif st == 4:
            if ab:
                self.enter_hold()
            else:
                self.fetch()
        elif st == 5:
            if ab:
                self.enter_hold()
            else:
                self.store()
        else:
            if self.ptimer == 0:
                self.cs_n = 1
                self.state = 0
                frame_end = True
            else:
                self.ptimer -= 1

        if frame_end:
            self.desel = deselv
        elif desel_pre != 0:
            self.desel = desel_pre - 1

        # ---------------- receive path
        evs = [rise] + self.hist
        if evs[sdly]:
            self.shift = ((self.p_shift << 1) | self.s2) & 0xFF
        self.hist = evs[:3]
        self.s2 = self.s1
        self.s1 = 1 if miso else 0

        if cs_pre:
            self.actpol = self.cpol

        # ---------------- sequencer
        end = 0
        nseq = seq
        pstart = False
        enter3 = False
        evaluated = False
        accepted = False
        cmd_wr = wr and idx == 4
        if seq == 0:
            if cmd_wr and en_pre:
                accepted = True
                self.cmd = pwdata & 0x1FFFF
                self.cmd_addr = self.addr
                self.cmd_len = self.len
                self.pcount = 0
                nseq = 1 if ((pwdata >> 16) & 1) else 2
        elif seq == 3:
            if ab:
                end = 8
            elif texp:
                end = 4
            elif self.interval == 0:
                nseq = 4
        else:
            if frame_end:
                if ab:
                    end = 8
                elif seq == 1:
                    nseq = 2
                elif seq == 2:
                    if (self.cmd >> 15) & 1:
                        nseq = 3
                        pstart = True
                    else:
                        end = 1
                else:
                    evaluated = True
                    self.pstatus = self.p_shift
                    if self.pcount != 255:
                        self.pcount += 1
                    if not ((self.p_shift >> pbit) & 1):
                        end = 1
                    elif texp:
                        end = 4
                    else:
                        nseq = 3
                        enter3 = True
            elif ab and st == 0:
                end = 8
        if cmd_wr and not accepted:
            if busy:
                self.t_err |= 1
            if not en_pre:
                self.t_err |= 2
        if end:
            nseq = 0
        self.seq = nseq

        # ---------------- poll counters
        if pstart or enter3:
            self.interval = pint
        elif tick and seq == 3 and self.interval != 0:
            self.interval -= 1
        if pstart:
            self.tocnt = tmo
            self.armed = 1 if tmo != 0 else 0
        elif tosel == 0:
            if tick and seq in (3, 4) and self.tocnt != 0:
                self.tocnt -= 1
        else:
            if evaluated and self.tocnt != 0:
                self.tocnt -= 1
        if (not en_pre) or self.presc == 0:
            self.presc = presc_v
        else:
            self.presc -= 1

        # ---------------- abort pending
        abort_wr = wr and idx == 0 and ((pwdata >> 8) & 1) and busy
        if end:
            self.abortp = 0
        else:
            self.abortp = 1 if (ab or abort_wr or self.t_stall) else 0

        # ---------------- FIFOs
        tx_push = None
        if wr and idx == 8:
            if self.p_txlvl < 8:
                tx_push = pwdata & 0xFF
            else:
                self.t_err |= 4
        rx_pop = False
        if rd and idx == 9:
            if self.p_rxlvl > 0:
                rx_pop = True
            else:
                self.t_err |= 8
        if self.t_pop:
            self.tx.pop(0)
        if tx_push is not None:
            self.tx.append(tx_push)
        if wr and idx == 0 and ((pwdata >> 9) & 1):
            self.tx = []
        if rx_pop:
            self.rx.pop(0)
        if self.t_push is not None:
            self.rx.append(self.t_push)
        if wr and idx == 0 and ((pwdata >> 10) & 1):
            self.rx = []

        # ---------------- errors / interrupts
        if wr and idx == 11:
            self.errstat &= ~(pwdata & 0x3F)
        self.errstat = (self.errstat | self.t_err) & 0x3F
        if wr and idx == 17:
            self.ris &= ~(pwdata & 0xD)
        self.ris |= self.pend
        self.pend = end
        self.irq = irq_n

        # ---------------- plain register writes
        if wr:
            if idx == 0:
                self.en = pwdata & 1
                self.cpol = (pwdata >> 1) & 1
                self.nostall = (pwdata >> 2) & 1
            elif idx == 2:
                self.clkdiv = pwdata & 0x3FF
            elif idx == 3:
                self.cstime = pwdata & 0x00FF0F0F
            elif idx == 5:
                self.addr = pwdata & 0xFFFFFFFF
            elif idx == 6:
                self.len = pwdata & 0xFFFF
            elif idx == 10:
                self.fifoctl = pwdata & 0x000F0F0F
            elif idx == 12:
                self.pollcfg = pwdata & 0x00FF07FF
            elif idx == 13:
                self.polltime = pwdata & 0xFFFF01FF
            elif idx == 15:
                self.wrenop = pwdata & 0xFF
            elif idx == 16:
                self.ie = pwdata & 0x3F


def val(h):
    v = h.value
    try:
        return int(v)
    except ValueError:
        return -1


W_COOP = {"idle": 60, "tx": 8, "rx": 8, "rd": 4, "miso": 1}
W_STALL = {"idle": 70, "tx": 3, "rx": 3, "rd": 3, "flush": 1, "clr": 2, "ctrl": 1}
W_ABORT = {"idle": 60, "tx": 8, "rx": 8, "rd": 4, "miso": 1, "abort": 1.5, "cmd": 1}
W_CHAOS = {"idle": 50, "tx": 8, "rx": 8, "abort": 0.7, "flush": 2, "cmd": 2,
           "clr": 3, "cfg": 4, "rd": 6, "miso": 2, "ctrl": 1, "junkwr": 2}


# ----------------------------------------------------------------------------
# Driver / checker
# ----------------------------------------------------------------------------
class Drv:
    def init(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.miso_mode = 2
        self.miso = 0
        self.cycles = 0
        self.paddr = 0
        self.p_feed = 0.6
        self.p_nostall = 0.0
        self.p_poll = 0.3
        self.p_wren = 0.3
        self.p_fast = 0.3

    def next_miso(self):
        mode = self.miso_mode
        if mode == 0:
            self.miso = 0
        elif mode == 1:
            self.miso = 1
        elif mode == 2:
            self.miso = self.rng.getrandbits(1)
        else:
            if self.rng.random() < 0.2:
                self.miso ^= 1
        return self.miso

    def pick_addr(self):
        rng = self.rng
        r = rng.random()
        if r < 0.35:
            a = A_STATUS
        elif r < 0.9:
            a = rng.choice(ALL_ADDRS)
        else:
            a = rng.randrange(0, 0x1000)
        if rng.random() < 0.3:
            a |= rng.getrandbits(20) << 12
        if rng.random() < 0.2:
            a |= rng.randrange(4)
        return a

    def check(self):
        d = self.dut
        m = self.m
        exp = (m.sck(), m.cs_n, m.mosi(), m.irq, 1, m.prdata(self.paddr))
        got = (val(d.sck_o), val(d.cs_n_o), val(d.mosi_o), val(d.IRQ),
               val(d.PREADY), val(d.PRDATA))
        assert got == exp, (
            "mismatch at cycle %d paddr=0x%x: got sck=%d cs_n=%d mosi=%d irq=%d "
            "pready=%d prdata=0x%x, expected sck=%d cs_n=%d mosi=%d irq=%d "
            "pready=%d prdata=0x%x" % ((self.cycles, self.paddr) + got + exp))

    async def tick(self, psel=0, pen=None, pwr=None, paddr=None, pwdata=None):
        rng = self.rng
        d = self.dut
        if paddr is None:
            paddr = self.pick_addr()
        if pwdata is None:
            pwdata = rng.getrandbits(32)
        if pen is None:
            pen = rng.getrandbits(1) if rng.random() < 0.3 else 0
        if pwr is None:
            pwr = rng.getrandbits(1) if rng.random() < 0.3 else 0
        miso = self.next_miso()
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = paddr
        d.PWDATA.value = pwdata
        d.miso_i.value = miso
        self.paddr = paddr
        await RisingEdge(d.PCLK)
        self.m.step(psel, pen, pwr, paddr, pwdata, miso)
        await FallingEdge(d.PCLK)
        self.cycles += 1
        self.check()

    async def idle(self, n):
        for i in range(n):
            await self.tick()

    async def write(self, addr, data, fast=False):
        if not fast:
            await self.tick(1, 0, 1, addr, data)
        await self.tick(1, 1, 1, addr, data)

    async def rwrite(self, addr, data):
        await self.write(addr, data, fast=self.rng.random() < self.p_fast)

    async def read(self, addr, fast=False):
        if not fast:
            await self.tick(1, 0, 0, addr)
        await self.tick(1, 1, 0, addr)

    async def areset(self, high_phase):
        d = self.dut
        if high_phase:
            d.PSEL.value = 0
            d.PENABLE.value = 0
            d.PWRITE.value = 0
            await RisingEdge(d.PCLK)
        await Timer(2, "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.check()
        await FallingEdge(d.PCLK)
        self.check()
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = A_CLKDIV
        d.PWDATA.value = 0x3FF
        d.miso_i.value = 1
        self.paddr = A_CLKDIV
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        self.check()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PRESETn.value = 1

    # ---- value generators
    def ctrl_keep(self):
        m = self.m
        return m.en | (m.cpol << 1) | (m.nostall << 2)

    def g_ctrl(self):
        rng = self.rng
        en = 1 if rng.random() < 0.95 else 0
        cpol = rng.getrandbits(1)
        ns = 1 if rng.random() < self.p_nostall else 0
        return en | (cpol << 1) | (ns << 2) | (rng.getrandbits(32) & 0xFFFFF8F8)

    def g_clkdiv(self):
        rng = self.rng
        div = rng.choice([0, 0, 1, 1, 2, 3])
        if rng.random() < 0.03:
            div = rng.randrange(4, 30)
        return div | (rng.randrange(4) << 8) | (rng.getrandbits(22) << 10)

    def g_cstime(self):
        rng = self.rng
        su = rng.randrange(4)
        ho = rng.randrange(4)
        de = rng.randrange(6)
        if rng.random() < 0.03:
            su = rng.randrange(16)
        if rng.random() < 0.03:
            ho = rng.randrange(16)
        if rng.random() < 0.04:
            de = rng.randrange(60)
        return (su | (ho << 8) | (de << 16)) | (rng.getrandbits(32) & 0xFF00F0F0)

    def g_fifoctl(self):
        rng = self.rng
        ts = 0 if rng.random() < 0.5 else rng.randrange(4)
        if rng.random() < 0.03:
            ts = rng.randrange(16)
        v = rng.randrange(10) | (rng.randrange(10) << 8) | (ts << 16)
        return v | (rng.getrandbits(32) & 0xFFF0F0F0)

    def g_pollcfg(self):
        rng = self.rng
        iv = rng.randrange(4)
        if rng.random() < 0.03:
            iv = rng.randrange(40)
        v = rng.getrandbits(8) | (rng.randrange(8) << 8) | (iv << 16)
        return v | (rng.getrandbits(32) & 0xFF00F800)

    def g_polltime(self):
        rng = self.rng
        pr = rng.randrange(3)
        if rng.random() < 0.02:
            pr = rng.randrange(60)
        to = rng.randrange(7)
        if rng.random() < 0.04:
            to = rng.getrandbits(16)
        v = pr | (rng.getrandbits(1) << 8) | (to << 16)
        return v | (rng.getrandbits(32) & 0x0000FE00)

    def g_len(self):
        rng = self.rng
        n = rng.randrange(12)
        if rng.random() < 0.04:
            n = rng.getrandbits(16)
        return n | (rng.getrandbits(16) << 16)

    def g_cmd(self):
        rng = self.rng
        dummy = 0 if rng.random() < 0.5 else rng.randrange(16)
        v = rng.getrandbits(8) | (rng.randrange(4) << 8) | (dummy << 10)
        v |= rng.getrandbits(1) << 14
        if rng.random() < self.p_poll:
            v |= 1 << 15
        if rng.random() < self.p_wren:
            v |= 1 << 16
        return v | (rng.getrandbits(15) << 17)

    def gen(self, name):
        rng = self.rng
        if name == "ctrl":
            return A_CTRL, self.g_ctrl()
        if name == "clkdiv":
            return A_CLKDIV, self.g_clkdiv()
        if name == "cstime":
            return A_CSTIME, self.g_cstime()
        if name == "fifoctl":
            return A_FIFOCTL, self.g_fifoctl()
        if name == "pollcfg":
            return A_POLLCFG, self.g_pollcfg()
        if name == "polltime":
            return A_POLLTIME, self.g_polltime()
        if name == "wrenop":
            return A_WRENOP, rng.getrandbits(32)
        if name == "ie":
            return A_IE, rng.getrandbits(32)
        if name == "addr":
            return A_ADDR, rng.getrandbits(32)
        return A_LEN, self.g_len()

    async def random_cfg(self, p):
        rng = self.rng
        names = list(CFG_NAMES)
        rng.shuffle(names)
        for name in names:
            if rng.random() < p:
                a, v = self.gen(name)
                await self.rwrite(a, v)

    async def do_action(self, act):
        rng = self.rng
        if act == "idle":
            await self.tick()
        elif act == "tx":
            await self.rwrite(A_TXDATA, rng.getrandbits(32))
        elif act == "rx":
            await self.read(A_RXDATA, fast=rng.random() < self.p_fast)
        elif act == "abort":
            await self.rwrite(A_CTRL, self.ctrl_keep() | 0x100)
        elif act == "flush":
            await self.rwrite(A_CTRL, self.ctrl_keep() | rng.choice([0x200, 0x400, 0x600]))
        elif act == "cmd":
            await self.rwrite(A_CMD, self.g_cmd())
        elif act == "clr":
            await self.rwrite(rng.choice([A_ERRSTAT, A_RIS]), rng.getrandbits(32))
        elif act == "cfg":
            a, v = self.gen(rng.choice(CFG_NAMES[1:]))
            await self.rwrite(a, v)
        elif act == "ctrl":
            await self.rwrite(A_CTRL, self.g_ctrl())
        elif act == "rd":
            await self.read(self.pick_addr(), fast=rng.random() < self.p_fast)
        elif act == "junkwr":
            a = rng.choice(ALL_ADDRS[:19]) | (1 << rng.randrange(7, 12))
            await self.rwrite(a, rng.getrandbits(32))
        else:
            self.miso_mode = rng.randrange(4)

    async def wait_idle(self, limit=1500):
        n = 0
        while self.m.seq != 0 and n < limit:
            await self.tick()
            n += 1

    async def wait_desel(self, limit=400):
        n = 0
        while (self.m.desel != 0 or self.m.seq != 0) and n < limit:
            await self.tick()
            n += 1

    async def run_op(self, cmdval, w, maxcyc=700):
        m = self.m
        rng = self.rng
        await self.write(A_CMD, cmdval)
        t0 = self.cycles
        keys = list(w.keys())
        wts = [w[k] for k in keys]
        while m.seq != 0:
            if self.cycles - t0 > maxcyc:
                await self.write(A_CTRL, self.ctrl_keep() | 0x100)
                await self.wait_idle()
                break
            st = m.state
            if st == 4 and rng.random() < self.p_feed:
                await self.rwrite(A_TXDATA, rng.getrandbits(32))
                continue
            if st == 5 and rng.random() < self.p_feed:
                await self.read(A_RXDATA)
                continue
            act = rng.choices(keys, wts)[0]
            await self.do_action(act)
        if rng.random() < 0.3:
            await self.write(A_RIS, rng.getrandbits(32), fast=True)

    async def measure(self, cmdval):
        await self.write(A_CMD, cmdval)
        k = 0
        ev = []
        prev = self.m.seq
        while self.m.seq != 0 and k < 3000:
            await self.tick()
            k += 1
            if self.m.seq != prev:
                ev.append(k)
                prev = self.m.seq
        return ev

    async def inject(self, cmdval, k_target, addr, data):
        await self.write(A_CMD, cmdval)
        for i in range(k_target - 1):
            await self.tick()
        await self.write(addr, data, fast=True)
        await self.wait_idle(3000)
        await self.idle(4)


async def make(dut, seed):
    drv = Drv()
    drv.init(dut, seed)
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
    drv.paddr = 0
    drv.check()
    dut.PRESETn.value = 1
    return drv


async def random_test(dut, seed, budget, w, p_feed, p_nostall, p_poll, p_wren, p_cfg):
    drv = await make(dut, seed)
    rng = drv.rng
    drv.p_feed = p_feed
    drv.p_nostall = p_nostall
    drv.p_poll = p_poll
    drv.p_wren = p_wren
    await drv.idle(3)
    await drv.write(A_CTRL, 1)
    while drv.cycles < budget:
        await drv.random_cfg(p_cfg)
        if not drv.m.en and rng.random() < 0.9:
            await drv.write(A_CTRL, drv.ctrl_keep() | 1)
        if rng.random() < 0.6:
            n = rng.randrange(0, 5)
            if rng.random() < 0.1:
                n = rng.randrange(8, 11)
            for i in range(n):
                await drv.rwrite(A_TXDATA, rng.getrandbits(32))
        if rng.random() < 0.3:
            n = 0
            while drv.m.rx and n < 10:
                await drv.read(A_RXDATA)
                n += 1
        if rng.random() < 0.2:
            await drv.rwrite(A_ERRSTAT, rng.getrandbits(32))
        drv.miso_mode = rng.randrange(4)
        await drv.run_op(drv.g_cmd(), w)
        await drv.idle(rng.randrange(0, 8))
        if rng.random() < 0.2:
            await drv.wait_desel()
    await drv.idle(5)


# ----------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_and_registers(dut):
    drv = await make(dut, 101)
    rng = drv.rng
    for a in range(0, 0x60, 4):
        await drv.tick(0, 0, 0, a, 0)
    for a in [0x4C, 0x100, 0xFFC, 0x804, 0x1004, 0xFFFF0008, 0x0B, 0x7FFFF00E, 0x444, 0x84]:
        await drv.tick(0, 0, 0, a, 0)
    rw = [A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_FIFOCTL, A_POLLCFG, A_POLLTIME, A_WRENOP, A_IE]
    # writes without PENABLE / PSEL must do nothing
    for a in rw:
        await drv.tick(1, 0, 1, a, 0xFFFFFFFF)
        await drv.tick(0, 1, 1, a, 0xFFFFFFFF)
        await drv.tick(1, 1, 0, a, 0xFFFFFFFF)
    for a in range(0, 0x4C, 4):
        await drv.tick(0, 0, 0, a, 0)
    for pat in [0xFFFFFFFF, 0x00000000, 0xAAAAAAAA, 0x55555555]:
        for a in rw:
            await drv.write(a, pat)
            await drv.read(a)
        for a in range(0, 0x4C, 4):
            await drv.tick(0, 0, 0, a, 0)
    # read-only / unmapped writes
    for a in [A_STATUS, A_REMAIN, A_RXDATA, A_POLLSTAT, A_MIS, 0x4C, 0x50, 0xFFC]:
        await drv.write(a, 0xFFFFFFFF)
    for a in range(0, 0x4C, 4):
        for b in range(7, 12):
            await drv.write(a | (1 << b), rng.getrandbits(32), fast=True)
    for a in range(0, 0x4C, 4):
        await drv.tick(0, 0, 0, a, 0)
    # CTRL patterns (EN=0 CMD write -> CMDDIS)
    await drv.write(A_CMD, 0x1FFFF)
    await drv.read(A_ERRSTAT)
    await drv.write(A_CTRL, 0xFFFFF8FE)
    await drv.read(A_CTRL)
    await drv.write(A_CMD, 0x0009F)
    await drv.write(A_ERRSTAT, 0x2)
    await drv.write(A_CTRL, 0x706)
    await drv.read(A_CTRL)
    await drv.write(A_CTRL, 0x2)
    await drv.write(A_CTRL, 0x4)
    await drv.write(A_CTRL, 0x0)
    # random write/read rounds
    for i in range(150):
        a = rng.choice(rw)
        await drv.rwrite(a | (rng.getrandbits(20) << 12) | rng.randrange(4), rng.getrandbits(32))
        await drv.idle(rng.randrange(3))
    # FIFO level / threshold behaviour without any operation
    await drv.write(A_IE, 0x3F)
    for i in range(10):
        await drv.write(A_TXDATA, 0x100 + i * 17)
        await drv.tick(0, 0, 0, A_STATUS, 0)
        await drv.tick(0, 0, 0, A_RIS, 0)
    for thr in range(0, 16):
        await drv.write(A_FIFOCTL, thr | (thr << 8))
        await drv.tick(0, 0, 0, A_RIS, 0)
        await drv.tick(0, 0, 0, A_MIS, 0)
    await drv.read(A_RXDATA)
    await drv.read(A_ERRSTAT)
    for b in range(6):
        await drv.write(A_ERRSTAT, 1 << b)
        await drv.read(A_ERRSTAT)
    await drv.write(A_CTRL, 0x200)
    await drv.idle(4)
    await drv.write(A_CTRL, 0x100)
    await drv.idle(6)


@cocotb.test()
async def test_basic_ops(dut):
    drv = await make(dut, 202)
    rng = drv.rng
    drv.p_fast = 0.0
    await drv.write(A_CTRL, 1)
    await drv.write(A_IE, 0x0D)
    for cpol in (0, 1):
        await drv.write(A_CTRL, 1 | (cpol << 1))
        drv.miso_mode = 2
        await drv.run_op(0x9F, W_COOP, 2500)
        await drv.idle(8)
        await drv.write(A_RIS, 0x1)
        await drv.write(A_ADDR, 0x123456 if cpol == 0 else 0xA5C3F00F)
        await drv.write(A_LEN, 3)
        await drv.run_op(0x03 | (1 << 8), W_COOP, 2500)
        await drv.idle(6)
        for i in range(4):
            await drv.read(A_RXDATA)
        await drv.write(A_LEN, 4)
        for i in range(4):
            await drv.write(A_TXDATA, rng.getrandbits(8))
        await drv.run_op(0x02 | (1 << 8) | (1 << 14), W_COOP, 2500)
        await drv.idle(6)
        await drv.write(A_ADDR, 0xDEADBEEF)
        await drv.write(A_LEN, 9)
        await drv.run_op(0x0C | (2 << 8) | (8 << 10), W_COOP, 3500)
        await drv.idle(6)
        for i in range(9):
            await drv.read(A_RXDATA)
        await drv.write(A_LEN, 2)
        await drv.write(A_POLLTIME, 0x00030001)
        await drv.write(A_POLLCFG, 0x00020005)
        drv.miso_mode = 3
        await drv.write(A_TXDATA, 0x5A)
        await drv.write(A_TXDATA, 0xC3)
        await drv.run_op(0x02 | (1 << 8) | (1 << 14) | (1 << 15) | (1 << 16), W_COOP, 4000)
        await drv.idle(6)
        await drv.write(A_RIS, 0xF)
        await drv.write(A_LEN, 1)
        await drv.run_op(0x5A | (3 << 8) | (1 << 10), W_COOP, 2500)
        await drv.idle(6)
        await drv.write(A_LEN, 0)
        await drv.run_op(0x6B | (1 << 8) | (15 << 10) | (1 << 16), W_COOP, 3500)
        await drv.idle(6)


@cocotb.test()
async def test_random_coop(dut):
    await random_test(dut, 303, 12000, W_COOP, 0.6, 0.0, 0.3, 0.3, 0.4)


@cocotb.test()
async def test_random_stall(dut):
    await random_test(dut, 404, 11000, W_STALL, 0.12, 0.4, 0.15, 0.2, 0.35)


@cocotb.test()
async def test_random_abort(dut):
    await random_test(dut, 505, 11000, W_ABORT, 0.5, 0.15, 0.4, 0.4, 0.35)


@cocotb.test()
async def test_random_poll(dut):
    await random_test(dut, 606, 13000, W_COOP, 0.7, 0.05, 0.9, 0.4, 0.4)


@cocotb.test()
async def test_random_chaos(dut):
    await random_test(dut, 707, 16000, W_CHAOS, 0.4, 0.25, 0.4, 0.35, 0.3)


@cocotb.test()
async def test_timed_injection(dut):
    drv = await make(dut, 808)
    await drv.write(A_CLKDIV, 1)
    await drv.write(A_CSTIME, 1 | (1 << 8) | (2 << 16))
    await drv.write(A_POLLCFG, 0x05 | (0 << 8) | (1 << 16))
    await drv.write(A_POLLTIME, 0 | (1 << 8) | (2 << 16))
    await drv.write(A_IE, 0x3F)
    await drv.write(A_ADDR, 0x00C0FFEE)
    cases = [
        (1, 0, 0, 0x9F),
        (1, 0, 0, 0x100C7),
        (1, 0, 0, 0x8020),
        (1, 1, 0, 0x8020),
        (1, 1, 2, 0x03 | (1 << 8)),
        (5, 0, 2, 0x02 | (1 << 14)),
        (3, 1, 0, 0x18002),
    ]

    async def prep(ctrl, ln):
        await drv.write(A_CTRL, ctrl | 0x600)
        await drv.write(A_ERRSTAT, 0x3F)
        await drv.write(A_RIS, 0xF)
        await drv.write(A_LEN, ln)
        await drv.wait_desel(600)
        await drv.idle(3)

    for ctrl, mm, ln, cmdv in cases:
        drv.miso_mode = mm
        await prep(ctrl, ln)
        ev = await drv.measure(cmdv)
        await drv.idle(4)
        if not ev:
            continue
        for e in ev:
            for off in (-1, 0, 1):
                k = e + off
                if k >= 1:
                    await prep(ctrl, ln)
                    await drv.inject(cmdv, k, A_CTRL, ctrl | 0x100)
        last = ev[-1]
        for off in (0, 1, 2):
            await prep(ctrl, ln)
            await drv.inject(cmdv, last + off, A_RIS, 0xF)
        for off in (0, 1):
            await prep(ctrl, ln)
            await drv.inject(cmdv, last + off, A_CMD, 0x9F)
        if ctrl & 4:
            for k in range(max(1, last - 8), last + 2):
                await prep(ctrl, ln)
                await drv.inject(cmdv, k, A_ERRSTAT, 0x3F)
            for k in range(max(1, last - 8), last):
                await prep(ctrl, ln)
                await drv.inject(cmdv, k, A_TXDATA, 0xA5)
    await drv.idle(5)


@cocotb.test()
async def test_poll_count_saturation(dut):
    drv = await make(dut, 909)
    await drv.write(A_CTRL, 1)
    await drv.write(A_CLKDIV, 0)
    await drv.write(A_CSTIME, 0)
    await drv.write(A_POLLCFG, 0x05 | (7 << 8))
    await drv.write(A_POLLTIME, 0)
    await drv.write(A_IE, 0x1)
    drv.miso_mode = 1
    await drv.write(A_CMD, 0x8001)
    n = 0
    while drv.m.pcount != 255 and drv.m.seq != 0 and n < 13000:
        await drv.tick(0, 0, 0, A_POLLSTAT if (n & 1) else A_STATUS, 0)
        n += 1
    for i in range(120):
        await drv.tick(0, 0, 0, A_POLLSTAT, 0)
    drv.miso_mode = 0
    await drv.wait_idle(400)
    await drv.idle(6)
    await drv.read(A_POLLSTAT)
    # an accepted command clears COUNT
    await drv.write(A_CMD, 0x0001)
    await drv.wait_idle(400)
    await drv.idle(6)


@cocotb.test()
async def test_big_values(dut):
    drv = await make(dut, 1010)
    drv.p_fast = 0.0
    await drv.write(A_CTRL, 1)
    # slow clock, long CS times
    await drv.write(A_CLKDIV, 200 | (3 << 8))
    await drv.write(A_CSTIME, 15 | (15 << 8) | (255 << 16))
    drv.miso_mode = 3
    await drv.write(A_CMD, 0xA5)
    await drv.idle(900)
    await drv.write(A_CTRL, 0x101)
    await drv.wait_idle(1000)
    await drv.idle(3)
    await drv.write(A_CLKDIV, 0)
    await drv.write(A_CMD, 0x3C)          # must wait for the deselect counter
    await drv.wait_idle(800)
    await drv.idle(4)
    await drv.write(A_CSTIME, 0x00010000)
    await drv.wait_desel(400)
    # long prescaler
    await drv.write(A_POLLTIME, 255 | (0xFFFF << 16))
    await drv.write(A_POLLCFG, 0x05 | (1 << 16))
    drv.miso_mode = 0
    await drv.write(A_CMD, 0x8001)
    await drv.wait_idle(1500)
    await drv.idle(4)
    await drv.read(A_POLLSTAT)
    # long interval, large timeout counting every cycle
    await drv.write(A_POLLTIME, 0 | (0x1234 << 16))
    await drv.write(A_POLLCFG, 0x05 | (3 << 8) | (200 << 16))
    drv.miso_mode = 1
    await drv.write(A_CMD, 0x8001)
    await drv.idle(700)
    await drv.write(A_CTRL, 0x101)
    await drv.wait_idle(600)
    await drv.idle(4)
    # short timeout by ticks, then by polls
    for tosel in (0, 1):
        await drv.write(A_POLLTIME, 1 | (tosel << 8) | (5 << 16))
        await drv.write(A_POLLCFG, 0x05 | (2 << 8) | (2 << 16))
        await drv.write(A_CMD, 0x8001)
        await drv.wait_idle(2500)
        await drv.idle(5)
        await drv.write(A_RIS, 0x4)
    # large lengths
    drv.miso_mode = 2
    for ln in (0xFFFF, 0x0100, 0x8003):
        await drv.write(A_LEN, ln)
        await drv.write(A_ADDR, 0x89ABCDEF)
        await drv.run_op(0x0B | (2 << 8) | (1 << 10), W_COOP, 600)
        await drv.idle(5)
        await drv.read(A_REMAIN)
        await drv.write(A_CTRL, 0x601)
    await drv.write(A_LEN, 0x0200)
    await drv.run_op(0x02 | (1 << 8) | (1 << 14), W_COOP, 500)
    await drv.idle(5)
    # TXSTART gating
    await drv.write(A_CTRL, 0x601)
    await drv.write(A_FIFOCTL, 5 << 16)
    await drv.write(A_LEN, 5)
    await drv.write(A_CMD, 0x02 | (1 << 14))
    for i in range(6):
        await drv.idle(6)
        await drv.write(A_TXDATA, 0x31 + i * 0x22)
    await drv.wait_idle(800)
    await drv.idle(5)
    # level 9: can never start, abort ends it without a frame
    await drv.write(A_FIFOCTL, 9 << 16)
    for i in range(9):
        await drv.write(A_TXDATA, i)
    await drv.write(A_CMD, 0x02 | (1 << 14))
    await drv.idle(30)
    await drv.write(A_CTRL, 0x101)
    await drv.wait_idle(100)
    await drv.idle(6)
    # read with len 0 and write-direction with len 0 ignore TXSTART
    await drv.write(A_LEN, 0)
    await drv.write(A_CTRL, 0x201)
    await drv.write(A_CMD, 0x04 | (1 << 14))
    await drv.wait_idle(400)
    await drv.idle(6)


@cocotb.test()
async def test_async_reset(dut):
    drv = await make(dut, 1111)
    rng = drv.rng
    for i in range(8):
        await drv.write(A_CTRL, 1 | (rng.getrandbits(1) << 1))
        await drv.random_cfg(0.5)
        if not drv.m.en:
            await drv.write(A_CTRL, 1)
        await drv.write(A_IE, 0x3F)
        await drv.write(A_LEN, 4)
        for j in range(3):
            await drv.write(A_TXDATA, rng.getrandbits(8))
        drv.miso_mode = 2
        await drv.write(A_CMD, 0x10003 | (1 << 8) | ((i & 1) << 14) | (1 << 15))
        await drv.idle(rng.randrange(3, 120))
        await drv.areset(i & 1)
        for a in range(0, 0x4C, 4):
            await drv.tick(0, 0, 0, a, 0)
        await drv.idle(4)
    await drv.write(A_CTRL, 1)
    await drv.write(A_LEN, 2)
    await drv.run_op(0x03 | (1 << 8), W_COOP, 2500)
    await drv.idle(8)
