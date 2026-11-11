import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

A_CTRL, A_DIV, A_CST, A_CMD, A_ADDR, A_LEN, A_TX, A_RX = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
A_STAT, A_PCFG, A_PSTAT, A_IEN, A_IST, A_ERR, A_ID = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38

IDLE, WAIT, SETUP, CELL, PAUSE, HOLD = 0, 1, 2, 3, 4, 5

SNOOP_A = [A_IST, A_ERR, A_PSTAT, A_RX, A_IST, A_ERR, A_CMD]
SNOOP_B = [A_ERR, A_PSTAT, A_IST, A_RX, A_STAT]


def cmdw(op, amode=0, dummy=0, dirw=0, poll=0, go=1):
    return (go << 31) | (poll << 17) | (dirw << 16) | (dummy << 12) | (amode << 8) | (op & 0xFF)


def cst(css, csh, csd):
    return css | (csh << 8) | (csd << 16)


def pcfg(bit, pol, maxp, interval):
    return bit | (pol << 3) | (maxp << 8) | (interval << 16)


class Model:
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
        self.dir = 0
        self.poll = 0
        self.addr = 0
        self.len = 0
        self.pbit = 0
        self.ppol = 0
        self.maxpoll = 0
        self.interval = 0x0100
        self.inten = 0
        self.done = 0
        self.tmo = 0
        self.err = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.busy = 0
        self.stall = 0
        self.stall_unknown = False
        self.dcount = 0
        self.last = 0
        self.count = 0
        self.cs = 1
        self.sck = 0
        self.mosi = 0
        self.state = IDLE
        self.desel_ok = 0
        self.wait_until = 0
        self.hist = [0, 0]
        self.shift = 0
        self.samp = 0
        # command capture
        self.c_op = 0
        self.c_amode = 0
        self.c_dummy = 0
        self.c_dir = 0
        self.c_poll = 0
        self.c_addr = 0
        self.c_len = 0
        self.c_bit = 0
        self.c_pol = 0
        self.c_maxpoll = 0
        self.c_interval = 0
        # frame capture
        self.T = 1
        self.fcss = 0
        self.fcsh = 0
        self.fcsd = 0
        self.fmode = 0
        self.flate = 0
        self.tcnt = 0
        self.hp = 0
        self.half = 0
        self.pre = []
        self.pre_i = 0
        self.bytes_left = 0
        self.in_data = False
        self.bit_i = 0
        self.cur = 0
        self.aborted = False
        self.ev_txpop = False
        self.ev_rxpush = None
        self.set_done = 0
        self.set_tmo = 0
        self.set_err = 0
        self.c_rxpop = False
        self.c_rxflush = False
        self.E = 0

    def status(self):
        tl = len(self.tx)
        rl = len(self.rx)
        v = self.busy | (self.stall << 1)
        if tl == 8:
            v |= 4
        if tl == 0:
            v |= 8
        if rl == 8:
            v |= 16
        if rl == 0:
            v |= 32
        return v | (tl << 8) | (rl << 12) | (self.dcount << 16)

    def mask(self, paddr):
        if ((paddr >> 2) & 0x3FF) == 8 and self.stall_unknown:
            return 0xFFFFFFFD
        return 0xFFFFFFFF

    def read(self, paddr):
        i = (paddr >> 2) & 0x3FF
        if i == 0:
            return self.en | (self.mode << 1) | (self.late << 2)
        if i == 1:
            return self.div
        if i == 2:
            return self.css | (self.csh << 8) | (self.csd << 16)
        if i == 3:
            return self.opcode | (self.amode << 8) | (self.dummy << 12) | (self.dir << 16) | (self.poll << 17)
        if i == 4:
            return self.addr
        if i == 5:
            return self.len
        if i == 7:
            return self.rx[0] if self.rx else 0
        if i == 8:
            return self.status()
        if i == 9:
            return self.pbit | (self.ppol << 3) | (self.maxpoll << 8) | (self.interval << 16)
        if i == 10:
            return self.last | (self.count << 8)
        if i == 11:
            return self.inten
        if i == 12:
            return self.done | ((1 if self.err else 0) << 1) | (self.tmo << 2)
        if i == 13:
            return self.err
        if i == 14:
            return 0x53460102
        return 0

    # ---------------- engine helpers
    def cell(self):
        self.sck = 0
        self.state = CELL
        self.half = 0

    def next_cell(self):
        if self.pre_i < len(self.pre):
            self.mosi = self.pre[self.pre_i]
            self.pre_i += 1
            self.cell()
        elif self.in_data:
            self.mosi = (self.cur >> (7 - self.bit_i)) & 1
            self.bit_i += 1
            self.cell()
        elif self.bytes_left > 0:
            ok = False
            data = 0
            if self.c_poll:
                ok = True
            elif self.c_dir:
                if len(self.tx) > 0:
                    ok = True
                    data = self.tx[0]
                    self.ev_txpop = True
            else:
                n = len(self.rx)
                if self.c_rxflush:
                    after = 0
                else:
                    after = n
                    if self.ev_rxpush is not None and n < 8:
                        after += 1
                    if self.c_rxpop and n > 0:
                        after -= 1
                ok = after < 8
            if ok:
                self.stall = 0
                self.stall_unknown = False
                self.bytes_left -= 1
                self.cur = data
                self.in_data = True
                self.bit_i = 1
                self.mosi = (data >> 7) & 1
                self.cell()
            else:
                self.state = PAUSE
                self.sck = self.fmode
                self.stall = 1
                self.stall_unknown = False
        else:
            self.state = HOLD
            self.hp = self.fcsh + 1
            self.sck = self.fmode

    def rise(self):
        E = self.E
        self.cs = 1
        self.mosi = 0
        self.sck = self.mode
        D = (self.fcsd + 1) * self.T
        self.desel_ok = E + D
        self.stall_unknown = False
        if self.aborted:
            self.busy = 0
            self.set_err |= 16
            self.state = IDLE
        elif not self.c_poll:
            self.busy = 0
            self.set_done = 1
            self.state = IDLE
        else:
            if ((self.last >> self.c_bit) & 1) == self.c_pol:
                self.busy = 0
                self.set_done = 1
                self.state = IDLE
            elif self.c_maxpoll != 0 and self.count == self.c_maxpoll:
                self.busy = 0
                self.set_tmo = 1
                self.state = IDLE
            else:
                self.state = WAIT
                self.wait_until = E + max(D, self.c_interval)

    def tick(self):
        st = self.state
        if st == SETUP:
            self.hp -= 1
            if self.hp == 0:
                self.next_cell()
        elif st == CELL:
            if self.half == 0:
                self.sck = 1
                if not self.flate:
                    self.shift = ((self.shift << 1) | self.samp) & 0xFF
                self.half = 1
            else:
                if self.flate:
                    self.shift = ((self.shift << 1) | self.samp) & 0xFF
                if self.in_data and self.bit_i == 8:
                    self.dcount = (self.dcount + 1) & 0xFFFF
                    if self.c_poll:
                        self.last = self.shift
                        self.count = (self.count + 1) & 0xFF
                    elif not self.c_dir:
                        self.ev_rxpush = self.shift
                    self.in_data = False
                self.next_cell()
        elif st == PAUSE:
            self.next_cell()
        elif st == HOLD:
            self.hp -= 1
            if self.hp == 0:
                self.rise()

    def fall(self):
        self.cs = 0
        self.T = self.div + 1
        self.fcss = self.css
        self.fcsh = self.csh
        self.fcsd = self.csd
        self.fmode = self.mode
        self.flate = self.late
        self.state = SETUP
        self.hp = self.fcss + 1
        self.tcnt = self.T
        self.aborted = False
        pre = [(self.c_op >> (7 - i)) & 1 for i in range(8)]
        if self.c_amode == 1:
            pre += [(self.c_addr >> (23 - i)) & 1 for i in range(24)]
        elif self.c_amode == 2:
            pre += [(self.c_addr >> (31 - i)) & 1 for i in range(32)]
        pre += [0] * self.c_dummy
        self.pre = pre
        self.pre_i = 0
        self.bytes_left = 1 if self.c_poll else self.c_len
        self.in_data = False
        self.bit_i = 0

    def step(self, psel, pen, pwrite, paddr, pwdata, miso):
        self.t += 1
        E = self.t
        self.E = E
        idx = (paddr >> 2) & 0x3FF
        acc = bool(psel) and bool(pen)
        wr = acc and bool(pwrite)
        rd = acc and not pwrite
        self.samp = self.hist[-2]
        irq_n = 0
        if (self.done and (self.inten & 1)) or (self.err and (self.inten & 2)) or (self.tmo and (self.inten & 4)):
            irq_n = 1
        w_ctrl = wr and idx == 0
        abort = w_ctrl and bool((pwdata >> 10) & 1)
        txclr = w_ctrl and (bool((pwdata >> 8) & 1) or abort)
        rxclr = w_ctrl and (bool((pwdata >> 9) & 1) or abort)
        go = wr and idx == 3 and bool((pwdata >> 31) & 1)
        tx_push = wr and idx == 6
        rx_popreq = rd and idx == 7
        self.ev_txpop = False
        self.ev_rxpush = None
        self.set_done = 0
        self.set_tmo = 0
        self.set_err = 0
        self.c_rxpop = rx_popreq
        self.c_rxflush = rxclr

        st = self.state
        if st == IDLE:
            self.sck = self.mode
            if go:
                if (not self.en) or ((pwdata >> 8) & 3) == 3:
                    self.set_err |= 8
                else:
                    self.busy = 1
                    self.dcount = 0
                    self.count = 0
                    self.c_op = pwdata & 0xFF
                    self.c_amode = (pwdata >> 8) & 3
                    self.c_dummy = (pwdata >> 12) & 15
                    self.c_dir = (pwdata >> 16) & 1
                    self.c_poll = (pwdata >> 17) & 1
                    self.c_addr = self.addr
                    self.c_len = self.len
                    self.c_bit = self.pbit
                    self.c_pol = self.ppol
                    self.c_maxpoll = self.maxpoll
                    self.c_interval = self.interval
                    self.state = WAIT
                    self.wait_until = max(E + 1, self.desel_ok)
        elif st == WAIT:
            self.sck = self.mode
            if go:
                self.set_err |= 4
            if abort:
                self.busy = 0
                self.set_err |= 16
                self.state = IDLE
            elif E >= self.wait_until:
                self.fall()
        else:
            if go:
                self.set_err |= 4
            if abort and st != HOLD:
                if st == PAUSE:
                    self.stall = 0
                    self.stall_unknown = True
                self.state = HOLD
                self.hp = self.fcsh + 1
                self.tcnt = self.T
                self.sck = self.fmode
                self.aborted = True
            else:
                if abort:
                    self.aborted = True
                self.tcnt -= 1
                if self.tcnt == 0:
                    self.tcnt = self.T
                    self.tick()

        # FIFOs
        n = len(self.tx)
        if tx_push and n == 8:
            self.set_err |= 1
        if self.ev_txpop:
            self.tx.pop(0)
        if tx_push and n < 8:
            self.tx.append(pwdata & 0xFF)
        if txclr:
            self.tx = []
        n = len(self.rx)
        if rx_popreq:
            if n == 0:
                self.set_err |= 2
            else:
                self.rx.pop(0)
        if self.ev_rxpush is not None and n < 8:
            self.rx.append(self.ev_rxpush)
        if rxclr:
            self.rx = []

        # register writes
        if wr:
            if idx == 0:
                self.en = pwdata & 1
                self.mode = (pwdata >> 1) & 1
                self.late = (pwdata >> 2) & 1
            elif idx == 1:
                self.div = pwdata & 0xFF
            elif idx == 2:
                self.css = pwdata & 15
                self.csh = (pwdata >> 8) & 15
                self.csd = (pwdata >> 16) & 15
            elif idx == 3:
                self.opcode = pwdata & 0xFF
                self.amode = (pwdata >> 8) & 3
                self.dummy = (pwdata >> 12) & 15
                self.dir = (pwdata >> 16) & 1
                self.poll = (pwdata >> 17) & 1
            elif idx == 4:
                self.addr = pwdata & 0xFFFFFFFF
            elif idx == 5:
                self.len = pwdata & 0xFFFF
            elif idx == 9:
                self.pbit = pwdata & 7
                self.ppol = (pwdata >> 3) & 1
                self.maxpoll = (pwdata >> 8) & 0xFF
                self.interval = (pwdata >> 16) & 0xFFFF
            elif idx == 11:
                self.inten = pwdata & 7
            elif idx == 12:
                if pwdata & 1:
                    self.done = 0
                if pwdata & 4:
                    self.tmo = 0
            elif idx == 13:
                self.err &= ~(pwdata & 0x1F)
        self.done |= self.set_done
        self.tmo |= self.set_tmo
        self.err |= self.set_err
        self.irq = irq_n
        self.hist.append(miso)
        if len(self.hist) > 4:
            self.hist.pop(0)


class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.held = 0
        self.miso_mode = None
        self.n = 0

    def chk_pins(self):
        d = self.dut
        m = self.m
        got = (int(d.cs_n_o.value), int(d.sck_o.value), int(d.mosi_o.value), int(d.IRQ.value), int(d.PREADY.value))
        exp = (m.cs, m.sck, m.mosi, m.irq, 1)
        assert got == exp, f"pins (cs,sck,mosi,irq,pready) got {got} exp {exp} at model edge {m.t}"

    def chk_rd(self, addr):
        got = int(self.dut.PRDATA.value)
        exp = self.m.read(addr)
        mask = self.m.mask(addr)
        assert (got & mask) == (exp & mask), \
            f"PRDATA @{addr:#x} got {got:#010x} exp {exp:#010x} at model edge {self.m.t}"
        return got

    async def cyc(self, psel=0, pen=0, pwrite=0, paddr=None, pwdata=0):
        d = self.dut
        await FallingEdge(d.PCLK)
        self.chk_pins()
        self.chk_rd(self.held)
        self.n += 1
        d.PADDR.value = A_STAT
        await Timer(1, "ns")
        self.chk_rd(A_STAT)
        a = SNOOP_A[self.n % len(SNOOP_A)]
        d.PADDR.value = a
        await Timer(1, "ns")
        self.chk_rd(a)
        if paddr is None:
            paddr = SNOOP_B[self.n % len(SNOOP_B)]
        mm = self.miso_mode
        if mm is None:
            miso = self.rng.getrandbits(1)
        elif mm == 0 or mm == 1:
            miso = mm
        else:
            miso = mm(self.m)
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwrite
        d.PADDR.value = paddr
        d.PWDATA.value = pwdata
        d.miso_i.value = miso
        await Timer(1, "ns")
        v = self.chk_rd(paddr)
        self.m.step(psel, pen, pwrite, paddr, pwdata, miso)
        self.held = paddr
        return v

    async def write(self, addr, data):
        await self.cyc(1, 0, 1, addr, data)
        await self.cyc(1, 1, 1, addr, data)

    async def read(self, addr):
        await self.cyc(1, 0, 0, addr, 0)
        return await self.cyc(1, 1, 0, addr, 0)

    async def peek(self, addr):
        return await self.cyc(0, 0, 0, addr, 0)

    async def idle(self, n):
        for _ in range(n):
            await self.cyc()

    async def finish(self, limit=3000, extra=3):
        k = 0
        while self.m.busy:
            await self.idle(1)
            k += 1
            if k == limit:
                await self.write(A_CTRL, (self.m.read(0) & 7) | 0x400)
        await self.idle(extra)

    async def drain(self, extra=0):
        for _ in range(len(self.m.rx) + extra):
            await self.read(A_RX)

    async def areset(self):
        d = self.dut
        await RisingEdge(d.PCLK)
        await Timer(2, "ns")
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.miso_i.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.chk_pins()
        self.chk_rd(self.held)
        d.PADDR.value = A_STAT
        await Timer(1, "ns")
        self.chk_rd(A_STAT)
        await FallingEdge(d.PCLK)
        self.chk_pins()
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = A_DIV
        d.PWDATA.value = 0xA5
        await FallingEdge(d.PCLK)
        self.chk_pins()
        self.chk_rd(A_DIV)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.PRESETn.value = 1
        self.m.step(0, 0, 0, 0, 0, 0)
        self.held = 0


async def start(dut, seed=1):
    """Start the clock, drive inputs to idle, hold reset for 2 cycles, then release it."""
    tb = TB()
    tb.setup(dut, seed)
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
    tb.chk_pins()
    tb.chk_rd(0)
    dut.PRESETn.value = 1
    tb.m.reset()
    tb.m.step(0, 0, 0, 0, 0, 0)
    tb.held = 0
    return tb


@cocotb.test()
async def t01_reset_and_registers(dut):
    tb = await start(dut, 11)
    rng = tb.rng
    exp = {0x00: 0, 0x04: 4, 0x08: 0x00030101, 0x0C: 0, 0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
           0x20: 0x28, 0x24: 0x01000000, 0x28: 0, 0x2C: 0, 0x30: 0, 0x34: 0, 0x38: 0x53460102,
           0x3C: 0, 0x40: 0, 0x100: 0, 0xFFC: 0, 0x1038: 0x53460102, 0xABCD003B: 0x53460102,
           0xFFFFF022: 0x28, 0x7: 4}
    for a, e in exp.items():
        v = await tb.peek(a)
        assert v == e, f"reset value @{a:#x}: {v:#x} != {e:#x}"
    await tb.idle(3)
    # cycles that are not complete transfers have no effect
    await tb.cyc(1, 0, 1, A_DIV, 0x77)
    await tb.cyc(0, 0, 0)
    await tb.cyc(0, 1, 1, A_DIV, 0x66)
    await tb.cyc(0, 0, 0)
    await tb.cyc(1, 1, 0, A_DIV, 0x55)
    await tb.cyc(0, 0, 0)
    await tb.cyc(1, 0, 0, A_RX, 0)
    await tb.cyc(0, 0, 0)
    await tb.cyc(0, 1, 0, A_RX, 0)
    await tb.cyc(0, 0, 1, A_TX, 0x12)
    await tb.cyc(1, 0, 1, A_TX, 0x12)
    await tb.cyc(0, 0, 0)
    for a in (A_DIV, A_ERR, A_STAT, A_IST):
        await tb.peek(a)
    pats = [0xFFFFFFFF, 0xAAAAAAAA, 0x55555555, 0x00000000, 0x12345678, 0xFEDCBA98]
    for a in list(range(0, 0x44, 4)) + [0x100, 0xFFC]:
        for p in pats:
            d = p
            if a == A_CMD:
                d &= 0x7FFFFFFF
            await tb.write(a, d)
            await tb.peek(a)
            await tb.peek(A_STAT)
    await tb.write(A_CTRL, 0x700)
    await tb.write(A_ERR, 0x1F)
    for _ in range(160):
        r = rng.random()
        if r < 0.8:
            idx = rng.randint(0, 16)
        else:
            idx = rng.randint(0, 0x3FF)
        a = (rng.getrandbits(20) << 12) | (idx << 2) | rng.getrandbits(2)
        d = rng.getrandbits(32)
        if idx == 3:
            d &= 0x7FFFFFFF
        await tb.write(a, d)
        if idx != 7:
            await tb.read((rng.getrandbits(20) << 12) | (idx << 2) | rng.getrandbits(2))
        else:
            await tb.peek(a)
    for a in range(0, 0x40, 4):
        await tb.peek(a)
    await tb.idle(3)


@cocotb.test()
async def t02_fifo_errors_irq(dut):
    tb = await start(dut, 22)
    await tb.read(A_RX)
    await tb.idle(2)
    await tb.write(A_IEN, 2)
    await tb.idle(3)
    await tb.write(A_IST, 2)
    await tb.idle(2)
    await tb.write(A_ERR, 0)
    await tb.idle(2)
    await tb.write(A_ERR, 0x1D)
    await tb.idle(2)
    await tb.write(A_ERR, 0x02)
    await tb.idle(3)
    for i in range(11):
        await tb.write(A_TX, 0x30 + i)
        await tb.peek(A_STAT)
    await tb.idle(2)
    await tb.write(A_IEN, 0)
    await tb.idle(2)
    await tb.write(A_IEN, 7)
    await tb.idle(2)
    await tb.write(A_ERR, 1)
    await tb.write(A_CTRL, 0x100)
    await tb.idle(2)
    for i in range(3):
        await tb.write(A_TX, 0x50 + i)
    await tb.write(A_CTRL, 0x200)
    await tb.peek(A_STAT)
    await tb.write(A_CTRL, 0x406)
    await tb.peek(A_STAT)
    await tb.peek(A_CTRL)
    # BADCMD: EN = 0
    await tb.write(A_CMD, cmdw(0x9F, 1, 3, 1, 0))
    await tb.idle(4)
    await tb.peek(A_CMD)
    await tb.write(A_ERR, 0x08)
    await tb.idle(2)
    # BADCMD: AMODE = 3
    await tb.write(A_CTRL, 1)
    await tb.write(A_CMD, cmdw(0x5A, 3, 15, 0, 1) | 0x7FFC0C00)
    await tb.idle(4)
    await tb.peek(A_CMD)
    await tb.write(A_IEN, 5)
    await tb.idle(2)
    await tb.write(A_IEN, 2)
    await tb.idle(2)
    await tb.write(A_ERR, 0x17)
    await tb.idle(2)
    await tb.write(A_ERR, 0x08)
    await tb.idle(3)
    # no GO: nothing starts
    await tb.write(A_CMD, cmdw(0x11, 0, 0, 0, 0, go=0))
    await tb.idle(5)
    # abort with nothing in progress only flushes
    await tb.write(A_TX, 0x77)
    await tb.write(A_CTRL, 0x401)
    await tb.idle(4)
    await tb.read(A_RX)
    await tb.read(A_RX)
    await tb.idle(3)


@cocotb.test()
async def t03_basic_default_timing(dut):
    tb = await start(dut, 33)
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 1)
    await tb.write(A_ADDR, 0xA5C3F017)
    await tb.write(A_LEN, 3)
    await tb.write(A_CMD, cmdw(0x9F, 1, 2, 0, 0))
    await tb.finish()
    await tb.drain(1)
    await tb.write(A_IST, 1)
    await tb.write(A_ERR, 0x1F)
    for b in (0xDE, 0x01):
        await tb.write(A_TX, b)
    await tb.write(A_LEN, 2)
    await tb.write(A_CMD, cmdw(0x02, 0, 0, 1, 0))
    await tb.finish()
    await tb.idle(5)


@cocotb.test()
async def t04_modes(dut):
    tb = await start(dut, 44)
    rng = tb.rng
    await tb.write(A_IEN, 7)
    for i in range(24):
        mode = i & 1
        late = (i >> 1) & 1
        div = rng.choice([0, 0, 1, 1, 2])
        css, csh, csd = rng.randint(0, 3), rng.randint(0, 3), rng.randint(0, 4)
        dummy = rng.choice([0, 0, 1, 2, 5, 15])
        if i == 7:
            div, css, csh, csd, dummy = 0, 15, 15, 15, 15
        amode = i % 3
        dirw = rng.getrandbits(1)
        ln = rng.randint(0, 4)
        await tb.write(A_CTRL, 1 | (mode << 1) | (late << 2))
        await tb.write(A_DIV, div)
        await tb.write(A_CST, cst(css, csh, csd))
        await tb.write(A_ADDR, rng.getrandbits(32))
        await tb.write(A_LEN, ln)
        if dirw:
            for _ in range(ln):
                await tb.write(A_TX, rng.getrandbits(8))
        await tb.write(A_CMD, cmdw(rng.getrandbits(8), amode, dummy, dirw, 0))
        await tb.finish(extra=rng.randint(0, 3))
        await tb.drain(1 if i % 4 == 0 else 0)
        if i % 3 == 0:
            await tb.write(A_IST, 1)
        if i % 5 == 0:
            await tb.write(A_ERR, 0x1F)
    await tb.idle(4)


@cocotb.test()
async def t05_write_backpressure(dut):
    tb = await start(dut, 55)
    rng = tb.rng
    await tb.write(A_IEN, 7)
    for run in range(4):
        div = (0, 2, 1, 0)[run]
        await tb.write(A_CTRL, 1 | ((run & 1) << 1))
        await tb.write(A_DIV, div)
        await tb.write(A_CST, cst(run & 1, run >> 1, 0))
        await tb.write(A_LEN, 14)
        for _ in range(run):
            await tb.write(A_TX, rng.getrandbits(8))
        await tb.write(A_CMD, cmdw(0x02, run % 3, run, 1, 0))
        for _ in range(260):
            if not tb.m.busy:
                break
            r = rng.random()
            if r < 0.40:
                await tb.idle(rng.randint(1, 30))
            elif r < 0.88:
                await tb.write(A_TX, rng.getrandbits(8))
            elif r < 0.93:
                await tb.write(A_CTRL, 1 | ((run & 1) << 1) | 0x100)
            else:
                for _ in range(10):
                    await tb.write(A_TX, rng.getrandbits(8))
        await tb.finish(limit=100)
        await tb.write(A_CTRL, 0x301)
        await tb.write(A_ERR, 0x1F)
    # TXDATA write around the edge where the controller pops from a full FIFO
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 0)
    await tb.write(A_CST, cst(0, 0, 0))
    await tb.write(A_LEN, 3)
    for d in range(11, 21):
        await tb.write(A_CTRL, 0x101)
        for k in range(8):
            await tb.write(A_TX, (d * 8 + k) & 0xFF)
        await tb.write(A_CMD, cmdw(0x02, 0, 0, 1, 0))
        await tb.idle(d)
        await tb.write(A_TX, 0xEE)
        await tb.finish()
        await tb.write(A_ERR, 1)
    # TXDATA write around the edge where an empty FIFO is checked
    for d in range(11, 21):
        await tb.write(A_CTRL, 0x101)
        await tb.write(A_CMD, cmdw(0x02, 0, 0, 1, 0))
        await tb.idle(d)
        for k in range(3):
            await tb.write(A_TX, 0x90 + d + k)
        await tb.finish(limit=200)
    # TXCLR at the edge the controller takes a byte
    for d in range(11, 21):
        await tb.write(A_CTRL, 0x101)
        for k in range(4):
            await tb.write(A_TX, 0xC0 + d + k)
        await tb.write(A_CMD, cmdw(0x02, 0, 0, 1, 0))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x101)
        await tb.idle(30)
        for k in range(3):
            await tb.write(A_TX, 0x60 + d + k)
        await tb.finish(limit=200)
    await tb.idle(3)


@cocotb.test()
async def t06_read_backpressure(dut):
    tb = await start(dut, 66)
    rng = tb.rng
    await tb.write(A_IEN, 7)
    for run in range(4):
        div = (0, 2, 0, 1)[run]
        cw = 1 | ((run & 1) << 1) | ((run >> 1) << 2)
        await tb.write(A_CTRL, cw)
        await tb.write(A_DIV, div)
        await tb.write(A_CST, cst(0, run & 1, 0))
        await tb.write(A_LEN, 26)
        await tb.write(A_CMD, cmdw(0x03, run % 3, run, 0, 0))
        for _ in range(300):
            if not tb.m.busy:
                break
            r = rng.random()
            if r < 0.35:
                await tb.idle(rng.randint(1, 40))
            elif r < 0.88:
                await tb.read(A_RX)
            elif r < 0.92:
                await tb.write(A_CTRL, cw | 0x200)
            else:
                for _ in range(9):
                    await tb.read(A_RX)
        k = 0
        while tb.m.busy and k < 600:
            k += 1
            if tb.m.stall:
                await tb.read(A_RX)
            else:
                await tb.idle(1)
        await tb.finish(limit=50)
        await tb.drain(1)
        await tb.write(A_ERR, 0x1F)
    # RXDATA read around the decision edge with a full RX FIFO
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 0)
    await tb.write(A_CST, cst(0, 0, 0))
    for d in range(11, 21):
        await tb.write(A_CTRL, 0x201)
        await tb.write(A_LEN, 8)
        await tb.write(A_CMD, cmdw(0x03, 0, 0, 0, 0))
        await tb.finish(extra=1)
        await tb.write(A_LEN, 2)
        await tb.write(A_CMD, cmdw(0x0B, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.read(A_RX)
        await tb.idle(d + 9)
        if d & 1:
            await tb.write(A_CTRL, 0x201)
        k = 0
        while tb.m.busy and k < 300:
            k += 1
            if tb.m.stall:
                await tb.read(A_RX)
            else:
                await tb.idle(1)
        await tb.finish(limit=50)
    await tb.write(A_CTRL, 0x201)
    # RXDATA read of an empty FIFO around the edge a byte is pushed
    await tb.write(A_LEN, 1)
    for d in range(27, 35):
        await tb.write(A_CMD, cmdw(0x03, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.read(A_RX)
        await tb.finish()
        await tb.drain(0)
        await tb.write(A_ERR, 2)
    await tb.idle(3)


async def poll_case(tb, div, cstv, bit, pol, maxp, interval, miso, amode=0, dummy=0, dirw=0, ctrl=1):
    tb.miso_mode = miso
    await tb.write(A_CTRL, ctrl)
    await tb.write(A_DIV, div)
    await tb.write(A_CST, cstv)
    await tb.write(A_PCFG, pcfg(bit, pol, maxp, interval))
    await tb.write(A_CMD, cmdw(0x05, amode, dummy, dirw, 1))
    await tb.finish(limit=2500)
    await tb.peek(A_PSTAT)
    await tb.peek(A_IST)
    await tb.write(A_IST, 5)
    await tb.write(A_ERR, 0x1F)
    tb.miso_mode = None


@cocotb.test()
async def t07_polling(dut):
    tb = await start(dut, 77)
    rng = tb.rng
    await tb.write(A_IEN, 7)
    # default POLLCFG: bit 0, pol 0, no limit, interval 256
    tb.miso_mode = lambda m: 1 if m.count < 1 else 0
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 0)
    await tb.write(A_CST, cst(0, 0, 0))
    await tb.write(A_CMD, cmdw(0x05, 0, 0, 0, 1))
    await tb.finish(limit=1500)
    await tb.write(A_IST, 5)
    tb.miso_mode = None
    await poll_case(tb, 0, cst(0, 0, 0), 7, 1, 3, 20, 0)
    await poll_case(tb, 1, cst(1, 2, 5), 3, 1, 0, 0, lambda m: 1 if m.count >= 2 else 0)
    await poll_case(tb, 0, cst(0, 0, 0), 0, 0, 3, 261, lambda m: 0 if m.count >= 2 else 1)
    await poll_case(tb, 0, cst(0, 1, 0), 5, 1, 1, 3, 1)
    await poll_case(tb, 0, cst(0, 1, 0), 5, 0, 1, 3, 1)
    await poll_case(tb, 0, cst(1, 0, 1), 2, 1, 2, 5, 0)
    # LEN, DIR and the FIFOs are ignored by polling
    await tb.write(A_LEN, 5)
    await tb.write(A_ADDR, 0x89ABCDEF)
    for k in range(3):
        await tb.write(A_TX, 0xF0 + k)
    await poll_case(tb, 1, cst(1, 1, 1), 4, 1, 6, 7, None, amode=1, dummy=3, dirw=1, ctrl=7)
    await poll_case(tb, 0, cst(0, 0, 0), 6, 0, 5, 2, None, amode=2, dummy=1, dirw=1, ctrl=3)
    for i in range(10):
        await poll_case(tb, rng.choice([0, 0, 1, 2]), cst(rng.randint(0, 2), rng.randint(0, 2), rng.randint(0, 3)),
                        rng.randint(0, 7), rng.getrandbits(1), rng.randint(0, 4), rng.randint(0, 40), None,
                        amode=0, dummy=rng.choice([0, 0, 2]), ctrl=1 | (rng.getrandbits(2) << 1))
    # changes while polling: POLLCFG does not affect the running command, frame timing is re-captured
    tb.miso_mode = 0
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 0)
    await tb.write(A_CST, cst(0, 0, 0))
    await tb.write(A_PCFG, pcfg(1, 1, 4, 30))
    await tb.write(A_CMD, cmdw(0x05, 0, 0, 0, 1))
    await tb.idle(45)
    await tb.write(A_PCFG, pcfg(1, 0, 1, 2))
    await tb.write(A_DIV, 1)
    await tb.write(A_CST, cst(2, 1, 0))
    await tb.write(A_CTRL, 3)
    await tb.write(A_CMD, cmdw(0x66, 0, 0, 0, 0))
    await tb.idle(60)
    await tb.write(A_CTRL, 4)
    await tb.write(A_DIV, 0)
    await tb.finish(limit=2500)
    await tb.idle(4)
    tb.miso_mode = None
    await tb.write(A_ERR, 0x1F)
    await tb.write(A_IST, 5)
    await tb.idle(3)


@cocotb.test()
async def t08_abort_sweep_read(dut):
    tb = await start(dut, 88)
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 0)
    await tb.write(A_CST, cst(1, 1, 1))
    await tb.write(A_LEN, 2)
    for d in range(0, 60):
        await tb.write(A_CMD, cmdw(0x3C + d, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x401)
        await tb.idle(d % 4)
        await tb.write(A_CMD, cmdw(0x81, 0, 0, 0, 0))
        await tb.finish(extra=1)
        if d % 3 == 0:
            await tb.drain(0)
            await tb.write(A_ERR, 0x1F)
            await tb.write(A_IST, 1)
    await tb.idle(3)


@cocotb.test()
async def t09_abort_sweep_div(dut):
    tb = await start(dut, 99)
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 3)
    await tb.write(A_DIV, 2)
    await tb.write(A_CST, cst(1, 2, 0))
    await tb.write(A_LEN, 1)
    for d in range(0, 66):
        await tb.write(A_CMD, cmdw(0xA5, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x403)
        await tb.finish(extra=d % 3)
        if d % 4 == 0:
            await tb.write(A_ERR, 0x10)
    await tb.write(A_CTRL, 0x703)
    await tb.write(A_ERR, 0x1F)
    # abort while waiting for the deselect time, including the edge cs would fall
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 1)
    await tb.write(A_CST, cst(0, 0, 3))
    await tb.write(A_LEN, 0)
    for d in range(0, 8):
        await tb.write(A_CMD, cmdw(0x11, 0, 0, 0, 0))
        await tb.finish(extra=0)
        await tb.write(A_CMD, cmdw(0x22, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x401)
        await tb.finish(extra=2)
        await tb.write(A_ERR, 0x1F)
    await tb.idle(3)


@cocotb.test()
async def t10_abort_sweep_stall_poll(dut):
    tb = await start(dut, 110)
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 3)
    await tb.write(A_DIV, 1)
    await tb.write(A_CST, cst(0, 1, 1))
    await tb.write(A_LEN, 3)
    for d in range(48, 84):
        await tb.write(A_TX, d)
        await tb.write(A_CMD, cmdw(0x02, 0, 0, 1, 0))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x403)
        await tb.finish(extra=2)
        await tb.peek(A_STAT)
        if d % 2:
            await tb.write(A_TX, 0x44)
            await tb.write(A_LEN, 1)
            await tb.write(A_CMD, cmdw(0x02, 0, 0, 1, 0))
            await tb.finish()
            await tb.write(A_LEN, 3)
        await tb.write(A_ERR, 0x1F)
    # read paused on a full RX FIFO, then aborted
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 0)
    await tb.write(A_LEN, 12)
    for d in (150, 151, 152, 170):
        await tb.write(A_CMD, cmdw(0x03, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x401)
        await tb.finish(extra=2)
    # polling abort sweep
    tb.miso_mode = 0
    await tb.write(A_DIV, 1)
    await tb.write(A_CST, cst(0, 0, 0))
    await tb.write(A_PCFG, pcfg(0, 1, 0, 10))
    for d in range(0, 170, 5):
        await tb.write(A_CMD, cmdw(0x05, 0, 0, 0, 1))
        await tb.idle(d)
        await tb.write(A_CTRL, 0x401)
        await tb.finish(extra=1)
        await tb.peek(A_PSTAT)
        await tb.write(A_ERR, 0x10)
    tb.miso_mode = None
    await tb.idle(3)


@cocotb.test()
async def t11_start_and_deselect(dut):
    tb = await start(dut, 121)
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 1)
    await tb.write(A_CST, cst(0, 0, 3))
    await tb.write(A_LEN, 0)
    for d in range(26, 50):
        await tb.write(A_CMD, cmdw(0x70, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.write(A_CMD, cmdw(0x0E, 0, 0, 0, 0))
        await tb.finish(extra=0)
        await tb.finish(extra=12)
        await tb.write(A_ERR, 0x1F)
        await tb.write(A_IST, 1)
    # the deselect time uses the values captured by the frame that ended
    for d in range(0, 6):
        await tb.write(A_DIV, 2)
        await tb.write(A_CST, cst(0, 0, 4))
        await tb.write(A_CMD, cmdw(0x70, 0, 0, 0, 0))
        await tb.idle(6)
        await tb.write(A_DIV, 0)
        await tb.write(A_CST, cst(1, 1, 0))
        await tb.finish(extra=d)
        await tb.write(A_CMD, cmdw(0x0E, 0, 0, 0, 0))
        await tb.finish(extra=16)
    # start requests: stored fields, rejected starts, EN changes during a command
    await tb.write(A_DIV, 0)
    await tb.write(A_CMD, cmdw(0x70, 0, 0, 0, 0))
    await tb.write(A_CTRL, 0)
    await tb.write(A_CMD, cmdw(0xAB, 3, 9, 1, 1))
    await tb.peek(A_CMD)
    await tb.write(A_ADDR, 0xFFFFFFFF)
    await tb.write(A_LEN, 4)
    await tb.finish()
    await tb.write(A_CMD, cmdw(0x70, 0, 0, 0, 0))
    await tb.idle(30)
    await tb.write(A_CTRL, 1)
    await tb.write(A_LEN, 0)
    await tb.write(A_CMD, cmdw(0x70, 2, 0, 0, 0))
    await tb.idle(5)
    await tb.write(A_ADDR, 0x0F0F1234)
    await tb.finish()
    await tb.write(A_ERR, 0x1F)
    await tb.idle(3)


@cocotb.test()
async def t12_w1c_races(dut):
    tb = await start(dut, 132)
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 0)
    await tb.write(A_CST, cst(0, 0, 0))
    await tb.write(A_LEN, 0)
    for d in range(12, 22):
        await tb.write(A_CMD, cmdw(0x70, 0, 0, 0, 0))
        await tb.idle(d)
        await tb.write(A_IST, 1 if d & 1 else 7)
        await tb.idle(3)
        await tb.peek(A_IST)
        await tb.finish()
        await tb.write(A_IST, 0)
        await tb.idle(2)
    # polling: TIMEOUT and DONE (match) clear races
    await tb.write(A_PCFG, pcfg(0, 1, 1, 0))
    for mis in (0, 1):
        tb.miso_mode = mis
        for d in range(29, 38):
            await tb.write(A_CMD, cmdw(0x05, 0, 0, 0, 1))
            await tb.idle(d)
            await tb.write(A_IST, 5)
            await tb.idle(3)
            await tb.peek(A_IST)
            await tb.finish()
    tb.miso_mode = None
    await tb.write(A_IST, 5)
    # ABORTED clear race
    await tb.write(A_CST, cst(0, 3, 0))
    for d in range(0, 6):
        await tb.write(A_CMD, cmdw(0x70, 0, 0, 0, 0))
        await tb.idle(2)
        await tb.write(A_CTRL, 0x401)
        await tb.idle(d)
        await tb.write(A_ERR, 0x10)
        await tb.idle(4)
        await tb.peek(A_ERR)
        await tb.finish()
    # INTEN changes and IRQ timing
    for v in (0, 2, 0, 7, 1, 4, 2):
        await tb.write(A_IEN, v)
        await tb.idle(2)
    await tb.write(A_ERR, 0x1F)
    await tb.idle(3)


@cocotb.test()
async def t13_config_change_midframe(dut):
    tb = await start(dut, 143)
    rng = tb.rng
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 1)
    await tb.write(A_CST, cst(0, 0, 2))
    await tb.write(A_LEN, 1)
    ctrl = 1
    for it in range(70):
        d = rng.randint(0, 9) if it % 2 else rng.randint(0, 45)
        await tb.write(A_CMD, cmdw(rng.getrandbits(8), rng.choice([0, 0, 1]), rng.choice([0, 1]), 0, 0))
        await tb.idle(d)
        k = rng.randint(0, 7)
        if k == 0:
            await tb.write(A_DIV, rng.randint(0, 3))
        elif k == 1:
            await tb.write(A_CST, cst(rng.randint(0, 3), rng.randint(0, 3), rng.randint(0, 4)))
        elif k in (2, 3, 4):
            ctrl = 1 | (rng.getrandbits(2) << 1)
            await tb.write(A_CTRL, ctrl)
        elif k == 5:
            await tb.write(A_ADDR, rng.getrandbits(32))
        elif k == 6:
            await tb.write(A_LEN, rng.randint(0, 2))
        else:
            await tb.write(A_CMD, cmdw(rng.getrandbits(8), 2, 3, 1, 0, go=0))
        await tb.finish(limit=1500, extra=0)
        if it % 3 == 0:
            await tb.drain(0)
    await tb.write(A_CTRL, 0x701)
    await tb.idle(3)


@cocotb.test()
async def t14_async_reset(dut):
    tb = await start(dut, 154)
    for k in (5, 24, 41, 60, 90):
        await tb.write(A_IEN, 2)
        await tb.read(A_RX)
        await tb.write(A_CTRL, 3)
        await tb.write(A_DIV, 0)
        await tb.write(A_PCFG, pcfg(3, 1, 9, 0x1234))
        await tb.write(A_ADDR, 0xFFFFFFFF)
        await tb.write(A_LEN, 3)
        for b in (0xFF, 0xA5, 0xFF):
            await tb.write(A_TX, b)
        await tb.write(A_CMD, cmdw(0xFF, 1, 0, 1, 0))
        await tb.idle(k)
        await tb.areset()
        for a in range(0, 0x40, 4):
            await tb.peek(a)
        await tb.idle(2)
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 1)
    await tb.write(A_LEN, 2)
    await tb.write(A_CMD, cmdw(0x9F, 0, 0, 0, 0))
    await tb.finish()
    await tb.drain(1)
    await tb.idle(3)


async def stress(dut, seed, nops):
    tb = await start(dut, seed)
    rng = tb.rng
    await tb.write(A_CTRL, 1)
    await tb.write(A_DIV, 0)
    await tb.write(A_IEN, 7)
    for _ in range(nops):
        r = rng.random()
        if r < 0.16:
            await tb.idle(rng.randint(1, 12))
        elif r < 0.32:
            await tb.write(A_TX, rng.getrandbits(8))
        elif r < 0.49:
            await tb.read(A_RX)
        elif r < 0.63:
            if tb.m.busy and rng.random() < 0.75:
                await tb.idle(rng.randint(1, 20))
            else:
                am = rng.choice([0, 0, 0, 1, 2, 3]) if rng.random() < 0.3 else rng.choice([0, 0, 1, 2])
                w = cmdw(rng.getrandbits(8), am, rng.choice([0, 0, 1, 3]), rng.getrandbits(1),
                         1 if rng.random() < 0.25 else 0)
                w |= rng.getrandbits(13) << 18
                w |= rng.getrandbits(2) << 10
                await tb.write(A_CMD, w)
        elif r < 0.67:
            await tb.write(A_LEN, rng.choice([0, 1, 2, 3, 5, 9, 12]))
        elif r < 0.70:
            await tb.write(A_ADDR, rng.getrandbits(32))
        elif r < 0.74:
            await tb.write(A_DIV, rng.choice([0, 0, 0, 1, 2, 3]))
        elif r < 0.78:
            await tb.write(A_CST, cst(rng.randint(0, 3), rng.randint(0, 3), rng.randint(0, 4)))
        elif r < 0.84:
            w = (1 if rng.random() < 0.9 else 0) | (rng.getrandbits(2) << 1)
            x = rng.random()
            if x < 0.25:
                w |= 0x400
            elif x < 0.35:
                w |= 0x100
            elif x < 0.45:
                w |= 0x200
            await tb.write(A_CTRL, w)
        elif r < 0.88:
            await tb.write(A_PCFG, pcfg(rng.randint(0, 7), rng.getrandbits(1), rng.randint(0, 3), rng.randint(0, 25)))
        elif r < 0.90:
            await tb.write(A_IEN, rng.getrandbits(3))
        elif r < 0.94:
            await tb.write(A_IST, rng.getrandbits(3))
        elif r < 0.97:
            await tb.write(A_ERR, rng.getrandbits(5))
        else:
            await tb.read(rng.choice([A_CTRL, A_DIV, A_CST, A_CMD, A_ADDR, A_LEN, A_TX, A_STAT, A_PCFG,
                                      A_PSTAT, A_IEN, A_IST, A_ERR, A_ID, 0x3C]))
    await tb.write(A_CTRL, 0x401)
    await tb.finish(limit=500)
    await tb.idle(5)


@cocotb.test()
async def t15_stress_a(dut):
    await stress(dut, 1501, 1300)


@cocotb.test()
async def t16_stress_b(dut):
    await stress(dut, 1602, 1300)


@cocotb.test()
async def t17_long_read(dut):
    tb = await start(dut, 170)
    rng = tb.rng
    await tb.write(A_IEN, 1)
    await tb.write(A_CTRL, 5)
    await tb.write(A_DIV, 0)
    await tb.write(A_CST, cst(0, 0, 0))
    await tb.write(A_LEN, 260)
    await tb.write(A_CMD, cmdw(0x0B, 0, 0, 0, 0))
    k = 0
    while tb.m.busy and k < 6000:
        k += 1
        if len(tb.m.rx) > 0 and rng.random() < 0.6:
            await tb.read(A_RX)
        else:
            await tb.idle(1)
    await tb.finish(limit=50)
    await tb.drain(0)
    await tb.peek(A_STAT)
    await tb.idle(3)


@cocotb.test()
async def t18_slow_clock(dut):
    tb = await start(dut, 180)
    await tb.write(A_IEN, 7)
    await tb.write(A_CTRL, 3)
    await tb.write(A_DIV, 255)
    await tb.write(A_CST, cst(0, 0, 0))
    await tb.write(A_LEN, 0)
    await tb.write(A_CMD, cmdw(0xA5, 0, 0, 0, 0))
    await tb.idle(20)
    await tb.write(A_DIV, 0)
    await tb.finish(limit=6000, extra=0)
    await tb.write(A_CMD, cmdw(0x5A, 0, 0, 0, 0))
    await tb.finish(limit=1000)
    await tb.idle(4)
