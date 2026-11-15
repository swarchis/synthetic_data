import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


CLK_NS = 10


async def start(dut, rx=1):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = rx
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, addr, value):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = value
    await RisingEdge(dut.PCLK)
    await ReadOnly()


async def read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def check_read(dut, addr, expected):
    actual = await read(dut, addr)
    assert actual == expected, (
        "address %08x: got %08x expected %08x" % (addr, actual, expected)
    )


async def wait_edges(dut, count):
    await ClockCycles(dut.PCLK, count)
    await ReadOnly()


async def wait_irq_bit(dut, base, bit, limit=100):
    for _ in range(limit):
        await ClockCycles(dut.PCLK, 50)
        value = await read(dut, base + 0x20)
        if value & (1 << bit):
            return value
    assert False, "interrupt bit %d did not set" % bit


async def set_frame(dut, base, ident, dlc, data0, data1):
    await write(dut, base + 0x30, ident)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3C, data1)


def expected_frame(ident, dlc, data0, data1):
    ide = (ident >> 30) & 1
    rtr = (ident >> 29) & 1
    rxid = ident & 0x7FFFFFFF
    if not ide:
        rxid &= ~0x3FFFF
    n = 0 if rtr else min(dlc, 8)
    data = data0 | (data1 << 32)
    if n == 0:
        data = 0
    elif n < 8:
        data &= (1 << (8 * n)) - 1
    return (rxid, dlc, data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF)


async def check_fifo_head(dut, base, frame, count):
    status = await read(dut, base + 0x08)
    assert ((status >> 12) & 7) == count, "wrong FIFO count"
    await check_read(dut, base + 0x40, frame[0])
    await check_read(dut, base + 0x44, frame[1])
    await check_read(dut, base + 0x48, frame[2])
    await check_read(dut, base + 0x4C, frame[3])


@cocotb.test()
async def registers_and_apb(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    reset_values = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0C: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4C: 0,
    }
    for base in (0, 0x100):
        for offset in reset_values:
            await check_read(dut, base + offset, reset_values[offset])
    await check_read(dut, 0x200, 0x43414E02)
    await check_read(dut, 0x204, 0)
    for addr in (0x50, 0xFC, 0x150, 0x208, 0x2FC, 0x300, 0xFF00):
        await check_read(dut, addr, 0)
        await write(dut, addr, 0xFFFFFFFF)
        await check_read(dut, addr, 0)

    masks = {
        0x0C: 0x37FFF, 0x24: 0x3FF,
        0x28: 0xFFFFFFFF, 0x2C: 0xFFFFFFFF,
        0x30: 0x7FFFFFFF, 0x34: 0xF,
        0x38: 0xFFFFFFFF, 0x3C: 0xFFFFFFFF,
    }
    rng = Random(7129)
    for base in (0, 0x100):
        for offset in masks:
            for value in (0xFFFFFFFF, 0, rng.getrandbits(32)):
                alias = 0xA5C00000 | base | offset | 3
                await write(dut, alias, value)
                await check_read(dut, base + offset, value & masks[offset])
        for offset in (0x08, 0x14, 0x18, 0x1C, 0x40, 0x44, 0x48, 0x4C):
            await write(dut, base + offset, 0xFFFFFFFF)
            await check_read(dut, base + offset, 0)

    await check_read(dut, 0x12340203, 0x43414E02)

    # None of these incomplete or non-write APB cycles may change ACODE.
    await write(dut, 0x28, 0x12345678)
    for sel, enable, wr in ((0, 1, 1), (1, 0, 1), (1, 1, 0), (0, 0, 1)):
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = wr
        dut.PADDR.value = 0x28
        dut.PWDATA.value = 0xDEADBEEF
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        await check_read(dut, 0x28, 0x12345678)

    await write(dut, 0x00, 7)
    await check_read(dut, 0x00, 7)
    await write(dut, 0x00, 0)
    await check_read(dut, 0x00, 0)  # AUDIT: spec 364
    await write(dut, 0x00, 0)
    await check_read(dut, 0x00, 0)  # AUDIT: spec 364
    old_btr = await read(dut, 0x0C)
    await write(dut, 0x0C, 0)
    await check_read(dut, 0x0C, old_btr)
    await write(dut, 0x10, 0xFF01FF)
    await check_read(dut, 0x10, 0)
    await write(dut, 0x00, 1)
    await check_read(dut, 0x00, 1)  # AUDIT: spec 364
    await write(dut, 0x00, 1)
    await check_read(dut, 0x00, 1)


@cocotb.test()
async def error_status_interrupts(dut):
    await start(dut)
    await write(dut, 0x24, 0x3C0)
    await write(dut, 0x124, 0x3C0)

    # The first edge after a counter write detects the status transition.
    await write(dut, 0x10, 95)
    await check_read(dut, 0x08, 0)
    await check_read(dut, 0x20, 0)
    await write(dut, 0x10, 96)
    await check_read(dut, 0x08, 0x10)
    await check_read(dut, 0x20, 0x40)
    await check_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1

    await write(dut, 0x20, 0x40)
    await check_read(dut, 0x20, 0)
    await write(dut, 0x10, 128)
    await wait_edges(dut, 1)
    await check_read(dut, 0x08, 0x30)
    await check_read(dut, 0x20, 0x80)
    await write(dut, 0x10, 256)
    await wait_edges(dut, 1)
    await check_read(dut, 0x08, 0x50)
    await check_read(dut, 0x20, 0x180)

    await write(dut, 0x110, (128 << 16) | 4)
    await wait_edges(dut, 1)
    await check_read(dut, 0x108, 0x30)
    await check_read(dut, 0x120, 0xC0)
    await check_read(dut, 0x204, 3)
    await write(dut, 0x24, 0)
    await check_read(dut, 0x204, 2)
    await write(dut, 0x124, 0)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x10, 0xFFFFFFFF)
    await check_read(dut, 0x10, 0xFF01FF)
    await check_read(dut, 0x08, 0x50)
    await write(dut, 0x10, 0)
    await wait_edges(dut, 1)
    await check_read(dut, 0x08, 0)
    await check_read(dut, 0x20, 0x1C0)
    await write(dut, 0x20, 0xFFFFFFFF)
    await check_read(dut, 0x20, 0)

    # A W1C write coincident with the delayed status-change event loses to set.
    await write(dut, 0x10, 96)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x20
    dut.PWDATA.value = 0x40
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    await check_read(dut, 0x20, 0x40)
    await write(dut, 0x20, 0)
    await check_read(dut, 0x20, 0x40)
    await write(dut, 0x20, 0x40)
    await check_read(dut, 0x20, 0)


@cocotb.test()
async def integration_timing_and_recovery(dut):
    await start(dut)
    # Default BTR: Q=2, TSEG1=5, TSEG2=3.
    # Sample points occur at L+12, L+30, ..., L+192.
    await write(dut, 0x00, 0)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = 0x08
    for edge in range(1, 194):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        status = int(dut.PRDATA.value)
        state = (status >> 8) & 15
        expected = 1 if edge < 192 else 2
        assert state == expected, "integration state at edge %d" % edge
        if edge != 193:
            await FallingEdge(dut.PCLK)
    await check_read(dut, 0x1C, 0)

    # Recovery with minimum bit timing: Q=1, TSEG1=2, TSEG2=2.
    await write(dut, 0x00, 1)
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, (77 << 16) | 256)
    await write(dut, 0x00, 0)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = 0x1C

    # First sample at L+3; the eleventh is at L+53.
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    await wait_edges(dut, 2)
    assert int(dut.PRDATA.value) == 1
    await wait_edges(dut, 49)
    assert int(dut.PRDATA.value) == 10
    await wait_edges(dut, 1)
    assert int(dut.PRDATA.value) == 0x100
    # Sample number 1408 completes 128 runs of 11.
    await wait_edges(dut, 6984)
    assert int(dut.PRDATA.value) == 0x7F0A
    await wait_edges(dut, 1)
    assert int(dut.PRDATA.value) == 0
    await check_read(dut, 0x10, 0)
    status = await read(dut, 0x08)
    assert ((status >> 8) & 15) == 2
    assert (status & 0x70) == 0


@cocotb.test()
async def commands_and_buffer_lock(dut):
    await start(dut, rx=0)
    await set_frame(dut, 0, 0x12345678, 9, 0xAABBCCDD, 0x11223344)
    await write(dut, 0x04, 1)
    await check_read(dut, 0x08, 0)

    await write(dut, 0x00, 0)
    # Both command bits on an idle request set TXREQ but not ABORTP.
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert (status & 7) == 1
    await set_frame(dut, 0, 0x77777777, 2, 0, 0)
    await check_read(dut, 0x30, 0x12345678)
    await check_read(dut, 0x34, 9)
    await check_read(dut, 0x38, 0xAABBCCDD)
    await check_read(dut, 0x3C, 0x11223344)

    await write(dut, 0x04, 2)
    # Observe the cycle immediately after the ABORT command.
    status = await read(dut, 0x08)
    assert (status & 7) == 5
    await wait_edges(dut, 1)
    status = await read(dut, 0x08)
    assert (status & 7) == 0
    await check_read(dut, 0x20, 4)
    await write(dut, 0x30, 0x76543210)
    await check_read(dut, 0x30, 0x76543210)
    await write(dut, 0x04, 4)
    await check_read(dut, 0x40, 0)

    # Listen-only ignores transmit requests.
    await write(dut, 0x00, 1)
    await write(dut, 0x00, 3)
    await write(dut, 0x00, 2)
    await write(dut, 0x04, 1)
    status = await read(dut, 0x08)
    assert (status & 1) == 0
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    # A dominant external bus cannot disturb loopback.
    await start(dut, rx=0)
    await write(dut, 0x2C, 0xFFFFFFFF)
    await write(dut, 0x24, 0x00B)
    await write(dut, 0x00, 5)
    await write(dut, 0x00, 4)

    frames = [
        (0x155 << 18, 3, 0x44332211, 0x88776655),
        (0x40000000 | 0x1234567, 8, 0x01234567, 0x89ABCDEF),
        (0x20000000 | (0x321 << 18), 7, 0xFFFFFFFF, 0xFFFFFFFF),
        (0x40000000 | 0x1ABCDEF0, 12, 0xA5C33C5A, 0x10293847),
        (0x40000000 | 0x20000000 | 0x3456789, 15, 0xDEADBEEF, 0xABCDEF01),
    ]
    expected = []
    for index, frame in enumerate(frames):
        await write(dut, 0x20, 0x3FF)
        await set_frame(dut, 0, frame[0], frame[1], frame[2], frame[3])
        await write(dut, 0x04, 1)
        flags = await wait_irq_bit(dut, 0, 1)
        assert (flags & 0x3F4) == 0, "unexpected loopback interrupt"
        if index < 4:
            assert flags & 1
            expected.append(expected_frame(frame[0], frame[1], frame[2], frame[3]))
        else:
            assert (flags & 9) == 8
        assert int(dut.can0_tx_o.value) == 1
        await check_fifo_head(dut, 0, expected[0], min(index + 1, 4))
        assert ((await read(dut, 0x08)) & 1) == 0
        await check_read(dut, 0x10, 0)

    await check_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1
    # Entering reset mode preserves FIFO contents and interrupt state.
    await write(dut, 0x00, 1)
    await check_fifo_head(dut, 0, expected[0], 4)
    for index in range(4):
        await check_fifo_head(dut, 0, expected[index], 4 - index)
        await write(dut, 0x04, 4)
    await check_fifo_head(dut, 0, (0, 0, 0, 0), 0)
    await write(dut, 0x04, 4)
    await check_fifo_head(dut, 0, (0, 0, 0, 0), 0)
    await write(dut, 0x20, 0x3FF)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0

    # Exact acceptance code rejects a different identifier.
    await write(dut, 0x28, 0x155 << 18)
    await write(dut, 0x2C, 0)
    await write(dut, 0x00, 4)
    rejected = (0x156 << 18, 1, 0x12345678, 0)
    await set_frame(dut, 0, rejected[0], rejected[1], rejected[2], rejected[3])
    await write(dut, 0x04, 1)
    flags = await wait_irq_bit(dut, 0, 1)
    assert (flags & 1) == 0
    await check_fifo_head(dut, 0, (0, 0, 0, 0), 0)

    await write(dut, 0x20, 0x3FF)
    accepted = (0x155 << 18, 1, 0x12345678, 0)
    await set_frame(dut, 0, accepted[0], accepted[1], accepted[2], accepted[3])
    await write(dut, 0x04, 1)
    flags = await wait_irq_bit(dut, 0, 1)
    assert flags & 1
    await check_fifo_head(dut, 0, expected_frame(*accepted), 1)


@cocotb.test()
async def normal_two_channel_transfer(dut):
    await start(dut)
    await write(dut, 0x12C, 0xFFFFFFFF)
    await write(dut, 0x00, 0)
    await write(dut, 0x100, 0)
    await wait_edges(dut, 250)

    frames = [
        (0x52A << 18, 5, 0x10203040, 0x55667788),
        (0x40000000 | 0x1C13579B, 2, 0x89ABCDEF, 0x76543210),
        (0x20000000 | (0x71 << 18), 8, 0x11111111, 0x22222222),
    ]
    for frame in frames:
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x120, 0x3FF)
        await set_frame(dut, 0, frame[0], frame[1], frame[2], frame[3])
        await write(dut, 0x04, 1)
        flags = await wait_irq_bit(dut, 0, 1)
        assert (flags & 0x3F4) == 0
        receiver_flags = await read(dut, 0x120)
        assert (receiver_flags & 1) != 0
        assert (receiver_flags & 0x3F8) == 0
        await check_fifo_head(dut, 0x100, expected_frame(*frame), 1)
        await check_read(dut, 0x10, 0)
        await check_read(dut, 0x110, 0)
        await write(dut, 0x104, 4)
        await check_fifo_head(dut, 0x100, (0, 0, 0, 0), 0)
