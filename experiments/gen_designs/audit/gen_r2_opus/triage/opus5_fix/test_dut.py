import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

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
A_POLLCFG = 0x24
A_POLLSTAT = 0x28
A_INTEN = 0x2C
A_INTSTAT = 0x30
A_ERRSRC = 0x34
A_ID = 0x38

RESET_VALS = {
    A_CTRL: 0, A_CLKDIV: 4, A_CSTIME: 0x00030101, A_CMD: 0, A_ADDR: 0, A_LEN: 0,
    A_TX: 0, A_RX: 0, A_STATUS: 0x28, A_POLLCFG: 0x01000000, A_POLLSTAT: 0,
    A_INTEN: 0, A_INTSTAT: 0, A_ERRSRC: 0, A_ID: 0x53460102,
}

MASKS = {
    A_CTRL: 0x7, A_CLKDIV: 0xFF, A_CSTIME: 0x000F0F0F, A_CMD: 0x0003F3FF,
    A_ADDR: 0xFFFFFFFF, A_LEN: 0xFFFF, A_POLLCFG: 0xFFFFFF0F, A_INTEN: 0x7,
}


class Env:
    pass


def sint(v):
    try:
        return int(v)
    except Exception:
        return -1


def new_env(dut, seed):
    env = Env()
    env.dut = dut
    env.rng = random.Random(seed)
    env.mrng = random.Random(seed * 7 + 3)
    env.t0 = 0.0
    env.rec = {}
    env.miso = {}
    env.force = {}
    env.last_edge = -10
    env.falls = []
    env.rises = []
    env.home = A_STATUS
    env.on_fall = None
    env.prev_d = None
    env.pready_bad = False
    return env


def edge_now(env):
    return int(round((get_sim_time("ns") - env.t0) / CLK_NS))


def next_edge(env):
    return int(round((get_sim_time("ns") + CLK_NS / 2 - env.t0) / CLK_NS))


async def monitor(env):
    dut = env.dut
    prev = 1
    while True:
        await RisingEdge(dut.PCLK)
        e = edge_now(env)
        await ReadOnly()
        cs = sint(dut.cs_n_o.value)
        env.rec[e] = (sint(dut.sck_o.value), cs, sint(dut.mosi_o.value),
                      sint(dut.IRQ.value), sint(dut.PADDR.value), sint(dut.PRDATA.value))
        if sint(dut.PREADY.value) != 1:
            env.pready_bad = True
        if prev == 1 and cs == 0:
            env.falls.append(e)
            if env.on_fall is not None:
                env.on_fall(e)
        elif prev == 0 and cs == 1:
            env.rises.append(e)
        prev = cs
        env.last_edge = e


async def miso_driver(env):
    dut = env.dut
    while True:
        await FallingEdge(dut.PCLK)
        e = next_edge(env)
        if e in env.force:
            v = env.force[e]
        else:
            v = env.mrng.getrandbits(1)
        dut.miso_i.value = v
        env.miso[e] = v


async def start(dut, seed=1):
    env = new_env(dut, seed)
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = env.home
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    await FallingEdge(dut.PCLK)
    await RisingEdge(dut.PCLK)
    env.t0 = get_sim_time("ns")
    cocotb.start_soon(monitor(env))
    cocotb.start_soon(miso_driver(env))
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    return env


def drive_setup(env, addr, data, write):
    dut = env.dut
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1 if write else 0
    dut.PADDR.value = addr & 0xFFFFFFFF
    dut.PWDATA.value = data & 0xFFFFFFFF


def drive_idle(env):
    dut = env.dut
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = env.home


async def fall_into(env, e):
    """Wait for the falling edge inside the cycle that ends with edge e."""
    while True:
        await FallingEdge(env.dut.PCLK)
        n = next_edge(env)
        if n == e:
            return
        assert n < e, f"scheduling error: wanted cycle ending at {e}, now at {n}"


async def apb_write_at(env, addr, data, w):
    await fall_into(env, w - 1)
    drive_setup(env, addr, data, True)
    await FallingEdge(env.dut.PCLK)
    env.dut.PENABLE.value = 1
    await FallingEdge(env.dut.PCLK)
    drive_idle(env)
    return w


async def apb_write(env, addr, data):
    await FallingEdge(env.dut.PCLK)
    w = next_edge(env) + 1
    drive_setup(env, addr, data, True)
    await FallingEdge(env.dut.PCLK)
    env.dut.PENABLE.value = 1
    await FallingEdge(env.dut.PCLK)
    drive_idle(env)
    return w


async def apb_write_chk(env, addr, data):
    await FallingEdge(env.dut.PCLK)
    w = next_edge(env) + 1
    drive_setup(env, addr, data, True)
    await FallingEdge(env.dut.PCLK)
    env.dut.PENABLE.value = 1
    await ReadOnly()
    v = sint(env.dut.PRDATA.value)
    await FallingEdge(env.dut.PCLK)
    drive_idle(env)
    return v, w


async def apb_read_at(env, addr, w):
    await fall_into(env, w - 1)
    drive_setup(env, addr, 0, False)
    await FallingEdge(env.dut.PCLK)
    env.dut.PENABLE.value = 1
    await ReadOnly()
    v = sint(env.dut.PRDATA.value)
    await FallingEdge(env.dut.PCLK)
    drive_idle(env)
    return v


async def apb_read(env, addr):
    await FallingEdge(env.dut.PCLK)
    w = next_edge(env) + 1
    drive_setup(env, addr, 0, False)
    await FallingEdge(env.dut.PCLK)
    env.dut.PENABLE.value = 1
    await ReadOnly()
    v = sint(env.dut.PRDATA.value)
    await FallingEdge(env.dut.PCLK)
    drive_idle(env)
    return v, w


async def peek(env, addr):
    """Read PRDATA without any transfer (PSEL = 0)."""
    await FallingEdge(env.dut.PCLK)
    env.dut.PADDR.value = addr & 0xFFFFFFFF
    await ReadOnly()
    return sint(env.dut.PRDATA.value)


async def wait_past(env, e, limit=200000):
    n = 0
    while env.last_edge < e:
        await FallingEdge(env.dut.PCLK)
        n += 1
        assert n < limit, "timeout in wait_past"


def first_after(lst, x):
    res = None
    for v in reversed(lst):
        if v > x:
            res = v
        else:
            break
    return res


def last_before(lst, x):
    for v in reversed(lst):
        if v < x:
            return v
    return None


async def wait_rise(env, after, limit=30000):
    n = 0
    while True:
        r = first_after(env.rises, after)
        if r is not None:
            return r
        assert n < limit, "timeout waiting for cs_n_o to rise"
        await FallingEdge(env.dut.PCLK)
        n += 1


async def wait_frames(env, after, count, limit=30000):
    idx0 = len([r for r in env.rises if r <= after])
    n = 0
    while len(env.rises) - idx0 < count:
        assert n < limit, "timeout waiting for frames"
        await FallingEdge(env.dut.PCLK)
        n += 1
    rs = env.rises[idx0:idx0 + count]
    return [(last_before(env.falls, r), r) for r in rs]


def exp_f(env, L, prev_r):
    if prev_r is None:
        return L + 1
    return max(L + 1, prev_r + env.prev_d)


def last_rise(env):
    return env.rises[-1] if env.rises else None


async def go(env, op, amode=0, dummy=0, dirw=0, poll=0, junk=0):
    v = ((op & 0xFF) | (amode << 8) | (dummy << 12) | (dirw << 16) | (poll << 17)
         | (1 << 31) | (junk & 0x7FFC0C00))
    return await apb_write(env, A_CMD, v)


def byte_bits(bs):
    out = []
    for b in bs:
        for i in range(8):
            out.append((b >> (7 - i)) & 1)
    return out


def cmd_bits(op, amode, addr, dummy, dbits):
    bits = [(op >> (7 - i)) & 1 for i in range(8)]
    na = 24 if amode == 1 else (32 if amode == 2 else 0)
    bits += [(addr >> (na - 1 - i)) & 1 for i in range(na)]
    bits += [0] * dummy
    k0 = len(bits)
    bits += list(dbits)
    return bits, k0


def build_frame(F, T, css, csh, mode, late, bits, pauses=None, abort_x=None, mode_r=None):
    if pauses is None:
        pauses = {}
    if mode_r is None:
        mode_r = mode
    exp = {}
    for e in range(F, F + (css + 1) * T):
        exp[e] = (mode, 0, 0)
    t = F + (css + 1) * T
    mosi = 0
    starts = []
    samples = []
    decisions = {}
    for k, b in enumerate(bits):
        p = pauses.get(k, 0)
        decisions[k] = t
        for e in range(t, t + p * T):
            exp[e] = (mode, 0, mosi)
        t += p * T
        starts.append(t)
        mosi = b
        for e in range(t, t + T):
            exp[e] = (0, 0, b)
        for e in range(t + T, t + 2 * T):
            exp[e] = (1, 0, b)
        samples.append(t + (2 * T if late else T))
        t += 2 * T
    H = t
    nstart = len(bits)
    if abort_x is not None and abort_x < H:
        X = abort_x
        mosi = exp[X - 1][2]
        exp = {e: v for e, v in exp.items() if e < X}
        H = X
        nstart = len([s for s in starts if s < X])
    for e in range(H, H + (csh + 1) * T):
        exp[e] = (mode, 0, mosi)
    R = H + (csh + 1) * T
    exp[R] = (mode_r, 1, 0)
    return {"F": F, "T": T, "exp": exp, "R": R, "H": H, "starts": starts,
            "samples": samples, "decisions": decisions, "nstart": nstart}


def check_frame(env, fr, label):
    F = fr["F"]
    assert env.rec[F - 1][1] == 1, f"{label}: cs_n_o not 1 before frame start (edge {F - 1})"
    for e in sorted(fr["exp"]):
        got = env.rec[e][0:3]
        exp = fr["exp"][e]
        assert got == exp, (f"{label}: at F+{e - F} (edge {e}) sck/cs_n/mosi = {got}, "
                            f"expected {exp}")


def sampled_bytes(env, fr, k0, n):
    out = []
    for j in range(n):
        v = 0
        for i in range(8):
            s = fr["samples"][k0 + 8 * j + i]
            v = (v << 1) | env.miso[s - 2]
        out.append(v)
    return out


def mk(busy, stall, tx, rx, dc):
    return {"busy": busy, "stall": stall, "tx": tx, "rx": rx, "dc": dc}


def status_word(s):
    tx = s["tx"]
    rx = s["rx"]
    return (s["busy"] | (s["stall"] << 1) | ((tx == 8) << 2) | ((tx == 0) << 3)
            | ((rx == 8) << 4) | ((rx == 0) << 5) | (tx << 8) | (rx << 12)
            | ((s["dc"] & 0xFFFF) << 16))


def poll_word(s):
    return (s["last"] & 0xFF) | ((s["cnt"] & 0xFF) << 8)


def check_trace(env, addr, e0, e1, init, events, fmt, label):
    st = dict(init)
    ev = sorted(events, key=lambda x: x[0])
    i = 0
    n = 0
    for e in range(e0, e1 + 1):
        while i < len(ev) and ev[i][0] <= e:
            k = ev[i][1]
            if ev[i][2] == "set":
                st[k] = ev[i][3]
            else:
                st[k] = st[k] + ev[i][3]
            i += 1
        r = env.rec[e]
        if r[4] == addr:
            n += 1
            ex = fmt(st)
            assert r[5] == ex, (f"{label}: edge {e}: reg {hex(addr)} = {hex(r[5])}, "
                                f"expected {hex(ex)} ({st})")
    assert n > 0, f"{label}: no trace samples"


def rw_events(L, R, fr, k0, nbytes, kind):
    T = fr["T"]
    ev = [(L, "busy", "set", 1), (L, "dc", "set", 0), (R, "busy", "set", 0)]
    for j in range(nbytes):
        k = k0 + 8 * j
        dec = fr["decisions"][k]
        st = fr["starts"][k]
        if dec != st:
            ev.append((dec, "stall", "set", 1))
            ev.append((st, "stall", "set", 0))
        if kind == "w":
            ev.append((st, "tx", "add", -1))
        end = fr["starts"][k + 7] + 2 * T
        ev.append((end, "dc", "add", 1))
        if kind == "r":
            ev.append((end, "rx", "add", 1))
    return ev


def set_forcer(env, after, k0, T, css, late, blist):
    st = [0]

    def cb(F):
        if F <= after:
            return
        i = st[0]
        st[0] = i + 1
        if i < len(blist):
            b = blist[i]
        else:
            b = env.mrng.getrandbits(8)
        for c in range(8):
            C = F + (css + 1 + 2 * (k0 + c)) * T
            s = C + (2 * T if late else T)
            env.force[s - 2] = (b >> (7 - c)) & 1

    env.on_fall = cb


def finish(env):
    assert not env.pready_bad, "PREADY was not always 1"


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@cocotb.test()
async def test_reset_values(dut):
    env = await start(dut, 1)
    await ClockCycles(dut.PCLK, 3)
    assert sint(dut.sck_o.value) == 0
    assert sint(dut.cs_n_o.value) == 1
    assert sint(dut.mosi_o.value) == 0
    assert sint(dut.IRQ.value) == 0
    assert sint(dut.PREADY.value) == 1
    for a, v in RESET_VALS.items():
        got = await peek(env, a)
        assert got == v, f"reset value of {hex(a)}: {hex(got)} != {hex(v)}"
    for a in (0x3C, 0x40, 0x80, 0x400, 0xFFC):
        got = await peek(env, a)
        assert got == 0, f"unmapped {hex(a)} reads {hex(got)}"
    for a, v in RESET_VALS.items():
        if a == A_RX:
            continue
        got, _ = await apb_read(env, a)
        assert got == v, f"apb read of {hex(a)}: {hex(got)} != {hex(v)}"
    v, w = await apb_read(env, A_RX)
    assert v == 0
    assert await peek(env, A_ERRSRC) == 2
    assert await peek(env, A_INTSTAT) == 2
    assert await peek(env, A_STATUS) == 0x28
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    for e, r in env.rec.items():
        assert r[0] == 0 and r[1] == 1 and r[2] == 0 and r[3] == 0, f"outputs at edge {e}: {r}"
    finish(env)


@cocotb.test()
async def test_async_reset(dut):
    env = await start(dut, 2)
    await apb_write(env, A_INTEN, 2)
    await apb_read(env, A_RX)
    await apb_write(env, A_CLKDIV, 2)
    await apb_write(env, A_CSTIME, 0)
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_POLLCFG, 0x12345678)
    await apb_write(env, A_TX, 0xFF)
    await apb_write(env, A_TX, 0xFF)
    await apb_write(env, A_LEN, 2)
    await go(env, 0xFF, 0, 0, 1)
    found = False
    for _ in range(3000):
        await FallingEdge(dut.PCLK)
        r = env.rec.get(env.last_edge)
        if r is not None and r[1] == 0 and r[0] == 1 and r[2] == 1:
            found = True
            break
    assert found, "did not observe sck=1, mosi=1 in frame"
    assert env.rec[env.last_edge][3] == 1, "IRQ should be 1 before reset"
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert sint(dut.cs_n_o.value) == 1
    assert sint(dut.sck_o.value) == 0
    assert sint(dut.mosi_o.value) == 0
    assert sint(dut.IRQ.value) == 0
    assert sint(dut.PRDATA.value) == 0x28
    await ClockCycles(dut.PCLK, 3)
    assert sint(dut.cs_n_o.value) == 1
    assert sint(dut.sck_o.value) == 0
    assert sint(dut.mosi_o.value) == 0
    assert sint(dut.IRQ.value) == 0
    for a, v in RESET_VALS.items():
        got = await peek(env, a)
        assert got == v, f"during reset {hex(a)}: {hex(got)} != {hex(v)}"
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    e0 = env.last_edge
    for a, v in RESET_VALS.items():
        got = await peek(env, a)
        assert got == v, f"after reset {hex(a)}: {hex(got)} != {hex(v)}"
    await ClockCycles(dut.PCLK, 40)
    await FallingEdge(dut.PCLK)
    for e in range(e0, env.last_edge + 1):
        r = env.rec[e]
        assert r[1] == 1 and r[0] == 0 and r[2] == 0 and r[3] == 0
    finish(env)


@cocotb.test()
async def test_register_access(dut):
    env = await start(dut, 3)
    rng = env.rng
    for a, m in MASKS.items():
        vals = [0xFFFFFFFF, 0] + [rng.getrandbits(32) for _ in range(3)]
        for v in vals:
            if a == A_CMD:
                v &= 0x7FFFFFFF
            await apb_write(env, a, v)
            got, _ = await apb_read(env, a)
            assert got == v & m, f"reg {hex(a)} wrote {hex(v)} read {hex(got)}"
            got = await peek(env, a)
            assert got == v & m
    await apb_write(env, A_INTSTAT, 0xFFFFFFFF)
    await apb_write(env, A_ERRSRC, 0xFFFFFFFF)
    assert await peek(env, A_INTSTAT) == 0
    assert await peek(env, A_ERRSRC) == 0
    # read-only / unmapped writes
    snap = {}
    for a in range(0, 0x40, 4):
        snap[a] = await peek(env, a)
    for a in (A_RX, A_STATUS, A_POLLSTAT, A_ID, 0x3C, 0x40, 0x44, 0x200, 0xFFC, 0x1FFC):
        await apb_write(env, a, 0xFFFFFFFF)
        await apb_write(env, a, 0x00000000)
    for a in range(0, 0x40, 4):
        got = await peek(env, a)
        assert got == snap[a], f"reg {hex(a)} changed by RO/unmapped write"
    # aliasing reads
    for a in range(0, 0x3C, 4):
        for al in (a | 0x1000, a | 0xFFFFF000, a + 1, a + 2, a + 3, a | 0x80000002):
            got = await peek(env, al)
            assert got == snap[a], f"alias {hex(al)} reads {hex(got)} expected {hex(snap[a])}"
    # aliasing writes
    await apb_write(env, 0xABCD1004, 0x5A)
    assert await peek(env, A_CLKDIV) == 0x5A
    await apb_write(env, 0x00000013, 0x12345678)
    assert await peek(env, A_ADDR) == 0x12345678
    await apb_write(env, 0x7FFFF016, 0xFFFF1234)
    assert await peek(env, A_LEN) == 0x1234
    # PRDATA during a write access shows old value
    v, _ = await apb_write_chk(env, A_CLKDIV, 0x33)
    assert v == 0x5A
    assert await peek(env, A_CLKDIV) == 0x33
    # TX FIFO flags
    await apb_write(env, A_CTRL, 0x300)
    assert await peek(env, A_CTRL) == 0
    assert await peek(env, A_STATUS) == 0x28
    await apb_write(env, A_TX, 0x1A5)
    assert await peek(env, A_TX) == 0
    assert await peek(env, A_STATUS) == 0x120
    for i in range(7):
        await apb_write(env, A_TX, i)
    assert await peek(env, A_STATUS) == 0x824
    assert await peek(env, A_ERRSRC) == 0
    await apb_write(env, A_CTRL, 0x100)
    assert await peek(env, A_STATUS) == 0x28
    assert await peek(env, A_CTRL) == 0
    # GO with EN = 0
    e0 = env.last_edge
    await apb_write(env, A_CMD, 0x80012345)
    assert await peek(env, A_CMD) == 0x12345
    assert await peek(env, A_ERRSRC) == 8
    assert await peek(env, A_INTSTAT) == 2
    await apb_write(env, A_ERRSRC, 8)
    assert await peek(env, A_ERRSRC) == 0
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_CMD, 0x80000300 | 0x5A)
    assert await peek(env, A_CMD) == 0x35A
    assert await peek(env, A_ERRSRC) == 8
    await apb_write(env, A_ERRSRC, 8)
    await apb_write(env, A_CMD, 0x0000005A)
    await ClockCycles(dut.PCLK, 30)
    await FallingEdge(dut.PCLK)
    for e in range(e0, env.last_edge + 1):
        assert env.rec[e][1] == 1, "frame started unexpectedly"
    assert await peek(env, A_ERRSRC) == 0
    assert (await peek(env, A_STATUS)) & 1 == 0
    # partial W1C
    await apb_read(env, A_RX)
    await apb_write(env, A_CTRL, 0)
    await apb_write(env, A_CMD, 1 << 31)
    assert await peek(env, A_ERRSRC) == 0xA
    await apb_write(env, A_ERRSRC, 0)
    assert await peek(env, A_ERRSRC) == 0xA
    await apb_write(env, A_INTSTAT, 0x7)
    assert await peek(env, A_INTSTAT) == 2
    assert await peek(env, A_ERRSRC) == 0xA
    await apb_write(env, A_ERRSRC, 0x2)
    assert await peek(env, A_ERRSRC) == 0x8
    await apb_write(env, A_ERRSRC, 0xFFFFFFF7)
    assert await peek(env, A_ERRSRC) == 0x8
    await apb_write(env, A_ERRSRC, 0x8)
    assert await peek(env, A_ERRSRC) == 0
    assert await peek(env, A_INTSTAT) == 0
    finish(env)


@cocotb.test()
async def test_irq_timing(dut):
    env = await start(dut, 4)
    await apb_write(env, A_INTEN, 2)
    _, wr = await apb_read(env, A_RX)
    await wait_past(env, wr + 2)
    assert env.rec[wr][3] == 0 and env.rec[wr + 1][3] == 1
    w1 = await apb_write(env, A_INTEN, 5)
    await wait_past(env, w1 + 2)
    assert env.rec[w1][3] == 1 and env.rec[w1 + 1][3] == 0
    w2 = await apb_write(env, A_INTEN, 2)
    await wait_past(env, w2 + 2)
    assert env.rec[w2][3] == 0 and env.rec[w2 + 1][3] == 1
    w3 = await apb_write(env, A_ERRSRC, 2)
    await wait_past(env, w3 + 10)
    assert env.rec[w3][3] == 1
    for e in range(w3 + 1, w3 + 10):
        assert env.rec[e][3] == 0
    finish(env)


async def do_rw(env, label, div, css, csh, csd, mode, late, amode, dummy, ln, dirw):
    rng = env.rng
    T = div + 1
    await apb_write(env, A_CLKDIV, div | (rng.getrandbits(24) << 8))
    await apb_write(env, A_CSTIME, css | (csh << 8) | (csd << 16) | (rng.getrandbits(32) & 0xFFF0F0F0))
    await apb_write(env, A_CTRL, 1 | (mode << 1) | (late << 2))
    addr = rng.getrandbits(32)
    await apb_write(env, A_ADDR, addr)
    await apb_write(env, A_LEN, ln | (rng.getrandbits(16) << 16))
    data = []
    if dirw:
        data = [rng.getrandbits(8) for _ in range(ln)]
        for d in data:
            await apb_write(env, A_TX, d | (rng.getrandbits(24) << 8))
    op = rng.getrandbits(8)
    st0 = await peek(env, A_STATUS)
    assert st0 & 0xFFFF == status_word(mk(0, 0, len(data), 0, 0)) & 0xFFFF
    dc0 = st0 >> 16
    prev_r = last_rise(env)
    L = await go(env, op, amode, dummy, dirw, 0, rng.getrandbits(32))
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    F = last_before(env.falls, R)
    assert F == exp_f(env, L, prev_r), f"{label}: frame start {F}, expected {exp_f(env, L, prev_r)} (L={L})"
    dbits = byte_bits(data) if dirw else [0] * (8 * ln)
    bits, k0 = cmd_bits(op, amode, addr, dummy, dbits)
    fr = build_frame(F, T, css, csh, mode, late, bits)
    check_frame(env, fr, label)
    ev = rw_events(L, R, fr, k0, ln, "w" if dirw else "r")
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, len(data), 0, dc0), ev, status_word, label)
    env.prev_d = (csd + 1) * T
    for e in range(L, R + 1):
        assert env.rec[e][3] == 0, f"{label}: IRQ early at {e}"
    assert env.rec[R + 1][3] == 1, f"{label}: IRQ not set after DONE"
    assert await peek(env, A_INTSTAT) == 1
    assert await peek(env, A_CMD) == (op | (amode << 8) | (dummy << 12) | (dirw << 16))
    wc = await apb_write(env, A_INTSTAT, 1)
    await wait_past(env, wc + 1)
    assert env.rec[wc][3] == 1 and env.rec[wc + 1][3] == 0
    if not dirw:
        exp = sampled_bytes(env, fr, k0, ln)
        for j in range(ln):
            v, _ = await apb_read(env, A_RX)
            assert v == exp[j], f"{label}: RX byte {j} = {hex(v)} expected {hex(exp[j])}"
    assert await peek(env, A_ERRSRC) == 0
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 0, ln))
    return fr


@cocotb.test()
async def test_write_frames(dut):
    env = await start(dut, 5)
    await apb_write(env, A_INTEN, 1)
    cfgs = [
        (0, 0, 0, 0, 0, 0, 0, 1),
        (1, 2, 1, 1, 1, 1, 3, 2),
        (2, 15, 15, 3, 0, 2, 15, 3),
        (0, 5, 3, 2, 1, 2, 1, 8),
        (3, 1, 0, 0, 0, 1, 0, 0),
        (0, 0, 0, 15, 1, 0, 0, 4),
    ]
    for i, c in enumerate(cfgs):
        div, css, csh, csd, mode, amode, dummy, ln = c
        await do_rw(env, f"write cfg {i}", div, css, csh, csd, mode, 0, amode, dummy, ln, 1)
    finish(env)


@cocotb.test()
async def test_read_frames(dut):
    env = await start(dut, 6)
    await apb_write(env, A_INTEN, 1)
    cfgs = [
        (0, 0, 0, 0, 0, 0, 0, 0, 1),
        (0, 1, 0, 0, 0, 1, 1, 2, 4),
        (1, 0, 2, 1, 1, 0, 2, 8, 8),
        (2, 3, 1, 0, 1, 1, 0, 1, 3),
        (4, 0, 0, 0, 0, 1, 1, 0, 2),
        (0, 2, 2, 2, 0, 1, 2, 15, 8),
        (1, 0, 0, 0, 1, 1, 0, 0, 0),
    ]
    for i, c in enumerate(cfgs):
        div, css, csh, csd, mode, late, amode, dummy, ln = c
        await do_rw(env, f"read cfg {i}", div, css, csh, csd, mode, late, amode, dummy, ln, 0)
    finish(env)


@cocotb.test()
async def test_deselect_and_capture(dut):
    env = await start(dut, 7)
    await apb_write(env, A_INTEN, 2)
    await apb_write(env, A_CLKDIV, 3)
    await apb_write(env, A_CSTIME, 7 << 16)
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_LEN, 0)
    L1 = await go(env, 0x9F)
    R1 = await wait_rise(env, L1)
    await wait_past(env, R1 + 1)
    F1 = last_before(env.falls, R1)
    assert F1 == L1 + 1
    check_frame(env, build_frame(F1, 4, 0, 0, 0, 0, cmd_bits(0x9F, 0, 0, 0, [])[0]), "frame1")
    await apb_write(env, A_CLKDIV, 0)
    await apb_write(env, A_CSTIME, 0)
    L2 = await go(env, 0xA5)
    assert L2 + 1 < R1 + 32
    R2 = await wait_rise(env, L2)
    await wait_past(env, R2 + 1)
    F2 = last_before(env.falls, R2)
    assert F2 == R1 + 32, f"deselect: F2={F2} R1={R1}"
    check_frame(env, build_frame(F2, 1, 0, 0, 0, 0, cmd_bits(0xA5, 0, 0, 0, [])[0]), "frame2")
    await apb_write(env, A_CLKDIV, 1)
    await apb_write(env, A_CSTIME, 15 << 16)
    L3 = await go(env, 0x3C)
    R3 = await wait_rise(env, L3)
    await wait_past(env, R3 + 1)
    F3 = last_before(env.falls, R3)
    assert F3 == max(L3 + 1, R2 + 1)
    check_frame(env, build_frame(F3, 2, 0, 0, 0, 0, cmd_bits(0x3C, 0, 0, 0, [])[0]), "frame3")
    L4 = await go(env, 0x66)
    F4p = max(L4 + 1, R3 + 32)
    assert F4p - L4 > 6
    await apb_write_at(env, A_CSTIME, 2 | (1 << 8) | (5 << 16), F4p - 3)
    await apb_write_at(env, A_CLKDIV, 2, F4p)
    R4 = await wait_rise(env, L4)
    await wait_past(env, R4 + 1)
    F4 = last_before(env.falls, R4)
    assert F4 == F4p, f"F4={F4} expected {F4p}"
    check_frame(env, build_frame(F4, 2, 2, 1, 0, 0, cmd_bits(0x66, 0, 0, 0, [])[0]), "frame4")
    L5 = await go(env, 0x77)
    F5p = max(L5 + 1, R4 + 12)
    assert F5p - L5 >= 3
    X = await apb_write_at(env, A_CTRL, 0x401, F5p)
    await wait_past(env, X + 30)
    for e in range(L5, X + 31):
        assert env.rec[e][1] == 1, f"cs fell at {e} after abort while waiting"
    assert env.rec[X - 2][4] == A_STATUS and env.rec[X - 2][5] & 1 == 1
    assert env.rec[X + 1][4] == A_STATUS and env.rec[X + 1][5] & 1 == 0
    assert env.rec[X][3] == 0 and env.rec[X + 1][3] == 1
    assert await peek(env, A_ERRSRC) == 0x10
    assert await peek(env, A_INTSTAT) == 3  # AUDIT FIX: DONE from frames 1-4 was never cleared
    finish(env)


@cocotb.test()
async def test_mode_capture(dut):
    env = await start(dut, 8)
    W = await apb_write(env, A_CTRL, 2)
    await wait_past(env, W + 2)
    assert env.rec[W][0] == 0 and env.rec[W + 1][0] == 1
    W = await apb_write(env, A_CTRL, 0)
    await wait_past(env, W + 2)
    assert env.rec[W][0] == 1 and env.rec[W + 1][0] == 0
    await apb_write(env, A_CLKDIV, 1)
    await apb_write(env, A_CSTIME, 1 | (3 << 8))
    await apb_write(env, A_CTRL, 3)
    await apb_write(env, A_LEN, 1)
    op = 0xC3
    L = await go(env, op)
    F = L + 1
    await apb_write_at(env, A_CTRL, 1 | 4, F + 10)
    R = await wait_rise(env, L)
    await wait_past(env, R + 6)
    assert last_before(env.falls, R) == F
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 8)
    fr = build_frame(F, 2, 1, 3, 1, 0, bits, mode_r=0)
    check_frame(env, fr, "mode captured")
    for e in range(R + 1, R + 6):
        assert env.rec[e][0] == 0
    exp = sampled_bytes(env, fr, k0, 1)
    v, _ = await apb_read(env, A_RX)
    assert v == exp[0]
    op2 = 0x5E
    L2 = await go(env, op2)
    R2 = await wait_rise(env, L2)
    await wait_past(env, R2 + 2)
    F2 = last_before(env.falls, R2)
    assert F2 == max(L2 + 1, R + 2)
    bits2, k02 = cmd_bits(op2, 0, 0, 0, [0] * 8)
    fr2 = build_frame(F2, 2, 1, 3, 0, 1, bits2)
    check_frame(env, fr2, "mode0 late1")
    exp2 = sampled_bytes(env, fr2, k02, 1)
    v, _ = await apb_read(env, A_RX)
    assert v == exp2[0]
    finish(env)


@cocotb.test()
async def test_cmd_busy(dut):
    env = await start(dut, 9)
    rng = env.rng
    await apb_write(env, A_CLKDIV, 3)
    await apb_write(env, A_CSTIME, 0)
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_INTEN, 2)
    a1 = rng.getrandbits(32)
    await apb_write(env, A_ADDR, a1)
    await apb_write(env, A_LEN, 2)
    op1 = rng.getrandbits(8)
    L = await go(env, op1, 1, 0, 0)
    W1 = await apb_write(env, A_CMD, 0x12 | (2 << 8) | (1 << 16) | (1 << 31))
    await wait_past(env, W1 + 1)
    assert env.rec[W1][3] == 0 and env.rec[W1 + 1][3] == 1
    await apb_write(env, A_CMD, 0x300 | (1 << 31))
    await apb_write(env, A_LEN, 5)
    await apb_write(env, A_ADDR, rng.getrandbits(32))
    await apb_write(env, A_CTRL, 0)
    assert await peek(env, A_ERRSRC) == 4
    assert await peek(env, A_CMD) == 0x300
    R = await wait_rise(env, L)
    await wait_past(env, R + 100)
    F = last_before(env.falls, R)
    assert F == L + 1
    bits, k0 = cmd_bits(op1, 1, a1, 0, [0] * 16)
    fr = build_frame(F, 4, 0, 0, 0, 0, bits)
    check_frame(env, fr, "cmdbusy frame")
    assert first_after(env.falls, R) is None
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 2, 2))
    assert await peek(env, A_INTSTAT) == 3
    exp = sampled_bytes(env, fr, k0, 2)
    for j in range(2):
        v, _ = await apb_read(env, A_RX)
        assert v == exp[j]
    finish(env)


@cocotb.test()
async def test_write_backpressure(dut):
    env = await start(dut, 10)
    rng = env.rng
    await apb_write(env, A_INTEN, 1)
    T, css, csh, mode = 2, 1, 2, 1
    await apb_write(env, A_CLKDIV, 1)
    await apb_write(env, A_CSTIME, css | (csh << 8))
    await apb_write(env, A_CTRL, 1 | (mode << 1))
    await apb_write(env, A_LEN, 3)
    op = rng.getrandbits(8)
    data = [rng.getrandbits(8) for _ in range(3)]
    L = await go(env, op, 0, 0, 1)
    F = L + 1
    k0 = 8
    D0 = F + (css + 1 + 2 * k0) * T
    W0 = await apb_write_at(env, A_TX, data[0], D0)
    S0 = D0 + T
    D1 = S0 + 16 * T
    W1 = await apb_write_at(env, A_TX, data[1], D1 + 2 * T)
    S1 = D1 + 3 * T
    D2 = S1 + 16 * T
    W2 = await apb_write_at(env, A_TX, data[2], D2 + T + 1)
    S2 = D2 + 2 * T
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert last_before(env.falls, R) == F
    bits, _ = cmd_bits(op, 0, 0, 0, byte_bits(data))
    fr = build_frame(F, T, css, csh, mode, 0, bits, {8: 1, 16: 3, 24: 2})
    assert fr["starts"][8] == S0 and fr["starts"][16] == S1 and fr["starts"][24] == S2
    check_frame(env, fr, "write backpressure")
    ev = rw_events(L, R, fr, k0, 3, "w")
    ev += [(W0, "tx", "add", 1), (W1, "tx", "add", 1), (W2, "tx", "add", 1)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 0, 0, 0), ev, status_word, "write bp")
    assert env.rec[R][3] == 0 and env.rec[R + 1][3] == 1
    assert await peek(env, A_INTSTAT) == 1
    assert await peek(env, A_ERRSRC) == 0
    finish(env)


@cocotb.test()
async def test_read_backpressure(dut):
    env = await start(dut, 11)
    rng = env.rng
    T, css, csh = 3, 0, 1
    await apb_write(env, A_CLKDIV, 2)
    await apb_write(env, A_CSTIME, css | (csh << 8))
    await apb_write(env, A_CTRL, 1 | 4)
    await apb_write(env, A_LEN, 11)
    op = rng.getrandbits(8)
    L = await go(env, op, 0, 2, 0)
    F = L + 1
    k0 = 10
    D8 = F + (css + 1 + 2 * (k0 + 64)) * T
    W1 = D8 + 2 * T
    v1 = await apb_read_at(env, A_RX, W1)
    S8 = W1
    D9 = S8 + 16 * T
    W2 = D9 + T + 1
    v2 = await apb_read_at(env, A_RX, W2)
    S9 = D9 + 2 * T
    D10 = S9 + 16 * T
    W3 = D10
    v3 = await apb_read_at(env, A_RX, W3)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert last_before(env.falls, R) == F
    bits, _ = cmd_bits(op, 0, 0, 2, [0] * 88)
    fr = build_frame(F, T, css, csh, 0, 1, bits, {k0 + 64: 2, k0 + 72: 2})
    assert fr["starts"][k0 + 64] == S8 and fr["starts"][k0 + 72] == S9
    assert fr["starts"][k0 + 80] == D10
    check_frame(env, fr, "read backpressure")
    exp = sampled_bytes(env, fr, k0, 11)
    assert [v1, v2, v3] == exp[0:3], f"{[v1, v2, v3]} vs {exp[0:3]}"
    ev = rw_events(L, R, fr, k0, 11, "r")
    ev += [(W1, "rx", "add", -1), (W2, "rx", "add", -1), (W3, "rx", "add", -1)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 0, 0, 0), ev, status_word, "read bp")
    for j in range(3, 11):
        v, _ = await apb_read(env, A_RX)
        assert v == exp[j]
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 0, 11))
    assert await peek(env, A_ERRSRC) == 0
    finish(env)


@cocotb.test()
async def test_poll(dut):
    env = await start(dut, 12)
    rng = env.rng
    env.home = A_POLLSTAT
    await apb_write(env, A_INTEN, 1)
    await apb_write(env, A_CLKDIV, 0)
    await apb_write(env, A_CSTIME, (1 << 8) | (2 << 16))
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_TX, 0x11)
    await apb_write(env, A_TX, 0x22)
    await apb_write(env, A_LEN, 5)
    pc = 3 | (1 << 3) | 0xF0 | (20 << 16)
    await apb_write(env, A_POLLCFG, pc)
    assert await peek(env, A_POLLCFG) == pc & 0xFFFFFF0F
    blist = [rng.getrandbits(8) & 0xF7 for _ in range(3)] + [rng.getrandbits(8) | 0x08]
    set_forcer(env, env.last_edge, 8, 1, 0, 0, blist)
    L = await go(env, 0x05, 0, 0, 1, 1)
    await apb_write(env, A_POLLCFG, (1 << 8) | (1 << 16))
    frames = await wait_frames(env, L, 4)
    R3 = frames[-1][1]
    await wait_past(env, R3 + 60)
    assert first_after(env.falls, R3) is None, "extra status read after match"
    ev = [(L, "cnt", "set", 0)]
    for i, fr_ in enumerate(frames):
        F, R = fr_
        expF = L + 1 if i == 0 else frames[i - 1][1] + 20
        assert F == expF, f"poll frame {i} start {F} expected {expF}"
        bits, k0 = cmd_bits(0x05, 0, 0, 0, [0] * 8)
        fr = build_frame(F, 1, 0, 1, 0, 0, bits)
        check_frame(env, fr, f"poll frame {i}")
        assert sampled_bytes(env, fr, k0, 1)[0] == blist[i]
        end = fr["starts"][k0 + 7] + 2
        ev.append((end, "last", "set", blist[i]))
        ev.append((end, "cnt", "add", 1))
    check_trace(env, A_POLLSTAT, L + 1, R3 + 3, {"last": 0, "cnt": 0}, ev, poll_word, "poll1")
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 2, 0, 4))
    assert await peek(env, A_INTSTAT) == 1
    assert env.rec[R3][3] == 0 and env.rec[R3 + 1][3] == 1
    env.prev_d = 3
    env.on_fall = None

    # poll 2: timeout
    env.home = A_STATUS
    await apb_write(env, A_INTSTAT, 1)
    await apb_write(env, A_INTEN, 4)
    await apb_write(env, A_CLKDIV, 1)
    await apb_write(env, A_CSTIME, 1)
    await apb_write(env, A_CTRL, 1 | 2 | 4)
    addr = rng.getrandbits(32)
    await apb_write(env, A_ADDR, addr)
    await apb_write(env, A_POLLCFG, 7 | (2 << 8))
    assert await peek(env, A_INTSTAT) == 0
    blist2 = [rng.getrandbits(8) | 0x80 for _ in range(3)]
    k0 = 36
    set_forcer(env, env.last_edge, k0, 2, 1, 1, blist2)
    op2 = rng.getrandbits(8)
    prev_r = last_rise(env)
    L2 = await go(env, op2, 1, 4, 0, 1)
    frames2 = await wait_frames(env, L2, 2)
    R1 = frames2[-1][1]
    await wait_past(env, R1 + 60)
    assert first_after(env.falls, R1) is None, "status read after timeout"
    ev = [(L2, "busy", "set", 1), (L2, "dc", "set", 0), (R1, "busy", "set", 0)]
    for i, fr_ in enumerate(frames2):
        F, R = fr_
        expF = exp_f(env, L2, prev_r) if i == 0 else frames2[i - 1][1] + 2
        assert F == expF, f"poll2 frame {i} start {F} expected {expF}"
        bits, kk = cmd_bits(op2, 1, addr, 4, [0] * 8)
        fr = build_frame(F, 2, 1, 0, 1, 1, bits)
        check_frame(env, fr, f"poll2 frame {i}")
        assert sampled_bytes(env, fr, kk, 1)[0] == blist2[i]
        ev.append((fr["starts"][kk + 7] + 4, "dc", "add", 1))
    check_trace(env, A_STATUS, L2 + 1, R1 + 3, mk(0, 0, 2, 0, 4), ev, status_word, "poll2")
    assert await peek(env, A_INTSTAT) == 4
    assert env.rec[R1][3] == 0 and env.rec[R1 + 1][3] == 1
    assert await peek(env, A_POLLSTAT) == blist2[1] | (2 << 8)
    env.prev_d = 2
    env.on_fall = None

    # poll 3: match on the last allowed read
    env.home = A_POLLSTAT
    await apb_write(env, A_INTSTAT, 4)
    await apb_write(env, A_INTEN, 5)
    await apb_write(env, A_CLKDIV, 0)
    await apb_write(env, A_CSTIME, 1 << 16)
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_POLLCFG, 0 | (1 << 8) | (5 << 16))
    assert await peek(env, A_INTSTAT) == 0
    b3 = rng.getrandbits(8) & 0xFE
    set_forcer(env, env.last_edge, 8, 1, 0, 0, [b3])
    prev_r = last_rise(env)
    L3 = await go(env, 0x05, 0, 0, 0, 1)
    frames3 = await wait_frames(env, L3, 1)
    F, R = frames3[0]
    await wait_past(env, R + 40)
    assert first_after(env.falls, R) is None
    assert F == exp_f(env, L3, prev_r)
    bits, kk = cmd_bits(0x05, 0, 0, 0, [0] * 8)
    fr = build_frame(F, 1, 0, 0, 0, 0, bits)
    check_frame(env, fr, "poll3")
    end = fr["starts"][kk + 7] + 2
    ev = [(L3, "cnt", "set", 0), (end, "last", "set", b3), (end, "cnt", "add", 1)]
    check_trace(env, A_POLLSTAT, L3 + 1, R + 3, {"last": blist2[1], "cnt": 2}, ev, poll_word, "poll3")
    assert await peek(env, A_INTSTAT) == 1
    assert env.rec[R][3] == 0 and env.rec[R + 1][3] == 1
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 2, 0, 1))
    env.on_fall = None
    finish(env)


@cocotb.test()
async def test_poll_count_wrap(dut):
    env = await start(dut, 13)
    rng = env.rng
    env.home = A_POLLSTAT
    await apb_write(env, A_INTEN, 1)
    await apb_write(env, A_CLKDIV, 0)
    await apb_write(env, A_CSTIME, 0)
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_POLLCFG, 5 | (1 << 3))
    N = 258
    blist = [rng.getrandbits(8) & 0xDF for _ in range(N - 1)] + [rng.getrandbits(8) | 0x20]
    set_forcer(env, env.last_edge, 8, 1, 0, 0, blist)
    L = await go(env, 0x05, 0, 0, 0, 1)
    frames = await wait_frames(env, L, N, limit=N * 40 + 2000)
    Rl = frames[-1][1]
    await wait_past(env, Rl + 40)
    assert first_after(env.falls, Rl) is None
    ev = [(L, "cnt", "set", 0)]
    bits, k0 = cmd_bits(0x05, 0, 0, 0, [0] * 8)
    for i, fr_ in enumerate(frames):
        F, R = fr_
        expF = L + 1 if i == 0 else frames[i - 1][1] + 1
        assert F == expF, f"wrap frame {i} start {F} expected {expF}"
        fr = build_frame(F, 1, 0, 0, 0, 0, bits)
        check_frame(env, fr, f"wrap frame {i}")
        assert sampled_bytes(env, fr, k0, 1)[0] == blist[i]
        end = fr["starts"][k0 + 7] + 2
        ev.append((end, "last", "set", blist[i]))
        ev.append((end, "cnt", "add", 1))
    check_trace(env, A_POLLSTAT, L + 1, Rl + 3, {"last": 0, "cnt": 0}, ev, poll_word, "wrap")
    assert await peek(env, A_POLLSTAT) == blist[-1] | (2 << 8)
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 0, N))
    assert await peek(env, A_INTSTAT) == 1
    env.on_fall = None
    finish(env)


async def check_aborted(env, R, label):
    assert env.rec[R][3] == 0, f"{label}: IRQ early"
    assert env.rec[R + 1][3] == 1, f"{label}: IRQ not set after abort"
    assert await peek(env, A_ERRSRC) == 0x10, label
    assert await peek(env, A_INTSTAT) == 2, label
    w = await apb_write(env, A_ERRSRC, 0x10)
    await wait_past(env, w + 2)
    assert await peek(env, A_ERRSRC) == 0
    assert await peek(env, A_INTSTAT) == 0


@cocotb.test()
async def test_abort(dut):
    env = await start(dut, 14)
    rng = env.rng
    T, css, csh, csd = 2, 1, 2, 10
    await apb_write(env, A_CLKDIV, 1)
    await apb_write(env, A_CSTIME, css | (csh << 8) | (csd << 16))
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_INTEN, 7)
    env.prev_d = (csd + 1) * T

    # (a) abort at a cell start in the opcode, write command
    txb = [rng.getrandbits(8) for _ in range(4)]
    await apb_write(env, A_LEN, 2)
    for b in txb:
        await apb_write(env, A_TX, b)
    op = rng.getrandbits(8)
    dc0 = (await peek(env, A_STATUS)) >> 16
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 1)
    F = exp_f(env, L, prev_r)
    X = F + (css + 1 + 2 * 3) * T
    await apb_write_at(env, A_CTRL, 0x401, X)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert last_before(env.falls, R) == F
    bits, k0 = cmd_bits(op, 0, 0, 0, byte_bits(txb[:2]))
    fr = build_frame(F, T, css, csh, 0, 0, bits, abort_x=X)
    assert R == X + (csh + 1) * T
    check_frame(env, fr, "abort a")
    ev = [(L, "busy", "set", 1), (L, "dc", "set", 0), (X, "tx", "set", 0), (R, "busy", "set", 0)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 4, 0, dc0), ev, status_word, "abort a")
    await check_aborted(env, R, "abort a")

    # (a2) abort in setup, read command
    await apb_write(env, A_LEN, 1)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 0)
    F = exp_f(env, L, prev_r)
    X = F + 1
    await apb_write_at(env, A_CTRL, 0x401, X)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert last_before(env.falls, R) == F
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 8)
    fr = build_frame(F, T, css, csh, 0, 0, bits, abort_x=X)
    assert R == X + (csh + 1) * T
    check_frame(env, fr, "abort a2")
    ev = [(L, "busy", "set", 1), (L, "dc", "set", 0), (R, "busy", "set", 0)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 0, 0, 0), ev, status_word, "abort a2")
    await check_aborted(env, R, "abort a2")

    # (b) abort mid data cell (non-tick) of a read; clear ABORTED at the same edge it sets
    await apb_write(env, A_LEN, 2)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 0)
    F = exp_f(env, L, prev_r)
    X = F + (css + 1 + 2 * 8) * T + T + 1
    Rp = X + (csh + 1) * T
    await apb_write_at(env, A_CTRL, 0x401, X)
    await apb_write_at(env, A_ERRSRC, 0x10, Rp)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert R == Rp
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 16)
    fr = build_frame(F, T, css, csh, 0, 0, bits, abort_x=X)
    check_frame(env, fr, "abort b")
    ev = [(L, "busy", "set", 1), (L, "dc", "set", 0), (R, "busy", "set", 0)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 0, 0, 0), ev, status_word, "abort b")
    await check_aborted(env, R, "abort b")

    # (c) abort exactly at the end edge of data byte 0
    await apb_write(env, A_LEN, 2)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 0)
    F = exp_f(env, L, prev_r)
    X = F + (css + 1 + 2 * 16) * T
    await apb_write_at(env, A_CTRL, 0x401, X)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert R == X + (csh + 1) * T
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 16)
    fr = build_frame(F, T, css, csh, 0, 0, bits, abort_x=X)
    check_frame(env, fr, "abort c")
    ev = [(L, "busy", "set", 1), (L, "dc", "set", 0), (R, "busy", "set", 0)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 0, 0, 0), ev, status_word, "abort c")
    await check_aborted(env, R, "abort c")

    # (d) abort during a pause (write, TX empty)
    await apb_write(env, A_LEN, 1)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 1)
    F = exp_f(env, L, prev_r)
    D0 = F + (css + 1 + 2 * 8) * T
    X = D0 + 2 * T + 1
    await apb_write_at(env, A_CTRL, 0x401, X)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert R == X + (csh + 1) * T
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 8)
    fr = build_frame(F, T, css, csh, 0, 0, bits, {8: 1000}, abort_x=X)
    check_frame(env, fr, "abort d")
    ev = [(L, "busy", "set", 1), (L, "dc", "set", 0), (D0, "stall", "set", 1)]
    check_trace(env, A_STATUS, L + 1, X - 2, mk(0, 0, 0, 0, 0), ev, status_word, "abort d")
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 0, 0))
    await check_aborted(env, R, "abort d")

    # (e) abort in hold
    b = rng.getrandbits(8)
    await apb_write(env, A_TX, b)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 1)
    F = exp_f(env, L, prev_r)
    H = F + (css + 1 + 2 * 16) * T
    X = H + T + 1
    await apb_write_at(env, A_CTRL, 0x401, X)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert R == H + (csh + 1) * T
    bits, k0 = cmd_bits(op, 0, 0, 0, byte_bits([b]))
    fr = build_frame(F, T, css, csh, 0, 0, bits, abort_x=X)
    check_frame(env, fr, "abort e")
    ev = rw_events(L, R, fr, k0, 1, "w") + [(X, "tx", "set", 0)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 1, 0, 0), ev, status_word, "abort e")
    await check_aborted(env, R, "abort e")

    # (f) abort at the very edge cs_n_o rises (read, RX flushed)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 0)
    F = exp_f(env, L, prev_r)
    X = F + (css + 2 * 16 + csh + 2) * T
    await apb_write_at(env, A_CTRL, 0x401, X)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert R == X
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 8)
    fr = build_frame(F, T, css, csh, 0, 0, bits)
    check_frame(env, fr, "abort f")
    ev = rw_events(L, R, fr, k0, 1, "r") + [(X, "rx", "set", 0)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 0, 0, 1), ev, status_word, "abort f")
    await check_aborted(env, R, "abort f")

    # (g) abort a polling command while it waits between status reads
    await apb_write(env, A_POLLCFG, (1 << 3) | (300 << 16))
    bg = rng.getrandbits(8) & 0xFE
    set_forcer(env, env.last_edge, 8, T, css, 0, [bg, 0, 0])
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 0, 1)
    F = exp_f(env, L, prev_r)
    R0 = await wait_rise(env, L)
    X = await apb_write_at(env, A_CTRL, 0x401, R0 + 10)
    await wait_past(env, X + 350)
    assert last_before(env.falls, R0) == F
    assert first_after(env.falls, R0) is None, "poll continued after abort"
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 8)
    fr = build_frame(F, T, css, csh, 0, 0, bits)
    check_frame(env, fr, "abort g")
    assert sampled_bytes(env, fr, k0, 1)[0] == bg
    ev = [(L, "busy", "set", 1), (L, "dc", "set", 0),
          (fr["starts"][k0 + 7] + 2 * T, "dc", "add", 1), (X, "busy", "set", 0)]
    check_trace(env, A_STATUS, L + 1, X + 5, mk(0, 0, 0, 0, 1), ev, status_word, "abort g")
    assert await peek(env, A_POLLSTAT) == bg | (1 << 8)
    await check_aborted(env, X, "abort g")
    env.on_fall = None

    # (h) abort a polling command during its status data cells
    await apb_write(env, A_POLLCFG, (1 << 3))
    set_forcer(env, env.last_edge, 8, T, css, 0, [0, 0, 0])
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 0, 1)
    F = exp_f(env, L, prev_r)
    X = F + (css + 1 + 2 * 12) * T
    await apb_write_at(env, A_CTRL, 0x401, X)
    R = await wait_rise(env, L)
    await wait_past(env, R + 100)
    assert R == X + (csh + 1) * T
    assert first_after(env.falls, R) is None
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 8)
    fr = build_frame(F, T, css, csh, 0, 0, bits, abort_x=X)
    check_frame(env, fr, "abort h")
    assert await peek(env, A_POLLSTAT) == bg
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 0, 0))
    await check_aborted(env, R, "abort h")
    env.on_fall = None
    finish(env)


async def run_cmd(env, op, dirw, ln):
    await apb_write(env, A_LEN, ln)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, dirw)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    F = last_before(env.falls, R)
    assert F == exp_f(env, L, prev_r)
    return L, F, R


@cocotb.test()
async def test_fifo_corners(dut):
    env = await start(dut, 15)
    rng = env.rng
    await apb_write(env, A_CLKDIV, 0)
    await apb_write(env, A_CSTIME, 0)
    await apb_write(env, A_CTRL, 1)
    await apb_write(env, A_INTEN, 2)
    env.prev_d = 1

    # 1: abort while idle flushes both FIFOs
    await run_cmd(env, 0x03, 0, 2)
    for _ in range(3):
        await apb_write(env, A_TX, rng.getrandbits(8))
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 3, 2, 2))
    await apb_write(env, A_CTRL, 0x401)
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 0, 2))
    assert await peek(env, A_ERRSRC) == 0
    assert await peek(env, A_CTRL) == 1

    # 2: selective clears
    await run_cmd(env, 0x03, 0, 3)
    await apb_write(env, A_TX, 1)
    await apb_write(env, A_TX, 2)
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 2, 3, 3))
    await apb_write(env, A_CTRL, 0x201)
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 2, 0, 3))
    assert await peek(env, A_RX) == 0
    await apb_write(env, A_CTRL, 0x101)
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 0, 3))
    await apb_write(env, A_INTSTAT, 1)

    # 3: TX overflow
    data = [rng.getrandbits(8) for _ in range(9)]
    for d in data[:8]:
        await apb_write(env, A_TX, d)
    W9 = await apb_write(env, A_TX, data[8])
    await wait_past(env, W9 + 2)
    assert env.rec[W9][3] == 0 and env.rec[W9 + 1][3] == 1
    assert await peek(env, A_ERRSRC) == 1
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 8, 0, 3))
    await apb_write(env, A_ERRSRC, 1)
    op = rng.getrandbits(8)
    L, F, R = await run_cmd(env, op, 1, 8)
    bits, k0 = cmd_bits(op, 0, 0, 0, byte_bits(data[:8]))
    check_frame(env, build_frame(F, 1, 0, 0, 0, 0, bits), "tx overflow frame")
    assert await peek(env, A_ERRSRC) == 0
    await apb_write(env, A_INTSTAT, 1)

    # 4: TXDATA write while full at the decision edge
    data = [rng.getrandbits(8) for _ in range(8)]
    for d in data:
        await apb_write(env, A_TX, d)
    await apb_write(env, A_LEN, 1)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 1)
    F = exp_f(env, L, prev_r)
    D0 = F + 17
    await apb_write_at(env, A_TX, 0xEE, D0)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert last_before(env.falls, R) == F
    bits, k0 = cmd_bits(op, 0, 0, 0, byte_bits(data[:1]))
    fr = build_frame(F, 1, 0, 0, 0, 0, bits)
    check_frame(env, fr, "full write at decision")
    ev = rw_events(L, R, fr, k0, 1, "w")
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 8, 0, 8), ev, status_word, "case4")
    assert env.rec[D0][3] == 0 and env.rec[D0 + 1][3] == 1
    assert await peek(env, A_ERRSRC) == 1
    await apb_write(env, A_CTRL, 0x101)
    await apb_write(env, A_ERRSRC, 1)
    await apb_write(env, A_INTSTAT, 1)

    # 5: TXCLR at the decision edge still sends the taken byte
    data = [rng.getrandbits(8) for _ in range(4)]
    for d in data[:3]:
        await apb_write(env, A_TX, d)
    await apb_write(env, A_LEN, 2)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 1)
    F = exp_f(env, L, prev_r)
    D0 = F + 17
    await apb_write_at(env, A_CTRL, 0x101, D0)
    D1 = D0 + 16
    W = await apb_write_at(env, A_TX, data[3], D1 + 3)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert last_before(env.falls, R) == F
    bits, k0 = cmd_bits(op, 0, 0, 0, byte_bits([data[0], data[3]]))
    fr = build_frame(F, 1, 0, 0, 0, 0, bits, {16: 4})
    assert fr["starts"][16] == W + 1
    check_frame(env, fr, "txclr at decision")
    ev = rw_events(L, R, fr, k0, 2, "w") + [(D0, "tx", "set", 0), (W, "tx", "add", 1)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 3, 0, 1), ev, status_word, "case5")
    assert await peek(env, A_ERRSRC) == 0
    await apb_write(env, A_INTSTAT, 1)

    # 6: RXDATA reads at the byte-end edges
    await apb_write(env, A_LEN, 2)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 0)
    F = exp_f(env, L, prev_r)
    end0 = F + 33
    end1 = F + 49
    va = await apb_read_at(env, A_RX, end0)
    vb = await apb_read_at(env, A_RX, end1)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert last_before(env.falls, R) == F
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 16)
    fr = build_frame(F, 1, 0, 0, 0, 0, bits)
    check_frame(env, fr, "rx read at byte end")
    exp = sampled_bytes(env, fr, k0, 2)
    assert va == 0
    assert vb == exp[0]
    assert env.rec[end0][3] == 0 and env.rec[end0 + 1][3] == 1
    ev = rw_events(L, R, fr, k0, 2, "r") + [(end1, "rx", "add", -1)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 0, 0, 2), ev, status_word, "case6")
    vc, _ = await apb_read(env, A_RX)
    assert vc == exp[1]
    assert await peek(env, A_ERRSRC) == 2
    await apb_write(env, A_ERRSRC, 2)
    await apb_write(env, A_INTSTAT, 1)

    # 7: RXCLR at the decision edge of byte 8 (RX would be full)
    await apb_write(env, A_LEN, 9)
    op = rng.getrandbits(8)
    prev_r = last_rise(env)
    L = await go(env, op, 0, 0, 0)
    F = exp_f(env, L, prev_r)
    D8 = F + 1 + 2 * 72
    await apb_write_at(env, A_CTRL, 0x201, D8)
    R = await wait_rise(env, L)
    await wait_past(env, R + 3)
    assert last_before(env.falls, R) == F
    bits, k0 = cmd_bits(op, 0, 0, 0, [0] * 72)
    fr = build_frame(F, 1, 0, 0, 0, 0, bits)
    assert fr["starts"][k0 + 64] == D8
    check_frame(env, fr, "rxclr at decision")
    exp = sampled_bytes(env, fr, k0, 9)
    ev = rw_events(L, R, fr, k0, 9, "r") + [(D8, "rx", "set", 0)]
    check_trace(env, A_STATUS, L + 1, R + 3, mk(0, 0, 0, 0, 2), ev, status_word, "case7")
    v, _ = await apb_read(env, A_RX)
    assert v == exp[8]
    assert await peek(env, A_STATUS) == status_word(mk(0, 0, 0, 0, 9))
    assert await peek(env, A_ERRSRC) == 0
    finish(env)
