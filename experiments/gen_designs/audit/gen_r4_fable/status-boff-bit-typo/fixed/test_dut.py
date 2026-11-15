import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

CLK_NS = 10

(MODE, CMD, STATUS, BTR, ERRCNT, ALC, INTF, INTE, ACODE, AMASK, TXID, TXDLC,
 TXD0, TXD1, RXID, RXDLC, RXD0, RXD1, ERRCAP) = range(0, 0x4C, 4)
GINT = 0x200
VERSION = 0x204
ST_IDLE = 0x100C0
M32 = 0xFFFFFFFF

RESET_VALS = {MODE: 1, STATUS: 0x80, BTR: 0x00011300}


# ----------------------------------------------------------------------------
# basic helpers (all of them return just after a falling edge of PCLK)
# ----------------------------------------------------------------------------
async def init(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)


async def fall(dut, n=1):
    if n <= 0:
        return
    await ClockCycles(dut.PCLK, n)
    await FallingEdge(dut.PCLK)


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, "step")
    return int(dut.PRDATA.value)


async def rd(dut, addr):
    await FallingEdge(dut.PCLK)
    return await peek(dut, addr)


async def apb_write(dut, addr, data):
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


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, "step")
    value = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def b2b_write(dut, a1, d1, a2, d2):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = a1
    dut.PWDATA.value = d1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = a2
    dut.PWDATA.value = d2
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def wait_bits(dut, addr, mask, val, limit=3000, step=8):
    n = 0
    while True:
        v = await rd(dut, addr)
        if (v & mask) == val:
            return v
        assert n < limit, "timeout waiting on reg 0x%x mask 0x%x val 0x%x (got 0x%x)" % (addr, mask, val, v)
        await fall(dut, step)
        n += step + 1


async def wait_idle(dut, ch, limit=1500):
    return await wait_bits(dut, 0x100 * ch + STATUS, 0xF0000, 0x10000, limit)


async def goto(dut, t0, c):
    cur = int(round((get_sim_time("ns") - t0) / CLK_NS))
    assert c >= cur, "internal: goto in the past"
    await fall(dut, c - cur)


def mon_pin(sig):
    lows = []

    async def run():
        while True:
            await FallingEdge(sig)
            lows.append([get_sim_time("ns"), None])
            await RisingEdge(sig)
            lows[-1][1] = get_sim_time("ns")

    cocotb.start_soon(run())
    return lows


def width(low):
    assert low[1] is not None, "pin still low"
    return low[1] - low[0]


def chk_pulse(low, t, w):
    assert t + 5 <= low[0] <= t + 35, "pulse start %r not near %r" % (low[0], t)
    assert abs(width(low) - w) < 0.5, "pulse width %r != %r" % (width(low), w)


# ----------------------------------------------------------------------------
# reference model of a frame
# ----------------------------------------------------------------------------
def crc15(bits):
    crc = 0
    for b in bits:
        nxt = b ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc


def stuff(raw):
    out = []
    last = None
    cnt = 0
    for b in raw:
        out.append(b)
        if b == last:
            cnt += 1
        else:
            last = b
            cnt = 1
        if cnt == 5:
            out.append(1 - b)
            last = 1 - b
            cnt = 1
    return out


def frame(ide, rtr, idf, dlc, data=(), crc_xor=0):
    d = (list(data) + [0] * 8)[:8]
    raw = [0]
    raw += [(idf >> i) & 1 for i in range(28, 17, -1)]
    if ide:
        raw += [1, 1]
        raw += [(idf >> i) & 1 for i in range(17, -1, -1)]
        raw += [rtr, 0, 0]
    else:
        raw += [rtr, 0, 0]
    raw += [(dlc >> i) & 1 for i in range(3, -1, -1)]
    n = 0 if rtr else min(dlc, 8)
    for k in range(n):
        raw += [(d[k] >> i) & 1 for i in range(7, -1, -1)]
    crc = crc15(raw) ^ crc_xor
    raw += [(crc >> i) & 1 for i in range(14, -1, -1)]
    st = stuff(raw)
    tx8 = 0
    for k in range(8):
        tx8 |= d[k] << (8 * k)
    rx8 = 0
    for k in range(n):
        rx8 |= d[k] << (8 * k)
    return {
        "st": st,
        "txid": (ide << 30) | (rtr << 29) | (idf & 0x1FFFFFFF),
        "rxid": (ide << 30) | (rtr << 29) | ((idf & 0x1FFFFFFF) if ide else (idf & 0x1FFC0000)),
        "dlc": dlc,
        "txd0": tx8 & M32, "txd1": (tx8 >> 32) & M32,
        "rxd0": rx8 & M32, "rxd1": (rx8 >> 32) & M32,
    }


def full(f):
    return f["st"] + [1] * 10


def rand_frame(rng):
    ide = rng.randint(0, 1)
    rtr = 1 if rng.randint(0, 3) == 0 else 0
    if ide:
        idf = rng.getrandbits(29)
    else:
        idf = (rng.getrandbits(11) << 18) | rng.getrandbits(18)
    dlc = rng.choice([0, 1, 2, 3, 4, 5, 6, 7, 8, 8, 9, 12, 15])
    data = [rng.getrandbits(8) for _ in range(8)]
    return frame(ide, rtr, idf, dlc, data)


async def load_tx(dut, ch, f):
    b = 0x100 * ch
    await apb_write(dut, b + TXID, f["txid"])
    await apb_write(dut, b + TXDLC, f["dlc"])
    await apb_write(dut, b + TXD0, f["txd0"])
    await apb_write(dut, b + TXD1, f["txd1"])


async def check_rx(dut, ch, f):
    b = 0x100 * ch
    v = await rd(dut, b + RXID)
    assert v == f["rxid"], "RXID 0x%x != 0x%x" % (v, f["rxid"])
    v = await rd(dut, b + RXDLC)
    assert v == f["dlc"], "RXDLC 0x%x != 0x%x" % (v, f["dlc"])
    v = await rd(dut, b + RXD0)
    assert v == f["rxd0"], "RXD0 0x%x != 0x%x" % (v, f["rxd0"])
    v = await rd(dut, b + RXD1)
    assert v == f["rxd1"], "RXD1 0x%x != 0x%x" % (v, f["rxd1"])


async def bfm_send(dut, bits, n=9, sync=False):
    if sync:
        await FallingEdge(dut.PCLK)
    for b in bits:
        dut.can_rx_i.value = b
        await fall(dut, n)
    dut.can_rx_i.value = 1


async def bfm_jitter(dut, bits, n, jit, rng):
    prev = 1
    edges = []
    for i, b in enumerate(bits):
        if b != prev:
            edges.append((i * n + rng.choice(jit), b))
            prev = b
    c = 0
    for ec, lv in edges:
        await fall(dut, ec - c)
        c = ec
        dut.can_rx_i.value = lv
    await fall(dut, len(bits) * n + max(jit) - c)
    dut.can_rx_i.value = 1


async def start_tx(dut, ch, f, load=True):
    """Load buffer, request, wait for SOF on the pin. Returns time of 'cycle 0' falling edge."""
    if load:
        await load_tx(dut, ch, f)
    await apb_write(dut, 0x100 * ch + CMD, 1)
    pin = dut.can0_tx_o if ch == 0 else dut.can1_tx_o
    await with_timeout(FallingEdge(pin), 4000 * CLK_NS, "ns")
    await FallingEdge(dut.PCLK)
    return get_sim_time("ns")


async def check_reset_values(dut):
    for ch in (0, 1):
        for off in range(0, 0x100, 4):
            v = await rd(dut, 0x100 * ch + off)
            exp = RESET_VALS.get(off, 0)
            assert v == exp, "reset value ch%d off 0x%x: 0x%x != 0x%x" % (ch, off, v, exp)
    assert await rd(dut, GINT) == 0
    assert await rd(dut, VERSION) == 0x43414E32
    for a in (0x208, 0x20C, 0x2FC, 0x300, 0x304, 0x408, 0x800, 0xF00, 0xF04, 0xFFC):
        assert await rd(dut, a) == 0, "unmapped 0x%x not 0" % a
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1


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
    dut.can_rx_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    assert await peek(dut, MODE) == 1
    assert await peek(dut, 0x100 + STATUS) == 0x80
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    await check_reset_values(dut)
    # address aliasing
    assert await rd(dut, 0xABCDE000 | VERSION | 3) == 0x43414E32
    assert await rd(dut, 0x1000 + BTR + 1) == 0x00011300
    assert await rd(dut, 0xFFFFF000 | 0x100 | STATUS | 2) == 0x80
    assert await rd(dut, 0x00001000 | 0x300 | BTR) == 0
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def t02_registers(dut):
    await init(dut)
    rng = random.Random(77)
    masks = ((BTR, 0x003777FF), (INTE, 0x3FF), (ACODE, 0x7FFFFFFF), (AMASK, 0x7FFFFFFF),
             (TXID, 0x7FFFFFFF), (TXDLC, 0xF), (TXD0, M32), (TXD1, M32))
    for ch in (0, 1):
        b = 0x100 * ch
        o = 0x100 * (1 - ch)
        for off, mask in masks:
            await apb_write(dut, b + off, M32)
            v = await rd(dut, b + off)
            assert v == mask, "all-ones off 0x%x: 0x%x" % (off, v)
            if ch == 0:
                assert await rd(dut, o + off) == RESET_VALS.get(off, 0)
            for _ in range(2):
                w = rng.getrandbits(32)
                await apb_write(dut, b + off, w)
                v = await rd(dut, b + off)
                assert v == (w & mask), "random off 0x%x: 0x%x" % (off, v)
            await apb_write(dut, b + off, 0)
            assert await rd(dut, b + off) == 0
        assert int(dut.PREADY.value) == 1
        # ERRCNT in reset mode
        await apb_write(dut, b + ERRCNT, M32)
        assert await rd(dut, b + ERRCNT) == 0x00FF01FF
        assert await rd(dut, b + STATUS) == 0x780
        await apb_write(dut, b + ERRCNT, 0x00A50133)
        assert await rd(dut, b + ERRCNT) == 0x00A50133
        await apb_write(dut, b + ERRCNT, 0)
        assert await rd(dut, b + ERRCNT) == 0
        assert await rd(dut, b + STATUS) == 0x80
        await fall(dut, 2)
        assert await rd(dut, b + INTF) == 0xE0
        await apb_write(dut, b + INTF, M32)
        assert await rd(dut, b + INTF) == 0
        await apb_write(dut, b + INTF, M32)
        assert await rd(dut, b + INTF) == 0
        # BTR value used for the rest
        bt = 0x00123456 & 0x003777FF
        await apb_write(dut, b + BTR, 0x00123456)
        assert await rd(dut, b + BTR) == bt
        # MODE semantics
        await apb_write(dut, b + MODE, M32)
        assert await rd(dut, b + MODE) == 0xF
        await apb_write(dut, b + MODE, 0x1)
        assert await rd(dut, b + MODE) == 0x1
        await apb_write(dut, b + MODE, 0xFFFFFFF6)
        assert await rd(dut, b + MODE) == 0x6
        await apb_write(dut, b + BTR, 0)
        assert await rd(dut, b + BTR) == bt, "BTR written outside reset mode"
        await apb_write(dut, b + ERRCNT, 0x00120034)
        assert await rd(dut, b + ERRCNT) == 0, "ERRCNT written outside reset mode"
        await apb_write(dut, b + MODE, 0x8)
        assert await rd(dut, b + MODE) == 0x6
        await apb_write(dut, b + MODE, 0x9)
        assert await rd(dut, b + MODE) == 0x7
        await apb_write(dut, b + BTR, 0x00011300)
        assert await rd(dut, b + BTR) == 0x00011300
        await apb_write(dut, b + MODE, 0x9)
        assert await rd(dut, b + MODE) == 0x9
        await apb_write(dut, b + MODE, 0x1)
        assert await rd(dut, b + MODE) == 0x1
        # read-only / write-only / unmapped
        for off in (CMD, STATUS, ALC, RXID, RXDLC, RXD0, RXD1, ERRCAP, 0x4C, 0x50, 0xFC):
            await apb_write(dut, b + off, M32 if off != CMD else 0xFFFFFFFF)
        for a in (GINT, VERSION, 0x208, 0x300, 0xF00):
            await apb_write(dut, a, M32)
        for off in (CMD, STATUS, ALC, RXID, RXDLC, RXD0, RXD1, ERRCAP, 0x4C, 0x50, 0xFC, INTF):
            v = await rd(dut, b + off)
            assert v == RESET_VALS.get(off, 0), "RO off 0x%x changed: 0x%x" % (off, v)
        assert await rd(dut, GINT) == 0
        assert await rd(dut, VERSION) == 0x43414E32
        assert await rd(dut, 0x208) == 0
        # write gating
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 1
        dut.PADDR.value = b + INTE
        dut.PWDATA.value = 0x155
        await fall(dut, 3)
        dut.PSEL.value = 0
        dut.PENABLE.value = 1
        await fall(dut, 3)
        dut.PSEL.value = 1
        dut.PWRITE.value = 0
        await fall(dut, 3)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        assert await rd(dut, b + INTE) == 0, "write happened without PSEL/PENABLE/PWRITE"
        # aliasing on write
        await apb_write(dut, 0xDEAD0000 | (b + INTE) | 0x3, 0x2AA)
        assert await rd(dut, b + INTE) == 0x2AA
        assert await rd(dut, 0x5000 | (b + INTE) | 0x1) == 0x2AA
        assert await rd(dut, o + INTE) == 0
        await apb_write(dut, b + INTE, 0)
    await check_reset_values(dut)


@cocotb.test()
async def t03_error_state_flags_irq(dut):
    await init(dut)
    for ch in (0, 1):
        b = 0x100 * ch
        for tec, rec, fl in ((95, 0, 0), (96, 0, 1), (127, 0, 1), (128, 0, 3), (255, 0, 3),
                             (256, 0, 7), (511, 255, 7), (0, 95, 0), (0, 96, 1), (0, 127, 1),
                             (0, 128, 3), (0, 255, 3), (95, 95, 0)):
            await apb_write(dut, b + ERRCNT, (rec << 16) | tec)
            assert await rd(dut, b + ERRCNT) == (rec << 16) | tec
            v = await rd(dut, b + STATUS)
            assert v == 0x80 | (fl << 8), "STATUS 0x%x for tec %d rec %d" % (v, tec, rec)
        await apb_write(dut, b + ERRCNT, 0)
        await fall(dut, 2)
        await apb_write(dut, b + INTF, 0x3FF)
        assert await rd(dut, b + INTF) == 0
        await apb_write(dut, b + INTE, 0x20)
        await fall(dut, 2)
        assert int(dut.IRQ.value) == 0
        await apb_write(dut, b + ERRCNT, 96)
        assert int(dut.IRQ.value) == 0
        assert await peek(dut, b + STATUS) == 0x180
        assert await peek(dut, b + INTF) == 0, "EWI set too early"
        assert await peek(dut, GINT) == 0
        await fall(dut, 1)
        assert int(dut.IRQ.value) == 0, "IRQ too early"
        assert await peek(dut, b + INTF) == 0x20
        assert await peek(dut, GINT) == (1 << ch)
        await fall(dut, 1)
        assert int(dut.IRQ.value) == 1
        await apb_write(dut, b + INTE, 0)
        assert int(dut.IRQ.value) == 1
        assert await peek(dut, GINT) == 0
        await fall(dut, 1)
        assert int(dut.IRQ.value) == 0
        await apb_write(dut, b + INTE, 0x3FF)
        assert int(dut.IRQ.value) == 0
        assert await peek(dut, GINT) == (1 << ch)
        await fall(dut, 1)
        assert int(dut.IRQ.value) == 1
        await apb_write(dut, b + INTF, 0x20)
        assert int(dut.IRQ.value) == 1
        assert await peek(dut, b + INTF) == 0
        assert await peek(dut, GINT) == 0
        await fall(dut, 1)
        assert int(dut.IRQ.value) == 0
        # other direction
        await apb_write(dut, b + ERRCNT, 95)
        await fall(dut, 2)
        assert await rd(dut, b + INTF) == 0x20
        await apb_write(dut, b + INTF, 0x20)
        await apb_write(dut, b + ERRCNT, 96 << 16)
        await fall(dut, 2)
        assert await rd(dut, b + INTF) == 0x20
        await apb_write(dut, b + INTF, 0x20)
        await apb_write(dut, b + ERRCNT, 96)
        await fall(dut, 3)
        assert await rd(dut, b + INTF) == 0, "EWI set without EWARN change"
        await apb_write(dut, b + ERRCNT, 128)
        await fall(dut, 2)
        assert await rd(dut, b + INTF) == 0x40
        await apb_write(dut, b + ERRCNT, 256)
        await fall(dut, 2)
        assert await rd(dut, b + INTF) == 0xC0
        await apb_write(dut, b + ERRCNT, 0)
        await fall(dut, 2)
        assert await rd(dut, b + INTF) == 0xE0
        assert await rd(dut, GINT) == (1 << ch)
        assert int(dut.IRQ.value) == 1
        # write-1-to-clear
        await apb_write(dut, b + INTF, 0x20)
        assert await rd(dut, b + INTF) == 0xC0
        await apb_write(dut, b + INTF, 0x440)
        assert await rd(dut, b + INTF) == 0x80
        await apb_write(dut, b + INTF, 0)
        assert await rd(dut, b + INTF) == 0x80
        # set wins over clear at the same edge
        await b2b_write(dut, b + ERRCNT, 96, b + INTF, 0x3FF)
        await fall(dut, 2)
        assert await rd(dut, b + INTF) == 0x20, "set must win over clear / clear must act on others"
        assert await rd(dut, b + ERRCNT) == 96
        await apb_write(dut, b + ERRCNT, 0)
        await fall(dut, 2)
        await apb_write(dut, b + INTF, 0x3FF)
        await apb_write(dut, b + INTE, 0)
        assert await rd(dut, b + INTF) == 0
        await fall(dut, 2)
        assert int(dut.IRQ.value) == 0
    # masked flag does not raise GINT
    await apb_write(dut, INTE, 0x3FF & ~0x20)
    await apb_write(dut, ERRCNT, 100)
    await fall(dut, 3)
    assert await rd(dut, INTF) == 0x20
    assert await rd(dut, GINT) == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, 0x100 + INTE, 0x20)
    await fall(dut, 2)
    assert await rd(dut, GINT) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def t04_rxin_sync(dut):
    await init(dut)
    await fall(dut, 3)
    dut.can_rx_i.value = 0
    assert await peek(dut, STATUS) == 0x80
    assert await peek(dut, 0x100 + STATUS) == 0x80
    await fall(dut, 1)
    assert await peek(dut, STATUS) == 0x80
    assert await peek(dut, 0x100 + STATUS) == 0x80
    await fall(dut, 1)
    assert await peek(dut, STATUS) == 0x00
    assert await peek(dut, 0x100 + STATUS) == 0x00
    dut.can_rx_i.value = 1
    await fall(dut, 1)
    assert await peek(dut, STATUS) == 0x00
    assert await peek(dut, 0x100 + STATUS) == 0x00
    await fall(dut, 1)
    assert await peek(dut, STATUS) == 0x80
    assert await peek(dut, 0x100 + STATUS) == 0x80
    # one-cycle pulse
    await fall(dut, 3)
    dut.can_rx_i.value = 0
    await fall(dut, 1)
    dut.can_rx_i.value = 1
    assert await peek(dut, STATUS) == 0x80
    await fall(dut, 1)
    assert await peek(dut, STATUS) == 0x00
    assert await peek(dut, 0x100 + STATUS) == 0x00
    await fall(dut, 1)
    assert await peek(dut, STATUS) == 0x80
    assert await peek(dut, 0x100 + STATUS) == 0x80
    # loopback input selection
    await apb_write(dut, MODE, 0x5)
    await fall(dut, 3)
    dut.can_rx_i.value = 0
    await fall(dut, 5)
    assert await peek(dut, STATUS) == 0x80, "loopback channel must not see the bus"
    assert await peek(dut, 0x100 + STATUS) == 0x00
    await apb_write(dut, MODE, 0x1)
    await fall(dut, 4)
    assert await peek(dut, STATUS) == 0x00
    dut.can_rx_i.value = 1
    await fall(dut, 4)
    assert await peek(dut, STATUS) == 0x80
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def t05_integration_and_recovery_count(dut):
    await init(dut)
    # A: default timing, 11 recessive bits
    await apb_write(dut, MODE, 0)
    await fall(dut, 94)
    assert await peek(dut, STATUS) == 0x80
    await fall(dut, 6)
    assert await peek(dut, STATUS) == ST_IDLE
    # B: a dominant bit restarts the count
    await apb_write(dut, MODE, 1)
    assert await rd(dut, STATUS) == 0x80
    await apb_write(dut, MODE, 0)
    await fall(dut, 60)
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    await fall(dut, 94)
    assert await peek(dut, STATUS) == 0x80, "integration count not restarted by dominant bit"
    await fall(dut, 8)
    assert await peek(dut, STATUS) == ST_IDLE
    # C: channel 1 with BRP = 2, 5 quanta per bit
    await apb_write(dut, 0x100 + BTR, 0x00001002)
    await apb_write(dut, 0x100 + MODE, 0)
    await fall(dut, 157)
    assert await peek(dut, 0x100 + STATUS) == 0x80
    await fall(dut, 10)
    assert await peek(dut, 0x100 + STATUS) == ST_IDLE
    # D: bus-off recovery counting on channel 0
    await apb_write(dut, MODE, 1)
    await apb_write(dut, ERRCNT, 256)
    await apb_write(dut, MODE, 0)
    await fall(dut, 60)
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    await fall(dut, 94)
    assert await peek(dut, ERRCNT) == 256
    assert await peek(dut, STATUS) == 0x780
    await fall(dut, 9)
    assert await peek(dut, ERRCNT) == (1 << 24) | 256
    await apb_write(dut, MODE, 1)
    assert await rd(dut, ERRCNT) == 256, "reset mode must clear RCVCNT and keep TEC"
    await apb_write(dut, MODE, 0)
    await fall(dut, 94)
    assert await peek(dut, ERRCNT) == 256
    await fall(dut, 6)
    assert await peek(dut, ERRCNT) == (1 << 24) | 256
    assert await peek(dut, STATUS) == 0x780


async def tx_stream_case(dut, f, n, check_rxin, exp_tec):
    await load_tx(dut, 0, f)
    for off, key in ((TXID, "txid"), (TXDLC, "dlc"), (TXD0, "txd0"), (TXD1, "txd1")):
        assert await rd(dut, off) == f[key]
    await apb_write(dut, INTF, 0x3FF)
    await apb_write(dut, CMD, 1)
    st = await rd(dut, STATUS)
    assert st & 4, "TXPEND not set"
    await with_timeout(FallingEdge(dut.can0_tx_o), 60 * n * CLK_NS, "ns")
    await FallingEdge(dut.PCLK)
    stf = f["st"]
    a = len(stf) + 1
    seq = stf + [1] * 13
    hist = [1, 1]
    for c in range(len(seq) * n):
        bit = seq[c // n]
        pin = int(dut.can0_tx_o.value)
        assert pin == bit, "tx pin mismatch at cycle %d (bit %d): %d" % (c, c // n, pin)
        assert int(dut.can1_tx_o.value) == 1
        if c == a * n:
            dut.can_rx_i.value = 0
        elif c == (a + 1) * n:
            dut.can_rx_i.value = 1
        rxv = 0 if a * n <= c < (a + 1) * n else 1
        if c == 15 * n + 4:
            st = await peek(dut, STATUS)
            assert (st & 0xFFFFFF7F) == 0x30034, "mid-frame STATUS 0x%x" % st
        elif c == (a + 4) * n + 4:
            st = await peek(dut, STATUS)
            assert (st >> 16) & 0xF == 7 and (st & 0x7C) == 0x34, "EOF STATUS 0x%x" % st
        elif c == (a + 8) * n + 1:
            assert await peek(dut, INTF) == 0, "TXI too early"
        elif c == (a + 9) * n + 2:
            assert await peek(dut, INTF) == 2, "TXI missing"
        elif c == (a + 10) * n + n // 2:
            st = await peek(dut, STATUS)
            assert (st >> 16) & 0xF == 8 and (st & 0x7F) == 0x20, "INTER STATUS 0x%x" % st
        elif check_rxin:
            st = await peek(dut, STATUS if (c & 1) else 0x100 + STATUS)
            assert (st >> 7) & 1 == hist[c], "RXIN mismatch at cycle %d" % c
        hist.append(pin & rxv)
        await FallingEdge(dut.PCLK)
    await fall(dut, n)
    assert await rd(dut, STATUS) == ST_IDLE
    assert await rd(dut, INTF) == 2
    assert await rd(dut, ERRCNT) == exp_tec
    assert await rd(dut, ERRCAP) == 0
    assert await rd(dut, ALC) == 0
    assert await rd(dut, 0x100 + STATUS) == 0x80
    assert await rd(dut, 0x100 + INTF) == 0


@cocotb.test()
async def t06_tx_stream_default(dut):
    await init(dut)
    rng = random.Random(4242)
    await apb_write(dut, ERRCNT, 2)
    await apb_write(dut, MODE, 0)
    await fall(dut, 110)
    assert await rd(dut, STATUS) == ST_IDLE
    frames = [
        frame(0, 0, (0x555 << 18) | 0x2ABCD, 8, [0x01, 0x23, 0x45, 0x67, 0x89, 0xAB, 0xCD, 0xEF]),
        frame(1, 0, 0x1ABCDEF5, 3, [0xFF, 0x00, 0xA5, 0x11, 0x22]),
        frame(0, 1, 0x7FF << 18, 5, [1, 2, 3, 4, 5]),
        frame(0, 0, 0, 8, [0] * 8),
        frame(1, 1, 0x1FFFFFFF, 15, [0xFF] * 8),
        frame(1, 0, 0, 12, [0xFF] * 8),
        frame(0, 0, 0x7FF << 18, 0, []),
        rand_frame(rng), rand_frame(rng),
    ]
    for k, f in enumerate(frames):
        await tx_stream_case(dut, f, 9, k < 2, max(0, 2 - (k + 1)))


@cocotb.test()
async def t07_tx_stream_brp1(dut):
    await init(dut)
    rng = random.Random(99)
    await apb_write(dut, BTR, 0x00121201)
    assert await rd(dut, BTR) == 0x00121201
    await apb_write(dut, MODE, 0)
    await fall(dut, 12 * 18 + 20)
    assert await rd(dut, STATUS) == ST_IDLE
    await tx_stream_case(dut, frame(0, 0, 0x5A5 << 18, 2, [0x3C, 0xC3]), 18, True, 0)
    await tx_stream_case(dut, rand_frame(rng), 18, False, 0)


@cocotb.test()
async def t07b_tx_stream_brp2(dut):
    await init(dut)
    rng = random.Random(1001)
    await apb_write(dut, BTR, 0x00000102)
    await apb_write(dut, MODE, 0)
    await fall(dut, 12 * 15 + 20)
    assert await rd(dut, STATUS) == ST_IDLE
    await tx_stream_case(dut, frame(1, 0, 0x0F0F0F0F, 1, [0x81]), 15, True, 0)
    await tx_stream_case(dut, rand_frame(rng), 15, False, 0)


@cocotb.test()
async def t08_tx_noack_error_passive(dut):
    await init(dut)
    await apb_write(dut, ERRCNT, 112)
    await fall(dut, 2)
    await apb_write(dut, INTF, 0x3FF)
    await apb_write(dut, MODE, 0)
    await fall(dut, 110)
    assert await rd(dut, STATUS) == ST_IDLE | 0x100
    f = frame(0, 0, 0x555 << 18, 1, [0xA5])
    body = f["st"] + [1, 1]
    lb = len(body)
    p1 = lb + 17
    p2 = p1 + lb + 25
    exp = (body + [0] * 6 + [1] * 11 + body + [0] * 6 + [1] * 19 +
           body + [1] * 25 + body + [1] * 16)
    checks = {
        (lb + 2) * 9 + 4: (STATUS, 0xF007F, 0xA0024),
        (lb + 3) * 9 + 4: (ERRCNT, M32, 120),
        (lb + 6) * 9 + 4: (STATUS, 0xF007F, 0xC0024),
        (lb + 9) * 9 + 4: (STATUS, 0xF007F, 0xD0024),
        (p1 + lb + 3) * 9 + 4: (ERRCNT, M32, 128),
        (p1 + lb + 15) * 9 + 4: (STATUS, 0xF077F, 0x80324),
        (p1 + lb + 20) * 9 + 4: (STATUS, 0xF077F, 0x90304),
        (p2 + 10) * 9 + 4: (STATUS, 0xF077F, 0x30334),
        (p2 + lb + 2) * 9 + 4: (STATUS, 0xF007F, 0xA0024),
        (p2 + lb + 3) * 9 + 4: (ERRCNT, M32, 128),
        (p2 + lb + 4) * 9 + 4: (ERRCAP, M32, 0xC),
    }
    await start_tx(dut, 0, f)
    for c in range(len(exp) * 9):
        pin = int(dut.can0_tx_o.value)
        assert pin == exp[c // 9], "pin mismatch at cycle %d (bit %d)" % (c, c // 9)
        if c in checks:
            addr, mask, val = checks[c]
            v = await peek(dut, addr)
            assert (v & mask) == val, "cycle %d reg 0x%x = 0x%x, expected 0x%x" % (c, addr, v, val)
        await FallingEdge(dut.PCLK)
    await apb_write(dut, CMD, 2)
    await wait_bits(dut, STATUS, 0x4, 0, 1500)
    await wait_idle(dut, 0)
    await fall(dut, 30)
    assert await rd(dut, ERRCNT) == 128
    assert await rd(dut, ERRCAP) == 0xC
    assert await rd(dut, INTF) == 0x144
    assert await rd(dut, STATUS) == ST_IDLE | 0x300
    assert await rd(dut, 0x100 + STATUS) == 0x80


@cocotb.test()
async def t09_passive_flag_dominant(dut):
    await init(dut)
    lows0 = mon_pin(dut.can0_tx_o)
    await apb_write(dut, ERRCNT, 128)
    await fall(dut, 2)
    await apb_write(dut, INTF, 0x3FF)
    await apb_write(dut, MODE, 0)
    await fall(dut, 110)
    f = frame(0, 0, 0x135 << 18, 1, [0x5A])
    a = len(f["st"]) + 1
    t0 = await start_tx(dut, 0, f)
    await goto(dut, t0, (a + 1) * 9 - 2)
    assert await peek(dut, ERRCNT) == 128
    await goto(dut, t0, (a + 2) * 9)
    assert await peek(dut, ERRCNT) == 128, "ACK error in error passive must not change TEC"
    assert await peek(dut, ERRCAP) == 0xC
    dut.can_rx_i.value = 0
    await fall(dut, 18)
    dut.can_rx_i.value = 1
    await fall(dut, 9)
    assert await peek(dut, ERRCNT) == 136
    tq = get_sim_time("ns")
    await apb_write(dut, CMD, 2)
    assert await rd(dut, INTF) == 0x104
    assert (await rd(dut, STATUS)) & 0x1C == 0
    await wait_idle(dut, 0)
    await fall(dut, 300)
    assert await rd(dut, ERRCNT) == 136
    assert await rd(dut, ERRCAP) == 0xC
    assert await rd(dut, INTF) == 0x104
    assert await rd(dut, STATUS) == ST_IDLE | 0x300
    for lw in lows0:
        assert lw[0] < tq - 200, "unexpected dominant level from passive transmitter"


@cocotb.test()
async def t10_tx_errors_and_busoff(dut):
    await init(dut)
    lows0 = mon_pin(dut.can0_tx_o)
    await apb_write(dut, MODE, 0)
    await fall(dut, 110)
    # 1: bit error in the CRC delimiter
    f = frame(0, 0, 0x123 << 18, 2, [0x55, 0xAA])
    d = len(f["st"])
    t0 = await start_tx(dut, 0, f)
    await goto(dut, t0, d * 9)
    assert await peek(dut, ERRCNT) == 0
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    await fall(dut, 18)
    assert await rd(dut, ERRCNT) == 8
    assert await rd(dut, ERRCAP) == 0x9
    assert await rd(dut, INTF) == 0x4
    st = await rd(dut, STATUS)
    assert (st & 0x3C) == 0x24, "STATUS 0x%x" % st
    await apb_write(dut, CMD, 2)
    assert (await rd(dut, STATUS)) & 0x1C == 0
    assert await rd(dut, INTF) == 0x104
    await wait_idle(dut, 0)
    await apb_write(dut, INTF, 0x3FF)
    # 2: stuff error in the arbitration field (TEC unchanged)
    f = frame(0, 0, 0, 0, [])
    assert f["st"][:6] == [0, 0, 0, 0, 0, 1]
    t0 = await start_tx(dut, 0, f)
    await goto(dut, t0, 45)
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    await fall(dut, 18)
    assert await rd(dut, ERRCNT) == 8, "stuff error of a transmitter must not change TEC"
    assert await rd(dut, ERRCAP) == 0xA
    assert await rd(dut, INTF) == 0x4
    assert await rd(dut, ALC) == 0
    await apb_write(dut, CMD, 2)
    assert await rd(dut, INTF) == 0x104
    await wait_idle(dut, 0)
    await apb_write(dut, INTF, 0x3FF)
    # 3: arbitration lost against an external node
    f = frame(0, 1, 0x7FF << 18, 0, [])
    t0 = await start_tx(dut, 0, f)
    await goto(dut, t0, 27)
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    await fall(dut, 9)
    assert await rd(dut, INTF) == 0x10
    assert await rd(dut, ALC) == 0x82
    st = await rd(dut, STATUS)
    assert (st & 0x3C) == 0x04, "STATUS after arbitration loss 0x%x" % st
    await apb_write(dut, CMD, 2)
    assert await rd(dut, INTF) == 0x110
    await fall(dut, 72)
    assert await rd(dut, ERRCNT) == (1 << 16) | 8
    assert await rd(dut, ERRCAP) == 0x2
    assert await rd(dut, INTF) == 0x114
    await wait_idle(dut, 0)
    # ALC read side effect
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = ALC
    await fall(dut, 2)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await fall(dut, 2)
    dut.PENABLE.value = 0
    assert await rd(dut, ALC) == 0x82, "ALC cleared without a read transfer"
    await apb_write(dut, ALC, M32)
    assert await rd(dut, ALC) == 0x82
    assert await apb_read(dut, 0x100 + ALC) == 0
    assert await rd(dut, ALC) == 0x82
    assert await apb_read(dut, ALC) == 0x82
    assert await rd(dut, ALC) == 0x02
    # 4: bus off
    await apb_write(dut, MODE, 1)
    await apb_write(dut, ERRCNT, (1 << 16) | 250)
    await fall(dut, 2)
    await apb_write(dut, INTF, 0x3FF)
    await apb_write(dut, MODE, 0)
    await fall(dut, 110)
    assert await rd(dut, STATUS) == ST_IDLE | 0x300
    f = frame(0, 0, 0x123 << 18, 2, [0x55, 0xAA])
    d = len(f["st"])
    t0 = await start_tx(dut, 0, f)
    await goto(dut, t0, d * 9)
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    tq = get_sim_time("ns")
    assert await peek(dut, ERRCNT) == (1 << 16) | 258
    await fall(dut, 1)
    st = await peek(dut, STATUS)
    assert (st & 0xFFFFFF7F) == 0x700, "bus-off STATUS 0x%x" % st
    await fall(dut, 1)
    assert await peek(dut, ERRCAP) == 0x9
    await fall(dut, 1)
    assert await peek(dut, INTF) == 0x84
    await apb_write(dut, CMD, 1)
    st = await rd(dut, STATUS)
    assert (st & 0x7F) == 0, "TXREQ accepted while bus off: 0x%x" % st
    await fall(dut, 334)
    v = await peek(dut, ERRCNT)
    assert v == (3 << 24) | (1 << 16) | 258, "ERRCNT during recovery 0x%x" % v
    assert await rd(dut, STATUS) == 0x780
    assert await rd(dut, INTF) == 0x84
    for lw in lows0:
        assert lw[0] < tq, "bus-off channel drove the bus"
    await apb_write(dut, MODE, 1)
    assert await rd(dut, ERRCNT) == (1 << 16) | 258
    assert await rd(dut, STATUS) == 0x780
    assert await rd(dut, INTF) == 0x84
    assert await rd(dut, ERRCAP) == 0x9


@cocotb.test()
async def t11_busoff_recovery_full(dut):
    await init(dut)
    hist = []

    async def busmon():  # AUDIT: bus level in every cycle (sampled mid-cycle)
        while True:
            await FallingEdge(dut.PCLK)
            hist.append(int(dut.can0_tx_o.value) & int(dut.can1_tx_o.value) & int(dut.can_rx_i.value))
    cocotb.start_soon(busmon())
    b = 0x100
    await apb_write(dut, b + BTR, 0)
    await apb_write(dut, b + ERRCNT, (77 << 16) | 300)
    await fall(dut, 2)
    await apb_write(dut, b + INTF, 0x3FF)
    await apb_write(dut, b + INTE, 0x80)
    await apb_write(dut, b + MODE, 0)
    t0 = get_sim_time("ns")
    await apb_write(dut, b + CMD, 1)
    assert await rd(dut, b + STATUS) == 0x780
    await goto(dut, t0, 2000)
    v = await peek(dut, b + ERRCNT)
    assert v == (45 << 24) | (77 << 16) | 300, "ERRCNT at 2000: 0x%x" % v
    await goto(dut, t0, 5620)
    v = await peek(dut, b + ERRCNT)
    assert v == (127 << 24) | (77 << 16) | 300, "ERRCNT at 5620: 0x%x" % v
    assert await peek(dut, b + STATUS) == 0x780
    assert await peek(dut, b + INTF) == 0
    assert int(dut.IRQ.value) == 0
    await goto(dut, t0, 5642)
    assert await peek(dut, b + ERRCNT) == 0
    assert await peek(dut, b + STATUS) == ST_IDLE
    assert await peek(dut, b + INTF) == 0xE0
    assert await peek(dut, GINT) == 2
    assert int(dut.IRQ.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    # channel is usable again: a request is now accepted
    await apb_write(dut, b + CMD, 1)
    await fall(dut, 2)
    st = await rd(dut, b + STATUS)
    assert st & 4, "TXREQ not accepted after recovery"
    await apb_write(dut, b + MODE, 1)
    v = await rd(dut, b + STATUS)
    print('DBG bus last 8 cycles (oldest first)', hist[-8:], 'ch1 STATUS', hex(v))
    # FIX: RXIN = bus level just before edge E-2 in every mode (spec l.109, 199-200); ch1 had just started its SOF
    assert v == (0x80 if hist[-3] else 0)


async def noise(dut, rng, ctl):
    while ctl["on"]:
        await fall(dut, rng.randint(1, 6))
        dut.can_rx_i.value = rng.randint(0, 1)
    dut.can_rx_i.value = 1


@cocotb.test()
async def t12_loopback_random(dut):
    await init(dut)
    rng = random.Random(2024)
    lows0 = mon_pin(dut.can0_tx_o)
    lows1 = mon_pin(dut.can1_tx_o)
    await apb_write(dut, BTR, 0x00000100)
    await apb_write(dut, ERRCNT, 3)
    await apb_write(dut, MODE, 0x4)
    assert await rd(dut, MODE) == 0x4
    ctl = {"on": True}
    cocotb.start_soon(noise(dut, random.Random(5), ctl))
    await fall(dut, 80)
    assert await rd(dut, STATUS) == ST_IDLE
    frames = [frame(0, 0, 0x7AA << 18, 8, [1, 2, 3, 4, 5, 6, 7, 8]),
              frame(1, 1, 0x15555555, 9, [9] * 8),
              frame(0, 0, 0x001 << 18, 15, [0xF0, 0x0F, 0xAA, 0x55, 0x00, 0xFF, 0x12, 0x34])]
    frames += [rand_frame(rng) for _ in range(9)]
    for k, f in enumerate(frames):
        await load_tx(dut, 0, f)
        await apb_write(dut, CMD, 1)
        await wait_bits(dut, INTF, 2, 2, 2500, 10)
        assert await rd(dut, INTF) == 3
        await fall(dut, 25)
        assert await rd(dut, STATUS) == 0x110C1
        await check_rx(dut, 0, f)
        await apb_write(dut, CMD, 4)
        assert await rd(dut, STATUS) == ST_IDLE
        for off in (RXID, RXDLC, RXD0, RXD1):
            assert await rd(dut, off) == 0
        assert await rd(dut, ERRCNT) == max(0, 3 - (k + 1))
        assert await rd(dut, ERRCAP) == 0
        assert await rd(dut, INTF) == 3
        await apb_write(dut, INTF, 0x3FF)
        assert await rd(dut, INTF) == 0
    # listen-only + loopback: never transmits
    await apb_write(dut, MODE, 0x1)
    await apb_write(dut, MODE, 0x6)
    await fall(dut, 100)
    await apb_write(dut, CMD, 1)
    await fall(dut, 400)
    assert await rd(dut, STATUS) == ST_IDLE | 4
    assert await rd(dut, INTF) == 0
    await apb_write(dut, CMD, 2)
    assert await rd(dut, INTF) == 0x100
    assert await rd(dut, STATUS) == ST_IDLE
    ctl["on"] = False
    await fall(dut, 10)
    dut.can_rx_i.value = 1
    assert len(lows0) == 0, "loopback channel drove its pin"
    assert len(lows1) == 0


@cocotb.test()
async def t13_filter_loopback(dut):
    await init(dut)
    rng = random.Random(31337)
    lows0 = mon_pin(dut.can0_tx_o)
    await apb_write(dut, BTR, 0x00000100)
    await apb_write(dut, MODE, 0x4)
    await apb_write(dut, 0x100 + MODE, 0x0)
    await fall(dut, 120)

    async def run(f, acode, amask, accept, load=True):
        if load:
            await load_tx(dut, 0, f)
        await apb_write(dut, ACODE, acode)
        await apb_write(dut, AMASK, amask)
        await apb_write(dut, CMD, 1)
        await wait_bits(dut, INTF, 2, 2, 2500, 10)
        v = await rd(dut, INTF)
        assert v == (3 if accept else 2), "INTF 0x%x accept=%d code 0x%x mask 0x%x id 0x%x" % (
            v, accept, acode, amask, f["rxid"])
        if accept:
            await check_rx(dut, 0, f)
            await apb_write(dut, CMD, 4)
        st = await rd(dut, STATUS)
        assert (st & 0x7003) == 0, "FIFO not empty: 0x%x" % st
        await apb_write(dut, INTF, 0x3FF)

    for bit in range(31):
        ide = 1 if bit < 18 else rng.randint(0, 1)
        rtr = rng.randint(0, 1)
        idf = rng.getrandbits(29) if ide else (rng.getrandbits(11) << 18)
        f = frame(ide, rtr, idf, 0, [])
        word = f["rxid"]
        await run(f, word ^ (1 << bit), 0x7FFFFFFF, False, True)
        await run(f, word ^ (1 << bit), 0x7FFFFFFF ^ (1 << bit), True, False)
    # standard frame: low identifier bits of the filter word are 0
    f = frame(0, 0, (0x2A5 << 18) | 0x3FFFF, 1, [0x99])
    await run(f, f["rxid"], 0x7FFFFFFF, True, True)
    await run(f, f["rxid"] | 0x3FFFF, 0x7FFFFFFF, False, False)
    await run(f, f["rxid"] | 0x3FFFF, 0x7FFC0000, True, False)
    # extended data frame: RTR of the word is the RTR bit, not SRR
    f = frame(1, 0, 0x0ABCDEF1, 2, [1, 2])
    await run(f, f["rxid"], 0x7FFFFFFF, True, True)
    await run(f, f["rxid"] | (1 << 29), 1 << 29, False, False)
    # random code / mask
    for _ in range(6):
        f = rand_frame(rng)
        amask = rng.getrandbits(31) & rng.getrandbits(31) & rng.getrandbits(31)
        acode = f["rxid"] ^ (rng.getrandbits(31) & rng.getrandbits(31) & rng.getrandbits(31))
        acc = ((f["rxid"] ^ acode) & amask) == 0
        await run(f, acode, amask, acc, True)
    await run(f, rng.getrandbits(31), 0, True, False)
    assert len(lows0) == 0
    assert await rd(dut, 0x100 + STATUS) == ST_IDLE
    assert await rd(dut, 0x100 + INTF) == 0
    assert await rd(dut, 0x100 + ERRCAP) == 0
    assert await rd(dut, ERRCNT) == 0


@cocotb.test()
async def t14_fifo_overload(dut):
    await init(dut)
    lows0 = mon_pin(dut.can0_tx_o)
    lows1 = mon_pin(dut.can1_tx_o)
    await apb_write(dut, 0x100 + ACODE, 1 << 30)
    await apb_write(dut, 0x100 + AMASK, 1 << 30)
    await apb_write(dut, MODE, 0x8)
    await apb_write(dut, 0x100 + MODE, 0x0)
    assert await rd(dut, MODE) == 0x8
    await fall(dut, 130)
    f1 = frame(0, 0, 0x321 << 18, 3, [0x11, 0x22, 0x33])
    f2 = frame(1, 0, 0x1234ABCD, 8, [0xDE, 0xAD, 0xBE, 0xEF, 0x01, 0x02, 0x03, 0x04])
    f3 = frame(0, 1, 0x0F0 << 18, 6, [])
    f4 = frame(1, 0, 0x00000001, 11, [0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01])
    f5 = frame(0, 0, 0x7F1 << 18, 1, [0x77])
    # frame 1 with store-time check
    bits = full(f1)
    a = len(f1["st"]) + 1
    t0 = get_sim_time("ns")
    await bfm_send(dut, bits[:a + 7])
    st = await peek(dut, STATUS)
    assert (st >> 12) & 7 == 0 and (st & 1) == 0, "frame stored too early"
    assert await peek(dut, INTF) == 0
    await fall(dut, 9)
    st = await peek(dut, STATUS)
    assert (st >> 12) & 7 == 1 and (st & 3) == 1, "frame not stored at 6th EOF bit"
    assert await peek(dut, INTF) == 1
    await fall(dut, 9 * 13)
    assert len(lows0) == 1 and len(lows1) == 1
    chk_pulse(lows0[0], t0 + a * 90, 90)
    chk_pulse(lows1[0], t0 + a * 90, 90)
    assert await rd(dut, 0x100 + STATUS) == ST_IDLE, "filtered frame must not be stored"
    assert await rd(dut, 0x100 + INTF) == 0
    for f in (f2, f3):
        await bfm_send(dut, full(f))
        await fall(dut, 12 * 9)
    assert len(lows0) == 3 and len(lows1) == 3
    for lw in lows0 + lows1:
        assert abs(width(lw) - 90) < 0.5
    assert await rd(dut, STATUS) == 0x130C1
    assert await rd(dut, INTF) == 1
    # frame 4 fills the FIFO: two requested overload frames
    t0 = get_sim_time("ns")
    await bfm_send(dut, full(f4))
    t_end = t0 + len(full(f4)) * 90
    await fall(dut, 50 * 9)
    assert len(lows0) == 6, "expected ACK + 2 overload flags, got %d pulses" % (len(lows0) - 3)
    chk_pulse(lows0[3], t0 + (len(f4["st"]) + 1) * 90, 90)
    chk_pulse(lows0[4], t_end, 540)
    assert abs(width(lows0[5]) - 540) < 0.5
    assert abs((lows0[5][0] - lows0[4][0]) - 1350) < 0.5, "second overload flag at %r" % (
        lows0[5][0] - lows0[4][0])
    assert len(lows1) == 6
    for lw in lows1[4:]:
        assert 480 <= width(lw) <= 600
    assert await rd(dut, STATUS) == 0x140C3  # FIX: RXLVL=4 is 0x4000; 0x400 is BOFF, impossible with TEC=0 (checked below)
    assert await rd(dut, INTF) == 0x201
    assert await rd(dut, 0x100 + STATUS) == 0x120C1
    assert await rd(dut, 0x100 + INTF) == 0x201
    assert await rd(dut, ERRCNT) == 0
    assert await rd(dut, 0x100 + ERRCNT) == 0
    assert await rd(dut, ERRCAP) == 0
    assert await rd(dut, 0x100 + ERRCAP) == 0
    # frame 5: overrun
    await bfm_send(dut, full(f5))
    await fall(dut, 50 * 9)
    assert len(lows0) == 9
    assert await rd(dut, STATUS) == 0x140C3  # FIX: same typo
    assert await rd(dut, INTF) == 0x209
    assert await rd(dut, 0x100 + STATUS) == 0x120C1
    assert await rd(dut, 0x100 + INTF) == 0x201
    assert await rd(dut, ERRCNT) == 0
    # FIFO order and release
    for k, f in enumerate((f1, f2, f3, f4)):
        await check_rx(dut, 0, f)
        await apb_write(dut, CMD, 4)
        st = await rd(dut, STATUS)
        assert (st >> 12) & 7 == 3 - k, "RXLVL after release: 0x%x" % st
        assert ((st >> 1) & 1) == 0
        assert (st & 1) == (1 if k < 3 else 0)
    for off in (RXID, RXDLC, RXD0, RXD1):
        assert await rd(dut, off) == 0
    await apb_write(dut, CMD, 4)
    assert await rd(dut, STATUS) == ST_IDLE
    await check_rx(dut, 1, f2)
    await apb_write(dut, 0x100 + CMD, 4)
    await check_rx(dut, 1, f4)
    assert await rd(dut, 0x100 + STATUS) == 0x110C1
    await apb_write(dut, 0x100 + CMD, 4)
    assert await rd(dut, 0x100 + STATUS) == ST_IDLE
    # FIFO no longer full: no overload frame
    await apb_write(dut, INTF, 0x3FF)
    await bfm_send(dut, full(f5))
    await fall(dut, 14 * 9)
    assert len(lows0) == 10
    assert abs(width(lows0[9]) - 90) < 0.5
    assert await rd(dut, STATUS) == 0x110C1
    assert await rd(dut, INTF) == 1
    await check_rx(dut, 0, f5)
    assert await rd(dut, 0x100 + STATUS) == ST_IDLE


@cocotb.test()
async def t15_listen_only_and_requests(dut):
    await init(dut)
    b = 0x100
    lows1 = mon_pin(dut.can1_tx_o)
    lows0 = mon_pin(dut.can0_tx_o)
    await apb_write(dut, b + MODE, 0x2)
    assert await rd(dut, b + MODE) == 0x2
    await fall(dut, 120)
    assert await rd(dut, b + STATUS) == ST_IDLE
    g = frame(1, 0, 0x0AAAAAAA, 4, [0xCA, 0xFE, 0xBA, 0xBE])
    await bfm_send(dut, full(g))
    await fall(dut, 12 * 9)
    assert await rd(dut, b + STATUS) == 0x110C1
    assert await rd(dut, b + INTF) == 1
    await check_rx(dut, 1, g)
    assert len(lows1) == 0, "listen-only channel sent ACK"
    # stuff error: passive flag, no counters
    await bfm_send(dut, [0] * 6 + [1] * 30)
    await fall(dut, 6 * 9)
    assert await rd(dut, b + ERRCAP) == 2
    assert await rd(dut, b + INTF) == 5
    assert await rd(dut, b + ERRCNT) == 0
    assert await rd(dut, b + STATUS) == 0x110C1
    # CRC error
    await apb_write(dut, b + INTF, 0x3FF)
    bad = frame(0, 0, 0x4D2 << 18, 2, [0x12, 0x34], 0x0001)
    await bfm_send(dut, full(bad))
    await fall(dut, 40 * 9)
    assert await rd(dut, b + ERRCAP) == 5
    assert await rd(dut, b + INTF) == 4
    assert await rd(dut, b + ERRCNT) == 0
    assert await rd(dut, b + STATUS) == 0x110C1
    assert len(lows1) == 0
    await apb_write(dut, b + INTF, 0x3FF)
    # requests in listen-only mode
    fa = frame(0, 0, 0x111 << 18, 2, [0xAB, 0xCD])
    await load_tx(dut, 1, fa)
    await apb_write(dut, b + CMD, 1)
    assert (await rd(dut, b + STATUS)) & 4
    await apb_write(dut, b + TXID, 0x7FFFFFFF)
    await apb_write(dut, b + TXDLC, 0xF)
    await apb_write(dut, b + TXD0, 0x12345678)
    await apb_write(dut, b + TXD1, 0x9ABCDEF0)
    assert await rd(dut, b + TXID) == fa["txid"], "buffer written while TXPEND"
    assert await rd(dut, b + TXDLC) == fa["dlc"]
    assert await rd(dut, b + TXD0) == fa["txd0"]
    assert await rd(dut, b + TXD1) == fa["txd1"]
    await fall(dut, 300)
    assert await rd(dut, b + STATUS) == 0x110C5
    assert len(lows1) == 0, "listen-only channel transmitted"
    await apb_write(dut, b + CMD, 3)
    assert await rd(dut, b + STATUS) == 0x110C1
    assert await rd(dut, b + INTF) == 0x100
    await apb_write(dut, b + INTF, 0x3FF)
    await apb_write(dut, b + CMD, 2)
    assert await rd(dut, b + INTF) == 0, "ABORT without request must do nothing"
    await apb_write(dut, b + CMD, 3)
    assert await rd(dut, b + STATUS) == 0x110C5
    assert await rd(dut, b + INTF) == 0
    await apb_write(dut, b + CMD, 1)
    assert await rd(dut, b + STATUS) == 0x110C5
    await apb_write(dut, b + CMD, 2)
    assert await rd(dut, b + STATUS) == 0x110C1
    assert await rd(dut, b + INTF) == 0x100
    await apb_write(dut, b + TXID, 0x7FFFFFFF)
    assert await rd(dut, b + TXID) == 0x7FFFFFFF
    await apb_write(dut, b + INTF, 0x3FF)
    # reset mode drops the request silently and keeps the FIFO
    await apb_write(dut, b + CMD, 1)
    assert await rd(dut, b + STATUS) == 0x110C5
    await apb_write(dut, b + MODE, 0x1)
    await fall(dut, 3)
    assert await rd(dut, b + STATUS) == 0x1081
    assert await rd(dut, b + INTF) == 0
    assert await rd(dut, b + MODE) == 0x3
    await check_rx(dut, 1, g)
    await apb_write(dut, b + CMD, 1)
    assert await rd(dut, b + STATUS) == 0x1081, "TXREQ accepted in reset mode"
    await apb_write(dut, CMD, 1)
    assert await rd(dut, STATUS) == 0x80
    await apb_write(dut, b + CMD, 4)
    assert await rd(dut, b + STATUS) == 0x80
    assert await rd(dut, b + RXID) == 0
    assert await rd(dut, b + ERRCAP) == 5
    assert len(lows0) == 0 and len(lows1) == 0


@cocotb.test()
async def t16_rx_errors(dut):
    await init(dut)
    lows0 = mon_pin(dut.can0_tx_o)
    await apb_write(dut, MODE, 0)
    await fall(dut, 120)

    async def send(bits, gap=14):
        t = get_sim_time("ns")
        await bfm_send(dut, bits)
        await fall(dut, gap * 9)
        return t

    # 1: stuff error, dominant bits after the flag, form error in the delimiter
    t0 = get_sim_time("ns")
    await bfm_send(dut, [0] * 23 + [1])
    assert await peek(dut, ERRCNT) == 17 << 16
    assert await peek(dut, ERRCAP) == 2
    await bfm_send(dut, [1, 0] + [1] * 30)
    await fall(dut, 10 * 9)
    assert await rd(dut, ERRCNT) == 18 << 16
    assert await rd(dut, ERRCAP) == 3
    assert await rd(dut, INTF) == 4
    assert await rd(dut, STATUS) == ST_IDLE
    assert len(lows0) == 2
    chk_pulse(lows0[0], t0 + 540, 540)
    assert abs(width(lows0[1]) - 540) < 0.5
    await apb_write(dut, INTF, 0x3FF)
    # 2: good frame
    g1 = frame(0, 0, 0x6A5 << 18, 5, [1, 2, 3, 4, 5])
    t0 = await send(full(g1))
    assert await rd(dut, ERRCNT) == 17 << 16
    assert await rd(dut, STATUS) == 0x110C1
    assert await rd(dut, INTF) == 1
    assert len(lows0) == 3
    chk_pulse(lows0[2], t0 + (len(g1["st"]) + 1) * 90, 90)
    await apb_write(dut, INTF, 0x3FF)
    # 3: CRC error
    bad = frame(0, 0, 0x6A5 << 18, 5, [1, 2, 3, 4, 5], 0x4000)
    t0 = await send(full(bad), 30)
    assert await rd(dut, ERRCNT) == 18 << 16
    assert await rd(dut, ERRCAP) == 5
    assert await rd(dut, INTF) == 4
    assert len(lows0) == 4, "no ACK expected for a bad CRC, only the error flag"
    chk_pulse(lows0[3], t0 + (len(bad["st"]) + 3) * 90, 540)
    assert await rd(dut, STATUS) == 0x110C1
    await apb_write(dut, INTF, 0x3FF)
    # 4: dominant CRC delimiter
    g2 = frame(1, 0, 0x01234567, 1, [0x42])
    t0 = await send(g2["st"] + [0] + [1] * 25)
    assert await rd(dut, ERRCNT) == 19 << 16
    assert await rd(dut, ERRCAP) == 3
    assert await rd(dut, INTF) == 4
    assert len(lows0) == 5
    chk_pulse(lows0[4], t0 + (len(g2["st"]) + 1) * 90, 540)
    await apb_write(dut, INTF, 0x3FF)
    # 5: dominant 3rd EOF bit
    t0 = await send(g2["st"] + [1, 1, 1] + [1, 1, 0] + [1] * 25)
    assert await rd(dut, ERRCNT) == 19 << 16
    assert await rd(dut, ERRCAP) == 3
    assert await rd(dut, INTF) == 4
    assert len(lows0) == 7
    chk_pulse(lows0[5], t0 + (len(g2["st"]) + 1) * 90, 90)
    chk_pulse(lows0[6], t0 + (len(g2["st"]) + 6) * 90, 540)
    assert await rd(dut, STATUS) == 0x110C1
    await apb_write(dut, INTF, 0x3FF)
    # 6: dominant 7th EOF bit: frame valid, overload frame
    g3 = frame(0, 1, 0x155 << 18, 2, [])
    t0 = await send(g3["st"] + [1] * 9 + [0] + [1] * 25)
    assert await rd(dut, ERRCNT) == 18 << 16
    assert await rd(dut, INTF) == 0x201
    assert await rd(dut, STATUS) == 0x120C1
    assert len(lows0) == 9
    chk_pulse(lows0[8], t0 + (len(g3["st"]) + 10) * 90, 540)
    await apb_write(dut, INTF, 0x3FF)
    # 7: dominant 2nd intermission bit
    g4 = frame(1, 1, 0x1F0F0F0F, 0, [])
    t0 = await send(g4["st"] + [1] * 10 + [1, 0] + [1] * 25)
    assert await rd(dut, ERRCNT) == 17 << 16
    assert await rd(dut, INTF) == 0x201
    assert await rd(dut, STATUS) == 0x130C1
    assert await rd(dut, ERRCAP) == 3
    assert len(lows0) == 11
    chk_pulse(lows0[10], t0 + (len(g4["st"]) + 12) * 90, 540)
    await apb_write(dut, INTF, 0x3FF)
    for f in (g1, g3, g4):
        await check_rx(dut, 0, f)
        await apb_write(dut, CMD, 4)
    assert await rd(dut, STATUS) == ST_IDLE
    # 8: next frame starts at the 3rd intermission bit
    ga = frame(0, 0, 0x700 << 18, 1, [0xEE])
    gb = frame(1, 0, 0x1555AAAA, 2, [0x10, 0x01])
    await send(full(ga) + [1, 1] + full(gb))
    assert await rd(dut, ERRCNT) == 15 << 16
    assert await rd(dut, INTF) == 1
    assert await rd(dut, STATUS) == 0x120C1
    assert len(lows0) == 13
    assert abs(width(lows0[11]) - 90) < 0.5 and abs(width(lows0[12]) - 90) < 0.5
    await check_rx(dut, 0, ga)
    await apb_write(dut, CMD, 4)
    await check_rx(dut, 0, gb)
    await apb_write(dut, CMD, 4)
    # 9: REC >= 128 becomes 119 on a good frame
    await apb_write(dut, MODE, 1)
    await apb_write(dut, ERRCNT, 200 << 16)
    await fall(dut, 3)
    await apb_write(dut, INTF, 0x3FF)
    await apb_write(dut, MODE, 0)
    await fall(dut, 120)
    assert await rd(dut, STATUS) == ST_IDLE | 0x300
    await send(full(g1))
    assert await rd(dut, ERRCNT) == 119 << 16
    assert await rd(dut, INTF) == 0x41
    assert await rd(dut, STATUS) == 0x111C1
    assert len(lows0) == 14
    assert abs(width(lows0[13]) - 90) < 0.5
    await apb_write(dut, CMD, 4)
    # 10: error-passive receiver sends a passive flag
    await apb_write(dut, MODE, 1)
    await apb_write(dut, ERRCNT, 130 << 16)
    await fall(dut, 3)
    await apb_write(dut, INTF, 0x3FF)
    await apb_write(dut, MODE, 0)
    await fall(dut, 120)
    await send([0] * 6 + [1] * 30)
    assert await rd(dut, ERRCNT) == 131 << 16
    assert await rd(dut, ERRCAP) == 2
    assert await rd(dut, INTF) == 4
    assert len(lows0) == 14, "error-passive receiver sent a dominant flag"
    assert await rd(dut, STATUS) == ST_IDLE | 0x300


@cocotb.test()
async def t17_arbitration(dut):
    await init(dut)
    await apb_write(dut, MODE, 0)
    await apb_write(dut, 0x100 + MODE, 0)
    await fall(dut, 130)
    sync = frame(0, 0, 0x700 << 18, 0, [])
    xid = 0x0D5A5A5A
    cases = [
        (frame(0, 0, 0x555 << 18, 2, [1, 2]), frame(0, 0, 0x554 << 18, 3, [3, 4, 5]), 0, 10),
        (frame(0, 0, 0x3FF << 18, 1, [9]), frame(0, 0, 0x400 << 18, 1, [7]), 1, 0),
        (frame(0, 1, 0x2AB << 18, 4, []), frame(0, 0, 0x2AB << 18, 4, [1, 2, 3, 4]), 0, 11),
        (frame(0, 0, 0x2AB << 18, 0, []), frame(1, 0, (0x2AB << 18) | 0x15555, 1, [0x77]), 1, 11),
        (frame(1, 0, (0x2AB << 18) | 0x0AAAA, 2, [5, 6]), frame(0, 1, 0x2AB << 18, 0, []), 0, 12),
        (frame(1, 0, (0x155 << 18) | 0x20123, 1, [0xA1]), frame(1, 0, (0x155 << 18) | 0x00123, 1, [0xB2]), 0, 13),
        (frame(1, 0, xid & ~1, 2, [0xC1, 0xC2]), frame(1, 0, xid | 1, 2, [0xD1, 0xD2]), 1, 30),
        (frame(1, 0, xid, 3, [1, 2, 3]), frame(1, 1, xid, 3, []), 1, 31),
    ]
    alc = [0, 0]
    for fa, fb, loser, pos in cases:
        fr = (fa, fb)
        await load_tx(dut, 0, fa)
        await load_tx(dut, 1, fb)
        task = cocotb.start_soon(bfm_send(dut, full(sync), 9, True))
        await fall(dut, 60)
        await apb_write(dut, CMD, 1)
        await apb_write(dut, 0x100 + CMD, 1)
        await task
        done = False
        for _ in range(500):
            i0 = await rd(dut, INTF)
            i1 = await rd(dut, 0x100 + INTF)
            if (i0 & 2) and (i1 & 2):
                done = True
                break
            await fall(dut, 8)
        assert done, "both frames were not transmitted"
        await fall(dut, 60)
        win = 1 - loser
        lb = 0x100 * loser
        wb = 0x100 * win
        v = await rd(dut, lb + INTF)
        assert v == 0x13, "loser INTF 0x%x" % v
        v = await rd(dut, wb + INTF)
        assert v == 0x03, "winner INTF 0x%x" % v
        v = await rd(dut, lb + ALC)
        assert v == 0x80 | pos, "ALC 0x%x expected pos %d" % (v, pos)
        assert await rd(dut, wb + ALC) == alc[win]
        for ch in (0, 1):
            b = 0x100 * ch
            assert await rd(dut, b + ERRCNT) == 0
            assert await rd(dut, b + ERRCAP) == 0
            assert await rd(dut, b + STATUS) == 0x120C1
            await check_rx(dut, ch, sync)
            await apb_write(dut, b + CMD, 4)
            await check_rx(dut, ch, fr[1 - ch])
            await apb_write(dut, b + CMD, 4)
            assert await rd(dut, b + STATUS) == ST_IDLE
            await apb_write(dut, b + INTF, 0x3FF)
        assert await apb_read(dut, lb + ALC) == 0x80 | pos
        assert await rd(dut, lb + ALC) == pos, "POS must be kept when VALID is cleared"
        alc[loser] = pos


@cocotb.test()
async def t18_two_channel_brp1(dut):
    await init(dut)
    for ch in (0, 1):
        await apb_write(dut, 0x100 * ch + BTR, 0x00111501)
    await apb_write(dut, MODE, 0)
    await apb_write(dut, 0x100 + MODE, 0)
    await fall(dut, 320)
    assert await rd(dut, STATUS) == ST_IDLE
    assert await rd(dut, 0x100 + STATUS) == ST_IDLE
    seq = [(0, frame(0, 0, 0x4C3 << 18, 3, [0x12, 0x34, 0x56])),
           (1, frame(1, 0, 0x1BCDE123, 8, [8, 7, 6, 5, 4, 3, 2, 1])),
           (0, frame(1, 1, 0x00F0F0F0, 7, [])),
           (1, frame(0, 0, 0x001 << 18, 1, [0xFF]))]
    for txc, f in seq:
        tb = 0x100 * txc
        rb = 0x100 * (1 - txc)
        await load_tx(dut, txc, f)
        await apb_write(dut, tb + CMD, 1)
        await fall(dut, 22 * 15)
        st = await rd(dut, tb + STATUS)
        assert (st & 0x3C) == 0x34 and (st >> 16) & 0xF == 3, "tx STATUS 0x%x" % st
        st = await rd(dut, rb + STATUS)
        assert (st & 0x3C) == 0 and (st >> 16) & 0xF == 3, "rx STATUS 0x%x" % st
        await wait_bits(dut, tb + INTF, 2, 2, 6000, 16)
        await fall(dut, 22 * 6)
        assert await rd(dut, tb + INTF) == 2
        assert await rd(dut, rb + INTF) == 1
        assert await rd(dut, tb + STATUS) == ST_IDLE
        assert await rd(dut, rb + STATUS) == 0x110C1
        await check_rx(dut, 1 - txc, f)
        await apb_write(dut, rb + CMD, 4)
        for b in (tb, rb):
            assert await rd(dut, b + ERRCNT) == 0
            assert await rd(dut, b + ERRCAP) == 0
            assert await rd(dut, b + ALC) == 0
            await apb_write(dut, b + INTF, 0x3FF)


async def jitter_case(dut, btr, n, jit, seed, nframes):
    await init(dut)
    rng = random.Random(seed)
    lows0 = mon_pin(dut.can0_tx_o)
    await apb_write(dut, BTR, btr)
    await apb_write(dut, MODE, 0)
    await fall(dut, 12 * n + 30)
    assert await rd(dut, STATUS) == ST_IDLE
    for k in range(nframes):
        f = rand_frame(rng)
        await fall(dut, rng.randint(1, n))
        await bfm_jitter(dut, full(f), n, jit, rng)
        await fall(dut, 12 * n)
        v = await rd(dut, INTF)
        assert v == 1, "INTF 0x%x after jittered frame %d" % (v, k)
        assert await rd(dut, ERRCNT) == 0
        assert await rd(dut, ERRCAP) == 0
        assert await rd(dut, STATUS) == 0x110C1
        await check_rx(dut, 0, f)
        await apb_write(dut, CMD, 4)
        await apb_write(dut, INTF, 0x3FF)
        assert len(lows0) == k + 1, "expected exactly one ACK per frame"
        assert abs(width(lows0[k]) - n * 10) < 0.5


@cocotb.test()
async def t19a_rx_jitter_default(dut):
    await jitter_case(dut, 0x00011300, 9, (0, 1), 11, 5)


@cocotb.test()
async def t19b_rx_jitter_wide_sjw(dut):
    await jitter_case(dut, 0x00333300, 13, (0, 1, 2, 3), 22, 4)


@cocotb.test()
async def t19c_rx_jitter_small_sjw(dut):
    await jitter_case(dut, 0x00031300, 11, (0, 1, 2), 33, 4)


@cocotb.test()
async def t20_abort_and_reset_mode(dut):
    await init(dut)
    lows0 = mon_pin(dut.can0_tx_o)
    await apb_write(dut, MODE, 0)
    await fall(dut, 120)
    f = frame(0, 0, 0x2C3 << 18, 4, [1, 2, 3, 4])
    # a) abort during an attempt that fails (no ACK)
    await start_tx(dut, 0, f)
    await fall(dut, 90)
    await apb_write(dut, CMD, 2)
    st = await rd(dut, STATUS)
    assert (st & 0x3C) == 0x3C, "STATUS after abort during attempt 0x%x" % st
    await apb_write(dut, TXID, 0x7FFFFFFF)
    await apb_write(dut, TXDLC, 0xF)
    await apb_write(dut, TXD0, 0xFFFFFFFF)
    await apb_write(dut, TXD1, 0xFFFFFFFF)
    await apb_write(dut, CMD, 1)
    assert await rd(dut, TXID) == f["txid"]
    assert await rd(dut, TXDLC) == f["dlc"]
    assert await rd(dut, TXD0) == f["txd0"]
    assert await rd(dut, TXD1) == f["txd1"]
    assert await rd(dut, INTF) == 0
    await wait_bits(dut, STATUS, 0x4, 0, 1500, 4)
    assert await rd(dut, INTF) == 0x104
    assert (await rd(dut, STATUS)) & 0x1C == 0
    assert await rd(dut, ERRCNT) == 8
    assert await rd(dut, ERRCAP) == 0xC
    await fall(dut, 9 * 9)
    nlow = len(lows0)
    await fall(dut, 40 * 9)
    assert len(lows0) == nlow, "aborted frame was sent again"
    assert await rd(dut, STATUS) == ST_IDLE
    assert await rd(dut, INTF) == 0x104
    await apb_write(dut, INTF, 0x3FF)
    # b) abort during an attempt that succeeds
    f2 = frame(1, 0, 0x02468ACE, 2, [0x5A, 0xA5])
    a = len(f2["st"]) + 1
    t0 = await start_tx(dut, 0, f2)
    await fall(dut, 45)
    await apb_write(dut, CMD, 2)
    st = await rd(dut, STATUS)
    assert (st & 0x3C) == 0x3C
    await goto(dut, t0, a * 9)
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    await wait_bits(dut, STATUS, 0x4, 0, 400, 4)
    assert await rd(dut, INTF) == 0x2, "successful attempt with ABTPEND must set TXI only"
    assert (await rd(dut, STATUS)) & 0x1C == 0
    assert await rd(dut, ERRCNT) == 7
    await wait_idle(dut, 0)
    await apb_write(dut, INTF, 0x3FF)
    # c) entering reset mode in the middle of a frame
    f0 = frame(0, 0, 0, 1, [0])
    await load_tx(dut, 0, f0)
    await apb_write(dut, CMD, 1)
    await with_timeout(FallingEdge(dut.can0_tx_o), 400 * CLK_NS, "ns")
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = MODE
    dut.PWDATA.value = 1
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    assert int(dut.can0_tx_o.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert int(dut.can0_tx_o.value) == 1, "pin not recessive right after entering reset mode"
    st = await peek(dut, STATUS)
    assert (st & 0xFFFFFF7F) == 0, "STATUS in reset mode 0x%x" % st
    assert await rd(dut, INTF) == 0
    assert await rd(dut, ERRCNT) == 7
    assert await rd(dut, MODE) == 1
    assert await rd(dut, TXID) == f0["txid"]
    assert await rd(dut, ERRCAP) == 0xC
    nlow = len(lows0)
    await fall(dut, 30)
    assert await rd(dut, STATUS) == 0x80
    await apb_write(dut, MODE, 0)
    await fall(dut, 130)
    assert await rd(dut, STATUS) == ST_IDLE
    assert len(lows0) == nlow, "request survived reset mode"
    assert await rd(dut, INTF) == 0


@cocotb.test()
async def t21_async_reset(dut):
    await init(dut)
    b = 0x100
    # channel 1: loopback frame into its FIFO, interrupt pending
    await apb_write(dut, b + MODE, 0x4)
    await fall(dut, 110)
    g = frame(0, 0, 0x3A5 << 18, 2, [0x12, 0x34])
    await load_tx(dut, 1, g)
    await apb_write(dut, b + CMD, 1)
    await wait_bits(dut, b + INTF, 2, 2, 2500, 10)
    await apb_write(dut, b + INTE, 0x3)
    await fall(dut, 30)
    assert await rd(dut, b + STATUS) == 0x110C1
    assert await rd(dut, GINT) == 2
    assert int(dut.IRQ.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    # channel 0: transmitting a dominant bit
    await apb_write(dut, ERRCNT, 100)
    await apb_write(dut, INTE, 0x3FF)
    await apb_write(dut, ACODE, 0x12345678)
    await apb_write(dut, AMASK, 0x0BCDEF01)
    await apb_write(dut, MODE, 0)
    await fall(dut, 110)
    assert await rd(dut, GINT) == 3
    f0 = frame(0, 0, 0, 1, [0])
    await start_tx(dut, 0, f0)
    await fall(dut, 1)
    assert int(dut.can0_tx_o.value) == 0
    assert int(dut.IRQ.value) == 1
    dut.PRESETn.value = 0
    await Timer(1, "step")
    assert int(dut.can0_tx_o.value) == 1, "reset is not asynchronous (pin)"
    assert int(dut.IRQ.value) == 0, "reset is not asynchronous (IRQ)"
    assert await peek(dut, b + STATUS) == 0x80
    assert await peek(dut, ERRCNT) == 0
    assert await peek(dut, b + INTE) == 0
    await FallingEdge(dut.PCLK)
    await check_reset_values(dut)
    await apb_write(dut, INTE, 0x3FF)
    await apb_write(dut, 0x100 + MODE, 0)
    assert await rd(dut, INTE) == 0, "register written while PRESETn = 0"
    assert await rd(dut, 0x100 + MODE) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await fall(dut, 3)
    await check_reset_values(dut)
    # still alive after reset
    await apb_write(dut, MODE, 0x4)
    await fall(dut, 110)
    await load_tx(dut, 0, g)
    await apb_write(dut, CMD, 1)
    await wait_bits(dut, INTF, 2, 2, 2500, 10)
    assert await rd(dut, INTF) == 3
    await check_rx(dut, 0, g)
    assert await rd(dut, 0x100 + STATUS) == 0x80
    assert await rd(dut, 0x100 + RXID) == 0
