import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.cycle = 0

    async def step(self, count=1):
        for unused in range(count):
            await Timer(5, unit="ns")
            self.dut.PCLK.value = 1
            await Timer(5, unit="ns")
            self.cycle += 1
            assert int(self.dut.PREADY.value) == 1
            self.dut.PCLK.value = 0

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        d.PRESETn.value = 0
        await Timer(1, unit="ns")
        assert int(d.cs_n_o.value) == 1
        assert int(d.sck_o.value) == 0
        assert int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.step(2)
        d.PRESETn.value = 1
        await self.step()

    def idle(self, addr=0x20):
        self.dut.PSEL.value = 0
        self.dut.PENABLE.value = 0
        self.dut.PWRITE.value = 0
        self.dut.PADDR.value = addr

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(self.dut.PRDATA.value)

    async def write(self, addr, data):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        await self.step()
        self.idle()

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.step()
        self.idle()
        return value


def bits(value, width):
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


async def wait_idle(b, limit=5000):
    b.idle()
    for unused in range(limit):
        await Timer(1, unit="ns")
        if not (int(b.dut.PRDATA.value) & 1):
            return
        await b.step()
    assert False, "command did not finish"


@cocotb.test()
async def registers_and_errors(dut):
    b = Bench(dut)
    await b.reset()

    defaults = {
        0x00: 0, 0x04: 4, 0x08: 0x30101, 0x0C: 0,
        0x10: 0, 0x14: 0, 0x18: 0, 0x1C: 0,
        0x20: 0x28, 0x24: 0x01000000, 0x28: 0,
        0x2C: 0, 0x30: 0, 0x34: 0, 0x38: 0x53460102,
        0x3C: 0, 0xFFC: 0,
    }
    for addr, expected in defaults.items():
        assert await b.peek(addr) == expected

    for addr, mask in [
        (0x00, 0x7), (0x04, 0xFF), (0x08, 0xF0F0F),
        (0x0C, 0x3F3FF), (0x10, 0xFFFFFFFF),
        (0x14, 0xFFFF), (0x24, 0xFFFFFF0F), (0x2C, 7),
    ]:
        value = 0x7FFFFFFF if addr == 0x0C else 0xFFFFFFFF
        if addr == 0x00:
            value = 0xF8FF
        await b.write(addr + 0x2001, value)
        assert await b.peek(addr + 3) == (value & mask), hex(addr)

    for addr in (0x1C, 0x20, 0x28, 0x38, 0x3C, 0x7FC):
        before = await b.peek(addr)
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == before

    # PRDATA is independent of all APB control signals.
    dut.PADDR.value = 0x1234503A
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x53460102
    b.idle()

    await b.write(0x00, 0)
    await b.write(0x34, 0x1F)
    await b.write(0x2C, 2)
    await b.write(0x0C, 0x8000009F)
    assert await b.peek(0x34) == 8
    assert await b.peek(0x30) == 2
    # IRQ uses the pre-edge interrupt state.
    assert int(dut.IRQ.value) == 0
    await b.step()
    assert int(dut.IRQ.value) == 1
    await b.write(0x30, 2)
    assert await b.peek(0x34) == 8
    await b.write(0x34, 8)
    assert int(dut.IRQ.value) == 1
    await b.step()
    assert int(dut.IRQ.value) == 0

    await b.write(0x00, 1)
    await b.write(0x0C, 0x8000035A)
    assert await b.peek(0x34) == 8
    assert await b.peek(0x0C) == 0x35A
    await b.write(0x34, 0x1F)
    assert await b.peek(0x34) == 0

    assert await b.read(0x1C) == 0
    assert await b.peek(0x34) == 2
    await b.write(0x34, 0)
    assert await b.peek(0x34) == 2
    await b.write(0x34, 2)

    for n in range(8):
        await b.write(0x18, 0xA0 + n)
        status = await b.peek(0x20)
        assert (status >> 8) & 15 == n + 1
        assert bool(status & 4) == (n == 7)
        assert not (status & 8)
    await b.write(0x18, 0xEE)
    assert await b.peek(0x34) == 1
    assert ((await b.peek(0x20)) >> 8) & 15 == 8
    await b.write(0x00, 0x101)
    assert ((await b.peek(0x20)) & 0xF0C) == 8
    assert await b.peek(0x00) == 1


@cocotb.test()
async def exact_serial_frames(dut):
    rng = Random(314159)
    cases = [
        (0, 0, 0, 0, 0, 0, 0, 3),
        (1, 1, 0, 0, 1, 3, 3, 4),
        (2, 0, 1, 1, 2, 1, 4, 3),
        (0, 1, 1, 1, 0, 15, 1, 5),
        (1, 0, 0, 1, 3, 2, 8, 3),
        (2, 1, 1, 0, 1, 0, 8, 4),
        (0, 0, 1, 0, 2, 7, 2, 3),
        (2, 1, 0, 1, 0, 4, 0, 6),
    ]
    for amode, mode, late, direction, css, dummy, length, period in cases:
        b = Bench(dut)
        await b.reset()
        opcode = rng.randrange(256)
        address = rng.randrange(1 << 32)
        data = [rng.randrange(256) for unused in range(length)]
        csh = (css + 1) % 4
        await b.write(0x00, 1 | (mode << 1) | (late << 2))
        await b.write(0x04, period - 1)
        await b.write(0x08, css | (csh << 8) | (2 << 16))
        await b.write(0x10, address)
        await b.write(0x14, length)
        if direction:
            for byte in data:
                await b.write(0x18, byte)

        cells = bits(opcode, 8)
        if amode == 1:
            cells += bits(address & 0xFFFFFF, 24)
        elif amode == 2:
            cells += bits(address, 32)
        cells += [0] * dummy
        prefix = len(cells)
        for byte in data:
            cells += bits(byte if direction else 0, 8)

        cmd = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
        await b.write(0x0C, 0x80000000 | cmd)
        assert await b.peek(0x0C) == cmd
        assert int(dut.cs_n_o.value) == 1
        assert (await b.peek(0x20)) & 1
        b.idle()
        await b.step()
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == mode
        assert int(dut.mosi_o.value) == 0

        setup = css + 1
        hold = csh + 1
        end_tick = setup + 2 * len(cells) + hold
        sck = mode
        mosi = 0
        txlevel = length if direction else 0
        rxlevel = 0
        completed = 0
        for elapsed in range(1, end_tick * period + 1):
            if elapsed % period == 0:
                tick = elapsed // period
                if setup <= tick < setup + 2 * len(cells):
                    cell = (tick - setup) // 2
                    phase = (tick - setup) % 2
                    if phase == 0:
                        sck = 0
                        mosi = cells[cell]
                        if cell >= prefix:
                            byte_index = (cell - prefix) // 8
                            bit_index = (cell - prefix) % 8
                            if not direction:
                                dut.miso_i.value = (data[byte_index] >> (7 - bit_index)) & 1
                            if direction and bit_index == 0:
                                txlevel -= 1
                    else:
                        sck = 1
                elif tick >= setup + 2 * len(cells):
                    sck = mode

                # A byte ends at the same edge as the following cell starts.
                delta = tick - (setup + 2 * prefix)
                if delta > 0 and delta % 16 == 0 and delta <= 16 * length:
                    completed += 1
                    if not direction:
                        rxlevel += 1

                if tick == end_tick:
                    mosi = 0

            await b.step()
            final = elapsed == end_tick * period
            assert int(dut.cs_n_o.value) == int(final), (cases, elapsed)
            assert int(dut.sck_o.value) == sck, elapsed
            assert int(dut.mosi_o.value) == mosi, elapsed
            status = int(dut.PRDATA.value)
            expected = (
                (0 if final else 1)
                | (4 if txlevel == 8 else 0)
                | (8 if txlevel == 0 else 0)
                | (16 if rxlevel == 8 else 0)
                | (32 if rxlevel == 0 else 0)
                | (txlevel << 8)
                | (rxlevel << 12)
                | (completed << 16)
            )
            assert status == expected, (hex(status), hex(expected), elapsed)

        assert await b.peek(0x30) == 1
        if not direction:
            for byte in data:
                assert await b.read(0x1C) == byte
            assert await b.peek(0x1C) == 0
        assert await b.peek(0x34) == 0


@cocotb.test()
async def fifo_backpressure(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 0)
    await b.write(0x08, 0)
    await b.write(0x14, 1)
    await b.write(0x0C, 0x800100A5)
    await b.step()  # frame start
    await b.step(17)  # setup and opcode
    status = await b.peek(0x20)
    assert status & 3 == 3
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 1
    await b.step(5)
    assert (await b.peek(0x20)) & 3 == 3

    # A push on a decision edge cannot satisfy that same decision.
    await b.write(0x18, 0x96)
    assert (await b.peek(0x20)) & 2
    b.idle()
    await b.step()
    assert not (int(dut.PRDATA.value) & 2)
    assert int(dut.mosi_o.value) == 1
    expected_bits = bits(0x96, 8)
    for n in range(1, 17):
        await b.step()
        if n < 16:
            assert int(dut.sck_o.value) == n % 2
            assert int(dut.mosi_o.value) == expected_bits[n // 2]
    await b.step()
    assert int(dut.cs_n_o.value) == 1
    assert await b.peek(0x20) == 0x10028
    assert await b.peek(0x30) == 1

    # A full RX FIFO pauses before byte 9; a read on a tick releases it.
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x00, 1)
    await b.write(0x04, 0)
    await b.write(0x08, 0)
    await b.write(0x14, 10)
    await b.write(0x0C, 0x80000003)
    await b.step()
    await b.step(17 + 8 * 16)
    status = await b.peek(0x20)
    assert status == (1 | 2 | 8 | 16 | (8 << 12) | (8 << 16))
    assert await b.read(0x1C) == 0xFF
    assert not ((await b.peek(0x20)) & 2)
    await b.step(16)
    status = await b.peek(0x20)
    assert status & 2
    assert (status >> 16) == 9
    assert ((status >> 12) & 15) == 8
    assert await b.read(0x1C) == 0xFF
    await b.step(17)
    assert int(dut.cs_n_o.value) == 1
    assert (await b.peek(0x20)) >> 16 == 10
    for unused in range(8):
        assert await b.read(0x1C) == 0xFF
    assert await b.peek(0x34) == 0


async def poll_run(dut, match_last):
    b = Bench(dut)
    await b.reset()
    dut.miso_i.value = 0
    await b.write(0x00, 1)
    await b.write(0x04, 1)
    # T=2, deselect minimum 6 cycles, interval 13 cycles.
    await b.write(0x08, 2 << 16)
    await b.write(0x14, 9)
    await b.write(0x24, (13 << 16) | (3 << 8) | 8 | 5)
    await b.write(0x2C, 5)
    await b.write(0x0C, 0x80030005)
    b.idle()
    await b.step()
    assert int(dut.cs_n_o.value) == 0
    for frame in range(3):
        start_cycle = b.cycle
        await b.step(68)
        assert b.cycle == start_cycle + 68
        assert int(dut.cs_n_o.value) == 1
        pollstat = await b.peek(0x28)
        expected_byte = 0xFF if frame == 2 and match_last else 0
        assert pollstat == ((frame + 1) << 8) | expected_byte
        status = await b.peek(0x20)
        assert status >> 16 == frame + 1
        assert ((status >> 8) & 0xFF) == 0
        if frame < 2:
            assert status & 1
            if frame == 1 and match_last:
                dut.miso_i.value = 1
            b.idle()
            await b.step(12)
            assert int(dut.cs_n_o.value) == 1
            await b.step()
            assert int(dut.cs_n_o.value) == 0
        else:
            assert not (status & 1)
            assert await b.peek(0x30) == (1 if match_last else 4)
            assert int(dut.IRQ.value) == 0
            await b.step()
            assert int(dut.IRQ.value) == 1
    assert await b.peek(0x34) == 0


@cocotb.test()
async def polling_match_and_timeout(dut):
    await poll_run(dut, True)
    await poll_run(dut, False)


@cocotb.test()
async def abort_and_busy_rejection(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 2)
    await b.write(0x08, (2 << 8) | (4 << 16))
    await b.write(0x14, 1)
    await b.write(0x18, 0x55)
    await b.write(0x0C, 0x8001009F)
    await b.step()
    assert int(dut.cs_n_o.value) == 0

    await b.write(0x0C, 0x80000311)
    assert await b.peek(0x34) == 4
    assert await b.peek(0x0C) == 0x311
    await b.write(0x34, 4)
    await b.write(0x00, 0x401)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    assert ((await b.peek(0x20)) >> 8) & 15 == 0
    for unused in range(8):
        await b.step()
        assert int(dut.cs_n_o.value) == 0
    await b.step()
    assert int(dut.cs_n_o.value) == 1
    assert not ((await b.peek(0x20)) & 1)
    assert await b.peek(0x34) == 16
    assert await b.peek(0x30) == 2

    # The just-ended frame enforces deselect time. Abort a new command
    # while it is waiting, before its first frame can begin.
    await b.write(0x34, 16)
    await b.write(0x0C, 0x80000006)
    assert (await b.peek(0x20)) & 1
    assert int(dut.cs_n_o.value) == 1
    await b.write(0x00, 0x401)
    assert int(dut.cs_n_o.value) == 1
    assert not ((await b.peek(0x20)) & 1)
    assert await b.peek(0x34) == 16
    assert await b.peek(0x30) == 2
