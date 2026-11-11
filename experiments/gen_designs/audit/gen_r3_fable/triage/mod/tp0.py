HIST=[]
FLAG=[]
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
    await Timer(5, unit="ns")
    assert int(dut.PREADY.value) == 1
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    dut.PCLK.value = 0
    await Timer(5, unit="ns")
    dut.PRESETn.value = 1
    await Timer(5, unit="ns")


async def cycle(dut, addr=0, data=0, sel=0, enable=0, write=0, cap=0):
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.cap_i.value = cap
    await Timer(2, unit="ns")
    assert int(dut.PREADY.value) == 1
    dut.PCLK.value = 1
    await Timer(3, unit="ns")
    result = (
        int(dut.PRDATA.value),
        int(dut.pwm_o.value),
        int(dut.IRQ.value),
    )
    dut.PCLK.value = 0
    await Timer(3, unit="ns")
    return result


async def wr(dut, addr, data):
    return await cycle(dut, addr, data, 1, 1, 1)


async def rd(dut, addr):
    result = await cycle(dut, addr, 0, 1, 1, 0)
    return result[0]


class BaseModel:
    def setup(self):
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

    def read(self, addr):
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
            value = 0
            for n in range(4):
                value |= self.ref[n] << (n + 4)
            return value
        if a == 0x2C:
            return self.brk
        if 0x30 <= a <= 0x3C:
            return self.ccmr[(a - 0x30) // 4]
        if 0x40 <= a <= 0x4C:
            return self.ccr[(a - 0x40) // 4]
        return 0

    def advance(self, addr, data, sel, enable, write):
        a = addr & 0xFFC
        buswrite = bool(sel and enable and write)
        cw = buswrite and a == 0
        event = data if buswrite and a == 0x10 else 0
        swug = bool(event & 0x100)
        br = bool(event & 0x400)

        cen = self.ctrl & 1
        opm = (self.ctrl >> 1) & 1
        direction = (self.ctrl >> 2) & 1
        cms = (self.ctrl >> 3) & 3
        arpe = (self.ctrl >> 5) & 1
        udis = (self.ctrl >> 6) & 1
        urs = (self.ctrl >> 7) & 1
        ocpe = (self.ctrl >> 10) & 1
        ldm = (self.ctrl >> 11) & 1
        ldok = (self.ctrl >> 12) & 1
        irqm = (self.ctrl >> 13) & 1

        tick = bool(cen and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arra)
        underflow = bool(tick and direction and self.cnt == 0)
        end = overflow or underflow
        move = direction ^ int(bool(end and cms))
        period = bool(end and self.rcnt == 0)
        restart = swug
        update = bool((period or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        rld = self.arr if load and arpe else self.arra

        matches = []
        flags = event & 0xF
        for n in range(4):
            paired = n ^ 1
            cv = self.ccra[paired] if (self.ccmr[n] & 0x80 and move) else self.ccra[n]
            match = bool(tick and self.cnt == cv)
            matches.append(match)
            if match and (cms == 0 or cms == 3 or (cms == 1 and move) or (cms == 2 and not move)):
                flags |= 1 << n
        if update and (period or not urs):
            flags |= 0x100
        if event & 0x200:
            flags |= 0x200
        if br:
            flags |= 0x400

        if irqm:
            new_irq = int(bool(flags & self.ien))
        else:
            new_irq = int(bool(self.stat & self.ien))

        old_moe = (self.brk >> 3) & 1
        dtg = (self.brk >> 10) & 15
        new_pwm = 0
        new_dtc = self.dtc[:]
        for n in range(4):
            c = self.ccmr[n]
            ocx = (c >> 8) & 3
            own = self.ref[n]
            pair = self.ref[n ^ 1]
            if ocx == 0:
                out = own
            elif ocx == 1:
                out = own & pair
            elif ocx == 2:
                out = own | pair
            else:
                out = 1 - pair
            if not out:
                new_dtc[n] = 0
            elif self.dtc[n] < dtg:
                new_dtc[n] += 1

            if not (c & 1):
                pin = 0
            elif not old_moe and self.ofc < dtg:
                pin = self.pola[n]
            elif not old_moe:
                pin = (self.brk >> (4 + n)) & 1
            elif out and self.dtc[n] >= dtg:
                pin = 1 - self.pola[n]
            else:
                pin = self.pola[n]
            new_pwm |= pin << n

        new_ofc = self.ofc
        if old_moe:
            new_ofc = 0
        elif self.ofc < dtg:
            new_ofc += 1

        new_ref = self.ref[:]
        for n in range(4):
            mode = self.ocma[n]
            reference_event = matches[n] or bool(event & (1 << (12 + n)))
            if mode == 1 and reference_event:
                new_ref[n] = 1
            elif mode == 2 and reference_event:
                new_ref[n] = 0
            elif mode == 3 and reference_event:
                new_ref[n] ^= 1
            elif mode == 4:
                new_ref[n] = 0
            elif mode == 5:
                new_ref[n] = 1
            elif mode in (6, 7):
                pv = None
                if restart:
                    pv = int(bool(cms or not direction))
                elif end and not cms:
                    pv = 1 - direction
                elif reference_event:
                    pv = move
                if pv is not None:
                    new_ref[n] = pv if mode == 6 else 1 - pv

        new_cnt = self.cnt
        if buswrite and a == 0x14:
            new_cnt = data
        elif restart:
            new_cnt = rld if not cms and direction else 0
        elif tick:
            if not direction:
                if overflow:
                    new_cnt = (self.cnt - 1) & 0xFFFFFFFF if cms else 0
                else:
                    new_cnt = (self.cnt + 1) & 0xFFFFFFFF
            else:
                if underflow:
                    new_cnt = 1 if cms else rld
                else:
                    new_cnt = (self.cnt - 1) & 0xFFFFFFFF

        new_pcnt = self.pcnt
        if restart:
            new_pcnt = 0
        elif cen:
            new_pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xFFFF

        new_rcnt = self.rcnt
        if restart:
            new_rcnt = self.rcr
        elif end:
            new_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1

        new_dir = direction
        if cw and cms == 0:
            new_dir = (data >> 2) & 1
        elif restart and cms:
            new_dir = 0
        elif end and cms:
            new_dir ^= 1

        new_cen = cen
        if cw:
            new_cen = data & 1
        elif update and opm:
            new_cen = 0

        new_ldok = ldok
        if cw:
            new_ldok = (data >> 12) & 1
        elif update:
            new_ldok = 0

        new_ctrl = self.ctrl
        if cw:
            new_ctrl = data & 0x7FFB
        new_ctrl = (new_ctrl & ~0x1005) | new_cen | (new_dir << 2) | (new_ldok << 12)

        new_stat = self.stat | flags
        if buswrite and a == 4:
            new_stat = (self.stat & ~(data & 0x7FFF)) | flags

        new_brk = self.brk
        if buswrite and a == 0x2C:
            new_brk = data & 0x3CF8
            if self.stat & 0x400:
                new_brk = (new_brk & ~8) | (self.brk & 8)
        if br:
            new_brk &= ~8

        new_ocma = self.ocma[:]
        new_pola = self.pola[:]
        new_ccra = self.ccra[:]
        for n in range(4):
            cwrite = buswrite and a == 0x30 + 4 * n
            vwrite = buswrite and a == 0x40 + 4 * n
            if cwrite and not ocpe:
                new_ocma[n] = (data >> 4) & 7
                new_pola[n] = (data >> 2) & 1
            elif load and ocpe:
                new_ocma[n] = (self.ccmr[n] >> 4) & 7
                new_pola[n] = (self.ccmr[n] >> 2) & 1
            if vwrite and not (self.ccmr[n] & 8):
                new_ccra[n] = data
            elif load and (self.ccmr[n] & 8):
                new_ccra[n] = self.ccr[n]

        if buswrite and a == 0x18:
            self.psc = data & 0xFFFF
        if load:
            self.psca = self.psc
        if buswrite and a == 0x1C:
            if not arpe:
                self.arra = data
            self.arr = data
        elif load and arpe:
            self.arra = self.arr
        if buswrite and a == 0x20:
            self.rcr = data & 0xFF
        if buswrite and a == 8:
            self.ien = data & 0x7FFF
        for n in range(4):
            if buswrite and a == 0x30 + 4 * n:
                self.ccmr[n] = data & 0x7FFFFF
            if buswrite and a == 0x40 + 4 * n:
                self.ccr[n] = data

        self.ctrl = new_ctrl
        self.stat = new_stat
        self.brk = new_brk
        self.cnt = new_cnt
        self.pcnt = new_pcnt
        self.rcnt = new_rcnt
        self.ocma = new_ocma
        self.pola = new_pola
        self.ccra = new_ccra
        self.ref = new_ref
        self.dtc = new_dtc
        self.ofc = new_ofc
        self.pwm = new_pwm
        self.irq = new_irq


@cocotb.test()
async def randomized_timebase_and_outputs(dut):
    await reset(dut)
    rng = Random(489132)
    model = BaseModel()
    model.setup()

    addresses = [
        0, 4, 8, 12, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24,
        0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C,
        0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x100,
    ]

    for i in range(9000):
        sel = 0
        enable = 0
        write = 0
        data = 0
        addr = rng.choice(addresses)

        if rng.randrange(100) < 25:
            sel = 1
            enable = 1
            write = 1
            kind = rng.randrange(12)
            if kind == 0:
                addr = 0
                data = rng.choice([
                    0, 1, 3, 5, 9, 17, 25, 33, 65, 129,
                    0x401, 0x801, 0x1801, 0x2001, 0x4001,
                    0x1839, 0x10AD, 0x203B,
                ])
            elif kind == 1:
                addr = 0x10
                data = rng.choice([0x100, 0x200, 0x400, 0xF, 0xF000, 0x110F, 0])
            elif kind == 2:
                addr = 0x14
                data = rng.choice([0, 1, 2, 3, 5, 9, 0xFFFFFFFF, 0xFFFFFFFE])
            elif kind == 3:
                addr = 0x18
                data = rng.randrange(5)
            elif kind == 4:
                addr = 0x1C
                data = rng.choice([0, 1, 2, 3, 5, 9, 15, 0xFFFFFFFF])
            elif kind == 5:
                addr = 0x20
                data = rng.randrange(4)
            elif kind == 6:
                addr = 0x30 + 4 * rng.randrange(4)
                data = (
                    rng.randrange(2)
                    | (rng.randrange(2) << 2)
                    | (rng.randrange(2) << 3)
                    | (rng.randrange(8) << 4)
                    | (rng.randrange(2) << 7)
                    | (rng.randrange(4) << 8)
                )
            elif kind == 7:
                addr = 0x40 + 4 * rng.randrange(4)
                data = rng.choice([0, 1, 2, 3, 5, 9, 0xFFFFFFFF])
            elif kind == 8:
                addr = 0x2C
                data = (rng.randrange(2) << 3) | (rng.randrange(16) << 4) | (rng.randrange(5) << 10)
            elif kind == 9:
                addr = 4
                data = rng.randrange(0x8000)
            elif kind == 10:
                addr = 8
                data = rng.randrange(0x8000)
            else:
                addr = rng.choice([0x0C, 0x24, 0x50, 0x54, 0x100])
                data = 0
        elif rng.randrange(3) == 0:
            sel = rng.randrange(2)
            enable = rng.randrange(2)
            write = rng.randrange(2)
            data = 0

        addr |= rng.randrange(4)
        if rng.randrange(4) == 0:
            addr |= 0xABCD0000

        expected_read = model.read(addr)
        model.advance(addr, data, sel, enable, write)
        actual = await cycle(dut, addr, data, sel, enable, write)
        _m = model
        HIST.append((i, hex(addr), hex(data), sel, enable, write, 'm', hex(_m.ctrl), _m.cnt, hex(_m.stat), _m.pcnt, _m.psca, _m.arra, _m.rcnt, 'dut', hex(int(dut.u_base.ctrl_q.value)), int(dut.u_base.cnt_q.value), hex(int(dut.u_flags.stat_q.value)), int(dut.u_base.psc_cnt.value), int(dut.u_base.psc_act.value), int(dut.u_base.arr_act.value), int(dut.u_base.rep.value)))
        if len(HIST) > 10: HIST.pop(0)
        if (_m.ctrl, _m.cnt, _m.stat) != (int(dut.u_base.ctrl_q.value), int(dut.u_base.cnt_q.value), int(dut.u_flags.stat_q.value)) and not FLAG:
            FLAG.append(1)
            print("FIRSTDIV")
            for h in HIST: print("H", h)

        assert actual[0] == expected_read, (
            f"cycle {i}, address {addr:#x}: PRDATA {actual[0]:#x}, expected {expected_read:#x}"
        )
        assert actual[1] == model.pwm, (
            f"cycle {i}: PWM {actual[1]:#x}, expected {model.pwm:#x}"
        )
        assert actual[2] == model.irq, (
            f"cycle {i}: IRQ {actual[2]}, expected {model.irq}"
        )


@cocotb.test()
async def capture_fifo_and_flags(dut):
    await reset(dut)

    for n in range(4):
        await wr(dut, 0x30 + 4 * n, 2)

    await wr(dut, 8, 0x7FFF)
    for n in range(4):
        base = 0x1000 + n * 0x100
        for k in range(4):
            await wr(dut, 0x14, base + k)
            await wr(dut, 0x10, 1 << n)
        caps = await rd(dut, 0x50)
        assert ((caps >> (8 * n)) & 7) == 4

        await wr(dut, 0x14, base + 99)
        await wr(dut, 0x10, 1 << n)
        stat = await rd(dut, 4)
        assert stat & (1 << n)
        assert stat & (1 << (4 + n))

        for k in range(4):
            value = await rd(dut, 0x40 + 4 * n)
            assert value == base + k
            caps = await rd(dut, 0x50)
            assert ((caps >> (8 * n)) & 7) == 3 - k
            stat = await rd(dut, 4)
            if k < 3:
                assert stat & (1 << n)
            else:
                assert not (stat & (1 << n))

        await wr(dut, 0x40 + 4 * n, 0xDEADBEEF)
        stat = await rd(dut, 4)
        assert stat & 0x4000
        await wr(dut, 4, 0x7FFF)

        await wr(dut, 0x30 + 4 * n, 2 | (1 << 20))
        for k in range(6):
            await wr(dut, 0x14, base + 0x20 + k)
            await wr(dut, 0x10, 1 << n)
        caps = await rd(dut, 0x50)
        assert ((caps >> (8 * n)) & 7) == 4
        stat = await rd(dut, 4)
        assert stat & (1 << (4 + n))
        for k in range(2, 6):
            assert await rd(dut, 0x40 + 4 * n) == base + 0x20 + k
        await wr(dut, 4, 0x7FFF)

    await wr(dut, 0x30, 0)
    await wr(dut, 0x40, 0xA5C39E17)
    assert await rd(dut, 0x40) == 0xA5C39E17
    await wr(dut, 0x30, 2)
    assert await rd(dut, 0x40) == 0xA5C39E17
    assert (await rd(dut, 0x50) & 7) == 0


@cocotb.test()
async def filter_and_registered_reads(dut):
    await reset(dut)
    rng = Random(67391)
    first = [0, 0, 0, 0]
    syn = [0, 0, 0, 0]
    flt = [0, 0, 0, 0]
    fcnt = [0, 0, 0, 0]
    icf = [0, 0, 0, 0]
    fdc = 0
    fdiv = 0
    smc = 0
    pins = 0

    for i in range(1800):
        if rng.randrange(8) == 0:
            pins = rng.randrange(16)
        sel = 0
        enable = 0
        write = 0
        addr = 0x24
        data = 0
        choice = rng.randrange(35)
        if choice == 0:
            addr = 0
            data = rng.randrange(4) << 8
            sel = enable = write = 1
        elif choice == 1:
            addr = 0x28
            data = (rng.randrange(4) << 4) | (rng.randrange(2) << 3)
            sel = enable = write = 1
        elif choice < 6:
            n = choice - 2
            addr = 0x30 + 4 * n
            data = rng.choice([0, 1, 2, 3, 7, 15]) << 16
            sel = enable = write = 1

        expected = None
        if addr == 0x24:
            levels = sum(flt[n] << n for n in range(4))
            trgl = flt[(smc >> 4) & 3] ^ ((smc >> 3) & 1)
            expected = levels | (trgl << 8)

        sample = (fdc & ((1 << fdiv) - 1)) == 0
        new_flt = flt[:]
        new_fcnt = fcnt[:]
        if sample:
            for n in range(4):
                if syn[n] == flt[n]:
                    new_fcnt[n] = 0
                elif fcnt[n] >= icf[n]:
                    new_flt[n] = syn[n]
                    new_fcnt[n] = 0
                else:
                    new_fcnt[n] += 1

        actual = await cycle(dut, addr, data, sel, enable, write, pins)
        if expected is not None:
            assert actual[0] == expected, (
                f"cycle {i}: MON {actual[0]:#x}, expected {expected:#x}"
            )
        assert actual[1] == 0

        syn = first[:]
        first = [(pins >> n) & 1 for n in range(4)]
        flt = new_flt
        fcnt = new_fcnt
        fdc = (fdc + 1) & 7
        if write:
            if addr == 0:
                fdiv = (data >> 8) & 3
            elif addr == 0x28:
                smc = data
            elif 0x30 <= addr <= 0x3C:
                icf[(addr - 0x30) // 4] = (data >> 16) & 15


@cocotb.test()
async def lock_and_interrupt(dut):
    await reset(dut)

    await wr(dut, 8, 1)
    await wr(dut, 0x10, 1)
    assert (await rd(dut, 4)) & 1
    assert (await rd(dut, 12)) & 1
    result = await cycle(dut)
    assert result[2] == 1
    await wr(dut, 4, 1)
    result = await cycle(dut)
    assert result[2] == 0

    await wr(dut, 0, 0x2000)
    result = await wr(dut, 0x10, 1)
    assert result[2] == 1
    result = await cycle(dut)
    assert result[2] == 0
    assert (await rd(dut, 4)) & 1
    result = await wr(dut, 0x10, 1)
    assert result[2] == 1

    await wr(dut, 0x30, 0x000003FC)
    await wr(dut, 0x54, 0x1FF8)
    await wr(dut, 0x2C, 0x300)
    await wr(dut, 0x30, 0)
    value = await rd(dut, 0x30)
    assert (value & 0x3FC) == 0x3FC
    assert (await rd(dut, 4)) & 0x4000

    await wr(dut, 4, 0x4000)
    await wr(dut, 0x54, 0)
    assert (await rd(dut, 0x54) & 0x1FFF) == 0x1FF8
    assert (await rd(dut, 4)) & 0x4000

    await wr(dut, 4, 0x4000)
    await wr(dut, 0x2C, 0)
    assert ((await rd(dut, 0x2C)) & 0x300) == 0x300
    assert (await rd(dut, 4)) & 0x4000
