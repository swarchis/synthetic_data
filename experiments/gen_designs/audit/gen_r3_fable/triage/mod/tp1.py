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
    dut.PRESETn.value = 1


async def edge(dut, addr=0, data=0, sel=0, enable=0, write=0, cap=0):
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.cap_i.value = cap
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    result = (
        int(dut.PRDATA.value),
        int(dut.pwm_o.value),
        int(dut.IRQ.value),
        int(dut.PREADY.value),
    )
    dut.PCLK.value = 0
    return result


async def wr(dut, addr, data):
    return await edge(dut, addr, data, 1, 1, 1)


async def rd(dut, addr):
    return (await edge(dut, addr, 0, 1, 1, 0))[0]


class CompareModel:
    def __init__(self):
        self.ctrl = 0
        self.stat = 0
        self.ien = 0
        self.cnt = 0
        self.psc = 0
        self.psca = 0
        self.pcnt = 0
        self.arr = 0xffffffff
        self.arra = 0xffffffff
        self.rcr = 0
        self.rcnt = 0
        self.brk = 0
        self.ccmr = [0, 0, 0, 0]
        self.ccr = [0, 0, 0, 0]
        self.ccra = [0, 0, 0, 0]
        self.ocma = [0, 0, 0, 0]
        self.pola = [0, 0, 0, 0]
        self.ref = [0, 0, 0, 0]
        self.pwm = 0
        self.irq = 0

    def read(self, addr):
        a = addr & 0xffc
        if a == 0:
            return self.ctrl
        if a == 4:
            return self.stat
        if a == 8:
            return self.ien
        if a == 12:
            return self.stat & self.ien
        if a == 20:
            if self.ctrl & 0x4000:
                return (self.cnt & 0x7fffffff) | ((self.stat & 0x100) << 23)
            return self.cnt
        if a == 24:
            return self.psc
        if a == 28:
            return self.arr
        if a == 32:
            return self.rcr
        if a == 36:
            return sum(self.ref[n] << (4 + n) for n in range(4))
        if a == 40:
            return 0
        if a == 44:
            return self.brk
        if 48 <= a <= 60:
            return self.ccmr[(a - 48) // 4]
        if 64 <= a <= 76:
            return self.ccr[(a - 64) // 4]
        return 0

    def step(self, addr, data, sel, enable, write):
        a = addr & 0xffc
        w = bool(sel and enable and write)
        oldread = self.read(addr)
        ctrl = self.ctrl
        cen = ctrl & 1
        direction = (ctrl >> 2) & 1
        cms = (ctrl >> 3) & 3
        arpe = (ctrl >> 5) & 1
        udis = (ctrl >> 6) & 1
        urs = (ctrl >> 7) & 1
        ocpe = (ctrl >> 10) & 1
        ldm = (ctrl >> 11) & 1
        ldok = (ctrl >> 12) & 1

        ug = w and a == 16 and bool(data & 0x100)
        tg = w and a == 16 and bool(data & 0x200)
        tick = bool(cen and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arra)
        underflow = bool(tick and direction and self.cnt == 0)
        boundary = overflow or underflow
        move = direction ^ int(bool(boundary and cms))
        period = bool(boundary and self.rcnt == 0)
        restart = bool(ug)
        update = bool((period or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        rld = self.arr if load and arpe else self.arra

        events = 0
        if update and (period or not urs):
            events |= 0x100
        if tg:
            events |= 0x200

        matches = []
        forced = []
        for n in range(4):
            cv = self.ccra[n ^ 1] if (self.ccmr[n] & 0x80 and move) else self.ccra[n]
            match = bool(tick and self.cnt == cv)
            force = bool(w and a == 16 and data & (1 << (12 + n)))
            matches.append(match)
            forced.append(force)
            if match and (cms == 0 or cms == 3 or
                          (cms == 1 and move) or (cms == 2 and not move)):
                events |= 1 << n
            if w and a == 16 and data & (1 << n):
                events |= 1 << n

        if ctrl & 0x2000:
            next_irq = int(bool(events & self.ien))
        else:
            next_irq = int(bool(self.stat & self.ien))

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
                pin = 0
            elif not (self.brk & 8):
                pin = (self.brk >> (4 + n)) & 1
            else:
                pin = self.pola[n] ^ out
            next_pwm |= pin << n

        next_ref = self.ref[:]
        for n in range(4):
            mode = self.ocma[n]
            ref_event = matches[n] or forced[n]
            if mode == 1 and ref_event:
                next_ref[n] = 1
            elif mode == 2 and ref_event:
                next_ref[n] = 0
            elif mode == 3 and ref_event:
                next_ref[n] ^= 1
            elif mode == 4:
                next_ref[n] = 0
            elif mode == 5:
                next_ref[n] = 1
            elif mode in (6, 7):
                pv = None
                if restart:
                    pv = int(bool(cms or not direction))
                elif boundary and not cms:
                    pv = 1 - direction
                elif ref_event:
                    pv = move
                if pv is not None:
                    next_ref[n] = pv if mode == 6 else 1 - pv

        next_ctrl = ctrl
        if w and a == 0:
            next_ctrl = (data & 0x7ffb) | (ctrl & 4)
            if cms == 0:
                next_ctrl = (next_ctrl & ~4) | (data & 4)
        else:
            if update:
                next_ctrl &= ~0x1000
            if restart and cms:
                next_ctrl &= ~4
            elif boundary and cms:
                next_ctrl ^= 4
            if update and (ctrl & 2):
                next_ctrl &= ~1

        next_pcnt = self.pcnt
        if restart:
            next_pcnt = 0
        elif cen:
            next_pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xffff

        next_rcnt = self.rcnt
        if restart:
            next_rcnt = self.rcr
        elif boundary:
            next_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1

        next_cnt = self.cnt
        if w and a == 20:
            next_cnt = data
        elif restart:
            next_cnt = 0 if cms or not direction else rld
        elif tick:
            if overflow:
                next_cnt = (self.cnt - 1) & 0xffffffff if cms else 0
            elif underflow:
                next_cnt = 1 if cms else rld
            elif direction:
                next_cnt = (self.cnt - 1) & 0xffffffff
            else:
                next_cnt = (self.cnt + 1) & 0xffffffff

        next_psca = self.psc if load else self.psca
        next_arra = self.arra
        if w and a == 28 and not arpe:
            next_arra = data
        elif load and arpe:
            next_arra = self.arr

        next_ccra = self.ccra[:]
        next_ocma = self.ocma[:]
        next_pola = self.pola[:]
        for n in range(4):
            cmwrite = w and a == 48 + 4 * n
            crwrite = w and a == 64 + 4 * n
            if crwrite and not (self.ccmr[n] & 8):
                next_ccra[n] = data
            elif load and (self.ccmr[n] & 8):
                next_ccra[n] = self.ccr[n]
            if cmwrite and not ocpe:
                next_ocma[n] = (data >> 4) & 7
                next_pola[n] = (data >> 2) & 1
            elif load and ocpe:
                next_ocma[n] = (self.ccmr[n] >> 4) & 7
                next_pola[n] = (self.ccmr[n] >> 2) & 1

        next_stat = self.stat
        if w and a == 4:
            next_stat &= ~data
        next_stat = (next_stat | events) & 0x7fff

        self.ctrl = next_ctrl
        self.stat = next_stat
        self.cnt = next_cnt
        self.pcnt = next_pcnt
        self.psca = next_psca
        self.arra = next_arra
        self.rcnt = next_rcnt
        self.ccra = next_ccra
        self.ocma = next_ocma
        self.pola = next_pola
        self.ref = next_ref
        self.pwm = next_pwm
        self.irq = next_irq

        if w:
            if a == 8:
                self.ien = data & 0x7fff
            elif a == 24:
                self.psc = data & 0xffff
            elif a == 28:
                self.arr = data
            elif a == 32:
                self.rcr = data & 0xff
            elif a == 44:
                self.brk = data & 0xf8
            elif 48 <= a <= 60:
                self.ccmr[(a - 48) // 4] = data & 0x7fffff
            elif 64 <= a <= 76:
                self.ccr[(a - 64) // 4] = data
        return oldread, next_pwm, next_irq, 1


@cocotb.test()
async def randomized_timebase_and_compare(dut):
    await reset(dut)
    rng = Random(92341)
    model = CompareModel()
    addresses = [0, 4, 8, 12, 16, 20, 24, 28, 32, 36, 40, 44,
                 48, 52, 56, 60, 64, 68, 72, 76, 80, 84, 0x100]
    for cycle in range(8000):
        a = rng.choice(addresses)
        sel = rng.randrange(4) != 0
        enable = rng.randrange(5) != 0
        write = rng.randrange(3) != 0
        data = 0
        if a == 0:
            data = rng.randrange(0x8000)
        elif a == 4 or a == 8:
            data = rng.randrange(0x8000)
        elif a == 16:
            data = rng.randrange(16) | (rng.randrange(4) << 8) | (rng.randrange(16) << 12)
        elif a == 20:
            data = rng.choice([0, 1, 2, 3, 5, 7, 0xffffffff, 0x80000000])
        elif a == 24:
            data = rng.randrange(5)
        elif a == 28:
            data = rng.choice([0, 1, 2, 3, 5, 7, 11, 0xffffffff])
        elif a == 32:
            data = rng.randrange(4)
        elif a == 44:
            data = rng.randrange(32) << 3
        elif 48 <= a <= 60:
            data = (rng.randrange(2) | (rng.randrange(2) << 2) |
                    (rng.randrange(2) << 3) | (rng.randrange(8) << 4) |
                    (rng.randrange(2) << 7) | (rng.randrange(4) << 8))
        elif 64 <= a <= 76:
            data = rng.choice([0, 1, 2, 3, 4, 5, 7, 0xffffffff])
        else:
            data = rng.getrandbits(32)
        addr = a | rng.randrange(4) | (rng.randrange(16) << 12)
        expected = model.step(addr, data, sel, enable, write)
        actual = await edge(dut, addr, data, sel, enable, write)
        if (addr & 0xffc) in (40, 84, 36, 80): print("ACC", cycle, hex(addr), hex(data), sel, enable, write, "smc_q", hex(int(dut.smc_q.value)), "wdg_q", hex(int(dut.wdg_q.value)), "got", actual, "exp", expected)
        assert actual == expected, (
            f"cycle {cycle}, address {addr:#x}, data {data:#x}, "
            f"bus {sel}/{enable}/{write}: got {actual}, expected {expected}"
        )


@cocotb.test()
async def capture_fifo_and_flags(dut):
    await reset(dut)
    await wr(dut, 0x30, 2)
    await wr(dut, 0x08, 0x4011)
    for value in (11, 22, 33, 44):
        await wr(dut, 0x14, value)
        await wr(dut, 0x10, 1)
    assert (await rd(dut, 0x50)) & 0x3f == 4
    assert (await rd(dut, 0x04)) & 1

    await wr(dut, 0x14, 55)
    await wr(dut, 0x10, 1)
    assert (await rd(dut, 0x04)) & 0x11 == 0x11
    assert (await rd(dut, 0x50)) & 7 == 4

    await wr(dut, 0x40, 0xabcdef01)
    assert (await rd(dut, 0x04)) & 0x4000
    for index, value in enumerate((11, 22, 33, 44)):
        assert await rd(dut, 0x40) == value
        assert (await rd(dut, 0x50)) & 7 == 3 - index
        flags = await rd(dut, 0x04)
        assert bool(flags & 1) == (index != 3)

    assert await rd(dut, 0x40) == 11
    assert (await rd(dut, 0x50)) & 7 == 0
    await wr(dut, 0x04, 0x7fff)
    assert await rd(dut, 0x04) == 0

    await wr(dut, 0x30, 0x100002)
    for value in (101, 102, 103, 104, 105):
        await wr(dut, 0x14, value)
        await wr(dut, 0x10, 1)
    assert (await rd(dut, 0x50)) & 7 == 4
    assert (await rd(dut, 0x04)) & 0x11 == 0x11
    for value in (102, 103, 104, 105):
        assert await rd(dut, 0x40) == value
    assert (await rd(dut, 0x50)) & 7 == 0
    assert not ((await rd(dut, 0x04)) & 1)


@cocotb.test()
async def input_filter_and_monitor(dut):
    await reset(dut)
    rng = Random(7719)
    sync1 = 0
    sync2 = 0
    flt = 0
    fcnt = [0, 0, 0, 0]
    fdc = 0
    fdiv = 0
    icf = [0, 0, 0, 0]
    tsel = 0
    tinv = 0

    for cycle in range(2000):
        cap = rng.randrange(16)
        kind = rng.randrange(10)
        sel = 0
        write = 0
        data = 0
        addr = 0x24
        if kind == 0:
            addr = 0
            data = rng.randrange(4) << 8
            sel = write = 1
        elif kind == 1:
            addr = 0x28
            data = (rng.randrange(4) << 4) | (rng.randrange(2) << 3)
            sel = write = 1
        elif kind in (2, 3):
            n = rng.randrange(4)
            addr = 0x30 + 4 * n
            data = rng.randrange(16) << 16
            sel = write = 1

        trgl = ((flt >> tsel) & 1) ^ tinv
        expected_mon = flt | (trgl << 8)
        result = await edge(dut, addr, data, sel, sel, write, cap)
        if addr == 0x24:
            assert result[0] == expected_mon, (
                f"filter cycle {cycle}: got {result[0]:#x}, expected {expected_mon:#x}"
            )
        assert result[3] == 1

        if (fdc & ((1 << fdiv) - 1)) == 0:
            next_flt = flt
            for n in range(4):
                s = (sync2 >> n) & 1
                f = (flt >> n) & 1
                if s == f:
                    fcnt[n] = 0
                elif fcnt[n] >= icf[n]:
                    if s:
                        next_flt |= 1 << n
                    else:
                        next_flt &= ~(1 << n)
                    fcnt[n] = 0
                else:
                    fcnt[n] += 1
            flt = next_flt
        fdc = (fdc + 1) & 7
        sync2, sync1 = sync1, cap

        if sel and write:
            if addr == 0:
                fdiv = (data >> 8) & 3
            elif addr == 0x28:
                tsel = (data >> 4) & 3
                tinv = (data >> 3) & 1
            else:
                icf[(addr - 0x30) // 4] = (data >> 16) & 15


@cocotb.test()
async def reset_bus_lock_and_interrupt(dut):
    await reset(dut)

    for addr, value in ((0, 0), (4, 0), (8, 0), (12, 0), (16, 0),
                        (20, 0), (24, 0), (28, 0xffffffff), (32, 0),
                        (36, 0), (40, 0), (44, 0), (48, 0), (52, 0),
                        (56, 0), (60, 0), (64, 0), (68, 0), (72, 0),
                        (76, 0), (80, 0), (84, 0), (0xffc, 0)):
        assert await rd(dut, addr) == value

    await wr(dut, 0xabc018 | 3, 0xffff1234)
    assert await rd(dut, 0x18) == 0x1234
    await edge(dut, 0x18, 7, 1, 0, 1)
    await edge(dut, 0x18, 8, 0, 1, 1)
    assert await rd(dut, 0x18) == 0x1234

    await wr(dut, 8, 1)
    await wr(dut, 16, 1)
    assert int(dut.IRQ.value) == 0
    await edge(dut)
    assert int(dut.IRQ.value) == 1
    assert await rd(dut, 12) == 1
    await wr(dut, 4, 1)
    assert int(dut.IRQ.value) == 1
    await edge(dut)
    assert int(dut.IRQ.value) == 0

    await wr(dut, 0, 0x2000)
    await wr(dut, 16, 1)
    assert int(dut.IRQ.value) == 1
    await edge(dut)
    assert int(dut.IRQ.value) == 0
    await wr(dut, 16, 1)
    assert int(dut.IRQ.value) == 1

    await wr(dut, 0x2c, 0x300)
    await wr(dut, 0x30, 0x3ff)
    assert await rd(dut, 0x30) == (0x3ff & ~0x3fc)
    assert (await rd(dut, 4)) & 0x4000
    await wr(dut, 0x2c, 0)
    assert (await rd(dut, 0x2c)) & 0x300 == 0x300

    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await edge(dut, 0x1c, 12, 1, 1, 1)
    dut.PRESETn.value = 1
    assert await rd(dut, 0x1c) == 0xffffffff
    assert await rd(dut, 0x2c) == 0
