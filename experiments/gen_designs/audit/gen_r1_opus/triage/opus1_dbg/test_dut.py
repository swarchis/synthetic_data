import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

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

REG_RESET = [
    (RBR, 0x00), (IER, 0x00), (IIR, 0x01), (LCR, 0x00), (MCR, 0x00),
    (LSR, 0x60), (MSR, 0x00), (SCR, 0x00), (TFL, 0x00), (RFL, 0x00),
    (GLF, 0x00), (RTO, 0x04), (USR, 0x10), (DLF, 0x00), (CTL, 0x00),
    (ADR, 0x00), (0x40, 0), (0x44, 0), (0x7C, 0), (0x100, 0), (0xFFC, 0),
]

CONFIGS = [w | stb | par for w in range(4) for stb in (0, 4)
           for par in (0x00, 0x08, 0x18, 0x28, 0x38)]


# ---------------------------------------------------------------- helpers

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


async def apb_setup_only(dut, addr, write, data=0):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, write
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def apb_nosel(dut, addr, write, data=0):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 1, write
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def chk(dut, addr, exp, msg=""):
    v = await peek(dut, addr)
    assert v == exp, f"{msg} reg {hex(addr)}: got {hex(v)} expected {hex(exp)}"


async def wait_for(dut, addr, fn, maxc=5000, what="condition"):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = addr
    for _ in range(maxc):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        v = int(dut.PRDATA.value)
        if fn(v):
            return get_sim_time("ns")
    assert False, f"timeout waiting for {what} at {hex(addr)}"


def cyc(t1, t0):
    return round((t1 - t0) / CLK_NS)


async def setup(dut, d=1, lcr=0x03, dlf=None, fcr=None):
    await apb_write(dut, LCR, 0x80 | lcr)
    await apb_write(dut, DLL, d & 0xFF)
    await apb_write(dut, DLM, (d >> 8) & 0xFF)
    if dlf is not None:
        await apb_write(dut, DLF, dlf)
    await apb_write(dut, LCR, lcr)
    if fcr is not None:
        await apb_write(dut, FCR, fcr)


def lcr_params(lcr):
    w = 5 + (lcr & 3)
    p = (lcr >> 3) & 1
    if (lcr >> 2) & 1:
        s = 24 if w == 5 else 32
    else:
        s = 16
    return w, p, s


def par_bit(data, w, lcr):
    if not (lcr >> 3) & 1:
        return None
    eps = (lcr >> 4) & 1
    if (lcr >> 5) & 1:
        return 0 if eps else 1
    x = bin(data & ((1 << w) - 1)).count("1") & 1
    return x if eps else 1 - x


def dbits(x, w):
    return [(x >> i) & 1 for i in range(w)]


def tx_frame_wave(data, lcr):
    w, p, s = lcr_params(lcr)
    bits = [0] + dbits(data, w)
    pb = par_bit(data, w, lcr)
    if pb is not None:
        bits.append(pb)
    wave = []
    for b in bits:
        wave += [b] * 16
    wave += [1] * s
    return wave


def rx_bits(data, w, parity=None, stop=1):
    bits = [0] + dbits(data, w)
    if parity is not None:
        bits.append(parity)
    bits.append(stop)
    return bits


def to_wave(bits, bl=16):
    wave = []
    for b in bits:
        wave += [b] * bl
    return wave


async def drive(dut, wave, tail=24):
    for v in list(wave) + [1] * tail:
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = v


class TxMon:
    def __init__(self, dut):
        self.dut = dut
        self.s = []
        self.t = []
        cocotb.start_soon(self.run())

    async def run(self):
        while True:
            await RisingEdge(self.dut.PCLK)
            await ReadOnly()
            self.s.append(int(self.dut.txd_o.value))
            self.t.append(get_sim_time("ns"))


# ---------------------------------------------------------------- tests

@cocotb.test()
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
    for a, v in REG_RESET:
        await chk(dut, a, v, "in reset")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await ClockCycles(dut.PCLK, 3)
    for a, v in REG_RESET:
        await chk(dut, a, v, "after reset")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, LCR, 0x80)
    await chk(dut, DLL, 0)
    await chk(dut, DLM, 0)
    await chk(dut, LCR, 0x80)
    await chk(dut, IIR, 0x01)


@cocotb.test()
async def test_register_access(dut):
    await start(dut)
    for addr, wv, rv in [(SCR, 0xA5, 0xA5), (SCR, 0x5A, 0x5A), (IER, 0xFF, 0x8F),
                         (IER, 0x70, 0x00), (MCR, 0xFF, 0x1F), (MCR, 0xE0, 0x00),
                         (GLF, 0xFF, 0x0F), (GLF, 0x00, 0x00), (RTO, 0xF9, 0x09),
                         (RTO, 0x04, 0x04), (DLF, 0xFA, 0x0A), (DLF, 0x00, 0x00),
                         (ADR, 0xC3, 0xC3), (LCR, 0x3F, 0x3F), (LCR, 0xFF, 0xFF),
                         (LCR, 0x03, 0x03), (CTL, 0xFB, 0x0B), (CTL, 0x00, 0x00)]:
        await apb_write(dut, addr, wv)
        await chk(dut, addr, rv, f"write {hex(wv)}")
    # read-only registers ignore writes
    for a in [LSR, MSR, TFL, RFL, USR]:
        before = await peek(dut, a)
        await apb_write(dut, a, 0xFF)
        await chk(dut, a, before, "RO write")
    # divisor latch
    await apb_write(dut, LCR, 0x83)
    await apb_write(dut, DLL, 0x12)
    await apb_write(dut, DLM, 0x34)
    await chk(dut, 0x00, 0x12)
    await chk(dut, 0x04, 0x34)
    await apb_write(dut, LCR, 0x03)
    await chk(dut, IER, 0x00)
    await chk(dut, RBR, 0x00)
    await chk(dut, TFL, 0x00)
    await apb_write(dut, LCR, 0x83)
    await apb_write(dut, DLL, 0x00)
    await apb_write(dut, DLM, 0x00)
    await apb_write(dut, LCR, 0x03)
    await chk(dut, TFL, 0x00)
    # SBRK: set only by write, never cleared by write (no baud ticks here)
    await apb_write(dut, CTL, 0x04)
    await chk(dut, CTL, 0x04)
    await apb_write(dut, CTL, 0x01)
    await chk(dut, CTL, 0x05)
    await apb_write(dut, CTL, 0x00)
    await chk(dut, CTL, 0x04)
    await ClockCycles(dut.PCLK, 20)
    await chk(dut, CTL, 0x04)


@cocotb.test()
async def test_apb_protocol_decode(dut):
    await start(dut)
    await apb_write(dut, SCR, 0x11)
    await apb_setup_only(dut, SCR, 1, 0x22)
    await apb_nosel(dut, SCR, 1, 0x33)
    await chk(dut, SCR, 0x11)
    # read transfer does not write
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value, dut.PWDATA.value = SCR, 0x44
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    await chk(dut, SCR, 0x11)
    # aliasing of ignored address bits
    await apb_write(dut, 0xFFFFF01F, 0x3C)
    await chk(dut, SCR, 0x3C)
    await chk(dut, 0xABC0101E, 0x3C)
    # unmapped writes have no effect
    for a, d in [(0x40, 0x55), (0x48, 0x07), (0x4C, 0xFF), (0x5C, 0x99), (0x78, 0x05),
                 (0x11C, 0x77), (0x41C, 0x66), (0x80C, 0x80), (0x204, 0x0F), (0x7C, 0x22)]:
        await apb_write(dut, a, d)
    await chk(dut, TFL, 0)
    await chk(dut, LCR, 0)
    await chk(dut, SCR, 0x3C)
    await chk(dut, CTL, 0)
    await chk(dut, IER, 0)
    await chk(dut, IIR, 0x01)
    await chk(dut, ADR, 0)
    # fill registers, unmapped reads still 0
    await apb_write(dut, LCR, 0x1B)
    await apb_write(dut, ADR, 0xA5)
    await apb_write(dut, GLF, 0x3)
    await apb_write(dut, RTO, 0x7)
    await apb_write(dut, MCR, 0x0F)
    for a in [0x40, 0x44, 0x48, 0x4C, 0x5C, 0x7C, 0x80, 0x11C, 0x21C, 0x41C,
              0x81C, 0xFFC, 0xF1C, 0x400, 0x800]:
        await chk(dut, a, 0, "unmapped")
    assert int(dut.PREADY.value) == 1
    await chk(dut, 0x1C, 0x3C)
    await chk(dut, 0x0C, 0x1B)


@cocotb.test()
async def test_async_reset(dut):
    await start(dut)
    await apb_write(dut, SCR, 0x5A)
    await apb_write(dut, LCR, 0x40)
    await apb_write(dut, IER, 0x02)
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.txd_o.value) == 0
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = SCR
    await Timer(2, "ns")
    assert int(dut.PRDATA.value) == 0x5A
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    await ClockCycles(dut.PCLK, 2)
    for a, v in REG_RESET:
        await chk(dut, a, v, "async reset")
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await apb_write(dut, SCR, 0x77)
    await chk(dut, SCR, 0x77)


@cocotb.test()
async def test_tx_frames_all_formats(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    mon = TxMon(dut)
    rng = random.Random(11)
    for lcr in CONFIGS:
        a = rng.randrange(256)
        b = rng.randrange(256)
        await apb_write(dut, CTL, 0x01)
        await apb_write(dut, LCR, lcr)
        await apb_write(dut, THR, a)
        await apb_write(dut, THR, b)
        i0 = len(mon.s)
        await apb_write(dut, CTL, 0x00)
        exp = tx_frame_wave(a, lcr) + tx_frame_wave(b, lcr)
        await ClockCycles(dut.PCLK, len(exp) + 40)
        s = mon.s[i0:]
        assert 0 in s, f"no frame for lcr {hex(lcr)}"
        st = s.index(0)
        got = s[st:st + len(exp)]
        assert got == exp, f"waveform mismatch lcr {hex(lcr)} data {hex(a)} {hex(b)}"
        assert all(v == 1 for v in s[st + len(exp):]), f"line not idle lcr {hex(lcr)}"


@cocotb.test()
async def test_tx_status_timing(dut):
    await start(dut)
    await setup(dut, 1, 0x03)
    mon = TxMon(dut)
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, THR, 0x81)
    await chk(dut, LSR, 0x00)
    await chk(dut, TFL, 1)
    await chk(dut, USR, 0x11)
    await chk(dut, IIR, 0x01)
    await ClockCycles(dut.PCLK, 10)
    await chk(dut, TFL, 1)
    i0 = len(mon.s)
    await apb_write(dut, CTL, 0x00)
    await ClockCycles(dut.PCLK, 20)
    await chk(dut, LSR, 0x20)
    await chk(dut, USR, 0x13)
    await chk(dut, TFL, 0)
    t_temt = await wait_for(dut, LSR, lambda v: v & 0x40, 400, "TEMT")
    s = mon.s[i0:]
    st = s.index(0)
    t_fall = mon.t[i0 + st]
    assert cyc(t_temt, t_fall) == 160
    await chk(dut, LSR, 0x60)
    await chk(dut, USR, 0x10)


@cocotb.test()
async def test_tx_fractional_baud(dut):
    await start(dut)
    mon = TxMon(dut)
    for d, dlf, bitc in [(1, 8, 24), (2, 4, 36), (3, 0, 48), (1, 1, 17)]:
        await setup(dut, d, 0x03, dlf=dlf, fcr=0x01)
        await apb_write(dut, CTL, 0x01)
        await apb_write(dut, THR, 0xFF)
        await apb_write(dut, THR, 0xFF)
        i0 = len(mon.s)
        await apb_write(dut, CTL, 0x00)
        await ClockCycles(dut.PCLK, 20 * bitc + 4 * d + 60)
        s = mon.s[i0:]
        st = s.index(0)
        e1 = st + s[st:].index(1)
        assert e1 - st == bitc, f"start bit length {e1 - st} for D={d} DLF={dlf}"
        j = e1 + s[e1:].index(0)
        assert j - st == 10 * bitc, f"frame period {j - st} for D={d} DLF={dlf}"


@cocotb.test()
async def test_tx_dlm(dut):
    await start(dut)
    mon = TxMon(dut)
    await setup(dut, 0x0102, 0x03, fcr=0x01)
    await apb_write(dut, THR, 0xFF)
    await ClockCycles(dut.PCLK, 4128 + 258 + 200)
    s = mon.s
    st = s.index(0)
    e1 = st + s[st:].index(1)
    assert e1 - st == 4128


@cocotb.test()
async def test_tx_break(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    mon = TxMon(dut)
    for lcr in (0x03, 0x0C):
        w, p, s_ = lcr_params(lcr)
        low = 16 * (w + 1 + p) + s_
        await apb_write(dut, LCR, lcr)
        await apb_write(dut, CTL, 0x01)
        await apb_write(dut, THR, 0xFF)
        await apb_write(dut, CTL, 0x05)
        await ClockCycles(dut.PCLK, 5)
        await chk(dut, CTL, 0x05)
        i0 = len(mon.s)
        await apb_write(dut, CTL, 0x00)
        await ClockCycles(dut.PCLK, 50)
        await chk(dut, TFL, 1, "break must not pop")
        await chk(dut, CTL, 0x00)
        dw = tx_frame_wave(0xFF, lcr)
        await ClockCycles(dut.PCLK, low + 32 + len(dw) + 30)
        s = mon.s[i0:]
        st = s.index(0)
        exp = [0] * low + [1] * 32 + dw
        assert s[st:st + len(exp)] == exp, f"break waveform mismatch lcr {hex(lcr)}"
        assert all(v == 1 for v in s[st + len(exp):])
        await chk(dut, TFL, 0)


@cocotb.test()
async def test_tx_bc_and_loop_pin(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    await apb_write(dut, LCR, 0x43)
    assert int(dut.txd_o.value) == 0
    await apb_write(dut, LCR, 0x03)
    assert int(dut.txd_o.value) == 1
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, LCR, 0x43)
    assert int(dut.txd_o.value) == 1
    await apb_write(dut, LCR, 0x03)
    await ClockCycles(dut.PCLK, 200)
    await apb_read(dut, LSR)
    while (await peek(dut, RFL)) != 0:
        await apb_read(dut, RBR)
    await apb_read(dut, LSR)
    mon = TxMon(dut)
    await apb_write(dut, THR, 0x9C)
    await ClockCycles(dut.PCLK, 200)
    assert all(v == 1 for v in mon.s)
    await chk(dut, RFL, 1)
    await chk(dut, LSR, 0x61)
    assert await apb_read(dut, RBR) == 0x9C


@cocotb.test()
async def test_tx_lcr_capture_and_htx(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    mon = TxMon(dut)
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, THR, 0x01)
    await apb_write(dut, THR, 0x0B)
    i0 = len(mon.s)
    await apb_write(dut, CTL, 0x00)
    await ClockCycles(dut.PCLK, 30)
    await apb_write(dut, LCR, 0x00)
    exp = tx_frame_wave(0x01, 0x03) + tx_frame_wave(0x0B, 0x00)
    await ClockCycles(dut.PCLK, len(exp) + 20)
    s = mon.s[i0:]
    st = s.index(0)
    assert s[st:st + len(exp)] == exp, "LCR capture mismatch"
    assert all(v == 1 for v in s[st + len(exp):])
    # HTX mid-frame does not stop frame, but blocks next
    await apb_write(dut, LCR, 0x03)
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, THR, 0x55)
    await apb_write(dut, THR, 0x66)
    i0 = len(mon.s)
    await apb_write(dut, CTL, 0x00)
    await ClockCycles(dut.PCLK, 30)
    await apb_write(dut, CTL, 0x01)
    await ClockCycles(dut.PCLK, 250)
    s = mon.s[i0:]
    st = s.index(0)
    w1 = tx_frame_wave(0x55, 0x03)
    assert s[st:st + 160] == w1
    assert all(v == 1 for v in s[st + 160:])
    await chk(dut, TFL, 1)
    await chk(dut, LSR, 0x00)
    i0 = len(mon.s)
    await apb_write(dut, CTL, 0x00)
    await ClockCycles(dut.PCLK, 200)
    s = mon.s[i0:]
    st = s.index(0)
    assert s[st:st + 160] == tx_frame_wave(0x66, 0x03)
    await chk(dut, LSR, 0x60)


@cocotb.test()
async def test_tx_fifo(dut):
    await start(dut)
    await setup(dut, 1, 0x03)
    mon = TxMon(dut)
    # FIFOE=0: capacity 1, replacement
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, THR, 0x11)
    await apb_write(dut, THR, 0x22)
    await chk(dut, TFL, 1)
    i0 = len(mon.s)
    await apb_write(dut, CTL, 0x00)
    await ClockCycles(dut.PCLK, 250)
    s = mon.s[i0:]
    st = s.index(0)
    assert s[st:st + 160] == tx_frame_wave(0x22, 0x03)
    assert all(v == 1 for v in s[st + 160:])
    # FIFOE=1: 16 entries
    await apb_write(dut, FCR, 0x01)
    await apb_write(dut, CTL, 0x01)
    vals = [(i * 37 + 5) & 0xFF for i in range(17)]
    for v in vals:
        await apb_write(dut, THR, v)
    await chk(dut, TFL, 16)
    i0 = len(mon.s)
    await apb_write(dut, CTL, 0x00)
    await ClockCycles(dut.PCLK, 16 * 160 + 40)
    s = mon.s[i0:]
    st = s.index(0)
    exp = []
    for v in vals[:16]:
        exp += tx_frame_wave(v, 0x03)
    assert s[st:st + len(exp)] == exp, "16-entry FIFO transmit mismatch"
    assert all(v == 1 for v in s[st + len(exp):])
    await chk(dut, TFL, 0)
    # TXCLR
    await apb_write(dut, CTL, 0x01)
    for v in (1, 2, 3):
        await apb_write(dut, THR, v)
    await chk(dut, TFL, 3)
    await apb_write(dut, FCR, 0x05)
    await chk(dut, TFL, 0)
    # FIFOE change empties
    await apb_write(dut, THR, 4)
    await apb_write(dut, THR, 5)
    await chk(dut, TFL, 2)
    await apb_write(dut, FCR, 0x00)
    await chk(dut, TFL, 0)
    await apb_write(dut, THR, 6)
    await chk(dut, TFL, 1)
    await apb_write(dut, FCR, 0x06)
    await chk(dut, TFL, 1)
    await apb_write(dut, FCR, 0x01)
    await chk(dut, TFL, 0)
    await apb_write(dut, THR, 7)
    await apb_write(dut, FCR, 0x03)
    await chk(dut, TFL, 1)


@cocotb.test()
async def test_loopback_roundtrip(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    await apb_write(dut, MCR, 0x10)
    rng = random.Random(7)
    for lcr in CONFIGS:
        await apb_write(dut, LCR, lcr)
        w = 5 + (lcr & 3)
        vals = [rng.randrange(256) for _ in range(2)]
        for v in vals:
            await apb_write(dut, THR, v)
        await wait_for(dut, LSR, lambda x: x & 0x40, 1000, "TEMT")
        await chk(dut, RFL, 2, f"lcr {hex(lcr)}")
        await chk(dut, LSR, 0x61, f"lcr {hex(lcr)}")
        for v in vals:
            got = await apb_read(dut, RBR)
            assert got == v & ((1 << w) - 1), f"lcr {hex(lcr)} got {hex(got)} exp {hex(v)}"
        await chk(dut, LSR, 0x60)


@cocotb.test()
async def test_rx_basic(dut):
    await start(dut)
    await setup(dut, 1, 0x03)
    await drive(dut, to_wave(rx_bits(0x5A, 8)))
    await chk(dut, LSR, 0x61)
    await chk(dut, RFL, 1)
    await chk(dut, RBR, 0x5A)
    await chk(dut, USR, 0x10)
    await chk(dut, IIR, 0x01)
    assert await apb_read(dut, RBR) == 0x5A
    await chk(dut, LSR, 0x60)
    await chk(dut, RFL, 0)
    await chk(dut, RBR, 0)
    assert await apb_read(dut, RBR) == 0
    await chk(dut, RFL, 0)
    # read at 0 with DLAB=1 does not pop
    await drive(dut, to_wave(rx_bits(0xC3, 8)))
    await apb_write(dut, LCR, 0x83)
    assert await apb_read(dut, 0x00) == 0x01
    await apb_write(dut, LCR, 0x03)
    await chk(dut, RFL, 1)
    assert await apb_read(dut, RBR) == 0xC3
    for lcr, data in [(0x00, 0x15), (0x01, 0x2A), (0x02, 0x5B), (0x04, 0x0E), (0x06, 0x71)]:
        await apb_write(dut, LCR, lcr)
        w = 5 + (lcr & 3)
        await drive(dut, to_wave(rx_bits(data, w)))
        assert await apb_read(dut, RBR) == data, f"lcr {hex(lcr)}"
        await chk(dut, LSR, 0x60)
    # busy during reception
    await apb_write(dut, LCR, 0x03)
    task = cocotb.start_soon(drive(dut, to_wave(rx_bits(0x00, 8))))
    await ClockCycles(dut.PCLK, 40)
    v = await peek(dut, USR)
    assert v & 0x1F == 0x05, hex(v)
    await task
    await chk(dut, LSR, 0x61)
    assert await apb_read(dut, RBR) == 0x00


@cocotb.test()
async def test_rx_lcr_capture(dut):
    await start(dut)
    await setup(dut, 1, 0x03)
    task = cocotb.start_soon(drive(dut, to_wave(rx_bits(0xA5, 8))))
    await ClockCycles(dut.PCLK, 40)
    await apb_write(dut, LCR, 0x00)
    await task
    await chk(dut, LSR, 0x61)
    assert await apb_read(dut, RBR) == 0xA5


@cocotb.test()
async def test_rx_errors(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    rng = random.Random(3)
    for lcr in [0x0B, 0x1B, 0x2B, 0x3B, 0x1A, 0x08, 0x19]:
        w = 5 + (lcr & 3)
        data = rng.randrange(1, 1 << w)
        good = par_bit(data, w, lcr)
        await apb_write(dut, LCR, lcr)
        await drive(dut, to_wave(rx_bits(data, w, good)))
        await chk(dut, LSR, 0x61, f"good parity lcr {hex(lcr)}")
        assert await apb_read(dut, RBR) == data
        await drive(dut, to_wave(rx_bits(data, w, 1 - good)))
        await chk(dut, LSR, 0xE5, f"bad parity lcr {hex(lcr)}")
        assert await apb_read(dut, LSR) == 0xE5
        await chk(dut, LSR, 0xE1)
        assert await apb_read(dut, RBR) == data
        await chk(dut, LSR, 0x60)
    # framing error with resynchronization
    await apb_write(dut, LCR, 0x03)
    bits = [0] + dbits(0x55, 8) + [0] + dbits(0xA3, 8) + [1]
    await drive(dut, to_wave(bits))
    await chk(dut, RFL, 2)
    await chk(dut, LSR, 0xE9)
    assert await apb_read(dut, RBR) == 0x55
    await chk(dut, LSR, 0x69)
    assert await apb_read(dut, LSR) == 0x69
    await chk(dut, LSR, 0x61)
    assert await apb_read(dut, RBR) == 0xA3
    await chk(dut, USR, 0x10)
    # FE + PE but not BI (parity bit 1)
    await apb_write(dut, LCR, 0x1B)
    bits = [0] + [0] * 8 + [1] + [0] + dbits(0x81, 8) + [0] + [1]
    await drive(dut, to_wave(bits))
    await chk(dut, RFL, 2)
    await chk(dut, LSR, 0xED)
    assert await apb_read(dut, RBR) == 0x00
    await chk(dut, LSR, 0x6D)
    assert await apb_read(dut, LSR) == 0x6D
    await chk(dut, LSR, 0x61)
    assert await apb_read(dut, RBR) == 0x81
    # break 8N1
    await apb_write(dut, LCR, 0x03)
    task = cocotb.start_soon(drive(dut, [0] * 200))
    await ClockCycles(dut.PCLK, 180)
    v = await peek(dut, USR)
    assert v & 0x1F == 0x09, hex(v)
    await task
    await ClockCycles(dut.PCLK, 5)
    v = await peek(dut, USR)
    assert v & 0x1F == 0x10, hex(v)
    await chk(dut, RFL, 1)
    await chk(dut, LSR, 0xF9)
    assert await apb_read(dut, RBR) == 0x00
    assert await apb_read(dut, LSR) == 0x78
    await chk(dut, LSR, 0x60)
    # break with parity
    await apb_write(dut, LCR, 0x1B)
    await drive(dut, [0] * (16 * 11 + 30))
    await chk(dut, RFL, 1)
    await chk(dut, LSR, 0xF9)
    assert await apb_read(dut, RBR) == 0x00
    assert await apb_read(dut, LSR) == 0x78
    # FIFOE=0: RXFE is 0
    await apb_write(dut, FCR, 0x00)
    await apb_write(dut, LCR, 0x0B)
    await drive(dut, to_wave(rx_bits(0x33, 8, 0)))
    await chk(dut, LSR, 0x65)
    assert await apb_read(dut, RBR) == 0x33


@cocotb.test()
async def test_rx_noise_majority(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    cases = [
        ([(1, 8)], 0x0F, 1),
        ([(5, 7), (5, 8)], 0x1F, 1),
        ([(3, 6), (3, 10)], 0x0F, 0),
        ([(9, 9)], 0x0F, 1),
        ([(0, 7)], 0x0F, 1),
        ([(8, 8), (8, 9)], 0x8F, 1),
        ([(2, 9)], 0x0F, 1),
        ([(4, 7)], 0x0F, 1),
        ([(7, 7), (7, 8), (7, 9)], 0x4F, 0),
        ([(6, 5), (6, 11), (6, 12)], 0x0F, 0),
        ([], 0x0F, 0),
    ]
    for glitches, exp_data, exp_ne in cases:
        wave = to_wave(rx_bits(0x0F, 8))
        for k, j in glitches:
            wave[16 * k + j] ^= 1
        await drive(dut, wave)
        await chk(dut, RFL, 1, f"case {glitches}")
        usr = await apb_read(dut, USR)
        assert usr == 0x10 | (exp_ne << 7), f"case {glitches} usr {hex(usr)}"
        await chk(dut, LSR, 0x61, f"case {glitches}")
        got = await apb_read(dut, RBR)
        assert got == exp_data, f"case {glitches} data {hex(got)}"
        await chk(dut, USR, 0x10)
    for nz in (5, 7, 8):
        await drive(dut, [0] * nz + [1] * 200)
        await chk(dut, RFL, 0, f"false start {nz}")
        await chk(dut, USR, 0x10)
        await chk(dut, LSR, 0x60)
    await drive(dut, [0] * 9 + [1] * 200)
    await chk(dut, RFL, 1)
    assert await apb_read(dut, USR) == 0x90
    assert await apb_read(dut, RBR) == 0xFF


@cocotb.test()
async def test_rx_overrun(dut):
    await start(dut)
    await setup(dut, 1, 0x03)
    await drive(dut, to_wave(rx_bits(0x11, 8)) + to_wave(rx_bits(0x22, 8)))
    await chk(dut, LSR, 0x63)
    await chk(dut, RFL, 1)
    await apb_setup_only(dut, LSR, 0)
    await apb_write(dut, LSR, 0x00)
    await apb_nosel(dut, LSR, 0)
    await chk(dut, LSR, 0x63)
    assert await apb_read(dut, LSR) == 0x63
    await chk(dut, LSR, 0x61)
    assert await apb_read(dut, RBR) == 0x22
    await chk(dut, LSR, 0x60)
    # FIFO mode
    await apb_write(dut, FCR, 0x01)
    vals = [(i * 37 + 5) & 0xFF for i in range(17)]
    wave = []
    for v in vals[:16]:
        wave += to_wave(rx_bits(v, 8))
    await drive(dut, wave)
    await chk(dut, RFL, 16)
    await chk(dut, LSR, 0x61)
    await drive(dut, to_wave(rx_bits(vals[16], 8)))
    await chk(dut, RFL, 16)
    await chk(dut, LSR, 0x63)
    for v in vals[:16]:
        assert await apb_read(dut, RBR) == v
    await chk(dut, LSR, 0x62)
    assert await apb_read(dut, LSR) == 0x62
    await chk(dut, LSR, 0x60)


@cocotb.test()
async def test_lsr_sticky_head(dut):
    await start(dut)
    await setup(dut, 1, 0x1A, fcr=0x01)

    def frame(d, bad):
        pb = par_bit(d, 7, 0x1A)
        return to_wave(rx_bits(d, 7, (1 - pb) if bad else pb))

    await drive(dut, frame(0x11, True) + frame(0x22, True) + frame(0x33, False))
    await chk(dut, RFL, 3)
    await chk(dut, LSR, 0xE5)
    await apb_setup_only(dut, LSR, 0)
    await apb_write(dut, LSR, 0)
    await apb_nosel(dut, LSR, 0)
    await chk(dut, LSR, 0xE5)
    assert await apb_read(dut, LSR) == 0xE5
    await chk(dut, LSR, 0xE1)
    assert await apb_read(dut, RBR) == 0x11
    await chk(dut, LSR, 0xE5)
    assert await apb_read(dut, LSR) == 0xE5
    await chk(dut, LSR, 0xE1)
    assert await apb_read(dut, RBR) == 0x22
    await chk(dut, LSR, 0x61)
    assert await apb_read(dut, RBR) == 0x33
    await chk(dut, LSR, 0x60)


@cocotb.test()
async def test_timeout(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x41)
    await apb_write(dut, IER, 0x01)
    task = cocotb.start_soon(drive(dut, to_wave(rx_bits(0x33, 8))))
    t0 = await wait_for(dut, RFL, lambda v: v == 1, 400, "RFL=1")
    t1 = await wait_for(dut, USR, lambda v: (v >> 5) & 1, 1000, "TOUT")
    assert cyc(t1, t0) == 641, cyc(t1, t0)
    await task
    await chk(dut, IIR, 0xCC)
    dut._log.info("DBG t=%s IRQ=%s iid=%s tout=%s ier=%s PRDATA=%s PRESETn=%s" % (get_sim_time('ns'), dut.IRQ.value, dut.iid.value, dut.tout.value, dut.ier.value, dut.PRDATA.value, dut.PRESETn.value))
    for k in range(3):
        await RisingEdge(dut.PCLK); await ReadOnly()
        dut._log.info("DBG after edge %d t=%s IRQ=%s iid=%s" % (k, get_sim_time('ns'), dut.IRQ.value, dut.iid.value))
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    assert await apb_read(dut, RBR) == 0x33
    v = await peek(dut, USR)
    assert v & 0x20 == 0
    await chk(dut, IIR, 0xC1)
    # RTO=1, LCR changed after push
    await apb_write(dut, RTO, 1)
    task = cocotb.start_soon(drive(dut, to_wave(rx_bits(0x44, 8))))
    t0 = await wait_for(dut, RFL, lambda v: v == 1, 400, "RFL=1")
    await apb_write(dut, LCR, 0x1E)
    t1 = await wait_for(dut, USR, lambda v: (v >> 5) & 1, 400, "TOUT")
    assert cyc(t1, t0) == 177, cyc(t1, t0)
    await task
    assert await apb_read(dut, RBR) == 0x44
    # RTO=0: never times out
    await apb_write(dut, LCR, 0x03)
    await apb_write(dut, RTO, 0)
    await drive(dut, to_wave(rx_bits(0x55, 8)))
    await ClockCycles(dut.PCLK, 900)
    v = await peek(dut, USR)
    assert v & 0x20 == 0
    await chk(dut, IIR, 0xC1)
    await apb_write(dut, RTO, 2)
    await ClockCycles(dut.PCLK, 300)
    v = await peek(dut, USR)
    assert v & 0x20 == 0
    await ClockCycles(dut.PCLK, 40)
    v = await peek(dut, USR)
    assert v & 0x20 == 0x20
    await chk(dut, IIR, 0xCC)
    await drive(dut, to_wave(rx_bits(0x66, 8)))
    await chk(dut, RFL, 2)
    v = await peek(dut, USR)
    assert v & 0x20 == 0x20
    await apb_write(dut, RTO, 0)
    v = await peek(dut, USR)
    assert v & 0x20 == 0x20
    await apb_write(dut, LCR, 0x00)
    v = await peek(dut, USR)
    assert v & 0x20 == 0x20
    await apb_write(dut, LCR, 0x03)
    await apb_write(dut, FCR, 0x43)
    await chk(dut, RFL, 0)
    v = await peek(dut, USR)
    assert v & 0x20 == 0
    await chk(dut, IIR, 0xC1)
    # FIFOE=0: no timeout
    await apb_write(dut, FCR, 0x00)
    await apb_write(dut, RTO, 1)
    await drive(dut, to_wave(rx_bits(0x77, 8)))
    await ClockCycles(dut.PCLK, 400)
    v = await peek(dut, USR)
    assert v & 0x20 == 0
    await chk(dut, IIR, 0x04)
    assert await apb_read(dut, RBR) == 0x77
    # D=2: timer counts baud ticks only
    await apb_write(dut, FCR, 0x01)
    await setup(dut, 2, 0x03)
    task = cocotb.start_soon(drive(dut, to_wave(rx_bits(0x12, 8), 32)))
    t0 = await wait_for(dut, RFL, lambda v: v == 1, 700, "RFL=1")
    t1 = await wait_for(dut, USR, lambda v: (v >> 5) & 1, 800, "TOUT")
    n = cyc(t1, t0)
    assert 318 <= n <= 323, n
    await task


@cocotb.test()
async def test_rda_trigger(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    await apb_write(dut, MCR, 0x10)
    await apb_write(dut, IER, 0x01)
    for fcrv, lvl in [(0x01, 1), (0x41, 4), (0x81, 8), (0xC1, 14)]:
        await apb_write(dut, FCR, fcrv | 0x02)
        await chk(dut, RFL, 0)
        for i in range(lvl - 1):
            await apb_write(dut, THR, i + 1)
        if lvl > 1:
            await wait_for(dut, RFL, lambda v, n=lvl - 1: v == n, 3000, "RFL")
        await chk(dut, IIR, 0xC1, f"level {lvl} below")
        await apb_write(dut, THR, 0xAA)
        await wait_for(dut, RFL, lambda v, n=lvl: v == n, 400, "RFL")
        await chk(dut, IIR, 0xC4, f"level {lvl} reached")
        await wait_for(dut, LSR, lambda v: v & 0x40, 400, "TEMT")
    await apb_write(dut, FCR, 0x00)
    await chk(dut, RFL, 0)
    await chk(dut, IIR, 0x01)
    await apb_write(dut, THR, 0x5)
    await wait_for(dut, RFL, lambda v: v == 1, 400, "RFL")
    await chk(dut, IIR, 0x04)


@cocotb.test()
async def test_thre_interrupt(dut):
    await start(dut)
    await setup(dut, 1, 0x03)
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, IER, 0x02)
    dut.PADDR.value = IIR
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x02
    assert int(dut.IRQ.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    v = await apb_read(dut, IIR)
    assert v == 0x02
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x01
    assert int(dut.IRQ.value) == 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, IER, 0x02)
    await chk(dut, IIR, 0x02)
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, THR, 0x41)
    await chk(dut, IIR, 0x01)
    await apb_write(dut, IER, 0x02)
    await chk(dut, IIR, 0x01)
    await apb_write(dut, CTL, 0x00)
    await ClockCycles(dut.PCLK, 5)
    await chk(dut, IIR, 0x02)
    assert int(dut.IRQ.value) == 1
    await wait_for(dut, LSR, lambda v: v & 0x40, 400, "TEMT")
    # IIR read showing another interrupt does not clear THRE
    await apb_write(dut, IER, 0x06)
    await drive(dut, to_wave(rx_bits(0x11, 8)) + to_wave(rx_bits(0x22, 8)))
    await chk(dut, IIR, 0x06)
    assert await apb_read(dut, IIR) == 0x06
    assert await apb_read(dut, LSR) == 0x63
    await chk(dut, IIR, 0x02)
    assert await apb_read(dut, IIR) == 0x02
    await chk(dut, IIR, 0x01)
    assert await apb_read(dut, RBR) == 0x22
    # FCR emptying sets flag only if TX FIFO was not empty
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, THR, 0x10)
    await chk(dut, IIR, 0x01)
    await apb_write(dut, FCR, 0x01)
    await chk(dut, TFL, 0)
    await chk(dut, IIR, 0xC2)
    assert await apb_read(dut, IIR) == 0xC2
    await chk(dut, IIR, 0xC1)
    await apb_write(dut, FCR, 0x05)
    await chk(dut, IIR, 0xC1)
    await apb_write(dut, THR, 0x20)
    await apb_write(dut, FCR, 0x05)
    await chk(dut, IIR, 0xC2)


@cocotb.test()
async def test_ptime(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    await apb_write(dut, CTL, 0x01)
    for fcrv, tet in [(0x01, 0), (0x11, 2), (0x21, 4), (0x31, 8)]:
        await apb_write(dut, FCR, fcrv | 0x04)
        await apb_write(dut, IER, 0x82)
        for k in range(12):
            await chk(dut, IIR, 0xC2 if k <= tet else 0xC1, f"tet {tet} k {k}")
            await chk(dut, LSR, 0x40 if k == 0 else 0x00, f"tet {tet} k {k}")
            await apb_write(dut, THR, k)
        await chk(dut, TFL, 12)
    for k in range(4):
        await apb_write(dut, THR, k)
    await chk(dut, TFL, 16)
    await chk(dut, LSR, 0x20)
    await apb_write(dut, THR, 0x99)
    await chk(dut, TFL, 16)
    await chk(dut, LSR, 0x20)
    await apb_write(dut, IER, 0x02)
    await chk(dut, LSR, 0x00)
    await chk(dut, IIR, 0xC1)
    await apb_write(dut, IER, 0x82)
    await chk(dut, LSR, 0x20)
    await apb_write(dut, FCR, 0x30)
    await chk(dut, TFL, 0)
    await chk(dut, LSR, 0x60)
    await chk(dut, IIR, 0x02)


@cocotb.test()
async def test_interrupt_priority(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    await apb_write(dut, CTL, 0x03)
    await apb_write(dut, THR, 0x55)
    await apb_write(dut, LCR, 0x1F)
    await chk(dut, LCR, 0x03)
    await chk(dut, IIR, 0xC7)
    v = await peek(dut, USR)
    assert v & 0x40
    await apb_write(dut, IER, 0x08)
    await apb_write(dut, MCR, 0x11)
    await apb_write(dut, MCR, 0x00)
    await chk(dut, MSR, 0x02)
    await chk(dut, IIR, 0xC0)
    await apb_write(dut, IER, 0x0A)
    await chk(dut, IIR, 0xC0)
    await apb_write(dut, FCR, 0xC5)
    await chk(dut, TFL, 0)
    await chk(dut, IIR, 0xC2)
    await apb_write(dut, IER, 0x0B)
    await drive(dut, to_wave(rx_bits(0x61, 8)))
    await chk(dut, IIR, 0xC2)
    await wait_for(dut, USR, lambda v: (v >> 5) & 1, 1200, "TOUT")
    await chk(dut, IIR, 0xCC)
    await apb_write(dut, FCR, 0x01)
    await chk(dut, IIR, 0xC4)
    await apb_write(dut, IER, 0x0F)
    await chk(dut, IIR, 0xC4)
    await drive(dut, [0] * 190)
    await chk(dut, RFL, 2)
    await chk(dut, IIR, 0xC4)
    assert await apb_read(dut, RBR) == 0x61
    await chk(dut, IIR, 0xC6)
    await chk(dut, LSR, 0xF9)
    assert await apb_read(dut, LSR) == 0xF9
    await chk(dut, IIR, 0xC4)
    assert await apb_read(dut, RBR) == 0x00
    await chk(dut, IIR, 0xC2)
    assert await apb_read(dut, IIR) == 0xC2
    await chk(dut, IIR, 0xC0)
    assert await apb_read(dut, MSR) == 0x02
    await chk(dut, IIR, 0xC7)
    v = await apb_read(dut, USR)
    assert v & 0x40
    await chk(dut, IIR, 0xC1)
    await ClockCycles(dut.PCLK, 2)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_msr(dut):
    await start(dut)
    await apb_write(dut, MCR, 0x10)
    await chk(dut, MSR, 0x00)
    await apb_write(dut, MCR, 0x1F)
    await chk(dut, MSR, 0xFB)
    await apb_setup_only(dut, MSR, 0)
    await apb_write(dut, MSR, 0x00)
    await apb_nosel(dut, MSR, 0)
    await chk(dut, MSR, 0xFB)
    assert await apb_read(dut, MSR) == 0xFB
    await chk(dut, MSR, 0xF0)
    await apb_write(dut, MCR, 0x1B)
    await chk(dut, MSR, 0xB4)
    assert await apb_read(dut, MSR) == 0xB4
    await chk(dut, MSR, 0xB0)
    await apb_write(dut, MCR, 0x1F)
    await chk(dut, MSR, 0xF0)
    await apb_write(dut, MCR, 0x0F)
    await chk(dut, MSR, 0x0F)
    await chk(dut, MCR, 0x0F)
    assert await apb_read(dut, MSR) == 0x0F
    await chk(dut, MSR, 0x00)
    for bit, msrbit, delta in [(0x01, 0x20, 0x02), (0x02, 0x10, 0x01),
                               (0x04, 0x40, 0x00), (0x08, 0x80, 0x08)]:
        await apb_write(dut, MCR, 0x10)
        await apb_read(dut, MSR)
        await chk(dut, MSR, 0x00)
        await apb_write(dut, MCR, 0x10 | bit)
        await chk(dut, MSR, msrbit | delta, f"mcr bit {bit}")
        await apb_write(dut, MCR, 0x10)
        await chk(dut, MSR, delta | (0x04 if bit == 0x04 else 0), f"mcr bit {bit} off")
    await chk(dut, IIR, 0x01)
    await apb_write(dut, IER, 0x08)
    await chk(dut, IIR, 0x00)
    assert int(dut.IRQ.value) == 1
    await apb_read(dut, MSR)
    await chk(dut, IIR, 0x01)
    await ClockCycles(dut.PCLK, 2)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_lcr_protection(dut):
    await start(dut)
    await setup(dut, 1, 0x03)
    await apb_write(dut, CTL, 0x02)
    await apb_write(dut, LCR, 0x07)
    await chk(dut, LCR, 0x07)
    await apb_write(dut, LCR, 0x03)
    await apb_write(dut, DLF, 0x03)
    await chk(dut, DLF, 0x03)
    await apb_write(dut, DLF, 0x00)
    await chk(dut, USR, 0x10)
    await apb_write(dut, CTL, 0x03)
    await apb_write(dut, THR, 0x41)
    await chk(dut, USR, 0x11)
    await apb_write(dut, LCR, 0x1F)
    await chk(dut, LCR, 0x03)
    await chk(dut, USR, 0x51)
    await chk(dut, IIR, 0x07)
    assert int(dut.IRQ.value) == 1
    assert await apb_read(dut, USR) == 0x51
    await chk(dut, USR, 0x11)
    await chk(dut, IIR, 0x01)
    await apb_write(dut, DLF, 0x05)
    await chk(dut, DLF, 0x00)
    await chk(dut, USR, 0x51)
    await apb_read(dut, USR)
    await chk(dut, USR, 0x11)
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, LCR, 0x83)
    await chk(dut, LCR, 0x83)
    await chk(dut, USR, 0x11)
    await apb_write(dut, CTL, 0x03)
    await apb_write(dut, DLL, 0x09)
    await apb_write(dut, DLM, 0x07)
    await chk(dut, DLL, 0x01)
    await chk(dut, DLM, 0x00)
    await chk(dut, TFL, 1)
    v = await peek(dut, USR)
    assert v & 0x40
    await apb_write(dut, CTL, 0x01)
    await apb_write(dut, LCR, 0x03)
    await chk(dut, LCR, 0x03)
    await apb_read(dut, USR)
    await apb_write(dut, CTL, 0x03)
    await apb_write(dut, IER, 0x01)
    await chk(dut, IER, 0x01)
    await apb_write(dut, ADR, 0x5A)
    await chk(dut, ADR, 0x5A)
    await apb_write(dut, SCR, 0x3C)
    await chk(dut, SCR, 0x3C)
    await chk(dut, USR, 0x11)
    await apb_write(dut, CTL, 0x02)
    await wait_for(dut, LSR, lambda v: v & 0x40, 400, "TEMT")
    await apb_write(dut, LCR, 0x07)
    await chk(dut, LCR, 0x07)
    v = await peek(dut, USR)
    assert v & 0x40 == 0
    task = cocotb.start_soon(drive(dut, to_wave(rx_bits(0x3C, 8))))
    await ClockCycles(dut.PCLK, 40)
    await apb_write(dut, LCR, 0x03)
    await chk(dut, LCR, 0x07)
    v = await peek(dut, USR)
    assert v & 0x40
    await task
    await apb_write(dut, LCR, 0x03)
    await chk(dut, LCR, 0x03)
    assert await apb_read(dut, RBR) == 0x3C


@cocotb.test()
async def test_glitch_filter(dut):
    await start(dut)

    async def delay():
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PADDR.value = USR
        dut.rxd_i.value = 0
        n = 0
        for _ in range(40):
            await RisingEdge(dut.PCLK)
            n += 1
            await ReadOnly()
            if not (int(dut.PRDATA.value) >> 4) & 1:
                break
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = 1
        await ClockCycles(dut.PCLK, 40)
        return n

    async def lows(seq, ncyc=45):
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PADDR.value = USR
        samples = []

        async def mon():
            for _ in range(ncyc):
                await RisingEdge(dut.PCLK)
                await ReadOnly()
                samples.append((int(dut.PRDATA.value) >> 4) & 1)

        t = cocotb.start_soon(mon())
        for v in seq:
            await FallingEdge(dut.PCLK)
            dut.rxd_i.value = v
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = 1
        await t
        return samples.count(0)

    assert await delay() == 2
    for g in (1, 2, 5, 15):
        await apb_write(dut, GLF, g)
        d = await delay()
        assert d == g + 2, f"GLF {g} delay {d}"
    await apb_write(dut, GLF, 0)
    assert await lows([0]) == 1
    assert await lows([0] * 3) == 3
    await apb_write(dut, GLF, 4)
    assert await lows([0] * 3) == 0
    assert await lows([0] * 4) == 4
    assert await lows([0] * 6) == 6
    assert await lows([0, 0, 0, 1, 0, 0, 0]) == 0
    await apb_write(dut, GLF, 1)
    assert await lows([0]) == 1
    # receive through filter
    await apb_write(dut, GLF, 3)
    await setup(dut, 1, 0x03)
    wave = to_wave(rx_bits(0x6B, 8))
    wave[16 * 2 + 4] ^= 1
    wave[16 * 2 + 5] ^= 1
    await drive(dut, wave)
    await chk(dut, LSR, 0x61)
    assert await apb_read(dut, USR) == 0x10
    assert await apb_read(dut, RBR) == 0x6B


@cocotb.test()
async def test_loopback_break_rxin(dut):
    await start(dut)
    await setup(dut, 1, 0x03, fcr=0x01)
    await apb_write(dut, MCR, 0x10)
    await chk(dut, USR, 0x10)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 5)
    await chk(dut, USR, 0x10)
    await apb_write(dut, LCR, 0x43)
    assert int(dut.txd_o.value) == 1
    v = await peek(dut, USR)
    assert v & 0x10 == 0
    await ClockCycles(dut.PCLK, 200)
    v = await peek(dut, USR)
    assert v & 0x0F == 0x09, hex(v)
    await apb_write(dut, LCR, 0x03)
    await ClockCycles(dut.PCLK, 30)
    v = await peek(dut, USR)
    assert v & 0x1F == 0x10
    await chk(dut, RFL, 1)
    await chk(dut, LSR, 0xF9)
    assert await apb_read(dut, RBR) == 0
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 5)
    await apb_write(dut, MCR, 0x00)
    await ClockCycles(dut.PCLK, 200)
    await chk(dut, RFL, 0)


@cocotb.test()
async def test_address_detect(dut):
    await start(dut)
    await setup(dut, 1, 0x2B, fcr=0x01)
    await apb_write(dut, ADR, 0x42)
    await apb_write(dut, CTL, 0x08)

    async def rx(data, par):
        await drive(dut, to_wave(rx_bits(data, 8, par)))

    await rx(0x10, 0)
    await chk(dut, RFL, 0)
    v = await peek(dut, USR)
    assert v & 0x100 == 0
    await rx(0x42, 1)
    await chk(dut, RFL, 1)
    v = await peek(dut, USR)
    assert v & 0x100
    await rx(0x55, 0)
    await chk(dut, RFL, 2)
    await apb_write(dut, CTL, 0x00)
    await apb_write(dut, CTL, 0x08)
    await apb_write(dut, ADR, 0x43)
    v = await peek(dut, USR)
    assert v & 0x100
    await rx(0x42, 1)
    await chk(dut, RFL, 2)
    v = await peek(dut, USR)
    assert v & 0x100 == 0
    await rx(0x66, 0)
    await chk(dut, RFL, 2)
    await rx(0x43, 1)
    await chk(dut, RFL, 3)
    v = await peek(dut, USR)
    assert v & 0x100
    v = await peek(dut, LSR)
    assert v & 0x9E == 0, hex(v)
    await apb_write(dut, CTL, 0x00)
    await rx(0x77, 0)
    await chk(dut, RFL, 4)
    v = await peek(dut, LSR)
    assert v & 0x84 == 0x80, hex(v)
    await rx(0x12, 1)
    await chk(dut, RFL, 5)
    v = await peek(dut, USR)
    assert v & 0x100
    for exp in (0x42, 0x55, 0x43):
        assert await apb_read(dut, RBR) == exp
    v = await peek(dut, LSR)
    assert v & 0x04
    assert await apb_read(dut, RBR) == 0x77
    assert await apb_read(dut, RBR) == 0x12
    # 8-bit compare and P=0 frames
    await apb_write(dut, ADR, 0xC3)
    await apb_write(dut, CTL, 0x08)
    await rx(0x43, 1)
    await chk(dut, RFL, 0)
    v = await peek(dut, USR)
    assert v & 0x100 == 0
    await apb_write(dut, LCR, 0x03)
    await drive(dut, to_wave(rx_bits(0x42, 8)))
    await chk(dut, RFL, 0)
    await apb_write(dut, LCR, 0x2B)
    await rx(0xC3, 1)
    await chk(dut, RFL, 1)
    await apb_write(dut, LCR, 0x03)
    await drive(dut, to_wave(rx_bits(0x24, 8)))
    await chk(dut, RFL, 2)
    assert await apb_read(dut, RBR) == 0xC3
    assert await apb_read(dut, RBR) == 0x24
