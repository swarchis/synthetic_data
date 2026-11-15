import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

CLK_NS = 10
CH = (0x000, 0x100)
MODE = 0x00
CMD = 0x04
STATUS = 0x08
BTR = 0x0C
ERRCNT = 0x10
ECC = 0x14
ALC = 0x18
RECOV = 0x1C
IRQST = 0x20
IRQEN = 0x24
ACODE = 0x28
AMASK = 0x2C
TXID = 0x30
TXDLC = 0x34
TXDATA0 = 0x38
TXDATA1 = 0x3C
RXID = 0x40
RXDLC = 0x44
RXDATA0 = 0x48
RXDATA1 = 0x4C
VERSION = 0x200
IRQSUM = 0x204
VERSION_VAL = 0x43414E02


def mkbtr(brp, prop, ps1, ps2, sjw):
    return brp | (prop << 6) | (ps1 << 9) | (ps2 << 12) | (sjw << 16)


BTR_FAST = mkbtr(0, 2, 2, 2, 0)  # Q=1, bit = 1+3+3+3 = 10 cycles, sample after 7


# ---------------------------------------------------------------- reference model
def crc15(bits):
    reg = 0
    for b in bits:
        nxt = b ^ ((reg >> 14) & 1)
        reg = (reg << 1) & 0x7FFF
        if nxt:
            reg ^= 0x4599
    return reg


def frame_bits(txid, dlc, d0, d1, srr=1):
    ide = (txid >> 30) & 1
    rtr = (txid >> 29) & 1
    base = (txid >> 18) & 0x7FF
    b = [0]
    b += [(base >> (10 - i)) & 1 for i in range(11)]
    if ide:
        b += [srr, 1]
        b += [(txid >> (17 - i)) & 1 for i in range(18)]
        b += [rtr, 0, 0]
    else:
        b += [rtr, 0, 0]
    b += [(dlc >> (3 - i)) & 1 for i in range(4)]
    n = 0 if rtr else min(dlc, 8)
    data = d0 | (d1 << 32)
    for i in range(8 * n):
        b.append((data >> (8 * (i // 8) + 7 - (i % 8))) & 1)
    c = crc15(b)
    b += [(c >> (14 - i)) & 1 for i in range(15)]
    return b


def do_stuff(bits):
    out = []
    sidx = []
    prev = None
    cnt = 0
    for x in bits:
        out.append(x)
        if x == prev:
            cnt += 1
        else:
            prev = x
            cnt = 1
        if cnt == 5:
            s = 1 - x
            sidx.append(len(out))
            out.append(s)
            prev = s
            cnt = 1
    return out, sidx


def id_word(txid):
    ide = (txid >> 30) & 1
    rtr = (txid >> 29) & 1
    if ide:
        return txid & 0x7FFFFFFF
    return (txid & 0x1FFC0000) | (rtr << 29)


def rx_data(txid, dlc, d0, d1):
    rtr = (txid >> 29) & 1
    n = 0 if rtr else min(dlc, 8)
    v = (d0 | (d1 << 32)) & ((1 << (8 * n)) - 1)
    return v & 0xFFFFFFFF, (v >> 32) & 0xFFFFFFFF


def err_flags(tec, rec):
    ew = 1 if (tec >= 96 or rec >= 96) else 0
    ep = 1 if ((tec >= 128 or rec >= 128) and tec < 256) else 0
    bo = 1 if tec >= 256 else 0
    return ew, ep, bo


# ---------------------------------------------------------------- environment
class Env:
    def __init__(self, dut):
        self.dut = dut
        self.t0 = 0.0

    def cyc(self):
        trel = get_sim_time("ns") - self.t0
        return int(round(trel)) // CLK_NS


async def setup(dut, rx=1):
    env = Env(dut)
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = rx
    dut.PRESETn.value = 0
    await RisingEdge(dut.PCLK)
    env.t0 = get_sim_time("ns")
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    return env


async def do_reset(env, rx=1):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.can_rx_i.value = rx
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def until_fe(env, n):
    trel = get_sim_time("ns") - env.t0
    c = int(round(trel * 1000)) // (CLK_NS * 1000)
    frac = trel - c * CLK_NS
    if n == c and frac < CLK_NS / 2 - 0.01:
        await FallingEdge(env.dut.PCLK)
    elif n == c and abs(frac - CLK_NS / 2) < 0.01:
        await Timer(1, unit="ps")  # AUDIT: already at the falling edge of cycle n (helper could not handle a repeat target); leave ReadOnly, same cycle
    else:
        assert n > c, "until_fe: target " + str(n) + " already passed, now " + str(c)
        await ClockCycles(env.dut.PCLK, n - c)
        await FallingEdge(env.dut.PCLK)
    assert env.cyc() == n


async def wr(env, addr, data):
    """APB write; returns edge index e at which it takes effect; returns at the falling edge of cycle e."""
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    e = env.cyc() + 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    return e


async def wr_burst(env, items):
    """Writes at consecutive edges e, e+1, ...; returns e (now in cycle e+len-1)."""
    dut = env.dut
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = items[0][0]
    dut.PWDATA.value = items[0][1]
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    e = env.cyc() + 1
    for a, d in items[1:]:
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = a
        dut.PWDATA.value = d
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    return e


async def apb_read(env, addr):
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
    return v


async def peek_now(env, addr):
    env.dut.PADDR.value = addr
    await ReadOnly()
    return int(env.dut.PRDATA.value)


async def peek(env, addr):
    await FallingEdge(env.dut.PCLK)
    return await peek_now(env, addr)


async def peek_at(env, n, addr):
    await until_fe(env, n)
    return await peek_now(env, addr)


async def wait_for(env, addr, pred, timeout, step=4, what=""):
    start = env.cyc()
    while True:
        v = await peek(env, addr)
        if pred(v):
            return v
        assert env.cyc() - start < timeout, "timeout waiting for " + what + " last=" + hex(v)
        if step > 1:
            await ClockCycles(env.dut.PCLK, step - 1)


async def wait_state(env, ch, st, timeout=3000):
    return await wait_for(env, CH[ch] + STATUS, lambda v: ((v >> 8) & 0xF) == st, timeout,
                          step=2, what="state " + str(st) + " ch" + str(ch))


async def config(env, ch, mode=0, btr=BTR_FAST, amask=0xFFFFFFFF, acode=0, errcnt=None):
    b = CH[ch]
    await wr(env, b + BTR, btr)
    await wr(env, b + AMASK, amask)
    await wr(env, b + ACODE, acode)
    if errcnt is not None:
        await wr(env, b + ERRCNT, errcnt)
    if mode:
        await wr(env, b + MODE, mode | 1)
    return await wr(env, b + MODE, mode)


async def load_tx(env, ch, txid, dlc, d0, d1):
    b = CH[ch]
    await wr(env, b + TXID, txid)
    await wr(env, b + TXDLC, dlc)
    await wr(env, b + TXDATA0, d0)
    await wr(env, b + TXDATA1, d1)


async def check_rx(env, ch, txid, dlc, d0, d1):
    b = CH[ch]
    lo, hi = rx_data(txid, dlc, d0, d1)
    v = await peek(env, b + RXID)
    assert v == id_word(txid), "RXID " + hex(v) + " exp " + hex(id_word(txid))
    v = await peek(env, b + RXDLC)
    assert v == (dlc & 0xF), "RXDLC " + hex(v)
    v = await peek(env, b + RXDATA0)
    assert v == lo, "RXDATA0 " + hex(v) + " exp " + hex(lo)
    v = await peek(env, b + RXDATA1)
    assert v == hi, "RXDATA1 " + hex(v) + " exp " + hex(hi)


async def check_rx_empty(env, ch):
    b = CH[ch]
    for off in (RXID, RXDLC, RXDATA0, RXDATA1):
        v = await peek(env, b + off)
        assert v == 0, "RX reg not 0 while empty: " + hex(off) + " " + hex(v)


RESET_VALS = {MODE: 1, CMD: 0, STATUS: 0, BTR: 0x2281, ERRCNT: 0, ECC: 0, ALC: 0, RECOV: 0,
              IRQST: 0, IRQEN: 0, ACODE: 0, AMASK: 0, TXID: 0, TXDLC: 0, TXDATA0: 0,
              TXDATA1: 0, RXID: 0, RXDLC: 0, RXDATA0: 0, RXDATA1: 0}


def unlisted_addrs():
    a = []
    for c in (0, 1):
        for o in range(0x50, 0x100, 4):
            a.append(CH[c] + o)
    for o in range(0x08, 0x100, 4):
        a.append(0x200 + o)
    for blk in (0x03, 0x04, 0x10, 0x80, 0xFF):
        for o in (0x00, 0x04, 0x08, 0x0C, 0x28, 0x40):
            a.append((blk << 8) | o)
    return a


# ---------------------------------------------------------------- tests
@cocotb.test()
async def test_reset_values(dut):
    env = await setup(dut)
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    for ch in (0, 1):
        for off, val in RESET_VALS.items():
            v = await apb_read(env, CH[ch] + off)
            assert v == val, "ch" + str(ch) + " off " + hex(off) + " = " + hex(v)
    assert await apb_read(env, VERSION) == VERSION_VAL
    assert await apb_read(env, IRQSUM) == 0
    for a in unlisted_addrs():
        v = await peek(env, a)
        assert v == 0, "unlisted " + hex(a) + " = " + hex(v)
    assert await peek(env, 0xFFFF0203) == VERSION_VAL
    assert await peek(env, 0x12340001) == 1
    assert await peek(env, 0x0000010E) == 0x2281
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1

    # asynchronous reset
    await wr(env, CH[0] + ACODE, 0xDEADBEEF)
    await wr(env, CH[1] + IRQEN, 0x3FF)
    await wr(env, CH[0] + MODE, 0)
    assert await peek(env, CH[0] + ACODE) == 0xDEADBEEF
    assert await peek(env, CH[0] + MODE) == 0
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = CH[0] + ACODE
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    dut.PADDR.value = CH[0] + MODE
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 1
    dut.PADDR.value = CH[1] + IRQEN
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await peek(env, CH[0] + MODE) == 1
    assert await peek(env, CH[0] + ACODE) == 0


@cocotb.test()
async def test_register_access(dut):
    env = await setup(dut)
    rng = random.Random(1234)
    masks = {BTR: 0x37FFF, IRQEN: 0x3FF, ACODE: 0xFFFFFFFF, AMASK: 0xFFFFFFFF,
             TXID: 0x7FFFFFFF, TXDLC: 0xF, TXDATA0: 0xFFFFFFFF, TXDATA1: 0xFFFFFFFF}
    for ch in (0, 1):
        b = CH[ch]
        for off, m in masks.items():
            for val in (0xFFFFFFFF, rng.getrandbits(32), 0):
                await wr(env, b + off, val)
                v = await peek(env, b + off)
                assert v == (val & m), "ch" + str(ch) + " " + hex(off) + " wrote " + hex(val) + " read " + hex(v)
    exp = [{}, {}]
    for ch in (0, 1):
        for off, m in masks.items():
            val = rng.getrandbits(32)
            await wr(env, CH[ch] + off, val)
            exp[ch][off] = val & m
    for ch in (0, 1):
        for off, ev in exp[ch].items():
            assert await peek(env, CH[ch] + off) == ev
    # read-only / write-only registers
    for ch in (0, 1):
        b = CH[ch]
        for off in (STATUS, ECC, ALC, RECOV, RXID, RXDLC, RXDATA0, RXDATA1, CMD, IRQST):
            await wr(env, b + off, 0xFFFFFFFF)
        for off in (STATUS, ECC, ALC, RECOV, RXID, RXDLC, RXDATA0, RXDATA1, CMD, IRQST, ERRCNT):
            v = await peek(env, b + off)
            assert v == 0, "ch" + str(ch) + " " + hex(off) + " = " + hex(v)
    await wr(env, VERSION, 0)
    await wr(env, IRQSUM, 0xFFFFFFFF)
    assert await peek(env, VERSION) == VERSION_VAL
    assert await peek(env, IRQSUM) == 0
    # MODE in reset mode
    await wr(env, CH[0] + MODE, 0xFFFFFFFF)
    assert await peek(env, CH[0] + MODE) == 7
    assert await peek(env, CH[1] + MODE) == 1
    await wr(env, CH[0] + MODE, 0xFFFFFFF9)
    assert await peek(env, CH[0] + MODE) == 1
    # aliases
    await wr(env, 0xFFFF0000 | (CH[0] + ACODE) | 3, 0x11223344)
    exp[0][ACODE] = 0x11223344
    await wr(env, 0x00010000 | (CH[1] + TXDLC) | 1, 0x5)
    exp[1][TXDLC] = 5
    assert await peek(env, CH[0] + ACODE) == 0x11223344
    assert await peek(env, 0xABCD0000 | (CH[1] + TXDLC) | 2) == 5
    # unmapped writes have no effect
    for a in unlisted_addrs():
        await wr(env, a, 0xFFFFFFFF)
    for ch in (0, 1):
        for off, ev in exp[ch].items():
            v = await peek(env, CH[ch] + off)
            assert v == ev, "after unmapped writes ch" + str(ch) + " " + hex(off) + " = " + hex(v)
        for off in (MODE,):
            assert await peek(env, CH[ch] + off) == 1
        for off in (STATUS, ERRCNT, IRQST, ECC, ALC, RECOV):
            assert await peek(env, CH[ch] + off) == 0
    for a in unlisted_addrs():
        assert await peek(env, a) == 0
    assert await peek(env, VERSION) == VERSION_VAL
    assert await peek(env, IRQSUM) == 0
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_mode_register(dut):
    env = await setup(dut, rx=1)
    b = CH[0]
    await wr(env, b + BTR, BTR_FAST)
    await wr(env, b + MODE, 0x3)
    assert await peek_now(env, b + STATUS) == 0
    assert await peek(env, b + MODE) == 3
    await wr(env, b + MODE, 0x4)
    assert await peek_now(env, b + STATUS) == 0x100
    assert await peek(env, b + MODE) == 4
    await wr(env, b + MODE, 0x2)
    assert await peek(env, b + MODE) == 4
    await wr(env, b + MODE, 0x3)
    assert await peek_now(env, b + STATUS) == 0
    assert await peek(env, b + MODE) == 5
    await wr(env, b + MODE, 0x2)
    assert await peek_now(env, b + STATUS) == 0x100
    assert await peek(env, b + MODE) == 2
    await wr(env, b + MODE, 0x5)
    assert await peek_now(env, b + STATUS) == 0
    assert await peek(env, b + MODE) == 3
    await wr(env, b + MODE, 0x1)
    assert await peek(env, b + MODE) == 1
    await wr(env, b + MODE, 0x0)
    assert await peek_now(env, b + STATUS) == 0x100
    await wait_state(env, 0, 2, 400)
    assert await peek(env, b + RECOV) == 0
    await wr(env, b + MODE, 0x6)
    assert await peek(env, b + MODE) == 0
    await wr(env, b + MODE, 0x7)
    assert await peek(env, b + MODE) == 1
    assert await peek(env, CH[1] + MODE) == 1
    # bus-off when leaving reset
    c = CH[1]
    await wr(env, c + ERRCNT, 300)
    await wr(env, c + MODE, 0)
    assert await peek_now(env, c + STATUS) == 0x950
    await wr(env, c + MODE, 1)
    assert await peek_now(env, c + STATUS) == 0x050
    await wr(env, c + ERRCNT, 255)
    await wr(env, c + MODE, 0)
    assert await peek_now(env, c + STATUS) == 0x130


@cocotb.test()
async def test_errcnt_status_irq(dut):
    env = await setup(dut, rx=1)
    b = CH[0]
    cases = [(95, 0), (96, 0), (95, 0), (0, 96), (0, 95), (127, 0), (128, 0), (127, 0),
             (0, 127), (0, 128), (255, 255), (256, 0), (255, 0), (511, 255), (0, 0),
             (300, 10), (96, 128), (257, 128), (0, 0)]
    prev = (0, 0, 0)
    for tec, rec in cases:
        await wr(env, b + ERRCNT, tec | (rec << 16) | 0xFF00FE00)
        assert await peek_now(env, b + IRQST) == 0
        ew, ep, bo = err_flags(tec, rec)
        expirq = ((1 if ew != prev[0] else 0) << 6) | ((1 if ep != prev[1] else 0) << 7) | \
                 ((1 if bo != prev[2] else 0) << 8)
        v = await peek(env, b + IRQST)
        assert v == expirq, str((tec, rec)) + " IRQST " + hex(v) + " exp " + hex(expirq)
        v = await peek(env, b + ERRCNT)
        assert v == (tec | (rec << 16)), "ERRCNT " + hex(v)
        v = await peek(env, b + STATUS)
        assert v == ((ew << 4) | (ep << 5) | (bo << 6)), str((tec, rec)) + " STATUS " + hex(v)
        await wr(env, b + IRQST, 0x3FF)
        assert await peek(env, b + IRQST) == 0
        prev = (ew, ep, bo)
    # IRQ pin / IRQSUM / W1C
    await wr(env, b + IRQEN, 1 << 6)
    await wr(env, b + ERRCNT, 100)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(env, b + IRQST) == 0x40
    assert int(dut.IRQ.value) == 1
    assert await peek(env, IRQSUM) == 1
    await wr(env, b + IRQEN, 0x3FF & ~(1 << 6))
    assert await peek(env, IRQSUM) == 0
    assert int(dut.IRQ.value) == 0
    await wr(env, b + IRQST, 0)
    assert await peek(env, b + IRQST) == 0x40
    await wr(env, b + IRQEN, 0x3FF)
    assert await peek(env, IRQSUM) == 1
    assert int(dut.IRQ.value) == 1
    await wr(env, b + IRQST, 0x40)
    assert await peek(env, b + IRQST) == 0
    assert int(dut.IRQ.value) == 0
    assert await peek(env, IRQSUM) == 0
    c = CH[1]
    await wr(env, c + IRQEN, 1 << 8)
    await wr(env, c + ERRCNT, 300)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(env, c + IRQST) == 0x140
    assert await peek(env, IRQSUM) == 2
    assert int(dut.IRQ.value) == 1
    await wr(env, c + IRQST, 0x40)
    assert await peek(env, c + IRQST) == 0x100
    assert int(dut.IRQ.value) == 1
    await wr(env, c + IRQST, 0x100)
    assert await peek(env, c + IRQST) == 0
    assert int(dut.IRQ.value) == 0
    # ERRCNT / BTR writes ignored outside reset mode
    await wr(env, b + MODE, 0)
    await wr(env, b + ERRCNT, 5)
    await wr(env, b + BTR, 0x1)
    assert await peek(env, b + ERRCNT) == 100
    assert await peek(env, b + BTR) == 0x2281
    await wr(env, b + MODE, 1)
    await wr(env, b + ERRCNT, 7 | (9 << 16))
    assert await peek(env, b + ERRCNT) == (7 | (9 << 16))


@cocotb.test()
async def test_commands(dut):
    env = await setup(dut, rx=0)
    b = CH[0]
    await wr(env, b + CMD, 1)
    assert await peek_now(env, b + STATUS) == 0
    assert await peek(env, b + STATUS) == 0
    await wr(env, b + MODE, 3)
    await wr(env, b + MODE, 2)
    assert await peek(env, b + MODE) == 2
    await wr(env, b + CMD, 1)
    assert (await peek(env, b + STATUS)) & 0xF == 0
    await wr(env, b + MODE, 1)
    await wr(env, b + MODE, 0)
    assert await peek(env, b + MODE) == 0
    await load_tx(env, 0, 0x12345678, 5, 0x11223344, 0x55667788)
    await wr(env, b + CMD, 3)
    assert await peek_now(env, b + STATUS) == 0x101
    await ClockCycles(dut.PCLK, 60)
    assert await peek(env, b + STATUS) == 0x101
    assert await peek(env, b + IRQST) == 0
    await load_tx(env, 0, 0x0BADBEEF, 9, 0xAAAAAAAA, 0xBBBBBBBB)
    assert await peek(env, b + TXID) == 0x12345678
    assert await peek(env, b + TXDLC) == 5
    assert await peek(env, b + TXDATA0) == 0x11223344
    assert await peek(env, b + TXDATA1) == 0x55667788
    await wr(env, b + CMD, 1)
    assert await peek(env, b + STATUS) == 0x101
    # abort timing
    await wr(env, b + CMD, 2)
    assert await peek_now(env, b + STATUS) == 0x105
    assert await peek(env, b + STATUS) == 0x100
    assert await peek(env, b + IRQST) == 0x4
    await wr(env, b + IRQST, 0x4)
    assert await peek(env, b + IRQST) == 0
    await wr(env, b + CMD, 1)
    await wr(env, b + CMD, 2)
    assert await peek_now(env, b + IRQST) == 0
    assert await peek(env, b + IRQST) == 0x4
    await wr(env, b + IRQST, 0x3FF)
    await load_tx(env, 0, 0x0BADBEEF, 9, 0xAAAAAAAA, 0xBBBBBBBB)
    assert await peek(env, b + TXID) == 0x0BADBEEF
    assert await peek(env, b + TXDLC) == 9
    # abort without request
    await wr(env, b + CMD, 2)
    assert await peek_now(env, b + STATUS) == 0x100
    assert await peek(env, b + STATUS) == 0x100
    assert await peek(env, b + IRQST) == 0
    # TXREQ at e, ABORT at e+1
    await wr_burst(env, [(b + CMD, 1), (b + CMD, 2)])
    assert await peek_now(env, b + STATUS) == 0x105
    assert await peek(env, b + STATUS) == 0x100
    assert await peek(env, b + IRQST) == 0x4
    await wr(env, b + IRQST, 0x3FF)
    # ABORT at e, TXREQ at e+1 (ignored)
    await wr(env, b + CMD, 1)
    await wr_burst(env, [(b + CMD, 2), (b + CMD, 1)])
    assert await peek_now(env, b + STATUS) == 0x100
    assert await peek(env, b + STATUS) == 0x100
    assert await peek(env, b + IRQST) == 0x4
    await wr(env, b + IRQST, 0x3FF)
    # ABORT at e, TXID write at e+1 ignored
    await wr(env, b + CMD, 1)
    await wr_burst(env, [(b + CMD, 2), (b + TXID, 0x777)])
    assert await peek(env, b + TXID) == 0x0BADBEEF
    assert await peek(env, b + STATUS) == 0x100
    await wr(env, b + TXID, 0x777)
    assert await peek(env, b + TXID) == 0x777
    await wr(env, b + IRQST, 0x3FF)
    # entering reset clears TXREQ
    await wr(env, b + CMD, 1)
    assert await peek(env, b + STATUS) == 0x101
    await wr(env, b + MODE, 1)
    assert await peek_now(env, b + STATUS) == 0
    assert await peek(env, b + MODE) == 1
    await wr(env, b + CMD, 2)
    assert await peek(env, b + STATUS) == 0
    assert await peek(env, b + IRQST) == 0
    await wr(env, b + CMD, 4)
    assert await peek(env, b + STATUS) == 0
    # integration with dominant bus never completes
    await wr(env, b + MODE, 0)
    await ClockCycles(dut.PCLK, 300)
    assert await peek(env, b + RECOV) == 0
    assert await peek(env, b + STATUS) == 0x100


@cocotb.test()
async def test_integration_timing(dut):
    env = await setup(dut)
    cases = [BTR_FAST, mkbtr(2, 1, 3, 0, 3), mkbtr(4, 7, 7, 7, 2), mkbtr(0, 0, 0, 1, 0),
             mkbtr(1, 0, 0, 0, 0), 0x2281]
    for btr in cases:
        await do_reset(env, 1)
        await wr(env, BTR, btr)
        assert await peek(env, BTR) == btr
        q = (btr & 0x3F) + 1
        prop = ((btr >> 6) & 7) + 1
        p1 = ((btr >> 9) & 7) + 1
        ps2f = (btr >> 12) & 7
        p2 = ps2f + 1 if ps2f >= 1 else 2
        L = await wr(env, MODE, 0)
        assert await peek_now(env, STATUS) == 0x100
        first = L + (1 + prop + p1) * q
        bitc = (1 + prop + p1 + p2) * q
        for j in range(11):
            sp = first + j * bitc
            if j < 10:
                v = await peek_at(env, sp - 1, RECOV)
                assert v == j, "btr " + hex(btr) + " before sp " + str(j) + ": " + hex(v)
                v = await peek_at(env, sp, RECOV)
                assert v == j + 1, "btr " + hex(btr) + " at sp " + str(j) + ": " + hex(v)
            else:
                assert await peek_at(env, sp - 2, RECOV) == 10
                assert await peek_at(env, sp - 1, STATUS) == 0x100
                assert await peek_at(env, sp, STATUS) == 0x200
                assert await peek_at(env, sp + 1, RECOV) == 0


@cocotb.test()
async def test_busoff_recovery(dut):
    env = await setup(dut, rx=1)
    b = CH[0]
    await wr(env, b + BTR, BTR_FAST)
    await wr(env, b + ERRCNT, 256 | (50 << 16))
    await ClockCycles(dut.PCLK, 2)
    assert await peek(env, b + IRQST) == 0x140
    assert await peek(env, b + STATUS) == 0x50
    await wr(env, b + IRQST, 0x3FF)
    L = await wr(env, b + MODE, 0)
    assert await peek_now(env, b + STATUS) == 0x950

    def sp(s):
        return L + 7 + 10 * (s - 1)

    def f(s):
        return ((s // 11) << 8) | (s % 11)

    assert await peek_at(env, L + 6, RECOV) == 0
    for s in (1, 2, 10, 11, 12, 22, 100, 1407):
        v = await peek_at(env, sp(s) - 1, RECOV)
        assert v == f(s - 1), "s=" + str(s) + " before: " + hex(v)
        v = await peek_at(env, sp(s), RECOV)
        assert v == f(s), "s=" + str(s) + " at: " + hex(v)
        if s == 100:
            assert await peek_at(env, sp(s) + 3, ERRCNT) == (256 | (50 << 16))
            assert await peek_at(env, sp(s) + 4, STATUS) == 0x950
    assert await peek_at(env, sp(1408) - 1, STATUS) == 0x950
    assert await peek_at(env, sp(1408), STATUS) == 0x200
    assert await peek(env, b + ERRCNT) == 0
    assert await peek(env, b + RECOV) == 0
    assert await peek(env, b + IRQST) == 0x140

    # a dominant bit restarts RUN only
    await do_reset(env, 1)
    await wr(env, b + BTR, BTR_FAST)
    await wr(env, b + ERRCNT, 256)
    await wr(env, b + MODE, 0)
    await wait_for(env, b + RECOV, lambda v: v == ((1 << 8) | 5), 3000, step=2, what="recov 1/5")
    await FallingEdge(dut.PCLK)
    c = env.cyc()
    dut.can_rx_i.value = 0
    await until_fe(env, c + 30)
    dut.can_rx_i.value = 1
    v = await peek_at(env, c + 32, RECOV)
    assert v == (1 << 8), "RECOV after dominant " + hex(v)
    assert await peek(env, b + ERRCNT) == 256


@cocotb.test()
async def test_loopback(dut):
    env = await setup(dut, rx=1)
    rng = random.Random(42)
    b = CH[0]
    await config(env, 0, mode=4, errcnt=3 | (7 << 16))
    await config(env, 1, mode=0)
    assert await peek(env, b + MODE) == 4
    await wait_state(env, 0, 2)
    await wait_state(env, 1, 2)
    await wr(env, b + IRQST, 0x3FF)
    seen = []

    async def watch(sig):
        await FallingEdge(sig)
        seen.append(1)

    cocotb.start_soon(watch(dut.can0_tx_o))
    cocotb.start_soon(watch(dut.can1_tx_o))

    async def lb_send(txid, dlc, d0, d1):
        await load_tx(env, 0, txid, dlc, d0, d1)
        await wr(env, b + CMD, 1)
        await wait_for(env, b + STATUS, lambda v: (v & 1) == 0, 4000, step=8, what="loopback tx")

    tec = 3
    frames = [
        (0x123 << 18, 8, rng.getrandbits(32), rng.getrandbits(32)),
        ((0x5A5 << 18) | 0x3FFFF, 3, 0xFFFFFFFF, 0xFFFFFFFF),
        ((1 << 30) | 0x1ABCDEF5, 12, rng.getrandbits(32), rng.getrandbits(32)),
        ((3 << 29) | 0x0F0F0F0F, 4, 0x12345678, 0x9ABCDEF0),
        ((1 << 29) | (0x7FF << 18), 0, 0x1, 0x2),
        (0x001 << 18, 0, 0xFFFFFFFF, 0xFFFFFFFF),
        ((1 << 30) | 0x00000000, 5, 0x00000000, 0x0000FF00),
    ]
    for fr in frames:
        await lb_send(*fr)
        v = await peek(env, b + IRQST)
        assert v == 0x3, "IRQST " + hex(v)
        await wr(env, b + IRQST, 0x3FF)
        assert ((await peek(env, b + STATUS)) >> 12) & 7 == 1
        await check_rx(env, 0, *fr)
        tec = max(0, tec - 1)
        v = await peek(env, b + ERRCNT)
        assert v == (tec | (7 << 16)), "ERRCNT " + hex(v)
        assert await peek(env, b + ECC) == 0
        await wr(env, b + CMD, 4)
        assert ((await peek(env, b + STATUS)) >> 12) & 7 == 0
        await check_rx_empty(env, 0)

    # overrun
    ov = []
    for k in range(5):
        fr = (rng.getrandbits(11) << 18, k + 1, rng.getrandbits(32), rng.getrandbits(32))
        ov.append(fr)
        await lb_send(*fr)
        st = await peek(env, b + STATUS)
        assert (st >> 12) & 7 == min(k + 1, 4)
        v = await peek(env, b + IRQST)
        assert v == (0x3 if k < 4 else 0xA), "overrun IRQST " + hex(v)
        await wr(env, b + IRQST, 0x3FF)
    for k in range(4):
        await check_rx(env, 0, *ov[k])
        await wr(env, b + CMD, 4)
        assert ((await peek(env, b + STATUS)) >> 12) & 7 == 3 - k
    await check_rx_empty(env, 0)

    # acceptance filter
    P = (1 << 30) | 0x0C0FFEE0
    w = id_word(P)
    Q = (0x2C3 << 18) | 0x2ABCD
    wq = id_word(Q)
    fcases = [
        (P, w, 0, True),
        (P, w ^ 1, 0, False),
        (P, w ^ 1, 1, True),
        (P, w | (1 << 31), 0, False),
        (P, w | (1 << 31), 1 << 31, True),
        (P, w ^ (1 << 29), 0, False),
        (P, w ^ (1 << 30), 0, False),
        (P, w ^ (1 << 28), 1 << 28, True),
        (Q, wq, 0, True),
        (Q, wq | 1, 0, False),
        (Q, wq ^ (1 << 18), 0, False),
    ]
    for txid, acode, amask, acc in fcases:
        await wr(env, b + ACODE, acode)
        await wr(env, b + AMASK, amask)
        await lb_send(txid, 1, 0xAB, 0)
        v = await peek(env, b + IRQST)
        assert v == (0x3 if acc else 0x2), "filter " + hex(acode) + "/" + hex(amask) + " IRQST " + hex(v)
        await wr(env, b + IRQST, 0x3FF)
        st = await peek(env, b + STATUS)
        assert (st >> 12) & 7 == (1 if acc else 0)
        if acc:
            await check_rx(env, 0, txid, 1, 0xAB, 0)
            await wr(env, b + CMD, 4)
    assert len(seen) == 0, "tx pin went dominant in loopback"
    assert ((await peek(env, CH[1] + STATUS)) >> 12) & 7 == 0
    assert await peek(env, CH[1] + IRQST) == 0
    assert await peek(env, b + ERRCNT) == (7 << 16)


async def capture(env, n, store):
    dut = env.dut
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        store.append((env.cyc(), int(dut.can0_tx_o.value), int(dut.can1_tx_o.value)))


def check_stream(store, stuffed, ack_by_ch1, ch1_never_low=False):
    c0 = {}
    for c, a, x in store:
        c0[c] = a
    zeros0 = [c for c, a, x in store if a == 0]
    assert len(zeros0) > 0, "no SOF seen"
    n0 = min(zeros0)
    exp = stuffed + [1, 1]
    for i, bit in enumerate(exp):
        v = c0[n0 + 10 * i + 5]
        assert v == bit, "tx bit " + str(i) + " = " + str(v) + " exp " + str(bit)
    a = len(stuffed) + 1
    for c, v0, v1 in store:
        if c >= n0 + 10 * len(stuffed):
            assert v0 == 1, "can0 low after CRC at cycle " + str(c)
    zeros1 = sorted([c for c, v0, v1 in store if v1 == 0])
    if ch1_never_low:
        assert zeros1 == [], "can1 went low"
    elif ack_by_ch1:
        assert zeros1 == list(range(n0 + 10 * a + 2, n0 + 10 * a + 12)), "ACK cycles " + str(zeros1)
    return n0


@cocotb.test()
async def test_two_channel_transfer(dut):
    env = await setup(dut, rx=1)
    rng = random.Random(99)
    await config(env, 0)
    await config(env, 1)
    await wait_state(env, 0, 2)
    await wait_state(env, 1, 2)
    frames = [
        (0x000, 8, 0x00FF00FF, 0xFFFFFFFF),
        ((1 << 30) | 0x15555555, 5, rng.getrandbits(32), rng.getrandbits(32)),
        ((1 << 29) | (0x3A5 << 18), 3, 0x1, 0x2),
        ((1 << 30) | 0x1F0000FF, 15, rng.getrandbits(32), rng.getrandbits(32)),
        (0x7FF << 18, 1, 0x00, 0),
    ]
    for fr in frames:
        stuffed, _ = do_stuff(frame_bits(*fr))
        store = []
        t = cocotb.start_soon(capture(env, 10 * (len(stuffed) + 15) + 200, store))
        await load_tx(env, 0, *fr)
        await wr(env, CH[0] + CMD, 1)
        await wait_for(env, CH[0] + STATUS, lambda v: (v & 1) == 0, 4000, step=8, what="tx done")
        await t
        check_stream(store, stuffed, True)
        await wait_state(env, 0, 2)
        await wait_state(env, 1, 2)
        assert await peek(env, CH[0] + STATUS) == 0x200
        assert await peek(env, CH[1] + STATUS) == 0x1200
        assert await peek(env, CH[0] + IRQST) == 0x2
        assert await peek(env, CH[1] + IRQST) == 0x1
        for ch in (0, 1):
            assert await peek(env, CH[ch] + ERRCNT) == 0
            assert await peek(env, CH[ch] + ECC) == 0
            assert await peek(env, CH[ch] + ALC) == 0
        assert ((await peek(env, CH[0] + STATUS)) >> 12) == 0
        await check_rx(env, 1, *fr)
        await wr(env, CH[1] + CMD, 4)
        await wr(env, CH[0] + IRQST, 0x3FF)
        await wr(env, CH[1] + IRQST, 0x3FF)
    # entering reset mode in the middle of a frame
    await load_tx(env, 0, 0x2AA << 18, 8, 0x0, 0x0)
    await wr(env, CH[0] + CMD, 1)
    await wait_for(env, CH[0] + STATUS, lambda v: ((v >> 8) & 0xF) == 5, 400, step=1, what="frame")
    await wr(env, CH[0] + MODE, 1)
    v = await peek_now(env, CH[0] + STATUS)
    assert (v & 0x0F0F) == 0, "STATUS after reset entry " + hex(v)
    assert int(dut.can0_tx_o.value) == 1
    await ClockCycles(dut.PCLK, 300)
    assert await peek(env, CH[0] + IRQST) == 0
    assert await peek(env, CH[0] + ERRCNT) == 0
    assert await peek(env, CH[0] + STATUS) == 0


@cocotb.test()
async def test_ack_error_passive(dut):
    env = await setup(dut, rx=1)
    b = CH[0]
    await config(env, 0)
    await wait_state(env, 0, 2)
    await load_tx(env, 0, 0x055 << 18, 1, 0xA5, 0)
    await wr(env, b + CMD, 1)
    await wait_for(env, b + ECC, lambda v: v != 0, 3000, step=2, what="first error")
    assert await peek(env, b + ERRCNT) == 8
    assert await peek(env, b + ECC) == 0xC
    assert await peek(env, b + IRQST) == 0x20
    v = await peek(env, b + STATUS)
    assert v == 0x709, "STATUS in error frame " + hex(v)
    await wait_for(env, b + ERRCNT, lambda v: (v & 0x1FF) >= 128, 25000, step=16, what="TEC 128")
    assert await peek(env, b + ERRCNT) == 128
    st = await peek(env, b + STATUS)
    assert (st & 0x71) == 0x31
    await ClockCycles(dut.PCLK, 3000)
    assert await peek(env, b + ERRCNT) == 128
    assert await peek(env, b + ECC) == 0xC
    assert await peek(env, b + IRQST) == 0xE0
    assert (await peek(env, b + STATUS)) & 1 == 1
    await wr(env, b + CMD, 2)
    await wait_for(env, b + STATUS, lambda v: (v & 0x7) == 0, 3000, step=2, what="abort")
    v = await peek(env, b + IRQST)
    assert (v & 0x6) == 0x4
    assert await peek(env, b + ERRCNT) == 128
    await ClockCycles(dut.PCLK, 1500)
    assert await peek(env, b + ERRCNT) == 128
    assert ((await peek(env, b + STATUS)) >> 8) & 0xF == 2


@cocotb.test()
async def test_listen_only_rx(dut):
    env = await setup(dut, rx=1)
    rng = random.Random(5)
    await config(env, 0)
    await config(env, 1, mode=2)
    assert await peek(env, CH[1] + MODE) == 2
    await wait_state(env, 0, 2)
    await wait_state(env, 1, 2)
    await wr(env, CH[1] + CMD, 1)
    assert (await peek(env, CH[1] + STATUS)) & 1 == 0
    fr = ((1 << 30) | 0x0369CF12, 6, rng.getrandbits(32), rng.getrandbits(32))
    stuffed, _ = do_stuff(frame_bits(*fr))
    a = len(stuffed) + 1
    store = []
    t = cocotb.start_soon(capture(env, 10 * (len(stuffed) + 15) + 200, store))

    async def ack_driver():
        while True:
            await FallingEdge(dut.PCLK)
            if int(dut.can0_tx_o.value) == 0:
                break
        n0 = env.cyc()
        await until_fe(env, n0 + 10 * a + 1)
        dut.can_rx_i.value = 0
        await until_fe(env, n0 + 10 * a + 10)
        dut.can_rx_i.value = 1

    cocotb.start_soon(ack_driver())
    await load_tx(env, 0, *fr)
    await wr(env, CH[0] + CMD, 1)
    await wait_for(env, CH[0] + STATUS, lambda v: (v & 1) == 0, 4000, step=8, what="tx done")
    await t
    check_stream(store, stuffed, False, ch1_never_low=True)
    await wait_state(env, 0, 2)
    await wait_state(env, 1, 2)
    assert await peek(env, CH[0] + IRQST) == 0x2
    assert await peek(env, CH[1] + IRQST) == 0x1
    for ch in (0, 1):
        assert await peek(env, CH[ch] + ERRCNT) == 0
        assert await peek(env, CH[ch] + ECC) == 0
    assert await peek(env, CH[1] + STATUS) == 0x1200
    await check_rx(env, 1, *fr)


async def drive_bits(env, bits):
    dut = env.dut
    await FallingEdge(dut.PCLK)
    out = []
    for v in bits:
        dut.can_rx_i.value = v
        await ClockCycles(dut.PCLK, 5)
        await ReadOnly()
        out.append(int(dut.can1_tx_o.value))
        await ClockCycles(dut.PCLK, 5)
        await FallingEdge(dut.PCLK)
    return out


@cocotb.test()
async def test_external_frames(dut):
    env = await setup(dut, rx=1)
    rng = random.Random(77)
    b = CH[1]
    await config(env, 1)
    await wait_state(env, 1, 2)
    TAIL = [1] * 10
    IDLE = [1] * 30
    fifo = []

    def zeros_at(n, idxs):
        e = [1] * n
        for i in idxs:
            e[i] = 0
        return e

    async def after(exp_irq, exp_ecc, exp_rec, exp_cnt):
        await wait_state(env, 1, 2, 500)
        v = await peek(env, b + IRQST)
        assert v == exp_irq, "IRQST " + hex(v) + " exp " + hex(exp_irq)
        await wr(env, b + IRQST, 0x3FF)
        v = await peek(env, b + ECC)
        assert v == exp_ecc, "ECC " + hex(v) + " exp " + hex(exp_ecc)
        v = await peek(env, b + ERRCNT)
        assert v == (exp_rec << 16), "ERRCNT " + hex(v) + " exp REC " + str(exp_rec)
        v = await peek(env, b + STATUS)
        assert v == (0x200 | (exp_cnt << 12)), "STATUS " + hex(v)

    # 1 valid A
    A = (0x1A5 << 18, 2, 0x0000BEEF, 0)
    st, _ = do_stuff(frame_bits(*A))
    bits = st + TAIL + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), [len(st) + 1]), "A ack"
    fifo.append(A)
    await after(0x1, 0, 0, 1)
    # 2 bad CRC
    B = (0x0F0 << 18, 3, 0x123456, 0)
    fb = frame_bits(*B)
    fb[-1] ^= 1
    st, _ = do_stuff(fb)
    bits = st + TAIL + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), range(len(st) + 3, len(st) + 9)), "B flag"
    await after(0x20, 0x5, 1, 1)
    # 3 valid C, extended, dominant SRR
    C = ((1 << 30) | 0x0ABCDEF1, 8, rng.getrandbits(32), rng.getrandbits(32))
    st, _ = do_stuff(frame_bits(*C, srr=0))
    bits = st + TAIL + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), [len(st) + 1]), "C ack"
    fifo.append(C)
    await after(0x1, 0x5, 0, 2)
    # 4 stuff error
    D = (0x000, 0, 0, 0)
    st, sidx = do_stuff(frame_bits(*D))
    k = sidx[0]
    bits = st[:k] + [st[k - 1]] + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), range(k + 1, k + 7)), "D flag"
    await after(0x20, 0x2, 1, 2)
    # 5 form error at CRC delimiter
    E = (0x321 << 18, 1, 0x77, 0)
    st, _ = do_stuff(frame_bits(*E))
    bits = st + [0] + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), range(len(st) + 1, len(st) + 7)), "E flag"
    await after(0x20, 0x3, 2, 2)
    # 6 valid F (extended remote), EOF bit 7 dominant -> overload
    F = ((3 << 29) | 0x00000055, 7, 0xFFFFFFFF, 0xFFFFFFFF)
    st, _ = do_stuff(frame_bits(*F))
    bits = st + [1, 1, 1] + [1] * 6 + [0] + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), [len(st) + 1] + list(range(len(st) + 10, len(st) + 16))), "F"
    fifo.append(F)
    await after(0x201, 0x3, 1, 3)
    # 7 valid G (DLC 9), intermission bit 1 dominant -> overload
    G = (0x7F0 << 18, 9, rng.getrandbits(32), rng.getrandbits(32))
    st, _ = do_stuff(frame_bits(*G))
    bits = st + TAIL + [0] + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), [len(st) + 1] + list(range(len(st) + 11, len(st) + 17))), "G"
    fifo.append(G)
    await after(0x201, 0x3, 0, 4)
    # 8 rejected H, 9 accepted I -> overrun
    I = (0x222 << 18, 1, 0x5A, 0)
    H = (0x111 << 18, 1, 0x5A, 0)
    await wr(env, b + AMASK, 0)
    await wr(env, b + ACODE, id_word(I[0]))  # AUDIT: I is a frame tuple; id_word takes the TXID word
    st, _ = do_stuff(frame_bits(*H))
    bits = st + TAIL + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), [len(st) + 1]), "H ack"
    await after(0x0, 0x3, 0, 4)
    st, _ = do_stuff(frame_bits(*I))
    bits = st + TAIL + IDLE
    s = await drive_bits(env, bits)
    assert s == zeros_at(len(bits), [len(st) + 1]), "I ack"
    await after(0x8, 0x3, 0, 4)
    for k in range(4):
        await check_rx(env, 1, *fifo[k])
        await wr(env, b + CMD, 4)
    await check_rx_empty(env, 1)
    assert ((await peek(env, b + STATUS)) >> 12) & 7 == 0
    assert await peek(env, CH[0] + STATUS) == 0


@cocotb.test()
async def test_arbitration(dut):
    env = await setup(dut, rx=0)
    rng = random.Random(2024)
    cases = [
        (0x100 << 18, 0x0F0 << 18),
        (0x2AA << 18, (1 << 30) | (0x2AA << 18) | 0x1234),
        ((1 << 30) | 0x0ABCCE12, (1 << 30) | 0x0ABCDE12),
        ((1 << 29) | (0x155 << 18), 0x155 << 18),
        ((3 << 29) | 0x1234567, (1 << 30) | 0x1234567),
        ((1 << 29) | (0x3C3 << 18), (1 << 30) | (0x3C3 << 18) | 5),
        (0x3FF << 18, 0x400 << 18),
        ((1 << 30) | 0x1F00F0F0, (1 << 30) | 0x1F00F0F1),
    ]
    for t0, t1 in cases:
        fr = [(t0, rng.randrange(0, 9), rng.getrandbits(32), rng.getrandbits(32)),
              (t1, rng.randrange(0, 9), rng.getrandbits(32), rng.getrandbits(32))]
        f0 = frame_bits(*fr[0])
        f1 = frame_bits(*fr[1])
        i = 1
        while f0[i] == f1[i]:
            i += 1
        loser = 0 if f0[i] == 1 else 1
        alc = i - 1
        arb_len = 32 if ((fr[loser][0] >> 30) & 1) else 12
        assert alc < arb_len
        winner = 1 - loser
        await do_reset(env, 0)
        for ch in (0, 1):
            await wr(env, CH[ch] + BTR, BTR_FAST)
            await wr(env, CH[ch] + AMASK, 0xFFFFFFFF)
            await load_tx(env, ch, *fr[ch])
        L0 = await wr(env, CH[0] + MODE, 0)
        await until_fe(env, L0 + 7)
        L1 = await wr(env, CH[1] + MODE, 0)
        assert L1 == L0 + 10
        await wr(env, CH[0] + CMD, 1)
        await wr(env, CH[1] + CMD, 1)
        assert (await peek(env, CH[0] + STATUS)) & 1 == 1
        assert (await peek(env, CH[1] + STATUS)) & 1 == 1
        await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = 1
        for ch in (0, 1):
            await wait_for(env, CH[ch] + STATUS, lambda v: (v & 1) == 0, 8000, step=8, what="arb tx")
        await wait_state(env, 0, 2)
        await wait_state(env, 1, 2)
        v = await peek(env, CH[loser] + ALC)
        assert v == alc, "ALC " + str(v) + " exp " + str(alc)
        assert await peek(env, CH[winner] + ALC) == 0
        v = await peek(env, CH[loser] + IRQST)
        assert v == 0x13, "loser IRQST " + hex(v)
        v = await peek(env, CH[winner] + IRQST)
        assert v == 0x3, "winner IRQST " + hex(v)
        for ch in (0, 1):
            assert await peek(env, CH[ch] + ECC) == 0
            assert await peek(env, CH[ch] + ERRCNT) == 0
            assert await peek(env, CH[ch] + STATUS) == 0x1200
            await check_rx(env, ch, *fr[1 - ch])
