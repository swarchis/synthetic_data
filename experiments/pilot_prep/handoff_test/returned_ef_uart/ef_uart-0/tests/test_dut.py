import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

RXDATA = 0x0000
TXDATA = 0x0004
PR = 0x0008
CTRL = 0x000C
CFG = 0x0010
MATCH = 0x001C
RX_LEVEL = 0xFE00
RX_THRESHOLD = 0xFE04
RX_FLUSH = 0xFE08
TX_LEVEL = 0xFE10
TX_THRESHOLD = 0xFE14
TX_FLUSH = 0xFE18
IM = 0xFF00
MIS = 0xFF04
RIS = 0xFF08
IC = 0xFF0C
GCLK = 0xFF10


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PWRITE.value = 0
    dut.PWDATA.value = 0
    dut.PADDR.value = 0
    dut.PENABLE.value = 0
    dut.PSEL.value = 0
    dut.rx.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def wait_cycles(dut, count):
    if count:
        await ClockCycles(dut.PCLK, count)
        await FallingEdge(dut.PCLK)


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
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


def parity_bit(word, width, mode):
    x = 0
    for bit in range(width):
        x ^= (word >> bit) & 1
    if mode == 1:
        return x ^ 1
    if mode == 2:
        return x
    if mode == 5:
        return 1
    return 0


async def send_bit(dut, value, clocks):
    await FallingEdge(dut.PCLK)
    dut.rx.value = value
    await ClockCycles(dut.PCLK, clocks)


async def send_frame(dut, word, width=8, mode=0, stops=1,
                     bad_parity=False, first_stop=1, clocks=32):
    await send_bit(dut, 0, clocks)
    for bit in range(width):
        await send_bit(dut, (word >> bit) & 1, clocks)
    if mode:
        value = parity_bit(word, width, mode)
        if bad_parity:
            value ^= 1
        await send_bit(dut, value, clocks)
    for index in range(stops):
        value = first_stop if index == 0 else 1
        await send_bit(dut, value, clocks)
    await FallingEdge(dut.PCLK)
    dut.rx.value = 1
    await wait_cycles(dut, clocks)


async def check_tx_frame(dut, word, width, mode, stops, clocks=32):
    # The write has just completed. Find the first visible start-bit cycle.
    for unused in range(100):
        if int(dut.tx.value) == 0:
            break
        await FallingEdge(dut.PCLK)
    else:
        assert False, "transmitter did not start"

    # The start lasts nine baud ticks. Sample well inside each following bit;
    # the baud generator can be at any phase when the frame starts.
    await wait_cycles(dut, 9 * (clocks // 8) + clocks // 2)
    for bit in range(width):
        expected = (word >> bit) & 1
        assert int(dut.tx.value) == expected, ("TX data", bit, word)
        await wait_cycles(dut, clocks)

    if mode:
        assert int(dut.tx.value) == parity_bit(word, width, mode), (
            "TX parity", word, width, mode
        )
        await wait_cycles(dut, clocks)

    for index in range(stops):
        assert int(dut.tx.value) == 1, ("TX stop", index)
        await wait_cycles(dut, clocks)

    await wait_cycles(dut, clocks)
    assert int(dut.tx.value) == 1
    assert await apb_read(dut, TX_LEVEL) == 0


@cocotb.test()
async def registers_and_decode(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1

    defaults = [
        (PR, 0), (CTRL, 0), (CFG, 0x3F08), (MATCH, 0),
        (RX_LEVEL, 0), (RX_THRESHOLD, 0), (RX_FLUSH, 0),
        (TX_LEVEL, 0), (TX_THRESHOLD, 0), (TX_FLUSH, 0),
        (IM, 0), (GCLK, 0),
    ]
    for addr, expected in defaults:
        assert await peek(dut, addr) == expected, (addr, expected)
        assert int(dut.PREADY.value) == 1

    for addr in [TXDATA, IC, 0x0014, 0x0018, 0x0020, 0xFE0C, 0xFF14]:
        assert await peek(dut, addr) == 0xDEADBEEF, addr

    rng = random.Random(8321)
    registers = [
        (PR, 16), (CTRL, 5), (CFG, 14), (MATCH, 9),
        (RX_THRESHOLD, 4), (TX_THRESHOLD, 4), (IM, 10), (GCLK, 1),
    ]
    for addr, width in registers:
        for data in [0xFFFFFFFF, 0, 0xA5A55A5A, rng.getrandbits(32)]:
            await apb_write(dut, addr | 0x12340000, data)
            expected = data & ((1 << width) - 1)
            assert await peek(dut, addr) == expected, (addr, data)
            assert await peek(dut, addr | 0xABCD0000) == expected

    # PSEL without PENABLE, and PENABLE without PSEL, must not write.
    await apb_write(dut, PR, 0x1234)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = PR
    dut.PWDATA.value = 0x5678
    dut.PWRITE.value = 1
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await wait_cycles(dut, 3)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await wait_cycles(dut, 3)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await peek(dut, PR) == 0x1234

    # Writes to read-only and unmapped locations do not change levels.
    await apb_write(dut, CTRL, 0)
    for addr in [RX_LEVEL, TX_LEVEL, 0x0014, 0xFE0C]:
        await apb_write(dut, addr, 0xFFFFFFFF)
    assert await peek(dut, RX_LEVEL) == 0
    assert await peek(dut, TX_LEVEL) == 0


@cocotb.test()
async def tx_fifo_and_interrupts(dut):
    await start(dut)
    # A nonzero prescaler and disabled transmitter prevent FIFO removal.
    await apb_write(dut, PR, 3)
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, TX_THRESHOLD, 3)
    await wait_cycles(dut, 5)
    raw = await apb_read(dut, RIS)
    assert raw & 1
    assert raw & 4

    for mask in [0, 1, 4, 5, 0x200, 0x3FF]:
        await apb_write(dut, IM, mask)
        raw = await apb_read(dut, RIS)
        masked = await apb_read(dut, MIS)
        assert masked == (raw & mask)
        assert int(dut.IRQ.value) == int(masked != 0)

    # Clear TXB after removing its condition; TXE reasserts while empty.
    await apb_write(dut, TX_THRESHOLD, 0)
    await apb_write(dut, IC, 5)
    await wait_cycles(dut, 5)
    raw = await apb_read(dut, RIS)
    assert raw & 1
    assert not (raw & 4)

    for index in range(16):
        await apb_write(dut, TXDATA, 0x100 | index)
        assert await apb_read(dut, TX_LEVEL) == ((index + 1) & 15)
    assert int(dut.tx.value) == 0, "TX must enter start even with TXEN clear"

    # Full reports zero, and additional writes do not alter that level.
    for index in range(3):
        await apb_write(dut, TXDATA, 0x55 + index)
        assert await apb_read(dut, TX_LEVEL) == 0

    await apb_write(dut, TX_FLUSH, 1)
    await wait_cycles(dut, 4)
    assert await apb_read(dut, TX_FLUSH) == 0
    assert await apb_read(dut, TX_LEVEL) == 0
    await apb_write(dut, TXDATA, 0x1AB)
    assert await apb_read(dut, TX_LEVEL) == 1
    await apb_write(dut, TX_FLUSH, 1)
    await wait_cycles(dut, 4)
    assert await apb_read(dut, TX_LEVEL) == 0


@cocotb.test()
async def transmitter_formats(dut):
    await start(dut)
    await apb_write(dut, PR, 3)
    await apb_write(dut, CTRL, 3)

    cases = [
        (5, 0, 1, 0x15),
        (6, 1, 1, 0x2B),
        (7, 2, 2, 0x53),
        (8, 4, 1, 0xA6),
        (8, 5, 2, 0x39),
        (9, 1, 1, 0x155),
        (9, 2, 2, 0x1C3),
        (8, 3, 1, 0x96),
        (8, 6, 1, 0x69),
        (8, 7, 1, 0xC5),
    ]
    for width, mode, stops, word in cases:
        config = (63 << 8) | width | (mode << 5)
        if stops == 2:
            config |= 1 << 4
        await apb_write(dut, CFG, config)
        await apb_write(dut, TXDATA, word)
        await check_tx_frame(dut, word, width, mode, stops)


@cocotb.test()
async def receiver_formats_and_errors(dut):
    await start(dut)
    await apb_write(dut, PR, 3)
    await apb_write(dut, CTRL, 5)
    await wait_cycles(dut, 20)

    # Each tuple includes the expected match, parity-error and frame-error
    # indications. Unlisted parity modes still consume a parity bit.
    cases = [
        (5, 0, 1, 0x15, False, 1, True, False, False),
        (6, 1, 1, 0x2B, False, 1, False, False, False),
        (7, 2, 2, 0x53, True, 1, True, True, False),
        (8, 4, 1, 0xA6, True, 1, False, True, False),
        (8, 5, 2, 0x39, False, 0, True, False, True),
        (9, 1, 1, 0x155, False, 1, True, False, False),
        (9, 2, 2, 0x1C3, True, 0, False, True, True),
        (8, 3, 1, 0x96, True, 1, True, False, False),
        (8, 6, 1, 0x69, True, 1, False, False, False),
        (8, 7, 1, 0xC5, True, 1, True, False, False),
    ]
    for width, mode, stops, word, badp, stop, match, pre, fe in cases:
        config = (63 << 8) | width | (mode << 5)
        if stops == 2:
            config |= 1 << 4
        await apb_write(dut, CFG, config)
        await apb_write(dut, MATCH, word if match else (word ^ 1))
        await apb_write(dut, IC, (1 << 5) | (1 << 6) | (1 << 7))
        await wait_cycles(dut, 4)
        await send_frame(dut, word, width, mode, stops, badp, stop)
        assert await apb_read(dut, RX_LEVEL) == 1, (width, mode, word)
        raw = await apb_read(dut, RIS)
        assert bool(raw & (1 << 5)) == match, (raw, "match", word)
        assert bool(raw & (1 << 6)) == fe, (raw, "frame", word)
        assert bool(raw & (1 << 7)) == pre, (raw, "parity", word)
        assert await apb_read(dut, RXDATA) == word, (width, mode, word)
        assert await apb_read(dut, RX_LEVEL) == 0


@cocotb.test()
async def receive_fifo_full_overrun_and_flush(dut):
    await start(dut)
    await apb_write(dut, PR, 3)
    await apb_write(dut, CTRL, 5)
    await apb_write(dut, RX_THRESHOLD, 3)
    await apb_write(dut, IC, 0x3FF)
    await wait_cycles(dut, 20)

    words = [(index * 37 + 11) & 255 for index in range(16)]
    for index, word in enumerate(words):
        await send_frame(dut, word)
        assert await apb_read(dut, RX_LEVEL) == ((index + 1) & 15)

    raw = await apb_read(dut, RIS)
    assert raw & (1 << 1), "RX full interrupt"
    assert raw & (1 << 3), "RX above threshold interrupt"

    await send_frame(dut, 0xE7)
    assert await apb_read(dut, RX_LEVEL) == 0
    raw = await apb_read(dut, RIS)
    assert raw & (1 << 8), "RX overrun interrupt"

    for index, word in enumerate(words):
        assert await apb_read(dut, RXDATA) == word, index
        assert await apb_read(dut, RX_LEVEL) == 15 - index

    # Clear sticky conditions after the FIFO is empty.
    await apb_write(dut, IC, (1 << 1) | (1 << 3) | (1 << 8))
    await wait_cycles(dut, 5)
    raw = await apb_read(dut, RIS)
    assert not (raw & ((1 << 1) | (1 << 3) | (1 << 8)))

    for word in [0x31, 0x72, 0xB4]:
        await send_frame(dut, word)
    assert await apb_read(dut, RX_LEVEL) == 3
    await apb_write(dut, RX_FLUSH, 1)
    await wait_cycles(dut, 4)
    assert await apb_read(dut, RX_FLUSH) == 0
    assert await apb_read(dut, RX_LEVEL) == 0
    await send_frame(dut, 0xD2)
    assert await apb_read(dut, RX_LEVEL) == 1
    assert await apb_read(dut, RXDATA) == 0xD2


@cocotb.test()
async def loopback_and_gate_register(dut):
    await start(dut)
    await apb_write(dut, PR, 3)
    await apb_write(dut, CFG, 0x3F08)
    await apb_write(dut, GCLK, 1)
    await apb_write(dut, CTRL, 0x0F)
    words = [0x00, 0xA5, 0xFF, 0x3C, 0x81]
    for word in words:
        await apb_write(dut, TXDATA, word)
    await wait_cycles(dut, 2400)
    assert await apb_read(dut, TX_LEVEL) == 0
    assert await apb_read(dut, RX_LEVEL) == len(words)
    for word in words:
        assert await apb_read(dut, RXDATA) == word
    assert await apb_read(dut, RX_LEVEL) == 0


@cocotb.test()
async def timeout_ticks_when_disabled(dut):
    await start(dut)
    # PR=0 and EN=0 leave the counter at PR, so ticks still occur.
    await apb_write(dut, CFG, (5 << 8) | 8)
    await wait_cycles(dut, 100)
    assert (await apb_read(dut, RIS)) & (1 << 9)

    # Move the comparison away from the current count, then clear the sticky
    # interrupt and allow enough ticks to reach the new timeout.
    await apb_write(dut, CFG, (63 << 8) | 8)
    await apb_write(dut, IC, 1 << 9)
    await wait_cycles(dut, 5)
    assert not ((await apb_read(dut, RIS)) & (1 << 9))
    await wait_cycles(dut, 550)
    assert (await apb_read(dut, RIS)) & (1 << 9)
