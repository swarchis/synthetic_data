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
async def directed_shift_during_rdly(dut):
    b = Bench(dut)
    await b.start()
    await b.unlock()
    await b.write(0, 3)
    await b.wait_flag(1, 1)
    await b.write(0x0C, (31 << 16) | (7 << 8) | 63)
    await b.write(0x10, tm(12, 34, 56))
    await b.write(0, 2)
    tb = await b.peek(0x38)
    dut._log.info("after leaving init: TBASE=%08x RDLY=%d" % (tb, (tb >> 28) & 7))
    await b.write(0x20, (123 << 16) | 1)
    ticks = 0
    last_tcnt = None
    for i in range(400):
        tb = await b.peek(0x38)
        fl = await b.peek(4)
        tcnt = tb & 0xFF
        if last_tcnt is not None and tcnt < last_tcnt:
            ticks += 1
            dut._log.info("tick %d seen: RDLY=%d SHPF=%d SS=%d TIME=%06x" % (ticks, (tb >> 28) & 7, (fl >> 2) & 1, (await b.peek(0x3C)) & 0xFFFF, await b.peek(0x10)))
        last_tcnt = tcnt
        if (fl >> 2) & 1 == 0:
            break
    ss = (await b.peek(0x3C)) & 0xFFFF
    t = await b.peek(0x10)
    dut._log.info("SHPF cleared: SS=%d TIME=%06x (test expected SS=154 TIME=%06x)" % (ss, t, tm(12, 34, 57)))
    assert ss == 31 and t == tm(12, 34, 56), "shift was applied"
