import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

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
        assert int(d.PREADY.value) == 1
        assert int(d.cs_n_o.value) == 1
        assert int(d.sck_o.value) == 0
        assert int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.tick()
        await self.tick()
        d.PRESETn.value = 1
        await Timer(1, unit="ns")

    async def tick(self):
        await Timer(1, unit="ns")
        self.dut.PCLK.value = 1
        await Timer(2, unit="ns")
        assert int(self.dut.PREADY.value) == 1
        self.dut.PCLK.value = 0
        await Timer(2, unit="ns")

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
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def read(self, addr):
        d = self.dut
        d.PADDR.value = addr
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        await Timer(1, unit="ns")
        value = int(d.PRDATA.value)
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return value

    async def wait_state(self, state, limit=5000):
        for _ in range(limit):
            status = await self.peek(0x04)
            if ((status >> 8) & 7) == state:
                return status
            await self.tick()
        assert False, "frame engine did not reach requested state"

    async def wait_idle(self, limit=10000):
        for _ in range(limit):
            status = await self.peek(0x04)
            if not (status & 1):
                return status
            await self.tick()
        assert False, "operation did not finish"


@cocotb.test()
async def registers_fifos_and_interrupts(dut):
    b = Bench(dut)
    await b.reset()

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
        0xFFC: 0,
    }
    for addr in defaults:
        assert await b.peek(addr) == defaults[addr], (addr, await b.peek(addr))
        assert await b.peek(addr | 0xABC00003) == defaults[addr]

    masks = {
        0x08: 0x3FF,
        0x0C: 0xFF0F0F,
        0x14: 0xFFFFFFFF,
        0x18: 0xFFFF,
        0x28: 0x0F0F0F,
        0x30: 0xFF07FF,
        0x34: 0xFFFF01FF,
        0x3C: 0xFF,
        0x40: 0x3F,
    }
    for addr in masks:
        await b.write(addr | 0x12300003, 0xFFFFFFFF)
        assert await b.peek(addr) == masks[addr]
        await b.write(addr, 0)
        assert await b.peek(addr) == 0

    await b.write(0x00, 0xFFFFF8F8)
    assert await b.peek(0x00) == 0
    await b.write(0x10, 0x12345)
    assert await b.peek(0x10) == 0
    assert await b.peek(0x2C) == 2
    assert (await b.peek(0x44) & 2) == 2
    await b.write(0x2C, 2)
    assert await b.peek(0x2C) == 0

    # IRQ is registered, whereas RIS and MIS are combinational.
    await b.write(0x40, 0x10)
    assert await b.peek(0x48) == 0x10
    assert int(dut.IRQ.value) == 0
    await b.tick()
    assert int(dut.IRQ.value) == 1

    for i in range(8):
        await b.write(0x20, 0xA0 + i)
        status = await b.peek(0x04)
        assert ((status >> 16) & 15) == i + 1
        assert await b.peek(0x20) == 0
    status = await b.peek(0x04)
    assert status & (1 << 25)
    assert not (status & (1 << 24))
    assert not (await b.peek(0x44) & 0x10)
    await b.tick()
    assert int(dut.IRQ.value) == 0

    await b.write(0x20, 0x55)
    assert await b.peek(0x2C) == 4
    assert ((await b.peek(0x04) >> 16) & 15) == 8
    await b.write(0x44, 0x3F)
    assert (await b.peek(0x44) & 2) == 2
    await b.write(0x2C, 4)
    assert await b.peek(0x2C) == 0

    # RXDATA peeks do not pop or cause underflow.
    assert await b.peek(0x24) == 0
    assert await b.peek(0x2C) == 0
    assert await b.read(0x24) == 0
    assert await b.peek(0x2C) == 8
    await b.write(0x2C, 8)

    await b.write(0x00, 0x200)
    assert await b.peek(0x00) == 0
    assert ((await b.peek(0x04) >> 16) & 15) == 0
    assert await b.peek(0x44) & 0x10
    await b.tick()
    assert int(dut.IRQ.value) == 1


@cocotb.test()
async def serial_frame_timing_and_latching(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 1)
    await b.write(0x0C, (3 << 16) | (2 << 8) | 2)
    await b.write(0x00, 3)
    await b.tick()
    assert int(dut.sck_o.value) == 1
    await b.write(0x14, 0xD396A75C)
    await b.write(0x18, 2)
    await b.write(0x20, 0xA5)
    await b.write(0x20, 0x3C)

    cmd = 0x9B | (1 << 8) | (3 << 10) | (1 << 14)
    await b.write(0x10, cmd)
    assert await b.peek(0x10) == cmd
    assert ((await b.peek(0x04) >> 4) & 7) == 2

    await b.tick()  # frame start
    trace = []
    for _ in range(3):
        trace.append((1, 0, 2, 2, 1, 0))

    fields = [
        (0, [(0x9B >> i) & 1 for i in range(7, -1, -1)], 2, 2),
        (1, [(0x96A75C >> i) & 1 for i in range(23, -1, -1)], 2, 2),
        (2, [0, 0, 0], 2, 2),
        (3, [(0xA5 >> i) & 1 for i in range(7, -1, -1)], 2, 1),
        (3, [(0x3C >> i) & 1 for i in range(7, -1, -1)], 1, 0),
    ]
    for phase, bits, remain, txlevel in fields:
        for bit in bits:
            for _ in range(2):
                trace.append((2, phase, remain, txlevel, 0, bit))
            for _ in range(2):
                trace.append((3, phase, remain, txlevel, 1, bit))
    for _ in range(3):
        trace.append((6, 3, 0, 0, 1, 0))

    for index, expected in enumerate(trace):
        state, phase, remain, txlevel, sck, mosi = expected
        status = await b.peek(0x04)
        assert status & 1, index
        assert ((status >> 4) & 7) == 2, index
        assert ((status >> 8) & 7) == state, (index, status, expected)
        assert ((status >> 12) & 3) == phase, (index, status, expected)
        assert ((status >> 16) & 15) == txlevel, (index, status, expected)
        assert await b.peek(0x1C) == remain, index
        assert int(dut.cs_n_o.value) == 0, index
        assert int(dut.sck_o.value) == sck, index
        assert int(dut.mosi_o.value) == mosi, index

        # The command address and length are snapshots, not live registers.
        if index == 4:
            dut.PADDR.value = 0x14
            dut.PWDATA.value = 0x01234567
            dut.PSEL.value = 1
            dut.PENABLE.value = 1
            dut.PWRITE.value = 1
        elif index == 7:
            dut.PADDR.value = 0x18
            dut.PWDATA.value = 99
            dut.PSEL.value = 1
            dut.PENABLE.value = 1
            dut.PWRITE.value = 1
        await b.tick()
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0

    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 1
    assert int(dut.mosi_o.value) == 0
    assert not (await b.peek(0x04) & 1)
    assert await b.peek(0x1C) == 0
    assert not (await b.peek(0x44) & 1)
    await b.tick()
    assert await b.peek(0x44) & 1
    await b.write(0x44, 1)
    assert not (await b.peek(0x44) & 1)


@cocotb.test()
async def fifo_stalls_abort_and_receive(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 0)
    await b.write(0x0C, 0)
    await b.write(0x00, 1)

    # A write command can wait before starting for TXSTART.
    await b.write(0x28, 2 << 16)
    await b.write(0x18, 2)
    await b.write(0x10, 0x4002)
    for _ in range(10):
        await b.tick()
        assert int(dut.cs_n_o.value) == 1
        assert ((await b.peek(0x04) >> 8) & 7) == 0
    await b.write(0x20, 0x12)
    for _ in range(4):
        await b.tick()
        assert int(dut.cs_n_o.value) == 1
    await b.write(0x20, 0x34)
    await b.wait_idle()
    assert ((await b.peek(0x04) >> 16) & 15) == 0
    await b.tick()
    assert await b.peek(0x44) & 1

    # Empty TX stalls with CS asserted and resumes when data arrives.
    await b.write(0x44, 0x3F)
    await b.write(0x28, 0)
    await b.write(0x18, 1)
    await b.write(0x10, 0x4002)
    status = await b.wait_state(4)
    assert ((status >> 12) & 3) == 3
    assert await b.peek(0x1C) == 1
    for _ in range(8):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0
        assert ((await b.peek(0x04) >> 8) & 7) == 4
    assert await b.peek(0x2C) == 0
    await b.write(0x20, 0xC7)
    await b.wait_idle()
    assert await b.peek(0x1C) == 0
    await b.tick()

    # With NOSTALL, the same condition records an error and aborts.
    await b.write(0x44, 0x3F)
    await b.write(0x00, 5)
    await b.write(0x10, 0x4002)
    await b.wait_idle()
    await b.tick()
    assert await b.peek(0x2C) & 0x10
    assert (await b.peek(0x44) & 0x0B) == 0x0A
    assert await b.peek(0x1C) == 1
    await b.write(0x2C, 0x3F)
    await b.write(0x44, 0x3F)

    # Constant MISO makes all received data bytes FF. Fill the FIFO,
    # observe RXWAIT, then make room and verify all ten bytes.
    await b.write(0x00, 1)
    dut.miso_i.value = 1
    for _ in range(4):
        await b.tick()
    await b.write(0x18, 10)
    await b.write(0x10, 0x03)
    status = await b.wait_state(5)
    assert ((status >> 20) & 15) == 8
    assert status & (1 << 27)
    assert await b.peek(0x1C) == 2
    for _ in range(5):
        await b.tick()
        assert ((await b.peek(0x04) >> 8) & 7) == 5
        assert int(dut.cs_n_o.value) == 0
    assert await b.read(0x24) == 0xFF
    await b.tick()
    assert await b.read(0x24) == 0xFF
    await b.wait_idle()
    assert await b.peek(0x1C) == 0
    assert ((await b.peek(0x04) >> 20) & 15) == 8
    for _ in range(8):
        assert await b.read(0x24) == 0xFF
    assert await b.peek(0x24) == 0
    assert await b.peek(0x2C) == 0

    # Abort a frame blocked before it starts; FIFO contents remain intact.
    await b.write(0x44, 0x3F)
    await b.write(0x28, 3 << 16)
    await b.write(0x20, 0x77)
    await b.write(0x18, 1)
    await b.write(0x10, 0x4002)
    await b.write(0x00, 0x101)
    await b.wait_idle()
    await b.tick()
    assert await b.peek(0x44) & 8
    assert ((await b.peek(0x04) >> 16) & 15) == 1
    assert int(dut.cs_n_o.value) == 1


async def collect_operation(b, limit=10000):
    d = b.dut
    frames = []
    bits = []
    previous_state = 0
    previous_cs = 1
    for _ in range(limit):
        status = await b.peek(0x04)
        state = (status >> 8) & 7
        cs = int(d.cs_n_o.value)
        if previous_cs == 1 and cs == 0:
            bits = []
        if cs == 0 and previous_state == 2 and state == 3:
            bits.append(int(d.mosi_o.value))
        if previous_cs == 0 and cs == 1:
            frames.append(bits)
        previous_cs = cs
        previous_state = state
        if not (status & 1):
            return frames
        await b.tick()
    assert False, "operation did not finish"


def byte_bits(value):
    return [(value >> i) & 1 for i in range(7, -1, -1)]


@cocotb.test()
async def polling_and_command_rejection(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 0)
    await b.write(0x0C, 0)
    await b.write(0x00, 1)
    await b.write(0x3C, 0x50)
    await b.write(0x30, 0x00000235)
    await b.write(0x34, (2 << 16) | (1 << 8))
    await b.write(0x18, 0)
    dut.miso_i.value = 1
    for _ in range(4):
        await b.tick()

    # Poll bit 2 stays set. With TOSEL=1, two evaluations exhaust
    # the timeout; PWAIT then terminates the operation.
    cmd = 0x10000 | 0x8000 | 0xAB
    await b.write(0x10, cmd)
    frames = await collect_operation(b)
    assert len(frames) == 4
    assert frames[0] == byte_bits(0x50)
    assert frames[1] == byte_bits(0xAB)
    assert frames[2] == byte_bits(0x35) + [0] * 8
    assert frames[3] == byte_bits(0x35) + [0] * 8
    pollstat = await b.peek(0x38)
    assert (pollstat & 0xFF) == 0xFF
    assert ((pollstat >> 8) & 0xFF) == 2
    assert (pollstat >> 16) == 0
    assert await b.peek(0x04) & 0x80
    await b.tick()
    assert (await b.peek(0x44) & 0x0D) == 4
    assert ((await b.peek(0x04) >> 20) & 15) == 0

    # A successful poll clears neither STATUS nor TEXP until its
    # new poll sequence starts, and accepted CMD clears COUNT.
    await b.write(0x44, 0x3F)
    dut.miso_i.value = 0
    for _ in range(4):
        await b.tick()
    await b.write(0x34, (1 << 16) | (1 << 8))
    await b.write(0x10, 0x8007)
    assert ((await b.peek(0x38) >> 8) & 0xFF) == 0
    frames = await collect_operation(b)
    assert len(frames) == 2
    assert frames[0] == byte_bits(0x07)
    assert frames[1] == byte_bits(0x35) + [0] * 8
    pollstat = await b.peek(0x38)
    assert (pollstat & 0xFFFF) == 0x0100
    await b.tick()
    assert (await b.peek(0x44) & 0x0D) == 1

    # A busy write is rejected, including when EN is also clear.
    await b.write(0x44, 0x3F)
    await b.write(0x28, 8 << 16)
    await b.write(0x18, 1)
    await b.write(0x10, 0x4002)
    await b.write(0x00, 0)
    await b.write(0x10, 0x12345)
    assert await b.peek(0x10) == 0x4002
    assert (await b.peek(0x2C) & 3) == 3
    await b.write(0x00, 0x100)
    await b.wait_idle()
    await b.tick()
    assert await b.peek(0x44) & 8
