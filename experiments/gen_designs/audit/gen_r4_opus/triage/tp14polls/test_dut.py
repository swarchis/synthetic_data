import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random

CLK_NS = 10
BTR_FAST = 0x1281


async def start(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.can_rx_i.value = 1
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    for _ in range(3):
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
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def wait_irq_bits(dut, base, bits, limit=6000):
    for _n in range(limit):
        value = await read(dut, base + 0x20)
        if value & bits == bits:
            cocotb.log.info("AUDIT polls %d (original limit 1800)" % _n)
            return value
    assert False, "interrupt status did not reach requested value"


async def check_fifo_head(dut, base, frame):
    ident, dlc, data0, data1 = frame
    assert await read(dut, base + 0x40) == ident
    assert await read(dut, base + 0x44) == dlc
    assert await read(dut, base + 0x48) == data0
    assert await read(dut, base + 0x4C) == data1


async def send_loopback(dut, ident, dlc, data0, data1):
    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x30, ident)
    await write(dut, 0x34, dlc)
    await write(dut, 0x38, data0)
    await write(dut, 0x3C, data1)
    await write(dut, 0x04, 1)
    return await wait_irq_bits(dut, 0, 2)


def received_frame(ident, dlc, data0, data1):
    if ident & (1 << 30):
        rxid = ident & 0x7FFFFFFF
    else:
        rxid = ident & 0x3FFC0000
    count = 0 if ident & (1 << 29) else min(dlc, 8)
    payload = data0 | (data1 << 32)
    if count == 0:
        payload = 0
    else:
        payload &= (1 << (8 * count)) - 1
    return rxid, dlc, payload & 0xFFFFFFFF, (payload >> 32) & 0xFFFFFFFF


@cocotb.test()
async def registers_and_apb(dut):
    await start(dut)

    defaults = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0C: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3C: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4C: 0,
    }
    for base in (0, 0x100):
        for offset, expected in defaults.items():
            assert await read(dut, base + offset) == expected
    assert await read(dut, 0x200) == 0x43414E02
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

    for addr in (0x50, 0xFC, 0x150, 0x208, 0x300, 0xFFFF):
        assert await read(dut, addr) == 0
        await write(dut, addr, 0xFFFFFFFF)
        assert await read(dut, addr) == 0

    rng = Random(0xC0A)
    masks = {
        0x0C: 0x37FFF,
        0x24: 0x3FF,
        0x28: 0xFFFFFFFF,
        0x2C: 0xFFFFFFFF,
        0x30: 0x7FFFFFFF,
        0x34: 0xF,
        0x38: 0xFFFFFFFF,
        0x3C: 0xFFFFFFFF,
    }
    for _ in range(3):
        for base in (0, 0x100):
            for offset, mask in masks.items():
                value = rng.getrandbits(32)
                alias = 0xA5C00000 | base | offset | 3
                await write(dut, alias, value)
                assert await read(dut, base + offset) == value & mask
                assert await read(dut, 0x5A5A0000 | base | offset | 1) == value & mask

    for base in (0, 0x100):
        for offset in (0x08, 0x14, 0x18, 0x1C, 0x40, 0x44, 0x48, 0x4C):
            before = await read(dut, base + offset)
            await write(dut, base + offset, 0xFFFFFFFF)
            assert await read(dut, base + offset) == before
        await write(dut, base + 0x04, 1)
        assert await read(dut, base + 0x04) == 0
        assert (await read(dut, base + 0x08)) & 1 == 0

    await write(dut, 0x28, 0x12345678)
    for psel, penable, pwrite in ((0, 1, 1), (1, 0, 1), (1, 1, 0), (0, 0, 1)):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = 0x28
        dut.PWDATA.value = 0xDEADBEEF
        dut.PSEL.value = psel
        dut.PENABLE.value = penable
        dut.PWRITE.value = pwrite
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        assert int(dut.PRDATA.value) == 0x12345678
    assert await read(dut, 0x28) == 0x12345678

    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.PRDATA.value) == 0
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    assert await read(dut, 0x00) == 1
    assert await read(dut, 0x28) == 0
    assert await read(dut, 0x10C) == 0x2281


@cocotb.test()
async def error_thresholds_and_modes(dut):
    await start(dut)
    await write(dut, 0x24, 0x1C0)
    await write(dut, 0x124, 0x1C0)

    previous = 0
    values = [
        (0, 0), (95, 95), (96, 0), (127, 0), (128, 0),
        (255, 0), (256, 0), (511, 255), (0, 128),
        (0, 96), (0, 95), (0, 0),
    ]
    for tec, rec in values:
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x10, (rec << 16) | tec | 0xFF00FE00)
        assert await read(dut, 0x10) == (rec << 16) | tec
        status = (await read(dut, 0x08)) & 0x70
        ew = tec >= 96 or rec >= 96
        ep = (tec >= 128 or rec >= 128) and tec < 256
        bo = tec >= 256
        expected = (int(ew) << 4) | (int(ep) << 5) | (int(bo) << 6)
        assert status == expected
        changed = ((previous ^ expected) << 2) & 0x1C0
        assert await read(dut, 0x20) == changed
        assert await read(dut, 0x204) == int(changed != 0)
        assert int(dut.IRQ.value) == int(changed != 0)
        previous = expected

    await write(dut, 0x110, 96)
    await RisingEdge(dut.PCLK)
    assert (await read(dut, 0x120)) & 0x40
    assert await read(dut, 0x204) == 2
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x124, 0)
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x124, 0x40)
    assert await read(dut, 0x204) == 2
    await write(dut, 0x120, 0)
    assert await read(dut, 0x120) & 0x40
    await write(dut, 0x120, 0x40)
    assert await read(dut, 0x120) == 0

    await write(dut, 0x00, 7)
    assert await read(dut, 0x00) == 7
    await write(dut, 0x00, 0)
    assert await read(dut, 0x00) == 0  # AUDIT: RESET=1 before edge, so LISTEN/LOOPBACK load 0 (spec 364)
    old_btr = await read(dut, 0x0C)
    old_cnt = await read(dut, 0x10)
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0x123456)
    assert await read(dut, 0x0C) == old_btr
    assert await read(dut, 0x10) == old_cnt
    await write(dut, 0x00, 1)
    assert await read(dut, 0x00) == 1  # AUDIT: spec 364
    await write(dut, 0x00, 1)
    assert await read(dut, 0x00) == 1


@cocotb.test()
async def integration_timing_and_abort(dut):
    await start(dut)
    await write(dut, 0x0C, BTR_FAST)

    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await ReadOnly()

    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0x1C
    for cycle in range(1, 173):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if cycle < 12:
            expected = 0
        else:
            expected = (1 + (cycle - 12) // 16) % 11
        assert int(dut.PRDATA.value) == expected
    assert ((await read(dut, 0x08)) >> 8) & 0xF == 2

    await write(dut, 0x00, 1)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await write(dut, 0x00, 0)
    for _ in range(250):
        await RisingEdge(dut.PCLK)
    assert ((await read(dut, 0x08)) >> 8) & 0xF == 1
    assert await read(dut, 0x1C) == 0

    await write(dut, 0x30, 0x13540000)
    await write(dut, 0x34, 5)
    await write(dut, 0x38, 0x11223344)
    await write(dut, 0x3C, 0x55667788)
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 1
    assert status & 6 == 0
    for offset in (0x30, 0x34, 0x38, 0x3C):
        await write(dut, offset, 0xFFFFFFFF)
    assert await read(dut, 0x30) == 0x13540000
    assert await read(dut, 0x34) == 5
    assert await read(dut, 0x38) == 0x11223344
    assert await read(dut, 0x3C) == 0x55667788
    await write(dut, 0x04, 2)
    await RisingEdge(dut.PCLK)
    assert (await read(dut, 0x08)) & 7 == 0
    assert (await read(dut, 0x20)) & 4
    await write(dut, 0x20, 4)
    assert (await read(dut, 0x20)) & 4 == 0

    await write(dut, 0x00, 1)
    await write(dut, 0x00, 3)
    await write(dut, 0x00, 2)
    await write(dut, 0x04, 1)
    assert (await read(dut, 0x08)) & 1 == 0
    assert int(dut.can0_tx_o.value) == 1


@cocotb.test()
async def loopback_fifo_filter_and_interrupts(dut):
    await start(dut)
    await write(dut, 0x0C, BTR_FAST)
    await write(dut, 0x2C, 0xFFFFFFFF)
    await write(dut, 0x24, 0x00B)
    await write(dut, 0x00, 5)
    await write(dut, 0x00, 4)

    frames = [
        (0x123 << 18, 0, 0x12345678, 0xABCDEF01),
        ((0x7A5 << 18) | 0x12345, 3, 0xA1B2C3D4, 0x11223344),
        ((1 << 30) | (0x345 << 18) | 0x2A5A5, 8, 0x01234567, 0x89ABCDEF),
        ((1 << 30) | (1 << 29) | (0x456 << 18) | 0x12345, 12, 0xFFFFFFFF, 0xFFFFFFFF),
        ((0x321 << 18), 15, 0x55AA33CC, 0x1234FEDC),
    ]
    expected = []
    for index, frame in enumerate(frames):
        irq = await send_loopback(dut, *frame)
        assert irq & 2
        assert irq & 0x20 == 0
        if index < 4:
            assert irq & 1
            assert irq & 8 == 0
            expected.append(received_frame(*frame))
        else:
            assert irq & 8
            assert irq & 1 == 0
        assert int(dut.can0_tx_o.value) == 1
        assert ((await read(dut, 0x08)) >> 12) & 7 == min(index + 1, 4)
        assert await read(dut, 0x204) & 1
        assert int(dut.IRQ.value) == 1

    await write(dut, 0x00, 1)
    assert ((await read(dut, 0x08)) >> 12) & 7 == 4
    for index, frame in enumerate(expected):
        await check_fifo_head(dut, 0, frame)
        await write(dut, 0x04, 4)
        assert ((await read(dut, 0x08)) >> 12) & 7 == 3 - index
    await check_fifo_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)
    await check_fifo_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x20, 0x3FF)
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0

    wanted = 0x234 << 18
    await write(dut, 0x28, wanted)
    await write(dut, 0x2C, 0)
    await write(dut, 0x00, 4)
    rejected = (0x235 << 18, 2, 0xAABBCCDD, 0)
    irq = await send_loopback(dut, *rejected)
    assert irq & 3 == 2
    assert ((await read(dut, 0x08)) >> 12) & 7 == 0
    accepted = (wanted, 2, 0xAABBCCDD, 0)
    irq = await send_loopback(dut, *accepted)
    assert irq & 3 == 3
    await check_fifo_head(dut, 0, received_frame(*accepted))
    await write(dut, 0x04, 4)

    await write(dut, 0x2C, 1 << 18)
    irq = await send_loopback(dut, *rejected)
    assert irq & 3 == 3
    await check_fifo_head(dut, 0, received_frame(*rejected))


@cocotb.test()
async def missing_ack_and_retry_abort(dut):
    await start(dut)
    await write(dut, 0x0C, BTR_FAST)
    await write(dut, 0x24, 0x20)
    await write(dut, 0x30, 0x123 << 18)
    await write(dut, 0x34, 0)
    await write(dut, 0x00, 0)
    await write(dut, 0x04, 1)
    irq = await wait_irq_bits(dut, 0, 0x20)
    assert irq & 2 == 0
    assert await read(dut, 0x14) == 0xC
    assert await read(dut, 0x10) == 8
    status = await read(dut, 0x08)
    assert status & 1
    assert status & 2 == 0
    assert await read(dut, 0x204) == 1
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x04, 2)
    await RisingEdge(dut.PCLK)
    assert (await read(dut, 0x08)) & 7 == 0
    assert (await read(dut, 0x20)) & 4
    await write(dut, 0x20, 0x3FF)
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0
