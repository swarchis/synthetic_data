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


class Bench:
    def __init__(self, dut):
        self.dut = dut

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
        await Timer(2, unit="ns")
        assert int(d.PREADY.value) == 1
        assert int(d.PRDATA.value) == 0
        assert int(d.pwm_o.value) == 0
        assert int(d.IRQ.value) == 0
        await self.step()
        await self.step()
        d.PRESETn.value = 1
        await Timer(1, unit="ns")

    async def step(self, addr=0, data=0, sel=0, enable=0, write=0, cap=None):
        d = self.dut
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        if cap is not None:
            d.cap_i.value = cap
        await Timer(5, unit="ns")
        assert int(d.PREADY.value) == 1
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        result = (int(d.PRDATA.value), int(d.pwm_o.value), int(d.IRQ.value))
        d.PCLK.value = 0
        return result

    async def wr(self, addr, data):
        return await self.step(addr, data, 1, 1, 1)

    async def rd(self, addr):
        return (await self.step(addr, 0, 1, 1, 0))[0]

    async def idle(self, cycles=1):
        for unused in range(cycles):
            await self.step()


@cocotb.test()
async def bus_and_reset(dut):
    b = Bench(dut)
    await b.reset()

    resets = {
        0x00: 0, 0x04: 0, 0x08: 0, 0x0C: 0, 0x10: 0,
        0x14: 0, 0x18: 0, 0x1C: 0xFFFFFFFF, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0, 0x34: 0,
        0x38: 0, 0x3C: 0, 0x40: 0, 0x44: 0, 0x48: 0,
        0x4C: 0, 0x50: 0, 0x54: 0,
    }
    for addr, value in resets.items():
        assert await b.rd(addr) == value, (addr, value)

    # Read data updates on every edge, even when the bus is idle or writing.
    await b.wr(0x18, 0xABCD1234)
    got = await b.step(0x18, sel=0, enable=0, write=1)
    assert got[0] == 0x1234
    got = await b.step(0x1C, sel=0)
    assert got[0] == 0xFFFFFFFF
    got = await b.step(0xFFC, sel=1, enable=0)
    assert got[0] == 0

    # Setup cycles and unselected accesses do not write.
    await b.step(0x18, 0x9876, 1, 0, 1)
    await b.step(0x18, 0x9876, 0, 1, 1)
    assert await b.rd(0x18) == 0x1234

    await b.wr(0xFFFF101B, 0xDEADBEEF)
    assert await b.rd(0x18) == 0xBEEF
    await b.wr(0xFFFF101F, 0x87654321)
    assert await b.rd(0x1C) == 0x87654321
    await b.wr(0x20, 0xABCDEF59)
    assert await b.rd(0x20) == 0x59
    await b.wr(0x08, 0xFFFFFFFF)
    assert await b.rd(0x08) == 0x7FFF
    await b.wr(0x28, 0xFFFFF800)
    assert await b.rd(0x28) == 0
    for n in range(4):
        await b.wr(0x30 + 4 * n, 0xFF800000)
        assert await b.rd(0x30 + 4 * n) == 0
        await b.wr(0x40 + 4 * n, 0x13579BDF ^ n)
        assert await b.rd(0x40 + 4 * n) == (0x13579BDF ^ n)
    await b.wr(0x54, 0xFFFFE000)
    assert await b.rd(0x54) == 0
    for addr in (0x0C, 0x24, 0x50, 0x58, 0xFFC):
        await b.wr(addr, 0xFFFFFFFF)
    assert await b.rd(0x58) == 0
    assert await b.rd(0xFFC) == 0

    # Assert reset away from an edge and check asynchronous outputs.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    await b.step(0x1C, 0, 1, 1, 1)
    assert int(dut.PRDATA.value) == 0
    dut.PRESETn.value = 1
    await Timer(1, unit="ns")
    assert await b.rd(0x1C) == 0xFFFFFFFF


class TimeModel:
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
        self.ccmr = [0, 0, 0, 0]
        self.ccr = [0, 0, 0, 0]
        self.ccra = [0, 0, 0, 0]
        self.irq = 0

    def read(self, addr):
        addr = addr & 0xFFC
        if addr == 0:
            return self.ctrl
        if addr == 4:
            return self.stat
        if addr == 8:
            return self.ien
        if addr == 12:
            return self.stat & self.ien
        if addr == 0x14:
            if self.ctrl & 0x4000:
                return (self.cnt & 0x7FFFFFFF) | ((self.stat & 0x100) << 23)
            return self.cnt
        if addr == 0x18:
            return self.psc
        if addr == 0x1C:
            return self.arr
        if addr == 0x20:
            return self.rcr
        if 0x30 <= addr <= 0x3C:
            return self.ccmr[(addr - 0x30) // 4]
        if 0x40 <= addr <= 0x4C:
            return self.ccr[(addr - 0x40) // 4]
        return 0

    def edge(self, addr, data, sel, enable, write):
        addr = addr & 0xFFC
        wr = sel and enable and write
        ctrl = self.ctrl
        cen = ctrl & 1
        direction = (ctrl >> 2) & 1
        cms = (ctrl >> 3) & 3
        arpe = (ctrl >> 5) & 1
        udis = (ctrl >> 6) & 1
        urs = (ctrl >> 7) & 1
        ldm = (ctrl >> 11) & 1
        ldok = (ctrl >> 12) & 1

        tick = bool(cen and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arra)
        underflow = bool(tick and direction and self.cnt == 0)
        end = overflow or underflow
        move = direction ^ int(bool(end and cms))
        period = bool(end and self.rcnt == 0)
        ug = bool(wr and addr == 0x10 and data & 0x100)
        update = bool((period or ug) and not udis)
        load = bool(update and (not ldm or ldok))
        reload_value = self.arr if load and arpe else self.arra

        sets = 0
        for n in range(4):
            match = tick and self.cnt == self.ccra[n]
            if match and (cms == 0 or cms == 3 or
                          (cms == 1 and move == 1) or
                          (cms == 2 and move == 0)):
                sets |= 1 << n
        if wr and addr == 0x10:
            sets |= data & 15
        if update and (period or not urs):
            sets |= 0x100

        if ctrl & 0x2000:
            self.irq = int(bool(sets & self.ien))
        else:
            self.irq = int(bool(self.stat & self.ien))
        clear = data & 0x7FFF if wr and addr == 4 else 0
        self.stat = (self.stat & ~clear) | sets

        if wr and addr == 0:
            newctrl = data & 0x7FFF
            if cms != 0:
                newctrl = (newctrl & ~4) | (ctrl & 4)
            self.ctrl = newctrl
        else:
            if update:
                self.ctrl &= ~0x1000
            if ug and cms:
                self.ctrl &= ~4
            elif end and cms:
                self.ctrl ^= 4
            if update and (ctrl & 2):
                self.ctrl &= ~1

        if ug:
            self.pcnt = 0
        elif cen:
            self.pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xFFFF

        if ug:
            self.rcnt = self.rcr
        elif end:
            self.rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1

        if wr and addr == 0x14:
            self.cnt = data
        elif ug:
            self.cnt = 0 if cms or not direction else reload_value
        elif tick:
            if overflow:
                self.cnt = (self.cnt - 1) & 0xFFFFFFFF if cms else 0
            elif underflow:
                self.cnt = 1 if cms else reload_value
            elif direction:
                self.cnt = (self.cnt - 1) & 0xFFFFFFFF
            else:
                self.cnt = (self.cnt + 1) & 0xFFFFFFFF

        if load:
            self.psca = self.psc
        if wr and addr == 0x1C and not arpe:
            self.arra = data
        elif load and arpe:
            self.arra = self.arr

        for n in range(4):
            if wr and addr == 0x40 + 4 * n and not (self.ccmr[n] & 8):
                self.ccra[n] = data
            elif load and (self.ccmr[n] & 8):
                self.ccra[n] = self.ccr[n]

        if wr:
            if addr == 8:
                self.ien = data & 0x7FFF
            elif addr == 0x18:
                self.psc = data & 0xFFFF
            elif addr == 0x1C:
                self.arr = data
            elif addr == 0x20:
                self.rcr = data & 0xFF
            elif 0x30 <= addr <= 0x3C:
                self.ccmr[(addr - 0x30) // 4] = data & 0x7FFFFF
            elif 0x40 <= addr <= 0x4C:
                self.ccr[(addr - 0x40) // 4] = data


@cocotb.test()
async def randomized_timebase(dut):
    b = Bench(dut)
    await b.reset()
    m = TimeModel()
    rng = Random(721390)
    addresses = [0, 4, 8, 12, 0x10, 0x14, 0x18, 0x1C, 0x20]
    addresses += [0x30 + 4 * n for n in range(4)]
    addresses += [0x40 + 4 * n for n in range(4)]

    for cycle in range(6000):
        addr = rng.choice(addresses)
        write = int(rng.randrange(100) < 39)
        sel = int(rng.randrange(100) < 90)
        enable = int(rng.randrange(100) < 94)
        data = 0
        if addr == 0:
            # Exclude unrelated slave/filter/output features.
            data = rng.randrange(8) | (rng.randrange(4) << 3)
            data |= rng.randrange(2) << 5
            data |= rng.randrange(2) << 6
            data |= rng.randrange(2) << 7
            data |= rng.randrange(2) << 11
            data |= rng.randrange(2) << 12
            data |= rng.randrange(2) << 13
            data |= rng.randrange(2) << 14
        elif addr == 4 or addr == 8:
            data = rng.randrange(0x8000)
        elif addr == 0x10:
            data = rng.choice([0, 1, 2, 4, 8, 15, 0x100, 0x10F])
        elif addr == 0x14:
            data = rng.choice([0, 1, 2, 3, 4, 7, 0xFFFFFFFF, 0xFFFFFFFE,
                               0x80000000, rng.getrandbits(32)])
        elif addr == 0x18:
            data = rng.randrange(5)
        elif addr == 0x1C:
            data = rng.choice([0, 1, 2, 3, 4, 7, 15, 0xFFFFFFFF])
        elif addr == 0x20:
            data = rng.randrange(4)
        elif 0x30 <= addr <= 0x3C:
            data = rng.choice([0, 8])
        elif 0x40 <= addr <= 0x4C:
            data = rng.choice([0, 1, 2, 3, 4, 7, 0xFFFFFFFF])

        bus_addr = addr | rng.choice([0, 1, 2, 3, 0xABCD0000])
        expected = m.read(bus_addr)
        m.edge(bus_addr, data, sel, enable, write)
        actual = await b.step(bus_addr, data, sel, enable, write)
        _d = dut_state(dut); _m = m
        _mv = {k: copy.deepcopy(getattr(_m, k)) for k in ['ctrl', 'cnt', 'stat', 'pcnt', 'psca', 'arra', 'rcnt', 'ccra', 'irq']}
        HIST.append((cycle, hex(bus_addr), hex(data), sel, enable, write, _mv, {k: _d[k] for k in ['ctrl', 'cnt', 'stat', 'pcnt', 'psca', 'arra', 'rcnt', 'ccra', 'irq']}))
        if len(HIST) > 6: HIST.pop(0)
        if any(_mv[k] != _d[k] for k in _mv) and not FLAG:
            FLAG.append(1); print('FIRSTDIV', [k for k in _mv if _mv[k] != _d[k]])
            [print('H', h) for h in HIST]
        assert actual[0] == expected, (cycle, hex(addr), hex(actual[0]), hex(expected))
        assert actual[2] == m.irq, (cycle, actual[2], m.irq)


@cocotb.test()
async def capture_fifo(dut):
    b = Bench(dut)
    await b.reset()

    for n in range(4):
        await b.wr(0x30 + 4 * n, 2)

    # Software capture works even when CCE is clear.
    values = [0x11223344, 0x55667788, 0xAABBCCDD, 0x12345678]
    for value in values:
        await b.wr(0x14, value)
        await b.wr(0x10, 0xF)
    assert await b.rd(0x50) == 0x04040404
    assert (await b.rd(4) & 15) == 15

    # Full FIFO with overwrite disabled loses the new entry.
    await b.wr(0x14, 0xDEADBEEF)
    await b.wr(0x10, 0xF)
    assert (await b.rd(4) & 0xFF) == 0xFF
    assert await b.rd(0x50) == 0x04040404
    for n in range(4):
        for value in values:
            assert await b.rd(0x40 + 4 * n) == value
        assert (await b.rd(4) & (1 << n)) == 0

    assert await b.rd(0x50) == 0
    await b.wr(4, 0x7FFF)
    await b.wr(0x40, 0x87654321)
    assert (await b.rd(4) & 0x4000) != 0

    # Overwrite drops the oldest item and preserves the four newest.
    await b.wr(0x30, 2 | (1 << 20))
    for value in range(6):
        await b.wr(0x14, 100 + value)
        await b.wr(0x10, 1)
    assert (await b.rd(0x50) & 7) == 4
    assert (await b.rd(4) & 0x10) != 0
    for value in range(2, 6):
        assert await b.rd(0x40) == 100 + value
    assert (await b.rd(0x50) & 7) == 0

    # Input edge tag follows the selected input, including software captures.
    await b.step(cap=1)
    await b.idle(5)
    await b.wr(0x14, 0x1234)
    await b.wr(0x10, 1)
    assert (await b.rd(0x50) & 0x17) == 0x11
    assert await b.rd(0x40) == 0x1234


@cocotb.test()
async def flags_interrupt_and_protection(dut):
    b = Bench(dut)
    await b.reset()

    await b.wr(8, 0xF)
    got = await b.wr(0x10, 5)
    assert got[2] == 0
    got = await b.step()
    assert got[2] == 1
    assert await b.rd(0x0C) == 5
    await b.wr(4, 1)
    assert await b.rd(4) == 4
    await b.wr(4, 4)
    await b.idle(2)
    assert int(dut.IRQ.value) == 0

    # Pulse mode responds to a new event even if its flag was already set.
    await b.wr(0, 0x2000)
    got = await b.wr(0x10, 2)
    assert got[2] == 1
    got = await b.step()
    assert got[2] == 0
    got = await b.wr(0x10, 2)
    assert got[2] == 1
    got = await b.step()
    assert got[2] == 0

    # Software break disables MOE and makes BIF sticky.
    await b.wr(0x2C, 8)
    assert (await b.rd(0x2C) & 8) == 8
    await b.wr(0x10, 0x400)
    assert (await b.rd(4) & 0x400) != 0
    assert (await b.rd(0x2C) & 8) == 0
    await b.wr(0x2C, 8)
    assert (await b.rd(0x2C) & 8) == 0
    await b.wr(4, 0x400)
    await b.wr(0x2C, 8)
    assert (await b.rd(0x2C) & 8) == 8

    # Lock level 3 protects safety fields and reports attempted changes.
    await b.wr(0x30, 0x1FC)
    await b.wr(0x54, 0x120)
    await b.wr(0x2C, 0x308)
    await b.wr(4, 0x7FFF)
    await b.wr(0x2C, 0)
    assert (await b.rd(0x2C) & 0x3FF) == 0x300
    assert (await b.rd(4) & 0x4000) != 0
    await b.wr(4, 0x4000)
    await b.wr(0x54, 0)
    assert (await b.rd(0x54) & 0x1FFF) == 0x120
    assert (await b.rd(4) & 0x4000) != 0
    await b.wr(4, 0x4000)
    await b.wr(0x30, 0)
    assert (await b.rd(0x30) & 0x1FC) == 0x1FC
    assert (await b.rd(4) & 0x4000) != 0


@cocotb.test()
async def output_modes(dut):
    b = Bench(dut)
    await b.reset()
    await b.wr(0x2C, 8)

    # Set, toggle and clear on forced matches. Forced matches do not set CCF.
    await b.wr(0x30, 1 | (1 << 4))
    await b.wr(0x10, 1 << 12)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1
    assert (await b.rd(4) & 1) == 0

    await b.wr(0x30, 1 | (3 << 4))
    await b.wr(0x10, 1 << 12)
    await b.idle(3)
    assert (int(dut.pwm_o.value) & 1) == 0
    await b.wr(0x10, 1 << 12)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1
    await b.wr(0x30, 1 | (2 << 4))
    await b.wr(0x10, 1 << 12)
    await b.idle(3)
    assert (int(dut.pwm_o.value) & 1) == 0

    # Pair combination and polarity.
    await b.wr(0x34, 1 | (5 << 4))
    await b.wr(0x30, 1 | (4 << 4) | (2 << 8))
    await b.idle(4)
    assert (int(dut.pwm_o.value) & 3) == 3
    await b.wr(0x30, 1 | 4 | (4 << 4) | (2 << 8))
    await b.idle(3)
    assert (int(dut.pwm_o.value) & 3) == 2
    await b.wr(0x30, 1 | (3 << 8))
    await b.idle(3)
    assert (int(dut.pwm_o.value) & 1) == 0

    # MOE low selects idle levels after the off-state delay.
    await b.wr(0x2C, 0x10 | (3 << 10))
    await b.idle(6)
    assert (int(dut.pwm_o.value) & 3) == 1
    await b.wr(0x30, 0)
    await b.idle(2)
    assert (int(dut.pwm_o.value) & 1) == 0


@cocotb.test()
async def input_filter_model(dut):
    b = Bench(dut)
    await b.reset()
    rng = Random(54873)
    first = [0, 0, 0, 0]
    syn = [0, 0, 0, 0]
    flt = [0, 0, 0, 0]
    fcnt = [0, 0, 0, 0]
    icf = [0, 0, 0, 0]
    fdc = 0
    fdiv = 0
    tsel = 0
    tinv = 0
    pins = 0

    for cycle in range(3000):
        kind = rng.randrange(10)
        if rng.randrange(5) == 0:
            pins = rng.randrange(16)
        addr = 0x24
        data = 0
        wr = 0
        if kind == 0:
            addr = 0
            data = rng.randrange(4) << 8
            wr = 1
        elif kind == 1:
            addr = 0x28
            data = (rng.randrange(4) << 4) | (rng.randrange(2) << 3)
            wr = 1
        elif kind in (2, 3):
            addr = 0x30 + 4 * rng.randrange(4)
            data = rng.randrange(16) << 16
            wr = 1

        levels = sum(flt[n] << n for n in range(4))
        mon = levels | ((flt[tsel] ^ tinv) << 8)
        tick = (fdc & ((1 << fdiv) - 1)) == 0
        if tick:
            for n in range(4):
                if syn[n] == flt[n]:
                    fcnt[n] = 0
                elif fcnt[n] >= icf[n]:
                    flt[n] = syn[n]
                    fcnt[n] = 0
                else:
                    fcnt[n] += 1
        syn = first[:]
        first = [(pins >> n) & 1 for n in range(4)]
        fdc = (fdc + 1) & 7
        if wr and addr == 0:
            fdiv = (data >> 8) & 3
        elif wr and addr == 0x28:
            tsel = (data >> 4) & 3
            tinv = (data >> 3) & 1
        elif wr:
            icf[(addr - 0x30) // 4] = (data >> 16) & 15

        got = await b.step(addr, data, wr, wr, wr, pins)
        if addr == 0x24:
            assert got[0] == mon, (cycle, hex(got[0]), hex(mon))


@cocotb.test()
async def watchdog_and_set_priority(dut):
    b = Bench(dut)
    await b.reset()
    await b.wr(8, 0x2000)
    await b.wr(0x54, 1)  # WDV=0: timeout on every subsequent sample tick.
    got = await b.wr(4, 0x2000)
    assert got[2] == 0
    assert (await b.rd(4) & 0x2000) != 0
    await b.wr(0x54, 0)
    await b.wr(4, 0x2000)
    await b.idle(2)
    assert (await b.rd(4) & 0x2000) == 0
    assert int(dut.IRQ.value) == 0

    # Trigger activity prevents timeout, while a software trigger is not
    # a trigger edge and therefore is not watchdog activity.
    await b.wr(0x54, 1)
    await b.wr(4, 0x2000)
    await b.wr(0x10, 0x200)
    assert (await b.rd(4) & 0x2200) == 0x2200
