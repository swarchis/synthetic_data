import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.frames = []
        self.current = []
        self.prev_cs = 1
        self.prev_sck = 0

    async def tick(self):
        await Timer(1, unit="ns")
        self.dut.PCLK.value = 1
        await Timer(5, unit="ns")
        cs = int(self.dut.cs_n_o.value)
        sck = int(self.dut.sck_o.value)
        if self.prev_cs and not cs:
            self.current = []
        if not cs and not self.prev_sck and sck:
            self.current.append(int(self.dut.mosi_o.value))
        if not self.prev_cs and cs:
            self.frames.append(self.current)
        self.prev_cs = cs
        self.prev_sck = sck
        self.dut.PCLK.value = 0
        await Timer(5, unit="ns")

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
        for i in range(3):
            await self.tick()
        assert int(d.cs_n_o.value) == 1
        assert int(d.sck_o.value) == 0
        assert int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
        d.PRESETn.value = 1
        await self.tick()
        self.frames = []
        self.current = []
        self.prev_cs = int(d.cs_n_o.value)
        self.prev_sck = int(d.sck_o.value)

    async def write(self, addr, data):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 1
        d.PADDR.value = addr
        d.PWDATA.value = data
        await self.tick()
        d.PENABLE.value = 1
        await self.tick()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def read(self, addr):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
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

    async def wait_state(self, state, limit=10000):
        for i in range(limit):
            status = await self.peek(0x04)
            if ((status >> 8) & 7) == state:
                return status
            await self.tick()
        assert False, "frame engine did not reach requested state"

    async def finish(self, limit=20000):
        for i in range(limit):
            status = await self.peek(0x04)
            if not (status & 1):
                await self.tick()
                return
            await self.tick()
        assert False, "operation did not finish"


def bits(value, width):
    return [(value >> i) & 1 for i in range(width - 1, -1, -1)]


def status_levels(status):
    return (status >> 16) & 15, (status >> 20) & 15


@cocotb.test()
async def registers_and_interrupts(dut):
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
        assert await b.peek(addr) == defaults[addr]
        assert int(dut.PREADY.value) == 1

    masks = {
        0x00: 0x7,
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
        await b.write(addr, 0xFFFFFFFF)
        assert await b.peek(addr) == masks[addr], hex(addr)
    await b.write(0x00, 0)

    # A disabled command is rejected and records CMDDIS.
    await b.write(0x10, 0x1FFFF)
    assert await b.peek(0x10) == 0
    assert (await b.peek(0x2C)) == 2
    assert (await b.peek(0x44)) & 2

    # Address bits above bit 11 and below bit 2 are ignored.
    await b.write(0xA5000017, 0x12345678)
    assert await b.peek(0x14) == 0x12345678
    assert await b.peek(0xFF001015) == 0x12345678

    await b.write(0x2C, 2)
    assert await b.peek(0x2C) == 0
    await b.write(0x40, 0)
    await b.write(0x28, 0)
    await b.write(0x00, 0x600)
    assert await b.peek(0x00) == 0

    # IRQ is registered, while MIS follows IE and RIS combinationally.
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = 0x40
    dut.PWDATA.value = 0x10
    await b.tick()
    dut.PENABLE.value = 1
    await b.tick()
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    assert await b.peek(0x48) == 0x10
    assert int(dut.IRQ.value) == 0
    await b.tick()
    assert int(dut.IRQ.value) == 1
    await b.write(0x44, 0x3F)
    assert (await b.peek(0x44)) & 0x10

    # Reset is asynchronous and restores both registers and pins.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.IRQ.value) == 0
    assert int(dut.cs_n_o.value) == 1
    assert int(dut.sck_o.value) == 0
    assert await b.peek(0x08) == 3
    assert await b.peek(0x04) == 0x05000000


@cocotb.test()
async def fifo_flags_and_errors(dut):
    b = Bench(dut)
    await b.reset()

    await b.write(0x28, 3)
    for i in range(8):
        await b.write(0x20, 0x80 + i)
        status = await b.peek(0x04)
        assert status_levels(status) == (i + 1, 0)
        assert bool((await b.peek(0x44)) & 0x10) == (i + 1 <= 3)
    status = await b.peek(0x04)
    assert status & (1 << 25)
    assert not status & (1 << 24)
    await b.write(0x20, 0x55)
    assert (await b.peek(0x2C)) == 4
    assert status_levels(await b.peek(0x04)) == (8, 0)
    assert await b.read(0x24) == 0
    assert (await b.peek(0x2C)) == 12
    await b.write(0x2C, 4)
    assert (await b.peek(0x2C)) == 8
    await b.write(0x2C, 0x3F)
    assert (await b.peek(0x2C)) == 0
    await b.write(0x00, 0x200)
    assert status_levels(await b.peek(0x04)) == (0, 0)
    assert (await b.peek(0x44)) & 0x10


@cocotb.test()
async def exact_frame_timing(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 1)
    await b.write(0x0C, 0x00020202)
    await b.write(0x14, 0xA5123456)
    await b.write(0x18, 2)
    await b.write(0x20, 0x96)
    await b.write(0x20, 0x3D)
    await b.write(0x00, 1)
    cmd = 0xA5 | (1 << 8) | (3 << 10) | (1 << 14)
    await b.write(0x10, cmd)

    fields = (
        [(0, x) for x in bits(0xA5, 8)]
        + [(1, x) for x in bits(0x123456, 24)]
        + [(2, 0)] * 3
        + [(3, x) for x in bits(0x96, 8)]
        + [(3, x) for x in bits(0x3D, 8)]
    )

    async def check(state, phase, cs, sck, mosi):
        await b.tick()
        status = await b.peek(0x04)
        assert ((status >> 8) & 7) == state
        assert ((status >> 12) & 3) == phase
        assert int(dut.cs_n_o.value) == cs
        assert int(dut.sck_o.value) == sck
        assert int(dut.mosi_o.value) == mosi

    for i in range(3):
        await check(1, 0, 0, 0, 0)
    for phase, value in fields:
        for i in range(2):
            await check(2, phase, 0, 0, value)
        for i in range(2):
            await check(3, phase, 0, 1, value)
    for i in range(3):
        await check(6, 3, 0, 0, 0)
    await check(0, 3, 1, 0, 0)
    assert not ((await b.peek(0x04)) & 1)
    assert await b.peek(0x1C) == 0
    assert status_levels(await b.peek(0x04)) == (0, 0)
    assert b.frames == [[x[1] for x in fields]]
    await b.tick()
    assert (await b.peek(0x44)) & 1


@cocotb.test()
async def write_start_stall_and_latching(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 2)
    await b.write(0x0C, 0)
    await b.write(0x28, 2 << 16)
    await b.write(0x14, 0x89ABCDEF)
    await b.write(0x18, 2)
    await b.write(0x00, 1)
    cmd = 0x32 | (2 << 8) | (1 << 14)
    await b.write(0x10, cmd)
    for i in range(10):
        await b.tick()
    assert int(dut.cs_n_o.value) == 1
    assert (await b.peek(0x04)) & 1
    await b.write(0x20, 0x12)
    for i in range(5):
        await b.tick()
    assert int(dut.cs_n_o.value) == 1
    await b.write(0x20, 0xE7)
    await b.write(0x14, 0x11111111)
    await b.write(0x18, 7)
    # EN can be cleared during an operation without stopping it.
    await b.write(0x00, 0)
    await b.write(0x10, 0x66)
    assert await b.peek(0x10) == cmd
    assert (await b.peek(0x2C)) & 3 == 3
    await b.finish()
    assert b.frames == [bits(0x32, 8) + bits(0x89ABCDEF, 32)
                        + bits(0x12, 8) + bits(0xE7, 8)]
    assert (await b.peek(0x44)) & 1

    # Empty TX FIFO stalls with CS asserted, and resumes after a push.
    await b.write(0x2C, 0x3F)
    await b.write(0x44, 0x3F)
    await b.write(0x28, 0)
    await b.write(0x08, 0)
    await b.write(0x18, 1)
    await b.write(0x00, 1)
    await b.write(0x10, 0x02 | (1 << 14))
    await b.wait_state(4)
    assert int(dut.cs_n_o.value) == 0
    assert await b.peek(0x1C) == 1
    for i in range(8):
        await b.tick()
        assert int(dut.cs_n_o.value) == 0
        assert int(dut.sck_o.value) == 0
    assert await b.peek(0x2C) == 0
    await b.write(0x20, 0xB6)
    await b.finish()
    assert b.frames[-1] == bits(0x02, 8) + bits(0xB6, 8)


@cocotb.test()
async def receive_fifo_and_overrun(dut):
    b = Bench(dut)
    await b.reset()
    dut.miso_i.value = 1
    await b.write(0x08, 0)
    await b.write(0x0C, 0)
    await b.write(0x28, 3 << 8)
    await b.write(0x18, 10)
    await b.write(0x00, 1)
    await b.write(0x10, 0x03)
    await b.wait_state(5)
    assert status_levels(await b.peek(0x04)) == (0, 8)
    assert await b.peek(0x1C) == 2
    assert (await b.peek(0x44)) & 0x20
    assert await b.read(0x24) == 0xFF
    await b.tick()
    await b.wait_state(5)
    assert await b.peek(0x1C) == 1
    assert await b.read(0x24) == 0xFF
    await b.finish()
    assert status_levels(await b.peek(0x04)) == (0, 8)
    assert await b.peek(0x1C) == 0
    for i in range(8):
        assert await b.read(0x24) == 0xFF
        assert status_levels(await b.peek(0x04)) == (0, 7 - i)
    assert not ((await b.peek(0x44)) & 0x20)

    await b.write(0x44, 0x3F)
    await b.write(0x18, 9)
    await b.write(0x00, 5)
    await b.write(0x10, 0x0B)
    await b.finish()
    assert (await b.peek(0x2C)) & 0x20
    assert (await b.peek(0x44)) & 8
    assert not ((await b.peek(0x44)) & 1)
    assert await b.peek(0x1C) == 1
    assert status_levels(await b.peek(0x04)) == (0, 8)
    await b.write(0x00, 0x400)
    assert status_levels(await b.peek(0x04)) == (0, 0)


@cocotb.test()
async def abort_and_tx_underrun(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 0)
    await b.write(0x0C, 0)
    await b.write(0x18, 1)
    await b.write(0x00, 5)
    await b.write(0x10, 0x02 | (1 << 14))
    await b.finish()
    assert (await b.peek(0x2C)) & 0x10
    assert (await b.peek(0x44)) & 8
    assert await b.peek(0x1C) == 1
    assert b.frames[0] == bits(0x02, 8)

    # A requested frame held off by TXSTART can be aborted without CS falling.
    await b.write(0x2C, 0x3F)
    await b.write(0x44, 0x3F)
    await b.write(0x28, 8 << 16)
    await b.write(0x00, 1)
    await b.write(0x10, 0x77 | (1 << 14))
    for i in range(5):
        await b.tick()
    count = len(b.frames)
    assert int(dut.cs_n_o.value) == 1
    await b.write(0x00, 0x101)
    await b.finish()
    assert len(b.frames) == count
    assert (await b.peek(0x44)) & 8
    assert not ((await b.peek(0x44)) & 1)


@cocotb.test()
async def mode3_wren_and_polling(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x00020000)
    await b.write(0x3C, 0x50)
    await b.write(0x30, 0x00000235)
    await b.write(0x34, 0x00000100)
    await b.write(0x18, 0)
    await b.write(0x00, 3)
    await b.tick()
    assert int(dut.sck_o.value) == 1
    await b.write(0x10, 0x9F | (1 << 15) | (1 << 16))
    await b.finish()
    assert b.frames == [bits(0x50, 8), bits(0x9F, 8),
                        bits(0x35, 8) + [0] * 8]
    assert await b.peek(0x38) == 0x00000100
    assert (await b.peek(0x44)) & 1
    assert status_levels(await b.peek(0x04)) == (0, 0)

    # TOSEL counts completed polls. With busy status and TIMEOUT=2,
    # two evaluations exhaust the counter and PWAIT then ends TIMEOUT.
    await b.write(0x44, 0x3F)
    dut.miso_i.value = 1
    await b.write(0x30, 0x00000305)
    await b.write(0x34, 0x00020100)
    await b.write(0x10, 0xAB | (1 << 15))
    await b.finish()
    assert b.frames[-3:] == [bits(0xAB, 8),
                             bits(0x05, 8) + [0] * 8,
                             bits(0x05, 8) + [0] * 8]
    pollstat = await b.peek(0x38)
    assert pollstat == 0x000002FF
    assert (await b.peek(0x04)) & 0x80
    ris = await b.peek(0x44)
    assert ris & 4
    assert not (ris & 1)
