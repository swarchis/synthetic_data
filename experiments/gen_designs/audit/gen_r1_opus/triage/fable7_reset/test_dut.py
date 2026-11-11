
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
from cocotb.triggers import FallingEdge, RisingEdge, Timer, with_timeout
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

RESET_VALS = (
    (0x00, 0x00), (0x04, 0x00), (0x08, 0x01), (0x0C, 0x00), (0x10, 0x00),
    (0x14, 0x60), (0x18, 0x00), (0x1C, 0x00), (0x20, 0x00), (0x24, 0x00),
    (0x28, 0x00), (0x2C, 0x04), (0x30, 0x10), (0x34, 0x00), (0x38, 0x00),
    (0x3C, 0x00),
    (0x40, 0), (0x44, 0), (0x7C, 0), (0x80, 0), (0x100, 0), (0x400, 0),
    (0x800, 0), (0xFFC, 0), (0x41C, 0), (0x814, 0), (0x42C, 0), (0x830, 0),
)


# ----------------------------------------------------------------------------
# basic helpers
# ----------------------------------------------------------------------------
async def fe(dut, n=1):
    for _ in range(n):
        await FallingEdge(dut.PCLK)


async def init(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    for _ in range(3):
        await RisingEdge(dut.PCLK)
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
    v = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return v


async def peek(dut, addr):
    """Combinational look at a register (PSEL = 0, so no side effect)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def expect(dut, addr, val, msg=""):
    v = await peek(dut, addr)
    assert v == val, f"{msg}: reg {addr:#x} = {v:#x}, expected {val:#x}"


async def expect_rd(dut, addr, val, msg=""):
    v = await rd(dut, addr)
    assert v == val, f"{msg}: read {addr:#x} = {v:#x}, expected {val:#x}"


def txd(dut):
    return int(dut.txd_o.value)


def irq(dut):
    return int(dut.IRQ.value)


async def baud(dut, d, lcr, dlf=0):
    await wr(dut, LCR, 0x80)
    await wr(dut, 0x00, d & 0xFF)
    await wr(dut, 0x04, (d >> 8) & 0xFF)
    await wr(dut, DLF, dlf)
    await wr(dut, LCR, lcr)


# ----------------------------------------------------------------------------
# frame model
# ----------------------------------------------------------------------------
def nW(lcr):
    return 5 + (lcr & 3)


def nP(lcr):
    return 1 if lcr & 8 else 0


def nS(lcr):
    if not lcr & 4:
        return 16
    return 24 if (lcr & 3) == 0 else 32


def nT(lcr):
    return 16 * (1 + nW(lcr) + nP(lcr)) + nS(lcr)


def wmask(lcr):
    return (1 << nW(lcr)) - 1


def par_bit(lcr, data):
    d = data & wmask(lcr)
    x = bin(d).count("1") & 1
    if lcr & 0x20:
        return 0 if lcr & 0x10 else 1
    return x if lcr & 0x10 else 1 - x


def frame_runs(lcr, data):
    r = [(0, 16)]
    for i in range(nW(lcr)):
        r.append(((data >> i) & 1, 16))
    if nP(lcr):
        r.append((par_bit(lcr, data), 16))
    r.append((1, nS(lcr)))
    return r


def frame_bits(lcr, data, par=None, stop=1):
    bits = [0] + [(data >> i) & 1 for i in range(nW(lcr))]
    if nP(lcr):
        bits.append(par_bit(lcr, data) if par is None else par)
    bits.append(stop)
    return bits


def rle(s):
    out = []
    for v in s:
        if out and out[-1][0] == v:
            out[-1][1] += 1
        else:
            out.append([v, 1])
    return [(a, b) for a, b in out]


def merge(runs):
    out = []
    for l, n in runs:
        if out and out[-1][0] == l:
            out[-1][1] += n
        else:
            out.append([l, n])
    return [(a, b) for a, b in out]


async def capture(dut, n):
    out = []
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        out.append(txd(dut))
    return out


async def expect_wave(dut, runs_ticks, d=1, dlf=0, label=""):
    exp = merge([(l, t * d + (t // 16) * dlf) for l, t in runs_ticks])
    total = sum(n for _, n in exp)
    samples = await capture(dut, total + 40 * d + 3 * dlf + 10)
    runs = rle(samples)
    lead = 0
    if runs[0][0] == 1:
        lead = runs[0][1]
        runs = runs[1:]
    assert lead <= d + 2, f"{label}: frame started late ({lead})"
    assert len(runs) == len(exp), f"{label}: runs {runs} expected {exp}"
    for i in range(len(exp) - 1):
        assert runs[i] == exp[i], f"{label}: run {i} {runs[i]} expected {exp[i]} ({runs} vs {exp})"
    assert runs[-1][0] == exp[-1][0] and runs[-1][1] >= exp[-1][1], f"{label}: last run {runs[-1]} vs {exp[-1]}"


async def drive_bits(dut, bits, cpb):
    for b in bits:
        dut.rxd_i.value = b
        await fe(dut, cpb)
    dut.rxd_i.value = 1


async def drive_seq(dut, seq):
    for v in seq:
        dut.rxd_i.value = v
        await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1


async def send(dut, lcr, data, cpb=16, par=None, stop=1):
    await drive_bits(dut, frame_bits(lcr, data, par, stop), cpb)


async def check_reset_vals(dut, msg, skip=None):
    for a, v in RESET_VALS:
        if skip is not None and a == skip:
            continue
        await FallingEdge(dut.PCLK)
        await expect(dut, a, v, msg)
    assert txd(dut) == 1, msg
    assert irq(dut) == 0, msg
    assert int(dut.PREADY.value) == 1, msg


# ----------------------------------------------------------------------------
# tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def t01_reset_values(dut):
    await init(dut)
    await check_reset_vals(dut, "after reset")
    for a, v in RESET_VALS:
        await expect_rd(dut, a, v, "read transfer after reset")
        assert int(dut.PREADY.value) == 1
    await check_reset_vals(dut, "after reads")
    await fe(dut, 20)
    assert txd(dut) == 1 and irq(dut) == 0


@cocotb.test()
async def t02_async_reset(dut):
    await init(dut)
    await baud(dut, 1, 0x03)
    await wr(dut, SCR, 0xA5)
    await wr(dut, ADR, 0x3C)
    await wr(dut, RTO, 0x09)
    await wr(dut, MCR, 0x0F)
    _c.start_soon(_dbg_trace(dut, ['PADDR', 'PSEL', 'PENABLE', 'PWRITE', 'PWDATA', 'fifoe', 'ptime', 'ier', 'tx_count', 'tx_busy', 'tx_going_empty', 'thre_ip', 'iid', 'IRQ', 'thr_wr'], 200))
    await wr(dut, IER, 0x8F)
    await wr(dut, FCR, 0x01)
    await wr(dut, CTL, 0x0A)
    await wr(dut, THR, 0x00)
    await wr(dut, THR, 0x00)
    await wr(dut, THR, 0x00)
    await fe(dut, 20)
    assert txd(dut) == 0
    await wr(dut, IER, 0x02)
    await wr(dut, FCR, 0x00)
    await wr(dut, THR, 0x00)
    await fe(dut, 30)
    assert txd(dut) == 0
    assert irq(dut) == 1
    await RisingEdge(dut.PCLK)
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert txd(dut) == 1, "txd must go to 1 asynchronously on reset"
    assert irq(dut) == 0, "IRQ must clear asynchronously on reset"
    await expect(dut, SCR, 0x00, "async reset of SCR")
    await fe(dut, 2)
    await check_reset_vals(dut, "during reset")
    await wr(dut, SCR, 0x77)
    await wr(dut, LCR, 0x40)
    await expect(dut, SCR, 0x00, "write during reset")
    assert txd(dut) == 1
    await check_reset_vals(dut, "during reset 2")
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    await check_reset_vals(dut, "after second reset")
    for _ in range(60):
        await FallingEdge(dut.PCLK)
        assert txd(dut) == 1
    await check_reset_vals(dut, "later after second reset")


@cocotb.test()
async def t03_registers(dut):
    await init(dut)
    await wr(dut, SCR, 0xA5)
    await expect(dut, SCR, 0xA5, "SCR")
    await wr(dut, 0xABCDE01F, 0xFFFFFF5A)
    for a in (0x1C, 0x1D, 0x1E, 0x1F, 0x7654301E, 0xFFFFF01C):
        await FallingEdge(dut.PCLK)
        await expect(dut, a, 0x5A, "address bits ignored")
    for a in (0x41C, 0x81C, 0x21C, 0x11C, 0x9C, 0x5C, 0xC1C, 0x40, 0x3C0):
        await FallingEdge(dut.PCLK)
        await expect(dut, a, 0, "unmapped")
        await wr(dut, a, 0xFF)
        await expect(dut, SCR, 0x5A, "unmapped write")
    await check_reset_vals(dut, "other registers untouched", SCR)

    # setup phase only / no PSEL: no write
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PWRITE.value = 1
    dut.PENABLE.value = 0
    dut.PADDR.value = SCR
    dut.PWDATA.value = 0x11
    await fe(dut, 3)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await fe(dut, 3)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await fe(dut, 1)
    await expect(dut, SCR, 0x5A, "no write without PSEL&PENABLE")
    dut.PWDATA.value = 0x22
    await expect_rd(dut, SCR, 0x5A, "read")
    await expect(dut, SCR, 0x5A, "read must not write")

    # masks
    await wr(dut, LCR, 0x7F)
    await expect(dut, LCR, 0x7F, "LCR")
    assert txd(dut) == 0, "break control forces txd low"
    await wr(dut, LCR, 0x3F)
    await expect(dut, LCR, 0x3F, "LCR")
    assert txd(dut) == 1
    await wr(dut, IER, 0xFF)
    await expect(dut, IER, 0x8F, "IER mask")
    await wr(dut, IER, 0x70)
    await expect(dut, IER, 0x00, "IER mask")
    await wr(dut, MCR, 0xFF)
    await expect(dut, MCR, 0x1F, "MCR mask")
    assert txd(dut) == 1
    await wr(dut, MCR, 0xE0)
    await expect(dut, MCR, 0x00, "MCR mask")
    await wr(dut, GLF, 0xFF)
    await expect(dut, GLF, 0x0F, "GLF mask")
    await wr(dut, GLF, 0xF0)
    await expect(dut, GLF, 0x00, "GLF mask")
    await wr(dut, RTO, 0xFF)
    await expect(dut, RTO, 0x0F, "RTO mask")
    await wr(dut, RTO, 0x00)
    await expect(dut, RTO, 0x00, "RTO")
    await wr(dut, DLF, 0xFA)
    await expect(dut, DLF, 0x0A, "DLF mask")
    await wr(dut, ADR, 0xFF)
    await expect(dut, ADR, 0xFF, "ADR")

    vals = ((SCR, 0x5A), (ADR, 0xC3), (GLF, 0x6), (RTO, 0x9), (DLF, 0xA),
            (MCR, 0x0D), (IER, 0x05), (LCR, 0x1B))
    for a, v in vals:
        await wr(dut, a, v)
    for a, v in vals:
        await FallingEdge(dut.PCLK)
        await expect(dut, a, v, "independent registers")
    await expect(dut, 0x00, 0x00, "RBR empty")

    # THR write with D = 0 stays in the FIFO
    await wr(dut, 0x00, 0x77)
    await expect(dut, TFL, 1, "TFL")
    await expect(dut, LSR, 0x00, "LSR with TX data")
    await expect(dut, USR, 0x11, "USR busy")
    await FallingEdge(dut.PCLK)
    await expect(dut, 0x00, 0x00, "THR not readable")

    # read-only registers
    await FallingEdge(dut.PCLK)
    msr0 = await peek(dut, MSR)
    for a in (LSR, MSR, TFL, RFL, USR):
        await wr(dut, a, 0xFF)
    await expect(dut, LSR, 0x00, "LSR read-only")
    await expect(dut, MSR, msr0, "MSR read-only")
    await expect(dut, TFL, 1, "TFL read-only")
    await FallingEdge(dut.PCLK)
    await expect(dut, RFL, 0, "RFL read-only")
    await expect(dut, USR, 0x11, "USR read-only")
    await wr(dut, FCR, 0x01)
    await expect(dut, TFL, 0, "FIFOE change empties")
    await wr(dut, FCR, 0x00)

    # DLAB
    await wr(dut, LCR, 0x9B)
    await expect(dut, 0x00, 0x00, "DLL reset")
    await expect(dut, 0x04, 0x00, "DLM reset")
    await wr(dut, 0x00, 0xA5)
    await expect(dut, TFL, 0, "DLL write must not push")
    await wr(dut, 0x04, 0x5A)
    await expect(dut, 0x00, 0xA5, "DLL")
    await expect(dut, 0x04, 0x5A, "DLM")
    await expect(dut, LCR, 0x9B, "LCR")
    await expect_rd(dut, 0x00, 0xA5, "DLL read")
    await expect_rd(dut, 0x04, 0x5A, "DLM read")
    await wr(dut, LCR, 0x1B)
    await expect(dut, 0x00, 0x00, "RBR")
    await expect(dut, 0x04, 0x05, "IER untouched by DLM write")
    await wr(dut, IER, 0x0C)
    await expect(dut, 0x04, 0x0C, "IER")
    await wr(dut, LCR, 0x9B)
    await expect(dut, 0x04, 0x5A, "DLM untouched by IER write")
    await expect(dut, 0x00, 0xA5, "DLL")
    await wr(dut, 0x04, 0x00)
    await wr(dut, 0x00, 0x00)
    await expect(dut, 0x00, 0x00, "DLL")
    await wr(dut, LCR, 0x1B)
    await expect(dut, 0x04, 0x0C, "IER")
    for a, v in ((SCR, 0x5A), (ADR, 0xC3), (GLF, 0x6), (RTO, 0x9), (DLF, 0xA), (MCR, 0x0D)):
        await FallingEdge(dut.PCLK)
        await expect(dut, a, v, "registers kept")

    # CTL
    await wr(dut, CTL, 0xFF)
    await expect(dut, CTL, 0x0F, "CTL")
    await wr(dut, CTL, 0x00)
    await expect(dut, CTL, 0x04, "SBRK cannot be cleared by a write")
    await wr(dut, CTL, 0xFA)
    await expect(dut, CTL, 0x0E, "CTL")
    await wr(dut, CTL, 0x01)
    await expect(dut, CTL, 0x05, "CTL")
    await fe(dut, 10)
    await expect(dut, CTL, 0x05, "CTL")
    assert int(dut.PREADY.value) == 1


async def tx_sweep(dut, stb, seed):
    await init(dut)
    rng = random.Random(seed)
    await baud(dut, 1, 0x03)
    await wr(dut, FCR, 0x01)
    special = [0x00, 0xFF, 0xAA, 0x55, 0x80, 0x7F, 0x1F, 0xE0]
    for wls in range(4):
        for par in (0x00, 0x08, 0x18, 0x28, 0x38):
            lcr = wls | stb | par
            await wr(dut, LCR, lcr)
            chars = [rng.randrange(256), rng.choice(special)]
            if rng.random() < 0.5:
                chars.reverse()
            await wr(dut, CTL, 0x01)
            for c in chars:
                await wr(dut, THR, c)
            await expect(dut, TFL, 2, "TFL")
            await wr(dut, CTL, 0x00)
            runs = []
            for c in chars:
                runs += frame_runs(lcr, c)
            await expect_wave(dut, runs, 1, 0, f"lcr={lcr:#x} chars={chars}")
            await expect(dut, TFL, 0, "TFL after")
            await expect(dut, LSR, 0x60, "LSR after")
            await expect(dut, USR, 0x10, "USR after")


@cocotb.test()
async def t04_tx_formats_1stop(dut):
    await tx_sweep(dut, 0x00, 11)


@cocotb.test()
async def t05_tx_formats_2stop(dut):
    await tx_sweep(dut, 0x04, 12)


@cocotb.test()
async def t06_tx_baud_variants(dut):
    await init(dut)
    await wr(dut, FCR, 0x01)
    for d, dlf, lcr, chars in (
        (3, 5, 0x1F, [0xA7, 0x31]),
        (3, 5, 0x03, [0x5C, 0xFF]),
        (2, 15, 0x1A, [0x4B, 0x12]),
        (1, 8, 0x03, [0x96, 0x00]),
        (2, 1, 0x0B, [0x33, 0xC5]),
        (5, 0, 0x04, [0x15, 0x0A]),
        (2, 0, 0x0C, [0x1E, 0x01]),
        (4, 0, 0x03, [0x69]),
    ):
        await baud(dut, d, lcr, dlf)
        await wr(dut, CTL, 0x01)
        for c in chars:
            await wr(dut, THR, c)
        await wr(dut, CTL, 0x00)
        runs = []
        for c in chars:
            runs += frame_runs(lcr, c)
        await expect_wave(dut, runs, d, dlf, f"d={d} dlf={dlf} lcr={lcr:#x}")
        await expect(dut, TFL, 0, "TFL after")


@cocotb.test()
async def t07_tx_divisor_high_byte(dut):
    await init(dut)
    await wr(dut, LCR, 0x80)
    await wr(dut, 0x00, 0x01)
    await wr(dut, 0x04, 0x01)
    await wr(dut, LCR, 0x03)
    await wr(dut, THR, 0xFF)
    await with_timeout(FallingEdge(dut.txd_o), 600 * CLK_NS, "ns")
    t0 = get_sim_time("ns")
    await with_timeout(RisingEdge(dut.txd_o), 4300 * CLK_NS, "ns")
    t1 = get_sim_time("ns")
    n = round((t1 - t0) / CLK_NS)
    assert n == 16 * 257, f"start bit lasted {n} cycles, expected {16 * 257}"


@cocotb.test()
async def t08_tx_fifo(dut):
    await init(dut)
    await baud(dut, 1, 0x03)
    # FIFO disabled: capacity 1, replacement
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x11)
    await expect(dut, TFL, 1, "TFL")
    await expect(dut, LSR, 0x00, "LSR")
    await expect(dut, USR, 0x11, "USR")
    await wr(dut, THR, 0x22)
    await expect(dut, TFL, 1, "TFL replace")
    await fe(dut, 40)
    assert txd(dut) == 1, "HTX must hold the transmitter"
    await expect(dut, TFL, 1, "TFL under HTX")
    await wr(dut, CTL, 0x00)
    await expect_wave(dut, frame_runs(0x03, 0x22), 1, 0, "replaced char")
    await expect(dut, TFL, 0, "TFL")
    await expect(dut, LSR, 0x60, "LSR")
    # FCR with bit0 = 0 while FIFOE = 0: nothing happens
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x33)
    await wr(dut, FCR, 0x06)
    await expect(dut, TFL, 1, "FCR bit0=0 must not clear")
    await expect(dut, IIR, 0x01, "IIR fifo bits")
    await wr(dut, FCR, 0x01)
    await expect(dut, TFL, 0, "FIFOE change empties")
    await expect(dut, IIR, 0xC1, "IIR fifo bits")
    # 16 deep
    await wr(dut, IER, 0x80)
    await expect(dut, LSR, 0x40, "PTIME LSR empty")
    for i in range(17):
        await wr(dut, THR, 0x40 + i)
        await expect(dut, TFL, min(i + 1, 16), "TFL count")
        await expect(dut, LSR, 0x20 if i >= 15 else 0x00, "PTIME THRE = full")
    await wr(dut, IER, 0x00)
    await expect(dut, LSR, 0x00, "LSR non-PTIME")
    await wr(dut, CTL, 0x00)
    runs = []
    for i in range(16):
        runs += frame_runs(0x03, 0x40 + i)
    await expect_wave(dut, runs, 1, 0, "16 chars")
    await expect(dut, TFL, 0, "TFL")
    await expect(dut, LSR, 0x60, "LSR")
    # TXCLR / RXCLR
    await wr(dut, CTL, 0x01)
    for i in range(3):
        await wr(dut, THR, i)
    await expect(dut, TFL, 3, "TFL")
    await wr(dut, FCR, 0x03)
    await expect(dut, TFL, 3, "RXCLR must not clear TX")
    await wr(dut, FCR, 0x09)
    await expect(dut, TFL, 3, "FCR bit3 ignored")
    await wr(dut, FCR, 0x05)
    await expect(dut, TFL, 0, "TXCLR")
    await expect(dut, LSR, 0x60, "LSR")
    await wr(dut, THR, 0x01)
    await wr(dut, THR, 0x02)
    await wr(dut, FCR, 0x00)
    await expect(dut, TFL, 0, "FIFOE off empties")
    await expect(dut, IIR, 0x01, "IIR")
    await wr(dut, IER, 0x80)
    await expect(dut, LSR, 0x60, "PTIME needs FIFOE")
    await fe(dut, 30)
    assert txd(dut) == 1


@cocotb.test()
async def t09_thre_interrupt(dut):
    await init(dut)
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0x02, "THRE after IER write")
    assert irq(dut) == 0, "IRQ is registered"
    await fe(dut, 1)
    assert irq(dut) == 1
    await fe(dut, 2)
    await expect(dut, IIR, 0x02, "peek must not clear")
    await expect_rd(dut, LSR, 0x60, "LSR")
    await expect(dut, IIR, 0x02, "LSR read must not clear THRE")
    await expect_rd(dut, IIR, 0x02, "IIR read")
    await expect(dut, IIR, 0x01, "IIR read clears THRE")
    assert irq(dut) == 1
    await fe(dut, 1)
    assert irq(dut) == 0
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0x02, "IER write sets again")
    await expect_rd(dut, IIR, 0x02, "IIR read")
    await expect(dut, IIR, 0x01, "cleared")
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x55)
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0x01, "IER write with data in FIFO does not set")
    await baud(dut, 1, 0x03)
    await expect(dut, IIR, 0x01, "still clear")
    await wr(dut, CTL, 0x00)
    await fe(dut, 3)
    await expect(dut, IIR, 0x02, "FIFO became empty")
    await expect(dut, LSR, 0x20, "LSR sending")
    await wr(dut, THR, 0xAA)
    await expect(dut, IIR, 0x01, "THR write clears")
    await fe(dut, 400)
    await expect(dut, IIR, 0x02, "set again")
    await expect(dut, LSR, 0x60, "LSR idle")
    assert irq(dut) == 1
    await expect_rd(dut, IIR, 0x02, "IIR read")
    await expect(dut, IIR, 0x01, "cleared")
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x01)
    await expect(dut, IIR, 0x01, "nothing")
    await wr(dut, FCR, 0x01)
    await expect(dut, IIR, 0xC2, "emptied by FCR sets THRE")
    await expect_rd(dut, IIR, 0xC2, "IIR read")
    await expect(dut, IIR, 0xC1, "cleared")
    await wr(dut, THR, 0x01)
    await wr(dut, THR, 0x02)
    await wr(dut, FCR, 0x05)
    await expect(dut, IIR, 0xC2, "TXCLR sets THRE")
    # PTIME mode thresholds
    await wr(dut, IER, 0x82)
    for tet, lvl in ((0, 0), (1, 2), (2, 4), (3, 8)):
        await wr(dut, FCR, (tet << 4) | 0x05)
        for n in range(0, 11):
            await expect(dut, IIR, 0xC2 if n <= lvl else 0xC1, f"PTIME tet={tet} level={n}")
            await wr(dut, THR, n)
    await fe(dut, 2)
    assert irq(dut) == 0
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0xC1, "non-PTIME uses the flag")
    await wr(dut, IER, 0x82)
    await wr(dut, FCR, 0x00)
    await expect(dut, IIR, 0x02, "FIFOE=0: not PTIME, flag set by emptying")
    await fe(dut, 2)
    assert irq(dut) == 1


@cocotb.test()
async def t10_tx_status_exact(dut):
    await init(dut)
    await baud(dut, 1, 0x03)
    for lcr, c in ((0x03, 0xA5), (0x04, 0x13), (0x07, 0x3C), (0x1B, 0x81), (0x3D, 0x2A), (0x08, 0x1F)):
        await wr(dut, LCR, lcr)
        e = 16 * (nW(lcr) + 1 + nP(lcr)) + nS(lcr)
        await wr(dut, THR, c)
        tx = []
        us = []
        ls = []
        for _ in range(e + 30):
            tx.append(txd(dut))
            us.append(await peek(dut, USR))
            ls.append(await peek(dut, LSR))
            await FallingEdge(dut.PCLK)
        i0 = tx.index(0)
        assert 1 <= i0 <= 2, f"start at {i0}"
        seq = []
        for l, n in frame_runs(lcr, c):
            seq += [l] * n
        seq += [1] * (len(tx) - i0 - len(seq))
        assert tx[i0:] == seq, f"lcr={lcr:#x} waveform mismatch"
        for i in range(len(tx)):
            if i < i0:
                eu, el = 0x11, 0x00
            elif i < i0 + e:
                eu, el = 0x13, 0x20
            else:
                eu, el = 0x10, 0x60
            assert us[i] == eu, f"lcr={lcr:#x} USR at {i} (start {i0}) = {us[i]:#x} expected {eu:#x}"
            assert ls[i] == el, f"lcr={lcr:#x} LSR at {i} (start {i0}) = {ls[i]:#x} expected {el:#x}"


@cocotb.test()
async def t11_rx_formats(dut):
    await init(dut)
    rng = random.Random(91)
    await wr(dut, FCR, 0x01)
    all_cfg = [w | p for w in range(4) for p in (0x00, 0x08, 0x18, 0x28, 0x38)]
    for d, cfgs in ((1, all_cfg), (2, [0x03, 0x1B, 0x08, 0x2E, 0x3D]), (3, [0x0B])):
        for lcr in cfgs:
            await baud(dut, d, lcr)
            await fe(dut, 4 * d)
            m = wmask(lcr)
            a = rng.randrange(256)
            b = rng.randrange(256)
            await send(dut, lcr, a, 16 * d)
            if lcr & 8:
                await send(dut, lcr, b, 16 * d, par=1 - par_bit(lcr, b))
            else:
                await send(dut, lcr, b, 16 * d)
            await fe(dut, 4)
            pe = 0x84 if lcr & 8 else 0
            rxfe = 0x80 if lcr & 8 else 0
            lab = f"d={d} lcr={lcr:#x} a={a:#x} b={b:#x}"
            await expect(dut, RFL, 2, lab)
            await expect(dut, LSR, 0x61 | rxfe, lab)
            await expect(dut, RBR, a & m, lab)
            await expect_rd(dut, RBR, a & m, lab)
            await expect(dut, RFL, 1, lab)
            await expect(dut, LSR, 0x61 | pe, lab)
            await expect(dut, RBR, b & m, lab)
            await expect_rd(dut, LSR, 0x61 | pe, lab)
            await expect(dut, LSR, 0x61 | rxfe, lab)
            await expect_rd(dut, RBR, b & m, lab)
            await expect(dut, LSR, 0x60, lab)
            await expect(dut, RFL, 0, lab)
            await expect(dut, RBR, 0, lab)
            await expect_rd(dut, RBR, 0, lab)
            await expect(dut, RFL, 0, lab)
            await expect(dut, USR, 0x10, lab)


@cocotb.test()
async def t12_rx_framing_break(dut):
    await init(dut)
    await baud(dut, 1, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0x00)
    await fe(dut, 4)
    # framing error then resynchronisation on the bad stop bit
    await send(dut, 0x03, 0x55, stop=0)
    await fe(dut, 16 * 10 + 8)
    await expect(dut, RFL, 2, "FE + resync char")
    await expect(dut, LSR, 0xE9, "FE at head")
    await expect_rd(dut, LSR, 0xE9, "LSR read")
    await expect(dut, LSR, 0xE1, "sticky cleared, RXFE stays")
    await expect_rd(dut, RBR, 0x55, "first char")
    await expect(dut, LSR, 0x61, "second char clean")
    await expect(dut, USR, 0x10, "no noise")
    await expect_rd(dut, RBR, 0xFF, "resync char")
    await expect(dut, LSR, 0x60, "empty")
    # break
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await fe(dut, 192)
    await expect(dut, RFL, 1, "break char")
    await expect(dut, USR, 0x09, "break wait")
    await expect(dut, LSR, 0xF9, "BI + FE")
    await fe(dut, 300)
    await expect(dut, RFL, 1, "only one break char")
    await expect(dut, USR, 0x09, "break wait")
    dut.rxd_i.value = 1
    await fe(dut, 5)
    await expect(dut, USR, 0x10, "idle after break")
    await expect_rd(dut, LSR, 0xF9, "LSR read")
    await expect(dut, LSR, 0xE1, "LSR")
    await expect_rd(dut, RBR, 0x00, "break data")
    await expect(dut, LSR, 0x60, "LSR")
    await fe(dut, 30)
    await send(dut, 0x03, 0xA5)
    await fe(dut, 4)
    await expect(dut, RFL, 1, "char after break")
    await expect(dut, LSR, 0x61, "clean")
    await expect_rd(dut, RBR, 0xA5, "char after break")
    # odd parity: all-zero frame is a break, no PE
    await wr(dut, LCR, 0x0B)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await fe(dut, 16 * 12)
    await expect(dut, LSR, 0xF9, "break with parity: no PE")
    dut.rxd_i.value = 1
    await fe(dut, 5)
    await expect_rd(dut, LSR, 0xF9, "LSR")
    await expect_rd(dut, RBR, 0x00, "RBR")
    await expect(dut, LSR, 0x60, "LSR")
    await expect(dut, RFL, 0, "RFL")
    # odd parity: zero data, parity 1, stop 0 -> FE only, then resync
    await drive_bits(dut, [0] + [0] * 8 + [1] + [0], 16)
    await fe(dut, 16 * 11 + 8)
    await expect(dut, RFL, 2, "FE + resync")
    await expect(dut, LSR, 0xE9, "FE only")
    await expect_rd(dut, RBR, 0x00, "RBR")
    await expect(dut, LSR, 0x69, "FE sticky stays, RXFE gone")
    await expect_rd(dut, LSR, 0x69, "LSR")
    await expect(dut, LSR, 0x61, "LSR")
    await expect_rd(dut, RBR, 0xFF, "RBR")
    await expect(dut, LSR, 0x60, "LSR")
    # even parity: both characters have a parity error
    await wr(dut, LCR, 0x1B)
    await fe(dut, 4)
    await drive_bits(dut, [0] + [0] * 8 + [1] + [0], 16)
    await fe(dut, 16 * 11 + 8)
    await expect(dut, RFL, 2, "FE + resync")
    await expect(dut, LSR, 0xED, "PE + FE")
    await expect_rd(dut, LSR, 0xED, "LSR")
    await expect(dut, LSR, 0xE1, "LSR")
    await expect_rd(dut, RBR, 0x00, "RBR")
    await expect(dut, LSR, 0xE5, "PE of second char latched at head")
    await expect_rd(dut, RBR, 0xFF, "RBR")
    await expect(dut, LSR, 0x64, "PE sticky stays after pop")
    await expect_rd(dut, LSR, 0x64, "LSR")
    await expect(dut, LSR, 0x60, "LSR")
    await expect(dut, USR, 0x10, "USR")


@cocotb.test()
async def t13_rx_fifo_overrun(dut):
    await init(dut)
    await baud(dut, 1, 0x1B)
    await fe(dut, 4)
    # FIFO disabled
    await send(dut, 0x1B, 0x31, par=1 - par_bit(0x1B, 0x31))
    await fe(dut, 2)
    await expect(dut, LSR, 0x65, "PE, no RXFE with FIFOE=0")
    await expect(dut, RBR, 0x31, "RBR")
    await wr(dut, LCR, 0x9B)
    await expect_rd(dut, 0x00, 0x01, "DLL read")
    await wr(dut, LCR, 0x1B)
    await expect(dut, RFL, 1, "DLL read must not pop")
    await send(dut, 0x1B, 0x42)
    await fe(dut, 2)
    await expect(dut, RFL, 1, "RFL")
    await expect(dut, LSR, 0x67, "OE + PE")
    await expect(dut, RBR, 0x42, "replaced")
    await expect_rd(dut, LSR, 0x67, "LSR")
    await expect(dut, LSR, 0x61, "LSR")
    await expect_rd(dut, RBR, 0x42, "RBR")
    await expect(dut, LSR, 0x60, "LSR")
    await expect_rd(dut, RBR, 0x00, "RBR empty")
    await expect(dut, RFL, 0, "RFL")
    await wr(dut, IER, 0x05)
    await expect(dut, IIR, 0x01, "IIR")
    await send(dut, 0x1B, 0x5A)
    await fe(dut, 2)
    await expect(dut, IIR, 0x04, "RDA")
    assert irq(dut) == 1
    await expect_rd(dut, IIR, 0x04, "IIR read")
    await expect(dut, IIR, 0x04, "RDA stays")
    await expect_rd(dut, RBR, 0x5A, "RBR")
    await expect(dut, IIR, 0x01, "IIR")
    await fe(dut, 2)
    assert irq(dut) == 0
    await send(dut, 0x1B, 0x01)
    await send(dut, 0x1B, 0x02)
    await fe(dut, 2)
    await expect(dut, IIR, 0x06, "RLS for overrun")
    await expect_rd(dut, LSR, 0x63, "LSR")
    await expect(dut, IIR, 0x04, "RDA")
    await expect_rd(dut, RBR, 0x02, "RBR")
    # FIFO enabled
    await wr(dut, FCR, 0x01)
    await wr(dut, LCR, 0x00)
    await wr(dut, RTO, 0x00)
    await fe(dut, 4)
    for i in range(1, 17):
        await send(dut, 0x00, i)
    await fe(dut, 2)
    await expect(dut, RFL, 16, "RFL full")
    await expect(dut, LSR, 0x61, "LSR")
    await expect(dut, IIR, 0xC4, "IIR")
    await send(dut, 0x00, 0x1F)
    await fe(dut, 2)
    await expect(dut, RFL, 16, "RFL full")
    await expect(dut, LSR, 0x63, "OE")
    await expect(dut, IIR, 0xC6, "RLS")
    await expect_rd(dut, LSR, 0x63, "LSR")
    await expect(dut, IIR, 0xC4, "RDA")
    for i in range(1, 17):
        await expect_rd(dut, RBR, i, "fifo order")
        await expect(dut, RFL, 16 - i, "RFL")
    await expect(dut, IIR, 0xC1, "IIR")
    await expect(dut, LSR, 0x60, "LSR")
    # clears
    await send(dut, 0x00, 0x05)
    await send(dut, 0x00, 0x06)
    await fe(dut, 2)
    await expect(dut, RFL, 2, "RFL")
    await wr(dut, FCR, 0x05)
    await expect(dut, RFL, 2, "TXCLR must not clear RX")
    await wr(dut, FCR, 0x00)
    await expect(dut, RFL, 0, "FIFOE off empties RX")
    await expect(dut, IIR, 0x01, "IIR")
    await wr(dut, FCR, 0x01)
    await send(dut, 0x00, 0x07)
    await send(dut, 0x00, 0x08)
    await fe(dut, 2)
    await expect(dut, RFL, 2, "RFL")
    await wr(dut, FCR, 0x03)
    await expect(dut, RFL, 0, "RXCLR")
    await expect(dut, LSR, 0x60, "LSR")
    await expect(dut, RBR, 0x00, "RBR empty")
    # sticky bit survives the clear
    await wr(dut, LCR, 0x1B)
    await fe(dut, 4)
    await send(dut, 0x1B, 0x66, par=1 - par_bit(0x1B, 0x66))
    await fe(dut, 2)
    await expect(dut, LSR, 0xE5, "PE")
    await expect(dut, IIR, 0xC6, "RLS")
    await wr(dut, FCR, 0x03)
    await expect(dut, LSR, 0x64, "PE sticky survives RXCLR")
    await expect(dut, IIR, 0xC6, "RLS")
    await expect_rd(dut, LSR, 0x64, "LSR")
    await expect(dut, LSR, 0x60, "LSR")
    await expect(dut, IIR, 0xC1, "IIR")


@cocotb.test()
async def t14_rx_trigger_levels(dut):
    await init(dut)
    await baud(dut, 1, 0x00)
    await wr(dut, RTO, 0x00)
    await wr(dut, IER, 0x01)
    await fe(dut, 4)
    for code, lvl in ((0, 1), (1, 4), (2, 8), (3, 14)):
        await wr(dut, FCR, (code << 6) | 0x03)
        await expect(dut, IIR, 0xC1, "empty")
        for n in range(1, lvl + 1):
            await send(dut, 0x00, n)
            await fe(dut, 2)
            await expect(dut, RFL, n, "RFL")
            await expect(dut, IIR, 0xC4 if n >= lvl else 0xC1, f"trigger code {code} level {n}")
        await fe(dut, 1)
        assert irq(dut) == 1
        await send(dut, 0x00, 0x1E)
        await fe(dut, 2)
        await expect(dut, IIR, 0xC4, "above trigger")
        await expect_rd(dut, RBR, 1, "RBR")
        await expect(dut, IIR, 0xC4, "at trigger")
        await expect_rd(dut, RBR, 2 if lvl > 1 else 0x1E, "RBR")
        await expect(dut, IIR, 0xC1, "below trigger")
        await fe(dut, 2)
        assert irq(dut) == 0


async def send_time_tout(dut, lcr, data, cpb, level, limit):
    bits = frame_bits(lcr, data)
    await drive_bits(dut, bits[:-1], cpb)
    j = 0
    jp = None
    while True:
        if jp is None:
            if await peek(dut, RFL) == level:
                jp = j
                u = await peek(dut, USR)
                assert u & 0x20 == 0, "TOUT too early"
        else:
            if (await peek(dut, USR)) & 0x20:
                break
        assert j < limit, "timeout flag never set"
        await FallingEdge(dut.PCLK)
        j += 1
    return j - jp


@cocotb.test()
async def t15_rx_timeout(dut):
    await init(dut)
    await baud(dut, 1, 0x03)
    await wr(dut, FCR, 0x01)
    await fe(dut, 4)
    for lcr, rto in ((0x03, 1), (0x03, 2), (0x1F, 3), (0x04, 2), (0x00, 1), (0x0B, 1),
                     (0x07, 1), (0x05, 1), (0x1F, 15)):
        await wr(dut, LCR, lcr)
        await wr(dut, RTO, rto)
        await fe(dut, 3)
        lim = rto * nT(lcr)
        diff = await send_time_tout(dut, lcr, 0x5A, 16, 1, lim + 400)
        assert diff == lim + 1, f"lcr={lcr:#x} rto={rto}: timeout after {diff}, expected {lim + 1}"
        await FallingEdge(dut.PCLK)
        await expect(dut, USR, 0x30, "TOUT")
        await wr(dut, RTO, 0)
        await expect(dut, USR, 0x30, "TOUT stays with RTO=0")
        await expect_rd(dut, USR, 0x30, "USR read does not clear TOUT")
        await expect(dut, USR, 0x30, "TOUT stays")
        await expect_rd(dut, RBR, 0x5A & wmask(lcr), "RBR")
        await expect(dut, USR, 0x10, "TOUT cleared by RBR read")
    # push resets the timer
    await wr(dut, LCR, 0x03)
    await wr(dut, RTO, 3)
    await fe(dut, 3)
    await send(dut, 0x03, 0x11)
    await fe(dut, 100)
    diff = await send_time_tout(dut, 0x03, 0x22, 16, 2, 1000)
    assert diff == 481, f"timeout after second push: {diff}"
    # RBR read restarts the timer and clears the flag
    await expect_rd(dut, RBR, 0x11, "RBR")
    j = 0
    while True:
        if (await peek(dut, USR)) & 0x20:
            break
        assert j < 1000
        await FallingEdge(dut.PCLK)
        j += 1
    assert j == 481, f"re-armed timeout after {j}"
    await send(dut, 0x03, 0x33)
    await fe(dut, 2)
    await expect(dut, USR, 0x30, "TOUT stays when a character is pushed")
    await wr(dut, FCR, 0x03)
    await expect(dut, USR, 0x10, "TOUT cleared by RXCLR")
    await expect(dut, RFL, 0, "RFL")
    await fe(dut, 600)
    await expect(dut, USR, 0x10, "no TOUT while empty")
    # RTO = 0: no timeout
    await wr(dut, RTO, 0)
    await send(dut, 0x03, 0x44)
    await fe(dut, 500)
    await expect(dut, USR, 0x10, "no TOUT with RTO=0")
    await wr(dut, RTO, 1)
    await fe(dut, 200)
    await expect(dut, USR, 0x30, "TOUT after RTO set")
    await expect_rd(dut, RBR, 0x44, "RBR")
    # FIFO disabled: no timeout
    await wr(dut, FCR, 0x00)
    await send(dut, 0x03, 0x55)
    await fe(dut, 500)
    await expect(dut, RFL, 1, "RFL")
    await expect(dut, USR, 0x10, "no TOUT with FIFOE=0")
    await expect_rd(dut, RBR, 0x55, "RBR")
    # divisor 2: timer counts baud ticks, not cycles
    await wr(dut, FCR, 0x01)
    await baud(dut, 2, 0x03)
    await wr(dut, RTO, 1)
    await fe(dut, 6)
    diff = await send_time_tout(dut, 0x03, 0x66, 32, 1, 1000)
    assert 318 <= diff <= 323, f"d=2 timeout after {diff}"


async def rx_exact(dut, lcr, data):
    bits = frame_bits(lcr, data)
    seq = [b for b in bits for _ in range(16)]
    m = 16 * (nW(lcr) + 1 + nP(lcr)) + 9
    for i in range(len(seq) + 10):
        dut.rxd_i.value = seq[i] if i < len(seq) else 1
        u = await peek(dut, USR)
        r = await peek(dut, RFL)
        ein = seq[i - 2] if 2 <= i < len(seq) + 2 else 1
        busy = 1 if 3 <= i <= 2 + m else 0
        eu = (ein << 4) | (busy << 2) | busy
        assert u == eu, f"lcr={lcr:#x} USR at cycle {i} = {u:#x}, expected {eu:#x}"
        er = 1 if i >= 4 + m else 0
        assert r == er, f"lcr={lcr:#x} RFL at cycle {i} = {r}, expected {er}"
        await FallingEdge(dut.PCLK)
    await expect_rd(dut, RBR, data & wmask(lcr), "exact rx data")
    await expect(dut, LSR, 0x60, "LSR")


async def noise_trial(dut, lcr, data, flips, exp_data, exp_ne, exp_lsr, label, iir=None):
    bits = frame_bits(lcr, data)
    seq = [b for b in bits for _ in range(16)]
    for idx in flips:
        seq[idx] ^= 1
    await drive_seq(dut, seq)
    await fe(dut, 8)
    await expect(dut, RFL, 1, label)
    u = await peek(dut, USR)
    assert u == (0x10 | (exp_ne << 7)), f"{label}: USR={u:#x}, expected NE={exp_ne}"
    await expect(dut, LSR, exp_lsr, label)
    if iir is not None:
        await expect(dut, IIR, iir, label)
    await expect_rd(dut, USR, 0x10 | (exp_ne << 7), label)
    await expect(dut, USR, 0x10, label + " NE cleared by USR read")
    await expect_rd(dut, LSR, exp_lsr, label)
    await expect_rd(dut, RBR, exp_data, label)
    await expect(dut, RFL, 0, label)
    await expect(dut, USR, 0x10, label)


@cocotb.test()
async def t16_rx_exact_and_noise(dut):
    await init(dut)
    await baud(dut, 1, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0x00)
    await fe(dut, 4)
    await rx_exact(dut, 0x03, 0xA6)
    await wr(dut, LCR, 0x1B)
    await fe(dut, 2)
    await rx_exact(dut, 0x1B, 0x39)
    await wr(dut, LCR, 0x00)
    await fe(dut, 2)
    await rx_exact(dut, 0x00, 0x15)
    await wr(dut, LCR, 0x03)
    await wr(dut, IER, 0x04)
    await fe(dut, 2)
    b = 16 * 3
    for flips, ed, ne in (
        ([b + 6], 0x5A, 0),
        ([b + 7], 0x5A, 1),
        ([b + 8], 0x5A, 1),
        ([b + 9], 0x5A, 1),
        ([b + 10], 0x5A, 0),
        ([b + 7, b + 8], 0x5E, 1),
        ([b + 8, b + 9], 0x5E, 1),
        ([b + 7, b + 9], 0x5E, 1),
        ([b + 7, b + 8, b + 9], 0x5E, 0),
        ([b + i for i in (0, 1, 2, 3, 4, 5, 6, 10, 11, 12, 13, 14, 15)], 0x5A, 0),
        ([8], 0x5A, 1),
        ([7], 0x5A, 1),
        ([9], 0x5A, 1),
        ([16 * 8 + 9], 0x5A, 1),
        ([16 * 8 + 7, 16 * 8 + 8], 0xDA, 1),
        ([16 + 8, 16 + 9], 0x5B, 1),
        ([16 * 9 + 8], 0x5A, 1),
        ([16 * 9 + 6, 16 * 9 + 10], 0x5A, 0),
    ):
        await noise_trial(dut, 0x03, 0x5A, flips, ed, ne, 0x61, f"flips={flips}", 0xC1)
    await fe(dut, 2)
    assert irq(dut) == 0, "noise must not interrupt"
    # parity bit
    await wr(dut, LCR, 0x1B)
    await fe(dut, 2)
    pb = 16 * 9
    await noise_trial(dut, 0x1B, 0x5A, [pb + 8], 0x5A, 1, 0x61, "parity noise")
    await noise_trial(dut, 0x1B, 0x5A, [pb + 7, pb + 8, pb + 9], 0x5A, 0, 0xE5, "parity flipped")
    await noise_trial(dut, 0x1B, 0x5A, [pb + 8, pb + 9], 0x5A, 1, 0xE5, "parity flipped noisy")
    await noise_trial(dut, 0x1B, 0x5A, [16 * 10 + 9], 0x5A, 1, 0x61, "stop noise")
    await wr(dut, LCR, 0x03)
    await fe(dut, 2)
    # false start: 8 low cycles -> rejected
    await drive_seq(dut, [0] * 8)
    await fe(dut, 200)
    await expect(dut, RFL, 0, "false start rejected")
    await expect(dut, USR, 0x10, "idle")
    await expect(dut, LSR, 0x60, "LSR")
    # 9 low cycles -> accepted, noisy, data all ones
    await drive_seq(dut, [0] * 9)
    await fe(dut, 170)
    await expect(dut, RFL, 1, "short start accepted")
    await expect(dut, USR, 0x90, "noisy start")
    await expect(dut, LSR, 0x61, "LSR")
    await expect_rd(dut, RBR, 0xFF, "RBR")
    await expect_rd(dut, USR, 0x90, "USR")
    await expect(dut, USR, 0x10, "USR")
    # glitch filter removes single-cycle glitches
    await wr(dut, GLF, 2)
    await fe(dut, 4)
    await noise_trial(dut, 0x03, 0x5A, [8, b + 8, 16 * 6 + 8, 16 * 9 + 8], 0x5A, 0, 0x61, "filtered glitches")
    await wr(dut, GLF, 0)
    await fe(dut, 4)
    await noise_trial(dut, 0x03, 0xC3, [], 0xC3, 0, 0x61, "clean")


def filt_model(seq, n):
    s1 = 1
    s = 1
    f = 1
    c = 0
    out = []
    for v in seq:
        out.append(s if n == 0 else f)
        if n == 0:
            nf, nc = s, 0
        elif s == f:
            nf, nc = f, 0
        elif c >= n - 1:
            nf, nc = s, 0
        else:
            nf, nc = f, c + 1
        s, s1 = s1, v
        f, c = nf, nc
    return out


@cocotb.test()
async def t17_glitch_filter(dut):
    await init(dut)
    rng = random.Random(17)
    for n in (0, 1, 2, 3, 4, 7, 8, 15):
        await wr(dut, GLF, n)
        await expect(dut, GLF, n, "GLF")
        await fe(dut, 20)
        seqs = []
        # directed pulses
        for k in (max(n - 1, 1), max(n, 1), n + 1):
            seqs.append([0] * k + [1] * (2 * n + 6))
        # random
        s = []
        lvl = 0
        while len(s) < 150 + 12 * n:
            s += [lvl] * rng.randint(1, n + 3)
            lvl ^= 1
        s += [1] * (2 * n + 8)
        seqs.append(s)
        for seq in seqs:
            exp = filt_model(seq, n)
            for i in range(len(seq)):
                dut.rxd_i.value = seq[i]
                u = await peek(dut, USR)
                got = (u >> 4) & 1
                assert got == exp[i], f"GLF={n}: RXIN at cycle {i} = {got}, expected {exp[i]}"
                assert u & ~0x10 == 0, f"unexpected USR bits {u:#x}"
                await FallingEdge(dut.PCLK)
            dut.rxd_i.value = 1
            await fe(dut, 2 * n + 6)
            await expect(dut, USR, 0x10, "RXIN back to 1")
    await expect(dut, RFL, 0, "no reception with D=0")


@cocotb.test()
async def t18_loopback(dut):
    await init(dut)
    rng = random.Random(18)
    await wr(dut, FCR, 0x01)
    await wr(dut, MCR, 0x10)
    await wr(dut, RTO, 0)
    for d, cfgs in ((1, (0x03, 0x1B, 0x0F, 0x00, 0x2A, 0x3D, 0x04)), (2, (0x03, 0x0B, 0x1C)), (3, (0x1F,))):
        for lcr in cfgs:
            await baud(dut, d, lcr)
            chars = [rng.randrange(256) for _ in range(3)]
            for c in chars:
                await wr(dut, THR, c)
            e = 16 * (nW(lcr) + 1 + nP(lcr)) + nS(lcr)
            for _ in range(3 * e * d + 60):
                await FallingEdge(dut.PCLK)
                assert txd(dut) == 1, "txd must stay 1 in loopback"
            lab = f"loop d={d} lcr={lcr:#x}"
            await expect(dut, RFL, 3, lab)
            await expect(dut, TFL, 0, lab)
            await expect(dut, USR, 0x10, lab)
            for c in chars:
                await expect(dut, LSR, 0x61, lab)
                await expect_rd(dut, RBR, c & wmask(lcr), lab)
            await expect(dut, LSR, 0x60, lab)
    # break control in loopback
    await baud(dut, 1, 0x03)
    await wr(dut, LCR, 0x43)
    assert txd(dut) == 1
    await fe(dut, 220)
    await expect(dut, RFL, 1, "looped break")
    await expect(dut, LSR, 0xF9, "looped break")
    await expect(dut, USR, 0x09, "break wait")
    await fe(dut, 300)
    await expect(dut, RFL, 1, "single break char")
    assert txd(dut) == 1
    await wr(dut, LCR, 0x03)
    await fe(dut, 4)
    await expect(dut, USR, 0x10, "idle again")
    await expect_rd(dut, LSR, 0xF9, "LSR")
    await expect_rd(dut, RBR, 0x00, "RBR")
    await expect(dut, LSR, 0x60, "LSR")
    # rxd_i is ignored in loopback
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await fe(dut, 250)
    await expect(dut, RFL, 0, "rxd ignored in loopback")
    await expect(dut, USR, 0x10, "RXIN shows loop value")
    dut.rxd_i.value = 1
    await fe(dut, 30)
    # without loopback: BC forces the pin only
    await wr(dut, MCR, 0x00)
    await fe(dut, 4)
    await wr(dut, LCR, 0x43)
    assert txd(dut) == 0, "BC forces txd low"
    await fe(dut, 250)
    assert txd(dut) == 0
    await expect(dut, RFL, 0, "BC does not reach the receiver without loopback")
    await expect(dut, LSR, 0x60, "LSR")
    await wr(dut, MCR, 0x10)
    assert txd(dut) == 1, "loopback holds txd high"
    await wr(dut, LCR, 0x03)
    await wr(dut, MCR, 0x00)
    assert txd(dut) == 1


@cocotb.test()
async def t19_modem_status(dut):
    await init(dut)
    await wr(dut, MCR, 0x0F)
    await fe(dut, 3)
    await expect(dut, MSR, 0x00, "no loop: MSR 0")
    await expect(dut, MCR, 0x0F, "MCR")
    await wr(dut, MCR, 0x10)
    await fe(dut, 3)
    await expect(dut, MSR, 0x00, "loop with no outputs")
    for bit, hi, drise, dfall in ((0x02, 0x10, 0x01, 0x01), (0x01, 0x20, 0x02, 0x02),
                                  (0x04, 0x40, 0x00, 0x04), (0x08, 0x80, 0x08, 0x08)):
        await wr(dut, MCR, 0x10 | bit)
        await expect(dut, MSR, 0x00, "MSR bits are registered")
        await fe(dut, 1)
        await expect(dut, MSR, hi | drise, f"MCR bit {bit:#x} high")
        await fe(dut, 2)
        await expect_rd(dut, MSR, hi | drise, "MSR read")
        await expect(dut, MSR, hi, "delta cleared by read")
        await wr(dut, MCR, 0x10)
        await expect(dut, MSR, hi, "MSR bits are registered")
        await fe(dut, 1)
        await expect(dut, MSR, dfall, f"MCR bit {bit:#x} low")
        await expect(dut, IIR, 0x01, "MSI masked")
        await expect_rd(dut, MSR, dfall, "MSR read")
        await expect(dut, MSR, 0x00, "cleared")
    await wr(dut, MCR, 0x1F)
    await fe(dut, 2)
    await expect(dut, MSR, 0xFB, "all high")
    await wr(dut, MCR, 0x0F)
    await fe(dut, 2)
    await expect(dut, MSR, 0x0F, "loop off: all drop")
    await expect(dut, IIR, 0x01, "MSI masked")
    assert irq(dut) == 0
    await wr(dut, IER, 0x08)
    await expect(dut, IIR, 0x00, "MSI")
    await fe(dut, 1)
    assert irq(dut) == 1
    await expect_rd(dut, IIR, 0x00, "IIR read")
    await expect(dut, MSR, 0x0F, "IIR read does not clear MSR")
    await expect_rd(dut, LSR, 0x60, "LSR read")
    await expect(dut, MSR, 0x0F, "LSR read does not clear MSR")
    await expect_rd(dut, MSR, 0x0F, "MSR read")
    await expect(dut, MSR, 0x00, "cleared")
    await expect(dut, IIR, 0x01, "no interrupt")
    await fe(dut, 2)
    assert irq(dut) == 0
    await wr(dut, MCR, 0x12)
    await fe(dut, 2)
    await expect(dut, MSR, 0x11, "CTS")
    await expect(dut, IIR, 0x00, "MSI")
    await wr(dut, MCR, 0x11)
    await fe(dut, 2)
    await expect(dut, MSR, 0x23, "DSR, both deltas")


@cocotb.test()
async def t20_interrupt_priority(dut):
    await init(dut)
    await baud(dut, 1, 0x1B)
    await wr(dut, FCR, 0x41)
    await wr(dut, RTO, 1)
    await wr(dut, MCR, 0x1F)
    await fe(dut, 2)
    await wr(dut, MCR, 0x00)
    await fe(dut, 2)
    await expect(dut, MSR, 0x0F, "MSR deltas")
    await expect(dut, IIR, 0xC1, "nothing enabled")
    await wr(dut, CTL, 0x03)
    await wr(dut, THR, 0x00)
    await wr(dut, LCR, 0x03)
    await expect(dut, LCR, 0x1B, "LCR write refused")
    await expect(dut, USR, 0x51, "BDET")
    await wr(dut, FCR, 0x45)
    await wr(dut, CTL, 0x00)
    await expect(dut, IIR, 0xC7, "busy detect")
    await fe(dut, 2)
    assert irq(dut) == 1
    assert txd(dut) == 1
    await wr(dut, IER, 0x08)
    await expect(dut, IIR, 0xC0, "MSI over BDI")
    await wr(dut, IER, 0x0A)
    await expect(dut, IIR, 0xC2, "THRE over MSI")
    await wr(dut, IER, 0x0B)
    await expect(dut, IIR, 0xC2, "THRE")
    await send(dut, 0x1B, 0x37, par=1 - par_bit(0x1B, 0x37))
    await expect(dut, IIR, 0xC2, "one char below trigger, no timeout yet")
    await fe(dut, 200)
    await expect(dut, IIR, 0xCC, "CTI over THRE")
    await expect(dut, USR, 0x70, "TOUT + BDET")
    assert irq(dut) == 1
    for c in (0x01, 0x02, 0x04):
        await send(dut, 0x1B, c)
    await fe(dut, 2)
    await expect(dut, RFL, 4, "RFL")
    await expect(dut, IIR, 0xC4, "RDA over CTI")
    await wr(dut, IER, 0x0F)
    await expect(dut, IIR, 0xC6, "RLS highest")
    await expect_rd(dut, IIR, 0xC6, "IIR read")
    await expect_rd(dut, LSR, 0xE5, "LSR read")
    await expect(dut, IIR, 0xC4, "RDA")
    await expect_rd(dut, IIR, 0xC4, "IIR read")
    await expect_rd(dut, RBR, 0x37, "RBR read")
    await expect(dut, IIR, 0xC2, "THRE flag survived IIR reads of other codes")
    await wr(dut, FCR, 0x43)
    await expect(dut, IIR, 0xC2, "THRE")
    await expect(dut, RFL, 0, "RX cleared")
    await expect_rd(dut, IIR, 0xC2, "IIR read")
    await expect(dut, IIR, 0xC0, "MSI")
    await expect_rd(dut, MSR, 0x0F, "MSR read")
    await expect(dut, IIR, 0xC7, "BDI")
    await expect(dut, USR, 0x50, "USR")
    await fe(dut, 2)
    assert irq(dut) == 1
    await expect_rd(dut, USR, 0x50, "USR read")
    await expect(dut, IIR, 0xC1, "none")
    await expect(dut, USR, 0x10, "USR")
    await fe(dut, 2)
    assert irq(dut) == 0


@cocotb.test()
async def t21_line_control_protection(dut):
    await init(dut)
    await wr(dut, CTL, 0x02)
    await wr(dut, LCR, 0x1B)
    await expect(dut, LCR, 0x1B, "not busy: accepted")
    await expect(dut, USR, 0x10, "no BDET")
    await wr(dut, CTL, 0x00)
    await wr(dut, THR, 0x55)
    await expect(dut, USR, 0x11, "busy")
    await wr(dut, LCR, 0x9B)
    await expect(dut, LCR, 0x9B, "LCRP off: accepted while busy")
    await expect(dut, USR, 0x11, "no BDET")
    await wr(dut, CTL, 0x02)
    await expect(dut, CTL, 0x02, "CTL never refused")
    await wr(dut, 0x00, 0x55)
    await expect(dut, 0x00, 0x00, "DLL refused")
    await expect(dut, TFL, 1, "TFL")
    await expect(dut, USR, 0x51, "BDET")
    await FallingEdge(dut.PCLK)
    await expect(dut, IIR, 0x07, "BDI")
    await fe(dut, 1)
    assert irq(dut) == 1
    await expect_rd(dut, IIR, 0x07, "IIR read")
    await expect(dut, USR, 0x51, "BDET stays")
    await expect_rd(dut, USR, 0x51, "USR read")
    await expect(dut, USR, 0x11, "BDET cleared")
    await expect(dut, IIR, 0x01, "IIR")
    await fe(dut, 2)
    assert irq(dut) == 0
    await wr(dut, 0x04, 0x66)
    await expect(dut, 0x04, 0x00, "DLM refused")
    await expect(dut, USR, 0x51, "BDET")
    await expect_rd(dut, USR, 0x51, "USR read")
    await wr(dut, DLF, 0x07)
    await expect(dut, DLF, 0x00, "DLF refused")
    await expect(dut, USR, 0x51, "BDET")
    await expect_rd(dut, USR, 0x51, "USR read")
    await wr(dut, LCR, 0x03)
    await expect(dut, LCR, 0x9B, "LCR refused")
    await expect(dut, USR, 0x51, "BDET")
    await expect_rd(dut, USR, 0x51, "USR read")
    await expect(dut, USR, 0x11, "USR")
    for a, v in ((SCR, 0x12), (ADR, 0x34), (RTO, 0x05), (MCR, 0x03)):
        await wr(dut, a, v)
        await expect(dut, a, v, "never refused")
        await expect(dut, USR, 0x11, "no BDET")
    await wr(dut, FCR, 0x01)
    await expect(dut, TFL, 0, "FCR never refused")
    await expect(dut, USR, 0x10, "not busy")
    await wr(dut, DLF, 0x07)
    await expect(dut, DLF, 0x07, "DLF accepted")
    await wr(dut, 0x04, 0x00)
    await wr(dut, LCR, 0x03)
    await expect(dut, LCR, 0x03, "LCR accepted")
    await expect(dut, USR, 0x10, "no BDET")
    await wr(dut, IER, 0x05)
    await expect(dut, IER, 0x05, "IER")
    # busy because the transmitter is sending
    await wr(dut, CTL, 0x00)
    await baud(dut, 1, 0x03, 0)
    await wr(dut, CTL, 0x02)
    await wr(dut, THR, 0x00)
    await fe(dut, 20)
    await expect(dut, USR, 0x13, "sending")
    await wr(dut, LCR, 0x1F)
    await expect(dut, LCR, 0x03, "refused while sending")
    await fe(dut, 250)
    await expect(dut, USR, 0x50, "idle, BDET")
    await wr(dut, LCR, 0x1F)
    await expect(dut, LCR, 0x1F, "accepted when idle")


@cocotb.test()
async def t22_address_detection(dut):
    await init(dut)
    await baud(dut, 1, 0x1B)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    await wr(dut, ADR, 0x42)
    await wr(dut, CTL, 0x08)
    await expect(dut, CTL, 0x08, "CTL")
    await fe(dut, 4)
    await send(dut, 0x1B, 0x11, par=0)
    await fe(dut, 3)
    await expect(dut, RFL, 0, "data discarded without match")
    await expect(dut, USR, 0x010, "no match")
    await send(dut, 0x1B, 0x41, par=1)
    await fe(dut, 3)
    await expect(dut, RFL, 0, "wrong address discarded")
    await expect(dut, USR, 0x010, "no match")
    await send(dut, 0x1B, 0x42, par=1)
    await fe(dut, 3)
    await expect(dut, RFL, 1, "address accepted")
    await expect(dut, USR, 0x110, "match")
    await send(dut, 0x1B, 0x33, par=0)
    await send(dut, 0x1B, 0x34, par=0)
    await fe(dut, 3)
    await expect(dut, RFL, 3, "data accepted")
    await send(dut, 0x1B, 0x99, par=1)
    await fe(dut, 3)
    await expect(dut, RFL, 3, "other address discarded")
    await expect(dut, USR, 0x010, "match cleared")
    await send(dut, 0x1B, 0x55, par=0)
    await fe(dut, 3)
    await expect(dut, RFL, 3, "data discarded")
    for c in (0x42, 0x33, 0x34):
        await expect(dut, LSR, 0x61, "no PE stored with AAD")
        await expect_rd(dut, RBR, c, "accepted chars")
    await expect(dut, LSR, 0x60, "LSR")
    await expect(dut, USR, 0x010, "USR")
    # MATCH is kept across CTL / ADR writes; AAD = 0 accepts everything
    await send(dut, 0x1B, 0x42, par=1)
    await fe(dut, 3)
    await expect(dut, USR, 0x110, "match")
    await wr(dut, CTL, 0x00)
    await wr(dut, ADR, 0x00)
    await expect(dut, USR, 0x110, "MATCH holds")
    await send(dut, 0x1B, 0x77, par=1)
    await fe(dut, 3)
    await expect(dut, RFL, 2, "AAD off: accepted")
    await expect(dut, USR, 0x110, "MATCH holds with AAD off")
    await expect(dut, LSR, 0xE1, "PE entry in FIFO")
    await expect_rd(dut, RBR, 0x42, "RBR")
    await expect(dut, LSR, 0xE5, "PE stored with AAD off")
    await expect_rd(dut, LSR, 0xE5, "LSR")
    await expect_rd(dut, RBR, 0x77, "RBR")
    await wr(dut, CTL, 0x08)
    await send(dut, 0x1B, 0x01, par=1)
    await fe(dut, 3)
    await expect(dut, RFL, 0, "address mismatch")
    await expect(dut, USR, 0x010, "match cleared")
    await send(dut, 0x1B, 0x00, par=1)
    await fe(dut, 3)
    await expect(dut, RFL, 1, "address 0 matches ADR 0")
    await expect(dut, USR, 0x110, "match")
    await expect_rd(dut, RBR, 0x00, "RBR")
    # frames without parity are data characters
    await wr(dut, LCR, 0x03)
    await fe(dut, 3)
    await send(dut, 0x03, 0x12)
    await fe(dut, 3)
    await expect(dut, RFL, 1, "P=0 data accepted with match")
    await expect(dut, USR, 0x110, "match holds")
    await expect_rd(dut, RBR, 0x12, "RBR")
    await wr(dut, LCR, 0x1B)
    await fe(dut, 3)
    await send(dut, 0x1B, 0xF0, par=1)
    await fe(dut, 3)
    await expect(dut, USR, 0x010, "match cleared")
    await wr(dut, LCR, 0x03)
    await fe(dut, 3)
    await send(dut, 0x03, 0x13)
    await fe(dut, 3)
    await expect(dut, RFL, 0, "P=0 data discarded without match")
    await expect(dut, LSR, 0x60, "LSR")
    await expect(dut, USR, 0x010, "USR")


@cocotb.test()
async def t23_send_break_and_halt(dut):
    await init(dut)
    await baud(dut, 1, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, CTL, 0x05)
    await expect(dut, CTL, 0x05, "SBRK pending")
    await fe(dut, 40)
    assert txd(dut) == 1
    await expect(dut, CTL, 0x05, "SBRK pending while halted")
    await expect(dut, USR, 0x10, "idle")
    await wr(dut, CTL, 0x00)
    tx = []
    busy = []
    for _ in range(260):
        tx.append(txd(dut))
        u = await peek(dut, USR)
        busy.append((u >> 1) & 1)
        await FallingEdge(dut.PCLK)
    i0 = tx.index(0)
    assert 1 <= i0 <= 2, f"break started at {i0}"
    assert tx == [1] * i0 + [0] * 176 + [1] * (260 - i0 - 176), "break low time"
    assert busy == [0] * i0 + [1] * 208 + [0] * (260 - i0 - 208), "break frame length"
    await expect(dut, CTL, 0x00, "SBRK cleared by the break frame")
    # break followed by a queued character
    await wr(dut, CTL, 0x05)
    await wr(dut, THR, 0xC3)
    await expect(dut, TFL, 1, "TFL")
    await wr(dut, CTL, 0x00)
    await expect_wave(dut, [(0, 176), (1, 32)] + frame_runs(0x03, 0xC3), 1, 0, "break then data")
    await expect(dut, CTL, 0x00, "SBRK")
    await expect(dut, TFL, 0, "TFL")
    # other format, SBRK set while running
    await wr(dut, LCR, 0x0C)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x15)
    await wr(dut, CTL, 0x04)
    await expect_wave(dut, [(0, 16 * 7 + 24), (1, 32)] + frame_runs(0x0C, 0x15), 1, 0, "break 5O1.5")
    await expect(dut, CTL, 0x00, "SBRK")
    await expect(dut, USR, 0x10, "idle")
    # only one break frame
    await wr(dut, LCR, 0x03)
    await wr(dut, CTL, 0x04)
    await expect_wave(dut, [(0, 176), (1, 32)], 1, 0, "single break")
    await fe(dut, 300)
    assert txd(dut) == 1
    # HTX in the middle of a frame
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x81)
    await wr(dut, THR, 0x7E)
    await wr(dut, CTL, 0x00)
    await wr(dut, CTL, 0x01)
    samples = await capture(dut, 320)
    runs = rle(samples)
    exp = merge(frame_runs(0x03, 0x81))
    assert runs[0][0] == 0 and 9 <= runs[0][1] <= 16, f"first run {runs[0]}"
    assert len(runs) == len(exp), f"HTX mid-frame: {runs} vs {exp}"
    for i in range(1, len(exp) - 1):
        assert runs[i] == exp[i], f"HTX mid-frame: {runs} vs {exp}"
    assert runs[-1][0] == 1
    await expect(dut, TFL, 1, "second char waits")
    await expect(dut, USR, 0x11, "transmitter idle, FIFO not empty")
    await wr(dut, CTL, 0x00)
    await expect_wave(dut, frame_runs(0x03, 0x7E), 1, 0, "after HTX release")
    await expect(dut, TFL, 0, "TFL")
    await expect(dut, USR, 0x10, "USR")
