import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

CTRL, STATUS, CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
TXDATA, RXDATA, FIFOCTL, ERRSTAT, POLLCFG, POLLTIME, POLLSTAT = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38
WRENOP, IE, RIS, MIS = 0x3C, 0x40, 0x44, 0x48


def ris_of(r, txl, rxl):
    v = r['sticky']
    if r['err']:
        v |= 2
    if txl <= r['txthr']:
        v |= 0x10
    if rxl > r['rxthr']:
        v |= 0x20
    return v


class Model:
    """Cycle-accurate reference model of the specification."""

    def reset(self):
        self.r = {
            'en': 0, 'cpol': 0, 'nostall': 0, 'div': 3, 'sdly': 0,
            'setup': 1, 'hold': 1, 'desel': 3, 'cmd': 0, 'addr': 0, 'len': 0,
            'txthr': 0, 'rxthr': 0, 'txstart': 0, 'err': 0,
            'pop': 5, 'pbit': 0, 'pint': 0x10, 'presc': 0xF, 'tosel': 0, 'timeout': 0,
            'wrenop': 6, 'ie': 0, 'sticky': 0, 'irq': 0,
            'seq': 0, 'abortp': 0, 'caddr': 0, 'clen': 0,
            'pstat': 0, 'pcount': 0, 'tocnt': 0, 'armed': 0, 'icnt': 0, 'psc': 0, 'pend': 0,
            'state': 0, 'ptimer': 0, 'bitcnt': 0, 'phase': 0, 'remain': 0, 'dcnt': 0,
            'csn': 1, 'actpol': 0, 'fop': 0, 'txbyte': 0, 'rxsh': 0, 's1': 0, 's2': 0,
        }
        self.tx = []
        self.rx = []
        self.hist = [False, False, False]

    def sck(self):
        r = self.r
        if r['state'] == 3:
            return 1
        if r['state'] == 2:
            return 0
        return r['actpol']

    def mosi(self):
        r = self.r
        if r['state'] in (2, 3):
            ph = r['phase']
            if ph == 0:
                return (r['fop'] >> r['bitcnt']) & 1
            if ph == 1:
                return (r['caddr'] >> r['bitcnt']) & 1
            if ph == 3 and r['seq'] == 2 and ((r['cmd'] >> 14) & 1):
                return (r['txbyte'] >> r['bitcnt']) & 1
        return 0

    def status(self):
        r = self.r
        txl = len(self.tx)
        rxl = len(self.rx)
        v = 1 if r['seq'] != 0 else 0
        if r['csn'] == 0:
            v |= 2
        if r['dcnt'] != 0:
            v |= 4
        v |= r['abortp'] << 3
        v |= r['seq'] << 4
        if r['armed'] and r['tocnt'] == 0:
            v |= 0x80
        v |= r['state'] << 8
        v |= r['phase'] << 12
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
        r = self.r
        if idx == 0:
            return r['en'] | (r['cpol'] << 1) | (r['nostall'] << 2)
        if idx == 1:
            return self.status()
        if idx == 2:
            return r['div'] | (r['sdly'] << 8)
        if idx == 3:
            return r['setup'] | (r['hold'] << 8) | (r['desel'] << 16)
        if idx == 4:
            return r['cmd']
        if idx == 5:
            return r['addr']
        if idx == 6:
            return r['len']
        if idx == 7:
            return r['remain']
        if idx == 9:
            return self.rx[0] if self.rx else 0
        if idx == 10:
            return r['txthr'] | (r['rxthr'] << 8) | (r['txstart'] << 16)
        if idx == 11:
            return r['err']
        if idx == 12:
            return r['pop'] | (r['pbit'] << 8) | (r['pint'] << 16)
        if idx == 13:
            return r['presc'] | (r['tosel'] << 8) | (r['timeout'] << 16)
        if idx == 14:
            return r['pstat'] | (r['pcount'] << 8) | (r['tocnt'] << 16)
        if idx == 15:
            return r['wrenop']
        if idx == 16:
            return r['ie']
        if idx == 17:
            return ris_of(r, len(self.tx), len(self.rx))
        if idx == 18:
            return ris_of(r, len(self.tx), len(self.rx)) & r['ie']
        return 0

    def step(self, psel, pen, pwrite, paddr, pwdata, miso):
        n = self.r
        o = dict(n)
        tx = self.tx
        rx = self.rx
        txl = len(tx)
        rxl = len(rx)
        idx = (paddr >> 2) & 0x3FF
        acc = bool(psel and pen)
        wr = acc and bool(pwrite)
        rd = acc and not pwrite
        d = pwdata & 0xFFFFFFFF
        seq = o['seq']
        st = o['state']
        ab = o['abortp']
        busy = seq != 0
        texp = bool(o['armed'] and o['tocnt'] == 0)
        tick = bool(o['en'] and o['psc'] == 0)
        f = {'pop': False, 'push': False, 'err': 0, 'ab': False}

        # interrupt register and sticky bits
        n['irq'] = 1 if (ris_of(o, txl, rxl) & o['ie']) else 0
        sticky = o['sticky']
        if wr and idx == 17:
            sticky &= ~(d & 0xD)
        n['sticky'] = (sticky | o['pend']) & 0xD
        n['pend'] = 0

        # poll time base
        if (not o['en']) or o['psc'] == 0:
            n['psc'] = o['presc']
        else:
            n['psc'] = o['psc'] - 1

        # synchronizer
        n['s1'] = miso
        n['s2'] = o['s1']

        # APB register writes
        txflush = False
        rxflush = False
        abort_req = False
        cmd_acc = False
        txpush = False
        if wr:
            if idx == 0:
                n['en'] = d & 1
                n['cpol'] = (d >> 1) & 1
                n['nostall'] = (d >> 2) & 1
                abort_req = bool((d >> 8) & 1) and busy
                txflush = bool((d >> 9) & 1)
                rxflush = bool((d >> 10) & 1)
            elif idx == 2:
                n['div'] = d & 0xFF
                n['sdly'] = (d >> 8) & 3
            elif idx == 3:
                n['setup'] = d & 0xF
                n['hold'] = (d >> 8) & 0xF
                n['desel'] = (d >> 16) & 0xFF
            elif idx == 4:
                if o['en'] and not busy:
                    cmd_acc = True
                if busy:
                    f['err'] |= 1
                if not o['en']:
                    f['err'] |= 2
            elif idx == 5:
                n['addr'] = d
            elif idx == 6:
                n['len'] = d & 0xFFFF
            elif idx == 8:
                txpush = True
            elif idx == 10:
                n['txthr'] = d & 0xF
                n['rxthr'] = (d >> 8) & 0xF
                n['txstart'] = (d >> 16) & 0xF
            elif idx == 12:
                n['pop'] = d & 0xFF
                n['pbit'] = (d >> 8) & 7
                n['pint'] = (d >> 16) & 0xFF
            elif idx == 13:
                n['presc'] = d & 0xFF
                n['tosel'] = (d >> 8) & 1
                n['timeout'] = (d >> 16) & 0xFFFF
            elif idx == 15:
                n['wrenop'] = d & 0xFF
            elif idx == 16:
                n['ie'] = d & 0x3F

        # frame engine
        is_cmd = seq == 2
        is_poll = seq == 4
        cmdv = o['cmd']
        alen = (cmdv >> 8) & 3
        dummy = ((cmdv >> 10) & 0xF) if is_cmd else 0
        wdir = bool(is_cmd and ((cmdv >> 14) & 1))
        has_addr = is_cmd and alen in (1, 2)
        frame_end = False
        rise = False

        def start_bit():
            n['state'] = 2
            n['ptimer'] = o['div']

        def enter_hold():
            n['state'] = 6
            n['ptimer'] = o['hold']

        def fetch():
            if txl > 0:
                f['pop'] = True
                n['txbyte'] = tx[0]
                n['bitcnt'] = 7
                start_bit()
            else:
                n['state'] = 4
                if o['nostall']:
                    f['err'] |= 0x10
                    f['ab'] = True

        def store():
            if is_poll:
                n['remain'] = (o['remain'] - 1) & 0xFFFF
                enter_hold()
            elif rxl < 8:
                f['push'] = True
                n['remain'] = (o['remain'] - 1) & 0xFFFF
                if o['remain'] == 1:
                    enter_hold()
                else:
                    n['bitcnt'] = 7
                    start_bit()
            else:
                n['state'] = 5
                if o['nostall']:
                    f['err'] |= 0x20
                    f['ab'] = True

        def data_follows():
            n['phase'] = 3
            if wdir:
                fetch()
            else:
                n['bitcnt'] = 7
                start_bit()

        def dummy_follows():
            n['phase'] = 2
            n['bitcnt'] = dummy - 1
            start_bit()

        if st == 0:
            req = seq in (1, 2, 4)
            if is_cmd:
                dlen = o['clen']
            elif is_poll:
                dlen = 1
            else:
                dlen = 0
            lvl_ok = (not (wdir and o['clen'] != 0)) or (txl >= o['txstart'])
            if req and not ab and o['dcnt'] == 0 and lvl_ok:
                n['csn'] = 0
                n['state'] = 1
                n['ptimer'] = o['setup']
                n['phase'] = 0
                n['bitcnt'] = 7
                n['remain'] = dlen
                if seq == 1:
                    n['fop'] = o['wrenop']
                elif seq == 4:
                    n['fop'] = o['pop']
                else:
                    n['fop'] = cmdv & 0xFF
        elif st == 1:
            if ab:
                enter_hold()
            elif o['ptimer'] == 0:
                start_bit()
            else:
                n['ptimer'] = o['ptimer'] - 1
        elif st == 2:
            if o['ptimer'] == 0:
                n['state'] = 3
                n['ptimer'] = o['div']
                rise = True
            else:
                n['ptimer'] = o['ptimer'] - 1
        elif st == 3:
            if o['ptimer'] != 0:
                n['ptimer'] = o['ptimer'] - 1
            elif ab:
                enter_hold()
            elif o['bitcnt'] != 0:
                n['bitcnt'] = o['bitcnt'] - 1
                start_bit()
            else:
                ph = o['phase']
                if ph == 0:
                    if has_addr:
                        n['phase'] = 1
                        n['bitcnt'] = 23 if alen == 1 else 31
                        start_bit()
                    elif dummy != 0:
                        dummy_follows()
                    elif o['remain'] != 0:
                        data_follows()
                    else:
                        enter_hold()
                elif ph == 1:
                    if dummy != 0:
                        dummy_follows()
                    elif o['remain'] != 0:
                        data_follows()
                    else:
                        enter_hold()
                elif ph == 2:
                    if o['remain'] != 0:
                        data_follows()
                    else:
                        enter_hold()
                else:
                    if wdir:
                        n['remain'] = (o['remain'] - 1) & 0xFFFF
                        if o['remain'] == 1:
                            enter_hold()
                        else:
                            fetch()
                    else:
                        store()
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
            if o['ptimer'] == 0:
                n['csn'] = 1
                n['state'] = 0
                n['dcnt'] = o['desel']
                frame_end = True
            else:
                n['ptimer'] = o['ptimer'] - 1

        if (not frame_end) and o['dcnt'] != 0:
            n['dcnt'] = o['dcnt'] - 1
        if o['csn'] == 1:
            n['actpol'] = o['cpol']

        # receive shift register
        k = o['sdly']
        do_shift = rise if k == 0 else self.hist[k - 1]
        if do_shift:
            n['rxsh'] = ((o['rxsh'] << 1) | o['s2']) & 0xFF
        self.hist = [rise, self.hist[0], self.hist[1]]

        # poll counters (loads below take priority)
        evaluated = bool(seq == 4 and frame_end and not ab)
        if tick and seq == 3 and o['icnt'] != 0:
            n['icnt'] = o['icnt'] - 1
        if o['tosel'] == 0:
            if tick and seq in (3, 4) and o['tocnt'] != 0:
                n['tocnt'] = o['tocnt'] - 1
        elif evaluated and o['tocnt'] != 0:
            n['tocnt'] = o['tocnt'] - 1

        # sequencer
        end = 0
        if seq == 0:
            if cmd_acc:
                n['cmd'] = d & 0x1FFFF
                n['caddr'] = o['addr']
                n['clen'] = o['len']
                n['pcount'] = 0
                n['seq'] = 1 if ((d >> 16) & 1) else 2
        elif seq in (1, 2, 4):
            if frame_end:
                if ab:
                    end = 8
                elif seq == 1:
                    n['seq'] = 2
                elif seq == 2:
                    if (cmdv >> 15) & 1:
                        n['seq'] = 3
                        n['icnt'] = o['pint']
                        n['tocnt'] = o['timeout']
                        n['armed'] = 1 if o['timeout'] != 0 else 0
                    else:
                        end = 1
                else:
                    n['pstat'] = o['rxsh']
                    if o['pcount'] != 255:
                        n['pcount'] = o['pcount'] + 1
                    if not ((o['rxsh'] >> o['pbit']) & 1):
                        end = 1
                    elif texp:
                        end = 4
                    else:
                        n['seq'] = 3
                        n['icnt'] = o['pint']
            elif ab and st == 0:
                end = 8
        elif seq == 3:
            if ab:
                end = 8
            elif texp:
                end = 4
            elif o['icnt'] == 0:
                n['seq'] = 4

        if end:
            n['seq'] = 0
            n['abortp'] = 0
            n['pend'] = end
        elif abort_req or f['ab']:
            n['abortp'] = 1

        # FIFOs
        if f['pop']:
            tx.pop(0)
        if txpush:
            if txl < 8:
                tx.append(d & 0xFF)
            else:
                f['err'] |= 4
        if txflush:
            tx.clear()

        if rd and idx == 9:
            if rxl > 0:
                rx.pop(0)
            else:
                f['err'] |= 8
        if f['push']:
            rx.append(o['rxsh'])
        if rxflush:
            rx.clear()

        # error flags
        err = o['err']
        if wr and idx == 11:
            err &= ~(d & 0x3F)
        n['err'] = (err | f['err']) & 0x3F


class Env:
    def init(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.miso_mode = 2  # 0, 1 or 2 (random)
        self.n = 0

    async def begin(self):
        dut = self.dut
        cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 4
        dut.PWDATA.value = 0
        dut.miso_i.value = 0
        dut.PRESETn.value = 0
        await ClockCycles(dut.PCLK, 2)
        await FallingEdge(dut.PCLK)
        self.check(4)
        dut.PRESETn.value = 1

    def check(self, paddr):
        dut = self.dut
        m = self.m
        idx = (paddr >> 2) & 0x3FF
        exp = m.read(idx)
        got = int(dut.PRDATA.value)
        assert got == exp, f"cyc {self.n}: PRDATA idx {idx} got {got:#x} exp {exp:#x}"
        cs = int(dut.cs_n_o.value)
        assert cs == m.r['csn'], f"cyc {self.n}: cs_n_o got {cs} exp {m.r['csn']}"
        sck = int(dut.sck_o.value)
        assert sck == m.sck(), f"cyc {self.n}: sck_o got {sck} exp {m.sck()}"
        mosi = int(dut.mosi_o.value)
        assert mosi == m.mosi(), f"cyc {self.n}: mosi_o got {mosi} exp {m.mosi()}"
        irq = int(dut.IRQ.value)
        assert irq == m.r['irq'], f"cyc {self.n}: IRQ got {irq} exp {m.r['irq']}"
        assert int(dut.PREADY.value) == 1, "PREADY must be 1"
        return got

    async def cycle(self, psel=None, pen=0, pwrite=0, paddr=0, pwdata=0):
        dut = self.dut
        rng = self.rng
        if psel is None:
            g = rng.randrange(8)
            if g == 0:
                psel, pen = 1, 0
            elif g == 1:
                psel, pen = 0, 1
            else:
                psel, pen = 0, 0
            pwrite = rng.getrandbits(1)
            x = rng.random()
            if x < 0.4:
                idx = 1
            elif x < 0.95:
                idx = rng.randrange(19)
            else:
                idx = rng.randrange(19, 1024)
            paddr = (rng.getrandbits(20) << 12) | (idx << 2) | rng.getrandbits(2)
            pwdata = rng.getrandbits(32)
        mm = self.miso_mode
        miso = rng.getrandbits(1) if mm == 2 else mm
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwrite
        dut.PADDR.value = paddr
        dut.PWDATA.value = pwdata
        dut.miso_i.value = miso
        await ReadOnly()
        got = self.check(paddr)
        await RisingEdge(dut.PCLK)
        self.m.step(psel, pen, pwrite, paddr, pwdata, miso)
        self.n += 1
        await FallingEdge(dut.PCLK)
        return got

    def full_addr(self, addr):
        return (self.rng.getrandbits(20) << 12) | (addr & 0xFFC) | self.rng.getrandbits(2)

    async def wr(self, addr, data):
        await self.cycle(1, 1, 1, self.full_addr(addr), data & 0xFFFFFFFF)

    async def rd(self, addr):
        return await self.cycle(1, 1, 0, self.full_addr(addr), self.rng.getrandbits(32))

    async def idle(self, k):
        for _ in range(k):
            await self.cycle()

    def ctrlv(self):
        r = self.m.r
        return r['en'] | (r['cpol'] << 1) | (r['nostall'] << 2)

    async def abort(self):
        await self.wr(CTRL, self.ctrlv() | 0x100)

    async def run_busy(self, limit=3000, ptx=0.0, prx=0.0):
        k = 0
        while self.m.r['seq'] != 0:
            x = self.rng.random()
            if x < ptx:
                await self.wr(TXDATA, self.rng.getrandbits(8))
            elif x < ptx + prx:
                await self.rd(RXDATA)
            else:
                await self.cycle()
            k += 1
            if k == limit:
                await self.abort()
            assert k < limit + 4000, "model operation did not end"
        await self.idle(3)

    async def async_reset(self):
        dut = self.dut
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 4
        await Timer(2, "ns")
        dut.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.check(4)
        dut.PSEL.value = 1
        dut.PENABLE.value = 1
        dut.PWRITE.value = 1
        dut.PADDR.value = 0
        dut.PWDATA.value = 7
        await RisingEdge(dut.PCLK)
        await Timer(1, "ns")
        self.check(0)
        await FallingEdge(dut.PCLK)
        self.check(0)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PRESETn.value = 1


async def mk(dut, seed):
    e = Env()
    e.init(dut, seed)
    await e.begin()
    await e.idle(2)
    return e


async def cfg(e, div=0, sdly=0, setup=1, hold=1, desel=1, cpol=0, nostall=0, en=1):
    await e.wr(CLKDIV, div | (sdly << 8))
    await e.wr(CSTIME, setup | (hold << 8) | (desel << 16))
    await e.wr(CTRL, en | (cpol << 1) | (nostall << 2))


def mkcmd(op, alen=0, dummy=0, wdir=0, poll=0, wren=0):
    return (op & 0xFF) | (alen << 8) | (dummy << 10) | (wdir << 14) | (poll << 15) | (wren << 16)


async def pollcfg(e, op=5, bit=0, interval=0, presc=0, tosel=0, timeout=0):
    await e.wr(POLLCFG, op | (bit << 8) | (interval << 16))
    await e.wr(POLLTIME, presc | (tosel << 8) | (timeout << 16))


async def clean(e):
    await e.wr(CTRL, e.ctrlv() | 0x600)
    await e.wr(ERRSTAT, 0x3F)
    await e.wr(RIS, 0xD)


@cocotb.test()
async def test_regs_and_reset(dut):
    e = await mk(dut, 101)
    rng = e.rng
    await e.idle(3)
    for i in range(19):
        await e.rd(i * 4)
    for i in (19, 20, 31, 32, 33, 36, 40, 0x3FF, 0x100, 0x204):
        await e.rd(i * 4)
    pats = [0xFFFFFFFF, 0xAAAAAAAA, 0x55555555, 0, rng.getrandbits(32), rng.getrandbits(32)]
    for p in pats:
        for i in range(1, 19):
            if i == 4:
                continue
            await e.wr(i * 4, p)
            await e.rd(i * 4)
        for i in range(19):
            if i != 9:
                await e.rd(i * 4)
    await e.wr(CTRL, 0x600)
    await e.wr(ERRSTAT, 0x3F)
    # aliases / unmapped offsets do nothing
    for k in range(19):
        for hi in (0x20, 0x40, 0x80, 0x100, 0x200, 0x3E0):
            await e.wr((hi | k) << 2, rng.getrandbits(32))
            await e.rd((hi | k) << 2)
    for i in range(19):
        await e.rd(i * 4)
    # CTRL
    await e.wr(CTRL, 0x6)
    await e.rd(CTRL)
    await e.wr(CMD, 0x1FFFF)
    await e.rd(ERRSTAT)
    await e.rd(CMD)
    await e.wr(CTRL, 0xFFFFF8FF)
    await e.rd(CTRL)
    await e.wr(CTRL, 0x700)
    await e.rd(CTRL)
    await e.wr(CTRL, 0x1)
    await e.wr(ERRSTAT, 0x3F)
    await e.wr(LEN, 0)
    await e.wr(CSTIME, 0x00010101)
    await e.wr(CLKDIV, 1)
    await e.wr(POLLCFG, 0x00010005)
    await e.wr(POLLTIME, 0x00030000)
    await e.wr(CMD, 0xFFFE009F)
    await e.rd(CMD)
    await e.run_busy(2000)
    await e.rd(CMD)
    await e.wr(CMD, 0x0001FF35)
    await e.wr(CMD, 0x000000AA)
    await e.rd(CMD)
    await e.rd(ERRSTAT)
    await e.run_busy(3000, prx=0.1)
    for i in range(19):
        if i != 9:
            await e.rd(i * 4)
    # async reset in the middle of a frame
    await e.wr(LEN, 3)
    await e.wr(TXDATA, 0xC3)
    await e.wr(IE, 0x3F)
    await e.wr(CMD, mkcmd(0xFF, alen=1, wdir=1))
    await e.idle(37)
    await e.async_reset()
    await e.idle(3)
    for i in range(19):
        await e.rd(i * 4)
    await e.idle(3)
    # default-configuration operation after reset
    await e.wr(CTRL, 1)
    await e.wr(ERRSTAT, 0x3F)
    await e.wr(LEN, 2)
    await e.wr(ADDR, 0x12345678)
    await e.wr(CMD, mkcmd(0x9F, alen=1, dummy=3, wren=1, poll=1))
    await e.run_busy(6000, prx=0.05)
    await e.rd(POLLSTAT)
    await e.async_reset()
    await e.idle(5)


@cocotb.test()
async def test_frames(dut):
    e = await mk(dut, 202)
    rng = e.rng
    for i in range(44):
        div = rng.choice([0, 0, 1, 1, 2, 3, 6])
        sdly = i % 4
        setup = rng.choice([0, 1, 2, 7, 15])
        hold = rng.choice([0, 1, 3, 8, 15])
        desel = rng.choice([0, 1, 2, 9])
        cpol = (i >> 2) & 1
        await cfg(e, div, sdly, setup, hold, desel, cpol)
        alen = rng.choice([0, 1, 2, 3])
        dummy = i % 16
        wdir = rng.getrandbits(1)
        ln = rng.choice([0, 1, 2, 3, 10])
        poll = 1 if rng.random() < 0.3 else 0
        wren = 1 if rng.random() < 0.3 else 0
        if poll:
            await pollcfg(e, rng.getrandbits(8), rng.randrange(8), rng.choice([0, 1, 3]),
                          rng.choice([0, 1, 2]), rng.getrandbits(1), rng.choice([0, 3, 20]))
        await e.wr(ADDR, rng.getrandbits(32))
        await e.wr(LEN, ln)
        await e.wr(WRENOP, rng.getrandbits(8))
        await e.wr(FIFOCTL, rng.choice([0, 0, 1, 2]) << 16)
        await e.wr(CMD, mkcmd(rng.getrandbits(8), alen, dummy, wdir, poll, wren))
        if i & 1:
            await e.idle(10)
            await e.wr(CTRL, e.ctrlv() ^ 2)
        if wdir:
            await e.run_busy(5000, ptx=rng.choice([0.03, 0.1, 0.4]), prx=0.02)
        else:
            await e.run_busy(5000, ptx=0.02, prx=rng.choice([0.03, 0.1, 0.4]))
        await e.rd(REMAIN)
        await e.rd(RIS)
        await e.wr(RIS, 0xD)
        if i % 7 == 0:
            await clean(e)


@cocotb.test()
async def test_widths_a(dut):
    e = await mk(dut, 303)
    # DIV = 255
    await cfg(e, div=255, setup=0, hold=0, desel=0)
    await e.wr(CMD, mkcmd(0xA5))
    await e.idle(1200)
    await e.abort()
    await e.run_busy(2000)
    # DESEL = 255 / 128
    for ds in (255, 128):
        await cfg(e, div=0, setup=0, hold=0, desel=ds)
        await e.wr(CMD, mkcmd(0x35, wren=1))
        await e.run_busy(2000)
        await e.wr(CMD, mkcmd(0x36))
        await e.run_busy(2000)
        await e.wr(CMD, mkcmd(0x37))
        await e.idle(10)
        await e.abort()
        await e.run_busy(2000)
        await e.idle(ds)
    # LEN / REMAIN widths
    await cfg(e, div=0, setup=1, hold=1, desel=1)
    for ln in (0xFFFF, 0x8000, 0x0100, 0x0201):
        await e.wr(LEN, ln)
        await e.wr(CMD, mkcmd(0x03))
        await e.wr(LEN, 0x1234)
        await e.idle(60)
        await e.rd(REMAIN)
        await e.abort()
        await e.run_busy(500)
        await e.rd(REMAIN)
        await e.wr(CTRL, e.ctrlv() | 0x400)
    await e.wr(LEN, 0x0100)
    for b in (0x81, 0x7E, 0x55):
        await e.wr(TXDATA, b)
    await e.wr(CMD, mkcmd(0x02, wdir=1))
    await e.idle(75)
    await e.rd(REMAIN)
    await e.abort()
    await e.run_busy(500)
    await e.rd(REMAIN)
    # long read
    await clean(e)
    await e.wr(LEN, 0x010E)
    await e.wr(ADDR, 0xA5C3F00F)
    await e.wr(CMD, mkcmd(0x0B, alen=2, dummy=8))
    await e.run_busy(9000, prx=0.15)
    await e.rd(REMAIN)
    # long write
    await clean(e)
    await e.wr(LEN, 24)
    await e.wr(CMD, mkcmd(0x02, alen=1, wdir=1))
    await e.run_busy(3000, ptx=0.12)
    await e.rd(REMAIN)


@cocotb.test()
async def test_widths_b(dut):
    e = await mk(dut, 404)
    await cfg(e, div=0, setup=0, hold=0, desel=0)
    await e.wr(LEN, 0)
    # 16-bit timeout
    e.miso_mode = 1
    await pollcfg(e, interval=0, presc=0, tosel=0, timeout=0x0105)
    await e.wr(CMD, mkcmd(0x02, poll=1))
    await e.run_busy(3000)
    await e.rd(POLLSTAT)
    await e.rd(STATUS)
    await pollcfg(e, interval=0, presc=0, tosel=0, timeout=0x8001)
    await e.wr(CMD, mkcmd(0x02, poll=1))
    await e.idle(80)
    await e.rd(POLLSTAT)
    await e.abort()
    await e.run_busy(500)
    await e.rd(POLLSTAT)
    await pollcfg(e, interval=1, presc=1, tosel=1, timeout=3)
    await e.wr(CMD, mkcmd(0x02, poll=1))
    await e.run_busy(3000)
    await e.rd(POLLSTAT)
    await e.rd(RIS)
    await e.wr(RIS, 0xD)
    # prescaler width
    for ps in (255, 128):
        await pollcfg(e, interval=1, presc=ps, tosel=0, timeout=2)
        await e.wr(CMD, mkcmd(0x02, poll=1))
        await e.run_busy(4000)
        await e.rd(POLLSTAT)
    # interval width
    e.miso_mode = 0
    for iv in (255, 128):
        await pollcfg(e, interval=iv, presc=0, tosel=0, timeout=0)
        await e.wr(CMD, mkcmd(0x02, poll=1))
        await e.run_busy(3000)
        await e.rd(POLLSTAT)
    # poll count saturation
    e.miso_mode = 1
    await pollcfg(e, interval=0, presc=0, tosel=0, timeout=0)
    await e.wr(CMD, mkcmd(0x02, poll=1))
    k = 0
    while e.m.r['pcount'] < 255:
        await e.cycle()
        k += 1
        assert k < 16000, "model did not reach 255 polls"
    await e.idle(90)
    await e.rd(POLLSTAT)
    e.miso_mode = 0
    await e.run_busy(1000)
    await e.rd(POLLSTAT)
    await e.rd(RIS)


@cocotb.test()
async def test_abort_sweep(dut):
    e = await mk(dut, 505)
    await cfg(e, div=0, setup=1, hold=1, desel=1)
    await pollcfg(e, op=0x05, bit=0, interval=1, presc=0, tosel=0, timeout=40)
    await e.wr(IE, 0x3F)
    await e.wr(LEN, 1)
    e.miso_mode = 1
    for t in range(0, 150):
        await e.wr(RIS, 0xD)
        await e.wr(CMD, mkcmd(0x0B, dummy=1, poll=1, wren=1))
        await e.idle(t)
        await e.abort()
        await e.run_busy(2000, prx=0.3)
        if t % 16 == 0:
            await clean(e)


@cocotb.test()
async def test_ris_cmd_sweeps(dut):
    e = await mk(dut, 606)
    await cfg(e, div=0, setup=1, hold=1, desel=1)
    await e.wr(IE, 0x3F)
    await e.wr(LEN, 0)
    e.miso_mode = 1
    # RIS clear around DONE
    for t in range(14, 34):
        await e.wr(CMD, mkcmd(0x06))
        await e.idle(t)
        await e.wr(RIS, 0xD)
        await e.idle(6)
        await e.wr(RIS, 0xD)
        await e.idle(2)
    # RIS clear around ABORTED
    for t in range(0, 11):
        await e.wr(CMD, mkcmd(0x06))
        await e.idle(5)
        await e.abort()
        await e.idle(t)
        await e.wr(RIS, 0xD)
        await e.run_busy(500)
        await e.idle(4)
        await e.wr(RIS, 0xD)
    # RIS clear around TIMEOUT
    await pollcfg(e, interval=0, presc=0, tosel=0, timeout=1)
    for t in range(48, 78):
        await e.wr(CMD, mkcmd(0x06, poll=1))
        await e.idle(t)
        await e.wr(RIS, 0xD)
        await e.run_busy(500)
        await e.idle(4)
        await e.wr(RIS, 0xD)
    # second CMD write around the end of an operation
    for t in range(12, 32):
        await e.wr(CMD, mkcmd(0x11))
        await e.idle(t)
        await e.wr(CMD, mkcmd(0xEE, wren=1))
        await e.rd(CMD)
        await e.run_busy(1000)
        await e.rd(ERRSTAT)
        await e.wr(ERRSTAT, 0x3F)
        await e.wr(RIS, 0xD)
    # EN cleared during an operation
    for t in range(0, 26, 3):
        await e.wr(CMD, mkcmd(0x77, poll=1))
        await e.idle(t)
        await e.wr(CTRL, 0)
        await e.wr(CMD, mkcmd(0x12))
        await e.run_busy(1000)
        await e.wr(CMD, mkcmd(0x13))
        await e.rd(ERRSTAT)
        await e.wr(ERRSTAT, 0x1)
        await e.rd(ERRSTAT)
        await e.wr(ERRSTAT, 0x3E)
        await e.wr(CTRL, 1)
    # ERRSTAT clear racing TXUNDR
    await cfg(e, div=0, setup=1, hold=1, desel=1, nostall=1)
    await e.wr(LEN, 1)
    await e.wr(CTRL, e.ctrlv() | 0x600)
    for t in range(8, 30):
        await e.wr(CMD, mkcmd(0x02, wdir=1))
        await e.idle(t)
        await e.wr(ERRSTAT, 0x3F)
        await e.run_busy(500)
        await e.rd(ERRSTAT)
        await e.wr(ERRSTAT, 0x3F)
        await e.wr(RIS, 0xD)
    # ERRSTAT clear racing RXOVR
    await cfg(e, div=0, setup=1, hold=1, desel=1, nostall=0)
    e.miso_mode = 2
    await e.wr(LEN, 8)
    await e.wr(CMD, mkcmd(0x03))
    await e.run_busy(1000)
    await e.wr(CTRL, e.ctrlv() | 4)
    await e.wr(LEN, 1)
    for t in range(24, 46):
        await e.wr(CMD, mkcmd(0x03))
        await e.idle(t)
        await e.wr(ERRSTAT, 0x3F)
        await e.run_busy(500)
        await e.rd(ERRSTAT)
        await e.wr(ERRSTAT, 0x3F)
        await e.wr(RIS, 0xD)


@cocotb.test()
async def test_tx_sweeps(dut):
    e = await mk(dut, 707)
    rng = e.rng
    await e.wr(IE, 0x3F)
    for nostall in (0, 1):
        for pre in (0, 1):
            lo = 26 if pre else 10
            for t in range(lo, lo + 19):
                await cfg(e, div=0, setup=1, hold=1, desel=1, nostall=nostall)
                await clean(e)
                if pre:
                    await e.wr(TXDATA, rng.getrandbits(8))
                await e.wr(LEN, 1 + pre)
                await e.wr(CMD, mkcmd(0x02, wdir=1))
                await e.idle(t)
                await e.wr(TXDATA, rng.getrandbits(8))
                await e.run_busy(600)
                await e.rd(ERRSTAT)
    # TX flush racing fetch
    await cfg(e, div=0, setup=1, hold=1, desel=1)
    await e.wr(LEN, 3)
    for t in range(12, 58):
        await clean(e)
        for _ in range(3):
            await e.wr(TXDATA, rng.getrandbits(8))
        await e.wr(CMD, mkcmd(0x02, wdir=1))
        await e.idle(t)
        await e.wr(CTRL, e.ctrlv() | 0x200)
        await e.run_busy(800, ptx=0.2)
    # push when full racing pop
    await e.wr(LEN, 2)
    for t in range(12, 40):
        await clean(e)
        for _ in range(8):
            await e.wr(TXDATA, rng.getrandbits(8))
        await e.wr(CMD, mkcmd(0x02, wdir=1))
        await e.idle(t)
        await e.wr(TXDATA, rng.getrandbits(8))
        await e.wr(TXDATA, rng.getrandbits(8))
        await e.run_busy(800)
        await e.rd(ERRSTAT)
        await e.rd(STATUS)
    # TXSTART levels
    await e.wr(LEN, 2)
    for ts in (1, 2, 3, 5, 8, 9, 15):
        await clean(e)
        await e.wr(FIFOCTL, ts << 16)
        await e.wr(CMD, mkcmd(0x02, wdir=1))
        await e.idle(6)
        for _ in range(9):
            await e.wr(TXDATA, rng.getrandbits(8))
            await e.idle(3)
        await e.run_busy(300)
        # read-direction and zero-length frames ignore the start level
        await e.wr(CTRL, e.ctrlv() | 0x200)
        await e.wr(CMD, mkcmd(0x03))
        await e.run_busy(600, prx=0.2)
        await e.wr(LEN, 0)
        await e.wr(CMD, mkcmd(0x02, wdir=1))
        await e.run_busy(600)
        await e.wr(LEN, 2)
    await e.wr(FIFOCTL, 0)


@cocotb.test()
async def test_rx_sweeps(dut):
    e = await mk(dut, 808)
    await e.wr(IE, 0x3F)
    await cfg(e, div=0, setup=1, hold=1, desel=1)
    e.miso_mode = 2
    # pop of empty FIFO racing a store
    await e.wr(LEN, 2)
    for t in range(28, 56):
        await clean(e)
        await e.wr(CMD, mkcmd(0x03))
        await e.idle(t)
        await e.rd(RXDATA)
        await e.run_busy(600)
        await e.rd(ERRSTAT)
        await e.rd(RXDATA)
        await e.rd(RXDATA)
    # RX flush racing a store
    await e.wr(LEN, 3)
    for t in range(28, 72):
        await e.wr(CMD, mkcmd(0x03))
        await e.idle(t)
        await e.wr(CTRL, e.ctrlv() | 0x400)
        await e.run_busy(800, prx=0.05)
    # RX stall with waiting: pop at varied distances
    await clean(e)
    await e.wr(LEN, 40)
    await e.wr(CMD, mkcmd(0x03))
    k = 0
    while e.m.r['state'] != 5:
        await e.cycle()
        k += 1
        assert k < 2000, "model never reached RXWAIT"
    for dd in range(1, 24):
        await e.rd(RXDATA)
        await e.idle(dd - 1)
    await e.abort()
    await e.run_busy(500)
    # RX full with NOSTALL: pop racing the store
    for t in range(26, 44):
        await e.wr(CTRL, 1)
        k = 0
        while len(e.m.rx) < 8:
            await e.wr(LEN, 8 - len(e.m.rx))
            await e.wr(CMD, mkcmd(0x03))
            await e.run_busy(1000)
            k += 1
            assert k < 4
        await e.wr(ERRSTAT, 0x3F)
        await e.wr(RIS, 0xD)
        await e.wr(CTRL, 5)
        await e.wr(LEN, 2)
        await e.wr(CMD, mkcmd(0x03))
        await e.idle(t)
        await e.rd(RXDATA)
        await e.run_busy(600)
        await e.rd(ERRSTAT)
        await e.rd(REMAIN)


@cocotb.test()
async def test_poll(dut):
    e = await mk(dut, 909)
    rng = e.rng
    await cfg(e, div=0, setup=0, hold=1, desel=1)
    await e.wr(IE, 0x3F)
    for i in range(48):
        await pollcfg(e, rng.getrandbits(8), i % 8, rng.choice([0, 1, 2, 5]),
                      rng.choice([0, 0, 1, 3]), (i >> 3) & 1, rng.choice([0, 1, 2, 4, 30]))
        if i % 6 == 0:
            await e.wr(CLKDIV, rng.choice([0, 1, 2]) | (rng.randrange(4) << 8))
        e.miso_mode = rng.choice([2, 2, 2, 1])
        ln = rng.choice([0, 0, 1])
        wdir = rng.getrandbits(1)
        await e.wr(LEN, ln)
        await e.wr(CMD, mkcmd(rng.getrandbits(8), wdir=wdir, poll=1, wren=i & 1))
        await e.run_busy(1500, ptx=0.05, prx=0.05)
        await e.rd(POLLSTAT)
        await e.rd(STATUS)
        await e.rd(RIS)
        await e.wr(RIS, 0xD)
        if i % 8 == 0:
            await clean(e)
    # time base stops while EN = 0
    e.miso_mode = 2
    await e.wr(LEN, 0)
    for iv in (3, 5):
        await pollcfg(e, interval=iv, presc=2, tosel=0, timeout=0)
        await e.wr(CMD, mkcmd(0x02, poll=1))
        k = 0
        while e.m.r['seq'] != 3:
            await e.cycle()
            k += 1
            assert k < 500
        await e.idle(iv)
        await e.wr(CTRL, 0)
        await e.idle(40)
        await e.rd(STATUS)
        await e.wr(CTRL, 1)
        await e.run_busy(3000)
    # abort in PWAIT, POLLTIME rewritten mid-sequence
    e.miso_mode = 1
    await pollcfg(e, interval=6, presc=3, tosel=0, timeout=50)
    for t in range(40, 80, 3):
        await e.wr(CMD, mkcmd(0x02, poll=1))
        await e.idle(t)
        if t & 1:
            await e.abort()
        else:
            await e.wr(POLLTIME, 1 | (1 << 8) | (2 << 16))
        await e.run_busy(3000)
        await e.rd(POLLSTAT)
        await e.wr(POLLTIME, 3 | (50 << 16))


@cocotb.test()
async def test_irq_levels(dut):
    e = await mk(dut, 1010)
    await cfg(e, div=3, setup=1, hold=1, desel=1)
    await e.wr(IE, 0x3F)
    thrs = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 15]

    async def thr_sweep():
        for t in thrs:
            await e.wr(FIFOCTL, t | (t << 8))
            await e.rd(RIS)
            await e.rd(MIS)
            await e.cycle()

    for lvl in range(10):
        await thr_sweep()
        await e.wr(TXDATA, lvl * 17)
    await e.wr(ERRSTAT, 0x3F)
    await e.wr(LEN, 8)
    await e.wr(CMD, mkcmd(0x03))
    k = 0
    while e.m.r['seq'] != 0:
        await thr_sweep()
        k += 1
        assert k < 100
    await thr_sweep()
    for _ in range(9):
        await e.rd(RXDATA)
        await thr_sweep()
    await e.wr(ERRSTAT, 0x3F)
    await e.wr(RIS, 0xD)
    await e.wr(CLKDIV, 0)
    await pollcfg(e, interval=0, presc=0, tosel=0, timeout=1)
    for b in range(6):
        await e.wr(IE, 1 << b)
        await e.wr(FIFOCTL, 0x0300)
        await e.wr(LEN, 5)
        e.miso_mode = 2
        await e.wr(CMD, mkcmd(0x03))
        await e.run_busy(1000)
        await e.idle(2)
        await e.wr(RIS, 0xD)
        await e.wr(CMD, mkcmd(0x03))
        await e.idle(9)
        await e.abort()
        await e.run_busy(1000)
        await e.wr(RIS, 0x8)
        e.miso_mode = 1
        await e.wr(LEN, 0)
        await e.wr(CMD, mkcmd(0x05, poll=1))
        await e.run_busy(1000)
        await e.wr(RIS, 0x4)
        await e.wr(CTRL, e.ctrlv() | 0x400)
        await e.rd(RXDATA)
        await e.idle(3)
        await e.wr(ERRSTAT, 0x3F)
        await e.wr(TXDATA, 0x5A)
        await e.idle(3)
        await e.wr(CTRL, e.ctrlv() | 0x200)
        await e.idle(3)
        await e.wr(RIS, 0xD)


async def soak(dut, seed, ncyc):
    e = await mk(dut, seed)
    rng = e.rng
    e.miso_mode = 2
    await e.wr(CTRL, 1)
    await e.wr(CLKDIV, 0)
    await e.wr(CSTIME, 0x00010101)
    await e.wr(POLLCFG, 0x00010005)
    await e.wr(POLLTIME, 0x00040001)
    p = 0.2
    nxt = 0
    while e.n < ncyc:
        if e.n >= nxt:
            p = rng.choice([0.04, 0.1, 0.2, 0.45])
            nxt = e.n + 300
        if rng.random() >= p:
            await e.cycle()
            continue
        a = rng.randrange(100)
        if a < 14:
            await e.wr(TXDATA, rng.getrandbits(32))
        elif a < 28:
            await e.rd(RXDATA)
        elif a < 42:
            c = mkcmd(rng.getrandbits(8), rng.randrange(4), rng.choice([0, 0, 0, 1, 2, 7, 15]),
                      rng.getrandbits(1), 1 if rng.random() < 0.3 else 0, 1 if rng.random() < 0.3 else 0)
            await e.wr(CMD, c | (rng.getrandbits(15) << 17))
        elif a < 48:
            await e.wr(LEN, rng.choice([0, 0, 1, 1, 2, 3, 5, 9, 20]))
        elif a < 51:
            await e.wr(ADDR, rng.getrandbits(32))
        elif a < 56:
            await e.wr(CLKDIV, rng.choice([0, 0, 0, 1, 1, 2, 3]) | (rng.randrange(4) << 8)
                       | (rng.getrandbits(22) << 10))
        elif a < 61:
            await e.wr(CSTIME, rng.choice([0, 0, 1, 2, 3]) | (rng.choice([0, 0, 1, 2, 3]) << 8)
                       | (rng.choice([0, 0, 1, 2, 5]) << 16))
        elif a < 68:
            v = 1 if rng.random() < 0.9 else 0
            v |= rng.getrandbits(1) << 1
            if rng.random() < 0.25:
                v |= 4
            if rng.random() < 0.2:
                v |= 0x100
            if rng.random() < 0.1:
                v |= 0x200
            if rng.random() < 0.1:
                v |= 0x400
            await e.wr(CTRL, v | (rng.getrandbits(21) << 11))
        elif a < 73:
            await e.wr(FIFOCTL, rng.randrange(9) | (rng.randrange(9) << 8)
                       | (rng.choice([0, 0, 0, 1, 2, 3, 8, 9]) << 16))
        elif a < 78:
            await e.wr(ERRSTAT, rng.getrandbits(6))
        elif a < 83:
            await e.wr(POLLCFG, rng.getrandbits(8) | (rng.randrange(8) << 8)
                       | (rng.choice([0, 0, 1, 2, 4]) << 16))
        elif a < 88:
            await e.wr(POLLTIME, rng.choice([0, 0, 1, 2, 5]) | (rng.getrandbits(1) << 8)
                       | (rng.choice([0, 1, 2, 3, 8, 20]) << 16))
        elif a < 90:
            await e.wr(WRENOP, rng.getrandbits(32))
        elif a < 94:
            await e.wr(IE, rng.getrandbits(6))
        elif a < 98:
            await e.wr(RIS, rng.getrandbits(6))
        else:
            await e.rd(rng.choice([0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16, 17, 18]) * 4)
    await e.wr(CTRL, 0x101)
    await e.run_busy(3000, ptx=0.1, prx=0.1)


@cocotb.test()
async def test_soak_a(dut):
    await soak(dut, 4242, 25000)


@cocotb.test()
async def test_soak_b(dut):
    await soak(dut, 777, 25000)
