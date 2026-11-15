import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

CLK_NS = 10
G = {"t0": 0}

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


def tnow():
    return int(get_sim_time("ns") - G["t0"] + 0.5)


def now_edge():
    return tnow() // CLK_NS


def idle_inputs(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    idle_inputs(dut)
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    G["t0"] = get_sim_time("ns") - 5
    dut.PRESETn.value = 1


async def hard_reset(dut):
    idle_inputs(dut)
    dut.PRESETn.value = 0
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def cycles(dut, n):
    if n > 0:
        await ClockCycles(dut.PCLK, n, rising=False)


async def wait_until(dut, k):
    n = k - now_edge()
    assert n >= 0, f"wait_until in the past: {k} now {now_edge()}"
    await cycles(dut, n)
    assert now_edge() == k


async def wr(dut, addr, data):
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
    return now_edge()


async def wr1(dut, addr, data):
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    return now_edge()


async def rd(dut, addr):
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(1, "ns")
    assert int(dut.PREADY.value) == 1
    v = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return v


async def peek(dut, addr):
    ph = tnow() % CLK_NS
    if ph < 5 or ph >= 9:
        await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def poll(dut, addr, mask, val, timeout, step=1):
    n = 0
    while True:
        v = await peek(dut, addr)
        if (v & mask) == val:
            return now_edge()
        assert n < timeout, f"timeout polling {hex(addr)} mask {hex(mask)} last {hex(v)}"
        await cycles(dut, step)
        n += step


class Mon:
    def __init__(self, dut):
        self.dut = dut
        self.c0 = {}
        self.c1 = {}
        cocotb.start_soon(self.run())

    async def run(self):
        while True:
            await RisingEdge(self.dut.PCLK)
            await ReadOnly()
            k = now_edge()
            self.c0[k] = int(self.dut.can0_tx_o.value)
            self.c1[k] = int(self.dut.can1_tx_o.value)


def expect(d, a, b, v, what=""):
    for m in range(a, b):
        assert d[m] == v, f"{what}: abs edge {m} (offset {m - a}) got {d[m]} exp {v}"


def check_bits(d, sofe, bits, what=""):
    assert d[sofe - 1] == 1, f"{what}: pin not recessive before SOF"
    for j, b in enumerate(bits):
        for m in range(sofe + 9 * j, sofe + 9 * j + 9):
            assert d[m] == b, f"{what}: bit {j} cyc {m - sofe - 9 * j} got {d[m]} exp {b}"


def zero_runs(d, a, b):
    runs = []
    cur = 0
    for m in range(a, b):
        if d[m] == 0:
            cur += 1
        else:
            if cur:
                runs.append(cur)
            cur = 0
    if cur:
        runs.append(cur)
    return runs


# ---------------------------------------------------------------- frame model
def mkf(ide, rtr, ident, dlc, d0=0, d1=0):
    return {"ide": ide, "rtr": rtr, "id": ident & 0x1FFFFFFF, "dlc": dlc,
            "d0": d0 & 0xFFFFFFFF, "d1": d1 & 0xFFFFFFFF}


def txid_of(f):
    return (f["ide"] << 30) | (f["rtr"] << 29) | f["id"]


def rxid_of(f):
    m = 0x1FFFFFFF if f["ide"] else 0x1FFC0000
    return (f["ide"] << 30) | (f["rtr"] << 29) | (f["id"] & m)


def rxdata_of(f):
    if f["rtr"]:
        return 0, 0
    nb = min(f["dlc"], 8)
    full = ((f["d1"] << 32) | f["d0"]) & ((1 << (8 * nb)) - 1)
    return full & 0xFFFFFFFF, full >> 32


def crc15(bits):
    crc = 0
    for b in bits:
        nxt = b ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc


def build_frame(f, r0=0, r1=0, crc_flip=0):
    ident = f["id"]
    seq = [(0, "sof")]
    for i in range(28, 17, -1):
        seq.append(((ident >> i) & 1, "arb"))
    if f["ide"]:
        seq.append((1, "arb"))
        seq.append((1, "arb"))
        for i in range(17, -1, -1):
            seq.append(((ident >> i) & 1, "arb"))
        seq.append((f["rtr"], "arb"))
        seq.append((r1, "ctl"))
        seq.append((r0, "ctl"))
    else:
        seq.append((f["rtr"], "arb"))
        seq.append((0, "ctl"))
        seq.append((r0, "ctl"))
    for i in range(3, -1, -1):
        seq.append(((f["dlc"] >> i) & 1, "ctl"))
    if not f["rtr"]:
        data = (f["d1"] << 32) | f["d0"]
        for k in range(min(f["dlc"], 8)):
            byte = (data >> (8 * k)) & 0xFF
            for i in range(7, -1, -1):
                seq.append(((byte >> i) & 1, "data"))
    crc = crc15([b for b, _ in seq]) ^ crc_flip
    for i in range(14, -1, -1):
        seq.append(((crc >> i) & 1, "crc"))
    return seq


def stuff(seq):
    out = []
    prev = None
    cnt = 0
    for b, t in seq:
        out.append((b, t, False))
        if b == prev:
            cnt += 1
        else:
            prev = b
            cnt = 1
        if cnt == 5:
            sb = 1 - b
            out.append((sb, t, True))
            prev = sb
            cnt = 1
    return out


def sbits(st):
    return [b for b, _, _ in st]


async def load_tx(dut, ch, f):
    await wr(dut, A(ch, TXID), txid_of(f))
    await wr(dut, A(ch, TXDLC), f["dlc"])
    await wr(dut, A(ch, TXD0), f["d0"])
    await wr(dut, A(ch, TXD1), f["d1"])


async def check_rx(dut, ch, f):
    d0, d1 = rxdata_of(f)
    v = await peek(dut, A(ch, RXID))
    assert v == rxid_of(f), f"RXID {hex(v)} exp {hex(rxid_of(f))}"
    v = await peek(dut, A(ch, RXDLC))
    assert v == f["dlc"], f"RXDLC {v}"
    v = await peek(dut, A(ch, RXD0))
    assert v == d0, f"RXD0 {hex(v)} exp {hex(d0)}"
    v = await peek(dut, A(ch, RXD1))
    assert v == d1, f"RXD1 {hex(v)} exp {hex(d1)}"


async def check_rx_empty(dut, ch):
    for off in (RXID, RXDLC, RXD0, RXD1):
        assert await peek(dut, A(ch, off)) == 0


# ---------------------------------------------------------------- tests
@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    for ch in (0, 1):
        for off in range(0, 0x100, 4):
            exp = {MODE: 1, STATUS: 0x80, BTR: 0x11300}.get(off, 0)
            v = await peek(dut, A(ch, off))
            assert v == exp, f"ch{ch} off {hex(off)} got {hex(v)}"
    assert await peek(dut, GINT) == 0
    assert await peek(dut, VERSION) == VERSION_VAL
    for a in [0x208, 0x20C, 0x2FC, 0x300, 0x304, 0x400, 0x804, 0xF00, 0xFFC]:
        assert await peek(dut, a) == 0, hex(a)
    for a in [0x205, 0x206, 0x207, 0x1204, 0xFFFFF204, 0x80000207]:
        assert await peek(dut, a) == VERSION_VAL, hex(a)
    assert await peek(dut, 0x1108) == 0x80
    assert await peek(dut, 0xABC0010F) == 0x11300
    assert await peek(dut, 0x5000000D) == 0x11300
    assert await rd(dut, VERSION) == VERSION_VAL
    assert await rd(dut, A(1, BTR)) == 0x11300
    assert await rd(dut, A(0, MODE)) == 1
    await cycles(dut, 200)
    for ch in (0, 1):
        assert await peek(dut, A(ch, STATUS)) == 0x80
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_async_reset(dut):
    await start(dut)
    await wr(dut, A(0, INTE), 0x3FF)
    await wr(dut, A(1, ACODE), 0x1234567)
    await wr(dut, A(0, ERRCNT), 96)
    await cycles(dut, 3)
    assert int(dut.IRQ.value) == 1
    await wr(dut, A(0, MODE), 0)
    assert await peek(dut, A(0, INTE)) == 0x3FF
    dut.PADDR.value = A(0, INTE)
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, A(0, MODE)) == 1
    await FallingEdge(dut.PCLK)
    assert await peek(dut, A(1, ACODE)) == 0
    assert await peek(dut, A(0, ERRCNT)) == 0
    assert await peek(dut, A(0, STATUS)) == 0x80
    assert await peek(dut, A(0, INTF)) == 0
    await wr(dut, A(0, INTE), 0x3FF)
    assert await peek(dut, A(0, INTE)) == 0
    assert int(dut.IRQ.value) == 0
    dut.PRESETn.value = 1
    await cycles(dut, 2)
    assert await peek(dut, A(0, INTE)) == 0
    assert await peek(dut, A(0, MODE)) == 1
    assert await peek(dut, A(0, INTF)) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_register_access(dut):
    await start(dut)
    # RXIN follows the bus through two registers (reset mode)
    dut.can_rx_i.value = 0
    assert await peek(dut, A(0, STATUS)) == 0x80
    await FallingEdge(dut.PCLK)
    assert await peek(dut, A(0, STATUS)) == 0x80
    assert await peek(dut, A(1, STATUS)) == 0x80
    await FallingEdge(dut.PCLK)
    assert await peek(dut, A(0, STATUS)) == 0x00
    assert await peek(dut, A(1, STATUS)) == 0x00
    dut.can_rx_i.value = 1
    await FallingEdge(dut.PCLK)
    assert await peek(dut, A(0, STATUS)) == 0x00
    await FallingEdge(dut.PCLK)
    assert await peek(dut, A(0, STATUS)) == 0x80
    assert await peek(dut, A(1, STATUS)) == 0x80

    rng = random.Random(1234)
    for ch in (0, 1):
        o = 1 - ch
        for off, mask in [(INTE, 0x3FF), (ACODE, 0x7FFFFFFF), (AMASK, 0x7FFFFFFF),
                          (TXID, 0x7FFFFFFF), (TXDLC, 0xF), (TXD0, 0xFFFFFFFF),
                          (TXD1, 0xFFFFFFFF), (BTR, 0x3777FF)]:
            for v in [0xFFFFFFFF, rng.getrandbits(32), rng.getrandbits(32), 0]:
                await wr(dut, A(ch, off), v)
                got = await peek(dut, A(ch, off))
                assert got == v & mask, f"ch{ch} {hex(off)} wrote {hex(v)} got {hex(got)}"
                ov = await peek(dut, A(o, off))
                assert ov == (0x11300 if off == BTR else 0)
        await wr(dut, A(ch, BTR), 0x00011300)
        for off, rv in [(STATUS, 0x80), (ALC, 0), (RXID, 0), (RXDLC, 0), (RXD0, 0),
                        (RXD1, 0), (ERRCAP, 0), (CMD, 0), (0x4C, 0), (0xFC, 0), (INTF, 0)]:
            await wr(dut, A(ch, off), 0xFFFFFFFF)
            got = await peek(dut, A(ch, off))
            assert got == rv, f"ch{ch} {hex(off)} got {hex(got)}"
        assert await peek(dut, A(ch, STATUS)) == 0x80
        # ERRCNT in reset mode
        await wr(dut, A(ch, ERRCNT), 0xFFFFFFFF)
        assert await peek(dut, A(ch, ERRCNT)) == 0x00FF01FF
        assert await peek(dut, A(ch, STATUS)) == 0x780
        await wr(dut, A(ch, ERRCNT), 0)
        assert await peek(dut, A(ch, ERRCNT)) == 0
        assert await peek(dut, A(ch, STATUS)) == 0x80
        assert await peek(dut, A(ch, INTF)) == 0xE0
        await wr(dut, A(ch, INTF), 0xFFFFFFFF)
        assert await peek(dut, A(ch, INTF)) == 0
        # MODE rules
        await wr(dut, A(ch, BTR), 0x00022401)
        for wv, ev in [(0xF, 0xF), (0xE, 0xE)]:
            await wr(dut, A(ch, MODE), wv)
            assert await peek(dut, A(ch, MODE)) == ev
        await wr(dut, A(ch, BTR), 0x00012345)
        assert await peek(dut, A(ch, BTR)) == 0x00022401
        await wr(dut, A(ch, ERRCNT), 0x00050005)
        assert await peek(dut, A(ch, ERRCNT)) == 0
        for wv, ev in [(0x1, 0xF), (0x0, 0x0), (0xFFFFFFFF, 0x1), (0xFFFFFFFE, 0xE),
                       (0x1, 0xF), (0x1, 0x1)]:
            await wr(dut, A(ch, MODE), wv)
            assert await peek(dut, A(ch, MODE)) == ev, f"MODE wrote {hex(wv)}"
        await wr(dut, A(ch, BTR), 0x00011300)
        assert await peek(dut, A(ch, BTR)) == 0x11300

    # decode / alias
    await wr(dut, 0xABCDE01F, 0x155)
    assert await peek(dut, A(0, INTE)) == 0x155
    assert await peek(dut, A(1, INTE)) == 0
    for a in [0x31C, 0x21C, 0xE1C, 0x41C]:
        await wr(dut, a, 0x3FF)
    assert await peek(dut, A(0, INTE)) == 0x155
    assert await peek(dut, A(1, INTE)) == 0
    assert await peek(dut, 0x21C) == 0
    assert await peek(dut, 0x31C) == 0
    await wr(dut, 0x7711E, 0x2AA)
    assert await peek(dut, A(1, INTE)) == 0x2AA
    assert await peek(dut, A(0, INTE)) == 0x155
    await wr(dut, VERSION, 0)
    await wr(dut, GINT, 0xFFFFFFFF)
    assert await peek(dut, VERSION) == VERSION_VAL
    assert await peek(dut, GINT) == 0
    assert await rd(dut, A(0, INTE)) == 0x155
    # non-write APB cycles
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = A(0, INTE)
    dut.PWDATA.value = 0x2AA
    await cycles(dut, 2)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await cycles(dut, 1)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    await cycles(dut, 1)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await peek(dut, A(0, INTE)) == 0x155
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def test_error_state_flags(dut):
    await start(dut)
    seq = [(95, 0), (96, 0), (95, 95), (0, 96), (0, 127), (0, 128), (127, 0), (128, 0),
           (255, 0), (256, 0), (511, 255), (0, 0), (300, 0), (263, 127), (0, 0)]
    for ch in (0, 1):
        await wr(dut, A(ch, INTE), 0xE0)
        pew = pep = pbo = 0
        for tec, rec in seq:
            ew = int(tec >= 96 or rec >= 96)
            ep = int(tec >= 128 or rec >= 128)
            bo = int(tec >= 256)
            await wr(dut, A(ch, ERRCNT), tec | (rec << 16))
            assert await peek(dut, A(ch, ERRCNT)) == tec | (rec << 16)
            assert await peek(dut, A(ch, STATUS)) == 0x80 | (ew << 8) | (ep << 9) | (bo << 10)
            assert await peek(dut, A(ch, INTF)) == 0
            assert int(dut.IRQ.value) == 0
            await FallingEdge(dut.PCLK)
            fl = (int(ew != pew) << 5) | (int(ep != pep) << 6) | (int(bo != pbo) << 7)
            assert await peek(dut, A(ch, INTF)) == fl, f"tec {tec} rec {rec}"
            assert await peek(dut, GINT) == ((1 << ch) if fl else 0)
            assert int(dut.IRQ.value) == 0
            await FallingEdge(dut.PCLK)
            assert int(dut.IRQ.value) == (1 if fl else 0)
            await wr(dut, A(ch, INTF), 0x3FF)
            assert await peek(dut, A(ch, INTF)) == 0
            assert await peek(dut, GINT) == 0
            assert int(dut.IRQ.value) == (1 if fl else 0)
            await FallingEdge(dut.PCLK)
            assert int(dut.IRQ.value) == 0
            pew, pep, pbo = ew, ep, bo
        # set wins over clear
        await wr(dut, A(ch, ERRCNT), 96)
        await wr1(dut, A(ch, INTF), 0x20)
        assert await peek(dut, A(ch, INTF)) == 0x20
        await wr(dut, A(ch, INTF), 0x20)
        assert await peek(dut, A(ch, INTF)) == 0
        await wr(dut, A(ch, ERRCNT), 0)
        await cycles(dut, 1)
        await wr(dut, A(ch, INTF), 0x3FF)
        await wr(dut, A(ch, ERRCNT), 300)
        await cycles(dut, 1)
        assert await peek(dut, A(ch, INTF)) == 0xE0
        await wr(dut, A(ch, INTF), 0x40)
        assert await peek(dut, A(ch, INTF)) == 0xA0
        await wr(dut, A(ch, INTE), 0x40)
        assert await peek(dut, GINT) == 0
        await cycles(dut, 1)
        assert int(dut.IRQ.value) == 0
        await wr(dut, A(ch, INTE), 0x80)
        assert await peek(dut, GINT) == (1 << ch)
        await wr(dut, A(ch, INTF), 0x180)
        assert await peek(dut, A(ch, INTF)) == 0x20
        await wr(dut, A(ch, INTF), 0x20)
        assert await peek(dut, A(ch, INTF)) == 0
        await wr(dut, A(ch, ERRCNT), 0)
        await cycles(dut, 1)
        await wr(dut, A(ch, INTF), 0x3FF)
        await wr(dut, A(ch, INTE), 0)
        assert await peek(dut, A(ch, INTF)) == 0
        await cycles(dut, 2)
        assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_txreq_abort_lom(dut):
    await start(dut)
    mon = Mon(dut)
    await wr(dut, A(0, INTE), 0x100)
    await wr(dut, A(0, CMD), 1)
    assert await peek(dut, A(0, STATUS)) == 0x80
    W = await wr(dut, A(0, MODE), 0x2)
    assert await peek(dut, A(0, MODE)) == 0x2
    await wr(dut, A(0, TXID), 0x12345678)
    assert await peek(dut, A(0, TXID)) == 0x12345678
    await wr(dut, A(0, CMD), 1)
    assert (await peek(dut, A(0, STATUS))) & 0x3C == 0x04
    await wr(dut, A(0, TXID), 0x0BADBEEF)
    await wr(dut, A(0, TXDLC), 5)
    await wr(dut, A(0, TXD0), 0x11111111)
    await wr(dut, A(0, TXD1), 0x22222222)
    assert await peek(dut, A(0, TXID)) == 0x12345678
    assert await peek(dut, A(0, TXDLC)) == 0
    assert await peek(dut, A(0, TXD0)) == 0
    assert await peek(dut, A(0, TXD1)) == 0
    await wait_until(dut, W + 96)
    assert await peek(dut, A(0, STATUS)) == 0x84
    await wait_until(dut, W + 97)
    assert await peek(dut, A(0, STATUS)) == 0x100C4
    await cycles(dut, 500)
    assert await peek(dut, A(0, STATUS)) == 0x100C4
    await wr(dut, A(0, CMD), 2)
    assert await peek(dut, A(0, STATUS)) == 0x100C0
    assert await peek(dut, A(0, INTF)) == 0x100
    assert await peek(dut, GINT) == 1
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    await wr(dut, A(0, INTF), 0x100)
    assert await peek(dut, A(0, INTF)) == 0
    await wr(dut, A(0, CMD), 2)
    assert await peek(dut, A(0, INTF)) == 0
    assert (await peek(dut, A(0, STATUS))) & 0x3C == 0
    await wr(dut, A(0, CMD), 3)
    assert (await peek(dut, A(0, STATUS))) & 0x3C == 0x04
    assert await peek(dut, A(0, INTF)) == 0
    await wr(dut, A(0, CMD), 3)
    assert (await peek(dut, A(0, STATUS))) & 0x3C == 0
    assert await peek(dut, A(0, INTF)) == 0x100
    await wr(dut, A(0, INTF), 0x3FF)
    await wr(dut, A(0, TXID), 0x2AAAAAAA)
    assert await peek(dut, A(0, TXID)) == 0x2AAAAAAA
    await wr(dut, A(0, CMD), 1)
    assert (await peek(dut, A(0, STATUS))) & 0x3C == 0x04
    await wr(dut, A(0, MODE), 0x3)
    assert await peek(dut, A(0, MODE)) == 0x3
    assert await peek(dut, A(0, STATUS)) == 0x80
    assert await peek(dut, A(0, INTF)) == 0
    await wr(dut, A(0, CMD), 1)
    assert await peek(dut, A(0, STATUS)) == 0x80
    await wr(dut, A(0, ERRCNT), 256)
    await cycles(dut, 1)
    await wr(dut, A(0, INTF), 0x3FF)
    await wr(dut, A(0, MODE), 0x2)
    assert await peek(dut, A(0, MODE)) == 0x2
    await wr(dut, A(0, CMD), 1)
    assert await peek(dut, A(0, STATUS)) == 0x780
    await wr(dut, A(0, CMD), 7)
    assert await peek(dut, A(0, STATUS)) == 0x780
    assert await peek(dut, A(0, INTF)) == 0
    await wr(dut, A(0, MODE), 0x3)
    k = now_edge()
    expect(mon.c0, 3, k + 1, 1, "c0")
    expect(mon.c1, 3, k + 1, 1, "c1")


@cocotb.test()
async def test_tx_frames(dut):
    await start(dut)
    mon = Mon(dut)
    frames = [
        mkf(0, 0, (0x0F0 << 18) | 0x2ABCD, 8, 0x7F00FF01, 0xFFFFFF80),
        mkf(1, 0, 0x1F0F3C5A, 15, 0x11223344, 0x55667788),
        mkf(1, 1, 0x00000007, 5, 0xDEADBEEF, 0xCAFEF00D),
        mkf(0, 1, 0x7EF << 18, 0),
        mkf(0, 0, 0x001 << 18, 3, 0xAABBCCDD, 0x99),
    ]
    W1 = await wr(dut, A(1, MODE), 0)
    await wr(dut, A(0, INTE), 0x2)
    await wr(dut, A(1, INTE), 0x1)
    f = frames[0]
    await load_tx(dut, 0, f)
    W0 = await wr(dut, A(0, MODE), 0)
    assert W0 - W1 < 40
    await wr(dut, A(0, CMD), 1)
    st = stuff(build_frame(f))
    n = len(st)
    bits = sbits(st) + [1]
    sofe = W0 + 108

    def pin(m):
        if m < sofe:
            return 1
        return bits[(m - sofe) // 9]

    while now_edge() <= W0 + 125:
        k = now_edge()
        v = await peek(dut, A(0, STATUS))
        if k < W0 + 97:
            fst = 0
        elif k < W0 + 106:
            fst = 1
        elif k < W0 + 115:
            fst = 2
        else:
            fst = 3
        act = 1 if k >= W0 + 106 else 0
        exp = (fst << 16) | (pin(k - 2) << 7) | (int(fst == 1) << 6) | (act << 5) | (act << 4) | 0x4
        assert v == exp, f"STATUS at W0+{k - W0}: {hex(v)} exp {hex(exp)}"
        await FallingEdge(dut.PCLK)
    rx_e = None
    tx_e = None
    for _ in range(4000):
        g = await peek(dut, GINT)
        k = now_edge()
        if (g & 2) and rx_e is None:  # FIX: RX is on ch1 -> GINT bit 1 (spec l.68)
            rx_e = k
        if (g & 1) and tx_e is None:  # FIX: TX is on ch0 -> GINT bit 0
            tx_e = k
        if rx_e is not None and tx_e is not None:
            break
        await FallingEdge(dut.PCLK)
    assert rx_e is not None and tx_e is not None
    bp = sofe + 9 * (n + 1)
    assert bp + 70 <= rx_e <= bp + 74, f"RXI at bp+{rx_e - bp}"
    assert bp + 78 <= tx_e <= bp + 82, f"TXI at bp+{tx_e - bp}"
    check_bits(mon.c0, sofe, bits, "frame0")
    expect(mon.c0, W0, sofe, 1, "c0 pre")
    expect(mon.c1, W1, bp + 2, 1, "c1 pre")
    expect(mon.c1, bp + 2, bp + 11, 0, "c1 ack")
    assert mon.c1[bp + 11] == 1

    for idx in range(len(frames)):
        f = frames[idx]
        if idx > 0:
            await load_tx(dut, 0, f)
            Et = await wr(dut, A(0, CMD), 1)
            await poll(dut, A(0, INTF), 0x2, 0x2, 4000)
            k = now_edge()
            sofe = None
            for m in range(Et, k):
                if mon.c0[m] == 0:
                    sofe = m
                    break
            assert sofe is not None
            assert 1 <= sofe - Et <= 13
            st = stuff(build_frame(f))
            n = len(st)
            bits = sbits(st) + [1]
            bp = sofe + 9 * (n + 1)
            check_bits(mon.c0, sofe, bits, f"frame{idx}")
            expect(mon.c1, Et, bp + 2, 1, "c1 pre")
            expect(mon.c1, bp + 2, bp + 11, 0, "c1 ack")
        await poll(dut, A(0, STATUS), 0xF0000, 0x10000, 500)
        await poll(dut, A(1, STATUS), 0xF0000, 0x10000, 500)
        assert await peek(dut, A(0, STATUS)) == 0x100C0
        assert await peek(dut, A(1, STATUS)) == 0x110C1
        assert await peek(dut, A(0, INTF)) == 0x2
        assert await peek(dut, A(1, INTF)) == 0x1
        for ch in (0, 1):
            assert await peek(dut, A(ch, ERRCNT)) == 0
            assert await peek(dut, A(ch, ERRCAP)) == 0
            assert await peek(dut, A(ch, ALC)) == 0
        await check_rx(dut, 1, f)
        await check_rx_empty(dut, 0)
        await wr(dut, A(1, CMD), 4)
        assert await peek(dut, A(1, STATUS)) == 0x100C0
        await check_rx_empty(dut, 1)
        await wr(dut, A(0, INTF), 0x3FF)
        await wr(dut, A(1, INTF), 0x3FF)
        k = now_edge()
        expect(mon.c0, bp, k + 1, 1, "c0 post")
        expect(mon.c1, bp + 11, k + 1, 1, "c1 post")


@cocotb.test()
async def test_loopback_fifo_filter(dut):
    await start(dut)
    mon = Mon(dut)
    await wr(dut, A(0, MODE), 0x5)
    assert await peek(dut, A(0, MODE)) == 0x5
    await wr(dut, A(1, MODE), 0)
    await wr(dut, A(0, MODE), 0x4)
    assert await peek(dut, A(0, MODE)) == 0x4
    rng = random.Random(7)
    frames = []
    for i in range(5):
        ide = rng.randrange(2)
        frames.append(mkf(ide, int(i == 2), rng.getrandbits(29), rng.randrange(16),
                          rng.getrandbits(32), rng.getrandbits(32)))
    frames[0]["dlc"] = 8
    frames[1]["dlc"] = 12
    for i, f in enumerate(frames):
        await load_tx(dut, 0, f)
        await wr(dut, A(0, CMD), 1)
        await poll(dut, A(0, INTF), 0x2, 0x2, 4000)
        v = await peek(dut, A(0, INTF))
        assert v == (0x3 if i < 4 else 0xA), f"frame {i} INTF {hex(v)}"
        lvl = min(i + 1, 4)
        s = await peek(dut, A(0, STATUS))
        assert s & 0x7007 == (lvl << 12) | 1 | (2 if lvl == 4 else 0)
        await wr(dut, A(0, INTF), 0x3FF)
        await poll(dut, A(0, STATUS), 0xF0000, 0x10000, 500)
    assert await peek(dut, A(1, STATUS)) == 0x100C0
    assert await peek(dut, A(1, INTF)) == 0
    assert await peek(dut, A(1, ERRCNT)) == 0
    assert await peek(dut, A(0, ERRCNT)) == 0
    assert await peek(dut, A(0, ERRCAP)) == 0
    for i in range(4):
        await check_rx(dut, 0, frames[i])
        await wr(dut, A(0, CMD), 4)
        s = await peek(dut, A(0, STATUS))
        assert (s >> 12) & 7 == 3 - i
    await check_rx_empty(dut, 0)
    await wr(dut, A(0, CMD), 4)
    assert (await peek(dut, A(0, STATUS))) & 0x7003 == 0

    fX = mkf(1, 0, 0x1234567, 2, 0xABCD)
    fY = mkf(0, 0, 0x123 << 18, 1, 0x5)

    async def send(f, accepted):
        await load_tx(dut, 0, f)
        await wr(dut, A(0, CMD), 1)
        await poll(dut, A(0, INTF), 0x2, 0x2, 4000)
        v = await peek(dut, A(0, INTF))
        assert v == (0x3 if accepted else 0x2), f"INTF {hex(v)} accepted {accepted}"
        await wr(dut, A(0, INTF), 0x3FF)
        await poll(dut, A(0, STATUS), 0xF0000, 0x10000, 500)
        s = await peek(dut, A(0, STATUS))
        assert (s >> 12) & 7 == (1 if accepted else 0)
        if accepted:
            await check_rx(dut, 0, f)
            await wr(dut, A(0, CMD), 4)

    await wr(dut, A(0, ACODE), rxid_of(fX))
    await wr(dut, A(0, AMASK), 0x7FFFFFFF)
    await send(fY, False)
    await send(fX, True)
    await wr(dut, A(0, ACODE), 0)
    await wr(dut, A(0, AMASK), 1 << 30)
    await send(fX, False)
    await send(fY, True)
    await wr(dut, A(0, ACODE), rxid_of(fX) ^ 1)
    await wr(dut, A(0, AMASK), 0x7FFFFFFE)
    await send(fX, True)
    await wr(dut, A(0, AMASK), 0x7FFFFFFF)
    await send(fX, False)
    k = now_edge()
    expect(mon.c0, 3, k + 1, 1, "c0 loopback")
    expect(mon.c1, 3, k + 1, 1, "c1")


@cocotb.test()
async def test_arbitration(dut):
    await start(dut)
    cases = [
        (mkf(0, 0, 0x100 << 18, 1, 0x11), mkf(0, 0, 0x101 << 18, 2, 0x2222)),
        (mkf(0, 0, 0x123 << 18, 0), mkf(1, 0, (0x123 << 18) | 0x15555, 1, 0x33)),
        (mkf(1, 0, 0x0ABCDEF0, 1, 0x44), mkf(1, 1, 0x0ABCDEF0, 1)),
        (mkf(1, 0, 0x0, 0), mkf(1, 0, 0x1, 0)),
        (mkf(0, 1, 0x200 << 18, 2), mkf(1, 0, 0x200 << 18, 1, 0x55)),
        (mkf(0, 0, 0x400 << 18, 1, 0x66), mkf(0, 0, 0x3FF << 18, 1, 0x77)),
        (mkf(1, 0, 0x12345658, 3, 0x123456), mkf(1, 0, 0x12345678, 3, 0x654321)),
        (mkf(0, 0, 0x155 << 18, 1, 0x1), mkf(0, 1, 0x155 << 18, 1)),
    ]
    for f0, f1 in cases:
        await hard_reset(dut)
        for ch in (0, 1):
            await wr(dut, A(ch, BTR), 0x00011700)
        await load_tx(dut, 0, f0)
        await load_tx(dut, 1, f1)
        await wr(dut, A(1, MODE), 0)
        await wr(dut, A(0, MODE), 0)
        await wr(dut, A(1, CMD), 1)
        await wr(dut, A(0, CMD), 1)
        await poll(dut, A(0, STATUS), 0x4, 0, 9000, step=8)
        await poll(dut, A(1, STATUS), 0x4, 0, 9000, step=8)
        await poll(dut, A(0, STATUS), 0xF0000, 0x10000, 800, step=4)
        await poll(dut, A(1, STATUS), 0xF0000, 0x10000, 800, step=4)
        b0 = [b for b, _ in build_frame(f0)][1:]
        b1 = [b for b, _ in build_frame(f1)][1:]
        d = 0
        while b0[d] == b1[d]:
            d += 1
        assert d <= 31
        loser = 0 if b0[d] == 1 else 1
        winner = 1 - loser
        fw = f0 if winner == 0 else f1
        fl = f0 if loser == 0 else f1
        assert await peek(dut, A(loser, ALC)) == 0x80 | d
        assert await peek(dut, A(winner, ALC)) == 0
        assert await peek(dut, A(loser, INTF)) == 0x13
        assert await peek(dut, A(winner, INTF)) == 0x03
        for ch in (0, 1):
            assert await peek(dut, A(ch, ERRCNT)) == 0
            assert await peek(dut, A(ch, ERRCAP)) == 0
            assert await peek(dut, A(ch, STATUS)) == 0x110C1
        await check_rx(dut, loser, fw)
        await check_rx(dut, winner, fl)
        assert await rd(dut, A(loser, ALC)) == 0x80 | d
        assert await peek(dut, A(loser, ALC)) == d
        assert await rd(dut, A(loser, ALC)) == d
        assert await peek(dut, A(loser, ALC)) == d


@cocotb.test()
async def test_ack_error_abort_passive(dut):
    await start(dut)
    mon = Mon(dut)
    f = mkf(0, 0, 0x2D3 << 18, 1, 0x5A)
    st = stuff(build_frame(f))
    n = len(st)
    bits = sbits(st) + [1]
    await load_tx(dut, 0, f)
    W = await wr(dut, A(0, MODE), 0)
    await wr(dut, A(0, CMD), 1)
    sofe = W + 108
    S = sofe + 9 * (n + 1) + 7
    e = await poll(dut, A(0, INTF), 0x4, 0x4, 3000)
    assert e == S, f"ACK error at {e - S}"
    await FallingEdge(dut.PCLK)
    assert await peek(dut, A(0, ERRCNT)) == 8
    assert await peek(dut, A(0, ERRCAP)) == 0xC
    s = await peek(dut, A(0, STATUS))
    assert (s >> 16) & 0xF == 10
    assert s & 0x3C == 0x24
    await wr(dut, A(0, INTF), 0x3FF)
    e = await poll(dut, A(0, STATUS), 0x10, 0x10, 400)
    assert e == S + 153, f"TXACT at S+{e - S}"
    await wr(dut, A(0, CMD), 2)
    s = await peek(dut, A(0, STATUS))
    assert s & 0x3C == 0x3C
    assert await peek(dut, A(0, INTF)) == 0
    S2 = S + 155 + 9 * (n + 1) + 7
    e = await poll(dut, A(0, INTF), 0x4, 0x4, 3000)
    assert e == S2
    assert await peek(dut, A(0, INTF)) == 0x104
    s = await peek(dut, A(0, STATUS))
    assert s & 0x1C == 0
    assert s & 0x20 == 0x20
    assert await peek(dut, A(0, ERRCNT)) == 16
    await cycles(dut, 2000)
    s = await peek(dut, A(0, STATUS))
    assert s & 0x3C == 0
    assert (s >> 16) & 0xF == 1
    assert await peek(dut, A(0, INTF)) == 0x104
    assert await peek(dut, A(0, ERRCNT)) == 16
    k = now_edge()
    check_bits(mon.c0, sofe, bits, "attempt1")
    expect(mon.c0, sofe + 9 * (n + 1), S + 2, 1, "ack1")
    expect(mon.c0, S + 2, S + 56, 0, "flag1")
    expect(mon.c0, S + 56, S + 155, 1, "gap1")
    check_bits(mon.c0, S + 155, bits, "attempt2")
    expect(mon.c0, S + 155 + 9 * (n + 1), S2 + 2, 1, "ack2")
    expect(mon.c0, S2 + 2, S2 + 56, 0, "flag2")
    expect(mon.c0, S2 + 56, k + 1, 1, "after abort")
    expect(mon.c1, W, k + 1, 1, "c1")

    # error passive part
    await wr(dut, A(0, MODE), 1)
    await wr(dut, A(0, ERRCNT), 120)
    await cycles(dut, 1)
    await wr(dut, A(0, INTF), 0x3FF)
    W = await wr(dut, A(0, MODE), 0)
    await wr(dut, A(0, CMD), 1)
    Sa = W + 108 + 9 * (n + 1) + 7
    e = await poll(dut, A(0, INTF), 0x4, 0x4, 3000)
    assert e == Sa
    await cycles(dut, 2)
    assert await peek(dut, A(0, INTF)) == 0x44
    assert await peek(dut, A(0, ERRCNT)) == 128
    assert (await peek(dut, A(0, STATUS))) & 0x700 == 0x300
    await wr(dut, A(0, INTF), 0x3FF)
    Sb = Sa + 227 + 9 * (n + 1) + 7
    e = await poll(dut, A(0, INTF), 0x4, 0x4, 3000)
    assert e == Sb, f"passive retry error at Sb{e - Sb:+d}"
    await cycles(dut, 2)
    assert await peek(dut, A(0, INTF)) == 0x4
    assert await peek(dut, A(0, ERRCNT)) == 128
    assert await peek(dut, A(0, ERRCAP)) == 0xC
    await wr(dut, A(0, INTF), 0x3FF)
    Sc = Sb + 227 + 9 * (n + 1) + 7
    e = await poll(dut, A(0, INTF), 0x4, 0x4, 3000)
    assert e == Sc
    dut.can_rx_i.value = 0
    await wait_until(dut, Sc + 6)
    assert await peek(dut, A(0, ERRCNT)) == 128
    await wait_until(dut, Sc + 7)
    dut.can_rx_i.value = 1
    await wait_until(dut, Sc + 12)
    assert await peek(dut, A(0, ERRCNT)) == 136
    check_bits(mon.c0, W + 108, bits, "pa1")
    expect(mon.c0, Sa + 2, Sa + 56, 0, "flag active")
    expect(mon.c0, Sa + 56, Sa + 227, 1, "suspend gap")
    check_bits(mon.c0, Sa + 227, bits, "pa2")
    expect(mon.c0, Sa + 227 + 9 * (n + 1), Sb + 227, 1, "passive gap")
    check_bits(mon.c0, Sb + 227, bits, "pa3")
    await wr(dut, A(0, MODE), 1)


@cocotb.test()
async def test_bus_off_recovery(dut):
    await start(dut)
    await wr(dut, A(0, ERRCNT), 256 | (200 << 16))
    assert await peek(dut, A(0, STATUS)) == 0x780
    await cycles(dut, 1)
    await wr(dut, A(0, INTF), 0x3FF)
    W = await wr(dut, A(0, MODE), 0)
    await wr(dut, A(0, CMD), 1)
    assert (await peek(dut, A(0, STATUS))) & 0x4 == 0
    base = 256 | (200 << 16)
    await wait_until(dut, W + 96)
    assert await peek(dut, A(0, ERRCNT)) == base
    await wait_until(dut, W + 97)
    assert await peek(dut, A(0, ERRCNT)) == base | (1 << 24)
    assert await peek(dut, A(0, STATUS)) == 0x780
    await wait_until(dut, W + 195)
    assert await peek(dut, A(0, ERRCNT)) == base | (1 << 24)
    await wait_until(dut, W + 196)
    assert await peek(dut, A(0, ERRCNT)) == base | (2 << 24)
    await wr(dut, A(0, MODE), 1)
    assert await peek(dut, A(0, ERRCNT)) == base
    await cycles(dut, 30)
    assert await peek(dut, A(0, ERRCNT)) == base
    assert await peek(dut, A(0, INTF)) == 0
    W2 = await wr(dut, A(0, MODE), 0)
    await wait_until(dut, W2 + 12570)
    assert await peek(dut, A(0, ERRCNT)) == base | (126 << 24)
    await wait_until(dut, W2 + 12571)
    assert await peek(dut, A(0, ERRCNT)) == base | (127 << 24)
    await wait_until(dut, W2 + 12669)
    assert await peek(dut, A(0, ERRCNT)) == base | (127 << 24)
    assert await peek(dut, A(0, STATUS)) == 0x780
    assert await peek(dut, A(0, INTF)) == 0
    await wait_until(dut, W2 + 12670)
    assert await peek(dut, A(0, ERRCNT)) == 0
    assert await peek(dut, A(0, STATUS)) == 0x100C0
    assert await peek(dut, A(0, INTF)) == 0
    await FallingEdge(dut.PCLK)
    assert await peek(dut, A(0, INTF)) == 0xE0
    await wr(dut, A(0, CMD), 1)
    assert (await peek(dut, A(0, STATUS))) & 0x4 == 0x4
    await wr(dut, A(0, MODE), 1)
    assert (await peek(dut, A(0, STATUS))) & 0x3C == 0


@cocotb.test()
async def test_bit_error(dut):
    await start(dut)
    mon = Mon(dut)
    f = mkf(0, 0, 0x555 << 18, 2, 0xFFFF)
    st = stuff(build_frame(f))
    bits = sbits(st)
    j = None
    for i in range(1, len(st)):
        if st[i][1] == "data" and bits[i] == 1 and bits[i - 1] == 1:
            j = i
            break
    assert j is not None
    # part 1: TEC 248 -> bus off
    await wr(dut, A(0, ERRCNT), 248)
    await load_tx(dut, 0, f)
    await wr(dut, A(0, INTF), 0x3FF)
    W0 = await wr(dut, A(0, MODE), 0)
    await wr(dut, A(0, CMD), 1)
    sofe = W0 + 108
    base = sofe + 9 * j
    await wait_until(dut, base)
    dut.can_rx_i.value = 0
    await wait_until(dut, base + 6)
    assert (await peek(dut, A(0, STATUS))) & 0x400 == 0
    await wait_until(dut, base + 8)
    s = await peek(dut, A(0, STATUS))
    dut.can_rx_i.value = 1
    assert s & 0x700 == 0x700
    assert s & 0xF003C == 0
    await cycles(dut, 4)
    assert await peek(dut, A(0, ERRCNT)) == 256
    assert await peek(dut, A(0, ERRCAP)) == 0x9
    assert await peek(dut, A(0, INTF)) == 0x84
    await cycles(dut, 300)
    k = now_edge()
    check_bits(mon.c0, sofe, bits[:j], "pre-error")
    expect(mon.c0, base, k + 1, 1, "bus off pin")

    # part 2: TEC 0 -> active error flag, retransmission acknowledged by ch1
    await hard_reset(dut)
    await wr(dut, A(1, MODE), 0)
    await load_tx(dut, 0, f)
    W0 = await wr(dut, A(0, MODE), 0)
    await wr(dut, A(0, CMD), 1)
    sofe = W0 + 108
    base = sofe + 9 * j
    await wait_until(dut, base)
    dut.can_rx_i.value = 0
    await wait_until(dut, base + 8)
    dut.can_rx_i.value = 1
    await wait_until(dut, base + 20)
    assert await peek(dut, A(0, ERRCNT)) == 8
    assert await peek(dut, A(0, ERRCAP)) == 0x9
    await poll(dut, A(0, INTF), 0x2, 0x2, 4000)
    await cycles(dut, 2)
    assert await peek(dut, A(0, ERRCNT)) == 7
    assert await peek(dut, A(0, ERRCAP)) == 0x9
    await poll(dut, A(1, STATUS), 0xF0000, 0x10000, 500)
    assert (await peek(dut, A(1, STATUS))) & 0x7003 == 0x1001
    await check_rx(dut, 1, f)
    check_bits(mon.c0, sofe, bits[:j], "pre-error2")
    expect(mon.c0, base + 12, base + 56, 0, "active flag")


async def bfm_send(dut, bits):
    k0 = now_edge()
    for j, b in enumerate(bits):
        if j:
            await wait_until(dut, k0 + 9 * j)
        dut.can_rx_i.value = b
    await wait_until(dut, k0 + 9 * len(bits))
    dut.can_rx_i.value = 1
    return k0


@cocotb.test()
async def test_rx_bfm(dut):
    await start(dut)
    mon = Mon(dut)
    W = await wr(dut, A(1, MODE), 0)
    await wait_until(dut, W + 120)
    assert await peek(dut, A(1, STATUS)) == 0x100C0
    tail = [1, 1, 1] + [1] * 7 + [1] * 3

    async def idle1():
        await poll(dut, A(1, STATUS), 0xF0000, 0x10000, 3000)
        await cycles(dut, 20)

    async def chk(intf, rec, errcap, lvl):
        v = await peek(dut, A(1, INTF))
        assert v == intf, f"INTF {hex(v)} exp {hex(intf)}"
        v = await peek(dut, A(1, ERRCNT))
        assert v == rec << 16, f"ERRCNT {hex(v)} exp REC {rec}"
        assert await peek(dut, A(1, ERRCAP)) == errcap
        s = await peek(dut, A(1, STATUS))
        assert (s >> 12) & 7 == lvl
        await wr(dut, A(1, INTF), 0x3FF)

    # A: valid standard frame, DLC 10, r0 recessive
    fa = mkf(0, 0, 0x3A5 << 18, 10, 0x89ABCDEF, 0x01234567)
    st = stuff(build_frame(fa, r0=1))
    n = len(st)
    k0 = await bfm_send(dut, sbits(st) + tail)
    await idle1()
    bp = k0 + 9 * (n + 1)
    expect(mon.c1, k0, bp + 2, 1, "A pre")
    expect(mon.c1, bp + 2, bp + 11, 0, "A ack")
    expect(mon.c1, bp + 11, now_edge() + 1, 1, "A post")
    await check_rx(dut, 1, fa)
    await chk(0x1, 0, 0, 1)

    # B: stuff error, dominant held after the flag
    k0 = await bfm_send(dut, [0] * 15 + [1] * 20)
    await idle1()
    assert zero_runs(mon.c1, k0, now_edge() + 1) == [54]
    await chk(0x4, 9, 2, 1)

    # C: valid extended remote frame with r1/r0 recessive
    fc = mkf(1, 1, 0x1ABCDE, 0)
    st = stuff(build_frame(fc, r0=1, r1=1))
    k0 = await bfm_send(dut, sbits(st) + tail)
    await idle1()
    assert zero_runs(mon.c1, k0, now_edge() + 1) == [9]
    await chk(0x1, 8, 2, 2)

    # D: CRC error
    fd = mkf(0, 0, 0x111 << 18, 2, 0x1234)
    st = stuff(build_frame(fd, crc_flip=1))
    n = len(st)
    k0 = await bfm_send(dut, sbits(st) + tail + [1] * 10)
    await idle1()
    bp = k0 + 9 * (n + 1)
    expect(mon.c1, k0, bp + 12, 1, "D no ack")
    assert zero_runs(mon.c1, k0, now_edge() + 1) == [54]
    await chk(0x4, 9, 5, 2)

    # E: form error (dominant CRC delimiter)
    fe = mkf(1, 0, 0x0F0F0F0, 1, 0xA5)
    st = stuff(build_frame(fe))
    k0 = await bfm_send(dut, sbits(st) + [0] + [1] * 30)
    await idle1()
    assert zero_runs(mon.c1, k0, now_edge() + 1) == [54]
    await chk(0x4, 10, 3, 2)

    # F: valid frame followed by a dominant 1st intermission bit
    ff = mkf(0, 0, 0x0AA << 18, 2, 0xBEEF)
    st = stuff(build_frame(ff))
    k0 = await bfm_send(dut, sbits(st) + [1, 1, 1] + [1] * 7 + [0] + [1] * 25)
    await idle1()
    assert zero_runs(mon.c1, k0, now_edge() + 1) == [9, 54]
    await chk(0x201, 9, 3, 3)

    # requested overload frames with OVLEN and a full FIFO
    await wr(dut, A(1, MODE), 0x1)
    W = await wr(dut, A(1, MODE), 0x8)
    assert await peek(dut, A(1, MODE)) == 0x8
    await wait_until(dut, W + 120)
    assert (await peek(dut, A(1, STATUS))) & 0xF0000 == 0x10000
    fg = mkf(0, 1, 0x7F0 << 18, 4)
    st = stuff(build_frame(fg))
    k0 = await bfm_send(dut, sbits(st) + tail)
    await cycles(dut, 300)
    await idle1()
    assert zero_runs(mon.c1, k0, now_edge() + 1) == [9, 54, 54]
    await chk(0x201, 8, 3, 4)
    fh = mkf(1, 0, 0x1FFFFFFF, 8, 0, 0xFFFFFFFF)
    st = stuff(build_frame(fh))
    k0 = await bfm_send(dut, sbits(st) + tail)
    await cycles(dut, 300)
    await idle1()
    assert zero_runs(mon.c1, k0, now_edge() + 1) == [9, 54, 54]
    await chk(0x208, 7, 3, 4)
    for fx in (fa, fc, ff, fg):
        await check_rx(dut, 1, fx)
        await wr(dut, A(1, CMD), 4)
    await check_rx_empty(dut, 1)
    assert (await peek(dut, A(1, STATUS))) & 0x7003 == 0
    k = now_edge()
    expect(mon.c0, 3, k + 1, 1, "c0 stays recessive")
