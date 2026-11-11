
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

RESET_VALS = [
    (0x00, 0x00), (0x04, 0x00), (0x08, 0x01), (0x0C, 0x00), (0x10, 0x00),
    (0x14, 0x60), (0x18, 0x00), (0x1C, 0x00), (0x20, 0x00), (0x24, 0x00),
    (0x28, 0x00), (0x2C, 0x04), (0x30, 0x10), (0x34, 0x00), (0x38, 0x00),
    (0x3C, 0x00), (0x40, 0x00), (0x44, 0x00), (0x7C, 0x00), (0x80, 0x00),
    (0x100, 0x00), (0x41C, 0x00), (0x800, 0x00), (0xFFC, 0x00),
]


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
async def do_reset(dut):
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
    await FallingEdge(dut.PCLK)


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
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    """Advance one cycle with PADDR=addr (no transfer) and return PRDATA."""
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    return int(dut.PRDATA.value)


async def peek_now(dut, addr):
    """Combinational look at a register in the current cycle (no transfer)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def idle(dut, n):
    await ClockCycles(dut.PCLK, n)
    await FallingEdge(dut.PCLK)


async def set_div(dut, div, lcr=0x00):
    await wr(dut, LCR, 0x80)
    await wr(dut, DLL, div & 0xFF)
    await wr(dut, DLM, (div >> 8) & 0xFF)
    await wr(dut, LCR, lcr)
    await idle(dut, 3)


async def setup(dut, div=1):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await do_reset(dut)
    if div:
        await set_div(dut, div)


def txd(dut):
    return int(dut.txd_o.value)


def irq(dut):
    return int(dut.IRQ.value)


def parity(d, W, lcr):
    x = bin(d & ((1 << W) - 1)).count("1") & 1
    if lcr & 0x20:
        return 0 if (lcr & 0x10) else 1
    return x if (lcr & 0x10) else 1 - x


def stop_ticks(lcr):
    if not (lcr & 4):
        return 16
    return 24 if (lcr & 3) == 0 else 32


def char_ticks(lcr):
    W = 5 + (lcr & 3)
    P = 1 if (lcr & 8) else 0
    return 16 * (1 + W + P) + stop_ticks(lcr)


def tx_wave(data, lcr, bit=16):
    W = 5 + (lcr & 3)
    bits = [0] + [(data >> i) & 1 for i in range(W)]
    if lcr & 8:
        bits.append(parity(data, W, lcr))
    w = []
    for b in bits:
        w += [b] * bit
    w += [1] * (stop_ticks(lcr) * bit // 16)
    return w


def all_lcrs():
    out = []
    for par in (0x00, 0x08, 0x18, 0x28, 0x38):
        for stb in (0, 4):
            for wls in range(4):
                out.append(par | stb | wls)
    return out


async def capture(dut, n, addr=None):
    if addr is not None:
        dut.PADDR.value = addr
    tx = []
    pr = []
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        tx.append(int(dut.txd_o.value))
        if addr is not None:
            pr.append(int(dut.PRDATA.value))
    return tx, pr


def rx_frame(data, lcr, par=None, stop=1, bc=1, stopn=16):
    W = 5 + (lcr & 3)
    runs = [(0, 16 * bc)]
    for i in range(W):
        runs.append(((data >> i) & 1, 16 * bc))
    if lcr & 8:
        runs.append((parity(data, W, lcr) if par is None else par, 16 * bc))
    runs.append((stop, stopn * bc))
    return runs


def flat(runs):
    out = []
    for v, n in runs:
        out += [v] * n
    return out


async def rx_runs(dut, runs):
    for v, n in runs:
        dut.rxd_i.value = v
        await ClockCycles(dut.PCLK, n)
        await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1


async def drive_levels(dut, levels):
    for v in levels:
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = v
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1


async def drive_watch(dut, levels, addr):
    dut.PADDR.value = addr
    seen = []
    for v in levels:
        await FallingEdge(dut.PCLK)
        seen.append(int(dut.PRDATA.value))
        dut.rxd_i.value = v
    return seen


async def send(dut, data, lcr, par=None, stop=1, bc=1):
    await rx_runs(dut, rx_frame(data, lcr, par, stop, bc))
    await idle(dut, 8)


async def watch_txd_high(dut, bad):
    while True:
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) != 1:
            bad.append(1)


async def wait_reg(dut, addr, mask, val, limit):
    for _ in range(limit):
        if ((await peek(dut, addr)) & mask) == val:
            return
    assert False, f"timeout waiting reg {addr:#x} == {val:#x}"


async def check_reset_vals(dut, transfer=False):
    for a, v in RESET_VALS:
        got = await peek(dut, a)
        assert got == v, f"reset value @{a:#x}: {got:#x} != {v:#x}"
        if transfer:
            got = await rd(dut, a)
            assert got == v, f"reset value (read) @{a:#x}: {got:#x} != {v:#x}"


# ----------------------------------------------------------------------------
# tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def t01_reset_values(dut):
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
    await check_reset_vals(dut)
    assert txd(dut) == 1
    assert irq(dut) == 0
    assert int(dut.PREADY.value) == 1
    # writes during reset are ignored
    await wr(dut, SCR, 0xFF)
    await wr(dut, LCR, 0x40)
    await wr(dut, IER, 0x0F)
    await check_reset_vals(dut)
    assert txd(dut) == 1
    assert irq(dut) == 0
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    await check_reset_vals(dut, transfer=True)
    await idle(dut, 5)
    await check_reset_vals(dut)
    assert txd(dut) == 1
    assert irq(dut) == 0
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def t02_registers(dut):
    await setup(dut, None)
    for a in (LSR, MSR, TFL, RFL, USR, 0x40, 0x7C, 0x400, 0x800, 0xFFC, 0x41C, 0x100):
        await wr(dut, a, 0xFF)
    await check_reset_vals(dut)
    assert int(dut.PREADY.value) == 1
    for reg, mask in ((SCR, 0xFF), (GLF, 0x0F), (RTO, 0x0F), (DLF, 0x0F),
                      (ADR, 0xFF), (IER, 0x8F), (MCR, 0x1F)):
        for p in (0xFF, 0xAA, 0x55, 0x96, 0x00):
            await wr(dut, reg, p)
            v = await rd(dut, reg)
            assert v == (p & mask), f"reg {reg:#x} wrote {p:#x} read {v:#x}"
            v = await peek(dut, reg)
            assert v == (p & mask)
    # independence
    vals = [(SCR, 0x11), (GLF, 2), (RTO, 3), (DLF, 4), (ADR, 0x55), (IER, 0x05),
            (MCR, 0x0A), (LCR, 0x1B)]
    for a, v in vals:
        await wr(dut, a, v)
    for a, v in vals:
        assert await rd(dut, a) == v
    await wr(dut, LCR, 0x9B)
    await wr(dut, DLL, 0x77)
    await wr(dut, DLM, 0x88)
    assert await rd(dut, DLL) == 0x77
    assert await rd(dut, DLM) == 0x88
    assert await peek(dut, TFL) == 0
    for a, v in vals:
        if a not in (IER, LCR):
            assert await rd(dut, a) == v
    assert await rd(dut, LCR) == 0x9B
    await wr(dut, LCR, 0x1B)
    assert await rd(dut, IER) == 0x05
    assert await rd(dut, RBR) == 0x00
    await wr(dut, IER, 0x0F)
    assert await rd(dut, IER) == 0x0F
    await wr(dut, LCR, 0x9B)
    assert await rd(dut, DLM) == 0x88
    assert await rd(dut, DLL) == 0x77
    await wr(dut, DLL, 0x00)
    await wr(dut, DLM, 0x00)
    await wr(dut, DLF, 0x00)
    assert await rd(dut, DLL) == 0
    assert await rd(dut, DLM) == 0
    await wr(dut, LCR, 0x1B)
    assert await rd(dut, IER) == 0x0F
    await wr(dut, IER, 0x00)
    await wr(dut, MCR, 0x00)
    for p in (0x3F, 0x2A, 0x15, 0xBF, 0x80, 0x00):
        await wr(dut, LCR, p)
        assert await rd(dut, LCR) == p
        assert txd(dut) == 1
    # CTL (no baud ticks: divisor is 0, so SBRK stays pending)
    await wr(dut, CTL, 0xFB)
    assert await rd(dut, CTL) == 0x0B
    await wr(dut, CTL, 0x00)
    assert await rd(dut, CTL) == 0x00
    await wr(dut, CTL, 0xFF)
    assert await rd(dut, CTL) == 0x0F
    await wr(dut, CTL, 0x00)
    assert await rd(dut, CTL) == 0x04
    await wr(dut, CTL, 0x0A)
    assert await rd(dut, CTL) == 0x0E
    await wr(dut, CTL, 0xF1)
    assert await rd(dut, CTL) == 0x05
    await idle(dut, 40)
    assert await rd(dut, CTL) == 0x05
    assert txd(dut) == 1
    # address decoding
    await wr(dut, 0x1D, 0xA1)
    assert await rd(dut, 0x1C) == 0xA1
    await wr(dut, 0x1E, 0xA2)
    assert await rd(dut, 0x1F) == 0xA2
    await wr(dut, 0xDEADB01C, 0xA3)
    assert await rd(dut, 0xFFFFF01F) == 0xA3
    assert await peek(dut, 0x7654301D) == 0xA3
    for a in (0x41C, 0x81C, 0x05C, 0x09C, 0x11C, 0x21C, 0xC1C):
        await wr(dut, a, 0x5E)
        assert await rd(dut, a) == 0
        assert await peek(dut, SCR) == 0xA3
    for a in (0x40, 0x400, 0x440, 0x800, 0xC00, 0x100, 0x200, 0x80):
        await wr(dut, a, 0x77)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, LSR) == 0x60
    # PRDATA follows PADDR without any transfer
    dut.PADDR.value = SCR
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0xA3
    dut.PADDR.value = RTO
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x03
    dut.PADDR.value = 0x40
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x00


@cocotb.test()
async def t03_tx_formats(dut):
    await setup(dut, 1)
    await wr(dut, FCR, 0x01)
    rng = random.Random(1234)
    for lcr in all_lcrs():
        a = rng.getrandbits(8)
        b = rng.getrandbits(8)
        await wr(dut, LCR, lcr)
        await wr(dut, CTL, 1)
        await wr(dut, THR, a)
        await wr(dut, THR, b)
        assert txd(dut) == 1
        await wr(dut, CTL, 0)
        assert txd(dut) == 1
        exp = tx_wave(a, lcr) + tx_wave(b, lcr) + [1] * 24
        tx, _ = await capture(dut, len(exp))
        assert tx == exp, f"tx waveform mismatch lcr={lcr:#x} a={a:#x} b={b:#x}"
        assert await peek(dut, TFL) == 0
        assert await peek(dut, LSR) == 0x60


@cocotb.test()
async def t04_tx_status_exact(dut):
    await setup(dut, 1)
    E = 112  # 5N1
    await wr(dut, THR, 0x15)
    assert await peek_now(dut, LSR) == 0x00
    assert await peek_now(dut, TFL) == 1
    assert await peek_now(dut, USR) == 0x11
    assert txd(dut) == 1
    assert await peek(dut, LSR) == 0x20
    assert txd(dut) == 0
    assert await peek_now(dut, TFL) == 0
    assert await peek_now(dut, USR) == 0x13
    dut.PADDR.value = LSR
    await idle(dut, E - 1)
    assert int(dut.PRDATA.value) == 0x20
    assert await peek_now(dut, USR) == 0x13
    assert await peek(dut, LSR) == 0x60
    assert await peek_now(dut, USR) == 0x10
    assert txd(dut) == 1


@cocotb.test()
async def t05_send_break(dut):
    await setup(dut, 1)
    await wr(dut, FCR, 0x01)
    for lcr, d in ((0x03, 0xA6), (0x0C, 0x13)):
        N = char_ticks(lcr)
        await wr(dut, LCR, lcr)
        await wr(dut, CTL, 0x05)
        assert await rd(dut, CTL) == 0x05
        await wr(dut, THR, d)
        await wr(dut, CTL, 0x01)
        assert await rd(dut, CTL) == 0x05
        await idle(dut, 40)
        assert txd(dut) == 1
        assert await rd(dut, CTL) == 0x05
        assert await peek(dut, TFL) == 1
        await wr(dut, CTL, 0x00)
        wave = tx_wave(d, lcr)
        exp = [0] * N + [1] * 32 + wave + [1] * 20
        tx, tfl = await capture(dut, len(exp), TFL)
        assert tx == exp, f"break waveform mismatch lcr={lcr:#x}"
        Eb = N + 32
        for j in range(len(tfl)):
            assert tfl[j] == (1 if j < Eb else 0), f"TFL during break j={j}"
        assert await rd(dut, CTL) == 0x00
        # break alone
        await wr(dut, CTL, 0x04)
        tx, usr = await capture(dut, Eb + 30, USR)
        assert tx == [0] * N + [1] * (32 + 30)
        for j in range(len(usr)):
            assert usr[j] == (0x13 if j < Eb else 0x10), f"USR during break j={j}"
        assert await rd(dut, CTL) == 0x00
        assert await peek(dut, LSR) == 0x60


@cocotb.test()
async def t06_break_control(dut):
    await setup(dut, 1)
    await wr(dut, LCR, 0x43)
    assert txd(dut) == 0
    await idle(dut, 3)
    assert txd(dut) == 0
    assert await rd(dut, LCR) == 0x43
    await wr(dut, LCR, 0x03)
    assert txd(dut) == 1
    await wr(dut, MCR, 0x10)
    await wr(dut, LCR, 0x43)
    assert txd(dut) == 1
    await idle(dut, 200)
    assert txd(dut) == 1
    assert await peek(dut, USR) == 0x09
    assert await peek(dut, RFL) == 1
    assert await rd(dut, LSR) == 0x79
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x00
    await idle(dut, 200)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, USR) == 0x09
    await wr(dut, LCR, 0x03)
    await idle(dut, 3)
    assert await peek(dut, USR) == 0x10
    await idle(dut, 200)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, LSR) == 0x60
    # BC during a real frame on the pin: pin forced low, frame continues
    await wr(dut, MCR, 0x00)
    await wr(dut, THR, 0xFF)
    await wr(dut, LCR, 0x43)
    assert txd(dut) == 0
    await idle(dut, 60)
    assert txd(dut) == 0
    await wr(dut, LCR, 0x03)
    assert txd(dut) == 1
    await idle(dut, 150)
    assert await peek(dut, LSR) == 0x60
    assert txd(dut) == 1


@cocotb.test()
async def t07_rx_formats(dut):
    await setup(dut, 1)
    rng = random.Random(77)
    for par in (0x00, 0x08, 0x18, 0x28, 0x38):
        for wls in range(4):
            lcr = par | wls | rng.choice((0, 4))
            W = 5 + wls
            mask = (1 << W) - 1
            await wr(dut, LCR, lcr)
            d = rng.getrandbits(8) & mask
            await send(dut, d, lcr)
            assert await peek(dut, RFL) == 1
            assert await rd(dut, LSR) == 0x61, f"lcr={lcr:#x}"
            assert await rd(dut, RBR) == d, f"lcr={lcr:#x}"
            assert await rd(dut, LSR) == 0x60
            assert await peek(dut, RFL) == 0
            if par:
                d = rng.getrandbits(8) & mask
                await send(dut, d, lcr, par=1 - parity(d, W, lcr))
                assert await peek(dut, LSR) == 0x65, f"lcr={lcr:#x}"
                assert await rd(dut, LSR) == 0x65, f"lcr={lcr:#x}"
                assert await rd(dut, LSR) == 0x61
                assert await rd(dut, RBR) == d
                assert await peek(dut, RFL) == 0
                assert await rd(dut, RBR) == 0
            assert await peek(dut, USR) == 0x10


@cocotb.test()
async def t08_rx_sampling_noise(dut):
    await setup(dut, 1)
    lcr = 0x1B
    await wr(dut, LCR, lcr)
    base = flat(rx_frame(0xA5, lcr)) + [1] * 12
    cases = [
        ((5, 16, 31, 48 + 6, 48 + 10, 144 + 6, 144 + 10, 160 + 6), 0xA5, 0, 0),
        ((32 + 7,), 0xA5, 0, 1),
        ((64 + 8,), 0xA5, 0, 1),
        ((128 + 9,), 0xA5, 0, 1),
        ((16 + 7, 16 + 8), 0xA4, 1, 1),
        ((80 + 8, 80 + 9), 0xB5, 1, 1),
        ((96 + 7, 96 + 9), 0x85, 1, 1),
        ((112 + 7, 112 + 8, 112 + 9), 0xE5, 1, 0),
        ((144 + 8,), 0xA5, 0, 1),
        ((144 + 7, 144 + 8, 144 + 9), 0xA5, 1, 0),
        ((160 + 9,), 0xA5, 0, 1),
        ((160 + 7,), 0xA5, 0, 1),
        ((9,), 0xA5, 0, 1),
        ((7,), 0xA5, 0, 1),
        ((8,), 0xA5, 0, 1),
        ((), 0xA5, 0, 0),
    ]
    assert await rd(dut, USR) == 0x10
    for flips, data, pe, ne in cases:
        lv = list(base)
        for i in flips:
            lv[i] ^= 1
        await drive_levels(dut, lv)
        assert await peek(dut, RFL) == 1, f"flips={flips}"
        u = await rd(dut, USR)
        assert u == (0x10 | (ne << 7)), f"flips={flips} usr={u:#x}"
        assert await rd(dut, USR) == 0x10
        v = await rd(dut, LSR)
        assert v == (0x61 | (pe << 2)), f"flips={flips} lsr={v:#x}"
        v = await rd(dut, RBR)
        assert v == data, f"flips={flips} rbr={v:#x}"
    # false starts
    for n in (8, 7, 3, 1):
        await drive_levels(dut, [0] * n + [1] * 40)
        assert await peek(dut, RFL) == 0, f"false start n={n}"
        assert await peek(dut, USR) == 0x10
        assert await peek(dut, LSR) == 0x60
    await idle(dut, 200)
    assert await peek(dut, RFL) == 0
    # noisy but valid start; rest of line is mark -> 0xFF with parity bit 1
    await drive_levels(dut, [0] * 9 + [1] * 200)
    assert await peek(dut, RFL) == 1
    assert await rd(dut, USR) == 0x90
    assert await rd(dut, LSR) == 0x65
    assert await rd(dut, RBR) == 0xFF
    assert await rd(dut, USR) == 0x10


@cocotb.test()
async def t09_rx_exact_timing(dut):
    await setup(dut, 1)
    await wr(dut, LCR, 0x03)
    levels = flat(rx_frame(0x5A, 0x03)) + [1] * 20
    m9 = 16 * 9 + 9
    seen = await drive_watch(dut, levels, RFL)
    for i in range(m9 + 4):
        assert seen[i] == 0, f"RFL early at {i}"
    for i in range(m9 + 4, len(seen)):
        assert seen[i] == 1, f"RFL late at {i}"
    assert await rd(dut, RBR) == 0x5A
    await idle(dut, 4)
    levels = flat(rx_frame(0xC3, 0x03)) + [1] * 20
    seen = await drive_watch(dut, levels, USR)
    for i in range(len(levels) - 2):
        assert ((seen[i + 2] >> 4) & 1) == levels[i], f"RXIN at {i}"
    for i in range(len(seen)):
        busy = 1 if (3 <= i <= m9 + 2) else 0
        assert ((seen[i] >> 2) & 1) == busy, f"RXBUSY at {i}"
        assert (seen[i] & 1) == busy, f"BUSY at {i}"
        assert (seen[i] & 0x1EA) == 0, f"USR other bits at {i}"
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xC3


@cocotb.test()
async def t10_rx_resync_break(dut):
    await setup(dut, 1)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    await wr(dut, LCR, 0x03)
    # a) framing error, next frame starts on the bad stop bit
    runs = rx_frame(0x3C, 0x03, stop=0)
    runs += [((0x55 >> i) & 1, 16) for i in range(8)]
    runs += [(1, 16)]
    await rx_runs(dut, runs)
    await idle(dut, 8)
    assert await peek(dut, RFL) == 2
    assert await peek(dut, USR) == 0x10
    assert await rd(dut, LSR) == 0xE9
    assert await rd(dut, RBR) == 0x3C
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x55
    assert await rd(dut, LSR) == 0x60
    # b) framing error followed by idle line -> extra 0xFF character
    await rx_runs(dut, rx_frame(0x81, 0x03, stop=0))
    await idle(dut, 200)
    assert await peek(dut, RFL) == 2
    assert await peek(dut, USR) == 0x10
    assert await rd(dut, LSR) == 0xE9
    assert await rd(dut, RBR) == 0x81
    assert await rd(dut, RBR) == 0xFF
    assert await rd(dut, LSR) == 0x60
    assert await rd(dut, USR) == 0x10
    # c) long break
    await rx_runs(dut, [(0, 460)])
    dut.rxd_i.value = 0
    assert await peek(dut, USR) == 0x09
    assert await peek(dut, RFL) == 1
    await rx_runs(dut, [(1, 6)])
    assert await peek(dut, USR) == 0x10
    await send(dut, 0x42, 0x03)
    assert await peek(dut, RFL) == 2
    assert await rd(dut, LSR) == 0xF9
    assert await rd(dut, RBR) == 0x00
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x42
    assert await rd(dut, LSR) == 0x60
    # d) break with parity enabled: no parity error
    await wr(dut, LCR, 0x0B)
    await rx_runs(dut, [(0, 176), (1, 60)])
    assert await peek(dut, RFL) == 1
    assert await peek(dut, USR) == 0x10
    assert await rd(dut, LSR) == 0xF9
    assert await rd(dut, RBR) == 0x00
    assert await rd(dut, LSR) == 0x60
    # e) zero data, parity bit 1, stop 0: FE + PE but not break (even parity)
    await wr(dut, LCR, 0x1B)
    await rx_runs(dut, [(0, 16 * 9), (1, 16), (0, 16), (1, 250)])
    assert await peek(dut, RFL) == 2
    assert await peek(dut, USR) == 0x10
    assert await rd(dut, LSR) == 0xED
    assert await rd(dut, RBR) == 0x00
    assert await rd(dut, LSR) == 0xE5
    assert await rd(dut, RBR) == 0xFF
    assert await rd(dut, LSR) == 0x60
    assert await peek(dut, RFL) == 0


@cocotb.test()
async def t11_rx_fifo_flags(dut):
    await setup(dut, 1)
    lcr = 0x0B
    await wr(dut, FCR, 0x01)
    await wr(dut, LCR, lcr)
    await send(dut, 0x11, lcr)
    await send(dut, 0x22, lcr, par=1 - parity(0x22, 8, lcr))
    await rx_runs(dut, rx_frame(0x33, lcr, stop=0))
    await rx_runs(dut, [(1, 200)])
    await send(dut, 0x44, lcr)
    assert await peek(dut, RFL) == 5
    assert await peek(dut, LSR) == 0xE1
    assert await rd(dut, LSR) == 0xE1
    assert await rd(dut, RBR) == 0x11
    assert await peek(dut, RFL) == 4
    assert await rd(dut, RBR) == 0x22
    assert await rd(dut, LSR) == 0xED
    assert await rd(dut, LSR) == 0xE1
    assert await rd(dut, RBR) == 0x33
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xFF
    assert await rd(dut, RBR) == 0x44
    assert await rd(dut, LSR) == 0x60
    assert await rd(dut, RBR) == 0x00
    assert await peek(dut, RFL) == 0
    # sticky bits survive FIFO clear and FIFOE change
    await send(dut, 0x22, lcr, par=1 - parity(0x22, 8, lcr))
    assert await peek(dut, LSR) == 0xE5
    await wr(dut, FCR, 0x03)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, LSR) == 0x64
    await wr(dut, FCR, 0x00)
    assert await peek(dut, LSR) == 0x64
    assert await rd(dut, LSR) == 0x64
    assert await rd(dut, LSR) == 0x60
    # still works afterwards (16450 mode)
    await send(dut, 0x9C, lcr)
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x9C


async def tout_case(dut, lcr, rto, L):
    await do_reset(dut)
    await set_div(dut, 1)
    await wr(dut, FCR, 0x41)
    await wr(dut, LCR, lcr)
    await wr(dut, RTO, rto)
    await wr(dut, IER, 0x01)
    d = 0x15
    await rx_runs(dut, rx_frame(d, lcr, stopn=8))
    dut.PADDR.value = RFL
    n = 0
    while True:
        await FallingEdge(dut.PCLK)
        n += 1
        if (int(dut.PRDATA.value) & 0x1F) == 1:
            break
        assert n < 20, "character not received"
    dut.PADDR.value = USR
    k = 0
    while True:
        await FallingEdge(dut.PCLK)
        k += 1
        if int(dut.PRDATA.value) & 0x20:
            break
        assert k <= L + 5, f"timeout flag late lcr={lcr:#x}"
    assert k == L + 1, f"timeout after {k} cycles, expected {L + 1} (lcr={lcr:#x})"
    assert await peek(dut, IIR) == 0xCC
    assert irq(dut) == 1
    assert await peek(dut, LSR) == 0x61
    await idle(dut, 3)
    await send(dut, d ^ 0x0A, lcr)
    assert (await peek(dut, USR)) & 0x20
    assert await peek(dut, RFL) == 2
    assert await peek(dut, IIR) == 0xCC
    assert await rd(dut, RBR) == d
    assert ((await peek_now(dut, USR)) & 0x20) == 0
    await idle(dut, L)
    assert (int(dut.PRDATA.value) & 0x20) == 0, "timeout flag too early after RBR read"
    await FallingEdge(dut.PCLK)
    assert (int(dut.PRDATA.value) & 0x20) == 0x20, "timeout flag late after RBR read"
    assert await peek(dut, IIR) == 0xCC
    await wr(dut, FCR, 0x43)
    assert await peek(dut, USR) == 0x10
    assert await peek(dut, RFL) == 0
    assert await peek(dut, IIR) == 0xC1
    await idle(dut, 2)
    assert irq(dut) == 0


@cocotb.test()
async def t12_timeout_exact(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await tout_case(dut, 0x00, 1, 112)
    await tout_case(dut, 0x1F, 2, 384)
    await tout_case(dut, 0x04, 1, 120)
    await tout_case(dut, 0x07, 3, 528)


@cocotb.test()
async def t13_timeout_misc(dut):
    await setup(dut, 1)
    # FIFOs disabled: no timeout
    await wr(dut, RTO, 1)
    await send(dut, 0x0A, 0x00)
    await idle(dut, 300)
    assert await peek(dut, USR) == 0x10
    assert await peek(dut, RFL) == 1
    await do_reset(dut)
    await set_div(dut, 1)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    await send(dut, 0x0A, 0x00)
    await idle(dut, 300)
    assert await peek(dut, USR) == 0x10
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, RTO, 1)
    dut.PADDR.value = USR
    await idle(dut, 112)
    assert (int(dut.PRDATA.value) & 0x20) == 0
    await FallingEdge(dut.PCLK)
    assert (int(dut.PRDATA.value) & 0x20) == 0x20
    assert await peek(dut, IIR) == 0xC1  # ERBFI = 0
    await wr(dut, RTO, 0)
    assert await peek(dut, USR) == 0x30
    await wr(dut, LCR, 0x1F)
    await idle(dut, 5)
    assert await peek(dut, USR) == 0x30
    await wr(dut, LCR, 0x00)
    await wr(dut, IER, 0x01)
    assert await peek(dut, IIR) == 0xC4  # RDA beats CTI
    await wr(dut, FCR, 0x81)
    assert await peek(dut, IIR) == 0xCC
    assert await rd(dut, RBR) == 0x0A
    assert await peek(dut, USR) == 0x10
    assert await peek(dut, IIR) == 0xC1


@cocotb.test()
async def t14_thre_flag(dut):
    await setup(dut, 1)
    assert await peek(dut, IIR) == 0x01
    assert irq(dut) == 0
    await wr(dut, IER, 0x02)
    assert await peek_now(dut, IIR) == 0x02
    assert irq(dut) == 0
    await FallingEdge(dut.PCLK)
    assert irq(dut) == 1
    assert await peek(dut, IIR) == 0x02
    assert await peek(dut, IIR) == 0x02
    assert await rd(dut, IIR) == 0x02
    assert await peek_now(dut, IIR) == 0x01
    assert irq(dut) == 1
    await FallingEdge(dut.PCLK)
    assert irq(dut) == 0
    assert await peek(dut, LSR) == 0x60
    assert await peek(dut, IIR) == 0x01
    await wr(dut, IER, 0x02)
    assert await peek(dut, IIR) == 0x02
    await wr(dut, IER, 0x00)
    assert await peek(dut, IIR) == 0x01
    await wr(dut, IER, 0x02)
    assert await peek(dut, IIR) == 0x02
    await wr(dut, CTL, 1)
    await wr(dut, THR, 0x55)
    assert await peek(dut, IIR) == 0x01
    await wr(dut, IER, 0x02)
    assert await peek(dut, IIR) == 0x01
    await idle(dut, 2)
    assert irq(dut) == 0
    await wr(dut, CTL, 0)
    assert await peek_now(dut, IIR) == 0x01
    assert await peek(dut, IIR) == 0x02
    await idle(dut, 2)
    assert irq(dut) == 1
    assert await rd(dut, IIR) == 0x02
    assert await peek(dut, IIR) == 0x01
    await idle(dut, 200)
    assert await peek(dut, IIR) == 0x01
    assert await peek(dut, LSR) == 0x60
    # FIFO mode
    await wr(dut, FCR, 0x01)
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, CTL, 1)
    await wr(dut, THR, 1)
    await wr(dut, THR, 2)
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, FCR, 0x05)
    assert await peek(dut, IIR) == 0xC2
    assert await rd(dut, IIR) == 0xC2
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, IER, 0x02)
    assert await peek(dut, IIR) == 0xC2
    await wr(dut, THR, 3)
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, THR, 4)
    await wr(dut, CTL, 0)
    await idle(dut, 100)
    assert await peek(dut, IIR) == 0xC1   # one entry taken, FIFO was not emptied yet
    await idle(dut, 100)
    assert await peek(dut, IIR) == 0xC2   # last entry taken
    await idle(dut, 200)
    assert await peek(dut, LSR) == 0x60


@cocotb.test()
async def t15_irq_priority(dut):
    await setup(dut, 1)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 1)
    await wr(dut, CTL, 0x03)
    await wr(dut, THR, 0x00)
    await wr(dut, LCR, 0x1B)
    assert await rd(dut, LCR) == 0x00
    await wr(dut, FCR, 0x05)
    await wr(dut, CTL, 0x00)
    await rx_runs(dut, rx_frame(0x0A, 0x00, stop=0))
    await idle(dut, 300)
    assert await peek(dut, RFL) == 2
    await wr(dut, MCR, 0x12)
    await idle(dut, 2)
    await wr(dut, MCR, 0x00)
    await idle(dut, 2)
    assert await peek(dut, IIR) == 0xC7
    await idle(dut, 1)
    assert irq(dut) == 1
    await wr(dut, IER, 0x0F)
    assert await peek(dut, IIR) == 0xC6
    assert await rd(dut, IIR) == 0xC6
    await wr(dut, IER, 0x0B)
    assert await peek(dut, IIR) == 0xC4
    await wr(dut, FCR, 0x41)
    assert await peek(dut, IIR) == 0xCC
    await wr(dut, FCR, 0x01)
    assert await peek(dut, IIR) == 0xC4
    await wr(dut, IER, 0x0A)
    assert await peek(dut, IIR) == 0xC2
    await wr(dut, IER, 0x08)
    assert await peek(dut, IIR) == 0xC0
    assert irq(dut) == 1
    await wr(dut, IER, 0x04)
    assert await peek(dut, IIR) == 0xC6
    await wr(dut, IER, 0x00)
    assert await peek(dut, IIR) == 0xC7
    await wr(dut, IER, 0x01)
    assert await peek(dut, IIR) == 0xC4
    await wr(dut, IER, 0x02)
    assert await peek(dut, IIR) == 0xC2
    await wr(dut, FCR, 0x41)
    await wr(dut, IER, 0x0F)
    assert await peek(dut, IIR) == 0xC6
    assert await rd(dut, LSR) == 0xE9
    assert await peek(dut, IIR) == 0xCC
    assert await rd(dut, RBR) == 0x0A
    assert await peek(dut, IIR) == 0xC2
    assert await rd(dut, IIR) == 0xC2
    assert await peek(dut, IIR) == 0xC0
    assert await rd(dut, MSR) == 0x01
    assert await peek(dut, IIR) == 0xC7
    assert irq(dut) == 1
    assert await rd(dut, USR) == 0x50
    assert await peek(dut, IIR) == 0xC1
    await idle(dut, 1)
    assert irq(dut) == 0
    assert await rd(dut, RBR) == 0x1F


@cocotb.test()
async def t16_rda_overrun_16450(dut):
    await setup(dut, 1)
    await wr(dut, LCR, 0x03)
    await wr(dut, IER, 0x01)
    assert await peek(dut, IIR) == 0x01
    await send(dut, 0x31, 0x03)
    assert await peek(dut, IIR) == 0x04
    assert irq(dut) == 1
    assert await rd(dut, IIR) == 0x04
    assert await rd(dut, RBR) == 0x31
    assert await peek(dut, IIR) == 0x01
    await idle(dut, 1)
    assert irq(dut) == 0
    await wr(dut, IER, 0x04)
    await send(dut, 0x41, 0x03)
    assert await peek(dut, IIR) == 0x01
    assert await peek(dut, LSR) == 0x61
    await send(dut, 0x42, 0x03)
    assert await peek(dut, RFL) == 1
    assert await peek(dut, IIR) == 0x06
    assert irq(dut) == 1
    assert await rd(dut, IIR) == 0x06
    assert await peek(dut, LSR) == 0x63
    assert await rd(dut, LSR) == 0x63
    assert await peek(dut, IIR) == 0x01
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x42
    assert await rd(dut, LSR) == 0x60
    assert await rd(dut, RBR) == 0x00
    await wr(dut, IER, 0x05)
    await send(dut, 0x43, 0x03)
    assert await peek(dut, IIR) == 0x04
    await send(dut, 0x44, 0x03)
    assert await peek(dut, IIR) == 0x06
    await wr(dut, IER, 0x01)
    assert await peek(dut, IIR) == 0x04
    await wr(dut, IER, 0x00)
    assert await peek(dut, IIR) == 0x01
    assert await rd(dut, RBR) == 0x44
    assert await rd(dut, LSR) == 0x62
    assert await rd(dut, LSR) == 0x60


@cocotb.test()
async def t17_ptime(dut):
    await setup(dut, 1)
    await wr(dut, CTL, 1)
    await wr(dut, FCR, 0x11)
    await wr(dut, IER, 0x82)
    assert await rd(dut, IER) == 0x82
    assert await peek(dut, IIR) == 0xC2
    assert await peek(dut, LSR) == 0x40
    await wr(dut, THR, 1)
    assert await peek(dut, IIR) == 0xC2
    assert await peek(dut, LSR) == 0x00
    await wr(dut, THR, 2)
    assert await peek(dut, IIR) == 0xC2
    await wr(dut, THR, 3)
    assert await peek(dut, IIR) == 0xC1
    for i in range(12):
        await wr(dut, THR, i)
    assert await peek(dut, TFL) == 15
    assert await peek(dut, LSR) == 0x00
    await wr(dut, THR, 0x77)
    assert await peek(dut, TFL) == 16
    assert await peek(dut, LSR) == 0x20
    assert await peek(dut, IIR) == 0xC1
    assert await peek(dut, USR) == 0x11
    await wr(dut, IER, 0x02)
    assert await peek(dut, LSR) == 0x00
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, IER, 0x82)
    assert await peek(dut, LSR) == 0x20
    await wr(dut, FCR, 0x25)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, IIR) == 0xC2
    assert await peek(dut, LSR) == 0x40
    for i in range(4):
        await wr(dut, THR, i)
        assert await peek(dut, IIR) == 0xC2
    await wr(dut, THR, 9)
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, FCR, 0x35)
    for i in range(8):
        await wr(dut, THR, i)
        assert await peek(dut, IIR) == 0xC2
    await wr(dut, THR, 9)
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, FCR, 0x05)
    assert await peek(dut, IIR) == 0xC2
    await wr(dut, THR, 9)
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, FCR, 0x11)
    assert await peek(dut, TFL) == 1
    assert await peek(dut, IIR) == 0xC2
    await wr(dut, THR, 9)
    await wr(dut, THR, 9)
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, FCR, 0x21)
    assert await peek(dut, IIR) == 0xC2
    # FIFOs off: not PTIME mode even with IER.PTIME = 1
    await wr(dut, FCR, 0x10)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, IIR) == 0x02
    assert await peek(dut, LSR) == 0x60
    await wr(dut, THR, 0x12)
    assert await peek(dut, IIR) == 0x01
    assert await peek(dut, LSR) == 0x00
    assert await rd(dut, IER) == 0x82


@cocotb.test()
async def t18_modem_status(dut):
    await setup(dut, 1)
    await wr(dut, MCR, 0x0F)
    await idle(dut, 2)
    assert await peek(dut, MSR) == 0x00
    await wr(dut, MCR, 0x10)
    await idle(dut, 2)
    assert await peek(dut, MSR) == 0x00
    await wr(dut, MCR, 0x12)
    assert await peek_now(dut, MSR) == 0x00
    assert await peek(dut, MSR) == 0x11
    assert await peek(dut, MSR) == 0x11
    assert await rd(dut, MSR) == 0x11
    assert await peek(dut, MSR) == 0x10
    await wr(dut, MCR, 0x11)
    await idle(dut, 1)
    assert await rd(dut, MSR) == 0x23
    assert await rd(dut, MSR) == 0x20
    await wr(dut, MCR, 0x14)
    await idle(dut, 1)
    assert await rd(dut, MSR) == 0x42
    assert await peek(dut, MSR) == 0x40
    await wr(dut, MCR, 0x18)
    await idle(dut, 1)
    assert await rd(dut, MSR) == 0x8C
    assert await peek(dut, MSR) == 0x80
    await wr(dut, MCR, 0x1F)
    await idle(dut, 1)
    assert await peek(dut, IIR) == 0x01
    assert await rd(dut, MSR) == 0xF3
    assert await rd(dut, MSR) == 0xF0
    await wr(dut, MCR, 0x0F)
    await idle(dut, 1)
    assert await rd(dut, MCR) == 0x0F
    await wr(dut, IER, 0x08)
    assert await peek(dut, IIR) == 0x00
    await idle(dut, 1)
    assert irq(dut) == 1
    assert await rd(dut, IIR) == 0x00
    assert await peek(dut, MSR) == 0x0F
    assert await rd(dut, MSR) == 0x0F
    assert await peek(dut, IIR) == 0x01
    assert await peek(dut, MSR) == 0x00
    await idle(dut, 1)
    assert irq(dut) == 0
    await wr(dut, MCR, 0x00)
    await wr(dut, MCR, 0x0F)
    await idle(dut, 2)
    assert await peek(dut, MSR) == 0x00
    # single delta sources
    await wr(dut, MCR, 0x14)
    await idle(dut, 1)
    assert await rd(dut, MSR) == 0x40
    await wr(dut, MCR, 0x10)
    await idle(dut, 1)
    assert await rd(dut, MSR) == 0x04
    await wr(dut, MCR, 0x18)
    await idle(dut, 1)
    assert await rd(dut, MSR) == 0x88
    await wr(dut, MCR, 0x11)
    await idle(dut, 1)
    assert await rd(dut, MSR) == 0x2A
    assert await rd(dut, MSR) == 0x20


@cocotb.test()
async def t19_glitch_filter(dut):
    await setup(dut, None)
    rng = random.Random(4242)
    for n in (1, 2, 3, 5, 8, 15, 0, 4):
        await wr(dut, GLF, n)
        assert await rd(dut, GLF) == n
        await idle(dut, 20)
        dut.PADDR.value = USR
        ff1 = 1
        s = 1
        f = 1
        c = 0
        levels = []
        v = 1
        for _ in range(60):
            v ^= 1
            levels += [v] * rng.randint(1, (n + 3) if n else 4)
        levels += [1] * (n + 6)
        idx = 0
        for v in levels:
            await FallingEdge(dut.PCLK)
            got = int(dut.PRDATA.value)
            exp = s if n == 0 else f
            assert got == (exp << 4), f"GLF={n} idx={idx} USR={got:#x} exp RXIN={exp}"
            dut.rxd_i.value = v
            ns = ff1
            if n == 0:
                f = s
                c = 0
            elif s == f:
                c = 0
            elif c >= n - 1:
                f = s
                c = 0
            else:
                c += 1
            ff1 = v
            s = ns
            idx += 1
        dut.rxd_i.value = 1
    # functional: glitches shorter than the filter are invisible to the receiver
    await set_div(dut, 1, 0x03)
    await idle(dut, 20)
    lv = flat(rx_frame(0xA5, 0x03)) + [1] * 24
    for i in (48 + 7, 48 + 8, 48 + 9, 80 + 2, 80 + 3, 80 + 4, 160 + 7, 160 + 8, 160 + 9):
        lv[i] ^= 1
    await drive_levels(dut, lv)
    await idle(dut, 8)
    assert await peek(dut, RFL) == 1
    assert await rd(dut, USR) == 0x10
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xA5
    await drive_levels(dut, [0] * 3 + [1] * 60)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, USR) == 0x10
    await idle(dut, 200)
    assert await peek(dut, RFL) == 0
    await send(dut, 0x3D, 0x03)
    await idle(dut, 8)
    assert await rd(dut, RBR) == 0x3D


@cocotb.test()
async def t20_address_detect(dut):
    await setup(dut, 1)
    lcr = 0x0B
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    await wr(dut, LCR, lcr)
    await wr(dut, CTL, 0x08)
    await wr(dut, ADR, 0xA5)
    assert await rd(dut, ADR) == 0xA5
    assert await rd(dut, CTL) == 0x08
    await send(dut, 0x10, lcr, par=0)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, USR) == 0x010
    await send(dut, 0x5A, lcr, par=1)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, USR) == 0x010
    await send(dut, 0x20, lcr, par=0)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, LSR) == 0x60
    await send(dut, 0xA5, lcr, par=1)
    assert await peek(dut, RFL) == 1
    assert await peek(dut, USR) == 0x110
    await send(dut, 0x77, lcr, par=0)
    assert await peek(dut, RFL) == 2
    await send(dut, 0x01, lcr, par=0)
    assert await peek(dut, RFL) == 3
    assert await peek(dut, USR) == 0x110
    await send(dut, 0x00, lcr, par=1)
    assert await peek(dut, USR) == 0x010
    await send(dut, 0x99, lcr, par=0)
    assert await peek(dut, RFL) == 3
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xA5
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x77
    assert await rd(dut, RBR) == 0x01
    assert await rd(dut, LSR) == 0x60
    assert await peek(dut, RFL) == 0
    # MATCH survives CTL / ADR writes; with AAD off parity errors are reported
    await send(dut, 0xA5, lcr, par=1)
    assert await peek(dut, USR) == 0x110
    await wr(dut, CTL, 0x00)
    assert await peek(dut, USR) == 0x110
    await wr(dut, ADR, 0x12)
    assert await peek(dut, USR) == 0x110
    await send(dut, 0x77, lcr, par=0)
    assert await peek(dut, RFL) == 2
    assert await peek(dut, USR) == 0x110
    assert await rd(dut, RBR) == 0xA5
    assert await rd(dut, LSR) == 0xE5
    assert await rd(dut, RBR) == 0x77
    assert await rd(dut, LSR) == 0x60
    # address char that does not match is accepted when AAD = 0, MATCH holds
    await send(dut, 0x13, lcr, par=1)
    assert await peek(dut, RFL) == 1
    assert await peek(dut, USR) == 0x110
    assert await rd(dut, RBR) == 0x13
    assert await rd(dut, LSR) == 0x64   # parity error (odd parity expects 0)
    # no-parity frames follow MATCH
    await wr(dut, CTL, 0x08)
    await wr(dut, LCR, 0x03)
    await send(dut, 0x31, 0x03)
    assert await peek(dut, RFL) == 1
    assert await rd(dut, RBR) == 0x31
    await wr(dut, LCR, lcr)
    await send(dut, 0x13, lcr, par=1)
    assert await peek(dut, USR) == 0x010
    assert await peek(dut, RFL) == 0
    await wr(dut, LCR, 0x03)
    await send(dut, 0x44, 0x03)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, LSR) == 0x60
    # 7-bit words: all 8 bits of ADR are compared
    await wr(dut, LCR, 0x0A)
    await wr(dut, ADR, 0xC1)
    await send(dut, 0x41, 0x0A, par=1)
    assert await peek(dut, USR) == 0x010
    assert await peek(dut, RFL) == 0
    await wr(dut, ADR, 0x41)
    await send(dut, 0x41, 0x0A, par=1)
    assert await peek(dut, USR) == 0x110
    assert await peek(dut, RFL) == 1
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x41


@cocotb.test()
async def t21_lcr_protection(dut):
    await setup(dut, 1)
    await wr(dut, FCR, 0x01)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x55)
    assert await peek(dut, USR) == 0x11
    await wr(dut, LCR, 0x80)
    assert await rd(dut, LCR) == 0x80
    assert await peek(dut, USR) == 0x11
    await wr(dut, CTL, 0x03)
    assert await rd(dut, CTL) == 0x03
    await wr(dut, DLL, 7)
    assert await rd(dut, DLL) == 0x01
    assert await peek(dut, TFL) == 1
    assert await peek(dut, USR) == 0x51
    assert await rd(dut, USR) == 0x51
    assert await peek(dut, USR) == 0x11
    await wr(dut, DLM, 9)
    assert await rd(dut, DLM) == 0x00
    assert await rd(dut, USR) == 0x51
    assert await rd(dut, USR) == 0x11
    await wr(dut, DLF, 5)
    assert await rd(dut, DLF) == 0x00
    assert await rd(dut, USR) == 0x51
    await wr(dut, LCR, 0x03)
    assert await peek(dut, IIR) == 0xC7
    await idle(dut, 1)
    assert irq(dut) == 1
    assert await rd(dut, LCR) == 0x80
    assert await rd(dut, USR) == 0x51
    assert await peek(dut, IIR) == 0xC1
    _c.start_soon(_dbg_trace(dut, ['PADDR', 'PSEL', 'PENABLE', 'PWRITE', 'PWDATA', 'lcr', 'lcrp', 'busy', 'dlm_try', 'ier_wr', 'bd_set', 'bdet', 'dlm'], 60))
    await wr(dut, SCR, 0x3C)
    await wr(dut, ADR, 0x21)
    await wr(dut, RTO, 7)
    await wr(dut, GLF, 0)
    await wr(dut, IER, 0x00)
    assert await rd(dut, SCR) == 0x3C
    assert await rd(dut, ADR) == 0x21
    assert await rd(dut, RTO) == 7
    assert await peek(dut, USR) == 0x11
    await wr(dut, CTL, 0x01)
    await wr(dut, DLF, 5)
    assert await rd(dut, DLF) == 5
    await wr(dut, DLF, 0)
    await wr(dut, LCR, 0x00)
    assert await rd(dut, LCR) == 0x00
    assert await peek(dut, USR) == 0x11
    await wr(dut, FCR, 0x05)
    await wr(dut, CTL, 0x03)
    assert await peek(dut, USR) == 0x10
    await wr(dut, LCR, 0x1B)
    assert await rd(dut, LCR) == 0x1B
    assert await peek(dut, USR) == 0x10
    # busy because the transmitter is sending
    await wr(dut, CTL, 0x02)
    await wr(dut, LCR, 0x03)
    assert await rd(dut, LCR) == 0x03
    await wr(dut, THR, 0xFF)
    await idle(dut, 5)
    await wr(dut, LCR, 0x1F)
    assert await rd(dut, LCR) == 0x03
    assert await rd(dut, USR) == 0x53
    await idle(dut, 200)
    assert await peek(dut, USR) == 0x10
    await wr(dut, LCR, 0x1F)
    assert await rd(dut, LCR) == 0x1F
    assert await peek(dut, USR) == 0x10
    # busy because the receiver is receiving
    task = cocotb.start_soon(rx_runs(dut, rx_frame(0x66, 0x1F)))
    await idle(dut, 30)
    await wr(dut, LCR, 0x03)
    assert await rd(dut, LCR) == 0x1F
    v = await rd(dut, USR)
    assert (v & 0x4F) == 0x45
    await task
    await idle(dut, 8)
    assert await rd(dut, RBR) == 0x66
    assert ((await peek(dut, USR)) & 0x4F) == 0x00


@cocotb.test()
async def t22_fifo_loopback(dut):
    await setup(dut, 1)
    bad = []
    cocotb.start_soon(watch_txd_high(dut, bad))
    await wr(dut, MCR, 0x10)
    await wr(dut, RTO, 0)
    await wr(dut, FCR, 0x01)
    await wr(dut, LCR, 0x03)
    # HTX in the middle of a frame
    await wr(dut, THR, 0xA7)
    await wr(dut, THR, 0x5C)
    await wr(dut, CTL, 1)
    await idle(dut, 400)
    assert await peek(dut, RFL) == 1
    assert await peek(dut, TFL) == 1
    assert await peek(dut, USR) == 0x11
    assert await peek(dut, LSR) == 0x01
    await wr(dut, CTL, 0)
    await idle(dut, 200)
    assert await peek(dut, RFL) == 2
    assert await peek(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xA7
    assert await rd(dut, RBR) == 0x5C
    # 16 deep, 17th write lost
    await wr(dut, CTL, 1)
    vals = [(i * 37 + 11) & 0xFF for i in range(17)]
    for i, v in enumerate(vals):
        await wr(dut, THR, v)
        assert await peek(dut, TFL) == min(i + 1, 16)
    assert await peek(dut, LSR) == 0x00
    assert await peek(dut, USR) == 0x11
    await wr(dut, CTL, 0)
    await idle(dut, 16 * 160 + 60)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, RFL) == 16
    assert await peek(dut, LSR) == 0x61
    assert await peek(dut, USR) == 0x10
    await idle(dut, 200)
    assert await peek(dut, RFL) == 16
    # RX overrun in FIFO mode: new character lost
    await wr(dut, THR, 0xEE)
    await idle(dut, 200)
    assert await peek(dut, RFL) == 16
    assert await peek(dut, LSR) == 0x63
    assert await rd(dut, LSR) == 0x63
    assert await peek(dut, LSR) == 0x61
    for i in range(16):
        assert await peek(dut, RFL) == 16 - i
        assert await rd(dut, RBR) == vals[i], f"fifo entry {i}"
    assert await peek(dut, RFL) == 0
    assert await rd(dut, LSR) == 0x60
    assert await rd(dut, RBR) == 0x00
    assert await peek(dut, RFL) == 0
    await wr(dut, THR, 0x5A)
    await idle(dut, 200)
    assert await peek(dut, RFL) == 1
    assert await rd(dut, RBR) == 0x5A
    # 16450 mode: one entry, replaced on a second write
    await wr(dut, FCR, 0x00)
    await wr(dut, CTL, 1)
    await wr(dut, THR, 0x21)
    await wr(dut, THR, 0x9D)
    assert await peek(dut, TFL) == 1
    await wr(dut, CTL, 0)
    await idle(dut, 400)
    assert await peek(dut, RFL) == 1
    assert await rd(dut, RBR) == 0x9D
    assert await rd(dut, LSR) == 0x60
    # clearing the TX FIFO does not disturb the frame in progress
    await wr(dut, FCR, 0x01)
    await wr(dut, THR, 0x36)
    await wr(dut, THR, 0x63)
    await wr(dut, FCR, 0x05)
    assert await peek(dut, TFL) == 0
    await idle(dut, 400)
    assert await peek(dut, RFL) == 1
    assert await rd(dut, RBR) == 0x36
    assert await peek(dut, LSR) == 0x60
    assert not bad, "txd_o must stay high in loopback"


@cocotb.test()
async def t23_fcr(dut):
    await setup(dut, 1)
    await wr(dut, MCR, 0x10)
    await wr(dut, RTO, 0)
    await wr(dut, LCR, 0x03)
    assert await peek(dut, IIR) == 0x01
    await wr(dut, FCR, 0x01)
    assert await peek(dut, IIR) == 0xC1
    assert await rd(dut, IIR) == 0xC1
    await wr(dut, FCR, 0x00)
    assert await peek(dut, IIR) == 0x01
    await wr(dut, FCR, 0xC1)
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, FCR, 0xC0)
    assert await peek(dut, IIR) == 0x01
    await wr(dut, CTL, 1)
    await wr(dut, THR, 1)
    assert await peek(dut, TFL) == 1
    await wr(dut, FCR, 0x06)
    assert await peek(dut, TFL) == 1
    await wr(dut, FCR, 0x00)
    assert await peek(dut, TFL) == 1
    await wr(dut, FCR, 0x01)
    assert await peek(dut, TFL) == 0
    for i in range(3):
        await wr(dut, THR, i)
    assert await peek(dut, TFL) == 3
    await wr(dut, FCR, 0x03)
    assert await peek(dut, TFL) == 3
    await wr(dut, FCR, 0x01)
    assert await peek(dut, TFL) == 3
    await wr(dut, FCR, 0x09)
    assert await peek(dut, TFL) == 3
    await wr(dut, FCR, 0x05)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, LSR) == 0x60
    await wr(dut, CTL, 0)
    await wr(dut, THR, 0xA1)
    await wr(dut, THR, 0xB2)
    await idle(dut, 400)
    assert await peek(dut, RFL) == 2
    await wr(dut, FCR, 0x05)
    assert await peek(dut, RFL) == 2
    await wr(dut, FCR, 0x01)
    assert await peek(dut, RFL) == 2
    await wr(dut, FCR, 0x03)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, LSR) == 0x60
    assert await rd(dut, RBR) == 0x00
    await wr(dut, THR, 0xC3)
    await idle(dut, 200)
    assert await peek(dut, RFL) == 1
    await wr(dut, FCR, 0x00)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, LSR) == 0x60
    await wr(dut, THR, 0xD4)
    await idle(dut, 200)
    assert await peek(dut, RFL) == 1
    await wr(dut, FCR, 0x01)
    assert await peek(dut, RFL) == 0
    # RX trigger levels
    await wr(dut, IER, 0x01)
    await wr(dut, CTL, 1)
    vals = [(i * 29 + 5) & 0xFF for i in range(14)]
    for v in vals:
        await wr(dut, THR, v)
    await wr(dut, FCR, 0xC1)
    assert await peek(dut, TFL) == 14
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, CTL, 0)
    await wait_reg(dut, RFL, 0x1F, 13, 14 * 160 + 100)
    assert await peek(dut, IIR) == 0xC1
    assert irq(dut) == 0
    await wait_reg(dut, RFL, 0x1F, 14, 300)
    assert await peek(dut, IIR) == 0xC4
    await idle(dut, 50)
    assert irq(dut) == 1
    await wr(dut, FCR, 0x81)
    assert await peek(dut, IIR) == 0xC4
    k = 0
    for _ in range(6):
        assert await rd(dut, RBR) == vals[k]
        k += 1
    assert await peek(dut, RFL) == 8
    assert await peek(dut, IIR) == 0xC4
    assert await rd(dut, RBR) == vals[k]
    k += 1
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, FCR, 0x41)
    assert await peek(dut, IIR) == 0xC4
    for _ in range(3):
        assert await rd(dut, RBR) == vals[k]
        k += 1
    assert await peek(dut, IIR) == 0xC4
    assert await rd(dut, RBR) == vals[k]
    k += 1
    assert await peek(dut, IIR) == 0xC1
    await wr(dut, FCR, 0x01)
    assert await peek(dut, IIR) == 0xC4
    for _ in range(2):
        assert await rd(dut, RBR) == vals[k]
        k += 1
    assert await peek(dut, IIR) == 0xC4
    assert await rd(dut, RBR) == vals[k]
    assert await peek(dut, IIR) == 0xC1
    assert await peek(dut, RFL) == 0


async def tx_check(dut, lcr, bit, datas):
    await wr(dut, LCR, lcr)
    exp = []
    for d in datas:
        exp += tx_wave(d, lcr, bit)
    task = cocotb.start_soon(capture(dut, len(exp) + bit + 80))
    for d in datas:
        await wr(dut, THR, d)
    tx, _ = await task
    assert 0 in tx, "no start bit seen"
    i0 = tx.index(0)
    assert i0 + len(exp) + 20 <= len(tx), "frame started too late"
    assert tx[i0:i0 + len(exp) + 20] == exp + [1] * 20, f"waveform mismatch bit={bit}"


@cocotb.test()
async def t24_baud(dut):
    await setup(dut, None)
    # divisor 0: nothing is sent
    await wr(dut, THR, 0x00)
    await idle(dut, 100)
    assert txd(dut) == 1
    assert await peek(dut, TFL) == 1
    assert await peek(dut, LSR) == 0x00
    await set_div(dut, 1)
    await idle(dut, 200)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, LSR) == 0x60
    await wr(dut, FCR, 0x01)
    await set_div(dut, 3)
    await tx_check(dut, 0x1B, 48, [0x4D, 0xB2])
    await tx_check(dut, 0x04, 48, [0x15])
    # receive at divisor 3
    await wr(dut, LCR, 0x03)
    await send(dut, 0xD6, 0x03, bc=3)
    await idle(dut, 30)
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xD6
    await set_div(dut, 2)
    await wr(dut, DLF, 7)
    await tx_check(dut, 0x1F, 39, [0x93, 0x6C])
    # loopback with a fractional divisor
    await wr(dut, MCR, 0x10)
    for d in (0x81, 0x7E, 0x35):
        await wr(dut, THR, d)
    await idle(dut, 3 * 470 + 100)
    assert await peek(dut, RFL) == 3
    for d in (0x81, 0x7E, 0x35):
        assert await rd(dut, LSR) == 0x61
        assert await rd(dut, RBR) == d
    await wr(dut, MCR, 0x00)
    await set_div(dut, 5)
    await wr(dut, DLF, 15)
    await tx_check(dut, 0x00, 95, [0x0A])
    await wr(dut, DLF, 1)
    await tx_check(dut, 0x00, 81, [0x16])
    # 16-bit divisor with fraction: measure the start bit
    await set_div(dut, 0x0101)
    await wr(dut, DLF, 5)
    task = cocotb.start_soon(capture(dut, 4600))
    await wr(dut, THR, 0x1F)
    tx, _ = await task
    assert 0 in tx
    i0 = tx.index(0)
    assert i0 < 300
    n = 0
    while i0 + n < len(tx) and tx[i0 + n] == 0:
        n += 1
    assert n == 16 * 257 + 5, f"start bit length {n}"
    assert all(v == 1 for v in tx[i0 + n:])


@cocotb.test()
async def t25_lcr_capture(dut):
    await setup(dut, 1)
    await wr(dut, LCR, 0x03)
    task = cocotb.start_soon(capture(dut, 260))
    await wr(dut, THR, 0xC5)
    await wr(dut, LCR, 0x1C)
    tx, _ = await task
    assert 0 in tx
    i0 = tx.index(0)
    exp = tx_wave(0xC5, 0x03) + [1] * 40
    assert tx[i0:i0 + len(exp)] == exp
    task = cocotb.start_soon(capture(dut, 260))
    await wr(dut, THR, 0xC5)
    tx, _ = await task
    assert 0 in tx
    i0 = tx.index(0)
    exp = tx_wave(0xC5, 0x1C) + [1] * 40
    assert tx[i0:i0 + len(exp)] == exp
    # receiver side
    await wr(dut, LCR, 0x03)
    task = cocotb.start_soon(rx_runs(dut, rx_frame(0xB7, 0x03)))
    await idle(dut, 40)
    await wr(dut, LCR, 0x18)
    await task
    await idle(dut, 8)
    assert await peek(dut, RFL) == 1
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xB7
    await send(dut, 0x13, 0x18)
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x13


async def raw(dut, psel, pen, pwr, addr, data=0):
    dut.PSEL.value = psel
    dut.PENABLE.value = pen
    dut.PWRITE.value = pwr
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)


@cocotb.test()
async def t26_no_side_effects(dut):
    await setup(dut, 1)
    lcr = 0x0B
    await wr(dut, LCR, lcr)
    await send(dut, 0x22, lcr, par=1 - parity(0x22, 8, lcr))
    assert await peek(dut, LSR) == 0x65
    assert await peek(dut, LSR) == 0x65
    assert await peek(dut, RBR) == 0x22
    assert await peek(dut, RBR) == 0x22
    await FallingEdge(dut.PCLK)
    await raw(dut, 1, 0, 0, LSR)
    await raw(dut, 1, 0, 0, RBR)
    await raw(dut, 0, 1, 0, LSR)
    await raw(dut, 0, 1, 0, RBR)
    await raw(dut, 0, 1, 0, USR)
    await raw(dut, 0, 0, 0, RBR)
    await raw(dut, 1, 1, 1, LSR, 0xFF)
    await raw(dut, 0, 0, 0, 0)
    await raw(dut, 1, 0, 1, SCR, 0x99)
    await raw(dut, 0, 1, 1, SCR, 0x99)
    await raw(dut, 0, 0, 1, SCR, 0x99)
    await raw(dut, 1, 1, 0, SCR, 0x99)
    await raw(dut, 0, 0, 0, 0)
    assert await peek(dut, SCR) == 0x00
    assert await peek(dut, LSR) == 0x65
    assert await peek(dut, RFL) == 1
    assert await peek(dut, TFL) == 0
    await wr(dut, LCR, 0x8B)
    assert await rd(dut, 0x00) == 0x01
    assert await rd(dut, 0x04) == 0x00
    assert await peek(dut, RFL) == 1
    await wr(dut, LCR, lcr)
    assert await rd(dut, RFL) == 1
    assert await rd(dut, IIR) == 0x01
    assert await rd(dut, SCR) == 0x00
    assert await peek(dut, LSR) == 0x65
    assert await rd(dut, RBR) == 0x22
    assert await peek(dut, RFL) == 0
    assert await rd(dut, LSR) == 0x64
    assert await rd(dut, LSR) == 0x60
    assert await rd(dut, RBR) == 0x00


@cocotb.test()
async def t27_loopback_formats(dut):
    await setup(dut, 1)
    bad = []
    cocotb.start_soon(watch_txd_high(dut, bad))
    rng = random.Random(99)
    await wr(dut, MCR, 0x10)
    await wr(dut, RTO, 0)
    await wr(dut, FCR, 0x01)
    for lcr in rng.sample(all_lcrs(), 10):
        W = 5 + (lcr & 3)
        mask = (1 << W) - 1
        await wr(dut, LCR, lcr)
        ds = [rng.getrandbits(8) for _ in range(3)]
        for d in ds:
            await wr(dut, THR, d)
        await idle(dut, 3 * char_ticks(lcr) + 60)
        assert await peek(dut, RFL) == 3, f"lcr={lcr:#x}"
        assert await peek(dut, USR) == 0x10
        for d in ds:
            assert await rd(dut, LSR) == 0x61, f"lcr={lcr:#x}"
            assert await rd(dut, RBR) == (d & mask), f"lcr={lcr:#x}"
        assert await rd(dut, LSR) == 0x60
        assert await rd(dut, USR) == 0x10
    assert not bad


@cocotb.test()
async def t28_async_reset(dut):
    await setup(dut, 1)
    await wr(dut, SCR, 0xA5)
    await wr(dut, MCR, 0x0F)
    await wr(dut, GLF, 5)
    await wr(dut, RTO, 9)
    await wr(dut, ADR, 0x77)
    await wr(dut, IER, 0x05)
    await wr(dut, LCR, 0x5B)
    await wr(dut, FCR, 0x01)
    await wr(dut, CTL, 0x0B)
    await wr(dut, THR, 0x12)
    await wr(dut, LCR, 0x00)
    await idle(dut, 2)
    assert txd(dut) == 0
    assert irq(dut) == 1
    assert await peek(dut, TFL) == 1
    assert await peek(dut, LCR) == 0x5B
    await RisingEdge(dut.PCLK)
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert txd(dut) == 1
    assert irq(dut) == 0
    assert await peek_now(dut, SCR) == 0x00
    assert await peek_now(dut, TFL) == 0x00
    assert await peek_now(dut, USR) == 0x10
    assert await peek_now(dut, LCR) == 0x00
    await FallingEdge(dut.PCLK)
    await check_reset_vals(dut)
    await wr(dut, SCR, 0x5A)
    await wr(dut, IER, 0x02)
    await check_reset_vals(dut)
    assert irq(dut) == 0
    assert txd(dut) == 1
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    await check_reset_vals(dut)
    # still functional after reset
    await set_div(dut, 1)
    await wr(dut, LCR, 0x03)
    await wr(dut, CTL, 1)
    await wr(dut, THR, 0x96)
    await wr(dut, CTL, 0)
    exp = tx_wave(0x96, 0x03) + [1] * 20
    tx, _ = await capture(dut, len(exp))
    assert tx == exp
    await send(dut, 0x69, 0x03)
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x69
