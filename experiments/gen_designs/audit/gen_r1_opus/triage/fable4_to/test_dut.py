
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
    (0x00, 0x00), (0x04, 0x00), (0x08, 0x01), (0x0C, 0x00), (0x10, 0x00),
    (0x14, 0x60), (0x18, 0x00), (0x1C, 0x00), (0x20, 0x00), (0x24, 0x00),
    (0x28, 0x00), (0x2C, 0x04), (0x30, 0x10), (0x34, 0x00), (0x38, 0x00),
    (0x3C, 0x00), (0x40, 0x00), (0x44, 0x00), (0x7C, 0x00), (0x100, 0x00),
    (0x800, 0x00), (0xFFC, 0x00),
]


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def idle_inputs(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1


async def setup(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    idle_inputs(dut)
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def gated_clock(dut, ctl):
    while not ctl[0]:
        dut.PCLK.value = 0
        await Timer(5, "ns")
        dut.PCLK.value = 1
        await Timer(5, "ns")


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
    """Look at a register without a transfer (PRDATA is combinational)."""
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await ReadOnly()
    return int(dut.PRDATA.value)


async def expect(dut, addr, val, what=""):
    got = await peek(dut, addr)
    assert got == val, "%s addr %s: got %s expected %s" % (what, hex(addr), hex(got), hex(val))


async def expect_rd(dut, addr, val, what=""):
    got = await rd(dut, addr)
    assert got == val, "%s read addr %s: got %s expected %s" % (what, hex(addr), hex(got), hex(val))


async def init(dut, lcr=0x03, div=1, dlf=0, fcr=None):
    await wr(dut, LCR, 0x80)
    await wr(dut, 0x00, div & 0xFF)
    await wr(dut, 0x04, (div >> 8) & 0xFF)
    await wr(dut, DLF, dlf)
    await wr(dut, LCR, lcr)
    if fcr is not None:
        await wr(dut, FCR, fcr)
    await ClockCycles(dut.PCLK, 4)


def wbits(lcr):
    return 5 + (lcr & 3)


def pbit(lcr):
    return (lcr >> 3) & 1


def parity_bit(lcr, data):
    w = wbits(lcr)
    d = data & ((1 << w) - 1)
    x = bin(d).count("1") & 1
    if not (lcr & 0x08):
        return None
    if lcr & 0x20:
        return 0 if (lcr & 0x10) else 1
    return x if (lcr & 0x10) else 1 - x


def stop_ticks(lcr):
    if not (lcr & 4):
        return 16
    return 24 if (lcr & 3) == 0 else 32


def char_ticks(lcr):
    return 16 * (1 + wbits(lcr) + pbit(lcr)) + stop_ticks(lcr)


def wave(lcr, data, tick=1):
    w = wbits(lcr)
    bits = [0] + [(data >> i) & 1 for i in range(w)]
    p = parity_bit(lcr, data)
    if p is not None:
        bits.append(p)
    out = []
    for b in bits:
        out += [b] * (16 * tick)
    out += [1] * (stop_ticks(lcr) * tick)
    return out


def rx_frame(lcr, data, par=None, stop=1, bad_par=False):
    w = wbits(lcr)
    lv = [0] * 16
    for i in range(w):
        lv += [(data >> i) & 1] * 16
    if lcr & 8:
        p = parity_bit(lcr, data) if par is None else par
        if bad_par:
            p ^= 1
        lv += [p] * 16
    lv += [stop] * 16
    return lv


def rx_model(levels, lcr):
    """Receiver model per spec, one level per baud tick. Returns (data, pe, fe, bi, ne)."""
    w = wbits(lcr)
    p = pbit(lcr)
    chars = []
    state = 0
    m = 0
    bits = []
    noisy = False
    smp = []
    for lv in levels:
        if state == 0:
            if lv == 0:
                state = 1
                m = 0
                bits = []
                noisy = False
                smp = []
        elif state == 1:
            m += 1
            ph = m % 16
            b = m // 16
            if ph in (7, 8, 9):
                smp.append(lv)
            if ph == 9:
                val = 1 if sum(smp) >= 2 else 0
                nz = len(set(smp)) > 1
                smp = []
                if b == 0:
                    if val == 1:
                        state = 0
                    else:
                        noisy = noisy or nz
                else:
                    noisy = noisy or nz
                    bits.append(val)
                    if b == w + 1 + p:
                        data = 0
                        for i in range(w):
                            data |= bits[i] << i
                        par = bits[w] if p else 0
                        stop = bits[-1]
                        fe = 1 - stop
                        bi = 1 if (stop == 0 and data == 0 and (p == 0 or par == 0)) else 0
                        pe = 0
                        if p and not bi:
                            if par != parity_bit(lcr, data):
                                pe = 1
                        chars.append((data, pe, fe, bi, 1 if noisy else 0))
                        if not fe:
                            state = 0
                        elif bi:
                            state = 2
                        else:
                            m = 9
                            bits = []
                            noisy = False
                            smp = []
        else:
            if lv == 1:
                state = 0
    return chars


async def drive(dut, levels, hold=1):
    for lv in levels:
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = lv
        for _ in range(hold - 1):
            await FallingEdge(dut.PCLK)


async def check_fifo(dut, allchars):
    ovf = len(allchars) > 16
    chars = allchars[:16]
    await expect(dut, RFL, len(chars), "rfl")
    for i, c in enumerate(chars):
        rest = chars[i:]
        exp = 0x61 | (c[1] << 2) | (c[2] << 3) | (c[3] << 4)
        if any((r[1] or r[2] or r[3]) for r in rest):
            exp |= 0x80
        if ovf and i == 0:
            exp |= 0x02
        await expect_rd(dut, LSR, exp, "char %d lsr" % i)
        await expect_rd(dut, USR, 0x10 | (c[4] << 7), "char %d usr" % i)
        await expect_rd(dut, RBR, c[0], "char %d data" % i)
    await expect(dut, LSR, 0x60, "lsr after drain")
    await expect_rd(dut, USR, 0x10, "usr after drain")
    await expect(dut, RFL, 0, "rfl after drain")


async def run_stream(dut, lcr, levels, hold=1):
    chars = rx_model(levels, lcr)
    await drive(dut, levels, hold)
    await ClockCycles(dut.PCLK, 8)
    await check_fifo(dut, chars)
    return chars


async def sample_txd(dut, out, n):
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        out.append(int(dut.txd_o.value))


async def capture_tx(dut, exp, actions, tail=80, maxlead=24):
    """Run actions() while sampling txd; check exp follows the first 0, then idle."""
    out = []
    t = cocotb.start_soon(sample_txd(dut, out, len(exp) + tail))
    await actions()
    await t
    assert 0 in out, "no start bit seen"
    i = out.index(0)
    assert i <= maxlead, "start too late"
    got = out[i:i + len(exp)]
    assert got == exp, "tx waveform mismatch"
    rest = out[i + len(exp):]
    assert len(rest) > 20 and all(v == 1 for v in rest), "tx not idle after frames"


# ----------------------------------------------------------------------------
# tests
# ----------------------------------------------------------------------------
@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_reset_values(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    idle_inputs(dut)
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 5)
    for addr, val in RESET_VALS:
        await expect(dut, addr, val, "in reset")
        assert int(dut.txd_o.value) == 1
        assert int(dut.IRQ.value) == 0
        assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await ClockCycles(dut.PCLK, 3)
    for addr, val in RESET_VALS:
        await expect(dut, addr, val, "after reset")
        assert int(dut.txd_o.value) == 1
        assert int(dut.IRQ.value) == 0
        assert int(dut.PREADY.value) == 1
    await wr(dut, LCR, 0x80)
    await expect(dut, 0x00, 0x00, "dll reset")
    await expect(dut, 0x04, 0x00, "dlm reset")
    await expect(dut, LCR, 0x80)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_async_reset(dut):
    ctl = [False]
    cocotb.start_soon(gated_clock(dut, ctl))
    idle_inputs(dut)
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await wr(dut, LCR, 0x80)
    await wr(dut, 0x00, 0x34)
    await wr(dut, 0x04, 0x12)
    await wr(dut, DLF, 7)
    await wr(dut, LCR, 0x1B)
    await wr(dut, SCR, 0xA5)
    await wr(dut, FCR, 0x01)
    await wr(dut, CTL, 0x0B)
    await wr(dut, THR, 0x55)
    await wr(dut, THR, 0x66)
    await wr(dut, ADR, 0x77)
    await wr(dut, GLF, 5)
    await wr(dut, RTO, 9)
    await wr(dut, MCR, 0x1F)
    await wr(dut, IER, 0x8F)
    await ClockCycles(dut.PCLK, 4)
    await expect(dut, SCR, 0xA5)
    await expect(dut, TFL, 2)
    await expect(dut, MSR, 0xFB)
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    ctl[0] = True
    await Timer(20, "ns")
    # clock is stopped now
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.IRQ.value) == 0, "IRQ not reset asynchronously"
    assert int(dut.txd_o.value) == 1
    for addr, val in RESET_VALS:
        dut.PADDR.value = addr
        await Timer(1, "ns")
        got = int(dut.PRDATA.value)
        assert got == val, "async reset addr %s got %s" % (hex(addr), hex(got))
    ctl2 = [False]
    cocotb.start_soon(gated_clock(dut, ctl2))
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await wr(dut, LCR, 0x80)
    await expect(dut, 0x00, 0x00)
    await expect(dut, 0x04, 0x00)
    await wr(dut, LCR, 0x00)
    await expect(dut, IIR, 0x01)
    await expect(dut, TFL, 0)
    await expect(dut, USR, 0x10)
    await expect(dut, LSR, 0x60)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_register_rw(dut):
    await setup(dut)
    # CTL first (no baud ticks: SBRK cannot clear)
    await wr(dut, CTL, 0xFB)
    await expect(dut, CTL, 0x0B)
    await wr(dut, CTL, 0x00)
    await expect(dut, CTL, 0x00)
    await wr(dut, CTL, 0x04)
    await expect(dut, CTL, 0x04)
    await wr(dut, CTL, 0x00)
    await expect(dut, CTL, 0x04)
    await wr(dut, CTL, 0x0B)
    await expect(dut, CTL, 0x0F)
    await wr(dut, CTL, 0x01)
    await expect(dut, CTL, 0x05)
    await wr(dut, CTL, 0x02)
    await expect(dut, CTL, 0x06)
    await wr(dut, CTL, 0x08)
    await expect(dut, CTL, 0x0C)
    await wr(dut, CTL, 0x00)
    await expect(dut, CTL, 0x04)
    assert int(dut.txd_o.value) == 1

    for v in (0xFF, 0xA5, 0x5A, 0x00):
        await wr(dut, SCR, v)
        await expect(dut, SCR, v)
        await wr(dut, ADR, v)
        await expect(dut, ADR, v)
        await wr(dut, GLF, v)
        await expect(dut, GLF, v & 0x0F)
        await wr(dut, RTO, v)
        await expect(dut, RTO, v & 0x0F)
        await wr(dut, DLF, v)
        await expect(dut, DLF, v & 0x0F)
        await wr(dut, IER, v)
        await expect(dut, IER, v & 0x8F)
    for v in (0xFF, 0xA5, 0x5A, 0x00):
        await wr(dut, LCR, v)
        await expect(dut, LCR, v)
        assert int(dut.txd_o.value) == (0 if (v & 0x40) else 1), "break control on txd"
    for v in (0xFF, 0xA5, 0x5A, 0x00):
        await wr(dut, MCR, v)
        await expect(dut, MCR, v & 0x1F)
    # BC and LOOP on the pin
    await wr(dut, LCR, 0x40)
    await expect(dut, LCR, 0x40)
    assert int(dut.txd_o.value) == 0
    await wr(dut, MCR, 0x10)
    await expect(dut, MCR, 0x10)
    assert int(dut.txd_o.value) == 1
    await wr(dut, MCR, 0x00)
    await expect(dut, MCR, 0x00)
    assert int(dut.txd_o.value) == 0
    await wr(dut, LCR, 0x00)
    await expect(dut, LCR, 0x00)
    assert int(dut.txd_o.value) == 1

    # divisor latches
    await wr(dut, LCR, 0x80)
    await wr(dut, 0x00, 0xA7)
    await wr(dut, 0x04, 0x3C)
    await expect(dut, 0x00, 0xA7)
    await expect(dut, 0x04, 0x3C)
    await wr(dut, LCR, 0x00)
    await expect(dut, 0x00, 0x00)
    await expect(dut, 0x04, 0x00)
    await expect(dut, TFL, 0)

    # distinct values in all registers
    await wr(dut, SCR, 0x11)
    await wr(dut, LCR, 0x1B)
    await wr(dut, MCR, 0x0A)
    await wr(dut, GLF, 3)
    await wr(dut, RTO, 9)
    await wr(dut, DLF, 6)
    await wr(dut, ADR, 0xC4)
    await wr(dut, IER, 0x85)
    await wr(dut, CTL, 0x0A)
    # writes to read-only / unmapped registers
    for a in (LSR, MSR, TFL, RFL, USR, 0x40, 0x44, 0x7C, 0x11C, 0x80C, 0xFFC):
        await wr(dut, a, 0xFF)
    await expect(dut, SCR, 0x11)
    await expect(dut, LCR, 0x1B)
    await expect(dut, MCR, 0x0A)
    await expect(dut, GLF, 3)
    await expect(dut, RTO, 9)
    await expect(dut, DLF, 6)
    await expect(dut, ADR, 0xC4)
    await expect(dut, IER, 0x85)
    await expect(dut, CTL, 0x0E)
    await expect(dut, MSR, 0x00)
    await expect(dut, TFL, 0)
    await expect(dut, RFL, 0)
    await expect(dut, USR, 0x10)
    await expect(dut, 0x40, 0)
    await expect(dut, 0x11C, 0)
    await wr(dut, LCR, 0x9B)
    await expect(dut, 0x00, 0xA7)
    await expect(dut, 0x04, 0x3C)
    await wr(dut, LCR, 0x1B)
    await expect(dut, IER, 0x85)
    assert int(dut.PREADY.value) == 1


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_apb_protocol(dut):
    await setup(dut)
    # setup phase only
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = SCR
    dut.PWDATA.value = 0x5A
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await expect(dut, SCR, 0x00)
    await wr(dut, SCR, 0xC3)
    await expect(dut, SCR, 0xC3)
    await expect(dut, 0x1F, 0xC3)
    await expect(dut, 0x1D, 0xC3)
    await expect(dut, 0x1C | 0xABCDE000, 0xC3)
    await expect(dut, 0x11C, 0)
    await expect(dut, 0x41C, 0)
    await expect(dut, 0x81C, 0)
    await expect(dut, 0x400, 0)
    await wr(dut, 0x701E, 0x99)
    await expect(dut, SCR, 0x99)
    await wr(dut, 0x11C, 0x11)
    await wr(dut, 0x81C, 0x22)
    await wr(dut, 0x5C, 0x33)
    await expect(dut, SCR, 0x99)
    await wr(dut, SCR, 0xFFFFFF12)
    await expect(dut, SCR, 0x12)
    # single-cycle back-to-back writes (no setup phase needed per spec)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = SCR
    dut.PWDATA.value = 0x77
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = ADR
    dut.PWDATA.value = 0x88
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await expect(dut, SCR, 0x77)
    await expect(dut, ADR, 0x88)

    # read side effects need a full read transfer
    await init(dut, 0x03, 1)
    await drive(dut, rx_frame(0x03, 0x6B) + [1] * 8)
    await expect(dut, RFL, 1)
    await expect(dut, RBR, 0x6B)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = RBR
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    await expect(dut, RFL, 1)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x11)
    await expect(dut, RFL, 1)
    await expect(dut, TFL, 1)
    await wr(dut, LCR, 0x83)
    await expect_rd(dut, 0x00, 0x01, "dll")
    await wr(dut, 0x00, 0x01)
    await wr(dut, 0x04, 0x00)
    await expect(dut, TFL, 1)
    await wr(dut, LCR, 0x03)
    await expect(dut, RFL, 1)
    await expect(dut, IER, 0x00)
    await expect_rd(dut, RFL, 1)
    await expect_rd(dut, TFL, 1)
    await expect_rd(dut, LCR, 0x03)
    await expect_rd(dut, SCR, 0x77)
    await expect(dut, RFL, 1)
    await expect(dut, LSR, 0x01)
    await wr(dut, IER, 0x05)
    await wr(dut, LCR, 0x83)
    await expect(dut, 0x04, 0x00)
    await expect(dut, 0x00, 0x01)
    await wr(dut, LCR, 0x03)
    await expect(dut, IER, 0x05)
    await expect_rd(dut, RBR, 0x6B)
    await expect(dut, RFL, 0)
    await expect(dut, RBR, 0x00)
    await expect_rd(dut, RBR, 0x00)
    await expect(dut, RFL, 0)
    await expect(dut, TFL, 1)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_tx_latency_and_status(dut):
    await setup(dut)
    await init(dut, 0x03, 1)
    await expect(dut, LSR, 0x60)
    await expect(dut, USR, 0x10)
    await wr(dut, THR, 0x00)
    dut.PADDR.value = TFL
    await ReadOnly()
    assert int(dut.PRDATA.value) == 1
    assert int(dut.txd_o.value) == 1
    await FallingEdge(dut.PCLK)  # j = 1
    dut.PADDR.value = USR
    await ReadOnly()
    assert int(dut.txd_o.value) == 0, "start bit must begin one tick after the write"
    assert int(dut.PRDATA.value) == 0x13
    await FallingEdge(dut.PCLK)  # j = 2
    dut.PADDR.value = LSR
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x20
    for _ in range(158):
        await FallingEdge(dut.PCLK)  # j = 160
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x20, "transmitter must still be busy on the last tick"
    assert int(dut.txd_o.value) == 1
    await FallingEdge(dut.PCLK)  # j = 161
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x60, "transmitter must be idle after the last tick"
    await expect(dut, USR, 0x10)
    await expect(dut, TFL, 0)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_tx_frames(dut):
    await setup(dut)
    rng = random.Random(11)
    await init(dut, 0x03, 1, fcr=0x01)
    for wls in range(4):
        for stb in (0, 4):
            for par in (0x00, 0x08, 0x18, 0x28, 0x38):
                lcr = wls | stb | par
                await wr(dut, LCR, lcr)
                a = rng.randrange(256)
                b = rng.randrange(256)
                exp = wave(lcr, a) + wave(lcr, b)

                async def act():
                    await wr(dut, THR, a)
                    await wr(dut, THR, b)

                await capture_tx(dut, exp, act)
                await expect(dut, LSR, 0x60)
                await expect(dut, LCR, lcr)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_baud_fraction(dut):
    await setup(dut)
    await wr(dut, FCR, 0x01)
    for div, dlf in ((1, 0), (1, 15), (2, 1), (3, 5), (5, 8), (2, 0)):
        await init(dut, 0x03, div, dlf)
        await expect(dut, DLF, dlf)
        bl = 16 * div + dlf
        exp = []
        for d in (0x55, 0xA3):
            bits = [0] + [(d >> i) & 1 for i in range(8)] + [1]
            for b in bits:
                exp += [b] * bl

        async def act():
            await wr(dut, THR, 0x55)
            await wr(dut, THR, 0xA3)

        await capture_tx(dut, exp, act, tail=100, maxlead=30)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_baud_dlm(dut):
    await setup(dut)
    await init(dut, 0x03, 0x0101, 8)
    await wr(dut, THR, 0xFF)
    n = 0
    while int(dut.txd_o.value) == 1:
        await FallingEdge(dut.PCLK)
        n += 1
        assert n < 800, "no start bit"
    low = 0
    while int(dut.txd_o.value) == 0:
        await FallingEdge(dut.PCLK)
        low += 1
        assert low < 6000, "start bit too long"
    assert low == 16 * 257 + 8, "start bit length %d" % low
    # divisor 0: no ticks, nothing is sent
    await setup(dut)
    await wr(dut, LCR, 0x03)
    await wr(dut, THR, 0x00)
    for _ in range(100):
        await FallingEdge(dut.PCLK)
        assert int(dut.txd_o.value) == 1
    await expect(dut, TFL, 1)
    await expect(dut, USR, 0x11)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_tx_fifo(dut):
    await setup(dut)
    await init(dut, 0x03, 1, fcr=0x01)
    await expect(dut, IIR, 0xC1)
    await wr(dut, CTL, 0x01)
    vals = [(37 * i + 11) & 0xFF for i in range(17)]
    for i, v in enumerate(vals):
        await wr(dut, THR, v)
        await expect(dut, TFL, min(i + 1, 16))
    await expect(dut, LSR, 0x00)
    await expect(dut, USR, 0x11)
    await expect(dut, CTL, 0x01)
    out = []
    await sample_txd(dut, out, 60)
    assert all(v == 1 for v in out), "HTX must hold the transmitter"
    await expect(dut, TFL, 16)
    exp = []
    for v in vals[:16]:
        exp += wave(0x03, v)

    async def act():
        await wr(dut, CTL, 0x00)

    await capture_tx(dut, exp, act)
    await expect(dut, TFL, 0)
    await expect(dut, LSR, 0x60)

    # TX FIFO clear during a frame does not abort the frame
    async def act2():
        await wr(dut, THR, 0xB1)
        await wr(dut, THR, 0x22)
        await wr(dut, THR, 0x33)
        await wr(dut, FCR, 0x05)
        await expect(dut, TFL, 0)

    await capture_tx(dut, wave(0x03, 0xB1), act2, tail=250)

    # HTX during a frame does not stop it but stops the next one
    async def act3():
        await wr(dut, THR, 0x4D)
        await wr(dut, THR, 0x22)
        await wr(dut, CTL, 0x01)

    await capture_tx(dut, wave(0x03, 0x4D), act3, tail=250)
    await expect(dut, TFL, 1)
    await expect(dut, USR, 0x11)
    await expect(dut, LSR, 0x00)

    # FCR semantics on the TX FIFO
    await wr(dut, FCR, 0x01)
    await expect(dut, TFL, 1)
    await wr(dut, FCR, 0x03)
    await expect(dut, TFL, 1)
    await wr(dut, FCR, 0x09)
    await expect(dut, TFL, 1)
    await wr(dut, THR, 0x23)
    await expect(dut, TFL, 2)
    await wr(dut, FCR, 0x05)
    await expect(dut, TFL, 0)
    await wr(dut, THR, 0x23)
    await wr(dut, THR, 0x24)
    await expect(dut, TFL, 2)
    await wr(dut, FCR, 0x00)
    await expect(dut, TFL, 0)
    await expect(dut, IIR, 0x01)
    # 16450 mode: capacity 1, a second write replaces
    await wr(dut, THR, 0xA1)
    await expect(dut, TFL, 1)
    await wr(dut, FCR, 0x06)
    await expect(dut, TFL, 1)
    await wr(dut, FCR, 0x00)
    await expect(dut, TFL, 1)
    await wr(dut, THR, 0x5C)
    await expect(dut, TFL, 1)
    await expect(dut, LSR, 0x00)

    async def act4():
        await wr(dut, CTL, 0x00)

    await capture_tx(dut, wave(0x03, 0x5C), act4, tail=250)
    await expect(dut, LSR, 0x60)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x01)
    await expect(dut, TFL, 1)
    await wr(dut, FCR, 0x01)
    await expect(dut, TFL, 0)
    await expect(dut, IIR, 0xC1)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_tx_lcr_capture_and_break(dut):
    await setup(dut)
    await init(dut, 0x03, 1, fcr=0x01)

    async def act():
        await wr(dut, THR, 0xC3)
        await wr(dut, LCR, 0x1C)

    await capture_tx(dut, wave(0x03, 0xC3), act, tail=120)
    await expect(dut, LCR, 0x1C)

    for lcr in (0x03, 0x1C, 0x0F):
        await wr(dut, LCR, lcr)
        await wr(dut, CTL, 0x01)
        await wr(dut, THR, 0x69)
        await wr(dut, CTL, 0x05)
        await expect(dut, CTL, 0x05)
        out = []
        await sample_txd(dut, out, 50)
        assert all(v == 1 for v in out)
        await expect(dut, CTL, 0x05)
        await expect(dut, TFL, 1)
        low = 16 * (wbits(lcr) + 1 + pbit(lcr)) + stop_ticks(lcr)
        exp = [0] * low + [1] * 32 + wave(lcr, 0x69)

        async def act2():
            await wr(dut, CTL, 0x00)
            await ClockCycles(dut.PCLK, 6)
            await expect(dut, CTL, 0x00)
            await expect(dut, USR, 0x13)
            await expect(dut, TFL, 1)
            await expect(dut, LSR, 0x00)

        await capture_tx(dut, exp, act2, tail=100)
        await expect(dut, CTL, 0x00)
        await expect(dut, LSR, 0x60)
        await expect(dut, USR, 0x10)

    # break frame alone, then idle
    await wr(dut, LCR, 0x03)

    async def act3():
        await wr(dut, CTL, 0x04)

    await capture_tx(dut, [0] * 160, act3, tail=300)
    await expect(dut, CTL, 0x00)
    await expect(dut, USR, 0x10)

    # BC forces the pin low at once and releases it
    await wr(dut, LCR, 0x43)
    assert int(dut.txd_o.value) == 0
    await wr(dut, MCR, 0x10)
    assert int(dut.txd_o.value) == 1
    await wr(dut, MCR, 0x00)
    assert int(dut.txd_o.value) == 0
    await wr(dut, LCR, 0x03)
    assert int(dut.txd_o.value) == 1


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_thre_flag_and_ptime(dut):
    await setup(dut)
    await init(dut, 0x03, 1)
    await expect(dut, IIR, 0x01)
    assert int(dut.IRQ.value) == 0
    await wr(dut, IER, 0x02)
    dut.PADDR.value = IIR
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x02
    assert int(dut.IRQ.value) == 0, "IRQ is registered: one cycle after IIR"
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    await expect_rd(dut, IIR, 0x02)
    await expect(dut, IIR, 0x01)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    await expect(dut, LSR, 0x60)
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0x02)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x41)
    await expect(dut, IIR, 0x01)
    await expect(dut, LSR, 0x00)
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0x01)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    await wr(dut, CTL, 0x00)
    await ClockCycles(dut.PCLK, 3)
    await expect(dut, IIR, 0x02)
    await expect(dut, LSR, 0x20)
    assert int(dut.IRQ.value) == 1
    await wr(dut, THR, 0x42)
    await expect(dut, IIR, 0x01)
    await expect(dut, LSR, 0x00)
    await ClockCycles(dut.PCLK, 200)
    await expect(dut, IIR, 0x02)
    await expect(dut, LSR, 0x20)
    await ClockCycles(dut.PCLK, 200)
    await expect(dut, LSR, 0x60)
    await expect(dut, IIR, 0x02)
    # ETBEI masks it
    await wr(dut, IER, 0x00)
    await expect(dut, IIR, 0x01)
    await wr(dut, IER, 0x0D)
    await expect(dut, IIR, 0x01)

    # FIFO mode: flag set by TX FIFO clear
    await wr(dut, FCR, 0x01)
    await wr(dut, CTL, 0x01)
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0xC2)
    await wr(dut, THR, 0x01)
    await wr(dut, THR, 0x02)
    await expect(dut, IIR, 0xC1)
    await wr(dut, FCR, 0x05)
    await expect(dut, IIR, 0xC2)
    await expect_rd(dut, IIR, 0xC2)
    await expect(dut, IIR, 0xC1)
    await wr(dut, FCR, 0x05)  # already empty: no transition
    await expect(dut, IIR, 0xC1)

    # PTIME mode
    await wr(dut, IER, 0x82)
    await expect(dut, IER, 0x82)
    for tet, lvl in enumerate((0, 2, 4, 8)):
        await wr(dut, FCR, 0x05 | (tet << 4))
        for n in range(17):
            await expect(dut, IIR, 0xC2 if n <= lvl else 0xC1, "ptime tet %d level %d" % (tet, n))
            await expect(dut, LSR, 0x40 if n == 0 else (0x20 if n == 16 else 0x00), "ptime lsr")
            if n == 0:
                await expect_rd(dut, IIR, 0xC2)
                await expect(dut, IIR, 0xC2)
            if n < 16:
                await wr(dut, THR, n)
        await wr(dut, THR, 0xEE)
        await expect(dut, TFL, 16)
        await expect(dut, LSR, 0x20)
        assert int(dut.IRQ.value) == 0
    await wr(dut, IER, 0x02)
    await expect(dut, LSR, 0x00)
    await expect(dut, IIR, 0xC1)
    await wr(dut, FCR, 0x05)
    await expect(dut, IIR, 0xC2)
    await expect(dut, LSR, 0x60)
    # PTIME bit without FIFOs is not PTIME mode
    await wr(dut, FCR, 0x00)
    await wr(dut, IER, 0x82)
    await expect(dut, LSR, 0x60)
    await expect(dut, IIR, 0x02)
    await wr(dut, THR, 0x10)
    await expect(dut, LSR, 0x00)
    await expect(dut, IIR, 0x01)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_latency(dut):
    await setup(dut)
    await init(dut, 0x03, 1)
    for lcr, d in ((0x03, 0xD2), (0x18, 0x15)):
        await wr(dut, LCR, lcr)
        kx = 16 * (wbits(lcr) + 1 + pbit(lcr)) + 12
        lv = rx_frame(lcr, d) + [1] * 20
        # pass 1: USR
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = USR
        rec = []
        for v in lv:
            await FallingEdge(dut.PCLK)
            rec.append(int(dut.PRDATA.value))
            dut.rxd_i.value = v
        assert rec[0] == 0x10 and rec[1] == 0x10
        assert rec[2] == 0x00, "synchronizer delay"
        assert rec[3] == 0x05, "receiver must be busy after the start tick"
        assert rec[kx - 1] == 0x15, "receiver still busy on stop phase 9"
        assert rec[kx] == 0x10, "receiver idle after stop phase 9"
        await expect(dut, LSR, 0x61)
        await expect_rd(dut, RBR, d)
        # pass 2: RFL
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = RFL
        rec = []
        for v in lv:
            await FallingEdge(dut.PCLK)
            rec.append(int(dut.PRDATA.value))
            dut.rxd_i.value = v
        assert all(x == 0 for x in rec[:kx + 1]), "character pushed too early"
        assert rec[kx + 1] == 1, "character pushed too late"
        await expect_rd(dut, RBR, d)
        await expect(dut, LSR, 0x60)


async def rx_coincident(dut, levels, kx, addr, write, data=0):
    for k, lv in enumerate(levels):
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = lv
        if k == kx:
            dut.PSEL.value = 1
            dut.PENABLE.value = 1
            dut.PWRITE.value = 1 if write else 0
            dut.PADDR.value = addr
            dut.PWDATA.value = data
        elif k == kx + 1:
            dut.PSEL.value = 0
            dut.PENABLE.value = 0
            dut.PWRITE.value = 0


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_coincident(dut):
    await setup(dut)
    await init(dut, 0x03, 1)
    # RBR read in the transfer cycle with a full 1-entry FIFO: no overrun
    await drive(dut, rx_frame(0x03, 0x31) + [1] * 8)
    await expect(dut, LSR, 0x61)
    await rx_coincident(dut, rx_frame(0x03, 0x4E) + [1] * 10, 156, RBR, False)
    await expect(dut, LSR, 0x61)
    await expect(dut, RFL, 1)
    await expect_rd(dut, RBR, 0x4E)
    await expect(dut, LSR, 0x60)
    # overrun with an LSR read in the same cycle: OE stays set
    await drive(dut, rx_frame(0x03, 0x31) + [1] * 8)
    await rx_coincident(dut, rx_frame(0x03, 0x4F) + [1] * 10, 156, LSR, False)
    await expect(dut, LSR, 0x63)
    await expect(dut, RBR, 0x4F)
    await expect_rd(dut, LSR, 0x63)
    await expect(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x4F)
    # PE set at the same edge as an LSR read
    await wr(dut, LCR, 0x1B)
    await rx_coincident(dut, rx_frame(0x1B, 0x3C, bad_par=True) + [1] * 10, 172, LSR, False)
    await expect(dut, LSR, 0x65)
    await expect_rd(dut, LSR, 0x65)
    await expect(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x3C)
    # NE set at the same edge as a USR read
    await wr(dut, LCR, 0x03)
    f = rx_frame(0x03, 0x5A)
    f[16 * 4 + 7] ^= 1
    await rx_coincident(dut, f + [1] * 10, 156, USR, False)
    await expect(dut, USR, 0x90)
    await expect_rd(dut, USR, 0x90)
    await expect(dut, USR, 0x10)
    await expect_rd(dut, RBR, 0x5A)
    # RX FIFO cleared in the transfer cycle: character lost, no overrun
    await wr(dut, FCR, 0x01)
    await rx_coincident(dut, rx_frame(0x03, 0x77) + [1] * 10, 156, FCR, True, 0x03)
    await expect(dut, RFL, 0)
    await expect(dut, LSR, 0x60)
    await drive(dut, rx_frame(0x03, 0x78) + [1] * 8)
    await expect(dut, RFL, 1)
    await expect_rd(dut, RBR, 0x78)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_16450_directed(dut):
    await setup(dut)
    lcr = 0x1B
    await init(dut, lcr, 1)
    await drive(dut, rx_frame(lcr, 0x5A) + [1] * 8)
    await expect(dut, LSR, 0x61)
    await expect(dut, RBR, 0x5A)
    await expect(dut, RFL, 1)
    await expect(dut, IIR, 0x01)
    await expect(dut, USR, 0x10)
    await expect_rd(dut, RBR, 0x5A)
    await expect(dut, LSR, 0x60)
    await expect(dut, RBR, 0x00)
    await expect(dut, RFL, 0)
    # parity error
    await drive(dut, rx_frame(lcr, 0x33, bad_par=True) + [1] * 8)
    await expect(dut, LSR, 0x65)
    await expect_rd(dut, LSR, 0x65)
    await expect(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x33)
    # sticky flag survives the pop
    await drive(dut, rx_frame(lcr, 0x44, bad_par=True) + [1] * 8)
    await expect_rd(dut, RBR, 0x44)
    await expect(dut, LSR, 0x64)
    await wr(dut, FCR, 0x02)
    await expect(dut, LSR, 0x64)
    await expect_rd(dut, LSR, 0x64)
    await expect(dut, LSR, 0x60)
    # overrun: replacement in 16450 mode
    await drive(dut, rx_frame(lcr, 0x11) + [1] * 8)
    await wr(dut, FCR, 0x06)  # FIFOE stays 0: no effect
    await expect(dut, RFL, 1)
    await drive(dut, rx_frame(lcr, 0x22, bad_par=True) + [1] * 8)
    await expect(dut, LSR, 0x67)
    await expect(dut, RBR, 0x22)
    await expect(dut, RFL, 1)
    await wr(dut, IER, 0x04)
    await expect(dut, IIR, 0x06)
    await wr(dut, IER, 0x01)
    await expect(dut, IIR, 0x04)
    await wr(dut, IER, 0x00)
    await expect_rd(dut, LSR, 0x67)
    await expect(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x22)
    await expect(dut, LSR, 0x60)
    # break with odd parity: BI, FE, no PE, one character only
    await wr(dut, LCR, 0x0B)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 100)
    await expect(dut, USR, 0x05)
    await ClockCycles(dut.PCLK, 200)
    await expect(dut, USR, 0x09)
    await expect(dut, LSR, 0x79)
    await expect(dut, RFL, 1)
    await ClockCycles(dut.PCLK, 300)
    await expect(dut, LSR, 0x79)
    await expect(dut, USR, 0x09)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 8)
    await expect(dut, USR, 0x10)
    await ClockCycles(dut.PCLK, 200)
    await expect(dut, RFL, 1)
    await expect_rd(dut, LSR, 0x79)
    await expect(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x00)
    await expect(dut, LSR, 0x60)
    # receiver captures LCR at the start of a frame
    await wr(dut, LCR, 0x03)
    t = cocotb.start_soon(drive(dut, rx_frame(0x03, 0xC3) + [1] * 8))
    await ClockCycles(dut.PCLK, 30)
    await wr(dut, LCR, 0x00)
    await t
    await ClockCycles(dut.PCLK, 100)
    await expect(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0xC3)
    await expect(dut, RFL, 0)
    await wr(dut, LCR, 0x03)
    # glitch filter removes single-cycle glitches
    await wr(dut, GLF, 3)
    f = rx_frame(0x03, 0x96)
    for b in range(1, 10):
        f[16 * b + 8] ^= 1
    await drive(dut, f + [1] * 20)
    await expect(dut, LSR, 0x61)
    await expect(dut, USR, 0x10)
    await expect_rd(dut, RBR, 0x96)
    await wr(dut, GLF, 0)
    await ClockCycles(dut.PCLK, 4)
    await drive(dut, f + [1] * 20)
    await expect(dut, LSR, 0x61)
    await expect(dut, USR, 0x90)
    await expect_rd(dut, RBR, 0x96)
    await expect_rd(dut, USR, 0x90)
    await expect(dut, USR, 0x10)
    # RX FIFO vs FCR
    await wr(dut, FCR, 0x01)
    await drive(dut, rx_frame(0x03, 0x12) + [1] * 8)
    await drive(dut, rx_frame(0x03, 0x13) + [1] * 8)
    await expect(dut, RFL, 2)
    await wr(dut, FCR, 0x05)
    await expect(dut, RFL, 2)
    await wr(dut, FCR, 0x01)
    await expect(dut, RFL, 2)
    await wr(dut, FCR, 0x03)
    await expect(dut, RFL, 0)
    await drive(dut, rx_frame(0x03, 0x12) + [1] * 8)
    await expect(dut, RFL, 1)
    await wr(dut, FCR, 0x00)
    await expect(dut, RFL, 0)
    await drive(dut, rx_frame(0x03, 0x14) + [1] * 8)
    await expect(dut, RFL, 1)
    await wr(dut, FCR, 0x00)
    await expect(dut, RFL, 1)
    await wr(dut, FCR, 0x01)
    await expect(dut, RFL, 0)
    await expect(dut, LSR, 0x60)


def noise_stream(lcr, cases):
    lv = [1] * 20
    d = 0xA6
    for b, phs in cases:
        f = rx_frame(lcr, d)
        for ph in phs:
            f[16 * b + ph] ^= 1
        lv += f + [1] * 24
        d = (d * 7 + 13) & 0xFF
    lv += [1] * 260
    return lv


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_noise_directed(dut):
    await setup(dut)
    await init(dut, 0x03, 1, fcr=0x01)
    await wr(dut, RTO, 0)
    cases = [(4, [6]), (4, [7]), (4, [8]), (4, [9]), (4, [10]), (4, [7, 8]),
             (4, [8, 9]), (4, [7, 9]), (0, [7]), (0, [9]), (9, [8]),
             (1, [7, 8, 9]), (2, [6, 10])]
    chars = await run_stream(dut, 0x03, noise_stream(0x03, cases))
    assert len(chars) == 13
    await run_stream(dut, 0x03, noise_stream(0x03, [(0, [8, 9]), (3, [5]), (0, [7, 8, 9])]))
    await run_stream(dut, 0x03, noise_stream(0x03, [(9, [7, 8]), (5, [11])]))
    await run_stream(dut, 0x03, noise_stream(0x03, [(9, [8, 9]), (1, [9])]))
    await wr(dut, LCR, 0x1B)
    cases = [(9, [7]), (9, [8, 9]), (9, [6]), (10, [9]), (8, [7, 8]), (1, [8])]
    await run_stream(dut, 0x1B, noise_stream(0x1B, cases))
    await wr(dut, LCR, 0x08)
    cases = [(6, [9]), (6, [7, 9]), (5, [8]), (7, [10]), (7, [7])]
    await run_stream(dut, 0x08, noise_stream(0x08, cases))


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_framing_break_directed(dut):
    await setup(dut)
    await init(dut, 0x1B, 1, fcr=0x01)
    await wr(dut, RTO, 0)
    lcr = 0x1B
    lv = [1] * 20 + rx_frame(lcr, 0x81, stop=0) + [1] * 300
    lv += rx_frame(lcr, 0x00, par=1, stop=0) + [1] * 300
    lv += [0] * 400 + [1] * 30 + rx_frame(lcr, 0x00) + [1] * 20
    lv += rx_frame(lcr, 0x7E, bad_par=True, stop=0) + [1] * 300
    chars = await run_stream(dut, lcr, lv)
    assert len(chars) >= 5
    for lcr in (0x0B, 0x03, 0x00, 0x2A, 0x3A):
        await wr(dut, LCR, lcr)
        lv = [1] * 20 + [0] * 300 + [1] * 40 + rx_frame(lcr, 0x35, stop=0) + [1] * 300
        lv += rx_frame(lcr, 0x00, stop=0) + [1] * 300
        await run_stream(dut, lcr, lv)


def gen_stream(rng, lcr, nframes, nflips):
    lv = [1] * rng.randint(20, 40)
    for _ in range(nframes):
        d = rng.randrange(256)
        r = rng.random()
        if r < 0.1:
            lv += [0] * rng.randint(200, 420)
        else:
            bad = (rng.random() < 0.3) and bool(lcr & 8)
            stop = 0 if rng.random() < 0.15 else 1
            lv += rx_frame(lcr, d, bad_par=bad, stop=stop)
        lv += [1] * rng.randint(0, 40)
    n = len(lv)
    for _ in range(nflips):
        i = rng.randrange(20, n)
        lv[i] ^= 1
        if rng.random() < 0.4 and i + 1 < n:
            lv[i + 1] ^= 1
    lv += [1] * 260
    return lv


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_random_streams(dut):
    await setup(dut)
    rng = random.Random(2024)
    await init(dut, 0x03, 1, fcr=0x01)
    await wr(dut, RTO, 0)
    for n, lcr in enumerate((0x03, 0x00, 0x1B, 0x0A, 0x2D, 0x3E, 0x07, 0x19, 0x39, 0x02)):
        await wr(dut, LCR, lcr)
        while True:
            lv = gen_stream(rng, lcr, 6, 0 if n == 0 else 7)
            if len(rx_model(lv, lcr)) <= 16:
                break
        await run_stream(dut, lcr, lv)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_random_div2(dut):
    await setup(dut)
    rng = random.Random(77)
    await init(dut, 0x1A, 2, fcr=0x01)
    await wr(dut, RTO, 0)
    while True:
        lv = gen_stream(rng, 0x1A, 5, 6)
        if len(rx_model(lv, 0x1A)) <= 16:
            break
    await run_stream(dut, 0x1A, lv, hold=2)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_glitch_filter(dut):
    await setup(dut)
    rng = random.Random(5)
    for n in (0, 1, 2, 3, 5, 8, 15):
        await wr(dut, GLF, n)
        await expect(dut, GLF, n)
        await ClockCycles(dut.PCLK, 40)
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = USR
        ff1 = 1
        s = 1
        f = 1
        c = 0
        seq = []
        lvl = 0
        while len(seq) < 260:
            seq += [lvl] * rng.randint(1, n + 5)
            lvl ^= 1
        seq += [1] * 40
        for k, r in enumerate(seq):
            await FallingEdge(dut.PCLK)
            got = int(dut.PRDATA.value)
            pin = s if n == 0 else f
            assert got == (pin << 4), "glf %d step %d: got %s" % (n, k, hex(got))
            dut.rxd_i.value = r
            if n == 0:
                nf = s
                nc = 0
            elif s == f:
                nf = f
                nc = 0
            elif c >= n - 1:
                nf = s
                nc = 0
            else:
                nf = f
                nc = c + 1
            s = ff1
            ff1 = r
            f = nf
            c = nc
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = 1
        await expect(dut, RFL, 0)


async def loop_send(dut, v, level):
    await wr(dut, THR, v)
    for _ in range(300):
        if await peek(dut, RFL) == level:
            return
    assert False, "loopback character not received"


async def mon_txd_high(dut, bad):
    while True:
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) != 1:
            bad.append(1)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_loopback(dut):
    await setup(dut)
    await init(dut, 0x03, 1, fcr=0x01)
    await wr(dut, RTO, 0)
    await wr(dut, MCR, 0x10)
    await ClockCycles(dut.PCLK, 3)
    bad = []
    mon = cocotb.start_soon(mon_txd_high(dut, bad))
    vals = [0x00, 0xFF, 0xA5, 0x3C]
    for i, v in enumerate(vals):
        await wr(dut, THR, v)
        await ClockCycles(dut.PCLK, 50)
        u = await peek(dut, USR)
        assert (u & 0x1EF) == 0x07, "usr during loop frame %s" % hex(u)
        for _ in range(300):
            if await peek(dut, RFL) == i + 1:
                break
        await expect(dut, RFL, i + 1)
    await ClockCycles(dut.PCLK, 30)
    await expect(dut, LSR, 0x61)
    await expect(dut, USR, 0x10)
    for v in vals:
        await expect_rd(dut, RBR, v)
    await expect(dut, LSR, 0x60)
    # rxd_i is ignored in loopback
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 300)
    await expect(dut, USR, 0x10)
    await expect(dut, RFL, 0)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 10)
    # other formats
    await wr(dut, LCR, 0x1A)
    await loop_send(dut, 0xFF, 1)
    await loop_send(dut, 0xD2, 2)
    await ClockCycles(dut.PCLK, 40)
    await expect(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x7F)
    await expect_rd(dut, RBR, 0x52)
    await wr(dut, LCR, 0x2C)
    await loop_send(dut, 0xF5, 1)
    await ClockCycles(dut.PCLK, 60)
    await expect(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x15)
    await expect_rd(dut, USR, 0x10)
    # send-break in loopback is received as a break
    await wr(dut, LCR, 0x03)
    await wr(dut, CTL, 0x04)
    await ClockCycles(dut.PCLK, 260)
    await expect(dut, LSR, 0xF9)
    await expect(dut, RFL, 1)
    await expect(dut, USR, 0x10)
    await expect(dut, CTL, 0x00)
    await expect_rd(dut, LSR, 0xF9)
    await expect(dut, LSR, 0xE1)
    await expect_rd(dut, RBR, 0x00)
    await expect(dut, LSR, 0x60)
    # break control is applied to the looped-back value
    await wr(dut, LCR, 0x43)
    await ClockCycles(dut.PCLK, 220)
    await expect(dut, USR, 0x09)
    await expect(dut, LSR, 0xF9)
    await wr(dut, LCR, 0x03)
    await ClockCycles(dut.PCLK, 4)
    await expect(dut, USR, 0x10)
    await expect(dut, RFL, 1)
    await expect_rd(dut, LSR, 0xF9)
    await expect_rd(dut, RBR, 0x00)
    await ClockCycles(dut.PCLK, 100)
    await expect(dut, RFL, 0)
    assert not bad, "txd_o must stay 1 in loopback"
    mon.cancel()
    # leave loopback: frames go to the pin and are not received
    await wr(dut, MCR, 0x00)

    async def act():
        await wr(dut, THR, 0x55)

    await capture_tx(dut, wave(0x03, 0x55), act, tail=60)
    await expect(dut, RFL, 0)
    await expect(dut, LSR, 0x60)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_fifo_trigger_overrun(dut):
    await setup(dut)
    await init(dut, 0x03, 1, fcr=0x01)
    await wr(dut, RTO, 0)
    await wr(dut, IER, 0x01)
    await wr(dut, MCR, 0x10)
    await expect(dut, IIR, 0xC1)
    vals = [(i * 29 + 7) & 0xFF for i in range(17)]
    trig = (1, 4, 8, 14)
    for n in range(1, 17):
        await loop_send(dut, vals[n - 1], n)
        if n in (1, 3, 4, 7, 8, 13, 14, 16):
            for code in range(4):
                await wr(dut, FCR, 0x01 | (code << 6))
                await expect(dut, IIR, 0xC4 if n >= trig[code] else 0xC1, "level %d code %d" % (n, code))
                await FallingEdge(dut.PCLK)
                assert int(dut.IRQ.value) == (1 if n >= trig[code] else 0)
            await expect(dut, RFL, n)
    await ClockCycles(dut.PCLK, 40)
    await expect(dut, LSR, 0x61)
    await wr(dut, THR, vals[16])
    await ClockCycles(dut.PCLK, 240)
    await expect(dut, RFL, 16)
    await expect(dut, LSR, 0x63)
    await expect(dut, IIR, 0xC4)
    await wr(dut, IER, 0x05)
    await expect(dut, IIR, 0xC6)
    await expect_rd(dut, LSR, 0x63)
    await expect(dut, LSR, 0x61)
    await expect(dut, IIR, 0xC4)
    for i in range(16):
        await expect_rd(dut, RBR, vals[i], "fifo order %d" % i)
        await expect(dut, RFL, 15 - i)
    await expect(dut, LSR, 0x60)
    await expect(dut, IIR, 0xC1)
    # 16450 mode: RDA trigger is 1
    await wr(dut, FCR, 0xC1)
    await wr(dut, FCR, 0x00)
    await loop_send(dut, 0x9A, 1)
    await expect(dut, IIR, 0x04)
    await expect_rd(dut, RBR, 0x9A)
    await expect(dut, IIR, 0x01)


async def tout_case(dut, lcr, rto):
    await wr(dut, FCR, 0x03)
    await wr(dut, LCR, lcr)
    await wr(dut, RTO, rto)
    limit = rto * char_ticks(lcr)
    await expect(dut, USR, 0x10)
    await drive(dut, rx_frame(lcr, 0x35) + [1] * 8)
    await ClockCycles(dut.PCLK, limit - 15)
    await expect(dut, USR, 0x10, "timeout too early lcr %s" % hex(lcr))
    await ClockCycles(dut.PCLK, 12)
    await expect(dut, USR, 0x30, "timeout too late lcr %s" % hex(lcr))


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_timeout(dut):
    await setup(dut)
    await init(dut, 0x03, 1, fcr=0x01)
    await expect(dut, RTO, 4)
    # A: USR read does not clear, RBR read does
    await tout_case(dut, 0x03, 1)
    await expect_rd(dut, USR, 0x30)
    await expect(dut, USR, 0x30)
    await expect_rd(dut, RBR, 0x35)
    await expect(dut, USR, 0x10)
    # B: a new character keeps TOUT; RX FIFO clear clears it
    await tout_case(dut, 0x03, 2)
    await drive(dut, rx_frame(0x03, 0x99) + [1] * 8)
    await expect(dut, USR, 0x30)
    await expect(dut, RFL, 2)
    await wr(dut, FCR, 0x05)
    await expect(dut, USR, 0x30)
    await wr(dut, FCR, 0x03)
    await expect(dut, USR, 0x10)
    # C: RTO = 0 and LCR changes keep TOUT
    await tout_case(dut, 0x1F, 2)
    await wr(dut, RTO, 0)
    await wr(dut, LCR, 0x03)
    await ClockCycles(dut.PCLK, 5)
    await expect(dut, USR, 0x30)
    await tout_case(dut, 0x04, 3)
    await tout_case(dut, 0x0A, 1)
    await tout_case(dut, 0x01, 4)
    await tout_case(dut, 0x00, 15)
    await tout_case(dut, 0x3F, 1)
    await tout_case(dut, 0x0C, 2)

    _c.start_soon(_dbg_trace(dut, ['rx_count', 'rx_push_ok', 'rto', 'to_limit', 'tout', 'rx_clr', 'lcr'], 1200))
    # timer restarts on a push
    limit = 320
    await wr(dut, FCR, 0x03)
    await wr(dut, LCR, 0x03)
    await wr(dut, RTO, 2)
    await drive(dut, rx_frame(0x03, 0x41) + [1] * 8)
    await ClockCycles(dut.PCLK, 200)
    await drive(dut, rx_frame(0x03, 0x42) + [1] * 8)
    await expect(dut, USR, 0x10)
    await ClockCycles(dut.PCLK, limit - 30)
    await expect(dut, USR, 0x10)
    await ClockCycles(dut.PCLK, 40)
    await expect(dut, USR, 0x30)
    # timer restarts on an RBR read
    await expect_rd(dut, RBR, 0x41)
    await expect(dut, USR, 0x10)
    await ClockCycles(dut.PCLK, limit - 30)
    await expect(dut, USR, 0x10)
    await ClockCycles(dut.PCLK, 60)
    await expect(dut, USR, 0x30)
    await expect_rd(dut, RBR, 0x42)
    await expect(dut, USR, 0x10)
    await ClockCycles(dut.PCLK, 400)
    await expect(dut, USR, 0x10)  # empty FIFO: no timeout
    # RTO = 0: no timeout; then it runs once RTO is set
    await wr(dut, RTO, 0)
    await drive(dut, rx_frame(0x03, 0x43) + [1] * 8)
    await ClockCycles(dut.PCLK, 500)
    await expect(dut, USR, 0x10)
    await wr(dut, RTO, 1)
    await ClockCycles(dut.PCLK, 120)
    await expect(dut, USR, 0x10)
    await ClockCycles(dut.PCLK, 80)
    await expect(dut, USR, 0x30)
    await wr(dut, FCR, 0x03)
    await expect(dut, USR, 0x10)
    # FIFOs disabled: no timeout
    await wr(dut, FCR, 0x00)
    await drive(dut, rx_frame(0x03, 0x44) + [1] * 8)
    await ClockCycles(dut.PCLK, 400)
    await expect(dut, USR, 0x10)
    await expect(dut, LSR, 0x61)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_modem_status(dut):
    await setup(dut)
    await wr(dut, MCR, 0x0F)
    await ClockCycles(dut.PCLK, 2)
    await expect(dut, MCR, 0x0F)
    await expect(dut, MSR, 0x00)
    await wr(dut, MCR, 0x1F)
    await ClockCycles(dut.PCLK, 2)
    await expect_rd(dut, MSR, 0xFB)
    await expect(dut, MSR, 0xF0)
    await wr(dut, MCR, 0x1B)
    await ClockCycles(dut.PCLK, 2)
    await expect_rd(dut, MSR, 0xB4)
    await expect(dut, MSR, 0xB0)
    await wr(dut, MCR, 0x1F)
    await ClockCycles(dut.PCLK, 2)
    await expect(dut, MSR, 0xF0)
    await wr(dut, MCR, 0x11)
    await ClockCycles(dut.PCLK, 2)
    await expect(dut, MSR, 0x2D)
    await wr(dut, MSR, 0xFF)
    await expect(dut, MSR, 0x2D)
    await expect(dut, IIR, 0x01)
    await wr(dut, IER, 0x08)
    await expect(dut, IIR, 0x00)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    await wr(dut, MCR, 0x01)
    await ClockCycles(dut.PCLK, 2)
    await expect(dut, MSR, 0x0F)
    await expect_rd(dut, MSR, 0x0F)
    await expect(dut, MSR, 0x00)
    await expect(dut, IIR, 0x01)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    await wr(dut, MCR, 0x12)
    await ClockCycles(dut.PCLK, 2)
    await expect_rd(dut, MSR, 0x11)
    await wr(dut, MCR, 0x14)
    await ClockCycles(dut.PCLK, 2)
    await expect_rd(dut, MSR, 0x41)
    await wr(dut, MCR, 0x18)
    await ClockCycles(dut.PCLK, 2)
    await expect_rd(dut, MSR, 0x8C)
    await wr(dut, MCR, 0x11)
    await ClockCycles(dut.PCLK, 2)
    await expect_rd(dut, MSR, 0x2A)
    await expect(dut, MSR, 0x20)
    await wr(dut, MCR, 0x10)
    await ClockCycles(dut.PCLK, 2)
    await expect_rd(dut, MSR, 0x02)
    # a delta set at the same edge as an MSR read survives
    await wr(dut, MCR, 0x12)
    await ClockCycles(dut.PCLK, 3)
    await expect(dut, MSR, 0x11)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = MCR
    dut.PWDATA.value = 0x13
    await FallingEdge(dut.PCLK)
    dut.PWRITE.value = 0
    dut.PADDR.value = MSR
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    await expect(dut, MSR, 0x32)
    await expect(dut, MCR, 0x13)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_lcr_protection(dut):
    await setup(dut)
    await init(dut, 0x03, 1, fcr=0x01)
    await wr(dut, CTL, 0x03)
    await wr(dut, LCR, 0x1B)
    await expect(dut, LCR, 0x1B)
    await expect(dut, USR, 0x10)
    await wr(dut, LCR, 0x03)
    await wr(dut, THR, 0x55)
    await expect(dut, USR, 0x11)
    await wr(dut, LCR, 0x1B)
    await expect(dut, LCR, 0x03)
    await expect(dut, USR, 0x51)
    await expect(dut, IIR, 0xC7)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    await wr(dut, DLF, 5)
    await expect(dut, DLF, 0)
    await expect_rd(dut, USR, 0x51)
    await expect(dut, USR, 0x11)
    await expect(dut, IIR, 0xC1)
    await wr(dut, SCR, 0x21)
    await wr(dut, IER, 0x00)
    await wr(dut, GLF, 2)
    await wr(dut, RTO, 7)
    await wr(dut, ADR, 0x3C)
    await wr(dut, MCR, 0x03)
    await expect(dut, SCR, 0x21)
    await expect(dut, GLF, 2)
    await expect(dut, RTO, 7)
    await expect(dut, ADR, 0x3C)
    await expect(dut, MCR, 0x03)
    await expect(dut, USR, 0x11)
    await wr(dut, GLF, 0)
    await wr(dut, DLF, 5)
    await expect(dut, DLF, 0)
    await expect(dut, USR, 0x51)
    await expect_rd(dut, USR, 0x51)
    await expect(dut, USR, 0x11)
    # LCRP off: accepted while busy, no BDET
    await wr(dut, CTL, 0x01)
    await wr(dut, LCR, 0x83)
    await expect(dut, LCR, 0x83)
    await expect(dut, USR, 0x11)
    await wr(dut, CTL, 0x03)
    await wr(dut, 0x00, 0x77)
    await expect(dut, 0x00, 0x01)
    await expect(dut, TFL, 1)
    await expect(dut, USR, 0x51)
    await expect_rd(dut, USR, 0x51)
    await wr(dut, 0x04, 0x66)
    await expect(dut, 0x04, 0x00)
    await expect(dut, USR, 0x51)
    await expect_rd(dut, USR, 0x51)
    await wr(dut, LCR, 0x03)
    await expect(dut, LCR, 0x83)
    await expect_rd(dut, USR, 0x51)
    await expect(dut, USR, 0x11)
    await wr(dut, CTL, 0x01)
    await wr(dut, 0x00, 0x02)
    await expect(dut, 0x00, 0x02)
    await wr(dut, 0x00, 0x01)
    await wr(dut, DLF, 3)
    await expect(dut, DLF, 3)
    await wr(dut, DLF, 0)
    await wr(dut, LCR, 0x03)
    await expect(dut, LCR, 0x03)
    await expect(dut, USR, 0x11)
    await expect(dut, TFL, 1)
    await wr(dut, FCR, 0x05)
    await expect(dut, USR, 0x10)
    # busy because of the receiver
    await wr(dut, CTL, 0x02)
    await wr(dut, LCR, 0x07)
    await expect(dut, LCR, 0x07)
    await wr(dut, LCR, 0x03)
    await expect(dut, USR, 0x10)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 60)
    await expect(dut, USR, 0x05)
    await wr(dut, LCR, 0x1B)
    await expect(dut, LCR, 0x03)
    await expect_rd(dut, USR, 0x45)
    await ClockCycles(dut.PCLK, 300)
    await expect(dut, USR, 0x09)
    await wr(dut, LCR, 0x1B)
    await expect(dut, LCR, 0x03)
    await expect(dut, USR, 0x49)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 8)
    await expect_rd(dut, USR, 0x50)
    await expect(dut, USR, 0x10)
    await wr(dut, LCR, 0x1B)
    await expect(dut, LCR, 0x1B)
    await expect(dut, USR, 0x10)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_interrupt_priority(dut):
    await setup(dut)
    await init(dut, 0x1B, 1, fcr=0xC1)
    await wr(dut, RTO, 1)
    await wr(dut, CTL, 0x03)
    await wr(dut, THR, 0xAA)
    await wr(dut, LCR, 0x03)  # refused
    await expect(dut, LCR, 0x1B)
    await expect(dut, IIR, 0xC7)
    assert int(dut.IRQ.value) == 1
    await wr(dut, IER, 0x08)
    await expect(dut, IIR, 0xC7)
    await wr(dut, MCR, 0x12)
    await ClockCycles(dut.PCLK, 2)
    await wr(dut, MCR, 0x00)
    await ClockCycles(dut.PCLK, 2)
    await expect(dut, IIR, 0xC0)
    await wr(dut, IER, 0x0A)
    await expect(dut, IIR, 0xC0)
    await wr(dut, FCR, 0xC5)
    await expect(dut, IIR, 0xC2)
    await wr(dut, IER, 0x0B)
    await drive(dut, rx_frame(0x1B, 0x3C, bad_par=True) + [1] * 8)
    await expect(dut, RFL, 1)
    await expect(dut, IIR, 0xC2)
    await ClockCycles(dut.PCLK, 220)
    await expect(dut, IIR, 0xCC)
    await wr(dut, FCR, 0x01)
    await expect(dut, IIR, 0xC4)
    await wr(dut, IER, 0x0F)
    await expect(dut, IIR, 0xC6)
    # each enable bit on its own
    await wr(dut, IER, 0x04)
    await expect(dut, IIR, 0xC6)
    await wr(dut, IER, 0x01)
    await expect(dut, IIR, 0xC4)
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0xC2)
    await wr(dut, IER, 0x08)
    await expect(dut, IIR, 0xC0)
    await wr(dut, IER, 0x00)
    await expect(dut, IIR, 0xC7)
    await wr(dut, IER, 0x0F)
    await expect(dut, IIR, 0xC6)
    assert int(dut.IRQ.value) == 1
    # peel from the top
    await expect_rd(dut, IIR, 0xC6)
    await expect(dut, IIR, 0xC6)
    await expect_rd(dut, LSR, 0xE5)
    await expect(dut, IIR, 0xC4)
    await expect_rd(dut, IIR, 0xC4)
    await wr(dut, FCR, 0xC1)
    await expect(dut, IIR, 0xCC)
    await expect(dut, RFL, 1)
    await expect_rd(dut, IIR, 0xCC)
    await expect(dut, IIR, 0xCC)
    await expect_rd(dut, RBR, 0x3C)
    await expect(dut, IIR, 0xC2)
    await expect_rd(dut, IIR, 0xC2)
    await expect(dut, IIR, 0xC0)
    await expect_rd(dut, MSR, 0x01)
    await expect(dut, IIR, 0xC7)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    await expect_rd(dut, USR, 0x50)
    await expect(dut, IIR, 0xC1)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    await expect(dut, USR, 0x10)
    await expect(dut, LSR, 0x60)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_address_detection(dut):
    await setup(dut)
    lcr = 0x1B
    await init(dut, lcr, 1, fcr=0x01)
    await wr(dut, RTO, 0)
    await wr(dut, ADR, 0x5A)
    await wr(dut, CTL, 0x08)
    await expect(dut, CTL, 0x08)

    async def send(l, d, par=None):
        await drive(dut, rx_frame(l, d, par=par) + [1] * 8)

    await send(lcr, 0x11, 0)
    await expect(dut, RFL, 0)
    await expect(dut, USR, 0x10)
    await send(lcr, 0x5B, 1)
    await expect(dut, RFL, 0)
    await expect(dut, USR, 0x10)
    await send(lcr, 0x5A, 1)
    await expect(dut, RFL, 1)
    await expect(dut, USR, 0x110)
    await expect(dut, LSR, 0x61)
    await send(lcr, 0x13, 0)
    await expect(dut, RFL, 2)
    await expect(dut, LSR, 0x61)
    await wr(dut, ADR, 0x77)
    await wr(dut, ADR, 0x5A)
    await wr(dut, CTL, 0x00)
    await wr(dut, CTL, 0x08)
    await expect(dut, USR, 0x110)
    await send(lcr, 0x99, 1)
    await expect(dut, RFL, 2)
    await expect(dut, USR, 0x10)
    await send(lcr, 0x21, 0)
    await expect(dut, RFL, 2)
    await send(lcr, 0x5A, 0)  # not an address character
    await expect(dut, RFL, 2)
    await expect(dut, USR, 0x10)
    await expect_rd(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x5A)
    await expect_rd(dut, LSR, 0x61)
    await expect_rd(dut, RBR, 0x13)
    await expect(dut, LSR, 0x60)
    # AAD off: everything accepted, MATCH holds, PE reported
    await send(lcr, 0x5A, 1)
    await expect(dut, USR, 0x110)
    await wr(dut, CTL, 0x00)
    await expect(dut, USR, 0x110)
    await send(lcr, 0x13, 0)
    await send(lcr, 0x99, 1)
    await expect(dut, RFL, 3)
    await expect(dut, USR, 0x110)
    await expect_rd(dut, LSR, 0xE1)
    await expect_rd(dut, RBR, 0x5A)
    await expect_rd(dut, LSR, 0xE5)
    await expect_rd(dut, RBR, 0x13)
    await expect_rd(dut, LSR, 0xE5)
    await expect_rd(dut, RBR, 0x99)
    await expect(dut, LSR, 0x60)
    # frames without parity follow MATCH
    await wr(dut, CTL, 0x08)
    await wr(dut, LCR, 0x03)
    await send(0x03, 0x42)
    await expect(dut, RFL, 1)
    await expect(dut, USR, 0x110)
    await wr(dut, LCR, lcr)
    await send(lcr, 0x00, 1)
    await expect(dut, USR, 0x10)
    await expect(dut, RFL, 1)
    await wr(dut, LCR, 0x03)
    await send(0x03, 0x43)
    await expect(dut, RFL, 1)
    await expect_rd(dut, RBR, 0x42)
    await expect(dut, RFL, 0)
    # all 8 bits of ADR are compared
    l5 = 0x18
    await wr(dut, LCR, l5)
    await wr(dut, ADR, 0x25)
    await send(l5, 0x05, 1)
    await expect(dut, USR, 0x10)
    await expect(dut, RFL, 0)
    await wr(dut, ADR, 0x05)
    await send(l5, 0x05, 1)
    await expect(dut, USR, 0x110)
    await expect(dut, RFL, 1)
    await expect_rd(dut, RBR, 0x05)
    # discarded characters cause no overrun (16450 mode)
    await wr(dut, FCR, 0x00)
    await send(l5, 0x05, 1)
    await expect(dut, RFL, 1)
    await expect(dut, USR, 0x110)
    await send(l5, 0x06, 1)
    await expect(dut, USR, 0x10)
    await expect(dut, LSR, 0x61)
    await expect(dut, RBR, 0x05)
    await send(l5, 0x07, 0)
    await expect(dut, LSR, 0x61)
    await expect(dut, RBR, 0x05)
    await expect_rd(dut, RBR, 0x05)
    await expect(dut, LSR, 0x60)
    # accepted characters under AAD do overrun and store PE = 0
    await send(l5, 0x05, 1)
    await send(l5, 0x0C, 0)
    await send(l5, 0x0D, 0)
    await expect(dut, LSR, 0x63)
    await expect(dut, RBR, 0x0D)
    await expect(dut, USR, 0x110)
