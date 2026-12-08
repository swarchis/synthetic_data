import cocotb
from cocotb.triggers import Timer


class Bench:
    async def cycle(self, sel=0, enable=0, write=0, addr=0, data=0):
        d = self.dut
        d.PCLK.value = 0
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PADDR.value = addr
        d.PWDATA.value = data
        await Timer(5, unit="ns")
        before = int(d.PRDATA.value)
        assert int(d.PREADY.value) == 1
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        return before

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        d.PRESETn.value = 0
        await Timer(2, unit="ns")
        assert int(d.PREADY.value) == 1
        assert int(d.pwm_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.cycle()
        await self.cycle()
        d.PRESETn.value = 1

    async def write(self, addr, data):
        await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def read(self, addr):
        await self.cycle(1, 0, 0, addr)
        return await self.cycle(1, 1, 0, addr)

    async def peek(self, addr):
        d = self.dut
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(d.PRDATA.value)

    async def idle(self, cycles):
        for unused in range(cycles):
            await self.cycle()


def bench(dut):
    result = Bench()
    result.dut = dut
    return result


@cocotb.test()
async def apb_reset_decode_and_masks(dut):
    b = bench(dut)
    await b.reset()
    defaults = [(0, 0), (4, 0), (8, 0), (12, 0), (16, 0),
                (20, 0), (24, 0), (28, 0xffffffff)]
    for n in range(4):
        defaults.extend([(0x20 + n*4, 0x380), (0x30 + n*4, 0)])
    for addr, expected in defaults:
        assert await b.read(addr) == expected, (addr, expected)
    await b.cycle(1, 0, 1, 0x18, 0x1234)
    assert await b.read(0x18) == 0
    await b.cycle(0, 1, 1, 0x18, 0x5678)
    assert await b.read(0x18) == 0
    for addr, value, mask in [(4, 0xfffffaaa, 0x1f),
                              (0x14, 0xfedcba98, 0xffffffff),
                              (0x18, 0xdeadbeef, 0xffff),
                              (0x1c, 0x81234567, 0xffffffff)]:
        await b.write(addr, value)
        assert await b.read(addr | 0x12345003) == value & mask, addr
    for n in range(4):
        await b.write(0x20 + 4*n, 0xfffff9f8)
        assert await b.read(0x20 + 4*n) == 0xf1f8
        await b.write(0x30 + 4*n, 0xa5010203 + n)
        assert await b.read(0x30 + 4*n) == 0xa5010203 + n
    await b.write(0x10, 0xffffffff)
    assert await b.read(0x10) == 0
    await b.write(0x40, 0xffffffff)
    assert await b.read(0x40) == 0
    dut.PADDR.value = 0x1c
    dut.PSEL.value = 0
    dut.PWRITE.value = 1
    dut.PENABLE.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0x81234567
    await b.reset()
    assert await b.read(0x1c) == 0xffffffff
    assert await b.read(0x14) == 0


@cocotb.test()
async def counter_modes_prescaler_and_one_shot(dut):
    b = bench(dut)
    for mode in range(4):
        await b.reset()
        await b.write(0, mode << 4)
        await b.write(0x18, 2)
        await b.write(0x1c, 4)
        await b.write(0x0c, 1)
        await b.write(8, 0x1ff)
        await b.write(0, (mode << 4) | 1)
        count = 4 if mode == 1 else 0
        direction = 1 if mode == 1 else 0
        phase = 0
        updf = 0
        for step in range(72):
            await b.cycle()
            if phase == 2:
                phase = 0
                if mode == 0:
                    if count >= 4:
                        count = 0
                        updf = 1
                    else:
                        count += 1
                elif mode == 1:
                    if count == 0:
                        count = 4
                        updf = 1
                    else:
                        count -= 1
                elif direction == 0:
                    count = (count + 1) & 0xffffffff
                    if count >= 4:
                        direction = 1
                        if mode == 3:
                            updf = 1
                else:
                    if count <= 1:
                        count = 0
                        direction = 0
                        updf = 1
                    else:
                        count -= 1
            else:
                phase += 1
            got = await b.peek(0x14)
            state = await b.peek(0x10)
            flags = await b.peek(8)
            assert got == count, (mode, step, got, count)
            assert state & 1 == direction, (mode, step, state, direction)
            assert flags & 1 == updf, (mode, step, flags, updf)
    await b.reset()
    await b.write(0x1c, 2)
    await b.write(0x0c, 1)
    await b.write(8, 0x1ff)
    await b.write(0, 3)
    await b.idle(8)
    assert await b.read(0) & 1 == 0
    assert await b.read(0x14) == 0
    assert await b.read(8) & 1 == 1
    await b.reset()
    await b.write(0x1c, 0)
    await b.write(0x14, 0x12345678)
    await b.write(0, 1)
    await b.idle(30)
    assert await b.read(0x14) == 0x12345678
    assert await b.read(8) & 1 == 0


@cocotb.test()
async def update_buffering_and_interrupts(dut):
    b = bench(dut)
    await b.reset()
    await b.write(0, 8)
    await b.write(0x1c, 3)
    await b.write(0x18, 5)
    await b.write(0x14, 0x12345678)
    await b.write(0x0c, 0)
    assert await b.read(0x14) == 0x12345678
    await b.write(0x0c, 1)
    assert await b.read(0x14) == 0
    assert await b.read(8) & 1 == 1
    assert int(dut.IRQ.value) == 0
    await b.write(4, 1)
    await b.idle(2)
    assert int(dut.IRQ.value) == 1
    await b.write(8, 1)
    await b.idle(2)
    assert int(dut.IRQ.value) == 0
    await b.write(0, 0x0c)
    await b.write(0x0c, 1)
    assert await b.read(8) & 1 == 0
    await b.write(0, 0)
    await b.write(0x20, 1 | 4 | (6 << 4))
    await b.write(0x30, 7)
    await b.write(0x14, 2)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1 == 0
    await b.write(0x0c, 1)
    await b.idle(2)
    assert int(dut.pwm_o.value) & 1 == 1
    await b.write(0x30, 0)
    await b.idle(2)
    assert int(dut.pwm_o.value) & 1 == 1
    await b.write(0x0c, 1)
    await b.idle(2)
    assert int(dut.pwm_o.value) & 1 == 0


@cocotb.test()
async def compare_modes_qualification_and_output(dut):
    b = bench(dut)
    await b.reset()
    await b.write(0x1c, 4)
    for n, action in enumerate([1, 3, 6, 7]):
        await b.write(0x30 + 4*n, 2)
        await b.write(0x20 + 4*n, 1 | 0x180 | (action << 4))
    await b.write(0x0c, 1)
    await b.write(8, 0x1ff)
    await b.write(0, 1)
    count = 0
    levels = [0, 0, 1, 0]
    for step in range(24):
        await b.cycle()
        count = 0 if count >= 4 else count + 1
        match = count == 2
        if match:
            levels[0] = 1
            levels[1] ^= 1
        levels[2] = int(count < 2)
        levels[3] = int(count >= 2)
        expected = sum(levels[n] << n for n in range(4))
        assert int(dut.pwm_o.value) == expected, (step, expected, int(dut.pwm_o.value))
    assert await b.peek(8) & 0x1e == 0x1e
    await b.write(0, 0)
    await b.write(0x20, 1 | 8 | (5 << 4))
    await b.idle(2)
    assert int(dut.pwm_o.value) & 1 == 0
    await b.write(0x20, 1 | 8 | (4 << 4))
    await b.idle(2)
    assert int(dut.pwm_o.value) & 1 == 1
    await b.write(0x20, 8 | (4 << 4))
    assert int(dut.pwm_o.value) & 1 == 0
    await b.write(8, 0x1ff)
    await b.write(0x20, 1 | (1 << 4) | 0x100)
    await b.write(0x0c, 1)
    await b.write(0, 1)
    await b.idle(12)
    assert await b.peek(8) & 2 == 0


@cocotb.test()
async def capture_requests_overcapture_and_irq(dut):
    b = bench(dut)
    await b.reset()
    for n in range(4):
        await b.write(0x20 + n*4, 2)
    await b.write(0x14, 0x12345678)
    await b.write(0x0c, 0x1e)
    assert await b.read(8) & 0x1fe == 0x1e
    assert int(dut.IRQ.value) == 0
    await b.write(0x14, 0x87654321)
    await b.write(0x0c, 0x1e)
    assert await b.read(8) & 0x1fe == 0x1fe
    for n in range(4):
        await b.write(0x30 + 4*n, 0xabcdef01)
        assert await b.read(0x30 + 4*n) == 0x87654321
    assert await b.read(8) & 0x1fe == 0x1e0
    await b.write(4, 0x1e)
    await b.idle(2)
    assert int(dut.IRQ.value) == 0
    await b.write(8, 0x1e0)
    await b.write(0x0c, 2)
    await b.idle(2)
    assert int(dut.IRQ.value) == 1
    await b.read(0x30)
    await b.idle(2)
    assert int(dut.IRQ.value) == 0
    await b.write(0x20, 0x201 | 2)
    await b.write(0x14, 0xdeadbeef)
    dut.cap_i.value = 1
    await b.idle(8)
    assert await b.read(8) & 2
    assert await b.read(0x30) == 0xdeadbeef
    dut.cap_i.value = 0
    await b.idle(8)
    assert await b.read(8) & 2 == 0


@cocotb.test()
async def filter_lengths_and_short_input(dut):
    b = bench(dut)
    await b.reset()
    lengths = [1, 3, 12, 64]
    codes = [0, 2, 8, 15]
    for n in range(4):
        await b.write(0x20 + 4*n, codes[n] << 12)
    first = 0
    sync = 0
    filtered = [0, 0, 0, 0]
    run = [0, 0, 0, 0]
    patterns = [(15, 1), (0, 8), (15, 75), (0, 75), (5, 10), (0, 75)]
    for value, cycles in patterns:
        dut.cap_i.value = value
        for k in range(cycles):
            for n in range(4):
                x = (sync >> n) & 1
                if x == filtered[n]:
                    run[n] = 0
                elif run[n] == lengths[n] - 1:
                    filtered[n] = x
                    run[n] = 0
                else:
                    run[n] += 1
            sync, first = first, value
            await b.cycle()
            state = await b.peek(0x10)
            expected = sum(filtered[n] << n for n in range(4))
            assert (state >> 1) & 15 == expected, (value, k, state, expected)


@cocotb.test()
async def capture_acknowledge_collision_and_count_boundaries(dut):
    b = bench(dut)
    for use_read in [True, False]:
        await b.reset()
        await b.write(0x20, 1 | 2 | 0x600)
        await b.write(0x14, 0x55)
        dut.cap_i.value = 1
        await b.idle(6)
        assert await b.peek(8) & 0x22 == 2
        await b.write(0x14, 0xaa)
        dut.cap_i.value = 0
        await b.idle(2)
        if use_read:
            old = await b.cycle(1, 1, 0, 0x30)
            assert old == 0x55
        else:
            await b.cycle(1, 1, 1, 8, 0x22)
        assert await b.peek(8) & 0x22 == 2
        assert await b.peek(0x30) == 0xaa
    for mode, start, expected, direction in [(0, 0xffffffff, 0, 0),
                                              (1, 0, 3, 1),
                                              (2, 0xffffffff, 0, 0)]:
        await b.reset()
        await b.write(0x1c, 3)
        await b.write(0, mode << 4)
        await b.write(0x14, start)
        await b.write(8, 0x1ff)
        await b.write(0, (mode << 4) | 1)
        await b.cycle()
        assert await b.peek(0x14) == expected
        assert await b.peek(0x10) & 1 == direction
        assert await b.peek(8) & 1 == (0 if mode == 2 else 1)
