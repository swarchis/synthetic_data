"""Port-only, cycle-accurate tests for the local gen_timer specification."""
import cocotb
from cocotb.triggers import Timer
from random import Random

MASK32 = 0xFFFFFFFF


class Model:
    def reset(self):
        self.ctrl = 0
        self.sr = 0
        self.ier = 0
        self.cnt = 0
        self.psc = 0
        self.arr = MASK32
        self.rep = 0
        self.cfg = [0] * 4
        self.ccr = [0] * 4
        self.active = [0] * 4
        self.ref = [0] * 4
        self.s1 = [0] * 4
        self.s2 = [0] * 4
        self.fin = [0] * 4
        self.fcount = [0] * 4
        self.eprev = [0] * 4
        self.div = [0] * 4
        self.pcount = 0
        self.pactive = 0
        self.aactive = MASK32
        self.rcount = 0
        self.irq = 0

    def read(self, addr):
        a = addr & 0xFC
        if a == 0:
            return self.ctrl
        if a == 4:
            return self.sr
        if a == 8:
            return self.ier
        if a == 0x10:
            return self.cnt
        if a == 0x14:
            return self.psc
        if a == 0x18:
            return self.arr
        if a == 0x1C:
            return self.rep
        if 0x20 <= a <= 0x2C:
            return self.cfg[(a - 0x20) // 4]
        if 0x30 <= a <= 0x3C:
            return self.ccr[(a - 0x30) // 4]
        if a == 0x40:
            return sum(self.fin[n] << n | self.ref[n] << (n + 4) for n in range(4))
        return 0

    def pins(self):
        return sum(((self.ref[n] ^ ((self.cfg[n] >> 1) & 1)) & 1) << n
                   for n in range(4) if self.cfg[n] & 1 and not self.cfg[n] & 4)

    def edge(self, sel, enable, write, addr, data, cap):
        a = addr & 0xFC
        wr = bool(sel and enable and write)
        rd = bool(sel and enable and not write)
        ctrl = self.ctrl
        en = ctrl & 1
        direction = (ctrl >> 1) & 1
        cms = (ctrl >> 2) & 3
        opm = (ctrl >> 4) & 1
        arpe = (ctrl >> 5) & 1
        udis = (ctrl >> 6) & 1
        urs = (ctrl >> 7) & 1
        tick = bool(en and self.pcount == self.pactive)
        ug = bool(wr and a == 0x0C and data & 0x100)
        channel_event = (data & 15) if wr and a == 0x0C else 0
        wrap = bool(tick and ((not direction and self.cnt == self.aactive) or
                              (direction and self.cnt == 0)))
        update = bool(not udis and (ug or (wrap and self.rcount == 0)))
        old_cnt = self.cnt
        old_sr = self.sr
        old_ccr = self.ccr[:]
        old_arr = self.arr
        old_psc = self.psc
        old_rep = self.rep
        next_dir = direction
        next_cnt = old_cnt
        reload_value = old_arr if update else self.aactive
        if tick:
            if not direction:
                if wrap:
                    if cms:
                        next_cnt = (old_cnt - 1) & MASK32 if self.aactive else 0
                        next_dir = 1
                    else:
                        next_cnt = 0
                else:
                    next_cnt = (old_cnt + 1) & MASK32
            elif wrap:
                if cms:
                    next_cnt = 1 if self.aactive else 0
                    next_dir = 0
                else:
                    next_cnt = reload_value
            else:
                next_cnt = (old_cnt - 1) & MASK32
        if wr and a == 0x10:
            next_cnt = data & MASK32
        if ug:
            next_cnt = reload_value if not cms and direction else 0
        self.cnt = next_cnt
        if ug:
            self.pcount = 0
        elif en:
            self.pcount = 0 if tick else (self.pcount + 1) & 0xFFFF
        if ug:
            self.rcount = old_rep
        elif wrap:
            self.rcount = old_rep if self.rcount == 0 else self.rcount - 1
        if update:
            self.pactive = old_psc
            self.aactive = old_arr
        if wr and a == 0x18 and not arpe:
            self.aactive = data & MASK32
        if wr and a == 0:
            self.ctrl = (data & 0xFD) | ((data & 2) if not cms else (next_dir << 1))
        else:
            self.ctrl = (ctrl & 0xFD) | (next_dir << 1)
        if update and opm:
            self.ctrl &= 0xFE
        if wr and a == 8:
            self.ier = data & 0x1FF
        if wr and a == 0x14:
            self.psc = data & 0xFFFF
        if wr and a == 0x18:
            self.arr = data & MASK32
        if wr and a == 0x1C:
            self.rep = data & 0xFF
        # A wrap qualifies using the repetition count before the edge.
        sets = 0
        if update and ((wrap and self.old_rcount == 0) or (ug and not urs)):
            sets |= 0x100
        for n in range(4):
            cfg = self.cfg[n]
            cce = cfg & 1
            ccp = (cfg >> 1) & 1
            ccs = (cfg >> 2) & 1
            pe = (cfg >> 3) & 1
            ocm = (cfg >> 4) & 7
            both = (cfg >> 7) & 1
            icpsc = (cfg >> 8) & 3
            icf = (cfg >> 12) & 15
            ein = self.fin[n] ^ ccp
            active_edge = (ein != self.eprev[n]) if both else (ein and not self.eprev[n])
            hardware = bool(cce and ccs and active_edge and
                            (self.div[n] & ((1 << icpsc) - 1)) == (1 << icpsc) - 1)
            capture = bool(ccs and (hardware or (channel_event & (1 << n))))
            match = bool(tick and not ccs and old_cnt == self.active[n])
            if capture or (not ccs and channel_event & (1 << n)):
                sets |= 1 << n
            if capture and old_sr & (1 << n):
                sets |= 1 << (n + 4)
            if match and (cms in (0, 3) or (cms == 1 and direction) or (cms == 2 and not direction)):
                sets |= 1 << n
            if not ccs:
                if ocm == 1 and match:
                    self.ref[n] = 1
                elif ocm == 2 and match:
                    self.ref[n] = 0
                elif ocm == 3 and match:
                    self.ref[n] ^= 1
                elif ocm == 4:
                    self.ref[n] = 0
                elif ocm == 5:
                    self.ref[n] = 1
                elif ocm == 6:
                    self.ref[n] = int(old_cnt < self.active[n])
                elif ocm == 7:
                    self.ref[n] = int(old_cnt >= self.active[n])
            if update:
                self.active[n] = old_ccr[n]
            if wr and a == 0x30 + 4 * n and not ccs:
                self.ccr[n] = data & MASK32
                if not pe:
                    self.active[n] = data & MASK32
            if capture:
                self.ccr[n] = old_cnt
            if rd and a == 0x30 + 4 * n and ccs:
                self.sr &= ~(1 << n)
            if not cce or not ccs:
                self.div[n] = 0
            elif active_edge:
                self.div[n] = (self.div[n] + 1) & 7
            self.eprev[n] = ein
            if self.s2[n] == self.fin[n]:
                self.fcount[n] = 0
            elif self.fcount[n] == icf:
                self.fin[n] = self.s2[n]
                self.fcount[n] = 0
            else:
                self.fcount[n] = (self.fcount[n] + 1) & 15
            self.s2[n] = self.s1[n]
            self.s1[n] = (cap >> n) & 1
            if wr and a == 0x20 + 4 * n:
                self.cfg[n] = data & 0xF3FF
        self.irq = int(bool(old_sr & self.old_ier))
        if wr and a == 4:
            self.sr &= ~(data & 0x1FF)
        self.sr |= sets


class Bench:
    def init(self, dut):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.cap = 0
        self.cycles = 0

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
        self.cap = 0
        self.m.reset()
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
        m = self.m
        assert int(d.PREADY.value) == 1, (self.cycles, "PREADY")
        assert int(d.PRDATA.value) == m.read(addr), (self.cycles, "PRDATA", hex(addr), hex(int(d.PRDATA.value)), hex(m.read(addr)))
        assert int(d.pwm_o.value) == m.pins(), (self.cycles, "pwm", int(d.pwm_o.value), m.pins())
        assert int(d.IRQ.value) == m.irq, (self.cycles, "IRQ", int(d.IRQ.value), m.irq)

    async def cycle(self, addr=0, data=0, sel=0, enable=0, write=0):
        d = self.dut
        d.PCLK.value = 0
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PADDR.value = addr
        d.PWDATA.value = data & MASK32
        d.cap_i.value = self.cap
        await Timer(5, unit="ns")
        self.check(addr)
        self.m.old_rcount = self.m.rcount
        self.m.old_ier = self.m.ier
        self.m.edge(sel, enable, write, addr, data, self.cap)
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        self.cycles += 1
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
        for addr in range(0, 0x50, 4):
            await self.cycle(addr)


@cocotb.test()
async def local_spec_regression(dut):
    b = Bench()
    b.init(dut)
    await b.reset()
    await b.scan()
    # Bus qualification, masking, address aliases, read-only and unmapped writes.
    for addr, value in [(8, 0xFFFFFFFF), (0x14, 0xABCDEF12), (0x1C, 0x123456A5),
                        (0x20, 0xFFFFFFFF), (0x24, 0xA5A55A5A), (0x40, 0xFFFFFFFF),
                        (0x44, 0xFFFFFFFF), (0x10018, 0x12345678)]:
        await b.cycle(addr, value, 0, 1, 1)
        await b.cycle(addr, value, 1, 0, 1)
        await b.write(addr | 3, value)
        await b.cycle(addr | 0x10000, 0, 0, 0, 1)
    await b.scan()
    await b.reset()
    # Software flags, write-one-clear, interrupt latency and compare-mode reads.
    await b.write(8, 0x1FF)
    await b.write(0x0C, 0x10F)
    await b.read(0x30)
    await b.write(4, 0x105)
    await b.write(4, 0)
    await b.idle(3, 4)
    await b.write(4, 0x1FF)
    # Force/PWM/compare modes, polarity, all channels, and preload transfer.
    for n in range(4):
        await b.write(0x30 + 4 * n, n + 2)
        await b.write(0x20 + 4 * n, 1 | ((n + 4) << 4))
    await b.write(0x10, 2)
    await b.idle(4, 0x40)
    for n in range(4):
        await b.write(0x20 + 4 * n, 3 | (6 << 4) | 8)
        await b.write(0x30 + 4 * n, 8 + n)
    await b.idle(4, 0x40)
    await b.write(0x0C, 0x100)
    await b.idle(4, 0x40)
    # Prescale, up/down/center modes, equality boundaries and repetition.
    for psc in (0, 1, 3):
        for cms in range(4):
            await b.write(0, 0)
            await b.write(0x14, psc)
            await b.write(0x18, 4)
            await b.write(0x1C, 2)
            await b.write(0x0C, 0x100)
            await b.write(4, 0x1FF)
            for n in range(4):
                await b.write(0x20 + 4 * n, 1 | ((n + 1) << 4))
                await b.write(0x30 + 4 * n, n)
            await b.write(0, 1 | (cms << 2))
            await b.idle(90, 0x10)
            await b.scan()
    await b.write(0, 0)
    await b.write(0x18, 3)
    await b.write(0x14, 0)
    await b.write(0x1C, 0)
    await b.write(0x0C, 0x100)
    for ctrl in (3, 7, 0x11, 0x41, 0x81, 0x21):
        await b.write(0, 0)
        await b.write(0x10, 3)
        await b.write(0, ctrl)
        await b.idle(16, 0x10)
        await b.write(0x0C, 0x100)
        await b.scan()
    # Directed same-edge priorities at a wrap and compare match.
    await b.reset()
    await b.write(0x18, 3)
    await b.write(0x10, 2)
    await b.write(0, 1)
    await b.write(4, 0x100)
    await b.cycle(4)
    await b.write(0, 0)
    await b.write(0x10, 1)
    await b.write(0, 3)
    await b.write(0x18, 7)
    await b.cycle(0x10)
    await b.write(0, 0)
    await b.write(0x18, 3)
    await b.write(0x10, 2)
    await b.write(0, 0x11)
    await b.write(0, 0x11)
    await b.cycle(0)
    await b.write(0, 0)
    await b.write(0x30, 3)
    await b.write(0x10, 2)
    await b.write(0, 1)
    await b.write(4, 1)
    await b.cycle(4)
    # Input synchronizer, filter, both polarities, dividers, software capture,
    # overcapture, read clearing, and read/set coincidence.
    await b.reset()
    for n in range(4):
        await b.write(0x20 + 4 * n, 5 | 0x80 | (n << 8) | (n << 12))
    await b.write(8, 0x1FF)
    await b.write(0x10, 0x13579BDF)
    for step in range(24):
        b.cap = 15 if step % 2 == 0 else 0
        await b.idle(9, 0x40)
        await b.cycle(4)
    for n in range(4):
        await b.write(0x0C, 1 << n)
        await b.write(0x0C, 1 << n)
        await b.cycle(0x30 + 4 * n, 0, 1, 0, 0)
        await b.read(0x30 + 4 * n)
        await b.write(0x30 + 4 * n, 0xDEADBEEF)
    await b.scan()
    # Seeded mixed traffic probes priorities and timing while keeping runtime bounded.
    rng = Random(12345)
    addresses = [0, 4, 8, 0x0C, 0x10, 0x14, 0x18, 0x1C,
                 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C]
    values = [0, 1, 2, 3, 4, 7, 15, 0x55, 0xAA, 0x100, 0x1FF, 0xFFFFFFFF]
    for step in range(600):
        if step % 9 == 0:
            b.cap = rng.randrange(16)
        a = addresses[rng.randrange(len(addresses))]
        if step % 5 == 0:
            await b.read(a | rng.randrange(4))
        elif step % 5 < 3:
            await b.write(a, values[rng.randrange(len(values))])
        else:
            await b.cycle(a, rng.randrange(0x10000), rng.randrange(2), 0, 1)
    await b.scan()
