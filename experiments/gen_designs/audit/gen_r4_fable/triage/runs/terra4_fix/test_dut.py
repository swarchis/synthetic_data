import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


async def start(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    dut.PRESETn.value = 0
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()


async def read(dut, addr):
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
    await ReadOnly()
    return value


async def idle(dut, cycles):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await ClockCycles(dut.PCLK, cycles)
    await ReadOnly()


async def wait_tx_done(dut, channel, limit=2500):
    base = channel * 0x100
    for _ in range(limit):
        status = await read(dut, base + 0x08)
        if not (status & 4):
            return
    assert False, "transmission did not finish"


def expected_frame(txid, dlc, d0, d1):
    ident = txid & 0x7fffffff
    if not (ident & 0x40000000):
        ident &= ~0x3ffff
    count = 0 if (ident & 0x20000000) else min(dlc, 8)
    data = d0 | (d1 << 32)
    if count == 0:
        data = 0
    elif count < 8:
        data &= (1 << (8 * count)) - 1
    return ident, dlc, data & 0xffffffff, (data >> 32) & 0xffffffff


async def send(dut, channel, txid, dlc, d0, d1):
    base = channel * 0x100
    await write(dut, base + 0x28, txid)
    await write(dut, base + 0x2c, dlc)
    await write(dut, base + 0x30, d0)
    await write(dut, base + 0x34, d1)
    await write(dut, base + 0x04, 1)
    await wait_tx_done(dut, channel)


async def check_head(dut, channel, frame):
    base = channel * 0x100
    for offset, expected in zip((0x38, 0x3c, 0x40, 0x44), frame):
        actual = await read(dut, base + offset)
        assert actual == expected, (
            "channel %d offset %x: got %x expected %x"
            % (channel, offset, actual, expected)
        )


@cocotb.test()
async def registers_and_decode(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0

    reset_values = {
        0x00: 1, 0x04: 0, 0x08: 0x80, 0x0c: 0x11300,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1c: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2c: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3c: 0,
        0x40: 0, 0x44: 0, 0x48: 0,
    }
    for channel in range(2):
        for offset, value in reset_values.items():
            assert await read(dut, channel * 0x100 + offset) == value
    assert await read(dut, 0x200) == 0
    assert await read(dut, 0x204) == 0x43414e32

    rng = Random(71253)
    masks = {
        0x0c: 0x003777ff,
        0x1c: 0x3ff,
        0x20: 0x7fffffff,
        0x24: 0x7fffffff,
        0x28: 0x7fffffff,
        0x2c: 0x0f,
        0x30: 0xffffffff,
        0x34: 0xffffffff,
    }
    for channel in range(2):
        base = channel * 0x100
        for offset, mask in masks.items():
            for value in (0xffffffff, 0, rng.getrandbits(32)):
                await write(dut, base + offset, value)
                assert await read(dut, base + offset) == (value & mask)
                alias = 0xa5c00000 | base | offset | 3
                assert await read(dut, alias) == (value & mask)

        for offset in (0x08, 0x14, 0x38, 0x3c, 0x40, 0x44, 0x48):
            before = await read(dut, base + offset)
            await write(dut, base + offset, 0xffffffff)
            assert await read(dut, base + offset) == before
        await write(dut, base + 0x04, 0xffffffff)
        assert await read(dut, base + 0x04) == 0
        assert (await read(dut, base + 0x08) & 0x1f) == 0

    for addr in (0x4c, 0xfc, 0x14c, 0x1fc, 0x208, 0x2fc,
                 0x300, 0x700, 0xf00, 0xffc):
        await write(dut, addr, 0xffffffff)
        assert await read(dut, addr) == 0
    await write(dut, 0x204, 0)
    assert await read(dut, 0x204) == 0x43414e32

    for channel in range(2):
        base = channel * 0x100
        await write(dut, base, 0xf)
        assert await read(dut, base) == 0xf
        await write(dut, base, 0xa)
        assert await read(dut, base) == 0xa
        await write(dut, base, 0x4)
        assert await read(dut, base) == 0xa
        old_btr = await read(dut, base + 0x0c)
        old_err = await read(dut, base + 0x10)
        await write(dut, base + 0x0c, 0)
        await write(dut, base + 0x10, 0x00ff01ff)
        assert await read(dut, base + 0x0c) == old_btr
        assert await read(dut, base + 0x10) == old_err
        await write(dut, base, 1)
        assert await read(dut, base) == 0xb
        await write(dut, base, 1)
        assert await read(dut, base) == 1


@cocotb.test()
async def interrupts_requests_and_reset(dut):
    await start(dut)
    base = 0
    await write(dut, base + 0x1c, 0x100)
    await write(dut, base, 3)
    await write(dut, base, 2)
    await idle(dut, 150)

    await write(dut, base + 0x28, 0x12345678)
    await write(dut, base + 0x2c, 9)
    await write(dut, base + 0x30, 0x76543210)
    await write(dut, base + 0x34, 0xfedcba98)
    await write(dut, base + 0x04, 3)
    assert (await read(dut, base + 0x08) & 0x1c) == 4
    for offset, value in ((0x28, 0), (0x2c, 2),
                          (0x30, 0), (0x34, 0)):
        await write(dut, base + offset, value)
    assert await read(dut, base + 0x28) == 0x12345678
    assert await read(dut, base + 0x2c) == 9
    assert await read(dut, base + 0x30) == 0x76543210
    assert await read(dut, base + 0x34) == 0xfedcba98

    await write(dut, base + 0x04, 2)
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = 0x200
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 1
    assert int(dut.IRQ.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 1
    assert (await read(dut, base + 0x18) & 0x100) != 0
    assert (await read(dut, base + 0x08) & 0x1c) == 0

    await write(dut, base + 0x18, 0x100)
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = 0x200
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.IRQ.value) == 0

    await write(dut, base + 0x28, 0x55555555)
    assert await read(dut, base + 0x28) == 0x55555555
    await write(dut, base + 0x04, 1)
    assert (await read(dut, base + 0x08) & 4) != 0
    await write(dut, base, 1)
    assert (await read(dut, base + 0x08) & 0x3c) == 0
    assert (await read(dut, base + 0x18) & 0x100) == 0
    await write(dut, base + 0x04, 1)
    assert (await read(dut, base + 0x08) & 4) == 0

    await write(dut, 0x110, 0x00800100)
    await idle(dut, 2)
    assert (await read(dut, 0x108) & 0x700) == 0x700
    assert (await read(dut, 0x118) & 0xe0) == 0xe0
    await write(dut, 0x11c, 0xe0)
    assert await read(dut, 0x200) == 2
    await idle(dut, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x110, 0x007f005f)
    await idle(dut, 2)
    assert (await read(dut, 0x108) & 0x700) == 0x100  # FIX: REC=127 >= 96 so EWARN=1 (spec l.110); EPASS/BOFF 0
    assert (await read(dut, 0x118) & 0xe0) == 0xe0
    await write(dut, 0x118, 0x60)
    assert (await read(dut, 0x118) & 0xe0) == 0x80
    await write(dut, 0x118, 0x80)
    await idle(dut, 2)
    assert int(dut.IRQ.value) == 0

    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await read(dut, 0x00) == 1
    assert await read(dut, 0x100) == 1
    assert await read(dut, 0x128) == 0
    assert await read(dut, 0x110) == 0


@cocotb.test()
async def timing_input_and_recovery(dut):
    await start(dut)

    await write(dut, 0x100, 5)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = 0x08
    dut.can_rx_i.value = 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert int(dut.PRDATA.value) & 0x80
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert not (int(dut.PRDATA.value) & 0x80)
    assert (await read(dut, 0x108) & 0x80) != 0

    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1
    await idle(dut, 5)

    for btr, first_idle in ((0x11300, 97), (0x11301, 194)):
        await write(dut, 0x00, 1)
        await write(dut, 0x0c, btr)
        await write(dut, 0x00, 0)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PADDR.value = 0x08
        for cycle in range(1, first_idle + 1):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            status = int(dut.PRDATA.value)
            if cycle < first_idle:
                assert ((status >> 16) & 15) == 0
                assert not (status & 0x40)
            else:
                assert ((status >> 16) & 15) == 1
                assert status & 0x40

    await write(dut, 0x00, 1)
    await write(dut, 0x0c, 0x11300)
    await write(dut, 0x10, 0x00a00100)
    await write(dut, 0x00, 0)
    await idle(dut, 1300)
    err = await read(dut, 0x10)
    assert (err & 0x1ff) == 256
    assert ((err >> 16) & 0xff) == 160
    assert ((err >> 24) & 0x7f) > 0
    await write(dut, 0x00, 1)
    err = await read(dut, 0x10)
    assert err == 0x00a00100
    await write(dut, 0x00, 0)
    await idle(dut, 13000)
    assert await read(dut, 0x10) == 0
    status = await read(dut, 0x08)
    assert (status & 0x700) == 0
    assert ((status >> 16) & 15) == 1


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    await start(dut)
    for channel in range(2):
        base = channel * 0x100
        await write(dut, base, 5)
        await write(dut, base, 4)
        await idle(dut, 130)
        frames = [
            (0x123 << 18 | 0x12345, 0, 0xaabbccdd, 0x11223344),
            (0x456 << 18, 3, 0x87654321, 0xabcdef01),
            (0x40000000 | 0x1234567, 8, 0x01234567, 0x89abcdef),
            (0x60000000 | 0x1abcdeff, 15, 0xffffffff, 0x76543210),
            (0x40000000 | 0x1fffffff, 12, 0xaaaaaaaa, 0x55555555),
        ]
        expected = []
        for index, frame in enumerate(frames):
            await send(dut, channel, *frame)
            assert int(dut.can0_tx_o.value) == 1
            assert int(dut.can1_tx_o.value) == 1
            if index < 4:
                expected.append(expected_frame(*frame))
            status = await read(dut, base + 0x08)
            assert ((status >> 12) & 7) == min(index + 1, 4)
            assert bool(status & 2) == (index >= 3)
            await check_head(dut, channel, expected[0])

        flags = await read(dut, base + 0x18)
        assert (flags & 0x0b) == 0x0b
        assert (flags & 0x14) == 0
        await write(dut, base, 1)
        assert ((await read(dut, base + 0x08) >> 12) & 7) == 4
        assert (await read(dut, base + 0x18) & 0x0b) == 0x0b
        for frame in expected:
            await check_head(dut, channel, frame)
            await write(dut, base + 0x04, 4)
        assert ((await read(dut, base + 0x08) >> 12) & 7) == 0
        await check_head(dut, channel, (0, 0, 0, 0))
        await write(dut, base + 0x04, 4)
        await write(dut, base + 0x18, 0x3ff)

        match_id = 0x321 << 18
        await write(dut, base + 0x20, match_id)
        await write(dut, base + 0x24, 0x7ffc0000)
        await write(dut, base, 5)
        await write(dut, base, 4)
        await idle(dut, 130)
        await send(dut, channel, 0x322 << 18, 2, 0x1234, 0)
        assert ((await read(dut, base + 0x08) >> 12) & 7) == 0
        assert (await read(dut, base + 0x18) & 1) == 0
        await send(dut, channel, match_id, 2, 0x98765432, 0)
        assert ((await read(dut, base + 0x08) >> 12) & 7) == 1
        await check_head(dut, channel,
                         expected_frame(match_id, 2, 0x98765432, 0))
        await write(dut, base + 0x04, 4)
        await write(dut, base, 1)


@cocotb.test()
async def shared_bus_frames(dut):
    await start(dut)
    await write(dut, 0x00, 0)
    await write(dut, 0x100, 0)
    await idle(dut, 150)

    frames = [
        (0x7ff << 18, 1, 0xdeadbeef, 0x12345678),
        (0x40000000 | 0x01234567, 8, 0x03020100, 0x07060504),
        (0x20000000 | (0x155 << 18), 15, 0xffffffff, 0xffffffff),
    ]
    for frame in frames:
        await send(dut, 0, *frame)
    assert ((await read(dut, 0x108) >> 12) & 7) == 3
    assert ((await read(dut, 0x08) >> 12) & 7) == 0
    assert (await read(dut, 0x18) & 7) == 2
    assert (await read(dut, 0x118) & 7) == 1
    for frame in frames:
        await check_head(dut, 1, expected_frame(*frame))
        await write(dut, 0x104, 4)
    await check_head(dut, 1, (0, 0, 0, 0))

    await write(dut, 0x120, 0x40000000)
    await write(dut, 0x124, 0x40000000)
    frame = (0x234 << 18, 4, 0x44332211, 0)
    await send(dut, 0, *frame)
    assert ((await read(dut, 0x108) >> 12) & 7) == 0
    assert (await read(dut, 0x18) & 4) == 0

    await write(dut, 0x124, 0)
    frame = (0x40000000 | 0x1abc1234, 9, 0x12345678, 0x9abcdef0)
    await send(dut, 1, *frame)
    await check_head(dut, 0, expected_frame(*frame))
    await write(dut, 0x04, 4)
