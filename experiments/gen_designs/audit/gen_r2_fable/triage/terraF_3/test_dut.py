import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer


async def start(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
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
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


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
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def wait_status(dut, mask, value, limit=2000):
    for _ in range(limit):
        status = await peek(dut, 0x04)
        if status & mask == value:
            return status
    assert False, "status wait timed out"


async def wait_done(dut, limit=2000):
    await wait_status(dut, 1, 0, limit)
    await ClockCycles(dut.PCLK, 3)


def bits_of(value, count):
    return [(value >> i) & 1 for i in range(count - 1, -1, -1)]


async def serial_monitor(dut, result, receive_bytes=None, prefix=8):
    previous_cs = int(dut.cs_n_o.value)
    previous_sck = int(dut.sck_o.value)
    current = None
    while not result["stop"]:
        await RisingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        cs = int(dut.cs_n_o.value)
        sck = int(dut.sck_o.value)
        if previous_cs == 1 and cs == 0:
            current = []
        if cs == 0 and current is not None:
            if previous_sck == 1 and sck == 0 and receive_bytes is not None:
                index = len(current) - prefix
                if 0 <= index < len(receive_bytes) * 8:
                    byte = receive_bytes[index // 8]
                    dut.miso_i.value = (byte >> (7 - index % 8)) & 1
            if previous_sck == 0 and sck == 1:
                current.append(int(dut.mosi_o.value))
        if previous_cs == 0 and cs == 1 and current is not None:
            result["frames"].append(current)
            current = None
        previous_cs = cs
        previous_sck = sck


@cocotb.test()
async def registers_and_interrupts(dut):
    await start(dut)
    defaults = {
        0x00: 0, 0x04: 0x05000000, 0x08: 3,
        0x0C: 0x00030101, 0x10: 0, 0x14: 0,
        0x18: 0, 0x1C: 0, 0x20: 0, 0x24: 0,
        0x28: 0, 0x2C: 0, 0x30: 0x00100005,
        0x34: 0x0000000F, 0x38: 0, 0x3C: 6,
        0x40: 0, 0x44: 0x10, 0x48: 0,
    }
    for addr, expected in defaults.items():
        assert await peek(dut, addr) == expected, (addr, expected)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0

    masks = {
        0x08: 0x000003FF,
        0x0C: 0x00FF0F0F,
        0x14: 0xFFFFFFFF,
        0x18: 0x0000FFFF,
        0x28: 0x000F0F0F,
        0x30: 0x00FF07FF,
        0x34: 0xFFFF01FF,
        0x3C: 0x000000FF,
        0x40: 0x0000003F,
    }
    for addr, mask in masks.items():
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == mask, addr
        await write(dut, addr, 0xA5963C69)
        assert await peek(dut, addr) == (0xA5963C69 & mask), addr

    await write(dut, 0xABC0100B, 0x123)
    assert await peek(dut, 0x08) == 0x123
    assert await peek(dut, 0xFFF00009) == 0x123
    await write(dut, 0x4C, 0xFFFFFFFF)
    assert await peek(dut, 0x4C) == 0
    await write(dut, 0x04, 0xFFFFFFFF)
    assert (await peek(dut, 0x04)) & 0xFF000000 == 0x05000000

    await write(dut, 0x00, 0xFFFFFFFF)
    assert await peek(dut, 0x00) == 7
    await write(dut, 0x00, 0)
    await write(dut, 0x10, 0x12345)
    assert await peek(dut, 0x10) == 0
    assert (await peek(dut, 0x2C)) & 3 == 2
    assert (await peek(dut, 0x44)) & 2

    await write(dut, 0x40, 2)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, 0x48) == 2
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x44, 0x3F)
    assert (await peek(dut, 0x44)) & 2
    await write(dut, 0x2C, 2)
    await ClockCycles(dut.PCLK, 2)
    assert await peek(dut, 0x2C) == 0
    assert await peek(dut, 0x48) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def fifo_levels_and_errors(dut):
    await start(dut)
    await write(dut, 0x28, 3)
    assert (await peek(dut, 0x44)) & 0x10
    for i in range(8):
        await write(dut, 0x20, 0x80 + i)
        status = await peek(dut, 0x04)
        assert (status >> 16) & 15 == i + 1
        assert bool(status & (1 << 25)) == (i == 7)
        assert bool((await peek(dut, 0x44)) & 0x10) == (i + 1 <= 3)
    assert await peek(dut, 0x20) == 0
    await write(dut, 0x20, 0x55)
    assert (await peek(dut, 0x2C)) & 4
    assert ((await peek(dut, 0x04)) >> 16) & 15 == 8
    assert await peek(dut, 0x24) == 0
    assert await read(dut, 0x24) == 0
    assert (await peek(dut, 0x2C)) & 0x0C == 0x0C
    await write(dut, 0x2C, 4)
    assert (await peek(dut, 0x2C)) & 0x0C == 8
    await write(dut, 0x00, 0x600)
    assert await peek(dut, 0x00) == 0
    status = await peek(dut, 0x04)
    assert (status >> 16) & 0xFF == 0
    assert status & 0x05000000 == 0x05000000
    await write(dut, 0x2C, 0x3F)
    assert await peek(dut, 0x2C) == 0


@cocotb.test()
async def exact_frame_timing(dut):
    await start(dut)
    await write(dut, 0x08, 1)
    await write(dut, 0x0C, (5 << 16) | (3 << 8) | 2)
    await write(dut, 0x14, 0xA1B2C3D4)
    await write(dut, 0x18, 0)
    await write(dut, 0x00, 3)
    await ClockCycles(dut.PCLK, 3)
    cmd = 0xA6 | (1 << 8) | (3 << 10)
    await write(dut, 0x10, cmd)
    dut.PADDR.value = 0x04

    sequence = []
    for _ in range(3):
        sequence.append((1, 0, 1, 0))
    fields = [
        (0, bits_of(0xA6, 8)),
        (1, bits_of(0xB2C3D4, 24)),
        (2, [0, 0, 0]),
    ]
    for phase, field_bits in fields:
        for bit in field_bits:
            for _ in range(2):
                sequence.append((2, phase, 0, bit))
            for _ in range(2):
                sequence.append((3, phase, 1, bit))
    for _ in range(4):
        sequence.append((6, 2, 1, 0))

    for index, expected in enumerate(sequence):
        await RisingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        status = int(dut.PRDATA.value)
        state = (status >> 8) & 7
        phase = (status >> 12) & 3
        observed = (state, phase, int(dut.sck_o.value), int(dut.mosi_o.value))
        assert observed == expected, (index, observed, expected)
        assert int(dut.cs_n_o.value) == 0
        assert status & 3 == 3

    await RisingEdge(dut.PCLK)
    await Timer(1, unit="ns")
    status = int(dut.PRDATA.value)
    assert int(dut.cs_n_o.value) == 1
    assert (status >> 8) & 7 == 0
    assert status & 1 == 0
    assert status & 4
    await ClockCycles(dut.PCLK, 7)
    assert (await peek(dut, 0x04)) & 4 == 0
    assert (await peek(dut, 0x44)) & 1


@cocotb.test()
async def serial_write_wren_and_latching(dut):
    await start(dut)
    await write(dut, 0x08, 2)
    await write(dut, 0x0C, 0x00020000)
    await write(dut, 0x3C, 0x50)
    await write(dut, 0x14, 0x89ABCDEF)
    await write(dut, 0x18, 3)
    for byte in (0x96, 0x01, 0xE7):
        await write(dut, 0x20, byte)
    await write(dut, 0x00, 1)
    result = {"frames": [], "stop": False}
    monitor = cocotb.start_soon(serial_monitor(dut, result))
    cmd = 0x32 | (2 << 8) | (4 << 10) | (1 << 14) | (1 << 16)
    await write(dut, 0x10, cmd)
    await write(dut, 0x14, 0x12345678)
    await write(dut, 0x18, 1)
    await write(dut, 0x10, 0xFF)
    assert await peek(dut, 0x10) == cmd
    assert (await peek(dut, 0x2C)) & 1
    await wait_done(dut)
    result["stop"] = True
    await monitor
    expected = bits_of(0x32, 8) + bits_of(0x89ABCDEF, 32)
    expected += [0] * 4
    for byte in (0x96, 0x01, 0xE7):
        expected += bits_of(byte, 8)
    assert result["frames"] == [bits_of(0x50, 8), expected]
    assert await peek(dut, 0x1C) == 0
    assert ((await peek(dut, 0x04)) >> 16) & 15 == 0
    assert (await peek(dut, 0x44)) & 1


@cocotb.test()
async def receive_bytes_and_fifo_order(dut):
    await start(dut)
    await write(dut, 0x08, 4 | (2 << 8))
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 4)
    await write(dut, 0x28, 2 << 8)
    await write(dut, 0x00, 1)
    data = [0xA5, 0x3C, 0x81, 0x7E]
    result = {"frames": [], "stop": False}
    monitor = cocotb.start_soon(serial_monitor(dut, result, data, 8))
    await write(dut, 0x10, 0x9F)
    await wait_done(dut)
    result["stop"] = True
    await monitor
    assert result["frames"] == [bits_of(0x9F, 8) + [0] * 32]
    status = await peek(dut, 0x04)
    assert (status >> 20) & 15 == 4
    assert (await peek(dut, 0x44)) & 0x20
    for index, byte in enumerate(data):
        assert await peek(dut, 0x24) == byte
        assert await peek(dut, 0x24) == byte
        assert await read(dut, 0x24) == byte
        assert ((await peek(dut, 0x04)) >> 20) & 15 == 3 - index
    assert (await peek(dut, 0x44)) & 0x20 == 0
    assert await peek(dut, 0x2C) == 0


@cocotb.test()
async def stalls_and_abort(dut):
    await start(dut)
    await write(dut, 0x08, 1)
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 2)
    await write(dut, 0x28, 2 << 16)
    await write(dut, 0x00, 1)
    await write(dut, 0x10, 0x02 | (1 << 14))
    await ClockCycles(dut.PCLK, 20)
    status = await peek(dut, 0x04)
    assert status & 1
    assert (status >> 8) & 7 == 0
    assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x20, 0x12)
    await ClockCycles(dut.PCLK, 10)
    assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x20, 0x34)
    await wait_done(dut)
    assert await peek(dut, 0x1C) == 0

    await write(dut, 0x28, 0)
    await write(dut, 0x18, 1)
    await write(dut, 0x10, 0x02 | (1 << 14))
    await wait_status(dut, 7 << 8, 4 << 8)
    assert int(dut.cs_n_o.value) == 0
    assert await peek(dut, 0x1C) == 1
    assert (await peek(dut, 0x2C)) & 0x10 == 0
    await write(dut, 0x20, 0xA7)
    await wait_done(dut)
    assert await peek(dut, 0x1C) == 0

    await write(dut, 0x44, 0x3F)
    await write(dut, 0x00, 5)
    await write(dut, 0x10, 0x02 | (1 << 14))
    await wait_done(dut)
    assert (await peek(dut, 0x2C)) & 0x10
    assert (await peek(dut, 0x44)) & 8
    assert await peek(dut, 0x1C) == 1

    await write(dut, 0x2C, 0x3F)
    await write(dut, 0x44, 0x3F)
    await write(dut, 0x00, 1)
    await write(dut, 0x28, 3 << 16)
    await write(dut, 0x10, 0x02 | (1 << 14))
    await write(dut, 0x00, 0x100)
    await wait_done(dut)
    assert (await peek(dut, 0x44)) & 8
    assert int(dut.cs_n_o.value) == 1


@cocotb.test()
async def receive_full_stall(dut):
    await start(dut)
    dut.miso_i.value = 1
    await write(dut, 0x08, 2)
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 9)
    await write(dut, 0x00, 1)
    await write(dut, 0x10, 0x03)
    await wait_status(dut, 7 << 8, 5 << 8)
    assert await peek(dut, 0x1C) == 1
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 8
    assert (await peek(dut, 0x2C)) & 0x20 == 0
    assert await read(dut, 0x24) == 0xFF
    await wait_done(dut)
    assert await peek(dut, 0x1C) == 0
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 8
    for _ in range(8):
        assert await read(dut, 0x24) == 0xFF

    await write(dut, 0x18, 9)
    await write(dut, 0x00, 5)
    await write(dut, 0x10, 0x03)
    await wait_done(dut)
    assert (await peek(dut, 0x2C)) & 0x20
    assert (await peek(dut, 0x44)) & 8
    assert await peek(dut, 0x1C) == 1
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 8


@cocotb.test()
async def polling_success_and_timeout(dut):
    await start(dut)
    await write(dut, 0x08, 2)
    await write(dut, 0x0C, 0)
    await write(dut, 0x30, 0x00000335)
    await write(dut, 0x34, (4 << 16) | (1 << 8))
    await write(dut, 0x18, 0)
    await write(dut, 0x00, 1)
    result = {"frames": [], "stop": False}
    monitor = cocotb.start_soon(serial_monitor(dut, result))
    await write(dut, 0x10, 0x9F | (1 << 15))
    await wait_done(dut)
    result["stop"] = True
    await monitor
    assert result["frames"] == [
        bits_of(0x9F, 8),
        bits_of(0x35, 8) + [0] * 8,
    ]
    poll = await peek(dut, 0x38)
    assert poll & 0xFFFF == 0x0100
    assert poll >> 16 == 3
    assert (await peek(dut, 0x44)) & 1
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 0

    await write(dut, 0x44, 0x3F)
    dut.miso_i.value = 1
    await ClockCycles(dut.PCLK, 5)
    await write(dut, 0x34, (2 << 16) | (1 << 8))
    await write(dut, 0x10, 0x05 | (1 << 15))
    await wait_done(dut)
    poll = await peek(dut, 0x38)
    assert poll & 0xFFFF == 0x02FF
    assert poll >> 16 == 0
    assert (await peek(dut, 0x04)) & 0x80
    ris = await peek(dut, 0x44)
    assert ris & 4
    assert ris & 1 == 0
