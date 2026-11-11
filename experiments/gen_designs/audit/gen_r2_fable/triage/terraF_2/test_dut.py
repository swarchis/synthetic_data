import cocotb
from cocotb.triggers import Timer


async def tick(dut, count=1):
    for _ in range(count):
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
    await tick(dut, 2)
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


async def status(dut):
    return await peek(dut, 0x04)


async def wait_state(dut, wanted, limit=5000):
    for _ in range(limit):
        s = await status(dut)
        if ((s >> 8) & 7) == wanted:
            return s
        await tick(dut)
    assert False, "frame engine did not reach requested state"


async def wait_idle(dut, limit=10000):
    for _ in range(limit):
        s = await status(dut)
        if not (s & 1):
            return s
        await tick(dut)
    assert False, "operation did not finish"


@cocotb.test()
async def registers_fifos_and_interrupts(dut):
    await reset(dut)
    defaults = {
        0x00: 0, 0x04: 0x05000000, 0x08: 3, 0x0C: 0x00030101,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0x00100005,
        0x34: 0x0000000F, 0x38: 0, 0x3C: 6, 0x40: 0,
        0x44: 0x10, 0x48: 0,
    }
    for addr, value in defaults.items():
        assert await peek(dut, addr) == value, (addr, value)
    assert await peek(dut, 0x4C) == 0
    assert await peek(dut, 0xFFC) == 0

    masks = {
        0x08: 0x3FF, 0x0C: 0x00FF0F0F, 0x14: 0xFFFFFFFF,
        0x18: 0xFFFF, 0x28: 0x000F0F0F, 0x30: 0x00FF07FF,
        0x34: 0xFFFF01FF, 0x3C: 0xFF, 0x40: 0x3F,
    }
    for addr, mask in masks.items():
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == mask, addr
        await write(dut, addr, 0xA5C39E52)
        assert await peek(dut, addr) == (0xA5C39E52 & mask), addr

    # Address bits outside [11:2] are ignored.
    await write(dut, 0xCAFE1017, 0x12345678)
    assert await peek(dut, 0x14) == 0x12345678
    assert await peek(dut, 0xFFFFF017) == 0x12345678
    await write(dut, 0x4C, 0xFFFFFFFF)
    assert await peek(dut, 0x4C) == 0

    # A setup phase, or either missing APB qualifier, must not write.
    dut.PADDR.value = 0x14
    dut.PWDATA.value = 0xDEADBEEF
    dut.PWRITE.value = 1
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    await tick(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await tick(dut)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await peek(dut, 0x14) == 0x12345678

    await reset(dut)
    await write(dut, 0x10, 0x12345)
    assert await peek(dut, 0x10) == 0
    assert await peek(dut, 0x2C) == 2
    assert await peek(dut, 0x44) == 0x12
    await write(dut, 0x40, 2)
    # IRQ samples MIS on an edge, rather than being combinational.
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x48) == 2
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x2C, 2)
    assert await peek(dut, 0x2C) == 0
    assert int(dut.IRQ.value) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x28, 3 | (2 << 8))
    for i in range(8):
        await write(dut, 0x20, 0x100 + i)
        s = await status(dut)
        assert ((s >> 16) & 15) == i + 1
        assert bool(s & (1 << 25)) == (i == 7)
        assert bool((await peek(dut, 0x44)) & 0x10) == (i + 1 <= 3)
    await write(dut, 0x20, 0x99)
    assert await peek(dut, 0x2C) == 4
    assert ((await status(dut)) >> 16) & 15 == 8
    assert await peek(dut, 0x20) == 0
    assert await peek(dut, 0x24) == 0
    assert await peek(dut, 0x2C) == 4
    assert await read(dut, 0x24) == 0
    assert await peek(dut, 0x2C) == 12
    await write(dut, 0x2C, 4)
    assert await peek(dut, 0x2C) == 8
    await write(dut, 0x2C, 0x3F)
    await write(dut, 0x00, 0x600)
    assert await peek(dut, 0x00) == 0
    assert await status(dut) == 0x05000000
    assert await peek(dut, 0x44) == 0x10
    await write(dut, 0x44, 0x3F)
    assert await peek(dut, 0x44) == 0x10


async def verify_frame(dut, cpol, div, setup, hold, opcode, addrlen,
                       address, dummy, direction, data, miso, sdly):
    await reset(dut)
    dut.miso_i.value = miso
    await write(dut, 0x00, 1 | (cpol << 1))
    await write(dut, 0x08, div | (sdly << 8))
    await write(dut, 0x0C, setup | (hold << 8) | (3 << 16))
    await write(dut, 0x14, address)
    await write(dut, 0x18, len(data))
    if direction:
        for byte in data:
            await write(dut, 0x20, byte)
    cmd = opcode | (addrlen << 8) | (dummy << 10) | (direction << 14)
    await write(dut, 0x10, cmd)
    assert await peek(dut, 0x10) == cmd
    dut.PADDR.value = 0x04
    await tick(dut)

    remaining = len(data)

    async def check(state, phase, bit=0):
        s = int(dut.PRDATA.value)
        assert (s & 1) == 1
        assert ((s >> 4) & 7) == 2
        assert ((s >> 8) & 7) == state, (state, phase, s)
        assert ((s >> 12) & 3) == phase, (state, phase, s)
        assert int(dut.cs_n_o.value) == 0
        expected_sck = 0 if state == 2 else 1 if state == 3 else cpol
        assert int(dut.sck_o.value) == expected_sck
        assert int(dut.mosi_o.value) == bit
        assert await peek(dut, 0x1C) == remaining
        dut.PADDR.value = 0x04
        await Timer(1, unit="ns")

    for _ in range(setup + 1):
        await check(1, 0)
        await tick(dut)

    fields = [(0, [(opcode >> i) & 1 for i in range(7, -1, -1)])]
    if addrlen == 1:
        fields.append((1, [(address >> i) & 1 for i in range(23, -1, -1)]))
    elif addrlen == 2:
        fields.append((1, [(address >> i) & 1 for i in range(31, -1, -1)]))
    if dummy:
        fields.append((2, [0] * dummy))
    for byte in data:
        bits = [(byte >> i) & 1 for i in range(7, -1, -1)] if direction else [0] * 8
        fields.append((3, bits))

    last_phase = 0
    for phase, bits in fields:
        last_phase = phase
        for bit in bits:
            for _ in range(div + 1):
                await check(2, phase, bit)
                await tick(dut)
            for _ in range(div + 1):
                await check(3, phase, bit)
                await tick(dut)
        if phase == 3:
            remaining -= 1

    for _ in range(hold + 1):
        await check(6, last_phase)
        await tick(dut)

    s = await status(dut)
    assert not (s & 1)
    assert int(dut.cs_n_o.value) == 1
    assert await peek(dut, 0x1C) == 0
    assert (await peek(dut, 0x44)) & 1 == 0
    await tick(dut)
    assert (await peek(dut, 0x44)) & 1
    assert await peek(dut, 0x2C) == 0
    if direction:
        assert ((await status(dut)) >> 16) & 15 == 0
    else:
        assert ((await status(dut)) >> 20) & 15 == len(data)
        for _ in data:
            assert await read(dut, 0x24) == (0xFF if miso else 0)
        assert await peek(dut, 0x24) == 0


@cocotb.test()
async def serial_frames_and_timing(dut):
    cases = [
        (0, 0, 0, 0, 0xA5, 0, 0x12345678, 0, 0, [], 0, 0),
        (1, 1, 2, 3, 0x96, 1, 0xA1B2C3D4, 5, 1, [0x81, 0x5A, 0xE7], 0, 0),
        (0, 2, 1, 0, 0x3C, 2, 0xFEDCBA98, 15, 1, [0x00, 0xFF], 1, 1),
        (1, 3, 0, 2, 0x0B, 1, 0x009ABCDE, 7, 0, [0, 0, 0], 1, 2),
        (0, 4, 3, 1, 0xD2, 2, 0x81234567, 1, 0, [0, 0], 0, 3),
        (1, 1, 1, 1, 0x69, 3, 0xFFFFFFFF, 0, 1, [0xA6], 0, 0),
    ]
    for case in cases:
        await verify_frame(dut, *case)


@cocotb.test()
async def stalls_abort_and_fifo_levels(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x28, 2 << 16)
    await write(dut, 0x18, 2)
    await write(dut, 0x10, 0x4002)
    await tick(dut, 20)
    s = await status(dut)
    assert s & 1
    assert ((s >> 8) & 7) == 0
    assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x20, 0x12)
    await tick(dut, 5)
    assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x20, 0x34)
    await wait_idle(dut)
    await tick(dut)
    assert (await peek(dut, 0x44)) & 1
    assert await peek(dut, 0x2C) == 0

    # An empty transmitter waits with CS asserted, and resumes on a later push.
    await write(dut, 0x44, 0x3F)
    await write(dut, 0x28, 0)
    await write(dut, 0x18, 1)
    await write(dut, 0x10, 0x4002)
    s = await wait_state(dut, 4)
    assert (s & 3) == 3
    assert await peek(dut, 0x1C) == 1
    await tick(dut, 10)
    assert ((await status(dut)) >> 8) & 7 == 4
    assert await peek(dut, 0x2C) == 0
    await write(dut, 0x20, 0xA5)
    await wait_idle(dut)
    assert await peek(dut, 0x1C) == 0

    # The same stall with NOSTALL requests an abort and sets TXUNDR.
    await tick(dut, 3)
    await write(dut, 0x44, 0x3F)
    await write(dut, 0x00, 5)
    await write(dut, 0x10, 0x4002)
    await wait_idle(dut)
    await tick(dut)
    assert (await peek(dut, 0x2C)) & 0x10
    assert (await peek(dut, 0x44)) & 8
    assert not ((await peek(dut, 0x44)) & 1)
    assert await peek(dut, 0x1C) == 1

    # Fill the RX FIFO, then release two successive full-FIFO stalls.
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 1)
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 10)
    await write(dut, 0x10, 0x03)
    s = await wait_state(dut, 5)
    assert ((s >> 20) & 15) == 8
    assert s & (1 << 27)
    assert await peek(dut, 0x1C) == 2
    await tick(dut, 5)
    assert await peek(dut, 0x2C) == 0
    assert await read(dut, 0x24) == 0xFF
    await tick(dut)
    await wait_state(dut, 5)
    assert await peek(dut, 0x1C) == 1
    assert await read(dut, 0x24) == 0xFF
    await wait_idle(dut)
    for _ in range(8):
        assert await read(dut, 0x24) == 0xFF
    assert await peek(dut, 0x24) == 0
    assert await peek(dut, 0x2C) == 0

    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x00, 5)
    await write(dut, 0x08, 1)
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 9)
    await write(dut, 0x10, 0x03)
    await wait_idle(dut)
    await tick(dut)
    assert (await peek(dut, 0x2C)) & 0x20
    assert (await peek(dut, 0x44)) & 8
    assert ((await status(dut)) >> 20) & 15 == 8
    assert await peek(dut, 0x1C) == 1

    # Abort a frame that cannot start because its TXSTART level is unmet.
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x28, 3 << 16)
    await write(dut, 0x18, 1)
    await write(dut, 0x10, 0x4002)
    await write(dut, 0x10, 0x55)
    assert (await peek(dut, 0x2C)) & 1
    assert await peek(dut, 0x10) == 0x4002
    await write(dut, 0x00, 0x100)
    await wait_idle(dut)
    await tick(dut)
    assert (await peek(dut, 0x44)) & 8
    assert not ((await peek(dut, 0x44)) & 1)
    assert int(dut.cs_n_o.value) == 1


async def capture_operation(dut, limit=10000):
    frames = []
    bits = None
    previous_cs = 1
    previous_state = 0
    dut.PADDR.value = 0x04
    await Timer(1, unit="ns")
    for _ in range(limit):
        await tick(dut)
        s = int(dut.PRDATA.value)
        cs = int(dut.cs_n_o.value)
        state = (s >> 8) & 7
        if previous_cs and not cs:
            bits = []
        if not cs and state == 2 and previous_state != 2:
            bits.append(int(dut.mosi_o.value))
        if not previous_cs and cs:
            frames.append(bits)
            bits = None
        previous_cs = cs
        previous_state = state
        if not (s & 1):
            return frames
    assert False, "operation capture timed out"


def byte_bits(value):
    return [(value >> i) & 1 for i in range(7, -1, -1)]


@cocotb.test()
async def write_enable_polling_and_timeout(dut):
    # WREN, command and one successful status poll.
    await reset(dut)
    dut.miso_i.value = 0
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 1)
    await write(dut, 0x0C, 2 << 16)
    await write(dut, 0x3C, 0x50)
    await write(dut, 0x30, 0x35 | (3 << 8) | (2 << 16))
    await write(dut, 0x34, (20 << 16) | 0x100)
    await write(dut, 0x10, 0x1809F)
    frames = await capture_operation(dut)
    assert len(frames) == 3
    assert frames[0] == byte_bits(0x50)
    assert frames[1] == byte_bits(0x9F)
    assert frames[2] == byte_bits(0x35) + [0] * 8
    assert await peek(dut, 0x38) == (19 << 16) | (1 << 8)
    assert ((await status(dut)) >> 20) & 15 == 0
    await tick(dut)
    assert (await peek(dut, 0x44)) & 1
    assert await peek(dut, 0x2C) == 0

    # With timeout counted by evaluations, a busy status is read twice.
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 1)
    await write(dut, 0x0C, 0)
    await write(dut, 0x30, 0x05 | (7 << 8))
    await write(dut, 0x34, (2 << 16) | 0x100)
    await write(dut, 0x10, 0x8006)
    frames = await capture_operation(dut)
    assert len(frames) == 3
    assert frames[0] == byte_bits(0x06)
    assert frames[1] == byte_bits(0x05) + [0] * 8
    assert frames[2] == byte_bits(0x05) + [0] * 8
    assert await peek(dut, 0x38) == 0x000002FF
    assert (await status(dut)) & 0x80
    await tick(dut)
    ris = await peek(dut, 0x44)
    assert ris & 4
    assert not (ris & 1)

    # Tick-counted timeout can expire in the interval before any poll.
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x00, 1)
    await write(dut, 0x08, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x30, 0x05 | (20 << 16))
    await write(dut, 0x34, 3 << 16)
    await write(dut, 0x10, 0x8003)
    frames = await capture_operation(dut)
    assert frames == [byte_bits(0x03)]
    assert await peek(dut, 0x38) == 0
    assert (await status(dut)) & 0x80
    await tick(dut)
    assert (await peek(dut, 0x44)) & 4
