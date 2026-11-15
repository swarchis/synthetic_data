import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

CLK_NS = 10
M32 = 0xFFFFFFFF
CH = (0x000, 0x100)
MODE, CMD, STATUS, BTR, ERRCNT, ECC, ALC, RECOV = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
IRQST, IRQEN, ACODE, AMASK, TXID, TXDLC, TXD0, TXD1 = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C
RXID, RXDLC, RXD0, RXD1 = 0x40, 0x44, 0x48, 0x4C
VERSION, IRQSUM = 0x200, 0x204


def timing(brp, prop, ps1, ps2, sjw=0):
    q = brp + 1
    tseg1 = prop + ps1 + 2
    p2 = ps2 + 1 if ps2 >= 1 else 2
    btr = brp | (prop << 6) | (ps1 << 9) | (ps2 << 12) | (sjw << 16)
    return btr, q * (1 + tseg1 + p2), q * (1 + tseg1)


DEF_T = timing(1, 2, 1, 2)    # 0x2281, 18 cycles/bit, sample at 12
FAST_T = timing(0, 2, 0, 1)   # 7 cycles/bit, sample at 5
EXT_T = timing(0, 3, 1, 2)    # 10 cycles/bit


def now():
    return int(round(get_sim_time("ns")))


async def wait_until(t):
    d = t - now()
    if d > 0:
        await Timer(d, "ns")


async def init(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)


async def wr(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data & M32
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    t = now()
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    return t


async def rd(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await Timer(2, "ns")
    value = int(dut.PRDATA.value)
    assert int(dut.PREADY.value) == 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


class LowMon:
    def __init__(self, sig):
        self.sig = sig
        self.total = 0
        cocotb.start_soon(self._run())

    async def _run(self):
        while True:
            await FallingEdge(self.sig)
            t0 = now()
            await RisingEdge(self.sig)
            self.total += now() - t0

    def cycles(self):
        return int(round(self.total / CLK_NS))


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
    run = 0
    last = None
    for b in bits:
        out.append(b)
        if b == last:
            run += 1
        else:
            run = 1
            last = b
        if run == 5:
            out.append(1 - b)
            last = 1 - b
            run = 1
    return out


def frame_bits(idw, dlc, data, crc_xor=0, ack=1):
    ide = (idw >> 30) & 1
    rtr = (idw >> 29) & 1
    bits = [0]
    bits += [(idw >> (28 - i)) & 1 for i in range(11)]
    if ide:
        bits += [1, 1]
        bits += [(idw >> (17 - i)) & 1 for i in range(18)]
        bits += [rtr, 0, 0]
    else:
        bits += [rtr, 0, 0]
    bits += [(dlc >> (3 - i)) & 1 for i in range(4)]
    n = 0 if rtr else min(dlc, 8)
    for i in range(8 * n):
        bits.append((data >> (8 * (i // 8) + 7 - (i % 8))) & 1)
    c = crc15(bits) ^ crc_xor
    bits = bits + [(c >> (14 - i)) & 1 for i in range(15)]
    return stuff(bits) + [1, ack, 1] + [1] * 7


def rx_expect(idw, dlc, data):
    ide = (idw >> 30) & 1
    rtr = (idw >> 29) & 1
    rid = idw & 0x7FFFFFFF
    if not ide:
        rid &= 0x7FFC0000
    n = 0 if rtr else min(dlc, 8)
    d = data & ((1 << (8 * n)) - 1)
    return rid, dlc & 0xF, d & M32, (d >> 32) & M32


async def load_tx(dut, ch, f):
    b = CH[ch]
    await wr(dut, b + TXID, f[0])
    await wr(dut, b + TXDLC, f[1])
    await wr(dut, b + TXD0, f[2] & M32)
    await wr(dut, b + TXD1, (f[2] >> 32) & M32)


async def check_rx(dut, ch, f):
    b = CH[ch]
    e = rx_expect(f[0], f[1], f[2])
    got = (await rd(dut, b + RXID), await rd(dut, b + RXDLC), await rd(dut, b + RXD0), await rd(dut, b + RXD1))
    assert got == e, f"ch{ch} rx frame {[hex(x) for x in got]} != {[hex(x) for x in e]}"


async def check_rx_empty(dut, ch):
    b = CH[ch]
    for off in (RXID, RXDLC, RXD0, RXD1):
        assert await rd(dut, b + off) == 0


async def wait_irq(dut, ch, mask, max_cycles, step=50):
    waited = 0
    while True:
        v = await rd(dut, CH[ch] + IRQST)
        if (v & mask) == mask:
            return v
        assert waited < max_cycles, f"timeout waiting IRQST mask {mask:#x}, last {v:#x}"
        await ClockCycles(dut.PCLK, step)
        waited += step + 3


async def drive(dut, bits, bc):
    await FallingEdge(dut.PCLK)
    for b in bits:
        dut.can_rx_i.value = b
        await Timer(bc * CLK_NS, "ns")
    dut.can_rx_i.value = 1


async def bits_wait(n, bc):
    await Timer(n * bc * CLK_NS, "ns")


# ---------------------------------------------------------------- registers

@cocotb.test()
async def test_reset_values(dut):
    await init(dut)
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    rv = {MODE: 1, BTR: 0x2281}
    for ch in (0, 1):
        for off in range(0, 0x100, 4):
            v = await rd(dut, CH[ch] + off)
            assert v == rv.get(off, 0), f"reset value ch{ch} off {off:#x}: {v:#x}"
    assert await rd(dut, VERSION) == 0x43414E02
    assert await rd(dut, IRQSUM) == 0
    for a in range(0x208, 0x300, 4):
        assert await rd(dut, a) == 0
    for a in (0x300, 0x328, 0x30C, 0xFF00, 0x1000, 0x100C, 0x8000, 0x0400, 0x0300):
        assert await rd(dut, a) == 0, f"unmapped {a:#x}"
    for a in (0x201, 0x202, 0x203, 0x10200, 0xFFFF0200):
        assert await rd(dut, a) == 0x43414E02
    assert await rd(dut, 0xABCD010C) == 0x2281
    assert await rd(dut, 0x12340003) == 1
    # combinational read without transfer
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = VERSION
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x43414E02
    dut.PADDR.value = CH[1] + BTR
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x2281
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def test_reg_rw(dut):
    await init(dut)
    rnd = random.Random(1234)
    masks = {IRQEN: 0x3FF, ACODE: M32, AMASK: M32, TXID: 0x7FFFFFFF, TXDLC: 0xF, TXD0: M32, TXD1: M32,
             BTR: 0x37FFF, ERRCNT: 0x00FF01FF}
    for ch in (0, 1):
        for off in masks:
            await wr(dut, CH[ch] + off, M32)
    for ch in (0, 1):
        for off, m in masks.items():
            v = await rd(dut, CH[ch] + off)
            assert v == m, f"all-ones ch{ch} {off:#x}: {v:#x}"
        assert await rd(dut, CH[ch] + STATUS) == 0x50
        assert await rd(dut, CH[ch] + IRQST) == 0x140
        assert await rd(dut, CH[ch] + MODE) == 1
    assert int(dut.IRQ.value) == 1
    assert await rd(dut, IRQSUM) == 3
    for ch in (0, 1):
        for off in masks:
            await wr(dut, CH[ch] + off, 0)
    for ch in (0, 1):
        for off in masks:
            assert await rd(dut, CH[ch] + off) == 0
        assert await rd(dut, CH[ch] + STATUS) == 0
    assert int(dut.IRQ.value) == 0
    vals = {}
    for ch in (0, 1):
        for off in masks:
            v = rnd.getrandbits(32)
            vals[(ch, off)] = v
            await wr(dut, CH[ch] + off, v)
    for ch in (0, 1):
        for off, m in masks.items():
            v = await rd(dut, CH[ch] + off)
            assert v == vals[(ch, off)] & m, f"random ch{ch} {off:#x}"
    # read-only / unmapped writes
    for ch in (0, 1):
        await wr(dut, CH[ch] + ERRCNT, 0)
        vals[(ch, ERRCNT)] = 0
        await wr(dut, CH[ch] + IRQEN, 0)
        vals[(ch, IRQEN)] = 0
        await wr(dut, CH[ch] + IRQST, 0x3FF)
        for off in (STATUS, ECC, ALC, RECOV, RXID, RXDLC, RXD0, RXD1, CMD, 0x50, 0x80, 0xFC):
            await wr(dut, CH[ch] + off, M32)
    for a in (VERSION, IRQSUM, 0x228, 0x328, 0x1028, 0x330, 0x80028, 0x0428):
        if a == 0x80028:
            continue
        await wr(dut, a, 0x5A5A5A5A)
    for ch in (0, 1):
        for off in (STATUS, ECC, ALC, RECOV, RXID, RXDLC, RXD0, RXD1, CMD, IRQST):
            assert await rd(dut, CH[ch] + off) == 0, f"ro ch{ch} {off:#x}"
        for off, m in masks.items():
            assert await rd(dut, CH[ch] + off) == vals[(ch, off)] & m
        assert await rd(dut, CH[ch] + MODE) == 1
    assert await rd(dut, VERSION) == 0x43414E02
    assert await rd(dut, IRQSUM) == 0
    # address aliasing (upper and low bits ignored)
    await wr(dut, 0xABCD0000 | 0x128 | 0x2, 0x13572468)
    assert await rd(dut, CH[1] + ACODE) == 0x13572468
    assert await rd(dut, CH[0] + ACODE) == vals[(0, ACODE)]
    await wr(dut, 0x00010000 | 0x02C | 0x1, 0x0BADF00D)
    assert await rd(dut, CH[0] + AMASK) == 0x0BADF00D
    assert await rd(dut, CH[1] + AMASK) == vals[(1, AMASK)]
    # non-access cycles do not write
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = CH[0] + ACODE
    dut.PWDATA.value = 0x11111111
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PWDATA.value = 0x22222222
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    dut.PWDATA.value = 0x33333333
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    assert await rd(dut, CH[0] + ACODE) == vals[(0, ACODE)]
    # MODE semantics
    b = CH[0]
    await wr(dut, b + BTR, 0x2281)
    await wr(dut, b + MODE, M32)
    assert await rd(dut, b + MODE) == 7
    await wr(dut, b + MODE, 0)
    assert await rd(dut, b + MODE) == 0
    await wr(dut, b + BTR, 0x1234)
    assert await rd(dut, b + BTR) == 0x2281
    await wr(dut, b + ERRCNT, 0x00050005)
    assert await rd(dut, b + ERRCNT) == 0
    await wr(dut, b + MODE, 6)
    assert await rd(dut, b + MODE) == 0
    await wr(dut, b + MODE, 7)
    assert await rd(dut, b + MODE) == 1
    assert await rd(dut, b + STATUS) == 0
    await wr(dut, b + MODE, 6)
    assert await rd(dut, b + MODE) == 6
    await wr(dut, b + MODE, 1)
    assert await rd(dut, b + MODE) == 7
    await wr(dut, b + MODE, 3)
    assert await rd(dut, b + MODE) == 3
    await wr(dut, b + BTR, 0x00012345)
    assert await rd(dut, b + BTR) == 0x00012345
    await wr(dut, b + BTR, 0x2281)
    await wr(dut, b + MODE, 2)
    assert await rd(dut, b + MODE) == 2
    await wr(dut, b + CMD, 1)
    assert (await rd(dut, b + STATUS)) & 0xF == 0
    await wr(dut, b + MODE, 5)
    assert await rd(dut, b + MODE) == 3
    assert await rd(dut, CH[1] + MODE) == 1
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1
    # asynchronous reset
    await wr(dut, b + ACODE, 0xDEADBEEF)
    await wr(dut, CH[1] + IRQEN, 0x155)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = b + ACODE
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0xDEADBEEF
    await Timer(1, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0, "reset must be asynchronous"
    dut.PADDR.value = b + MODE
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 1
    await wr(dut, b + ACODE, 5)
    await wr(dut, b + MODE, 0)
    assert await rd(dut, b + ACODE) == 0
    assert await rd(dut, b + MODE) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    for ch in (0, 1):
        assert await rd(dut, CH[ch] + MODE) == 1
        assert await rd(dut, CH[ch] + BTR) == 0x2281
        for off in (IRQEN, ACODE, AMASK, TXID, TXDLC, TXD0, TXD1, ERRCNT, IRQST, STATUS):
            assert await rd(dut, CH[ch] + off) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_irq_errcnt_status(dut):
    await init(dut)
    for ch in (0, 1):
        b = CH[ch]

        async def step(err, st, irq):
            await wr(dut, b + IRQST, 0x3FF)
            await wr(dut, b + ERRCNT, err)
            assert await rd(dut, b + ERRCNT) == err
            v = await rd(dut, b + STATUS)
            assert v == st, f"status {v:#x} != {st:#x} for errcnt {err:#x}"
            v = await rd(dut, b + IRQST)
            assert v == irq, f"irqst {v:#x} != {irq:#x} for errcnt {err:#x}"

        await step(96, 0x10, 0x40)
        assert int(dut.IRQ.value) == 0
        assert await rd(dut, IRQSUM) == 0
        await wr(dut, b + IRQEN, 0x40)
        assert int(dut.IRQ.value) == 1
        assert await rd(dut, IRQSUM) == (1 << ch)
        await wr(dut, b + IRQEN, 0x3BF)
        assert int(dut.IRQ.value) == 0
        assert await rd(dut, IRQSUM) == 0
        await wr(dut, b + IRQEN, 0x3FF)
        assert int(dut.IRQ.value) == 1
        await wr(dut, b + IRQST, 0)
        assert await rd(dut, b + IRQST) == 0x40
        await wr(dut, b + IRQST, 0x3BF)
        assert await rd(dut, b + IRQST) == 0x40
        await wr(dut, b + IRQST, 0x40)
        assert await rd(dut, b + IRQST) == 0
        assert int(dut.IRQ.value) == 0
        await step(128 << 16, 0x30, 0x80)
        await step(256, 0x50, 0x180)
        await step(0, 0x00, 0x140)
        await step(95 | (95 << 16), 0x00, 0x000)
        await step(127 | (127 << 16), 0x10, 0x040)
        await step(255, 0x30, 0x080)
        await step(511 | (255 << 16), 0x50, 0x180)
        await step(96 << 16, 0x10, 0x100)
        await step(128, 0x30, 0x080)
        await step(96, 0x10, 0x080)
        await step(0, 0x00, 0x040)
        await wr(dut, b + IRQST, 0x3FF)
        await wr(dut, b + IRQEN, 0)
        assert int(dut.IRQ.value) == 0
    # both channels in the summary
    await wr(dut, CH[0] + ERRCNT, 96)
    await wr(dut, CH[1] + ERRCNT, 256)
    await wr(dut, CH[0] + IRQEN, 0x040)
    assert await rd(dut, IRQSUM) == 1
    await wr(dut, CH[1] + IRQEN, 0x100)
    assert await rd(dut, IRQSUM) == 3
    assert int(dut.IRQ.value) == 1
    await wr(dut, CH[0] + IRQST, 0x040)
    assert await rd(dut, IRQSUM) == 2
    assert int(dut.IRQ.value) == 1
    await wr(dut, CH[1] + IRQST, 0x040)
    assert await rd(dut, IRQSUM) == 2
    await wr(dut, CH[1] + IRQST, 0x100)
    assert await rd(dut, IRQSUM) == 0
    assert int(dut.IRQ.value) == 0
    assert await rd(dut, CH[1] + IRQST) == 0x040


@cocotb.test()
async def test_bus_integration(dut):
    await init(dut)
    btr, bc, sp = DEF_T
    tL = await wr(dut, CH[0] + MODE, 0)
    dut.PADDR.value = CH[0] + STATUS
    while True:
        await FallingEdge(dut.PCLK)
        c = (now() - tL - 5) // CLK_NS
        if c > sp + 10 * bc + 40:
            break
        exp = 0x100 if c < sp + 10 * bc else 0x200
        assert int(dut.PRDATA.value) == exp, f"STATUS at cycle {c}: {int(dut.PRDATA.value):#x}"
        assert int(dut.can0_tx_o.value) == 1
    tL = await wr(dut, CH[1] + MODE, 0)
    dut.PADDR.value = CH[1] + RECOV
    while True:
        await FallingEdge(dut.PCLK)
        c = (now() - tL - 5) // CLK_NS
        if c > sp + 10 * bc + 40:
            break
        if c < sp:
            exp = 0
        else:
            k = (c - sp) // bc
            exp = k + 1 if k < 10 else 0
        assert int(dut.PRDATA.value) == exp, f"RECOV at cycle {c}: {int(dut.PRDATA.value):#x}"
    assert await rd(dut, CH[1] + STATUS) == 0x200
    # dominant bits during integration restart the count
    await wr(dut, CH[0] + MODE, 1)
    assert await rd(dut, CH[0] + STATUS) == 0
    assert await rd(dut, CH[0] + RECOV) == 0
    _ac.start_soon(_audit_mon(dut, 0, 400))
    await wr(dut, CH[0] + MODE, 0)
    await bits_wait(5, bc)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await Timer(2 * bc * CLK_NS, "ns")
    dut.can_rx_i.value = 1
    tR = now()
    _ac.log.info("AUDIT tR=%d bc=%d" % (tR, bc))
    _ac.start_soon(_audit_mon(dut, 1, 20 * bc, "B"))
    await wait_until(tR + 9 * bc * CLK_NS)
    assert await rd(dut, CH[0] + STATUS) == 0x100
    await wait_until(tR + 13 * bc * CLK_NS)
    assert await rd(dut, CH[0] + STATUS) == 0x200
    assert await rd(dut, CH[0] + RECOV) == 0
    assert await rd(dut, CH[0] + ERRCNT) == 0
    assert await rd(dut, CH[0] + IRQST) == 0


# ---------------------------------------------------------------- loopback

async def lb_frame(dut, ch, f, bc, accept=True, poke=False):
    b = CH[ch]
    await load_tx(dut, ch, f)
    assert await rd(dut, b + TXID) == f[0] & 0x7FFFFFFF
    await wr(dut, b + CMD, 1)
    if poke:
        await wr(dut, b + TXID, ~f[0] & M32)
        await wr(dut, b + TXDLC, ~f[1] & 0xF)
        await wr(dut, b + TXD0, 0x0F1E2D3C)
        await wr(dut, b + TXD1, 0x4B5A6978)
        st = await rd(dut, b + STATUS)
        assert st in (0x40B, 0x50B), f"status during tx {st:#x}"
    v = await wait_irq(dut, ch, 0x2, 220 * bc, step=20)
    exp = 0x3 if accept else 0x2
    assert v == exp, f"IRQST {v:#x} != {exp:#x}"
    st = await rd(dut, b + STATUS)
    assert (st & 0x7) == 0
    assert (st >> 12) == (1 if accept else 0)
    assert await rd(dut, b + TXID) == f[0] & 0x7FFFFFFF
    assert await rd(dut, b + TXDLC) == f[1]
    assert await rd(dut, b + TXD0) == f[2] & M32
    assert await rd(dut, b + TXD1) == (f[2] >> 32) & M32
    if accept:
        await check_rx(dut, ch, f)
        await wr(dut, b + CMD, 4)
        assert (await rd(dut, b + STATUS)) >> 12 == 0
    await check_rx_empty(dut, ch)
    await wr(dut, b + IRQST, 0x3FF)
    assert await rd(dut, b + IRQST) == 0


async def rx_noise(dut, rnd):
    await FallingEdge(dut.PCLK)
    while True:
        dut.can_rx_i.value = rnd.getrandbits(1)
        await Timer(rnd.randint(1, 60) * CLK_NS, "ns")


@cocotb.test()
async def test_loopback_frames(dut):
    await init(dut)
    rnd = random.Random(77)
    mon0 = LowMon(dut.can0_tx_o)
    mon1 = LowMon(dut.can1_tx_o)
    btr, bc, sp = FAST_T
    b = CH[0]
    await wr(dut, b + BTR, btr)
    await wr(dut, b + AMASK, M32)
    await wr(dut, b + ERRCNT, 3 | (7 << 16))
    await wr(dut, b + MODE, 4)
    assert await rd(dut, b + MODE) == 4
    cocotb.start_soon(rx_noise(dut, random.Random(5)))
    await ClockCycles(dut.PCLK, 13 * bc)
    assert await rd(dut, b + STATUS) == 0x200
    frames = [
        (0, 0, 0),
        (0x7FF << 18, 8, (1 << 64) - 1),
        ((0x7FF << 18) | 0x3FFFF, 1, 0x55),
        ((1 << 29) | (0x123 << 18), 5, 0x1122334455667788),
        ((1 << 30) | 0x1FFFFFFF, 8, 0x0123456789ABCDEF),
        (1 << 30, 0, 0),
        ((1 << 30) | (1 << 29) | 0x0ABCDEF1, 15, 0xFFEEDDCCBBAA9988),
        (0x555 << 18, 12, 0x8877665544332211),
        ((1 << 30) | 0x15555555, 9, 0xF0E1D2C3B4A59687),
    ]
    for dlc in range(0, 9):
        frames.append((rnd.getrandbits(11) << 18, dlc, rnd.getrandbits(64)))
    for _ in range(8):
        frames.append((rnd.getrandbits(31), rnd.randrange(16), rnd.getrandbits(64)))
    await wr(dut, b + IRQEN, 0x2)
    tec = 3
    for i, f in enumerate(frames):
        if i == 0:
            assert int(dut.IRQ.value) == 0
            await load_tx(dut, 0, f)
            await wr(dut, b + CMD, 1)
            await wait_irq(dut, 0, 0x2, 220 * bc, step=20)
            assert int(dut.IRQ.value) == 1
            assert await rd(dut, IRQSUM) == 1
            assert await rd(dut, b + IRQST) == 0x3
            await wr(dut, b + IRQST, 0x2)
            assert int(dut.IRQ.value) == 0
            assert await rd(dut, b + IRQST) == 0x1
            await check_rx(dut, 0, f)
            await wr(dut, b + CMD, 4)
            await wr(dut, b + IRQST, 0x3FF)
            await wr(dut, b + IRQEN, 0)
        else:
            await lb_frame(dut, 0, f, bc, poke=(i % 3 == 1))
        tec = max(0, tec - 1)
        v = await rd(dut, b + ERRCNT)
        assert v == (tec | (7 << 16)), f"ERRCNT {v:#x} after frame {i}"
    await ClockCycles(dut.PCLK, 6 * bc)
    assert await rd(dut, b + STATUS) == 0x200
    # acceptance filter in loopback
    f = ((1 << 30) | 0x0A5A5A5A, 2, 0xBEEF)
    await wr(dut, b + ACODE, f[0])
    await wr(dut, b + AMASK, 0)
    await lb_frame(dut, 0, f, bc, accept=True)
    await lb_frame(dut, 0, (f[0] ^ 0x100, 2, 0xBEEF), bc, accept=False)
    await lb_frame(dut, 0, (f[0] ^ (1 << 29), 2, 0xBEEF), bc, accept=False)
    await wr(dut, b + AMASK, 0x100)
    await lb_frame(dut, 0, (f[0] ^ 0x100, 2, 0xBEEF), bc, accept=True)
    await wr(dut, b + AMASK, M32)
    # abort during a successful transmission: success wins
    f = (0x321 << 18, 8, 0xA1B2C3D4E5F60718)
    await load_tx(dut, 0, f)
    await wr(dut, b + CMD, 1)
    await bits_wait(10, bc)
    await wr(dut, b + CMD, 2)
    st = await rd(dut, b + STATUS)
    assert (st & 0xF) == 0xF and ((st >> 8) & 0xF) == 5, f"status {st:#x}"
    v = await wait_irq(dut, 0, 0x2, 220 * bc, step=20)
    assert v == 0x3
    assert ((await rd(dut, b + STATUS)) & 0x7) == 0
    await ClockCycles(dut.PCLK, 8 * bc)
    assert await rd(dut, b + IRQST) == 0x3
    assert await rd(dut, b + STATUS) == 0x1200
    await check_rx(dut, 0, f)
    assert await rd(dut, b + ERRCNT) == (7 << 16)
    assert await rd(dut, b + ECC) == 0
    assert await rd(dut, b + ALC) == 0
    assert mon0.cycles() == 0 and mon1.cycles() == 0
    assert int(dut.can0_tx_o.value) == 1
    assert await rd(dut, CH[1] + STATUS) == 0
    assert await rd(dut, CH[1] + IRQST) == 0


@cocotb.test()
async def test_loopback_both(dut):
    await init(dut)
    rnd = random.Random(99)
    mon0 = LowMon(dut.can0_tx_o)
    mon1 = LowMon(dut.can1_tx_o)
    await wr(dut, CH[0] + BTR, FAST_T[0])
    await wr(dut, CH[0] + AMASK, M32)
    await wr(dut, CH[1] + AMASK, M32)
    await wr(dut, CH[0] + MODE, 4)
    await wr(dut, CH[1] + MODE, 6)
    assert await rd(dut, CH[1] + MODE) == 6
    cocotb.start_soon(rx_noise(dut, random.Random(6)))
    await ClockCycles(dut.PCLK, 13 * 18)
    for _ in range(3):
        fs = [(rnd.getrandbits(31), rnd.randrange(9), rnd.getrandbits(64)) for _ in range(2)]
        await load_tx(dut, 0, fs[0])
        await load_tx(dut, 1, fs[1])
        await wr(dut, CH[1] + CMD, 1)
        await wr(dut, CH[0] + CMD, 1)
        assert ((await rd(dut, CH[1] + STATUS)) & 1) == 1
        v1 = await wait_irq(dut, 1, 0x2, 220 * 18, step=100)
        v0 = await wait_irq(dut, 0, 0x2, 220 * 18, step=100)
        assert v0 == 3 and v1 == 3
        for ch in (0, 1):
            assert ((await rd(dut, CH[ch] + STATUS)) >> 12) == 1
            await check_rx(dut, ch, fs[ch])
            await wr(dut, CH[ch] + CMD, 4)
            await wr(dut, CH[ch] + IRQST, 0x3FF)
            assert await rd(dut, CH[ch] + ERRCNT) == 0
    assert mon0.cycles() == 0 and mon1.cycles() == 0


# ---------------------------------------------------------------- solo transmitter waveform

async def solo_run(dut, ch, tm, frame, attempts):
    btr, bc, sp = tm
    b = CH[ch]
    tx = dut.can0_tx_o if ch == 0 else dut.can1_tx_o
    other = dut.can1_tx_o if ch == 0 else dut.can0_tx_o
    await wr(dut, b + BTR, btr)
    assert await rd(dut, b + BTR) == btr
    await load_tx(dut, ch, frame)
    tL = await wr(dut, b + MODE, 0)
    await wr(dut, b + CMD, 1)
    dut.PADDR.value = b + ERRCNT
    fb = frame_bits(frame[0], frame[1], frame[2])[:-8]
    seq = []
    ev = []
    S = 11 * bc
    for k in range(1, attempts + 1):
        seq += fb
        a = len(seq) - 1
        if k <= 16:
            ev.append(S + a * bc + sp)
            seq += [0] * 6 + [1] * 11
            if k == 16:
                seq += [1] * 8
        else:
            seq += [1] * 25
    seq += [0]
    total = S + len(seq) * bc
    tec = 0
    ei = 0
    while True:
        await FallingEdge(dut.PCLK)
        c = (now() - tL - 5) // CLK_NS
        if c >= total:
            break
        while ei < len(ev) and ev[ei] <= c:
            ei += 1
            tec += 8
        exp = 1 if c < S else seq[(c - S) // bc]
        got = int(tx.value)
        assert got == exp, f"tx pin {got} != {exp} at cycle {c} (bit {(c - S) // bc}, bc {bc})"
        assert int(other.value) == 1
        pv = int(dut.PRDATA.value)
        assert pv == tec, f"ERRCNT {pv:#x} != {tec:#x} at cycle {c}"
    return tec


async def solo_post(dut, ch, tec, irq):
    b = CH[ch]
    assert await rd(dut, b + ERRCNT) == tec
    assert await rd(dut, b + ECC) == 0xC
    assert await rd(dut, b + IRQST) == irq
    assert await rd(dut, b + ALC) == 0
    st = await rd(dut, b + STATUS)
    assert (st & 0xF) == 0xB, f"status {st:#x}"
    assert (st >> 12) == 0
    assert await rd(dut, CH[1 - ch] + STATUS) == 0
    assert await rd(dut, CH[1 - ch] + IRQST) == 0


@cocotb.test()
async def test_solo_tx_error_passive(dut):
    await init(dut)
    tec = await solo_run(dut, 0, FAST_T, (0x2A5 << 18, 1, 0x3C), 19)
    assert tec == 128
    await solo_post(dut, 0, 128, 0xE0)
    st = await rd(dut, CH[0] + STATUS)
    assert (st & 0x7F) == 0x3B, f"status {st:#x}"


@cocotb.test()
async def test_solo_tx_timing_a(dut):
    await init(dut)
    tec = await solo_run(dut, 1, timing(2, 1, 3, 0, 3), ((1 << 30) | 0x0C3A5F0F, 2, 0x81C3), 1)
    assert tec == 8
    await solo_post(dut, 1, 8, 0x20)


@cocotb.test()
async def test_solo_tx_timing_b(dut):
    await init(dut)
    tec = await solo_run(dut, 0, timing(0, 7, 7, 7, 1), ((1 << 30) | (1 << 29) | 0x1F00F0F0, 3, 0), 1)
    assert tec == 8
    await solo_post(dut, 0, 8, 0x20)


@cocotb.test()
async def test_solo_tx_timing_c(dut):
    await init(dut)
    tec = await solo_run(dut, 1, timing(9, 0, 0, 0, 0), (0x0F0 << 18, 2, 0xFF00), 1)
    assert tec == 8
    await solo_post(dut, 1, 8, 0x20)


@cocotb.test()
async def test_solo_tx_default(dut):
    await init(dut)
    tec = await solo_run(dut, 0, DEF_T, (0x7C1 << 18, 11, 0x00FF00FF12345678), 2)
    assert tec == 16
    await solo_post(dut, 0, 16, 0x20)


@cocotb.test()
async def test_solo_tx_timing_d(dut):
    await init(dut)
    tec = await solo_run(dut, 1, timing(4, 0, 0, 1, 2), ((1 << 29) | (0x400 << 18), 0, 0), 2)
    assert tec == 16
    await solo_post(dut, 1, 16, 0x20)


# ---------------------------------------------------------------- abort

@cocotb.test()
async def test_abort(dut):
    await init(dut)
    mon0 = LowMon(dut.can0_tx_o)
    btr, bc, sp = DEF_T
    b = CH[0]
    f = (0x4D2 << 18, 8, 0x1F2E3D4C5B6A7988)
    await load_tx(dut, 0, f)
    await wr(dut, b + CMD, 1)
    assert await rd(dut, b + STATUS) == 0
    await wr(dut, b + CMD, 2)
    assert await rd(dut, b + IRQST) == 0
    await wr(dut, b + MODE, 0)
    await wr(dut, b + CMD, 2)
    await wr(dut, b + CMD, 3)
    assert await rd(dut, b + STATUS) == 0x101
    await wr(dut, b + TXID, 0x7FFFFFFF)
    await wr(dut, b + TXDLC, 0x3)
    await wr(dut, b + TXD0, 0)
    await wr(dut, b + TXD1, 0)
    assert await rd(dut, b + TXID) == f[0]
    assert await rd(dut, b + TXDLC) == 8
    assert await rd(dut, b + TXD0) == f[2] & M32
    assert await rd(dut, b + TXD1) == f[2] >> 32
    await wr(dut, b + CMD, 1)
    assert await rd(dut, b + IRQST) == 0
    await wr(dut, b + CMD, 2)
    assert await rd(dut, b + STATUS) == 0x100
    assert await rd(dut, b + IRQST) == 0x4
    await wr(dut, b + TXDLC, 0x3)
    assert await rd(dut, b + TXDLC) == 3
    await wr(dut, b + TXDLC, 8)
    await wr(dut, b + IRQST, 0x4)
    await ClockCycles(dut.PCLK, 13 * bc)
    assert mon0.cycles() == 0
    assert await rd(dut, b + STATUS) == 0x200
    assert await rd(dut, b + IRQST) == 0
    # abort while transmitting (nobody acknowledges)
    await wr(dut, b + CMD, 1)
    await with_timeout(FallingEdge(dut.can0_tx_o), 60 * bc * CLK_NS, "ns")
    tS = now()
    await Timer(10 * bc * CLK_NS + 5, "ns")
    await wr(dut, b + CMD, 2)
    st = await rd(dut, b + STATUS)
    assert st == 0x50F, f"status {st:#x}"
    fb = frame_bits(f[0], f[1], f[2])
    a = len(fb) - 9
    await wait_until(tS + ((a + 10) * bc + 14) * CLK_NS + 5)
    st = await rd(dut, b + STATUS)
    assert st == 0x708, f"status in error delimiter {st:#x}"
    await wait_until(tS + ((a + 16) * bc + 14) * CLK_NS + 5)
    st = await rd(dut, b + STATUS)
    assert st == 0x608, f"status in intermission {st:#x}"
    await wait_until(tS + ((a + 22) * bc) * CLK_NS + 5)
    assert await rd(dut, b + STATUS) == 0x200
    assert await rd(dut, b + IRQST) == 0x24
    assert await rd(dut, b + ERRCNT) == 8
    assert await rd(dut, b + ECC) == 0xC
    lows = mon0.cycles()
    assert lows == (fb[:a + 1].count(0) + 6) * bc, f"low cycles {lows}"
    await bits_wait(60, bc)
    assert mon0.cycles() == lows
    assert await rd(dut, b + STATUS) == 0x200
    assert await rd(dut, b + TXID) == f[0]


# ---------------------------------------------------------------- two channels on the bus

@cocotb.test()
async def test_bus_ch_to_ch(dut):
    await init(dut)
    rnd = random.Random(4242)
    mons = [LowMon(dut.can0_tx_o), LowMon(dut.can1_tx_o)]
    btr, bc, sp = DEF_T
    for ch in (0, 1):
        await wr(dut, CH[ch] + AMASK, M32)
    await wr(dut, CH[0] + ERRCNT, 10)
    await wr(dut, CH[1] + ERRCNT, 5 << 16)
    await wr(dut, CH[0] + MODE, 0)
    await wr(dut, CH[1] + MODE, 0)
    await ClockCycles(dut.PCLK, 13 * bc)
    tec = [10, 0]
    rec = [0, 5]
    assert await rd(dut, CH[0] + STATUS) == 0x200
    assert await rd(dut, CH[1] + STATUS) == 0x200

    async def xfer(t, r, f, rx_irq=0x1):
        low = [mons[0].cycles(), mons[1].cycles()]
        await load_tx(dut, t, f)
        await wr(dut, CH[t] + CMD, 1)
        v = await wait_irq(dut, t, 0x2, 260 * bc, step=100)
        assert v == 0x2, f"tx IRQST {v:#x}"
        v = await rd(dut, CH[r] + IRQST)
        assert v == rx_irq, f"rx IRQST {v:#x}"
        assert ((await rd(dut, CH[r] + STATUS)) >> 12) == 1
        assert ((await rd(dut, CH[t] + STATUS)) >> 12) == 0
        assert ((await rd(dut, CH[t] + STATUS)) & 0x7) == 0
        await check_rx(dut, r, f)
        await wr(dut, CH[r] + CMD, 4)
        await check_rx_empty(dut, r)
        await wr(dut, CH[t] + IRQST, 0x3FF)
        await wr(dut, CH[r] + IRQST, 0x3FF)
        tec[t] = max(0, tec[t] - 1)
        if 1 <= rec[r] <= 127:
            rec[r] -= 1
        elif rec[r] >= 128:
            rec[r] = 120
        for ch in (0, 1):
            v = await rd(dut, CH[ch] + ERRCNT)
            assert v == (tec[ch] | (rec[ch] << 16)), f"ch{ch} ERRCNT {v:#x}"
            assert await rd(dut, CH[ch] + ECC) == 0
        zeros = frame_bits(f[0], f[1], f[2]).count(0)
        assert mons[t].cycles() - low[t] == zeros * bc, "transmitter dominant time"
        assert mons[r].cycles() - low[r] == bc, "ACK length"

    await xfer(0, 1, (0x123 << 18, 3, 0xC0FFEE))
    await xfer(0, 1, ((1 << 30) | 0x1234ABCD, 8, 0x0102030405060708))
    await xfer(0, 1, ((1 << 29) | (0x7F0 << 18), 6, 0xFFFF))
    await xfer(0, 1, (rnd.getrandbits(31), rnd.randrange(16), rnd.getrandbits(64)))
    await xfer(1, 0, (0, 0, 0))
    await xfer(1, 0, (rnd.getrandbits(31), rnd.randrange(9), rnd.getrandbits(64)))
    await ClockCycles(dut.PCLK, 6 * bc)
    assert await rd(dut, CH[0] + STATUS) == 0x200
    assert await rd(dut, CH[1] + STATUS) == 0x200
    # error-passive receiver still acknowledges; REC >= 128 becomes 120
    await wr(dut, CH[1] + MODE, 1)
    await wr(dut, CH[1] + ERRCNT, 200 << 16)
    assert await rd(dut, CH[1] + STATUS) == 0x30
    await wr(dut, CH[1] + IRQST, 0x3FF)
    await wr(dut, CH[1] + MODE, 0)
    await ClockCycles(dut.PCLK, 13 * bc)
    rec[1] = 200
    await xfer(0, 1, (0x2F1 << 18, 2, 0x1234), rx_irq=0x81)
    st = await rd(dut, CH[1] + STATUS)
    assert (st & 0x70) == 0x10


@cocotb.test()
async def test_arbitration(dut):
    await init(dut)
    btr, bc, sp = DEF_T
    for ch in (0, 1):
        await wr(dut, CH[ch] + AMASK, M32)
    E = 1 << 30
    R = 1 << 29
    pairs = [
        ((0x123 << 18, 1, 0x11), (0x122 << 18, 2, 0x2233), 0, 10),
        ((0x355 << 18, 0, 0), (0x755 << 18, 1, 0x44), 1, 0),
        ((R | (0x2AA << 18), 2, 0), (0x2AA << 18, 2, 0x5566), 0, 11),
        ((E | (0x155 << 18) | 0x00F0F, 1, 0x77), (0x155 << 18, 1, 0x88), 0, 11),
        ((R | (0x155 << 18), 0, 0), (E | (0x155 << 18) | 0x12345, 0, 0), 1, 12),
        ((E | (0x0F0 << 18) | 0x15555, 1, 0x99), (E | (0x0F0 << 18) | 0x15554, 1, 0xAA), 0, 30),
        ((E | (0x333 << 18), 0, 0), (E | (0x333 << 18) | 0x20000, 0, 0), 1, 13),
        ((E | 0x01ABCDEF, 1, 0x5A), (E | R | 0x01ABCDEF, 1, 0), 1, 31),
        ((0x585 << 18, 1, 0xBB), (0x5A5 << 18, 1, 0xCC), 1, 5),
        ((E | (0x2C3 << 18) | 0x0A1B2, 2, 0x1), (E | (0x2C3 << 18) | 0x0A0B2, 2, 0x2), 0, 22),
    ]
    alc = [0, 0]
    for f0, f1, loser, pos in pairs:
        fs = (f0, f1)
        await load_tx(dut, 0, f0)
        await load_tx(dut, 1, f1)
        await wr(dut, CH[0] + MODE, 0)
        await wr(dut, CH[1] + MODE, 0)
        await wr(dut, CH[0] + CMD, 1)
        await wr(dut, CH[1] + CMD, 1)
        n = 0
        while True:
            v0 = await rd(dut, CH[0] + IRQST)
            v1 = await rd(dut, CH[1] + IRQST)
            if (v0 & 2) and (v1 & 2):
                break
            n += 1
            assert n < 80, f"arbitration timeout {v0:#x} {v1:#x}"
            await ClockCycles(dut.PCLK, 100)
        v = [v0, v1]
        assert v[loser] == 0x13, f"loser IRQST {v[loser]:#x}"
        assert v[1 - loser] == 0x03, f"winner IRQST {v[1 - loser]:#x}"
        alc[loser] = pos
        for ch in (0, 1):
            assert await rd(dut, CH[ch] + ALC) == alc[ch], f"ALC ch{ch}"
            st = await rd(dut, CH[ch] + STATUS)
            assert (st >> 12) == 1 and (st & 0x7) == 0
            await check_rx(dut, ch, fs[1 - ch])
            assert await rd(dut, CH[ch] + ERRCNT) == 0
            assert await rd(dut, CH[ch] + ECC) == 0
            await wr(dut, CH[ch] + CMD, 4)
            await wr(dut, CH[ch] + IRQST, 0x3FF)
            await wr(dut, CH[ch] + MODE, 1)
            assert await rd(dut, CH[ch] + STATUS) == 0
            assert await rd(dut, CH[ch] + ALC) == alc[ch]


# ---------------------------------------------------------------- external node tests

@cocotb.test()
async def test_ext_filter_fifo(dut):
    await init(dut)
    rnd = random.Random(31337)
    mons = [LowMon(dut.can0_tx_o), LowMon(dut.can1_tx_o)]
    btr, bc, sp = EXT_T
    for ch in (0, 1):
        await wr(dut, CH[ch] + BTR, btr)
        await wr(dut, CH[ch] + MODE, 0)
    await ClockCycles(dut.PCLK, 13 * bc)
    E = 1 << 30
    cfgs = [
        (0, M32, 0, 0),
        (0x123 << 18, 0, 0x123 << 18, 1 << 29),
        (E | 0x1ABCDE55, 0, E, 0x3FFFFFFF),
        (0x80000000, 0x7FFFFFFF, 0x80000000, M32),
    ]
    for _ in range(3):
        c = []
        for _ in range(2):
            ac = rnd.getrandbits(31)
            if not (ac >> 30) & 1:
                ac &= 0x7FFC0000
            c += [ac, rnd.getrandbits(32) | rnd.getrandbits(32)]
        cfgs.append((c[0], c[1] & 0x7FFFFFFF, c[2], c[3]))
    fifo = [[], []]
    nframes = 0
    for cfg in cfgs:
        acode = (cfg[0], cfg[2])
        amask = (cfg[1], cfg[3])
        for ch in (0, 1):
            await wr(dut, CH[ch] + ACODE, acode[ch])
            await wr(dut, CH[ch] + AMASK, amask[ch])
        frames = []
        for _ in range(5):
            if rnd.random() < 0.75:
                idw = rnd.choice(acode) & 0x7FFFFFFF
                for _ in range(rnd.choice([0, 0, 0, 1, 1, 2])):
                    idw ^= 1 << rnd.randrange(31)
            else:
                idw = rnd.getrandbits(31)
            frames.append((idw, rnd.choice([0, 0, 1, 2, 4, 8, 12]), rnd.getrandbits(64)))
        bits = []
        for f in frames:
            bits += frame_bits(f[0], f[1], f[2]) + [1] * rnd.choice([2, 2, 3, 4])
        nframes += len(frames)
        await drive(dut, bits, bc)
        await bits_wait(6, bc)
        for ch in (0, 1):
            b = CH[ch]
            irq = 0
            for f in frames:
                rid = rx_expect(f[0], f[1], f[2])[0]
                if ((rid ^ acode[ch]) & ~amask[ch] & M32) == 0:
                    if len(fifo[ch]) < 4:
                        fifo[ch].append(f)
                        irq |= 1
                    else:
                        irq |= 8
            v = await rd(dut, b + IRQST)
            assert v == irq, f"ch{ch} IRQST {v:#x} != {irq:#x} cfg {[hex(x) for x in cfg]}"
            st = await rd(dut, b + STATUS)
            assert st == (0x200 | (len(fifo[ch]) << 12)), f"ch{ch} status {st:#x}"
            for _ in range(rnd.randint(0, len(fifo[ch]))):
                await check_rx(dut, ch, fifo[ch][0])
                await wr(dut, b + CMD, 4)
                fifo[ch].pop(0)
            st = await rd(dut, b + STATUS)
            assert st == (0x200 | (len(fifo[ch]) << 12))
            if fifo[ch]:
                await check_rx(dut, ch, fifo[ch][0])
            else:
                await check_rx_empty(dut, ch)
            await wr(dut, b + IRQST, 0x3FF)
            assert await rd(dut, b + ERRCNT) == 0
            assert await rd(dut, b + ECC) == 0
    for ch in (0, 1):
        assert mons[ch].cycles() == nframes * bc, f"ch{ch} ACK low cycles {mons[ch].cycles()}"


@cocotb.test()
async def test_ext_fifo_overrun(dut):
    await init(dut)
    btr, bc, sp = EXT_T
    b = CH[0]
    await wr(dut, b + BTR, btr)
    await wr(dut, b + AMASK, M32)
    await wr(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 13 * bc)
    fr = [((0x100 + i) << 18, i % 5, 0x1111111111111111 * (i + 1)) for i in range(9)]
    fr[2] = ((1 << 30) | 0x1555AAAA, 8, 0xDEADBEEFCAFEF00D)

    async def send(fl):
        bits = []
        for f in fl:
            bits += frame_bits(f[0], f[1], f[2]) + [1, 1]
        await drive(dut, bits, bc)
        await bits_wait(5, bc)

    await send(fr[0:3])
    assert await rd(dut, b + STATUS) == 0x3200
    assert await rd(dut, b + IRQST) == 0x1
    await send(fr[3:4])
    assert await rd(dut, b + STATUS) == 0x4200
    assert await rd(dut, b + IRQST) == 0x1
    await wr(dut, b + IRQST, 0x1)
    await send(fr[4:6])
    assert await rd(dut, b + STATUS) == 0x4200
    assert await rd(dut, b + IRQST) == 0x8
    await wr(dut, b + IRQST, 0x8)
    await check_rx(dut, 0, fr[0])
    await wr(dut, b + CMD, 4)
    assert await rd(dut, b + STATUS) == 0x3200
    await check_rx(dut, 0, fr[1])
    await send(fr[6:7])
    assert await rd(dut, b + STATUS) == 0x4200
    assert await rd(dut, b + IRQST) == 0x1
    # reset mode keeps the FIFO; pop works in reset mode
    await wr(dut, b + MODE, 1)
    assert await rd(dut, b + STATUS) == 0x4000
    await check_rx(dut, 0, fr[1])
    await wr(dut, b + CMD, 4)
    assert await rd(dut, b + STATUS) == 0x3000
    await check_rx(dut, 0, fr[2])
    await wr(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 13 * bc)
    for f in (fr[2], fr[3], fr[6]):
        await check_rx(dut, 0, f)
        await wr(dut, b + CMD, 4)
    assert await rd(dut, b + STATUS) == 0x200
    await check_rx_empty(dut, 0)
    await wr(dut, b + CMD, 4)
    assert await rd(dut, b + STATUS) == 0x200
    await wr(dut, b + IRQST, 0x3FF)
    await send(fr[7:9])
    assert await rd(dut, b + STATUS) == 0x2200
    assert await rd(dut, b + IRQST) == 0x1
    await check_rx(dut, 0, fr[7])
    await wr(dut, b + CMD, 4)
    await check_rx(dut, 0, fr[8])
    await wr(dut, b + CMD, 4)
    await check_rx_empty(dut, 0)
    assert await rd(dut, b + ERRCNT) == 0
    assert await rd(dut, CH[1] + STATUS) == 0


@cocotb.test()
async def test_ext_errors_and_overload(dut):
    await init(dut)
    mons = [LowMon(dut.can0_tx_o), LowMon(dut.can1_tx_o)]
    btr, bc, sp = EXT_T
    for ch in (0, 1):
        await wr(dut, CH[ch] + BTR, btr)
        await wr(dut, CH[ch] + AMASK, M32)
        await wr(dut, CH[ch] + MODE, 0)
    await ClockCycles(dut.PCLK, 13 * bc)
    F = (0x2B4 << 18, 2, 0xBEEF)
    G = ((1 << 30) | 0x0F00AA55, 3, 0x112233)
    fb = frame_bits(F[0], F[1], F[2])
    sl = len(fb) - 10
    prev = [0, 0]
    state = {"rec": 0, "ecc": 0}

    def dec(r):
        return r - 1 if 1 <= r <= 127 else r

    async def scen(name, bits, rec, ecc, irq, lows, rx=()):
        await drive(dut, bits, bc)
        await bits_wait(24, bc)
        state["rec"] = rec
        if ecc is not None:
            state["ecc"] = ecc
        for ch in (0, 1):
            b = CH[ch]
            v = await rd(dut, b + ERRCNT)
            assert v == (rec << 16), f"{name}: ch{ch} ERRCNT {v:#x}, expected REC {rec}"
            v = await rd(dut, b + ECC)
            assert v == state["ecc"], f"{name}: ch{ch} ECC {v:#x}"
            v = await rd(dut, b + IRQST)
            assert v == irq, f"{name}: ch{ch} IRQST {v:#x} != {irq:#x}"
            v = await rd(dut, b + STATUS)
            assert v == (0x200 | (len(rx) << 12)), f"{name}: ch{ch} STATUS {v:#x}"
            d = mons[ch].cycles() - prev[ch]
            prev[ch] = mons[ch].cycles()
            assert d == lows * bc, f"{name}: ch{ch} dominant cycles {d} != {lows * bc}"
            for f in rx:
                await check_rx(dut, ch, f)
                await wr(dut, b + CMD, 4)
            await check_rx_empty(dut, ch)
            await wr(dut, b + IRQST, 0x3FF)

    r = 0
    r += 1
    await scen("stuff6", [0] * 6, r, 2, 0x20, 6)
    r += 9
    await scen("stuff13", [0] * 13, r, 2, 0x20, 6)
    r += 9
    await scen("stuff19", [0] * 19, r, 2, 0x20, 6)
    r += 17
    await scen("stuff20", [0] * 20, r, 2, 0x20, 6)
    r += 2
    await scen("form_in_errdelim", [0] * 6 + [1] * 9 + [0], r, 3, 0x20, 12)
    r += 1
    await scen("ovl_errdelim8", [0] * 6 + [1] * 13 + [0], r, 2, 0x220, 12)
    r = dec(r)
    await scen("valid", fb, r, None, 0x1, 1, rx=(F,))
    r = dec(r)
    await scen("eof7_dom", fb[:-1] + [0], r, None, 0x201, 7, rx=(F,))
    r = dec(r)
    await scen("interm1_dom", fb + [0], r, None, 0x201, 7, rx=(F,))
    r = dec(r)
    await scen("interm2_dom", fb + [1, 0], r, None, 0x201, 7, rx=(F,))
    r = dec(dec(r))
    gb = frame_bits(G[0], G[1], G[2])
    await scen("sof_at_interm3", fb + [1, 1] + gb, r, None, 0x1, 2, rx=(F, G))
    r += 1
    await scen("crc_bad", frame_bits(F[0], F[1], F[2], crc_xor=0x0040), r, 5, 0x20, 6)
    r += 1
    await scen("crc_bad_acked", frame_bits(G[0], G[1], G[2], crc_xor=0x4001, ack=0), r, 5, 0x20, 6)
    r += 1
    await scen("crc_delim_dom", fb[:sl] + [0], r, 3, 0x20, 6)
    r = dec(r) + 1
    await scen("ack_delim_dom", fb[:sl + 2] + [0], r, 3, 0x20, 7)
    r += 1
    await scen("stuff_recessive", [0], r, 2, 0x20, 6)
    r = dec(r) + 1
    await scen("eof3_dom", fb[:sl + 5] + [0], r, 3, 0x20, 7)
    r = dec(r) + 1
    await scen("eof6_dom", fb[:sl + 8] + [0], r, 3, 0x20, 7)
    r = dec(r)
    await scen("double_overload", fb + [0] + [1] * 13 + [0], r, None, 0x201, 13, rx=(F,))
    r = dec(r) + 1
    await scen("form_in_ovldelim", fb + [0] + [1] * 9 + [0], r, 3, 0x221, 13, rx=(F,))
    r = dec(r)
    await scen("valid2", gb, r, None, 0x1, 1, rx=(G,))
    for ch in (0, 1):
        assert await rd(dut, CH[ch] + ALC) == 0
        assert await rd(dut, CH[ch] + RECOV) == 0


@cocotb.test()
async def test_ext_passive_receiver(dut):
    await init(dut)
    mon = LowMon(dut.can0_tx_o)
    btr, bc, sp = EXT_T
    b = CH[0]
    F = (0x3C5 << 18, 1, 0x7E)
    fb = frame_bits(F[0], F[1], F[2])
    await wr(dut, b + BTR, btr)
    await wr(dut, b + AMASK, M32)

    async def restart(rec):
        await wr(dut, b + MODE, 1)
        await wr(dut, b + ERRCNT, rec << 16)
        await ClockCycles(dut.PCLK, 2)
        await wr(dut, b + IRQST, 0x3FF)
        await wr(dut, b + MODE, 0)
        await ClockCycles(dut.PCLK, 13 * bc)

    async def chk(name, bits, rec, irq, lows, st, rx=False):
        before = mon.cycles()
        await drive(dut, bits, bc)
        await bits_wait(26, bc)
        v = await rd(dut, b + ERRCNT)
        assert v == rec << 16, f"{name}: ERRCNT {v:#x}, expected REC {rec}"
        v = await rd(dut, b + IRQST)
        assert v == irq, f"{name}: IRQST {v:#x}"
        v = await rd(dut, b + STATUS)
        assert v == st, f"{name}: STATUS {v:#x}"
        assert mon.cycles() - before == lows * bc, f"{name}: dominant cycles"
        if rx:
            await check_rx(dut, 0, F)
            await wr(dut, b + CMD, 4)
        await wr(dut, b + IRQST, 0x3FF)

    await restart(130)
    assert await rd(dut, b + STATUS) == 0x230
    await chk("passive stuff", [0] * 6, 131, 0x20, 0, 0x230)
    assert await rd(dut, b + ECC) == 2
    await chk("passive stuff13", [0] * 13, 140, 0x20, 0, 0x230)
    await chk("passive valid", fb, 120, 0x81, 1, 0x1210, rx=True)
    await restart(250)
    await chk("sat 13", [0] * 13, 255, 0x20, 0, 0x230)
    await chk("sat 6", [0] * 6, 255, 0x20, 0, 0x230)
    await chk("sat 20", [0] * 20, 255, 0x20, 0, 0x230)
    await chk("sat valid", fb, 120, 0x81, 1, 0x1210, rx=True)
    await restart(127)
    await chk("127 valid", fb, 126, 0x01, 1, 0x1210, rx=True)
    await restart(128)
    await chk("128 valid", fb, 120, 0x81, 1, 0x1210, rx=True)
    await restart(95)
    await chk("95 err", [0] * 6, 96, 0x60, 6, 0x210)
    await restart(120)
    await chk("120 err13", [0] * 13, 129, 0xA0, 6, 0x230)
    await restart(1)
    await chk("1 valid", fb, 0, 0x01, 1, 0x1200, rx=True)
    await chk("0 valid", fb, 0, 0x01, 1, 0x1200, rx=True)


@cocotb.test()
async def test_ext_listen_only(dut):
    await init(dut)
    mon = LowMon(dut.can1_tx_o)
    mon0 = LowMon(dut.can0_tx_o)
    btr, bc, sp = EXT_T
    b = CH[1]
    F = ((1 << 30) | 0x1C0FFEE0, 4, 0xA5A5F00F)
    fb = frame_bits(F[0], F[1], F[2])
    await wr(dut, b + BTR, btr)
    await wr(dut, b + AMASK, M32)
    await wr(dut, b + ERRCNT, 5 << 16)
    await wr(dut, b + MODE, 2)
    assert await rd(dut, b + MODE) == 2
    await ClockCycles(dut.PCLK, 13 * bc)
    await wr(dut, b + CMD, 1)
    assert await rd(dut, b + STATUS) == 0x200
    ecc = [0]

    async def chk(name, bits, irq, rx=False, e=None):
        await drive(dut, bits, bc)
        await bits_wait(26, bc)
        if e is not None:
            ecc[0] = e
        v = await rd(dut, b + IRQST)
        assert v == irq, f"{name}: IRQST {v:#x}"
        assert await rd(dut, b + ERRCNT) == 5 << 16, f"{name}: counters changed"
        assert await rd(dut, b + ECC) == ecc[0], f"{name}: ECC"
        v = await rd(dut, b + STATUS)
        assert v == (0x200 | (0x1000 if rx else 0)), f"{name}: STATUS {v:#x}"
        if rx:
            await check_rx(dut, 1, F)
            await wr(dut, b + CMD, 4)
        await wr(dut, b + IRQST, 0x3FF)
        assert mon.cycles() == 0, f"{name}: listen-only channel drove dominant"

    await chk("acked frame", frame_bits(F[0], F[1], F[2], ack=0), 0x1, rx=True)
    await chk("unacked frame", fb, 0x1, rx=True)
    await chk("stuff", [0] * 6, 0x20, e=2)
    await chk("stuff20", [0] * 20, 0x20, e=2)
    await chk("eof7", fb[:-1] + [0], 0x201, rx=True)
    await chk("crc", frame_bits(F[0], F[1], F[2], crc_xor=0x2000), 0x20, e=5)
    await chk("crc delim", fb[:len(fb) - 10] + [0], 0x20, e=3)
    await chk("acked frame 2", frame_bits(F[0], F[1], F[2], ack=0), 0x1, rx=True)
    assert mon0.cycles() == 0
    assert await rd(dut, CH[0] + STATUS) == 0


@cocotb.test()
async def test_sample_point_pulse(dut):
    await init(dut)
    mon = LowMon(dut.can0_tx_o)
    b = CH[0]
    for cfg in ((0, 2, 1, 2), (0, 7, 7, 7), (0, 3, 4, 1)):
        btr, bc, sp = timing(cfg[0], cfg[1], cfg[2], cfg[3])
        tseg1 = sp - 1
        await wr(dut, b + MODE, 1)
        await wr(dut, b + BTR, btr)
        await wr(dut, b + ERRCNT, 0)
        await wr(dut, b + IRQST, 0x3FF)
        await wr(dut, b + MODE, 0)
        await ClockCycles(dut.PCLK, 13 * bc)
        assert await rd(dut, b + STATUS) == 0x200
        before = mon.cycles()
        await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = 0
        await Timer(tseg1 * CLK_NS, "ns")
        dut.can_rx_i.value = 1
        await bits_wait(32, bc)
        assert await rd(dut, b + ERRCNT) == 0, f"short pulse sampled as SOF (tseg1 {tseg1})"
        assert await rd(dut, b + IRQST) == 0
        assert await rd(dut, b + STATUS) == 0x200
        assert mon.cycles() == before
        await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = 0
        await Timer((tseg1 + 1) * CLK_NS, "ns")
        dut.can_rx_i.value = 1
        await bits_wait(32, bc)
        v = await rd(dut, b + ERRCNT)
        assert v == 1 << 16, f"pulse of tseg1+1 not seen as SOF (tseg1 {tseg1}): {v:#x}"
        assert await rd(dut, b + IRQST) == 0x20
        assert await rd(dut, b + ECC) == 2
        assert await rd(dut, b + STATUS) == 0x200
        assert mon.cycles() - before == 6 * bc


# ---------------------------------------------------------------- bus off

@cocotb.test()
async def test_bus_off_and_recovery(dut):
    await init(dut)
    mon = LowMon(dut.can0_tx_o)
    btr, bc, sp = FAST_T
    b = CH[0]
    await wr(dut, b + BTR, btr)
    await wr(dut, b + ERRCNT, 248 | (3 << 16))
    assert await rd(dut, b + STATUS) == 0x30
    assert await rd(dut, b + IRQST) == 0xC0
    await wr(dut, b + IRQST, 0x3FF)
    await load_tx(dut, 0, (0x555 << 18, 8, (1 << 64) - 1))
    await wr(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 13 * bc)
    assert await rd(dut, b + STATUS) == 0x230
    await wr(dut, b + CMD, 1)
    await with_timeout(FallingEdge(dut.can0_tx_o), 60 * bc * CLK_NS, "ns")
    await Timer((30 * bc + 3) * CLK_NS + 5, "ns")
    dut.can_rx_i.value = 0
    await Timer(3 * bc * CLK_NS, "ns")
    dut.can_rx_i.value = 1
    tR = now()
    await bits_wait(3, bc)
    st = await rd(dut, b + STATUS)
    assert st == 0x951, f"status after bus off {st:#x}"
    assert await rd(dut, b + ERRCNT) == 256 | (3 << 16)
    assert await rd(dut, b + ECC) == 0x9
    assert await rd(dut, b + IRQST) == 0x1A0
    assert int(dut.can0_tx_o.value) == 1
    lows = mon.cycles()
    await wr(dut, b + IRQST, 0x3FF)
    await wr(dut, b + CMD, 2)
    assert await rd(dut, b + STATUS) == 0x950
    assert await rd(dut, b + IRQST) == 0x4
    await wait_until(tR + 300 * bc * CLK_NS)
    v = await rd(dut, b + RECOV)
    assert 24 <= (v >> 8) <= 28, f"RECOV {v:#x}"
    await wait_until(tR + 500 * bc * CLK_NS)
    dut.can_rx_i.value = 0
    await Timer(bc * CLK_NS, "ns")
    dut.can_rx_i.value = 1
    await wait_until(tR + 1395 * bc * CLK_NS)
    assert await rd(dut, b + STATUS) == 0x950
    v = await rd(dut, b + RECOV)
    assert (v >> 8) >= 120, f"RECOV {v:#x}"
    assert await rd(dut, b + ERRCNT) == 256 | (3 << 16)
    await wait_until(tR + 1430 * bc * CLK_NS)
    st = await rd(dut, b + STATUS)
    assert st == 0x200, f"status after recovery {st:#x}"
    assert await rd(dut, b + ERRCNT) == 0
    assert await rd(dut, b + RECOV) == 0
    assert await rd(dut, b + IRQST) == 0x144
    assert mon.cycles() == lows
    assert await rd(dut, CH[1] + STATUS) == 0


@cocotb.test()
async def test_bus_off_exit_exact(dut):
    await init(dut)
    mon = LowMon(dut.can1_tx_o)
    btr, bc, sp = FAST_T
    b = CH[1]
    await wr(dut, b + BTR, btr)
    await wr(dut, b + ERRCNT, 256 | (9 << 16))
    await load_tx(dut, 1, (0x1A3 << 18, 2, 0x4321))
    tL = await wr(dut, b + MODE, 0)
    await wr(dut, b + CMD, 1)
    st = await rd(dut, b + STATUS)
    assert st == 0x951, f"status {st:#x}"
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = b + RECOV
    for c in (2997, 6003):
        await wait_until(tL + c * CLK_NS + 5)
        s = (c - sp) // bc + 1
        exp = (s % 11) | ((s // 11) << 8)
        got = int(dut.PRDATA.value)
        assert got == exp, f"RECOV {got:#x} != {exp:#x} at cycle {c}"
    target = 1408 * bc
    await wait_until(tL + (target - 12) * CLK_NS + 5)
    assert mon.cycles() == 0
    while True:
        await FallingEdge(dut.PCLK)
        c = (now() - tL - 5) // CLK_NS
        if c >= target + bc:
            break
        exp = 1 if c < target else 0
        assert int(dut.can1_tx_o.value) == exp, f"tx {int(dut.can1_tx_o.value)} at cycle {c}, SOF expected at {target}"
    assert await rd(dut, b + ERRCNT) == 0
    st = await rd(dut, b + STATUS)
    assert (st & 0x7F) == 0x0B, f"status {st:#x}"
    assert await rd(dut, b + IRQST) == 0x140
    assert await rd(dut, b + RECOV) == 0

# ---- AUDIT monitor (not part of the suite) ----
import cocotb as _ac
from cocotb.triggers import RisingEdge as _RE, ReadOnly as _RO
async def _audit_mon(dut, ch, ncycles, tag=""):
    u = dut.u_ch0 if ch == 0 else dut.u_ch1
    from cocotb.utils import get_sim_time as _gst
    line = []
    for _ in range(ncycles):
        await _RE(dut.PCLK)
        if int(u.sp.value):
            s = "%d:%d%s%s" % (int(u.state.value), int(u.b.value), "T" if int(u.role_tx.value) else "", ("E%d" % int(u.etype.value)) if int(u.ev_err.value) else "")
            line.append(s)
            if len(line) >= 1:
                _ac.log.info("MON%s ch%d t=%d %s" % (tag, ch, _gst("ns"), " ".join(line))); line = []
    _ac.log.info("MON%s ch%d end %s" % (tag, ch, " ".join(line)))
