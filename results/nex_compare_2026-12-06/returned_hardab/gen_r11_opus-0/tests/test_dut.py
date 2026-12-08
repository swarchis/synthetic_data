"""Specification-based, port-only tests for the opus LIN responder."""
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, Timer

CLK_NS = 10
BT = 32


async def start(dut):
    cococlock = Clock(dut.PCLK, CLK_NS, unit="ns")
    cocotb.start_soon(cococlock.start())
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
    value = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    return value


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
        if total > 255:
            total -= 255
    return 255 - total


def word(data):
    result = 0
    for index, value in enumerate(data):
        result |= value << (8 * index)
    return result


async def configure(dut):
    await apb_write(dut, 0x04, BT)
    await apb_write(dut, 0x08, 48)
    await apb_write(dut, 0x00, 0x101)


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
    resets = [(0x00, 0x130), (0x04, 833), (0x08, 48), (0x0c, 0x10000960),
              (0x10, 0), (0x14, 0x10), (0x18, 0), (0x1c, 0),
              (0x20, 0), (0x24, 0), (0x28, 0), (0x2c, 0),
              (0x30, 0), (0x34, 0), (0x38, 0), (0x3c, 0), (0x40, 0)]
    for addr, expected in resets:
        assert await apb_read(dut, addr) == expected, "reset register mismatch at " + hex(addr)
    for index in range(8):
        assert await apb_read(dut, 0x80 + 4 * index) == 0
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.lin_tx_o.value) == 1
    await apb_write(dut, 0x00, 0xffffffff)
    assert await apb_read(dut, 0x1000) == 0x7f3
    assert await idle_read(dut, 0x1003) == 0x7f3
    assert await apb_read(dut, 0x100) == 0
    await apb_write(dut, 0x04, 0)
    assert await apb_read(dut, 0x04) == 24
    await apb_write(dut, 0x04, 0xfffffabc)
    assert await apb_read(dut, 0x04) == 0xabc
    await apb_write(dut, 0x08, 0xabcdef12)
    assert await apb_read(dut, 0x08) == 0x12
    await apb_write(dut, 0x0c, 0x0001000a)
    assert await apb_read(dut, 0x0c) == 0x0020000a
    await apb_write(dut, 0x1c, 0xffffffff)
    assert await apb_read(dut, 0x1c) == 0xff7f
    await apb_write(dut, 0x2c, 0xffffffff)
    assert await apb_read(dut, 0x2c) == 0x71
    for index in range(8):
        value = 0xffff0000 | (index * 0x2317)
        await apb_write(dut, 0x80 + 4 * index, value)
        assert await apb_read(dut, 0x80 + 4 * index) == (value & 0xf33f)
    for addr in (0x20, 0x24, 0x38, 0x3c, 0x40, 0x44):
        await apb_write(dut, addr, 0xffffffff)
        assert await apb_read(dut, addr) == 0
    await apb_write(dut, 0x30, 0x12345678)
    await apb_write(dut, 0x34, 0xabcdef01)
    assert await apb_read(dut, 0x30) == 0x12345678
    assert await apb_read(dut, 0x34) == 0xabcdef01


@cocotb.test()
async def filter_sleep_wakeup_and_irq(dut):
    await start(dut)
    await level(dut, 0, 2)
    await level(dut, 1, 12)
    assert (await apb_read(dut, 0x14) & 0x10) == 0x10
    await level(dut, 0, 12)
    assert (await apb_read(dut, 0x14) & 0x10) == 0
    await level(dut, 1, 12)
    assert (await apb_read(dut, 0x14) & 0x10) == 0x10
    await apb_write(dut, 0x0c, (32 << 16) | 8)
    await apb_write(dut, 0x00, 0x131)
    await apb_write(dut, 0x10, 1)
    assert (await apb_read(dut, 0x14) & 7) == 7
    assert (await apb_read(dut, 0x18) & 0x10) != 0
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, 0x1c, 0x10)
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, 0x18, 0x10)
    assert int(dut.IRQ.value) == 0
    await level(dut, 0, 20)
    await level(dut, 1, 15)
    assert (await apb_read(dut, 0x14) & 7) == 0
    assert (await apb_read(dut, 0x18) & 0x20) != 0
    await apb_write(dut, 0x18, 0xffffffff)
    await apb_write(dut, 0x10, 1)
    assert (await apb_read(dut, 0x14) & 7) == 7
    await apb_write(dut, 0x10, 2)
    await ClockCycles(dut.PCLK, 60)
    await FallingEdge(dut.PCLK)
    assert int(dut.lin_tx_o.value) == 1
    assert (await apb_read(dut, 0x14) & 15) == 0
    assert (await apb_read(dut, 0x18) & 0x20) == 0


@cocotb.test()
async def subscribed_frames_overrun_and_priority(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x22
    data = [0x12, 0x34, 0xf8, 0x05, 0xa7]
    await apb_write(dut, 0x88, identifier | (2 << 8) | (4 << 12) | (1 << 15))
    await apb_write(dut, 0x8c, identifier | (1 << 8))
    await header(dut, identifier)
    await response(dut, identifier, data, True)
    flags = await apb_read(dut, 0x18)
    assert (flags & 7) == 7
    assert (flags & 0xff00) == 0
    assert await apb_read(dut, 0x20) == (BT * 8 << 16) | BT
    assert await apb_read(dut, 0x24) == pid_for(identifier) | (2 << 8) | (2 << 12)
    assert await apb_read(dut, 0x38) == word(data[:4])
    assert await apb_read(dut, 0x3c) == word(data[4:])
    assert await apb_read(dut, 0x40) == pid_for(identifier) | (5 << 8)
    await header(dut, identifier)
    await response(dut, identifier, [1, 2, 3, 4, 5], True)
    assert (await apb_read(dut, 0x18) & 0x44) == 0x44
    assert await apb_read(dut, 0x38) == 0x04030201
    assert await apb_read(dut, 0x3c) == 5
    await apb_write(dut, 0x18, 0x44)
    await header(dut, identifier)
    await response(dut, identifier, data, True)
    assert (await apb_read(dut, 0x18) & 0x44) == 4


@cocotb.test()
async def checksum_parity_capture_and_timeout(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x12
    await apb_write(dut, 0x80, identifier | (2 << 8) | (1 << 12))
    await header(dut, identifier)
    await response(dut, identifier, [0xff, 0x11], False, True)
    assert (await apb_read(dut, 0x18) & (1 << 11)) != 0
    assert await idle_read(dut, 0x28) == 0x10024
    await header(dut, identifier, parity_flip=0x40)
    assert (await apb_read(dut, 0x18) & (1 << 8)) != 0
    assert await idle_read(dut, 0x28) == 0x30024
    assert await apb_read(dut, 0x28) == 0x30024
    assert await apb_read(dut, 0x28) == 0
    await header(dut, identifier, parity_flip=0x80)
    assert await apb_read(dut, 0x28) == 0x100f1
    await apb_write(dut, 0x18, 0xffffffff)
    await header(dut, identifier)
    await level(dut, 1, 48 * BT)
    assert (await apb_read(dut, 0x18) & (1 << 14)) != 0
    assert await apb_read(dut, 0x28) == 0x10007
    await apb_write(dut, 0x18, 0xffffffff)
    await header(dut, identifier)
    await level(dut, 1, BT)
    await byte_field(dut, 0xa5)
    await level(dut, 1, 48 * BT)
    assert (await apb_read(dut, 0x18) & (1 << 14)) != 0
    assert await apb_read(dut, 0x28) == 0x10017


@cocotb.test()
async def publish_checksum_and_unarmed(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x22
    data = [0x12, 0x34]
    await apb_write(dut, 0x94, identifier | (1 << 8) | (1 << 12) | (1 << 15))
    await header(dut, identifier)
    assert (await apb_read(dut, 0x18) & 3) == 3
    assert await apb_read(dut, 0x24) == pid_for(identifier) | (5 << 8) | (3 << 12)
    await apb_write(dut, 0x18, 0xffffffff)
    await apb_write(dut, 0x30, word(data))
    await apb_write(dut, 0x2c, 0x51)
    await header(dut, identifier)
    sent = await capture_transmission(dut, 3)
    assert sent == data + [checksum(pid_for(identifier), data, True)]
    assert (await apb_read(dut, 0x18) & 0x0a) == 0x0a
    assert (await apb_read(dut, 0x18) & (1 << 12)) == 0
    assert (await apb_read(dut, 0x2c) & 1) == 0
    assert await apb_read(dut, 0x24) == pid_for(identifier) | (5 << 8) | (1 << 12)


@cocotb.test()
async def diagnostic_sleep_frame(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x3c
    data = [0x00, 0xff, 0x10, 0x20, 0x30, 0x40, 0x50, 0x60]
    await header(dut, identifier)
    await response(dut, identifier, data, False)
    assert (await apb_read(dut, 0x18) & 0x17) == 0x17
    assert (await apb_read(dut, 0x14) & 7) == 7
    assert await apb_read(dut, 0x24) == pid_for(identifier) | (2 << 12) | (1 << 14)
    assert await apb_read(dut, 0x38) == word(data[:4])
    assert await apb_read(dut, 0x3c) == word(data[4:])
    assert await apb_read(dut, 0x40) == pid_for(identifier) | (8 << 8)


@cocotb.test()
async def bus_qualification_and_reset(dut):
    await start(dut)
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0x30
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
    assert await apb_read(dut, 0x30) == 0
    await apb_write(dut, 0x30, 0x12345678)
    await apb_write(dut, 0x00, 0x131)
    await apb_write(dut, 0x10, 1)
    assert (await apb_read(dut, 0x14) & 7) == 7
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 0
    dut.PADDR.value = 0x30
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.lin_tx_o.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x130
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


@cocotb.test()
async def framing_sync_and_header_timeout(dut):
    await start(dut)
    await configure(dut)
    await header(dut, 0x12, stop=0)
    await level(dut, 1, BT * 2)
    assert (await apb_read(dut, 0x18) & (1 << 10)) != 0
    assert await apb_read(dut, 0x28) == 0x100f3
    await apb_write(dut, 0x18, 0xffffffff)
    await apb_write(dut, 0x04, 28)
    await header(dut, 0x12)
    assert (await apb_read(dut, 0x18) & (1 << 9)) != 0
    assert (await apb_read(dut, 0x20) >> 16) == 256
    assert await apb_read(dut, 0x28) == 0x100f2
    await apb_write(dut, 0x18, 0xffffffff)
    await apb_write(dut, 0x04, BT)
    await apb_write(dut, 0x08, 2)
    await level(dut, 1, BT * 2)
    await level(dut, 0, BT * 16)
    await level(dut, 1, BT)
    assert (await apb_read(dut, 0x18) & (1 << 13)) != 0
    assert await apb_read(dut, 0x28) == 0x100f6


@cocotb.test()
async def publish_readback_bit_error(dut):
    await start(dut)
    await configure(dut)
    identifier = 0x22
    await apb_write(dut, 0x80, identifier | (1 << 8))
    await apb_write(dut, 0x30, 0xff)
    await apb_write(dut, 0x2c, 1)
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
    assert (await apb_read(dut, 0x18) & (1 << 12)) != 0
    assert (await apb_read(dut, 0x18) & (1 << 3)) == 0
    assert (await apb_read(dut, 0x2c) & 1) != 0
    assert await apb_read(dut, 0x28) == 0x10005
    assert int(dut.lin_tx_o.value) == 1
