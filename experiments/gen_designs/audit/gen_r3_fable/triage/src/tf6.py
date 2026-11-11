import cocotb
from cocotb.triggers import Timer
from random import Random


async def reset(dut):
    dut.PCLK.value = 0
    dut.PRESETn.value = 1
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.cap_i.value = 0
    await Timer(2, unit="ns")
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    for unused in range(2):
        await cycle(dut)
    dut.PRESETn.value = 1
    await Timer(2, unit="ns")


async def cycle(dut, addr=0, data=0, sel=0, enable=0, write=0, cap=0):
    dut.PCLK.value = 0
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    dut.PADDR.value = addr
    dut.PWDATA.value = data & 0xFFFFFFFF
    dut.cap_i.value = cap
    await Timer(5, unit="ns")
    assert int(dut.PREADY.value) == 1
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    result = (int(dut.PRDATA.value), int(dut.pwm_o.value), int(dut.IRQ.value))
    dut.PCLK.value = 0
    return result


async def wr(dut, addr, data):
    await cycle(dut, addr, data, 1, 1, 1)


async def rd(dut, addr):
    result = await cycle(dut, addr, 0, 1, 1, 0)
    return result[0]


@cocotb.test()
async def register_and_reset_checks(dut):
    await reset(dut)
    resets = {
        0x00: 0, 0x04: 0, 0x08: 0, 0x0C: 0, 0x10: 0,
        0x14: 0, 0x18: 0, 0x1C: 0xFFFFFFFF, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0, 0x34: 0,
        0x38: 0, 0x3C: 0, 0x40: 0, 0x44: 0, 0x48: 0,
        0x4C: 0, 0x50: 0, 0x54: 0,
    }
    for addr in resets:
        assert await rd(dut, addr) == resets[addr], hex(addr)

    # Selection ignores both high address bits and the two low bits.
    await wr(dut, 0xA5A5000B, 0xFFFFD5A5)
    assert await rd(dut, 0xF0000008) == (0xFFFFD5A5 & 0x7FFF)
    await wr(dut, 0x1234501B, 0xABCDEF12)
    assert await rd(dut, 0x18) == 0xEF12
    await wr(dut, 0xFFFFFF23, 0xFEDCBA98)
    assert await rd(dut, 0x20) == 0x98
    await wr(dut, 0x28, 0xFFFFFFFF)
    assert await rd(dut, 0x28) == 0x7FF

    # Writes without both APB qualifiers must not take effect.
    await cycle(dut, 0x18, 0x1234, 1, 0, 1)
    await cycle(dut, 0x18, 0x5678, 0, 1, 1)
    assert await rd(dut, 0x18) == 0xEF12
    for addr in (0x58, 0x80, 0xFFC, 0x1000 + 0x58):
        await wr(dut, addr, 0xFFFFFFFF)
        assert await rd(dut, addr) == 0

    # PRDATA updates even with no selected APB transfer, and is registered.
    await cycle(dut, 0x18)
    assert int(dut.PRDATA.value) == 0xEF12
    dut.PADDR.value = 0x1C
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0xEF12
    result = await cycle(dut, 0x1C)
    assert result[0] == 0xFFFFFFFF

    # Reset is asynchronous, even with the clock held low.
    dut.PRESETn.value = 0
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await cycle(dut, 0x18, 0xFFFF, 1, 1, 1)
    assert int(dut.PRDATA.value) == 0
    dut.PRESETn.value = 1
    await Timer(2, unit="ns")
    assert await rd(dut, 0x18) == 0
    assert await rd(dut, 0x1C) == 0xFFFFFFFF


@cocotb.test()
async def randomized_timebase(dut):
    await reset(dut)
    rng = Random(732591)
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
    ccr = [0, 0, 0, 0]
    irq = 0
    addresses = [0x00, 0x04, 0x08, 0x0C, 0x10, 0x14,
                 0x18, 0x1C, 0x20, 0x40, 0x44, 0x48, 0x4C, 0x58]

    for step in range(6500):
        addr = rng.choice(addresses)
        sel = rng.randrange(5) != 0
        enable = rng.randrange(6) != 0
        write = rng.randrange(3) != 0
        data = rng.getrandbits(32)
        if addr == 0x00:
            # Exercise all time-base modes, including preload and update gating.
            data = rng.randrange(2) | (rng.randrange(2) << 1)
            data |= rng.randrange(2) << 2
            data |= rng.randrange(4) << 3
            data |= rng.randrange(2) << 5
            data |= rng.randrange(2) << 6
            data |= rng.randrange(2) << 7
            data |= rng.randrange(2) << 11
            data |= rng.randrange(2) << 12
            data |= rng.randrange(2) << 13
            data |= rng.randrange(2) << 14
        elif addr == 0x10:
            data = rng.choice([0, 1, 2, 4, 8, 15, 0x100, 0x10F,
                               0xF000, 0xFFFF0000])
        elif addr == 0x14:
            data = rng.choice([0, 1, 2, 3, 5, 8, 0xFFFFFFFF, 0x80000000])
        elif addr == 0x18:
            data = rng.choice([0, 1, 2, 3, 5, 0xFFFF])
        elif addr == 0x1C:
            data = rng.choice([0, 1, 2, 3, 5, 8, 0xFFFFFFFF])
        elif addr == 0x20:
            data = rng.choice([0, 0, 1, 2, 3, 255])
        elif addr in (0x40, 0x44, 0x48, 0x4C):
            data = rng.choice([0, 1, 2, 3, 5, 8, 0xFFFFFFFF])

        busaddr = addr | rng.randrange(4) | (rng.randrange(16) << 12)
        active_write = bool(sel and enable and write)
        waddr = addr if active_write else -1

        read_values = {
            0x00: ctrl, 0x04: stat, 0x08: ien, 0x0C: stat & ien,
            0x10: 0, 0x14: ((cnt & 0x7FFFFFFF) | ((stat & 0x100) << 23))
            if ctrl & 0x4000 else cnt,
            0x18: psc, 0x1C: arr, 0x20: rcr,
            0x40: ccr[0], 0x44: ccr[1], 0x48: ccr[2],
            0x4C: ccr[3], 0x58: 0,
        }
        expected_read = read_values[addr]

        cen = ctrl & 1
        opm = (ctrl >> 1) & 1
        direction = (ctrl >> 2) & 1
        cms = (ctrl >> 3) & 3
        arpe = (ctrl >> 5) & 1
        udis = (ctrl >> 6) & 1
        urs = (ctrl >> 7) & 1
        ldm = (ctrl >> 11) & 1
        ldok = (ctrl >> 12) & 1
        tick = bool(cen and pcnt == psca)
        overflow = bool(tick and not direction and cnt == arra)
        underflow = bool(tick and direction and cnt == 0)
        boundary = overflow or underflow
        move = direction ^ int(bool(boundary and cms))
        period_end = bool(boundary and rcnt == 0)
        restart = bool(waddr == 0x10 and data & 0x100)
        update = bool((period_end or restart) and not udis)
        load = bool(update and (not ldm or ldok))
        reload_value = arr if load and arpe else arra

        setbits = 0
        if tick:
            for n in range(4):
                if cnt == ccr[n]:
                    if cms == 0 or cms == 3 or (cms == 1 and move) or (cms == 2 and not move):
                        setbits |= 1 << n
        if waddr == 0x10:
            setbits |= data & 15
        if update and (period_end or not urs):
            setbits |= 0x100

        if ctrl & 0x2000:
            next_irq = int(bool(setbits & ien))
        else:
            next_irq = int(bool(stat & ien))

        next_stat = stat
        if waddr == 0x04:
            next_stat &= ~data
        next_stat = (next_stat | setbits) & 0x7FFF

        next_cnt = cnt
        if waddr == 0x14:
            next_cnt = data
        elif restart:
            next_cnt = 0 if cms or not direction else reload_value
        elif tick:
            if overflow:
                next_cnt = (cnt - 1) & 0xFFFFFFFF if cms else 0
            elif underflow:
                next_cnt = 1 if cms else reload_value
            elif direction:
                next_cnt = (cnt - 1) & 0xFFFFFFFF
            else:
                next_cnt = (cnt + 1) & 0xFFFFFFFF

        next_pcnt = pcnt
        if restart:
            next_pcnt = 0
        elif cen:
            next_pcnt = 0 if pcnt == psca else (pcnt + 1) & 0xFFFF

        next_rcnt = rcnt
        if restart:
            next_rcnt = rcr
        elif boundary:
            next_rcnt = rcr if rcnt == 0 else rcnt - 1

        next_ctrl = ctrl
        if waddr == 0x00:
            next_ctrl = data & 0x7FFB
            if cms == 0:
                next_ctrl |= data & 4
            else:
                next_ctrl |= ctrl & 4
        else:
            if restart and cms:
                next_ctrl &= ~4
            elif boundary and cms:
                next_ctrl ^= 4
            if update and opm:
                next_ctrl &= ~1
            if update:
                next_ctrl &= ~0x1000

        next_arra = arra
        if waddr == 0x1C and not arpe:
            next_arra = data
        elif load and arpe:
            next_arra = arr
        next_psca = psc if load else psca

        result = await cycle(dut, busaddr, data, int(sel), int(enable), int(write))
        assert result[0] == expected_read, (
            "PRDATA step %d addr %x got %x expected %x" %
            (step, addr, result[0], expected_read)
        )
        assert result[1] == 0, "disabled outputs"
        assert result[2] == next_irq, "IRQ step %d" % step

        ctrl, stat, cnt = next_ctrl, next_stat, next_cnt
        pcnt, rcnt, arra, psca, irq = next_pcnt, next_rcnt, next_arra, next_psca, next_irq
        if waddr == 0x08:
            ien = data & 0x7FFF
        if waddr == 0x18:
            psc = data & 0xFFFF
        if waddr == 0x1C:
            arr = data
        if waddr == 0x20:
            rcr = data & 0xFF
        if waddr in (0x40, 0x44, 0x48, 0x4C):
            ccr[(waddr - 0x40) // 4] = data


@cocotb.test()
async def capture_fifo_and_flags(dut):
    for n in range(4):
        for overwrite in (0, 1):
            await reset(dut)
            cm = 0x30 + 4 * n
            cr = 0x40 + 4 * n
            bit = 1 << n
            await wr(dut, cm, 2 | (overwrite << 20))
            # Software capture does not require CCE.
            for value in (11, 22, 33, 44):
                await wr(dut, 0x14, value)
                await wr(dut, 0x10, bit)
            caps = await rd(dut, 0x50)
            assert ((caps >> (8 * n)) & 7) == 4
            assert await rd(dut, 0x04) == bit

            await wr(dut, 0x14, 55)
            await wr(dut, 0x10, bit)
            assert await rd(dut, 0x04) == (bit | (bit << 4))
            assert ((await rd(dut, 0x50) >> (8 * n)) & 7) == 4
            expected = [22, 33, 44, 55] if overwrite else [11, 22, 33, 44]
            for index in range(4):
                assert await rd(dut, cr) == expected[index]
                assert ((await rd(dut, 0x50) >> (8 * n)) & 7) == 3 - index
                flags = await rd(dut, 0x04)
                assert bool(flags & bit) == (index != 3)
                assert flags & (bit << 4)

            # Writes to CCR in capture mode are violations, not FIFO writes.
            await wr(dut, cr, 0xDEADBEEF)
            assert await rd(dut, 0x04) == ((bit << 4) | 0x4000)
            await wr(dut, 0x04, 0x7FFF)
            assert await rd(dut, 0x04) == 0
            await wr(dut, 0x14, 1234)
            await wr(dut, 0x10, bit)
            assert await rd(dut, cr) == 1234
            assert await rd(dut, 0x04) == 0


@cocotb.test()
async def input_filter_model(dut):
    await reset(dut)
    rng = Random(45781)
    first = 0
    syn = 0
    flt = 0
    fcnt = [0, 0, 0, 0]
    icf = [0, 0, 0, 0]
    fdc = 0
    fdiv = 0
    smc = 0
    cap = 0
    for step in range(2400):
        if step % 37 == 0:
            cap = rng.randrange(16)
        addr = 0x24
        data = 0
        write = 0
        if step % 79 == 5:
            addr = 0x00
            data = rng.randrange(4) << 8
            write = 1
        elif step % 53 == 3:
            addr = 0x30 + 4 * rng.randrange(4)
            data = rng.randrange(16) << 16
            write = 1
        elif step % 101 == 7:
            addr = 0x28
            data = (rng.randrange(4) << 4) | (rng.randrange(2) << 3)
            write = 1

        trgl = ((flt >> ((smc >> 4) & 3)) & 1) ^ ((smc >> 3) & 1)
        expected_mon = flt | (trgl << 8)
        sample = (fdc & ((1 << fdiv) - 1)) == 0
        next_flt = flt
        if sample:
            for n in range(4):
                s = (syn >> n) & 1
                f = (flt >> n) & 1
                if s == f:
                    fcnt[n] = 0
                elif fcnt[n] >= icf[n]:
                    next_flt = (next_flt & ~(1 << n)) | (s << n)
                    fcnt[n] = 0
                else:
                    fcnt[n] += 1

        result = await cycle(dut, addr, data, write, write, write, cap)
        if addr == 0x24:
            assert result[0] == expected_mon, (
                "filter step %d got %x expected %x" % (step, result[0], expected_mon)
            )
        assert result[1] == 0
        flt = next_flt
        syn, first = first, cap
        fdc = (fdc + 1) & 7
        if write and addr == 0x00:
            fdiv = (data >> 8) & 3
        if write and addr == 0x28:
            smc = data & 0x7FF
        if write and 0x30 <= addr <= 0x3C:
            icf[(addr - 0x30) // 4] = (data >> 16) & 15


@cocotb.test()
async def output_reference_and_deadtime(dut):
    await reset(dut)
    rng = Random(23987)
    cm = [0, 0, 0, 0]
    ref = [0, 0, 0, 0]
    dtc = [0, 0, 0, 0]
    ofc = 0
    brk = 0

    for step in range(3000):
        addr = 0x24
        data = 0
        write = 0
        choice = rng.randrange(10)
        if choice < 4:
            n = rng.randrange(4)
            addr = 0x30 + 4 * n
            data = rng.randrange(2) | (rng.randrange(2) << 2)
            data |= rng.randrange(6) << 4
            data |= rng.randrange(4) << 8
            write = 1
        elif choice == 4:
            addr = 0x2C
            data = (rng.randrange(2) << 3) | (rng.randrange(16) << 4)
            data |= rng.randrange(6) << 10
            write = 1
        elif choice < 7:
            addr = 0x10
            data = rng.randrange(16) << 12
            write = 1

        dtg = (brk >> 10) & 15
        moe = (brk >> 3) & 1
        outs = [0, 0, 0, 0]
        for n in range(4):
            paired = n ^ 1
            ocx = (cm[n] >> 8) & 3
            if ocx == 0:
                outs[n] = ref[n]
            elif ocx == 1:
                outs[n] = ref[n] & ref[paired]
            elif ocx == 2:
                outs[n] = ref[n] | ref[paired]
            else:
                outs[n] = 1 - ref[paired]

        expected_pwm = 0
        next_ref = ref[:]
        next_dtc = dtc[:]
        for n in range(4):
            pol = (cm[n] >> 2) & 1
            if not (cm[n] & 1):
                pin = 0
            elif not moe and ofc < dtg:
                pin = pol
            elif not moe:
                pin = (brk >> (4 + n)) & 1
            elif outs[n] and dtc[n] >= dtg:
                pin = 1 - pol
            else:
                pin = pol
            expected_pwm |= pin << n

            if not outs[n]:
                next_dtc[n] = 0
            elif dtc[n] < dtg:
                next_dtc[n] += 1

            mode = (cm[n] >> 4) & 7
            forced = bool(write and addr == 0x10 and data & (1 << (12 + n)))
            if mode == 1 and forced:
                next_ref[n] = 1
            elif mode == 2 and forced:
                next_ref[n] = 0
            elif mode == 3 and forced:
                next_ref[n] ^= 1
            elif mode == 4:
                next_ref[n] = 0
            elif mode == 5:
                next_ref[n] = 1

        next_ofc = 0 if moe else min(ofc + 1, dtg) if ofc < dtg else ofc
        expected_mon = sum(ref[n] << (4 + n) for n in range(4))
        result = await cycle(dut, addr, data, write, write, write)
        assert result[1] == expected_pwm, (
            "output step %d got %x expected %x" % (step, result[1], expected_pwm)
        )
        if addr == 0x24:
            assert result[0] == expected_mon
        ref, dtc, ofc = next_ref, next_dtc, next_ofc
        if write and 0x30 <= addr <= 0x3C:
            cm[(addr - 0x30) // 4] = data
        if write and addr == 0x2C:
            brk = data


@cocotb.test()
async def lock_break_and_interrupt(dut):
    await reset(dut)
    await wr(dut, 0x08, 0x400)
    await wr(dut, 0x2C, 0x08)
    assert await rd(dut, 0x2C) == 0x08
    await wr(dut, 0x10, 0x400)
    assert await rd(dut, 0x04) == 0x400
    assert await rd(dut, 0x2C) == 0
    assert int(dut.IRQ.value) == 1
    # BIF inhibits software re-enabling MOE until cleared.
    await wr(dut, 0x2C, 0x08)
    assert await rd(dut, 0x2C) == 0
    await wr(dut, 0x04, 0x400)
    await cycle(dut)
    assert int(dut.IRQ.value) == 0
    await wr(dut, 0x2C, 0x08)
    assert await rd(dut, 0x2C) == 0x08

    for level in (1, 2, 3):
        await reset(dut)
        await wr(dut, 0x30, 0x00000005)
        await wr(dut, 0x2C, level << 8)
        await wr(dut, 0x2C, 0x007CFCF7)
        # All BRK fields except MOE are frozen.
        assert await rd(dut, 0x2C) == ((level << 8) | 0)
        assert await rd(dut, 0x04) & 0x4000
        await wr(dut, 0x04, 0x4000)
        await wr(dut, 0x54, 0x1FFF)
        assert await rd(dut, 0x54) == 0
        assert await rd(dut, 0x04) & 0x4000
        await wr(dut, 0x04, 0x4000)

        await wr(dut, 0x30, 0x000003F8)
        value = await rd(dut, 0x30)
        if level == 1:
            assert value == 0x3F8
            assert (await rd(dut, 0x04) & 0x4000) == 0
        elif level == 2:
            assert value == 0x3FC
            assert await rd(dut, 0x04) & 0x4000
        else:
            # POL, CCPE, OCM, ASY and OCX retain their old values.
            assert value == 0x004
            assert await rd(dut, 0x04) & 0x4000
