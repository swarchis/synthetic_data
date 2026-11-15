import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_steps, get_sim_time

CLK_NS = 10
CH = (0x000, 0x100)
MODE, CMD, STATUS, BTR, ERRCNT, ECC, ALC, RECOV = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
IRQST, IRQEN, ACODE, AMASK = 0x20, 0x24, 0x28, 0x2C
TXID, TXDLC, TXD0, TXD1 = 0x30, 0x34, 0x38, 0x3C
RXID, RXDLC, RXD0, RXD1 = 0x40, 0x44, 0x48, 0x4C
RESET_VALS = [(MODE, 1), (CMD, 0), (STATUS, 0), (BTR, 0x2281), (ERRCNT, 0), (ECC, 0), (ALC, 0),
              (RECOV, 0), (IRQST, 0), (IRQEN, 0), (ACODE, 0), (AMASK, 0), (TXID, 0), (TXDLC, 0),
              (TXD0, 0), (TXD1, 0), (RXID, 0), (RXDLC, 0), (RXD0, 0), (RXD1, 0)]
FAST = 0x2280


# ----------------------------------------------------------------------------- helpers
def per():
    return get_sim_steps(CLK_NS, "ns")


async def init(dut):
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


async def to_time(t):
    d = t - get_sim_time()
    assert d >= 0, "testbench scheduling error"
    if d > 0:
        await Timer(d, "step")


async def edge_ref(dut):
    await RisingEdge(dut.PCLK)
    return get_sim_time()


async def apb_write_at(dut, t0, n, addr, data, watch=0):
    """APB write that takes effect at edge n (relative to the edge at time t0)."""
    P = per()
    await to_time(t0 + (n - 2) * P + (P * 6) // 10)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await Timer(P, "step")
    dut.PENABLE.value = 1
    await Timer(P, "step")
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    dut.PADDR.value = watch


async def set_watch(dut, t0, n, addr):
    P = per()
    await to_time(t0 + n * P + (P * 6) // 10)
    dut.PADDR.value = addr


async def probe(dut, t0, c):
    """PRDATA in cycle c (relative to the edge at time t0); leaves us in ReadOnly of cycle c."""
    P = per()
    await to_time(t0 + c * P - (P * 4) // 10)
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    return int(dut.PRDATA.value)


async def pulses(dut, t0, plist):
    """Drive can_rx_i dominant in cycles c0..c1-1 for each (c0, c1)."""
    P = per()
    for c0, c1 in plist:
        await to_time(t0 + c0 * P + (P * 6) // 10)
        dut.can_rx_i.value = 0
        await to_time(t0 + c1 * P + (P * 6) // 10)
        dut.can_rx_i.value = 1


async def recorder(dut, log, n=None):
    i = 0
    while n is None or i < n:
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        log.append((get_sim_time(), int(dut.can0_tx_o.value), int(dut.can1_tx_o.value)))
        i += 1


def low_runs(log, idx, tbase, P, thr=None):
    runs = []
    start = None
    for ent in log:
        c = (ent[0] - tbase + P // 4) // P
        if ent[idx] == 0:
            if start is None:
                start = c
        else:
            if start is not None:
                runs.append((start, c - start))
                start = None
    if start is not None:
        runs.append((start, -1))
    if thr is not None:
        runs = [r for r in runs if r[0] >= thr]
    return runs


async def wait_sof(dut, sig, limit):
    for _ in range(limit):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if int(sig.value) == 0:
            return get_sim_time()
    assert False, "no SOF seen on tx pin"


async def drive_bits(dut, bits, period=18):
    P = per()
    for bv in bits:
        dut.can_rx_i.value = bv
        await Timer(period * P, "step")
    dut.can_rx_i.value = 1


async def wait_irq(dut, ch, mask, max_cycles, step=16):
    n = 0
    while n < max_cycles:
        v = await apb_read(dut, CH[ch] + IRQST)
        if (v & mask) == mask:
            return v
        await ClockCycles(dut.PCLK, step)
        n += step + 3
    assert False, "timeout waiting for IRQST bits " + str(mask)


def timing(btr):
    q = (btr & 0x3F) + 1
    tseg1 = ((btr >> 6) & 7) + 1 + ((btr >> 9) & 7) + 1
    ps2 = (btr >> 12) & 7
    pseg2 = ps2 + 1 if ps2 >= 1 else 2
    return q * (1 + tseg1 + pseg2), q * (1 + tseg1)


def std(ident, rtr=0, low=0):
    return ((ident & 0x7FF) << 18) | (rtr << 29) | (low & 0x3FFFF)


def ext(base, extid, rtr=0):
    return (1 << 30) | (rtr << 29) | ((base & 0x7FF) << 18) | (extid & 0x3FFFF)


def crc15(bits):
    r = 0
    for bv in bits:
        nxt = bv ^ ((r >> 14) & 1)
        r = (r << 1) & 0x7FFF
        if nxt:
            r ^= 0x4599
    return r


def build(idw, dlc, d0=0, d1=0, crc_xor=0):
    """Stuffed bit list from SOF to end of CRC sequence (incl. trailing stuff bit) and tags."""
    ide = (idw >> 30) & 1
    rtr = (idw >> 29) & 1
    f = [(0, "sof")]
    for i in range(11):
        f.append(((idw >> (28 - i)) & 1, "id"))
    if ide:
        f.append((1, "srr"))
        f.append((1, "ide"))
        for i in range(18):
            f.append(((idw >> (17 - i)) & 1, "ext"))
        f.append((rtr, "rtr"))
        f.append((0, "r1"))
        f.append((0, "r0"))
    else:
        f.append((rtr, "rtr"))
        f.append((0, "ide"))
        f.append((0, "r0"))
    for i in range(4):
        f.append(((dlc >> (3 - i)) & 1, "dlc"))
    n = 0 if rtr else min(dlc, 8)
    data = ((d1 & 0xFFFFFFFF) << 32) | (d0 & 0xFFFFFFFF)
    for i in range(8 * n):
        f.append(((data >> (8 * (i // 8) + 7 - (i % 8))) & 1, "data"))
    crc = crc15([x[0] for x in f]) ^ crc_xor
    for i in range(15):
        f.append(((crc >> (14 - i)) & 1, "crc"))
    out = []
    tags = []
    run = 0
    last = None
    for bv, tg in f:
        out.append(bv)
        tags.append(tg)
        if bv == last:
            run += 1
        else:
            last = bv
            run = 1
        if run == 5:
            s = 1 - bv
            out.append(s)
            tags.append("stuff")
            last = s
            run = 1
    return out, tags


def expect_rx(idw, dlc, d0=0, d1=0):
    ide = (idw >> 30) & 1
    rtr = (idw >> 29) & 1
    rxid = (idw & 0x7FFFFFFF) if ide else (idw & 0x7FFC0000)
    n = 0 if rtr else min(dlc, 8)
    data = (((d1 & 0xFFFFFFFF) << 32) | (d0 & 0xFFFFFFFF)) & ((1 << (8 * n)) - 1)
    return (rxid, dlc & 0xF, data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF)


async def cfg_tx(dut, ch, frame):
    b = CH[ch]
    await apb_write(dut, b + TXID, frame[0])
    await apb_write(dut, b + TXDLC, frame[1])
    await apb_write(dut, b + TXD0, frame[2])
    await apb_write(dut, b + TXD1, frame[3])


async def read_rx(dut, ch):
    b = CH[ch]
    return (await apb_read(dut, b + RXID), await apb_read(dut, b + RXDLC),
            await apb_read(dut, b + RXD0), await apb_read(dut, b + RXD1))


async def check_rx(dut, ch, frame, tag=""):
    got = await read_rx(dut, ch)
    e = expect_rx(*frame)
    assert got == e, f"rx mismatch {tag}: got {got} expected {e}"


async def lb_setup(dut, ch, btr=FAST, mode=4):
    b = CH[ch]
    await apb_write(dut, b + MODE, mode | 1)
    await apb_write(dut, b + BTR, btr)
    await apb_write(dut, b + MODE, mode & 6)
    bt, _ = timing(btr)
    await ClockCycles(dut.PCLK, 11 * bt + 20)


async def lb_send(dut, ch, frame, timeout=6000):
    await cfg_tx(dut, ch, frame)
    await apb_write(dut, CH[ch] + CMD, 1)
    await wait_irq(dut, ch, 0x2, timeout)
    await ClockCycles(dut.PCLK, 45)
    irq = await apb_read(dut, CH[ch] + IRQST)
    await apb_write(dut, CH[ch] + IRQST, 0x3FF)
    return irq


# ----------------------------------------------------------------------------- registers
@cocotb.test()
async def test_reset_values(dut):
    await init(dut)
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    for ch in (0, 1):
        for off, val in RESET_VALS:
            got = await apb_read(dut, CH[ch] + off)
            assert got == val, f"reset value ch{ch} off {off}: {got}"
            assert int(dut.PREADY.value) == 1
    assert await apb_read(dut, 0x200) == 0x43414E02
    assert await apb_read(dut, 0x204) == 0
    for a in (0x208, 0x2FC, 0x300, 0x30C, 0x050, 0x0FC, 0x150, 0x1FC, 0xFF0C, 0x8000, 0x0400):
        assert await apb_read(dut, a) == 0, f"addr {a} should read 0"
    # bus activity in reset mode has no effect
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await ClockCycles(dut.PCLK, 60)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    for ch in (0, 1):
        for off, val in RESET_VALS:
            assert await apb_read(dut, CH[ch] + off) == val
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_register_access(dut):
    await init(dut)
    vals = {}
    for ch in (0, 1):
        b = CH[ch]
        k = 0x01010101 * (ch + 1)
        await apb_write(dut, b + IRQEN, 0xFFFFFFFF)
        assert await apb_read(dut, b + IRQEN) == 0x3FF
        await apb_write(dut, b + IRQEN, 0x155 << ch)
        await apb_write(dut, b + TXID, 0xFFFFFFFF)
        assert await apb_read(dut, b + TXID) == 0x7FFFFFFF
        await apb_write(dut, b + TXDLC, 0xFFFFFFFF)
        assert await apb_read(dut, b + TXDLC) == 0xF
        await apb_write(dut, b + BTR, 0xFFFFFFFF)
        assert await apb_read(dut, b + BTR) == 0x37FFF
        await apb_write(dut, b + ERRCNT, 0xFFFFFFFF)
        assert await apb_read(dut, b + ERRCNT) == 0x00FF01FF
        await apb_write(dut, b + ERRCNT, 0x00120034)
        assert await apb_read(dut, b + ERRCNT) == 0x00120034
        await apb_write(dut, b + ERRCNT, 0)
        assert await apb_read(dut, b + ERRCNT) == 0
        await apb_write(dut, b + MODE, 0xFFFFFFFF)
        assert await apb_read(dut, b + MODE) == 7
        await apb_write(dut, b + MODE, 3)
        assert await apb_read(dut, b + MODE) == 3
        await apb_write(dut, b + MODE, 5)
        assert await apb_read(dut, b + MODE) == 5
        await apb_write(dut, b + MODE, 1)
        assert await apb_read(dut, b + MODE) == 1
        vals[ch] = {IRQEN: (0x155 << ch) & 0x3FF, ACODE: 0xDEADBEEF ^ k, AMASK: 0x12345678 ^ k,
                    TXID: (0x5A5A5A5A ^ k) & 0x7FFFFFFF, TXDLC: 9 + ch, TXD0: 0xA5A5F00F ^ k,
                    TXD1: 0x0FF0C33C ^ k, BTR: 0x12B4C + ch}
        for off in (ACODE, AMASK, TXID, TXDLC, TXD0, TXD1, BTR):
            await apb_write(dut, b + off, vals[ch][off])
        for off in (STATUS, ECC, ALC, RECOV, RXID, RXDLC, RXD0, RXD1):
            await apb_write(dut, b + off, 0xFFFFFFFF)
            assert await apb_read(dut, b + off) == 0, f"read-only reg {off} changed"
        await apb_write(dut, b + CMD, 4)
        assert await apb_read(dut, b + CMD) == 0
        if ch == 0:
            for off, val in RESET_VALS:
                assert await apb_read(dut, CH[1] + off) == val, "channel 1 disturbed"
    for ch in (0, 1):
        for off in vals[ch]:
            got = await apb_read(dut, CH[ch] + off)
            assert got == vals[ch][off], f"ch{ch} reg {off}: {got}"
    # address decoding
    await apb_write(dut, 0xABCD0000 | (CH[0] + ACODE) | 3, 0x600DCAFE)
    assert await apb_read(dut, CH[0] + ACODE) == 0x600DCAFE
    assert await apb_read(dut, 0x55AA0000 | (CH[0] + ACODE) | 2) == 0x600DCAFE
    assert await apb_read(dut, CH[1] + ACODE) == vals[1][ACODE]
    await apb_write(dut, 0x00010000 | (CH[1] + AMASK) | 1, 0x0BADF00D)
    assert await apb_read(dut, 0xFFFF0000 | (CH[1] + AMASK) | 1) == 0x0BADF00D
    assert await apb_read(dut, CH[0] + AMASK) == vals[0][AMASK]
    for a in (0x300 + ACODE, 0x200 + ACODE, 0x8000 + ACODE, 0x8100 + ACODE, 0x1000 + ACODE,
              0x0400 + ACODE):
        await apb_write(dut, a, 0x11111111)
        assert await apb_read(dut, a) == 0
    assert await apb_read(dut, CH[0] + ACODE) == 0x600DCAFE
    assert await apb_read(dut, CH[1] + ACODE) == vals[1][ACODE]
    await apb_write(dut, 0x200, 0)
    assert await apb_read(dut, 0x200) == 0x43414E02
    s = await apb_read(dut, 0x204)
    await apb_write(dut, 0x204, 3 ^ s)
    assert await apb_read(dut, 0x204) == s
    await apb_write(dut, 0x050, 0xFFFFFFFF)
    assert await apb_read(dut, 0x050) == 0
    # behaviour outside reset mode
    for ch in (0, 1):
        b = CH[ch]
        await apb_write(dut, b + BTR, 0x2281)
        await apb_write(dut, b + MODE, 0)
        assert await apb_read(dut, b + MODE) == 0
        assert await apb_read(dut, b + STATUS) == 0x100
        await apb_write(dut, b + BTR, 0x1111)
        assert await apb_read(dut, b + BTR) == 0x2281
        await apb_write(dut, b + ERRCNT, 0x00010001)
        assert await apb_read(dut, b + ERRCNT) == 0
        await apb_write(dut, b + MODE, 6)
        assert await apb_read(dut, b + MODE) == 0
        await apb_write(dut, b + MODE, 7)
        assert await apb_read(dut, b + MODE) == 1
        assert await apb_read(dut, b + STATUS) == 0
        await apb_write(dut, b + MODE, 6)
        assert await apb_read(dut, b + MODE) == 6
        await apb_write(dut, b + MODE, 1)
        assert await apb_read(dut, b + MODE) == 7
        await apb_write(dut, b + MODE, 1)
        assert await apb_read(dut, b + MODE) == 1
        # ACODE/AMASK/IRQEN writable at any time
        await apb_write(dut, b + MODE, 0)
        await apb_write(dut, b + ACODE, 0x13572468)
        await apb_write(dut, b + AMASK, 0x24681357)
        await apb_write(dut, b + IRQEN, 0x2AA)
        assert await apb_read(dut, b + ACODE) == 0x13572468
        assert await apb_read(dut, b + AMASK) == 0x24681357
        assert await apb_read(dut, b + IRQEN) == 0x2AA
        await apb_write(dut, b + IRQEN, 0)
    await ClockCycles(dut.PCLK, 230)
    for ch in (0, 1):
        assert await apb_read(dut, CH[ch] + STATUS) == 0x200
        assert await apb_read(dut, CH[ch] + RECOV) == 0
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def test_apb_protocol(dut):
    await init(dut)
    a = CH[0] + ACODE
    # setup phase only (no PENABLE)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = a, 0xAAAAAAAA
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    # PENABLE without PSEL
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 1, 1
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    # read transfer with write data present
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 1, 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    assert await apb_read(dut, a) == 0
    assert await apb_read(dut, CH[1] + ACODE) == 0
    # combinational read without transfer
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x200
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x43414E02
    dut.PADDR.value = CH[1] + BTR
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0x2281
    dut.PADDR.value = CH[0] + MODE
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 1
    assert int(dut.PREADY.value) == 1
    # a proper write still works
    await apb_write(dut, a, 0x12345678)
    assert await apb_read(dut, a) == 0x12345678
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def test_errcnt_status_irq(dut):
    await init(dut)
    steps = [(95, 0x00, 0), (96, 0x10, 0x40), (127, 0x10, 0), (128, 0x30, 0x80), (255, 0x30, 0),
             (256, 0x50, 0x180), (511, 0x50, 0), (0, 0, 0x140), (95 << 16, 0, 0),
             (96 << 16, 0x10, 0x40), (128 << 16, 0x30, 0x80), ((255 << 16) | 256, 0x50, 0x180),
             ((255 << 16) | 255, 0x30, 0x180), ((127 << 16) | 127, 0x10, 0x80), (0, 0, 0x40)]
    for ch in (0, 1):
        b = CH[ch]
        for ec, st, irq in steps:
            await apb_write(dut, b + ERRCNT, ec)
            assert await apb_read(dut, b + ERRCNT) == ec
            got = await apb_read(dut, b + STATUS)
            assert got == st, f"STATUS for ERRCNT {ec}: {got}"
            got = await apb_read(dut, b + IRQST)
            assert got == irq, f"IRQST for ERRCNT {ec}: {got}"
            if irq:
                await apb_write(dut, b + IRQST, irq)
                assert await apb_read(dut, b + IRQST) == 0
            assert await apb_read(dut, CH[1 - ch] + IRQST) == 0
        # partial clear
        await apb_write(dut, b + ERRCNT, 256)
        assert await apb_read(dut, b + IRQST) == 0x140
        await apb_write(dut, b + IRQST, 0x100)
        assert await apb_read(dut, b + IRQST) == 0x40
        await apb_write(dut, b + IRQST, 0x40)
        await apb_write(dut, b + ERRCNT, 0)
        assert await apb_read(dut, b + IRQST) == 0x140
        await apb_write(dut, b + IRQST, 0x100)
        assert await apb_read(dut, b + IRQST) == 0x40
        # IRQ / IRQSUM
        assert int(dut.IRQ.value) == 0
        assert await apb_read(dut, 0x204) == 0
        await apb_write(dut, b + IRQEN, 0x3BF)
        assert await apb_read(dut, 0x204) == 0
        assert int(dut.IRQ.value) == 0
        await apb_write(dut, b + IRQEN, 0x40)
        assert await apb_read(dut, 0x204) == (1 << ch)
        assert int(dut.IRQ.value) == 1
        await apb_write(dut, b + IRQST, 0)
        assert await apb_read(dut, b + IRQST) == 0x40
        await apb_write(dut, b + IRQST, 0x3BF)
        assert await apb_read(dut, b + IRQST) == 0x40
        assert int(dut.IRQ.value) == 1
        await apb_write(dut, CH[1 - ch] + IRQST, 0x3FF)
        assert await apb_read(dut, b + IRQST) == 0x40
        await apb_write(dut, b + IRQST, 0x40)
        assert await apb_read(dut, b + IRQST) == 0
        assert await apb_read(dut, 0x204) == 0
        assert int(dut.IRQ.value) == 0
        await apb_write(dut, b + IRQEN, 0)
    # both channels together
    await apb_write(dut, CH[0] + ERRCNT, 100)
    await apb_write(dut, CH[1] + ERRCNT, 100 << 16)
    await apb_write(dut, CH[0] + IRQEN, 0x3FF)
    assert await apb_read(dut, 0x204) == 1
    await apb_write(dut, CH[1] + IRQEN, 0x3FF)
    assert await apb_read(dut, 0x204) == 3
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, CH[0] + IRQST, 0x3FF)
    assert await apb_read(dut, 0x204) == 2
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, CH[1] + IRQST, 0x3FF)
    assert await apb_read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_async_reset(dut):
    await init(dut)
    b = CH[0]
    await apb_write(dut, b + ACODE, 0xCAFEF00D)
    await apb_write(dut, b + TXID, std(0x0F0))
    await apb_write(dut, CH[1] + AMASK, 0x1234)
    await apb_write(dut, b + ERRCNT, 0x00600060)
    await apb_write(dut, b + IRQEN, 0x3FF)
    await apb_write(dut, b + MODE, 0)
    await apb_write(dut, b + CMD, 1)
    await wait_sof(dut, dut.can0_tx_o, 260)
    await FallingEdge(dut.PCLK)
    await Timer(2, "ns")
    assert int(dut.IRQ.value) == 1
    assert int(dut.can0_tx_o.value) == 0
    dut.PRESETn.value = 0
    dut.PADDR.value = b + IRQEN
    await Timer(1, "ns")
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    dut.PADDR.value = b + MODE
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 1
    dut.PADDR.value = b + ERRCNT
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = b + ACODE
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    for ch in (0, 1):
        for off, val in RESET_VALS:
            assert await apb_read(dut, CH[ch] + off) == val
    assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0


# ----------------------------------------------------------------------------- exact timing
async def integration_timing(dut, ch, btr):
    await init(dut)
    P = per()
    b = CH[ch]
    bt, sp0 = timing(btr)
    await apb_write(dut, b + BTR, btr)
    for watch in (RECOV, STATUS):
        await apb_write(dut, b + MODE, 1)
        tref = await edge_ref(dut)
        t0 = tref + 4 * P
        await apb_write_at(dut, tref, 4, b + MODE, 0, b + watch)
        end = sp0 + 10 * bt
        c = 1
        v = await probe(dut, t0, c)
        while True:
            if c < end:
                run = 0 if c < sp0 else (c - sp0) // bt + 1
                st = 0x100
            else:
                run = 0
                st = 0x200
            e = run if watch == RECOV else st
            assert v == e, f"cycle {c}: got {v} expected {e}"
            assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1
            if c >= end + 2 * bt:
                break
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            v = int(dut.PRDATA.value)
            c += 1


@cocotb.test()
async def test_integration_timing_default(dut):
    await integration_timing(dut, 0, 0x2281)


@cocotb.test()
async def test_integration_timing_ps2_zero(dut):
    await integration_timing(dut, 1, 0x00002)  # Q=3, PROP=1, PS1=1, PS2 field 0 -> 2


@cocotb.test()
async def test_integration_timing_wide(dut):
    await integration_timing(dut, 0, 0x30000 | (5 << 12) | (3 << 9) | (6 << 6) | 0)


@cocotb.test()
async def test_integration_dominant_restart(dut):
    """A long dominant level during integration restarts the count of 11 recessive bits."""
    await init(dut)
    b = CH[0]
    await apb_write(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 100)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await ClockCycles(dut.PCLK, 60)
    assert await apb_read(dut, b + RECOV) == 0
    assert await apb_read(dut, b + STATUS) == 0x100
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    await ClockCycles(dut.PCLK, 120)
    assert await apb_read(dut, b + STATUS) == 0x100
    r = await apb_read(dut, b + RECOV)
    assert 5 <= r <= 8, f"RUN {r}"
    await ClockCycles(dut.PCLK, 130)
    assert await apb_read(dut, b + STATUS) == 0x200
    assert await apb_read(dut, b + RECOV) == 0
    assert await apb_read(dut, b + IRQST) == 0
    assert await apb_read(dut, b + ERRCNT) == 0


async def lb_timeline(dut, ch, btr, mode, tec_init, frame):
    await init(dut)
    P = per()
    b = CH[ch]
    bt, sp0 = timing(btr)
    await apb_write(dut, b + MODE, mode | 1)
    await apb_write(dut, b + BTR, btr)
    await apb_write(dut, b + ERRCNT, tec_init)
    await apb_write(dut, b + AMASK, 0xFFFFFFFF)  # AUDIT: AMASK resets to 0 (all bits care) and ACODE to 0, so the default filter rejects this frame (spec 56, 257)
    await cfg_tx(dut, ch, frame)
    await apb_write(dut, b + IRQEN, 0x1)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, b + IRQST, 0x3FF)
    assert await apb_read(dut, b + IRQST) == 0
    tref = await edge_ref(dut)
    t0 = tref + 4 * P
    await apb_write_at(dut, tref, 4, b + MODE, mode & 6, b + STATUS)
    await apb_write_at(dut, t0, 5, b + CMD, 1, b + STATUS)
    bits, _ = build(*frame)
    S = len(bits)
    e_idle = sp0 + 10 * bt
    e_sofs = e_idle + bt
    e_eof6 = e_sofs + (S + 8) * bt
    e_eof7 = e_eof6 + bt
    e_int3 = e_eof7 + 3 * bt
    tec_after = tec_init - 1 if tec_init > 0 else 0
    susp = 128 <= tec_after < 256
    e_end = e_int3 + 8 * bt

    def exp(c):
        tec = tec_init if c < e_eof7 else tec_after
        v = 0
        if tec >= 96:
            v |= 0x10
        if 128 <= tec < 256:
            v |= 0x20
        if c < e_idle:
            st = 1
        elif c < e_sofs:
            st = 4
        elif c < e_eof7:
            st = 5
        elif c < e_int3:
            st = 6
        elif susp and c < e_end:
            st = 3
        else:
            st = 2
        v |= st << 8
        if 5 <= c < e_eof7:
            v |= 1
        if e_idle <= c < e_eof7:
            v |= 2
        if e_idle <= c < e_int3:
            v |= 8
        if c >= e_eof6:
            v |= 0x1000
        return v

    pts = {7, 8, e_end + 5, e_end + 2 * bt}
    for e in (e_idle, e_sofs, e_eof6, e_eof7, e_int3, e_end):
        pts.update((e - 1, e, e + 1))
    for k in range(0, S + 9, 7):
        pts.add(e_sofs + k * bt + 3)
    for c in sorted(pts):
        v = await probe(dut, t0, c)
        assert v == exp(c), f"STATUS at cycle {c}: got {v} expected {exp(c)}"
        assert int(dut.IRQ.value) == (1 if c >= e_eof6 else 0), f"IRQ at cycle {c}"
        assert int(dut.can0_tx_o.value) == 1 and int(dut.can1_tx_o.value) == 1
    irq = 3
    if (tec_init >= 96) != (tec_after >= 96):
        irq |= 0x40
    if (128 <= tec_init < 256) != (128 <= tec_after < 256):
        irq |= 0x80
    assert await apb_read(dut, b + IRQST) == irq
    assert await apb_read(dut, b + ERRCNT) == tec_after
    assert await apb_read(dut, b + ECC) == 0
    assert await apb_read(dut, b + ALC) == 0
    await check_rx(dut, ch, frame)
    assert await apb_read(dut, 0x204) == (1 << ch)
    for off, val in RESET_VALS:
        assert await apb_read(dut, CH[1 - ch] + off) == val


@cocotb.test()
async def test_lb_timeline_default(dut):
    await lb_timeline(dut, 0, 0x2281, 4, 0, (std(0x123, 0, 0x2ABCD), 3, 0x11C3A55A, 0xFFFFFFFF))


@cocotb.test()
async def test_lb_timeline_ext_passive(dut):
    await lb_timeline(dut, 1, 0x10442, 4, 200, (ext(0x5A7, 0x1E0F3), 12, 0x00FF7E81, 0xF00F1234))


@cocotb.test()
async def test_lb_timeline_fast_ep_boundary(dut):
    await lb_timeline(dut, 0, FAST, 4, 128, (ext(0x0F0, 0x3FFFF, 1), 5, 0xFFFFFFFF, 0xFFFFFFFF))


@cocotb.test()
async def test_lb_timeline_listen_bit_set(dut):
    btr = (7 << 12) | (7 << 9) | (7 << 6)
    await lb_timeline(dut, 1, btr, 6, 96, (std(0x7C1, 1), 0, 0x12345678, 0))


async def tx_wave(dut, sjwf, x, shift, frame):
    await init(dut)
    P = per()
    b = CH[0]
    btr = 0x2281 | (sjwf << 16)
    bt, sp0 = timing(btr)
    await apb_write(dut, b + BTR, btr)
    await cfg_tx(dut, 0, frame)
    await apb_write(dut, b + IRQEN, 0x2)
    tref = await edge_ref(dut)
    t0 = tref + 4 * P
    await apb_write_at(dut, tref, 4, b + MODE, 0, b + STATUS)
    await apb_write_at(dut, t0, 5, b + CMD, 1, b + STATUS)
    bits, _ = build(*frame)
    S = len(bits)
    sof = 11 * bt
    a = sof + (S + 1) * bt
    e_txi = sof + sp0 + (S + 9) * bt + shift
    cocotb.start_soon(pulses(dut, t0, [(a + x, a + bt)]))
    c = 6
    await probe(dut, t0, c)
    end = e_txi + 3 * bt
    while True:
        k = (c - sof) // bt if c >= sof else -1
        e = bits[k] if 0 <= k < S else 1
        assert int(dut.can0_tx_o.value) == e, f"tx pin at cycle {c} (bit {k})"
        assert int(dut.can1_tx_o.value) == 1
        assert int(dut.IRQ.value) == (1 if c >= e_txi else 0), f"IRQ at cycle {c}"
        if c == e_txi - 1:
            assert int(dut.PRDATA.value) == 0x50B
        if c == e_txi:
            assert int(dut.PRDATA.value) == 0x608
        if c >= end:
            break
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        c += 1
    await ClockCycles(dut.PCLK, 4 * bt)
    assert await apb_read(dut, b + STATUS) == 0x200
    assert await apb_read(dut, b + IRQST) == 0x2
    assert await apb_read(dut, b + ERRCNT) == 0
    assert await apb_read(dut, b + ECC) == 0
    assert await apb_read(dut, b + RXID) == 0
    assert await apb_read(dut, 0x204) == 1


@cocotb.test()
async def test_tx_wave_ack_aligned(dut):
    await tx_wave(dut, 0, -1, 0, (std(0x2C5, 0, 0x3FFFF), 4, 0x00FF00F0, 0x55AA55AA))


@cocotb.test()
async def test_tx_wave_ack_resync_limited(dut):
    await tx_wave(dut, 0, 3, 2, (ext(0x000, 0x00001), 8, 0x01020304, 0xF8000001))


@cocotb.test()
async def test_tx_wave_ack_resync_within_sjw(dut):
    await tx_wave(dut, 2, 3, 4, (std(0x7FF, 1), 15, 0, 0))


@cocotb.test()
async def test_tx_wave_ack_resync_sjw3_limited(dut):
    await tx_wave(dut, 2, 7, 6, (ext(0x7FF, 0x3FFFF, 1), 1, 0, 0))


@cocotb.test()
async def test_tx_wave_ack_resync_e1(dut):
    await tx_wave(dut, 3, 1, 2, (std(0x555), 9, 0xDEADBEEF, 0x0BADF00D))


# ----------------------------------------------------------------------------- loopback function
@cocotb.test()
async def test_lb_fifo(dut):
    await init(dut)
    ch = 1
    b = CH[ch]
    rng = random.Random(1234)

    def rnd_frame():
        ide = rng.randint(0, 1)
        rtr = 1 if rng.random() < 0.25 else 0
        return (rng.getrandbits(29) | (rtr << 29) | (ide << 30), rng.randint(0, 15),
                rng.getrandbits(32), rng.getrandbits(32))

    fr = [rnd_frame() for _ in range(10)]
    fr[1] = (std(0x100, 0, 0x155), 8, 0x04030201, 0x08070605)
    fr[2] = (ext(0x7FF, 0x3FFFF), 15, 0xFFFFFFFF, 0xFFFFFFFF)
    fr[3] = (std(0x000, 1), 7, 0xFFFFFFFF, 0xFFFFFFFF)
    await apb_write(dut, b + AMASK, 0xFFFFFFFF)
    await lb_setup(dut, ch)
    for i in range(4):
        irq = await lb_send(dut, ch, fr[i])
        assert irq == 3, f"IRQST after frame {i}: {irq}"
        assert await apb_read(dut, b + STATUS) == (((i + 1) << 12) | 0x200)
        await check_rx(dut, ch, fr[0], "head")
    irq = await lb_send(dut, ch, fr[4])
    assert irq == 0xA, f"overrun IRQST {irq}"
    assert await apb_read(dut, b + STATUS) == 0x4200
    await check_rx(dut, ch, fr[0], "head after overrun")
    for i in range(1, 4):
        await apb_write(dut, b + CMD, 4)
        assert await apb_read(dut, b + STATUS) == (((4 - i) << 12) | 0x200)
        await check_rx(dut, ch, fr[i], "pop")
    await apb_write(dut, b + CMD, 4)
    assert await apb_read(dut, b + STATUS) == 0x200
    assert await read_rx(dut, ch) == (0, 0, 0, 0)
    await apb_write(dut, b + CMD, 4)
    assert await apb_read(dut, b + STATUS) == 0x200
    assert await read_rx(dut, ch) == (0, 0, 0, 0)
    order = [5, 6, 7, 8]
    for i in order:
        irq = await lb_send(dut, ch, fr[i])
        assert irq == 3
    assert await apb_read(dut, b + STATUS) == 0x4200
    for n, i in enumerate(order):
        await check_rx(dut, ch, fr[i], "second round")
        await apb_write(dut, b + CMD, 4)
        assert await apb_read(dut, b + STATUS) == (((3 - n) << 12) | 0x200)
    assert await apb_read(dut, b + ERRCNT) == 0
    assert await apb_read(dut, b + ECC) == 0
    assert await apb_read(dut, CH[0] + STATUS) == 0
    assert int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def test_lb_filter(dut):
    await init(dut)
    ch = 0
    b = CH[ch]
    await lb_setup(dut, ch)
    fs = (std(0x35A, 0, 0x2F0F1), 2, 0xA1B2, 0)
    fr = (std(0x35A, 1, 0), 2, 0, 0)
    fe = (ext(0x35A, 0x2F0F1), 1, 0x77, 0)
    rs = expect_rx(*fs)[0]
    re_ = expect_rx(*fe)[0]
    cases = [
        (rs, 0, fs, True),
        (rs ^ (1 << 18), 0, fs, False),
        (rs ^ (1 << 18), 1 << 18, fs, True),
        (rs ^ (1 << 28), 0, fs, False),
        (rs ^ (1 << 28), 1 << 28, fs, True),
        (rs, 0, fr, False),
        (rs, 1 << 29, fr, True),
        (rs | (1 << 29), 0, fr, True),
        (rs, 0, fe, False),
        (rs, (1 << 30) | 0x3FFFF, fe, True),
        (rs | (1 << 31), 0, fs, False),
        (rs | (1 << 31), 1 << 31, fs, True),
        (rs | 0x2F0F1, 0, fs, False),
        (rs | 1, 0, fs, False),
        (re_, 0, fe, True),
        (re_ ^ 1, 0, fe, False),
        (re_ ^ (1 << 17), 0, fe, False),
        (re_ ^ (1 << 17), 1 << 17, fe, True),
        (0x5A5A5A5A, 0xFFFFFFFF, fe, True),
        (0, 0x7FFFFFFF, fs, True),
        (0, 0xFFFFFFFF ^ (1 << 20), fs, True),  # AUDIT: bit 20 of the received word 0x0D680000 (0x35A << 18) is 0, matching ACODE bit 20 = 0 (spec 257)
    ]
    for i, (ac, am, f, acc) in enumerate(cases):
        await apb_write(dut, b + ACODE, ac)
        await apb_write(dut, b + AMASK, am)
        irq = await lb_send(dut, ch, f)
        st = await apb_read(dut, b + STATUS)
        if acc:
            assert irq == 3, f"case {i}: IRQST {irq}"
            assert st == 0x1200, f"case {i}: STATUS {st}"
            await check_rx(dut, ch, f, "filter case " + str(i))
            await apb_write(dut, b + CMD, 4)
        else:
            assert irq == 2, f"case {i}: IRQST {irq}"
            assert st == 0x200, f"case {i}: STATUS {st}"
            assert await read_rx(dut, ch) == (0, 0, 0, 0)
    assert await apb_read(dut, b + ERRCNT) == 0


@cocotb.test()
async def test_lb_exact_edges(dut):
    await init(dut)
    P = per()
    b = CH[0]
    bt, sp0 = timing(FAST)
    fa = (std(0x4D2), 2, 0xBEEF, 0)
    rxa = expect_rx(*fa)[0]
    await apb_write(dut, b + MODE, 5)
    await apb_write(dut, b + BTR, FAST)
    await apb_write(dut, b + ACODE, rxa)
    tref = await edge_ref(dut)
    t0 = tref + 4 * P
    await apb_write_at(dut, tref, 4, b + MODE, 4, b + STATUS)

    async def wr(n, off, val, watch=STATUS):
        await apb_write_at(dut, t0, n, b + off, val, b + watch)

    async def pr(c):
        return await probe(dut, t0, c)

    async def send_at(w, frame):
        await wr(w - 8, TXID, frame[0])
        await wr(w - 6, TXDLC, frame[1])
        await wr(w - 4, TXD0, frame[2])
        await wr(w - 2, TXD1, frame[3])
        await wr(w, CMD, 1)
        S = len(build(*frame)[0])
        e_dec = sp0 + bt * ((w + 1 - sp0 + bt - 1) // bt)
        e_sofs = e_dec + bt
        return e_sofs + (S + 8) * bt, e_sofs + (S + 9) * bt, e_sofs + (S + 12) * bt

    # 1: ACODE written at the EOF6 edge uses old value; W1C at the set edge leaves the bit set
    e6, e7, e3 = await send_at(110, fa)
    await wr(e6, ACODE, rxa ^ (1 << 20), IRQST)
    await wr(e7, IRQST, 0x2, IRQST)
    assert await pr(e7 + 1) == 0x3
    await wr(e7 + 3, IRQST, 0x2, IRQST)
    assert await pr(e7 + 4) == 0x1
    await wr(e7 + 6, IRQST, 0x3FF, STATUS)
    assert await pr(e3 + 2) == 0x1200
    # 2: now rejected (also when a matching ACODE is written at the EOF6 edge); TXREQ at success
    e6, e7, e3 = await send_at(e3 + 20, fa)
    await wr(e6, ACODE, rxa, STATUS)
    await wr(e7, CMD, 1, STATUS)
    assert await pr(e7 + 2) == 0x1608
    assert await pr(e3 + 30) == 0x1200
    await set_watch(dut, t0, e3 + 31, b + IRQST)
    assert await pr(e3 + 33) == 0x2
    # 3: accepted again; TX buffer write at the success edge is ignored
    await wr(e3 + 38, IRQST, 0x3FF, STATUS)
    e6, e7, e3 = await send_at(e3 + 50, fa)
    xid = ext(0x111, 0x2222)
    await wr(e7, TXID, xid, TXID)
    assert await pr(e7 + 1) == fa[0]
    await wr(e7 + 3, TXID, xid, TXID)
    assert await pr(e7 + 4) == xid
    await set_watch(dut, t0, e7 + 4, b + IRQST)
    assert await pr(e7 + 6) == 0x3
    await set_watch(dut, t0, e3, b + STATUS)
    assert await pr(e3 + 2) == 0x2200
    # 4: pop at the push edge with an empty FIFO
    await wr(e3 + 10, CMD, 4)
    await wr(e3 + 13, CMD, 4)
    assert await pr(e3 + 14) == 0x200
    await wr(e3 + 16, AMASK, 0xFFFFFFFF)
    fb = (ext(0x1A5, 0x0C0DE), 3, 0x00332211, 0)
    e6, e7, e3 = await send_at(e3 + 40, fb)
    await wr(e6, CMD, 4, STATUS)
    assert await pr(e6 + 1) == 0x150B
    assert await pr(e3 + 2) == 0x1200
    # 5: pop at the push edge with a full FIFO
    fc = (std(0x301), 1, 0xC1, 0)
    fd = (std(0x302, 1), 4, 0, 0)
    fe = (ext(0x303, 0x00303), 0, 0, 0)
    ff = (std(0x304), 8, 0x44332211, 0x88776655)
    n = 1
    for f in (fc, fd, fe):
        e6, e7, e3 = await send_at(e3 + 20, f)
        n += 1
        assert await pr(e3 + 2) == ((n << 12) | 0x200)
    await wr(e3 + 6, IRQST, 0x3FF, STATUS)
    e6, e7, e3 = await send_at(e3 + 20, ff)
    await wr(e6, CMD, 4, STATUS)
    assert await pr(e6 + 1) == 0x450B
    await set_watch(dut, t0, e7 + 1, b + IRQST)
    assert await pr(e7 + 3) == 0x3
    await ClockCycles(dut.PCLK, 45)
    for i, f in enumerate((fc, fd, fe, ff)):
        assert await apb_read(dut, b + STATUS) == (((4 - i) << 12) | 0x200)
        await check_rx(dut, 0, f, "push+pop")
        await apb_write(dut, b + CMD, 4)
    assert await apb_read(dut, b + STATUS) == 0x200
    assert await apb_read(dut, b + ERRCNT) == 0
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def test_lb_abort_and_cmds(dut):
    await init(dut)
    ch = 0
    b = CH[ch]
    f1 = (std(0x0AB), 1, 0x5A, 0)
    await apb_write(dut, b + AMASK, 0xFFFFFFFF)
    await apb_write(dut, b + CMD, 1)          # ignored in reset mode
    assert await apb_read(dut, b + STATUS) == 0
    await lb_setup(dut, ch)
    assert await apb_read(dut, b + STATUS) == 0x200
    await apb_write(dut, b + CMD, 2)          # abort without request: ignored
    await ClockCycles(dut.PCLK, 3)
    assert await apb_read(dut, b + IRQST) == 0
    await cfg_tx(dut, ch, f1)
    await apb_write(dut, b + CMD, 3)          # TXREQ + ABORT: abort ignored
    await wait_irq(dut, ch, 0x2, 3000)
    await ClockCycles(dut.PCLK, 45)
    assert await apb_read(dut, b + IRQST) == 3
    assert await apb_read(dut, b + STATUS) == 0x1200
    await apb_write(dut, b + IRQST, 0x3FF)
    # abort while busy: frame completes, no ABI
    await apb_write(dut, b + CMD, 1)
    await ClockCycles(dut.PCLK, 30)
    await apb_write(dut, b + CMD, 2)
    assert (await apb_read(dut, b + STATUS)) & 0xF == 0xF
    # transmit buffer locked while TXREQ = 1
    await apb_write(dut, b + TXID, 0x7FFFFFFF)
    await apb_write(dut, b + TXDLC, 0xF)
    await apb_write(dut, b + TXD0, 0xFFFFFFFF)
    await apb_write(dut, b + TXD1, 0xFFFFFFFF)
    assert await apb_read(dut, b + TXID) == f1[0]
    assert await apb_read(dut, b + TXDLC) == f1[1]
    assert await apb_read(dut, b + TXD0) == f1[2]
    assert await apb_read(dut, b + TXD1) == f1[3]
    await wait_irq(dut, ch, 0x2, 3000)
    await ClockCycles(dut.PCLK, 45)
    assert await apb_read(dut, b + IRQST) == 3
    assert await apb_read(dut, b + STATUS) == 0x2200
    await apb_write(dut, b + IRQST, 0x3FF)
    # RXPOP + TXREQ in one write
    await apb_write(dut, b + CMD, 5)
    st = await apb_read(dut, b + STATUS)
    assert (st >> 12) == 1 and (st & 1) == 1, f"STATUS {st}"
    await wait_irq(dut, ch, 0x2, 3000)
    await ClockCycles(dut.PCLK, 45)
    assert await apb_read(dut, b + STATUS) == 0x2200
    await check_rx(dut, ch, f1)
    # reset mode: TXREQ ignored, FIFO kept, RXPOP works
    await apb_write(dut, b + MODE, 5)
    assert await apb_read(dut, b + STATUS) == 0x2000
    await apb_write(dut, b + CMD, 1)
    assert await apb_read(dut, b + STATUS) == 0x2000
    await apb_write(dut, b + CMD, 4)
    assert await apb_read(dut, b + STATUS) == 0x1000
    await check_rx(dut, ch, f1)
    assert await apb_read(dut, b + IRQST) == 3
    # listen-only: TXREQ ignored
    await apb_write(dut, b + MODE, 3)
    await apb_write(dut, b + MODE, 2)
    await apb_write(dut, b + CMD, 1)
    assert await apb_read(dut, b + STATUS) == 0x1100
    await ClockCycles(dut.PCLK, 140)
    await apb_write(dut, b + CMD, 1)
    assert await apb_read(dut, b + STATUS) == 0x1200
    await ClockCycles(dut.PCLK, 60)
    assert await apb_read(dut, b + STATUS) == 0x1200
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def test_lb_ignores_bus(dut):
    await init(dut)
    b = CH[0]
    f = (ext(0x321, 0x12345), 6, 0x89ABCDEF, 0x4567)
    await apb_write(dut, b + AMASK, 0xFFFFFFFF)
    await apb_write(dut, b + ERRCNT, 5)
    await lb_setup(dut, 0)
    log = []
    cocotb.start_soon(recorder(dut, log))
    await cfg_tx(dut, 0, f)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await apb_write(dut, b + CMD, 1)
    await wait_irq(dut, 0, 0x2, 4000)
    await ClockCycles(dut.PCLK, 45)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    assert await apb_read(dut, b + IRQST) == 3
    assert await apb_read(dut, b + STATUS) == 0x1200
    assert await apb_read(dut, b + ERRCNT) == 4
    await check_rx(dut, 0, f)
    assert all(e[1] == 1 and e[2] == 1 for e in log)


# ----------------------------------------------------------------------------- reception from pin
async def rx_frame(dut, frame, rec0):
    await init(dut)
    P = per()
    await apb_write(dut, CH[0] + ERRCNT, rec0 << 16)
    await apb_write(dut, CH[0] + AMASK, 0xFFFFFFFF)  # AUDIT: AMASK resets to 0 (all bits care) and ACODE to 0, so the default filter rejects this frame (spec 56, 257)
    await apb_write(dut, CH[1] + AMASK, 0xFFFFFFFF)
    await apb_write(dut, CH[1] + MODE, 3)
    await apb_write(dut, CH[1] + ERRCNT, 5 << 16)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, CH[0] + IRQST, 0x3FF)
    await apb_write(dut, CH[1] + IRQST, 0x3FF)
    await apb_write(dut, CH[0] + MODE, 0)
    await apb_write(dut, CH[1] + MODE, 2)
    await ClockCycles(dut.PCLK, 260)

    def flags(r):
        return (0x10 if r >= 96 else 0) | (0x20 if r >= 128 else 0)

    assert await apb_read(dut, CH[0] + STATUS) == (0x200 | flags(rec0))
    assert await apb_read(dut, CH[1] + STATUS) == 0x200
    assert await apb_read(dut, CH[1] + MODE) == 2
    await apb_write(dut, CH[1] + CMD, 1)
    assert await apb_read(dut, CH[1] + STATUS) == 0x200
    bits, _ = build(*frame)
    S = len(bits)
    log = []
    cocotb.start_soon(recorder(dut, log))
    await FallingEdge(dut.PCLK)
    ts = get_sim_time()
    await drive_bits(dut, bits + [1] * 13)
    await ClockCycles(dut.PCLK, 40)
    tb = ts - P // 2
    r0 = low_runs(log, 1, tb, P)
    assert r0 in ([(18 * (S + 1) + 1, 18)], [(18 * (S + 1) + 2, 18)]), f"ACK runs {r0}"
    assert low_runs(log, 2, tb, P) == []
    rec1 = rec0 - 1 if 1 <= rec0 <= 127 else (120 if rec0 >= 128 else 0)
    irq0 = 1
    if (rec0 >= 96) != (rec1 >= 96):
        irq0 |= 0x40
    if (rec0 >= 128) != (rec1 >= 128):
        irq0 |= 0x80
    assert await apb_read(dut, CH[0] + IRQST) == irq0
    assert await apb_read(dut, CH[1] + IRQST) == 1
    assert await apb_read(dut, CH[0] + ERRCNT) == (rec1 << 16)
    assert await apb_read(dut, CH[1] + ERRCNT) == (5 << 16)
    assert await apb_read(dut, CH[0] + STATUS) == (0x1200 | flags(rec1))
    assert await apb_read(dut, CH[1] + STATUS) == 0x1200
    for ch in (0, 1):
        await check_rx(dut, ch, frame)
        assert await apb_read(dut, CH[ch] + ECC) == 0


@cocotb.test()
async def test_rx_frame_std(dut):
    await rx_frame(dut, (std(0x6A3), 3, 0x00C0FFEE, 0), 5)


@cocotb.test()
async def test_rx_frame_ext_passive_receiver(dut):
    await rx_frame(dut, (ext(0x155, 0x2AAAA), 8, 0x10203040, 0x8090A0B0), 200)


@cocotb.test()
async def test_rx_frame_remote(dut):
    await rx_frame(dut, (std(0x7F0, 1), 13, 0, 0), 0)


@cocotb.test()
async def test_rx_frame_rec1(dut):
    await rx_frame(dut, (ext(0x000, 0x00000, 1), 0, 0, 0), 1)


async def rx_err(dut, kind):
    await init(dut)
    P = per()
    b = CH[0]
    frame = (std(0x2B3, 0, 0x155), 2, 0xC3A5, 0)
    frame2 = (ext(0x0C4, 0x31234), 1, 0x99, 0)
    bits, _ = build(*frame)
    S = len(bits)
    mode = 2 if kind == "listen_stuff" else 0
    rec0 = 130 if kind == "passive_stuff" else 0
    await apb_write(dut, b + ERRCNT, rec0 << 16)
    await apb_write(dut, b + AMASK, 0xFFFFFFFF)  # AUDIT: AMASK resets to 0 (all bits care) and ACODE to 0, so the default filter rejects this frame (spec 56, 257)
    await apb_write(dut, b + MODE, mode | 1)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, b + IRQST, 0x3FF)
    await apb_write(dut, b + MODE, mode)
    await ClockCycles(dut.PCLK, 260)
    log = []
    cocotb.start_soon(recorder(dut, log))
    await FallingEdge(dut.PCLK)
    ts = get_sim_time()
    stored = []
    if kind in ("stuff_112", "stuff_231", "stuff_360", "listen_stuff", "passive_stuff"):
        rel = {"stuff_231": 231, "stuff_360": 360}.get(kind, 112)
        await drive_bits(dut, [0], rel)
        active = kind.startswith("stuff")
        exp = [(108, 108)] if active else []
        rec = {"stuff_112": 1, "stuff_231": 9, "stuff_360": 17, "listen_stuff": 0,
               "passive_stuff": 131}[kind]
        ecc, irq = 2, 0x20
    elif kind == "crc":
        bad, _ = build(frame[0], frame[1], frame[2], frame[3], 0x0001)
        await drive_bits(dut, bad + [1] * 13)
        exp = [(18 * (len(bad) + 3), 108)]
        rec, ecc, irq = 1, 5, 0x20
    elif kind == "form_crcdel":
        await drive_bits(dut, bits + [0] + [1] * 12)
        exp = [(18 * (S + 1), 108)]
        rec, ecc, irq = 1, 3, 0x20
    elif kind == "form_eof3":
        await drive_bits(dut, bits + [1, 1, 1, 1, 1, 0] + [1] * 8)
        exp = [(18 * (S + 1), 18), (18 * (S + 6), 108)]
        rec, ecc, irq = 1, 3, 0x20
    elif kind in ("ovl_eof7", "ovl_int1", "ovl_int2"):
        n1 = {"ovl_eof7": 9, "ovl_int1": 10, "ovl_int2": 11}[kind]
        await drive_bits(dut, bits + [1] * n1 + [0] + [1] * 4)
        exp = [(18 * (S + 1), 18), (18 * (S + n1 + 1), 108)]
        rec, ecc, irq = 0, 0, 0x201
        stored = [frame]
    else:  # sof_int3
        bits2, _ = build(*frame2)
        await drive_bits(dut, bits + [1] * 12 + bits2 + [1] * 13)
        exp = [(18 * (S + 1), 18), (18 * (S + 12 + len(bits2) + 1), 18)]
        rec, ecc, irq = 0, 0, 0x1
        stored = [frame, frame2]
    await ClockCycles(dut.PCLK, 18 * 22)
    tb = ts - P // 2
    runs = low_runs(log, 1, tb, P)
    ok = False
    for d in (1, 2):
        if runs == [(o + d, ln) for o, ln in exp]:
            ok = True
    assert ok, f"{kind}: tx low runs {runs}, expected offsets {exp}"
    assert low_runs(log, 2, tb, P) == []
    assert await apb_read(dut, b + ERRCNT) == (rec << 16), kind
    assert await apb_read(dut, b + ECC) == ecc, kind
    assert await apb_read(dut, b + IRQST) == irq, kind
    assert await apb_read(dut, b + ALC) == 0
    st = (len(stored) << 12) | 0x200 | (0x30 if rec >= 128 else 0)
    assert await apb_read(dut, b + STATUS) == st, kind
    for f in stored:
        await check_rx(dut, 0, f, kind)
        await apb_write(dut, b + CMD, 4)
    assert await read_rx(dut, 0) == (0, 0, 0, 0)


@cocotb.test()
async def test_rx_stuff_error(dut):
    await rx_err(dut, "stuff_112")


@cocotb.test()
async def test_rx_stuff_error_dominant_after_flag(dut):
    await rx_err(dut, "stuff_231")


@cocotb.test()
async def test_rx_stuff_error_8_dominant_after_flag(dut):
    await rx_err(dut, "stuff_360")


@cocotb.test()
async def test_rx_stuff_error_listen(dut):
    await rx_err(dut, "listen_stuff")


@cocotb.test()
async def test_rx_stuff_error_passive(dut):
    await rx_err(dut, "passive_stuff")


@cocotb.test()
async def test_rx_crc_error(dut):
    await rx_err(dut, "crc")


@cocotb.test()
async def test_rx_form_crc_delim(dut):
    await rx_err(dut, "form_crcdel")


@cocotb.test()
async def test_rx_form_eof3(dut):
    await rx_err(dut, "form_eof3")


@cocotb.test()
async def test_rx_overload_eof7(dut):
    await rx_err(dut, "ovl_eof7")


@cocotb.test()
async def test_rx_overload_int1(dut):
    await rx_err(dut, "ovl_int1")


@cocotb.test()
async def test_rx_overload_int2(dut):
    await rx_err(dut, "ovl_int2")


@cocotb.test()
async def test_rx_sof_in_int3(dut):
    await rx_err(dut, "sof_int3")


async def rx_drift(dut, period):
    await init(dut)
    b = CH[1]
    btr = 3 | (2 << 6) | (1 << 9) | (7 << 12) | (3 << 16)
    frame = (std(0x0F8, 0, 0), 2, 0x1F00, 0)
    await apb_write(dut, b + BTR, btr)
    await apb_write(dut, b + AMASK, 0xFFFFFFFF)  # AUDIT: AMASK resets to 0 (all bits care) and ACODE to 0, so the default filter rejects this frame (spec 56, 257)
    await apb_write(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 720)
    assert await apb_read(dut, b + STATUS) == 0x200
    bits, _ = build(*frame)
    await FallingEdge(dut.PCLK)
    await drive_bits(dut, bits + [1] * 14, period)
    await ClockCycles(dut.PCLK, 120)
    assert await apb_read(dut, b + IRQST) == 1
    assert await apb_read(dut, b + ERRCNT) == 0
    assert await apb_read(dut, b + ECC) == 0
    assert await apb_read(dut, b + STATUS) == 0x1200
    await check_rx(dut, 1, frame)
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def test_rx_resync_slow_sender(dut):
    await rx_drift(dut, 57)


@cocotb.test()
async def test_rx_resync_fast_sender(dut):
    await rx_drift(dut, 55)


# ----------------------------------------------------------------------------- two channels
async def setup_two(dut):
    await init(dut)
    await apb_write(dut, CH[0] + AMASK, 0xFFFFFFFF)  # AUDIT: AMASK resets to 0 (all bits care) and ACODE to 0, so the default filter rejects this frame (spec 56, 257)
    await apb_write(dut, CH[1] + AMASK, 0xFFFFFFFF)
    await apb_write(dut, CH[0] + MODE, 0)
    await apb_write(dut, CH[1] + MODE, 0)
    await ClockCycles(dut.PCLK, 260)
    for ch in (0, 1):
        assert await apb_read(dut, CH[ch] + STATUS) == 0x200


@cocotb.test()
async def test_two_channel_transfer(dut):
    await setup_two(dut)
    f1 = (std(0x1A4, 0, 0x3C3C3), 8, 0xDDCCBBAA, 0x11220099)
    f2 = (ext(0x6E1, 0x0F00F, 0), 10, 0x55555555, 0xAAAAAAAA)
    f3 = (ext(0x001, 0x00001, 1), 3, 0xFFFFFFFF, 0xFFFFFFFF)
    await apb_write(dut, CH[0] + IRQEN, 0x2)
    await apb_write(dut, CH[1] + IRQEN, 0x1)
    await cfg_tx(dut, 0, f1)
    await apb_write(dut, CH[0] + CMD, 1)
    await wait_irq(dut, 0, 0x2, 6000)
    await ClockCycles(dut.PCLK, 100)
    assert await apb_read(dut, CH[0] + IRQST) == 2
    assert await apb_read(dut, CH[1] + IRQST) == 1
    assert await apb_read(dut, 0x204) == 3
    assert int(dut.IRQ.value) == 1
    assert await apb_read(dut, CH[0] + STATUS) == 0x200
    assert await apb_read(dut, CH[1] + STATUS) == 0x1200
    await check_rx(dut, 1, f1)
    assert await read_rx(dut, 0) == (0, 0, 0, 0)
    await apb_write(dut, CH[0] + IRQST, 0x2)
    assert await apb_read(dut, 0x204) == 2
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, CH[1] + IRQST, 0x1)
    assert await apb_read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0
    # other direction
    await cfg_tx(dut, 1, f2)
    await apb_write(dut, CH[1] + CMD, 1)
    await wait_irq(dut, 1, 0x2, 6000)
    await ClockCycles(dut.PCLK, 100)
    assert await apb_read(dut, CH[1] + IRQST) == 2
    assert await apb_read(dut, CH[0] + IRQST) == 1
    assert await apb_read(dut, 0x204) == 0
    assert await apb_read(dut, CH[1] + STATUS) == 0x1200
    assert await apb_read(dut, CH[0] + STATUS) == 0x1200
    await check_rx(dut, 0, f2)
    await check_rx(dut, 1, f1)
    # remote frame, second entry in ch1 FIFO
    await cfg_tx(dut, 0, f3)
    await apb_write(dut, CH[0] + CMD, 1)
    await wait_irq(dut, 0, 0x2, 6000)
    await ClockCycles(dut.PCLK, 100)
    assert await apb_read(dut, CH[1] + STATUS) == 0x2200
    await apb_write(dut, CH[1] + CMD, 4)
    await check_rx(dut, 1, f3)
    for ch in (0, 1):
        assert await apb_read(dut, CH[ch] + ERRCNT) == 0
        assert await apb_read(dut, CH[ch] + ECC) == 0
        assert await apb_read(dut, CH[ch] + ALC) == 0
        assert (await apb_read(dut, CH[ch] + IRQST)) & 0x3F0 == 0


async def arb_round(dut, f0, f1, loser, alc, alcs):
    await cfg_tx(dut, 0, f0)
    await cfg_tx(dut, 1, f1)
    await apb_write(dut, CH[0] + CMD, 1)
    await apb_write(dut, CH[1] + CMD, 1)
    await wait_irq(dut, 0, 0x2, 9000)
    await wait_irq(dut, 1, 0x2, 9000)
    await ClockCycles(dut.PCLK, 100)
    alcs[loser] = alc
    for ch in (0, 1):
        irq = await apb_read(dut, CH[ch] + IRQST)
        assert irq == (0x13 if ch == loser else 0x3), f"ch{ch} IRQST {irq} (alc {alc})"
        assert await apb_read(dut, CH[ch] + ERRCNT) == 0
        assert await apb_read(dut, CH[ch] + ECC) == 0
        assert await apb_read(dut, CH[ch] + STATUS) == 0x1200
        got = await apb_read(dut, CH[ch] + ALC)
        assert got == alcs[ch], f"ch{ch} ALC {got} expected {alcs[ch]}"
    await check_rx(dut, 0, f1, "arb")
    await check_rx(dut, 1, f0, "arb")
    for ch in (0, 1):
        await apb_write(dut, CH[ch] + CMD, 4)
        await apb_write(dut, CH[ch] + IRQST, 0x3FF)
        assert await apb_read(dut, CH[ch] + STATUS) == 0x200
        assert await apb_read(dut, CH[ch] + IRQST) == 0


@cocotb.test()
async def test_arbitration_standard(dut):
    await setup_two(dut)
    alcs = [0, 0]
    await arb_round(dut, (std(0x555), 2, 0x1234, 0), (std(0x545), 1, 0x77, 0), 0, 6, alcs)
    await arb_round(dut, (std(0x321), 2, 0xABCD, 0), (std(0x321, 1), 2, 0, 0), 1, 11, alcs)
    await arb_round(dut, (std(0x255), 0, 0, 0), (std(0x655), 3, 0x010203, 0), 1, 0, alcs)
    await arb_round(dut, (std(0x155), 1, 0xEE, 0), (std(0x154), 1, 0xDD, 0), 0, 10, alcs)


@cocotb.test()
async def test_arbitration_extended(dut):
    await setup_two(dut)
    alcs = [0, 0]
    await arb_round(dut, (ext(0x2A5, 0x15555), 1, 0x42, 0), (std(0x2A5, 1), 4, 0, 0), 0, 12, alcs)
    await arb_round(dut, (std(0x2A5), 1, 0x24, 0), (ext(0x2A5, 0x0AAAA), 2, 0x6996, 0), 1, 11, alcs)
    await arb_round(dut, (ext(0x1B3, 0x12345), 1, 0x11, 0), (ext(0x1B3, 0x12305), 1, 0x22, 0),
                    0, 24, alcs)
    await arb_round(dut, (ext(0x1B3, 0x0F0F0, 1), 2, 0, 0), (ext(0x1B3, 0x0F0F0), 2, 0xA55A, 0),
                    0, 31, alcs)
    await arb_round(dut, (ext(0x4C9, 0x15554), 0, 0, 0), (ext(0x4C9, 0x15555), 0, 0, 0),
                    1, 30, alcs)
    await arb_round(dut, (ext(0x4C9, 0x35555), 0, 0, 0), (ext(0x4C9, 0x15555), 0, 0, 0),
                    0, 13, alcs)


# ----------------------------------------------------------------------------- transmitter errors
async def tx_inject(dut, kind):
    await init(dut)
    P = per()
    b = CH[0]
    passive = kind.startswith("passive")
    tec0 = 128 if passive else 0
    frame = (std(0x555), 1, 0xFF, 0)
    if kind == "stuff":
        frame = (std(0x555), 2, 0x0000, 0)
    if kind == "arbstuff":
        frame = (std(0x001), 1, 0xA5, 0)
    bits, tags = build(*frame)
    S = len(bits)
    await apb_write(dut, b + ERRCNT, tec0)
    await ClockCycles(dut.PCLK, 3)
    await apb_write(dut, b + IRQST, 0x3FF)
    await apb_write(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 260)
    assert await apb_read(dut, b + STATUS) == (0x200 | (0x30 if passive else 0))
    await cfg_tx(dut, 0, frame)
    await apb_write(dut, b + CMD, 1)
    tn = await wait_sof(dut, dut.can0_tx_o, 60)
    log = []
    cocotb.start_soon(recorder(dut, log))
    tec, rec, irq, alc = 8, 0, 0x24, 0
    if kind == "ack":
        pl, thr, ecc = [], 18 * (S + 1), 0xC
    elif kind == "bit":
        k = [i for i in range(S) if tags[i] == "data" and bits[i] == 1][0]
        pl, thr, ecc = [(18 * k + 1, 18 * k + 23)], 18 * k, 0x9
    elif kind == "stuff":
        k = [i for i in range(1, S) if tags[i] == "stuff" and bits[i] == 1
             and tags[i - 1] == "data"][0]
        pl, thr, ecc = [(18 * k + 1, 18 * k + 23)], 18 * k, 0xA
    elif kind == "arbstuff":
        k = [i for i in range(1, S) if tags[i] == "stuff" and bits[i] == 1
             and tags[i - 1] == "id"][0]
        pl, thr, ecc, tec = [(18 * k + 1, 18 * k + 23)], 18 * k, 0xA, 0
    elif kind == "crcdel":
        pl, thr, ecc = [(18 * S + 1, 18 * S + 23)], 18 * S, 0xB
    elif kind == "ackdel":
        pl, thr, ecc = [(18 * (S + 1) + 1, 18 * (S + 2) + 23)], 18 * (S + 1), 0xB
    elif kind == "eof7":
        pl = [(18 * (S + 1) + 1, 18 * (S + 1) + 18), (18 * (S + 9) + 1, 18 * (S + 9) + 25)]
        thr, ecc = 18 * (S + 9), 0xB
    elif kind == "arb":
        pl, thr, ecc = [(91, 108)], 90, 0x2
        tec, rec, irq, alc = 0, 1, 0x34, 4
    elif kind == "passive_ack":
        pl, thr, ecc, tec = [], 18 * (S + 1), 0xC, 128
    else:  # passive_ack_dom
        pl, thr, ecc, tec = [(18 * (S + 3) + 1, 18 * (S + 3) + 18)], 18 * (S + 4), 0xC, 136
    if pl:
        cocotb.start_soon(pulses(dut, tn, pl))
    await apb_write(dut, b + CMD, 2)
    v = await apb_read(dut, b + STATUS)
    assert v & 0xF == 0xF, f"STATUS after abort request {v}"
    await ClockCycles(dut.PCLK, 18 * (S + 50))
    runs = low_runs(log, 1, tn, P, thr)
    lens = [r[1] for r in runs]
    assert lens == ([] if passive else [108]), f"{kind}: flag runs {runs}"
    assert low_runs(log, 2, tn, P) == []
    assert await apb_read(dut, b + ERRCNT) == ((rec << 16) | tec), kind
    assert await apb_read(dut, b + ECC) == ecc, kind
    assert await apb_read(dut, b + IRQST) == irq, kind
    assert await apb_read(dut, b + ALC) == alc, kind
    assert await apb_read(dut, b + STATUS) == (0x200 | (0x30 if tec >= 128 else 0)), kind
    assert await apb_read(dut, b + RECOV) == 0
    assert await read_rx(dut, 0) == (0, 0, 0, 0)
    assert await apb_read(dut, b + TXID) == frame[0]


@cocotb.test()
async def test_tx_ack_error(dut):
    await tx_inject(dut, "ack")


@cocotb.test()
async def test_tx_bit_error(dut):
    await tx_inject(dut, "bit")


@cocotb.test()
async def test_tx_stuff_error(dut):
    await tx_inject(dut, "stuff")


@cocotb.test()
async def test_tx_stuff_error_arbitration(dut):
    await tx_inject(dut, "arbstuff")


@cocotb.test()
async def test_tx_form_crc_delim(dut):
    await tx_inject(dut, "crcdel")


@cocotb.test()
async def test_tx_form_ack_delim(dut):
    await tx_inject(dut, "ackdel")


@cocotb.test()
async def test_tx_form_eof7(dut):
    await tx_inject(dut, "eof7")


@cocotb.test()
async def test_tx_arbitration_lost_to_pin(dut):
    await tx_inject(dut, "arb")


@cocotb.test()
async def test_tx_passive_ack_error(dut):
    await tx_inject(dut, "passive_ack")


@cocotb.test()
async def test_tx_passive_ack_error_dominant_in_flag(dut):
    await tx_inject(dut, "passive_ack_dom")


@cocotb.test()
async def test_ack_error_to_error_passive(dut):
    await init(dut)
    b = CH[0]
    await apb_write(dut, b + BTR, FAST)
    await apb_write(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 130)
    assert await apb_read(dut, b + STATUS) == 0x200
    await cfg_tx(dut, 0, (std(0x3A5), 1, 0x3C, 0))
    await apb_write(dut, b + CMD, 1)
    await wait_irq(dut, 0, 0x80, 30000, 64)
    await ClockCycles(dut.PCLK, 4000)
    assert await apb_read(dut, b + ERRCNT) == 128
    st = await apb_read(dut, b + STATUS)
    assert st & 0x71 == 0x31, f"STATUS {st}"
    assert await apb_read(dut, b + IRQST) == 0xE0
    assert await apb_read(dut, b + ECC) == 0xC
    assert await apb_read(dut, CH[1] + STATUS) == 0
    await apb_write(dut, b + CMD, 2)
    await wait_irq(dut, 0, 0x4, 3000)
    await ClockCycles(dut.PCLK, 9 * 45)
    assert await apb_read(dut, b + STATUS) == 0x230
    assert await apb_read(dut, b + ERRCNT) == 128
    assert await apb_read(dut, b + IRQST) == 0xE4
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def test_bus_off_and_recovery(dut):
    await init(dut)
    P = per()
    b = CH[0]
    frame = (std(0x555), 1, 0xFF, 0)
    bits, tags = build(*frame)
    await apb_write(dut, b + BTR, FAST)
    await apb_write(dut, b + ERRCNT, 250)
    await ClockCycles(dut.PCLK, 3)
    assert await apb_read(dut, b + IRQST) == 0xC0
    await apb_write(dut, b + IRQST, 0x3FF)
    await apb_write(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 130)
    assert await apb_read(dut, b + STATUS) == 0x230
    await cfg_tx(dut, 0, frame)
    await apb_write(dut, b + CMD, 1)
    tn = await wait_sof(dut, dut.can0_tx_o, 40)
    k = [i for i in range(len(bits)) if tags[i] == "data" and bits[i] == 1][0]
    cocotb.start_soon(pulses(dut, tn, [(9 * k + 1, 9 * k + 9)]))
    await ClockCycles(dut.PCLK, 9 * (k + 4))
    log = []
    cocotb.start_soon(recorder(dut, log, 400))
    assert await apb_read(dut, b + STATUS) == 0x951
    assert await apb_read(dut, b + ERRCNT) == 258
    assert await apb_read(dut, b + ECC) == 0x9
    assert await apb_read(dut, b + IRQST) == 0x1A0
    await apb_write(dut, b + CMD, 2)
    assert await apb_read(dut, b + STATUS) == 0x950
    assert await apb_read(dut, b + IRQST) == 0x1A4
    await apb_write(dut, b + IRQST, 0x3FF)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = b + RECOV
    tref = await edge_ref(dut)
    r1 = await probe(dut, tref, 2)
    r2 = await probe(dut, tref, 2 + 99 * 20)  # AUDIT: FAST=0x2280 is 9 PCLK per bit (Q=1, 1+3+2+3), so one RUNS step (11 bits) is 99 cycles, not 77 (spec 110-117, 335)
    assert (r1 & 0xF) <= 10 and (r1 & 0xF0) == 0
    assert (r2 & 0xFF) == (r1 & 0xFF), f"RUN changed {r1} {r2}"
    assert (r2 >> 8) == (r1 >> 8) + 20, f"RUNS {r1} {r2}"
    assert all(e[1] == 1 and e[2] == 1 for e in log)
    p = 2000  # AUDIT: moved after the corrected probe above (was 1560 = just after 2 + 77*20)
    cocotb.start_soon(pulses(dut, tref, [(p, p + 9)]))
    ra = await probe(dut, tref, p - 1)
    rb = await probe(dut, tref, p + 55)
    rc = await probe(dut, tref, p + 109)
    assert (rb & 0xFF) == 5, f"RUN after dominant bit {rb}"
    assert (rb >> 8) in ((ra >> 8), (ra >> 8) + 1), f"RUNS {ra} {rb}"
    assert rc == (((rb >> 8) + 1) << 8), f"RECOV {rc} after {rb}"
    done = False
    for _ in range(80):
        v = await apb_read(dut, b + STATUS)
        if (v >> 8) & 0xF != 9:
            done = True
            break
        assert v == 0x950
        await ClockCycles(dut.PCLK, 200)
    assert done, "bus-off recovery did not complete"
    await ClockCycles(dut.PCLK, 30)
    assert await apb_read(dut, b + STATUS) == 0x200
    assert await apb_read(dut, b + ERRCNT) == 0
    assert await apb_read(dut, b + RECOV) == 0
    assert await apb_read(dut, b + IRQST) == 0x140
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def test_leave_reset_bus_off(dut):
    await init(dut)
    b = CH[1]
    ec = 300 | (50 << 16)
    await apb_write(dut, b + ERRCNT, ec)
    assert await apb_read(dut, b + STATUS) == 0x50
    await apb_write(dut, b + MODE, 0)
    await ClockCycles(dut.PCLK, 5)
    assert await apb_read(dut, b + STATUS) == 0x950
    await apb_write(dut, b + CMD, 1)
    assert await apb_read(dut, b + STATUS) == 0x951
    log = []
    cocotb.start_soon(recorder(dut, log, 700))
    await ClockCycles(dut.PCLK, 18 * 40)
    r = await apb_read(dut, b + RECOV)
    assert (r >> 8) in (3, 4) and (r & 0xF) <= 10 and (r & 0xF0) == 0, f"RECOV {r}"
    assert await apb_read(dut, b + STATUS) == 0x951
    assert await apb_read(dut, b + ERRCNT) == ec
    assert all(e[1] == 1 and e[2] == 1 for e in log)
    await apb_write(dut, b + MODE, 1)
    assert await apb_read(dut, b + STATUS) == 0x50
    assert await apb_read(dut, b + RECOV) == 0
    assert await apb_read(dut, b + ERRCNT) == ec
    assert await apb_read(dut, b + IRQST) == 0x140


# ----------------------------------------------------------------------------- abort / reset mode
@cocotb.test()
async def test_abort_during_integration(dut):
    await init(dut)
    b = CH[0]
    f = (std(0x111), 1, 0x22, 0)
    await cfg_tx(dut, 0, f)
    await apb_write(dut, b + MODE, 0)
    log = []
    cocotb.start_soon(recorder(dut, log, 330))
    await apb_write(dut, b + CMD, 1)
    assert await apb_read(dut, b + STATUS) == 0x101
    await apb_write(dut, b + TXID, 0x7FFFFFFF)
    await apb_write(dut, b + TXDLC, 0xF)
    await apb_write(dut, b + TXD0, 0xFFFFFFFF)
    await apb_write(dut, b + TXD1, 0xFFFFFFFF)
    assert await apb_read(dut, b + TXID) == f[0]
    assert await apb_read(dut, b + TXDLC) == f[1]
    assert await apb_read(dut, b + TXD0) == f[2]
    assert await apb_read(dut, b + TXD1) == f[3]
    await apb_write(dut, b + CMD, 2)
    assert await apb_read(dut, b + STATUS) == 0x100
    assert await apb_read(dut, b + IRQST) == 4
    await ClockCycles(dut.PCLK, 300)
    assert all(e[1] == 1 for e in log), "aborted request was transmitted"
    assert await apb_read(dut, b + IRQST) == 4
    assert await apb_read(dut, b + STATUS) == 0x200
    await apb_write(dut, b + TXID, 0x7FFFFFFF)
    assert await apb_read(dut, b + TXID) == 0x7FFFFFFF
    await apb_write(dut, b + IRQST, 0x3FF)
    await apb_write(dut, b + CMD, 2)
    await ClockCycles(dut.PCLK, 3)
    assert await apb_read(dut, b + IRQST) == 0
    assert await apb_read(dut, b + STATUS) == 0x200
    assert await apb_read(dut, b + ERRCNT) == 0


@cocotb.test()
async def test_enter_reset_mid_frame(dut):
    await init(dut)
    P = per()
    b = CH[0]
    f = (std(0x2AA), 4, 0x01020304, 0)
    await apb_write(dut, b + ERRCNT, 0x00050007)
    await apb_write(dut, b + IRQEN, 0x155)
    await apb_write(dut, b + ACODE, 0x0F0F0F0F)
    await apb_write(dut, b + AMASK, 0x33333333)
    await cfg_tx(dut, 0, f)
    await apb_write(dut, b + MODE, 0)
    await apb_write(dut, b + CMD, 1)
    tn = await wait_sof(dut, dut.can0_tx_o, 260)
    cocotb.start_soon(apb_write_at(dut, tn, 5, b + MODE, 1, b + STATUS))
    await probe(dut, tn, 4)
    assert int(dut.can0_tx_o.value) == 0
    v = await probe(dut, tn, 5)
    assert int(dut.can0_tx_o.value) == 1, "tx pin must be recessive on entering reset mode"
    assert v == 1
    v = await probe(dut, tn, 6)
    assert v == 0, f"STATUS after entering reset {v}"
    assert await apb_read(dut, b + STATUS) == 0
    assert await apb_read(dut, b + ERRCNT) == 0x00050007
    assert await apb_read(dut, b + IRQEN) == 0x155
    assert await apb_read(dut, b + ACODE) == 0x0F0F0F0F
    assert await apb_read(dut, b + AMASK) == 0x33333333
    assert await apb_read(dut, b + TXID) == f[0]
    assert await apb_read(dut, b + TXD0) == f[2]
    assert await apb_read(dut, b + RECOV) == 0
    assert await apb_read(dut, b + IRQST) == 0
    assert await apb_read(dut, b + ECC) == 0
    await apb_write(dut, b + MODE, 0)
    log = []
    cocotb.start_soon(recorder(dut, log, 320))
    assert await apb_read(dut, b + STATUS) == 0x100
    await ClockCycles(dut.PCLK, 330)
    assert all(e[1] == 1 for e in log)
    assert await apb_read(dut, b + STATUS) == 0x200
    assert await apb_read(dut, b + ERRCNT) == 0x00050007
    assert await apb_read(dut, b + IRQST) == 0
