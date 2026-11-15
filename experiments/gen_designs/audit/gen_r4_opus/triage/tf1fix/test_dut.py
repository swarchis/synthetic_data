import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random

CLK_NS = 10
BTR_FAST = 0x1241


async def start(dut, bus=1):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = bus
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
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
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def check_read(dut, addr, expected):
    actual = await read(dut, addr)
    assert actual == expected, (
        "address %08x: got %08x, expected %08x" % (addr, actual, expected)
    )


async def wait_tx_done(dut, base, limit=160):
    for unused in range(limit):
        await ClockCycles(dut.PCLK, 50)
        status = await read(dut, base + 0x08)
        if not (status & 1):
            return
    assert False, "transmit request did not complete"


def frame_word(base_id, extension=0, extended=False, remote=False):
    return ((base_id & 0x7ff) << 18) | (extension & 0x3ffff) | (
        int(remote) << 29
    ) | (int(extended) << 30)


def expected_frame(identifier, dlc, data0, data1):
    if identifier & (1 << 30):
        rxid = identifier
    else:
        rxid = identifier & 0x7ffc0000
    nbytes = 0 if identifier & (1 << 29) else min(dlc, 8)
    data = (data1 << 32) | data0
    if nbytes == 0:
        data = 0
    else:
        data &= (1 << (8 * nbytes)) - 1
    return (rxid, dlc, data & 0xffffffff, (data >> 32) & 0xffffffff)


async def load_frame(dut, base, identifier, dlc, data0, data1):
    await write(dut, base + 0x30, identifier)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3c, data1)


async def send_frame(dut, base, identifier, dlc, data0, data1):
    await load_frame(dut, base, identifier, dlc, data0, data1)
    await write(dut, base + 0x04, 1)
    await wait_tx_done(dut, base)


async def check_fifo_head(dut, base, frame):
    for offset, value in zip((0x40, 0x44, 0x48, 0x4c), frame):
        await check_read(dut, base + offset, value)


@cocotb.test()
async def registers_and_decoding(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    defaults = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0c: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1c: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2c: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3c: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4c: 0,
    }
    for base in (0, 0x100):
        for offset, value in defaults.items():
            await check_read(dut, base + offset, value)
            await check_read(dut, 0xa5a50000 | base | offset | 3, value)
    await check_read(dut, 0x200, 0x43414e02)
    await check_read(dut, 0xffff0203, 0x43414e02)
    await check_read(dut, 0x204, 0)
    for addr in (0x50, 0xfc, 0x150, 0x208, 0x300, 0xff00):
        await check_read(dut, addr, 0)
        await write(dut, addr, 0xffffffff)
        await check_read(dut, addr, 0)

    rng = Random(741)
    masks = {
        0x0c: 0x00037fff,
        0x24: 0x000003ff,
        0x28: 0xffffffff,
        0x2c: 0xffffffff,
        0x30: 0x7fffffff,
        0x34: 0x0000000f,
        0x38: 0xffffffff,
        0x3c: 0xffffffff,
    }
    for base in (0, 0x100):
        for offset, mask in masks.items():
            for value in (0xffffffff, 0, rng.getrandbits(32)):
                await write(dut, 0xabc00000 | base | offset | 2, value)
                await check_read(dut, base + offset, value & mask)
                await check_read(dut, 0x12340000 | base | offset | 1, value & mask)
        for offset in (0x08, 0x14, 0x18, 0x1c, 0x40, 0x44, 0x48, 0x4c):
            before = await read(dut, base + offset)
            await write(dut, base + offset, 0xffffffff)
            await check_read(dut, base + offset, before)
    await write(dut, 0x200, 0)
    await check_read(dut, 0x200, 0x43414e02)
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def apb_write_qualification_and_modes(dut):
    await start(dut, bus=0)
    await write(dut, 0x28, 0x12345678)

    for sel, enable, wr in ((0, 0, 0), (0, 1, 1), (1, 0, 1), (1, 1, 0)):
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = wr
        dut.PADDR.value = 0x28
        dut.PWDATA.value = 0xdeadbeef
        await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        await check_read(dut, 0x28, 0x12345678)

    await write(dut, 0x00, 7)
    await check_read(dut, 0x00, 7)
    await write(dut, 0x00, 4)
    await check_read(dut, 0x00, 4)
    await write(dut, 0x0c, 0xffffffff)
    await check_read(dut, 0x0c, 0x2281)
    await write(dut, 0x10, 0x00ff01ff)
    await check_read(dut, 0x10, 0)
    await write(dut, 0x00, 2)
    await check_read(dut, 0x00, 4)
    await write(dut, 0x00, 3)
    await check_read(dut, 0x00, 5)
    await write(dut, 0x00, 3)
    await check_read(dut, 0x00, 3)
    await write(dut, 0x00, 2)  # AUDIT: spec 364, RESET=1 before the edge so LISTEN loads from PWDATA[1]; test intends listen-only
    await check_read(dut, 0x00, 2)
    await write(dut, 0x04, 1)
    await check_read(dut, 0x08, 0x100)
    await check_read(dut, 0x04, 0)


@cocotb.test()
async def error_thresholds_and_interrupts(dut):
    await start(dut)
    await write(dut, 0x24, 0x3ff)
    await write(dut, 0x124, 0x3ff)
    previous = 0
    cases = [
        (95, 0), (96, 0), (127, 0), (128, 0),
        (255, 0), (256, 0), (511, 0), (0, 0),
        (0, 95), (0, 96), (0, 127), (0, 128),
        (0, 255), (256, 255), (0, 0),
    ]
    for tec, rec in cases:
        await write(dut, 0x20, 0x3ff)
        await write(dut, 0x10, (rec << 16) | tec | 0xfe00)
        await ClockCycles(dut.PCLK, 3)
        await check_read(dut, 0x10, (rec << 16) | tec)
        flags = (int(tec >= 96 or rec >= 96) << 4)
        flags |= int((tec >= 128 or rec >= 128) and tec < 256) << 5
        flags |= int(tec >= 256) << 6
        status = await read(dut, 0x08)
        assert status == flags
        changed = ((flags ^ previous) << 2) & 0x1c0
        await check_read(dut, 0x20, changed)
        await check_read(dut, 0x204, int(changed != 0))
        assert int(dut.IRQ.value) == int(changed != 0)
        previous = flags

    await write(dut, 0x20, 0x3ff)
    await write(dut, 0x110, 96)
    await ClockCycles(dut.PCLK, 3)
    await check_read(dut, 0x120, 0x40)
    await check_read(dut, 0x204, 2)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x124, 0)
    await check_read(dut, 0x204, 0)
    assert int(dut.IRQ.value) == 0
    await check_read(dut, 0x120, 0x40)
    await write(dut, 0x120, 0)
    await check_read(dut, 0x120, 0x40)
    await write(dut, 0x120, 0x40)
    await check_read(dut, 0x120, 0)

    # A threshold interrupt set and W1C on the same edge: set wins.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x10
    dut.PWDATA.value = 96
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x20
    dut.PWDATA.value = 0x40
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await check_read(dut, 0x20, 0x40)


@cocotb.test()
async def request_abort_and_buffer_lock(dut):
    await start(dut, bus=0)
    await write(dut, 0x0c, BTR_FAST)
    await load_frame(dut, 0, 0x12345678, 7, 0x87654321, 0xfedcba98)
    await write(dut, 0x04, 1)
    assert (await read(dut, 0x08) & 1) == 0
    await write(dut, 0x00, 0)
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert (status & 7) == 1
    for offset in (0x30, 0x34, 0x38, 0x3c):
        before = await read(dut, offset)
        await write(dut, offset, 0)
        await check_read(dut, offset, before)
    await write(dut, 0x24, 4)
    await write(dut, 0x04, 2)
    await ClockCycles(dut.PCLK, 3)
    assert (await read(dut, 0x08) & 7) == 0
    await check_read(dut, 0x20, 4)
    await check_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x20, 4)
    await check_read(dut, 0x20, 0)
    await write(dut, 0x30, 0x76543210)
    await check_read(dut, 0x30, 0x76543210)


@cocotb.test()
async def integration_timing(dut):
    await start(dut)
    await write(dut, 0x0c, BTR_FAST)

    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1c

    for delta in range(1, 152):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        expected = 0
        if 10 <= delta < 150:
            expected = 1 + (delta - 10) // 14
        actual = int(dut.PRDATA.value)
        assert actual == expected, (
            "integration cycle %d: RECOV=%x expected %x" % (delta, actual, expected)
        )
    assert ((await read(dut, 0x08)) >> 8) & 15 == 2


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    await start(dut)
    await write(dut, 0x0c, BTR_FAST)
    await write(dut, 0x2c, 0xffffffff)
    await write(dut, 0x24, 0x0b)
    await write(dut, 0x00, 4)

    frames = [
        (frame_word(0x123), 4, 0x78563412, 0xfedcba98),
        (frame_word(0x555, 0x23456, True), 8, 0x01234567, 0x89abcdef),
        (frame_word(0x001, 0, False, True), 6, 0x12345678, 0x87654321),
        (frame_word(0x7ff, 0x3ffff, True), 15, 0xa55aa55a, 0x11223344),
        (frame_word(0x456), 1, 0x000000ef, 0),
    ]
    expected = []
    for index, frame in enumerate(frames):
        await send_frame(dut, 0, *frame)
        assert int(dut.can0_tx_o.value) == 1
        status = await read(dut, 0x08)
        assert ((status >> 12) & 7) == min(index + 1, 4)
        if index < 4:
            expected.append(expected_frame(*frame))
        await check_fifo_head(dut, 0, expected[0])

    irqst = await read(dut, 0x20)
    assert (irqst & 0x0b) == 0x0b
    assert (irqst & 0x20) == 0
    await check_read(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1

    # Entering reset mode retains the FIFO and interrupt status.
    await write(dut, 0x00, 1)
    await check_fifo_head(dut, 0, expected[0])
    assert ((await read(dut, 0x08)) >> 12) & 7 == 4
    for index, item in enumerate(expected):
        await check_fifo_head(dut, 0, item)
        await write(dut, 0x04, 4)
        assert ((await read(dut, 0x08)) >> 12) & 7 == 3 - index
    await check_fifo_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)
    await check_fifo_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x20, 0x3ff)

    # Exact-match filtering, then a mask that ignores one identifier bit.
    wanted = frame_word(0x321)
    await write(dut, 0x28, wanted)
    await write(dut, 0x2c, 0)
    await write(dut, 0x00, 4)
    rejected = (frame_word(0x320), 2, 0x0000aabb, 0)
    accepted = (wanted, 3, 0x00ccbbaa, 0)
    await send_frame(dut, 0, *rejected)
    assert ((await read(dut, 0x08)) >> 12) & 7 == 0
    assert ((await read(dut, 0x20)) & 1) == 0
    await send_frame(dut, 0, *accepted)
    await check_fifo_head(dut, 0, expected_frame(*accepted))
    await write(dut, 0x04, 4)
    await write(dut, 0x2c, 1 << 18)
    await send_frame(dut, 0, *rejected)
    await check_fifo_head(dut, 0, expected_frame(*rejected))


@cocotb.test()
async def shared_bus_transmit_and_receive(dut):
    await start(dut)
    for base in (0, 0x100):
        await write(dut, base + 0x0c, BTR_FAST)
        await write(dut, base + 0x2c, 0xffffffff)
        await write(dut, base + 0x24, 0x3ff)
        await write(dut, base + 0x00, 0)
    await ClockCycles(dut.PCLK, 250)
    for base in (0, 0x100):
        status = await read(dut, base + 0x08)
        assert ((status >> 8) & 15) == 2

    frame0 = (frame_word(0x2ab), 5, 0x67452301, 0x00000089)
    await send_frame(dut, 0, *frame0)
    await check_fifo_head(dut, 0x100, expected_frame(*frame0))
    assert ((await read(dut, 0x108)) >> 12) & 7 == 1
    assert ((await read(dut, 0x20)) & 2) != 0
    assert ((await read(dut, 0x120)) & 1) != 0
    assert ((await read(dut, 0x20)) & 0x20) == 0
    assert ((await read(dut, 0x120)) & 0x20) == 0
    await check_read(dut, 0x204, 3)
    await write(dut, 0x104, 4)
    await write(dut, 0x20, 0x3ff)
    await write(dut, 0x120, 0x3ff)

    frame1 = (frame_word(0x143, 0x2abcd, True), 2, 0x00005aa5, 0)
    await send_frame(dut, 0x100, *frame1)
    await check_fifo_head(dut, 0, expected_frame(*frame1))
    assert ((await read(dut, 0x08)) >> 12) & 7 == 1
    assert ((await read(dut, 0x120)) & 2) != 0
    assert ((await read(dut, 0x20)) & 1) != 0
    assert ((await read(dut, 0x120)) & 0x20) == 0
    assert ((await read(dut, 0x20)) & 0x20) == 0
