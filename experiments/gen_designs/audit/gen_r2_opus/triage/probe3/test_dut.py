import cocotb
from cocotb.triggers import Timer


async def tick(dut):
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(1, unit="ns")
    await Timer(4, unit="ns")
    dut.PCLK.value = 0


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    await tick(dut)
    await tick(dut)
    dut.PRESETn.value = 1
    await tick(dut)


async def write(dut, addr, value):
    dut.PADDR.value = addr
    dut.PWDATA.value = value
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


def bits(value, width):
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


async def check_idle(dut):
    assert int(dut.PREADY.value) == 1
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def registers_and_errors(dut):
    await reset(dut)
    await check_idle(dut)
    defaults = [
        (0x00, 0), (0x04, 4), (0x08, 0x30101), (0x0C, 0),
        (0x10, 0), (0x14, 0), (0x18, 0), (0x1C, 0),
        (0x20, 0x28), (0x24, 0x01000000), (0x28, 0),
        (0x2C, 0), (0x30, 0), (0x34, 0), (0x38, 0x53460102),
        (0x3C, 0), (0xFFC, 0),
    ]
    for addr, expected in defaults:
        assert await peek(dut, addr) == expected, (addr, expected)

    writable = [
        (0x00, 7, 7), (0x04, 0xFFFFFFFF, 0xFF),
        (0x08, 0xFFFFFFFF, 0x000F0F0F),
        (0x0C, 0x7FFFFFFF, 0x0003F3FF),
        (0x10, 0xA19C572D, 0xA19C572D),
        (0x14, 0x12345678, 0x5678),
        (0x24, 0xFFFFFFFF, 0xFFFFFF0F),
        (0x2C, 0xFFFFFFFF, 7),
    ]
    for addr, value, expected in writable:
        await write(dut, addr + 0x1003, value)
        assert await peek(dut, addr) == expected, addr

    for addr in [0x1C, 0x20, 0x28, 0x38, 0x3C, 0xFFC]:
        before = await peek(dut, addr)
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == before, addr

    # Reads are combinational and independent of all APB control signals.
    dut.PADDR.value = 0xABCD103B
    for sel in [0, 1]:
        for enable in [0, 1]:
            for wr in [0, 1]:
                dut.PSEL.value = sel
                dut.PENABLE.value = enable
                dut.PWRITE.value = wr
                await Timer(1, unit="ns")
                assert int(dut.PRDATA.value) == 0x53460102
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0

    # Setup cycles and incomplete accesses do not write or pop.
    dut.PADDR.value = 0x04
    dut.PWDATA.value = 0x42
    for sel, enable, wr in [(1, 0, 1), (0, 1, 1), (1, 1, 0)]:
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = wr
        await tick(dut)
        assert await peek(dut, 0x04) == 0xFF
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0

    await reset(dut)
    await write(dut, 0x2C, 2)
    # Disabled start, then invalid address mode.
    await write(dut, 0x0C, 0x800000A5)
    assert await peek(dut, 0x34) == 8
    assert await peek(dut, 0x30) == 2
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, 2)
    assert await peek(dut, 0x34) == 8
    await write(dut, 0x34, 0)
    assert await peek(dut, 0x34) == 8
    await write(dut, 0x34, 8)
    assert int(dut.IRQ.value) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x00, 1)
    await write(dut, 0x0C, 0x8000039F)
    assert await peek(dut, 0x34) == 8
    assert await peek(dut, 0x0C) == 0x39F
    assert (await peek(dut, 0x20) & 1) == 0

    # RX underflow requires an actual read transfer.
    await write(dut, 0x34, 0x1F)
    assert await peek(dut, 0x1C) == 0
    assert await peek(dut, 0x34) == 0
    assert await read(dut, 0x101F) == 0
    assert await peek(dut, 0x34) == 2
    await write(dut, 0x34, 2)

    # Fill, overflow, and flush the TX FIFO.
    for i in range(8):
        await write(dut, 0x18, 0x100 + i)
        status = await peek(dut, 0x20)
        assert ((status >> 8) & 15) == i + 1
        assert bool(status & 4) == (i == 7)
        assert not (status & 8)
    await write(dut, 0x18, 0xE7)
    assert await peek(dut, 0x34) == 1
    assert ((await peek(dut, 0x20) >> 8) & 15) == 8
    await write(dut, 0x00, 0x101)
    assert (await peek(dut, 0x20) & 0xF0C) == 8
    assert await peek(dut, 0x00) == 1


async def exercise_frame(dut, mode, late, div, css, csh,
                         opcode, amode, address, dummy, direction, data):
    await reset(dut)
    await write(dut, 0x00, 1 | (mode << 1) | (late << 2))
    await write(dut, 0x04, div)
    await write(dut, 0x08, css | (csh << 8) | (2 << 16))
    await write(dut, 0x10, address)
    await write(dut, 0x14, len(data))
    if direction:
        for byte in data:
            await write(dut, 0x18, byte)

    command = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await write(dut, 0x0C, 0x80000000 | command)
    assert await peek(dut, 0x0C) == command
    assert (await peek(dut, 0x20) & 1) == 1

    serial = bits(opcode, 8)
    if amode == 1:
        serial += bits(address & 0xFFFFFF, 24)
    elif amode == 2:
        serial += bits(address, 32)
    serial += [0] * dummy
    prefix = len(serial)
    for byte in data:
        serial += bits(byte, 8) if direction else [0] * 8

    # F is the edge immediately following the start.
    await tick(dut)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == mode
    assert int(dut.mosi_o.value) == 0

    t = div + 1
    setup = css + 1
    end = setup + 2 * len(serial) + csh + 1
    dut.PADDR.value = 0x20
    miso_bits = []
    for byte in data:
        miso_bits += bits(byte, 8)

    for k in range(1, end * t + 1):
        # Change MISO at cell starts. T >= 3 gives the synchronizer
        # sufficient time before either specified sample point.
        if k % t == 0:
            half = k // t
            if half >= setup and (half - setup) % 2 == 0:
                index = (half - setup) // 2
                if prefix <= index < prefix + len(miso_bits):
                    dut.miso_i.value = miso_bits[index - prefix]
        await tick(dut)

        if k == end * t:
            expected_cs = 1
            expected_sck = mode
            expected_mosi = 0
        else:
            expected_cs = 0
            half = k // t
            if half < setup:
                expected_sck = mode
                expected_mosi = 0
            elif half < setup + 2 * len(serial):
                pos = half - setup
                expected_sck = pos % 2
                expected_mosi = serial[pos // 2]
            else:
                expected_sck = mode
                expected_mosi = serial[-1]

        assert int(dut.PREADY.value) == 1
        assert int(dut.cs_n_o.value) == expected_cs, (k, end, "cs")
        assert int(dut.sck_o.value) == expected_sck, (k, "sck")
        assert int(dut.mosi_o.value) == expected_mosi, (k, "mosi")

        half = k // t
        completed = max(0, min(len(data), (half - setup - 2 * prefix) // 16))
        started = 0
        if half >= setup + 2 * prefix:
            started = min(len(data), (half - setup - 2 * prefix) // 16 + 1)
        status = int(dut.PRDATA.value)
        assert ((status >> 16) & 0xFFFF) == completed, (k, status, completed)
        assert bool(status & 1) == (k < end * t)
        assert not (status & 2)
        if direction:
            assert ((status >> 8) & 15) == len(data) - started, (k, status)
            assert ((status >> 12) & 15) == 0
        else:
            assert ((status >> 12) & 15) == completed, (k, status)
            assert ((status >> 8) & 15) == 0

    assert await peek(dut, 0x30) == 1
    assert await peek(dut, 0x34) == 0
    if not direction:
        for byte in data:
            assert await peek(dut, 0x1C) == byte
            assert await read(dut, 0x1C) == byte
        assert await peek(dut, 0x1C) == 0
    assert (await peek(dut, 0x20) & 0xFF3F) == 0x28


@cocotb.test()
async def serial_frames(dut):
    cases = [
        (0, 0, 2, 0, 0, 0x9F, 0, 0x12345678, 0, 0, []),
        (1, 1, 3, 2, 3, 0x03, 1, 0xA5C31E79, 5, 0, [0xA6, 0x39, 0xD2]),
        (0, 1, 2, 1, 2, 0xB7, 2, 0x9182E4F5, 15, 1, [0x81, 0x3C, 0xA7]),
        (1, 0, 2, 3, 1, 0x5A, 0, 0, 1, 0, [0x55, 0xC3]),
        (0, 0, 2, 0, 0, 0x02, 1, 0x12ABCDEF, 0, 1, [0x00, 0xFF]),
    ]
    for case in cases:
        await exercise_frame(dut, *case)


@cocotb.test()
async def fifo_stalls_and_abort(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 0)
    await write(dut, 0x08, 0)
    await write(dut, 0x14, 1)
    await write(dut, 0x0C, 0x80010002)
    await tick(dut)
    for unused in range(40):
        if (await peek(dut, 0x20)) & 2:
            break
        await tick(dut)
    assert (await peek(dut, 0x20) & 3) == 3
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    for unused in range(5):
        await tick(dut)
        assert (await peek(dut, 0x20) & 2) != 0

    # An empty FIFO write at a decision edge is not consumed at that edge.
    await write(dut, 0x18, 0xA5)
    status = await peek(dut, 0x20)
    assert status & 2
    assert ((status >> 8) & 15) == 1
    await tick(dut)
    status = await peek(dut, 0x20)
    assert not (status & 2)
    assert ((status >> 8) & 15) == 0
    assert int(dut.mosi_o.value) == 1
    for unused in range(30):
        if int(dut.cs_n_o.value):
            break
        await tick(dut)
    assert int(dut.cs_n_o.value) == 1
    assert (await peek(dut, 0x20) >> 16) == 1
    assert await peek(dut, 0x30) == 1

    # Fill the RX FIFO with a read longer than its capacity.
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 1)
    await write(dut, 0x08, 0)
    await write(dut, 0x14, 10)
    await write(dut, 0x0C, 0x8000000B)
    for unused in range(500):
        if (await peek(dut, 0x20)) & 2:
            break
        await tick(dut)
    status = await peek(dut, 0x20)
    assert status & 2
    assert status & 0x10
    assert ((status >> 12) & 15) == 8
    assert (status >> 16) == 8
    assert await read(dut, 0x1C) == 0xFF
    for unused in range(100):
        if (await peek(dut, 0x20) >> 16) >= 9:
            break
        await tick(dut)
    status = await peek(dut, 0x20)
    assert (status >> 16) == 9
    assert ((status >> 12) & 15) == 8
    assert status & 2
    assert await read(dut, 0x1C) == 0xFF
    for unused in range(100):
        if int(dut.cs_n_o.value):
            break
        await tick(dut)
    assert int(dut.cs_n_o.value) == 1
    status = await peek(dut, 0x20)
    assert (status >> 16) == 10
    assert ((status >> 12) & 15) == 8
    for unused in range(8):
        assert await read(dut, 0x1C) == 0xFF
    assert await peek(dut, 0x34) == 0

    # Abort during a frame: flush immediately, restart hold timing.
    await reset(dut)
    await write(dut, 0x00, 3)
    await write(dut, 0x04, 2)
    await write(dut, 0x08, 0x200)
    await write(dut, 0x18, 0x77)
    await write(dut, 0x14, 2)
    await write(dut, 0x0C, 0x80010002)
    await tick(dut)
    for unused in range(8):
        await tick(dut)
    assert int(dut.cs_n_o.value) == 0
    old_mosi = int(dut.mosi_o.value)
    await write(dut, 0x00, 0x403)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 1
    assert int(dut.mosi_o.value) == old_mosi
    assert ((await peek(dut, 0x20) >> 8) & 15) == 0
    assert await peek(dut, 0x34) == 0
    for unused in range(8):
        await tick(dut)
        assert int(dut.cs_n_o.value) == 0
    await tick(dut)
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.mosi_o.value) == 0
    assert await peek(dut, 0x34) == 0x10
    assert await peek(dut, 0x30) == 2
    assert (await peek(dut, 0x20) & 1) == 0


@cocotb.test()
async def polling_and_interrupts(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 1)
    await write(dut, 0x08, 0x10000)
    await write(dut, 0x2C, 4)
    # Bit 3 must be one. MISO remains zero, so three reads time out.
    await write(dut, 0x24, (13 << 16) | (3 << 8) | 0xB)
    await write(dut, 0x0C, 0x80020005)
    await tick(dut)
    assert int(dut.cs_n_o.value) == 0
    frame_cycles = (1 + 2 * 16 + 1) * 2
    for frame in range(3):
        for unused in range(frame_cycles - 1):
            await tick(dut)
            assert int(dut.cs_n_o.value) == 0
        await tick(dut)
        assert int(dut.cs_n_o.value) == 1
        assert await peek(dut, 0x28) == ((frame + 1) << 8)
        assert (await peek(dut, 0x20) >> 16) == frame + 1
        if frame < 2:
            assert (await peek(dut, 0x20) & 1) == 1
            for unused in range(12):
                await tick(dut)
                assert int(dut.cs_n_o.value) == 1
            await tick(dut)
            assert int(dut.cs_n_o.value) == 0
    assert (await peek(dut, 0x20) & 1) == 0
    assert await peek(dut, 0x30) == 4
    assert int(dut.IRQ.value) == 0
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, 4)
    assert int(dut.IRQ.value) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 0

    # Match takes precedence over the maximum count.
    dut.miso_i.value = 1
    await write(dut, 0x24, (1 << 8) | 0xF)
    await write(dut, 0x0C, 0x80020005)
    for unused in range(100):
        if (await peek(dut, 0x20) & 1) == 0:
            break
        await tick(dut)
    assert (await peek(dut, 0x20) & 1) == 0
    assert await peek(dut, 0x28) == 0x1FF
    assert await peek(dut, 0x30) == 1
    assert await peek(dut, 0x34) == 0
    assert ((await peek(dut, 0x20) >> 12) & 15) == 0


@cocotb.test()
async def busy_rejection_and_latched_command(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 2)
    await write(dut, 0x08, 0)
    await write(dut, 0x14, 1)
    await write(dut, 0x18, 0x96)
    await write(dut, 0x0C, 0x800100A5)
    await tick(dut)
    assert int(dut.cs_n_o.value) == 0
    # These writes must not change the command already in progress.
    await write(dut, 0x14, 0)
    await write(dut, 0x10, 0xFFFFFFFF)
    await write(dut, 0x0C, 0x8000033C)
    assert await peek(dut, 0x34) == 4
    assert await peek(dut, 0x0C) == 0x33C
    await write(dut, 0x00, 0)
    for unused in range(200):
        if int(dut.cs_n_o.value):
            break
        await tick(dut)
    assert int(dut.cs_n_o.value) == 1
    status = await peek(dut, 0x20)
    assert (status >> 16) == 1
    assert (status & 1) == 0
    assert await peek(dut, 0x30) == 3
    await write(dut, 0x30, 1)
    assert await peek(dut, 0x30) == 2
    await write(dut, 0x34, 4)
    assert await peek(dut, 0x30) == 0
