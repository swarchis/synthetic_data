HIST=[]
FLAG=[]

def dut_state(dut):
    ch = [getattr(dut, "u_chan%d" % n) for n in range(4)]
    return dict(
        ctrl=int(dut.u_base.ctrl_q.value), cnt=int(dut.u_base.cnt_q.value), stat=int(dut.u_flags.stat_q.value),
        pcnt=int(dut.u_base.psc_cnt.value), psca=int(dut.u_base.psc_act.value), arra=int(dut.u_base.arr_act.value), rcnt=int(dut.u_base.rep.value),
        brk=int(dut.brk_q.value), smc=int(dut.smc_q.value),
        ref=[int(c.oref.value) for c in ch], ocma=[int(c.ocm_act.value) for c in ch], pola=[int(c.pol_act.value) for c in ch],
        ccra=[int(c.ccr_act.value) for c in ch], dtc=[int(c.dt_cnt.value) for c in ch], pwm=int(dut.pwm_o.value), irq=int(dut.IRQ.value), ofc=int(dut.u_prot.off_cnt.value), wdc=int(dut.u_wdg.wdc.value), ocl=[int(c.ocl.value) for c in ch], ccmr=[int(c.ccmr_q.value) for c in ch])
import cocotb
from cocotb.triggers import Timer
from random import Random


class Bus:
    def __init__(self, dut):
        self.dut = dut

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
        await Timer(1, unit="ns")

    async def cycle(self, addr=0, data=0, sel=0, enable=0, write=0, cap=0):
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
        result = int(d.PRDATA.value)
        d.PCLK.value = 0
        return result

    async def write(self, addr, data):
        await self.cycle(addr, data, 1, 1, 1)

    async def read(self, addr):
        return await self.cycle(addr, 0, 1, 1, 0)


class CompareModel:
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
        self.smc = 0
        self.brk = 0
        self.ccmr = [0] * 4
        self.ccr = [0] * 4
        self.ccra = [0] * 4
        self.ocma = [0] * 4
        self.pola = [0] * 4
        self.ref = [0] * 4
        self.dtc = [0] * 4
        self.ofc = 0
        self.pwm = 0
        self.irq = 0

    def read_value(self, addr):
        a = addr & 0xFFC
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
                return (self.cnt & 0x7FFFFFFF) | ((self.stat & 0x100) << 23)
            return self.cnt
        if a == 0x18:
            return self.psc
        if a == 0x1C:
            return self.arr
        if a == 0x20:
            return self.rcr
        if a == 0x24:
            return sum(self.ref[n] << (n + 4) for n in range(4))
        if a == 0x28:
            return self.smc
        if a == 0x2C:
            return self.brk
        if 0x30 <= a <= 0x3C:
            return self.ccmr[(a - 0x30) // 4]
        if 0x40 <= a <= 0x4C:
            return self.ccr[(a - 0x40) // 4]
        return 0

    def advance(self, addr, data, sel, enable, write):
        a = addr & 0xFFC
        wr = bool(sel and enable and write)
        old_ctrl = self.ctrl
        cen = old_ctrl & 1
        opm = (old_ctrl >> 1) & 1
        direction = (old_ctrl >> 2) & 1
        cms = (old_ctrl >> 3) & 3
        arpe = (old_ctrl >> 5) & 1
        udis = (old_ctrl >> 6) & 1
        urs = (old_ctrl >> 7) & 1
        ocpe = (old_ctrl >> 10) & 1
        ldm = (old_ctrl >> 11) & 1
        ldok = (old_ctrl >> 12) & 1
        irqm = (old_ctrl >> 13) & 1
        sms = self.smc & 7

        evt = data if wr and a == 0x10 else 0
        trigger = bool(evt & 0x200)
        sw_update = bool(evt & 0x100)
        brk_event = bool(evt & 0x400)
        clock_event = sms in (0, 1, 3, 4) or (sms == 5 and trigger)
        tick = bool(cen and clock_event and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arra)
        underflow = bool(tick and direction and self.cnt == 0)
        end = overflow or underflow
        move = direction ^ int(bool(end and cms))
        period_end = bool(end and self.rcnt == 0)
        restart = bool(sw_update or (trigger and sms in (1, 4)))
        update = bool((period_end or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        rld = self.arr if load and arpe else self.arra

        matches = []
        refs = []
        setbits = 0
        for n in range(4):
            paired = n ^ 1
            cv = self.ccra[paired] if (self.ccmr[n] & 0x80 and move) else self.ccra[n]
            match = bool(tick and self.cnt == cv)
            matches.append(match)
            if match and (cms in (0, 3) or (cms == 1 and move) or (cms == 2 and not move)):
                setbits |= 1 << n
            if evt & (1 << n):
                setbits |= 1 << n
            forced = bool(evt & (1 << (12 + n)))
            reference_event = match or forced
            mode = self.ocma[n]
            ref = self.ref[n]
            if mode == 1 and reference_event:
                ref = 1
            elif mode == 2 and reference_event:
                ref = 0
            elif mode == 3 and reference_event:
                ref ^= 1
            elif mode == 4:
                ref = 0
            elif mode == 5:
                ref = 1
            elif mode in (6, 7):
                pv = None
                if restart:
                    pv = int(bool(cms or not direction))
                elif end and not cms:
                    pv = 1 - direction
                elif reference_event:
                    pv = move
                if pv is not None:
                    ref = pv if mode == 6 else 1 - pv
            refs.append(ref)

        if update and (period_end or not urs):
            setbits |= 0x100
        if trigger:
            setbits |= 0x200
        if brk_event:
            setbits |= 0x400

        if irqm:
            new_irq = int(bool(setbits & self.ien))
        else:
            new_irq = int(bool(self.stat & self.ien))

        dtg = (self.brk >> 10) & 15
        moe = (self.brk >> 3) & 1
        new_pwm = 0
        new_dtc = []
        for n in range(4):
            m = n ^ 1
            ocx = (self.ccmr[n] >> 8) & 3
            if ocx == 0:
                out = self.ref[n]
            elif ocx == 1:
                out = self.ref[n] & self.ref[m]
            elif ocx == 2:
                out = self.ref[n] | self.ref[m]
            else:
                out = 1 - self.ref[m]
            if not out:
                new_dtc.append(0)
            elif self.dtc[n] < dtg:
                new_dtc.append(self.dtc[n] + 1)
            else:
                new_dtc.append(self.dtc[n])
            if not (self.ccmr[n] & 1):
                pin = 0
            elif not moe and self.ofc < dtg:
                pin = self.pola[n]
            elif not moe:
                pin = (self.brk >> (4 + n)) & 1
            elif out and self.dtc[n] >= dtg:
                pin = 1 - self.pola[n]
            else:
                pin = self.pola[n]
            new_pwm |= pin << n
        new_ofc = 0 if moe else min(dtg, self.ofc + 1)

        old_stat = self.stat
        if wr and a == 4:
            self.stat &= ~(data & 0x7FFF)
        self.stat |= setbits

        if restart:
            self.pcnt = 0
        elif cen and clock_event:
            self.pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xFFFF

        if restart:
            self.rcnt = self.rcr
        elif end:
            self.rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1

        if wr and a == 0x14:
            self.cnt = data
        elif restart:
            self.cnt = 0 if cms or not direction else rld
        elif tick:
            if not direction:
                if overflow:
                    self.cnt = ((self.cnt - 1) & 0xFFFFFFFF) if cms else 0
                else:
                    self.cnt = (self.cnt + 1) & 0xFFFFFFFF
            else:
                if underflow:
                    self.cnt = 1 if cms else rld
                else:
                    self.cnt = (self.cnt - 1) & 0xFFFFFFFF

        new_dir = direction
        if wr and a == 0 and cms == 0:
            new_dir = (data >> 2) & 1
        elif restart and cms:
            new_dir = 0
        elif end and cms:
            new_dir ^= 1

        if wr and a == 0:
            self.ctrl = (data & 0x7FFB) | (new_dir << 2)
        else:
            self.ctrl = (self.ctrl & ~4) | (new_dir << 2)
            if trigger and sms in (3, 4):
                self.ctrl |= 1
            elif update and opm:
                self.ctrl &= ~1
            if update:
                self.ctrl &= ~0x1000

        if load:
            self.psca = self.psc
        if wr and a == 0x1C and not arpe:
            self.arra = data
        elif load and arpe:
            self.arra = self.arr

        for n in range(4):
            caddr = 0x30 + 4 * n
            vaddr = 0x40 + 4 * n
            if wr and a == vaddr and not (self.ccmr[n] & 8):
                self.ccra[n] = data
            elif load and (self.ccmr[n] & 8):
                self.ccra[n] = self.ccr[n]
            if wr and a == caddr and not ocpe:
                self.ocma[n] = (data >> 4) & 7
                self.pola[n] = (data >> 2) & 1
            elif load and ocpe:
                self.ocma[n] = (self.ccmr[n] >> 4) & 7
                self.pola[n] = (self.ccmr[n] >> 2) & 1

        if wr and a == 8:
            self.ien = data & 0x7FFF
        if wr and a == 0x18:
            self.psc = data & 0xFFFF
        if wr and a == 0x1C:
            self.arr = data
        if wr and a == 0x20:
            self.rcr = data & 0xFF
        if wr and a == 0x28:
            self.smc = data & 0x7FF
        if wr and 0x30 <= a <= 0x3C:
            self.ccmr[(a - 0x30) // 4] = data & 0x7FFFFF
        if wr and 0x40 <= a <= 0x4C:
            self.ccr[(a - 0x40) // 4] = data

        if brk_event:
            self.brk &= ~8
        elif wr and a == 0x2C:
            # The randomized BRK writes do not set LOCK or automatic enable.
            self.brk = (data & 0x7FFFF7) | (self.brk & 8)
            if not (old_stat & 0x400):
                self.brk = (self.brk & ~8) | (data & 8)

        self.ref = refs
        self.dtc = new_dtc
        self.ofc = new_ofc
        self.pwm = new_pwm
        self.irq = new_irq


@cocotb.test()
async def randomized_timebase_and_compare(dut):
    bus = Bus(dut)
    await bus.reset()
    model = CompareModel()
    rng = Random(981723)
    addresses = [
        0, 4, 8, 12, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24,
        0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C,
        0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0xFFC
    ]

    for cycle in range(9000):
        addr = rng.choice(addresses)
        addr |= rng.randrange(4)
        if rng.randrange(5) == 0:
            addr |= rng.randrange(1, 256) << 12
        a = addr & 0xFFC
        sel = rng.randrange(4) != 0
        enable = rng.randrange(5) != 0
        write = rng.randrange(2)
        data = rng.getrandbits(32)

        if a == 0:
            data = rng.getrandbits(15)
            # FDIV has no effect on these tests; input and watchdog are idle.
        elif a == 0x10:
            data = rng.choice([0, 1, 2, 4, 8, 15, 0x100, 0x200,
                               0x400, 0x1000, 0x2000, 0x4000, 0x8000,
                               0xF10F, 0x300])
        elif a == 0x14:
            data = rng.choice([0, 1, 2, 3, 4, 7, 0xFFFFFFFF, 0x80000000])
        elif a == 0x18:
            data = rng.choice([0, 0, 1, 2, 3, 5])
        elif a == 0x1C:
            data = rng.choice([0, 1, 2, 3, 4, 7, 15, 0xFFFFFFFF])
        elif a == 0x20:
            data = rng.randrange(4)
        elif a == 0x28:
            data = rng.choice([0, 1, 2, 3, 4, 5])
        elif a == 0x2C:
            data = (rng.randrange(16) << 4) | (rng.randrange(5) << 10)
            data |= rng.randrange(2) << 3
        elif 0x30 <= a <= 0x3C:
            # Compare mode only, with all output combination modes exercised.
            data = rng.randrange(2) | (rng.randrange(2) << 2)
            data |= rng.randrange(2) << 3
            data |= rng.randrange(8) << 4
            data |= rng.randrange(2) << 7
            data |= rng.randrange(4) << 8
        elif 0x40 <= a <= 0x4C:
            data = rng.choice([0, 1, 2, 3, 4, 7, 15, 0xFFFFFFFF])
        elif a == 0x54:
            # Keep the watchdog disabled.
            data = 0

        expected_read = model.read_value(addr)
        model.advance(addr, data, sel, enable, write)
        got = await bus.cycle(addr, data, sel, enable, write)
        _d = dut_state(dut); _m = model
        _mv = {k: getattr(_m, k) for k in ['ctrl', 'cnt', 'stat', 'pcnt', 'psca', 'arra', 'rcnt', 'ref', 'ocma', 'pola', 'ccra', 'dtc', 'pwm', 'brk', 'ofc']}
        HIST.append((cycle, hex(addr), hex(data), sel, enable, write, _mv, {k: _d[k] for k in ['ctrl', 'cnt', 'stat', 'pcnt', 'psca', 'arra', 'rcnt', 'ref', 'ocma', 'pola', 'ccra', 'dtc', 'pwm', 'brk', 'ofc']}))
        if len(HIST) > 6: HIST.pop(0)
        if any(_mv[k] != _d[k] for k in _mv) and not FLAG:
            FLAG.append(1); print('FIRSTDIV', [k for k in _mv if _mv[k] != _d[k]])
            [print('H', h) for h in HIST]
        assert got == expected_read, (
            "cycle %d addr %08x read %08x expected %08x"
            % (cycle, addr, got, expected_read)
        )
        assert int(dut.pwm_o.value) == model.pwm, "PWM cycle %d" % cycle
        assert int(dut.IRQ.value) == model.irq, "IRQ cycle %d" % cycle


@cocotb.test()
async def capture_fifo_and_flags(dut):
    bus = Bus(dut)
    await bus.reset()

    for n in range(4):
        ccmr = 0x30 + 4 * n
        ccr = 0x40 + 4 * n
        bit = 1 << n
        await bus.write(4, 0x7FFF)
        await bus.write(ccmr, 2)

        values = [0x10203000 + 0x100 * n + i for i in range(5)]
        for i in range(4):
            await bus.write(0x14, values[i])
            await bus.write(0x10, bit)
            caps = await bus.read(0x50)
            assert ((caps >> (8 * n)) & 7) == i + 1
        await bus.write(0x14, values[4])
        await bus.write(0x10, bit)
        assert ((await bus.read(0x50)) >> (8 * n)) & 7 == 4
        stat = await bus.read(4)
        assert stat & bit
        assert stat & (bit << 4)

        for i in range(4):
            assert await bus.read(ccr) == values[i]
            assert ((await bus.read(0x50)) >> (8 * n)) & 7 == 3 - i
            stat = await bus.read(4)
            assert bool(stat & bit) == (i != 3)

        # Empty reads do not pop. A write in capture mode raises PEF.
        await bus.read(ccr)
        await bus.write(ccr, 0xDEADBEEF)
        assert (await bus.read(4)) & 0x4000

        # Reset pointers by returning to compare mode, then test overwrite.
        await bus.write(ccmr, 0)
        await bus.write(ccmr, 2 | (1 << 20))
        await bus.write(4, 0x7FFF)
        for value in values:
            await bus.write(0x14, value)
            await bus.write(0x10, bit)
        assert ((await bus.read(0x50)) >> (8 * n)) & 7 == 4
        assert (await bus.read(4)) & (bit << 4)
        for value in values[1:]:
            assert await bus.read(ccr) == value
        await bus.write(ccmr, 0)


@cocotb.test()
async def input_filter_and_registered_read(dut):
    bus = Bus(dut)
    await bus.reset()
    rng = Random(407)
    first = [0] * 4
    syn = [0] * 4
    flt = [0] * 4
    count = [0] * 4
    icf = [0] * 4
    fdc = 0
    fdiv = 0
    pins = 0

    for cycle in range(2200):
        if cycle % 11 == 0:
            pins = rng.randrange(16)
        addr = 0x24 | rng.randrange(4)
        data = 0
        sel = 0
        enable = 0
        write = 0
        new_fdiv = None
        new_icf = None
        if cycle % 97 == 0:
            addr = 0
            data = rng.randrange(4) << 8
            sel = enable = write = 1
            new_fdiv = (data >> 8) & 3
        elif cycle % 71 == 0:
            n = rng.randrange(4)
            addr = 0x30 + 4 * n
            data = rng.randrange(16) << 16
            sel = enable = write = 1
            new_icf = (n, (data >> 16) & 15)

        if (addr & 0xFFC) == 0x24:
            expected = sum(flt[n] << n for n in range(4))
            expected |= flt[0] << 8
        elif (addr & 0xFFC) == 0:
            expected = fdiv << 8
        else:
            n = ((addr & 0xFFC) - 0x30) // 4
            expected = icf[n] << 16

        sample_tick = (fdc & ((1 << fdiv) - 1)) == 0
        new_flt = list(flt)
        new_count = list(count)
        if sample_tick:
            for n in range(4):
                if syn[n] == flt[n]:
                    new_count[n] = 0
                elif count[n] >= icf[n]:
                    new_flt[n] = syn[n]
                    new_count[n] = 0
                else:
                    new_count[n] = count[n] + 1
        new_syn = list(first)
        new_first = [(pins >> n) & 1 for n in range(4)]

        got = await bus.cycle(addr, data, sel, enable, write, pins)
        assert got == expected, "filter cycle %d: %x != %x" % (cycle, got, expected)
        first, syn, flt, count = new_first, new_syn, new_flt, new_count
        fdc = (fdc + 1) & 7
        if new_fdiv is not None:
            fdiv = new_fdiv
        if new_icf is not None:
            icf[new_icf[0]] = new_icf[1]


@cocotb.test()
async def lock_levels(dut):
    bus = Bus(dut)
    for level in (1, 2, 3):
        await bus.reset()
        initial_channel = 0x15555
        initial_wdg = 0x1234 & 0x1FFE
        await bus.write(0x30, initial_channel)
        await bus.write(0x54, initial_wdg)
        initial_brk = (level << 8) | (3 << 10) | (5 << 4) | 8
        await bus.write(0x2C, initial_brk)
        assert await bus.read(0x2C) == initial_brk

        await bus.write(4, 0x7FFF)
        await bus.write(0x2C, 0)
        assert await bus.read(0x2C) == (initial_brk & ~8)
        assert (await bus.read(4)) & 0x4000

        await bus.write(4, 0x4000)
        await bus.write(0x54, 0)
        assert (await bus.read(0x54)) & 0x1FFF == initial_wdg
        assert (await bus.read(4)) & 0x4000

        await bus.write(4, 0x4000)
        new_channel = initial_channel ^ 0x3FC
        protected = 0
        if level >= 2:
            protected |= 1 << 2
        if level >= 3:
            protected |= (1 << 3) | (7 << 4) | (1 << 7) | (3 << 8)
        expected = (new_channel & ~protected) | (initial_channel & protected)
        await bus.write(0x30, new_channel)
        assert await bus.read(0x30) == expected
        assert bool((await bus.read(4)) & 0x4000) == bool(protected)


@cocotb.test()
async def watchdog_interrupt_and_reset(dut):
    bus = Bus(dut)
    await bus.reset()
    await bus.write(8, 0x2000)
    await bus.write(0x54, 1)  # WDV=0: timeout on every sample tick.
    await bus.cycle()
    assert (await bus.read(4)) & 0x2000
    assert int(dut.IRQ.value) == 1
    await bus.write(4, 0x2000)
    assert (await bus.read(4)) & 0x2000  # set wins over clear

    await bus.write(0x54, 0)
    await bus.write(4, 0x2000)
    await bus.cycle()
    assert await bus.read(4) == 0
    assert int(dut.IRQ.value) == 0

    # Pulse mode responds to every enabled set event, even if already sticky.
    await bus.write(0, 1 << 13)
    await bus.write(0x54, 1)
    await bus.cycle()
    assert int(dut.IRQ.value) == 1
    await bus.cycle()
    assert int(dut.IRQ.value) == 1
    await bus.write(0x54, 0)
    await bus.cycle()
    assert int(dut.IRQ.value) == 0
    assert (await bus.read(4)) & 0x2000

    # Reset is asynchronous and also resets the registered read data.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await bus.cycle(0x1C, 0x12345678, 1, 1, 1)
    dut.PRESETn.value = 1
    await Timer(1, unit="ns")
    assert await bus.read(0x1C) == 0xFFFFFFFF
    assert await bus.read(4) == 0
