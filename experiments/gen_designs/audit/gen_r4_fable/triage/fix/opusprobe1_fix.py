import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

CLK_NS = 10

MODE, CMD, STATUS, BTR, ERRCNT, ALC, INTF, INTE = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
ACODE, AMASK, TXID, TXDLC, TXD0, TXD1 = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34
RXID, RXDLC, RXD0, RXD1, ERRCAP = 0x38, 0x3C, 0x40, 0x44, 0x48
GINT, VERSION = 0x200, 0x204


def A(ch, off):
    return ch * 0x100 + off


def bitsof(v, n):
    return [(v >> (n - 1 - i)) & 1 for i in range(n)]


def crc15(bits):
    crc = 0
    for b in bits:
        nxt = b ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if nxt:
            crc ^= 0x4599
    return crc


def stuff(bits):
    out = []
    last = None
    cnt = 0
    for x in bits:
        out.append(x)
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
    return out


def frame_bits(ide, rtr, ident, dlc, data64, crc_xor=0):
    """Stuffed part (SOF .. CRC incl. trailing stuff bit)."""
    b = [0]
    b += bitsof((ident >> 18) & 0x7FF, 11)
    if ide:
        b += [1, 1] + bitsof(ident & 0x3FFFF, 18) + [rtr, 0, 0]
    else:
        b += [rtr, 0, 0]
    b += bitsof(dlc, 4)
    if not rtr:
        for k in range(min(dlc, 8)):
            b += bitsof((data64 >> (8 * k)) & 0xFF, 8)
    crc = crc15(b) ^ crc_xor
    b += bitsof(crc, 15)
    return stuff(b)


def exp_rxid(ide, rtr, ident):
    idv = ident & 0x1FFFFFFF if ide else ident & (0x7FF << 18)
    return (ide << 30) | (rtr << 29) | idv


def exp_data(data64, dlc, rtr):
    n = 0 if rtr else min(dlc, 8)
    return data64 & ((1 << (8 * n)) - 1)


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


async def peek(dut, addr):
    """Combinational read without a transfer."""
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await ReadOnly()
    return int(dut.PRDATA.value)


async def wait_until(dut, addr, cond, maxc, msg):
    v = 0
    for _ in range(maxc):
        v = await peek(dut, addr)
        if cond(v):
            return v
    assert False, f"timeout: {msg} (last 0x{v:08x})"


def fst(v):
    return (v >> 16) & 0xF


async def wait_idle(dut, ch, maxc=600):
    await wait_until(dut, A(ch, STATUS), lambda v: fst(v) == 1, maxc, f"ch{ch} idle")


async def load_tx(dut, ch, ide, rtr, ident, dlc, data64):
    await apb_write(dut, A(ch, TXID), (ide << 30) | (rtr << 29) | (ident & 0x1FFFFFFF))
    await apb_write(dut, A(ch, TXDLC), dlc)
    await apb_write(dut, A(ch, TXD0), data64 & 0xFFFFFFFF)
    await apb_write(dut, A(ch, TXD1), (data64 >> 32) & 0xFFFFFFFF)


async def check_rx(dut, ch, ide, rtr, ident, dlc, data64):
    assert await peek(dut, A(ch, RXID)) == exp_rxid(ide, rtr, ident)
    assert await peek(dut, A(ch, RXDLC)) == dlc
    d = exp_data(data64, dlc, rtr)
    assert await peek(dut, A(ch, RXD0)) == d & 0xFFFFFFFF
    assert await peek(dut, A(ch, RXD1)) == (d >> 32) & 0xFFFFFFFF


async def monitor(dut, sig, out, stop):
    while not stop[0]:
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        out.append(int(sig.value))


@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    await ClockCycles(dut.PCLK, 2)
    exp = {MODE: 1, STATUS: 0x80, BTR: 0x00011300}
    for ch in (0, 1):
        for off in list(range(0, 0x4C, 4)) + [0x4C, 0x80, 0xFC]:
            v = await peek(dut, A(ch, off))
            assert v == exp.get(off, 0), f"ch{ch} off {off:#x} = {v:#x}"
    assert await peek(dut, GINT) == 0
    assert await peek(dut, VERSION) == 0x43414E32
    assert await peek(dut, 0x1204) == 0x43414E32
    assert await peek(dut, 0x207) == 0x43414E32
    for a in (0x208, 0x2FC, 0x300, 0xF00):
        assert await peek(dut, a) == 0
    assert await peek(dut, 0xF204) == 0x43414E32  # FIX: PADDR[31:12] ignored (spec l.21), 0xF204 decodes as VERSION
    assert int(dut.PREADY.value) == 1
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_register_access(dut):
    await start(dut)
    for ch in (0, 1):
        await apb_write(dut, A(ch, INTE), 0xFFFFFFFF)
        assert await peek(dut, A(ch, INTE)) == 0x3FF
        for off in (ACODE, AMASK, TXID):
            await apb_write(dut, A(ch, off), 0xFFFFFFFF)
            assert await peek(dut, A(ch, off)) == 0x7FFFFFFF
        await apb_write(dut, A(ch, TXDLC), 0xFFFFFFFF)
        assert await peek(dut, A(ch, TXDLC)) == 0xF
        for off in (TXD0, TXD1):
            await apb_write(dut, A(ch, off), 0xFFFFFFFF)
            assert await peek(dut, A(ch, off)) == 0xFFFFFFFF
        for off in (STATUS, ALC, INTF, RXID, RXDLC, RXD0, RXD1, ERRCAP, CMD):
            await apb_write(dut, A(ch, off), 0xFFFFFFFF)
        assert await peek(dut, A(ch, STATUS)) == 0x80
        for off in (ALC, INTF, RXID, RXDLC, RXD0, RXD1, ERRCAP, CMD):
            assert await peek(dut, A(ch, off)) == 0, f"off {off:#x}"
        await apb_write(dut, A(ch, INTE), 0)
    await apb_write(dut, GINT, 0xFFFFFFFF)
    await apb_write(dut, VERSION, 0)
    assert await peek(dut, VERSION) == 0x43414E32
    assert await peek(dut, GINT) == 0
    # address aliasing
    await apb_write(dut, 0xFFFFF023, 0x12345678)
    assert await peek(dut, A(0, ACODE)) == 0x12345678
    assert await peek(dut, A(1, ACODE)) == 0x7FFFFFFF
    await apb_write(dut, 0x00003124, 0x0BADCAFE)
    assert await peek(dut, A(1, AMASK)) == 0x0BADCAFE
    # unmapped writes do nothing
    await apb_write(dut, 0x34C, 0xFFFFFFFF)
    await apb_write(dut, 0x04C, 0xFFFFFFFF)
    assert await peek(dut, 0x04C) == 0
    # BTR / ERRCNT only in reset mode
    await apb_write(dut, A(0, BTR), 0xFFFFFFFF)
    assert await peek(dut, A(0, BTR)) == 0x003777FF
    await apb_write(dut, A(0, ERRCNT), 0xFFFFFFFF)
    assert await peek(dut, A(0, ERRCNT)) == 0x00FF01FF
    await apb_write(dut, A(0, ERRCNT), 0x00050007)
    assert await peek(dut, A(0, ERRCNT)) == 0x00050007
    await apb_write(dut, A(0, MODE), 0)
    await apb_write(dut, A(0, BTR), 0)
    await apb_write(dut, A(0, ERRCNT), 0)
    assert await peek(dut, A(0, BTR)) == 0x003777FF
    assert await peek(dut, A(0, ERRCNT)) == 0x00050007
    await apb_write(dut, A(0, MODE), 1)
    await apb_write(dut, A(0, ERRCNT), 0)
    assert await peek(dut, A(0, ERRCNT)) == 0
    # MODE rules on ch1
    await apb_write(dut, A(1, BTR), 0xFF)
    await apb_write(dut, A(1, MODE), 0xFFFFFFFF)
    assert await peek(dut, A(1, MODE)) == 0xF
    await apb_write(dut, A(1, MODE), 0xE)
    assert await peek(dut, A(1, MODE)) == 0xE
    await apb_write(dut, A(1, MODE), 0x1)
    assert await peek(dut, A(1, MODE)) == 0xF
    await apb_write(dut, A(1, MODE), 0x0)
    assert await peek(dut, A(1, MODE)) == 0x0
    await apb_write(dut, A(1, MODE), 0xF)
    assert await peek(dut, A(1, MODE)) == 0x1
    # TXREQ ignored in reset mode
    await apb_write(dut, A(0, CMD), 1)
    assert (await peek(dut, A(0, STATUS))) & 0x4 == 0
    await apb_write(dut, A(0, CMD), 4)
    assert ((await peek(dut, A(0, STATUS))) >> 12) & 7 == 0


@cocotb.test()
async def test_txpend_lock_abort(dut):
    await start(dut)
    await apb_write(dut, A(0, BTR), 0x000113FF)
    await apb_write(dut, A(0, MODE), 0)
    await load_tx(dut, 0, 0, 0, 0x11 << 18, 2, 0x1122334455667788)
    await apb_write(dut, A(0, CMD), 1)
    s = await peek(dut, A(0, STATUS))
    assert s & 0x1C == 0x04
    await load_tx(dut, 0, 1, 1, 0x1555, 7, 0)
    assert await peek(dut, A(0, TXID)) == 0x11 << 18
    assert await peek(dut, A(0, TXDLC)) == 2
    assert await peek(dut, A(0, TXD0)) == 0x55667788
    assert await peek(dut, A(0, TXD1)) == 0x11223344
    await apb_write(dut, A(0, CMD), 1)  # ignored, still pending
    assert (await peek(dut, A(0, STATUS))) & 0x4 == 0x4
    assert await peek(dut, A(0, INTF)) == 0
    await apb_write(dut, A(0, CMD), 2)
    assert (await peek(dut, A(0, STATUS))) & 0xC == 0
    assert await peek(dut, A(0, INTF)) == 0x100
    await apb_write(dut, A(0, TXID), 0x40001555)
    assert await peek(dut, A(0, TXID)) == 0x40001555
    await apb_write(dut, A(0, INTF), 0x100)
    assert await peek(dut, A(0, INTF)) == 0
    await apb_write(dut, A(0, CMD), 2)  # abort with nothing pending
    assert await peek(dut, A(0, INTF)) == 0
    await apb_write(dut, A(0, CMD), 3)  # TXREQ wins
    assert (await peek(dut, A(0, STATUS))) & 0x4 == 0x4
    assert await peek(dut, A(0, INTF)) == 0
    await apb_write(dut, A(0, CMD), 3)  # abort acts
    assert (await peek(dut, A(0, STATUS))) & 0x4 == 0
    assert await peek(dut, A(0, INTF)) == 0x100
    await apb_write(dut, A(0, INTF), 0x3FF)
    await apb_write(dut, A(0, CMD), 1)
    assert (await peek(dut, A(0, STATUS))) & 0x4 == 0x4
    await apb_write(dut, A(0, MODE), 1)
    s = await peek(dut, A(0, STATUS))
    assert s & 0x7C == 0 and fst(s) == 0
    assert await peek(dut, A(0, INTF)) == 0


@cocotb.test()
async def test_error_states_and_irq(dut):
    await start(dut)
    cases = [(95, 0, 0), (96, 0, 1), (0, 95, 0), (0, 96, 1), (127, 0, 1), (128, 0, 3),
             (0, 127, 1), (0, 128, 3), (255, 255, 3), (256, 0, 7), (511, 0, 7), (0, 0, 0)]
    for tec, rec, bits in cases:
        await apb_write(dut, A(1, ERRCNT), tec | (rec << 16))
        assert await peek(dut, A(1, ERRCNT)) == tec | (rec << 16)
        s = await peek(dut, A(1, STATUS))
        assert (s >> 8) & 7 == bits, f"tec {tec} rec {rec}"
    assert (await peek(dut, A(1, INTF))) & 0xE0 == 0xE0
    await apb_write(dut, A(1, INTF), 0x40)
    assert await peek(dut, A(1, INTF)) == 0xA0
    await apb_write(dut, A(1, INTF), 0x3FF)
    assert await peek(dut, A(1, INTF)) == 0
    # precise EWI / IRQ timing on ch0
    await apb_write(dut, A(0, INTE), 0x20)
    await apb_write(dut, A(0, ERRCNT), 96)
    dut.PADDR.value = A(0, INTF)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x20
    assert int(dut.IRQ.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    assert await peek(dut, GINT) == 1
    await apb_write(dut, A(0, INTF), 0x20)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, GINT) == 0
    await apb_write(dut, A(0, ERRCNT), 95)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, A(0, INTF)) == 0x20
    await apb_write(dut, A(1, INTE), 0x80)
    await apb_write(dut, A(1, ERRCNT), 300)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, GINT) == 3
    assert await peek(dut, A(1, INTF)) == 0xE0
    await apb_write(dut, A(0, INTE), 0)
    assert await peek(dut, GINT) == 2
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A(1, INTE), 0x100)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, GINT) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_async_reset(dut):
    await start(dut)
    await apb_write(dut, A(0, INTE), 0x3FF)
    await apb_write(dut, A(0, ERRCNT), 200)
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A(0, INTE)
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    dut.PADDR.value = A(0, ERRCNT)
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await peek(dut, A(0, MODE)) == 1
    assert await peek(dut, A(0, INTF)) == 0


@cocotb.test()
async def test_bus_off_recovery(dut):
    await start(dut)
    await apb_write(dut, A(0, BTR), 0)
    await apb_write(dut, A(0, ERRCNT), 256 | (50 << 16))
    s = await peek(dut, A(0, STATUS))
    assert (s >> 8) & 7 == 7
    await apb_write(dut, A(0, INTF), 0x3FF)
    await apb_write(dut, A(0, MODE), 0)
    wt = get_sim_time("ns") - 5
    await apb_write(dut, A(0, CMD), 1)  # bus off: ignored
    assert (await peek(dut, A(0, STATUS))) & 4 == 0

    async def edge_of(addr, cond, maxc, msg):
        await wait_until(dut, addr, cond, maxc, msg)
        return int(round((get_sim_time("ns") - 5 - wt) / CLK_NS))

    n1 = await edge_of(A(0, ERRCNT), lambda v: (v >> 24) & 0x7F == 1, 200, "rcvcnt 1")
    assert n1 == 43, f"first RCVCNT step at {n1}"
    v = await peek(dut, A(0, ERRCNT))
    assert v & 0xFFFFFF == 256 | (50 << 16)
    assert fst(await peek(dut, A(0, STATUS))) == 0
    n2 = await edge_of(A(0, ERRCNT), lambda v: v & 0x1FF == 0, 7000, "recovered")
    assert n2 == 5631, f"recovery at {n2}"
    assert await peek(dut, A(0, ERRCNT)) == 0
    s = await peek(dut, A(0, STATUS))
    assert fst(s) == 1 and (s >> 8) & 7 == 0
    await ClockCycles(dut.PCLK, 2)
    assert (await peek(dut, A(0, INTF))) & 0xE0 == 0xE0


@cocotb.test()
async def test_loopback_fifo_filter(dut):
    await start(dut)
    out, stop = [], [False]
    cocotb.start_soon(monitor(dut, dut.can0_tx_o, out, stop))
    await apb_write(dut, A(0, MODE), 0x4)
    await wait_idle(dut, 0)
    rng = random.Random(7)
    sent = []
    for i in range(5):
        ide = i & 1
        ident = rng.getrandbits(29)
        dlc = rng.randint(0, 8)
        data = rng.getrandbits(64)
        sent.append((ide, 0, ident, dlc, data))
        await load_tx(dut, 0, ide, 0, ident, dlc, data)
        await apb_write(dut, A(0, CMD), 1)
        await wait_until(dut, A(0, STATUS), lambda v: v & 4 == 0, 3000, "tx done")
        f = await peek(dut, A(0, INTF))
        assert f & 0x2
        if i < 4:
            assert f & 0x1 and not f & 0x8
            s = await peek(dut, A(0, STATUS))
            assert (s >> 12) & 7 == i + 1
        else:
            assert f & 0x8
        await apb_write(dut, A(0, INTF), 0x3FF)
    s = await peek(dut, A(0, STATUS))
    assert s & 3 == 3 and (s >> 12) & 7 == 4
    for i in range(4):
        await check_rx(dut, 0, *sent[i])
        await apb_write(dut, A(0, CMD), 4)
        assert ((await peek(dut, A(0, STATUS))) >> 12) & 7 == 3 - i
    assert await peek(dut, A(0, RXID)) == 0
    assert await peek(dut, A(0, ERRCNT)) == 0
    # filter
    await apb_write(dut, A(0, ACODE), 0x100 << 18)
    await apb_write(dut, A(0, AMASK), (0x7FF << 18) | (1 << 30))
    await apb_write(dut, A(0, INTE), 0x1)
    for ident, ok in ((0x101 << 18, 0), (0x100 << 18 | 0x3, 1)):
        await load_tx(dut, 0, 0, 1, ident, 3, 0)
        await apb_write(dut, A(0, CMD), 1)
        await wait_until(dut, A(0, STATUS), lambda v: v & 4 == 0, 3000, "tx done")
        await ClockCycles(dut.PCLK, 2)
        f = await peek(dut, A(0, INTF))
        assert f & 3 == (2 | ok)
        assert int(dut.IRQ.value) == ok
        assert ((await peek(dut, A(0, STATUS))) >> 12) & 7 == ok
        await apb_write(dut, A(0, INTF), 0x3FF)
    await check_rx(dut, 0, 0, 1, 0x100 << 18, 3, 0)
    stop[0] = True
    assert all(x == 1 for x in out)


@cocotb.test()
async def test_tx_waveform_and_rx(dut):
    await start(dut)
    await apb_write(dut, A(0, MODE), 0)
    await apb_write(dut, A(1, MODE), 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    rng = random.Random(11)
    frames = [(0, 0, 0x5A5 << 18, 3, rng.getrandbits(64)),
              (1, 0, 0x1ABCDEF1, 8, rng.getrandbits(64)),
              (0, 1, 0x7F0 << 18, 5, rng.getrandbits(64)),
              (1, 1, 0x00000F0F, 12, rng.getrandbits(64)),
              (0, 0, 0, 8, 0),
              (1, 0, 0x1FFFFFFF, 15, (1 << 64) - 1),
              (0, 0, 0x3FF << 18, 0, 0)]
    for fr in frames:
        await load_tx(dut, 0, *fr)
        out, stop = [], [False]
        cocotb.start_soon(monitor(dut, dut.can0_tx_o, out, stop))
        await apb_write(dut, A(0, CMD), 1)
        await wait_until(dut, A(0, STATUS), lambda v: v & 4 == 0, 3000, "tx done")
        await ClockCycles(dut.PCLK, 40)
        stop[0] = True
        await RisingEdge(dut.PCLK)
        exp = frame_bits(*fr) + [1, 1, 1, 1]
        i0 = out.index(0)
        for n, e in enumerate(exp):
            assert out[i0 + 9 * n + 4] == e, f"frame {fr} bit {n}"
        assert all(x == 1 for x in out[i0 + 9 * len(exp):])
        await ClockCycles(dut.PCLK, 2)
        assert (await peek(dut, A(0, INTF))) & 0x1F == 0x2
        assert (await peek(dut, A(1, INTF))) & 0x1F == 0x1
        await check_rx(dut, 1, *fr)
        assert await peek(dut, A(0, ERRCNT)) == 0
        assert await peek(dut, A(1, ERRCNT)) == 0
        assert await peek(dut, A(0, ERRCAP)) == 0
        await apb_write(dut, A(1, CMD), 4)
        await apb_write(dut, A(0, INTF), 0x3FF)
        await apb_write(dut, A(1, INTF), 0x3FF)
        assert (await peek(dut, A(1, STATUS))) & 1 == 0


@cocotb.test()
async def test_arbitration(dut):
    await start(dut)
    await apb_write(dut, A(0, MODE), 0)
    await apb_write(dut, A(1, MODE), 0)
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    rounds = [((0, 0, 0x124 << 18, 2, 0xAABB), (0, 0, 0x123 << 18, 1, 0xCC), 8),
              ((1, 0, (0x2AA << 18) | 0x15555, 1, 0x11), (0, 0, 0x2AA << 18, 1, 0x22), 11)]
    for f0, f1, pos in rounds:
        await load_tx(dut, 0, *f0)
        await load_tx(dut, 1, *f1)
        await apb_write(dut, A(0, CMD), 1)
        await apb_write(dut, A(1, CMD), 1)
        await wait_until(dut, A(1, INTF), lambda v: v & 2, 4000, "ch1 tx")
        await wait_until(dut, A(0, INTF), lambda v: v & 2, 4000, "ch0 tx")
        await wait_idle(dut, 0)
        assert (await peek(dut, A(0, INTF))) & 0x1F == 0x13
        assert (await peek(dut, A(1, INTF))) & 0x1F == 0x03
        assert await peek(dut, A(0, ALC)) == 0x80 | pos
        assert await peek(dut, A(1, ALC)) == 0
        await check_rx(dut, 0, *f1)
        await check_rx(dut, 1, *f0)
        assert await peek(dut, A(0, ERRCNT)) == 0
        assert await peek(dut, A(1, ERRCNT)) == 0
        assert await apb_read(dut, A(0, ALC)) == 0x80 | pos
        assert await peek(dut, A(0, ALC)) == pos
        for ch in (0, 1):
            await apb_write(dut, A(ch, CMD), 4)
            await apb_write(dut, A(ch, INTF), 0x3FF)


async def drive_bits(dut, bits):
    """Drive can_rx_i, 9 cycles per bit; returns per-bit samples of can1_tx_o."""
    res = []
    await FallingEdge(dut.PCLK)
    for b in bits:
        dut.can_rx_i.value = b
        s = []
        for _ in range(9):
            await FallingEdge(dut.PCLK)
            s.append(int(dut.can1_tx_o.value))
        res.append(s)
    return res


async def rx_setup(dut):
    await start(dut)
    await apb_write(dut, A(1, MODE), 0)
    await wait_idle(dut, 1)


@cocotb.test()
async def test_rx_injected(dut):
    await rx_setup(dut)
    await apb_write(dut, A(1, ACODE), 1 << 30)
    await apb_write(dut, A(1, AMASK), 1 << 30)
    rng = random.Random(3)
    for fr, ok in (((0, 0, 0x321 << 18, 4, rng.getrandbits(64)), 0),
                   ((1, 0, 0x0ABCDE12, 9, rng.getrandbits(64)), 1),
                   ((1, 1, 0x1F000001, 2, 0), 1)):
        st = frame_bits(*fr)
        a = len(st) + 1
        res = await drive_bits(dut, st + [1] * 13)
        for n in range(a):
            assert all(x == 1 for x in res[n]), f"bit {n}"
        assert all(x == 0 for x in res[a][2:8])
        for n in range(a + 2, len(res)):
            assert all(x == 1 for x in res[n])
        f = await peek(dut, A(1, INTF))
        assert f & 0x1F == ok
        assert ((await peek(dut, A(1, STATUS))) >> 12) & 7 == ok
        if ok:
            await check_rx(dut, 1, *fr)
            await apb_write(dut, A(1, CMD), 4)
        assert await peek(dut, A(1, ERRCNT)) == 0
        await apb_write(dut, A(1, INTF), 0x3FF)


@cocotb.test()
async def test_rx_crc_error(dut):
    await rx_setup(dut)
    fr = (0, 0, 0x155 << 18, 1, 0x5A)
    st = frame_bits(*fr, crc_xor=1)
    a = len(st) + 1
    res = await drive_bits(dut, st + [1] * 30)
    assert all(x == 1 for n in range(a + 1) for x in res[n])
    assert all(x == 0 for n in range(a + 3, a + 8) for x in res[n][3:])
    await wait_idle(dut, 1)
    assert await peek(dut, A(1, ERRCAP)) == 5
    assert await peek(dut, A(1, ERRCNT)) == 1 << 16
    assert (await peek(dut, A(1, INTF))) & 0x1F == 0x4
    assert ((await peek(dut, A(1, STATUS))) >> 12) & 7 == 0
    # good frame decrements REC
    st = frame_bits(*fr)
    await drive_bits(dut, st + [1] * 13)
    assert await peek(dut, A(1, ERRCNT)) == 0
    await check_rx(dut, 1, *fr)


@cocotb.test()
async def test_rx_stuff_and_form_error(dut):
    await rx_setup(dut)
    res = await drive_bits(dut, [0] * 6 + [1] * 30)
    assert all(x == 1 for n in range(6) for x in res[n])
    assert all(x == 0 for n in range(7, 12) for x in res[n][3:])
    await wait_idle(dut, 1)
    assert await peek(dut, A(1, ERRCAP)) == 2
    assert await peek(dut, A(1, ERRCNT)) == 1 << 16
    # form error: CRC delimiter dominant
    st = frame_bits(0, 1, 0x0F0 << 18, 0, 0)
    if st[-1] == 0 and st[-2] == 0 and st[-3] == 0 and st[-4] == 0:
        pass
    await drive_bits(dut, st + [0] + [1] * 30)
    await wait_idle(dut, 1)
    assert await peek(dut, A(1, ERRCAP)) == 3
    assert await peek(dut, A(1, ERRCNT)) == 2 << 16


@cocotb.test()
async def test_rx_overload(dut):
    await rx_setup(dut)
    fr = (1, 0, 0x12345678, 3, 0x123456)
    st = frame_bits(*fr)
    a = len(st) + 1
    res = await drive_bits(dut, st + [1, 1, 1, 1, 1, 1, 1, 1, 1, 0] + [1] * 24)  # FIX: CRCD,ACK,ACKD,EOF1-6 = 9 recessive, then dominant EOF7
    o = a + 9
    assert all(x == 0 for n in range(o + 1, o + 6) for x in res[n][3:])
    await wait_idle(dut, 1)
    f = await peek(dut, A(1, INTF))
    assert f & 0x3FF == 0x201
    assert await peek(dut, A(1, ERRCNT)) == 0
    assert await peek(dut, A(1, ERRCAP)) == 0
    await check_rx(dut, 1, *fr)


@cocotb.test()
async def test_ack_error_to_passive(dut):
    await start(dut)
    await apb_write(dut, A(0, INTE), 0x3FF)
    await apb_write(dut, A(0, MODE), 0)
    await wait_idle(dut, 0)
    await load_tx(dut, 0, 0, 0, 0x2A5 << 18, 0, 0)
    await apb_write(dut, A(0, CMD), 1)
    v = await wait_until(dut, A(0, ERRCNT), lambda v: v != 0, 2000, "first error")
    assert v == 8
    assert await peek(dut, A(0, ERRCAP)) == 0xC
    assert (await peek(dut, A(0, INTF))) & 0x4
    await wait_until(dut, A(0, ERRCNT), lambda v: v == 128, 15000, "tec 128")
    s = await peek(dut, A(0, STATUS))
    assert (s >> 8) & 7 == 3 and s & 4
    await ClockCycles(dut.PCLK, 1500)
    assert await peek(dut, A(0, ERRCNT)) == 128
    assert await peek(dut, A(0, ERRCAP)) == 0xC
    assert (await peek(dut, A(0, INTF))) & 0x64 == 0x64
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A(0, INTF), 0x3FF)
    await apb_write(dut, A(0, CMD), 2)
    await wait_until(dut, A(0, STATUS), lambda v: v & 0xC == 0, 2000, "abort")
    await ClockCycles(dut.PCLK, 2)
    assert (await peek(dut, A(0, INTF))) & 0x102 == 0x100
    assert (await peek(dut, A(0, STATUS))) & 0x18 == 0


@cocotb.test()
async def test_listen_only(dut):
    await start(dut)
    await apb_write(dut, A(0, MODE), 0)
    await apb_write(dut, A(1, MODE), 0x2)
    assert await peek(dut, A(1, MODE)) == 0x2
    await wait_idle(dut, 0)
    await wait_idle(dut, 1)
    out, stop = [], [False]
    cocotb.start_soon(monitor(dut, dut.can1_tx_o, out, stop))
    await apb_write(dut, A(1, CMD), 1)
    assert (await peek(dut, A(1, STATUS))) & 4
    await ClockCycles(dut.PCLK, 200)
    s = await peek(dut, A(1, STATUS))
    assert fst(s) == 1 and s & 0x34 == 0x4
    await apb_write(dut, A(1, CMD), 2)
    assert (await peek(dut, A(1, STATUS))) & 4 == 0
    assert await peek(dut, A(1, INTF)) == 0x100
    await apb_write(dut, A(1, INTF), 0x3FF)
    await load_tx(dut, 0, 0, 0, 0x333 << 18, 1, 0x77)
    await apb_write(dut, A(0, CMD), 1)
    v = await wait_until(dut, A(0, ERRCNT), lambda v: v != 0, 2000, "ack error")
    assert v == 8
    await ClockCycles(dut.PCLK, 30)
    assert await peek(dut, A(1, ERRCAP)) == 3
    assert await peek(dut, A(1, ERRCNT)) == 0
    assert ((await peek(dut, A(1, STATUS))) >> 12) & 7 == 0
    await apb_write(dut, A(0, CMD), 2)
    await wait_until(dut, A(0, STATUS), lambda v: v & 4 == 0, 2000, "abort")
    await ClockCycles(dut.PCLK, 300)
    stop[0] = True
    assert all(x == 1 for x in out)
    assert ((await peek(dut, A(1, ERRCNT))) >> 16) & 0xFF == 0
