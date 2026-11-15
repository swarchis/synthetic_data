import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer
from cocotb.utils import get_sim_time

CLK_NS = 10

MODE, CMD, STATUS, BTR, ERRCNT, ALC, INTF, INTE = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
ACODE, AMASK, TXID, TXDLC, TXD0, TXD1 = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34
RXID, RXDLC, RXD0, RXD1, ERRCAP = 0x38, 0x3C, 0x40, 0x44, 0x48
GINT, VERSION = 0x200, 0x204

RXNE, RXFULL, PEND, ABTP, ACT, ROLE, IDLE, RXIN = 1, 2, 4, 8, 0x10, 0x20, 0x40, 0x80
EW, EP, BO = 0x100, 0x200, 0x400
SOF_AT = 108

RW = [(INTE, 0x3FF), (ACODE, 0x7FFFFFFF), (AMASK, 0x7FFFFFFF), (TXID, 0x7FFFFFFF),
      (TXDLC, 0xF), (TXD0, 0xFFFFFFFF), (TXD1, 0xFFFFFFFF), (BTR, 0x003777FF)]


# ----------------------------------------------------------------------------- helpers
T0 = [0.0]


def now():
    # FIX (robustness): count from this test's clock start; the original floor(abs_time/10) depends on the absolute start phase of each test
    return int(get_sim_time("ns") - T0[0]) // CLK_NS


def pin_of(dut, ch):
    return dut.can0_tx_o if ch == 0 else dut.can1_tx_o


async def pin_monitor(dut, mon):
    while True:
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            mon[0] += 1
        if int(dut.can1_tx_o.value) == 0:
            mon[1] += 1


async def setup(dut):
    T0[0] = get_sim_time("ns")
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
    mon = {0: 0, 1: 0}
    cocotb.start_soon(pin_monitor(dut, mon))
    return mon


async def fall(dut, n=1):
    for _ in range(n):
        await FallingEdge(dut.PCLK)


async def rd(dut, addr):
    """Combinational read in the current cycle (no transfer). Max 4 per half cycle."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    return await rd(dut, addr)


async def wr(dut, addr, data):
    """APB write; returns in the cycle right after the write edge."""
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


async def wr_seq(dut, items):
    """Back-to-back write cycles (PSEL=PENABLE=PWRITE=1), one per edge."""
    for addr, data in items:
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 1
        dut.PENABLE.value = 1
        dut.PWRITE.value = 1
        dut.PADDR.value = addr
        dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def rd_xfer(dut, addr):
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


async def wait_status(dut, base, mask, val, limit):
    for _ in range(limit):
        s = await peek(dut, base + STATUS)
        if (s & mask) == val:
            return s
    assert False, f"timeout waiting status mask {hex(mask)} val {hex(val)} base {hex(base)}"


async def wait_idle(dut, base, limit=600):
    return await wait_status(dut, base, IDLE, IDLE, limit)


# ----------------------------------------------------------------------------- frame model
def raw_bits(ide, rtr, ident, dlc, data, srr=1, r1=0, r0=0):
    bits = [0]
    bits += [(ident >> i) & 1 for i in range(28, 17, -1)]
    if ide:
        bits += [srr, 1]
        bits += [(ident >> i) & 1 for i in range(17, -1, -1)]
        bits += [rtr, r1, r0]
    else:
        bits += [rtr, 0, r0]
    bits += [(dlc >> i) & 1 for i in range(3, -1, -1)]
    if not rtr:
        for k in range(min(dlc, 8)):
            bits += [(data[k] >> i) & 1 for i in range(7, -1, -1)]
    return bits


def crc15(bits):
    crc = 0
    for b in bits:
        nxt = b ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc


def stuff_map(bits):
    out = []
    last = None
    cnt = 0
    for idx, b in enumerate(bits):
        out.append((b, False, idx))
        if b == last:
            cnt += 1
        else:
            last = b
            cnt = 1
        if cnt == 5:
            out.append((1 - b, True, idx))
            last = 1 - b
            cnt = 1
    return out


def frame_map(ide, rtr, ident, dlc, data, crc_xor=0, srr=1, r1=0, r0=0):
    raw = raw_bits(ide, rtr, ident, dlc, data, srr, r1, r0)
    crc = crc15(raw) ^ crc_xor
    return stuff_map(raw + [(crc >> i) & 1 for i in range(14, -1, -1)])


def frame_stuffed(ide, rtr, ident, dlc, data, crc_xor=0, srr=1, r1=0, r0=0):
    return [x[0] for x in frame_map(ide, rtr, ident, dlc, data, crc_xor, srr, r1, r0)]


def find_slot(frame, raw_idx):
    m = frame_map(*frame)
    for k, (b, is_stuff, idx) in enumerate(m):
        if idx == raw_idx and not is_stuff:
            return k, b
    assert False, "raw index not found"


def zeros(st):
    return sum(1 for b in st if b == 0)


def exp_rx(ide, rtr, ident, dlc, data):
    rid = (ide << 30) | (rtr << 29) | (ident if ide else (ident & 0x1FFC0000))
    n = 0 if rtr else min(dlc, 8)
    d = 0
    for k in range(n):
        d |= data[k] << (8 * k)
    return rid, dlc, d & 0xFFFFFFFF, (d >> 32) & 0xFFFFFFFF


async def check_rx(dut, base, frame):
    rid, dlc, d0, d1 = exp_rx(*frame)
    v = await peek(dut, base + RXID)
    assert v == rid, f"RXID {hex(v)} exp {hex(rid)}"
    v = await peek(dut, base + RXDLC)
    assert v == dlc, f"RXDLC {hex(v)} exp {hex(dlc)}"
    v = await peek(dut, base + RXD0)
    assert v == d0, f"RXD0 {hex(v)} exp {hex(d0)}"
    v = await peek(dut, base + RXD1)
    assert v == d1, f"RXD1 {hex(v)} exp {hex(d1)}"


async def load_tx(dut, base, ide, rtr, ident, dlc, data):
    await wr(dut, base + TXID, (ide << 30) | (rtr << 29) | ident)
    await wr(dut, base + TXDLC, dlc)
    await wr(dut, base + TXD0, data[0] | (data[1] << 8) | (data[2] << 16) | (data[3] << 24))
    await wr(dut, base + TXD1, data[4] | (data[5] << 8) | (data[6] << 16) | (data[7] << 24))


async def drive_bits(dut, bits, per=9):
    for b in bits:
        await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = b
        await fall(dut, per - 1)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1


async def tx_start(dut, base, pin):
    """Write TXREQ and return the index of the first cycle with the pin dominant."""
    await wr(dut, base + CMD, 1)
    for _ in range(80):
        await FallingEdge(dut.PCLK)
        if int(pin.value) == 0:
            return now()
    assert False, "SOF never appeared on pin"


async def drive_at(dut, idx, ncyc):
    n = idx - now()
    assert n >= 1
    await fall(dut, n)
    dut.can_rx_i.value = 0
    await fall(dut, ncyc)
    dut.can_rx_i.value = 1


D8 = [0xA5, 0x3C, 0xFF, 0x00, 0x81, 0x7E, 0x12, 0xEF]


# ----------------------------------------------------------------------------- tests
@cocotb.test()
async def test_reset_values(dut):
    await setup(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    reset = {MODE: 1, STATUS: 0x80, BTR: 0x00011300}
    for base in (0, 0x100):
        for off in range(0, 0x100, 4):
            v = await peek(dut, base + off)
            e = reset.get(off, 0)
            assert v == e, f"reset value at {hex(base + off)}: {hex(v)} exp {hex(e)}"
    assert await peek(dut, GINT) == 0
    assert await peek(dut, VERSION) == 0x43414E32
    for a in range(0x208, 0x300, 4):
        assert await peek(dut, a) == 0, f"unmapped {hex(a)}"
    for blk in range(3, 16):
        for off in (0x00, 0x04, 0x08, 0x0C):
            assert await peek(dut, blk * 0x100 + off) == 0, f"unmapped block {blk}"
    for a in (0xFFFFF204, 0x205, 0x206, 0x207, 0x1204, 0x80000204):
        assert await peek(dut, a) == 0x43414E32
    assert await peek(dut, 0xABCD010C) == 0x00011300
    assert await peek(dut, 0x0000100F) == 0x00011300
    assert await peek(dut, 0x00003003) == 1
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_registers(dut):
    await setup(dut)
    rng = random.Random(11)
    vals = {}
    for base in (0, 0x100):
        for off, mask in RW:
            await wr(dut, base + off, 0xFFFFFFFF)
            v = await peek(dut, base + off)
            assert v == mask, f"reg {hex(base + off)} all-ones {hex(v)}"
            await wr(dut, base + off, 0)
            assert await peek(dut, base + off) == 0
            x = rng.getrandbits(32)
            await wr(dut, base + off, x)
            vals[base + off] = x & mask
    for a, v in vals.items():
        assert await peek(dut, a) == v, f"reg {hex(a)}"
    # unmapped / global writes must not alias
    for blk in (0x200, 0x300, 0x400, 0x800, 0x900, 0xF00):
        for off, mask in RW:
            await wr(dut, blk + off, 0x5A5A5A5A)
        await wr(dut, blk + MODE, 0xE)
    for a, v in vals.items():
        assert await peek(dut, a) == v, f"reg {hex(a)} changed by unmapped write"
    assert await peek(dut, VERSION) == 0x43414E32
    assert await peek(dut, GINT) == 0
    for base in (0, 0x100):
        assert await peek(dut, base + MODE) == 1
        # read-only registers
        for off in (STATUS, ALC, RXID, RXDLC, RXD0, RXD1, ERRCAP, 0x4C, 0x80, 0xFC):
            await wr(dut, base + off, 0xFFFFFFFF)
        exp = {STATUS: 0x80}
        for off in (STATUS, ALC, RXID, RXDLC, RXD0, RXD1, ERRCAP, 0x4C, 0x80, 0xFC, INTF, CMD):
            assert await peek(dut, base + off) == exp.get(off, 0), f"RO reg {hex(base + off)}"
        await wr(dut, base + INTF, 0xFFFFFFFF)
        assert await peek(dut, base + INTF) == 0
        # CMD reserved bits / reads zero
        await wr(dut, base + CMD, 0xFFFFFFF8)
        assert await peek(dut, base + CMD) == 0
        assert await peek(dut, base + STATUS) == 0x80
        # upper/lower address bits ignored on write
        await wr(dut, 0xABCDE000 | (base + INTE) | 3, 0x2A5)
        assert await peek(dut, base + INTE) == 0x2A5
        # no write unless PSEL & PENABLE & PWRITE
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 1
        dut.PWRITE.value = 1
        dut.PADDR.value = base + INTE
        dut.PWDATA.value = 0x15A
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        await FallingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.PWRITE.value = 0
        dut.PENABLE.value = 1
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        assert await peek(dut, base + INTE) == 0x2A5
        await wr(dut, base + INTE, 0)
        # ERRCNT
        await wr(dut, base + ERRCNT, 0xFFFFFFFF)
        assert await peek(dut, base + ERRCNT) == 0x00FF01FF
        assert await peek(dut, base + STATUS) == 0x780
        await wr(dut, base + ERRCNT, 0x00A50133)
        assert await peek(dut, base + ERRCNT) == 0x00A50133
        await wr(dut, base + ERRCNT, 0)
        assert await peek(dut, base + ERRCNT) == 0
        assert await peek(dut, base + STATUS) == 0x80
        await wr(dut, base + INTF, 0x3FF)
        # MODE rules
        btr = vals[base + BTR]
        await wr(dut, base + MODE, 0xFFFFFFFF)
        assert await peek(dut, base + MODE) == 0xF
        await wr(dut, base + MODE, 0xFFFFFFFE)
        assert await peek(dut, base + MODE) == 0xE
        await wr(dut, base + MODE, 0x0)
        assert await peek(dut, base + MODE) == 0xE
        await wr(dut, base + BTR, btr ^ 0x003777FF)
        assert await peek(dut, base + BTR) == btr
        await wr(dut, base + ERRCNT, 0x00110022)
        assert await peek(dut, base + ERRCNT) == 0
        await wr(dut, base + MODE, 0x1)
        assert await peek(dut, base + MODE) == 0xF
        await wr(dut, base + MODE, 0x1)
        assert await peek(dut, base + MODE) == 0x1
        await wr(dut, base + BTR, btr ^ 0x00111111)
        assert await peek(dut, base + BTR) == btr ^ 0x00111111
        await wr(dut, base + MODE, 0x4)
        assert await peek(dut, base + MODE) == 0x4
        await wr(dut, base + MODE, 0xB)
        assert await peek(dut, base + MODE) == 0x5
        await wr(dut, base + MODE, 0xFFFFFFF3)
        assert await peek(dut, base + MODE) == 0x3
        await wr(dut, base + MODE, 0x9)
        assert await peek(dut, base + MODE) == 0x9
        await wr(dut, base + MODE, 0x1)
        assert await peek(dut, base + MODE) == 0x1
    # other channel unaffected by all of the above
    for a, v in vals.items():
        off = a & 0xFF
        if off in (INTE, BTR):
            continue
        assert await peek(dut, a) == v, f"reg {hex(a)} final"
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def test_async_reset(dut):
    await setup(dut)
    await wr(dut, INTE, 0x3FF)
    await wr(dut, ACODE, 0x12345678)
    await wr(dut, 0x100 + AMASK, 0x0BCDEF01)
    await wr(dut, ERRCNT, 96)
    await fall(dut, 3)
    assert int(dut.IRQ.value) == 1
    await load_tx(dut, 0, 0, 0, 0x155 << 18, 2, D8)
    await wr(dut, MODE, 0)
    await wr(dut, CMD, 1)
    for _ in range(200):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            break
    assert int(dut.can0_tx_o.value) == 0
    await FallingEdge(dut.PCLK)
    assert int(dut.can0_tx_o.value) == 0
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.IRQ.value) == 0, "IRQ reset must be asynchronous"
    assert int(dut.can0_tx_o.value) == 1, "tx pin reset must be asynchronous"
    assert await rd(dut, INTE) == 0, "register reset must be asynchronous"
    await FallingEdge(dut.PCLK)
    assert await rd(dut, STATUS) == 0x80
    assert await rd(dut, MODE) == 1
    assert await rd(dut, ERRCNT) == 0
    assert await rd(dut, ACODE) == 0
    await wr(dut, INTE, 0x155)
    assert await peek(dut, INTE) == 0
    assert await peek(dut, 0x100 + AMASK) == 0
    assert await peek(dut, TXID) == 0
    assert await peek(dut, INTF) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await wr(dut, INTE, 0x155)
    assert await peek(dut, INTE) == 0x155
    assert await peek(dut, STATUS) == 0x80


async def set_cnt(dut, b, v, st_exp, intf_now, intf_next):
    await wr(dut, b + ERRCNT, v)
    s = await rd(dut, b + STATUS)
    assert s == st_exp, f"status {hex(s)} exp {hex(st_exp)} after ERRCNT={hex(v)}"
    assert await rd(dut, b + ERRCNT) == v
    f = await rd(dut, b + INTF)
    assert f == intf_now, f"INTF {hex(f)} exp {hex(intf_now)} right after ERRCNT={hex(v)}"
    await FallingEdge(dut.PCLK)
    f = await rd(dut, b + INTF)
    assert f == intf_next, f"INTF {hex(f)} exp {hex(intf_next)} one cycle after ERRCNT={hex(v)}"


@cocotb.test()
async def test_error_state_flags_and_irq(dut):
    await setup(dut)
    for ch in (0, 1):
        b = ch * 0x100
        bit = 1 << ch
        await set_cnt(dut, b, 95 | (95 << 16), 0x80, 0, 0)
        await set_cnt(dut, b, 96, 0x180, 0, 0x20)
        assert int(dut.IRQ.value) == 0
        await wr(dut, b + INTF, 0x20)
        assert await rd(dut, b + INTF) == 0
        await set_cnt(dut, b, 127 | (95 << 16), 0x180, 0, 0)
        await set_cnt(dut, b, 128, 0x380, 0, 0x40)
        await set_cnt(dut, b, 255, 0x380, 0x40, 0x40)
        await set_cnt(dut, b, 256, 0x780, 0x40, 0xC0)
        await set_cnt(dut, b, 511, 0x780, 0xC0, 0xC0)
        assert await rd(dut, GINT) == 0
        assert int(dut.IRQ.value) == 0
        await wr(dut, b + INTE, 0x80)
        assert await rd(dut, GINT) == bit
        assert int(dut.IRQ.value) == 0
        await FallingEdge(dut.PCLK)
        assert int(dut.IRQ.value) == 1
        await wr(dut, b + INTF, 0x80)
        assert await rd(dut, b + INTF) == 0x40
        assert await rd(dut, GINT) == 0
        assert int(dut.IRQ.value) == 1
        await FallingEdge(dut.PCLK)
        assert int(dut.IRQ.value) == 0
        await set_cnt(dut, b, 0, 0x80, 0x40, 0xE0)
        assert await rd(dut, GINT) == bit
        await FallingEdge(dut.PCLK)
        assert int(dut.IRQ.value) == 1
        await wr(dut, b + INTE, 0x31F)
        assert await rd(dut, GINT) == 0
        await wr(dut, b + INTE, 0x20)
        assert await rd(dut, GINT) == bit
        await wr(dut, b + INTF, 0x3FF)
        assert await rd(dut, b + INTF) == 0
        assert await rd(dut, GINT) == 0
        await set_cnt(dut, b, 96 << 16, 0x180, 0, 0x20)
        await set_cnt(dut, b, 127 << 16, 0x180, 0x20, 0x20)
        await set_cnt(dut, b, 128 << 16, 0x380, 0x20, 0x60)
        await set_cnt(dut, b, 255 << 16, 0x380, 0x60, 0x60)
        await wr(dut, b + INTF, 0x3FF)
        assert await rd(dut, b + INTF) == 0
        # setting wins over clearing at the same edge
        await wr_seq(dut, [(b + ERRCNT, 0), (b + INTF, 0x3FF)])
        f = await rd(dut, b + INTF)
        assert f == 0x60, f"set must win over clear, INTF={hex(f)}"
        await wr(dut, b + INTF, 0x20)
        assert await rd(dut, b + INTF) == 0x40
        await wr(dut, b + INTF, 0x40)
        assert await rd(dut, b + INTF) == 0
        await wr_seq(dut, [(b + ERRCNT, 96), (b + STATUS, 0), (b + INTF, 0x3FF)])
        assert await rd(dut, b + INTF) == 0
        await FallingEdge(dut.PCLK)
        assert await rd(dut, b + INTF) == 0
        await wr(dut, b + INTE, 0)
        await wr(dut, b + ERRCNT, 0)
        await fall(dut, 2)
        await wr(dut, b + INTF, 0x3FF)
        await fall(dut, 2)
        assert int(dut.IRQ.value) == 0
        assert await rd(dut, (1 - ch) * 0x100 + INTF) == 0 or ch == 1
    # IRQ is OR of both channels
    await wr(dut, 0x100 + ERRCNT, 96)
    await wr(dut, ERRCNT, 96)
    await wr(dut, 0x100 + INTE, 0x20)
    assert await rd(dut, GINT) == 2
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    await wr(dut, INTE, 0x20)
    assert await rd(dut, GINT) == 3
    await wr(dut, 0x100 + INTE, 0)
    assert await rd(dut, GINT) == 1
    await fall(dut, 2)
    assert int(dut.IRQ.value) == 1
    await wr(dut, INTE, 0)
    await fall(dut, 2)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_rxin_synchronizer(dut):
    await setup(dut)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    assert await rd(dut, STATUS) == 0x80
    assert await rd(dut, 0x100 + STATUS) == 0x80
    await FallingEdge(dut.PCLK)
    assert await rd(dut, STATUS) == 0x80
    assert await rd(dut, 0x100 + STATUS) == 0x80
    await FallingEdge(dut.PCLK)
    assert await rd(dut, STATUS) == 0x00
    assert await rd(dut, 0x100 + STATUS) == 0x00
    await fall(dut, 3)
    dut.can_rx_i.value = 1
    assert await rd(dut, STATUS) == 0x00
    await FallingEdge(dut.PCLK)
    assert await rd(dut, STATUS) == 0x00
    assert await rd(dut, 0x100 + STATUS) == 0x00
    await FallingEdge(dut.PCLK)
    assert await rd(dut, STATUS) == 0x80
    assert await rd(dut, 0x100 + STATUS) == 0x80


@cocotb.test()
async def test_integration_timing(dut):
    await setup(dut)
    cfgs = [0x00011300, 0x00000000, 0x00000001, 0x00012102, 0x00077700, 0x00321005,
            0x00000040, 0x000000FF]
    for n, btr in enumerate(cfgs):
        base = (n & 1) * 0x100
        q = (btr & 0xFF) + 1
        prop = ((btr >> 8) & 7) + 1
        ps1 = ((btr >> 12) & 7) + 1
        ps2 = ((btr >> 16) & 7) + 1
        sp = (1 + prop + ps1) * q
        bit = (1 + prop + ps1 + ps2) * q
        await wr(dut, base + BTR, btr)
        assert await peek(dut, base + BTR) == btr
        await wr(dut, base + MODE, 0)
        w = now()
        assert await rd(dut, base + STATUS) == 0x80
        t = sp + 10 * bit
        await fall(dut, t - 1)
        assert now() - w == t - 1
        s = await rd(dut, base + STATUS)
        assert s == 0x80, f"btr {hex(btr)}: idle too early, status {hex(s)}"
        await FallingEdge(dut.PCLK)
        s = await rd(dut, base + STATUS)
        assert s == 0x100C0, f"btr {hex(btr)}: not idle at expected edge, status {hex(s)}"
        await fall(dut, 3)
        await wr(dut, base + MODE, 1)
        assert await rd(dut, base + STATUS) == 0x80
    # a dominant bit restarts the count (and hard-synchronizes)
    await wr(dut, BTR, 0x00011300)
    await wr(dut, MODE, 0)
    await fall(dut, 30)
    n = now()
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    await fall(dut, n + 107 - now())
    s = await rd(dut, STATUS)
    assert s == 0x80, f"status {hex(s)}"
    await FallingEdge(dut.PCLK)
    s = await rd(dut, STATUS)
    assert s == 0x100C0, f"status {hex(s)}"
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1


async def run_trace(dut, ch, w, slots, pre_flags, extra, irq_from=None, loop=False):
    base = ch * 0x100
    pin = pin_of(dut, ch)
    opin = pin_of(dut, 1 - ch)
    last = SOF_AT + 9 * len(slots) - 3
    while True:
        await FallingEdge(dut.PCLK)
        i = now() - w
        if i > last:
            break
        st = await rd(dut, base + STATUS)
        if i < 97:
            fs, fl = 0, pre_flags
        elif i < 106:
            fs, fl = 1, pre_flags
        else:
            _, fs, fl = slots[(i - SOF_AT + 2) // 9]
        j = i - 2
        lvl2 = 1 if j < SOF_AT else slots[(j - SOF_AT) // 9][0]
        lvl = 1 if i < SOF_AT else slots[(i - SOF_AT) // 9][0]
        exp = fl | (fs << 16) | (0x40 if fs == 1 else 0) | (0x80 if lvl2 else 0)
        assert st == exp, f"cycle {i}: STATUS {hex(st)} exp {hex(exp)}"
        pv = int(pin.value)
        if loop:
            assert pv == 1, f"cycle {i}: pin must stay recessive in loopback"
        else:
            assert pv == lvl, f"cycle {i}: pin {pv} exp {lvl}"
        assert int(opin.value) == 1
        irq = int(dut.IRQ.value)
        if irq_from is None:
            assert irq == 0, f"cycle {i}: IRQ"
        else:
            assert irq == (1 if i >= irq_from else 0), f"cycle {i}: IRQ {irq}"
        if i in extra:
            for addr, val in extra[i]:
                v = await rd(dut, addr if addr >= 0x200 else base + addr)  # FIX: GINT is a global register at 0x200, not base+0x200 (0x300 is unmapped)
                assert v == val, f"cycle {i}: reg {hex(addr)} = {hex(v)} exp {hex(val)}"


def frame_slots(st, fl, ack=1):
    return [(0, 2, fl)] + [(b, 3, fl) for b in st[1:]] + [(1, 4, fl), (ack, 5, fl)]


async def ack_error_trace(dut, ch, frame):
    await setup(dut)
    base = ch * 0x100
    await load_tx(dut, base, *frame)
    await wr(dut, base + MODE, 0)
    w = now()
    await wr(dut, base + CMD, 1)
    assert await rd(dut, base + STATUS) == 0x84
    st = frame_stuffed(*frame)
    nb = len(st)
    f = PEND | ACT | ROLE
    x = PEND | ROLE
    slots = frame_slots(st, f)
    slots += [(0, 10, x)] * 6 + [(1, 12, x)] + [(1, 13, x)] * 7 + [(1, 8, x)] * 3
    slots += [(0, 2, f)] + [(b, 3, f) for b in st[1:14]]
    s = SOF_AT + 9 * (nb + 1) + 7
    extra = {s - 1: [(ERRCNT, 0), (INTF, 0), (ERRCAP, 0)],
             s: [(ERRCNT, 8), (INTF, 4), (ERRCAP, 0xC)],
             s + 1: [(ERRCNT, 8), (INTF, 4), (GINT, 0)]}
    await run_trace(dut, ch, w, slots, PEND, extra)
    # entering reset mode abandons the frame at once
    await wr(dut, base + MODE, 1)
    assert int(pin_of(dut, ch).value) == 1
    v = await rd(dut, base + STATUS)
    assert (v & 0xFFFFFF7F) == 0, f"status after reset mode {hex(v)}"
    assert await rd(dut, base + INTF) == 4
    assert await rd(dut, base + ERRCNT) == 8
    assert await rd(dut, base + ERRCAP) == 0xC
    await fall(dut, 30)
    assert int(pin_of(dut, ch).value) == 1
    assert await rd(dut, base + STATUS) == 0x80
    assert await rd(dut, base + MODE) == 1
    assert await rd(dut, base + TXID) == (frame[0] << 30) | (frame[1] << 29) | frame[2]


@cocotb.test()
async def test_tx_ack_error_trace_ch0(dut):
    await ack_error_trace(dut, 0, (0, 0, 0x5A3 << 18, 1, D8))


@cocotb.test()
async def test_tx_ack_error_trace_ch1(dut):
    await ack_error_trace(dut, 1, (1, 0, 0x03C0F0F5, 2, [0x00, 0xFF, 0, 0, 0, 0, 0, 0]))


@cocotb.test()
async def test_error_passive_trace(dut):
    await setup(dut)
    frame = (0, 0, 0x2C7 << 18, 1, D8)
    await wr(dut, ERRCNT, 120)
    await fall(dut, 2)
    await wr(dut, INTF, 0x3FF)
    await load_tx(dut, 0, *frame)
    await wr(dut, MODE, 0)
    w = now()
    await wr(dut, CMD, 1)
    st = frame_stuffed(*frame)
    nb = len(st)
    f1 = PEND | ACT | ROLE | EW
    f2 = f1 | EP
    x = PEND | ROLE | EW | EP
    sx = PEND | EW | EP
    tail = [(1, 12, x)] + [(1, 13, x)] * 7 + [(1, 8, x)] * 3 + [(1, 9, sx)] * 8
    slots = frame_slots(st, f1) + [(0, 10, x)] * 6 + tail
    slots += frame_slots(st, f2) + [(1, 10, x)] * 6 + tail
    slots += [(0, 2, f2)] + [(b, 3, f2) for b in st[1:8]]
    s1 = SOF_AT + 9 * (nb + 1) + 7
    a2 = (nb + 2) + 25 + nb + 1
    s2 = SOF_AT + 9 * a2 + 7
    extra = {s1 - 1: [(ERRCNT, 120), (INTF, 0)],
             s1: [(ERRCNT, 128), (INTF, 4), (ERRCAP, 0xC)],
             s1 + 1: [(INTF, 0x44)],
             s2 - 1: [(ERRCNT, 128)],
             s2: [(ERRCNT, 128), (INTF, 0x44), (ERRCAP, 0xC)],
             s2 + 60: [(ERRCNT, 128)]}
    await run_trace(dut, 0, w, slots, PEND | EW, extra)
    assert await rd(dut, ERRCNT) == 128


@cocotb.test()
async def test_passive_flag_dominant_bit(dut):
    await setup(dut)
    base = 0x100
    frame = (0, 0, 0x2C7 << 18, 1, D8)
    await wr(dut, base + ERRCNT, 120)
    await fall(dut, 2)
    await wr(dut, base + INTF, 0x3FF)
    await load_tx(dut, base, *frame)
    await wr(dut, base + MODE, 0)
    w = now()
    await wr(dut, base + CMD, 1)
    nb = len(frame_stuffed(*frame))
    a2 = (nb + 2) + 25 + nb + 1
    await drive_at(dut, w + SOF_AT + 9 * (a2 + 2), 18)
    await fall(dut, 30)
    v = await rd(dut, base + ERRCNT)
    assert v == 136, f"TEC after dominant bit in passive flag: {v}"
    assert (await rd(dut, base + INTF)) == 0x44
    assert (await rd(dut, base + ERRCAP)) == 0xC
    await fall(dut, 1500)
    assert await rd(dut, base + ERRCNT) == 136
    s = await rd(dut, base + STATUS)
    assert (s & (EW | EP | BO | PEND)) == (EW | EP | PEND)


async def loopback_trace(dut, ch, frame):
    await setup(dut)
    base = ch * 0x100
    await wr(dut, base + INTE, 0x2)
    await load_tx(dut, base, *frame)
    await wr(dut, base + MODE, 0x4)
    w = now()
    await wr(dut, base + CMD, 1)
    st = frame_stuffed(*frame)
    nb = len(st)
    f = PEND | ACT | ROLE
    r1 = RXNE | (1 << 12)
    slots = frame_slots(st, f, ack=0) + [(1, 6, f)] + [(1, 7, f)] * 7
    slots += [(1, 8, ROLE | r1)] * 3 + [(1, 1, r1)] * 4
    s = SOF_AT + 9 * (nb + 9) + 7
    rid, dlc, d0, d1 = exp_rx(*frame)
    extra = {s - 1: [(INTF, 0), (RXID, 0), (GINT, 0)],
             s: [(INTF, 3), (RXID, rid), (GINT, 1 << ch)],
             s + 1: [(ERRCNT, 0), (RXD0, d0), (RXD1, d1)],
             s + 2: [(RXDLC, dlc), (ERRCAP, 0), (ALC, 0)]}
    await run_trace(dut, ch, w, slots, PEND, extra, irq_from=s + 1, loop=True)
    await check_rx(dut, base, frame)
    await wr(dut, base + CMD, 4)
    v = await rd(dut, base + STATUS)
    assert (v & 0x7003) == 0, f"status after release {hex(v)}"
    for off in (RXID, RXDLC, RXD0, RXD1):
        assert await peek(dut, base + off) == 0
    assert await peek(dut, (1 - ch) * 0x100 + STATUS) == 0x80
    assert await peek(dut, (1 - ch) * 0x100 + INTF) == 0


@cocotb.test()
async def test_loopback_trace_ch0(dut):
    await loopback_trace(dut, 0, (1, 0, 0x1234ABCD, 8, D8))


@cocotb.test()
async def test_loopback_trace_ch1(dut):
    await loopback_trace(dut, 1, (0, 1, (0x7C1 << 18) | 0x155, 9, D8))


async def xfer(dut, mon, tx, frame, strict=True):
    rxch = 1 - tx
    tb, rb = tx * 0x100, rxch * 0x100
    await load_tx(dut, tb, *frame)
    if strict:
        await wr(dut, tb + INTF, 0x3FF)
        await wr(dut, rb + INTF, 0x3FF)
    st = frame_stuffed(*frame)
    c_tx, c_rx = mon[tx], mon[rxch]
    pin = pin_of(dut, tx)
    await tx_start(dut, tb, pin)
    first = True
    for k, b in enumerate(st + [1]):
        for c in range(9):
            if not first:
                await FallingEdge(dut.PCLK)
            first = False
            pv = int(pin.value)
            assert pv == b, f"tx bit {k} cycle {c}: pin {pv} exp {b}"
    await wait_status(dut, tb, PEND, 0, 400)
    await wait_idle(dut, tb, 100)
    await wait_idle(dut, rb, 100)
    assert mon[tx] - c_tx == 9 * zeros(st), "transmitter dominant time"
    assert mon[rxch] - c_rx == 9, "receiver must drive exactly one ACK bit"
    ft = await peek(dut, tb + INTF)
    fr = await peek(dut, rb + INTF)
    if strict:
        assert ft == 2, f"tx INTF {hex(ft)}"
        assert fr == 1, f"rx INTF {hex(fr)}"
    else:
        assert (ft & 0x31F) == 2 and (fr & 0x31F) == 1
    s = await peek(dut, rb + STATUS)
    assert (s & 0x7003) == 0x1001, f"rx status {hex(s)}"
    s = await peek(dut, tb + STATUS)
    assert (s & 0x703F) == 0, f"tx status {hex(s)}"
    await check_rx(dut, rb, frame)
    await wr(dut, rb + CMD, 4)
    assert ((await rd(dut, rb + STATUS)) & 0x7003) == 0


@cocotb.test()
async def test_two_channel_exchange(dut):
    mon = await setup(dut)
    await wr(dut, MODE, 0)
    await wr(dut, 0x100 + MODE, 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 0x100)
    rng = random.Random(7)
    frames = [
        (0, 0, 0, 0, [0] * 8),
        (1, 0, 0x1FFFFFFF, 15, [0xFF] * 8),
        (0, 0, (0x7FF << 18) | 0x3FFFF, 8, [0] * 8),
        (1, 1, 0, 0, D8),
        (0, 1, 0x555 << 18, 4, D8),
        (1, 0, 0x0F0F0F0F, 3, D8),
    ]
    for _ in range(6):
        ide = rng.randint(0, 1)
        ident = rng.getrandbits(29)
        frames.append((ide, rng.randint(0, 1), ident, rng.randint(0, 15),
                       [rng.getrandbits(8) for _ in range(8)]))
    for n, fr in enumerate(frames):
        await xfer(dut, mon, n & 1, fr)
        assert await peek(dut, ERRCNT) == 0
        assert await peek(dut, 0x100 + ERRCNT) == 0
        assert await peek(dut, ERRCAP) == 0
        assert await peek(dut, 0x100 + ERRCAP) == 0
        assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_counter_decrements(dut):
    mon = await setup(dut)
    frame = (0, 0, 0x4D2 << 18, 1, D8)
    cases = [(5, 5, 4, 4), (1, 127, 0, 126), (0, 128, 0, 119), (100, 255, 99, 119), (0, 1, 0, 0),
             (96, 0, 95, 0)]
    for tec, rec, etec, erec in cases:
        await wr(dut, MODE, 1)
        await wr(dut, 0x100 + MODE, 1)
        await wr(dut, ERRCNT, tec)
        await wr(dut, 0x100 + ERRCNT, rec << 16)
        await wr(dut, MODE, 0)
        await wr(dut, 0x100 + MODE, 0)
        await wait_idle(dut, 0)
        await wait_idle(dut, 0x100)
        await wr(dut, INTF, 0x3FF)
        await wr(dut, 0x100 + INTF, 0x3FF)
        await xfer(dut, mon, 0, frame, strict=False)
        v = await peek(dut, ERRCNT)
        assert v == etec, f"TEC {v} exp {etec}"
        v = await peek(dut, 0x100 + ERRCNT)
        assert v == (erec << 16), f"REC {hex(v)} exp {erec}"
        f0 = await peek(dut, INTF)
        f1 = await peek(dut, 0x100 + INTF)
        e0 = 2 | (0x20 if (tec >= 96) != (etec >= 96) else 0)
        e1 = 1 | (0x40 if (rec >= 128) != (erec >= 128) else 0) | (0x20 if (rec >= 96) != (erec >= 96) else 0)
        assert f0 == e0, f"tx INTF {hex(f0)} exp {hex(e0)}"
        assert f1 == e1, f"rx INTF {hex(f1)} exp {hex(e1)}"


async def tb_send(dut, mon, st, tail, chans, low_exp=None, limit=600):
    c = [mon[0], mon[1]]
    await drive_bits(dut, st + tail)
    for ch in chans:
        await wait_idle(dut, ch * 0x100, limit)
    if low_exp is not None:
        for ch in chans:
            d = mon[ch] - c[ch]
            assert d == low_exp, f"ch{ch} dominant cycles {d} exp {low_exp}"


@cocotb.test()
async def test_rx_filter(dut):
    mon = await setup(dut)
    await wr(dut, MODE, 0)
    await wr(dut, 0x100 + MODE, 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 0x100)
    fa = (0, 0, 0x123 << 18, 2, D8)
    wa = 0x123 << 18
    fe = (1, 1, 0x1ABCDE55, 3, D8)
    we = (1 << 30) | (1 << 29) | 0x1ABCDE55
    fd = (1, 0, 0x0ABCDE54, 13, D8)
    full = 0x7FFFFFFF
    cases = [
        (wa, full, fa, True),
        (wa ^ (1 << 18), full, fa, False),
        (wa ^ (1 << 28), full, fa, False),
        (wa | (1 << 29), full, fa, False),
        (wa | (1 << 30), full, fa, False),
        (wa | 1, full, fa, False),
        (wa | 1, full ^ 1, fa, True),
        (we, full, fe, True),
        (we ^ 1, full, fe, False),
        (we ^ (1 << 17), full, fe, False),
        (we ^ (1 << 29), full, fe, False),
        (1 << 30, 1 << 30, fe, True),
        (1 << 30, 1 << 30, fa, False),
        (0, 1 << 29, fe, False),
        (0, 1 << 29, fd, True),
        (full, 0, fa, True),
        (0x0ABC0000, 0x1FFC0000, fd, True),
        (0x0AB80000, 0x1FFC0000, fd, False),
    ]
    for acode, amask, fr, acc in cases:
        await wr(dut, ACODE, acode)
        await wr(dut, AMASK, amask)
        await wr(dut, INTF, 0x3FF)
        await wr(dut, 0x100 + INTF, 0x3FF)
        await tb_send(dut, mon, frame_stuffed(*fr), [1] * 10, (0, 1), low_exp=9)
        f0 = await peek(dut, INTF)
        s0 = await peek(dut, STATUS)
        if acc:
            assert f0 == 1, f"filter {hex(acode)}/{hex(amask)}: INTF {hex(f0)}"
            assert (s0 & 0x7003) == 0x1001
            await check_rx(dut, 0, fr)
            await wr(dut, CMD, 4)
        else:
            assert f0 == 0, f"filter {hex(acode)}/{hex(amask)}: INTF {hex(f0)}"
            assert (s0 & 0x7003) == 0
            assert await peek(dut, RXID) == 0
        assert await peek(dut, 0x100 + INTF) == 1
        await check_rx(dut, 0x100, fr)
        await wr(dut, 0x100 + CMD, 4)
        assert ((await rd(dut, 0x100 + STATUS)) & 0x7003) == 0
    # reserved / SRR bits are accepted at any value
    await wr(dut, AMASK, 0)
    odd = [((1, 0, 0x15A5A5A5, 5, D8), 0, 1, 1), ((1, 1, 0x0A5A5A5A, 2, D8), 0, 0, 1),
           ((0, 0, 0x6B3 << 18, 7, D8), 1, 0, 1), ((1, 0, 0x00000001, 9, D8), 1, 1, 0)]
    for fr, srr, r1, r0 in odd:
        st = frame_stuffed(fr[0], fr[1], fr[2], fr[3], fr[4], 0, srr, r1, r0)
        await tb_send(dut, mon, st, [1] * 10, (0, 1), low_exp=9)
        for b in (0, 0x100):
            await check_rx(dut, b, fr)
            await wr(dut, b + CMD, 4)
    assert await peek(dut, ERRCNT) == 0
    assert await peek(dut, 0x100 + ERRCNT) == 0
    assert await peek(dut, ERRCAP) == 0


@cocotb.test()
async def test_fifo(dut):
    mon = await setup(dut)
    await wr(dut, MODE, 0)
    await wait_idle(dut, 0)
    rng = random.Random(21)
    frames = []
    for n in range(7):
        frames.append((n & 1, 1 if n == 2 else 0, rng.getrandbits(29), rng.randint(0, 8),
                       [rng.getrandbits(8) for _ in range(8)]))
    for n in range(4):
        await wr(dut, INTF, 0x3FF)
        await tb_send(dut, mon, frame_stuffed(*frames[n]), [1] * 10, (0,), low_exp=9)
        s = await peek(dut, STATUS)
        e = ((n + 1) << 12) | 1 | (2 if n == 3 else 0)
        assert (s & 0x7003) == e, f"status {hex(s)} after {n + 1} frames"
        assert await peek(dut, INTF) == 1
        await check_rx(dut, 0, frames[0])
    await wr(dut, INTF, 0x3FF)
    await tb_send(dut, mon, frame_stuffed(*frames[4]), [1] * 10, (0,), low_exp=9)
    f = await peek(dut, INTF)
    assert f == 0x8, f"overrun INTF {hex(f)}"
    assert ((await peek(dut, STATUS)) & 0x7003) == 0x4003
    for n in range(4):
        await check_rx(dut, 0, frames[n])
        await wr(dut, CMD, 4)
        s = await rd(dut, STATUS)
        lvl = 3 - n
        e = (lvl << 12) | (1 if lvl else 0)
        assert (s & 0x7003) == e, f"status {hex(s)} after release"
    for off in (RXID, RXDLC, RXD0, RXD1):
        assert await peek(dut, off) == 0
    await wr(dut, CMD, 4)
    assert ((await rd(dut, STATUS)) & 0x7003) == 0
    await wr(dut, INTF, 0x3FF)
    for n in (5, 6):
        await tb_send(dut, mon, frame_stuffed(*frames[n]), [1] * 10, (0,), low_exp=9)
    assert ((await peek(dut, STATUS)) & 0x7003) == 0x2001
    await check_rx(dut, 0, frames[5])
    # reset mode keeps the FIFO; RXREL works there
    await wr(dut, MODE, 1)
    s = await rd(dut, STATUS)
    assert (s & 0xFFFFFF7F) == 0x2001, f"status in reset mode {hex(s)}"
    await check_rx(dut, 0, frames[5])
    await wr(dut, CMD, 4)
    assert ((await rd(dut, STATUS)) & 0x7003) == 0x1001
    await check_rx(dut, 0, frames[6])
    assert await peek(dut, INTF) == 1
    assert await peek(dut, ERRCNT) == 0
    assert mon[1] == 0


@cocotb.test()
async def test_rx_errors(dut):
    mon = await setup(dut)
    await wr(dut, MODE, 0)
    await wait_idle(dut, 0)
    fr = (0, 0, 0x123 << 18, 2, D8)
    good = frame_stuffed(*fr)
    bad = frame_stuffed(fr[0], fr[1], fr[2], fr[3], fr[4], 1)
    # (bits, acked, rec_inc, errcap, intf, low, stored)
    cases = [
        ([0] * 6, False, 1, 2, 0x4, 54, False),
        (bad + [1, 1, 1], False, 1, 5, 0x4, 54, False),
        (good + [0], False, 1, 3, 0x4, 54, False),
        (good + [1, 1, 0], True, 1, 3, 0x4, 63, False),
        (good + [1, 1, 1, 1, 1, 0], True, 1, 3, 0x4, 63, False),
        (good + [1, 1, 1] + [1] * 5 + [0], True, 1, 3, 0x4, 63, False),
        (good + [1, 1, 1] + [1] * 6 + [0], True, 0, None, 0x201, 63, True),
        (good + [1, 1, 1] + [1] * 7 + [0], True, 0, None, 0x201, 63, True),
        (good + [1, 1, 1] + [1] * 8 + [0], True, 0, None, 0x201, 63, True),
        (good + [1, 1, 1] + [1] * 9 + [0], True, 1, 2, 0x5, 63, True),
        ([0] * 12, False, 1, 2, 0x4, 54, False),
        ([0] * 13, False, 9, 2, 0x4, 54, False),
        ([0] * 19, False, 9, 2, 0x4, 54, False),
        ([0] * 20, False, 17, 2, 0x4, 54, False),
        ([0] * 28, False, 25, 2, 0x4, 54, False),
        (good + [1] * 10, True, 0, None, 0x1, 9, True),
    ]
    rec = 0
    cap = 0
    for n, (bits, acked, inc, ecap, intf, low, stored) in enumerate(cases):
        await wr(dut, INTF, 0x3FF)
        await tb_send(dut, mon, bits, [], (0,), low_exp=low)
        if acked and rec > 0:
            rec -= 1
        rec += inc
        if ecap is not None:
            cap = ecap
        v = await peek(dut, ERRCNT)
        assert v == (rec << 16), f"case {n}: ERRCNT {hex(v)} exp REC {rec}"
        v = await peek(dut, ERRCAP)
        assert v == cap, f"case {n}: ERRCAP {hex(v)} exp {hex(cap)}"
        v = await peek(dut, INTF)
        assert v == intf, f"case {n}: INTF {hex(v)} exp {hex(intf)}"
        s = await peek(dut, STATUS)
        if stored:
            assert (s & 0x7003) == 0x1001, f"case {n}: status {hex(s)}"
            await check_rx(dut, 0, fr)
            await wr(dut, CMD, 4)
        else:
            assert (s & 0x7003) == 0, f"case {n}: status {hex(s)}"
        assert (s & 0x73F) == (s & 0x1), f"case {n}: status {hex(s)}"
    assert mon[1] == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_sync_edges(dut):
    await setup(dut)
    table = {
        0: {7: 23, 8: 23, 9: 24, 10: 25, 11: 25, 12: 25, 13: 25, 14: 25, 15: 25},
        1: {7: 22, 8: 23, 9: 24, 10: 25, 11: 26, 12: 26, 13: 26, 14: 26},
        3: {7: 22, 8: 23, 9: 24, 10: 25, 11: 26, 12: 27, 13: 28, 14: 28, 15: 28},
    }
    pin = dut.can0_tx_o
    count = 0
    for sjw, cases in table.items():
        await wr(dut, MODE, 1)
        await wr(dut, BTR, 0x00011300 | (sjw << 20))
        await wr(dut, MODE, 0)
        for b, s3 in cases.items():
            await wait_idle(dut, 0)
            await fall(dut, 3)
            n = now()
            dut.can_rx_i.value = 0
            await fall(dut, 9)
            dut.can_rx_i.value = 1
            await fall(dut, b)
            dut.can_rx_i.value = 0
            idx = None
            for _ in range(140):
                await FallingEdge(dut.PCLK)
                if int(pin.value) == 0:
                    idx = now() - n
                    break
            dut.can_rx_i.value = 1
            assert idx is not None, f"sjw {sjw} gap {b}: no error flag"
            assert idx == s3 + 50, f"sjw {sjw} gap {b}: error flag at {idx}, exp {s3 + 50}"
            count += 1
            await fall(dut, 60)
        await wait_idle(dut, 0)
    v = await peek(dut, ERRCNT)
    assert v == (count << 16), f"ERRCNT {hex(v)}"
    assert await peek(dut, ERRCAP) == 2


@cocotb.test()
async def test_tx_arbitration_lost_vs_bus(dut):
    mon = await setup(dut)
    pin = dut.can0_tx_o
    await wr(dut, MODE, 0)
    await wait_idle(dut, 0)
    cases = [
        ((0, 0, 0x400 << 18, 1, D8), 1),
        ((0, 0, 0x020 << 18, 1, D8), 6),
        ((0, 0, 0x001 << 18, 0, D8), 11),
        ((0, 1, 0x2AA << 18, 2, D8), 12),
        ((1, 0, 0x0AAAAAAA, 1, D8), 12),
        ((1, 0, 0x0AAAAAAA, 1, D8), 13),
        ((1, 0, (0x2AA << 18) | 0x20000, 0, D8), 14),
        ((1, 0, (0x155 << 18) | 0x15555, 0, D8), 31),
        ((1, 1, 0x00000000, 3, D8), 32),
    ]
    rec = 0
    for fr, raw_idx in cases:
        pos = raw_idx - 1
        k, b = find_slot(fr, raw_idx)
        assert b == 1
        st = frame_stuffed(*fr)
        await load_tx(dut, 0, *fr)
        await wr(dut, INTF, 0x3FF)
        c0 = mon[0]
        p = await tx_start(dut, 0, pin)
        await drive_at(dut, p + 9 * k, 9)
        s = await peek(dut, STATUS)
        assert (s & (PEND | ABTP | ACT | ROLE)) == PEND, f"pos {pos}: status {hex(s)}"
        assert ((s >> 16) & 0xF) == 3
        v = await rd(dut, INTF)
        assert v == 0x10, f"pos {pos}: INTF {hex(v)}"
        v = await rd(dut, ALC)
        assert v == (0x80 | pos), f"ALC {hex(v)} exp pos {pos}"
        assert await rd(dut, ERRCNT) == (rec << 16)
        await wr(dut, CMD, 2)
        s = await rd(dut, STATUS)
        assert (s & (PEND | ABTP | ACT | ROLE)) == 0
        assert await rd(dut, INTF) == 0x110
        assert await peek(dut, ALC) == (0x80 | pos)
        assert await rd_xfer(dut, ALC) == (0x80 | pos)
        assert await rd(dut, ALC) == pos
        assert await peek(dut, ALC) == pos
        await wait_idle(dut, 0, 600)
        rec += 1
        v = await peek(dut, INTF)
        assert v == 0x114, f"pos {pos}: final INTF {hex(v)}"
        assert await peek(dut, ERRCNT) == (rec << 16)
        assert await peek(dut, ERRCAP) == 2
        d = mon[0] - c0
        e = 9 * zeros(st[:k]) + 54
        assert d == e, f"pos {pos}: dominant cycles {d} exp {e}"
        await fall(dut, 120)
        assert mon[0] - c0 == e, "aborted frame must not be retransmitted"
    assert mon[1] == 0


@cocotb.test()
async def test_tx_errors_injected(dut):
    mon = await setup(dut)
    pin = dut.can0_tx_o
    await wr(dut, MODE, 0)
    await wait_idle(dut, 0)
    tec = 0

    # stuff error on a recessive stuff bit in the arbitration field: no TEC change
    fr = (0, 0, 0, 0, D8)
    m = frame_map(*fr)
    assert m[5][1] and m[5][0] == 1
    st = [x[0] for x in m]
    await load_tx(dut, 0, *fr)
    c0 = mon[0]
    p = await tx_start(dut, 0, pin)
    await drive_at(dut, p + 9 * 5, 9)
    s = await peek(dut, STATUS)
    assert (s & (PEND | ABTP | ACT | ROLE)) == (PEND | ROLE), f"status {hex(s)}"
    assert await rd(dut, ERRCAP) == 0xA
    assert await rd(dut, ERRCNT) == 0
    assert await rd(dut, INTF) == 0x4
    await wr(dut, CMD, 2)
    assert await rd(dut, INTF) == 0x104
    await wait_idle(dut, 0, 600)
    assert await peek(dut, INTF) == 0x104
    assert await peek(dut, ERRCNT) == 0
    assert mon[0] - c0 == 9 * zeros(st[:5]) + 54

    # bit errors: data field, CRC delimiter
    fr = (0, 0, 0x2AA << 18, 2, [0xFF, 0x00, 0, 0, 0, 0, 0, 0])
    st = frame_stuffed(*fr)
    nb = len(st)
    kd, b = find_slot(fr, 20)
    assert b == 1
    await load_tx(dut, 0, *fr)
    for k in (kd, nb):
        await wr(dut, INTF, 0x3FF)
        c0 = mon[0]
        p = await tx_start(dut, 0, pin)
        await drive_at(dut, p + 9 * k, 9)
        tec += 8
        s = await peek(dut, STATUS)
        assert (s & (PEND | ABTP | ACT | ROLE)) == (PEND | ROLE), f"status {hex(s)}"
        assert await rd(dut, ERRCAP) == 0x9
        assert await rd(dut, ERRCNT) == tec
        assert await rd(dut, INTF) == 0x4
        await wr(dut, CMD, 2)
        await wait_idle(dut, 0, 600)
        assert await peek(dut, INTF) == 0x104
        assert await peek(dut, ERRCNT) == tec
        assert mon[0] - c0 == 9 * zeros(st[:k]) + 54

    # ACK from the bus: success
    await wr(dut, INTF, 0x3FF)
    c0 = mon[0]
    p = await tx_start(dut, 0, pin)
    await drive_at(dut, p + 9 * (nb + 1), 9)
    await wait_status(dut, 0, PEND, 0, 200)
    await wait_idle(dut, 0, 100)
    tec -= 1
    assert await peek(dut, INTF) == 0x2
    assert await peek(dut, ERRCNT) == tec
    assert await peek(dut, ERRCAP) == 0x9
    assert ((await peek(dut, STATUS)) & 0x7003) == 0
    assert mon[0] - c0 == 9 * zeros(st)

    # ACK then dominant ACK delimiter
    await wr(dut, INTF, 0x3FF)
    c0 = mon[0]
    p = await tx_start(dut, 0, pin)
    await drive_at(dut, p + 9 * (nb + 1), 18)
    tec += 8
    s = await peek(dut, STATUS)
    assert (s & (PEND | ABTP | ACT | ROLE)) == (PEND | ROLE), f"status {hex(s)}"
    assert await rd(dut, ERRCNT) == tec
    assert await rd(dut, INTF) == 0x4
    await wr(dut, CMD, 2)
    await wait_idle(dut, 0, 600)
    assert await peek(dut, INTF) == 0x104
    assert await peek(dut, ERRCAP) == 0x9
    assert mon[0] - c0 == 9 * zeros(st) + 54

    # ACK then dominant EOF bit 4
    await wr(dut, INTF, 0x3FF)
    c0 = mon[0]
    p = await tx_start(dut, 0, pin)
    sa = p + 9 * (nb + 1)
    await drive_at(dut, sa, 9)
    await drive_at(dut, sa + 46, 9)
    tec += 8
    s = await peek(dut, STATUS)
    assert (s & (PEND | ABTP | ACT | ROLE)) == (PEND | ROLE), f"status {hex(s)}"
    assert await rd(dut, ERRCNT) == tec
    assert await rd(dut, INTF) == 0x4
    await wr(dut, CMD, 2)
    await wait_idle(dut, 0, 600)
    assert await peek(dut, INTF) == 0x104
    assert await peek(dut, ERRCAP) == 0x9
    assert await peek(dut, ERRCNT) == tec
    assert mon[0] - c0 == 9 * zeros(st) + 54

    # success, then dominant first intermission bit: overload frame
    await wr(dut, INTF, 0x3FF)
    c0 = mon[0]
    p = await tx_start(dut, 0, pin)
    sa = p + 9 * (nb + 1)
    await drive_at(dut, sa, 9)
    await drive_at(dut, sa + 82, 9)
    await fall(dut, 12)
    s = await rd(dut, STATUS)
    assert ((s >> 16) & 0xF) == 11, f"expected overload flag, status {hex(s)}"
    await wait_idle(dut, 0, 600)
    tec -= 1
    assert await peek(dut, INTF) == 0x202
    assert await peek(dut, ERRCNT) == tec
    assert await peek(dut, ERRCAP) == 0x9
    assert mon[0] - c0 == 9 * zeros(st) + 54
    assert mon[1] == 0
    assert await peek(dut, ALC) == 0


@cocotb.test()
async def test_abort_and_request_rules(dut):
    mon = await setup(dut)
    pin = dut.can0_tx_o
    fr = (0, 0, 0x3A5 << 18, 3, D8)
    tid = fr[2]
    await load_tx(dut, 0, *fr)
    d0 = D8[0] | (D8[1] << 8) | (D8[2] << 16) | (D8[3] << 24)
    d1 = D8[4] | (D8[5] << 8) | (D8[6] << 16) | (D8[7] << 24)
    # TXREQ ignored in reset mode
    await wr(dut, CMD, 1)
    assert await rd(dut, STATUS) == 0x80
    await wr(dut, MODE, 0)
    await wr(dut, CMD, 1)
    assert await rd(dut, STATUS) == 0x84
    # buffer lock
    await wr(dut, TXID, 0x7FFFFFFF)
    await wr(dut, TXDLC, 0xF)
    await wr(dut, TXD0, 0)
    await wr(dut, TXD1, 0)
    assert await rd(dut, TXID) == tid
    assert await rd(dut, TXDLC) == 3
    assert await rd(dut, TXD0) == d0
    assert await rd(dut, TXD1) == d1
    await wr(dut, CMD, 2)
    assert await rd(dut, STATUS) == 0x80
    assert await rd(dut, INTF) == 0x100
    await wr(dut, INTF, 0x100)
    assert await rd(dut, INTF) == 0
    await wr(dut, CMD, 2)
    assert await rd(dut, INTF) == 0
    assert await rd(dut, STATUS) == 0x80
    await wr(dut, CMD, 3)
    assert await rd(dut, STATUS) == 0x84
    assert await rd(dut, INTF) == 0
    await wr(dut, CMD, 3)
    assert await rd(dut, STATUS) == 0x80
    assert await rd(dut, INTF) == 0x100
    await wr(dut, INTF, 0x3FF)
    # unlocked again
    await wr(dut, TXDLC, 0xF)
    assert await rd(dut, TXDLC) == 0xF
    await wr(dut, TXDLC, 3)
    await wait_idle(dut, 0, 200)
    assert mon[0] == 0
    # abort during an attempt that fails (no ACK)
    await wr(dut, CMD, 1)
    await wait_status(dut, 0, ACT, ACT, 80)
    await wr(dut, CMD, 2)
    s = await rd(dut, STATUS)
    assert (s & (PEND | ABTP | ACT | ROLE)) == (PEND | ABTP | ACT | ROLE), f"status {hex(s)}"
    assert await rd(dut, INTF) == 0
    await wr(dut, TXDLC, 0xF)
    assert await rd(dut, TXDLC) == 3
    await wait_status(dut, 0, PEND, 0, 1500)
    s = await rd(dut, STATUS)
    assert (s & (PEND | ABTP | ACT)) == 0
    assert await rd(dut, INTF) == 0x104
    assert await rd(dut, ERRCNT) == 8
    await wait_idle(dut, 0, 600)
    c0 = mon[0]
    await fall(dut, 300)
    assert mon[0] == c0, "aborted frame was retransmitted"
    assert await rd(dut, INTF) == 0x104
    await wr(dut, INTF, 0x3FF)
    # entering reset mode in the middle of a frame
    await tx_start(dut, 0, pin)
    await fall(dut, 40)
    await wr(dut, MODE, 1)
    assert int(pin.value) == 1
    s = await rd(dut, STATUS)
    assert (s & 0xFFFFFF7F) == 0, f"status {hex(s)}"
    assert await rd(dut, INTF) == 0
    assert await rd(dut, ERRCNT) == 8
    c0 = mon[0]
    await wr(dut, MODE, 0)
    await wait_idle(dut, 0, 300)
    await fall(dut, 200)
    assert mon[0] == c0
    assert await rd(dut, INTF) == 0
    assert ((await rd(dut, STATUS)) & 0x73F) == 0
    # loopback: abort during an attempt that succeeds
    await wr(dut, MODE, 1)
    await wr(dut, MODE, 4)
    await wait_idle(dut, 0, 300)
    await wr(dut, CMD, 1)
    await wait_status(dut, 0, ACT, ACT, 80)
    await wr(dut, CMD, 2)
    s = await rd(dut, STATUS)
    assert (s & (PEND | ABTP | ACT)) == (PEND | ABTP | ACT)
    await wait_status(dut, 0, PEND, 0, 1500)
    s = await rd(dut, STATUS)
    assert (s & (PEND | ABTP | ACT)) == 0
    assert await rd(dut, INTF) == 0x3
    assert await rd(dut, ERRCNT) == 7
    await check_rx(dut, 0, fr)
    await fall(dut, 100)
    assert await rd(dut, INTF) == 0x3
    assert mon[0] == c0
    assert mon[1] == 0


@cocotb.test()
async def test_listen_only_single(dut):
    mon = await setup(dut)
    fr = (1, 0, 0x0C0FFEE1, 4, D8)
    await wr(dut, ERRCNT, 5 << 16)
    await wr(dut, MODE, 2)
    assert await rd(dut, MODE) == 2
    await wait_idle(dut, 0)
    await tb_send(dut, mon, frame_stuffed(*fr), [1] * 10, (0,), low_exp=0)
    assert await peek(dut, INTF) == 1
    assert await peek(dut, ERRCNT) == (5 << 16)
    await check_rx(dut, 0, fr)
    await wr(dut, INTF, 0x3FF)
    await tb_send(dut, mon, [0] * 6, [], (0,), low_exp=0)
    assert await peek(dut, INTF) == 4
    assert await peek(dut, ERRCAP) == 2
    assert await peek(dut, ERRCNT) == (5 << 16)
    await wr(dut, INTF, 0x3FF)
    await load_tx(dut, 0, 0, 0, 0x111 << 18, 1, D8)
    await wr(dut, CMD, 1)
    s = await rd(dut, STATUS)
    assert (s & (PEND | ACT | ROLE)) == PEND
    await fall(dut, 300)
    s = await rd(dut, STATUS)
    assert (s & (PEND | ACT | ROLE | IDLE)) == (PEND | IDLE), f"status {hex(s)}"
    assert mon[0] == 0 and mon[1] == 0
    await wr(dut, CMD, 2)
    assert ((await rd(dut, STATUS)) & PEND) == 0
    assert await rd(dut, INTF) == 0x100
    assert await rd(dut, ERRCNT) == (5 << 16)


@cocotb.test()
async def test_listen_only_no_ack(dut):
    mon = await setup(dut)
    fr = (0, 0, 0x64B << 18, 2, D8)
    await wr(dut, 0x100 + MODE, 2)
    await wr(dut, MODE, 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 0x100)
    await load_tx(dut, 0, *fr)
    await wr(dut, CMD, 1)
    await wait_status(dut, 0, ACT, ACT, 80)
    await wr(dut, CMD, 2)
    assert ((await rd(dut, STATUS)) & (PEND | ABTP | ACT)) == (PEND | ABTP | ACT)
    await wait_status(dut, 0, PEND, 0, 1500)
    await wait_idle(dut, 0, 600)
    await wait_idle(dut, 0x100, 600)
    assert await peek(dut, ERRCNT) == 8
    assert await peek(dut, ERRCAP) == 0xC
    assert await peek(dut, INTF) == 0x104
    assert await peek(dut, 0x100 + ERRCAP) == 3
    assert await peek(dut, 0x100 + ERRCNT) == 0
    assert await peek(dut, 0x100 + INTF) == 4
    assert ((await peek(dut, 0x100 + STATUS)) & 0x7003) == 0
    assert mon[1] == 0
    assert mon[0] == 9 * zeros(frame_stuffed(*fr)) + 54


@cocotb.test()
async def test_bus_off_and_recovery(dut):
    mon = await setup(dut)
    # exact recovery timing with a 4-cycle bit
    await wr(dut, BTR, 0)
    await wr(dut, ERRCNT, 300 | (77 << 16))
    await fall(dut, 2)
    await wr(dut, INTF, 0x3FF)
    await wr(dut, MODE, 0)
    w = now()
    assert await rd(dut, STATUS) == 0x780
    await wr(dut, CMD, 1)
    assert await rd(dut, STATUS) == 0x780
    cnt = 300 | (77 << 16)
    await fall(dut, w + 42 - now())
    assert await rd(dut, ERRCNT) == cnt
    await FallingEdge(dut.PCLK)
    assert await rd(dut, ERRCNT) == cnt | (1 << 24)
    await fall(dut, w + 44 * 64 - 2 - now())
    assert await rd(dut, ERRCNT) == cnt | (63 << 24)
    await FallingEdge(dut.PCLK)
    assert await rd(dut, ERRCNT) == cnt | (64 << 24)
    assert await rd(dut, STATUS) == 0x780
    await fall(dut, w + 5630 - now())
    v = await rd(dut, ERRCNT)
    assert v == cnt | (127 << 24), f"ERRCNT {hex(v)}"
    assert await rd(dut, STATUS) == 0x780
    assert await rd(dut, INTF) == 0
    await FallingEdge(dut.PCLK)
    v = await rd(dut, ERRCNT)
    assert v == 0, f"ERRCNT after recovery {hex(v)}"
    assert await rd(dut, STATUS) == 0x100C0
    assert await rd(dut, INTF) == 0
    await FallingEdge(dut.PCLK)
    assert await rd(dut, INTF) == 0xE0
    assert mon[0] == 0

    # channel 1: reset mode during recovery, dominant bit during recovery
    b = 0x100
    await wr(dut, MODE, 1)  # FIX: ch0 is IDLE on the shared bus and would answer the dominant pulse with an error flag; take it off the bus
    await wr(dut, b + ERRCNT, 256)
    await wr(dut, b + MODE, 0)
    w = now()
    await fall(dut, w + 250 - now())
    assert await rd(dut, b + ERRCNT) == 256 | (2 << 24)
    await wr(dut, b + MODE, 1)
    assert await rd(dut, b + ERRCNT) == 256
    assert await rd(dut, b + STATUS) == 0x780
    await wr(dut, b + MODE, 0)
    w = now()
    await fall(dut, 50)
    n = now()
    dut.can_rx_i.value = 0
    await fall(dut, 9)
    dut.can_rx_i.value = 1
    await fall(dut, n + 107 - now())
    assert await rd(dut, b + ERRCNT) == 256
    await FallingEdge(dut.PCLK)
    assert await rd(dut, b + ERRCNT) == 256 | (1 << 24)
    await wr(dut, b + MODE, 1)
    await wr(dut, b + ERRCNT, 0)

    # channel 0: becoming bus off through a bit error
    fr = (0, 0, 0x31C << 18, 1, D8)
    st = frame_stuffed(*fr)
    nb = len(st)
    await wr(dut, MODE, 1)
    await wr(dut, BTR, 0x00011300)
    await wr(dut, ERRCNT, 250)
    await fall(dut, 2)
    await wr(dut, INTF, 0x3FF)
    await wr(dut, MODE, 0)
    await wait_idle(dut, 0)
    await load_tx(dut, 0, *fr)
    c0 = mon[0]
    p = await tx_start(dut, 0, dut.can0_tx_o)
    await fall(dut, 20)
    s = await rd(dut, STATUS)
    assert (s & 0x73C) == (PEND | ACT | ROLE | EW | EP), f"status {hex(s)}"
    await drive_at(dut, p + 9 * nb, 9)
    await fall(dut, 2)
    s = await rd(dut, STATUS)
    assert (s & 0xF077F) == (EW | EP | BO), f"status after bus off {hex(s)}"
    v = await rd(dut, ERRCNT)
    assert v == 258, f"ERRCNT {hex(v)}"
    assert await rd(dut, ERRCAP) == 0x9
    v = await rd(dut, INTF)
    assert v == 0x84, f"INTF {hex(v)}"
    await wr(dut, CMD, 1)
    assert ((await rd(dut, STATUS)) & PEND) == 0
    await fall(dut, 150)
    assert mon[0] - c0 == 9 * zeros(st), "no error flag when going bus off"
    v = await rd(dut, ERRCNT)
    assert (v & 0xFFFFFF) == 258 and (v >> 24) >= 1
    assert await rd(dut, INTF) == 0x84
    await wr(dut, MODE, 1)
    v = await rd(dut, ERRCNT)
    assert v == 258
    assert mon[1] == 0


@cocotb.test()
async def test_requested_overload(dut):
    mon = await setup(dut)
    await wr(dut, MODE, 0x8)
    assert await rd(dut, MODE) == 0x8
    await wait_idle(dut, 0)
    rng = random.Random(33)
    frames = [(n & 1, 0, rng.getrandbits(29), rng.randint(0, 4),
               [rng.getrandbits(8) for _ in range(8)]) for n in range(6)]
    for n in range(3):
        await tb_send(dut, mon, frame_stuffed(*frames[n]), [1] * 10, (0,), low_exp=9)
    assert await peek(dut, INTF) == 1
    await wr(dut, INTF, 0x3FF)
    await tb_send(dut, mon, frame_stuffed(*frames[3]), [1] * 10, (0,), low_exp=9 + 108)
    assert await peek(dut, INTF) == 0x201
    assert ((await peek(dut, STATUS)) & 0x7003) == 0x4003
    await wr(dut, INTF, 0x3FF)
    await tb_send(dut, mon, frame_stuffed(*frames[4]), [1] * 10, (0,), low_exp=9 + 108)
    assert await peek(dut, INTF) == 0x208
    assert ((await peek(dut, STATUS)) & 0x7003) == 0x4003
    await check_rx(dut, 0, frames[0])
    await wr(dut, CMD, 4)
    assert ((await rd(dut, STATUS)) & 0x7003) == 0x3001
    await wr(dut, INTF, 0x3FF)
    await tb_send(dut, mon, frame_stuffed(*frames[5]), [1] * 10, (0,), low_exp=9 + 108)
    assert await peek(dut, INTF) == 0x201
    for n in (1, 2, 3, 5):
        await check_rx(dut, 0, frames[n])
        await wr(dut, CMD, 4)
    assert ((await rd(dut, STATUS)) & 0x7003) == 0
    await wr(dut, INTF, 0x3FF)
    await tb_send(dut, mon, frame_stuffed(*frames[0]), [1] * 10, (0,), low_exp=9)
    assert await peek(dut, INTF) == 1
    assert await peek(dut, ERRCNT) == 0
    assert await peek(dut, ERRCAP) == 0
    assert mon[1] == 0


@cocotb.test()
async def test_two_channel_arbitration(dut):
    mon = await setup(dut)
    await wr(dut, MODE, 0)
    await wr(dut, 0x100 + MODE, 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 0x100)
    lead = (0, 0, 0x7F0 << 18, 0, D8)
    lead_st = frame_stuffed(*lead)
    # (channel-0 frame, channel-1 frame, loser channel, ALC position)
    cases = [
        ((0, 0, 0x001 << 18, 1, D8), (0, 0, 0x003 << 18, 2, D8), 1, 9),
        ((0, 1, 0x155 << 18, 0, D8), (0, 0, 0x155 << 18, 1, D8), 0, 11),
        ((1, 0, 0x155 << 18, 1, D8), (0, 0, 0x155 << 18, 1, D8), 0, 11),
        ((0, 1, 0x155 << 18, 1, D8), (1, 0, 0x155 << 18, 1, D8), 1, 12),
        ((1, 0, (0x155 << 18) | 0x00010, 2, D8), (1, 0, (0x155 << 18) | 0x00000, 2, D8), 0, 26),
        ((1, 0, 0x0F0F0F0F, 1, D8), (1, 1, 0x0F0F0F0F, 1, D8), 1, 31),
    ]
    for f0, f1, loser, pos in cases:
        fr = (f0, f1)
        await load_tx(dut, 0, *f0)
        await load_tx(dut, 0x100, *f1)
        await wr(dut, INTF, 0x3FF)
        await wr(dut, 0x100 + INTF, 0x3FF)
        # start a bus frame, request both transmissions while it is running
        await drive_bits(dut, lead_st[:20])
        dut.can_rx_i.value = lead_st[20]
        await wr_seq(dut, [(CMD, 1), (0x100 + CMD, 1)])
        await fall(dut, 6)
        await drive_bits(dut, lead_st[21:] + [1] * 10)
        await wait_status(dut, 0, PEND | IDLE, IDLE, 4000)
        await wait_status(dut, 0x100, PEND | IDLE, IDLE, 4000)
        lb, wb = loser * 0x100, (1 - loser) * 0x100
        v = await peek(dut, lb + INTF)
        assert v == 0x13, f"loser INTF {hex(v)}"
        v = await peek(dut, wb + INTF)
        assert v == 0x03, f"winner INTF {hex(v)}"
        v = await peek(dut, lb + ALC)
        assert v == (0x80 | pos), f"loser ALC {hex(v)} exp pos {pos}"
        for ch in (0, 1):
            b = ch * 0x100
            assert ((await peek(dut, b + STATUS)) & 0x7003) == 0x2001
            await check_rx(dut, b, lead)
            await wr(dut, b + CMD, 4)
            await check_rx(dut, b, fr[1 - ch])
            await wr(dut, b + CMD, 4)
            assert ((await rd(dut, b + STATUS)) & 0x7003) == 0
            assert await peek(dut, b + ERRCNT) == 0
            assert await peek(dut, b + ERRCAP) == 0
        assert await rd_xfer(dut, lb + ALC) == (0x80 | pos)
        assert await peek(dut, lb + ALC) == pos
        await fall(dut, 30)
