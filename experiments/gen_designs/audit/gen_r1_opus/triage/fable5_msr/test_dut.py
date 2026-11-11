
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
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

RBR = THR = DLL = 0x00
IER = DLM = 0x04
IIR = FCR = 0x08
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
    (0x3C, 0x00), (0x40, 0x00), (0x44, 0x00), (0x80, 0x00), (0x100, 0x00),
    (0x114, 0x00), (0x42C, 0x00), (0x808, 0x00), (0x830, 0x00), (0xFFC, 0x00),
    (0x1014, 0x60), (0x17, 0x60), (0xABCD002E, 0x04),
]


# ----------------------------------------------------------------- helpers
async def init(dut):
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
    await FallingEdge(dut.PCLK)


async def wr(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def rd(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def peek(dut, addr):
    """Look at a register without a bus transfer (PRDATA is combinational)."""
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    return value


async def fcyc(dut, n):
    for _ in range(n):
        await FallingEdge(dut.PCLK)


async def irq(dut):
    await FallingEdge(dut.PCLK)
    return int(dut.IRQ.value)


async def setup(dut, div=1, lcr=0x03, fcr=None, rto=None):
    await wr(dut, LCR, 0x80)
    await wr(dut, DLL, div & 0xFF)
    await wr(dut, DLM, (div >> 8) & 0xFF)
    await wr(dut, LCR, lcr)
    if fcr is not None:
        await wr(dut, FCR, fcr)
    if rto is not None:
        await wr(dut, RTO, rto)


def nbits(lcr):
    return 5 + (lcr & 3)


def mask(lcr):
    return (1 << nbits(lcr)) - 1


def par_of(data, lcr):
    d = data & mask(lcr)
    x = 0
    while d:
        x ^= d & 1
        d >>= 1
    if lcr & 0x20:
        return 0 if (lcr & 0x10) else 1
    return x if (lcr & 0x10) else (x ^ 1)


def frame_bits(data, lcr, par=None, stop=1):
    bits = [0] + [(data >> i) & 1 for i in range(nbits(lcr))]
    if lcr & 0x08:
        bits.append(par_of(data, lcr) if par is None else par)
    bits.append(stop)
    return bits


def stop_ticks(lcr):
    if not (lcr & 0x04):
        return 16
    return 24 if (lcr & 3) == 0 else 32


def char_ticks(lcr):
    return 16 * (1 + nbits(lcr) + (1 if lcr & 8 else 0)) + stop_ticks(lcr)


def tx_wave(data, lcr, d=1):
    bits = frame_bits(data, lcr)[:-1]
    w = []
    for b in bits:
        w += [b] * (16 * d)
    return w + [1] * (stop_ticks(lcr) * d)


def rx_wave(bits, bc, flips=()):
    w = []
    for b in bits:
        w += [b] * bc
    for (bi, a, z) in flips:
        for i in range(bi * bc + a, bi * bc + z):
            w[i] ^= 1
    return w


async def drive(dut, wave):
    for v in wave:
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = v
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1


async def rx_send(dut, data, lcr, par=None, stop=1, bc=16, flips=()):
    await drive(dut, rx_wave(frame_bits(data, lcr, par, stop), bc, flips))


async def capture(dut, n, maxwait=12, addr=None):
    """Wait for txd low, then sample txd (and PRDATA) for n consecutive cycles."""
    if addr is not None:
        dut.PADDR.value = addr
    found = False
    for _ in range(maxwait):
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) == 0:
            found = True
            break
    assert found, "no start bit seen on txd_o"
    tx = [0]
    pr = [int(dut.PRDATA.value)]
    for _ in range(n - 1):
        await FallingEdge(dut.PCLK)
        tx.append(int(dut.txd_o.value))
        pr.append(int(dut.PRDATA.value))
    return tx, pr


def cmp_wave(got, exp, what):
    assert len(got) == len(exp), "%s: length" % what
    for i in range(len(exp)):
        assert got[i] == exp[i], "%s: txd mismatch at cycle %d (got %d exp %d)" % (what, i, got[i], exp[i])


async def expect(dut, addr, val, what=""):
    v = await peek(dut, addr)
    assert v == val, "%s: reg 0x%x = 0x%x, expected 0x%x" % (what, addr, v, val)


# ------------------------------------------------------------------- tests
@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_reset_values(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    for a, v in RESET_VALS:
        await expect(dut, a, v, "in reset")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await fcyc(dut, 2)
    for a, v in RESET_VALS:
        await expect(dut, a, v, "after reset")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await wr(dut, LCR, 0x80)
    await expect(dut, 0x00, 0x00, "DLL reset")
    await expect(dut, 0x04, 0x00, "DLM reset")
    await expect(dut, LCR, 0x80)
    assert int(dut.PREADY.value) == 1
    await fcyc(dut, 40)
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_reg_rw(dut):
    await init(dut)
    for v in (0x1B, 0x7F, 0x00, 0x55, 0x2A, 0x00):
        await wr(dut, LCR, v)
        await expect(dut, LCR, v, "LCR")
        assert await rd(dut, LCR) == v
    await wr(dut, MCR, 0xEF)
    await expect(dut, MCR, 0x0F, "MCR")
    await wr(dut, MCR, 0xFF)
    await expect(dut, MCR, 0x1F, "MCR")
    await wr(dut, MCR, 0x00)
    await expect(dut, MCR, 0x00, "MCR")
    for v in (0xA5, 0x5A, 0xFF, 0x00):
        await wr(dut, SCR, v)
        await expect(dut, SCR, v, "SCR")
    await wr(dut, SCR, 0xFFFFFF12)
    await expect(dut, SCR, 0x12, "SCR upper bits")
    await wr(dut, GLF, 0xFF)
    await expect(dut, GLF, 0x0F, "GLF")
    await wr(dut, GLF, 0xA0)
    await expect(dut, GLF, 0x00, "GLF")
    await wr(dut, RTO, 0xFA)
    await expect(dut, RTO, 0x0A, "RTO")
    await wr(dut, RTO, 0x05)
    await expect(dut, RTO, 0x05, "RTO")
    await wr(dut, DLF, 0xF7)
    await expect(dut, DLF, 0x07, "DLF")
    await wr(dut, DLF, 0x00)
    await expect(dut, DLF, 0x00, "DLF")
    await wr(dut, ADR, 0xC3)
    await expect(dut, ADR, 0xC3, "ADR")
    assert await rd(dut, ADR) == 0xC3
    # CTL (no baud ticks: D = 0, so SBRK stays pending)
    await wr(dut, CTL, 0xFB)
    await expect(dut, CTL, 0x0B, "CTL")
    await wr(dut, CTL, 0x00)
    await expect(dut, CTL, 0x00, "CTL")
    await wr(dut, CTL, 0x04)
    await expect(dut, CTL, 0x04, "CTL sbrk")
    await wr(dut, CTL, 0x00)
    await expect(dut, CTL, 0x04, "CTL sbrk not clearable")
    await wr(dut, CTL, 0x09)
    await expect(dut, CTL, 0x0D, "CTL")
    # IER
    await wr(dut, IER, 0xFF)
    await expect(dut, IER, 0x8F, "IER")
    await wr(dut, IER, 0x70)
    await expect(dut, IER, 0x00, "IER")
    await wr(dut, IER, 0x05)
    await expect(dut, IER, 0x05, "IER")
    # divisor latches (HTX = 1 so nothing is sent)
    await wr(dut, LCR, 0x80)
    await expect(dut, 0x04, 0x00, "DLM not IER")
    await wr(dut, DLL, 0x34)
    await wr(dut, DLM, 0x12)
    await expect(dut, 0x00, 0x34, "DLL")
    await expect(dut, 0x04, 0x12, "DLM")
    assert await rd(dut, 0x00) == 0x34
    assert await rd(dut, 0x04) == 0x12
    await expect(dut, TFL, 0, "DLL write must not push")
    await wr(dut, LCR, 0x00)
    await expect(dut, 0x00, 0x00, "RBR")
    await expect(dut, 0x04, 0x05, "IER")
    await wr(dut, IER, 0x01)
    await wr(dut, LCR, 0x80)
    await expect(dut, 0x00, 0x34, "DLL")
    await expect(dut, 0x04, 0x12, "DLM")
    await wr(dut, DLL, 0x00)
    await wr(dut, DLM, 0x00)
    await expect(dut, 0x00, 0x00, "DLL")
    await expect(dut, 0x04, 0x00, "DLM")
    await wr(dut, LCR, 0x00)
    await expect(dut, 0x04, 0x01, "IER")
    await wr(dut, IER, 0x00)
    # writes to read-only / unmapped
    for a in (LSR, MSR, TFL, RFL, USR, 0x40, 0x44, 0xFFC):
        await wr(dut, a, 0xFF)
    await expect(dut, LSR, 0x60)
    await expect(dut, MSR, 0x00)
    await expect(dut, TFL, 0x00)
    await expect(dut, RFL, 0x00)
    await expect(dut, USR, 0x10)
    await expect(dut, 0x40, 0x00)
    await expect(dut, 0xFFC, 0x00)
    await expect(dut, IIR, 0x01)
    # address decoding
    await wr(dut, SCR | 0xABCDE003, 0x3C)
    await expect(dut, SCR, 0x3C, "alias write")
    await expect(dut, 0x7FFFF01F, 0x3C, "alias read")
    await expect(dut, 0x1E, 0x3C, "alias read")
    for a in (0x11C, 0x41C, 0x81C, 0x5C, 0x9C, 0x21C, 0xF1C):
        await wr(dut, a, 0x99)
        await expect(dut, SCR, 0x3C, "unmapped write")
        await expect(dut, a, 0x00, "unmapped read")
    await expect(dut, ADR, 0xC3)
    await expect(dut, RTO, 0x05)
    # protocol: PSEL = 0 with PENABLE = 1 does nothing
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 1, 1
    dut.PADDR.value, dut.PWDATA.value = SCR, 0x77
    await fcyc(dut, 2)
    dut.PENABLE.value, dut.PWRITE.value = 0, 0
    await expect(dut, SCR, 0x3C, "PSEL=0 write")
    # setup phase only does nothing
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = SCR, 0x66
    await fcyc(dut, 2)
    dut.PSEL.value, dut.PWRITE.value = 0, 0
    await expect(dut, SCR, 0x3C, "setup-only write")
    # a read transfer does not write
    await FallingEdge(dut.PCLK)
    dut.PWDATA.value = 0x55
    assert await rd(dut, SCR) == 0x3C
    await expect(dut, SCR, 0x3C)
    assert int(dut.PREADY.value) == 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_formats(dut):
    await init(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    rng = random.Random(11)
    for wls in range(4):
        for par in (0x00, 0x08, 0x18, 0x28, 0x38):
            for stb in (0, 4):
                lcr = wls | par | stb
                d0 = rng.getrandbits(8)
                d1 = rng.getrandbits(8)
                await wr(dut, CTL, 0x01)
                await wr(dut, LCR, lcr)
                await wr(dut, THR, d0)
                await wr(dut, THR, d1)
                await wr(dut, CTL, 0x00)
                exp = tx_wave(d0, lcr) + tx_wave(d1, lcr) + [1] * 24
                tx, _ = await capture(dut, len(exp))
                cmp_wave(tx, exp, "lcr 0x%02x" % lcr)
                await expect(dut, LSR, 0x60, "idle after frames")
                await expect(dut, USR, 0x10, "idle after frames")


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_divisor(dut):
    await init(dut)
    await setup(dut, 3, 0x1B, fcr=0x01)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0xC5)
    await wr(dut, THR, 0x3A)
    await wr(dut, CTL, 0x00)
    exp = tx_wave(0xC5, 0x1B, 3) + tx_wave(0x3A, 0x1B, 3) + [1] * 40
    tx, _ = await capture(dut, len(exp), maxwait=16)
    cmp_wave(tx, exp, "D=3")
    # fractional divisor: every bit lasts 16*D + DLF cycles
    for (d, f) in ((2, 5), (1, 15), (5, 1), (1, 8), (3, 0)):
        await wr(dut, LCR, 0x83)
        await wr(dut, DLL, d)
        await wr(dut, DLM, 0)
        await wr(dut, DLF, f)
        await wr(dut, LCR, 0x03)
        await expect(dut, DLF, f)
        await fcyc(dut, 4)
        await wr(dut, THR, 0x55)
        bt = 16 * d + f
        exp = []
        for b in (0, 1, 0, 1, 0, 1, 0, 1, 0):
            exp += [b] * bt
        exp += [1] * 10
        tx, _ = await capture(dut, len(exp), maxwait=4 * d + 10)
        cmp_wave(tx, exp, "D=%d DLF=%d" % (d, f))
        await fcyc(dut, 16 * (d + 1) + 30)
    # DLM is the high byte
    await wr(dut, LCR, 0x83)
    await wr(dut, DLL, 0)
    await wr(dut, DLM, 1)
    await wr(dut, DLF, 0)
    await wr(dut, LCR, 0x03)
    await wr(dut, THR, 0xFF)
    exp = [0] * 4096 + [1] * 50
    tx, _ = await capture(dut, len(exp), maxwait=700)
    cmp_wave(tx, exp, "D=256")


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_status(dut):
    await init(dut)
    await setup(dut, 1, 0x03)
    await expect(dut, LSR, 0x60)
    await wr(dut, THR, 0x55)
    us = []
    for _ in range(200):
        us.append(await peek(dut, USR))
    assert us == [0x13] * 160 + [0x10] * 40, "USR TXBUSY window wrong"
    await wr(dut, THR, 0xAA)
    await expect(dut, LSR, 0x20, "THRE=1 TEMT=0 during frame")
    await expect(dut, TFL, 0x00)
    await expect(dut, USR, 0x13)
    await fcyc(dut, 200)
    await expect(dut, LSR, 0x60)
    await expect(dut, USR, 0x10)
    # HTX
    await wr(dut, FCR, 0x01)
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x81)
    await wr(dut, THR, 0x3C)
    await expect(dut, TFL, 2)
    await expect(dut, LSR, 0x00)
    await expect(dut, USR, 0x11)
    for _ in range(40):
        await FallingEdge(dut.PCLK)
        assert int(dut.txd_o.value) == 1, "frame started while HTX"
    await expect(dut, TFL, 2)
    await wr(dut, CTL, 0x00)
    exp = tx_wave(0x81, 0x03) + [1] * 60
    t = cocotb.start_soon(capture(dut, len(exp)))
    await fcyc(dut, 50)
    await wr(dut, CTL, 0x01)
    tx, _ = await t
    cmp_wave(tx, exp, "HTX mid frame")
    await expect(dut, TFL, 1)
    await expect(dut, USR, 0x11)
    await expect(dut, LSR, 0x00)
    await expect(dut, CTL, 0x01)
    await wr(dut, CTL, 0x00)
    exp = tx_wave(0x3C, 0x03) + [1] * 30
    tx, _ = await capture(dut, len(exp))
    cmp_wave(tx, exp, "after HTX release")
    await expect(dut, USR, 0x10)
    await expect(dut, LSR, 0x60)
    # LCR captured at frame start
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0xB7)
    await wr(dut, THR, 0x6D)
    await wr(dut, CTL, 0x00)
    exp = tx_wave(0xB7, 0x03) + tx_wave(0x6D, 0x1C) + [1] * 30
    t = cocotb.start_soon(capture(dut, len(exp)))
    await fcyc(dut, 40)
    await wr(dut, LCR, 0x1C)
    tx, _ = await t
    cmp_wave(tx, exp, "LCR capture")


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_fifo(dut):
    await init(dut)
    # no baud ticks: nothing leaves the FIFO
    await wr(dut, THR, 0x11)
    await expect(dut, TFL, 1)
    await expect(dut, LSR, 0x00)
    await expect(dut, USR, 0x11)
    await wr(dut, THR, 0xA6)
    await expect(dut, TFL, 1)
    await wr(dut, FCR, 0x06)
    await expect(dut, TFL, 1, "FCR with bit0=0 must not clear")
    await expect(dut, IIR, 0x01)
    await wr(dut, CTL, 0x01)
    await setup(dut, 1, 0x03)
    await expect(dut, TFL, 1)
    await wr(dut, CTL, 0x00)
    exp = tx_wave(0xA6, 0x03) + [1] * 30
    tx, _ = await capture(dut, len(exp))
    cmp_wave(tx, exp, "replaced THR")
    # 16-entry FIFO
    await wr(dut, FCR, 0x01)
    await expect(dut, IIR, 0xC1)
    await wr(dut, CTL, 0x01)
    vals = [(0x30 + i * 5) & 0xFF for i in range(17)]
    for i, v in enumerate(vals):
        await wr(dut, THR, v)
        await expect(dut, TFL, min(i + 1, 16), "TFL")
    await wr(dut, FCR, 0x03)
    await expect(dut, TFL, 16, "RXCLR must not clear TX")
    await expect(dut, LSR, 0x00)
    await wr(dut, CTL, 0x00)
    exp = []
    for v in vals[:16]:
        exp += tx_wave(v, 0x03)
    exp += [1] * 40
    tx, _ = await capture(dut, len(exp))
    cmp_wave(tx, exp, "fifo order")
    await expect(dut, TFL, 0)
    await expect(dut, LSR, 0x60)
    # clears
    await wr(dut, CTL, 0x01)
    for v in (1, 2, 3):
        await wr(dut, THR, v)
    await expect(dut, TFL, 3)
    await wr(dut, FCR, 0x05)
    await expect(dut, TFL, 0, "TXCLR")
    for v in (1, 2, 3):
        await wr(dut, THR, v)
    await wr(dut, FCR, 0x00)
    await expect(dut, TFL, 0, "FIFOE 1->0 clears")
    await expect(dut, IIR, 0x01)
    await wr(dut, THR, 9)
    await expect(dut, TFL, 1)
    await wr(dut, FCR, 0x01)
    await expect(dut, TFL, 0, "FIFOE 0->1 clears")
    await expect(dut, LSR, 0x60)
    await wr(dut, CTL, 0x00)
    for _ in range(40):
        await FallingEdge(dut.PCLK)
        assert int(dut.txd_o.value) == 1
    # THR write with DLAB=1 goes to DLL, not the FIFO
    await wr(dut, LCR, 0x83)
    await wr(dut, 0x00, 0x01)
    await expect(dut, TFL, 0)
    await wr(dut, LCR, 0x03)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_ptime(dut):
    await init(dut)
    await wr(dut, IER, 0x82)
    await expect(dut, IIR, 0x02, "not PTIME while FIFOE=0")
    await expect(dut, LSR, 0x60)
    await wr(dut, FCR, 0x01)
    levels = [0, 2, 4, 8]
    for k in range(17):
        for t in range(4):
            await wr(dut, FCR, 0x01 | (t << 4))
            exp = 0xC2 if k <= levels[t] else 0xC1
            await expect(dut, IIR, exp, "ptime k=%d tet=%d" % (k, t))
            assert await irq(dut) == (1 if exp == 0xC2 else 0)
        lsr = (0x20 if k == 16 else 0) | (0x40 if k == 0 else 0)
        await expect(dut, LSR, lsr, "ptime LSR k=%d" % k)
        await expect(dut, TFL, k)
        if k == 5:
            await wr(dut, IER, 0x02)
            await expect(dut, IIR, 0xC1, "non-ptime, flag cleared by THR write")
            await expect(dut, LSR, 0x00)
            await wr(dut, IER, 0x82)
            await expect(dut, IER, 0x82)
        if k < 16:
            await wr(dut, THR, k)
    await wr(dut, THR, 0xEE)
    await expect(dut, TFL, 16)
    await expect(dut, LSR, 0x20)
    await wr(dut, IER, 0x02)
    await expect(dut, LSR, 0x00, "normal THRE when PTIME off")
    await wr(dut, IER, 0x80)
    await expect(dut, LSR, 0x20)
    await expect(dut, IIR, 0xC1)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_break(dut):
    await init(dut)
    # break control and loop forcing on the pin (no baud)
    await wr(dut, LCR, 0x40)
    await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 0
    await wr(dut, MCR, 0x10)
    await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 1
    await wr(dut, MCR, 0x00)
    await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 0
    await wr(dut, LCR, 0x00)
    await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 1
    for lcr, data in ((0x03, 0xC3), (0x0C, 0x15), (0x1F, 0x5A)):
        await setup(dut, 1, lcr)
        await wr(dut, CTL, 0x05)
        await expect(dut, CTL, 0x05)
        await wr(dut, CTL, 0x01)
        await expect(dut, CTL, 0x05, "SBRK holds")
        await wr(dut, THR, data)
        await fcyc(dut, 30)
        assert int(dut.txd_o.value) == 1
        await expect(dut, CTL, 0x05, "SBRK pending while HTX")
        await expect(dut, USR, 0x11)
        await wr(dut, CTL, 0x00)
        low = 16 * (nbits(lcr) + 1 + (1 if lcr & 8 else 0)) + stop_ticks(lcr)
        exp = [0] * low + [1] * 32 + tx_wave(data, lcr) + [1] * 30
        tx, pr = await capture(dut, len(exp), addr=TFL)
        cmp_wave(tx, exp, "break frame lcr 0x%02x" % lcr)
        assert pr[:low + 32] == [1] * (low + 32), "TX FIFO popped during break"
        assert pr[low + 32] == 0, "data frame must start at end of break frame"
        await expect(dut, CTL, 0x00, "SBRK cleared")
        await expect(dut, LSR, 0x60)
    # break frame alone: busy window
    await setup(dut, 1, 0x03)
    await wr(dut, CTL, 0x04)
    us = []
    for _ in range(230):
        us.append(await peek(dut, USR))
    assert us == [0x13] * 192 + [0x10] * 38, "break frame busy window"
    await expect(dut, CTL, 0x00)
    # break control hides a frame but the transmitter keeps running
    await wr(dut, LCR, 0x43)
    await wr(dut, THR, 0xFF)
    await expect(dut, TFL, 0)
    await expect(dut, LSR, 0x20)
    for _ in range(250):
        await FallingEdge(dut.PCLK)
        assert int(dut.txd_o.value) == 0
    await expect(dut, LSR, 0x60)
    await wr(dut, LCR, 0x03)
    await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_rx_formats(dut):
    await init(dut)
    await setup(dut, 1, 0x03)
    rng = random.Random(22)
    for wls in range(4):
        for par in (0x00, 0x08, 0x18, 0x28, 0x38):
            lcr = wls | par | (4 if rng.getrandbits(1) else 0)
            await wr(dut, LCR, lcr)
            d = rng.getrandbits(8) & mask(lcr)
            await rx_send(dut, d, lcr)
            await fcyc(dut, 2)
            await expect(dut, RFL, 1)
            assert await rd(dut, LSR) == 0x61, "lcr 0x%02x" % lcr
            await expect(dut, RBR, d)
            assert await rd(dut, RBR) == d, "lcr 0x%02x" % lcr
            await expect(dut, LSR, 0x60)
            await expect(dut, RFL, 0)
            await expect(dut, RBR, 0)
            if par:
                d = rng.getrandbits(8) & mask(lcr)
                await rx_send(dut, d, lcr, par=1 - par_of(d, lcr))
                await fcyc(dut, 2)
                assert await rd(dut, LSR) == 0x65, "PE lcr 0x%02x" % lcr
                assert await rd(dut, RBR) == d
                await expect(dut, LSR, 0x60)
    await expect(dut, USR, 0x10)
    # back-to-back frames, one stop bit even with STB = 1
    await wr(dut, LCR, 0x07)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    w = []
    for d in (0x12, 0xE7, 0x80, 0x01):
        w += rx_wave(frame_bits(d, 0x07), 16)
    await drive(dut, w)
    await fcyc(dut, 4)
    await expect(dut, RFL, 4)
    await expect(dut, LSR, 0x61)
    for d in (0x12, 0xE7, 0x80, 0x01):
        assert await rd(dut, RBR) == d
    await expect(dut, LSR, 0x60)
    await expect(dut, USR, 0x10)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_rx_errors(dut):
    await init(dut)
    await setup(dut, 1, 0x03, fcr=0x01, rto=0)
    # RBR read on empty
    assert await rd(dut, RBR) == 0
    await expect(dut, RFL, 0)
    # false start: 8 cycles low is rejected
    await drive(dut, [0] * 8)
    await fcyc(dut, 40)
    await expect(dut, RFL, 0)
    await expect(dut, USR, 0x10)
    await expect(dut, LSR, 0x60)
    await drive(dut, [0] * 3)
    await fcyc(dut, 40)
    await expect(dut, RFL, 0)
    # 9 cycles low: noisy but valid start, data all ones
    await drive(dut, [0] * 9)
    await fcyc(dut, 200)
    await expect(dut, RFL, 1)
    await expect(dut, LSR, 0x61)
    assert await rd(dut, USR) == 0x90
    await expect(dut, USR, 0x10)
    assert await rd(dut, RBR) == 0xFF
    # busy while receiving
    t = cocotb.start_soon(rx_send(dut, 0x00, 0x03))
    await fcyc(dut, 60)
    await expect(dut, USR, 0x05)
    await t
    await fcyc(dut, 2)
    await expect(dut, USR, 0x10)
    assert await rd(dut, RBR) == 0x00
    await expect(dut, LSR, 0x60)
    # framing error + resynchronisation, 8N1
    await rx_send(dut, 0x5A, 0x03, stop=0)
    await fcyc(dut, 16 * 10 + 8)
    await expect(dut, RFL, 2)
    await expect(dut, LSR, 0xE9)
    assert await rd(dut, LSR) == 0xE9
    await expect(dut, LSR, 0xE1)
    assert await rd(dut, RBR) == 0x5A
    await expect(dut, LSR, 0x61)
    assert await rd(dut, RBR) == 0xFF
    await expect(dut, LSR, 0x60)
    await expect(dut, USR, 0x10)
    # even parity: the resync character has a parity error
    await wr(dut, LCR, 0x1B)
    await rx_send(dut, 0x5A, 0x1B, stop=0)
    await fcyc(dut, 16 * 11 + 8)
    await expect(dut, RFL, 2)
    assert await rd(dut, LSR) == 0xE9
    assert await rd(dut, RBR) == 0x5A
    assert await rd(dut, LSR) == 0xE5
    assert await rd(dut, RBR) == 0xFF
    await expect(dut, LSR, 0x60)
    # odd parity, zero data with parity 1 and bad stop: FE but not break
    await wr(dut, LCR, 0x0B)
    await rx_send(dut, 0x00, 0x0B, par=1, stop=0)
    await fcyc(dut, 16 * 11 + 8)
    await expect(dut, RFL, 2)
    await expect(dut, USR, 0x10)
    assert await rd(dut, LSR) == 0xE9
    assert await rd(dut, RBR) == 0x00
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xFF
    await expect(dut, LSR, 0x60)
    # break, 8N1
    await wr(dut, LCR, 0x03)
    t = cocotb.start_soon(drive(dut, [0] * 480))
    await fcyc(dut, 300)
    await expect(dut, USR, 0x09)
    await expect(dut, RFL, 1)
    await t
    await fcyc(dut, 6)
    await expect(dut, USR, 0x10)
    await rx_send(dut, 0x42, 0x03)
    await fcyc(dut, 2)
    await expect(dut, RFL, 2)
    assert await rd(dut, LSR) == 0xF9
    assert await rd(dut, RBR) == 0x00
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x42
    # break with odd parity: no parity error
    await wr(dut, LCR, 0x0B)
    await drive(dut, [0] * 400)
    await fcyc(dut, 6)
    await expect(dut, RFL, 1)
    assert await rd(dut, LSR) == 0xF9
    assert await rd(dut, RBR) == 0x00
    await expect(dut, RFL, 0)
    await expect(dut, USR, 0x10)
    # flags are latched when the entry becomes the head
    await wr(dut, LCR, 0x1B)
    await rx_send(dut, 0x21, 0x1B)
    await rx_send(dut, 0x43, 0x1B, par=1 - par_of(0x43, 0x1B))
    await fcyc(dut, 2)
    await expect(dut, RFL, 2)
    await expect(dut, LSR, 0xE1)
    await expect(dut, LSR, 0xE1)
    assert await rd(dut, LSR) == 0xE1
    assert await rd(dut, RBR) == 0x21
    await expect(dut, LSR, 0xE5)
    await expect(dut, LSR, 0xE5, "peek must not clear")
    assert await rd(dut, LSR) == 0xE5
    await expect(dut, LSR, 0xE1)
    # protocol: no pop without a full read transfer
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = RBR
    await fcyc(dut, 2)
    dut.PSEL.value, dut.PENABLE.value = 0, 1
    await fcyc(dut, 2)
    dut.PENABLE.value = 0
    await expect(dut, RFL, 1)
    await expect(dut, RBR, 0x43)
    # offset 0 read with DLAB = 1 does not pop
    await wr(dut, LCR, 0x9B)
    assert await rd(dut, 0x00) == 0x01
    await wr(dut, LCR, 0x1B)
    await expect(dut, RFL, 1)
    assert await rd(dut, RBR) == 0x43
    await expect(dut, LSR, 0x60)
    # sticky bits survive an RX FIFO clear
    await rx_send(dut, 0x10, 0x1B, par=0)
    await fcyc(dut, 2)
    await expect(dut, LSR, 0xE5)
    await wr(dut, FCR, 0x03)
    await expect(dut, RFL, 0)
    await expect(dut, LSR, 0x64)
    await expect(dut, RBR, 0x00)
    assert await rd(dut, LSR) == 0x64
    await expect(dut, LSR, 0x60)
    # non-FIFO mode: break, RXFE reads 0
    await wr(dut, FCR, 0x00)
    await wr(dut, LCR, 0x03)
    await drive(dut, [0] * 300)
    await fcyc(dut, 6)
    await expect(dut, LSR, 0x79)
    assert await rd(dut, LSR) == 0x79
    await expect(dut, LSR, 0x61)
    assert await rd(dut, RBR) == 0x00
    await expect(dut, LSR, 0x60)
    await expect(dut, USR, 0x10)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_rx_noise(dut):
    await init(dut)
    await setup(dut, 4, 0x03, fcr=0x01, rto=0)
    rng = random.Random(33)
    cases = [
        ([(4, 32, 36)], 0x00, 1),
        ([(4, 28, 32)], 0x00, 1),
        ([(4, 36, 40)], 0x00, 1),
        ([(4, 28, 36)], 0x08, 1),
        ([(4, 32, 40)], 0x08, 1),
        ([(4, 28, 32), (4, 36, 40)], 0x08, 1),
        ([(4, 28, 40)], 0x08, 0),
        ([(4, 40, 48)], 0x00, 0),
        ([(4, 16, 28)], 0x00, 0),
        ([(0, 32, 36)], 0x00, 1),
        ([(9, 32, 36)], 0x00, 1),
        ([(1, 36, 40)], 0x00, 1),
        ([(8, 28, 32)], 0x00, 1),
        ([(8, 28, 36)], 0x80, 1),
    ]
    for flips, x, ne in cases:
        d = rng.getrandbits(8)
        await rx_send(dut, d, 0x03, bc=64, flips=flips)
        await fcyc(dut, 4)
        await expect(dut, RFL, 1)
        u = await rd(dut, USR)
        assert u == (0x10 | (ne << 7)), "noise case %s: USR 0x%x" % (flips, u)
        await expect(dut, USR, 0x10)
        assert await rd(dut, LSR) == 0x61, "noise case %s" % (flips,)
        assert await rd(dut, RBR) == d ^ x, "noise case %s" % (flips,)
    # parity bit noise
    await wr(dut, LCR, 0x1B)
    await rx_send(dut, 0x35, 0x1B, bc=64, flips=[(9, 32, 36)])
    await fcyc(dut, 4)
    assert await rd(dut, USR) == 0x90
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0x35
    await rx_send(dut, 0x35, 0x1B, bc=64, flips=[(9, 28, 36)])
    await fcyc(dut, 4)
    assert await rd(dut, USR) == 0x90
    assert await rd(dut, LSR) == 0xE5
    assert await rd(dut, RBR) == 0x35
    # NE is latched when the entry becomes the head
    await rx_send(dut, 0x71, 0x1B, bc=64)
    await rx_send(dut, 0x8E, 0x1B, bc=64, flips=[(3, 32, 36)])
    await fcyc(dut, 4)
    await expect(dut, RFL, 2)
    await expect(dut, USR, 0x10)
    assert await rd(dut, RBR) == 0x71
    await expect(dut, USR, 0x90)
    await expect(dut, USR, 0x90)
    assert await rd(dut, USR) == 0x90
    await expect(dut, USR, 0x10)
    assert await rd(dut, RBR) == 0x8E
    await expect(dut, LSR, 0x60)


def filt_model(n, pattern, total):
    f = 1
    c = 0
    out = []
    for i in range(total):
        s = pattern[i - 2] if 2 <= i < len(pattern) + 2 else 1
        out.append(s if n == 0 else f)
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
    return out


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_glitch_filter(dut):
    await init(dut)
    rng = random.Random(44)
    for n in (0, 1, 2, 5, 8, 15):
        await wr(dut, GLF, n)
        await expect(dut, GLF, n)
        pats = []
        for ln in (n - 1, n, n + 1, n + 4):
            if ln > 0:
                pats.append([0] * ln)
        if n >= 2:
            pats.append([0] * (n - 1) + [1] + [0] * (n - 1))
            pats.append([0] * (n + 20) + [1] * (n - 1) + [0] * 20)
            pats.append([0] * (n + 20) + [1] * n + [0] * 20)
        for _ in range(3):
            p = []
            while len(p) < 70:
                p += [rng.getrandbits(1)] * rng.randint(1, n + 3)
            pats.append(p)
        for p in pats:
            total = len(p) + n + 10
            exp = filt_model(n, p, total)
            await FallingEdge(dut.PCLK)
            dut.PADDR.value = USR
            got = []
            for i in range(total):
                await FallingEdge(dut.PCLK)
                got.append((int(dut.PRDATA.value) >> 4) & 1)
                dut.rxd_i.value = p[i] if i < len(p) else 1
            assert got == exp, "glitch filter n=%d pattern %s" % (n, p)
            await fcyc(dut, n + 6)
    await expect(dut, RFL, 0)
    # functional: short glitches at the sample points are removed
    await wr(dut, GLF, 0)
    await setup(dut, 4, 0x03, fcr=0x01, rto=0)
    await wr(dut, GLF, 6)
    await fcyc(dut, 10)
    await rx_send(dut, 0x6B, 0x03, bc=64, flips=[(4, 30, 35), (6, 30, 35), (0, 30, 35)])
    await fcyc(dut, 20)
    await expect(dut, RFL, 1)
    await expect(dut, USR, 0x10)
    await expect(dut, LSR, 0x61)
    assert await rd(dut, RBR) == 0x6B
    # a short low pulse when idle is not a start bit
    await drive(dut, [0] * 5)
    await fcyc(dut, 100)
    await expect(dut, USR, 0x10)
    await expect(dut, RFL, 0)
    # full-width bits pass a long filter
    await setup(dut, 1, 0x03)
    await wr(dut, GLF, 15)
    await fcyc(dut, 20)
    for d in (0xA5, 0x55):
        await rx_send(dut, d, 0x03)
        await fcyc(dut, 30)
        await expect(dut, LSR, 0x61)
        await expect(dut, USR, 0x10)
        assert await rd(dut, RBR) == d


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_rx_trigger_overrun(dut):
    await init(dut)
    await setup(dut, 1, 0x03, fcr=0x01, rto=0)
    await wr(dut, IER, 0x01)
    levels = [1, 4, 8, 14]
    for t in range(4):
        await wr(dut, FCR, 0x01 | (t << 6))
        await expect(dut, IIR, 0xC1)
    for k in range(1, 15):
        await rx_send(dut, (k * 17) & 0xFF, 0x03)
        await fcyc(dut, 2)
        await expect(dut, RFL, k)
        for t in range(4):
            await wr(dut, FCR, 0x01 | (t << 6))
            exp = 0xC4 if k >= levels[t] else 0xC1
            await expect(dut, IIR, exp, "trigger k=%d t=%d" % (k, t))
            assert await irq(dut) == (1 if exp == 0xC4 else 0)
    await wr(dut, IER, 0x00)
    await expect(dut, IIR, 0xC1)
    assert await irq(dut) == 0
    for k in (15, 16):
        await rx_send(dut, (k * 17) & 0xFF, 0x03)
    await fcyc(dut, 2)
    await expect(dut, RFL, 16)
    await expect(dut, LSR, 0x61)
    await rx_send(dut, 0xEE, 0x03)
    await fcyc(dut, 2)
    await expect(dut, RFL, 16)
    await expect(dut, LSR, 0x63)
    await expect(dut, IIR, 0xC1)
    await wr(dut, IER, 0x04)
    await expect(dut, IIR, 0xC6)
    assert await irq(dut) == 1
    assert await rd(dut, LSR) == 0x63
    await expect(dut, LSR, 0x61)
    await expect(dut, IIR, 0xC1)
    assert await irq(dut) == 0
    for k in range(1, 17):
        await expect(dut, RFL, 17 - k)
        assert await rd(dut, RBR) == (k * 17) & 0xFF, "fifo order k=%d" % k
    await expect(dut, LSR, 0x60)
    await expect(dut, RFL, 0)
    assert await rd(dut, RBR) == 0
    await expect(dut, RFL, 0)
    # RX clear only
    await rx_send(dut, 0x77, 0x03)
    await rx_send(dut, 0x78, 0x03)
    await fcyc(dut, 2)
    await expect(dut, RFL, 2)
    await wr(dut, FCR, 0x05)
    await expect(dut, RFL, 2, "TXCLR must not clear RX")
    await wr(dut, FCR, 0x03)
    await expect(dut, RFL, 0)
    await expect(dut, LSR, 0x60)
    # non-FIFO mode
    await wr(dut, FCR, 0xC1)
    await wr(dut, FCR, 0x00)
    await wr(dut, IER, 0x01)
    await wr(dut, LCR, 0x1B)
    await expect(dut, IIR, 0x01)
    await rx_send(dut, 0x31, 0x1B)
    await fcyc(dut, 2)
    await expect(dut, IIR, 0x04)
    assert await irq(dut) == 1
    await expect(dut, LSR, 0x61)
    await expect(dut, RFL, 1)
    await rx_send(dut, 0x42, 0x1B, par=1 - par_of(0x42, 0x1B))
    await fcyc(dut, 2)
    await expect(dut, RFL, 1)
    await expect(dut, LSR, 0x67)
    await expect(dut, IIR, 0x04)
    await wr(dut, IER, 0x05)
    await expect(dut, IIR, 0x06)
    await wr(dut, FCR, 0x06)
    await expect(dut, RFL, 1, "FCR with bit0=0 must not clear")
    assert await rd(dut, LSR) == 0x67
    await expect(dut, LSR, 0x61)
    await expect(dut, IIR, 0x04)
    assert await rd(dut, RBR) == 0x42
    await expect(dut, LSR, 0x60)
    await expect(dut, IIR, 0x01)
    assert await irq(dut) == 0
    # FIFOE toggle empties the RX FIFO
    await rx_send(dut, 0x31, 0x1B)
    await fcyc(dut, 2)
    await expect(dut, RFL, 1)
    await wr(dut, FCR, 0x01)
    await expect(dut, RFL, 0)
    await expect(dut, IIR, 0xC1)


def tout(v):
    return (v >> 5) & 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_timeout(dut):
    await init(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    cases = [(0x03, 4), (0x03, 1), (0x0C, 2), (0x07, 3), (0x1A, 15), (0x04, 5), (0x3F, 2)]
    for lcr, rto in cases:
        await wr(dut, LCR, lcr)
        await wr(dut, RTO, rto)
        lim = rto * char_ticks(lcr)
        await rx_send(dut, 0x15, lcr)
        await fcyc(dut, lim - 10)
        assert tout(await peek(dut, USR)) == 0, "timeout too early lcr 0x%x rto %d" % (lcr, rto)
        await fcyc(dut, 16)
        assert tout(await peek(dut, USR)) == 1, "timeout too late lcr 0x%x rto %d" % (lcr, rto)
        await expect(dut, USR, 0x30)
        await expect(dut, LSR, 0x61)
        assert await rd(dut, RBR) == 0x15 & mask(lcr)
        await expect(dut, USR, 0x10)
    # limit follows the current LCR
    await wr(dut, LCR, 0x03)
    await wr(dut, RTO, 4)
    await rx_send(dut, 0x99, 0x03)
    await wr(dut, LCR, 0x00)
    await fcyc(dut, 448 - 10 - 3)
    assert tout(await peek(dut, USR)) == 0
    await fcyc(dut, 16)
    assert tout(await peek(dut, USR)) == 1
    await wr(dut, LCR, 0x03)
    await expect(dut, USR, 0x30)
    assert await rd(dut, RBR) == 0x99
    await expect(dut, USR, 0x10)
    # RBR read restarts the timer while entries remain
    await rx_send(dut, 0x01, 0x03)
    await rx_send(dut, 0x02, 0x03)
    await fcyc(dut, 600)
    assert tout(await peek(dut, USR)) == 0
    assert await rd(dut, RBR) == 0x01
    await fcyc(dut, 640 - 10)
    assert tout(await peek(dut, USR)) == 0
    await fcyc(dut, 16)
    assert tout(await peek(dut, USR)) == 1
    assert await rd(dut, RBR) == 0x02
    await expect(dut, USR, 0x10)
    await fcyc(dut, 700)
    await expect(dut, USR, 0x10, "no timeout with empty FIFO")
    # character timeout interrupt
    await wr(dut, RTO, 1)
    await wr(dut, FCR, 0x41)
    await wr(dut, IER, 0x01)
    await rx_send(dut, 0xA1, 0x03)
    await fcyc(dut, 2)
    await expect(dut, IIR, 0xC1)
    await fcyc(dut, 200)
    await expect(dut, IIR, 0xCC)
    assert await irq(dut) == 1
    await expect(dut, USR, 0x30)
    await wr(dut, IER, 0x00)
    await expect(dut, IIR, 0xC1)
    await expect(dut, USR, 0x30)
    await wr(dut, IER, 0x01)
    await rx_send(dut, 0xA2, 0x03)
    await fcyc(dut, 2)
    await expect(dut, USR, 0x30, "TOUT stays on push")
    await expect(dut, IIR, 0xCC)
    await wr(dut, RTO, 0)
    await expect(dut, USR, 0x30, "TOUT stays when RTO=0")
    await wr(dut, LCR, 0x1F)
    await wr(dut, LCR, 0x03)
    await expect(dut, USR, 0x30)
    assert await rd(dut, RBR) == 0xA1
    await expect(dut, USR, 0x10)
    await expect(dut, IIR, 0xC1)
    assert await irq(dut) == 0
    await fcyc(dut, 500)
    await expect(dut, USR, 0x10, "RTO=0 never times out")
    await wr(dut, RTO, 1)
    await fcyc(dut, 200)
    await expect(dut, USR, 0x30)
    await wr(dut, FCR, 0x43)
    await expect(dut, USR, 0x10, "RX clear clears TOUT")
    await expect(dut, RFL, 0)
    # no timeout in non-FIFO mode
    await wr(dut, FCR, 0x00)
    await rx_send(dut, 0xA3, 0x03)
    await fcyc(dut, 500)
    await expect(dut, USR, 0x10)
    await expect(dut, IIR, 0x04)
    assert await rd(dut, RBR) == 0xA3
    await expect(dut, IIR, 0x01)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_interrupt_priority(dut):
    await init(dut)
    await setup(dut, 1, 0x1B, fcr=0x41, rto=1)
    await expect(dut, IIR, 0xC1)
    # modem status deltas
    await wr(dut, MCR, 0x1F)
    await wr(dut, MCR, 0x00)
    await expect(dut, MSR, 0x0F)
    await expect(dut, IIR, 0xC1, "MSI masked")
    # busy detect
    await wr(dut, CTL, 0x03)
    await wr(dut, THR, 0x00)
    await wr(dut, LCR, 0x03)
    await expect(dut, LCR, 0x1B, "refused LCR write")
    await wr(dut, FCR, 0x45)
    await expect(dut, TFL, 0)
    await wr(dut, CTL, 0x00)
    await expect(dut, IIR, 0xC7)
    assert await irq(dut) == 1
    # parity error character and timeout
    await rx_send(dut, 0x3C, 0x1B, par=1)
    await fcyc(dut, 200)
    await expect(dut, USR, 0x70)
    await wr(dut, RTO, 0)
    await expect(dut, IIR, 0xC7)
    await wr(dut, IER, 0x0F)
    await expect(dut, IIR, 0xC6)
    assert await irq(dut) == 1
    await wr(dut, IER, 0x0B)
    await expect(dut, IIR, 0xCC)
    await wr(dut, IER, 0x0F)
    await expect(dut, IIR, 0xC6)
    assert await rd(dut, IIR) == 0xC6
    assert await rd(dut, LSR) == 0xE5
    await expect(dut, IIR, 0xCC)
    for d in (0x11, 0x22, 0x33):
        await rx_send(dut, d, 0x1B)
    await fcyc(dut, 2)
    await expect(dut, RFL, 4)
    await expect(dut, IIR, 0xC4)
    await wr(dut, IER, 0x0E)
    await expect(dut, IIR, 0xC2)
    await wr(dut, IER, 0x0F)
    await expect(dut, IIR, 0xC4)
    assert await rd(dut, IIR) == 0xC4
    assert await rd(dut, RBR) == 0x3C
    await expect(dut, IIR, 0xC2, "THRE flag must survive IIR read of other id")
    assert await irq(dut) == 1
    await wr(dut, IER, 0x0D)
    await expect(dut, IIR, 0xC0)
    await wr(dut, IER, 0x0F)
    await expect(dut, IIR, 0xC2)
    assert await rd(dut, IIR) == 0xC2
    await expect(dut, IIR, 0xC0)
    assert await irq(dut) == 1
    await wr(dut, IER, 0x05)
    await expect(dut, IIR, 0xC7)
    await wr(dut, IER, 0x0D)
    await expect(dut, IIR, 0xC0)
    assert await rd(dut, MSR) == 0x0F
    await expect(dut, MSR, 0x00)
    await expect(dut, IIR, 0xC7)
    assert await irq(dut) == 1
    assert await rd(dut, USR) == 0x50
    await expect(dut, USR, 0x10)
    await expect(dut, IIR, 0xC1)
    assert await irq(dut) == 0
    await expect(dut, RFL, 3)
    await expect(dut, LSR, 0x61)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_thre_flag(dut):
    await init(dut)
    await expect(dut, IIR, 0x01)
    await wr(dut, IER, 0x02)
    assert int(dut.IRQ.value) == 0, "IRQ must be registered"
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    await expect(dut, IIR, 0x02)
    assert await rd(dut, IIR) == 0x02
    await expect(dut, IIR, 0x01)
    assert await irq(dut) == 0
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0x02)
    await wr(dut, IER, 0x00)
    await expect(dut, IIR, 0x01)
    assert await irq(dut) == 0
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0x02)
    await wr(dut, THR, 0x12)
    await expect(dut, IIR, 0x01)
    await wr(dut, IER, 0x02)
    await expect(dut, IIR, 0x01, "IER write with TX FIFO not empty")
    await wr(dut, FCR, 0x04)
    await expect(dut, IIR, 0x01)
    await wr(dut, FCR, 0x01)
    await expect(dut, IIR, 0xC2, "FIFO emptied sets THRE")
    assert await rd(dut, IIR) == 0xC2
    await expect(dut, IIR, 0xC1)
    await wr(dut, THR, 0x34)
    await wr(dut, FCR, 0x03)
    await expect(dut, IIR, 0xC1)
    await wr(dut, FCR, 0x05)
    await expect(dut, IIR, 0xC2)
    await wr(dut, FCR, 0x05)
    await expect(dut, IIR, 0xC2)
    assert await rd(dut, IIR) == 0xC2
    await wr(dut, FCR, 0x05)
    await expect(dut, IIR, 0xC1, "clearing an empty FIFO does not set THRE")
    await wr(dut, LSR, 0x00)
    assert await rd(dut, LSR) == 0x60
    await expect(dut, IIR, 0xC1)
    # transmitter takes the last entry
    await setup(dut, 1, 0x03)
    await wr(dut, IER, 0x02)
    assert await rd(dut, IIR) == 0xC2
    await expect(dut, IIR, 0xC1)
    await wr(dut, THR, 0x55)
    await fcyc(dut, 4)
    await expect(dut, IIR, 0xC2)
    assert await irq(dut) == 1
    assert await rd(dut, IIR) == 0xC2
    await expect(dut, IIR, 0xC1)
    await fcyc(dut, 250)
    await expect(dut, IIR, 0xC1)
    await expect(dut, LSR, 0x60)
    # two entries: flag only when the last one is taken
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x01)
    await wr(dut, THR, 0x02)
    await wr(dut, CTL, 0x00)
    await fcyc(dut, 30)
    await expect(dut, TFL, 1)
    await expect(dut, IIR, 0xC1)
    await fcyc(dut, 200)
    await expect(dut, TFL, 0)
    await expect(dut, IIR, 0xC2)
    await wr(dut, THR, 0x03)
    await expect(dut, TFL, 1)
    await expect(dut, IIR, 0xC1, "THR write clears the flag")
    await fcyc(dut, 400)
    await expect(dut, IIR, 0xC2)
    await expect(dut, LSR, 0x60)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_msr(dut):
    await init(dut)
    await wr(dut, MCR, 0x0F)
    await expect(dut, MCR, 0x0F)
    await expect(dut, MSR, 0x00)
    await wr(dut, MCR, 0x10)
    await expect(dut, MSR, 0x00)
    await wr(dut, MCR, 0x12)
    await expect(dut, MSR, 0x11)
    assert await rd(dut, MSR) == 0x11
    await expect(dut, MSR, 0x10)
    await wr(dut, IER, 0x08)
    await expect(dut, IIR, 0x01)
    assert await irq(dut) == 0
    await wr(dut, MCR, 0x11)
    await expect(dut, MSR, 0x23)
    await expect(dut, MSR, 0x23)
    await expect(dut, IIR, 0x00)
    assert await irq(dut) == 1
    _c.start_soon(_dbg_trace(dut, ['PADDR', 'PSEL', 'PENABLE', 'PWRITE', 'PWDATA', 'ier', 'tx_count', 'thre_ip', 'iid', 'msr'], 40))
    await wr(dut, IER, 0x07)
    await expect(dut, IIR, 0x01)
    await wr(dut, IER, 0x08)
    await expect(dut, IIR, 0x00)
    assert await rd(dut, MSR) == 0x23
    await expect(dut, MSR, 0x20)
    await expect(dut, IIR, 0x01)
    assert await irq(dut) == 0
    await wr(dut, MCR, 0x14)
    await expect(dut, MSR, 0x42)
    assert await rd(dut, MSR) == 0x42
    await wr(dut, MCR, 0x18)
    await expect(dut, MSR, 0x8C)
    await wr(dut, MCR, 0x08)
    await expect(dut, MSR, 0x0C)
    await expect(dut, MCR, 0x08)
    assert await rd(dut, MSR) == 0x0C
    await expect(dut, MSR, 0x00)
    await wr(dut, MCR, 0x1F)
    await expect(dut, MSR, 0xFB)
    await expect(dut, MCR, 0x1F)
    assert await rd(dut, MSR) == 0xFB
    await expect(dut, MSR, 0xF0)
    await wr(dut, MCR, 0x1B)
    await expect(dut, MSR, 0xB4)
    await wr(dut, MSR, 0x00)
    await expect(dut, MSR, 0xB4)
    assert await rd(dut, MSR) == 0xB4
    await wr(dut, MCR, 0x0F)
    await expect(dut, MSR, 0x0B)
    assert int(dut.txd_o.value) == 1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_loopback(dut):
    await init(dut)
    await setup(dut, 1, 0x03, fcr=0x01, rto=0)
    await wr(dut, MCR, 0x10)
    rng = random.Random(55)
    for lcr in (0x03, 0x1F, 0x08, 0x2A, 0x3D):
        await wr(dut, LCR, lcr)
        vals = [rng.getrandbits(8) for _ in range(5)]
        if lcr == 0x08:
            vals[0] = 0xFF
        for v in vals:
            await wr(dut, THR, v)
        for _ in range(5 * (char_ticks(lcr) + 2) + 60):
            await FallingEdge(dut.PCLK)
            assert int(dut.txd_o.value) == 1, "txd must stay high in loopback"
        await expect(dut, RFL, 5)
        await expect(dut, TFL, 0)
        await expect(dut, LSR, 0x61)
        await expect(dut, USR, 0x10)
        for v in vals:
            assert await rd(dut, RBR) == v & mask(lcr), "loopback lcr 0x%x" % lcr
        await expect(dut, LSR, 0x60)
    # rxd_i is ignored in loopback
    await wr(dut, LCR, 0x03)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await fcyc(dut, 300)
    await expect(dut, RFL, 0)
    await expect(dut, USR, 0x10)
    dut.rxd_i.value = 1
    await fcyc(dut, 20)
    # break control is looped back
    await wr(dut, LCR, 0x43)
    await fcyc(dut, 300)
    assert int(dut.txd_o.value) == 1
    await expect(dut, USR, 0x09)
    await expect(dut, RFL, 1)
    await wr(dut, LCR, 0x03)
    await fcyc(dut, 4)
    await expect(dut, USR, 0x10)
    assert await rd(dut, LSR) == 0xF9
    assert await rd(dut, RBR) == 0x00
    await expect(dut, LSR, 0x60)
    # leaving loopback: pin works again
    await wr(dut, MCR, 0x00)
    await rx_send(dut, 0x9C, 0x03)
    await fcyc(dut, 2)
    assert await rd(dut, RBR) == 0x9C
    await wr(dut, THR, 0x4E)
    exp = tx_wave(0x4E, 0x03) + [1] * 30
    tx, _ = await capture(dut, len(exp))
    cmp_wave(tx, exp, "after loopback")
    await expect(dut, RFL, 0)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_lcr_protect(dut):
    await init(dut)
    await wr(dut, CTL, 0x02)
    await wr(dut, LCR, 0x1B)
    await expect(dut, LCR, 0x1B)
    await wr(dut, DLF, 0x03)
    await expect(dut, DLF, 0x03)
    await expect(dut, USR, 0x10)
    await wr(dut, LCR, 0x03)
    await wr(dut, THR, 0x55)
    await expect(dut, TFL, 1)
    await expect(dut, USR, 0x11)
    await wr(dut, LCR, 0x80)
    await expect(dut, LCR, 0x03, "LCR write must be refused")
    await expect(dut, USR, 0x51)
    await expect(dut, IIR, 0x07)
    assert await irq(dut) == 1
    await expect(dut, USR, 0x51)
    assert await rd(dut, USR) == 0x51
    await expect(dut, USR, 0x11)
    await expect(dut, IIR, 0x01)
    assert await irq(dut) == 0
    await wr(dut, DLF, 0x09)
    await expect(dut, DLF, 0x03, "DLF write must be refused")
    await expect(dut, USR, 0x51)
    assert await rd(dut, USR) == 0x51
    await expect(dut, USR, 0x11)
    # never refused
    await wr(dut, SCR, 0x77)
    await wr(dut, ADR, 0x66)
    await wr(dut, MCR, 0x03)
    await wr(dut, GLF, 0x02)
    await wr(dut, RTO, 0x07)
    await wr(dut, IER, 0x05)
    await expect(dut, SCR, 0x77)
    await expect(dut, ADR, 0x66)
    await expect(dut, MCR, 0x03)
    await expect(dut, GLF, 0x02)
    await expect(dut, RTO, 0x07)
    await expect(dut, IER, 0x05)
    await expect(dut, USR, 0x11)
    await wr(dut, IER, 0x00)
    # LCRP off: writes accepted while busy
    await wr(dut, CTL, 0x00)
    await wr(dut, LCR, 0x83)
    await expect(dut, LCR, 0x83)
    await expect(dut, USR, 0x11)
    await wr(dut, CTL, 0x02)
    await wr(dut, 0x00, 0x12)
    await expect(dut, 0x00, 0x00, "DLL write must be refused")
    await expect(dut, TFL, 1)
    await expect(dut, USR, 0x51)
    assert await rd(dut, USR) == 0x51
    await expect(dut, USR, 0x11)
    await wr(dut, 0x04, 0x34)
    await expect(dut, 0x04, 0x00, "DLM write must be refused")
    await expect(dut, USR, 0x51)
    await wr(dut, SCR, 0x01)
    await expect(dut, USR, 0x51, "BDET sticky")
    assert await rd(dut, USR) == 0x51
    await expect(dut, USR, 0x11)
    # not busy any more
    await wr(dut, FCR, 0x01)
    await expect(dut, TFL, 0)
    await expect(dut, USR, 0x10)
    await wr(dut, 0x04, 0x7F)
    await expect(dut, 0x04, 0x7F)
    await wr(dut, DLF, 0x0A)
    await expect(dut, DLF, 0x0A)
    await wr(dut, LCR, 0x1A)
    await expect(dut, LCR, 0x1A)
    await expect(dut, USR, 0x10)
    await expect(dut, IIR, 0xC1)


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_address_detect(dut):
    await init(dut)
    await setup(dut, 1, 0x0B, fcr=0x01, rto=0)
    await wr(dut, ADR, 0xA5)
    await wr(dut, CTL, 0x08)
    await expect(dut, CTL, 0x08)

    async def send(d, lcr, par, rfl, usr):
        await rx_send(dut, d, lcr, par=par)
        await fcyc(dut, 3)
        await expect(dut, RFL, rfl, "AAD char 0x%x" % d)
        await expect(dut, USR, usr, "AAD char 0x%x" % d)

    await send(0x11, 0x0B, 0, 0, 0x010)
    await send(0x5A, 0x0B, 1, 0, 0x010)
    await send(0xA5, 0x0B, 1, 1, 0x110)
    await send(0x22, 0x0B, 0, 2, 0x110)
    await wr(dut, CTL, 0x08)
    await wr(dut, ADR, 0xA5)
    await expect(dut, USR, 0x110)
    await send(0x33, 0x0B, 0, 3, 0x110)
    await send(0x77, 0x0B, 1, 3, 0x010)
    await send(0x44, 0x0B, 0, 3, 0x010)
    await expect(dut, LSR, 0x61)
    assert await rd(dut, LSR) == 0x61
    assert await rd(dut, RBR) == 0xA5
    await expect(dut, LSR, 0x61)
    assert await rd(dut, RBR) == 0x22
    await expect(dut, LSR, 0x61)
    assert await rd(dut, RBR) == 0x33
    await expect(dut, LSR, 0x60)
    # AAD off: everything accepted, parity checked, MATCH holds
    await wr(dut, CTL, 0x00)
    await send(0x44, 0x0B, 0, 1, 0x010)
    assert await rd(dut, LSR) == 0xE5
    assert await rd(dut, RBR) == 0x44
    await expect(dut, LSR, 0x60)
    # AAD on, no parity, MATCH = 0: discarded
    await wr(dut, CTL, 0x08)
    await wr(dut, LCR, 0x03)
    await send(0x99, 0x03, None, 0, 0x010)
    # match, then no-parity frames are accepted
    await wr(dut, LCR, 0x0B)
    await send(0xA5, 0x0B, 1, 1, 0x110)
    await wr(dut, ADR, 0x00)
    await expect(dut, USR, 0x110)
    await wr(dut, LCR, 0x03)
    await send(0x99, 0x03, None, 2, 0x110)
    # all 8 bits of ADR are compared
    await wr(dut, LCR, 0x09)
    await wr(dut, ADR, 0xA5)
    await send(0x25, 0x09, 1, 2, 0x010)
    await send(0x1F, 0x09, 0, 2, 0x010)
    await wr(dut, ADR, 0x25)
    await send(0x25, 0x09, 1, 3, 0x110)
    await wr(dut, CTL, 0x00)
    await expect(dut, USR, 0x110, "CTL write must not change MATCH")
    await expect(dut, LSR, 0x61)
    assert await rd(dut, RBR) == 0xA5
    assert await rd(dut, RBR) == 0x99
    assert await rd(dut, RBR) == 0x25
    await expect(dut, LSR, 0x60)
    await expect(dut, USR, 0x110)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_async_reset(dut):
    await init(dut)
    await setup(dut, 1, 0x03)
    await wr(dut, SCR, 0xA5)
    await wr(dut, IER, 0x02)
    await wr(dut, ADR, 0x3C)
    await wr(dut, RTO, 0x09)
    await wr(dut, GLF, 0x03)
    await wr(dut, DLF, 0x00)
    await wr(dut, MCR, 0x0F)
    await wr(dut, THR, 0x00)
    await fcyc(dut, 30)
    assert int(dut.txd_o.value) == 0
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = SCR
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0, "reset must be asynchronous"
    assert int(dut.txd_o.value) == 1, "reset must be asynchronous"
    assert int(dut.IRQ.value) == 0, "reset must be asynchronous"
    await RisingEdge(dut.PCLK)
    await wr(dut, SCR, 0x5A)
    await wr(dut, THR, 0x5A)
    await wr(dut, IER, 0x0F)
    for a, v in RESET_VALS:
        await expect(dut, a, v, "held in reset")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await fcyc(dut, 3)
    for a, v in RESET_VALS:
        await expect(dut, a, v, "after second reset")
    await wr(dut, LCR, 0x80)
    await expect(dut, 0x00, 0x00)
    await expect(dut, 0x04, 0x00)
    await wr(dut, LCR, 0x00)
    for _ in range(40):
        await FallingEdge(dut.PCLK)
        assert int(dut.txd_o.value) == 1
        assert int(dut.IRQ.value) == 0
    # works again after reset
    await setup(dut, 1, 0x03)
    await wr(dut, THR, 0xA5)
    exp = tx_wave(0xA5, 0x03) + [1] * 30
    tx, _ = await capture(dut, len(exp))
    cmp_wave(tx, exp, "after reset")
    await rx_send(dut, 0x5A, 0x03)
    await fcyc(dut, 2)
    await expect(dut, LSR, 0x61)
    assert await rd(dut, RBR) == 0x5A
    await expect(dut, LSR, 0x60)
