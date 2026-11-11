import cocotb
from cocotb.triggers import Timer
from random import Random


MASK32 = 0xFFFFFFFF


async def initialize(dut):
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


async def edge(dut, addr=0, data=0, sel=0, enable=0, write=0, pins=0):
    dut.PCLK.value = 0
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.cap_i.value = pins
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


async def write_reg(dut, addr, data):
    await edge(dut, addr, data, 1, 1, 1)


async def read_reg(dut, addr):
    return await edge(dut, addr, 0, 1, 1, 0)


class CompareModel:
    def __init__(self):
        self.ctrl = 0
        self.stat = 0
        self.ien = 0
        self.cnt = 0
        self.psc = 0
        self.arr = MASK32
        self.rcr = 0
        self.smc = 0
        self.brk = 0
        self.ccmr = [0, 0, 0, 0]
        self.ccr = [0, 0, 0, 0]
        self.psca = 0
        self.pcnt = 0
        self.arra = MASK32
        self.rcnt = 0
        self.ccra = [0, 0, 0, 0]
        self.ocma = [0, 0, 0, 0]
        self.pola = [0, 0, 0, 0]
        self.ref = [0, 0, 0, 0]
        self.ocl = [0, 0, 0, 0]
        self.dtc = [0, 0, 0, 0]
        self.ofc = 0
        self.sync1 = 0
        self.syn = 0
        self.flt = 0
        self.fcnt = [0, 0, 0, 0]
        self.fdc = 0
        self.tprev = 0
        self.tpc = 0
        self.pwm = 0
        self.irq = 0

    def read_value(self, addr):
        a = addr & 0xFFC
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
            mref = 0
            for n in range(4):
                mref |= (self.ref[n] & (1 - self.ocl[n])) << n
            trgl = ((self.flt >> ((self.smc >> 4) & 3)) & 1) ^ (
                (self.smc >> 3) & 1
            )
            return self.flt | (mref << 4) | (trgl << 8)
        if a == 0x28:
            return self.smc
        if a == 0x2C:
            return self.brk
        if 0x30 <= a <= 0x3C:
            return self.ccmr[(a - 0x30) // 4]
        if 0x40 <= a <= 0x4C:
            return self.ccr[(a - 0x40) // 4]
        return 0

    def tick(self, addr, data, sel, enable, write, pins):
        a = addr & 0xFFC
        wr = bool(sel and enable and write)
        oldread = self.read_value(addr)
        ctrl = self.ctrl
        smc = self.smc
        brk = self.brk
        ccmr = self.ccmr[:]
        ccr = self.ccr[:]
        cen = ctrl & 1
        direction = (ctrl >> 2) & 1
        cms = (ctrl >> 3) & 3
        arpe = (ctrl >> 5) & 1
        udis = (ctrl >> 6) & 1
        urs = (ctrl >> 7) & 1
        ocpe = (ctrl >> 10) & 1
        ldm = (ctrl >> 11) & 1
        ldok = (ctrl >> 12) & 1
        sms = smc & 7

        trgl = ((self.flt >> ((smc >> 4) & 3)) & 1) ^ ((smc >> 3) & 1)
        tedge = bool((trgl and not self.tprev) or (
            ((smc >> 8) & 1) and not trgl and self.tprev
        ))
        tps = (smc >> 6) & 3
        tpass = (self.tpc & ((1 << tps) - 1)) == ((1 << tps) - 1)
        evt = data if wr and a == 0x10 else 0
        trigger = bool((tedge and tpass) or (evt & 0x200))
        clock_event = sms != 2 or bool(trgl)
        if sms == 5:
            clock_event = trigger

        tick = bool(cen and clock_event and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arra)
        underflow = bool(tick and direction and self.cnt == 0)
        boundary = overflow or underflow
        move = direction ^ int(bool(boundary and cms))
        period_end = bool(boundary and self.rcnt == 0)
        restart = bool((evt & 0x100) or (trigger and sms in (1, 4)))
        update = bool((period_end or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        reload_value = self.arr if load and arpe else self.arra

        matches = [False] * 4
        ref_events = [False] * 4
        sets = 0
        for n in range(4):
            paired = n ^ 1
            cv = self.ccra[paired] if ((ccmr[n] >> 7) & 1) and move else self.ccra[n]
            matches[n] = bool(tick and self.cnt == cv)
            if matches[n] and (
                cms == 0 or cms == 3 or
                (cms == 1 and move == 1) or
                (cms == 2 and move == 0)
            ):
                sets |= 1 << n
            if evt & (1 << n):
                sets |= 1 << n
            ref_events[n] = matches[n] or bool(evt & (1 << (12 + n)))
        if update and (period_end or not urs):
            sets |= 0x100
        if trigger:
            sets |= 0x200
        breaking = bool(evt & 0x400)
        if breaking:
            sets |= 0x400

        if ctrl & 0x2000:
            next_irq = int(bool(sets & self.ien))
        else:
            next_irq = int(bool(self.stat & self.ien))

        next_stat = self.stat
        if wr and a == 0x04:
            next_stat &= ~(data & 0x7FFF)
        next_stat |= sets
        next_stat &= 0x7FFF

        mref = [self.ref[n] & (1 - self.ocl[n]) for n in range(4)]
        outs = []
        for n in range(4):
            mode = (ccmr[n] >> 8) & 3
            x = mref[n]
            y = mref[n ^ 1]
            if mode == 0:
                outs.append(x)
            elif mode == 1:
                outs.append(x & y)
            elif mode == 2:
                outs.append(x | y)
            else:
                outs.append(1 - y)

        dtg = (brk >> 10) & 15
        moe = (brk >> 3) & 1
        next_pwm = 0
        next_dtc = self.dtc[:]
        for n in range(4):
            if not (ccmr[n] & 1):
                outbit = 0
            elif not moe and self.ofc < dtg:
                outbit = self.pola[n]
            elif not moe:
                outbit = (brk >> (4 + n)) & 1
            elif outs[n] and self.dtc[n] >= dtg:
                outbit = 1 - self.pola[n]
            else:
                outbit = self.pola[n]
            next_pwm |= outbit << n
            if not outs[n]:
                next_dtc[n] = 0
            elif self.dtc[n] < dtg:
                next_dtc[n] = self.dtc[n] + 1

        next_ofc = self.ofc
        if moe:
            next_ofc = 0
        elif self.ofc < dtg:
            next_ofc += 1

        next_ref = self.ref[:]
        next_ocl = self.ocl[:]
        for n in range(4):
            mode = self.ocma[n]
            if mode == 1 and ref_events[n]:
                next_ref[n] = 1
            elif mode == 2 and ref_events[n]:
                next_ref[n] = 0
            elif mode == 3 and ref_events[n]:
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
                elif ref_events[n]:
                    pv = move
                if pv is not None:
                    next_ref[n] = pv if mode == 6 else 1 - pv
            if not (ccmr[n] & (1 << 21)):
                next_ocl[n] = 0
            elif trgl:
                next_ocl[n] = 1
            elif update:
                next_ocl[n] = 0

        next_cnt = self.cnt
        if wr and a == 0x14:
            next_cnt = data
        elif restart:
            next_cnt = 0 if cms or not direction else reload_value
        elif tick:
            if not direction:
                if overflow:
                    next_cnt = (self.cnt - 1) & MASK32 if cms else 0
                else:
                    next_cnt = (self.cnt + 1) & MASK32
            else:
                if underflow:
                    next_cnt = 1 if cms else reload_value
                else:
                    next_cnt = (self.cnt - 1) & MASK32

        next_dir = direction
        if wr and a == 0x00 and cms == 0:
            next_dir = (data >> 2) & 1
        elif restart and cms:
            next_dir = 0
        elif boundary and cms:
            next_dir ^= 1

        next_cen = cen
        if wr and a == 0x00:
            next_cen = data & 1
        elif trigger and sms in (3, 4):
            next_cen = 1
        elif update and (ctrl & 2):
            next_cen = 0

        next_ldok = ldok
        if wr and a == 0x00:
            next_ldok = (data >> 12) & 1
        elif update:
            next_ldok = 0

        if wr and a == 0x00:
            self.ctrl = data & 0x7FFF
        self.ctrl = (self.ctrl & ~0x1005) | next_cen | (next_dir << 2) | (
            next_ldok << 12
        )

        if restart:
            self.pcnt = 0
        elif clock_event and cen:
            self.pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xFFFF

        if restart:
            self.rcnt = self.rcr
        elif boundary:
            self.rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1

        if load:
            self.psca = self.psc

        if wr and a == 0x1C and not arpe:
            self.arra = data
        elif load and arpe:
            self.arra = self.arr

        next_ccra = self.ccra[:]
        next_ocma = self.ocma[:]
        next_pola = self.pola[:]
        for n in range(4):
            if wr and a == 0x40 + 4 * n and not (ccmr[n] & 8):
                next_ccra[n] = data
            elif load and (ccmr[n] & 8):
                next_ccra[n] = ccr[n]
            if wr and a == 0x30 + 4 * n and not ocpe:
                next_ocma[n] = (data >> 4) & 7
                next_pola[n] = (data >> 2) & 1
            elif load and ocpe:
                next_ocma[n] = (ccmr[n] >> 4) & 7
                next_pola[n] = (ccmr[n] >> 2) & 1

        next_brk = brk
        if wr and a == 0x2C:
            next_brk = (data & 0x3CF0) | (brk & 8)
        if breaking:
            next_brk &= ~8
        elif wr and a == 0x2C and not (self.stat & 0x400):
            next_brk = (next_brk & ~8) | (data & 8)

        sample = (self.fdc & ((1 << ((ctrl >> 8) & 3)) - 1)) == 0
        next_flt = self.flt
        next_fcnt = self.fcnt[:]
        if sample:
            for n in range(4):
                synbit = (self.syn >> n) & 1
                fltbit = (self.flt >> n) & 1
                threshold = (ccmr[n] >> 16) & 15
                if synbit == fltbit:
                    next_fcnt[n] = 0
                elif self.fcnt[n] >= threshold:
                    if synbit:
                        next_flt |= 1 << n
                    else:
                        next_flt &= ~(1 << n)
                    next_fcnt[n] = 0
                else:
                    next_fcnt[n] += 1

        self.syn = self.sync1
        self.sync1 = pins
        self.flt = next_flt
        self.fcnt = next_fcnt
        self.fdc = (self.fdc + 1) & 7
        self.tprev = trgl
        if tedge:
            self.tpc = (self.tpc + 1) & 7

        if wr:
            if a == 0x08:
                self.ien = data & 0x7FFF
            elif a == 0x18:
                self.psc = data & 0xFFFF
            elif a == 0x1C:
                self.arr = data
            elif a == 0x20:
                self.rcr = data & 0xFF
            elif a == 0x28:
                self.smc = data & 0x7FF
            elif 0x30 <= a <= 0x3C:
                self.ccmr[(a - 0x30) // 4] = data & 0x7FFFFF
            elif 0x40 <= a <= 0x4C:
                self.ccr[(a - 0x40) // 4] = data

        self.stat = next_stat
        self.cnt = next_cnt
        self.brk = next_brk
        self.ccra = next_ccra
        self.ocma = next_ocma
        self.pola = next_pola
        self.ref = next_ref
        self.ocl = next_ocl
        self.dtc = next_dtc
        self.ofc = next_ofc
        self.pwm = next_pwm
        self.irq = next_irq
        return oldread


@cocotb.test()
async def randomized_compare_and_timebase(dut):
    await initialize(dut)
    rng = Random(734819)
    model = CompareModel()
    pins = 0
    addresses = [
        0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C,
        0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C,
        0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0xFFC,
    ]
    for cycle in range(9000):
        if rng.randrange(20) == 0:
            pins ^= 1 << rng.randrange(4)

        addr = rng.choice(addresses)
        data = 0
        sel = 0
        enable = 0
        write = 0
        action = rng.randrange(100)
        if action < 27:
            sel = 1
            enable = 1
            write = 1
            addr = rng.choice([
                0x00, 0x00, 0x04, 0x08, 0x10, 0x10, 0x14,
                0x18, 0x1C, 0x20, 0x28, 0x2C,
                0x30, 0x34, 0x38, 0x3C,
                0x40, 0x44, 0x48, 0x4C,
            ])
            if addr == 0x00:
                data = rng.randrange(0x8000)
            elif addr == 0x04:
                data = rng.randrange(0x8000)
            elif addr == 0x08:
                data = rng.randrange(0x8000)
            elif addr == 0x10:
                data = rng.choice([
                    0x100, 0x200, 0x400, 0x300, 0xF, 0xF000,
                    1 << rng.randrange(4), 1 << (12 + rng.randrange(4)), 0,
                ])
            elif addr == 0x14:
                data = rng.choice([0, 1, 2, 5, 10, 0xFFFFFFFE, MASK32])
            elif addr == 0x18:
                data = rng.randrange(5)
            elif addr == 0x1C:
                data = rng.choice([0, 1, 2, 3, 5, 9, 15, MASK32])
            elif addr == 0x20:
                data = rng.randrange(4)
            elif addr == 0x28:
                data = rng.randrange(6) | (rng.randrange(256) << 3)
                data &= 0x1FF
            elif addr == 0x2C:
                data = (rng.randrange(16) << 4) | (rng.randrange(5) << 10)
                data |= rng.randrange(2) << 3
            elif 0x30 <= addr <= 0x3C:
                data = rng.randrange(2)
                data |= rng.randrange(2) << 2
                data |= rng.randrange(2) << 3
                data |= rng.randrange(8) << 4
                data |= rng.randrange(2) << 7
                data |= rng.randrange(4) << 8
                data |= rng.randrange(4) << 16
                data |= rng.randrange(2) << 21
            else:
                data = rng.choice([0, 1, 2, 3, 5, 9, 15, MASK32])
        elif action < 65:
            sel = 1
            enable = 1
        elif action < 75:
            sel = 1
            enable = 0
            write = 1
            data = rng.getrandbits(32)
        elif action < 80:
            sel = 0
            enable = 1
            write = 1
            data = rng.getrandbits(32)

        addr |= rng.choice([0, 1, 2, 3, 0x12345000, 0xF0000000])
        expected = model.tick(addr, data, sel, enable, write, pins)
        actual = await edge(dut, addr, data, sel, enable, write, pins)
        assert actual == expected, (
            f"cycle {cycle}, addr {addr:08x}: PRDATA {actual:08x}, "
            f"expected {expected:08x}"
        )
        assert int(dut.pwm_o.value) == model.pwm, (
            f"cycle {cycle}: PWM {int(dut.pwm_o.value):x}, expected {model.pwm:x}"
        )
        assert int(dut.IRQ.value) == model.irq, (
            f"cycle {cycle}: IRQ {int(dut.IRQ.value)}, expected {model.irq}"
        )


@cocotb.test()
async def capture_fifo_and_flags(dut):
    await initialize(dut)

    for n in range(4):
        mode_addr = 0x30 + 4 * n
        ccr_addr = 0x40 + 4 * n
        await write_reg(dut, mode_addr, 2)
        await write_reg(dut, ccr_addr, 0xDEADBEEF)
        stat = await read_reg(dut, 0x04)
        assert stat & 0x4000
        await write_reg(dut, 0x04, 0x7FFF)

        values = [0x1000 + 0x100 * n + k for k in range(5)]
        for value in values:
            await write_reg(dut, 0x14, value)
            await write_reg(dut, 0x10, 1 << n)

        caps = await read_reg(dut, 0x50)
        assert ((caps >> (8 * n)) & 7) == 4
        stat = await read_reg(dut, 0x04)
        assert stat & (1 << n)
        assert stat & (1 << (4 + n))

        for k in range(4):
            value = await read_reg(dut, ccr_addr)
            assert value == values[k]
            caps = await read_reg(dut, 0x50)
            assert ((caps >> (8 * n)) & 7) == 3 - k
            stat = await read_reg(dut, 0x04)
            assert bool(stat & (1 << n)) == (k != 3)

        await read_reg(dut, ccr_addr)
        caps = await read_reg(dut, 0x50)
        assert ((caps >> (8 * n)) & 7) == 0
        await write_reg(dut, mode_addr, 0)
        await write_reg(dut, 0x04, 0x7FFF)

    n = 2
    await write_reg(dut, 0x38, 2 | (1 << 20))
    for value in [10, 11, 12, 13, 14, 15]:
        await write_reg(dut, 0x14, value)
        await write_reg(dut, 0x10, 1 << n)
    caps = await read_reg(dut, 0x50)
    assert ((caps >> 16) & 7) == 4
    stat = await read_reg(dut, 0x04)
    assert stat & (1 << (4 + n))
    for value in [12, 13, 14, 15]:
        assert await read_reg(dut, 0x48) == value


@cocotb.test()
async def reset_and_bus_read_timing(dut):
    await initialize(dut)
    await write_reg(dut, 0x08, 0xFFFFFFFF)
    assert await read_reg(dut, 0x08) == 0x7FFF
    await write_reg(dut, 0xA5A5101B, 0x12345678)
    assert await read_reg(dut, 0x18) == 0x5678

    await edge(dut, 0x08, 0, 0, 0, 0)
    assert int(dut.PRDATA.value) == 0x7FFF
    dut.PADDR.value = 0x1C
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0x7FFF
    assert await edge(dut, 0x1C) == MASK32

    await edge(dut, 0x08, 0, 1, 0, 1)
    assert await read_reg(dut, 0x08) == 0x7FFF
    await edge(dut, 0x08, 0, 0, 1, 1)
    assert await read_reg(dut, 0x08) == 0x7FFF

    dut.PCLK.value = 0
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
    assert await read_reg(dut, 0x08) == 0
    assert await read_reg(dut, 0x1C) == MASK32
