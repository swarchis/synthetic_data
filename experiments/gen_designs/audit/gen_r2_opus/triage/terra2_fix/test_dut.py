import cocotb
from cocotb.triggers import Timer
from random import Random


async def cycle(dut):
    dut.PCLK.value = 0
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    assert int(dut.PREADY.value) == 1


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    await Timer(1, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    await cycle(dut)
    await cycle(dut)
    dut.PRESETn.value = 1
    await cycle(dut)


async def write(dut, addr, data):
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await cycle(dut)
    dut.PENABLE.value = 1
    await cycle(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


async def read(dut, addr):
    dut.PADDR.value = addr
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await cycle(dut)
    dut.PENABLE.value = 1
    await Timer(1, unit="ns")
    value = int(dut.PRDATA.value)
    await cycle(dut)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    return value


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
    return int(dut.PRDATA.value)


def status_value(busy, stall, tx, rx, count):
    return (
        busy
        | (stall << 1)
        | ((tx == 8) << 2)
        | ((tx == 0) << 3)
        | ((rx == 8) << 4)
        | ((rx == 0) << 5)
        | (tx << 8)
        | (rx << 12)
        | (count << 16)
    )


async def wait_status(dut, mask, value, limit=5000):
    dut.PADDR.value = 0x20
    for unused in range(limit):
        await cycle(dut)
        status = int(dut.PRDATA.value)
        if status & mask == value:
            return status
    assert False, "status wait timed out"


@cocotb.test()
async def registers_and_errors(dut):
    await reset(dut)
    defaults = {
        0x00: 0,
        0x04: 4,
        0x08: 0x30101,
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

    for addr, mask in [
        (0x00, 0x7),
        (0x04, 0xFF),
        (0x08, 0xF0F0F),
        (0x0C, 0x3F3FF),
        (0x10, 0xFFFFFFFF),
        (0x14, 0xFFFF),
        (0x24, 0xFFFFFF0F),
        (0x2C, 0x7),
    ]:
        data = 0x7FFFFFFF if addr == 0x0C else 0xFFFFFFFF
        await write(dut, addr + 0x1002, data)
        assert await peek(dut, addr) == (data & mask), (addr, await peek(dut, addr))

    for addr in [0x1C, 0x20, 0x28, 0x38, 0x3C, 0xFFC]:
        before = await peek(dut, addr)
        await write(dut, addr, 0xFFFFFFFF)
        assert await peek(dut, addr) == before

    await write(dut, 0x2C, 0)  # AUDIT FIX: INTEN was left at 7 by the field sweep
    await write(dut, 0x00, 0)
    await write(dut, 0x0C, 0x8000009F)
    assert await peek(dut, 0x34) == 8
    assert await peek(dut, 0x30) == 2
    assert int(dut.IRQ.value) == 0
    await write(dut, 0x2C, 2)
    assert int(dut.IRQ.value) == 0
    await cycle(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, 2)
    assert await peek(dut, 0x34) == 8
    await write(dut, 0x34, 8)
    assert await peek(dut, 0x30) == 0
    assert int(dut.IRQ.value) == 1
    await cycle(dut)
    assert int(dut.IRQ.value) == 0

    await write(dut, 0x00, 1)
    await write(dut, 0x0C, 0x800003A5)
    assert await peek(dut, 0x34) == 8
    assert await peek(dut, 0x0C) == 0x3A5
    await write(dut, 0x34, 0x1F)

    assert await read(dut, 0x1C) == 0
    assert await peek(dut, 0x34) == 2
    for i in range(8):
        await write(dut, 0x18, 0x100 + i)
    assert await peek(dut, 0x20) == status_value(0, 0, 8, 0, 0)
    await write(dut, 0x18, 0xEE)
    assert await peek(dut, 0x34) == 3
    assert await peek(dut, 0x20) == status_value(0, 0, 8, 0, 0)
    await write(dut, 0x34, 1)
    assert await peek(dut, 0x34) == 2
    await write(dut, 0x00, 0x101)
    assert await peek(dut, 0x00) == 1
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, 0)
    await write(dut, 0x34, 2)
    assert await peek(dut, 0x34) == 0


def bits_of(value, width):
    return [(value >> bit) & 1 for bit in range(width - 1, -1, -1)]


async def check_frame(dut, div, css, csh, mode, late, opcode,
                      amode, address, dummy, direction, data):
    await reset(dut)
    await write(dut, 0x00, 1 | (mode << 1) | (late << 2))
    await write(dut, 0x04, div)
    await write(dut, 0x08, css | (csh << 8) | (2 << 16))
    await write(dut, 0x10, address)
    await write(dut, 0x14, len(data))
    await write(dut, 0x2C, 1)
    if direction:
        for byte in data:
            await write(dut, 0x18, byte)

    cmd = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await write(dut, 0x0C, cmd | 0x80000000)
    assert await peek(dut, 0x0C) == cmd

    cells = bits_of(opcode, 8)
    if amode == 1:
        cells += bits_of(address & 0xFFFFFF, 24)
    elif amode == 2:
        cells += bits_of(address, 32)
    cells += [0] * dummy
    prefix = len(cells)
    for byte in data:
        cells += bits_of(byte, 8) if direction else [0] * 8

    t = div + 1
    total = (css + 2 * len(cells) + csh + 2) * t
    tx = len(data) if direction else 0
    rx = 0
    count = 0
    mosi = 0
    dut.PADDR.value = 0x20

    for elapsed in range(total + 1):
        relative = elapsed - (css + 1) * t
        if relative >= 0 and relative % (2 * t) == 0:
            index = relative // (2 * t)
            if index < len(cells):
                mosi = cells[index]
                if index >= prefix:
                    byte_index = (index - prefix) // 8
                    bit_index = (index - prefix) % 8
                    if bit_index == 0 and direction:
                        tx -= 1
                    if not direction:
                        dut.miso_i.value = (data[byte_index] >> (7 - bit_index)) & 1

        drel = relative - 2 * prefix * t  # AUDIT FIX: data bytes start after the prefix cells
        if drel > 0 and drel % (16 * t) == 0:
            completed = drel // (16 * t)
            if completed <= len(data):
                count = completed
                if not direction:
                    rx = completed

        await cycle(dut)
        if elapsed == total:
            expected_cs = 1
            expected_sck = mode
            expected_mosi = 0
            busy = 0
        else:
            expected_cs = 0
            busy = 1
            expected_mosi = mosi
            if relative < 0 or relative >= 2 * len(cells) * t:
                expected_sck = mode
            else:
                expected_sck = 0 if relative % (2 * t) < t else 1
        assert int(dut.cs_n_o.value) == expected_cs, ("cs", elapsed, total)
        assert int(dut.sck_o.value) == expected_sck, ("sck", elapsed, total)
        assert int(dut.mosi_o.value) == expected_mosi, ("mosi", elapsed)
        expected_status = status_value(busy, 0, tx, rx, count)
        assert int(dut.PRDATA.value) == expected_status, (
            "status", elapsed, int(dut.PRDATA.value), expected_status
        )

    assert await peek(dut, 0x30) == 1
    assert int(dut.IRQ.value) == 0
    await cycle(dut)
    assert int(dut.IRQ.value) == 1
    if not direction:
        for byte in data:
            assert await peek(dut, 0x1C) == byte
            assert await read(dut, 0x1C) == byte
        assert await peek(dut, 0x1C) == 0
    await write(dut, 0x30, 1)
    assert await peek(dut, 0x30) == 0


@cocotb.test()
async def serial_frames(dut):
    rng = Random(314159)
    cases = [
        (0, 0, 0, 0, 0, 0x9F, 0, 0, 0, 0, []),
        (1, 1, 2, 1, 0, 0xA5, 1, 0xD35A69C7, 3, 1, [0x12, 0xA5, 0x80]),
        (2, 2, 1, 0, 0, 0xEB, 2, 0x9182A3B4, 7, 0, [0x96, 0x3C, 0xE1]),
        (2, 0, 0, 1, 1, 0x03, 1, 0x12345678, 1, 0, [0x01, 0xFE, 0x55]),
        (1, 3, 0, 1, 1, 0x02, 2, 0xDEADBEEF, 15, 1, [0x00, 0xFF]),
    ]
    for unused in range(5):
        cases.append((
            rng.choice([1, 2, 3]), rng.randrange(4), rng.randrange(4),
            rng.randrange(2), rng.randrange(2), rng.randrange(256),
            rng.randrange(3), rng.randrange(1 << 32), rng.randrange(16),
            1, [rng.randrange(256) for i in range(rng.randrange(1, 5))]
        ))
    for case in cases:
        await check_frame(dut, *case)


@cocotb.test()
async def fifo_backpressure_and_abort(dut):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 1)
    await write(dut, 0x08, 0)
    await write(dut, 0x14, 2)
    await write(dut, 0x0C, 0x80010002)
    status = await wait_status(dut, 3, 3)
    assert status == status_value(1, 1, 0, 0, 0)
    assert int(dut.cs_n_o.value) == 0
    for unused in range(10):
        await cycle(dut)
        assert int(dut.sck_o.value) == 0
        assert int(dut.cs_n_o.value) == 0
    await write(dut, 0x18, 0xA6)
    status = await wait_status(dut, 0xFFFF0003, 0x00010003)
    assert status == status_value(1, 1, 0, 0, 1)

    await write(dut, 0x0C, 0x80000377)
    assert await peek(dut, 0x34) == 4
    assert await peek(dut, 0x0C) == 0x377
    await write(dut, 0x00, 0x401)
    assert await peek(dut, 0x20) & 1
    await wait_status(dut, 1, 0, 20)
    assert await peek(dut, 0x34) == 0x14
    assert await peek(dut, 0x30) == 2
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, 1)

    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 1)
    await write(dut, 0x08, 0)
    await write(dut, 0x14, 9)
    await write(dut, 0x0C, 0x80000003)
    status = await wait_status(dut, 3, 3)
    assert status == status_value(1, 1, 0, 8, 8)
    assert await read(dut, 0x1C) == 0xFF
    await wait_status(dut, 1, 0)
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 8, 9)
    for unused in range(8):
        assert await read(dut, 0x1C) == 0xFF
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, 9)
    assert await peek(dut, 0x30) == 1


async def poll_case(dut, values, bit, pol, maximum, interval, expected_flag):
    await reset(dut)
    await write(dut, 0x00, 1)
    await write(dut, 0x04, 1)
    await write(dut, 0x08, 0x20000)
    await write(dut, 0x14, 0x1234)
    cfg = bit | (pol << 3) | (maximum << 8) | (interval << 16)
    await write(dut, 0x24, cfg)
    await write(dut, 0x2C, 5)
    dut.miso_i.value = values[0]
    await write(dut, 0x0C, 0x80030005)
    dut.PADDR.value = 0x20
    previous_cs = 1
    starts = []
    ends = []
    for edge in range(3000):
        await cycle(dut)
        cs = int(dut.cs_n_o.value)
        if previous_cs == 1 and cs == 0:
            starts.append(edge)
            index = len(starts) - 1
            assert index < len(values)
            dut.miso_i.value = values[index]
        if previous_cs == 0 and cs == 1:
            ends.append(edge)
        previous_cs = cs
        if not (int(dut.PRDATA.value) & 1):
            break
    else:
        assert False, "poll did not finish"

    assert len(starts) == len(values)
    assert len(ends) == len(values)
    assert starts[0] == 0
    for i in range(len(values)):
        assert ends[i] - starts[i] == 68
        if i:
            assert starts[i] - ends[i - 1] == max(6, interval)
    assert await peek(dut, 0x20) == status_value(0, 0, 0, 0, len(values))
    last = 0xFF if values[-1] else 0
    assert await peek(dut, 0x28) == (len(values) << 8) | last
    assert await peek(dut, 0x30) == expected_flag
    assert int(dut.IRQ.value) == 0
    await cycle(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x30, expected_flag)
    assert await peek(dut, 0x30) == 0


@cocotb.test()
async def polling(dut):
    await poll_case(dut, [0, 0, 1], 5, 1, 5, 11, 1)
    await poll_case(dut, [1, 1, 1], 2, 0, 3, 2, 4)
    await poll_case(dut, [1], 7, 1, 1, 0, 1)
    await poll_case(dut, [0, 0, 1], 0, 1, 0, 7, 1)


@cocotb.test()
async def reset_during_activity(dut):
    await reset(dut)
    await write(dut, 0x00, 7)
    await write(dut, 0x04, 3)
    await write(dut, 0x14, 4)
    await write(dut, 0x18, 0xAB)
    await write(dut, 0x0C, 0x80010002)
    await cycle(dut)
    assert int(dut.cs_n_o.value) == 0
    dut.PRESETn.value = 0
    await Timer(1, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await peek(dut, 0x20) == 0x28
    assert await peek(dut, 0x04) == 4
    await cycle(dut)
    dut.PRESETn.value = 1
    await cycle(dut)
    assert await peek(dut, 0x34) == 0
    assert await peek(dut, 0x30) == 0
