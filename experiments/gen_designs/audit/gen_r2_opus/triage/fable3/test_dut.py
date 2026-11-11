import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

IDLE, WAIT, SETUP, CELL_A, CELL_B, PAUSE, HOLD = range(7)

ALL_OFFS = [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38]
UNMAPPED = [0x3C, 0x40, 0x44, 0x80, 0x100, 0x200, 0x400, 0x7FC, 0x800, 0x820, 0xFFC]
SCAN = [0x30, 0x30, 0x30, 0x28, 0x28, 0x34, 0x34, 0x1C, 0x1C, 0x1C, 0x00, 0x04, 0x08, 0x0C,
        0x10, 0x14, 0x18, 0x24, 0x2C, 0x38, 0x3C, 0x420, 0xFFC]


class Model:
    """Cycle-accurate reference model written from the specification."""
    now = 0

    def reset(self):
        self.en = 0
        self.mode = 0
        self.late = 0
        self.div = 4
        self.css = 1
        self.csh = 1
        self.csd = 3
        self.r_op = 0
        self.r_am = 0
        self.r_du = 0
        self.r_dir = 0
        self.r_poll = 0
        self.addr = 0
        self.ln = 0
        self.pc_bit = 0
        self.pc_pol = 0
        self.pc_max = 0
        self.pc_int = 0x0100
        self.inten = 0
        self.done = 0
        self.tout = 0
        self.err = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.busy = 0
        self.stall = 0
        self.stall_x = False
        self.dcount = 0
        self.pcount = 0
        self.plast = 0
        self.cs = 1
        self.sck = 0
        self.mosi = 0
        self.st = IDLE
        self.desel = 0
        self.fall_at = 0
        self.s1 = 0
        self.s2 = 0
        self.T = 1
        self.cnt = 0
        self.hs = 0
        self.f_css = 0
        self.f_csh = 0
        self.f_csd = 0
        self.f_mode = 0
        self.f_late = 0
        self.hdr = []
        self.hi = 0
        self.in_data = False
        self.bit_i = 0
        self.bytes_left = 0
        self.shift = 0
        self.txbyte = 0
        self.aborted = False
        self.c_op = 0
        self.c_am = 0
        self.c_du = 0
        self.c_dir = 0
        self.c_poll = 0
        self.c_addr = 0
        self.c_len = 0
        self.p_bit = 0
        self.p_pol = 0
        self.p_max = 0
        self.p_int = 0
        self.x_rxrd = False
        self.x_rxclr = False
        self.x_pop = False
        self.x_push = None
        self.x_err = 0
        self.x_done = 0
        self.x_tout = 0
        self.x_mode = 0
        self.x_now = 0

    def intstat(self):
        return self.done | ((1 if self.err else 0) << 1) | (self.tout << 2)

    def read(self, paddr):
        i = (paddr >> 2) & 0x3FF
        mask = 0xFFFFFFFF
        v = 0
        if i == 0:
            v = self.en | (self.mode << 1) | (self.late << 2)
        elif i == 1:
            v = self.div
        elif i == 2:
            v = self.css | (self.csh << 8) | (self.csd << 16)
        elif i == 3:
            v = (self.r_op | (self.r_am << 8) | (self.r_du << 12) | (self.r_dir << 16)
                 | (self.r_poll << 17))
        elif i == 4:
            v = self.addr
        elif i == 5:
            v = self.ln
        elif i == 7:
            v = self.rx[0] if self.rx else 0
        elif i == 8:
            lt = len(self.tx)
            lr = len(self.rx)
            v = (self.busy | (self.stall << 1) | ((1 if lt == 8 else 0) << 2)
                 | ((1 if lt == 0 else 0) << 3) | ((1 if lr == 8 else 0) << 4)
                 | ((1 if lr == 0 else 0) << 5) | (lt << 8) | (lr << 12) | (self.dcount << 16))
            if self.stall_x:
                mask = 0xFFFFFFFD
        elif i == 9:
            v = self.pc_bit | (self.pc_pol << 3) | (self.pc_max << 8) | (self.pc_int << 16)
        elif i == 10:
            v = self.plast | (self.pcount << 8)
        elif i == 11:
            v = self.inten
        elif i == 12:
            v = self.intstat()
        elif i == 13:
            v = self.err
        elif i == 14:
            v = 0x53460102
        return v, mask

    def frame_start(self):
        self.cs = 0
        self.T = self.div + 1
        self.f_css = self.css
        self.f_csh = self.csh
        self.f_csd = self.csd
        self.f_mode = self.mode
        self.f_late = self.late
        self.cnt = 0
        self.st = SETUP
        self.hs = self.css + 1
        self.aborted = False
        bits = [(self.c_op >> (7 - b)) & 1 for b in range(8)]
        if self.c_am == 1:
            bits += [(self.c_addr >> (23 - b)) & 1 for b in range(24)]
        elif self.c_am == 2:
            bits += [(self.c_addr >> (31 - b)) & 1 for b in range(32)]
        bits += [0] * self.c_du
        self.hdr = bits
        self.hi = 0
        self.in_data = False
        self.bit_i = 0
        self.bytes_left = 1 if self.c_poll else self.c_len

    def data_bit(self):
        if self.c_dir and not self.c_poll:
            return (self.txbyte >> (7 - self.bit_i)) & 1
        return 0

    def start_cell(self, bit):
        self.sck = 0
        self.mosi = bit
        self.st = CELL_A

    def begin_next(self):
        if self.hi < len(self.hdr):
            bit = self.hdr[self.hi]
            self.hi += 1
            self.start_cell(bit)
        elif self.in_data:
            self.start_cell(self.data_bit())
        elif self.bytes_left == 0:
            self.st = HOLD
            self.hs = self.f_csh + 1
            self.sck = self.f_mode
            self.stall = 0
        else:
            if self.c_poll:
                ok = True
            elif self.c_dir:
                ok = len(self.tx) > 0
                if ok:
                    self.txbyte = self.tx[0]
                    self.x_pop = True
            else:
                lv = len(self.rx)
                if self.x_rxrd and lv > 0:
                    lv -= 1
                if self.x_push is not None:
                    lv += 1
                if self.x_rxclr:
                    lv = 0
                ok = lv < 8
            if ok:
                self.in_data = True
                self.bit_i = 0
                self.stall = 0
                self.start_cell(self.data_bit())
            else:
                self.st = PAUSE
                self.sck = self.f_mode
                self.stall = 1

    def rise(self):
        now = self.x_now
        self.cs = 1
        self.mosi = 0
        self.sck = self.x_mode
        self.stall = 0
        self.stall_x = False
        d = (self.f_csd + 1) * self.T
        self.desel = now + d
        if self.aborted:
            self.busy = 0
            self.x_err |= 16
            self.st = IDLE
        elif not self.c_poll:
            self.busy = 0
            self.x_done = 1
            self.st = IDLE
        else:
            if ((self.plast >> self.p_bit) & 1) == self.p_pol:
                self.busy = 0
                self.x_done = 1
                self.st = IDLE
            elif self.p_max != 0 and self.pcount == self.p_max:
                self.busy = 0
                self.x_tout = 1
                self.st = IDLE
            else:
                self.st = WAIT
                self.fall_at = now + max(d, self.p_int)

    def tick(self, m):
        st = self.st
        if st == SETUP:
            self.hs -= 1
            if self.hs == 0:
                self.begin_next()
        elif st == CELL_A:
            self.sck = 1
            if not self.f_late:
                self.shift = ((self.shift << 1) | m) & 0xFF
            self.st = CELL_B
        elif st == CELL_B:
            if self.f_late:
                self.shift = ((self.shift << 1) | m) & 0xFF
            if self.in_data:
                self.bit_i += 1
                if self.bit_i == 8:
                    self.bit_i = 0
                    self.in_data = False
                    self.bytes_left -= 1
                    self.dcount = (self.dcount + 1) & 0xFFFF
                    if self.c_poll:
                        self.plast = self.shift
                        self.pcount = (self.pcount + 1) & 0xFF
                    elif not self.c_dir:
                        self.x_push = self.shift
            self.begin_next()
        elif st == PAUSE:
            self.begin_next()
        elif st == HOLD:
            self.hs -= 1
            if self.hs == 0:
                self.rise()

    def edge(self, psel, pen, pwr, paddr, pwdata, miso):
        self.now += 1
        now = self.now
        idx = (paddr >> 2) & 0x3FF
        acc = bool(psel and pen)
        wr = acc and bool(pwr)
        rd = acc and not pwr
        w = pwdata & 0xFFFFFFFF
        irq_n = 1 if (self.intstat() & self.inten) else 0
        m_used = self.s2
        self.s2 = self.s1
        self.s1 = miso
        mode_b = self.mode
        busy_b = self.busy
        ctl = wr and idx == 0
        abort = ctl and bool((w >> 10) & 1)
        txclr = abort or (ctl and bool((w >> 8) & 1))
        rxclr = abort or (ctl and bool((w >> 9) & 1))
        go = wr and idx == 3 and bool((w >> 31) & 1)
        self.x_rxrd = rd and idx == 7
        self.x_rxclr = rxclr
        self.x_pop = False
        self.x_push = None
        self.x_err = 0
        self.x_done = 0
        self.x_tout = 0
        self.x_mode = mode_b
        self.x_now = now

        st = self.st
        if st == IDLE:
            self.sck = mode_b
        elif st == WAIT:
            self.sck = mode_b
            if abort:
                self.busy = 0
                self.x_err |= 16
                self.st = IDLE
            elif now >= self.fall_at:
                self.frame_start()
        else:
            skip = False
            if abort:
                self.aborted = True
                if st != HOLD:
                    if st == PAUSE:
                        self.stall_x = True
                    self.stall = 0
                    self.st = HOLD
                    self.hs = self.f_csh + 1
                    self.cnt = 0
                    self.sck = self.f_mode
                    skip = True
            if not skip:
                self.cnt += 1
                if self.cnt == self.T:
                    self.cnt = 0
                    self.tick(m_used)

        if go:
            if busy_b:
                self.x_err |= 4
            elif (not self.en) or ((w >> 8) & 3) == 3:
                self.x_err |= 8
            else:
                self.busy = 1
                self.dcount = 0
                self.pcount = 0
                self.c_op = w & 0xFF
                self.c_am = (w >> 8) & 3
                self.c_du = (w >> 12) & 0xF
                self.c_dir = (w >> 16) & 1
                self.c_poll = (w >> 17) & 1
                self.c_addr = self.addr
                self.c_len = self.ln
                self.p_bit = self.pc_bit
                self.p_pol = self.pc_pol
                self.p_max = self.pc_max
                self.p_int = self.pc_int
                self.st = WAIT
                self.fall_at = max(now + 1, self.desel)

        # TX FIFO
        lv = len(self.tx)
        if self.x_pop:
            self.tx.pop(0)
        if wr and idx == 6:
            if lv == 8:
                self.x_err |= 1
            else:
                self.tx.append(w & 0xFF)
        if txclr:
            self.tx = []
        # RX FIFO
        lv = len(self.rx)
        if self.x_rxrd:
            if lv == 0:
                self.x_err |= 2
            else:
                self.rx.pop(0)
        if self.x_push is not None and lv < 8:
            self.rx.append(self.x_push)
        if rxclr:
            self.rx = []

        # flags
        if wr and idx == 12:
            if w & 1:
                self.done = 0
            if w & 4:
                self.tout = 0
        if wr and idx == 13:
            self.err &= ~(w & 0x1F)
        if self.x_done:
            self.done = 1
        if self.x_tout:
            self.tout = 1
        self.err |= self.x_err
        self.irq = irq_n

        # plain register writes
        if wr:
            if idx == 0:
                self.en = w & 1
                self.mode = (w >> 1) & 1
                self.late = (w >> 2) & 1
            elif idx == 1:
                self.div = w & 0xFF
            elif idx == 2:
                self.css = w & 0xF
                self.csh = (w >> 8) & 0xF
                self.csd = (w >> 16) & 0xF
            elif idx == 3:
                self.r_op = w & 0xFF
                self.r_am = (w >> 8) & 3
                self.r_du = (w >> 12) & 0xF
                self.r_dir = (w >> 16) & 1
                self.r_poll = (w >> 17) & 1
            elif idx == 4:
                self.addr = w
            elif idx == 5:
                self.ln = w & 0xFFFF
            elif idx == 9:
                self.pc_bit = w & 7
                self.pc_pol = (w >> 3) & 1
                self.pc_max = (w >> 8) & 0xFF
                self.pc_int = (w >> 16) & 0xFFFF
            elif idx == 11:
                self.inten = w & 7


class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.miso_fn = None
        self.k = 0
        self.sig = [dut.PSEL, dut.PENABLE, dut.PWRITE, dut.PADDR, dut.PWDATA, dut.miso_i]
        self.drv = [None] * 6
        self.last_paddr = 0

    def set_in(self, psel, pen, pwr, paddr, pwdata, miso):
        vals = (psel, pen, pwr, paddr, pwdata, miso)
        for i in range(6):
            if self.drv[i] != vals[i]:
                self.sig[i].value = vals[i]
                self.drv[i] = vals[i]
        self.last_paddr = paddr

    async def reset(self):
        d = self.dut
        cocotb.start_soon(Clock(d.PCLK, CLK_NS, "ns").start())
        self.set_in(0, 0, 0, 0, 0, 0)
        d.PRESETn.value = 0
        await ClockCycles(d.PCLK, 2)
        await FallingEdge(d.PCLK)
        self.check(0)
        d.PRESETn.value = 1

    def check_prdata(self, paddr):
        exp, mask = self.m.read(paddr)
        got = int(self.dut.PRDATA.value)
        assert (got & mask) == (exp & mask), (
            f"edge {self.m.now}: PRDATA at {hex(paddr)} got {hex(got)} expected {hex(exp)}")

    def check(self, paddr):
        d = self.dut
        m = self.m
        got = (int(d.cs_n_o.value), int(d.sck_o.value), int(d.mosi_o.value),
               int(d.IRQ.value), int(d.PREADY.value))
        exp = (m.cs, m.sck, m.mosi, m.irq, 1)
        assert got == exp, f"edge {m.now}: (cs_n,sck,mosi,irq,pready) got {got} expected {exp}"
        self.check_prdata(paddr)

    def junk(self, base):
        return base | self.rng.getrandbits(2) | (self.rng.getrandbits(20) << 12)

    def scan_addr(self):
        self.k += 1
        if self.k & 1:
            base = 0x20
        else:
            base = self.rng.choice(SCAN)
        return self.junk(base)

    async def cycle(self, psel=0, pen=0, pwr=0, paddr=None, pwdata=0):
        d = self.dut
        rng = self.rng
        if paddr is None:
            paddr = self.scan_addr()
        if not psel:
            pen = 1 if rng.random() < 0.2 else 0
            pwr = rng.getrandbits(1)
            pwdata = rng.getrandbits(32) if rng.random() < 0.3 else pwdata
        if self.miso_fn is None:
            miso = rng.getrandbits(1)
        else:
            miso = self.miso_fn(self)
        self.set_in(psel, pen, pwr, paddr, pwdata, miso)
        await Timer(1, "ns")
        self.check_prdata(paddr)
        await RisingEdge(d.PCLK)
        self.m.edge(psel, pen, pwr, paddr, pwdata, miso)
        await FallingEdge(d.PCLK)
        self.check(paddr)

    async def idle(self, n):
        for _ in range(n):
            await self.cycle()

    async def wr(self, base, data):
        a = self.junk(base)
        await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)

    async def rd(self, base):
        a = self.junk(base)
        await self.cycle(1, 0, 0, a, 0)
        await self.cycle(1, 1, 0, a, 0)

    async def scan_all(self):
        for a in ALL_OFFS + UNMAPPED:
            await self.cycle(0, 0, 0, self.junk(a), 0)
        for _ in range(6):
            a = self.rng.randrange(0x3C, 0x1000) & 0xFFC
            await self.cycle(0, 0, 0, self.junk(a), 0)

    def cur_ctrl(self):
        return self.m.en | (self.m.mode << 1) | (self.m.late << 2)

    async def cfg(self, en=1, mode=0, late=0, div=None, cst=None):
        rng = self.rng
        await self.wr(0x00, en | (mode << 1) | (late << 2) | (rng.getrandbits(5) << 3)
                      | (rng.getrandbits(21) << 11))
        if div is not None:
            await self.wr(0x04, div | (rng.getrandbits(24) << 8))
        if cst is not None:
            v = cst[0] | (cst[1] << 8) | (cst[2] << 16)
            v |= (rng.getrandbits(4) << 4) | (rng.getrandbits(4) << 12) | (rng.getrandbits(12) << 20)
            await self.wr(0x08, v)

    async def go(self, op, amode=0, dummy=0, dirw=0, poll=0):
        rng = self.rng
        v = op | (amode << 8) | (dummy << 12) | (dirw << 16) | (poll << 17) | (1 << 31)
        v |= (rng.getrandbits(2) << 10) | (rng.getrandbits(13) << 18)
        await self.wr(0x0C, v)

    async def pollcfg(self, bit, pol, maxp, interval):
        v = bit | (pol << 3) | (maxp << 8) | (interval << 16) | (self.rng.getrandbits(4) << 4)
        await self.wr(0x24, v)

    async def abort(self):
        await self.wr(0x00, self.cur_ctrl() | (1 << 10))

    async def clear_flags(self):
        await self.wr(0x34, 0x1F)
        await self.wr(0x30, 0x5)

    async def wait_idle(self, n):
        c = 0
        while self.m.busy and c < n:
            await self.cycle()
            c += 1

    async def wait_stall(self, n):
        c = 0
        while self.m.busy and not self.m.stall and c < n:
            await self.cycle()
            c += 1

    async def finish(self):
        if self.m.busy:
            await self.abort()
        await self.wait_idle(6000)

    async def run(self, maxc, p_tx=0.0, p_rx=0.0):
        rng = self.rng
        start = self.m.now
        while self.m.busy and self.m.now - start < maxc:
            r = rng.random()
            if r < p_tx and (len(self.m.tx) < 8 or rng.random() < 0.05):
                await self.wr(0x18, rng.getrandbits(32))
            elif p_tx <= r < p_tx + p_rx and (self.m.rx or rng.random() < 0.05):
                await self.rd(0x1C)
            else:
                await self.cycle()
        await self.finish()

    async def drain(self):
        n = 0
        while self.m.rx and n < 10:
            await self.rd(0x1C)
            n += 1

    async def async_reset(self):
        d = self.dut
        await Timer(2, "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.check(self.last_paddr)
        # writes during reset must have no effect
        self.set_in(1, 1, 1, 0x00, 0x7, 1)
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        self.check(0x00)
        self.set_in(1, 1, 1, 0x18, 0xAB, 1)
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        self.check(0x18)
        self.set_in(0, 0, 0, 0x20, 0, 0)
        await Timer(1, "ns")
        self.check(0x20)
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        self.check(0x20)
        d.PRESETn.value = 1

    async def misc(self):
        rng = self.rng
        k = rng.randrange(14)
        if k == 0:
            await self.wr(0x04, rng.randrange(0, 7))
        elif k == 1:
            await self.wr(0x08, rng.randrange(4) | (rng.randrange(4) << 8) | (rng.randrange(4) << 16))
        elif k == 2:
            await self.wr(0x00, rng.getrandbits(3))
        elif k == 3:
            await self.wr(0x0C, rng.getrandbits(32) | (1 << 31))
        elif k == 4:
            await self.wr(0x0C, rng.getrandbits(31))
        elif k == 5:
            await self.wr(0x10, rng.getrandbits(32))
        elif k == 6:
            await self.wr(0x14, rng.randrange(0, 16))
        elif k == 7:
            await self.pollcfg(rng.randrange(8), rng.getrandbits(1), rng.randrange(0, 4),
                               rng.randrange(0, 30))
        elif k == 8:
            await self.wr(0x2C, rng.getrandbits(32))
        elif k == 9:
            await self.wr(0x30, rng.getrandbits(3))
        elif k == 10:
            await self.wr(0x34, rng.getrandbits(5))
        elif k == 11:
            await self.wr(0x00, self.cur_ctrl() | (1 << 8))
        elif k == 12:
            await self.wr(0x00, self.cur_ctrl() | (1 << 9))
        else:
            await self.rd(rng.choice(ALL_OFFS))

    async def rand_action(self, dirw, poll, p_abort):
        rng = self.rng
        r = rng.random()
        ptx = 0.2 if (dirw and not poll) else 0.03
        prx = 0.2 if (not dirw and not poll) else 0.03
        if r < p_abort:
            await self.abort()
        elif r < p_abort + ptx:
            if len(self.m.tx) < 8 or rng.random() < 0.1:
                await self.wr(0x18, rng.getrandbits(32))
            else:
                await self.idle(1)
        elif r < p_abort + ptx + prx:
            if self.m.rx or rng.random() < 0.1:
                await self.rd(0x1C)
            else:
                await self.idle(1)
        elif r < p_abort + ptx + prx + 0.05:
            await self.misc()
        else:
            await self.idle(rng.randrange(1, 5))


async def new_tb(dut, seed):
    tb = TB()
    tb.setup(dut, seed)
    await tb.reset()
    return tb


@cocotb.test()
async def test_01_reset_values(dut):
    tb = await new_tb(dut, 1)
    await tb.scan_all()
    await tb.idle(10)
    await tb.scan_all()


@cocotb.test()
async def test_02_registers(dut):
    tb = await new_tb(dut, 2)
    rng = tb.rng
    for pat in (0xFFFFFFFF, 0x00000000, 0xAAAAAAAA, 0x55555555):
        for off in ALL_OFFS:
            await tb.wr(off, pat)
        await tb.scan_all()
        await tb.finish()
    for off in UNMAPPED:
        await tb.wr(off, rng.getrandbits(32))
    await tb.scan_all()
    for off in (0x1C, 0x20, 0x28, 0x38):
        await tb.wr(off, rng.getrandbits(32))
    await tb.scan_all()
    for _ in range(120):
        off = rng.choice(ALL_OFFS + [0x3C, 0x40])
        data = rng.getrandbits(32)
        if off == 0x0C:
            data &= 0x7FFFFFFF
        await tb.wr(off, data)
        if rng.random() < 0.5:
            await tb.rd(rng.choice(ALL_OFFS))
        await tb.idle(rng.randrange(0, 3))
    await tb.scan_all()
    # MODE toggling while idle: sck follows
    for v in (2, 0, 3, 1, 6, 4, 2, 0):
        await tb.wr(0x00, v)
        await tb.idle(2)
    await tb.finish()


@cocotb.test()
async def test_03_fifo_errors_irq(dut):
    tb = await new_tb(dut, 3)
    for i in range(10):
        await tb.wr(0x18, 0x10 + i)
        await tb.idle(1)
    await tb.scan_all()
    await tb.wr(0x2C, 2)
    await tb.idle(3)
    await tb.wr(0x34, 0)
    await tb.wr(0x34, 0x1E)
    await tb.wr(0x34, 0x01)
    await tb.idle(3)
    await tb.wr(0x18, 0x77)
    await tb.wr(0x30, 0x7)
    await tb.idle(2)
    await tb.wr(0x00, 1 << 8)
    await tb.idle(2)
    for i in range(3):
        await tb.wr(0x18, 0x30 + i)
    await tb.rd(0x1C)
    await tb.idle(3)
    await tb.rd(0x1C)
    await tb.wr(0x34, 0x02)
    await tb.idle(2)
    await tb.wr(0x00, 1 << 9)
    await tb.idle(2)
    # BADCMD: EN = 0
    await tb.wr(0x0C, (1 << 31) | 0x9F)
    await tb.idle(3)
    await tb.wr(0x34, 0x08)
    # BADCMD: AMODE = 3
    await tb.wr(0x00, 1)
    await tb.wr(0x0C, (1 << 31) | 0x39F)
    await tb.idle(3)
    await tb.wr(0x2C, 0)
    await tb.idle(2)
    await tb.wr(0x2C, 7)
    await tb.idle(2)
    for b in range(5):
        await tb.wr(0x34, 1 << b)
        await tb.idle(2)
    await tb.wr(0x00, 1 | (1 << 10))
    await tb.idle(3)
    await tb.scan_all()
    await tb.finish()


CMD_TABLE = [
    (0, 0, 4, 1, 1, 3, 0x9F, 0, 0, 0, 3),
    (1, 0, 1, 0, 0, 0, 0x03, 1, 0, 0, 4),
    (0, 1, 0, 2, 3, 1, 0x0B, 1, 8, 0, 5),
    (1, 1, 2, 1, 2, 2, 0x13, 2, 1, 0, 2),
    (0, 0, 0, 0, 0, 0, 0x02, 1, 0, 1, 6),
    (1, 0, 3, 3, 1, 0, 0x12, 2, 0, 1, 3),
    (0, 1, 1, 1, 1, 1, 0x06, 0, 0, 1, 0),
    (1, 1, 0, 5, 4, 6, 0xA5, 0, 15, 0, 1),
    (0, 0, 2, 15, 15, 15, 0x5A, 0, 2, 1, 2),
    (0, 0, 1, 0, 0, 0, 0xFF, 2, 15, 0, 0),
    (0, 0, 0, 0, 0, 0, 0x00, 0, 0, 0, 9),
    (1, 1, 1, 0, 0, 0, 0x81, 2, 3, 1, 9),
]


@cocotb.test()
async def test_04_basic_commands(dut):
    tb = await new_tb(dut, 4)
    rng = tb.rng
    for (mode, late, div, css, csh, csd, op, amode, dummy, dirw, ln) in CMD_TABLE:
        await tb.cfg(1, mode, late, div, (css, csh, csd))
        await tb.wr(0x10, rng.getrandbits(32))
        await tb.wr(0x14, ln | (rng.getrandbits(16) << 16))
        await tb.wr(0x2C, rng.choice([7, 7, 1, 5, 0]))
        if dirw:
            for _ in range(min(ln, 8)):
                await tb.wr(0x18, rng.getrandbits(8))
        await tb.go(op, amode, dummy, dirw, 0)
        await tb.run(4000, p_tx=0.2 if dirw else 0.0, p_rx=0.0 if dirw else 0.2)
        await tb.idle(4)
        await tb.drain()
        await tb.clear_flags()
        await tb.idle(2)
    await tb.scan_all()


@cocotb.test()
async def test_05_pause_write(dut):
    tb = await new_tb(dut, 5)
    rng = tb.rng
    await tb.wr(0x2C, 7)
    for (div, mode) in [(0, 0), (1, 1), (2, 0)]:
        t = div + 1
        for j in range(0, 2 * t + 2):
            await tb.cfg(1, mode, 0, div, (1, 1, 0))
            await tb.wr(0x14, 3)
            await tb.go(0x02, 0, 0, 1, 0)
            await tb.wait_stall(400)
            await tb.idle(j)
            await tb.wr(0x18, rng.getrandbits(8))
            await tb.wait_stall(400)
            await tb.idle((j * 3) % (2 * t + 1))
            await tb.wr(0x18, rng.getrandbits(8))
            await tb.wr(0x18, rng.getrandbits(8))
            await tb.run(2000, p_tx=0.3)
            await tb.clear_flags()
    # TXCLR around the take edge
    await tb.cfg(1, 0, 0, 0, (1, 0, 0))
    await tb.wr(0x14, 2)
    for j in range(0, 26):
        await tb.wr(0x18, 0xC3)
        await tb.wr(0x18, 0x3C)
        await tb.go(0x02, 0, 0, 1, 0)
        await tb.idle(j)
        await tb.wr(0x00, 1 | (1 << 8))
        await tb.idle(6)
        await tb.run(600, p_tx=0.3)
    await tb.clear_flags()
    # TXDATA write to a full FIFO around the take edge
    await tb.wr(0x14, 10)
    for j in range(8, 26):
        for i in range(8):
            await tb.wr(0x18, rng.getrandbits(8))
        await tb.go(0x02, 0, 0, 1, 0)
        await tb.idle(j)
        await tb.wr(0x18, rng.getrandbits(8))
        await tb.run(900, p_tx=0.3)
        if j % 2:
            await tb.clear_flags()
    await tb.scan_all()


@cocotb.test()
async def test_06_pause_read(dut):
    tb = await new_tb(dut, 6)
    await tb.wr(0x2C, 7)
    for (div, late) in [(0, 0), (1, 1)]:
        t = div + 1
        for j in range(0, 2 * t + 3):
            await tb.cfg(1, 0, late, div, (0, 1, 0))
            await tb.wr(0x14, 11)
            await tb.go(0x03, 0, 0, 0, 0)
            await tb.wait_stall(3000)
            await tb.idle(j + 3)
            await tb.rd(0x1C)
            await tb.wait_stall(300)
            await tb.idle(j)
            await tb.wr(0x00, tb.cur_ctrl() | (1 << 9))
            await tb.run(3000, p_rx=0.3)
            await tb.drain()
            await tb.clear_flags()
    # RXDATA reads swept across a short read command (empty-read / push coincidences)
    await tb.cfg(1, 1, 0, 0, (0, 0, 0))
    await tb.wr(0x14, 3)
    for j in range(8, 70):
        await tb.go(0x03, 0, 0, 0, 0)
        await tb.idle(j)
        await tb.rd(0x1C)
        await tb.run(400)
        await tb.rd(0x1C)
        await tb.wr(0x00, tb.cur_ctrl() | (1 << 9))
        if j % 4 == 0:
            await tb.clear_flags()
    await tb.scan_all()


async def poll_cmd(tb, bit, pol, maxp, interval, fn, amode=0, dummy=0, dirw=0, budget=3000):
    await tb.pollcfg(bit, pol, maxp, interval)
    tb.miso_fn = fn
    await tb.go(0x05, amode, dummy, dirw, 1)
    await tb.run(budget)
    tb.miso_fn = None
    await tb.idle(3)
    await tb.clear_flags()


@cocotb.test()
async def test_07_poll(dut):
    tb = await new_tb(dut, 7)
    rng = tb.rng
    await tb.cfg(1, 0, 0, 1, (0, 0, 1))
    await tb.wr(0x2C, 7)
    await tb.wr(0x14, 5)
    # immediate match
    await poll_cmd(tb, 0, 0, 0, 5, lambda t: 0)
    await poll_cmd(tb, 7, 1, 3, 5, lambda t: 1)
    # match on the k-th read
    for k in (1, 2, 4):
        await poll_cmd(tb, 3, 1, 0, 7, lambda t, k=k: 1 if t.m.pcount >= k else 0)
        await poll_cmd(tb, 5, 0, 6, 2, lambda t, k=k: 0 if t.m.pcount >= k else 1)
    # timeouts
    for mp in (1, 2, 3):
        await poll_cmd(tb, 1, 1, mp, 3, lambda t: 0)
    # match exactly at the limit: DONE wins
    await poll_cmd(tb, 1, 1, 3, 3, lambda t: 1 if t.m.pcount >= 2 else 0)
    # interval versus deselect time (D = 4)
    for iv in (0, 1, 3, 4, 5, 9, 40):
        await poll_cmd(tb, 2, 1, 3, iv, lambda t: 0)
    # default-like long interval
    await poll_cmd(tb, 2, 1, 2, 256, lambda t: 0)
    # bit / polarity sweep with random status bytes
    for bit in range(8):
        for pol in (0, 1):
            await poll_cmd(tb, bit, pol, 4, 1, None)
    # address / dummy / DIR ignored, FIFOs unused
    for i in range(3):
        await tb.wr(0x18, 0xE0 + i)
    await tb.wr(0x10, 0x12345678)
    await poll_cmd(tb, 0, 1, 2, 2, None, amode=1, dummy=2, dirw=1)
    await poll_cmd(tb, 0, 1, 2, 2, None, amode=2, dummy=0, dirw=0)
    await poll_cmd(tb, 6, 0, 2, 2, None, amode=0, dummy=5, dirw=1)
    # modes and late sampling, config changes between polls
    for (mode, late, div) in [(1, 1, 0), (1, 0, 2), (0, 1, 1)]:
        await tb.cfg(1, mode, late, div, (rng.randrange(3), rng.randrange(3), rng.randrange(3)))
        await poll_cmd(tb, rng.randrange(8), rng.getrandbits(1), 5, 3, None)
    await tb.scan_all()


@cocotb.test()
async def test_08_poll_count_wrap(dut):
    tb = await new_tb(dut, 8)
    await tb.cfg(1, 0, 0, 0, (0, 0, 0))
    await tb.wr(0x2C, 5)
    await tb.pollcfg(0, 1, 0, 0)
    base = tb.m.now
    tb.miso_fn = lambda t: 1 if t.m.now - base > 9250 else 0
    await tb.go(0x05, 0, 0, 0, 1)
    await tb.run(12000)
    tb.miso_fn = None
    await tb.idle(5)
    await tb.scan_all()


@cocotb.test()
async def test_09_abort_write(dut):
    tb = await new_tb(dut, 9)
    await tb.cfg(1, 0, 0, 1, (1, 1, 9))
    await tb.wr(0x14, 2)
    await tb.wr(0x2C, 7)
    for k in range(0, 82):
        await tb.wr(0x18, 0xA5 ^ k)
        await tb.go(0x02, 0, 0, 1, 0)
        await tb.idle(k)
        await tb.abort()
        await tb.wait_idle(600)
        if k % 4 == 3:
            await tb.clear_flags()
    await tb.finish()
    await tb.cfg(1, 1, 1, 1, (1, 1, 2))
    await tb.wr(0x14, 1)
    for k in range(48, 86):
        await tb.wr(0x18, 0x5A ^ k)
        await tb.go(0x02, 0, 0, 1, 0)
        await tb.idle(k)
        await tb.abort()
        await tb.wait_idle(600)
        await tb.clear_flags()
    await tb.scan_all()


@cocotb.test()
async def test_10_abort_poll(dut):
    tb = await new_tb(dut, 10)
    await tb.cfg(1, 1, 0, 0, (0, 1, 2))
    await tb.wr(0x2C, 7)
    await tb.pollcfg(4, 1, 0, 12)
    tb.miso_fn = lambda t: 0
    for k in range(0, 100):
        await tb.go(0x05, 0, 0, 0, 1)
        await tb.idle(k)
        await tb.abort()
        await tb.wait_idle(600)
        if k % 2:
            await tb.clear_flags()
    # abort around a matching (normally ending) poll frame
    tb.miso_fn = lambda t: 1
    for k in range(24, 44):
        await tb.go(0x05, 0, 0, 0, 1)
        await tb.idle(k)
        await tb.abort()
        await tb.wait_idle(600)
        await tb.clear_flags()
    tb.miso_fn = None
    await tb.scan_all()


@cocotb.test()
async def test_11_abort_read(dut):
    tb = await new_tb(dut, 11)
    await tb.cfg(1, 0, 1, 0, (1, 0, 1))
    await tb.wr(0x14, 2)
    await tb.wr(0x2C, 7)
    for k in range(0, 60):
        await tb.go(0x03, 0, 0, 0, 0)
        await tb.idle(k)
        await tb.abort()
        await tb.wait_idle(600)
        await tb.idle(2)
        if k % 3 == 0:
            await tb.clear_flags()
        if k % 5 == 0:
            await tb.drain()
    # abort of a read paused on a full RX FIFO
    await tb.wr(0x14, 12)
    for j in range(0, 4):
        await tb.go(0x03, 0, 0, 0, 0)
        await tb.wait_stall(2000)
        await tb.idle(j + 1)
        await tb.abort()
        await tb.wait_idle(600)
        await tb.clear_flags()
    await tb.scan_all()


@cocotb.test()
async def test_12_deselect_and_capture(dut):
    tb = await new_tb(dut, 12)
    await tb.wr(0x2C, 7)
    await tb.wr(0x14, 0)
    # start requests at varying gaps after cs_n rises (D = 12)
    await tb.cfg(1, 0, 0, 1, (1, 1, 5))
    for g in range(0, 16):
        await tb.go(0x06, 0, 0, 0, 0)
        await tb.wait_idle(600)
        await tb.idle(g)
        await tb.go(0x04, 0, 0, 0, 0)
        await tb.wait_idle(600)
        await tb.idle(14)
        await tb.clear_flags()
    # configuration writes around the cs_n falling edge
    for which in range(4):
        for j in range(0, 14):
            await tb.wr(0x04, 1)
            await tb.wr(0x08, 0x050101)
            await tb.wr(0x00, 1)
            await tb.wr(0x14, 0)
            await tb.go(0x06, 0, 0, 0, 0)
            await tb.wait_idle(600)
            await tb.wr(0x14, 2)
            await tb.go(0x0B, 0, 1, 0, 0)
            await tb.idle(j)
            if which == 0:
                await tb.wr(0x04, 3)
            elif which == 1:
                await tb.wr(0x08, 0x010003)
            elif which == 2:
                await tb.wr(0x00, 7)
            else:
                await tb.wr(0x00, 3)
            await tb.run(1500, p_rx=0.2)
            await tb.drain()
            await tb.idle(3)
            await tb.clear_flags()
    await tb.scan_all()


@cocotb.test()
async def test_13_async_reset(dut):
    tb = await new_tb(dut, 13)
    rng = tb.rng
    for k in (3, 9, 20, 37, 60, 95):
        await tb.cfg(1, 1, rng.getrandbits(1), 1, (1, 1, 6))
        await tb.wr(0x10, 0xFFFFFFFF)
        await tb.wr(0x14, 4)
        await tb.wr(0x2C, 7)
        await tb.pollcfg(3, 1, 9, 77)
        for i in range(3):
            await tb.wr(0x18, 0xFF)
        await tb.rd(0x1C)
        await tb.go(0xFF, 1, 0, 1, 0)
        await tb.idle(k)
        await tb.async_reset()
        await tb.scan_all()
        await tb.idle(3)
    # after a reset inside the deselect time, the next frame starts right after the request
    await tb.cfg(1, 0, 0, 2, (0, 0, 15))
    await tb.wr(0x14, 0)
    await tb.wr(0x2C, 1)
    await tb.go(0x06, 0, 0, 0, 0)
    await tb.wait_idle(600)
    await tb.idle(5)
    await tb.async_reset()
    await tb.cfg(1, 0, 0, 2, (0, 0, 15))
    await tb.wr(0x14, 1)
    await tb.go(0x05, 0, 0, 0, 0)
    await tb.run(800, p_rx=0.1)
    await tb.idle(4)
    await tb.scan_all()


@cocotb.test()
async def test_14_big_divider(dut):
    tb = await new_tb(dut, 14)
    await tb.cfg(1, 1, 0, 255, (0, 0, 0))
    await tb.wr(0x14, 0)
    await tb.wr(0x2C, 7)
    await tb.go(0x06, 0, 0, 0, 0)
    await tb.run(6000)
    await tb.go(0x04, 0, 0, 0, 0)
    await tb.idle(300)
    await tb.abort()
    await tb.wait_idle(700)
    await tb.idle(5)
    await tb.scan_all()


@cocotb.test()
async def test_15_long_transfers(dut):
    tb = await new_tb(dut, 15)
    await tb.cfg(1, 0, 0, 0, (0, 0, 0))
    await tb.wr(0x2C, 1)
    await tb.wr(0x10, 0x00ABCDEF)
    await tb.wr(0x14, 300)
    await tb.go(0x03, 1, 0, 0, 0)
    await tb.run(9000, p_rx=0.45)
    await tb.drain()
    await tb.clear_flags()
    await tb.cfg(1, 1, 1, 0, (0, 0, 0))
    await tb.wr(0x14, 270)
    await tb.go(0x02, 2, 0, 1, 0)
    await tb.run(9000, p_tx=0.45)
    await tb.idle(4)
    await tb.scan_all()


async def random_run(dut, seed, ncmd, budget):
    tb = await new_tb(dut, seed)
    rng = tb.rng
    for _ in range(ncmd):
        await tb.finish()
        div = rng.choice([0, 0, 0, 1, 1, 2, 3, 5])
        if rng.random() < 0.15:
            cst = (rng.randrange(16), rng.randrange(16), rng.randrange(16))
        else:
            cst = (rng.randrange(4), rng.randrange(4), rng.randrange(4))
        en = 0 if rng.random() < 0.05 else 1
        await tb.cfg(en, rng.getrandbits(1), rng.getrandbits(1), div, cst)
        await tb.wr(0x10, rng.getrandbits(32))
        await tb.wr(0x14, rng.choice([0, 1, 1, 2, 3, 5, 9, 12, 20]))
        await tb.pollcfg(rng.randrange(8), rng.getrandbits(1), rng.choice([0, 1, 2, 3, 5]),
                         rng.choice([0, 1, 3, 10, 40, 100]))
        await tb.wr(0x2C, rng.getrandbits(3))
        for _j in range(rng.choice([0, 0, 1, 3, 8, 9])):
            await tb.wr(0x18, rng.getrandbits(8))
        poll = 1 if rng.random() < 0.3 else 0
        dirw = rng.getrandbits(1)
        amode = rng.choice([0, 0, 0, 1, 1, 2, 2, 3])
        dummy = rng.choice([0, 0, 0, 1, 2, 8, 15])
        r = rng.random()
        if r < 0.15:
            tb.miso_fn = lambda t: 0
        elif r < 0.3:
            tb.miso_fn = lambda t: 1
        else:
            tb.miso_fn = None
        await tb.go(rng.getrandbits(8), amode, dummy, dirw, poll)
        p_abort = rng.choice([0, 0, 0.004, 0.02])
        start = tb.m.now
        while tb.m.busy and tb.m.now - start < budget:
            await tb.rand_action(dirw, poll, p_abort)
        await tb.finish()
        for _j in range(rng.randrange(0, 6)):
            await tb.rand_action(dirw, poll, 0.02)
        if rng.random() < 0.5:
            await tb.clear_flags()
        if rng.random() < 0.3:
            await tb.drain()
    tb.miso_fn = None
    await tb.finish()
    await tb.idle(5)
    await tb.scan_all()


@cocotb.test()
async def test_20_random_a(dut):
    await random_run(dut, 101, 14, 1200)


@cocotb.test()
async def test_21_random_b(dut):
    await random_run(dut, 202, 14, 1200)


@cocotb.test()
async def test_22_random_c(dut):
    await random_run(dut, 303, 14, 1200)


@cocotb.test()
async def test_23_random_d(dut):
    await random_run(dut, 404, 14, 1200)


@cocotb.test()
async def test_24_random_e(dut):
    await random_run(dut, 505, 14, 1200)


@cocotb.test()
async def test_25_random_f(dut):
    await random_run(dut, 606, 14, 1200)
