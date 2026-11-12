import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
SC = 8

A_RXDATA = 0x0000
A_TXDATA = 0x0004
A_PR = 0x0008
A_CTRL = 0x000C
A_CFG = 0x0010
A_MATCH = 0x001C
A_RX_LEVEL = 0xFE00
A_RX_THR = 0xFE04
A_RX_FLUSH = 0xFE08
A_TX_LEVEL = 0xFE10
A_TX_THR = 0xFE14
A_TX_FLUSH = 0xFE18
A_IM = 0xFF00
A_MIS = 0xFF04
A_RIS = 0xFF08
A_IC = 0xFF0C
A_GCLK = 0xFF10

EN, TXEN, RXEN, LPEN, GFEN = 1, 2, 4, 8, 16
LB = EN | TXEN | RXEN | LPEN

B_TXE, B_RXF, B_TXB, B_RXA, B_BRK, B_MATCH, B_FE, B_PRE, B_OR, B_RTO = range(10)

DEADBEEF = 0xDEADBEEF
T_LIMIT = dict(timeout_time=5, timeout_unit="ms")


# --------------------------------------------------------------------------- helpers


async def start(dut):
    """Start the clock, drive inputs to idle (0; a UART rx line to 1), hold reset for 2 cycles, then release it."""
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PWRITE.value = 0
    dut.PWDATA.value = 0
    dut.PADDR.value = 0
    dut.PENABLE.value = 0
    dut.PSEL.value = 0
    dut.rx.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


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


async def apb_read(dut, addr, sample=True):
    """One APB read; returns PRDATA sampled in the access cycle (side effects happen at its end)."""
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    value = None
    if sample:
        await ReadOnly()
        value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def peek(dut, addr):
    """Combinational look at a register without an APB transfer (PSEL = 0). Call after a falling edge."""
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def cycles(dut, n):
    """Advance n clock cycles, ending just after a falling edge."""
    await ClockCycles(dut.PCLK, n)
    await FallingEdge(dut.PCLK)


async def wait_reg(dut, addr, pred, max_cycles, msg="condition not reached"):
    for _ in range(max_cycles):
        v = await peek(dut, addr)
        if pred(v):
            return v
        await FallingEdge(dut.PCLK)
    assert False, msg


async def ris_bit(dut, bit):
    return ((await peek(dut, A_RIS)) >> bit) & 1


def cfg_val(wlen=8, stp2=0, parity=0, timeout=63):
    return (wlen & 0xF) | ((stp2 & 1) << 4) | ((parity & 7) << 5) | ((timeout & 0x3F) << 8)


def parity_bit(word, wlen, parity):
    x = 0
    for i in range(wlen):
        x ^= (word >> i) & 1
    if parity == 1:
        return 1 - x
    if parity == 2:
        return x
    if parity == 5:
        return 1
    return 0


def tx_wave(word, wlen, parity, stp2, start_len, bit_len):
    w = [0] * start_len
    for i in range(wlen):
        w += [(word >> i) & 1] * bit_len
    if parity != 0:
        w += [parity_bit(word, wlen, parity)] * bit_len
    w += [1] * (bit_len * (2 if stp2 else 1))
    return w


async def capture_tx(dut, n, max_wait=4000):
    for _ in range(max_wait):
        await FallingEdge(dut.PCLK)
        if int(dut.tx.value) == 0:
            break
    else:
        assert False, "tx never started a frame"
    samples = [0]
    for _ in range(n - 1):
        await FallingEdge(dut.PCLK)
        samples.append(int(dut.tx.value))
    return samples


def frame_bits(word, wlen, par_bit=None, stops=(1,)):
    b = [0] + [(word >> i) & 1 for i in range(wlen)]
    if par_bit is not None:
        b.append(par_bit)
    b.extend(stops)
    return b


async def drive_rx(dut, bits, bit_cycles, idle_bits=3):
    await FallingEdge(dut.PCLK)
    for b in bits:
        dut.rx.value = b
        await ClockCycles(dut.PCLK, bit_cycles)
    dut.rx.value = 1
    if idle_bits:
        await ClockCycles(dut.PCLK, bit_cycles * idle_bits)
    await FallingEdge(dut.PCLK)


async def rx_clear(dut):
    await apb_write(dut, A_IC, 0x3FF)
    await apb_write(dut, A_RX_FLUSH, 1)
    await cycles(dut, 2)


async def lb_send(dut, words, max_cycles=3000):
    """Loopback: push words, wait until all received, return them."""
    base = await peek(dut, A_RX_LEVEL)
    for w in words:
        await apb_write(dut, A_TXDATA, w)
    target = base + len(words)
    await wait_reg(dut, A_RX_LEVEL, lambda v: v == target, max_cycles, "loopback words not received")
    got = []
    for _ in words:
        got.append(await apb_read(dut, A_RXDATA))
    return got


async def wait_tx_idle(dut, max_cycles=5000):
    await wait_reg(dut, A_TX_LEVEL, lambda v: v == 0, max_cycles, "TX FIFO did not drain")
    await cycles(dut, 30)
    assert int(dut.tx.value) == 1


# --------------------------------------------------------------------------- tests


@cocotb.test(**T_LIMIT)
async def test_reset_values(dut):
    await start(dut)
    await cycles(dut, 2)
    assert int(dut.PREADY.value) == 1
    assert int(dut.tx.value) == 1
    assert int(dut.IRQ.value) == 0
    exp = {
        A_PR: 0, A_CTRL: 0, A_CFG: 0x3F08, A_MATCH: 0, A_RX_LEVEL: 0, A_RX_THR: 0,
        A_RX_FLUSH: 0, A_TX_LEVEL: 0, A_TX_THR: 0, A_TX_FLUSH: 0, A_IM: 0, A_MIS: 0,
        A_RIS: 1 << B_TXE, A_GCLK: 0,
    }
    for a, v in exp.items():
        got = await apb_read(dut, a)
        assert got == v, f"reg {hex(a)}: got {hex(got)} expected {hex(v)}"
        assert int(dut.PREADY.value) == 1
    for a in (A_TXDATA, A_IC, 0x14, 0x18, 0x20, 0x24, 0x100, 0x8000, 0xFE0C, 0xFE1C,
              0xFE20, 0xFF14, 0xFF18, 0xFFFC):
        got = await apb_read(dut, a)
        assert got == DEADBEEF, f"unmapped {hex(a)} read {hex(got)}"
        assert (await peek(dut, a)) == DEADBEEF
    assert (await peek(dut, A_CFG)) == 0x3F08


@cocotb.test(**T_LIMIT)
async def test_async_reset(dut):
    await start(dut)
    await apb_write(dut, A_PR, 0x55)
    await apb_write(dut, A_CFG, 0x123)
    await apb_write(dut, A_IM, 0x3)
    assert (await peek(dut, A_PR)) == 0x55
    dut.PRESETn.value = 0
    await Timer(2, "ns")
    assert (await peek(dut, A_PR)) == 0
    assert (await peek(dut, A_CFG)) == 0x3F08
    assert (await peek(dut, A_IM)) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await cycles(dut, 2)
    assert (await apb_read(dut, A_PR)) == 0


@cocotb.test(**T_LIMIT)
async def test_register_rw(dut):
    await start(dut)
    await cycles(dut, 2)
    # read-only registers ignore writes
    for a in (A_RX_LEVEL, A_TX_LEVEL, A_MIS, A_RIS, A_RXDATA):
        await apb_write(dut, a, 0xFFFFFFFF)
    assert (await apb_read(dut, A_RX_LEVEL)) == 0
    assert (await apb_read(dut, A_TX_LEVEL)) == 0
    assert (await apb_read(dut, A_MIS)) == 0
    assert (await apb_read(dut, A_RIS)) == 1
    masks = {A_PR: 0xFFFF, A_CTRL: 0x1F, A_CFG: 0x3FFF, A_MATCH: 0x1FF, A_RX_THR: 0xF,
             A_TX_THR: 0xF, A_IM: 0x3FF, A_GCLK: 0x1}
    model = {A_PR: 0, A_CTRL: 0, A_CFG: 0x3F08, A_MATCH: 0, A_RX_THR: 0, A_TX_THR: 0,
             A_IM: 0, A_GCLK: 0}
    for a, m in masks.items():
        if a == A_CTRL:
            continue
        await apb_write(dut, a, 0xFFFFFFFF)
        model[a] = m
        assert (await apb_read(dut, a)) == m, f"reg {hex(a)} mask"
        await apb_write(dut, a, 0)
        model[a] = 0
        assert (await apb_read(dut, a)) == 0
    rng = random.Random(1234)
    addrs = list(masks.keys())
    for _ in range(40):
        a = rng.choice(addrs)
        d = rng.getrandbits(32)
        if a == A_CTRL:
            d &= ~(RXEN | TXEN)
        await apb_write(dut, a, d)
        model[a] = d & masks[a]
        b = rng.choice(addrs)
        got = await apb_read(dut, b)
        assert got == model[b], f"reg {hex(b)}: got {hex(got)} expected {hex(model[b])}"
    for a in addrs:
        got = await apb_read(dut, a)
        assert got == model[a], f"reg {hex(a)}: got {hex(got)} expected {hex(model[a])}"
    await apb_write(dut, A_CTRL, 0x1F)
    assert (await apb_read(dut, A_CTRL)) == 0x1F
    await apb_write(dut, A_CTRL, 0)
    assert (await apb_read(dut, A_CTRL)) == 0


@cocotb.test(**T_LIMIT)
async def test_apb_protocol(dut):
    await start(dut)
    await cycles(dut, 2)
    # setup phase only: no write
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = A_PR, 0x1234
    await cycles(dut, 3)
    dut.PSEL.value, dut.PWRITE.value = 0, 0
    assert (await peek(dut, A_PR)) == 0
    # PENABLE without PSEL: no write
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 1, 1
    dut.PADDR.value, dut.PWDATA.value = A_PR, 0x4321
    await cycles(dut, 3)
    dut.PENABLE.value, dut.PWRITE.value = 0, 0
    assert (await peek(dut, A_PR)) == 0
    # read transfer: no write
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 1, 0
    dut.PADDR.value, dut.PWDATA.value = A_PR, 0x777
    await cycles(dut, 2)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    assert (await peek(dut, A_PR)) == 0
    # setup only at TXDATA: no push
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = A_TXDATA, 0x55
    await cycles(dut, 3)
    dut.PSEL.value, dut.PWRITE.value = 0, 0
    await cycles(dut, 3)
    assert (await peek(dut, A_TX_LEVEL)) == 0
    assert int(dut.tx.value) == 1
    # upper address bits are not decoded
    await apb_write(dut, 0xABCD0008, 0x55)
    assert (await apb_read(dut, 0x12340008)) == 0x55
    assert (await apb_read(dut, A_PR)) == 0x55
    await apb_write(dut, 0x0001FF00, 0x3)
    assert (await apb_read(dut, A_IM)) == 0x3
    assert (await apb_read(dut, 0xFFFF0010)) == 0x3F08
    assert (await peek(dut, 0x5A5A0010)) == 0x3F08
    assert (await peek(dut, 0x5A5A0014)) == DEADBEEF
    await apb_write(dut, 0x00FF0004, 0x12)
    assert (await peek(dut, A_TX_LEVEL)) == 1
    assert int(dut.PREADY.value) == 1


@cocotb.test(**T_LIMIT)
async def test_tx_fifo_levels_and_flush(dut):
    await start(dut)
    await cycles(dut, 2)
    for i in range(1, 17):
        await apb_write(dut, A_TXDATA, 0x100 + i)
        lvl = await apb_read(dut, A_TX_LEVEL)
        assert lvl == i % 16, f"TX level after {i} pushes: {lvl}"
    await apb_write(dut, A_TXDATA, 0x77)
    assert (await peek(dut, A_TX_LEVEL)) == 0
    # TXE is sticky, then cleared and stays clear while not empty
    assert (await ris_bit(dut, B_TXE)) == 1
    await apb_write(dut, A_IC, 1 << B_TXE)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_TXE)) == 0
    # flush writes of 0 have no effect
    await apb_write(dut, A_TX_FLUSH, 0)
    await apb_write(dut, A_TX_FLUSH, 0xFFFFFFFE)
    await cycles(dut, 2)
    assert (await peek(dut, A_TX_FLUSH)) == 0
    assert (await peek(dut, A_TX_LEVEL)) == 0
    assert (await ris_bit(dut, B_TXE)) == 0
    # flush timing
    await apb_write(dut, A_TX_FLUSH, 1)
    assert (await peek(dut, A_TX_FLUSH)) == 1
    assert (await peek(dut, A_TX_LEVEL)) == 0  # still full
    assert (await ris_bit(dut, B_TXE)) == 0
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, A_TX_FLUSH)) == 0
    assert (await peek(dut, A_TX_LEVEL)) == 0
    await FallingEdge(dut.PCLK)
    assert (await ris_bit(dut, B_TXE)) == 1
    # now really empty: pushes count from 1 again
    await apb_write(dut, A_TXDATA, 1)
    await apb_write(dut, A_TXDATA, 2)
    assert (await peek(dut, A_TX_LEVEL)) == 2
    # flush overrides a push in the same cycle
    await apb_write(dut, A_TX_FLUSH, 1)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 1, 1
    dut.PADDR.value, dut.PWDATA.value = A_TXDATA, 0x33
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    assert (await peek(dut, A_TX_LEVEL)) == 0
    await cycles(dut, 3)
    assert (await peek(dut, A_TX_LEVEL)) == 0
    await apb_write(dut, A_TXDATA, 3)
    assert (await peek(dut, A_TX_LEVEL)) == 1


@cocotb.test(**T_LIMIT)
async def test_tx_start_and_stall(dut):
    await start(dut)
    await cycles(dut, 2)
    # TXEN = 0: leaves idle and sits in the start bit
    await apb_write(dut, A_TXDATA, 0x55)
    assert int(dut.tx.value) == 1
    await FallingEdge(dut.PCLK)
    assert int(dut.tx.value) == 1
    await FallingEdge(dut.PCLK)
    assert int(dut.tx.value) == 0
    for _ in range(100):
        await FallingEdge(dut.PCLK)
        assert int(dut.tx.value) == 0
    assert (await peek(dut, A_TX_LEVEL)) == 1
    # PR = 0, EN = 0: every cycle is a baud tick, so TXEN alone transmits
    await apb_write(dut, A_CTRL, TXEN)
    await wait_tx_idle(dut, 400)
    task = cocotb.start_soon(capture_tx(dut, 100))
    await apb_write(dut, A_TXDATA, 0xB4)
    samples = await task
    exp = tx_wave(0xB4, 8, 0, 0, 9, 8)
    exp += [1] * (100 - len(exp))
    assert samples == exp, f"tx waveform with EN=0 PR=0: {samples}"
    await wait_tx_idle(dut, 400)
    # PR = 3 with EN = 0: no ticks, stuck in the start bit
    await apb_write(dut, A_PR, 3)
    await apb_write(dut, A_TXDATA, 0x0F)
    await cycles(dut, 3)
    for _ in range(300):
        await FallingEdge(dut.PCLK)
        assert int(dut.tx.value) == 0
    assert (await peek(dut, A_TX_LEVEL)) == 1
    await apb_write(dut, A_CTRL, EN | TXEN)
    await wait_tx_idle(dut, 2000)
    # EN = 1, TXEN = 0: stuck as well
    await apb_write(dut, A_CTRL, EN)
    await apb_write(dut, A_TXDATA, 0xF0)
    await cycles(dut, 3)
    for _ in range(300):
        await FallingEdge(dut.PCLK)
        assert int(dut.tx.value) == 0
    assert (await peek(dut, A_TX_LEVEL)) == 1
    await apb_write(dut, A_CTRL, EN | TXEN)
    await wait_tx_idle(dut, 2000)


@cocotb.test(**T_LIMIT)
async def test_tx_waveform_pr0(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, EN | TXEN)
    rng = random.Random(77)
    configs = [(8, 0, 0), (8, 1, 0), (8, 2, 1), (5, 0, 0), (9, 2, 0), (7, 4, 1), (6, 5, 0),
               (9, 1, 1), (8, 3, 0), (8, 6, 1), (8, 7, 0), (5, 1, 1), (9, 5, 1), (6, 2, 0),
               (7, 1, 0), (5, 2, 1)]
    fixed = [(0x1FF, 0x000), (0x155, 0x0AA)]
    gaps = set()
    for idx, (wlen, par, stp2) in enumerate(configs):
        await apb_write(dut, A_CFG, cfg_val(wlen, stp2, par))
        if idx < len(fixed):
            w1, w2 = fixed[idx]
        else:
            w1, w2 = rng.randrange(512), rng.randrange(512)
        f1 = tx_wave(w1, wlen, par, stp2, SC + 1, SC)
        f2 = tx_wave(w2, wlen, par, stp2, SC + 1, SC)
        n = len(f1) + 5 + len(f2)
        task = cocotb.start_soon(capture_tx(dut, n))
        await apb_write(dut, A_TXDATA, w1)
        await apb_write(dut, A_TXDATA, w2)
        samples = await task
        found = None
        for g in range(6):
            exp = f1 + [1] * g + f2 + [1] * (5 - g)
            if samples == exp:
                found = g
                break
        assert found is not None, f"cfg {(wlen, par, stp2)} words {hex(w1)},{hex(w2)}: tx {samples}"
        gaps.add(found)
        await wait_tx_idle(dut, 500)
    assert len(gaps) == 1, f"inter-frame gap varies with config: {gaps}"


@cocotb.test(**T_LIMIT)
async def test_tx_waveform_prescaler(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, EN | TXEN)
    rng = random.Random(99)
    for pr, cfgs in ((1, [(8, 0, 0), (7, 1, 1)]), (3, [(8, 2, 0), (9, 5, 1)]),
                     (6, [(5, 1, 0), (8, 0, 1)])):
        await apb_write(dut, A_PR, pr)
        bl = SC * (pr + 1)
        lo, hi = SC * (pr + 1) + 1, (SC + 1) * (pr + 1)
        for wlen, par, stp2 in cfgs:
            await apb_write(dut, A_CFG, cfg_val(wlen, stp2, par))
            w = rng.randrange(512)
            rest = tx_wave(w, wlen, par, stp2, 0, bl)
            n = hi + len(rest)
            task = cocotb.start_soon(capture_tx(dut, n))
            await apb_write(dut, A_TXDATA, w)
            samples = await task
            ok = False
            for L in range(lo, hi + 1):
                if samples == [0] * L + rest + [1] * (hi - L):
                    ok = True
                    break
            assert ok, f"PR={pr} cfg {(wlen, par, stp2)} word {hex(w)}: tx {samples}"
            await wait_tx_idle(dut, 3000)


@cocotb.test(**T_LIMIT)
async def test_loopback_configs(dut):
    await start(dut)
    dut.rx.value = 0  # loopback must ignore rx
    await apb_write(dut, A_CTRL, LB)
    rng = random.Random(4242)
    configs = [(8, 0, 0), (5, 1, 0), (6, 2, 1), (7, 4, 0), (9, 5, 1), (9, 0, 1), (5, 3, 1),
               (8, 6, 0), (8, 7, 1), (9, 1, 0), (6, 5, 0), (7, 2, 1), (9, 2, 0), (5, 4, 1)]
    for pr, cfgs in ((0, configs), (2, [(8, 1, 1), (9, 2, 0), (5, 0, 0)])):
        await apb_write(dut, A_PR, pr)
        for wlen, par, stp2 in cfgs:
            await apb_write(dut, A_CFG, cfg_val(wlen, stp2, par))
            await apb_write(dut, A_IC, 0x3FF)
            words = [rng.randrange(1024) for _ in range(3)]
            got = await lb_send(dut, words, 3000 * (pr + 1))
            mask = (1 << wlen) - 1
            assert got == [w & mask for w in words], \
                f"PR={pr} cfg {(wlen, par, stp2)} sent {words} got {got}"
            ris = await peek(dut, A_RIS)
            assert (ris >> B_PRE) & 1 == 0, f"unexpected parity error cfg {(wlen, par, stp2)}"
            assert (ris >> B_FE) & 1 == 0, f"unexpected frame error cfg {(wlen, par, stp2)}"
            assert (ris >> B_OR) & 1 == 0
            await wait_tx_idle(dut)
    # loopback takes priority over the glitch filter
    await apb_write(dut, A_CTRL, LB | GFEN)
    await apb_write(dut, A_CFG, cfg_val(8, 0, 2))
    got = await lb_send(dut, [0x3C, 0x1A5], 6000)
    assert got == [0x3C, 0xA5]
    await wait_tx_idle(dut)
    dut.rx.value = 1


@cocotb.test(**T_LIMIT)
async def test_match(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, LB)
    await apb_write(dut, A_MATCH, 0x5A)
    await apb_write(dut, A_IC, 0x3FF)
    assert (await lb_send(dut, [0x5B])) == [0x5B]
    assert (await ris_bit(dut, B_MATCH)) == 0
    assert (await lb_send(dut, [0x5A])) == [0x5A]
    assert (await ris_bit(dut, B_MATCH)) == 1
    await apb_write(dut, A_IC, 1 << B_MATCH)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_MATCH)) == 0
    assert (await lb_send(dut, [0x15A])) == [0x5A]
    assert (await ris_bit(dut, B_MATCH)) == 1
    await wait_tx_idle(dut)
    await apb_write(dut, A_CFG, cfg_val(9))
    await apb_write(dut, A_IC, 0x3FF)
    assert (await lb_send(dut, [0x15A])) == [0x15A]
    assert (await ris_bit(dut, B_MATCH)) == 0
    await apb_write(dut, A_MATCH, 0x1A5)
    assert (await lb_send(dut, [0x0A5])) == [0x0A5]
    assert (await ris_bit(dut, B_MATCH)) == 0
    assert (await lb_send(dut, [0x1A5])) == [0x1A5]
    assert (await ris_bit(dut, B_MATCH)) == 1


@cocotb.test(**T_LIMIT)
async def test_rx_fifo_full_overrun_stale(dut):
    await start(dut)
    await apb_write(dut, A_CFG, cfg_val(9))
    await apb_write(dut, A_CTRL, EN | LPEN)
    rng = random.Random(555)
    words = [rng.randrange(512) for _ in range(17)]
    for w in words:
        await apb_write(dut, A_TXDATA, w)
    assert (await peek(dut, A_TX_LEVEL)) == 0
    await apb_write(dut, A_CTRL, LB)
    await wait_reg(dut, A_RIS, lambda v: (v >> B_RXF) & 1 == 1, 5000, "RX FIFO never full")
    assert (await peek(dut, A_RX_LEVEL)) == 0
    await cycles(dut, 300)
    assert (await peek(dut, A_TX_LEVEL)) == 0
    assert int(dut.tx.value) == 1
    ris = await peek(dut, A_RIS)
    assert (ris >> B_OR) & 1 == 0, "17th TX word should have been dropped"
    assert (ris >> B_RXA) & 1 == 1
    # clearing RXF while full re-sets it
    await apb_write(dut, A_IC, 1 << B_RXF)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_RXF)) == 1
    # overrun
    await apb_write(dut, A_TXDATA, 0x123)
    await wait_reg(dut, A_RIS, lambda v: (v >> B_OR) & 1 == 1, 600, "no overrun")
    await wait_tx_idle(dut)
    assert (await peek(dut, A_RX_LEVEL)) == 0
    for i in range(16):
        v = await apb_read(dut, A_RXDATA)
        assert v == words[i], f"RX word {i}: got {hex(v)} expected {hex(words[i])}"
        if i == 0:
            assert (await peek(dut, A_RX_LEVEL)) == 15
            await apb_write(dut, A_IC, (1 << B_RXF) | (1 << B_OR))
            await cycles(dut, 3)
            ris = await peek(dut, A_RIS)
            assert (ris >> B_RXF) & 1 == 0
            assert (ris >> B_OR) & 1 == 0
    assert (await peek(dut, A_RX_LEVEL)) == 0
    # stale reads on empty: entry 0 still holds words[0], no pop
    assert (await apb_read(dut, A_RXDATA)) == words[0]
    assert (await peek(dut, A_RX_LEVEL)) == 0
    assert (await apb_read(dut, A_RXDATA)) == words[0]
    assert (await peek(dut, A_RX_LEVEL)) == 0
    assert (await lb_send(dut, [0x0F0])) == [0x0F0]


@cocotb.test(**T_LIMIT)
async def test_rx_read_side_effects_and_flush(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, LB)
    for w in (0x11, 0x22, 0x33):
        await apb_write(dut, A_TXDATA, w)
    await wait_reg(dut, A_RX_LEVEL, lambda v: v == 3, 2000)
    for _ in range(5):
        assert (await peek(dut, A_RXDATA)) == 0x11
        await FallingEdge(dut.PCLK)
    assert (await peek(dut, A_RX_LEVEL)) == 3
    await apb_write(dut, A_RXDATA, 0x1FF)
    assert (await peek(dut, A_RX_LEVEL)) == 3
    assert (await peek(dut, A_RXDATA)) == 0x11
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = A_RXDATA
    await cycles(dut, 3)
    dut.PSEL.value = 0
    assert (await peek(dut, A_RX_LEVEL)) == 3
    assert (await apb_read(dut, A_RXDATA)) == 0x11
    assert (await peek(dut, A_RX_LEVEL)) == 2
    # flush with bit 0 clear does nothing
    await apb_write(dut, A_RX_FLUSH, 2)
    await cycles(dut, 2)
    assert (await peek(dut, A_RX_LEVEL)) == 2
    # flush timing
    await apb_write(dut, A_RX_FLUSH, 1)
    assert (await peek(dut, A_RX_FLUSH)) == 1
    assert (await peek(dut, A_RX_LEVEL)) == 2
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, A_RX_FLUSH)) == 0
    assert (await peek(dut, A_RX_LEVEL)) == 0
    await cycles(dut, 3)
    assert (await peek(dut, A_RX_LEVEL)) == 0
    assert (await lb_send(dut, [0x44, 0x55])) == [0x44, 0x55]
    # reading an empty FIFO does not pop
    await apb_read(dut, A_RXDATA, sample=False)
    assert (await peek(dut, A_RX_LEVEL)) == 0
    assert (await lb_send(dut, [0x66])) == [0x66]


@cocotb.test(**T_LIMIT)
async def test_rx_thresholds(dut):
    await start(dut)
    await apb_write(dut, A_RX_THR, 2)
    await apb_write(dut, A_CTRL, LB)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_RXA)) == 0

    async def send_one(level):
        await apb_write(dut, A_TXDATA, level)
        await wait_reg(dut, A_RX_LEVEL, lambda v: v == level, 1000)
        await cycles(dut, 2)

    await send_one(1)
    assert (await ris_bit(dut, B_RXA)) == 0
    await send_one(2)
    assert (await ris_bit(dut, B_RXA)) == 0
    await send_one(3)
    assert (await ris_bit(dut, B_RXA)) == 1
    await apb_write(dut, A_IC, 1 << B_RXA)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_RXA)) == 1
    assert (await apb_read(dut, A_RXDATA)) == 1
    await apb_write(dut, A_IC, 1 << B_RXA)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_RXA)) == 0
    await wait_tx_idle(dut)
    await apb_write(dut, A_RX_THR, 15)
    for i in range(13):
        await apb_write(dut, A_TXDATA, 0x40 + i)
    await wait_reg(dut, A_RX_LEVEL, lambda v: v == 15, 3000)
    await cycles(dut, 2)
    await apb_write(dut, A_IC, (1 << B_RXA) | (1 << B_RXF))
    await cycles(dut, 3)
    ris = await peek(dut, A_RIS)
    assert (ris >> B_RXA) & 1 == 0
    assert (ris >> B_RXF) & 1 == 0
    await wait_tx_idle(dut)
    await apb_write(dut, A_TXDATA, 0x99)
    await wait_reg(dut, A_RIS, lambda v: (v >> B_RXF) & 1 == 1, 1000, "RXF not set")
    assert (await peek(dut, A_RX_LEVEL)) == 0
    assert (await ris_bit(dut, B_RXA)) == 1
    await apb_write(dut, A_IC, (1 << B_RXA) | (1 << B_RXF))
    await cycles(dut, 3)
    ris = await peek(dut, A_RIS)
    assert (ris >> B_RXA) & 1 == 1
    assert (ris >> B_RXF) & 1 == 1


@cocotb.test(**T_LIMIT)
async def test_tx_thresholds(dut):
    await start(dut)
    await cycles(dut, 2)
    assert (await ris_bit(dut, B_TXB)) == 0
    await apb_write(dut, A_TX_THR, 4)
    await cycles(dut, 2)
    assert (await ris_bit(dut, B_TXB)) == 1
    await apb_write(dut, A_IC, 1 << B_TXB)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_TXB)) == 1
    for i in range(3):
        await apb_write(dut, A_TXDATA, i)
    assert (await peek(dut, A_TX_LEVEL)) == 3
    await apb_write(dut, A_IC, 1 << B_TXB)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_TXB)) == 1
    await apb_write(dut, A_TXDATA, 3)
    assert (await peek(dut, A_TX_LEVEL)) == 4
    await apb_write(dut, A_IC, 1 << B_TXB)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_TXB)) == 0
    await cycles(dut, 5)
    assert (await ris_bit(dut, B_TXB)) == 0
    await apb_write(dut, A_TX_THR, 5)
    await cycles(dut, 2)
    assert (await ris_bit(dut, B_TXB)) == 1
    for i in range(12):
        await apb_write(dut, A_TXDATA, i)
    assert (await peek(dut, A_TX_LEVEL)) == 0
    await apb_write(dut, A_IC, (1 << B_TXB) | (1 << B_TXE))
    await cycles(dut, 3)
    assert (await peek(dut, A_RIS)) & 0x5 == 0
    await apb_write(dut, A_TX_THR, 15)
    await cycles(dut, 3)
    assert (await peek(dut, A_RIS)) & 0x5 == 0, "TXB must not set when TX FIFO full"
    await apb_write(dut, A_TX_FLUSH, 1)
    await cycles(dut, 3)
    assert (await peek(dut, A_RIS)) & 0x5 == 0x5
    await apb_write(dut, A_TX_THR, 0)
    await apb_write(dut, A_IC, 0x5)
    await cycles(dut, 3)
    assert (await peek(dut, A_RIS)) & 0x5 == 0x1


@cocotb.test(**T_LIMIT)
async def test_ic_timing(dut):
    await start(dut)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_TXE)) == 1
    await apb_write(dut, A_IC, 1)
    assert (await ris_bit(dut, B_TXE)) == 1
    await FallingEdge(dut.PCLK)
    assert (await ris_bit(dut, B_TXE)) == 0, "RIS bit should clear on the edge after IC write"
    await FallingEdge(dut.PCLK)
    assert (await ris_bit(dut, B_TXE)) == 1, "IC holds only one cycle"
    # IC writes of other bits / zero do not clear
    await apb_write(dut, A_IC, 0)
    for _ in range(3):
        assert (await ris_bit(dut, B_TXE)) == 1
        await FallingEdge(dut.PCLK)
    await apb_write(dut, A_IC, 0x3FE)
    for _ in range(3):
        assert (await ris_bit(dut, B_TXE)) == 1
        await FallingEdge(dut.PCLK)
    await apb_write(dut, A_TX_THR, 1)
    await cycles(dut, 2)
    assert (await peek(dut, A_RIS)) == 0x5
    await apb_write(dut, A_IC, 0x5)
    assert (await peek(dut, A_RIS)) == 0x5
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, A_RIS)) == 0x0
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, A_RIS)) == 0x5
    # condition gone: stays clear
    await apb_write(dut, A_TXDATA, 0x1)
    await apb_write(dut, A_IC, 0x5)
    await cycles(dut, 4)
    assert (await peek(dut, A_RIS)) == 0x0


@cocotb.test(**T_LIMIT)
async def test_irq_mask(dut):
    await start(dut)
    await cycles(dut, 2)
    assert (await peek(dut, A_RIS)) == 1
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, A_IM, 1)
    await cycles(dut, 1)
    assert (await peek(dut, A_MIS)) == 1
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, A_IM, 0x3FE)
    await cycles(dut, 1)
    assert (await peek(dut, A_MIS)) == 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, A_TX_THR, 3)
    await cycles(dut, 1)
    assert (await peek(dut, A_RIS)) == 0x5
    for im in [1 << i for i in range(10)] + [0x3FF, 0x2AA, 0x155, 0x0, 0x3FA, 0x4]:
        await apb_write(dut, A_IM, im)
        await cycles(dut, 1)
        ris = await peek(dut, A_RIS)
        mis = await peek(dut, A_MIS)
        assert ris == 0x5
        assert mis == (0x5 & im), f"IM {hex(im)}: MIS {hex(mis)}"
        assert int(dut.IRQ.value) == (1 if mis else 0), f"IM {hex(im)}: IRQ wrong"


@cocotb.test(**T_LIMIT)
async def test_rx_parity(dut):
    await start(dut)
    pr = 7
    bit = SC * (pr + 1)
    await apb_write(dut, A_PR, pr)
    await apb_write(dut, A_CTRL, EN | RXEN)
    await cycles(dut, 10)
    cases = [
        # wlen, parity, word, sent parity bit, expect PRE
        (8, 1, 0x5A, 1, 0), (8, 1, 0x5A, 0, 1),
        (8, 2, 0x5B, 1, 0), (8, 2, 0x5B, 0, 1),
        (8, 4, 0x33, 0, 0), (8, 4, 0x33, 1, 1),
        (8, 5, 0x33, 1, 0), (8, 5, 0x33, 0, 1),
        (8, 3, 0x81, 0, 0), (8, 3, 0x81, 1, 0),
        (8, 6, 0x7E, 0, 0), (8, 7, 0x01, 1, 0),
        (5, 1, 0x13, 0, 0), (5, 1, 0x13, 1, 1),
        (9, 2, 0x1C3, 1, 0), (9, 2, 0x1C3, 0, 1),
    ]
    for wlen, par, word, pbit, exp_pre in cases:
        await apb_write(dut, A_CFG, cfg_val(wlen, 1, par))
        await rx_clear(dut)
        await drive_rx(dut, frame_bits(word, wlen, pbit, (1, 1)), bit, idle_bits=3)
        ris = await peek(dut, A_RIS)
        tag = f"wlen {wlen} parity {par} word {hex(word)} pbit {pbit}"
        assert (ris >> B_PRE) & 1 == exp_pre, f"PRE wrong: {tag}"
        assert (ris >> B_FE) & 1 == 0, f"FE wrong: {tag}"
        if not exp_pre:
            assert (await peek(dut, A_RX_LEVEL)) == 1, f"no word: {tag}"
            v = await apb_read(dut, A_RXDATA)
            assert v == word & ((1 << wlen) - 1), f"data {hex(v)}: {tag}"


@cocotb.test(**T_LIMIT)
async def test_rx_frame_error(dut):
    await start(dut)
    pr = 7
    bit = SC * (pr + 1)
    await apb_write(dut, A_PR, pr)
    await apb_write(dut, A_CTRL, EN | RXEN)
    await cycles(dut, 10)
    # good frame 8N1
    await rx_clear(dut)
    await drive_rx(dut, frame_bits(0x96, 8), bit, idle_bits=3)
    assert (await peek(dut, A_RX_LEVEL)) == 1
    assert (await apb_read(dut, A_RXDATA)) == 0x96
    assert (await ris_bit(dut, B_FE)) == 0
    # STP2 = 0: a 0 stop bit is never reported
    await drive_rx(dut, frame_bits(0x55, 8, None, (0,)), bit, idle_bits=14)
    assert (await ris_bit(dut, B_FE)) == 0
    # STP2 = 1: 0 only in last stop bit is not reported
    await apb_write(dut, A_CFG, cfg_val(8, 1, 0))
    await rx_clear(dut)
    await drive_rx(dut, frame_bits(0x55, 8, None, (1, 0)), bit, idle_bits=14)
    assert (await ris_bit(dut, B_FE)) == 0
    # STP2 = 1: 0 in first stop bit is reported
    await rx_clear(dut)
    await drive_rx(dut, frame_bits(0x55, 8, None, (0, 1)), bit, idle_bits=3)
    assert (await ris_bit(dut, B_FE)) == 1
    # with parity
    await apb_write(dut, A_CFG, cfg_val(7, 1, 2))
    await rx_clear(dut)
    await drive_rx(dut, frame_bits(0x2B, 7, parity_bit(0x2B, 7, 2), (1, 1)), bit, idle_bits=3)
    ris = await peek(dut, A_RIS)
    assert (ris >> B_FE) & 1 == 0 and (ris >> B_PRE) & 1 == 0
    assert (await apb_read(dut, A_RXDATA)) == 0x2B
    await drive_rx(dut, frame_bits(0x2B, 7, parity_bit(0x2B, 7, 2), (0, 1)), bit, idle_bits=3)
    ris = await peek(dut, A_RIS)
    assert (ris >> B_FE) & 1 == 1 and (ris >> B_PRE) & 1 == 0


@cocotb.test(**T_LIMIT)
async def test_rx_break_single_frame(dut):
    await start(dut)
    pr = 7
    bit = SC * (pr + 1)
    await apb_write(dut, A_PR, pr)
    await apb_write(dut, A_CFG, cfg_val(9, 1, 2))
    await apb_write(dut, A_CTRL, EN | RXEN)
    await cycles(dut, 10)
    await rx_clear(dut)
    # 11 zero samples then a 1: no break
    await drive_rx(dut, frame_bits(0, 9, 0, (0, 1)), bit, idle_bits=3)
    assert (await ris_bit(dut, B_BRK)) == 0, "break with only 11 zero samples"
    assert (await ris_bit(dut, B_PRE)) == 0
    # 12 zero samples: break
    await drive_rx(dut, frame_bits(0, 9, 0, (0, 0)), bit, idle_bits=16)
    assert (await ris_bit(dut, B_BRK)) == 1, "no break after 12 zero samples"


@cocotb.test(**T_LIMIT)
async def test_rx_break_across_frames(dut):
    await start(dut)
    pr = 7
    bit = SC * (pr + 1)
    await apb_write(dut, A_PR, pr)
    await apb_write(dut, A_CTRL, EN | RXEN)
    await cycles(dut, 10)
    await rx_clear(dut)
    # 0x0F + stop 0, then 0xC0: 4 + 1 + 6 = 11 zero samples
    bits = frame_bits(0x0F, 8, None, (0,)) + frame_bits(0xC0, 8)
    await drive_rx(dut, bits, bit, idle_bits=4)
    assert (await ris_bit(dut, B_BRK)) == 0, "break with only 11 zero samples"
    # 0x07 + stop 0, then 0xC0: 5 + 1 + 6 = 12 zero samples
    bits = frame_bits(0x07, 8, None, (0,)) + frame_bits(0xC0, 8)
    await drive_rx(dut, bits, bit, idle_bits=4)
    assert (await ris_bit(dut, B_BRK)) == 1, "break history must span frames"


@cocotb.test(**T_LIMIT)
async def test_glitch_filter(dut):
    await start(dut)
    pr = 15
    bit = SC * (pr + 1)
    await apb_write(dut, A_PR, pr)
    await apb_write(dut, A_CTRL, EN | GFEN)
    await cycles(dut, 80)
    await apb_write(dut, A_CTRL, EN | GFEN | RXEN)
    await cycles(dut, 50)
    await apb_write(dut, A_RX_FLUSH, 1)
    await cycles(dut, 2)
    assert (await peek(dut, A_RX_LEVEL)) == 0
    await FallingEdge(dut.PCLK)
    for _ in range(30):
        dut.rx.value = 0
        await ClockCycles(dut.PCLK, 6)
        dut.rx.value = 1
        await ClockCycles(dut.PCLK, 11)
    await cycles(dut, 3000)
    assert (await peek(dut, A_RX_LEVEL)) == 0, "glitches got through the filter"
    for w in (0xA5, 0x3C):
        await drive_rx(dut, frame_bits(w, 8), bit, idle_bits=3)
        assert (await peek(dut, A_RX_LEVEL)) == 1
        assert (await apb_read(dut, A_RXDATA)) == w


@cocotb.test(**T_LIMIT)
async def test_rto_after_reset(dut):
    await start(dut)
    # PR = 0, EN = 0: every cycle is a baud tick; TIMEOUT = 63 -> 63 * 8 ticks
    await cycles(dut, 502)
    assert (await ris_bit(dut, B_RTO)) == 0, "RTO too early"
    await cycles(dut, 5)
    assert (await ris_bit(dut, B_RTO)) == 1, "RTO too late"
    await cycles(dut, 13)
    await apb_write(dut, A_IC, 1 << B_RTO)
    await cycles(dut, 3)
    assert (await ris_bit(dut, B_RTO)) == 0
    await cycles(dut, 1005 - 526)
    assert (await ris_bit(dut, B_RTO)) == 0, "RTO period too short"
    await cycles(dut, 20)
    assert (await ris_bit(dut, B_RTO)) == 1, "RTO period too long"


@cocotb.test(**T_LIMIT)
async def test_rto_period(dut):
    await start(dut)
    cnt = [0]

    async def count_edges():
        while True:
            await RisingEdge(dut.PCLK)
            cnt[0] += 1

    cocotb.start_soon(count_edges())
    await apb_write(dut, A_PR, 9)
    await apb_write(dut, A_CTRL, EN)
    await apb_write(dut, A_CFG, cfg_val(8, 0, 0, 5))

    async def wait_rto(maxc):
        for _ in range(maxc):
            await FallingEdge(dut.PCLK)
            if await ris_bit(dut, B_RTO):
                return cnt[0]
        assert False, "RTO not set"

    t1 = await wait_rto(3000)
    # level, not pulse: clearing inside the window re-sets it
    await apb_write(dut, A_IC, 1 << B_RTO)
    await cycles(dut, 2)
    assert (await ris_bit(dut, B_RTO)) == 1
    await cycles(dut, 100)
    await apb_write(dut, A_IC, 1 << B_RTO)
    await cycles(dut, 2)
    assert (await ris_bit(dut, B_RTO)) == 0
    t2 = await wait_rto(1000)
    assert abs((t2 - t1) - 480) <= 1, f"RTO period {t2 - t1}, expected 480"


@cocotb.test(**T_LIMIT)
async def test_rto_reset_by_words(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, LB)
    for i in range(16):
        await apb_write(dut, A_TXDATA, 0x10 + i)
    await wait_reg(dut, A_RIS, lambda v: (v >> B_RXF) & 1 == 1, 4000, "RX never full")
    await cycles(dut, 20)
    assert (await ris_bit(dut, B_RTO)) == 0, "completed words must restart the timeout"
    await cycles(dut, 600)
    assert (await ris_bit(dut, B_RTO)) == 1


async def lb_measure(dut, word):
    """CTRL = EN|LPEN, stall a frame, enable TX+RX; return cycles to RX_LEVEL = 1."""
    await apb_write(dut, A_TXDATA, word)
    await cycles(dut, 5)
    await apb_write(dut, A_CTRL, LB)
    d = None
    for i in range(1, 400):
        await FallingEdge(dut.PCLK)
        if (await peek(dut, A_RX_LEVEL)) == 1:
            d = i
            break
    assert d is not None, "loopback word not received"
    await wait_tx_idle(dut, 300)
    await apb_write(dut, A_CTRL, EN | LPEN)
    assert (await apb_read(dut, A_RXDATA)) == word
    assert (await peek(dut, A_RX_LEVEL)) == 0
    return d


@cocotb.test(**T_LIMIT)
async def test_rx_fifo_write_read_empty(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, EN | LPEN)
    await lb_measure(dut, 0x21)
    d1 = await lb_measure(dut, 0x42)
    d2 = await lb_measure(dut, 0x63)
    if d1 != d2 or d1 < 5:
        dut._log.info(f"skipping aligned check: d1={d1} d2={d2}")
        return
    await apb_write(dut, A_TXDATA, 0x84)
    await cycles(dut, 5)
    await apb_write(dut, A_CTRL, LB)
    await cycles(dut, d1 - 3)
    await apb_read(dut, A_RXDATA, sample=False)  # access edge == push edge
    await wait_tx_idle(dut, 300)
    assert (await peek(dut, A_RX_LEVEL)) == 0, "write+read on empty FIFO must leave it empty"
    await apb_write(dut, A_CTRL, EN | LPEN)
    d3 = await lb_measure(dut, 0xA5)
    assert d3 == d1


async def tx_measure(dut, word):
    """CTRL = EN, stall a frame, enable TX; return cycles to TX_LEVEL change 1 -> 0."""
    await apb_write(dut, A_TXDATA, word)
    await cycles(dut, 5)
    await apb_write(dut, A_CTRL, EN | TXEN)
    d = None
    for i in range(1, 400):
        await FallingEdge(dut.PCLK)
        if (await peek(dut, A_TX_LEVEL)) == 0:
            d = i
            break
    assert d is not None, "TX word never popped"
    await cycles(dut, 20)
    await apb_write(dut, A_CTRL, EN)
    return d


@cocotb.test(**T_LIMIT)
async def test_tx_fifo_write_read_full(dut):
    await start(dut)
    await apb_write(dut, A_CTRL, EN)
    await tx_measure(dut, 0x11)
    d1 = await tx_measure(dut, 0x22)
    d2 = await tx_measure(dut, 0x33)
    if d1 != d2 or d1 < 5:
        dut._log.info(f"skipping aligned check: d1={d1} d2={d2}")
        return
    for i in range(16):
        await apb_write(dut, A_TXDATA, i)
    assert (await peek(dut, A_TX_LEVEL)) == 0
    await cycles(dut, 5)
    await apb_write(dut, A_CTRL, EN | TXEN)
    await cycles(dut, d1 - 3)
    await apb_write(dut, A_TXDATA, 0x1FF)  # write edge == pop edge, FIFO full
    assert (await peek(dut, A_TX_LEVEL)) == 15, "write on full FIFO with read must be dropped"
    await cycles(dut, 5)
    assert (await peek(dut, A_TX_LEVEL)) == 15
