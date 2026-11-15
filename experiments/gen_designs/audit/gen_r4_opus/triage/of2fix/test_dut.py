import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

O_MODE, O_CMD, O_STATUS, O_BTR, O_ERR, O_ECC, O_ALC, O_RECOV = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
O_IRQST, O_IRQEN, O_ACODE, O_AMASK = 0x20, 0x24, 0x28, 0x2C
O_TXID, O_TXDLC, O_TXD0, O_TXD1 = 0x30, 0x34, 0x38, 0x3C
O_RXID, O_RXDLC, O_RXD0, O_RXD1 = 0x40, 0x44, 0x48, 0x4C
A_VERSION, A_IRQSUM = 0x200, 0x204
FAST_BTR = 0x2280
ALL_OFFS = list(range(0, 0x50, 4))


def A(ch, off):
    return ch * 0x100 + off


async def start(dut, rx=1):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = rx
    dut.PRESETn.value = 0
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


async def wr(dut, ch, off, v):
    await apb_write(dut, A(ch, off), v)


async def rd(dut, ch, off):
    return await apb_read(dut, A(ch, off))


async def expect(dut, ch, off, val, msg=""):
    v = await rd(dut, ch, off)
    assert v == val, "ch%d off %s: got %s exp %s %s" % (ch, hex(off), hex(v), hex(val), msg)


async def wait_reg(dut, addr, mask, val, limit, step=16):
    waited = 0
    while True:
        v = await apb_read(dut, addr)
        if (v & mask) == val:
            return v
        assert waited < limit, "timeout waiting addr %s val %s (last %s)" % (hex(addr), hex(val), hex(v))
        await ClockCycles(dut.PCLK, step)
        waited += step + 3


async def wait_state(dut, ch, st, limit=20000):
    await wait_reg(dut, A(ch, O_STATUS), 0xF00, st << 8, limit)


async def pin_now(dut, sig):
    await ReadOnly()
    v = int(sig.value)
    await FallingEdge(dut.PCLK)
    return v


async def count_low(dut, sig, box):
    while True:
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if int(sig.value) == 0:
            box[0] += 1


class Trk:
    def __init__(self, dut):
        self.dut = dut
        self.cyc = 0

    async def begin(self):
        await RisingEdge(self.dut.PCLK)
        await Timer(1, "ns")
        self.cyc = 0

    async def step(self, n=1):
        await ClockCycles(self.dut.PCLK, n)
        self.cyc += n
        await Timer(1, "ns")

    async def to(self, c):
        assert c > self.cyc
        await self.step(c - self.cyc)

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await ReadOnly()
        v = int(self.dut.PRDATA.value)
        await Timer(1, "ns")
        return v

    async def pin(self, sig):
        await ReadOnly()
        v = int(sig.value)
        await Timer(1, "ns")
        return v

    async def write(self, addr, data):
        d = self.dut
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 1, 1, 1
        d.PADDR.value, d.PWDATA.value = addr, data
        await self.step(1)
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 0, 0, 0

    async def chk(self, addr, val, msg=""):
        v = await self.peek(addr)
        assert v == val, "cycle %d addr %s: got %s exp %s %s" % (self.cyc, hex(addr), hex(v), hex(val), msg)


# ---------------- frame model ----------------
def crc15(bits):
    reg = 0
    for b in bits:
        nxt = b ^ ((reg >> 14) & 1)
        reg = (reg << 1) & 0x7FFF
        if nxt:
            reg ^= 0x4599
    return reg


def frame_unstuffed(txid, dlc, d0, d1):
    ide = (txid >> 30) & 1
    rtr = (txid >> 29) & 1
    b = [0] + [(txid >> (28 - i)) & 1 for i in range(11)]
    if ide:
        b += [1, 1] + [(txid >> (17 - i)) & 1 for i in range(18)] + [rtr, 0, 0]
    else:
        b += [rtr, 0, 0]
    b += [(dlc >> (3 - i)) & 1 for i in range(4)]
    n = 0 if rtr else min(dlc, 8)
    data = (d1 << 32) | d0
    for j in range(n):
        byte = (data >> (8 * j)) & 0xFF
        b += [(byte >> (7 - k)) & 1 for k in range(8)]
    crc = crc15(b)
    b += [(crc >> (14 - i)) & 1 for i in range(15)]
    return b


def stuff(bits):
    out, idx = [], []
    prev, cnt = -1, 0
    for b in bits:
        idx.append(len(out))
        out.append(b)
        cnt = cnt + 1 if b == prev else 1
        prev = b
        if cnt == 5:
            out.append(1 - b)
            prev = 1 - b
            cnt = 1
    return out, idx


def rx_expect(txid, dlc, d0, d1):
    ide = (txid >> 30) & 1
    rtr = (txid >> 29) & 1
    word = (txid & 0x7FFFFFFF) if ide else (txid & 0x3FFC0000)
    n = 0 if rtr else min(dlc, 8)
    data = ((d1 << 32) | d0) & ((1 << (8 * n)) - 1)
    return word, dlc, data & 0xFFFFFFFF, data >> 32


async def wait_sof(dut, sig, limit=60000):
    n = 0
    while True:
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if int(sig.value) == 0:
            return
        n += 1
        assert n < limit, "no SOF seen"


async def monitor_frame(dut, nbits, bitlen=18):
    await wait_sof(dut, dut.can0_tx_o)
    tx, bus = [], []
    cyc = 0
    for i in range(nbits):
        target = i * bitlen + bitlen // 2
        await ClockCycles(dut.PCLK, target - cyc)
        cyc = target
        await ReadOnly()
        t0 = int(dut.can0_tx_o.value)
        tx.append(t0)
        bus.append(t0 & int(dut.can1_tx_o.value) & int(dut.can_rx_i.value))
    return tx, bus


async def drive_low(dut, idx, bitlen=18, first=2, last=15):
    await wait_sof(dut, dut.can0_tx_o)
    await ClockCycles(dut.PCLK, idx * bitlen + first)
    await Timer(1, "ns")
    dut.can_rx_i.value = 0
    await ClockCycles(dut.PCLK, last - first)
    await Timer(1, "ns")
    dut.can_rx_i.value = 1


async def load_tx(dut, ch, txid, dlc, d0=0, d1=0):
    await wr(dut, ch, O_TXID, txid)
    await wr(dut, ch, O_TXDLC, dlc)
    await wr(dut, ch, O_TXD0, d0)
    await wr(dut, ch, O_TXD1, d1)


async def check_rx_head(dut, ch, txid, dlc, d0, d1):
    w, dl, e0, e1 = rx_expect(txid, dlc, d0, d1)
    await expect(dut, ch, O_RXID, w, "RXID")
    await expect(dut, ch, O_RXDLC, dl, "RXDLC")
    await expect(dut, ch, O_RXD0, e0, "RXD0")
    await expect(dut, ch, O_RXD1, e1, "RXD1")


async def rxcnt(dut, ch):
    return ((await rd(dut, ch, O_STATUS)) >> 12) & 7


# ---------------- tests ----------------
@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    for ch in (0, 1):
        for off in ALL_OFFS:
            exp = {O_MODE: 1, O_BTR: 0x2281}.get(off, 0)
            await expect(dut, ch, off, exp, "reset")
    assert await apb_read(dut, A_VERSION) == 0x43414E02
    assert await apb_read(dut, A_IRQSUM) == 0
    await FallingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    # asynchronous reset
    await wr(dut, 0, O_ACODE, 0x12345678)
    await wr(dut, 1, O_MODE, 0)
    await wr(dut, 1, O_IRQEN, 0x3FF)
    await expect(dut, 0, O_ACODE, 0x12345678)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A(0, O_ACODE)
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0, "async reset ACODE"
    await Timer(1, "ns")
    dut.PADDR.value = A(1, O_MODE)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 1, "async reset MODE"
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await expect(dut, 0, O_ACODE, 0)
    await expect(dut, 1, O_IRQEN, 0)
    await expect(dut, 1, O_MODE, 1)


@cocotb.test()
async def test_register_access(dut):
    await start(dut)
    for ch in (0, 1):
        await wr(dut, ch, O_BTR, 0xFFFFFFFF)
        await expect(dut, ch, O_BTR, 0x37FFF)
        await wr(dut, ch, O_BTR, 0)
        await expect(dut, ch, O_BTR, 0)
        await wr(dut, ch, O_BTR, 0x2281)
        await wr(dut, ch, O_ERR, 0xFFFFFFFF)
        await expect(dut, ch, O_ERR, 0xFF01FF)
        await wr(dut, ch, O_ERR, 0)
        await expect(dut, ch, O_ERR, 0)
        await wr(dut, ch, O_IRQEN, 0xFFFFFFFF)
        await expect(dut, ch, O_IRQEN, 0x3FF)
        await wr(dut, ch, O_IRQEN, 0)
        await wr(dut, ch, O_ACODE, 0xA5A5F00F + ch)
        await wr(dut, ch, O_AMASK, 0x5A5A0FF0 + ch)
        await wr(dut, ch, O_TXID, 0xFFFFFFFF)
        await expect(dut, ch, O_TXID, 0x7FFFFFFF)
        await wr(dut, ch, O_TXDLC, 0xFFFFFFFF)
        await expect(dut, ch, O_TXDLC, 0xF)
        await wr(dut, ch, O_TXD0, 0xDEADBEEF)
        await wr(dut, ch, O_TXD1, 0xCAFEBABE)
        await expect(dut, ch, O_TXD0, 0xDEADBEEF)
        await expect(dut, ch, O_TXD1, 0xCAFEBABE)
        await wr(dut, ch, O_CMD, 0xFFFFFFFF)
        for off in (O_CMD, O_STATUS, O_ECC, O_ALC, O_RECOV, O_RXID, O_RXDLC, O_RXD0, O_RXD1, O_IRQST):
            await wr(dut, ch, off, 0xFFFFFFFF)
            await expect(dut, ch, off, 0, "RO/W1C")
        # MODE rules
        for w, e in ((7, 7), (0, 0), (6, 0), (7, 1), (7, 7), (1, 1)):
            await wr(dut, ch, O_MODE, w)
            await expect(dut, ch, O_MODE, e, "MODE seq")
    for ch in (0, 1):
        await expect(dut, ch, O_ACODE, 0xA5A5F00F + ch)
        await expect(dut, ch, O_AMASK, 0x5A5A0FF0 + ch)
    # decoding
    await apb_write(dut, 0x328, 0x11111111)
    await apb_write(dut, 0x228, 0x22222222)
    await apb_write(dut, 0x0A8, 0x33333333)
    await apb_write(dut, 0x324, 0x3FF)
    await expect(dut, 0, O_ACODE, 0xA5A5F00F)
    await expect(dut, 1, O_ACODE, 0xA5A5F00F + 1)  # AUDIT: ch1 ACODE was written 0xA5A5F00F + 1 above; no later write decodes to it
    await expect(dut, 0, O_IRQEN, 0)
    await expect(dut, 1, O_IRQEN, 0)
    await apb_write(dut, 0xFFFF002B, 0x0BADF00D)
    await expect(dut, 0, O_ACODE, 0x0BADF00D)
    await apb_write(dut, 0x5555012A, 0x600DF00D)
    assert await apb_read(dut, 0x0001012B) == 0x600DF00D
    assert await apb_read(dut, 0x00010203) == 0x43414E02
    await apb_write(dut, 0x200, 0)
    await apb_write(dut, 0x204, 3)
    assert await apb_read(dut, 0x200) == 0x43414E02
    for a in (0x208, 0x228, 0x300, 0x328, 0xFF00, 0x050, 0x150, 0x07C, 0x0A8, 0x3FC):
        assert await apb_read(dut, a) == 0, "unmapped " + hex(a)
    # writes outside reset mode
    await wr(dut, 0, O_MODE, 0)
    await wr(dut, 0, O_BTR, 0x1)
    await expect(dut, 0, O_BTR, 0x2281)
    await wr(dut, 0, O_ERR, 0x55)
    await expect(dut, 0, O_ERR, 0)
    await wr(dut, 0, O_ACODE, 0x77)
    await expect(dut, 0, O_ACODE, 0x77)
    await wr(dut, 0, O_MODE, 1)
    await expect(dut, 0, O_MODE, 1)


@cocotb.test()
async def test_error_state_irq(dut):
    await start(dut)
    table = [(0, 0, 0), (95, 95, 0), (96, 0, 0x10), (0, 96, 0x10), (127, 0, 0x10),
             (128, 0, 0x30), (0, 128, 0x30), (255, 255, 0x30), (256, 0, 0x50),
             (256, 255, 0x50), (511, 0, 0x50), (0, 255, 0x30), (127, 127, 0x10)]
    for tec, rec, e in table:
        await wr(dut, 0, O_ERR, tec | (rec << 16))
        await expect(dut, 0, O_ERR, tec | (rec << 16))
        v = await rd(dut, 0, O_STATUS)
        assert (v & 0x70) == e, "TEC %d REC %d status %s" % (tec, rec, hex(v))
    await wr(dut, 0, O_ERR, 0)
    await wr(dut, 0, O_IRQST, 0x3FF)
    await expect(dut, 0, O_IRQST, 0)
    t = Trk(dut)
    await t.begin()
    await t.write(A(0, O_ERR), 0x60)
    await t.chk(A(0, O_IRQST), 0)
    await t.chk(A(0, O_STATUS), 0x10)
    await t.step()
    await t.chk(A(0, O_IRQST), 0x40)
    await t.write(A(0, O_ERR), 0x80)
    await t.chk(A(0, O_IRQST), 0x40)
    await t.step()
    await t.chk(A(0, O_IRQST), 0xC0)
    await t.write(A(0, O_IRQST), 0x40)
    await t.chk(A(0, O_IRQST), 0x80)
    await t.write(A(0, O_ERR), 0x100)
    await t.chk(A(0, O_STATUS), 0x50)
    await t.step()
    await t.chk(A(0, O_IRQST), 0x180)
    await t.write(A(0, O_IRQST), 0x3FF)
    await t.chk(A(0, O_IRQST), 0)
    await t.write(A(0, O_ERR), 0)
    await t.write(A(0, O_IRQST), 0x140)
    await t.chk(A(0, O_IRQST), 0x140, "set wins over W1C")
    await t.step()
    await t.chk(A(0, O_IRQST), 0x140)
    # IRQ / IRQSUM
    assert await apb_read(dut, A_IRQSUM) == 0
    assert await pin_now(dut, dut.IRQ) == 0
    await wr(dut, 0, O_IRQEN, 0x100)
    assert await apb_read(dut, A_IRQSUM) == 1
    assert await pin_now(dut, dut.IRQ) == 1
    await wr(dut, 0, O_IRQEN, 0x2BF)
    assert await apb_read(dut, A_IRQSUM) == 0
    assert await pin_now(dut, dut.IRQ) == 0
    await wr(dut, 1, O_ERR, 0x60)
    await wr(dut, 1, O_IRQEN, 0x40)
    assert await apb_read(dut, A_IRQSUM) == 2
    assert await pin_now(dut, dut.IRQ) == 1
    await wr(dut, 0, O_IRQEN, 0x3FF)
    assert await apb_read(dut, A_IRQSUM) == 3
    await wr(dut, 1, O_IRQST, 0x40)
    assert await apb_read(dut, A_IRQSUM) == 1
    await wr(dut, 0, O_IRQST, 0x3FF)
    assert await apb_read(dut, A_IRQSUM) == 0
    assert await pin_now(dut, dut.IRQ) == 0


@cocotb.test()
async def test_integration_and_sof_timing(dut):
    await start(dut, rx=1)
    await load_tx(dut, 0, 0, 0)
    t = Trk(dut)
    await t.begin()
    await t.write(A(0, O_MODE), 0)
    L = t.cyc
    await t.chk(A(0, O_STATUS), 0x100)
    await t.chk(A(0, O_MODE), 0)
    await t.to(L + 11)
    await t.chk(A(0, O_RECOV), 0)
    await t.to(L + 12)
    await t.chk(A(0, O_RECOV), 1)
    assert await t.pin(dut.can0_tx_o) == 1
    await t.to(L + 29)
    await t.chk(A(0, O_RECOV), 1)
    await t.to(L + 30)
    await t.chk(A(0, O_RECOV), 2)
    await t.to(L + 191)
    await t.chk(A(0, O_STATUS), 0x100)
    await t.chk(A(0, O_RECOV), 10)
    await t.to(L + 192)
    await t.chk(A(0, O_STATUS), 0x200)
    await t.chk(A(0, O_RECOV), 0)
    await t.to(L + 199)
    await t.write(A(0, O_CMD), 1)
    await t.chk(A(0, O_STATUS), 0x201)
    await t.to(L + 209)
    await t.chk(A(0, O_STATUS), 0x201)
    await t.to(L + 210)
    await t.chk(A(0, O_STATUS), 0x40B)
    await t.to(L + 215)
    assert await t.pin(dut.can0_tx_o) == 1
    await t.to(L + 216)
    assert await t.pin(dut.can0_tx_o) == 0
    await t.chk(A(0, O_STATUS), 0x40B)
    await t.to(L + 227)
    await t.chk(A(0, O_STATUS), 0x40B)
    await t.to(L + 228)
    await t.chk(A(0, O_STATUS), 0x50B)
    await t.to(L + 240)
    assert await t.pin(dut.can0_tx_o) == 0
    await t.write(A(0, O_MODE), 1)
    assert await t.pin(dut.can0_tx_o) == 1
    await t.chk(A(0, O_STATUS), 0)
    await t.chk(A(0, O_MODE), 1)
    await t.chk(A(0, O_ERR), 0)
    await t.chk(A(0, O_ECC), 0)


@cocotb.test()
async def test_txreq_abort_rules(dut):
    await start(dut, rx=0)
    await wr(dut, 0, O_MODE, 0)
    await ClockCycles(dut.PCLK, 300)
    await expect(dut, 0, O_STATUS, 0x100)
    await expect(dut, 0, O_RECOV, 0)
    await wr(dut, 0, O_TXID, 0x111)
    await expect(dut, 0, O_TXID, 0x111)
    await wr(dut, 0, O_CMD, 3)
    await expect(dut, 0, O_STATUS, 0x101)
    await wr(dut, 0, O_TXID, 0x222)
    await wr(dut, 0, O_TXDLC, 5)
    await wr(dut, 0, O_TXD0, 5)
    await wr(dut, 0, O_TXD1, 5)
    await expect(dut, 0, O_TXID, 0x111)
    await expect(dut, 0, O_TXDLC, 0)
    await expect(dut, 0, O_TXD0, 0)
    await expect(dut, 0, O_TXD1, 0)
    await wr(dut, 0, O_CMD, 1)
    await expect(dut, 0, O_STATUS, 0x101)
    await expect(dut, 0, O_IRQST, 0)
    t = Trk(dut)
    await t.begin()
    await t.write(A(0, O_CMD), 2)
    await t.chk(A(0, O_STATUS), 0x105)
    await t.chk(A(0, O_IRQST), 0)
    await t.step()
    await t.chk(A(0, O_STATUS), 0x100)
    await t.chk(A(0, O_IRQST), 0x4)
    await wr(dut, 0, O_CMD, 2)
    await expect(dut, 0, O_STATUS, 0x100)
    await wr(dut, 0, O_IRQST, 4)
    await expect(dut, 0, O_IRQST, 0)
    await wr(dut, 0, O_TXID, 0x333)
    await expect(dut, 0, O_TXID, 0x333)
    await wr(dut, 0, O_CMD, 1)
    await expect(dut, 0, O_STATUS, 0x101)
    await wr(dut, 0, O_MODE, 1)
    await expect(dut, 0, O_STATUS, 0)
    await wr(dut, 0, O_CMD, 1)
    await expect(dut, 0, O_STATUS, 0)
    await expect(dut, 0, O_IRQST, 0)
    await wr(dut, 0, O_MODE, 3)
    await wr(dut, 0, O_MODE, 2)
    await expect(dut, 0, O_MODE, 2)
    await wr(dut, 0, O_CMD, 1)
    v = await rd(dut, 0, O_STATUS)
    assert v == 0x100, hex(v)


@cocotb.test()
async def test_loopback_fifo_filter(dut):
    await start(dut, rx=0)
    lows0, lows1 = [0], [0]
    cocotb.start_soon(count_low(dut, dut.can0_tx_o, lows0))
    cocotb.start_soon(count_low(dut, dut.can1_tx_o, lows1))
    await wr(dut, 0, O_BTR, FAST_BTR)
    await wr(dut, 0, O_AMASK, 0xFFFFFFFF)
    await wr(dut, 0, O_IRQEN, 1)
    await wr(dut, 0, O_MODE, 5)
    await wr(dut, 0, O_MODE, 4)
    await expect(dut, 0, O_MODE, 4)

    async def send(txid, dlc, d0, d1):
        await load_tx(dut, 0, txid, dlc, d0, d1)
        await wr(dut, 0, O_CMD, 1)
        await wait_reg(dut, A(0, O_IRQST), 2, 2, 10000)
        await wr(dut, 0, O_IRQST, 2)

    F = [((0x5A3 << 18) | 0x15555, 3, 0x44332211, 0x88776655),
         ((1 << 30) | 0x1ABCDEF5, 8, 0x01234567, 0x89ABCDEF),
         ((1 << 29) | (0x7F0 << 18), 5, 0xFFFFFFFF, 0xFFFFFFFF),
         ((1 << 30) | (1 << 29), 15, 0x12345678, 0x9ABCDEF0),
         (0x0AA << 18, 12, 0xA5A5A5A5, 0x5A5A5A5A)]
    for i in range(4):
        await send(*F[i])
        assert await rxcnt(dut, 0) == i + 1
    v = await rd(dut, 0, O_IRQST)
    assert (v & 0x9) == 1, hex(v)
    assert await pin_now(dut, dut.IRQ) == 1
    assert await apb_read(dut, A_IRQSUM) == 1
    await wr(dut, 0, O_IRQST, 1)
    await send(*F[4])
    v = await rd(dut, 0, O_IRQST)
    assert (v & 0x9) == 8, "overrun " + hex(v)
    assert await rxcnt(dut, 0) == 4
    for i in range(4):
        await check_rx_head(dut, 0, *F[i])
        await wr(dut, 0, O_CMD, 4)
        assert await rxcnt(dut, 0) == 3 - i
    for off in (O_RXID, O_RXDLC, O_RXD0, O_RXD1):
        await expect(dut, 0, off, 0, "empty fifo")
    await wr(dut, 0, O_CMD, 4)
    assert await rxcnt(dut, 0) == 0
    await wr(dut, 0, O_IRQST, 0x3FF)
    assert await pin_now(dut, dut.IRQ) == 0
    await send(*F[4])
    await check_rx_head(dut, 0, *F[4])
    await wr(dut, 0, O_CMD, 4)
    await expect(dut, 0, O_ERR, 0)
    await expect(dut, 0, O_ECC, 0)
    await expect(dut, 0, O_ALC, 0)
    # acceptance filter
    txid = (0x123 << 18) | 0x3FFFF
    W = 0x123 << 18
    cases = [(W, 0, True), (W | (1 << 30), 0, False), (W | (1 << 31), 0, False),
             (W | 1, 0, False), (W | 1, 1, True), (W ^ (1 << 18), 1 << 18, True),
             (W ^ (1 << 29), 0, False), (W ^ (1 << 28), 0, False), (0xFFFFFFFF, 0xFFFFFFFF, True)]
    for ac, am, acc in cases:
        await wr(dut, 0, O_ACODE, ac)
        await wr(dut, 0, O_AMASK, am)
        await send(txid, 0, 0x11, 0x22)
        n = await rxcnt(dut, 0)
        assert n == (1 if acc else 0), "filter ac %s am %s" % (hex(ac), hex(am))
        if acc:
            await expect(dut, 0, O_RXID, W)
            await expect(dut, 0, O_RXD0, 0)
            await wr(dut, 0, O_CMD, 4)
    assert lows0[0] == 0 and lows1[0] == 0, "tx pin driven in loopback"


@cocotb.test()
async def test_two_node_bitstream(dut):
    await start(dut, rx=1)
    await wr(dut, 0, O_ERR, 10)
    await wr(dut, 1, O_ERR, 130 << 16)
    await wr(dut, 1, O_AMASK, 0xFFFFFFFF)
    await wr(dut, 0, O_AMASK, 0xFFFFFFFF)
    await wr(dut, 0, O_MODE, 0)
    await wr(dut, 1, O_MODE, 0)
    await wait_state(dut, 0, 2)
    await wait_state(dut, 1, 2)
    frames = [((1 << 30) | 0x0F0F0F0F, 2, 0x0000A5C3, 0),
              (0, 1, 0, 0),
              ((0x7FF << 18), 8, 0xFFFFFFFF, 0x0000FFFF)]
    recs = [120, 119, 118]
    tecs = [9, 8, 7]
    for k, fr in enumerate(frames):
        await wr(dut, 0, O_IRQST, 0x3FF)
        await wr(dut, 1, O_IRQST, 0x3FF)
        await load_tx(dut, 0, *fr)
        st, _ = stuff(frame_unstuffed(*fr))
        L = len(st)
        mon = cocotb.start_soon(monitor_frame(dut, L + 10))
        await wr(dut, 0, O_CMD, 1)
        tx, bus = await mon
        assert tx[:L] == st, "frame %d bits\n%s\n%s" % (k, tx[:L], st)
        assert bus[:L] == st
        assert tx[L] == 1 and bus[L] == 1, "crc delim"
        assert tx[L + 1] == 1 and bus[L + 1] == 0, "ack slot"
        assert tx[L + 2:] == [1] * 8, "ack delim / eof"
        await wait_reg(dut, A(0, O_IRQST), 2, 2, 3000)
        assert await rxcnt(dut, 1) == 1
        await check_rx_head(dut, 1, *fr)
        await wr(dut, 1, O_CMD, 4)
        assert await rxcnt(dut, 0) == 0
        await expect(dut, 0, O_ERR, tecs[k])
        await expect(dut, 1, O_ERR, recs[k] << 16)
        await expect(dut, 0, O_ECC, 0)
        await expect(dut, 1, O_ECC, 0)
        v = await rd(dut, 1, O_IRQST)
        assert (v & 0x3F) == 1, hex(v)
        v = await rd(dut, 0, O_IRQST)
        assert (v & 0x3F) == 2, hex(v)
        v = await rd(dut, 0, O_STATUS)
        assert (v & 0x7) == 0, hex(v)
        v = await rd(dut, 1, O_STATUS)
        assert (v & 0xF) == 0, hex(v)
        await wait_state(dut, 0, 2)
        await wait_state(dut, 1, 2)


@cocotb.test()
async def test_arbitration(dut):
    await start(dut, rx=1)
    for ch in (0, 1):
        await wr(dut, ch, O_AMASK, 0xFFFFFFFF)
        await wr(dut, ch, O_MODE, 0)
    await wait_state(dut, 0, 2)
    await wait_state(dut, 1, 2)
    cases = [
        (0x123 << 18, 1, 0x122 << 18, 1, 0, 10),
        ((1 << 30) | (0x155 << 18), 0, 0x155 << 18, 1, 0, 11),
        ((1 << 30) | (0x2AA << 18) | (1 << 12), 0, (1 << 30) | (0x2AA << 18) | 3, 0, 0, 18),
        ((1 << 30) | 0x0ABCDEF, 2, (1 << 30) | (1 << 29) | 0x0ABCDEF, 2, 1, 31),
    ]
    D = [0x11223344, 0x55667788]
    for id0, dl0, id1, dl1, loser, alc in cases:
        fr = [(id0, dl0, D[0], 0), (id1, dl1, D[1], 0)]
        for ch in (0, 1):
            await load_tx(dut, ch, *fr[ch])
            await wr(dut, ch, O_IRQST, 0x3FF)
        await wr(dut, 1, O_CMD, 1)
        await wr(dut, 0, O_CMD, 1)
        for ch in (0, 1):
            await wait_reg(dut, A(ch, O_IRQST), 2, 2, 20000)
        await expect(dut, loser, O_ALC, alc)
        v = await rd(dut, loser, O_IRQST)
        assert (v & 0x10) == 0x10, "loser ALI " + hex(v)
        v = await rd(dut, 1 - loser, O_IRQST)
        assert (v & 0x10) == 0, "winner ALI " + hex(v)
        for ch in (0, 1):
            assert await rxcnt(dut, ch) == 1
            await check_rx_head(dut, ch, *fr[1 - ch])
            await wr(dut, ch, O_CMD, 4)
            await expect(dut, ch, O_ERR, 0)
            await expect(dut, ch, O_ECC, 0)
            v = await rd(dut, ch, O_IRQST)
            assert (v & 0x20) == 0, "no BEI"
        await wait_state(dut, 0, 2)
        await wait_state(dut, 1, 2)


@cocotb.test()
async def test_ack_error_to_passive_and_abort(dut):
    await start(dut, rx=1)
    await wr(dut, 0, O_BTR, FAST_BTR)
    await wr(dut, 0, O_MODE, 0)
    await load_tx(dut, 0, 0x456 << 18, 1, 0x3C, 0)
    await wr(dut, 0, O_CMD, 1)
    await wait_reg(dut, A(0, O_IRQST), 0x20, 0x20, 5000, step=8)
    await expect(dut, 0, O_ERR, 8)
    await expect(dut, 0, O_ECC, 0xC)
    await wait_reg(dut, A(0, O_ERR), 0xFFFFFFFF, 128, 40000)
    v = await rd(dut, 0, O_STATUS)
    assert (v & 0x71) == 0x31, hex(v)
    await ClockCycles(dut.PCLK, 3000)
    await expect(dut, 0, O_ERR, 128)
    await expect(dut, 0, O_ECC, 0xC)
    v = await rd(dut, 0, O_IRQST)
    assert (v & 0xE3) == 0xE0, hex(v)
    await wr(dut, 0, O_CMD, 2)
    await wait_reg(dut, A(0, O_IRQST), 4, 4, 3000, step=8)
    v = await rd(dut, 0, O_STATUS)
    assert (v & 0x7) == 0, hex(v)
    await expect(dut, 0, O_ERR, 128)
    await wait_state(dut, 0, 2, 3000)


@cocotb.test()
async def test_busoff_recovery(dut):
    await start(dut, rx=1)
    lows = [0]
    cocotb.start_soon(count_low(dut, dut.can0_tx_o, lows))
    await wr(dut, 0, O_BTR, FAST_BTR)
    await wr(dut, 0, O_ERR, 0x320100)
    await wr(dut, 0, O_IRQST, 0x3FF)
    await expect(dut, 0, O_IRQST, 0)
    t = Trk(dut)
    await t.begin()
    await t.write(A(0, O_MODE), 0)
    L = t.cyc
    await t.chk(A(0, O_STATUS), 0x950)
    await t.chk(A(0, O_RECOV), 0)
    await t.to(L + 5)
    await t.chk(A(0, O_RECOV), 0)
    await t.to(L + 6)
    await t.chk(A(0, O_RECOV), 1)
    await t.to(L + 222)
    await t.chk(A(0, O_RECOV), 0x0203)
    await t.to(L + 12668)
    await t.chk(A(0, O_STATUS), 0x950)
    await t.chk(A(0, O_ERR), 0x320100)
    await t.chk(A(0, O_RECOV), 0x7F0A)
    await t.chk(A(0, O_IRQST), 0)
    await t.to(L + 12669)
    await t.chk(A(0, O_STATUS), 0x200)
    await t.chk(A(0, O_ERR), 0)
    await t.chk(A(0, O_RECOV), 0)
    await t.chk(A(0, O_IRQST), 0)
    await t.to(L + 12670)
    await t.chk(A(0, O_IRQST), 0x140)
    assert lows[0] == 0


@cocotb.test()
async def test_injected_errors(dut):
    await start(dut, rx=1)
    await wr(dut, 0, O_MODE, 0)
    fr = (0x2AB << 18, 8, 0x5A, 0)
    st, idx = stuff(frame_unstuffed(*fr))
    cases = [(idx[15], 0x9, 8), (len(st), 0xB, 16)]
    for pos, ecc, tec in cases:
        await wait_state(dut, 0, 2)
        await wr(dut, 0, O_IRQST, 0x3FF)
        await load_tx(dut, 0, *fr)
        inj = cocotb.start_soon(drive_low(dut, pos))
        await wr(dut, 0, O_CMD, 1)
        await wait_reg(dut, A(0, O_IRQST), 0x20, 0x20, 5000, step=8)
        await wr(dut, 0, O_CMD, 2)
        await inj
        await expect(dut, 0, O_ECC, ecc)
        await expect(dut, 0, O_ERR, tec)
        await wait_reg(dut, A(0, O_IRQST), 4, 4, 3000, step=8)
        v = await rd(dut, 0, O_IRQST)
        assert (v & 0x12) == 0, hex(v)


@cocotb.test()
async def test_listen_only(dut):
    await start(dut, rx=1)
    lows1 = [0]
    cocotb.start_soon(count_low(dut, dut.can1_tx_o, lows1))
    await wr(dut, 1, O_AMASK, 0xFFFFFFFF)
    await wr(dut, 1, O_MODE, 3)
    await wr(dut, 1, O_MODE, 2)
    await wr(dut, 0, O_MODE, 0)
    await wait_state(dut, 0, 2)
    await wait_state(dut, 1, 2)
    await wr(dut, 1, O_CMD, 1)
    v = await rd(dut, 1, O_STATUS)
    assert (v & 1) == 0
    fr = ((1 << 30) | 0x13579BDF, 4, 0xC0FFEE11, 0)
    await load_tx(dut, 0, *fr)
    st, _ = stuff(frame_unstuffed(*fr))
    L = len(st)
    mon = cocotb.start_soon(monitor_frame(dut, L + 10))
    ack = cocotb.start_soon(drive_low(dut, L + 1, first=2, last=16))
    await wr(dut, 0, O_CMD, 1)
    tx, bus = await mon
    await ack
    assert tx[:L] == st
    assert bus[L + 1] == 0
    await wait_reg(dut, A(0, O_IRQST), 2, 2, 3000)
    assert await rxcnt(dut, 1) == 1
    await check_rx_head(dut, 1, *fr)
    await wr(dut, 1, O_CMD, 4)
    await expect(dut, 1, O_ERR, 0)
    await expect(dut, 0, O_ERR, 0)
    await wait_state(dut, 0, 2)
    await wait_state(dut, 1, 2)
    # no acknowledgement now: ACK error at ch0, form error at ch1
    await wr(dut, 0, O_IRQST, 0x3FF)
    await wr(dut, 1, O_IRQST, 0x3FF)
    await wr(dut, 0, O_CMD, 1)
    await wait_reg(dut, A(0, O_IRQST), 0x20, 0x20, 5000, step=8)
    await wr(dut, 0, O_CMD, 2)
    await expect(dut, 0, O_ECC, 0xC)
    await wait_reg(dut, A(0, O_IRQST), 4, 4, 3000, step=8)
    await wait_state(dut, 1, 2, 5000)
    await expect(dut, 1, O_ECC, 0x3)
    v = await rd(dut, 1, O_IRQST)
    assert (v & 0x21) == 0x20, hex(v)
    await expect(dut, 1, O_ERR, 0)
    assert await rxcnt(dut, 1) == 0
    await expect(dut, 0, O_ERR, 8)
    assert lows1[0] == 0, "listen-only channel drove the bus"
