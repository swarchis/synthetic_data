import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer
from random import Random


async def start(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)


async def reset(dut):
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    await FallingEdge(dut.PCLK)


async def write(dut, addr, data):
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
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


async def wait_status(dut, predicate, limit=5000):
    for _ in range(limit):
        value = await read(dut, 0x04)
        if predicate(value):
            return value
    assert False, "status condition did not occur"


async def wait_idle(dut, limit=5000):
    return await wait_status(dut, lambda s: (s & 1) == 0, limit)


def bits(value, count):
    return [(value >> n) & 1 for n in range(count - 1, -1, -1)]


@cocotb.test()
async def registers_fifos_and_interrupts(dut):
    await start(dut)

    defaults = {
        0x00: 0, 0x04: 0x05000000, 0x08: 3, 0x0C: 0x00030101,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0x00100005,
        0x34: 15, 0x38: 0, 0x3C: 6, 0x40: 0,
        0x44: 0x10, 0x48: 0, 0x4C: 0, 0xFFC: 0,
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
    rng = Random(318)
    for addr, mask in masks.items():
        for value in (0xFFFFFFFF, 0, rng.getrandbits(32)):
            await write(dut, addr, value)
            assert await peek(dut, addr) == (value & mask), (addr, value)
            assert await peek(dut, 0xA5B00000 | addr | 3) == (value & mask)

    await write(dut, 0x40, 0)
    await write(dut, 0x28, 0)
    await write(dut, 0x00, 0xFFFFF800)
    assert await peek(dut, 0x00) == 0

    # A disabled command write is rejected, including its register contents.
    await write(dut, 0x10, 0x1ABCD)
    assert await peek(dut, 0x10) == 0
    assert await peek(dut, 0x2C) == 2
    assert (await peek(dut, 0x44) & 2) != 0
    await write(dut, 0x2C, 2)
    assert await peek(dut, 0x2C) == 0

    # Combinational reads do not pop RXDATA; an actual empty read does.
    for _ in range(3):
        assert await peek(dut, 0x24) == 0
    assert await peek(dut, 0x2C) == 0
    assert await read(dut, 0x24) == 0
    assert await peek(dut, 0x2C) == 8
    await write(dut, 0x40, 2)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    assert await peek(dut, 0x48) == 2
    await write(dut, 0x2C, 8)
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0

    # Fill, overflow, threshold levels, and flush the TX FIFO.
    await write(dut, 0x28, 3)
    for i in range(8):
        await write(dut, 0x20, 0x80 + i)
        status = await peek(dut, 0x04)
        assert ((status >> 16) & 15) == i + 1
        assert bool(status & (1 << 25)) == (i == 7)
        assert bool((await peek(dut, 0x44)) & 0x10) == (i + 1 <= 3)
    await write(dut, 0x20, 0xEE)
    assert (await peek(dut, 0x2C)) & 4
    assert ((await peek(dut, 0x04)) >> 16) & 15 == 8
    await write(dut, 0x44, 0x30)
    assert (await peek(dut, 0x44) & 0x10) == 0
    await write(dut, 0x00, 0x200)
    assert await peek(dut, 0x00) == 0
    status = await peek(dut, 0x04)
    assert ((status >> 16) & 15) == 0
    assert status & (1 << 24)
    assert (await peek(dut, 0x44)) & 0x10
    await write(dut, 0x2C, 0x3F)
    assert await peek(dut, 0x2C) == 0

    # Writes to read-only and unmapped locations have no effect.
    await write(dut, 0x04, 0xFFFFFFFF)
    await write(dut, 0x1C, 0xFFFFFFFF)
    await write(dut, 0x48, 0xFFFFFFFF)
    await write(dut, 0xFC, 0xFFFFFFFF)
    assert await peek(dut, 0x1C) == 0
    assert await peek(dut, 0xFC) == 0
    assert int(dut.PREADY.value) == 1


async def check_frame(dut, cpol, div, setup, hold, desel,
                      opcode, addrlen, address, dummy, direction, data):
    await reset(dut)
    await write(dut, 0x08, div)
    await write(dut, 0x0C, setup | (hold << 8) | (desel << 16))
    await write(dut, 0x14, address)
    await write(dut, 0x18, len(data))
    await write(dut, 0x00, 1 | (cpol << 1))
    dut.miso_i.value = 1
    if direction:
        for byte in data:
            await write(dut, 0x20, byte)

    cmd = opcode | (addrlen << 8) | (dummy << 10) | (direction << 14)
    await write(dut, 0x10, cmd)

    fields = [(0, bits(opcode, 8))]
    if addrlen == 1:
        fields.append((1, bits(address & 0xFFFFFF, 24)))
    elif addrlen == 2:
        fields.append((1, bits(address, 32)))
    if dummy:
        fields.append((2, [0] * dummy))
    for byte in data:
        fields.append((3, bits(byte, 8) if direction else [0] * 8))

    # Reference state immediately after the CMD access edge.
    state = 0
    seq = 2
    cs = 1
    phase = 0
    remain = 0
    txlevel = len(data) if direction else 0
    rxlevel = 0
    timer = 0
    field = 0
    bit = 0
    started = False

    for cycle in range(10000):
        dut.PADDR.value = 0x04
        await Timer(1, unit="ns")
        status = int(dut.PRDATA.value)
        assert ((status >> 4) & 7) == seq, (cycle, status, seq)
        assert ((status >> 8) & 7) == state, (cycle, status, state)
        assert (status & 1) == (1 if seq else 0)
        assert ((status >> 1) & 1) == (1 - cs)
        assert ((status >> 16) & 15) == txlevel, (cycle, status, txlevel)
        assert ((status >> 20) & 15) == rxlevel, (cycle, status, rxlevel)
        if started:
            assert ((status >> 12) & 3) == phase, (cycle, status, phase)
        assert int(dut.cs_n_o.value) == cs, cycle
        expected_sck = 0 if state == 2 else 1 if state == 3 else cpol
        assert int(dut.sck_o.value) == expected_sck, (cycle, state)
        expected_mosi = fields[field][1][bit] if state in (2, 3) else 0
        assert int(dut.mosi_o.value) == expected_mosi, (cycle, state, field, bit)

        if seq == 0:
            break

        if state == 0:
            cs = 0
            state = 1
            timer = setup
            phase = 0
            remain = len(data)
            started = True
        elif state == 1:
            if timer:
                timer -= 1
            else:
                state = 2
                timer = div
        elif state == 2:
            if timer:
                timer -= 1
            else:
                state = 3
                timer = div
        elif state == 3:
            if timer:
                timer -= 1
            elif bit + 1 < len(fields[field][1]):
                bit += 1
                state = 2
                timer = div
            else:
                if phase == 3:
                    remain -= 1
                    if not direction:
                        rxlevel += 1
                field += 1
                bit = 0
                if field == len(fields):
                    state = 6
                    timer = hold
                else:
                    phase = fields[field][0]
                    if phase == 3 and direction:
                        txlevel -= 1
                    state = 2
                    timer = div
        elif state == 6:
            if timer:
                timer -= 1
            else:
                cs = 1
                state = 0
                seq = 0
        else:
            assert False, state
        await FallingEdge(dut.PCLK)
    else:
        assert False, "frame timed out"

    assert await peek(dut, 0x1C) == 0
    assert await peek(dut, 0x10) == cmd
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, 0x44)) & 1
    assert await peek(dut, 0x2C) == 0
    if not direction:
        for _ in data:
            assert await read(dut, 0x24) == 0xFF
        assert ((await peek(dut, 0x04)) >> 20) & 15 == 0


@cocotb.test()
async def exact_frame_timing_and_contents(dut):
    await start(dut)
    cases = [
        (0, 0, 0, 0, 0, 0x9F, 0, 0x12345678, 0, 0, []),
        (1, 1, 2, 3, 4, 0xA6, 1, 0x91A2B3C4, 5, 1, [0x96, 0x3D]),
        (0, 2, 1, 2, 1, 0x13, 2, 0xE13579AC, 9, 0, [0, 0, 0]),
        (1, 0, 0, 1, 3, 0x5A, 3, 0xFEDCBA98, 1, 1, [0x81]),
        (0, 3, 3, 0, 2, 0x03, 1, 0x00ABCDEF, 15, 0, []),
    ]
    for case in cases:
        await check_frame(dut, *case)


@cocotb.test()
async def tx_stall_start_level_abort_and_nostall(dut):
    await start(dut)
    await write(dut, 0x08, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x00, 1)
    await write(dut, 0x28, 2 << 16)
    await write(dut, 0x18, 3)
    await write(dut, 0x20, 0xA5)
    await write(dut, 0x10, 0x4002)

    # The command is busy but cannot start until TXSTART is met.
    for _ in range(12):
        s = await read(dut, 0x04)
        assert (s & 1) and ((s >> 8) & 7) == 0
        assert int(dut.cs_n_o.value) == 1
    await write(dut, 0x20, 0x5A)
    await wait_status(dut, lambda s: ((s >> 8) & 7) == 4)
    s = await read(dut, 0x04)
    assert (s & 1) and (s & 2)
    assert ((s >> 12) & 3) == 3
    assert await peek(dut, 0x1C) == 1
    assert await peek(dut, 0x2C) == 0
    for _ in range(8):
        s = await read(dut, 0x04)
        assert ((s >> 8) & 7) == 4
        assert (s & 2) != 0

    # Busy and disabled conditions are independently reported.
    await write(dut, 0x00, 0)
    await write(dut, 0x10, 0x77)
    assert await peek(dut, 0x10) == 0x4002
    assert (await peek(dut, 0x2C) & 3) == 3
    await write(dut, 0x2C, 3)
    # EN does not stop an operation already running.
    await write(dut, 0x20, 0xC3)
    await wait_idle(dut)
    assert await peek(dut, 0x1C) == 0
    assert (await peek(dut, 0x44)) & 1

    # A waiting operation can be aborted; remaining length is retained.
    await write(dut, 0x44, 0x3F)
    await write(dut, 0x28, 0)
    await write(dut, 0x00, 1)
    await write(dut, 0x18, 2)
    await write(dut, 0x10, 0x4002)
    await wait_status(dut, lambda s: ((s >> 8) & 7) == 4)
    await write(dut, 0x00, 0x101)
    await wait_idle(dut)
    await FallingEdge(dut.PCLK)
    assert await peek(dut, 0x1C) == 2
    assert (await peek(dut, 0x44) & 0x0D) == 8
    assert (await peek(dut, 0x04) & 8) == 0

    # NOSTALL turns the same empty fetch into an error and abort.
    await write(dut, 0x44, 0x3F)
    await write(dut, 0x00, 5)
    await write(dut, 0x10, 0x4002)
    await wait_idle(dut)
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, 0x2C) & 0x10) != 0
    assert (await peek(dut, 0x44) & 0x0B) == 0x0A
    assert await peek(dut, 0x1C) == 2


@cocotb.test()
async def receive_fifo_stall_flush_and_overrun(dut):
    await start(dut)
    dut.miso_i.value = 1
    await write(dut, 0x08, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x00, 1)
    await write(dut, 0x28, 4 << 8)
    await write(dut, 0x18, 10)
    await write(dut, 0x10, 0x03)
    await wait_status(dut, lambda s: ((s >> 8) & 7) == 5)
    s = await peek(dut, 0x04)
    assert ((s >> 20) & 15) == 8
    assert s & (1 << 27)
    assert s & 2
    assert await peek(dut, 0x1C) == 2
    assert (await peek(dut, 0x44)) & 0x20
    assert await peek(dut, 0x2C) == 0

    assert await read(dut, 0x24) == 0xFF
    await wait_status(dut, lambda s: ((s >> 8) & 7) == 5)
    assert await peek(dut, 0x1C) == 1
    assert await read(dut, 0x24) == 0xFF
    await wait_idle(dut)
    assert await peek(dut, 0x1C) == 0
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 8
    for _ in range(8):
        assert await read(dut, 0x24) == 0xFF
    assert (await peek(dut, 0x44) & 0x20) == 0

    # Flush discards accumulated bytes and command bits read as zero.
    await write(dut, 0x18, 2)
    await write(dut, 0x10, 0x03)
    await wait_idle(dut)
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 2
    await write(dut, 0x00, 0x401)
    assert await peek(dut, 0x00) == 1
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 0

    await write(dut, 0x44, 0x3F)
    await write(dut, 0x00, 5)
    await write(dut, 0x18, 9)
    await write(dut, 0x10, 0x03)
    await wait_idle(dut)
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, 0x2C)) & 0x20
    assert (await peek(dut, 0x44) & 0x0B) == 0x0A
    assert await peek(dut, 0x1C) == 1
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 8


async def capture_frames(dut, count, limit=20000):
    frames = []
    current = []
    previous_cs = 1
    previous_sck = 0
    for _ in range(limit):
        await FallingEdge(dut.PCLK)
        await Timer(1, unit="ns")
        cs = int(dut.cs_n_o.value)
        sck = int(dut.sck_o.value)
        if previous_cs == 1 and cs == 0:
            current = []
        if cs == 0 and previous_sck == 0 and sck == 1:
            current.append(int(dut.mosi_o.value))
        if previous_cs == 0 and cs == 1:
            frames.append(current)
            if len(frames) == count:
                return frames
        previous_cs = cs
        previous_sck = sck
    assert False, "serial frame capture timed out"


@cocotb.test()
async def write_enable_and_polling(dut):
    await start(dut)
    dut.miso_i.value = 0
    await write(dut, 0x08, 1)
    await write(dut, 0x0C, 0x00020000)
    await write(dut, 0x00, 1)
    await write(dut, 0x3C, 0x50)
    await write(dut, 0x30, (3 << 16) | (3 << 8) | 0x35)
    await write(dut, 0x34, 0)
    await write(dut, 0x14, 0x12345678)
    await write(dut, 0x18, 0)
    task = cocotb.start_soon(capture_frames(dut, 3))
    await write(dut, 0x10, 0x10000 | 0x8000 | (1 << 8) | 0x20)
    frames = await task
    assert frames == [
        bits(0x50, 8),
        bits(0x20, 8) + bits(0x345678, 24),
        bits(0x35, 8) + [0] * 8,
    ]
    await wait_idle(dut)
    await FallingEdge(dut.PCLK)
    pollstat = await peek(dut, 0x38)
    assert pollstat == 0x00000100
    assert (await peek(dut, 0x44) & 0x0D) == 1
    assert ((await peek(dut, 0x04)) >> 20) & 15 == 0

    # Poll repeatedly with an asserted status bit, then clear it.
    await write(dut, 0x44, 0x3F)
    await write(dut, 0x30, (80 << 16) | (2 << 8) | 0x05)
    dut.miso_i.value = 1
    await write(dut, 0x10, 0x8000 | 0x9F)
    for _ in range(2000):
        pollstat = await read(dut, 0x38)
        if ((pollstat >> 8) & 0xFF) >= 1:
            break
    else:
        assert False, "first poll did not complete"
    assert (pollstat & 0xFF) == 0xFF
    dut.miso_i.value = 0
    await wait_idle(dut)
    await FallingEdge(dut.PCLK)
    pollstat = await peek(dut, 0x38)
    assert (pollstat & 0xFF) == 0
    assert ((pollstat >> 8) & 0xFF) >= 2
    assert (await peek(dut, 0x44) & 0x0D) == 1


@cocotb.test()
async def polling_timeout_modes(dut):
    await start(dut)
    dut.miso_i.value = 1
    await write(dut, 0x08, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x00, 1)
    await write(dut, 0x30, (20 << 16) | 0x05)
    # Tick-based timeout expires in PWAIT before the first poll.
    await write(dut, 0x34, 3 << 16)
    await write(dut, 0x10, 0x8000 | 0x9F)
    await wait_idle(dut)
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, 0x44) & 0x0D) == 4
    assert (await peek(dut, 0x04)) & 0x80
    assert await peek(dut, 0x38) == 0

    # Poll-count timeout decrements on evaluations, not on ticks.
    await write(dut, 0x44, 0x3F)
    await write(dut, 0x30, 0x05)
    await write(dut, 0x34, (2 << 16) | 0x100)
    await write(dut, 0x10, 0x8000 | 0x9F)
    await wait_idle(dut)
    await FallingEdge(dut.PCLK)
    pollstat = await peek(dut, 0x38)
    assert pollstat == 0x000002FF
    assert (await peek(dut, 0x44) & 0x0D) == 4
    assert (await peek(dut, 0x04)) & 0x80

    # Starting an unarmed sequence clears the expired level.
    dut.miso_i.value = 0
    await write(dut, 0x44, 0x3F)
    await write(dut, 0x34, 0)
    await write(dut, 0x10, 0x8000 | 0x9F)
    await wait_idle(dut)
    await FallingEdge(dut.PCLK)
    assert (await peek(dut, 0x04) & 0x80) == 0
    assert (await peek(dut, 0x44) & 0x0D) == 1
    assert await peek(dut, 0x38) == 0x100
