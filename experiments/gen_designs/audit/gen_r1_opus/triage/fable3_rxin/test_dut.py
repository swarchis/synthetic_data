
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
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

CLK_NS = 10

RBR = 0x00
THR = 0x00
IER = 0x04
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

RESET_VALS = [
    (0x00, 0), (0x04, 0), (0x08, 1), (0x0C, 0), (0x10, 0), (0x14, 0x60), (0x18, 0), (0x1C, 0),
    (0x20, 0), (0x24, 0), (0x28, 0), (0x2C, 4), (0x30, 0x10), (0x34, 0), (0x38, 0), (0x3C, 0),
    (0x40, 0), (0x44, 0), (0x80, 0), (0x100, 0), (0x414, 0), (0x82C, 0), (0xFFC, 0),
]

ALL_LCR = [w | s | p for p in (0x00, 0x08, 0x18, 0x28, 0x38) for s in (0, 4) for w in range(4)]


def eq(got, exp, what=""):
    assert got == exp, f"{what}: got {got:#x}, expected {exp:#x}"


def wlen(lcr):
    return 5 + (lcr & 3)


def par(data, lcr):
    w = wlen(lcr)
    x = 0
    for i in range(w):
        x ^= (data >> i) & 1
    if lcr & 0x20:
        return 0 if (lcr & 0x10) else 1
    return x if (lcr & 0x10) else 1 - x


def nstop(lcr):
    if not (lcr & 4):
        return 16
    return 24 if (lcr & 3) == 0 else 32


def frame(data, lcr, parity=None, stop=1, stop_ticks=16):
    w = wlen(lcr)
    bits = [0] + [(data >> i) & 1 for i in range(w)]
    if lcr & 8:
        bits.append(par(data, lcr) if parity is None else parity)
    t = []
    for b in bits:
        t += [b] * 16
    t += [stop] * stop_ticks
    return t


def txframe(data, lcr):
    return frame(data, lcr, stop_ticks=nstop(lcr))


def expand(t, div):
    return [b for b in t for _ in range(div)]


async def reset_dut(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await ClockCycles(dut.PCLK, 2)


async def wr(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def rd(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, "ns")
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    """Look at a register without a transfer (PRDATA is combinational)."""
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def xfer(dut, sel, en, write, addr, data=0):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = sel
    dut.PENABLE.value = en
    dut.PWRITE.value = write
    dut.PADDR.value = addr
    dut.PWDATA.value = data


async def setup(dut, div=1, lcr=3, dlf=0, fcr=None):
    await reset_dut(dut)
    await wr(dut, LCR, 0x80)
    await wr(dut, 0x00, div & 0xFF)
    await wr(dut, 0x04, (div >> 8) & 0xFF)
    if dlf:
        await wr(dut, DLF, dlf)
    await wr(dut, LCR, lcr)
    if fcr is not None:
        await wr(dut, FCR, fcr)


async def sample(dut, n, addr=None):
    """Per-cycle samples (txd, PRDATA, IRQ) for n cycles starting with the next cycle."""
    if addr is not None:
        dut.PADDR.value = addr
    out = []
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        out.append((int(dut.txd_o.value), int(dut.PRDATA.value), int(dut.IRQ.value)))
    return out


async def rec_txd(dut, n):
    out = []
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        out.append(int(dut.txd_o.value))
    return out


async def rx_drive(dut, ticks, div=1, tail=None):
    if tail is None:
        tail = 12 * div + 8
    i = 0
    n = len(ticks)
    while i < n:
        j = i
        while j < n and ticks[j] == ticks[i]:
            j += 1
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = ticks[i]
        await ClockCycles(dut.PCLK, (j - i) * div)
        i = j
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    if tail:
        await ClockCycles(dut.PCLK, tail)


async def irq_is(dut, v, what=""):
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == v, f"IRQ {what}"


async def expect_char(dut, data, lsr, ne):
    nv = 0x80 if ne else 0
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await peek(dut, USR), 0x10 | nv, "USR")
    eq(await rd(dut, LSR), lsr, "LSR")
    eq(await rd(dut, RBR), data, "RBR")
    eq(await rd(dut, USR), 0x10 | nv, "USR rd")
    eq(await peek(dut, USR), 0x10, "USR after")
    eq(await peek(dut, LSR), 0x60, "LSR after")
    eq(await peek(dut, RFL), 0, "RFL after")


def check_wave(rec, exp, max_i0, tail=20):
    assert 0 in rec, "no start bit"
    i0 = rec.index(0)
    assert i0 <= max_i0, f"start too late {i0}"
    assert rec[i0:i0 + len(exp)] == exp, "tx waveform mismatch"
    assert len(rec) >= i0 + len(exp) + tail
    assert all(v == 1 for v in rec[i0 + len(exp):i0 + len(exp) + tail]), "line not idle after frame"


# ----------------------------------------------------------------------------- basic


@cocotb.test()
async def t01_reset_values(dut):
    await reset_dut(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    for a, v in RESET_VALS:
        eq(await peek(dut, a), v, f"peek {a:#x}")
    for a, v in RESET_VALS:
        eq(await rd(dut, a), v, f"rd {a:#x}")
    for a, v in RESET_VALS:
        eq(await peek(dut, a), v, f"peek2 {a:#x}")
    await wr(dut, LCR, 0x80)
    eq(await peek(dut, 0x00), 0, "DLL")
    eq(await peek(dut, 0x04), 0, "DLM")
    eq(await peek(dut, LCR), 0x80, "LCR")
    assert int(dut.PREADY.value) == 1
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def t02_reg_access(dut):
    await reset_dut(dut)
    await wr(dut, SCR, 0xA5)
    eq(await rd(dut, SCR), 0xA5, "SCR")
    await wr(dut, SCR, 0xFFFFFF5A)
    eq(await peek(dut, SCR), 0x5A, "SCR")
    await wr(dut, 0x1F, 0x11)
    eq(await peek(dut, 0x1C), 0x11, "SCR alias")
    await wr(dut, 0xABCDE01D, 0x22)
    eq(await peek(dut, 0x1C), 0x22, "SCR alias hi")
    eq(await peek(dut, 0xFFFFF01E), 0x22, "SCR alias read")
    eq(await rd(dut, 0x7654301F), 0x22, "SCR alias read")
    for a in (0x41C, 0x81C, 0x05C, 0x09C, 0x11C, 0x21C, 0xC1C, 0x040, 0xFFC, 0x400, 0x43C):
        await wr(dut, a, 0x77)
        eq(await peek(dut, a), 0, f"unmapped {a:#x}")
        eq(await peek(dut, SCR), 0x22, "SCR after unmapped write")
    for a, v in RESET_VALS:
        if a != SCR:
            eq(await peek(dut, a), v, f"after unmapped {a:#x}")
    # read-only registers
    for a in (LSR, MSR, TFL, RFL, USR):
        await wr(dut, a, 0xFF)
    for a, v in RESET_VALS:
        if a != SCR:
            eq(await peek(dut, a), v, f"after RO write {a:#x}")
    # setup phase only: nothing
    await xfer(dut, 1, 0, 1, SCR, 0x99)
    await xfer(dut, 0, 0, 0, SCR, 0x99)
    eq(await peek(dut, SCR), 0x22, "setup only")
    await xfer(dut, 0, 1, 1, SCR, 0x99)
    await FallingEdge(dut.PCLK)
    await xfer(dut, 0, 0, 0, SCR, 0)
    eq(await peek(dut, SCR), 0x22, "no psel")
    await xfer(dut, 1, 1, 0, SCR, 0x99)
    await xfer(dut, 0, 0, 0, SCR, 0)
    eq(await peek(dut, SCR), 0x22, "read does not write")
    # LCR
    await wr(dut, LCR, 0x7F)
    eq(await peek(dut, LCR), 0x7F, "LCR")
    assert int(dut.txd_o.value) == 0
    await wr(dut, LCR, 0x00)
    eq(await peek(dut, LCR), 0x00, "LCR")
    assert int(dut.txd_o.value) == 1
    await wr(dut, LCR, 0x80)
    await wr(dut, 0x00, 0x34)
    await wr(dut, 0x04, 0x12)
    eq(await peek(dut, 0x00), 0x34, "DLL")
    eq(await peek(dut, 0x04), 0x12, "DLM")
    eq(await peek(dut, TFL), 0, "DLL write must not push")
    await wr(dut, LCR, 0x03)
    eq(await peek(dut, 0x00), 0x00, "RBR")
    eq(await peek(dut, 0x04), 0x00, "IER")
    await wr(dut, IER, 0xFF)
    eq(await peek(dut, IER), 0x8F, "IER mask")
    await wr(dut, LCR, 0x83)
    eq(await peek(dut, 0x04), 0x12, "DLM kept")
    eq(await peek(dut, 0x00), 0x34, "DLL kept")
    await wr(dut, 0x04, 0xAB)
    await wr(dut, LCR, 0x03)
    eq(await peek(dut, IER), 0x8F, "IER kept")
    await wr(dut, IER, 0x70)
    eq(await peek(dut, IER), 0x00, "IER")
    await wr(dut, IER, 0x05)
    eq(await peek(dut, IER), 0x05, "IER")
    await wr(dut, IER, 0x00)
    await wr(dut, LCR, 0x80)
    eq(await peek(dut, 0x04), 0xAB, "DLM")
    await wr(dut, 0x00, 0)
    await wr(dut, 0x04, 0)
    await wr(dut, LCR, 0x00)
    # MCR
    await wr(dut, MCR, 0xFF)
    eq(await peek(dut, MCR), 0x1F, "MCR")
    await wr(dut, MCR, 0xE0)
    eq(await peek(dut, MCR), 0x00, "MCR")
    await wr(dut, MCR, 0x0A)
    eq(await peek(dut, MCR), 0x0A, "MCR")
    await wr(dut, MCR, 0x00)
    for a in (GLF, RTO, DLF):
        await wr(dut, a, 0xFF)
        eq(await peek(dut, a), 0x0F, f"reg {a:#x}")
        await wr(dut, a, 0xA0)
        eq(await peek(dut, a), 0x00, f"reg {a:#x}")
        await wr(dut, a, 0x35)
        eq(await peek(dut, a), 0x05, f"reg {a:#x}")
        await wr(dut, a, 0x00)
    await wr(dut, ADR, 0xC3)
    eq(await peek(dut, ADR), 0xC3, "ADR")
    await wr(dut, ADR, 0x3C)
    eq(await rd(dut, ADR), 0x3C, "ADR")
    await wr(dut, CTL, 0xF1)
    eq(await peek(dut, CTL), 0x01, "CTL")
    await wr(dut, CTL, 0x0B)
    eq(await peek(dut, CTL), 0x0B, "CTL")
    await wr(dut, CTL, 0x0F)
    eq(await peek(dut, CTL), 0x0F, "CTL")
    await wr(dut, CTL, 0x01)
    eq(await peek(dut, CTL), 0x05, "CTL sbrk kept")
    await wr(dut, CTL, 0x00)
    eq(await peek(dut, CTL), 0x04, "CTL sbrk kept (no baud)")
    eq(await peek(dut, SCR), 0x22, "SCR independent")
    eq(await peek(dut, ADR), 0x3C, "ADR independent")
    eq(await peek(dut, LCR), 0x00, "LCR independent")
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def t03_async_reset(dut):
    await setup(dut, 1, 3)
    await wr(dut, SCR, 0xAB)
    await wr(dut, IER, 0x02)
    await wr(dut, LCR, 0x43)
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = SCR
    await RisingEdge(dut.PCLK)
    await Timer(2, "ns")
    assert int(dut.IRQ.value) == 1
    assert int(dut.txd_o.value) == 0
    eq(int(dut.PRDATA.value), 0xAB, "SCR before reset")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.IRQ.value) == 0, "IRQ async reset"
    assert int(dut.txd_o.value) == 1, "txd async reset"
    eq(int(dut.PRDATA.value), 0, "SCR async reset")
    await wr(dut, SCR, 0x77)
    await wr(dut, IER, 0x02)
    await wr(dut, LCR, 0x43)
    await wr(dut, MCR, 0x1F)
    await wr(dut, RTO, 0x09)
    for a, v in RESET_VALS:
        eq(await peek(dut, a), v, f"in reset {a:#x}")
    assert int(dut.IRQ.value) == 0
    assert int(dut.txd_o.value) == 1
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await ClockCycles(dut.PCLK, 3)
    for a, v in RESET_VALS:
        eq(await peek(dut, a), v, f"after reset {a:#x}")
    assert int(dut.IRQ.value) == 0
    assert int(dut.txd_o.value) == 1
    await wr(dut, SCR, 0x5A)
    eq(await peek(dut, SCR), 0x5A, "SCR works")


@cocotb.test()
async def t04_no_baud(dut):
    await reset_dut(dut)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 60)
    eq(await peek(dut, USR), 0x00, "USR rx low no baud")
    eq(await peek(dut, RFL), 0, "RFL")
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 6)
    eq(await peek(dut, USR), 0x10, "USR")
    await wr(dut, THR, 0x00)
    s = await sample(dut, 100, TFL)
    for t, p, _ in s:
        assert t == 1
        eq(p, 1, "TFL")
    eq(await peek(dut, USR), 0x11, "USR")
    eq(await peek(dut, LSR), 0x00, "LSR")


# ----------------------------------------------------------------------------- transmitter


@cocotb.test()
async def t10_tx_exact(dut):
    await setup(dut, 1, 3)
    await wr(dut, THR, 0x55)
    s = await sample(dut, 200, USR)
    exp = frame(0x55, 3)
    for i in range(200):
        assert s[i][0] == (exp[i] if i < 160 else 1), f"txd at {i}"
        eq(s[i][1], 0x13 if i < 160 else 0x10, f"USR at {i}")
    await wr(dut, THR, 0xA3)
    s = await sample(dut, 200, LSR)
    exp = frame(0xA3, 3)
    for i in range(200):
        assert s[i][0] == (exp[i] if i < 160 else 1), f"txd at {i}"
        eq(s[i][1], 0x20 if i < 160 else 0x60, f"LSR at {i}")
    # 16450 mode: second write replaces
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x11)
    eq(await peek(dut, TFL), 1, "TFL")
    await wr(dut, THR, 0x22)
    eq(await peek(dut, TFL), 1, "TFL")
    eq(await peek(dut, LSR), 0x00, "LSR")
    eq(await peek(dut, USR), 0x11, "USR")
    s = await sample(dut, 40, TFL)
    assert all(x[0] == 1 and x[1] == 1 for x in s), "HTX must hold frames"
    await wr(dut, CTL, 0x00)
    s = await sample(dut, 200, TFL)
    exp = frame(0x22, 3)
    for i in range(200):
        assert s[i][0] == (exp[i] if i < 160 else 1), f"txd at {i}"
        eq(s[i][1], 0, "TFL")
    eq(await peek(dut, LSR), 0x60, "LSR")


@cocotb.test()
async def t11_tx_fifo16(dut):
    await setup(dut, 1, 3, fcr=0x01)
    await wr(dut, CTL, 0x01)
    vals = [(i * 37 + 11) & 0xFF for i in range(17)]
    for i, v in enumerate(vals):
        await wr(dut, THR, v)
        eq(await peek(dut, TFL), min(i + 1, 16), "TFL")
        eq(await peek(dut, LSR), 0x00, "LSR")
    eq(await peek(dut, USR), 0x11, "USR")
    await wr(dut, CTL, 0x00)
    n = 16 * 160
    s = await sample(dut, n + 40, TFL)
    exp = []
    for v in vals[:16]:
        exp += frame(v, 3)
    for i in range(n + 40):
        assert s[i][0] == (exp[i] if i < n else 1), f"txd at {i}"
        eq(s[i][1], (15 - i // 160) if i < n else 0, f"TFL at {i}")
    eq(await peek(dut, USR), 0x10, "USR")
    eq(await peek(dut, LSR), 0x60, "LSR")


@cocotb.test()
async def t12_tx_format(dut):
    await setup(dut, 1, 3, fcr=0x01)
    rng = random.Random(7)
    for lcr in ALL_LCR:
        await wr(dut, LCR, lcr)
        d1 = rng.randrange(256)
        d2 = rng.randrange(256) | 0xE0
        exp = txframe(d1, lcr) + txframe(d2, lcr)
        task = cocotb.start_soon(rec_txd(dut, len(exp) + 50))
        await wr(dut, THR, d1)
        await wr(dut, THR, d2)
        r = await task
        check_wave(r, exp, 6)
        eq(await peek(dut, LSR), 0x60, "LSR")
        eq(await peek(dut, USR), 0x10, "USR")
        eq(await peek(dut, TFL), 0, "TFL")


@cocotb.test()
async def t13_tx_format_div3(dut):
    await setup(dut, 3, 3, fcr=0x01)
    rng = random.Random(8)
    for lcr in (0x03, 0x0C, 0x1F, 0x2A, 0x39, 0x04):
        await wr(dut, LCR, lcr)
        d1 = rng.randrange(256)
        d2 = rng.randrange(256)
        exp = expand(txframe(d1, lcr) + txframe(d2, lcr), 3)
        task = cocotb.start_soon(rec_txd(dut, len(exp) + 60))
        await wr(dut, THR, d1)
        await wr(dut, THR, d2)
        r = await task
        check_wave(r, exp, 10)
        eq(await peek(dut, LSR), 0x60, "LSR")


@cocotb.test()
async def t14_tx_frac_baud(dut):
    for div, dlf in ((2, 8), (3, 5), (1, 15), (1, 1), (5, 0), (2, 15), (4, 3)):
        await setup(dut, div, 3, dlf=dlf)
        eq(await peek(dut, DLF), dlf, "DLF")
        bit = 16 * div + dlf
        task = cocotb.start_soon(rec_txd(dut, 10 * bit + 60))
        await wr(dut, THR, 0x55)
        r = await task
        assert 0 in r
        i0 = r.index(0)
        assert i0 <= 12 + div
        runs = []
        cur = r[i0]
        n = 0
        for v in r[i0:]:
            if v == cur:
                n += 1
            else:
                runs.append(n)
                cur = v
                n = 1
        assert len(runs) == 9, f"runs {runs}"
        for x in runs:
            eq(x, bit, f"bit length div={div} dlf={dlf}")
        assert all(v == 1 for v in r[i0 + 9 * bit:])


@cocotb.test()
async def t15_tx_dlm(dut):
    await setup(dut, 0x0102, 3)
    await wr(dut, THR, 0xFF)
    await with_timeout(FallingEdge(dut.txd_o), 40000, "ns")
    t0 = get_sim_time("ns")
    await with_timeout(RisingEdge(dut.txd_o), 80000, "ns")
    t1 = get_sim_time("ns")
    eq(int(round((t1 - t0) / CLK_NS)), 16 * 0x0102, "start bit length")


@cocotb.test()
async def t16_tx_break_frames(dut):
    await setup(dut, 1, 3, fcr=0x01)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0xC3)
    await wr(dut, CTL, 0x05)
    eq(await peek(dut, CTL), 0x05, "CTL")
    await wr(dut, CTL, 0x01)
    eq(await peek(dut, CTL), 0x05, "CTL sbrk held")
    s = await sample(dut, 40, CTL)
    for t, p, _ in s:
        assert t == 1
        eq(p, 0x05, "CTL while halted")
    await wr(dut, CTL, 0x00)
    exp = [0] * 160 + [1] * 32 + frame(0xC3, 3)
    s = await sample(dut, len(exp) + 40, USR)
    for i in range(len(s)):
        assert s[i][0] == (exp[i] if i < len(exp) else 1), f"txd at {i}"
        eq(s[i][1], 0x13 if i < len(exp) else 0x10, f"USR at {i}")
    eq(await peek(dut, CTL), 0x00, "CTL sbrk cleared")
    # run 2: 5 bits, odd parity, 1.5 stop
    await wr(dut, LCR, 0x0C)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x15)
    await wr(dut, CTL, 0x04)
    exp = [0] * 136 + [1] * 32 + txframe(0x15, 0x0C)
    s = await sample(dut, len(exp) + 40, TFL)
    for i in range(len(s)):
        assert s[i][0] == (exp[i] if i < len(exp) else 1), f"txd at {i}"
        eq(s[i][1], 1 if i < 168 else 0, f"TFL at {i}")
    eq(await peek(dut, CTL), 0x00, "CTL")
    eq(await peek(dut, LSR), 0x60, "LSR")
    # run 3: break requested during a data frame, priority over queued data
    await wr(dut, LCR, 0x03)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0xA1)
    await wr(dut, THR, 0xB2)
    exp = frame(0xA1, 3) + [0] * 160 + [1] * 32 + frame(0xB2, 3)
    task = cocotb.start_soon(rec_txd(dut, len(exp) + 60))
    await wr(dut, CTL, 0x00)
    await wr(dut, CTL, 0x04)
    eq(await peek(dut, CTL), 0x04, "CTL sbrk pending")
    r = await task
    check_wave(r, exp, 6)
    eq(await peek(dut, CTL), 0x00, "CTL")
    _c.start_soon(_dbg_trace(dut, ['mcr', 'rxd_i', 'rx_in', 'tx_line', 'tx_busy', 'busy', 'PADDR', 'PRDATA'], 30))
    # break alone, USR timing
    await wr(dut, CTL, 0x04)
    s = await sample(dut, 240, USR)
    for i in range(240):
        assert s[i][0] == (0 if i < 160 else 1), f"txd at {i}"
        eq(s[i][1], (0x03 if i < 160 else 0x13) if i < 192 else 0x10, f"USR at {i}")


@cocotb.test()
async def t17_tx_halt_midframe(dut):
    await setup(dut, 1, 3, fcr=0x01)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x6B)
    await wr(dut, THR, 0x94)
    task = cocotb.start_soon(rec_txd(dut, 800))
    await wr(dut, CTL, 0x00)
    await wr(dut, CTL, 0x01)
    await ClockCycles(dut.PCLK, 400)
    eq(await peek(dut, TFL), 1, "TFL")
    eq(await peek(dut, LSR), 0x00, "LSR")
    eq(await peek(dut, USR), 0x11, "USR")
    await wr(dut, CTL, 0x00)
    r = await task
    i0 = r.index(0)
    assert i0 <= 6
    assert r[i0:i0 + 160] == frame(0x6B, 3)
    rest = r[i0 + 160:]
    assert 0 in rest
    j = rest.index(0)
    assert j > 200
    assert rest[j:j + 160] == frame(0x94, 3)
    assert all(v == 1 for v in rest[j + 160:])
    eq(await peek(dut, LSR), 0x60, "LSR")


@cocotb.test()
async def t18_tx_lcr_capture(dut):
    await setup(dut, 1, 3, fcr=0x01)
    task = cocotb.start_soon(rec_txd(dut, 450))
    await wr(dut, THR, 0xA5)
    await wr(dut, LCR, 0x1C)
    await ClockCycles(dut.PCLK, 180)
    await wr(dut, THR, 0x6A)
    r = await task
    i0 = r.index(0)
    assert r[i0:i0 + 160] == frame(0xA5, 3), "frame must use LCR captured at start"
    rest = r[i0 + 160:]
    assert 0 in rest
    j = rest.index(0)
    f2 = txframe(0x6A, 0x1C)
    assert rest[j:j + len(f2)] == f2
    assert all(v == 1 for v in rest[:j])
    assert all(v == 1 for v in rest[j + len(f2):])


# ----------------------------------------------------------------------------- receiver


async def rx_cfg_run(dut, div, lcrs, seed):
    await setup(dut, div, 3, fcr=0x01)
    rng = random.Random(seed)
    for lcr in lcrs:
        await wr(dut, LCR, lcr)
        mask = (1 << wlen(lcr)) - 1
        d = [rng.randrange(256) for _ in range(3)]
        pen = lcr & 8
        ticks = frame(d[0], lcr) + frame(d[1], lcr)
        if pen:
            ticks += frame(d[2], lcr, parity=1 - par(d[2], lcr))
        await rx_drive(dut, ticks, div)
        eq(await peek(dut, RFL), 3 if pen else 2, f"RFL lcr={lcr:#x}")
        eq(await peek(dut, USR), 0x10, "USR")
        eq(await rd(dut, LSR), 0xE1 if pen else 0x61, f"LSR lcr={lcr:#x}")
        eq(await peek(dut, RBR), d[0] & mask, "RBR peek")
        eq(await rd(dut, RBR), d[0] & mask, "RBR")
        eq(await rd(dut, RBR), d[1] & mask, "RBR")
        if pen:
            eq(await peek(dut, LSR), 0xE5, "LSR PE")
            eq(await rd(dut, LSR), 0xE5, "LSR PE")
            eq(await peek(dut, LSR), 0xE1, "LSR after clear")
            eq(await rd(dut, RBR), d[2] & mask, "RBR")
        eq(await peek(dut, LSR), 0x60, "LSR empty")
        eq(await peek(dut, RFL), 0, "RFL empty")
        eq(await peek(dut, RBR), 0, "RBR empty")


@cocotb.test()
async def t20_rx_all_configs(dut):
    await rx_cfg_run(dut, 1, ALL_LCR, 11)


@cocotb.test()
async def t21_rx_configs_div2(dut):
    await rx_cfg_run(dut, 2, (0x03, 0x1B, 0x0C, 0x2A, 0x39, 0x07), 12)


async def noise_run(dut, div, lcr, data, cases):
    base = frame(data, lcr)
    for b, ph in cases:
        t = list(base)
        t[16 * b + ph] ^= 1
        await rx_drive(dut, t, div)
        await expect_char(dut, data, 0x61, ph in (7, 8, 9))


@cocotb.test()
async def t22_rx_noise_single(dut):
    await setup(dut, 1, 0x1B, fcr=0x01)
    cases = [(b, ph) for b in (0, 1, 5, 8, 9, 10) for ph in (6, 7, 8, 9, 10)]
    await noise_run(dut, 1, 0x1B, 0x35, cases)


@cocotb.test()
async def t23_rx_noise_div3(dut):
    await setup(dut, 3, 0x1B, fcr=0x01)
    cases = [(b, ph) for b in (0, 9) for ph in (6, 7, 8, 9, 10)]
    await noise_run(dut, 3, 0x1B, 0xCA, cases)


@cocotb.test()
async def t24_rx_noise_multi(dut):
    await setup(dut, 1, 3, fcr=0x01)
    base = frame(0x35, 3)
    for phs in ((7, 8), (8, 9), (7, 9), (7, 8, 9)):
        t = list(base)
        for ph in phs:
            t[16 * 3 + ph] ^= 1
        await rx_drive(dut, t)
        await expect_char(dut, 0x31, 0x61, len(phs) == 2)
    # stop bit voted to 0: framing error, noise, resynchronisation gives a 0xFF character
    t = list(base)
    t[16 * 9 + 7] = 0
    t[16 * 9 + 8] = 0
    await rx_drive(dut, t)
    await ClockCycles(dut.PCLK, 170)
    eq(await peek(dut, RFL), 2, "RFL")
    eq(await peek(dut, USR), 0x90, "USR")
    eq(await rd(dut, LSR), 0xE9, "LSR")
    eq(await rd(dut, RBR), 0x35, "RBR")
    eq(await peek(dut, LSR), 0x61, "LSR")
    eq(await rd(dut, RBR), 0xFF, "RBR")
    eq(await rd(dut, USR), 0x90, "USR")
    eq(await peek(dut, USR), 0x10, "USR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    # parity bit voted wrong
    await wr(dut, LCR, 0x1B)
    t = frame(0x35, 0x1B)
    t[16 * 9 + 7] ^= 1
    t[16 * 9 + 8] ^= 1
    await rx_drive(dut, t)
    await expect_char(dut, 0x35, 0xE5, True)


@cocotb.test()
async def t25_rx_start_glitch(dut):
    for div in (1, 3):
        await setup(dut, div, 3, fcr=0x01)
        for n in (7, 8):
            await rx_drive(dut, [0] * n + [1] * 200, div)
            eq(await peek(dut, RFL), 0, f"RFL glitch {n}")
            eq(await peek(dut, USR), 0x10, "USR")
            eq(await peek(dut, LSR), 0x60, "LSR")
        await rx_drive(dut, [0] * 9 + [1] * 200, div)
        await expect_char(dut, 0xFF, 0x61, True)
        # rejected start, then a real frame starting on the very next tick
        for ph, ne in ((7, True), (10, False)):
            x = frame(0x35, 3)
            x[16 * 2 + ph] ^= 1
            await rx_drive(dut, [0] * 7 + [1] * 3 + x, div)
            await expect_char(dut, 0x35, 0x61, ne)


@cocotb.test()
async def t26_rx_framing_resync(dut):
    for div in (1, 3):
        await setup(dut, div, 3, fcr=0x01)
        ticks = frame(0x5A, 3, stop=0) + frame(0xC7, 3)[16:]
        await rx_drive(dut, ticks, div)
        eq(await peek(dut, RFL), 2, "RFL")
        eq(await peek(dut, LSR), 0xE9, "LSR")
        eq(await rd(dut, LSR), 0xE9, "LSR")
        eq(await peek(dut, LSR), 0xE1, "LSR")
        eq(await rd(dut, RBR), 0x5A, "RBR")
        eq(await peek(dut, LSR), 0x61, "LSR")
        eq(await rd(dut, RBR), 0xC7, "RBR")
        eq(await peek(dut, LSR), 0x60, "LSR")
        eq(await peek(dut, USR), 0x10, "USR")
        # bad stop then idle line: an all-ones character follows
        await rx_drive(dut, frame(0x5A, 3, stop=0) + [1] * 180, div)
        eq(await peek(dut, RFL), 2, "RFL")
        eq(await rd(dut, LSR), 0xE9, "LSR")
        eq(await rd(dut, RBR), 0x5A, "RBR")
        eq(await peek(dut, LSR), 0x61, "LSR")
        eq(await rd(dut, RBR), 0xFF, "RBR")
        eq(await peek(dut, USR), 0x10, "USR")
        # zero data, parity bit 1, stop 0 with even parity: FE and PE, not a break
        await wr(dut, LCR, 0x1B)
        await rx_drive(dut, frame(0x00, 0x1B, parity=1, stop=0) + [1] * 200, div)
        eq(await peek(dut, RFL), 2, "RFL")
        eq(await peek(dut, LSR), 0xED, "LSR")
        eq(await rd(dut, LSR), 0xED, "LSR")
        eq(await peek(dut, LSR), 0xE1, "LSR")
        eq(await rd(dut, RBR), 0x00, "RBR")
        eq(await peek(dut, LSR), 0xE5, "LSR")
        eq(await rd(dut, LSR), 0xE5, "LSR")
        eq(await rd(dut, RBR), 0xFF, "RBR")
        eq(await peek(dut, LSR), 0x60, "LSR")
        eq(await peek(dut, USR), 0x10, "USR")


@cocotb.test()
async def t27_rx_break(dut):
    await setup(dut, 1, 0x0B, fcr=0x01)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 80)
    eq(await peek(dut, USR), 0x05, "USR receiving")
    eq(await peek(dut, RFL), 0, "RFL")
    await ClockCycles(dut.PCLK, 170)
    eq(await peek(dut, USR), 0x09, "USR break wait")
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await peek(dut, LSR), 0xF9, "LSR")
    await ClockCycles(dut.PCLK, 300)
    eq(await peek(dut, USR), 0x09, "USR break wait")
    eq(await peek(dut, RFL), 1, "RFL")
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 8)
    eq(await peek(dut, USR), 0x10, "USR idle")
    await rx_drive(dut, frame(0x4E, 0x0B))
    eq(await peek(dut, RFL), 2, "RFL")
    eq(await rd(dut, LSR), 0xF9, "LSR")
    eq(await peek(dut, LSR), 0xE1, "LSR")
    eq(await rd(dut, RBR), 0x00, "RBR")
    eq(await peek(dut, LSR), 0x61, "LSR")
    eq(await rd(dut, RBR), 0x4E, "RBR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    # leaving break wait for one tick, frame starts on the next tick
    await wr(dut, LCR, 0x03)
    for ph, ne in ((7, True), (10, False)):
        x = frame(0x35, 3)
        x[16 * 2 + ph] ^= 1
        await rx_drive(dut, [0] * 250 + [1] + x)
        eq(await peek(dut, RFL), 2, "RFL")
        eq(await peek(dut, USR), 0x10, "USR")
        eq(await rd(dut, LSR), 0xF9, "LSR")
        eq(await rd(dut, RBR), 0x00, "RBR")
        eq(await peek(dut, USR), 0x90 if ne else 0x10, "USR NE")
        eq(await peek(dut, LSR), 0x61, "LSR")
        eq(await rd(dut, RBR), 0x35, "RBR")
        eq(await rd(dut, USR), 0x90 if ne else 0x10, "USR NE")
        eq(await peek(dut, USR), 0x10, "USR")


@cocotb.test()
async def t28_rx_fifo_overrun(dut):
    await setup(dut, 1, 3, fcr=0x01)
    await wr(dut, IER, 0x04)
    vals = [(i * 29 + 5) & 0xFF for i in range(17)]
    ticks = []
    for v in vals[:16]:
        ticks += frame(v, 3)
    await rx_drive(dut, ticks)
    eq(await peek(dut, RFL), 16, "RFL")
    eq(await peek(dut, LSR), 0x61, "LSR")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await rx_drive(dut, frame(vals[16], 3))
    eq(await peek(dut, RFL), 16, "RFL")
    eq(await peek(dut, LSR), 0x63, "LSR OE")
    eq(await peek(dut, IIR), 0xC6, "IIR RLS")
    await irq_is(dut, 1)
    eq(await rd(dut, LSR), 0x63, "LSR OE")
    eq(await peek(dut, LSR), 0x61, "LSR")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await irq_is(dut, 0)
    for i in range(16):
        eq(await peek(dut, RFL), 16 - i, "RFL")
        eq(await rd(dut, RBR), vals[i], f"RBR {i}")
    eq(await peek(dut, RFL), 0, "RFL")
    eq(await rd(dut, RBR), 0, "RBR empty")
    eq(await peek(dut, RFL), 0, "RFL")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await rx_drive(dut, frame(0x99, 3))
    eq(await rd(dut, RBR), 0x99, "RBR")


@cocotb.test()
async def t29_rx_no_fifo(dut):
    await setup(dut, 1, 0x1B)
    await rx_drive(dut, frame(0x41, 0x1B))
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await peek(dut, LSR), 0x61, "LSR")
    await rx_drive(dut, frame(0x42, 0x1B, parity=1 - par(0x42, 0x1B)))
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await peek(dut, LSR), 0x67, "LSR OE+PE")
    eq(await rd(dut, LSR), 0x67, "LSR")
    eq(await peek(dut, LSR), 0x61, "LSR")
    eq(await rd(dut, RBR), 0x42, "RBR replaced")
    eq(await peek(dut, LSR), 0x60, "LSR")
    eq(await peek(dut, RFL), 0, "RFL")
    await rx_drive(dut, [0] * 250)
    eq(await peek(dut, LSR), 0x79, "LSR break no fifo")
    eq(await rd(dut, LSR), 0x79, "LSR")
    eq(await peek(dut, LSR), 0x61, "LSR")
    eq(await rd(dut, RBR), 0x00, "RBR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await rx_drive(dut, frame(0x43, 0x1B))
    await rx_drive(dut, frame(0x44, 0x1B))
    eq(await peek(dut, LSR), 0x63, "LSR OE")
    eq(await rd(dut, RBR), 0x44, "RBR")
    eq(await peek(dut, LSR), 0x62, "OE sticky after pop")
    eq(await rd(dut, LSR), 0x62, "LSR")
    eq(await peek(dut, LSR), 0x60, "LSR")


@cocotb.test()
async def t30_rbr_side_effects(dut):
    await setup(dut, 1, 3, fcr=0x01)
    await rx_drive(dut, frame(0x31, 3) + frame(0x32, 3))
    eq(await peek(dut, RFL), 2, "RFL")
    eq(await peek(dut, RBR), 0x31, "RBR head visible")
    await xfer(dut, 1, 0, 0, RBR)
    await xfer(dut, 0, 0, 0, RBR)
    eq(await peek(dut, RFL), 2, "setup phase must not pop")
    await xfer(dut, 0, 1, 0, RBR)
    await FallingEdge(dut.PCLK)
    await xfer(dut, 0, 0, 0, RBR)
    eq(await peek(dut, RFL), 2, "no PSEL must not pop")
    await wr(dut, LCR, 0x83)
    eq(await rd(dut, 0x00), 0x01, "DLL")
    await wr(dut, LCR, 0x03)
    eq(await peek(dut, RFL), 2, "DLL read must not pop")
    eq(await rd(dut, IER), 0, "IER")
    eq(await rd(dut, SCR), 0, "SCR")
    eq(await rd(dut, LCR), 3, "LCR")
    eq(await rd(dut, RFL), 2, "RFL")
    eq(await rd(dut, 0x1003), 0x31, "RBR alias")
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await rd(dut, RBR), 0x32, "RBR")
    eq(await rd(dut, RBR), 0x00, "RBR empty")
    eq(await peek(dut, RFL), 0, "RFL")
    await rx_drive(dut, frame(0x33, 3) + frame(0x34, 3) + frame(0x35, 3))
    eq(await peek(dut, RFL), 3, "RFL")
    await xfer(dut, 1, 1, 0, RBR)
    await FallingEdge(dut.PCLK)
    await xfer(dut, 0, 0, 0, RBR)
    eq(await peek(dut, RFL), 1, "two read cycles pop two")
    eq(await rd(dut, RBR), 0x35, "RBR")


@cocotb.test()
async def t31_rx_lcr_capture(dut):
    await setup(dut, 1, 3, fcr=0x01)
    task = cocotb.start_soon(rx_drive(dut, frame(0xD6, 3), 1, 20))
    await ClockCycles(dut.PCLK, 30)
    await wr(dut, LCR, 0x18)
    await task
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await rd(dut, LSR), 0x61, "LSR")
    eq(await rd(dut, RBR), 0xD6, "RBR")
    await rx_drive(dut, frame(0x0B, 0x18))
    eq(await rd(dut, LSR), 0x61, "LSR")
    eq(await rd(dut, RBR), 0x0B, "RBR")


@cocotb.test()
async def t32_sticky_set_wins(dut):
    await setup(dut, 1, 0x1B, fcr=0x01)
    await xfer(dut, 1, 1, 0, LSR)
    task = cocotb.start_soon(sample(dut, 230))
    await rx_drive(dut, frame(0x66, 0x1B, parity=1 - par(0x66, 0x1B)), 1, 20)
    s = await task
    vals = [x[1] for x in s]
    pe = [v for v in vals if v & 4]
    assert len(pe) == 1, f"PE visible {len(pe)} cycles"
    eq(pe[0], 0xE5, "LSR")
    k = [i for i, v in enumerate(vals) if v & 1][0]
    eq(vals[k], 0xE5, "LSR at arrival")
    eq(vals[k + 1], 0xE1, "LSR after clear")
    eq(vals[-1], 0xE1, "LSR")
    eq(vals[0], 0x60, "LSR")
    await xfer(dut, 0, 0, 0, LSR)
    eq(await rd(dut, RBR), 0x66, "RBR")
    # NE with continuous USR reads
    await wr(dut, LCR, 0x03)
    await xfer(dut, 1, 1, 0, USR)
    task = cocotb.start_soon(sample(dut, 220))
    t = frame(0x5C, 3)
    t[16 * 3 + 8] ^= 1
    await rx_drive(dut, t, 1, 20)
    s = await task
    vals = [x[1] for x in s]
    ne = [v for v in vals if v & 0x80]
    assert len(ne) == 1, f"NE visible {len(ne)} cycles"
    eq(vals[-1], 0x10, "USR")
    await xfer(dut, 0, 0, 0, USR)
    eq(await rd(dut, RBR), 0x5C, "RBR")


# ----------------------------------------------------------------------------- filter


@cocotb.test()
async def t40_glitch_filter(dut):
    await reset_dut(dut)
    for n, m in ((0, 1), (0, 3), (1, 1), (1, 2), (2, 1), (2, 2), (4, 3), (4, 4), (4, 7),
                 (8, 7), (8, 8), (15, 14), (15, 15), (15, 20)):
        await wr(dut, GLF, n)
        eq(await peek(dut, GLF), n, "GLF")
        await ClockCycles(dut.PCLK, 3)
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = USR
        total = m + n + 12
        tr = []
        for i in range(total):
            await FallingEdge(dut.PCLK)
            tr.append(int(dut.PRDATA.value))
            if i == 0:
                dut.rxd_i.value = 0
            if i == m:
                dut.rxd_i.value = 1
        lo = 2 + n
        passes = (n == 0) or (m >= n)
        for i in range(total):
            e = 0x00 if (passes and lo <= i < lo + m) else 0x10
            eq(tr[i], e, f"USR glf={n} pulse={m} idx={i}")


@cocotb.test()
async def t41_glitch_filter_rx(dut):
    await setup(dut, 4, 3, fcr=0x01)
    await wr(dut, GLF, 3)
    cyc = expand(frame(0xA6, 3), 4)
    for k in range(5, len(cyc) - 4, 13):
        cyc[k] ^= 1
        cyc[k + 1] ^= 1
    await rx_drive(dut, cyc, 1, 80)
    await expect_char(dut, 0xA6, 0x61, False)
    await rx_drive(dut, frame(0x3B, 3), 4)
    await expect_char(dut, 0x3B, 0x61, False)


# ----------------------------------------------------------------------------- FCR / status


@cocotb.test()
async def t50_fcr_tx(dut):
    await reset_dut(dut)
    eq(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, FCR, 0x01)
    eq(await peek(dut, IIR), 0xC1, "IIR fifo bits")
    for v in (1, 2, 3):
        await wr(dut, THR, v)
    eq(await peek(dut, TFL), 3, "TFL")
    for f in (0x01, 0x03, 0x09, 0xC1, 0x31):
        await wr(dut, FCR, f)
        eq(await peek(dut, TFL), 3, f"TFL after FCR {f:#x}")
    await wr(dut, FCR, 0x05)
    eq(await peek(dut, TFL), 0, "TFL cleared")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await wr(dut, THR, 4)
    await wr(dut, THR, 5)
    eq(await peek(dut, TFL), 2, "TFL")
    await wr(dut, FCR, 0x00)
    eq(await peek(dut, TFL), 0, "TFL cleared by FIFOE change")
    eq(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, THR, 6)
    eq(await peek(dut, TFL), 1, "TFL")
    await wr(dut, THR, 7)
    eq(await peek(dut, TFL), 1, "TFL")
    await wr(dut, FCR, 0x06)
    eq(await peek(dut, TFL), 1, "FCR with bit0=0 ignores clears")
    await wr(dut, FCR, 0x00)
    eq(await peek(dut, TFL), 1, "TFL")
    eq(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, FCR, 0x07)
    eq(await peek(dut, TFL), 0, "TFL")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    for v in range(17):
        await wr(dut, THR, v)
    eq(await peek(dut, TFL), 16, "TFL")
    eq(await peek(dut, USR), 0x11, "USR")
    await wr(dut, FCR, 0x05)
    eq(await peek(dut, USR), 0x10, "USR")


@cocotb.test()
async def t51_fcr_rx(dut):
    await setup(dut, 1, 0x1B, fcr=0x01)
    await rx_drive(dut, frame(0x21, 0x1B) + frame(0x22, 0x1B))
    eq(await peek(dut, RFL), 2, "RFL")
    await wr(dut, FCR, 0x05)
    eq(await peek(dut, RFL), 2, "TXCLR keeps RX")
    await wr(dut, FCR, 0x03)
    eq(await peek(dut, RFL), 0, "RXCLR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    eq(await peek(dut, RBR), 0x00, "RBR")
    await rx_drive(dut, frame(0x23, 0x1B, parity=1 - par(0x23, 0x1B)))
    eq(await peek(dut, LSR), 0xE5, "LSR")
    await wr(dut, FCR, 0x03)
    eq(await peek(dut, LSR), 0x64, "PE sticky survives clear")
    await wr(dut, FCR, 0x00)
    eq(await peek(dut, LSR), 0x64, "PE sticky survives FIFOE change")
    eq(await rd(dut, LSR), 0x64, "LSR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await rx_drive(dut, frame(0x24, 0x1B))
    eq(await peek(dut, RFL), 1, "RFL")
    await wr(dut, FCR, 0x00)
    eq(await peek(dut, RFL), 1, "RFL")
    await wr(dut, FCR, 0x02)
    eq(await peek(dut, RFL), 1, "RXCLR ignored with bit0=0")
    eq(await peek(dut, RBR), 0x24, "RBR")
    await wr(dut, FCR, 0x01)
    eq(await peek(dut, RFL), 0, "RFL cleared by FIFOE change")
    eq(await peek(dut, LSR), 0x60, "LSR")


# ----------------------------------------------------------------------------- interrupts


@cocotb.test()
async def t60_irq_thre(dut):
    await reset_dut(dut)
    eq(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, IER, 0x02)
    dut.PADDR.value = IIR
    await Timer(1, "ns")
    eq(int(dut.PRDATA.value), 0x02, "IIR right after IER write")
    assert int(dut.IRQ.value) == 0, "IRQ is registered"
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1, "IRQ one cycle later"
    eq(await rd(dut, IIR), 0x02, "IIR")
    eq(await peek(dut, IIR), 0x01, "IIR cleared by read")
    await irq_is(dut, 0)
    eq(await rd(dut, IIR), 0x01, "IIR")
    await wr(dut, IER, 0x02)
    eq(await peek(dut, IIR), 0x02, "IIR")
    await wr(dut, IER, 0x00)
    eq(await peek(dut, IIR), 0x01, "IIR masked")
    await irq_is(dut, 0)
    await wr(dut, IER, 0x02)
    eq(await peek(dut, IIR), 0x02, "IIR")
    eq(await rd(dut, IIR), 0x02, "IIR")
    eq(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, THR, 0x11)
    eq(await peek(dut, LSR), 0x00, "LSR")
    eq(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, IER, 0x02)
    eq(await peek(dut, IIR), 0x01, "IER write with data in FIFO does not set")
    await wr(dut, FCR, 0x01)
    eq(await peek(dut, IIR), 0xC2, "IIR after FIFO emptied")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await irq_is(dut, 1)
    eq(await rd(dut, IIR), 0xC2, "IIR")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await wr(dut, THR, 1)
    await wr(dut, THR, 2)
    await wr(dut, FCR, 0x03)
    eq(await peek(dut, TFL), 2, "TFL")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await wr(dut, FCR, 0x05)
    eq(await peek(dut, IIR), 0xC2, "IIR")
    await wr(dut, FCR, 0x05)
    eq(await peek(dut, IIR), 0xC2, "IIR holds")
    eq(await rd(dut, IIR), 0xC2, "IIR")
    await wr(dut, FCR, 0x05)
    eq(await peek(dut, IIR), 0xC1, "clearing an empty FIFO does not set")
    await wr(dut, IER, 0x02)
    eq(await peek(dut, IIR), 0xC2, "IIR")
    await wr(dut, THR, 0x77)
    eq(await peek(dut, IIR), 0xC1, "THR write clears")
    await irq_is(dut, 0)
    await wr(dut, LCR, 0x80)
    await wr(dut, 0x00, 1)
    await wr(dut, LCR, 0x03)
    eq(await peek(dut, IIR), 0xC2, "IIR after last entry taken")
    eq(await peek(dut, LSR), 0x20, "LSR")
    await irq_is(dut, 1)
    await ClockCycles(dut.PCLK, 200)
    eq(await peek(dut, LSR), 0x60, "LSR")
    eq(await peek(dut, IIR), 0xC2, "IIR")


@cocotb.test()
async def t61_ptime(dut):
    await reset_dut(dut)
    await wr(dut, FCR, 0x11)
    await wr(dut, IER, 0x82)
    eq(await peek(dut, IER), 0x82, "IER")
    eq(await peek(dut, IIR), 0xC2, "IIR")
    eq(await peek(dut, LSR), 0x40, "LSR ptime empty")
    eq(await rd(dut, IIR), 0xC2, "IIR")
    eq(await peek(dut, IIR), 0xC2, "IIR level based")
    lv = [0, 2, 4, 8]
    for n in (0, 1, 2, 3, 4, 5, 8, 9, 15, 16):
        await wr(dut, FCR, 0x05)
        for i in range(n):
            await wr(dut, THR, i)
        for tet in range(4):
            await wr(dut, FCR, 0x01 | (tet << 4))
            eq(await peek(dut, TFL), n, "TFL")
            eq(await peek(dut, IIR), 0xC2 if n <= lv[tet] else 0xC1, f"IIR n={n} tet={tet}")
            eq(await peek(dut, LSR), (0x20 if n == 16 else 0) | (0x40 if n == 0 else 0), f"LSR n={n}")
            await irq_is(dut, 1 if n <= lv[tet] else 0)
    # 16 entries, leave PTIME mode
    await wr(dut, IER, 0x02)
    eq(await peek(dut, IIR), 0xC1, "IIR")
    eq(await peek(dut, LSR), 0x00, "LSR")
    await wr(dut, IER, 0x82)
    eq(await peek(dut, LSR), 0x20, "LSR")
    # THRE flag keeps its rules in PTIME mode
    await wr(dut, FCR, 0x05)
    eq(await rd(dut, IIR), 0xC2, "IIR")
    await wr(dut, FCR, 0x00)
    eq(await peek(dut, IIR), 0x01, "flag was cleared by IIR read in PTIME mode")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await wr(dut, FCR, 0x01)
    eq(await peek(dut, IIR), 0xC2, "IIR")
    eq(await peek(dut, LSR), 0x40, "LSR")
    await wr(dut, THR, 0x12)
    await wr(dut, FCR, 0x05)
    eq(await peek(dut, IIR), 0xC2, "IIR")
    await wr(dut, FCR, 0x00)
    eq(await peek(dut, IIR), 0x02, "flag set by emptying")
    eq(await peek(dut, LSR), 0x60, "LSR not ptime without FIFOE")
    eq(await rd(dut, IIR), 0x02, "IIR")
    eq(await peek(dut, IIR), 0x01, "IIR")
    await irq_is(dut, 0)


@cocotb.test()
async def t62_rda_trigger(dut):
    await setup(dut, 1, 3, fcr=0x01)
    await wr(dut, RTO, 0)
    await wr(dut, IER, 0x01)
    lv = [1, 4, 8, 14]
    n = 0
    eq(await peek(dut, IIR), 0xC1, "IIR")
    for target in (1, 3, 4, 7, 8, 13, 14, 15):
        ticks = []
        while n < target:
            ticks += frame(n + 0x30, 3)
            n += 1
        await rx_drive(dut, ticks)
        for trig in range(4):
            await wr(dut, FCR, 0x01 | (trig << 6))
            eq(await peek(dut, IIR), 0xC4 if n >= lv[trig] else 0xC1, f"IIR n={n} trig={trig}")
        eq(await peek(dut, RFL), n, "RFL")
    await irq_is(dut, 1)
    await wr(dut, IER, 0x00)
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await irq_is(dut, 0)
    await wr(dut, IER, 0x01)
    eq(await peek(dut, IIR), 0xC4, "IIR")
    eq(await rd(dut, RBR), 0x30, "RBR")
    eq(await peek(dut, IIR), 0xC4, "IIR")
    eq(await rd(dut, RBR), 0x31, "RBR")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await irq_is(dut, 0)
    await ClockCycles(dut.PCLK, 700)
    eq(await peek(dut, USR), 0x10, "no timeout with RTO=0")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await wr(dut, FCR, 0x00)
    eq(await peek(dut, RFL), 0, "RFL")
    await wr(dut, FCR, 0xC0)
    eq(await peek(dut, IIR), 0x01, "IIR")
    await rx_drive(dut, frame(0x77, 3))
    eq(await peek(dut, IIR), 0x04, "IIR")
    await irq_is(dut, 1)
    eq(await rd(dut, RBR), 0x77, "RBR")
    eq(await peek(dut, IIR), 0x01, "IIR")


async def measure_tout(dut, limit):
    c1 = None
    c2 = None
    for i in range(limit):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = RFL
        await Timer(1, "ns")
        r = int(dut.PRDATA.value)
        dut.PADDR.value = USR
        await Timer(1, "ns")
        u = int(dut.PRDATA.value)
        if c1 is None and r == 1:
            c1 = i
        if u & 0x20:
            c2 = i
            break
    assert c1 is not None, "character never arrived"
    assert c2 is not None, "timeout never set"
    return c2 - c1


@cocotb.test()
async def t63_timeout(dut):
    await setup(dut, 1, 3, fcr=0x41)
    await wr(dut, IER, 0x01)
    cocotb.start_soon(rx_drive(dut, frame(0x42, 3), 1, 0))
    d = await measure_tout(dut, 1200)
    eq(d, 641, "timeout delay")
    eq(await peek(dut, IIR), 0xCC, "IIR CTI")
    eq(await peek(dut, USR), 0x30, "USR")
    await irq_is(dut, 1)
    await rx_drive(dut, frame(0x57, 3))
    eq(await peek(dut, RFL), 2, "RFL")
    eq(await peek(dut, USR), 0x30, "TOUT stays on push")
    eq(await peek(dut, IIR), 0xCC, "IIR")
    eq(await rd(dut, RBR), 0x42, "RBR")
    eq(await peek(dut, USR), 0x10, "TOUT cleared by RBR read")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await ClockCycles(dut.PCLK, 620)
    eq(await peek(dut, USR), 0x10, "not yet")
    await ClockCycles(dut.PCLK, 30)
    eq(await peek(dut, USR), 0x30, "timeout again")
    await wr(dut, FCR, 0x43)
    eq(await peek(dut, USR), 0x10, "TOUT cleared by RXCLR")
    eq(await peek(dut, RFL), 0, "RFL")
    await ClockCycles(dut.PCLK, 700)
    eq(await peek(dut, USR), 0x10, "no timeout when empty")
    # a set flag stays when RTO becomes 0
    await rx_drive(dut, frame(0x58, 3))
    await ClockCycles(dut.PCLK, 660)
    eq(await peek(dut, USR), 0x30, "USR")
    await wr(dut, RTO, 0)
    eq(await peek(dut, USR), 0x30, "TOUT stays with RTO=0")
    eq(await rd(dut, RBR), 0x58, "RBR")
    eq(await peek(dut, USR), 0x10, "USR")
    # RTO = 0: no timeout; then RTO = 1 starts counting
    await rx_drive(dut, frame(0x59, 3))
    await ClockCycles(dut.PCLK, 700)
    eq(await peek(dut, USR), 0x10, "USR")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await wr(dut, RTO, 1)
    await ClockCycles(dut.PCLK, 150)
    eq(await peek(dut, USR), 0x10, "USR")
    await ClockCycles(dut.PCLK, 20)
    eq(await peek(dut, USR), 0x30, "USR")
    await wr(dut, FCR, 0x43)
    # other character lengths
    await wr(dut, LCR, 0x1F)
    cocotb.start_soon(rx_drive(dut, frame(0x99, 0x1F), 1, 0))
    d = await measure_tout(dut, 800)
    eq(d, 193, "timeout 8E2 RTO=1")
    await wr(dut, FCR, 0x43)
    await wr(dut, LCR, 0x04)
    await wr(dut, RTO, 2)
    cocotb.start_soon(rx_drive(dut, frame(0x15, 0x04), 1, 0))
    d = await measure_tout(dut, 800)
    eq(d, 241, "timeout 5N1.5 RTO=2")
    await wr(dut, FCR, 0x43)
    # ERBFI masks CTI but not USR.TOUT
    await wr(dut, LCR, 0x03)
    await wr(dut, RTO, 1)
    await wr(dut, IER, 0x00)
    await rx_drive(dut, frame(0x5A, 3))
    await ClockCycles(dut.PCLK, 200)
    eq(await peek(dut, USR), 0x30, "USR")
    eq(await peek(dut, IIR), 0xC1, "IIR")
    await wr(dut, IER, 0x01)
    eq(await peek(dut, IIR), 0xCC, "IIR")
    await wr(dut, FCR, 0x43)
    eq(await peek(dut, IIR), 0xC1, "IIR")
    # FIFOs disabled: no timeout
    await wr(dut, FCR, 0x00)
    await rx_drive(dut, frame(0x5B, 3))
    await ClockCycles(dut.PCLK, 400)
    eq(await peek(dut, USR), 0x10, "USR")
    eq(await peek(dut, IIR), 0x04, "IIR")
    eq(await rd(dut, RBR), 0x5B, "RBR")


@cocotb.test()
async def t64_timeout_div3(dut):
    await setup(dut, 3, 3, fcr=0x41)
    await wr(dut, RTO, 1)
    cocotb.start_soon(rx_drive(dut, frame(0x42, 3), 3, 0))
    d = await measure_tout(dut, 1500)
    assert 477 <= d <= 483, f"timeout delay {d}"
    eq(await peek(dut, IIR), 0xC1, "IIR (ERBFI off)")


@cocotb.test()
async def t65_irq_priority(dut):
    await setup(dut, 1, 0x1B, fcr=0x01)
    await wr(dut, RTO, 1)
    await wr(dut, MCR, 0x12)
    await wr(dut, MCR, 0x00)
    eq(await peek(dut, MSR), 0x01, "MSR")
    await wr(dut, CTL, 0x03)
    await wr(dut, THR, 0x99)
    await wr(dut, LCR, 0x03)
    eq(await peek(dut, LCR), 0x1B, "LCR refused")
    eq(await peek(dut, USR), 0x51, "USR")
    eq(await peek(dut, IIR), 0xC7, "IIR BDI")
    await irq_is(dut, 1)
    await wr(dut, IER, 0x0F)
    eq(await peek(dut, IIR), 0xC0, "IIR MSI")
    await wr(dut, FCR, 0x05)
    eq(await peek(dut, IIR), 0xC2, "IIR THRE")
    await rx_drive(dut, frame(0x3C, 0x1B, parity=1 - par(0x3C, 0x1B)))
    eq(await peek(dut, IIR), 0xC6, "IIR RLS")
    await ClockCycles(dut.PCLK, 200)
    eq(await peek(dut, USR), 0x70, "USR")
    eq(await peek(dut, LSR), 0xE5, "LSR")
    for ier, code in ((0x0B, 0xC4), (0x0A, 0xC2), (0x08, 0xC0), (0x00, 0xC7), (0x04, 0xC6),
                      (0x03, 0xC4), (0x0F, 0xC6)):
        await wr(dut, IER, ier)
        eq(await peek(dut, IIR), code, f"IIR with IER={ier:#x}")
    await irq_is(dut, 1)
    eq(await rd(dut, IIR), 0xC6, "IIR")
    eq(await peek(dut, IIR), 0xC6, "IIR")
    eq(await rd(dut, LSR), 0xE5, "LSR")
    eq(await peek(dut, IIR), 0xC4, "IIR RDA")
    eq(await rd(dut, IIR), 0xC4, "IIR")
    await wr(dut, FCR, 0x41)
    eq(await peek(dut, IIR), 0xCC, "IIR CTI")
    eq(await rd(dut, IIR), 0xCC, "IIR")
    eq(await rd(dut, RBR), 0x3C, "RBR")
    eq(await peek(dut, IIR), 0xC2, "IIR THRE (flag survived other IIR reads)")
    eq(await rd(dut, IIR), 0xC2, "IIR")
    eq(await peek(dut, IIR), 0xC0, "IIR MSI")
    await irq_is(dut, 1)
    eq(await rd(dut, IIR), 0xC0, "IIR")
    eq(await rd(dut, MSR), 0x01, "MSR")
    eq(await peek(dut, IIR), 0xC7, "IIR BDI")
    await irq_is(dut, 1)
    eq(await rd(dut, USR), 0x50, "USR")
    eq(await peek(dut, IIR), 0xC1, "IIR none")
    eq(await peek(dut, USR), 0x10, "USR")
    await irq_is(dut, 0)


@cocotb.test()
async def t66_lcr_protection(dut):
    await setup(dut, 1, 3)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x5A)
    eq(await peek(dut, USR), 0x11, "USR")
    await wr(dut, LCR, 0x83)
    eq(await peek(dut, LCR), 0x83, "LCR accepted without LCRP")
    eq(await peek(dut, USR), 0x11, "USR")
    await wr(dut, CTL, 0x03)
    eq(await peek(dut, CTL), 0x03, "CTL")
    await wr(dut, 0x00, 0x55)
    eq(await peek(dut, 0x00), 0x01, "DLL refused")
    eq(await peek(dut, USR), 0x51, "BDET")
    eq(await peek(dut, IIR), 0x07, "IIR BDI")
    await irq_is(dut, 1)
    eq(await rd(dut, USR), 0x51, "USR")
    eq(await peek(dut, USR), 0x11, "BDET cleared")
    eq(await peek(dut, IIR), 0x01, "IIR")
    await irq_is(dut, 0)
    await wr(dut, 0x04, 0x66)
    eq(await peek(dut, 0x04), 0x00, "DLM refused")
    eq(await rd(dut, USR), 0x51, "USR")
    await wr(dut, DLF, 0x07)
    eq(await peek(dut, DLF), 0x00, "DLF refused")
    eq(await rd(dut, USR), 0x51, "USR")
    eq(await peek(dut, USR), 0x11, "USR")
    await wr(dut, LCR, 0x03)
    eq(await peek(dut, LCR), 0x83, "LCR refused")
    eq(await peek(dut, USR), 0x51, "USR")
    eq(await peek(dut, TFL), 1, "TFL")
    eq(await rd(dut, USR), 0x51, "USR")
    await wr(dut, SCR, 0x12)
    eq(await peek(dut, SCR), 0x12, "SCR not protected")
    await wr(dut, ADR, 0x34)
    eq(await peek(dut, ADR), 0x34, "ADR not protected")
    await wr(dut, RTO, 0x07)
    eq(await peek(dut, RTO), 0x07, "RTO not protected")
    eq(await peek(dut, USR), 0x11, "no BDET")
    await wr(dut, CTL, 0x01)
    await wr(dut, DLF, 0x03)
    eq(await peek(dut, DLF), 0x03, "DLF accepted without LCRP")
    await wr(dut, DLF, 0x00)
    eq(await peek(dut, USR), 0x11, "no BDET")
    await wr(dut, CTL, 0x03)
    await wr(dut, FCR, 0x01)
    eq(await peek(dut, USR), 0x10, "not busy")
    await wr(dut, DLF, 0x05)
    eq(await peek(dut, DLF), 0x05, "DLF accepted when idle")
    await wr(dut, DLF, 0x00)
    await wr(dut, 0x04, 0x00)
    await wr(dut, 0x00, 0x01)
    await wr(dut, LCR, 0x03)
    eq(await peek(dut, LCR), 0x03, "LCR accepted when idle")
    eq(await peek(dut, USR), 0x10, "no BDET")
    # busy because of the receiver
    await wr(dut, CTL, 0x02)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 30)
    await wr(dut, LCR, 0x1B)
    eq(await peek(dut, LCR), 0x03, "LCR refused while receiving")
    eq(await peek(dut, USR), 0x45, "USR")
    eq(await rd(dut, USR), 0x45, "USR")
    await ClockCycles(dut.PCLK, 200)
    eq(await peek(dut, USR), 0x09, "USR break wait")
    await wr(dut, LCR, 0x1B)
    eq(await peek(dut, LCR), 0x03, "LCR refused in break wait")
    eq(await peek(dut, USR), 0x49, "USR")
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 10)
    eq(await rd(dut, USR), 0x50, "USR")
    await wr(dut, LCR, 0x1B)
    eq(await peek(dut, LCR), 0x1B, "LCR accepted")
    eq(await peek(dut, USR), 0x10, "USR")


# ----------------------------------------------------------------------------- modem / loopback


@cocotb.test()
async def t70_msr(dut):
    await reset_dut(dut)
    await wr(dut, MCR, 0x0F)
    eq(await peek(dut, MCR), 0x0F, "MCR")
    eq(await peek(dut, MSR), 0x00, "MSR without loop")
    await wr(dut, MCR, 0x00)
    eq(await peek(dut, MSR), 0x00, "MSR")
    steps = ((0x12, 0x11, 0x10), (0x11, 0x23, 0x20), (0x14, 0x42, 0x40), (0x18, 0x8C, 0x80),
             (0x1F, 0xF3, 0xF0), (0x0F, 0x0F, 0x00))
    for mcr, before, after in steps:
        await wr(dut, MCR, mcr)
        eq(await peek(dut, MSR), before, f"MSR mcr={mcr:#x}")
        eq(await rd(dut, MSR), before, "MSR rd")
        eq(await peek(dut, MSR), after, "MSR after read")
    # deltas are sticky
    await wr(dut, MCR, 0x12)
    await wr(dut, MCR, 0x10)
    await wr(dut, MCR, 0x14)
    await wr(dut, MCR, 0x10)
    eq(await peek(dut, MSR), 0x05, "MSR sticky")
    await wr(dut, IER, 0x08)
    eq(await peek(dut, IIR), 0x00, "IIR MSI")
    await irq_is(dut, 1)
    eq(await rd(dut, MSR), 0x05, "MSR")
    eq(await peek(dut, MSR), 0x00, "MSR")
    eq(await peek(dut, IIR), 0x01, "IIR")
    await irq_is(dut, 0)
    # set and read at the same edge: the bit stays set
    await xfer(dut, 1, 0, 1, MCR, 0x12)
    await xfer(dut, 1, 1, 1, MCR, 0x12)
    await xfer(dut, 1, 1, 0, MSR)
    await xfer(dut, 0, 0, 0, MSR)
    eq(await peek(dut, MSR), 0x11, "set wins over read")
    eq(await rd(dut, MSR), 0x11, "MSR")
    eq(await peek(dut, MSR), 0x10, "MSR")
    # read one cycle later clears
    await xfer(dut, 1, 0, 1, MCR, 0x10)
    await xfer(dut, 1, 1, 1, MCR, 0x10)
    await xfer(dut, 0, 0, 0, MSR)
    await xfer(dut, 1, 1, 0, MSR)
    await Timer(1, "ns")
    eq(int(dut.PRDATA.value), 0x01, "MSR in read cycle")
    await xfer(dut, 0, 0, 0, MSR)
    eq(await peek(dut, MSR), 0x00, "MSR cleared")


@cocotb.test()
async def t71_loopback(dut):
    await setup(dut, 1, 3, fcr=0x01)
    await wr(dut, MCR, 0x10)
    task = cocotb.start_soon(rec_txd(dut, 560))
    for d in (0x00, 0xA7, 0xFF):
        await wr(dut, THR, d)
    r = await task
    assert all(r), "txd must stay 1 in loopback"
    eq(await peek(dut, RFL), 3, "RFL")
    eq(await peek(dut, USR), 0x10, "USR")
    eq(await rd(dut, LSR), 0x61, "LSR")
    for d in (0x00, 0xA7, 0xFF):
        eq(await rd(dut, RBR), d, "RBR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await wr(dut, LCR, 0x1B)
    await wr(dut, THR, 0x3D)
    await ClockCycles(dut.PCLK, 200)
    eq(await rd(dut, LSR), 0x61, "LSR")
    eq(await rd(dut, RBR), 0x3D, "RBR")
    # rxd_i is ignored in loopback
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 250)
    eq(await peek(dut, RFL), 0, "RFL")
    eq(await peek(dut, USR), 0x10, "USR")
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 10)
    # break control is looped back
    await wr(dut, LCR, 0x5B)
    task = cocotb.start_soon(rec_txd(dut, 200))
    r = await task
    assert all(r), "txd must stay 1 in loopback"
    eq(await peek(dut, USR), 0x09, "USR")
    eq(await peek(dut, LSR), 0xF9, "LSR")
    await wr(dut, LCR, 0x1B)
    await ClockCycles(dut.PCLK, 4)
    eq(await peek(dut, USR), 0x10, "USR")
    eq(await rd(dut, LSR), 0xF9, "LSR")
    eq(await rd(dut, RBR), 0x00, "RBR")
    eq(await peek(dut, RFL), 0, "RFL")
    # break control on the pin
    await wr(dut, MCR, 0x00)
    await wr(dut, LCR, 0x43)
    assert int(dut.txd_o.value) == 0, "break control"
    eq(await peek(dut, USR), 0x10, "USR")
    await wr(dut, THR, 0x81)
    r = await rec_txd(dut, 200)
    assert not any(r), "txd held low by BC"
    eq(await peek(dut, LSR), 0x60, "frame ran under break control")
    eq(await peek(dut, TFL), 0, "TFL")
    eq(await peek(dut, RFL), 0, "RFL")
    await wr(dut, MCR, 0x10)
    assert int(dut.txd_o.value) == 1, "loop forces txd high"
    await wr(dut, MCR, 0x00)
    assert int(dut.txd_o.value) == 0
    await wr(dut, LCR, 0x03)
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def t72_loopback_frac(dut):
    await setup(dut, 2, 3, dlf=8, fcr=0x01)
    await wr(dut, MCR, 0x10)
    for d in (0x5E, 0x00, 0xB1):
        await wr(dut, THR, d)
    await ClockCycles(dut.PCLK, 3 * 400 + 100)
    eq(await peek(dut, RFL), 3, "RFL")
    eq(await peek(dut, USR), 0x10, "USR")
    eq(await rd(dut, LSR), 0x61, "LSR")
    for d in (0x5E, 0x00, 0xB1):
        eq(await rd(dut, RBR), d, "RBR")
    eq(await peek(dut, LSR), 0x60, "LSR")


# ----------------------------------------------------------------------------- address detection


@cocotb.test()
async def t80_address_detect(dut):
    L = 0x2B
    await setup(dut, 1, L, fcr=0x01)
    await wr(dut, ADR, 0xA5)
    await wr(dut, CTL, 0x08)
    eq(await peek(dut, CTL), 0x08, "CTL")
    eq(await peek(dut, USR), 0x010, "USR")
    await rx_drive(dut, frame(0x11, L, parity=0))
    eq(await peek(dut, RFL), 0, "data discarded without match")
    eq(await peek(dut, USR), 0x010, "USR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await rx_drive(dut, frame(0x5A, L, parity=1))
    eq(await peek(dut, RFL), 0, "wrong address discarded")
    eq(await peek(dut, USR), 0x010, "USR")
    await rx_drive(dut, frame(0xA5, L, parity=1))
    eq(await peek(dut, RFL), 1, "address accepted")
    eq(await peek(dut, USR), 0x110, "MATCH")
    eq(await peek(dut, LSR), 0x61, "LSR")
    await rx_drive(dut, frame(0x22, L, parity=0))
    eq(await peek(dut, RFL), 2, "data accepted")
    await rx_drive(dut, frame(0x33, L, parity=0))
    eq(await peek(dut, RFL), 3, "data accepted")
    eq(await peek(dut, LSR), 0x61, "PE stored as 0 with AAD")
    for d in (0xA5, 0x22, 0x33):
        eq(await peek(dut, LSR), 0x61, "LSR")
        eq(await rd(dut, RBR), d, "RBR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    await wr(dut, CTL, 0x00)
    eq(await peek(dut, USR), 0x110, "MATCH holds")
    await wr(dut, ADR, 0x00)
    await wr(dut, ADR, 0xA5)
    await wr(dut, CTL, 0x08)
    eq(await peek(dut, USR), 0x110, "MATCH holds")
    await rx_drive(dut, frame(0xA4, L, parity=1))
    eq(await peek(dut, RFL), 0, "wrong address")
    eq(await peek(dut, USR), 0x010, "MATCH cleared")
    await rx_drive(dut, frame(0x44, L, parity=0))
    eq(await peek(dut, RFL), 0, "data discarded")
    eq(await peek(dut, LSR), 0x60, "LSR")
    # detection off
    await wr(dut, CTL, 0x00)
    await rx_drive(dut, frame(0x55, L, parity=0))
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await peek(dut, LSR), 0xE5, "PE reported without AAD")
    await rx_drive(dut, frame(0xA5, L, parity=1))
    eq(await peek(dut, RFL), 2, "RFL")
    eq(await peek(dut, USR), 0x010, "MATCH holds without AAD")
    eq(await rd(dut, LSR), 0xE5, "LSR")
    eq(await rd(dut, RBR), 0x55, "RBR")
    eq(await peek(dut, LSR), 0x61, "LSR")
    eq(await rd(dut, RBR), 0xA5, "RBR")
    # frames without parity follow MATCH
    await wr(dut, CTL, 0x08)
    await rx_drive(dut, frame(0xA5, L, parity=1))
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await peek(dut, USR), 0x110, "MATCH")
    await wr(dut, LCR, 0x03)
    await rx_drive(dut, frame(0x77, 3))
    eq(await peek(dut, RFL), 2, "RFL")
    await wr(dut, LCR, 0x1B)
    await rx_drive(dut, frame(0x01, 0x1B, parity=0))
    eq(await peek(dut, RFL), 3, "RFL")
    eq(await peek(dut, LSR), 0x61, "no PE with AAD")
    await wr(dut, LCR, L)
    await rx_drive(dut, frame(0x00, L, parity=1))
    eq(await peek(dut, RFL), 3, "RFL")
    eq(await peek(dut, USR), 0x010, "MATCH cleared")
    await wr(dut, LCR, 0x03)
    await rx_drive(dut, frame(0x78, 3))
    eq(await peek(dut, RFL), 3, "discarded")
    for d in (0xA5, 0x77, 0x01):
        eq(await peek(dut, LSR), 0x61, "LSR")
        eq(await rd(dut, RBR), d, "RBR")
    eq(await peek(dut, LSR), 0x60, "LSR")
    # all 8 bits of ADR are compared
    await wr(dut, LCR, 0x2A)
    await rx_drive(dut, frame(0x25, 0x2A, parity=1))
    eq(await peek(dut, RFL), 0, "7-bit char cannot match 0xA5")
    eq(await peek(dut, USR), 0x010, "USR")
    await wr(dut, ADR, 0x25)
    await rx_drive(dut, frame(0x25, 0x2A, parity=1))
    eq(await peek(dut, RFL), 1, "RFL")
    eq(await peek(dut, USR), 0x110, "USR")
    eq(await rd(dut, RBR), 0x25, "RBR")
    eq(await peek(dut, LSR), 0x60, "LSR")
