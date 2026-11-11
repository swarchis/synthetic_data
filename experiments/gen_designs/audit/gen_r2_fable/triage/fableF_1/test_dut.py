import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

REGS = [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24,
        0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48]
UNMAPPED = [0x4C, 0x50, 0x54, 0x60, 0x80, 0x100, 0x104, 0x144, 0x200, 0x400,
            0x404, 0x424, 0x800, 0x844, 0xFFC, 0x7FC, 0x420]
ALLADDR = REGS + UNMAPPED
DYN = [0x04, 0x1C, 0x2C, 0x44, 0x38, 0x24]


# ----------------------------------------------------------------------------
# Reference model (cycle accurate, written from the specification)
# ----------------------------------------------------------------------------
def new_state():
    return dict(en=0, cpol=0, nostall=0, clkdiv=3, cstime=0x030101, cmd=0, addr=0, len=0,
                fifoctl=0, err=0, pollcfg=0x00100005, polltime=0xF, wrenop=6, ie=0,
                sticky=0, pend=0, irq=0, pstat=0, pcount=0, tocnt=0, armed=0,
                seq=0, abortp=0, caddr=0, clen=0, ivl=0,
                state=0, timer=0, bitcnt=0, phase=0, remain=0, desel=0, cs_n=1, actpol=0,
                txbyte=0, op=0, tx=[], rx=[], s1=0, s2=0, rxsr=0, d1=0, d2=0, d3=0, pc=0)


def m_ris(s):
    f = s['fifoctl']
    v = s['sticky']
    if s['err']:
        v |= 2
    if len(s['tx']) <= (f & 0xF):
        v |= 0x10
    if len(s['rx']) > ((f >> 8) & 0xF):
        v |= 0x20
    return v


def m_sck(s):
    if s['state'] == 3:
        return 1
    if s['state'] == 2:
        return 0
    return s['actpol']


def m_mosi(s):
    if s['state'] not in (2, 3):
        return 0
    ph = s['phase']
    b = s['bitcnt']
    if ph == 0:
        return (s['op'] >> b) & 1
    if ph == 1:
        return (s['caddr'] >> b) & 1
    if ph == 3 and s['seq'] == 2 and ((s['cmd'] >> 14) & 1):
        return (s['txbyte'] >> b) & 1
    return 0


def m_read(s, idx):
    if idx == 0:
        return s['en'] | (s['cpol'] << 1) | (s['nostall'] << 2)
    if idx == 1:
        txl = len(s['tx'])
        rxl = len(s['rx'])
        texp = 1 if (s['armed'] == 1 and s['tocnt'] == 0) else 0
        v = 1 if s['seq'] != 0 else 0
        v |= (1 - s['cs_n']) << 1
        v |= (1 if s['desel'] != 0 else 0) << 2
        v |= s['abortp'] << 3
        v |= s['seq'] << 4
        v |= texp << 7
        v |= s['state'] << 8
        v |= s['phase'] << 12
        v |= txl << 16
        v |= rxl << 20
        v |= (1 if txl == 0 else 0) << 24
        v |= (1 if txl == 8 else 0) << 25
        v |= (1 if rxl == 0 else 0) << 26
        v |= (1 if rxl == 8 else 0) << 27
        return v
    if idx == 2:
        return s['clkdiv']
    if idx == 3:
        return s['cstime']
    if idx == 4:
        return s['cmd']
    if idx == 5:
        return s['addr']
    if idx == 6:
        return s['len']
    if idx == 7:
        return s['remain']
    if idx == 9:
        return s['rx'][0] if s['rx'] else 0
    if idx == 10:
        return s['fifoctl']
    if idx == 11:
        return s['err']
    if idx == 12:
        return s['pollcfg']
    if idx == 13:
        return s['polltime']
    if idx == 14:
        return s['pstat'] | (s['pcount'] << 8) | (s['tocnt'] << 16)
    if idx == 15:
        return s['wrenop']
    if idx == 16:
        return s['ie']
    if idx == 17:
        return m_ris(s)
    if idx == 18:
        return m_ris(s) & s['ie']
    return 0


def mstep(s, wr, rd, idx, wd, miso):
    n = dict(s)
    div = s['clkdiv'] & 0xFF
    sdly = (s['clkdiv'] >> 8) & 3
    cst = s['cstime']
    setup = cst & 0xF
    hold = (cst >> 8) & 0xF
    dsl = (cst >> 16) & 0xFF
    cmd = s['cmd']
    addrlen = (cmd >> 8) & 3
    dummy = (cmd >> 10) & 0xF
    dirw = (cmd >> 14) & 1
    cpoll = (cmd >> 15) & 1
    seq = s['seq']
    state = s['state']
    abortp = s['abortp']
    timer = s['timer']
    tx = s['tx']
    rx = s['rx']
    txl = len(tx)
    rxl = len(rx)
    is_cmd = seq == 2
    is_poll = seq == 4
    wdir = is_cmd and dirw == 1
    has_dummy = is_cmd and dummy != 0
    texp = s['armed'] == 1 and s['tocnt'] == 0
    tick = s['en'] == 1 and s['pc'] == 0
    nostall = s['nostall']
    ev = dict(pop=False, push=False, txstall=False, rxstall=False)

    # poll time base
    if s['en'] == 0 or s['pc'] == 0:
        n['pc'] = s['polltime'] & 0xFF
    else:
        n['pc'] = s['pc'] - 1

    # receive path
    rise = 1 if (state == 2 and timer == 0) else 0
    if (rise, s['d1'], s['d2'], s['d3'])[sdly]:
        n['rxsr'] = ((s['rxsr'] << 1) | s['s2']) & 0xFF
    n['d1'] = rise
    n['d2'] = s['d1']
    n['d3'] = s['d2']
    n['s1'] = miso
    n['s2'] = s['s1']

    # irq / polarity
    n['irq'] = 1 if (m_ris(s) & s['ie']) else 0
    if s['cs_n'] == 1:
        n['actpol'] = s['cpol']

    # APB writes
    errset = 0
    errclr = 0
    stclr = 0
    txflush = False
    rxflush = False
    txpush = False
    abort_wr = False
    if wr:
        if idx == 0:
            n['en'] = wd & 1
            n['cpol'] = (wd >> 1) & 1
            n['nostall'] = (wd >> 2) & 1
            abort_wr = bool((wd >> 8) & 1)
            txflush = bool((wd >> 9) & 1)
            rxflush = bool((wd >> 10) & 1)
        elif idx == 2:
            n['clkdiv'] = wd & 0x3FF
        elif idx == 3:
            n['cstime'] = wd & 0x00FF0F0F
        elif idx == 4:
            if seq == 0 and s['en'] == 1:
                n['cmd'] = wd & 0x1FFFF
                n['caddr'] = s['addr']
                n['clen'] = s['len']
                n['pcount'] = 0
                n['seq'] = 1 if (wd >> 16) & 1 else 2
            else:
                if seq != 0:
                    errset |= 1
                if s['en'] == 0:
                    errset |= 2
        elif idx == 5:
            n['addr'] = wd & 0xFFFFFFFF
        elif idx == 6:
            n['len'] = wd & 0xFFFF
        elif idx == 8:
            txpush = True
        elif idx == 10:
            n['fifoctl'] = wd & 0x000F0F0F
        elif idx == 11:
            errclr = wd & 0x3F
        elif idx == 12:
            n['pollcfg'] = wd & 0x00FF07FF
        elif idx == 13:
            n['polltime'] = wd & 0xFFFF01FF
        elif idx == 15:
            n['wrenop'] = wd & 0xFF
        elif idx == 16:
            n['ie'] = wd & 0x3F
        elif idx == 17:
            stclr = wd & 0x0D

    # frame engine
    def startbit():
        n['state'] = 2
        n['timer'] = div

    def enter_hold():
        n['state'] = 6
        n['timer'] = hold

    def fetch():
        if txl > 0:
            ev['pop'] = True
            n['txbyte'] = tx[0]
            n['bitcnt'] = 7
            startbit()
        else:
            n['state'] = 4
            ev['txstall'] = True

    def store():
        if is_poll:
            n['remain'] = (s['remain'] - 1) & 0xFFFF
            enter_hold()
        else:
            if rxl < 8:
                ev['push'] = True
                n['remain'] = (s['remain'] - 1) & 0xFFFF
                if s['remain'] == 1:
                    enter_hold()
                else:
                    n['bitcnt'] = 7
                    startbit()
            else:
                n['state'] = 5
                ev['rxstall'] = True

    def data_follows():
        n['phase'] = 3
        if wdir:
            fetch()
        else:
            n['bitcnt'] = 7
            startbit()

    def dummy_follows():
        n['phase'] = 2
        n['bitcnt'] = dummy - 1
        startbit()

    frame_end = False
    if state == 0:
        req = seq in (1, 2, 4)
        if is_cmd and dirw == 1 and s['clen'] != 0:
            lvl_ok = txl >= ((s['fifoctl'] >> 16) & 0xF)
        else:
            lvl_ok = True
        if req and abortp == 0 and s['desel'] == 0 and lvl_ok:
            n['cs_n'] = 0
            n['state'] = 1
            n['timer'] = setup
            n['phase'] = 0
            n['bitcnt'] = 7
            if seq == 1:
                n['remain'] = 0
                n['op'] = s['wrenop']
            elif seq == 2:
                n['remain'] = s['clen']
                n['op'] = cmd & 0xFF
            else:
                n['remain'] = 1
                n['op'] = s['pollcfg'] & 0xFF
    elif state == 1:
        if abortp:
            enter_hold()
        elif timer == 0:
            startbit()
        else:
            n['timer'] = timer - 1
    elif state == 2:
        if timer == 0:
            n['state'] = 3
            n['timer'] = div
        else:
            n['timer'] = timer - 1
    elif state == 3:
        if timer != 0:
            n['timer'] = timer - 1
        elif abortp:
            enter_hold()
        elif s['bitcnt'] != 0:
            n['bitcnt'] = s['bitcnt'] - 1
            startbit()
        else:
            ph = s['phase']
            if ph == 0:
                if is_cmd and addrlen in (1, 2):
                    n['phase'] = 1
                    n['bitcnt'] = 23 if addrlen == 1 else 31
                    startbit()
                elif has_dummy:
                    dummy_follows()
                elif s['remain'] != 0:
                    data_follows()
                else:
                    enter_hold()
            elif ph == 1:
                if has_dummy:
                    dummy_follows()
                elif s['remain'] != 0:
                    data_follows()
                else:
                    enter_hold()
            elif ph == 2:
                if s['remain'] != 0:
                    data_follows()
                else:
                    enter_hold()
            else:
                if wdir:
                    n['remain'] = (s['remain'] - 1) & 0xFFFF
                    if s['remain'] == 1:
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
            n['cs_n'] = 1
            n['state'] = 0
            frame_end = True
        else:
            n['timer'] = timer - 1

    if frame_end:
        n['desel'] = dsl
    elif s['desel'] != 0:
        n['desel'] = s['desel'] - 1

    stall_abort = False
    if ev['txstall'] and nostall:
        errset |= 0x10
        stall_abort = True
    if ev['rxstall'] and nostall:
        errset |= 0x20
        stall_abort = True

    # poll counters (tick based)
    tosel = (s['polltime'] >> 8) & 1
    if tick and seq == 3 and s['ivl'] != 0:
        n['ivl'] = s['ivl'] - 1
    if tosel == 0 and tick and seq in (3, 4) and s['tocnt'] != 0:
        n['tocnt'] = s['tocnt'] - 1

    # sequencer
    end = 0
    if seq in (1, 2, 4):
        if frame_end:
            if abortp:
                end = 8
            elif seq == 1:
                n['seq'] = 2
            elif seq == 2:
                if cpoll:
                    n['seq'] = 3
                    n['ivl'] = (s['pollcfg'] >> 16) & 0xFF
                    to = (s['polltime'] >> 16) & 0xFFFF
                    n['tocnt'] = to
                    n['armed'] = 1 if to != 0 else 0
                else:
                    end = 1
            else:
                b = s['rxsr']
                n['pstat'] = b
                if s['pcount'] != 255:
                    n['pcount'] = s['pcount'] + 1
                if tosel == 1 and s['tocnt'] != 0:
                    n['tocnt'] = s['tocnt'] - 1
                if ((b >> ((s['pollcfg'] >> 8) & 7)) & 1) == 0:
                    end = 1
                elif texp:
                    end = 4
                else:
                    n['seq'] = 3
                    n['ivl'] = (s['pollcfg'] >> 16) & 0xFF
        elif abortp and state == 0:
            end = 8
    elif seq == 3:
        if abortp:
            end = 8
        elif texp:
            end = 4
        elif s['ivl'] == 0:
            n['seq'] = 4

    n['pend'] = 0
    if end:
        n['seq'] = 0
        n['abortp'] = 0
        n['pend'] = end
    else:
        if (abort_wr and seq != 0) or stall_abort:
            n['abortp'] = 1

    # FIFOs
    newtx = list(tx)
    if ev['pop']:
        newtx.pop(0)
    if txpush:
        if txl < 8:
            newtx.append(wd & 0xFF)
        else:
            errset |= 4
    if txflush:
        newtx = []
    n['tx'] = newtx

    newrx = list(rx)
    if rd and idx == 9:
        if rxl > 0:
            newrx.pop(0)
        else:
            errset |= 8
    if ev['push']:
        newrx.append(s['rxsr'])
    if rxflush:
        newrx = []
    n['rx'] = newrx

    n['err'] = (s['err'] & (~errclr) & 0x3F) | errset
    n['sticky'] = (s['sticky'] & (~stclr) & 0x0D) | s['pend']
    return n


# ----------------------------------------------------------------------------
# Environment
# ----------------------------------------------------------------------------
class Env:
    def init(self, dut, seed):
        self.dut = dut
        self.rng = random.Random(seed)
        self.m = new_state()
        self.last = {}
        self.cur = 0
        self.miso = 0
        self.mode = 'rand'
        self.cyc = 0
        self.rot = 0
        return self

    # ---------------- low level -----------------
    def drv(self, name, sig, val):
        if self.last.get(name) != val:
            sig.value = val
            self.last[name] = val

    def setaddr(self, a):
        self.drv('a', self.dut.PADDR, a)
        self.cur = a

    def fz(self, a):
        return a | (self.rng.getrandbits(20) << 12) | self.rng.getrandbits(2)

    def next_miso(self):
        if self.mode == 'rand':
            if self.rng.random() < 0.4:
                self.miso ^= 1
        else:
            self.miso = self.mode
        return self.miso

    def check_pins(self):
        s = self.m
        d = self.dut
        cs = int(d.cs_n_o.value)
        sck = int(d.sck_o.value)
        mosi = int(d.mosi_o.value)
        irq = int(d.IRQ.value)
        rdy = int(d.PREADY.value)
        assert cs == s['cs_n'], "cs_n_o %d exp %d (cycle %d)" % (cs, s['cs_n'], self.cyc)
        assert sck == m_sck(s), "sck_o %d exp %d (cycle %d)" % (sck, m_sck(s), self.cyc)
        assert mosi == m_mosi(s), "mosi_o %d exp %d (cycle %d)" % (mosi, m_mosi(s), self.cyc)
        assert irq == s['irq'], "IRQ %d exp %d (cycle %d)" % (irq, s['irq'], self.cyc)
        assert rdy == 1, "PREADY not 1"

    def check_prdata(self):
        a = self.cur
        exp = m_read(self.m, (a >> 2) & 0x3FF)
        got = int(self.dut.PRDATA.value)
        assert got == exp, "PRDATA @0x%x = 0x%08x exp 0x%08x (cycle %d)" % (a & 0xFFC, got, exp, self.cyc)

    async def tick(self, psel=0, pen=0, pwr=0, addr=None, wd=0, extra=()):
        d = self.dut
        if addr is None:
            addr = self.fz(self.rng.choice(REGS))
        miso = self.next_miso()
        self.drv('s', d.PSEL, psel)
        self.drv('e', d.PENABLE, pen)
        self.drv('w', d.PWRITE, pwr)
        self.setaddr(addr)
        self.drv('d', d.PWDATA, wd)
        self.drv('m', d.miso_i, miso)
        await RisingEdge(d.PCLK)
        wr = bool(psel and pen and pwr)
        rd = bool(psel and pen and not pwr)
        self.m = mstep(self.m, wr, rd, (addr >> 2) & 0x3FF, wd, miso)
        self.cyc += 1
        await FallingEdge(d.PCLK)
        self.check_pins()
        self.check_prdata()
        lst = DYN + [ALLADDR[self.rot % len(ALLADDR)]] + list(extra)
        self.rot += 1
        if self.rng.random() < 0.15:
            self.drv('s', d.PSEL, self.rng.randint(0, 1))
            self.drv('e', d.PENABLE, self.rng.randint(0, 1))
            self.drv('w', d.PWRITE, self.rng.randint(0, 1))
        for a in lst:
            self.setaddr(self.fz(a))
            await Timer(3, 'ns')
            self.check_prdata()

    async def reset(self, first=False):
        d = self.dut
        if first:
            cocotb.start_soon(Clock(d.PCLK, 100, 'ns').start())
        self.drv('s', d.PSEL, 0)
        self.drv('e', d.PENABLE, 0)
        self.drv('w', d.PWRITE, 0)
        self.drv('d', d.PWDATA, 0)
        self.drv('m', d.miso_i, 0)
        self.setaddr(0x04)
        d.PRESETn.value = 0
        self.m = new_state()
        self.miso = 0
        await Timer(2, 'ns')
        self.check_pins()
        self.check_prdata()
        for a in ALLADDR:
            self.setaddr(self.fz(a))
            await Timer(3, 'ns')
            self.check_prdata()
        self.check_pins()
        await ClockCycles(d.PCLK, self.rng.randint(4, 6))
        await FallingEdge(d.PCLK)
        self.check_pins()
        self.check_prdata()
        d.PRESETn.value = 1

    # ---------------- APB helpers -----------------
    async def write(self, addr, wd, fast=False):
        fa = self.fz(addr)
        if not fast:
            await self.tick(1, 0, 1, fa, wd)
        await self.tick(1, 1, 1, fa, wd)

    async def pop(self, fast=False):
        fa = self.fz(0x24)
        if not fast:
            await self.tick(1, 0, 0, fa, 0)
        await self.tick(1, 1, 0, fa, 0)

    async def idle(self, n=1):
        rng = self.rng
        for _ in range(n):
            if rng.random() < 0.1:
                ps, pe = rng.choice([(0, 1), (1, 0), (0, 0)])
                await self.tick(ps, pe, rng.randint(0, 1), self.fz(rng.choice(REGS)),
                                rng.getrandbits(32))
            else:
                await self.tick()

    async def full_check(self):
        for i in range(0, len(ALLADDR), 6):
            await self.tick(extra=ALLADDR[i:i + 6])

    def ctrl(self):
        s = self.m
        return s['en'] | (s['cpol'] << 1) | (s['nostall'] << 2)

    # ---------------- random value generators -----------------
    def rsv(self, v, mask):
        if self.rng.random() < 0.3:
            v |= self.rng.getrandbits(32) & (~mask) & 0xFFFFFFFF
        return v

    def r_clkdiv(self):
        return self.rng.choice([0, 0, 0, 1, 1, 2, 3]) | (self.rng.randint(0, 3) << 8)

    def r_cstime(self):
        rng = self.rng
        return rng.randint(0, 3) | (rng.randint(0, 3) << 8) | (rng.choice([0, 0, 1, 2, 5]) << 16)

    def r_cmd(self):
        rng = self.rng
        v = rng.getrandbits(8)
        v |= rng.choice([0, 1, 2, 3]) << 8
        v |= rng.choice([0, 0, 0, 1, 2, 7, 8, 15, rng.randint(0, 15)]) << 10
        v |= rng.randint(0, 1) << 14
        v |= (1 if rng.random() < 0.35 else 0) << 15
        v |= (1 if rng.random() < 0.4 else 0) << 16
        return v

    def r_len(self, maxlen=17):
        v = self.rng.choice([0, 1, 1, 2, 3, 4, 5, 8, 9, 10, 12, 17])
        return min(v, maxlen)

    def r_fifoctl(self):
        rng = self.rng
        ts = rng.choice([0] * 10 + [1, 2, 2, 4, 5, 8, 8, 9])
        return rng.randint(0, 9) | (rng.randint(0, 9) << 8) | (ts << 16)

    def r_pollcfg(self):
        rng = self.rng
        return rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.choice([0, 0, 1, 2, 4]) << 16)

    def r_polltime(self):
        rng = self.rng
        return (rng.choice([0, 0, 1, 2, 3]) | (rng.randint(0, 1) << 8)
                | (rng.choice([0, 1, 1, 2, 3, 5, 9]) << 16))

    async def cfg_write(self):
        rng = self.rng
        k = rng.randint(0, 9)
        if k == 0:
            await self.write(0x08, self.rsv(self.r_clkdiv(), 0x3FF))
        elif k == 1:
            await self.write(0x0C, self.rsv(self.r_cstime(), 0xFF0F0F))
        elif k == 2:
            await self.write(0x14, rng.getrandbits(32))
        elif k == 3:
            await self.write(0x18, self.rsv(self.r_len(), 0xFFFF))
        elif k == 4:
            await self.write(0x28, self.rsv(self.r_fifoctl(), 0xF0F0F))
        elif k == 5:
            await self.write(0x30, self.rsv(self.r_pollcfg(), 0xFF07FF))
        elif k == 6:
            await self.write(0x34, self.r_polltime())
        elif k == 7:
            await self.write(0x3C, self.rsv(rng.getrandbits(8), 0xFF))
        elif k == 8:
            await self.write(0x40, self.rsv(rng.getrandbits(6), 0x3F))
        else:
            await self.write(rng.choice(UNMAPPED + [0x04, 0x1C, 0x24, 0x38, 0x48]),
                             rng.getrandbits(32))

    async def setup_op(self, maxlen=17):
        rng = self.rng
        c = (1 if rng.random() < 0.93 else 0) | (rng.randint(0, 1) << 1)
        if rng.random() < 0.25:
            c |= 4
        if rng.random() < 0.1:
            c |= rng.choice([0x200, 0x400])
        await self.write(0x00, self.rsv(c, 0x707))
        if rng.random() < 0.6:
            await self.write(0x08, self.rsv(self.r_clkdiv(), 0x3FF))
        if rng.random() < 0.6:
            await self.write(0x0C, self.rsv(self.r_cstime(), 0xFF0F0F))
        if rng.random() < 0.6:
            await self.write(0x14, rng.getrandbits(32))
        if rng.random() < 0.7:
            await self.write(0x18, self.rsv(self.r_len(maxlen), 0xFFFF))
        if rng.random() < 0.5:
            await self.write(0x28, self.rsv(self.r_fifoctl(), 0xF0F0F))
        if rng.random() < 0.6:
            await self.write(0x30, self.rsv(self.r_pollcfg(), 0xFF07FF))
        if rng.random() < 0.6:
            await self.write(0x34, self.r_polltime())
        if rng.random() < 0.5:
            await self.write(0x3C, self.rsv(rng.getrandbits(8), 0xFF))
        if rng.random() < 0.5:
            await self.write(0x40, self.rsv(rng.getrandbits(6), 0x3F))
        for _ in range(rng.choice([0, 0, 1, 2, 3, 5, 8, 9])):
            await self.write(0x20, rng.getrandbits(32))

    async def rand_act(self):
        rng = self.rng
        s = self.m
        r = rng.random()
        if r < 0.62:
            await self.idle()
        elif r < 0.72:
            await self.write(0x20, rng.getrandbits(32))
        elif r < 0.82:
            if s['rx'] or rng.random() < 0.15:
                await self.pop()
            else:
                await self.idle()
        elif r < 0.86:
            await self.cfg_write()
        elif r < 0.88:
            await self.write(0x44, rng.getrandbits(32))
        elif r < 0.90:
            await self.write(0x2C, rng.getrandbits(32))
        elif r < 0.905:
            await self.write(0x00, self.ctrl() | rng.choice([0x200, 0x400, 0x600]))
        elif r < 0.915:
            await self.write(0x10, self.r_cmd())
        elif r < 0.925:
            v = rng.getrandbits(3)
            if rng.random() < 0.8:
                v |= 1
            await self.write(0x00, v)
        elif r < 0.928:
            await self.write(0x00, self.ctrl() | 0x100)
        elif r < 0.96:
            await self.write(0x20, rng.getrandbits(8), fast=True)
        else:
            await self.pop(fast=True)

    async def run_until_idle(self, limit, quiet=False):
        rng = self.rng
        start = self.cyc
        wait = 0
        patience = rng.randint(0, 25)
        next_abort = limit
        while self.cyc - start < limit + 1500:
            s = self.m
            if s['seq'] == 0 and s['pend'] == 0:
                break
            el = self.cyc - start
            if el >= next_abort:
                await self.write(0x00, self.ctrl() | 0x100)
                next_abort = el + 100
                continue
            need_rx = s['state'] == 5
            need_tx = s['state'] == 4 or (s['state'] == 0 and s['seq'] == 2 and s['desel'] == 0
                                          and s['abortp'] == 0)
            need_en = s['seq'] == 3 and s['en'] == 0
            if need_rx or need_tx or need_en:
                wait += 1
            else:
                wait = 0
            if wait > patience:
                if need_rx:
                    await self.pop()
                elif need_tx:
                    if ((s['fifoctl'] >> 16) & 0xF) > 8 or wait > patience + 40:
                        await self.write(0x00, self.ctrl() | 0x100)
                    else:
                        await self.write(0x20, rng.getrandbits(8))
                else:
                    await self.write(0x00, self.ctrl() | 1)
                if rng.random() < 0.3:
                    patience = rng.randint(0, 25)
                    wait = 0
                continue
            if quiet:
                await self.tick()
            else:
                await self.rand_act()
        await self.idle(rng.randint(0, 5))

    def look(self, pred, cap=400):
        c = self.m
        mv = self.mode
        for k in range(cap):
            if pred(c):
                return k
            c = mstep(c, False, False, 0, 0, mv)
        return None

    async def hit(self, pred, off, act):
        k = self.look(pred)
        if k is None:
            return
        k += off
        if k < 0:
            k = 0
        for _ in range(k):
            await self.tick()
        pwr, addr, wd = act()
        await self.tick(1, 1, pwr, self.fz(addr), wd)


async def mkenv(dut, seed):
    env = Env().init(dut, seed)
    await env.reset(first=True)
    return env


# ----------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_and_registers(dut):
    env = await mkenv(dut, 101)
    rng = env.rng
    await env.full_check()
    # all ones while disabled
    for a in REGS:
        if a == 0x00:
            continue
        await env.write(a, 0xFFFFFFFF)
    await env.full_check()
    await env.write(0x00, 0xFFFFFFFE)
    await env.full_check()
    await env.write(0x2C, 0x3F)
    await env.full_check()
    for _ in range(4):
        for a in REGS:
            if a == 0x10:
                continue
            v = rng.getrandbits(32)
            if a == 0x00:
                v &= 0xFFFFFFFE
            await env.write(a, v)
            await env.idle(rng.randint(0, 2))
        await env.full_check()
    for a in UNMAPPED:
        await env.write(a, rng.choice([0xFFFFFFFF, rng.getrandbits(32)]))
    await env.full_check()
    # walking ones through writable registers
    for a in (0x08, 0x0C, 0x14, 0x18, 0x28, 0x30, 0x34, 0x3C, 0x40):
        for b in range(32):
            await env.write(a, 1 << b, fast=True)
            await env.tick(extra=[a])
    for a in REGS:
        if a in (0x10, 0x20):
            continue
        await env.write(a, 0)
    await env.full_check()
    # RX underflow / reads without side effects
    for a in REGS:
        fa = env.fz(a)
        await env.tick(1, 0, 0, fa, 0)
        await env.tick(1, 1, 0, fa, 0)
    await env.full_check()
    await env.write(0x00, 0x600)
    await env.full_check()
    await env.reset()
    await env.full_check()
    await env.idle(10)


async def random_ops(dut, seed, budget):
    env = await mkenv(dut, seed)
    rng = env.rng
    await env.idle(rng.randint(1, 5))
    while env.cyc < budget:
        await env.setup_op()
        env.mode = rng.choice(['rand'] * 6 + [0, 1])
        await env.write(0x10, env.rsv(env.r_cmd(), 0x1FFFF))
        await env.run_until_idle(rng.randint(300, 1200))
        k = rng.randint(0, 4)
        for _ in range(k):
            await env.rand_act()
    await env.full_check()


@cocotb.test()
async def test_random_ops_a(dut):
    await random_ops(dut, 1, 6500)


@cocotb.test()
async def test_random_ops_b(dut):
    await random_ops(dut, 2, 6500)


@cocotb.test()
async def test_random_ops_c(dut):
    await random_ops(dut, 3, 6500)


@cocotb.test()
async def test_random_ops_d(dut):
    await random_ops(dut, 4, 6000)


@cocotb.test()
async def test_corner_hits(dut):
    env = await mkenv(dut, 55)
    rng = env.rng
    preds = [
        lambda s: s['state'] == 6 and s['timer'] == 0,
        lambda s: s['state'] == 6 and s['timer'] == 0,
        lambda s: s['pend'] != 0,
        lambda s: s['pend'] != 0,
        lambda s: s['state'] == 3 and s['timer'] == 0 and s['bitcnt'] == 0,
        lambda s: s['state'] == 3 and s['timer'] == 0 and s['bitcnt'] == 0 and s['phase'] == 3,
        lambda s: s['state'] == 0 and s['seq'] in (1, 2, 4) and s['desel'] == 0,
        lambda s: s['state'] == 4,
        lambda s: s['state'] == 5,
        lambda s: s['state'] == 2 and s['timer'] == 0,
        lambda s: s['seq'] == 3,
        lambda s: s['seq'] == 3 and s['ivl'] == 0,
        lambda s: s['state'] == 1,
        lambda s: s['seq'] == 4 and s['state'] == 6 and s['timer'] == 0,
    ]
    acts = [
        lambda: (1, 0x00, env.ctrl() | 0x100),
        lambda: (1, 0x00, env.ctrl() | 0x100),
        lambda: (1, 0x00, env.ctrl() | 0x100),
        lambda: (1, 0x44, 0x3F),
        lambda: (1, 0x44, 0x3F),
        lambda: (1, 0x2C, 0x3F),
        lambda: (1, 0x00, env.ctrl() | 0x200),
        lambda: (1, 0x00, env.ctrl() | 0x400),
        lambda: (1, 0x20, rng.getrandbits(8)),
        lambda: (1, 0x20, rng.getrandbits(8)),
        lambda: (0, 0x24, 0),
        lambda: (0, 0x24, 0),
        lambda: (1, 0x00, env.ctrl() ^ 2),
        lambda: (1, 0x00, env.ctrl() ^ 4),
        lambda: (1, 0x00, env.ctrl() & 6),
        lambda: (1, 0x10, env.r_cmd()),
        lambda: (1, 0x10, env.r_cmd()),
        lambda: (1, 0x3C, rng.getrandbits(8)),
        lambda: (1, 0x30, env.r_pollcfg()),
        lambda: (1, 0x08, env.r_clkdiv()),
        lambda: (1, 0x0C, env.r_cstime()),
        lambda: (1, 0x34, env.r_polltime()),
        lambda: (1, 0x28, env.r_fifoctl()),
        lambda: (1, 0x40, rng.getrandbits(6)),
        lambda: (1, 0x18, env.r_len(4)),
        lambda: (1, 0x14, rng.getrandbits(32)),
    ]
    while env.cyc < 9000:
        await env.setup_op(maxlen=4)
        env.mode = rng.randint(0, 1)
        await env.write(0x10, env.r_cmd())
        for _ in range(rng.randint(1, 3)):
            await env.hit(rng.choice(preds), rng.choice([-1, 0, 0, 0, 1]), rng.choice(acts))
            if rng.random() < 0.3:
                env.mode = rng.randint(0, 1)
        await env.run_until_idle(rng.randint(200, 500), quiet=rng.random() < 0.5)
    await env.full_check()


@cocotb.test()
async def test_poll_count_saturation(dut):
    env = await mkenv(dut, 77)
    env.mode = 1
    await env.write(0x00, 1)
    await env.write(0x08, 0)
    await env.write(0x0C, 0)
    await env.write(0x30, 0x05 | (3 << 8))
    await env.write(0x34, 0)
    await env.write(0x40, 0x3F)
    await env.write(0x10, 0x9F | (1 << 15))
    n = 0
    while env.m['pcount'] < 255 and n < 7000:
        await env.tick()
        n += 1
    for _ in range(70):
        await env.tick()
    env.mode = 0
    await env.run_until_idle(300, quiet=True)
    await env.full_check()
    # new accepted command clears COUNT
    await env.write(0x10, 0x06)
    await env.run_until_idle(200, quiet=True)
    await env.full_check()


@cocotb.test()
async def test_wide_values(dut):
    env = await mkenv(dut, 88)
    rng = env.rng
    env.mode = 'rand'
    await env.write(0x00, 1)
    await env.write(0x40, 0x0D)
    # a) big divider, setup, hold, deselect
    await env.write(0x08, 0xFF | (2 << 8))
    await env.write(0x0C, 0xFF0F0F)
    await env.write(0x10, 0x9F)
    for _ in range(80):
        await env.tick()
    await env.write(0x00, 0x101)
    await env.run_until_idle(700, quiet=True)
    await env.write(0x08, 0)
    await env.write(0x10, 0x1A5 & 0xFF | (1 << 16))
    await env.run_until_idle(700, quiet=True)
    await env.write(0x0C, 0)
    for _ in range(270):
        await env.tick()
    # b) long lengths
    await env.write(0x18, 0xFFFF)
    await env.write(0x14, 0xA5C3F00F)
    await env.write(0x10, 0x0B | (2 << 8) | (15 << 10))
    for _ in range(250):
        await env.tick()
    for _ in range(3):
        await env.pop()
    for _ in range(60):
        await env.tick()
    await env.write(0x00, 0x101)
    await env.run_until_idle(200, quiet=True)
    await env.write(0x00, 0x601)
    await env.write(0x18, 0x0101)
    for _ in range(8):
        await env.write(0x20, rng.getrandbits(8))
    await env.write(0x10, 0x02 | (1 << 8) | (1 << 14))
    for _ in range(220):
        await env.tick()
    await env.write(0x00, 0x101)
    await env.run_until_idle(200, quiet=True)
    # c) poll time base / timeout / interval widths
    env.mode = 1
    await env.write(0x18, 0)
    await env.write(0x30, 0x05 | (7 << 8) | (1 << 16))
    await env.write(0x34, 0xFF | (0xFFFF << 16))
    await env.write(0x10, 0x05 | (1 << 15))
    for _ in range(700):
        await env.tick()
    await env.write(0x00, 0x101)
    await env.run_until_idle(200, quiet=True)
    await env.write(0x30, 0x05 | (0 << 8) | (255 << 16))
    await env.write(0x34, 0x0123 << 16)
    await env.write(0x10, 0x05 | (1 << 15))
    await env.run_until_idle(1500, quiet=True)
    await env.full_check()
    await env.write(0x30, 0x05 | (2 << 8) | (0 << 16))
    await env.write(0x34, (1 << 8) | (3 << 16))
    await env.write(0x10, 0x05 | (1 << 15))
    await env.run_until_idle(600, quiet=True)
    await env.full_check()
    await env.write(0x34, (1 << 8) | (0x8003 << 16) | 2)
    await env.write(0x10, 0x05 | (1 << 15))
    for _ in range(200):
        await env.tick()
    env.mode = 0
    await env.run_until_idle(300, quiet=True)
    await env.full_check()


@cocotb.test()
async def test_fifo_and_nostall(dut):
    env = await mkenv(dut, 99)
    rng = env.rng
    env.mode = 'rand'
    await env.write(0x00, 1)
    await env.write(0x08, 0)
    await env.write(0x0C, 0x010000)
    await env.write(0x40, 0x3F)
    # TX overflow
    for _ in range(10):
        await env.write(0x20, rng.getrandbits(8))
    await env.full_check()
    await env.write(0x2C, 0x3F)
    # write 12 bytes, stall and refill
    await env.write(0x18, 12)
    await env.write(0x28, 0x030204)
    await env.write(0x10, 0x02 | (1 << 8) | (1 << 14))
    for _ in range(260):
        await env.tick()
    for _ in range(4):
        await env.write(0x20, rng.getrandbits(8))
    await env.run_until_idle(600, quiet=True)
    # read 11 bytes: RX fills and stalls
    await env.write(0x18, 11)
    await env.write(0x10, 0x03 | (2 << 8) | (3 << 10))
    for _ in range(280):
        await env.tick()
    for _ in range(11):
        await env.pop()
        await env.idle(rng.randint(0, 20))
    await env.run_until_idle(400, quiet=True)
    for _ in range(4):
        await env.pop()
    await env.write(0x2C, 0x08)
    # NOSTALL: RX overrun
    await env.write(0x00, 5)
    await env.write(0x18, 10)
    await env.write(0x10, 0x03)
    await env.run_until_idle(500, quiet=True)
    await env.full_check()
    await env.write(0x2C, 0x3F)
    await env.write(0x44, 0x3F)
    # NOSTALL: TX underrun
    await env.write(0x28, 0)
    await env.write(0x20, 0x5A)
    await env.write(0x10, 0x02 | (1 << 14) | (1 << 16))
    await env.run_until_idle(500, quiet=True)
    await env.full_check()
    await env.write(0x00, 0x601)
    await env.write(0x2C, 0x3F)
    # NOSTALL set while waiting
    await env.write(0x18, 3)
    await env.write(0x10, 0x02 | (1 << 14))
    for _ in range(40):
        await env.tick()
    await env.write(0x00, 5)
    await env.run_until_idle(300, quiet=True)
    await env.full_check()
    # disabled / busy command errors
    await env.write(0x00, 0)
    await env.write(0x10, 0x1FFFF)
    await env.write(0x00, 1)
    await env.write(0x18, 2)
    await env.write(0x10, 0x9F)
    await env.write(0x10, 0x1AB)
    await env.write(0x00, 0)
    await env.write(0x10, 0x1CD)
    await env.run_until_idle(300, quiet=True)
    await env.full_check()


@cocotb.test()
async def test_reset_mid_operation(dut):
    env = await mkenv(dut, 123)
    rng = env.rng
    for _ in range(7):
        await env.setup_op(maxlen=8)
        env.mode = rng.choice(['rand', 'rand', 0, 1])
        await env.write(0x40, 0x3F)
        await env.write(0x10, env.r_cmd())
        for _ in range(rng.randint(3, 90)):
            await env.rand_act()
        await env.reset()
        await env.full_check()
        await env.idle(rng.randint(0, 4))
        await env.setup_op(maxlen=4)
        await env.write(0x10, env.r_cmd())
        await env.run_until_idle(rng.randint(200, 500))
    await env.full_check()
