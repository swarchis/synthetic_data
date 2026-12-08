"""Specification-only tests for the opus LIN responder."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10
BIT = 16


async def start(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.lin_rx_i.value = 1
    dut.PRESETn.value = 0
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await ClockCycles(dut.PCLK, 3)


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
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


def pid(ident):
    p0 = ((ident >> 0) ^ (ident >> 1) ^ (ident >> 2) ^ (ident >> 4)) & 1
    p1 = 1 ^ (((ident >> 1) ^ (ident >> 3) ^ (ident >> 4) ^ (ident >> 5)) & 1)
    return ident | (p0 << 6) | (p1 << 7)


def checksum(ident, data, enhanced):
    total = pid(ident) if enhanced and ident not in (0x3c, 0x3d) else 0
    for byte in data:
        total += byte
        total = (total & 255) + (total >> 8)
    return total ^ 255


async def level(dut, value, cycles):
    await FallingEdge(dut.PCLK)
    dut.lin_rx_i.value = value
    await ClockCycles(dut.PCLK, cycles)


async def byte_on_bus(dut, value, stop=1):
    await level(dut, 0, BIT)
    for i in range(8):
        await level(dut, (value >> i) & 1, BIT)
    await level(dut, stop, BIT)


async def header(dut, ident, bad_parity=False, bad_stop=False):
    await level(dut, 0, 13 * BIT)
    await level(dut, 1, BIT)
    await byte_on_bus(dut, 0x55)
    await byte_on_bus(dut, pid(ident) ^ (0x40 if bad_parity else 0), 0 if bad_stop else 1)
    if bad_stop:
        await level(dut, 1, BIT)


async def response(dut, ident, data, enhanced=False, bad_checksum=False):
    for byte in data:
        await byte_on_bus(dut, byte)
    check = checksum(ident, data, enhanced)
    await byte_on_bus(dut, check ^ (1 if bad_checksum else 0))
    await level(dut, 1, 16)


async def configure(dut, extra_ctrl=0):
    await write(dut, 0x004, 11 * BIT)
    await write(dut, 0x000, 1 | extra_ctrl)
    await ClockCycles(dut.PCLK, 3)


async def capture(dut, count, spacing=0):
    for cycle in range(3000):
        await RisingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        if int(dut.lin_tx_o.value) == 0:
            break
    else:
        assert False, "no response start"
    result = []
    for byte_index in range(count):
        bits = []
        for bit_index in range(10):
            bits.append(int(dut.lin_tx_o.value))
            await ClockCycles(dut.PCLK, BIT)
            await Timer(1, unit="ns")
        assert bits[0] == 0 and bits[9] == 1, (byte_index, bits)
        result.append(sum(bits[i + 1] << i for i in range(8)))
        if byte_index + 1 < count and spacing:
            assert int(dut.lin_tx_o.value) == 1
            await ClockCycles(dut.PCLK, spacing * BIT)
            await Timer(1, unit="ns")
    return result


@cocotb.test()
async def registers_and_apb(dut):
    await start(dut)
    defaults = {0x000: 0x122, 0x004: 0x200, 0x008: 0x04000100,
                0x00c: 0, 0x010: 0x10, 0x014: 0, 0x018: 0,
                0x01c: 0, 0x020: 0, 0x024: 0, 0x028: 0,
                0x02c: 0, 0x030: 0x4c494e01}
    for addr, expected in defaults.items():
        assert await read(dut, addr) == expected, (addr, expected)
    assert int(dut.lin_tx_o.value) == 1 and int(dut.IRQ.value) == 0
    rw = {0x000: 0x3ff3, 0x004: 0xffffffff, 0x008: 0xffffffff,
          0x00c: 0xffff, 0x020: 0x7fff}
    for i in range(8):
        base = 0x100 + 16 * i
        for offset in (0, 4, 8, 12):
            assert await read(dut, base + offset) == 0
        rw[base] = 0xfff
        rw[base + 4] = 0xffffffff
        rw[base + 8] = 0xffffffff
    # Avoid enabling the engine while testing CTRL storage.
    for addr, mask in rw.items():
        for value in (0xfffffffe, 0xa5c3695a, 0):
            await write(dut, addr, value)
            assert await read(dut, addr) == value & mask, (addr, value)
    await write(dut, 0x1104, 0x123456ab)
    assert await read(dut, 0x107) == 0x123456ab
    for addr in (0x010, 0x014, 0x018, 0x024, 0x030, 0x034,
                 0x10c, 0x17c, 0x180):
        old = await read(dut, addr)
        await write(dut, addr, 0xffffffff)
        assert await read(dut, addr) == old, addr
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x104
    dut.PWDATA.value = 0x56
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await read(dut, 0x104) == 0x123456ab
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = 0x000
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x122
    assert int(dut.lin_tx_o.value) == 1 and int(dut.IRQ.value) == 0


@cocotb.test()
async def filter_commands_interrupt_and_timeout(dut):
    await start(dut)
    # Filter operates even while the engine is OFF.
    await write(dut, 0x000, 0x30)
    await level(dut, 0, 2)
    await level(dut, 1, 10)
    assert (await read(dut, 0x010)) & 0x10
    await write(dut, 0x000, 0)
    await write(dut, 0x004, (30 << 16) | 20)
    await write(dut, 0x020, 1 | (1 << 9))
    await write(dut, 0x000, 1)
    await ClockCycles(dut.PCLK, 3)
    await level(dut, 0, 60)
    flags = await read(dut, 0x01c)
    assert flags & 1 and flags & (1 << 9), flags
    assert await read(dut, 0x024) == flags & (1 | (1 << 9))
    assert int(dut.IRQ.value) == 1
    await level(dut, 1, 10)
    await write(dut, 0x01c, 1)
    assert (await read(dut, 0x01c)) & (1 << 9)
    await write(dut, 0x01c, 1 << 9)
    await ClockCycles(dut.PCLK, 3)
    assert await read(dut, 0x024) == 0 and int(dut.IRQ.value) == 0
    # A combined sleep/abort command sleeps; wake pulse returns to IDLE.
    await write(dut, 0x008, (12 << 16) | 4)
    await write(dut, 0x028, 5)
    assert (await read(dut, 0x010)) & 7 == 1
    await write(dut, 0x028, 2)
    assert int(dut.lin_tx_o.value) == 0
    await ClockCycles(dut.PCLK, 20)
    assert int(dut.lin_tx_o.value) == 1
    flags = await read(dut, 0x01c)
    assert flags & (1 << 13) and flags & (1 << 14), flags
    assert (await read(dut, 0x010)) & 7 == 2


@cocotb.test()
async def receive_mailboxes_checksum_and_sleep(dut):
    await start(dut)
    await configure(dut)
    ident = 0x15
    # Duplicate entries: index 3 wins, and untouched mailbox bytes survive.
    await write(dut, 0x130, ident | 0x40 | (1 << 8))
    await write(dut, 0x160, ident | 0x40)
    await write(dut, 0x134, 0xaabbccdd)
    await write(dut, 0x138, 0x12345678)
    await header(dut, ident)
    await response(dut, ident, [0xf8, 0x20])
    assert await read(dut, 0x014) == 8 * BIT
    frame = await read(dut, 0x018)
    assert frame == (pid(ident) | (3 << 8) | (1 << 11) | (1 << 12) |
                     (checksum(ident, [0xf8, 0x20], False) << 16) | (3 << 24)), frame
    assert await read(dut, 0x134) == 0xaabb20f8
    assert await read(dut, 0x138) == 0x12345678
    assert await read(dut, 0x02c) == 1 << 3
    assert (await read(dut, 0x01c)) & 7 == 7
    await write(dut, 0x01c, 0x7fff)
    await write(dut, 0x130, ident | 0x40 | 0x800)
    await header(dut, ident)
    await response(dut, ident, [0x81], enhanced=True, bad_checksum=True)
    flags = await read(dut, 0x01c)
    assert flags & (1 << 7) and not (flags & (1 << 2)), flags
    assert await read(dut, 0x134) == 0xaabb20f8
    frame = await read(dut, 0x018)
    assert (frame >> 24) & 15 == 2
    assert (frame >> 16) & 255 == (checksum(ident, [0x81], True) ^ 1)
    await write(dut, 0x01c, 0x7fff)
    await header(dut, ident)
    await response(dut, ident, [0x66], enhanced=True)
    flags = await read(dut, 0x01c)
    assert flags & (1 << 12) and flags & (1 << 2), flags
    assert await read(dut, 0x134) == 0xaabb2066
    await write(dut, 0x02c, 1 << 3)
    assert await read(dut, 0x02c) == 0
    # ID 0x3c is classic even when ENH is set and invokes AUTOSLP.
    await write(dut, 0x130, 0x3c | 0x40 | 0x800)
    await write(dut, 0x000, 3)
    await write(dut, 0x01c, 0x7fff)
    await header(dut, 0x3c)
    await response(dut, 0x3c, [0], enhanced=True)
    flags = await read(dut, 0x01c)
    assert flags & (1 << 2) and flags & (1 << 13), flags
    assert (await read(dut, 0x010)) & 7 == 1


@cocotb.test()
async def parity_framing_lookup_and_response_timeout(dut):
    await start(dut)
    await configure(dut)
    await write(dut, 0x100, 0x15 | 0x40)
    await header(dut, 0x15, bad_parity=True)
    await level(dut, 1, 20)
    flags = await read(dut, 0x01c)
    assert flags & (1 << 4) and not (flags & (1 << 1)), flags
    frame = await read(dut, 0x018)
    assert frame & 0x3fff == pid(0x15) ^ 0x40
    await write(dut, 0x01c, 0x7fff)
    await header(dut, 0x15, bad_stop=True)
    assert (await read(dut, 0x01c)) & (1 << 6)
    assert (await read(dut, 0x018)) & 0xff == pid(0x15) ^ 0x40
    await write(dut, 0x01c, 0x7fff)
    await header(dut, 0x15)
    await level(dut, 1, 500)
    assert (await read(dut, 0x01c)) & (1 << 10)
    # IGNORE is a valid matching mode here and suppresses later entries.
    await write(dut, 0x100, 0x15 | 0xc0)
    await write(dut, 0x110, 0x15 | 0x40)
    await write(dut, 0x01c, 0x7fff)
    await header(dut, 0x15)
    await level(dut, 1, 30)
    frame = await read(dut, 0x018)
    assert frame & 0x3fff == pid(0x15) | (1 << 11) | (3 << 12), frame
    assert (await read(dut, 0x010)) & 7 == 2
    assert not ((await read(dut, 0x01c)) & (1 << 10))


@cocotb.test()
async def publish_checksum_spacing_and_collision(dut):
    await start(dut)
    # One bit of response delay and two bits between bytes.
    await configure(dut, (1 << 8) | (2 << 12))
    ident = 0x15
    data = [0x78, 0x56]
    await write(dut, 0x100, ident | 0x80 | (1 << 8) | 0x800)
    await write(dut, 0x104, 0x12345678)
    monitor = cocotb.start_soon(capture(dut, 3, spacing=2))
    await header(dut, ident)
    observed = await monitor
    expected_checksum = checksum(ident, data, True)
    assert observed == data + [expected_checksum], observed
    await ClockCycles(dut.PCLK, 8)
    assert (await read(dut, 0x01c)) & (1 << 3)
    frame = await read(dut, 0x018)
    assert (frame >> 24) & 15 == 3
    assert (frame >> 16) & 255 == expected_checksum
    # Make a recessive bit read dominant; the transmitter must abort.
    await write(dut, 0x01c, 0x7fff)
    await write(dut, 0x104, 0xff)
    await write(dut, 0x100, ident | 0x80)
    await header(dut, ident)
    for cycle in range(100):
        await RisingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        if int(dut.lin_tx_o.value) == 0:
            break
    else:
        assert False, "no published response"
    await level(dut, 0, 2 * BIT)
    await level(dut, 1, 20)
    assert (await read(dut, 0x01c)) & (1 << 8)


@cocotb.test()
async def idle_timeout_and_wake_zero(dut):
    await start(dut)
    await write(dut, 0x008, 0)
    await write(dut, 0x00c, 1)
    await write(dut, 0x000, 1)
    await ClockCycles(dut.PCLK, 1040)
    assert (await read(dut, 0x010)) & 7 == 1
    assert (await read(dut, 0x01c)) & (1 << 13)
    await write(dut, 0x028, 2)
    assert int(dut.lin_tx_o.value) == 1
    assert not ((await read(dut, 0x010)) & (1 << 5))


@cocotb.test()
async def response_lengths_and_invalid_sync(dut):
    await start(dut)
    await configure(dut)
    for ident, length, enhanced in ((1, 1, False), (0x21, 4, True),
                                     (0x3d, 8, True)):
        data = [((0xf7 + 19 * i) & 255) for i in range(length)]
        await write(dut, 0x100, ident | 0x40 | ((length - 1) << 8) |
                    (0x800 if enhanced else 0))
        await write(dut, 0x01c, 0x7fff)
        await write(dut, 0x02c, 1)
        await header(dut, ident)
        await response(dut, ident, data, enhanced)
        flags = await read(dut, 0x01c)
        assert flags & (1 << 2) and not (flags & (1 << 7)), flags
        assert await read(dut, 0x02c) & 1
        frame = await read(dut, 0x018)
        assert (frame >> 24) & 15 == length + 1
        low = await read(dut, 0x104)
        high = await read(dut, 0x108)
        for i in range(length):
            word = low if i < 4 else high
            assert (word >> (8 * (i % 4))) & 255 == data[i]
    # Five equally spaced sync falls at three cycles per bit measure < 32.
    await write(dut, 0x01c, 0x7fff)
    await level(dut, 0, 13 * BIT)
    await level(dut, 1, BIT)
    for bit in (0, 1, 0, 1, 0, 1, 0, 1, 0, 1):
        await level(dut, bit, 3)
    await level(dut, 1, 20)
    assert (await read(dut, 0x01c)) & (1 << 5)
    assert await read(dut, 0x014) == 24
