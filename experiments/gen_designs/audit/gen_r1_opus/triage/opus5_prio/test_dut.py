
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
from cocotb.utils import get_sim_time

CLK_NS = 10

A_RBR = 0x00
A_THR = 0x00
A_IER = 0x04
A_IIR = 0x08
A_FCR = 0x08
A_LCR = 0x0C
A_MCR = 0x10
A_LSR = 0x14
A_MSR = 0x18
A_SCR = 0x1C
A_TFL = 0x20
A_RFL = 0x24
A_GLF = 0x28
A_RTO = 0x2C
A_USR = 0x30
A_DLF = 0x34
A_CTL = 0x38
A_ADR = 0x3C

PAR_MODES = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (1, 0, 1), (1, 1, 1)]

RESET_VALS = [
    (0x00, 0x00), (0x04, 0x00), (0x08, 0x01), (0x0C, 0x00), (0x10, 0x00),
    (0x14, 0x60), (0x18, 0x00), (0x1C, 0x00), (0x20, 0x00), (0x24, 0x00),
    (0x28, 0x00), (0x2C, 0x04), (0x30, 0x10), (0x34, 0x00), (0x38, 0x00),
    (0x3C, 0x00), (0x40, 0x00), (0x44, 0x00), (0x80, 0x00), (0x7FC, 0x00),
    (0xFFC, 0x00),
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
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def settle(dut, n):
    await ClockCycles(dut.PCLK, n)
    await FallingEdge(dut.PCLK)


async def expect(dut, addr, exp, msg=""):
    v = await peek(dut, addr)
    assert v == exp, "peek " + hex(addr) + " got " + hex(v) + " exp " + hex(exp) + " " + msg


async def expect_rd(dut, addr, exp, msg=""):
    v = await apb_read(dut, addr)
    assert v == exp, "read " + hex(addr) + " got " + hex(v) + " exp " + hex(exp) + " " + msg


async def set_baud(dut, d, dlf=0, lcr=0x03):
    await apb_write(dut, A_LCR, 0x80 | lcr)
    await apb_write(dut, 0x00, d & 0xFF)
    await apb_write(dut, 0x04, (d >> 8) & 0xFF)
    await apb_write(dut, A_DLF, dlf)
    await apb_write(dut, A_LCR, lcr)


def start_sampler(dut, fn):
    st = {"vals": [], "run": True}

    async def loop():
        while st["run"]:
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            if st["run"]:
                st["vals"].append(fn())

    cocotb.start_soon(loop())
    return st


async def wait_cond(dut, addr, fn, maxc):
    dut.PADDR.value = addr
    for n in range(1, maxc + 1):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if fn(int(dut.PRDATA.value)):
            t = get_sim_time("ns")
            await FallingEdge(dut.PCLK)
            return n, t
    await FallingEdge(dut.PCLK)
    return None, None


async def drive_levels(dut, levels):
    for v in levels:
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = v


def wlen(lcr):
    return (lcr & 3) + 5


def stop_ticks(lcr):
    if not (lcr >> 2) & 1:
        return 16
    return 24 if (lcr & 3) == 0 else 32


def par_bit(data, lcr):
    w = wlen(lcr)
    d = data & ((1 << w) - 1)
    x = bin(d).count("1") & 1
    if (lcr >> 5) & 1:
        return 0 if (lcr >> 4) & 1 else 1
    return x if (lcr >> 4) & 1 else 1 - x


def tx_frame(data, lcr):
    w = wlen(lcr)
    lv = [0] * 16
    for k in range(w):
        lv += [(data >> k) & 1] * 16
    if (lcr >> 3) & 1:
        lv += [par_bit(data, lcr)] * 16
    lv += [1] * stop_ticks(lcr)
    return lv


def tx_break(lcr):
    w = wlen(lcr)
    p = (lcr >> 3) & 1
    return [0] * (16 * (w + 1 + p) + stop_ticks(lcr)) + [1] * 32


def rx_frame(data, w, par=None, stop=1, stop_len=16):
    lv = [0] * 16
    for k in range(w):
        lv += [(data >> k) & 1] * 16
    if par is not None:
        lv += [par] * 16
    lv += [stop] * stop_len
    return lv


def flip(lv, idx, ln=1):
    out = list(lv)
    for i in range(idx, idx + ln):
        out[i] = 1 - out[i]
    return out


def first_diff(a, b):
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            return i
    return -1


# ---------------------------------------------------------------------------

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
    await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    for a, e in RESET_VALS:
        await expect(dut, a, e, "in reset")
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await settle(dut, 3)
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    for a, e in RESET_VALS:
        await expect_rd(dut, a, e, "after reset")
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def test_register_rw(dut):
    await start(dut)
    await apb_write(dut, A_SCR, 0xA5)
    await expect_rd(dut, A_SCR, 0xA5)
    await apb_write(dut, A_SCR, 0x5A)
    await expect_rd(dut, A_SCR, 0x5A)
    await apb_write(dut, A_IER, 0xFF)
    await expect_rd(dut, A_IER, 0x8F)
    await apb_write(dut, A_IER, 0x70)
    await expect_rd(dut, A_IER, 0x00)
    await apb_write(dut, A_IER, 0x05)
    await apb_write(dut, A_MCR, 0xFF)
    await expect_rd(dut, A_MCR, 0x1F)
    await apb_write(dut, A_MCR, 0xE0)
    await expect_rd(dut, A_MCR, 0x00)
    await apb_write(dut, A_GLF, 0xFF)
    await expect_rd(dut, A_GLF, 0x0F)
    await apb_write(dut, A_GLF, 0xF3)
    await expect_rd(dut, A_GLF, 0x03)
    await apb_write(dut, A_GLF, 0x00)
    await apb_write(dut, A_RTO, 0xFF)
    await expect_rd(dut, A_RTO, 0x0F)
    await apb_write(dut, A_RTO, 0x26)
    await expect_rd(dut, A_RTO, 0x06)
    await apb_write(dut, A_RTO, 0x04)
    await apb_write(dut, A_DLF, 0xFA)
    await expect_rd(dut, A_DLF, 0x0A)
    await apb_write(dut, A_DLF, 0x00)
    await apb_write(dut, A_ADR, 0xC3)
    await expect_rd(dut, A_ADR, 0xC3)
    await apb_write(dut, A_LCR, 0x7F)
    await expect_rd(dut, A_LCR, 0x7F)
    await apb_write(dut, A_LCR, 0x00)
    await expect_rd(dut, A_LCR, 0x00)
    # DLAB
    await apb_write(dut, A_LCR, 0x80)
    await expect_rd(dut, A_LCR, 0x80)
    await apb_write(dut, 0x00, 0x12)
    await apb_write(dut, 0x04, 0x34)
    await expect_rd(dut, 0x00, 0x12)
    await expect_rd(dut, 0x04, 0x34)
    await expect(dut, A_TFL, 0)
    await apb_write(dut, A_LCR, 0x00)
    await expect_rd(dut, 0x04, 0x05)
    await expect_rd(dut, 0x00, 0x00)
    await apb_write(dut, A_LCR, 0x80)
    await expect_rd(dut, 0x00, 0x12)
    await expect_rd(dut, 0x04, 0x34)
    await apb_write(dut, 0x00, 0x00)
    await apb_write(dut, 0x04, 0x00)
    await apb_write(dut, A_LCR, 0x00)
    # aliases
    await apb_write(dut, 0x8000F01D, 0x77)
    await expect_rd(dut, 0x1E, 0x77)
    await expect_rd(dut, 0xABC0101F, 0x77)
    # unmapped
    for a in [0x40, 0x44, 0x48, 0x4C, 0x5C, 0x7C, 0x400, 0x404, 0x408, 0x40C,
              0x41C, 0x43C, 0x800, 0xFFC]:
        await apb_write(dut, a, 0xEE)
        await expect_rd(dut, a, 0x00, "unmapped")
    await expect(dut, A_SCR, 0x77)
    await expect(dut, A_LCR, 0x00)
    await expect(dut, A_IER, 0x05)
    await expect(dut, A_ADR, 0xC3)
    await expect(dut, A_TFL, 0)
    await expect(dut, A_MCR, 0)
    await expect(dut, A_IIR, 0x01)
    await expect(dut, A_GLF, 0)
    await expect(dut, A_DLF, 0)
    await expect(dut, A_RTO, 4)
    await expect(dut, A_CTL, 0)
    # read-only
    for a in [A_LSR, A_MSR, A_TFL, A_RFL, A_USR]:
        await apb_write(dut, a, 0xFF)
    await expect(dut, A_LSR, 0x60)
    await expect(dut, A_MSR, 0x00)
    await expect(dut, A_TFL, 0)
    await expect(dut, A_RFL, 0)
    await expect(dut, A_USR, 0x10)
    await expect(dut, A_SCR, 0x77)
    # incomplete transfers
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = A_SCR, 0x11
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 1, 1
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    await expect(dut, A_SCR, 0x77)
    await expect(dut, A_ADR, 0xC3)
    # FIFOE in IIR
    await apb_write(dut, A_FCR, 0x01)
    await expect_rd(dut, A_IIR, 0xC1)
    await apb_write(dut, A_FCR, 0x00)
    await expect_rd(dut, A_IIR, 0x01)
    # CTL / SBRK (D = 0, no ticks)
    await apb_write(dut, A_CTL, 0xFF)
    await expect_rd(dut, A_CTL, 0x0F)
    await apb_write(dut, A_CTL, 0x00)
    await expect_rd(dut, A_CTL, 0x04)
    await apb_write(dut, A_CTL, 0xF0)
    await expect_rd(dut, A_CTL, 0x04)
    await apb_write(dut, A_CTL, 0x0B)
    await expect_rd(dut, A_CTL, 0x0F)
    await apb_write(dut, A_CTL, 0x02)
    await expect_rd(dut, A_CTL, 0x06)


@cocotb.test()
async def test_tx_formats(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x07)
    rng = random.Random(11)
    for wls in range(4):
        for stb in (0, 1):
            for pen, eps, sp in PAR_MODES:
                lcr = wls | (stb << 2) | (pen << 3) | (eps << 4) | (sp << 5)
                await apb_write(dut, A_LCR, lcr)
                d1 = rng.randrange(256)
                d2 = rng.randrange(256)
                st = start_sampler(dut, lambda: int(dut.txd_o.value))
                await apb_write(dut, A_THR, d1)
                n1 = len(st["vals"])
                await apb_write(dut, A_THR, d2)
                exp = tx_frame(d1, lcr) + tx_frame(d2, lcr) + [1] * 20
                await settle(dut, len(exp) + 10)
                st["run"] = False
                vals = st["vals"]
                assert all(v == 1 for v in vals[:n1]), "early txd activity lcr " + hex(lcr)
                got = vals[n1:n1 + len(exp)]
                assert got == exp, "tx wave mismatch lcr " + hex(lcr) + " at " + str(first_diff(got, exp))
                await expect(dut, A_LSR, 0x60)
                await expect(dut, A_USR, 0x10)


@cocotb.test()
async def test_tx_break_halt(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_CTL, 0x01)
    await apb_write(dut, A_THR, 0x5A)
    st = start_sampler(dut, lambda: int(dut.txd_o.value))
    await settle(dut, 50)
    st["run"] = False
    assert all(v == 1 for v in st["vals"])
    await expect(dut, A_TFL, 1)
    await expect(dut, A_USR, 0x11)
    await apb_write(dut, A_CTL, 0x05)
    await expect_rd(dut, A_CTL, 0x05)
    await settle(dut, 20)
    await expect(dut, A_TFL, 1)
    assert int(dut.txd_o.value) == 1
    st = start_sampler(dut, lambda: int(dut.txd_o.value))
    await apb_write(dut, A_CTL, 0x00)
    n = len(st["vals"])
    exp = tx_break(0x03) + tx_frame(0x5A, 0x03) + [1] * 20
    await settle(dut, 40)
    await expect(dut, A_CTL, 0x00)
    await expect(dut, A_TFL, 1)
    await expect(dut, A_USR, 0x13)
    await settle(dut, len(exp))
    st["run"] = False
    got = st["vals"][n:n + len(exp)]
    assert got == exp, "break wave mismatch at " + str(first_diff(got, exp))
    await expect(dut, A_TFL, 0)
    await expect(dut, A_LSR, 0x60)
    # halt mid-frame
    await apb_write(dut, A_FCR, 0x01)
    st = start_sampler(dut, lambda: int(dut.txd_o.value))
    await apb_write(dut, A_THR, 0x33)
    n1 = len(st["vals"])
    await apb_write(dut, A_THR, 0x44)
    await settle(dut, 30)
    await apb_write(dut, A_CTL, 0x01)
    await settle(dut, 300)
    st["run"] = False
    await expect(dut, A_TFL, 1)
    await expect(dut, A_USR, 0x11)
    await expect(dut, A_LSR, 0x00)
    vals = st["vals"]
    assert vals[n1:n1 + 160] == tx_frame(0x33, 0x03)
    assert all(v == 1 for v in vals[n1 + 160:])
    st = start_sampler(dut, lambda: int(dut.txd_o.value))
    await apb_write(dut, A_CTL, 0x00)
    n2 = len(st["vals"])
    await settle(dut, 200)
    st["run"] = False
    assert st["vals"][n2:n2 + 180] == tx_frame(0x44, 0x03) + [1] * 20
    # break control
    await apb_write(dut, A_LCR, 0x43)
    assert int(dut.txd_o.value) == 0
    st = start_sampler(dut, lambda: int(dut.txd_o.value))
    await apb_write(dut, A_THR, 0x00)
    await settle(dut, 200)
    st["run"] = False
    assert all(v == 0 for v in st["vals"])
    await expect(dut, A_LSR, 0x60)
    await expect(dut, A_TFL, 0)
    await apb_write(dut, A_LCR, 0x03)
    assert int(dut.txd_o.value) == 1
    # loopback holds txd at 1
    await apb_write(dut, A_MCR, 0x10)
    await apb_write(dut, A_LCR, 0x43)
    assert int(dut.txd_o.value) == 1
    await apb_write(dut, A_LCR, 0x03)
    st = start_sampler(dut, lambda: int(dut.txd_o.value))
    await apb_write(dut, A_THR, 0x0F)
    await settle(dut, 200)
    st["run"] = False
    assert all(v == 1 for v in st["vals"])
    await expect(dut, A_RFL, 1)
    await expect_rd(dut, A_RBR, 0x0F)


@cocotb.test()
async def test_baud(dut):
    await start(dut)
    await apb_write(dut, A_FCR, 0x01)
    for d, f, per in [(1, 0, 160), (1, 15, 310), (2, 5, 370), (3, 8, 560),
                      (3, 0, 480), (5, 3, 830)]:
        await set_baud(dut, d, f)
        st = start_sampler(dut, lambda: int(dut.txd_o.value))
        await apb_write(dut, A_THR, 0xFF)
        await apb_write(dut, A_THR, 0xFF)
        await settle(dut, 2 * per + 60)
        st["run"] = False
        vals = st["vals"]
        falls = [i for i in range(1, len(vals)) if vals[i] == 0 and vals[i - 1] == 1]
        assert len(falls) == 2, "falls " + str(falls)
        assert falls[1] - falls[0] == per, "period " + str(falls[1] - falls[0]) + " exp " + str(per)
        if f == 0:
            i = falls[0]
            j = i
            while j < len(vals) and vals[j] == 0:
                j += 1
            assert j - i == 16 * d
        await expect(dut, A_LSR, 0x60)
    await set_baud(dut, 0x100)
    await expect_rd(dut, 0x04, 0x00)
    st = start_sampler(dut, lambda: int(dut.txd_o.value))
    await apb_write(dut, A_THR, 0xFF)
    await settle(dut, 4096 + 700)
    st["run"] = False
    vals = st["vals"]
    assert 0 in vals
    i = vals.index(0)
    j = i
    while j < len(vals) and vals[j] == 0:
        j += 1
    assert j - i == 4096, "dlm low run " + str(j - i)


@cocotb.test()
async def test_rx_formats(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x07)
    rng = random.Random(23)
    for wls in range(4):
        for pen, eps, sp in PAR_MODES:
            lcr = wls | (pen << 3) | (eps << 4) | (sp << 5) | rng.choice([0, 4])
            await apb_write(dut, A_LCR, lcr)
            w = wls + 5
            mask = (1 << w) - 1
            d1 = rng.randrange(256)
            d2 = rng.randrange(256)
            p1 = par_bit(d1, lcr) if pen else None
            p2 = (1 - par_bit(d2, lcr)) if pen else None
            lv = rx_frame(d1, w, p1) + [1] * 5 + rx_frame(d2, w, p2) + [1] * 20
            await drive_levels(dut, lv)
            await expect(dut, A_RFL, 2, "lcr " + hex(lcr))
            await expect_rd(dut, A_LSR, 0x61 | (0x80 if pen else 0), "lcr " + hex(lcr))
            await expect_rd(dut, A_RBR, d1 & mask, "lcr " + hex(lcr))
            await expect_rd(dut, A_LSR, 0x61 | (0x84 if pen else 0), "lcr " + hex(lcr))
            await expect_rd(dut, A_RBR, d2 & mask, "lcr " + hex(lcr))
            await expect_rd(dut, A_LSR, 0x60)
            await expect(dut, A_USR, 0x10)


@cocotb.test()
async def test_rx_resync(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_RTO, 0)

    def bits(d):
        out = []
        for k in range(8):
            out += [(d >> k) & 1] * 16
        return out

    lv = [1] * 10 + [0] * 16 + bits(0x55) + [0] * 16 + bits(0xA3) + [1] * 16 + [1] * 20
    await drive_levels(dut, lv)
    await expect(dut, A_RFL, 2)
    await expect_rd(dut, A_LSR, 0xE9)
    await expect_rd(dut, A_RBR, 0x55)
    await expect_rd(dut, A_LSR, 0x61)
    await expect_rd(dut, A_RBR, 0xA3)
    await expect(dut, A_USR, 0x10)
    await expect_rd(dut, A_LSR, 0x60)


@cocotb.test()
async def test_rx_break(dut):
    await start(dut)
    await set_baud(dut, 1, 0, 0x1B)
    await apb_write(dut, A_FCR, 0x01)
    await drive_levels(dut, [0] * 400)
    await expect(dut, A_USR, 0x09)
    await expect(dut, A_RFL, 1)
    await expect(dut, A_LSR, 0xF9)
    await drive_levels(dut, [1] * 6)
    await expect(dut, A_USR, 0x10)
    await expect_rd(dut, A_LSR, 0xF9)
    await expect_rd(dut, A_LSR, 0xE1)
    await expect_rd(dut, A_RBR, 0x00)
    await expect_rd(dut, A_LSR, 0x60)
    await drive_levels(dut, rx_frame(0x3C, 8, par_bit(0x3C, 0x1B)) + [1] * 20)
    await expect(dut, A_RFL, 1)
    await expect_rd(dut, A_RBR, 0x3C)
    await expect_rd(dut, A_LSR, 0x60)


@cocotb.test()
async def test_rx_noise_glitch(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_RTO, 0)
    fa = flip(rx_frame(0x5A, 8), 16 * 2 + 8)
    fb = flip(rx_frame(0xA5, 8), 16 * 4 + 2)
    await drive_levels(dut, fa + [1] * 6 + fb + [1] * 20)
    await expect(dut, A_RFL, 2)
    await expect(dut, A_USR, 0x90)
    await expect(dut, A_LSR, 0x61)
    await expect_rd(dut, A_USR, 0x90)
    await expect(dut, A_USR, 0x10)
    await expect_rd(dut, A_RBR, 0x5A)
    await expect(dut, A_USR, 0x10)
    await expect_rd(dut, A_RBR, 0xA5)
    # 3-cycle glitch flips the bit
    fc = flip(rx_frame(0x00, 8), 16 * 5 + 7, 3)
    await drive_levels(dut, fc + [1] * 20)
    await expect_rd(dut, A_RBR, 0x10)
    await apb_read(dut, A_USR)
    await expect(dut, A_USR, 0x10)
    # noisy stop bit
    fd = flip(rx_frame(0xFF, 8), 16 * 9 + 8)
    await drive_levels(dut, fd + [1] * 20)
    await expect(dut, A_USR, 0x90)
    await expect(dut, A_LSR, 0x61)
    await expect_rd(dut, A_USR, 0x90)
    await expect_rd(dut, A_RBR, 0xFF)
    # noisy start bit
    fe = flip(rx_frame(0x0F, 8), 8)
    await drive_levels(dut, fe + [1] * 20)
    await expect(dut, A_USR, 0x90)
    await expect_rd(dut, A_USR, 0x90)
    await expect_rd(dut, A_RBR, 0x0F)
    # 2 of 3 samples flipped
    fg = flip(rx_frame(0xFF, 8), 16 * 7 + 7, 2)
    await drive_levels(dut, fg + [1] * 20)
    await expect_rd(dut, A_RBR, 0xBF)
    await expect(dut, A_USR, 0x90)
    await expect_rd(dut, A_USR, 0x90)
    await expect(dut, A_USR, 0x10)
    # false start
    await drive_levels(dut, [0] * 2 + [1] * 40)
    await expect(dut, A_RFL, 0)
    await expect(dut, A_USR, 0x10)
    await drive_levels(dut, rx_frame(0x81, 8) + [1] * 20)
    await expect_rd(dut, A_RBR, 0x81)
    await expect(dut, A_USR, 0x10)
    await expect_rd(dut, A_LSR, 0x60)
    # glitch filter during reception
    await apb_write(dut, A_GLF, 4)
    fh = flip(rx_frame(0x00, 8), 16 * 3 + 7, 3)
    await drive_levels(dut, fh + [1] * 30)
    await expect(dut, A_RFL, 1)
    await expect_rd(dut, A_RBR, 0x00)
    await expect(dut, A_USR, 0x10)
    await apb_write(dut, A_GLF, 2)
    await drive_levels(dut, fh + [1] * 30)
    await expect(dut, A_RFL, 1)
    await expect_rd(dut, A_RBR, 0x04)


@cocotb.test()
async def test_glitch_filter_rxin(dut):
    await start(dut)

    async def rxin_delay(maxc=40):
        dut.PADDR.value = A_USR
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = 0
        res = None
        for n in range(1, maxc + 1):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            if ((int(dut.PRDATA.value) >> 4) & 1) == 0:
                res = n
                break
        await FallingEdge(dut.PCLK)
        return res

    for n in [0, 1, 3, 15]:
        await apb_write(dut, A_GLF, n)
        await settle(dut, 20)
        await expect(dut, A_USR, 0x10)
        dl = await rxin_delay()
        assert dl == n + 2, "glf " + str(n) + " delay " + str(dl)
        dut.rxd_i.value = 1
        await settle(dut, 25)
        await expect(dut, A_USR, 0x10)
    for glf, k, exp in [(4, 3, 0), (4, 4, 4), (4, 6, 6), (4, 1, 0), (0, 1, 1), (0, 3, 3), (2, 1, 0), (2, 2, 2)]:
        await apb_write(dut, A_GLF, glf)
        await settle(dut, 20)
        dut.PADDR.value = A_USR
        st = start_sampler(dut, lambda: (int(dut.PRDATA.value) >> 4) & 1)
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = 0
        for i in range(k):
            await FallingEdge(dut.PCLK)
        dut.rxd_i.value = 1
        await settle(dut, 25)
        st["run"] = False
        vals = st["vals"]
        zi = [i for i in range(len(vals)) if vals[i] == 0]
        assert len(zi) == exp, "glf " + str(glf) + " pulse " + str(k) + " low " + str(len(zi))
        if exp:
            assert zi[-1] - zi[0] + 1 == exp


@cocotb.test()
async def test_loopback_overrun(dut):
    await start(dut)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_RTO, 0)
    await apb_write(dut, A_MCR, 0x10)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    rng = random.Random(5)
    data = [rng.randrange(256) for _ in range(17)]
    for d in data:
        await apb_write(dut, A_THR, d)
    await expect(dut, A_TFL, 16)
    await expect(dut, A_LSR, 0x00)
    await expect(dut, A_USR, 0x11)
    st = start_sampler(dut, lambda: int(dut.txd_o.value))
    await set_baud(dut, 1)
    await settle(dut, 16 * 160 + 200)
    st["run"] = False
    assert all(v == 1 for v in st["vals"])
    await expect(dut, A_RFL, 16)
    await expect(dut, A_TFL, 0)
    await expect(dut, A_LSR, 0x61)
    await apb_write(dut, A_THR, 0x99)
    await settle(dut, 250)
    await expect(dut, A_RFL, 16)
    await expect_rd(dut, A_LSR, 0x63)
    await expect_rd(dut, A_LSR, 0x61)
    for d in data[:16]:
        await expect_rd(dut, A_RBR, d)
    await expect(dut, A_RFL, 0)
    await expect_rd(dut, A_LSR, 0x60)
    await expect_rd(dut, A_RBR, 0x00)
    dut.rxd_i.value = 1


@cocotb.test()
async def test_fifo1(dut):
    await start(dut)
    await apb_write(dut, A_MCR, 0x10)
    await apb_write(dut, A_IER, 0x01)
    await apb_write(dut, A_THR, 0x11)
    await apb_write(dut, A_THR, 0x22)
    await apb_write(dut, A_THR, 0x33)
    await expect(dut, A_TFL, 1)
    await set_baud(dut, 1)
    await settle(dut, 250)
    await expect(dut, A_RFL, 1)
    await expect(dut, A_LSR, 0x61)
    await expect(dut, A_IIR, 0x04)
    await apb_write(dut, A_THR, 0x44)
    await settle(dut, 250)
    await expect(dut, A_RFL, 1)
    await expect(dut, A_LSR, 0x63)
    await expect_rd(dut, A_RBR, 0x44)
    await expect(dut, A_RFL, 0)
    await expect(dut, A_IIR, 0x01)
    await expect_rd(dut, A_LSR, 0x62)
    await expect_rd(dut, A_LSR, 0x60)


@cocotb.test()
async def test_rx_trigger(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_MCR, 0x10)
    await apb_write(dut, A_RTO, 0)
    await apb_write(dut, A_IER, 0x01)
    for t, lvl in enumerate([1, 4, 8, 14]):
        await apb_write(dut, A_FCR, 0x07 | (t << 6))
        await expect(dut, A_IIR, 0xC1)
        if lvl > 1:
            for i in range(lvl - 1):
                await apb_write(dut, A_THR, i + 1)
            await settle(dut, (lvl - 1) * 160 + 200)
        await expect(dut, A_RFL, lvl - 1)
        await expect(dut, A_IIR, 0xC1)
        assert int(dut.IRQ.value) == 0
        await apb_write(dut, A_THR, 0xAA)
        await settle(dut, 250)
        await expect(dut, A_RFL, lvl)
        await expect(dut, A_IIR, 0xC4)
        assert int(dut.IRQ.value) == 1
        await expect_rd(dut, A_RBR, 1 if lvl > 1 else 0xAA)
        await expect(dut, A_IIR, 0xC1)
    await apb_write(dut, A_FCR, 0xC0)
    await expect(dut, A_RFL, 0)
    await expect(dut, A_IIR, 0x01)
    await apb_write(dut, A_THR, 0x55)
    await settle(dut, 250)
    await expect(dut, A_IIR, 0x04)


@cocotb.test()
async def test_timeout(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x41)
    await apb_write(dut, A_RTO, 1)
    await apb_write(dut, A_IER, 0x01)
    await drive_levels(dut, rx_frame(0x31, 8, stop_len=4))
    n, tp = await wait_cond(dut, A_RFL, lambda v: v == 1, 40)
    assert n is not None
    await expect(dut, A_IIR, 0xC1)
    n, tt = await wait_cond(dut, A_USR, lambda v: (v >> 5) & 1, 400)
    assert n is not None
    cyc = round((tt - tp) / CLK_NS)
    assert abs(cyc - 161) <= 2, "timeout cycles " + str(cyc)
    await expect(dut, A_IIR, 0xCC)
    await settle(dut, 2)
    assert int(dut.IRQ.value) == 1
    await drive_levels(dut, rx_frame(0x32, 8, stop_len=4))
    n, tp = await wait_cond(dut, A_RFL, lambda v: v == 2, 40)
    assert n is not None
    await expect(dut, A_USR, 0x30)
    await expect(dut, A_IIR, 0xCC)
    await expect_rd(dut, A_RBR, 0x31)
    tr = get_sim_time("ns") - CLK_NS / 2
    await expect(dut, A_USR, 0x10)
    n, tt = await wait_cond(dut, A_USR, lambda v: (v >> 5) & 1, 400)
    assert n is not None
    cyc = round((tt - tr) / CLK_NS)
    assert abs(cyc - 161) <= 2, "timeout after read " + str(cyc)
    await apb_write(dut, A_RTO, 0)
    await expect(dut, A_USR, 0x30)
    await apb_write(dut, A_RTO, 1)
    await apb_write(dut, A_FCR, 0x43)
    await expect(dut, A_USR, 0x10)
    await expect(dut, A_RFL, 0)
    await expect(dut, A_IIR, 0xC1)
    # current LCR used
    await drive_levels(dut, rx_frame(0x33, 8, stop_len=4))
    n, tp = await wait_cond(dut, A_RFL, lambda v: v == 1, 40)
    assert n is not None
    await apb_write(dut, A_LCR, 0x00)
    n, tt = await wait_cond(dut, A_USR, lambda v: (v >> 5) & 1, 400)
    assert n is not None
    cyc = round((tt - tp) / CLK_NS)
    assert abs(cyc - 113) <= 2, "timeout 5N1 " + str(cyc)
    await expect_rd(dut, A_RBR, 0x33)
    await expect(dut, A_USR, 0x10)
    await apb_write(dut, A_LCR, 0x03)
    # RTO = 0
    await apb_write(dut, A_RTO, 0)
    await drive_levels(dut, rx_frame(0x34, 8, stop_len=4))
    await settle(dut, 400)
    await expect(dut, A_RFL, 1)
    await expect(dut, A_USR, 0x10)
    await apb_write(dut, A_RTO, 1)
    tx = get_sim_time("ns") - CLK_NS / 2
    n, tt = await wait_cond(dut, A_USR, lambda v: (v >> 5) & 1, 400)
    assert n is not None
    cyc = round((tt - tx) / CLK_NS)
    assert abs(cyc - 161) <= 2, "timeout after RTO " + str(cyc)
    await expect_rd(dut, A_RBR, 0x34)
    await expect(dut, A_USR, 0x10)
    # FIFOE = 0: no timeout
    await apb_write(dut, A_FCR, 0x00)
    await drive_levels(dut, rx_frame(0x35, 8, stop_len=4))
    await settle(dut, 400)
    await expect(dut, A_RFL, 1)
    await expect(dut, A_USR, 0x10)
    await expect(dut, A_IIR, 0x04)


@cocotb.test()
async def test_thre_basic(dut):
    await start(dut)
    await expect(dut, A_IIR, 0x01)
    await apb_write(dut, A_IER, 0x02)
    await expect(dut, A_IIR, 0x02)
    await expect_rd(dut, A_IIR, 0x02)
    await expect(dut, A_IIR, 0x01)
    await apb_write(dut, A_IER, 0x02)
    await expect(dut, A_IIR, 0x02)
    await apb_write(dut, A_THR, 0x55)
    await expect(dut, A_IIR, 0x01)
    await expect(dut, A_LSR, 0x00)
    await expect(dut, A_TFL, 1)
    await apb_write(dut, A_IER, 0x02)
    await expect(dut, A_IIR, 0x01)
    await settle(dut, 2)
    assert int(dut.IRQ.value) == 0
    await set_baud(dut, 1)
    await settle(dut, 3)
    await expect(dut, A_IIR, 0x02)
    await expect(dut, A_LSR, 0x20)
    await settle(dut, 200)
    await expect(dut, A_LSR, 0x60)
    await expect(dut, A_IIR, 0x02)
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_IER, 0x00)
    await expect(dut, A_IIR, 0x01)


@cocotb.test()
async def test_ptime(dut):
    await start(dut)
    await apb_write(dut, A_IER, 0x82)
    for code, lvl in enumerate([0, 2, 4, 8]):
        await apb_write(dut, A_FCR, 0x07 | (code << 4))
        for n in range(17):
            exp = 0xC2 if n <= lvl else 0xC1
            await expect(dut, A_IIR, exp, "tet " + str(lvl) + " n " + str(n))
            exp_lsr = (0x20 if n == 16 else 0) | (0x40 if n == 0 else 0)
            await expect(dut, A_LSR, exp_lsr, "tet " + str(lvl) + " n " + str(n))
            if n < 16:
                await apb_write(dut, A_THR, n)
        await expect(dut, A_TFL, 16)
        await apb_write(dut, A_THR, 0xEE)
        await expect(dut, A_TFL, 16)
    await apb_write(dut, A_IER, 0x02)
    await expect(dut, A_LSR, 0x00)
    await expect(dut, A_IIR, 0xC1)
    await apb_write(dut, A_FCR, 0x05)
    await expect(dut, A_IIR, 0xC2)
    await expect(dut, A_LSR, 0x60)
    await apb_write(dut, A_FCR, 0x00)
    await apb_write(dut, A_IER, 0x82)
    await expect(dut, A_IIR, 0x02)
    await expect(dut, A_LSR, 0x60)
    await expect_rd(dut, A_IER, 0x82)


@cocotb.test()
async def test_priority(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_RTO, 0)
    await drive_levels(dut, [0] * 200 + [1] * 30)
    await expect(dut, A_RFL, 1)
    await apb_write(dut, A_MCR, 0x1F)
    await settle(dut, 2)
    await apb_write(dut, A_MCR, 0x00)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0x0F)
    await set_baud(dut, 0)
    await apb_write(dut, A_THR, 0x00)
    await expect(dut, A_TFL, 1)
    await apb_write(dut, A_CTL, 0x02)
    await apb_write(dut, A_LCR, 0x07)
    await apb_write(dut, A_CTL, 0x00)
    await expect(dut, A_LCR, 0x03)
    await expect(dut, A_USR, 0x51)
    await apb_write(dut, A_FCR, 0x05)
    await expect(dut, A_TFL, 0)
    await apb_write(dut, A_IER, 0x00)
    await expect(dut, A_IIR, 0xC7)
    for ier, exp in [(0x04, 0xC6), (0x01, 0xC4), (0x02, 0xC2), (0x08, 0xC0), (0x0F, 0xC6)]:
        await apb_write(dut, A_IER, ier)
        await expect(dut, A_IIR, exp, "ier " + hex(ier))
    await settle(dut, 2)
    assert int(dut.IRQ.value) == 1
    await expect_rd(dut, A_IIR, 0xC6)
    await expect(dut, A_IIR, 0xC6)
    _c.start_soon(_dbg_trace(dut, ['PADDR', 'PSEL', 'PENABLE', 'PWRITE', 'rx_count', 'rx_flag_or', 'ls_bi', 'ls_fe', 'PRDATA'], 60))
    await expect_rd(dut, A_LSR, 0xF9)
    await expect(dut, A_IIR, 0xC4)
    await expect_rd(dut, A_IIR, 0xC4)
    await expect_rd(dut, A_RBR, 0x00)
    await expect(dut, A_IIR, 0xC2)
    await expect_rd(dut, A_IIR, 0xC2)
    await expect(dut, A_IIR, 0xC0)
    await expect_rd(dut, A_MSR, 0x0F)
    await expect(dut, A_IIR, 0xC7)
    await settle(dut, 2)
    assert int(dut.IRQ.value) == 1
    await expect_rd(dut, A_USR, 0x50)
    await expect(dut, A_IIR, 0xC1)
    await settle(dut, 2)
    assert int(dut.IRQ.value) == 0
    await expect(dut, A_LSR, 0xE0)


@cocotb.test()
async def test_irq_latency(dut):
    await start(dut)
    await apb_write(dut, A_IER, 0x02)
    assert int(dut.IRQ.value) == 0
    await expect(dut, A_IIR, 0x02)
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    await expect_rd(dut, A_IIR, 0x02)
    assert int(dut.IRQ.value) == 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)


@cocotb.test()
async def test_msr(dut):
    await start(dut)
    await apb_write(dut, A_MCR, 0x10)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0x00)
    await apb_write(dut, A_MCR, 0x12)
    await expect(dut, A_MSR, 0x00)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0x11)
    await apb_write(dut, A_MCR, 0x13)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0x33)
    await expect_rd(dut, A_MSR, 0x33)
    await expect(dut, A_MSR, 0x30)
    await apb_write(dut, A_MCR, 0x17)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0x70)
    await apb_write(dut, A_MCR, 0x1F)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0xF8)
    await apb_write(dut, A_MCR, 0x1B)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0xBC)
    await expect_rd(dut, A_MSR, 0xBC)
    await expect(dut, A_MSR, 0xB0)
    await apb_write(dut, A_IER, 0x08)
    await expect(dut, A_IIR, 0x01)
    await apb_write(dut, A_MCR, 0x0B)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0x0B)
    await expect(dut, A_IIR, 0x00)
    await settle(dut, 1)
    assert int(dut.IRQ.value) == 1
    await expect_rd(dut, A_MSR, 0x0B)
    await expect(dut, A_MSR, 0x00)
    await expect(dut, A_IIR, 0x01)
    await apb_write(dut, A_MCR, 0x0F)
    await settle(dut, 2)
    await expect(dut, A_MSR, 0x00)
    await expect_rd(dut, A_MCR, 0x0F)


@cocotb.test()
async def test_lcrp(dut):
    await start(dut)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_THR, 0x5A)
    await expect(dut, A_TFL, 1)
    await expect(dut, A_USR, 0x11)
    await apb_write(dut, A_LCR, 0x80)
    await apb_write(dut, A_CTL, 0x02)
    await apb_write(dut, 0x00, 0x12)
    await apb_write(dut, 0x04, 0x34)
    await apb_write(dut, A_DLF, 0x05)
    await apb_write(dut, A_LCR, 0x03)
    await expect_rd(dut, A_LCR, 0x80)
    await expect_rd(dut, 0x00, 0x00)
    await expect_rd(dut, 0x04, 0x00)
    await expect_rd(dut, A_DLF, 0x00)
    await expect(dut, A_TFL, 1)
    await expect(dut, A_USR, 0x51)
    await expect(dut, A_IIR, 0xC7)
    await settle(dut, 2)
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_SCR, 0x77)
    await expect_rd(dut, A_SCR, 0x77)
    await apb_write(dut, A_ADR, 0x12)
    await expect_rd(dut, A_ADR, 0x12)
    await expect_rd(dut, A_USR, 0x51)
    await expect(dut, A_USR, 0x11)
    await expect(dut, A_IIR, 0xC1)
    await apb_write(dut, A_FCR, 0x05)
    await expect(dut, A_TFL, 0)
    await expect(dut, A_USR, 0x10)
    await apb_write(dut, 0x00, 0x07)
    await expect_rd(dut, 0x00, 0x07)
    await apb_write(dut, A_LCR, 0x03)
    await expect_rd(dut, A_LCR, 0x03)
    await expect(dut, A_USR, 0x10)
    await expect_rd(dut, A_CTL, 0x02)


@cocotb.test()
async def test_aad(dut):
    await start(dut)
    await set_baud(dut, 1, 0, 0x2B)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_RTO, 0)
    await apb_write(dut, A_ADR, 0x42)
    await apb_write(dut, A_CTL, 0x08)

    async def send(d, p):
        await drive_levels(dut, rx_frame(d, 8, p) + [1] * 12)

    async def match():
        return (await peek(dut, A_USR) >> 8) & 1

    await send(0x11, 0)
    await expect(dut, A_RFL, 0)
    assert await match() == 0
    await send(0x41, 1)
    await expect(dut, A_RFL, 0)
    assert await match() == 0
    await send(0x42, 1)
    await expect(dut, A_RFL, 1)
    assert await match() == 1
    await apb_write(dut, A_CTL, 0x08)
    await apb_write(dut, A_ADR, 0x99)
    assert await match() == 1
    await apb_write(dut, A_ADR, 0x42)
    await send(0x33, 0)
    await expect(dut, A_RFL, 2)
    assert await match() == 1
    await expect(dut, A_LSR, 0x61)
    await send(0x43, 1)
    await expect(dut, A_RFL, 2)
    assert await match() == 0
    await send(0x55, 0)
    await expect(dut, A_RFL, 2)
    await apb_write(dut, A_CTL, 0x00)
    await send(0x66, 0)
    await expect(dut, A_RFL, 3)
    assert await match() == 0
    await send(0x42, 1)
    await expect(dut, A_RFL, 4)
    assert await match() == 0
    await expect_rd(dut, A_LSR, 0xE1)
    await expect_rd(dut, A_RBR, 0x42)
    await expect_rd(dut, A_RBR, 0x33)
    await expect_rd(dut, A_LSR, 0xE5)
    await expect_rd(dut, A_RBR, 0x66)
    await expect_rd(dut, A_LSR, 0x61)
    await expect_rd(dut, A_RBR, 0x42)
    await expect_rd(dut, A_LSR, 0x60)


@cocotb.test()
async def test_async_reset(dut):
    await start(dut)
    await apb_write(dut, A_SCR, 0x5A)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_LCR, 0x43)
    await apb_write(dut, A_IER, 0x02)
    await settle(dut, 3)
    assert int(dut.txd_o.value) == 0
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    dut.PADDR.value = A_SCR
    await Timer(1, "ns")
    assert int(dut.txd_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PRDATA.value) == 0
    await expect(dut, A_LCR, 0)
    await expect(dut, A_IIR, 0x01)
    await expect(dut, A_IER, 0)
    await ClockCycles(dut.PCLK, 3)
    await expect(dut, A_SCR, 0)
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await settle(dut, 2)
    await expect_rd(dut, A_SCR, 0)
    await expect_rd(dut, A_LCR, 0)
    await expect_rd(dut, A_IIR, 0x01)
    await expect_rd(dut, A_LSR, 0x60)
    await expect_rd(dut, A_USR, 0x10)
    await expect_rd(dut, A_RTO, 4)
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def test_fcr(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_MCR, 0x10)
    await apb_write(dut, A_RTO, 0)
    for d in (1, 2, 3):
        await apb_write(dut, A_THR, d)
    await settle(dut, 3 * 160 + 100)
    await expect(dut, A_RFL, 3)
    await set_baud(dut, 0)
    for d in (4, 5, 6):
        await apb_write(dut, A_THR, d)
    await expect(dut, A_TFL, 3)
    await apb_write(dut, A_FCR, 0x03)
    await expect(dut, A_RFL, 0)
    await expect(dut, A_TFL, 3)
    await apb_write(dut, A_FCR, 0x05)
    await expect(dut, A_TFL, 0)
    await set_baud(dut, 1)
    await apb_write(dut, A_THR, 7)
    await apb_write(dut, A_THR, 8)
    await settle(dut, 2 * 160 + 100)
    await expect(dut, A_RFL, 2)
    await set_baud(dut, 0)
    await apb_write(dut, A_THR, 9)
    await apb_write(dut, A_THR, 10)
    await expect(dut, A_TFL, 2)
    await apb_write(dut, A_FCR, 0x00)
    await expect(dut, A_RFL, 0)
    await expect(dut, A_TFL, 0)
    await expect(dut, A_IIR, 0x01)
    await apb_write(dut, A_THR, 11)
    await expect(dut, A_TFL, 1)
    await apb_write(dut, A_FCR, 0x06)
    await expect(dut, A_TFL, 1)
    await apb_write(dut, A_FCR, 0x01)
    await expect(dut, A_TFL, 0)
    await apb_write(dut, A_THR, 12)
    await apb_write(dut, A_THR, 13)
    await expect(dut, A_TFL, 2)
    await apb_write(dut, A_FCR, 0x01)
    await expect(dut, A_TFL, 2)
    await apb_write(dut, A_FCR, 0xC1)
    await expect(dut, A_TFL, 2)
    await expect(dut, A_IIR, 0xC1)


@cocotb.test()
async def test_usr_busy(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_THR, 0x55)
    await settle(dut, 20)
    await expect(dut, A_USR, 0x13)
    await expect(dut, A_LSR, 0x20)
    await settle(dut, 200)
    await expect(dut, A_USR, 0x10)
    await expect(dut, A_LSR, 0x60)
    task = cocotb.start_soon(drive_levels(dut, rx_frame(0xFF, 8) + [1] * 10))
    await settle(dut, 60)
    await expect(dut, A_USR, 0x15)
    await task
    await expect(dut, A_USR, 0x10)
    await expect(dut, A_RFL, 1)
    await expect_rd(dut, A_RBR, 0xFF)


@cocotb.test()
async def test_loop_break(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_RTO, 0)
    await apb_write(dut, A_MCR, 0x10)
    await expect(dut, A_USR, 0x10)
    await FallingEdge(dut.PCLK)
    dut.rxd_i.value = 0
    await settle(dut, 5)
    await expect(dut, A_USR, 0x10)
    await apb_write(dut, A_LCR, 0x43)
    v = await peek(dut, A_USR)
    assert (v >> 4) & 1 == 0
    await settle(dut, 300)
    assert int(dut.txd_o.value) == 1
    await expect(dut, A_RFL, 1)
    await expect(dut, A_LSR, 0xF9)
    await expect(dut, A_USR, 0x09)
    await apb_write(dut, A_LCR, 0x03)
    await settle(dut, 5)
    await expect(dut, A_USR, 0x10)
    await expect_rd(dut, A_RBR, 0x00)
    dut.rxd_i.value = 1
    await settle(dut, 5)
    await apb_write(dut, A_MCR, 0x00)
    await settle(dut, 5)
    await expect(dut, A_USR, 0x10)


@cocotb.test()
async def test_loop_formats(dut):
    await start(dut)
    await set_baud(dut, 1)
    await apb_write(dut, A_FCR, 0x01)
    await apb_write(dut, A_MCR, 0x10)
    await apb_write(dut, A_RTO, 0)
    rng = random.Random(77)
    for lcr in [0x00, 0x0D, 0x1A, 0x3B, 0x2C, 0x07, 0x1F, 0x39]:
        await apb_write(dut, A_LCR, lcr)
        data = [rng.randrange(256) for _ in range(3)]
        for d in data:
            await apb_write(dut, A_THR, d)
        e = 16 * (wlen(lcr) + 1 + ((lcr >> 3) & 1)) + stop_ticks(lcr)
        await settle(dut, 3 * e + 100)
        await expect(dut, A_RFL, 3, "lcr " + hex(lcr))
        mask = (1 << wlen(lcr)) - 1
        for d in data:
            await expect_rd(dut, A_RBR, d & mask, "lcr " + hex(lcr))
        await expect_rd(dut, A_LSR, 0x60, "lcr " + hex(lcr))
        await expect(dut, A_USR, 0x10)
