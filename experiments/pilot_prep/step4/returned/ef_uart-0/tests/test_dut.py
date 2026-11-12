import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
SC = 8

A_RXDATA = 0x0000
A_TXDATA = 0x0004
A_PR = 0x0008
A_CTRL = 0x000C
A_CFG = 0x0010
A_MATCH = 0x001C
A_RXLVL = 0xFE00
A_RXTHR = 0xFE04
A_RXFLUSH = 0xFE08
A_TXLVL = 0xFE10
A_TXTHR = 0xFE14
A_TXFLUSH = 0xFE18
A_IM = 0xFF00
A_MIS = 0xFF04
A_RIS = 0xFF08
A_IC = 0xFF0C
A_GCLK = 0xFF10

EN, TXEN, RXEN, LPEN, GFEN = 1, 2, 4, 8, 16

I_TXE = 1 << 0
I_RXF = 1 << 1
I_TXB = 1 << 2
I_RXA = 1 << 3
I_BRK = 1 << 4
I_MATCH = 1 << 5
I_FE = 1 << 6
I_PRE = 1 << 7
I_OR = 1 << 8
I_RTO = 1 << 9

LOOP = TXEN | RXEN | LPEN


# ---------------------------------------------------------------- helpers


async def reset(dut):
    """Drive inputs idle, hold reset for 2 cycles, release at a falling edge."""
    dut.PWRITE.value = 0
    dut.PWDATA.value = 0
    dut.PADDR.value = 0
    dut.PENABLE.value = 0
    dut.PSEL.value = 0
    dut.rx.value = 1
    dut.PRESETn.value = 0
    for _ in range(2):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await reset(dut)


async def step(dut, n=1):
    for _ in range(n):
        await FallingEdge(dut.PCLK)


async def apb_write(dut, addr, data):
    """One APB write (setup, then access); returns at the falling edge after the write edge."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0


async def apb_read(dut, addr, raw=False):
    """One APB read; returns PRDATA sampled in the access cycle (side effects happen at its end)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = dut.PRDATA.value
    if not raw:
        value = int(value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def peek(dut, addr):
    """Combinational read of PRDATA without a transfer (call in the low clock phase)."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def wait_reg(dut, addr, cond, limit, what):
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        v = await peek(dut, addr)
        if cond(v):
            return v
    assert False, "timed out waiting for " + what


async def clear_and_ris(dut, mask=0x3FF):
    await apb_write(dut, A_IC, mask)
    await step(dut, 2)
    return await peek(dut, A_RIS)


def mask_w(w):
    return (1 << w) - 1


def cfg_val(w, ptype=0, stp2=0, timeout=63):
    return w | (stp2 << 4) | (ptype << 5) | (timeout << 8)


def parity_bit(word, w, ptype):
    x = bin(word & mask_w(w)).count("1") & 1
    if ptype == 1:
        return x ^ 1
    if ptype == 2:
        return x
    if ptype == 5:
        return 1
    return 0


def frame_ticks(w, ptype, stp2):
    return (SC + 1) + SC * (w + (1 if ptype else 0) + (2 if stp2 else 1))


def frame_bits(word, w, ptype, stp2):
    bits = [(word >> k) & 1 for k in range(w)]
    if ptype:
        bits.append(parity_bit(word, w, ptype))
    bits += [1] * (2 if stp2 else 1)
    return bits


def rx_line_bits(word, w, ptype, stp2, par=None, stops=None):
    bits = [0] + [(word >> k) & 1 for k in range(w)]
    if ptype:
        bits.append(parity_bit(word, w, ptype) if par is None else par)
    if stops is None:
        stops = [1, 1] if stp2 else [1]
    return bits + list(stops)


async def drive_rx(dut, bits, bit_cycles):
    for b in bits:
        dut.rx.value = b
        await step(dut, bit_cycles)
    dut.rx.value = 1


class TxRecorder:
    def __init__(self, dut):
        self.dut = dut
        self.samples = []
        self.running = True
        cocotb.start_soon(self.run())

    async def run(self):
        while self.running:
            await FallingEdge(self.dut.PCLK)
            s = str(self.dut.tx.value)
            self.samples.append(int(s) if s in ("0", "1") else -1)


def decode_frames(s, nbits, p):
    """Find frames on a per-cycle tx record. Returns (start_index, start_mid_value, bits)."""
    b = SC * p
    out = []
    i = 1
    n = len(s)
    while True:
        while i < n and not (s[i] == 0 and s[i - 1] == 1):
            i += 1
        if i >= n:
            break
        base = i + (SC + 1) * p - p // 2 + b // 2
        last = base + (nbits - 1) * b
        if last >= n:
            break
        out.append((i, s[i + b // 2], [s[base + k * b] for k in range(nbits)]))
        i = last + 1
    return out


async def count_edges(dut, box):
    while True:
        await RisingEdge(dut.PCLK)
        box[0] += 1


# ---------------------------------------------------------------- registers


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_reset_values(dut):
    await start(dut)
    await step(dut, 3)
    exp = {
        A_PR: 0, A_CTRL: 0, A_CFG: 0x3F08, A_MATCH: 0, A_RXLVL: 0, A_RXTHR: 0,
        A_RXFLUSH: 0, A_TXLVL: 0, A_TXTHR: 0, A_TXFLUSH: 0, A_IM: 0, A_MIS: 0,
        A_RIS: I_TXE, A_GCLK: 0,
    }
    for a, v in exp.items():
        await step(dut)
        got = await peek(dut, a)
        assert got == v, "reset value of " + hex(a) + " is " + hex(got)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.tx.value) == 1

    # program everything, then check asynchronous reset
    await apb_write(dut, A_PR, 0xBEEF)
    await apb_write(dut, A_CFG, 0x1234)
    await apb_write(dut, A_MATCH, 0x1AB)
    await apb_write(dut, A_RXTHR, 7)
    await apb_write(dut, A_TXTHR, 9)
    await apb_write(dut, A_IM, 0x2AA)
    await apb_write(dut, A_GCLK, 1)
    await step(dut, 2)
    assert await peek(dut, A_PR) == 0xBEEF
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0, "PR not cleared asynchronously"
    assert await peek(dut, A_CFG) == 0x3F08, "CFG not reset asynchronously"
    assert await peek(dut, A_IM) == 0, "IM not reset asynchronously"
    await step(dut, 2)
    dut.PRESETn.value = 1
    await step(dut, 3)
    for a, v in exp.items():
        await step(dut)
        got = await peek(dut, a)
        assert got == v, "after reset " + hex(a) + " is " + hex(got)


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_unmapped_and_decode(dut):
    await start(dut)
    unmapped = [A_TXDATA, A_IC, 0x0014, 0x0018, 0x0020, 0x0024, 0x0108, 0x100C, 0x8010,
                0xFE0C, 0xFE1C, 0xFE20, 0x7E00, 0xFF14, 0xEF08, 0xBF04, 0xFFFC, 0x0002,
                0xFF01, 0x001E]
    for a in unmapped:
        await step(dut)
        got = await peek(dut, a)
        assert got == 0xDEADBEEF, "unmapped " + hex(a) + " read " + hex(got)
        await step(dut)
        got = await peek(dut, a | 0x12340000)
        assert got == 0xDEADBEEF, "unmapped high " + hex(a) + " read " + hex(got)
    got = await apb_read(dut, A_IC)
    assert got == 0xDEADBEEF
    got = await apb_read(dut, A_TXDATA)
    assert got == 0xDEADBEEF
    # upper address bits ignored
    await apb_write(dut, 0x00050008, 0x4321)
    assert await peek(dut, A_PR) == 0x4321
    await step(dut)
    assert await peek(dut, 0xFFFF0008) == 0x4321
    await step(dut)
    assert await peek(dut, 0x80000010) == 0x3F08
    await apb_write(dut, 0xA000FF00, 0x155)
    assert await peek(dut, A_IM) == 0x155
    got = await apb_read(dut, 0x0001FF00)
    assert got == 0x155


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_register_rw(dut):
    await start(dut)
    rng = random.Random(4242)
    regs = [(A_PR, 0xFFFF), (A_CTRL, 0x1F), (A_CFG, 0x3FFF), (A_MATCH, 0x1FF),
            (A_RXTHR, 0xF), (A_TXTHR, 0xF), (A_IM, 0x3FF), (A_GCLK, 0x1)]
    patterns = [0xFFFFFFFF, 0x00000000, 0xAAAAAAAA, 0x55555555]
    for r in range(8):
        vals = {}
        for a, m in regs:
            v = patterns[r] if r < len(patterns) else rng.getrandbits(32)
            vals[a] = v & m
            await apb_write(dut, a, v)
        for a, m in regs:
            got = await apb_read(dut, a)
            assert got == vals[a], "reg " + hex(a) + " read " + hex(got) + " exp " + hex(vals[a])
            await step(dut)
            got = await peek(dut, a)
            assert got == vals[a]
    # read-only registers ignore writes
    await reset(dut)
    await step(dut, 2)
    await apb_write(dut, A_RXLVL, 0xF)
    await apb_write(dut, A_TXLVL, 0xF)
    await apb_write(dut, A_MIS, 0x3FF)
    await apb_write(dut, A_RIS, 0x3FF)
    await step(dut)
    assert await peek(dut, A_RXLVL) == 0
    assert await peek(dut, A_TXLVL) == 0
    await step(dut)
    assert await peek(dut, A_MIS) == 0
    assert (await peek(dut, A_RIS)) & 0x1FF == I_TXE


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_unmapped_writes_ignored(dut):
    await start(dut)
    for a in [0x0014, 0x0018, 0x0020, 0xFE0C, 0xFF14, 0x0108, 0x8008, 0xFE1C]:
        await apb_write(dut, a, 0xFFFFFFFF)
    exp = {A_PR: 0, A_CTRL: 0, A_CFG: 0x3F08, A_MATCH: 0, A_RXTHR: 0, A_TXTHR: 0,
           A_IM: 0, A_GCLK: 0, A_TXLVL: 0, A_RXLVL: 0}
    for a, v in exp.items():
        await step(dut)
        assert await peek(dut, a) == v, "register " + hex(a) + " changed"


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_apb_transfer_qualifiers(dut):
    await start(dut)
    # setup phase only (PENABLE low)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = A_PR, 0x1234
    await step(dut, 3)
    dut.PADDR.value = A_TXDATA
    await step(dut, 3)
    dut.PSEL.value, dut.PWRITE.value = 0, 0
    await step(dut)
    assert await peek(dut, A_PR) == 0, "write without PENABLE"
    assert await peek(dut, A_TXLVL) == 0, "push without PENABLE"
    # PENABLE without PSEL
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 1, 1
    dut.PADDR.value, dut.PWDATA.value = A_PR, 0x5678
    await step(dut, 3)
    dut.PADDR.value = A_TXDATA
    await step(dut, 3)
    dut.PENABLE.value, dut.PWRITE.value = 0, 0
    await step(dut)
    assert await peek(dut, A_PR) == 0, "write without PSEL"
    assert await peek(dut, A_TXLVL) == 0, "push without PSEL"
    # read transfer must not write
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 1, 0
    dut.PADDR.value, dut.PWDATA.value = A_PR, 0x9ABC
    await step(dut, 3)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    await step(dut)
    assert await peek(dut, A_PR) == 0, "write during read"
    await apb_write(dut, A_PR, 0x1234)
    assert await peek(dut, A_PR) == 0x1234


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_ic_clear_timing(dut):
    await start(dut)
    await step(dut, 3)
    assert await peek(dut, A_RIS) == I_TXE
    await apb_write(dut, A_IC, I_TXE)
    assert await peek(dut, A_RIS) == I_TXE
    await step(dut)
    assert await peek(dut, A_RIS) == 0, "IC clear must win over set"
    await step(dut)
    assert await peek(dut, A_RIS) == I_TXE, "TXE must set again"
    await step(dut)
    assert await peek(dut, A_RIS) == I_TXE
    await apb_write(dut, A_TXTHR, 1)
    await step(dut, 2)
    assert await peek(dut, A_RIS) == I_TXE | I_TXB
    await apb_write(dut, A_IC, I_TXB)
    assert await peek(dut, A_RIS) == I_TXE | I_TXB
    await step(dut)
    assert await peek(dut, A_RIS) == I_TXE
    await step(dut)
    assert await peek(dut, A_RIS) == I_TXE | I_TXB
    await apb_write(dut, A_IC, 0x3FA)
    for _ in range(3):
        assert await peek(dut, A_RIS) == I_TXE | I_TXB
        await step(dut)
    await apb_write(dut, A_IC, 0)
    for _ in range(3):
        assert await peek(dut, A_RIS) == I_TXE | I_TXB
        await step(dut)
    await apb_write(dut, A_IC, I_TXB | I_TXE)
    await step(dut)
    assert await peek(dut, A_RIS) == 0
    await step(dut)
    assert await peek(dut, A_RIS) == I_TXE | I_TXB


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_im_mis_irq(dut):
    await start(dut)
    await apb_write(dut, A_TXTHR, 1)
    await step(dut, 3)
    ris = await peek(dut, A_RIS)
    assert ris == I_TXE | I_TXB
    assert int(dut.IRQ.value) == 0
    rng = random.Random(77)
    ims = [0, I_TXE, I_TXB, I_TXE | I_TXB, I_RXF, 0x3FA, 0x3FF, 0x200, 0x004, 0]
    ims += [rng.getrandbits(10) for _ in range(6)]
    for im in ims:
        await apb_write(dut, A_IM, im | 0xFFFFFC00)
        assert await peek(dut, A_IM) == im
        mis = await peek(dut, A_MIS)
        assert mis == ris & im, "MIS " + hex(mis) + " IM " + hex(im)
        assert int(dut.IRQ.value) == (1 if mis else 0), "IRQ wrong for IM " + hex(im)
    await apb_write(dut, A_IM, I_TXB)
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_TXTHR, 0)
    await apb_write(dut, A_IC, I_TXB)
    await step(dut, 2)
    assert await peek(dut, A_MIS) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_flush_registers(dut):
    await start(dut)
    # TX FIFO fills with TXEN = 0
    for i in range(5):
        await apb_write(dut, A_TXDATA, 0x10 + i)
    assert await peek(dut, A_TXLVL) == 5
    await apb_write(dut, A_TXFLUSH, 0xFFFFFFFE)
    assert await peek(dut, A_TXFLUSH) == 0
    await step(dut, 2)
    assert await peek(dut, A_TXLVL) == 5
    await apb_write(dut, A_IC, 0x3FF)
    await step(dut, 2)
    await apb_write(dut, A_TXFLUSH, 1)
    assert await peek(dut, A_TXFLUSH) == 1
    assert await peek(dut, A_TXLVL) == 5, "flush must not act during the write"
    await step(dut)
    assert await peek(dut, A_TXFLUSH) == 0
    assert await peek(dut, A_TXLVL) == 0
    await step(dut, 2)
    assert (await peek(dut, A_RIS)) & I_TXE
    for i in range(3):
        await apb_write(dut, A_TXDATA, i)
    assert await peek(dut, A_TXLVL) == 3

    # RX FIFO via loopback
    await reset(dut)
    await apb_write(dut, A_CTRL, LOOP)
    words = [0x31, 0xC4, 0x7E]
    for w in words:
        await apb_write(dut, A_TXDATA, w)
    await wait_reg(dut, A_RXLVL, lambda v: v == 3, 600, "3 words")
    await apb_write(dut, A_RXFLUSH, 2)
    await step(dut, 2)
    assert await peek(dut, A_RXLVL) == 3
    await apb_write(dut, A_RXFLUSH, 1)
    assert await peek(dut, A_RXFLUSH) == 1
    assert await peek(dut, A_RXLVL) == 3
    await step(dut)
    assert await peek(dut, A_RXFLUSH) == 0
    assert await peek(dut, A_RXLVL) == 0
    await apb_write(dut, A_TXDATA, 0x99)
    await wait_reg(dut, A_RXLVL, lambda v: v == 1, 300, "word after flush")
    got = await apb_read(dut, A_RXDATA)
    assert got == 0x99
    assert await peek(dut, A_RXLVL) == 0


# ---------------------------------------------------------------- TX FIFO


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_tx_fifo_levels_flags(dut):
    await start(dut)
    await apb_write(dut, A_TXTHR, 5)
    for k in range(1, 17):
        await apb_write(dut, A_TXDATA, k)
        lvl = await peek(dut, A_TXLVL)
        assert lvl == k % 16, "TX level after " + str(k) + " pushes: " + str(lvl)
        ris = await clear_and_ris(dut)
        exp = I_TXB if k < 5 else 0
        assert ris & 0x1FF == exp, "RIS " + hex(ris) + " after " + str(k) + " pushes"
    await apb_write(dut, A_TXDATA, 0x1FF)
    assert await peek(dut, A_TXLVL) == 0
    ris = await clear_and_ris(dut)
    assert ris & 0x1FF == 0
    await apb_write(dut, A_TXFLUSH, 1)
    await step(dut)
    assert await peek(dut, A_TXLVL) == 0
    ris = await clear_and_ris(dut)
    assert ris & 0x1FF == I_TXE | I_TXB
    await apb_write(dut, A_TXTHR, 0)
    await apb_write(dut, A_TXDATA, 1)
    ris = await clear_and_ris(dut)
    assert ris & 0x1FF == 0


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_tx_leaves_idle_with_txen0(dut):
    await start(dut)
    await step(dut, 2)
    assert int(dut.tx.value) == 1
    await apb_write(dut, A_TXDATA, 0x55)
    assert int(dut.tx.value) == 1
    await step(dut)
    assert int(dut.tx.value) == 1
    await step(dut)
    assert int(dut.tx.value) == 0
    for _ in range(200):
        await step(dut)
        assert int(dut.tx.value) == 0
    assert await peek(dut, A_TXLVL) == 1
    await apb_write(dut, A_CTRL, TXEN)
    rec = TxRecorder(dut)
    await step(dut, 110)
    rec.running = False
    s = rec.samples
    assert all(v == 0 for v in s[0:7]), "start bit continues"
    for k in range(8):
        assert s[13 + 8 * k] == (0x55 >> k) & 1, "data bit " + str(k)
    assert s[13 + 64] == 1
    assert all(v == 1 for v in s[80:105])
    assert await peek(dut, A_TXLVL) == 0


@cocotb.test(timeout_time=2, timeout_unit="ms")
async def test_tx_en_gates_baud(dut):
    await start(dut)
    await apb_write(dut, A_PR, 5)
    await apb_write(dut, A_CTRL, TXEN)
    await apb_write(dut, A_TXDATA, 0x3C)
    for _ in range(600):
        await step(dut)
    assert await peek(dut, A_TXLVL) == 1
    assert int(dut.tx.value) == 0
    await apb_write(dut, A_CTRL, TXEN | EN)
    n = 0
    while True:
        await step(dut)
        n += 1
        if await peek(dut, A_TXLVL) == 0:
            break
        assert n < 700, "frame did not finish"
    exp = frame_ticks(8, 0, 0) * 6
    assert exp - 30 <= n <= exp + 20, "frame took " + str(n) + " cycles"


async def run_tx_case(dut, w, ptype, stp2, p, use_en, words):
    await reset(dut)
    await apb_write(dut, A_CFG, cfg_val(w, ptype, stp2))
    if p > 1:
        await apb_write(dut, A_PR, p - 1)
    rec = TxRecorder(dut)
    await step(dut, 2)
    await apb_write(dut, A_CTRL, TXEN | (EN if use_en else 0))
    for x in words:
        await apb_write(dut, A_TXDATA, x)
    nt = frame_ticks(w, ptype, stp2)
    await wait_reg(dut, A_TXLVL, lambda v: v == 0, (nt + 2) * p * (len(words) + 1) + 200,
                   "TX drain")
    await step(dut, 4)
    rec.running = False
    nbits = w + (1 if ptype else 0) + (2 if stp2 else 1)
    frames = decode_frames(rec.samples, nbits, p)
    tag = "W=" + str(w) + " par=" + str(ptype) + " stp2=" + str(stp2) + " P=" + str(p)
    assert len(frames) == len(words), tag + ": decoded " + str(len(frames)) + " frames"
    for (i, sb, bits), x in zip(frames, words):
        assert sb == 0, tag + ": start bit"
        exp = frame_bits(x, w, ptype, stp2)
        assert bits == exp, tag + ": word " + hex(x) + " sent " + str(bits) + " exp " + str(exp)
    period = nt + 1 if p == 1 else nt * p
    first = 0 if p == 1 else 1
    for k in range(first, len(frames) - 1):
        d = frames[k + 1][0] - frames[k][0]
        assert d == period, tag + ": frame spacing " + str(d) + " exp " + str(period)
    assert int(dut.tx.value) == 1


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_tx_word_lengths(dut):
    await start(dut)
    rng = random.Random(11)
    for w in [5, 6, 7, 8, 9]:
        for stp2 in [0, 1]:
            words = [rng.getrandbits(9) for _ in range(3)]
            await run_tx_case(dut, w, 0, stp2, 1, False, words)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_tx_parity_modes(dut):
    await start(dut)
    rng = random.Random(22)
    for ptype in range(8):
        words = [0x000, 0x1FF, rng.getrandbits(9), rng.getrandbits(9)]
        await run_tx_case(dut, 8, ptype, 0, 1, False, words)
    for w, ptype, stp2 in [(5, 1, 1), (5, 2, 0), (9, 1, 0), (9, 2, 1), (7, 4, 1),
                           (6, 5, 0), (9, 5, 1), (5, 3, 1), (6, 7, 0)]:
        words = [rng.getrandbits(9) for _ in range(3)]
        await run_tx_case(dut, w, ptype, stp2, 1, False, words)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_tx_prescaler(dut):
    await start(dut)
    rng = random.Random(33)
    for p, cfg in [(1, (8, 2, 1)), (2, (7, 1, 0)), (3, (9, 0, 1)), (5, (6, 5, 0)), (4, (8, 0, 0))]:
        words = [rng.getrandbits(9) for _ in range(3)]
        await run_tx_case(dut, cfg[0], cfg[1], cfg[2], p, True, words)


# ---------------------------------------------------------------- loopback / RX FIFO


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_loopback_configs(dut):
    await start(dut)
    rng = random.Random(44)
    cfgs = [(5, 0, 0), (6, 1, 0), (7, 2, 1), (8, 4, 0), (9, 5, 1), (9, 3, 0), (8, 6, 1),
            (5, 7, 0), (9, 1, 1), (6, 2, 0), (7, 5, 1), (8, 1, 0), (9, 0, 0), (8, 2, 0)]
    for idx, (w, ptype, stp2) in enumerate(cfgs):
        await reset(dut)
        m = mask_w(w)
        words = [rng.getrandbits(9), rng.getrandbits(9)]
        match = (words[1] & m) if idx % 2 == 0 else ((words[1] & m) ^ 1)
        if (words[0] & m) == match:
            words[0] ^= 4
        await apb_write(dut, A_CFG, cfg_val(w, ptype, stp2))
        await apb_write(dut, A_MATCH, match)
        await apb_write(dut, A_CTRL, LOOP)
        await apb_write(dut, A_IC, 0x3FF)
        for x in words:
            await apb_write(dut, A_TXDATA, x)
        await wait_reg(dut, A_RXLVL, lambda v: v == 2, 2 * frame_ticks(w, ptype, stp2) + 200,
                       "2 loopback words")
        ris = await peek(dut, A_RIS)
        tag = "cfg " + str((w, ptype, stp2))
        assert ris & (I_PRE | I_FE | I_BRK | I_OR) == 0, tag + " RIS " + hex(ris)
        assert bool(ris & I_MATCH) == (idx % 2 == 0), tag + " MATCH flag"
        for x in words:
            got = await apb_read(dut, A_RXDATA)
            assert got == x & m, tag + " got " + hex(got) + " exp " + hex(x & m)
        assert await peek(dut, A_RXLVL) == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_tx_full_drop_rx_full(dut):
    await start(dut)
    rng = random.Random(55)
    words = [rng.getrandbits(9) for _ in range(17)]
    await apb_write(dut, A_CFG, cfg_val(9))
    await apb_write(dut, A_CTRL, LOOP)
    for k in range(16):
        await apb_write(dut, A_TXDATA, words[k])
    assert await peek(dut, A_TXLVL) == 0, "full TX FIFO reports level 0"
    await apb_write(dut, A_TXDATA, words[16])
    assert await peek(dut, A_TXLVL) == 0
    await wait_reg(dut, A_RIS, lambda v: v & I_RXF, 16 * 95 + 300, "RX full")
    assert await peek(dut, A_RXLVL) == 0
    ris = await peek(dut, A_RIS)
    assert ris & I_RXA, "RXA set when full"
    await step(dut, 300)
    ris = await peek(dut, A_RIS)
    assert ris & I_OR == 0, "no overrun: 17th TX word was dropped"
    for k in range(16):
        got = await apb_read(dut, A_RXDATA)
        assert got == words[k], "word " + str(k) + " got " + hex(got) + " exp " + hex(words[k])
        assert await peek(dut, A_RXLVL) == 15 - k
    await step(dut, 200)
    assert await peek(dut, A_RXLVL) == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_rx_overrun(dut):
    await start(dut)
    rng = random.Random(66)
    words = [rng.getrandbits(9) for _ in range(17)]
    await apb_write(dut, A_CFG, cfg_val(9))
    await apb_write(dut, A_CTRL, LOOP)
    for k in range(16):
        await apb_write(dut, A_TXDATA, words[k])
    await wait_reg(dut, A_TXLVL, lambda v: v == 15, 300, "first TX pop")
    await apb_write(dut, A_TXDATA, words[16])
    await wait_reg(dut, A_RIS, lambda v: v & I_RXF, 16 * 95 + 300, "RX full")
    ris = await peek(dut, A_RIS)
    assert ris & I_OR == 0, "overrun before 17th word"
    await wait_reg(dut, A_RIS, lambda v: v & I_OR, 300, "overrun")
    assert await peek(dut, A_RXLVL) == 0
    for k in range(16):
        got = await apb_read(dut, A_RXDATA)
        assert got == words[k], "word " + str(k) + " got " + hex(got) + " exp " + hex(words[k])
    assert await peek(dut, A_RXLVL) == 0
    await apb_write(dut, A_IC, I_OR)
    await step(dut, 3)
    assert (await peek(dut, A_RIS)) & I_OR == 0


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_rx_thresholds(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, LOOP)
    await apb_write(dut, A_RXTHR, 3)
    for k in range(1, 17):
        await apb_write(dut, A_TXDATA, 0x40 + k)
        await step(dut, 110)
        lvl = await peek(dut, A_RXLVL)
        assert lvl == k % 16, "RX level after " + str(k) + " words: " + str(lvl)
        ris = await clear_and_ris(dut)
        assert bool(ris & I_RXF) == (k == 16), "RXF after " + str(k)
        assert bool(ris & I_RXA) == (k > 3), "RXA after " + str(k)
    for k in range(1, 17):
        got = await apb_read(dut, A_RXDATA)
        assert got == 0x40 + k
        ris = await clear_and_ris(dut)
        rem = 16 - k
        assert ris & I_RXF == 0
        assert bool(ris & I_RXA) == (rem > 3), "RXA with level " + str(rem)


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_rx_pop_and_empty_read(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, LOOP)
    words = [0x12, 0xA7, 0x3C, 0xE1]
    for x in words[:3]:
        await apb_write(dut, A_TXDATA, x)
    await wait_reg(dut, A_RXLVL, lambda v: v == 3, 600, "3 words")
    got = await apb_read(dut, A_RXDATA)
    assert got == words[0]
    assert await peek(dut, A_RXLVL) == 2
    # setup-only read does not pop
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = A_RXDATA
    await step(dut, 3)
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == words[1]
    dut.PSEL.value = 0
    await step(dut)
    # PENABLE without PSEL does not pop
    dut.PENABLE.value = 1
    await step(dut, 3)
    dut.PENABLE.value = 0
    await step(dut)
    assert await peek(dut, A_RXLVL) == 2
    assert await apb_read(dut, A_RXDATA) == words[1]
    assert await apb_read(dut, A_RXDATA) == words[2]
    assert await peek(dut, A_RXLVL) == 0
    await apb_write(dut, A_IC, 0x3FF)
    await step(dut, 2)
    await apb_read(dut, A_RXDATA, raw=True)
    await apb_read(dut, A_RXDATA, raw=True)
    await step(dut, 2)
    assert await peek(dut, A_RXLVL) == 0, "read on empty FIFO must not pop"
    ris = await peek(dut, A_RIS)
    assert ris & (I_RXF | I_RXA) == 0
    await apb_write(dut, A_TXDATA, words[3])
    await wait_reg(dut, A_RXLVL, lambda v: v == 1, 300, "4th word")
    assert await apb_read(dut, A_RXDATA) == words[3]
    assert await peek(dut, A_RXLVL) == 0


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_rx_read_write_on_empty(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, LOOP)
    await apb_write(dut, A_IC, 0x3FF)
    await apb_write(dut, A_TXDATA, 0x3C)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 1, 0
    dut.PADDR.value = A_RXDATA
    await step(dut, 140)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    await step(dut, 2)
    assert await peek(dut, A_TXLVL) == 0
    assert await peek(dut, A_RXLVL) == 0, "word written while reading an empty FIFO is lost"
    ris = await peek(dut, A_RIS)
    assert ris & (I_RXA | I_RXF) == 0, "RX level never rose"
    await apb_write(dut, A_TXDATA, 0xC3)
    await wait_reg(dut, A_RXLVL, lambda v: v == 1, 300, "second word")
    assert await apb_read(dut, A_RXDATA) == 0xC3
    assert await peek(dut, A_RXLVL) == 0


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_loopback_and_enables(dut):
    await start(dut)
    # loopback ignores the rx pin
    await apb_write(dut, A_CTRL, LOOP)
    dut.rx.value = 0
    await apb_write(dut, A_TXDATA, 0x5A)
    await apb_write(dut, A_TXDATA, 0x0F)
    await wait_reg(dut, A_RXLVL, lambda v: v == 2, 400, "loopback words")
    assert await apb_read(dut, A_RXDATA) == 0x5A
    assert await apb_read(dut, A_RXDATA) == 0x0F
    # without loopback, tx is not received
    await reset(dut)
    await apb_write(dut, A_CTRL, TXEN | RXEN)
    await apb_write(dut, A_TXDATA, 0x00)
    await step(dut, 250)
    assert await peek(dut, A_TXLVL) == 0
    assert await peek(dut, A_RXLVL) == 0
    # RXEN = 0 receives nothing
    await reset(dut)
    await apb_write(dut, A_CTRL, TXEN | LPEN)
    await apb_write(dut, A_TXDATA, 0x81)
    await step(dut, 250)
    assert await peek(dut, A_TXLVL) == 0
    assert await peek(dut, A_RXLVL) == 0


# ---------------------------------------------------------------- RX pin

RXP = 4
RXB = SC * RXP


async def setup_rx(dut):
    await reset(dut)
    await apb_write(dut, A_PR, RXP - 1)
    await apb_write(dut, A_CTRL, EN | RXEN)
    await step(dut, 4)


async def rx_frame(dut, word, w, ptype, stp2, par=None, stops=None):
    await apb_write(dut, A_IC, 0x3FF)
    await step(dut, 2)
    await drive_rx(dut, rx_line_bits(word, w, ptype, stp2, par, stops), RXB)
    await step(dut, RXB)
    return await peek(dut, A_RIS)


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def test_rx_pin_frames(dut):
    await start(dut)
    await setup_rx(dut)
    cases = [
        (8, 0, 0, 0xA5, None), (5, 0, 0, 0x13, None), (6, 0, 1, 0x2A, None),
        (7, 0, 0, 0x55, None), (9, 0, 1, 0x1A5, None), (9, 0, 0, 0x0FF, None),
        (8, 1, 0, 0x37, "ok"), (8, 2, 0, 0x37, "ok"), (8, 4, 0, 0x37, "ok"),
        (8, 5, 0, 0x37, "ok"), (7, 1, 1, 0x41, "ok"), (9, 2, 0, 0x155, "ok"),
        (5, 4, 1, 0x1F, "ok"), (6, 5, 0, 0x00, "ok"), (8, 2, 0, 0x00, "ok"),
        (8, 1, 0, 0x37, "bad"), (8, 2, 0, 0x36, "bad"), (8, 4, 0, 0x12, "bad"),
        (8, 5, 0, 0x12, "bad"), (9, 1, 1, 0x100, "bad"), (5, 2, 0, 0x1F, "bad"),
        (7, 2, 1, 0x00, "bad"), (6, 1, 0, 0x3F, "bad"),
        (8, 3, 0, 0x5A, 0), (8, 3, 0, 0x5A, 1), (8, 6, 0, 0xC3, 1), (8, 7, 1, 0x81, 1),
        (8, 7, 0, 0x7E, 0), (6, 6, 0, 0x15, 0),
    ]
    for idx, (w, ptype, stp2, word, pmode) in enumerate(cases):
        m = mask_w(w)
        match = word & m if idx % 2 == 0 else (word & m) ^ 2
        await apb_write(dut, A_CFG, cfg_val(w, ptype, stp2))
        await apb_write(dut, A_MATCH, match)
        par = None
        exp_pre = False
        if pmode == "bad":
            par = parity_bit(word, w, ptype) ^ 1
            exp_pre = True
        elif pmode in (0, 1):
            par = pmode
        ris = await rx_frame(dut, word, w, ptype, stp2, par)
        tag = "case " + str(idx) + " " + str((w, ptype, stp2, hex(word), pmode))
        assert bool(ris & I_PRE) == exp_pre, tag + ": PRE, RIS " + hex(ris)
        assert ris & I_FE == 0, tag + ": FE"
        assert ris & I_BRK == 0, tag + ": BRK"
        assert ris & I_OR == 0, tag + ": OR"
        assert bool(ris & I_MATCH) == (idx % 2 == 0), tag + ": MATCH"
        lvl = await peek(dut, A_RXLVL)
        assert lvl == 1, tag + ": level " + str(lvl)
        got = await apb_read(dut, A_RXDATA)
        assert got == word & m, tag + ": got " + hex(got)


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_rx_frame_error(dut):
    await start(dut)
    await setup_rx(dut)
    await apb_write(dut, A_CFG, cfg_val(8, 0, 1))
    ris = await rx_frame(dut, 0x5A, 8, 0, 1, stops=[0, 1])
    assert ris & I_FE, "first stop bit 0 with STP2 must flag FE"
    assert await peek(dut, A_RXLVL) == 1
    assert await apb_read(dut, A_RXDATA) == 0x5A
    ris = await rx_frame(dut, 0xA6, 8, 0, 1, stops=[1, 1])
    assert ris & I_FE == 0
    assert await apb_read(dut, A_RXDATA) == 0xA6
    # last stop bit 0 is not reported
    ris = await rx_frame(dut, 0x3B, 8, 0, 1, stops=[1, 0])
    await step(dut, 600)
    ris = await peek(dut, A_RIS)
    assert ris & I_FE == 0, "last stop bit 0 must not flag FE"
    await apb_write(dut, A_RXFLUSH, 1)
    await apb_write(dut, A_CFG, cfg_val(8, 0, 0))
    ris = await rx_frame(dut, 0x3B, 8, 0, 0, stops=[0])
    await step(dut, 600)
    ris = await peek(dut, A_RIS)
    assert ris & I_FE == 0, "FE never set with one stop bit"
    await apb_write(dut, A_RXFLUSH, 1)
    await step(dut, 2)
    assert await peek(dut, A_RXLVL) == 0
    ris = await rx_frame(dut, 0x96, 8, 0, 0)
    assert ris & I_FE == 0
    assert await apb_read(dut, A_RXDATA) == 0x96


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_rx_break(dut):
    await start(dut)
    await setup_rx(dut)
    await apb_write(dut, A_CFG, cfg_val(9, 2, 1))
    # 11 zero samples then a 1: no break
    ris = await rx_frame(dut, 0x000, 9, 2, 1, stops=[0, 1])
    assert ris & I_BRK == 0, "11 zero samples must not flag break"
    assert ris & I_FE
    assert await apb_read(dut, A_RXDATA) == 0
    # 12 zero samples: break
    ris = await rx_frame(dut, 0x000, 9, 2, 1, stops=[0, 0])
    assert ris & I_BRK, "12 zero samples must flag break"


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_glitch_filter(dut):
    await start(dut)
    await reset(dut)
    await apb_write(dut, A_PR, RXP - 1)
    await apb_write(dut, A_CTRL, EN | GFEN)
    await step(dut, 40)
    await apb_write(dut, A_CTRL, EN | GFEN | RXEN)
    await step(dut, 10)
    dut.rx.value = 0
    await step(dut, 6)
    dut.rx.value = 1
    await step(dut, 600)
    assert await peek(dut, A_RXLVL) == 0, "short glitch must be filtered"
    ris = await rx_frame(dut, 0xA5, 8, 0, 0)
    assert ris & (I_FE | I_PRE) == 0
    assert await peek(dut, A_RXLVL) == 1
    assert await apb_read(dut, A_RXDATA) == 0xA5
    ris = await rx_frame(dut, 0x3C, 8, 0, 0)
    assert await apb_read(dut, A_RXDATA) == 0x3C
    # without the filter the same glitch starts a frame
    await apb_write(dut, A_CTRL, EN | RXEN)
    await step(dut, 10)
    dut.rx.value = 0
    await step(dut, 8)
    dut.rx.value = 1
    await step(dut, 600)
    assert await peek(dut, A_RXLVL) == 1, "unfiltered glitch starts a frame"


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_rx_disabled(dut):
    await start(dut)
    await reset(dut)
    await apb_write(dut, A_PR, RXP - 1)
    await apb_write(dut, A_CTRL, EN)
    await rx_frame(dut, 0x5A, 8, 0, 0)
    await step(dut, 50)
    assert await peek(dut, A_RXLVL) == 0
    await apb_write(dut, A_CTRL, EN | RXEN)
    await step(dut, 4)
    await rx_frame(dut, 0x5A, 8, 0, 0)
    assert await peek(dut, A_RXLVL) == 1
    assert await apb_read(dut, A_RXDATA) == 0x5A


# ---------------------------------------------------------------- timeout


async def wait_rto(dut, box, limit):
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        if (await peek(dut, A_RIS)) & I_RTO:
            return box[0]
    assert False, "RTO did not set"


async def rto_rises(dut, box, p, t):
    hi = SC * p
    f0 = await wait_rto(dut, box, SC * p * (t + 1) * 2 + 100)
    await step(dut, hi + 4)
    await apb_write(dut, A_IC, I_RTO)
    await step(dut, 2)
    assert (await peek(dut, A_RIS)) & I_RTO == 0
    f1 = await wait_rto(dut, box, SC * p * (t + 1) + 50)
    await step(dut, hi + 4)
    await apb_write(dut, A_IC, I_RTO)
    await step(dut, 2)
    assert (await peek(dut, A_RIS)) & I_RTO == 0
    f2 = await wait_rto(dut, box, SC * p * (t + 1) + 50)
    return f0, f1, f2


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_rto_period(dut):
    await start(dut)
    box = [0]
    cocotb.start_soon(count_edges(dut, box))
    t = 4
    await apb_write(dut, A_CFG, cfg_val(8, timeout=t))
    f0, f1, f2 = await rto_rises(dut, box, 1, t)
    assert 8 * t - 2 <= f0 <= 8 * t + 4, "first RTO at edge " + str(f0)
    assert f1 - f0 == 8 * (t + 1), "RTO period " + str(f1 - f0)
    assert f2 - f1 == 8 * (t + 1), "RTO period " + str(f2 - f1)

    await reset(dut)
    t = 3
    await apb_write(dut, A_PR, 1)
    await apb_write(dut, A_CTRL, EN)
    await apb_write(dut, A_CFG, cfg_val(8, timeout=t))
    f0, f1, f2 = await rto_rises(dut, box, 2, t)
    assert f2 - f1 == 16 * (t + 1), "RTO period with PR=1: " + str(f2 - f1)

    await reset(dut)
    t = 2
    await apb_write(dut, A_CFG, cfg_val(8, timeout=t))
    f0, f1, f2 = await rto_rises(dut, box, 1, t)
    assert f1 - f0 == 24, "RTO period with TIMEOUT=2: " + str(f1 - f0)
    assert f2 - f1 == 24, "RTO period with TIMEOUT=2: " + str(f2 - f1)

    # TIMEOUT = 0: flag is always high
    await reset(dut)
    await apb_write(dut, A_CFG, cfg_val(8, timeout=0))
    await step(dut, 3)
    assert (await peek(dut, A_RIS)) & I_RTO
    await apb_write(dut, A_IC, I_RTO)
    assert (await peek(dut, A_RIS)) & I_RTO
    await step(dut)
    assert (await peek(dut, A_RIS)) & I_RTO == 0
    await step(dut)
    assert (await peek(dut, A_RIS)) & I_RTO


@cocotb.test(timeout_time=3, timeout_unit="ms")
async def test_rto_default_and_word_reset(dut):
    await start(dut)
    # default TIMEOUT 63 with a tick every cycle: not before ~504 cycles
    await step(dut, 450)
    assert (await peek(dut, A_RIS)) & I_RTO == 0, "RTO too early with TIMEOUT=63"
    await wait_reg(dut, A_RIS, lambda v: v & I_RTO, 150, "default RTO")

    await reset(dut)
    t = 12
    await apb_write(dut, A_CFG, cfg_val(8, timeout=t))
    await apb_write(dut, A_CTRL, LOOP)
    for k in range(10):
        await apb_write(dut, A_TXDATA, 0x21 + k)
    await wait_reg(dut, A_RXLVL, lambda v: v >= 1, 300, "first word")
    await apb_write(dut, A_IC, I_RTO)
    await step(dut, 2)
    n = 0
    while True:
        await step(dut)
        n += 1
        assert n < 1200, "words did not arrive"
        assert (await peek(dut, A_RIS)) & I_RTO == 0, "RTO during back-to-back words"
        if await peek(dut, A_RXLVL) == 10:
            break
    await wait_reg(dut, A_RIS, lambda v: v & I_RTO, 200, "RTO after traffic")
