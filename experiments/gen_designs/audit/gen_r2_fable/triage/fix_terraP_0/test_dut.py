import cocotb
from cocotb.triggers import Timer
from random import Random


async def tick(dut):
    dut.PCLK.value = 0
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    await tick(dut)
    await tick(dut)
    dut.PRESETn.value = 1
    await tick(dut)


async def write(dut, addr, data):
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def read(dut, addr):
    dut.PADDR.value = addr
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 0
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def wait_state(dut, state, limit=5000):
    for unused in range(limit):
        status = await peek(dut, 0x04)
        if ((status >> 8) & 7) == state:
            return status
        await tick(dut)
    assert False, "frame engine did not reach requested state"


async def wait_idle(dut, limit=10000):
    for unused in range(limit):
        status = await peek(dut, 0x04)
        if not (status & 1):
            return status
        await tick(dut)
    assert False, "operation did not finish"


def bits(value, count):
    return [(value >> i) & 1 for i in range(count - 1, -1, -1)]


@cocotb.test()
async def registers_fifo_and_interrupts(dut):
    await reset(dut)
    defaults = {
        0x00: 0, 0x04: 0x05000000, 0x08: 3,
        0x0C: 0x00030101, 0x10: 0, 0x14: 0, 0x18: 0,
        0x1C: 0, 0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0,
        0x30: 0x00100005, 0x34: 15, 0x38: 0, 0x3C: 6,
        0x40: 0, 0x44: 0x10, 0x48: 0,
    }
    for addr, expected in defaults.items():
        assert await peek(dut, addr) == expected, addr
        assert await peek(dut, 0xA5000000 | addr | 3) == expected, addr
    for addr in (0x4C, 0x80, 0xFFC):
        assert await peek(dut, addr) == 0
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == 0

    masks = {
        0x08: 0x3FF, 0x0C: 0x00FF0F0F, 0x14: 0xFFFFFFFF,
        0x18: 0xFFFF, 0x28: 0x000F0F0F, 0x30: 0x00FF07FF,
        0x34: 0xFFFF01FF, 0x3C: 0xFF, 0x40: 0x3F,
    }
    rng = Random(735)
    for addr, mask in masks.items():
        for value in (0xFFFFFFFF, 0, 0xA55AA55A, rng.getrandbits(32)):
            await write(dut, addr, value)
            assert await peek(dut, addr) == (value & mask), addr

    await write(dut, 0x00, 0xFFFFFFFF)
    assert await peek(dut, 0x00) == 7
    await write(dut, 0x00, 0)
    await write(dut, 0x10, 0x12345)
    assert await peek(dut, 0x10) == 0
    assert await peek(dut, 0x2C) == 2
    assert (await peek(dut, 0x44)) & 2
    await write(dut, 0x2C, 2)
    assert await peek(dut, 0x2C) == 0

    await write(dut, 0x28, 0)
    await write(dut, 0x40, 0)
    await tick(dut)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x40, 0x10)
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x48) == 0x10
    await tick(dut)
    assert int(dut.IRQ.value) == 1

    for i in range(8):
        await write(dut, 0x20, 0x100 + i)
        status = await peek(dut, 0x04)
        assert ((status >> 16) & 15) == i + 1
    status = await peek(dut, 0x04)
    assert status & (1 << 25)
    assert not (status & (1 << 24))
    assert not ((await peek(dut, 0x44)) & 0x10)
    await tick(dut)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x20, 0x55)
    assert (await peek(dut, 0x2C)) == 4
    assert ((await peek(dut, 0x04)) >> 16) & 15 == 8
    await write(dut, 0x44, 0x3F)
    assert (await peek(dut, 0x44)) & 2
    await write(dut, 0x2C, 4)
    assert await peek(dut, 0x2C) == 0
    await write(dut, 0x00, 0x200)
    assert ((await peek(dut, 0x04)) >> 16) & 15 == 0
    assert (await peek(dut, 0x44)) & 0x10

    assert await read(dut, 0x24) == 0
    assert await peek(dut, 0x2C) == 8
    await write(dut, 0x2C, 8)
    assert await peek(dut, 0x2C) == 0
    await write(dut, 0x04, 0xFFFFFFFF)
    assert (await peek(dut, 0x04)) & 0x0F000000 == 0x05000000


async def check_frame(dut, opcode, addrlen, address, dummy, tx, rx,
                      div, sdly, setup, hold, desel, cpol):
    await write(dut, 0x00, 1 | (cpol << 1))
    await write(dut, 0x08, div | (sdly << 8))
    await write(dut, 0x0C, setup | (hold << 8) | (desel << 16))
    await write(dut, 0x14, address)
    length = len(tx) if tx is not None else len(rx)
    await write(dut, 0x18, length)
    if tx is not None:
        for byte in tx:
            await write(dut, 0x20, byte)
    command = opcode | (addrlen << 8) | (dummy << 10)
    if tx is not None:
        command |= 1 << 14
    await write(dut, 0x10, command)
    assert await peek(dut, 0x10) == command
    await tick(dut)

    async def check(state, phase, mosi, sck):
        status = await peek(dut, 0x04)
        assert ((status >> 8) & 7) == state, (status, state)
        assert ((status >> 12) & 3) == phase, (status, phase)
        assert status & 1
        assert status & 2
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == sck
        assert int(dut.mosi_o.value) == mosi

    assert await peek(dut, 0x1C) == length
    for unused in range(setup + 1):
        await check(1, 0, 0, cpol)
        await tick(dut)

    stream = [(0, bit, 0) for bit in bits(opcode, 8)]
    if addrlen == 1:
        stream += [(1, bit, 0) for bit in bits(address & 0xFFFFFF, 24)]
    elif addrlen == 2:
        stream += [(1, bit, 0) for bit in bits(address, 32)]
    stream += [(2, 0, 0)] * dummy
    if tx is not None:
        for byte in tx:
            stream += [(3, bit, 0) for bit in bits(byte, 8)]
    else:
        for byte in rx:
            stream += [(3, 0, bit) for bit in bits(byte, 8)]

    last_phase = 0
    for phase, mosi, miso in stream:
        last_phase = phase
        dut.miso_i.value = miso
        for unused in range(div + 1):
            await check(2, phase, mosi, 0)
            await tick(dut)
        for unused in range(div + 1):
            await check(3, phase, mosi, 1)
            await tick(dut)

    for unused in range(hold + 1):
        await check(6, last_phase, 0, cpol)
        await tick(dut)
    assert int(dut.cs_n_o.value) == 1
    assert not ((await peek(dut, 0x04)) & 1)
    assert await peek(dut, 0x1C) == 0
    await tick(dut)
    assert (await peek(dut, 0x44)) & 1
    assert await peek(dut, 0x2C) == 0

    if tx is not None:
        assert ((await peek(dut, 0x04)) >> 16) & 15 == 0
    else:
        assert ((await peek(dut, 0x04)) >> 20) & 15 == len(rx)
        for byte in rx:
            assert await read(dut, 0x24) == byte


@cocotb.test()
async def serial_frame_timing_and_data(dut):
    await reset(dut)
    cases = [
        (0x9F, 0, 0x12345678, 0, None, [0xA5, 0x36], 3, 0, 0, 0, 0, 0),
        (0x02, 1, 0xD1A2B3C4, 5, [0x81, 0x5A, 0xE7], [], 3, 1, 2, 3, 4, 1),
        (0xEB, 2, 0x96A57C3D, 7, None, [0x01, 0xFE, 0x93], 3, 2, 1, 2, 2, 0),
        (0xC7, 3, 0xFFFFFFFF, 3, [], [], 3, 3, 3, 1, 1, 1),
        (0x00, 0, 0, 0, [], [], 0, 0, 0, 0, 0, 0),
    ]
    for case in cases:
        await check_frame(dut, *case)
        await write(dut, 0x44, 0x0D)
        for unused in range(8):
            await tick(dut)


@cocotb.test()
async def tx_stall_abort_and_command_acceptance(dut):
    await reset(dut)
    await write(dut, 0x08, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x00, 1)
    await write(dut, 0x18, 2)
    await write(dut, 0x20, 0xA6)
    await write(dut, 0x10, 0x4002)
    await wait_state(dut, 4)
    assert await peek(dut, 0x1C) == 1
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    for unused in range(5):
        await tick(dut)
        assert ((await peek(dut, 0x04)) >> 8) & 7 == 4
        assert int(dut.cs_n_o.value) == 0
    assert await peek(dut, 0x2C) == 0

    await write(dut, 0x00, 0)
    await write(dut, 0x10, 0x12345)
    assert await peek(dut, 0x10) == 0x4002
    assert await peek(dut, 0x2C) & 3 == 3
    await write(dut, 0x20, 0x39)
    await wait_idle(dut)
    await tick(dut)
    assert await peek(dut, 0x1C) == 0
    assert (await peek(dut, 0x44)) & 1

    await write(dut, 0x2C, 0x3F)
    await write(dut, 0x44, 0x0D)
    await write(dut, 0x00, 5)
    await write(dut, 0x18, 1)
    await write(dut, 0x10, 0x4002)
    await wait_idle(dut)
    await tick(dut)
    assert (await peek(dut, 0x2C)) & 0x10
    assert (await peek(dut, 0x44)) & 8
    assert not ((await peek(dut, 0x44)) & 1)
    assert await peek(dut, 0x1C) == 1

    await write(dut, 0x2C, 0x3F)
    await write(dut, 0x44, 0x0D)
    await write(dut, 0x00, 1)
    await write(dut, 0x28, 3 << 16)
    await write(dut, 0x18, 1)
    await write(dut, 0x10, 0x4002)
    for unused in range(10):
        await tick(dut)
        status = await peek(dut, 0x04)
        assert status & 1
        assert ((status >> 8) & 7) == 0
        assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x00, 0x101)
    await wait_idle(dut)
    await tick(dut)
    assert (await peek(dut, 0x44)) & 8
    assert int(dut.cs_n_o.value) == 1


@cocotb.test()
async def rx_full_stall_and_overrun(dut):
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 3)
    await write(dut, 0x0C, 0)
    await write(dut, 0x28, 7 << 8)
    await write(dut, 0x18, 10)
    await write(dut, 0x10, 0x03)
    await wait_state(dut, 5)
    status = await peek(dut, 0x04)
    assert ((status >> 20) & 15) == 8
    assert status & (1 << 27)
    assert await peek(dut, 0x1C) == 2
    assert (await peek(dut, 0x44)) & 0x20
    for unused in range(5):
        await tick(dut)
        assert ((await peek(dut, 0x04)) >> 8) & 7 == 5
    assert await peek(dut, 0x2C) == 0
    assert await read(dut, 0x24) == 0xFF
    await tick(dut)
    await wait_state(dut, 5)
    assert await peek(dut, 0x1C) == 1
    assert await read(dut, 0x24) == 0xFF
    await wait_idle(dut)
    await tick(dut)
    assert await peek(dut, 0x1C) == 0
    for unused in range(8):
        assert await read(dut, 0x24) == 0xFF

    await write(dut, 0x44, 0x0D)
    await write(dut, 0x00, 5)
    await write(dut, 0x18, 9)
    await write(dut, 0x10, 0x03)
    await wait_idle(dut)
    await tick(dut)
    assert (await peek(dut, 0x2C)) & 0x20
    assert (await peek(dut, 0x44)) & 8
    assert await peek(dut, 0x1C) == 1
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 8
    await write(dut, 0x00, 0x400)
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 0


async def collect_frames(dut, limit=10000):
    frames = []
    current = None
    previous_state = 0
    for unused in range(limit):
        status = await peek(dut, 0x04)
        cs = int(dut.cs_n_o.value)
        state = (status >> 8) & 7
        if cs == 0 and current is None:
            current = []
        if current is not None and previous_state == 2 and state == 3:
            current.append(int(dut.mosi_o.value))
        if cs == 1 and current is not None:
            frames.append(current)
            current = None
        if not (status & 1):
            return frames
        previous_state = state
        await tick(dut)
    assert False, "frame collection timed out"


@cocotb.test()
async def wren_poll_and_timeout(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 3)
    await write(dut, 0x0C, 2 << 16)
    await write(dut, 0x3C, 0x50)
    await write(dut, 0x30, 0x00000235)
    await write(dut, 0x34, 0)
    dut.miso_i.value = 0
    await write(dut, 0x10, 0x180A7)
    frames = await collect_frames(dut)
    await tick(dut)
    assert len(frames) == 3
    assert frames[0] == bits(0x50, 8)
    assert frames[1] == bits(0xA7, 8)
    assert frames[2] == bits(0x35, 8) + [0] * 8
    assert await peek(dut, 0x38) == 0x00000100
    assert (await peek(dut, 0x44)) & 1
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 0

    await write(dut, 0x44, 0x0D)
    await write(dut, 0x30, 0x00000005)
    await write(dut, 0x34, (2 << 16) | (1 << 8))
    dut.miso_i.value = 1
    await write(dut, 0x10, 0x8006)
    frames = await collect_frames(dut)
    await tick(dut)
    assert len(frames) == 3
    assert frames[0] == bits(0x06, 8)
    assert frames[1] == bits(0x05, 8) + [0] * 8
    assert frames[2] == bits(0x05, 8) + [0] * 8
    pollstat = await peek(dut, 0x38)
    assert pollstat == 0x000002FF
    assert (await peek(dut, 0x04)) & 0x80
    ris = await peek(dut, 0x44)
    assert ris & 4
    assert not (ris & 1)
