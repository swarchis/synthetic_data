import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10
EDGE = [0]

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


def A(ch, off):
    return 0x100 * ch + off


def fst(st):
    return (st >> 16) & 0xF


def rxlvl(st):
    return (st >> 12) & 0x7


# ---------------------------------------------------------------- infrastructure

async def edge_counter(dut):
    while True:
        await RisingEdge(dut.PCLK)
        EDGE[0] += 1


def idle_inputs(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1


async def start(dut):
    EDGE[0] = 0
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    cocotb.start_soon(edge_counter(dut))
    idle_inputs(dut)
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)


async def reset_dut(dut):
    await FallingEdge(dut.PCLK)
    idle_inputs(dut)
    dut.PRESETn.value = 0
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)


async def goto(dut, n):
    assert EDGE[0] <= n, "testbench overshoot: at edge %d, wanted %d" % (EDGE[0], n)
    while EDGE[0] < n:
        await FallingEdge(dut.PCLK)


async def cycles(dut, n):
    for _ in range(n):
        await FallingEdge(dut.PCLK)


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def reg(dut, addr):
    await FallingEdge(dut.PCLK)
    return await peek(dut, addr)


async def write_at(dut, e, addr, data):
    await goto(dut, e - 2)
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
    assert EDGE[0] == e
    return e


async def wr(dut, addr, data):
    return await write_at(dut, EDGE[0] + 2, addr, data)


async def rd(dut, addr):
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


async def wait_for(dut, addr, mask, val, limit, msg="timeout"):
    v = None
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        v = await peek(dut, addr)
        if (v & mask) == val:
            return v
    assert False, "%s: addr %s last %s" % (msg, hex(addr), str(v))


async def wait_idle(dut, ch, limit=3000):
    return await wait_for(dut, A(ch, STATUS), 0xF0000, 0x10000, limit, "ch%d not idle" % ch)


def start_capture(dut):
    cap = {"p0": [], "p1": [], "on": True}

    async def run():
        while cap["on"]:
            await FallingEdge(dut.PCLK)
            cap["p0"].append(int(dut.can0_tx_o.value))
            cap["p1"].append(int(dut.can1_tx_o.value))

    cocotb.start_soon(run())
    return cap


def zero_runs(s):
    res = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == 0:
            j = i
            while j < n and s[j] == 0:
                j += 1
            res.append((i, j - i))
            i = j
        else:
            i += 1
    return res


def run_bits(s):
    return [(ln + 4) // 9 for (_, ln) in zero_runs(s)]


def pin_bits(s):
    if 0 not in s:
        return []
    i = s.index(0)
    n = len(s)
    bits = []
    while i < n:
        j = i
        while j < n and s[j] == s[i]:
            j += 1
        ln = j - i
        cnt = (ln + 4) // 9 if j < n else ln // 9
        bits += [s[i]] * cnt
        i = j
    return bits


# ---------------------------------------------------------------- frame model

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


def frame_fields(fr):
    ide, rtr, ident, dlc, data = fr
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


def stuff(bits):
    out = []
    last = -1
    cnt = 0
    ends = False
    for b in bits:
        out.append(b)
        ends = False
        if b == last:
            cnt += 1
        else:
            last = b
            cnt = 1
        if cnt == 5:
            out.append(1 - b)
            last = 1 - b
            cnt = 1
            ends = True
    return out, ends


def encode(fr, crc_xor=0):
    f = frame_fields(fr)
    c = crc15(f) ^ crc_xor
    return stuff(f + bits_of(c, 15))[0]


def rx_expect(fr):
    ide, rtr, ident, dlc, data = fr
    word = (ide << 30) | (rtr << 29) | (ident & (0x1FFFFFFF if ide else 0x1FFC0000))
    n = 0 if rtr else min(dlc, 8)
    d = data & ((1 << (8 * n)) - 1)
    return [word, dlc, d & 0xFFFFFFFF, (d >> 32) & 0xFFFFFFFF]


async def read_rx(dut, ch):
    res = []
    for o in (RXID, RXDLC, RXD0, RXD1):
        res.append(await reg(dut, A(ch, o)))
    return res


async def load_tx(dut, ch, fr):
    ide, rtr, ident, dlc, data = fr
    await wr(dut, A(ch, TXID), (ide << 30) | (rtr << 29) | ident)
    await wr(dut, A(ch, TXDLC), dlc)
    await wr(dut, A(ch, TXD0), data & 0xFFFFFFFF)
    await wr(dut, A(ch, TXD1), (data >> 32) & 0xFFFFFFFF)


async def drive(dut, bits):
    for b in bits:
        dut.can_rx_i.value = b
        for _ in range(9):
            await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1


async def clear_intf(dut):
    await wr(dut, A(0, INTF), 0x3FF)
    await wr(dut, A(1, INTF), 0x3FF)


def find_stuff_end_frame():
    for dlc in range(0, 3):
        for i in range(2048):
            fr = (0, 0, i << 18, dlc, 0xA5C3)
            f = frame_fields(fr)
            _, ends = stuff(f + bits_of(crc15(f), 15))
            if ends:
                return fr
    return None


# ---------------------------------------------------------------- tests

@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    exp = {MODE: 1, CMD: 0, STATUS: 0x80, BTR: 0x00011300, ERRCNT: 0, ALC: 0, INTF: 0,
           INTE: 0, ACODE: 0, AMASK: 0, TXID: 0, TXDLC: 0, TXD0: 0, TXD1: 0, RXID: 0,
           RXDLC: 0, RXD0: 0, RXD1: 0, ERRCAP: 0}
    for ch in (0, 1):
        for off, v in exp.items():
            got = await reg(dut, A(ch, off))
            assert got == v, "ch%d off %s: %s != %s" % (ch, hex(off), hex(got), hex(v))
    assert await reg(dut, GINT) == 0
    assert await reg(dut, VERSION) == 0x43414E32
    for a in (0x04C, 0x0FC, 0x14C, 0x1FC, 0x208, 0x2FC, 0x300, 0x3FC, 0xF04):
        assert await reg(dut, a) == 0, hex(a)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def test_register_access(dut):
    await start(dut)
    # INTF cannot be set by write
    await wr(dut, A(0, INTF), 0xFFFFFFFF)
    assert await reg(dut, A(0, INTF)) == 0
    # masks
    for off, val, expv in ((BTR, 0xFFFFFFFF, 0x003777FF), (INTE, 0xFFFFFFFF, 0x3FF),
                           (ACODE, 0xFFFFFFFF, 0x7FFFFFFF), (AMASK, 0xFFFFFFFF, 0x7FFFFFFF),
                           (TXID, 0xFFFFFFFF, 0x7FFFFFFF), (TXDLC, 0xFFFFFFFF, 0xF),
                           (TXD0, 0xFFFFFFFF, 0xFFFFFFFF), (TXD1, 0xFFFFFFFF, 0xFFFFFFFF),
                           (ACODE, 0x12345678, 0x12345678), (AMASK, 0x8765ABCD, 0x0765ABCD),
                           (TXID, 0xC1234567, 0x41234567), (TXDLC, 0x37, 0x7),
                           (TXD0, 0x0BADBEEF, 0x0BADBEEF), (TXD1, 0xCAFEF00D, 0xCAFEF00D),
                           (BTR, 0x12345678, 0x00345678 & 0x003777FF), (INTE, 0x2AB, 0x2AB)):
        await wr(dut, A(0, off), val)
        got = await reg(dut, A(0, off))
        assert got == expv, "off %s: %s != %s" % (hex(off), hex(got), hex(expv))
    # ERRCNT in reset mode
    await wr(dut, A(0, INTE), 0)
    await wr(dut, A(0, ERRCNT), 0xFFFFFFFF)
    assert await reg(dut, A(0, ERRCNT)) == 0x00FF01FF
    assert await reg(dut, A(0, STATUS)) == 0x780
    await wr(dut, A(0, ERRCNT), 0)
    assert await reg(dut, A(0, ERRCNT)) == 0
    assert await reg(dut, A(0, INTF)) == 0xE0
    await wr(dut, A(0, INTF), 0x20)
    assert await reg(dut, A(0, INTF)) == 0xC0
    await wr(dut, A(0, INTF), 0xFFFFFFFF)
    assert await reg(dut, A(0, INTF)) == 0
    # read only / write only regs
    for off in (STATUS, ALC, RXID, RXDLC, RXD0, RXD1, ERRCAP):
        before = await reg(dut, A(0, off))
        await wr(dut, A(0, off), 0xFFFFFFFF)
        assert await reg(dut, A(0, off)) == before, hex(off)
    await wr(dut, GINT, 3)
    assert await reg(dut, GINT) == 0
    await wr(dut, VERSION, 0)
    assert await reg(dut, VERSION) == 0x43414E32
    assert await reg(dut, A(0, CMD)) == 0
    # TXREQ ignored in reset mode
    await wr(dut, A(0, CMD), 1)
    assert (await reg(dut, A(0, STATUS))) & 0x4 == 0
    # ch1 untouched
    assert await reg(dut, A(1, BTR)) == 0x00011300
    assert await reg(dut, A(1, TXID)) == 0
    assert await reg(dut, A(1, ACODE)) == 0
    # address aliasing
    await wr(dut, 0x70000123, 0x5A5A5A5A)
    assert await reg(dut, A(1, ACODE)) == 0x5A5A5A5A
    assert await reg(dut, 0xABC00207) == 0x43414E32
    assert await reg(dut, 0x1000) == 1
    await wr(dut, 0x04C, 0xFFFFFFFF)
    await wr(dut, 0x300, 0xFFFFFFFF)
    assert await reg(dut, 0x04C) == 0
    assert await reg(dut, 0x300) == 0
    # MODE rules
    await wr(dut, A(0, BTR), 0x00011300)
    await wr(dut, A(0, MODE), 0xFFFFFFFF)
    assert await reg(dut, A(0, MODE)) == 0xF
    await wr(dut, A(0, MODE), 0)
    assert await reg(dut, A(0, MODE)) == 0
    await wr(dut, A(0, BTR), 0)
    assert await reg(dut, A(0, BTR)) == 0x00011300
    await wr(dut, A(0, ERRCNT), 0x00050005)
    assert await reg(dut, A(0, ERRCNT)) == 0
    await wr(dut, A(0, MODE), 0xE)
    assert await reg(dut, A(0, MODE)) == 0
    await wr(dut, A(0, MODE), 0x1)
    assert await reg(dut, A(0, MODE)) == 1
    await wr(dut, A(0, MODE), 0xE)
    assert await reg(dut, A(0, MODE)) == 0xE
    await wr(dut, A(0, MODE), 0x3)
    assert await reg(dut, A(0, MODE)) == 0xF
    await wr(dut, A(0, MODE), 0x1)
    assert await reg(dut, A(0, MODE)) == 0x1
    # APB gating
    await wr(dut, A(0, INTE), 0x0AA)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = A(0, INTE)
    dut.PWDATA.value = 0x155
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
    assert await reg(dut, A(0, INTE)) == 0x0AA
    # PRDATA combinational without transfer
    await FallingEdge(dut.PCLK)
    assert await peek(dut, VERSION) == 0x43414E32
    assert await peek(dut, A(0, INTE)) == 0x0AA
    assert await peek(dut, A(1, BTR)) == 0x00011300


@cocotb.test()
async def test_async_reset(dut):
    await start(dut)
    await wr(dut, A(0, INTE), 0x20)
    await wr(dut, A(0, ERRCNT), 100)
    await cycles(dut, 3)
    assert int(dut.IRQ.value) == 1
    await wr(dut, A(1, MODE), 0xE)
    await load_tx(dut, 0, (0, 0, 0x0F0 << 18, 1, 0x55))
    await wr(dut, A(0, MODE), 0)
    await wait_idle(dut, 0)
    await wr(dut, A(0, CMD), 1)
    for _ in range(300):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            break
    assert int(dut.can0_tx_o.value) == 0
    assert int(dut.IRQ.value) == 1
    await Timer(2, "ns")
    dut.PADDR.value = A(0, ERRCNT)
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PRDATA.value) == 0
    dut.PADDR.value = A(0, MODE)
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 1
    dut.PADDR.value = A(1, MODE)
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 1
    for _ in range(3):
        await FallingEdge(dut.PCLK)
        assert int(dut.IRQ.value) == 0
        assert int(dut.can0_tx_o.value) == 1
        assert await peek(dut, A(0, INTF)) == 0
        assert await peek(dut, A(0, INTE)) == 0
        assert await peek(dut, A(0, STATUS)) == 0x80
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)
    assert await reg(dut, A(0, TXID)) == 0
    assert await reg(dut, A(0, MODE)) == 1


async def errcnt_step(dut, ch, val, flags):
    e = await wr(dut, A(ch, ERRCNT), val)
    tec = val & 0x1FF
    rec = (val >> 16) & 0xFF
    ew = 1 if (tec >= 96 or rec >= 96) else 0
    ep = 1 if (tec >= 128 or rec >= 128) else 0
    bo = 1 if tec >= 256 else 0
    st = await peek(dut, A(ch, STATUS))
    assert (st >> 8) & 7 == ew | (ep << 1) | (bo << 2), hex(st)
    assert await peek(dut, A(ch, INTF)) == 0
    await goto(dut, e + 1)
    got = await peek(dut, A(ch, INTF))
    assert got == flags, "val %s flags %s exp %s" % (hex(val), hex(got), hex(flags))
    await wr(dut, A(ch, INTF), 0x3FF)


@cocotb.test()
async def test_interrupt_timing(dut):
    await start(dut)
    await wr(dut, A(0, INTE), 0x3FF)
    e = await wr(dut, A(0, ERRCNT), 96)
    assert (await peek(dut, A(0, STATUS))) & 0x700 == 0x100
    assert await peek(dut, A(0, INTF)) == 0
    assert await peek(dut, GINT) == 0
    assert int(dut.IRQ.value) == 0
    await goto(dut, e + 1)
    assert await peek(dut, A(0, INTF)) == 0x20
    assert await peek(dut, GINT) == 1
    assert int(dut.IRQ.value) == 0
    await goto(dut, e + 2)
    assert int(dut.IRQ.value) == 1
    e2 = await wr(dut, A(0, INTF), 0x20)
    assert await peek(dut, A(0, INTF)) == 0
    assert await peek(dut, GINT) == 0
    assert int(dut.IRQ.value) == 1
    await goto(dut, e2 + 1)
    assert int(dut.IRQ.value) == 0
    for val, flags in ((128, 0x40), (256, 0x80), (511, 0), (0, 0xE0), (96 << 16, 0x20),
                       (128 << 16, 0x40), (255 << 16, 0), ((95 << 16) | 95, 0x60),
                       (0, 0), (300, 0xE0), (100, 0xC0)):
        await errcnt_step(dut, 0, val, flags)
    # channel 1 and GINT bit 1
    await wr(dut, A(0, INTE), 0)
    await wr(dut, A(1, INTE), 0x40)
    e = await wr(dut, A(1, ERRCNT), 200)
    await goto(dut, e + 1)
    assert await peek(dut, A(1, INTF)) == 0x60
    assert await peek(dut, GINT) == 2
    await goto(dut, e + 2)
    assert int(dut.IRQ.value) == 1
    await wr(dut, A(0, ERRCNT), 300)  # FIX: ch0 TEC was 100 (last errcnt_step), not >=256; put it at 300 so 300->0 changes EWARN, EPASS and BOFF as the test assumes
    await wr(dut, A(0, INTF), 0x3FF)
    e = await wr(dut, A(0, ERRCNT), 0)
    await goto(dut, e + 2)
    assert await peek(dut, A(0, INTF)) == 0xE0
    assert await peek(dut, GINT) == 2
    e = await wr(dut, A(1, INTF), 0x40)
    assert await peek(dut, A(1, INTF)) == 0x20
    assert await peek(dut, GINT) == 0
    await goto(dut, e + 1)
    assert int(dut.IRQ.value) == 0
    e = await wr(dut, A(0, INTE), 0x80)
    assert await peek(dut, GINT) == 1
    await goto(dut, e + 1)
    assert int(dut.IRQ.value) == 1


@cocotb.test()
async def test_rx_input_sync(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    n = EDGE[0]
    dut.can_rx_i.value = 0
    await goto(dut, n + 1)
    assert (await peek(dut, A(0, STATUS))) & 0x80 == 0x80
    assert (await peek(dut, A(1, STATUS))) & 0x80 == 0x80
    await goto(dut, n + 2)
    assert (await peek(dut, A(0, STATUS))) & 0x80 == 0
    assert (await peek(dut, A(1, STATUS))) & 0x80 == 0
    dut.can_rx_i.value = 1
    await goto(dut, n + 3)
    assert (await peek(dut, A(0, STATUS))) & 0x80 == 0
    await goto(dut, n + 4)
    assert (await peek(dut, A(0, STATUS))) & 0x80 == 0x80
    await cycles(dut, 3)
    m = EDGE[0]
    dut.can_rx_i.value = 0
    await goto(dut, m + 1)
    dut.can_rx_i.value = 1
    assert (await peek(dut, A(1, STATUS))) & 0x80 == 0x80
    await goto(dut, m + 2)
    assert (await peek(dut, A(1, STATUS))) & 0x80 == 0
    await goto(dut, m + 3)
    assert (await peek(dut, A(1, STATUS))) & 0x80 == 0x80
    # loopback: input from own TXL
    await wr(dut, A(0, MODE), 0x5)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    for _ in range(5):
        await FallingEdge(dut.PCLK)
        assert int(dut.can0_tx_o.value) == 1
    assert (await peek(dut, A(0, STATUS))) & 0x80 == 0x80
    assert (await peek(dut, A(1, STATUS))) & 0x80 == 0
    dut.can_rx_i.value = 1


@cocotb.test()
async def test_integration_timing(dut):
    await start(dut)
    cfgs = ((0x00011300, 7, 9), (0x00000001, 6, 8), (0x00031202, 18, 30), (0x00377700, 17, 25))
    first = True
    for btr, sp, bit in cfgs:
        if not first:
            await reset_dut(dut)
        first = False
        await wr(dut, A(0, BTR), btr)
        assert await reg(dut, A(0, BTR)) == btr
        w = await wr(dut, A(0, MODE), 0)
        f = w + sp + 10 * bit
        await goto(dut, w + 1)
        assert await peek(dut, A(0, STATUS)) == 0x80
        await goto(dut, f - 1)
        assert await peek(dut, A(0, STATUS)) == 0x80
        await goto(dut, f)
        st = await peek(dut, A(0, STATUS))
        assert (st & ~0x20) == 0x100C0, "btr %s st %s" % (hex(btr), hex(st))
        assert await peek(dut, A(1, STATUS)) == 0x80


@cocotb.test()
async def test_tx_start_timing_and_abort(dut):
    await start(dut)
    fr = (0, 0, 0x5A3 << 18, 2, 0xBEEF)
    for variant in (0, 1):
        if variant:
            await reset_dut(dut)
        w = await wr(dut, A(0, MODE), 0)
        await load_tx(dut, 0, fr)
        s13 = w + 7 + 9 * 13
        if variant == 0:
            e = s13
            s = s13 + 9
        else:
            e = s13 - 1
            s = s13
        await goto(dut, w + 96)
        assert fst(await peek(dut, A(0, STATUS))) == 0
        await goto(dut, w + 97)
        assert fst(await peek(dut, A(0, STATUS))) == 1
        cap = start_capture(dut)
        await write_at(dut, e, A(0, CMD), 1)
        st = await peek(dut, A(0, STATUS))
        assert st & 0x1C == 0x4 and fst(st) == 1, hex(st)
        await goto(dut, s - 1)
        st = await peek(dut, A(0, STATUS))
        assert fst(st) == 1 and st & 0x10 == 0, hex(st)
        await goto(dut, s)
        st = await peek(dut, A(0, STATUS))
        assert fst(st) == 2 and (st & 0x7C) == 0x34, hex(st)
        assert int(dut.can0_tx_o.value) == 1
        await goto(dut, s + 1)
        assert int(dut.can0_tx_o.value) == 1
        await goto(dut, s + 2)
        assert int(dut.can0_tx_o.value) == 0
        await goto(dut, s + 8)
        assert fst(await peek(dut, A(0, STATUS))) == 2
        await goto(dut, s + 9)
        assert fst(await peek(dut, A(0, STATUS))) == 3
        if variant == 1:
            cap["on"] = False
            continue
        # locked buffer
        await wr(dut, A(0, TXID), 0x1234)
        assert await reg(dut, A(0, TXID)) == (0x5A3 << 18)
        await write_at(dut, EDGE[0] + 4, A(0, CMD), 2)
        st = await peek(dut, A(0, STATUS))
        assert st & 0x1C == 0x1C, hex(st)
        assert await peek(dut, A(0, INTF)) == 0
        v = await wait_for(dut, A(0, STATUS), 0x4, 0, 2000, "abort")
        assert v & 0x1C == 0, hex(v)
        await cycles(dut, 300)
        cap["on"] = False
        assert await reg(dut, A(0, INTF)) == 0x104
        assert await reg(dut, A(0, ERRCNT)) == 8
        assert await reg(dut, A(0, ERRCAP)) == 0xC
        st = await reg(dut, A(0, STATUS))
        assert fst(st) == 1 and st & 0x1C == 0, hex(st)
        exp = encode(fr) + [1, 1] + [0] * 6 + [1] * 11
        bits = pin_bits(cap["p0"])
        assert bits[:len(exp)] == exp, "pin %s exp %s" % (str(bits[:len(exp)]), str(exp))
        assert all(x == 1 for x in cap["p1"])


@cocotb.test()
async def test_tx_rx_frames(dut):
    await start(dut)
    await wr(dut, A(0, MODE), 0)
    await wr(dut, A(1, MODE), 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    frames = [
        (0, 0, (0x123 << 18) | 0x2AAAA, 8, 0x0123456789ABCDEF),
        (1, 0, 0x15555555, 3, 0x00A1B2C3),
        (0, 1, 0x7F0 << 18, 5, 0x1122334455667788),
        (1, 1, 0x00000000, 0, 0),
        (0, 0, 0x7FF << 18, 15, 0xFEDCBA9876543210),
        (0, 0, 0, 0, 0),
        (1, 0, 0x1FFFFFFF, 8, 0xFFFFFFFFFFFFFFFF),
        (1, 1, 0x0ABCDEF5, 12, 0x5555),
    ]
    se = find_stuff_end_frame()
    if se is not None:
        frames.append(se)
    rng = random.Random(4321)
    for _ in range(4):
        ide = rng.randint(0, 1)
        frames.append((ide, rng.randint(0, 1) if rng.random() < 0.3 else 0,
                       rng.getrandbits(29), rng.randint(0, 15), rng.getrandbits(64)))
    for i, fr in enumerate(frames):
        tx = i % 2
        rx = 1 - tx
        await load_tx(dut, tx, fr)
        cap = start_capture(dut)
        await wr(dut, A(tx, CMD), 1)
        await wait_for(dut, A(tx, INTF), 2, 2, 4000, "TXI")
        await cycles(dut, 150)
        cap["on"] = False
        assert await reg(dut, A(tx, INTF)) == 0x2
        assert await reg(dut, A(rx, INTF)) == 0x1
        st = await reg(dut, A(tx, STATUS))
        assert (st & ~0x20) == 0x100C0, hex(st)
        st = await reg(dut, A(rx, STATUS))
        assert (st & ~0x20) == 0x100C0 | 0x1001, hex(st)
        assert await reg(dut, A(0, ERRCNT)) == 0
        assert await reg(dut, A(1, ERRCNT)) == 0
        assert await reg(dut, A(0, ERRCAP)) == 0
        assert await reg(dut, A(1, ERRCAP)) == 0
        got = await read_rx(dut, rx)
        assert got == rx_expect(fr), "frame %d got %s exp %s" % (i, str(got), str(rx_expect(fr)))
        ps = cap["p0"] if tx == 0 else cap["p1"]
        pr = cap["p1"] if tx == 0 else cap["p0"]
        stf = encode(fr)
        exp = stf + [1] * 10
        bits = pin_bits(ps)
        assert bits[:len(exp)] == exp, "frame %d pin mismatch" % i
        zr = zero_runs(pr)
        assert len(zr) == 1 and 7 <= zr[0][1] <= 11, str(zr)
        sof = ps.index(0)
        off = zr[0][0] - (sof + 9 * (len(stf) + 1))
        assert 0 <= off <= 5, "ack offset %d" % off
        await wr(dut, A(rx, CMD), 4)
        st = await reg(dut, A(rx, STATUS))
        assert rxlvl(st) == 0 and st & 3 == 0
        assert await read_rx(dut, rx) == [0, 0, 0, 0]
        await clear_intf(dut)


@cocotb.test()
async def test_arbitration(dut):
    await start(dut)
    cases = [
        ((0, 0, 0x100 << 18, 1, 0x11), (0, 0, 0x101 << 18, 2, 0x2222), 1, 10),
        ((0, 0, 0x2AA << 18, 0, 0), (1, 0, (0x2AA << 18) | 0x1234, 1, 0x77), 1, 11),
        ((1, 0, 0x0ABCDEF1, 2, 0x3344), (1, 0, 0x0ABCDEF0, 1, 0x99), 0, 30),
        ((1, 0, 0x00012345, 1, 0x42), (1, 1, 0x00012345, 4, 0), 1, 31),
        ((0, 1, 0x555 << 18, 2, 0), (1, 0, 0x555 << 18, 3, 0xABCDEF), 1, 12),
        ((0, 0, 0x400 << 18, 1, 0x01), (0, 0, 0x000 << 18, 1, 0x02), 0, 0),
        ((1, 0, 0x123 << 18, 1, 0x0F), (1, 0, (0x123 << 18) | 0x20000, 1, 0xF0), 1, 13),
    ]
    first = True
    for f0, f1, loser, pos in cases:
        if not first:
            await reset_dut(dut)
        first = False
        w0 = await wr(dut, A(0, MODE), 0)
        w1 = await wr(dut, A(1, MODE), 0)
        assert w1 == w0 + 2
        await load_tx(dut, 0, f0)
        await load_tx(dut, 1, f1)
        await goto(dut, w0 + 120)
        assert fst(await peek(dut, A(0, STATUS))) == 1
        assert fst(await peek(dut, A(1, STATUS))) == 1
        now = EDGE[0]
        k = (now + 10 - (w0 + 7)) // 9 + 1
        s = w0 + 7 + 9 * k
        cap = start_capture(dut)
        await write_at(dut, s - 5, A(0, CMD), 1)
        await write_at(dut, s - 3, A(1, CMD), 1)
        await wait_for(dut, A(0, INTF), 2, 2, 5000, "TXI0")
        await wait_for(dut, A(1, INTF), 2, 2, 5000, "TXI1")
        await cycles(dut, 150)
        cap["on"] = False
        winner = 1 - loser
        frs = (f0, f1)
        assert await reg(dut, A(loser, INTF)) == 0x13
        assert await reg(dut, A(winner, INTF)) == 0x03
        await FallingEdge(dut.PCLK)
        v = await rd(dut, A(loser, ALC))
        assert v == 0x80 | pos, "ALC %s exp %s" % (hex(v), hex(0x80 | pos))
        v = await rd(dut, A(loser, ALC))
        assert v == pos, hex(v)
        assert await rd(dut, A(winner, ALC)) == 0
        assert await reg(dut, A(0, ERRCNT)) == 0
        assert await reg(dut, A(1, ERRCNT)) == 0
        assert await reg(dut, A(0, ERRCAP)) == 0
        assert await reg(dut, A(1, ERRCAP)) == 0
        assert rxlvl(await reg(dut, A(0, STATUS))) == 1
        assert rxlvl(await reg(dut, A(1, STATUS))) == 1
        assert await read_rx(dut, loser) == rx_expect(frs[winner])
        assert await read_rx(dut, winner) == rx_expect(frs[loser])
        pw = cap["p0"] if winner == 0 else cap["p1"]
        exp = encode(frs[winner]) + [1] * 10
        assert pin_bits(pw)[:len(exp)] == exp


@cocotb.test()
async def test_loopback(dut):
    await start(dut)
    await wr(dut, A(0, MODE), 0x4)
    assert await reg(dut, A(0, MODE)) == 0x4
    await wr(dut, A(1, MODE), 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    fr = (1, 0, 0x1234567, 15, 0x8877665544332211)
    await load_tx(dut, 0, fr)
    cap = start_capture(dut)
    await wr(dut, A(0, CMD), 1)
    await wait_for(dut, A(0, INTF), 2, 2, 4000, "TXI")
    await cycles(dut, 150)
    cap["on"] = False
    assert all(x == 1 for x in cap["p0"])
    assert all(x == 1 for x in cap["p1"])
    assert await reg(dut, A(0, INTF)) == 0x3
    assert await reg(dut, A(0, ERRCNT)) == 0
    st = await reg(dut, A(0, STATUS))
    assert rxlvl(st) == 1 and fst(st) == 1
    assert await read_rx(dut, 0) == rx_expect(fr)
    assert await reg(dut, A(1, INTF)) == 0
    st = await reg(dut, A(1, STATUS))
    assert rxlvl(st) == 0 and fst(st) == 1
    await clear_intf(dut)
    # rejected by filter
    await wr(dut, A(0, AMASK), 0x7FFFFFFF)
    fr2 = (0, 0, 0x001 << 18, 1, 0x5)
    await load_tx(dut, 0, fr2)
    await wr(dut, A(0, CMD), 1)
    await wait_for(dut, A(0, INTF), 2, 2, 4000, "TXI")
    await cycles(dut, 150)
    assert await reg(dut, A(0, INTF)) == 0x2
    assert rxlvl(await reg(dut, A(0, STATUS))) == 1
    await clear_intf(dut)
    fr3 = (0, 0, 0, 2, 0xA55A)
    await load_tx(dut, 0, fr3)
    await wr(dut, A(0, CMD), 1)
    await wait_for(dut, A(0, INTF), 2, 2, 4000, "TXI")
    await cycles(dut, 150)
    assert await reg(dut, A(0, INTF)) == 0x3
    assert rxlvl(await reg(dut, A(0, STATUS))) == 2
    # FIFO kept in reset mode, RXREL works there
    await wr(dut, A(0, MODE), 0x5)
    st = await reg(dut, A(0, STATUS))
    assert rxlvl(st) == 2 and fst(st) == 0
    assert await read_rx(dut, 0) == rx_expect(fr)
    await wr(dut, A(0, CMD), 4)
    assert rxlvl(await reg(dut, A(0, STATUS))) == 1
    assert await read_rx(dut, 0) == rx_expect(fr3)


@cocotb.test()
async def test_external_rx_filter_fifo(dut):
    await start(dut)
    await wr(dut, A(0, ACODE), 0x120 << 18)
    await wr(dut, A(0, AMASK), (1 << 30) | (1 << 29) | (0x7F0 << 18))
    await wr(dut, A(0, MODE), 0)
    await wr(dut, A(1, MODE), 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    fs = [
        (0, 0, 0x123 << 18, 4, 0xDEADBEEF),
        (0, 0, 0x223 << 18, 1, 0x11),
        (0, 1, 0x125 << 18, 3, 0),
        (1, 0, (0x120 << 18) | 1, 2, 0x3344),
        (0, 0, 0x12A << 18, 8, 0x0102030405060708),
    ]
    exp_intf = [(1, 1), (0, 1), (0, 1), (0, 1), (1, 8)]
    for i, fr in enumerate(fs):
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        await clear_intf(dut)
        cap = start_capture(dut)
        await drive(dut, encode(fr) + [1] * 22)
        cap["on"] = False
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        assert run_bits(cap["p0"]) == [1], str(zero_runs(cap["p0"]))
        assert run_bits(cap["p1"]) == [1], str(zero_runs(cap["p1"]))
        assert await reg(dut, A(0, INTF)) == exp_intf[i][0], "frame %d" % i
        assert await reg(dut, A(1, INTF)) == exp_intf[i][1], "frame %d" % i
    assert (await reg(dut, A(1, STATUS))) & 0x7003 == 0x4003
    assert (await reg(dut, A(0, STATUS))) & 0x7003 == 0x2001
    assert await reg(dut, A(0, ERRCNT)) == 0
    assert await reg(dut, A(1, ERRCNT)) == 0
    for k in range(4):
        assert await read_rx(dut, 1) == rx_expect(fs[k]), "entry %d" % k
        await wr(dut, A(1, CMD), 4)
        assert rxlvl(await reg(dut, A(1, STATUS))) == 3 - k
    assert await read_rx(dut, 1) == [0, 0, 0, 0]
    await wr(dut, A(1, CMD), 4)
    assert rxlvl(await reg(dut, A(1, STATUS))) == 0
    assert await read_rx(dut, 0) == rx_expect(fs[0])
    await wr(dut, A(0, CMD), 4)
    assert await read_rx(dut, 0) == rx_expect(fs[4])
    await wr(dut, A(0, CMD), 4)
    assert rxlvl(await reg(dut, A(0, STATUS))) == 0
    f6 = (1, 1, 0x1F0000AB, 7, 0x99)
    await clear_intf(dut)
    await drive(dut, encode(f6) + [1] * 22)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    assert await reg(dut, A(0, INTF)) == 0
    assert await reg(dut, A(1, INTF)) == 1
    assert rxlvl(await reg(dut, A(1, STATUS))) == 1
    assert await read_rx(dut, 1) == rx_expect(f6)


@cocotb.test()
async def test_rx_errors(dut):
    await start(dut)
    await wr(dut, A(0, MODE), 0)
    await wr(dut, A(1, MODE), 0)
    fr = (0, 0, 0x3A5 << 18, 2, 0xC3A5)
    good = (1, 0, 0x0ABCDE12, 4, 0x89ABCDEF)
    raw = encode(fr)
    n = len(raw)
    bad_crc = encode(fr, 1)
    steps = [
        # (bits, exp_intf, rec, errcap, runs, stored)
        (bad_crc + [1] * 40, 0x4, 1, 5, [6], None),
        (encode(good) + [1] * 30, 0x1, 0, 5, [1], good),
        ([0] + [1] * 6 + [1] * 40, 0x4, 1, 2, [6], None),
        (raw + [0] + [1] * 40, 0x4, 2, 3, [6], None),
        (raw + [1, 1, 0] + [1] * 40, 0x4, 2, 3, [1, 6], None),
        (raw + [1, 1, 1] + [1] * 5 + [0] + [1] * 40, 0x4, 2, 3, [1, 6], None),
        (raw + [1, 1, 1] + [1] * 6 + [0] + [1] * 40, 0x201, 1, 3, [1, 6], fr),
        (bad_crc + [1, 1, 1] + [1] * 6 + [0] * 8 + [1] * 40, 0x4, 18, 5, [6], None),
        (encode(good) + [1] * 30, 0x1, 17, 5, [1], good),
    ]
    assert n == len(bad_crc) or True
    for idx, (bits, ei, rec, ecap, runs, stored) in enumerate(steps):
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        await clear_intf(dut)
        cap = start_capture(dut)
        await drive(dut, bits)
        cap["on"] = False
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        for ch in (0, 1):
            pins = cap["p0"] if ch == 0 else cap["p1"]
            assert run_bits(pins) == runs, "step %d ch%d runs %s" % (idx, ch, str(zero_runs(pins)))
            got = await reg(dut, A(ch, INTF))
            assert got == ei, "step %d ch%d INTF %s" % (idx, ch, hex(got))
            got = await reg(dut, A(ch, ERRCNT))
            assert got == rec << 16, "step %d ch%d ERRCNT %s" % (idx, ch, hex(got))
            assert await reg(dut, A(ch, ERRCAP)) == ecap, "step %d" % idx
            st = await reg(dut, A(ch, STATUS))
            if stored is None:
                assert rxlvl(st) == 0, "step %d" % idx
            else:
                assert rxlvl(st) == 1, "step %d" % idx
                assert await read_rx(dut, ch) == rx_expect(stored)
                await wr(dut, A(ch, CMD), 4)


@cocotb.test()
async def test_passive_receiver(dut):
    await start(dut)
    await wr(dut, A(1, ERRCNT), 130 << 16)
    await wr(dut, A(1, MODE), 0)
    await wait_idle(dut, 1)
    assert (await reg(dut, A(1, STATUS))) & 0x700 == 0x300
    await clear_intf(dut)
    fr = (0, 0, 0x1C7 << 18, 3, 0x123456)
    cap = start_capture(dut)
    await drive(dut, encode(fr, 0x10) + [1] * 40)
    cap["on"] = False
    await wait_idle(dut, 1)
    assert all(x == 1 for x in cap["p1"])
    assert await reg(dut, A(1, ERRCNT)) == 131 << 16
    assert await reg(dut, A(1, ERRCAP)) == 5
    assert await reg(dut, A(1, INTF)) == 0x4
    await clear_intf(dut)
    cap = start_capture(dut)
    await drive(dut, encode(fr) + [1] * 30)
    cap["on"] = False
    await wait_idle(dut, 1)
    assert run_bits(cap["p1"]) == [1]
    assert await reg(dut, A(1, ERRCNT)) == 119 << 16
    assert await reg(dut, A(1, INTF)) == 0x41
    assert (await reg(dut, A(1, STATUS))) & 0x700 == 0x100
    assert await read_rx(dut, 1) == rx_expect(fr)


@cocotb.test()
async def test_ack_error_to_passive(dut):
    await start(dut)
    await wr(dut, A(0, MODE), 0)
    await wait_idle(dut, 0)
    await load_tx(dut, 0, (0, 0, 0x2B4 << 18, 0, 0))
    await wr(dut, A(0, CMD), 1)
    await wait_for(dut, A(0, ERRCNT), 0x1FF, 128, 20000, "TEC 128")
    assert await reg(dut, A(0, INTF)) == 0x64
    assert await reg(dut, A(0, ERRCAP)) == 0xC
    st = await reg(dut, A(0, STATUS))
    assert st & 0x700 == 0x300 and st & 0x4
    seen_susp = False
    for _ in range(3000):
        await FallingEdge(dut.PCLK)
        if fst(await peek(dut, A(0, STATUS))) == 9:
            seen_susp = True
    assert seen_susp
    assert await reg(dut, A(0, ERRCNT)) == 128
    await wr(dut, A(0, CMD), 2)
    await wait_for(dut, A(0, STATUS), 0xC, 0, 3000, "abort")
    intf = await reg(dut, A(0, INTF))
    assert intf & 0x100 and not (intf & 0x2)
    await wait_idle(dut, 0)
    assert await reg(dut, A(0, ERRCNT)) == 128
    assert await reg(dut, A(1, STATUS)) == 0x80


@cocotb.test()
async def test_bus_off_and_recovery(dut):
    await start(dut)
    await wr(dut, A(0, ERRCNT), 250)
    assert (await reg(dut, A(0, STATUS))) & 0x700 == 0x300
    await wr(dut, A(0, MODE), 0)
    await wait_idle(dut, 0)
    await clear_intf(dut)
    await load_tx(dut, 0, (0, 0, 0x0F0 << 18, 8, 0xFFFFFFFFFFFFFFFF))
    await wr(dut, A(0, CMD), 1)
    for _ in range(400):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            break
    assert int(dut.can0_tx_o.value) == 0
    await cycles(dut, 22 * 9)
    dut.can_rx_i.value = 0
    await wait_for(dut, A(0, STATUS), 0x400, 0x400, 300, "bus off")
    assert int(dut.can0_tx_o.value) == 1
    st = await reg(dut, A(0, STATUS))
    assert fst(st) == 0 and st & 0x3C == 0, hex(st)
    assert await reg(dut, A(0, ERRCNT)) == 258
    assert await reg(dut, A(0, ERRCAP)) == 0x9
    assert await reg(dut, A(0, INTF)) == 0x84
    await wr(dut, A(0, CMD), 1)
    assert (await reg(dut, A(0, STATUS))) & 0x4 == 0
    for _ in range(270):
        await FallingEdge(dut.PCLK)
        assert int(dut.can0_tx_o.value) == 1
    assert await reg(dut, A(0, ERRCNT)) == 258
    dut.can_rx_i.value = 1
    await wr(dut, A(0, INTF), 0x3FF)
    await cycles(dut, 5 * 99 + 40)
    rc = (await reg(dut, A(0, ERRCNT))) >> 24
    assert 4 <= rc <= 6, str(rc)
    await wait_for(dut, A(0, STATUS), 0x400, 0, 14000, "recovery")
    await cycles(dut, 2)
    assert await reg(dut, A(0, ERRCNT)) == 0
    assert fst(await reg(dut, A(0, STATUS))) == 1
    assert (await reg(dut, A(0, INTF))) & 0xE0 == 0xE0


@cocotb.test()
async def test_recovery_timing(dut):
    await start(dut)
    e1 = await wr(dut, A(0, ERRCNT), 256)
    await goto(dut, e1 + 1)
    assert await peek(dut, A(0, INTF)) == 0xE0
    await wr(dut, A(0, INTF), 0x3FF)
    w = await wr(dut, A(0, MODE), 0)
    await wr(dut, A(0, CMD), 1)
    assert (await peek(dut, A(0, STATUS))) & 0x4 == 0
    await goto(dut, w + 96)
    assert await peek(dut, A(0, ERRCNT)) == 256
    await goto(dut, w + 97)
    assert await peek(dut, A(0, ERRCNT)) == (1 << 24) | 256
    await goto(dut, w + 99 * 2 - 3)
    assert await peek(dut, A(0, ERRCNT)) == (1 << 24) | 256
    await goto(dut, w + 99 * 2 - 2)
    assert await peek(dut, A(0, ERRCNT)) == (2 << 24) | 256
    await goto(dut, w + 12669)
    assert await peek(dut, A(0, ERRCNT)) == (127 << 24) | 256
    st = await peek(dut, A(0, STATUS))
    assert fst(st) == 0 and st & 0x400
    await goto(dut, w + 12670)
    assert await peek(dut, A(0, ERRCNT)) == 0
    st = await peek(dut, A(0, STATUS))
    assert fst(st) == 1 and st & 0x700 == 0, hex(st)
    assert await peek(dut, A(0, INTF)) == 0
    await goto(dut, w + 12671)
    assert await peek(dut, A(0, INTF)) == 0xE0
    # reset mode entry during recovery
    await reset_dut(dut)
    await wr(dut, A(0, ERRCNT), 300)
    w = await wr(dut, A(0, MODE), 0)
    await goto(dut, w + 99 * 3 - 2)
    assert await peek(dut, A(0, ERRCNT)) == (3 << 24) | 300
    await wr(dut, A(0, MODE), 1)
    assert await peek(dut, A(0, ERRCNT)) == 300
    st = await peek(dut, A(0, STATUS))
    assert fst(st) == 0 and st & 0x400


@cocotb.test()
async def test_listen_only(dut):
    await start(dut)
    await wr(dut, A(0, MODE), 0x2)
    await wr(dut, A(1, MODE), 0)
    assert await reg(dut, A(0, MODE)) == 0x2
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    await wr(dut, A(0, INTE), 0x100)
    cap = start_capture(dut)
    await wr(dut, A(0, CMD), 1)
    assert (await reg(dut, A(0, STATUS))) & 0x4
    await cycles(dut, 300)
    st = await reg(dut, A(0, STATUS))
    assert st & 0x3C == 0x4 and fst(st) == 1, hex(st)
    for off, v in ((TXID, 0x12345678), (TXDLC, 5), (TXD0, 0xAAAA5555), (TXD1, 0x5555AAAA)):
        await wr(dut, A(0, off), v)
        assert await reg(dut, A(0, off)) == 0
    await FallingEdge(dut.PCLK)
    e = await wr(dut, A(0, CMD), 2)
    assert (await peek(dut, A(0, STATUS))) & 0xC == 0
    assert await peek(dut, A(0, INTF)) == 0x100
    assert await peek(dut, GINT) == 1
    assert int(dut.IRQ.value) == 0
    await goto(dut, e + 1)
    assert int(dut.IRQ.value) == 1
    await wr(dut, A(0, INTF), 0x3FF)
    await wr(dut, A(0, CMD), 3)
    assert (await reg(dut, A(0, STATUS))) & 0x4 == 0x4
    assert await reg(dut, A(0, INTF)) == 0
    await wr(dut, A(0, CMD), 3)
    assert (await reg(dut, A(0, STATUS))) & 0x4 == 0
    assert await reg(dut, A(0, INTF)) == 0x100
    await wr(dut, A(0, INTF), 0x3FF)
    await wr(dut, A(0, INTE), 0)
    cap["on"] = False
    assert all(x == 1 for x in cap["p0"])
    # ch1 transmits, LOM ch0 does not acknowledge
    await load_tx(dut, 1, (0, 0, 0x321 << 18, 1, 0x5A))
    cap = start_capture(dut)
    await wr(dut, A(1, CMD), 1)
    await cycles(dut, 2500)
    await wr(dut, A(1, CMD), 2)
    await wait_for(dut, A(1, STATUS), 0x4, 0, 3000, "abort ch1")
    await cycles(dut, 300)
    cap["on"] = False
    assert all(x == 1 for x in cap["p0"])
    assert await reg(dut, A(0, ERRCNT)) == 0
    assert await reg(dut, A(0, ERRCAP)) == 3
    assert (await reg(dut, A(0, INTF))) & 0x4
    assert rxlvl(await reg(dut, A(0, STATUS))) == 0
    ec = await reg(dut, A(1, ERRCNT))
    tec = ec & 0x1FF
    assert (ec >> 16) == 0 and tec > 0 and tec % 8 == 0, hex(ec)
    assert await reg(dut, A(1, ERRCAP)) == 0xC
    i1 = await reg(dut, A(1, INTF))
    assert i1 & 0x100 and not (i1 & 0x2)
    # LOM reception
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    await clear_intf(dut)
    fr = (0, 0, 0x456 << 18, 2, 0x1234)
    cap = start_capture(dut)
    await drive(dut, encode(fr) + [1] * 30)
    cap["on"] = False
    await wait_idle(dut, 0)
    assert all(x == 1 for x in cap["p0"])
    assert run_bits(cap["p1"]) == [1]
    assert await reg(dut, A(0, INTF)) == 0x1
    assert await read_rx(dut, 0) == rx_expect(fr)
    assert await reg(dut, A(0, ERRCNT)) == 0


@cocotb.test()
async def test_overload(dut):
    await start(dut)
    await wr(dut, A(1, MODE), 0x8)
    await wr(dut, A(0, MODE), 0)
    assert await reg(dut, A(1, MODE)) == 0x8
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    fs = [(0, 0, (0x100 + k) << 18, k + 1, 0x1111 * (k + 1)) for k in range(5)]
    for i, fr in enumerate(fs):
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        await clear_intf(dut)
        cap = start_capture(dut)
        await drive(dut, encode(fr) + [1] * 60)
        cap["on"] = False
        await wait_idle(dut, 0)
        await wait_idle(dut, 1)
        if i < 3:
            ei, runs = 0x1, [1]
        elif i == 3:
            ei, runs = 0x201, [1, 6, 6]
        else:
            ei, runs = 0x208, [1, 6, 6]
        for ch in (0, 1):
            pins = cap["p0"] if ch == 0 else cap["p1"]
            assert run_bits(pins) == runs, "frame %d ch%d %s" % (i, ch, str(zero_runs(pins)))
            got = await reg(dut, A(ch, INTF))
            assert got == ei, "frame %d ch%d INTF %s" % (i, ch, hex(got))
            assert await reg(dut, A(ch, ERRCNT)) == 0
            assert rxlvl(await reg(dut, A(ch, STATUS))) == min(i + 1, 4)
    for ch in (0, 1):
        for k in range(4):
            assert await read_rx(dut, ch) == rx_expect(fs[k])
            await wr(dut, A(ch, CMD), 4)
        assert rxlvl(await reg(dut, A(ch, STATUS))) == 0


@cocotb.test()
async def test_reset_mode_entry_mid_frame(dut):
    await start(dut)
    await wr(dut, A(0, MODE), 0)
    await wr(dut, A(1, MODE), 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    fr = (0, 0, 0x0F3 << 18, 2, 0x4321)
    await load_tx(dut, 0, fr)
    await wr(dut, A(0, CMD), 1)
    for _ in range(300):
        await FallingEdge(dut.PCLK)
        if int(dut.can0_tx_o.value) == 0:
            break
    assert int(dut.can0_tx_o.value) == 0
    await wr(dut, A(0, MODE), 1)
    assert int(dut.can0_tx_o.value) == 1
    st = await peek(dut, A(0, STATUS))
    assert fst(st) == 0 and st & 0x3C == 0, hex(st)
    assert await peek(dut, A(0, INTF)) == 0
    assert await peek(dut, A(0, ERRCNT)) == 0
    assert await peek(dut, A(0, MODE)) == 1
    for _ in range(50):
        await FallingEdge(dut.PCLK)
        assert int(dut.can0_tx_o.value) == 1
    await wr(dut, A(0, MODE), 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    await clear_intf(dut)
    await wr(dut, A(0, CMD), 1)
    await wait_for(dut, A(0, INTF), 2, 2, 4000, "TXI")
    await cycles(dut, 150)
    assert await reg(dut, A(0, INTF)) == 0x2
    assert await read_rx(dut, 1) == rx_expect(fr)
    assert await reg(dut, A(0, ERRCNT)) == 0
