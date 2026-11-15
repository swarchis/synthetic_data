import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random

CLK_NS = 10
BTR_FAST = 0x1241  # Q=2, PROP=2, PS1=2, PS2=2: 14 clocks/bit


async def start(dut, rx=1):
    dut.PCLK.value = 0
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
    dut.PADDR.value = addr
    dut.PWDATA.value = value
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    await RisingEdge(dut.PCLK)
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


async def wait_bits(dut, addr, mask, expected, limit=4000):
    for unused in range(limit):
        value = await read(dut, addr)
        if value & mask == expected:
            return value
    assert False, "Timed out waiting for register bits"


async def setup_channel(dut, base, mode=0, mask=0xFFFFFFFF):
    await write(dut, base + 0x0C, BTR_FAST)
    await write(dut, base + 0x2C, mask)
    if mode:
        await write(dut, base + 0x00, mode | 1)
    await write(dut, base + 0x00, mode)


def rx_words(identifier, dlc, data0, data1):
    ide = (identifier >> 30) & 1
    rtr = (identifier >> 29) & 1
    received_id = identifier & 0x7FFFFFFF
    if not ide:
        received_id &= ~0x3FFFF
    count = 0 if rtr else min(dlc, 8)
    data = data0 | (data1 << 32)
    if count:
        data &= (1 << (8 * count)) - 1
    else:
        data = 0
    return received_id, dlc, data & 0xFFFFFFFF, (data >> 32) & 0xFFFFFFFF


async def check_head(dut, base, words):
    for offset, expected in zip((0x40, 0x44, 0x48, 0x4C), words):
        actual = await read(dut, base + offset)
        assert actual == expected, (
            "FIFO head at offset %x: got %x expected %x" % (offset, actual, expected)
        )


async def load_frame(dut, base, identifier, dlc, data0, data1):
    await write(dut, base + 0x30, identifier)
    await write(dut, base + 0x34, dlc)
    await write(dut, base + 0x38, data0)
    await write(dut, base + 0x3C, data1)


async def send_frame(dut, base, frame):
    await write(dut, base + 0x20, 0x3FF)
    await load_frame(dut, base, *frame)
    await write(dut, base + 0x04, 1)
    await wait_bits(dut, base + 0x20, 2, 2)
    status = await read(dut, base + 0x08)
    assert status & 1 == 0


def bits_of(value, width):
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


def transmitted_bits(identifier, dlc, data0, data1):
    ide = (identifier >> 30) & 1
    rtr = (identifier >> 29) & 1
    body = [0] + bits_of((identifier >> 18) & 0x7FF, 11)
    if ide:
        body += [1, 1]
        body += bits_of(identifier & 0x3FFFF, 18)
        body += [rtr, 0, 0]
    else:
        body += [rtr, 0, 0]
    body += bits_of(dlc, 4)
    count = 0 if rtr else min(dlc, 8)
    data = data0 | (data1 << 32)
    for byte in range(count):
        body += bits_of((data >> (8 * byte)) & 0xFF, 8)

    crc = 0
    for bit in body:
        feedback = bit ^ ((crc >> 14) & 1)
        crc = (crc << 1) & 0x7FFF
        if feedback:
            crc ^= 0x4599

    source = body + bits_of(crc, 15)
    stuffed = []
    previous = None
    run = 0
    for bit in source:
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

    # CRC delimiter, ACK slot as sent by the transmitter, ACK delimiter, EOF.
    ack_index = len(stuffed) + 1
    return stuffed + [1, 1, 1] + [1] * 7, ack_index


@cocotb.test()
async def register_map_and_modes(dut):
    await start(dut)
    assert int(dut.IRQ.value) == 0
    assert int(dut.can0_tx_o.value) == 1
    assert int(dut.can1_tx_o.value) == 1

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
    for address in (0x050, 0x0FC, 0x150, 0x208, 0x2FC, 0x300, 0xFF00):
        assert await read(dut, address) == 0
        await write(dut, address, 0xFFFFFFFF)
        assert await read(dut, address) == 0

    rng = Random(841)
    writable = {
        0x0C: 0x37FFF, 0x24: 0x3FF, 0x28: 0xFFFFFFFF,
        0x2C: 0xFFFFFFFF, 0x30: 0x7FFFFFFF, 0x34: 0xF,
        0x38: 0xFFFFFFFF, 0x3C: 0xFFFFFFFF,
    }
    for base in (0, 0x100):
        for offset, mask in writable.items():
            for value in (0xFFFFFFFF, 0, rng.getrandbits(32)):
                await write(dut, base + offset, value)
                assert await read(dut, base + offset) == value & mask
                # High address bits and byte address bits are ignored.
                assert await read(dut, 0xABCD0000 | base | offset | 3) == value & mask

    # Writes to read-only and write-only locations do not create readable data.
    for offset in (0x08, 0x14, 0x18, 0x1C, 0x40, 0x44, 0x48, 0x4C):
        await write(dut, offset, 0xFFFFFFFF)
        assert await read(dut, offset) == 0
    await write(dut, 0x200, 0)
    assert await read(dut, 0x200) == 0x43414E02

    # LISTEN and LOOPBACK can be changed only when the old RESET bit is 1.
    await write(dut, 0, 3)
    assert await read(dut, 0) == 3
    await write(dut, 0, 2)
    assert await read(dut, 0) == 2
    await write(dut, 0, 4)
    assert await read(dut, 0) == 2
    old_btr = await read(dut, 0x0C)
    await write(dut, 0x0C, 0)
    await write(dut, 0x10, 0xFF01FF)
    assert await read(dut, 0x0C) == old_btr
    assert await read(dut, 0x10) == 0
    await write(dut, 0, 5)
    assert await read(dut, 0) == 3
    await write(dut, 0, 7)
    assert await read(dut, 0) == 7
    await write(dut, 0, 4)
    assert await read(dut, 0) == 4


@cocotb.test()
async def counter_thresholds_and_interrupts(dut):
    await start(dut)
    previous = 0
    cases = [
        (95, 0), (96, 0), (127, 0), (128, 0),
        (255, 0), (256, 0), (511, 255), (0, 127),
        (0, 128), (0, 95), (0, 96), (0, 0),
    ]
    for tec, rec in cases:
        await write(dut, 0x20, 0x3FF)
        await write(dut, 0x10, tec | (rec << 16) | 0xFE00)
        assert await read(dut, 0x10) == tec | (rec << 16)
        flags = (int(tec >= 96 or rec >= 96)
                 | (int((tec >= 128 or rec >= 128) and tec < 256) << 1)
                 | (int(tec >= 256) << 2))
        status = await read(dut, 0x08)
        assert (status >> 4) & 7 == flags
        irqst = await read(dut, 0x20)
        assert irqst == ((flags ^ previous) << 6)
        previous = flags

    await write(dut, 0x20, 0x3FF)
    await write(dut, 0x120, 0x3FF)
    await write(dut, 0x10, 96)
    await write(dut, 0x110, 128 << 16)
    assert await read(dut, 0x20) == 0x40
    assert await read(dut, 0x120) == 0xC0
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x24, 0x40)
    assert await read(dut, 0x204) == 1
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x124, 0x80)
    assert await read(dut, 0x204) == 3
    await write(dut, 0x20, 0x40)
    assert await read(dut, 0x204) == 2
    await write(dut, 0x120, 0x80)
    assert await read(dut, 0x204) == 0
    assert int(dut.IRQ.value) == 0
    assert await read(dut, 0x120) == 0x40


@cocotb.test()
async def integration_timing(dut):
    await start(dut)
    await write(dut, 0x0C, BTR_FAST)
    await write(dut, 0x00, 0)

    # The write edge was L; the helper returned at the following falling edge.
    dut.PADDR.value = 0x1C
    await Timer(1, unit="ns")
    await ClockCycles(dut.PCLK, 9)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    await ClockCycles(dut.PCLK, 1)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 1
    await ClockCycles(dut.PCLK, 13)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 1
    await ClockCycles(dut.PCLK, 1)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 2
    await ClockCycles(dut.PCLK, 125)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 10
    await ClockCycles(dut.PCLK, 1)
    await ReadOnly()
    assert int(dut.PRDATA.value) == 0
    status = await read(dut, 0x08)
    assert (status >> 8) & 15 == 2


@cocotb.test()
async def requests_abort_and_buffer_lock(dut):
    await start(dut, rx=0)
    await write(dut, 0x04, 1)
    assert await read(dut, 0x08) & 1 == 0
    await write(dut, 0x0C, BTR_FAST)
    frame = (0x12345678, 7, 0x12345678, 0xABCDEF01)
    await load_frame(dut, 0, *frame)
    await write(dut, 0, 0)

    # Integration cannot complete while the external bus is dominant.
    await write(dut, 0x04, 3)
    status = await read(dut, 0x08)
    assert status & 7 == 1
    for offset in (0x30, 0x34, 0x38, 0x3C):
        await write(dut, offset, 0xFFFFFFFF)
    for offset, expected in zip((0x30, 0x34, 0x38, 0x3C), frame):
        assert await read(dut, offset) == expected
    await write(dut, 0x04, 2)
    await wait_bits(dut, 0x08, 7, 0)
    assert await read(dut, 0x20) & 4
    await write(dut, 0x20, 4)
    assert await read(dut, 0x20) & 4 == 0
    await write(dut, 0x30, 0x76543210)
    assert await read(dut, 0x30) == 0x76543210


@cocotb.test()
async def loopback_fifo_filter_and_overrun(dut):
    await start(dut, rx=0)
    await setup_channel(dut, 0, mode=4)
    await write(dut, 0x24, 0x0B)

    frames = [
        ((0x123 << 18) | 0x15555, 3, 0xA1B2C3D4, 0x99887766),
        ((1 << 30) | (0x456 << 18) | 0x23456, 8, 0x01234567, 0x89ABCDEF),
        ((1 << 29) | (0x7AA << 18), 15, 0xFFFFFFFF, 0xFFFFFFFF),
        ((1 << 30) | (1 << 29) | (0x77 << 18) | 0x12345, 5, 0x55AA55AA, 0x11223344),
        ((0x42 << 18), 12, 0xDEADBEEF, 0x01234567),
    ]
    for index, frame in enumerate(frames):
        await send_frame(dut, 0, frame)
        status = await read(dut, 0x08)
        assert (status >> 12) & 7 == min(index + 1, 4)
        irqst = await read(dut, 0x20)
        assert irqst & 2
        if index < 4:
            assert irqst & 1
            assert irqst & 8 == 0
        else:
            assert irqst & 8
            assert irqst & 1 == 0
        assert int(dut.can0_tx_o.value) == 1
        assert int(dut.IRQ.value) == 1

    for index in range(4):
        await check_head(dut, 0, rx_words(*frames[index]))
        await write(dut, 0x04, 4)
        status = await read(dut, 0x08)
        assert (status >> 12) & 7 == 3 - index
    await check_head(dut, 0, (0, 0, 0, 0))
    await write(dut, 0x04, 4)
    await check_head(dut, 0, (0, 0, 0, 0))

    # Exact-match filter, then a masked match and a mismatch.
    target = (0x321 << 18)
    await write(dut, 0x28, target)
    await write(dut, 0x2C, 0)
    rejected = ((0x320 << 18), 1, 0x99, 0)
    await send_frame(dut, 0, rejected)
    assert (await read(dut, 0x08) >> 12) & 7 == 0
    assert await read(dut, 0x20) & 1 == 0

    await write(dut, 0x2C, 1 << 18)
    await send_frame(dut, 0, rejected)
    assert (await read(dut, 0x08) >> 12) & 7 == 1
    await check_head(dut, 0, rx_words(*rejected))

    # Entering channel reset preserves the receive FIFO and configuration.
    await write(dut, 0, 1)
    assert (await read(dut, 0x08) >> 12) & 7 == 1
    await check_head(dut, 0, rx_words(*rejected))
    assert await read(dut, 0x28) == target
    assert await read(dut, 0x2C) == 1 << 18


@cocotb.test()
async def normal_bus_waveform_and_reception(dut):
    await start(dut)
    await setup_channel(dut, 0)
    await setup_channel(dut, 0x100)
    await ClockCycles(dut.PCLK, 200)

    frame = ((1 << 30) | (0x52A << 18) | 0x2A39C,
             7, 0x00FF10E7, 0xA55A33CC)
    expected, ack_index = transmitted_bits(*frame)
    await load_frame(dut, 0, *frame)
    await write(dut, 0x04, 1)

    # Find SOF, then sample in the middle of each nominal bit.
    found = False
    for unused in range(200):
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        if int(dut.can0_tx_o.value) == 0:
            found = True
            break
    assert found, "No SOF"
    await ClockCycles(dut.PCLK, 7)
    await ReadOnly()
    for index, bit in enumerate(expected):
        if index:
            await ClockCycles(dut.PCLK, 14)
            await ReadOnly()
        actual = int(dut.can0_tx_o.value)
        assert actual == bit, "TX bit %d: got %d expected %d" % (index, actual, bit)
        if index == ack_index:
            assert int(dut.can1_tx_o.value) == 0

    await wait_bits(dut, 0x20, 2, 2)
    assert await read(dut, 0x20) & 0x20 == 0
    assert await read(dut, 0x120) & 1
    assert (await read(dut, 0x108) >> 12) & 7 == 1
    await check_head(dut, 0x100, rx_words(*frame))
    assert await read(dut, 0x10) == 0
    assert await read(dut, 0x110) == 0


@cocotb.test()
async def missing_ack_and_listen_only(dut):
    await start(dut)
    await setup_channel(dut, 0)
    await setup_channel(dut, 0x100, mode=2)
    await ClockCycles(dut.PCLK, 200)
    await write(dut, 0x104, 1)
    assert await read(dut, 0x108) & 1 == 0

    frame = (0x456 << 18, 2, 0x0000A55A, 0)
    await load_frame(dut, 0, *frame)
    await write(dut, 0x04, 1)
    await wait_bits(dut, 0x20, 0x20, 0x20)
    assert await read(dut, 0x14) == 0xC  # transmitter ACK error
    assert await read(dut, 0x10) & 0x1FF == 8
    assert await read(dut, 0x08) & 1
    assert int(dut.can1_tx_o.value) == 1


@cocotb.test()
async def arbitration_and_retransmission(dut):
    await start(dut, rx=0)
    await setup_channel(dut, 0)
    await setup_channel(dut, 0x100)
    _ac.start_soon(_audit_mon(dut, 0, 6000)); _ac.start_soon(_audit_mon(dut, 1, 6000))
    winner = (0x100 << 18, 2, 0x00001234, 0)
    loser = (0x500 << 18, 2, 0x00005678, 0)
    await load_frame(dut, 0, *winner)
    await load_frame(dut, 0x100, *loser)
    await write(dut, 0x04, 1)
    await write(dut, 0x104, 1)
    await FallingEdge(dut.PCLK)
    dut.can_rx_i.value = 1

    await wait_bits(dut, 0x120, 0x10, 0x10)
    assert await read(dut, 0x118) == 0
    await wait_bits(dut, 0x20, 2, 2)
    await wait_bits(dut, 0x120, 2, 2)
    assert await read(dut, 0x10) == 0
    assert await read(dut, 0x110) == 0
    assert await read(dut, 0x20) & 0x20 == 0
    assert await read(dut, 0x120) & 0x20 == 0
    await check_head(dut, 0x100, rx_words(*winner))
    await check_head(dut, 0, rx_words(*loser))


@cocotb.test()
async def asynchronous_reset(dut):
    await start(dut)
    await write(dut, 0x28, 0xABCDEF12)
    await write(dut, 0x124, 0x3FF)
    await write(dut, 0x110, 128 << 16)
    await write(dut, 0x100, 0)
    await ClockCycles(dut.PCLK, 20)

    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = 0x28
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
    assert await read(dut, 0x110) == 0
    assert await read(dut, 0x124) == 0
    assert await read(dut, 0x120) == 0

# ---- AUDIT monitor (not part of the suite) ----
import cocotb as _ac
from cocotb.triggers import RisingEdge as _RE, ReadOnly as _RO
async def _audit_mon(dut, ch, ncycles, tag=""):
    u = dut.u_ch0 if ch == 0 else dut.u_ch1
    from cocotb.utils import get_sim_time as _gst
    line = []
    for _ in range(ncycles):
        await _RE(dut.PCLK)
        if int(u.sp.value):
            s = "%d:%d%s%s" % (int(u.state.value), int(u.b.value), "T" if int(u.role_tx.value) else "", ("E%d" % int(u.etype.value)) if int(u.ev_err.value) else "")
            line.append(s)
            if len(line) == 40:
                _ac.log.info("MON%s ch%d t=%d %s" % (tag, ch, _gst("ns"), " ".join(line))); line = []
    _ac.log.info("MON%s ch%d end %s" % (tag, ch, " ".join(line)))
