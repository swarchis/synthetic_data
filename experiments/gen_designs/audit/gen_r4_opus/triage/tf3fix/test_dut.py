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


async def write(dut, addr, value):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = value
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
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


async def wait_cycles(dut, count):
    await ClockCycles(dut.PCLK, count)


def frame_word(base, extension=0, rtr=0, ide=0):
    return (base << 18) | (extension if ide else 0) | (rtr << 29) | (ide << 30)


async def configure_frame(dut, channel, ident, dlc, data0, data1):
    base = channel * 0x100
    await write(dut, base + 0x30, ident)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3c, data1)


async def send_frame(dut, channel, ident, dlc, data0, data1):
    base = channel * 0x100
    await configure_frame(dut, channel, ident, dlc, data0, data1)
    await write(dut, base + 0x04, 1)
    for unused in range(100):
        status = await read(dut, base + 0x08)
        if not (status & 1):
            irq = await read(dut, base + 0x20)
            assert irq & 2, "request cleared without successful transmission"
            assert not (irq & 0x20), "unexpected bus error"
            return
        await wait_cycles(dut, 50)
    assert False, "transmission did not complete"


def expected_data(dlc, rtr, data0, data1):
    count = 0 if rtr else min(dlc, 8)
    value = data0 | (data1 << 32)
    if count == 0:
        value = 0
    elif count < 8:
        value &= (1 << (8 * count)) - 1
    return value & 0xffffffff, (value >> 32) & 0xffffffff


async def check_fifo_head(dut, channel, ident, dlc, data0, data1):
    base = channel * 0x100
    rtr = (ident >> 29) & 1
    exp0, exp1 = expected_data(dlc, rtr, data0, data1)
    assert await read(dut, base + 0x40) == ident
    assert await read(dut, base + 0x44) == dlc
    assert await read(dut, base + 0x48) == exp0
    assert await read(dut, base + 0x4c) == exp1


async def check_empty(dut, channel):
    base = channel * 0x100
    assert ((await read(dut, base + 0x08)) >> 12) & 7 == 0
    for offset in (0x40, 0x44, 0x48, 0x4c):
        assert await read(dut, base + offset) == 0


@cocotb.test()
async def reset_and_apb_registers(dut):
    await start(dut)
    defaults = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0c: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1c: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2c: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3c: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4c: 0,
    }
    for channel in (0, 1):
        for offset, value in defaults.items():
            assert await read(dut, channel * 0x100 + offset) == value
    assert await read(dut, 0x200) == 0x43414e02
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    for block in (0, 0x100, 0x200, 0x300, 0xff00):
        for offset in range(0, 256, 4):
            if block in (0, 0x100) and offset in defaults:
                continue
            if block == 0x200 and offset in (0, 4):
                continue
            assert await read(dut, block + offset) == 0

    rng = Random(731)
    masks = {
        0x0c: 0x37fff, 0x24: 0x3ff, 0x28: 0xffffffff,
        0x2c: 0xffffffff, 0x30: 0x7fffffff, 0x34: 0xf,
        0x38: 0xffffffff, 0x3c: 0xffffffff,
    }
    for channel in (0, 1):
        base = channel * 0x100
        for offset, mask in masks.items():
            for unused in range(3):
                value = rng.getrandbits(32)
                await write(dut, base + offset, value)
                assert await read(dut, base + offset) == value & mask
                assert await read(dut, 0xabcd0000 | base | offset | 3) == value & mask

    await write(dut, 0x10000 | 0x128 | 2, 0x13579bdf)
    assert await read(dut, 0x128) == 0x13579bdf
    assert await read(dut, 0x28) != 0x13579bdf
    await write(dut, 0x300, 0xffffffff)
    await write(dut, 0x200, 0)
    assert await read(dut, 0x200) == 0x43414e02

    for offset in (0x08, 0x14, 0x18, 0x1c, 0x40, 0x44, 0x48, 0x4c):
        old = await read(dut, offset)
        await write(dut, offset, 0xffffffff)
        assert await read(dut, offset) == old

    # A setup cycle alone, and an access without PSEL, are not writes.
    await write(dut, 0x28, 0x11223344)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x28
    dut.PWDATA.value = 0xaabbccdd
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await read(dut, 0x28) == 0x11223344

    # Asynchronous reset also resets registers while no clock edge occurs.
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = 0x28
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await read(dut, 0x00) == 1
    assert await read(dut, 0x0c) == 0x2281


@cocotb.test()
async def modes_commands_and_buffer_lock(dut):
    await start(dut)
    await write(dut, 0x04, 7)
    assert await read(dut, 0x04) == 0
    assert (await read(dut, 0x08)) & 7 == 0
    assert await read(dut, 0x20) == 0

    # Hold the external bus dominant so the channel cannot finish integration.
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await configure_frame(dut, 0, 0x1234567, 5, 0x12345678, 0xabcdef01)
    await write(dut, 0x00, 0)
    await wait_cycles(dut, 300)
    assert ((await read(dut, 0x08)) >> 8) & 15 == 1

    # Simultaneous TXREQ and ABORT with no previous request starts a request.
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 7 == 1
    for offset in (0x30, 0x34, 0x38, 0x3c):
        old = await read(dut, offset)
        await write(dut, offset, 0xffffffff)
        assert await read(dut, offset) == old

    await write(dut, 0x04, 2)
    await wait_cycles(dut, 3)
    assert (await read(dut, 0x08)) & 7 == 0
    assert (await read(dut, 0x20)) & 4
    await write(dut, 0x20, 4)
    assert (await read(dut, 0x20)) & 4 == 0
    await write(dut, 0x30, 0x76543210)
    assert await read(dut, 0x30) == 0x76543210

    old_btr = await read(dut, 0x0c)
    await write(dut, 0x0c, 0xffffffff)
    await write(dut, 0x10, 0x00ff01ff)
    assert await read(dut, 0x0c) == old_btr
    assert await read(dut, 0x10) == 0
    await write(dut, 0x00, 6)
    assert await read(dut, 0x00) == 0

    await write(dut, 0x00, 1)
    assert await read(dut, 0x00) == 1
    assert ((await read(dut, 0x08)) >> 8) & 15 == 0
    await write(dut, 0x00, 3)
    assert await read(dut, 0x00) == 3
    await write(dut, 0x00, 2)
    assert await read(dut, 0x00) == 2
    await write(dut, 0x04, 1)
    assert (await read(dut, 0x08)) & 1 == 0
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def error_thresholds_and_interrupts(dut):
    await start(dut)
    await write(dut, 0x24, 0x1c0)
    previous = 0
    cases = [
        (95, 0), (96, 0), (127, 0), (128, 0),
        (255, 0), (256, 0), (511, 255), (0, 0),
        (0, 95), (0, 96), (0, 127), (0, 128),
        (0, 255), (255, 128), (256, 128), (0, 0),
    ]
    for tec, rec in cases:
        await write(dut, 0x20, 0x3ff)
        await write(dut, 0x10, 0xfe000000 | (rec << 16) | 0xfe00 | tec)
        assert await read(dut, 0x10) == (rec << 16) | tec
        ew = int(tec >= 96 or rec >= 96)
        ep = int((tec >= 128 or rec >= 128) and tec < 256)
        bo = int(tec >= 256)
        flags = (ew << 4) | (ep << 5) | (bo << 6)
        assert (await read(dut, 0x08)) & 0x70 == flags
        expected_irq = (previous ^ flags) << 2
        assert await read(dut, 0x20) == expected_irq
        assert await read(dut, 0x204) == int(expected_irq != 0)
        assert int(dut.IRQ.value) == int(expected_irq != 0)
        previous = flags

    # Interrupt enables are per channel and mask only the output, not IRQST.
    await write(dut, 0x20, 0x3ff)  # AUDIT: ch0 still holds EWI/BOI from the last loop case (the loop itself asserted IRQSUM == 1)
    await write(dut, 0x124, 0x40)
    await write(dut, 0x110, 96)
    assert await read(dut, 0x120) == 0x40
    assert await read(dut, 0x204) == 2
    await write(dut, 0x124, 0)
    assert await read(dut, 0x120) == 0x40
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def integration_timing(dut):
    await start(dut)
    # Default BTR: Q=2, TSEG1=5, TSEG2=3. The first sample
    # point is L+12 and subsequent sample points are 18 clocks apart.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    await RisingEdge(dut.PCLK)
    await ReadOnly()
    assert (int(dut.PRDATA.value) & 7) == 0
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1c

    for delta in range(1, 200):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        samples = 0 if delta < 12 else 1 + (delta - 12) // 18
        expected_run = samples if samples < 11 else 0
        assert int(dut.PRDATA.value) == expected_run
        assert int(dut.can0_tx_o.value) == 1
    assert ((await read(dut, 0x08)) >> 8) & 15 == 2


@cocotb.test()
async def bus_off_recovery(dut):
    await start(dut)
    await write(dut, 0x10, (150 << 16) | 256)
    await write(dut, 0x00, 0)
    status = await read(dut, 0x08)
    assert (status & 0x70) == 0x50
    assert ((status >> 8) & 15) == 9
    await wait_cycles(dut, 25000)
    status = await read(dut, 0x08)
    assert ((status >> 8) & 15) == 9
    recov = await read(dut, 0x1c)
    assert 0 <= (recov & 15) <= 10
    assert 1 <= ((recov >> 8) & 127) <= 127
    await wait_cycles(dut, 1000)
    assert await read(dut, 0x10) == 0
    assert await read(dut, 0x1c) == 0
    status = await read(dut, 0x08)
    assert (status & 0x70) == 0
    assert ((status >> 8) & 15) == 2
    assert (await read(dut, 0x20)) & 0x140 == 0x140


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    await start(dut)
    await write(dut, 0x2c, 0xffffffff)
    await write(dut, 0x24, 0x00b)
    await write(dut, 0x00, 4)
    await wait_cycles(dut, 250)
    assert ((await read(dut, 0x08)) >> 8) & 15 == 2

    frames = [
        (frame_word(0x123), 0, 0x12345678, 0x90abcdef),
        (frame_word(0x7ff), 3, 0x44332211, 0x88776655),
        (frame_word(0x345, 0x23456, 0, 1), 8, 0xdeadbeef, 0x01234567),
        (frame_word(0x000, 0, 1, 0), 12, 0xffffffff, 0xffffffff),
        (frame_word(0x555, 0x3ffff, 0, 1), 15, 0xa55aa55a, 0x1234fedc),
    ]
    for index, frame in enumerate(frames[:4]):
        await send_frame(dut, 0, *frame)
        assert int(dut.can0_tx_o.value) == 1
        assert ((await read(dut, 0x08)) >> 12) & 7 == index + 1
        await check_fifo_head(dut, 0, *frames[0])

    await write(dut, 0x20, 0x3ff)
    await send_frame(dut, 0, *frames[4])
    assert ((await read(dut, 0x08)) >> 12) & 7 == 4
    assert (await read(dut, 0x20)) & 0x0f == 0x0a
    assert await read(dut, 0x204) == 1
    assert int(dut.IRQ.value) == 1

    # Entering reset mode preserves the FIFO and its contents.
    await write(dut, 0x00, 1)
    assert ((await read(dut, 0x08)) >> 12) & 7 == 4
    for index, frame in enumerate(frames[:4]):
        await check_fifo_head(dut, 0, *frame)
        await write(dut, 0x04, 4)
        assert ((await read(dut, 0x08)) >> 12) & 7 == 3 - index
    await check_empty(dut, 0)
    await write(dut, 0x04, 4)
    await check_empty(dut, 0)

    # An exact filter rejects a nonmatching frame, then accepts a match.
    accepted = frame_word(0x321, 0x12345, 0, 1)
    rejected = frame_word(0x320, 0x12345, 0, 1)
    await write(dut, 0x28, accepted)
    await write(dut, 0x2c, 0)
    await write(dut, 0x20, 0x3ff)
    await write(dut, 0x00, 4)
    await wait_cycles(dut, 250)
    await send_frame(dut, 0, rejected, 2, 0xabcdef12, 0)
    await check_empty(dut, 0)
    assert (await read(dut, 0x20)) & 1 == 0

    await send_frame(dut, 0, accepted, 2, 0xabcdef12, 0)
    assert ((await read(dut, 0x08)) >> 12) & 7 == 1
    await check_fifo_head(dut, 0, accepted, 2, 0xabcdef12, 0)
    assert (await read(dut, 0x20)) & 1
    await write(dut, 0x04, 4)

    # Mask the one differing identifier bit.
    await write(dut, 0x2c, 1 << 18)
    await send_frame(dut, 0, rejected, 1, 0x12345678, 0)
    await check_fifo_head(dut, 0, rejected, 1, 0x12345678, 0)


@cocotb.test()
async def shared_bus_transmit_and_receive(dut):
    await start(dut)
    await write(dut, 0x12c, 0xffffffff)
    await write(dut, 0x124, 1)
    await write(dut, 0x100, 0)
    await wait_cycles(dut, 250)
    await write(dut, 0x00, 0)
    await wait_cycles(dut, 250)

    frames = [
        (frame_word(0x156), 4, 0x78563412, 0),
        (frame_word(0x6a5, 0x2a5a5, 0, 1), 8, 0x01020304, 0xfedcba98),
        (frame_word(0x42, 0, 1, 0), 7, 0xffffffff, 0xffffffff),
    ]
    for frame in frames:
        await write(dut, 0x20, 0x3ff)
        await send_frame(dut, 0, *frame)
        assert ((await read(dut, 0x108)) >> 12) & 7 == 1
        await check_fifo_head(dut, 1, *frame)
        assert (await read(dut, 0x120)) & 1
        assert await read(dut, 0x204) & 2
        await write(dut, 0x104, 4)
        await check_empty(dut, 1)
        await write(dut, 0x120, 0x3ff)
        assert await read(dut, 0x204) & 2 == 0
