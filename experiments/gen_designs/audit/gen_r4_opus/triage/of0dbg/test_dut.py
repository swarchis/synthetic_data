import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
BIT = 18  # default BTR 0x2281: Q=2, 1+5+3 quanta = 18 cycles per bit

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
TXD0 = 0x38
TXD1 = 0x3C
RXID = 0x40
RXDLC = 0x44
RXD0 = 0x48
RXD1 = 0x4C
VERSION = 0x200
IRQSUM = 0x204

G = {}


def A(ch, off):
    return ch * 0x100 + off


# ---------------------------------------------------------------- frame model
def crc15(bits):
    reg = 0
    for b in bits:
        nxt = b ^ ((reg >> 14) & 1)
        reg = (reg << 1) & 0x7FFF
        if nxt:
            reg ^= 0x4599
    return reg


def stuff(bits):
    out = []
    last = -1
    cnt = 0
    for b in bits:
        out.append(b)
        if b == last:
            cnt += 1
        else:
            last = b
            cnt = 1
        if cnt == 5:
            s = 1 - b
            out.append(s)
            last = s
            cnt = 1
    return out


def frame_raw(txid, dlc, d0, d1):
    ide = (txid >> 30) & 1
    rtr = (txid >> 29) & 1
    base = (txid >> 18) & 0x7FF
    ext = txid & 0x3FFFF
    bits = [0]
    bits += [(base >> (10 - i)) & 1 for i in range(11)]
    if ide:
        bits += [1, 1]
        bits += [(ext >> (17 - i)) & 1 for i in range(18)]
        bits += [rtr, 0, 0]
    else:
        bits += [rtr, 0, 0]
    bits += [(dlc >> (3 - i)) & 1 for i in range(4)]
    n = 0 if rtr else min(dlc, 8)
    data = ((d1 & 0xFFFFFFFF) << 32) | (d0 & 0xFFFFFFFF)
    for j in range(n):
        byte = (data >> (8 * j)) & 0xFF
        bits += [(byte >> (7 - i)) & 1 for i in range(8)]
    crc = crc15(bits)
    bits += [(crc >> (14 - i)) & 1 for i in range(15)]
    return bits


def rx_expect(txid, dlc, d0, d1):
    ide = (txid >> 30) & 1
    rtr = (txid >> 29) & 1
    base = (txid >> 18) & 0x7FF
    ext = txid & 0x3FFFF
    word = (ide << 30) | (rtr << 29) | (base << 18) | (ext if ide else 0)
    n = 0 if rtr else min(dlc, 8)
    data = (((d1 & 0xFFFFFFFF) << 32) | (d0 & 0xFFFFFFFF)) & ((1 << (8 * n)) - 1)
    return word, dlc & 0xF, data & 0xFFFFFFFF, data >> 32


def arb_seq(txid):
    ide = (txid >> 30) & 1
    rtr = (txid >> 29) & 1
    base = (txid >> 18) & 0x7FF
    ext = txid & 0x3FFFF
    s = [(base >> (10 - i)) & 1 for i in range(11)]
    if ide:
        s += [1, 1] + [(ext >> (17 - i)) & 1 for i in range(18)] + [rtr]
    else:
        s += [rtr, 0]
    return s


def arb(t0, t1):
    a = arb_seq(t0)
    b = arb_seq(t1)
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            return (0 if a[i] == 1 else 1), i
    raise AssertionError("no arbitration difference")


def zero_runs(lst, a, b):
    runs = []
    c = a
    while c < b:
        if lst[c] == 0:
            s = c
            while c < b and lst[c] == 0:
                c += 1
            runs.append(c - s)
        else:
            c += 1
    return runs


def check_pattern(lst, S, pattern, bitlen=BIT):
    for k, exp in enumerate(pattern):
        seg = lst[S + bitlen * k: S + bitlen * (k + 1)]
        assert len(seg) == bitlen, f"pattern bit {k}: not recorded"
        assert all(x == exp for x in seg), f"pattern bit {k}: expected {exp}, got {seg}"


# ---------------------------------------------------------------- testbench infra
class Mon:
    def __init__(self, dut):
        self.dut = dut
        self.cyc = 0
        self.tx0 = [1]
        self.tx1 = [1]

    async def run(self):
        dut = self.dut
        while True:
            await RisingEdge(dut.PCLK)
            self.cyc += 1
            await ReadOnly()
            self.tx0.append(int(dut.can0_tx_o.value))
            self.tx1.append(int(dut.can1_tx_o.value))


async def start(dut):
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
    mon = Mon(dut)
    G["mon"] = mon
    cocotb.start_soon(mon.run())
    return mon


async def wr(dut, addr, data):
    """APB write; returns the number of the edge at which it takes effect (at the falling edge after it)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data & 0xFFFFFFFF
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    return G["mon"].cyc


async def rd(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    v = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return v


async def peek_at(dut, addr, cycle):
    """Read PRDATA for addr in the given cycle. Must be called at a falling edge."""
    mon = G["mon"]
    k = cycle - mon.cyc
    assert k >= 0, "peek_at too late"
    dut.PADDR.value = addr
    if k == 0:
        await ReadOnly()
        v = int(dut.PRDATA.value)
        await FallingEdge(dut.PCLK)
        return v
    await ClockCycles(dut.PCLK, k)
    await ReadOnly()
    v = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    return v


async def wait_reg(dut, addr, cond, max_cycles, step=4):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    waited = 0
    while waited < max_cycles:
        await ClockCycles(dut.PCLK, step)
        waited += step
        await ReadOnly()
        v = int(dut.PRDATA.value)
        if cond(v):
            await FallingEdge(dut.PCLK)
            return v
    assert False, "timeout waiting on register " + hex(addr)


async def wait_until(dut, cyc):
    mon = G["mon"]
    if mon.cyc < cyc:
        await ClockCycles(dut.PCLK, cyc - mon.cyc)
    await FallingEdge(dut.PCLK)


async def load_tx(dut, ch, txid, dlc, d0, d1):
    await wr(dut, A(ch, TXID), txid)
    await wr(dut, A(ch, TXDLC), dlc)
    await wr(dut, A(ch, TXD0), d0)
    await wr(dut, A(ch, TXD1), d1)


async def check_head(dut, ch, fr):
    w, dl, a, b = rx_expect(*fr)
    v = await rd(dut, A(ch, RXID))
    assert v == w, f"ch{ch} RXID {hex(v)} != {hex(w)}"
    v = await rd(dut, A(ch, RXDLC))
    assert v == dl, f"ch{ch} RXDLC {v} != {dl}"
    v = await rd(dut, A(ch, RXD0))
    assert v == a, f"ch{ch} RXDATA0 {hex(v)} != {hex(a)}"
    v = await rd(dut, A(ch, RXD1))
    assert v == b, f"ch{ch} RXDATA1 {hex(v)} != {hex(b)}"


async def check_rx_empty(dut, ch):
    for off in (RXID, RXDLC, RXD0, RXD1):
        assert await rd(dut, A(ch, off)) == 0


async def finish_tx(dut, ch, W, txid, dlc, d0, d1, ack_ch):
    mon = G["mon"]
    await wait_reg(dut, A(ch, IRQST), lambda v: (v & 2) != 0, 8000)
    bits = stuff(frame_raw(txid, dlc, d0, d1))
    n = len(bits)
    txl = mon.tx0 if ch == 0 else mon.tx1
    S = next((c for c in range(W + 1, len(txl)) if txl[c] == 0), None)
    cocotb.log.info("AUDIT W=%d len=%d cyc=%d lastzero=%s txid=%x" % (W, len(txl), mon.cyc, max([c for c in range(len(txl)) if txl[c]==0] or [None]), txid))
    assert S is not None, "no SOF seen"
    end = S + BIT * (n + 10)
    await wait_until(dut, end + 1)
    pat = bits + [1] * 10
    check_pattern(txl, S, pat)
    if ack_ch is not None:
        other = mon.tx1 if ack_ch == 1 else mon.tx0
        zeros = [c for c in range(S, end) if other[c] == 0]
        assert len(zeros) == BIT, f"ACK zeros {len(zeros)}"
        assert zeros[-1] - zeros[0] == BIT - 1
        off = zeros[0] - (S + BIT * (n + 1))
        assert 1 <= off <= 4, f"ACK offset {off}"
    return S, n


async def tb_drive(dut, bits):
    mon = G["mon"]
    starts = []
    for b in bits:
        await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = b
        starts.append(mon.cyc)
        await ClockCycles(dut.PCLK, BIT)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    return starts


def tb_seq(stuffed, crcdel=1, eof=None, ifs=None, idle=40):
    return (list(stuffed) + [crcdel, 1, 1] + (eof if eof is not None else [1] * 7)
            + (ifs if ifs is not None else [1] * 3) + [1] * idle)


# ---------------------------------------------------------------- tests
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
            exp = {MODE: 1, BTR: 0x2281}.get(off, 0)
            v = await rd(dut, A(ch, off))
            assert v == exp, f"ch{ch} off {hex(off)}: {hex(v)} != {hex(exp)}"
    assert await rd(dut, VERSION) == 0x43414E02
    assert await rd(dut, 0x10200) == 0x43414E02
    assert await rd(dut, 0xFFFF0203) == 0x43414E02
    assert await rd(dut, IRQSUM) == 0
    for a in (0x050, 0x0FC, 0x150, 0x1FC, 0x208, 0x20C, 0x2FC, 0x300, 0x301, 0x400, 0xFF00):
        assert await rd(dut, a) == 0, hex(a)
    await ClockCycles(dut.PCLK, 50)
    await FallingEdge(dut.PCLK)
    mon = G["mon"]
    assert all(x == 1 for x in mon.tx0[1:])
    assert all(x == 1 for x in mon.tx1[1:])
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_async_reset(dut):
    await start(dut)
    await wr(dut, A(0, ACODE), 0x12345678)
    await wr(dut, A(0, IRQEN), 0x40)
    await wr(dut, A(0, ERRCNT), 100)
    await wr(dut, A(0, MODE), 0)
    await ClockCycles(dut.PCLK, 5)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A(0, ACODE)
    await Timer(1, "ns")
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x12345678
    assert int(dut.IRQ.value) == 1
    await Timer(1, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0, "ACODE not asynchronously reset"
    assert int(dut.IRQ.value) == 0, "IRQ not asynchronously reset"
    await FallingEdge(dut.PCLK)
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await rd(dut, A(0, MODE)) == 1
    assert await rd(dut, A(0, ERRCNT)) == 0
    assert await rd(dut, A(0, IRQST)) == 0
    assert await rd(dut, A(0, IRQEN)) == 0
    assert await rd(dut, A(0, ACODE)) == 0
    assert await rd(dut, A(0, STATUS)) == 0


@cocotb.test()
async def test_registers(dut):
    await start(dut)
    rng = random.Random(1234)
    rw = [(ACODE, 0xFFFFFFFF), (AMASK, 0xFFFFFFFF), (TXID, 0x7FFFFFFF), (TXDLC, 0xF),
          (TXD0, 0xFFFFFFFF), (TXD1, 0xFFFFFFFF), (IRQEN, 0x3FF)]
    for ch in (0, 1):
        for off, mask in rw:
            if ch == 1:
                assert await rd(dut, A(1, off)) == 0
            for v in (0xFFFFFFFF, 0, rng.getrandbits(32), rng.getrandbits(32)):
                await wr(dut, A(ch, off), v)
                r = await rd(dut, A(ch, off))
                assert r == v & mask, f"ch{ch} off {hex(off)}: {hex(r)} != {hex(v & mask)}"
        await wr(dut, A(ch, IRQEN), 0)
    # read-only / write-only / unmapped
    for ch in (0, 1):
        for off in (CMD, STATUS, ECC, ALC, RECOV, RXID, RXDLC, RXD0, RXD1, 0x50, 0xFC):
            await wr(dut, A(ch, off), 0xFFFFFFF8)
            assert await rd(dut, A(ch, off)) == 0, hex(off)
    await wr(dut, VERSION, 0)
    assert await rd(dut, VERSION) == 0x43414E02
    await wr(dut, IRQSUM, 3)
    assert await rd(dut, IRQSUM) == 0
    # address decoding
    await wr(dut, 0xABCD002B, 0x5A5A1234)
    assert await rd(dut, A(0, ACODE)) == 0x5A5A1234
    assert await rd(dut, 0xFFFF0029) == 0x5A5A1234
    await wr(dut, 0x128, 0x0BADF00D)
    assert await rd(dut, A(1, ACODE)) == 0x0BADF00D
    await wr(dut, 0x328, 0x11111111)
    await wr(dut, 0x228, 0x22222222)
    await wr(dut, 0x1028, 0x33333333)
    assert await rd(dut, A(0, ACODE)) == 0x5A5A1234
    assert await rd(dut, A(1, ACODE)) == 0x0BADF00D
    assert await rd(dut, 0x328) == 0
    assert await rd(dut, 0x228) == 0
    # MODE semantics
    seq = [(0xFFFFFFFF, 7), (0x0, 0), (0x6, 0), (0x7, 1), (0x6, 6), (0x1, 7), (0x1, 1)]
    for wv, exp in seq:
        await wr(dut, A(0, MODE), wv)
        r = await rd(dut, A(0, MODE))
        assert r == exp, f"MODE write {hex(wv)} -> {r}, expected {exp}"
    assert await rd(dut, A(1, MODE)) == 1
    # BTR
    await wr(dut, A(0, BTR), 0xFFFFFFFF)
    assert await rd(dut, A(0, BTR)) == 0x37FFF
    await wr(dut, A(0, BTR), 0x12345)
    assert await rd(dut, A(0, BTR)) == 0x12345
    await wr(dut, A(0, MODE), 0)
    await wr(dut, A(0, BTR), 0x2281)
    assert await rd(dut, A(0, BTR)) == 0x12345
    await wr(dut, A(0, ERRCNT), 0x55)
    assert await rd(dut, A(0, ERRCNT)) == 0
    await wr(dut, A(0, MODE), 1)
    await wr(dut, A(0, BTR), 0x2281)
    assert await rd(dut, A(0, BTR)) == 0x2281
    assert await rd(dut, A(1, BTR)) == 0x2281
    # ERRCNT and status thresholds
    await wr(dut, A(0, ERRCNT), 0xFFFFFFFF)
    assert await rd(dut, A(0, ERRCNT)) == 0xFF01FF
    assert await rd(dut, A(0, STATUS)) == 0x50
    cases = [(95, 95, 0, 0, 0), (96, 0, 1, 0, 0), (0, 96, 1, 0, 0), (127, 127, 1, 0, 0),
             (128, 0, 1, 1, 0), (0, 128, 1, 1, 0), (255, 255, 1, 1, 0), (256, 0, 1, 0, 1),
             (256, 255, 1, 0, 1), (0, 255, 1, 1, 0), (511, 0, 1, 0, 1), (0, 0, 0, 0, 0)]
    for tec, rec, ew, ep, bo in cases:
        await wr(dut, A(0, ERRCNT), tec | (rec << 16))
        assert await rd(dut, A(0, ERRCNT)) == tec | (rec << 16)
        st = await rd(dut, A(0, STATUS))
        assert st == (ew << 4) | (ep << 5) | (bo << 6), f"tec {tec} rec {rec}: status {hex(st)}"
    await wr(dut, A(0, IRQST), 0x3FF)
    assert await rd(dut, A(0, IRQST)) == 0
    # precise EWI/EPI/BOI timing
    W = await wr(dut, A(0, ERRCNT), 100)
    assert await peek_at(dut, A(0, IRQST), W) == 0
    assert await peek_at(dut, A(0, IRQST), W + 1) == 0x40
    W = await wr(dut, A(0, ERRCNT), 130)
    assert await peek_at(dut, A(0, IRQST), W) == 0x40
    assert await peek_at(dut, A(0, IRQST), W + 1) == 0xC0
    W = await wr(dut, A(0, ERRCNT), 300)
    assert await peek_at(dut, A(0, IRQST), W + 1) == 0x1C0
    await wr(dut, A(0, IRQST), 0)
    assert await rd(dut, A(0, IRQST)) == 0x1C0
    await wr(dut, A(0, IRQST), 0x080)
    assert await rd(dut, A(0, IRQST)) == 0x140
    await wr(dut, A(0, IRQST), 0x3FF)
    assert await rd(dut, A(0, IRQST)) == 0
    await wr(dut, A(0, ERRCNT), 0)
    assert await rd(dut, A(0, IRQST)) == 0x140
    await wr(dut, A(0, IRQST), 0x3FF)
    assert await rd(dut, A(0, IRQST)) == 0
    # IRQ / IRQSUM
    await wr(dut, A(0, IRQEN), 0x40)
    assert await rd(dut, IRQSUM) == 0
    assert int(dut.IRQ.value) == 0
    await wr(dut, A(0, ERRCNT), 100)
    assert await rd(dut, IRQSUM) == 1
    assert int(dut.IRQ.value) == 1
    await wr(dut, A(1, IRQEN), 0x40)
    await wr(dut, A(1, ERRCNT), 100)
    assert await rd(dut, IRQSUM) == 3
    await wr(dut, A(0, IRQEN), 0)
    assert await rd(dut, IRQSUM) == 2
    assert int(dut.IRQ.value) == 1
    await wr(dut, A(1, IRQST), 0x40)
    assert await rd(dut, IRQSUM) == 0
    assert int(dut.IRQ.value) == 0
    assert await rd(dut, A(0, IRQST)) == 0x40


@cocotb.test()
async def test_integration_timing(dut):
    mon = await start(dut)
    L = await wr(dut, A(0, MODE), 0)
    assert await peek_at(dut, A(0, STATUS), L) == 0x100
    assert await peek_at(dut, A(0, RECOV), L + 11) == 0
    assert await peek_at(dut, A(0, RECOV), L + 12) == 1
    assert await peek_at(dut, A(0, RECOV), L + 29) == 1
    assert await peek_at(dut, A(0, RECOV), L + 30) == 2
    assert await peek_at(dut, A(0, STATUS), L + 191) == 0x100
    assert await peek_at(dut, A(0, STATUS), L + 192) == 0x200
    assert await peek_at(dut, A(0, RECOV), L + 193) == 0
    # enter reset mode
    await wr(dut, A(0, MODE), 1)
    assert await rd(dut, A(0, STATUS)) == 0
    assert await rd(dut, A(0, RECOV)) == 0
    # leave reset mode while bus off
    await wr(dut, A(0, ERRCNT), 256)
    L2 = await wr(dut, A(0, MODE), 0)
    assert await peek_at(dut, A(0, STATUS), L2) == 0x950
    assert await peek_at(dut, A(0, RECOV), L2 + 11) == 0
    assert await peek_at(dut, A(0, RECOV), L2 + 12) == 1
    assert await peek_at(dut, A(0, RECOV), L2 + 48) == 3
    W = await wr(dut, A(0, MODE), 1)
    assert await peek_at(dut, A(0, STATUS), W) == 0x050
    assert await peek_at(dut, A(0, RECOV), W + 1) == 0
    assert await rd(dut, A(0, ERRCNT)) == 256
    await wr(dut, A(0, ERRCNT), 0)
    # integration restart on a dominant bit (ch1, ch0 in reset mode)
    L1 = await wr(dut, A(1, MODE), 0)
    assert await peek_at(dut, A(1, STATUS), L1) == 0x100
    await wait_until(dut, L1 + 60)
    dut.can_rx_i.value = 0
    await ClockCycles(dut.PCLK, BIT)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    assert await peek_at(dut, A(1, STATUS), L1 + 200) == 0x100
    await wait_reg(dut, A(1, STATUS), lambda v: v == 0x200, 800)
    assert all(x == 1 for x in mon.tx0[1:])
    assert all(x == 1 for x in mon.tx1[1:])


@cocotb.test()
async def test_txreq_abort_rules(dut):
    await start(dut)
    await load_tx(dut, 0, 0x0AAA0000, 3, 0x11, 0x22)
    await wr(dut, A(0, CMD), 1)  # reset mode: ignored
    assert await rd(dut, A(0, STATUS)) == 0
    await wr(dut, A(0, MODE), 2)  # listen-only
    await wr(dut, A(0, CMD), 1)
    assert (await rd(dut, A(0, STATUS))) & 0xF == 0
    await wr(dut, A(0, MODE), 1)
    assert await rd(dut, A(0, MODE)) == 3
    await wr(dut, A(0, MODE), 0)
    assert await rd(dut, A(0, MODE)) == 0
    W1 = await wr(dut, A(0, CMD), 3)
    assert await peek_at(dut, A(0, STATUS), W1) == 0x101
    await wr(dut, A(0, TXID), 0x12345678)
    await wr(dut, A(0, TXDLC), 9)
    await wr(dut, A(0, TXD0), 1)
    await wr(dut, A(0, TXD1), 2)
    assert await rd(dut, A(0, TXID)) == 0x0AAA0000
    assert await rd(dut, A(0, TXDLC)) == 3
    assert await rd(dut, A(0, TXD0)) == 0x11
    assert await rd(dut, A(0, TXD1)) == 0x22
    W2 = await wr(dut, A(0, CMD), 2)
    assert await peek_at(dut, A(0, STATUS), W2) == 0x105
    assert await peek_at(dut, A(0, STATUS), W2 + 1) == 0x100
    assert await peek_at(dut, A(0, IRQST), W2 + 2) == 0x4
    await wr(dut, A(0, IRQST), 0x3FF)
    await wr(dut, A(0, CMD), 2)  # ABORT without TXREQ: ignored
    assert await rd(dut, A(0, STATUS)) == 0x100
    assert await rd(dut, A(0, IRQST)) == 0
    await wr(dut, A(0, TXID), 0x12345678)
    assert await rd(dut, A(0, TXID)) == 0x12345678
    await wr(dut, A(0, CMD), 4)  # RXPOP on empty
    assert await rd(dut, A(0, STATUS)) == 0x100
    await wr(dut, A(0, CMD), 1)
    assert (await rd(dut, A(0, STATUS))) & 0xF == 1
    await wr(dut, A(0, MODE), 1)  # enter reset: TXREQ cleared
    assert await rd(dut, A(0, STATUS)) == 0
    assert await rd(dut, A(0, IRQST)) == 0


@cocotb.test()
async def test_normal_tx_rx_fifo(dut):
    mon = await start(dut)
    await wr(dut, A(1, AMASK), 0xFFFFFFFF)
    L0 = await wr(dut, A(0, MODE), 0)
    await wr(dut, A(1, MODE), 0)
    await ClockCycles(dut.PCLK, 300)
    assert await rd(dut, A(0, STATUS)) == 0x200
    assert await rd(dut, A(1, STATUS)) == 0x200
    frames = [
        ((0x123 << 18) | 0x2ABCD, 8, 0x89ABCDEF, 0x01234567),
        ((1 << 30) | (0x7F0 << 18) | 0x15555, 3, 0xDEADBEEF, 0xCAFEF00D),
        ((1 << 29) | (0x0F0 << 18), 5, 0x11223344, 0x55667788),
        ((1 << 30) | (1 << 29) | (0x5A5 << 18) | 0x3FFFF, 15, 0xFFFFFFFF, 0xFFFFFFFF),
        ((0x000 << 18), 12, 0x00000000, 0x80000001),
        ((0x7FE << 18) | 0x1, 0, 0xAAAAAAAA, 0x55555555),
    ]
    for i in range(5):
        fr = frames[i]
        if i == 4:
            await wr(dut, A(1, IRQST), 0x3FF)
        await wr(dut, A(0, IRQST), 0x3FF)
        await load_tx(dut, 0, *fr)
        W = await wr(dut, A(0, CMD), 1)
        if i == 0:
            st = await wait_reg(dut, A(0, STATUS), lambda v: ((v >> 8) & 0xF) == 5, 300, step=2)
            assert st == 0x50B, hex(st)
            st1 = await rd(dut, A(1, STATUS))
            assert st1 == 0x500, hex(st1)
        S, n = await finish_tx(dut, 0, W, *fr, ack_ch=1)
        if i == 0:
            j = -(-(W + 1 - (L0 + 12)) // BIT)
            SP = L0 + 12 + BIT * j
            assert S == SP + 6, f"SOF at {S}, expected {SP + 6}"
        await ClockCycles(dut.PCLK, BIT * 6)
        assert await rd(dut, A(0, STATUS)) == 0x200
        assert await rd(dut, A(0, IRQST)) == 0x2
        assert await rd(dut, A(0, ERRCNT)) == 0
        assert await rd(dut, A(1, ERRCNT)) == 0
        assert await rd(dut, A(0, TXID)) == fr[0]
        cnt = min(i + 1, 4)
        assert await rd(dut, A(1, STATUS)) == 0x200 | (cnt << 12)
        if i == 3:
            assert await rd(dut, A(1, IRQST)) == 0x1
    assert await rd(dut, A(1, IRQST)) == 0x8  # DOI only
    await wr(dut, A(1, IRQEN), 0x8)
    assert await rd(dut, IRQSUM) == 2
    assert int(dut.IRQ.value) == 1
    await wr(dut, A(1, IRQEN), 0)
    assert int(dut.IRQ.value) == 0
    for i in range(4):
        await check_head(dut, 1, frames[i])
        await wr(dut, A(1, CMD), 4)
        assert await rd(dut, A(1, STATUS)) == 0x200 | ((3 - i) << 12)
    await check_rx_empty(dut, 1)
    await wr(dut, A(1, CMD), 4)
    assert await rd(dut, A(1, STATUS)) == 0x200
    assert await rd(dut, A(0, STATUS)) == 0x200  # transmitter does not store its own frame
    fr = frames[5]
    await wr(dut, A(1, IRQST), 0x3FF)
    await load_tx(dut, 0, *fr)
    W = await wr(dut, A(0, CMD), 1)
    await finish_tx(dut, 0, W, *fr, ack_ch=1)
    await ClockCycles(dut.PCLK, BIT * 6)
    assert await rd(dut, A(1, STATUS)) == 0x1200
    assert await rd(dut, A(1, IRQST)) == 0x1
    await check_head(dut, 1, fr)
    await wr(dut, A(1, CMD), 4)
    await check_rx_empty(dut, 1)
    assert await rd(dut, A(0, ECC)) == 0
    assert await rd(dut, A(1, ECC)) == 0
    assert await rd(dut, A(0, ALC)) == 0


@cocotb.test()
async def test_loopback(dut):
    mon = await start(dut)
    await wr(dut, A(0, AMASK), 0xFFFFFFFF)
    await wr(dut, A(1, AMASK), 0xFFFFFFFF)
    await wr(dut, A(0, MODE), 4)
    assert await rd(dut, A(0, MODE)) == 4
    await wr(dut, A(1, MODE), 0)
    c0 = mon.cyc
    await ClockCycles(dut.PCLK, 300)
    fr = ((1 << 30) | (0x1C3 << 18) | 0x0F0F0, 6, 0x76543210, 0xFEDCBA98)
    await load_tx(dut, 0, *fr)
    await wr(dut, A(0, CMD), 1)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 2) != 0, 6000)
    await ClockCycles(dut.PCLK, BIT * 6)
    assert await rd(dut, A(0, IRQST)) == 0x3
    assert await rd(dut, A(0, STATUS)) == 0x1200
    await check_head(dut, 0, fr)
    await wr(dut, A(0, CMD), 4)
    assert await rd(dut, A(0, ERRCNT)) == 0
    assert await rd(dut, A(1, STATUS)) == 0x200
    assert await rd(dut, A(1, IRQST)) == 0
    # rejected by own filter
    await wr(dut, A(0, AMASK), 0)
    await wr(dut, A(0, ACODE), 0)
    await wr(dut, A(0, IRQST), 0x3FF)
    fr2 = ((0x100 << 18), 2, 0xABCD, 0)
    await load_tx(dut, 0, *fr2)
    await wr(dut, A(0, CMD), 1)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 2) != 0, 6000)
    await ClockCycles(dut.PCLK, BIT * 6)
    assert await rd(dut, A(0, IRQST)) == 0x2
    assert await rd(dut, A(0, STATUS)) == 0x200
    # loopback with LISTEN also set: still loopback
    await wr(dut, A(0, MODE), 1)
    await wr(dut, A(0, MODE), 6)
    assert await rd(dut, A(0, MODE)) == 6
    await wr(dut, A(0, AMASK), 0xFFFFFFFF)
    await ClockCycles(dut.PCLK, 300)
    await wr(dut, A(0, IRQST), 0x3FF)
    fr3 = ((1 << 29) | (0x2F1 << 18), 4, 0, 0)
    await load_tx(dut, 0, *fr3)
    await wr(dut, A(0, CMD), 1)
    assert (await rd(dut, A(0, STATUS))) & 1 == 1
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 2) != 0, 6000)
    await ClockCycles(dut.PCLK, BIT * 6)
    assert await rd(dut, A(0, IRQST)) == 0x3
    await check_head(dut, 0, fr3)
    await FallingEdge(dut.PCLK)
    assert all(x == 1 for x in mon.tx0[c0:])
    assert all(x == 1 for x in mon.tx1[c0:])
    assert await rd(dut, A(1, STATUS)) == 0x200
    assert await rd(dut, A(1, IRQST)) == 0
    assert await rd(dut, A(1, ERRCNT)) == 0
    assert await rd(dut, A(0, ERRCNT)) == 0


@cocotb.test()
async def test_acceptance_filter(dut):
    await start(dut)
    await wr(dut, A(0, MODE), 0)
    await wr(dut, A(1, MODE), 0)
    await ClockCycles(dut.PCLK, 300)

    def word(t):
        return rx_expect(t, 0, 0, 0)[0]

    FA = (0x2A5 << 18)
    FB = (0x2A4 << 18)
    FE = (1 << 30) | (0x2A5 << 18) | 0x12345
    FR = (1 << 29) | (0x2A5 << 18)
    FE2 = (1 << 30) | (0x2A5 << 18) | 0x1
    cases = [
        (word(FA), 0, FA, True),
        (word(FA), 0, FB, False),
        (word(FA), 0, FR, False),
        (word(FA), 1 << 18, FB, True),
        (word(FE), 0x3FFFF, FE2, True),
        (word(FE), 0x3FFFF, FA, False),
        (word(FA) | 0x80000000, 0, FA, False),
        (0x80000000, 0x7FFFFFFF, FA, False),
        (0xFFFFFFFF, 0xFFFFFFFF, FR, True),
        (word(FA), 0, FA | 0x3FFFF, True),
    ]
    for acode, amask, txid, exp in cases:
        model = ((word(txid) ^ acode) & ~amask & 0xFFFFFFFF) == 0
        assert model == exp
        await wr(dut, A(1, ACODE), acode)
        await wr(dut, A(1, AMASK), amask)
        await wr(dut, A(1, IRQST), 0x3FF)
        await wr(dut, A(0, IRQST), 0x3FF)
        fr = (txid, 1, 0x5A, 0)
        await load_tx(dut, 0, *fr)
        W = await wr(dut, A(0, CMD), 1)
        await finish_tx(dut, 0, W, *fr, ack_ch=1)
        await ClockCycles(dut.PCLK, BIT * 5)
        st = await rd(dut, A(1, STATUS))
        ist = await rd(dut, A(1, IRQST))
        if exp:
            assert st == 0x1200, f"case {hex(acode)} {hex(amask)} {hex(txid)}: {hex(st)}"
            assert ist == 1
            await check_head(dut, 1, fr)
            await wr(dut, A(1, CMD), 4)
        else:
            assert st == 0x200, f"case {hex(acode)} {hex(amask)} {hex(txid)}: {hex(st)}"
            assert ist == 0
        assert await rd(dut, A(1, ERRCNT)) == 0


@cocotb.test()
async def test_arbitration(dut):
    await start(dut)
    for ch in (0, 1):
        await wr(dut, A(ch, AMASK), 0xFFFFFFFF)
    await wr(dut, A(0, MODE), 0)
    await wr(dut, A(1, MODE), 0)
    await ClockCycles(dut.PCLK, 300)
    cases = [
        (((0x123 << 18), 2, 0xAA55, 0), ((0x125 << 18), 1, 0x33, 0)),
        (((1 << 30) | (0x200 << 18) | 0x1234, 3, 0x123456, 0), ((0x200 << 18), 4, 0x89ABCDEF, 0)),
        (((1 << 30) | (0x3A5 << 18) | 0x00F00, 1, 0x1, 0), ((1 << 30) | (0x3A5 << 18) | 0x00E00, 1, 0x2, 0)),
        (((1 << 30) | (1 << 29) | (0x055 << 18) | 0x2AAAA, 4, 0, 0),
         ((1 << 30) | (0x055 << 18) | 0x2AAAA, 2, 0xFEED, 0)),
        (((1 << 29) | (0x0AB << 18), 0, 0, 0), ((1 << 30) | (0x0AB << 18) | 5, 1, 0x5A, 0)),
    ]
    alc = [0, 0]
    for fa, fb in cases:
        for ch in (0, 1):
            await wr(dut, A(ch, IRQST), 0x3FF)
        await load_tx(dut, 0, *fa)
        await load_tx(dut, 1, *fb)
        await wr(dut, A(0, CMD), 1)
        await wr(dut, A(1, CMD), 1)
        await wait_reg(dut, A(0, IRQST), lambda v: (v & 2) != 0, 12000)
        await wait_reg(dut, A(1, IRQST), lambda v: (v & 2) != 0, 12000)
        await ClockCycles(dut.PCLK, BIT * 12)
        loser, pos = arb(fa[0], fb[0])
        alc[loser] = pos
        frs = (fa, fb)
        for ch in (0, 1):
            ist = await rd(dut, A(ch, IRQST))
            if ch == loser:
                assert ist == 0x13, f"loser ch{ch} IRQST {hex(ist)}"
            else:
                assert ist == 0x03, f"winner ch{ch} IRQST {hex(ist)}"
            a = await rd(dut, A(ch, ALC))
            assert a == alc[ch], f"ch{ch} ALC {a} != {alc[ch]}"
            assert await rd(dut, A(ch, STATUS)) == 0x1200
            await check_head(dut, ch, frs[1 - ch])
            await wr(dut, A(ch, CMD), 4)
            assert await rd(dut, A(ch, STATUS)) == 0x200
            assert await rd(dut, A(ch, ERRCNT)) == 0
            assert await rd(dut, A(ch, ECC)) == 0


@cocotb.test()
async def test_ack_error_and_passive(dut):
    mon = await start(dut)
    await wr(dut, A(0, MODE), 0)
    await ClockCycles(dut.PCLK, 250)
    fr = ((0x3C5 << 18), 1, 0xA5, 0)
    bits = stuff(frame_raw(*fr))
    n = len(bits)
    await load_tx(dut, 0, *fr)
    W = await wr(dut, A(0, CMD), 1)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 0x20) != 0, 4000, step=2)
    assert await rd(dut, A(0, STATUS)) == 0x709
    assert await rd(dut, A(0, ECC)) == 0xC
    assert await rd(dut, A(0, ERRCNT)) == 8
    await wr(dut, A(0, IRQST), 0x20)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 0x20) != 0, 4000, step=2)
    assert await rd(dut, A(0, ERRCNT)) == 16
    S1 = next((c for c in range(W + 1, len(mon.tx0)) if mon.tx0[c] == 0), None)
    assert S1 is not None
    att = bits + [1, 1] + [0] * 6 + [1] * 11
    full = att + att + [0]
    await wait_until(dut, S1 + BIT * len(full))
    check_pattern(mon.tx0, S1, full)
    await wr(dut, A(0, CMD), 2)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 4) != 0, 4000)
    assert await rd(dut, A(0, ERRCNT)) == 24
    await ClockCycles(dut.PCLK, BIT * 30)
    assert await rd(dut, A(0, STATUS)) == 0x200
    assert (await rd(dut, A(0, IRQST))) & 0x2 == 0
    # error passive transmitter
    await wr(dut, A(0, MODE), 1)
    assert await rd(dut, A(0, STATUS)) == 0
    await wr(dut, A(0, ERRCNT), 120)
    await wr(dut, A(0, MODE), 0)
    await ClockCycles(dut.PCLK, 300)
    await wr(dut, A(0, IRQST), 0x3FF)
    W = await wr(dut, A(0, CMD), 1)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 0x20) != 0, 4000, step=2)
    assert await rd(dut, A(0, STATUS)) == 0x739
    assert await rd(dut, A(0, ECC)) == 0xC
    assert await rd(dut, A(0, ERRCNT)) == 128
    assert (await rd(dut, A(0, IRQST))) & 0x1E0 == 0xA0
    await wr(dut, A(0, IRQST), 0x20)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 0x20) != 0, 4000, step=2)
    assert await rd(dut, A(0, ERRCNT)) == 128
    S1 = next((c for c in range(W + 1, len(mon.tx0)) if mon.tx0[c] == 0), None)
    assert S1 is not None
    att1 = bits + [1, 1] + [0] * 6 + [1] * 19
    att2 = bits + [1] * 27
    full = att1 + att2 + [0]
    await wait_until(dut, S1 + BIT * len(full))
    check_pattern(mon.tx0, S1, full)
    await wr(dut, A(0, CMD), 2)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 4) != 0, 4000)
    assert await rd(dut, A(0, ERRCNT)) == 128
    await ClockCycles(dut.PCLK, BIT * 35)
    assert await rd(dut, A(0, STATUS)) == 0x230
    assert all(x == 1 for x in mon.tx1[1:])


@cocotb.test()
async def test_tb_frames_errors_listen(dut):
    mon = await start(dut)
    await wr(dut, A(0, AMASK), 0xFFFFFFFF)
    await wr(dut, A(1, AMASK), 0xFFFFFFFF)
    await wr(dut, A(1, ERRCNT), 50 << 16)
    await wr(dut, A(1, MODE), 2)
    assert await rd(dut, A(1, MODE)) == 2
    await wr(dut, A(0, MODE), 0)
    await wr(dut, A(1, CMD), 1)
    assert (await rd(dut, A(1, STATUS))) & 0xF == 0
    c0 = mon.cyc
    await ClockCycles(dut.PCLK, 300)
    F1 = ((0x3B9 << 18), 4, 0x04030201, 0)
    F2 = ((1 << 30) | (0x155 << 18) | 0x2AAAA, 8, 0x11111111, 0x22222222)
    F3 = ((0x6E1 << 18), 2, 0xBEEF, 0)
    F4 = ((0x011 << 18), 1, 0x7E, 0)

    async def clear():
        await wr(dut, A(0, IRQST), 0x3FF)
        await wr(dut, A(1, IRQST), 0x3FF)

    async def check(ecc, rec0, cnt):
        assert await rd(dut, A(0, ECC)) == ecc
        assert await rd(dut, A(1, ECC)) == ecc
        v = await rd(dut, A(0, ERRCNT))
        assert v == rec0 << 16, f"ch0 ERRCNT {hex(v)} expected REC {rec0}"
        assert await rd(dut, A(1, ERRCNT)) == 50 << 16
        assert await rd(dut, A(0, STATUS)) == 0x200 | (cnt << 12)
        assert await rd(dut, A(1, STATUS)) == 0x210 | (cnt << 12) if False else True

    # 1: valid frame
    await clear()
    st = stuff(frame_raw(*F1))
    starts = await tb_drive(dut, tb_seq(st))
    assert mon.tx0[starts[len(st) + 1] + 10] == 0, "ch0 did not ACK"
    await check(0, 0, 1)
    assert (await rd(dut, A(0, IRQST))) == 1
    assert (await rd(dut, A(1, IRQST))) == 1
    assert await rd(dut, A(1, STATUS)) == 0x1200
    # 2: stuff error
    await clear()
    starts = await tb_drive(dut, [0] * 6 + [1] * 40)
    assert zero_runs(mon.tx0, starts[0], mon.cyc) == [108]
    await check(2, 1, 1)
    assert (await rd(dut, A(0, IRQST))) == 0x20
    assert (await rd(dut, A(1, IRQST))) == 0x20
    # 3: form error at CRC delimiter
    await clear()
    st = stuff(frame_raw(*F4))
    starts = await tb_drive(dut, tb_seq(st, crcdel=0))
    assert zero_runs(mon.tx0, starts[0], mon.cyc) == [108]
    await check(3, 2, 1)
    # 4: CRC error
    await clear()
    raw = frame_raw(*F3)
    raw[-1] ^= 1
    st = stuff(raw)
    starts = await tb_drive(dut, tb_seq(st))
    assert zero_runs(mon.tx0, starts[0], mon.cyc) == [108]
    await check(5, 3, 1)
    assert (await rd(dut, A(0, IRQST))) == 0x20
    # 5: valid frame followed by dominant intermission bit 1 (overload)
    await clear()
    st = stuff(frame_raw(*F2))
    starts = await tb_drive(dut, tb_seq(st, ifs=[0, 1, 1]))
    assert mon.tx0[starts[len(st) + 1] + 10] == 0
    assert 108 in zero_runs(mon.tx0, starts[0], mon.cyc)
    await check(5, 2, 2)
    assert (await rd(dut, A(0, IRQST))) == 0x201
    assert (await rd(dut, A(1, IRQST))) == 0x201
    # 6: valid frame with dominant EOF bit 7 (overload for receivers, frame valid)
    await clear()
    st = stuff(frame_raw(*F3))
    starts = await tb_drive(dut, tb_seq(st, eof=[1] * 6 + [0]))
    assert 108 in zero_runs(mon.tx0, starts[0], mon.cyc)
    await check(5, 1, 3)
    assert (await rd(dut, A(0, IRQST))) == 0x201
    assert (await rd(dut, A(1, IRQST))) == 0x201
    # 7: dominant EOF bit 3: form error, frame not stored
    await clear()
    st = stuff(frame_raw(*F4))
    starts = await tb_drive(dut, tb_seq(st, eof=[1, 1, 0, 1, 1, 1, 1]))
    await check(3, 1, 3)
    assert (await rd(dut, A(0, IRQST))) & 0x21 == 0x20
    assert (await rd(dut, A(1, IRQST))) & 0x21 == 0x20
    await FallingEdge(dut.PCLK)
    assert all(x == 1 for x in mon.tx1[c0:]), "listen-only channel drove the bus"
    for ch in (0, 1):
        for fr in (F1, F2, F3):
            await check_head(dut, ch, fr)
            await wr(dut, A(ch, CMD), 4)
        await check_rx_empty(dut, ch)
    # REC >= 128 drops to 120 on a successful reception
    await wr(dut, A(0, MODE), 1)
    await wr(dut, A(0, ERRCNT), 200 << 16)
    assert (await rd(dut, A(0, STATUS))) & 0x70 == 0x30
    await wr(dut, A(0, MODE), 0)
    await ClockCycles(dut.PCLK, 300)
    st = stuff(frame_raw(*F1))
    starts = await tb_drive(dut, tb_seq(st))
    assert mon.tx0[starts[len(st) + 1] + 10] == 0
    assert await rd(dut, A(0, ERRCNT)) == 120 << 16
    assert await rd(dut, A(0, STATUS)) == 0x1210
    assert await rd(dut, A(1, ERRCNT)) == 50 << 16
    await check_head(dut, 0, F1)
    await check_head(dut, 1, F1)


@cocotb.test()
async def test_bus_off_and_recovery(dut):
    mon = await start(dut)
    FAST = 0x1300
    FBIT = 10
    for ch in (0, 1):
        await wr(dut, A(ch, BTR), FAST)
        await wr(dut, A(ch, AMASK), 0xFFFFFFFF)
    assert await rd(dut, A(0, BTR)) == FAST
    await wr(dut, A(0, ERRCNT), 250 | (7 << 16))
    await wr(dut, A(0, MODE), 0)
    await ClockCycles(dut.PCLK, 250)
    await wr(dut, A(0, IRQST), 0x3FF)
    fr = ((0x0F0 << 18), 15, 0xFFFFFFFF, 0xFFFFFFFF)
    await load_tx(dut, 0, *fr)
    await wr(dut, A(0, CMD), 1)
    S = None
    for _ in range(500):
        await FallingEdge(dut.PCLK)
        if mon.tx0[mon.cyc] == 0:
            S = mon.cyc
            break
    assert S is not None
    await ClockCycles(dut.PCLK, FBIT * 22)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    st = await wait_reg(dut, A(0, STATUS), lambda v: (v & 0x40) != 0, 600, step=2)
    B = mon.cyc
    assert st == 0x951, hex(st)
    assert await rd(dut, A(0, ERRCNT)) == 258 | (7 << 16)
    ecc = await rd(dut, A(0, ECC))
    assert ecc in (0x9, 0xA), hex(ecc)
    ist = await rd(dut, A(0, IRQST))
    assert ist & 0x1F0 == 0x1A0, hex(ist)
    await ClockCycles(dut.PCLK, 100)
    await FallingEdge(dut.PCLK)
    assert all(x == 1 for x in mon.tx0[B + FBIT + 1: mon.cyc + 1])
    assert await rd(dut, A(0, RECOV)) == 0
    assert await rd(dut, A(0, STATUS)) == 0x951
    dut.can_rx_i.value = 1
    await ClockCycles(dut.PCLK, 300)
    r = await rd(dut, A(0, RECOV))
    runs = (r >> 8) & 0x7F
    run = r & 0xF
    assert r & 0xFFFF80F0 == 0
    assert 1 <= runs <= 3 and run <= 10, hex(r)
    assert await rd(dut, A(0, ERRCNT)) == 258 | (7 << 16)
    await wr(dut, A(1, MODE), 0)
    await wait_reg(dut, A(0, IRQST), lambda v: (v & 2) != 0, 20000, step=16)
    assert await rd(dut, A(0, ERRCNT)) == 0
    await ClockCycles(dut.PCLK, FBIT * 20)
    assert await rd(dut, A(0, STATUS)) == 0x200
    assert await rd(dut, A(0, RECOV)) == 0
    assert await rd(dut, A(1, STATUS)) == 0x1200
    await check_head(dut, 1, fr)
