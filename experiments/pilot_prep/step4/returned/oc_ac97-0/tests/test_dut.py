import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Event, FallingEdge, RisingEdge, Timer

CLK_NS = 10
# Bit clock half period: two clk_i periods. The bit clock driver is started on a
# clk_i falling edge, so every bit clock edge falls on a clk_i falling edge.
HALF_NS = 20

A_CSR = 0x00
A_OCC0 = 0x04
A_OCC1 = 0x08
A_ICC = 0x0C
A_CRAC = 0x10
A_INTM = 0x14
A_INTS = 0x18
A_I3 = 0x38
A_I4 = 0x3C
A_I6 = 0x40

# frame bit j -> (slot, bit)
POS = []
for j in range(256):
    if j < 16:
        POS.append((0, 15 - j))
    else:
        POS.append(((j - 16) // 20 + 1, 19 - (j - 16) % 20))


def sval(sig):
    """Integer value of a signal, or None if any bit is not 0/1."""
    s = str(sig.value)
    for ch in s:
        if ch not in "01":
            return None
    return int(s, 2)


def hx(v):
    return "X" if v is None else hex(v)


def bits(*ns):
    return sum(1 << n for n in ns)


def encode(slots):
    return [(slots.get(s, 0) >> b) & 1 for (s, b) in POS]


def decode(bl):
    vals = [0] * 13
    ok = [True] * 13
    for j in range(256):
        s, b = POS[j]
        if bl[j] is None:
            ok[s] = False
        else:
            vals[s] |= bl[j] << b
    return [vals[s] if ok[s] else None for s in range(13)]


class TB:
    async def edge_counter(self):
        while True:
            await RisingEdge(self.dut.clk_i)
            self.edges += 1

    def k(self):
        """Number of clk_i rising edges since the last reset release."""
        return self.edges - self.rel


class BitClk:
    async def run(self):
        dut = self.dut
        while True:
            await Timer(HALF_NS, "ns")
            # rising edge
            if sval(dut.suspended_o) == 1:
                self.cnt = 255
            else:
                self.cnt = (self.cnt + 1) % 256
            dut.bit_clk_pad_i.value = 1
            j = (self.cnt - 2) % 256
            if j == 0:
                self.fidx += 1
                self.rx = encode(self.provider(self.fidx))
                self.cur = [None] * 256
                self.started = True
            dut.sdata_pad_i.value = self.rx[j]
            await Timer(HALF_NS, "ns")
            # falling edge: sample outputs
            if self.started:
                self.cur[j] = sval(dut.sdata_pad_o)
                if j == 255:
                    self.frames[self.fidx] = decode(self.cur)
            if self.check_sync:
                exp = 1 if 1 <= self.cnt <= 16 else 0
                got = sval(dut.sync_pad_o)
                if got != exp:
                    self.sync_err.append((self.fidx, self.cnt, got))
            dut.bit_clk_pad_i.value = 0
            if self.stop_req:
                self.stop_k = self.tb.k()
                self.done.set()
                return


def start_bitclk(tb, provider=None, cnt=255):
    """Must be called at a clk_i falling edge."""
    bc = BitClk()
    bc.tb = tb
    bc.dut = tb.dut
    bc.cnt = cnt
    bc.fidx = -1
    bc.provider = provider if provider is not None else (lambda f: {})
    bc.rx = encode({})
    bc.cur = [None] * 256
    bc.started = False
    bc.frames = {}
    bc.check_sync = True
    bc.sync_err = []
    bc.stop_req = False
    bc.stop_k = None
    bc.done = Event()
    cocotb.start_soon(bc.run())
    tb.bc = bc
    return bc


async def stop_bitclk(tb):
    bc = tb.bc
    bc.stop_req = True
    await bc.done.wait()
    await FallingEdge(tb.dut.clk_i)


async def start(dut):
    tb = TB()
    tb.dut = dut
    tb.edges = 0
    tb.rel = 0
    tb.w = 0
    tb.bc = None
    cocotb.start_soon(Clock(dut.clk_i, CLK_NS, "ns").start())
    dut.wb_data_i.value = 0
    dut.wb_addr_i.value = 0
    dut.wb_sel_i.value = 0
    dut.wb_we_i.value = 0
    dut.wb_cyc_i.value = 0
    dut.wb_stb_i.value = 0
    dut.dma_ack_i.value = 0
    dut.bit_clk_pad_i.value = 0
    dut.sdata_pad_i.value = 0
    dut.rst_i.value = 0
    await ClockCycles(dut.clk_i, 10)
    await FallingEdge(dut.clk_i)
    assert sval(dut.ac97_reset_pad_o_) == 0
    assert sval(dut.dma_req_o) == 0
    dut.rst_i.value = 1
    cocotb.start_soon(tb.edge_counter())
    return tb


async def cycles(tb, n):
    for i in range(n):
        await FallingEdge(tb.dut.clk_i)


async def wait_until(tb, pred, limit=40000):
    for i in range(limit):
        await FallingEdge(tb.dut.clk_i)
        if pred():
            return
    assert False, "wait_until timed out"


async def wb_cycle(tb, adr, we, dat=0):
    """Start a transfer at a falling edge; return (data, cycles to ACK) at the
    falling edge of the cycle after ACK, with the bus still driven."""
    dut = tb.dut
    dut.wb_addr_i.value = adr
    dut.wb_we_i.value = 1 if we else 0
    dut.wb_data_i.value = dat
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    n = 1
    while True:
        await FallingEdge(dut.clk_i)
        n += 1
        assert sval(dut.wb_err_o) == 0
        if sval(dut.wb_ack_o) == 1:
            d = sval(dut.wb_data_o)
            await FallingEdge(dut.clk_i)
            assert sval(dut.wb_ack_o) == 0
            tb.w = tb.k()
            return d, n
        assert n < 12, "no ACK for " + hex(adr)


def idle(tb):
    tb.dut.wb_cyc_i.value = 0
    tb.dut.wb_stb_i.value = 0
    tb.dut.wb_we_i.value = 0


async def wr(tb, adr, dat, ncyc=3):
    d, n = await wb_cycle(tb, adr, True, dat)
    idle(tb)
    await FallingEdge(tb.dut.clk_i)
    if ncyc is not None:
        assert n == ncyc, "write ACK after " + str(n) + " cycles"
    return n


async def rd(tb, adr):
    d, n = await wb_cycle(tb, adr, False)
    idle(tb)
    await FallingEdge(tb.dut.clk_i)
    assert n == 3, "read ACK after " + str(n) + " cycles"
    return d


async def wb_noack(tb, adr, we, dat=0, n=8):
    dut = tb.dut
    dut.wb_addr_i.value = adr
    dut.wb_we_i.value = 1 if we else 0
    dut.wb_data_i.value = dat
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    for i in range(n):
        await FallingEdge(dut.clk_i)
        assert sval(dut.wb_ack_o) == 0
    idle(tb)
    await FallingEdge(dut.clk_i)


async def ack_all(tb, mask=0x1FF):
    tb.dut.dma_ack_i.value = mask
    await FallingEdge(tb.dut.clk_i)
    tb.dut.dma_ack_i.value = 0
    await cycles(tb, 5)


# ----------------------------------------------------------------------------


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_wishbone_registers(dut):
    tb = await start(dut)
    assert sval(dut.wb_ack_o) == 0
    assert sval(dut.wb_err_o) == 0
    assert sval(dut.int_o) == 0
    assert sval(dut.dma_req_o) == 0

    # bit clock never toggles: suspended_o rises after the idle counter hits 33
    while True:
        k = tb.k()
        assert sval(dut.suspended_o) == (1 if k >= 34 else 0), "suspended_o at " + str(k)
        if k >= 40:
            break
        await FallingEdge(dut.clk_i)

    assert await rd(tb, A_CSR) == 0x2
    for a in (A_OCC0, A_OCC1, A_ICC, A_CRAC, A_INTM, A_INTS):
        v = await rd(tb, a)
        assert v == 0, "reset value of " + hex(a) + " = " + hx(v)

    # popping the empty (disabled, 16-bit mode) i3 FIFO is an underrun
    await rd(tb, A_I3)
    assert await rd(tb, A_INTS) == bits(21)
    assert await rd(tb, A_INTS) == bits(21)  # sticky source sets it again
    await wr(tb, A_INTS, 0)  # read-only
    assert await rd(tb, A_INTS) == bits(21)

    # register widths
    await wr(tb, A_OCC0, 0xB7F3D5E6)
    assert await rd(tb, A_OCC0) == 0xB7F3D5E6
    await wr(tb, A_OCC1, 0xABCDE7B6)
    assert await rd(tb, A_OCC1) == 0xE7B6
    await wr(tb, A_ICC, 0x5AD6B5E4)
    assert await rd(tb, A_ICC) == 0xD6B5E4
    await wr(tb, A_INTM, 0xFFFFFFFF)
    assert await rd(tb, A_INTM) == 0x1FFFFFFF
    await wr(tb, A_INTM, 0x12345678)
    assert await rd(tb, A_INTM) == 0x12345678
    assert await rd(tb, A_CSR) == 0x2

    # address decoding / aliases
    assert await rd(tb, 0x0FFFFF87) == 0xB7F3D5E6
    assert await rd(tb, 0x06) == 0xB7F3D5E6
    assert await rd(tb, 0x24) == 0xB7F3D5E6
    assert await rd(tb, 0x44) == 0xB7F3D5E6
    assert await rd(tb, 0x48) == 0xE7B6
    assert await rd(tb, 0x4C) == 0xD6B5E4
    assert await rd(tb, 0x2C) == 0xD6B5E4
    assert await rd(tb, 0x34) == 0x12345678
    assert await rd(tb, 0x54) == 0x12345678
    assert await rd(tb, 0x20) == 0x2
    assert await rd(tb, 0x60) == 0x2

    # writes to words >= 8 never reach the registers
    await wr(tb, 0x44, 0x01020304)
    await wr(tb, 0x4C, 0x00000000)
    await wr(tb, 0x54, 0x00000000)
    await wr(tb, 0x1C, 0x00000000)
    await wr(tb, 0x7C, 0x00000000)
    assert await rd(tb, A_OCC0) == 0xB7F3D5E6
    assert await rd(tb, A_ICC) == 0xD6B5E4
    assert await rd(tb, A_INTM) == 0x12345678
    assert await rd(tb, A_OCC1) == 0xE7B6

    # wb_data_o follows the address without a transfer; word 7 freezes
    dut.wb_addr_i.value = A_OCC0
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_data_o) == 0xB7F3D5E6
    dut.wb_addr_i.value = 0x1C
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_data_o) == 0xB7F3D5E6
    await cycles(tb, 3)
    assert sval(dut.wb_data_o) == 0xB7F3D5E6
    dut.wb_addr_i.value = A_INTM
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_data_o) == 0x12345678
    dut.wb_addr_i.value = 0x5C
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_data_o) == 0x12345678
    dut.wb_addr_i.value = A_OCC1
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_data_o) == 0xE7B6
    dut.wb_addr_i.value = A_CSR
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_data_o) == 0x2
    await FallingEdge(dut.clk_i)

    # unselected accesses are never acknowledged
    await wb_noack(tb, 0x20000004, False)
    await wb_noack(tb, 0xE0000004, True, 0x01010101)
    await wb_noack(tb, 0x40000004, True, 0x01010101)
    await wb_noack(tb, 0x80000004, False)
    assert await rd(tb, A_OCC0) == 0xB7F3D5E6

    # back-to-back writes: 3 cycles, then 2
    ns = []
    for v in (0x11223344, 0x55667788, 0x9AA1B2C1):
        d, n = await wb_cycle(tb, A_OCC0, True, v)
        ns.append(n)
    idle(tb)
    await FallingEdge(dut.clk_i)
    assert ns == [3, 2, 2], str(ns)
    assert await rd(tb, A_OCC0) == 0x9AA1B2C1

    # unselected write right after a selected write is accepted
    d, n1 = await wb_cycle(tb, A_OCC1, True, 0x1234)
    d, n2 = await wb_cycle(tb, 0x20000008, True, 0xFFFF5678)
    idle(tb)
    await FallingEdge(dut.clk_i)
    assert (n1, n2) == (3, 2), str((n1, n2))
    assert await rd(tb, A_OCC1) == 0x5678
    # after an idle cycle a write takes 3 cycles again
    await wr(tb, A_OCC1, 0x1234, 3)

    # write followed immediately by a read; read followed by a write
    d, n1 = await wb_cycle(tb, A_OCC1, True, 0x4321)
    d, n2 = await wb_cycle(tb, A_OCC1, False)
    d3, n3 = await wb_cycle(tb, A_OCC1, True, 0x2211)
    idle(tb)
    await FallingEdge(dut.clk_i)
    assert (n1, n2, n3) == (3, 3, 3), str((n1, n2, n3))
    assert d == 0x4321
    assert await rd(tb, A_OCC1) == 0x2211

    # write data is sampled at the end of the accept cycle
    dut.wb_addr_i.value = A_OCC0
    dut.wb_we_i.value = 1
    dut.wb_data_i.value = 0x31425364
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_ack_o) == 0
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_ack_o) == 1
    dut.wb_data_i.value = 0xFFFFFFFF
    await FallingEdge(dut.clk_i)
    idle(tb)
    await FallingEdge(dut.clk_i)
    assert await rd(tb, A_OCC0) == 0x31425364

    # the target register is chosen by the address during the ACK cycle
    dut.wb_addr_i.value = A_OCC0
    dut.wb_we_i.value = 1
    dut.wb_data_i.value = 0x00A1B2C3
    dut.wb_cyc_i.value = 1
    dut.wb_stb_i.value = 1
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_ack_o) == 0
    await FallingEdge(dut.clk_i)
    assert sval(dut.wb_ack_o) == 1
    dut.wb_addr_i.value = A_ICC
    await FallingEdge(dut.clk_i)
    idle(tb)
    await FallingEdge(dut.clk_i)
    assert await rd(tb, A_ICC) == 0xA1B2C3
    assert await rd(tb, A_OCC0) == 0x31425364
    assert sval(dut.wb_err_o) == 0


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_cold_reset(dut):
    tb = await start(dut)
    while True:
        k = tb.k()
        assert sval(dut.ac97_reset_pad_o_) == (1 if k >= 201 else 0), "reset pad at " + str(k)
        if k >= 206:
            break
        await FallingEdge(dut.clk_i)

    # writes that are not CSR with bit 0 do not reset the codec
    for adr, v in ((A_CSR, 0x0), (A_CSR, 0x2), (0x20, 0x1), (0x40, 0x1), (0x60, 0x1), (A_OCC0, 0x1)):
        await wr(tb, adr, v)
        for i in range(6):
            assert sval(dut.ac97_reset_pad_o_) == 1
            await FallingEdge(dut.clk_i)
    await wr(tb, A_OCC0, 0)

    await wr(tb, A_CSR, 0x1)
    w1 = tb.w
    while True:
        m = tb.k() - w1
        assert sval(dut.ac97_reset_pad_o_) == 0, "reset pad at +" + str(m)
        if m >= 100:
            break
        await FallingEdge(dut.clk_i)
    await wr(tb, A_CSR, 0x3)
    w2 = tb.w
    while True:
        m = tb.k() - w2
        assert sval(dut.ac97_reset_pad_o_) == (1 if m >= 202 else 0), "reset pad at +" + str(m)
        if m >= 208:
            break
        await FallingEdge(dut.clk_i)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_dma_and_interrupts(dut):
    tb = await start(dut)
    bc = start_bitclk(tb)  # codec never ready: no slot transfers
    await wait_until(tb, lambda: bc.fidx >= 1)
    assert sval(dut.dma_req_o) == 0
    assert sval(dut.int_o) == 0
    assert await rd(tb, A_INTS) == 0

    await wr(tb, A_INTM, bits(2))
    await wr(tb, A_OCC0, 0x41)  # o3: EN, DMA, TH 0
    w = tb.w
    while True:
        m = tb.k() - w
        assert sval(dut.dma_req_o) == (1 if m >= 2 else 0), "dma at +" + str(m)
        assert sval(dut.int_o) == (1 if m >= 3 else 0), "int at +" + str(m)
        if m >= 8:
            break
        await FallingEdge(dut.clk_i)

    # single-cycle acknowledge
    dut.dma_ack_i.value = 1
    a = tb.k()
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    while True:
        m = tb.k() - a
        assert sval(dut.dma_req_o) == (1 if m >= 3 else 0), "dma after ack +" + str(m)
        if m >= 7:
            break
        await FallingEdge(dut.clk_i)

    # long acknowledge
    dut.dma_ack_i.value = 1
    a = tb.k()
    for i in range(4):
        await FallingEdge(dut.clk_i)
        assert sval(dut.dma_req_o) == 0
    dut.dma_ack_i.value = 0
    while True:
        m = tb.k() - a
        assert sval(dut.dma_req_o) == (1 if m >= 6 else 0), "dma after long ack +" + str(m)
        if m >= 9:
            break
        await FallingEdge(dut.clk_i)

    # acknowledge of another channel has no effect
    dut.dma_ack_i.value = 0x1FE
    await FallingEdge(dut.clk_i)
    dut.dma_ack_i.value = 0
    for i in range(4):
        assert sval(dut.dma_req_o) == 1
        await FallingEdge(dut.clk_i)

    # reading INTS clears it; the level source sets it again one edge later
    d, n = await wb_cycle(tb, A_INTS, False)
    idle(tb)
    assert n == 3
    assert d == bits(2), hx(d)
    assert sval(dut.int_o) == 0
    await FallingEdge(dut.clk_i)
    assert sval(dut.int_o) == 1
    await FallingEdge(dut.clk_i)
    assert sval(dut.int_o) == 1

    await wr(tb, A_INTM, 0)
    assert sval(dut.int_o) == 0
    await cycles(tb, 3)
    assert sval(dut.int_o) == 0

    # thresholds: o3 TH0, o4 TH1, o6 TH2, o7 TH3, o8 TH0, o9 DMA without EN
    await wr(tb, A_OCC0, 0x71615141)
    await wr(tb, A_OCC1, 0x4041)
    rng = random.Random(3)
    exp = [0x1F, 0x17, 0x13, 0x11, 0x00, 0x17]
    for n in range(6):
        if n > 0:
            for adr in (0x20, 0x24, 0x28, 0x2C, 0x30):
                await wr(tb, adr, rng.getrandbits(32))
        await cycles(tb, 3)
        await ack_all(tb)
        v = sval(dut.dma_req_o)
        assert v == exp[n], "dma_req_o with " + str(n) + " words: " + hx(v)

    lvl = [2, 5, 8, 11, 14]
    ovr = [4, 7, 10, 13, 16]
    v = await rd(tb, A_INTS)
    assert v == bits(*(lvl + ovr)), hx(v)
    v = await rd(tb, A_INTS)
    assert v == bits(2, 5, 8, 14, *ovr), hx(v)

    await wr(tb, A_INTM, bits(13))
    await cycles(tb, 3)
    assert sval(dut.int_o) == 1
    await wr(tb, A_INTM, bits(3, 6, 9, 12, 15, 0, 1))
    await cycles(tb, 3)
    assert sval(dut.int_o) == 0
    await wr(tb, A_INTM, bits(16))
    await cycles(tb, 3)
    assert sval(dut.int_o) == 1
    assert not bc.sync_err, str(bc.sync_err[:4])


@cocotb.test(timeout_time=4, timeout_unit="ms")
async def test_transmit(dut):
    tb = await start(dut)

    def prov(f):
        s1 = bits(11, 10, 8, 6, 5)  # active low requests: only o7 may be requested
        if f % 3 != 0:
            s1 |= bits(7)
        return {0: 0x8000, 1: s1, 3: 0xABCDE, 4: 0x12345, 6: 0x54321}

    bc = start_bitclk(tb, prov)
    await wait_until(tb, lambda: bc.fidx >= 2)
    # o3 16-bit, o4 20-bit, o6 18-bit, o7 20-bit with SRS
    await wr(tb, A_OCC0, (0x0B << 24) | (0x05 << 16) | (0x09 << 8) | 0x01)
    await wait_until(tb, lambda: bc.cnt == 100)
    p = bc.fidx
    rng = random.Random(77)
    chans = (("o3", 0x20), ("o4", 0x24), ("o6", 0x28), ("o7", 0x2C))
    w = {}
    for ch, adr in chans:
        w[ch] = [rng.getrandbits(32) for i in range(4)]
    for i in range(4):
        for ch, adr in chans:
            await wr(tb, adr, w[ch][i])
    assert bc.fidx == p and bc.cnt < 200

    await wait_until(tb, lambda: (p + 15) in bc.frames)

    s3 = []
    for x in w["o3"]:
        s3 += [x & 0xFFFF, x >> 16]
    g7 = [g for g in range(p + 1, p + 20) if g % 3 == 0][:4]

    def v3(f):
        return 0 if f < p + 2 else s3[min(f - p - 2, 7)] << 4

    def v4(f):
        return 0 if f < p + 2 else w["o4"][min(f - p - 2, 3)] & 0xFFFFF

    def v6(f):
        return 0 if f < p + 2 else (w["o6"][min(f - p - 2, 3)] & 0x3FFFF) << 2

    def v7(f):
        v = 0
        for i, g in enumerate(g7):
            if f >= g + 1:
                v = w["o7"][i] & 0xFFFFF
        return v

    def t3(f):
        if p + 2 <= f <= p + 8:
            return 1
        return None if f == p + 9 else 0

    def t46(f):
        if p + 2 <= f <= p + 4:
            return 1
        return None if f == p + 5 else 0

    def t7(f):
        if f - 1 in g7[:3]:
            return 1
        return None if f - 1 == g7[3] else 0

    for f in range(p, p + 16):
        fr = bc.frames[f]
        s0 = fr[0]
        tag = "frame +" + str(f - p) + " "
        assert s0 is not None, tag
        assert (s0 & 0x64FF) == 0, tag + "slot0 " + hex(s0)
        assert ((s0 >> 15) & 1) == (1 if (s0 >> 6) & 0x1FF else 0), tag + "slot0 " + hex(s0)
        assert fr[1] == 0, tag + "slot1 " + hx(fr[1])
        for s in (5, 8, 9, 10, 11, 12):
            assert fr[s] == 0, tag + "slot" + str(s) + " " + hx(fr[s])
        assert fr[3] == v3(f), tag + "slot3 " + hx(fr[3]) + " exp " + hex(v3(f))
        assert fr[4] == v4(f), tag + "slot4 " + hx(fr[4]) + " exp " + hex(v4(f))
        assert fr[6] == v6(f), tag + "slot6 " + hx(fr[6]) + " exp " + hex(v6(f))
        assert fr[7] == v7(f), tag + "slot7 " + hx(fr[7]) + " exp " + hex(v7(f))
        for b, e in ((12, t3(f)), (11, t46(f)), (9, t46(f)), (8, t7(f))):
            if e is not None:
                assert ((s0 >> b) & 1) == e, tag + "tag bit " + str(b) + " slot0 " + hex(s0)

    v = await rd(tb, A_INTS)
    assert v == bits(2, 5, 8, 11), hx(v)
    assert not bc.sync_err, str(bc.sync_err[:4])


@cocotb.test(timeout_time=4, timeout_unit="ms")
async def test_receive(dut):
    tb = await start(dut)
    rng = random.Random(99)
    s3 = [rng.getrandbits(20) for i in range(200)]
    s4 = [rng.getrandbits(20) for i in range(200)]
    s6 = [rng.getrandbits(20) for i in range(200)]
    noise = [rng.getrandbits(20) for i in range(200)]
    state = {"f0": None}

    def prov(f):
        f0 = state["f0"]
        ready = f0 is not None and f0 <= f < f0 + 12
        s0 = (0x8000 if ready else 0) | (0x0800 if f % 2 == 0 else 0) | 0x0200
        sl = {0: s0, 1: noise[f], 2: noise[f + 1], 3: s3[f], 4: s4[f], 6: s6[f]}
        for s in (5, 7, 8, 9, 10, 11, 12):
            sl[s] = noise[f + s]
        return sl

    bc = start_bitclk(tb, prov)
    await wait_until(tb, lambda: bc.fidx >= 2)
    # i3 16-bit; i4 18-bit with SRS; i6 20-bit with DMA
    await wr(tb, A_ICC, (0x49 << 16) | (0x07 << 8) | 0x01)
    assert await rd(tb, A_ICC) == 0x490701
    await cycles(tb, 5)
    assert sval(dut.dma_req_o) == 0
    f0 = bc.fidx + 2
    state["f0"] = f0
    await wait_until(tb, lambda: bc.fidx >= f0 + 14)

    exp3 = [((s3[f0 + 2 * i + 1] >> 4) << 16) | (s3[f0 + 2 * i] >> 4) for i in range(4)]
    e4 = [f for f in range(f0, f0 + 12) if f % 2 == 0][:4]
    exp4 = [s4[f] >> 2 for f in e4]
    exp6 = [s6[f] for f in range(f0, f0 + 4)]

    assert sval(dut.dma_req_o) == 0x100
    v = await rd(tb, A_INTS)
    assert v == bits(20, 23, 26), hx(v)

    for i in range(4):
        v = await rd(tb, A_I3)
        assert v == exp3[i], "i3 word " + str(i) + " " + hx(v) + " exp " + hex(exp3[i])
    v = await rd(tb, A_I3)
    assert v == exp3[0], hx(v)
    for i in range(4):
        v = await rd(tb, A_I4)
        assert v == exp4[i], "i4 word " + str(i) + " " + hx(v) + " exp " + hex(exp4[i])
    v = await rd(tb, A_I4)
    assert v == exp4[0], hx(v)
    for i in range(4):
        v = await rd(tb, A_I6)
        assert v == exp6[i], "i6 word " + str(i) + " " + hx(v) + " exp " + hex(exp6[i])
    await cycles(tb, 4)
    assert sval(dut.dma_req_o) == 0x100  # held until acknowledged
    await ack_all(tb, 0x100)
    assert sval(dut.dma_req_o) == 0
    await cycles(tb, 4)
    assert sval(dut.dma_req_o) == 0
    v = await rd(tb, A_I6)
    assert v == exp6[0], hx(v)
    await cycles(tb, 4)
    assert sval(dut.dma_req_o) == 0x100

    v = await rd(tb, A_INTS)
    assert v == bits(20, 21, 23, 26), hx(v)
    v = await rd(tb, A_INTS)
    assert v == bits(20, 21, 23, 26), hx(v)
    assert not bc.sync_err, str(bc.sync_err[:4])


@cocotb.test(timeout_time=4, timeout_unit="ms")
async def test_codec_register_access(dut):
    tb = await start(dut)

    def dval(f):
        return (0x1357 + 0x0F1F * f) & 0xFFFF

    def prov(f):
        return {0: 0x8000, 2: (dval(f) << 4) | 0x5}

    bc = start_bitclk(tb, prov)
    await wait_until(tb, lambda: bc.fidx >= 2)

    # codec register write
    await wait_until(tb, lambda: bc.cnt == 120)
    q = bc.fidx
    await wr(tb, A_CRAC, 0x7FA6BEEF)
    assert await rd(tb, A_CRAC) == 0x00260000
    await wait_until(tb, lambda: bc.fidx >= q + 4)

    def chk(f, s0, s1, s2):
        fr = bc.frames[f]
        tag = "frame " + str(f) + " "
        assert fr[0] == s0, tag + "slot0 " + hx(fr[0]) + " exp " + hex(s0)
        assert fr[1] == s1, tag + "slot1 " + hx(fr[1]) + " exp " + hex(s1)
        assert fr[2] == s2, tag + "slot2 " + hx(fr[2]) + " exp " + hex(s2)
        for s in range(3, 13):
            assert fr[s] == 0, tag + "slot" + str(s) + " " + hx(fr[s])

    assert bc.frames[q][0] == 0
    assert bc.frames[q][1] == 0
    chk(q + 1, 0xE000, 0x26 << 12, 0xBEEF << 4)
    chk(q + 2, 0x0000, 0x26 << 12, 0xBEEF << 4)
    chk(q + 3, 0x0000, 0x26 << 12, 0xBEEF << 4)
    v = await rd(tb, A_INTS)
    assert v == bits(1), hx(v)
    v = await rd(tb, A_INTS)
    assert v == 0, hx(v)

    # codec register read
    await wait_until(tb, lambda: bc.cnt == 120)
    r = bc.fidx
    await wr(tb, A_CRAC, 0x80451234)
    await wait_until(tb, lambda: bc.fidx == r + 2 and bc.cnt == 30)
    v = await rd(tb, A_CRAC)
    assert v == 0x80450000, "early read data " + hx(v)
    await wait_until(tb, lambda: bc.fidx >= r + 4)
    chk(r, 0x0000, 0x26 << 12, 0xBEEF << 4)
    chk(r + 1, 0xC000, (1 << 19) | (0x45 << 12), 0x1234 << 4)
    chk(r + 2, 0x0000, (1 << 19) | (0x45 << 12), 0x1234 << 4)
    chk(r + 3, 0x0000, (1 << 19) | (0x45 << 12), 0x1234 << 4)
    v = await rd(tb, A_CRAC)
    assert v == 0x80450000 | dval(r + 2), hx(v) + " exp " + hex(0x80450000 | dval(r + 2))
    v = await rd(tb, A_INTS)
    assert v == bits(0), hx(v)
    v = await rd(tb, A_INTS)
    assert v == 0, hx(v)
    assert not bc.sync_err, str(bc.sync_err[:4])

    # asynchronous reset; the CRAC write data register has no reset
    await wr(tb, A_OCC0, 0x01)
    await wr(tb, A_INTM, 0x1FFFFFFF)
    await stop_bitclk(tb)
    dut.rst_i.value = 0
    await Timer(1, "ns")
    assert sval(dut.ac97_reset_pad_o_) == 0
    assert sval(dut.dma_req_o) == 0
    await cycles(tb, 5)
    dut.rst_i.value = 1
    tb.rel = tb.edges
    bc2 = start_bitclk(tb, prov)
    for a in (A_OCC0, A_CRAC, A_INTM, A_INTS):
        v = await rd(tb, a)
        assert v == 0, "after reset " + hex(a) + " = " + hx(v)
    await wait_until(tb, lambda: bc2.fidx >= 3)
    chk(1, 0x0000, 0, 0x1234 << 4)
    chk(2, 0x0000, 0, 0x1234 << 4)
    assert not bc2.sync_err, str(bc2.sync_err[:4])


@cocotb.test(timeout_time=4, timeout_unit="ms")
async def test_suspend_resume(dut):
    tb = await start(dut)
    bc = start_bitclk(tb)
    await wait_until(tb, lambda: bc.fidx >= 1)
    assert sval(dut.suspended_o) == 0
    assert await rd(tb, A_CSR) == 0
    await wr(tb, A_CSR, 0x2)  # resume while not suspended: no effect
    await wait_until(tb, lambda: bc.fidx >= 2)
    await wait_until(tb, lambda: bc.cnt == 100)
    await stop_bitclk(tb)
    k0 = bc.stop_k
    assert not bc.sync_err, str(bc.sync_err[:4])
    while True:
        k = tb.k()
        assert sval(dut.suspended_o) == (1 if k >= k0 + 37 else 0), "suspended at +" + str(k - k0)
        assert sval(dut.sync_pad_o) == 0
        if k >= k0 + 42:
            break
        await FallingEdge(dut.clk_i)
    assert await rd(tb, A_CSR) == 0x2

    await wr(tb, A_CSR, 0x2)
    w = tb.w
    e = w + 2
    ticks = 0
    while True:
        if (e - 1) % 50 == 49:
            ticks += 1
            if ticks == 5:
                break
        e += 1
    e5 = e
    while True:
        k = tb.k()
        assert sval(dut.sync_pad_o) == (1 if w + 1 <= k <= e5 else 0), "sync at +" + str(k - w)
        assert sval(dut.suspended_o) == 1
        if k >= e5 + 5:
            break
        await FallingEdge(dut.clk_i)

    # restart the bit clock
    s = tb.k()
    bc2 = start_bitclk(tb, None, bc.cnt)
    while True:
        k = tb.k()
        assert sval(dut.suspended_o) == (1 if k <= s + 5 else 0), "suspended at +" + str(k - s)
        if k >= s + 12:
            break
        await FallingEdge(dut.clk_i)
    await wait_until(tb, lambda: bc2.fidx >= 2)
    await wr(tb, A_CSR, 0x2)
    await wait_until(tb, lambda: bc2.fidx >= 3)
    assert sval(dut.suspended_o) == 0
    assert await rd(tb, A_CSR) == 0
    assert not bc2.sync_err, str(bc2.sync_err[:4])
