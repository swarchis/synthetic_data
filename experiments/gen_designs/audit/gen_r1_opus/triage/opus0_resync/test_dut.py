
import cocotb as _c
from cocotb.triggers import RisingEdge as _RE, ReadOnly as _RO
from cocotb.utils import get_sim_time as _gst
def _dbg_get(dut, name):
    h = dut
    for part in name.split('.'):
        h = getattr(h, part)
    return str(h.value)
async def _dbg_trace(dut, names, n):
    prev = None
    for _ in range(n):
        await _RE(dut.PCLK); await _RO()
        cur = tuple(_dbg_get(dut, x) for x in names)
        if cur != prev:
            dut._log.info("DBG edge@%s " % _gst('ns') + " ".join("%s=%s" % (a, b) for a, b in zip(names, cur)))
        prev = cur

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

RBR = 0x00
THR = 0x00
DLL = 0x00
IER = 0x04
DLM = 0x04
IIR = 0x08
FCR = 0x08
LCR = 0x0C
MCR = 0x10
LSR = 0x14
MSR = 0x18
SCR = 0x1C
TFL = 0x20
RFL = 0x24
GLF = 0x28
RTO = 0x2C
USR = 0x30
DLF = 0x34
CTL = 0x38
ADR = 0x3C


def bitval(v):
    s = str(v)
    if s == "1":
        return 1
    if s == "0":
        return 0
    return -1


class Env:
    def __init__(self, dut):
        self.dut = dut
        self.edge = 0
        self.txd = []
        self.irq = []
        self.pready_bad = 0
        self.sched = [(0, 0, 0)]
        self.dll = 0
        self.dlm = 0
        self.dlf = 0
        self.last = 0

    def tx(self, k):
        return self.txd[k - 1]

    def irq_after(self, k):
        return self.irq[k - 1]


async def edge_counter(env):
    dut = env.dut
    while True:
        await RisingEdge(dut.PCLK)
        env.edge += 1
        await ReadOnly()
        env.txd.append(bitval(dut.txd_o.value))
        env.irq.append(bitval(dut.IRQ.value))
        if bitval(dut.PREADY.value) != 1:
            env.pready_bad += 1


async def start(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    env = Env(dut)
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    cocotb.start_soon(edge_counter(env))
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    return env


async def wr(env, addr, data):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    env.last = env.edge
    return env.edge


async def rd(env, addr):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    v = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    env.last = env.edge
    return v


async def expect(env, addr, val, msg=""):
    v = await rd(env, addr)
    assert v == val, f"{msg} read {hex(addr)}: got {hex(v)} expected {hex(val)}"
    return v


async def peek(env, addr):
    env.dut.PADDR.value = addr
    await ReadOnly()
    return int(env.dut.PRDATA.value)


async def cyc(env, n):
    for _ in range(n):
        await FallingEdge(env.dut.PCLK)


async def wait_peek(env, addr, mask, val, limit=20000):
    for _ in range(limit):
        await FallingEdge(env.dut.PCLK)
        v = await peek(env, addr)
        if (v & mask) == val:
            return v
    assert False, f"timeout waiting on {hex(addr)} mask {hex(mask)} == {hex(val)}"


async def wdiv(env, addr, v):
    e = await wr(env, addr, v)
    if addr == DLF:
        env.dlf = v & 15
    elif addr == DLM:
        env.dlm = v & 0xFF
    else:
        env.dll = v & 0xFF
    env.sched.append((e, (env.dlm << 8) | env.dll, env.dlf))
    return e


async def set_baud(env, d, f=0, lcr=0x03):
    await wr(env, LCR, 0x80 | lcr)
    await wdiv(env, DLF, f)
    await wdiv(env, DLM, (d >> 8) & 0xFF)
    await wdiv(env, DLL, d & 0xFF)
    await wr(env, LCR, lcr)


def tick_edges(env, upto):
    sched = env.sched
    j = 0
    D = 0
    F = 0
    cnt = 0
    A = 0
    out = []
    for edge in range(1, upto + 1):
        while j < len(sched) and sched[j][0] < edge:
            D = sched[j][1]
            F = sched[j][2]
            j += 1
        if D == 0:
            cnt = 0
            A = 0
        elif cnt == 0:
            cnt = D
        elif cnt == 1:
            out.append(edge)
            s = A + F
            A = s & 15
            cnt = D + 1 if s >= 16 else D
        else:
            cnt -= 1
    return out


def first_tick(tk, e):
    for i, t in enumerate(tk):
        if t >= e:
            return i
    raise AssertionError("no baud tick found")


def parity(data, w, lcr):
    if lcr & 0x20:
        return 0 if (lcr & 0x10) else 1
    x = bin(data & ((1 << w) - 1)).count("1") & 1
    return x if (lcr & 0x10) else 1 - x


def stop_ticks(lcr):
    if not (lcr & 0x04):
        return 16
    if (lcr & 3) == 0:
        return 24
    return 32


def tx_changes(tk, i, frames):
    ch = []
    for kind, data, lcr in frames:
        w = (lcr & 3) + 5
        p = (lcr >> 3) & 1
        s = stop_ticks(lcr)
        ch.append((tk[i], 0))
        if kind == "d":
            for k in range(1, w + 1):
                ch.append((tk[i + 16 * k], (data >> (k - 1)) & 1))
            if p:
                ch.append((tk[i + 16 * (w + 1)], parity(data, w, lcr)))
            ch.append((tk[i + 16 * (w + 1 + p)], 1))
            i += 16 * (w + 1 + p) + s
        else:
            ch.append((tk[i + 16 * (w + 1 + p) + s], 1))
            i += 16 * (w + 1 + p) + s + 32
    return ch, tk[i]


def check_tx(env, changes, e_from, e_to, bc=()):
    changes = sorted(changes)
    cur = 1
    idx = 0
    assert e_to <= env.edge
    for k in range(e_from, e_to + 1):
        while idx < len(changes) and changes[idx][0] <= k:
            cur = changes[idx][1]
            idx += 1
        exp = cur
        for a, b in bc:
            if a <= k < b:
                exp = 0
        got = env.tx(k)
        assert got == exp, f"txd after edge {k}: got {got} exp {exp} (window {e_from}..{e_to})"


def rx_levels(data, w, par=None, stop=1, flips=()):
    bits = [0] + [(data >> i) & 1 for i in range(w)]
    if par is not None:
        bits.append(par)
    bits.append(stop)
    lv = []
    for b in bits:
        lv += [b] * 16
    for i in flips:
        lv[i] ^= 1
    return lv


async def drive(env, levels):
    for v in levels:
        await FallingEdge(env.dut.PCLK)
        env.dut.rxd_i.value = v


async def wait_temt(env, limit=20000):
    await wait_peek(env, LSR, 0x40, 0x40, limit)


async def lb_send(env, lcr, data):
    await wr(env, LCR, lcr)
    await wr(env, THR, data)
    await wait_temt(env)
    await cyc(env, 12)


async def lb_send_many(env, vals):
    for v in vals:
        await wr(env, THR, v)
    await wait_temt(env, 30000)
    await cyc(env, 12)


# ---------------------------------------------------------------- tests


@cocotb.test()
async def test_reset_values(dut):
    env = await start(dut)
    assert bitval(dut.txd_o.value) == 1
    assert bitval(dut.IRQ.value) == 0
    assert bitval(dut.PREADY.value) == 1
    exp = [(RBR, 0), (IER, 0), (IIR, 0x01), (LCR, 0), (MCR, 0), (LSR, 0x60), (MSR, 0),
           (SCR, 0), (TFL, 0), (RFL, 0), (GLF, 0), (RTO, 4), (USR, 0x10), (DLF, 0),
           (CTL, 0), (ADR, 0), (0x40, 0), (0x44, 0), (0x100, 0), (0x800, 0), (0xFFC, 0)]
    for a, v in exp:
        await FallingEdge(dut.PCLK)
        got = await peek(env, a)
        assert got == v, f"peek {hex(a)} {hex(got)} != {hex(v)}"
    for a, v in exp:
        await expect(env, a, v)
    await wr(env, LCR, 0x80)
    await expect(env, DLL, 0)
    await expect(env, DLM, 0)
    await expect(env, LCR, 0x80)
    await expect(env, IIR, 0x01)
    await cyc(env, 3)
    assert env.pready_bad == 0


@cocotb.test()
async def test_async_reset(dut):
    env = await start(dut)
    await wr(env, SCR, 0xA5)
    await wr(env, RTO, 9)
    await wr(env, LCR, 0x40)
    await wr(env, IER, 0x02)
    await cyc(env, 2)
    assert bitval(dut.txd_o.value) == 0
    assert bitval(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = SCR
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert bitval(dut.txd_o.value) == 1
    assert bitval(dut.IRQ.value) == 0
    assert int(dut.PRDATA.value) == 0
    for a, v in [(LSR, 0x60), (IIR, 0x01), (USR, 0x10), (RTO, 4), (LCR, 0), (IER, 0), (SCR, 0)]:
        dut.PADDR.value = a
        await Timer(1, "ns")
        assert int(dut.PRDATA.value) == v, f"in reset {hex(a)}"
    # write attempt during reset
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = SCR
    dut.PWDATA.value = 0xFF
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert bitval(dut.txd_o.value) == 1
    assert bitval(dut.IRQ.value) == 0
    dut.PRESETn.value = 1
    await expect(env, SCR, 0)
    await expect(env, RTO, 4)
    await expect(env, LCR, 0)
    await expect(env, IIR, 0x01)
    assert bitval(dut.txd_o.value) == 1


@cocotb.test()
async def test_register_rw(dut):
    env = await start(dut)
    for v in [0xA5, 0x5A, 0xFF, 0x00, 0x3C]:
        await wr(env, SCR, v)
        await expect(env, SCR, v)
    for w, r in [(0xFF, 0x8F), (0x70, 0x00), (0x85, 0x85), (0x0A, 0x0A), (0x00, 0x00)]:
        await wr(env, IER, w)
        await expect(env, IER, r)
    await wr(env, LCR, 0x7F)
    await expect(env, LCR, 0x7F)
    await wr(env, LCR, 0x00)
    await expect(env, LCR, 0x00)
    for w, r in [(0xFF, 0x1F), (0xE0, 0x00), (0x0A, 0x0A), (0x00, 0x00)]:
        await wr(env, MCR, w)
        await expect(env, MCR, r)
    for reg in [GLF, RTO, DLF]:
        for w, r in [(0xFF, 0x0F), (0xF5, 0x05), (0x30, 0x00), (0x07, 0x07)]:
            await wr(env, reg, w)
            await expect(env, reg, r)
    await wr(env, GLF, 0)
    await wr(env, DLF, 0)
    for v in [0xFF, 0x81, 0x00]:
        await wr(env, ADR, v)
        await expect(env, ADR, v)
    # divisor latches
    await wr(env, IER, 0x05)
    await wr(env, LCR, 0x80)
    await wr(env, DLL, 0x12)
    await wr(env, DLM, 0x34)
    await expect(env, DLL, 0x12)
    await expect(env, DLM, 0x34)
    await expect(env, LCR, 0x80)
    await wr(env, LCR, 0x00)
    await expect(env, RBR, 0x00)
    await expect(env, IER, 0x05)
    await wr(env, LCR, 0x80)
    await expect(env, DLM, 0x34)
    await wr(env, DLL, 0x00)
    await wr(env, DLM, 0x00)
    await expect(env, DLL, 0x00)
    await wr(env, LCR, 0x00)
    await expect(env, IER, 0x05)
    await wr(env, IER, 0x00)
    # read-only registers
    for a, v in [(LSR, 0x60), (MSR, 0x00), (TFL, 0x00), (RFL, 0x00), (USR, 0x10)]:
        await wr(env, a, 0xFF)
        await expect(env, a, v)
    # CTL with SBRK semantics (no baud ticks)
    for w, r in [(0x0B, 0x0B), (0x00, 0x00), (0x04, 0x04), (0x00, 0x04), (0xF3, 0x07), (0x08, 0x0C)]:
        await wr(env, CTL, w)
        await expect(env, CTL, r, f"CTL after write {hex(w)}")
    await expect(env, TFL, 0)
    assert bitval(dut.txd_o.value) == 1


@cocotb.test()
async def test_address_decode(dut):
    env = await start(dut)
    await wr(env, 0xABCDE01F, 0x5A)
    await expect(env, SCR, 0x5A)
    await expect(env, 0x1234501E, 0x5A)
    await expect(env, 0x0000101D, 0x5A)
    await wr(env, 0x41C, 0x77)
    await wr(env, 0x81C, 0x66)
    await expect(env, SCR, 0x5A)
    await expect(env, 0x41C, 0)
    await expect(env, 0x81C, 0)
    for a in [0x40, 0x7FC, 0xFFC, 0x80C, 0x438]:
        await wr(env, a, 0xFF)
    for a in [0x40, 0x7FC, 0xFFC, 0x80C, 0x438, 0x404]:
        await expect(env, a, 0)
    await expect(env, LCR, 0)
    await expect(env, CTL, 0)
    await expect(env, IER, 0)
    await expect(env, TFL, 0)
    await wr(env, SCR, 0xFFFFFF33)
    await expect(env, SCR, 0x33)
    await wr(env, 0xF000000F, 0x15)
    await expect(env, LCR, 0x15)
    await expect(env, 0x0000000E, 0x15)


@cocotb.test()
async def test_access_phases(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, MCR, 0x10)
    await wr(env, SCR, 0x21)
    await wr(env, THR, 0x5A)
    await wait_peek(env, RFL, 0x1F, 1, 2000)
    await cyc(env, 3)
    # PRDATA with PSEL=0
    await FallingEdge(dut.PCLK)
    assert (await peek(env, SCR)) == 0x21
    await FallingEdge(dut.PCLK)
    assert (await peek(env, RBR)) == 0x5A
    # setup-only read of RBR
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = RBR
    await cyc(env, 3)
    dut.PSEL.value = 0
    # PENABLE without PSEL
    dut.PENABLE.value = 1
    await cyc(env, 3)
    dut.PENABLE.value = 0
    await expect(env, RFL, 1)
    # setup-only write to SCR, PRDATA shows SCR
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = SCR
    dut.PWDATA.value = 0x99
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x21
    await cyc(env, 3)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await cyc(env, 3)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await expect(env, SCR, 0x21)
    await expect(env, TFL, 0)
    # DLAB=1 read at 0 doesn't pop
    await wr(env, LCR, 0x83)
    await expect(env, 0x00, 0x01)
    await wr(env, LCR, 0x03)
    await expect(env, RFL, 1)
    await expect(env, RBR, 0x5A)
    await expect(env, RFL, 0)
    await expect(env, RBR, 0x00)
    await expect(env, RFL, 0)


@cocotb.test()
async def test_tx_formats(dut):
    env = await start(dut)
    cfgs = [
        (0x03, 2, 3, [0x55, 0xA3]),
        (0x1B, 1, 5, [0x3C, 0x81]),
        (0x0A, 3, 0, [0x15, 0xFF]),
        (0x04, 2, 0, [0x1F, 0xEA]),
        (0x2D, 1, 7, [0x12, 0x3F]),
        (0x3E, 2, 1, [0x40, 0xFF]),
        (0x1C, 1, 0, [0x0B, 0x13]),
        (0x0F, 1, 15, [0x00, 0xFF]),
        (0x01, 4, 0, [0x2A, 0x15]),
        (0x12, 1, 2, [0x7F, 0x01]),
        (0x0C, 2, 11, [0x09, 0x16]),
    ]
    for lcr, d, f, vals in cfgs:
        await set_baud(env, d, f, lcr)
        e1 = await wr(env, THR, vals[0])
        await wr(env, THR, vals[1])
        await wait_temt(env)
        await cyc(env, 40)
        tk = tick_edges(env, env.edge)
        ch, end = tx_changes(tk, first_tick(tk, e1 + 1), [("d", vals[0], lcr), ("d", vals[1], lcr)])
        check_tx(env, ch, e1 - 2, end + 30)
        await expect(env, TFL, 0)
        await expect(env, LSR, 0x60)
        await expect(env, USR, 0x10)


@cocotb.test()
async def test_baud_exact(dut):
    env = await start(dut)
    await wr(env, LCR, 0x80)
    await wdiv(env, DLF, 5)
    await wdiv(env, DLL, 3)
    await wr(env, LCR, 0x04)
    e_a = await wr(env, THR, 0x13)
    await wait_temt(env)
    await cyc(env, 30)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, e_a + 1), [("d", 0x13, 0x04)])
    check_tx(env, ch, e_a - 2, end + 25)
    # mid-frame divisor changes
    await wr(env, LCR, 0x1F)
    e_b = await wr(env, THR, 0xA5)
    await cyc(env, 60)
    await wdiv(env, DLF, 9)
    await cyc(env, 100)
    await wr(env, LCR, 0x9F)
    await wdiv(env, DLL, 2)
    await wr(env, LCR, 0x1F)
    await wait_temt(env)
    await cyc(env, 30)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, e_b + 1), [("d", 0xA5, 0x1F)])
    check_tx(env, ch, e_b - 2, end + 25)
    # DLM in effect
    await wr(env, LCR, 0x80)
    await wdiv(env, DLM, 1)
    await wdiv(env, DLL, 0)
    await wr(env, LCR, 0x00)
    e_c = await wr(env, THR, 0x15)
    await cyc(env, 4700)
    await wr(env, LCR, 0x80)
    await wdiv(env, DLL, 1)
    await wdiv(env, DLM, 0)
    await wr(env, LCR, 0x00)
    await wait_temt(env)
    await cyc(env, 30)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, e_c + 1), [("d", 0x15, 0x00)])
    check_tx(env, ch, e_c - 2, end + 25)


@cocotb.test()
async def test_tx_zero_divisor(dut):
    env = await start(dut)
    await wr(env, THR, 0x42)
    e0 = env.edge
    await cyc(env, 200)
    await expect(env, TFL, 1)
    await expect(env, USR, 0x11)
    await expect(env, LSR, 0x00)
    for k in range(e0, env.edge + 1):
        assert env.tx(k) == 1
    await set_baud(env, 1, 0, 0x03)
    await wait_temt(env)
    await expect(env, TFL, 0)


@cocotb.test()
async def test_tx_lcr_capture(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    e1 = await wr(env, THR, 0xA5)
    await wr(env, THR, 0x3C)
    await wait_peek(env, USR, 0x02, 0x02)
    await wr(env, LCR, 0x0C)
    await wait_peek(env, TFL, 0x1F, 0)
    await cyc(env, 3)
    await wr(env, LCR, 0x1F)
    await wait_temt(env)
    await cyc(env, 30)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, e1 + 1), [("d", 0xA5, 0x03), ("d", 0x3C, 0x0C)])
    check_tx(env, ch, e1 - 2, end + 25)


@cocotb.test()
async def test_tx_break_control(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    eb1 = await wr(env, LCR, 0x43)
    assert bitval(dut.txd_o.value) == 0
    e1 = await wr(env, THR, 0x0F)
    await cyc(env, 60)
    eb2 = await wr(env, LCR, 0x03)
    await wait_temt(env)
    await cyc(env, 30)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, e1 + 1), [("d", 0x0F, 0x03)])
    check_tx(env, ch, eb1 - 3, end + 20, bc=[(eb1, eb2)])
    eb3 = await wr(env, LCR, 0x40)
    assert bitval(dut.txd_o.value) == 0
    await cyc(env, 5)
    eb4 = await wr(env, LCR, 0x00)
    assert bitval(dut.txd_o.value) == 1
    check_tx(env, [], eb3 - 2, eb4 + 1, bc=[(eb3, eb4)])


@cocotb.test()
async def test_tx_halt(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, CTL, 0x01)
    e_a = await wr(env, THR, 0x11)
    await wr(env, THR, 0x22)
    await cyc(env, 200)
    await expect(env, TFL, 2)
    await expect(env, USR, 0x11)
    await expect(env, LSR, 0x00)
    ec = await wr(env, CTL, 0x00)
    await wait_peek(env, USR, 0x02, 0x02)
    await cyc(env, 10)
    await expect(env, TFL, 1)
    await expect(env, LSR, 0x00)
    await expect(env, USR, 0x13)
    await wr(env, CTL, 0x01)
    await wait_peek(env, USR, 0x02, 0x00)
    await cyc(env, 300)
    await expect(env, TFL, 1)
    await expect(env, USR, 0x11)
    await expect(env, CTL, 0x01)
    ec2 = await wr(env, CTL, 0x00)
    await wait_peek(env, USR, 0x02, 0x02)
    await cyc(env, 5)
    await expect(env, LSR, 0x20)
    await expect(env, USR, 0x13)
    await wait_temt(env)
    await cyc(env, 30)
    tk = tick_edges(env, env.edge)
    ch1, end1 = tx_changes(tk, first_tick(tk, ec + 1), [("d", 0x11, 0x03)])
    assert end1 < ec2
    ch2, end2 = tx_changes(tk, first_tick(tk, ec2 + 1), [("d", 0x22, 0x03)])
    check_tx(env, ch1 + ch2, e_a, end2 + 20)


@cocotb.test()
async def test_tx_break_frames(dut):
    env = await start(dut)
    await set_baud(env, 1, 3, 0x03)
    e0 = env.edge
    await wr(env, CTL, 0x05)
    await expect(env, CTL, 0x05)
    await wr(env, THR, 0x55)
    await cyc(env, 100)
    await expect(env, CTL, 0x05)
    await expect(env, TFL, 1)
    ec = await wr(env, CTL, 0x00)
    await cyc(env, 40)
    await expect(env, CTL, 0x00)
    await expect(env, TFL, 1)
    await expect(env, USR, 0x13)
    await wait_temt(env)
    await cyc(env, 40)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, ec + 1), [("b", 0, 0x03), ("d", 0x55, 0x03)])
    check_tx(env, ch, e0, end + 30)
    # SBRK requested during a data frame with another char queued
    e1 = await wr(env, THR, 0x81)
    await wr(env, THR, 0x7E)
    await wait_peek(env, USR, 0x02, 0x02)
    await wr(env, CTL, 0x04)
    await expect(env, CTL, 0x04)
    await wait_temt(env)
    await cyc(env, 40)
    await expect(env, CTL, 0x00)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, e1 + 1),
                         [("d", 0x81, 0x03), ("b", 0, 0x03), ("d", 0x7E, 0x03)])
    check_tx(env, ch, e1 - 2, end + 30)
    # break with 5 bits, parity, 1.5 stop
    await set_baud(env, 2, 0, 0x0C)
    ec = await wr(env, CTL, 0x04)
    await wait_peek(env, USR, 0x02, 0x02)
    await wait_temt(env)
    await cyc(env, 40)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, ec + 1), [("b", 0, 0x0C)])
    check_tx(env, ch, ec - 2, end + 30)
    await expect(env, CTL, 0x00)
    await expect(env, TFL, 0)


@cocotb.test()
async def test_tx_fifo(dut):
    env = await start(dut)
    await wr(env, FCR, 0x01)
    await wr(env, CTL, 0x01)
    for i in range(17):
        await wr(env, THR, 0x30 + i)
        await expect(env, TFL, min(i + 1, 16))
    await expect(env, LSR, 0x00)
    await expect(env, IIR, 0xC1)
    await set_baud(env, 1, 0, 0x03)
    ec = await wr(env, CTL, 0x00)
    await wait_temt(env, 30000)
    await cyc(env, 30)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, ec + 1), [("d", 0x30 + i, 0x03) for i in range(16)])
    check_tx(env, ch, ec - 5, end + 20)
    # FIFOE=0: holding register replace
    await wr(env, FCR, 0x00)
    await expect(env, IIR, 0x01)
    await wr(env, CTL, 0x01)
    await wr(env, THR, 0x11)
    await wr(env, THR, 0x22)
    await expect(env, TFL, 1)
    await expect(env, LSR, 0x00)
    ec = await wr(env, CTL, 0x00)
    await wait_temt(env)
    await cyc(env, 30)
    tk = tick_edges(env, env.edge)
    ch, end = tx_changes(tk, first_tick(tk, ec + 1), [("d", 0x22, 0x03)])
    check_tx(env, ch, ec - 5, end + 20)
    await expect(env, TFL, 0)
    # FCR clearing rules
    await wr(env, CTL, 0x01)
    await wr(env, FCR, 0x01)
    for i in range(3):
        await wr(env, THR, i)
    await expect(env, TFL, 3)
    await wr(env, FCR, 0x00)
    await expect(env, TFL, 0)
    await wr(env, THR, 0x44)
    await expect(env, TFL, 1)
    await wr(env, FCR, 0x04)
    await expect(env, TFL, 1)
    await wr(env, FCR, 0x01)
    await expect(env, TFL, 0)
    await wr(env, THR, 1)
    await wr(env, THR, 2)
    await wr(env, FCR, 0x01)
    await expect(env, TFL, 2)
    await wr(env, FCR, 0x03)
    await expect(env, TFL, 2)
    await wr(env, FCR, 0x05)
    await expect(env, TFL, 0)
    await expect(env, IIR, 0xC1)
    await wr(env, FCR, 0x00)
    await expect(env, IIR, 0x01)


@cocotb.test()
async def test_rx_filter_timing(dut):
    env = await start(dut)
    rng = random.Random(7)
    for n in [0, 1, 2, 3, 4, 6, 9, 15]:
        await wr(env, GLF, n)
        await cyc(env, n + 6)
        pat = []
        for _ in range(25):
            pat += [0] * rng.randint(1, n + 3)
            pat += [1] * rng.randint(1, n + 3)
        pat += [1] * (n + 6)
        ff1 = 1
        S = 1
        F = 1
        C = 0
        for k, v in enumerate(pat):
            await FallingEdge(dut.PCLK)
            dut.rxd_i.value = v
            got = ((await peek(env, USR)) >> 4) & 1
            exp = F if n else S
            assert got == exp, f"GLF={n} step {k}: RXIN {got} expected {exp}"
            s_used = S
            if n == 0:
                F = s_used
                C = 0
            elif s_used == F:
                C = 0
            elif C >= n - 1:
                F = s_used
                C = 0
            else:
                C += 1
            S = ff1
            ff1 = v


@cocotb.test()
async def test_loopback_rxin(dut):
    env = await start(dut)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await cyc(env, 5)
    assert ((await peek(env, USR)) >> 4) & 1 == 0
    await wr(env, MCR, 0x10)
    assert ((await peek(env, USR)) >> 4) & 1 == 1
    await wr(env, LCR, 0x40)
    assert ((await peek(env, USR)) >> 4) & 1 == 0
    assert bitval(dut.txd_o.value) == 1
    await wr(env, LCR, 0x00)
    assert ((await peek(env, USR)) >> 4) & 1 == 1
    await wr(env, MCR, 0x00)
    assert ((await peek(env, USR)) >> 4) & 1 == 0
    await wr(env, LCR, 0x40)
    assert bitval(dut.txd_o.value) == 0
    await wr(env, MCR, 0x10)
    assert bitval(dut.txd_o.value) == 1


@cocotb.test()
async def test_loopback_formats(dut):
    env = await start(dut)
    rng = random.Random(11)
    await wr(env, MCR, 0x10)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    cfgs = [(0x00, 1, 0), (0x01, 1, 0), (0x02, 1, 0), (0x03, 1, 0), (0x0B, 1, 0),
            (0x1B, 2, 7), (0x2B, 1, 0), (0x3B, 1, 3), (0x07, 1, 0), (0x1C, 1, 0),
            (0x0E, 1, 9), (0x1D, 3, 0)]
    e0 = env.edge
    for lcr, d, f in cfgs:
        await set_baud(env, d, f, lcr)
        vals = [rng.randrange(256) for _ in range(3)]
        for v in vals:
            await wr(env, THR, v)
        await wait_temt(env)
        await cyc(env, 12)
        mask = (1 << ((lcr & 3) + 5)) - 1
        await expect(env, RFL, 3, f"lcr {hex(lcr)}")
        await expect(env, LSR, 0x61, f"lcr {hex(lcr)}")
        for v in vals:
            await expect(env, RBR, v & mask, f"lcr {hex(lcr)}")
        await expect(env, USR, 0x10)
        await expect(env, LSR, 0x60)
    for k in range(e0 + 1, env.edge + 1):
        assert env.tx(k) == 1


@cocotb.test()
async def test_rx_external_flags(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x1B)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    await wr(env, IER, 0x04)
    await drive(env, rx_levels(0x5A, 8, par=parity(0x5A, 8, 0x1B)) + [1] * 20)
    await expect(env, RFL, 1)
    await expect(env, LSR, 0x61)
    await expect(env, IIR, 0xC1)
    await drive(env, rx_levels(0x33, 8, par=1 - parity(0x33, 8, 0x1B)) + [1] * 20)
    await expect(env, RFL, 2)
    await expect(env, LSR, 0xE1)
    await expect(env, IIR, 0xC1)
    await drive(env, [0] * 180)
    v = await peek(env, USR)
    assert v == 0x09, f"USR in break wait {hex(v)}"
    await drive(env, [0] * 12 + [1] * 40)
    await expect(env, USR, 0x10)
    await expect(env, RFL, 3)
    await expect(env, LSR, 0xE1)
    await expect(env, IIR, 0xC1)
    await expect(env, RBR, 0x5A)
    await expect(env, IIR, 0xC6)
    assert bitval(dut.IRQ.value) == 1
    await expect(env, LSR, 0xE5)
    await expect(env, LSR, 0xE1)
    await expect(env, IIR, 0xC1)
    await expect(env, RBR, 0x33)
    await expect(env, RBR, 0x00)
    await expect(env, LSR, 0x78)
    await expect(env, LSR, 0x60)
    await expect(env, RBR, 0x00)
    await expect(env, RFL, 0)
    # FIFOE = 0: no RXFE
    await wr(env, FCR, 0x00)
    await drive(env, rx_levels(0x33, 8, par=1 - parity(0x33, 8, 0x1B)) + [1] * 20)
    await expect(env, IIR, 0x06)
    await expect(env, LSR, 0x65)
    await expect(env, RBR, 0x33)
    await expect(env, LSR, 0x60)


@cocotb.test()
async def test_rx_fe_parity_resync(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x1B)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    await drive(env, rx_levels(0x00, 8, par=1, stop=0) + [1] * 250)
    _c.start_soon(_dbg_trace(dut, ['PADDR', 'PSEL', 'PENABLE', 'PWRITE', 'PRDATA', 'rx_count', 'rx_nh', 'rx_nh_flags', 'ls_pe', 'ls_fe', 'lsr_rd', 'rbr_rd', 'rx_flag_or', 'rx_cv'], 400))
    await expect(env, RFL, 2)
    await expect(env, LSR, 0xED)
    await expect(env, LSR, 0xE1)
    await expect(env, RBR, 0x00)
    await expect(env, LSR, 0xE5)
    await expect(env, RBR, 0xFF)
    await expect(env, LSR, 0x64)
    await expect(env, LSR, 0x60)


@cocotb.test()
async def test_rx_resync_alignment(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    lv = rx_levels(0x81, 8, stop=0)
    for k in range(8):
        b = (0x5A >> k) & 1
        seg = [b] * 16
        for i in range(5):
            seg[i] = 1 - b
        lv += seg
    lv += [0] * 5 + [1] * 11 + [1] * 40
    await drive(env, lv)
    await expect(env, RFL, 2)
    await expect(env, USR, 0x10)
    await expect(env, LSR, 0xE9)
    await expect(env, LSR, 0xE1)
    await expect(env, RBR, 0x81)
    await expect(env, LSR, 0x61)
    await expect(env, RBR, 0x5A)
    await expect(env, USR, 0x10)
    await expect(env, LSR, 0x60)


@cocotb.test()
async def test_rx_noise(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    await wr(env, IER, 0x04)
    chars = [(0x96, [72]), (0x3C, []), (0xF0, [151]), (0x55, [8]), (0x0F, [23, 24]), (0xC3, [35])]
    for d, fl in chars:
        await drive(env, rx_levels(d, 8, flips=fl) + [1] * 30)
    await wr(env, LCR, 0x0B)
    await drive(env, rx_levels(0x11, 8, par=parity(0x11, 8, 0x0B), flips=[153]) + [1] * 30)
    await expect(env, RFL, 7)
    await expect(env, LSR, 0x61)
    await expect(env, IIR, 0xC1)
    await expect(env, USR, 0x90)
    await expect(env, USR, 0x10)
    await expect(env, RBR, 0x96)
    await expect(env, USR, 0x10)
    await expect(env, RBR, 0x3C)
    await expect(env, USR, 0x90)
    await expect(env, RBR, 0xF0)
    await expect(env, USR, 0x90)
    await expect(env, RBR, 0x55)
    await expect(env, USR, 0x90)
    await expect(env, RBR, 0x0E)
    await expect(env, USR, 0x10)
    await expect(env, RBR, 0xC3)
    await expect(env, USR, 0x90)
    await expect(env, RBR, 0x11)
    await expect(env, USR, 0x10)
    await expect(env, LSR, 0x60)


@cocotb.test()
async def test_rx_glitch_filter_function(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    fl = []
    for k in range(1, 9):
        fl += [16 * k + 6, 16 * k + 7, 16 * k + 8]
    await wr(env, GLF, 4)
    await cyc(env, 10)
    await drive(env, rx_levels(0xA5, 8, flips=fl) + [1] * 30)
    await expect(env, RFL, 1)
    await expect(env, USR, 0x10)
    await expect(env, LSR, 0x61)
    await expect(env, RBR, 0xA5)
    await wr(env, GLF, 0)
    await cyc(env, 5)
    await drive(env, rx_levels(0xA5, 8, flips=fl) + [1] * 30)
    await expect(env, RFL, 1)
    await expect(env, USR, 0x90)
    await expect(env, RBR, 0x5A)


@cocotb.test()
async def test_rx_lcr_capture(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    t = cocotb.start_soon(drive(env, rx_levels(0xC3, 8) + [1] * 30))
    await cyc(env, 40)
    await wr(env, LCR, 0x00)
    await t
    await drive(env, rx_levels(0x15, 5) + [1] * 30)
    await expect(env, RFL, 2)
    await expect(env, LSR, 0x61)
    await expect(env, RBR, 0xC3)
    await expect(env, RBR, 0x15)
    await expect(env, LSR, 0x60)


@cocotb.test()
async def test_overrun(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, MCR, 0x10)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    await wr(env, IER, 0x04)
    for i in range(17):
        await wr(env, THR, i)
    await wait_temt(env, 6000)
    await cyc(env, 12)
    await expect(env, RFL, 16)
    await expect(env, IIR, 0xC6)
    await expect(env, LSR, 0x63)
    await expect(env, LSR, 0x61)
    await expect(env, IIR, 0xC1)
    for i in range(16):
        await expect(env, RBR, i)
    await expect(env, RFL, 0)
    await expect(env, LSR, 0x60)
    await wr(env, FCR, 0x00)
    await lb_send(env, 0x03, 0xAB)
    await expect(env, RFL, 1)
    await expect(env, LSR, 0x61)
    await lb_send(env, 0x03, 0xCD)
    await expect(env, RFL, 1)
    await expect(env, LSR, 0x63)
    await expect(env, RBR, 0xCD)
    await expect(env, RFL, 0)
    await expect(env, LSR, 0x60)


@cocotb.test()
async def test_timeout_exact(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, MCR, 0x10)
    await wr(env, FCR, 0xC1)
    await wr(env, IER, 0x01)
    for idx, (lcr, rto, L) in enumerate([(0x03, 1, 160), (0x1F, 2, 384), (0x04, 3, 360)]):
        await wr(env, LCR, lcr)
        await wr(env, RTO, rto)
        await wr(env, THR, 0x40 + idx)
        prev = None
        c = None
        found = False
        for _ in range(L + 3000):
            await FallingEdge(dut.PCLK)
            v = await peek(env, USR)
            e = env.edge
            rb = (v >> 2) & 1
            if prev == 1 and rb == 0 and c is None:
                c = e
            prev = rb
            if (v >> 5) & 1:
                assert c is not None, "TOUT before character completed"
                assert e - c == L + 2, f"lcr {hex(lcr)} rto {rto}: TOUT at {e - c}, expected {L + 2}"
                found = True
                break
        assert found, "TOUT never set"
        await expect(env, IIR, 0xCC)
        assert bitval(dut.IRQ.value) == 1
        mask = (1 << ((lcr & 3) + 5)) - 1
        await expect(env, RBR, (0x40 + idx) & mask)
        v = await peek(env, USR)
        assert (v >> 5) & 1 == 0
        await expect(env, IIR, 0xC1)
    # TOUT persistence
    await wr(env, LCR, 0x03)
    await wr(env, RTO, 1)
    await lb_send(env, 0x03, 0x11)
    await wait_peek(env, USR, 0x20, 0x20, 1000)
    await lb_send(env, 0x03, 0x22)
    await expect(env, USR, 0x30)
    await wr(env, RTO, 0)
    await wr(env, LCR, 0x1F)
    await expect(env, USR, 0x30)
    await wr(env, LCR, 0x03)
    await expect(env, RBR, 0x11)
    await expect(env, USR, 0x10)
    await cyc(env, 600)
    await expect(env, USR, 0x10)
    await expect(env, RBR, 0x22)
    # FIFOE = 0: no timeout
    await wr(env, FCR, 0x00)
    await wr(env, RTO, 1)
    await lb_send(env, 0x03, 0x33)
    await cyc(env, 500)
    await expect(env, USR, 0x10)
    await expect(env, IIR, 0x04)
    await expect(env, RBR, 0x33)


@cocotb.test()
async def test_rda_trigger(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, MCR, 0x10)
    await wr(env, RTO, 0)
    await wr(env, FCR, 0x41)
    await wr(env, IER, 0x01)
    await lb_send_many(env, [1, 2, 3])
    await expect(env, IIR, 0xC1)
    assert bitval(dut.IRQ.value) == 0
    await lb_send_many(env, [4])
    await expect(env, IIR, 0xC4)
    assert bitval(dut.IRQ.value) == 1
    await expect(env, RBR, 1)
    await expect(env, IIR, 0xC1)
    assert bitval(dut.IRQ.value) == 0
    await wr(env, FCR, 0x81)
    await expect(env, RFL, 3)
    await lb_send_many(env, [5, 6, 7, 8])
    await expect(env, IIR, 0xC1)
    await lb_send_many(env, [9])
    await expect(env, IIR, 0xC4)
    await wr(env, FCR, 0xC1)
    await expect(env, IIR, 0xC1)
    await lb_send_many(env, [10, 11, 12, 13, 14])
    await expect(env, RFL, 13)
    await expect(env, IIR, 0xC1)
    await lb_send_many(env, [15])
    await expect(env, IIR, 0xC4)
    await expect(env, RFL, 14)
    await expect(env, RBR, 2)
    await expect(env, IIR, 0xC1)
    await wr(env, FCR, 0xC3)
    await expect(env, RFL, 0)
    await expect(env, LSR, 0x60)
    await wr(env, FCR, 0x00)
    await lb_send_many(env, [0x77])
    await expect(env, IIR, 0x04)
    await wr(env, FCR, 0x01)
    await expect(env, RFL, 0)
    await expect(env, IIR, 0xC1)


@cocotb.test()
async def test_irq_thre(dut):
    env = await start(dut)
    e = await wr(env, IER, 0x02)
    assert (await peek(env, IIR)) == 0x02
    await FallingEdge(dut.PCLK)
    assert env.irq_after(e) == 0
    assert env.irq_after(e + 1) == 1
    v = await rd(env, IIR)
    e2 = env.last
    assert v == 0x02
    assert (await peek(env, IIR)) == 0x01
    await FallingEdge(dut.PCLK)
    assert env.irq_after(e2) == 1
    assert env.irq_after(e2 + 1) == 0
    await wr(env, IER, 0x02)
    await expect(env, IIR, 0x02)
    await wr(env, THR, 0x11)
    await expect(env, IIR, 0x01)
    await wr(env, IER, 0x02)
    await expect(env, IIR, 0x01)
    await wr(env, FCR, 0x01)
    await expect(env, IIR, 0xC2)
    await wr(env, FCR, 0x00)
    await expect(env, IIR, 0x02)
    await expect(env, IIR, 0x01)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, THR, 0x33)
    assert (await peek(env, IIR)) == 0x01
    await cyc(env, 10)
    await expect(env, IIR, 0x02)
    await wr(env, IER, 0x00)
    await expect(env, IIR, 0x01)
    await cyc(env, 2)
    assert bitval(dut.IRQ.value) == 0


@cocotb.test()
async def test_interrupt_priority(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    await wr(env, MCR, 0x11)
    await wr(env, LCR, 0x43)
    await cyc(env, 250)
    await wr(env, LCR, 0x03)
    await cyc(env, 20)
    await expect(env, RFL, 1)
    await lb_send(env, 0x03, 0x41)
    await expect(env, RFL, 2)
    await wr(env, CTL, 0x03)
    await wr(env, THR, 0x99)
    await wr(env, LCR, 0x07)
    await expect(env, LCR, 0x03)
    await wr(env, FCR, 0x05)
    await expect(env, TFL, 0)
    await wr(env, IER, 0x0F)
    await expect(env, IIR, 0xC6)
    assert bitval(dut.IRQ.value) == 1
    await expect(env, LSR, 0xF9)
    await expect(env, IIR, 0xC4)
    await expect(env, RBR, 0x00)
    await expect(env, RBR, 0x41)
    await expect(env, IIR, 0xC2)
    await expect(env, IIR, 0xC0)
    await expect(env, MSR, 0x22)
    await expect(env, IIR, 0xC7)
    await expect(env, USR, 0x50)
    e = env.last
    await expect(env, IIR, 0xC1)
    assert env.irq_after(e) == 1
    assert env.irq_after(e + 1) == 0
    assert bitval(dut.IRQ.value) == 0


@cocotb.test()
async def test_ptime(dut):
    env = await start(dut)
    await wr(env, FCR, 0x11)
    await wr(env, IER, 0x82)
    await wr(env, CTL, 0x01)
    await expect(env, IIR, 0xC2)
    await expect(env, LSR, 0x40)
    await wr(env, THR, 1)
    await wr(env, THR, 2)
    await expect(env, IIR, 0xC2)
    await wr(env, THR, 3)
    await expect(env, IIR, 0xC1)
    await expect(env, LSR, 0x00)
    for i in range(13):
        await wr(env, THR, 4 + i)
    await expect(env, TFL, 16)
    await expect(env, LSR, 0x20)
    await expect(env, IIR, 0xC1)
    await wr(env, IER, 0x02)
    await expect(env, LSR, 0x00)
    await expect(env, IIR, 0xC1)
    await wr(env, IER, 0x82)
    await wr(env, FCR, 0x31)
    await expect(env, IIR, 0xC1)
    await wr(env, FCR, 0x00)
    await expect(env, IIR, 0x02)
    await expect(env, LSR, 0x60)
    await wr(env, FCR, 0x21)
    await expect(env, IIR, 0xC2)
    for i in range(10):
        await wr(env, THR, i)
    await expect(env, IIR, 0xC1)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, CTL, 0x00)
    await wait_peek(env, TFL, 0x1F, 5, 5000)
    await wr(env, CTL, 0x01)
    await expect(env, TFL, 5)
    await expect(env, IIR, 0xC1)
    await wr(env, CTL, 0x00)
    await wait_peek(env, TFL, 0x1F, 4, 5000)
    await wr(env, CTL, 0x01)
    await expect(env, TFL, 4)
    await expect(env, IIR, 0xC2)
    await expect(env, LSR, 0x00)


@cocotb.test()
async def test_msr_loopback(dut):
    env = await start(dut)
    await wr(env, MCR, 0x1F)
    assert (await peek(env, MSR)) == 0x00
    await FallingEdge(dut.PCLK)
    assert (await peek(env, MSR)) == 0xFB
    await expect(env, MSR, 0xFB)
    await expect(env, MSR, 0xF0)
    await expect(env, MCR, 0x1F)
    await wr(env, MCR, 0x1B)
    await cyc(env, 2)
    await expect(env, MSR, 0xB4)
    await expect(env, MSR, 0xB0)
    await wr(env, MCR, 0x0F)
    await cyc(env, 2)
    await expect(env, IIR, 0x01)
    await wr(env, IER, 0x08)
    await expect(env, IIR, 0x00)
    assert bitval(dut.IRQ.value) == 1
    await expect(env, MSR, 0x0B)
    await expect(env, IIR, 0x01)
    await expect(env, MSR, 0x00)
    await wr(env, MCR, 0x14)
    await cyc(env, 2)
    await expect(env, MSR, 0x40)
    await expect(env, IIR, 0x01)
    await wr(env, MCR, 0x10)
    await cyc(env, 2)
    await expect(env, MSR, 0x04)
    await expect(env, MSR, 0x00)


@cocotb.test()
async def test_lcr_protect(dut):
    env = await start(dut)
    await wr(env, LCR, 0x80)
    await wr(env, DLL, 0x01)
    await wr(env, LCR, 0x03)
    await wr(env, CTL, 0x01)
    await wr(env, THR, 0x55)
    await expect(env, TFL, 1)
    await wr(env, LCR, 0x83)
    await expect(env, LCR, 0x83)
    await wr(env, CTL, 0x03)
    await wr(env, DLL, 0x07)
    await expect(env, DLL, 0x01)
    await expect(env, TFL, 1)
    await expect(env, IIR, 0x07)
    assert bitval(dut.IRQ.value) == 1
    await expect(env, USR, 0x51)
    await expect(env, USR, 0x11)
    await expect(env, IIR, 0x01)
    await wr(env, DLM, 0x09)
    await expect(env, DLM, 0x00)
    await expect(env, USR, 0x51)
    await wr(env, DLF, 0x05)
    await expect(env, DLF, 0x00)
    await expect(env, USR, 0x51)
    await wr(env, LCR, 0x03)
    await expect(env, LCR, 0x83)
    await expect(env, USR, 0x51)
    await wr(env, SCR, 0x77)
    await expect(env, SCR, 0x77)
    await wr(env, ADR, 0x12)
    await expect(env, ADR, 0x12)
    await expect(env, USR, 0x11)
    await wr(env, CTL, 0x01)
    await wr(env, LCR, 0x03)
    await expect(env, LCR, 0x03)
    await expect(env, USR, 0x11)
    await wr(env, FCR, 0x01)
    await expect(env, TFL, 0)
    await wr(env, CTL, 0x03)
    await wr(env, LCR, 0x1B)
    await expect(env, LCR, 0x1B)
    await expect(env, USR, 0x10)
    await expect(env, IIR, 0xC1)


@cocotb.test()
async def test_address_detect_loopback(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x03)
    await wr(env, MCR, 0x10)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    await wr(env, ADR, 0x42)
    await wr(env, CTL, 0x08)
    A = 0x2B
    D = 0x3B
    await lb_send(env, D, 0x11)
    await expect(env, RFL, 0)
    await lb_send(env, A, 0x43)
    await expect(env, RFL, 0)
    assert (await rd(env, USR)) & 0x100 == 0
    await lb_send(env, A, 0x42)
    await expect(env, RFL, 1)
    assert (await rd(env, USR)) & 0x100 == 0x100
    await lb_send(env, D, 0x22)
    await expect(env, RFL, 2)
    await lb_send(env, 0x03, 0x33)
    await expect(env, RFL, 3)
    assert (await rd(env, USR)) & 0x100 == 0x100
    await lb_send(env, A, 0x40)
    await expect(env, RFL, 3)
    assert (await rd(env, USR)) & 0x100 == 0
    await lb_send(env, D, 0x44)
    await expect(env, RFL, 3)
    await wr(env, CTL, 0x00)
    await lb_send(env, D, 0x55)
    await lb_send(env, A, 0x66)
    await expect(env, RFL, 5)
    assert (await rd(env, USR)) & 0x100 == 0
    await wr(env, CTL, 0x08)
    assert (await rd(env, USR)) & 0x100 == 0
    await lb_send(env, A, 0x42)
    await expect(env, RFL, 6)
    await wr(env, CTL, 0x00)
    await expect(env, USR, 0x110)
    await wr(env, ADR, 0xC2)
    await wr(env, CTL, 0x08)
    await expect(env, USR, 0x110)
    await lb_send(env, 0x2A, 0xC2)
    await expect(env, RFL, 6)
    await expect(env, USR, 0x010)
    await expect(env, LSR, 0x61)
    for v in [0x42, 0x22, 0x33, 0x55, 0x66, 0x42]:
        await expect(env, RBR, v)
    await expect(env, LSR, 0x60)


@cocotb.test()
async def test_address_detect_pe_mask(dut):
    env = await start(dut)
    await set_baud(env, 1, 0, 0x1B)
    await wr(env, FCR, 0x01)
    await wr(env, RTO, 0)
    await wr(env, ADR, 0x00)
    await wr(env, CTL, 0x08)
    await drive(env, rx_levels(0x00, 8, par=1) + [1] * 30)
    await expect(env, RFL, 1)
    await expect(env, LSR, 0x61)
    await expect(env, USR, 0x110)
    await expect(env, RBR, 0x00)
    await drive(env, rx_levels(0x01, 8, par=0) + [1] * 30)
    await expect(env, RFL, 1)
    await expect(env, LSR, 0x61)
    await expect(env, RBR, 0x01)
    await wr(env, CTL, 0x00)
    await drive(env, rx_levels(0x00, 8, par=1) + [1] * 30)
    await expect(env, RFL, 1)
    await expect(env, LSR, 0xE5)
    await expect(env, RBR, 0x00)
    await expect(env, LSR, 0x60)
