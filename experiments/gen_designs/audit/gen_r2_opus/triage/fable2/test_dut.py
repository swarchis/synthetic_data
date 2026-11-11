import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer
from cocotb.utils import get_sim_steps, get_sim_time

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
GO = 1 << 31

RESET_VALS = [
    (0x00, 0), (0x04, 4), (0x08, 0x00030101), (0x0C, 0), (0x10, 0), (0x14, 0), (0x18, 0), (0x1C, 0),
    (0x20, 0x28), (0x24, 0x01000000), (0x28, 0), (0x2C, 0), (0x30, 0), (0x34, 0), (0x38, 0x53460102),
    (0x3C, 0),
]


# ----------------------------------------------------------------------------
# pure helpers
# ----------------------------------------------------------------------------
def cmdword(opcode, amode=0, dummy=0, wr=0, poll=0, go=1):
    v = (opcode & 0xFF) | (amode << 8) | (dummy << 12) | (wr << 16) | (poll << 17)
    if go:
        v |= GO
    return v


def mk(div, css, csh, csd, mode, late):
    return dict(T=div + 1, css=css, csh=csh, csd=csd, mode=mode, late=late)


def statusword(busy=0, stall=0, tx=0, rx=0, dc=0):
    v = busy | (stall << 1) | (tx << 8) | (rx << 12) | (dc << 16)
    if tx == 8:
        v |= 4
    if tx == 0:
        v |= 8
    if rx == 8:
        v |= 0x10
    if rx == 0:
        v |= 0x20
    return v


def cellbits(opcode, amode, addr, dummy, data):
    bits = [(opcode >> i) & 1 for i in range(7, -1, -1)]
    if amode == 1:
        bits += [(addr >> i) & 1 for i in range(23, -1, -1)]
    elif amode == 2:
        bits += [(addr >> i) & 1 for i in range(31, -1, -1)]
    bits += [0] * dummy
    for b in data:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    return bits


def frame(F, T, mode, css, csh, bits, pauses=None, mode_end=None):
    """Expected (cs, sck, mosi) after each edge F..R; returns (exp, R, cell start edges)."""
    exp = {}
    starts = []
    st = {"h": 0}

    def put(n, sck, mosi):
        base = F + st["h"] * T
        for i in range(n * T):
            exp[base + i] = (0, sck, mosi)
        st["h"] += n

    put(css + 1, mode, 0)
    last = 0
    for k, b in enumerate(bits):
        if pauses and k in pauses:
            put(pauses[k], mode, last)
        starts.append(F + st["h"] * T)
        put(1, 0, b)
        put(1, 1, b)
        last = b
    put(csh + 1, mode, last)
    R = F + st["h"] * T
    exp[R] = (1, mode if mode_end is None else mode_end, 0)
    return exp, R, starts


def abort_exp(exp, X, T, csh, mode):
    out = {}
    for e in exp:
        if e < X:
            out[e] = exp[e]
    m = out[X - 1][2]
    R = X + (csh + 1) * T
    for e in range(X, R):
        out[e] = (0, mode, m)
    out[R] = (1, mode, 0)
    return out, R


def stepv(seq, e):
    v = None
    for ed, val in seq:
        if ed <= e:
            v = val
        else:
            break
    return v


def cnt(base, lo, evs):
    out = [(lo, base)]
    v = base
    for ed, d in sorted(evs, key=lambda x: x[0]):
        if d is None:
            v = 0
        else:
            v = v + d
        out.append((ed, v))
    return out


def check_out(env, exp, tag):
    for e in sorted(exp):
        if e in env.out:
            assert env.out[e][:3] == exp[e], f"{tag}: edge {e}: (cs,sck,mosi)={env.out[e][:3]} exp {exp[e]}"


def check_idle(env, lo, hi, mode, tag):
    for e in range(lo, hi + 1):
        if e in env.out:
            assert env.out[e][:3] == (1, mode, 0), f"{tag}: idle edge {e}: {env.out[e][:3]} exp (1,{mode},0)"


def rxbyte(env, starts, first, T, late):
    v = 0
    for i in range(8):
        E = starts[first + i] + (2 * T if late else T)
        v = (v << 1) | env.miso[E - 2]
    return v


def chk(env, lo, hi, tag, busy=None, stall=None, txl=None, rxl=None, dc=None, pc=None, pl=None,
        ib=None, er=None):
    for e in range(lo, hi + 1):
        if e not in env.st:
            continue
        st = env.st[e]
        ps = env.ps[e]
        assert ((st >> 6) & 3) == 0, f"{tag}: edge {e}: STATUS[7:6] nonzero"
        if busy is not None:
            assert (st & 1) == stepv(busy, e), f"{tag}: edge {e}: BUSY={st & 1}"
        if stall is not None:
            assert ((st >> 1) & 1) == stepv(stall, e), f"{tag}: edge {e}: STALL={(st >> 1) & 1}"
        if txl is not None:
            t = stepv(txl, e)
            assert ((st >> 8) & 0xF) == t, f"{tag}: edge {e}: TXLVL={(st >> 8) & 0xF} exp {t}"
            assert ((st >> 2) & 1) == (1 if t == 8 else 0), f"{tag}: edge {e}: TXFULL"
            assert ((st >> 3) & 1) == (1 if t == 0 else 0), f"{tag}: edge {e}: TXEMPTY"
        if rxl is not None:
            t = stepv(rxl, e)
            assert ((st >> 12) & 0xF) == t, f"{tag}: edge {e}: RXLVL={(st >> 12) & 0xF} exp {t}"
            assert ((st >> 4) & 1) == (1 if t == 8 else 0), f"{tag}: edge {e}: RXFULL"
            assert ((st >> 5) & 1) == (1 if t == 0 else 0), f"{tag}: edge {e}: RXEMPTY"
        if dc is not None:
            t = stepv(dc, e) & 0xFFFF
            assert (st >> 16) == t, f"{tag}: edge {e}: DCOUNT={st >> 16} exp {t}"
        assert (ps >> 16) == 0, f"{tag}: edge {e}: POLLSTAT upper bits"
        if pc is not None:
            t = stepv(pc, e) & 0xFF
            assert ((ps >> 8) & 0xFF) == t, f"{tag}: edge {e}: COUNT={(ps >> 8) & 0xFF} exp {t}"
        if pl is not None:
            t = stepv(pl, e)
            assert (ps & 0xFF) == t, f"{tag}: edge {e}: LAST={ps & 0xFF:#x} exp {t:#x}"
        if er is not None:
            t = stepv(er, e)
            assert env.er[e] == t, f"{tag}: edge {e}: ERRSRC={env.er[e]:#x} exp {t:#x}"
        if ib is not None:
            t = stepv(ib, e) | (2 if env.er[e] else 0)
            assert env.it[e] == t, f"{tag}: edge {e}: INTSTAT={env.it[e]:#x} exp {t:#x}"


# ----------------------------------------------------------------------------
# environment
# ----------------------------------------------------------------------------
class Env:
    def now(self):
        t = int(get_sim_time("step"))
        return (t - self.t0 + self.per // 4) // self.per

    def off(self):
        return (int(get_sim_time("step")) - self.t0) % self.per

    async def monitor(self):
        d = self.dut
        while True:
            await FallingEdge(d.PCLK)
            k = self.now()
            self.out[k] = (int(d.cs_n_o.value), int(d.sck_o.value), int(d.mosi_o.value), int(d.IRQ.value))
            assert int(d.PREADY.value) == 1, "PREADY must always be 1"
            if (k + 1) in self.plan:
                v = self.plan[k + 1]
            elif self.mconst is not None:
                v = self.mconst
            else:
                v = self.rng.getrandbits(1)
            d.miso_i.value = v
            self.miso[k + 1] = v

    async def tick(self, n=1):
        for _ in range(n):
            await FallingEdge(self.dut.PCLK)

    async def write(self, addr, data):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        d.PADDR.value = addr
        d.PWDATA.value = data
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        return self.now()

    async def wfast(self, addr, data):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = addr
        d.PWDATA.value = data
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        return self.now()

    async def write_at(self, W, addr, data):
        n = self.now()
        assert n <= W - 1, "testbench timing error (write_at)"
        if n <= W - 2:
            await self.watch_to(W - 2)
            e = await self.write(addr, data)
        else:
            e = await self.wfast(addr, data)
        assert e == W, "testbench timing error (write_at result)"
        return e

    async def read(self, addr):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await Timer(1, "step")
        v = int(d.PRDATA.value)
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return v

    async def read_at(self, W, addr=RXDATA):
        assert self.now() <= W - 2, "testbench timing error (read_at)"
        await self.watch_to(W - 2)
        v = await self.read(addr)
        assert self.now() == W, "testbench timing error (read_at result)"
        return v

    async def peek(self, addr):
        if self.off() + 1 >= self.per // 2:
            await FallingEdge(self.dut.PCLK)
        self.dut.PADDR.value = addr
        await Timer(1, "step")
        return int(self.dut.PRDATA.value)

    async def snap(self):
        k = self.now()
        if k in self.st:
            return k
        if self.off() + 4 >= self.per // 2:
            await FallingEdge(self.dut.PCLK)
            k = self.now()
        st = await self.peek(STATUS)
        ps = await self.peek(POLLSTAT)
        it = await self.peek(INTSTAT)
        er = await self.peek(ERRSRC)
        self.st[k] = st
        self.ps[k] = ps
        self.it[k] = it
        self.er[k] = er
        return k

    async def watch_to(self, kend):
        while True:
            k = await self.snap()
            if k >= kend:
                return
            await FallingEdge(self.dut.PCLK)

    async def dump(self):
        res = []
        for a in range(0, 0x40, 4):
            res.append(await self.peek(a))
        return res

    async def config(self, div=4, css=1, csh=1, csd=3, mode=0, late=0, en=1):
        self.ctrl = en | (mode << 1) | (late << 2)
        await self.write(CTRL, self.ctrl)
        await self.write(CLKDIV, div)
        await self.write(CSTIME, css | (csh << 8) | (csd << 16))
        return mk(div, css, csh, csd, mode, late)


async def setup(dut, seed=1):
    env = Env()
    env.dut = dut
    env.out = {}
    env.miso = {0: 0, 1: 0}
    env.plan = {}
    env.mconst = None
    env.st = {}
    env.ps = {}
    env.it = {}
    env.er = {}
    env.rng = random.Random(seed)
    env.per = get_sim_steps(CLK_NS, "ns")
    env.ctrl = 0
    env.lastR = None
    env.lastD = 0
    env.done = 0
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
    env.t0 = int(get_sim_time("step"))
    dut.PRESETn.value = 1
    cocotb.start_soon(env.monitor())
    return env


def first_fall(env, L):
    F = L + 1
    if env.lastR is not None:
        F = max(F, env.lastR + env.lastD)
    return F


def fin(env, c, R, done=1):
    env.lastR = R
    env.lastD = (c["csd"] + 1) * c["T"]
    env.done |= done


async def start_cmd(env, c, opcode, amode=0, addr=0, dummy=0, wr=0, sent=(), pauses=None, mode_end=None):
    L = await env.write(CMD, cmdword(opcode, amode, dummy, wr, 0))
    F = first_fall(env, L)
    bits = cellbits(opcode, amode, addr, dummy, list(sent))
    exp, R, starts = frame(F, c["T"], c["mode"], c["css"], c["csh"], bits, pauses, mode_end)
    return L, F, exp, R, starts, len(bits) - 8 * len(sent)


async def run_simple(env, c, opcode, amode=0, addr=0, dummy=0, wr=0, ln=0, tx=None, preloaded=None,
                     hook=None, mode_end=None, pop=True, rx0=0, txl0=0, chk_er=True, tag="cmd"):
    T = c["T"]
    mode = c["mode"]
    await env.write(ADDR, addr)
    await env.write(LEN, ln)
    data = []
    if wr:
        if preloaded is not None:
            data = list(preloaded)
        else:
            data = list(tx) if tx is not None else []
            for b in data:
                await env.write(TXDATA, b)
        txl0 = len(data)
    sent = data[:ln] if wr else [0] * ln
    L, F, exp, R, starts, nh = await start_cmd(env, c, opcode, amode, addr, dummy, wr, sent, None, mode_end)
    if hook is not None:
        await hook(L, F, R)
    await env.watch_to(R + 3)
    me = mode if mode_end is None else mode_end
    check_idle(env, L, F - 1, mode, tag)
    check_out(env, exp, tag)
    check_idle(env, R + 1, R + 3, me, tag)
    ends = [starts[nh + 8 * j + 7] + 2 * T for j in range(ln)]
    decs = [starts[nh + 8 * j] for j in range(ln)]
    d0 = env.done
    chk(env, L, R + 3, tag,
        busy=[(L, 1), (R, 0)],
        stall=[(L, 0)],
        txl=cnt(txl0, L, [(e, -1) for e in decs] if wr else []),
        rxl=cnt(rx0, L, [] if wr else [(e, 1) for e in ends]),
        dc=cnt(0, L, [(e, 1) for e in ends]),
        ib=[(L, d0), (R, d0 | 1)],
        er=[(L, 0)] if chk_er else None)
    fin(env, c, R)
    rxb = []
    if not wr:
        rxb = [rxbyte(env, starts, nh + 8 * j, T, c["late"]) for j in range(ln)]
        if pop and rx0 == 0:
            for j, b in enumerate(rxb):
                v = await env.read(RXDATA)
                assert v == b, f"{tag}: RX byte {j}: got {v:#x} exp {b:#x}"
            assert (await env.peek(RXDATA)) == 0, f"{tag}: RXDATA must read 0 when empty"
            s = await env.peek(STATUS)
            assert ((s >> 12) & 0xF) == 0 and (s & 0x20), f"{tag}: RX not empty after pops"
    return rxb


def poll_frame(env, c, F, hdr, byte):
    T = c["T"]
    bits = list(hdr) + [0] * 8
    exp, R, starts = frame(F, T, c["mode"], c["css"], c["csh"], bits)
    nh = len(hdr)
    for i in range(8):
        E = starts[nh + i] + (2 * T if c["late"] else T)
        env.plan[E - 2] = (byte >> (7 - i)) & 1
    B = starts[nh + 7] + 2 * T
    return exp, R, B


async def run_poll(env, c, opcode, bitn, pol, maxpoll, interval, stat, amode=0, addr=0, dummy=0, wr=0,
                   ln=0, timeout=False, txl0=0, rx0=0, last0=0, tag="poll"):
    T = c["T"]
    mode = c["mode"]
    await env.write(ADDR, addr)
    await env.write(LEN, ln)
    await env.write(POLLCFG, bitn | (pol << 3) | (maxpoll << 8) | (interval << 16))
    L = await env.write(CMD, cmdword(opcode, amode, dummy, wr, 1))
    F = first_fall(env, L)
    hdr = cellbits(opcode, amode, addr, dummy, [])
    D = (c["csd"] + 1) * T
    gap = max(D, interval)
    frames = []
    for b in stat:
        exp, R, B = poll_frame(env, c, F, hdr, b)
        frames.append((F, exp, R, B))
        F = R + gap
    Rl = frames[-1][2]
    endw = Rl + gap + 8 * T + 5
    await env.watch_to(endw)
    prev = L
    for (Fi, exp, R, B) in frames:
        check_idle(env, prev, Fi - 1, mode, tag)
        check_out(env, exp, tag)
        prev = R + 1
    check_idle(env, prev, endw, mode, tag)
    d0 = env.done
    fl = 4 if timeout else 1
    chk(env, L, endw, tag,
        busy=[(L, 1), (Rl, 0)],
        stall=[(L, 0)],
        txl=[(L, txl0)],
        rxl=[(L, rx0)],
        dc=cnt(0, L, [(f[3], 1) for f in frames]),
        pc=cnt(0, L, [(f[3], 1) for f in frames]),
        pl=[(L, last0)] + [(f[3], b) for f, b in zip(frames, stat)],
        ib=[(L, d0), (Rl, d0 | fl)],
        er=[(L, 0)])
    fin(env, c, Rl, fl)
    return Rl


# ----------------------------------------------------------------------------
# tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_values(dut):
    env = await setup(dut, 1)
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    for a, v in RESET_VALS:
        g = await env.peek(a)
        assert g == v, f"reset value at {a:#x}: {g:#x} exp {v:#x}"
    for a in (0x40, 0x100, 0x400, 0x800, 0xFFC, 0x43C):
        assert (await env.peek(a)) == 0, f"unmapped {a:#x} must read 0"
    assert (await env.peek(0x1038)) == 0x53460102
    assert (await env.peek(0xABCDE038)) == 0x53460102
    assert (await env.peek(0x3B)) == 0x53460102
    assert (await env.peek(0x39)) == 0x53460102
    assert (await env.peek(0x05)) == 4
    assert (await env.peek(0xFFFFF00A)) == 0x00030101
    assert (await env.peek(0x438)) == 0
    await env.tick(5)
    for e in env.out:
        assert env.out[e] == (1, 0, 0, 0)
    for a, v in RESET_VALS:
        assert (await env.peek(a)) == v


@cocotb.test()
async def test_async_reset(dut):
    env = await setup(dut, 2)
    c = await env.config(div=1, css=2, csh=2, csd=5, mode=1, late=1)
    await env.write(ADDR, 0x12345678)
    await env.write(LEN, 3)
    await env.write(POLLCFG, 0xABCD120F)
    await env.write(INTEN, 7)
    for _ in range(3):
        await env.write(TXDATA, 0xFF)
    await env.write(CMD, GO | 0x300)  # BADCMD -> IRQ
    L = await env.write(CMD, cmdword(0xFF, 0, 0, 1, 0))
    await env.tick(21)  # second half of opcode cell 3
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 1
    assert int(dut.mosi_o.value) == 1
    assert int(dut.IRQ.value) == 1
    dut.PRESETn.value = 0
    await Timer(1, "step")
    assert int(dut.cs_n_o.value) == 1, "async reset: cs_n_o"
    assert int(dut.sck_o.value) == 0, "async reset: sck_o"
    assert int(dut.mosi_o.value) == 0, "async reset: mosi_o"
    assert int(dut.IRQ.value) == 0, "async reset: IRQ"
    for a, v in RESET_VALS:
        g = await env.peek(a)
        assert g == v, f"async reset value at {a:#x}: {g:#x} exp {v:#x}"
    # writes while in reset have no effect
    await env.write(CLKDIV, 0x55)
    await env.write(CTRL, 7)
    await env.write(INTEN, 7)
    await env.write(TXDATA, 0x12)
    await env.write(ADDR, 0xFFFFFFFF)
    k0 = await env.write(CMD, GO | 0x9F)
    await env.tick(3)
    for a, v in RESET_VALS:
        g = await env.peek(a)
        assert g == v, f"held reset value at {a:#x}: {g:#x} exp {v:#x}"
    for e in range(k0 - 6, k0 + 3):
        if e in env.out:
            assert env.out[e] == (1, 0, 0, 0), "outputs must hold reset values"
    await env.tick()
    dut.PRESETn.value = 1
    await env.tick(3)
    for a, v in RESET_VALS:
        g = await env.peek(a)
        assert g == v, f"post reset value at {a:#x}: {g:#x} exp {v:#x}"
    assert int(dut.cs_n_o.value) == 1
    # default CLKDIV / CSTIME behaviour after reset
    env.lastR = None
    env.done = 0
    env.ctrl = 1
    await env.write(CTRL, 1)
    c = mk(4, 1, 1, 3, 0, 0)
    await run_simple(env, c, 0x9F, ln=2, tag="after-reset")
    await run_simple(env, c, 0x05, ln=1, tag="after-reset2")


@cocotb.test()
async def test_registers(dut):
    env = await setup(dut, 3)
    rng = random.Random(33)
    masks = [(CTRL, 0x7), (CLKDIV, 0xFF), (CSTIME, 0x000F0F0F), (CMD, 0x0003F3FF), (ADDR, 0xFFFFFFFF),
             (LEN, 0xFFFF), (POLLCFG, 0xFFFFFF0F), (INTEN, 7)]
    base = {}
    for a, v in RESET_VALS:
        base[a] = v
    pats = [0xFFFFFFFF, 0, 0xAAAAAAAA, 0x55555555, None, None, None, None, 0x5A5AA5A5]
    for p in pats:
        for a, m in masks:
            w = p if p is not None else rng.getrandbits(32)
            if a == CMD:
                w &= 0x7FFFFFFF
            await env.write(a, w)
            base[a] = w & m
            g = await env.peek(a)
            assert g == base[a], f"reg {a:#x}: wrote {w:#x} read {g:#x} exp {base[a]:#x}"
        d = await env.dump()
        for i, g in enumerate(d):
            assert g == base[i * 4], f"reg {i * 4:#x}: {g:#x} exp {base[i * 4]:#x}"
    # writes to read-only / unmapped registers
    for a in (RXDATA, STATUS, POLLSTAT, IDREG, 0x3C, 0x40, 0x404, 0x80C, 0xC00, 0xFFC, 0x100, 0x200):
        await env.write(a, 0xFFFFFFFF)
        await env.write(a, 0x00000000)
    d = await env.dump()
    for i, g in enumerate(d):
        assert g == base[i * 4], f"after RO writes reg {i * 4:#x}: {g:#x} exp {base[i * 4]:#x}"
    # incomplete strobes
    combos = [(0, 1, 1, CLKDIV), (1, 0, 1, CLKDIV), (1, 1, 0, CLKDIV), (0, 0, 1, ADDR),
              (0, 1, 0, RXDATA), (1, 0, 0, RXDATA), (0, 1, 1, TXDATA), (1, 0, 1, TXDATA),
              (0, 1, 1, CMD), (1, 0, 1, CMD)]
    for ps, pe, pw, a in combos:
        dut.PSEL.value = ps
        dut.PENABLE.value = pe
        dut.PWRITE.value = pw
        dut.PADDR.value = a
        dut.PWDATA.value = 0x80000011
        await env.tick(2)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        await env.tick()
    d = await env.dump()
    for i, g in enumerate(d):
        assert g == base[i * 4], f"after partial strobes reg {i * 4:#x}: {g:#x} exp {base[i * 4]:#x}"
    # aliases
    await env.write(0x50000006, 0x77)
    assert (await env.peek(CLKDIV)) == 0x77
    await env.write(0xFFFFF010, 0x1234)
    assert (await env.peek(ADDR)) == 0x1234
    await env.write(0x00003017, 0xBEEF)
    assert (await env.peek(LEN)) == 0xBEEF
    # TXDATA is write only
    await env.write(TXDATA, 0xAB)
    assert (await env.peek(TXDATA)) == 0
    assert (await env.peek(STATUS)) == statusword(tx=1)
    # RXDATA read while empty; reading INTSTAT/ERRSRC clears nothing
    assert (await env.read(RXDATA)) == 0
    assert (await env.peek(ERRSRC)) == 2
    assert (await env.peek(INTSTAT)) == 2
    assert (await env.read(INTSTAT)) == 2
    assert (await env.read(ERRSRC)) == 2
    assert (await env.read(STATUS)) == statusword(tx=1)
    assert (await env.peek(ERRSRC)) == 2
    assert (await env.peek(INTSTAT)) == 2
    assert (await env.peek(STATUS)) == statusword(tx=1)
    # sck follows MODE one cycle late while cs_n_o = 1
    await env.write(CTRL, 0)
    await env.tick(3)
    W = await env.write(CTRL, 2)
    await env.tick(3)
    assert env.out[W][1] == 0 and env.out[W + 1][1] == 1 and env.out[W + 2][1] == 1
    W = await env.write(CTRL, 5)
    await env.tick(3)
    assert env.out[W][1] == 1 and env.out[W + 1][1] == 0 and env.out[W + 2][1] == 0
    for e in env.out:
        assert env.out[e][0] == 1 and env.out[e][2] == 0, "no SPI activity expected"


@cocotb.test()
async def test_errors_irq(dut):
    env = await setup(dut, 4)
    W = await env.write(CMD, GO | 0x9F)  # EN = 0
    k = await env.snap()
    assert env.er[k] == 8 and env.it[k] == 2 and env.st[k] == 0x28
    assert (await env.peek(CMD)) == 0x9F
    await env.tick(3)
    for e in env.out:
        assert env.out[e] == (1, 0, 0, 0)
    W = await env.write(INTEN, 2)
    await env.tick(2)
    assert env.out[W][3] == 0 and env.out[W + 1][3] == 1
    await env.write(INTSTAT, 7)
    await env.write(ERRSRC, 0)
    await env.write(ERRSRC, 0x17)
    k = await env.snap()
    assert env.er[k] == 8 and env.it[k] == 2
    W = await env.write(ERRSRC, 8)
    k = await env.snap()
    assert env.er[k] == 0 and env.it[k] == 0
    await env.tick(2)
    assert env.out[W][3] == 1 and env.out[W + 1][3] == 0
    await env.write(CTRL, 1)
    env.ctrl = 1
    W = await env.write(CMD, GO | 0x3AB)  # AMODE = 3
    k = await env.snap()
    assert env.er[k] == 8 and env.st[k] == 0x28 and env.it[k] == 2
    assert (await env.peek(CMD)) == 0x3AB
    await env.tick(2)
    assert env.out[W][3] == 0 and env.out[W + 1][3] == 1
    W = await env.write(INTEN, 5)
    await env.tick(2)
    assert env.out[W][3] == 1 and env.out[W + 1][3] == 0
    W = await env.write(INTEN, 7)
    await env.tick(2)
    assert env.out[W + 1][3] == 1
    await env.write(ERRSRC, 0xFFFFFFFF)
    assert (await env.peek(ERRSRC)) == 0
    await env.tick(5)
    for e in env.out:
        assert env.out[e][0] == 1, "rejected commands must not start a frame"

    c = await env.config()

    async def hook(L, F, R):
        W1 = await env.write(CMD, GO | 0x3C3)
        k1 = await env.snap()
        assert env.er[k1] == 4, f"CMDBUSY expected, ERRSRC={env.er[k1]:#x}"
        assert env.st[k1] & 1
        await env.write(ERRSRC, 4)
        await env.write(CTRL, 0)
        env.ctrl = 0
        W1 = await env.write(CMD, GO | 0x11)
        k1 = await env.snap()
        assert env.er[k1] == 4, f"CMDBUSY expected (EN=0), ERRSRC={env.er[k1]:#x}"
        await env.write(ERRSRC, 4)
        await env.write(CMD, 0x22)
        k1 = await env.snap()
        assert env.er[k1] == 0

    await run_simple(env, c, 0x5A, hook=hook, chk_er=False, tag="busy")
    assert (await env.peek(CMD)) == 0x22
    assert (await env.peek(ERRSRC)) == 0
    W = await env.write(CMD, GO | 0x33)  # EN is now 0
    k = await env.snap()
    assert env.er[k] == 8 and (env.st[k] & 1) == 0
    await env.tick(8)
    check_idle(env, W, W + 7, 0, "badcmd")
    await env.write(ERRSRC, 8)
    await env.write(INTSTAT, 1)
    env.done = 0
    c = await env.config()
    await run_simple(env, c, 0xC3, ln=1, tag="after-errors")


@cocotb.test()
async def test_frames_a(dut):
    env = await setup(dut, 10)
    c = await env.config()
    await run_simple(env, c, 0x9F, ln=3, tag="fa1")
    c = await env.config(div=0, css=0, csh=0, csd=0)
    await run_simple(env, c, 0x03, amode=1, addr=0xA5C396, ln=8, tag="fa2")
    c = await env.config(div=0, css=0, csh=1, csd=2, mode=1, late=1)
    await run_simple(env, c, 0x13, amode=2, addr=0xDEADBEEF, dummy=1, ln=4, tag="fa3")
    c = await env.config(div=1, css=15, csh=15, csd=15, mode=1, late=0)
    await run_simple(env, c, 0x02, amode=1, addr=0x123456, wr=1, ln=5, tx=[0x80, 0x01, 0xFF, 0x00, 0xA6],
                     tag="fa4")
    c = await env.config(div=2, css=3, csh=2, csd=1, mode=0, late=1)
    await run_simple(env, c, 0x0B, amode=2, addr=0x80000001, dummy=15, ln=2, tag="fa5")
    c = await env.config(div=2, css=1, csh=0, csd=0, mode=0, late=0)
    await run_simple(env, c, 0xFF, amode=1, addr=0xFF000001, dummy=1, ln=2, tag="fa6")


@cocotb.test()
async def test_frames_b(dut):
    env = await setup(dut, 11)
    rng = random.Random(77)
    c = await env.config(div=255, css=0, csh=0, csd=0)
    await run_simple(env, c, 0x06, tag="fb1")
    c = await env.config(div=0, css=2, csh=0, csd=0, mode=1)
    await run_simple(env, c, 0x32, dummy=3, wr=1, ln=8, tx=[rng.getrandbits(8) for _ in range(8)], tag="fb2")
    c = await env.config(div=3, css=0, csh=4, csd=0, mode=0, late=1)
    await run_simple(env, c, 0xEB, amode=1, addr=0xFFFFFF, dummy=7, ln=1, tag="fb3")
    c = await env.config(div=1, css=1, csh=1, csd=0, mode=1, late=1)
    await run_simple(env, c, 0x00, amode=2, addr=0x0F0F1234, ln=0, tag="fb4")
    await run_simple(env, c, 0x02, wr=1, ln=2, tx=[0x11, 0x22, 0x33], tag="fb5")
    k = await env.snap()
    assert ((env.st[k] >> 8) & 0xF) == 1
    await env.write(CTRL, env.ctrl | 0x100)
    for i in range(7):
        c = await env.config(div=rng.randint(0, 3), css=rng.randint(0, 4), csh=rng.randint(0, 4),
                             csd=rng.randint(0, 3), mode=rng.randint(0, 1), late=rng.randint(0, 1))
        wr = rng.randint(0, 1)
        ln = rng.randint(0, 8)
        await run_simple(env, c, rng.getrandbits(8), amode=rng.randint(0, 2), addr=rng.getrandbits(32),
                         dummy=rng.randint(0, 15), wr=wr, ln=ln,
                         tx=[rng.getrandbits(8) for _ in range(ln)], tag=f"fbr{i}")


@cocotb.test()
async def test_len16_drain(dut):
    env = await setup(dut, 12)
    c = await env.config(div=0, css=0, csh=0, csd=0)
    n = 0x100
    await env.write(LEN, n)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x03, sent=[0] * n)
    got = []
    while True:
        k = await env.snap()
        if (env.st[k] >> 12) & 0xF:
            got.append(await env.read(RXDATA))
        elif k >= R + 2:
            break
        else:
            await env.tick()
    check_idle(env, L, F - 1, 0, "len16")
    check_out(env, exp, "len16")
    ends = [starts[nh + 8 * j + 7] + 2 for j in range(n)]
    chk(env, L, R + 2, "len16", busy=[(L, 1), (R, 0)], stall=[(L, 0)], txl=[(L, 0)],
        dc=cnt(0, L, [(e, 1) for e in ends]), ib=[(L, 0), (R, 1)], er=[(L, 0)])
    expb = [rxbyte(env, starts, nh + 8 * j, 1, 0) for j in range(n)]
    assert len(got) == n, f"received {len(got)} bytes, expected {n}"
    assert got == expb, "LEN=256 read data mismatch"
    s = await env.peek(STATUS)
    assert s == statusword(dc=n)


@cocotb.test()
async def test_latched_params(dut):
    env = await setup(dut, 13)
    c = await env.config(div=0, css=1, csh=1, csd=0)
    other = 0xFF | (2 << 8) | (15 << 12) | (1 << 16) | (1 << 17)

    async def hook(L, F, R):
        await env.write(ADDR, 0xFF543210)
        await env.write(LEN, 5)
        await env.write(CMD, other)

    await run_simple(env, c, 0x03, amode=1, addr=0xABCDEF, dummy=2, ln=3, hook=hook, tag="latched")
    assert (await env.peek(CMD)) == other
    assert (await env.peek(ADDR)) == 0xFF543210
    assert (await env.peek(LEN)) == 5

    async def hook2(L, F, R):
        await env.write(LEN, 0)
        await env.write(ADDR, 0)
        await env.write(CMD, 0x100)

    await run_simple(env, c, 0x02, amode=2, addr=0x13572468, dummy=0, wr=1, ln=4,
                     tx=[0xDE, 0xAD, 0xBE, 0xEF], hook=hook2, tag="latched2")
    assert (await env.peek(CMD)) == 0x100


@cocotb.test()
async def test_write_stall(dut):
    env = await setup(dut, 14)
    c = await env.config(div=1, css=1, csh=1, csd=0, mode=1)
    T = 2
    d = [0xC5, 0x3A, 0x81]
    await env.write(LEN, 3)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x03, wr=1, sent=d, pauses={8: 4, 16: 3})
    s0 = starts[8]
    s1 = starts[16]
    s2 = starts[24]
    P0 = s0 - 4 * T
    P1 = s1 - 3 * T
    W0 = P0 + 3 * T + 1
    W1 = P1 + 2 * T
    W2 = s1 + 4
    await env.write_at(W0, TXDATA, d[0])
    await env.write_at(W1, TXDATA, d[1])
    await env.write_at(W2, TXDATA, d[2])
    await env.watch_to(R + 3)
    check_idle(env, L, F - 1, 1, "wstall")
    check_out(env, exp, "wstall")
    check_idle(env, R + 1, R + 3, 1, "wstall")
    ends = [s0 + 16 * T, s1 + 16 * T, s2 + 16 * T]
    chk(env, L, R + 3, "wstall",
        busy=[(L, 1), (R, 0)],
        stall=[(L, 0), (P0, 1), (s0, 0), (P1, 1), (s1, 0)],
        txl=cnt(0, L, [(W0, 1), (s0, -1), (W1, 1), (s1, -1), (W2, 1), (s2, -1)]),
        rxl=[(L, 0)],
        dc=cnt(0, L, [(e, 1) for e in ends]),
        ib=[(L, 0), (R, 1)],
        er=[(L, 0)])
    fin(env, c, R)
    await run_simple(env, c, 0x02, wr=1, ln=2, tx=[0x12, 0x34], tag="wstall-after")


@cocotb.test()
async def test_tx_corners(dut):
    env = await setup(dut, 15)
    c = await env.config(div=1, css=0, csh=0, csd=0)
    T = 2
    # S1: push and pop at the same edge, FIFO neither full nor empty
    a, b, cc = 0x96, 0x4D, 0xE7
    await env.write(TXDATA, a)
    await env.write(TXDATA, b)
    await env.write(LEN, 3)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x02, wr=1, sent=[a, b, cc])
    await env.write_at(starts[16], TXDATA, cc)
    await env.watch_to(R + 3)
    check_out(env, exp, "tx-s1")
    chk(env, L, R + 3, "tx-s1", busy=[(L, 1), (R, 0)], stall=[(L, 0)],
        txl=cnt(2, L, [(starts[8], -1), (starts[24], -1)]),
        dc=cnt(0, L, [(starts[8 + 8 * j] + 16 * T, 1) for j in range(3)]),
        ib=[(L, 0), (R, 1)], er=[(L, 0)])
    fin(env, c, R)
    await env.write(INTSTAT, 1)
    env.done = 0
    # S2: push while full at the edge the controller pops
    xs = [0x01, 0x23, 0x45, 0x67, 0x89, 0xAB, 0xCD, 0xEF]
    for x in xs:
        await env.write(TXDATA, x)
    await env.write(LEN, 8)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x02, wr=1, sent=xs)
    W = starts[8]
    await env.write_at(W, TXDATA, 0x99)
    await env.watch_to(R + 3)
    check_out(env, exp, "tx-s2")
    chk(env, L, R + 3, "tx-s2", busy=[(L, 1), (R, 0)], stall=[(L, 0)],
        txl=cnt(8, L, [(starts[8 + 8 * j], -1) for j in range(8)]),
        dc=cnt(0, L, [(starts[8 + 8 * j] + 16 * T, 1) for j in range(8)]),
        ib=[(L, 0), (R, 1)], er=[(L, 0), (W, 1)])
    fin(env, c, R)
    await env.write(ERRSRC, 1)
    await env.write(INTSTAT, 1)
    env.done = 0
    # S3: push at the decision edge with an empty FIFO does not count
    e1 = 0xB7
    await env.write(LEN, 1)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x02, wr=1, sent=[e1], pauses={8: 1})
    P = starts[8] - T
    await env.write_at(P, TXDATA, e1)
    await env.watch_to(R + 3)
    check_out(env, exp, "tx-s3")
    chk(env, L, R + 3, "tx-s3", busy=[(L, 1), (R, 0)],
        stall=[(L, 0), (P, 1), (starts[8], 0)],
        txl=cnt(0, L, [(P, 1), (starts[8], -1)]),
        dc=cnt(0, L, [(starts[8] + 16 * T, 1)]),
        ib=[(L, 0), (R, 1)], er=[(L, 0)])
    fin(env, c, R)
    await env.write(INTSTAT, 1)
    env.done = 0
    # S4: TXCLR at the edge the controller takes a byte
    await env.write(TXDATA, a)
    await env.write(TXDATA, b)
    await env.write(LEN, 2)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x02, wr=1, sent=[a, cc], pauses={16: 1})
    Wc = starts[8]
    P1 = starts[16] - T
    await env.write_at(Wc, CTRL, env.ctrl | 0x100)
    await env.write_at(P1 + 1, TXDATA, cc)
    await env.watch_to(R + 3)
    check_out(env, exp, "tx-s4")
    chk(env, L, R + 3, "tx-s4", busy=[(L, 1), (R, 0)],
        stall=[(L, 0), (P1, 1), (starts[16], 0)],
        txl=[(L, 2), (Wc, 0), (P1 + 1, 1), (starts[16], 0)],
        dc=cnt(0, L, [(starts[8] + 16 * T, 1), (starts[16] + 16 * T, 1)]),
        ib=[(L, 0), (R, 1)], er=[(L, 0)])
    fin(env, c, R)
    assert (await env.peek(CTRL)) == env.ctrl


@cocotb.test()
async def test_read_stall(dut):
    env = await setup(dut, 16)
    c = await env.config(div=2, css=0, csh=1, csd=0, mode=0, late=0)
    T = 3
    n = 11
    await env.write(LEN, n)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x0B, dummy=2, sent=[0] * n,
                                               pauses={10 + 64: 3, 10 + 80: 2})
    assert nh == 10
    ends = [starts[nh + 8 * j + 7] + 2 * T for j in range(n)]
    s8 = starts[nh + 64]
    P = s8 - 3 * T
    Wp = P + 2 * T + 1
    B8 = starts[nh + 72]
    Wclr = starts[nh + 80]
    B9 = Wclr - 2 * T
    v0 = await env.read_at(Wp)
    v1 = await env.read_at(B8)
    await env.write_at(Wclr, CTRL, env.ctrl | 0x200)
    await env.watch_to(R + 3)
    check_idle(env, L, F - 1, 0, "rstall")
    check_out(env, exp, "rstall")
    check_idle(env, R + 1, R + 3, 0, "rstall")
    evs = [(ends[j], 1) for j in range(8)] + [(Wp, -1), (B9, 1), (Wclr, None), (ends[10], 1)]
    chk(env, L, R + 3, "rstall",
        busy=[(L, 1), (R, 0)],
        stall=[(L, 0), (P, 1), (s8, 0), (B9, 1), (Wclr, 0)],
        txl=[(L, 0)],
        rxl=cnt(0, L, evs),
        dc=cnt(0, L, [(e, 1) for e in ends]),
        ib=[(L, 0), (R, 1)],
        er=[(L, 0)])
    b = [rxbyte(env, starts, nh + 8 * j, T, 0) for j in range(n)]
    assert v0 == b[0], f"first pop {v0:#x} exp {b[0]:#x}"
    assert v1 == b[1], f"second pop {v1:#x} exp {b[1]:#x}"
    assert (await env.peek(RXDATA)) == b[10]
    v = await env.read(RXDATA)
    assert v == b[10]
    assert (await env.peek(RXDATA)) == 0
    assert (await env.peek(STATUS)) == statusword(dc=n)
    assert (await env.peek(ERRSRC)) == 0


@cocotb.test()
async def test_rx_corners(dut):
    env = await setup(dut, 17)
    c = await env.config(div=1, css=0, csh=0, csd=0, late=1)
    T = 2
    # R1: RXDATA read while empty at the edge a byte is written
    await env.write(LEN, 1)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x03, sent=[0])
    B0 = starts[15] + 2 * T
    v = await env.read_at(B0)
    assert v == 0
    await env.watch_to(R + 3)
    check_out(env, exp, "rx-r1")
    chk(env, L, R + 3, "rx-r1", busy=[(L, 1), (R, 0)], stall=[(L, 0)],
        rxl=[(L, 0), (B0, 1)], dc=[(L, 0), (B0, 1)], ib=[(L, 0), (R, 1)], er=[(L, 0), (B0, 2)])
    fin(env, c, R)
    b0 = rxbyte(env, starts, 8, T, 1)
    assert (await env.read(RXDATA)) == b0
    await env.write(ERRSRC, 2)
    await env.write(INTSTAT, 1)
    env.done = 0
    # R2: RXCLR at the edge a byte is written
    await env.write(LEN, 2)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x03, sent=[0, 0])
    B0 = starts[15] + 2 * T
    B1 = starts[23] + 2 * T
    await env.write_at(B0, CTRL, env.ctrl | 0x200)
    await env.watch_to(R + 3)
    check_out(env, exp, "rx-r2")
    chk(env, L, R + 3, "rx-r2", busy=[(L, 1), (R, 0)], stall=[(L, 0)],
        rxl=[(L, 0), (B1, 1)], dc=[(L, 0), (B0, 1), (B1, 2)], ib=[(L, 0), (R, 1)], er=[(L, 0)])
    fin(env, c, R)
    b1 = rxbyte(env, starts, 16, T, 1)
    assert (await env.read(RXDATA)) == b1
    assert (await env.peek(RXDATA)) == 0
    await env.write(INTSTAT, 1)
    env.done = 0
    # R3: pop at the edge the 8th byte is written -> no pause for the 9th
    n = 9
    await env.write(LEN, n)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x03, sent=[0] * n)
    ends = [starts[8 + 8 * j + 7] + 2 * T for j in range(n)]
    v = await env.read_at(ends[7])
    await env.watch_to(R + 3)
    check_out(env, exp, "rx-r3")
    chk(env, L, R + 3, "rx-r3", busy=[(L, 1), (R, 0)], stall=[(L, 0)],
        rxl=cnt(0, L, [(ends[j], 1) for j in range(7)] + [(ends[8], 1)]),
        dc=cnt(0, L, [(e, 1) for e in ends]), ib=[(L, 0), (R, 1)], er=[(L, 0)])
    fin(env, c, R)
    b = [rxbyte(env, starts, 8 + 8 * j, T, 1) for j in range(n)]
    assert v == b[0]
    for j in range(1, n):
        g = await env.read(RXDATA)
        assert g == b[j], f"rx-r3 byte {j}: {g:#x} exp {b[j]:#x}"
    assert (await env.peek(STATUS)) == statusword(dc=n)


@cocotb.test()
async def test_fifo(dut):
    env = await setup(dut, 6)
    rng = random.Random(66)
    c = await env.config(div=0, css=0, csh=0, csd=0)
    vals = [rng.getrandbits(8) for _ in range(8)]
    for i, v in enumerate(vals):
        await env.write(TXDATA, v | 0x5A5A00)
        k = await env.snap()
        assert env.st[k] == statusword(tx=i + 1), f"TX level after {i + 1} pushes: {env.st[k]:#x}"
        assert env.er[k] == 0
    await env.write(TXDATA, 0xEE)
    k = await env.snap()
    assert env.st[k] == statusword(tx=8) and env.er[k] == 1 and env.it[k] == 2
    await env.write(ERRSRC, 1)
    await run_simple(env, c, 0x02, wr=1, ln=8, preloaded=vals, tag="fifo-w8")
    for v in (1, 2, 3):
        await env.write(TXDATA, v)
    await env.write(CTRL, env.ctrl | 0x100)
    k = await env.snap()
    assert (env.st[k] & 0xFFFF) == 0x28
    await env.write(TXDATA, 0x44)
    await env.write(TXDATA, 0x55)
    await env.write(CTRL, env.ctrl | 0x200)
    k = await env.snap()
    assert (env.st[k] & 0xFFFF) == (statusword(tx=2) & 0xFFFF)
    rxb = await run_simple(env, c, 0x03, ln=3, pop=False, txl0=2, tag="fifo-r3")
    await env.write(CTRL, env.ctrl | 0x100)
    k = await env.snap()
    assert env.st[k] == statusword(tx=0, rx=3, dc=3)
    assert (await env.peek(RXDATA)) == rxb[0]
    await env.tick(2)
    assert (await env.peek(RXDATA)) == rxb[0]
    assert (await env.read(RXDATA)) == rxb[0]
    k = await env.snap()
    assert env.st[k] == statusword(rx=2, dc=3)
    assert (await env.peek(RXDATA)) == rxb[1]
    await env.write(CTRL, env.ctrl | 0x200)
    k = await env.snap()
    assert env.st[k] == statusword(dc=3)
    assert (await env.peek(RXDATA)) == 0
    assert (await env.read(RXDATA)) == 0
    k = await env.snap()
    assert env.er[k] == 2 and env.st[k] == statusword(dc=3)
    await env.write(ERRSRC, 2)
    await env.write(TXDATA, 0x77)
    await env.write(CTRL, env.ctrl)
    k = await env.snap()
    assert env.st[k] == statusword(tx=1, dc=3)
    assert (await env.peek(CTRL)) == env.ctrl
    await env.write(CTRL, env.ctrl | 0x300)
    k = await env.snap()
    assert env.st[k] == statusword(dc=3)
    assert env.er[k] == 0
    await run_simple(env, c, 0x03, ln=8, tag="fifo-r8")
    await run_simple(env, c, 0x03, ln=5, tag="fifo-r5")
    await run_simple(env, c, 0x03, ln=8, tag="fifo-r8b")
    await run_simple(env, c, 0x02, wr=1, ln=5, tx=[rng.getrandbits(8) for _ in range(5)], tag="fifo-w5")
    await run_simple(env, c, 0x02, wr=1, ln=8, tx=[rng.getrandbits(8) for _ in range(8)], tag="fifo-w8b")
    await run_simple(env, c, 0x02, wr=1, ln=3, tx=[rng.getrandbits(8) for _ in range(3)], tag="fifo-w3")
    # abort with no command: flush only
    await run_simple(env, c, 0x03, ln=2, pop=False, tag="fifo-r2")
    await env.write(TXDATA, 0x10)
    await env.write(CTRL, env.ctrl | 0x400)
    k = await env.snap()
    assert env.st[k] == statusword(dc=2) and env.er[k] == 0 and env.it[k] == 1
    assert (await env.peek(RXDATA)) == 0


@cocotb.test()
async def test_abort(dut):
    env = await setup(dut, 7)
    c = await env.config(div=2, css=2, csh=2, csd=1, mode=1, late=0)
    T = 3
    ab = env.ctrl | 0x400
    # A1: abort with no command in progress
    await run_simple(env, c, 0x0B, ln=2, pop=False, tag="ab-pre")
    for v in (1, 2, 3):
        await env.write(TXDATA, v)
    await env.write(CTRL, ab)
    k = await env.snap()
    assert env.st[k] == statusword(dc=2) and env.er[k] == 0 and env.it[k] == 1
    assert (await env.peek(CTRL)) == env.ctrl
    await env.write(INTSTAT, 1)
    env.done = 0

    async def finish_abort(L, F, exp, X, tag, txl, stall=None):
        aexp, R = abort_exp(exp, X, T, c["csh"], c["mode"])
        await env.write_at(X, CTRL, ab)
        await env.watch_to(R + 3)
        check_idle(env, L, F - 1, 1, tag)
        check_out(env, aexp, tag)
        check_idle(env, R + 1, R + 3, 1, tag)
        chk(env, L, R + 3, tag, busy=[(L, 1), (R, 0)], txl=txl, rxl=[(L, 0)], dc=[(L, 0)],
            ib=[(L, 0)], er=[(L, 0), (R, 0x10)])
        if stall is not None:
            chk(env, L, X - 1, tag, stall=stall)
        fin(env, c, R, 0)
        await env.write(ERRSRC, 0x10)
        assert (await env.peek(ERRSRC)) == 0

    # A2: abort inside a cell / exactly at a cell start
    for off in (1, 0):
        await env.write(TXDATA, 0x3C)
        await env.write(TXDATA, 0x55)
        await env.write(LEN, 2)
        L, F, exp, R0, starts, nh = await start_cmd(env, c, 0xA5, wr=1, sent=[0x3C, 0x55])
        X = starts[3] + off
        await finish_abort(L, F, exp, X, f"ab-cell{off}", [(L, 2), (X, 0)])
    # A3: abort at the edge that would end a read data byte
    await env.write(LEN, 2)
    L, F, exp, R0, starts, nh = await start_cmd(env, c, 0x03, sent=[0, 0])
    X = starts[nh + 7] + 2 * T
    await finish_abort(L, F, exp, X, "ab-byteend", [(L, 0)])
    assert (await env.peek(RXDATA)) == 0
    # A4: abort during setup
    await env.write(LEN, 1)
    L, F, exp, R0, starts, nh = await start_cmd(env, c, 0x03, sent=[0])
    await finish_abort(L, F, exp, F + 1, "ab-setup", [(L, 0)])
    # A5: abort during a pause
    await env.write(LEN, 1)
    L, F, exp, R0, starts, nh = await start_cmd(env, c, 0x02, wr=1, sent=[0], pauses={8: 10})
    P = starts[8] - 10 * T
    X = P + T + 1
    await finish_abort(L, F, exp, X, "ab-pause", [(L, 0)], stall=[(L, 0), (P, 1)])
    # A6 / A7: abort during the hold and at the edge cs_n_o rises
    for which in (0, 1):
        await env.write(LEN, 0)
        L, F, exp, R, starts, nh = await start_cmd(env, c, 0x06)
        H = R - (c["csh"] + 1) * T
        X = H + 1 if which == 0 else R
        await env.write_at(X, CTRL, ab)
        await env.watch_to(R + 3)
        tag = f"ab-hold{which}"
        check_idle(env, L, F - 1, 1, tag)
        check_out(env, exp, tag)
        check_idle(env, R + 1, R + 3, 1, tag)
        chk(env, L, R + 3, tag, busy=[(L, 1), (R, 0)], txl=[(L, 0)], rxl=[(L, 0)], dc=[(L, 0)],
            ib=[(L, 0)], er=[(L, 0), (R, 0x10)])
        fin(env, c, R, 0)
        await env.write(ERRSRC, 0x10)
    # A8 / A9: abort while waiting for the minimum deselect time
    c2 = await env.config(div=2, css=0, csh=0, csd=15, mode=1)
    ab = env.ctrl | 0x400
    for which in (0, 1):
        await run_simple(env, c2, 0x06, tag=f"ab-wait-pre{which}")
        await env.write(INTSTAT, 1)
        env.done = 0
        L = await env.write(CMD, GO | 0x9F)
        F = first_fall(env, L)
        assert F == env.lastR + 48
        X = L + 3 if which == 0 else F
        await env.write_at(X, CTRL, ab)
        await env.watch_to(F + 30)
        tag = f"ab-wait{which}"
        check_idle(env, L, F + 30, 1, tag)
        chk(env, L, F + 30, tag, busy=[(L, 1), (X, 0)], txl=[(L, 0)], rxl=[(L, 0)], dc=[(L, 0)],
            ib=[(L, 0)], er=[(L, 0), (X, 0x10)])
        await env.write(ERRSRC, 0x10)
    await run_simple(env, c2, 0x9F, ln=1, tag="ab-after")
    await run_simple(env, c2, 0x9F, ln=1, tag="ab-after2")


@cocotb.test()
async def test_poll(dut):
    env = await setup(dut, 8)
    c = await env.config(div=1, css=1, csh=0, csd=2, mode=0, late=0)
    await env.write(TXDATA, 0xAA)
    await env.write(TXDATA, 0xBB)
    await run_poll(env, c, 0x05, 2, 1, 0, 20, [0xFB, 0x00, 0x04], wr=1, ln=5, txl0=2, last0=0, tag="p1")
    assert (await env.peek(POLLSTAT)) == 0x0304
    assert (await env.peek(STATUS)) == statusword(tx=2, dc=3)
    await env.write(INTSTAT, 1)
    env.done = 0
    await env.write(INTEN, 4)
    Rl = await run_poll(env, c, 0x05, 7, 0, 2, 3, [0x80, 0xFF], timeout=True, txl0=2, last0=0x04, tag="p2")
    assert env.out[Rl][3] == 0 and env.out[Rl + 1][3] == 1 and env.out[Rl + 2][3] == 1
    assert (await env.peek(INTSTAT)) == 4
    await env.write(INTSTAT, 3)
    assert (await env.peek(INTSTAT)) == 4
    W = await env.write(INTSTAT, 4)
    assert (await env.peek(INTSTAT)) == 0
    await env.tick(2)
    assert env.out[W][3] == 1 and env.out[W + 1][3] == 0
    env.done = 0
    assert (await env.peek(POLLSTAT)) == 0x02FF
    await run_poll(env, c, 0x05, 0, 0, 1, 0, [0xFE], amode=1, addr=0xC0FFEE, dummy=2, txl0=2, last0=0xFF,
                   tag="p3")
    assert (await env.peek(INTSTAT)) == 1
    await env.write(INTSTAT, 1)
    env.done = 0
    await run_poll(env, c, 0x70, 3, 1, 0, 300, [0xF7, 0x08], amode=2, addr=0x89ABCDEF, txl0=2, last0=0xFE,
                   tag="p5")
    await env.write(INTSTAT, 1)
    env.done = 0
    c2 = await env.config(div=0, css=0, csh=3, csd=0, mode=1, late=1)
    await run_poll(env, c2, 0x35, 5, 0, 3, 2, [0x20, 0xFF, 0xDF], txl0=2, last0=0x08, tag="p6")
    assert (await env.peek(INTSTAT)) == 1
    assert (await env.peek(POLLSTAT)) == 0x03DF
    await env.write(INTSTAT, 1)
    env.done = 0
    # timeout after a single read
    await run_poll(env, c2, 0x05, 4, 1, 1, 0, [0xEF], timeout=True, txl0=2, last0=0xDF, tag="p7")
    assert (await env.peek(INTSTAT)) == 4
    await env.write(INTSTAT, 4)
    env.done = 0
    # a normal write command still uses the TX bytes untouched by polling
    await run_simple(env, c2, 0x02, wr=1, ln=2, preloaded=[0xAA, 0xBB], tag="p-after")
    assert (await env.peek(POLLSTAT)) == 0x00EF


@cocotb.test()
async def test_poll_custom(dut):
    env = await setup(dut, 9)
    c = await env.config(div=1, css=1, csh=0, csd=2, mode=0, late=0)
    hdr = cellbits(0x05, 0, 0, 0, [])
    await env.write(POLLCFG, 0 | (1 << 3) | (0 << 8) | (10 << 16))
    L = await env.write(CMD, cmdword(0x05, 0, 0, 0, 1))
    F = L + 1
    exp1, R1, B1 = poll_frame(env, c, F, hdr, 0x00)
    F2 = R1 + 10
    c2 = mk(0, 1, 0, 2, 0, 0)
    exp2, R2, B2 = poll_frame(env, c2, F2, hdr, 0x01)
    await env.write(POLLCFG, 1 | (0 << 3) | (1 << 8) | (100 << 16))
    await env.write_at(R1 + 2, CLKDIV, 0)
    await env.watch_to(R2 + 30)
    check_idle(env, L, F - 1, 0, "pc1")
    check_out(env, exp1, "pc1")
    check_idle(env, R1 + 1, F2 - 1, 0, "pc1")
    check_out(env, exp2, "pc1")
    check_idle(env, R2 + 1, R2 + 30, 0, "pc1")
    chk(env, L, R2 + 30, "pc1", busy=[(L, 1), (R2, 0)], stall=[(L, 0)], txl=[(L, 0)], rxl=[(L, 0)],
        dc=[(L, 0), (B1, 1), (B2, 2)], pc=[(L, 0), (B1, 1), (B2, 2)], pl=[(L, 0), (B1, 0), (B2, 1)],
        ib=[(L, 0), (R2, 1)], er=[(L, 0)])
    fin(env, c2, R2)
    await env.write(INTSTAT, 1)
    env.done = 0
    # abort while waiting between status reads
    await env.write(POLLCFG, 0 | (1 << 3) | (0 << 8) | (20 << 16))
    L = await env.write(CMD, cmdword(0x05, 0, 0, 0, 1))
    F = first_fall(env, L)
    exp, R, B = poll_frame(env, c2, F, hdr, 0x00)
    X = R + 5
    await env.write_at(X, CTRL, env.ctrl | 0x400)
    await env.watch_to(R + 60)
    check_idle(env, L, F - 1, 0, "pc2")
    check_out(env, exp, "pc2")
    check_idle(env, R + 1, R + 60, 0, "pc2")
    chk(env, L, R + 60, "pc2", busy=[(L, 1), (X, 0)], pc=[(L, 0), (B, 1)], dc=[(L, 0), (B, 1)],
        pl=[(L, 1), (B, 0)], ib=[(L, 0)], er=[(L, 0), (X, 0x10)])
    fin(env, c2, R, 0)
    await env.write(ERRSRC, 0x10)
    # abort inside a status read: no further reads
    L = await env.write(CMD, cmdword(0x05, 0, 0, 0, 1))
    F = first_fall(env, L)
    exp, R0, B = poll_frame(env, c2, F, hdr, 0x00)
    X = F + 7
    aexp, R = abort_exp(exp, X, 1, 0, 0)
    await env.write_at(X, CTRL, env.ctrl | 0x400)
    await env.watch_to(R + 60)
    check_idle(env, L, F - 1, 0, "pc3")
    check_out(env, aexp, "pc3")
    check_idle(env, R + 1, R + 60, 0, "pc3")
    chk(env, L, R + 60, "pc3", busy=[(L, 1), (R, 0)], pc=[(L, 0)], dc=[(L, 0)], pl=[(L, 0)],
        ib=[(L, 0)], er=[(L, 0), (R, 0x10)])
    fin(env, c2, R, 0)
    await env.write(ERRSRC, 0x10)
    await run_simple(env, c2, 0x9F, ln=2, tag="pc-after")


@cocotb.test()
async def test_poll_count_wrap(dut):
    env = await setup(dut, 18)
    c = await env.config(div=0, css=0, csh=0, csd=0)
    env.mconst = 0
    await env.tick(4)
    await env.write(POLLCFG, 0 | (1 << 3))
    L = await env.write(CMD, cmdword(0x05, 0, 0, 0, 1))
    bits = cellbits(0x05, 0, 0, 0, [0])
    nfr = 258
    F = L + 1
    frames = []
    for i in range(nfr):
        exp, R, starts = frame(F, 1, 0, 0, 0, bits)
        frames.append((F, exp, R, starts[15] + 2))
        F = R + 1
    Fl, expl, Rl0, Bl = frames[-1]
    X = Fl + 5
    aexp, R = abort_exp(expl, X, 1, 0, 0)
    await env.write_at(X, CTRL, env.ctrl | 0x400)
    await env.watch_to(R + 80)
    for (Fi, exp, Ri, Bi) in frames[:-1]:
        check_out(env, exp, "wrap")
    check_out(env, aexp, "wrap")
    check_idle(env, R + 1, R + 80, 0, "wrap")
    bs = [(f[3], 1) for f in frames[:-1]]
    chk(env, L, R + 80, "wrap", busy=[(L, 1), (R, 0)], stall=[(L, 0)], txl=[(L, 0)], rxl=[(L, 0)],
        dc=cnt(0, L, bs), pc=cnt(0, L, bs), pl=[(L, 0)], ib=[(L, 0)], er=[(L, 0), (R, 0x10)])
    assert (await env.peek(STATUS)) == statusword(dc=257)
    assert (await env.peek(POLLSTAT)) == 0x0100


@cocotb.test()
async def test_capture(dut):
    env = await setup(dut, 19)
    c = await env.config(div=4, css=1, csh=1, csd=7)
    await run_simple(env, c, 0x06, tag="cap1")

    async def h2(L, F, R):
        await env.write_at(F, CLKDIV, 1)

    await run_simple(env, c, 0x9F, ln=1, hook=h2, tag="cap2")
    c3 = mk(0, 1, 1, 7, 0, 0)

    async def h3(L, F, R):
        await env.write_at(F - 1, CLKDIV, 0)

    await run_simple(env, c3, 0x9F, ln=1, hook=h3, tag="cap3")

    async def h4(L, F, R):
        await env.write_at(F, CSTIME, 5 | (5 << 8) | (0 << 16))

    await run_simple(env, c3, 0xAB, ln=1, hook=h4, tag="cap4")
    c5 = mk(0, 5, 5, 0, 0, 0)

    async def h5(L, F, R):
        await env.write_at(F, CTRL, 3)
        env.ctrl = 3

    await run_simple(env, c5, 0x5A, ln=1, hook=h5, mode_end=1, tag="cap5")
    c6 = await env.config(div=2, css=1, csh=1, csd=0, mode=1, late=0)

    async def h6(L, F, R):
        await env.write(CTRL, 0x6)
        env.ctrl = 6

    await run_simple(env, c6, 0x03, ln=3, hook=h6, tag="cap6")
    c7 = await env.config(div=2, css=1, csh=1, csd=0, mode=1, late=1)

    async def h7(L, F, R):
        await env.write(CTRL, 0x1)
        env.ctrl = 1

    await run_simple(env, c7, 0x03, ln=2, hook=h7, mode_end=0, tag="cap7")
    c8 = mk(2, 1, 1, 0, 0, 0)
    await run_simple(env, c8, 0x03, ln=2, tag="cap8")


@cocotb.test()
async def test_deselect(dut):
    env = await setup(dut, 20)
    c = await env.config(div=2, css=0, csh=0, csd=4)
    await env.write(LEN, 0)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x06)
    await env.write_at(R, CMD, GO | 0x77)      # still busy before R
    L2 = await env.write_at(R + 1, CMD, GO | 0x9E)
    F2 = R + 15
    await env.write(CSTIME, 1 | (0 << 8) | (0 << 16))
    await env.write(CLKDIV, 0)
    c2 = mk(0, 1, 0, 0, 0, 0)
    exp2, R2, st2 = frame(F2, 1, 0, 1, 0, cellbits(0x9E, 0, 0, 0, []))
    await env.watch_to(R2 + 3)
    check_idle(env, L, F - 1, 0, "des1")
    check_out(env, exp, "des1")
    check_idle(env, R + 1, F2 - 1, 0, "des1")
    check_out(env, exp2, "des1")
    check_idle(env, R2 + 1, R2 + 3, 0, "des1")
    chk(env, L, R2 + 3, "des1", busy=[(L, 1), (R, 0), (L2, 1), (R2, 0)], stall=[(L, 0)],
        txl=[(L, 0)], rxl=[(L, 0)], dc=[(L, 0)], ib=[(L, 0), (R, 1)], er=[(L, 0), (R, 4)])
    await env.write(ERRSRC, 4)
    env.lastR = R2
    env.lastD = 1
    env.done = 1
    L3, F3, exp3, R3, st3, nh3 = await start_cmd(env, c2, 0x01)
    L4 = await env.write_at(R3 + 1, CMD, GO | 0x02)
    F4 = R3 + 2
    exp4, R4, st4 = frame(F4, 1, 0, 1, 0, cellbits(0x02, 0, 0, 0, []))
    await env.watch_to(R4 + 3)
    check_idle(env, L3, F3 - 1, 0, "des2")
    check_out(env, exp3, "des2")
    check_idle(env, R3 + 1, F4 - 1, 0, "des2")
    check_out(env, exp4, "des2")
    check_idle(env, R4 + 1, R4 + 3, 0, "des2")
    chk(env, L3, R4 + 3, "des2", busy=[(L3, 1), (R3, 0), (L4, 1), (R4, 0)], stall=[(L3, 0)],
        dc=[(L3, 0)], ib=[(L3, 1)], er=[(L3, 0)])
    env.lastR = R4
    env.lastD = 1
    await run_simple(env, c2, 0x03, ln=1, tag="des-after")


@cocotb.test()
async def test_w1c_irq(dut):
    env = await setup(dut, 21)
    c = await env.config(div=2, css=1, csh=1, csd=0)
    T = 3
    await env.write(INTEN, 1)
    await env.write(LEN, 0)
    L, F, exp, R, starts, nh = await start_cmd(env, c, 0x06)
    await env.write_at(R, INTSTAT, 1)   # clear at the edge DONE sets: stays set
    await env.watch_to(R + 3)
    check_out(env, exp, "w1c")
    assert env.it[R] == 1, "DONE must stay set when set and cleared at the same edge"
    assert env.st[R] == 0x28
    for e in range(L, R + 1):
        assert env.out[e][3] == 0, f"IRQ early at edge {e}"
    assert env.out[R + 1][3] == 1 and env.out[R + 2][3] == 1
    await env.write(INTSTAT, 6)
    assert (await env.peek(INTSTAT)) == 1
    await env.write(INTSTAT, 0)
    assert (await env.peek(INTSTAT)) == 1
    W = await env.write(INTEN, 6)
    await env.tick(2)
    assert env.out[W][3] == 1 and env.out[W + 1][3] == 0
    W = await env.write(INTEN, 1)
    await env.tick(2)
    assert env.out[W][3] == 0 and env.out[W + 1][3] == 1
    W = await env.write(INTSTAT, 1)
    assert (await env.peek(INTSTAT)) == 0
    await env.tick(2)
    assert env.out[W][3] == 1 and env.out[W + 1][3] == 0
    fin(env, c, R, 0)
    # ABORTED set and cleared at the same edge
    await env.write(INTEN, 2)
    L, F, exp, R0, starts, nh = await start_cmd(env, c, 0x06)
    X = starts[2]
    aexp, R = abort_exp(exp, X, T, 1, 0)
    await env.write_at(X, CTRL, env.ctrl | 0x400)
    await env.write_at(R, ERRSRC, 0x1F)
    await env.watch_to(R + 3)
    check_out(env, aexp, "w1c-ab")
    assert env.er[R] == 0x10, "ABORTED must stay set when set and cleared at the same edge"
    assert env.it[R] == 2
    assert env.out[R][3] == 0 and env.out[R + 1][3] == 1
    await env.write(ERRSRC, 0x0F)
    assert (await env.peek(ERRSRC)) == 0x10
    await env.write(INTSTAT, 7)
    assert (await env.peek(INTSTAT)) == 2
    W = await env.write(ERRSRC, 0x10)
    assert (await env.peek(ERRSRC)) == 0
    assert (await env.peek(INTSTAT)) == 0
    await env.tick(2)
    assert env.out[W][3] == 1 and env.out[W + 1][3] == 0
    fin(env, c, R, 0)
    # DONE interrupt timing on a plain command, IRQ masked by INTEN
    await env.write(INTEN, 6)
    await run_simple(env, c, 0x9F, ln=1, tag="w1c-after")
    Rr = env.lastR
    for e in range(Rr - 5, Rr + 4):
        if e in env.out:
            assert env.out[e][3] == 0, "IRQ must stay 0 when DONE is not enabled"
    W = await env.write(INTEN, 7)
    await env.tick(2)
    assert env.out[W][3] == 0 and env.out[W + 1][3] == 1
