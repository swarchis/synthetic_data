import cocotb
from cocotb.triggers import Timer


async def tick(dut):
    dut.PCLK.value = 0
    await Timer(4, unit="ns")
    dut.PCLK.value = 1
    await Timer(4, unit="ns")
    dut.PCLK.value = 0
    await Timer(2, unit="ns")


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
    await tick(dut)
    await tick(dut)
    dut.PRESETn.value = 1
    await tick(dut)


async def probe(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, unit="ns")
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


async def wait_status(dut, mask, value, limit=5000):
    dut.PADDR.value = 4
    for _ in range(limit):
        await Timer(1, unit="ns")
        status = int(dut.PRDATA.value)
        if status & mask == value:
            return status
        await tick(dut)
    assert False, "status condition did not occur"


async def wait_done(dut, limit=5000):
    await wait_status(dut, 1, 0, limit)
    await tick(dut)


@cocotb.test()
async def registers_fifos_and_interrupts(dut):
    await reset(dut)
    assert int(dut.PREADY.value) == 1
    defaults = {
        0x00: 0,
        0x04: 0x05000000,
        0x08: 3,
        0x0C: 0x00030101,
        0x10: 0,
        0x14: 0,
        0x18: 0,
        0x1C: 0,
        0x20: 0,
        0x24: 0,
        0x28: 0,
        0x2C: 0,
        0x30: 0x00100005,
        0x34: 0x0000000F,
        0x38: 0,
        0x3C: 6,
        0x40: 0,
        0x44: 0x10,
        0x48: 0,
        0x4C: 0,
    }
    for addr in defaults:
        assert await probe(dut, addr) == defaults[addr], (addr, await probe(dut, addr))
        assert await probe(dut, addr | 0xA5000003) == defaults[addr]

    fields = [
        (0x08, 0x000003FF),
        (0x0C, 0x00FF0F0F),
        (0x14, 0xFFFFFFFF),
        (0x18, 0x0000FFFF),
        (0x28, 0x000F0F0F),
        (0x30, 0x00FF07FF),
        (0x34, 0xFFFF01FF),
        (0x3C, 0x000000FF),
        (0x40, 0x0000003F),
    ]
    for addr, mask in fields:
        await write(dut, addr | 0x12000003, 0xFFFFFFFF)
        assert await probe(dut, addr) == mask
        await write(dut, addr, 0xA55A3CC3)
        assert await probe(dut, addr) == (0xA55A3CC3 & mask)

    await write(dut, 0x40, 0)
    await write(dut, 0x28, 0)
    await write(dut, 0x10, 0x12345)
    assert await probe(dut, 0x10) == 0
    assert await probe(dut, 0x2C) == 2
    assert (await probe(dut, 0x44)) & 2

    await write(dut, 0x2C, 2)
    assert await probe(dut, 0x2C) == 0
    assert await read(dut, 0x24) == 0
    assert await probe(dut, 0x2C) == 8

    await write(dut, 0x40, 2)
    assert int(dut.IRQ.value) == 0
    assert await probe(dut, 0x48) == 2
    await tick(dut)
    assert int(dut.IRQ.value) == 1
    await write(dut, 0x2C, 8)
    assert int(dut.IRQ.value) == 1
    await tick(dut)
    assert int(dut.IRQ.value) == 0

    for i in range(8):
        await write(dut, 0x20, 0x80 + i)
        status = await probe(dut, 4)
        assert (status >> 16) & 15 == i + 1
    status = await probe(dut, 4)
    assert status & (1 << 25)
    assert not status & (1 << 24)
    await write(dut, 0x20, 0xEE)
    assert await probe(dut, 0x2C) == 4
    assert (await probe(dut, 4) >> 16) & 15 == 8
    await write(dut, 0x44, 0x3F)
    assert (await probe(dut, 0x44)) & 2
    await write(dut, 0x00, 0x200)
    assert await probe(dut, 0x00) == 0
    assert (await probe(dut, 4) >> 16) & 15 == 0
    assert (await probe(dut, 0x44)) & 0x10
    await write(dut, 0x2C, 0x3F)
    assert await probe(dut, 0x2C) == 0

    await write(dut, 0x4C, 0xFFFFFFFF)
    assert await probe(dut, 0x4C) == 0
    await write(dut, 4, 0xFFFFFFFF)
    assert await probe(dut, 4) == 0x05000000


async def check_frame(dut, div, setup, hold, cpol, opcode, addrlen,
                      address, dummy, direction, length, txbytes, miso):
    await reset(dut)
    dut.miso_i.value = miso
    await write(dut, 0x08, div)
    await write(dut, 0x0C, setup | (hold << 8) | (3 << 16))
    await write(dut, 0x14, address)
    await write(dut, 0x18, length)
    await write(dut, 0x00, 1 | (cpol << 1))
    for byte in txbytes:
        await write(dut, 0x20, byte)
    for _ in range(4):
        await tick(dut)

    cmd = opcode | (addrlen << 8) | (dummy << 10) | (direction << 14)
    await write(dut, 0x10, cmd)
    assert await probe(dut, 0x10) == cmd

    state = 0
    phase = 0
    timer = 0
    bit = 0
    remain = 0
    cs = 1
    busy = 1
    current = 0
    tx = list(txbytes)
    rx = []
    ended = False

    dut.PADDR.value = 4
    for cycle in range(4000):
        if state == 0:
            cs = 0
            state = 1
            timer = setup
            phase = 0
            bit = 7
            remain = length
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
            elif bit:
                bit -= 1
                state = 2
                timer = div
            elif phase == 3:
                if direction:
                    remain -= 1
                    if remain == 0:
                        state = 6
                        timer = hold
                    elif tx:
                        current = tx.pop(0)
                        bit = 7
                        state = 2
                        timer = div
                    else:
                        state = 4
                else:
                    rx.append(0xFF if miso else 0)
                    remain -= 1
                    if remain == 0:
                        state = 6
                        timer = hold
                    else:
                        bit = 7
                        state = 2
                        timer = div
            else:
                if phase == 0 and addrlen in (1, 2):
                    phase = 1
                    bit = 23 if addrlen == 1 else 31
                    state = 2
                    timer = div
                elif phase in (0, 1) and dummy:
                    phase = 2
                    bit = dummy - 1
                    state = 2
                    timer = div
                elif remain:
                    phase = 3
                    if direction:
                        if tx:
                            current = tx.pop(0)
                            bit = 7
                            state = 2
                            timer = div
                        else:
                            state = 4
                    else:
                        bit = 7
                        state = 2
                        timer = div
                else:
                    state = 6
                    timer = hold
        elif state == 4:
            if tx:
                current = tx.pop(0)
                bit = 7
                state = 2
                timer = div
        elif state == 6:
            if timer:
                timer -= 1
            else:
                state = 0
                cs = 1
                busy = 0
                ended = True

        await tick(dut)
        await Timer(1, unit="ns")
        status = int(dut.PRDATA.value)
        expected = busy | ((1 - cs) << 1) | ((2 if busy else 0) << 4)
        expected |= state << 8
        expected |= phase << 12
        expected |= len(tx) << 16
        expected |= len(rx) << 20
        expected |= (1 if not tx else 0) << 24
        expected |= (1 if len(tx) == 8 else 0) << 25
        expected |= (1 if not rx else 0) << 26
        expected |= (1 if len(rx) == 8 else 0) << 27
        mask = (3 | (7 << 4) | (7 << 8) | (3 << 12) |
                (15 << 16) | (15 << 20) | (15 << 24))
        assert status & mask == expected, (cycle, status, expected)
        assert int(dut.cs_n_o.value) == cs
        sck = 0 if state == 2 else 1 if state == 3 else cpol
        assert int(dut.sck_o.value) == sck, (cycle, state)
        mosi = 0
        if state in (2, 3):
            if phase == 0:
                mosi = (opcode >> bit) & 1
            elif phase == 1:
                mosi = (address >> bit) & 1
            elif phase == 3 and direction:
                mosi = (current >> bit) & 1
        assert int(dut.mosi_o.value) == mosi, (cycle, phase, bit)
        if ended:
            break
    assert ended, "frame did not finish"
    assert await probe(dut, 0x1C) == remain
    assert not (await probe(dut, 0x44)) & 1
    await tick(dut)
    assert (await probe(dut, 0x44)) & 1
    assert await probe(dut, 0x2C) == 0
    for byte in rx:
        assert await read(dut, 0x24) == byte
    assert await probe(dut, 0x24) == 0


@cocotb.test()
async def frame_timing_and_contents(dut):
    cases = [
        (0, 0, 0, 0, 0xA5, 0, 0x12345678, 0, 0, 0, [], 0),
        (1, 2, 3, 1, 0x93, 1, 0x12A5C369, 5, 1, 3,
         [0x81, 0x3C, 0xE7], 0),
        (0, 1, 1, 0, 0x6B, 2, 0xD2953AC7, 15, 0, 4, [], 1),
        (3, 0, 2, 1, 0x03, 3, 0xFEDCBA98, 0, 0, 2, [], 0),
        (0, 0, 1, 0, 0x02, 0, 0, 3, 1, 1, [0xB6], 0),
    ]
    for case in cases:
        await check_frame(dut, *case)


@cocotb.test()
async def stalls_abort_and_start_threshold(dut):
    await reset(dut)
    await write(dut, 8, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x28, 3 << 16)
    await write(dut, 0x18, 3)
    await write(dut, 0, 1)
    await write(dut, 0x20, 0x12)
    await write(dut, 0x20, 0x34)
    await write(dut, 0x10, 0x4002)
    for _ in range(20):
        await tick(dut)
        assert int(dut.cs_n_o.value) == 1
    assert (await probe(dut, 4)) & 1
    await write(dut, 0x10, 0xAB)
    assert await probe(dut, 0x10) == 0x4002
    assert (await probe(dut, 0x2C)) & 1
    await write(dut, 0x20, 0x56)
    await wait_done(dut)
    assert (await probe(dut, 0x1C)) == 0
    assert (await probe(dut, 4) >> 16) & 15 == 0

    await reset(dut)
    await write(dut, 8, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 2)
    await write(dut, 0, 1)
    await write(dut, 0x10, 0x4002)
    await wait_status(dut, 7 << 8, 4 << 8)
    assert int(dut.cs_n_o.value) == 0
    assert await probe(dut, 0x1C) == 2
    assert await probe(dut, 0x2C) == 0
    for _ in range(8):
        await tick(dut)
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.mosi_o.value) == 0
    await write(dut, 0x20, 0xA5)
    await tick(dut)
    await wait_status(dut, 7 << 8, 4 << 8)
    assert await probe(dut, 0x1C) == 1
    await write(dut, 0x20, 0x5A)
    await wait_done(dut)
    assert await probe(dut, 0x1C) == 0
    assert (await probe(dut, 0x44)) & 1

    await reset(dut)
    await write(dut, 8, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 1)
    await write(dut, 0, 5)
    await write(dut, 0x10, 0x4002)
    await wait_done(dut)
    assert (await probe(dut, 0x2C)) & 0x10
    assert (await probe(dut, 0x44)) & 8
    assert not (await probe(dut, 0x44)) & 1
    assert await probe(dut, 0x1C) == 1

    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 8, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 9)
    await write(dut, 0, 1)
    await write(dut, 0x10, 0x03)
    await wait_status(dut, 7 << 8, 5 << 8)
    assert (await probe(dut, 4) >> 20) & 15 == 8
    assert await probe(dut, 0x1C) == 1
    assert await read(dut, 0x24) == 0xFF
    await wait_done(dut)
    assert (await probe(dut, 4) >> 20) & 15 == 8
    assert await probe(dut, 0x1C) == 0
    for _ in range(8):
        assert await read(dut, 0x24) == 0xFF

    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 8, 0)
    await write(dut, 0x0C, 0)
    await write(dut, 0x18, 9)
    await write(dut, 0, 5)
    await write(dut, 0x10, 0x03)
    await wait_done(dut)
    assert (await probe(dut, 0x2C)) & 0x20
    assert (await probe(dut, 0x44)) & 8
    assert (await probe(dut, 4) >> 20) & 15 == 8
    assert await probe(dut, 0x1C) == 1


@cocotb.test()
async def write_enable_and_polling(dut):
    await reset(dut)
    dut.miso_i.value = 1
    await write(dut, 8, 0)
    await write(dut, 0x0C, 0x00020000)
    await write(dut, 0x3C, 0x50)
    await write(dut, 0x30, 0x00000335)
    await write(dut, 0x34, (2 << 16) | (1 << 8))
    await write(dut, 0, 1)
    for _ in range(5):
        await tick(dut)
    await write(dut, 0x10, 0x1809F)

    frames = []
    bits = []
    previous_cs = 1
    previous_state = 0
    dut.PADDR.value = 4
    for _ in range(3000):
        await tick(dut)
        await Timer(1, unit="ns")
        status = int(dut.PRDATA.value)
        state = (status >> 8) & 7
        cs = int(dut.cs_n_o.value)
        if previous_cs == 1 and cs == 0:
            bits = []
        if previous_state == 2 and state == 3 and cs == 0:
            bits.append(int(dut.mosi_o.value))
        if previous_cs == 0 and cs == 1:
            frames.append(bits)
        previous_cs = cs
        previous_state = state
        if not status & 1:
            break
    else:
        assert False, "poll operation did not finish"

    def byte_bits(value):
        return [(value >> shift) & 1 for shift in range(7, -1, -1)]

    assert frames == [
        byte_bits(0x50),
        byte_bits(0x9F),
        byte_bits(0x35) + [0] * 8,
        byte_bits(0x35) + [0] * 8,
    ]
    assert await probe(dut, 0x38) == 0x000002FF
    assert (await probe(dut, 4)) & 0x80
    await tick(dut)
    ris = await probe(dut, 0x44)
    assert ris & 4
    assert not ris & 1
    assert (await probe(dut, 4) >> 20) & 15 == 0

    await write(dut, 0x44, 0x3F)
    dut.miso_i.value = 0
    for _ in range(5):
        await tick(dut)
    await write(dut, 0x34, 0)
    await write(dut, 0x10, 0x8005)
    await wait_done(dut)
    pollstat = await probe(dut, 0x38)
    assert pollstat & 0xFFFF == 0x0100
    assert not (await probe(dut, 4)) & 0x80
    ris = await probe(dut, 0x44)
    assert ris & 1
    assert not ris & 4
