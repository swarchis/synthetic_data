import random
from collections import deque
from itertools import product

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

A_CMD = 0x00
A_CFG = 0x04
A_DIV = 0x08
A_LINE = 0x0C
A_STATUS = 0x10
A_INTF = 0x14
A_INTE = 0x18
A_TX = 0x1C
A_RX = 0x20
A_BCNT = 0x24
A_CRC = 0x28
A_RDATA = 0x2C
A_CTRL = 0x30

OP_RESET, OP_BIT, OP_WRITE, OP_READ, OP_TRIP, OP_BLOCK = 1, 2, 3, 4, 5, 6

F_DONE = 0x1
F_PDET = 0x2
F_SDET = 0x4
F_TOUT = 0x8
F_TXUR = 0x10
F_RXOR = 0x20
F_ABRT = 0x40
F_REJ = 0x80
F_TXOVF = 0x100
F_RXUF = 0x200
F_RXNE = 0x400
F_TXE = 0x800

S_BUSY = 0
S_PRES = 1
S_SHORT = 2
S_SBR = 3
S_TSB = 4
S_DIR = 5
S_LINE = 6
S_SPUON = 7
S_RWAIT = 16
S_FSTALL = 17

STD = dict(A=6, B=64, C=60, D=10, E=9, F=55, G=0, H=480, SI=8, I=70, J=410)
OD = dict(A=4, B=30, C=30, D=10, E=4, F=28, G=10, H=280, SI=3, I=34, J=160)

DRV = {"R": (0, 0, 0), "P": (1, 0, 0), "A": (1, 1, 0), "S": (1, 1, 1)}


def toint(sig):
    try:
        return int(sig.value)
    except Exception:
        return -1


def cfgw(v):
    return (v & 0xF) | (((~v) & 0xF) << 4)


def crc_upd(c, b):
    f = (c ^ b) & 1
    c >>= 1
    if f:
        c ^= 0x8C
    return c


def crc_bits(c, bits):
    for b in bits:
        c = crc_upd(c, b)
    return c


def bits_of(v):
    return [(v >> i) & 1 for i in range(8)]


def rd_shift(r, bits):
    for b in bits:
        r = (r >> 1) | (b << 7)
    return r


def slot_params(kind, P):
    if kind == "w1":
        return P["A"], P["A"] + P["E"], P["A"] + P["B"]
    if kind == "rd":
        return P["A"], P["A"] + P["E"], P["A"] + P["E"] + P["F"]
    return P["C"], P["A"] + P["E"], P["C"] + P["D"]


def kinds_write(b):
    return ["w1" if (b >> i) & 1 else "w0" for i in range(8)]


def kinds_block(b):
    return ["rd" if (b >> i) & 1 else "w0" for i in range(8)]


def total_ticks(kinds, P):
    return sum(slot_params(k, P)[2] for k in kinds)


def ticks(X, d0, changes, n):
    """Tick edges after access edge X (count 0 after X). changes: (W, newdiv) used from W+1."""
    res = []
    cnt = 0
    e = X
    while len(res) < n:
        e += 1
        d = d0
        for (w, nd) in changes:
            if w < e:
                d = nd
        if cnt >= d:
            res.append(e)
            cnt = 0
        else:
            cnt += 1
    return res


def plan_events(T, base, kinds, P, apu, spu_last):
    ev = []
    smp = []
    t = base
    n = len(kinds)
    for i, k in enumerate(kinds):
        rel, s, end = slot_params(k, P)
        ev.append((T[t], "P"))
        if spu_last and i == n - 1:
            ev.append((T[t + rel], "S"))
        elif apu:
            ev.append((T[t + rel], "A"))
            ev.append((T[t + rel + 2], "R"))
        else:
            ev.append((T[t + rel], "R"))
        smp.append(T[t + s])
        t += end
    return ev, smp, t


class Env:
    def __init__(self, dut):
        self.dut = dut
        self.edge = 0
        self.trace = {}
        self.resp = deque()
        self.dev_len = 30
        self.line = 1
        self.sched = {}
        self.last = 0

    async def monitor(self):
        dut = self.dut
        prev = False
        low = 0
        while True:
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            self.edge += 1
            e = self.edge
            oe = toint(dut.ow_oe)
            o = toint(dut.ow_o)
            s = toint(dut.spu_o)
            st = None
            if toint(dut.PSEL) == 0 and toint(dut.PADDR) == A_STATUS:
                st = toint(dut.PRDATA)
            self.trace[e] = ((oe, o, s), toint(dut.IRQ), st)
            pd = oe == 1 and o == 0
            if pd and not prev and self.resp:
                if self.resp.popleft() == 0:
                    low = self.dev_len
            prev = pd
            await FallingEdge(dut.PCLK)
            if e in self.sched:
                self.line = self.sched.pop(e)
            dut.ow_i.value = 0 if (low > 0 or self.line == 0) else 1
            if low > 0:
                low -= 1

    async def idle(self, n):
        for _ in range(n):
            await FallingEdge(self.dut.PCLK)

    async def until(self, e):
        for _ in range(200000):
            if self.edge >= e:
                return
            await FallingEdge(self.dut.PCLK)
        assert False, "until: edge counter stuck"

    async def xfer(self, addr, data, write, at=None):
        d = self.dut
        clk = d.PCLK
        await FallingEdge(clk)
        if at is not None:
            n = 0
            while self.edge < at - 2:
                await FallingEdge(clk)
                n += 1
                assert n < 200000, "xfer: edge counter stuck"
            assert self.edge == at - 2, f"cannot schedule access at edge {at} (now {self.edge})"
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1 if write else 0
        d.PADDR.value = addr
        if write:
            d.PWDATA.value = data
        await FallingEdge(clk)
        d.PENABLE.value = 1
        await ReadOnly()
        v = toint(d.PRDATA)
        await FallingEdge(clk)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = A_STATUS
        self.last = self.edge
        if at is not None:
            assert self.edge == at
        return v

    async def wr(self, addr, data):
        await self.xfer(addr, data, True)
        return self.last

    async def wr_at(self, at, addr, data):
        await self.xfer(addr, data, True, at)
        return self.last

    async def rd(self, addr):
        return await self.xfer(addr, 0, False)

    async def rd_at(self, at, addr):
        return await self.xfer(addr, 0, False, at)

    async def cmd(self, op, data=0):
        return await self.wr(A_CMD, op | ((data & 0xFF) << 8))

    async def wait_end(self, maxc=30000):
        for _ in range(maxc):
            await FallingEdge(self.dut.PCLK)
            st = self.trace[self.edge][2]
            if st is not None and st >= 0 and (st & 1) == 0:
                return self.edge
        assert False, "timeout waiting for the command to end"

    def st(self, e):
        v = self.trace[e][2]
        assert v is not None and v >= 0, f"no valid STATUS sample at edge {e}"
        return v

    def sb(self, e, b):
        return (self.st(e) >> b) & 1

    def txlvl(self, e):
        return (self.st(e) >> 8) & 7

    def rxlvl(self, e):
        return (self.st(e) >> 12) & 7

    def irq(self, e):
        return self.trace[e][1]

    def drv(self, e):
        return self.trace[e][0]

    def check_drive(self, lo, hi, ev, init="R", what=""):
        evs = sorted(ev, key=lambda x: x[0])
        for e in range(lo, hi + 1):
            exp = init
            for (ee, d) in evs:
                if ee <= e:
                    exp = d
                else:
                    break
            got = self.trace[e][0]
            assert got == DRV[exp], f"{what}: drive at edge +{e - lo}: got {got}, expected {exp}"

    def check_bit_range(self, lo, hi, b, fn, what=""):
        for e in range(lo, hi + 1):
            v = self.trace[e][2]
            if v is None:
                continue
            assert v >= 0, f"{what}: unresolved STATUS at edge {e}"
            exp = fn(e)
            got = (v >> b) & 1
            assert got == exp, f"{what}: STATUS bit {b} at edge {e} (+{e - lo}): got {got}, expected {exp}"

    def check_change(self, e, b, before, after, what=""):
        assert self.sb(e - 1, b) == before, f"{what}: bit {b} before edge wrong"
        assert self.sb(e, b) == after, f"{what}: bit {b} at change edge wrong"

    def check_busy(self, X, E):
        self.check_bit_range(X + 1, E + 2, S_BUSY, lambda e: 1 if e < E else 0, "BUSY")

    def check_irq_rise(self, e):
        assert self.irq(e - 1) == 0, f"IRQ rose too early (edge {e - 1})"
        assert self.irq(e) == 1, f"IRQ not 1 at edge {e}"

    async def run(self, op, data, kinds, P, div, apu=False, spu_last=False, tail=4, maxc=30000):
        X = await self.cmd(op, data)
        E = await self.wait_end(maxc)
        T = ticks(X, div, [], total_ticks(kinds, P) + 4)
        ev, smp, end = plan_events(T, 0, kinds, P, apu, spu_last)
        assert E == T[end], f"op {op}: end at +{E - X}, expected +{T[end] - X}"
        await self.idle(tail)
        self.check_drive(X, E + tail - 1, ev, what=f"op {op}")
        self.check_busy(X, E)
        return X, E, T, smp


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = A_STATUS
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def setup(dut, div=0, filt=3, tmo=64, cfg=None, inte=0):
    await start(dut)
    env = Env(dut)
    cocotb.start_soon(env.monitor())
    if div is not None:
        await env.wr(A_DIV, div)
    if filt is not None:
        await env.wr(A_LINE, (tmo << 8) | filt)
    if cfg is not None:
        await env.wr(A_CFG, cfgw(cfg))
    if inte:
        await env.wr(A_INTE, inte)
    await env.wr(A_INTF, 0xFFF)
    await env.idle(2)
    return env


# ---------------------------------------------------------------- registers


@cocotb.test()
async def test_reset_values(dut):
    env = await setup(dut, div=None, filt=None)
    await env.idle(3)
    assert toint(dut.ow_o) == 0 and toint(dut.ow_oe) == 0 and toint(dut.spu_o) == 0
    assert toint(dut.IRQ) == 0
    assert toint(dut.PREADY) == 1
    exp = [
        (A_CMD, 0), (A_CFG, 0), (A_DIV, 0x1863), (A_LINE, 0x4003), (A_STATUS, 0x40),
        (A_INTF, 0x800), (A_INTE, 0), (A_TX, 0), (A_BCNT, 0), (A_CRC, 0), (A_RDATA, 0),
        (A_CTRL, 0), (0x34, 0), (0x38, 0), (0x3C, 0), (0x40, 0), (0x48, 0), (0x1008, 0),
        (0x8010, 0), (0xFFFF0008, 0x1863), (0x0B, 0x1863), (0x12, 0x40), (0x00050C, 0),
        (A_RX, 0),
    ]
    for a, v in exp:
        got = await env.rd(a)
        assert got == v, f"read 0x{a:x}: got 0x{got:x}, expected 0x{v:x}"
    intf = await env.rd(A_INTF)
    assert intf == (0x800 | F_RXUF)


@cocotb.test()
async def test_register_rw(dut):
    env = await setup(dut, div=None, filt=None)
    await env.wr(A_DIV, 0xFFFFFFFF)
    assert await env.rd(A_DIV) == 0xFFFF
    await env.wr(A_DIV, 0x12345678)
    assert await env.rd(A_DIV) == 0x5678
    await env.wr(0x48, 0x1111)
    assert await env.rd(A_DIV) == 0x5678
    await env.wr(0x1008, 0x5555)
    assert await env.rd(A_DIV) == 0x5678
    await env.wr(0xFFFF0008, 0x2222)
    assert await env.rd(A_DIV) == 0x2222
    await env.wr(0x0B, 0x3344)
    assert await env.rd(A_DIV) == 0x3344
    await env.wr(A_LINE, 0xFFFFFFFF)
    assert await env.rd(A_LINE) == 0xFF0F
    await env.wr(A_LINE, 0x0000A5C7)
    assert await env.rd(A_LINE) == 0xA507
    await env.wr(A_BCNT, 0x1AB)
    assert await env.rd(A_BCNT) == 0xAB
    await env.wr(A_CRC, 0x3C5)
    assert await env.rd(A_CRC) == 0xC5
    await env.wr(A_STATUS, 0xFFFFFFFF)
    await env.wr(A_RDATA, 0xFF)
    await env.wr(A_RX, 0x12)
    await env.wr(A_CTRL, 0)
    for a in (0x34, 0x38, 0x3C):
        await env.wr(a, 0xFFFFFFFF)
    assert await env.rd(A_STATUS) == 0x40
    assert await env.rd(A_RDATA) == 0
    assert await env.rd(A_DIV) == 0x3344
    assert await env.rd(A_LINE) == 0xA507
    assert await env.rd(A_BCNT) == 0xAB
    assert await env.rd(A_CRC) == 0xC5
    assert await env.rd(A_CMD) == 0
    assert await env.rd(A_CFG) == 0
    # INTE and IRQ timing
    W = await env.wr(A_INTE, 0xFFFFFFFF)
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.irq(W) == 0 and env.irq(W + 1) == 1
    assert await env.rd(A_INTE) == 0xFFF
    W = await env.wr(A_INTE, 0)
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.irq(W) == 1 and env.irq(W + 1) == 0
    assert await env.rd(A_INTE) == 0
    # INTF clear
    await env.wr(A_INTF, 0xFFFFFFFF)
    assert await env.rd(A_INTF) == 0x800
    # CFG complement check
    await env.wr(A_CFG, 0xFFFFFF5A)
    assert await env.rd(A_CFG) == 0xA
    assert (await env.rd(A_INTF)) & F_REJ == 0
    await env.wr(A_CFG, 0x00)
    assert await env.rd(A_CFG) == 0xA
    assert (await env.rd(A_INTF)) & F_REJ
    await env.wr(A_INTF, F_TXOVF)
    assert (await env.rd(A_INTF)) & F_REJ
    await env.wr(A_INTF, F_REJ)
    assert (await env.rd(A_INTF)) & F_REJ == 0
    await env.wr(A_CFG, 0x0F)
    assert await env.rd(A_CFG) == 0xF
    await env.wr(A_CFG, 0x87)
    assert await env.rd(A_CFG) == 0x7
    await env.wr(A_CFG, 0x97)
    assert await env.rd(A_CFG) == 0x7
    assert (await env.rd(A_INTF)) & F_REJ
    await env.wr(A_CFG, 0xF0)
    assert await env.rd(A_CFG) == 0
    await env.wr(A_CFG, 0x1234F0 | 0x1E)  # [7:4]=F,[3:0]=E? -> not complement
    assert await env.rd(A_CFG) == 0


@cocotb.test()
async def test_fifo_flags(dut):
    env = await setup(dut, div=0, filt=3)
    for i in range(4):
        await env.wr(A_TX, 0x10 + i)
        await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
        assert env.txlvl(env.last + 1) == i + 1
    assert await env.rd(A_TX) == 0
    await env.wr(A_INTF, F_TXE)
    assert (await env.rd(A_INTF)) & F_TXE == 0
    await env.wr(A_INTE, F_TXOVF)
    W = await env.wr(A_TX, 0x99)
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.irq(W) == 0 and env.irq(W + 1) == 1
    assert (await env.rd(A_INTF)) & F_TXOVF
    assert ((await env.rd(A_STATUS)) >> 8) & 7 == 4
    await env.wr(A_CTRL, 0)
    assert ((await env.rd(A_STATUS)) >> 8) & 7 == 4
    await env.wr(A_CTRL, 2)
    assert ((await env.rd(A_STATUS)) >> 8) & 7 == 0
    assert (await env.rd(A_INTF)) & F_TXE
    # idle abort flushes TX, no ABRT
    await env.wr(A_TX, 1)
    await env.wr(A_TX, 2)
    await env.wr(A_INTF, 0xFFF)
    await env.wr(A_CTRL, 1)
    assert ((await env.rd(A_STATUS)) >> 8) & 7 == 0
    assert (await env.rd(A_INTF)) & F_ABRT == 0
    # RX underflow + IRQ timing
    await env.wr(A_INTE, F_RXUF)
    await env.wr(A_INTF, 0xFFF)
    v = await env.rd(A_RX)
    W = env.last
    assert v == 0
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.irq(W) == 0 and env.irq(W + 1) == 1
    W = await env.wr(A_INTF, F_RXUF)
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.irq(W) == 1 and env.irq(W + 1) == 0
    await env.wr(A_INTE, F_TXE)
    W = env.last
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.irq(W) == 0 and env.irq(W + 1) == 1


@cocotb.test()
async def test_filter_line(dut):
    env = await setup(dut, div=0, filt=None)
    for F in [3, 0, 15, 1]:
        await env.wr(A_LINE, (64 << 8) | F)
        for k in [F, F + 1, F + 4]:
            if k == 0:
                continue
            await env.idle(3)
            t = env.edge + 3
            env.sched[t] = 0
            env.sched[t + k] = 1
            span = k + F + 10
            await env.idle(span + 8)

            def fn(e, t=t, k=k, F=F):
                return 0 if (k >= F + 1 and t + F + 3 <= e <= t + k + F + 2) else 1

            env.check_bit_range(t, t + span, S_LINE, fn, f"LINE F={F} k={k}")
    # FILT lowered below the running count
    await env.wr(A_LINE, (64 << 8) | 15)
    await env.idle(3)
    t = env.edge + 3
    env.sched[t] = 0
    env.sched[t + 40] = 1
    W = t + 10
    await env.wr_at(W, A_LINE, (64 << 8) | 0)
    await env.idle(60)
    assert env.sb(W - 2, S_LINE) == 1
    assert env.sb(W + 1, S_LINE) == 0
    assert env.sb(t + 42, S_LINE) == 0
    assert env.sb(t + 43, S_LINE) == 1


# ---------------------------------------------------------------- commands


@cocotb.test()
async def test_bit_standard(dut):
    env = await setup(dut, div=0, filt=3, inte=F_DONE)
    await env.wr(A_CRC, 0x5A)
    await env.wr(A_INTF, 0xFFF)
    X, E, T, smp = await env.run(OP_BIT, 0x01, ["rd"], STD, 0)
    S = T[0]
    assert S == X + 1
    env.check_change(smp[0], S_SBR, 0, 1, "SBR")
    env.check_bit_range(S, E + 3, S_LINE, lambda e: 0 if S + 6 <= e <= S + 11 else 1, "LINE rd")
    env.check_irq_rise(E + 2)
    env.check_bit_range(X + 1, E + 3, S_RWAIT, lambda e: 0, "RWAIT")
    assert await env.rd(A_CMD) == 0x0102
    assert (await env.rd(A_INTF)) & 0x3FF == F_DONE

    await env.wr(A_INTF, 0xFFF)
    X, E, T, smp = await env.run(OP_BIT, 0xFE, ["w0"], STD, 0)
    S = T[0]
    env.check_change(smp[0], S_SBR, 1, 0, "SBR")
    env.check_bit_range(S, E + 3, S_LINE, lambda e: 0 if S + 6 <= e <= S + 65 else 1, "LINE w0")
    env.check_irq_rise(E + 2)
    assert await env.rd(A_CMD) == 0xFE02

    X, E, T, smp = await env.run(OP_BIT, 0x01, ["rd"], STD, 0)
    env.check_change(smp[0], S_SBR, 0, 1, "SBR")
    env.resp.append(0)
    X, E, T, smp = await env.run(OP_BIT, 0x03, ["rd"], STD, 0)
    S = T[0]
    env.check_change(smp[0], S_SBR, 1, 0, "SBR dev0")
    env.check_bit_range(S, E + 3, S_LINE, lambda e: 0 if S + 6 <= e <= S + 35 else 1, "LINE dev")
    assert await env.rd(A_CRC) == 0x5A
    assert await env.rd(A_RDATA) == 0
    st = await env.rd(A_STATUS)
    assert (st >> S_TSB) & 1 == 0 and (st >> S_DIR) & 1 == 0 and (st >> S_PRES) & 1 == 0


@cocotb.test()
async def test_default_divisor(dut):
    env = await setup(dut, div=None, filt=None, inte=F_DONE)
    assert await env.rd(A_DIV) == 0x1863
    X, E, T, smp = await env.run(OP_BIT, 0x01, ["rd"], STD, 99, maxc=9000)
    assert T[0] == X + 100
    env.check_change(smp[0], S_SBR, 0, 1, "SBR")
    env.check_irq_rise(E + 2)


@cocotb.test()
async def test_write_read_crc(dut):
    env = await setup(dut, div=1, filt=3)
    rng = random.Random(11)
    await env.wr(A_CRC, 0)
    crc = 0
    for byte in [0xA6, rng.randrange(256)]:
        X, E, T, smp = await env.run(OP_WRITE, byte, kinds_write(byte), STD, 1)
        assert T[0] == X + 2
        crc = crc_bits(crc, bits_of(byte))
        assert await env.rd(A_RDATA) == byte
        assert await env.rd(A_CRC) == crc
        assert await env.rd(A_CMD) == (byte << 8) | OP_WRITE
    for rb in [0x3C, rng.randrange(256)]:
        env.resp.extend(bits_of(rb))
        X, E, T, smp = await env.run(OP_READ, 0xFF, ["rd"] * 8, STD, 1)
        crc = crc_bits(crc, bits_of(rb))
        assert await env.rd(A_RDATA) == rb
        assert await env.rd(A_CRC) == crc
        assert await env.rd(A_CMD) == 0xFF04
    st = await env.rd(A_STATUS)
    assert (st >> S_SBR) & 7 == 0


@cocotb.test()
async def test_crc_write_wins(dut):
    env = await setup(dut, div=0, filt=3)
    byte = 0xC5
    await env.wr(A_CRC, 0)
    X = await env.cmd(OP_WRITE, byte)
    T = ticks(X, 0, [], 600)
    await env.wr_at(T[15], A_CRC, 0x3C)
    E = await env.wait_end()
    assert E == T[560]
    assert await env.rd(A_CRC) == crc_bits(0x3C, bits_of(byte)[1:])
    assert await env.rd(A_RDATA) == byte
    X = await env.cmd(OP_WRITE, byte)
    T = ticks(X, 0, [], 600)
    await env.wr_at(T[14], A_CRC, 0x3C)
    E = await env.wait_end()
    assert await env.rd(A_CRC) == crc_bits(0x3C, bits_of(byte))


@cocotb.test()
async def test_overdrive(dut):
    env = await setup(dut, div=0x0100, filt=0, cfg=1, inte=F_DONE)
    assert await env.rd(A_CFG) == 1
    await env.wr(A_CRC, 0)
    crc = 0
    X, E, T, smp = await env.run(OP_WRITE, 0x5C, kinds_write(0x5C), OD, 1)
    assert T[0] == X + 2
    crc = crc_bits(crc, bits_of(0x5C))
    assert await env.rd(A_RDATA) == 0x5C
    assert await env.rd(A_CRC) == crc
    env.resp.extend(bits_of(0xB3))
    X, E, T, smp = await env.run(OP_READ, 0, ["rd"] * 8, OD, 1)
    crc = crc_bits(crc, bits_of(0xB3))
    assert await env.rd(A_RDATA) == 0xB3
    assert await env.rd(A_CRC) == crc
    X, E, T, smp = await env.run(OP_BIT, 1, ["rd"], OD, 1)
    env.check_change(smp[0], S_SBR, 0, 1, "SBR")
    X, E, T, smp = await env.run(OP_BIT, 0, ["w0"], OD, 1)
    env.check_change(smp[0], S_SBR, 1, 0, "SBR")
    # overdrive reset with presence
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_RESET)
    T = ticks(X, 1, [], 500)
    rel = T[290]
    env.sched[rel + 10] = 0
    env.sched[rel + 100] = 1
    E = await env.wait_end(3000)
    assert E == T[484], f"OD reset end +{E - X}"
    await env.idle(4)
    env.check_drive(X, E + 3, [(T[10], "P"), (T[290], "R")], what="OD reset")
    env.check_change(T[324], S_PRES, 0, 1, "PRES")
    env.check_bit_range(X + 1, E + 3, S_SHORT, lambda e: 0, "SHORT")
    env.check_busy(X, E)
    assert (await env.rd(A_INTF)) & 0x7 == F_DONE | F_PDET
    # back to standard
    await env.wr(A_CFG, cfgw(0))
    X, E, T, smp = await env.run(OP_BIT, 1, ["rd"], STD, 0)
    assert T[0] == X + 1


@cocotb.test()
async def test_reset_cmd(dut):
    env = await setup(dut, div=0, filt=3, cfg=4, inte=F_PDET)
    X = await env.cmd(OP_RESET, 0xAB)
    T = ticks(X, 0, [], 1000)
    rel = T[480]
    env.sched[rel + 15] = 0
    env.sched[rel + 120] = 1
    E = await env.wait_end(3000)
    assert E == T[960], f"reset end +{E - X}"
    await env.idle(4)
    env.check_drive(X, E + 3, [(T[0], "P"), (T[480], "A"), (T[482], "R")], what="reset apu")
    env.check_busy(X, E)
    env.check_bit_range(X + 1, E + 3, S_PRES, lambda e: 1 if e >= T[550] else 0, "PRES")
    env.check_bit_range(X + 1, E + 3, S_SHORT, lambda e: 0, "SHORT")
    env.check_irq_rise(T[550] + 2)
    assert (await env.rd(A_INTF)) & 0x7 == F_DONE | F_PDET
    assert await env.rd(A_CMD) == 0xAB01
    # no presence, APU off
    await env.wr(A_CFG, cfgw(0))
    await env.wr(A_INTF, 0xFFF)
    await env.wr(A_INTE, F_DONE)
    await env.idle(2)
    pre = env.edge
    X = await env.cmd(OP_RESET)
    assert env.sb(pre, S_PRES) == 1
    T = ticks(X, 0, [], 1000)
    E = await env.wait_end(3000)
    assert E == T[960]
    await env.idle(4)
    env.check_drive(X, E + 3, [(T[0], "P"), (T[480], "R")], what="reset")
    env.check_bit_range(X + 1, E + 3, S_PRES, lambda e: 0, "PRES2")
    env.check_irq_rise(E + 2)
    assert (await env.rd(A_INTF)) & 0x7 == F_DONE
    # short
    await env.wr(A_CFG, cfgw(4))
    env.line = 0
    await env.idle(20)
    await env.wr(A_INTF, 0xFFF)
    await env.wr(A_INTE, F_SDET)
    X = await env.cmd(OP_RESET)
    T = ticks(X, 0, [], 1000)
    E = await env.wait_end(3000)
    assert E == T[488], f"short end +{E - X}"
    await env.idle(4)
    env.check_drive(X, E + 3, [(T[0], "P"), (T[480], "A"), (T[482], "R")], what="reset short")
    env.check_change(T[488], S_SHORT, 0, 1, "SHORT")
    env.check_bit_range(X + 1, E + 3, S_PRES, lambda e: 0, "PRES short")
    env.check_busy(X, E)
    env.check_irq_rise(E + 2)
    assert (await env.rd(A_INTF)) & 0x7 == F_DONE | F_SDET
    # presence again: SHORT clears on access edge
    env.line = 1
    await env.idle(20)
    X = await env.cmd(OP_RESET)
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.sb(X + 1, S_SHORT) == 0
    T = ticks(X, 0, [], 1000)
    rel = T[480]
    env.sched[rel + 15] = 0
    env.sched[rel + 120] = 1
    E = await env.wait_end(3000)
    assert E == T[960]
    await env.idle(3)
    st = env.st(E + 1)
    assert (st >> S_PRES) & 1 == 1 and (st >> S_SHORT) & 1 == 0


@cocotb.test()
async def test_triplet(dut):
    env = await setup(dut, div=0, filt=3)
    rng = random.Random(5)
    await env.run(OP_WRITE, 0x5A, kinds_write(0x5A), STD, 0)
    await env.wr(A_CRC, 0x77)
    sbr = tsb = dr = 0
    combos = list(product([0, 1], [0, 1], [0, 1]))
    rng.shuffle(combos)
    for (i, c, d) in combos:
        if i == 0 and c == 0:
            ed = d
        elif i == 0 and c == 1:
            ed = 0
        else:
            ed = 1
        env.resp.clear()
        env.resp.extend([i, c, 1])
        data = (rng.randrange(128) << 1) | d
        X, E, T, smp = await env.run(OP_TRIP, data, ["rd", "rd", "w1" if ed else "w0"], STD, 0)
        env.check_change(smp[0], S_SBR, sbr, i, "SBR")
        assert env.sb(smp[0], S_TSB) == tsb and env.sb(smp[0], S_DIR) == dr
        env.check_change(smp[1], S_TSB, tsb, c, "TSB")
        env.check_change(smp[1], S_DIR, dr, ed, "DIR")
        assert env.sb(smp[1], S_SBR) == i
        assert env.sb(E + 2, S_SBR) == i and env.sb(E + 2, S_TSB) == c and env.sb(E + 2, S_DIR) == ed
        assert await env.rd(A_CMD) == (data << 8) | OP_TRIP
        sbr, tsb, dr = i, c, ed
    assert await env.rd(A_CRC) == 0x77
    assert await env.rd(A_RDATA) == 0x5A
    # BIT changes SBR only
    env.resp.clear()
    nb = 1 - sbr
    if nb == 0:
        env.resp.append(0)
    X, E, T, smp = await env.run(OP_BIT, 1, ["rd"], STD, 0)
    env.check_change(smp[0], S_SBR, sbr, nb, "SBR bit")
    assert env.sb(E + 2, S_TSB) == tsb and env.sb(E + 2, S_DIR) == dr


@cocotb.test()
async def test_apu(dut):
    env = await setup(dut, div=1, filt=3, cfg=4)
    await env.run(OP_BIT, 1, ["rd"], STD, 1, apu=True)
    await env.run(OP_BIT, 0, ["w0"], STD, 1, apu=True)
    await env.run(OP_WRITE, 0x3C, kinds_write(0x3C), STD, 1, apu=True)
    await env.run(OP_READ, 0, ["rd"] * 8, STD, 1, apu=True)
    assert await env.rd(A_RDATA) == 0xFF


@cocotb.test()
async def test_strong_pullup(dut):
    env = await setup(dut, div=0, filt=3)
    await env.wr(A_CFG, cfgw(2))
    assert await env.rd(A_CFG) == 2
    X, E, T, smp = await env.run(OP_BIT, 1, ["rd"], STD, 0, spu_last=True, tail=10)
    env.check_change(T[6], S_SPUON, 0, 1, "SPUON")
    assert toint(dut.spu_o) == 1
    assert await env.rd(A_CFG) == 2
    await env.wr(A_CFG, cfgw(6))
    assert await env.rd(A_CFG) == 6
    assert toint(dut.spu_o) == 1
    W = await env.wr(A_CFG, cfgw(4))
    assert env.drv(W - 1) == DRV["S"] and env.drv(W) == DRV["R"]
    assert await env.rd(A_CFG) == 4
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.sb(env.edge, S_SPUON) == 0
    # WRITE: SPU only on the 8th slot
    await env.wr(A_CFG, cfgw(6))
    X, E, T, smp = await env.run(OP_WRITE, 0x81, kinds_write(0x81), STD, 0, apu=True, spu_last=True, tail=10)
    assert await env.rd(A_CFG) == 6
    # rejected CMD keeps it on
    await env.wr(A_INTF, 0xFFF)
    await env.wr(A_CMD, 0x0000)
    assert (await env.rd(A_INTF)) & F_REJ
    assert toint(dut.spu_o) == 1
    assert await env.rd(A_CFG) == 6
    # accepted command ends it on access edge
    X, E, T, smp = await env.run(OP_BIT, 0, ["w0"], STD, 0, apu=True)
    assert env.drv(X - 1) == DRV["S"]
    assert await env.rd(A_CFG) == 4
    # write-0 slot with strong pullup
    await env.wr(A_CFG, cfgw(2))
    await env.run(OP_BIT, 0, ["w0"], STD, 0, spu_last=True, tail=10)
    # idle abort ends it, no ABRT
    await env.wr(A_INTF, 0xFFF)
    W = await env.wr(A_CTRL, 1)
    assert env.drv(W - 1) == DRV["S"] and env.drv(W) == DRV["R"]
    assert await env.rd(A_CFG) == 0
    assert (await env.rd(A_INTF)) & F_ABRT == 0
    # READ and TRIPLET leave it armed
    await env.wr(A_CFG, cfgw(2))
    await env.run(OP_READ, 0, ["rd"] * 8, STD, 0)
    assert await env.rd(A_CFG) == 2
    await env.run(OP_TRIP, 0, ["rd", "rd", "w1"], STD, 0)
    assert await env.rd(A_CFG) == 2
    # RESET clears it
    await env.cmd(OP_RESET)
    await env.wait_end(3000)
    assert await env.rd(A_CFG) == 0
    # timeout before last slot keeps it armed
    await env.wr(A_CFG, cfgw(2))
    env.line = 0
    await env.idle(20)
    await env.wr(A_LINE, (2 << 8) | 3)
    X = await env.cmd(OP_BIT, 1)
    E = await env.wait_end()
    T = ticks(X, 0, [], 10)
    assert E == T[2]
    await env.idle(4)
    env.check_drive(X, E + 3, [], what="spu timeout")
    assert await env.rd(A_CFG) == 2
    env.line = 1
    await env.idle(20)
    await env.wr(A_LINE, (64 << 8) | 3)
    await env.run(OP_BIT, 1, ["rd"], STD, 0, spu_last=True)


@cocotb.test()
async def test_timeout_and_recovery(dut):
    env = await setup(dut, div=1, filt=3, tmo=5, inte=F_TOUT)
    env.line = 0
    await env.idle(20)
    assert env.sb(env.edge, S_LINE) == 0
    X = await env.cmd(OP_BIT, 1)
    E = await env.wait_end()
    T = ticks(X, 1, [], 20)
    assert E == T[5], f"timeout end +{E - X}"
    await env.idle(4)
    env.check_drive(X, E + 3, [], what="tmo")
    env.check_bit_range(X + 1, E + 3, S_RWAIT, lambda e: 1 if T[0] <= e < E else 0, "RWAIT")
    env.check_busy(X, E)
    env.check_irq_rise(E + 2)
    intf = await env.rd(A_INTF)
    assert intf & (F_TOUT | F_DONE) == F_TOUT | F_DONE
    await env.idle(1)  # FIX(harness): let the edge being looked up happen (and be recorded with PSEL=0, PADDR=STATUS) before reading the trace
    assert env.sb(env.edge, S_SBR) == 0
    # TMO = 0
    await env.wr(A_LINE, (0 << 8) | 3)
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_BIT, 1)
    E = await env.wait_end()
    assert E == X + 2
    await env.idle(4)
    env.check_bit_range(X + 1, E + 3, S_RWAIT, lambda e: 0, "RWAIT tmo0")
    assert (await env.rd(A_INTF)) & F_TOUT
    # wait then start
    await env.wr(A_DIV, 2)
    await env.wr(A_LINE, (255 << 8) | 3)
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_BIT, 0)
    env.sched[X + 10] = 1
    E = await env.wait_end()
    T = ticks(X, 2, [], 100)
    assert T[5] == X + 18
    ev, smp, end = plan_events(T, 5, ["w0"], STD, False, False)
    assert E == T[end], f"recovery start wrong: end +{E - X}"
    await env.idle(4)
    env.check_drive(X, E + 3, ev, what="recovery")
    env.check_bit_range(X + 1, E + 3, S_RWAIT, lambda e: 1 if T[0] <= e < X + 18 else 0, "RWAIT2")
    assert (await env.rd(A_INTF)) & (F_TOUT | F_DONE) == F_DONE
    # TMO lowered mid wait
    await env.wr(A_DIV, 0)
    env.line = 0
    await env.idle(20)
    await env.wr(A_INTE, F_DONE)
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_BIT, 1)
    W = X + 20
    await env.wr_at(W, A_LINE, (2 << 8) | 3)
    E = await env.wait_end()
    assert E == W + 1
    await env.idle(4)
    assert env.sb(W - 2, S_RWAIT) == 1
    env.check_irq_rise(E + 2)
    assert (await env.rd(A_INTF)) & F_TOUT


@cocotb.test()
async def test_div_change(dut):
    env = await setup(dut, div=1, filt=3)
    X = await env.cmd(OP_BIT, 0)
    W = X + 41
    await env.wr_at(W, A_DIV, 0x0004)
    E = await env.wait_end()
    T = ticks(X, 1, [(W, 4)], 80)
    ev, smp, end = plan_events(T, 0, ["w0"], STD, False, False)
    assert E == T[end], f"div change end +{E - X} exp +{T[end] - X}"
    await env.idle(4)
    env.check_drive(X, E + 3, ev, what="div change")
    # new divisor below current count
    await env.wr(A_DIV, 9)
    X = await env.cmd(OP_BIT, 1)
    W = X + 27
    await env.wr_at(W, A_DIV, 2)
    E = await env.wait_end()
    T = ticks(X, 9, [(W, 2)], 80)
    assert (W + 1) in T
    ev, smp, end = plan_events(T, 0, ["rd"], STD, False, False)
    assert E == T[end]
    await env.idle(4)
    env.check_drive(X, E + 3, ev, what="div below count")
    # DIV_OD change during a standard command has no effect
    await env.wr(A_DIV, 0x0002)
    X = await env.cmd(OP_BIT, 0)
    W = X + 30
    await env.wr_at(W, A_DIV, 0x0702)
    E = await env.wait_end()
    T = ticks(X, 2, [], 80)
    ev, smp, end = plan_events(T, 0, ["w0"], STD, False, False)
    assert E == T[end]
    await env.idle(4)
    env.check_drive(X, E + 3, ev, what="div od change")


@cocotb.test()
async def test_reject(dut):
    env = await setup(dut, div=3, filt=3)
    await env.run(OP_BIT, 1, ["rd"], STD, 3)
    assert await env.rd(A_CMD) == 0x0102
    for op in [0, 7, 8, 9, 12, 15]:
        await env.wr(A_INTF, 0xFFF)
        await env.wr(A_CMD, op | 0x3400)
        assert (await env.rd(A_INTF)) & F_REJ
        assert await env.rd(A_CMD) == 0x0102
        assert (await env.rd(A_STATUS)) & 1 == 0
    await env.wr(A_INTF, 0xFFF)
    await env.wr(A_CMD, 0x0006)
    assert (await env.rd(A_INTF)) & F_REJ
    assert await env.rd(A_CMD) == 0x0102
    assert (await env.rd(A_STATUS)) & 1 == 0
    # while busy
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_BIT, 0)
    T = ticks(X, 3, [], 80)
    await env.wr(A_BCNT, 9)
    assert await env.rd(A_BCNT) == 0
    assert (await env.rd(A_INTF)) & F_REJ == 0
    await env.wr(A_CMD, 0x0004)
    assert (await env.rd(A_INTF)) & F_REJ
    assert await env.rd(A_CMD) == 0x0002
    await env.wr(A_INTF, F_REJ)
    await env.wr(A_CFG, cfgw(1))
    assert (await env.rd(A_INTF)) & F_REJ
    assert await env.rd(A_CFG) == 0
    await env.wr(A_CRC, 0x33)
    assert await env.rd(A_CRC) == 0x33
    E = await env.wait_end()
    assert E == T[70]
    assert await env.rd(A_CRC) == 0x33
    # CMD write whose access edge is the end edge
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_BIT, 1)
    T = ticks(X, 3, [], 80)
    Ee = T[70]
    await env.wr_at(Ee, A_CMD, 0x0104)
    await env.idle(8)
    for e in range(Ee + 1, Ee + 7):
        assert env.sb(e, S_BUSY) == 0
    assert (await env.rd(A_INTF)) & F_REJ
    assert await env.rd(A_CMD) == 0x0102


@cocotb.test()
async def test_abort(dut):
    env = await setup(dut, div=0, filt=3, inte=F_ABRT | F_DONE)
    await env.run(OP_BIT, 1, ["rd"], STD, 0)
    await env.wr(A_TX, 0x11)
    await env.wr(A_TX, 0x22)
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_BIT, 0)
    T = ticks(X, 0, [], 80)
    W = T[10]
    await env.wr_at(W, A_CTRL, 1)
    await env.idle(80)
    env.check_drive(X, W + 79, [(T[0], "P"), (W, "R")], what="abort bit")
    assert env.sb(W - 2, S_BUSY) == 1
    env.check_bit_range(W + 1, W + 79, S_BUSY, lambda e: 0, "BUSY after abort")
    assert env.irq(W) == 0 and env.irq(W + 1) == 1
    intf = await env.rd(A_INTF)
    assert intf & F_ABRT and intf & F_DONE == 0
    st = await env.rd(A_STATUS)
    assert (st >> S_SBR) & 1 == 1
    assert (st >> 8) & 7 == 0
    # abort a block transfer exactly on a sample edge
    rng = random.Random(3)
    txb = [rng.randrange(256) for _ in range(3)]
    txb[1] &= 0xF7
    rsp = [rng.randrange(256) for _ in range(3)]
    await env.wr(A_CFG, cfgw(0xE))
    await env.wr(A_CRC, 0)
    for b in txb:
        await env.wr(A_TX, b)
    await env.wr(A_BCNT, 3)
    await env.wr(A_INTF, 0xFFF)
    env.resp.clear()
    for r in rsp:
        env.resp.extend(bits_of(r))
    X = await env.cmd(OP_BLOCK)
    T = ticks(X, 0, [], 24 * 70 + 10)
    kinds = kinds_block(txb[0]) + kinds_block(txb[1]) + kinds_block(txb[2])
    ev, smp, end = plan_events(T, 0, kinds, STD, True, False)
    W = T[70 * 11 + 15]
    await env.wr_at(W, A_CTRL, 1)
    await env.idle(25)
    env.resp.clear()
    env.check_drive(X, W - 1, ev, what="block before abort")
    assert env.drv(W - 1) == DRV["P"]
    env.check_drive(W, W + 20, [], what="block after abort")
    samples = [bits_of(txb[0] & rsp[0])[j] for j in range(8)] + [bits_of(txb[1] & rsp[1])[j] for j in range(3)]
    assert await env.rd(A_CRC) == crc_bits(0, samples)
    assert await env.rd(A_RDATA) == rd_shift(0, samples)
    assert await env.rd(A_BCNT) == 2
    st = await env.rd(A_STATUS)
    assert (st >> 12) & 7 == 1 and (st >> 8) & 7 == 0 and st & 1 == 0
    assert await env.rd(A_CFG) == 0xC
    intf = await env.rd(A_INTF)
    assert intf & F_ABRT and intf & F_DONE == 0
    assert await env.rd(A_RX) == (txb[0] & rsp[0])


# ---------------------------------------------------------------- block


@cocotb.test()
async def test_block(dut):
    env = await setup(dut, div=0, filt=3, inte=F_DONE)
    rng = random.Random(7)
    txb = [rng.randrange(256) for _ in range(3)]
    rsp = [rng.randrange(256) for _ in range(3)]
    for b in txb:
        await env.wr(A_TX, b)
    await env.wr(A_BCNT, 3)
    await env.wr(A_CRC, 0)
    await env.wr(A_INTF, 0xFFF)
    for r in rsp:
        env.resp.extend(bits_of(r))
    X = await env.cmd(OP_BLOCK, 0x55)
    E = await env.wait_end(6000)
    kinds = kinds_block(txb[0]) + kinds_block(txb[1]) + kinds_block(txb[2])
    T = ticks(X, 0, [], 24 * 70 + 10)
    ev, smp, end = plan_events(T, 0, kinds, STD, False, False)
    assert E == T[end]
    await env.idle(5)
    env.check_drive(X, E + 3, ev, what="block")
    env.check_busy(X, E)
    env.check_irq_rise(E + 2)
    rx = [txb[i] & rsp[i] for i in range(3)]
    for b in range(3):
        assert env.txlvl(T[560 * b]) == 2 - b
        se = T[560 * (b + 1)]
        assert env.rxlvl(se - 1) == b and env.rxlvl(se) == b + 1
    env.check_bit_range(X + 1, E + 3, S_FSTALL, lambda e: 0, "FSTALL")
    samples = []
    for r in rx:
        samples += bits_of(r)
    assert await env.rd(A_BCNT) == 0
    assert await env.rd(A_RDATA) == rx[2]
    assert await env.rd(A_CRC) == crc_bits(0, samples)
    assert await env.rd(A_CMD) == 0x5506
    intf = await env.rd(A_INTF)
    assert intf & (F_DONE | F_TXUR | F_RXOR) == F_DONE
    assert intf & F_RXNE
    for r in rx:
        assert await env.rd(A_RX) == r
    assert await env.rd(A_RX) == 0


@cocotb.test()
async def test_block_txur(dut):
    env = await setup(dut, div=0, filt=3, inte=F_TXUR)
    await env.wr(A_TX, 0x96)
    await env.wr(A_BCNT, 2)
    X = await env.cmd(OP_BLOCK)
    E = await env.wait_end()
    T = ticks(X, 0, [], 600)
    ev, smp, end = plan_events(T, 0, kinds_block(0x96), STD, False, False)
    assert E == T[560]
    await env.idle(4)
    env.check_drive(X, E + 3, ev, what="txur")
    env.check_irq_rise(E + 2)
    intf = await env.rd(A_INTF)
    assert intf & (F_DONE | F_TXUR | F_RXOR) == F_DONE | F_TXUR
    assert await env.rd(A_BCNT) == 1
    assert await env.rd(A_RX) == 0x96
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_BLOCK)
    E = await env.wait_end()
    assert E == X + 1
    await env.idle(4)
    env.check_drive(X, E + 3, [], what="txur immediate")
    env.check_irq_rise(E + 2)
    assert await env.rd(A_BCNT) == 1
    assert (await env.rd(A_INTF)) & (F_TXUR | F_DONE) == F_TXUR | F_DONE


@cocotb.test()
async def test_block_rxor(dut):
    env = await setup(dut, div=0, filt=3, inte=F_RXOR)
    rng = random.Random(21)
    txb = [rng.randrange(256) for _ in range(5)]
    rsp = [rng.randrange(256) for _ in range(5)]
    for b in txb[:4]:
        await env.wr(A_TX, b)
    await env.wr(A_BCNT, 5)
    await env.wr(A_CRC, 0)
    for r in rsp:
        env.resp.extend(bits_of(r))
    X = await env.cmd(OP_BLOCK)
    await env.wr(A_TX, txb[4])
    E = await env.wait_end(6000)
    T = ticks(X, 0, [], 2900)
    kinds = []
    for b in txb:
        kinds += kinds_block(b)
    ev, smp, end = plan_events(T, 0, kinds, STD, False, False)
    assert E == T[2800]
    await env.idle(4)
    env.check_drive(X, E + 3, ev, what="rxor")
    env.check_irq_rise(E + 2)
    env.check_bit_range(X + 1, E + 3, S_FSTALL, lambda e: 0, "FSTALL")
    rx = [txb[i] & rsp[i] for i in range(5)]
    samples = []
    for r in rx:
        samples += bits_of(r)
    assert await env.rd(A_BCNT) == 1
    assert await env.rd(A_RDATA) == rx[4]
    assert await env.rd(A_CRC) == crc_bits(0, samples)
    intf = await env.rd(A_INTF)
    assert intf & (F_DONE | F_TXUR | F_RXOR) == F_DONE | F_RXOR
    st = await env.rd(A_STATUS)
    assert (st >> 12) & 7 == 4
    for r in rx[:4]:
        assert await env.rd(A_RX) == r


@cocotb.test()
async def test_block_stall(dut):
    env = await setup(dut, div=0, filt=3, cfg=8, inte=F_DONE)
    txa = [0x3A, 0xC5]
    await env.wr(A_TX, txa[0])
    await env.wr(A_BCNT, 2)
    X = await env.cmd(OP_BLOCK)
    T = ticks(X, 0, [], 1500)
    S1 = T[560]
    W = S1 + 100
    await env.wr_at(W, A_TX, txa[1])
    E = await env.wait_end(3000)
    base = W + 1 - T[0]
    assert T[base] == W + 1
    ev0, _, end0 = plan_events(T, 0, kinds_block(txa[0]), STD, False, False)
    ev1, _, end1 = plan_events(T, base, kinds_block(txa[1]), STD, False, False)
    assert E == T[end1], f"stall end +{E - X} exp +{T[end1] - X}"
    await env.idle(4)
    env.check_drive(X, E + 3, ev0 + ev1, what="tx stall")
    env.check_bit_range(X + 1, E + 3, S_FSTALL, lambda e: 1 if S1 <= e <= W else 0, "FSTALL tx")
    env.check_bit_range(X + 1, E + 3, S_RWAIT, lambda e: 0, "RWAIT")
    assert env.txlvl(S1) == 0 and env.txlvl(W + 1) == 0
    assert env.rxlvl(S1) == 1 and env.rxlvl(E) == 2
    env.check_irq_rise(E + 2)
    assert await env.rd(A_BCNT) == 0
    # RX full stall at p = 2
    await env.wr(A_DIV, 1)
    txb = [0x5E, 0x07, 0xF0]
    for b in txb:
        await env.wr(A_TX, b)
    await env.wr(A_BCNT, 3)
    await env.wr(A_INTF, 0xFFF)
    X = await env.cmd(OP_BLOCK)
    T = ticks(X, 1, [], 2000)
    S3 = T[1680]
    W2 = S3 + 50
    v = await env.rd_at(W2, A_RX)
    assert v == txa[0]
    E = await env.wait_end(3000)
    Eexp = min(t for t in T if t > W2)
    assert E == Eexp, f"rx stall end +{E - X} exp +{Eexp - X}"
    await env.idle(4)
    kinds = kinds_block(txb[0]) + kinds_block(txb[1]) + kinds_block(txb[2])
    ev, smp, end = plan_events(T, 0, kinds, STD, False, False)
    env.check_drive(X, E + 3, ev, what="rx stall")
    assert env.sb(S3 - 1, S_FSTALL) == 0 and env.sb(S3, S_FSTALL) == 1
    assert env.sb(W2 - 2, S_FSTALL) == 1 and env.sb(E, S_FSTALL) == 0
    assert env.rxlvl(S3) == 4 and env.rxlvl(E) == 4
    env.check_irq_rise(E + 2)
    assert await env.rd(A_BCNT) == 0
    for r in [txa[1]] + txb:
        assert await env.rd(A_RX) == r


@cocotb.test()
async def test_rx_side_effects(dut):
    env = await setup(dut, div=0, filt=3)
    for b in [0x11, 0x22]:
        await env.wr(A_TX, b)
    await env.wr(A_BCNT, 2)
    await env.run(OP_BLOCK, 0, kinds_block(0x11) + kinds_block(0x22), STD, 0)
    assert ((await env.rd(A_STATUS)) >> 12) & 7 == 2
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A_RX
    for _ in range(4):
        await FallingEdge(dut.PCLK)
        await ReadOnly()
        assert toint(dut.PRDATA) == 0x11
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PADDR.value = A_STATUS
    await env.idle(2)
    assert ((await env.rd(A_STATUS)) >> 12) & 7 == 2
    await env.wr(A_RX, 0x77)
    assert ((await env.rd(A_STATUS)) >> 12) & 7 == 2
    await env.wr(A_INTF, 0xFFF)
    assert await env.rd(A_RX) == 0x11
    assert ((await env.rd(A_STATUS)) >> 12) & 7 == 1
    await env.wr(A_INTF, F_RXNE)
    assert (await env.rd(A_INTF)) & F_RXNE
    assert await env.rd(A_RX) == 0x22
    assert await env.rd(A_RX) == 0
    assert (await env.rd(A_INTF)) & F_RXUF
    await env.wr(A_INTF, F_RXNE)
    assert (await env.rd(A_INTF)) & F_RXNE == 0
    # RX flush
    for b in [0x33, 0x44]:
        await env.wr(A_TX, b)
    await env.wr(A_BCNT, 2)
    await env.run(OP_BLOCK, 0, kinds_block(0x33) + kinds_block(0x44), STD, 0)
    await env.wr(A_TX, 0x55)
    await env.wr(A_CTRL, 4)
    st = await env.rd(A_STATUS)
    assert (st >> 12) & 7 == 0 and (st >> 8) & 7 == 1
    assert await env.rd(A_RX) == 0
    await env.wr(A_CTRL, 2)
    assert ((await env.rd(A_STATUS)) >> 8) & 7 == 0


@cocotb.test()
async def test_async_reset(dut):
    env = await setup(dut, div=0, filt=3, cfg=2, inte=F_TXE)
    await env.run(OP_BIT, 1, ["rd"], STD, 0, spu_last=True)
    assert toint(dut.spu_o) == 1 and toint(dut.IRQ) == 1
    await env.wr(A_CRC, 0x5A)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert toint(dut.spu_o) == 0 and toint(dut.ow_oe) == 0 and toint(dut.ow_o) == 0
    assert toint(dut.IRQ) == 0
    assert toint(dut.PRDATA) == 0x40
    for a, v in [(A_DIV, 0x1863), (A_CFG, 0), (A_INTE, 0), (A_INTF, 0), (A_CRC, 0), (A_LINE, 0x4003)]:
        dut.PADDR.value = a
        await Timer(1, "ns")
        assert toint(dut.PRDATA) == v, f"in reset 0x{a:x}"
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert toint(dut.PRDATA) == 0x4003
    assert toint(dut.spu_o) == 0 and toint(dut.IRQ) == 0
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A_STATUS
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await env.idle(2)
    await env.wr(A_DIV, 0)
    X = await env.cmd(OP_BIT, 0)
    T = ticks(X, 0, [], 80)
    await env.until(T[10])
    assert toint(dut.ow_oe) == 1
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert toint(dut.ow_oe) == 0 and toint(dut.ow_o) == 0
    assert toint(dut.PRDATA) == 0x40
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await env.idle(80)
    for e in range(env.edge - 75, env.edge + 1):
        assert env.drv(e) == DRV["R"]
        assert env.sb(e, S_BUSY) == 0
    assert await env.rd(A_CMD) == 0
