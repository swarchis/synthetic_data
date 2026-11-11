from random import Random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly

CLK_NS = 10

A_CTRL = 0x00
A_CLKDIV = 0x04
A_CSTIME = 0x08
A_CMD = 0x0C
A_ADDR = 0x10
A_LEN = 0x14
A_TX = 0x18
A_RX = 0x1C
A_STATUS = 0x20
A_PCFG = 0x24
A_PSTAT = 0x28
A_INTEN = 0x2C
A_INTSTAT = 0x30
A_ERR = 0x34
A_ID = 0x38
ID_VAL = 0x53460102

MON = [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28,
       0x2C, 0x30, 0x34, 0x38, 0x3C, 0x40, 0x7FC, 0xFFC]

IDLE, WAIT, SETUP, CELL, PAUSE, HOLD = 0, 1, 2, 3, 4, 5


# ---------------------------------------------------------------------------
# Reference model
# ---------------------------------------------------------------------------
class Model:
    def reset(self):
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
        self.dirb = 0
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
        self.tmo = 0
        self.err = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.busy = 0
        self.stall = 0
        self.dcount = 0
        self.sck = 0
        self.cs = 1
        self.mosi = 0
        self.s1 = 0
        self.s2 = 0
        self.state = IDLE
        self.last_r = None
        self.last_d = 0
        self.fall_at = 0
        self.stall_unknown = False
        self.c_op = 0
        self.c_am = 0
        self.c_dm = 0
        self.c_dir = 0
        self.c_poll = 0
        self.c_addr = 0
        self.c_len = 0
        self.c_bit = 0
        self.c_pol = 0
        self.c_max = 0
        self.c_int = 0
        self.f_t = 1
        self.f_css = 0
        self.f_csh = 0
        self.f_csd = 0
        self.f_mode = 0
        self.f_late = 0
        self.abits = 0
        self.n_pre = 8
        self.ncells = 8
        self.hp = 0
        self.cnt = 0
        self.half = 0
        self.cell = 0
        self.sh = 0
        self.cur = 0
        self.aborted = False
        self.p_rxpop = False
        self.p_rxclr = False
        self.p_push = None
        self.p_pop = False
        self.s_err = 0
        self.s_done = 0
        self.s_tmo = 0

    def status(self):
        t = len(self.tx)
        r = len(self.rx)
        v = self.busy | (self.stall << 1)
        v |= (1 if t == 8 else 0) << 2
        v |= (1 if t == 0 else 0) << 3
        v |= (1 if r == 8 else 0) << 4
        v |= (1 if r == 0 else 0) << 5
        v |= (t << 8) | (r << 12) | (self.dcount << 16)
        return v

    def prdata(self, paddr):
        i = (paddr >> 2) & 0x3FF
        if i == 0:
            return self.en | (self.mode << 1) | (self.late << 2)
        if i == 1:
            return self.div
        if i == 2:
            return self.css | (self.csh << 8) | (self.csd << 16)
        if i == 3:
            return (self.opcode | (self.amode << 8) | (self.dummy << 12)
                    | (self.dirb << 16) | (self.poll << 17))
        if i == 4:
            return self.addr
        if i == 5:
            return self.length
        if i == 6:
            return 0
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
            return ID_VAL
        return 0

    def rx_after(self):
        n = list(self.rx)
        if self.p_rxpop and len(self.rx) > 0:
            n.pop(0)
        if self.p_push is not None and len(self.rx) < 8:
            n.append(self.p_push)
        if self.p_rxclr:
            n = []
        return n

    def cell_bit(self, i):
        if i < 8:
            return (self.c_op >> (7 - i)) & 1
        i -= 8
        ab = self.abits
        if i < ab:
            return (self.c_addr >> (ab - 1 - i)) & 1
        i -= ab
        if i < self.c_dm:
            return 0
        i -= self.c_dm
        if self.c_poll or not self.c_dir:
            return 0
        return (self.cur >> (7 - (i % 8))) & 1

    def start_cell(self, i):
        self.state = CELL
        self.half = 0
        self.cell = i
        self.sck = 0
        self.mosi = self.cell_bit(i)

    def end_cmd(self):
        self.busy = 0
        self.state = IDLE

    def end_byte(self):
        self.dcount = (self.dcount + 1) & 0xFFFF
        if self.c_poll:
            self.last = self.sh
            self.count = (self.count + 1) & 0xFF
        elif not self.c_dir:
            self.p_push = self.sh

    def decide(self, nx):
        if self.c_poll:
            ok = True
        elif self.c_dir:
            ok = len(self.tx) > 0
            if ok:
                self.p_pop = True
                self.cur = self.tx[0]
        else:
            ok = len(self.rx_after()) < 8
        if ok:
            self.stall = 0
            self.start_cell(nx)
        else:
            self.state = PAUSE
            self.cell = nx
            self.stall = 1
            self.sck = self.f_mode

    def begin_frame(self):
        self.cs = 0
        self.f_t = self.div + 1
        self.f_css = self.css
        self.f_csh = self.csh
        self.f_csd = self.csd
        self.f_mode = self.mode
        self.f_late = self.late
        if self.c_am == 1:
            self.abits = 24
        elif self.c_am == 2:
            self.abits = 32
        else:
            self.abits = 0
        self.n_pre = 8 + self.abits + self.c_dm
        nb = 1 if self.c_poll else self.c_len
        self.ncells = self.n_pre + 8 * nb
        self.state = SETUP
        self.hp = self.f_css + 1
        self.cnt = 0
        self.aborted = False
        self.stall_unknown = False

    def rise(self, e, pre_mode):
        self.cs = 1
        self.sck = pre_mode
        self.mosi = 0
        self.stall = 0
        self.last_r = e
        self.last_d = (self.f_csd + 1) * self.f_t
        if self.aborted:
            self.end_cmd()
            self.s_err |= 0x10
        elif not self.c_poll:
            self.end_cmd()
            self.s_done = 1
        elif ((self.last >> self.c_bit) & 1) == self.c_pol:
            self.end_cmd()
            self.s_done = 1
        elif self.c_max != 0 and self.count == self.c_max:
            self.end_cmd()
            self.s_tmo = 1
        else:
            self.state = WAIT
            self.fall_at = e + max(self.last_d, self.c_int)

    def engine(self, e, abort, pre_mode, smp):
        st = self.state
        if st == IDLE:
            self.sck = pre_mode
            return
        if st == WAIT:
            self.sck = pre_mode
            if abort:
                self.end_cmd()
                self.s_err |= 0x10
            elif e >= self.fall_at:
                self.begin_frame()
            return
        if abort and st != HOLD:
            if self.stall:
                self.stall_unknown = True
            self.stall = 0
            self.state = HOLD
            self.hp = self.f_csh + 1
            self.cnt = 0
            self.sck = self.f_mode
            self.aborted = True
            return
        if abort:
            self.aborted = True
        self.cnt += 1
        if self.cnt < self.f_t:
            return
        self.cnt = 0
        if st == SETUP:
            self.hp -= 1
            if self.hp == 0:
                self.start_cell(0)
        elif st == CELL:
            if self.half == 0:
                self.half = 1
                self.sck = 1
                if not self.f_late:
                    self.sh = ((self.sh << 1) | smp) & 0xFF
            else:
                if self.f_late:
                    self.sh = ((self.sh << 1) | smp) & 0xFF
                i = self.cell
                if i >= self.n_pre and (i - self.n_pre) % 8 == 7:
                    self.end_byte()
                nx = i + 1
                if nx >= self.ncells:
                    self.state = HOLD
                    self.hp = self.f_csh + 1
                    self.sck = self.f_mode
                elif nx >= self.n_pre and (nx - self.n_pre) % 8 == 0:
                    self.decide(nx)
                else:
                    self.start_cell(nx)
        elif st == PAUSE:
            self.decide(self.cell)
        else:
            self.hp -= 1
            if self.hp == 0:
                self.rise(e, pre_mode)

    def start_cmd(self, e, w):
        self.busy = 1
        self.dcount = 0
        self.count = 0
        self.c_op = w & 0xFF
        self.c_am = (w >> 8) & 3
        self.c_dm = (w >> 12) & 0xF
        self.c_dir = (w >> 16) & 1
        self.c_poll = (w >> 17) & 1
        self.c_addr = self.addr
        self.c_len = self.length
        self.c_bit = self.pbit
        self.c_pol = self.ppol
        self.c_max = self.maxpoll
        self.c_int = self.interval
        self.state = WAIT
        if self.last_r is None:
            self.fall_at = e + 1
        else:
            self.fall_at = max(e + 1, self.last_r + self.last_d)

    def step(self, psel, pen, pwr, paddr, pwdata, miso):
        self.edge += 1
        e = self.edge
        wr = bool(psel and pen and pwr)
        rd = bool(psel and pen and not pwr)
        idx = (paddr >> 2) & 0x3FF
        pre_mode = self.mode
        smp = self.s2
        intstat = self.done | ((1 if self.err else 0) << 1) | (self.tmo << 2)
        irq_n = 1 if (intstat & self.inten) else 0
        ctrl_wr = wr and idx == 0
        abort = ctrl_wr and bool((pwdata >> 10) & 1)
        txclr = ctrl_wr and (bool((pwdata >> 8) & 1) or abort)
        rxclr = ctrl_wr and (bool((pwdata >> 9) & 1) or abort)
        txpush = wr and idx == 6
        rxpop = rd and idx == 7
        self.p_rxpop = rxpop
        self.p_rxclr = rxclr
        self.p_push = None
        self.p_pop = False
        self.s_err = 0
        self.s_done = 0
        self.s_tmo = 0
        busy_pre = self.busy

        self.engine(e, abort, pre_mode, smp)

        if wr and idx == 3 and ((pwdata >> 31) & 1):
            if busy_pre:
                self.s_err |= 4
            elif (not self.en) or ((pwdata >> 8) & 3) == 3:
                self.s_err |= 8
            else:
                self.start_cmd(e, pwdata)

        tx_pre = self.tx
        ntx = list(tx_pre)
        if self.p_pop:
            ntx.pop(0)
        if txpush:
            if len(tx_pre) >= 8:
                self.s_err |= 1
            else:
                ntx.append(pwdata & 0xFF)
        if txclr:
            ntx = []
        if rxpop and len(self.rx) == 0:
            self.s_err |= 2
        nrx = self.rx_after()
        self.tx = ntx
        self.rx = nrx

        if wr:
            if idx == 0:
                self.en = pwdata & 1
                self.mode = (pwdata >> 1) & 1
                self.late = (pwdata >> 2) & 1
            elif idx == 1:
                self.div = pwdata & 0xFF
            elif idx == 2:
                self.css = pwdata & 0xF
                self.csh = (pwdata >> 8) & 0xF
                self.csd = (pwdata >> 16) & 0xF
            elif idx == 3:
                self.opcode = pwdata & 0xFF
                self.amode = (pwdata >> 8) & 3
                self.dummy = (pwdata >> 12) & 0xF
                self.dirb = (pwdata >> 16) & 1
                self.poll = (pwdata >> 17) & 1
            elif idx == 4:
                self.addr = pwdata & 0xFFFFFFFF
            elif idx == 5:
                self.length = pwdata & 0xFFFF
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
                self.err &= (~pwdata) & 0x1F

        self.done |= self.s_done
        self.tmo |= self.s_tmo
        self.err |= self.s_err
        self.irq = irq_n
        self.s2 = self.s1
        self.s1 = miso


# ---------------------------------------------------------------------------
# Cycle driver / checker
# ---------------------------------------------------------------------------
def sval(sig):
    try:
        return int(sig.value)
    except Exception:
        return -1


class Sim:
    def init(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.edge = 0
        self.m.reset()
        self.rng = Random(seed)
        self.ncyc = 0
        self.miso_const = None
        self.drv = {}
        self.sigs = {
            "PSEL": dut.PSEL, "PENABLE": dut.PENABLE, "PWRITE": dut.PWRITE,
            "PADDR": dut.PADDR, "PWDATA": dut.PWDATA, "PRESETn": dut.PRESETn,
            "miso_i": dut.miso_i,
        }

    def put(self, name, val):
        if self.drv.get(name) != val:
            self.sigs[name].value = val
            self.drv[name] = val

    def jit(self, a):
        return (a & 0xFFC) | (self.rng.getrandbits(20) << 12) | self.rng.randrange(4)

    def mon_addr(self):
        rng = self.rng
        if rng.random() < 0.35:
            a = A_STATUS
        else:
            a = rng.choice(MON)
        if rng.random() < 0.3:
            a = self.jit(a)
        return a

    def check(self, addr):
        d = self.dut
        m = self.m
        exp_pr = m.prdata(addr)
        mask = 0xFFFFFFFF
        if m.stall_unknown and ((addr >> 2) & 0x3FF) == 8:
            mask = 0xFFFFFFFD
        items = (("sck_o", d.sck_o, m.sck), ("cs_n_o", d.cs_n_o, m.cs),
                 ("mosi_o", d.mosi_o, m.mosi), ("IRQ", d.IRQ, m.irq),
                 ("PREADY", d.PREADY, 1))
        for name, sig, ev in items:
            got = sval(sig)
            if got != ev:
                raise AssertionError(
                    f"cycle {self.ncyc}: {name} = {got}, expected {ev} "
                    f"(model state {m.state}, edge {m.edge})")
        got = sval(d.PRDATA)
        if got < 0 or (got & mask) != (exp_pr & mask):
            raise AssertionError(
                f"cycle {self.ncyc}: PRDATA at addr {hex(addr)} = {hex(got) if got >= 0 else 'X'}, "
                f"expected {hex(exp_pr)} (model state {m.state}, edge {m.edge})")

    async def cycle(self, psel=0, pen=0, pwr=0, addr=None, data=None, rst=1, check=True):
        rng = self.rng
        await FallingEdge(self.dut.PCLK)
        if addr is None:
            addr = self.mon_addr()
        elif rng.random() < 0.4:
            addr = self.jit(addr)
        if data is None:
            data = rng.getrandbits(32)
        if not psel:
            pen = rng.getrandbits(1)
            pwr = rng.getrandbits(1)
        if self.miso_const is None:
            miso = rng.getrandbits(1)
        else:
            miso = self.miso_const
        self.put("PSEL", psel)
        self.put("PENABLE", pen)
        self.put("PWRITE", pwr)
        self.put("PADDR", addr)
        self.put("PWDATA", data)
        self.put("miso_i", miso)
        self.put("PRESETn", 1 if rst else 0)
        if not rst:
            self.m.reset()
        await ReadOnly()
        if check:
            self.check(addr)
        if rst:
            self.m.step(psel, pen, pwr, addr, data, miso)
        self.ncyc += 1

    async def write(self, addr, data, fast=False):
        if not fast:
            await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def read(self, addr, fast=False):
        if not fast:
            await self.cycle(1, 0, 0, addr)
        await self.cycle(1, 1, 0, addr)

    async def idle(self, n):
        for _ in range(n):
            await self.cycle()


async def setup(dut, seed):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    s = Sim()
    s.init(dut, seed)
    await s.cycle(rst=0, check=False)
    await s.cycle(rst=0)
    await s.cycle(rst=0)
    return s


def cmdw(op, am=0, dm=0, d=0, poll=0, go=1):
    return (op & 0xFF) | (am << 8) | (dm << 12) | (d << 16) | (poll << 17) | (go << 31)


async def cfg(s, en=1, mode=0, late=0, div=0, css=1, csh=1, csd=0, inten=7):
    await s.write(A_CTRL, en | (mode << 1) | (late << 2))
    await s.write(A_CLKDIV, div)
    await s.write(A_CSTIME, css | (csh << 8) | (csd << 16))
    await s.write(A_INTEN, inten)


async def clear(s):
    await s.write(A_INTSTAT, 5)
    await s.write(A_ERR, 0x1F)


async def run_cmd(s, limit=20000, txq=None, p_tx=0.25, p_rx=0.0):
    m = s.m
    n0 = s.ncyc
    if txq is None:
        txq = []
    while m.busy:
        assert s.ncyc - n0 < limit, "command did not finish in time"
        r = s.rng.random()
        if txq and r < p_tx:
            if len(m.tx) < 8:
                await s.write(A_TX, txq.pop(0), fast=s.rng.random() < 0.3)
            else:
                await s.cycle()
        elif p_rx > 0 and r < p_tx + p_rx and len(m.rx) > 0:
            await s.read(A_RX, fast=s.rng.random() < 0.3)
        else:
            await s.cycle()


async def wait_for(s, cond, limit):
    n = 0
    while not cond(s.m):
        assert n < limit, "timeout waiting for condition"
        await s.cycle()
        n += 1


async def drain(s):
    n = 0
    while s.m.rx:
        assert n < 20
        await s.read(A_RX)
        n += 1


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
@cocotb.test()
async def test_registers(dut):
    s = await setup(dut, 1)
    rng = s.rng
    await s.idle(3)
    for off in range(0, 0x48, 4):
        await s.read(off)
    await s.read(0xFFC)
    await s.read(0x7F0)
    rw = [A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_PCFG, A_INTEN]
    for a in rw:
        for v in (0xFFFFFFFF, 0, rng.getrandbits(32), rng.getrandbits(32)):
            await s.write(a, v)
            await s.read(a)
    for v in (0x7FFFFFFF, 0, rng.getrandbits(31), rng.getrandbits(31)):
        await s.write(A_CMD, v)
        await s.read(A_CMD)
    for v in (0x7, 0x0, 0x5, 0x2, 0xFFFFFFFF, 0x306, 0xFFFFF8F8, 0):
        await s.write(A_CTRL, v)
        await s.read(A_CTRL)
    await s.write(A_INTSTAT, 0xFFFFFFFF)
    await s.write(A_ERR, 0xFFFFFFFF)
    for a in (A_RX, A_STATUS, A_PSTAT, A_ID, 0x3C, 0x80, 0xFFC):
        await s.write(a, rng.getrandbits(32))
        await s.read(a)
        await s.read(A_STATUS)
    # TX FIFO fill, overflow, clear
    for i in range(10):
        await s.write(A_TX, rng.getrandbits(32), fast=(i % 3 == 0))
        await s.read(A_STATUS)
    await s.read(A_ERR)
    await s.read(A_INTSTAT)
    await s.write(A_ERR, 0x1E)
    await s.read(A_ERR)
    await s.write(A_ERR, 0x01)
    await s.read(A_ERR)
    await s.write(A_CTRL, 0x105)
    await s.read(A_STATUS)
    await s.read(A_CTRL)
    # RX underflow
    await s.read(A_RX)
    await s.read(A_RX, fast=True)
    await s.read(A_ERR)
    await s.write(A_ERR, 0x2)
    # random register writes
    regs = [A_CTRL, A_CLKDIV, A_CSTIME, A_CMD, A_ADDR, A_LEN, A_TX, A_RX, A_STATUS,
            A_PCFG, A_PSTAT, A_INTEN, A_INTSTAT, A_ERR, A_ID, 0x3C, 0x100]
    for _ in range(60):
        a = rng.choice(regs)
        v = rng.getrandbits(32)
        if a == A_CMD:
            v &= 0x7FFFFFFF
        if a == A_CTRL:
            v &= 0xFFFFFFFE
        await s.write(a, v, fast=rng.random() < 0.3)
        if rng.random() < 0.5:
            await s.read(rng.choice(regs))
    for off in range(0, 0x40, 4):
        await s.read(off)


@cocotb.test()
async def test_write_commands(dut):
    s = await setup(dut, 101)
    rng = s.rng
    cfgs = [
        (0, 0, 0, 0, 0, 0, 0, 0, 1),
        (1, 0, 1, 1, 1, 1, 1, 0, 3),
        (0, 1, 2, 2, 3, 0, 2, 3, 2),
        (1, 1, 0, 15, 15, 2, 1, 15, 0),
        (0, 0, 3, 0, 0, 15, 2, 0, 8),
        (1, 0, 0, 3, 2, 1, 0, 2, 12),
        (0, 0, 0, 0, 0, 0, 2, 1, 5),
    ]
    for (mode, late, div, css, csh, csd, am, dm, ln) in cfgs:
        await cfg(s, 1, mode, late, div, css, csh, csd)
        await s.write(A_ADDR, rng.getrandbits(32))
        await s.write(A_LEN, ln)
        data = [rng.getrandbits(8) for _ in range(ln)]
        pre = min(ln, 8)
        for b in data[:pre]:
            await s.write(A_TX, b)
        await s.write(A_CMD, cmdw(rng.getrandbits(8), am, dm, 1))
        await run_cmd(s, 20000, txq=data[pre:], p_tx=0.2)
        await s.read(A_STATUS)
        await s.read(A_INTSTAT)
        await s.read(A_PSTAT)
        await s.idle(2)
        await clear(s)
        await s.idle(2)


@cocotb.test()
async def test_read_commands(dut):
    s = await setup(dut, 202)
    rng = s.rng
    cfgs = [
        (0, 0, 0, 0, 0, 0, 0, 0, 1),
        (0, 1, 0, 1, 1, 1, 1, 8, 4),
        (1, 0, 1, 0, 2, 0, 2, 0, 3),
        (1, 1, 2, 2, 0, 3, 1, 1, 2),
        (0, 0, 1, 1, 1, 0, 0, 0, 0),
        (0, 1, 0, 0, 0, 0, 0, 0, 20),
        (1, 1, 0, 1, 1, 2, 2, 15, 6),
    ]
    for (mode, late, div, css, csh, csd, am, dm, ln) in cfgs:
        await cfg(s, 1, mode, late, div, css, csh, csd)
        await s.write(A_ADDR, rng.getrandbits(32))
        await s.write(A_LEN, ln)
        await s.write(A_CMD, cmdw(rng.getrandbits(8), am, dm, 0))
        await run_cmd(s, 20000, p_rx=0.25)
        await s.read(A_STATUS)
        await s.read(A_INTSTAT)
        await drain(s)
        await s.read(A_RX)
        await s.read(A_ERR)
        await clear(s)
        await s.idle(2)


@cocotb.test()
async def test_rx_backpressure(dut):
    s = await setup(dut, 303)
    await cfg(s, 1, 0, 0, div=0, css=0, csh=0, csd=0)
    await s.write(A_ADDR, 0x00ABCDEF)
    await s.write(A_LEN, 12)
    await s.write(A_CMD, cmdw(0x03, 1, 0, 0))
    await wait_for(s, lambda m: m.stall == 1, 2000)
    await s.idle(10)
    await s.read(A_RX)
    await wait_for(s, lambda m: m.stall == 0, 50)
    await wait_for(s, lambda m: m.stall == 1, 300)
    await s.idle(5)
    for i in range(3):
        await s.read(A_RX, fast=True)
        await s.idle(i)
    await run_cmd(s, 3000, p_rx=0.1)
    await drain(s)
    await clear(s)
    # RXCLR during stall
    await cfg(s, 1, 1, 1, div=1, css=1, csh=0, csd=1)
    await s.write(A_LEN, 11)
    await s.write(A_CMD, cmdw(0x0B, 0, 8, 0))
    await wait_for(s, lambda m: m.stall == 1, 3000)
    await s.idle(7)
    await s.write(A_CTRL, 0x207)
    await run_cmd(s, 3000, p_rx=0.05)
    await drain(s)
    await clear(s)
    # slow reader, T = 3
    await cfg(s, 1, 0, 1, div=2, css=0, csh=1, csd=0)
    await s.write(A_LEN, 14)
    await s.write(A_CMD, cmdw(0x3B, 2, 1, 0))
    await run_cmd(s, 8000, p_rx=0.03)
    await drain(s)
    await clear(s)


@cocotb.test()
async def test_tx_underflow_overflow(dut):
    s = await setup(dut, 404)
    rng = s.rng
    await cfg(s, 1, 1, 0, div=1, css=2, csh=1, csd=1)
    await s.write(A_ADDR, 0x123456)
    await s.write(A_LEN, 4)
    await s.write(A_TX, 0xA5)
    await s.write(A_CMD, cmdw(0x02, 1, 0, 1))
    await wait_for(s, lambda m: m.stall == 1, 2000)
    await s.idle(9)
    await s.write(A_TX, 0x3C)
    await wait_for(s, lambda m: m.stall == 0, 50)
    await wait_for(s, lambda m: m.stall == 1, 200)
    await s.idle(4)
    await s.write(A_TX, 0x01)
    await s.write(A_TX, 0x80, fast=True)
    await run_cmd(s, 3000)
    await clear(s)
    # overflow
    for i in range(10):
        await s.write(A_TX, rng.getrandbits(8), fast=(i % 2 == 0))
    await s.read(A_STATUS)
    await s.read(A_ERR)
    await s.write(A_CTRL, 0x101)
    await s.read(A_STATUS)
    await clear(s)
    # TXCLR in the middle of a long write
    await cfg(s, 1, 0, 0, div=0, css=0, csh=0, csd=0)
    await s.write(A_LEN, 10)
    for i in range(8):
        await s.write(A_TX, rng.getrandbits(8))
    await s.write(A_CMD, cmdw(0x12, 0, 0, 1))
    await s.idle(40)
    await s.write(A_CTRL, 0x101)
    await run_cmd(s, 5000, txq=[rng.getrandbits(8) for _ in range(12)], p_tx=0.1)
    await clear(s)
    # writes pushed while engine pops
    await s.write(A_LEN, 6)
    await s.write(A_CMD, cmdw(0x32, 0, 0, 1))
    await run_cmd(s, 5000, txq=[rng.getrandbits(8) for _ in range(6)], p_tx=0.5)
    await clear(s)


async def poll_run(s, bit, pol, maxpoll, interval, am=0, dm=0, miso=None, limit=20000):
    s.miso_const = miso
    await s.write(A_PCFG, bit | (pol << 3) | (maxpoll << 8) | (interval << 16))
    await s.write(A_ADDR, s.rng.getrandbits(32))
    await s.write(A_CMD, cmdw(0x05, am, dm, s.rng.getrandbits(1), 1))
    await run_cmd(s, limit)
    await s.read(A_PSTAT)
    await s.read(A_INTSTAT)
    await s.read(A_STATUS)
    await s.idle(2)
    await clear(s)
    s.miso_const = None


@cocotb.test()
async def test_poll(dut):
    s = await setup(dut, 505)
    await cfg(s, 1, 0, 0, div=0, css=0, csh=0, csd=1)
    await poll_run(s, 3, 0, 0, 5, miso=0)
    await poll_run(s, 5, 1, 3, 2, miso=0)
    await poll_run(s, 0, 1, 2, 40, miso=0)
    await cfg(s, 1, 1, 1, div=1, css=1, csh=2, csd=0)
    await poll_run(s, 7, 1, 0, 3, am=1, dm=2, miso=1)
    await poll_run(s, 6, 0, 1, 3, am=2, dm=0, miso=1)
    await cfg(s, 1, 0, 1, div=0, css=0, csh=0, csd=0)
    for _ in range(4):
        await poll_run(s, s.rng.randrange(8), s.rng.randrange(2), 0, s.rng.randrange(12))
    for _ in range(3):
        await poll_run(s, s.rng.randrange(8), s.rng.randrange(2), 4, s.rng.randrange(6))
    await cfg(s, 1, 0, 0, div=2, css=3, csh=1, csd=5)
    await poll_run(s, 2, 1, 3, 3, miso=0)
    # TX data present: poll must not use it
    for i in range(3):
        await s.write(A_TX, 0x40 + i)
    await poll_run(s, 1, 1, 2, 0, miso=0)
    await s.write(A_CTRL, 0x101)
    # POLLCFG write during polling has no effect on the running command
    await cfg(s, 1, 0, 0, div=0, css=0, csh=0, csd=0)
    s.miso_const = 0
    await s.write(A_PCFG, 0 | (1 << 3) | (3 << 8) | (6 << 16))
    await s.write(A_CMD, cmdw(0x05, 0, 0, 0, 1))
    await s.idle(10)
    await s.write(A_PCFG, 0 | (0 << 3) | (1 << 8) | (1 << 16))
    await s.write(A_CMD, cmdw(0x06, 0, 0, 0, 1))
    await run_cmd(s, 3000)
    await s.read(A_PSTAT)
    await clear(s)
    s.miso_const = None


async def abort_sweep(s, ctrl, cmd, ks, pre_tx=0):
    for k in ks:
        for _ in range(pre_tx):
            await s.write(A_TX, s.rng.getrandbits(8))
        await s.write(A_CMD, cmd)
        await s.idle(k)
        await s.write(A_CTRL, ctrl | 0x400, fast=True)
        await run_cmd(s, 5000)
        await s.idle(s.rng.randrange(3))
        await clear(s)


@cocotb.test()
async def test_abort(dut):
    s = await setup(dut, 606)
    # abort while idle with FIFO content
    await cfg(s, 1, 0, 0, div=0, css=1, csh=1, csd=15)
    for i in range(3):
        await s.write(A_TX, i + 1)
    await s.write(A_CTRL, 0x401)
    await s.read(A_ERR)
    # opcode-only write, sweep across whole frame incl. waiting and rise edge
    await s.write(A_LEN, 0)
    await abort_sweep(s, 0x1, cmdw(0x9F, 0, 0, 1), range(0, 26))
    # read with RX backpressure
    await cfg(s, 1, 1, 0, div=0, css=0, csh=2, csd=1)
    await s.write(A_LEN, 10)
    await abort_sweep(s, 0x3, cmdw(0x03, 0, 0, 0), range(0, 171, 7))
    # write with TX underflow, T = 2
    await cfg(s, 1, 0, 1, div=1, css=1, csh=1, csd=0)
    await s.write(A_LEN, 3)
    await abort_sweep(s, 0x5, cmdw(0x02, 0, 0, 1), range(0, 90, 3), pre_tx=1)
    # polling that never matches
    await cfg(s, 1, 0, 0, div=0, css=0, csh=1, csd=0)
    s.miso_const = 0
    await s.write(A_PCFG, 2 | (1 << 3) | (0 << 8) | (6 << 16))
    await abort_sweep(s, 0x1, cmdw(0x05, 0, 1, 0, 1), range(0, 80, 3))
    s.miso_const = None


@cocotb.test()
async def test_errors_irq(dut):
    s = await setup(dut, 707)
    await s.write(A_INTEN, 0)
    await s.write(A_CMD, cmdw(0x9F))
    await s.idle(2)
    await s.write(A_INTEN, 2)
    await s.idle(3)
    await s.write(A_ERR, 0x17)
    await s.write(A_INTSTAT, 0x2)
    await s.idle(2)
    await s.write(A_ERR, 0x08)
    await s.idle(2)
    await s.write(A_CTRL, 1)
    await s.write(A_CMD, cmdw(0x9F, 3))
    await s.idle(2)
    await clear(s)
    # CMDBUSY and writes during a running command
    await cfg(s, 1, 0, 0, div=3, css=1, csh=1, csd=2, inten=7)
    await s.write(A_LEN, 3)
    await s.write(A_ADDR, 0xDEADBEEF)
    await s.write(A_CMD, cmdw(0x03, 1, 0, 0))
    await s.idle(5)
    await s.write(A_CMD, cmdw(0x0B, 2, 4, 1))
    await s.write(A_ADDR, 0x12345678)
    await s.write(A_LEN, 7)
    await s.write(A_CMD, cmdw(0x11, 3, 0, 0, 0, 0))
    await s.write(A_CTRL, 0x6)
    await s.write(A_INTEN, 1)
    await run_cmd(s, 5000, p_rx=0.05)
    await s.idle(4)
    await drain(s)
    await s.read(A_RX)
    await s.write(A_INTEN, 5)
    await s.write(A_INTSTAT, 4)
    await s.idle(2)
    await s.write(A_INTSTAT, 1)
    await s.idle(2)
    await s.write(A_INTEN, 2)
    await s.idle(2)
    await s.write(A_ERR, 0x0)
    await s.write(A_ERR, 0x1B)
    await s.idle(2)
    await s.write(A_ERR, 0x04)
    await s.idle(2)
    await s.write(A_INTEN, 0)
    # timeout interrupt
    await cfg(s, 1, 0, 0, div=0, css=0, csh=0, csd=0, inten=4)
    s.miso_const = 1
    await s.write(A_PCFG, 4 | (0 << 3) | (2 << 8) | (3 << 16))
    await s.write(A_CMD, cmdw(0x05, 0, 0, 0, 1))
    await run_cmd(s, 2000)
    await s.idle(3)
    await s.write(A_INTSTAT, 4)
    await s.idle(3)
    s.miso_const = None


@cocotb.test()
async def test_timing_extremes(dut):
    s = await setup(dut, 808)
    await cfg(s, 1, 0, 0, div=255, css=0, csh=0, csd=0)
    await s.write(A_LEN, 0)
    await s.write(A_CMD, cmdw(0xC3, 0, 0, 1))
    await run_cmd(s, 8000)
    await clear(s)
    await cfg(s, 1, 1, 0, div=2, css=15, csh=15, csd=15)
    await s.write(A_ADDR, 0x89ABCDEF)
    await s.write(A_LEN, 2)
    await s.write(A_CMD, cmdw(0x6B, 2, 15, 0))
    await run_cmd(s, 8000, p_rx=0.05)
    await drain(s)
    await clear(s)
    await cfg(s, 1, 1, 1, div=0, css=0, csh=0, csd=15)
    await s.write(A_LEN, 3)
    for b in (0xF0, 0x0F, 0x96):
        await s.write(A_TX, b)
    await s.write(A_CMD, cmdw(0x12, 2, 15, 1))
    await run_cmd(s, 8000)
    await s.write(A_CMD, cmdw(0x9F, 1, 0, 0))
    await run_cmd(s, 8000, p_rx=0.2)
    await drain(s)
    await clear(s)


@cocotb.test()
async def test_capture_and_mode(dut):
    s = await setup(dut, 909)
    await cfg(s, 1, 0, 0, div=1, css=0, csh=0, csd=15)
    for v in (3, 1, 7, 1, 3, 1):
        await s.write(A_CTRL, v)
        await s.idle(2)
    await s.write(A_LEN, 1)
    await s.write(A_TX, 0x81)
    await s.write(A_CMD, cmdw(0x55, 0, 0, 1))
    await s.write(A_CLKDIV, 0, fast=True)
    await s.write(A_CTRL, 3)
    await s.write(A_CSTIME, 0x000F0303)
    await s.write(A_CTRL, 7)
    await run_cmd(s, 3000)
    await s.write(A_TX, 0x7E)
    await s.write(A_CMD, cmdw(0xAA, 0, 0, 1))
    await s.write(A_CTRL, 1, fast=True)
    await s.write(A_CSTIME, 0x00010000)
    await run_cmd(s, 3000)
    await s.write(A_CMD, cmdw(0x0F, 0, 1, 0))
    await s.write(A_CTRL, 5, fast=True)
    await s.write(A_CLKDIV, 2)
    await run_cmd(s, 3000, p_rx=0.2)
    await drain(s)
    await s.idle(60)
    await s.write(A_LEN, 2)
    await s.write(A_CMD, cmdw(0x0F, 1, 0, 0))
    await s.write(A_CTRL, 2, fast=True)
    await run_cmd(s, 3000, p_rx=0.2)
    await drain(s)
    await clear(s)
    await s.write(A_CTRL, 0)
    await s.idle(3)


@cocotb.test()
async def test_async_reset(dut):
    s = await setup(dut, 1111)
    rng = s.rng
    await cfg(s, 1, 1, 1, div=1, css=2, csh=2, csd=4)
    await s.write(A_LEN, 6)
    for _ in range(4):
        await s.write(A_TX, rng.getrandbits(8))
    await s.write(A_CMD, cmdw(0x02, 1, 2, 1))
    await s.idle(60)
    await s.cycle(rst=0)
    await s.cycle(rst=0)
    await s.idle(3)
    for off in range(0, 0x3C, 4):
        await s.read(off)
    await cfg(s, 1, 0, 0, div=0, css=0, csh=0, csd=7)
    await s.write(A_CMD, cmdw(0x9F, 0, 0, 0))
    await run_cmd(s, 2000)
    await s.write(A_PCFG, 0 | (1 << 3) | (8 << 16))
    s.miso_const = 0
    await s.write(A_CMD, cmdw(0x05, 0, 0, 0, 1))
    await s.idle(50)
    await s.cycle(rst=0)
    await s.idle(5)
    s.miso_const = None
    await s.write(A_CTRL, 1)
    await s.write(A_LEN, 2)
    await s.write(A_CMD, cmdw(0x03, 0, 0, 0))
    await run_cmd(s, 2000, p_rx=0.2)
    await drain(s)


async def stress(s, ncyc):
    rng = s.rng
    m = s.m
    await s.write(A_CTRL, 1)
    await s.write(A_CLKDIV, 1)
    await s.write(A_CSTIME, 0x00010101)
    await s.write(A_PCFG, 1 | (1 << 3) | (3 << 8) | (10 << 16))
    await s.write(A_INTEN, 7)
    end = s.ncyc + ncyc
    while s.ncyc < end:
        r = rng.random()
        fast = rng.random() < 0.25
        if r < 0.10:
            if not m.busy:
                if rng.random() < 0.5:
                    await s.write(A_CLKDIV, rng.randrange(4))
                if rng.random() < 0.5:
                    await s.write(A_CSTIME, rng.randrange(4) | (rng.randrange(4) << 8)
                                  | (rng.randrange(4) << 16))
                if rng.random() < 0.5:
                    await s.write(A_LEN, rng.randrange(7))
                if rng.random() < 0.3:
                    await s.write(A_PCFG, rng.randrange(8) | (rng.randrange(2) << 3)
                                  | (rng.randrange(5) << 8) | (rng.randrange(40) << 16))
                if rng.random() < 0.5:
                    await s.write(A_ADDR, rng.getrandbits(32))
            if rng.random() < 0.1:
                am = rng.choice([0, 3])
            else:
                am = rng.choice([0, 1, 2])
            poll = 1 if rng.random() < 0.25 else 0
            await s.write(A_CMD, cmdw(rng.getrandbits(8), am, rng.randrange(4),
                                      rng.randrange(2), poll), fast=fast)
        elif r < 0.30:
            await s.write(A_TX, rng.getrandbits(32), fast=fast)
        elif r < 0.45:
            await s.read(A_RX, fast=fast)
        elif r < 0.50:
            await s.write(rng.choice([A_INTSTAT, A_ERR]), rng.getrandbits(32), fast=fast)
        elif r < 0.52:
            en = 1 if rng.random() < 0.9 else 0
            await s.write(A_CTRL, 0x400 | en | (rng.randrange(4) << 1), fast=fast)
        elif r < 0.55:
            en = 1 if rng.random() < 0.9 else 0
            await s.write(A_CTRL, rng.choice([0x100, 0x200, 0x300]) | en
                          | (rng.randrange(4) << 1), fast=fast)
        elif r < 0.60:
            en = 1 if rng.random() < 0.9 else 0
            await s.write(A_CTRL, en | (rng.randrange(4) << 1), fast=fast)
        elif r < 0.63:
            await s.write(A_INTEN, rng.getrandbits(32), fast=fast)
        elif r < 0.66:
            await s.read(rng.choice(MON), fast=fast)
        elif r < 0.68:
            await s.write(rng.choice([A_CLKDIV, A_CSTIME, A_LEN, A_ADDR]),
                          rng.getrandbits(32) & 0x00030303, fast=fast)
        else:
            await s.idle(rng.randrange(1, 7))
    await s.write(A_CTRL, 0x401)
    await run_cmd(s, 5000)
    await s.idle(5)


@cocotb.test()
async def test_random_stress_a(dut):
    s = await setup(dut, 4242)
    await stress(s, 4000)


@cocotb.test()
async def test_random_stress_b(dut):
    s = await setup(dut, 777)
    await stress(s, 4000)


@cocotb.test()
async def test_random_stress_c(dut):
    s = await setup(dut, 31337)
    await stress(s, 4000)
