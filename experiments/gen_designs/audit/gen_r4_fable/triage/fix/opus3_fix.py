import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
G = {}

MODE = 0x00
CMD = 0x04
STATUS = 0x08
BTR = 0x0C
ERRCNT = 0x10
ALC = 0x14
INTF = 0x18
INTE = 0x1C
ACODE = 0x20
AMASK = 0x24
TXID = 0x28
TXDLC = 0x2C
TXD0 = 0x30
TXD1 = 0x34
RXID = 0x38
RXDLC = 0x3C
RXD0 = 0x40
RXD1 = 0x44
ERRCAP = 0x48
GINT = 0x200
VERSION = 0x204
VERSION_VAL = 0x43414E32


def A(ch, off):
    return 0x100 * ch + off


def sig(h):
    try:
        return int(h.value)
    except Exception:
        return -1


def fst(v):
    return (v >> 16) & 0xF


class Mon:
    def __init__(self, dut):
        self.dut = dut
        self.n = 0
        self.p0 = [1]
        self.p1 = [1]
        self.rd = [0]
        self.irq = [0]

    async def run(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.PCLK)
            self.n += 1
            await ReadOnly()
            self.p0.append(sig(dut.can0_tx_o))
            self.p1.append(sig(dut.can1_tx_o))
            self.rd.append(sig(dut.PRDATA))
            self.irq.append(sig(dut.IRQ))


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    dut.PRESETn.value = 0
    mon = Mon(dut)
    G["mon"] = mon
    cocotb.start_soon(mon.run())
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
    return G["mon"].n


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


async def rd(dut, ch, off):
    return await apb_read(dut, A(ch, off))


async def wr(dut, ch, off, v):
    return await apb_write(dut, A(ch, off), v)


async def setmode(dut, ch, v):
    return await apb_write(dut, A(ch, MODE), v)


async def peek_now(dut, addr):
    dut.PADDR.value = addr
    await ReadOnly()
    return int(dut.PRDATA.value)


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    return await peek_now(dut, addr)


async def until_edge(dut, n):
    await FallingEdge(dut.PCLK)
    while G["mon"].n < n:
        await FallingEdge(dut.PCLK)


async def poll(dut, addr, pred, limit, step=12, msg=""):
    v = 0
    for _ in range(limit // (step + 3) + 2):
        v = await apb_read(dut, addr)
        if pred(v):
            return v
        await ClockCycles(dut.PCLK, step)
    assert False, f"timeout waiting for {msg}: last {v:#x}"


async def wait_txact_start(dut, ch, fresh, limit=5000):
    prev = 0 if fresh else 1
    for _ in range(limit):
        v = await rd(dut, ch, STATUS)
        cur = (v >> 4) & 1
        if cur and not prev:
            return
        prev = cur
    assert False, "TXACT never rose"


async def drive(dut, bits, period=9):
    await FallingEdge(dut.PCLK)
    e0 = G["mon"].n + 1
    for b in bits:
        dut.can_rx_i.value = b
        await ClockCycles(dut.PCLK, period)
        await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    return e0


# ---------------- frame model ----------------

def bits_of(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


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
    last = -1
    cnt = 0
    flag = False
    for x in raw:
        out.append(x)
        flag = False
        if x == last:
            cnt += 1
        else:
            last = x
            cnt = 1
        if cnt == 5:
            s = 1 - x
            out.append(s)
            last = s
            cnt = 1
            flag = True
    return out, flag


def raw_frame(f):
    ide, rtr, ident, dlc, d0, d1 = f
    data = d0 | (d1 << 32)
    b = [0] + bits_of((ident >> 18) & 0x7FF, 11)
    if ide:
        b += [1, 1] + bits_of(ident & 0x3FFFF, 18) + [rtr, 0, 0]
    else:
        b += [rtr, 0, 0]
    b += bits_of(dlc, 4)
    if not rtr:
        for k in range(min(dlc, 8)):
            b += bits_of((data >> (8 * k)) & 0xFF, 8)
    return b


def stuffed_frame(f, crc_xor=0):
    b = raw_frame(f)
    c = crc15(b) ^ crc_xor
    return stuff(b + bits_of(c, 15))


def txid_of(f):
    return (f[0] << 30) | (f[1] << 29) | (f[2] & 0x1FFFFFFF)


def exp_rx(f):
    ide, rtr, ident, dlc, d0, d1 = f
    idv = ident & (0x1FFFFFFF if ide else 0x1FFC0000)
    rid = (ide << 30) | (rtr << 29) | idv
    nb = 0 if rtr else min(dlc, 8)
    data = (d0 | (d1 << 32)) & ((1 << (8 * nb)) - 1)
    return [rid, dlc, data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF]


def find_trailing_stuff_frame(seed):
    rng = random.Random(seed)
    for _ in range(50000):
        ide = rng.randint(0, 1)
        f = (ide, 0, rng.getrandbits(29), rng.randint(0, 8),
             rng.getrandbits(32), rng.getrandbits(32))
        _, flag = stuffed_frame(f)
        if flag:
            return f
    return (0, 0, 0, 0, 0, 0)


async def load_tx(dut, ch, f):
    await wr(dut, ch, TXID, txid_of(f))
    await wr(dut, ch, TXDLC, f[3])
    await wr(dut, ch, TXD0, f[4])
    await wr(dut, ch, TXD1, f[5])


async def check_rx(dut, ch, f, tag=""):
    exp = exp_rx(f)
    got = [await rd(dut, ch, RXID), await rd(dut, ch, RXDLC),
           await rd(dut, ch, RXD0), await rd(dut, ch, RXD1)]
    assert got == exp, f"{tag} ch{ch} rx got {[hex(x) for x in got]} exp {[hex(x) for x in exp]}"


async def chk(dut, ch, intf=None, rec=None, tec=None, rxlvl=None, errcap=None, tag=""):
    if intf is not None:
        v = await rd(dut, ch, INTF)
        assert v == intf, f"{tag} ch{ch} INTF {v:#x} exp {intf:#x}"
        await wr(dut, ch, INTF, 0x3FF)
    if rec is not None or tec is not None:
        v = await rd(dut, ch, ERRCNT)
        if rec is not None:
            assert (v >> 16) & 0xFF == rec, f"{tag} ch{ch} REC {(v >> 16) & 0xFF} exp {rec}"
        if tec is not None:
            assert v & 0x1FF == tec, f"{tag} ch{ch} TEC {v & 0x1FF} exp {tec}"
    if rxlvl is not None:
        v = await rd(dut, ch, STATUS)
        assert (v >> 12) & 7 == rxlvl, f"{tag} ch{ch} RXLVL {(v >> 12) & 7} exp {rxlvl}"
    if errcap is not None:
        v = await rd(dut, ch, ERRCAP)
        assert v == errcap, f"{tag} ch{ch} ERRCAP {v:#x} exp {errcap:#x}"


def pin_bits(which, e0, n, P=9, off=5):
    m = G["mon"]
    lst = m.p0 if which == 0 else m.p1
    return [lst[e0 + P * k + off] for k in range(n)]


# ---------------- tests ----------------

RESET_VALS = [(MODE, 1), (CMD, 0), (STATUS, 0x80), (BTR, 0x11300), (ERRCNT, 0), (ALC, 0),
              (INTF, 0), (INTE, 0), (ACODE, 0), (AMASK, 0), (TXID, 0), (TXDLC, 0),
              (TXD0, 0), (TXD1, 0), (RXID, 0), (RXDLC, 0), (RXD0, 0), (RXD1, 0), (ERRCAP, 0)]


@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 3)
    await ReadOnly()
    assert sig(dut.PREADY) == 1
    assert sig(dut.IRQ) == 0
    assert sig(dut.can0_tx_o) == 1 and sig(dut.can1_tx_o) == 1
    for ch in (0, 1):
        for off, v in RESET_VALS:
            got = await rd(dut, ch, off)
            assert got == v, f"ch{ch} off {off:#x} = {got:#x} exp {v:#x}"
    assert await apb_read(dut, GINT) == 0
    assert await apb_read(dut, VERSION) == VERSION_VAL
    for a in (0x04C, 0x050, 0x0FC, 0x14C, 0x1FC, 0x208, 0x2FC, 0x300, 0x7A0, 0xF00, 0xFFC):
        got = await apb_read(dut, a)
        assert got == 0, f"unmapped {a:#x} = {got:#x}"
    assert await apb_read(dut, 0xABCDE204) == VERSION_VAL
    assert await apb_read(dut, 0x00000207) == VERSION_VAL
    assert await apb_read(dut, 0x80000103) == 1
    assert await apb_read(dut, 0x0000110F) == 0x11300
    v = await peek(dut, VERSION)
    assert v == VERSION_VAL
    assert sig(dut.PREADY) == 1
    v = await peek(dut, A(1, STATUS))
    assert v == 0x80


@cocotb.test()
async def test_register_access(dut):
    await start(dut)
    rng = random.Random(7)
    rw = [(BTR, 0x003777FF), (INTE, 0x3FF), (ACODE, 0x7FFFFFFF), (AMASK, 0x7FFFFFFF),
          (TXID, 0x7FFFFFFF), (TXDLC, 0xF), (TXD0, 0xFFFFFFFF), (TXD1, 0xFFFFFFFF)]
    for off, mk in rw:
        for v in (0xFFFFFFFF, 0, rng.getrandbits(32), rng.getrandbits(32)):
            await wr(dut, 0, off, v)
            got = await rd(dut, 0, off)
            assert got == v & mk, f"off {off:#x} wrote {v:#x} got {got:#x}"
    await wr(dut, 0, BTR, 0x11300)
    await wr(dut, 0, INTE, 0)
    # ch1 untouched
    for off, v in RESET_VALS:
        assert await rd(dut, 1, off) == v, f"ch1 off {off:#x} changed"
    # ERRCNT
    await wr(dut, 0, ERRCNT, 0xFFFFFFFF)
    assert await rd(dut, 0, ERRCNT) == 0x00FF01FF
    assert await rd(dut, 0, STATUS) == 0x780
    assert await rd(dut, 0, INTF) == 0xE0
    await wr(dut, 0, ERRCNT, 0x12345678)
    assert await rd(dut, 0, ERRCNT) == 0x00340078
    assert await rd(dut, 0, STATUS) == 0x180
    await wr(dut, 0, ERRCNT, 0)
    assert await rd(dut, 0, STATUS) == 0x80
    assert await rd(dut, 0, INTF) == 0xE0
    await wr(dut, 0, INTF, 0x20)
    assert await rd(dut, 0, INTF) == 0xC0
    await wr(dut, 0, INTF, 0xFFFFFFFF)
    assert await rd(dut, 0, INTF) == 0
    # MODE
    await setmode(dut, 0, 0xFFFFFFFF)
    assert await rd(dut, 0, MODE) == 0xF
    await setmode(dut, 0, 0x5)
    assert await rd(dut, 0, MODE) == 0x5
    await setmode(dut, 0, 0x1)
    assert await rd(dut, 0, MODE) == 0x1
    # read-only registers
    for off in (STATUS, ALC, RXID, RXDLC, RXD0, RXD1, ERRCAP):
        before = await rd(dut, 0, off)
        await wr(dut, 0, off, 0xFFFFFFFF)
        assert await rd(dut, 0, off) == before, f"RO off {off:#x} changed"
    await wr(dut, 0, INTF, 0x3FF)
    assert await rd(dut, 0, INTF) == 0
    await wr(dut, 0, CMD, 0xFFFFFFFF)
    assert await rd(dut, 0, CMD) == 0
    assert await rd(dut, 0, STATUS) == 0x80
    assert await rd(dut, 0, INTF) == 0
    await apb_write(dut, GINT, 0xFFFFFFFF)
    await apb_write(dut, VERSION, 0)
    assert await apb_read(dut, GINT) == 0
    assert await apb_read(dut, VERSION) == VERSION_VAL
    # unmapped writes
    await wr(dut, 0, ACODE, 0x11111111)
    for a in (0x320, 0x220, 0x04C, 0x060, 0xF20, 0x228, 0x260):
        await apb_write(dut, a, 0x7FFFFFFF)
    assert await rd(dut, 0, ACODE) == 0x11111111
    assert await rd(dut, 1, ACODE) == 0
    assert await rd(dut, 0, MODE) == 1
    assert await rd(dut, 1, MODE) == 1
    # aliasing
    await apb_write(dut, 0xFFFFF023, 0x0BADBEEF)
    assert await rd(dut, 0, ACODE) == 0x0BADBEEF
    await apb_write(dut, 0x12345123, 0x2222)
    assert await rd(dut, 1, ACODE) == 0x2222
    assert await rd(dut, 0, ACODE) == 0x0BADBEEF
    # normal-mode restrictions
    await setmode(dut, 0, 0)
    assert await rd(dut, 0, MODE) == 0
    await wr(dut, 0, BTR, 0x00222222)
    assert await rd(dut, 0, BTR) == 0x11300
    await wr(dut, 0, ERRCNT, 0x00050005)
    assert await rd(dut, 0, ERRCNT) == 0
    await setmode(dut, 0, 0xE)
    assert await rd(dut, 0, MODE) == 0
    await setmode(dut, 0, 0xF)
    assert await rd(dut, 0, MODE) == 1
    await setmode(dut, 0, 0xE)
    assert await rd(dut, 0, MODE) == 0xE
    await setmode(dut, 0, 0x1)
    assert await rd(dut, 0, MODE) == 0xF
    await setmode(dut, 0, 0x1)
    assert await rd(dut, 0, MODE) == 0x1
    await wr(dut, 0, BTR, 0x00222222)
    assert await rd(dut, 0, BTR) == 0x00222222
    await wr(dut, 0, ERRCNT, 0x00050005)
    assert await rd(dut, 0, ERRCNT) == 0x00050005


@cocotb.test()
async def test_errcnt_flags_irq(dut):
    await start(dut)
    m = G["mon"]
    await wr(dut, 0, INTE, 0x3FF)
    cases = [(95, 0), (96, 0), (127, 0), (128, 0), (255, 0), (256, 0), (511, 255), (0, 95),
             (0, 96), (0, 127), (0, 128), (0, 255), (0, 0), (300, 200), (95, 95), (0, 0)]
    prev = (0, 0, 0)
    for tec, rec in cases:
        await wr(dut, 0, ERRCNT, (rec << 16) | tec)
        exp = (int(tec >= 96 or rec >= 96), int(tec >= 128 or rec >= 128), int(tec >= 256))
        st = await rd(dut, 0, STATUS)
        assert (st >> 8) & 7 == exp[0] | (exp[1] << 1) | (exp[2] << 2), f"{tec},{rec}: {st:#x}"
        assert await rd(dut, 0, ERRCNT) == (rec << 16) | tec
        flags = 0
        for j in range(3):
            if exp[j] != prev[j]:
                flags |= 1 << (5 + j)
        intf = await rd(dut, 0, INTF)
        assert intf == flags, f"{tec},{rec}: INTF {intf:#x} exp {flags:#x}"
        g = await apb_read(dut, GINT)
        assert g == (1 if flags else 0)
        if flags:
            assert sig(dut.IRQ) == 1
            await wr(dut, 0, INTF, flags)
            assert await rd(dut, 0, INTF) == 0
            await ClockCycles(dut.PCLK, 2)
            assert sig(dut.IRQ) == 0
        prev = exp
    # precise timing of EWI and IRQ
    await wr(dut, 0, INTE, 0x20)
    E = await wr(dut, 0, ERRCNT, 96)
    v = await peek_now(dut, A(0, INTF))
    assert v == 0, "EWI must not be set at the write edge"
    assert sig(dut.IRQ) == 0
    await until_edge(dut, E + 3)
    assert m.rd[E + 1] == 0x20, f"EWI at E+1: {m.rd[E + 1]:#x}"
    assert m.irq[E + 1] == 0 and m.irq[E + 2] == 1
    C = await wr(dut, 0, INTF, 0x20)
    v = await peek_now(dut, A(0, INTF))
    assert v == 0
    await until_edge(dut, C + 2)
    assert m.irq[C] == 1 and m.irq[C + 1] == 0
    # GINT bit 1
    await wr(dut, 1, INTE, 0x40)
    await wr(dut, 1, ERRCNT, 128)
    await ClockCycles(dut.PCLK, 2)
    assert await apb_read(dut, GINT) == 2
    assert sig(dut.IRQ) == 1
    assert await rd(dut, 1, INTF) == 0x60
    await wr(dut, 1, INTE, 0x1)
    assert await apb_read(dut, GINT) == 0
    await ClockCycles(dut.PCLK, 2)
    assert sig(dut.IRQ) == 0
    await wr(dut, 0, INTE, 0x60)
    await wr(dut, 1, INTE, 0x60)
    await wr(dut, 0, ERRCNT, 200)
    await ClockCycles(dut.PCLK, 2)
    assert await apb_read(dut, GINT) == 3


@cocotb.test()
async def test_rxin_lbm_async_reset(dut):
    await start(dut)
    m = G["mon"]
    await setmode(dut, 0, 0)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    dut.PADDR.value = A(0, STATUS)
    X = m.n + 1
    await until_edge(dut, X + 3)
    assert (m.rd[X] >> 7) & 1 == 1
    assert (m.rd[X + 1] >> 7) & 1 == 0
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    Y = m.n + 1
    await until_edge(dut, Y + 3)
    assert (m.rd[Y] >> 7) & 1 == 0
    assert (m.rd[Y + 1] >> 7) & 1 == 1
    # loopback channel 1 ignores the bus
    await setmode(dut, 1, 4)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await ClockCycles(dut.PCLK, 6)
    s1 = await rd(dut, 1, STATUS)
    s0 = await rd(dut, 0, STATUS)
    assert (s1 >> 7) & 1 == 1
    assert (s0 >> 7) & 1 == 0
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    await ClockCycles(dut.PCLK, 4)
    assert all(x == 1 for x in m.p0[1:]) and all(x == 1 for x in m.p1[1:])
    # async reset
    await wr(dut, 0, ACODE, 0x1234567)
    await wr(dut, 0, INTE, 0x20)
    await setmode(dut, 0, 1)  # FIX: ERRCNT is writable only in reset mode; ch0 left reset mode above
    await wr(dut, 0, ERRCNT, 100)
    await ClockCycles(dut.PCLK, 3)
    assert sig(dut.IRQ) == 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A(0, ACODE)
    await Timer(1, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    await ReadOnly()
    assert sig(dut.IRQ) == 0
    assert int(dut.PRDATA.value) == 0
    await Timer(1, "ns")
    dut.PADDR.value = A(1, MODE)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 1
    await ClockCycles(dut.PCLK, 2)
    v = await peek(dut, A(0, ERRCNT))
    assert v == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await rd(dut, 0, MODE) == 1
    assert await rd(dut, 0, INTF) == 0
    assert await rd(dut, 0, INTE) == 0


@cocotb.test()
async def test_integration_and_start_timing(dut):
    await start(dut)
    m = G["mon"]
    f = (0, 0, 0, 0, 0, 0)
    await load_tx(dut, 0, f)
    W = await setmode(dut, 0, 0)
    await peek_now(dut, A(0, STATUS))
    await until_edge(dut, W + 100)
    for n in range(W + 1, W + 97):
        assert fst(m.rd[n]) == 0 and (m.rd[n] >> 6) & 1 == 0, f"early IDLE at W+{n - W}"
    assert fst(m.rd[W + 97]) == 1 and (m.rd[W + 97] >> 6) & 1 == 1
    E = await wr(dut, 0, CMD, 1)
    await peek_now(dut, A(0, STATUS))
    await until_edge(dut, E + 25)
    S = E + 1
    while (S - W - 7) % 9:
        S += 1
    for n in range(E + 1, S):
        assert fst(m.rd[n]) == 1
        assert (m.rd[n] >> 2) & 1 == 1
    v = m.rd[S]
    assert fst(v) == 2, f"FSTATE at S {v:#x}"
    assert (v >> 2) & 1 and (v >> 4) & 1 and (v >> 5) & 1 and not (v >> 6) & 1
    assert m.p0[S + 1] == 1 and m.p0[S + 2] == 0
    assert fst(m.rd[S + 8]) == 2 and fst(m.rd[S + 9]) == 3
    await until_edge(dut, S + 12)
    R = await setmode(dut, 0, 1)
    assert m.p0[R - 1] == 0 and m.p0[R] == 1
    st = await rd(dut, 0, STATUS)
    assert st & 0xFFFFFF7F == 0, f"status after reset mode {st:#x}"
    assert await rd(dut, 0, ERRCNT) == 0
    assert await rd(dut, 0, INTF) == 0
    assert await rd(dut, 0, ERRCAP) == 0
    # other bit timings
    for btr in (0x00000001, 0x00020501, 0x00300000, 0x00377703):
        await wr(dut, 0, BTR, btr)
        assert await rd(dut, 0, BTR) == btr
        q = (btr & 0xFF) + 1
        ts1 = ((btr >> 8) & 7) + 1 + ((btr >> 12) & 7) + 1
        bit = 1 + ts1 + ((btr >> 16) & 7) + 1
        W = await setmode(dut, 0, 0)
        await peek_now(dut, A(0, STATUS))
        t = W + q * (1 + ts1) + q * bit * 10
        await until_edge(dut, t + 1)
        assert fst(m.rd[t - 1]) == 0, f"btr {btr:#x}: idle too early"
        assert fst(m.rd[t]) == 1, f"btr {btr:#x}: not idle at t"
        await setmode(dut, 0, 1)


@cocotb.test()
async def test_busoff_recovery(dut):
    await start(dut)
    m = G["mon"]
    await wr(dut, 0, BTR, 0)
    await wr(dut, 0, ERRCNT, (77 << 16) | 256)
    st = await rd(dut, 0, STATUS)
    assert (st >> 8) & 7 == 7
    assert await rd(dut, 0, INTF) == 0xE0
    await wr(dut, 0, INTF, 0x3FF)
    await wr(dut, 0, CMD, 1)
    assert (await rd(dut, 0, STATUS) >> 2) & 1 == 0
    W = await setmode(dut, 0, 0)
    await peek_now(dut, A(0, ERRCNT))
    await until_edge(dut, W + 90)
    base = (77 << 16) | 256
    assert m.rd[W + 42] == base
    assert m.rd[W + 43] == (1 << 24) | base
    assert m.rd[W + 86] == (1 << 24) | base
    assert m.rd[W + 87] == (2 << 24) | base
    await wr(dut, 0, CMD, 1)
    st = await rd(dut, 0, STATUS)
    assert (st >> 2) & 1 == 0 and fst(st) == 0
    await setmode(dut, 0, 1)
    assert await rd(dut, 0, ERRCNT) == base
    W2 = await setmode(dut, 0, 0)
    await peek_now(dut, A(0, ERRCNT))
    T = W2 + 3 + 4 * 1407
    await until_edge(dut, T + 3)
    h = W2 + 3 + 4 * (11 * 64 - 1)
    assert m.rd[h - 1] == (63 << 24) | base
    assert m.rd[h] == (64 << 24) | base
    assert m.rd[T - 1] == (127 << 24) | base, f"{m.rd[T - 1]:#x}"
    assert m.rd[T] == 0, f"{m.rd[T]:#x}"
    st = await rd(dut, 0, STATUS)
    assert fst(st) == 1 and (st >> 8) & 7 == 0
    assert await rd(dut, 0, INTF) == 0xE0
    assert all(x == 1 for x in m.p0[1:])


@cocotb.test()
async def test_loopback_fifo(dut):
    await start(dut)
    m = G["mon"]
    await wr(dut, 0, ERRCNT, (10 << 16) | 5)
    await setmode(dut, 0, 4)
    await ClockCycles(dut.PCLK, 150)
    frames = [
        (0, 0, (0x123 << 18) | 0x2AAAA, 3, 0xA1B2C3D4, 0x55667788),
        (1, 0, 0x1ABCDEF0, 8, 0x01234567, 0x89ABCDEF),
        (0, 1, 0x7FF << 18, 5, 0xFFFFFFFF, 0xFFFFFFFF),
        (1, 0, 0x0000001F, 12, 0xDEADBEEF, 0xCAFEF00D),
        (1, 1, 0x15555555, 15, 0, 0),
    ]
    for k, f in enumerate(frames):
        await load_tx(dut, 0, f)
        await wr(dut, 0, CMD, 1)
        await poll(dut, A(0, STATUS), lambda v: ((v >> 2) & 1) == 0, 4000, msg="lb tx")
        intf = await rd(dut, 0, INTF)
        assert intf == (0x3 if k < 4 else 0xA), f"frame {k} INTF {intf:#x}"
        await wr(dut, 0, INTF, 0x3FF)
        st = await rd(dut, 0, STATUS)
        lvl = min(k + 1, 4)
        assert (st >> 12) & 7 == lvl
        assert st & 1 == 1
        assert (st >> 1) & 1 == int(lvl == 4)
        assert await rd(dut, 0, ERRCNT) == (10 << 16) | max(5 - (k + 1), 0)
    for k in range(4):
        await check_rx(dut, 0, frames[k], f"lb{k}")
        await wr(dut, 0, CMD, 4)
        st = await rd(dut, 0, STATUS)
        assert (st >> 12) & 7 == 3 - k
    for off in (RXID, RXDLC, RXD0, RXD1):
        assert await rd(dut, 0, off) == 0
    await wr(dut, 0, CMD, 4)
    st = await rd(dut, 0, STATUS)
    assert st & 0x7003 == 0
    assert (await rd(dut, 1, STATUS) >> 12) & 7 == 0
    assert all(x == 1 for x in m.p0[1:]) and all(x == 1 for x in m.p1[1:])


@cocotb.test()
async def test_loopback_filter(dut):
    await start(dut)
    m = G["mon"]
    await setmode(dut, 1, 4)
    await ClockCycles(dut.PCLK, 150)
    fA = (0, 0, (0x2A5 << 18) | 0x3FFFF, 2, 0xBEEF, 0)
    fB = (0, 0, (0x2A5 ^ 1) << 18, 2, 0xBEEF, 0)
    fR = (0, 1, 0x2A5 << 18, 1, 0, 0)
    fE = (1, 0, 0x0ABCDEF, 1, 0x5, 0)
    wA = exp_rx(fA)[0]
    cases = [
        (wA, 0x7FFFFFFF, fA, True),
        (wA, 0x7FFFFFFF, fB, False),
        (0x2A5 << 18, 0x1FFFFFFF, fA, True),
        ((0x2A5 << 18) | 1, 0x1FFFFFFF, fA, False),
        (1 << 29, 1 << 29, fR, True),
        (1 << 29, 1 << 29, fA, False),
        (1 << 30, 1 << 30, fE, True),
        (1 << 30, 1 << 30, fR, False),
        (0x7FFFFFFF, 0, fE, True),
    ]
    for idx, (ac, am, f, acc) in enumerate(cases):
        assert (((exp_rx(f)[0] ^ ac) & am) == 0) == acc
        await wr(dut, 1, ACODE, ac)
        await wr(dut, 1, AMASK, am)
        await load_tx(dut, 1, f)
        await wr(dut, 1, CMD, 1)
        await poll(dut, A(1, STATUS), lambda v: ((v >> 2) & 1) == 0, 4000, msg="lb tx")
        intf = await rd(dut, 1, INTF)
        assert intf == (0x3 if acc else 0x2), f"case {idx} INTF {intf:#x}"
        await wr(dut, 1, INTF, 0x3FF)
        st = await rd(dut, 1, STATUS)
        assert (st >> 12) & 7 == (1 if acc else 0), f"case {idx} RXLVL"
        if acc:
            await check_rx(dut, 1, f, f"filt{idx}")
            await wr(dut, 1, CMD, 4)
    assert all(x == 1 for x in m.p1[1:])


@cocotb.test()
async def test_loopback_abort_success(dut):
    await start(dut)
    await setmode(dut, 0, 4)
    await ClockCycles(dut.PCLK, 150)
    f = (1, 0, 0x01234567, 6, 0x11223344, 0x5566)
    await load_tx(dut, 0, f)
    await wr(dut, 0, CMD, 1)
    await wait_txact_start(dut, 0, fresh=True)
    await wr(dut, 0, CMD, 2)
    st = await rd(dut, 0, STATUS)
    assert (st >> 2) & 7 == 7, f"status {st:#x}"
    await poll(dut, A(0, STATUS), lambda v: ((v >> 2) & 1) == 0, 4000, msg="tx")
    st = await rd(dut, 0, STATUS)
    assert (st >> 3) & 1 == 0 and (st >> 4) & 1 == 0
    assert await rd(dut, 0, INTF) == 0x3
    await check_rx(dut, 0, f)


@cocotb.test()
async def test_request_abort_rules(dut):
    await start(dut)
    m = G["mon"]
    await setmode(dut, 0, 2)
    await ClockCycles(dut.PCLK, 150)
    fa = (1, 0, 0x0AAAAAAA, 3, 0x123, 0x456)
    fb = (0, 1, 0x155 << 18, 7, 0x999, 0x888)
    await load_tx(dut, 0, fa)
    await wr(dut, 0, CMD, 2)
    assert await rd(dut, 0, INTF) == 0
    assert (await rd(dut, 0, STATUS) >> 2) & 1 == 0
    await wr(dut, 0, CMD, 1)
    st = await rd(dut, 0, STATUS)
    assert (st >> 2) & 1 == 1 and (st >> 4) & 1 == 0
    await ClockCycles(dut.PCLK, 400)
    st = await rd(dut, 0, STATUS)
    assert (st >> 2) & 1 == 1 and (st >> 4) & 3 == 0 and fst(st) == 1
    await load_tx(dut, 0, fb)
    assert await rd(dut, 0, TXID) == txid_of(fa)
    assert await rd(dut, 0, TXDLC) == fa[3]
    assert await rd(dut, 0, TXD0) == fa[4]
    assert await rd(dut, 0, TXD1) == fa[5]
    await wr(dut, 0, CMD, 1)
    E = await wr(dut, 0, CMD, 2)
    v = await peek_now(dut, A(0, INTF))
    assert v == 0x100, f"ABTI at abort edge: {v:#x}"
    st = await rd(dut, 0, STATUS)
    assert (st >> 2) & 3 == 0
    await wr(dut, 0, INTF, 0x3FF)
    await load_tx(dut, 0, fb)
    assert await rd(dut, 0, TXID) == txid_of(fb)
    assert await rd(dut, 0, TXDLC) == fb[3]
    await wr(dut, 0, CMD, 3)
    assert (await rd(dut, 0, STATUS) >> 2) & 1 == 1
    assert await rd(dut, 0, INTF) == 0
    await wr(dut, 0, CMD, 3)
    assert (await rd(dut, 0, STATUS) >> 2) & 1 == 0
    assert await rd(dut, 0, INTF) == 0x100
    await wr(dut, 0, INTF, 0x3FF)
    await wr(dut, 0, CMD, 1)
    assert (await rd(dut, 0, STATUS) >> 2) & 1 == 1
    await setmode(dut, 0, 3)
    assert await rd(dut, 0, MODE) == 3
    st = await rd(dut, 0, STATUS)
    assert (st >> 2) & 1 == 0 and fst(st) == 0
    assert await rd(dut, 0, INTF) == 0
    await wr(dut, 0, CMD, 1)
    assert (await rd(dut, 0, STATUS) >> 2) & 1 == 0
    assert all(x == 1 for x in m.p0[1:])


async def tx_and_check(dut, f, P=9, tag=""):
    m = G["mon"]
    await load_tx(dut, 0, f)
    E = await wr(dut, 0, CMD, 1)
    await poll(dut, A(0, STATUS), lambda v: ((v >> 2) & 1) == 0, 500 * P, msg="tx")
    i = None
    for n in range(E + 1, len(m.p0)):
        if m.p0[n] == 0:
            i = n
            break
    assert i is not None, "no SOF seen"
    st, _ = stuffed_frame(f)
    exp = st + [1, 1, 1] + [1] * 7
    ack = len(st) + 1
    h = P // 2
    g0 = [m.p0[i + P * k + h] for k in range(len(exp))]
    assert g0 == exp, f"{tag} tx bits\n got {g0}\n exp {exp}"
    e1 = [0 if k == ack else 1 for k in range(len(exp))]
    g1 = [m.p1[i + P * k + h] for k in range(len(exp))]
    assert g1 == e1, f"{tag} ack bits\n got {g1}\n exp {e1}"
    end = i + P * len(exp)
    assert all(x == 1 for x in m.p0[end:]), f"{tag} ch0 pin after frame"
    assert all(x == 1 for x in m.p1[end:]), f"{tag} ch1 pin after frame"
    intf0 = await rd(dut, 0, INTF)
    assert intf0 == 0x2, f"{tag} ch0 INTF {intf0:#x}"
    await wr(dut, 0, INTF, 0x3FF)
    s1 = await rd(dut, 1, STATUS)
    assert (s1 >> 12) & 7 == 1
    await check_rx(dut, 1, f, tag)
    await wr(dut, 1, CMD, 4)
    intf1 = await rd(dut, 1, INTF)
    await wr(dut, 1, INTF, 0x3FF)
    assert (await rd(dut, 0, STATUS) >> 12) & 7 == 0
    return intf1


@cocotb.test()
async def test_tx_ch0_to_ch1(dut):
    await start(dut)
    await wr(dut, 0, ERRCNT, 3)
    await wr(dut, 1, ERRCNT, 130 << 16)
    await setmode(dut, 0, 0)
    await setmode(dut, 1, 0)
    await wr(dut, 0, INTF, 0x3FF)
    await wr(dut, 1, INTF, 0x3FF)
    await ClockCycles(dut.PCLK, 200)
    frames = [
        (0, 0, (0x5A5 << 18) | 0x1234, 0, 0, 0),
        (0, 0, 0x0F0 << 18, 8, 0x00000000, 0xFFFFFFFF),
        (1, 0, 0x1FFFFFFF, 8, 0xFFFFFFFF, 0xFFFFFFFF),
        (1, 1, 0x00000000, 7, 0x12345678, 0x9ABCDEF0),
        (0, 1, 0x7FF << 18, 15, 0, 0),
        (1, 0, 0x0C3A5F21, 13, 0x76543210, 0xFEDCBA98),
        find_trailing_stuff_frame(11),
    ]
    rec = 130
    tec = 3
    for k, f in enumerate(frames):
        intf1 = await tx_and_check(dut, f, 9, f"f{k}")
        if rec >= 128:
            rec = 119
            assert intf1 == 0x41, f"f{k} ch1 INTF {intf1:#x}"
        else:
            rec = max(rec - 1, 0)
            assert intf1 == 0x1, f"f{k} ch1 INTF {intf1:#x}"
        tec = max(tec - 1, 0)
        assert await rd(dut, 0, ERRCNT) == tec
        assert await rd(dut, 1, ERRCNT) == rec << 16
    await ClockCycles(dut.PCLK, 60)
    s1 = await rd(dut, 1, STATUS)
    assert fst(s1) == 1 and (s1 >> 4) & 3 == 0 and (s1 >> 6) & 1 == 1
    s0 = await rd(dut, 0, STATUS)
    assert fst(s0) == 1 and (s0 >> 2) & 7 == 0
    assert await rd(dut, 0, ERRCAP) == 0
    assert await rd(dut, 1, ERRCAP) == 0


@cocotb.test()
async def test_tx_bit_timing(dut):
    await start(dut)
    rng = random.Random(5)
    for btr, P in ((0x00000003, 16), (0x00231201, 20)):
        for ch in (0, 1):
            await setmode(dut, ch, 1)
            await wr(dut, ch, BTR, btr)
        await setmode(dut, 0, 0)
        await setmode(dut, 1, 0)
        await ClockCycles(dut.PCLK, 13 * P)
        for k in range(2):
            f = (k, 0, rng.getrandbits(29), rng.randint(1, 8), rng.getrandbits(32), rng.getrandbits(32))
            intf1 = await tx_and_check(dut, f, P, f"btr{btr:#x}/{k}")
            assert intf1 == 0x1
    assert await rd(dut, 0, ERRCNT) == 0
    assert await rd(dut, 1, ERRCNT) == 0


@cocotb.test()
async def test_arbitration(dut):
    await start(dut)
    await setmode(dut, 0, 0)
    await setmode(dut, 1, 0)
    await ClockCycles(dut.PCLK, 200)
    B = 0x2B4
    pairs = [
        ((0, 0, 0x100 << 18, 1, 0x11, 0), (0, 0, 0x101 << 18, 2, 0x2222, 0), 1, 10),
        ((0, 0, B << 18, 0, 0, 0), (1, 0, (B << 18) | 0x155, 1, 0x5A, 0), 1, 11),
        ((0, 1, B << 18, 3, 0, 0), (1, 0, (B << 18) | 0x2AA, 2, 0xA5A5, 0), 1, 12),
        ((1, 0, 0x0, 2, 0x0, 0), (1, 0, 0x1, 2, 0, 0), 1, 30),
        ((1, 0, 0x0ABCDE12, 4, 0x01020304, 0), (1, 1, 0x0ABCDE12, 4, 0, 0), 1, 31),
        ((0, 0, 0x400 << 18, 0, 0, 0), (0, 0, 0x3FF << 18, 0, 0, 0), 0, 0),
        ((1, 0, (0x1F0 << 18) | (1 << 17) | 0x5, 1, 0x77, 0), (1, 0, (0x1F0 << 18) | 0x5, 1, 0x88, 0), 0, 13),
    ]
    for idx, (f0, f1, loser, pos) in enumerate(pairs):
        await load_tx(dut, 0, f0)
        await load_tx(dut, 1, f1)
        await wr(dut, 0, CMD, 1)
        await wr(dut, 1, CMD, 1)
        await poll(dut, A(0, STATUS), lambda v: ((v >> 2) & 1) == 0, 8000, msg="ch0 tx")
        await poll(dut, A(1, STATUS), lambda v: ((v >> 2) & 1) == 0, 8000, msg="ch1 tx")
        winner = 1 - loser
        a = await rd(dut, loser, ALC)
        assert a == 0x80 | pos, f"pair {idx}: ALC {a:#x} exp {0x80 | pos:#x}"
        a = await rd(dut, loser, ALC)
        assert a == pos, f"pair {idx}: ALC after read {a:#x}"
        a = await rd(dut, winner, ALC)
        assert (a >> 7) & 1 == 0
        await ClockCycles(dut.PCLK, 60)
        il = await rd(dut, loser, INTF)
        iw = await rd(dut, winner, INTF)
        assert il == 0x13, f"pair {idx}: loser INTF {il:#x}"
        assert iw == 0x3, f"pair {idx}: winner INTF {iw:#x}"
        await wr(dut, 0, INTF, 0x3FF)
        await wr(dut, 1, INTF, 0x3FF)
        await chk(dut, 0, rxlvl=1, tag=f"pair{idx}")
        await chk(dut, 1, rxlvl=1, tag=f"pair{idx}")
        await check_rx(dut, 0, f1, f"pair{idx}")
        await check_rx(dut, 1, f0, f"pair{idx}")
        await wr(dut, 0, CMD, 4)
        await wr(dut, 1, CMD, 4)
    for ch in (0, 1):
        assert await rd(dut, ch, ERRCNT) == 0
        assert await rd(dut, ch, ERRCAP) == 0


@cocotb.test()
async def test_ack_error_passive_and_abort(dut):
    await start(dut)
    m = G["mon"]
    f = (0, 0, 0x555 << 18, 0, 0, 0)
    await load_tx(dut, 0, f)
    await setmode(dut, 0, 0)
    await ClockCycles(dut.PCLK, 150)
    await wr(dut, 0, CMD, 1)
    tec = 0
    for _ in range(400):
        v = await rd(dut, 0, ERRCNT)
        tec = v & 0x1FF
        assert tec % 8 == 0 and tec <= 128, f"TEC {tec}"
        assert (v >> 16) & 0xFF == 0
        if tec == 128:
            break
        await ClockCycles(dut.PCLK, 60)
    assert tec == 128
    assert await rd(dut, 0, ERRCAP) == 0xC
    st = await rd(dut, 0, STATUS)
    assert (st >> 8) & 7 == 3 and (st >> 2) & 1 == 1
    assert await rd(dut, 0, INTF) == 0x64
    await wr(dut, 0, INTF, 0x3FF)
    await ClockCycles(dut.PCLK, 2000)
    assert await rd(dut, 0, ERRCNT) == 128
    await wait_txact_start(dut, 0, fresh=False)
    await wr(dut, 0, CMD, 2)
    st = await rd(dut, 0, STATUS)
    assert (st >> 2) & 7 == 7, f"status {st:#x}"
    await poll(dut, A(0, STATUS), lambda v: ((v >> 2) & 1) == 0, 3000, msg="abort")
    st = await rd(dut, 0, STATUS)
    assert (st >> 2) & 7 == 0
    intf = await rd(dut, 0, INTF)
    assert intf & 0x100 and not intf & 0x2, f"INTF {intf:#x}"
    assert await rd(dut, 0, ERRCNT) == 128
    n0 = m.n
    await ClockCycles(dut.PCLK, 800)
    assert all(x == 1 for x in m.p0[n0:])
    st = await rd(dut, 0, STATUS)
    assert fst(st) == 1 and (st >> 2) & 7 == 0


@cocotb.test()
async def test_busoff_by_bit_error(dut):
    await start(dut)
    m = G["mon"]
    await wr(dut, 0, ERRCNT, 250)
    f = (1, 0, 0x0F0F0F0F, 2, 0x3C5A, 0)
    await load_tx(dut, 0, f)
    await setmode(dut, 0, 0)
    await ClockCycles(dut.PCLK, 150)
    await wr(dut, 0, INTF, 0x3FF)
    E = await wr(dut, 0, CMD, 1)
    await peek_now(dut, A(0, STATUS))
    i = None
    for _ in range(300):
        await FallingEdge(dut.PCLK)
        for n in range(E + 1, len(m.p0)):
            if m.p0[n] == 0:
                i = n
                break
        if i is not None:
            break
    assert i is not None
    st, _ = stuffed_frame(f)
    L = len(st)
    await until_edge(dut, i + 9 * L)
    dut.can_rx_i.value = 0
    await until_edge(dut, i + 9 * L + 8)
    dut.can_rx_i.value = 1
    await until_edge(dut, i + 9 * L + 60)
    g = [m.p0[i + 9 * k + 4] for k in range(L)]
    assert g == st
    S = i + 9 * L + 7 + st[-1]
    assert (m.rd[S - 1] >> 10) & 1 == 0, "BOFF too early"
    v = m.rd[S]
    assert (v >> 10) & 1 == 1, f"BOFF at S: {v:#x}"
    assert fst(v) == 0 and (v >> 2) & 15 == 0
    assert all(x == 1 for x in m.p0[i + 9 * L: i + 9 * L + 60])
    ec = await rd(dut, 0, ERRCNT)
    assert ec & 0x1FF == 258 and (ec >> 16) & 0xFF == 0
    assert await rd(dut, 0, ERRCAP) == 0x9
    assert await rd(dut, 0, INTF) == 0x84
    await ClockCycles(dut.PCLK, 300)
    ec = await rd(dut, 0, ERRCNT)
    assert ec & 0x1FF == 258 and (ec >> 24) >= 1


async def drive_frame(dut, f, crc_xor=0, mods=None, gap=25):
    st, _ = stuffed_frame(f, crc_xor)
    bits = st + [1, 1, 1] + [1] * 7 + [1] * gap
    if mods:
        for k, v in mods.items():
            bits[len(st) + k] = v
    e0 = await drive(dut, bits)
    return st, bits, e0


@cocotb.test()
async def test_rx_external_errors(dut):
    await start(dut)
    await setmode(dut, 0, 0)
    await setmode(dut, 1, 0)
    await ClockCycles(dut.PCLK, 200)
    good = [
        (0, 0, 0x3C5 << 18, 4, 0x89ABCDEF, 0),
        (1, 0, 0x13579BDF, 8, 0x11223344, 0x55667788),
        (0, 1, 0x001 << 18, 2, 0, 0),
        find_trailing_stuff_frame(99),
    ]
    for k, f in enumerate(good):
        st, bits, e0 = await drive_frame(dut, f)
        L = len(st)
        exp = [0 if j == L + 1 else 1 for j in range(len(bits))]
        for ch in (0, 1):
            assert pin_bits(ch, e0, len(bits)) == exp, f"good{k} ch{ch} pins"
            await chk(dut, ch, intf=0x1, rec=0, rxlvl=1, tag=f"good{k}")
            await check_rx(dut, ch, f, f"good{k}")
            await wr(dut, ch, CMD, 4)
    # CRC error
    f = good[1]
    st, bits, e0 = await drive_frame(dut, f, crc_xor=0x0001)
    L = len(st)
    exp = [1] * len(bits)
    for j in range(L + 3, L + 9):
        exp[j] = 0
    for ch in (0, 1):
        assert pin_bits(ch, e0, len(bits)) == exp, f"crc ch{ch} pins"
        await chk(dut, ch, intf=0x4, rec=1, rxlvl=0, errcap=5, tag="crc")
    # good frame: REC 1 -> 0
    st, bits, e0 = await drive_frame(dut, good[0])
    for ch in (0, 1):
        await chk(dut, ch, intf=0x1, rec=0, rxlvl=1, tag="after crc")
        await wr(dut, ch, CMD, 4)
    # stuff errors
    variants = [([0] * 6 + [1] * 30, 1), ([0] * 13 + [1] * 30, 10), ([0] * 20 + [1] * 30, 27)]
    for vi, (bits, rec) in enumerate(variants):
        e0 = await drive(dut, bits)
        if vi == 0:
            exp = [1] * 6 + [0] * 6 + [1] * 20  # FIX: receivers send recessive during the 6 driven bits; flag is bits 6-11
            for ch in (0, 1):
                assert pin_bits(ch, e0, 32) == exp, f"stuff ch{ch} pins"
        for ch in (0, 1):
            await chk(dut, ch, intf=0x4, rec=rec, rxlvl=0, errcap=2, tag=f"stuff{vi}")
    # form error at EOF bit 6
    f = good[0]
    st, bits, e0 = await drive_frame(dut, f, mods={8: 0})
    L = len(st)
    exp = [1] * len(bits)
    exp[L + 1] = 0
    for j in range(L + 9, L + 15):
        exp[j] = 0
    for ch in (0, 1):
        assert pin_bits(ch, e0, len(bits)) == exp, f"eof6 ch{ch} pins"
        await chk(dut, ch, intf=0x4, rec=27, rxlvl=0, errcap=3, tag="eof6")
    # EOF bit 7 dominant: overload, frame valid
    st, bits, e0 = await drive_frame(dut, good[2], mods={9: 0})
    L = len(st)
    exp = [1] * len(bits)
    exp[L + 1] = 0
    exp[L + 9] = None
    for j in range(L + 10, L + 16):
        exp[j] = 0
    for ch in (0, 1):
        got = pin_bits(ch, e0, len(bits))
        for j in range(len(bits)):
            if exp[j] is not None:
                assert got[j] == exp[j], f"eof7 ch{ch} bit {j}"
        await chk(dut, ch, intf=0x201, rec=26, rxlvl=1, errcap=3, tag="eof7")
        await check_rx(dut, ch, good[2], "eof7")
        await wr(dut, ch, CMD, 4)
    # intermission bit 1 dominant
    st, bits, e0 = await drive_frame(dut, good[1], mods={10: 0})
    L = len(st)
    for ch in (0, 1):
        got = pin_bits(ch, e0, len(bits))
        for j in range(L + 11, L + 17):
            assert got[j] == 0, f"inter1 ch{ch} bit {j}"
        assert got[L + 10] == 1 and got[L + 17] == 1
        await chk(dut, ch, intf=0x201, rec=25, rxlvl=1, errcap=3, tag="inter1")
        await check_rx(dut, ch, good[1], "inter1")
        await wr(dut, ch, CMD, 4)


@cocotb.test()
async def test_rx_listen_only(dut):
    await start(dut)
    m = G["mon"]
    await setmode(dut, 0, 0)
    await setmode(dut, 1, 2)
    await ClockCycles(dut.PCLK, 200)
    f = (1, 0, 0x0A5A5A5A, 5, 0x01020304, 0x05)
    st, bits, e0 = await drive_frame(dut, f)
    L = len(st)
    exp0 = [0 if j == L + 1 else 1 for j in range(len(bits))]
    assert pin_bits(0, e0, len(bits)) == exp0
    for ch in (0, 1):
        await chk(dut, ch, intf=0x1, rec=0, rxlvl=1, tag="lom good")
        await check_rx(dut, ch, f, "lom good")
        await wr(dut, ch, CMD, 4)
    st, bits, e0 = await drive_frame(dut, f, crc_xor=0x4000)
    L = len(st)
    exp0 = [1] * len(bits)
    for j in range(L + 3, L + 9):
        exp0[j] = 0
    assert pin_bits(0, e0, len(bits)) == exp0
    await chk(dut, 0, intf=0x4, rec=1, rxlvl=0, errcap=5, tag="lom crc")
    await chk(dut, 1, intf=0x4, rec=0, rxlvl=0, errcap=5, tag="lom crc")
    await drive_frame(dut, f)
    await chk(dut, 0, intf=0x1, rec=0, rxlvl=1)
    await chk(dut, 1, intf=0x1, rec=0, rxlvl=1)
    await wr(dut, 0, CMD, 4)
    await wr(dut, 1, CMD, 4)
    await load_tx(dut, 1, (0, 0, 0x001 << 18, 1, 0x1, 0))
    await wr(dut, 1, CMD, 1)
    await ClockCycles(dut.PCLK, 300)
    s = await rd(dut, 1, STATUS)
    assert (s >> 2) & 1 == 1 and (s >> 4) & 3 == 0 and fst(s) == 1
    f2 = (0, 0, 0x6E1 << 18, 3, 0xABCDEF, 0)
    await drive_frame(dut, f2)
    await chk(dut, 1, intf=0x1, rec=0, rxlvl=1, tag="lom pend")
    await chk(dut, 0, intf=0x1, tag="lom pend ch0")  # FIX: ch0 (normal mode) also received f2; clear its sticky RXI
    await check_rx(dut, 1, f2)
    await drive(dut, [0] * 6 + [1] * 30)
    await chk(dut, 0, intf=0x4, rec=1, tag="lom stuff")
    await chk(dut, 1, intf=0x4, rec=0, errcap=2, tag="lom stuff")
    s = await rd(dut, 1, STATUS)
    assert (s >> 2) & 1 == 1
    assert all(x == 1 for x in m.p1[1:])


@cocotb.test()
async def test_requested_overload(dut):
    await start(dut)
    await setmode(dut, 0, 8)
    assert await rd(dut, 0, MODE) == 8
    await ClockCycles(dut.PCLK, 200)
    for k in range(5):
        f = (0, 0, (0x100 + k) << 18, 1, k + 1, 0)
        st, bits, e0 = await drive_frame(dut, f, gap=50)
        L = len(st)
        got = pin_bits(0, e0, len(bits))
        exp = [1] * len(bits)
        exp[L + 1] = 0
        if k >= 3:
            for j in list(range(L + 10, L + 16)) + list(range(L + 24, L + 30)):
                exp[j] = 0
        assert got == exp, f"ovl frame {k} pins\n got {got}\n exp {exp}"
        if k < 3:
            await chk(dut, 0, intf=0x1, rxlvl=k + 1, rec=0, tag=f"f{k}")
        elif k == 3:
            await chk(dut, 0, intf=0x201, rxlvl=4, rec=0, tag=f"f{k}")
        else:
            await chk(dut, 0, intf=0x208, rxlvl=4, rec=0, tag=f"f{k}")
    await setmode(dut, 0, 1)
    await setmode(dut, 0, 0)
    assert await rd(dut, 0, MODE) == 0
    await ClockCycles(dut.PCLK, 200)
    f = (0, 0, 0x200 << 18, 0, 0, 0)
    st, bits, e0 = await drive_frame(dut, f, gap=50)
    L = len(st)
    exp = [0 if j == L + 1 else 1 for j in range(len(bits))]
    assert pin_bits(0, e0, len(bits)) == exp
    await chk(dut, 0, intf=0x8, rxlvl=4, rec=0, errcap=0, tag="no ovl")
    for k in range(4):
        await check_rx(dut, 0, (0, 0, (0x100 + k) << 18, 1, k + 1, 0), f"fifo{k}")
        await wr(dut, 0, CMD, 4)
