import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def delay(self):
        await Timer(1, unit="ns")

    async def tick(self):
        self.dut.PCLK.value = 0
        await Timer(2, unit="ns")
        self.dut.PCLK.value = 1
        await Timer(2, unit="ns")
        self.dut.PCLK.value = 0
        await self.delay()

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
        await self.delay()
        await self.tick()
        await self.tick()
        d.PRESETn.value = 1
        await self.delay()

    async def peek(self, addr):
        self.dut.PADDR.value = addr
        await self.delay()
        return int(self.dut.PRDATA.value)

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
        await self.delay()

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        await self.delay()
        value = int(d.PRDATA.value)
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        await self.delay()
        return value

    async def status(self):
        return await self.peek(0x04)

    async def wait_state(self, state, limit=5000):
        for unused in range(limit):
            status = await self.status()
            if ((status >> 8) & 7) == state:
                return status
            await self.tick()
        assert False, "frame engine did not reach requested state"

    async def wait_idle(self, limit=10000):
        for unused in range(limit):
            status = await self.status()
            if not (status & 1):
                return status
            await self.tick()
        assert False, "operation did not finish"


def bits(value, count):
    return [(value >> n) & 1 for n in range(count - 1, -1, -1)]


@cocotb.test()
async def registers_fifos_and_interrupts(dut):
    b = Bench(dut)
    await b.reset()

    defaults = {
        0x00: 0, 0x04: 0x05000000, 0x08: 3,
        0x0c: 0x00030101, 0x10: 0, 0x14: 0,
        0x18: 0, 0x1c: 0, 0x20: 0, 0x24: 0,
        0x28: 0, 0x2c: 0, 0x30: 0x00100005,
        0x34: 0x0f, 0x38: 0, 0x3c: 6,
        0x40: 0, 0x44: 0x10, 0x48: 0,
    }
    for addr in defaults:
        assert await b.peek(addr) == defaults[addr], hex(addr)
        assert int(dut.PREADY.value) == 1

    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.mosi_o.value) == 0
    assert int(dut.IRQ.value) == 0

    masks = {
        0x08: 0x3ff,
        0x0c: 0x00ff0f0f,
        0x14: 0xffffffff,
        0x18: 0xffff,
        0x28: 0x000f0f0f,
        0x30: 0x00ff07ff,
        0x34: 0xffff01ff,
        0x3c: 0xff,
        0x40: 0x3f,
    }
    for addr in masks:
        await b.write(addr, 0xffffffff)
        assert await b.peek(addr) == masks[addr], hex(addr)
        assert await b.peek(0xabc00000 | addr | 3) == masks[addr]

    await b.write(0x4c, 0xffffffff)
    assert await b.peek(0x4c) == 0
    assert await b.peek(0xffc) == 0
    await b.write(0x04, 0xffffffff)
    assert await b.peek(0x04) == 0x05000000

    # CTRL command bits are pulses, and the ordinary fields are still written.
    await b.write(0x00, 0xfffff700)
    assert await b.peek(0x00) == 0
    await b.write(0x10, 0x1ffff)
    assert await b.peek(0x10) == 0
    assert await b.peek(0x2c) == 2
    assert (await b.peek(0x44)) & 2

    await b.write(0x2c, 2)
    assert await b.peek(0x2c) == 0
    await b.write(0x28, 0)
    await b.write(0x40, 0x10)
    await b.tick()
    assert await b.peek(0x48) == 0x10
    assert int(dut.IRQ.value) == 1

    # The threshold level is combinational; IRQ follows it on the next edge.
    await b.write(0x20, 0x1234)
    assert (await b.peek(0x44)) & 0x10 == 0
    assert int(dut.IRQ.value) == 1
    await b.tick()
    assert int(dut.IRQ.value) == 0
    for n in range(1, 8):
        await b.write(0x20, n)
    status = await b.status()
    assert (status >> 16) & 15 == 8
    assert status & (1 << 25)
    assert not (status & (1 << 24))
    await b.write(0x20, 0xaa)
    assert await b.peek(0x2c) == 4
    assert (await b.status() >> 16) & 15 == 8

    await b.write(0x28, 8)
    assert (await b.peek(0x44)) & 0x10
    await b.write(0x44, 0x3f)
    assert (await b.peek(0x44)) & 0x12 == 0x12
    await b.write(0x00, 0x200)
    assert (await b.status() >> 16) & 15 == 0
    assert await b.peek(0x00) == 0
    assert await b.read(0x24) == 0
    assert await b.peek(0x2c) == 0x0c
    await b.write(0x2c, 4)
    assert await b.peek(0x2c) == 8
    await b.write(0x2c, 0x3f)
    assert await b.peek(0x2c) == 0

    # Reads are combinational even outside an APB transfer.
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    assert await b.peek(0x3c) == 0xff

    # Asynchronous reset restores the externally visible reset values.
    dut.PRESETn.value = 0
    await b.delay()
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await b.peek(0x08) == 3
    assert await b.peek(0x04) == 0x05000000


async def exact_frame(b, opcode, address, addrlen, dummy, tx, rx,
                      cpol, sdly, setup, hold, div):
    d = b.dut
    length = len(tx) if tx else len(rx)
    write_direction = bool(tx)
    await b.write(0x08, div | (sdly << 8))
    await b.write(0x0c, setup | (hold << 8) | (2 << 16))
    await b.write(0x14, address)
    await b.write(0x18, length)
    for byte in tx:
        await b.write(0x20, byte)
    await b.write(0x00, 1 | (cpol << 1))
    # Allow the active polarity register to update while deselected.
    await b.tick()
    assert int(d.sck_o.value) == cpol

    cmd = opcode | (addrlen << 8) | (dummy << 10)
    if write_direction:
        cmd |= 1 << 14
    await b.write(0x10, cmd)
    assert await b.peek(0x10) == cmd
    status = await b.status()
    assert status & 1
    assert (status >> 4) & 7 == 2

    fields = []
    for bit in bits(opcode, 8):
        fields.append((0, bit, 0, False))
    if addrlen == 1:
        for bit in bits(address & 0xffffff, 24):
            fields.append((1, bit, 0, False))
    elif addrlen == 2:
        for bit in bits(address, 32):
            fields.append((1, bit, 0, False))
    for unused in range(dummy):
        fields.append((2, 0, 0, False))
    if write_direction:
        for byte in tx:
            bytebits = bits(byte, 8)
            for index in range(8):
                fields.append((3, bytebits[index], 0, index == 7))
    else:
        for byte in rx:
            bytebits = bits(byte, 8)
            for index in range(8):
                fields.append((3, 0, bytebits[index], index == 7))

    # The frame starts on the edge after the accepted CMD write.
    await b.tick()
    for unused in range(setup + 1):
        status = await b.status()
        assert (status >> 8) & 7 == 1
        assert (status >> 12) & 3 == 0
        assert int(d.cs_n_o.value) == 0
        assert int(d.sck_o.value) == cpol
        assert int(d.mosi_o.value) == 0
        assert await b.peek(0x1c) == length
        await b.tick()

    remaining = length
    for phase, mosi, miso, byte_end in fields:
        d.miso_i.value = miso
        for state in (2, 3):
            for unused in range(div + 1):
                status = await b.status()
                assert (status >> 8) & 7 == state
                assert (status >> 12) & 3 == phase
                assert status & 1
                assert int(d.cs_n_o.value) == 0
                assert int(d.sck_o.value) == (state == 3)
                assert int(d.mosi_o.value) == mosi
                assert await b.peek(0x1c) == remaining
                await b.tick()
        if byte_end:
            remaining -= 1

    for unused in range(hold + 1):
        status = await b.status()
        assert (status >> 8) & 7 == 6
        assert int(d.cs_n_o.value) == 0
        assert int(d.sck_o.value) == cpol
        assert int(d.mosi_o.value) == 0
        assert await b.peek(0x1c) == 0
        await b.tick()

    assert int(d.cs_n_o.value) == 1
    assert not ((await b.status()) & 1)
    assert not ((await b.peek(0x44)) & 1)
    await b.tick()
    assert (await b.peek(0x44)) & 1
    assert await b.peek(0x2c) == 0
    if rx:
        assert (await b.status() >> 20) & 15 == len(rx)
        for byte in rx:
            assert await b.read(0x24) == byte
        assert await b.peek(0x24) == 0
    assert (await b.status() >> 16) & 15 == 0


@cocotb.test()
async def serial_frames_and_timing(dut):
    b = Bench(dut)
    cases = [
        (0xa5, 0x12345678, 0, 0, [], [], 0, 0, 0, 0, 3),
        (0x9b, 0x12345678, 1, 5, [0x81, 0x3c, 0xe7], [],
         0, 1, 2, 1, 3),
        (0x6d, 0x89abcdef, 2, 3, [], [0xa5, 0x39, 0xc6],
         1, 3, 1, 2, 3),
        (0x53, 0xdeadbeef, 3, 15, [], [0x96, 0x01],
         1, 2, 3, 0, 3),
    ]
    for case in cases:
        await b.reset()
        await exact_frame(b, *case)


@cocotb.test()
async def stalls_abort_and_start_threshold(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 0)
    await b.write(0x0c, 0)
    await b.write(0x18, 2)
    await b.write(0x28, 2 << 16)
    await b.write(0x20, 0xa6)
    await b.write(0x00, 1)
    await b.write(0x10, 0x4002)
    for unused in range(20):
        status = await b.status()
        assert status & 1
        assert (status >> 8) & 7 == 0
        assert int(dut.cs_n_o.value) == 1
        await b.tick()

    # A busy write is rejected, and EN does not stop an active operation.
    await b.write(0x00, 0)
    await b.write(0x10, 0x12345)
    assert await b.peek(0x10) == 0x4002
    assert await b.peek(0x2c) == 3
    await b.write(0x2c, 0x3f)
    await b.write(0x20, 0x59)
    await b.wait_idle()
    await b.tick()
    assert (await b.peek(0x44)) & 1
    assert await b.peek(0x2c) == 0
    assert (await b.status() >> 16) & 15 == 0

    # An empty TX FIFO pauses with chip select asserted and no error.
    await b.reset()
    await b.write(0x08, 0)
    await b.write(0x0c, 0)
    await b.write(0x18, 2)
    await b.write(0x20, 0x81)
    await b.write(0x00, 1)
    await b.write(0x10, 0x4002)
    await b.wait_state(4)
    assert await b.peek(0x1c) == 1
    for unused in range(12):
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0
        assert int(dut.mosi_o.value) == 0
        assert (await b.status() >> 8) & 7 == 4
        assert await b.peek(0x2c) == 0
        await b.tick()
    await b.write(0x20, 0x7e)
    await b.wait_idle()
    await b.tick()
    assert (await b.peek(0x44)) & 1
    assert await b.peek(0x1c) == 0

    # NOSTALL converts the same condition into an error and an abort.
    await b.reset()
    await b.write(0x08, 0)
    await b.write(0x0c, 0)
    await b.write(0x18, 1)
    await b.write(0x00, 5)
    await b.write(0x10, 0x4002)
    await b.wait_idle()
    await b.tick()
    assert await b.peek(0x2c) == 0x10
    assert (await b.peek(0x44)) & 0x0b == 0x0a
    assert await b.peek(0x1c) == 1

    # Abort before a frame can start.
    await b.reset()
    await b.write(0x18, 1)
    await b.write(0x28, 1 << 16)
    await b.write(0x00, 1)
    await b.write(0x10, 0x4002)
    await b.write(0x00, 0x101)
    await b.wait_idle()
    await b.tick()
    assert int(dut.cs_n_o.value) == 1
    assert (await b.peek(0x44)) & 8
    assert not ((await b.peek(0x44)) & 1)


@cocotb.test()
async def receive_fifo_full_and_recovery(dut):
    b = Bench(dut)
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x08, 3)
    await b.write(0x0c, 0)
    await b.write(0x18, 9)
    await b.write(0x28, 7 << 8)
    await b.write(0x00, 1)
    await b.write(0x10, 0x03)
    status = await b.wait_state(5)
    assert (status >> 20) & 15 == 8
    assert status & (1 << 27)
    assert await b.peek(0x1c) == 1
    assert (await b.peek(0x44)) & 0x20
    for unused in range(8):
        assert int(dut.cs_n_o.value) == 0
        assert (await b.status() >> 8) & 7 == 5
        assert await b.peek(0x2c) == 0
        await b.tick()
    assert await b.read(0x24) == 0xff
    await b.wait_idle()
    await b.tick()
    assert await b.peek(0x1c) == 0
    assert (await b.status() >> 20) & 15 == 8
    for unused in range(8):
        assert await b.read(0x24) == 0xff
    assert (await b.status() >> 20) & 15 == 0
    assert not ((await b.peek(0x44)) & 0x20)

    # Repeat with NOSTALL enabled.
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x08, 0)
    await b.write(0x0c, 0)
    await b.write(0x18, 9)
    await b.write(0x00, 5)
    await b.write(0x10, 3)
    await b.wait_idle()
    await b.tick()
    assert await b.peek(0x2c) == 0x20
    assert (await b.peek(0x44)) & 8
    assert await b.peek(0x1c) == 1
    assert (await b.status() >> 20) & 15 == 8
    await b.write(0x00, 0x400)
    assert (await b.status() >> 20) & 15 == 0


async def capture_operation(b, limit=10000):
    d = b.dut
    frames = []
    current = None
    previous_state = 0
    for unused in range(limit):
        status = await b.status()
        state = (status >> 8) & 7
        active = int(d.cs_n_o.value) == 0
        if active and current is None:
            current = []
        if active and previous_state == 2 and state == 3:
            current.append(int(d.mosi_o.value))
        if not active and current is not None:
            frames.append(current)
            current = None
        if not (status & 1):
            await b.tick()
            return frames
        previous_state = state
        await b.tick()
    assert False, "captured operation did not finish"


@cocotb.test()
async def write_enable_and_status_polling(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 1)
    await b.write(0x0c, 0x00020000)
    await b.write(0x3c, 0x50)
    await b.write(0x30, 0x00020735)
    await b.write(0x34, 0)
    await b.write(0x00, 1)
    await b.write(0x10, 0x1809f)
    frames = await capture_operation(b)
    assert frames == [
        bits(0x50, 8),
        bits(0x9f, 8),
        bits(0x35, 8) + [0] * 8,
    ]
    assert await b.peek(0x38) == 0x00000100
    assert (await b.peek(0x44)) & 1
    assert await b.peek(0x2c) == 0
    assert (await b.status() >> 20) & 15 == 0

    # Poll-count timeout: the second evaluation decrements TOCNT to zero.
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x08, 1)
    await b.write(0x0c, 0)
    await b.write(0x30, 0x00000005)
    await b.write(0x34, (2 << 16) | (1 << 8))
    await b.write(0x00, 1)
    await b.write(0x10, 0x8003)
    frames = await capture_operation(b)
    assert frames == [
        bits(0x03, 8),
        bits(0x05, 8) + [0] * 8,
        bits(0x05, 8) + [0] * 8,
    ]
    assert await b.peek(0x38) == 0x000002ff
    assert (await b.status()) & 0x80
    assert (await b.peek(0x44)) & 4
    assert not ((await b.peek(0x44)) & 1)

    # A new accepted command clears COUNT, but STATUS and TEXP persist
    # until a poll evaluation and a new poll sequence respectively.
    await b.write(0x44, 0x3f)
    await b.write(0x10, 0x06)
    assert await b.peek(0x38) == 0xff
    await b.wait_idle()
    await b.tick()
    assert (await b.status()) & 0x80
    assert (await b.peek(0x44)) & 1
