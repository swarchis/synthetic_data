import cocotb
from cocotb.triggers import Timer
from random import Random


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.cap = 0

    async def init(self):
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
        for _ in range(3):
            await self.step()
        assert int(d.PRDATA.value) == 0
        assert int(d.pwm_o.value) == 0
        assert int(d.IRQ.value) == 0
        assert int(d.PREADY.value) == 1
        d.PRESETn.value = 1

    async def step(self, addr=0, data=0, sel=0, enable=0, write=0, cap=None):
        d = self.dut
        if cap is not None:
            self.cap = cap
        d.PSEL.value = sel
        d.PENABLE.value = enable
        d.PWRITE.value = write
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.cap_i.value = self.cap
        await Timer(5, unit="ns")
        d.PCLK.value = 1
        await Timer(5, unit="ns")
        result = int(d.PRDATA.value)
        assert int(d.PREADY.value) == 1
        d.PCLK.value = 0
        return result

    async def write(self, addr, data):
        return await self.step(addr, data, 1, 1, 1)

    async def read(self, addr):
        return await self.step(addr, 0, 1, 1, 0)

    async def idle(self, cycles=1):
        for _ in range(cycles):
            await self.step()


HIST=[]
FLAG=[]
@cocotb.test()
async def time_base_and_bus_model(dut):
    b = Bench(dut)
    await b.init()
    rng = Random(478231)

    ctrl = 0
    stat = 0
    ien = 0
    cnt = 0
    psc = 0
    psca = 0
    pcnt = 0
    arr = 0xFFFFFFFF
    arra = 0xFFFFFFFF
    rcr = 0
    rcnt = 0

    offsets = [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14,
               0x18, 0x1C, 0x20, 0x058, 0xFFC]

    for cycle in range(5000):
        addr = rng.choice(offsets)
        addr |= rng.randrange(4)
        addr |= rng.randrange(16) << 12
        reg = addr & 0xFFC
        sel = rng.randrange(5) != 0
        enable = rng.randrange(5) != 0
        write = rng.randrange(4) != 0

        if reg == 0x00:
            data = rng.randrange(1 << 15)
            # Exercise short periods and all update/preload controls frequently.
            data &= ~(3 << 8)
        elif reg == 0x04 or reg == 0x08:
            data = rng.randrange(1 << 15)
        elif reg == 0x10:
            data = rng.choice([0, 1, 2, 4, 8, 15, 0x100, 0x200,
                               0x300, 0x10F, 0x1000, 0xF000])
        elif reg == 0x14:
            data = rng.choice([0, 1, 2, 3, 4, 5, 7, 0xFFFFFFFF,
                               0xFFFFFFFE, 0x80000000])
        elif reg == 0x18:
            data = rng.choice([0, 0, 1, 2, 3, 5, 0xFFFF])
        elif reg == 0x1C:
            data = rng.choice([0, 1, 2, 3, 4, 5, 7, 0xFFFFFFFF])
        elif reg == 0x20:
            data = rng.choice([0, 0, 1, 2, 3, 255])
        else:
            data = rng.getrandbits(32)

        active_write = bool(sel and enable and write)
        wrctrl = active_write and reg == 0x00
        wrstat = active_write and reg == 0x04
        wrien = active_write and reg == 0x08
        wrevt = active_write and reg == 0x10
        wrcnt = active_write and reg == 0x14
        wrpsc = active_write and reg == 0x18
        wrarr = active_write and reg == 0x1C
        wrrcr = active_write and reg == 0x20

        cen = ctrl & 1
        opm = (ctrl >> 1) & 1
        direction = (ctrl >> 2) & 1
        cms = (ctrl >> 3) & 3
        arpe = (ctrl >> 5) & 1
        udis = (ctrl >> 6) & 1
        urs = (ctrl >> 7) & 1
        ldm = (ctrl >> 11) & 1
        ldok = (ctrl >> 12) & 1
        irqm = (ctrl >> 13) & 1

        tick = bool(cen and pcnt == psca)
        overflow = bool(tick and not direction and cnt == arra)
        underflow = bool(tick and direction and cnt == 0)
        boundary = overflow or underflow
        move = direction ^ int(bool(boundary and cms))
        period_end = bool(boundary and rcnt == 0)
        restart = bool(wrevt and (data & 0x100))
        update = bool((period_end or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        rld = arr if load and arpe else arra

        events = 0
        if tick and cnt == 0:
            if cms == 0 or cms == 3 or (cms == 1 and move) or (cms == 2 and not move):
                events |= 0xF
        if wrevt:
            events |= data & 0xF
            if data & 0x200:
                events |= 0x200
        if update and (period_end or not urs):
            events |= 0x100

        read_cnt = cnt
        if ctrl & 0x4000:
            read_cnt = (cnt & 0x7FFFFFFF) | ((stat & 0x100) << 23)
        values = {
            0x00: ctrl,
            0x04: stat,
            0x08: ien,
            0x0C: stat & ien,
            0x10: 0,
            0x14: read_cnt,
            0x18: psc,
            0x1C: arr,
            0x20: rcr,
            0x058: 0,
            0xFFC: 0,
        }
        expected_read = values[reg]
        expected_irq = int(bool((events if irqm else stat) & ien))

        pre = (cycle, hex(addr), hex(data), int(sel), int(enable), int(write), 'pre ctrl', hex(ctrl), 'cnt', cnt, 'pcnt', pcnt, 'psca', psca, 'arra', arra, 'rcnt', rcnt, 'stat', hex(stat))
        got = await b.step(addr, data, int(sel), int(enable), int(write))
        HIST.append(pre)
        if len(HIST) > 8: HIST.pop(0)
        dut_state = (int(dut.u_base.ctrl_q.value), int(dut.u_base.cnt_q.value))
        assert got == expected_read, (
            "cycle %d address %#x: PRDATA %#x expected %#x"
            % (cycle, addr, got, expected_read)
        )
        assert int(dut.IRQ.value) == expected_irq, "IRQ at cycle %d" % cycle

        newstat = stat
        if wrstat:
            newstat &= ~data
        newstat |= events
        stat = newstat & 0x7FFF
        if wrien:
            ien = data & 0x7FFF

        if wrcnt:
            cnt = data
        elif restart:
            cnt = 0 if cms or not direction else rld
        elif tick:
            if not direction:
                if overflow:
                    cnt = ((cnt - 1) & 0xFFFFFFFF) if cms else 0
                else:
                    cnt = (cnt + 1) & 0xFFFFFFFF
            else:
                if underflow:
                    cnt = 1 if cms else rld
                else:
                    cnt = (cnt - 1) & 0xFFFFFFFF

        if restart:
            pcnt = 0
        elif cen:
            pcnt = 0 if pcnt == psca else (pcnt + 1) & 0xFFFF

        if restart:
            rcnt = rcr
        elif boundary:
            rcnt = rcr if rcnt == 0 else rcnt - 1

        if wrarr and not arpe:
            arra = data
        elif load and arpe:
            arra = arr
        if load:
            psca = psc
        if wrpsc:
            psc = data & 0xFFFF
        if wrarr:
            arr = data
        if wrrcr:
            rcr = data & 0xFF

        if wrctrl:
            newdir = ((data >> 2) & 1) if cms == 0 else direction
            ctrl = (data & 0x7FFB) | (newdir << 2)
        else:
            if restart and cms:
                direction = 0
            elif boundary and cms:
                direction ^= 1
            ctrl = (ctrl & ~4) | (direction << 2)
            if update:
                ctrl &= ~0x1000
            if update and opm:
                ctrl &= ~1
        if (ctrl, cnt) != dut_state and not FLAG:
            FLAG.append(1)
            print("FIRSTDIV model", hex(ctrl), cnt, "dut", hex(dut_state[0]), dut_state[1])
            for h in HIST: print("H", h)


@cocotb.test()
async def input_filter_and_registered_read(dut):
    b = Bench(dut)
    await b.init()
    rng = Random(91123)
    first = [0, 0, 0, 0]
    syn = [0, 0, 0, 0]
    flt = [0, 0, 0, 0]
    fcnt = [0, 0, 0, 0]
    icf = [0, 0, 0, 0]
    fdiv = 0
    fdc = 0
    cap = 0

    for cycle in range(2200):
        action = rng.randrange(12)
        addr = 0x24
        data = 0
        sel = 0
        enable = 0
        write = 0
        if action == 0:
            cap = rng.randrange(16)
        elif action == 1:
            addr = 0
            data = rng.randrange(4) << 8
            sel = enable = write = 1
        elif action in (2, 3):
            n = rng.randrange(4)
            addr = 0x30 + 4 * n
            data = rng.randrange(16) << 16
            sel = enable = write = 1

        old_mon = sum(flt[n] << n for n in range(4)) | (flt[0] << 8)
        got = await b.step(addr, data, sel, enable, write, cap)
        if addr == 0x24:
            assert got == old_mon, (
                "filter cycle %d: MON %#x expected %#x" % (cycle, got, old_mon)
            )

        sample = (fdc & ((1 << fdiv) - 1)) == 0
        for n in range(4):
            if sample:
                if syn[n] == flt[n]:
                    fcnt[n] = 0
                elif fcnt[n] >= icf[n]:
                    flt[n] = syn[n]
                    fcnt[n] = 0
                else:
                    fcnt[n] += 1
            syn[n] = first[n]
            first[n] = (cap >> n) & 1
        fdc = (fdc + 1) & 7
        if write and addr == 0:
            fdiv = (data >> 8) & 3
        if write and 0x30 <= addr <= 0x3C:
            icf[(addr - 0x30) // 4] = (data >> 16) & 15


@cocotb.test()
async def capture_fifo_and_flags(dut):
    b = Bench(dut)
    await b.init()

    async def capture(n, value, level):
        await b.step(cap=(level << n))
        await b.idle(6)
        await b.write(0x14, value)
        await b.write(0x10, 1 << n)

    for n in range(4):
        ccmr = 0x30 + 4 * n
        ccr = 0x40 + 4 * n
        await b.write(ccmr, 2)
        await b.write(0x04, 0x7FFF)

        for i in range(4):
            await capture(n, 0x1000 * (n + 1) + i, i & 1)
            caps = await b.read(0x50)
            assert ((caps >> (8 * n)) & 7) == i + 1

        await capture(n, 0xDEADBEEF, 1)
        stat = await b.read(0x04)
        assert stat & (1 << n)
        assert stat & (1 << (n + 4))
        assert ((await b.read(0x50)) >> (8 * n)) & 7 == 4

        for i in range(4):
            caps = await b.read(0x50)
            byte = (caps >> (8 * n)) & 0xFF
            assert (byte & 7) == 4 - i
            assert ((byte >> 4) & 1) == (i & 1)
            assert (byte & 0x20) == 0
            assert await b.read(ccr) == 0x1000 * (n + 1) + i
            stat = await b.read(0x04)
            assert bool(stat & (1 << n)) == (i != 3)

        await b.write(ccr, 0xABCDEF01)
        assert (await b.read(0x04)) & 0x4000
        assert ((await b.read(0x50)) >> (8 * n)) & 7 == 0

        await b.write(0x04, 0x7FFF)
        await b.write(ccmr, 2 | (1 << 20))
        for i in range(5):
            await capture(n, 0x2000 * (n + 1) + i, 0)
        assert (await b.read(0x04)) & (1 << (n + 4))
        assert ((await b.read(0x50)) >> (8 * n)) & 7 == 4
        for i in range(1, 5):
            assert await b.read(ccr) == 0x2000 * (n + 1) + i
        assert ((await b.read(0x50)) >> (8 * n)) & 7 == 0

        await b.write(ccmr, 0)


@cocotb.test()
async def lock_and_register_masks(dut):
    b = Bench(dut)
    await b.init()

    # Unprotected registers, reserved bits, and address aliases.
    await b.write(0xABC00008 | 3, 0xFFFFFFFF)
    assert await b.read(0x08) == 0x7FFF
    await b.write(0x18, 0xFEDCBA98)
    assert await b.read(0xFFFFF019) == 0xBA98
    await b.write(0x20, 0x12345678)
    assert await b.read(0x20) == 0x78
    await b.write(0x28, 0xFFFFFFFF)
    assert await b.read(0x28) == 0x7FF
    assert await b.read(0x58) == 0
    assert await b.read(0xFFC) == 0

    for level in (1, 2, 3):
        dut.PRESETn.value = 0
        await Timer(2, unit="ns")
        assert int(dut.PRDATA.value) == 0
        assert int(dut.pwm_o.value) == 0
        assert int(dut.IRQ.value) == 0
        await b.step()
        dut.PRESETn.value = 1

        await b.write(0x54, 0x2A8)
        await b.write(0x2C, (level << 8) | 8)
        assert await b.read(0x2C) == (level << 8) | 8
        await b.write(0x2C, 0)
        assert await b.read(0x2C) == level << 8
        await b.write(0x54, 0)
        assert await b.read(0x54) == 0x2A8

        protected = 0
        if level >= 2:
            protected |= 1 << 2
        if level >= 3:
            protected |= (1 << 3) | (7 << 4) | (1 << 7) | (3 << 8)
        for n in range(4):
            await b.write(0x30 + 4 * n, 0xFFFFFFFF)
            assert await b.read(0x30 + 4 * n) == (0x7FFFFF & ~protected)
        assert (await b.read(0x04)) & 0x4000

        await b.write(0x04, 0x4000)
        assert not ((await b.read(0x04)) & 0x4000)
        # Rewriting the protected values as they stand is not a violation.
        value = 0x7FFFFF & ~protected
        await b.write(0x30, value)
        assert not ((await b.read(0x04)) & 0x4000)


@cocotb.test()
async def output_modes_and_break(dut):
    b = Bench(dut)
    await b.init()

    # Force-high and force-low references, polarity, and paired combinations.
    await b.write(0x30, 1 | (5 << 4))
    await b.write(0x34, 1 | (4 << 4))
    await b.write(0x38, 1 | (5 << 4) | (1 << 2))
    await b.write(0x3C, 1 | (4 << 4) | (1 << 2))
    await b.write(0x2C, 8)
    await b.idle(6)
    assert int(dut.pwm_o.value) == 0b1001
    assert ((await b.read(0x24)) >> 4) & 15 == 0b0101

    # Channel 0 uses NOT the paired reference; channel 1 uses OR.
    await b.write(0x30, 1 | (5 << 4) | (3 << 8))
    await b.write(0x34, 1 | (4 << 4) | (2 << 8))
    await b.idle(5)
    assert int(dut.pwm_o.value) == 0b1011

    # Toggle reference only on forced matches, not on software CCG.
    await b.write(0x30, 1 | (3 << 4))
    await b.write(0x10, 1)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1
    await b.write(0x10, 0x1000)
    await b.idle(3)
    assert not (int(dut.pwm_o.value) & 1)
    await b.write(0x10, 0x1000)
    await b.idle(3)
    assert int(dut.pwm_o.value) & 1

    # Software break disables MOE; idle levels apply with DTG=0.
    await b.write(0x2C, 8 | (0b0110 << 4))
    await b.write(0x10, 0x400)
    await b.idle(3)
    assert int(dut.pwm_o.value) == 0b0110
    assert (await b.read(0x04)) & 0x400
    assert not ((await b.read(0x2C)) & 8)
    await b.write(0x2C, 8 | (0b0110 << 4))
    assert not ((await b.read(0x2C)) & 8)
    await b.write(0x04, 0x400)
    await b.write(0x2C, 8 | (0b0110 << 4))
    await b.idle(4)
    assert int(dut.pwm_o.value) == 0b1011
