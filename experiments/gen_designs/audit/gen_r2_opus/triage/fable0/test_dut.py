import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

CLK_NS = 10

CTRL = 0x00
CLKDIV = 0x04
CSTIME = 0x08
CMD = 0x0C
ADDR = 0x10
LEN = 0x14
TXDATA = 0x18
RXDATA = 0x1C
STATUS = 0x20
POLLCFG = 0x24
POLLSTAT = 0x28
INTEN = 0x2C
INTSTAT = 0x30
ERRSRC = 0x34
IDREG = 0x38

P_IDLE = 0
P_WAIT = 1
P_SETUP = 2
P_CELL = 3
P_PAUSE = 4
P_HOLD = 5

IDLE_ADDRS = [STATUS] * 8 + [RXDATA] * 2 + [POLLSTAT] * 2 + [INTSTAT] * 3 + [ERRSRC] * 3 + [
    CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, TXDATA, POLLCFG, INTEN, IDREG, None]


class Model:
    """Cycle-accurate reference model written from the specification."""

    def reset(self):
        self.t = 0
        self.en = 0
        self.mode = 0
        self.late = 0
        self.div = 4
        self.css = 1
        self.csh = 1
        self.csd = 3
        self.opcode = 0
        self.amode = 0
        self.dummy = 0
        self.dirn = 0
        self.poll = 0
        self.addr = 0
        self.length = 0
        self.pbit = 0
        self.ppol = 0
        self.maxpoll = 0
        self.interval = 0x100
        self.last = 0
        self.count = 0
        self.inten = 0
        self.done = 0
        self.timeout = 0
        self.errsrc = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.busy = 0
        self.stall = 0
        self.stall_x = 0
        self.dcount = 0
        self.sck = 0
        self.cs = 1
        self.mosi = 0
        self.s1 = 0
        self.s2 = 0
        self.phase = P_IDLE
        self.fall_edge = 0
        self.desel_until = 0
        self.quiet_until = 0
        self.next_tick = 0
        self.hp = 0
        self.half = 0
        self.aborted = 0
        self.fT = 1
        self.fcsh = 0
        self.fcsd = 0
        self.fmode = 0
        self.flate = 0
        self.c_poll = 0
        self.c_dir = 0
        self.c_len = 0
        self.c_bit = 0
        self.c_pol = 0
        self.c_max = 0
        self.c_int = 0
        self.hdr = []
        self.hidx = 0
        self.remaining = 0
        self.dbits = [0] * 8
        self.bitidx = 0
        self.in_data = False
        self.shreg = 0
        self.ev_err = 0
        self.ev_done = 0
        self.ev_timeout = 0
        self.ev_txpop = False
        self.ev_rxpush = None
        self.x_rxpop = False
        self.x_rxflush = False

    # ---------------- read side
    def intstat(self):
        return self.done | (2 if self.errsrc else 0) | (self.timeout << 2)

    def status(self):
        nt = len(self.tx)
        nr = len(self.rx)
        v = self.busy | (self.stall << 1)
        if nt == 8:
            v |= 4
        if nt == 0:
            v |= 8
        if nr == 8:
            v |= 0x10
        if nr == 0:
            v |= 0x20
        v |= (nt << 8) | (nr << 12) | (self.dcount << 16)
        return v

    def read(self, paddr):
        idx = (paddr >> 2) & 0x3FF
        if idx == 0:
            return self.en | (self.mode << 1) | (self.late << 2)
        if idx == 1:
            return self.div
        if idx == 2:
            return self.css | (self.csh << 8) | (self.csd << 16)
        if idx == 3:
            return (self.opcode | (self.amode << 8) | (self.dummy << 12)
                    | (self.dirn << 16) | (self.poll << 17))
        if idx == 4:
            return self.addr
        if idx == 5:
            return self.length
        if idx == 7:
            return self.rx[0] if len(self.rx) > 0 else 0
        if idx == 8:
            return self.status()
        if idx == 9:
            return self.pbit | (self.ppol << 3) | (self.maxpoll << 8) | (self.interval << 16)
        if idx == 10:
            return self.last | (self.count << 8)
        if idx == 11:
            return self.inten
        if idx == 12:
            return self.intstat()
        if idx == 13:
            return self.errsrc
        if idx == 14:
            return 0x53460102
        return 0

    # ---------------- predicates about the upcoming edge
    def tick_next(self):
        return self.phase in (P_SETUP, P_CELL, P_PAUSE, P_HOLD) and self.next_tick == self.t

    def rise_next(self):
        return self.phase == P_HOLD and self.hp == 1 and self.next_tick == self.t

    def fall_next(self):
        return self.phase == P_WAIT and self.t >= self.fall_edge

    def byte_end_next(self):
        return (self.phase == P_CELL and self.half == 1 and self.in_data
                and self.bitidx == 7 and self.next_tick == self.t)

    def decision_next(self):
        if self.phase == P_PAUSE:
            return self.next_tick == self.t
        if self.phase == P_CELL and self.half == 1 and self.remaining > 0 and self.next_tick == self.t:
            if self.in_data:
                return self.bitidx == 7
            return self.hidx == len(self.hdr) - 1
        return False

    # ---------------- engine pieces
    def start_cmd(self, pw):
        op = pw & 0xFF
        am = (pw >> 8) & 3
        du = (pw >> 12) & 0xF
        hdr = [(op >> (7 - i)) & 1 for i in range(8)]
        if am == 1:
            hdr = hdr + [(self.addr >> (23 - i)) & 1 for i in range(24)]
        elif am == 2:
            hdr = hdr + [(self.addr >> (31 - i)) & 1 for i in range(32)]
        hdr = hdr + [0] * du
        self.hdr = hdr
        self.c_dir = (pw >> 16) & 1
        self.c_poll = (pw >> 17) & 1
        self.c_len = self.length
        self.c_bit = self.pbit
        self.c_pol = self.ppol
        self.c_max = self.maxpoll
        self.c_int = self.interval
        self.busy = 1
        self.dcount = 0
        self.count = 0
        self.aborted = 0
        self.phase = P_WAIT
        self.fall_edge = max(self.t + 1, self.desel_until)

    def begin_frame(self):
        self.cs = 0
        self.fT = self.div + 1
        self.fcsh = self.csh
        self.fcsd = self.csd
        self.fmode = self.mode
        self.flate = self.late
        self.hp = self.css + 1
        self.phase = P_SETUP
        self.next_tick = self.t + self.fT
        self.hidx = 0
        self.in_data = False
        self.remaining = 1 if self.c_poll else self.c_len

    def start_cell(self, bit):
        self.phase = P_CELL
        self.half = 0
        self.sck = 0
        self.mosi = bit

    def rx_after(self, push):
        if self.x_rxflush:
            return 0
        n = len(self.rx)
        v = n
        if push and n < 8:
            v += 1
        if self.x_rxpop and n > 0:
            v -= 1
        return v

    def decide(self, pushed):
        ok = False
        bits = [0] * 8
        if self.c_poll:
            ok = True
        elif self.c_dir == 1:
            if len(self.tx) > 0:
                ok = True
                b = self.tx[0]
                self.ev_txpop = True
                bits = [(b >> (7 - i)) & 1 for i in range(8)]
        else:
            if self.rx_after(pushed) < 8:
                ok = True
        if ok:
            self.remaining -= 1
            self.stall = 0
            self.in_data = True
            self.bitidx = 0
            self.dbits = bits
            self.start_cell(bits[0])
        else:
            self.phase = P_PAUSE
            self.stall = 1
            self.sck = self.fmode

    def after_cells(self, pushed):
        if self.remaining > 0:
            self.decide(pushed)
        else:
            self.phase = P_HOLD
            self.hp = self.fcsh + 1
            self.sck = self.fmode

    def tick(self, sv, mode0):
        t = self.t
        self.next_tick = t + self.fT
        ph = self.phase
        if ph == P_SETUP:
            self.hp -= 1
            if self.hp == 0:
                self.start_cell(self.hdr[0])
        elif ph == P_CELL:
            if self.half == 0:
                self.sck = 1
                if self.flate == 0:
                    self.shreg = ((self.shreg << 1) | sv) & 0xFF
                self.half = 1
            else:
                if self.flate == 1:
                    self.shreg = ((self.shreg << 1) | sv) & 0xFF
                if self.in_data:
                    self.bitidx += 1
                    if self.bitidx < 8:
                        self.start_cell(self.dbits[self.bitidx])
                    else:
                        self.in_data = False
                        pushed = False
                        self.dcount = (self.dcount + 1) & 0xFFFF
                        if self.c_poll:
                            self.last = self.shreg
                            self.count = (self.count + 1) & 0xFF
                        elif self.c_dir == 0:
                            self.ev_rxpush = self.shreg
                            pushed = True
                        self.after_cells(pushed)
                else:
                    self.hidx += 1
                    if self.hidx < len(self.hdr):
                        self.start_cell(self.hdr[self.hidx])
                    else:
                        self.after_cells(False)
        elif ph == P_PAUSE:
            self.decide(False)
        elif ph == P_HOLD:
            self.hp -= 1
            if self.hp == 0:
                self.cs = 1
                self.mosi = 0
                self.sck = mode0
                self.stall_x = 0
                dsel = (self.fcsd + 1) * self.fT
                self.desel_until = t + dsel
                if self.aborted:
                    self.busy = 0
                    self.phase = P_IDLE
                    self.ev_err |= 16
                elif not self.c_poll:
                    self.busy = 0
                    self.phase = P_IDLE
                    self.ev_done = 1
                else:
                    if ((self.last >> self.c_bit) & 1) == self.c_pol:
                        self.busy = 0
                        self.phase = P_IDLE
                        self.ev_done = 1
                    elif self.c_max != 0 and self.count == self.c_max:
                        self.busy = 0
                        self.phase = P_IDLE
                        self.ev_timeout = 1
                    else:
                        self.phase = P_WAIT
                        self.fall_edge = t + max(dsel, self.c_int)
                        self.quiet_until = self.fall_edge

    # ---------------- one rising edge
    def step(self, psel, pen, pwrite, paddr, pwdata, miso):
        t = self.t
        wr = bool(psel and pen and pwrite)
        rd = bool(psel and pen and not pwrite)
        idx = (paddr >> 2) & 0x3FF
        pw = pwdata & 0xFFFFFFFF
        mode0 = self.mode
        sv = self.s2
        new_irq = 1 if (self.intstat() & self.inten) else 0
        ctrl_wr = wr and idx == 0
        abort = ctrl_wr and ((pw >> 10) & 1) == 1
        tx_flush = ctrl_wr and ((pw >> 8) & 5) != 0
        rx_flush = ctrl_wr and ((pw >> 9) & 3) != 0
        tx_push = wr and idx == 6
        rx_pop = rd and idx == 7
        go = wr and idx == 3 and ((pw >> 31) & 1) == 1
        self.ev_err = 0
        self.ev_done = 0
        self.ev_timeout = 0
        self.ev_txpop = False
        self.ev_rxpush = None
        self.x_rxpop = rx_pop
        self.x_rxflush = rx_flush

        if self.cs == 1:
            self.sck = mode0
        ph = self.phase
        if ph == P_IDLE:
            if go:
                if self.en == 0 or ((pw >> 8) & 3) == 3:
                    self.ev_err |= 8
                else:
                    self.start_cmd(pw)
        else:
            if go:
                self.ev_err |= 4
            if abort and ph == P_WAIT:
                self.phase = P_IDLE
                self.busy = 0
                self.ev_err |= 16
            elif abort and ph != P_HOLD:
                if ph == P_PAUSE:
                    self.stall_x = 1
                self.phase = P_HOLD
                self.hp = self.fcsh + 1
                self.next_tick = t + self.fT
                self.aborted = 1
                self.stall = 0
                self.sck = self.fmode
            else:
                if abort:
                    self.aborted = 1
                if ph == P_WAIT:
                    if t >= self.fall_edge:
                        self.begin_frame()
                elif t == self.next_tick:
                    self.tick(sv, mode0)

        # APB register writes
        if wr:
            if idx == 0:
                self.en = pw & 1
                self.mode = (pw >> 1) & 1
                self.late = (pw >> 2) & 1
            elif idx == 1:
                self.div = pw & 0xFF
            elif idx == 2:
                self.css = pw & 0xF
                self.csh = (pw >> 8) & 0xF
                self.csd = (pw >> 16) & 0xF
            elif idx == 3:
                self.opcode = pw & 0xFF
                self.amode = (pw >> 8) & 3
                self.dummy = (pw >> 12) & 0xF
                self.dirn = (pw >> 16) & 1
                self.poll = (pw >> 17) & 1
            elif idx == 4:
                self.addr = pw
            elif idx == 5:
                self.length = pw & 0xFFFF
            elif idx == 9:
                self.pbit = pw & 7
                self.ppol = (pw >> 3) & 1
                self.maxpoll = (pw >> 8) & 0xFF
                self.interval = (pw >> 16) & 0xFFFF
            elif idx == 11:
                self.inten = pw & 7
            elif idx == 12:
                if pw & 1:
                    self.done = 0
                if pw & 4:
                    self.timeout = 0
            elif idx == 13:
                self.errsrc = self.errsrc & ~(pw & 0x1F) & 0x1F

        # TX FIFO
        n = len(self.tx)
        if tx_push and n == 8:
            self.ev_err |= 1
        do_push = tx_push and n < 8
        if self.ev_txpop and n > 0:
            self.tx.pop(0)
        if do_push:
            self.tx.append(pw & 0xFF)
        if tx_flush:
            self.tx = []
        # RX FIFO
        n = len(self.rx)
        if rx_pop and n == 0:
            self.ev_err |= 2
        do_pop = rx_pop and n > 0
        do_push = (self.ev_rxpush is not None) and n < 8
        if do_pop:
            self.rx.pop(0)
        if do_push:
            self.rx.append(self.ev_rxpush)
        if rx_flush:
            self.rx = []

        self.errsrc |= self.ev_err
        self.done |= self.ev_done
        self.timeout |= self.ev_timeout
        self.irq = new_irq
        self.s2 = self.s1
        self.s1 = miso
        self.t = t + 1


class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.rstn = 0
        self.miso_fixed = None
        self.noise = True
        self.drv = {}
        self.ncyc = 0

    def put(self, name, sig, val):
        if self.drv.get(name) != val:
            sig.value = val
            self.drv[name] = val

    def set_reset(self, v):
        self.dut.PRESETn.value = v
        self.rstn = v
        if v == 0:
            self.m.reset()

    def check(self, paddr):
        dut = self.dut
        m = self.m
        got = (int(dut.cs_n_o.value), int(dut.sck_o.value), int(dut.mosi_o.value),
               int(dut.IRQ.value), int(dut.PREADY.value))
        exp = (m.cs, m.sck, m.mosi, m.irq, 1)
        assert got == exp, f"cycle {self.ncyc}: cs/sck/mosi/irq/pready got {got} expected {exp}"
        prd = int(dut.PRDATA.value)
        e = m.read(paddr)
        if m.stall_x and ((paddr >> 2) & 0x3FF) == 8:
            prd = prd & ~2
            e = e & ~2
        assert prd == e, f"cycle {self.ncyc}: PRDATA[{paddr:#x}] got {prd:#x} expected {e:#x}"

    async def cycle(self, psel, pen, pwrite, paddr, pwdata):
        dut = self.dut
        if self.miso_fixed is None:
            miso = self.rng.getrandbits(1)
        else:
            miso = self.miso_fixed
        self.put("psel", dut.PSEL, psel)
        self.put("pen", dut.PENABLE, pen)
        self.put("pwrite", dut.PWRITE, pwrite)
        self.put("paddr", dut.PADDR, paddr)
        self.put("pwdata", dut.PWDATA, pwdata)
        self.put("miso", dut.miso_i, miso)
        await Timer(1, "ns")
        self.check(paddr)
        if self.rstn:
            self.m.step(psel, pen, pwrite, paddr, pwdata, miso)
        else:
            self.m.reset()
        self.ncyc += 1
        await FallingEdge(dut.PCLK)

    def alias(self, addr):
        if self.rng.random() < 0.5:
            return addr | (self.rng.getrandbits(20) << 12) | self.rng.getrandbits(2)
        return addr

    async def idle(self, n=1):
        for i in range(n):
            a = self.rng.choice(IDLE_ADDRS)
            if a is None:
                a = self.rng.randrange(0x3C, 0x1000)
            a = self.alias(a)
            r = self.rng.random()
            if self.noise and r < 0.24:
                if r < 0.08:
                    ps, pe = 1, 0
                elif r < 0.16:
                    ps, pe = 0, 1
                else:
                    ps, pe = 0, 0
                await self.cycle(ps, pe, self.rng.getrandbits(1), a, self.rng.getrandbits(32))
            else:
                await self.cycle(0, 0, 0, a, 0)

    async def until(self, cond, limit=3000):
        n = 0
        while (not cond(self.m)) and n < limit:
            await self.idle(1)
            n += 1

    async def write(self, addr, data, direct=False):
        if (addr & 0xFFC) == CMD and ((data >> 31) & 1) == 1:
            # keep clear of the corner "abort during a poll interval, then restart at once"
            await self.until(lambda m: m.busy == 1 or m.t > m.quiet_until, 70000)
        a = self.alias(addr)
        if not direct:
            await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)

    async def read(self, addr, direct=False):
        a = self.alias(addr)
        if not direct:
            await self.cycle(1, 0, 0, a, 0)
        await self.cycle(1, 1, 0, a, 0)

    async def peek(self, addrs):
        for a in addrs:
            await self.cycle(0, 0, 0, a, 0)


async def make(dut, seed):
    tb = TB()
    tb.setup(dut, seed)
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await FallingEdge(dut.PCLK)
    await tb.cycle(0, 0, 0, STATUS, 0)
    await tb.cycle(0, 0, 0, CSTIME, 0)
    tb.set_reset(1)
    return tb


def cmdv(op, amode=0, dummy=0, dirn=0, poll=0, go=1):
    return (op & 0xFF) | (amode << 8) | (dummy << 12) | (dirn << 16) | (poll << 17) | (go << 31)


def cst(css, csh, csd):
    return css | (csh << 8) | (csd << 16)


def pcfg(bit, pol, maxpoll, interval):
    return bit | (pol << 3) | (maxpoll << 8) | (interval << 16)


def ctrl_now(m):
    return m.en | (m.mode << 1) | (m.late << 2)


async def finish(tb, limit=3000, extra=10):
    await tb.until(lambda m: m.busy == 0, limit)
    await tb.idle(extra)


async def drain(tb, n):
    for i in range(n):
        await tb.read(RXDATA, tb.rng.random() < 0.3)


async def sweep(tb):
    await tb.peek(list(range(0, 0x40, 4)))


async def busy_activity(tb, p_pop, p_push, limit=3000):
    n = 0
    while tb.m.busy and n < limit:
        r = tb.rng.random()
        d = tb.rng.random() < 0.5
        if r < p_pop:
            await tb.read(RXDATA, d)
        elif r < p_pop + p_push:
            await tb.write(TXDATA, tb.rng.getrandbits(8), d)
        else:
            await tb.idle(1)
        n += 1


async def end_cmd(tb):
    if tb.m.busy:
        await tb.write(CTRL, ctrl_now(tb.m) | 0x400)
    await finish(tb, 1500, 6)


@cocotb.test()
async def test_reset_values(dut):
    tb = await make(dut, 11)
    tb.noise = False
    await tb.peek(list(range(0, 0x48, 4)))
    await tb.peek([0x1038, 0xFFFFF038, 0x39, 0x3A, 0x3B, 0x3C, 0x40, 0xFFC, 0x7FC,
                   0x05, 0x06, 0x07, 0x0B, 0x21, 0x26, 0x80000004, 0x00010008])
    for b in (0x40, 0x80, 0x100, 0x200, 0x400, 0x800):
        for off in (0x04, 0x08, 0x20, 0x24, 0x38):
            await tb.peek([b | off])
    for a in range(0, 0x40, 4):
        await tb.read(a)
    tb.noise = True
    await tb.idle(30)
    await sweep(tb)


@cocotb.test()
async def test_reg_rw(dut):
    tb = await make(dut, 12)
    offs = list(range(0, 0x40, 4)) + [0x40, 0x7C, 0x100, 0x804, 0xFFC]
    pats = [0xFFFFFFFF, 0x55555555, 0xAAAAAAAA, tb.rng.getrandbits(32), tb.rng.getrandbits(32),
            tb.rng.getrandbits(32), 0x00000000, 0xFFFFFFFF, 0x00000000]
    for p in pats:
        for o in offs:
            v = p
            if o == CMD and p not in (0xFFFFFFFF, 0xAAAAAAAA):
                v = p & 0x7FFFFFFF
            await tb.write(o, v)
            await tb.peek([o])
        await sweep(tb)
        for b in (0x40, 0x100, 0x400, 0x800):
            await tb.peek([b | CLKDIV, b | ADDR, b | POLLCFG])
    for o in (CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, POLLCFG, INTEN):
        for b in range(32):
            if o == CMD and b == 31:
                continue
            await tb.write(o, 1 << b)
            await tb.peek([o])
        await tb.write(o, 0)
    await sweep(tb)
    await tb.idle(10)


@cocotb.test()
async def test_basic(dut):
    tb = await make(dut, 13)
    await tb.write(CTRL, 1)
    await tb.write(LEN, 3)
    await tb.write(CMD, cmdv(0x9F))
    await finish(tb)
    await drain(tb, 5)
    await tb.write(ERRSRC, 2)
    await tb.write(INTSTAT, 1)
    for b in (0xA5, 0x3C, 0x81):
        await tb.write(TXDATA, b)
    await tb.write(ADDR, 0x12345678)
    await tb.write(CMD, cmdv(0x02, amode=1, dirn=1))
    await finish(tb)
    await tb.write(ADDR, 0xDEADBEEF)
    await tb.write(LEN, 2)
    await tb.write(CMD, cmdv(0x0C, amode=2, dummy=3))
    await finish(tb)
    await drain(tb, 2)
    await sweep(tb)


@cocotb.test()
async def test_modes(dut):
    tb = await make(dut, 14)
    rng = tb.rng
    await tb.write(INTEN, 1)
    for div in (0, 1, 2, 3):
        for mode in (0, 1):
            for late in (0, 1):
                for rep in range(2):
                    await tb.write(CTRL, 1 | (mode << 1) | (late << 2))
                    await tb.write(CLKDIV, div)
                    await tb.write(CSTIME, cst(rng.randrange(3), rng.randrange(3), rng.randrange(3)))
                    await tb.write(ADDR, rng.getrandbits(32))
                    n = rng.randrange(0, 5)
                    await tb.write(LEN, n)
                    dirn = rng.getrandbits(1)
                    if dirn:
                        for i in range(n):
                            await tb.write(TXDATA, rng.getrandbits(8))
                    await tb.write(CMD, cmdv(rng.getrandbits(8), rng.randrange(3),
                                             rng.choice([0, 0, 1, 2, 7]), dirn), rng.random() < 0.5)
                    await busy_activity(tb, 0.05, 0.02, 1500)
                    await end_cmd(tb)
                    await drain(tb, rng.randrange(0, 5))
                    await tb.write(INTSTAT, 1)
                    if tb.m.errsrc:
                        await tb.write(ERRSRC, 0x1F)
    await sweep(tb)


@cocotb.test()
async def test_write_stall(dut):
    tb = await make(dut, 15)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 2)
    await tb.write(CSTIME, cst(0, 1, 0))
    await tb.write(ADDR, 0x55ABCDEF)
    await tb.write(LEN, 6)
    await tb.write(CMD, cmdv(0x02, amode=1, dirn=1))
    await tb.until(lambda m: m.phase == P_PAUSE, 400)
    await tb.idle(7)
    # push exactly at a tick: does not count for that tick
    await tb.until(lambda m: m.phase == P_PAUSE and m.next_tick == m.t, 20)
    await tb.write(TXDATA, 0xC3, True)
    await tb.idle(8)
    await tb.until(lambda m: m.phase == P_PAUSE, 400)
    await tb.until(lambda m: m.phase == P_PAUSE and m.next_tick == m.t + 1, 20)
    await tb.write(TXDATA, 0x5A, True)
    await tb.until(lambda m: m.phase == P_CELL, 20)
    for b in (0xFF, 0x00, 0x96):
        await tb.write(TXDATA, b)
    # TXCLR at the decision edge: the byte taken is still sent
    await tb.until(lambda m: m.decision_next() and len(m.tx) > 0, 400)
    await tb.write(CTRL, 0x101, True)
    await tb.until(lambda m: m.phase == P_PAUSE, 400)
    await tb.idle(5)
    for i in range(10):
        await tb.write(TXDATA, 0x10 + i * 7)
    await tb.peek([ERRSRC, STATUS])
    # push while full at the decision edge: overflow even though a byte is taken
    await tb.until(lambda m: m.decision_next() and len(m.tx) == 8, 400)
    await tb.write(TXDATA, 0xEE, True)
    await finish(tb, 1500)
    await tb.write(ERRSRC, 1)
    await tb.write(CTRL, 0x103)
    await tb.idle(4)
    # mode 3, simultaneous push and pop
    await tb.write(LEN, 9)
    await tb.write(TXDATA, 0x81)
    await tb.write(TXDATA, 0x7E)
    await tb.write(CMD, cmdv(0xAD, dirn=1))
    for i in range(4):
        await tb.until(lambda m: m.decision_next() and 0 < len(m.tx) < 8, 300)
        await tb.write(TXDATA, tb.rng.getrandbits(8), True)
    await busy_activity(tb, 0.0, 0.08, 2500)
    await end_cmd(tb)
    await sweep(tb)


@cocotb.test()
async def test_read_backpressure(dut):
    tb = await make(dut, 16)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, cst(0, 0, 0))
    await tb.write(ADDR, 0x00C0FFEE)
    await tb.write(LEN, 40)
    await tb.write(CMD, cmdv(0x03, amode=1))
    await tb.until(lambda m: m.phase == P_PAUSE, 800)
    await tb.idle(9)
    await tb.until(lambda m: m.phase == P_PAUSE and m.next_tick != m.t, 20)
    await tb.read(RXDATA, True)
    await tb.idle(2)
    await tb.until(lambda m: m.phase == P_PAUSE, 400)
    await tb.idle(3)
    await tb.until(lambda m: m.phase == P_PAUSE and m.next_tick == m.t, 20)
    await tb.read(RXDATA, True)
    await tb.idle(2)
    await tb.until(lambda m: m.phase == P_PAUSE, 400)
    await tb.read(RXDATA)
    await tb.until(lambda m: m.phase == P_CELL and m.decision_next() and len(m.rx) == 7, 400)
    await tb.read(RXDATA, True)
    await tb.idle(2)
    await tb.until(lambda m: m.phase == P_PAUSE, 400)
    await tb.until(lambda m: m.phase == P_PAUSE and m.next_tick == m.t, 20)
    await tb.write(CTRL, 0x201, True)
    await tb.until(lambda m: m.byte_end_next() and len(m.rx) == 0, 400)
    await tb.read(RXDATA, True)
    await tb.peek([ERRSRC, STATUS, RXDATA])
    await tb.until(lambda m: m.byte_end_next(), 400)
    await tb.write(CTRL, 0x201, True)
    await tb.peek([STATUS, RXDATA])
    await busy_activity(tb, 0.3, 0.0, 3000)
    await end_cmd(tb)
    await drain(tb, 10)
    await tb.write(ERRSRC, 0x1F)
    # late sampling variant with full FIFO stalls
    await tb.write(CTRL, 7)
    await tb.write(CLKDIV, 0)
    await tb.write(LEN, 20)
    await tb.write(CMD, cmdv(0x0B, dummy=8))
    await tb.until(lambda m: m.phase == P_PAUSE, 800)
    await tb.idle(5)
    await busy_activity(tb, 0.2, 0.0, 3000)
    await end_cmd(tb)
    await drain(tb, 9)
    await sweep(tb)


@cocotb.test()
async def test_poll(dut):
    tb = await make(dut, 17)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, cst(0, 0, 1))
    tb.miso_fixed = 0
    await tb.write(POLLCFG, pcfg(0, 1, 3, 10))
    await tb.write(INTEN, 4)
    await tb.write(LEN, 5)
    await tb.write(TXDATA, 0xAA)
    await tb.write(TXDATA, 0x55)
    await tb.write(CMD, cmdv(0x05, dirn=1, poll=1))
    await finish(tb)
    await tb.peek([POLLSTAT, INTSTAT, STATUS, RXDATA])
    await tb.write(INTSTAT, 1)
    await tb.write(INTSTAT, 4)
    # immediate match
    await tb.write(POLLCFG, pcfg(3, 0, 3, 10))
    await tb.write(CMD, cmdv(0x05, poll=1))
    await finish(tb)
    await tb.write(INTSTAT, 1)
    # wait for a bit to clear, unlimited polls, reconfigure between frames
    tb.miso_fixed = 1
    await tb.write(POLLCFG, pcfg(0, 0, 0, 25))
    await tb.write(ADDR, 0x00A5F00F)
    await tb.write(CMD, cmdv(0x70, amode=1, dummy=2, poll=1))
    await tb.write(POLLCFG, pcfg(0, 1, 1, 0))
    await tb.until(lambda m: m.count == 1, 800)
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, cst(2, 1, 0))
    await tb.until(lambda m: m.count == 2, 800)
    await tb.write(CTRL, 3)
    await tb.until(lambda m: m.count == 3, 800)
    await tb.write(CTRL, 5)
    await tb.until(lambda m: m.count == 5, 800)
    tb.miso_fixed = 0
    await finish(tb, 800)
    await tb.peek([POLLSTAT, INTSTAT, STATUS])
    await tb.write(INTSTAT, 5)
    # interval shorter than the deselect time
    tb.miso_fixed = 1
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 2)
    await tb.write(CSTIME, cst(0, 0, 5))
    await tb.write(POLLCFG, pcfg(7, 0, 2, 4))
    await tb.write(CMD, cmdv(0x05, poll=1))
    await finish(tb, 1500)
    await tb.write(INTSTAT, 5)
    # last is kept by a non-polling command, count is cleared
    await tb.write(LEN, 1)
    await tb.write(CMD, cmdv(0x9F))
    await finish(tb, 1500)
    await tb.peek([POLLSTAT, STATUS])
    await drain(tb, 1)
    await tb.write(INTSTAT, 5)
    # random status bytes, each bit and polarity
    tb.miso_fixed = None
    await tb.write(CLKDIV, 0)
    await tb.write(INTEN, 5)
    for i in range(16):
        await tb.write(CSTIME, cst(tb.rng.randrange(2), tb.rng.randrange(2), tb.rng.randrange(3)))
        await tb.write(POLLCFG, pcfg(i % 8, (i >> 3) & 1, tb.rng.randrange(1, 5), tb.rng.randrange(0, 30)))
        await tb.write(CMD, cmdv(0x05, poll=1), tb.rng.random() < 0.5)
        await finish(tb, 1500, 4)
        await tb.peek([POLLSTAT, INTSTAT])
        await tb.write(INTSTAT, 5)
    await sweep(tb)


@cocotb.test()
async def test_poll_count_wrap(dut):
    tb = await make(dut, 18)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, cst(0, 0, 0))
    tb.miso_fixed = 1
    await tb.write(POLLCFG, pcfg(7, 0, 0, 0))
    await tb.write(CMD, cmdv(0x05, poll=1))
    await tb.until(lambda m: m.dcount >= 258, 12000)
    tb.miso_fixed = 0
    await finish(tb, 500)
    await tb.peek([POLLSTAT, STATUS, INTSTAT])


@cocotb.test()
async def test_abort_sweep(dut):
    tb = await make(dut, 21)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, cst(1, 2, 2))
    await tb.write(INTEN, 7)
    await tb.write(LEN, 1)
    for k in range(0, 84):
        await tb.write(CMD, cmdv(0x0B), k % 2 == 0)
        await tb.idle(k)
        await tb.write(CTRL, 0x401, True)
        await finish(tb, 300, 2)
        if k % 3 == 0:
            await tb.write(ERRSRC, 0x1F)
            await tb.write(INTSTAT, 5)
    # write command that stalls, mode 3
    await tb.write(CTRL, 3)
    await tb.write(LEN, 3)
    for k in range(0, 96, 3):
        await tb.write(TXDATA, 0xB7)
        await tb.write(CMD, cmdv(0x02, dirn=1), True)
        await tb.idle(k)
        await tb.write(CTRL, 0x403, True)
        await finish(tb, 300, 2)
        if k % 2 == 0:
            await tb.write(ERRSRC, 0x1F)
    # polling command, late sampling
    await tb.write(CTRL, 5)
    await tb.write(POLLCFG, pcfg(0, 0, 2, 9))
    tb.miso_fixed = 1
    for k in range(0, 172, 3):
        await tb.write(CMD, cmdv(0x05, poll=1), True)
        await tb.idle(k)
        await tb.write(CTRL, 0x405, True)
        await finish(tb, 300, 2)
        await tb.write(ERRSRC, 0x1F)
        await tb.write(INTSTAT, 5)
    await sweep(tb)


@cocotb.test()
async def test_abort_corners(dut):
    tb = await make(dut, 22)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 2)
    await tb.write(CSTIME, cst(0, 3, 3))
    await tb.write(INTEN, 3)
    await tb.write(LEN, 1)
    # abort at the very edge at which cs rises
    await tb.write(CMD, cmdv(0x9F))
    await tb.until(lambda m: m.rise_next(), 600)
    await tb.write(CTRL, 0x401, True)
    await tb.idle(3)
    await tb.peek([ERRSRC, INTSTAT, STATUS])
    await tb.write(ERRSRC, 0x10)
    # abort during the hold, twice
    await tb.write(CMD, cmdv(0x9F))
    await tb.until(lambda m: m.phase == P_HOLD, 600)
    await tb.idle(2)
    await tb.write(CTRL, 0x401, True)
    await tb.write(CTRL, 0x401, True)
    await finish(tb, 300, 3)
    await tb.write(ERRSRC, 0x10)
    # clearing DONE at the edge at which it sets
    await tb.write(CMD, cmdv(0x9F))
    await tb.until(lambda m: m.rise_next(), 600)
    await tb.write(INTSTAT, 1, True)
    await tb.idle(3)
    await tb.peek([INTSTAT])
    await tb.write(INTSTAT, 1)
    await tb.peek([INTSTAT])
    # clearing ABORTED at the edge at which it sets
    await tb.write(CMD, cmdv(0x9F))
    await tb.idle(20)
    await tb.write(CTRL, 0x401)
    await tb.until(lambda m: m.rise_next(), 600)
    await tb.write(ERRSRC, 0x10, True)
    await tb.idle(3)
    await tb.peek([ERRSRC, INTSTAT])
    await tb.write(ERRSRC, 0x10)
    # abort while waiting for the deselect time, at the edge cs would fall
    await tb.write(CMD, cmdv(0x9F))
    await finish(tb, 600, 0)
    await tb.write(CMD, cmdv(0x9F), True)
    await tb.until(lambda m: m.fall_next(), 100)
    await tb.write(CTRL, 0x401, True)
    await tb.idle(15)
    await tb.write(ERRSRC, 0x10)
    await tb.write(INTSTAT, 1)
    # abort a little earlier in the wait
    await tb.write(CMD, cmdv(0x9F))
    await finish(tb, 600, 0)
    await tb.write(CMD, cmdv(0x9F), True)
    await tb.idle(2)
    await tb.write(CTRL, 0x401, True)
    await tb.write(CMD, cmdv(0x9F), True)
    await finish(tb, 600, 3)
    await tb.write(ERRSRC, 0x1F)
    await tb.write(INTSTAT, 1)
    # abort when idle: flush only; EN is cleared by the same write
    for i in range(3):
        await tb.write(TXDATA, 0x31 + i)
    await tb.peek([STATUS, RXDATA])
    await tb.write(CTRL, 0x400)
    await tb.idle(4)
    await tb.peek([STATUS, RXDATA, ERRSRC, CTRL])
    await tb.write(CMD, cmdv(0x9F))
    await tb.idle(4)
    await tb.peek([ERRSRC, STATUS])
    # abort from a read pause
    await tb.write(ERRSRC, 0x1F)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 0)
    await tb.write(LEN, 30)
    await tb.write(CMD, cmdv(0x03))
    await tb.until(lambda m: m.phase == P_PAUSE, 600)
    await tb.idle(6)
    await tb.write(CTRL, 0x401)
    await finish(tb, 300, 5)
    await sweep(tb)


@cocotb.test()
async def test_errors_irq(dut):
    tb = await make(dut, 23)
    await tb.write(INTEN, 2)
    await tb.write(CMD, cmdv(0x77, amode=2, dummy=5, dirn=1))
    await tb.idle(3)
    await tb.peek([ERRSRC, INTSTAT, CMD, STATUS])
    await tb.write(ERRSRC, 0)
    await tb.write(ERRSRC, 0x17)
    await tb.write(INTSTAT, 7)
    await tb.peek([ERRSRC, INTSTAT])
    await tb.write(ERRSRC, 8)
    await tb.idle(3)
    await tb.write(CTRL, 1)
    await tb.write(CMD, cmdv(0x12, amode=3, poll=1))
    await tb.idle(3)
    await tb.peek([ERRSRC, INTSTAT, CMD, STATUS])
    for i in range(9):
        await tb.write(TXDATA, 0xF0 + i)
        await tb.peek([STATUS, ERRSRC])
    await tb.write(TXDATA, 0x33)
    await tb.read(RXDATA)
    await tb.peek([ERRSRC, INTSTAT])
    await tb.write(CLKDIV, 1)
    await tb.write(LEN, 2)
    await tb.write(CMD, cmdv(0x9F))
    await tb.idle(5)
    await tb.write(CMD, cmdv(0x9F))
    await tb.peek([ERRSRC])
    await tb.write(ERRSRC, 4)
    await tb.write(CMD, cmdv(0x9F, amode=3))
    await tb.peek([ERRSRC, CMD])
    await tb.write(CTRL, 0)
    await tb.idle(5)
    await tb.write(CTRL, 0x400)
    await finish(tb, 600, 3)
    await tb.peek([ERRSRC, INTSTAT])
    for b in (0, 1, 2, 3, 4):
        await tb.write(ERRSRC, 1 << b)
        await tb.peek([ERRSRC, INTSTAT])
        await tb.idle(2)
    # DONE / interrupt enables
    await tb.write(CTRL, 1)
    await tb.write(INTEN, 0)
    await tb.write(CMD, cmdv(0x9F))
    await finish(tb, 600, 3)
    await tb.write(INTEN, 1)
    await tb.idle(3)
    await tb.write(INTEN, 6)
    await tb.idle(3)
    await tb.write(INTEN, 7)
    await tb.idle(2)
    await tb.write(INTSTAT, 0)
    await tb.write(INTSTAT, 4)
    await tb.write(INTSTAT, 2)
    await tb.peek([INTSTAT])
    await tb.write(INTSTAT, 1)
    await tb.idle(3)
    # rejected start while busy at the edge the command ends
    await tb.write(CMD, cmdv(0x9F))
    await tb.until(lambda m: m.rise_next(), 600)
    await tb.write(CMD, cmdv(0x9F), True)
    await tb.idle(4)
    await tb.peek([ERRSRC, INTSTAT, STATUS])
    await tb.write(CMD, cmdv(0x9F), True)
    await finish(tb, 600, 3)
    await drain(tb, 9)
    await sweep(tb)


@cocotb.test()
async def test_capture(dut):
    tb = await make(dut, 24)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, cst(1, 1, 4))
    await tb.write(ADDR, 0x89ABCDEF)
    await tb.write(LEN, 1)
    await tb.write(CMD, cmdv(0x03, amode=2))
    await tb.write(ADDR, 0x01234567)
    await tb.write(LEN, 3)
    await tb.write(CMD, cmdv(0xFF, amode=0, dummy=4, dirn=1, poll=1, go=0))
    await tb.write(POLLCFG, pcfg(1, 1, 1, 1))
    await finish(tb, 600, 0)
    await tb.write(LEN, 0)
    # writes that land on the edge at which cs falls are not captured
    await tb.write(CMD, cmdv(0x5A), True)
    await tb.until(lambda m: m.fall_next(), 100)
    await tb.write(CLKDIV, 3, True)
    await finish(tb, 600, 0)
    await tb.write(CMD, cmdv(0xA5), True)
    await tb.until(lambda m: m.fall_next(), 100)
    await tb.write(CSTIME, cst(3, 0, 1), True)
    await finish(tb, 600, 0)
    await tb.write(CMD, cmdv(0x3C), True)
    await tb.until(lambda m: m.fall_next(), 100)
    await tb.write(CTRL, 3, True)
    await finish(tb, 600, 4)
    # sck follows MODE while deselected
    for v in (1, 3, 7, 5, 2, 0, 3, 1):
        await tb.write(CTRL, v, tb.rng.random() < 0.5)
        await tb.idle(tb.rng.randrange(0, 4))
    # changes in the middle of a frame
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, cst(1, 2, 2))
    await tb.write(LEN, 2)
    await tb.write(CMD, cmdv(0x9F))
    await tb.idle(12)
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, cst(0, 0, 0))
    await tb.write(CTRL, 6)
    await finish(tb, 600, 0)
    await tb.write(CTRL, 1)
    await drain(tb, 2)
    # deselect time: start request at every distance after cs rises
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, cst(0, 0, 4))
    await tb.write(LEN, 0)
    await tb.write(INTSTAT, 1)
    await tb.write(CMD, cmdv(0x06))
    for g in range(0, 14):
        await tb.until(lambda m: m.busy == 0, 600)
        tb.noise = False
        await tb.idle(g)
        tb.noise = True
        await tb.write(CMD, cmdv(0x06 + g), True)
    await finish(tb, 600, 3)
    # extreme chip-select times and dummy count
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, cst(15, 15, 15))
    await tb.write(CTRL, 3)
    await tb.write(CMD, cmdv(0xEB, dummy=15))
    await finish(tb, 600, 0)
    await tb.write(CSTIME, cst(0, 0, 0))
    await tb.write(CMD, cmdv(0xEB, dummy=1), True)
    await finish(tb, 600, 3)
    # slowest clock
    await tb.write(CLKDIV, 255)
    await tb.write(CMD, cmdv(0xA5))
    await tb.idle(3)
    await tb.write(CLKDIV, 0)
    await finish(tb, 6000, 0)
    await tb.write(CMD, cmdv(0x66), True)
    await finish(tb, 1000, 5)
    await sweep(tb)


@cocotb.test()
async def test_reset_mid(dut):
    tb = await make(dut, 25)
    await tb.write(CTRL, 3)
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, cst(2, 2, 15))
    await tb.write(ADDR, 0xFFFFFFFF)
    await tb.write(LEN, 4)
    await tb.write(POLLCFG, pcfg(5, 1, 9, 77))
    await tb.write(INTEN, 7)
    for i in range(3):
        await tb.write(TXDATA, 0xFF)
    await tb.write(CMD, cmdv(0xFF, amode=1, dirn=1))
    await tb.idle(37)
    tb.set_reset(0)
    await tb.idle(2)
    await tb.write(CLKDIV, 9)
    await tb.write(CTRL, 7)
    await sweep(tb)
    tb.set_reset(1)
    await sweep(tb)
    await tb.idle(5)
    # reset during the deselect time: the next frame starts right away
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 3)
    await tb.write(CSTIME, cst(0, 0, 15))
    await tb.write(INTEN, 1)
    await tb.write(LEN, 1)
    await tb.write(CMD, cmdv(0x9F))
    await finish(tb, 600, 2)
    tb.set_reset(0)
    await tb.idle(1)
    tb.set_reset(1)
    await tb.write(CTRL, 1, True)
    await tb.write(CMD, cmdv(0x9F), True)
    await finish(tb, 600, 3)
    # reset from a pause with pending interrupt and poll data
    tb.miso_fixed = 1
    await tb.write(CLKDIV, 0)
    await tb.write(POLLCFG, pcfg(0, 0, 1, 0))
    await tb.write(INTEN, 7)
    await tb.write(CMD, cmdv(0x05, poll=1))
    await finish(tb, 600, 3)
    tb.miso_fixed = None
    await tb.write(LEN, 20)
    await tb.write(CMD, cmdv(0x03))
    await tb.until(lambda m: m.phase == P_PAUSE, 600)
    await tb.idle(4)
    await tb.peek([STATUS, POLLSTAT, INTSTAT, RXDATA])
    tb.set_reset(0)
    await tb.peek([STATUS, POLLSTAT, INTSTAT, RXDATA, ERRSRC])
    await tb.idle(3)
    tb.set_reset(1)
    await sweep(tb)
    await tb.write(CTRL, 1)
    await tb.write(LEN, 2)
    await tb.write(CMD, cmdv(0x9F))
    await finish(tb, 1000, 3)
    await drain(tb, 3)
    await sweep(tb)


@cocotb.test()
async def test_long_read(dut):
    tb = await make(dut, 26)
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 0)
    await tb.write(CSTIME, cst(0, 0, 0))
    await tb.write(LEN, 300)
    await tb.write(CMD, cmdv(0x0B, amode=1, dummy=8))
    await busy_activity(tb, 0.15, 0.0, 8000)
    await end_cmd(tb)
    await drain(tb, 9)
    await sweep(tb)


@cocotb.test()
async def test_random(dut):
    tb = await make(dut, 99)
    rng = tb.rng
    await tb.write(CTRL, 1)
    await tb.write(CLKDIV, 1)
    await tb.write(CSTIME, cst(0, 0, 0))
    await tb.write(POLLCFG, pcfg(0, 1, 2, 5))
    for it in range(900):
        if tb.ncyc > 24000:
            break
        r = rng.randrange(100)
        d = rng.random() < 0.5
        if r < 6:
            await tb.write(CLKDIV, rng.choice([0, 0, 1, 1, 2, 3]), d)
        elif r < 10:
            await tb.write(CSTIME, cst(rng.randrange(4), rng.randrange(4), rng.randrange(4)), d)
        elif r < 15:
            await tb.write(CTRL, (1 if rng.random() < 0.9 else 0) | (rng.getrandbits(2) << 1), d)
        elif r < 19:
            await tb.write(POLLCFG, pcfg(rng.randrange(8), rng.getrandbits(1),
                                         rng.choice([0, 1, 1, 2, 3, 4]), rng.randrange(40)), d)
        elif r < 23:
            await tb.write(ADDR, rng.getrandbits(32), d)
        elif r < 28:
            await tb.write(LEN, rng.choice([0, 1, 1, 2, 3, 5, 9, 12]), d)
        elif r < 45:
            await tb.write(CMD, cmdv(rng.getrandbits(8), rng.choice([0, 0, 1, 2, 3]),
                                     rng.choice([0, 0, 1, 2, 5]), rng.getrandbits(1),
                                     1 if rng.random() < 0.25 else 0), d)
        elif r < 60:
            for i in range(rng.choice([1, 1, 2, 3, 9])):
                await tb.write(TXDATA, rng.getrandbits(8), d)
        elif r < 72:
            for i in range(rng.choice([1, 1, 2, 4])):
                await tb.read(RXDATA, d)
        elif r < 77:
            await tb.write(CTRL, ctrl_now(tb.m) | rng.choice([0x100, 0x200, 0x300, 0x400, 0x400, 0x700]), d)
        elif r < 81:
            await tb.write(INTSTAT, rng.getrandbits(3), d)
        elif r < 85:
            await tb.write(ERRSRC, rng.getrandbits(5), d)
        elif r < 88:
            await tb.write(INTEN, rng.getrandbits(3), d)
        else:
            await tb.idle(rng.randrange(1, 80))
    await end_cmd(tb)
    await sweep(tb)
