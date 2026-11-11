import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

CLK_NS = 10

CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, TXDATA, RXDATA = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
STATUS, POLLCFG, POLLSTAT, INTEN, INTSTAT, ERRSRC, ID = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38
ID_VAL = 0x53460102


def now():
    return int(round(get_sim_time("ns")))


def ival(h):
    try:
        return int(h.value)
    except Exception:
        return -1


class Env:
    pass


def make_env(dut):
    e = Env()
    e.dut = dut
    e.samples = {}
    e.miso = {}
    e.rng = random.Random(20240611)
    e.miso_fn = None
    e.idle_addr = STATUS
    e.last_R = None
    e.last_D = 0
    e.cs_falls = 0
    e.prev_cs = 1
    e.apb_edges = set()
    return e


async def monitor(env):
    d = env.dut
    while True:
        await RisingEdge(d.PCLK)
        await ReadOnly()
        t = now()
        cs = ival(d.cs_n_o)
        if env.prev_cs == 1 and cs == 0:
            env.cs_falls += 1
        env.prev_cs = cs
        env.samples[t] = (cs, ival(d.sck_o), ival(d.mosi_o), ival(d.IRQ), ival(d.PRDATA))


async def driver(env):
    d = env.dut
    while True:
        await FallingEdge(d.PCLK)
        t = now() + 5
        if env.miso_fn is None:
            b = env.rng.getrandbits(1)
        else:
            b = env.miso_fn(t) & 1
        d.miso_i.value = b
        env.miso[t] = b


async def setup(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = STATUS
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    env = make_env(dut)
    cocotb.start_soon(monitor(env))
    cocotb.start_soon(driver(env))
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    return env


async def apb_xfer(env, addr, data=0, write=True, at=None):
    dut = env.dut
    if at is None:
        await FallingEdge(dut.PCLK)
    else:
        while now() < at - 15:
            await FallingEdge(dut.PCLK)
        assert now() == at - 15, f"cannot schedule APB access at {at} (now {now()})"
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1 if write else 0
    dut.PADDR.value = addr
    dut.PWDATA.value = data & 0xFFFFFFFF
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    val = ival(dut.PRDATA)
    await RisingEdge(dut.PCLK)
    t = now()
    env.apb_edges.add(t)
    env.apb_edges.add(t - 10)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = env.idle_addr
    return t, val


async def wr(env, addr, data, at=None):
    t, _ = await apb_xfer(env, addr, data, True, at)
    return t


async def rd(env, addr, at=None):
    _, v = await apb_xfer(env, addr, 0, False, at)
    return v


async def peek(env, addr):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, "ns")
    v = ival(dut.PRDATA)
    dut.PADDR.value = env.idle_addr
    return v


async def raw_cycle(env, psel, pen, pwr, addr, data):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = psel
    dut.PENABLE.value = pen
    dut.PWRITE.value = pwr
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = env.idle_addr


async def wait_cs(env, val, limit=30000):
    dut = env.dut
    for _ in range(limit):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if ival(dut.cs_n_o) == val:
            t = now()
            await FallingEdge(dut.PCLK)
            return t
    assert False, f"timeout waiting for cs_n_o == {val}"


def status_word(busy, stall, txl, rxl, dc):
    return (int(busy) | int(stall) << 1 | int(txl == 8) << 2 | int(txl == 0) << 3
            | int(rxl == 8) << 4 | int(rxl == 0) << 5 | txl << 8 | rxl << 12 | (dc & 0xFFFF) << 16)


def mkp(**kw):
    p = dict(div=1, css=0, csh=0, csd=0, mode=0, late=0, opcode=0x03, amode=0, addr=0, dummy=0,
             dir=0, length=0, txsend=[], poll=0, inten=0)
    p.update(kw)
    return p


def mkpoll(**kw):
    p = mkp(poll=1, pbit=0, ppol=0, pmax=0, pint=0)
    p.update(kw)
    p["pollcfg"] = p["pbit"] | (p["ppol"] << 3) | (p["pmax"] << 8) | (p["pint"] << 16)
    return p


def cmdword(p, go=1):
    return (p["opcode"] | (p["amode"] << 8) | (p["dummy"] << 12) | (p["dir"] << 16)
            | (p["poll"] << 17) | (go << 31))


def ctrl_of(p):
    return 1 | (p["mode"] << 1) | (p["late"] << 2)


def build_cells(opcode, amode, addr, dummy, data):
    cells = [(opcode >> (7 - i)) & 1 for i in range(8)]
    na = (0, 24, 32)[amode]
    cells += [(addr >> (na - 1 - i)) & 1 for i in range(na)]
    cells += [0] * dummy
    dstart = len(cells)
    for v in data:
        cells += [(v >> (7 - i)) & 1 for i in range(8)]
    return cells, dstart


def frame_model(T, css, csh, mode, late, cells, dstart, pauses=None, abort_off=None):
    pauses = pauses or {}
    exp = []
    exp.extend([(0, mode, 0, 0)] * ((css + 1) * T))
    info = {"byte_start": [], "byte_end": [], "samples": []}
    mosi = 0
    for k, bit in enumerate(cells):
        if k >= dstart and (k - dstart) % 8 == 0:
            b = (k - dstart) // 8
            exp.extend([(0, mode, mosi, 1)] * (pauses.get(b, 0) * T))
            info["byte_start"].append(len(exp))
        c = len(exp)
        mosi = bit
        exp.extend([(0, 0, mosi, 0)] * T)
        exp.extend([(0, 1, mosi, 0)] * T)
        info["samples"].append(c + (2 * T if late else T))
        if k >= dstart and (k - dstart) % 8 == 7:
            info["byte_end"].append(len(exp))
    hold_start = len(exp)
    hold = (csh + 1) * T
    if abort_off is not None and 0 < abort_off <= hold_start:
        x = abort_off
        keep = exp[x - 1][2]
        exp = exp[:x] + [(0, mode, keep, 0)] * hold
        info["byte_end"] = [b for b in info["byte_end"] if b < x]
        info["byte_start"] = [b for b in info["byte_start"] if b < x]
        info["samples"] = [s for s in info["samples"] if s < x]
    else:
        exp.extend([(0, mode, mosi, 0)] * hold)
    info["hold_start"] = hold_start
    return exp, info


def model_for(p):
    T = p["div"] + 1
    if p["poll"]:
        data = [0]
    elif p["dir"]:
        data = list(p["txsend"])
    else:
        data = [0] * p["length"]
    cells, dstart = build_cells(p["opcode"], p["amode"], p["addr"], p["dummy"], data)
    exp, info = frame_model(T, p["css"], p["csh"], p["mode"], p["late"], cells, dstart,
                            p.get("pauses"), p.get("abort_off"))
    return exp, info, dstart, len(data)


def check_wave(env, F, exp, mode_after, name=""):
    s = env.samples
    assert s[F - 10][0] == 1, f"{name}: cs_n_o not 1 before frame start"
    for i, e in enumerate(exp):
        got = s[F + 10 * i][:3]
        if got != e[:3]:
            assert False, f"{name}: edge F+{i}: got cs,sck,mosi={got} expected {e[:3]}"
    R = F + 10 * len(exp)
    got = s[R][:3]
    assert got == (1, mode_after, 0), f"{name}: at rise edge F+{len(exp)} got {got}"
    return R


def sample_bytes(env, F, info, dstart, nb):
    out = []
    for b in range(nb):
        v = 0
        for i in range(8):
            k = dstart + 8 * b + i
            if k >= len(info["samples"]):
                return out
            v = (v << 1) | env.miso[F + 10 * info["samples"][k] - 20]
        out.append(v)
    return out


async def config(env, p, clear=True, push=None):
    await wr(env, CTRL, ctrl_of(p) | (0x300 if clear else 0))
    await wr(env, CLKDIV, p["div"])
    await wr(env, CSTIME, p["css"] | (p["csh"] << 8) | (p["csd"] << 16))
    await wr(env, ADDR, p["addr"])
    await wr(env, LEN, p["length"])
    await wr(env, INTEN, p["inten"])
    if "pollcfg" in p:
        await wr(env, POLLCFG, p["pollcfg"])
    for v in (push or []):
        await wr(env, TXDATA, v)
    await wr(env, INTSTAT, 7)
    await wr(env, ERRSRC, 0x1F)


async def go_and_check(env, p, during=None, tx0=0, rx0=0, check_status=True, check_irq=True):
    dut = env.dut
    exp, info, dstart, nb = model_for(p)
    T = p["div"] + 1
    env.idle_addr = STATUS
    L = await wr(env, CMD, cmdword(p))
    Fp = L + 10
    if env.last_R is not None:
        Fp = max(Fp, env.last_R + 10 * env.last_D)
    task = None
    if during is not None:
        task = cocotb.start_soon(during(env, L, Fp, exp, info))
    F = await wait_cs(env, 0)
    assert F == Fp, f"frame started at {F}, expected {Fp} (L={L})"
    R = await wait_cs(env, 1)
    if task is not None:
        await task
    await ClockCycles(dut.PCLK, 2)
    check_wave(env, F, exp, p.get("mode_after", p["mode"]), "frame")
    env.last_R = R
    env.last_D = (p["csd"] + 1) * T
    ab = p.get("abort_off")
    if check_status:
        starts = info["byte_start"]
        ends = info["byte_end"]
        for t in range(L + 10, R + 10, 10):
            if t in env.apb_edges:
                continue
            off = (t - F) // 10
            nst = sum(1 for b in starts if b <= off)
            nen = sum(1 for b in ends if b <= off)
            stall = exp[off][3] if 0 <= off < len(exp) else 0
            txl = tx0 - (nst if (p["dir"] and not p["poll"]) else 0)
            rxl = rx0 + (nen if (not p["dir"] and not p["poll"]) else 0)
            if ab is not None and off >= ab:
                txl = 0
                rxl = 0
            busy = 1 if t < R else 0
            want = status_word(busy, stall, txl, rxl, nen)
            got = env.samples[t][4]
            assert got == want, f"STATUS at F+{off}: got {got:#x} want {want:#x}"
    if check_irq:
        inten = p["inten"]
        if ab is not None:
            wirq = 1 if inten & 2 else 0
        else:
            wirq = 1 if inten & 1 else 0
        assert env.samples[R][3] == 0, "IRQ high at frame end edge"
        assert env.samples[R + 10][3] == wirq, f"IRQ after frame end: expected {wirq}"
    rx = sample_bytes(env, F, info, dstart, nb)
    return dict(L=L, F=F, R=R, exp=exp, info=info, rx=rx, dstart=dstart)


async def run_poll(env, p, tx0=0, rx0=0, during=None):
    dut = env.dut
    bit, pol, maxpoll, interval = p["pbit"], p["ppol"], p["pmax"], p["pint"]
    exp, info, dstart, nb = model_for(p)
    T = p["div"] + 1
    D = (p["csd"] + 1) * T
    env.idle_addr = STATUS
    L = await wr(env, CMD, cmdword(p))
    Fp = L + 10
    if env.last_R is not None:
        Fp = max(Fp, env.last_R + 10 * env.last_D)
    task = None
    if during is not None:
        task = cocotb.start_soon(during(env, L, Fp, exp, info))
    frames = []
    outcome = None
    R = None
    while True:
        F = await wait_cs(env, 0)
        assert F == Fp, f"poll frame {len(frames)} started at {F}, expected {Fp}"
        R = await wait_cs(env, 1)
        check_wave(env, F, exp, p["mode"], f"poll frame {len(frames)}")
        b = sample_bytes(env, F, info, dstart, 1)[0]
        frames.append((F, R, b))
        n = len(frames)
        if ((b >> bit) & 1) == pol:
            outcome = "done"
            break
        if maxpoll != 0 and (n & 0xFF) == maxpoll:
            outcome = "timeout"
            break
        Fp = R + 10 * max(D, interval)
    if task is not None:
        await task
    env.last_R = R
    env.last_D = D
    w = max(D, interval) + 4
    await ClockCycles(dut.PCLK, w)
    for t in range(R, R + 10 * w, 10):
        assert env.samples[t][0] == 1, "unexpected new poll frame after end"
    be = info["byte_end"][0]
    ends = [f[0] + 10 * be for f in frames]
    j = 0
    for t in range(L + 10, R + 10, 10):
        while j < len(ends) and ends[j] <= t:
            j += 1
        if t in env.apb_edges:
            continue
        want = status_word(0 if t >= R else 1, 0, tx0, rx0, j)
        got = env.samples[t][4]
        assert got == want, f"poll STATUS at {t}: got {got:#x} want {want:#x}"
    inten = p["inten"]
    if outcome == "done":
        wirq = inten & 1
    else:
        wirq = (inten >> 2) & 1
    assert env.samples[R][3] == 0
    assert env.samples[R + 10][3] == wirq
    return frames, outcome


async def check_rx(env, want):
    got = []
    for _ in want:
        got.append(await rd(env, RXDATA))
    assert got == list(want), f"RX data {[hex(x) for x in got]} expected {[hex(x) for x in want]}"
    st = await peek(env, STATUS)
    assert ((st >> 12) & 0xF) == 0 and (st & 0x20)


# ---------------------------------------------------------------------------


@cocotb.test()
async def test_reset_values(dut):
    env = await setup(dut)
    assert ival(dut.sck_o) == 0 and ival(dut.cs_n_o) == 1 and ival(dut.mosi_o) == 0
    assert ival(dut.IRQ) == 0 and ival(dut.PREADY) == 1
    regs = {CTRL: 0, CLKDIV: 4, CSTIME: 0x30101, CMD: 0, ADDR: 0, LEN: 0, TXDATA: 0, RXDATA: 0,
            STATUS: 0x28, POLLCFG: 0x01000000, POLLSTAT: 0, INTEN: 0, INTSTAT: 0, ERRSRC: 0, ID: ID_VAL}
    for a, v in regs.items():
        got = await peek(env, a)
        assert got == v, f"reset value of {a:#x}: {got:#x} != {v:#x}"
    for a in (0x3C, 0x40, 0x100, 0x800, 0xFFC):
        assert await peek(env, a) == 0
    assert await peek(env, 0x1038) == ID_VAL
    assert await peek(env, 0x3B) == ID_VAL
    assert await peek(env, 0xFFFFF004) == 4
    assert await peek(env, 0x70000009) == 0x30101
    assert await peek(env, 0x1000003C) == 0
    assert ival(dut.PREADY) == 1
    v = await rd(env, RXDATA)
    assert v == 0
    assert await peek(env, ERRSRC) == 2
    assert await peek(env, INTSTAT) == 2
    assert await peek(env, STATUS) == 0x28
    await ClockCycles(dut.PCLK, 5)
    for t, s in env.samples.items():
        if s[0] != -1 and t > 30:
            assert s[0] == 1 and s[1] == 0 and s[2] == 0 and s[3] == 0


@cocotb.test()
async def test_register_access(dut):
    env = await setup(dut)
    rng = random.Random(5)
    masks = {CTRL: 0x7, CLKDIV: 0xFF, CSTIME: 0xF0F0F, CMD: 0x3F3FF, ADDR: 0xFFFFFFFF,
             LEN: 0xFFFF, POLLCFG: 0xFFFFFF0F, INTEN: 0x7}
    for a, m in masks.items():
        for v in [0xFFFFFFFF, 0, rng.getrandbits(32), rng.getrandbits(32), 0x5A5A5A5A]:
            wv = v & 0x7FFFFFFF if a == CMD else v
            await wr(env, a, wv)
            got = await peek(env, a)
            assert got == wv & m, f"reg {a:#x}: wrote {wv:#x} read {got:#x}"
    assert await peek(env, ERRSRC) == 0
    snap = {}
    for a, m in masks.items():
        v = rng.getrandbits(32)
        if a == CMD:
            v &= 0x7FFFFFFF
        if a == CTRL:
            v &= 0xFF
        await wr(env, a, v)
        snap[a] = v & m
    for a in (STATUS, POLLSTAT, ID, RXDATA, 0x3C, 0x100, 0xFFC, 0x203C):
        await wr(env, a, 0xFFFFFFFF)
    for a, v in snap.items():
        assert await peek(env, a) == v
    assert await peek(env, STATUS) == 0x28
    assert await peek(env, POLLSTAT) == 0
    assert await peek(env, ID) == ID_VAL
    assert await peek(env, ERRSRC) == 0
    assert await peek(env, 0x3C) == 0
    await wr(env, INTSTAT, 0xFFFFFFFF)
    await wr(env, ERRSRC, 0xFFFFFFFF)
    assert await peek(env, INTSTAT) == 0
    assert await peek(env, ERRSRC) == 0
    # aliasing
    await wr(env, 0x5007, 0x5A)
    assert await peek(env, CLKDIV) == 0x5A
    assert await peek(env, 0xABCD1004) == 0x5A
    await wr(env, 0xFFFFF018, 0x77)
    assert await peek(env, STATUS) == status_word(0, 0, 1, 0, 0)
    assert await peek(env, TXDATA) == 0
    # non-access cycles do not write
    await raw_cycle(env, 1, 0, 1, CLKDIV, 0x11)
    assert await peek(env, CLKDIV) == 0x5A
    await raw_cycle(env, 0, 1, 1, CLKDIV, 0x22)
    assert await peek(env, CLKDIV) == 0x5A
    await raw_cycle(env, 1, 1, 0, CLKDIV, 0x23)
    assert await peek(env, CLKDIV) == 0x5A
    await raw_cycle(env, 1, 0, 1, TXDATA, 0x01)
    await raw_cycle(env, 0, 1, 1, TXDATA, 0x02)
    assert await peek(env, STATUS) == status_word(0, 0, 1, 0, 0)
    await raw_cycle(env, 1, 1, 1, CLKDIV, 0x33)
    assert await peek(env, CLKDIV) == 0x33
    # RXDATA side effects only on read transfers
    await raw_cycle(env, 1, 0, 0, RXDATA, 0)
    await raw_cycle(env, 0, 1, 0, RXDATA, 0)
    await raw_cycle(env, 1, 1, 1, RXDATA, 0)
    assert await peek(env, ERRSRC) == 0
    await raw_cycle(env, 1, 1, 0, RXDATA, 0)
    assert await peek(env, ERRSRC) == 2
    await raw_cycle(env, 1, 1, 0, 0x101C, 0)
    assert await peek(env, ERRSRC) == 2
    await wr(env, 0x2036, 2)
    assert await peek(env, ERRSRC) == 0


@cocotb.test()
async def test_errors_irq(dut):
    env = await setup(dut)
    env.idle_addr = INTSTAT
    dut.PADDR.value = INTSTAT  # AUDIT FIX: setup() left PADDR = STATUS, so PRDATA before the first transfer shows STATUS
    L = await wr(env, CMD, 0x80000000 | 0x20000 | 0x3012)
    await ClockCycles(dut.PCLK, 3)
    s = env.samples
    assert s[L - 20][4] == 0
    assert s[L + 10][4] == 2
    assert await peek(env, ERRSRC) == 8
    assert await peek(env, CMD) == 0x23012
    assert await peek(env, STATUS) == 0x28
    W = await wr(env, INTEN, 2)
    await ClockCycles(dut.PCLK, 2)
    assert s[W][3] == 0 and s[W + 10][3] == 1
    await wr(env, ERRSRC, 0x17)
    assert await peek(env, ERRSRC) == 8
    await wr(env, INTSTAT, 7)
    assert await peek(env, INTSTAT) == 2
    W = await wr(env, ERRSRC, 8)
    await ClockCycles(dut.PCLK, 2)
    assert s[W + 10][4] == 0
    assert s[W][3] == 1 and s[W + 10][3] == 0
    # AMODE 3 with EN=1
    await wr(env, CTRL, 1)
    L = await wr(env, CMD, 0x80000303)
    await ClockCycles(dut.PCLK, 3)
    assert s[L][3] == 0 and s[L + 10][3] == 1
    assert await peek(env, ERRSRC) == 8
    assert await peek(env, CMD) == 0x303
    assert await peek(env, STATUS) == 0x28
    await wr(env, ERRSRC, 8)
    # RXUNF
    assert await rd(env, RXDATA) == 0
    assert await peek(env, ERRSRC) == 2
    # TXOVF
    for i in range(8):
        await wr(env, TXDATA, i)
        assert await peek(env, STATUS) == status_word(0, 0, i + 1, 0, 0)
    await wr(env, TXDATA, 0x99)
    assert await peek(env, ERRSRC) == 3
    assert await peek(env, STATUS) == status_word(0, 0, 8, 0, 0)
    await wr(env, ERRSRC, 1)
    assert await peek(env, ERRSRC) == 2
    assert await peek(env, INTSTAT) == 2
    await wr(env, ERRSRC, 2)
    assert await peek(env, ERRSRC) == 0
    assert await peek(env, INTSTAT) == 0
    await wr(env, INTEN, 0xFF)
    assert await peek(env, INTEN) == 7
    # INTEN 0 masks errors
    await wr(env, INTEN, 5)
    await rd(env, RXDATA)
    await ClockCycles(dut.PCLK, 3)
    assert ival(dut.IRQ) == 0
    await wr(env, INTEN, 2)
    await ClockCycles(dut.PCLK, 2)
    assert ival(dut.IRQ) == 1


@cocotb.test()
async def test_fifo_basic(dut):
    env = await setup(dut)
    for i in range(8):
        await wr(env, TXDATA, 0x10 + i)
    await wr(env, TXDATA, 0xEE)
    assert await peek(env, ERRSRC) == 1
    assert await peek(env, STATUS) == status_word(0, 0, 8, 0, 0)
    p = mkp(div=0, css=0, csh=0, csd=0, opcode=0x02, amode=1, addr=0x10, length=8, dir=1,
            txsend=[0x10 + i for i in range(8)])
    await config(env, p, clear=False)
    await go_and_check(env, p, tx0=8)
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 8)
    assert await peek(env, INTSTAT) == 1
    await wr(env, INTSTAT, 1)
    for v in (1, 2, 3):
        await wr(env, TXDATA, v)
    await wr(env, CTRL, 0x105)
    assert await peek(env, CTRL) == 5
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 8)
    await wr(env, TXDATA, 4)
    await wr(env, TXDATA, 5)
    await wr(env, CTRL, 0x401)
    assert await peek(env, CTRL) == 1
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 8)
    assert await peek(env, ERRSRC) == 0
    assert await peek(env, INTSTAT) == 0
    # RX
    p = mkp(div=0, css=1, csh=0, csd=0, opcode=0x03, amode=1, addr=0x777, length=8)
    await config(env, p)
    r = await go_and_check(env, p)
    assert await peek(env, STATUS) == status_word(0, 0, 0, 8, 8)
    assert await peek(env, RXDATA) == r["rx"][0]
    assert await peek(env, RXDATA) == r["rx"][0]
    await wr(env, CTRL, 0x201)
    assert await peek(env, CTRL) == 1
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 8)
    assert await peek(env, RXDATA) == 0
    assert await rd(env, RXDATA) == 0
    assert await peek(env, ERRSRC) == 2
    p = mkp(div=0, css=0, csh=0, csd=0, opcode=0x03, length=5)
    await config(env, p)
    r1 = await go_and_check(env, p)
    a = await rd(env, RXDATA)
    b = await rd(env, RXDATA)
    assert [a, b] == r1["rx"][:2]
    p = mkp(div=0, css=0, csh=0, csd=0, opcode=0x13, length=3)
    await config(env, p, clear=False)
    r2 = await go_and_check(env, p, rx0=3)
    await check_rx(env, r1["rx"][2:] + r2["rx"])
    assert await peek(env, ERRSRC) == 0


@cocotb.test()
async def test_write_frames(dut):
    env = await setup(dut)
    rng = random.Random(11)
    cases = [
        mkp(div=0, css=0, csh=0, csd=0, mode=0, opcode=0x02, amode=1, addr=0x89123456, length=1, dir=1),
        mkp(div=2, css=3, csh=2, csd=2, mode=1, opcode=0x32, amode=2, addr=0xDEADBEEF, dummy=2,
            length=4, dir=1, inten=1),
        mkp(div=1, css=15, csh=15, csd=1, opcode=0xFF, dummy=15, length=8, dir=1, inten=7),
        mkp(div=3, css=1, csh=0, csd=3, mode=1, opcode=0xA5, amode=1, addr=0xFFFFFF, length=0, dir=1),
    ]
    for _ in range(5):
        cases.append(mkp(div=rng.randrange(4), css=rng.randrange(16), csh=rng.randrange(16),
                         csd=rng.randrange(16), mode=rng.randrange(2), late=rng.randrange(2),
                         opcode=rng.randrange(256), amode=rng.randrange(3), addr=rng.getrandbits(32),
                         dummy=rng.randrange(16), length=rng.randrange(9), dir=1,
                         inten=rng.choice([0, 1, 3])))
    for p in cases:
        tx = [rng.randrange(256) for _ in range(p["length"])]
        p["txsend"] = tx
        push = tx + [rng.randrange(256) for _ in range(rng.randrange(0, 9 - p["length"]))]
        await config(env, p, push=push)
        await go_and_check(env, p, tx0=len(push))
        assert await peek(env, INTSTAT) == 1
        assert await peek(env, ERRSRC) == 0
        assert await peek(env, STATUS) == status_word(0, 0, len(push) - p["length"], 0, p["length"])
        assert await peek(env, POLLSTAT) == 0


@cocotb.test()
async def test_read_frames(dut):
    env = await setup(dut)
    rng = random.Random(23)
    cases = [
        mkp(div=0, css=0, csh=0, csd=0, late=0, opcode=0x03, amode=1, addr=0x123456, length=1),
        mkp(div=0, css=0, csh=0, csd=0, late=1, opcode=0x0B, amode=1, addr=0x654321, dummy=8, length=8,
            inten=1),
        mkp(div=1, css=2, csh=3, csd=0, mode=1, late=0, opcode=0x13, amode=2, addr=0xCAFEF00D, length=5),
        mkp(div=2, css=1, csh=1, csd=2, mode=1, late=1, opcode=0x9F, length=3, inten=1),
        mkp(div=1, css=0, csh=0, csd=0, opcode=0x05, length=0),
    ]
    for _ in range(5):
        cases.append(mkp(div=rng.randrange(4), css=rng.randrange(16), csh=rng.randrange(16),
                         csd=rng.randrange(16), mode=rng.randrange(2), late=rng.randrange(2),
                         opcode=rng.randrange(256), amode=rng.randrange(3), addr=rng.getrandbits(32),
                         dummy=rng.randrange(16), length=rng.randrange(9), dir=0,
                         inten=rng.choice([0, 1, 5])))
    for p in cases:
        await config(env, p)
        r = await go_and_check(env, p)
        n = p["length"]
        assert await peek(env, INTSTAT) == 1
        assert await peek(env, STATUS) == status_word(0, 0, 0, n, n)
        await check_rx(env, r["rx"])
        assert await peek(env, ERRSRC) == 0
        assert await peek(env, POLLSTAT) == 0


@cocotb.test()
async def test_read_stall(dut):
    env = await setup(dut)
    T = 2
    p = mkp(div=1, css=1, csh=1, csd=1, opcode=0x0B, amode=1, addr=0xABCDEF, dummy=8, length=10,
            late=1, inten=1)
    await config(env, p)
    _, i0, _, _ = model_for(p)
    De8 = i0["byte_start"][8]
    P1 = De8 + 5
    k1 = (P1 - De8 + T - 1) // T
    p["pauses"] = {8: k1}
    _, i1, _, _ = model_for(p)
    De9 = i1["byte_start"][9]
    P2 = De9 + 2 * T
    k2 = (P2 - De9 + T - 1) // T
    p["pauses"] = {8: k1, 9: k2}
    got = []

    async def d(env, L, F, exp, info):
        got.append(await rd(env, RXDATA, at=F + 10 * P1))
        got.append(await rd(env, RXDATA, at=F + 10 * P2))

    r = await go_and_check(env, p, during=d, check_status=False)
    F, rx, s = r["F"], r["rx"], env.samples
    st = status_word(1, 1, 0, 8, 8)
    assert s[F + 10 * De8][4] == st
    assert s[F + 10 * (De8 + 1)][4] == st
    assert s[F + 10 * (De8 + k1 * T)][4] == status_word(1, 0, 0, 7, 8)
    assert s[F + 10 * De9][4] == status_word(1, 1, 0, 8, 9)
    assert s[F + 10 * (De9 + 1)][4] == status_word(1, 1, 0, 8, 9)
    assert got == rx[:2]
    assert await peek(env, INTSTAT) == 1
    assert await peek(env, STATUS) == status_word(0, 0, 0, 8, 10)
    await check_rx(env, rx[2:10])
    assert await peek(env, ERRSRC) == 0

    # same-edge read at the decision edge: no pause
    p = mkp(div=1, css=0, csh=0, csd=0, opcode=0x03, length=9, late=0)
    await config(env, p)
    _, i0, _, _ = model_for(p)
    De8 = i0["byte_start"][8]
    got = []

    async def d2(env, L, F, exp, info):
        got.append(await rd(env, RXDATA, at=F + 10 * De8))

    r = await go_and_check(env, p, during=d2, check_status=False)
    assert got == r["rx"][:1]
    await check_rx(env, r["rx"][1:9])

    # RXCLR during pause
    p = mkp(div=1, css=0, csh=1, csd=0, opcode=0x03, amode=1, addr=0x55AA55, length=10, late=0)
    await config(env, p)
    _, i0, _, _ = model_for(p)
    De8 = i0["byte_start"][8]
    P1 = De8 + 3
    p["pauses"] = {8: (P1 - De8 + T - 1) // T}

    async def d3(env, L, F, exp, info):
        await wr(env, CTRL, ctrl_of(p) | 0x200, at=F + 10 * P1)

    r = await go_and_check(env, p, during=d3, check_status=False)
    assert await peek(env, STATUS) == status_word(0, 0, 0, 2, 10)
    await check_rx(env, r["rx"][8:10])


@cocotb.test()
async def test_write_stall(dut):
    env = await setup(dut)
    T = 2
    p = mkp(div=1, css=1, csh=1, csd=1, opcode=0x02, amode=1, addr=0x010203, length=3, dir=1,
            txsend=[0x3C, 0xA5, 0x0F], inten=1)
    await config(env, p, push=[0x3C])
    _, i0, _, _ = model_for(p)
    De1 = i0["byte_start"][1]
    P1 = De1 + 3
    k1 = (P1 - De1) // T + 1
    p["pauses"] = {1: k1}
    _, i1, _, _ = model_for(p)
    De2 = i1["byte_start"][2]
    P2 = De2 + 2 * T
    k2 = (P2 - De2) // T + 1
    p["pauses"] = {1: k1, 2: k2}

    async def d(env, L, F, exp, info):
        await wr(env, TXDATA, 0xA5, at=F + 10 * P1)
        await wr(env, TXDATA, 0x0F, at=F + 10 * P2)

    r = await go_and_check(env, p, during=d, check_status=False)
    F, s = r["F"], env.samples
    assert s[F + 10 * De1][4] == status_word(1, 1, 0, 0, 1)
    assert s[F + 10 * (De1 + 1)][4] == status_word(1, 1, 0, 0, 1)
    assert s[F + 10 * (De1 + k1 * T)][4] == status_word(1, 0, 0, 0, 1)
    assert s[F + 10 * (De2 + 1)][4] == status_word(1, 1, 0, 0, 2)
    assert s[F + 10 * (De2 + k2 * T)][4] == status_word(1, 0, 0, 0, 2)
    assert await peek(env, INTSTAT) == 1
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 3)
    assert await peek(env, ERRSRC) == 0

    # TXCLR at the decision edge of byte 0: byte still sent, then pause
    p = mkp(div=1, css=0, csh=0, csd=0, opcode=0x12, length=2, dir=1, txsend=[0xC3, 0x5A])
    await config(env, p, push=[0xC3, 0x11, 0x22])
    _, i0, _, _ = model_for(p)
    bs0 = i0["byte_start"][0]
    De1 = i0["byte_start"][1]
    p["pauses"] = {1: 5 // T + 1}

    async def d2(env, L, F, exp, info):
        await wr(env, CTRL, ctrl_of(p) | 0x100, at=F + 10 * bs0)
        await wr(env, TXDATA, 0x5A, at=F + 10 * (De1 + 5))

    r = await go_and_check(env, p, during=d2, check_status=False)
    F, s = r["F"], env.samples
    assert s[F + 10 * (bs0 + 1)][4] == status_word(1, 0, 0, 0, 0)
    assert s[F + 10 * De1][4] == status_word(1, 1, 0, 0, 1)
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 2)
    assert await peek(env, INTSTAT) == 1


@cocotb.test()
async def test_same_edge_fifo(dut):
    env = await setup(dut)
    rng = random.Random(3)
    # TXOVF at the edge the controller takes a byte
    tx = [rng.randrange(256) for _ in range(8)]
    p = mkp(div=0, css=0, csh=0, csd=0, opcode=0x02, length=2, dir=1, txsend=tx[:2])
    await config(env, p, push=tx)
    _, i0, _, _ = model_for(p)

    async def d(env, L, F, exp, info):
        await wr(env, TXDATA, 0xEE, at=F + 10 * i0["byte_start"][0])

    await go_and_check(env, p, during=d, check_status=False)
    assert await peek(env, ERRSRC) == 1
    assert await peek(env, STATUS) == status_word(0, 0, 6, 0, 2)
    p = mkp(div=0, css=0, csh=0, csd=0, opcode=0x02, length=6, dir=1, txsend=tx[2:8])
    await config(env, p, clear=False)
    await go_and_check(env, p, tx0=6)

    # RXUNF at the edge the controller writes a byte
    p = mkp(div=1, css=0, csh=0, csd=0, opcode=0x03, length=1, late=1)
    await config(env, p)
    _, i0, _, _ = model_for(p)
    got = []

    async def d2(env, L, F, exp, info):
        got.append(await rd(env, RXDATA, at=F + 10 * i0["byte_end"][0]))

    r = await go_and_check(env, p, during=d2, check_status=False)
    assert got == [0]
    assert await peek(env, ERRSRC) == 2
    assert await peek(env, STATUS) == status_word(0, 0, 0, 1, 1)
    await check_rx(env, r["rx"])

    # RXCLR at a byte end
    p = mkp(div=1, css=0, csh=0, csd=0, opcode=0x03, length=2)
    await config(env, p)
    _, i0, _, _ = model_for(p)

    async def d3(env, L, F, exp, info):
        await wr(env, CTRL, ctrl_of(p) | 0x200, at=F + 10 * i0["byte_end"][0])

    r = await go_and_check(env, p, during=d3, check_status=False)
    assert await peek(env, STATUS) == status_word(0, 0, 0, 1, 2)
    await check_rx(env, r["rx"][1:])

    # simultaneous read and write with non-empty FIFO
    p = mkp(div=1, css=0, csh=0, csd=0, opcode=0x03, length=3)
    await config(env, p)
    _, i0, _, _ = model_for(p)
    got = []

    async def d4(env, L, F, exp, info):
        got.append(await rd(env, RXDATA, at=F + 10 * i0["byte_end"][1]))

    r = await go_and_check(env, p, during=d4, check_status=False)
    assert got == r["rx"][:1]
    assert await peek(env, STATUS) == status_word(0, 0, 0, 2, 3)
    await check_rx(env, r["rx"][1:])
    assert await peek(env, ERRSRC) == 0


@cocotb.test()
async def test_poll_basic(dut):
    env = await setup(dut)
    env.miso_fn = lambda t: 1
    p = mkpoll(div=1, css=1, csh=1, csd=1, opcode=0x05, pbit=3, ppol=1, pmax=0, pint=10, inten=1)
    await config(env, p)
    frames, outcome = await run_poll(env, p)
    assert outcome == "done" and len(frames) == 1
    assert await peek(env, INTSTAT) == 1
    assert await peek(env, POLLSTAT) == 0x1FF
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 1)
    assert await peek(env, ERRSRC) == 0

    env.miso_fn = lambda t: 0
    p = mkpoll(div=1, css=0, csh=2, csd=1, mode=1, opcode=0x70, amode=1, addr=0x123456, dummy=2,
               pbit=7, ppol=1, pmax=3, pint=25, inten=4)
    await config(env, p)
    D = 4

    async def dur(env, L, F, exp, info):
        await wr(env, POLLCFG, 0x00000108)
        R3 = F + 10 * (3 * len(exp) + 2 * max(D, 25))
        await wr(env, INTSTAT, 4, at=R3)

    frames, outcome = await run_poll(env, p, during=dur)
    assert outcome == "timeout" and len(frames) == 3
    assert await peek(env, INTSTAT) == 4
    assert await peek(env, POLLSTAT) == 0x0300
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 3)
    assert await peek(env, POLLCFG) == 0x108
    await wr(env, INTSTAT, 3)
    assert await peek(env, INTSTAT) == 4
    await wr(env, INTSTAT, 4)
    assert await peek(env, INTSTAT) == 0

    # read command does not change LAST, resets COUNT
    p = mkp(div=0, css=0, csh=0, csd=0, opcode=0x03, length=1)
    env.miso_fn = lambda t: 1
    await config(env, p)
    await go_and_check(env, p)
    assert await peek(env, POLLSTAT) == 0x00


@cocotb.test()
async def test_poll_random(dut):
    env = await setup(dut)
    rng = random.Random(77)
    pr = mkp(div=0, css=0, csh=0, csd=0, opcode=0x03, amode=1, addr=0x1000, length=8)
    await config(env, pr)
    r = await go_and_check(env, pr)
    rxb = r["rx"]
    for rnd in range(8):
        env.miso_fn = None
        p = mkpoll(div=rng.randrange(3), css=rng.randrange(4), csh=rng.randrange(4),
                   csd=rng.randrange(4), mode=rng.randrange(2), late=rng.randrange(2),
                   opcode=rng.randrange(256), amode=rng.randrange(3), addr=rng.getrandbits(32),
                   dummy=rng.randrange(5), dir=rng.randrange(2), length=rng.randrange(4),
                   pbit=rng.randrange(8), ppol=rng.randrange(2), pmax=rng.choice([0, 1, 2, 4]),
                   pint=rng.choice([0, 1, 3, 9, 40]), inten=rng.choice([1, 4, 5]))
        push = [rng.randrange(256) for _ in range(rng.randrange(4))]
        first = rnd == 0
        await config(env, p, clear=not first, push=push)
        rx0 = 8 if first else 0
        frames, outcome = await run_poll(env, p, tx0=len(push), rx0=rx0)
        n = len(frames)
        assert await peek(env, INTSTAT) == (1 if outcome == "done" else 4)
        assert await peek(env, POLLSTAT) == frames[-1][2] | ((n & 0xFF) << 8)
        assert await peek(env, STATUS) == status_word(0, 0, len(push), rx0, n)
        assert await peek(env, ERRSRC) == 0
        if first:
            await check_rx(env, rxb)


@cocotb.test()
async def test_poll_wrap(dut):
    env = await setup(dut)
    p = mkpoll(div=0, css=0, csh=0, csd=0, opcode=0x05, pbit=0, ppol=1, pmax=0, pint=0, inten=1)
    await config(env, p)
    base = env.cs_falls
    env.miso_fn = lambda t: 1 if env.cs_falls - base >= 257 else 0
    frames, outcome = await run_poll(env, p)
    assert outcome == "done" and len(frames) == 257
    assert await peek(env, POLLSTAT) == 0x1FF
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 257)
    env.miso_fn = lambda t: 0
    p = mkpoll(div=0, css=0, csh=0, csd=0, opcode=0x05, pbit=5, ppol=1, pmax=255, pint=0, inten=4)
    await config(env, p)
    frames, outcome = await run_poll(env, p)
    assert outcome == "timeout" and len(frames) == 255
    assert await peek(env, POLLSTAT) == 0xFF00
    assert await peek(env, INTSTAT) == 4
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 255)


@cocotb.test()
async def test_abort_frames(dut):
    env = await setup(dut)
    base = dict(div=1, css=2, csh=1, csd=1, opcode=0x0B, amode=1, addr=0x00C0FFEE, dummy=2,
                length=3, late=1)
    exp0, info0, dstart, nb = model_for(mkp(**base))
    hs = info0["hold_start"]
    R0 = len(exp0)
    be0 = info0["byte_end"][0]
    variants = [("setup", 2, 1), ("opcode", 19, 2), ("datamid", be0 + 5, 1), ("byteend", be0, 2),
                ("holdstart", hs, 1), ("hold", hs + 1, 2), ("rise", R0, 1)]
    for name, x, inten in variants:
        p = mkp(**base)
        p["inten"] = inten
        p["abort_off"] = x
        await config(env, p)

        async def ab(env, L, F, exp, info, x=x, p=p):
            await wr(env, CTRL, ctrl_of(p) | 0x400, at=F + 10 * x)

        r = await go_and_check(env, p, during=ab)
        dc = len(r["info"]["byte_end"])
        assert await peek(env, ERRSRC) == 0x10, name
        assert await peek(env, INTSTAT) == 2, name
        assert await peek(env, STATUS) == status_word(0, 0, 0, 0, dc), name
        assert await peek(env, CTRL) == ctrl_of(p)

    # write command aborted mid data: mosi keeps value
    tx = [0xFF, 0x81, 0x7E]
    p = mkp(div=0, css=0, csh=2, csd=0, opcode=0x02, length=3, dir=1, txsend=tx, inten=2)
    _, i0, _, _ = model_for(p)
    p["abort_off"] = i0["byte_start"][1] + 3
    await config(env, p, push=tx)

    async def ab2(env, L, F, exp, info):
        await wr(env, CTRL, ctrl_of(p) | 0x400, at=F + 10 * p["abort_off"])
        await wr(env, ERRSRC, 0x10, at=F + 10 * len(exp))

    await go_and_check(env, p, during=ab2, tx0=3)
    assert await peek(env, ERRSRC) == 0x10
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 1)
    await wr(env, ERRSRC, 0x10)
    assert await peek(env, ERRSRC) == 0

    # abort during a pause
    p = mkp(div=1, css=0, csh=1, csd=0, opcode=0x03, length=10, inten=1)
    _, i0, _, _ = model_for(p)
    De8 = i0["byte_start"][8]
    p["pauses"] = {8: 1000}
    p["abort_off"] = De8 + 5
    await config(env, p)

    async def ab3(env, L, F, exp, info):
        await wr(env, CTRL, ctrl_of(p) | 0x400, at=F + 10 * p["abort_off"])

    r = await go_and_check(env, p, during=ab3, check_status=False)
    assert env.samples[r["F"] + 10 * (De8 + 1)][4] == status_word(1, 1, 0, 8, 8)
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 8)
    assert await peek(env, ERRSRC) == 0x10
    assert await peek(env, INTSTAT) == 2


@cocotb.test()
async def test_abort_waiting(dut):
    env = await setup(dut)
    p1 = mkp(div=2, css=0, csh=0, csd=7, opcode=0x06, length=1, dir=1, txsend=[0x99], inten=2)
    for variant in (0, 1):
        await config(env, p1, push=[0x99])
        r = await go_and_check(env, p1, tx0=1)
        R1 = r["R"]
        await wr(env, TXDATA, 0x42)
        L = await wr(env, CMD, cmdword(p1))
        Fp = max(L + 10, R1 + 240)
        X = Fp if variant == 0 else Fp - 60
        await wr(env, CTRL, ctrl_of(p1) | 0x400, at=X)
        await ClockCycles(dut.PCLK, 60)
        s = env.samples
        for t in range(R1 + 10, X + 590, 10):
            assert s[t][0] == 1, "cs fell after abort of waiting command"
        assert s[X][3] == 0 and s[X + 10][3] == 1
        assert s[X + 10][4] == status_word(0, 0, 0, 0, 0)
        assert s[X - 30][4] == status_word(1, 0, 1, 0, 0)
        assert await peek(env, ERRSRC) == 0x10
        assert await peek(env, INTSTAT) == 3  # AUDIT FIX: DONE from the first (completed) command is never cleared
    p = mkp(div=0, css=1, csh=1, csd=0, opcode=0x03, length=2)
    await config(env, p)
    r = await go_and_check(env, p)
    await check_rx(env, r["rx"])


@cocotb.test()
async def test_abort_poll(dut):
    env = await setup(dut)
    env.miso_fn = lambda t: 0
    p = mkpoll(div=1, css=1, csh=1, csd=1, opcode=0x05, pbit=0, ppol=1, pmax=0, pint=0, inten=2)
    _, i0, _, _ = model_for(p)
    p["abort_off"] = i0["byte_start"][0] + 3
    await config(env, p)

    async def ab(env, L, F, exp, info):
        await wr(env, CTRL, ctrl_of(p) | 0x400, at=F + 10 * p["abort_off"])

    r = await go_and_check(env, p, during=ab)
    await ClockCycles(dut.PCLK, 40)
    for t in range(r["R"], r["R"] + 390, 10):
        assert env.samples[t][0] == 1
    assert await peek(env, ERRSRC) == 0x10
    assert await peek(env, INTSTAT) == 2
    assert await peek(env, POLLSTAT) == 0
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 0)

    p2 = mkpoll(div=0, css=0, csh=3, csd=0, opcode=0x05, pbit=2, ppol=1, pmax=1, pint=0, inten=6)
    _, i0, _, _ = model_for(p2)
    p2["abort_off"] = i0["hold_start"] + 2
    await config(env, p2)

    async def ab2(env, L, F, exp, info):
        await wr(env, CTRL, ctrl_of(p2) | 0x400, at=F + 10 * p2["abort_off"])

    r = await go_and_check(env, p2, during=ab2)
    await ClockCycles(dut.PCLK, 20)
    assert await peek(env, INTSTAT) == 2
    assert await peek(env, ERRSRC) == 0x10
    assert await peek(env, POLLSTAT) == 0x0100
    assert await peek(env, STATUS) == status_word(0, 0, 0, 0, 1)

    p3 = mkpoll(div=0, css=0, csh=0, csd=0, opcode=0x05, pbit=0, ppol=1, pmax=0, pint=60, inten=2)
    await config(env, p3)
    env.idle_addr = STATUS
    await wr(env, CMD, cmdword(p3))
    await wait_cs(env, 0)
    R = await wait_cs(env, 1)
    X = R + 200
    await wr(env, CTRL, ctrl_of(p3) | 0x400, at=X)
    await ClockCycles(dut.PCLK, 80)
    s = env.samples
    for t in range(R, X + 700, 10):
        assert s[t][0] == 1
    assert s[X][3] == 0 and s[X + 10][3] == 1
    assert s[X + 10][4] == status_word(0, 0, 0, 0, 1)
    assert s[X - 30][4] == status_word(1, 0, 0, 0, 1)
    assert await peek(env, POLLSTAT) == 0x0100
    assert await peek(env, ERRSRC) == 0x10
    assert await peek(env, INTSTAT) == 2
    env.last_R = R
    env.last_D = 1


@cocotb.test()
async def test_back_to_back_capture(dut):
    env = await setup(dut)
    p1 = mkp(div=2, css=0, csh=0, csd=7, opcode=0x03, amode=1, addr=0x111111, length=2)
    await config(env, p1)
    r1 = await go_and_check(env, p1)
    A3 = 0x00ABCDEF
    p2 = mkp(div=0, css=2, csh=1, csd=9, mode=0, mode_after=1, late=1, opcode=0x0B, amode=2,
             addr=0x111111, dummy=1, length=2)

    async def d2(env, L, F, exp, info):
        await wr(env, CSTIME, 2 | (1 << 8) | (9 << 16))
        await wr(env, CLKDIV, 0)
        await wr(env, ADDR, A3)
        await wr(env, LEN, 3)
        await wr(env, CTRL, 1 | 4)
        await wr(env, CTRL, 1 | 2 | 4, at=F)

    r2 = await go_and_check(env, p2, during=d2, rx0=2)
    p3 = mkp(div=0, css=2, csh=1, csd=9, mode=1, late=1, opcode=0x3B, amode=1, addr=A3, length=3)

    async def d3(env, L, F, exp, info):
        await wr(env, CLKDIV, 5, at=F)

    r3 = await go_and_check(env, p3, during=d3, rx0=4)
    assert await peek(env, CLKDIV) == 5
    env.miso_fn = lambda t: 0
    p4 = mkpoll(div=5, css=2, csh=1, csd=9, mode=1, late=1, opcode=0x05, pbit=0, ppol=0, pmax=0,
                pint=256)
    frames, outcome = await run_poll(env, p4, rx0=7)
    assert outcome == "done" and len(frames) == 1
    await check_rx(env, r1["rx"] + r2["rx"] + r3["rx"])
    assert await peek(env, ERRSRC) == 0


@cocotb.test()
async def test_busy_start(dut):
    env = await setup(dut)
    p = mkp(div=1, css=1, csh=1, csd=1, opcode=0x03, amode=1, addr=0x5A5A5A, length=3, inten=1)
    await config(env, p)

    async def d(env, L, F, exp, info):
        await wr(env, CMD, 0x80000000 | 0x377 | 0x20000, at=F + 10 * 12)
        await wr(env, CTRL, ctrl_of(p) & ~1)
        await wr(env, CMD, 0x80000000 | 0x166)
        await wr(env, LEN, 7)
        await wr(env, ADDR, 0xFFFFFFFF)
        await wr(env, POLLCFG, 0x12345678)

    r = await go_and_check(env, p, during=d)
    assert await peek(env, ERRSRC) == 4
    assert await peek(env, INTSTAT) == 3
    assert await peek(env, CMD) == 0x166
    assert await peek(env, CTRL) == ctrl_of(p) & ~1
    await check_rx(env, r["rx"])
    await wr(env, CMD, 0x80000103)
    await ClockCycles(dut.PCLK, 5)
    assert await peek(env, ERRSRC) == 0xC
    assert await peek(env, STATUS) & 1 == 0
    assert ival(dut.cs_n_o) == 1


@cocotb.test()
async def test_done_clear_same_edge(dut):
    env = await setup(dut)
    p = mkp(div=0, css=0, csh=0, csd=0, opcode=0x02, length=2, dir=1, txsend=[0x81, 0x7E], inten=1)
    await config(env, p, push=[0x81, 0x7E])

    async def d(env, L, F, exp, info):
        await wr(env, INTSTAT, 1, at=F + 10 * len(exp))

    await go_and_check(env, p, during=d, tx0=2)
    assert await peek(env, INTSTAT) == 1
    await wr(env, INTSTAT, 6)
    assert await peek(env, INTSTAT) == 1
    W = await wr(env, INTSTAT, 1)
    await ClockCycles(dut.PCLK, 2)
    assert env.samples[W][3] == 1 and env.samples[W + 10][3] == 0
    assert await peek(env, INTSTAT) == 0
    # IRQ follows INTEN one cycle late
    p = mkp(div=0, css=0, csh=0, csd=0, opcode=0x02, length=0, dir=1)
    await config(env, p)
    await go_and_check(env, p)
    W = await wr(env, INTEN, 1)
    await ClockCycles(dut.PCLK, 2)
    assert env.samples[W][3] == 0 and env.samples[W + 10][3] == 1
    W = await wr(env, INTEN, 6)
    await ClockCycles(dut.PCLK, 2)
    assert env.samples[W][3] == 1 and env.samples[W + 10][3] == 0


@cocotb.test()
async def test_mode_follow(dut):
    env = await setup(dut)
    W = await wr(env, CTRL, 2)
    await ClockCycles(dut.PCLK, 3)  # AUDIT FIX: sample at W+20 is recorded in ReadOnly after the 2nd edge
    s = env.samples
    assert s[W][1] == 0 and s[W + 10][1] == 1 and s[W + 20][1] == 1
    W = await wr(env, CTRL, 0x700)
    await ClockCycles(dut.PCLK, 2)
    assert s[W][1] == 1 and s[W + 10][1] == 0
    assert await peek(env, CTRL) == 0
    W = await wr(env, CTRL, 0x706)
    await ClockCycles(dut.PCLK, 2)
    assert s[W][1] == 0 and s[W + 10][1] == 1
    assert await peek(env, CTRL) == 6
    assert await peek(env, ERRSRC) == 0
    for t in range(W - 40, W + 20, 10):
        assert s[t][0] == 1 and s[t][2] == 0


@cocotb.test()
async def test_async_reset(dut):
    env = await setup(dut)
    p = mkp(div=7, css=0, csh=0, csd=15, opcode=0x05, length=1)
    await config(env, p)
    await go_and_check(env, p)
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert ival(dut.cs_n_o) == 1 and ival(dut.sck_o) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    env.last_R = None
    p2 = mkp(div=3, css=10, csh=2, csd=3, mode=1, opcode=0xFF, amode=2, addr=0xFFFFFFFF, length=4,
             dir=1, txsend=[0xFF] * 4, inten=2)
    await config(env, p2, push=[0xFF] * 4)
    await rd(env, RXDATA)
    env.idle_addr = STATUS
    L = await wr(env, CMD, cmdword(p2))
    F = await wait_cs(env, 0)
    assert F == L + 10
    await ClockCycles(dut.PCLK, 11 * 4 + 2 * 4 + 1)
    await FallingEdge(dut.PCLK)
    await Timer(2, "ns")
    assert ival(dut.cs_n_o) == 0 and ival(dut.mosi_o) == 1 and ival(dut.IRQ) == 1
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert ival(dut.cs_n_o) == 1
    assert ival(dut.sck_o) == 0
    assert ival(dut.mosi_o) == 0
    assert ival(dut.IRQ) == 0
    assert ival(dut.PRDATA) == 0x28
    await ClockCycles(dut.PCLK, 3)
    assert ival(dut.cs_n_o) == 1 and ival(dut.sck_o) == 0 and ival(dut.IRQ) == 0
    regs = {CTRL: 0, CLKDIV: 4, CSTIME: 0x30101, CMD: 0, ADDR: 0, LEN: 0, STATUS: 0x28,
            POLLCFG: 0x01000000, POLLSTAT: 0, INTEN: 0, INTSTAT: 0, ERRSRC: 0, ID: ID_VAL}
    for a, v in regs.items():
        assert await peek(env, a) == v
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    env.last_R = None
    for a, v in regs.items():
        assert await peek(env, a) == v
    await ClockCycles(dut.PCLK, 3)
    assert ival(dut.cs_n_o) == 1 and ival(dut.sck_o) == 0 and ival(dut.IRQ) == 0
    p3 = mkp(div=0, css=0, csh=0, csd=0, opcode=0x9F, length=3)
    await config(env, p3)
    r = await go_and_check(env, p3)
    await check_rx(env, r["rx"])
