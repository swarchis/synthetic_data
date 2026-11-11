import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

CTRL = 0x00
STATUS = 0x04
CLKDIV = 0x08
CSTIME = 0x0C
CMD = 0x10
ADDR = 0x14
LEN = 0x18
REMAIN = 0x1C
TXDATA = 0x20
RXDATA = 0x24
FIFOCTL = 0x28
ERRSTAT = 0x2C
POLLCFG = 0x30
POLLTIME = 0x34
POLLSTAT = 0x38
WRENOP = 0x3C
IE = 0x40
RIS = 0x44
MIS = 0x48


def b8(v):
    return [(v >> (7 - i)) & 1 for i in range(8)]


def bn(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def cmdw(op, al=0, dummy=0, dirw=0, poll=0, wren=0):
    return (op & 0xFF) | (al << 8) | (dummy << 10) | (dirw << 14) | (poll << 15) | (wren << 16)


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    for _ in range(2):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


class Mon:
    def setup(self, dut):
        self.dut = dut
        self.n = 0
        self.rec = [(1, 0, 0, 0, -1, 0)]
        self.drv = {}
        self.miso_fn = None

    async def run(self):
        d = self.dut
        while True:
            await RisingEdge(d.PCLK)
            self.n += 1
            await FallingEdge(d.PCLK)
            v = 0
            if self.miso_fn is not None:
                v = self.miso_fn(self.n + 1) & 1
            d.miso_i.value = v
            self.drv[self.n + 1] = v
            await ReadOnly()
            self.rec.append((int(d.cs_n_o.value), int(d.sck_o.value), int(d.mosi_o.value),
                             int(d.IRQ.value), int(d.PADDR.value), int(d.PRDATA.value)))


class Env:
    def setup(self, dut):
        self.dut = dut
        self.mon = Mon()
        self.mon.setup(dut)
        self.park = STATUS
        self.sdly = [(0, 0)]
        self.last = 0

    async def init(self):
        await start(self.dut)
        self.dut.PADDR.value = self.park
        cocotb.start_soon(self.mon.run())

    def note(self, addr, data, e):
        if (addr & 0xFFC) == CLKDIV:
            self.sdly.append((e, (data >> 8) & 3))

    async def write(self, addr, data):
        d = self.dut
        await FallingEdge(d.PCLK)
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        d.PADDR.value = addr
        d.PWDATA.value = data & 0xFFFFFFFF
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = self.park
        w = self.mon.n
        self.note(addr, data, w)
        return w

    async def write_at(self, E, addr, data):
        d = self.dut
        assert self.mon.n <= E - 2, f"write_at too late for edge {E} (now {self.mon.n})"
        while self.mon.n < E - 2:
            await FallingEdge(d.PCLK)
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        d.PADDR.value = addr
        d.PWDATA.value = data & 0xFFFFFFFF
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = self.park
        assert self.mon.n == E
        self.note(addr, data, E)
        return E

    async def read(self, addr):
        d = self.dut
        await FallingEdge(d.PCLK)
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await ReadOnly()
        v = int(d.PRDATA.value)
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PADDR.value = self.park
        self.last = self.mon.n
        return v

    async def read_at(self, E, addr):
        d = self.dut
        assert self.mon.n <= E - 2, f"read_at too late for edge {E} (now {self.mon.n})"
        while self.mon.n < E - 2:
            await FallingEdge(d.PCLK)
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await ReadOnly()
        v = int(d.PRDATA.value)
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PADDR.value = self.park
        assert self.mon.n == E
        self.last = E
        return v

    async def peek(self, addr):
        d = self.dut
        await FallingEdge(d.PCLK)
        d.PADDR.value = addr
        await ReadOnly()
        v = int(d.PRDATA.value)
        await FallingEdge(d.PCLK)
        d.PADDR.value = self.park
        return v

    async def cycles(self, k):
        for _ in range(k):
            await FallingEdge(self.dut.PCLK)

    async def wait_until_n(self, E, limit=60000):
        c = 0
        while self.mon.n < E:
            await FallingEdge(self.dut.PCLK)
            c += 1
            assert c < limit, "wait_until_n timeout"

    async def wait_status(self, fn, limit=20000, what=""):
        d = self.dut
        d.PADDR.value = STATUS
        for _ in range(limit):
            await FallingEdge(d.PCLK)
            s = int(d.PRDATA.value)
            if fn(s):
                d.PADDR.value = self.park
                return self.mon.n
        assert False, f"timeout waiting for {what}"

    async def wait_idle(self):
        await self.wait_status(lambda s: (s & 5) == 0, what="idle")
        await self.cycles(3)

    async def wait_cs(self, val, limit=20000):
        d = self.dut
        for _ in range(limit):
            await FallingEdge(d.PCLK)
            if int(d.cs_n_o.value) == val:
                return self.mon.n
        assert False, f"timeout waiting for cs_n={val}"

    async def wait_rise(self):
        await self.wait_cs(0)
        return await self.wait_cs(1)

    def rx_series(self):
        rec = self.mon.rec
        drv = self.mon.drv
        N = len(rec)
        lh = [False] * (N + 1)
        for s in range(1, N):
            lh[s] = rec[s - 1][0] == 0 and rec[s - 1][1] == 0 and rec[s][1] == 1
        ks = [0] * (N + 1)
        idx = 0
        cur = 0
        hist = self.sdly
        for e in range(N + 1):
            while idx < len(hist) and hist[idx][0] < e:
                cur = hist[idx][1]
                idx += 1
            ks[e] = cur
        out = [0] * (N + 1)
        rx = 0
        for e in range(1, N):
            out[e] = rx
            s = e - ks[e]
            if s >= 1 and lh[s]:
                rx = ((rx << 1) | drv.get(e - 2, 0)) & 0xFF
        out[N] = rx
        return out


async def mk(dut):
    env = Env()
    env.setup(dut)
    await env.init()
    return env


class FB:
    def init(self, div, pol):
        self.div = div
        self.pol = pol
        self.exp = []
        self.bs = []
        self.be = []
        self.ph = 0
        return self

    def setup_seg(self, n):
        self.ph = 0
        self.exp += [(0, self.pol, 0, 1, 0)] * (n + 1)

    def bits(self, bl, ph):
        self.ph = ph
        for b in bl:
            self.exp += [(0, 0, b, 2, ph)] * (self.div + 1)
            self.exp += [(0, 1, b, 3, ph)] * (self.div + 1)

    def byte(self, bl):
        self.bs.append(len(self.exp))
        self.bits(bl, 3)
        self.be.append(len(self.exp))

    def wait(self, n, st, ph):
        self.ph = ph
        self.exp += [(0, self.pol, 0, st, ph)] * n

    def hold(self, h):
        self.exp += [(0, self.pol, 0, 6, self.ph)] * (h + 1)
        self.exp.append((1, self.pol, 0, 0, self.ph))

    def end(self):
        return len(self.exp) - 1


def std_frame(div, pol, setup, hold, op, al=0, addr=0, dummy=0, dirw=0, n=0, data=None):
    fb = FB().init(div, pol)
    fb.setup_seg(setup)
    fb.bits(b8(op), 0)
    if al == 1:
        fb.bits(bn(addr & 0xFFFFFF, 24), 1)
    elif al == 2:
        fb.bits(bn(addr & 0xFFFFFFFF, 32), 1)
    if dummy:
        fb.bits([0] * dummy, 2)
    for j in range(n):
        fb.byte(b8(data[j]) if dirw else [0] * 8)
    fb.hold(hold)
    return fb


def truncate_abort(exp, c0, A, hold, pol):
    for i in range(1, len(exp)):
        if exp[i - 1][3] == 3 and exp[i][3] != 3 and c0 + i >= A + 1:
            ph = exp[i - 1][4]
            return exp[:i] + [(0, pol, 0, 6, ph)] * (hold + 1) + [(1, pol, 0, 0, ph)]
    assert False, "truncate_abort: no bit end found"


def check_frame(env, c0, exp, seq=None, lv=None, label=""):
    rec = env.mon.rec
    assert len(rec) > c0 + len(exp), f"{label}: trace too short"
    assert rec[c0 - 1][0] == 1, f"{label}: cs_n not high after edge {c0 - 1}"
    for i, e in enumerate(exp):
        n = c0 + i
        r = rec[n]
        assert r[0] == e[0] and r[1] == e[1] and r[2] == e[2], (
            f"{label}: after edge {n} (frame cycle {i}) cs_n,sck,mosi = {r[0]},{r[1]},{r[2]}"
            f" expected {e[0]},{e[1]},{e[2]}")
        if r[4] == STATUS:
            s = r[5]
            assert ((s >> 8) & 7) == e[3], f"{label}: edge {n} (cycle {i}) STATE {(s >> 8) & 7} exp {e[3]}"
            assert ((s >> 12) & 3) == e[4], f"{label}: edge {n} (cycle {i}) PHASE {(s >> 12) & 3} exp {e[4]}"
            assert ((s >> 1) & 1) == 1 - e[0], f"{label}: edge {n} CSACT wrong"
            if seq is not None and i < len(exp) - 1:
                assert ((s >> 4) & 7) == seq and (s & 1) == 1, (
                    f"{label}: edge {n} SEQ {(s >> 4) & 7} exp {seq}")
            if lv is not None:
                for (sh, l0, evs) in lv:
                    el = l0 + sum(dd for (ee, dd) in evs if ee <= n)
                    got = (s >> sh) & 0xF
                    assert got == el, f"{label}: edge {n} level@{sh} {got} exp {el}"
                    eb = 24 if sh == 16 else 26
                    assert ((s >> eb) & 1) == (1 if el == 0 else 0), f"{label}: edge {n} EMPTY flag"
                    assert ((s >> (eb + 1)) & 1) == (1 if el == 8 else 0), f"{label}: edge {n} FULL flag"


async def cfg(env, div=0, sdly=0, setup=0, hold=0, desel=0, cpol=0, nostall=0):
    await env.write(CLKDIV, (div & 0xFF) | ((sdly & 3) << 8))
    await env.write(CSTIME, (setup & 0xF) | ((hold & 0xF) << 8) | ((desel & 0xFF) << 16))
    await env.write(CTRL, 1 | (cpol << 1) | (nostall << 2))


async def run_op(env, c, label, keep_rx=False):
    g = c.get
    div = g("div", 0)
    sdly = g("sdly", 0)
    setup = g("setup", 0)
    hold = g("hold", 0)
    desel = g("desel", 0)
    cpol = g("cpol", 0)
    op = g("op", 0x03)
    al = g("al", 0)
    addr = g("addr", 0)
    dummy = g("dummy", 0)
    dirw = g("dirw", 0)
    n = g("n", 0)
    data = g("data", [])
    await cfg(env, div, sdly, setup, hold, desel, cpol)
    await env.write(ADDR, addr)
    await env.write(LEN, n)
    for b in data:
        await env.write(TXDATA, b)
    st = await env.peek(STATUS)
    assert (st & 0x7F) == 0, f"{label}: not idle before op"
    tx0 = (st >> 16) & 0xF
    rx0 = (st >> 20) & 0xF
    cw = cmdw(op, al, dummy, dirw)
    W = await env.write(CMD, cw)
    await env.write(ADDR, (~addr) & 0xFFFFFFFF)
    await env.write(LEN, (n + 3) & 0xFFFF)
    await env.wait_idle()
    fb = std_frame(div, cpol, setup, hold, op, al, addr, dummy, dirw, n, data)
    c0 = W + 1
    F = c0 + fb.end()
    rec = env.mon.rec
    assert rec[W][4] == STATUS
    s = rec[W][5]
    assert (s & 1) == 1 and ((s >> 4) & 7) == 2 and ((s >> 8) & 7) == 0, f"{label}: STATUS after CMD write {hex(s)}"
    if dirw:
        lv = [(16, tx0, [(c0 + b, -1) for b in fb.bs]), (20, rx0, [])]
    else:
        lv = [(16, tx0, []), (20, rx0, [(c0 + e, 1) for e in fb.be])]
    check_frame(env, c0, fb.exp, seq=2, lv=lv, label=label)
    if rec[F][4] == STATUS:
        s = rec[F][5]
        assert (s & 0x7F) == (4 if desel else 0), f"{label}: STATUS at frame end {hex(s)}"
    assert await env.peek(CMD) == cw, f"{label}: CMD readback"
    assert await env.peek(REMAIN) == 0, f"{label}: REMAIN"
    ris = await env.peek(RIS)
    assert (ris & 0xD) == 1, f"{label}: RIS {hex(ris)}"
    assert await env.peek(ERRSTAT) == 0, f"{label}: ERRSTAT"
    await env.write(RIS, 0xD)
    rxexp = []
    if not dirw and n:
        rxb = env.rx_series()
        rxexp = [rxb[c0 + e] for e in fb.be]
        if not keep_rx:
            for j in range(n):
                v = await env.read(RXDATA)
                assert v == rxexp[j], f"{label}: RX byte {j} {hex(v)} exp {hex(rxexp[j])}"
    return W, c0, F, fb, rxexp


def sim_poll(F0, iv0, T, tosel, bit, desel, plen, tick, rxb):
    seq = 3
    iv = iv0
    tc = T
    armed = T != 0
    dsc = desel
    frames = []
    evals = []
    seqa = {F0: (3, 1 if (armed and tc == 0) else 0)}
    fs = None
    e = F0
    while True:
        e += 1
        assert e < F0 + 60000, "poll model runaway"
        tk = tick(e)
        texp = armed and tc == 0
        ndsc = dsc - 1 if dsc > 0 else 0
        ntc = tc
        if tk and tosel == 0 and tc > 0:
            ntc = tc - 1
        niv = iv
        nseq = seq
        end = None
        if seq == 3:
            if texp:
                end = "T"
            elif iv == 0:
                nseq = 4
            if tk and iv > 0:
                niv = iv - 1
        else:
            if fs is None:
                if dsc == 0:
                    fs = e
            elif e == fs + plen - 1:
                ndsc = desel
                byte = rxb[e]
                evals.append((e, byte))
                frames.append((fs, e))
                fs = None
                if tosel == 1 and tc > 0:
                    ntc = tc - 1
                if ((byte >> bit) & 1) == 0:
                    end = "D"
                elif texp:
                    end = "T"
                else:
                    nseq = 3
                    niv = iv0
        seq = 0 if end else nseq
        iv = niv
        tc = ntc
        dsc = ndsc
        seqa[e] = (seq, 1 if (armed and tc == 0) else 0)
        if end:
            return {"frames": frames, "evals": evals, "end_edge": e, "end": end,
                    "tc": tc, "armed": armed, "seq": seqa}


def poll_check(env, c0, cfb, div, setup, hold, desel, opl, interval, timeout, tosel, bit, tick, label):
    rec = env.mon.rec
    check_frame(env, c0, cfb.exp, seq=2, label=label + " cmd frame")
    F0 = c0 + cfb.end()
    plen = len(std_frame(div, 0, setup, hold, 0, n=1).exp)
    rxb = env.rx_series()
    sm = sim_poll(F0, interval, timeout, tosel, bit, desel, plen, tick, rxb)
    end = sm["end_edge"]
    assert end + 3 < len(rec), f"{label}: trace too short"
    falls = []
    rises = []
    for n in range(F0 + 1, end + 3):
        if rec[n - 1][0] == 1 and rec[n][0] == 0:
            falls.append(n)
        if rec[n - 1][0] == 0 and rec[n][0] == 1:
            rises.append(n)
    assert falls == [f[0] for f in sm["frames"]], f"{label}: poll frame starts {falls} exp {[f[0] for f in sm['frames']]}"
    assert rises == [f[1] for f in sm["frames"]], f"{label}: poll frame ends {rises} exp {[f[1] for f in sm['frames']]}"
    for i, (fs, fe) in enumerate(sm["frames"]):
        pfb = std_frame(div, 0, setup, hold, opl[i], n=1)
        check_frame(env, fs, pfb.exp, seq=4, label=f"{label} poll frame {i}")
    if label == "timeout pwait":
        print("DBG F0", F0, "end", end, "len", len(rec), "end_kind", sm["end"])
        for e in range(F0 - 1, min(len(rec), end + 3)):
            print("DBG", e, "cs", rec[e][0], "paddr", hex(rec[e][4]), "st", hex(rec[e][5]), "model", sm["seq"].get(e))
        print("DBG checked", sum(1 for e in sm["seq"] if rec[e][4] == STATUS), "of", len(sm["seq"]))
    for e, (sq, tx) in sm["seq"].items():
        if rec[e][4] == STATUS:
            s = rec[e][5]
            assert ((s >> 4) & 7) == sq, f"{label}: edge {e} SEQ {(s >> 4) & 7} exp {sq}"
            assert (s & 1) == (1 if sq else 0), f"{label}: edge {e} BUSY"
            assert ((s >> 7) & 1) == tx, f"{label}: edge {e} TEXP"
    return sm


async def set_timebase(env, polltime):
    await env.write(CTRL, 0)
    await env.write(POLLTIME, polltime)
    X = await env.write(CTRL, 1)
    p = polltime & 0xFF
    base = X + 1 + p
    return lambda e: e >= base and (e - base) % (p + 1) == 0


async def poll_op(env, label, polltime, interval, bit, popc=0x05, popc2=None, div=0, setup=0,
                  hold=0, desel=0, op=0xD8, al=0, addr=0, dummy=0, m1=None, prev_stat=0, expect=None):
    tick = await set_timebase(env, polltime)
    await cfg(env, div, 0, setup, hold, desel, 0)
    await env.write(ADDR, addr)
    await env.write(LEN, 0)
    await env.write(POLLCFG, popc | (bit << 8) | (interval << 16))
    W = await env.write(CMD, cmdw(op, al, dummy, poll=1))
    if popc2 is not None or m1 is not None:
        await env.wait_rise()
        rises = 1
        if popc2 is not None:
            await env.wait_cs(0)
            await env.write(POLLCFG, popc2 | (bit << 8) | (interval << 16))
        if m1 is not None:
            while rises < 1 + m1:
                await env.wait_rise()
                rises += 1
            env.mon.miso_fn = lambda m: 0
    await env.wait_idle()
    await env.cycles(1)
    opl = [popc] + [popc if popc2 is None else popc2] * 400
    c0 = W + 1
    cfb = std_frame(div, 0, setup, hold, op, al, addr, dummy)
    timeout = (polltime >> 16) & 0xFFFF
    tosel = (polltime >> 8) & 1
    sm = poll_check(env, c0, cfb, div, setup, hold, desel, opl, interval, timeout, tosel, bit, tick, label)
    evals = sm["evals"]
    stat = evals[-1][1] if evals else prev_stat
    ps = await env.peek(POLLSTAT)
    exp_ps = stat | (len(evals) << 8) | (sm["tc"] << 16)
    assert ps == exp_ps, f"{label}: POLLSTAT {hex(ps)} exp {hex(exp_ps)}"
    st = await env.peek(STATUS)
    texp = 1 if (timeout != 0 and sm["tc"] == 0) else 0
    assert ((st >> 7) & 1) == texp, f"{label}: TEXP"
    assert (st & 0x7F) == 0, f"{label}: STATUS after {hex(st)}"
    ris = await env.peek(RIS)
    assert (ris & 0xD) == (1 if sm["end"] == "D" else 4), f"{label}: RIS {hex(ris)} end {sm['end']}"
    await env.write(RIS, 0xD)
    if expect is not None:
        assert (sm["end"], len(evals)) == expect, f"{label}: outcome {(sm['end'], len(evals))}"
    return stat


# ---------------------------------------------------------------------------


@cocotb.test()
async def test_reset_values(dut):
    env = await mk(dut)
    await env.cycles(2)
    assert int(dut.PREADY.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    exp = {CTRL: 0, STATUS: 0x05000000, CLKDIV: 3, CSTIME: 0x30101, CMD: 0, ADDR: 0, LEN: 0,
           REMAIN: 0, TXDATA: 0, RXDATA: 0, FIFOCTL: 0, ERRSTAT: 0, POLLCFG: 0x100005,
           POLLTIME: 0xF, POLLSTAT: 0, WRENOP: 6, IE: 0, RIS: 0x10, MIS: 0, 0x4C: 0, 0x50: 0,
           0x100: 0, 0xFFC: 0}
    for a, v in exp.items():
        got = await env.peek(a)
        assert got == v, f"reset value at {hex(a)}: {hex(got)} exp {hex(v)}"
    assert await env.peek(0xABCDE007) == 0x05000000
    assert await env.peek(0x0000100E) == 0x30101
    assert await env.read(CSTIME) == 0x30101
    assert await env.read(STATUS) == 0x05000000
    assert await env.peek(ERRSTAT) == 0
    v = await env.read(RXDATA)
    assert v == 0
    assert await env.peek(ERRSTAT) == 0x8
    assert await env.peek(RIS) == 0x12
    for n in range(1, len(env.mon.rec)):
        r = env.mon.rec[n]
        assert r[0] == 1 and r[1] == 0 and r[2] == 0 and r[3] == 0


@cocotb.test()
async def test_async_reset(dut):
    env = await mk(dut)
    await cfg(env, div=2, setup=15, hold=0, desel=0, cpol=1)
    await env.write(CLKDIV, 0x2AB)
    await env.write(IE, 0x10)
    await env.write(CMD, cmdw(0x9F))
    await env.cycles(2)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 1
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = CLKDIV
    await Timer(1, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PRDATA.value) == 3
    dut.PADDR.value = STATUS
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x05000000
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    assert int(dut.PRDATA.value) == 0x05000000
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.IRQ.value) == 0
    dut.PRESETn.value = 1
    await env.cycles(2)
    assert await env.peek(CTRL) == 0
    assert await env.peek(IE) == 0
    assert await env.peek(CLKDIV) == 3
    assert await env.peek(CMD) == 0
    assert await env.peek(RIS) == 0x10
    assert int(dut.sck_o.value) == 0


@cocotb.test()
async def test_registers(dut):
    env = await mk(dut)
    rng = random.Random(42)
    await env.write(CMD, 0x1FFFF)
    assert await env.peek(CMD) == 0
    assert await env.peek(ERRSTAT) == 0x2
    assert await env.peek(STATUS) == 0x05000000
    await env.write(ERRSTAT, 0x1)
    assert await env.peek(ERRSTAT) == 0x2
    await env.write(ERRSTAT, 0xFFFFFFFF)
    assert await env.peek(ERRSTAT) == 0
    rw = [(CLKDIV, 0x3FF), (CSTIME, 0x00FF0F0F), (ADDR, 0xFFFFFFFF), (LEN, 0xFFFF),
          (FIFOCTL, 0x000F0F0F), (POLLCFG, 0x00FF07FF), (POLLTIME, 0xFFFF01FF), (WRENOP, 0xFF),
          (IE, 0x3F)]
    for (a, m) in rw:
        await env.write(a, 0xFFFFFFFF)
        got = await env.read(a)
        assert got == m, f"reg {hex(a)} all-ones readback {hex(got)}"
        for _ in range(3):
            v = rng.getrandbits(32)
            await env.write(a, v)
            got = await env.peek(a)
            assert got == (v & m), f"reg {hex(a)} wrote {hex(v)} read {hex(got)}"
        await env.write(a, 0)
        assert await env.peek(a) == 0
    await env.write(0xFFFFF017, 0x12345678)
    assert await env.peek(ADDR) == 0x12345678
    await env.write(0x00001018, 0xABCD)
    assert await env.peek(LEN) == 0xABCD
    for a in (STATUS, REMAIN, POLLSTAT, MIS, RXDATA, 0x4C, 0x80, 0xFFC, RIS, ERRSTAT):
        await env.write(a, 0xFFFFFFFF)
    assert await env.peek(STATUS) == 0x05000000
    assert await env.peek(REMAIN) == 0
    assert await env.peek(POLLSTAT) == 0
    assert await env.peek(RIS) == 0x10
    assert await env.peek(ERRSTAT) == 0
    assert await env.peek(0x4C) == 0
    assert await env.peek(0xFFC) == 0
    assert await env.peek(ADDR) == 0x12345678
    assert await env.peek(CLKDIV) == 0
    assert await env.peek(WRENOP) == 0
    await env.write(IE, 0x3F)
    assert await env.peek(MIS) == 0x10
    await env.write(IE, 0x2F)
    assert await env.peek(MIS) == 0
    await env.write(IE, 0)
    X = await env.write(CTRL, 0x707)
    assert await env.peek(CTRL) == 7
    st = await env.peek(STATUS)
    assert st == 0x05000000, hex(st)
    assert await env.peek(RIS) == 0x10
    rec = env.mon.rec
    assert rec[X][1] == 0 and rec[X + 1][1] == 1
    await env.write(CTRL, 0x0F8)
    assert await env.peek(CTRL) == 0
    for _ in range(4):
        v = rng.getrandbits(32) & ~0x700
        await env.write(CTRL, v)
        assert await env.peek(CTRL) == (v & 7)
    await env.write(CTRL, 0)


@cocotb.test()
async def test_fifo_flags(dut):
    env = await mk(dut)
    rng = random.Random(3)
    bits = [rng.randint(0, 1) for _ in range(1009)]
    env.mon.miso_fn = lambda m: bits[m % 1009]
    await env.write(FIFOCTL, 3)
    for i in range(8):
        await env.write(TXDATA, 0xA0 + i)
        s = await env.peek(STATUS)
        lvl = i + 1
        assert ((s >> 16) & 0xF) == lvl
        assert ((s >> 24) & 1) == 0
        assert ((s >> 25) & 1) == (1 if lvl == 8 else 0)
        assert ((s >> 26) & 1) == 1 and ((s >> 27) & 1) == 0
        r = await env.peek(RIS)
        assert ((r >> 4) & 1) == (1 if lvl <= 3 else 0), f"TXLVL irq at level {lvl}"
    assert await env.peek(TXDATA) == 0
    await env.write(TXDATA, 0x55)
    s = await env.peek(STATUS)
    assert ((s >> 16) & 0xF) == 8
    assert await env.peek(ERRSTAT) == 0x4
    assert (await env.peek(RIS)) & 2
    await env.write(ERRSTAT, 0x3B)
    assert await env.peek(ERRSTAT) == 0x4
    await env.write(ERRSTAT, 0x04)
    assert await env.peek(ERRSTAT) == 0
    assert ((await env.peek(RIS)) & 2) == 0
    await env.write(CTRL, 0x200)
    s = await env.peek(STATUS)
    assert s == 0x05000000, hex(s)
    assert await env.peek(CTRL) == 0
    assert (await env.peek(RIS)) & 0x10
    await env.write(FIFOCTL, 0)
    d8 = [0x3C, 0x81, 0xFF, 0x00, 0x5A, 0xA5, 0x96, 0x69]
    await run_op(env, dict(div=0, op=0x02, dirw=1, n=8, data=d8), "tx8")
    d6 = [0x12, 0x34, 0x56, 0x78, 0x9A, 0xBC]
    await run_op(env, dict(div=0, setup=1, op=0x32, al=1, addr=0x3456, dirw=1, n=6, data=d6), "tx6 wrap")
    await env.write(FIFOCTL, 4 << 8)
    _, _, _, _, rxe = await run_op(env, dict(div=0, op=0x03, n=5), "rx5", keep_rx=True)
    s = await env.peek(STATUS)
    assert ((s >> 20) & 0xF) == 5 and ((s >> 26) & 1) == 0
    assert (await env.peek(RIS)) & 0x20
    assert await env.peek(RXDATA) == rxe[0]
    await env.write(CTRL, 0x401)
    s = await env.peek(STATUS)
    assert ((s >> 20) & 0xF) == 0 and ((s >> 26) & 1) == 1
    assert ((await env.peek(RIS)) & 0x20) == 0
    assert await env.peek(RXDATA) == 0
    _, _, _, _, rxe = await run_op(env, dict(div=0, op=0x0B, n=8), "rx8", keep_rx=True)
    s = await env.peek(STATUS)
    assert ((s >> 20) & 0xF) == 8 and ((s >> 27) & 1) == 1
    for j in range(8):
        v = await env.read(RXDATA)
        assert v == rxe[j]
        r = await env.peek(RIS)
        assert ((r >> 5) & 1) == (1 if (7 - j) > 4 else 0)
    assert await env.peek(ERRSTAT) == 0
    await run_op(env, dict(div=0, op=0x0B, n=6), "rx6 wrap")


@cocotb.test()
async def test_irq_and_errors(dut):
    env = await mk(dut)
    rec = env.mon.rec
    W = await env.write(IE, 0x10)
    await env.cycles(2)
    assert rec[W][3] == 0 and rec[W + 1][3] == 1
    W2 = await env.write(IE, 0x02)
    await env.cycles(2)
    assert rec[W2][3] == 1 and rec[W2 + 1][3] == 0
    v = await env.read(RXDATA)
    R = env.last
    assert v == 0
    await env.cycles(2)
    assert rec[R][3] == 0 and rec[R + 1][3] == 1
    assert await env.peek(ERRSTAT) == 0x8
    assert await env.peek(RIS) == 0x12
    assert await env.peek(MIS) == 0x02
    await env.write(RIS, 0x3F)
    assert await env.peek(RIS) == 0x12
    C = await env.write(ERRSTAT, 0x8)
    await env.cycles(2)
    assert rec[C][3] == 1 and rec[C + 1][3] == 0
    assert await env.peek(RIS) == 0x10
    assert await env.peek(MIS) == 0
    await env.write(IE, 0)


@cocotb.test()
async def test_frames(dut):
    env = await mk(dut)
    rng = random.Random(1234)
    bits = [rng.randint(0, 1) for _ in range(4093)]
    env.mon.miso_fn = lambda m: bits[m % 4093]
    cfgs = [
        dict(div=0, setup=0, hold=0, desel=0, cpol=0, op=0x9F),
        dict(div=1, sdly=1, setup=2, hold=3, desel=2, cpol=1, op=0x03, al=1, addr=0xA5C31E7B, n=3),
        dict(div=2, sdly=2, setup=1, hold=0, desel=5, op=0x0B, al=2, addr=0x81234567, dummy=5, n=2),
        dict(div=0, setup=3, hold=2, cpol=1, op=0x02, al=1, addr=0x00FF00, dirw=1, n=3, data=[0x5A, 0xC3, 0x81]),
        dict(div=1, setup=0, hold=1, desel=1, op=0xA7, al=3, addr=0xFFFFFFFF, dummy=1, dirw=1, n=1, data=[0x3C]),
        dict(div=0, sdly=3, setup=15, hold=15, desel=255, op=0x6B, dummy=15, n=2),
        dict(div=130, cpol=1, op=0x81),
        dict(div=0, sdly=3, op=0x3B, al=2, addr=0x13579BDF, n=4),
        dict(div=3, sdly=1, setup=4, hold=4, desel=3, op=0xEB, al=1, addr=0x123456, dummy=3, n=1),
        dict(div=0, setup=0, hold=0, op=0x12, al=2, addr=0xFEDCBA98, dummy=2, dirw=1, n=2, data=[0xE1, 0x1E]),
        dict(div=0, setup=0, hold=0, op=0x06, dirw=1, n=0),
        dict(div=1, setup=2, hold=0, op=0x05, al=3, dummy=0, n=1),
    ]
    for i, c in enumerate(cfgs):
        await run_op(env, c, f"frame cfg {i}")


@cocotb.test()
async def test_rx_sample_delay(dut):
    env = await mk(dut)
    rng = random.Random(77)
    bits = [rng.randint(0, 1) for _ in range(5003)]
    env.mon.miso_fn = lambda m: bits[m % 5003]
    i = 0
    for k in range(4):
        for div in (0, 1, 2):
            await run_op(env, dict(div=div, sdly=k, setup=i % 3, hold=(i + 1) % 3, cpol=i & 1,
                                   op=rng.randrange(256), al=i % 3, addr=rng.getrandbits(32), n=3),
                         f"sdly {k} div {div}")
            i += 1


@cocotb.test()
async def test_cpol(dut):
    env = await mk(dut)
    rec = env.mon.rec
    await cfg(env, div=1, setup=10, hold=5, desel=0, cpol=0)
    W = await env.write(CMD, cmdw(0x5A))
    X = await env.write(CTRL, 3)
    await env.wait_idle()
    fb = std_frame(1, 0, 10, 5, 0x5A)
    c0 = W + 1
    F = c0 + fb.end()
    assert X < F
    check_frame(env, c0, fb.exp, seq=2, label="cpol change in frame")
    assert rec[F][1] == 0 and rec[F + 1][1] == 1
    Y = await env.write(CTRL, 1)
    await env.cycles(2)
    assert rec[Y][1] == 1 and rec[Y + 1][1] == 0
    await env.write(RIS, 0xD)
    await run_op(env, dict(div=0, cpol=1, op=0xC3, al=1, addr=0x5A5A5A, n=1), "mode3")
    await run_op(env, dict(div=2, cpol=1, setup=1, hold=1, op=0x02, dirw=1, n=2, data=[0x81, 0x7E]), "mode3 write")


@cocotb.test()
async def test_txstart_and_tx_wait(dut):
    env = await mk(dut)
    rec = env.mon.rec
    await cfg(env, div=0, setup=0, hold=1, desel=0)
    await env.write(FIFOCTL, 3 << 16)
    await env.write(LEN, 4)
    W = await env.write(CMD, cmdw(0x02, dirw=1))
    await env.cycles(10)
    await env.write(TXDATA, 0x11)
    await env.write(TXDATA, 0x22)
    await env.cycles(5)
    st = await env.peek(STATUS)
    assert (st & 0x7FF) == 0x21, hex(st)
    P3 = await env.write(TXDATA, 0x33)
    T = await env.wait_status(lambda s: ((s >> 8) & 7) == 4, what="TXWAIT")
    await env.cycles(3)
    P4 = await env.write(TXDATA, 0x44)
    await env.wait_idle()
    for n in range(W, P3 + 1):
        assert rec[n][0] == 1, f"cs fell early at {n}"
    c0 = P3 + 1
    fb = FB().init(0, 0)
    fb.setup_seg(0)
    fb.bits(b8(0x02), 0)
    fb.byte(b8(0x11))
    fb.byte(b8(0x22))
    fb.byte(b8(0x33))
    Tx = c0 + len(fb.exp)
    assert T == Tx, f"TXWAIT at {T} exp {Tx}"
    fb.wait(P4 - Tx + 1, 4, 3)
    fb.byte(b8(0x44))
    fb.hold(1)
    evs = [(c0 + b, -1) for b in fb.bs] + [(P4, 1)]
    check_frame(env, c0, fb.exp, seq=2, lv=[(16, 3, evs)], label="txstart/txwait")
    assert await env.peek(ERRSTAT) == 0
    assert await env.peek(REMAIN) == 0
    assert ((await env.peek(RIS)) & 0xD) == 1
    await env.write(RIS, 0xD)
    await env.write(FIFOCTL, 8 << 16)
    await run_op(env, dict(div=0, op=0x03, n=1), "read ignores TXSTART")
    await run_op(env, dict(div=0, op=0x06, dirw=1, n=0), "len0 write ignores TXSTART")
    await env.write(FIFOCTL, 0)


@cocotb.test()
async def test_rx_wait(dut):
    env = await mk(dut)
    rng = random.Random(11)
    bits = [rng.randint(0, 1) for _ in range(1013)]
    env.mon.miso_fn = lambda m: bits[m % 1013]
    await cfg(env, div=0, setup=0, hold=0, desel=0)
    await env.write(FIFOCTL, 7 << 8)
    await env.write(LEN, 10)
    W = await env.write(CMD, cmdw(0x03))
    T9 = await env.wait_status(lambda s: ((s >> 8) & 7) == 5, what="RXWAIT")
    r = await env.peek(RIS)
    assert r & 0x20
    v1 = await env.read(RXDATA)
    P = env.last
    T10 = await env.wait_status(lambda s: ((s >> 8) & 7) == 5, what="RXWAIT 2")
    v2 = await env.read(RXDATA)
    P2 = env.last
    await env.wait_idle()
    c0 = W + 1
    fb = FB().init(0, 0)
    fb.setup_seg(0)
    fb.bits(b8(0x03), 0)
    for _ in range(9):
        fb.byte([0] * 8)
    assert T9 == c0 + len(fb.exp)
    fb.wait(P - T9 + 1, 5, 3)
    fb.byte([0] * 8)
    assert T10 == c0 + len(fb.exp)
    fb.wait(P2 - T10 + 1, 5, 3)
    fb.hold(0)
    pushes = [c0 + fb.be[j] for j in range(8)] + [P + 1, P2 + 1]
    evs = [(p, 1) for p in pushes] + [(P, -1), (P2, -1)]
    check_frame(env, c0, fb.exp, seq=2, lv=[(20, 0, evs)], label="rx wait")
    rxb = env.rx_series()
    exp = [rxb[p] for p in pushes]
    assert v1 == exp[0] and v2 == exp[1]
    for j in range(2, 10):
        v = await env.read(RXDATA)
        assert v == exp[j], f"rx byte {j}"
    assert await env.peek(ERRSTAT) == 0
    assert await env.peek(REMAIN) == 0
    assert ((await env.peek(RIS)) & 0xD) == 1


@cocotb.test()
async def test_nostall_errors(dut):
    env = await mk(dut)
    rec = env.mon.rec
    rng = random.Random(5)
    bits = [rng.randint(0, 1) for _ in range(997)]
    env.mon.miso_fn = lambda m: bits[m % 997]
    # TX underflow
    await cfg(env, div=1, setup=1, hold=2, desel=0, nostall=1)
    await env.write(LEN, 2)
    await env.write(TXDATA, 0xA6)
    W = await env.write(CMD, cmdw(0x02, dirw=1))
    c0 = W + 1
    fb = FB().init(1, 0)
    fb.setup_seg(1)
    fb.bits(b8(0x02), 0)
    fb.byte(b8(0xA6))
    T = c0 + len(fb.exp)
    fb.wait(1, 4, 3)
    fb.hold(2)
    F = c0 + fb.end()
    await env.write_at(T, ERRSTAT, 0x10)
    await env.write_at(F + 1, RIS, 0x08)
    await env.wait_idle()
    check_frame(env, c0, fb.exp, seq=2, lv=[(16, 1, [(c0 + fb.bs[0], -1)])], label="txundr")
    assert rec[T][4] == STATUS
    assert ((rec[T][5] >> 3) & 1) == 1
    assert await env.peek(ERRSTAT) == 0x10
    assert await env.peek(REMAIN) == 1
    assert ((await env.peek(RIS)) & 0xD) == 0x8
    await env.write(ERRSTAT, 0x3F)
    await env.write(RIS, 0xD)
    # RX overflow
    await cfg(env, div=0, setup=0, hold=1, desel=0, nostall=1)
    await env.write(LEN, 10)
    W = await env.write(CMD, cmdw(0x03))
    await env.wait_idle()
    c0 = W + 1
    fb = FB().init(0, 0)
    fb.setup_seg(0)
    fb.bits(b8(0x03), 0)
    for _ in range(9):
        fb.byte([0] * 8)
    fb.wait(1, 5, 3)
    fb.hold(1)
    pushes = [c0 + fb.be[j] for j in range(8)]
    check_frame(env, c0, fb.exp, seq=2, lv=[(20, 0, [(p, 1) for p in pushes])], label="rxovr")
    assert await env.peek(ERRSTAT) == 0x20
    assert await env.peek(REMAIN) == 2
    assert ((await env.peek(RIS)) & 0xD) == 0x8
    rxb = env.rx_series()
    for j in range(8):
        v = await env.read(RXDATA)
        assert v == rxb[pushes[j]], f"rxovr byte {j}"
    await env.write(ERRSTAT, 0x3F)
    await env.write(RIS, 0xD)
    # NOSTALL switched on while waiting
    await cfg(env, div=0, setup=0, hold=0, desel=0, nostall=0)
    await env.write(LEN, 2)
    await env.write(TXDATA, 0x5C)
    W = await env.write(CMD, cmdw(0x02, dirw=1))
    T = await env.wait_status(lambda s: ((s >> 8) & 7) == 4, what="TXWAIT")
    await env.cycles(2)
    assert await env.peek(ERRSTAT) == 0
    N = await env.write(CTRL, 1 | 4)
    await env.wait_idle()
    c0 = W + 1
    fb = FB().init(0, 0)
    fb.setup_seg(0)
    fb.bits(b8(0x02), 0)
    fb.byte(b8(0x5C))
    assert T == c0 + len(fb.exp)
    fb.wait(N + 1 - T + 1, 4, 3)
    fb.hold(0)
    check_frame(env, c0, fb.exp, seq=2, label="nostall switch")
    assert await env.peek(ERRSTAT) == 0x10
    assert await env.peek(REMAIN) == 1
    assert ((await env.peek(RIS)) & 0xD) == 0x8


@cocotb.test()
async def test_same_edge(dut):
    env = await mk(dut)
    rng = random.Random(9)
    bits = [rng.randint(0, 1) for _ in range(991)]
    env.mon.miso_fn = lambda m: bits[m % 991]
    # TX flush on the fetch edge
    await cfg(env, div=1, setup=1, hold=1, desel=0, nostall=1)
    await env.write(LEN, 2)
    await env.write(TXDATA, 0xC5)
    await env.write(TXDATA, 0x3A)
    W = await env.write(CMD, cmdw(0x02, dirw=1))
    c0 = W + 1
    fb = FB().init(1, 0)
    fb.setup_seg(1)
    fb.bits(b8(0x02), 0)
    fb.byte(b8(0xC5))
    fb.wait(1, 4, 3)
    fb.hold(1)
    Fe = c0 + fb.bs[0]
    await env.write_at(Fe, CTRL, 1 | 4 | 0x200)
    await env.wait_idle()
    check_frame(env, c0, fb.exp, seq=2, lv=[(16, 2, [(Fe, -2)])], label="txflush at fetch")
    assert await env.peek(ERRSTAT) == 0x10
    assert await env.peek(REMAIN) == 1
    assert ((await env.peek(RIS)) & 0xD) == 0x8
    await env.write(ERRSTAT, 0x3F)
    await env.write(RIS, 0xD)
    # TX overflow on the pop edge
    await cfg(env, div=0, setup=0, hold=0, desel=0, nostall=0)
    data = [0x10 + i * 0x11 for i in range(8)]
    for b in data:
        await env.write(TXDATA, b)
    await env.write(LEN, 1)
    W = await env.write(CMD, cmdw(0x02, dirw=1))
    c0 = W + 1
    fb = std_frame(0, 0, 0, 0, 0x02, dirw=1, n=1, data=data)
    Fe = c0 + fb.bs[0]
    await env.write_at(Fe, TXDATA, 0x77)
    await env.wait_idle()
    check_frame(env, c0, fb.exp, seq=2, lv=[(16, 8, [(Fe, -1)])], label="txovf at pop")
    assert await env.peek(ERRSTAT) == 0x4
    s = await env.peek(STATUS)
    assert ((s >> 16) & 0xF) == 7
    await env.write(ERRSTAT, 0x4)
    await env.write(RIS, 0xD)
    await env.write(LEN, 7)
    W = await env.write(CMD, cmdw(0x02, dirw=1))
    await env.wait_idle()
    fb = std_frame(0, 0, 0, 0, 0x02, dirw=1, n=7, data=data[1:])
    check_frame(env, W + 1, fb.exp, seq=2, lv=[(16, 7, [(W + 1 + b, -1) for b in fb.bs])], label="remaining tx")
    await env.write(RIS, 0xD)
    # RX underflow on the push edge
    await env.write(LEN, 1)
    W = await env.write(CMD, cmdw(0x03))
    c0 = W + 1
    fb = std_frame(0, 0, 0, 0, 0x03, n=1)
    P0 = c0 + fb.be[0]
    v = await env.read_at(P0, RXDATA)
    assert v == 0
    await env.wait_idle()
    check_frame(env, c0, fb.exp, seq=2, lv=[(20, 0, [(P0, 1)])], label="rxunf at push")
    assert await env.peek(ERRSTAT) == 0x8
    rxb = env.rx_series()
    assert await env.read(RXDATA) == rxb[P0]
    await env.write(ERRSTAT, 0x8)
    await env.write(RIS, 0xD)
    # RX flush on the push edge
    await env.write(LEN, 2)
    W = await env.write(CMD, cmdw(0x03))
    c0 = W + 1
    fb = std_frame(0, 0, 0, 0, 0x03, n=2)
    P0 = c0 + fb.be[0]
    P1 = c0 + fb.be[1]
    await env.write_at(P0, CTRL, 1 | 0x400)
    await env.wait_idle()
    check_frame(env, c0, fb.exp, seq=2, lv=[(20, 0, [(P1, 1)])], label="rxflush at push")
    assert await env.peek(REMAIN) == 0
    assert await env.peek(ERRSTAT) == 0
    assert ((await env.peek(RIS)) & 0xD) == 1
    rxb = env.rx_series()
    assert await env.read(RXDATA) == rxb[P1]
    s = await env.peek(STATUS)
    assert ((s >> 20) & 0xF) == 0


@cocotb.test()
async def test_cmd_reject(dut):
    env = await mk(dut)
    rec = env.mon.rec
    env.mon.miso_fn = lambda m: (m * 7 // 3) & 1
    await cfg(env, div=3, setup=0, hold=0, desel=4)
    await env.write(CTRL, 0)
    await env.write(CMD, 0x1234)
    assert await env.peek(CMD) == 0
    assert await env.peek(ERRSTAT) == 2
    s = await env.peek(STATUS)
    assert (s & 0x7F) == 0
    await env.write(ERRSTAT, 2)
    assert await env.peek(ERRSTAT) == 0
    await env.write(CTRL, 1)
    await env.write(LEN, 2)
    cw = cmdw(0x03)
    W = await env.write(CMD, cw)
    fb = std_frame(3, 0, 0, 0, 0x03, n=2)
    c0 = W + 1
    F = c0 + fb.end()
    await env.write(CMD, cmdw(0x55))
    assert await env.peek(ERRSTAT) == 1
    await env.write(CTRL, 0)
    await env.write(CMD, cmdw(0x66))
    assert await env.read(ERRSTAT) == 3
    assert await env.peek(CMD) == cw
    await env.write(CTRL, 1)
    await env.write(ERRSTAT, 3)
    assert await env.peek(ERRSTAT) == 0
    await env.write_at(F, CMD, cmdw(0x77))
    cw2 = cmdw(0x88)
    W2 = await env.write(CMD, cw2)
    assert W2 == F + 3
    await env.wait_idle()
    check_frame(env, c0, fb.exp, seq=2, label="op1")
    assert rec[F][4] == STATUS and ((rec[F][5] >> 2) & 1) == 1 and (rec[F][5] & 1) == 0
    s = rec[F + 3][5]
    assert rec[F + 3][4] == STATUS
    assert (s & 1) == 1 and ((s >> 4) & 7) == 2 and ((s >> 2) & 1) == 1 and ((s >> 8) & 7) == 0
    s = rec[F + 4][5]
    assert rec[F + 4][4] == STATUS
    assert ((s >> 2) & 1) == 0 and ((s >> 8) & 7) == 0 and ((s >> 1) & 1) == 0
    fb2 = std_frame(3, 0, 0, 0, 0x88, n=2)
    check_frame(env, F + 5, fb2.exp, seq=2, label="op2 after desel")
    assert await env.peek(CMD) == cw2
    assert await env.peek(ERRSTAT) == 1
    rxb = env.rx_series()
    exp = [rxb[c0 + e] for e in fb.be] + [rxb[F + 5 + e] for e in fb2.be]
    for j in range(4):
        assert await env.read(RXDATA) == exp[j]


@cocotb.test()
async def test_done_irq_timing(dut):
    env = await mk(dut)
    rec = env.mon.rec
    await cfg(env, div=0, setup=0, hold=0, desel=0)
    await env.write(IE, 0x01)
    env.park = RIS
    W = await env.write(CMD, cmdw(0xAB))
    fb = std_frame(0, 0, 0, 0, 0xAB)
    F = W + 1 + fb.end()
    await env.wait_until_n(F + 4)
    await env.cycles(2)
    check_frame(env, W + 1, fb.exp, label="done timing frame")
    assert rec[F][4] == RIS and rec[F + 1][4] == RIS
    assert (rec[F][5] & 1) == 0 and (rec[F + 1][5] & 1) == 1
    assert rec[F + 1][3] == 0 and rec[F + 2][3] == 1
    C = await env.write(RIS, 1)
    await env.cycles(2)
    assert (rec[C][5] & 1) == 0
    assert rec[C][3] == 1 and rec[C + 1][3] == 0
    W2 = await env.write(CMD, cmdw(0xCD))
    F2 = W2 + 1 + fb.end()
    await env.write_at(F2 + 1, RIS, 1)
    await env.cycles(3)
    assert (await env.peek(RIS)) & 1
    assert await env.peek(MIS) == 1
    assert int(dut.IRQ.value) == 1
    env.park = STATUS
    await env.write(IE, 0)


@cocotb.test()
async def test_abort(dut):
    env = await mk(dut)
    rec = env.mon.rec
    env.mon.miso_fn = lambda m: (m // 3) & 1
    # abort while idle does nothing
    await cfg(env, div=0, setup=0, hold=0, desel=0)
    X = await env.write(CTRL, 0x101)
    await env.cycles(3)
    assert rec[X][5] == 0x05000000 and rec[X + 1][5] == 0x05000000
    assert await env.peek(RIS) == 0x10
    assert await env.peek(CTRL) == 1
    await run_op(env, dict(op=0x9F), "after idle abort")
    # abort in SETUP
    await cfg(env, div=0, setup=15, hold=2, desel=0, cpol=1)
    await env.write(LEN, 5)
    W = await env.write(CMD, cmdw(0x03))
    A = await env.write(CTRL, 0x103)
    await env.wait_idle()
    c0 = W + 1
    fb = FB().init(0, 1)
    fb.wait(A - c0 + 1, 1, 0)
    fb.hold(2)
    F = c0 + fb.end()
    check_frame(env, c0, fb.exp, seq=2, label="abort in setup")
    assert rec[A][4] == STATUS and ((rec[A][5] >> 3) & 1) == 1
    if rec[F][4] == STATUS:
        assert (rec[F][5] & 0x7F) == 0
    assert ((await env.peek(RIS)) & 0xD) == 0x8
    assert await env.peek(REMAIN) == 5
    s = await env.peek(STATUS)
    assert ((s >> 20) & 0xF) == 0 and ((s >> 3) & 1) == 0
    await env.write(RIS, 0xD)
    # abort mid-bit (twice: inside a bit and exactly on a bit end)
    for variant in range(2):
        await cfg(env, div=3, setup=0, hold=1, desel=0, cpol=0)
        await env.write(ADDR, 0xABCDEF)
        await env.write(LEN, 2)
        W = await env.write(CMD, cmdw(0x03, al=1))
        c0 = W + 1
        full = std_frame(3, 0, 0, 1, 0x03, al=1, addr=0xABCDEF, n=2)
        if variant == 0:
            Ae = W + 50
        else:
            Ae = None
            for i in range(60, len(full.exp)):
                if full.exp[i - 1][3] == 3 and full.exp[i][3] == 2:
                    Ae = c0 + i
                    break
        A = await env.write_at(Ae, CTRL, 0x101)
        await env.wait_idle()
        texp = truncate_abort(full.exp, c0, A, 1, 0)
        check_frame(env, c0, texp, seq=2, label=f"abort mid-bit {variant}")
        assert ((await env.peek(RIS)) & 0xD) == 0x8
        assert await env.peek(REMAIN) == 2
        await env.write(RIS, 0xD)
    # abort during HOLD: frame complete, but ends ABORTED
    await cfg(env, div=0, setup=0, hold=3, desel=0)
    await env.write(LEN, 0)
    W = await env.write(CMD, cmdw(0x42))
    fb = std_frame(0, 0, 0, 3, 0x42)
    F = W + 1 + fb.end()
    await env.write_at(F - 1, CTRL, 0x101)
    await env.wait_idle()
    check_frame(env, W + 1, fb.exp, seq=2, label="abort in hold")
    assert rec[F - 1][4] == STATUS and ((rec[F - 1][5] >> 3) & 1) == 1
    assert ((await env.peek(RIS)) & 0xD) == 0x8
    await env.write(RIS, 0xD)
    # abort on the frame-end edge: ends DONE
    W = await env.write(CMD, cmdw(0x43))
    fb = std_frame(0, 0, 0, 3, 0x43)
    F = W + 1 + fb.end()
    await env.write_at(F, CTRL, 0x101)
    await env.wait_idle()
    check_frame(env, W + 1, fb.exp, seq=2, label="abort on frame end")
    assert rec[F][4] == STATUS and (rec[F][5] & 0x7F) == 0
    assert (rec[F + 1][5] & 0x7F) == 0
    assert ((await env.peek(RIS)) & 0xD) == 0x1
    await env.write(RIS, 0xD)
    # abort while waiting for TXSTART: no frame, RIS/IRQ timing
    await env.write(FIFOCTL, 1 << 16)
    await env.write(IE, 0x08)
    await env.write(LEN, 1)
    W = await env.write(CMD, cmdw(0x02, dirw=1))
    await env.cycles(5)
    s = await env.peek(STATUS)
    assert (s & 0x7F) == 0x21
    env.park = RIS
    A = await env.write(CTRL, 0x101)
    await env.cycles(8)
    assert rec[A][4] == RIS and ((rec[A][5] >> 3) & 1) == 0
    assert ((rec[A + 1][5] >> 3) & 1) == 0 and ((rec[A + 2][5] >> 3) & 1) == 1
    assert rec[A + 2][3] == 0 and rec[A + 3][3] == 1
    env.park = STATUS
    s = await env.peek(STATUS)
    assert (s & 0x7F) == 0
    for n in range(W, len(rec)):
        assert rec[n][0] == 1
    await env.write(IE, 0)
    await env.write(FIFOCTL, 0)
    await env.write(RIS, 0xD)


@cocotb.test()
async def test_wren(dut):
    env = await mk(dut)
    rec = env.mon.rec
    await cfg(env, div=1, setup=2, hold=1, desel=3, cpol=1)
    await env.write(WRENOP, 0x50)
    await env.write(ADDR, 0xC0FFEE12)
    await env.write(LEN, 2)
    await env.write(TXDATA, 0x9A)
    await env.write(TXDATA, 0x65)
    cw = cmdw(0x32, al=2, dummy=3, dirw=1, wren=1)
    W = await env.write(CMD, cw)
    await env.wait_idle()
    c0 = W + 1
    fw = std_frame(1, 1, 2, 1, 0x50)
    F1 = c0 + fw.end()
    s = rec[W][5]
    assert ((s >> 4) & 7) == 1 and (s & 1) == 1
    check_frame(env, c0, fw.exp, seq=1, label="wren frame")
    c1 = F1 + 4
    for n in range(F1, c1):
        assert rec[n][0] == 1
        if rec[n][4] == STATUS:
            assert ((rec[n][5] >> 4) & 7) == 2 and ((rec[n][5] >> 8) & 7) == 0
    fc = std_frame(1, 1, 2, 1, 0x32, al=2, addr=0xC0FFEE12, dummy=3, dirw=1, n=2, data=[0x9A, 0x65])
    check_frame(env, c1, fc.exp, seq=2, lv=[(16, 2, [(c1 + b, -1) for b in fc.bs])], label="cmd after wren")
    assert await env.peek(CMD) == cw
    assert ((await env.peek(RIS)) & 0xD) == 1
    await env.write(RIS, 0xD)
    # WREN with TXSTART not met for the command frame
    await env.write(FIFOCTL, 1 << 16)
    await cfg(env, div=0, setup=0, hold=0, desel=0)
    await env.write(LEN, 1)
    W = await env.write(CMD, cmdw(0x02, dirw=1, wren=1))
    c0 = W + 1
    fw = std_frame(0, 0, 0, 0, 0x50)
    F1 = c0 + fw.end()
    await env.wait_until_n(F1 + 10)
    P = await env.write(TXDATA, 0xE7)
    await env.wait_idle()
    check_frame(env, c0, fw.exp, seq=1, label="wren 2")
    for n in range(F1, P + 1):
        assert rec[n][0] == 1
        if rec[n][4] == STATUS:
            assert ((rec[n][5] >> 4) & 7) == 2 and ((rec[n][5] >> 8) & 7) == 0
    fc = std_frame(0, 0, 0, 0, 0x02, dirw=1, n=1, data=[0xE7])
    check_frame(env, P + 1, fc.exp, seq=2, label="cmd after txstart")
    await env.write(FIFOCTL, 0)
    await env.write(RIS, 0xD)
    # abort in the deselect gap after WREN frame
    await cfg(env, div=0, setup=0, hold=0, desel=30)
    W = await env.write(CMD, cmdw(0x20, wren=1))
    F1 = await env.wait_rise()
    A = await env.write(CTRL, 0x101)
    await env.cycles(40)
    assert rec[A][4] == STATUS and ((rec[A][5] >> 4) & 7) == 2 and ((rec[A][5] >> 3) & 1) == 1
    assert rec[A + 1][4] == STATUS and (rec[A + 1][5] & 0x7B) == 0
    for n in range(F1, len(rec)):
        assert rec[n][0] == 1
    assert ((await env.peek(RIS)) & 0xD) == 0x8
    await env.write(RIS, 0xD)
    await env.wait_idle()
    # abort inside the WREN frame
    await cfg(env, div=2, setup=0, hold=1, desel=0)
    W = await env.write(CMD, cmdw(0x20, wren=1))
    c0 = W + 1
    fw = std_frame(2, 0, 0, 1, 0x50)
    A = await env.write_at(W + 20, CTRL, 0x101)
    await env.wait_idle()
    await env.cycles(10)
    texp = truncate_abort(fw.exp, c0, A, 1, 0)
    check_frame(env, c0, texp, seq=1, label="abort in wren frame")
    for n in range(c0 + len(texp) - 1, len(rec)):
        assert rec[n][0] == 1
    assert ((await env.peek(RIS)) & 0xD) == 0x8


@cocotb.test()
async def test_poll_basic(dut):
    env = await mk(dut)
    env.mon.miso_fn = lambda m: 1
    st = await poll_op(env, "poll basic", polltime=0, interval=12, bit=0, popc=0x05, popc2=0x9F,
                       div=0, setup=1, hold=1, desel=3, op=0x20, al=1, addr=0x123456, dummy=2,
                       m1=1, prev_stat=0, expect=("D", 2))
    env.mon.miso_fn = lambda m: 1
    st = await poll_op(env, "poll desel", polltime=0, interval=0, bit=5, popc=0x70, div=1,
                       setup=0, hold=0, desel=6, op=0xC7, m1=2, prev_stat=st, expect=("D", 3))
    env.mon.miso_fn = lambda m: 1
    await poll_op(env, "poll presc", polltime=3, interval=4, bit=1, popc=0x35, div=0,
                  setup=2, hold=2, desel=1, op=0x60, m1=1, prev_stat=st, expect=("D", 2))


@cocotb.test()
async def test_poll_timeouts(dut):
    env = await mk(dut)
    env.mon.miso_fn = lambda m: 1
    st = await poll_op(env, "timeout pwait", polltime=(4 << 16), interval=10, bit=0,
                       op=0xD8, prev_stat=0, expect=("T", 0))
    await run_op(env, dict(op=0x9F), "after timeout")
    s = await env.peek(STATUS)
    assert ((s >> 7) & 1) == 1, "TEXP must persist"
    assert await env.peek(POLLSTAT) == st
    env.mon.miso_fn = lambda m: 0
    st = await poll_op(env, "not armed", polltime=0, interval=0, bit=2, op=0xD9,
                       prev_stat=st, expect=("D", 1))
    env.mon.miso_fn = lambda m: 1
    st = await poll_op(env, "tosel1", polltime=(2 << 16) | (1 << 8), interval=1, bit=7,
                       op=0xDA, prev_stat=st, expect=("T", 2))
    st = await poll_op(env, "presc timeout", polltime=(7 << 16) | 2, interval=2, bit=3,
                       op=0xDB, prev_stat=st)
    st = await poll_op(env, "presc long", polltime=(40 << 16) | 1, interval=5, bit=6,
                       hold=1, desel=2, op=0xDC, prev_stat=st)
    await poll_op(env, "tosel1 presc", polltime=(3 << 16) | (1 << 8) | 1, interval=3, bit=4,
                  op=0xDD, prev_stat=st, expect=("T", 3))


@cocotb.test()
async def test_poll_abort(dut):
    env = await mk(dut)
    rec = env.mon.rec
    env.mon.miso_fn = lambda m: 1
    await set_timebase(env, 0)
    await cfg(env, div=0, setup=0, hold=0, desel=0)
    await env.write(POLLCFG, 0x05 | (50 << 16))
    W = await env.write(CMD, cmdw(0x11, poll=1))
    fb = std_frame(0, 0, 0, 0, 0x11)
    c0 = W + 1
    F0 = c0 + fb.end()
    A = await env.write_at(F0 + 5, CTRL, 0x101)
    await env.wait_idle()
    check_frame(env, c0, fb.exp, seq=2, label="poll abort cmd")
    assert rec[A][4] == STATUS
    assert ((rec[A][5] >> 4) & 7) == 3 and ((rec[A][5] >> 3) & 1) == 1
    assert rec[A + 1][4] == STATUS and (rec[A + 1][5] & 0x7F) == 0
    for n in range(F0, len(rec)):
        assert rec[n][0] == 1
    assert ((await env.peek(RIS)) & 0xD) == 0x8
    assert await env.peek(POLLSTAT) == 0
    await env.write(RIS, 0xD)
    # abort during a poll frame, TOSEL=1
    await set_timebase(env, (5 << 16) | (1 << 8))
    await cfg(env, div=0, setup=0, hold=0, desel=0)
    await env.write(POLLCFG, 0x05 | (2 << 8))
    await env.write(CMD, cmdw(0x12, poll=1))
    await env.wait_rise()
    F1 = await env.wait_rise()
    await env.wait_cs(0)
    await env.cycles(4)
    await env.write(CTRL, 0x101)
    await env.wait_idle()
    rxb = env.rx_series()
    stat = rxb[F1]
    assert stat == 0xFF
    assert await env.peek(POLLSTAT) == (stat | (1 << 8) | (4 << 16))
    assert ((await env.peek(RIS)) & 0xD) == 0x8
    s = await env.peek(STATUS)
    assert (s & 0xFF) == 0
