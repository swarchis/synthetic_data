import copy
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


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.cap_i.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PREADY.value) == 1
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    for _ in range(2):
        dut.PCLK.value = 1
        await Timer(5, unit="ns")
        dut.PCLK.value = 0
        await Timer(5, unit="ns")
    dut.PRESETn.value = 1
    await Timer(1, unit="ns")


async def edge(dut, addr=0, data=0, sel=0, enable=0, write=0, cap=0):
    dut.PCLK.value = 0
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.cap_i.value = cap
    await Timer(5, unit="ns")
    assert int(dut.PREADY.value) == 1
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def wr(dut, addr, data):
    return await edge(dut, addr, data, 1, 1, 1)


async def rd(dut, addr):
    return await edge(dut, addr, 0, 1, 1, 0)


class BaseModel:
    def __init__(self):
        self.ctrl = 0
        self.stat = 0
        self.ien = 0
        self.cnt = 0
        self.psc = 0
        self.arr = 0xFFFFFFFF
        self.rcr = 0
        self.brk = 0
        self.ccmr = [0, 0, 0, 0]
        self.ccr = [0, 0, 0, 0]
        self.psca = 0
        self.pcnt = 0
        self.arra = 0xFFFFFFFF
        self.rcnt = 0
        self.ccra = [0, 0, 0, 0]
        self.ocma = [0, 0, 0, 0]
        self.pola = [0, 0, 0, 0]
        self.ref = [0, 0, 0, 0]
        self.dtc = [0, 0, 0, 0]
        self.ofc = 0
        self.pwm = 0
        self.irq = 0

    def read(self, a):
        if a == 0x00:
            return self.ctrl
        if a == 0x04:
            return self.stat
        if a == 0x08:
            return self.ien
        if a == 0x0C:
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
            return sum(self.ref[n] << (4 + n) for n in range(4))
        if a == 0x2C:
            return self.brk
        if 0x30 <= a <= 0x3C:
            return self.ccmr[(a - 0x30) // 4]
        if 0x40 <= a <= 0x4C:
            return self.ccr[(a - 0x40) // 4]
        return 0

    def edge(self, addr, data, sel, enable, write):
        a = addr & 0xFFC
        read_data = self.read(a)
        w = bool(sel and enable and write)
        wc = w and a == 0x00
        we = w and a == 0x10
        ev = data if we else 0

        oldctrl = self.ctrl
        oldstat = self.stat
        oldien = self.ien
        oldbrk = self.brk
        cms = (oldctrl >> 3) & 3
        direction = (oldctrl >> 2) & 1
        cen = oldctrl & 1
        arpe = (oldctrl >> 5) & 1
        tick = bool(cen and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arra)
        underflow = bool(tick and direction and self.cnt == 0)
        boundary = overflow or underflow
        move = direction ^ int(bool(boundary and cms))
        period = bool(boundary and self.rcnt == 0)
        restart = bool(ev & 0x100)
        update = bool((period or restart) and not (oldctrl & 0x40))
        load = bool(update and (not (oldctrl & 0x800) or (oldctrl & 0x1000)))
        rld = self.arr if load and arpe else self.arra
        break_event = bool(ev & 0x400)

        matches = [False] * 4
        refs = [0] * 4
        sets = ev & 0xF
        if ev & 0x200:
            sets |= 0x200
        if break_event:
            sets |= 0x400
        if update and (period or not (oldctrl & 0x80)):
            sets |= 0x100

        for n in range(4):
            cv = self.ccra[n ^ 1] if (self.ccmr[n] & 0x80 and move) else self.ccra[n]
            matches[n] = bool(tick and self.cnt == cv)
            if matches[n] and (cms == 0 or cms == 3 or
                               (cms == 1 and move) or
                               (cms == 2 and not move)):
                sets |= 1 << n
            ref_event = matches[n] or bool(ev & (1 << (12 + n)))
            mode = self.ocma[n]
            value = self.ref[n]
            if mode == 1 and ref_event:
                value = 1
            elif mode == 2 and ref_event:
                value = 0
            elif mode == 3 and ref_event:
                value ^= 1
            elif mode == 4:
                value = 0
            elif mode == 5:
                value = 1
            elif mode in (6, 7):
                pwm_event = True
                if restart:
                    pv = int(bool(cms or not direction))
                elif boundary and cms == 0:
                    pv = 1 - direction
                elif ref_event:
                    pv = move
                else:
                    pwm_event = False
                    pv = 0
                if pwm_event:
                    value = pv if mode == 6 else 1 - pv
            refs[n] = value

        dtg = (oldbrk >> 10) & 15
        moe = (oldbrk >> 3) & 1
        next_pwm = 0
        next_dtc = [0] * 4
        for n in range(4):
            x = (self.ccmr[n] >> 8) & 3
            own = self.ref[n]
            pair = self.ref[n ^ 1]
            out = [own, own & pair, own | pair, 1 - pair][x]
            next_dtc[n] = min(self.dtc[n] + 1, dtg) if out else 0
            if not (self.ccmr[n] & 1):
                pin = 0
            elif not moe and self.ofc < dtg:
                pin = self.pola[n]
            elif not moe:
                pin = (oldbrk >> (4 + n)) & 1
            elif out and self.dtc[n] >= dtg:
                pin = 1 - self.pola[n]
            else:
                pin = self.pola[n]
            next_pwm |= pin << n
        next_ofc = 0 if moe else min(self.ofc + 1, dtg)

        if oldctrl & 0x2000:
            next_irq = int(bool(sets & oldien))
        else:
            next_irq = int(bool(oldstat & oldien))
        clear = data & 0x7FFF if w and a == 0x04 else 0
        self.stat = (oldstat & ~clear) | sets

        if restart:
            self.pcnt = 0
        elif cen:
            self.pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xFFFF
        if restart:
            self.rcnt = self.rcr
        elif boundary:
            self.rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1

        if w and a == 0x14:
            self.cnt = data & 0xFFFFFFFF
        elif restart:
            self.cnt = 0 if cms or not direction else rld
        elif tick:
            if overflow:
                self.cnt = (self.cnt - 1) & 0xFFFFFFFF if cms else 0
            elif underflow:
                self.cnt = 1 if cms else rld
            elif direction:
                self.cnt = (self.cnt - 1) & 0xFFFFFFFF
            else:
                self.cnt = (self.cnt + 1) & 0xFFFFFFFF

        if wc:
            newctrl = data & 0x7FFF
            if cms:
                newctrl = (newctrl & ~4) | (oldctrl & 4)
        else:
            newctrl = oldctrl
            if update:
                newctrl &= ~0x1000
            if restart and cms:
                newctrl &= ~4
            elif boundary and cms:
                newctrl ^= 4
            if update and (oldctrl & 2):
                newctrl &= ~1
        self.ctrl = newctrl

        if load:
            self.psca = self.psc
        if w and a == 0x1C and not arpe:
            self.arra = data & 0xFFFFFFFF
        elif load and arpe:
            self.arra = self.arr

        for n in range(4):
            cwrite = w and a == 0x30 + 4 * n
            rwrite = w and a == 0x40 + 4 * n
            if rwrite and not (self.ccmr[n] & 8):
                self.ccra[n] = data & 0xFFFFFFFF
            elif load and (self.ccmr[n] & 8):
                self.ccra[n] = self.ccr[n]
            if cwrite and not (oldctrl & 0x400):
                self.ocma[n] = (data >> 4) & 7
                self.pola[n] = (data >> 2) & 1
            elif load and (oldctrl & 0x400):
                self.ocma[n] = (self.ccmr[n] >> 4) & 7
                self.pola[n] = (self.ccmr[n] >> 2) & 1
            if cwrite:
                self.ccmr[n] = data & 0x7FFFFF
            if rwrite:
                self.ccr[n] = data & 0xFFFFFFFF

        if break_event:
            next_moe = 0
        elif w and a == 0x2C and not (oldstat & 0x400):
            next_moe = (data >> 3) & 1
        elif update and (oldbrk & 4) and not (oldstat & 0x400):
            next_moe = 1
        else:
            next_moe = moe
        if w and a == 0x2C:
            self.brk = (data & 0x7FFFF7) | (next_moe << 3)
        else:
            self.brk = (oldbrk & ~8) | (next_moe << 3)

        if w and a == 0x08:
            self.ien = data & 0x7FFF
        if w and a == 0x18:
            self.psc = data & 0xFFFF
        if w and a == 0x1C:
            self.arr = data & 0xFFFFFFFF
        if w and a == 0x20:
            self.rcr = data & 0xFF

        self.ref = refs
        self.dtc = next_dtc
        self.ofc = next_ofc
        self.pwm = next_pwm
        self.irq = next_irq
        return read_data, next_pwm, next_irq


@cocotb.test()
async def random_timebase_compare_and_bus(dut):
    await reset(dut)
    rng = Random(73291)
    model = BaseModel()
    addresses = [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44,
                 48, 52, 56, 60, 64, 68, 72, 76, 80, 84, 0x100]
    for cycle in range(14000):
        a = rng.choice(addresses)
        sel = 0
        enable = 0
        write = 0
        data = 0
        if rng.randrange(100) < 55:
            sel, enable, write = 1, 1, 1
            a = rng.choice([0, 0, 4, 8, 16, 16, 20, 24, 28, 32, 44,
                            48, 52, 56, 60, 64, 68, 72, 76])
            if a == 0:
                data = rng.getrandbits(15)
            elif a == 4 or a == 8:
                data = rng.getrandbits(15)
            elif a == 16:
                data = rng.choice([0x100, 0x200, 0x400, rng.getrandbits(16),
                                   1 << rng.randrange(4), 1 << rng.randrange(12, 16)])
            elif a == 20:
                data = rng.choice([0, 1, 2, 3, 7, 15, 0xFFFFFFFF, 0x80000000,
                                   model.arra])
            elif a == 24:
                data = rng.randrange(6)
            elif a == 28:
                data = rng.choice([0, 1, 2, 3, 5, 7, 15, 0xFFFFFFFF])
            elif a == 32:
                data = rng.randrange(4)
            elif a == 44:
                data = (rng.randrange(16) << 10) | (rng.randrange(16) << 4)
                data |= rng.choice([0, 4, 8, 12])
            elif 48 <= a <= 60:
                data = rng.randrange(4) << 8
                data |= rng.randrange(2) << 7
                data |= rng.randrange(8) << 4
                data |= rng.randrange(2) << 3
                data |= rng.randrange(2) << 2
                data |= rng.randrange(2)
            else:
                data = rng.choice([0, 1, 2, 3, 5, 7, 15, 0xFFFFFFFF])
        elif rng.randrange(4) == 0:
            sel = rng.randrange(2)
            enable = rng.randrange(2)
            write = rng.randrange(2)
            if sel and enable and write:
                enable = 0
            data = rng.getrandbits(32)
        addr = a | rng.randrange(4) | (rng.randrange(16) << 12)
        expected, pwm, irq = model.edge(addr, data, sel, enable, write)
        got = await edge(dut, addr, data, sel, enable, write)
        _d = dut_state(dut); _m = model
        _mv = {k: copy.deepcopy(getattr(_m, k)) for k in ['ctrl', 'cnt', 'stat', 'pcnt', 'psca', 'arra', 'rcnt', 'ref', 'ocma', 'pola', 'ccra', 'dtc', 'pwm', 'brk', 'ofc']}
        HIST.append((cycle, hex(addr), hex(data), sel, enable, write, _mv, {k: _d[k] for k in ['ctrl', 'cnt', 'stat', 'pcnt', 'psca', 'arra', 'rcnt', 'ref', 'ocma', 'pola', 'ccra', 'dtc', 'pwm', 'brk', 'ofc']}))
        if len(HIST) > 6: HIST.pop(0)
        if any(_mv[k] != _d[k] for k in _mv) and not FLAG:
            FLAG.append(1); print('FIRSTDIV', [k for k in _mv if _mv[k] != _d[k]])
            [print('H', h) for h in HIST]
        assert got == expected, ("read", cycle, hex(addr), hex(got), hex(expected))
        assert int(dut.pwm_o.value) == pwm, ("pwm", cycle, hex(addr), pwm)
        assert int(dut.IRQ.value) == irq, ("irq", cycle, hex(addr), irq)


@cocotb.test()
async def capture_fifo_and_flags(dut):
    for overwrite in (0, 1):
        await reset(dut)
        for n in range(4):
            await wr(dut, 0x30 + 4 * n, 2 | (overwrite << 20))
        await wr(dut, 0x08, 0x00FF)
        for i in range(4):
            await wr(dut, 0x14, 0x12340000 + i)
            await wr(dut, 0x10, 0xF)
        assert await rd(dut, 0x50) == 0x04040404
        assert (await rd(dut, 0x04) & 0xFF) == 0x0F
        await wr(dut, 0x14, 0xABCDEF12)
        await wr(dut, 0x10, 0xF)
        assert await rd(dut, 0x50) == 0x04040404
        assert (await rd(dut, 0x04) & 0xFF) == 0xFF
        assert int(dut.IRQ.value) == 1

        expected = ([0x12340001, 0x12340002, 0x12340003, 0xABCDEF12]
                    if overwrite else
                    [0x12340000, 0x12340001, 0x12340002, 0x12340003])
        for n in range(4):
            for i in range(4):
                value = await rd(dut, 0x40 + 4 * n)
                assert value == expected[i], (n, i, hex(value), hex(expected[i]))
                flags = await rd(dut, 0x04)
                assert bool(flags & (1 << n)) == (i != 3)
            assert (await rd(dut, 0x50) >> (8 * n)) & 7 == 0
        await wr(dut, 0x04, 0xF0)
        await edge(dut)
        assert (await rd(dut, 0x04) & 0xFF) == 0
        await edge(dut)
        assert int(dut.IRQ.value) == 0

        await wr(dut, 0x40, 0xDEADBEEF)
        assert (await rd(dut, 0x04) & 0x4000) != 0


@cocotb.test()
async def capture_tags_and_restart(dut):
    await reset(dut)
    await wr(dut, 0x1C, 0)
    await wr(dut, 0x00, 1)
    await edge(dut)
    await wr(dut, 0x00, 0)
    await wr(dut, 0x30, 2 | (1 << 22))
    for _ in range(6):
        await edge(dut, cap=1)
    await wr(dut, 0x14, 0x76543210)
    await edge(dut, 0x10, 1, 1, 1, 1, 1)
    caps = await edge(dut, 0x50, cap=1)
    assert (caps & 0x37) == 0x31
    assert await edge(dut, 0x14, cap=1) == 0
    assert await edge(dut, 0x40, 0, 1, 1, 0, 1) == 0x76543210
    assert (await edge(dut, 0x50, cap=1) & 7) == 0


@cocotb.test()
async def input_filter_and_trigger_monitor(dut):
    await reset(dut)
    rng = Random(5164)
    first = [0] * 4
    syn = [0] * 4
    flt = [0] * 4
    fcnt = [0] * 4
    icf = [0] * 4
    fdc = 0
    fdiv = 0
    smc = 0
    pins = 0
    for cycle in range(4500):
        if rng.randrange(7) == 0:
            pins ^= 1 << rng.randrange(4)
        a = 0x24
        data = 0
        sel = enable = write = 0
        choice = rng.randrange(30)
        if choice == 0:
            a = 0
            data = rng.randrange(4) << 8
            sel = enable = write = 1
        elif choice == 1:
            a = 0x28
            data = (rng.randrange(4) << 4) | (rng.randrange(2) << 3)
            sel = enable = write = 1
        elif 2 <= choice <= 5:
            n = choice - 2
            a = 0x30 + 4 * n
            data = rng.randrange(16) << 16
            sel = enable = write = 1

        trgl = flt[(smc >> 4) & 3] ^ ((smc >> 3) & 1)
        expected = sum(flt[n] << n for n in range(4)) | (trgl << 8)
        sample_tick = (fdc & ((1 << fdiv) - 1)) == 0
        next_flt = flt[:]
        next_fcnt = fcnt[:]
        if sample_tick:
            for n in range(4):
                if syn[n] == flt[n]:
                    next_fcnt[n] = 0
                elif fcnt[n] >= icf[n]:
                    next_flt[n] = syn[n]
                    next_fcnt[n] = 0
                else:
                    next_fcnt[n] += 1
        syn = first[:]
        first = [(pins >> n) & 1 for n in range(4)]
        flt = next_flt
        fcnt = next_fcnt
        fdc = (fdc + 1) & 7
        if write:
            if a == 0:
                fdiv = (data >> 8) & 3
            elif a == 0x28:
                smc = data
            else:
                icf[(a - 0x30) // 4] = (data >> 16) & 15
        got = await edge(dut, a, data, sel, enable, write, pins)
        if a == 0x24:
            assert got == expected, (cycle, hex(got), hex(expected))


@cocotb.test()
async def lock_protection(dut):
    for level in (1, 2, 3):
        await reset(dut)
        initial_cc = 0x001234FD
        initial_wdg = 0x00001234
        await wr(dut, 0x30, initial_cc)
        await wr(dut, 0x54, initial_wdg)
        await wr(dut, 0x2C, level << 8)
        await wr(dut, 0x2C, 0x007FFC08)
        assert await rd(dut, 0x2C) == (level << 8) | 8
        assert (await rd(dut, 0x04) & 0x4000) != 0
        await wr(dut, 0x04, 0x4000)
        await wr(dut, 0x54, 0)
        assert (await rd(dut, 0x54) & 0x1FFF) == (initial_wdg & 0x1FFF)
        assert (await rd(dut, 0x04) & 0x4000) != 0
        await wr(dut, 0x04, 0x4000)
        await wr(dut, 0x30, 0)
        protected = 0
        if level >= 2:
            protected |= 1 << 2
        if level >= 3:
            protected |= (1 << 3) | (7 << 4) | (1 << 7) | (3 << 8)
        expected = initial_cc & protected
        assert await rd(dut, 0x30) == expected
        assert bool((await rd(dut, 0x04)) & 0x4000) == bool(expected)


@cocotb.test()
async def watchdog_and_interrupt_modes(dut):
    await reset(dut)
    await wr(dut, 0x08, 0x2000)
    await wr(dut, 0x54, 1 | (3 << 3))
    for _ in range(20):
        await edge(dut)
    assert (await rd(dut, 0x04) & 0x2000) != 0
    await edge(dut)
    assert int(dut.IRQ.value) == 1
    await wr(dut, 0x54, 0)
    await wr(dut, 0x04, 0x2000)
    await edge(dut)
    assert int(dut.IRQ.value) == 0

    await wr(dut, 0x00, 0x2000)
    await wr(dut, 0x08, 0x200)
    await wr(dut, 0x10, 0x200)
    assert int(dut.IRQ.value) == 1
    await edge(dut)
    assert int(dut.IRQ.value) == 0
    assert (await rd(dut, 0x04) & 0x200) != 0
    await wr(dut, 0x10, 0x200)
    assert int(dut.IRQ.value) == 1
    await edge(dut)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def asynchronous_reset_and_apb_qualification(dut):
    await reset(dut)
    await wr(dut, 0xFFFFF009, 0xFFFFFFFF)
    assert await edge(dut, 0x08) == 0x7FFF
    await edge(dut, 0x08, 0, 1, 0, 1)
    assert await edge(dut, 0x08) == 0x7FFF
    await edge(dut, 0x08, 0, 0, 1, 1)
    assert await edge(dut, 0x08) == 0x7FFF
    await wr(dut, 0x14, 0x89ABCDEF)
    assert await edge(dut, 0xABCD1017) == 0x89ABCDEF
    await wr(dut, 0x10, 0x600)
    await wr(dut, 0x2C, 8)

    dut.PCLK.value = 0
    await Timer(2, unit="ns")
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await edge(dut, 0x08, 0x7FFF, 1, 1, 1)
    assert int(dut.PRDATA.value) == 0
    dut.PCLK.value = 0
    await Timer(2, unit="ns")
    dut.PRESETn.value = 1
    assert await edge(dut, 0x08) == 0
    assert await edge(dut, 0x1C) == 0xFFFFFFFF
    assert await edge(dut, 0x14) == 0
