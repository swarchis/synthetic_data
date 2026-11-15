import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge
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

NORMAL = 0
LISTEN = 2
LOOP = 4

BTR_DEF = 0x2281
BTR_FAST = 0x2280
BT_DEF = 18
BT_FAST = 9

RESET_VALS = {MODE: 1, BTR: 0x2281}


def A(ch, off):
    return CH[ch] + off


def cyc():
    return int(get_sim_time("ns")) // CLK_NS


def st_state(v):
    return (v >> 8) & 0xF


def st_rxcnt(v):
    return (v >> 12) & 0x7


def timing(btr):
    q = (btr & 0x3F) + 1
    prop = ((btr >> 6) & 7) + 1
    ps1 = ((btr >> 9) & 7) + 1
    f = (btr >> 12) & 7
    ps2 = f + 1 if f >= 1 else 2
    tseg1 = prop + ps1
    return q * (1 + tseg1 + ps2), q * (1 + tseg1)


# ---------------------------------------------------------------- CAN model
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


def pad(lst):
    return (list(lst) + [0] * 8)[:8]


def data_bytes(d0, d1):
    v = (d1 << 32) | d0
    return [(v >> (8 * k)) & 0xFF for k in range(8)]


def frame_unstuffed(word, dlc, data, srr=1, r1=0, r0=0):
    ide = (word >> 30) & 1
    rtr = (word >> 29) & 1
    bits = [0] + [(word >> (28 - i)) & 1 for i in range(11)]
    if ide:
        bits += [srr, 1] + [(word >> (17 - i)) & 1 for i in range(18)] + [rtr, r1, r0]
    else:
        bits += [rtr, 0, r0]
    bits += [(dlc >> (3 - i)) & 1 for i in range(4)]
    n = 0 if rtr else min(dlc, 8)
    for k in range(n):
        bits += [(data[k] >> (7 - i)) & 1 for i in range(8)]
    return bits


def frame_stuffed(word, dlc, data, srr=1, r1=0, r0=0, crc_xor=0):
    bits = frame_unstuffed(word, dlc, data, srr, r1, r0)
    crc = crc15(bits) ^ crc_xor
    bits = bits + [(crc >> (14 - i)) & 1 for i in range(15)]
    return stuff(bits)


def frame_raw(word, dlc, data, ack=1, srr=1, r1=0, r0=0, crc_xor=0):
    return frame_stuffed(word, dlc, data, srr, r1, r0, crc_xor) + [1, ack, 1] + [1] * 7


def expected_rx(word, dlc, data):
    ide = (word >> 30) & 1
    rtr = (word >> 29) & 1
    w = word & (0x7FFFFFFF if ide else 0x3FFC0000)
    n = 0 if rtr else min(dlc, 8)
    d = [(data[k] if k < n else 0) for k in range(8)]
    d0 = d[0] | (d[1] << 8) | (d[2] << 16) | (d[3] << 24)
    d1 = d[4] | (d[5] << 8) | (d[6] << 16) | (d[7] << 24)
    return (w, dlc & 0xF, d0, d1)


def decode(trace, nbits, bt):
    assert 0 in trace, "no dominant bit seen on bus"
    s = trace.index(0)
    out = []
    for _ in range(nbits):
        assert s + bt // 2 < len(trace), "trace too short"
        out.append(trace[s + bt // 2])
        nxt = s + bt
        found = None
        for i in range(nxt - 4, nxt + 6):
            if 0 < i < len(trace) and trace[i - 1] == 1 and trace[i] == 0:
                found = i
                break
        s = found if found is not None else nxt
    return out


# ---------------------------------------------------------------- helpers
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


async def apb_write(dut, addr, data):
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


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await ReadOnly()
    return int(dut.PRDATA.value)


async def peek_now(dut, addr):
    """Only right after apb_write returned (falling edge of the write's cycle)."""
    dut.PADDR.value = addr
    await ReadOnly()
    return int(dut.PRDATA.value)


async def wait_until(dut, addr, cond, max_cycles, step=1, each=None, msg=""):
    waited = 0
    while True:
        v = await peek(dut, addr)
        if each is not None:
            each(dut)
        if cond(v):
            return v
        assert waited < max_cycles, f"timeout {msg} addr={hex(addr)} last={hex(v)}"
        if step > 1:
            await ClockCycles(dut.PCLK, step - 1)
        waited += step


async def wait_idle(dut, ch, max_cycles=4000):
    return await wait_until(dut, A(ch, STATUS), lambda v: st_state(v) == 2, max_cycles,
                            msg=f"idle ch{ch}")


async def configure(dut, ch, mode, btr=BTR_DEF, acode=0, amask=0xFFFFFFFF, errcnt=None):
    await apb_write(dut, A(ch, MODE), 1)
    await apb_write(dut, A(ch, BTR), btr)
    if errcnt is not None:
        await apb_write(dut, A(ch, ERRCNT), errcnt)
    await apb_write(dut, A(ch, ACODE), acode)
    await apb_write(dut, A(ch, AMASK), amask)
    await apb_write(dut, A(ch, MODE), 1 | mode)
    await apb_write(dut, A(ch, MODE), mode)


async def load_tx(dut, ch, word, dlc, d0, d1):
    await apb_write(dut, A(ch, TXID), word)
    await apb_write(dut, A(ch, TXDLC), dlc)
    await apb_write(dut, A(ch, TXDATA0), d0)
    await apb_write(dut, A(ch, TXDATA1), d1)


async def read_rx(dut, ch):
    out = []
    for off in (RXID, RXDLC, RXDATA0, RXDATA1):
        out.append(await peek(dut, A(ch, off)))
    return tuple(out)


async def ext_send(dut, raw, bt=BT_DEF):
    """Drive raw bits on can_rx_i; return (bus, tx0, tx1) sampled mid-bit."""
    res = []
    await FallingEdge(dut.PCLK)
    for b in raw:
        dut.can_rx_i.value = b
        for i in range(bt):
            await FallingEdge(dut.PCLK)
            if i == bt // 2 - 1:
                t0 = int(dut.can0_tx_o.value)
                t1 = int(dut.can1_tx_o.value)
                res.append((t0 & t1 & b, t0, t1))
    dut.can_rx_i.value = 1
    return res


async def monitor(dut, trace, stop):
    while not stop[0]:
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        trace.append(int(dut.can0_tx_o.value) & int(dut.can1_tx_o.value)
                     & int(dut.can_rx_i.value))


def check_levels(res, raw, ack_idx, exp_ack, label):
    assert len(res) == len(raw)
    for i, (lvl, _t0, _t1) in enumerate(res):
        exp = exp_ack if i == ack_idx else raw[i]
        assert lvl == exp, f"{label}: bit {i} bus={lvl} expected {exp}"


def flags(tec, rec):
    ew = 1 if (tec >= 96 or rec >= 96) else 0
    ep = 1 if ((tec >= 128 or rec >= 128) and tec < 256) else 0
    bo = 1 if tec >= 256 else 0
    return ew, ep, bo


# ---------------------------------------------------------------- tests
@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    for ch in (0, 1):
        for off in range(0, 0x50, 4):
            exp = RESET_VALS.get(off, 0)
            v = await apb_read(dut, A(ch, off))
            assert v == exp, f"ch{ch} off {hex(off)}: {hex(v)} != {hex(exp)}"
    assert await apb_read(dut, VERSION) == VERSION_VAL
    assert await apb_read(dut, IRQSUM) == 0
    for a in (0x050, 0x054, 0x0FC, 0x150, 0x1FC, 0x208, 0x20C, 0x2FC, 0x300, 0x3FC,
              0xFF00, 0x8000, 0x0328):
        v = await peek(dut, a)
        assert v == 0, f"unmapped {hex(a)} read {hex(v)}"
    for a, e in ((0xABCD0200, VERSION_VAL), (0x00000203, VERSION_VAL),
                 (0x12340202, VERSION_VAL), (0x0000010F, 0x2281),
                 (0xFFFF0001, 1), (0x0001010C, 0x2281), (0xFFFF0204, 0)):
        v = await peek(dut, a)
        assert v == e, f"alias {hex(a)} read {hex(v)} exp {hex(e)}"
    pass  # AUDIT: removed a second await ReadOnly() while already in ReadOnly (cocotb illegal transition)
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def test_async_reset(dut):
    await start(dut)
    await apb_write(dut, A(0, ACODE), 0x12345678)
    await apb_write(dut, A(1, AMASK), 0x0F0F0F0F)
    await apb_write(dut, A(0, ERRCNT), 96)
    await apb_write(dut, A(0, IRQEN), 0x40)
    await ClockCycles(dut.PCLK, 2)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    # transmit so that can0_tx_o goes dominant
    await apb_write(dut, A(0, ERRCNT), 0)
    await apb_write(dut, A(0, MODE), 0)
    await apb_write(dut, A(0, CMD), 1)
    n = 0
    while True:
        await FallingEdge(dut.PCLK)
        await ReadOnly()
        if int(dut.can0_tx_o.value) == 0:
            break
        n += 1
        assert n < 1000, "SOF never sent"
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A(0, ACODE)
    dut.PRESETn.value = 0
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    for a, e in ((A(0, MODE), 1), (A(0, STATUS), 0), (A(0, IRQEN), 0), (A(0, IRQST), 0),
                 (A(1, AMASK), 0), (A(0, BTR), 0x2281), (VERSION, VERSION_VAL)):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = a
        await ReadOnly()
        assert int(dut.PRDATA.value) == e, f"during reset {hex(a)}"
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await peek(dut, A(0, ACODE)) == 0
    assert await peek(dut, A(0, STATUS)) == 0
    assert await peek(dut, A(0, MODE)) == 1


@cocotb.test()
async def test_apb_protocol(dut):
    await start(dut)
    a = A(0, ACODE)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = a
    dut.PWDATA.value = 0x11111111
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PWRITE.value = 0
    for _ in range(3):
        await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    # single access cycle write: old value visible in access cycle, new after edge
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = a
    dut.PWDATA.value = 0x22222222
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x22222222
    await FallingEdge(dut.PCLK)
    dut.PWDATA.value = 0x33333333
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x33333333
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await peek(dut, a) == 0x33333333
    assert await peek(dut, A(1, ACODE)) == 0


@cocotb.test()
async def test_register_rw(dut):
    await start(dut)
    rng = random.Random(4321)
    ro = [CMD, STATUS, ECC, ALC, RECOV, IRQST, RXID, RXDLC, RXDATA0, RXDATA1]
    for ch in (0, 1):
        for off in ro:
            await apb_write(dut, A(ch, off), 0xFFFFFFFF)
    for a in (VERSION, IRQSUM, 0x050, 0x0FC, 0x150, 0x328, 0xFF28, 0x208, 0x2A8, 0x3FF28):
        await apb_write(dut, a, 0xFFFFFFFF)
    for ch in (0, 1):
        for off in range(0, 0x50, 4):
            v = await peek(dut, A(ch, off))
            assert v == RESET_VALS.get(off, 0), f"ch{ch} {hex(off)} changed: {hex(v)}"
    assert await peek(dut, VERSION) == VERSION_VAL
    assert await peek(dut, IRQSUM) == 0

    masks = {BTR: 0x37FFF, ERRCNT: 0xFF01FF, IRQEN: 0x3FF, ACODE: 0xFFFFFFFF,
             AMASK: 0xFFFFFFFF, TXID: 0x7FFFFFFF, TXDLC: 0xF, TXDATA0: 0xFFFFFFFF,
             TXDATA1: 0xFFFFFFFF}
    final = [{}, {}]
    for ch in (0, 1):
        for off, m in masks.items():
            for w in (0xFFFFFFFF, rng.getrandbits(32)):
                await apb_write(dut, A(ch, off), w)
                v = await peek_now(dut, A(ch, off))
                assert v == w & m, f"ch{ch} {hex(off)} wrote {hex(w)} read {hex(v)}"
                final[ch][off] = w & m
        if ch == 0:
            for off in range(0, 0x50, 4):
                if off == IRQST:
                    continue
                v = await peek(dut, A(1, off))
                assert v == RESET_VALS.get(off, 0), f"ch1 {hex(off)} disturbed"
    for ch in (0, 1):
        for off, e in final[ch].items():
            assert await peek(dut, A(ch, off)) == e
    # address aliasing on writes
    await apb_write(dut, 0xFFFF0028, 0x13579BDF)
    assert await peek(dut, A(0, ACODE)) == 0x13579BDF
    await apb_write(dut, 0x0000012B, 0x2468ACE0)
    assert await peek(dut, A(1, ACODE)) == 0x2468ACE0
    assert await peek(dut, A(0, ACODE)) == 0x13579BDF


@cocotb.test()
async def test_mode_bits(dut):
    await start(dut)
    m = A(0, MODE)
    seq = [(0xFFFFFFFF, 7, 0), (0x6, 6, 1), (0x0, 6, 1), (0x1, 7, 0), (0x0, 0, 1),
           (0x1, 1, 0), (0x3, 3, 0), (0x2, 2, 1), (0x5, 3, 0), (0x4, 4, 1),
           (0xFFFFFFF9, 5, 0), (0x0, 0, 1)]
    for val, emode, estate in seq:
        await apb_write(dut, m, val)
        s = await peek_now(dut, A(0, STATUS))
        assert st_state(s) == estate, f"MODE write {hex(val)}: state {st_state(s)}"
        v = await peek(dut, m)
        assert v == emode, f"MODE write {hex(val)}: mode {v} exp {emode}"
    # out of reset: BTR and ERRCNT writes ignored
    await apb_write(dut, A(0, BTR), 0x12345)
    assert await peek(dut, A(0, BTR)) == 0x2281
    await apb_write(dut, A(0, ERRCNT), 0x100)
    assert await peek(dut, A(0, ERRCNT)) == 0
    assert await peek(dut, A(0, STATUS)) & 0x70 == 0
    await apb_write(dut, m, 1)
    await apb_write(dut, A(0, BTR), 0x12345)
    assert await peek(dut, A(0, BTR)) == 0x12345 & 0x37FFF
    assert await peek(dut, A(1, MODE)) == 1
    assert await peek(dut, A(1, STATUS)) == 0


@cocotb.test()
async def test_errcnt_status_irq(dut):
    await start(dut)
    seq = [(96, 0), (95, 0), (0, 96), (0, 95), (128, 0), (127, 0), (0, 128), (0, 127),
           (255, 255), (256, 0), (256, 255), (511, 0), (0, 255), (300, 100), (0, 0)]
    prev = (0, 0, 0)
    for tec, rec in seq:
        await apb_write(dut, A(0, ERRCNT), tec | (rec << 16))
        v = await peek_now(dut, A(0, IRQST))
        assert v == 0, f"IRQST set too early {hex(v)}"
        ew, ep, bo = flags(tec, rec)
        exp_irq = ((ew ^ prev[0]) << 6) | ((ep ^ prev[1]) << 7) | ((bo ^ prev[2]) << 8)
        v = await peek(dut, A(0, IRQST))
        assert v == exp_irq, f"tec={tec} rec={rec} IRQST {hex(v)} exp {hex(exp_irq)}"
        s = await peek(dut, A(0, STATUS))
        assert s == ((ew << 4) | (ep << 5) | (bo << 6)), f"tec={tec} rec={rec} STATUS {hex(s)}"
        assert await peek(dut, A(0, ERRCNT)) == tec | (rec << 16)
        assert await peek(dut, A(1, STATUS)) == 0
        await apb_write(dut, A(0, IRQST), 0x3FF)
        assert await peek_now(dut, A(0, IRQST)) == 0
        prev = (ew, ep, bo)

    # IRQEN / IRQ / IRQSUM
    await apb_write(dut, A(0, ERRCNT), 96)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, A(0, IRQST)) == 0x40
    await apb_write(dut, A(0, IRQEN), 0x3BF)
    await ReadOnly()
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, IRQSUM) == 0
    await apb_write(dut, A(0, IRQEN), 0x40)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    assert await peek(dut, IRQSUM) == 1
    await apb_write(dut, A(1, ERRCNT), 128 << 16)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, A(1, IRQST)) == 0xC0
    await apb_write(dut, A(1, IRQEN), 0x80)
    assert await peek(dut, IRQSUM) == 3
    await apb_write(dut, A(0, IRQST), 0x3BF)
    assert await peek(dut, A(0, IRQST)) == 0x40
    await apb_write(dut, A(0, IRQST), 0)
    assert await peek(dut, A(0, IRQST)) == 0x40
    await apb_write(dut, A(0, IRQST), 0x40)
    v = await peek_now(dut, A(0, IRQST))
    assert v == 0
    assert await peek(dut, IRQSUM) == 2
    pass  # AUDIT: removed redundant ReadOnly
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A(1, IRQST), 0x80)
    assert await peek(dut, A(1, IRQST)) == 0x40
    pass  # AUDIT: removed redundant ReadOnly
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, IRQSUM) == 0


@cocotb.test()
async def test_integration_timing(dut):
    await start(dut)
    for btr in (0x2281, 0x20602, 0x5100, 0x1241, 0x7FC4):
        bit, first = timing(btr)
        idle = first + 10 * bit
        await apb_write(dut, A(0, MODE), 1)
        await apb_write(dut, A(0, BTR), btr)
        assert await peek(dut, A(0, BTR)) == btr
        # phase 1: integration without request
        await apb_write(dut, A(0, MODE), 0)
        t0 = cyc()
        v = await peek_now(dut, A(0, STATUS))
        assert v == 0x100
        while True:
            await FallingEdge(dut.PCLK)
            off = cyc() - t0
            if off > idle + 3:
                break
            addr = A(0, STATUS) if off % 2 == 0 else A(0, RECOV)
            dut.PADDR.value = addr
            await ReadOnly()
            v = int(dut.PRDATA.value)
            if addr == A(0, STATUS):
                exp = (1 if off < idle else 2) << 8
            else:
                if off >= idle:
                    exp = 0
                else:
                    exp = sum(1 for k in range(1, 11) if first + (k - 1) * bit <= off)
            assert v == exp, f"btr={hex(btr)} off={off} addr={hex(addr)} {hex(v)} exp {hex(exp)}"
        # phase 2: with a pending request -> SOF
        await apb_write(dut, A(0, MODE), 1)
        assert await peek_now(dut, A(0, STATUS)) == 0
        await apb_write(dut, A(0, MODE), 0)
        t0 = cyc()
        await apb_write(dut, A(0, CMD), 1)
        sof = 11 * bit
        end = sof + first + 1
        while True:
            await FallingEdge(dut.PCLK)
            off = cyc() - t0
            if off > end:
                break
            dut.PADDR.value = A(0, STATUS)
            await ReadOnly()
            v = int(dut.PRDATA.value)
            tx = int(dut.can0_tx_o.value)
            if off < idle:
                exp = 0x101
            elif off < sof + first:
                exp = 0x40B
            else:
                exp = 0x50B
            assert v == exp, f"btr={hex(btr)} off={off} STATUS {hex(v)} exp {hex(exp)}"
            assert tx == (0 if off >= sof else 1), f"btr={hex(btr)} off={off} tx={tx}"
        await apb_write(dut, A(0, MODE), 1)
        v = await peek_now(dut, A(0, STATUS))
        assert v == 0
        assert int(dut.can0_tx_o.value) == 1
        assert await peek(dut, A(0, ERRCNT)) == 0
        assert await peek(dut, A(0, ECC)) == 0
        assert await peek(dut, A(0, IRQST)) == 0


@cocotb.test()
async def test_tx_abort_rules(dut):
    await start(dut)
    dut.can_rx_i.value = 0
    s = A(0, STATUS)
    irq = A(0, IRQST)
    await apb_write(dut, A(0, CMD), 1)
    assert await peek(dut, s) == 0
    await apb_write(dut, A(0, CMD), 2)
    assert await peek(dut, s) == 0
    assert await peek(dut, irq) == 0
    await apb_write(dut, A(0, MODE), 0)
    assert st_state(await peek_now(dut, s)) == 1
    await apb_write(dut, A(0, CMD), 1)
    assert await peek_now(dut, s) == 0x101
    for off in (TXID, TXDLC, TXDATA0, TXDATA1):
        await apb_write(dut, A(0, off), 0xFFFFFFFF)
        assert await peek(dut, A(0, off)) == 0
    await apb_write(dut, A(0, CMD), 1)
    assert await peek(dut, s) == 0x101
    # abort round 1
    await apb_write(dut, A(0, CMD), 2)
    assert await peek_now(dut, s) == 0x105
    assert await peek(dut, irq) == 0x4
    assert await peek(dut, s) == 0x100
    # abort round 2
    await apb_write(dut, irq, 0x3FF)
    await apb_write(dut, A(0, CMD), 1)
    await apb_write(dut, A(0, CMD), 2)
    assert await peek_now(dut, irq) == 0
    assert await peek(dut, s) == 0x100
    assert await peek(dut, irq) == 0x4
    # TXREQ + ABORT together
    await apb_write(dut, irq, 0x3FF)
    await apb_write(dut, A(0, CMD), 3)
    assert await peek_now(dut, s) == 0x101
    assert await peek(dut, s) == 0x101
    await ClockCycles(dut.PCLK, 5)
    assert await peek(dut, s) == 0x101
    assert await peek(dut, irq) == 0
    await apb_write(dut, A(0, CMD), 2)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, s) == 0x100
    assert await peek(dut, irq) == 0x4
    # ABORT with no request
    await apb_write(dut, irq, 0x3FF)
    await apb_write(dut, A(0, CMD), 2)
    assert await peek_now(dut, s) == 0x100
    assert await peek(dut, irq) == 0
    await ClockCycles(dut.PCLK, 3)
    assert await peek(dut, irq) == 0
    # buffer writable again
    await apb_write(dut, A(0, TXID), 0xFFFFFFFF)
    assert await peek(dut, A(0, TXID)) == 0x7FFFFFFF
    # bus stuck dominant: no integration progress
    await ClockCycles(dut.PCLK, 100)
    assert await peek(dut, A(0, RECOV)) == 0
    assert await peek(dut, s) == 0x100
    # entering reset clears TXREQ
    await apb_write(dut, A(0, CMD), 1)
    assert await peek_now(dut, s) == 0x101
    await apb_write(dut, A(0, MODE), 1)
    assert await peek_now(dut, s) == 0
    assert await peek(dut, irq) == 0
    # listen-only ignores TXREQ
    await apb_write(dut, A(0, MODE), 3)
    await apb_write(dut, A(0, MODE), 2)
    assert await peek(dut, A(0, MODE)) == 2
    await apb_write(dut, A(0, CMD), 1)
    assert await peek_now(dut, s) == 0x100
    # loopback with LISTEN accepts TXREQ
    await apb_write(dut, A(0, MODE), 3)
    assert await peek(dut, A(0, MODE)) == 3
    await apb_write(dut, A(0, MODE), 7)
    await apb_write(dut, A(0, MODE), 6)
    assert await peek(dut, A(0, MODE)) == 6
    await apb_write(dut, A(0, CMD), 1)
    assert await peek_now(dut, s) & 1 == 1


def pins_high(dut):
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def test_loopback_frames(dut):
    await start(dut)
    await configure(dut, 1, NORMAL, btr=BTR_FAST)
    await configure(dut, 0, LOOP | LISTEN, btr=BTR_FAST)
    assert await peek(dut, A(0, MODE)) == 6
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    await apb_write(dut, A(0, IRQEN), 0x1)
    frames = [
        (0x123 << 18, 8, 0x04030201, 0x08070605),
        ((1 << 30) | 0x1ABCDEF5, 4, 0xCAFEBABE, 0x12345678),
        ((1 << 29) | (0x7F0 << 18) | 0x2AAAA, 5, 0xFFFFFFFF, 0xFFFFFFFF),
        ((1 << 30) | (1 << 29) | 0x0000001, 15, 0x11111111, 0x22222222),
        (0x0, 13, 0x00000000, 0xFFFFFFFF),
        ((1 << 30) | 0x1FFFFFFF, 0, 0x99999999, 0x99999999),
    ]
    for word, dlc, d0, d1 in frames:
        await load_tx(dut, 0, word, dlc, d0, d1)
        await apb_write(dut, A(0, CMD), 1)
        await wait_until(dut, A(0, IRQST), lambda v: v & 2, 4000, each=pins_high,
                         msg="loopback TXI")
        v = await peek(dut, A(0, STATUS))
        assert v == 0x1608, f"STATUS after TXI {hex(v)}"
        rx = await read_rx(dut, 0)
        assert rx == expected_rx(word, dlc, data_bytes(d0, d1)), f"rx {rx}"
        assert await peek(dut, A(0, IRQST)) == 0x3
        pass  # AUDIT: removed redundant ReadOnly
        assert int(dut.IRQ.value) == 1
        assert await peek(dut, IRQSUM) == 1
        await wait_idle(dut, 0)
        assert await peek(dut, A(0, STATUS)) == 0x1200
        await apb_write(dut, A(0, CMD), 4)
        assert st_state(await peek_now(dut, A(0, STATUS))) == 2
        await apb_write(dut, A(0, IRQST), 0x3FF)
        await ReadOnly()
        assert int(dut.IRQ.value) == 0
        assert await peek(dut, A(0, STATUS)) == 0x200
        assert await peek(dut, A(0, ERRCNT)) == 0
        assert await peek(dut, A(0, ECC)) == 0
        assert await peek(dut, A(0, ALC)) == 0
        assert await peek(dut, A(1, STATUS)) == 0x200
        assert await peek(dut, A(1, IRQST)) == 0
    # abort while busy: success wins, no ABI
    word, dlc, d0, d1 = (0x2AA << 18, 2, 0xBEEF, 0)
    await load_tx(dut, 0, word, dlc, d0, d1)
    await apb_write(dut, A(0, CMD), 1)
    await wait_until(dut, A(0, STATUS), lambda v: st_state(v) == 5, 2000)
    await apb_write(dut, A(0, CMD), 2)
    v = await peek_now(dut, A(0, STATUS))
    assert v & 0xF == 0xF, f"STATUS {hex(v)}"
    await wait_until(dut, A(0, IRQST), lambda v: v & 2, 4000, each=pins_high)
    assert await peek(dut, A(0, STATUS)) == 0x1608
    await wait_idle(dut, 0)
    assert await peek(dut, A(0, IRQST)) == 0x3
    assert await peek(dut, A(0, STATUS)) == 0x1200
    assert await read_rx(dut, 0) == expected_rx(word, dlc, data_bytes(d0, d1))
    assert await peek(dut, A(1, STATUS)) == 0x200


@cocotb.test()
async def test_filter_loopback(dut):
    await start(dut)
    await configure(dut, 0, LOOP, btr=BTR_FAST)
    await wait_idle(dut, 0)
    W = (1 << 30) | 0x12345678
    S = (0x2AA << 18) | 0x15555
    R = (1 << 29) | (0x2AA << 18)
    cases = [
        (W, W, 0, True),
        (W, W ^ (1 << 18), 0, False),
        (W, W ^ (1 << 18), 1 << 18, True),
        (W, W | (1 << 31), 0x7FFFFFFF, False),
        (W, W | (1 << 31), 0xFFFFFFFF, True),
        (S, S, 0, False),
        (S, S & 0x7FFC0000, 0, True),
        (R, R & ~(1 << 29), 0, False),
        (R, R, 0, True),
        (W, W ^ (1 << 30), 0, False),
        (W, (~W) & 0xFFFFFFFF, 0xFFFFFFFF, True),
        (W, W ^ 0x1, 0x1, True),
        (W, W ^ 0x10000000, 0x0FFFFFFF, False),
    ]
    for i, (word, acode, amask, acc) in enumerate(cases):
        await apb_write(dut, A(0, ACODE), acode)
        await apb_write(dut, A(0, AMASK), amask)
        await load_tx(dut, 0, word, 2, 0x3412, 0)
        await apb_write(dut, A(0, CMD), 1)
        await wait_until(dut, A(0, IRQST), lambda v: v & 2, 4000)
        v = await peek(dut, A(0, STATUS))
        assert st_rxcnt(v) == (1 if acc else 0), f"case {i}: rxcnt {st_rxcnt(v)}"
        assert await peek(dut, A(0, IRQST)) == (0x3 if acc else 0x2), f"case {i} irq"
        if acc:
            assert await read_rx(dut, 0) == expected_rx(word, 2, data_bytes(0x3412, 0))
            await apb_write(dut, A(0, CMD), 4)
        await wait_idle(dut, 0)
        await apb_write(dut, A(0, IRQST), 0x3FF)


@cocotb.test()
async def test_fifo_overrun(dut):
    await start(dut)
    await configure(dut, 0, LOOP, btr=BTR_FAST)
    await wait_idle(dut, 0)
    exps = []
    for k in range(1, 6):
        word = (0x100 + k) << 18
        exps.append(expected_rx(word, 1, data_bytes(k, 0)))
        if k == 5:
            await apb_write(dut, A(0, IRQST), 0x3FF)
        await load_tx(dut, 0, word, 1, k, 0)
        await apb_write(dut, A(0, IRQST), 0x2)  # AUDIT: clear TXI of the previous frame, else the wait returns at once
        await apb_write(dut, A(0, CMD), 1)
        await wait_until(dut, A(0, IRQST), lambda v: v & 2, 4000)
        v = await peek(dut, A(0, STATUS))
        assert st_rxcnt(v) == min(k, 4), f"frame {k} rxcnt {st_rxcnt(v)}"
        assert await read_rx(dut, 0) == exps[0]
        irq = await peek(dut, A(0, IRQST))
        if k < 5:
            assert irq & 0x8 == 0 and irq & 0x1 == 1, f"frame {k} irq {hex(irq)}"
        else:
            assert irq == 0xA, f"overrun irq {hex(irq)}"
        await wait_idle(dut, 0)
    assert await peek(dut, 0x050) == 0
    assert await peek(dut, 0x07C) == 0
    # entering reset keeps the FIFO, pop works in reset mode
    await apb_write(dut, A(0, MODE), 1)
    assert await peek(dut, A(0, MODE)) == 5
    assert await peek(dut, A(0, STATUS)) == 0x4000
    assert await read_rx(dut, 0) == exps[0]
    for k in range(1, 4):
        await apb_write(dut, A(0, CMD), 4)
        v = await peek_now(dut, A(0, RXID))
        assert v == exps[k][0], f"pop {k}: {hex(v)}"
        assert await read_rx(dut, 0) == exps[k]
        assert st_rxcnt(await peek(dut, A(0, STATUS))) == 4 - k
    await apb_write(dut, A(0, CMD), 4)
    assert await peek_now(dut, A(0, STATUS)) == 0
    assert await read_rx(dut, 0) == (0, 0, 0, 0)
    await apb_write(dut, A(0, CMD), 4)
    assert await peek_now(dut, A(0, STATUS)) == 0
    assert await read_rx(dut, 0) == (0, 0, 0, 0)


@cocotb.test()
async def test_tx_decode_normal(dut):
    await start(dut)
    await configure(dut, 0, NORMAL, errcnt=5)
    await configure(dut, 1, NORMAL, errcnt=3 << 16)
    frames = [
        (0x000, 8, 0xFFFFFFFF, 0x00FF00FF),
        ((1 << 30) | 0x15A5A5A5, 4, 0x0F1E2D3C, 0),
        ((1 << 29) | (0x6B3 << 18) | 0x1F, 2, 0x11223344, 0x55667788),
        ((1 << 30) | 0x1FFFFFFF, 10, 0x80402010, 0x08040201),
    ]
    for word, dlc, d0, d1 in frames:
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        await apb_write(dut, A(0, IRQST), 0x3FF)
        await apb_write(dut, A(1, IRQST), 0x3FF)
        await load_tx(dut, 0, word, dlc, d0, d1)
        trace = []
        stop = [False]
        cocotb.start_soon(monitor(dut, trace, stop))
        await apb_write(dut, A(0, CMD), 1)
        await wait_until(dut, A(0, IRQST), lambda v: v & 2, 6000, step=2, msg="TXI")
        await ClockCycles(dut.PCLK, 60)
        stop[0] = True
        await ClockCycles(dut.PCLK, 2)
        data = data_bytes(d0, d1)
        raw = frame_raw(word, dlc, data, ack=0)
        dec = decode(trace, len(raw), BT_DEF)
        assert dec == raw, f"frame {hex(word)} bits\n got {dec}\n exp {raw}"
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        assert await read_rx(dut, 1) == expected_rx(word, dlc, data)
        assert await peek(dut, A(0, IRQST)) == 0x2
        assert await peek(dut, A(1, IRQST)) == 0x1
        assert st_rxcnt(await peek(dut, A(0, STATUS))) == 0
        await apb_write(dut, A(1, CMD), 4)
    assert await peek(dut, A(0, ERRCNT)) == 1
    assert await peek(dut, A(1, ERRCNT)) == 0
    assert await peek(dut, A(0, ECC)) == 0
    assert await peek(dut, A(1, ECC)) == 0


EXT_FRAMES = [
    (0x5A3 << 18, 8, [1, 2, 3, 4, 5, 6, 7, 8], {}),
    ((1 << 30) | 0x0ABCDEF5, 3, [0xDE, 0xAD, 0xBE], {}),
    ((1 << 29) | (0x7F0 << 18), 5, [], {}),
    ((1 << 30) | (1 << 29) | 0x1555AAAA, 15, [], {}),
    (0x001 << 18, 12, [0xFF, 0x00, 0xFF, 0x00, 0x0F, 0xF0, 0x33, 0xCC], {}),
    (0, 0, [], {}),
    ((1 << 30) | 0x00000F0F, 2, [0x55, 0xAA], {"srr": 0, "r1": 1, "r0": 1}),
    (0x3FF << 18, 1, [0x80], {"r0": 1}),
]


@cocotb.test()
async def test_ext_rx_frames(dut):
    await start(dut)
    bword = expected_rx(EXT_FRAMES[1][0], EXT_FRAMES[1][1], pad(EXT_FRAMES[1][2]))[0]
    await configure(dut, 0, NORMAL)
    await configure(dut, 1, NORMAL, acode=bword, amask=0)
    for word, dlc, data, kw in EXT_FRAMES:
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        d = pad(data)
        raw = frame_raw(word, dlc, d, ack=1, **kw)
        res = await ext_send(dut, raw)
        ack_idx = len(raw) - 9
        check_levels(res, raw, ack_idx, 0, f"frame {hex(word)}")
        assert res[ack_idx][1] == 0 and res[ack_idx][2] == 0
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        rx = await read_rx(dut, 0)
        assert rx == expected_rx(word, dlc, d), f"frame {hex(word)}: rx {rx}"
        assert st_rxcnt(await peek(dut, A(0, STATUS))) == 1
        assert await peek(dut, A(0, IRQST)) == 0x1
        await apb_write(dut, A(0, CMD), 4)
        await apb_write(dut, A(0, IRQST), 0x3FF)
    assert st_rxcnt(await peek(dut, A(1, STATUS))) == 1
    w, dl, dd, _ = EXT_FRAMES[1]
    assert await read_rx(dut, 1) == expected_rx(w, dl, pad(dd))
    assert await peek(dut, A(1, IRQST)) == 0x1
    for ch in (0, 1):
        assert await peek(dut, A(ch, ERRCNT)) == 0
        assert await peek(dut, A(ch, ECC)) == 0


@cocotb.test()
async def test_ext_rx_errors(dut):
    await start(dut)
    await configure(dut, 0, NORMAL)
    await configure(dut, 1, LISTEN)
    word, dlc, d = (0x5A3 << 18, 2, pad([0x12, 0x34]))

    async def settle():
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)

    # CRC error
    await settle()
    raw = frame_raw(word, dlc, d, ack=1, crc_xor=1)
    res = await ext_send(dut, raw)
    n = len(raw)
    for i in range(n - 9):
        assert res[i][0] == raw[i], f"crc frame bit {i}"
    assert res[n - 9][0] == 1, "ACK given despite CRC error"
    assert res[n - 8][0] == 1
    for i in range(n - 7, n - 1):
        assert res[i][0] == 0 and res[i][1] == 0, f"error flag bit {i}"
    assert res[n - 1][0] == 1
    assert all(r[2] == 1 for r in res)
    await settle()
    assert await peek(dut, A(0, ECC)) == 0x5
    assert await peek(dut, A(1, ECC)) == 0x5
    assert await peek(dut, A(0, ERRCNT)) == 1 << 16
    assert await peek(dut, A(1, ERRCNT)) == 0
    assert await peek(dut, A(0, IRQST)) == 0x20
    assert await peek(dut, A(1, IRQST)) == 0x20
    assert st_rxcnt(await peek(dut, A(0, STATUS))) == 0
    assert st_rxcnt(await peek(dut, A(1, STATUS))) == 0
    for ch in (0, 1):
        await apb_write(dut, A(ch, IRQST), 0x3FF)

    # form error at CRC delimiter
    await settle()
    st = frame_stuffed(word, dlc, d)
    raw = st + [0] + [1] * 12
    res = await ext_send(dut, raw)
    dd = len(st)
    for i in range(dd + 1):
        assert res[i][0] == raw[i]
    for i in range(dd + 1, dd + 7):
        assert res[i][0] == 0 and res[i][1] == 0, f"form flag {i}"
    assert res[dd + 7][0] == 1
    assert all(r[2] == 1 for r in res)
    await settle()
    assert await peek(dut, A(0, ECC)) == 0x3
    assert await peek(dut, A(1, ECC)) == 0x3
    assert await peek(dut, A(0, ERRCNT)) == 2 << 16
    assert await peek(dut, A(1, ERRCNT)) == 0
    for ch in (0, 1):
        await apb_write(dut, A(ch, IRQST), 0x3FF)

    # stuff errors with dominant bits after the flag (rules 1, 2, 4)
    for nz, exp_rec in ((16, 11), (22, 28)):
        await settle()
        raw = [0] * nz + [1] * 14
        res = await ext_send(dut, raw)
        for i, (lvl, t0, t1) in enumerate(res):
            assert lvl == raw[i] or (6 <= i <= 11 and lvl == 0), f"stuff lvl {i}"
            assert t0 == (0 if 6 <= i <= 11 else 1), f"stuff tx0 bit {i}: {t0}"
            assert t1 == 1
        await settle()
        assert await peek(dut, A(0, ECC)) == 0x2
        assert await peek(dut, A(1, ECC)) == 0x2
        v = await peek(dut, A(0, ERRCNT))
        assert v == exp_rec << 16, f"REC {v >> 16} exp {exp_rec}"
        assert await peek(dut, A(1, ERRCNT)) == 0
        assert await peek(dut, A(0, IRQST)) == 0x20
        for ch in (0, 1):
            await apb_write(dut, A(ch, IRQST), 0x3FF)

    # good frame: REC decrements, listen-only stores without ACK
    await settle()
    raw = frame_raw(word, dlc, d, ack=1)
    res = await ext_send(dut, raw)
    check_levels(res, raw, len(raw) - 9, 0, "good")
    assert all(r[2] == 1 for r in res)
    await settle()
    assert await peek(dut, A(0, ERRCNT)) == 27 << 16
    assert await peek(dut, A(1, ERRCNT)) == 0
    for ch in (0, 1):
        assert await read_rx(dut, ch) == expected_rx(word, dlc, d)
        assert await peek(dut, A(ch, IRQST)) == 0x1


@cocotb.test()
async def test_overload(dut):
    await start(dut)
    await configure(dut, 0, NORMAL)
    word, dlc, d = ((1 << 30) | 0x0123456, 1, pad([0xA5]))
    frame = frame_raw(word, dlc, d, ack=1)
    fl = len(frame)
    cases = []
    cases.append((frame + [0] + [1] * 12, [fl], "interm1"))
    f2 = list(frame)
    f2[-1] = 0
    cases.append((f2 + [1] * 12, [fl - 1], "eof7"))
    cases.append((frame + [1, 0] + [1] * 12, [fl + 1], "interm2"))
    cases.append((frame + [0] + [1] * 13 + [0] + [1] * 12, [fl, fl + 14], "ovl delim8"))
    for raw, starts, label in cases:
        await wait_idle(dut, 0)
        res = await ext_send(dut, raw)
        ack_idx = fl - 9
        flagbits = set()
        for o in starts:
            for i in range(o + 1, o + 7):
                flagbits.add(i)
        for i, (lvl, t0, _t1) in enumerate(res):
            if i == ack_idx:
                assert lvl == 0 and t0 == 0
            elif i in flagbits:
                assert lvl == 0 and t0 == 0, f"{label}: overload flag bit {i}"
            else:
                assert lvl == raw[i], f"{label}: bit {i} lvl {lvl}"
        await wait_idle(dut, 0)
        assert await peek(dut, A(0, IRQST)) == 0x201, label
        assert await peek(dut, A(0, ECC)) == 0
        assert await peek(dut, A(0, ERRCNT)) == 0
        assert st_rxcnt(await peek(dut, A(0, STATUS))) == 1
        assert await read_rx(dut, 0) == expected_rx(word, dlc, d)
        await apb_write(dut, A(0, CMD), 4)
        await apb_write(dut, A(0, IRQST), 0x3FF)


@cocotb.test()
async def test_rec_ack(dut):
    await start(dut)
    word, dlc, d = (0x456 << 18, 0, pad([]))
    for pre, post in ((1 << 16, 0), (127 << 16, 126 << 16), (128 << 16, 120 << 16),
                      ((200 << 16) | 50, (120 << 16) | 50), (255 << 16, 120 << 16),
                      (0, 0)):
        await configure(dut, 0, NORMAL, errcnt=pre)
        await wait_idle(dut, 0)
        raw = frame_raw(word, dlc, d, ack=1)
        res = await ext_send(dut, raw)
        check_levels(res, raw, len(raw) - 9, 0, f"rec {hex(pre)}")
        await wait_idle(dut, 0)
        v = await peek(dut, A(0, ERRCNT))
        assert v == post, f"pre {hex(pre)}: {hex(v)} exp {hex(post)}"
        assert await read_rx(dut, 0) == expected_rx(word, dlc, d)
        await apb_write(dut, A(0, CMD), 4)


@cocotb.test()
async def test_listen_only(dut):
    await start(dut)
    await configure(dut, 1, LISTEN, errcnt=5 << 16)
    await apb_write(dut, A(1, CMD), 1)
    assert await peek_now(dut, A(1, STATUS)) & 1 == 0
    await wait_idle(dut, 1)
    w1, l1, d1 = (0x111 << 18, 3, pad([9, 8, 7]))
    raw = frame_raw(w1, l1, d1, ack=1)
    res = await ext_send(dut, raw)
    check_levels(res, raw, -1, 0, "listen1")
    assert all(r[2] == 1 for r in res)
    await wait_idle(dut, 1)
    assert await read_rx(dut, 1) == expected_rx(w1, l1, d1)
    assert await peek(dut, A(1, IRQST)) == 0x1
    assert await peek(dut, A(1, ERRCNT)) == 5 << 16
    assert await peek(dut, A(1, ECC)) == 0
    await configure(dut, 0, NORMAL)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    w2, l2, d2 = ((1 << 30) | 0x0F0F0F0, 6, pad([1, 2, 3, 4, 5, 6]))
    raw = frame_raw(w2, l2, d2, ack=1)
    res = await ext_send(dut, raw)
    check_levels(res, raw, len(raw) - 9, 0, "listen2")
    assert all(r[2] == 1 for r in res)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    assert st_rxcnt(await peek(dut, A(1, STATUS))) == 2
    await apb_write(dut, A(1, CMD), 4)
    assert await read_rx(dut, 1) == expected_rx(w2, l2, d2)
    assert await read_rx(dut, 0) == expected_rx(w2, l2, d2)
    assert await peek(dut, A(1, ERRCNT)) == 5 << 16
    assert await peek(dut, A(0, ERRCNT)) == 0


@cocotb.test()
async def test_ack_error_passive(dut):
    await start(dut)
    await configure(dut, 0, NORMAL, btr=BTR_FAST)
    await wait_idle(dut, 0)
    await load_tx(dut, 0, 0x2A5 << 18, 1, 0x5A, 0)
    await apb_write(dut, A(0, CMD), 1)
    seen = []
    waited = 0
    while True:
        v = await peek(dut, A(0, ERRCNT))
        assert v >> 16 == 0
        tec = v & 0x1FF
        if not seen or seen[-1] != tec:
            seen.append(tec)
        if tec >= 128:
            break
        assert waited < 20000, f"TEC stuck at {tec}"
        await ClockCycles(dut.PCLK, 7)
        waited += 8
    assert seen == list(range(0, 129, 8)), f"TEC sequence {seen}"
    assert await peek(dut, A(0, ECC)) == 0xC
    v = await peek(dut, A(0, STATUS))
    assert v & 0x71 == 0x31, f"STATUS {hex(v)}"
    assert await peek(dut, A(0, IRQST)) == 0xE0
    states = set()
    for _ in range(1000):
        v = await peek(dut, A(0, STATUS))
        states.add(st_state(v))
        await ClockCycles(dut.PCLK, 1)
    assert 3 in states and 5 in states and 7 in states, f"states {states}"
    assert await peek(dut, A(0, ERRCNT)) == 128
    await apb_write(dut, A(0, CMD), 2)
    await wait_until(dut, A(0, STATUS), lambda x: x & 1 == 0, 2000)
    assert await peek(dut, A(0, IRQST)) & 0x6 == 0x4
    await wait_idle(dut, 0)
    for _ in range(300):
        v = await peek(dut, A(0, STATUS))
        assert st_state(v) == 2
        assert int(dut.can0_tx_o.value) == 1
        await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, A(0, ERRCNT)) == 128


@cocotb.test()
async def test_bus_off_recovery(dut):
    await start(dut)
    await configure(dut, 0, NORMAL, btr=BTR_FAST, errcnt=255)
    s = A(0, STATUS)
    v = await peek(dut, s)
    assert v & 0xFF == 0x30
    await apb_write(dut, A(0, IRQST), 0x3FF)
    await wait_idle(dut, 0)
    await load_tx(dut, 0, 0x155 << 18, 0, 0, 0)
    await apb_write(dut, A(0, CMD), 1)
    await wait_until(dut, s, lambda x: st_state(x) == 7, 3000)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    v = await wait_until(dut, s, lambda x: st_state(x) == 9, 300)
    assert v == 0x951, f"STATUS {hex(v)}"
    assert await peek(dut, A(0, ERRCNT)) == 263
    assert await peek(dut, A(0, ECC)) == 0xC
    assert await peek(dut, A(0, IRQST)) == 0x1A0
    await ClockCycles(dut.PCLK, 300)
    assert await peek(dut, A(0, RECOV)) == 0
    assert await peek(dut, s) == 0x951
    assert int(dut.can0_tx_o.value) == 1
    await apb_write(dut, A(0, IRQST), 0x3FF)
    await apb_write(dut, A(0, CMD), 2)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, s) == 0x950
    assert await peek(dut, A(0, IRQST)) == 0x4
    await apb_write(dut, A(0, MODE), 1)
    assert await peek_now(dut, s) == 0x050
    await apb_write(dut, A(0, MODE), 0)
    assert await peek_now(dut, s) == 0x950
    assert await peek(dut, A(0, ERRCNT)) == 263
    await apb_write(dut, A(0, IRQST), 0x3FF)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    t_rel = cyc()
    mid_checked = False
    while True:
        await ClockCycles(dut.PCLK, 7)
        v = await peek(dut, s)
        el = cyc() - t_rel
        if st_state(v) != 9:
            break
        assert el < 1420 * 9, "recovery too slow"
        assert int(dut.can0_tx_o.value) == 1
        if not mid_checked and el > 6000:
            r = await peek(dut, A(0, RECOV))
            run = r & 0xF
            runs = (r >> 8) & 0x7F
            assert r & 0xFFFF80F0 == 0 and run <= 10, f"RECOV {hex(r)}"
            nb = (cyc() - t_rel) // 9
            assert abs(runs * 11 + run - nb) <= 2, f"RECOV {hex(r)} after {nb} bits"
            mid_checked = True
    assert mid_checked
    assert 1406 * 9 <= el <= 1408 * 9 + 12, f"recovery took {el} cycles"
    assert v == 0x200, f"STATUS after recovery {hex(v)}"
    assert await peek(dut, A(0, ERRCNT)) == 0
    assert await peek(dut, A(0, RECOV)) == 0
    assert await peek(dut, A(0, IRQST)) == 0x140


@cocotb.test()
async def test_arbitration(dut):
    await start(dut)
    await configure(dut, 0, NORMAL)
    await configure(dut, 1, NORMAL)
    pairs = [
        (0x123 << 18, 0x125 << 18, 1, 8),
        ((1 << 29) | (0x3C5 << 18), 0x3C5 << 18, 0, 11),
        (0x2B4 << 18, (1 << 30) | (0x2B4 << 18) | 0x1, 1, 11),
        ((1 << 30) | (0x2B4 << 18) | 0x3, (1 << 29) | (0x2B4 << 18), 0, 12),
        ((1 << 30) | (0x111 << 18) | (0x3FFFF ^ (1 << 12)), (1 << 30) | (0x111 << 18) | 0x3FFFF,
         1, 18),
        ((1 << 30) | (1 << 29) | 0x0ABCDEF, (1 << 30) | 0x0ABCDEF, 0, 31),
    ]
    alc_prev = [0, 0]
    for k, (w0, w1, loser, alc) in enumerate(pairs):
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        for ch in (0, 1):
            await apb_write(dut, A(ch, IRQST), 0x3FF)
        dd = (0xA0 + k, 0xB0 + k)
        words = (w0, w1)
        await load_tx(dut, 0, w0, 1, dd[0], 0)
        await load_tx(dut, 1, w1, 1, dd[1], 0)
        await apb_write(dut, A(0, CMD), 1)
        await apb_write(dut, A(1, CMD), 1)
        await wait_until(dut, A(0, IRQST), lambda v: v & 2, 8000, step=4, msg="TXI ch0")
        await wait_until(dut, A(1, IRQST), lambda v: v & 2, 8000, step=4, msg="TXI ch1")
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        winner = 1 - loser
        assert await peek(dut, A(loser, ALC)) == alc, f"pair {k} ALC"
        assert await peek(dut, A(winner, ALC)) == alc_prev[winner], f"pair {k} winner ALC"
        alc_prev[loser] = alc
        assert await peek(dut, A(loser, IRQST)) == 0x13, f"pair {k} loser irq"
        assert await peek(dut, A(winner, IRQST)) == 0x03, f"pair {k} winner irq"
        rx = await read_rx(dut, loser)
        assert rx == expected_rx(words[winner], 1, data_bytes(dd[winner], 0)), f"pair {k}"
        rx = await read_rx(dut, winner)
        assert rx == expected_rx(words[loser], 1, data_bytes(dd[loser], 0)), f"pair {k}"
        for ch in (0, 1):
            v = await peek(dut, A(ch, STATUS))
            assert v == 0x1200, f"pair {k} ch{ch} STATUS {hex(v)}"
            assert await peek(dut, A(ch, ERRCNT)) == 0
            assert await peek(dut, A(ch, ECC)) == 0
            await apb_write(dut, A(ch, CMD), 4)
