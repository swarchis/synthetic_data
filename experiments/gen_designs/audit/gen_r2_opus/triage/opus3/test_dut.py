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
TXD = 0x18
RXD = 0x1C
STATUS = 0x20
POLLCFG = 0x24
POLLSTAT = 0x28
INTEN = 0x2C
INTSTAT = 0x30
ERRSRC = 0x34
IDR = 0x38
ID_VAL = 0x53460102


def to_int(v):
    try:
        return int(v)
    except Exception:
        return -1


def cmd_word(opcode, amode, dummy, dirw, poll, go=1):
    return ((opcode & 0xFF) | ((amode & 3) << 8) | ((dummy & 0xF) << 12)
            | ((dirw & 1) << 16) | ((poll & 1) << 17) | ((go & 1) << 31))


def pre_bits(opcode, amode, addr, dummy):
    bits = [(opcode >> (7 - i)) & 1 for i in range(8)]
    na = 24 if amode == 1 else (32 if amode == 2 else 0)
    bits += [(addr >> (na - 1 - i)) & 1 for i in range(na)]
    bits += [0] * dummy
    return bits


def plan(F, T, css, csh, csd, idle, late, pre, nbytes, data=None, gates=None, X=None):
    t = F + (css + 1) * T
    cells = []
    for b in pre:
        cells.append((t, b))
        t += 2 * T
    starts, ends, stalls, bcells = [], [], [], []
    for j in range(nbytes):
        g = 0
        if gates is not None and j < len(gates):
            g = gates[j]
        if g is None:
            return {"partial": True, "t": t, "starts": starts, "ends": ends, "F": F, "T": T}
        if g > t:
            k = -(-(g - F) // T)
            nt = F + k * T
            stalls.append((t, nt))
            t = nt
        starts.append(t)
        byte = data[j] if data is not None else 0
        bc = []
        for i in range(8):
            cells.append((t, (byte >> (7 - i)) & 1))
            bc.append(t)
            t += 2 * T
        bcells.append(bc)
        ends.append(t)
    hold = t
    p = {"partial": False, "F": F, "T": T, "cells": cells, "starts": starts, "ends": ends,
         "stalls": stalls, "bcells": bcells, "hold": hold, "R": hold + (csh + 1) * T,
         "idle": idle, "late": late, "D": (csd + 1) * T, "X": None}
    if X is not None and X < hold:
        p["X"] = X
        p["cells"] = [c for c in cells if c[0] < X]
        p["starts"] = [s for s in starts if s < X]
        p["ends"] = [x for x in ends if x < X]
        p["stalls"] = [(a, min(b, X)) for (a, b) in stalls if a < X]
        p["R"] = X + (csh + 1) * T
    return p


def frame_wave(p, mode_before):
    out = {}
    cells = p["cells"]
    T = p["T"]
    F = p["F"]
    R = p["R"]
    X = p["X"]
    idle = p["idle"]
    ci = -1
    n = len(cells)
    for e in range(F, R):
        while ci + 1 < n and cells[ci + 1][0] <= e:
            ci += 1
        mosi = cells[ci][1] if ci >= 0 else 0
        sck = idle
        if ci >= 0 and (X is None or e < X):
            C = cells[ci][0]
            if e < C + T:
                sck = 0
            elif e < C + 2 * T:
                sck = 1
        out[e] = (0, sck, mosi)
    out[R] = (1, mode_before(R), 0)
    return out


def check_wave(env, e0, e1, frames, tag):
    exp = {}
    for p in frames:
        exp.update(frame_wave(p, env.mode_before))
    bad = []
    for e in range(e0, e1 + 1):
        if e in exp:
            want = exp[e]
        else:
            want = (1, env.mode_before(e), 0)
        got = (env.cs.get(e), env.sck.get(e), env.mosi.get(e))
        if got != want:
            bad.append((e, got, want))
        if env.rdy.get(e) != 1:
            bad.append((e, "PREADY", env.rdy.get(e)))
    assert not bad, f"{tag}: {len(bad)} waveform mismatches (edge, got(cs,sck,mosi), exp): {bad[:6]}"


def ev_key(ev):
    return (ev[0], 1 if ev[1] is None else 0)


def level_at(l0, evs, e):
    lv = l0
    for x, d in evs:
        if x > e:
            break
        lv = 0 if d is None else lv + d
    return lv


def mk_status(L, Rend, plist, tx0, txev, rx0, rxev, smask=None):
    stalls = [s for p in plist for s in p["stalls"]]
    ends = sorted(x for p in plist for x in p["ends"])
    txe = sorted(txev, key=ev_key)
    rxe = sorted(rxev, key=ev_key)

    def f(e):
        busy = 1 if L <= e < Rend else 0
        stall = 0
        for a, b in stalls:
            if a <= e < b:
                stall = 1
        tx = level_at(tx0, txe, e)
        rx = level_at(rx0, rxe, e)
        dc = 0
        for x in ends:
            if x <= e:
                dc += 1
            else:
                break
        v = (busy | (stall << 1) | (int(tx == 8) << 2) | (int(tx == 0) << 3)
             | (int(rx == 8) << 4) | (int(rx == 0) << 5) | (tx << 8) | (rx << 12)
             | ((dc & 0xFFFF) << 16))
        m = 0xFFFFFFFF
        if smask is not None and smask[0] <= e < smask[1]:
            m = 0xFFFFFFFD
        return v, m
    return f


def mk_pollstat(last0, ends, sbytes):
    pairs = list(zip(ends, sbytes))

    def f(e):
        last = last0
        c = 0
        for x, b in pairs:
            if x <= e:
                last = b
                c += 1
            else:
                break
        return last | ((c & 0xFF) << 8), 0xFFFFFFFF
    return f


def check_trace(env, e0, e1, addr, fn, tag):
    bad = []
    n = 0
    for e in range(e0, e1 + 1):
        pa = env.pad.get(e, -1)
        if pa < 0 or (pa & 0xFFC) != addr:
            continue
        n += 1
        v, m = fn(e)
        got = env.prd.get(e, -1)
        if got < 0 or (got & m) != (v & m):
            bad.append((e, hex(got), hex(v)))
    assert not bad, f"{tag}: register {hex(addr)} trace mismatches {len(bad)}: {bad[:6]}"
    return n


def exp_bytes(env, p):
    out = []
    T = p["T"]
    for bc in p["bcells"]:
        v = 0
        for C in bc:
            S = C + (2 * T if p["late"] else T)
            v = (v << 1) | env.miso[S - 2]
        out.append(v)
    return out


class Env:
    def __init__(self, dut, seed):
        self.dut = dut
        self.rng = random.Random(seed)
        self.mrng = random.Random(seed * 7 + 3)
        self.edge = 0
        self.cs = {}
        self.sck = {}
        self.mosi = {}
        self.irq = {}
        self.prd = {}
        self.pad = {}
        self.rdy = {}
        self.miso = {}
        self.forced = {}
        self.mode_hist = [(-1, 0)]
        self.last_R = None
        self.last_D = 0
        self.last_stat = 0
        self.cfg = {"div": 4, "css": 1, "csh": 1, "csd": 3, "mode": 0, "late": 0, "en": 0}

    def reset_model(self, e):
        self.cfg = {"div": 4, "css": 1, "csh": 1, "csd": 3, "mode": 0, "late": 0, "en": 0}
        self.mode_hist.append((e, 0))
        self.last_R = None
        self.last_D = 0
        self.last_stat = 0

    async def monitor(self):
        d = self.dut
        while True:
            await RisingEdge(d.PCLK)
            self.edge += 1
            e = self.edge
            await ReadOnly()
            self.cs[e] = to_int(d.cs_n_o.value)
            self.sck[e] = to_int(d.sck_o.value)
            self.mosi[e] = to_int(d.mosi_o.value)
            self.irq[e] = to_int(d.IRQ.value)
            self.rdy[e] = to_int(d.PREADY.value)
            self.prd[e] = to_int(d.PRDATA.value)
            self.pad[e] = to_int(d.PADDR.value)
            await FallingEdge(d.PCLK)
            n = e + 1
            b = self.forced.pop(n, None)
            if b is None:
                b = self.mrng.getrandbits(1)
            self.miso[n] = b
            d.miso_i.value = b

    def mode_before(self, e):
        v = 0
        for (x, m) in self.mode_hist:
            if x < e:
                v = m
            else:
                break
        return v

    def next_F(self, L):
        if self.last_R is None:
            return L + 1
        return max(L + 1, self.last_R + self.last_D)

    def mkplan(self, F, pre, nbytes, data=None, gates=None, X=None):
        c = self.cfg
        return plan(F, c["div"] + 1, c["css"], c["csh"], c["csd"], c["mode"], c["late"],
                    pre, nbytes, data, gates, X)

    async def wait_until(self, n):
        while self.edge < n:
            await FallingEdge(self.dut.PCLK)

    def park(self, addr):
        self.dut.PADDR.value = addr

    def track(self, addr, data, e):
        a = addr & 0xFFC
        if a == CTRL:
            self.cfg["en"] = data & 1
            self.cfg["mode"] = (data >> 1) & 1
            self.cfg["late"] = (data >> 2) & 1
            self.mode_hist.append((e, (data >> 1) & 1))
        elif a == CLKDIV:
            self.cfg["div"] = data & 0xFF
        elif a == CSTIME:
            self.cfg["css"] = data & 0xF
            self.cfg["csh"] = (data >> 8) & 0xF
            self.cfg["csd"] = (data >> 16) & 0xF

    async def write(self, addr, data, at=None):
        d = self.dut
        if at is not None:
            assert self.edge <= at - 2, f"cannot schedule write at {at}, now {self.edge}"
            await self.wait_until(at - 2)
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        d.PADDR.value = addr & 0xFFFFFFFF
        d.PWDATA.value = data & 0xFFFFFFFF
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        e = self.edge + 1
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        self.track(addr, data, e)
        if at is not None:
            assert e == at
        return e

    async def read(self, addr, at=None):
        d = self.dut
        if at is not None:
            assert self.edge <= at - 2, f"cannot schedule read at {at}, now {self.edge}"
            await self.wait_until(at - 2)
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr & 0xFFFFFFFF
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        e = self.edge + 1
        await ReadOnly()
        v = to_int(d.PRDATA.value)
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        self.rd_edge = e
        if at is not None:
            assert e == at
        return v

    async def peek(self, addr):
        d = self.dut
        d.PADDR.value = addr & 0xFFFFFFFF
        await ReadOnly()
        v = to_int(d.PRDATA.value)
        await FallingEdge(d.PCLK)
        return v


async def setup(dut, seed=12345):
    env = Env(dut, seed)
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
    dut.PRESETn.value = 1
    cocotb.start_soon(env.monitor())
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    return env


async def configure(env, div, css, csh, csd, mode, late, en=1):
    await env.write(CLKDIV, div)
    await env.write(CSTIME, css | (csh << 8) | (csd << 16))
    await env.write(CTRL, en | (mode << 1) | (late << 2))


async def finish(env, L, p, tx0, txev, rx0, rxev, tag, smask=None):
    R = p["R"]
    await env.wait_until(R + 2)
    check_wave(env, L, R + 2, [p], tag)
    check_trace(env, L + 1, R + 2, STATUS, mk_status(L, R, [p], tx0, txev, rx0, rxev, smask), tag)
    env.last_R = R
    env.last_D = p["D"]


async def run_rw(env, opcode, amode, addr, dummy, dirw, length, data=None, push=True,
                 drain=True, check_from=None, tag="rw"):
    await env.write(ADDR, addr)
    await env.write(LEN, length)
    if dirw and push:
        for b in data:
            await env.write(TXD, b)
    st = await env.peek(STATUS)
    tx0 = (st >> 8) & 0xF
    rx0 = (st >> 12) & 0xF
    L = await env.write(CMD, cmd_word(opcode, amode, dummy, dirw, 0))
    env.park(STATUS)
    F = env.next_F(L)
    pre = pre_bits(opcode, amode, addr, dummy)
    p = env.mkplan(F, pre, length, data if dirw else None)
    R = p["R"]
    await env.wait_until(R + 2)
    check_wave(env, L if check_from is None else check_from, R + 2, [p], tag)
    txev = [(s, -1) for s in p["starts"]] if dirw else []
    rxev = [] if dirw else [(x, 1) for x in p["ends"]]
    check_trace(env, L + 1, R + 2, STATUS, mk_status(L, R, [p], tx0, txev, rx0, rxev), tag)
    env.last_R = R
    env.last_D = p["D"]
    exp = None
    if not dirw:
        exp = exp_bytes(env, p)
        if drain:
            for i, b in enumerate(exp):
                pv = await env.peek(RXD)
                v = await env.read(RXD)
                assert pv == b and v == b, f"{tag}: rx byte {i}: peek {hex(pv)} read {hex(v)} exp {hex(b)}"
    return L, p, exp


async def run_poll(env, opcode, amode, addr, dummy, bit, pol, maxpoll, interval, matches,
                   park=STATUS, hook=None, abort_frame=None, tag="poll"):
    await env.write(POLLCFG, bit | (pol << 3) | (maxpoll << 8) | (interval << 16))
    await env.write(ADDR, addr)
    L = await env.write(CMD, cmd_word(opcode, amode, dummy, 0, 1))
    env.park(park)
    F = env.next_F(L)
    pre = pre_bits(opcode, amode, addr, dummy)
    frames, sbytes = [], []
    last0 = env.last_stat
    k = 0
    result = None
    endE = None
    while True:
        p = env.mkplan(F, pre, 1)
        if abort_frame is not None and len(frames) == abort_frame:
            X = p["bcells"][0][3] + 1
            p = env.mkplan(F, pre, 1, X=X)
            frames.append(p)
            c = env.cfg
            await env.write(CTRL, 1 | (c["mode"] << 1) | (c["late"] << 2) | 0x400, at=X)
            env.park(park)
            result = "abortf"
            endE = p["R"]
            await env.wait_until(p["R"] + 1)
            break
        m = matches[k] if k < len(matches) else matches[-1]
        b = env.rng.randint(0, 255)
        want = pol if m else 1 - pol
        b = (b & (0xFF ^ (1 << bit))) | (want << bit)
        T = p["T"]
        for i, C in enumerate(p["bcells"][0]):
            S = C + (2 * T if p["late"] else T)
            assert S - 2 >= env.edge + 2, "internal: miso schedule too late"
            env.forced[S - 2] = (b >> (7 - i)) & 1
        frames.append(p)
        await env.wait_until(p["R"] + 1)
        sbytes.append(b)
        k += 1
        if m:
            result = "done"
            endE = p["R"]
            break
        if maxpoll and (k & 0xFF) == maxpoll:
            result = "timeout"
            endE = p["R"]
            break
        nF = p["R"] + max(p["D"], interval)
        if hook is not None:
            xa = await hook(env, k, p, nF)
            env.park(park)
            if xa is not None:
                result = "abortw"
                endE = xa
                break
        F = nF
    tail = endE + (60 if result == "abortw" else 2)
    await env.wait_until(tail)
    check_wave(env, L, tail, frames, tag)
    ends = [x for p in frames for x in p["ends"]]
    if park == STATUS:
        check_trace(env, L + 1, tail, STATUS, mk_status(L, endE, frames, 0, [], 0, []), tag)
    else:
        check_trace(env, L + 1, tail, POLLSTAT, mk_pollstat(last0, ends, sbytes), tag)
    st = await env.peek(STATUS)
    assert st == (0x28 | ((len(ends) & 0xFFFF) << 16)), f"{tag}: STATUS {hex(st)}"
    ps = await env.peek(POLLSTAT)
    lastv = sbytes[-1] if sbytes else last0
    assert ps == (lastv | ((len(ends) & 0xFF) << 8)), f"{tag}: POLLSTAT {hex(ps)}"
    ist = await env.peek(INTSTAT)
    es = await env.peek(ERRSRC)
    if result == "done":
        assert ist == 1 and es == 0, f"{tag}: INTSTAT {ist} ERRSRC {es}"
    elif result == "timeout":
        assert ist == 4 and es == 0, f"{tag}: INTSTAT {ist} ERRSRC {es}"
    else:
        assert ist == 2 and es == 0x10, f"{tag}: INTSTAT {ist} ERRSRC {es}"
    env.last_R = frames[-1]["R"]
    env.last_D = frames[-1]["D"]
    env.last_stat = lastv
    return result, frames, sbytes, endE


async def hook_div(env, k, p, nF):
    if k == 1:
        await env.write(CLKDIV, 2)
        await env.write(POLLCFG, 0x00010107)
        assert env.edge < nF - 2
    return None


async def hook_abort(env, k, p, nF):
    if k == 2:
        X = p["R"] + 10
        assert X < nF
        c = env.cfg
        X = await env.write(CTRL, 1 | (c["mode"] << 1) | (c["late"] << 2) | 0x400, at=X)
        return X
    return None


# ---------------------------------------------------------------------------


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_reset_and_registers(dut):
    env = await setup(dut, 11)
    e = env.edge
    assert (env.cs[e], env.sck[e], env.mosi[e], env.irq[e], env.rdy[e]) == (1, 0, 0, 0, 1)
    resets = [(CTRL, 0), (CLKDIV, 4), (CSTIME, 0x00030101), (CMD, 0), (ADDR, 0), (LEN, 0),
              (TXD, 0), (RXD, 0), (STATUS, 0x28), (POLLCFG, 0x01000000), (POLLSTAT, 0),
              (INTEN, 0), (INTSTAT, 0), (ERRSRC, 0), (IDR, ID_VAL)]
    for a, v in resets:
        got = await env.peek(a)
        assert got == v, f"reset {hex(a)}: {hex(got)} != {hex(v)}"
    for a in [0x3C, 0x40, 0x44, 0x7C, 0x80, 0x100, 0x200, 0x400, 0x800, 0xFFC]:
        got = await env.peek(a)
        assert got == 0, f"unmapped {hex(a)} reads {hex(got)}"
    for a in [0x1038, 0x3039, 0xFFFFF03B, 0x8000003A]:
        got = await env.peek(a)
        assert got == ID_VAL, f"alias {hex(a)} reads {hex(got)}"

    rw = [(CLKDIV, 0xFF), (CSTIME, 0x000F0F0F), (ADDR, 0xFFFFFFFF), (LEN, 0xFFFF),
          (POLLCFG, 0xFFFFFF0F), (INTEN, 0x7), (CMD, 0x0003F3FF)]
    for a, m in rw:
        vals = [0xFFFFFFFF, 0, env.rng.getrandbits(32), env.rng.getrandbits(32), 0x55555555, 0xAAAAAAAA]
        for v in vals:
            if a == CMD:
                v &= 0x7FFFFFFF
            await env.write(a, v)
            got = await env.peek(a)
            assert got == (v & m), f"reg {hex(a)} wrote {hex(v)} read {hex(got)}"
    await env.write(INTEN, 0)
    for v, exp in [(0x7, 7), (0xFFFFF8F8, 0), (0x705, 5), (0x302, 2), (0x0, 0)]:
        await env.write(CTRL, v)
        got = await env.peek(CTRL)
        assert got == exp, f"CTRL wrote {hex(v)} read {hex(got)}"

    await env.write(0x7006, 0x5A)
    assert await env.peek(CLKDIV) == 0x5A
    assert await env.peek(0xABC00005) == 0x5A
    await env.write(0x00002013, 0x12345678)
    assert await env.peek(0xFFFFF010) == 0x12345678

    await env.write(CSTIME, 0x000A0B0C)
    await env.write(CMD, 0x00012345)
    await env.write(LEN, 0x1234)
    await env.write(POLLCFG, 0xABCD1205)
    snap = {}
    regs = [CTRL, CLKDIV, CSTIME, CMD, ADDR, LEN, STATUS, POLLCFG, POLLSTAT, INTEN, INTSTAT,
            ERRSRC, IDR, RXD, TXD]
    for a in regs:
        snap[a] = await env.peek(a)
    for a in [0x3C, 0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0x5C, 0x60, 0x64, 0x68, 0x6C,
              0x70, 0x74, 0x78, 0x7C, 0x400, 0x404, 0x40C, 0x418, 0x800, 0x80C, 0x818,
              0xC00, 0xC0C, 0xFFC]:
        await env.write(a, 0xFFFFFFFF)
    for a in [STATUS, POLLSTAT, IDR, RXD]:
        await env.write(a, 0xFFFFFFFF)
    for a in regs:
        got = await env.peek(a)
        assert got == snap[a], f"reg {hex(a)} changed by unmapped/RO write: {hex(got)} != {hex(snap[a])}"

    await env.write(TXD, 0x42)
    v = await env.read(TXD)
    assert v == 0
    assert await env.peek(STATUS) == 0x120
    for a in [STATUS, INTSTAT, ERRSRC, POLLSTAT, CTRL, IDR, TXD]:
        await env.read(a)
    assert await env.peek(STATUS) == 0x120
    assert await env.peek(ERRSRC) == 0

    W1 = await env.write(CTRL, 2)
    await env.wait_until(W1 + 4)
    W2 = await env.write(CTRL, 0)
    await env.wait_until(W2 + 4)
    assert env.sck[W1] == 0 and env.sck[W1 + 1] == 1
    assert env.sck[W2] == 1 and env.sck[W2 + 1] == 0
    check_wave(env, 1, env.edge, [], "regs-idle")
    assert all(env.irq[x] == 0 for x in range(1, env.edge + 1))


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_random_rw(dut):
    env = await setup(dut, 101)
    r = env.rng
    await env.write(INTEN, 1)
    prevR = None
    for i in range(22):
        div = r.choice([0, 0, 1, 1, 2, 3])
        css, csh, csd = r.randint(0, 15), r.randint(0, 15), r.randint(0, 15)
        mode, late = r.randint(0, 1), r.randint(0, 1)
        amode = r.randint(0, 2)
        dummy = r.choice([0, r.randint(0, 15)])
        dirw = r.randint(0, 1)
        length = r.choice([0, 1, 2, 3, r.randint(0, 8), 8])
        opcode = r.randint(0, 255)
        addr = r.getrandbits(32)
        data = [r.randint(0, 255) for _ in range(length)] if dirw else None
        await configure(env, div, css, csh, csd, mode, late)
        tag = f"cmd{i}"
        L, p, _ = await run_rw(env, opcode, amode, addr, dummy, dirw, length, data,
                               check_from=(prevR + 3 if prevR is not None else None), tag=tag)
        R = p["R"]
        assert env.irq[R] == 0 and env.irq[R + 1] == 1 and env.irq[R + 2] == 1, f"{tag}: IRQ timing"
        assert all(env.irq[x] == 0 for x in range(L, R)), f"{tag}: early IRQ"
        ist = await env.peek(INTSTAT)
        assert ist == 1, f"{tag}: INTSTAT {ist}"
        es = await env.peek(ERRSRC)
        assert es == 0, f"{tag}: ERRSRC {es}"
        st = await env.peek(STATUS)
        assert st == (0x28 | (length << 16)), f"{tag}: STATUS {hex(st)}"
        Cl = await env.write(INTSTAT, 1)
        await env.wait_until(Cl + 1)
        assert env.irq[Cl] == 1 and env.irq[Cl + 1] == 0, f"{tag}: IRQ clear timing"
        prevR = R
        if r.random() < 0.3:
            await env.wait_until(env.edge + r.randint(1, 40))


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_div255(dut):
    env = await setup(dut, 150)
    await configure(env, 255, 0, 0, 0, 1, 1)
    await run_rw(env, 0xC3, 0, 0, 0, 0, 0, tag="div255")
    await configure(env, 0, 1, 1, 0, 0, 0)
    L, p, _ = await run_rw(env, 0x5A, 0, 0, 0, 0, 1, tag="after255")
    assert await env.peek(INTSTAT) == 1


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_tx_backpressure(dut):
    env = await setup(dut, 202)
    await configure(env, 1, 2, 1, 2, 1, 0)
    T = 2
    data = [0xA5, 0x3C, 0x81, 0x7E, 0x55]
    opcode, amode, addr, dummy = 0x02, 1, 0xC0FFEE, 3
    await env.write(ADDR, addr)
    await env.write(LEN, 5)
    await env.write(TXD, data[0])
    L = await env.write(CMD, cmd_word(opcode, amode, dummy, 1, 0))
    env.park(STATUS)
    F = env.next_F(L)
    pre = pre_bits(opcode, amode, addr, dummy)
    gates = [0]
    pushes = []
    for j in range(1, 5):
        pp = env.mkplan(F, pre, 5, data, gates + [None])
        t = pp["t"]
        if j == 1:
            W = t + 2 * T
        elif j == 2:
            W = t - 5
        elif j == 3:
            W = t
        else:
            W = t + 3
        W = await env.write(TXD, data[j], at=W)
        env.park(STATUS)
        pushes.append(W)
        gates.append(W + 1)
    p = env.mkplan(F, pre, 5, data, gates)
    assert len(p["stalls"]) == 3
    txev = [(w, 1) for w in pushes] + [(s, -1) for s in p["starts"]]
    await finish(env, L, p, 1, txev, 0, [], "txbp")
    assert await env.peek(INTSTAT) == 1
    assert await env.peek(ERRSRC) == 0
    assert await env.peek(STATUS) == (0x28 | (5 << 16))


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_rx_backpressure(dut):
    env = await setup(dut, 303)
    await configure(env, 1, 1, 2, 1, 0, 1)
    T = 2
    opcode = 0x03
    await env.write(ADDR, 0)
    await env.write(LEN, 11)
    L = await env.write(CMD, cmd_word(opcode, 0, 0, 0, 0))
    env.park(STATUS)
    F = env.next_F(L)
    pre = pre_bits(opcode, 0, 0, 0)
    gates = [0] * 8
    pp = env.mkplan(F, pre, 11, None, gates + [None])
    X1 = pp["t"] + 5
    v1 = await env.read(RXD, at=X1)
    env.park(STATUS)
    gates.append(X1)
    pp = env.mkplan(F, pre, 11, None, gates + [None])
    X2 = pp["t"]
    v2 = await env.read(RXD, at=X2)
    env.park(STATUS)
    gates.append(X2)
    pp = env.mkplan(F, pre, 11, None, gates + [None])
    X3 = pp["t"] + 2 * T
    await env.write(CTRL, 0x200 | 1 | (1 << 2), at=X3)
    env.park(STATUS)
    gates.append(X3)
    p = env.mkplan(F, pre, 11, None, gates)
    assert len(p["stalls"]) == 2
    rxev = [(x, 1) for x in p["ends"]] + [(X1, -1), (X2, -1), (X3, None)]
    await finish(env, L, p, 0, [], 0, rxev, "rxbp")
    exp = exp_bytes(env, p)
    assert v1 == exp[0], f"first RXDATA {hex(v1)} != {hex(exp[0])}"
    assert v2 == exp[1], f"second RXDATA {hex(v2)} != {hex(exp[1])}"
    assert await env.peek(STATUS) == (0x08 | (1 << 12) | (11 << 16))
    assert await env.read(RXD) == exp[10]
    assert await env.peek(INTSTAT) == 1
    assert await env.peek(ERRSRC) == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_fifo_edges(dut):
    env = await setup(dut, 1212)
    await configure(env, 0, 0, 0, 0, 0, 0)
    r = env.rng
    # (a) TXDATA write when full at the edge the controller takes a byte
    data8 = [r.randint(0, 255) for _ in range(8)]
    extra = 0x5A
    await env.write(ADDR, 0)
    await env.write(LEN, 9)
    for b in data8:
        await env.write(TXD, b)
    L = await env.write(CMD, cmd_word(0x32, 0, 0, 1, 0))
    env.park(STATUS)
    F = env.next_F(L)
    pre = pre_bits(0x32, 0, 0, 0)
    pp = env.mkplan(F, pre, 9, data8 + [0], [0] * 8 + [None])
    B0 = pp["starts"][0]
    t8 = pp["t"]
    await env.write(TXD, 0xEE, at=B0)
    env.park(STATUS)
    W = await env.write(TXD, extra, at=t8 + 3)
    env.park(STATUS)
    p = env.mkplan(F, pre, 9, data8 + [extra], [0] * 8 + [W + 1])
    txev = [(s, -1) for s in p["starts"]] + [(W, 1)]
    await finish(env, L, p, 8, txev, 0, [], "txovf-take")
    assert await env.peek(ERRSRC) == 1
    assert await env.peek(INTSTAT) == 3
    assert await env.peek(STATUS) == (0x28 | (9 << 16))
    await env.write(ERRSRC, 1)
    await env.write(INTSTAT, 1)
    assert await env.peek(INTSTAT) == 0

    # (b) RXDATA read while empty at the edge the controller writes a byte
    await env.write(LEN, 2)
    L = await env.write(CMD, cmd_word(0x03, 0, 0, 0, 0))
    env.park(STATUS)
    F = env.next_F(L)
    pre = pre_bits(0x03, 0, 0, 0)
    p = env.mkplan(F, pre, 2)
    E0 = p["ends"][0]
    v = await env.read(RXD, at=E0)
    env.park(STATUS)
    assert v == 0
    await finish(env, L, p, 0, [], 0, [(x, 1) for x in p["ends"]], "rxunf-write")
    exp = exp_bytes(env, p)
    assert await env.peek(ERRSRC) == 2
    for b in exp:
        assert await env.read(RXD) == b
    assert await env.peek(ERRSRC) == 2
    await env.write(ERRSRC, 2)
    await env.write(INTSTAT, 1)

    # (c) RXCLR at the edge the controller writes a byte
    await env.write(LEN, 3)
    L = await env.write(CMD, cmd_word(0x03, 0, 0, 0, 0))
    env.park(STATUS)
    F = env.next_F(L)
    p = env.mkplan(F, pre, 3)
    E1 = p["ends"][1]
    await env.write(CTRL, 0x201, at=E1)
    env.park(STATUS)
    rxev = [(x, 1) for x in p["ends"]] + [(E1, None)]
    await finish(env, L, p, 0, [], 0, rxev, "rxclr-write")
    exp = exp_bytes(env, p)
    assert await env.peek(STATUS) == (0x08 | (1 << 12) | (3 << 16))
    assert await env.read(RXD) == exp[2]
    assert await env.peek(ERRSRC) == 0
    await env.write(INTSTAT, 1)

    # (d) TXCLR at the edge the controller takes a byte
    d = [r.randint(0, 255) for _ in range(3)]
    n1, n2 = 0xC3, 0x3C
    await env.write(LEN, 3)
    for b in d:
        await env.write(TXD, b)
    L = await env.write(CMD, cmd_word(0x02, 0, 0, 1, 0))
    env.park(STATUS)
    F = env.next_F(L)
    pre = pre_bits(0x02, 0, 0, 0)
    pp = env.mkplan(F, pre, 3, [d[0], n1, n2], [0, None])
    B0 = pp["starts"][0]
    t1 = pp["t"]
    await env.write(CTRL, 0x101, at=B0)
    env.park(STATUS)
    W1 = await env.write(TXD, n1, at=t1 + 2)
    W2 = await env.write(TXD, n2)
    env.park(STATUS)
    p = env.mkplan(F, pre, 3, [d[0], n1, n2], [0, W1 + 1, W2 + 1])
    assert len(p["stalls"]) == 1
    txev = [(s, -1) for s in p["starts"]] + [(B0, None), (W1, 1), (W2, 1)]
    await finish(env, L, p, 3, txev, 0, [], "txclr-take")
    assert await env.peek(STATUS) == (0x28 | (3 << 16))
    assert await env.peek(INTSTAT) == 1
    assert await env.peek(ERRSRC) == 0


async def abort_in_frame(env, kind):
    mode = env.rng.randint(0, 1)
    await configure(env, 1, 3, 2, 7, mode, 0)
    dirw = 1 if kind == "pause" else 0
    length = 2 if kind == "pause" else 3
    opcode, amode, dummy = 0x0B, 1, 2
    addr = env.rng.getrandbits(24)
    await env.write(ADDR, addr)
    await env.write(LEN, length)
    L = await env.write(CMD, cmd_word(opcode, amode, dummy, dirw, 0))
    env.park(STATUS)
    F = env.next_F(L)
    pre = pre_bits(opcode, amode, addr, dummy)
    gates = None
    if kind == "pause":
        pp = env.mkplan(F, pre, length, None, [None])
        X = pp["t"] + 3
        gates = [X + 100000]
    else:
        full = env.mkplan(F, pre, length)
        if kind == "setup":
            X = F + 2
        elif kind == "cells":
            X = full["bcells"][1][2] + 1
        elif kind == "hold":
            X = full["hold"] + 1
        else:
            X = full["R"]
    p = env.mkplan(F, pre, length, None, gates, X=X)
    R = p["R"]
    await env.write(CTRL, 1 | (mode << 1) | 0x400, at=X)
    env.park(ERRSRC)
    await env.wait_until(R + 2)
    tag = "abort-" + kind
    check_wave(env, L, R + 2, [p], tag)
    rxev = ([] if dirw else [(x, 1) for x in p["ends"]]) + [(X, None)]
    smask = (X, R) if kind == "pause" else None
    check_trace(env, L + 1, R + 2, STATUS, mk_status(L, R, [p], 0, [], 0, rxev, smask), tag)

    def fe(e):
        return (0x10 if e >= R else 0), 0xFFFFFFFF
    check_trace(env, X + 1, R + 2, ERRSRC, fe, tag)
    st = await env.peek(STATUS)
    assert st == (0x28 | (len(p["ends"]) << 16)), f"{tag}: STATUS {hex(st)}"
    assert await env.peek(INTSTAT) == 2, tag
    assert await env.peek(ERRSRC) == 0x10, tag
    await env.write(ERRSRC, 0x10)
    assert await env.peek(INTSTAT) == 0, tag
    env.last_R = R
    env.last_D = p["D"]
    await run_rw(env, 0x9F, 0, 0, 0, 0, 1, tag=tag + "-next")
    assert await env.peek(INTSTAT) == 1
    await env.write(INTSTAT, 1)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_abort_in_frame(dut):
    env = await setup(dut, 404)
    for kind in ["setup", "cells", "pause", "hold", "rise", "cells", "pause"]:
        await abort_in_frame(env, kind)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_abort_waiting_idle(dut):
    env = await setup(dut, 505)
    await configure(env, 0, 0, 0, 0, 0, 0)
    _, p0, exp = await run_rw(env, 0x03, 0, 0, 0, 0, 2, drain=False, tag="pre")
    await env.write(INTSTAT, 1)
    for b in [1, 2, 3]:
        await env.write(TXD, b)
    assert await env.peek(STATUS) == ((3 << 8) | (2 << 12) | (2 << 16))
    assert await env.peek(RXD) == exp[0]
    await env.write(CTRL, 0x401)
    assert await env.peek(STATUS) == (0x28 | (2 << 16))
    assert await env.peek(ERRSRC) == 0
    assert await env.peek(INTSTAT) == 0
    assert await env.peek(RXD) == 0

    # abort while waiting, exactly at the edge cs would fall
    await configure(env, 2, 0, 0, 15, 0, 0)
    await run_rw(env, 0x11, 0, 0, 0, 0, 0, tag="A")
    await env.write(INTSTAT, 1)
    await env.write(TXD, 0x77)
    L = await env.write(CMD, cmd_word(0x66, 0, 0, 0, 0))
    env.park(STATUS)
    F = env.next_F(L)
    assert F >= L + 4
    X = await env.write(CTRL, 0x401, at=F)
    env.park(STATUS)
    await env.wait_until(X + 60)
    check_wave(env, L, X + 60, [], "waitabort")
    check_trace(env, L + 1, X + 60, STATUS, mk_status(L, X, [], 1, [(X, None)], 0, []), "waitabort")
    assert await env.peek(ERRSRC) == 0x10
    assert await env.peek(INTSTAT) == 2
    await env.write(ERRSRC, 0x10)

    # abort early while waiting, deselect time still from the last real frame
    _, pB, _ = await run_rw(env, 0x12, 0, 0, 0, 0, 0, tag="B")
    await env.write(INTSTAT, 1)
    L2 = await env.write(CMD, cmd_word(0x67, 0, 0, 0, 0))
    X2 = await env.write(CTRL, 0x401)
    assert X2 < env.next_F(L2)
    assert await env.peek(ERRSRC) == 0x10
    assert await env.peek(STATUS) & 1 == 0
    await env.write(ERRSRC, 0x10)
    _, pC, _ = await run_rw(env, 0x13, 0, 0, 0, 0, 1, check_from=L2, tag="C")
    assert pC["F"] == pB["R"] + 48
    assert await env.peek(INTSTAT) == 1


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_cmdbusy_latch(dut):
    env = await setup(dut, 707)
    await configure(env, 1, 1, 1, 1, 0, 0)
    opcode, amode, addr, dummy = 0x03, 1, 0x123456, 0
    await env.write(ADDR, addr)
    await env.write(LEN, 3)
    L = await env.write(CMD, cmd_word(opcode, amode, dummy, 0, 0))
    env.park(STATUS)
    F = env.next_F(L)
    pre = pre_bits(opcode, amode, addr, dummy)
    p = env.mkplan(F, pre, 3)
    await env.write(CTRL, 0)
    await env.write(CMD, cmd_word(0x9F, 3, 5, 1, 1))
    await env.write(CMD, cmd_word(0xEB, 2, 5, 0, 1, go=0))
    await env.write(ADDR, 0xCAFEBABE)
    await env.write(LEN, 2)
    await env.write(POLLCFG, 0x00100F0F)
    await env.write(INTEN, 3)
    env.park(STATUS)
    assert env.edge < p["R"] - 4
    await finish(env, L, p, 0, [], 0, [(x, 1) for x in p["ends"]], "busy")
    exp = exp_bytes(env, p)
    for b in exp:
        assert await env.read(RXD) == b
    assert await env.peek(ERRSRC) == 4
    assert await env.peek(CMD) == cmd_word(0xEB, 2, 5, 0, 1, go=0)
    assert await env.peek(ADDR) == 0xCAFEBABE
    assert await env.peek(LEN) == 2
    assert await env.peek(POLLCFG) == 0x00100F0F
    assert await env.peek(INTSTAT) == 3
    assert env.irq[env.edge] == 1
    await env.write(ERRSRC, 4)
    await env.write(INTSTAT, 1)
    await env.write(INTEN, 0)
    s0 = env.edge
    await env.write(CMD, cmd_word(0x01, 0, 0, 0, 0))
    assert await env.peek(ERRSRC) == 8
    assert await env.peek(STATUS) & 1 == 0
    assert await env.peek(CMD) == cmd_word(0x01, 0, 0, 0, 0, go=0)
    await env.write(ERRSRC, 8)
    await env.write(CTRL, 1)
    await env.write(CMD, cmd_word(0x02, 3, 0, 0, 0))
    assert await env.peek(ERRSRC) == 8
    assert await env.peek(STATUS) & 1 == 0
    assert await env.peek(CMD) == 0x302
    assert await env.peek(INTSTAT) == 2
    await env.write(ERRSRC, 8)
    assert await env.peek(INTSTAT) == 0
    await env.wait_until(env.edge + 5)
    check_wave(env, s0, env.edge, [], "nostart")
    L3 = await env.write(CMD, cmd_word(0x0B, 2, 1, 0, 0))
    env.park(STATUS)
    F3 = env.next_F(L3)
    p3 = env.mkplan(F3, pre_bits(0x0B, 2, 0xCAFEBABE, 1), 2)
    await finish(env, L3, p3, 0, [], 0, [(x, 1) for x in p3["ends"]], "latched")
    exp3 = exp_bytes(env, p3)
    for b in exp3:
        assert await env.read(RXD) == b
    assert await env.peek(INTSTAT) == 1
    assert await env.peek(ERRSRC) == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_capture(dut):
    env = await setup(dut, 606)
    await configure(env, 1, 0, 0, 15, 0, 0)
    await run_rw(env, 0x11, 0, 0, 0, 0, 0, tag="capA")
    LB = await env.write(CMD, cmd_word(0x22, 0, 0, 0, 0))
    env.park(STATUS)
    FB = env.next_F(LB)
    assert FB >= LB + 4
    await env.write(CSTIME, 3 | (2 << 8) | (5 << 16), at=FB - 2)
    await env.write(CLKDIV, 0, at=FB)
    await env.write(CSTIME, 3 | (2 << 8) | (15 << 16), at=FB + 4)
    env.park(STATUS)
    pB = plan(FB, 2, 3, 2, 5, 0, 0, pre_bits(0x22, 0, 0, 0), 0)
    await finish(env, LB, pB, 0, [], 0, [], "capB")
    _, pC, _ = await run_rw(env, 0x33, 0, 0, 0, 0, 0, tag="capC")
    assert pC["T"] == 1 and pC["F"] == pB["R"] + 12
    LD = await env.write(CMD, cmd_word(0x44, 0, 0, 0, 0))
    env.park(STATUS)
    FD = env.next_F(LD)
    assert FD >= LD + 2
    await env.write(CTRL, 3, at=FD)
    env.park(STATUS)
    pD = plan(FD, 1, 3, 2, 15, 0, 0, pre_bits(0x44, 0, 0, 0), 0)
    await finish(env, LD, pD, 0, [], 0, [], "capD")
    await env.wait_until(pD["R"] + 6)
    check_wave(env, LD, pD["R"] + 6, [pD], "capD2")
    assert env.sck[pD["R"]] == 1


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_errors_irq(dut):
    env = await setup(dut, 808)
    vals = [0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77, 0x88]
    for i, b in enumerate(vals):
        await env.write(TXD, b)
        n = i + 1
        st = await env.peek(STATUS)
        assert st == (0x20 | (4 if n == 8 else 0) | (n << 8)), f"TX level {n}: {hex(st)}"
    await env.write(TXD, 0x99)
    assert await env.peek(STATUS) == (0x20 | 4 | (8 << 8))
    assert await env.peek(ERRSRC) == 1
    assert await env.peek(INTSTAT) == 2
    Wi = await env.write(INTEN, 2)
    await env.wait_until(Wi + 2)
    assert all(env.irq[x] == 0 for x in range(2, Wi + 1))
    assert env.irq[Wi + 1] == 1
    assert await env.read(ERRSRC) == 1
    assert await env.read(INTSTAT) == 2
    assert await env.peek(ERRSRC) == 1
    await env.write(ERRSRC, 0)
    await env.write(ERRSRC, 0x1E)
    await env.write(INTSTAT, 0x7)
    assert await env.peek(ERRSRC) == 1
    assert await env.peek(INTSTAT) == 2
    Wc = await env.write(ERRSRC, 1)
    await env.wait_until(Wc + 2)
    assert env.irq[Wc] == 1 and env.irq[Wc + 1] == 0
    assert await env.peek(ERRSRC) == 0
    assert await env.peek(INTSTAT) == 0

    await configure(env, 0, 0, 0, 0, 0, 0)
    _, p, _ = await run_rw(env, 0x02, 0, 0, 0, 1, 8, vals, push=False, tag="txorder")
    R = p["R"]
    assert env.irq[R + 1] == 0 and env.irq[R + 2] == 0
    assert await env.peek(INTSTAT) == 1
    Wi = await env.write(INTEN, 1)
    await env.wait_until(Wi + 1)
    assert env.irq[Wi] == 0 and env.irq[Wi + 1] == 1
    await env.write(INTSTAT, 1)

    for b in [1, 2, 3]:
        await env.write(TXD, b)
    await env.write(CTRL, 0x105)
    assert await env.peek(CTRL) == 5
    assert (await env.peek(STATUS)) & 0xFFFF == 0x28
    await env.write(CTRL, 1)

    v = await env.read(RXD)
    assert v == 0
    assert await env.peek(ERRSRC) == 2
    await env.write(ERRSRC, 2)

    _, p, exp = await run_rw(env, 0x03, 0, 0, 0, 0, 3, drain=False, tag="rxclr")
    assert await env.peek(RXD) == exp[0]
    await env.write(CTRL, 0x201)
    assert await env.peek(STATUS) == (0x28 | (3 << 16))
    assert await env.peek(RXD) == 0
    await env.write(INTSTAT, 1)

    # DONE set and cleared at the same edge -> stays 1
    await env.write(LEN, 0)
    L = await env.write(CMD, cmd_word(0x05, 0, 0, 0, 0))
    env.park(STATUS)
    F = env.next_F(L)
    p = env.mkplan(F, pre_bits(0x05, 0, 0, 0), 0)
    await env.write(INTSTAT, 1, at=p["R"])
    env.park(STATUS)
    await finish(env, L, p, 0, [], 0, [], "doneclr")
    assert await env.peek(INTSTAT) == 1
    await env.write(INTSTAT, 1)
    assert await env.peek(INTSTAT) == 0

    # ABORTED set and cleared at the same edge -> stays 1
    await configure(env, 0, 0, 3, 0, 0, 0)
    L = await env.write(CMD, cmd_word(0x06, 0, 0, 0, 0))
    env.park(STATUS)
    F = env.next_F(L)
    p = env.mkplan(F, pre_bits(0x06, 0, 0, 0), 0)
    X = p["hold"] + 1
    await env.write(CTRL, 0x401, at=X)
    await env.write(ERRSRC, 0x10, at=p["R"])
    env.park(STATUS)
    await finish(env, L, p, 0, [], 0, [], "abortclr")
    assert await env.peek(ERRSRC) == 0x10
    assert await env.peek(INTSTAT) == 2
    assert env.irq[env.edge] == 0
    Wi = await env.write(INTEN, 2)
    await env.wait_until(Wi + 1)
    assert env.irq[Wi] == 0 and env.irq[Wi + 1] == 1
    Wi = await env.write(INTEN, 4)
    await env.wait_until(Wi + 1)
    assert env.irq[Wi] == 1 and env.irq[Wi + 1] == 0
    await env.write(ERRSRC, 0x10)
    assert await env.peek(ERRSRC) == 0


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_poll(dut):
    env = await setup(dut, 1001)
    await configure(env, 1, 1, 2, 2, 1, 0)
    await env.write(INTEN, 7)
    res, fr, sb, endE = await run_poll(env, 0x05, 0, 0, 0, 0, 0, 0, 40, [False, False, True],
                                       park=POLLSTAT, tag="p1")
    assert res == "done" and len(sb) == 3
    assert env.irq[endE] == 0 and env.irq[endE + 1] == 1
    await env.write(INTSTAT, 1)

    await configure(env, 0, 0, 1, 9, 0, 1)
    res, fr, sb, endE = await run_poll(env, 0x70, 2, 0x89ABCDEF, 3, 7, 1, 2, 4, [False],
                                       park=STATUS, tag="p2")
    assert res == "timeout" and len(sb) == 2
    assert env.irq[endE] == 0 and env.irq[endE + 1] == 1
    await run_rw(env, 0x03, 0, 0, 0, 0, 1, tag="p2rw")
    assert await env.peek(POLLSTAT) == sb[-1]
    assert await env.peek(INTSTAT) == 5
    await env.write(INTSTAT, 4)
    assert await env.peek(INTSTAT) == 1
    await env.write(INTSTAT, 1)
    assert await env.peek(INTSTAT) == 0

    await configure(env, 0, 2, 0, 3, 1, 1)
    res, fr, sb, endE = await run_poll(env, 0x05, 1, 0x123456, 0, 3, 0, 3, 0,
                                       [False, False, True], park=POLLSTAT, tag="p3")
    assert res == "done" and len(sb) == 3
    await env.write(INTSTAT, 1)

    await configure(env, 1, 0, 0, 0, 0, 0)
    res, fr, sb, endE = await run_poll(env, 0x35, 0, 0, 1, 5, 1, 0, 60,
                                       [False, False, False, True], park=STATUS,
                                       hook=hook_div, tag="p4")
    assert res == "done" and len(sb) == 4
    assert fr[0]["T"] == 2 and fr[1]["T"] == 3
    await env.write(INTSTAT, 1)

    await configure(env, 0, 0, 0, 1, 0, 0)
    res, fr, sb, endE = await run_poll(env, 0x05, 0, 0, 0, 2, 1, 0, 60, [False],
                                       park=POLLSTAT, hook=hook_abort, tag="p5")
    assert res == "abortw" and len(sb) == 2
    await env.write(ERRSRC, 0x10)

    res, fr, sb, endE = await run_poll(env, 0x05, 0, 0, 0, 4, 0, 0, 10, [False],
                                       park=STATUS, abort_frame=1, tag="p6")
    assert res == "abortf" and len(sb) == 1
    await env.write(ERRSRC, 0x10)
    assert await env.peek(INTSTAT) == 0


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_poll_count_wrap(dut):
    env = await setup(dut, 1111)
    await configure(env, 0, 0, 0, 0, 0, 0)
    res, fr, sb, endE = await run_poll(env, 0xD7, 0, 0, 0, 6, 1, 0, 0,
                                       [False] * 257 + [True], park=POLLSTAT, tag="wrap")
    assert res == "done" and len(sb) == 258


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_async_reset(dut):
    env = await setup(dut, 909)
    await configure(env, 1, 2, 2, 1, 1, 0)
    await env.write(INTEN, 1)
    await run_rw(env, 0x01, 0, 0, 0, 0, 0, tag="r0")
    await env.read(RXD)
    await env.write(POLLCFG, 0x12345678)
    await env.write(TXD, 0xAB)
    await env.write(LEN, 4)
    L = await env.write(CMD, cmd_word(0xFF, 0, 0, 0, 0))
    env.park(STATUS)
    F = env.next_F(L)
    p = env.mkplan(F, pre_bits(0xFF, 0, 0, 0), 4)
    e = p["cells"][3][0] + p["T"]
    await env.wait_until(e)
    assert (env.cs[e], env.sck[e], env.mosi[e], env.irq[e]) == (0, 1, 1, 1)
    dut.PRESETn.value = 0
    rst_edge = env.edge
    await Timer(1, "ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert to_int(dut.PRDATA.value) == 0x28
    env.reset_model(rst_edge)
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    for x in range(rst_edge + 1, env.edge + 1):
        assert (env.cs[x], env.sck[x], env.mosi[x], env.irq[x]) == (1, 0, 0, 0)
        assert env.prd[x] == 0x28
    dut.PRESETn.value = 1
    resets = [(CTRL, 0), (CLKDIV, 4), (CSTIME, 0x00030101), (CMD, 0), (ADDR, 0), (LEN, 0),
              (RXD, 0), (STATUS, 0x28), (POLLCFG, 0x01000000), (POLLSTAT, 0), (INTEN, 0),
              (INTSTAT, 0), (ERRSRC, 0), (IDR, ID_VAL)]
    for a, v in resets:
        got = await env.peek(a)
        assert got == v, f"after reset {hex(a)}: {hex(got)}"
    await env.wait_until(env.edge + 20)
    check_wave(env, rst_edge + 1, env.edge, [], "post-reset")
    await configure(env, 3, 0, 0, 15, 0, 0)
    await run_rw(env, 0x9F, 0, 0, 0, 0, 1, tag="after-reset")
    assert await env.peek(INTSTAT) == 1
