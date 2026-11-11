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
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    dut.PCLK.value = 0
    await Timer(5, unit="ns")
    dut.PRESETn.value = 1


async def edge(dut, addr=0, data=0, sel=0, enable=0, write=0, pins=0):
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.cap_i.value = pins
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    result = (
        int(dut.PRDATA.value),
        int(dut.pwm_o.value),
        int(dut.IRQ.value),
    )
    assert int(dut.PREADY.value) == 1
    dut.PCLK.value = 0
    return result


async def wr(dut, addr, data):
    return await edge(dut, addr, data, 1, 1, 1)


async def rd(dut, addr):
    return (await edge(dut, addr, 0, 1, 1, 0))[0]


class BaseModel:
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
        self.cm = [0, 0, 0, 0]
        self.ccr = [0, 0, 0, 0]
        self.ccra = [0, 0, 0, 0]
        self.mode = [0, 0, 0, 0]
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
            return self.cm[(a - 0x30) // 4]
        if 0x40 <= a <= 0x4C:
            return self.ccr[(a - 0x40) // 4]
        return 0

    def step(self, addr, data, sel, enable, write):
        a = addr & 0xFFC
        w = bool(sel and enable and write)
        old_read = self.read(addr)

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

        evt = data if w and a == 0x10 else 0
        restart = bool(evt & 0x100)
        tick = bool(cen and self.pcnt == self.psca)
        overflow = bool(tick and not direction and self.cnt == self.arra)
        underflow = bool(tick and direction and self.cnt == 0)
        end = overflow or underflow
        move = direction ^ (1 if end and cms else 0)
        period_end = bool(end and self.rcnt == 0)
        update = bool((period_end or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        rld = self.arr if load and arpe else self.arra

        matches = [False] * 4
        sets = evt & 15
        for n in range(4):
            cv = self.ccra[n ^ 1] if (self.cm[n] & 0x80 and move) else self.ccra[n]
            matches[n] = bool(tick and self.cnt == cv)
            if matches[n] and (cms == 0 or cms == 3 or
                               (cms == 1 and move) or
                               (cms == 2 and not move)):
                sets |= 1 << n
        if update and (period_end or not urs):
            sets |= 0x100
        if evt & 0x200:
            sets |= 0x200
        if evt & 0x400:
            sets |= 0x400

        next_irq = int(bool((sets if ctrl & 0x2000 else self.stat) & self.ien))
        next_pwm = 0
        for n in range(4):
            cm = self.cm[n]
            other = self.ref[n ^ 1]
            choice = (cm >> 8) & 3
            if choice == 0:
                out = self.ref[n]
            elif choice == 1:
                out = self.ref[n] & other
            elif choice == 2:
                out = self.ref[n] | other
            else:
                out = 1 - other
            if not (cm & 1):
                pin = 0
            elif not (self.brk & 8):
                pin = (self.brk >> (4 + n)) & 1
            else:
                pin = (1 - self.pol[n]) if out else self.pol[n]
            next_pwm |= pin << n

        next_ref = self.ref[:]
        for n in range(4):
            mode = self.mode[n]
            ref_event = matches[n] or bool(evt & (1 << (12 + n)))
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
                elif end and not cms:
                    pv = 1 - direction
                elif ref_event:
                    pv = move
                if pv is not None:
                    next_ref[n] = pv if mode == 6 else 1 - pv

        next_cnt = self.cnt
        if w and a == 0x14:
            next_cnt = data
        elif restart:
            next_cnt = 0 if cms or not direction else rld
        elif tick:
            if overflow:
                next_cnt = (self.cnt - 1) & 0xFFFFFFFF if cms else 0
            elif underflow:
                next_cnt = 1 if cms else rld
            elif direction:
                next_cnt = (self.cnt - 1) & 0xFFFFFFFF
            else:
                next_cnt = (self.cnt + 1) & 0xFFFFFFFF

        next_dir = direction
        if w and a == 0x00 and cms == 0:
            next_dir = (data >> 2) & 1
        elif restart and cms:
            next_dir = 0
        elif end and cms:
            next_dir ^= 1

        next_cen = cen
        if w and a == 0x00:
            next_cen = data & 1
        elif update and (ctrl & 2):
            next_cen = 0

        next_ldok = ldok
        if w and a == 0x00:
            next_ldok = (data >> 12) & 1
        elif update:
            next_ldok = 0

        next_ctrl = ctrl
        if w and a == 0x00:
            next_ctrl = data & 0x7FFB
        next_ctrl = (next_ctrl & ~0x1005) | next_cen | (next_dir << 2) | (next_ldok << 12)

        if restart:
            next_pcnt = 0
        elif cen:
            next_pcnt = 0 if self.pcnt == self.psca else (self.pcnt + 1) & 0xFFFF
        else:
            next_pcnt = self.pcnt

        if restart:
            next_rcnt = self.rcr
        elif end:
            next_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1
        else:
            next_rcnt = self.rcnt

        next_psca = self.psc if load else self.psca
        next_arra = self.arra
        if w and a == 0x1C and not arpe:
            next_arra = data
        elif load and arpe:
            next_arra = self.arr

        next_ccra = self.ccra[:]
        next_mode = self.mode[:]
        next_pol = self.pol[:]
        for n in range(4):
            if w and a == 0x40 + 4 * n and not (self.cm[n] & 8):
                next_ccra[n] = data
            elif load and (self.cm[n] & 8):
                next_ccra[n] = self.ccr[n]
            if w and a == 0x30 + 4 * n and not ocpe:
                next_mode[n] = (data >> 4) & 7
                next_pol[n] = (data >> 2) & 1
            elif load and ocpe:
                next_mode[n] = (self.cm[n] >> 4) & 7
                next_pol[n] = (self.cm[n] >> 2) & 1

        next_brk = self.brk
        if evt & 0x400:
            next_brk &= ~8
        elif w and a == 0x2C:
            next_brk = (data & 0xF0) | (self.brk & 8)
            if not (self.stat & 0x400):
                next_brk = (next_brk & ~8) | (data & 8)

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
        for n in range(4):
            if w and a == 0x30 + 4 * n:
                self.cm[n] = data & 0x7FFFFF
            if w and a == 0x40 + 4 * n:
                self.ccr[n] = data

        self.ctrl = next_ctrl
        self.cnt = next_cnt
        self.pcnt = next_pcnt
        self.rcnt = next_rcnt
        self.psca = next_psca
        self.arra = next_arra
        self.ccra = next_ccra
        self.mode = next_mode
        self.pol = next_pol
        self.ref = next_ref
        self.brk = next_brk
        self.pwm = next_pwm
        self.irq = next_irq
        return old_read, next_pwm, next_irq


@cocotb.test()
async def timebase_compare_and_bus(dut):
    await reset(dut)
    model = BaseModel()
    rng = Random(72451)

    async def run(addr=0, data=0, sel=0, enable=0, write=0):
        expected = model.step(addr, data, sel, enable, write)
        actual = await edge(dut, addr, data, sel, enable, write)
        assert actual == expected, (
            "addr=%08x data=%08x sel=%d enable=%d write=%d "
            "actual=%s expected=%s" %
            (addr, data, sel, enable, write, actual, expected)
        )

    async def put(addr, data):
        await run(addr, data, 1, 1, 1)

    await put(0x1C, 7)
    await put(0x18, 2)
    await put(0x20, 1)
    await put(0x40, 2)
    await put(0x44, 5)
    await put(0x30, 0x61)
    await put(0x34, 0x71)
    await put(0x2C, 8)
    await put(0x08, 0x7FFF)
    await put(0x10, 0x100)
    await put(0x00, 1)
    for i in range(120):
        await run([0x14, 0x04, 0x24, 0x00][i % 4])

    addresses = [
        0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C,
        0x20, 0x24, 0x2C, 0x30, 0x34, 0x38, 0x3C,
        0x40, 0x44, 0x48, 0x4C, 0x50, 0x54, 0x58, 0xFFC,
    ]
    for i in range(8000):
        a = rng.choice(addresses)
        a |= rng.randrange(4)
        if rng.randrange(4) == 0:
            a |= rng.randrange(1, 1 << 20) << 12
        base = a & 0xFFC
        sel = rng.randrange(2)
        enable = rng.randrange(2)
        write = rng.randrange(2)
        data = rng.getrandbits(32)
        if base == 0x00:
            data = rng.getrandbits(15)
        elif base == 0x10:
            data = rng.choice([0, 1, 2, 4, 8, 0x100, 0x200,
                               0x400, 0x1000, 0xA000, 0x110F])
        elif base in (0x14, 0x1C, 0x40, 0x44, 0x48, 0x4C):
            data = rng.choice([0, 1, 2, 3, 5, 7, 15, 0xFFFFFFFF, 0x80000000])
        elif base == 0x18:
            data = rng.randrange(5)
        elif base == 0x20:
            data = rng.randrange(4)
        elif base == 0x2C:
            data = rng.randrange(32) << 3
        elif 0x30 <= base <= 0x3C:
            data = (rng.randrange(2) | (rng.randrange(2) << 2) |
                    (rng.randrange(2) << 3) | (rng.randrange(8) << 4) |
                    (rng.randrange(2) << 7) | (rng.randrange(4) << 8))
        elif base == 0x54:
            # The independent watchdog is kept disabled in this model.
            data = 0
        await run(a, data, sel, enable, write)


@cocotb.test()
async def capture_fifo(dut):
    for channel in range(4):
        for overwrite in (0, 1):
            await reset(dut)
            cm = 0x30 + 4 * channel
            ccr = 0x40 + 4 * channel
            shift = 8 * channel
            flag = 1 << channel
            ovflag = 1 << (4 + channel)

            # Software captures work even with CCE clear.
            await wr(dut, cm, 2 | (overwrite << 20))
            values = [0x10203040 + 17 * channel + i for i in range(5)]
            for i in range(4):
                await wr(dut, 0x14, values[i])
                await wr(dut, 0x10, flag)
                caps = await rd(dut, 0x50)
                assert ((caps >> shift) & 7) == i + 1
            assert (await rd(dut, 0x04)) & flag

            await wr(dut, 0x14, values[4])
            await wr(dut, 0x10, flag)
            assert ((await rd(dut, 0x50)) >> shift) & 7 == 4
            assert (await rd(dut, 0x04)) & ovflag

            expected = values[1:] if overwrite else values[:4]
            for i, value in enumerate(expected):
                assert await rd(dut, ccr) == value
                assert ((await rd(dut, 0x50)) >> shift) & 7 == 3 - i
                flags = await rd(dut, 0x04)
                assert bool(flags & flag) == (i != 3)

            # An empty read does not move the pointer and clears CCF.
            await wr(dut, 0x10, flag)
            assert await rd(dut, ccr) == values[4]
            assert not ((await rd(dut, 0x04)) & flag)

            # CCR writes in capture mode are ignored and set PEF.
            await wr(dut, ccr, 0xDEADBEEF)
            assert (await rd(dut, 0x04)) & 0x4000
            await wr(dut, 0x04, 0x7FFF)
            assert (await rd(dut, 0x04)) == 0


@cocotb.test()
async def input_filter_and_registered_read(dut):
    await reset(dut)
    rng = Random(1827)
    first = 0
    syn = 0
    flt = 0
    counts = [0, 0, 0, 0]
    lengths = [0, 0, 0, 0]
    fdc = 0
    fdiv = 0
    pins = 0

    for i in range(3000):
        if rng.randrange(5) == 0:
            pins = rng.randrange(16)
        kind = rng.randrange(12)
        if kind == 0:
            new_fdiv = rng.randrange(4)
            addr = 0x00
            data = new_fdiv << 8
            sel, enable, write = 1, 1, 1
        elif kind < 5:
            n = rng.randrange(4)
            new_length = rng.randrange(16)
            addr = 0x30 + 4 * n
            data = new_length << 16
            sel, enable, write = 1, 1, 1
        else:
            addr = 0x24 | rng.randrange(4)
            data = 0
            sel, enable, write = 0, 0, 0

        expected_mon = flt | ((flt & 1) << 8)
        result = await edge(dut, addr, data, sel, enable, write, pins)
        if (addr & 0xFFC) == 0x24:
            if result[0] != expected_mon: print("MONMISMATCH i", i, result[0], expected_mon, "lengths", lengths, "icf", [int(getattr(dut, 'u_chan%d'%k).ccmr_q.value)>>16 & 15 for k in range(4)])
            assert result[0] == expected_mon

        if (fdc & ((1 << fdiv) - 1)) == 0:
            for n in range(4):
                s = (syn >> n) & 1
                f = (flt >> n) & 1
                if s == f:
                    counts[n] = 0
                elif counts[n] >= lengths[n]:
                    if s:
                        flt |= 1 << n
                    else:
                        flt &= ~(1 << n)
                    counts[n] = 0
                else:
                    counts[n] += 1
        fdc = (fdc + 1) & 7
        syn, first = first, pins
        if kind == 0:
            fdiv = new_fdiv
        elif kind < 5:
            lengths[n] = new_length


@cocotb.test()
async def lock_and_interrupt(dut):
    for level in (1, 2, 3):
        await reset(dut)
        await wr(dut, 0x30, 0x55)
        await wr(dut, 0x54, 0xA8)
        await wr(dut, 0x2C, (level << 8) | 0x58)
        await wr(dut, 0x2C, 0)
        assert (await rd(dut, 0x2C)) == ((level << 8) | 0x50)
        assert (await rd(dut, 0x04)) & 0x4000
        await wr(dut, 0x04, 0x7FFF)

        await wr(dut, 0x54, 0)
        assert (await rd(dut, 0x54)) & 0x1FFF == 0xA8
        assert (await rd(dut, 0x04)) & 0x4000
        await wr(dut, 0x04, 0x7FFF)

        await wr(dut, 0x30, 0)
        cm = await rd(dut, 0x30)
        if level == 1:
            assert cm == 0
            assert not ((await rd(dut, 0x04)) & 0x4000)
        elif level == 2:
            assert cm == 0x04
            assert (await rd(dut, 0x04)) & 0x4000
        else:
            assert cm == 0x54
            assert (await rd(dut, 0x04)) & 0x4000

    await reset(dut)
    await wr(dut, 0x08, 1)
    await wr(dut, 0x10, 1)
    # Level interrupt observes the old sticky flag.
    assert int(dut.IRQ.value) == 0
    await edge(dut)
    assert int(dut.IRQ.value) == 1
    assert await rd(dut, 0x0C) == 1
    await wr(dut, 0x04, 1)
    assert int(dut.IRQ.value) == 1
    await edge(dut)
    assert int(dut.IRQ.value) == 0

    await wr(dut, 0x00, 0x2000)
    await wr(dut, 0x10, 1)
    assert int(dut.IRQ.value) == 1
    await edge(dut)
    assert int(dut.IRQ.value) == 0
    # A second set event produces a pulse even though the flag is already set.
    await wr(dut, 0x10, 1)
    assert int(dut.IRQ.value) == 1
    await edge(dut)
    assert int(dut.IRQ.value) == 0
