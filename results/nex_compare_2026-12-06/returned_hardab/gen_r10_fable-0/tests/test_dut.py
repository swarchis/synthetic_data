"""Specification-only tests for the fable LIN responder."""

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


async def configure(dut):
    await write(dut, 0x08, BIT)
    await write(dut, 0x0c, 0x0e10)
    await write(dut, 0x10, 11 * BIT)
    await write(dut, 0x14, 0)
    await write(dut, 0x00, 3)


async def capture(dut, count):
    # Detect the first start edge, then sample each bit at its start.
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
    return result


@cocotb.test()
async def registers_and_apb(dut):
    await start(dut)
    defaults = {0x00: 0, 0x04: 0x10, 0x08: 0x68, 0x0c: 0xe10,
                0x10: 0x478, 0x14: 0, 0x18: 0x03e801f4, 0x1c: 0,
                0x20: 0, 0x24: 0, 0x28: 0, 0x2c: 0, 0x30: 0,
                0x34: 0, 0x38: 0, 0x3c: 0, 0x40: 0, 0x44: 0}
    for addr, expected in defaults.items():
        assert await read(dut, addr) == expected, (addr, expected)
    assert int(dut.lin_tx_o.value) == 1 and int(dut.IRQ.value) == 0
    rw = {0x08: 0xff, 0x0c: 0x1fff, 0x10: 0xfff, 0x14: 0x3fff,
          0x18: 0x0fff0fff, 0x24: 0x1ffff, 0x38: 0xffffffff,
          0x3c: 0xffffffff}
    for i in range(8):
        rw[0x60 + 4 * i] = 0xfff
    for addr, mask in rw.items():
        for value in (0xffffffff, 0xa5c3695a, 0):
            await write(dut, addr, value)
            assert await read(dut, addr) == value & mask, (addr, value)
    await write(dut, 0x1008, 0x123456ab)
    assert await read(dut, 0x0b) == 0xab
    await write(dut, 0x00, 0xfffffffe)
    assert await read(dut, 0) == 0xe
    for addr in (0x04, 0x28, 0x2c, 0x30, 0x34, 0x40, 0x44, 0x58, 0x80):
        old = await read(dut, addr)
        await write(dut, addr, 0xffffffff)
        assert await read(dut, addr) == old, addr
    # No access phase: setup and unselected accesses must not modify BAUD.
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 8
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
    assert await read(dut, 8) == 0xab
    # Reset is asynchronous and clears writable state without another edge.
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = 8
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x68
    assert int(dut.lin_tx_o.value) == 1 and int(dut.IRQ.value) == 0


@cocotb.test()
async def commands_filter_and_irq(dut):
    await start(dut)
    await write(dut, 0x1c, 3)
    assert (await read(dut, 4)) & 0x20
    await write(dut, 0x1c, 2)
    assert not ((await read(dut, 4)) & 0x20)
    # A short pulse is rejected by a length-three filter even when disabled.
    await write(dut, 0x0c, 3)
    await level(dut, 0, 2)
    await level(dut, 1, 10)
    assert (await read(dut, 4)) & 0x10
    await write(dut, 0x0c, 0)
    await write(dut, 0x10, 20)
    await write(dut, 0x14, 30)
    await write(dut, 0x24, 1 | (1 << 9))
    await write(dut, 0, 1)
    await level(dut, 0, 60)
    flags = await read(dut, 0x20)
    assert flags & 1 and flags & (1 << 9), flags
    assert await read(dut, 0x28) == flags & (1 | (1 << 9))
    assert int(dut.IRQ.value) == 1
    await level(dut, 1, 10)
    await write(dut, 0x20, 1)
    assert (await read(dut, 0x20)) & (1 << 9)
    await write(dut, 0x20, 1 << 9)
    await ClockCycles(dut.PCLK, 3)
    assert await read(dut, 0x28) == 0 and int(dut.IRQ.value) == 0
    # Sleep and a self-generated wake pulse; pulse remains active for WUPLEN+1.
    await write(dut, 0x18, (12 << 16) | 4)
    await write(dut, 0x1c, 0x10)
    assert (await read(dut, 4)) & 15 == 9
    await write(dut, 0x1c, 0x20)
    assert int(dut.lin_tx_o.value) == 0
    await ClockCycles(dut.PCLK, 20)
    assert int(dut.lin_tx_o.value) == 1
    assert (await read(dut, 0x20)) & (1 << 15)
    assert (await read(dut, 4)) & 15 == 0


@cocotb.test()
async def receive_checksums_overrun_and_sleep(dut):
    await start(dut)
    await configure(dut)
    ident = 0x15
    # Entry 3 must beat entry 6 on a duplicate identifier.
    await write(dut, 0x6c, ident | 0x40 | (1 << 8))
    await write(dut, 0x78, ident | 0x40)
    await header(dut, ident)
    await response(dut, ident, [0xf8, 0x20])
    assert await read(dut, 0x08) == BIT
    assert await read(dut, 0x30) == 8 * BIT
    assert await read(dut, 0x2c) == pid(ident)
    assert await read(dut, 0x34) == (ident | (1 << 8) | (3 << 12))
    assert await read(dut, 0x40) == 0x20f8
    assert (await read(dut, 0x20)) & 7 == 7
    assert (await read(dut, 4)) & 0x40
    # A bad enhanced checksum cannot commit or change the stored buffer.
    await write(dut, 0x20, 0x1ffff)
    await write(dut, 0x6c, ident | 0x40 | 0x800)
    await header(dut, ident)
    await response(dut, ident, [0x81], enhanced=True, bad_checksum=True)
    flags = await read(dut, 0x20)
    assert flags & (1 << 7) and not (flags & (1 << 2)), flags
    assert await read(dut, 0x40) == 0x20f8
    # LOCK blocks an overrun, but clearing it permits a replacement.
    await write(dut, 0, 0xb)
    await write(dut, 0x20, 0x1ffff)
    await header(dut, ident)
    await response(dut, ident, [0x33], enhanced=True)
    flags = await read(dut, 0x20)
    assert flags & (1 << 12) and not (flags & (1 << 2))
    assert await read(dut, 0x40) == 0x20f8
    await write(dut, 0, 3)
    await write(dut, 0x20, 0x1ffff)
    await header(dut, ident)
    await response(dut, ident, [0x66], enhanced=True)
    flags = await read(dut, 0x20)
    assert flags & (1 << 12) and flags & (1 << 2)
    assert await read(dut, 0x40) == 0x2066
    await write(dut, 0x1c, 4)
    assert not ((await read(dut, 4)) & 0x40)
    # Diagnostic IDs always use classic checksum, even with ENH set.
    await write(dut, 0x6c, 0x3c | 0x40 | 0x800)
    await write(dut, 0, 7)
    await write(dut, 0x20, 0x1ffff)
    await header(dut, 0x3c)
    await response(dut, 0x3c, [0], enhanced=True)
    assert (await read(dut, 0x20)) & (1 << 14)
    assert (await read(dut, 4)) & 15 == 9


@cocotb.test()
async def parity_framing_timeouts_and_txmiss(dut):
    await start(dut)
    await configure(dut)
    await write(dut, 0x60, 0x15 | 0x40)
    await header(dut, 0x15, bad_parity=True)
    await level(dut, 1, 20)
    assert (await read(dut, 0x20)) & (1 << 5)
    assert await read(dut, 0x2c) == (pid(0x15) ^ 0x40)
    await write(dut, 0x20, 0x1ffff)
    await header(dut, 0x15, bad_stop=True)
    assert (await read(dut, 0x20)) & (1 << 6)
    await write(dut, 0x20, 0x1ffff)
    await header(dut, 0x15)
    await level(dut, 1, 500)
    assert (await read(dut, 0x20)) & (1 << 11)
    await write(dut, 0x20, 0x1ffff)
    await header(dut, 0x15)
    await byte_on_bus(dut, 0x42)
    await level(dut, 1, 500)
    assert (await read(dut, 0x20)) & (1 << 10)
    await write(dut, 0x60, 0x15 | 0x80)
    await write(dut, 0x20, 0x1ffff)
    await header(dut, 0x15)
    await level(dut, 1, 20)
    assert (await read(dut, 0x20)) & (1 << 13)


@cocotb.test()
async def publish_and_bit_error(dut):
    await start(dut)
    await configure(dut)
    ident = 0x15
    data = [0x78, 0x56]
    await write(dut, 0x60, ident | 0x80 | (1 << 8) | 0x800)
    await write(dut, 0x38, 0x12345678)
    await write(dut, 0x1c, 1)
    monitor = cocotb.start_soon(capture(dut, 3))
    await header(dut, ident)
    observed = await monitor
    assert observed == data + [checksum(ident, data, True)], observed
    await ClockCycles(dut.PCLK, 8)
    assert (await read(dut, 0x20)) & (1 << 3)
    assert not ((await read(dut, 4)) & 0x20)
    # Dominant external drive conflicts with a transmitted recessive data bit.
    await write(dut, 0x20, 0x1ffff)
    await write(dut, 0x38, 0xff)
    await write(dut, 0x60, ident | 0x80)
    await write(dut, 0x1c, 1)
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
    assert (await read(dut, 0x20)) & (1 << 8)


@cocotb.test()
async def response_lengths_and_invalid_sync(dut):
    await start(dut)
    await configure(dut)
    # Exercise minimum, intermediate and maximum lengths, including both
    # diagnostic identifiers, with carry-heavy checksum data.
    for ident, length, enhanced in ((1, 1, False), (0x21, 4, True),
                                     (0x3d, 8, True)):
        data = [((0xf7 + 19 * i) & 255) for i in range(length)]
        await write(dut, 0x60, ident | 0x40 | ((length - 1) << 8) |
                    (0x800 if enhanced else 0))
        await write(dut, 0x20, 0x1ffff)
        await write(dut, 0x1c, 4)
        await header(dut, ident)
        await response(dut, ident, data, enhanced)
        flags = await read(dut, 0x20)
        assert flags & (1 << 2) and not (flags & (1 << 7)), flags
        assert await read(dut, 0x34) == ident | ((length - 1) << 8)
        low = await read(dut, 0x40)
        high = await read(dut, 0x44)
        for i in range(length):
            word = low if i < 4 else high
            assert (word >> (8 * (i % 4))) & 255 == data[i]
    # A regular 0x55 sync with a six-cycle bit is outside the supported range.
    await write(dut, 0x20, 0x1ffff)
    await level(dut, 0, 13 * BIT)
    await level(dut, 1, BIT)
    for bit in (0, 1, 0, 1, 0, 1, 0, 1, 0, 1):
        await level(dut, bit, 6)
    await level(dut, 1, 20)
    assert (await read(dut, 0x20)) & (1 << 4)
    assert await read(dut, 0x08) == BIT
