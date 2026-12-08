"""Specification-based, port-only tests for the fable LIN responder."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, Timer

CLK_NS = 10
BT = 32


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, unit="ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.lin_rx_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await ClockCycles(dut.PCLK, 4)
    await FallingEdge(dut.PCLK)


async def apb_write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def idle_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = addr
    await ReadOnly()
    return int(dut.PRDATA.value)


async def level(dut, value, cycles):
    dut.lin_rx_i.value = value
    await ClockCycles(dut.PCLK, cycles)
    await FallingEdge(dut.PCLK)


async def byte_field(dut, value, stop=1):
    await level(dut, 0, BT)
    for bit in range(8):
        await level(dut, (value >> bit) & 1, BT)
    await level(dut, stop, BT)


def pid_for(identifier):
    p0 = ((identifier >> 0) ^ (identifier >> 1) ^ (identifier >> 2) ^ (identifier >> 4)) & 1
    p1 = 1 ^ (((identifier >> 1) ^ (identifier >> 3) ^ (identifier >> 4) ^ (identifier >> 5)) & 1)
    return identifier | (p0 << 6) | (p1 << 7)


def checksum(pid, data, enhanced):
    total = pid if enhanced else 0
    for value in data:
        total += value
        if total >= 256:
            total -= 255
    return 255 - total


def word(data):
    result = 0
    for index, value in enumerate(data):
        result |= value << (8 * index)
    return result


async def configure(dut):
    await apb_write(dut, 0x18, BT * 8)
    await apb_write(dut, 0x1c, 96)
    await apb_write(dut, 0x20, 1000)
    await apb_write(dut, 0x28, 4000)
    await apb_write(dut, 0x00, 0x103)


async def header(dut, identifier, parity_flip=0, stop=1):
    await level(dut, 1, BT * 2)
    await level(dut, 0, BT * 13)
    await level(dut, 1, BT)
    await byte_field(dut, 0x55)
    await byte_field(dut, pid_for(identifier) ^ parity_flip, stop)


async def response(dut, identifier, data, enhanced, bad_checksum=False):
    await level(dut, 1, BT)
    for value in data:
        await byte_field(dut, value)
    check = checksum(pid_for(identifier), data, enhanced)
    await byte_field(dut, check ^ (1 if bad_checksum else 0))
    await level(dut, 1, BT)


async def capture_transmission(dut, count):
    # Poll on falling PCLK edges: a valid start must occur within four bit times.
    found = False
    for unused in range(BT * 4):
        await FallingEdge(dut.PCLK)
        if int(dut.lin_tx_o.value) == 0:
            found = True
            break
    assert found, "published response did not start"
    values = []
    for field in range(count):
        value = 0
        for bit in range(10):
            if field == 0 and bit == 0:
                await ClockCycles(dut.PCLK, BT // 2)
            else:
                await ClockCycles(dut.PCLK, BT)
            await Timer(1, unit="ns")
            actual = int(dut.lin_tx_o.value)
            if bit == 0:
                assert actual == 0, "bad transmit start bit"
            elif bit == 9:
                assert actual == 1, "bad transmit stop bit"
            else:
                value |= actual << (bit - 1)
        values.append(value)
    await ClockCycles(dut.PCLK, BT)
    await FallingEdge(dut.PCLK)
    return values


@cocotb.test()
async def reset_and_apb_registers(dut):
    await start(dut)
    resets = [(0x00, 0x132), (0x04, 0), (0x08, 0x30), (0x0c, 0),
              (0x10, 0), (0x14, 0), (0x18, 3333), (0x1c, 2866),
              (0x20, 3800), (0x24, 0), (0x28, 15250), (0x2c, 1200),
              (0x30, 0), (0x34, 0), (0x38, 0), (0x60, 0),
              (0x64, 0), (0x68, 0), (0x6c, 0), (0x70, 0)]
    for addr, expected in resets:
        assert await apb_read(dut, addr) == expected, "reset register mismatch at " + hex(addr)
    for index in range(8):
        assert await apb_read(dut, 0x40 + 4 * index) == 0
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.lin_tx_o.value) == 1
    await apb_write(dut, 0x00, 0xffffffff)
    assert await apb_read(dut, 0x100) == 0x777
    assert await idle_read(dut, 0x103) == 0x777
    await apb_write(dut, 0x10, 0xffffffff)
    assert await apb_read(dut, 0x10) == 0xff03ff
    await apb_write(dut, 0x18, 0)
    assert await apb_read(dut, 0x18) == 96
    await apb_write(dut, 0x1c, 95)
    assert await apb_read(dut, 0x1c) == 96
    await apb_write(dut, 0x20, 0xabcdef12)
    assert await apb_read(dut, 0x20) == 0xef12
    await apb_write(dut, 0x28, 0xabcd1234)
    assert await apb_read(dut, 0x28) == 0x1234
    await apb_write(dut, 0x2c, 0x12345678)
    assert await apb_read(dut, 0x2c) == 0x5678
    await apb_write(dut, 0x38, 0x1234)
    assert await apb_read(dut, 0x38) == 0x34
    for index in range(8):
        await apb_write(dut, 0x40 + 4 * index, 0xfffff000 | (index * 0x123))
        assert await apb_read(dut, 0x40 + 4 * index) == ((index * 0x123) & 0xfff)
    for addr in (0x24, 0x30, 0x68, 0x6c, 0x70, 0x74):
        await apb_write(dut, addr, 0xffffffff)
        assert await apb_read(dut, addr) == 0


@cocotb.test()
async def pending_and_enable(dut):
    await start(dut)
    await apb_write(dut, 0x04, 0x71)
    assert (await apb_read(dut, 0x08) & 0xf00) == 0
    await apb_write(dut, 0x60, 0x12345678)
    await apb_write(dut, 0x64, 0xabcdef01)
    await apb_write(dut, 0x00, 0x133)
    await apb_write(dut, 0x04, 0x53)
    assert (await apb_read(dut, 0x08) & 0xf00) == 0xb00
    await apb_write(dut, 0x60, 0)
    await apb_write(dut, 0x64, 0)
    assert await apb_read(dut, 0x60) == 0x12345678
    assert await apb_read(dut, 0x64) == 0xabcdef01
    await apb_write(dut, 0x04, 2)
    assert (await apb_read(dut, 0x08) & 0x100) == 0
    await apb_write(dut, 0x60, 0xaabbccdd)
    assert await apb_read(dut, 0x60) == 0xaabbccdd
    await apb_write(dut, 0x04, 0x31)
    await apb_write(dut, 0x00, 0x132)
    assert (await apb_read(dut, 0x08) & 0x10f) == 0
    assert await apb_read(dut, 0x60) == 0xaabbccdd


@cocotb.test()
async def filter_sleep_wake_and_interrupt(dut):
    await start(dut)
    await level(dut, 0, 2)
    await level(dut, 1, 12)
    assert (await apb_read(dut, 0x08) & 0x30) == 0x30
    await level(dut, 0, 12)
    assert (await apb_read(dut, 0x08) & 0x30) == 0
    await level(dut, 1, 12)
    assert (await apb_read(dut, 0x08) & 0x30) == 0x30
    await apb_write(dut, 0x2c, 5)
    await apb_write(dut, 0x00, 0x133)
    await apb_write(dut, 0x04, 4)
    assert (await apb_read(dut, 0x08) & 15) == 8
    assert await apb_read(dut, 0x0c) == 0
    await level(dut, 0, 20)
    await level(dut, 1, 12)
    assert (await apb_read(dut, 0x08) & 15) == 0
    assert (await apb_read(dut, 0x0c) & 0x10) != 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, 0x10, 0x10)
    assert int(dut.IRQ.value) == 1
    assert (await apb_read(dut, 0x14) & 0x10) != 0
    await apb_write(dut, 0x0c, 0x10)
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, 0x04, 4)
    await apb_write(dut, 0x04, 8)
    assert (await apb_read(dut, 0x08) & 15) == 0
    assert (await apb_read(dut, 0x0c) & 0x10) == 0


@cocotb.test()
async def subscribed_frames_and_overrun(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x22
    data = [0x12, 0x34, 0xf8, 0x05, 0xa7]
    await apb_write(dut, 0x48, identifier | (1 << 6) | (4 << 8) | (1 << 11))
    await apb_write(dut, 0x4c, identifier | (2 << 6))
    await header(dut, identifier)
    await response(dut, identifier, data, True)
    flags = await apb_read(dut, 0x0c)
    assert (flags & 7) == 7
    assert (flags & 0xff0000) == 0
    assert await apb_read(dut, 0x24) == BT * 8
    assert await apb_read(dut, 0x18) == BT * 8
    assert await apb_read(dut, 0x68) == word(data[:4])
    assert await apb_read(dut, 0x6c) == word(data[4:])
    assert await apb_read(dut, 0x70) == pid_for(identifier) | (5 << 8) | (2 << 12)
    assert (await apb_read(dut, 0x30) & 0xfff) == pid_for(identifier) | (2 << 8) | (1 << 11)
    await header(dut, identifier)
    await response(dut, identifier, [1, 2, 3, 4, 5], True)
    assert (await apb_read(dut, 0x0c) & 0x104) == 0x104
    assert await apb_read(dut, 0x68) == word(data[:4])
    assert await apb_read(dut, 0x6c) == word(data[4:])
    await apb_write(dut, 0x0c, 0x104)
    await header(dut, identifier)
    await response(dut, identifier, [1, 2, 3, 4, 5], True)
    assert await apb_read(dut, 0x68) == 0x04030201
    assert await apb_read(dut, 0x6c) == 5


@cocotb.test()
async def errors_capture_and_timeouts(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x12
    await apb_write(dut, 0x40, identifier | (1 << 6) | (1 << 8))
    await header(dut, identifier)
    await response(dut, identifier, [0xff, 0x11], False, True)
    assert (await apb_read(dut, 0x0c) & (1 << 19)) != 0
    capture = await apb_read(dut, 0x34)
    assert capture == 0x80005024
    assert await apb_read(dut, 0x38) == 1
    await header(dut, identifier, parity_flip=0x40)
    assert (await apb_read(dut, 0x0c) & ((1 << 17) | (1 << 9))) == ((1 << 17) | (1 << 9))
    assert await apb_read(dut, 0x34) == capture
    assert await apb_read(dut, 0x38) == 2
    await apb_write(dut, 0x34, 0x80000000)
    assert await apb_read(dut, 0x34) == (capture & 0x7fffffff)
    await header(dut, identifier, parity_flip=0x80)
    assert await apb_read(dut, 0x34) == 0x80004002
    assert await apb_read(dut, 0x38) == 3
    await apb_write(dut, 0x0c, 0xffffffff)
    await header(dut, identifier)
    await level(dut, 1, 48 * BT)
    assert (await apb_read(dut, 0x0c) & (1 << 6)) != 0
    await apb_write(dut, 0x0c, 0xffffffff)
    await header(dut, identifier)
    await level(dut, 1, BT)
    await byte_field(dut, 0xa5)
    await level(dut, 1, 48 * BT)
    assert (await apb_read(dut, 0x0c) & (1 << 22)) != 0


@cocotb.test()
async def publish_checksum_and_miss(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x22
    data = [0x12, 0x34]
    await apb_write(dut, 0x54, identifier | (2 << 6) | (1 << 8) | (1 << 11))
    await header(dut, identifier)
    assert (await apb_read(dut, 0x0c) & 0x82) == 0x82
    await apb_write(dut, 0x0c, 0xffffffff)
    await apb_write(dut, 0x60, word(data))
    await apb_write(dut, 0x04, 0x51)
    await header(dut, identifier)
    sent = await capture_transmission(dut, 3)
    assert sent == data + [checksum(pid_for(identifier), data, True)]
    assert (await apb_read(dut, 0x0c) & 0x0a) == 0x0a
    assert (await apb_read(dut, 0x0c) & (1 << 20)) == 0
    assert (await apb_read(dut, 0x08) & 0x100) == 0


@cocotb.test()
async def bus_qualification_and_reset(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x60
    dut.PWDATA.value = 0x12345678
    dut.PWRITE.value = 1
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await apb_read(dut, 0x60) == 0
    await apb_write(dut, 0x60, 0x12345678)
    await apb_write(dut, 0x00, 0x133)
    await apb_write(dut, 0x04, 4)
    assert (await apb_read(dut, 0x08) & 15) == 8
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = 0x60
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.lin_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x132
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


@cocotb.test()
async def framing_sync_and_header_timeout(dut):
    await start(dut)
    await configure(dut)
    await header(dut, 0x12, stop=0)
    await level(dut, 1, BT * 2)
    assert (await apb_read(dut, 0x0c) & (1 << 18)) != 0
    assert await apb_read(dut, 0x34) == 0x80004003
    await apb_write(dut, 0x0c, 0xffffffff)
    await apb_write(dut, 0x34, 0x80000000)
    await apb_write(dut, 0x1c, 300)
    await header(dut, 0x12)
    assert (await apb_read(dut, 0x0c) & (1 << 16)) != 0
    assert await apb_read(dut, 0x24) == 256
    assert await apb_read(dut, 0x34) == 0x80003001
    await apb_write(dut, 0x0c, 0xffffffff)
    await apb_write(dut, 0x28, 32)
    await level(dut, 1, BT * 2)
    await level(dut, 0, BT * 16)
    await level(dut, 1, BT)
    assert (await apb_read(dut, 0x0c) & (1 << 21)) != 0


@cocotb.test()
async def diagnostic_classic_sleep(dut):
    await start(dut)
    await configure(dut)
    await apb_write(dut, 0x00, 0x107)
    identifier = 0x3c
    data = [0, 0xff, 0x10, 0x20, 0x30, 0x40, 0x50, 0x60]
    await apb_write(dut, 0x44, identifier | (1 << 6) | (1 << 11))
    await header(dut, identifier)
    await response(dut, identifier, data, False)
    assert (await apb_read(dut, 0x0c) & 0x27) == 0x27
    assert (await apb_read(dut, 0x08) & 15) == 8
    assert await apb_read(dut, 0x68) == word(data[:4])
    assert await apb_read(dut, 0x6c) == word(data[4:])
    assert await apb_read(dut, 0x70) == pid_for(identifier) | (8 << 8) | (1 << 12)


@cocotb.test()
async def publish_readback_bit_error(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x22
    await apb_write(dut, 0x40, identifier | (2 << 6))
    await apb_write(dut, 0x60, 0xff)
    await apb_write(dut, 0x04, 1)
    await header(dut, identifier)
    found = False
    for unused in range(BT * 4):
        await FallingEdge(dut.PCLK)
        if int(dut.lin_tx_o.value) == 0:
            found = True
            break
    assert found, "published response did not start"
    await level(dut, 0, BT * 3)
    await level(dut, 1, BT * 12)
    assert (await apb_read(dut, 0x0c) & (1 << 20)) != 0
    assert (await apb_read(dut, 0x0c) & (1 << 3)) == 0
    assert (await apb_read(dut, 0x08) & 0x100) != 0
    assert await apb_read(dut, 0x34) == 0x80007105
    assert int(dut.lin_tx_o.value) == 1
