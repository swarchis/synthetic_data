import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random

CLK_NS = 10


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
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await RisingEdge(dut.PCLK)
    await ReadOnly()


async def read(dut, addr):
    # Combinational reads do not require an APB transfer.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def wait_cycles(dut, count):
    await ClockCycles(dut.PCLK, count)
    await ReadOnly()


async def check_read(dut, addr, expected):
    actual = await read(dut, addr)
    assert actual == expected, (
        "address 0x%x: got 0x%08x, expected 0x%08x"
        % (addr, actual, expected)
    )


async def wait_tx_done(dut, channel):
    base = channel * 0x100
    for unused in range(400):
        await wait_cycles(dut, 10)
        status = await read(dut, base + 0x08)
        if not (status & 4):
            return
    assert False, "transmit request did not finish"


def received_data(dlc, remote, d0, d1):
    count = 0 if remote else min(dlc, 8)
    data = d0 | (d1 << 32)
    if count == 0:
        data = 0
    else:
        data &= (1 << (8 * count)) - 1
    return data & 0xffffffff, (data >> 32) & 0xffffffff


async def load_frame(dut, channel, ident, dlc, d0, d1):
    base = channel * 0x100
    await write(dut, base + 0x28, ident)
    await write(dut, base + 0x2c, dlc)
    await write(dut, base + 0x30, d0)
    await write(dut, base + 0x34, d1)


async def transmit(dut, channel, ident, dlc, d0, d1):
    await load_frame(dut, channel, ident, dlc, d0, d1)
    await write(dut, channel * 0x100 + 0x04, 1)
    await wait_tx_done(dut, channel)


async def check_fifo_head(dut, channel, ident, dlc, d0, d1):
    base = channel * 0x100
    if not (ident & (1 << 30)):
        ident &= 0x7ffc0000
    remote = bool(ident & (1 << 29))
    expected0, expected1 = received_data(dlc, remote, d0, d1)
    await check_read(dut, base + 0x38, ident)
    await check_read(dut, base + 0x3c, dlc)
    await check_read(dut, base + 0x40, expected0)
    await check_read(dut, base + 0x44, expected1)


@cocotb.test()
async def register_map_and_access(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    defaults = {
        0x00: 1, 0x04: 0, 0x08: 0x80, 0x0c: 0x11300,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1c: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2c: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3c: 0,
        0x40: 0, 0x44: 0, 0x48: 0,
    }
    for channel in range(2):
        for offset in defaults:
            await check_read(dut, channel * 0x100 + offset, defaults[offset])
    await check_read(dut, 0x200, 0)
    await check_read(dut, 0x204, 0x43414e32)

    for addr in [0x4c, 0xfc, 0x14c, 0x1fc, 0x208, 0x2fc,
                 0x300, 0x400, 0xf00, 0xffc]:
        await write(dut, addr, 0xffffffff)
        await check_read(dut, addr, 0)

    # Bits outside PADDR[11:2] do not participate in decoding.
    for alias in [0x204, 0x205, 0x206, 0x207, 0x12345204, 0xfffff207]:
        await check_read(dut, alias, 0x43414e32)

    rng = Random(8351)
    masks = {
        0x0c: 0x003777ff,
        0x1c: 0x000003ff,
        0x20: 0x7fffffff,
        0x24: 0x7fffffff,
        0x28: 0x7fffffff,
        0x2c: 0x0000000f,
        0x30: 0xffffffff,
        0x34: 0xffffffff,
    }
    for channel in range(2):
        base = channel * 0x100
        for offset in masks:
            for value in [0xffffffff, 0, rng.getrandbits(32),
                          rng.getrandbits(32)]:
                await write(dut, base + offset, value)
                await check_read(dut, base + offset, value & masks[offset])
        await write(dut, base + 0x10, 0xffabffff)
        await check_read(dut, base + 0x10, 0x00ab01ff)
        status = await read(dut, base + 0x08)
        assert status & 0x700 == 0x700
        await write(dut, base + 0x10, 0)
        await check_read(dut, base + 0x10, 0)

    # MODE's other bits are writable only when RM was already set.
    await write(dut, 0x00, 0xffffffff)
    await check_read(dut, 0x00, 0x0f)
    await write(dut, 0x00, 0x0a)
    await check_read(dut, 0x00, 0x0a)
    await write(dut, 0x00, 0x04)
    await check_read(dut, 0x00, 0x0a)
    btr_before = await read(dut, 0x0c)  # FIX: BTR holds the last random value written above, not 0x3777ff
    await write(dut, 0x0c, 0)
    await check_read(dut, 0x0c, btr_before)
    await write(dut, 0x10, 0x00550123)
    await check_read(dut, 0x10, 0)
    await write(dut, 0x00, 1)
    await check_read(dut, 0x00, 0x0b)
    await write(dut, 0x00, 1)
    await check_read(dut, 0x00, 1)

    # A write requires all three APB control signals.
    await write(dut, 0x120, 0x12345678)
    for psel, penable, pwrite in [(0, 1, 1), (1, 0, 1), (1, 1, 0)]:
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = psel
        dut.PENABLE.value = penable
        dut.PWRITE.value = pwrite
        dut.PADDR.value = 0x120
        dut.PWDATA.value = 0x77777777
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        await check_read(dut, 0x120, 0x12345678)
    await write(dut, 0xabcdf123, 0x87654321)
    await check_read(dut, 0x120, 0x07654321)

    # Read-only locations and write-only command readback.
    for addr, value in [(0x08, 0x80), (0x14, 0), (0x38, 0),
                        (0x3c, 0), (0x40, 0), (0x44, 0),
                        (0x48, 0), (0x204, 0x43414e32)]:
        await write(dut, addr, 0xffffffff)
        await check_read(dut, addr, value)
    await check_read(dut, 0x04, 0)


@cocotb.test()
async def input_synchronizer_and_async_reset(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    dut.PADDR.value = 0x08
    dut.PSEL.value = 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) & 0x80
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert not (int(dut.PRDATA.value) & 0x80)

    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert not (int(dut.PRDATA.value) & 0x80)
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) & 0x80

    await write(dut, 0x20, 0x12345678)
    await write(dut, 0x11c, 0x3ff)
    await write(dut, 0x100, 0)
    await wait_cycles(dut, 120)

    # Assert reset strictly between clock edges and inspect without a clock.
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x20
    dut.PSEL.value = 0
    await Timer(1, unit="ns")
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x100
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await check_read(dut, 0x11c, 0)


@cocotb.test()
async def error_threshold_interrupts(dut):
    await start(dut)
    await write(dut, 0x1c, 0xe0)

    # Counter changes at E; threshold flags set at E+1.
    await write(dut, 0x10, 96)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x18
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0x20
    assert int(dut.IRQ.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    await check_read(dut, 0x200, 1)
    assert (await read(dut, 0x08)) & 0x700 == 0x100

    await write(dut, 0x18, 0x20)
    await check_read(dut, 0x18, 0)
    await wait_cycles(dut, 2)
    assert int(dut.IRQ.value) == 0

    # REC independently crosses both warning and passive thresholds.
    await write(dut, 0x10, (128 << 16) | 95)
    await wait_cycles(dut, 2)
    await check_read(dut, 0x18, 0x40)
    assert (await read(dut, 0x08)) & 0x700 == 0x300
    await write(dut, 0x18, 0x3ff)

    await write(dut, 0x10, (127 << 16) | 256)
    await wait_cycles(dut, 2)
    await check_read(dut, 0x18, 0x80)
    assert (await read(dut, 0x08)) & 0x700 == 0x700
    await write(dut, 0x18, 0x3ff)

    await write(dut, 0x10, 0)
    await wait_cycles(dut, 2)
    await check_read(dut, 0x18, 0xe0)
    assert (await read(dut, 0x08)) & 0x700 == 0
    await write(dut, 0x11c, 0x20)
    await write(dut, 0x110, 96)
    await wait_cycles(dut, 2)
    await check_read(dut, 0x200, 3)
    await write(dut, 0x1c, 0)
    await check_read(dut, 0x200, 2)
    await wait_cycles(dut, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x118, 0x20)
    await wait_cycles(dut, 2)
    await check_read(dut, 0x200, 0)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def requests_abort_and_buffer_lock(dut):
    await start(dut)
    # A request in reset mode is ignored.
    await write(dut, 0x04, 1)
    assert not ((await read(dut, 0x08)) & 4)

    # Listen-only holds a request pending without starting an attempt.
    await write(dut, 0x00, 3)
    await write(dut, 0x00, 2)
    await wait_cycles(dut, 130)
    await load_frame(dut, 0, 0x456789ab, 13, 0x12345678, 0xdeadbeef)
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 4
    assert not (status & 0x38)

    await write(dut, 0x28, 0)
    await write(dut, 0x2c, 0)
    await write(dut, 0x30, 0)
    await write(dut, 0x34, 0)
    await check_read(dut, 0x28, 0x456789ab)
    await check_read(dut, 0x2c, 13)
    await check_read(dut, 0x30, 0x12345678)
    await check_read(dut, 0x34, 0xdeadbeef)

    await write(dut, 0x04, 3)
    assert not ((await read(dut, 0x08)) & 4)
    assert (await read(dut, 0x18)) & 0x100
    await write(dut, 0x18, 0x100)
    await write(dut, 0x04, 2)
    assert not ((await read(dut, 0x18)) & 0x100)
    await write(dut, 0x30, 0xaabbccdd)
    await check_read(dut, 0x30, 0xaabbccdd)

    await write(dut, 0x04, 1)
    assert (await read(dut, 0x08)) & 4
    await write(dut, 0x00, 1)
    assert not ((await read(dut, 0x08)) & 0x3c)
    assert not ((await read(dut, 0x18)) & 0x100)


@cocotb.test()
async def loopback_fifo_filter_and_frames(dut):
    await start(dut)
    await write(dut, 0x00, 5)
    await write(dut, 0x00, 4)
    await wait_cycles(dut, 130)

    frames = [
        (0x123 << 18, 0, 0x11223344, 0x55667788),
        ((0x7ff << 18) | (1 << 29), 15, 0xabcdef12, 0x34567890),
        ((1 << 30) | 0x1234567, 5, 0x89abcdef, 0x01234567),
        ((1 << 30) | 0x1fffffff, 12, 0xfedcba98, 0x76543210),
        ((1 << 30) | (1 << 29) | 0x15555555, 8, 0xffffffff, 0xffffffff),
    ]
    for index, frame in enumerate(frames):
        await transmit(dut, 0, frame[0], frame[1], frame[2], frame[3])
        assert int(dut.can0_tx_o.value) == 1
        status = await read(dut, 0x08)
        if index < 4:
            assert (status >> 12) & 7 == index + 1
        else:
            assert (status >> 12) & 7 == 4
        assert not (status & 4)

    flags = await read(dut, 0x18)
    assert flags & 0x0b == 0x0b
    assert not (flags & 0x04)
    assert (await read(dut, 0x08)) & 3 == 3

    # Reset mode retains the receive FIFO and its order.
    await write(dut, 0x00, 1)
    assert (await read(dut, 0x08)) & 3 == 3
    for index in range(4):
        frame = frames[index]
        await check_fifo_head(dut, 0, frame[0], frame[1], frame[2], frame[3])
        await write(dut, 0x04, 4)
        status = await read(dut, 0x08)
        assert (status >> 12) & 7 == 3 - index
    for offset in [0x38, 0x3c, 0x40, 0x44]:
        await check_read(dut, offset, 0)
    await write(dut, 0x04, 4)
    assert not ((await read(dut, 0x08)) & 3)

    # Exact match filter, including IDE and RTR.
    wanted = (1 << 30) | 0x1234567
    await write(dut, 0x20, wanted)
    await write(dut, 0x24, 0x7fffffff)
    await write(dut, 0x18, 0x3ff)
    await write(dut, 0x00, 4)
    await wait_cycles(dut, 130)
    await transmit(dut, 0, wanted ^ (1 << 29), 3, 0x12345678, 0)
    assert not ((await read(dut, 0x08)) & 1)
    assert not ((await read(dut, 0x18)) & 1)
    await transmit(dut, 0, wanted, 3, 0x12345678, 0)
    assert (await read(dut, 0x08)) & 1
    await check_fifo_head(dut, 0, wanted, 3, 0x12345678, 0)


@cocotb.test()
async def shared_bus_two_channels(dut):
    await start(dut)
    # Both controllers use the default timing and accept all frames.
    await write(dut, 0x00, 0)
    await write(dut, 0x100, 0)
    await wait_cycles(dut, 150)

    frames = [
        (0x321 << 18, 8, 0x04030201, 0x08070605),
        ((1 << 30) | 0x1abc1234, 2, 0x1234beef, 0x87654321),
        ((1 << 29) | (0x56 << 18), 9, 0x11223344, 0x55667788),
        ((1 << 30) | (1 << 29) | 0x1020304, 15, 0x11223344, 0),
    ]
    for index, frame in enumerate(frames):
        sender = index & 1
        receiver = 1 - sender
        await transmit(dut, sender, frame[0], frame[1], frame[2], frame[3])
        status = await read(dut, receiver * 0x100 + 0x08)
        assert status & 1
        await check_fifo_head(dut, receiver, frame[0], frame[1], frame[2], frame[3])
        await write(dut, receiver * 0x100 + 0x04, 4)
        assert not ((await read(dut, receiver * 0x100 + 0x08)) & 1)
        assert (await read(dut, sender * 0x100 + 0x18)) & 2
        assert not ((await read(dut, sender * 0x100 + 0x18)) & 4)
        assert not ((await read(dut, receiver * 0x100 + 0x18)) & 4)
        await check_read(dut, sender * 0x100 + 0x10, 0)
        await check_read(dut, receiver * 0x100 + 0x10, 0)
