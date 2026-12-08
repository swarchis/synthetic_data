import cocotb
from cocotb.triggers import Timer


class TimerBench:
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
        self.edges += 1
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
        self.edges = 0

    async def write(self, addr, data):
        await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def read(self, addr):
        await self.cycle(1, 0, 0, addr)
        return await self.cycle(1, 1, 0, addr)

    async def peek(self, addr):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = addr
        await Timer(1, unit="ns")
        return int(d.PRDATA.value)

    async def idle(self, cycles):
        for unused in range(cycles):
            await self.cycle()


def Bench(dut):
    result = TimerBench()
    result.dut = dut
    result.edges = 0
    return result


@cocotb.test()
async def apb_reset_and_registers(dut):
    b = Bench(dut)
    await b.reset()
    defaults = [(0x00, 0), (0x04, 0), (0x08, 0), (0x0c, 0xffffffff),
                (0x10, 0), (0x14, 0), (0x18, 0), (0x1c, 0),
                (0x20, 0), (0x24, 0), (0x28, 0)]
    for n in range(4):
        defaults.extend([(0x40 + 16*n, 0), (0x44 + 16*n, 0)])
    for addr, value in defaults:
        assert await b.read(addr) == value, (addr, value)
    await b.cycle(1, 0, 1, 0x04, 0x1234)
    assert await b.read(0x04) == 0
    await b.cycle(0, 1, 1, 0x04, 0x9876)
    assert await b.read(0x04) == 0
    for addr, value, mask in [(0x04, 0xdeadbeef, 0xffff),
                              (0x08, 0x5432abcd, 0xffff),
                              (0x0c, 0x81562413, 0xffffffff),
                              (0x10, 0xfedcba98, 0xffffffff),
                              (0x14, 0xffffa35a, 0xff),
                              (0x20, 0xfffffaaa, 0x7ff)]:
        await b.write(addr, value)
        assert await b.read(addr | 0x12345003) == value & mask, addr
    for n in range(4):
        cfg = 0x40 + 16*n
        await b.write(cfg, 0xfffc0000 | 0x0002a8e0)
        assert await b.read(cfg) == 0x2a8e0
        await b.write(cfg + 4, 0xa5010203 + n)
        assert await b.read(cfg + 4) == 0xa5010203 + n
    await b.write(0x03c, 0xffffffff)
    assert await b.read(0x03c) == 0
    await b.write(0x24, 0xffffffff)
    await b.write(0x28, 0xffffffff)
    assert await b.read(0x24) == 0
    dut.PSEL.value = 0
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    dut.PSEL.value = 1
    dut.PWRITE.value = 1
    await Timer(1, unit="ns")
    assert int(dut.PRDATA.value) == 0
    await b.reset()
    assert await b.read(0x0c) == 0xffffffff
    assert await b.read(0x10) == 0


@cocotb.test()
async def count_modes_prescale_repeat_and_oneshot(dut):
    b = Bench(dut)
    for mode in range(4):
        await b.reset()
        await b.write(0x00, mode << 1)
        await b.write(0x04, 2)
        await b.write(0x0c, 4)
        await b.write(0x14, 1)
        await b.write(0x18, 1)
        await b.write(0x1c, 0x7ff)
        await b.write(0x00, (mode << 1) | 1)
        count = 4 if mode == 1 else 0
        direction = 1 if mode == 1 else 0
        phase = 0
        repeat = 1
        flags = 0
        for step in range(75):
            await b.cycle()
            if phase == 2:
                phase = 0
                limit = (direction == 0 and count >= 4) or (direction == 1 and count == 0)
                if limit:
                    flags |= 0x200
                    if repeat == 0:
                        flags |= 0x100
                        repeat = 1
                    else:
                        repeat -= 1
                    if mode == 2:
                        direction ^= 1
                    elif direction == 0:
                        count = 0
                    else:
                        count = 4
                else:
                    count += -1 if direction else 1
            else:
                phase += 1
            got_count = await b.peek(0x10)
            got_phase = await b.peek(0x08)
            state = await b.peek(0x28)
            status = await b.peek(0x1c)
            assert got_count == count, (mode, step, got_count, count)
            assert got_phase == phase, (mode, step, got_phase, phase)
            assert state & 1 == direction, (mode, step, state, direction)
            assert (state >> 16) & 0xff == repeat, (mode, step, state, repeat)
            assert status & 0x300 == flags, (mode, step, status, flags)
    await b.reset()
    await b.write(0x0c, 2)
    await b.write(0x14, 1)
    await b.write(0x18, 1)
    await b.write(0x00, 9)
    await b.idle(8)
    assert await b.read(0x00) & 1 == 0
    assert await b.read(0x10) == 0
    assert await b.read(0x1c) & 0x300 == 0x300


@cocotb.test()
async def buffering_updates_irq_and_phase(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x00, 0x10)
    await b.write(0x0c, 3)
    await b.write(0x04, 5)
    await b.write(0x10, 0x456789ab)
    await b.write(0x18, 0)
    assert await b.read(0x10) == 0x456789ab
    await b.write(0x18, 1)
    assert await b.read(0x10) == 0
    assert await b.read(0x1c) & 0x100
    assert int(dut.IRQ.value) == 0
    await b.write(0x20, 0x100)
    await b.idle(2)
    assert int(dut.IRQ.value) == 1
    assert await b.read(0x24) == 0x100
    await b.write(0x1c, 0x100)
    await b.idle(2)
    assert int(dut.IRQ.value) == 0
    await b.write(0x08, 4)
    await b.write(0x00, 0x11)
    await b.cycle()
    assert await b.peek(0x08) == 5
    assert await b.peek(0x10) == 0
    await b.cycle()
    assert await b.peek(0x08) == 0
    assert await b.peek(0x10) == 1
    await b.write(0x00, 0x10)
    await b.write(0x40, 0x50 | (6 << 1))
    await b.write(0x44, 7)
    await b.write(0x10, 2)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1 == 0
    await b.write(0x18, 1)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1 == 1
    await b.write(0x44, 0)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1 == 1
    await b.write(0x18, 1)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1 == 0


@cocotb.test()
async def compare_actions_and_polarity(dut):
    b = Bench(dut)
    await b.reset()
    await b.write(0x0c, 4)
    for n, mode in enumerate([1, 3, 7, 6]):
        await b.write(0x44 + n*16, 2)
        await b.write(0x40 + n*16, 0x40 | (mode << 1))
    await b.write(0x18, 1)
    await b.write(0x1c, 0x7ff)
    await b.write(0x00, 1)
    count = 0
    prior_tick = False
    level = [0, 0, 0, 1]
    for step in range(24):
        await b.cycle()
        match = prior_tick and count == 2
        if match:
            level[0] = 1
            level[1] ^= 1
        level[2] = int(match)
        level[3] = int(count < 2)
        count = 0 if count >= 4 else count + 1
        prior_tick = True
        expected = sum(level[n] << n for n in range(4))
        assert int(dut.pwm_o.value) == expected, (step, expected, int(dut.pwm_o.value))
    assert await b.peek(0x1c) & 15 == 15
    await b.write(0x00, 0)
    await b.write(0x40, 0x40 | 0x20 | (5 << 1))
    await b.idle(2)
    assert int(dut.pwm_o.value) & 1 == 0
    await b.write(0x40, 0x40 | 0x20 | (4 << 1))
    await b.idle(2)
    assert int(dut.pwm_o.value) & 1 == 1
    await b.write(0x40, 0x20 | (4 << 1))
    assert int(dut.pwm_o.value) & 1 == 0


@cocotb.test()
async def capture_dividers_overcapture_and_trigger(dut):
    b = Bench(dut)
    await b.reset()
    for n in range(4):
        await b.write(0x40 + 16*n, 1 | (2 << 9) | (n << 16))
    for event in range(1, 9):
        await b.write(0x10, 0x100 + event)
        dut.cap_i.value = 15 if event & 1 else 0
        await b.idle(7)
        status = await b.peek(0x1c)
        for n in range(4):
            assert bool(status & (1 << n)) == (event >= (1 << n)), (event, n, status)
    status = await b.read(0x1c)
    assert status & 15 == 15
    assert status & 0xf0 == 0x70
    for n in range(4):
        assert await b.read(0x44 + 16*n) == 0x108
    assert await b.read(0x1c) & 15 == 0
    await b.write(0x1c, 0xf0)
    assert await b.read(0x1c) & 0xf0 == 0
    await b.write(0x10, 0xabcdef01)
    await b.write(0x44, 0x12345678)
    assert await b.read(0x44) == 0x108
    await b.reset()
    await b.write(0x40 + 32, 2 << 9)
    await b.write(0x00, (2 << 7) | 0x20 | 0x40)
    await b.write(0x10, 123)
    dut.cap_i.value = 4
    await b.idle(8)
    assert await b.read(0x00) & 1 == 1
    assert await b.read(0x1c) & 0x500 == 0x500


@cocotb.test()
async def filter_sampling_and_input_routing(dut):
    b = Bench(dut)
    await b.reset()
    codes = [0, 6, 12, 15]
    periods = [1, 2, 4, 8]
    lengths = [1, 2, 5, 8]
    for n in range(4):
        await b.write(0x40 + 16*n, (codes[n] << 12) | (0x800 if n == 1 else 0))
    first = 0
    sync = 0
    filt = [0, 0, 0, 0]
    mismatch = [0, 0, 0, 0]
    divider = b.edges % 8
    for block, value in enumerate([15, 0, 5, 10, 15, 0]):
        dut.cap_i.value = value
        for k in range(80):
            for n in range(4):
                source = n ^ 1 if n == 1 else n
                x = (sync >> source) & 1
                if divider % periods[n] == periods[n] - 1:
                    if x == filt[n]:
                        mismatch[n] = 0
                    elif mismatch[n] >= lengths[n] - 1:
                        filt[n] = x
                        mismatch[n] = 0
                    else:
                        mismatch[n] += 1
            sync, first = first, value
            divider = (divider + 1) % 8
            await b.cycle()
            state = await b.peek(0x28)
            expected_filt = sum(filt[n] << n for n in range(4))
            assert (state >> 12) & 15 == sync, (block, k, state, sync)
            assert (state >> 4) & 15 == expected_filt, (block, k, state, expected_filt)


@cocotb.test()
async def capture_acknowledge_collision_and_count_boundaries(dut):
    b = Bench(dut)
    for use_read in [True, False]:
        await b.reset()
        await b.write(0x40, 1 | (2 << 9))
        await b.write(0x10, 0x55)
        dut.cap_i.value = 1
        await b.idle(7)
        assert await b.peek(0x1c) & 0x11 == 1
        await b.write(0x10, 0xaa)
        dut.cap_i.value = 0
        await b.idle(3)
        if use_read:
            old = await b.cycle(1, 1, 0, 0x44)
            assert old == 0x55
        else:
            await b.cycle(1, 1, 1, 0x1c, 0x11)
        assert await b.peek(0x1c) & 0x11 == 1
        assert await b.peek(0x44) == 0xaa
    for mode, start, expected, direction in [(0, 0xffffffff, 0, 0),
                                              (1, 0, 3, 1),
                                              (2, 0xffffffff, 0xffffffff, 1)]:
        await b.reset()
        await b.write(0x0c, 3 if mode != 2 else 0xffffffff)
        await b.write(0, mode << 1)
        await b.write(0x10, start)
        await b.write(0x1c, 0x7ff)
        await b.write(0, (mode << 1) | 1)
        await b.cycle()
        assert await b.peek(0x10) == expected
        assert await b.peek(0x28) & 1 == direction
        assert await b.peek(0x1c) & 0x300 == 0x300
