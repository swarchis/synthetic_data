import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.line = 1

    async def start(self):
        d = self.dut
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.ow_i.value = 1
        cocotb.start_soon(Clock(d.PCLK, 10, unit="ns").start())
        await self.step(reset=0)
        await self.step(reset=0)
        assert int(d.ow_oe.value) == 0
        assert int(d.ow_o.value) == 0
        assert int(d.spu_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.step(reset=1)

    async def step(self, addr=0x10, sel=0, enable=0, write=0,
                   data=0, line=None, reset=1):
        d = self.dut
        await FallingEdge(d.PCLK)
        if line is not None:
            self.line = line
        d.ow_i.value = self.line
        d.PRESETn.value = reset
        d.PADDR.value = addr
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PWDATA.value = data
        await RisingEdge(d.PCLK)
        await ReadOnly()
        assert int(d.PREADY.value) == 1
        oe = int(d.ow_oe.value)
        out = int(d.ow_o.value)
        spu = int(d.spu_o.value)
        assert (oe, out, spu) in ((0, 0, 0), (1, 0, 0),
                                  (1, 1, 0), (1, 1, 1))
        return int(d.PRDATA.value)

    async def write(self, addr, data):
        await self.step(addr, 1, 0, 1, data)
        await self.step(addr, 1, 1, 1, data)

    async def read(self, addr):
        value = await self.step(addr, 1, 0, 0)
        await self.step(addr, 1, 1, 0)
        return value

    async def peek(self, addr):
        return await self.step(addr)

    async def cfg(self, value):
        await self.write(0x04, value | ((value ^ 15) << 4))

    async def wait_idle(self, limit=6000):
        for unused in range(limit):
            status = await self.step()
            if not status & 1:
                return status
        assert False, "command did not finish"


def crc_bit(crc, bit):
    feedback = (crc ^ bit) & 1
    return (crc >> 1) ^ (0x8C if feedback else 0)


def crc_byte(crc, byte):
    for bit in range(8):
        crc = crc_bit(crc, (byte >> bit) & 1)
    return crc


@cocotb.test()
async def registers_and_interrupts(dut):
    b = Bench(dut)
    await b.start()

    defaults = {
        0x00: 0, 0x04: 0, 0x08: 0x1863, 0x0C: 0x4003,
        0x10: 0x40, 0x18: 0, 0x1C: 0, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0,
        0x34: 0, 0x38: 0, 0x3C: 0, 0x40: 0,
    }
    for addr, expected in defaults.items():
        assert await b.peek(addr) == expected

    assert await b.peek(0x12340009) == 0x1863
    await b.write(0xABCD000B, 0xFEDC5432)
    assert await b.peek(0x08) == 0x5432
    await b.write(0x0C, 0xFFFFABF7)
    assert await b.peek(0x0C) == 0xAB07
    await b.write(0x24, 0x123456A5)
    await b.write(0x28, 0x123456C3)
    assert await b.peek(0x24) == 0xA5
    assert await b.peek(0x28) == 0xC3
    await b.write(0x10, 0xFFFFFFFF)
    await b.write(0x2C, 0xFFFFFFFF)
    await b.write(0x40, 0xFFFFFFFF)
    assert await b.peek(0x10) == 0x40
    assert await b.peek(0x2C) == 0

    for value in range(16):
        await b.cfg(value)
        assert await b.peek(0x04) == value
        await b.write(0x04, value)
        assert await b.peek(0x04) == value
        assert bool((await b.peek(0x14)) & 0x80) == (value != 15)  # FIX(cfg-0x0f): 0x0F has PWDATA[7:4]=0x0 = ~0xF, a valid complement-checked word (spec 100-101), so it is accepted
        await b.write(0x14, 0x80)
        assert not ((await b.peek(0x14)) & 0x80)

    await b.cfg(0)
    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        await b.write(0x00, 0xFFFF0000 | (0xA5 << 8) | op)
        assert await b.peek(0x00) == 0
        assert (await b.peek(0x14)) & 0x80
        await b.write(0x14, 0x80)

    await b.write(0x24, 0)
    await b.write(0x00, 6)
    assert await b.peek(0x00) == 0
    assert (await b.peek(0x14)) & 0x80

    # IRQ samples the old flag and enable values on each edge.
    await b.write(0x18, 0x80)
    assert int(dut.IRQ.value) == 0
    await b.step()
    assert int(dut.IRQ.value) == 1
    await b.write(0x14, 0x80)
    assert int(dut.IRQ.value) == 1
    await b.step()
    assert int(dut.IRQ.value) == 0

    # TXE is a level-set flag. Clearing it while empty cannot clear it.
    assert (await b.peek(0x14)) & 0x800
    await b.write(0x14, 0x800)
    assert (await b.peek(0x14)) & 0x800
    await b.write(0x1C, 0x55)
    await b.write(0x14, 0x800)
    assert not ((await b.peek(0x14)) & 0x800)
    await b.write(0x30, 2)
    await b.step()
    assert (await b.peek(0x14)) & 0x800


@cocotb.test()
async def fifo_access_and_abort(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)

    for index, value in enumerate((0x12, 0x34, 0x56, 0x78)):
        await b.write(0x1C, value)
        assert ((await b.peek(0x10)) >> 8) & 7 == index + 1
    await b.write(0x1C, 0x9A)
    assert ((await b.peek(0x10)) >> 8) & 7 == 4
    assert (await b.peek(0x14)) & 0x100
    assert await b.peek(0x1C) == 0

    # Looking at RXDATA without an access edge has no side effect.
    assert await b.peek(0x20) == 0
    assert not ((await b.peek(0x14)) & 0x200)
    assert await b.read(0x20) == 0
    assert (await b.peek(0x14)) & 0x200
    await b.write(0x14, 0x300)
    assert not ((await b.peek(0x14)) & 0x300)

    await b.write(0x24, 4)
    await b.write(0x28, 0xA7)
    await b.write(0x00, 6)
    assert int(dut.ow_oe.value) == 0
    await b.step()
    assert int(dut.ow_oe.value) == 1

    # Busy writes to CMD and CFG are rejected; BCNT is simply ignored.
    await b.write(0x00, 0x9902)
    await b.cfg(1)
    await b.write(0x24, 99)
    assert await b.peek(0x00) == 6
    assert await b.peek(0x04) == 0
    assert await b.peek(0x24) == 4
    assert (await b.peek(0x14)) & 0x80

    await b.write(0x30, 1)
    status = await b.peek(0x10)
    assert not (status & 1)
    assert ((status >> 8) & 7) == 0
    assert (await b.peek(0x14)) & 0x40
    assert not ((await b.peek(0x14)) & 1)
    assert (int(dut.ow_oe.value), int(dut.ow_o.value),
            int(dut.spu_o.value)) == (0, 0, 0)
    assert await b.peek(0x24) == 4


@cocotb.test()
async def filter_and_recovery(dut):
    b = Bench(dut)
    await b.start()
    rng = Random(7391)

    # Model the two synchronizer flops and the programmable filter.
    for filt in (0, 1, 3, 7, 15):
        await b.step(line=1)
        await b.write(0x0C, 0x4000 | filt)
        for unused in range(25):
            await b.step(line=1)
        first = 1
        second = 1
        filtered = 1
        count = 0
        levels = []
        for unused in range(60):
            level = rng.randrange(2)
            levels.extend([level] * rng.randrange(1, 23))
        for level in levels:
            old_first = first
            old_second = second
            first = level
            second = old_first
            if old_second == filtered:
                count = 0
            elif count >= filt:
                filtered = old_second
                count = 0
            else:
                count += 1
            status = await b.step(line=level)
            assert ((status >> 6) & 1) == filtered

    await b.write(0x08, 0)
    await b.write(0x0C, 0x0500)
    for unused in range(20):
        await b.step(line=0)
    assert not ((await b.peek(0x10)) & 0x40)
    await b.write(0x14, 0xFFF)
    await b.write(0x00, 0x0102)

    # The first tick is check 0, then five more tick checks.
    status = await b.step()
    assert status & 1
    assert status & 0x10000
    assert int(dut.ow_oe.value) == 0
    for unused in range(4):
        status = await b.step()
        assert status & 1
        assert status & 0x10000
    status = await b.step()
    assert not (status & 1)
    assert not (status & 0x10000)
    flags = await b.step(addr=0x14)
    assert flags & 1
    assert flags & 8

    # TMO zero times out immediately at check 0.
    await b.write(0x14, 0xFFF)
    await b.write(0x0C, 0)
    await b.write(0x00, 0x0102)
    status = await b.step()
    assert not (status & 1)
    assert not (status & 0x10000)
    flags = await b.step(addr=0x14)
    assert flags & 9 == 9


@cocotb.test()
async def bit_slots_and_pullups(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)

    for od in (0, 1):
        for bit in (0, 1):
            for apu in (0, 1):
                await b.cfg(od | (apu << 2))
                await b.write(0x00, (bit << 8) | 2)
                release = (4 if od else 6) if bit else (30 if od else 60)
                sample = 8 if od else 15
                end = (36 if bit else 40) if od else 70
                for tick in range(end + 1):
                    status = await b.step()
                    if tick < release:
                        expected = (1, 0, 0)
                    elif apu and tick < release + 2:
                        expected = (1, 1, 0)
                    else:
                        expected = (0, 0, 0)
                    assert (int(dut.ow_oe.value), int(dut.ow_o.value),
                            int(dut.spu_o.value)) == expected
                    assert bool(status & 1) == (tick < end)
                    if tick >= sample:
                        assert ((status >> 3) & 1) == bit
                flags = await b.step(addr=0x14)
                assert flags & 1
                await b.write(0x14, 1)

    # SPU starts on the release of the last slot, remains on after DONE,
    # and is not affected by a rejected command.
    await b.cfg(6)
    await b.write(0x00, 0x0002)
    for tick in range(71):
        status = await b.step()
        if tick < 60:
            assert int(dut.spu_o.value) == 0
        else:
            assert (int(dut.ow_oe.value), int(dut.ow_o.value),
                    int(dut.spu_o.value)) == (1, 1, 1)
            assert status & 0x80
    assert await b.peek(0x04) == 6
    await b.write(0x00, 7)
    assert int(dut.spu_o.value) == 1
    assert await b.peek(0x04) == 6
    await b.write(0x00, 1)
    assert int(dut.spu_o.value) == 0
    assert await b.peek(0x04) == 4
    await b.write(0x30, 1)


@cocotb.test()
async def bytes_crc_and_triplet(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)

    seed = 0xA6
    data = 0x96
    await b.write(0x28, seed)
    await b.write(0x00, (data << 8) | 3)
    for tick in range(561):
        status = await b.step()
        if tick < 560:
            slot = tick // 70
            within = tick % 70
            bit = (data >> slot) & 1
            release = 6 if bit else 60
            assert int(dut.ow_oe.value) == (1 if within < release else 0)
            assert status & 1
        else:
            assert not (status & 1)
    assert await b.peek(0x2C) == data
    assert await b.peek(0x28) == crc_byte(seed, data)

    # Read response bits are driven only after the slot starts, so that
    # each recovery check still sees an idle-high wire.
    response = 0x5A
    seed = 0x31
    await b.write(0x28, seed)
    await b.write(0x00, 4)
    for tick in range(561):
        level = 1
        if tick < 560:
            slot = tick // 70
            within = tick % 70
            if 1 <= within <= 16 and not ((response >> slot) & 1):
                level = 0
        status = await b.step(line=level)
        assert bool(status & 1) == (tick < 560)
    assert await b.peek(0x2C) == response
    assert await b.peek(0x28) == crc_byte(seed, response)

    # Exercise all triplet direction cases, including both choices at
    # a discrepancy. CRC and byte data must remain unchanged.
    for ident, comp, requested in (
        (0, 0, 0), (0, 0, 1), (0, 1, 1),
        (1, 0, 0), (1, 1, 0),
    ):
        direction = requested if ident == 0 and comp == 0 else ident
        if ident == 1 and comp == 1:
            direction = 1
        await b.write(0x00, (requested << 8) | 5)
        for tick in range(211):
            level = 1
            if tick < 140:
                slot = tick // 70
                within = tick % 70
                value = ident if slot == 0 else comp
                if 1 <= within <= 16 and value == 0:
                    level = 0
            status = await b.step(line=level)
            if tick >= 15:
                assert ((status >> 3) & 1) == ident
            if tick >= 85:
                assert ((status >> 4) & 1) == comp
                assert ((status >> 5) & 1) == direction
            if 140 <= tick < 210:
                within = tick - 140
                release = 6 if direction else 60
                assert int(dut.ow_oe.value) == (1 if within < release else 0)
            assert bool(status & 1) == (tick < 210)
        assert await b.peek(0x2C) == response
        assert await b.peek(0x28) == crc_byte(seed, response)


@cocotb.test()
async def reset_presence_and_short(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    await b.cfg(4)

    for mode in ("none", "presence", "short"):
        for unused in range(10):
            await b.step(line=1)
        await b.write(0x14, 0xFFF)
        await b.write(0x00, 1)
        end = 488 if mode == "short" else 960
        for tick in range(end + 1):
            level = 1
            if mode == "short" and tick >= 1:
                level = 0
            if mode == "presence" and 500 <= tick <= 560:
                level = 0
            status = await b.step(line=level)
            if tick < 480:
                expected = (1, 0, 0)
            elif tick < 482:
                expected = (1, 1, 0)
            else:
                expected = (0, 0, 0)
            assert (int(dut.ow_oe.value), int(dut.ow_o.value),
                    int(dut.spu_o.value)) == expected
            assert bool(status & 1) == (tick < end)
            if tick >= 488:
                assert bool(status & 4) == (mode == "short")
            if tick >= 550:
                assert bool(status & 2) == (mode == "presence")
        flags = await b.step(addr=0x14, line=1)
        assert flags & 1
        assert bool(flags & 2) == (mode == "presence")
        assert bool(flags & 4) == (mode == "short")


@cocotb.test()
async def block_fifo_and_stall(dut):
    b = Bench(dut)
    await b.start()
    await b.write(0x08, 0)
    await b.write(0x0C, 0x4000)
    values = (0x00, 0xFF, 0xA5, 0x3C)
    for value in values:
        await b.write(0x1C, value)
    await b.write(0x24, 4)
    await b.write(0x28, 0x5A)
    await b.write(0x00, 6)
    await b.wait_idle()
    await b.step()
    assert await b.peek(0x24) == 0
    status = await b.peek(0x10)
    assert ((status >> 8) & 7) == 0
    assert ((status >> 12) & 7) == 4
    crc = 0x5A
    for value in values:
        crc = crc_byte(crc, value)
    assert await b.peek(0x28) == crc
    assert await b.peek(0x2C) == values[-1]
    assert (await b.peek(0x14)) & 0x400

    for index, value in enumerate(values):
        assert await b.peek(0x20) == value
        assert await b.peek(0x20) == value
        assert await b.read(0x20) == value
        status = await b.peek(0x10)
        assert ((status >> 12) & 7) == 3 - index
    assert await b.peek(0x20) == 0
    await b.write(0x14, 0x400)
    assert not ((await b.peek(0x14)) & 0x400)

    # No-stall policy ends an empty-TX block with TXUR and DONE.
    await b.write(0x14, 0xFFF)
    await b.write(0x24, 1)
    await b.write(0x00, 6)
    status = await b.step()
    assert not (status & 1)
    flags = await b.step(addr=0x14)
    assert flags & 0x11 == 0x11
    assert await b.peek(0x24) == 1

    # With STALL set, the same condition waits until software pushes data.
    await b.cfg(8)
    await b.write(0x14, 0xFFF)
    await b.write(0x24, 1)
    await b.write(0x00, 6)
    status = await b.step()
    assert status & 1
    assert status & 0x20000
    for unused in range(10):
        status = await b.step()
        assert status & 0x20000
        assert int(dut.ow_oe.value) == 0
    await b.write(0x1C, 0x69)
    await b.wait_idle()
    assert await b.peek(0x24) == 0
    assert await b.read(0x20) == 0x69
    flags = await b.peek(0x14)
    assert not (flags & 0x10)
