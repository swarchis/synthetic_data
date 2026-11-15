import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


CLK_NS = 10
BTR_FAST = 0x1241


async def start(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def check_read(dut, addr, expected):
    value = await read(dut, addr)
    assert value == expected, (
        "address %08x: got %08x expected %08x" % (addr, value, expected)
    )


async def wait_request_clear(dut, base, limit=250):
    for unused in range(limit):
        status = await read(dut, base + 0x08)
        if not (status & 1):
            return
        await ClockCycles(dut.PCLK, 25)
    assert False, "transmit request did not complete"


async def wait_irq_bit(dut, base, bit, limit=250):
    for unused in range(limit):
        value = await read(dut, base + 0x20)
        if value & bit:
            return
        await ClockCycles(dut.PCLK, 20)
    assert False, "interrupt status bit did not set"


async def load_frame(dut, base, ident, dlc, data0, data1):
    await write(dut, base + 0x30, ident)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3C, data1)


def expected_frame(ident, dlc, data0, data1):
    if ident & (1 << 30):
        rxid = ident & 0x7FFFFFFF
    else:
        rxid = ident & ((0x7FF << 18) | (1 << 29))
    count = 0 if ident & (1 << 29) else min(dlc, 8)
    data = data0 | (data1 << 32)
    if count == 0:
        data = 0
    elif count < 8:
        data &= (1 << (8 * count)) - 1
    return rxid, dlc, data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF


async def check_fifo_head(dut, base, frame):
    for offset, value in zip((0x40, 0x44, 0x48, 0x4C), frame):
        await check_read(dut, base + offset, value)


async def send_frame(dut, base, frame):
    ident, dlc, data0, data1 = frame
    await load_frame(dut, base, ident, dlc, data0, data1)
    await write(dut, base + 0x04, 1)
    await wait_request_clear(dut, base)


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)

    defaults = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0C: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4C: 0,
    }
    for base in (0, 0x100):
        for offset, value in defaults.items():
            await check_read(dut, base + offset, value)
    await check_read(dut, 0x200, 0x43414E02)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    # APB selection is combinational, including ignored address bits.
    await check_read(dut, 0xABCD0203, 0x43414E02)
    for addr in (0x50, 0xFC, 0x150, 0x208, 0x300, 0xFFFF0300):
        await check_read(dut, addr, 0)
        await write(dut, addr, 0xFFFFFFFF)
        await check_read(dut, addr, 0)

    # None of these incomplete write combinations is an access.
    for sel, enable, wr in ((0, 0, 1), (0, 1, 1), (1, 0, 1),
                            (1, 1, 0)):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = 0x28
        dut.PWDATA.value = 0xDEADBEEF
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = wr
        await RisingEdge(dut.PCLK)
        await ReadOnly()
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await check_read(dut, 0x28, 0)

    rng = Random(4821)
    masks = {
        0x0C: 0x00037FFF, 0x10: 0x00FF01FF,
        0x24: 0x3FF, 0x28: 0xFFFFFFFF, 0x2C: 0xFFFFFFFF,
        0x30: 0x7FFFFFFF, 0x34: 0xF,
        0x38: 0xFFFFFFFF, 0x3C: 0xFFFFFFFF,
    }
    for base in (0, 0x100):
        for offset, mask in masks.items():
            value = rng.getrandbits(32)
            await write(dut, 0xA55A0000 | base | offset | 3, value)
            await check_read(dut, base + offset, value & mask)
        # Read-only registers cannot be written.
        for offset in (0x08, 0x14, 0x18, 0x1C, 0x40, 0x44, 0x48, 0x4C):
            before = await read(dut, base + offset)
            await write(dut, base + offset, 0xFFFFFFFF)
            await check_read(dut, base + offset, before)

    # RESET mode ignores TXREQ and an abort with no request.
    await write(dut, 0x04, 3)
    await check_read(dut, 0x08, (await read(dut, 0x08)) & ~7)

    # Status threshold transitions and delayed change interrupts.
    await write(dut, 0x10, 0)
    await write(dut, 0x110, 0)
    await ClockCycles(dut.PCLK, 3)
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x120, 0x3FF)
    await write(dut, 0x24, 0x1C0)
    await write(dut, 0x124, 0x1C0)

    previous = 0
    for tec, rec in ((95, 0), (96, 0), (127, 0), (128, 0),
                     (255, 0), (256, 0), (511, 255),
                     (0, 128), (0, 96), (0, 95), (0, 0)):
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x10, tec | (rec << 16))
        await ClockCycles(dut.PCLK, 3)
        flags = (int(tec >= 96 or rec >= 96) << 4)
        flags |= (int((tec >= 128 or rec >= 128) and tec < 256) << 5)
        flags |= int(tec >= 256) << 6
        status = await read(dut, 0x08)
        assert status == flags
        changed = ((previous ^ flags) << 2) & 0x1C0
        await check_read(dut, 0x20, changed)
        await check_read(dut, 0x204, 1 if changed else 0)
        assert int(dut.IRQ.value) == int(changed != 0)
        previous = flags

    # Per-channel interrupt aggregation and W1C.
    await write(dut, 0x110, 96)
    await ClockCycles(dut.PCLK, 3)
    await check_read(dut, 0x120, 0x40)
    await check_read(dut, 0x204, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x120, 0)
    await check_read(dut, 0x120, 0x40)
    await write(dut, 0x124, 0)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x120, 0x40)
    await check_read(dut, 0x120, 0)

    # MODE mode bits can be programmed only while previously in reset.
    await write(dut, 0x00, 7)
    await check_read(dut, 0x00, 7)
    await write(dut, 0x00, 4)
    await check_read(dut, 0x00, 4)  # AUDIT: spec 364
    btr = await read(dut, 0x0C)
    err = await read(dut, 0x10)
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0xFFFFFFFF)
    await check_read(dut, 0x0C, btr)
    await check_read(dut, 0x10, err)
    await write(dut, 0x00, 1)
    await check_read(dut, 0x00, 5)  # AUDIT: spec 364 (RESET=0 before: only RESET loads)
    await write(dut, 0x00, 1)
    await check_read(dut, 0x00, 1)

    # External reset clears retained registers and interrupt state.
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    for base in (0, 0x100):
        for offset, value in defaults.items():
            await check_read(dut, base + offset, value)


@cocotb.test()
async def integration_and_bus_off_recovery_timing(dut):
    await start(dut)
    await write(dut, 0x0C, BTR_FAST)

    # Leave reset at edge L. Q=2, TSEG1=4, TSEG2=2:
    # sample points are L+10, L+24, ..., L+150.
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1C
    await Timer(1, unit="ns")
    await ClockCycles(dut.PCLK, 9)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    await ClockCycles(dut.PCLK, 1)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 1
    await ClockCycles(dut.PCLK, 140)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    await check_read(dut, 0x08, 2 << 8)

    await write(dut, 0x00, 1)
    await write(dut, 0x10, 256 | (37 << 16))
    await write(dut, 0x20, 0x3FF)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1C
    await Timer(1, unit="ns")
    await ClockCycles(dut.PCLK, 150)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x100
    await ClockCycles(dut.PCLK, 19557)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x7F0A
    await ClockCycles(dut.PCLK, 1)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    await check_read(dut, 0x10, 0)
    await check_read(dut, 0x08, 2 << 8)


@cocotb.test()
async def loopback_fifo_filter_and_commands(dut):
    await start(dut)
    await write(dut, 0x0C, BTR_FAST)
    await write(dut, 0x00, 5)
    await write(dut, 0x00, 4)
    await write(dut, 0x24, 0x00F)
    await ClockCycles(dut.PCLK, 180)

    # Loopback must be independent of the external bus and pin stays recessive.
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0

    rejected = (0x123 << 18, 2, 0x0000BBAA, 0)
    await write(dut, 0x28, 0)
    await write(dut, 0x2C, 0)
    await send_frame(dut, 0, rejected)
    assert int(dut.can0_tx_o.value) == 1
    status = await read(dut, 0x08)
    assert ((status >> 12) & 7) == 0
    await check_read(dut, 0x20, 2)
    await write(dut, 0x20, 0x3FF)

    # Accept all identifiers and fill the FIFO with diverse frame formats.
    await write(dut, 0x2C, 0xFFFFFFFF)
    frames = [
        (0x00000000, 0, 0xAABBCCDD, 0x12345678),
        ((0x7FF << 18), 3, 0x44332211, 0x88776655),
        ((1 << 30) | 0x155ABCDE, 8, 0x01234567, 0x89ABCDEF),
        ((1 << 29) | (1 << 30) | 0x01234567, 15,
         0xFFFFFFFF, 0xFFFFFFFF),
    ]
    expected = []
    for index, frame in enumerate(frames):
        await send_frame(dut, 0, frame)
        expected.append(expected_frame(*frame))
        status = await read(dut, 0x08)
        assert ((status >> 12) & 7) == index + 1
        await check_fifo_head(dut, 0, expected[0])
        assert int(dut.can0_tx_o.value) == 1

    await check_read(dut, 0x20, 3)
    await check_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x20, 3)
    await check_read(dut, 0x20, 0)

    overflow = ((0x312 << 18), 12, 0x78563412, 0xF0DEBC9A)
    await send_frame(dut, 0, overflow)
    await check_read(dut, 0x20, 0xA)
    status = await read(dut, 0x08)
    assert ((status >> 12) & 7) == 4
    await check_fifo_head(dut, 0, expected[0])

    # Entering reset preserves FIFO, buffer, filter and IRQ status.
    await write(dut, 0x00, 1)
    await check_read(dut, 0x2C, 0xFFFFFFFF)
    await check_read(dut, 0x20, 0xA)
    await check_read(dut, 0x30, overflow[0])
    for index, frame in enumerate(expected):
        await check_fifo_head(dut, 0, frame)
        await write(dut, 0x04, 4)
        status = await read(dut, 0x08)
        assert ((status >> 12) & 7) == 3 - index
    await check_fifo_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)
    await check_fifo_head(dut, 0, (0, 0, 0, 0))

    # Filtering includes IDE, RTR and all identifier bits.
    selected = (1 << 30) | (1 << 29) | 0x01234567
    await write(dut, 0x28, selected)
    await write(dut, 0x2C, 0)
    await write(dut, 0x00, 4)
    await ClockCycles(dut.PCLK, 180)
    await write(dut, 0x20, 0x3FF)
    await send_frame(dut, 0, (selected ^ (1 << 29), 1, 0x55, 0))
    assert ((await read(dut, 0x08)) >> 12) & 7 == 0
    await send_frame(dut, 0, (selected, 7, 0x12345678, 0xABCDEF00))
    assert ((await read(dut, 0x08)) >> 12) & 7 == 1
    await check_fifo_head(dut, 0, (selected, 7, 0, 0))


@cocotb.test()
async def shared_bus_and_ack_error(dut):
    await start(dut)
    for base in (0, 0x100):
        await write(dut, base + 0x0C, BTR_FAST)
        await write(dut, base + 0x2C, 0xFFFFFFFF)
        await write(dut, base + 0x00, 0)
    await ClockCycles(dut.PCLK, 250)

    first = ((0x456 << 18), 8, 0x78563412, 0xF0DEBC9A)
    await send_frame(dut, 0, first)
    await check_fifo_head(dut, 0x100, expected_frame(*first))
    assert ((await read(dut, 0x108)) >> 12) & 7 == 1
    assert ((await read(dut, 0x08)) >> 12) & 7 == 0
    await check_read(dut, 0x20, 2)
    await check_read(dut, 0x120, 1)
    await check_read(dut, 0x10, 0)
    await check_read(dut, 0x110, 0)

    second = ((1 << 30) | 0x1ABCDEF0, 5, 0x10203040, 0x50607080)
    await send_frame(dut, 0x100, second)
    await check_fifo_head(dut, 0, expected_frame(*second))
    assert ((await read(dut, 0x08)) >> 12) & 7 == 1
    await write(dut, 0x04, 4)
    await write(dut, 0x104, 4)
    await check_fifo_head(dut, 0, (0, 0, 0, 0))
    await check_fifo_head(dut, 0x100, (0, 0, 0, 0))

    # With the other channel in reset there is no ACK. The request remains
    # pending, and an abort after the error cancels it.
    await write(dut, 0x100, 1)
    await write(dut, 0x20, 0x3FF)
    await load_frame(dut, 0, 0x222 << 18, 0, 0, 0)
    await write(dut, 0x04, 1)
    await wait_irq_bit(dut, 0, 0x20)
    await check_read(dut, 0x14, 0xC)
    await check_read(dut, 0x10, 8)
    status = await read(dut, 0x08)
    assert status & 1
    assert not (status & 2)
    await write(dut, 0x04, 2)
    await ClockCycles(dut.PCLK, 3)
    status = await read(dut, 0x08)
    assert (status & 7) == 0
    assert (await read(dut, 0x20)) & 4
