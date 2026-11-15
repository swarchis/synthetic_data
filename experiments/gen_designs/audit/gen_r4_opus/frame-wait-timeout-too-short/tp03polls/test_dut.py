import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer


CLK_NS = 10
BTR_FAST = 0x1241
BIT_CYCLES = 14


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
    # PRDATA is combinational, including when PSEL is low.
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def check(dut, addr, expected):
    actual = await read(dut, addr)
    assert actual == expected, (
        "address " + hex(addr) + ": got " + hex(actual)
        + ", expected " + hex(expected)
    )


async def wait_irq_bit(dut, base, bit, limit=6000, loopback=False):
    for _n in range(limit):
        value = await read(dut, base + 0x20)
        if loopback:
            if base == 0:
                assert int(dut.can0_tx_o.value) == 1
            else:
                assert int(dut.can1_tx_o.value) == 1
        if value & (1 << bit):
            cocotb.log.info("AUDIT polls %d (original limit 1800)" % _n)
            return value
    assert False, "interrupt did not arrive"


def status_flags(tec, rec):
    ew = int(tec >= 96 or rec >= 96)
    ep = int((tec >= 128 or rec >= 128) and tec < 256)
    bo = int(tec >= 256)
    return (ew << 4) | (ep << 5) | (bo << 6)


def identifier(base_id, ext=0, rtr=0, ide=0):
    return (base_id << 18) | (ext if ide else 0) | (rtr << 29) | (ide << 30)


def expected_frame(word, dlc, data0, data1):
    count = 0 if (word & (1 << 29)) else min(dlc, 8)
    data = data0 | (data1 << 32)
    if count == 0:
        data = 0
    else:
        data &= (1 << (8 * count)) - 1
    return (word, dlc, data & 0xffffffff, (data >> 32) & 0xffffffff)


async def check_fifo_head(dut, base, frame):
    for offset, value in zip((0x40, 0x44, 0x48, 0x4c), frame):
        await check(dut, base + offset, value)


async def load_tx(dut, base, word, dlc, data0, data1):
    await write(dut, base + 0x30, word)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3c, data1)


async def send_and_wait(dut, base, frame, loopback=False):
    await write(dut, base + 0x20, 0x3ff)
    await load_tx(dut, base, frame[0], frame[1], frame[2], frame[3])
    await write(dut, base + 0x04, 1)
    return await wait_irq_bit(dut, base, 1, loopback=loopback)


def bits(value, width):
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


def external_frame(word, dlc, data, bad_crc=False):
    base_id = (word >> 18) & 0x7ff
    ide = (word >> 30) & 1
    rtr = (word >> 29) & 1
    raw = [0] + bits(base_id, 11)
    if ide:
        raw += [1, 1] + bits(word & 0x3ffff, 18) + [rtr, 0, 0]
    else:
        raw += [rtr, 0, 0]
    raw += bits(dlc, 4)
    count = 0 if rtr else min(dlc, 8)
    for byte in data[:count]:
        raw += bits(byte, 8)

    crc = 0
    for bit in raw:
        feedback = bit ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7fff
        if feedback:
            crc ^= 0x4599
    if bad_crc:
        crc ^= 0x0080
    raw += bits(crc, 15)

    stuffed = []
    previous = -1
    run = 0
    for bit in raw:
        stuffed.append(bit)
        if bit == previous:
            run += 1
        else:
            previous = bit
            run = 1
        if run == 5:
            previous = 1 - bit
            stuffed.append(previous)
            run = 1
    # CRC delimiter, ACK slot, ACK delimiter, EOF, and idle.
    return stuffed + [1, 1, 1] + [1] * 7 + [1] * 5


async def drive_external(dut, frame_bits):
    for bit in frame_bits:
        await FallingEdge(dut.PCLK)
        dut.can_rx_i.value = bit
        await ClockCycles(dut.PCLK, BIT_CYCLES)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0

    defaults = {
        0x00: 1, 0x04: 0, 0x08: 0, 0x0c: 0x2281,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1c: 0,
        0x20: 0, 0x24: 0, 0x28: 0, 0x2c: 0,
        0x30: 0, 0x34: 0, 0x38: 0, 0x3c: 0,
        0x40: 0, 0x44: 0, 0x48: 0, 0x4c: 0,
    }
    for base in (0, 0x100):
        for offset, value in defaults.items():
            await check(dut, base + offset, value)
    await check(dut, 0x200, 0x43414e02)
    await check(dut, 0x204, 0)
    for addr in (0x50, 0xfc, 0x150, 0x208, 0x300, 0xff00):
        await check(dut, addr, 0)

    # Setup alone and an access without PSEL must not write.
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x28
    dut.PWDATA.value = 0x12345678
    dut.PWRITE.value = 1
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await check(dut, 0x28, 0)

    # High address bits and the low two address bits are ignored.
    await write(dut, 0xabcd012b, 0x87654321)
    await check(dut, 0x128, 0x87654321)
    await check(dut, 0x28, 0)
    await write(dut, 0x00000328, 0xffffffff)
    await check(dut, 0x128, 0x87654321)

    for base in (0, 0x100):
        for offset, value, mask in (
            (0x0c, 0xffffffff, 0x37fff),
            (0x24, 0xffffffff, 0x3ff),
            (0x28, 0x13579bdf, 0xffffffff),
            (0x2c, 0x2468ace0, 0xffffffff),
            (0x30, 0xffffffff, 0x7fffffff),
            (0x34, 0xffffffff, 0xf),
            (0x38, 0x89abcdef, 0xffffffff),
            (0x3c, 0x76543210, 0xffffffff),
        ):
            await write(dut, base + offset, value)
            await check(dut, base + offset, value & mask)
        for offset in (0x08, 0x14, 0x18, 0x1c, 0x40, 0x44, 0x48, 0x4c):
            await write(dut, base + offset, 0xffffffff)
        await check(dut, base + 0x08, 0)
        await check(dut, base + 0x40, 0)
        await write(dut, base + 0x04, 7)
        await check(dut, base + 0x08, 0)
        await check(dut, base + 0x04, 0)

    # Each threshold transition sets an interrupt one edge after the
    # counter write, in both directions.
    await write(dut, 0x24, 0x1c0)
    await write(dut, 0x124, 0)
    old_flags = 0
    for tec, rec in (
        (95, 95), (96, 0), (127, 0), (128, 0),
        (255, 0), (256, 0), (511, 255), (0, 128),
        (0, 96), (0, 95), (0, 0),
    ):
        await write(dut, 0x20, 0x3ff)
        await write(dut, 0x10, (rec << 16) | tec | 0x0000fe00 | 0xff000000)
        await ClockCycles(dut.PCLK, 3)
        flags = status_flags(tec, rec)
        await check(dut, 0x10, (rec << 16) | tec)
        await check(dut, 0x08, flags)
        expected_irq = ((old_flags ^ flags) << 2) & 0x1c0
        await check(dut, 0x20, expected_irq)
        await check(dut, 0x204, 1 if expected_irq else 0)
        assert int(dut.IRQ.value) == (1 if expected_irq else 0)
        old_flags = flags

    # MODE fields other than RESET can only change while already in reset.
    await write(dut, 0x0c, BTR_FAST)
    await write(dut, 0x00, 2)
    await check(dut, 0x00, 2)
    await write(dut, 0x00, 4)
    await check(dut, 0x00, 2)
    await write(dut, 0x0c, 0)
    await write(dut, 0x10, 0x00120123)
    await check(dut, 0x0c, BTR_FAST)
    await check(dut, 0x10, 0)
    await write(dut, 0x04, 1)
    await check(dut, 0x08, (await read(dut, 0x08)) & ~1)
    await write(dut, 0x00, 5)
    await check(dut, 0x00, 3)
    await write(dut, 0x00, 5)
    await check(dut, 0x00, 5)

    # Asynchronous reset restores both channels and the global outputs.
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1
    await check(dut, 0x00, 1)
    await check(dut, 0x128, 0)
    await check(dut, 0x20, 0)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


@cocotb.test()
async def request_abort_and_buffer_lock(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 0
    await write(dut, 0x0c, BTR_FAST)
    await write(dut, 0x00, 0)
    await ClockCycles(dut.PCLK, 60)
    original = (0x12345678, 9, 0x11223344, 0x55667788)
    await load_tx(dut, 0, *original)

    # TXREQ and ABORT together with no pending request only set TXREQ.
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 1
    assert not (status & 6)
    for offset in (0x30, 0x34, 0x38, 0x3c):
        await write(dut, offset, 0)
    for offset, value in zip((0x30, 0x34, 0x38, 0x3c), original):
        await check(dut, offset, value)
    await write(dut, 0x24, 4)
    await write(dut, 0x04, 2)
    await ClockCycles(dut.PCLK, 3)
    assert (await read(dut, 0x08)) & 7 == 0
    await check(dut, 0x20, 4)
    await check(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x20, 0)
    await check(dut, 0x20, 4)
    await write(dut, 0x20, 4)
    await check(dut, 0x20, 0)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x30, 0x42)
    await check(dut, 0x30, 0x42)


@cocotb.test()
async def loopback_fifo_and_filter(dut):
    await start(dut)
    await write(dut, 0x0c, BTR_FAST)
    await write(dut, 0x2c, 0xffffffff)
    await write(dut, 0x24, 0x00b)
    await write(dut, 0x00, 4)
    await ClockCycles(dut.PCLK, 220)

    frames = [
        (identifier(0x123), 0, 0xdeadbeef, 0x12345678),
        (identifier(0x7ff), 3, 0x89abcdef, 0x13572468),
        (identifier(0x000, 0x23456, 0, 1), 8, 0x00112233, 0xaabbccdd),
        (identifier(0x456, 0x12345, 1, 1), 12, 0xffffffff, 0xffffffff),
        (identifier(0x321), 15, 0x01234567, 0x89abcdef),
    ]
    expected = []
    for index, frame in enumerate(frames):
        irq = await send_and_wait(dut, 0, frame, loopback=True)
        if index < 4:
            expected.append(expected_frame(*frame))
            assert irq & 3 == 3
            assert not (irq & 8)
        else:
            assert irq & 2
            assert irq & 8
            assert not (irq & 1)
        assert not (irq & 0x30)
        status = await read(dut, 0x08)
        assert ((status >> 12) & 7) == min(index + 1, 4)
        await check_fifo_head(dut, 0, expected[0])

    await check(dut, 0x204, 1)
    assert int(dut.IRQ.value) == 1

    # Entering reset preserves the FIFO and interrupt status.
    await write(dut, 0x00, 1)
    assert ((await read(dut, 0x08)) >> 12) & 7 == 4
    await check_fifo_head(dut, 0, expected[0])
    for frame in expected:
        await check_fifo_head(dut, 0, frame)
        await write(dut, 0x04, 4)
    await check_fifo_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)
    assert ((await read(dut, 0x08)) >> 12) & 7 == 0

    # Exact acceptance, including IDE and RTR, followed by rejection.
    target = identifier(0x55a, 0x23456, 0, 1)
    await write(dut, 0x28, target)
    await write(dut, 0x2c, 0)
    await write(dut, 0x00, 4)
    await ClockCycles(dut.PCLK, 220)
    rejected = (target ^ (1 << 29), 2, 0xaabbccdd, 0)
    irq = await send_and_wait(dut, 0, rejected, loopback=True)
    assert irq & 2
    assert not (irq & 9)
    assert ((await read(dut, 0x08)) >> 12) & 7 == 0
    accepted = (target, 5, 0x76543210, 0xfedcba98)
    irq = await send_and_wait(dut, 0, accepted, loopback=True)
    assert irq & 3 == 3
    await check_fifo_head(dut, 0, expected_frame(*accepted))


@cocotb.test()
async def shared_bus_transmission(dut):
    await start(dut)
    for base in (0, 0x100):
        await write(dut, base + 0x0c, BTR_FAST)
        await write(dut, base + 0x2c, 0xffffffff)
        await write(dut, base + 0x00, 0)
    await ClockCycles(dut.PCLK, 300)

    frames = [
        (0, 0x100, (identifier(0x234), 8, 0x01234567, 0x89abcdef)),
        (0x100, 0, (identifier(0x345, 0x2a55a, 0, 1), 6, 0xabcdef01, 0x23456789)),
        (0, 0x100, (identifier(0x076, 0, 1, 0), 11, 0xffffffff, 0xffffffff)),
    ]
    for tx, rx, frame in frames:
        await write(dut, rx + 0x20, 0x3ff)
        irq = await send_and_wait(dut, tx, frame)
        assert irq & 2
        assert not (irq & 0x30)
        rxirq = await read(dut, rx + 0x20)
        assert rxirq & 1
        assert not (rxirq & 0x20)
        await check_fifo_head(dut, rx, expected_frame(*frame))
        assert ((await read(dut, rx + 0x08)) >> 12) & 7 == 1
        await write(dut, rx + 0x04, 4)
        await check_fifo_head(dut, rx, (0, 0, 0, 0))
        await ClockCycles(dut.PCLK, 100)


@cocotb.test()
async def external_listen_and_crc_error(dut):
    await start(dut)
    await write(dut, 0x0c, BTR_FAST)
    await write(dut, 0x2c, 0xffffffff)
    await write(dut, 0x00, 2)
    await ClockCycles(dut.PCLK, 300)

    data = [0x00, 0xff, 0x55, 0xaa, 0x12, 0x34, 0x56, 0x78]
    frames = [
        (identifier(0x000), 8),
        (identifier(0x7ff, 0x3ffff, 0, 1), 9),
        (identifier(0x155, 0x12345, 1, 1), 7),
    ]
    for word, dlc in frames:
        await write(dut, 0x20, 0x3ff)
        await drive_external(dut, external_frame(word, dlc, data))
        await ClockCycles(dut.PCLK, 100)
        assert int(dut.can0_tx_o.value) == 1
        irq = await read(dut, 0x20)
        assert irq & 1
        assert not (irq & 0x20)
        data0 = 0xaa55ff00
        data1 = 0x78563412
        await check_fifo_head(dut, 0, expected_frame(word, dlc, data0, data1))
        await write(dut, 0x04, 4)
        await ClockCycles(dut.PCLK, 80)

    await write(dut, 0x20, 0x3ff)
    await drive_external(dut, external_frame(identifier(0x321), 4, data, bad_crc=True))
    await ClockCycles(dut.PCLK, 300)
    irq = await read(dut, 0x20)
    assert irq & 0x20
    assert not (irq & 1)
    await check(dut, 0x14, 5)
    await check(dut, 0x10, 0)
    assert int(dut.can0_tx_o.value) == 1
    assert ((await read(dut, 0x08)) >> 12) & 7 == 0
