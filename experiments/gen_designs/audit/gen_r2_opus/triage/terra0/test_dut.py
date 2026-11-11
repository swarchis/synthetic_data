import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def tick(self, count=1):
        for unused in range(count):
            await Timer(4, unit="ns")
            self.dut.PCLK.value = 1
            await Timer(1, unit="ns")
            self.dut.PCLK.value = 0
            await Timer(1, unit="ns")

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
        await Timer(2, unit="ns")
        assert int(d.cs_n_o.value) == 1
        assert int(d.sck_o.value) == 0
        assert int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
        assert int(d.PREADY.value) == 1
        await self.tick(3)
        d.PRESETn.value = 1
        await self.tick()

    async def write(self, addr, data):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        await self.tick()
        d.PENABLE.value = 1
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        await self.tick()
        d.PENABLE.value = 1
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return value

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(self.dut.PRDATA.value)

    async def wait_idle(self, limit=10000):
        for unused in range(limit):
            if not (await self.peek(0x20) & 1):
                return
            await self.tick()
        assert False, "command did not finish"


def status_value(busy, stall, tx, rx, count):
    return (
        (busy & 1)
        | ((stall & 1) << 1)
        | (int(tx == 8) << 2)
        | (int(tx == 0) << 3)
        | (int(rx == 8) << 4)
        | (int(rx == 0) << 5)
        | (tx << 8)
        | (rx << 12)
        | (count << 16)
    )


@cocotb.test()
async def registers_and_errors(dut):
    b = Bench(dut)
    await b.reset()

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
    }
    for addr, value in defaults.items():
        assert await b.peek(addr) == value
        assert await b.peek(0x12345000 + addr + 3) == value
    for addr in (0x3C, 0x40, 0x100, 0xFFC):
        assert await b.peek(addr) == 0

    # PRDATA is independent of APB controls.
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    assert await b.peek(0x38) == 0x53460102
    dut.PSEL.value = 0
    dut.PWRITE.value = 0

    cases = [
        (0x00, 0xFFFFF8FE, 6),
        (0x04, 0x123456AB, 0xAB),
        (0x08, 0xFFFFFFFF, 0x000F0F0F),
        (0x0C, 0x7FFFFFFF, 0x0003F3FF),
        (0x10, 0xA5963C7E, 0xA5963C7E),
        (0x14, 0x89ABCDEF, 0xCDEF),
        (0x24, 0xFFFFFFFF, 0xFFFFFF0F),
        (0x2C, 0xFFFFFFFD, 5),
    ]
    for addr, written, expected in cases:
        await b.write(0xABC00000 + addr + 2, written)
        assert await b.peek(addr) == expected, "register mask at %x" % addr

    for addr in (0x20, 0x28, 0x38, 0x3C, 0xFFC):
        before = await b.peek(addr)
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == before

    # Invalid starts store the command but do not become busy.
    await b.write(0x00, 0)
    await b.write(0x0C, 0x800112A5)
    assert await b.peek(0x0C) == 0x000112A5
    assert await b.peek(0x34) == 8
    assert await b.peek(0x30) == 2
    assert not (await b.peek(0x20) & 1)

    await b.write(0x2C, 2)
    # IRQ uses the old INTEN and old interrupt flags.
    await b.tick()
    assert int(dut.IRQ.value) == 1
    await b.write(0x34, 0)
    assert await b.peek(0x34) == 8
    await b.write(0x30, 2)
    assert await b.peek(0x34) == 8
    await b.write(0x34, 8)
    assert await b.peek(0x34) == 0
    assert int(dut.IRQ.value) == 1
    await b.tick()
    assert int(dut.IRQ.value) == 0

    await b.write(0x00, 1)
    await b.write(0x0C, 0x8000035A)
    assert await b.peek(0x34) == 8
    assert not (await b.peek(0x20) & 1)
    await b.write(0x34, 0x1F)

    # Overflow, empty read, and FIFO flushes.
    for i in range(8):
        await b.write(0x18, 0x100 + i)
    assert await b.peek(0x20) == status_value(0, 0, 8, 0, 0)
    await b.write(0x18, 0xEE)
    assert await b.peek(0x34) == 1
    assert await b.peek(0x20) == status_value(0, 0, 8, 0, 0)
    assert await b.peek(0x18) == 0
    assert await b.read(0x1C) == 0
    assert await b.peek(0x34) == 3
    await b.write(0x34, 1)
    assert await b.peek(0x34) == 2
    await b.write(0x00, 0x101)
    assert await b.peek(0x00) == 1
    assert await b.peek(0x20) == status_value(0, 0, 0, 0, 0)
    await b.write(0x34, 2)
    assert await b.peek(0x30) == 0


async def run_frame(b, opcode, amode, address, dummy, direction, data,
                    div, css, csh, csd, mode, late, miso):
    d = b.dut
    nbytes = len(data)
    await b.write(0x00, 0x301 | (mode << 1) | (late << 2))
    await b.write(0x04, div)
    await b.write(0x08, css | (csh << 8) | (csd << 16))
    await b.write(0x10, address)
    await b.write(0x14, nbytes)
    d.miso_i.value = miso
    if direction:
        for byte in data:
            await b.write(0x18, byte)
    # Ensure the previous frame's deselect requirement has expired.
    await b.tick(100)
    cmd = opcode | (amode << 8) | (dummy << 12) | (direction << 16)
    await b.write(0x0C, cmd | 0x80000000)
    assert await b.peek(0x20) == status_value(1, 0, nbytes if direction else 0, 0, 0)
    assert int(d.cs_n_o.value) == 1

    bits = [(opcode >> i) & 1 for i in range(7, -1, -1)]
    if amode == 1:
        bits += [(address >> i) & 1 for i in range(23, -1, -1)]
    elif amode == 2:
        bits += [(address >> i) & 1 for i in range(31, -1, -1)]
    bits += [0] * dummy
    prefix = len(bits)
    for byte in data:
        if direction:
            bits += [(byte >> i) & 1 for i in range(7, -1, -1)]
        else:
            bits += [0] * 8

    t = div + 1
    first = (css + 1) * t
    end_cells = first + 2 * len(bits) * t
    end_frame = end_cells + (csh + 1) * t
    sck_events = {}
    mosi_events = {}
    for i, bit in enumerate(bits):
        start = first + 2 * i * t
        sck_events[start] = 0
        sck_events[start + t] = 1
        mosi_events[start] = bit
    sck_events[end_cells] = mode
    mosi_events[end_frame] = 0

    expected_sck = mode
    expected_mosi = 0
    for offset in range(end_frame + 1):
        await b.tick()
        if offset in sck_events:
            expected_sck = sck_events[offset]
        if offset in mosi_events:
            expected_mosi = mosi_events[offset]
        expected_cs = int(offset == end_frame)
        assert int(d.cs_n_o.value) == expected_cs, "CS at offset %d" % offset
        assert int(d.sck_o.value) == expected_sck, "SCK at offset %d" % offset
        assert int(d.mosi_o.value) == expected_mosi, "MOSI at offset %d" % offset
        assert int(d.PREADY.value) == 1

        # Check byte accounting and FIFO levels at every edge.
        completed = 0
        started = 0
        for j in range(nbytes):
            byte_start = first + 2 * (prefix + 8 * j) * t
            byte_end = byte_start + 16 * t
            if offset >= byte_start:
                started += 1
            if offset >= byte_end:
                completed += 1
        tx = nbytes - started if direction else 0
        rx = 0 if direction else completed
        expected_status = status_value(int(offset < end_frame), 0, tx, rx, completed)
        actual_status = await b.peek(0x20)
        assert actual_status == expected_status, (
            "STATUS at offset %d: got %08x expected %08x"
            % (offset, actual_status, expected_status)
        )

    assert await b.peek(0x30) & 1
    if not direction:
        for unused in data:
            assert await b.read(0x1C) == (0xFF if miso else 0)
        assert await b.peek(0x1C) == 0
    await b.write(0x30, 1)
    assert await b.peek(0x30) == 0


@cocotb.test()
async def serial_frames(dut):
    b = Bench(dut)
    await b.reset()
    rng = Random(87123)
    cases = [
        (0x9F, 0, 0x12345678, 0, 0, [], 0, 0, 0, 0, 0, 0, 0),
        (0xA5, 1, 0xD17B39E2, 3, 1, [0x96, 0x3C, 0xA5], 1, 2, 3, 2, 0, 0, 0),
        (0x6B, 2, 0xD26F9138, 15, 1, [0x80, 0x01, 0xFF, 0x00], 2, 0, 1, 1, 1, 1, 1),
        (0x03, 1, 0x12FEDCBA, 1, 0, [0, 0, 0], 3, 3, 0, 3, 0, 1, 1),
        (0x5A, 2, 0x817E42C3, 7, 0, [0] * 8, 0, 1, 2, 1, 1, 0, 0),
        (0xF0, 0, 0, 0, 1, [0xA5] * 8, 0, 0, 0, 0, 1, 1, 0),
    ]
    for unused in range(4):
        length = rng.randrange(0, 6)
        cases.append((
            rng.randrange(256), rng.randrange(3), rng.randrange(1 << 32),
            rng.randrange(16), rng.randrange(2),
            [rng.randrange(256) for j in range(length)],
            rng.randrange(4), rng.randrange(4), rng.randrange(4),
            rng.randrange(4), rng.randrange(2), rng.randrange(2),
            rng.randrange(2),
        ))
    for case in cases:
        await run_frame(b, *case)


@cocotb.test()
async def transmit_stall_and_busy(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 0)
    await b.write(0x08, 0)
    await b.write(0x14, 1)
    await b.write(0x0C, 0x800100A7)

    for unused in range(100):
        if await b.peek(0x20) & 2:
            break
        await b.tick()
    else:
        assert False, "TX empty did not stall"
    assert await b.peek(0x20) == status_value(1, 1, 0, 0, 0)
    held_mosi = int(dut.mosi_o.value)
    for unused in range(10):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == held_mosi
        assert await b.peek(0x20) == status_value(1, 1, 0, 0, 0)

    # A busy start is rejected even if the new command is invalid.
    await b.write(0x0C, 0x80000355)
    assert await b.peek(0x34) == 4
    assert await b.peek(0x0C) == 0x355
    assert await b.peek(0x20) & 2

    await b.write(0x18, 0xA5)
    # The write at the decision edge cannot satisfy the empty-before-edge test.
    assert await b.peek(0x20) == status_value(1, 1, 1, 0, 0)
    await b.tick()
    assert await b.peek(0x20) == status_value(1, 0, 0, 0, 0)
    assert int(dut.mosi_o.value) == 1
    for bit in range(8):
        if bit:
            assert int(dut.mosi_o.value) == ((0xA5 >> (7 - bit)) & 1)
        assert int(dut.sck_o.value) == 0
        await b.tick()
        assert int(dut.sck_o.value) == 1
        await b.tick()
    assert await b.peek(0x20) == status_value(1, 0, 0, 0, 1)
    await b.tick()
    assert int(dut.cs_n_o.value) == 1
    assert await b.peek(0x20) == status_value(0, 0, 0, 0, 1)
    assert await b.peek(0x30) == 3


@cocotb.test()
async def receive_backpressure(dut):
    b = Bench(dut)
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x00, 1)
    await b.write(0x04, 1)
    await b.write(0x08, 0)
    await b.write(0x14, 10)
    await b.write(0x0C, 0x80000003)
    for unused in range(2000):
        status = await b.peek(0x20)
        if status & 2:
            break
        await b.tick()
    else:
        assert False, "RX full did not stall"
    assert status == status_value(1, 1, 0, 8, 8)
    assert await b.peek(0x1C) == 0xFF
    for unused in range(8):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0

    assert await b.read(0x1C) == 0xFF
    # Let the remaining bytes complete. The second free slot is needed too.
    for unused in range(500):
        status = await b.peek(0x20)
        if (status & 2) and (status >> 16) == 9:
            break
        await b.tick()
    else:
        assert False, "second RX stall did not occur"
    assert status == status_value(1, 1, 0, 8, 9)
    assert await b.read(0x1C) == 0xFF
    await b.wait_idle(500)
    assert await b.peek(0x20) == status_value(0, 0, 0, 8, 10)
    for unused in range(8):
        assert await b.read(0x1C) == 0xFF
    assert await b.peek(0x20) == status_value(0, 0, 0, 0, 10)
    assert await b.peek(0x34) == 0


async def poll_case(b, miso, bit, pol, maxpoll, interval, expected_frames, result):
    d = b.dut
    await b.write(0x00, 0x301)
    await b.write(0x30, 5)
    await b.write(0x04, 1)
    await b.write(0x08, 0x00020000)
    await b.write(0x14, 0x1234)
    await b.write(0x24, (interval << 16) | (maxpoll << 8) | (pol << 3) | bit)
    d.miso_i.value = miso
    await b.tick(100)
    await b.write(0x0C, 0x80030005)

    # T=2, CSS=CSH=0, 16 cells per polling frame.
    frame_length = 68
    deselect = 6
    spacing = max(deselect, interval)
    completed = 0
    for frame in range(expected_frames):
        if frame == 0:
            await b.tick()
        else:
            await b.tick(spacing)
        assert int(d.cs_n_o.value) == 0
        assert await b.peek(0x20) == status_value(1, 0, 0, 0, completed)
        for offset in range(1, frame_length + 1):
            await b.tick()
            assert int(d.cs_n_o.value) == int(offset == frame_length)
            if offset == 66:
                completed += 1
                assert await b.peek(0x28) == (completed << 8) | (0xFF if miso else 0)
                assert await b.peek(0x20) == status_value(1, 0, 0, 0, completed)
        if frame + 1 < expected_frames:
            assert await b.peek(0x20) == status_value(1, 0, 0, 0, completed)
        else:
            assert await b.peek(0x20) == status_value(0, 0, 0, 0, completed)
    assert await b.peek(0x30) == result
    assert await b.peek(0x34) == 0


@cocotb.test()
async def polling(dut):
    b = Bench(dut)
    await b.reset()
    await poll_case(b, 0, 3, 1, 3, 11, 3, 4)
    await poll_case(b, 1, 7, 1, 1, 0, 1, 1)
    await poll_case(b, 0, 0, 0, 4, 1, 1, 1)


@cocotb.test()
async def abort_and_reset(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 1)
    await b.write(0x04, 2)
    await b.write(0x08, 0x00010201)
    await b.write(0x14, 3)
    for byte in (0x81, 0x42, 0x24):
        await b.write(0x18, byte)
    await b.write(0x0C, 0x80010002)
    await b.tick(8)
    assert int(dut.cs_n_o.value) == 0

    # Abort during the frame; the access edge starts a fresh hold.
    await b.write(0x00, 0x401)
    assert int(dut.cs_n_o.value) == 0
    assert int(dut.sck_o.value) == 0
    assert (await b.peek(0x20) & 0xFFFF) == status_value(1, 0, 0, 0, 0)
    for unused in range(8):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
    await b.tick()
    assert int(dut.cs_n_o.value) == 1
    assert await b.peek(0x34) == 0x10
    assert await b.peek(0x30) == 2
    assert not (await b.peek(0x20) & 1)

    await b.write(0x34, 0x10)
    await b.write(0x04, 3)
    await b.write(0x08, 0x000F0000)
    await b.write(0x14, 0)
    await b.write(0x0C, 0x8000009F)
    await b.wait_idle(500)
    assert await b.peek(0x30) == 1
    await b.write(0x30, 1)

    # The preceding frame imposes 64 cycles of deselect time.
    await b.write(0x0C, 0x80000006)
    assert await b.peek(0x20) & 1
    assert int(dut.cs_n_o.value) == 1
    await b.write(0x00, 0x401)
    assert int(dut.cs_n_o.value) == 1
    assert not (await b.peek(0x20) & 1)
    assert await b.peek(0x34) == 0x10
    assert await b.peek(0x30) == 2

    # Reset is asynchronous, including while outputs are active.
    await b.write(0x34, 0x1F)
    await b.tick(70)
    await b.write(0x0C, 0x800000A5)
    await b.tick(20)
    assert int(dut.cs_n_o.value) == 0
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await b.peek(0x20) == 0x28
    assert await b.peek(0x34) == 0
    await b.tick(2)
    dut.PRESETn.value = 1
    await b.tick()
    assert await b.peek(0x04) == 4
