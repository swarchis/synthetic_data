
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
from cocotb.triggers import ClockCycles, Edge, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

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
    (0x3C, 0x00), (0x40, 0x00), (0x80, 0x00), (0xFFC, 0x00), (0x102C, 0x04),
]


async def start(dut):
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


async def apb_write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def apb_read(dut, addr):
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
    """Passive read (no side effects) one cycle later."""
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def peek_now(dut, addr):
    """Passive read in the current cycle (call right after a falling edge)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def wait_reg(dut, addr, pred, limit=5000):
    dut.PADDR.value = addr
    for i in range(limit):
        await FallingEdge(dut.PCLK)
        if pred(int(dut.PRDATA.value)):
            return i
    assert False, "timeout waiting on register " + hex(addr)


async def wait_rfl(dut, n, limit=5000):
    return await wait_reg(dut, RFL, lambda v: v == n, limit)


async def wait_temt(dut, limit=20000):
    return await wait_reg(dut, LSR, lambda v: (v >> 6) & 1 == 1, limit)


async def set_div(dut, dl, lcr=0x03, dlf=None):
    await apb_write(dut, LCR, 0x80 | lcr)
    await apb_write(dut, DLL, dl & 0xFF)
    await apb_write(dut, DLM, (dl >> 8) & 0xFF)
    if dlf is not None:
        await apb_write(dut, DLF, dlf)
    await apb_write(dut, LCR, lcr)


async def bus_cycles(dut, psel, pen, pwrite, addr, data, n):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = psel, pen, pwrite
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await ClockCycles(dut.PCLK, n)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


def lcr_params(lcr):
    w = 5 + (lcr & 3)
    p = (lcr >> 3) & 1
    if (lcr >> 2) & 1:
        s = 24 if w == 5 else 32
    else:
        s = 16
    return w, p, s


def par_bit(lcr, data):
    w = 5 + (lcr & 3)
    x = bin(data & ((1 << w) - 1)).count("1") & 1
    eps = (lcr >> 4) & 1
    if (lcr >> 5) & 1:
        return 0 if eps else 1
    return x if eps else 1 - x


def tx_wave(lcr, data):
    w, p, s = lcr_params(lcr)
    out = [0] * 16
    for k in range(w):
        out += [(data >> k) & 1] * 16
    if p:
        out += [par_bit(lcr, data)] * 16
    out += [1] * s
    return out


def brk_wave(lcr):
    w, p, s = lcr_params(lcr)
    return [0] * (16 * (w + 1 + p) + s) + [1] * 32


def rx_levels(lcr, data, par=None, stop=1, flips=(), tail=20):
    w, p, s = lcr_params(lcr)
    bits = [0] + [(data >> k) & 1 for k in range(w)]
    if p:
        bits.append(par_bit(lcr, data) if par is None else par)
    bits.append(stop)
    lv = []
    for b in bits:
        lv += [b] * 16
    lv += [1] * tail
    for f in flips:
        lv[f] ^= 1
    return lv


async def drive_rx(dut, levels):
    for v in levels:
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = v
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1


async def record(dut, n, out):
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        out.append(int(dut.txd_o.value))


def check_trace(trace, exp, what):
    assert 0 in trace, what + ": no start bit seen"
    i = trace.index(0)
    assert len(trace) >= i + len(exp), what + ": trace too short"
    for j, e in enumerate(exp):
        assert trace[i + j] == e, (
            what + ": txd mismatch at sample " + str(j) + " got " + str(trace[i + j]) + " exp " + str(e))
    assert all(v == 1 for v in trace[i + len(exp):]), what + ": txd not idle after frames"
    return i


# ---------------------------------------------------------------- reset / registers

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
    await ClockCycles(dut.PCLK, 3)
    for a, v in RESET_VALS:
        got = await peek(dut, a)
        assert got == v, "in reset reg " + hex(a) + " = " + hex(got)
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    for a, v in RESET_VALS:
        got = await peek(dut, a)
        assert got == v, "after reset reg " + hex(a) + " = " + hex(got)
    for a, v in RESET_VALS:
        got = await apb_read(dut, a)
        assert got == v, "apb read reg " + hex(a) + " = " + hex(got)
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_async_reset(dut):
    await start(dut)
    await apb_write(dut, SCR, 0x5A)
    await apb_write(dut, LCR, 0x40)
    await apb_write(dut, IER, 0x02)
    await apb_write(dut, ADR, 0x77)
    await apb_write(dut, CTL, 0x09)
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = SCR
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x5A
    assert int(dut.txd_o.value) == 0
    assert int(dut.IRQ.value) == 1
    await Timer(1, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    for a, v in RESET_VALS:
        got = await peek(dut, a)
        assert got == v, "async reset reg " + hex(a) + " = " + hex(got)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, IIR) == 0x01


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_register_rw(dut):
    await start(dut)
    for v in (0xA5, 0x5A, 0xFF, 0x00):
        await apb_write(dut, SCR, v)
        assert await peek(dut, SCR) == v
    await apb_write(dut, LCR, 0x7F)
    assert await peek(dut, LCR) == 0x7F
    await apb_write(dut, LCR, 0x80)
    assert await peek(dut, LCR) == 0x80
    await apb_write(dut, DLL, 0x12)
    await apb_write(dut, DLM, 0x34)
    assert await peek(dut, DLL) == 0x12
    assert await peek(dut, DLM) == 0x34
    assert await apb_read(dut, DLL) == 0x12
    assert await peek(dut, TFL) == 0
    await apb_write(dut, DLL, 0x00)
    await apb_write(dut, DLM, 0x00)
    await apb_write(dut, LCR, 0x00)
    assert await peek(dut, 0x04) == 0x00
    assert await peek(dut, 0x00) == 0x00
    await apb_write(dut, IER, 0x7F)
    assert await peek(dut, IER) == 0x0F
    await apb_write(dut, IER, 0xF0)
    assert await peek(dut, IER) == 0x80
    await apb_write(dut, IER, 0x00)
    await apb_write(dut, MCR, 0xFF)
    assert await peek(dut, MCR) == 0x1F
    await apb_write(dut, MCR, 0xE3)
    assert await peek(dut, MCR) == 0x03
    await apb_write(dut, MCR, 0x00)
    await apb_write(dut, GLF, 0xFF)
    assert await peek(dut, GLF) == 0x0F
    await apb_write(dut, GLF, 0x00)
    await apb_write(dut, RTO, 0xF3)
    assert await peek(dut, RTO) == 0x03
    await apb_write(dut, DLF, 0xFA)
    assert await peek(dut, DLF) == 0x0A
    await apb_write(dut, ADR, 0xC3)
    assert await peek(dut, ADR) == 0xC3
    # read-only registers ignore writes
    await apb_write(dut, LSR, 0xFF)
    assert await peek(dut, LSR) == 0x60
    await apb_write(dut, USR, 0xFF)
    assert await peek(dut, USR) == 0x10
    await apb_write(dut, TFL, 0xFF)
    await apb_write(dut, RFL, 0xFF)
    await apb_write(dut, MSR, 0xFF)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, RFL) == 0
    assert await peek(dut, MSR) == 0
    # address decoding
    await apb_write(dut, 0xFFFFF01C, 0x3C)
    assert await peek(dut, SCR) == 0x3C
    assert await peek(dut, 0x1F) == 0x3C
    assert await peek(dut, 0x701D) == 0x3C
    await apb_write(dut, 0x41C, 0x99)
    assert await peek(dut, SCR) == 0x3C
    assert await peek(dut, 0x41C) == 0
    await apb_write(dut, 0x5C, 0x99)
    assert await peek(dut, 0x5C) == 0
    assert await peek(dut, SCR) == 0x3C
    await apb_write(dut, 0x1E, 0x44)
    assert await peek(dut, SCR) == 0x44
    # no write without access phase / without PSEL / when reading
    await bus_cycles(dut, 1, 0, 1, SCR, 0x11, 3)
    assert await peek(dut, SCR) == 0x44
    await bus_cycles(dut, 0, 1, 1, SCR, 0x22, 3)
    assert await peek(dut, SCR) == 0x44
    await bus_cycles(dut, 1, 1, 0, SCR, 0x33, 2)
    assert await peek(dut, SCR) == 0x44
    # CTL
    await apb_write(dut, CTL, 0xFB)
    assert await peek(dut, CTL) == 0x0B
    await apb_write(dut, CTL, 0x00)
    assert await peek(dut, CTL) == 0x00
    await apb_write(dut, CTL, 0x0F)
    assert await peek(dut, CTL) == 0x0F
    await apb_write(dut, CTL, 0x00)
    assert await peek(dut, CTL) == 0x04
    await apb_write(dut, CTL, 0x0A)
    assert await peek(dut, CTL) == 0x0E
    assert int(dut.PREADY.value) == 1


# ---------------------------------------------------------------- transmitter

@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_tx_waveforms(dut):
    await start(dut)
    rng = random.Random(1234)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, FCR, 0x01)
    cfgs = [0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x0B, 0x1B,
            0x2B, 0x3B, 0x0C, 0x1A, 0x19, 0x2E, 0x3D, 0x0F, 0x1F, 0x39, 0x2C]
    for lcr in cfgs:
        await apb_write(dut, LCR, lcr)
        data = [rng.randrange(256) for _ in range(3)]
        exp = []
        for d in data:
            exp += tx_wave(lcr, d)
        trace = []
        task = cocotb.start_soon(record(dut, len(exp) + 60, trace))
        for d in data:
            await apb_write(dut, THR, d)
        await task
        check_trace(trace, exp, "lcr " + hex(lcr))
        assert await peek(dut, LSR) == 0x60
        assert await peek(dut, USR) == 0x10


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_lcr_capture(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, FCR, 0x01)
    exp = tx_wave(0x03, 0xA5) + tx_wave(0x1A, 0x3C)
    trace = []
    task = cocotb.start_soon(record(dut, len(exp) + 80, trace))
    await apb_write(dut, THR, 0xA5)
    await apb_write(dut, THR, 0x3C)
    await ClockCycles(dut.PCLK, 20)
    await apb_write(dut, LCR, 0x1A)
    await task
    check_trace(trace, exp, "lcr change")


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_sbrk(dut):
    await start(dut)
    await apb_write(dut, FCR, 0x01)
    for lcr in (0x03, 0x0C):
        await set_div(dut, 1, lcr)
        exp = brk_wave(lcr) + tx_wave(lcr, 0x96)
        trace = []
        task = cocotb.start_soon(record(dut, len(exp) + 60, trace))
        await apb_write(dut, CTL, 0x04)
        await apb_write(dut, THR, 0x96)
        await ClockCycles(dut.PCLK, 20)
        assert await peek(dut, TFL) == 1
        assert await peek(dut, CTL) == 0x00
        assert (await peek(dut, USR)) & 0x03 == 0x03
        await task
        check_trace(trace, exp, "break " + hex(lcr))
    # SBRK held while HTX
    await apb_write(dut, LCR, 0x03)
    trace = []
    task = cocotb.start_soon(record(dut, 100, trace))
    await apb_write(dut, CTL, 0x05)
    await task
    assert all(v == 1 for v in trace)
    assert await peek(dut, CTL) == 0x05
    exp = brk_wave(0x03)
    trace = []
    task = cocotb.start_soon(record(dut, len(exp) + 60, trace))
    await apb_write(dut, CTL, 0x00)
    await task
    check_trace(trace, exp, "break after htx")
    assert await peek(dut, CTL) == 0x00


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_htx(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, CTL, 0x01)
    trace = []
    task = cocotb.start_soon(record(dut, 200, trace))
    await apb_write(dut, THR, 0x55)
    await task
    assert all(v == 1 for v in trace)
    assert await peek(dut, TFL) == 1
    assert (await peek(dut, USR)) & 0x1F == 0x11
    assert await peek(dut, LSR) == 0x00
    trace = []
    exp = tx_wave(0x03, 0x55)
    task = cocotb.start_soon(record(dut, len(exp) + 50, trace))
    await apb_write(dut, CTL, 0x00)
    await task
    check_trace(trace, exp, "htx release")
    # HTX set during a frame
    trace = []
    exp = tx_wave(0x03, 0xA5)
    task = cocotb.start_soon(record(dut, 2 * len(exp) + 100, trace))
    await apb_write(dut, THR, 0xA5)
    await apb_write(dut, THR, 0x5A)
    for _ in range(100):
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) == 0:
            break
    await ClockCycles(dut.PCLK, 20)
    await apb_write(dut, CTL, 0x01)
    await task
    check_trace(trace, exp, "htx mid frame")
    assert await peek(dut, TFL) == 1
    assert (await peek(dut, USR)) & 0x1F == 0x11
    assert await peek(dut, LSR) == 0x00


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_break_control(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, LCR, 0x43)
    assert await peek_now(dut, LCR) == 0x43
    assert int(dut.txd_o.value) == 0
    await apb_write(dut, LCR, 0x03)
    assert int(dut.txd_o.value) == 1
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, LCR, 0x43)
    assert int(dut.txd_o.value) == 1
    await apb_write(dut, LCR, 0x03)
    await apb_write(dut, MCR, 0x00)
    await ClockCycles(dut.PCLK, 300)
    exp = tx_wave(0x03, 0x0F)
    trace = []
    task = cocotb.start_soon(record(dut, len(exp) + 60, trace))
    await apb_write(dut, THR, 0x0F)
    for _ in range(100):
        await FallingEdge(dut.PCLK)
        if int(dut.txd_o.value) == 0:
            break
    await ClockCycles(dut.PCLK, 30)
    await apb_write(dut, LCR, 0x43)
    await ClockCycles(dut.PCLK, 20)
    await apb_write(dut, LCR, 0x03)
    await task
    i = trace.index(0)
    for j in range(0, 28):
        assert trace[i + j] == exp[j]
    assert trace[i + 45] == 0
    for j in range(75, len(exp)):
        assert trace[i + j] == exp[j], "frame did not continue under BC"
    assert all(v == 1 for v in trace[i + len(exp):])


async def edge_times(dut, n, out):
    for _ in range(n):
        await Edge(dut.txd_o)
        out.append((get_sim_time("ns"), int(dut.txd_o.value)))


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_baud_fraction(dut):
    await start(dut)
    for dl, dlf in [(1, 8), (2, 5), (3, 0), (5, 15), (4, 1), (1, 0)]:
        await set_div(dut, dl, 0x03, dlf)
        await ClockCycles(dut.PCLK, 120)
        out = []
        task = cocotb.start_soon(edge_times(dut, 10, out))
        await apb_write(dut, THR, 0x55)
        await task
        for k, (t, v) in enumerate(out):
            assert v == (k & 1), "unexpected txd level"
        for k in range(9):
            d = round(out[k + 1][0] - out[k][0])
            assert d == (16 * dl + dlf) * CLK_NS, (
                "bit length " + str(d) + " for D=" + str(dl) + " DLF=" + str(dlf))
        await wait_temt(dut, 5000)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_baud_dlm(dut):
    await start(dut)
    await set_div(dut, 0x0102, 0x03)
    out = []
    task = cocotb.start_soon(edge_times(dut, 2, out))
    await apb_write(dut, THR, 0x01)
    await task
    assert out[0][1] == 0 and out[1][1] == 1
    assert round(out[1][0] - out[0][0]) == 16 * 0x102 * CLK_NS


# ---------------------------------------------------------------- FIFOs

@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_tx_fifo_capacity(dut):
    await start(dut)
    await apb_write(dut, LCR, 0x03)
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, MCR, 0x10)
    for k in range(17):
        await apb_write(dut, THR, k)
    await ClockCycles(dut.PCLK, 100)
    assert await peek(dut, TFL) == 16
    assert await peek(dut, LSR) == 0x00
    assert await peek(dut, USR) == 0x11
    await set_div(dut, 1, 0x03)
    await wait_rfl(dut, 16, 4000)
    await wait_temt(dut)
    await ClockCycles(dut.PCLK, 20)
    assert await peek(dut, RFL) == 16
    assert await peek(dut, LSR) == 0x61
    for k in range(16):
        assert await apb_read(dut, RBR) == k
    assert await peek(dut, LSR) == 0x60


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_tx_fifo_nofifo_replace(dut):
    await start(dut)
    await apb_write(dut, LCR, 0x03)
    await apb_write(dut, THR, 0x11)
    await apb_write(dut, THR, 0x22)
    assert await peek(dut, TFL) == 1
    await apb_write(dut, MCR, 0x10)
    await set_div(dut, 1, 0x03)
    await wait_rfl(dut, 1, 1000)
    await wait_temt(dut)
    await ClockCycles(dut.PCLK, 30)
    assert await peek(dut, RFL) == 1
    assert await peek(dut, LSR) == 0x61
    assert await apb_read(dut, RBR) == 0x22


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_fcr_behaviour(dut):
    await start(dut)
    await apb_write(dut, THR, 0x11)
    assert await peek(dut, TFL) == 1
    await apb_write(dut, FCR, 0x06)
    assert await peek(dut, TFL) == 1
    assert await peek(dut, IIR) == 0x01
    await apb_write(dut, FCR, 0x01)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, IIR) == 0xC1
    for k in range(3):
        await apb_write(dut, THR, k)
    assert await peek(dut, TFL) == 3
    await apb_write(dut, FCR, 0x01)
    assert await peek(dut, TFL) == 3
    await apb_write(dut, FCR, 0x03)
    assert await peek(dut, TFL) == 3
    await apb_write(dut, FCR, 0x05)
    assert await peek(dut, TFL) == 0
    await apb_write(dut, THR, 1)
    await apb_write(dut, THR, 2)
    assert await peek(dut, TFL) == 2
    await apb_write(dut, FCR, 0x00)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, IIR) == 0x01
    # RX clear
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, THR, 0xA1)
    await apb_write(dut, THR, 0xA2)
    await wait_rfl(dut, 2, 1000)
    await wait_temt(dut)
    await apb_write(dut, FCR, 0x03)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, LSR) == 0x60
    await apb_write(dut, THR, 0xB1)
    await wait_rfl(dut, 1, 1000)
    await wait_temt(dut)
    await apb_write(dut, FCR, 0x00)
    assert await peek(dut, RFL) == 0
    assert await peek(dut, RBR) == 0x00


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_rbr_side_effects(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, THR, 0xAB)
    await apb_write(dut, THR, 0xCD)
    await wait_rfl(dut, 2, 1000)
    await wait_temt(dut)
    for _ in range(4):
        assert await peek(dut, RBR) == 0xAB
    assert await peek(dut, RFL) == 2
    await bus_cycles(dut, 1, 0, 0, RBR, 0, 3)
    assert await peek(dut, RFL) == 2
    await bus_cycles(dut, 1, 1, 1, 0x24, 0, 1)
    assert await peek(dut, RFL) == 2
    await apb_write(dut, LCR, 0x83)
    assert await apb_read(dut, 0x00) == 0x01
    assert await peek(dut, RFL) == 2
    await apb_write(dut, LCR, 0x03)
    assert await apb_read(dut, RBR) == 0xAB
    assert await peek(dut, RFL) == 1
    assert await apb_read(dut, RBR) == 0xCD
    assert await peek(dut, RFL) == 0
    assert await apb_read(dut, RBR) == 0x00
    assert await peek(dut, RFL) == 0


# ---------------------------------------------------------------- receiver

@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_rx_loopback_configs(dut):
    await start(dut)
    rng = random.Random(99)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, FCR, 0x01)
    cfgs = [0x00, 0x01, 0x02, 0x03, 0x04, 0x07, 0x08, 0x0B, 0x1B, 0x2B, 0x3B,
            0x0C, 0x1A, 0x19, 0x2E, 0x3D, 0x1F]
    for lcr in cfgs:
        w, p, s = lcr_params(lcr)
        await apb_write(dut, LCR, lcr)
        data = [rng.randrange(256) for _ in range(4)]
        for d in data:
            await apb_write(dut, THR, d)
        await wait_rfl(dut, 4, 2000)
        await wait_temt(dut)
        assert await peek(dut, LSR) == 0x61, "lcr " + hex(lcr)
        for d in data:
            got = await apb_read(dut, RBR)
            assert got == d & ((1 << w) - 1), "lcr " + hex(lcr) + " data " + hex(d) + " got " + hex(got)
        assert await peek(dut, LSR) == 0x60


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_parity_errors(dut):
    await start(dut)
    await set_div(dut, 1, 0x0B)
    await apb_write(dut, FCR, 0x01)
    await drive_rx(dut, rx_levels(0x0B, 0x12))
    await drive_rx(dut, rx_levels(0x0B, 0x34, par=1 - par_bit(0x0B, 0x34)))
    await wait_rfl(dut, 2, 500)
    assert await peek(dut, LSR) == 0xE1
    assert await apb_read(dut, RBR) == 0x12
    assert await peek(dut, LSR) == 0xE5
    assert await apb_read(dut, LSR) == 0xE5
    assert await peek(dut, LSR) == 0xE1
    assert await apb_read(dut, RBR) == 0x34
    assert await peek(dut, LSR) == 0x60
    for lcr in (0x0B, 0x1B, 0x2B, 0x3B, 0x0A, 0x18, 0x29):
        w, p, s = lcr_params(lcr)
        await apb_write(dut, LCR, lcr)
        for d in (0x00, 0x5C, 0xFF, 0x81):
            for bad in (0, 1):
                pb = par_bit(lcr, d)
                await drive_rx(dut, rx_levels(lcr, d, par=pb ^ bad))
                await wait_rfl(dut, 1, 300)
                got = await apb_read(dut, RBR)
                assert got == d & ((1 << w) - 1)
                lsr = await apb_read(dut, LSR)
                assert (lsr & 0x1E) == (0x04 if bad else 0), (
                    "lcr " + hex(lcr) + " d " + hex(d) + " lsr " + hex(lsr))


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_framing_resync(dut):
    await start(dut)
    await set_div(dut, 1, 0x0B)
    await apb_write(dut, FCR, 0x01)
    await drive_rx(dut, rx_levels(0x0B, 0x34, stop=0, tail=260))
    await wait_rfl(dut, 2, 600)
    assert await peek(dut, LSR) == 0xE9
    assert await apb_read(dut, LSR) == 0xE9
    assert await peek(dut, LSR) == 0xE1
    assert await apb_read(dut, RBR) == 0x34
    assert await peek(dut, LSR) == 0x61
    assert await apb_read(dut, RBR) == 0xFF
    await ClockCycles(dut.PCLK, 50)
    assert await peek(dut, RFL) == 0
    # zero data, parity 1, stop 0: FE without BI, resync again
    await drive_rx(dut, rx_levels(0x0B, 0x00, stop=0, tail=260))
    await wait_rfl(dut, 2, 600)
    assert await peek(dut, LSR) == 0xE9
    assert await apb_read(dut, RBR) == 0x00
    assert await apb_read(dut, RBR) == 0xFF
    assert await apb_read(dut, LSR) == 0x68


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_break(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, FCR, 0x01)
    task = cocotb.start_soon(drive_rx(dut, [0] * 300 + [1] * 20))
    await ClockCycles(dut.PCLK, 255)
    usr = await peek(dut, USR)
    assert usr & 0x3F == 0x09, "USR during break wait " + hex(usr)
    assert await peek(dut, RFL) == 1
    await task
    await ClockCycles(dut.PCLK, 20)
    assert (await peek(dut, USR)) & 0x1F == 0x10
    assert await peek(dut, RFL) == 1
    _c.start_soon(_dbg_trace(dut, ['PADDR', 'PSEL', 'PENABLE', 'PWRITE', 'rx_count', 'rx_flag_or', 'ls_bi', 'ls_fe', 'PRDATA', 'rbr_rd', 'lsr_rd'], 30))
    assert await peek(dut, LSR) == 0xF9
    assert await apb_read(dut, RBR) == 0x00
    assert await apb_read(dut, LSR) == 0xF9
    assert await peek(dut, LSR) == 0x60
    await drive_rx(dut, rx_levels(0x03, 0x5A))
    await wait_rfl(dut, 1, 300)
    assert await apb_read(dut, RBR) == 0x5A
    assert await peek(dut, LSR) == 0x60


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_sample_phase_noise(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, FCR, 0x01)
    b = 16 * 3
    cases = [
        ((), 0x5A, 0),
        ((b + 8,), 0x5A, 1),
        ((b + 7,), 0x5A, 1),
        ((b + 9,), 0x5A, 1),
        ((b + 7, b + 8), 0x5E, 1),
        ((b + 8, b + 9), 0x5E, 1),
        ((b + 7, b + 9), 0x5E, 1),
        ((b + 7, b + 8, b + 9), 0x5E, 0),
        ((b + 6, b + 10), 0x5A, 0),
        ((b + 0, b + 15), 0x5A, 0),
        ((8,), 0x5A, 1),
        ((16 * 9 + 8,), 0x5A, 1),
        ((16 * 9 + 6, 16 * 9 + 10), 0x5A, 0),
        ((16 * 8 + 7, 16 * 8 + 9), 0xDA, 1),
    ]
    for flips, exp_d, exp_ne in cases:
        await drive_rx(dut, rx_levels(0x03, 0x5A, flips=flips))
        await wait_rfl(dut, 1, 300)
        got = await apb_read(dut, RBR)
        assert got == exp_d, "flips " + str(flips) + " got " + hex(got)
        usr = await apb_read(dut, USR)
        assert (usr >> 7) & 1 == exp_ne, "NE flips " + str(flips)
        lsr = await apb_read(dut, LSR)
        assert lsr & 0x1E == 0
    assert (await peek(dut, USR)) & 0x80 == 0
    # parity sampling with even parity
    await apb_write(dut, LCR, 0x1B)
    await drive_rx(dut, rx_levels(0x1B, 0x33, flips=(16 * 9 + 7, 16 * 9 + 8)))
    await wait_rfl(dut, 1, 300)
    assert await apb_read(dut, RBR) == 0x33
    assert (await apb_read(dut, USR)) & 0x80 == 0x80
    assert (await apb_read(dut, LSR)) & 0x1E == 0x04
    # NE latched only when entry becomes head
    await apb_write(dut, LCR, 0x03)
    await drive_rx(dut, rx_levels(0x03, 0x3C))
    await drive_rx(dut, rx_levels(0x03, 0xC3, flips=(b + 8,)))
    await wait_rfl(dut, 2, 300)
    assert (await peek(dut, USR)) & 0x80 == 0
    assert await apb_read(dut, RBR) == 0x3C
    assert (await peek(dut, USR)) & 0x80 == 0x80
    assert (await apb_read(dut, USR)) & 0x80 == 0x80
    assert (await peek(dut, USR)) & 0x80 == 0
    assert await apb_read(dut, RBR) == 0xC3


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_glitch_filter_receive(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, GLF, 2)
    await ClockCycles(dut.PCLK, 10)
    await drive_rx(dut, rx_levels(0x03, 0xA5, flips=(16 * 3 + 8, 16 * 5 + 8, 16 * 9 + 8)))
    await wait_rfl(dut, 1, 300)
    assert await apb_read(dut, RBR) == 0xA5
    assert (await apb_read(dut, USR)) & 0x80 == 0
    await apb_write(dut, GLF, 15)
    await ClockCycles(dut.PCLK, 10)
    await drive_rx(dut, rx_levels(0x03, 0x55, tail=40))
    await wait_rfl(dut, 1, 300)
    assert await apb_read(dut, RBR) == 0x55
    assert (await apb_read(dut, USR)) & 0x80 == 0
    assert (await apb_read(dut, LSR)) & 0x1E == 0


def filt_model(r, n):
    ff1 = s = f = 1
    c = 0
    out = []
    for x in r:
        if n == 0:
            nf, nc = s, 0
        elif s == f:
            nf, nc = f, 0
        elif c >= n - 1:
            nf, nc = s, 0
        else:
            nf, nc = f, c + 1
        s, ff1 = ff1, x
        f, c = nf, nc
        out.append(s if n == 0 else f)
    return out


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_rx_input_filter_exact(dut):
    await start(dut)
    rng = random.Random(7)
    for n in (0, 1, 2, 3, 4, 7, 15):
        await apb_write(dut, GLF, n)
        await ClockCycles(dut.PCLK, 25)
        r = [1] * 5
        for _ in range(14):
            r += [0] * rng.randint(1, n + 3)
            r += [1] * rng.randint(1, n + 3)
        r += [1] * (n + 6)
        exp = filt_model(r, n)
        dut.PADDR.value = USR
        samples = []
        for t, x in enumerate(r):
            await FallingEdge(dut.PCLK)
            if t > 0:
                samples.append((int(dut.PRDATA.value) >> 4) & 1)
            dut.rxd_i.value = x
        await FallingEdge(dut.PCLK)
        samples.append((int(dut.PRDATA.value) >> 4) & 1)
        assert samples == exp, "GLF=" + str(n) + " rxin mismatch"


# ---------------------------------------------------------------- overrun / timeout / trigger

@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_overrun_fifo(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, FCR, 0x01)
    for k in range(16):
        await apb_write(dut, THR, 0x40 + k)
    await wait_reg(dut, TFL, lambda v: v < 16, 500)
    await apb_write(dut, THR, 0x99)
    await wait_temt(dut, 6000)
    await ClockCycles(dut.PCLK, 30)
    assert await peek(dut, RFL) == 16
    assert await peek(dut, LSR) == 0x63
    assert await apb_read(dut, LSR) == 0x63
    assert await peek(dut, LSR) == 0x61
    for k in range(16):
        assert await apb_read(dut, RBR) == 0x40 + k
    assert await peek(dut, RFL) == 0


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_overrun_nofifo(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, THR, 0x11)
    await wait_reg(dut, TFL, lambda v: v == 0, 100)
    await apb_write(dut, THR, 0x22)
    await wait_temt(dut, 2000)
    await ClockCycles(dut.PCLK, 30)
    assert await peek(dut, RFL) == 1
    assert await peek(dut, LSR) == 0x63
    assert await apb_read(dut, RBR) == 0x22
    assert await apb_read(dut, LSR) == 0x62
    assert await peek(dut, LSR) == 0x60
    await ClockCycles(dut.PCLK, 900)
    assert (await peek(dut, USR)) & 0x20 == 0
    # no timeout without FIFOs
    await apb_write(dut, THR, 0x33)
    await wait_rfl(dut, 1, 400)
    await ClockCycles(dut.PCLK, 900)
    assert (await peek(dut, USR)) & 0x20 == 0


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def test_rx_timeout_exact(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, FCR, 0x41)
    await apb_write(dut, IER, 0x01)
    for lcr, rto in [(0x03, 4), (0x00, 2), (0x1C, 3), (0x07, 1), (0x0F, 2)]:
        w, p, s = lcr_params(lcr)
        lim = rto * (16 * (1 + w + p) + s)
        await apb_write(dut, LCR, lcr)
        await apb_write(dut, RTO, rto)
        await apb_write(dut, THR, 0x5A)
        dut.PADDR.value = RFL
        found = False
        for _ in range(3000):
            await FallingEdge(dut.PCLK)
            if int(dut.PRDATA.value) == 1:
                found = True
                break
        assert found
        dut.PADDR.value = USR
        n = 0
        while True:
            await FallingEdge(dut.PCLK)
            n += 1
            if (int(dut.PRDATA.value) >> 5) & 1:
                break
            assert n <= lim + 5, "timeout too late"
        assert n == lim + 1, "timeout after " + str(n) + " expected " + str(lim + 1)
        assert await peek(dut, IIR) == 0xCC
        assert int(dut.IRQ.value) == 1
        assert await apb_read(dut, RBR) == 0x5A & ((1 << w) - 1)
        assert (await peek(dut, USR)) & 0x20 == 0
        assert await peek(dut, IIR) == 0xC1
        await wait_temt(dut)
        await apb_write(dut, FCR, 0x43)


@cocotb.test(timeout_time=30, timeout_unit="ms")
async def test_rx_timeout_rto_rules(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, FCR, 0x41)
    await apb_write(dut, RTO, 0)
    await apb_write(dut, THR, 0x11)
    await wait_rfl(dut, 1, 400)
    await ClockCycles(dut.PCLK, 1000)
    assert (await peek(dut, USR)) & 0x20 == 0
    await apb_write(dut, RTO, 1)
    dut.PADDR.value = USR
    n = 0
    while True:
        await FallingEdge(dut.PCLK)
        n += 1
        if (int(dut.PRDATA.value) >> 5) & 1:
            break
        assert n < 200
    assert n == 161, "TOUT after " + str(n)
    await apb_write(dut, THR, 0x22)
    await wait_rfl(dut, 2, 400)
    await ClockCycles(dut.PCLK, 5)
    assert (await peek(dut, USR)) & 0x20 == 0x20
    await apb_write(dut, RTO, 0)
    await apb_write(dut, LCR, 0x07)
    assert (await peek(dut, USR)) & 0x20 == 0x20
    await apb_write(dut, LCR, 0x03)
    await apb_write(dut, FCR, 0x43)
    assert (await peek(dut, USR)) & 0x20 == 0
    assert await peek(dut, RFL) == 0


@cocotb.test(timeout_time=40, timeout_unit="ms")
async def test_rda_trigger_levels(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, IER, 0x01)
    for t, lvl in [(0, 1), (1, 4), (2, 8), (3, 14)]:
        await apb_write(dut, FCR, 0x07 | (t << 6))
        if lvl > 1:
            for k in range(lvl - 1):
                await apb_write(dut, THR, k)
            await wait_rfl(dut, lvl - 1, 4000)
        assert await peek_now(dut, IIR) == 0xC1, "below trigger " + str(lvl)
        await apb_write(dut, THR, 0xEE)
        await wait_rfl(dut, lvl, 1000)
        assert await peek_now(dut, IIR) == 0xC4, "at trigger " + str(lvl)
        await ClockCycles(dut.PCLK, 2)
        assert int(dut.IRQ.value) == 1
        await apb_read(dut, RBR)
        assert await peek(dut, IIR) == 0xC1
        await wait_temt(dut)


# ---------------------------------------------------------------- interrupts

@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_thre_flag_irq(dut):
    await start(dut)
    await apb_write(dut, IER, 0x02)
    assert await peek_now(dut, IIR) == 0x02
    assert int(dut.IRQ.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    assert await apb_read(dut, IIR) == 0x02
    assert await peek_now(dut, IIR) == 0x01
    assert int(dut.IRQ.value) == 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, LSR) == 0x60
    await apb_write(dut, THR, 0x11)
    assert await peek(dut, TFL) == 1
    assert await peek(dut, IIR) == 0x01
    assert await peek(dut, LSR) == 0x00
    await apb_write(dut, IER, 0x02)
    assert await peek(dut, IIR) == 0x01
    await apb_write(dut, FCR, 0x05)
    assert await peek(dut, IIR) == 0xC2
    assert await apb_read(dut, IIR) == 0xC2
    assert await peek(dut, IIR) == 0xC1
    await apb_write(dut, THR, 0x22)
    assert await peek(dut, IIR) == 0xC1
    await set_div(dut, 1, 0x03)
    await wait_reg(dut, IIR, lambda v: v == 0xC2, 20)
    await wait_temt(dut)
    await ClockCycles(dut.PCLK, 5)
    await apb_write(dut, IER, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, THR, 0x33)
    await wait_rfl(dut, 1, 400)
    assert await apb_read(dut, IIR) == 0xC4
    assert await apb_read(dut, RBR) == 0x33
    assert await peek(dut, IIR) == 0xC2
    assert await apb_read(dut, IIR) == 0xC2
    assert await peek(dut, IIR) == 0xC1


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_ptime_mode(dut):
    await start(dut)
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, IER, 0x82)
    assert await peek(dut, IER) == 0x82
    assert await peek(dut, IIR) == 0xC2
    assert await peek(dut, LSR) == 0x40
    await apb_write(dut, THR, 0)
    assert await peek(dut, IIR) == 0xC1
    assert await peek(dut, LSR) == 0x00
    await apb_write(dut, FCR, 0x11)
    assert await peek(dut, TFL) == 1
    assert await peek(dut, IIR) == 0xC2
    await apb_write(dut, THR, 0)
    assert await peek(dut, IIR) == 0xC2
    await apb_write(dut, THR, 0)
    assert await peek(dut, IIR) == 0xC1
    await apb_write(dut, FCR, 0x21)
    assert await peek(dut, IIR) == 0xC2
    await apb_write(dut, THR, 0)
    assert await peek(dut, IIR) == 0xC2
    await apb_write(dut, THR, 0)
    assert await peek(dut, IIR) == 0xC1
    await apb_write(dut, FCR, 0x31)
    assert await peek(dut, IIR) == 0xC2
    for _ in range(3):
        await apb_write(dut, THR, 0)
    assert await peek(dut, TFL) == 8
    assert await peek(dut, IIR) == 0xC2
    await apb_write(dut, THR, 0)
    assert await peek(dut, IIR) == 0xC1
    for _ in range(7):
        await apb_write(dut, THR, 0)
    assert await peek(dut, TFL) == 16
    assert await peek(dut, LSR) == 0x20
    await apb_write(dut, IER, 0x02)
    assert await peek(dut, IIR) == 0xC1
    assert await peek(dut, LSR) == 0x00
    await apb_write(dut, IER, 0x82)
    assert await peek(dut, LSR) == 0x20
    await apb_write(dut, FCR, 0x00)
    assert await peek(dut, TFL) == 0
    assert await peek(dut, IIR) == 0x02
    assert await peek(dut, LSR) == 0x60


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_msr_loopback(dut):
    await start(dut)
    await apb_write(dut, MCR, 0x1F)
    assert await peek_now(dut, MSR) == 0x00
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    assert await peek_now(dut, MSR) == 0xFB
    assert await apb_read(dut, MSR) == 0xFB
    assert await peek(dut, MSR) == 0xF0
    await apb_write(dut, MCR, 0x1B)
    assert await peek(dut, MSR) == 0xB4
    assert await apb_read(dut, MSR) == 0xB4
    assert await peek(dut, MSR) == 0xB0
    await apb_write(dut, MCR, 0x14)
    assert await peek(dut, MSR) == 0x4B
    assert await apb_read(dut, MSR) == 0x4B
    assert await peek(dut, MSR) == 0x40
    await apb_write(dut, MCR, 0x04)
    assert await peek(dut, MSR) == 0x04
    assert await peek(dut, MCR) == 0x04
    assert await peek(dut, IIR) == 0x01
    await apb_write(dut, IER, 0x08)
    assert await peek(dut, IIR) == 0x00
    await ClockCycles(dut.PCLK, 1)
    assert int(dut.IRQ.value) == 1
    assert await apb_read(dut, MSR) == 0x04
    assert await peek(dut, IIR) == 0x01
    await apb_write(dut, MCR, 0x0F)
    await ClockCycles(dut.PCLK, 3)
    assert await peek(dut, MSR) == 0x00
    assert await peek(dut, IIR) == 0x01


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_priorities_loopback(dut):
    await start(dut)
    await set_div(dut, 1, 0x03)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, IER, 0x0F)
    assert await peek(dut, IIR) == 0x02
    await apb_write(dut, MCR, 0x12)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, MSR) == 0x11
    assert await peek(dut, IIR) == 0x02
    assert await apb_read(dut, IIR) == 0x02
    assert await peek(dut, IIR) == 0x00
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, LCR, 0x43)
    await wait_rfl(dut, 1, 1000)
    await ClockCycles(dut.PCLK, 3)
    assert await peek(dut, IIR) == 0x06
    assert await apb_read(dut, LSR) == 0x79
    assert await peek(dut, IIR) == 0x04
    assert (await peek(dut, USR)) & 0x1F == 0x09
    assert await apb_read(dut, RBR) == 0x00
    assert await peek(dut, IIR) == 0x00
    assert await apb_read(dut, MSR) == 0x11
    assert await peek(dut, IIR) == 0x01
    await ClockCycles(dut.PCLK, 2)
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, LCR, 0x03)
    await ClockCycles(dut.PCLK, 5)
    assert (await peek(dut, USR)) & 0x1F == 0x10
    assert await peek(dut, RFL) == 0
    await apb_write(dut, CTL, 0x03)
    await apb_write(dut, THR, 0x41)
    assert await peek(dut, IIR) == 0x01
    await apb_write(dut, LCR, 0x07)
    assert await peek(dut, LCR) == 0x03
    assert await peek(dut, IIR) == 0x07
    assert int(dut.IRQ.value) == 1
    assert await apb_read(dut, USR) == 0x51
    assert await peek(dut, IIR) == 0x01


@cocotb.test(timeout_time=10, timeout_unit="ms")
async def test_lcr_protection(dut):
    await start(dut)
    await apb_write(dut, CTL, 0x02)
    await apb_write(dut, LCR, 0x83)
    assert await peek(dut, LCR) == 0x83
    await apb_write(dut, DLL, 0x05)
    await apb_write(dut, DLM, 0x00)
    await apb_write(dut, DLF, 0x03)
    assert await peek(dut, DLL) == 0x05
    assert await peek(dut, DLF) == 0x03
    assert (await peek(dut, USR)) & 0x40 == 0
    await apb_write(dut, LCR, 0x03)
    assert await peek(dut, LCR) == 0x03
    await apb_write(dut, CTL, 0x03)
    await apb_write(dut, THR, 0x41)
    assert await peek(dut, USR) == 0x11
    await apb_write(dut, LCR, 0x83)
    assert await peek(dut, LCR) == 0x03
    assert await peek(dut, USR) == 0x51
    assert await peek(dut, IIR) == 0x07
    assert int(dut.IRQ.value) == 1
    assert await apb_read(dut, USR) == 0x51
    assert await peek(dut, USR) == 0x11
    assert await peek(dut, IIR) == 0x01
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, LCR, 0x83)
    assert await peek(dut, LCR) == 0x83
    assert (await peek(dut, USR)) & 0x40 == 0
    await apb_write(dut, CTL, 0x03)
    await apb_write(dut, DLL, 0x77)
    assert await peek(dut, DLL) == 0x05
    assert await peek(dut, TFL) == 1
    assert await peek(dut, USR) == 0x51
    assert await apb_read(dut, USR) == 0x51
    await apb_write(dut, DLM, 0x77)
    assert await peek(dut, DLM) == 0x00
    assert await apb_read(dut, USR) == 0x51
    await apb_write(dut, DLF, 0x0F)
    assert await peek(dut, DLF) == 0x03
    assert await apb_read(dut, USR) == 0x51
    await apb_write(dut, LCR, 0x03)
    assert await peek(dut, LCR) == 0x83
    await apb_write(dut, SCR, 0x99)
    assert await peek(dut, SCR) == 0x99
    await apb_write(dut, ADR, 0x12)
    assert await peek(dut, ADR) == 0x12
    assert await apb_read(dut, USR) == 0x51
    assert await peek(dut, USR) == 0x11
    await apb_write(dut, FCR, 0x01)
    assert await peek(dut, USR) == 0x10
    await apb_write(dut, LCR, 0x03)
    assert await peek(dut, LCR) == 0x03
    assert (await peek(dut, USR)) & 0x40 == 0


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_address_detection(dut):
    await start(dut)
    lcr = 0x2B
    await set_div(dut, 1, lcr)
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, ADR, 0x5A)
    await apb_write(dut, CTL, 0x08)

    async def send(d, p):
        await drive_rx(dut, rx_levels(lcr, d, par=p))
        await ClockCycles(dut.PCLK, 10)

    await send(0x11, 0)
    assert await peek(dut, RFL) == 0
    await send(0x33, 1)
    assert await peek(dut, RFL) == 0
    assert (await peek(dut, USR)) & 0x100 == 0
    await send(0x5A, 1)
    assert await peek(dut, RFL) == 1
    assert (await peek(dut, USR)) & 0x100 == 0x100
    await send(0x22, 0)
    assert await peek(dut, RFL) == 2
    await apb_write(dut, CTL, 0x08)
    await apb_write(dut, ADR, 0x5A)
    assert (await peek(dut, USR)) & 0x100 == 0x100
    await send(0x33, 1)
    assert await peek(dut, RFL) == 2
    assert (await peek(dut, USR)) & 0x100 == 0
    await send(0x44, 0)
    assert await peek(dut, RFL) == 2
    assert await peek(dut, LSR) == 0x61
    assert await apb_read(dut, RBR) == 0x5A
    assert await apb_read(dut, RBR) == 0x22
    assert await peek(dut, LSR) == 0x60
    await apb_write(dut, CTL, 0x00)
    await send(0x66, 0)
    assert await peek(dut, RFL) == 1
    assert await peek(dut, LSR) == 0xE5
    assert (await peek(dut, USR)) & 0x100 == 0
    assert await apb_read(dut, RBR) == 0x66
    await send(0x5A, 1)
    assert await peek(dut, RFL) == 1
    assert (await peek(dut, USR)) & 0x100 == 0
    assert await apb_read(dut, RBR) == 0x5A
