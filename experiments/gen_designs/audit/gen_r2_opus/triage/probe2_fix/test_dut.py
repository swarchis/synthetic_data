import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def settle(self):
        await Timer(1, unit="ns")

    async def tick(self):
        await Timer(1, unit="ns")  # AUDIT FIX: let inputs settle before the rising edge
        self.dut.PCLK.value = 1
        await Timer(2, unit="ns")
        self.dut.PCLK.value = 0
        await Timer(2, unit="ns")

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        await self.settle()
        await self.tick()
        await self.tick()
        d.PRESETn.value = 1
        await self.settle()

    async def write(self, addr, value):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = value
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await self.settle()
        return int(self.dut.PRDATA.value)

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        await self.settle()
        value = int(d.PRDATA.value)
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return value

    async def status(self):
        return await self.peek(0x20)


@cocotb.test()
async def registers_and_apb(dut):
    b = Bench(dut)
    await b.reset()
    defaults = {
        0x00: 0, 0x04: 4, 0x08: 0x30101, 0x0C: 0,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0x28, 0x24: 0x01000000, 0x28: 0,
        0x2C: 0, 0x30: 0, 0x34: 0, 0x38: 0x53460102,
    }
    for addr, value in defaults.items():
        assert await b.peek(addr) == value, (addr, value)
    assert int(dut.PREADY.value) == 1
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0

    fields = [
        (0x00, 0xFFFFF8FD, 0x5, 0x7),
        (0x04, 0xABCDEF92, 0x92, 0xFF),
        (0x08, 0xFEDCBA98, 0xC0A08, 0xF0F0F),
        (0x0C, 0x7FFFFFFF, 0x3F3FF, 0x3F3FF),
        (0x10, 0xDEADBEEF, 0xDEADBEEF, 0xFFFFFFFF),
        (0x14, 0xABCDE765, 0xE765, 0xFFFF),
        (0x24, 0xABCDEFAB, 0xABCDEF0B, 0xFFFFFF0F),
        (0x2C, 0xFFFFFFFD, 5, 7),
    ]
    for addr, data, expected, mask in fields:
        await b.write(addr + 0x12345000 + 3, data)
        assert await b.peek(addr) == expected, (addr, await b.peek(addr))
        assert await b.peek(addr + 0x98760001) == expected
        assert expected == (data & mask)

    for addr in (0x1C, 0x20, 0x28, 0x38, 0x3C, 0x100, 0xFFC):
        before = await b.peek(addr)
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == before, addr
    assert await b.peek(0x18) == 0

    # PRDATA does not depend on APB controls. Incomplete transfers do nothing.
    dut.PADDR.value = 0x10
    dut.PWDATA.value = 0x12345678
    for sel, enable, write in ((0, 0, 0), (0, 1, 1), (1, 0, 1), (1, 1, 0)):
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = write
        await b.settle()
        assert int(dut.PRDATA.value) == 0xDEADBEEF
        assert int(dut.PREADY.value) == 1
        await b.tick()
        assert int(dut.PRDATA.value) == 0xDEADBEEF
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0


@cocotb.test()
async def fifo_errors_and_interrupts(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x2C, 2)
    for i in range(8):
        await b.write(0x18, 0x100 + i * 17)
        s = await b.status()
        assert ((s >> 8) & 15) == i + 1
        assert not (s & 8)
        assert bool(s & 4) == (i == 7)
    await b.write(0x18, 0x55)
    assert await b.peek(0x34) == 1
    assert await b.peek(0x30) == 2
    assert int(dut.IRQ.value) == 0
    await b.tick()
    assert int(dut.IRQ.value) == 1

    assert await b.read(0x1C) == 0
    assert await b.peek(0x34) == 3
    await b.write(0x30, 2)
    assert await b.peek(0x34) == 3
    assert await b.peek(0x30) == 2
    await b.write(0x34, 1)
    assert await b.peek(0x34) == 2
    await b.write(0x34, 2)
    assert await b.peek(0x34) == 0
    assert int(dut.IRQ.value) == 1
    await b.tick()
    assert int(dut.IRQ.value) == 0

    await b.write(0x00, 0x107)
    assert await b.peek(0x00) == 7
    assert (await b.status() & 0xF0C) == 8
    await b.write(0x18, 0x12)
    await b.write(0x00, 0x400)
    assert await b.peek(0x00) == 0
    assert (await b.status() & 0xF0C) == 8
    assert await b.peek(0x34) == 0

    # Disabled and invalid-address starts set BADCMD, but still store CMD fields.
    await b.write(0x0C, 0x800102A5)
    assert await b.peek(0x0C) == 0x102A5
    assert await b.peek(0x34) == 8
    assert not (await b.status() & 1)
    await b.write(0x34, 8)
    await b.write(0x00, 1)
    await b.write(0x0C, 0x8000039F)
    assert await b.peek(0x34) == 8
    assert not (await b.status() & 1)
    await b.write(0x34, 8)

    # A second GO while busy reports CMDBUSY even if its AMODE is invalid.
    await b.write(0x0C, 0x800000A5)
    assert await b.status() & 1
    await b.write(0x0C, 0x80000312)
    assert await b.peek(0x34) == 4
    assert await b.peek(0x0C) == 0x312
    await b.write(0x00, 0x401)
    for unused in range(100):
        if not (await b.status() & 1):
            break
        await b.tick()
    assert not (await b.status() & 1)
    assert await b.peek(0x34) == 0x14
    assert not (await b.peek(0x30) & 1)


def bits(value, count):
    return [(value >> i) & 1 for i in range(count - 1, -1, -1)]


async def run_frame(b, mode, late, div, css, csh, amode, dummy,
                    direction, address, opcode, payload, miso):
    d = b.dut
    await b.reset()
    d.miso_i.value = miso
    await b.write(0x00, 1 | (mode << 1) | (late << 2))
    await b.write(0x04, div)
    await b.write(0x08, css | (csh << 8) | (2 << 16))
    await b.write(0x10, address)
    await b.write(0x14, len(payload))
    if direction:
        for value in payload:
            await b.write(0x18, value)
    cmd = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await b.write(0x0C, 0x80000000 | cmd)
    assert await b.status() & 1
    assert int(d.cs_n_o.value) == 1
    await b.tick()
    assert int(d.cs_n_o.value) == 0

    sequence = bits(opcode, 8)
    if amode == 1:
        sequence += bits(address & 0xFFFFFF, 24)
    elif amode == 2:
        sequence += bits(address, 32)
    sequence += [0] * dummy
    prefix = len(sequence)
    for value in payload:
        sequence += bits(value, 8) if direction else [0] * 8

    t = div + 1
    setup = (css + 1) * t
    data_start = setup + 2 * prefix * t
    end = (css + 2 * len(sequence) + csh + 2) * t
    assert int(d.sck_o.value) == mode
    assert int(d.mosi_o.value) == 0

    for delta in range(1, end + 1):
        await b.tick()
        if delta == end:
            expected_cs = 1
            expected_sck = mode
            expected_mosi = 0
        else:
            expected_cs = 0
            if delta < setup:
                expected_sck = mode
                expected_mosi = 0
            elif delta < setup + 2 * len(sequence) * t:
                pos = delta - setup
                cell = pos // (2 * t)
                expected_sck = 1 if pos % (2 * t) >= t else 0
                expected_mosi = sequence[cell]
            else:
                expected_sck = mode
                expected_mosi = sequence[-1]
        assert int(d.cs_n_o.value) == expected_cs, ("cs", delta, end)
        assert int(d.sck_o.value) == expected_sck, ("sck", delta, mode, t)
        assert int(d.mosi_o.value) == expected_mosi, ("mosi", delta, sequence)

        if delta % t == 0:
            s = await b.status()
            completed = max(0, min(len(payload), (delta - data_start) // (16 * t)))
            if direction:
                consumed = 0
                if delta >= data_start and payload:
                    consumed = min(len(payload), 1 + (delta - data_start) // (16 * t))
                txlevel = len(payload) - consumed
                rxlevel = 0
            else:
                txlevel = 0
                rxlevel = completed
            assert ((s >> 16) & 0xFFFF) == completed, (delta, s, completed)
            assert ((s >> 8) & 15) == txlevel, (delta, s, txlevel)
            assert ((s >> 12) & 15) == rxlevel, (delta, s, rxlevel)
            assert not (s & 2), (delta, s)
            assert bool(s & 1) == (delta != end), (delta, s)

    assert await b.peek(0x30) == 1
    if not direction:
        for unused in payload:
            assert await b.peek(0x1C) == (0xFF if miso else 0)
            assert await b.read(0x1C) == (0xFF if miso else 0)
        assert await b.peek(0x1C) == 0
    assert await b.peek(0x34) == 0


@cocotb.test()
async def frame_waveforms(dut):
    b = Bench(dut)
    cases = [
        (0, 0, 0, 0, 0, 0, 0, 0, 0x12345678, 0x9F, [], 0),
        (1, 1, 1, 2, 3, 1, 5, 1, 0xA1B2C3D4, 0x02, [0x96, 0x3C, 0xE1], 0),
        (0, 1, 2, 1, 0, 2, 15, 0, 0x87654321, 0x6B, [0, 0, 0], 1),
        (1, 0, 0, 0, 1, 0, 1, 1, 0, 0x81, [0x80, 0x01, 0x55, 0xAA], 1),
        (0, 0, 3, 3, 2, 1, 0, 0, 0xF00D9876, 0x03, [0, 0], 0),
        (1, 1, 1, 0, 0, 2, 2, 1, 0x01234567, 0xD2, [0x00, 0xFF], 0),
        (1, 0, 2, 1, 1, 0, 0, 0, 0, 0x05, [0], 1),
    ]
    for case in cases:
        await run_frame(b, *case)


@cocotb.test()
async def miso_sampling(dut):
    b = Bench(dut)
    rng = Random(9472)
    for late in (0, 1):
        for div in (0, 1, 3):
            await b.reset()
            await b.write(0x00, 1 | (late << 2))
            await b.write(0x04, div)
            await b.write(0x08, 0)
            await b.write(0x14, 2)
            await b.write(0x0C, 0x800000A5)
            await b.tick()
            assert int(dut.cs_n_o.value) == 0
            t = div + 1
            data_start = (1 + 16) * t
            end = (1 + 2 * (8 + 16) + 1) * t
            history = [0]
            expected = [0, 0]
            for delta in range(1, end + 1):
                value = rng.randrange(2)
                dut.miso_i.value = value
                history.append(value)
                await b.tick()
                for byte in range(2):
                    for bit in range(8):
                        sample = data_start + (byte * 16 + bit * 2) * t
                        sample += (2 if late else 1) * t
                        if delta == sample:
                            expected[byte] = (expected[byte] << 1) | history[delta - 2]
            assert await b.read(0x1C) == expected[0], (late, div, expected)
            assert await b.read(0x1C) == expected[1], (late, div, expected)
            assert await b.peek(0x34) == 0


@cocotb.test()
async def backpressure_and_abort(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 1)
    await b.write(0x08, 0x200)
    await b.write(0x14, 2)
    await b.write(0x0C, 0x80010002)
    for unused in range(100):
        await b.tick()
        if await b.status() & 2:
            break
    assert await b.status() & 2
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    last_mosi = int(dut.mosi_o.value)
    for unused in range(8):
        await b.tick()
        assert await b.status() & 2
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == last_mosi
    await b.write(0x18, 0xA6)
    for unused in range(100):
        await b.tick()
        s = await b.status()
        if (s & 2) and (s >> 16) == 1:
            break
    assert (await b.status() >> 16) == 1
    assert await b.status() & 2
    await b.write(0x18, 0x5B)
    for unused in range(150):
        await b.tick()
        if not (await b.status() & 1):
            break
    assert not (await b.status() & 1)
    assert (await b.status() >> 16) == 2
    assert await b.peek(0x30) == 1

    # A long read stalls when the eighth received byte fills the FIFO.
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x00, 1)
    await b.write(0x04, 0)
    await b.write(0x08, 0)
    await b.write(0x14, 10)
    await b.write(0x0C, 0x80000003)
    for unused in range(250):
        await b.tick()
        if await b.status() & 2:
            break
    s = await b.status()
    assert s & 2
    assert (s >> 16) == 8
    assert ((s >> 12) & 15) == 8
    assert s & 0x10
    assert await b.read(0x1C) == 0xFF
    for unused in range(80):
        await b.tick()
        s = await b.status()
        if (s & 2) and (s >> 16) == 9:
            break
    s = await b.status()
    assert s & 2
    assert (s >> 16) == 9
    assert ((s >> 12) & 15) == 8
    await b.write(0x00, 0x201)
    for unused in range(80):
        await b.tick()
        if not (await b.status() & 1):
            break
    assert not (await b.status() & 1)
    assert (await b.status() >> 16) == 10
    assert ((await b.status() >> 12) & 15) == 1
    assert await b.read(0x1C) == 0xFF

    # Abort a stalled frame: hold is restarted from the abort edge.
    await b.reset()
    await b.write(0x00, 3)
    await b.write(0x04, 2)
    await b.write(0x08, 0x200)
    await b.write(0x14, 1)
    await b.write(0x0C, 0x80010055)
    for unused in range(150):
        await b.tick()
        if await b.status() & 2:
            break
    assert await b.status() & 2
    saved_mosi = int(dut.mosi_o.value)
    await b.write(0x00, 0x403)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 1
    assert int(dut.mosi_o.value) == saved_mosi
    for unused in range(8):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
    await b.tick()
    assert int(dut.cs_n_o.value) == 1
    assert not (await b.status() & 1)
    assert await b.peek(0x34) == 0x10
    assert not (await b.peek(0x30) & 1)


@cocotb.test()
async def polling(dut):
    b = Bench(dut)
    cases = [
        # input, bit, polarity, maxpoll, interval, expected reads, result
        (0, 3, 1, 3, 20, 3, 4),
        (1, 7, 1, 1, 2, 1, 1),
        (0, 0, 0, 5, 30, 1, 1),
        (1, 4, 0, 2, 1, 2, 4),
    ]
    for miso, bit, pol, maximum, interval, count, result in cases:
        await b.reset()
        dut.miso_i.value = miso
        await b.write(0x00, 1)
        await b.write(0x04, 1)
        await b.write(0x08, 0x20000)
        await b.write(0x14, 17)
        await b.write(0x24, bit | (pol << 3) | (maximum << 8) | (interval << 16))
        await b.write(0x2C, result)
        await b.write(0x0C, 0x80030005)
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
        t = 2
        frame_length = (1 + 2 * 16 + 1) * t
        gap = max(3 * t, interval)
        for frame in range(count):
            for delta in range(1, frame_length + 1):
                await b.tick()
                assert int(dut.cs_n_o.value) == (1 if delta == frame_length else 0)
            p = await b.peek(0x28)
            assert p == ((frame + 1) << 8) | (0xFF if miso else 0)
            s = await b.status()
            assert (s >> 16) == frame + 1
            assert ((s >> 8) & 0xFF) == 0
            if frame + 1 < count:
                assert s & 1
                assert await b.peek(0x30) == 0
                for delay in range(1, gap + 1):
                    await b.tick()
                    assert int(dut.cs_n_o.value) == (0 if delay == gap else 1)
            else:
                assert not (s & 1)
        assert await b.peek(0x30) == result
        assert int(dut.IRQ.value) == 0
        await b.tick()
        assert int(dut.IRQ.value) == 1
        await b.write(0x30, result)
        assert await b.peek(0x30) == 0
        assert int(dut.IRQ.value) == 1
        await b.tick()
        assert int(dut.IRQ.value) == 0


@cocotb.test()
async def captured_command_and_frame_settings(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 1)
    await b.write(0x08, 0)
    await b.write(0x10, 0x12345678)
    await b.write(0x14, 0)
    await b.write(0x0C, 0x800001A6)

    # At F, a simultaneous DIV write affects later frames, not this one.
    await b.write(0x04, 0)
    assert int(dut.cs_n_o.value) == 0
    # Change the command registers while the frame is active.
    await b.write(0x10, 0xFEDCBA98)
    await b.write(0x14, 3)
    await b.write(0x0C, 0x00000011)
    sequence = bits(0xA6, 8) + bits(0x345678, 24)
    # Three edges have passed since F. The old DIV is still in force.
    t = 2
    end = (1 + 2 * len(sequence) + 1) * t
    for delta in range(4, end + 1):
        await b.tick()
        if delta == end:
            assert int(dut.cs_n_o.value) == 1
            assert int(dut.mosi_o.value) == 0
        else:
            assert int(dut.cs_n_o.value) == 0
            if delta >= t and delta < t + 2 * len(sequence) * t:
                cell = (delta - t) // (2 * t)
                assert int(dut.mosi_o.value) == sequence[cell]
    assert (await b.status() >> 16) == 0
    assert await b.peek(0x30) == 1
