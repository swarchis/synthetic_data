"""Cycle-based, top-level-only checks for the local timer specification."""
import cocotb
from cocotb.triggers import Timer
from random import Random

WORD = 0xFFFFFFFF


class Reference:
    def reset(self):
        self.ctrl = 0
        self.ier = 0
        self.sr = 0
        self.cnt = 0
        self.psc = 0
        self.arr = WORD
        self.conf = [0] * 4
        self.ccr = [0] * 4
        self.comp = [0] * 4
        self.ref = [0] * 4
        self.s1 = [0] * 4
        self.s2 = [0] * 4
        self.filt = [0] * 4
        self.fprev = [0] * 4
        self.samples = [0] * 4
        self.edges = [0] * 4
        self.div = 0
        self.prescale = 0
        self.limit = WORD
        self.irq = 0

    def read(self, addr):
        a = addr & 0xFFC
        if a == 0:
            return self.ctrl
        if a == 4:
            return self.ier
        if a == 8:
            return self.sr
        if a == 0x10:
            return self.cnt
        if a == 0x14:
            return self.psc
        if a == 0x18:
            return self.arr
        if 0x20 <= a <= 0x2C:
            return self.conf[(a - 0x20) // 4]
        if 0x30 <= a <= 0x3C:
            return self.ccr[(a - 0x30) // 4]
        if a == 0xFC:
            return 0x47540101
        return 0

    def pins(self):
        result = 0
        for n in range(4):
            cfg = self.conf[n]
            if cfg & 1 and not cfg & 2:
                result |= (self.ref[n] ^ ((cfg >> 6) & 1)) << n
        return result

    def edge(self, sel, penable, pwrite, address, data, inputs):
        a = address & 0xFFC
        wr = bool(sel and penable and pwrite)
        rd = bool(sel and penable and not pwrite)
        c = self.ctrl
        cen = c & 1
        udis = (c >> 1) & 1
        urs = (c >> 2) & 1
        opm = (c >> 3) & 1
        direction = (c >> 4) & 1
        cms = (c >> 5) & 3
        arpe = (c >> 7) & 1
        caprst = (c >> 8) & 1
        oldcnt = self.cnt
        oldsr = self.sr
        oldier = self.ier
        oldarr = self.arr
        oldpsc = self.psc
        oldccr = self.ccr[:]
        tick = bool(cen and self.div == self.prescale)
        ug = bool(wr and a == 0x0C and data & 0x100)
        sw = data & 15 if wr and a == 0x0C else 0
        captures = [False] * 4
        matches = [False] * 4
        selected = [False] * 4
        for n in range(4):
            cfg = self.conf[n]
            enabled = bool(cfg & 1 and cfg & 2)
            rising = self.filt[n] and not self.fprev[n]
            falling = not self.filt[n] and self.fprev[n]
            selected[n] = bool(enabled and ((rising and cfg & 0x100) or
                                             (falling and cfg & 0x200)))
            threshold = (1 << ((cfg >> 10) & 3)) - 1
            hw = selected[n] and self.edges[n] >= threshold
            captures[n] = bool(cfg & 2 and (hw or sw & (1 << n)))
            matches[n] = bool(tick and not cfg & 2 and oldcnt == self.comp[n])
        reinit = bool(ug or (caprst and captures[0]))
        if not direction:
            wrap = bool(tick and oldcnt >= self.limit)
        else:
            wrap = bool(tick and oldcnt == 0)
        update = bool(not udis and (wrap or reinit))
        next_limit = self.limit
        if update:
            next_limit = oldarr
        if wr and a == 0x18 and not arpe:
            next_limit = data & WORD
        if reinit:
            self.cnt = next_limit if not cms and direction else 0
        elif wr and a == 0x10:
            self.cnt = data & WORD
        elif tick:
            if not direction:
                if oldcnt >= self.limit:
                    self.cnt = ((oldcnt - 1) & WORD if oldcnt else 0) if cms else 0
                else:
                    self.cnt = (oldcnt + 1) & WORD
            elif oldcnt == 0:
                self.cnt = 1 if cms else next_limit
            else:
                self.cnt = oldcnt - 1
        if reinit:
            self.div = 0
        elif cen:
            self.div = 0 if tick else (self.div + 1) & 0xFFFF
        if update:
            self.prescale = oldpsc
        self.limit = next_limit
        next_dir = direction
        if cms and reinit:
            next_dir = 0
        elif cms and wrap:
            next_dir = 0 if direction else 1
        if wr and a == 0:
            self.ctrl = (data & 0x1EF) | ((data & 0x10) if not cms else next_dir << 4)
        else:
            self.ctrl = (c & 0x1EF) | (next_dir << 4)
            if wrap and opm:
                self.ctrl &= 0x1FE
        if wr and a == 4:
            self.ier = data & 0x1FF
        if wr and a == 0x14:
            self.psc = data & 0xFFFF
        if wr and a == 0x18:
            self.arr = data & WORD
        sets = 0x100 if not udis and (wrap or (reinit and not urs)) else 0
        for n in range(4):
            cfg = self.conf[n]
            enabled = bool(cfg & 1 and cfg & 2)
            mode = bool(cfg & 2)
            ocm = (cfg >> 2) & 7
            pe = bool(cfg & 0x20)
            if captures[n] or (not mode and sw & (1 << n)):
                sets |= 1 << n
            if captures[n] and oldsr & (1 << n):
                sets |= 1 << (n + 4)
            if matches[n] and (cms in (0, 3) or (cms == 1 and direction) or (cms == 2 and not direction)):
                sets |= 1 << n
            if mode:
                self.ref[n] = 0
            elif ocm == 1 and matches[n]:
                self.ref[n] = 1
            elif ocm == 2 and matches[n]:
                self.ref[n] = 0
            elif ocm == 3 and matches[n]:
                self.ref[n] ^= 1
            elif ocm == 4:
                self.ref[n] = 0
            elif ocm == 5:
                self.ref[n] = 1
            elif ocm == 6:
                self.ref[n] = int(oldcnt < self.comp[n])
            elif ocm == 7:
                self.ref[n] = int(oldcnt >= self.comp[n])
            if update:
                self.comp[n] = oldccr[n]
            if wr and a == 0x30 + 4 * n and not mode:
                self.ccr[n] = data & WORD
                if not pe:
                    self.comp[n] = data & WORD
            if captures[n]:
                self.ccr[n] = oldcnt
            if rd and a == 0x30 + 4 * n and mode:
                self.sr &= ~(1 << n)
            if not enabled:
                self.filt[n] = 0
                self.fprev[n] = 0
                self.samples[n] = 0
                self.edges[n] = 0
            else:
                self.fprev[n] = self.filt[n]
                if self.s2[n] == self.filt[n]:
                    self.samples[n] = 0
                elif self.samples[n] >= (cfg >> 12):
                    self.filt[n] = self.s2[n]
                    self.samples[n] = 0
                else:
                    self.samples[n] = (self.samples[n] + 1) & 15
                if selected[n]:
                    threshold = (1 << ((cfg >> 10) & 3)) - 1
                    self.edges[n] = 0 if self.edges[n] >= threshold else (self.edges[n] + 1) & 7
            self.s2[n] = self.s1[n]
            self.s1[n] = (inputs >> n) & 1
            if wr and a == 0x20 + 4 * n:
                self.conf[n] = data & 0xFF7F
        self.irq = int(bool(oldsr & oldier))
        if wr and a == 8:
            self.sr &= ~(data & 0x1FF)
        self.sr |= sets


class Testbench:
    def init(self, dut):
        self.dut = dut
        self.ref = Reference()
        self.ref.reset()
        self.inputs = 0
        self.number = 0

    async def reset(self):
        d = self.dut
        d.PCLK.value = 0
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        self.inputs = 0
        self.ref.reset()
        await Timer(2, unit="ns")
        assert int(d.IRQ.value) == 0 and int(d.pwm_o.value) == 0
        assert int(d.PREADY.value) == 1 and int(d.PRDATA.value) == 0
        d.PCLK.value = 1
        await Timer(2, unit="ns")
        d.PCLK.value = 0
        await Timer(2, unit="ns")
        d.PRESETn.value = 1
        await Timer(2, unit="ns")

    def check(self, addr):
        d = self.dut
        r = self.ref
        assert int(d.PREADY.value) == 1, (self.number, "PREADY")
        assert int(d.PRDATA.value) == r.read(addr), (self.number, "PRDATA", hex(addr), hex(int(d.PRDATA.value)), hex(r.read(addr)))
        assert int(d.pwm_o.value) == r.pins(), (self.number, "pwm", int(d.pwm_o.value), r.pins())
        assert int(d.IRQ.value) == r.irq, (self.number, "IRQ", int(d.IRQ.value), r.irq)

    async def cycle(self, addr=0, data=0, sel=0, enable=0, write=0):
        d = self.dut
        d.PCLK.value = 0
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PADDR.value = addr
        d.PWDATA.value = data & WORD
        d.cap_i.value = self.inputs
        await Timer(5, unit="ns")
        self.check(addr)
        self.ref.edge(sel, enable, write, addr, data, self.inputs)
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        self.number += 1
        self.check(addr)

    async def write(self, addr, data):
        await self.cycle(addr, data, 1, 0, 1)
        await self.cycle(addr, data, 1, 1, 1)

    async def read(self, addr):
        await self.cycle(addr, 0, 1, 0, 0)
        await self.cycle(addr, 0, 1, 1, 0)

    async def idle(self, count, addr=0x10):
        for unused in range(count):
            await self.cycle(addr)

    async def scan(self):
        for addr in list(range(0, 0x50, 4)) + [0xFC, 0x100, 0x1004]:
            await self.cycle(addr)


@cocotb.test()
async def independent_local_spec_regression(dut):
    b = Testbench()
    b.init(dut)
    await b.reset()
    await b.scan()
    # APB select qualification, word aliases, read masks and the ID register.
    for addr, value in [(4, 0xFFFFFFFF), (0x14, 0xABCDEF12), (0x1C, 0xFFFFFFFF),
                        (0x20, 0xFFFFFFFF), (0x24, 0xA5A55A5A), (0xFC, 0),
                        (0x100, 0xFFFFFFFF), (0x10018, 0x12345678)]:
        await b.cycle(addr, value, 0, 1, 1)
        await b.cycle(addr, value, 1, 0, 1)
        await b.write(addr | 3, value)
        await b.cycle(addr | 0x10000, 0, 0, 0, 1)
    await b.scan()
    await b.reset()
    # Flags, read side effects and registered interrupt delay.
    await b.write(4, 0x1FF)
    await b.write(0x0C, 0x10F)
    await b.read(0x30)
    await b.write(8, 0x105)
    await b.write(8, 0)
    await b.idle(3, 8)
    await b.write(8, 0x1FF)
    # Force/PWM, polarity and preload transfer, including disabled channels.
    for n in range(4):
        await b.write(0x30 + 4 * n, n + 2)
        await b.write(0x20 + 4 * n, 1 | ((n + 4) << 2))
    await b.write(0x10, 2)
    await b.idle(4)
    for n in range(4):
        await b.write(0x20 + 4 * n, 1 | 0x40 | (6 << 2) | 0x20)
        await b.write(0x30 + 4 * n, 8 + n)
    await b.idle(4)
    await b.write(0x0C, 0x100)
    await b.idle(4)
    # Prescaling, all center modes, and match direction filtering.
    for psc in (0, 1, 3):
        for cms in range(4):
            await b.write(0, 0)
            await b.write(0x14, psc)
            await b.write(0x18, 4)
            await b.write(0x0C, 0x100)
            await b.write(8, 0x1FF)
            for n in range(4):
                await b.write(0x20 + 4 * n, 1 | ((n + 1) << 2))
                await b.write(0x30 + 4 * n, n)
            await b.write(0, 1 | (cms << 5))
            await b.idle(90)
            await b.scan()
    await b.write(0, 0)
    await b.write(0x18, 3)
    await b.write(0x14, 0)
    await b.write(0x0C, 0x100)
    # Out-of-range and zero-limit boundary cases; mode, OPM, UDIS and URS.
    for ctrl in (0x11, 0x21, 0x09, 0x03, 0x05, 0x81):
        await b.write(0, 0)
        await b.write(0x10, 5)
        await b.write(0, ctrl)
        await b.idle(16)
        await b.write(0x0C, 0x100)
        await b.scan()
    await b.write(0, 0)
    await b.write(0x18, 0)
    await b.write(0x0C, 0x100)
    await b.write(0, 0x21)
    await b.idle(12)
    # Directed coincident wrap, write-one-clear, reload, and OPM priorities.
    await b.reset()
    await b.write(0x18, 3)
    await b.write(0x10, 2)
    await b.write(0, 1)
    await b.write(8, 0x100)
    await b.cycle(8)
    await b.write(0, 0)
    await b.write(0x10, 1)
    await b.write(0, 0x11)
    await b.write(0x18, 7)
    await b.cycle(0x10)
    await b.write(0, 0)
    await b.write(0x18, 3)
    await b.write(0x10, 2)
    await b.write(0, 0x09)
    await b.write(0, 0x09)
    await b.cycle(0)
    await b.write(0, 0)
    await b.write(0x30, 3)
    await b.write(0x10, 2)
    await b.write(0, 1)
    await b.write(8, 1)
    await b.cycle(8)
    # Capture filter and all four prescalers. All selected edges are exercised.
    await b.reset()
    for n in range(4):
        await b.write(0x20 + 4 * n, 3 | 0x300 | (n << 10) | (n << 12))
    await b.write(4, 0x1FF)
    await b.write(0x10, 0x13579BDF)
    for step in range(24):
        b.inputs = 15 if step % 2 == 0 else 0
        await b.idle(9)
        await b.cycle(8)
    for n in range(4):
        await b.write(0x0C, 1 << n)
        await b.write(0x0C, 1 << n)
        await b.cycle(0x30 + 4 * n, 0, 1, 0, 0)
        await b.read(0x30 + 4 * n)
        await b.write(0x30 + 4 * n, 0xDEADBEEF)
    await b.scan()
    # Channel-0 capture resets the counter and performs a loading update.
    await b.write(0, 0x100)
    await b.write(0x10, 0x87654321)
    await b.write(0x0C, 1)
    await b.scan()
    await b.write(0, 0x102)
    await b.write(0x10, 42)
    await b.write(0x0C, 1)
    await b.scan()
    # Reproducible mixed traffic for simultaneous event and bus priorities.
    rng = Random(12345)
    addresses = [0, 4, 8, 0x0C, 0x10, 0x14, 0x18, 0x1C,
                 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C, 0xFC]
    values = [0, 1, 2, 3, 4, 7, 15, 0x55, 0xAA, 0x100, 0x1FF, 0xFFFFFFFF]
    for step in range(600):
        if step % 9 == 0:
            b.inputs = rng.randrange(16)
        a = addresses[rng.randrange(len(addresses))]
        if step % 5 == 0:
            await b.read(a | rng.randrange(4))
        elif step % 5 < 3:
            await b.write(a, values[rng.randrange(len(values))])
        else:
            await b.cycle(a, rng.randrange(0x10000), rng.randrange(2), 0, 1)
    await b.scan()
