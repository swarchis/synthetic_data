import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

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
ID = 0x38
ID_VAL = 0x53460102
GO = 1 << 31


def sv(sig):
    try:
        return int(sig.value)
    except Exception:
        return -1


def obits(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def npre_of(amode, dummy):
    return 8 + (24 if amode == 1 else (32 if amode == 2 else 0)) + dummy


def cmd_bits(opcode, amode, addr, dummy, data):
    bits = obits(opcode, 8)
    if amode == 1:
        bits += obits(addr & 0xFFFFFF, 24)
    elif amode == 2:
        bits += obits(addr & 0xFFFFFFFF, 32)
    bits += [0] * dummy
    for b in data:
        bits += obits(b, 8)
    return bits


def status_word(busy, stall, tx, rx, dc):
    return (busy | (stall << 1) | (int(tx == 8) << 2) | (int(tx == 0) << 3)
            | (int(rx == 8) << 4) | (int(rx == 0) << 5) | (tx << 8) | (rx << 12)
            | ((dc & 0xFFFF) << 16))


def build_frame(F, T, css, csh, idle, bits, pauses=None):
    if pauses is None:
        pauses = {}
    ev = {F: (idle, None)}
    t = F + (css + 1) * T
    cells = []
    for k, b in enumerate(bits):
        p = pauses.get(k, 0)
        if p:
            ev[t] = (idle, None)
            t += p * T
        ev[t] = (0, b)
        ev[t + T] = (1, None)
        cells.append(t)
        t += 2 * T
    ev[t] = (idle, None)
    hold = t
    rise = t + (csh + 1) * T
    return ev, cells, hold, rise


def truncate(ev, X, idle):
    ev2 = {}
    for k in ev:
        if k < X:
            ev2[k] = ev[k]
    ev2[X] = (idle, None)
    return ev2


class Track:
    def __init__(self, init=0):
        self.init = init
        self.ev = []

    def set(self, e, v):
        self.ev.append((e, len(self.ev), 0, v))

    def add(self, e, d):
        self.ev.append((e, len(self.ev), 1, d))

    def at(self, e):
        v = self.init
        for k, _, kind, x in sorted(self.ev):
            if k > e:
                break
            v = x if kind == 0 else v + x
        return v


class Env:
    def __init__(self, dut):
        self.dut = dut
        self.edge = 0
        self.rec = {}
        self.miso_at = {}
        self.want = {}
        self.falls = []
        self.rises = []
        self.prev_cs = 1
        self.park = STATUS
        self.rng = random.Random(0xC0FFEE)
        self.crng = random.Random(777)
        self.poll_plan = None
        self.miso_const = None

    async def monitor(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.PCLK)
            self.edge += 1
            await ReadOnly()
            e = self.edge
            cs = sv(dut.cs_n_o)
            self.rec[e] = (cs, sv(dut.sck_o), sv(dut.mosi_o), sv(dut.IRQ),
                           sv(dut.PADDR), sv(dut.PRDATA))
            if cs == 0 and self.prev_cs != 0:
                self.falls.append(e)
                if self.poll_plan is not None:
                    self.plan_frame(e)
            elif cs != 0 and self.prev_cs == 0:
                self.rises.append(e)
            self.prev_cs = cs

    def plan_frame(self, F):
        p = self.poll_plan
        bl = p["bytes"]
        b = bl[min(p["idx"], len(bl) - 1)]
        p["idx"] += 1
        T = p["T"]
        for i in range(8):
            c = F + (p["css"] + 1 + 2 * (p["npre"] + i)) * T
            s = c + (2 * T if p["late"] else T)
            self.want[s - 2] = (b >> (7 - i)) & 1

    async def driver(self):
        dut = self.dut
        while True:
            await FallingEdge(dut.PCLK)
            j = self.edge + 1
            if j in self.want:
                b = self.want[j]
            elif self.miso_const is not None:
                b = self.miso_const
            else:
                b = self.rng.getrandbits(1)
            dut.miso_i.value = b
            self.miso_at[j] = b

    async def fall_before(self, E):
        dut = self.dut
        while True:
            await FallingEdge(dut.PCLK)
            if self.edge + 1 >= E:
                break
        assert self.edge + 1 == E, f"scheduling error: wanted edge {E}, next is {self.edge + 1}"

    async def access(self, addr, data, write, at=None):
        dut = self.dut
        if at is None:
            await FallingEdge(dut.PCLK)
        else:
            await self.fall_before(at - 1)
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 1 if write else 0
        dut.PADDR.value = addr
        dut.PWDATA.value = data if write else 0
        await FallingEdge(dut.PCLK)
        dut.PENABLE.value = 1
        await ReadOnly()
        v = sv(dut.PRDATA)
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        e = self.edge
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = self.park
        return v, e

    async def write(self, addr, data, at=None):
        _, e = await self.access(addr, data, True, at)
        return e

    async def read(self, addr, at=None):
        return await self.access(addr, 0, False, at)

    async def rd(self, addr):
        v, _ = await self.access(addr, 0, False)
        return v

    async def peek(self, addr):
        dut = self.dut
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = addr
        await ReadOnly()
        v = sv(dut.PRDATA)
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = self.park
        return v

    async def cycles(self, n):
        await ClockCycles(self.dut.PCLK, n)

    async def until(self, E):
        while self.edge < E:
            await RisingEdge(self.dut.PCLK)
            await ReadOnly()

    async def wait_rises(self, n, limit=6000):
        k = 0
        while len(self.rises) < n:
            await RisingEdge(self.dut.PCLK)
            await ReadOnly()
            k += 1
            assert k < limit, f"timeout waiting for cs_n_o rise #{n}"
        return self.rises[n - 1]


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    env = Env(dut)
    cocotb.start_soon(env.monitor())
    cocotb.start_soon(env.driver())
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    dut.PADDR.value = env.park
    env.falls.clear()
    env.rises.clear()
    return env


async def do_reset(env):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    env.falls.clear()
    env.rises.clear()
    env.want.clear()
    env.poll_plan = None
    env.miso_const = None


async def expect(env, addr, val, what=""):
    v = await env.rd(addr)
    assert v == val, f"{what} reg {addr:#x}: got {v:#x} expected {val:#x}"


def check_frame(env, F, ev, rise, mode_after, tag=""):
    rec = env.rec
    assert rec[F - 1][0] == 1, f"{tag}: cs_n_o not 1 before expected fall edge"
    keys = sorted(ev)
    ki = 0
    sck = None
    mosi = 0
    for e in range(F, rise):
        while ki < len(keys) and keys[ki] <= e:
            s, m = ev[keys[ki]]
            sck = s
            if m is not None:
                mosi = m
            ki += 1
        got = rec[e][:3]
        assert got == (0, sck, mosi), \
            f"{tag}: edge F+{e - F}: (cs,sck,mosi)={got} expected {(0, sck, mosi)}"
    got = rec[rise][:3]
    assert got == (1, mode_after, 0), f"{tag}: at rise edge got {got} expected {(1, mode_after, 0)}"


def check_park(env, addr, e0, e1, fn, tag=""):
    n = 0
    for e in range(e0, e1 + 1):
        r = env.rec.get(e)
        if r is None or r[4] != addr:
            continue
        exp = fn(e)
        assert r[5] == exp, f"{tag}: edge {e} (from {e0}+{e - e0}): got {r[5]:#x} expected {exp:#x}"
        n += 1
    assert n > 0, f"{tag}: nothing checked"


def sampled_byte(env, cells, first, T, late):
    v = 0
    for i in range(8):
        c = cells[first + i]
        s = c + (2 * T if late else T)
        v = (v << 1) | env.miso_at[s - 2]
    return v


async def configure(env, div=4, css=1, csh=1, csd=3, mode=0, late=0, addr=0, length=0, inten=0):
    await env.write(CLKDIV, div)
    await env.write(CSTIME, css | (csh << 8) | (csd << 16))
    await env.write(CTRL, 1 | (mode << 1) | (late << 2))
    await env.write(ADDR, addr)
    await env.write(LEN, length)
    await env.write(INTEN, inten)


async def run_cmd(env, c, prev=None, old_dc=None, tag="cmd"):
    T = c["div"] + 1
    data = c.get("data", [])
    is_w = c["dir"] == 1
    n = len(data) if is_w else c["length"]
    g = env.crng
    await env.write(CLKDIV, c["div"] | (g.getrandbits(24) << 8))
    await env.write(CSTIME, c["css"] | (c["csh"] << 8) | (c["csd"] << 16) | (g.getrandbits(32) & 0xFFF0F0F0))
    await env.write(CTRL, 1 | (c["mode"] << 1) | (c["late"] << 2) | (g.getrandbits(32) & 0xFFFFF8F8))
    await env.write(ADDR, c["addr"])
    await env.write(LEN, n | (g.getrandbits(16) << 16))
    for b in data:
        await env.write(TXDATA, b | (g.getrandbits(24) << 8))
    await env.write(INTEN, 1)
    tx0 = len(data)
    nr = len(env.rises)
    cmdv = c["opcode"] | (c["amode"] << 8) | (c["dummy"] << 12) | (c["dir"] << 16)
    L = await env.write(CMD, GO | cmdv | (g.getrandbits(32) & 0x7FFC0C00))
    if old_dc is not None:
        r = env.rec[L - 2]
        if r[4] == STATUS:
            assert (r[5] >> 16) == old_dc, f"{tag}: DCOUNT before start"
    F = L + 1 if prev is None else max(L + 1, prev)
    R = await env.wait_rises(nr + 1)
    await env.cycles(3)
    bits = cmd_bits(c["opcode"], c["amode"], c["addr"], c["dummy"], data if is_w else [0] * n)
    ev, cells, hold, rise = build_frame(F, T, c["css"], c["csh"], c["mode"], bits)
    assert env.falls[-1] == F, f"{tag}: cs_n_o fell at L+{env.falls[-1] - L}, expected L+{F - L}"
    check_frame(env, F, ev, rise, c["mode"], tag)
    assert R == rise, f"{tag}: rise"
    npre = npre_of(c["amode"], c["dummy"])
    busy = Track(0)
    busy.set(L, 1)
    busy.set(R, 0)
    tx = Track(tx0)
    rx = Track(0)
    dc = Track(0)
    got = []
    for i in range(n):
        first = npre + 8 * i
        be = cells[first + 7] + 2 * T
        dc.add(be, 1)
        if is_w:
            tx.add(cells[first], -1)
        else:
            rx.add(be, 1)
            got.append(sampled_byte(env, cells, first, T, c["late"]))
    check_park(env, STATUS, L + 1, R + 2,
               lambda e: status_word(busy.at(e), 0, tx.at(e), rx.at(e), dc.at(e)), tag + " STATUS")
    assert env.rec[R][3] == 0 and env.rec[R + 1][3] == 1, f"{tag}: IRQ timing"
    return dict(L=L, F=F, R=R, D=(c["csd"] + 1) * T, rx=got, cmd=cmdv, n=n)


async def finish_cmd(env, info, tag="cmd"):
    for i, b in enumerate(info["rx"]):
        v = await env.rd(RXDATA)
        assert v == b, f"{tag}: rx byte {i} got {v:#x} expected {b:#x}"
    await expect(env, STATUS, status_word(0, 0, 0, 0, info["n"]), tag)
    await expect(env, INTSTAT, 1, tag)
    await expect(env, ERRSRC, 0, tag)
    await expect(env, CMD, info["cmd"], tag)
    await env.write(INTSTAT, 1)
    await expect(env, INTSTAT, 0, tag)


def rand_cfg(g):
    c = dict(div=g.choice([0, 0, 1, 1, 2, 3]), css=g.randrange(16), csh=g.randrange(16),
             csd=g.randrange(16), mode=g.randrange(2), late=g.randrange(2),
             opcode=g.randrange(256), amode=g.randrange(3), addr=g.getrandbits(32),
             dummy=g.choice([0, g.randrange(16)]), dir=g.randrange(2))
    n = g.randrange(9)
    if c["dir"]:
        c["data"] = [g.randrange(256) for _ in range(n)]
    else:
        c["length"] = n
    return c


# ---------------------------------------------------------------- tests


@cocotb.test()
async def test_reset_values(dut):
    env = await start(dut)
    await env.cycles(2)
    exp = {CTRL: 0, CLKDIV: 4, CSTIME: 0x30101, CMD: 0, ADDR: 0, LEN: 0, TXDATA: 0, RXDATA: 0,
           STATUS: 0x28, POLLCFG: 0x01000000, POLLSTAT: 0, INTEN: 0, INTSTAT: 0, ERRSRC: 0,
           ID: ID_VAL, 0x3C: 0, 0x40: 0, 0x100: 0, 0xFFC: 0}
    for a in exp:
        v = await env.peek(a)
        assert v == exp[a], f"reset value of {a:#x}: {v:#x}"
    for a in [CTRL, CLKDIV, CSTIME, STATUS, POLLCFG, ID]:
        await expect(env, a, exp[a], "reset rd")
    assert sv(dut.PREADY) == 1
    assert sv(dut.cs_n_o) == 1 and sv(dut.sck_o) == 0 and sv(dut.mosi_o) == 0 and sv(dut.IRQ) == 0
    await expect(env, ERRSRC, 0)


@cocotb.test()
async def test_register_access(dut):
    env = await start(dut)
    g = random.Random(5)
    masks = {CTRL: 0x7, CLKDIV: 0xFF, CSTIME: 0x000F0F0F, CMD: 0x0003F3FF, ADDR: 0xFFFFFFFF,
             LEN: 0xFFFF, POLLCFG: 0xFFFFFF0F, INTEN: 0x7}
    last = {}
    for it in range(4):
        for a in masks:
            w = 0xFFFFFFFF if it == 0 else g.getrandbits(32)
            if a == CMD:
                w &= 0x7FFFFFFF
            await env.write(a, w)
            last[a] = w & masks[a]
            await expect(env, a, last[a], "rw")
    await expect(env, ERRSRC, 0)
    await expect(env, STATUS, 0x28)
    for a in [STATUS, POLLSTAT, ID, RXDATA, INTSTAT, ERRSRC, 0x3C, 0x40, 0xFFC, 0x103C]:
        await env.write(a, 0xFFFFFFFF)
    for a in masks:
        await expect(env, a, last[a], "after ro writes")
    await expect(env, STATUS, 0x28)
    await expect(env, POLLSTAT, 0)
    await expect(env, ID, ID_VAL)
    await expect(env, ERRSRC, 0)
    await expect(env, INTSTAT, 0)
    # aliasing
    await env.write(0xABCD1007, 0x3C)
    assert await env.peek(CLKDIV) == 0x3C
    await expect(env, 0x00002005, 0x3C, "alias")
    await expect(env, 0x0000503B, ID_VAL, "alias id")
    await expect(env, 0x0000103C, 0, "unmapped alias")
    await expect(env, TXDATA, 0)
    # non-access cycles have no effect
    dut.PSEL.value = 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = CLKDIV
    dut.PWDATA.value = 0x77
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = STATUS
    await expect(env, CLKDIV, 0x3C, "no-access write")
    # PRDATA combinational without PSEL
    assert await env.peek(ID) == ID_VAL
    assert await env.peek(0x38 + 0x7000) == ID_VAL


@cocotb.test()
async def test_tx_fifo_and_irq(dut):
    env = await start(dut)
    await env.write(INTEN, 2)
    for i in range(8):
        await env.write(TXDATA, 0x10 + i)
        await expect(env, STATUS, status_word(0, 0, i + 1, 0, 0), "txlvl")
    W = await env.write(TXDATA, 0x99)
    await env.cycles(2)
    assert env.rec[W][3] == 0 and env.rec[W + 1][3] == 1
    await expect(env, STATUS, status_word(0, 0, 8, 0, 0))
    await expect(env, ERRSRC, 1)
    await expect(env, INTSTAT, 2)
    await expect(env, ERRSRC, 1)
    assert await env.peek(TXDATA) == 0
    await env.write(INTSTAT, 0x7)
    await expect(env, INTSTAT, 2)
    await env.write(ERRSRC, 0x1E)
    await expect(env, ERRSRC, 1)
    W = await env.write(ERRSRC, 1)
    await env.cycles(2)
    assert env.rec[W][3] == 1 and env.rec[W + 1][3] == 0
    await expect(env, ERRSRC, 0)
    await expect(env, INTSTAT, 0)
    await env.write(TXDATA, 0x98)
    await expect(env, ERRSRC, 1)
    W = await env.write(INTEN, 5)
    await env.cycles(2)
    assert env.rec[W][3] == 1 and env.rec[W + 1][3] == 0
    W = await env.write(INTEN, 2)
    await env.cycles(2)
    assert env.rec[W][3] == 0 and env.rec[W + 1][3] == 1
    await env.write(ERRSRC, 1)
    W = await env.write(CTRL, 0x101)
    await env.cycles(2)
    assert env.rec[W + 1][5] == 0x28
    await expect(env, STATUS, 0x28)
    await expect(env, CTRL, 1)
    for i in range(3):
        await env.write(TXDATA, i)
    await env.write(CTRL, 0x203)
    await expect(env, STATUS, status_word(0, 0, 3, 0, 0))
    await expect(env, CTRL, 3)
    await env.write(CTRL, 0x405)
    await expect(env, STATUS, 0x28)
    await expect(env, CTRL, 5)
    await expect(env, ERRSRC, 0)
    await expect(env, INTSTAT, 0)


@cocotb.test()
async def test_rx_underflow_and_strobes(dut):
    env = await start(dut)
    dut_ = env.dut
    await env.write(INTEN, 2)
    v, e = await env.read(RXDATA)
    assert v == 0
    await env.cycles(2)
    assert env.rec[e][3] == 0 and env.rec[e + 1][3] == 1
    await expect(env, ERRSRC, 2)
    await expect(env, INTSTAT, 2)
    await env.write(ERRSRC, 2)
    await expect(env, ERRSRC, 0)
    await FallingEdge(dut_.PCLK)
    dut_.PSEL.value = 1
    dut_.PENABLE.value = 0
    dut_.PWRITE.value = 0
    dut_.PADDR.value = RXDATA
    for _ in range(3):
        await FallingEdge(dut_.PCLK)
    dut_.PSEL.value = 0
    dut_.PENABLE.value = 1
    for _ in range(3):
        await FallingEdge(dut_.PCLK)
    dut_.PSEL.value = 1
    dut_.PWRITE.value = 1
    dut_.PWDATA.value = 0x55
    await FallingEdge(dut_.PCLK)
    dut_.PSEL.value = 0
    dut_.PENABLE.value = 0
    dut_.PWRITE.value = 0
    dut_.PADDR.value = STATUS
    await expect(env, ERRSRC, 0, "non-transfers")
    await expect(env, STATUS, 0x28)
    v = await env.rd(0x0000101D)
    assert v == 0
    await expect(env, ERRSRC, 2, "alias rxdata")
    for i in range(9):
        await env.write(TXDATA, i)
    await expect(env, ERRSRC, 3)
    await env.write(ERRSRC, 2)
    await expect(env, ERRSRC, 1)
    await env.write(ERRSRC, 1)
    await expect(env, ERRSRC, 0)


@cocotb.test()
async def test_frames_basic(dut):
    env = await start(dut)
    g = random.Random(11)
    cfgs = [
        dict(div=1, css=0, csh=0, csd=0, mode=0, late=0, opcode=0x02, amode=1, addr=0xAB123456,
             dummy=0, dir=1, data=[0xA5, 0x3C, 0xFF]),
        dict(div=0, css=2, csh=3, csd=1, mode=1, late=1, opcode=0x9E, amode=2, addr=0xDEADBEEF,
             dummy=3, dir=0, length=5),
        dict(div=4, css=15, csh=15, csd=15, mode=1, late=0, opcode=0xC7, amode=0, addr=0,
             dummy=15, dir=1, data=[]),
        dict(reset=1, div=2, css=1, csh=0, csd=3, mode=0, late=1, opcode=0x12, amode=2,
             addr=0x80000001, dummy=1, dir=1, data=[g.randrange(256) for _ in range(8)]),
        dict(div=0, css=0, csh=0, csd=0, mode=0, late=0, opcode=0x6B, amode=1, addr=0x00FFFF7E,
             dummy=8, dir=0, length=8),
        dict(div=3, css=4, csh=7, csd=2, mode=1, late=1, opcode=0x0B, amode=0, addr=0,
             dummy=0, dir=0, length=0),
        dict(div=1, css=3, csh=2, csd=5, mode=0, late=1, opcode=0x3B, amode=1, addr=0x00C0FFEE,
             dummy=2, dir=0, length=8),
    ]
    prev = None
    old = None
    for i, c in enumerate(cfgs):
        if c.get("reset"):
            await do_reset(env)
            prev = None
            old = None
        info = await run_cmd(env, c, prev=prev, old_dc=old, tag=f"cfg{i}")
        await finish_cmd(env, info, f"cfg{i}")
        prev = info["R"] + info["D"]
        old = info["n"]


@cocotb.test()
async def test_random_cmds(dut):
    env = await start(dut)
    g = random.Random(2024)
    prev = None
    old = None
    for i in range(12):
        c = rand_cfg(g)
        info = await run_cmd(env, c, prev=prev, old_dc=old, tag=f"rnd{i}")
        await finish_cmd(env, info, f"rnd{i}")
        prev = info["R"] + info["D"]
        old = info["n"]


@cocotb.test()
async def test_div255(dut):
    env = await start(dut)
    c = dict(div=255, css=0, csh=0, csd=0, mode=1, late=0, opcode=0x96, amode=0, addr=0,
             dummy=0, dir=1, data=[])
    info = await run_cmd(env, c, tag="div255")
    await finish_cmd(env, info, "div255")


@cocotb.test()
async def test_read_stall(dut):
    env = await start(dut)
    T, css, csh = 3, 1, 1
    opcode, amode, addr, dummy, n = 0x0B, 1, 0x00ABCDEF, 4, 11
    await configure(env, div=2, css=css, csh=csh, csd=0, mode=0, late=0, addr=addr, length=n, inten=1)
    npre = npre_of(amode, dummy)
    L = await env.write(CMD, GO | opcode | (amode << 8) | (dummy << 12))
    F = L + 1
    _, cells0, _, _ = build_frame(F, T, css, csh, 0, [0] * (npre + 8 * n))
    d8 = cells0[npre + 64]
    v0, e = await env.read(RXDATA, at=d8)
    assert e == d8
    d9 = d8 + 16 * T
    er1 = d9 + 7 * T + 1
    v1, _ = await env.read(RXDATA, at=er1)
    s9 = d9 + 8 * T
    d10 = s9 + 16 * T
    er2 = d10 + 5 * T
    v2, _ = await env.read(RXDATA, at=er2)
    s10 = er2
    R = await env.wait_rises(1)
    await env.cycles(3)
    bits = cmd_bits(opcode, amode, addr, dummy, [0] * n)
    ev, cells, hold, rise = build_frame(F, T, css, csh, 0, bits, {npre + 72: 8, npre + 80: 5})
    assert cells[npre + 72] == s9 and cells[npre + 80] == s10
    assert env.falls[0] == F and R == rise
    check_frame(env, F, ev, rise, 0, "rdstall")
    byts = [sampled_byte(env, cells, npre + 8 * i, T, 0) for i in range(n)]
    assert v0 == byts[0] and v1 == byts[1] and v2 == byts[2], "stall reads"
    busy = Track(0)
    busy.set(L, 1)
    busy.set(R, 0)
    stall = Track(0)
    for a, b in [(d9, 1), (s9, 0), (d10, 1), (s10, 0)]:
        stall.set(a, b)
    rx = Track(0)
    dc = Track(0)
    for i in range(n):
        be = cells[npre + 8 * i + 7] + 2 * T
        rx.add(be, 1)
        dc.add(be, 1)
    for x in (d8, er1, er2):
        rx.add(x, -1)
    check_park(env, STATUS, L + 1, R + 2,
               lambda e: status_word(busy.at(e), stall.at(e), 0, rx.at(e), dc.at(e)), "rdstall STATUS")
    for i in range(3, n):
        v = await env.rd(RXDATA)
        assert v == byts[i], f"byte {i}"
    await expect(env, INTSTAT, 1)
    await expect(env, ERRSRC, 0)
    await expect(env, STATUS, status_word(0, 0, 0, 0, n))


@cocotb.test()
async def test_rxunf_same_edge(dut):
    env = await start(dut)
    T = 2
    await configure(env, div=1, css=0, csh=0, csd=0, mode=0, late=0, length=2, inten=0)
    L = await env.write(CMD, GO | 0x03)
    F = L + 1
    bits = cmd_bits(0x03, 0, 0, 0, [0, 0])
    ev, cells, hold, rise = build_frame(F, T, 0, 0, 0, bits)
    be0 = cells[15] + 2 * T
    be1 = cells[23] + 2 * T
    v, e = await env.read(RXDATA, at=be0)
    assert v == 0
    R = await env.wait_rises(1)
    await env.cycles(3)
    assert R == rise
    check_frame(env, F, ev, rise, 0, "rxunf")
    busy = Track(0)
    busy.set(L, 1)
    busy.set(R, 0)
    rx = Track(0)
    rx.add(be0, 1)
    rx.add(be1, 1)
    check_park(env, STATUS, L + 1, R + 2,
               lambda e: status_word(busy.at(e), 0, 0, rx.at(e), rx.at(e)), "rxunf STATUS")
    await expect(env, ERRSRC, 2)
    for i in range(2):
        v = await env.rd(RXDATA)
        assert v == sampled_byte(env, cells, 8 + 8 * i, T, 0)
    await expect(env, INTSTAT, 3)


@cocotb.test()
async def test_tx_stall(dut):
    env = await start(dut)
    T, css, csh = 4, 0, 2
    opcode, dummy, n = 0x32, 2, 4
    await configure(env, div=3, css=css, csh=csh, csd=0, mode=1, late=0, length=n, inten=1)
    await env.write(TXDATA, 0xC3)
    npre = npre_of(0, dummy)
    L = await env.write(CMD, GO | opcode | (dummy << 12) | (1 << 16))
    F = L + 1
    _, cells0, _, _ = build_frame(F, T, css, csh, 1, [0] * (npre + 8 * n))
    d0 = cells0[npre]
    d1 = cells0[npre + 8]
    await env.write(TXDATA, 0x5A, at=d1)
    s1 = d1 + T
    d2 = s1 + 16 * T
    w2 = d2 + 3 * T
    await env.write(TXDATA, 0x96, at=w2)
    s2 = w2 + T
    d3 = s2 + 16 * T
    w3 = d3 + 2 * T + 1
    await env.write(TXDATA, 0x0F, at=w3)
    s3 = d3 + 3 * T
    R = await env.wait_rises(1)
    await env.cycles(3)
    data = [0xC3, 0x5A, 0x96, 0x0F]
    bits = cmd_bits(opcode, 0, 0, dummy, data)
    ev, cells, hold, rise = build_frame(F, T, css, csh, 1, bits, {npre + 8: 1, npre + 16: 4, npre + 24: 3})
    assert cells[npre + 8] == s1 and cells[npre + 16] == s2 and cells[npre + 24] == s3
    assert env.falls[0] == F and R == rise
    check_frame(env, F, ev, rise, 1, "txstall")
    tx = Track(1)
    for a, b in [(d0, -1), (d1, 1), (s1, -1), (w2, 1), (s2, -1), (w3, 1), (s3, -1)]:
        tx.add(a, b)
    stall = Track(0)
    for a, b in [(d1, 1), (s1, 0), (d2, 1), (s2, 0), (d3, 1), (s3, 0)]:
        stall.set(a, b)
    dc = Track(0)
    for i in range(n):
        dc.add(cells[npre + 8 * i + 7] + 2 * T, 1)
    busy = Track(0)
    busy.set(L, 1)
    busy.set(R, 0)
    check_park(env, STATUS, L + 1, R + 2,
               lambda e: status_word(busy.at(e), stall.at(e), tx.at(e), 0, dc.at(e)), "txstall STATUS")
    await expect(env, INTSTAT, 1)
    await expect(env, ERRSRC, 0)


@cocotb.test()
async def test_txovf_and_flush_same_edge(dut):
    env = await start(dut)
    g = random.Random(99)
    T = 2
    await configure(env, div=1, css=0, csh=0, csd=0, mode=0, length=8, inten=0)
    data = [g.randrange(256) for _ in range(8)]
    for b in data:
        await env.write(TXDATA, b)
    L = await env.write(CMD, GO | 0x02 | (1 << 16))
    F = L + 1
    ev, cells, hold, rise = build_frame(F, T, 0, 0, 0, cmd_bits(0x02, 0, 0, 0, data))
    d0 = cells[8]
    await env.write(TXDATA, 0xEE, at=d0)
    R = await env.wait_rises(1)
    await env.cycles(3)
    assert R == rise
    check_frame(env, F, ev, rise, 0, "txovf")
    tx = Track(8)
    dc = Track(0)
    for i in range(8):
        tx.add(cells[8 + 8 * i], -1)
        dc.add(cells[8 + 8 * i + 7] + 2 * T, 1)
    busy = Track(0)
    busy.set(L, 1)
    busy.set(R, 0)
    check_park(env, STATUS, L + 1, R + 2,
               lambda e: status_word(busy.at(e), 0, tx.at(e), 0, dc.at(e)), "txovf STATUS")
    await expect(env, ERRSRC, 1)
    await expect(env, INTSTAT, 3)
    # part B: TX flush at same edge as controller take
    await do_reset(env)
    csh = 3
    await configure(env, div=1, css=0, csh=csh, csd=0, mode=0, length=2, inten=0)
    for b in (0x11, 0x22, 0x33):
        await env.write(TXDATA, b)
    L = await env.write(CMD, GO | 0x02 | (1 << 16))
    F = L + 1
    ev, cells, hold, _ = build_frame(F, T, 0, csh, 0, cmd_bits(0x02, 0, 0, 0, [0x11]))
    d0 = cells[8]
    d1 = hold
    await env.write(CTRL, 0x101, at=d0)
    X = d1 + 3 * T + 1
    await env.write(CTRL, 0x401, at=X)
    R = await env.wait_rises(1)
    await env.cycles(3)
    rise = X + (csh + 1) * T
    assert R == rise
    check_frame(env, F, truncate(ev, X, 0), rise, 0, "txflush")
    tx = Track(3)
    tx.set(d0, 0)
    stall = Track(0)
    stall.set(d1, 1)
    stall.set(X, 0)
    dc = Track(0)
    dc.add(d1, 1)
    busy = Track(0)
    busy.set(L, 1)
    busy.set(R, 0)
    check_park(env, STATUS, L + 1, R + 2,
               lambda e: status_word(busy.at(e), stall.at(e), tx.at(e), 0, dc.at(e)), "txflush STATUS")
    await expect(env, ERRSRC, 0x10)
    await expect(env, INTSTAT, 2)
    await expect(env, CTRL, 1)


@cocotb.test()
async def test_abort_in_cells(dut):
    env = await start(dut)
    T, css, csh = 3, 0, 2
    opcode, amode, addr, n = 0x03, 2, 0x89ABCDEF, 4
    await configure(env, div=2, css=css, csh=csh, csd=0, mode=1, late=1, addr=addr, length=n, inten=2)
    npre = npre_of(amode, 0)
    L = await env.write(CMD, GO | opcode | (amode << 8))
    F = L + 1
    ev, cells, hold, _ = build_frame(F, T, css, csh, 1, cmd_bits(opcode, amode, addr, 0, [0] * n))
    be0 = cells[npre + 7] + 2 * T
    X = cells[npre + 15] + 2 * T
    await env.write(CTRL, 0x407, at=X)
    R = await env.wait_rises(1)
    await env.cycles(3)
    rise = X + (csh + 1) * T
    assert R == rise
    check_frame(env, F, truncate(ev, X, 1), rise, 1, "abort cells")
    busy = Track(0)
    busy.set(L, 1)
    busy.set(R, 0)
    rx = Track(0)
    rx.set(be0, 1)
    rx.set(X, 0)
    dc = Track(0)
    dc.add(be0, 1)
    check_park(env, STATUS, L + 1, R + 2,
               lambda e: status_word(busy.at(e), 0, 0, rx.at(e), dc.at(e)), "abort cells STATUS")
    assert env.rec[R][3] == 0 and env.rec[R + 1][3] == 1
    await expect(env, ERRSRC, 0x10)
    await expect(env, INTSTAT, 2)
    await expect(env, CTRL, 7)
    await expect(env, STATUS, status_word(0, 0, 0, 0, 1))


@cocotb.test()
async def test_abort_in_setup(dut):
    env = await start(dut)
    T, csh = 2, 1
    await configure(env, div=1, css=10, csh=csh, csd=0, mode=1, length=4, inten=0)
    for b in range(4):
        await env.write(TXDATA, 0xF0 + b)
    env.park = ERRSRC
    L = await env.write(CMD, GO | 0x02 | (1 << 16))
    F = L + 1
    X = F + 5
    await env.write(CTRL, 0x403, at=X)
    R = await env.wait_rises(1)
    await env.cycles(3)
    rise = X + (csh + 1) * T
    assert R == rise
    check_frame(env, F, {F: (1, None), X: (1, None)}, rise, 1, "abort setup")
    check_park(env, ERRSRC, L + 1, R + 2, lambda e: 0x10 if e >= R else 0, "abort setup ERRSRC")
    env.park = STATUS
    await expect(env, STATUS, status_word(0, 0, 0, 0, 0))
    await expect(env, INTSTAT, 2)


@cocotb.test()
async def test_abort_in_hold(dut):
    env = await start(dut)
    T, csh = 2, 6
    await configure(env, div=1, css=0, csh=csh, csd=0, mode=0, length=1, inten=0)
    await env.write(TXDATA, 0x5C)
    L = await env.write(CMD, GO | 0x02 | (1 << 16))
    F = L + 1
    ev, cells, hold, rise = build_frame(F, T, 0, csh, 0, cmd_bits(0x02, 0, 0, 0, [0x5C]))
    await env.write(CTRL, 0x401, at=hold + 3)
    await env.write(ERRSRC, 0x10, at=rise)
    await env.cycles(3)
    assert env.rises[0] == rise
    check_frame(env, F, ev, rise, 0, "abort hold")
    await expect(env, ERRSRC, 0x10)
    await expect(env, INTSTAT, 2)
    await expect(env, STATUS, status_word(0, 0, 0, 0, 1))
    await env.write(ERRSRC, 0x10)
    await expect(env, ERRSRC, 0)
    await expect(env, INTSTAT, 0)


@cocotb.test()
async def test_abort_at_rise(dut):
    env = await start(dut)
    T = 1
    await configure(env, div=0, css=0, csh=0, csd=0, mode=0, late=0, length=1, inten=0)
    L = await env.write(CMD, GO | 0x03)
    F = L + 1
    ev, cells, hold, rise = build_frame(F, T, 0, 0, 0, cmd_bits(0x03, 0, 0, 0, [0]))
    await env.write(CTRL, 0x401, at=rise)
    await env.cycles(3)
    assert env.rises[0] == rise
    check_frame(env, F, ev, rise, 0, "abort rise")
    assert (env.rec[rise + 1][5] & 1) == 0
    await expect(env, ERRSRC, 0x10)
    await expect(env, INTSTAT, 2)
    await expect(env, STATUS, status_word(0, 0, 0, 0, 1))


@cocotb.test()
async def test_abort_waiting(dut):
    env = await start(dut)
    T = 4
    await configure(env, div=3, css=0, csh=0, csd=15, mode=0, length=0, inten=0)
    L1 = await env.write(CMD, GO | 0x06 | (1 << 16))
    R1 = await env.wait_rises(1)
    await env.write(TXDATA, 1)
    await env.write(TXDATA, 2)
    await env.write(LEN, 2)
    L2 = await env.write(CMD, GO | 0x02 | (1 << 16))
    X = R1 + 16 * T
    assert X >= L2 + 3
    nf = len(env.falls)
    await env.write(CTRL, 0x401, at=X)
    await env.cycles(100)
    assert len(env.falls) == nf
    for e in range(R1, X + 90):
        assert env.rec[e][0] == 1
    busy = Track(0)
    busy.set(L2, 1)
    busy.set(X, 0)
    tx = Track(2)
    tx.set(X, 0)
    check_park(env, STATUS, L2 + 1, X + 80,
               lambda e: status_word(busy.at(e), 0, tx.at(e), 0, 0), "abort wait STATUS")
    await expect(env, ERRSRC, 0x10)
    await expect(env, INTSTAT, 3)
    await env.write(LEN, 0)
    L3 = await env.write(CMD, GO | 0x9F | (1 << 16))
    await env.wait_rises(2)
    assert env.falls[-1] == L3 + 1


@cocotb.test()
async def test_abort_polling(dut):
    env = await start(dut)
    await configure(env, div=0, css=0, csh=0, csd=0, mode=0, inten=0)
    await env.write(POLLCFG, 0 | (0 << 3) | (0 << 8) | (300 << 16))
    env.miso_const = 1
    bits = cmd_bits(0x05, 0, 0, 0, [0])
    L = await env.write(CMD, GO | 0x05 | (1 << 17))
    R1 = await env.wait_rises(1, limit=500)
    F1 = env.falls[0]
    assert F1 == L + 1
    ev, cells, hold, rise = build_frame(F1, 1, 0, 0, 0, bits)
    assert R1 == rise
    be = cells[15] + 2
    X = await env.write(CTRL, 0x401, at=R1 + 100)
    await env.cycles(400)
    assert len(env.falls) == 1
    busy = Track(0)
    busy.set(L, 1)
    busy.set(X, 0)
    dc = Track(0)
    dc.add(be, 1)
    check_park(env, STATUS, L + 1, X + 300,
               lambda e: status_word(busy.at(e), 0, 0, 0, dc.at(e)), "poll abort STATUS")
    await expect(env, POLLSTAT, (1 << 8) | 0xFF)
    await expect(env, ERRSRC, 0x10)
    await expect(env, INTSTAT, 2)
    await env.write(ERRSRC, 0x10)
    L2 = await env.write(CMD, GO | 0x05 | (1 << 17))
    F2 = L2 + 1
    X2 = await env.write(CTRL, 0x401, at=F2 + 5)
    await env.cycles(400)
    assert len(env.falls) == 2 and len(env.rises) == 2
    assert env.falls[1] == F2 and env.rises[1] == X2 + 1
    ev, cells, hold, rise = build_frame(F2, 1, 0, 0, 0, bits)
    check_frame(env, F2, truncate(ev, X2, 0), X2 + 1, 0, "poll abort frame")
    await expect(env, POLLSTAT, 0xFF)
    await expect(env, ERRSRC, 0x10)
    await expect(env, STATUS, status_word(0, 0, 0, 0, 0))
    await expect(env, INTSTAT, 2)


@cocotb.test()
async def test_poll_match(dut):
    env = await start(dut)
    T, css, csh, csd = 2, 0, 1, 2
    D = (csd + 1) * T
    interval = 40
    opcode, amode, addr, dummy, late = 0x05, 1, 0x00123456, 2, 1
    seq = [0xFF, 0x20, 0x3F, 0xDF]
    await configure(env, div=T - 1, css=css, csh=csh, csd=csd, mode=0, late=late, addr=addr,
                    length=5, inten=1)
    await env.write(POLLCFG, 5 | (0 << 3) | (10 << 8) | (interval << 16) | 0xF0)
    await expect(env, POLLCFG, 5 | (10 << 8) | (interval << 16))
    await env.write(TXDATA, 0x11)
    await env.write(TXDATA, 0x22)
    npre = npre_of(amode, dummy)
    env.poll_plan = dict(T=T, css=css, npre=npre, late=late, bytes=seq, idx=0)
    env.park = POLLSTAT
    L = await env.write(CMD, GO | opcode | (amode << 8) | (dummy << 12) | (1 << 16) | (1 << 17))
    await env.write(POLLCFG, 0x00000108)
    await env.write(LEN, 0)
    await env.write(ADDR, 0)
    R3 = await env.wait_rises(4, limit=3000)
    await env.cycles(150)
    assert len(env.falls) == 4
    bits = cmd_bits(opcode, amode, addr, dummy, [0])
    cnt = Track(0)
    last = Track(0)
    prevR = None
    for k in range(4):
        F = env.falls[k]
        expF = L + 1 if k == 0 else prevR + max(D, interval)
        assert F == expF, f"poll frame {k} start"
        ev, cells, hold, rise = build_frame(F, T, css, csh, 0, bits)
        assert env.rises[k] == rise
        check_frame(env, F, ev, rise, 0, f"poll{k}")
        b = sampled_byte(env, cells, npre, T, late)
        assert b == seq[k]
        be = cells[npre + 7] + 2 * T
        cnt.add(be, 1)
        last.set(be, b)
        prevR = rise
    check_park(env, POLLSTAT, L + 1, R3 + 2, lambda e: (cnt.at(e) << 8) | last.at(e), "POLLSTAT")
    for e in range(L + 1, R3 + 1):
        assert env.rec[e][3] == 0
    assert env.rec[R3 + 1][3] == 1
    env.park = STATUS
    env.poll_plan = None
    await expect(env, STATUS, status_word(0, 0, 2, 0, 4))
    await expect(env, INTSTAT, 1)
    await expect(env, ERRSRC, 0)
    await expect(env, POLLSTAT, (4 << 8) | 0xDF)
    await expect(env, POLLCFG, 0x00000108)


@cocotb.test()
async def test_poll_timeout(dut):
    env = await start(dut)
    T, css, csh, csd = 1, 1, 0, 5
    D = 6
    seq = [0x00, 0xFB, 0x13]
    await configure(env, div=0, css=css, csh=csh, csd=csd, mode=1, late=0, inten=4)
    await env.write(POLLCFG, 2 | (1 << 3) | (3 << 8))
    env.poll_plan = dict(T=1, css=css, npre=8, late=0, bytes=seq, idx=0)
    env.park = INTSTAT
    L = await env.write(CMD, GO | 0x05 | (1 << 17))
    R = await env.wait_rises(3, limit=2000)
    await env.cycles(100)
    assert len(env.falls) == 3
    bits = cmd_bits(0x05, 0, 0, 0, [0])
    prevR = None
    for k in range(3):
        F = env.falls[k]
        expF = L + 1 if k == 0 else prevR + D
        assert F == expF, f"timeout frame {k}"
        ev, cells, hold, rise = build_frame(F, T, css, csh, 1, bits)
        assert env.rises[k] == rise
        check_frame(env, F, ev, rise, 1, f"to{k}")
        assert sampled_byte(env, cells, 8, T, 0) == seq[k]
        prevR = rise
    check_park(env, INTSTAT, L + 1, R + 2, lambda e: 4 if e >= R else 0, "INTSTAT timeout")
    assert env.rec[R][3] == 0 and env.rec[R + 1][3] == 1
    env.park = STATUS
    env.poll_plan = None
    await expect(env, POLLSTAT, (3 << 8) | 0x13)
    await expect(env, STATUS, status_word(0, 0, 0, 0, 3))
    await expect(env, ERRSRC, 0)
    await env.write(INTSTAT, 1)
    await expect(env, INTSTAT, 4)
    W = await env.write(INTSTAT, 4)
    await env.cycles(2)
    assert env.rec[W][3] == 1 and env.rec[W + 1][3] == 0
    await expect(env, INTSTAT, 0)
    env.poll_plan = dict(T=1, css=css, npre=8, late=0, bytes=[0x04], idx=0)
    await env.write(INTEN, 1)
    L2 = await env.write(CMD, GO | 0x05 | (1 << 17))
    v = await env.rd(POLLSTAT)
    assert v == 0x13, f"POLLSTAT after start {v:#x}"
    await env.wait_rises(4, limit=500)
    F2 = env.falls[3]
    assert F2 == max(L2 + 1, R + D)
    ev, cells, hold, rise = build_frame(F2, T, css, csh, 1, bits)
    assert env.rises[3] == rise
    check_frame(env, F2, ev, rise, 1, "poll2")
    await env.cycles(60)
    assert len(env.falls) == 4
    env.poll_plan = None
    await expect(env, INTSTAT, 1)
    await expect(env, POLLSTAT, (1 << 8) | 0x04)
    await expect(env, STATUS, status_word(0, 0, 0, 0, 1))


@cocotb.test()
async def test_poll_maxpoll_one(dut):
    env = await start(dut)
    await configure(env, div=0, css=0, csh=0, csd=0, mode=0, late=0, inten=5)
    await env.write(POLLCFG, 4 | (1 << 3) | (1 << 8))
    env.poll_plan = dict(T=1, css=0, npre=8, late=0, bytes=[0x10], idx=0)
    await env.write(CMD, GO | 0x05 | (1 << 17))
    await env.wait_rises(1, limit=500)
    await env.cycles(40)
    assert len(env.falls) == 1
    await expect(env, INTSTAT, 1)
    env.poll_plan = dict(T=1, css=0, npre=8, late=0, bytes=[0xEF], idx=0)
    await env.write(CMD, GO | 0x05 | (1 << 17))
    await env.wait_rises(2, limit=500)
    await env.cycles(40)
    assert len(env.falls) == 2
    env.poll_plan = None
    await expect(env, INTSTAT, 5)
    await expect(env, POLLSTAT, (1 << 8) | 0xEF)


@cocotb.test()
async def test_poll_count_wrap(dut):
    env = await start(dut)
    await configure(env, div=0, css=0, csh=0, csd=0, mode=0, late=0, inten=7)
    await env.write(POLLCFG, 7 | (1 << 3))
    env.miso_const = 0
    env.park = POLLSTAT
    L = await env.write(CMD, GO | 0x05 | (1 << 17))
    await env.wait_rises(258, limit=12000)
    X = await env.write(CTRL, 0x401)
    await env.cycles(60)
    env.park = STATUS
    fl = list(env.falls)
    rs = list(env.rises)
    assert fl[0] == L + 1
    bits = cmd_bits(0x05, 0, 0, 0, [0])
    for k in range(2):
        ev, cells, hold, rise = build_frame(fl[k], 1, 0, 0, 0, bits)
        check_frame(env, fl[k], ev, rise, 0, f"wrap{k}")
    for k in range(258):
        assert rs[k] == fl[k] + 34, f"frame {k} length"
        if k + 1 < len(fl):
            assert fl[k + 1] == rs[k] + 1, f"frame {k + 1} start"
        r = env.rec[rs[k]]
        if r[4] == POLLSTAT:
            assert r[5] == ((k + 1) & 0xFF) << 8, f"COUNT at frame {k}: {r[5]:#x}"
    assert fl[-1] < X
    for e in range(L + 1, X + 1):
        assert env.rec[e][3] == 0
    cnt = sum(1 for f in fl if f + 33 < X)
    await expect(env, STATUS, status_word(0, 0, 0, 0, cnt))
    await expect(env, POLLSTAT, (cnt & 0xFF) << 8)
    await expect(env, INTSTAT, 2)
    await expect(env, ERRSRC, 0x10)


@cocotb.test()
async def test_capture_and_deselect(dut):
    env = await start(dut)
    await configure(env, div=3, css=0, csh=0, csd=7, mode=0, inten=0)
    L1 = await env.write(CMD, GO | 0xA5 | (1 << 16))
    R1 = await env.wait_rises(1)
    ev, cells, hold, rise = build_frame(L1 + 1, 4, 0, 0, 0, obits(0xA5, 8))
    assert env.falls[0] == L1 + 1 and R1 == rise
    await env.cycles(2)
    check_frame(env, L1 + 1, ev, rise, 0, "f1")
    await env.write(CLKDIV, 0)
    await env.write(CSTIME, 1 | (2 << 8) | (15 << 16))
    L2 = await env.write(CMD, GO | 0x3C | (1 << 16))
    F2 = max(L2 + 1, R1 + 32)
    assert F2 >= L2 + 3
    await env.write(CTRL, 3, at=F2)
    R2 = await env.wait_rises(2)
    await env.cycles(2)
    ev, cells, hold, rise = build_frame(F2, 1, 1, 2, 0, obits(0x3C, 8))
    assert env.falls[1] == F2 and R2 == rise
    check_frame(env, F2, ev, rise, 1, "f2")
    L3 = await env.write(CMD, GO | 0x81 | (1 << 16))
    F3 = max(L3 + 1, R2 + 16)
    assert F3 >= L3 + 3
    await env.write(CLKDIV, 7, at=F3)
    R3 = await env.wait_rises(3)
    await env.cycles(2)
    ev, cells, hold, rise = build_frame(F3, 1, 1, 2, 1, obits(0x81, 8))
    assert env.falls[2] == F3 and R3 == rise
    check_frame(env, F3, ev, rise, 1, "f3")
    for e in range(R2, F3):
        assert env.rec[e][1] == 1
    L4 = await env.write(CMD, GO | 0x42 | (1 << 16))
    F4 = max(L4 + 1, R3 + 16)
    R4 = await env.wait_rises(4)
    await env.cycles(2)
    ev, cells, hold, rise = build_frame(F4, 8, 1, 2, 1, obits(0x42, 8))
    assert env.falls[3] == F4 and R4 == rise
    check_frame(env, F4, ev, rise, 1, "f4")
    W = await env.write(CTRL, 1)
    await env.cycles(2)
    assert env.rec[W][1] == 1 and env.rec[W + 1][1] == 0
    W = await env.write(CTRL, 3)
    await env.cycles(2)
    assert env.rec[W][1] == 0 and env.rec[W + 1][1] == 1


@cocotb.test()
async def test_cmdbusy_badcmd(dut):
    env = await start(dut)
    await env.write(INTEN, 2)
    L = await env.write(CMD, GO | 0x9F | (1 << 8) | (3 << 12) | (1 << 16))
    await env.cycles(20)
    for e in range(L, L + 18):
        assert env.rec[e][0] == 1
    assert env.rec[L][3] == 0 and env.rec[L + 1][3] == 1
    await expect(env, ERRSRC, 8)
    await expect(env, INTSTAT, 2)
    await expect(env, CMD, 0x1319F)
    await expect(env, STATUS, 0x28)
    await env.write(INTSTAT, 2)
    await expect(env, INTSTAT, 2)
    await env.write(ERRSRC, 8)
    await expect(env, ERRSRC, 0)
    await env.write(CTRL, 1)
    L = await env.write(CMD, GO | (3 << 8) | 0x05)
    await env.cycles(20)
    for e in range(L, L + 18):
        assert env.rec[e][0] == 1
    await expect(env, ERRSRC, 8)
    await expect(env, CMD, 0x305)
    await env.write(ERRSRC, 0xFF)
    await expect(env, ERRSRC, 0)
    assert len(env.falls) == 0
    T = 4
    await configure(env, div=3, css=0, csh=0, csd=0, mode=0, addr=0x010203, length=2, inten=0)
    await env.write(TXDATA, 0xAA)
    await env.write(TXDATA, 0x55)
    L = await env.write(CMD, GO | 0x02 | (1 << 8) | (1 << 16))
    F = L + 1
    await env.write(ADDR, 0xFFFFFFFF)
    await env.write(LEN, 7)
    await env.write(CLKDIV, 0)
    await env.write(CSTIME, 0xF0F0F)
    await env.write(CTRL, 0)
    await env.write(CMD, GO | (3 << 8) | 0xFF)
    await expect(env, ERRSRC, 4)
    await env.write(CMD, GO | 0x9F | (2 << 8) | (1 << 16) | (1 << 17))
    await expect(env, ERRSRC, 4)
    await expect(env, CMD, 0x3029F)
    R = await env.wait_rises(1)
    await env.cycles(2)
    ev, cells, hold, rise = build_frame(F, T, 0, 0, 0, cmd_bits(0x02, 1, 0x010203, 0, [0xAA, 0x55]))
    assert env.falls[0] == F and R == rise
    check_frame(env, F, ev, rise, 0, "busy frame")
    await expect(env, INTSTAT, 3)
    await env.write(CMD, GO | 0x02)
    await env.cycles(30)
    assert len(env.falls) == 1
    await expect(env, ERRSRC, 0xC)
    await env.write(ERRSRC, 0x1F)
    await expect(env, ERRSRC, 0)
    await env.write(INTSTAT, 1)
    await expect(env, INTSTAT, 0)


@cocotb.test()
async def test_done_w1c_same_edge(dut):
    env = await start(dut)
    T = 2
    await configure(env, div=1, css=0, csh=0, csd=0, mode=0, inten=1)
    L = await env.write(CMD, GO | 0x06 | (1 << 16))
    F = L + 1
    ev, cells, hold, rise = build_frame(F, T, 0, 0, 0, obits(0x06, 8))
    await env.write(INTSTAT, 1, at=rise)
    await env.cycles(3)
    assert env.rises[0] == rise
    check_frame(env, F, ev, rise, 0, "done w1c")
    assert env.rec[rise + 1][3] == 1
    await expect(env, INTSTAT, 1)
    await env.write(INTSTAT, 4)
    await expect(env, INTSTAT, 1)
    await env.write(INTSTAT, 0xFFFFFFFE)
    await expect(env, INTSTAT, 1)
    W = await env.write(INTSTAT, 1)
    await env.cycles(2)
    assert env.rec[W][3] == 1 and env.rec[W + 1][3] == 0
    await expect(env, INTSTAT, 0)


@cocotb.test()
async def test_async_reset(dut):
    env = await start(dut)
    await env.write(INTEN, 2)
    await env.rd(RXDATA)
    await configure(env, div=1, css=3, csh=1, csd=15, mode=1, late=1, length=3, inten=2)
    for b in (1, 2, 3):
        await env.write(TXDATA, b)
    L = await env.write(CMD, GO | 0xFF | (1 << 16))
    F = L + 1
    await env.until(F + 14)
    await FallingEdge(dut.PCLK)
    r = env.rec[env.edge]
    assert r[0] == 0 and r[2] == 1 and r[3] == 1
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert sv(dut.cs_n_o) == 1 and sv(dut.sck_o) == 0 and sv(dut.mosi_o) == 0 and sv(dut.IRQ) == 0
    assert sv(dut.PREADY) == 1
    for a, v in [(STATUS, 0x28), (CLKDIV, 4), (CSTIME, 0x30101), (CTRL, 0), (INTEN, 0),
                 (ERRSRC, 0), (INTSTAT, 0), (ID, ID_VAL)]:
        dut.PADDR.value = a
        await Timer(1, "ns")
        assert sv(dut.PRDATA) == v, f"in reset reg {a:#x}"
    await ClockCycles(dut.PCLK, 3)
    assert sv(dut.cs_n_o) == 1 and sv(dut.sck_o) == 0 and sv(dut.mosi_o) == 0 and sv(dut.IRQ) == 0
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = STATUS
    dut.PRESETn.value = 1
    env.falls.clear()
    env.rises.clear()
    await expect(env, STATUS, 0x28)
    c = dict(div=1, css=0, csh=1, csd=0, mode=0, late=0, opcode=0x02, amode=0, addr=0,
             dummy=0, dir=1, data=[0x3A])
    info = await run_cmd(env, c, tag="after reset")
    await finish_cmd(env, info, "after reset")
