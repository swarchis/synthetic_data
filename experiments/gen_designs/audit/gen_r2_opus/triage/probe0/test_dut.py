import cocotb
from cocotb.triggers import Timer


async def tick(dut):
    dut.PCLK.value = 0
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    dut.PCLK.value = 0
    await Timer(1, unit="ns")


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
    assert int(dut.PREADY.value) == 1
    await tick(dut)
    await tick(dut)
    dut.PRESETn.value = 1
    await Timer(1, unit="ns")


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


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


async def wait_status(dut, mask, expected, limit):
    for unused in range(limit):
        value = await peek(dut, 0x20)
        if value & mask == expected:
            return value
        await tick(dut)
    assert False, "STATUS did not reach the expected value"


def bits(value, width):
    return [(value >> n) & 1 for n in range(width - 1, -1, -1)]


@cocotb.test()
async def registers_and_errors(dut):
    await reset(dut)
    defaults = {
        0x00: 0,
        0x04: 4,
        0x08: 0x00030101,
        0x0C: 0,
        0x10: 0,
        0x14: 0,
        0x18: 0,
        0x1C: 0,
        0x20: 0x28,
        0x24: 0x01000000,
        0x28: 0,
        0x2C: 0,
        0x30: 0,
        0x34: 0,
        0x38: 0x53460102,
        0x3C: 0,
        0xFFC: 0,
    }
    for addr in defaults:
        assert await peek(dut, addr) == defaults[addr]
        assert await peek(dut, 0xABCD1000 + addr + 3) == defaults[addr]

    # PRDATA is independent of APB control, and read-only/unmapped writes
    # must not change any state.
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    assert await peek(dut, 0x38) == 0x53460102
    dut.PSEL.value = 0
    dut.PWRITE.value = 0
    for addr in (0x1C, 0x20, 0x28, 0x38, 0x3C, 0xFFC):
        await write(dut, addr, 0xFFFFFFFF)
    assert await peek(dut, 0x20) == 0x28
    assert await peek(dut, 0x34) == 0
    assert await peek(dut, 0x38) == 0x53460102

    for addr, mask in (
        (0x00, 0x7),
        (0x04, 0xFF),
        (0x08, 0x000F0F0F),
        (0x0C, 0x0003F3FF),
        (0x10, 0xFFFFFFFF),
        (0x14, 0xFFFF),
        (0x24, 0xFFFFFF0F),
        (0x2C, 0x7),
    ):
        # Avoid GO and action bits while checking stored masks.
        value = 0x7FFFFFFF if addr == 0x0C else 0xFFFFFFFF
        if addr == 0x00:
            value = 0xF8
        await write(dut, addr + 0x2001, value)
        assert await peek(dut, addr) == (value & mask)

    await write(dut, 0x00, 0)
    await write(dut, 0x0C, 0x8000009F)
    assert await peek(dut, 0x0C) == 0x9F
    assert await peek(dut, 0x34) == 8
    assert await peek(dut, 0x30) == 2
    assert int(dut.IRQ.value) == 0
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, 2)
    assert await peek(dut, 0x34) == 8
    await write(dut, 0x34, 0)
    assert await peek(dut, 0x34) == 8
    await write(dut, 0x34, 8)
    assert await peek(dut, 0x34) == 0
    assert int(dut.IRQ.value) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x00, 1)
    await write(dut, 0x0C, 0x80000312)
    assert await peek(dut, 0x34) == 8
    assert (await peek(dut, 0x20)) & 1 == 0
    await write(dut, 0x34, 0x1F)

    # Overflow, empty reads, levels, and clear actions.
    for n in range(8):
        await write(dut, 0x18, 0x100 + n)
        status = await peek(dut, 0x20)
        assert (status >> 8) & 15 == n + 1
    status = await peek(dut, 0x20)
    assert status & 4
    assert not status & 8
    await write(dut, 0x18, 0xEE)
    assert (await peek(dut, 0x20) >> 8) & 15 == 8
    assert await peek(dut, 0x34) == 1
    assert await peek(dut, 0x18) == 0
    assert await peek(dut, 0x1C) == 0
    assert await peek(dut, 0x34) == 1
    assert await read(dut, 0x1C) == 0
    assert await peek(dut, 0x34) == 3
    await write(dut, 0x00, 0x101)
    assert await peek(dut, 0x00) == 1
    assert await peek(dut, 0x20) == 0x28
    await write(dut, 0x34, 1)
    assert await peek(dut, 0x34) == 2
    await write(dut, 0x34, 2)
    assert await peek(dut, 0x30) == 0


async def check_frame(dut, mode, late, div, css, csh, amode,
                      dummy, direction, payload, miso_bytes):
    await reset(dut)
    addr = 0xA6C35A97
    opcode = 0xA9
    await write(dut, 0x04, div)
    await write(dut, 0x08, (2 << 16) | (csh << 8) | css)
    await write(dut, 0x00, 1 | (mode << 1) | (late << 2))
    await write(dut, 0x10, addr)
    length = len(payload) if direction else len(miso_bytes)
    await write(dut, 0x14, length)
    if direction:
        for byte in payload:
            await write(dut, 0x18, byte)

    cells = bits(opcode, 8)
    if amode == 1:
        cells += bits(addr & 0xFFFFFF, 24)
    elif amode == 2:
        cells += bits(addr, 32)
    cells += [0] * dummy
    prefix = len(cells)
    for byte in payload if direction else miso_bytes:
        cells += bits(byte, 8) if direction else [0] * 8

    command = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await write(dut, 0x0C, 0x80000000 | command)
    assert (await peek(dut, 0x20)) & 1
    assert int(dut.cs_n_o.value) == 1
    await tick(dut)
    assert int(dut.cs_n_o.value) == 0

    t = div + 1
    setup = css + 1
    total_half = setup + 2 * len(cells) + csh + 1
    data_start = setup + 2 * prefix
    input_bits = []
    for byte in miso_bytes:
        input_bits += bits(byte, 8)

    for j in range(total_half * t + 1):
        if j:
            # With T >= 4, presenting each bit one cycle before its cell
            # gives the synchronizer enough time for either sample point.
            if not direction:
                for k in range(len(input_bits)):
                    if j == (data_start + 2 * k) * t - 1:
                        dut.miso_i.value = input_bits[k]
            await tick(dut)
        h = j // t
        if j == total_half * t:
            assert int(dut.cs_n_o.value) == 1
            assert int(dut.sck_o.value) == mode
            assert int(dut.mosi_o.value) == 0
        else:
            assert int(dut.cs_n_o.value) == 0
            if h < setup:
                expected_sck = mode
                expected_mosi = 0
            elif h < setup + 2 * len(cells):
                cell = (h - setup) // 2
                expected_sck = (h - setup) % 2
                expected_mosi = cells[cell]
            else:
                expected_sck = mode
                expected_mosi = cells[-1]
            assert int(dut.sck_o.value) == expected_sck, (j, h)
            assert int(dut.mosi_o.value) == expected_mosi, (j, h)

        completed = max(0, min(length, (h - data_start) // 16))
        status = await peek(dut, 0x20)
        assert (status >> 16) == completed, (j, status, completed)
        assert (status & 1) == (0 if j == total_half * t else 1)
        assert not status & 2
        if direction:
            started = 0
            if h >= data_start:
                started = min(length, (h - data_start) // 16 + 1)
            assert (status >> 8) & 15 == length - started
        else:
            assert (status >> 12) & 15 == completed

    assert await peek(dut, 0x30) == 1
    if not direction:
        for byte in miso_bytes:
            assert await peek(dut, 0x1C) == byte
            assert await read(dut, 0x1C) == byte
        assert (await peek(dut, 0x20)) & 0x20


@cocotb.test()
async def frame_timing_and_data(dut):
    await check_frame(dut, 0, 0, 0, 0, 0, 0, 0, 1, [], [])
    await check_frame(dut, 1, 0, 1, 2, 3, 1, 5, 1,
                      [0x96, 0x01, 0xE3], [])
    await check_frame(dut, 0, 1, 2, 1, 0, 2, 15, 1,
                      [0x5A, 0xC7], [])
    await check_frame(dut, 0, 0, 3, 1, 2, 1, 3, 0,
                      [], [0xA5, 0x3C, 0x81])
    await check_frame(dut, 1, 1, 4, 0, 1, 2, 0, 0,
                      [], [0x69, 0xD2])


@cocotb.test()
async def fifo_stalls_and_abort(dut):
    await reset(dut)
    await write(dut, 0x04, 2)
    await write(dut, 0x08, 0x00020200)
    await write(dut, 0x00, 3)
    await write(dut, 0x14, 2)
    await write(dut, 0x0C, 0x80010002)
    await wait_status(dut, 3, 3, 200)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 1
    for unused in range(15):
        await tick(dut)
        assert (await peek(dut, 0x20)) & 3 == 3
        assert int(dut.sck_o.value) == 1
    await write(dut, 0x18, 0xA5)
    await wait_status(dut, 3, 1, 20)
    await wait_status(dut, 3, 3, 150)
    assert (await peek(dut, 0x20) >> 16) == 1
    await write(dut, 0x18, 0x3C)
    await wait_status(dut, 1, 0, 200)
    assert (await peek(dut, 0x20) >> 16) == 2
    assert await peek(dut, 0x30) == 1

    # Nine incoming bytes fill the FIFO and pause before the ninth.
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x04, 1)
    await write(dut, 0x08, 0)
    await write(dut, 0x00, 1)
    await write(dut, 0x14, 9)
    await write(dut, 0x0C, 0x80000003)
    status = await wait_status(dut, 3, 3, 600)
    assert (status >> 16) == 8
    assert (status >> 12) & 15 == 8
    assert status & 0x10
    for unused in range(10):
        await tick(dut)
        assert (await peek(dut, 0x20)) & 3 == 3
    assert await read(dut, 0x1C) == 0xFF
    await wait_status(dut, 1, 0, 150)
    status = await peek(dut, 0x20)
    assert status >> 16 == 9
    assert (status >> 12) & 15 == 8
    for unused in range(8):
        assert await read(dut, 0x1C) == 0xFF
    assert (await peek(dut, 0x20)) & 0x20

    # Abort in a cell: the hold is restarted at the abort edge.
    await reset(dut)
    await write(dut, 0x04, 3)
    await write(dut, 0x08, 0x00020200)
    await write(dut, 0x00, 3)
    await write(dut, 0x14, 1)
    await write(dut, 0x18, 0x72)
    await write(dut, 0x0C, 0x800100A5)
    await tick(dut)
    for unused in range(9):
        await tick(dut)
    assert int(dut.cs_n_o.value) == 0
    old_mosi = int(dut.mosi_o.value)
    await write(dut, 0x00, 0x403)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 1
    assert int(dut.mosi_o.value) == old_mosi
    assert (await peek(dut, 0x20) >> 8) & 15 == 0
    for unused in range(11):
        await tick(dut)
        assert int(dut.cs_n_o.value) == 0
        assert (await peek(dut, 0x20)) & 1
    await tick(dut)
    assert int(dut.cs_n_o.value) == 1
    assert not (await peek(dut, 0x20)) & 1
    assert await peek(dut, 0x34) == 0x10
    assert await peek(dut, 0x30) == 2

    # A new command is waiting for the preceding frame's deselect time.
    await write(dut, 0x0C, 0x8000009F)
    assert int(dut.cs_n_o.value) == 1
    assert (await peek(dut, 0x20)) & 1
    await write(dut, 0x00, 0x403)
    assert int(dut.cs_n_o.value) == 1
    assert not (await peek(dut, 0x20)) & 1
    assert await peek(dut, 0x34) == 0x10


@cocotb.test()
async def polling_and_interrupts(dut):
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x04, 1)
    await write(dut, 0x08, 0x00010000)
    await write(dut, 0x00, 1)
    await write(dut, 0x2C, 4)
    # Test bit 3 for zero; all-one status never matches.
    await write(dut, 0x24, (13 << 16) | (3 << 8) | 3)
    await write(dut, 0x14, 7)
    await write(dut, 0x0C, 0x80020005)

    cycle = 0
    falls = []
    rises = []
    previous = int(dut.cs_n_o.value)
    for unused in range(500):
        await tick(dut)
        cycle += 1
        current = int(dut.cs_n_o.value)
        if previous == 1 and current == 0:
            falls.append(cycle)
        if previous == 0 and current == 1:
            rises.append(cycle)
        previous = current
        if len(rises) == 3:
            break
    assert len(falls) == 3 and len(rises) == 3
    # 8 opcode cells, 8 status cells, one setup and one hold.
    for n in range(3):
        assert rises[n] - falls[n] == 68
    assert falls[1] - rises[0] == 13
    assert falls[2] - rises[1] == 13
    assert not (await peek(dut, 0x20)) & 1
    assert (await peek(dut, 0x20)) >> 16 == 3
    assert await peek(dut, 0x28) == 0x03FF
    assert await peek(dut, 0x30) == 4
    assert int(dut.IRQ.value) == 0
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, 4)
    assert await peek(dut, 0x30) == 0
    assert int(dut.IRQ.value) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 0

    # Matching has priority over timeout when both occur on the first read.
    await write(dut, 0x2C, 1)
    await write(dut, 0x24, (1 << 8) | 8 | 7)
    await write(dut, 0x0C, 0x80030035)
    await wait_status(dut, 1, 0, 200)
    assert await peek(dut, 0x28) == 0x01FF
    assert (await peek(dut, 0x20) >> 16) == 1
    assert await peek(dut, 0x30) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, 1)
    await tick(dut)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def command_latching_and_busy(dut):
    await reset(dut)
    await write(dut, 0x04, 3)
    await write(dut, 0x08, 0)
    await write(dut, 0x00, 1)
    await write(dut, 0x10, 0x12345678)
    await write(dut, 0x14, 1)
    await write(dut, 0x18, 0xD3)
    await write(dut, 0x0C, 0x800101A6)
    await tick(dut)
    assert int(dut.cs_n_o.value) == 0

    # These writes change the register image, not the active command.
    await write(dut, 0x10, 0xFFFFFFFF)
    await write(dut, 0x14, 0)
    await write(dut, 0x00, 0)
    await write(dut, 0x0C, 0x80000355)
    assert await peek(dut, 0x0C) == 0x355
    assert await peek(dut, 0x34) == 4
    await wait_status(dut, 1, 0, 500)
    assert (await peek(dut, 0x20) >> 16) == 1
    assert (await peek(dut, 0x20) >> 8) & 15 == 0
    assert await peek(dut, 0x30) == 3
    await write(dut, 0x34, 4)
    assert await peek(dut, 0x30) == 1
    await write(dut, 0x30, 1)
    assert await peek(dut, 0x30) == 0
