import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut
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
        await Timer(5, unit="ns")
        assert int(d.PREADY.value) == 1
        assert int(d.PRDATA.value) == 0
        assert int(d.pwm_o.value) == 0
        assert int(d.IRQ.value) == 0
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        d.PCLK.value = 0
        await Timer(5, unit="ns")
        d.PRESETn.value = 1
        self.cycles = 0

    async def step(self, addr=0, data=0, sel=0, enable=0, write=0, cap=0):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.cap_i.value = cap
        await Timer(5, unit="ns")
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        result = int(d.PRDATA.value)
        assert int(d.PREADY.value) == 1
        d.PCLK.value = 0
        self.cycles += 1
        return result

    async def wr(self, addr, data):
        return await self.step(addr, data, 1, 1, 1)

    async def rd(self, addr):
        return await self.step(addr, 0, 1, 1, 0)


class TimerModel:
    def __init__(self):
        self.ctrl = 0
        self.stat = 0
        self.ien = 0
        self.cnt = 0
        self.psc = 0
        self.psca = 0
        self.pcnt = 0
        self.arr = 0xFFFFFFFF
        self.arra = 0xFFFFFFFF
        self.rcr = 0
        self.rcnt = 0
        self.brk = 0
        self.ccmr = [0, 0, 0, 0]
        self.ccr = [0, 0, 0, 0]
        self.ccra = [0, 0, 0, 0]
        self.ocm = [0, 0, 0, 0]
        self.pol = [0, 0, 0, 0]
        self.ref = [0, 0, 0, 0]
        self.pwm = 0
        self.irq = 0

    def read(self, addr):
        a = addr & 0xFFC
        if a == 0x00:
            return self.ctrl
        if a == 0x04:
            return self.stat
        if a == 0x08:
            return self.ien
        if a == 0x0C:
            return self.stat & self.ien
        if a == 0x10:
            return 0
        if a == 0x14:
            if self.ctrl & 0x4000:
                return (self.cnt & 0x7FFFFFFF) | ((self.stat & 0x100) << 23)
            return self.cnt
        if a == 0x18:
            return self.psc
        if a == 0x1C:
            return self.arr
        if a == 0x20:
            return self.rcr
        if a == 0x24:
            return sum(self.ref[n] << (4 + n) for n in range(4))
        if a == 0x28:
            return 0
        if a == 0x2C:
            return self.brk
        if 0x30 <= a <= 0x3C:
            return self.ccmr[(a - 0x30) // 4]
        if 0x40 <= a <= 0x4C:
            return self.ccr[(a - 0x40) // 4]
        return 0

    def edge(self, addr, data, sel, enable, write):
        a = addr & 0xFFC
        w = bool(sel and enable and write)
        old_read = self.read(addr)
        c = self.ctrl
        cen = c & 1
        direction = (c >> 2) & 1
        cms = (c >> 3) & 3
        arpe = (c >> 5) & 1
        udis = (c >> 6) & 1
        urs = (c >> 7) & 1
        ocpe = (c >> 10) & 1
        ldm = (c >> 11) & 1
        ldok = (c >> 12) & 1

        evt = data if w and a == 0x10 else 0
        restart = bool(evt & 0x100)
        tick = bool(cen and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arra)
        underflow = bool(tick and direction and self.cnt == 0)
        boundary = overflow or underflow
        move = direction ^ int(bool(boundary and cms))
        period = bool(boundary and self.rcnt == 0)
        update = bool((period or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        rld = self.arr if load and arpe else self.arra

        matches = []
        references = []
        sets = 0
        for n in range(4):
            cv = self.ccra[n ^ 1] if (self.ccmr[n] & 0x80) and move else self.ccra[n]
            match = bool(tick and self.cnt == cv)
            matches.append(match)
            forced = bool(evt & (1 << (12 + n)))
            references.append(match or forced)
            if match and (cms == 0 or cms == 3 or
                          (cms == 1 and move) or (cms == 2 and not move)):
                sets |= 1 << n
            if evt & (1 << n):
                sets |= 1 << n
        if update and (period or not urs):
            sets |= 0x100
        if evt & 0x200:
            sets |= 0x200

        next_pwm = 0
        for n in range(4):
            mode = (self.ccmr[n] >> 8) & 3
            own = self.ref[n]
            pair = self.ref[n ^ 1]
            if mode == 0:
                out = own
            elif mode == 1:
                out = own & pair
            elif mode == 2:
                out = own | pair
            else:
                out = 1 - pair
            if not (self.ccmr[n] & 1):
                bit = 0
            elif not (self.brk & 8):
                bit = 0
            else:
                bit = out ^ self.pol[n]
            next_pwm |= bit << n

        next_ref = list(self.ref)
        for n in range(4):
            mode = self.ocm[n]
            if mode == 1 and references[n]:
                next_ref[n] = 1
            elif mode == 2 and references[n]:
                next_ref[n] = 0
            elif mode == 3 and references[n]:
                next_ref[n] ^= 1
            elif mode == 4:
                next_ref[n] = 0
            elif mode == 5:
                next_ref[n] = 1
            elif mode == 6 or mode == 7:
                pv = None
                if restart:
                    pv = int(bool(cms or not direction))
                elif boundary and cms == 0:
                    pv = 1 - direction
                elif references[n]:
                    pv = move
                if pv is not None:
                    next_ref[n] = pv if mode == 6 else 1 - pv

        if c & 0x2000:
            next_irq = int(bool(sets & self.ien))
        else:
            next_irq = int(bool(self.stat & self.ien))

        if w and a == 0x14:
            next_cnt = data
        elif restart:
            next_cnt = 0 if cms or not direction else rld
        elif tick:
            if overflow:
                next_cnt = 0 if cms == 0 else (self.cnt - 1) & 0xFFFFFFFF
            elif underflow:
                next_cnt = rld if cms == 0 else 1
            elif direction:
                next_cnt = (self.cnt - 1) & 0xFFFFFFFF
            else:
                next_cnt = (self.cnt + 1) & 0xFFFFFFFF
        else:
            next_cnt = self.cnt

        if restart:
            self.pcnt = 0
            self.rcnt = self.rcr
        else:
            if cen:
                self.pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xFFFF
            if boundary:
                self.rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1

        if load:
            self.psca = self.psc
        if w and a == 0x1C and not arpe:
            self.arra = data
        elif load and arpe:
            self.arra = self.arr

        for n in range(4):
            cm = self.ccmr[n]
            cw = w and a == 0x40 + 4 * n
            mw = w and a == 0x30 + 4 * n
            if cw and not (cm & 8):
                self.ccra[n] = data
            elif load and (cm & 8):
                self.ccra[n] = self.ccr[n]
            if mw and not ocpe:
                self.ocm[n] = (data >> 4) & 7
                self.pol[n] = (data >> 2) & 1
            elif load and ocpe:
                self.ocm[n] = (cm >> 4) & 7
                self.pol[n] = (cm >> 2) & 1
            if cw:
                self.ccr[n] = data
            if mw:
                self.ccmr[n] = data & 0x7FFFFF

        if w and a == 0x00:
            new_ctrl = data & 0x7FFB
            if cms == 0:
                new_ctrl |= data & 4
            else:
                new_ctrl |= c & 4
            self.ctrl = new_ctrl
        else:
            new_ctrl = c
            if update:
                new_ctrl &= ~0x1000
                if c & 2:
                    new_ctrl &= ~1
            if restart and cms:
                new_ctrl &= ~4
            elif boundary and cms:
                new_ctrl ^= 4
            self.ctrl = new_ctrl

        if w and a == 0x04:
            self.stat &= ~(data & 0x7FFF)
        self.stat |= sets
        if w and a == 0x08:
            self.ien = data & 0x7FFF
        if w and a == 0x18:
            self.psc = data & 0xFFFF
        if w and a == 0x1C:
            self.arr = data
        if w and a == 0x20:
            self.rcr = data & 0xFF
        if w and a == 0x2C:
            self.brk = data & 8
        self.cnt = next_cnt
        self.ref = next_ref
        self.pwm = next_pwm
        self.irq = next_irq
        return old_read


@cocotb.test()
async def timebase_compare_and_bus(dut):
    b = Bench(dut)
    await b.reset()
    m = TimerModel()
    rng = Random(492851)

    async def run(addr=0, data=0, sel=0, enable=0, write=0):
        expected = m.edge(addr, data, sel, enable, write)
        got = await b.step(addr, data, sel, enable, write)
        if sel and enable and write and (addr & 0xFFC) == 0x54: print("WDGWRITE cycle", b.cycles, hex(addr), hex(data), "wdg_q", hex(int(dut.u_wdg.wdg_q.value)))
        if got != expected: print("MISMATCH", b.cycles, hex(addr), sel, enable, write, hex(got), hex(expected))
        assert got == expected, (
            f"cycle {b.cycles}: PRDATA addr={addr:08x} got={got:08x} expected={expected:08x}"
        )
        assert int(dut.pwm_o.value) == m.pwm, f"cycle {b.cycles}: PWM"
        assert int(dut.IRQ.value) == m.irq, f"cycle {b.cycles}: IRQ"

    async def wr(addr, data):
        await run(addr, data, 1, 1, 1)

    # Exercise preload, repetition, center alignment and output modes before
    # the randomized traffic, including writes coincident with running counts.
    await wr(0x1C, 5)
    await wr(0x18, 2)
    await wr(0x20, 1)
    await wr(0x30, 0x61)
    await wr(0x34, 0x35)
    await wr(0x40, 2)
    await wr(0x44, 4)
    await wr(0x2C, 8)
    await wr(0x08, 0x7FFF)
    await wr(0x10, 0x100)
    await wr(0x00, 1)
    for _ in range(100):
        await run(0x14)
    await wr(0x00, 0x29)
    await wr(0x1C, 3)
    await wr(0x10, 0x100)
    for _ in range(100):
        await run(0x00)

    read_addrs = [
        0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C,
        0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C,
        0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0xFFC,
    ]
    for _ in range(6000):
        choice = rng.randrange(100)
        if choice < 38:
            kind = rng.randrange(12)
            if kind == 0:
                addr = 0x00
                data = rng.randrange(0x8000)
                # Keep the counter running often, with all alignment and
                # preload controls still allowed to change.
                if rng.randrange(4):
                    data |= 1
            elif kind == 1:
                addr, data = 0x14, rng.choice([0, 1, 2, 3, 5, 9, 0xFFFFFFFF, 0x80000000])
            elif kind == 2:
                addr, data = 0x18, rng.randrange(5)
            elif kind == 3:
                addr, data = 0x1C, rng.choice([0, 1, 2, 3, 5, 9, 0xFFFFFFFF])
            elif kind == 4:
                addr, data = 0x20, rng.randrange(4)
            elif kind == 5:
                addr = 0x10
                data = rng.randrange(16) | (rng.randrange(4) << 8) | (rng.randrange(16) << 12)
            elif kind == 6:
                addr, data = 0x04, rng.randrange(0x8000)
            elif kind == 7:
                addr, data = 0x08, rng.randrange(0x10000)
            elif kind == 8:
                addr, data = 0x2C, rng.choice([0, 8])
            elif kind == 9:
                addr = 0x30 + 4 * rng.randrange(4)
                data = rng.randrange(0x400) & 0x3FD
            elif kind == 10:
                addr = 0x40 + 4 * rng.randrange(4)
                data = rng.choice([0, 1, 2, 3, 5, 9, 0xFFFFFFFF])
            else:
                addr, data = rng.choice([0x0C, 0x24, 0x50, 0x54, 0x58]), rng.getrandbits(32)
            alias = addr | rng.randrange(4) | (rng.randrange(16) << 12)
            await wr(alias, data)
        else:
            addr = rng.choice(read_addrs) | rng.randrange(4) | (rng.randrange(16) << 12)
            # PRDATA updates regardless of the APB control phase.
            sel = rng.randrange(2)
            enable = rng.randrange(2)
            await run(addr, rng.getrandbits(32), sel, enable, 0)


@cocotb.test()
async def capture_fifo_and_flags(dut):
    b = Bench(dut)
    await b.reset()

    for n in range(4):
        cm = 0x30 + 4 * n
        cc = 0x40 + 4 * n
        ccf = 1 << n
        ovc = 1 << (4 + n)
        shift = 8 * n

        # Software capture does not require CCE.
        await b.wr(cm, 2)
        await b.wr(0x04, 0x7FFF)
        for value in [11, 22, 33, 44]:
            await b.wr(0x14, value + 100 * n)
            await b.wr(0x10, ccf)
        caps = await b.rd(0x50)
        assert ((caps >> shift) & 0x37) == 4
        assert (await b.rd(0x04)) & ccf

        # A capture into a full non-overwriting FIFO is lost.
        await b.wr(0x14, 99)
        await b.wr(0x10, ccf)
        assert (await b.rd(0x04)) & ovc
        for index, value in enumerate([11, 22, 33, 44]):
            got = await b.rd(cc | 0x12300003)
            assert got == value + 100 * n
            caps = await b.rd(0x50)
            assert ((caps >> shift) & 7) == 3 - index
            flags = await b.rd(0x04)
            if index < 3:
                assert flags & ccf
            else:
                assert not (flags & ccf)

        # Empty reads do not advance the pointer.
        await b.rd(cc)
        await b.rd(cc)
        assert ((await b.rd(0x50)) >> shift) & 7 == 0

        # Full overwrite drops the oldest entry and keeps the FIFO full.
        await b.wr(cm, 2 | (1 << 20))
        await b.wr(0x04, 0x7FFF)
        for value in [101, 102, 103, 104, 105, 106]:
            await b.wr(0x14, value)
            await b.wr(0x10, ccf)
        assert ((await b.rd(0x50)) >> shift) & 7 == 4
        assert (await b.rd(0x04)) & ovc
        for value in [103, 104, 105, 106]:
            assert await b.rd(cc) == value

        # CCR writes in capture mode are rejected and set PEF.
        await b.wr(0x04, 0x7FFF)
        await b.wr(cc, 0xA5A55A5A)
        assert (await b.rd(0x04)) & 0x4000
        assert ((await b.rd(0x50)) >> shift) & 7 == 0
        await b.wr(cm, 0)


@cocotb.test()
async def synchronizer_filter_and_read_pipeline(dut):
    b = Bench(dut)
    await b.reset()
    lengths = [0, 1, 3, 7]
    for n in range(4):
        await b.wr(0x30 + 4 * n, lengths[n] << 16)

    rng = Random(99173)
    first = 0
    syn = 0
    flt = 0
    fcnt = [0, 0, 0, 0]
    fdiv = 0
    pins = 0
    fdc = b.cycles & 7

    for cycle in range(2500):
        if cycle % 47 == 0:
            pins = rng.randrange(16)
        elif rng.randrange(20) == 0:
            pins ^= 1 << rng.randrange(4)

        change_div = cycle % 311 == 150
        new_div = rng.randrange(4) if change_div else fdiv
        if change_div:
            addr = 0
            data = new_div << 8
            sel, enable, write = 1, 1, 1
            expected = fdiv << 8
        else:
            addr = 0x24 | rng.randrange(4) | (rng.randrange(16) << 12)
            data = 0
            sel, enable, write = rng.randrange(2), rng.randrange(2), 0
            expected = flt | ((flt & 1) << 8)

        sample = (fdc & ((1 << fdiv) - 1)) == 0
        next_flt = flt
        if sample:
            for n in range(4):
                s = (syn >> n) & 1
                f = (flt >> n) & 1
                if s == f:
                    fcnt[n] = 0
                elif fcnt[n] >= lengths[n]:
                    if s:
                        next_flt |= 1 << n
                    else:
                        next_flt &= ~(1 << n)
                    fcnt[n] = 0
                else:
                    fcnt[n] += 1

        got = await b.step(addr, data, sel, enable, write, pins)
        assert got == expected, (
            f"cycle {cycle}: got {got:08x}, expected {expected:08x}"
        )
        flt = next_flt
        syn, first = first, pins
        fdc = (fdc + 1) & 7
        fdiv = new_div


@cocotb.test()
async def lock_break_and_interrupt(dut):
    b = Bench(dut)
    await b.reset()

    # Level interrupt is registered from the previous STAT and IEN.
    await b.wr(0x08, 0x400)
    await b.wr(0x2C, 8)
    await b.wr(0x10, 0x400)
    assert int(dut.IRQ.value) == 0
    await b.step()
    assert int(dut.IRQ.value) == 1
    assert (await b.rd(0x2C)) & 8 == 0
    assert (await b.rd(0x04)) & 0x400
    # BIF prevents software from setting MOE.
    await b.wr(0x2C, 8)
    assert (await b.rd(0x2C)) & 8 == 0
    await b.wr(0x04, 0x400)
    await b.step()
    assert int(dut.IRQ.value) == 0
    await b.wr(0x2C, 8)
    assert (await b.rd(0x2C)) & 8

    # Lock level 3 freezes the documented channel fields and safety fields.
    await b.wr(0x30, 0x000001BD)
    await b.wr(0x54, 0x00000122)
    await b.wr(0x2C, 0x00000308)
    await b.wr(0x30, 0x00401003)
    got = await b.rd(0x30)
    protected = 0x3FC
    assert (got & protected) == (0x1BD & protected)
    assert (got & ~protected & 0x7FFFFF) == (0x401003 & ~protected & 0x7FFFFF)
    assert (await b.rd(0x04)) & 0x4000
    await b.wr(0x04, 0x4000)
    await b.wr(0x54, 0)
    assert (await b.rd(0x54)) & 0x1FFF == 0x122
    assert (await b.rd(0x04)) & 0x4000
    await b.wr(0x2C, 0)
    assert (await b.rd(0x2C)) & 0x300 == 0x300

    # Reset is asynchronous and clears both safety lock and registered outputs.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    dut.PRESETn.value = 1
    await b.step()
    assert await b.rd(0x2C) == 0
    assert await b.rd(0x1C) == 0xFFFFFFFF
