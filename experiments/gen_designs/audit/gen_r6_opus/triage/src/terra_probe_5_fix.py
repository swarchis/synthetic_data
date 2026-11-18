import cocotb
from cocotb.triggers import Timer


class Bench:
    def __init__(self, dut):
        self.dut = dut

    async def start(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        await self.cycle(reset=0)
        await self.cycle(reset=0)
        assert int(d.PREADY.value) == 1
        assert int(d.IRQ.value) == 0
        assert int(d.apre_o.value) == 0
        assert int(d.spre_o.value) == 0
        assert int(d.alarm_o.value) == 0
        assert int(d.wkup_o.value) == 0
        await self.cycle(reset=1)

    async def cycle(self, sel=0, enable=0, write=0, addr=0, data=0, reset=1):
        d = self.dut
        # Inputs are changed strictly between rising edges.
        await Timer(1, unit="ns")
        d.PRESETn.value = reset
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PADDR.value = addr
        d.PWDATA.value = data
        await Timer(3, unit="ns")
        value = int(d.PRDATA.value)
        assert int(d.PREADY.value) == 1
        await Timer(1, unit="ns")
        d.PCLK.value = 1
        await Timer(1, unit="ns")
        pins = (
            int(d.apre_o.value),
            int(d.spre_o.value),
            int(d.alarm_o.value),
            int(d.wkup_o.value),
            int(d.IRQ.value),
        )
        await Timer(4, unit="ns")
        d.PCLK.value = 0
        return value, pins

    async def write(self, addr, data):
        v, p = await self.cycle(1, 0, 1, addr, data)
        assert v == 0
        v, p = await self.cycle(1, 1, 1, addr, data)
        assert v == 0
        return p

    async def peek(self, addr):
        # A setup-cycle read has no side effects.
        v, p = await self.cycle(1, 0, 0, addr)
        return v

    async def read(self, addr):
        v, p = await self.cycle(1, 0, 0, addr)
        v, p = await self.cycle(1, 1, 0, addr)
        return v

    async def unlock(self):
        await self.write(8, 0x96)
        await self.write(8, 0x2B)

    async def wait_flag(self, mask, wanted, limit=1000):
        for i in range(limit):
            v = await self.peek(4)
            if (v & mask) == wanted:
                return
        assert False, "flag timeout"

    async def wait_spre(self, limit=3000):
        for i in range(limit):
            v, p = await self.cycle()
            if p[1]:
                return
        assert False, "spre timeout"


def bcd(n):
    return ((n // 10) << 4) | (n % 10)


def tm(h, m, s):
    return bcd(h) | (bcd(m) << 8) | (bcd(s) << 16)


def dt(w, d, m, y):
    return (w << 24) | (bcd(d) << 16) | (bcd(m) << 8) | bcd(y)


class TimebaseModel:
    def __init__(self, bench):
        self.b = bench
        self.tdiv = 1
        self.adiv = 7
        self.sdiv = 31
        self.tcnt = 1
        self.acnt = 0
        self.ss = 31
        self.wcnt = 0
        self.rdly = 0
        self.phase = 0
        self.isc = 0
        self.initf = 0
        self.mode = 0
        self.wps = 0
        self.trim = 0
        self.active = 0
        self.calpf = 0
        self.cpcnt = 0
        self.index = 0

    def stored_trim(self, data):
        v = data & 0x01FF0031
        win = (v >> 4) & 3
        if win != 0:
            v &= ~(1 << 16)
        if win >= 2:
            v &= ~(1 << 17)
        return v

    async def step(self, sel=0, enable=0, write=0, addr=0, data=0):
        tick = self.tcnt == self.tdiv
        counting = tick and not self.initf and self.rdly == 0
        win = (self.active >> 4) & 3
        limit = 4095 if win == 0 else (2047 if win == 1 else 1023)
        masked = False
        for k in range(9):
            bit = 11 - k
            if ((self.active >> (16 + k)) & 1) and (
                self.wcnt & ((1 << (bit + 1)) - 1)
            ) == (1 << bit):
                masked = True
        insert = bool(self.active & 1) and self.adiv >= 3 and (self.wcnt & 7) == 0
        pulses = 1 - int(masked) + int(insert) if counting else 0
        newac = self.acnt
        apre = 0
        for i in range(pulses):
            if newac >= self.adiv:
                newac = 0
                apre = 1
            else:
                newac += 1
        spre = int(bool(apre) and self.ss == 0)
        newss = self.ss
        if apre:
            newss = self.sdiv if self.ss == 0 else self.ss - 1

        a = addr & 0xFFFC
        transfer = bool(sel and enable and write)
        protected = transfer and self.wps == 2
        modewrite = protected and a == 0
        divwrite = protected and a == 0x0C and self.initf
        trimwrite = protected and a == 0x1C and (self.initf or not self.calpf)
        newmode = (data & 3) if modewrite else self.mode
        leaving = bool(modewrite and self.initf and not (data & 1))

        if sel and not write:
            expected = None
            mask = 0xFFFFFFFF
            if a == 0x38:
                expected = (
                    self.tcnt
                    | (self.acnt << 8)
                    | (self.wcnt << 16)
                    | (self.rdly << 28)
                )
            elif a == 0x3C:
                expected = (
                    self.ss
                    | (self.cpcnt << 16)
                    | (self.phase << 18)
                    | (self.isc << 28)
                )
                mask = 0x1007FFFF
            elif a == 4:
                expected = self.initf | (self.calpf << 3) | (self.wps << 10)
                mask = 0xC09
            elif a == 0:
                expected = self.mode
                mask = 3
            elif a == 0x0C:
                expected = self.tdiv | (self.adiv << 8) | (self.sdiv << 16)
            elif a == 0x1C:
                expected = self.trim
            elif a == 0x40:
                expected = self.active
            elif a == 8 or a == 0x20 or a >= 0x44:
                expected = 0
        else:
            expected = 0
            mask = 0xFFFFFFFF

        value, pins = await self.b.cycle(sel, enable, write, addr, data)
        if expected is not None:
            assert (value & mask) == expected, (
                "read", hex(a), hex(value), hex(expected), hex(mask), self.index
            )
        assert pins[0] == apre, ("apre", self.index)
        assert pins[1] == spre, ("spre", self.index)

        if tick:
            self.wcnt = 0 if self.wcnt >= limit else self.wcnt + 1
            self.phase ^= 1
        self.tcnt = 0 if tick or divwrite else self.tcnt + 1

        if leaving:
            self.rdly = 4
        elif tick and self.rdly:
            self.rdly -= 1

        if leaving:
            self.acnt = 0
            self.ss = self.sdiv
        else:
            self.acnt = newac
            self.ss = newss

        if trimwrite:
            self.trim = self.stored_trim(data)
            self.cpcnt = 0
            if self.initf:
                self.active = self.trim
                self.calpf = 0
            else:
                self.calpf = 1
        elif apre and self.calpf:
            if self.cpcnt == 2:
                self.active = self.trim
                self.calpf = 0
                self.cpcnt = 0
            else:
                self.cpcnt += 1

        if not (newmode & 1):
            self.initf = 0
            self.isc = 0
        elif tick and (self.mode & 1) and not self.initf:
            if self.isc:
                self.initf = 1
                self.isc = 0
            else:
                self.isc = 1

        if divwrite:
            self.tdiv = data & 255
            self.adiv = (data >> 8) & 127
            self.sdiv = (data >> 16) & 32767

        if transfer and a == 8:
            key = data & 255
            if key == 0x96:
                if self.wps == 0:
                    self.wps = 1
            elif key == 0x2B:
                if self.wps == 1:
                    self.wps = 2
            else:
                self.wps = 0

        self.mode = newmode
        self.index += 1

    async def write(self, addr, data):
        await self.step(1, 0, 1, addr, data)
        await self.step(1, 1, 1, addr, data)

    async def probe(self, count):
        regs = [0x38, 0x3C, 4, 0x40, 0x1C, 0x0C, 0]
        for i in range(count):
            await self.step(1, 0, 0, regs[i % len(regs)])


@cocotb.test()
async def timebase_calibration_and_initialization(dut):
    b = Bench(dut)
    await b.start()
    m = TimebaseModel(b)

    await m.probe(100)
    await m.write(0, 1)  # Locked.
    await m.write(8, 0x2B)
    await m.write(8, 0x12340096)
    await m.write(8, 0x96)
    await m.write(8, 0x2B)
    await m.write(0, 1)
    await m.probe(10)
    await m.write(0x0C, (7 << 16) | (3 << 8))
    await m.write(0x1C, (0x1FF << 16) | 1)
    await m.probe(30)
    await m.write(0, 2)
    await m.probe(9000)

    # A pending calibration write is ignored; the accepted setting takes
    # effect only after three subsequent apre edges.
    await m.write(0x1C, (0x155 << 16) | 0x11)
    await m.write(0x1C, (0x0AA << 16) | 0x21)
    await m.probe(5000)
    await m.write(0x1C, (0x1FF << 16) | 0x21)
    await m.probe(5000)
    await m.write(0x1C, (0x101 << 16) | 0x31)
    await m.probe(2500)

    # Reconfigure while stopped and exercise insertion inhibition at ADIV=2.
    await m.write(0, 3)
    await m.probe(5)
    await m.write(0x0C, (3 << 16) | (2 << 8) | 1)
    await m.write(0x1C, (0x100 << 16) | 1)
    await m.write(0, 2)
    await m.probe(2500)
    await m.write(8, 0)
    await m.write(0x1C, 0)
    await m.probe(100)


@cocotb.test()
async def apb_keys_calendar_and_validation(dut):
    b = Bench(dut)
    await b.start()

    assert await b.peek(0x08) == 0
    assert await b.peek(0x44) == 0
    assert await b.peek(0xFFFF0047) == 0
    assert await b.peek(0x0C) == 0x001F0701
    assert await b.peek(0x14) == 0x06010100
    assert await b.peek(0x18) == 31

    # Setup cycles and deselected accesses cannot write.
    await b.cycle(1, 0, 1, 8, 0x96)
    await b.cycle(0, 1, 1, 8, 0x96)
    assert (await b.peek(4) >> 10) & 3 == 0
    await b.write(8, 0x2B)
    assert (await b.peek(4) >> 10) & 3 == 0
    await b.write(8, 0x96)
    assert (await b.peek(4) >> 10) & 3 == 1
    await b.write(8, 0x96)
    await b.write(8, 0x100002B)
    assert (await b.peek(4) >> 10) & 3 == 2
    await b.write(8, 0x2B)
    assert (await b.peek(4) >> 10) & 3 == 2

    await b.write(0, 3)
    await b.wait_flag(1, 1)
    # Upper address bits and low alignment bits are ignored.
    await b.write(0xABCD000F, (0 << 16) | 31)
    assert await b.peek(0x0C) == 31
    await b.write(0x10, tm(12, 34, 56) | 0xFF8080C0)
    assert await b.peek(0x10) == tm(12, 34, 56)
    await b.write(0x14, dt(3, 31, 2, 23) | 0xF8C0E000)
    assert await b.peek(0x14) == dt(3, 31, 2, 23)

    valid_time = tm(12, 34, 56)
    invalid_times = [
        0x0000000A, 0x00000024, 0x00000030,
        0x00000A00, 0x00006000,
        0x000A0000, 0x00600000,
    ]
    for x in invalid_times:
        await b.write(0x10, x)
        assert await b.peek(0x10) == valid_time

    valid_date = dt(3, 31, 2, 23)
    invalid_dates = [
        dt(0, 1, 1, 0), 0x0101010A, 0x010101A0,
        0x01010000, 0x01011300, 0x01011A00,
        0x01000100, 0x01320100, 0x010A0100,
    ]
    for x in invalid_dates:
        await b.write(0x14, x)
        assert await b.peek(0x14) == valid_date

    cases = [
        (23, 59, 59, 7, 31, 12, 99, 0, 0, 0, 1, 1, 1, 0),
        (23, 59, 59, 6, 28, 2, 0, 0, 0, 0, 7, 29, 2, 0),
        (23, 59, 59, 7, 29, 2, 4, 0, 0, 0, 1, 1, 3, 4),
        (23, 59, 59, 2, 28, 2, 1, 0, 0, 0, 3, 1, 3, 1),
        (23, 59, 59, 3, 30, 4, 24, 0, 0, 0, 4, 1, 5, 24),
        (23, 59, 59, 4, 31, 7, 24, 0, 0, 0, 5, 1, 8, 24),
        (23, 59, 59, 1, 31, 2, 23, 0, 0, 0, 2, 1, 3, 23),
        (12, 59, 59, 4, 9, 9, 9, 13, 0, 0, 4, 9, 9, 9),
        (9, 9, 9, 5, 10, 10, 10, 9, 9, 10, 5, 10, 10, 10),
        (19, 59, 59, 6, 1, 1, 96, 20, 0, 0, 6, 1, 1, 96),
    ]
    for c in cases:
        await b.write(0, 3)
        await b.wait_flag(1, 1)
        await b.write(0x10, tm(c[0], c[1], c[2]))
        await b.write(0x14, dt(c[3], c[4], c[5], c[6]))
        await b.write(0, 2)
        await b.wait_spre()
        assert await b.peek(0x10) == tm(c[7], c[8], c[9]), c
        assert await b.peek(0x14) == dt(c[10], c[11], c[12], c[13]), c

    # Writes outside initialization are refused.
    await b.write(0x0C, 0)
    assert await b.peek(0x0C) == 31
    await b.write(8, 0)
    assert (await b.peek(4) >> 10) & 3 == 0
    await b.write(0, 1)
    assert (await b.peek(0) & 3) == 2


@cocotb.test()
async def wakeup_counter_and_interrupt(dut):
    b = Bench(dut)
    await b.start()
    await b.unlock()
    await b.write(0, 1)
    await b.wait_flag(1, 1)
    await b.write(0x0C, 0)  # Every cycle is a tick; no counting in INIT.

    for sel in range(4):
        await b.write(0, 1)
        await b.wait_flag(0x20, 0x20)
        await b.write(4, 0x80)
        await b.write(0x30, (2 << 16) | (sel << 4))
        assert await b.peek(0x30) == (2 << 16) | (sel << 4)
        await b.write(0, 0x301)
        div = 0
        cnt = 2
        flag = 0

        for i in range(200):
            clear = i % 19 == 7
            if clear:
                value, pins = await b.cycle(1, 1, 1, 4, 0x80)
            else:
                addr = [0x34, 0x3C, 4][i % 3]
                value, pins = await b.cycle(1, 0, 0, addr)
                if addr == 0x34:
                    assert value == cnt
                elif addr == 0x3C:
                    assert ((value >> 24) & 15) == div
                else:
                    assert ((value >> 7) & 1) == flag

            clock_edge = (div & ((1 << (sel + 1)) - 1)) == (
                (1 << (sel + 1)) - 1
            )
            div = (div + 1) & 15
            if clear:
                flag = 0
            if clock_edge:
                if cnt == 0:
                    cnt = 2
                    flag = 1
                else:
                    cnt -= 1
            assert pins[3] == flag
            assert pins[4] == flag

        # Configuration is refused while enabled.
        await b.write(0x30, 0)
        assert await b.peek(0x30) == (2 << 16) | (sel << 4)

    await b.write(0, 1)
    await b.wait_flag(0x20, 0x20)
    await b.write(0x30, (2 << 16) | (6 << 4))
    await b.write(0, 0x101)
    assert await b.peek(0x34) == 0x10002


@cocotb.test()
async def alarm_shift_and_shadow_locks(dut):
    b = Bench(dut)
    await b.start()
    await b.unlock()

    # Lock side effects only occur on access reads in shadow mode.
    await b.peek(0x18)
    assert (await b.peek(4) & 0x3000) == 0
    await b.read(0x18)
    assert (await b.peek(4) & 0x3000) == 0x3000
    await b.read(0x14)
    assert (await b.peek(4) & 0x3000) == 0
    await b.read(0x10)
    assert (await b.peek(4) & 0x3000) == 0x2000
    await b.read(0x14)

    # A shift is due on the second tick after its write. Choose a long
    # prescaler so that no ordinary apre edge interferes with this check.
    await b.write(0, 3)
    await b.wait_flag(1, 1)
    await b.write(0x0C, (31 << 16) | (7 << 8) | 63)
    await b.write(0x10, tm(12, 34, 56))
    await b.write(0, 2)
    while (await b.peek(0x38) >> 28) & 7:  # AUDIT FIX: wait out the restart delay (RDLY) so the due tick is a counting tick
        pass
    await b.write(0x20, (123 << 16) | 1)
    await b.wait_flag(4, 0, 300)
    assert (await b.peek(0x3C) & 0xFFFF) == 154
    assert await b.peek(0x10) == tm(12, 34, 57)
    assert await b.peek(0x20) == 0

    # Alarm with all calendar fields masked and SSM=0 checks on spre only.
    await b.write(0, 3)
    await b.wait_flag(1, 1)
    await b.write(0x0C, (2 << 16) | 1)
    await b.write(0x24, 7 << 24)
    await b.write(0x28, 1 << 13)
    await b.write(0x2C, 0)
    await b.write(0, 2)
    await b.write(4, 0x40)
    pins = await b.write(0, 0x32)
    previous_spre = pins[1]
    flag = 0
    for i in range(160):
        clear = i % 13 == 4
        if clear:
            value, pins = await b.cycle(1, 1, 1, 4, 0x40)
        else:
            value, pins = await b.cycle(1, 0, 0, 4)
            assert ((value >> 6) & 1) == flag
        if clear:
            flag = 0
        if previous_spre:
            flag = 1
        assert pins[2] == previous_spre
        assert pins[4] == flag
        previous_spre = pins[1]

    await b.write(0, 2)
    await b.write(4, 0x40)
    assert (await b.peek(4) & 0x40) == 0
    assert int(dut.IRQ.value) == 0
