import cocotb
from cocotb.triggers import Timer
from random import Random


class Driver:
    def __init__(self, dut):
        self.dut = dut

    async def tick(self, addr=0, data=0, sel=0, enable=0, write=0, cap=0):
        d = self.dut
        d.PCLK.value = 0
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.cap_i.value = cap
        await Timer(5, unit="ns")
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        assert int(d.PREADY.value) == 1
        return int(d.PRDATA.value), int(d.IRQ.value), int(d.pwm_o.value)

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
        assert int(d.PRDATA.value) == 0
        assert int(d.IRQ.value) == 0
        assert int(d.pwm_o.value) == 0
        await self.tick()
        await self.tick()
        d.PCLK.value = 0
        d.PRESETn.value = 1
        await Timer(2, unit="ns")

    async def wr(self, addr, data):
        return await self.tick(addr, data, 1, 1, 1)

    async def rd(self, addr):
        value, _, _ = await self.tick(addr, 0, 1, 1, 0)
        return value

    async def idle(self, cycles=1):
        result = None
        for _ in range(cycles):
            result = await self.tick()
        return result


class BaseModel:
    def __init__(self):
        self.ctrl = 0
        self.stat = 0
        self.ien = 0
        self.cnt = 0
        self.psc = 0
        self.arr = 0xffffffff
        self.rcr = 0
        self.smc = 0
        self.ccmr = [0, 0, 0, 0]
        self.ccr = [0, 0, 0, 0]
        self.psca = 0
        self.arr_a = 0xffffffff
        self.pcnt = 0
        self.rcnt = 0
        self.ccra = [0, 0, 0, 0]
        self.irq = 0

    def read_value(self, addr):
        a = addr & 0xffc
        if a == 0:
            return self.ctrl
        if a == 4:
            return self.stat
        if a == 8:
            return self.ien
        if a == 12:
            return self.stat & self.ien
        if a == 0x14:
            if self.ctrl & 0x4000:
                return (self.cnt & 0x7fffffff) | ((self.stat & 0x100) << 23)
            return self.cnt
        if a == 0x18:
            return self.psc
        if a == 0x1c:
            return self.arr
        if a == 0x20:
            return self.rcr
        if a == 0x28:
            return self.smc
        if 0x30 <= a <= 0x3c:
            return self.ccmr[(a - 0x30) // 4]
        if 0x40 <= a <= 0x4c:
            return self.ccr[(a - 0x40) // 4]
        return 0

    def step(self, addr, data, sel, enable, write):
        a = addr & 0xffc
        rd = self.read_value(addr)
        wr = bool(sel and enable and write)
        wc = wr and a == 0
        we = wr and a == 0x10
        ug = bool(we and data & 0x100)
        tg = bool(we and data & 0x200)

        cen = self.ctrl & 1
        opm = (self.ctrl >> 1) & 1
        direction = (self.ctrl >> 2) & 1
        cms = (self.ctrl >> 3) & 3
        arpe = (self.ctrl >> 5) & 1
        udis = (self.ctrl >> 6) & 1
        urs = (self.ctrl >> 7) & 1
        ldm = (self.ctrl >> 11) & 1
        ldok = (self.ctrl >> 12) & 1
        irqm = (self.ctrl >> 13) & 1
        sms = self.smc & 7

        clock_event = sms not in (2, 5) or (sms == 5 and tg)
        tick = bool(cen and clock_event and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arr_a)
        underflow = bool(tick and direction and self.cnt == 0)
        boundary = overflow or underflow
        move = direction ^ int(bool(boundary and cms))
        period_end = bool(boundary and self.rcnt == 0)
        restart = bool(ug or (tg and sms in (1, 4)))
        update = bool((period_end or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        rld = self.arr if load and arpe else self.arr_a

        sets = 0
        for n in range(4):
            mode = self.ccmr[n]
            cv = self.ccra[n ^ 1] if (mode & 0x80 and move) else self.ccra[n]
            match = tick and self.cnt == cv
            qualified = cms == 0 or cms == 3 or (cms == 1 and move) or (cms == 2 and not move)
            if (match and qualified) or (we and data & (1 << n)):
                sets |= 1 << n
        if update and (period_end or not urs):
            sets |= 0x100
        if tg:
            sets |= 0x200

        if irqm:
            next_irq = int(bool(sets & self.ien))
        else:
            next_irq = int(bool(self.stat & self.ien))

        clear = data & 0x7fff if wr and a == 4 else 0
        next_stat = (self.stat & ~clear) | sets

        if restart:
            next_pcnt = 0
        elif clock_event and cen:
            next_pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xffff
        else:
            next_pcnt = self.pcnt

        if restart:
            next_rcnt = self.rcr
        elif boundary:
            next_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1
        else:
            next_rcnt = self.rcnt

        if wr and a == 0x14:
            next_cnt = data
        elif restart:
            next_cnt = 0 if cms or not direction else rld
        elif tick:
            if overflow:
                next_cnt = (self.cnt - 1) & 0xffffffff if cms else 0
            elif underflow:
                next_cnt = 1 if cms else rld
            else:
                next_cnt = (self.cnt + (1 if not direction else -1)) & 0xffffffff
        else:
            next_cnt = self.cnt

        next_direction = direction
        if wc and cms == 0:
            next_direction = (data >> 2) & 1
        elif restart and cms:
            next_direction = 0
        elif boundary and cms:
            next_direction ^= 1

        if wc:
            next_cen = data & 1
        elif tg and sms in (3, 4):
            next_cen = 1
        elif update and opm:
            next_cen = 0
        else:
            next_cen = cen

        if wc:
            next_ldok = (data >> 12) & 1
        elif update:
            next_ldok = 0
        else:
            next_ldok = ldok

        if wc:
            next_ctrl = data & 0x7fff
        else:
            next_ctrl = self.ctrl
        next_ctrl = (next_ctrl & ~0x1005) | next_cen | (next_direction << 2) | (next_ldok << 12)

        next_psca = self.psc if load else self.psca
        if wr and a == 0x1c and not arpe:
            next_arr_a = data
        elif load and arpe:
            next_arr_a = self.arr
        else:
            next_arr_a = self.arr_a

        next_ccra = self.ccra[:]
        for n in range(4):
            if wr and a == 0x40 + 4 * n and not (self.ccmr[n] & 8):
                next_ccra[n] = data
            elif load and self.ccmr[n] & 8:
                next_ccra[n] = self.ccr[n]

        self.stat = next_stat & 0x7fff
        self.irq = next_irq
        self.pcnt = next_pcnt
        self.rcnt = next_rcnt
        self.cnt = next_cnt
        self.ctrl = next_ctrl
        self.psca = next_psca
        self.arr_a = next_arr_a
        self.ccra = next_ccra

        if wr:
            if a == 8:
                self.ien = data & 0x7fff
            elif a == 0x18:
                self.psc = data & 0xffff
            elif a == 0x1c:
                self.arr = data
            elif a == 0x20:
                self.rcr = data & 0xff
            elif a == 0x28:
                self.smc = data & 0x7ff
            elif 0x30 <= a <= 0x3c:
                self.ccmr[(a - 0x30) // 4] = data & 0x7fffff
            elif 0x40 <= a <= 0x4c:
                self.ccr[(a - 0x40) // 4] = data

        return rd, next_irq


@cocotb.test()
async def timebase_and_bus(dut):
    d = Driver(dut)
    await d.reset()
    model = BaseModel()
    rng = Random(183765)
    addresses = [0, 4, 8, 12, 0x10, 0x14, 0x18, 0x1c, 0x20,
                 0x28, 0x30, 0x34, 0x38, 0x3c, 0x40, 0x44,
                 0x48, 0x4c, 0x58, 0xffc]

    async def check(addr, data, sel, enable, write):
        expected, irq = model.step(addr, data, sel, enable, write)
        actual, actual_irq, _ = await d.tick(addr, data, sel, enable, write)
        assert actual == expected, (
            "PRDATA addr=%x expected=%x got=%x" % (addr, expected, actual)
        )
        assert actual_irq == irq, "IRQ expected=%d got=%d" % (irq, actual_irq)

    # Deliberately leave the access asserted for successive cycles too.
    for _ in range(12000):
        k = rng.randrange(100)
        if k < 15:
            addr = 0
            data = rng.randrange(0x8000)
        elif k < 23:
            addr = 0x10
            data = rng.choice([0x100, 0x200, 0x300, 1, 2, 4, 8, 15, 0xf000, 0])
        elif k < 31:
            addr = rng.choice([0x14, 0x1c, 0x40, 0x44, 0x48, 0x4c])
            data = rng.choice([0, 1, 2, 3, 4, 5, 7, 11, 0xffffffff, 0x80000000])
        elif k < 35:
            addr = 0x18
            data = rng.randrange(5)
        elif k < 38:
            addr = 0x20
            data = rng.randrange(4)
        elif k < 43:
            addr = rng.choice([0x30, 0x34, 0x38, 0x3c])
            # Compare mode, output disabled; vary preload and asymmetric compare.
            data = rng.choice([0, 8, 0x80, 0x88])
        elif k < 46:
            addr = 0x28
            data = rng.choice([0, 1, 2, 3, 4, 5])
        elif k < 50:
            addr = 8
            data = rng.randrange(0x8000)
        elif k < 54:
            addr = 4
            data = rng.randrange(0x8000)
        else:
            addr = rng.choice(addresses)
            data = rng.getrandbits(32)
            sel = rng.randrange(2)
            enable = rng.randrange(2)
            # These cycles are reads or inactive bus cycles.
            alias = addr | (rng.randrange(4)) | (rng.randrange(16) << 12)
            await check(alias, data, sel, enable, 0)
            continue
        alias = addr | rng.randrange(4) | (rng.randrange(16) << 12)
        await check(alias, data, 1, 1, 1)


@cocotb.test()
async def register_decode_and_reset(dut):
    d = Driver(dut)
    await d.reset()
    resets = {
        0x00: 0, 0x04: 0, 0x08: 0, 0x0c: 0, 0x10: 0,
        0x14: 0, 0x18: 0, 0x1c: 0xffffffff, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2c: 0, 0x30: 0, 0x34: 0,
        0x38: 0, 0x3c: 0, 0x40: 0, 0x44: 0, 0x48: 0,
        0x4c: 0, 0x50: 0, 0x54: 0, 0x58: 0, 0xffc: 0
    }
    for addr in resets:
        assert await d.rd(addr) == resets[addr]

    await d.wr(0x08, 0xffffffff)
    assert await d.rd(0xabc0100b) == 0x7fff
    await d.tick(0x08, 0, 1, 0, 1)
    assert await d.rd(0x08) == 0x7fff
    await d.tick(0x08, 0, 0, 1, 1)
    assert await d.rd(0x08) == 0x7fff
    await d.wr(0x18, 0xffffabcd)
    assert await d.rd(0x18) == 0xabcd
    await d.wr(0x20, 0xffffffff)
    assert await d.rd(0x20) == 0xff
    await d.wr(0x28, 0xfffff800)
    assert await d.rd(0x28) == 0
    await d.wr(0x54, 0xffffe000)
    assert await d.rd(0x54) == 0
    await d.wr(0x58, 0xffffffff)
    assert await d.rd(0x58) == 0

    # Read data changes on the clock even without an APB transfer.
    value, _, _ = await d.tick(0x1c, 0, 0, 0, 0)
    assert value == 0xffffffff
    dut.PCLK.value = 0
    dut.PADDR.value = 0x18
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0xffffffff

    # Reset is asynchronous, including the read data register.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.PREADY.value) == 1
    await d.tick(0x08, 0xffffffff, 1, 1, 1)
    assert int(dut.PRDATA.value) == 0
    dut.PCLK.value = 0
    dut.PRESETn.value = 1
    await Timer(2, unit="ns")
    assert await d.rd(0x08) == 0
    assert await d.rd(0x1c) == 0xffffffff


@cocotb.test()
async def capture_fifo(dut):
    d = Driver(dut)
    await d.reset()
    # Capture mode, software events work even with CCE clear.
    await d.wr(0x30, 2)
    for value in [11, 22, 33, 44]:
        await d.wr(0x14, value)
        await d.wr(0x10, 1)
    assert (await d.rd(0x50) & 0x37) == 4
    assert (await d.rd(4) & 1) == 1

    # A full FIFO without overwrite loses the new entry.
    await d.wr(0x14, 55)
    await d.wr(0x10, 1)
    assert (await d.rd(4) & 0x11) == 0x11
    for i, value in enumerate([11, 22, 33, 44]):
        assert await d.rd(0x40) == value
        assert (await d.rd(0x50) & 7) == 3 - i
        assert (await d.rd(4) & 1) == (1 if i < 3 else 0)

    # Empty reads do not advance the pointer.
    await d.rd(0x40)
    await d.wr(0x14, 77)
    await d.wr(0x10, 1)
    assert await d.rd(0x40) == 77
    await d.wr(0x40, 0xdeadbeef)
    assert (await d.rd(4) & 0x4000) != 0

    # Reset FIFO pointers by leaving capture mode.
    await d.wr(0x30, 0)
    await d.idle()
    await d.wr(0x30, 0x100002)
    await d.wr(4, 0x7fff)
    for value in [101, 102, 103, 104, 105, 106]:
        await d.wr(0x14, value)
        await d.wr(0x10, 1)
    assert (await d.rd(0x50) & 7) == 4
    assert (await d.rd(4) & 0x10) != 0
    for value in [103, 104, 105, 106]:
        assert await d.rd(0x40) == value
    assert (await d.rd(0x50) & 7) == 0


@cocotb.test()
async def filter_and_monitor(dut):
    d = Driver(dut)
    await d.reset()
    rng = Random(90210)
    first = [0, 0, 0, 0]
    syn = [0, 0, 0, 0]
    flt = [0, 0, 0, 0]
    fc = [0, 0, 0, 0]
    icf = [0, 0, 0, 0]
    fdc = 0
    fdiv = 0
    pins = 0

    for cycle in range(3500):
        if rng.randrange(5) == 0:
            pins = rng.randrange(16)
        choice = rng.randrange(20)
        if choice == 0:
            addr = 0
            data = rng.randrange(4) << 8
            sel, en, wr = 1, 1, 1
        elif choice < 5:
            n = choice - 1
            addr = 0x30 + 4 * n
            data = rng.randrange(16) << 16
            sel, en, wr = 1, 1, 1
        else:
            addr = 0x24
            data = 0
            sel, en, wr = 0, 0, 0

        expected_mon = sum(flt[n] << n for n in range(4)) | (flt[0] << 8)
        sample = (fdc & ((1 << fdiv) - 1)) == 0
        new_first = [(pins >> n) & 1 for n in range(4)]
        new_syn = first[:]
        if sample:
            for n in range(4):
                if syn[n] == flt[n]:
                    fc[n] = 0
                elif fc[n] >= icf[n]:
                    flt[n] = syn[n]
                    fc[n] = 0
                else:
                    fc[n] += 1
        first = new_first
        syn = new_syn
        fdc = (fdc + 1) & 7
        if wr and addr == 0:
            fdiv = (data >> 8) & 3
        elif wr and 0x30 <= addr <= 0x3c:
            icf[(addr - 0x30) // 4] = (data >> 16) & 15

        actual, _, _ = await d.tick(addr, data, sel, en, wr, pins)
        if addr == 0x24:
            assert actual == expected_mon, (
                "cycle %d MON expected=%x got=%x" % (cycle, expected_mon, actual)
            )


@cocotb.test()
async def outputs_break_and_lock(dut):
    d = Driver(dut)
    await d.reset()

    # Force-low channel, enabled output, dead time 3.
    await d.wr(0x30, 0x41)
    await d.wr(0x2c, 8 | (3 << 10) | (1 << 4))
    await d.idle(5)
    assert int(dut.pwm_o.value) & 1 == 0

    # Force high: REF, DTC and the output register each have their own timing.
    await d.wr(0x30, 0x51)
    for _ in range(4):
        _, _, pwm = await d.idle()
        assert pwm & 1 == 0
    _, _, pwm = await d.idle()
    assert pwm & 1 == 1

    # Break clears MOE; the off-state delay precedes the idle level.
    _, _, pwm = await d.wr(0x10, 0x400)
    assert pwm & 1 == 1
    for _ in range(3):
        _, _, pwm = await d.idle()
        assert pwm & 1 == 0
    _, _, pwm = await d.idle()
    assert pwm & 1 == 1
    assert (await d.rd(4) & 0x400) != 0
    assert (await d.rd(0x2c) & 8) == 0

    # MOE cannot be written while BIF is set.
    await d.wr(0x2c, 8)
    assert (await d.rd(0x2c) & 8) == 0
    await d.wr(4, 0x400)
    await d.wr(0x2c, 8)
    assert (await d.rd(0x2c) & 8) != 0

    # Paired-channel OR, AND and complement in steady state.
    await d.wr(0x30, 0x41)
    await d.wr(0x34, 0x51)
    await d.idle(8)
    assert int(dut.pwm_o.value) & 3 == 2
    await d.wr(0x30, 0x41 | (2 << 8))
    await d.idle(8)
    assert int(dut.pwm_o.value) & 3 == 3
    await d.wr(0x30, 0x41 | (1 << 8))
    await d.idle(8)
    assert int(dut.pwm_o.value) & 3 == 2
    await d.wr(0x30, 0x41 | (3 << 8))
    await d.idle(8)
    assert int(dut.pwm_o.value) & 3 == 2

    # Lock level 3 protects BRK, watchdog and selected channel fields.
    await d.reset()
    await d.wr(0x30, 0x1fc)
    await d.wr(0x54, 0x1230)
    await d.wr(0x2c, 0x300)
    await d.wr(0x30, 0)
    protected = (1 << 2) | (1 << 3) | (7 << 4) | (1 << 7) | (3 << 8)
    assert (await d.rd(0x30) & protected) == (0x1fc & protected)
    assert (await d.rd(4) & 0x4000) != 0
    await d.wr(4, 0x4000)
    await d.wr(0x54, 0)
    assert (await d.rd(0x54) & 0x1fff) == 0x1230
    assert (await d.rd(4) & 0x4000) != 0
    await d.wr(0x2c, 8)
    assert (await d.rd(0x2c) & 0x308) == 0x308
