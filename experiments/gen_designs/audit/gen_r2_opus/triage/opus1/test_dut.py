import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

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

I_SEL = 0
I_PEN = 1
I_PWR = 2
I_ADR = 3
I_WD = 4
I_MISO = 5
I_CS = 6
I_SCK = 7
I_MOSI = 8
I_IRQ = 9
I_PRD = 10
I_RST = 11

ALL_REGS = [A_CTRL, A_CLKDIV, A_CSTIME, A_CMD, A_ADDR, A_LEN, A_TX, A_RX, A_STATUS,
            A_PCFG, A_PSTAT, A_INTEN, A_INTSTAT, A_ERR, A_ID]


class Env:
    pass


class Frame:
    pass


def m(*a):
    return " ".join(str(x) for x in a)


def chk(cond, *a):
    if not cond:
        raise AssertionError(m(*a))


def rv(sig):
    try:
        return int(sig.value)
    except Exception:
        return -1


# ---------------------------------------------------------------- infrastructure

async def monitor(env):
    dut = env.dut
    prev = 1
    while True:
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        cs = rv(dut.cs_n_o)
        if prev == 1 and cs == 0:
            env.falls += 1
        prev = cs
        env.tr.append((rv(dut.PSEL), rv(dut.PENABLE), rv(dut.PWRITE), rv(dut.PADDR),
                       rv(dut.PWDATA), rv(dut.miso_i), cs, rv(dut.sck_o), rv(dut.mosi_o),
                       rv(dut.IRQ), rv(dut.PRDATA), rv(dut.PRESETn)))


async def miso_driver(env):
    dut = env.dut
    while True:
        await FallingEdge(dut.PCLK)
        if env.miso_fn is None:
            v = env.mrng.getrandbits(1)
        else:
            v = env.miso_fn(len(env.tr))
        dut.miso_i.value = v


def idle(env):
    dut = env.dut
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = env.park


async def setup(dut, seed=1):
    env = Env()
    env.dut = dut
    env.tr = []
    env.falls = 0
    env.park = A_STATUS
    env.miso_fn = None
    env.mrng = random.Random(seed * 7 + 3)
    env.rng = random.Random(seed)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = A_STATUS
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    cocotb.start_soon(monitor(env))
    cocotb.start_soon(miso_driver(env))
    for _ in range(3):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    return env


async def apb(env, addr, data=0, write=1):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = write
    dut.PADDR.value = addr & 0xFFFFFFFF
    dut.PWDATA.value = data & 0xFFFFFFFF
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    val = rv(dut.PRDATA)
    edge = len(env.tr)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    idle(env)
    return val, edge


async def wr(env, addr, data):
    v, e = await apb(env, addr, data, 1)
    return e


async def rd(env, addr):
    v, e = await apb(env, addr, 0, 0)
    return v


async def burst(env, at, ops):
    """Single-cycle accesses; the first one takes effect at edge `at`, the next ones at at+1..."""
    dut = env.dut
    while True:
        await FallingEdge(dut.PCLK)
        n = len(env.tr)
        if n == at:
            break
        chk(n < at, "burst target already passed", at, n)
    vals = []
    for (a, d, w) in ops:
        dut.PSEL.value = 1
        dut.PENABLE.value = 1
        dut.PWRITE.value = w
        dut.PADDR.value = a
        dut.PWDATA.value = d & 0xFFFFFFFF
        await ReadOnly()
        vals.append(rv(dut.PRDATA))
        await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
    idle(env)
    return vals


async def peek(env, addr):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await ReadOnly()
    v = rv(dut.PRDATA)
    await Timer(1, "ns")
    dut.PADDR.value = env.park
    return v


async def wait_edge(env, n):
    while len(env.tr) <= n:
        await FallingEdge(env.dut.PCLK)


async def config(env, div=4, css=1, csh=1, csd=3, mode=0, late=0, en=1):
    await wr(env, A_CLKDIV, div)
    await wr(env, A_CSTIME, css | (csh << 8) | (csd << 16))
    await wr(env, A_CTRL, en | (mode << 1) | (late << 2))


# ---------------------------------------------------------------- models

def bits_of(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def dbits(lst):
    out = []
    for v in lst:
        out += bits_of(v, 8)
    return out


def cmd_bits(op, amode, addr, dummy, data):
    b = bits_of(op, 8)
    if amode == 1:
        b += bits_of(addr & 0xFFFFFF, 24)
    elif amode == 2:
        b += bits_of(addr & 0xFFFFFFFF, 32)
    b += [0] * dummy
    df = len(b)
    return b + list(data), df


def cmdw(op, amode=0, dummy=0, dr=0, poll=0, go=1):
    return (op & 0xFF) | (amode << 8) | (dummy << 12) | (dr << 16) | (poll << 17) | (go << 31)


def cle(lst, e):
    return sum(1 for v in lst if v <= e)


def stw(busy, stall, tx, rx, dc):
    return (busy | (stall << 1) | (int(tx == 8) << 2) | (int(tx == 0) << 3)
            | (int(rx == 8) << 4) | (int(rx == 0) << 5) | (tx << 8) | (rx << 12)
            | ((dc & 0xFFFF) << 16))


def build_frame(F, T, css, csh, mode, bits, df, nbytes, pauses=None, abort_at=None):
    segs = []
    t = F
    segs.append((t, t + (css + 1) * T, mode, 0))
    t += (css + 1) * T
    cells = []
    dec = []
    mo = 0
    for k, b in enumerate(bits):
        if k >= df and (k - df) % 8 == 0:
            j = (k - df) // 8
            dec.append(t)
            p = pauses.get(j, 0) if pauses else 0
            if p:
                segs.append((t, t + p * T, mode, mo))
                t += p * T
        cells.append(t)
        segs.append((t, t + T, 0, b))
        segs.append((t + T, t + 2 * T, 1, b))
        mo = b
        t += 2 * T
    hold = t
    segs.append((t, t + (csh + 1) * T, mode, mo))
    R = t + (csh + 1) * T
    if abort_at is not None and abort_at < hold:
        X = abort_at
        new = []
        lm = 0
        for s in segs:
            if s[0] >= X:
                break
            new.append((s[0], min(s[1], X), s[2], s[3]))
            lm = s[3]
        new.append((X, X + (csh + 1) * T, mode, lm))
        segs = new
        hold = X
        R = X + (csh + 1) * T
        cells = [c for c in cells if c < X]
    fr = Frame()
    fr.F = F
    fr.T = T
    fr.segs = segs
    fr.R = R
    fr.hold = hold
    fr.cells = cells
    fr.dec = dec
    fr.df = df
    fr.mode = mode
    starts = []
    ends = []
    for j in range(nbytes):
        i0 = df + 8 * j
        if i0 < len(cells):
            starts.append(cells[i0])
        i7 = i0 + 7
        if i7 < len(cells):
            e = cells[i7] + 2 * T
            if abort_at is None or e < abort_at:
                ends.append(e)
    fr.starts = starts
    fr.ends = ends
    return fr


def check_frame(env, fr, mode_end, name="frame"):
    tr = env.tr
    chk(tr[fr.F - 1][I_CS] == 1, name, "cs not high before F", fr.F)
    for (s, e, sk, mo) in fr.segs:
        for x in range(s, e):
            r = tr[x]
            chk(r[I_CS] == 0 and r[I_SCK] == sk and r[I_MOSI] == mo, name, "mismatch at edge", x,
                "F", fr.F, "got cs/sck/mosi", r[I_CS], r[I_SCK], r[I_MOSI], "exp sck/mosi", sk, mo)
    r = tr[fr.R]
    chk(r[I_CS] == 1 and r[I_MOSI] == 0 and r[I_SCK] == mode_end, name, "bad end at R", fr.R,
        r[I_CS], r[I_SCK], r[I_MOSI])


def check_idle(env, a, b, mode, name="idle"):
    for x in range(a, b):
        r = env.tr[x]
        chk(r[I_CS] == 1 and r[I_MOSI] == 0 and (mode is None or r[I_SCK] == mode), name,
            "idle mismatch at edge", x, r[I_CS], r[I_SCK], r[I_MOSI])


def check_park(env, a, b, addr, fn, name="park"):
    for x in range(a, b):
        r = env.tr[x]
        if r[I_ADR] == addr:
            exp = fn(x)
            chk(r[I_PRD] == exp, name, "edge", x, "got", hex(r[I_PRD]), "exp", hex(exp))


def sample_bytes(env, fr, late):
    out = []
    for j in range(len(fr.ends)):
        v = 0
        for i in range(8):
            c = fr.cells[fr.df + 8 * j + i]
            E = c + (2 * fr.T if late else fr.T)
            v = (v << 1) | env.tr[E - 2][I_MISO]
        out.append(v)
    return out


async def poll_run(env, F, cfgf, bit, pol, maxpoll, interval, op, amode, addr, dummy, last0,
                   max_frames, after_frame=None):
    count = 0
    last = last0
    frames = []
    k = 0
    while True:
        div, css, csh, csd, mode, late = cfgf(k)
        T = div + 1
        bits, df = cmd_bits(op, amode, addr, dummy, [0] * 8)
        fr = build_frame(F, T, css, csh, mode, bits, df, 1)
        await wait_edge(env, fr.R + 1)
        check_frame(env, fr, mode, m("poll frame", k))
        b = sample_bytes(env, fr, late)[0]
        E = fr.ends[0]
        old = last | (count << 8)
        count = (count + 1) & 0xFF
        last = b
        new = last | (count << 8)
        check_park(env, F, fr.R + 1, A_PSTAT,
                   lambda e, E=E, old=old, new=new: new if e >= E else old, "pollstat")
        frames.append((fr, b))
        if ((b >> bit) & 1) == pol:
            return ("done", frames, count, last)
        if maxpoll and count == maxpoll:
            return ("timeout", frames, count, last)
        if k + 1 >= max_frames:
            return ("more", frames, count, last)
        D = (csd + 1) * T
        nF = fr.R + max(D, interval)
        if after_frame is not None:
            await after_frame(k, fr.R, nF)
        await wait_edge(env, nF)
        check_idle(env, fr.R, nF, mode, "poll gap")
        check_park(env, fr.R + 1, nF, A_PSTAT, lambda e, v=new: v, "pollstat gap")
        F = nF
        k += 1


# ---------------------------------------------------------------- tests: registers

@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_reset_values(dut):
    env = await setup(dut)
    tr = env.tr
    for r in tr:
        if r[I_RST] == 0:
            chk(r[I_CS] == 1 and r[I_SCK] == 0 and r[I_MOSI] == 0 and r[I_IRQ] == 0,
                "outputs during reset", r)
    exp = [(A_CTRL, 0), (A_CLKDIV, 4), (A_CSTIME, 0x30101), (A_CMD, 0), (A_ADDR, 0), (A_LEN, 0),
           (A_TX, 0), (A_RX, 0), (A_STATUS, 0x28), (A_PCFG, 0x01000000), (A_PSTAT, 0),
           (A_INTEN, 0), (A_INTSTAT, 0), (A_ERR, 0), (A_ID, 0x53460102)]
    for a, v in exp:
        got = await peek(env, a)
        chk(got == v, "peek reset", hex(a), hex(got))
        if a != A_RX:
            got = await rd(env, a)
            chk(got == v, "read reset", hex(a), hex(got))
    for a in (0x3C, 0x40, 0x80, 0x100, 0x7FC, 0x800, 0xFFC):
        chk(await peek(env, a) == 0, "unmapped peek", hex(a))
        chk(await rd(env, a) == 0, "unmapped read", hex(a))
    chk(rv(dut.PREADY) == 1, "PREADY")
    chk(rv(dut.sck_o) == 0 and rv(dut.cs_n_o) == 1 and rv(dut.mosi_o) == 0 and rv(dut.IRQ) == 0,
        "outputs after reset")
    chk(await rd(env, A_RX) == 0, "rx empty read")
    chk(await rd(env, A_ERR) == 2, "RXUNF")
    chk(await rd(env, A_INTSTAT) == 2, "ERR bit")
    chk(await peek(env, A_STATUS) == 0x28, "status")
    chk(rv(dut.IRQ) == 0, "irq with inten 0")


async def snapshot(env):
    out = []
    for a in ALL_REGS:
        out.append(await peek(env, a))
    return out


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_registers(dut):
    env = await setup(dut, 2)
    dut = env.dut
    cases = [(A_CLKDIV, 0xFFFFFFFF, 0xFF), (A_CSTIME, 0xFFFFFFFF, 0x000F0F0F),
             (A_CMD, 0x7FFFFFFF, 0x0003F3FF), (A_ADDR, 0xFFFFFFFF, 0xFFFFFFFF),
             (A_LEN, 0xFFFFFFFF, 0xFFFF), (A_PCFG, 0xFFFFFFFF, 0xFFFFFF0F),
             (A_INTEN, 0xFFFFFFFF, 7), (A_CTRL, 0xFFFFF8F8, 0), (A_CTRL, 0x7, 7),
             (A_CTRL, 0xFFFFFFFA, 2), (A_INTSTAT, 0xFFFFFFFF, 0), (A_ERR, 0xFFFFFFFF, 0)]
    for a, v, e in cases:
        await wr(env, a, v)
        got = await peek(env, a)
        chk(got == e, "rw", hex(a), hex(v), hex(got))
    chk(await peek(env, A_STATUS) == 0x28, "status after rw")
    chk(await peek(env, A_ERR) == 0, "no error from CMD without GO")
    for _ in range(4):
        for a, mask in [(A_CLKDIV, 0xFF), (A_CSTIME, 0x000F0F0F), (A_ADDR, 0xFFFFFFFF),
                        (A_LEN, 0xFFFF), (A_PCFG, 0xFFFFFF0F), (A_INTEN, 7), (A_CMD, 0x0003F3FF),
                        (A_CTRL, 7)]:
            v = env.rng.getrandbits(32)
            if a == A_CMD:
                v &= 0x7FFFFFFF
            if a == A_CTRL:
                v &= 0xFFFFF8FF
            await wr(env, a, v)
            got = await peek(env, a)
            chk(got == (v & mask), "rw rand", hex(a), hex(v), hex(got))
    chk(await peek(env, A_ERR) == 0, "no error")
    snap = await snapshot(env)
    for a in (A_STATUS, A_PSTAT, A_ID, A_RX, 0x3C, 0x40, 0x44, 0x48, 0x4C, 0x50, 0x58, 0x80,
              0x100, 0x804, 0x808, 0x80C, 0x810, 0x82C, 0xFFC):
        await wr(env, a, 0xFFFFFFFF)
    snap2 = await snapshot(env)
    chk(snap == snap2, "write to RO/unmapped changed something", snap, snap2)
    for a in (0x3C, 0x40, 0x44, 0x804, 0x808, 0x830, 0xFFC):
        chk(await peek(env, a) == 0, "unmapped read", hex(a))
    # aliasing
    await wr(env, 0xFFFFF007, 0x5A)
    chk(await peek(env, A_CLKDIV) == 0x5A, "alias write")
    chk(await peek(env, 0x12345006) == 0x5A, "alias read")
    chk(await peek(env, 0x1004) == 0x5A, "alias read 2")
    await wr(env, 0x00001011, 0x11223344)
    chk(await peek(env, A_ADDR) == 0x11223344, "alias addr")
    chk(await rd(env, 0xABCDE013) == 0x11223344, "alias addr read")
    # non-access cycles do not write
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = A_CLKDIV
    dut.PWDATA.value = 0x11
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    await ReadOnly()
    chk(rv(dut.PREADY) == 1, "PREADY")
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = A_RX
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    await FallingEdge(dut.PCLK)
    idle(env)
    chk(await peek(env, A_CLKDIV) == 0x5A, "non-access write took effect")
    chk(await peek(env, A_ERR) == 0, "non-read RX access set RXUNF")
    chk(await peek(env, A_STATUS) == 0x28, "status")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_tx_fifo_flags(dut):
    env = await setup(dut, 3)
    tr = env.tr
    await wr(env, A_INTEN, 2)
    for i in range(8):
        await wr(env, A_TX, env.rng.randrange(256))
        st = await peek(env, A_STATUS)
        chk(st == stw(0, 0, i + 1, 0, 0), "tx level", i, hex(st))
    chk(await peek(env, A_TX) == 0, "TXDATA reads 0")
    W9 = await wr(env, A_TX, 0x55)
    await wait_edge(env, W9 + 2)
    chk(tr[W9][I_IRQ] == 0 and tr[W9 + 1][I_IRQ] == 1, "irq after txovf")
    chk(await peek(env, A_STATUS) == stw(0, 0, 8, 0, 0), "full")
    chk(await peek(env, A_ERR) == 1, "TXOVF")
    chk(await peek(env, A_INTSTAT) == 2, "ERR")
    await wr(env, A_INTSTAT, 0xFFFFFFFF)
    chk(await peek(env, A_INTSTAT) == 2, "ERR read-only")
    await wr(env, A_CTRL, 0x200)
    chk(await peek(env, A_STATUS) == stw(0, 0, 8, 0, 0), "rxclr kept tx")
    await wr(env, A_CTRL, 0x100)
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, 0), "txclr")
    for i in range(3):
        await wr(env, A_TX, i)
    await wr(env, A_CTRL, 0x003)
    chk(await peek(env, A_STATUS) == stw(0, 0, 3, 0, 0), "write 0 to txclr")
    chk(await peek(env, A_CTRL) == 3, "ctrl")
    await wr(env, A_CTRL, 0x400)
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, 0), "abort idle flush")
    chk(await peek(env, A_CTRL) == 0, "ctrl after abort write")
    chk(await peek(env, A_ERR) == 1, "no ABORTED when idle")
    W = await wr(env, A_ERR, 0)
    chk(await peek(env, A_ERR) == 1, "w0 no effect")
    W = await wr(env, A_ERR, 1)
    await wait_edge(env, W + 1)
    chk(tr[W][I_IRQ] == 1 and tr[W + 1][I_IRQ] == 0, "irq fall after clear")
    chk(await peek(env, A_ERR) == 0, "cleared")
    chk(await peek(env, A_INTSTAT) == 0, "intstat")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_irq_and_mode(dut):
    env = await setup(dut, 4)
    tr = env.tr
    await config(env, div=0, css=0, csh=0, csd=0)
    W = await wr(env, A_CTRL, 3)
    await wait_edge(env, W + 1)
    chk(tr[W][I_SCK] == 0 and tr[W + 1][I_SCK] == 1, "sck follows mode late")
    W = await wr(env, A_CTRL, 1)
    await wait_edge(env, W + 1)
    chk(tr[W][I_SCK] == 1 and tr[W + 1][I_SCK] == 0, "sck follows mode late 2")
    await wr(env, A_INTEN, 1)
    await wr(env, A_LEN, 0)
    L = await wr(env, A_CMD, cmdw(0x66, 0, 0, 1))
    fr = build_frame(L + 1, 1, 0, 0, 0, bits_of(0x66, 8), 8, 0)
    await burst(env, fr.R, [(A_INTSTAT, 1, 1)])
    await wait_edge(env, fr.R + 3)
    check_frame(env, fr, 0)
    chk(tr[fr.R][I_IRQ] == 0 and tr[fr.R + 1][I_IRQ] == 1, "irq after done")
    chk(await peek(env, A_INTSTAT) == 1, "done survives same-edge clear")
    await wr(env, A_INTSTAT, 6)
    chk(await peek(env, A_INTSTAT) == 1, "write 0 to done")
    W = await wr(env, A_INTSTAT, 1)
    await wait_edge(env, W + 1)
    chk(tr[W][I_IRQ] == 1 and tr[W + 1][I_IRQ] == 0, "irq fall")
    chk(await peek(env, A_INTSTAT) == 0, "done cleared")
    for i in range(9):
        W9 = await wr(env, A_TX, i)
    await wait_edge(env, W9 + 2)
    chk(tr[W9 + 1][I_IRQ] == 0 and tr[W9 + 2][I_IRQ] == 0, "irq masked")
    W = await wr(env, A_INTEN, 2)
    await wait_edge(env, W + 1)
    chk(tr[W][I_IRQ] == 0 and tr[W + 1][I_IRQ] == 1, "irq on enable")
    W = await wr(env, A_INTEN, 5)
    await wait_edge(env, W + 1)
    chk(tr[W][I_IRQ] == 1 and tr[W + 1][I_IRQ] == 0, "irq on disable")
    W = await wr(env, A_INTEN, 7)
    await wait_edge(env, W + 1)
    chk(tr[W][I_IRQ] == 0 and tr[W + 1][I_IRQ] == 1, "irq on enable 2")
    chk(await rd(env, A_RX) == 0, "rx empty")
    chk(await peek(env, A_ERR) == 3, "txovf+rxunf")
    await wr(env, A_ERR, 2)
    chk(await peek(env, A_ERR) == 1, "partial clear")
    W = await wr(env, A_ERR, 1)
    await wait_edge(env, W + 1)
    chk(tr[W][I_IRQ] == 1 and tr[W + 1][I_IRQ] == 0, "irq fall err")
    chk(await peek(env, A_INTSTAT) == 0, "intstat zero")


# ---------------------------------------------------------------- tests: basic commands

@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_write_basic(dut):
    env = await setup(dut, 5)
    tr = env.tr
    await config(env, div=4, css=2, csh=1, csd=3)
    data = [0xA5, 0x3C, 0x81]
    for d in data:
        await wr(env, A_TX, d)
    await wr(env, A_ADDR, 0xAB123456)
    await wr(env, A_LEN, 3)
    await wr(env, A_INTEN, 1)
    L = await wr(env, A_CMD, cmdw(0x02, 1, 2, 1))
    T = 5
    bits, df = cmd_bits(0x02, 1, 0xAB123456, 2, dbits(data))
    fr = build_frame(L + 1, T, 2, 1, 0, bits, df, 3)
    await wr(env, A_ADDR, 0)
    await wr(env, A_LEN, 1)
    await wr(env, A_CMD, cmdw(0x9F, 2, 5, 0, 0, go=0))
    vals = await burst(env, fr.R, [(A_INTSTAT, 0, 0), (A_INTSTAT, 0, 0)])
    chk(vals == [0, 1], "DONE timing", vals)
    await wait_edge(env, fr.R + 4)
    check_frame(env, fr, 0)
    check_idle(env, fr.R, fr.R + 4, 0)
    check_park(env, L + 1, fr.R + 4, A_STATUS,
               lambda e: stw(int(e < fr.R), 0, 3 - cle(fr.starts, e), 0, cle(fr.ends, e)), "status")
    for e in range(L, fr.R + 1):
        chk(tr[e][I_IRQ] == 0, "irq early", e)
    chk(tr[fr.R + 1][I_IRQ] == 1, "irq after done")
    chk(await peek(env, A_INTSTAT) == 1, "intstat")
    chk(await peek(env, A_ERR) == 0, "errsrc")
    chk(await peek(env, A_PSTAT) == 0, "pollstat")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, 3), "status end")
    chk(await peek(env, A_CMD) == cmdw(0x9F, 2, 5, 0, 0, go=0), "cmd readback")
    W = await wr(env, A_INTSTAT, 1)
    await wait_edge(env, W + 1)
    chk(tr[W][I_IRQ] == 1 and tr[W + 1][I_IRQ] == 0, "irq clear")
    chk(await peek(env, A_INTSTAT) == 0, "intstat clear")


async def read_case(dut, div, css, csh, mode, late, amode, addr, dummy, n, op, seed):
    env = await setup(dut, seed)
    await config(env, div=div, css=css, csh=csh, csd=1, mode=mode, late=late)
    await wr(env, A_ADDR, addr)
    await wr(env, A_LEN, n)
    L = await wr(env, A_CMD, cmdw(op, amode, dummy, 0))
    T = div + 1
    bits, df = cmd_bits(op, amode, addr, dummy, [0] * (8 * n))
    fr = build_frame(L + 1, T, css, csh, mode, bits, df, n)
    await wait_edge(env, fr.R + 3)
    check_frame(env, fr, mode)
    check_idle(env, fr.R, fr.R + 3, mode)
    exp = sample_bytes(env, fr, late)
    check_park(env, L + 1, fr.R + 3, A_STATUS,
               lambda e: stw(int(e < fr.R), 0, 0, cle(fr.ends, e), cle(fr.ends, e)), "status")
    chk(await peek(env, A_INTSTAT) == 1, "done")
    chk(await peek(env, A_ERR) == 0, "err")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, n, n), "status end")
    chk(await peek(env, A_RX) == exp[0], "rx peek")
    chk(await peek(env, A_RX) == exp[0], "rx peek 2")
    for i in range(n):
        v = await rd(env, A_RX)
        chk(v == exp[i], "rx data", i, hex(v), hex(exp[i]))
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, n), "status empty")
    chk(await peek(env, A_RX) == 0, "rx empty peek")
    chk(await peek(env, A_ERR) == 0, "no err")
    chk(await rd(env, A_RX) == 0, "rx empty read")
    chk(await peek(env, A_ERR) == 2, "rxunf")
    chk(await peek(env, A_INTSTAT) == 3, "intstat")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_read_a(dut):
    await read_case(dut, 2, 1, 2, 0, 0, 1, 0x00A1B2C3, 8, 5, 0x0B, 11)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_read_b(dut):
    await read_case(dut, 0, 0, 0, 1, 1, 2, 0xDEADBEEF, 0, 8, 0x13, 12)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_read_c(dut):
    await read_case(dut, 3, 4, 3, 1, 0, 0, 0x55AA55AA, 3, 4, 0x9F, 13)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_read_d(dut):
    await read_case(dut, 1, 15, 15, 0, 1, 2, 0x80000001, 15, 3, 0xEB, 14)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_div255(dut):
    env = await setup(dut, 15)
    await config(env, div=255, css=0, csh=0, csd=0, mode=1)
    await wr(env, A_LEN, 0)
    L = await wr(env, A_CMD, cmdw(0xC3, 0, 0, 1))
    fr = build_frame(L + 1, 256, 0, 0, 1, bits_of(0xC3, 8), 8, 0)
    await wait_edge(env, fr.R + 2)
    check_frame(env, fr, 1)
    check_idle(env, fr.R, fr.R + 2, 1)
    chk(await peek(env, A_INTSTAT) == 1, "done")


# ---------------------------------------------------------------- deselect / capture

@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_deselect_capture(dut):
    env = await setup(dut, 16)
    await config(env, div=4, css=0, csh=0, csd=15, mode=0)
    await wr(env, A_LEN, 0)
    L1 = await wr(env, A_CMD, cmdw(0x06, 0, 0, 1))
    fr1 = build_frame(L1 + 1, 5, 0, 0, 0, bits_of(0x06, 8), 8, 0)
    await wr(env, A_LEN, 1)
    await wait_edge(env, fr1.R)
    check_frame(env, fr1, 0, "frame1")
    R1 = fr1.R
    L2 = await wr(env, A_CMD, cmdw(0x05, 0, 0, 0))
    F2 = R1 + 80
    chk(L2 + 1 < F2 - 3, "timing setup")
    await burst(env, F2 - 1, [(A_CTRL, 3, 1), (A_CLKDIV, 1, 1)])
    bits2, df2 = cmd_bits(0x05, 0, 0, 0, [0] * 8)
    fr2 = build_frame(F2, 5, 0, 0, 1, bits2, df2, 1)
    await wait_edge(env, F2 + 20)
    await wr(env, A_CTRL, 1)
    await wr(env, A_CSTIME, 3 | (2 << 8))
    await wait_edge(env, fr2.R)
    check_idle(env, R1, F2, 0, "gap1")
    check_frame(env, fr2, 0, "frame2")
    b2 = sample_bytes(env, fr2, 0)
    R2 = fr2.R
    await wr(env, A_TX, 0x5A)
    L3 = await wr(env, A_CMD, cmdw(0x02, 0, 0, 1))
    F3 = R2 + 80
    chk(L3 + 1 < F3, "timing setup 3")
    fr3 = build_frame(F3, 2, 3, 2, 0, bits_of(0x02, 8) + bits_of(0x5A, 8), 8, 1)
    await wait_edge(env, fr3.R)
    check_idle(env, R2, F3, 0, "gap2")
    check_frame(env, fr3, 0, "frame3")
    R3 = fr3.R
    L4 = await wr(env, A_CMD, cmdw(0x03, 0, 0, 0))
    chk(L4 + 1 >= R3 + 2, "timing setup 4")
    fr4 = build_frame(L4 + 1, 2, 3, 2, 0, bits_of(0x03, 8) + [0] * 8, 8, 1)
    await wait_edge(env, fr4.R + 2)
    check_idle(env, R3, L4 + 1, 0, "gap3")
    check_frame(env, fr4, 0, "frame4")
    b4 = sample_bytes(env, fr4, 0)
    chk(await rd(env, A_RX) == b2[0], "rx byte frame2")
    chk(await rd(env, A_RX) == b4[0], "rx byte frame4")
    chk(await peek(env, A_INTSTAT) == 1, "done")
    chk(await peek(env, A_ERR) == 0, "err")


# ---------------------------------------------------------------- backpressure

async def rx_bp_case(dut, off):
    env = await setup(dut, 20 + off)
    await config(env, div=2, css=1, csh=1, csd=0)
    await wr(env, A_LEN, 9)
    L = await wr(env, A_CMD, cmdw(0x03))
    T = 3
    F = L + 1
    bits, df = cmd_bits(0x03, 0, 0, 0, [0] * 72)
    D8 = F + (2 + 2 * 72) * T
    p = (off + T - 1) // T
    fr = build_frame(F, T, 1, 1, 0, bits, df, 9, pauses={8: p})
    chk(fr.dec[8] == D8, "model")
    X = D8 + off
    t = D8 + p * T
    chk(fr.starts[8] == t, "model2")
    vals = await burst(env, X, [(A_RX, 0, 0)])
    await wait_edge(env, fr.R + 3)
    check_frame(env, fr, 0)
    exp = sample_bytes(env, fr, 0)
    chk(vals[0] == exp[0], "rx first byte", vals, exp)
    check_park(env, L + 1, fr.R + 3, A_STATUS,
               lambda e: stw(int(e < fr.R), int(D8 <= e < t), 0,
                             cle(fr.ends, e) - int(e >= X), cle(fr.ends, e)), "status")
    chk(await peek(env, A_INTSTAT) == 1, "done")
    chk(await peek(env, A_ERR) == 0, "err")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 8, 9), "status end")
    for i in range(1, 9):
        v = await rd(env, A_RX)
        chk(v == exp[i], "rx", i, v, exp[i])


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_rx_backpressure_tick(dut):
    await rx_bp_case(dut, 6)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_rx_backpressure_offtick(dut):
    await rx_bp_case(dut, 7)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_tx_backpressure(dut):
    env = await setup(dut, 30)
    await config(env, div=3, css=0, csh=2, csd=0)
    d = [0xC6, 0x39, 0xF0]
    await wr(env, A_TX, d[0])
    await wr(env, A_LEN, 3)
    L = await wr(env, A_CMD, cmdw(0x02, 0, 0, 1))
    T = 4
    F = L + 1
    S0 = F + 17 * T
    D1 = S0 + 16 * T
    X1 = D1 + 2 * T
    t1 = X1 + T
    D2 = t1 + 16 * T
    X2 = D2 + 5
    t2 = D2 + 2 * T
    fr = build_frame(F, T, 0, 2, 0, bits_of(0x02, 8) + dbits(d), 8, 3, pauses={1: 3, 2: 2})
    chk(fr.dec == [S0, D1, D2] and fr.starts == [S0, t1, t2], "model")
    await burst(env, X1, [(A_TX, d[1], 1)])
    await burst(env, X2, [(A_TX, d[2], 1)])
    await wait_edge(env, fr.R + 3)
    check_frame(env, fr, 0)
    check_park(env, L + 1, fr.R + 3, A_STATUS,
               lambda e: stw(int(e < fr.R), int(D1 <= e < t1 or D2 <= e < t2),
                             1 - int(e >= S0) + int(e >= X1) - int(e >= t1) + int(e >= X2)
                             - int(e >= t2), 0, cle(fr.ends, e)), "status")
    chk(await peek(env, A_INTSTAT) == 1, "done")
    chk(await peek(env, A_ERR) == 0, "err")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, 3), "status end")


# ---------------------------------------------------------------- FIFO corner cases

@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_txovf_at_decision(dut):
    env = await setup(dut, 40)
    await config(env, div=1, css=0, csh=0, csd=0)
    pb = [env.rng.randrange(256) for _ in range(8)]
    for v in pb:
        await wr(env, A_TX, v)
    await wr(env, A_LEN, 2)
    L = await wr(env, A_CMD, cmdw(0x02, 0, 0, 1))
    F = L + 1
    fr = build_frame(F, 2, 0, 0, 0, bits_of(0x02, 8) + dbits(pb[0:2]), 8, 2)
    S0 = fr.starts[0]
    chk(S0 == F + 34, "model")
    await burst(env, S0, [(A_TX, 0xEE, 1)])
    await wait_edge(env, fr.R + 2)
    check_frame(env, fr, 0)
    check_park(env, L + 1, fr.R + 2, A_STATUS,
               lambda e: stw(int(e < fr.R), 0, 8 - cle(fr.starts, e), 0, cle(fr.ends, e)), "status")
    chk(await peek(env, A_ERR) == 1, "txovf")
    chk(await peek(env, A_INTSTAT) == 3, "intstat")
    chk(await peek(env, A_STATUS) == stw(0, 0, 6, 0, 2), "status end")
    await wr(env, A_LEN, 6)
    L2 = await wr(env, A_CMD, cmdw(0x02, 0, 0, 1))
    fr2 = build_frame(L2 + 1, 2, 0, 0, 0, bits_of(0x02, 8) + dbits(pb[2:8]), 8, 6)
    await wait_edge(env, fr2.R + 1)
    check_frame(env, fr2, 0, "frame2")
    check_park(env, L2 + 1, fr2.R + 1, A_STATUS,
               lambda e: stw(int(e < fr2.R), 0, 6 - cle(fr2.starts, e), 0, cle(fr2.ends, e)),
               "status2")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_txclr_at_decision(dut):
    env = await setup(dut, 41)
    await config(env, div=1, css=0, csh=0, csd=0)
    p0, p1, q = 0x96, 0x0F, 0xE1
    await wr(env, A_TX, p0)
    await wr(env, A_TX, p1)
    await wr(env, A_LEN, 2)
    L = await wr(env, A_CMD, cmdw(0x02, 0, 0, 1))
    F = L + 1
    S0 = F + 34
    D1 = S0 + 32
    X = D1 + 3
    t = D1 + 4
    fr = build_frame(F, 2, 0, 0, 0, bits_of(0x02, 8) + dbits([p0, q]), 8, 2, pauses={1: 2})
    chk(fr.starts == [S0, t], "model")
    await burst(env, S0, [(A_CTRL, 0x101, 1)])
    await burst(env, X, [(A_TX, q, 1)])
    await wait_edge(env, fr.R + 2)
    check_frame(env, fr, 0)
    check_park(env, L + 1, fr.R + 2, A_STATUS,
               lambda e: stw(int(e < fr.R), int(D1 <= e < t),
                             2 if e < S0 else (1 if X <= e < t else 0), 0, cle(fr.ends, e)),
               "status")
    chk(await peek(env, A_ERR) == 0, "err")
    chk(await peek(env, A_INTSTAT) == 1, "done")
    chk(await peek(env, A_CTRL) == 1, "ctrl")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_rx_read_at_byte_end(dut):
    env = await setup(dut, 42)
    await config(env, div=1, css=0, csh=0, csd=0)
    await wr(env, A_LEN, 2)
    L = await wr(env, A_CMD, cmdw(0x03))
    F = L + 1
    fr = build_frame(F, 2, 0, 0, 0, bits_of(0x03, 8) + [0] * 16, 8, 2)
    E0, E1 = fr.ends
    v0 = await burst(env, E0, [(A_RX, 0, 0)])
    v1 = await burst(env, E1, [(A_RX, 0, 0)])
    await wait_edge(env, fr.R + 2)
    check_frame(env, fr, 0)
    exp = sample_bytes(env, fr, 0)
    chk(v0 == [0], "read empty", v0)
    chk(v1 == [exp[0]], "read byte0", v1, exp)
    check_park(env, L + 1, fr.R + 2, A_STATUS,
               lambda e: stw(int(e < fr.R), 0, 0, int(e >= E0), cle(fr.ends, e)), "status")
    chk(await peek(env, A_ERR) == 2, "rxunf")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 1, 2), "status end")
    chk(await rd(env, A_RX) == exp[1], "byte1 kept")


async def rx_dec_case(dut, clr):
    env = await setup(dut, 43 + clr)
    await config(env, div=0, css=0, csh=0, csd=0)
    await wr(env, A_LEN, 9)
    L = await wr(env, A_CMD, cmdw(0x03))
    F = L + 1
    fr = build_frame(F, 1, 0, 0, 0, bits_of(0x03, 8) + [0] * 72, 8, 9)
    D8 = fr.dec[8]
    chk(D8 == fr.ends[7] and D8 == F + 145, "model")
    if clr:
        await burst(env, D8, [(A_CTRL, 0x201, 1)])
    else:
        vals = await burst(env, D8, [(A_RX, 0, 0)])
    await wait_edge(env, fr.R + 2)
    check_frame(env, fr, 0)
    exp = sample_bytes(env, fr, 0)
    if clr:
        fn = lambda e: stw(int(e < fr.R), 0, 0,
                           cle(fr.ends, e) if e < D8 else cle(fr.ends, e) - 8, cle(fr.ends, e))
    else:
        chk(vals[0] == exp[0], "read at decision", vals, exp)
        fn = lambda e: stw(int(e < fr.R), 0, 0, cle(fr.ends, e) - int(e >= D8), cle(fr.ends, e))
    check_park(env, L + 1, fr.R + 2, A_STATUS, fn, "status")
    chk(await peek(env, A_ERR) == 0, "err")
    if clr:
        chk(await peek(env, A_STATUS) == stw(0, 0, 0, 1, 9), "status end")
        chk(await rd(env, A_RX) == exp[8], "last byte")
    else:
        chk(await peek(env, A_STATUS) == stw(0, 0, 0, 8, 9), "status end")
        for i in range(1, 9):
            chk(await rd(env, A_RX) == exp[i], "rx", i)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_rx_read_at_decision(dut):
    await rx_dec_case(dut, 0)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_rxclr_at_decision(dut):
    await rx_dec_case(dut, 1)


# ---------------------------------------------------------------- polling

@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_poll_timeout(dut):
    env = await setup(dut, 50)
    tr = env.tr
    await config(env, div=1, css=0, csh=0, csd=1)
    env.miso_fn = lambda n: 1
    await wr(env, A_TX, 0x77)
    await wr(env, A_LEN, 5)
    await wr(env, A_PCFG, 2 | (0 << 3) | (3 << 8) | (20 << 16))
    await wr(env, A_INTEN, 4)
    env.park = A_PSTAT
    L = await wr(env, A_CMD, cmdw(0x05, 0, 0, 1, 1))
    newcfg = 2 | (1 << 3) | (1 << 8) | (2 << 16)
    await wr(env, A_PCFG, newcfg)
    res = await poll_run(env, L + 1, lambda k: (1, 0, 0, 1, 0, 0), 2, 0, 3, 20, 0x05, 0, 0, 0,
                         0, 10)
    chk(res[0] == "timeout" and len(res[1]) == 3, "timeout result", res[0], len(res[1]))
    for fr, b in res[1]:
        chk(b == 0xFF, "status byte", b)
    R = res[1][-1][0].R
    await wait_edge(env, R + 60)
    check_idle(env, R, R + 60, 0)
    for e in range(L, R + 1):
        chk(tr[e][I_IRQ] == 0, "irq early", e)
    chk(tr[R + 1][I_IRQ] == 1, "irq timeout")
    env.park = A_STATUS
    chk(await peek(env, A_STATUS) == stw(0, 0, 1, 0, 3), "status")
    chk(await peek(env, A_PSTAT) == (0xFF | (3 << 8)), "pollstat")
    chk(await peek(env, A_INTSTAT) == 4, "intstat")
    chk(await peek(env, A_ERR) == 0, "err")
    chk(await peek(env, A_PCFG) == newcfg, "pcfg stored")
    await wr(env, A_INTSTAT, 1)
    chk(await peek(env, A_INTSTAT) == 4, "timeout not cleared by bit0")
    await wr(env, A_INTSTAT, 4)
    chk(await peek(env, A_INTSTAT) == 0, "timeout cleared")
    await wr(env, A_LEN, 0)
    L2 = await wr(env, A_CMD, cmdw(0x06, 0, 0, 1))
    fr2 = build_frame(L2 + 1, 2, 0, 0, 0, bits_of(0x06, 8), 8, 0)
    chk(await peek(env, A_PSTAT) == 0xFF, "count reset, last kept")
    await wait_edge(env, fr2.R + 1)
    check_frame(env, fr2, 0)
    chk(await peek(env, A_PSTAT) == 0xFF, "pollstat after write cmd")
    chk(await peek(env, A_STATUS) == stw(0, 0, 1, 0, 0), "status after write cmd")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_poll_match_forced(dut):
    env = await setup(dut, 51)
    tr = env.tr
    await config(env, div=1, css=1, csh=0, csd=0)
    env.miso_fn = lambda n: 1 if env.falls < 3 else 0
    await wr(env, A_ADDR, 0x00ABCDEF)
    await wr(env, A_PCFG, 0 | (0 << 3) | (3 << 8) | (30 << 16))
    await wr(env, A_INTEN, 5)
    env.park = A_PSTAT
    L = await wr(env, A_CMD, cmdw(0x05, 1, 2, 0, 1))
    res = await poll_run(env, L + 1, lambda k: (1, 1, 0, 0, 0, 0), 0, 0, 3, 30, 0x05, 1,
                         0x00ABCDEF, 2, 0, 10)
    chk(res[0] == "done" and len(res[1]) == 3, "match result", res[0], len(res[1]))
    chk([b for fr, b in res[1]] == [0xFF, 0xFF, 0x00], "bytes")
    R = res[1][-1][0].R
    await wait_edge(env, R + 50)
    check_idle(env, R, R + 50, 0)
    for e in range(L, R + 1):
        chk(tr[e][I_IRQ] == 0, "irq early", e)
    chk(tr[R + 1][I_IRQ] == 1, "irq done")
    env.park = A_STATUS
    chk(await peek(env, A_INTSTAT) == 1, "done not timeout")
    chk(await peek(env, A_PSTAT) == (3 << 8), "pollstat")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, 3), "status")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_poll_random(dut):
    env = await setup(dut, 52)
    await config(env, div=2, css=1, csh=1, csd=2, mode=1, late=1)
    await wr(env, A_ADDR, 0x12345678)
    await wr(env, A_PCFG, 5 | (1 << 3) | (6 << 8) | (0 << 16))
    env.park = A_PSTAT
    L = await wr(env, A_CMD, cmdw(0x70, 2, 1, 0, 1))

    async def af(k, R, nF):
        if k == 0:
            W = await wr(env, A_CLKDIV, 0)
            chk(W <= nF - 1, "callback too late")

    res = await poll_run(env, L + 1, lambda k: (2 if k == 0 else 0, 1, 1, 2, 1, 1), 5, 1, 6, 0,
                         0x70, 2, 0x12345678, 1, 0, 10, af)
    chk(res[0] in ("done", "timeout"), "result", res[0])
    R = res[1][-1][0].R
    await wait_edge(env, R + 30)
    check_idle(env, R, R + 30, 1)
    env.park = A_STATUS
    if res[0] == "done":
        chk(await peek(env, A_INTSTAT) == 1, "done")
    else:
        chk(len(res[1]) == 6, "timeout frames")
        chk(await peek(env, A_INTSTAT) == 4, "timeout")
    chk(await peek(env, A_PSTAT) == (res[3] | (res[2] << 8)), "pollstat")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, len(res[1])), "status")


@cocotb.test(timeout_time=3000, timeout_unit="us")
async def test_poll_count_wrap(dut):
    env = await setup(dut, 53)
    await config(env, div=0, css=0, csh=0, csd=0)
    env.miso_fn = lambda n: 1
    await wr(env, A_PCFG, 0)
    env.park = A_PSTAT
    L = await wr(env, A_CMD, cmdw(0x05, 0, 0, 0, 1))
    res = await poll_run(env, L + 1, lambda k: (0, 0, 0, 0, 0, 0), 0, 0, 0, 0, 0x05, 0, 0, 0,
                         0, 258)
    chk(res[0] == "more" and len(res[1]) == 258, "wrap result", res[0])
    R = res[1][-1][0].R
    X = await wr(env, A_CTRL, 0x401)
    fr = build_frame(R + 1, 1, 0, 0, 0, bits_of(0x05, 8) + [0] * 8, 8, 1, abort_at=X)
    await wait_edge(env, fr.R + 40)
    check_frame(env, fr, 0, "aborted poll frame")
    check_idle(env, fr.R, fr.R + 40, 0)
    env.park = A_STATUS
    chk(await peek(env, A_PSTAT) == (0xFF | (2 << 8)), "pollstat wrap")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, 258), "dcount")
    chk(await peek(env, A_ERR) == 0x10, "aborted")
    chk(await peek(env, A_INTSTAT) == 2, "intstat")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_poll_abort_wait(dut):
    env = await setup(dut, 54)
    await config(env, div=1, css=0, csh=0, csd=0)
    env.miso_fn = lambda n: 1
    await wr(env, A_PCFG, 0 | (0 << 3) | (0 << 8) | (50 << 16))
    env.park = A_PSTAT
    L = await wr(env, A_CMD, cmdw(0x05, 0, 0, 0, 1))
    res = await poll_run(env, L + 1, lambda k: (1, 0, 0, 0, 0, 0), 0, 0, 0, 50, 0x05, 0, 0, 0,
                         0, 1)
    chk(res[0] == "more", "result")
    R = res[1][-1][0].R
    env.park = A_STATUS
    X = await wr(env, A_CTRL, 0x401)
    chk(X < R + 50, "abort while waiting")
    await wait_edge(env, R + 150)
    check_idle(env, R, R + 150, 0)
    chk(env.tr[X + 1][I_ADR] == A_STATUS and env.tr[X + 1][I_PRD] == stw(0, 0, 0, 0, 1),
        "busy cleared at abort")
    chk(await peek(env, A_PSTAT) == (0xFF | (1 << 8)), "pollstat")
    chk(await peek(env, A_ERR) == 0x10, "aborted")
    chk(await peek(env, A_INTSTAT) == 2, "intstat")


# ---------------------------------------------------------------- abort

async def abort_wait_case(dut, at_f):
    env = await setup(dut, 60 + at_f)
    tr = env.tr
    await config(env, div=4, css=0, csh=0, csd=15)
    await wr(env, A_LEN, 0)
    await wr(env, A_INTEN, 2)
    L1 = await wr(env, A_CMD, cmdw(0x06, 0, 0, 1))
    fr1 = build_frame(L1 + 1, 5, 0, 0, 0, bits_of(0x06, 8), 8, 0)
    await wait_edge(env, fr1.R)
    R1 = fr1.R
    await wr(env, A_CMD, cmdw(0x05, 0, 0, 1))
    F2 = R1 + 80
    X = F2 if at_f else R1 + 40
    await burst(env, X, [(A_CTRL, 0x401, 1)])
    await wait_edge(env, R1 + 200)
    check_frame(env, fr1, 0)
    check_idle(env, R1, R1 + 200, 0)
    chk(tr[X - 1][I_ADR] == A_STATUS and (tr[X - 1][I_PRD] & 1) == 1, "busy before abort")
    chk(tr[X + 1][I_ADR] == A_STATUS and tr[X + 1][I_PRD] == stw(0, 0, 0, 0, 0),
        "idle after abort")
    chk(tr[X][I_IRQ] == 0 and tr[X + 1][I_IRQ] == 1, "aborted irq timing")
    chk(await peek(env, A_ERR) == 0x10, "aborted")
    chk(await peek(env, A_INTSTAT) == 3, "intstat")
    L3 = await wr(env, A_CMD, cmdw(0x06, 0, 0, 1))
    fr3 = build_frame(L3 + 1, 5, 0, 0, 0, bits_of(0x06, 8), 8, 0)
    await wait_edge(env, fr3.R + 1)
    check_frame(env, fr3, 0, "frame3")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_abort_waiting(dut):
    await abort_wait_case(dut, 0)


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_abort_waiting_at_fall(dut):
    await abort_wait_case(dut, 1)


async def abort_case(dut, kind):
    env = await setup(dut, 70 + len(kind))
    tr = env.tr
    await config(env, div=2, css=2, csh=1, csd=15)
    for v in (1, 2, 3):
        await wr(env, A_TX, v)
    await wr(env, A_ADDR, 0x00C0FFEE)
    await wr(env, A_LEN, 4)
    await wr(env, A_INTEN, 3)
    L = await wr(env, A_CMD, cmdw(0x0B, 1, 0, 0))
    T = 3
    F = L + 1
    bits, df = cmd_bits(0x0B, 1, 0xC0FFEE, 0, [0] * 32)
    base = build_frame(F, T, 2, 1, 0, bits, df, 4)
    if kind == "setup":
        X = F + 2
    elif kind == "cell":
        X = base.cells[df + 8 + 3] + 1
    elif kind == "end0":
        X = base.ends[0]
    elif kind == "hold":
        X = base.hold + 1
    else:
        X = base.R
    fr = build_frame(F, T, 2, 1, 0, bits, df, 4, abort_at=X)
    await burst(env, X, [(A_CTRL, 0x401, 1)])
    await wait_edge(env, fr.R + 3)
    check_frame(env, fr, 0)
    check_idle(env, fr.R, fr.R + 3, 0)
    check_park(env, L + 1, fr.R + 3, A_STATUS,
               lambda e: stw(int(e < fr.R), 0, 3 if e < X else 0,
                             cle(fr.ends, e) if e < X else 0, cle(fr.ends, e)), "status")
    for e in range(L, fr.R + 1):
        chk(tr[e][I_IRQ] == 0, "irq early", e)
    chk(tr[fr.R + 1][I_IRQ] == 1, "irq after aborted end")
    chk(await rd(env, A_ERR) == 0x10, "aborted")
    chk(await rd(env, A_INTSTAT) == 2, "no done")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, len(fr.ends)), "status end")
    chk(await peek(env, A_CTRL) == 1, "ctrl")
    L2 = await wr(env, A_CMD, cmdw(0x0B, 1, 0, 0))
    D = 16 * T
    chk(L2 + 1 < fr.R + D, "timing setup")
    F2 = fr.R + D
    fr2 = build_frame(F2, T, 2, 1, 0, bits, df, 4)
    await wait_edge(env, fr2.R + 1)
    check_idle(env, fr.R, F2, 0, "deselect after abort")
    check_frame(env, fr2, 0, "frame2")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_abort_setup(dut):
    await abort_case(dut, "setup")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_abort_cell(dut):
    await abort_case(dut, "cell")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_abort_byte_end(dut):
    await abort_case(dut, "end0")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_abort_hold(dut):
    await abort_case(dut, "hold")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_abort_at_rise(dut):
    await abort_case(dut, "R")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_abort_pause(dut):
    env = await setup(dut, 80)
    await config(env, div=0, css=0, csh=1, csd=0)
    await wr(env, A_LEN, 9)
    L = await wr(env, A_CMD, cmdw(0x03))
    F = L + 1
    D8 = F + 145
    X = D8 + 5
    bits = bits_of(0x03, 8) + [0] * 72
    fr = build_frame(F, 1, 0, 1, 0, bits, 8, 9, pauses={8: 1000}, abort_at=X)
    chk(fr.dec[8] == D8 and fr.R == X + 2 and len(fr.ends) == 8, "model")
    await burst(env, X, [(A_CTRL, 0x401, 1)])
    await wait_edge(env, fr.R + 3)
    check_frame(env, fr, 0)
    check_idle(env, fr.R, fr.R + 3, 0)
    check_park(env, L + 1, fr.R + 3, A_STATUS,
               lambda e: stw(int(e < fr.R), int(D8 <= e < X), 0,
                             cle(fr.ends, e) if e < X else 0, cle(fr.ends, e)), "status")
    chk(await peek(env, A_ERR) == 0x10, "aborted")
    chk(await peek(env, A_INTSTAT) == 2, "intstat")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, 8), "status end")


# ---------------------------------------------------------------- errors

@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_badcmd(dut):
    env = await setup(dut, 90)
    L = await wr(env, A_CMD, cmdw(0x03, 1, 4, 1, 1))
    await wait_edge(env, L + 30)
    check_idle(env, L, L + 30, 0)
    chk(await peek(env, A_ERR) == 8, "badcmd en=0")
    chk(await peek(env, A_STATUS) == 0x28, "not busy")
    chk(await peek(env, A_CMD) == cmdw(0x03, 1, 4, 1, 1, go=0), "cmd stored")
    chk(await peek(env, A_INTSTAT) == 2, "err")
    await wr(env, A_ERR, 0)
    chk(await peek(env, A_ERR) == 8, "w0")
    await wr(env, A_ERR, 0x17)
    chk(await peek(env, A_ERR) == 8, "other bits")
    await wr(env, A_ERR, 8)
    chk(await peek(env, A_ERR) == 0, "cleared")
    await wr(env, A_CTRL, 1)
    L2 = await wr(env, A_CMD, cmdw(0x03, 3, 0, 0))
    await wait_edge(env, L2 + 30)
    check_idle(env, L2, L2 + 30, 0)
    chk(await peek(env, A_ERR) == 8, "badcmd amode3")
    chk(await peek(env, A_CMD) == 0x303, "cmd stored amode3")
    chk(await peek(env, A_STATUS) == 0x28, "not busy 2")
    await wr(env, A_ERR, 8)
    await wr(env, A_LEN, 0)
    L3 = await wr(env, A_CMD, cmdw(0x03, 0, 0, 1))
    fr = build_frame(L3 + 1, 5, 1, 1, 0, bits_of(0x03, 8), 8, 0)
    await wait_edge(env, fr.R + 1)
    check_frame(env, fr, 0)
    chk(await peek(env, A_ERR) == 0, "no err")
    chk(await peek(env, A_INTSTAT) == 1, "done")


@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_cmdbusy(dut):
    env = await setup(dut, 91)
    tr = env.tr
    await config(env, div=2, css=0, csh=0, csd=0)
    await wr(env, A_LEN, 0)
    L = await wr(env, A_CMD, cmdw(0x9A, 0, 0, 1))
    fr = build_frame(L + 1, 3, 0, 0, 0, bits_of(0x9A, 8), 8, 0)
    await wr(env, A_CMD, cmdw(0x11, 3, 0, 0))
    chk(await rd(env, A_ERR) == 4, "cmdbusy not badcmd")
    await wr(env, A_CTRL, 0)
    await wr(env, A_ADDR, 0x123)
    await wr(env, A_LEN, 7)
    await wr(env, A_CMD, cmdw(0x22, 2, 1, 1))
    chk(await rd(env, A_ERR) == 4, "cmdbusy with en=0")
    await wr(env, A_ERR, 4)
    await wr(env, A_CTRL, 1)
    chk(len(tr) < fr.R - 1, "timing setup")
    await burst(env, fr.R, [(A_CMD, cmdw(0x33, 0, 0, 1), 1)])
    await wait_edge(env, fr.R + 60)
    check_frame(env, fr, 0)
    check_idle(env, fr.R, fr.R + 60, 0)
    chk(await peek(env, A_ERR) == 4, "cmdbusy at end edge")
    chk(await peek(env, A_INTSTAT) == 3, "done+err")
    chk(await peek(env, A_STATUS) == stw(0, 0, 0, 0, 0), "idle")
    chk(await peek(env, A_CMD) == cmdw(0x33, 0, 0, 1, go=0), "cmd stored")
    await wr(env, A_LEN, 0)
    L2 = await wr(env, A_CMD, cmdw(0x44, 0, 0, 1))
    fr2 = build_frame(L2 + 1, 3, 0, 0, 0, bits_of(0x44, 8), 8, 0)
    await wait_edge(env, fr2.R + 1)
    check_frame(env, fr2, 0, "frame2")


# ---------------------------------------------------------------- async reset

@cocotb.test(timeout_time=2000, timeout_unit="us")
async def test_async_reset(dut):
    env = await setup(dut, 95)
    tr = env.tr
    await config(env, div=4, css=0, csh=0, csd=15)
    await wr(env, A_LEN, 0)
    L = await wr(env, A_CMD, cmdw(0x06, 0, 0, 1))
    fr = build_frame(L + 1, 5, 0, 0, 0, bits_of(0x06, 8), 8, 0)
    await wait_edge(env, fr.R)
    check_frame(env, fr, 0)
    dut.PRESETn.value = 0
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await config(env, div=4, css=0, csh=0, csd=15)
    L2 = await wr(env, A_CMD, cmdw(0x06, 0, 0, 1))
    chk(L2 + 1 < fr.R + 80, "timing setup")
    fr2 = build_frame(L2 + 1, 5, 0, 0, 0, bits_of(0x06, 8), 8, 0)
    await wait_edge(env, fr2.R + 1)
    check_frame(env, fr2, 0, "frame after reset")
    # mid-frame asynchronous reset
    await config(env, div=4, css=0, csh=0, csd=0, mode=1)
    await wr(env, A_INTEN, 2)
    for i in range(9):
        await wr(env, A_TX, 0xFF)
    await wr(env, A_LEN, 1)
    L3 = await wr(env, A_CMD, cmdw(0xFF, 0, 0, 1))
    await wait_edge(env, L3 + 40)
    chk(rv(dut.cs_n_o) == 0 and rv(dut.IRQ) == 1, "precondition")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    chk(rv(dut.cs_n_o) == 1 and rv(dut.sck_o) == 0 and rv(dut.mosi_o) == 0 and rv(dut.IRQ) == 0,
        "async reset outputs")
    chk(rv(dut.PREADY) == 1, "pready")
    for a, v in [(A_STATUS, 0x28), (A_CTRL, 0), (A_CLKDIV, 4), (A_CSTIME, 0x30101), (A_INTEN, 0),
                 (A_ERR, 0), (A_INTSTAT, 0), (A_LEN, 0), (A_CMD, 0), (A_PCFG, 0x01000000),
                 (A_ID, 0x53460102)]:
        dut.PADDR.value = a
        await Timer(1, "ns")
        chk(rv(dut.PRDATA) == v, "reg during reset", hex(a), hex(rv(dut.PRDATA)))
    dut.PADDR.value = env.park
    n0 = len(tr)
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await wait_edge(env, n0 + 6)
    for x in range(n0, n0 + 6):
        r = tr[x]
        chk(r[I_CS] == 1 and r[I_SCK] == 0 and r[I_MOSI] == 0 and r[I_IRQ] == 0, "after reset", x)
    chk(await peek(env, A_STATUS) == 0x28, "status after reset")
