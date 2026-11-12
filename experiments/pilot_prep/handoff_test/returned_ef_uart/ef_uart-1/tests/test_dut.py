import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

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
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PWRITE.value = 0
    dut.PWDATA.value = 0
    dut.PADDR.value = 0
    dut.PENABLE.value = 0
    dut.PSEL.value = 0
    dut.rx.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await ClockCycles(dut.PCLK, 4)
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
    await Timer(1, unit="ns")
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
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def clear_interrupts(dut, bits=0x3FF):
    await apb_write(dut, IC, bits)
    await wait_cycles(dut, 3)


def parity_bit(word, width, mode):
    value = 0
    for bit in range(width):
        value ^= (word >> bit) & 1
    if mode == 1:
        return value ^ 1
    if mode == 2:
        return value
    if mode == 5:
        return 1
    return 0


async def serial_segment(dut, value, cycles):
    dut.rx.value = value
    await ClockCycles(dut.PCLK, cycles)
    await FallingEdge(dut.PCLK)


async def receive_frame(dut, word, width, mode, stop2=False,
                        bad_parity=False, first_stop=1, last_stop=1,
                        bit_cycles=64):
    await FallingEdge(dut.PCLK)
    await serial_segment(dut, 0, bit_cycles)
    for bit in range(width):
        await serial_segment(dut, (word >> bit) & 1, bit_cycles)
    if mode:
        p = parity_bit(word, width, mode)
        if bad_parity:
            p ^= 1
        await serial_segment(dut, p, bit_cycles)
    if stop2:
        await serial_segment(dut, first_stop, bit_cycles)
    await serial_segment(dut, last_stop, bit_cycles)
    dut.rx.value = 1
    await wait_cycles(dut, bit_cycles)


async def wait_tx_low(dut, limit=100):
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        if int(dut.tx.value) == 0:
            return
    assert False, "TX did not start"


async def sample_tx_after(dut, cycles):
    await ClockCycles(dut.PCLK, cycles)
    await FallingEdge(dut.PCLK)
    await Timer(1, unit="ns")
    return int(dut.tx.value)


@cocotb.test()
async def registers_and_apb(dut):
    await start(dut)
    defaults = {
        PR: 0, CTRL: 0, CFG: 0x3F08, MATCH: 0,
        RX_LEVEL: 0, RX_THRESHOLD: 0, RX_FLUSH: 0,
        TX_LEVEL: 0, TX_THRESHOLD: 0, TX_FLUSH: 0,
        IM: 0, MIS: 0, GCLK: 0,
    }
    for addr, expected in defaults.items():
        assert await peek(dut, addr) == expected, hex(addr)

    for addr in (TXDATA, IC, 0x0014, 0x0018, 0x0020, 0xFE0C,
                 0xFF14, 0x1234):
        assert await peek(dut, addr) == 0xDEADBEEF, hex(addr)

    rng = random.Random(9127)
    widths = {
        PR: 16, CTRL: 5, CFG: 14, MATCH: 9,
        RX_THRESHOLD: 4, TX_THRESHOLD: 4, IM: 10, GCLK: 1,
    }
    for addr, width in widths.items():
        for data in (0xFFFFFFFF, 0, rng.getrandbits(32)):
            await apb_write(dut, addr, data)
            expected = data & ((1 << width) - 1)
            assert await peek(dut, addr) == expected, hex(addr)
            assert await peek(dut, addr | 0xA5B60000) == expected

    # Setup without an access, and an access without PSEL, do not write.
    await apb_write(dut, PR, 0x2468)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = PR
    dut.PWDATA.value = 0x1357
    dut.PWRITE.value = 1
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await wait_cycles(dut, 3)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await wait_cycles(dut, 3)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await peek(dut, PR) == 0x2468

    await apb_write(dut, 0xBEEF0008, 0x12345678)
    assert await peek(dut, PR) == 0x5678
    await apb_write(dut, 0x4321, 0xFFFFFFFF)
    assert await peek(dut, 0x4321) == 0xDEADBEEF

    # Restore valid UART configuration before exercising read-only registers.
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, CFG, 0x3F08)
    await apb_write(dut, RX_LEVEL, 15)
    await apb_write(dut, TX_LEVEL, 15)
    assert await peek(dut, RX_LEVEL) == 0
    assert await peek(dut, TX_LEVEL) == 0


@cocotb.test()
async def tx_fifo_flush_and_interrupts(dut):
    await start(dut)
    await apb_write(dut, PR, 7)
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, TX_THRESHOLD, 3)
    await wait_cycles(dut, 5)
    assert (await peek(dut, RIS) & 0x5) == 0x5

    await apb_write(dut, IM, 0x5)
    assert (await peek(dut, MIS) & 0x5) == 0x5
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, IM, 0)
    assert await peek(dut, MIS) == 0
    assert int(dut.IRQ.value) == 0

    for n in range(16):
        await apb_write(dut, TXDATA, 0x100 + n)
        expected = (n + 1) & 15
        assert await peek(dut, TX_LEVEL) == expected
    # TXEN=0 does not keep the transmitter in idle.
    assert int(dut.tx.value) == 0

    await apb_write(dut, TXDATA, 0x1FF)
    assert await peek(dut, TX_LEVEL) == 0
    await clear_interrupts(dut, 0x5)
    assert (await peek(dut, RIS) & 0x5) == 0

    # The flush register is set on the write edge; the FIFO is flushed on
    # the following edge, and the flush register then returns to zero.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = TX_FLUSH
    dut.PWDATA.value = 1
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = TX_FLUSH
    await RisingEdge(dut.PCLK)
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert await peek(dut, TX_LEVEL) == 0
    await wait_cycles(dut, 4)
    assert (await peek(dut, RIS) & 0x5) == 0x5


@cocotb.test()
async def transmitter_frames(dut):
    await start(dut)
    await apb_write(dut, PR, 3)
    await apb_write(dut, CTRL, 3)
    cases = [
        (5, 0, False, 0x15),
        (6, 1, False, 0x2D),
        (7, 2, True, 0x53),
        (8, 4, False, 0xA6),
        (8, 5, True, 0x39),
        (9, 0, False, 0x1A5),
        (9, 1, True, 0x12B),
        (8, 3, False, 0xC3),
        (7, 6, False, 0x69),
        (6, 7, True, 0x26),
    ]
    for width, mode, stop2, word in cases:
        cfg = (63 << 8) | width | (int(stop2) << 4) | (mode << 5)
        await apb_write(dut, CFG, cfg)
        await wait_cycles(dut, 20)
        assert int(dut.tx.value) == 1
        await apb_write(dut, TXDATA, word)
        await wait_tx_low(dut)

        # The start occupies nine ticks. Sample at the centers of data bits.
        assert await sample_tx_after(dut, 13 * 4) == (word & 1)
        for bit in range(1, width):
            assert await sample_tx_after(dut, 8 * 4) == ((word >> bit) & 1), (
                width, mode, word, bit
            )
        if mode:
            assert await sample_tx_after(dut, 8 * 4) == parity_bit(word, width, mode)
        assert await sample_tx_after(dut, 8 * 4) == 1
        if stop2:
            assert await sample_tx_after(dut, 8 * 4) == 1
        await wait_cycles(dut, 50)
        assert int(dut.tx.value) == 1
        assert await peek(dut, TX_LEVEL) == 0


@cocotb.test()
async def receiver_formats_and_errors(dut):
    await start(dut)
    await apb_write(dut, PR, 7)
    await apb_write(dut, CTRL, 5)
    await wait_cycles(dut, 30)

    cases = [
        (5, 0, False, 0x15, False, 1, 1, True),
        (6, 1, False, 0x2D, False, 1, 1, False),
        (7, 2, False, 0x53, True, 1, 1, True),
        (8, 4, True, 0xA6, False, 0, 1, False),
        (8, 5, True, 0x39, True, 1, 0, True),
        (9, 1, True, 0x1A5, False, 1, 1, True),
        (9, 2, False, 0x12B, False, 1, 0, False),
        (8, 3, False, 0xC3, True, 1, 1, False),
        (7, 6, False, 0x69, True, 1, 1, False),
        (6, 7, True, 0x26, True, 1, 1, True),
    ]
    for width, mode, stop2, word, badp, stop1, stoplast, matching in cases:
        cfg = (63 << 8) | width | (int(stop2) << 4) | (mode << 5)
        await apb_write(dut, CFG, cfg)
        await apb_write(dut, MATCH, word if matching else (word ^ 1))
        await clear_interrupts(dut)
        await receive_frame(dut, word, width, mode, stop2, badp, stop1, stoplast)

        assert await peek(dut, RX_LEVEL) == 1
        status = await peek(dut, RIS)
        expected_match = int(matching)
        expected_frame = int(stop2 and stop1 == 0)
        expected_parity = int(badp and mode in (1, 2, 4, 5))
        assert ((status >> 5) & 1) == expected_match, (width, mode, status)
        assert ((status >> 6) & 1) == expected_frame, (width, mode, status)
        assert ((status >> 7) & 1) == expected_parity, (width, mode, status)
        assert await apb_read(dut, RXDATA) == word
        assert await peek(dut, RX_LEVEL) == 0


@cocotb.test()
async def rx_fifo_full_and_overrun(dut):
    await start(dut)
    await apb_write(dut, PR, 7)
    await apb_write(dut, CFG, (63 << 8) | 8)
    await apb_write(dut, RX_THRESHOLD, 5)
    await apb_write(dut, CTRL, 5)
    await clear_interrupts(dut)
    words = [(n * 37 + 11) & 255 for n in range(17)]
    for n, word in enumerate(words):
        await receive_frame(dut, word, 8, 0)
        assert await peek(dut, RX_LEVEL) == ((n + 1) & 15) if n < 16 else (
            await peek(dut, RX_LEVEL) == 0
        )
    status = await peek(dut, RIS)
    assert status & (1 << 1)
    assert status & (1 << 3)
    assert status & (1 << 8)

    await apb_write(dut, IM, (1 << 1) | (1 << 8))
    assert (await peek(dut, MIS) & ((1 << 1) | (1 << 8))) == (
        (1 << 1) | (1 << 8)
    )
    assert int(dut.IRQ.value) == 1
    for n in range(16):
        assert await apb_read(dut, RXDATA) == words[n], n
        assert await peek(dut, RX_LEVEL) == 15 - n
    await clear_interrupts(dut, (1 << 1) | (1 << 3) | (1 << 8))
    assert (await peek(dut, RIS) & ((1 << 1) | (1 << 3) | (1 << 8))) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def loopback_filter_and_timeout(dut):
    await start(dut)
    await apb_write(dut, PR, 7)
    await apb_write(dut, CFG, (63 << 8) | 8)
    await apb_write(dut, CTRL, 15)
    for word in (0xA5, 0x3C, 0x81):
        await apb_write(dut, TXDATA, word)
        await wait_cycles(dut, 900)
        assert await peek(dut, RX_LEVEL) == 1
        assert await apb_read(dut, RXDATA) == word

    # The gate-enable register is stored, but does not gate the clock.
    await apb_write(dut, GCLK, 1)
    await apb_write(dut, TXDATA, 0x5A)
    await wait_cycles(dut, 900)
    assert await apb_read(dut, RXDATA) == 0x5A

    # Use the external input through the glitch filter after it has settled.
    await apb_write(dut, CTRL, 21)
    await wait_cycles(dut, 100)
    await receive_frame(dut, 0x96, 8, 0)
    assert await peek(dut, RX_LEVEL) == 1
    assert await apb_read(dut, RXDATA) == 0x96

    # PR=0 produces ticks even with EN=0. Timeout runs without RXEN.
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, PR, 0)
    await apb_write(dut, CFG, (2 << 8) | 8)
    await clear_interrupts(dut, 1 << 9)
    await wait_cycles(dut, 700)
    assert (await peek(dut, RIS) & (1 << 9)) != 0
    await clear_interrupts(dut, 1 << 9)
    await wait_cycles(dut, 700)
    assert (await peek(dut, RIS) & (1 << 9)) != 0
