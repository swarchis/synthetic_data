import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

MODE, CMD, STATUS, BTR, ERRCNT, ALC, INTF, INTE = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
ACODE, AMASK, TXID, TXDLC, TXD0, TXD1 = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34
RXID, RXDLC, RXD0, RXD1, ERRCAP = 0x38, 0x3C, 0x40, 0x44, 0x48
GINT, VERSION = 0x200, 0x204
VERSION_VAL = 0x43414E32


# ----------------------------------------------------------------------------
# basic helpers
# ----------------------------------------------------------------------------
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
    await FallingEdge(dut.PCLK)


async def init(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await do_reset(dut)


async def wr(dut, addr, data, park=None):
    """APB write; returns at the falling edge of the cycle right after the write edge."""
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
    if park is not None:
        dut.PADDR.value = park


async def apb_read(dut, addr):
    """Real APB read transfer (has the ALC side effect)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, "ns")
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    """Combinational read without a transfer (call shortly after a falling edge)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def rd(dut, addr):
    await FallingEdge(dut.PCLK)
    return await peek(dut, addr)


def snap(dut):
    return (int(dut.PRDATA.value), int(dut.can0_tx_o.value), int(dut.can1_tx_o.value), int(dut.IRQ.value))


async def trace(dut, n):
    """Per-cycle samples; index 0 is the current cycle (PADDR must already be parked)."""
    out = []
    await Timer(1, "ns")
    out.append(snap(dut))
    for _ in range(n - 1):
        await FallingEdge(dut.PCLK)
        out.append(snap(dut))
    return out


async def wait_status(dut, addr, mask, val, limit):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        st = int(dut.PRDATA.value)
        if (st & mask) == val:
            return st
    assert False, f"timeout waiting for status mask {hex(mask)} val {hex(val)}"


def fs_of(st):
    return (st >> 16) & 0xF


def SW(fsv, low):
    return (fsv << 16) | low


# ----------------------------------------------------------------------------
# CAN frame model
# ----------------------------------------------------------------------------
def crc15(bits):
    crc = 0
    for bv in bits:
        nxt = bv ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc


def stuff(bits):
    out = []
    cnt = 0
    last = -1
    for bv in bits:
        out.append(bv)
        if bv == last:
            cnt += 1
        else:
            cnt = 1
            last = bv
        if cnt == 5:
            sb = 1 - bv
            out.append(sb)
            last = sb
            cnt = 1
    return out


def build(f, crc_xor=0, srr=1, r1=0, r0=0):
    ide, rtr, ident, dlc, data = f
    bits = [0]
    bits += [(ident >> k) & 1 for k in range(28, 17, -1)]
    if ide:
        bits += [srr, 1]
        bits += [(ident >> k) & 1 for k in range(17, -1, -1)]
        bits += [rtr, r1, r0]
    else:
        bits += [rtr, 0, r0]
    bits += [(dlc >> k) & 1 for k in range(3, -1, -1)]
    nb = 0 if rtr else min(dlc, 8)
    for k in range(nb):
        byte = (data >> (8 * k)) & 0xFF
        bits += [(byte >> j) & 1 for j in range(7, -1, -1)]
    crc = crc15(bits) ^ crc_xor
    bits += [(crc >> k) & 1 for k in range(14, -1, -1)]
    return stuff(bits)


def exp_rx(f):
    ide, rtr, ident, dlc, data = f
    rid = (ide << 30) | (rtr << 29) | ((ident & 0x1FFFFFFF) if ide else (ident & 0x1FFC0000))
    nb = 0 if rtr else min(dlc, 8)
    d = data & ((1 << (8 * nb)) - 1)
    return rid, dlc, d & 0xFFFFFFFF, (d >> 32) & 0xFFFFFFFF


async def check_rx(dut, b, f, tag=""):
    rid, dlc, d0, d1 = exp_rx(f)
    v = await rd(dut, b + RXID)
    assert v == rid, f"{tag} RXID {hex(v)} != {hex(rid)}"
    v = await rd(dut, b + RXDLC)
    assert v == dlc, f"{tag} RXDLC {hex(v)} != {hex(dlc)}"
    v = await rd(dut, b + RXD0)
    assert v == d0, f"{tag} RXD0 {hex(v)} != {hex(d0)}"
    v = await rd(dut, b + RXD1)
    assert v == d1, f"{tag} RXD1 {hex(v)} != {hex(d1)}"


async def check_rx_empty(dut, b, tag=""):
    for off in (RXID, RXDLC, RXD0, RXD1):
        v = await rd(dut, b + off)
        assert v == 0, f"{tag} empty FIFO reg {hex(off)} reads {hex(v)}"


async def write_tx(dut, b, f):
    ide, rtr, ident, dlc, data = f
    await wr(dut, b + TXID, (ide << 30) | (rtr << 29) | (ident & 0x1FFFFFFF))
    await wr(dut, b + TXDLC, dlc)
    await wr(dut, b + TXD0, data & 0xFFFFFFFF)
    await wr(dut, b + TXD1, (data >> 32) & 0xFFFFFFFF)


def find_sof(tr, lo=0):
    for k in range(lo, len(tr)):
        if fs_of(tr[k][0]) == 2:
            return k
    return -1


def check_bits(tr, i, exp, bitlen, pin=None, poff=2, tag=""):
    for k, (stexp, lvl) in enumerate(exp):
        base = i + bitlen * k
        for j in range(bitlen):
            got = tr[base + j][0]
            assert (got & ~0x80) == stexp, (
                f"{tag} bit {k} cycle {j}: status {hex(got)} expected {hex(stexp)} (RXIN masked)")
        got = (tr[base + bitlen - 1][0] >> 7) & 1
        assert got == lvl, f"{tag} bit {k}: sampled level {got} expected {lvl}"
        if pin is not None:
            for j in range(bitlen):
                idx = base + poff + j
                if idx < len(tr):
                    assert tr[idx][1 + pin] == lvl, f"{tag} bit {k} cycle {j}: pin {tr[idx][1 + pin]} expected {lvl}"


async def drive(dut, pin, bits, bitlen=9):
    """Drive can_rx_i bit by bit; returns the channel pin sampled mid-bit."""
    out = []
    sp = bitlen // 2
    for bv in bits:
        await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = bv
        for _ in range(sp):
            await FallingEdge(dut.PCLK)
        out.append(int(pin.value))
        for _ in range(bitlen - 1 - sp):
            await FallingEdge(dut.PCLK)
    return out


def rx_bits(f, ack=1, crcd=1, ackd=1, eof=None, tail=None, **kw):
    st = build(f, **kw)
    e = [1] * 7 if eof is None else eof
    t = [1] * 6 if tail is None else tail
    return st + [crcd, ack, ackd] + e + t, len(st)


def ack_dec(r):
    if r == 0:
        return 0
    if r <= 127:
        return r - 1
    return 119


def err_bits(tec, rec):
    v = 0
    if tec >= 96 or rec >= 96:
        v |= 0x100
    if tec >= 128 or rec >= 128:
        v |= 0x200
    if tec >= 256:
        v |= 0x400
    return v


async def rx_case(dut, ch, bits, zeros, intf, rec, cap, tec=0, stored=None, tag=""):
    b = 0x100 * ch
    pin = dut.can1_tx_o if ch else dut.can0_tx_o
    await wr(dut, b + INTF, 0x3FF)
    got = await drive(dut, pin, bits)
    zs = [k for k, v in enumerate(got) if v == 0]
    assert zs == sorted(zeros), f"{tag}: dominant pin bits at {zs}, expected {sorted(zeros)}"
    eb = err_bits(tec, rec)
    exp_st = 0x100C0 | eb
    if stored is not None:
        exp_st |= 0x1001
    v = await rd(dut, b + STATUS)
    assert v == exp_st, f"{tag}: STATUS {hex(v)} expected {hex(exp_st)}"
    v = await rd(dut, b + INTF)
    assert v == intf, f"{tag}: INTF {hex(v)} expected {hex(intf)}"
    v = await rd(dut, b + ERRCNT)
    assert v == ((rec << 16) | tec), f"{tag}: ERRCNT {hex(v)} expected rec {rec} tec {tec}"
    v = await rd(dut, b + ERRCAP)
    assert v == cap, f"{tag}: ERRCAP {hex(v)} expected {hex(cap)}"
    if stored is not None:
        await check_rx(dut, b, stored, tag)
        await wr(dut, b + CMD, 4)
        v = await rd(dut, b + STATUS)
        assert v == (0x100C0 | eb), f"{tag}: STATUS after release {hex(v)}"
        await check_rx_empty(dut, b, tag)


# ----------------------------------------------------------------------------
# reset values and register access
# ----------------------------------------------------------------------------
CH_RESET = [(MODE, 1), (CMD, 0), (STATUS, 0x80), (BTR, 0x00011300), (ERRCNT, 0), (ALC, 0), (INTF, 0),
            (INTE, 0), (ACODE, 0), (AMASK, 0), (TXID, 0), (TXDLC, 0), (TXD0, 0), (TXD1, 0), (RXID, 0),
            (RXDLC, 0), (RXD0, 0), (RXD1, 0), (ERRCAP, 0), (0x4C, 0), (0x50, 0), (0x80, 0), (0xFC, 0)]


async def check_reset_values(dut):
    for ch in (0, 1):
        for off, val in CH_RESET:
            v = await rd(dut, 0x100 * ch + off)
            assert v == val, f"ch{ch} reg {hex(off)} reset value {hex(v)} expected {hex(val)}"
    for addr, val in ((GINT, 0), (VERSION, VERSION_VAL), (0x208, 0), (0x2FC, 0), (0x300, 0), (0x304, 0),
                      (0x400, 0), (0xF00, 0), (0xF04, 0), (0x80C, 0)):
        v = await rd(dut, addr)
        assert v == val, f"addr {hex(addr)} reads {hex(v)} expected {hex(val)}"
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def test_reset_values(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await check_reset_values(dut)       # while reset is held
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    await check_reset_values(dut)
    # address bits [31:12] and [1:0] are ignored
    v = await rd(dut, 0xABCD1000 | VERSION | 3)
    assert v == VERSION_VAL, hex(v)
    v = await rd(dut, 0x7000 | (0x100 + BTR) | 1)
    assert v == 0x00011300, hex(v)
    v = await rd(dut, 0xFFFFF000 | STATUS | 2)
    assert v == 0x80, hex(v)
    v = await apb_read(dut, VERSION)
    assert v == VERSION_VAL
    v = await apb_read(dut, 0x100 + MODE)
    assert v == 1
    await ClockCycles(dut.PCLK, 200)
    await check_reset_values(dut)       # stays in reset mode, nothing happens


@cocotb.test()
async def test_register_access(dut):
    await init(dut)
    rw = [(INTE, 0x3FF), (ACODE, 0x7FFFFFFF), (AMASK, 0x7FFFFFFF), (TXID, 0x7FFFFFFF), (TXDLC, 0xF),
          (TXD0, 0xFFFFFFFF), (TXD1, 0xFFFFFFFF), (BTR, 0x003777FF), (ERRCNT, 0x00FF01FF), (MODE, 0xF)]
    rng = random.Random(5)
    shadow = [{}, {}]
    for ch in (0, 1):
        b = 0x100 * ch
        for pat in (0xFFFFFFFF, 0x00000000, rng.getrandbits(32), rng.getrandbits(32), 0xA5A5A5A5):
            for off, mask in rw:
                data = (pat | 1) if off == MODE else pat
                await wr(dut, b + off, data)
                exp = data & mask
                got = await rd(dut, b + off)
                assert got == exp, f"ch{ch} reg {hex(off)} wrote {hex(data)} read {hex(got)} expected {hex(exp)}"
                shadow[ch][off] = exp
            if pat == 0xFFFFFFFF:
                await ClockCycles(dut.PCLK, 2)
                v = await rd(dut, b + STATUS)
                assert v == 0x780, hex(v)
                v = await rd(dut, b + INTF)
                assert v == 0xE0, hex(v)
                await wr(dut, b + INTF, 0x20)
                v = await rd(dut, b + INTF)
                assert v == 0xC0, hex(v)
                await wr(dut, b + INTF, 0xFFFFFFFF)
                v = await rd(dut, b + INTF)
                assert v == 0, hex(v)
        await wr(dut, b + ERRCNT, 0)
        shadow[ch][ERRCNT] = 0
        await ClockCycles(dut.PCLK, 2)
        await wr(dut, b + INTF, 0x3FF)
        v = await rd(dut, b + INTF)
        assert v == 0
        if ch == 0:
            for off, val in CH_RESET:
                v = await rd(dut, 0x100 + off)
                assert v == val, f"ch1 reg {hex(off)} disturbed by ch0 writes: {hex(v)}"
        else:
            for off in shadow[0]:
                v = await rd(dut, off)
                assert v == shadow[0][off], f"ch0 reg {hex(off)} disturbed by ch1 writes: {hex(v)}"

    # writes to read-only / unmapped / command registers do nothing (reset mode)
    for ch in (0, 1):
        b = 0x100 * ch
        for off in (CMD, STATUS, ALC, RXID, RXDLC, RXD0, RXD1, ERRCAP, 0x4C, 0x80, 0xFC):
            await wr(dut, b + off, 0xFFFFFFFF)
    for addr in (GINT, VERSION, 0x208, 0x300, 0xF00):
        await wr(dut, addr, 0xFFFFFFFF)
    for ch in (0, 1):
        b = 0x100 * ch
        for off, val in ((CMD, 0), (STATUS, 0x80), (ALC, 0), (RXID, 0), (RXDLC, 0), (RXD0, 0), (RXD1, 0),
                         (ERRCAP, 0), (0x4C, 0), (0x80, 0), (0xFC, 0), (INTF, 0)):
            v = await rd(dut, b + off)
            assert v == val, f"ch{ch} reg {hex(off)} = {hex(v)} after RO write"
        for off in shadow[ch]:
            v = await rd(dut, b + off)
            assert v == shadow[ch][off], f"ch{ch} reg {hex(off)} changed: {hex(v)}"
    v = await rd(dut, GINT)
    assert v == 0
    v = await rd(dut, VERSION)
    assert v == VERSION_VAL
    v = await rd(dut, 0x208)
    assert v == 0

    # aliasing on writes
    await wr(dut, 0xABC00000 | ACODE | 3, 0x1234567)
    v = await rd(dut, ACODE)
    assert v == 0x1234567, hex(v)
    await wr(dut, 0x5000 | (0x100 + AMASK) | 2, 0x7654321)
    v = await rd(dut, 0x100 + AMASK)
    assert v == 0x7654321, hex(v)
    v = await rd(dut, AMASK)
    assert v == shadow[0][AMASK]

    # no write without PSEL & PENABLE & PWRITE
    before = await rd(dut, INTE)
    newv = (before ^ 0x155) & 0x3FF
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = INTE
    dut.PWDATA.value = newv
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    v = await rd(dut, INTE)
    assert v == before, f"INTE written without a valid write transfer: {hex(v)}"

    # error counter thresholds and EWI/EPI/BOI (reset mode, channel 0)
    await wr(dut, INTF, 0x3FF)
    cases = [(95, 0x80, 0), (96, 0x180, 0x20), (127, 0x180, 0), (128, 0x380, 0x40), (255, 0x380, 0),
             (256, 0x780, 0x80), (511, 0x780, 0), (96 << 16, 0x180, 0xC0), (127 << 16, 0x180, 0),
             (128 << 16, 0x380, 0x40), (255 << 16, 0x380, 0), ((95 << 16) | 95, 0x80, 0x60),
             ((95 << 16) | 96, 0x180, 0x20), (0, 0x80, 0x20)]
    for val, st, fl in cases:
        await wr(dut, ERRCNT, val)
        v = await rd(dut, ERRCNT)
        assert v == val, f"ERRCNT {hex(v)} expected {hex(val)}"
        await ClockCycles(dut.PCLK, 2)
        v = await rd(dut, STATUS)
        assert v == st, f"ERRCNT={hex(val)}: STATUS {hex(v)} expected {hex(st)}"
        v = await rd(dut, INTF)
        assert v == fl, f"ERRCNT={hex(val)}: INTF {hex(v)} expected {hex(fl)}"
        await wr(dut, INTF, 0x3FF)
        v = await rd(dut, INTF)
        assert v == 0
    v = await rd(dut, 0x100 + INTF)
    assert v == 0

    # mode-dependent write protection (channel 1, bus idle)
    b = 0x100
    await wr(dut, b + MODE, 0)
    v = await rd(dut, b + MODE)
    assert v == 0, hex(v)
    await wr(dut, b + BTR, shadow[1][BTR] ^ 0x003777FF)
    v = await rd(dut, b + BTR)
    assert v == shadow[1][BTR], f"BTR written outside reset mode: {hex(v)}"
    await wr(dut, b + ERRCNT, 0x00550055)
    v = await rd(dut, b + ERRCNT)
    assert v == 0, f"ERRCNT written outside reset mode: {hex(v)}"
    await wr(dut, b + MODE, 0xE)
    v = await rd(dut, b + MODE)
    assert v == 0, f"MODE bits changed outside reset mode: {hex(v)}"
    await wr(dut, b + MODE, 0xF)
    v = await rd(dut, b + MODE)
    assert v == 1, hex(v)
    await wr(dut, b + MODE, 0xB)
    v = await rd(dut, b + MODE)
    assert v == 0xB, hex(v)
    await wr(dut, b + BTR, 0x00011300)
    v = await rd(dut, b + BTR)
    assert v == 0x00011300
    await wr(dut, b + MODE, 0x6)
    v = await rd(dut, b + MODE)
    assert v == 0x6, hex(v)
    await wr(dut, b + MODE, 0x9)
    v = await rd(dut, b + MODE)
    assert v == 0x7, hex(v)
    # INTE / filter / tx buffer writable outside reset mode too
    await wr(dut, b + MODE, 0x0)
    v = await rd(dut, b + MODE)
    assert v == 0
    for off, mask in ((INTE, 0x3FF), (ACODE, 0x7FFFFFFF), (AMASK, 0x7FFFFFFF), (TXID, 0x7FFFFFFF),
                      (TXDLC, 0xF), (TXD0, 0xFFFFFFFF), (TXD1, 0xFFFFFFFF)):
        data = rng.getrandbits(32)
        if off == INTE:
            data = 0
        await wr(dut, b + off, data)
        v = await rd(dut, b + off)
        assert v == (data & mask), f"reg {hex(off)} outside reset mode: {hex(v)}"
    assert int(dut.PREADY.value) == 1
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def test_irq_gint(dut):
    await init(dut)
    await wr(dut, INTE, 0x20)
    await wr(dut, ERRCNT, 96, park=INTF)
    v = await peek(dut, INTF)
    assert v == 0, f"EWI set too early: {hex(v)}"
    assert int(dut.IRQ.value) == 0
    v = await peek(dut, GINT)
    assert v == 0
    v = await peek(dut, STATUS)
    assert v == 0x180, hex(v)
    await FallingEdge(dut.PCLK)
    v = await peek(dut, INTF)
    assert v == 0x20, f"EWI not set at E+1: {hex(v)}"
    v = await peek(dut, GINT)
    assert v == 1, hex(v)
    assert int(dut.IRQ.value) == 0, "IRQ too early"
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1, "IRQ not raised one edge after flag"
    # channel 1 flag without enable
    await wr(dut, 0x100 + ERRCNT, 96)
    await ClockCycles(dut.PCLK, 2)
    v = await rd(dut, 0x100 + INTF)
    assert v == 0x20
    v = await rd(dut, GINT)
    assert v == 1, hex(v)
    await wr(dut, 0x100 + INTE, 0x20, park=GINT)
    v = await peek(dut, GINT)
    assert v == 3, hex(v)
    assert int(dut.IRQ.value) == 1
    await wr(dut, INTF, 0x20, park=GINT)
    v = await peek(dut, GINT)
    assert v == 2, hex(v)
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    v = await rd(dut, INTF)
    assert v == 0
    await wr(dut, 0x100 + INTE, 0x3DF, park=GINT)
    v = await peek(dut, GINT)
    assert v == 0, hex(v)
    assert int(dut.IRQ.value) == 1, "IRQ must fall one edge later"
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    # write-1-to-clear only clears selected bits
    await wr(dut, 0x100 + INTF, 0x3DF)
    v = await rd(dut, 0x100 + INTF)
    assert v == 0x20, hex(v)
    await wr(dut, 0x100 + INTF, 0x20)
    v = await rd(dut, 0x100 + INTF)
    assert v == 0
    # channel 0 again: enabled flag raised by leaving the warning level
    await wr(dut, ERRCNT, 0)
    await ClockCycles(dut.PCLK, 3)
    v = await rd(dut, INTF)
    assert v == 0x20
    v = await rd(dut, GINT)
    assert v == 1
    assert int(dut.IRQ.value) == 1
    await wr(dut, INTE, 0x3DF)
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    v = await rd(dut, GINT)
    assert v == 0


# ----------------------------------------------------------------------------
# integration timing
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_integration_timing(dut):
    await init(dut)
    b = 0x100
    for rep in range(2):
        await wr(dut, b + MODE, 0, park=b + STATUS)
        tr = await trace(dut, 125)
        for c in range(len(tr)):
            exp = 0x80 if c < 97 else 0x100C0
            assert tr[c][0] == exp, f"rep {rep} cycle {c}: STATUS {hex(tr[c][0])} expected {hex(exp)}"
            assert tr[c][1] == 1 and tr[c][2] == 1 and tr[c][3] == 0
        await wr(dut, b + MODE, 1, park=b + STATUS)
        tr = await trace(dut, 20)
        for c in range(len(tr)):
            assert tr[c][0] == 0x80, f"reset mode status {hex(tr[c][0])}"
    v = await rd(dut, b + INTF)
    assert v == 0
    v = await rd(dut, b + ERRCNT)
    assert v == 0


@cocotb.test()
async def test_integration_dominant_restart(dut):
    await init(dut)
    await wr(dut, MODE, 0, park=STATUS)
    tr = []
    await Timer(1, "ns")
    tr.append(int(dut.PRDATA.value))
    for idx in range(1, 165):
        await FallingEdge(dut.PCLK)
        tr.append(int(dut.PRDATA.value))
        if idx == 30:
            dut.can_rx_i.value = 0
        if idx == 39:
            dut.can_rx_i.value = 1
    for c in range(len(tr)):
        if c < 138:
            exp = 0x00 if 32 <= c <= 40 else 0x80
        else:
            exp = 0x100C0
        assert tr[c] == exp, f"cycle {c}: STATUS {hex(tr[c])} expected {hex(exp)}"
    assert int(dut.can0_tx_o.value) == 1
    v = await rd(dut, ERRCNT)
    assert v == 0
    v = await rd(dut, INTF)
    assert v == 0


# ----------------------------------------------------------------------------
# loopback transmission, cycle-exact
# ----------------------------------------------------------------------------
LB_FRAMES = [
    (0, 0, 0x123 << 18, 2, 0x1122334455667788),
    (1, 0, 0x1ABCDEF5, 8, 0x0123456789ABCDEF),
    (0, 1, (0x7FF << 18) | 0x155, 5, 0xFFFFFFFFFFFFFFFF),
    (1, 1, 0x00000000, 0, 0),
    (0, 0, 0, 12, 0x00000000000000FF),
    (1, 0, 0x1FFFFFFF, 15, 0xFFFFFFFFFFFFFFFF),
    (0, 0, 0x555 << 18, 0, 0xDEADBEEF),
    (1, 0, 0x0F0F0F0F, 3, 0xA1B2C3D4E5F60718),
]


async def loopback_run(dut, ch, frames, btr=None, tec0=0, irq_en=False):
    b = 0x100 * ch
    await init(dut)
    brp, prop, ps1, ps2 = 0, 3, 1, 1
    if btr is not None:
        await wr(dut, b + BTR, btr)
        v = await rd(dut, b + BTR)
        assert v == btr
        brp = btr & 0xFF
        prop = (btr >> 8) & 7
        ps1 = (btr >> 12) & 7
        ps2 = (btr >> 16) & 7
    q = brp + 1
    tseg1 = prop + ps1 + 2
    bitlen = (1 + tseg1 + ps2 + 1) * q
    poff = (ps2 + 1) * q
    first = (1 + tseg1) * q
    if tec0:
        await wr(dut, b + ERRCNT, tec0)
    if irq_en:
        await wr(dut, b + INTE, 0x2)
    await wr(dut, b + MODE, 0x4, park=b + STATUS)
    n_int = first + 10 * bitlen
    tr = await trace(dut, n_int + 2 * bitlen)
    for c in range(len(tr)):
        exp = 0x80 if c < n_int else 0x100C0
        assert tr[c][0] == exp, f"integration cycle {c}: STATUS {hex(tr[c][0])} expected {hex(exp)}"
        assert tr[c][1] == 1 and tr[c][2] == 1
    v = await rd(dut, b + MODE)
    assert v == 4, hex(v)
    tec = tec0
    for fi, f in enumerate(frames):
        tag = f"ch{ch} frame{fi}"
        await write_tx(dut, b, f)
        stuffed = build(f)
        exp = [(SW(2, 0x34), 0)]
        exp += [(SW(3, 0x34), x) for x in stuffed[1:]]
        exp += [(SW(4, 0x34), 1), (SW(5, 0x34), 0), (SW(6, 0x34), 1)]
        exp += [(SW(7, 0x34), 1)] * 7
        exp += [(SW(8, 0x1021), 1)] * 3
        exp += [(0x11041, 1)]
        await wr(dut, b + CMD, 1, park=b + STATUS)
        tr = await trace(dut, bitlen * (len(exp) + 1) + 1)
        i = find_sof(tr)
        assert 1 <= i <= bitlen, f"{tag}: SOF state at index {i}"
        for c in range(i):
            assert tr[c][0] == 0x100C4, f"{tag}: pre-SOF status {hex(tr[c][0])}"
        check_bits(tr, i, exp, bitlen, tag=tag)
        s = i + bitlen * (len(stuffed) + 10)
        for c in range(len(tr)):
            assert tr[c][1] == 1 and tr[c][2] == 1, f"{tag}: pin driven in loopback at {c}"
            irq = 1 if (irq_en and c > s) else 0
            assert tr[c][3] == irq, f"{tag}: IRQ {tr[c][3]} at cycle {c} (success visible at {s})"
        v = await rd(dut, b + INTF)
        assert v == 3, f"{tag}: INTF {hex(v)}"
        tec = max(tec - 1, 0)
        v = await rd(dut, b + ERRCNT)
        assert v == tec, f"{tag}: ERRCNT {hex(v)} expected {tec}"
        v = await rd(dut, b + ALC)
        assert v == 0
        v = await rd(dut, b + ERRCAP)
        assert v == 0
        await check_rx(dut, b, f, tag)
        v = await rd(dut, GINT)
        assert v == ((1 << ch) if irq_en else 0), f"{tag}: GINT {hex(v)}"
        await wr(dut, b + CMD, 4)
        v = await rd(dut, b + STATUS)
        assert v == 0x100C0, f"{tag}: STATUS after release {hex(v)}"
        await check_rx_empty(dut, b, tag)
        await wr(dut, b + INTF, 0x3)
        v = await rd(dut, b + INTF)
        assert v == 0
        await FallingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        assert int(dut.IRQ.value) == 0
        # other channel untouched
        v = await rd(dut, 0x100 * (1 - ch) + STATUS)
        assert v == 0x80
        v = await rd(dut, 0x100 * (1 - ch) + INTF)
        assert v == 0


@cocotb.test()
async def test_loopback_ch0(dut):
    await loopback_run(dut, 0, LB_FRAMES)


@cocotb.test()
async def test_loopback_ch1(dut):
    await loopback_run(dut, 1, LB_FRAMES[:5], tec0=3, irq_en=True)


@cocotb.test()
async def test_loopback_btr_brp1(dut):
    await loopback_run(dut, 0, [LB_FRAMES[0], LB_FRAMES[3], LB_FRAMES[6]], btr=0x00031201)


@cocotb.test()
async def test_loopback_btr_brp3(dut):
    await loopback_run(dut, 1, [LB_FRAMES[2], LB_FRAMES[6], LB_FRAMES[7]], btr=0x00000003)


@cocotb.test()
async def test_loopback_btr_min(dut):
    await loopback_run(dut, 0, LB_FRAMES, btr=0x00000000)


# ----------------------------------------------------------------------------
# transmitter alone on the bus: ACK error, error frame, error passive, suspend
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_tx_noack_error_passive(dut):
    await init(dut)
    hist = []

    async def busmon():  # AUDIT: bus level in every cycle (sampled mid-cycle)
        while True:
            await FallingEdge(dut.PCLK)
            hist.append(int(dut.can0_tx_o.value) & int(dut.can1_tx_o.value) & int(dut.can_rx_i.value))
    cocotb.start_soon(busmon())
    f = (0, 0, 0x2A5 << 18, 1, 0x3C)
    await write_tx(dut, 0, f)
    await wr(dut, MODE, 0, park=STATUS)
    tr = await trace(dut, 110)
    assert tr[96][0] == 0x80 and tr[97][0] == 0x100C0
    stuffed = build(f)

    def seq(err):
        ex = [(SW(2, 0x34) | err, 0)]
        ex += [(SW(3, 0x34) | err, x) for x in stuffed[1:]]
        ex += [(SW(4, 0x34) | err, 1), (SW(5, 0x34) | err, 1)]
        return ex

    exp = seq(0) + [(SW(10, 0x24), 0)] * 6 + [(SW(12, 0x24), 1)] + [(SW(13, 0x24), 1)] * 7
    exp += [(SW(8, 0x24), 1)] * 3 + [(SW(2, 0x34), 0)]
    await wr(dut, CMD, 1, park=STATUS)
    tr = await trace(dut, 9 * (len(exp) + 1) + 3)
    i = find_sof(tr)
    assert 1 <= i <= 9, f"SOF index {i}"
    for c in range(i):
        assert tr[c][0] == 0x100C4
    for c in range(i + 2):
        assert tr[c][1] == 1
    check_bits(tr, i, exp, 9, pin=0, poff=2, tag="noack-active")
    for c in range(len(tr)):
        assert tr[c][2] == 1 and tr[c][3] == 0
    v = await rd(dut, ERRCNT)
    assert v == 8, f"TEC after ACK error: {hex(v)}"
    v = await rd(dut, ERRCAP)
    assert v == 0xC, hex(v)
    v = await rd(dut, INTF)
    assert v == 0x4, hex(v)
    v = await rd(dut, 0x100 + STATUS)
    print('DBG bus last 6 cycles (oldest first)', hist[-6:], 'ch1 STATUS', hex(v))
    # FIX: RXIN shows L(E) = bus just before E-2 in every mode (spec l.109, 199-200); ch0 is retransmitting
    assert v == (0x80 if hist[-3] else 0)
    # run to error passive
    ok = False
    last = 8
    for _ in range(500):
        await ClockCycles(dut.PCLK, 50)
        v = await rd(dut, ERRCNT)
        assert v >= last and v % 8 == 0 and v <= 128, f"unexpected ERRCNT {hex(v)}"
        last = v
        if v == 128:
            ok = True
            break
    assert ok, "TEC never reached 128"
    await ClockCycles(dut.PCLK, 2500)
    v = await rd(dut, ERRCNT)
    assert v == 128, f"TEC must stay at 128 with ACK errors in error passive: {hex(v)}"
    v = await rd(dut, STATUS)
    assert (v & 0x704) == 0x304, hex(v)
    v = await rd(dut, INTF)
    assert v == 0x64, hex(v)
    v = await rd(dut, ERRCAP)
    assert v == 0xC
    expp = seq(0x300) + [(SW(10, 0x324), 1)] * 6 + [(SW(12, 0x324), 1)] + [(SW(13, 0x324), 1)] * 7
    expp += [(SW(8, 0x324), 1)] * 3 + [(SW(9, 0x304), 1)] * 8 + [(SW(2, 0x334), 0)]
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = STATUS
    tr = await trace(dut, 9 * (2 * len(expp) + 2))
    i = -1
    for c in range(1, len(tr)):
        if fs_of(tr[c][0]) == 2 and fs_of(tr[c - 1][0]) != 2:
            i = c
            break
    assert i > 0 and i + 9 * len(expp) <= len(tr), f"no SOF found in passive phase ({i})"
    check_bits(tr, i, expp, 9, pin=0, poff=2, tag="noack-passive")
    v = await rd(dut, ERRCNT)
    assert v == 128
    v = await rd(dut, INTF)
    assert v == 0x64


# ----------------------------------------------------------------------------
# abort / buffer lock / listen-only requests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_abort(dut):
    await init(dut)
    f1 = (0, 0, 0x3C3 << 18, 4, 0x89ABCDEF)
    await write_tx(dut, 0, f1)
    await wr(dut, MODE, 0x2)
    await ClockCycles(dut.PCLK, 110)
    v = await rd(dut, MODE)
    assert v == 2
    v = await rd(dut, STATUS)
    assert v == 0x100C0
    await wr(dut, CMD, 1)
    v = await rd(dut, STATUS)
    assert v == 0x100C4, hex(v)
    # buffer locked
    for off, newv, old in ((TXID, 0x7FFFFFFF, 0x3C3 << 18), (TXDLC, 0xF, 4), (TXD0, 0x11111111, 0x89ABCDEF),
                           (TXD1, 0x22222222, 0)):
        await wr(dut, off, newv)
        v = await rd(dut, off)
        assert v == old, f"tx buffer reg {hex(off)} written while TXPEND: {hex(v)}"
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = STATUS
    tr = await trace(dut, 250)
    for c in range(len(tr)):
        assert tr[c][0] == 0x100C4, f"LOM status {hex(tr[c][0])}"
        assert tr[c][1] == 1, "listen-only channel drove the bus"
    await wr(dut, CMD, 2, park=INTF)
    v = await peek(dut, INTF)
    assert v == 0x100, f"ABTI not set at the abort edge: {hex(v)}"
    v = await rd(dut, STATUS)
    assert v == 0x100C0, hex(v)
    await wr(dut, TXDLC, 7)
    v = await rd(dut, TXDLC)
    assert v == 7
    await wr(dut, INTF, 0x100)
    await wr(dut, CMD, 3)          # TXPEND=0: request set, abort ignored
    v = await rd(dut, STATUS)
    assert v == 0x100C4, hex(v)
    v = await rd(dut, INTF)
    assert v == 0, hex(v)
    await wr(dut, CMD, 3)          # TXPEND=1: request ignored, abort acts
    v = await rd(dut, STATUS)
    assert v == 0x100C0, hex(v)
    v = await rd(dut, INTF)
    assert v == 0x100, hex(v)
    await wr(dut, INTF, 0x100)
    await wr(dut, CMD, 2)          # nothing pending
    v = await rd(dut, INTF)
    assert v == 0
    v = await rd(dut, STATUS)
    assert v == 0x100C0
    await wr(dut, CMD, 1)
    v = await rd(dut, STATUS)
    assert v == 0x100C4
    await wr(dut, MODE, 0x1, park=STATUS)   # reset mode clears the request, no flag
    v = await peek(dut, STATUS)
    assert v == 0x80, hex(v)
    v = await rd(dut, INTF)
    assert v == 0
    v = await rd(dut, MODE)
    assert v == 0x3, hex(v)
    await wr(dut, CMD, 1)          # TXREQ ignored in reset mode
    v = await rd(dut, STATUS)
    assert v == 0x80
    v = await rd(dut, ERRCNT)
    assert v == 0

    # (b) abort during a loopback attempt that succeeds
    b = 0x100
    f2 = (1, 0, 0x15555AAA, 8, 0x1020304050607080)
    await write_tx(dut, b, f2)
    await wr(dut, b + MODE, 0x4)
    await ClockCycles(dut.PCLK, 110)
    await wr(dut, b + CMD, 1)
    await wait_status(dut, b + STATUS, 0xF0000, 0x30000, 40)
    await wr(dut, b + CMD, 2)
    v = await rd(dut, b + STATUS)
    assert (v & 0x3C) == 0x3C, f"ABTPEND expected during attempt: {hex(v)}"
    v = await rd(dut, b + INTF)
    assert v == 0
    await wr(dut, b + TXD0, 0)
    v = await rd(dut, b + TXD0)
    assert v == 0x50607080
    await wait_status(dut, b + STATUS, 0xF0004, 0x10000, 9 * 200)
    v = await rd(dut, b + STATUS)
    assert v == 0x110C1, hex(v)
    v = await rd(dut, b + INTF)
    assert v == 0x3, f"successful aborted attempt: INTF {hex(v)}"
    await check_rx(dut, b, f2, "abort-lb")
    await ClockCycles(dut.PCLK, 300)
    v = await rd(dut, b + STATUS)
    assert v == 0x110C1
    v = await rd(dut, b + INTF)
    assert v == 0x3

    # (c) abort during an attempt that fails (no ACK)
    await wr(dut, MODE, 0x0)
    v = await rd(dut, MODE)
    assert v == 0
    await write_tx(dut, 0, f1)
    await ClockCycles(dut.PCLK, 110)
    await wr(dut, CMD, 1)
    await wait_status(dut, STATUS, 0xF0000, 0x30000, 40)
    await wr(dut, CMD, 2)
    v = await rd(dut, STATUS)
    assert (v & 0x3C) == 0x3C, hex(v)
    await wr(dut, TXDLC, 1)
    v = await rd(dut, TXDLC)
    assert v == 4
    await wait_status(dut, STATUS, 0xF0004, 0x10000, 9 * 150)
    v = await rd(dut, INTF)
    assert v == 0x104, f"failed aborted attempt: INTF {hex(v)}"
    v = await rd(dut, ERRCNT)
    assert v == 8
    v = await rd(dut, ERRCAP)
    assert v == 0xC
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = STATUS
    tr = await trace(dut, 300)
    for c in range(len(tr)):
        assert tr[c][0] == 0x100C0, f"frame sent again after abort: {hex(tr[c][0])}"
        assert tr[c][1] == 1
    await wr(dut, TXDLC, 1)
    v = await rd(dut, TXDLC)
    assert v == 1
    v = await rd(dut, b + INTF)
    assert v == 0x3


# ----------------------------------------------------------------------------
# reception from an external node
# ----------------------------------------------------------------------------
RX_FRAMES = [
    (0, 0, 0x101 << 18, 1, 0xA1),
    (1, 0, 0x02345678, 2, 0xB2B1),
    (0, 1, 0x7F0 << 18, 9, 0),
    (1, 1, 0x1F00FF00, 0, 0),
    (0, 0, 0x055 << 18, 8, 0x8877665544332211),
    (0, 0, 0x666 << 18, 3, 0xC3C2C1),
]


async def rx_fifo_run(dut, ch):
    await init(dut)
    b = 0x100 * ch
    pin = dut.can1_tx_o if ch else dut.can0_tx_o
    other = dut.can0_tx_o if ch else dut.can1_tx_o
    await wr(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    v = await rd(dut, b + STATUS)
    assert v == 0x100C0
    for k in range(5):
        f = RX_FRAMES[k]
        kw = {}
        if k == 1:
            kw = {"srr": 0, "r1": 1, "r0": 1}
        if k == 2:
            kw = {"r0": 1}
        bits, n = rx_bits(f, **kw)
        got = await drive(dut, pin, bits)
        zs = [x for x, val in enumerate(got) if val == 0]
        assert zs == [n + 1], f"frame {k}: pin dominant at {zs}, expected ACK at {n + 1}"
        assert int(other.value) == 1
        lvl = min(k + 1, 4)
        exp_st = 0x100C0 | (lvl << 12) | 1 | (2 if lvl == 4 else 0)
        v = await rd(dut, b + STATUS)
        assert v == exp_st, f"frame {k}: STATUS {hex(v)} expected {hex(exp_st)}"
        v = await rd(dut, b + INTF)
        assert v == (0x9 if k == 4 else 0x1), f"frame {k}: INTF {hex(v)}"
        await check_rx(dut, b, RX_FRAMES[0], f"fifo head after frame {k}")
    v = await rd(dut, b + ERRCNT)
    assert v == 0
    v = await rd(dut, b + ERRCAP)
    assert v == 0
    # reset mode keeps the FIFO
    await wr(dut, b + MODE, 1)
    v = await rd(dut, b + STATUS)
    assert v == 0x4083, hex(v)  # FIX: reset mode -> FSTATE=INTEG, so STATUS.IDLE=0 (spec l.108, 265, 457)
    await check_rx(dut, b, RX_FRAMES[0], "fifo in reset mode")
    await wr(dut, b + CMD, 4)      # RXREL works in reset mode
    v = await rd(dut, b + STATUS)
    assert v == 0x3081, hex(v)  # FIX: still reset mode, IDLE=0
    await check_rx(dut, b, RX_FRAMES[1], "after release 1")
    await wr(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    for k in (2, 3):
        await wr(dut, b + CMD, 4)
        lvl = 4 - k
        v = await rd(dut, b + STATUS)
        assert v == (0x100C0 | (lvl << 12) | 1), hex(v)
        await check_rx(dut, b, RX_FRAMES[k], f"after release {k}")
    await wr(dut, b + CMD, 4)
    v = await rd(dut, b + STATUS)
    assert v == 0x100C0, hex(v)
    await check_rx_empty(dut, b)
    await wr(dut, b + CMD, 4)      # release on empty FIFO ignored
    v = await rd(dut, b + STATUS)
    assert v == 0x100C0
    await wr(dut, b + INTF, 0x3FF)
    f = RX_FRAMES[5]
    bits, n = rx_bits(f)
    got = await drive(dut, pin, bits)
    zs = [x for x, val in enumerate(got) if val == 0]
    assert zs == [n + 1]
    v = await rd(dut, b + STATUS)
    assert v == 0x110C1
    await check_rx(dut, b, f, "after empty")
    v = await rd(dut, b + INTF)
    assert v == 1
    v = await rd(dut, 0x100 * (1 - ch) + STATUS)
    assert v == 0x80
    v = await rd(dut, 0x100 * (1 - ch) + RXID)
    assert v == 0


@cocotb.test()
async def test_rx_fifo_ch0(dut):
    await rx_fifo_run(dut, 0)


@cocotb.test()
async def test_rx_fifo_ch1(dut):
    await rx_fifo_run(dut, 1)


@cocotb.test()
async def test_rx_filter(dut):
    await init(dut)
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    base = 0x1ABCDE55
    full = 0x7FFFFFFF
    cases = [
        ((1 << 30) | base, full, (1, 0, base, 1, 0x42), {}, True),
        ((1 << 30) | base, full, (1, 0, base ^ 1, 1, 0x42), {}, False),
        ((1 << 30) | base, full, (1, 0, base ^ (1 << 28), 1, 0x42), {}, False),
        ((1 << 30) | base, full, (1, 1, base, 1, 0), {}, False),
        ((1 << 30) | base, full, (0, 0, base & 0x1FFC0000, 1, 0x42), {}, False),
        (base, 0x1FFC0000, (0, 0, base & 0x1FFC0000, 1, 0x17), {}, True),
        (base, 0x1FFC0000, (1, 1, base ^ 0x155, 2, 0), {}, True),
        (base, 0x1FFC0000, (0, 0, (base ^ (1 << 18)) & 0x1FFC0000, 1, 0x17), {}, False),
        (1 << 29, 1 << 29, (0, 1, 0x321 << 18, 0, 0), {}, True),
        (1 << 29, 1 << 29, (1, 0, 0x0C80F123, 0, 0), {"srr": 1}, False),
        (1 << 29, 1 << 29, (1, 1, 0x0C80F123, 0, 0), {"srr": 0}, True),
        ((0x123 << 18) | 1, full, (0, 0, 0x123 << 18, 1, 0x99), {}, False),
        (0x123 << 18, full, (0, 0, 0x123 << 18, 1, 0x99), {}, True),
        (1 << 30, 1 << 30, (0, 0, 0x123 << 18, 0, 0), {}, False),
    ]
    for k, (ac, am, f, kw, acc) in enumerate(cases):
        await wr(dut, ACODE, ac)
        await wr(dut, AMASK, am)
        bits, n = rx_bits(f, **kw)
        await rx_case(dut, 0, bits, [n + 1], 1 if acc else 0, 0, 0, stored=(f if acc else None),
                      tag=f"filter case {k}")


@cocotb.test()
async def test_rx_errors(dut):
    await init(dut)
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    v = await rd(dut, STATUS)
    assert v == 0x100C0
    f = (0, 0, 0x345 << 18, 2, 0xBEEF)
    f2 = (1, 0, 0x0AC0FFEE, 1, 0x5D)
    n = len(build(f))
    rec = 0
    # recessive stuff error
    rec += 1
    await rx_case(dut, 0, [0] + [1] * 6 + [1] * 22, list(range(7, 13)), 0x4, rec, 0x2, tag="stuff-rec")
    # dominant stuff error, bus held dominant through the 8th bit after the flag
    rec += 17
    await rx_case(dut, 0, [0] * 20 + [1] * 22, list(range(6, 12)), 0x4, rec, 0x2, tag="stuff-dom-8")
    # same, released one bit earlier
    rec += 9
    await rx_case(dut, 0, [0] * 19 + [1] * 22, list(range(6, 12)), 0x4, rec, 0x2, tag="stuff-dom-7")
    # CRC error
    bits, nb = rx_bits(f, crc_xor=1, tail=[1] * 24)
    rec += 1
    await rx_case(dut, 0, bits, list(range(nb + 3, nb + 9)), 0x4, rec, 0x5, tag="crc")
    bits, nb = rx_bits(f, crc_xor=0x4000, tail=[1] * 24)
    rec += 1
    await rx_case(dut, 0, bits, list(range(nb + 3, nb + 9)), 0x4, rec, 0x5, tag="crc-msb")
    # form error: CRC delimiter dominant
    bits, nb = rx_bits(f, crcd=0, tail=[1] * 24)
    rec += 1
    await rx_case(dut, 0, bits, list(range(n + 1, n + 7)), 0x4, rec, 0x3, tag="crcd")
    # form error: ACK delimiter dominant
    bits, nb = rx_bits(f, ackd=0, tail=[1] * 24)
    rec = ack_dec(rec) + 1
    await rx_case(dut, 0, bits, [n + 1] + list(range(n + 3, n + 9)), 0x4, rec, 0x3, tag="ackd")
    # form error: EOF bit 3 dominant
    bits, nb = rx_bits(f, eof=[1, 1, 0, 1, 1, 1, 1], tail=[1] * 24)
    rec = ack_dec(rec) + 1
    await rx_case(dut, 0, bits, [n + 1] + list(range(n + 6, n + 12)), 0x4, rec, 0x3, tag="eof3")
    # form error: EOF bit 6 dominant (frame not valid)
    bits, nb = rx_bits(f, eof=[1, 1, 1, 1, 1, 0, 1], tail=[1] * 24)
    rec = ack_dec(rec) + 1
    await rx_case(dut, 0, bits, [n + 1] + list(range(n + 9, n + 15)), 0x4, rec, 0x3, tag="eof6")
    # EOF bit 7 dominant: overload, frame stored
    bits, nb = rx_bits(f, eof=[1] * 6 + [0], tail=[1] * 24)
    rec = ack_dec(rec)
    await rx_case(dut, 0, bits, [n + 1] + list(range(n + 10, n + 16)), 0x201, rec, 0x3, stored=f, tag="eof7")
    # intermission bit 1 dominant: overload
    bits, nb = rx_bits(f, tail=[0] + [1] * 24)
    rec = ack_dec(rec)
    await rx_case(dut, 0, bits, [n + 1] + list(range(n + 11, n + 17)), 0x201, rec, 0x3, stored=f, tag="int1")
    # intermission bit 2 dominant: overload
    bits, nb = rx_bits(f, tail=[1, 0] + [1] * 24)
    rec = ack_dec(rec)
    await rx_case(dut, 0, bits, [n + 1] + list(range(n + 12, n + 18)), 0x201, rec, 0x3, stored=f, tag="int2")
    # intermission bit 3 dominant: start of the next frame
    bits1, n1 = rx_bits(f, tail=[1, 1])
    bits2, n2 = rx_bits(f2)
    rec = ack_dec(ack_dec(rec))
    await wr(dut, INTF, 0x3FF)
    got = await drive(dut, dut.can0_tx_o, bits1 + bits2)
    zs = [x for x, val in enumerate(got) if val == 0]
    assert zs == [n1 + 1, len(bits1) + n2 + 1], f"back-to-back frames: {zs}"
    v = await rd(dut, STATUS)
    assert v == 0x120C1, hex(v)
    v = await rd(dut, INTF)
    assert v == 0x1
    await check_rx(dut, 0, f, "b2b first")
    await wr(dut, CMD, 4)
    await check_rx(dut, 0, f2, "b2b second")
    await wr(dut, CMD, 4)
    v = await rd(dut, ERRCNT)
    assert v == (rec << 16), hex(v)
    # delimiter bit 8 dominant: overload
    rec += 1
    bits = [0] + [1] * 6 + [1] * 13 + [0] + [1] * 24
    await rx_case(dut, 0, bits, list(range(7, 13)) + list(range(21, 27)), 0x204, rec, 0x2, tag="delim8")
    # delimiter bit 5 dominant: form error
    rec += 2
    bits = [0] + [1] * 6 + [1] * 10 + [0] + [1] * 24
    await rx_case(dut, 0, bits, list(range(7, 13)) + list(range(18, 24)), 0x4, rec, 0x3, tag="delim5")
    # good frame still works
    bits, nb = rx_bits(f2)
    rec = ack_dec(rec)
    await rx_case(dut, 0, bits, [nb + 1], 0x1, rec, 0x3, stored=f2, tag="good")
    assert int(dut.can1_tx_o.value) == 1
    v = await rd(dut, ALC)
    assert v == 0


@cocotb.test()
async def test_rx_error_passive(dut):
    await init(dut)
    f = (0, 0, 0x1C7 << 18, 1, 0x6B)
    await wr(dut, ERRCNT, 130 << 16)
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    await rx_case(dut, 0, [0] * 20 + [1] * 22, [], 0x4, 147, 0x2, tag="passive-dom")
    await rx_case(dut, 0, [0] + [1] * 6 + [1] * 22, [], 0x4, 148, 0x2, tag="passive-rec")
    bits, n = rx_bits(f)
    await rx_case(dut, 0, bits, [n + 1], 0x41, 119, 0x2, stored=f, tag="passive-good")
    await wr(dut, MODE, 1)
    await wr(dut, ERRCNT, 250 << 16)
    v = await rd(dut, ERRCNT)
    assert v == (250 << 16)
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    await rx_case(dut, 0, [0] * 20 + [1] * 22, [], 0x4, 255, 0x2, tag="sat-dom")
    await rx_case(dut, 0, [0] + [1] * 6 + [1] * 22, [], 0x4, 255, 0x2, tag="sat-rec")
    await rx_case(dut, 0, bits, [n + 1], 0x41, 119, 0x2, stored=f, tag="sat-good")
    # 127 -> 126 and 1 -> 0 -> 0
    await wr(dut, MODE, 1)
    await wr(dut, ERRCNT, 127 << 16)
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    await rx_case(dut, 0, bits, [n + 1], 0x1, 126, 0x2, stored=f, tag="dec-127")
    await wr(dut, MODE, 1)
    await wr(dut, ERRCNT, (1 << 16) | 5)
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    await rx_case(dut, 0, bits, [n + 1], 0x1, 0, 0x2, tec=5, stored=f, tag="dec-1")
    await rx_case(dut, 0, bits, [n + 1], 0x1, 0, 0x2, tec=5, stored=f, tag="dec-0")


@cocotb.test()
async def test_listen_only_rx(dut):
    await init(dut)
    b = 0x100
    f = (1, 0, 0x1234ABCD, 2, 0x55AA)
    await wr(dut, b + ERRCNT, (5 << 16) | 3)
    await wr(dut, b + MODE, 0x2)
    await ClockCycles(dut.PCLK, 110)
    v = await rd(dut, b + MODE)
    assert v == 2
    bits, n = rx_bits(f, ack=0)
    await rx_case(dut, 1, bits, [], 0x1, 5, 0x0, tec=3, stored=f, tag="lom-good-acked")
    bits, n = rx_bits(f, ack=1)
    await rx_case(dut, 1, bits, [], 0x1, 5, 0x0, tec=3, stored=f, tag="lom-good-noack")
    await rx_case(dut, 1, [0] + [1] * 6 + [1] * 22, [], 0x4, 5, 0x2, tec=3, tag="lom-stuff")
    bits, n = rx_bits(f, crc_xor=2, ack=0, tail=[1] * 24)
    await rx_case(dut, 1, bits, [], 0x4, 5, 0x5, tec=3, tag="lom-crc")
    bits, n = rx_bits(f, ack=0, tail=[0] + [1] * 24)
    await rx_case(dut, 1, bits, [], 0x201, 5, 0x5, tec=3, stored=f, tag="lom-overload")
    bits, n = rx_bits(f, ack=0)
    await rx_case(dut, 1, bits, [], 0x1, 5, 0x5, tec=3, stored=f, tag="lom-good-again")
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def test_requested_overload(dut):
    await init(dut)
    pin = dut.can0_tx_o
    await wr(dut, MODE, 0x8)
    await ClockCycles(dut.PCLK, 110)
    v = await rd(dut, MODE)
    assert v == 8
    f = (0, 0, 0x4D2 << 18, 1, 0x00)

    async def one(k, overload, intf, lvl):
        fk = (0, 0, 0x4D2 << 18, 1, k)
        bits, n = rx_bits(fk, tail=[1] * 36)
        zeros = [n + 1]
        if overload:
            zeros += list(range(n + 10, n + 16)) + list(range(n + 24, n + 30))
        await wr(dut, INTF, 0x3FF)
        got = await drive(dut, pin, bits)
        zs = [x for x, val in enumerate(got) if val == 0]
        assert zs == zeros, f"frame {k}: dominant bits {zs}, expected {zeros}"
        exp_st = 0x100C0 | (lvl << 12) | 1 | (2 if lvl == 4 else 0)
        v2 = await rd(dut, STATUS)
        assert v2 == exp_st, f"frame {k}: STATUS {hex(v2)} expected {hex(exp_st)}"
        v2 = await rd(dut, INTF)
        assert v2 == intf, f"frame {k}: INTF {hex(v2)} expected {hex(intf)}"

    await one(1, False, 0x1, 1)
    await one(2, False, 0x1, 2)
    await one(3, False, 0x1, 3)
    await one(4, True, 0x201, 4)       # FIFO becomes full at EOF bit 6
    await one(5, True, 0x208, 4)       # overrun + overload
    await check_rx(dut, 0, (0, 0, 0x4D2 << 18, 1, 1), "ovl head")
    await wr(dut, CMD, 4)
    await wr(dut, CMD, 4)
    await check_rx(dut, 0, (0, 0, 0x4D2 << 18, 1, 3), "ovl head after 2 releases")
    await one(6, False, 0x1, 3)
    await one(7, True, 0x201, 4)
    await one(8, True, 0x208, 4)
    v = await rd(dut, ERRCNT)
    assert v == 0
    v = await rd(dut, ERRCAP)
    assert v == 0
    for k in (3, 4, 6, 7):
        await check_rx(dut, 0, (0, 0, 0x4D2 << 18, 1, k), f"ovl fifo entry {k}")
        await wr(dut, CMD, 4)
    v = await rd(dut, STATUS)
    assert v == 0x100C0
    assert f[0] == 0


# ----------------------------------------------------------------------------
# resynchronization with a slightly fast / slow external node
# ----------------------------------------------------------------------------
def drift_ok(st):
    pts = [0] + [k for k in range(1, len(st)) if st[k - 1] == 1 and st[k] == 0]
    r = 0
    for a, bn in zip(pts, pts[1:]):
        e = r + (bn - a)
        if e > 6:
            return False
        r = max(0, e - 4)
    return r + (len(st) - pts[-1]) <= 6


@cocotb.test()
async def test_resync_drift(dut):
    rng = random.Random(77)
    frames = []
    for _ in range(60000):
        f = (0, 0, 0x555 << 18, 5, rng.getrandbits(40))
        if drift_ok(build(f)):
            frames.append(f)
            if len(frames) == 2:
                break
    await init(dut)
    if len(frames) < 2:
        return
    await wr(dut, BTR, 0x00377700)
    v = await rd(dut, BTR)
    assert v == 0x00377700
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 11 * 25 + 60)
    v = await rd(dut, STATUS)
    assert v == 0x100C0, hex(v)
    for f, bl in ((frames[0], 24), (frames[1], 26), (frames[0], 25)):
        bits, n = rx_bits(f, tail=[1] * 8)
        await drive(dut, dut.can0_tx_o, bits, bitlen=bl)
        await ClockCycles(dut.PCLK, 150)
        v = await rd(dut, STATUS)
        assert v == 0x110C1, f"bitlen {bl}: STATUS {hex(v)}"
        v = await rd(dut, INTF)
        assert v == 0x1, f"bitlen {bl}: INTF {hex(v)}"
        v = await rd(dut, ERRCNT)
        assert v == 0
        v = await rd(dut, ERRCAP)
        assert v == 0
        await check_rx(dut, 0, f, f"drift bitlen {bl}")
        await wr(dut, CMD, 4)
        await wr(dut, INTF, 0x3FF)


# ----------------------------------------------------------------------------
# two channels on the internal bus
# ----------------------------------------------------------------------------
def run_lengths(vals):
    out = []
    for v in vals:
        if out and out[-1][0] == v:
            out[-1][1] += 1
        else:
            out.append([v, 1])
    return out


@cocotb.test()
async def test_two_channel_exchange(dut):
    await init(dut)
    await wr(dut, MODE, 0)
    await wr(dut, 0x100 + MODE, 0)
    await ClockCycles(dut.PCLK, 125)
    plan = [(0, (0, 0, 0x6A3 << 18, 3, 0xC0FFEE)), (1, (1, 0, 0x1BADF00D, 8, 0xFEDCBA9876543210)),
            (0, (1, 1, 0x00000001, 4, 0)), (1, (0, 0, 0x7FF << 18, 0, 0))]
    for k, (tx, f) in enumerate(plan):
        rxc = 1 - tx
        tb = 0x100 * tx
        rb = 0x100 * rxc
        await write_tx(dut, tb, f)
        stuffed = build(f)
        n = len(stuffed)
        await wr(dut, tb + CMD, 1)
        rec = []
        for _ in range(9 * (n + 16) + 12):
            await FallingEdge(dut.PCLK)
            rec.append((int(dut.can0_tx_o.value), int(dut.can1_tx_o.value)))
        ptx = [x[tx] for x in rec]
        prx = [x[rxc] for x in rec]
        assert 0 in ptx, f"exchange {k}: transmitter never drove the bus"
        s = ptx.index(0)
        rl = run_lengths(ptx[s:])
        assert rl[-1][0] == 1
        bits = []
        for val, cnt in rl[:-1]:
            assert cnt % 9 == 0, f"exchange {k}: run of {cnt} cycles on tx pin"
            bits += [val] * (cnt // 9)
        expb = list(stuffed)
        while expb[-1] == 1:
            expb.pop()
        assert bits == expb, f"exchange {k}: transmitted bit stream differs from the model"
        zs = [x for x, val in enumerate(prx) if val == 0]
        a0 = s + 9 * (n + 1) + 2
        assert zs == list(range(a0, a0 + 9)), f"exchange {k}: ACK at {zs[:1]}..{zs[-1:]}, expected {a0}"
        await ClockCycles(dut.PCLK, 30)
        v = await rd(dut, tb + STATUS)
        assert v == 0x100C0, f"exchange {k}: tx STATUS {hex(v)}"
        v = await rd(dut, rb + STATUS)
        assert v == 0x110C1, f"exchange {k}: rx STATUS {hex(v)}"
        v = await rd(dut, tb + INTF)
        assert v == 0x2, f"exchange {k}: tx INTF {hex(v)}"
        v = await rd(dut, rb + INTF)
        assert v == 0x1, f"exchange {k}: rx INTF {hex(v)}"
        await check_rx(dut, rb, f, f"exchange {k}")
        await check_rx_empty(dut, tb)
        for bb in (tb, rb):
            v = await rd(dut, bb + ERRCNT)
            assert v == 0
            v = await rd(dut, bb + ERRCAP)
            assert v == 0
            v = await rd(dut, bb + ALC)
            assert v == 0
            await wr(dut, bb + INTF, 0x3FF)
        await wr(dut, rb + CMD, 4)
        v = await rd(dut, rb + STATUS)
        assert v == 0x100C0


async def arb_case(dut, fa, fb, loser, pos, tag):
    await do_reset(dut)
    await write_tx(dut, 0, fa)
    await write_tx(dut, 0x100, fb)
    await wr(dut, MODE, 0)
    await wr(dut, 0x100 + MODE, 0)
    await ClockCycles(dut.PCLK, 125)
    await wr(dut, CMD, 1)
    await wr(dut, 0x100 + CMD, 1)
    done = False
    for _ in range(700):
        await ClockCycles(dut.PCLK, 10)
        s0 = await rd(dut, STATUS)
        s1 = await rd(dut, 0x100 + STATUS)
        if (s0 & 0x44) == 0x40 and (s1 & 0x44) == 0x40:
            done = True
            break
    assert done, f"{tag}: frames never completed"
    await ClockCycles(dut.PCLK, 20)
    lb = 0x100 * loser
    wb = 0x100 * (1 - loser)
    fl = fb if loser else fa
    fw = fa if loser else fb
    v = await rd(dut, lb + INTF)
    assert v == 0x13, f"{tag}: loser INTF {hex(v)}"
    v = await rd(dut, wb + INTF)
    assert v == 0x03, f"{tag}: winner INTF {hex(v)}"
    for _ in range(3):
        v = await rd(dut, lb + ALC)
        assert v == (0x80 | pos), f"{tag}: loser ALC {hex(v)} expected {hex(0x80 | pos)}"
    v = await rd(dut, wb + ALC)
    assert v == 0, f"{tag}: winner ALC {hex(v)}"
    for bb in (lb, wb):
        v = await rd(dut, bb + ERRCNT)
        assert v == 0, f"{tag}: ERRCNT {hex(v)}"
        v = await rd(dut, bb + ERRCAP)
        assert v == 0, f"{tag}: ERRCAP {hex(v)}"
        v = await rd(dut, bb + STATUS)
        assert v == 0x110C1, f"{tag}: STATUS {hex(v)}"
    await check_rx(dut, lb, fw, tag + " loser rx")
    await check_rx(dut, wb, fl, tag + " winner rx")
    v = await apb_read(dut, wb + STATUS)
    assert v == 0x110C1
    v = await rd(dut, lb + ALC)
    assert v == (0x80 | pos), f"{tag}: ALC cleared by a read of another register"
    v = await apb_read(dut, lb + ALC)
    assert v == (0x80 | pos), f"{tag}: ALC read transfer returned {hex(v)}"
    v = await rd(dut, lb + ALC)
    assert v == pos, f"{tag}: ALC after read {hex(v)} expected {hex(pos)}"
    v = await rd(dut, lb + INTF)
    assert v == 0x13


@cocotb.test()
async def test_arbitration_std(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await arb_case(dut, (0, 0, 0x123 << 18, 1, 0x11), (0, 0, 0x121 << 18, 1, 0x22), 0, 9, "std-id")
    await arb_case(dut, (0, 1, 0x0F0 << 18, 2, 0), (0, 0, 0x0F0 << 18, 2, 0x1234), 0, 11, "std-rtr")
    await arb_case(dut, (0, 0, 0x2FF << 18, 0, 0), (0, 0, 0x6FF << 18, 0, 0), 1, 0, "std-msb")


@cocotb.test()
async def test_arbitration_ext(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await arb_case(dut, (1, 0, 0x1234560F, 0, 0), (1, 0, 0x1234562F, 0, 0), 1, 25, "ext-id")
    await arb_case(dut, (0, 0, 0x2AA << 18, 1, 0x5A), (1, 0, (0x2AA << 18) | 0x155, 1, 0xA5), 1, 11, "srr")
    await arb_case(dut, (0, 1, 0x2AA << 18, 0, 0), (1, 0, (0x2AA << 18) | 0x3F0F, 0, 0), 1, 12, "ide")
    await arb_case(dut, (1, 0, 0x0ABCDE12, 1, 0x77), (1, 1, 0x0ABCDE12, 1, 0), 1, 31, "ext-rtr")
    await arb_case(dut, (1, 0, 0x0ABCDE13, 0, 0), (1, 0, 0x0ABCDE12, 0, 0), 0, 30, "ext-lsb")


# ----------------------------------------------------------------------------
# bus off and recovery
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_bus_off_dynamic(dut):
    await init(dut)
    f = (0, 0, 0x2D3 << 18, 1, 0x96)
    await wr(dut, ERRCNT, 248)
    await ClockCycles(dut.PCLK, 2)
    await wr(dut, INTF, 0x3FF)
    await write_tx(dut, 0, f)
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    v = await rd(dut, STATUS)
    assert v == 0x103C0, hex(v)
    await wr(dut, CMD, 1, park=STATUS)
    found = False
    for _ in range(1500):
        await FallingEdge(dut.PCLK)
        st = int(dut.PRDATA.value)
        if fs_of(st) == 4:
            found = True
            break
    assert found, "CRC delimiter state never reached"
    assert (st & 0x34) == 0x34
    dut.can_rx_i.value = 0
    cnt = 0
    st = 0
    for _ in range(30):
        await FallingEdge(dut.PCLK)
        cnt += 1
        st = int(dut.PRDATA.value)
        if st & 0x400:
            break
    assert cnt == 9, f"bus off after {cnt} cycles, expected 9"
    dut.can_rx_i.value = 1
    assert (st & ~0x80) == 0x700, f"STATUS at bus off {hex(st)}"
    assert int(dut.can0_tx_o.value) == 1
    v = await peek(dut, INTF)
    assert v == 0x04, f"INTF at bus off {hex(v)}"
    v = await peek(dut, ERRCNT)
    assert v == 256, hex(v)
    v = await peek(dut, ERRCAP)
    assert v == 0x9, hex(v)
    await FallingEdge(dut.PCLK)
    v = await peek(dut, INTF)
    assert v == 0x84, f"BOI one edge after bus off: {hex(v)}"
    await ClockCycles(dut.PCLK, 149)
    v = await rd(dut, ERRCNT)
    assert v == ((1 << 24) | 256), hex(v)
    v = await rd(dut, STATUS)
    assert v == 0x780, hex(v)
    await wr(dut, CMD, 1)              # ignored while bus off
    v = await rd(dut, STATUS)
    assert v == 0x780, hex(v)
    await ClockCycles(dut.PCLK, 92)
    v = await rd(dut, ERRCNT)
    assert v == ((2 << 24) | 256), hex(v)
    await wr(dut, MODE, 1)
    v = await rd(dut, ERRCNT)
    assert v == 256, f"RCVCNT must clear in reset mode: {hex(v)}"
    v = await rd(dut, STATUS)
    assert v == 0x780
    v = await rd(dut, INTF)
    assert v == 0x84
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 150)
    v = await rd(dut, ERRCNT)
    assert v == ((1 << 24) | 256), hex(v)
    # dominant bits restart the bit count but keep RCVCNT
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await ClockCycles(dut.PCLK, 30)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    await ClockCycles(dut.PCLK, 60)
    v = await rd(dut, ERRCNT)
    assert v == ((1 << 24) | 256), hex(v)
    await ClockCycles(dut.PCLK, 70)
    v = await rd(dut, ERRCNT)
    assert v == ((2 << 24) | 256), hex(v)
    v = await rd(dut, ERRCAP)
    assert v == 0x9
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def test_bus_off_recovery(dut):
    await init(dut)
    b = 0x100
    await wr(dut, b + ERRCNT, (50 << 16) | 300)
    await ClockCycles(dut.PCLK, 2)
    v = await rd(dut, b + INTF)
    assert v == 0xE0
    await wr(dut, b + INTF, 0x3FF)
    await wr(dut, b + INTE, 0x80)
    await wr(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 1000)
    v = await rd(dut, b + ERRCNT)
    assert v == ((10 << 24) | (50 << 16) | 300), hex(v)
    await wr(dut, b + CMD, 1)
    v = await rd(dut, b + STATUS)
    assert v == 0x780, hex(v)
    await wr(dut, b + MODE, 1)         # restart recovery from zero
    v = await rd(dut, b + ERRCNT)
    assert v == ((50 << 16) | 300), hex(v)
    await wr(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 12650)
    v = await rd(dut, b + ERRCNT)
    assert v == ((127 << 24) | (50 << 16) | 300), hex(v)
    v = await rd(dut, b + STATUS)
    assert v == 0x780, hex(v)
    v = await rd(dut, b + INTF)
    assert v == 0
    assert int(dut.IRQ.value) == 0
    await ClockCycles(dut.PCLK, 40)
    v = await rd(dut, b + STATUS)
    assert v == 0x100C0, f"not recovered: {hex(v)}"
    v = await rd(dut, b + ERRCNT)
    assert v == 0, hex(v)
    v = await rd(dut, b + INTF)
    assert v == 0xE0, hex(v)
    v = await rd(dut, GINT)
    assert v == 2
    assert int(dut.IRQ.value) == 1
    v = await rd(dut, b + ERRCAP)
    assert v == 0
    # channel works again (loopback not available: just check a request is accepted)
    await wr(dut, b + CMD, 1)
    v = await rd(dut, b + STATUS)
    assert (v & 0x4) == 0x4, hex(v)


# ----------------------------------------------------------------------------
# reset mode in the middle of a frame, asynchronous reset
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_mode_and_async_reset(dut):
    await init(dut)
    f = (0, 0, 0, 8, 0)
    await write_tx(dut, 0, f)
    await wr(dut, ACODE, 0x12345678)
    await wr(dut, INTE, 0x3FF)
    await wr(dut, MODE, 0)
    await ClockCycles(dut.PCLK, 110)
    await wr(dut, CMD, 1)
    seen = False
    for _ in range(60):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            seen = True
            break
    assert seen, "no SOF on the pin"
    await wr(dut, MODE, 1, park=STATUS)
    assert int(dut.can0_tx_o.value) == 1, "pin must be recessive right after entering reset mode"
    tr = await trace(dut, 30)
    for c in range(len(tr)):
        assert (tr[c][0] & ~0x80) == 0, f"reset-mode STATUS {hex(tr[c][0])}"
        assert tr[c][1] == 1 and tr[c][2] == 1
        if c >= 4:
            assert tr[c][0] == 0x80
    v = await rd(dut, INTF)
    assert v == 0
    v = await rd(dut, MODE)
    assert v == 1
    v = await rd(dut, ERRCNT)
    assert v == 0
    v = await rd(dut, ACODE)
    assert v == 0x12345678
    v = await rd(dut, TXDLC)
    assert v == 8
    v = await rd(dut, ERRCAP)
    assert v == 0
    # raise IRQ through channel 1
    await wr(dut, 0x100 + INTE, 0x20)
    await wr(dut, 0x100 + ERRCNT, 96)
    await ClockCycles(dut.PCLK, 4)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    # transmit again and hit the asynchronous reset while dominant
    await wr(dut, MODE, 0, park=STATUS)
    tr = await trace(dut, 110)
    assert tr[96][0] == 0x80 and tr[97][0] == 0x100C0, "integration must restart after reset mode"
    await wr(dut, CMD, 1)
    seen = False
    for _ in range(60):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            seen = True
            break
    assert seen
    await FallingEdge(dut.PCLK)
    assert int(dut.can0_tx_o.value) == 0
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.can0_tx_o.value) == 1, "asynchronous reset must release the pin at once"
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0, "asynchronous reset must clear IRQ at once"
    v = await peek(dut, INTE)
    assert v == 0, hex(v)
    v = await peek(dut, STATUS)
    assert v == 0x80, hex(v)
    await FallingEdge(dut.PCLK)
    v = await peek(dut, MODE)
    assert v == 1
    v = await peek(dut, 0x100 + ERRCNT)
    assert v == 0
    v = await peek(dut, ACODE)
    assert v == 0
    await FallingEdge(dut.PCLK)
    # writes are ineffective while reset is held
    await wr(dut, INTE, 0x3FF)
    v = await rd(dut, INTE)
    assert v == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    await check_reset_values(dut)
