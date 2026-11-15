import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
BL = 18  # bit length in PCLK cycles with reset BTR 0x2281

R_MODE = 0x00
R_CMD = 0x04
R_STATUS = 0x08
R_BTR = 0x0C
R_ERRCNT = 0x10
R_ECC = 0x14
R_ALC = 0x18
R_RECOV = 0x1C
R_IRQST = 0x20
R_IRQEN = 0x24
R_ACODE = 0x28
R_AMASK = 0x2C
R_TXID = 0x30
R_TXDLC = 0x34
R_TXD0 = 0x38
R_TXD1 = 0x3C
R_RXID = 0x40
R_RXDLC = 0x44
R_RXD0 = 0x48
R_RXD1 = 0x4C
A_VERSION = 0x200
A_IRQSUM = 0x204

I_RXI = 0x1
I_TXI = 0x2
I_ABI = 0x4
I_DOI = 0x8
I_ALI = 0x10
I_BEI = 0x20
I_EWI = 0x40
I_EPI = 0x80
I_BOI = 0x100
I_OVI = 0x200


def ra(ch, off):
    return (0x100 if ch else 0x000) + off


def std(base, low=0, rtr=0):
    return (rtr << 29) | ((base & 0x7FF) << 18) | (low & 0x3FFFF)


def ext(ident, rtr=0):
    return (1 << 30) | (rtr << 29) | (ident & 0x1FFFFFFF)


# ---------------------------------------------------------------- frame model
def bits_of(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def crc15(bits):
    reg = 0
    for b in bits:
        nxt = b ^ ((reg >> 14) & 1)
        reg = (reg << 1) & 0x7FFF
        if nxt:
            reg ^= 0x4599
    return reg


def frame_unstuffed(idw, dlc, d0, d1, crc_xor=0):
    ide = (idw >> 30) & 1
    rtr = (idw >> 29) & 1
    base = (idw >> 18) & 0x7FF
    ex = idw & 0x3FFFF
    b = [0]
    b += bits_of(base, 11)
    if ide:
        b += [1, 1] + bits_of(ex, 18) + [rtr, 0, 0]
    else:
        b += [rtr, 0, 0]
    b += bits_of(dlc & 0xF, 4)
    n = 0 if rtr else min(dlc & 0xF, 8)
    data = (d0 & 0xFFFFFFFF) | ((d1 & 0xFFFFFFFF) << 32)
    for i in range(n):
        b += bits_of((data >> (8 * i)) & 0xFF, 8)
    crc = crc15(b) ^ crc_xor
    b += bits_of(crc, 15)
    return b


def stuff(bits):
    out = []
    pos = []
    last = None
    cnt = 0
    for b in bits:
        pos.append(len(out))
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
    return out, pos


def sbits(fr, crc_xor=0):
    return stuff(frame_unstuffed(fr[0], fr[1], fr[2], fr[3], crc_xor))[0]


def exp_rx(fr):
    idw, dlc, d0, d1 = fr
    ide = (idw >> 30) & 1
    rtr = (idw >> 29) & 1
    rid = idw & 0x7FFC0000
    if ide:
        rid |= idw & 0x3FFFF
    n = 0 if rtr else min(dlc & 0xF, 8)
    data = ((d0 & 0xFFFFFFFF) | ((d1 & 0xFFFFFFFF) << 32)) & ((1 << (8 * n)) - 1)
    return (rid, dlc & 0xF, data & 0xFFFFFFFF, data >> 32)


def arb_seq(idw):
    ide = (idw >> 30) & 1
    rtr = (idw >> 29) & 1
    base = (idw >> 18) & 0x7FF
    ex = idw & 0x3FFFF
    s = bits_of(base, 11)
    if ide:
        s += [1, 1] + bits_of(ex, 18) + [rtr]
    else:
        s += [rtr, 0]
    return s


def zero_runs(rec):
    runs = []
    i = 0
    while i < len(rec):
        if rec[i] == 0:
            j = i
            while j < len(rec) and rec[j] == 0:
                j += 1
            runs.append((i, j - i))
            i = j
        else:
            i += 1
    return runs


def btr_params(btr):
    q = (btr & 0x3F) + 1
    prop = ((btr >> 6) & 7) + 1
    ps1 = ((btr >> 9) & 7) + 1
    f = (btr >> 12) & 7
    ps2 = f + 1 if f >= 1 else 2
    tseg1 = prop + ps1
    return q, tseg1, ps2, q * (1 + tseg1 + ps2), q * (1 + tseg1)


# ---------------------------------------------------------------- bus helpers
async def do_reset(dut):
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


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await do_reset(dut)


async def reset_again(dut):
    await FallingEdge(dut.PCLK)
    await do_reset(dut)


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


async def wr(dut, ch, off, data):
    await apb_write(dut, ra(ch, off), data)


async def pk(dut, addr):
    """Read PRDATA combinationally in the current cycle (call in 2nd half of cycle)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def rd(dut, addr):
    await FallingEdge(dut.PCLK)
    return await pk(dut, addr)


async def wait_until(dut, addr, pred, limit, what, step=1):
    n = 0
    while n < limit:
        if step > 1:
            await ClockCycles(dut.PCLK, step - 1)
        await FallingEdge(dut.PCLK)
        n += step
        v = await pk(dut, addr)
        if pred(v):
            return v
    assert False, "timeout waiting for " + what


async def at(dut, cur, t):
    if t > cur:
        await ClockCycles(dut.PCLK, t - cur)
        await FallingEdge(dut.PCLK)
    return t


async def read_rx(dut, ch):
    await FallingEdge(dut.PCLK)
    a = await pk(dut, ra(ch, R_RXID))
    b = await pk(dut, ra(ch, R_RXDLC))
    c = await pk(dut, ra(ch, R_RXD0))
    await FallingEdge(dut.PCLK)
    d = await pk(dut, ra(ch, R_RXD1))
    return (a, b, c, d)


async def load_tx(dut, ch, fr):
    await wr(dut, ch, R_TXID, fr[0])
    await wr(dut, ch, R_TXDLC, fr[1])
    await wr(dut, ch, R_TXD0, fr[2])
    await wr(dut, ch, R_TXD1, fr[3])


def check_seq(rec, s, seq, tag):
    for k, b in enumerate(seq):
        seg = rec[s + BL * k: s + BL * (k + 1)]
        assert len(seg) == BL, tag + ": record too short"
        assert all(v == b for v in seg), tag + ": wrong level in bit " + str(k)


def check_runs(rec, exp, lead, tag):
    runs = zero_runs(rec)
    assert len(runs) == len(exp), tag + ": zero runs " + str(runs) + " expected " + str(exp)
    for (st, ln), (k, nb) in zip(runs, exp):
        b = lead + BL * k
        assert b <= st <= b + 5, tag + ": run start " + str(st) + " expected near " + str(b)
        assert ln == BL * nb, tag + ": run length " + str(ln)


# ================================================================ tests
@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    for ch in (0, 1):
        for off in range(0, 0x50, 4):
            exp = 1 if off == R_MODE else (0x2281 if off == R_BTR else 0)
            v = await apb_read(dut, ra(ch, off))
            assert v == exp, "reset ch" + str(ch) + " off " + hex(off) + " got " + hex(v)
    assert await apb_read(dut, A_VERSION) == 0x43414E02
    assert await apb_read(dut, A_IRQSUM) == 0
    for a in (0x201, 0x202, 0x203, 0xFFFF0200, 0x12340200, 0x00010200):
        assert await apb_read(dut, a) == 0x43414E02, hex(a)
    for a in (0x0050, 0x007C, 0x00FC, 0x0150, 0x01FC, 0x0208, 0x020C, 0x02FC,
              0x0300, 0x0400, 0x0328, 0xFF00, 0x8000, 0x1000, 0x1200):
        assert await apb_read(dut, a) == 0, hex(a)
    for a in (0x0001, 0x0003, 0xABCD0002):
        assert await apb_read(dut, a) == 1, hex(a)
    for a in (0x010D, 0x5555010F):
        assert await apb_read(dut, a) == 0x2281, hex(a)
    await FallingEdge(dut.PCLK)
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def test_register_access(dut):
    await start(dut)
    for off in (R_STATUS, R_ECC, R_ALC, R_RECOV, R_RXID, R_RXDLC, R_RXD0, R_RXD1, R_CMD):
        await wr(dut, 0, off, 0xFFFFFFFF)
    await apb_write(dut, A_VERSION, 0)
    await apb_write(dut, A_IRQSUM, 3)
    for off in (R_STATUS, R_ECC, R_ALC, R_RECOV, R_RXID, R_RXDLC, R_RXD0, R_RXD1, R_CMD, R_IRQST):
        v = await apb_read(dut, ra(0, off))
        assert v == 0, "ro reg " + hex(off) + " " + hex(v)
    assert await apb_read(dut, A_VERSION) == 0x43414E02
    assert await apb_read(dut, A_IRQSUM) == 0
    writes = [
        (R_BTR, 0xFFFFFFFF, 0x37FFF),
        (R_IRQEN, 0xFFFFFFFF, 0x3FF),
        (R_ACODE, 0xFFFFFFFF, 0xFFFFFFFF),
        (R_AMASK, 0xA5A5A5A5, 0xA5A5A5A5),
        (R_TXID, 0xFFFFFFFF, 0x7FFFFFFF),
        (R_TXDLC, 0xFFFFFFFF, 0xF),
        (R_TXD0, 0x12345678, 0x12345678),
        (R_TXD1, 0x9ABCDEF0, 0x9ABCDEF0),
        (R_BTR, 0x0001F2C5, 0x0001F2C5 & 0x37FFF),
    ]
    for off, w, e in writes:
        await wr(dut, 0, off, w)
        v = await apb_read(dut, ra(0, off))
        assert v == e, "rw " + hex(off) + " got " + hex(v)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    await wr(dut, 0, R_ERRCNT, 0xFFFFFFFF)
    assert await apb_read(dut, ra(0, R_ERRCNT)) == 0xFF01FF
    assert await rd(dut, ra(0, R_STATUS)) == 0x50
    assert await rd(dut, ra(0, R_IRQST)) == (I_EWI | I_BOI)
    assert await pk(dut, A_IRQSUM) == 1
    assert int(dut.IRQ.value) == 1
    # channel 1 untouched
    for off, e in ((R_MODE, 1), (R_BTR, 0x2281), (R_ACODE, 0), (R_AMASK, 0), (R_IRQEN, 0),
                   (R_TXID, 0), (R_TXDLC, 0), (R_TXD0, 0), (R_TXD1, 0), (R_ERRCNT, 0),
                   (R_STATUS, 0), (R_IRQST, 0)):
        assert await apb_read(dut, ra(1, off)) == e, "ch1 " + hex(off)
    # W1C
    await wr(dut, 0, R_IRQST, I_EWI)
    assert await rd(dut, ra(0, R_IRQST)) == I_BOI
    await wr(dut, 0, R_IRQST, 0)
    assert await rd(dut, ra(0, R_IRQST)) == I_BOI
    await wr(dut, 0, R_IRQST, 0xFFFFFEFF)
    assert await rd(dut, ra(0, R_IRQST)) == I_BOI
    await wr(dut, 0, R_IRQST, I_BOI)
    assert await rd(dut, ra(0, R_IRQST)) == 0
    assert int(dut.IRQ.value) == 0
    await wr(dut, 0, R_ERRCNT, 0)
    assert await rd(dut, ra(0, R_ERRCNT)) == 0
    await wr(dut, 0, R_ERRCNT, 0x00AB0123)
    assert await rd(dut, ra(0, R_ERRCNT)) == 0xAB0123
    await wr(dut, 0, R_ERRCNT, 0)
    # MODE rules
    await wr(dut, 0, R_MODE, 0xFFFFFFFF)
    assert await pk(dut, ra(0, R_MODE)) == 7
    st = await pk(dut, ra(0, R_STATUS))
    assert (st >> 8) & 0xF == 0  # AUDIT: MODE.RESET=1 (reads 7) means reset mode, STATE 0 (spec 86, 376)
    await wr(dut, 0, R_BTR, 0)
    assert await rd(dut, ra(0, R_BTR)) == 0  # AUDIT: still in reset mode, BTR writable (spec 48)
    await wr(dut, 0, R_ERRCNT, 0x00050007)
    assert await rd(dut, ra(0, R_ERRCNT)) == 0x50007  # AUDIT: reset mode, ERRCNT writable (spec 340)
    await wr(dut, 0, R_MODE, 0)
    assert await rd(dut, ra(0, R_MODE)) == 0  # AUDIT: spec 364, RESET=1 before so LISTEN/LOOPBACK load 0
    await wr(dut, 0, R_MODE, 1)
    assert await rd(dut, ra(0, R_MODE)) == 1  # AUDIT: spec 364
    assert (await pk(dut, ra(0, R_STATUS))) == 0
    await wr(dut, 0, R_MODE, 0)
    assert await rd(dut, ra(0, R_MODE)) == 0
    await wr(dut, 0, R_MODE, 1)
    assert await rd(dut, ra(0, R_MODE)) == 1
    await wr(dut, 0, R_MODE, 2)
    assert await rd(dut, ra(0, R_MODE)) == 2
    await wr(dut, 0, R_MODE, 5)
    assert await rd(dut, ra(0, R_MODE)) == 3
    await wr(dut, 0, R_MODE, 4)
    assert await rd(dut, ra(0, R_MODE)) == 4
    await wr(dut, 0, R_MODE, 0xFFFFFFF9)
    assert await rd(dut, ra(0, R_MODE)) == 5
    assert await rd(dut, ra(0, R_STATUS)) == 0


@cocotb.test()
async def test_apb_protocol(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = ra(0, R_ACODE)
    dut.PWDATA.value = 0xDEADBEEF
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    for _ in range(2):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    for _ in range(2):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await pk(dut, ra(0, R_ACODE)) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = ra(0, R_ACODE)
    dut.PWDATA.value = 0x11
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = ra(0, R_AMASK)
    dut.PWDATA.value = 0x22
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = ra(1, R_ACODE)
    dut.PWDATA.value = 0x33
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await pk(dut, ra(0, R_ACODE)) == 0x11
    assert await pk(dut, ra(0, R_AMASK)) == 0x22
    assert await pk(dut, ra(1, R_ACODE)) == 0x33
    await apb_write(dut, 0x0328, 0x99)
    await apb_write(dut, 0x0228, 0x98)
    await apb_write(dut, 0x1028, 0x97)
    await apb_write(dut, 0xFFFF0129, 0x44)
    await apb_write(dut, 0x0000002A, 0x55)
    assert await apb_read(dut, ra(1, R_ACODE)) == 0x44
    assert await apb_read(dut, ra(0, R_ACODE)) == 0x55
    assert await apb_read(dut, ra(0, R_AMASK)) == 0x22


@cocotb.test()
async def test_errcnt_status_irq(dut):
    await start(dut)
    steps = [
        (95, 0, 0x00, 0),
        (96, 0, 0x10, I_EWI),
        (127, 95, 0x10, 0),
        (128, 0, 0x30, I_EPI),
        (0, 128, 0x30, 0),
        (0, 127, 0x10, I_EPI),
        (256, 0, 0x50, I_BOI),
        (255, 255, 0x30, I_EPI | I_BOI),
        (511, 255, 0x50, I_EPI | I_BOI),
        (0, 96, 0x10, I_BOI),
        (0, 0, 0x00, I_EWI),
        (300, 200, 0x50, I_EWI | I_BOI),
        (0, 0, 0x00, I_EWI | I_BOI),
    ]
    for tec, rec, flags, irq in steps:
        await wr(dut, 0, R_IRQST, 0x3FF)
        await wr(dut, 0, R_ERRCNT, tec | (rec << 16))
        st = await pk(dut, ra(0, R_STATUS))
        assert st == flags, "status for " + str(tec) + "/" + str(rec) + " " + hex(st)
        assert await pk(dut, ra(0, R_IRQST)) == 0
        assert await pk(dut, ra(0, R_ERRCNT)) == tec | (rec << 16)
        v = await rd(dut, ra(0, R_IRQST))
        assert v == irq, "irq for " + str(tec) + "/" + str(rec) + " " + hex(v)
        v = await rd(dut, ra(0, R_IRQST))
        assert v == irq
    # set has priority over W1C at the same edge
    await wr(dut, 0, R_IRQST, 0x3FF)
    assert await rd(dut, ra(0, R_IRQST)) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = ra(0, R_ERRCNT)
    dut.PWDATA.value = 96
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = ra(0, R_IRQST)
    dut.PWDATA.value = I_EWI
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await pk(dut, ra(0, R_IRQST)) == I_EWI
    await wr(dut, 0, R_IRQST, I_EWI)
    assert await pk(dut, ra(0, R_IRQST)) == 0


@cocotb.test()
async def test_irq_outputs(dut):
    await start(dut)
    await wr(dut, 1, R_ERRCNT, 100)
    assert await rd(dut, ra(1, R_IRQST)) == I_EWI
    assert await pk(dut, A_IRQSUM) == 0
    assert int(dut.IRQ.value) == 0
    await wr(dut, 1, R_IRQEN, I_EWI)
    assert await pk(dut, A_IRQSUM) == 2
    assert int(dut.IRQ.value) == 1
    await wr(dut, 1, R_IRQEN, 0x3BF)
    assert await pk(dut, A_IRQSUM) == 0
    assert int(dut.IRQ.value) == 0
    await wr(dut, 0, R_ERRCNT, 200 << 16)
    await ClockCycles(dut.PCLK, 2)
    assert await rd(dut, ra(0, R_IRQST)) == (I_EWI | I_EPI)
    await wr(dut, 0, R_IRQEN, I_EPI)
    assert await pk(dut, A_IRQSUM) == 1
    assert int(dut.IRQ.value) == 1
    await wr(dut, 1, R_IRQEN, I_EWI)
    assert await pk(dut, A_IRQSUM) == 3
    await wr(dut, 0, R_IRQST, I_EPI)
    assert await pk(dut, A_IRQSUM) == 2
    assert int(dut.IRQ.value) == 1
    await wr(dut, 1, R_IRQST, I_EWI)
    assert await pk(dut, A_IRQSUM) == 0
    assert int(dut.IRQ.value) == 0
    assert await pk(dut, ra(0, R_IRQST)) == I_EWI
    assert await pk(dut, ra(1, R_IRQST)) == 0


@cocotb.test()
async def test_async_reset(dut):
    await start(dut)
    await wr(dut, 0, R_ACODE, 0x12345678)
    await wr(dut, 0, R_IRQEN, I_EWI)
    await wr(dut, 0, R_ERRCNT, 100)
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    await load_tx(dut, 0, (std(0x0F0), 1, 0x80, 0))
    await wr(dut, 0, R_MODE, 0)
    await wr(dut, 0, R_CMD, 1)
    found = False
    for _ in range(600):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            found = True
            break
    assert found, "no SOF"
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert await pk(dut, ra(0, R_ACODE)) == 0
    assert await pk(dut, ra(0, R_MODE)) == 1
    assert await pk(dut, ra(0, R_STATUS)) == 0
    await FallingEdge(dut.PCLK)
    assert await pk(dut, ra(0, R_ERRCNT)) == 0
    assert await pk(dut, ra(0, R_IRQEN)) == 0
    assert await pk(dut, ra(0, R_TXID)) == 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    for _ in range(5):
        await FallingEdge(dut.PCLK)
        assert int(dut.can0_tx_o.value) == 1
    assert await pk(dut, ra(0, R_IRQST)) == 0


async def integ(dut, ch, btr, loop=False, rx=1):
    await wr(dut, ch, R_BTR, btr)
    assert await rd(dut, ra(ch, R_BTR)) == btr & 0x37FFF
    dut.can_rx_i.value = rx
    assert await pk(dut, ra(ch, R_STATUS)) == 0
    q, tseg1, ps2, bitlen, sp0 = btr_params(btr)
    sps = [sp0 + k * bitlen for k in range(11)]
    tx = dut.can0_tx_o if ch == 0 else dut.can1_tx_o
    await wr(dut, ch, R_MODE, 4 if loop else 0)
    for t in range(sps[10] + 4):
        if t:
            await FallingEdge(dut.PCLK)
        st = await pk(dut, ra(ch, R_STATUS))
        rc = await pk(dut, ra(ch, R_RECOV))
        cnt = 0
        for s in sps:
            if s <= t:
                cnt += 1
        if cnt < 11:
            es, er = 1, cnt
        else:
            es, er = 2, 0
        assert st == (es << 8), "btr " + hex(btr) + " t=" + str(t) + " status " + hex(st)
        assert rc == er, "btr " + hex(btr) + " t=" + str(t) + " recov " + hex(rc)
        assert int(tx.value) == 1


@cocotb.test()
async def test_integration_timing(dut):
    await start(dut)
    for ch, btr in ((0, 0x2281), (0, 0x0000), (1, 0x00C2), (1, 0x1445), (0, 0x37FC3)):
        await reset_again(dut)
        await integ(dut, ch, btr)


@cocotb.test()
async def test_busoff_recovery(dut):
    await start(dut)
    await wr(dut, 0, R_BTR, 0)
    await wr(dut, 0, R_ERRCNT, 300 | (200 << 16))
    assert await rd(dut, ra(0, R_ERRCNT)) == 300 | (200 << 16)
    await ClockCycles(dut.PCLK, 3)
    await wr(dut, 0, R_IRQST, 0x3FF)
    await wr(dut, 0, R_MODE, 0)
    cur = 0
    assert await pk(dut, ra(0, R_STATUS)) == 0x950
    assert await pk(dut, ra(0, R_RECOV)) == 0
    checks = [(2, 0), (3, 1), (52, 10), (53, 0x100), (58, 0x101), (3503, 0x3F08)]
    for t, e in checks:
        cur = await at(dut, cur, t)
        v = await pk(dut, ra(0, R_RECOV))
        assert v == e, "recov at " + str(t) + " " + hex(v)
        assert await pk(dut, ra(0, R_STATUS)) == 0x950
    cur = await at(dut, cur, 7037)
    assert await pk(dut, ra(0, R_RECOV)) == 0x7F0A
    assert await pk(dut, ra(0, R_STATUS)) == 0x950
    assert await pk(dut, ra(0, R_ERRCNT)) == 300 | (200 << 16)
    cur = await at(dut, cur, 7038)
    assert await pk(dut, ra(0, R_STATUS)) == 0x200
    assert await pk(dut, ra(0, R_ERRCNT)) == 0
    assert await pk(dut, ra(0, R_RECOV)) == 0
    assert await pk(dut, ra(0, R_IRQST)) == 0
    cur = await at(dut, cur, 7039)
    assert await pk(dut, ra(0, R_IRQST)) == (I_EWI | I_BOI)
    assert await pk(dut, ra(0, R_STATUS)) == 0x200
    # dominant bit during recovery restarts only RUN
    await wr(dut, 0, R_MODE, 1)
    await wr(dut, 0, R_ERRCNT, 256)
    await wr(dut, 0, R_MODE, 0)
    st = await pk(dut, ra(0, R_STATUS))
    assert (st >> 8) & 0xF == 9
    await wait_until(dut, ra(0, R_RECOV), lambda v: v == 0x102, 300, "RUNS=1,RUN=2")
    dut.can_rx_i.value = 0
    vals = []
    for i in range(25):
        await FallingEdge(dut.PCLK)
        if i == 8:
            dut.can_rx_i.value = 1
        vals.append(await pk(dut, ra(0, R_RECOV)))
    assert any(v == 0x100 for v in vals), str(vals)
    assert all((v >> 8) == 1 for v in vals), str(vals)
    assert await pk(dut, ra(0, R_ERRCNT)) == 256


@cocotb.test()
async def test_txreq_abort(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await load_tx(dut, 0, (0x11111111, 3, 0xAABBCCDD, 0x01020304))
    await wr(dut, 0, R_CMD, 1)
    assert await rd(dut, ra(0, R_STATUS)) == 0
    await wr(dut, 0, R_CMD, 2)
    assert await rd(dut, ra(0, R_STATUS)) == 0
    await wr(dut, 0, R_CMD, 4)
    assert await rd(dut, ra(0, R_STATUS)) == 0
    assert await pk(dut, ra(0, R_IRQST)) == 0
    await wr(dut, 0, R_MODE, 0)
    assert await pk(dut, ra(0, R_STATUS)) == 0x100
    await wr(dut, 0, R_CMD, 1)
    assert await pk(dut, ra(0, R_STATUS)) == 0x101
    await load_tx(dut, 0, (0x22222222, 9, 1, 2))
    assert await rd(dut, ra(0, R_TXID)) == 0x11111111
    assert await pk(dut, ra(0, R_TXDLC)) == 3
    assert await pk(dut, ra(0, R_TXD0)) == 0xAABBCCDD
    assert await rd(dut, ra(0, R_TXD1)) == 0x01020304
    await wr(dut, 0, R_CMD, 1)
    assert await pk(dut, ra(0, R_STATUS)) == 0x101
    await wr(dut, 0, R_CMD, 2)
    assert await pk(dut, ra(0, R_STATUS)) == 0x105
    assert await pk(dut, ra(0, R_IRQST)) == 0
    assert await rd(dut, ra(0, R_STATUS)) == 0x100
    assert await pk(dut, ra(0, R_IRQST)) == I_ABI
    assert await rd(dut, ra(0, R_STATUS)) == 0x100
    await load_tx(dut, 0, (0x22222222, 9, 1, 2))
    assert await rd(dut, ra(0, R_TXID)) == 0x22222222
    assert await pk(dut, ra(0, R_TXDLC)) == 9
    assert await pk(dut, ra(0, R_TXD0)) == 1
    assert await rd(dut, ra(0, R_TXD1)) == 2
    await wr(dut, 0, R_IRQST, 0x3FF)
    await wr(dut, 0, R_CMD, 3)
    assert await pk(dut, ra(0, R_STATUS)) == 0x101
    for _ in range(3):
        assert await rd(dut, ra(0, R_STATUS)) == 0x101
    assert await pk(dut, ra(0, R_IRQST)) == 0
    await wr(dut, 0, R_CMD, 6)
    assert await pk(dut, ra(0, R_STATUS)) == 0x105
    assert await rd(dut, ra(0, R_STATUS)) == 0x100
    assert await pk(dut, ra(0, R_IRQST)) == I_ABI
    await wr(dut, 0, R_CMD, 1)
    assert await pk(dut, ra(0, R_STATUS)) == 0x101
    await wr(dut, 0, R_MODE, 1)
    assert await pk(dut, ra(0, R_STATUS)) == 0
    # listen-only ignores TXREQ
    await wr(dut, 0, R_MODE, 2)
    assert await pk(dut, ra(0, R_STATUS)) == 0x100
    await wr(dut, 0, R_CMD, 1)
    assert await pk(dut, ra(0, R_STATUS)) == 0x100
    assert await rd(dut, ra(0, R_STATUS)) == 0x100
    assert await pk(dut, ra(0, R_MODE)) == 2
    # normal mode with dominant bus never integrates
    await wr(dut, 0, R_MODE, 1)
    await wr(dut, 0, R_MODE, 0)
    for _ in range(30):
        await ClockCycles(dut.PCLK, 9)
        await FallingEdge(dut.PCLK)
        assert await pk(dut, ra(0, R_STATUS)) == 0x100
        assert await pk(dut, ra(0, R_RECOV)) == 0
    # loopback ignores the bus entirely
    await wr(dut, 0, R_MODE, 1)
    await integ(dut, 0, 0x2281, loop=True, rx=0)


async def lb_send(dut, fr, limit=6000):
    await load_tx(dut, 0, fr)
    await wr(dut, 0, R_CMD, 1)
    return await wait_until(dut, ra(0, R_IRQST), lambda v: v & I_TXI, limit, "TXI", step=4)


async def lb_setup(dut):
    await wr(dut, 0, R_BTR, 0x2280)
    await wr(dut, 0, R_AMASK, 0xFFFFFFFF)
    await wr(dut, 1, R_AMASK, 0xFFFFFFFF)
    await wr(dut, 1, R_MODE, 0)
    await wr(dut, 0, R_MODE, 4)
    await wait_until(dut, ra(0, R_STATUS), lambda v: v == 0x200, 1000, "idle")


@cocotb.test()
async def test_loopback_frames(dut):
    await start(dut)
    await lb_setup(dut)
    await wr(dut, 0, R_IRQEN, I_TXI)
    rng = random.Random(1234)
    frames = [
        (std(0x123), 8, 0x44332211, 0x88776655),
        (std(0x7FF, 0x2A5A5), 4, 0xDEADBEEF, 0xCAFEBABE),
        (ext(0x15A5A5A5), 3, 0x00FF00FF, 0x12345678),
        (ext(0x0F0F0F0F, 1), 15, 0xFFFFFFFF, 0xFFFFFFFF),
        (std(0x001, 0, 1), 0, 0x11111111, 0),
        (std(0x400), 12, 0x01020304, 0x05060708),
        (std(0x000), 0, 0xFFFFFFFF, 0xFFFFFFFF),
        (ext(0x00000000), 8, 0, 0),
    ]
    for _ in range(5):
        ide = rng.randint(0, 1)
        rtr = 1 if rng.random() < 0.25 else 0
        if ide:
            idw = ext(rng.getrandbits(29), rtr)
        else:
            idw = std(rng.getrandbits(11), rng.getrandbits(18), rtr)
        frames.append((idw, rng.randint(0, 15), rng.getrandbits(32), rng.getrandbits(32)))
    for fr in frames:
        await load_tx(dut, 0, fr)
        await wr(dut, 0, R_CMD, 1)
        ok = False
        for _ in range(6000):
            await FallingEdge(dut.PCLK)
            assert int(dut.can0_tx_o.value) == 1, "loopback drove the bus"
            assert int(dut.can1_tx_o.value) == 1
            v = await pk(dut, ra(0, R_IRQST))
            if v & I_TXI:
                ok = True
                break
        assert ok, "no TXI in loopback"
        assert v == (I_TXI | I_RXI), hex(v)
        assert int(dut.IRQ.value) == 1
        assert await pk(dut, A_IRQSUM) == 1
        st = await pk(dut, ra(0, R_STATUS))
        assert st & 0x7 == 0 and ((st >> 12) & 7) == 1, hex(st)
        rx = await read_rx(dut, 0)
        assert rx == exp_rx(fr), "rx " + str([hex(x) for x in rx]) + " exp " + str([hex(x) for x in exp_rx(fr)])
        await wr(dut, 0, R_CMD, 4)
        st = await pk(dut, ra(0, R_STATUS))
        assert (st >> 12) & 7 == 0
        assert await read_rx(dut, 0) == (0, 0, 0, 0)
        await wr(dut, 0, R_IRQST, 0x3FF)
        assert int(dut.IRQ.value) == 0
    await wait_until(dut, ra(0, R_STATUS), lambda v: v == 0x200, 500, "idle")
    assert await pk(dut, ra(0, R_ERRCNT)) == 0
    assert await pk(dut, ra(0, R_ECC)) == 0
    assert await pk(dut, ra(0, R_ALC)) == 0
    assert await rd(dut, ra(1, R_IRQST)) == 0
    assert await pk(dut, ra(1, R_STATUS)) == 0x200


@cocotb.test()
async def test_filter_and_overrun(dut):
    await start(dut)
    await lb_setup(dut)
    cases = [
        (std(0x123), 0, (std(0x123), 1, 0x55, 0), True),
        (std(0x123), 0, (std(0x123, 0x155), 1, 0x55, 0), True),
        (std(0x123, 0x155), 0, (std(0x123, 0x155), 1, 0x55, 0), False),
        (std(0x123), 0, (std(0x123, 0, 1), 1, 0, 0), False),
        (std(0x123), 1 << 29, (std(0x123, 0, 1), 1, 0, 0), True),
        (std(0x123), 0, (std(0x122), 1, 0x66, 0), False),
        (std(0x123), 1 << 18, (std(0x122), 1, 0x66, 0), True),
        (0x80000000, 0x7FFFFFFF, (std(0x7FF), 0, 0, 0), False),
        (0x80000000, 0xFFFFFFFF, (std(0x7FF), 0, 0, 0), True),
        (ext(0x0ABCDEF5), 0xF, (ext(0x0ABCDEF1), 2, 0x1234, 0), True),
        (ext(0x0ABCDEF5), 0xF, (ext(0x0ABCDEE5), 2, 0x1234, 0), False),
        (ext(0x2AB << 18), 0, (std(0x2AB), 1, 0x77, 0), False),
        (std(0x2AB), 1 << 30, (ext(0x2AB << 18), 1, 0x77, 0), True),
    ]
    for acode, amask, fr, acc in cases:
        await wr(dut, 0, R_ACODE, acode)
        await wr(dut, 0, R_AMASK, amask)
        v = await lb_send(dut, fr)
        st = await pk(dut, ra(0, R_STATUS))
        if acc:
            assert v == (I_TXI | I_RXI), "accept " + hex(acode) + " " + hex(v)
            assert (st >> 12) & 7 == 1
            assert await read_rx(dut, 0) == exp_rx(fr)
            await wr(dut, 0, R_CMD, 4)
        else:
            assert v == I_TXI, "reject " + hex(acode) + " " + hex(v)
            assert (st >> 12) & 7 == 0
        await wr(dut, 0, R_IRQST, 0x3FF)
    # overrun
    await wr(dut, 0, R_ACODE, 0)
    await wr(dut, 0, R_AMASK, 0xFFFFFFFF)
    frs = [(std(0x100 + i), 2, 0x1111 * (i + 1), 0) for i in range(5)]
    for i in range(4):
        v = await lb_send(dut, frs[i])
        assert v == (I_TXI | I_RXI)
        st = await pk(dut, ra(0, R_STATUS))
        assert (st >> 12) & 7 == i + 1
        await wr(dut, 0, R_IRQST, 0x3FF)
    v = await lb_send(dut, frs[4])
    assert v == (I_TXI | I_DOI), hex(v)
    st = await pk(dut, ra(0, R_STATUS))
    assert (st >> 12) & 7 == 4
    assert await read_rx(dut, 0) == exp_rx(frs[0])
    await wait_until(dut, ra(0, R_STATUS), lambda x: (x >> 8) & 0xF == 2, 500, "idle")
    await wr(dut, 0, R_MODE, 1)
    st = await pk(dut, ra(0, R_STATUS))
    assert st == 0x4000, hex(st)
    assert await read_rx(dut, 0) == exp_rx(frs[0])
    await wr(dut, 0, R_MODE, 4)
    for i in range(4):
        assert await read_rx(dut, 0) == exp_rx(frs[i])
        await wr(dut, 0, R_CMD, 4)
        st = await pk(dut, ra(0, R_STATUS))
        assert (st >> 12) & 7 == 3 - i
    assert await read_rx(dut, 0) == (0, 0, 0, 0)
    await wr(dut, 0, R_CMD, 4)
    assert (await pk(dut, ra(0, R_STATUS)) >> 12) & 7 == 0
    await wr(dut, 0, R_IRQST, 0x3FF)
    v = await lb_send(dut, frs[4])
    assert v == (I_TXI | I_RXI)
    assert (await pk(dut, ra(0, R_STATUS)) >> 12) & 7 == 1
    assert await read_rx(dut, 0) == exp_rx(frs[4])


def check_tx_success(rec0, rec1, s, sb):
    n = len(sb)
    assert all(v == 1 for v in rec0[:s])
    assert all(v == 1 for v in rec1[:s])
    seq = sb + [1, 1]
    check_seq(rec0, s, seq, "tx")
    assert all(v == 1 for v in rec0[s + BL * len(seq):]), "tx not recessive after ACK slot"
    runs = zero_runs(rec1)
    ack = s + BL * (n + 1)
    assert len(runs) == 1, "receiver zero runs " + str(runs)
    assert ack <= runs[0][0] <= ack + 5, "ack start " + str(runs[0][0]) + " vs " + str(ack)
    assert runs[0][1] == BL


@cocotb.test()
async def test_normal_tx_waveform(dut):
    await start(dut)
    await wr(dut, 1, R_AMASK, 0xFFFFFFFF)
    await wr(dut, 1, R_ERRCNT, 5 << 16)
    await wr(dut, 1, R_MODE, 0)
    await ClockCycles(dut.PCLK, 260)
    frames = [
        (std(0x5A5), 3, 0x00C3A55A, 0),
        (ext(0x1F0F00FF), 8, 0xFFFFFFFF, 0x00000000),
        (std(0x000, 0, 1), 2, 0, 0),
        (ext(0x00000000), 15, 0x01234567, 0x89ABCDEF),
    ]
    tec = 3
    rec_ = 5
    await wr(dut, 0, R_ERRCNT, tec)
    for idx, fr in enumerate(frames):
        await load_tx(dut, 0, fr)
        if idx == 0:
            await wr(dut, 0, R_MODE, 0)
        await wr(dut, 0, R_CMD, 1)
        sb = sbits(fr)
        n = len(sb)
        rec0 = []
        rec1 = []
        total = (195 if idx == 0 else 120) + BL * (n + 22)
        for _ in range(total):
            rec0.append(int(dut.can0_tx_o.value))
            rec1.append(int(dut.can1_tx_o.value))
            await FallingEdge(dut.PCLK)
        assert 0 in rec0, "no SOF"
        s = rec0.index(0)
        if idx == 0:
            assert s == 195, "SOF at " + str(s)
        else:
            assert s < 120
        check_tx_success(rec0, rec1, s, sb)
        tec = max(tec - 1, 0)
        rec_ = max(rec_ - 1, 0)
        await wait_until(dut, ra(0, R_STATUS), lambda v: v == 0x200, 400, "ch0 idle")
        await wait_until(dut, ra(1, R_STATUS), lambda v: v == 0x1200, 400, "ch1 idle")
        assert await pk(dut, ra(0, R_IRQST)) == I_TXI
        assert await pk(dut, ra(1, R_IRQST)) == I_RXI
        assert await rd(dut, ra(0, R_ERRCNT)) == tec
        assert await pk(dut, ra(1, R_ERRCNT)) == rec_ << 16
        assert await pk(dut, ra(0, R_ECC)) == 0
        assert await rd(dut, ra(1, R_ECC)) == 0
        assert await read_rx(dut, 1) == exp_rx(fr)
        await wr(dut, 1, R_CMD, 4)
        await wr(dut, 0, R_IRQST, 0x3FF)
        await wr(dut, 1, R_IRQST, 0x3FF)


@cocotb.test()
async def test_ack_error_and_passive(dut):
    await start(dut)
    fr = (std(0x3C5), 1, 0x96, 0)
    await load_tx(dut, 0, fr)
    await wr(dut, 0, R_MODE, 0)
    await wr(dut, 0, R_CMD, 1)
    sb = sbits(fr)
    n = len(sb)
    seq = sb + [1, 1]
    s = 195
    s2 = s + BL * (n + 19)
    rec0 = []
    tec_log = {}
    for _i in range(s2 + BL * len(seq) + 4):
        rec0.append(int(dut.can0_tx_o.value))
        if _i in (s2 + BL * (n + 1), s2 + BL * (n + 2) + 3):
            tec_log[_i - s2] = await pk(dut, ra(0, R_ERRCNT))
        await FallingEdge(dut.PCLK)
    cocotb.log.info("AUDIT n=%d TEC at attempt-2 offsets %s" % (n, tec_log))
    assert tec_log[BL * (n + 1)] == 8 and tec_log[BL * (n + 2) + 3] == 16
    assert rec0.index(0) == s
    check_seq(rec0, s, seq, "attempt1")
    fz = s + BL * (n + 2)
    assert all(v == 0 for v in rec0[fz: fz + 6 * BL]), "active error flag"
    assert all(v == 1 for v in rec0[fz + 6 * BL: s2]), "delimiter/intermission"
    check_seq(rec0, s2, seq, "attempt2")
    assert await pk(dut, ra(0, R_ECC)) == 0xC
    assert await pk(dut, ra(0, R_ERRCNT)) == 16  # AUDIT: the window ends after attempt 2's ACK slot sample point, so two ACK errors (+8 each, spec 321) have happened
    assert await pk(dut, ra(0, R_IRQST)) == I_BEI
    assert await rd(dut, ra(0, R_ALC)) == 0
    await wait_until(dut, ra(0, R_ERRCNT), lambda v: v >= 128, 30000, "TEC 128", step=16)
    assert await pk(dut, ra(0, R_ERRCNT)) == 128
    st = await pk(dut, ra(0, R_STATUS))
    assert st & 0x71 == 0x31, hex(st)
    v = await pk(dut, ra(0, R_IRQST))
    assert v & (I_EWI | I_EPI | I_BEI) == (I_EWI | I_EPI | I_BEI)
    assert v & (I_TXI | I_RXI | I_ALI | I_BOI) == 0
    await ClockCycles(dut.PCLK, 4000)
    assert await rd(dut, ra(0, R_ERRCNT)) == 128
    assert await pk(dut, ra(0, R_ECC)) == 0xC
    await wr(dut, 0, R_IRQST, 0x3FF)
    await wr(dut, 0, R_CMD, 2)
    await wait_until(dut, ra(0, R_STATUS), lambda x: (x & 1) == 0, 4000, "abort")
    st = await pk(dut, ra(0, R_STATUS))
    assert st & 0x7 == 0
    assert await pk(dut, ra(0, R_IRQST)) & I_ABI
    for _ in range(2500):
        await FallingEdge(dut.PCLK)
        assert int(dut.can0_tx_o.value) == 1
    assert await pk(dut, ra(0, R_ERRCNT)) == 128


@cocotb.test()
async def test_bit_error_and_busoff(dut):
    await start(dut)
    fr = (std(0x0F0), 1, 0x80, 0)
    sb, pos = stuff(frame_unstuffed(*fr))
    p = pos[19]
    assert sb[p] == 1
    for tec0 in (0, 250):
        await reset_again(dut)
        await load_tx(dut, 0, fr)
        await wr(dut, 0, R_ERRCNT, tec0)
        await ClockCycles(dut.PCLK, 3)
        await wr(dut, 0, R_IRQST, 0x3FF)
        await wr(dut, 0, R_MODE, 0)
        await wr(dut, 0, R_CMD, 1)
        rec0 = []
        s = None
        for i in range(195 + BL * (p + 30)):
            v = int(dut.can0_tx_o.value)
            rec0.append(v)
            if s is None and v == 0:
                s = i
            drive = 1
            if s is not None:
                b = s + BL * p
                if b + 3 <= i <= b + 15:
                    drive = 0
            dut.can_rx_i.value = drive
            await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = 1
        assert s == 195, "SOF at " + str(s)
        check_seq(rec0, s, sb[:p], "before error")
        b = s + BL * p
        assert await pk(dut, ra(0, R_ECC)) == 0x9
        if tec0 == 0:
            runs = [r for r in zero_runs(rec0) if r[0] > b]
            assert len(runs) >= 1
            assert b + BL <= runs[0][0] <= b + BL + 4, str(runs[0])
            assert runs[0][1] == 6 * BL
            assert await pk(dut, ra(0, R_ERRCNT)) == 8
            assert await rd(dut, ra(0, R_IRQST)) == I_BEI
            st = await pk(dut, ra(0, R_STATUS))
            assert st & 1
        else:
            assert all(v == 1 for v in rec0[b:]), "bus-off channel must stay recessive"
            assert await pk(dut, ra(0, R_ERRCNT)) == 258
            assert await rd(dut, ra(0, R_STATUS)) == 0x951
            assert await pk(dut, ra(0, R_IRQST)) == (I_BEI | I_EPI | I_BOI)


@cocotb.test()
async def test_arbitration(dut):
    await start(dut)
    cases = [
        ((std(0x123), 1, 0x11, 0), (std(0x124), 1, 0x22, 0)),
        ((std(0x400), 1, 0x33, 0), (std(0x3FF), 1, 0x44, 0)),
        ((ext((0x155 << 18) | 0x2AAAA), 1, 0x55, 0), (std(0x155), 1, 0x66, 0)),
        ((std(0x155, 0, 1), 1, 0, 0), (ext(0x155 << 18), 1, 0x77, 0)),
        ((ext(0x0ABCDEF0), 1, 0x88, 0), (ext(0x0ABCDEF0 ^ (1 << 8)), 1, 0x99, 0)),
        ((ext(0x0ABCDEF0, 1), 1, 0, 0), (ext(0x0ABCDEF0), 1, 0xAA, 0)),
        ((std(0x2F0), 1, 0xBB, 0), (std(0x2F0, 0, 1), 1, 0, 0)),
    ]
    for f0, f1 in cases:
        a0 = arb_seq(f0[0])
        a1 = arb_seq(f1[0])
        i = 0
        while a0[i] == a1[i]:
            i += 1
        loser = 0 if a0[i] == 1 else 1
        winner = 1 - loser
        frs = (f0, f1)
        await reset_again(dut)
        for ch in (0, 1):
            await wr(dut, ch, R_AMASK, 0xFFFFFFFF)
            await load_tx(dut, ch, frs[ch])
        await wr(dut, 0, R_MODE, 0)
        await wr(dut, 1, R_MODE, 0)
        await wr(dut, 0, R_CMD, 1)
        await wr(dut, 1, R_CMD, 1)
        await wait_until(dut, ra(0, R_IRQST), lambda v: v & I_TXI, 15000, "TXI0", step=8)
        await wait_until(dut, ra(1, R_IRQST), lambda v: v & I_TXI, 15000, "TXI1", step=8)
        for ch in (0, 1):
            await wait_until(dut, ra(ch, R_STATUS), lambda v: v == 0x1200, 600, "idle", step=4)
        tag = "case " + hex(f0[0]) + "/" + hex(f1[0])
        assert await pk(dut, ra(loser, R_IRQST)) == (I_TXI | I_RXI | I_ALI), tag
        assert await pk(dut, ra(winner, R_IRQST)) == (I_TXI | I_RXI), tag
        assert await rd(dut, ra(loser, R_ALC)) == i, tag + " alc exp " + str(i)
        assert await pk(dut, ra(winner, R_ALC)) == 0
        assert await pk(dut, ra(0, R_ECC)) == 0
        assert await rd(dut, ra(1, R_ECC)) == 0
        assert await pk(dut, ra(0, R_ERRCNT)) == 0
        assert await pk(dut, ra(1, R_ERRCNT)) == 0
        assert await read_rx(dut, winner) == exp_rx(frs[loser]), tag
        assert await read_rx(dut, loser) == exp_rx(frs[winner]), tag


@cocotb.test()
async def test_rx_bitbang(dut):
    await start(dut)
    await wr(dut, 0, R_ERRCNT, 5 << 16)
    await wr(dut, 0, R_AMASK, 0xFFFFFFFF)
    await wr(dut, 1, R_ERRCNT, 130 << 16)
    await wr(dut, 1, R_AMASK, 0xFFFFFFFF)
    await wr(dut, 0, R_MODE, 0)
    await wr(dut, 1, R_MODE, 0)
    await ClockCycles(dut.PCLK, 260)
    rng = random.Random(77)
    lead = 20

    def rf(idw, dlc):
        return (idw, dlc, rng.getrandbits(32), rng.getrandbits(32))

    async def scenario(drive_bits, runs0, runs1, recs, ecc, irq_set, irq_clr, stored, tag):
        for ch in (0, 1):
            await wr(dut, ch, R_IRQST, 0x3FF)
        for ch in (0, 1):
            st = await rd(dut, ra(ch, R_STATUS))
            assert (st >> 8) & 0xF == 2, tag + " not idle"
        await FallingEdge(dut.PCLK)
        drive = [1] * lead
        for b in drive_bits:
            drive += [b] * BL
        drive += [1] * (BL * 25)
        rec0 = []
        rec1 = []
        for v in drive:
            rec0.append(int(dut.can0_tx_o.value))
            rec1.append(int(dut.can1_tx_o.value))
            dut.can_rx_i.value = v
            await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = 1
        check_runs(rec0, runs0, lead, tag + " ch0")
        check_runs(rec1, runs1, lead, tag + " ch1")
        for ch in (0, 1):
            e = await rd(dut, ra(ch, R_ERRCNT))
            assert e == recs[ch] << 16, tag + " errcnt ch" + str(ch) + " " + hex(e)
            assert await pk(dut, ra(ch, R_ECC)) == ecc[ch], tag + " ecc ch" + str(ch)
            v = await pk(dut, ra(ch, R_IRQST))
            assert v & irq_set[ch] == irq_set[ch], tag + " irq ch" + str(ch) + " " + hex(v)
            assert v & irq_clr[ch] == 0, tag + " irq ch" + str(ch) + " " + hex(v)
            st = await rd(dut, ra(ch, R_STATUS))
            if stored[ch] is None:
                assert (st >> 12) & 7 == 0, tag
            else:
                assert (st >> 12) & 7 == 1, tag
                assert await read_rx(dut, ch) == exp_rx(stored[ch]), tag + " rx ch" + str(ch)
                await wr(dut, ch, R_CMD, 4)

    ALLI = I_RXI | I_TXI | I_DOI | I_ALI | I_BEI | I_OVI
    tail = [1, 1, 1] + [1] * 7 + [1] * 3

    f1 = rf(std(0x5A5), 10)
    sb = sbits(f1)
    n = len(sb)
    await scenario(sb + tail, [(n + 1, 1)], [(n + 1, 1)], (4, 120), (0, 0),
                   (I_RXI, I_RXI), (ALLI ^ I_RXI, ALLI ^ I_RXI), (f1, f1), "S1 valid")

    f2 = rf(ext(0x1555AAAA, 1), 15)
    sb = sbits(f2)
    n = len(sb)
    await scenario(sb + tail, [(n + 1, 1)], [(n + 1, 1)], (3, 119), (0, 0),
                   (I_RXI, I_RXI), (ALLI ^ I_RXI, ALLI ^ I_RXI), (f2, f2), "S2 remote")

    f3 = rf(std(0x2B4), 2)
    sb = sbits(f3, 1)
    n = len(sb)
    await scenario(sb + [1] * 3, [(n + 3, 6)], [(n + 3, 6)], (4, 120), (5, 5),
                   (I_BEI, I_BEI), (ALLI ^ I_BEI, ALLI ^ I_BEI), (None, None), "S3 crc")

    await scenario([0] * 6, [(6, 6)], [(6, 6)], (5, 121), (2, 2),
                   (I_BEI, I_BEI), (ALLI ^ I_BEI, ALLI ^ I_BEI), (None, None), "S4 stuff")

    f5 = rf(ext(0x01234567), 1)
    sb = sbits(f5)
    n = len(sb)
    await scenario(sb + [0], [(n + 1, 6)], [(n + 1, 6)], (6, 122), (3, 3),
                   (I_BEI, I_BEI), (ALLI ^ I_BEI, ALLI ^ I_BEI), (None, None), "S5 form")

    f6 = rf(std(0x13C), 3)
    sb = sbits(f6, 0x10)
    n = len(sb)
    await scenario(sb + [1, 1, 1] + [1] * 6 + [0] * 8, [(n + 3, 6)], [(n + 3, 6)], (23, 139), (5, 5),
                   (I_BEI, I_BEI), (I_RXI | I_OVI, I_RXI | I_OVI), (None, None), "S6 rec rules")

    f7 = rf(std(0x6E1), 4)
    sb = sbits(f7)
    n = len(sb)
    await scenario(sb + [1, 1, 1] + [1] * 6 + [0], [(n + 1, 1), (n + 10, 6)], [(n + 1, 1), (n + 10, 6)],
                   (22, 120), (5, 5), (I_RXI | I_OVI, I_RXI | I_OVI), (I_BEI, I_BEI), (f7, f7), "S7 eof7")

    f8 = rf(ext(0x1BADCAFE), 6)
    sb = sbits(f8)
    n = len(sb)
    await scenario(sb + [1, 1, 1] + [1] * 7 + [0], [(n + 1, 1), (n + 11, 6)], [(n + 1, 1), (n + 11, 6)],
                   (21, 119), (5, 5), (I_RXI | I_OVI, I_RXI | I_OVI), (I_BEI, I_BEI), (f8, f8), "S8 int1")

    # channel 1 listen-only
    await wr(dut, 1, R_MODE, 1)
    await wr(dut, 1, R_MODE, 2)
    await ClockCycles(dut.PCLK, 260)
    f9 = rf(std(0x0A5), 5)
    sb = sbits(f9)
    n = len(sb)
    await scenario(sb + tail, [(n + 1, 1)], [], (20, 119), (5, 5),
                   (I_RXI, I_RXI), (ALLI ^ I_RXI, ALLI ^ I_RXI), (f9, f9), "S9 listen")

    f10 = rf(ext(0x00ABCDEF), 2)
    sb = sbits(f10, 0x4000)
    n = len(sb)
    await scenario(sb + [1] * 3, [(n + 3, 6)], [], (21, 119), (5, 5),
                   (I_BEI, I_BEI), (ALLI ^ I_BEI, ALLI ^ I_BEI), (None, None), "S10 listen crc")


@cocotb.test()
async def test_abort_busy_and_reset_midframe(dut):
    await start(dut)
    await wr(dut, 1, R_AMASK, 0xFFFFFFFF)
    await wr(dut, 1, R_MODE, 0)
    await ClockCycles(dut.PCLK, 260)
    fr = (std(0x321), 2, 0x1234, 0)
    await load_tx(dut, 0, fr)
    await wr(dut, 0, R_MODE, 0)
    await wr(dut, 0, R_CMD, 1)
    found = False
    for _ in range(600):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            found = True
            break
    assert found
    await wr(dut, 0, R_CMD, 2)
    st = await pk(dut, ra(0, R_STATUS))
    assert st == 0x40F, hex(st)
    await wait_until(dut, ra(0, R_IRQST), lambda v: v & I_TXI, 4000, "TXI", step=4)
    await wait_until(dut, ra(0, R_STATUS), lambda v: v == 0x200, 400, "idle")
    assert await pk(dut, ra(0, R_IRQST)) == I_TXI
    await wr(dut, 0, R_CMD, 2)
    assert await pk(dut, ra(0, R_STATUS)) == 0x200
    assert await rd(dut, ra(0, R_STATUS)) == 0x200
    assert await read_rx(dut, 1) == exp_rx(fr)
    await wr(dut, 1, R_CMD, 4)
    # entering reset mode in the middle of a frame
    await wr(dut, 0, R_IRQST, 0x3FF)
    await wr(dut, 0, R_CMD, 1)
    found = False
    for _ in range(600):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            found = True
            break
    assert found
    await wr(dut, 0, R_MODE, 1)
    assert int(dut.can0_tx_o.value) == 1
    assert await pk(dut, ra(0, R_STATUS)) == 0
    assert await pk(dut, ra(0, R_MODE)) == 1
    for _ in range(1500):
        await FallingEdge(dut.PCLK)
        assert int(dut.can0_tx_o.value) == 1
    assert await pk(dut, ra(0, R_IRQST)) == 0
    assert await pk(dut, ra(0, R_ERRCNT)) == 0
    assert await pk(dut, ra(0, R_STATUS)) == 0
