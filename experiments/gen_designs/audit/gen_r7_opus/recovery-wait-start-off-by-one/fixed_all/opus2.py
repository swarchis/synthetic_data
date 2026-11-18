import random
from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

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

B_BUSY = 0
B_PRES = 1
B_SHORT = 2
B_SBR = 3
B_TSB = 4
B_DIR = 5
B_LINE = 6
B_SPUON = 7
B_RWAIT = 16
B_FSTALL = 17

STD = dict(A=6, B=64, C=60, D=10, E=9, F=55, G=0, H=480, SI=8, I=70, J=410)
OD = dict(A=4, B=30, C=30, D=10, E=4, F=28, G=10, H=280, SI=3, I=34, J=160)

DRV = {"R": (0, 0, 0), "P": (1, 0, 0), "A": (1, 1, 0), "S": (1, 1, 1)}


def now_ns():
    return int(round(get_sim_time("ns")))


def cfgw(v):
    return (((~v) & 0xF) << 4) | (v & 0xF)


def bits8(b):
    return [(b >> i) & 1 for i in range(8)]


def crc_upd(c, b):
    f = (c ^ b) & 1
    c >>= 1
    if f:
        c ^= 0x8C
    return c


def crc_bits(c, bl):
    for b in bl:
        c = crc_upd(c, b)
    return c


def decode(addr):
    if (addr >> 6) & 0x3FF:
        return None
    return (addr >> 2) & 0xF


def ticks_const(A, d, n):
    return [A + (j + 1) * (d + 1) for j in range(n)]


def ticks_var(A, divfn, n):
    t = []
    cnt = 0
    e = A
    while len(t) < n:
        e += 1
        if cnt >= divfn(e):
            t.append(e)
            cnt = 0
        else:
            cnt += 1
    return t


def slot_par(P, kind):
    if kind == "w1":
        return P["A"], P["A"] + P["E"], P["A"] + P["B"]
    if kind == "rd":
        return P["A"], P["A"] + P["E"], P["A"] + P["E"] + P["F"]
    return P["C"], P["A"] + P["E"], P["C"] + P["D"]


def plan_slots(ticks, P, kinds, apu=False, spu_last=False, idx0=0):
    ev = []
    smp = []
    starts = []
    idx = idx0
    n = len(kinds)
    for i, k in enumerate(kinds):
        rel, sm, end = slot_par(P, k)
        ev.append((ticks[idx], "P"))
        starts.append(ticks[idx])
        if spu_last and i == n - 1:
            ev.append((ticks[idx + rel], "S"))
        elif apu:
            ev.append((ticks[idx + rel], "A"))
            ev.append((ticks[idx + rel + 2], "R"))
        else:
            ev.append((ticks[idx + rel], "R"))
        smp.append(ticks[idx + sm])
        idx += end
    return ev, smp, ticks[idx], idx, starts


def kinds_write(b):
    return ["w1" if x else "w0" for x in bits8(b)]


def kinds_block(b):
    return ["rd" if x else "w0" for x in bits8(b)]


class TB:
    def __init__(self, dut):
        self.dut = dut
        self.rec = {}
        self.resp = deque()
        self.hold = 30
        self.low_until = -1
        self.prev_pd = False
        self.ow_fn = None
        self.idle_addr = A_STATUS
        self.filt_log = []

    def cyc(self):
        return (now_ns() - 5) // CLK_NS

    async def start(self):
        dut = self.dut
        cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = self.idle_addr
        dut.PWDATA.value = 0
        dut.ow_i.value = 1
        dut.PRESETn.value = 0
        for _ in range(3):
            await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.PRESETn.value = 1
        cocotb.start_soon(self.monitor())
        cocotb.start_soon(self.driver())
        await self.idle(3)

    async def idle(self, n):
        for _ in range(n):
            await FallingEdge(self.dut.PCLK)

    async def monitor(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.PCLK)
            await ReadOnly()
            c = self.cyc()
            self.rec[c] = (
                int(dut.ow_oe.value),
                int(dut.ow_o.value),
                int(dut.spu_o.value),
                int(dut.IRQ.value),
                int(dut.PADDR.value),
                int(dut.PRDATA.value),
                int(dut.ow_i.value),
            )

    async def driver(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.PCLK)
            c = self.cyc()
            oe = int(dut.ow_oe.value)
            o = int(dut.ow_o.value)
            pd = oe == 1 and o == 0
            if pd and not self.prev_pd and len(self.resp) > 0:
                b = self.resp.popleft()
                if b == 0:
                    self.low_until = c + self.hold
            self.prev_pd = pd
            v = 1 if self.ow_fn is None else self.ow_fn(c)
            if c < self.low_until:
                v = 0
            dut.ow_i.value = v

    async def until(self, c):
        while True:
            await FallingEdge(self.dut.PCLK)
            k = self.cyc()
            if k >= c:
                assert k == c, f"testbench scheduling error: wanted cycle {c}, now {k}"
                return

    async def wait_past(self, c):
        assert c - self.cyc() < 200000
        while True:
            await FallingEdge(self.dut.PCLK)
            if self.cyc() >= c + 1:
                return

    async def wr(self, addr, data, at=None):
        dut = self.dut
        if at is None:
            await FallingEdge(dut.PCLK)
        else:
            await self.until(at - 2)
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 1
        dut.PADDR.value = addr & 0xFFFFFFFF
        dut.PWDATA.value = data & 0xFFFFFFFF
        await FallingEdge(dut.PCLK)
        dut.PENABLE.value = 1
        await RisingEdge(dut.PCLK)
        x = now_ns() // CLK_NS
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = self.idle_addr
        if decode(addr) == 3:
            self.filt_log.append((x, data & 0xF))
        return x

    async def rdx(self, addr, at=None):
        dut = self.dut
        if at is None:
            await FallingEdge(dut.PCLK)
        else:
            await self.until(at - 2)
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = addr & 0xFFFFFFFF
        await FallingEdge(dut.PCLK)
        dut.PENABLE.value = 1
        await ReadOnly()
        v = int(dut.PRDATA.value)
        await RisingEdge(dut.PCLK)
        x = now_ns() // CLK_NS
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PADDR.value = self.idle_addr
        return v, x

    async def rd(self, addr, at=None):
        v, _ = await self.rdx(addr, at)
        return v

    async def cmd(self, op, data=0, at=None):
        return await self.wr(A_CMD, ((data & 0xFF) << 8) | (op & 0xF), at)

    def st(self, e):
        r = self.rec[e]
        return r[5] if r[4] == A_STATUS else None

    def val(self, e, addr):
        r = self.rec[e]
        return r[5] if r[4] == addr else None

    def drv(self, e):
        return self.rec[e][0:3]

    def irq(self, e):
        return self.rec[e][3]

    def sbit(self, e, bit):
        s = self.st(e)
        assert s is not None, f"no STATUS sample at cycle {e}"
        return (s >> bit) & 1

    def check_drive(self, events, lo, hi, init="R", tag=""):
        ev = sorted(events, key=lambda q: q[0])
        for e in range(lo, hi + 1):
            cur = init
            for (x, d) in ev:
                if x <= e:
                    cur = d
                else:
                    break
            got = self.drv(e)
            assert got == DRV[cur], (
                f"{tag}: cycle {e} (lo+{e - lo}) drive (oe,o,spu)={got} expected {cur}={DRV[cur]}"
            )

    def check_busy(self, A, E, lo, hi, tag=""):
        for e in range(lo, hi + 1):
            s = self.st(e)
            if s is None:
                continue
            exp = 1 if A <= e < E else 0
            assert (s & 1) == exp, f"{tag}: cycle {e} (A+{e - A}, end A+{E - A}) BUSY={s & 1} expected {exp}"

    def check_bit(self, bit, lo, hi, expfn, tag=""):
        for e in range(lo, hi + 1):
            s = self.st(e)
            if s is None:
                continue
            exp = expfn(e)
            got = (s >> bit) & 1
            assert got == exp, f"{tag}: cycle {e} (lo+{e - lo}) STATUS bit {bit} = {got} expected {exp}"

    def check_line(self, tag="line"):
        cs = sorted(self.rec)
        flog = sorted(self.filt_log)
        s1 = 1
        s2 = 1
        fl = 1
        cnt = 0
        for e in cs[1:]:
            p = self.rec.get(e - 1)
            if p is None:
                continue
            pd = 1 if (p[0] == 1 and p[1] == 0) else 0
            bus = p[6] & (1 - pd)
            F = 3
            for (x, f) in flog:
                if x < e:
                    F = f
                else:
                    break
            s2o = s2
            s2 = s1
            s1 = bus
            if s2o == fl:
                cnt = 0
            elif cnt >= F:
                fl = s2o
                cnt = 0
            else:
                cnt += 1
            s = self.st(e)
            if s is not None:
                got = (s >> B_LINE) & 1
                assert got == fl, f"{tag}: cycle {e} STATUS.LINE={got} expected {fl}"


async def setup(dut, d=0, div_od=0, filt=0, tmo=64, cfg=None, inte=None):
    tb = TB(dut)
    await tb.start()
    await tb.wr(A_DIV, ((div_od & 0xFF) << 8) | (d & 0xFF))
    await tb.wr(A_LINE, ((tmo & 0xFF) << 8) | (filt & 0xF))
    if cfg is not None:
        await tb.wr(A_CFG, cfgw(cfg))
    if inte is not None:
        await tb.wr(A_INTE, inte)
    await tb.idle(8)
    return tb


async def run_cmd(tb, op, data, kinds, P, d, apu=False, spu_last=False, done_irq=True,
                  during=None, tag="cmd"):
    A = await tb.cmd(op, data)
    n = sum(slot_par(P, k)[2] for k in kinds) + 40
    t = ticks_const(A, d, n)
    ev, smp, E, idx, starts = plan_slots(t, P, kinds, apu, spu_last)
    r = {"A": A, "E": E, "smp": smp, "starts": starts, "t": t, "ev": ev}
    if during is not None:
        await during(r)
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag=tag)
    tb.check_busy(A, E, A, E + 3, tag=tag)
    for e in range(A, E + 4):
        s = tb.st(e)
        if s is not None:
            assert (s >> 16) & 3 == 0, f"{tag}: RWAIT/FSTALL set at cycle {e}"
    if done_irq:
        for e in range(A, E + 2):
            assert tb.irq(e) == 0, f"{tag}: IRQ early at cycle {e} (E={E})"
        assert tb.irq(E + 2) == 1, f"{tag}: IRQ (DONE) not raised at end+2"
        await tb.wr(A_INTF, F_DONE)
    return r


# ---------------------------------------------------------------------------


@cocotb.test()
async def test_reset_values(dut):
    tb = TB(dut)
    await tb.start()
    assert int(dut.PREADY.value) == 1
    for sig in (dut.IRQ, dut.ow_o, dut.ow_oe, dut.spu_o):
        assert int(sig.value) == 0
    exp = [(0x00, 0), (0x04, 0), (0x08, 0x1863), (0x0C, 0x4003), (0x10, 0x40), (0x14, 0x800),
           (0x18, 0), (0x1C, 0), (0x24, 0), (0x28, 0), (0x2C, 0), (0x30, 0), (0x34, 0),
           (0x38, 0), (0x3C, 0), (0x40, 0), (0x20, 0)]
    for a, v in exp:
        got = await tb.rd(a)
        assert got == v, f"reset value at {hex(a)}: {hex(got)} expected {hex(v)}"
    assert (await tb.rd(A_INTF)) == F_TXE | F_RXUF
    assert int(dut.PREADY.value) == 1
    tb.check_line()


@cocotb.test()
async def test_async_reset(dut):
    tb = await setup(dut, d=0, cfg=2, inte=F_TXE)
    await run_cmd(tb, OP_BIT, 0, ["w0"], STD, 0, spu_last=True, done_irq=False)
    assert int(dut.spu_o.value) == 1
    assert int(dut.IRQ.value) == 1
    await tb.wr(A_DIV, 0x1234)
    await tb.wr(A_BCNT, 0x33)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = A_CFG
    await Timer(1, "ns")
    assert int(dut.spu_o.value) == 0
    assert int(dut.ow_oe.value) == 0
    assert int(dut.ow_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PRDATA.value) == 0
    dut.PADDR.value = A_DIV
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x1863
    dut.PADDR.value = A_BCNT
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    dut.PADDR.value = A_STATUS
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x40
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 0
    assert int(dut.spu_o.value) == 0
    assert int(dut.ow_oe.value) == 0
    assert int(dut.PRDATA.value) == 0x40
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A_INTF
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    dut.PADDR.value = A_STATUS
    await tb.idle(3)
    assert (await tb.rd(A_DIV)) == 0x1863
    assert (await tb.rd(A_CFG)) == 0
    assert (await tb.rd(A_INTE)) == 0
    assert (await tb.rd(A_BCNT)) == 0
    assert (await tb.rd(A_INTF)) == F_TXE
    assert (await tb.rd(A_STATUS)) == 0x40


@cocotb.test()
async def test_register_rw(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(A_DIV, 0xFFFFFFFF)
    assert (await tb.rd(A_DIV)) == 0xFFFF
    await tb.wr(A_DIV, 0x12345678)
    assert (await tb.rd(A_DIV)) == 0x5678
    assert (await tb.rd(0xFFFF0008)) == 0x5678
    assert (await tb.rd(0x0000000B)) == 0x5678
    assert (await tb.rd(0x00000009)) == 0x5678
    for a in (0x48, 0x408, 0x8008, 0x10048, 0x34, 0x38, 0x3C):
        assert (await tb.rd(a)) == 0, f"unmapped {hex(a)} must read 0"
    await tb.wr(0x48, 0x1111)
    assert (await tb.rd(A_DIV)) == 0x5678
    await tb.wr(0x408, 0x1111)
    assert (await tb.rd(A_DIV)) == 0x5678
    await tb.wr(0x8008, 0x1111)
    assert (await tb.rd(A_DIV)) == 0x5678
    await tb.wr(0xABCD000A, 0x2222)
    assert (await tb.rd(A_DIV)) == 0x2222
    # PRDATA combinational with PSEL = 0
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A_DIV
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x2222
    await FallingEdge(dut.PCLK)
    # PSEL=0 with PENABLE=1, and setup-only: no write
    dut.PADDR.value = A_DIV
    dut.PWDATA.value = 0x7777
    dut.PWRITE.value = 1
    dut.PENABLE.value = 1
    dut.PSEL.value = 0
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = A_STATUS
    assert (await tb.rd(A_DIV)) == 0x2222
    await tb.wr(A_LINE, 0xFFFFFFFF)
    assert (await tb.rd(A_LINE)) == 0xFF0F
    await tb.wr(A_LINE, 0x00004003)
    assert (await tb.rd(A_LINE)) == 0x4003
    await tb.wr(A_INTE, 0xFFFFFFFF)
    assert (await tb.rd(A_INTE)) == 0xFFF
    await tb.wr(A_INTE, 0)
    await tb.wr(A_BCNT, 0x1FF)
    assert (await tb.rd(A_BCNT)) == 0xFF
    await tb.wr(A_BCNT, 0)
    await tb.wr(A_CRC, 0x3AB)
    assert (await tb.rd(A_CRC)) == 0xAB
    await tb.wr(A_CRC, 0)
    assert (await tb.rd(A_CRC)) == 0
    await tb.wr(A_STATUS, 0xFFFFFFFF)
    assert (await tb.rd(A_STATUS)) == 0x40
    await tb.wr(A_RDATA, 0xFF)
    assert (await tb.rd(A_RDATA)) == 0
    for a in (0x34, 0x38, 0x3C):
        await tb.wr(a, 0xFFFF)
        assert (await tb.rd(a)) == 0
    await tb.wr(A_RX, 0x12)
    assert (await tb.rd(A_STATUS)) == 0x40
    await tb.wr(A_TX, 0x1A5)
    assert (await tb.rd(A_STATUS)) == 0x140
    assert (await tb.rd(A_TX)) == 0
    await tb.wr(A_CTRL, 0x2)
    assert (await tb.rd(A_STATUS)) == 0x40
    assert (await tb.rd(A_CTRL)) == 0
    assert (await tb.rd(A_CMD)) == 0
    assert (await tb.rd(A_DIV)) == 0x2222
    tb.check_line()


@cocotb.test()
async def test_cfg_writes(dut):
    tb = await setup(dut, inte=F_REJ)

    async def cfg_try(word, accepted, expect):
        X = await tb.wr(A_CFG, word)
        await tb.wait_past(X + 2)
        if accepted:
            assert tb.irq(X + 1) == 0
        else:
            assert tb.irq(X) == 0 and tb.irq(X + 1) == 1, f"REJ timing for CFG {hex(word)}"
        got = await tb.rd(A_CFG)
        assert got == expect, f"CFG after {hex(word)}: {hex(got)} expected {hex(expect)}"
        f = await tb.rd(A_INTF)
        assert bool(f & F_REJ) == (not accepted), f"REJ flag for CFG write {hex(word)}"
        if not accepted:
            await tb.wr(A_INTF, F_REJ)
            assert (await tb.rd(A_INTF)) & F_REJ == 0

    await cfg_try(0x5A, True, 0xA)
    await cfg_try(0x00, False, 0xA)
    await cfg_try(0x5B, False, 0xA)
    await cfg_try(0xFFFFFF87, True, 0x7)
    assert int(dut.spu_o.value) == 0 and int(dut.ow_oe.value) == 0
    await cfg_try(0x78, True, 0x8)
    await cfg_try(0x1F, False, 0x8)
    await cfg_try(0x0F, True, 0xF)
    await cfg_try(0xA5A5A5F0, True, 0x0)
    await cfg_try(0x7F, False, 0x0)
    await cfg_try(0xE1, True, 0x1)
    await cfg_try(0xF1, False, 0x1)
    assert (await tb.rd(A_STATUS)) & 0xBF == 0
    tb.check_line()


@cocotb.test()
async def test_cmd_accept_reject(dut):
    tb = await setup(dut, d=0, inte=F_REJ)
    for op in (0, 7, 9, 15):
        X = await tb.cmd(op, 0x5A)
        await tb.wait_past(X + 2)
        assert tb.irq(X) == 0 and tb.irq(X + 1) == 1, f"REJ timing op {op}"
        assert tb.sbit(X, B_BUSY) == 0 and tb.sbit(X + 1, B_BUSY) == 0
        assert (await tb.rd(A_CMD)) == 0
        await tb.wr(A_INTF, F_REJ)
        assert (await tb.rd(A_INTF)) & F_REJ == 0
    X = await tb.cmd(OP_BLOCK, 0x11)
    await tb.wait_past(X + 2)
    assert tb.irq(X + 1) == 1
    assert tb.sbit(X, B_BUSY) == 0
    assert (await tb.rd(A_CMD)) == 0
    await tb.wr(A_INTF, F_REJ)
    await tb.wr(A_CFG, 0x3C)
    A = await tb.wr(A_CMD, 0xABCDA5F2)
    E = A + 71
    assert (await tb.rd(A_CMD)) == 0xA502
    await tb.cmd(OP_WRITE, 0x00)
    assert (await tb.rd(A_INTF)) & F_REJ
    assert (await tb.rd(A_CMD)) == 0xA502
    await tb.wr(A_INTF, F_REJ)
    await tb.wr(A_CFG, 0xF0)
    assert (await tb.rd(A_CFG)) == 0xC
    assert (await tb.rd(A_INTF)) & F_REJ
    await tb.wr(A_INTF, F_REJ)
    await tb.wr(A_BCNT, 0x07)
    assert (await tb.rd(A_BCNT)) == 0
    assert (await tb.rd(A_INTF)) & F_REJ == 0
    X = await tb.cmd(OP_BIT, 0x00, at=E)
    await tb.wait_past(E + 3)
    tb.check_busy(A, E, A, E + 3)
    assert tb.irq(E + 1) == 1, "CMD write on end edge must be rejected"
    assert (await tb.rd(A_CMD)) == 0xA502
    await tb.wr(A_INTF, F_REJ)
    A2 = await tb.cmd(OP_BIT, 0x01)
    E2 = A2 + 71
    A3 = await tb.cmd(OP_READ, 0x00, at=E2 + 1)
    await tb.wait_past(A3 + 3)
    tb.check_busy(A2, E2, A2, E2)
    assert tb.sbit(A3, B_BUSY) == 1
    assert tb.irq(A3 + 1) == 0
    assert (await tb.rd(A_CMD)) == 0x0004
    await tb.wait_past(A3 + 1 + 560 + 3)
    assert (await tb.rd(A_INTF)) & F_REJ == 0
    tb.check_line()


@cocotb.test()
async def test_bit_slots(dut):
    tb = await setup(dut, d=0, inte=F_DONE)
    sbr = 0
    for d in (0, 2):
        for apu in (0, 1):
            await tb.wr(A_DIV, d)
            await tb.wr(A_CFG, cfgw(4 if apu else 0))
            tb.hold = 30 * (d + 1)
            seq = [(0xF1, None, 1, "rd"), (0xFE, None, 0, "w0"), (0x01, None, 1, "rd"),
                   (0x03, 0, 0, "rd")]
            for data, dev, exp, kind in seq:
                if dev is not None:
                    tb.resp.append(dev)
                tag = f"BIT d={d} apu={apu} data={hex(data)}"
                r = await run_cmd(tb, OP_BIT, data, [kind], STD, d, apu=bool(apu), tag=tag)
                x = r["smp"][0]
                assert tb.sbit(x - 1, B_SBR) == sbr, tag + " SBR before sample"
                assert tb.sbit(x, B_SBR) == exp, tag + " SBR at sample"
                tb.check_bit(B_TSB, r["A"], r["E"] + 3, lambda e: 0, tag)
                tb.check_bit(B_DIR, r["A"], r["E"] + 3, lambda e: 0, tag)
                sbr = exp
    assert (await tb.rd(A_CMD)) == 0x0302
    assert (await tb.rd(A_CRC)) == 0
    assert (await tb.rd(A_RDATA)) == 0
    tb.check_line()


@cocotb.test()
async def test_write_cmd(dut):
    tb = await setup(dut, d=1, inte=F_DONE)
    await tb.wr(A_CRC, 0x5C)
    st0 = await tb.rd(A_STATUS)
    await run_cmd(tb, OP_WRITE, 0xA5, kinds_write(0xA5), STD, 1, tag="WRITE A5")
    assert (await tb.rd(A_RDATA)) == 0xA5
    crc = crc_bits(0x5C, bits8(0xA5))
    assert (await tb.rd(A_CRC)) == crc
    st1 = await tb.rd(A_STATUS)
    assert (st1 >> 3) & 7 == (st0 >> 3) & 7
    # device pulls some write-1 slots low: RDATA gets samples, CRC gets written bits
    await tb.wr(A_CFG, cfgw(4))
    resp = [0, 1, 1, 0, 1, 0, 0, 1]
    tb.resp.extend(resp)
    tb.hold = 60
    tb.idle_addr = A_CRC
    r = await run_cmd(tb, OP_WRITE, 0xFF, kinds_write(0xFF), STD, 1, apu=True, tag="WRITE FF")
    c = crc
    for e in r["smp"]:
        assert tb.val(e - 1, A_CRC) == c, f"CRC before sample edge {e}"
        c = crc_upd(c, 1)
        assert tb.val(e, A_CRC) == c, f"CRC at sample edge {e}"
    rdv = sum(b << i for i, b in enumerate(resp))
    assert (await tb.rd(A_RDATA)) == rdv
    assert (await tb.rd(A_CRC)) == c
    # CRC write on a sample edge wins
    tb.idle_addr = A_RDATA

    async def during(r):
        await tb.wr(A_CRC, 0x42, at=r["smp"][2])

    r = await run_cmd(tb, OP_WRITE, 0x3C, kinds_write(0x3C), STD, 1, apu=True, during=during,
                      tag="WRITE 3C")
    rv = rdv
    for i, e in enumerate(r["smp"]):
        b = (0x3C >> i) & 1
        v = tb.val(e - 1, A_RDATA)
        if v is not None:
            assert v == rv
        rv = (rv >> 1) | (b << 7)
        assert tb.val(e, A_RDATA) == rv, f"RDATA at sample {i}"
    tb.idle_addr = A_STATUS
    assert (await tb.rd(A_RDATA)) == 0x3C
    assert (await tb.rd(A_CRC)) == crc_bits(0x42, bits8(0x3C)[3:])
    assert (await tb.rd(A_CMD)) == 0x3C03
    tb.check_line()


@cocotb.test()
async def test_read_cmd(dut):
    tb = await setup(dut, d=0, inte=F_DONE)
    await tb.wr(A_CRC, 0)
    st0 = await tb.rd(A_STATUS)
    tb.resp.extend(bits8(0xC5))
    tb.hold = 30
    tb.idle_addr = A_RDATA
    r = await run_cmd(tb, OP_READ, 0x37, ["rd"] * 8, STD, 0, tag="READ C5")
    rv = 0
    for i, e in enumerate(r["smp"]):
        b = (0xC5 >> i) & 1
        assert tb.val(e - 1, A_RDATA) == rv
        rv = (rv >> 1) | (b << 7)
        assert tb.val(e, A_RDATA) == rv
    tb.idle_addr = A_STATUS
    assert (await tb.rd(A_RDATA)) == 0xC5
    crc = crc_bits(0, bits8(0xC5))
    assert (await tb.rd(A_CRC)) == crc
    assert (await tb.rd(A_CMD)) == 0x3704
    await run_cmd(tb, OP_READ, 0, ["rd"] * 8, STD, 0, tag="READ FF")
    assert (await tb.rd(A_RDATA)) == 0xFF
    assert (await tb.rd(A_CRC)) == crc_bits(crc, [1] * 8)
    st1 = await tb.rd(A_STATUS)
    assert (st1 >> 3) & 7 == (st0 >> 3) & 7
    tb.check_line()


@cocotb.test()
async def test_triplet(dut):
    tb = await setup(dut, d=0, inte=F_DONE)
    await tb.wr(A_CRC, 0x77)
    tb.hold = 30
    cases = [(0, 0, 0), (0, 0, 1), (0, 1, 1), (1, 0, 0), (1, 1, 0), (0, 1, 0), (1, 1, 1), (1, 0, 1),
             (0, 0, 0)]
    sbr = tsb = dr = 0
    for idb, cmp, din in cases:
        if idb == 0 and cmp == 0:
            dirv = din
        elif idb == 0:
            dirv = 0
        else:
            dirv = 1
        tb.resp.extend([idb, cmp, 1])
        kinds = ["rd", "rd", "w1" if dirv else "w0"]
        tag = f"TRIPLET id={idb} cmp={cmp} din={din}"
        r = await run_cmd(tb, OP_TRIP, 0x5A | din, kinds, STD, 0, tag=tag)
        x0, x1 = r["smp"][0], r["smp"][1]
        A = r["A"]
        assert tb.sbit(A, B_SBR) == sbr and tb.sbit(A, B_TSB) == tsb and tb.sbit(A, B_DIR) == dr
        assert tb.sbit(x0 - 1, B_SBR) == sbr, tag
        assert tb.sbit(x0, B_SBR) == idb, tag
        assert tb.sbit(x1 - 1, B_TSB) == tsb and tb.sbit(x1 - 1, B_DIR) == dr, tag
        assert tb.sbit(x1, B_TSB) == cmp and tb.sbit(x1, B_DIR) == dirv, tag
        sbr, tsb, dr = idb, cmp, dirv
        e = r["E"] + 3
        assert tb.sbit(e, B_SBR) == sbr and tb.sbit(e, B_TSB) == tsb and tb.sbit(e, B_DIR) == dr
    assert (await tb.rd(A_CRC)) == 0x77
    assert (await tb.rd(A_RDATA)) == 0
    # set TSB/DIR to 1/1 then BIT changes only SBR
    tb.resp.extend([1, 1, 1])
    await run_cmd(tb, OP_TRIP, 0, ["rd", "rd", "w1"], STD, 0, tag="TRIP 11")
    tb.resp.append(0)
    r = await run_cmd(tb, OP_BIT, 1, ["rd"], STD, 0, tag="BIT after triplet")
    e = r["E"] + 3
    assert tb.sbit(e, B_SBR) == 0 and tb.sbit(e, B_TSB) == 1 and tb.sbit(e, B_DIR) == 1
    tb.check_line()


@cocotb.test()
async def test_bus_reset(dut):
    tb = await setup(dut, d=0, div_od=1)
    # run 1: wire held low -> short, APU on
    await tb.wr(A_CFG, cfgw(4))
    await tb.wr(A_INTE, F_SDET)
    tb.ow_fn = lambda c: 0
    await tb.idle(10)
    A = await tb.cmd(OP_RESET, 0)
    t = ticks_const(A, 0, 1000)
    E = t[488]
    await tb.wait_past(E + 4)
    tb.check_drive([(t[0], "P"), (t[480], "A"), (t[482], "R")], A, E + 3, tag="reset short")
    tb.check_busy(A, E, A, E + 3, "reset short")
    tb.check_bit(B_SHORT, A, E + 3, lambda e: 1 if e >= E else 0, "short")
    tb.check_bit(B_PRES, A, E + 3, lambda e: 0, "short pres")
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    f = await tb.rd(A_INTF)
    assert f & F_DONE and f & F_SDET and not (f & F_PDET)
    await tb.wr(A_INTF, 0xFFF)
    tb.ow_fn = None
    await tb.idle(10)
    # run 2: presence, std, APU + SPU armed
    await tb.wr(A_CFG, cfgw(6))
    await tb.wr(A_INTE, F_PDET)
    s = await tb.rd(A_STATUS)
    assert (s >> B_SHORT) & 1 == 1
    A = await tb.cmd(OP_RESET, 0)
    t = ticks_const(A, 0, 1000)
    X = t[550]
    E = t[960]
    tb.ow_fn = lambda c, X=X: 0 if c == X - 4 else 1
    await tb.wait_past(E + 4)
    tb.check_drive([(t[0], "P"), (t[480], "A"), (t[482], "R")], A, E + 3, tag="reset pres")
    tb.check_busy(A, E, A, E + 3, "reset pres")
    tb.check_bit(B_SHORT, A, E + 3, lambda e: 0, "pres short")
    tb.check_bit(B_PRES, A, E + 3, lambda e: 1 if e >= X else 0, "pres")
    assert tb.irq(X + 1) == 0 and tb.irq(X + 2) == 1
    assert (await tb.rd(A_CFG)) == 4
    f = await tb.rd(A_INTF)
    assert f & F_DONE and f & F_PDET and not (f & F_SDET)
    await tb.wr(A_INTF, 0xFFF)
    tb.ow_fn = None
    # run 3: overdrive presence, p=2, APU off
    await tb.wr(A_CFG, cfgw(1))
    A = await tb.cmd(OP_RESET, 0)
    t = ticks_const(A, 1, 600)
    X = t[324]
    E = t[484]
    tb.ow_fn = lambda c, X=X: 0 if c == X - 4 else 1
    await tb.wait_past(E + 4)
    tb.check_drive([(t[10], "P"), (t[290], "R")], A, E + 3, tag="reset OD")
    tb.check_busy(A, E, A, E + 3, "reset OD")
    tb.check_bit(B_SHORT, A, E + 3, lambda e: 0, "OD short")
    tb.check_bit(B_PRES, A, E + 3, lambda e: 1 if e >= X else 0, "OD pres")
    assert tb.irq(X + 1) == 0 and tb.irq(X + 2) == 1
    f = await tb.rd(A_INTF)
    assert f & F_DONE and f & F_PDET
    tb.ow_fn = None
    await tb.wr(A_INTE, 0)
    await tb.wr(A_CFG, cfgw(0))
    await tb.wr(A_INTF, 0xFFF)
    r = await run_cmd(tb, OP_BIT, 1, ["rd"], STD, 0, done_irq=False, tag="BIT keeps PRES")
    tb.check_bit(B_PRES, r["A"], r["E"] + 3, lambda e: 1, "BIT keeps PRES")
    await tb.wr(A_INTF, 0xFFF)
    # run 4: exact short check point
    await tb.wr(A_INTE, F_SDET)
    A = await tb.cmd(OP_RESET, 0)
    t = ticks_const(A, 0, 1000)
    E = t[488]
    tb.ow_fn = lambda c, E=E: 0 if c == E - 4 else 1
    await tb.wait_past(E + 4)
    tb.check_drive([(t[0], "P"), (t[480], "R")], A, E + 3, tag="reset short exact")
    tb.check_busy(A, E, A, E + 3, "reset short exact")
    tb.check_bit(B_SHORT, A, E + 3, lambda e: 1 if e >= E else 0, "short exact")
    tb.check_bit(B_PRES, A, E + 3, lambda e: 0, "short exact pres")
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    f = await tb.rd(A_INTF)
    assert f & F_DONE and f & F_SDET
    await tb.wr(A_INTF, 0xFFF)
    tb.ow_fn = None
    # run 5: no device
    await tb.wr(A_INTE, F_DONE)
    A = await tb.cmd(OP_RESET, 0)
    t = ticks_const(A, 0, 1000)
    E = t[960]
    await tb.wait_past(E + 4)
    tb.check_drive([(t[0], "P"), (t[480], "R")], A, E + 3, tag="reset none")
    tb.check_busy(A, E, A, E + 3, "reset none")
    tb.check_bit(B_SHORT, A, E + 3, lambda e: 0, "none short")
    tb.check_bit(B_PRES, A, E + 3, lambda e: 0, "none pres")
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    f = await tb.rd(A_INTF)
    assert f & F_DONE and not (f & (F_PDET | F_SDET))
    assert (await tb.rd(A_CRC)) == 0
    tb.check_line()


@cocotb.test()
async def test_sample_point_exact(dut):
    tb = await setup(dut, d=0, div_od=1)
    sbr = 0
    for off, exp in ((3, 1), (4, 0), (5, 1), (4, 0)):
        A = await tb.cmd(OP_BIT, 1)
        X = A + 1 + 15
        tb.ow_fn = lambda c, X=X, off=off: 0 if c == X - off else 1
        await tb.wait_past(A + 80)
        assert tb.sbit(X - 1, B_SBR) == sbr
        assert tb.sbit(X, B_SBR) == exp, f"std sample with pulse offset {off}"
        sbr = exp
        tb.ow_fn = None
        # FIX: removed "if off == 5: CFG.OD = 1" here; it made the 4th (std-timed) iteration an overdrive command
        # (spec 434-436). The same CFG write follows right after the loop.
    # last loop iteration was overdrive? redo explicitly in OD with p=2
    await tb.wr(A_CFG, cfgw(1))
    for off, exp in ((3, 1), (4, 0)):
        A = await tb.cmd(OP_BIT, 1)
        t = ticks_const(A, 1, 60)
        X = t[8]
        tb.ow_fn = lambda c, X=X, off=off: 0 if c == X - off else 1
        await tb.wait_past(t[36] + 4)
        assert tb.sbit(X - 1, B_SBR) == sbr
        assert tb.sbit(X, B_SBR) == exp, f"OD sample with pulse offset {off}"
        tb.check_busy(A, t[36], A, t[36] + 3)
        sbr = exp
        tb.ow_fn = None
    tb.check_line()


@cocotb.test()
async def test_recovery_timeout(dut):
    tb = await setup(dut, d=0, tmo=5, inte=F_TOUT)
    tb.ow_fn = lambda c: 0
    await tb.idle(10)

    async def tout_case(op, data, d, n, tag):
        A = await tb.cmd(op, data)
        t = ticks_const(A, d, 60)
        E = t[n]
        await tb.wait_past(E + 4)
        tb.check_drive([], A, E + 3, tag=tag)
        tb.check_busy(A, E, A, E + 3, tag)
        tb.check_bit(B_RWAIT, A, E + 3, lambda e: 1 if (t[0] <= e < E) else 0, tag)
        assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1, tag
        f = await tb.rd(A_INTF)
        assert f & F_DONE and f & F_TOUT, tag
        await tb.wr(A_INTF, 0xFFF)

    await tout_case(OP_BIT, 0, 0, 5, "tout tmo5")
    await tb.wr(A_DIV, 2)
    await tb.wr(A_LINE, 0x0300)
    await tb.wr(A_CRC, 0x21)
    await tout_case(OP_WRITE, 0x55, 2, 3, "tout tmo3 p3")
    assert (await tb.rd(A_CRC)) == 0x21
    assert (await tb.rd(A_RDATA)) == 0
    await tb.wr(A_LINE, 0x0000)
    await tout_case(OP_READ, 0, 2, 0, "tout tmo0")
    # TMO lowered while waiting
    await tb.wr(A_DIV, 0)
    await tb.wr(A_LINE, 0x6400)
    st0 = await tb.rd(A_STATUS)
    A = await tb.cmd(OP_TRIP, 0)
    W = await tb.wr(A_LINE, 0x0500, at=A + 21)
    E = W + 1
    await tb.wait_past(E + 4)
    tb.check_drive([], A, E + 3, tag="tmo change")
    tb.check_busy(A, E, A, E + 3, "tmo change")
    tb.check_bit(B_RWAIT, A, E + 3, lambda e: 1 if (A + 1 <= e < E) else 0, "tmo change")
    assert tb.irq(E + 2) == 1
    st1 = await tb.rd(A_STATUS)
    assert (st1 >> 3) & 7 == (st0 >> 3) & 7
    await tb.wr(A_INTF, 0xFFF)
    # wait, then start (p=2, TMO=40)
    await tb.wr(A_DIV, 1)
    await tb.wr(A_LINE, 0x2800)
    await tb.wr(A_INTE, F_DONE)
    c0 = tb.cyc() + 20
    tb.ow_fn = lambda c, c0=c0: 0 if c < c0 else 1
    A = await tb.cmd(OP_BIT, 1)
    t = ticks_const(A, 1, 300)
    k = 0
    while t[k] < c0 + 4:
        k += 1
    assert 1 <= k < 40
    ev, smp, E, idx, starts = plan_slots(t, STD, ["rd"], idx0=k)
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag="wait then slot")
    tb.check_busy(A, E, A, E + 3, "wait then slot")
    tb.check_bit(B_RWAIT, A, E + 3, lambda e: 1 if (t[0] <= e < t[k]) else 0, "wait then slot")
    assert tb.sbit(smp[0], B_SBR) == 1
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    await tb.wr(A_INTF, 0xFFF)
    # wait between slots of READ
    await tb.wr(A_DIV, 0)
    await tb.wr(A_LINE, 0x4000)
    await tb.wr(A_CRC, 0)
    A = await tb.cmd(OP_READ, 0)
    S = A + 1
    tb.ow_fn = lambda c, S=S: 0 if (S + 20 <= c < S + 100) else 1
    t = ticks_const(A, 0, 1000)
    ev0, smp0, E0, _, _ = plan_slots(t, STD, ["rd"])
    assert E0 == S + 70
    ev1, smp1, E, _, _ = plan_slots(t, STD, ["rd"] * 7, idx0=104)  # FIX: ow_i returns to 1 between edges S+100 and S+101, the filtered level changes on edge S+103 (spec 239-241, FILT=0), so check S+103 still sees 0 and the slot starts at S+104 (spec 309-312); this matches the suite's own RWAIT window (S+70 <= e < S+104)
    await tb.wait_past(E + 4)
    tb.check_drive(ev0 + ev1, A, E + 3, tag="read recovery")
    tb.check_busy(A, E, A, E + 3, "read recovery")
    tb.check_bit(B_RWAIT, A, E + 3, lambda e: 1 if (S + 70 <= e < S + 104) else 0, "read recovery")
    assert tb.irq(E + 2) == 1
    assert (await tb.rd(A_RDATA)) == 0xFF
    assert (await tb.rd(A_CRC)) == crc_bits(0, [1] * 8)
    tb.ow_fn = None
    tb.check_line()


@cocotb.test()
async def test_block_basic(dut):
    tb = await setup(dut, d=0, inte=0)
    tx = [0x5A, 0xFF, 0x00]
    resp = [0xFF, 0x3C, 0xFF]
    for b in tx:
        await tb.wr(A_TX, b)
    await tb.wr(A_BCNT, 3)
    assert (await tb.rd(A_BCNT)) == 3
    for r in resp:
        tb.resp.extend(bits8(r))
    tb.hold = 30
    kinds = kinds_block(tx[0]) + kinds_block(tx[1]) + kinds_block(tx[2])
    A = await tb.cmd(OP_BLOCK, 0x99)
    t = ticks_const(A, 0, 1800)
    ev, smp, E, idx, starts = plan_slots(t, STD, kinds)
    s8, s16 = starts[8], starts[16]
    await tb.wr(A_BCNT, 0x50, at=s8 + 20)
    assert (await tb.rd(A_BCNT)) == 2
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag="block")
    tb.check_busy(A, E, A, E + 3, "block")
    for e in range(A, E + 4):
        s = tb.st(e)
        if s is None:
            continue
        etx = 3 if e < t[0] else (2 if e < s8 else (1 if e < s16 else 0))
        erx = 0 if e < s8 else (1 if e < s16 else (2 if e < E else 3))
        assert (s >> 8) & 7 == etx, f"TXLVL at {e - A}"
        assert (s >> 12) & 7 == erx, f"RXLVL at {e - A}"
        assert (s >> 16) & 3 == 0
    assert len(tb.resp) == 0
    rx = [tx[i] & resp[i] for i in range(3)]
    allbits = bits8(rx[0]) + bits8(rx[1]) + bits8(rx[2])
    assert (await tb.rd(A_BCNT)) == 0
    assert (await tb.rd(A_CRC)) == crc_bits(0, allbits)
    assert (await tb.rd(A_RDATA)) == rx[2]
    assert (await tb.rd(A_CMD)) == 0x9906
    f = await tb.rd(A_INTF)
    assert f & F_DONE and f & F_RXNE and not (f & (F_REJ | F_TXUR | F_RXOR))
    await tb.wr(A_INTF, F_RXNE)
    assert (await tb.rd(A_INTF)) & F_RXNE
    # accesses without side effects
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A_RX
    for _ in range(3):
        await ReadOnly()
        assert int(dut.PRDATA.value) == rx[0]
        await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PSEL.value = 1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PADDR.value = A_STATUS
    assert ((await tb.rd(A_STATUS)) >> 12) & 7 == 3
    await tb.wr(A_RX, 0x77)
    assert ((await tb.rd(A_STATUS)) >> 12) & 7 == 3
    assert (await tb.rd(A_RX)) == rx[0]
    assert ((await tb.rd(A_STATUS)) >> 12) & 7 == 2
    await tb.wr(A_CTRL, 0x4)
    assert ((await tb.rd(A_STATUS)) >> 12) & 7 == 0
    assert (await tb.rd(A_RX)) == 0
    await tb.wr(A_INTF, F_RXNE)
    f = await tb.rd(A_INTF)
    assert not (f & F_RXNE) and f & F_RXUF
    tb.check_line()


@cocotb.test()
async def test_block_txur(dut):
    tb = await setup(dut, d=0, inte=F_TXUR)
    await tb.wr(A_TX, 0x0F)
    await tb.wr(A_BCNT, 3)
    A = await tb.cmd(OP_BLOCK, 0)
    t = ticks_const(A, 0, 700)
    ev, smp, E, idx, starts = plan_slots(t, STD, kinds_block(0x0F))
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag="txur")
    tb.check_busy(A, E, A, E + 3, "txur")
    tb.check_bit(B_FSTALL, A, E + 3, lambda e: 0, "txur")
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    f = await tb.rd(A_INTF)
    assert f & F_DONE and f & F_TXUR and not (f & F_RXOR)
    assert (await tb.rd(A_BCNT)) == 2
    assert (await tb.rd(A_RX)) == 0x0F
    await tb.wr(A_INTF, 0xFFF)
    A = await tb.cmd(OP_BLOCK, 0)
    E = A + 1
    await tb.wait_past(E + 4)
    tb.check_drive([], A, E + 3, tag="txur empty")
    tb.check_busy(A, E, A, E + 3, "txur empty")
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    f = await tb.rd(A_INTF)
    assert f & F_DONE and f & F_TXUR
    assert (await tb.rd(A_BCNT)) == 2
    tb.check_line()


@cocotb.test()
async def test_block_stall_tx(dut):
    tb = await setup(dut, d=1, cfg=8, inte=F_DONE)
    await tb.wr(A_BCNT, 2)
    A = await tb.cmd(OP_BLOCK, 0)
    t = ticks_const(A, 1, 3000)
    P = await tb.wr(A_TX, 0x81, at=t[0] + 11)
    k = 0
    while t[k] <= P:
        k += 1
    ev0, smp0, E0, idx1, st0 = plan_slots(t, STD, kinds_block(0x81), idx0=k)
    P2 = await tb.wr(A_TX, 0x7E, at=E0 + 7)
    k2 = 0
    while t[k2] <= P2:
        k2 += 1
    ev1, smp1, E, idx2, st1 = plan_slots(t, STD, kinds_block(0x7E), idx0=k2)
    await tb.wait_past(E + 4)
    tb.check_drive(ev0 + ev1, A, E + 3, tag="stall tx")
    tb.check_busy(A, E, A, E + 3, "stall tx")

    def fst(e):
        if t[0] <= e < t[k]:
            return 1
        if E0 <= e < t[k2]:
            return 1
        return 0

    tb.check_bit(B_FSTALL, A, E + 3, fst, "stall tx FSTALL")
    tb.check_bit(B_RWAIT, A, E + 3, lambda e: 0, "stall tx RWAIT")
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    assert (await tb.rd(A_BCNT)) == 0
    assert (await tb.rd(A_RX)) == 0x81
    assert (await tb.rd(A_RX)) == 0x7E
    tb.check_line()


@cocotb.test()
async def test_block_rx_full(dut):
    tb = await setup(dut, d=0, inte=0)
    for b in (1, 2, 3, 4):
        await tb.wr(A_TX, b)
    await tb.wr(A_BCNT, 4)
    A = await tb.cmd(OP_BLOCK, 0)
    await tb.wait_past(A + 4 * 560 + 10)
    s = await tb.rd(A_STATUS)
    assert (s & 1) == 0 and (s >> 12) & 7 == 4 and (s >> 8) & 7 == 0
    assert (await tb.rd(A_BCNT)) == 0
    await tb.wr(A_INTF, 0xFFF)
    await tb.wr(A_INTE, F_RXOR)
    await tb.wr(A_TX, 0x99)
    await tb.wr(A_BCNT, 1)
    A = await tb.cmd(OP_BLOCK, 0)
    t = ticks_const(A, 0, 700)
    ev, smp, E, idx, starts = plan_slots(t, STD, kinds_block(0x99))
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag="rxor")
    tb.check_busy(A, E, A, E + 3, "rxor")
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    f = await tb.rd(A_INTF)
    assert f & F_DONE and f & F_RXOR and not (f & F_TXUR)
    assert (await tb.rd(A_BCNT)) == 1
    assert (await tb.rd(A_RDATA)) == 0x99
    s = await tb.rd(A_STATUS)
    assert (s >> 12) & 7 == 4 and (s >> 8) & 7 == 0
    await tb.wr(A_CFG, cfgw(8))
    await tb.wr(A_INTE, F_DONE)
    await tb.wr(A_INTF, 0xFFF)
    await tb.wr(A_TX, 0x55)
    A = await tb.cmd(OP_BLOCK, 0)
    t = ticks_const(A, 0, 700)
    ev, smp, E2, idx, starts = plan_slots(t, STD, kinds_block(0x55))
    v, P = await tb.rdx(A_RX, at=E2 + 9)
    assert v == 1
    E = P + 1
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag="rx stall")
    tb.check_busy(A, E, A, E + 3, "rx stall")
    tb.check_bit(B_FSTALL, A, E + 3, lambda e: 1 if E2 <= e < E else 0, "rx stall")
    assert ((tb.st(P) >> 12) & 7) == 3
    assert ((tb.st(E) >> 12) & 7) == 4
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    assert (await tb.rd(A_BCNT)) == 0
    for b in (2, 3, 4, 0x55):
        assert (await tb.rd(A_RX)) == b
    assert ((await tb.rd(A_STATUS)) >> 12) & 7 == 0
    tb.check_line()


@cocotb.test()
async def test_strong_pullup(dut):
    tb = await setup(dut, d=0)
    await tb.wr(A_CFG, cfgw(2))
    r = await run_cmd(tb, OP_BIT, 0, ["w0"], STD, 0, spu_last=True, done_irq=False, tag="spu bit")
    rel = r["starts"][0] + 60
    assert tb.sbit(rel - 1, B_SPUON) == 0 and tb.sbit(rel, B_SPUON) == 1
    assert (await tb.rd(A_CFG)) == 2
    assert int(dut.spu_o.value) == 1
    X = await tb.cmd(0, 0)
    await tb.wait_past(X + 2)
    assert tb.drv(X) == DRV["S"] and tb.drv(X + 1) == DRV["S"]
    assert (await tb.rd(A_CFG)) == 2
    X = await tb.wr(A_CFG, cfgw(6))
    await tb.wait_past(X + 2)
    assert tb.drv(X + 1) == DRV["S"]
    assert (await tb.rd(A_CFG)) == 6
    X = await tb.wr(A_CFG, cfgw(4))
    await tb.wait_past(X + 2)
    assert tb.drv(X - 1) == DRV["S"] and tb.drv(X) == DRV["R"]
    assert tb.sbit(X, B_SPUON) == 0
    assert (await tb.rd(A_CFG)) == 4
    await tb.wr(A_CFG, cfgw(6))
    await run_cmd(tb, OP_READ, 0, ["rd"] * 8, STD, 0, apu=True, done_irq=False, tag="spu read")
    assert (await tb.rd(A_CFG)) == 6
    await run_cmd(tb, OP_TRIP, 1, ["rd", "rd", "w1"], STD, 0, apu=True, done_irq=False,
                  tag="spu trip")
    assert (await tb.rd(A_CFG)) == 6
    assert int(dut.spu_o.value) == 0
    r = await run_cmd(tb, OP_WRITE, 0x80, kinds_write(0x80), STD, 0, apu=True, spu_last=True,
                      done_irq=False, tag="spu write")
    assert (await tb.rd(A_CFG)) == 6
    assert int(dut.spu_o.value) == 1
    r = await run_cmd(tb, OP_BIT, 1, ["rd"], STD, 0, apu=True, done_irq=False, tag="after spu")
    assert tb.drv(r["A"] - 1) == DRV["S"]
    assert tb.sbit(r["A"], B_SPUON) == 0
    assert (await tb.rd(A_CFG)) == 4
    # abort ends strong pullup
    await tb.wr(A_CFG, cfgw(6))
    await run_cmd(tb, OP_BIT, 0, ["w0"], STD, 0, apu=True, spu_last=True, done_irq=False,
                  tag="spu bit2")
    X = await tb.wr(A_CTRL, 1)
    await tb.wait_past(X + 2)
    assert tb.drv(X - 1) == DRV["S"] and tb.drv(X) == DRV["R"]
    assert (await tb.rd(A_CFG)) == 4
    assert (await tb.rd(A_INTF)) & F_ABRT == 0
    # timeout before the slot: SPU stays armed, never turns on
    await tb.wr(A_CFG, cfgw(6))
    await tb.wr(A_LINE, 0x0200)
    tb.ow_fn = lambda c: 0
    await tb.idle(8)
    A = await tb.cmd(OP_BIT, 0)
    await tb.wait_past(A + 12)
    tb.check_drive([], A, A + 12, tag="spu timeout")
    tb.check_busy(A, A + 3, A, A + 12, "spu timeout")
    assert (await tb.rd(A_CFG)) == 6
    assert (await tb.rd(A_INTF)) & F_TOUT
    tb.ow_fn = None
    tb.check_line()


@cocotb.test()
async def test_abort(dut):
    tb = await setup(dut, d=0, inte=F_ABRT)
    await run_cmd(tb, OP_BIT, 1, ["rd"], STD, 0, done_irq=False)
    await tb.wr(A_INTF, 0xFFF)
    # abort at the sample edge of a write-0 BIT
    A = await tb.cmd(OP_BIT, 0)
    S = A + 1
    X = await tb.wr(A_CTRL, 1, at=S + 15)
    await tb.wait_past(X + 80)
    assert tb.drv(X - 1) == DRV["P"]
    tb.check_drive([], X, X + 79, tag="after abort")
    assert tb.sbit(X - 3, B_BUSY) == 1 and tb.sbit(X, B_BUSY) == 0
    assert tb.sbit(X, B_SBR) == 1 and tb.sbit(X + 79, B_SBR) == 1
    assert tb.irq(X) == 0 and tb.irq(X + 1) == 1
    f = await tb.rd(A_INTF)
    assert f & F_ABRT and not (f & F_DONE)
    await tb.wr(A_INTF, 0xFFF)
    # abort on the end edge: no DONE
    A = await tb.cmd(OP_BIT, 1)
    E = A + 71
    X = await tb.wr(A_CTRL, 1, at=E)
    await tb.wait_past(E + 10)
    tb.check_busy(A, E, A, E + 10, "abort at end")
    f = await tb.rd(A_INTF)
    assert f & F_ABRT and not (f & F_DONE)
    await tb.wr(A_INTF, 0xFFF)
    # abort one edge after the end: DONE, no ABRT
    A = await tb.cmd(OP_BIT, 1)
    E = A + 71
    X = await tb.wr(A_CTRL, 1, at=E + 1)
    await tb.wait_past(E + 10)
    f = await tb.rd(A_INTF)
    assert f & F_DONE and not (f & F_ABRT)
    await tb.wr(A_INTF, 0xFFF)
    # abort inside WRITE at a sample edge
    await tb.wr(A_CRC, 0)
    r0 = await tb.rd(A_RDATA)
    A = await tb.cmd(OP_WRITE, 0xFF)
    S = A + 1
    X = await tb.wr(A_CTRL, 1, at=S + 85)
    await tb.wait_past(X + 80)
    tb.check_drive([], X, X + 79, tag="abort write")
    assert (await tb.rd(A_CRC)) == 0x8C
    assert (await tb.rd(A_RDATA)) == ((r0 >> 1) | 0x80)
    f = await tb.rd(A_INTF)
    assert f & F_ABRT and not (f & F_DONE)
    await tb.wr(A_INTF, 0xFFF)
    # abort inside BLOCK
    for b in (0x11, 0x22, 0x33):
        await tb.wr(A_TX, b)
    await tb.wr(A_BCNT, 3)
    A = await tb.cmd(OP_BLOCK, 0)
    S = A + 1
    X = await tb.wr(A_CTRL, 1, at=S + 660)
    await tb.wait_past(X + 80)
    tb.check_drive([], X, X + 79, tag="abort block")
    s = await tb.rd(A_STATUS)
    assert (s & 1) == 0 and (s >> 8) & 7 == 0 and (s >> 12) & 7 == 1 and (s >> 17) & 1 == 0
    assert (await tb.rd(A_BCNT)) == 2
    assert (await tb.rd(A_RX)) == 0x11
    f = await tb.rd(A_INTF)
    assert f & F_ABRT and not (f & F_DONE)
    await tb.wr(A_INTF, 0xFFF)
    # idle abort: TX emptied, SPU cleared, other bits kept, no ABRT
    await tb.wr(A_CFG, cfgw(0xE))
    await tb.wr(A_TX, 1)
    await tb.wr(A_TX, 2)
    X = await tb.wr(A_CTRL, 1)
    await tb.wait_past(X + 2)
    assert (tb.st(X) >> 8) & 7 == 0
    assert (await tb.rd(A_CFG)) == 0xC
    assert (await tb.rd(A_INTF)) & F_ABRT == 0
    assert tb.irq(X + 1) == 0
    await tb.wr(A_TX, 3)
    await tb.wr(A_CTRL, 0)
    assert ((await tb.rd(A_STATUS)) >> 8) & 7 == 1
    await tb.wr(A_CTRL, 4)
    assert ((await tb.rd(A_STATUS)) >> 8) & 7 == 1
    await tb.wr(A_CTRL, 0xFFFFFFF8)
    assert ((await tb.rd(A_STATUS)) >> 8) & 7 == 1
    await tb.wr(A_CTRL, 2)
    assert ((await tb.rd(A_STATUS)) >> 8) & 7 == 0
    tb.check_line()


@cocotb.test()
async def test_overdrive(dut):
    tb = await setup(dut, d=5, div_od=1, cfg=5, inte=F_DONE)
    await tb.wr(A_CRC, 0)
    await run_cmd(tb, OP_WRITE, 0x0F, kinds_write(0x0F), OD, 1, apu=True, tag="OD write")
    assert (await tb.rd(A_RDATA)) == 0x0F
    tb.hold = 36
    tb.resp.extend(bits8(0x96))
    await run_cmd(tb, OP_READ, 0, ["rd"] * 8, OD, 1, apu=True, tag="OD read")
    assert (await tb.rd(A_RDATA)) == 0x96
    assert (await tb.rd(A_CRC)) == crc_bits(crc_bits(0, bits8(0x0F)), bits8(0x96))
    r = await run_cmd(tb, OP_BIT, 0, ["w0"], OD, 1, apu=True, tag="OD bit")
    assert tb.sbit(r["smp"][0], B_SBR) == 0
    tb.resp.extend([0, 1, 1])
    r = await run_cmd(tb, OP_TRIP, 0, ["rd", "rd", "w0"], OD, 1, apu=True, tag="OD trip")
    e = r["E"] + 2
    assert tb.sbit(e, B_SBR) == 0 and tb.sbit(e, B_TSB) == 1 and tb.sbit(e, B_DIR) == 0
    await tb.wr(A_CFG, cfgw(1))
    await run_cmd(tb, OP_READ, 0, ["rd"] * 8, OD, 1, tag="OD read noapu")
    tb.check_line()


@cocotb.test()
async def test_div_change(dut):
    tb = await setup(dut, d=9, inte=F_DONE)
    A = await tb.cmd(OP_BIT, 0)
    W = await tb.wr(A_DIV, 0xFF02, at=A + 25)
    t = ticks_var(A, lambda e: 9 if e <= W else 2, 120)
    assert t[0] == A + 10 and t[1] == A + 20 and t[2] == A + 26
    ev, smp, E, idx, starts = plan_slots(t, STD, ["w0"])
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag="div change")
    tb.check_busy(A, E, A, E + 3, "div change")
    assert tb.irq(E + 1) == 0 and tb.irq(E + 2) == 1
    assert (await tb.rd(A_DIV)) == 0xFF02
    await tb.wr(A_INTF, F_DONE)
    # unselected divisor change has no effect
    A = await tb.cmd(OP_BIT, 1)
    await tb.wr(A_DIV, 0x0002, at=A + 30)
    t = ticks_const(A, 2, 100)
    ev, smp, E, idx, starts = plan_slots(t, STD, ["rd"])
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag="od div change")
    tb.check_busy(A, E, A, E + 3, "od div change")
    tb.check_line()


@cocotb.test()
async def test_default_divisor(dut):
    tb = TB(dut)
    await tb.start()
    await tb.idle(5)
    A = await tb.cmd(OP_BIT, 0)
    t = ticks_const(A, 99, 80)
    assert t[0] == A + 100
    ev, smp, E, idx, starts = plan_slots(t, STD, ["w0"])
    await tb.wait_past(E + 4)
    tb.check_drive(ev, A, E + 3, tag="default div")
    tb.check_busy(A, E, A, E + 3, "default div")
    f = await tb.rd(A_INTF)
    assert f & F_DONE
    tb.check_line()


@cocotb.test()
async def test_filter(dut):
    tb = TB(dut)
    await tb.start()
    rng = random.Random(1234)
    for F in (3, 0, 1, 7, 15, 2, 5):
        await tb.wr(A_LINE, (64 << 8) | F)
        await tb.idle(25)
        base = tb.cyc() + 2
        pat = {}
        c = base
        v = 1
        while c < base + 250:
            v ^= 1
            L = rng.randint(1, F + 3)
            for i in range(L):
                pat[c + i] = v
            c += L
        tb.ow_fn = lambda k, pat=pat: pat.get(k, 1)
        await tb.wr(A_LINE, (64 << 8) | rng.randint(0, 15), at=base + 120)
        await tb.wait_past(c + 40)
        tb.ow_fn = None
    tb.check_line("filter")


@cocotb.test()
async def test_irq_flags(dut):
    tb = TB(dut)
    await tb.start()
    X = await tb.wr(A_INTE, F_TXE)
    await tb.wait_past(X + 2)
    assert tb.irq(X) == 0 and tb.irq(X + 1) == 1
    await tb.wr(A_TX, 0x11)
    X = await tb.wr(A_INTF, F_TXE)
    await tb.wait_past(X + 2)
    assert tb.irq(X) == 1 and tb.irq(X + 1) == 0
    assert (await tb.rd(A_INTF)) & F_TXE == 0
    X = await tb.wr(A_CTRL, 2)
    await tb.wait_past(X + 3)
    assert tb.irq(X + 1) == 0 and tb.irq(X + 2) == 1
    await tb.wr(A_INTF, F_TXE)
    assert (await tb.rd(A_INTF)) & F_TXE
    Y = await tb.wr(A_INTE, 0)
    await tb.wait_past(Y + 2)
    assert tb.irq(Y) == 1 and tb.irq(Y + 1) == 0
    await tb.wr(A_INTE, F_TXOVF)
    for b in (1, 2, 3, 4):
        await tb.wr(A_TX, b)
    assert (await tb.rd(A_INTF)) & F_TXOVF == 0
    X = await tb.wr(A_TX, 0x55)
    await tb.wait_past(X + 2)
    assert tb.irq(X) == 0 and tb.irq(X + 1) == 1
    assert ((await tb.rd(A_STATUS)) >> 8) & 7 == 4
    await tb.wr(A_INTF, 0)
    assert (await tb.rd(A_INTF)) & F_TXOVF
    await tb.wr(A_INTF, F_TXOVF | F_REJ)
    assert (await tb.rd(A_INTF)) & F_TXOVF == 0
    assert int(dut.IRQ.value) == 0
    await tb.wr(A_CTRL, 2)
    await tb.wr(A_INTE, F_RXUF)
    v, X = await tb.rdx(A_RX)
    assert v == 0
    await tb.wait_past(X + 2)
    assert tb.irq(X) == 0 and tb.irq(X + 1) == 1
    await tb.wr(A_INTF, 0xFFFFFFFF)
    await tb.idle(2)
    assert (await tb.rd(A_INTF)) == F_TXE
    assert int(dut.IRQ.value) == 0
    tb.check_line()
