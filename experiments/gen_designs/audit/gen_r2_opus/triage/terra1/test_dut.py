import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def step(self, n=1):
        for unused in range(n):
            self.dut.PCLK.value = 0
            await Timer(5, unit="ns")
            self.dut.PCLK.value = 1
            await Timer(5, unit="ns")
            assert int(self.dut.PREADY.value) == 1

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
        await Timer(2, unit="ns")
        assert int(d.cs_n_o.value) == 1
        assert int(d.sck_o.value) == 0
        assert int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.step(2)
        d.PRESETn.value = 1
        await self.step()

    async def write(self, addr, value):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = value
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        await self.step()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(self.dut.PRDATA.value)

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.step()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return value

    async def wait_idle(self, limit=10000):
        for unused in range(limit):
            if not ((await self.peek(0x20)) & 1):
                return
            await self.step()
        assert False, "command did not finish"


def bits(value, width):
    return [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]


@cocotb.test()
async def registers_and_errors(dut):
    b = Bench(dut)
    await b.reset()

    defaults = [
        (0x00, 0), (0x04, 4), (0x08, 0x30101), (0x0C, 0),
        (0x10, 0), (0x14, 0), (0x18, 0), (0x1C, 0),
        (0x20, 0x28), (0x24, 0x01000000), (0x28, 0),
        (0x2C, 0), (0x30, 0), (0x34, 0), (0x38, 0x53460102),
        (0x3C, 0), (0xFFC, 0),
    ]
    for addr, value in defaults:
        assert await b.peek(addr) == value
        assert await b.peek(0xA5A01000 + addr + 3) == value

    # PRDATA is independent of APB control signals.
    dut.PADDR.value = 0x38
    for sel, enable, write in [(0, 0, 0), (0, 1, 1), (1, 0, 1), (1, 1, 1)]:
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = write
        await Timer(1, unit="ns")
        assert int(dut.PRDATA.value) == 0x53460102
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0

    for addr, value, expected in [
        (0x00, 0xFFFFF0FF, 7),
        (0x04, 0xABCDEFF2, 0xF2),
        (0x08, 0xFFFFFFFF, 0xF0F0F),
        (0x0C, 0x7FFFFFFF, 0x3F3FF),
        (0x10, 0x89ABCDEF, 0x89ABCDEF),
        (0x14, 0xABCDE123, 0xE123),
        (0x24, 0xFFFFFFFF, 0xFFFFFF0F),
        (0x2C, 0xFFFFFFFF, 7),
    ]:
        await b.write(addr + 0x2001, value)
        assert await b.peek(addr) == expected

    for addr in [0x20, 0x28, 0x38, 0x3C, 0xFFC]:
        old = await b.peek(addr)
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == old

    # Setup-only and non-selected cycles must not write.
    dut.PADDR.value = 0x10
    dut.PWDATA.value = 0x12345678
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    await b.step()
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await b.step()
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await b.peek(0x10) == 0x89ABCDEF

    # A disabled start and an invalid address mode both report BADCMD.
    await b.write(0x00, 0)
    await b.write(0x0C, 0x8000009F)
    assert (await b.peek(0x20)) & 1 == 0
    assert await b.peek(0x34) == 8
    assert await b.peek(0x30) == 2
    await b.step()
    assert int(dut.IRQ.value) == 1
    await b.write(0x30, 2)
    assert await b.peek(0x34) == 8
    await b.write(0x34, 8)
    assert await b.peek(0x30) == 0
    await b.step()
    assert int(dut.IRQ.value) == 0
    await b.write(0x00, 1)
    await b.write(0x0C, 0x80000312)
    assert await b.peek(0x0C) == 0x312
    assert await b.peek(0x34) == 8
    assert (await b.peek(0x20)) & 1 == 0

    # Asynchronous reset must work without a clock edge.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await b.peek(0x34) == 0
    assert await b.peek(0x04) == 4


@cocotb.test()
async def fifo_errors_and_flush(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x2C, 2)

    for i in range(8):
        await b.write(0x18, 0x100 + i)
        status = await b.peek(0x20)
        assert (status >> 8) & 15 == i + 1
        assert bool(status & 4) == (i == 7)
        assert not (status & 8)
    await b.write(0x18, 0xEE)
    assert await b.peek(0x34) == 1
    assert (await b.peek(0x20) >> 8) & 15 == 8
    await b.step()
    assert int(dut.IRQ.value) == 1

    assert await b.read(0x1C) == 0
    assert await b.peek(0x34) == 3
    await b.write(0x34, 1)
    assert await b.peek(0x34) == 2
    await b.write(0x34, 0)
    assert await b.peek(0x34) == 2
    await b.write(0x34, 2)
    await b.step()
    assert int(dut.IRQ.value) == 0

    await b.write(0x00, 0x101)
    assert await b.peek(0x00) == 1
    assert await b.peek(0x20) == 0x28
    await b.write(0x18, 0x55)
    await b.write(0x00, 0x400)
    assert await b.peek(0x00) == 0
    assert await b.peek(0x20) == 0x28
    assert await b.peek(0x34) == 0


async def check_frame(b, mode, late, div, css, csh, opcode, amode,
                      address, dummy, direction, payload, miso):
    d = b.dut
    await b.reset()
    d.miso_i.value = miso
    await b.write(0x00, 1 | (mode << 1) | (late << 2))
    await b.write(0x04, div)
    await b.write(0x08, css | (csh << 8) | (2 << 16))
    await b.write(0x10, address)
    await b.write(0x14, len(payload))
    if direction:
        for byte in payload:
            await b.write(0x18, byte)

    command = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await b.write(0x0C, command | 0x80000000)
    assert await b.peek(0x0C) == command
    assert (await b.peek(0x20)) & 1
    assert int(d.cs_n_o.value) == 1

    await b.step()
    assert int(d.cs_n_o.value) == 0
    assert int(d.sck_o.value) == mode
    assert int(d.mosi_o.value) == 0

    prefix = bits(opcode, 8)
    if amode == 1:
        prefix += bits(address & 0xFFFFFF, 24)
    elif amode == 2:
        prefix += bits(address, 32)
    prefix += [0] * dummy
    serial = prefix[:]
    for byte in payload:
        serial += bits(byte if direction else 0, 8)

    t = div + 1
    start_cells = (css + 1) * t
    end_cells = start_cells + 2 * len(serial) * t
    end_frame = end_cells + (csh + 1) * t
    last_mosi = 0

    for elapsed in range(1, end_frame + 1):
        await b.step()
        if elapsed == end_frame:
            expected_cs = 1
            expected_sck = mode
            expected_mosi = 0
        elif elapsed < start_cells:
            expected_cs = 0
            expected_sck = mode
            expected_mosi = 0
        elif elapsed < end_cells:
            expected_cs = 0
            offset = elapsed - start_cells
            index = offset // (2 * t)
            expected_sck = (offset // t) & 1
            last_mosi = serial[index]
            expected_mosi = last_mosi
        else:
            expected_cs = 0
            expected_sck = mode
            expected_mosi = last_mosi

        assert int(d.cs_n_o.value) == expected_cs, ("cs", elapsed)
        assert int(d.sck_o.value) == expected_sck, ("sck", elapsed)
        assert int(d.mosi_o.value) == expected_mosi, ("mosi", elapsed)

        # Check byte counters and FIFO levels at all cell and byte boundaries.
        if elapsed % t == 0:
            status = await b.peek(0x20)
            data_start = start_cells + 2 * len(prefix) * t
            completed = 0
            started = 0
            if elapsed >= data_start:
                completed = min(len(payload), (elapsed - data_start) // (16 * t))
                started = min(len(payload), 1 + (elapsed - data_start) // (16 * t))
            assert (status >> 16) == completed, ("dcount", elapsed, status)
            assert not (status & 2)
            assert bool(status & 1) == (elapsed < end_frame)
            if direction:
                assert (status >> 8) & 15 == len(payload) - started
                assert (status >> 12) & 15 == 0
            else:
                assert (status >> 12) & 15 == completed
                assert (status >> 8) & 15 == 0

    assert await b.peek(0x30) == 1
    if not direction:
        expected_byte = 0xFF if miso else 0
        for unused in payload:
            assert await b.peek(0x1C) == expected_byte
            assert await b.read(0x1C) == expected_byte
        assert await b.peek(0x1C) == 0
    await b.write(0x30, 1)
    assert await b.peek(0x30) == 0


@cocotb.test()
async def serial_frames(dut):
    b = Bench(dut)
    cases = [
        (0, 0, 0, 0, 0, 0x9F, 0, 0, 0, 0, [], 0),
        (1, 1, 1, 2, 3, 0xA5, 1, 0xA1B2C3D4, 5, 1,
         [0x80, 0x01, 0xA5, 0x5A], 0),
        (0, 0, 2, 1, 0, 0x03, 2, 0x81234567, 15, 0,
         [0, 0, 0], 1),
        (1, 0, 0, 0, 1, 0x6B, 0, 0, 3, 0,
         [0] * 8, 0),
        (0, 1, 3, 3, 2, 0xD2, 1, 0x00FEDCBA, 1, 1,
         [0xFF, 0x00, 0x96], 1),
        (1, 1, 1, 0, 0, 0xC3, 2, 0xDEADBEEF, 0, 0,
         [0, 0], 1),
    ]
    for case in cases:
        await check_frame(b, *case)


@cocotb.test()
async def tx_stall_busy_and_abort(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 1)
    await b.write(0x08, 0)
    await b.write(0x14, 1)
    await b.write(0x0C, 0x800100A6)
    await b.step()  # Frame begins.
    await b.step(34)  # Decision after opcode.
    status = await b.peek(0x20)
    assert status & 3 == 3
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0

    # A start while busy is rejected, but its fields are stored.
    await b.write(0x0C, 0x80000355)
    assert await b.peek(0x0C) == 0x355
    assert await b.peek(0x34) == 4
    assert (await b.peek(0x20)) & 3 == 3
    await b.step(7)
    assert (await b.peek(0x20)) & 3 == 3

    await b.write(0x18, 0xD3)
    # The next tick starts the byte; the original command still owns the frame.
    for unused in range(4):
        if not ((await b.peek(0x20)) & 2):
            break
        await b.step()
    assert not ((await b.peek(0x20)) & 2)
    assert int(dut.mosi_o.value) == 1
    await b.wait_idle()
    assert (await b.peek(0x20) >> 16) == 1
    assert await b.peek(0x30) == 3

    # Abort a stalled frame. Hold restarts at the abort edge.
    await b.reset()
    await b.write(0x00, 3)
    await b.write(0x04, 2)
    await b.write(0x08, 2 << 8)
    await b.write(0x14, 1)
    await b.write(0x0C, 0x800100FF)
    await b.step()
    await b.step(51)
    assert (await b.peek(0x20)) & 3 == 3
    assert int(dut.mosi_o.value) == 1
    await b.write(0x00, 0x403)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 1
    assert int(dut.mosi_o.value) == 1
    for unused in range(8):
        await b.step()
        assert int(dut.cs_n_o.value) == 0
    await b.step()
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.mosi_o.value) == 0
    assert (await b.peek(0x20)) & 1 == 0
    assert await b.peek(0x34) == 0x10
    assert await b.peek(0x30) == 2


@cocotb.test()
async def rx_backpressure(dut):
    b = Bench(dut)
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x00, 1)
    await b.write(0x04, 0)
    await b.write(0x08, 0)
    await b.write(0x14, 9)
    await b.write(0x0C, 0x80000003)
    await b.step()  # F
    await b.step(1 + 16 + 8 * 16)
    status = await b.peek(0x20)
    assert status & 3 == 3
    assert status & 0x10
    assert (status >> 12) & 15 == 8
    assert status >> 16 == 8
    await b.step(5)
    assert (await b.peek(0x20)) & 3 == 3

    # At this tick the pop creates room and the ninth byte starts.
    assert await b.read(0x1C) == 0xFF
    status = await b.peek(0x20)
    assert status & 3 == 1
    assert (status >> 12) & 15 == 7
    await b.step(16)
    status = await b.peek(0x20)
    assert status >> 16 == 9
    assert (status >> 12) & 15 == 8
    await b.step()
    assert (await b.peek(0x20)) & 1 == 0
    for unused in range(8):
        assert await b.read(0x1C) == 0xFF
    assert await b.peek(0x20) == (9 << 16) | 0x28
    assert await b.read(0x1C) == 0
    assert await b.peek(0x34) == 2


@cocotb.test()
async def polling_and_interrupts(dut):
    b = Bench(dut)
    for miso, pol, maxpoll, expected_frames, result_flag in [
        (0, 1, 3, 3, 4),
        (1, 1, 3, 1, 1),
        (0, 0, 1, 1, 1),
    ]:
        await b.reset()
        dut.miso_i.value = miso
        await b.write(0x00, 1)
        await b.write(0x04, 1)
        await b.write(0x08, 2 << 16)
        await b.write(0x14, 7)
        await b.write(0x24, (17 << 16) | (maxpoll << 8) | (pol << 3) | 5)
        await b.write(0x2C, 5)
        await b.write(0x0C, 0x80030005)
        await b.step()
        assert int(dut.cs_n_o.value) == 0

        for frame in range(1, expected_frames + 1):
            # CSS=0, opcode plus one status byte, CSH=0, T=2.
            await b.step(66)
            assert int(dut.cs_n_o.value) == 0
            assert await b.peek(0x28) == (frame << 8) | (0xFF if miso else 0)
            status = await b.peek(0x20)
            assert status >> 16 == frame
            assert (status >> 8) & 0xFF == 0
            await b.step(2)
            assert int(dut.cs_n_o.value) == 1
            if frame < expected_frames:
                assert (await b.peek(0x20)) & 1
                assert await b.peek(0x30) == 0
                await b.step(16)
                assert int(dut.cs_n_o.value) == 1
                await b.step()
                assert int(dut.cs_n_o.value) == 0
            else:
                assert (await b.peek(0x20)) & 1 == 0
                assert await b.peek(0x30) == result_flag
                assert int(dut.IRQ.value) == 0
                await b.step()
                assert int(dut.IRQ.value) == 1
                await b.write(0x30, result_flag)
                assert await b.peek(0x30) == 0
                assert int(dut.IRQ.value) == 1
                await b.step()
                assert int(dut.IRQ.value) == 0


@cocotb.test()
async def captured_settings_and_waiting_abort(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 0)
    await b.write(0x08, 0xF0000)
    await b.write(0x0C, 0x8000009F)
    await b.step()  # F
    await b.step(18)  # One setup, 16 cell half-periods, one hold.
    assert int(dut.cs_n_o.value) == 1
    assert await b.peek(0x30) == 1

    # The previous frame's captured deselect time is 16 cycles.
    await b.write(0x30, 1)
    await b.write(0x0C, 0x80000006)
    assert (await b.peek(0x20)) & 1
    assert int(dut.cs_n_o.value) == 1
    await b.write(0x00, 0x401)
    assert (await b.peek(0x20)) & 1 == 0
    assert int(dut.cs_n_o.value) == 1
    assert await b.peek(0x34) == 0x10
    assert await b.peek(0x30) == 2
    await b.step(20)
    assert int(dut.cs_n_o.value) == 1

    # Command fields are captured at start; frame timing is captured at F.
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 1)
    await b.write(0x08, 0)
    await b.write(0x10, 0x12345678)
    await b.write(0x14, 0)
    await b.write(0x0C, 0x800001A5)
    await b.step()  # F
    await b.write(0x04, 0)
    await b.write(0x08, 0xF0F)
    await b.write(0x10, 0xFFFFFFFF)
    await b.write(0x14, 8)
    await b.write(0x00, 0)
    # The running frame uses its old divider and timing, despite these writes.
    # Five edges have elapsed since F; completion remains at F + 132.
    await b.step(126)
    assert int(dut.cs_n_o.value) == 0
    await b.step()
    assert int(dut.cs_n_o.value) == 1
    assert (await b.peek(0x20)) >> 16 == 0
    assert await b.peek(0x30) == 1
