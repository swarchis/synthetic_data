import cocotb
from cocotb.triggers import Timer
from random import Random


async def tick(dut, addr=0, data=0, sel=0, enable=0, write=0, cap=None):
    dut.PCLK.value = 0
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    dut.PSEL.value = sel
    dut.PENABLE.value = enable
    dut.PWRITE.value = write
    if cap is not None:
        dut.cap_i.value = cap
    await Timer(5, unit="ns")
    dut.PCLK.value = 1
    await Timer(5, unit="ns")
    assert int(dut.PREADY.value) == 1
    return int(dut.PRDATA.value)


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
    await tick(dut)
    await tick(dut)
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    dut.PRESETn.value = 1
    await Timer(2, unit="ns")


async def wr(dut, addr, data):
    await tick(dut, addr, data, 1, 1, 1)


async def rd(dut, addr):
    return await tick(dut, addr, 0, 1, 1, 0)


async def idle(dut, cycles=1, cap=None):
    for unused in range(cycles):
        await tick(dut, cap=cap)


@cocotb.test()
async def bus_and_reset(dut):
    await reset(dut)

    resets = {
        0x00: 0, 0x04: 0, 0x08: 0, 0x0C: 0, 0x10: 0,
        0x14: 0, 0x18: 0, 0x1C: 0xFFFFFFFF, 0x20: 0,
        0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0, 0x34: 0,
        0x38: 0, 0x3C: 0, 0x40: 0, 0x44: 0, 0x48: 0,
        0x4C: 0, 0x50: 0, 0x54: 0, 0x58: 0, 0xFFC: 0,
    }
    for addr in resets:
        assert await rd(dut, addr) == resets[addr]

    await wr(dut, 0x1008 | 3, 0xFFFFA55A)
    assert await rd(dut, 0xF0000008 | 1) == 0x255A

    # Address alone drives the registered read mux, without an APB transfer.
    value = await tick(dut, 0x1C, sel=0, enable=0, write=1)
    assert value == 0xFFFFFFFF
    dut.PCLK.value = 0
    dut.PADDR.value = 0x08
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0xFFFFFFFF
    dut.PCLK.value = 1
    await Timer(2, unit="ns")
    assert int(dut.PRDATA.value) == 0x255A

    # Setup-only, deselected and read cycles do not perform writes.
    await tick(dut, 0x18, 0x1234, 1, 0, 1)
    await tick(dut, 0x18, 0x1234, 0, 1, 1)
    await tick(dut, 0x18, 0x1234, 1, 1, 0)
    assert await rd(dut, 0x18) == 0

    masks = [
        (0x18, 0xFFFF), (0x20, 0xFF), (0x28, 0x7FF),
        (0x30, 0x7FFFFF), (0x34, 0x7FFFFF),
        (0x38, 0x7FFFFF), (0x3C, 0x7FFFFF),
    ]
    for addr, mask in masks:
        await wr(dut, addr, 0xFFFFFFFF)
        assert await rd(dut, addr) == mask

    await wr(dut, 0x14, 0x87654321)
    await wr(dut, 0x1C, 0x12345678)
    await wr(dut, 0x40, 0xA5A55A5A)
    assert await rd(dut, 0x14) == 0x87654321
    assert await rd(dut, 0x1C) == 0x12345678
    assert await rd(dut, 0x40) == 0xA5A55A5A

    # Asynchronous reset must act without another rising clock edge.
    dut.PCLK.value = 0
    dut.PRESETn.value = 0
    await Timer(3, unit="ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await tick(dut, 0x1C, 0, 1, 1, 0)
    assert int(dut.PRDATA.value) == 0
    dut.PRESETn.value = 1
    await Timer(2, unit="ns")
    assert await rd(dut, 0x1C) == 0xFFFFFFFF
    assert await rd(dut, 0x08) == 0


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
        if addr == 0x24:
            result = 0
            for n in range(4):
                result |= self.ref[n] << (n + 4)
            return result
        if addr == 0x2C:
            return self.brk
        if 0x30 <= addr <= 0x3C:
            return self.ccmr[(addr - 0x30) // 4]
        if 0x40 <= addr <= 0x4C:
            return self.ccr[(addr - 0x40) // 4]
        return 0

    def edge(self, addr, data, sel, enable, write):
        a = addr & 0xFFC
        old_read = self.read(addr)
        w = bool(sel and enable and write)
        evt = data if w and a == 0x10 else 0
        oldctrl = self.ctrl
        cms = (oldctrl >> 3) & 3
        direction = (oldctrl >> 2) & 1
        cen = oldctrl & 1
        arpe = (oldctrl >> 5) & 1
        ocpe = (oldctrl >> 10) & 1
        tick_count = bool(cen and self.pcnt == self.psca)
        overflow = bool(tick_count and not direction and self.cnt == self.arra)
        underflow = bool(tick_count and direction and self.cnt == 0)
        boundary = overflow or underflow
        move = direction ^ int(bool(boundary and cms))
        period = bool(boundary and self.rcnt == 0)
        restart = bool(evt & 0x100)
        update = bool((period or restart) and not (oldctrl & 0x40))
        load = bool(update and (not (oldctrl & 0x800) or (oldctrl & 0x1000)))
        rld = self.arr if load and arpe else self.arra

        matches = []
        ref_events = []
        setbits = evt & 15
        if evt & 0x200:
            setbits |= 0x200
        if update and (period or not (oldctrl & 0x80)):
            setbits |= 0x100
        for n in range(4):
            paired = n ^ 1
            cv = self.ccra[paired] if (self.ccmr[n] & 0x80 and move) else self.ccra[n]
            match = bool(tick_count and self.cnt == cv)
            matches.append(match)
            ref_events.append(bool(match or (evt & (1 << (12 + n)))))
            if match and (cms == 0 or cms == 3 or
                          (cms == 1 and move) or (cms == 2 and not move)):
                setbits |= 1 << n

        # IRQ uses old flags in level mode, but current set events in pulse mode.
        if oldctrl & 0x2000:
            next_irq = int(bool(setbits & self.ien))
        else:
            next_irq = int(bool(self.stat & self.ien))

        next_pwm = 0
        for n in range(4):
            paired = n ^ 1
            ocx = (self.ccmr[n] >> 8) & 3
            if ocx == 0:
                out = self.ref[n]
            elif ocx == 1:
                out = self.ref[n] & self.ref[paired]
            elif ocx == 2:
                out = self.ref[n] | self.ref[paired]
            else:
                out = 1 - self.ref[paired]
            if not (self.ccmr[n] & 1):
                pin = 0
            elif not (self.brk & 8):
                pin = (self.brk >> (4 + n)) & 1
            elif out:
                pin = 1 - self.pola[n]
            else:
                pin = self.pola[n]
            next_pwm |= pin << n

        next_ref = self.ref[:]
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
            elif mode == 6 or mode == 7:
                pwm_event = False
                pv = 0
                if restart:
                    pwm_event = True
                    pv = int(bool(cms or not direction))
                elif boundary and cms == 0:
                    pwm_event = True
                    pv = 1 - direction
                elif ref_events[n]:
                    pwm_event = True
                    pv = move
                if pwm_event:
                    next_ref[n] = pv if mode == 6 else 1 - pv

        next_ctrl = oldctrl
        if w and a == 0:
            # Old CMS determines whether DIR is writable.
            next_ctrl = data & 0x7FFF
            if cms:
                next_ctrl = (next_ctrl & ~4) | (oldctrl & 4)
        else:
            if update:
                next_ctrl &= ~0x1000
            if update and (oldctrl & 2):
                next_ctrl &= ~1
            if restart and cms:
                next_ctrl &= ~4
            elif boundary and cms:
                next_ctrl ^= 4

        if w and a == 0x14:
            next_cnt = data
        elif restart:
            next_cnt = 0 if cms or not direction else rld
        elif tick_count:
            if overflow:
                next_cnt = (self.cnt - 1) & 0xFFFFFFFF if cms else 0
            elif underflow:
                next_cnt = 1 if cms else rld
            elif direction:
                next_cnt = (self.cnt - 1) & 0xFFFFFFFF
            else:
                next_cnt = (self.cnt + 1) & 0xFFFFFFFF
        else:
            next_cnt = self.cnt

        if restart:
            next_pcnt = 0
            next_rcnt = self.rcr
        else:
            next_pcnt = self.pcnt
            if cen:
                next_pcnt = 0 if tick_count else (self.pcnt + 1) & 0xFFFF
            next_rcnt = self.rcnt
            if boundary:
                next_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1

        next_psca = self.psc if load else self.psca
        next_arra = self.arra
        if w and a == 0x1C and not arpe:
            next_arra = data
        elif load and arpe:
            next_arra = self.arr

        next_ccra = self.ccra[:]
        next_ocma = self.ocma[:]
        next_pola = self.pola[:]
        for n in range(4):
            if w and a == 0x40 + 4 * n and not (self.ccmr[n] & 8):
                next_ccra[n] = data
            elif load and (self.ccmr[n] & 8):
                next_ccra[n] = self.ccr[n]
            if w and a == 0x30 + 4 * n and not ocpe:
                next_ocma[n] = (data >> 4) & 7
                next_pola[n] = (data >> 2) & 1
            elif load and ocpe:
                next_ocma[n] = (self.ccmr[n] >> 4) & 7
                next_pola[n] = (self.ccmr[n] >> 2) & 1

        clear = data if w and a == 4 else 0
        self.stat = (self.stat & ~clear) | setbits
        if w:
            if a == 8:
                self.ien = data & 0x7FFF
            elif a == 0x18:
                self.psc = data & 0xFFFF
            elif a == 0x1C:
                self.arr = data
            elif a == 0x20:
                self.rcr = data & 0xFF
            elif a == 0x2C:
                self.brk = data & 0xF8
            elif 0x30 <= a <= 0x3C:
                self.ccmr[(a - 0x30) // 4] = data & 0x7FFFFF
            elif 0x40 <= a <= 0x4C:
                self.ccr[(a - 0x40) // 4] = data

        self.ctrl = next_ctrl
        self.cnt = next_cnt
        self.pcnt = next_pcnt
        self.rcnt = next_rcnt
        self.psca = next_psca
        self.arra = next_arra
        self.ccra = next_ccra
        self.ocma = next_ocma
        self.pola = next_pola
        self.ref = next_ref
        self.pwm = next_pwm
        self.irq = next_irq
        return old_read


HIST=[]
FLAG=[]
@cocotb.test()
async def randomized_timebase_and_compare(dut):
    await reset(dut)
    rng = Random(77123)
    model = TimeModel()

    async def run(addr=0, data=0, sel=0, enable=0, write=0):
        pre = (hex(model.ctrl), model.cnt, model.pcnt, model.psca, model.arra, model.rcnt)
        expected = model.edge(addr, data, sel, enable, write)
        actual = await tick(dut, addr, data, sel, enable, write)
        HIST.append((hex(addr), hex(data), sel, enable, write, 'pre', pre, 'post m', hex(model.ctrl), model.cnt, 'dut', hex(int(dut.u_base.ctrl_q.value)), int(dut.u_base.cnt_q.value)))
        if len(HIST) > 12: HIST.pop(0)
        if (model.ctrl != int(dut.u_base.ctrl_q.value) or model.cnt != int(dut.u_base.cnt_q.value)) and not FLAG:
            FLAG.append(1)
            print("FIRSTDIV")
            for h in HIST: print("H", h)
        assert actual == expected, (
            "read addr=%x expected=%x actual=%x" % (addr, expected, actual)
        )
        assert int(dut.pwm_o.value) == model.pwm
        assert int(dut.IRQ.value) == model.irq

    # Establish a short period and four distinct compare modes.
    for addr, data in [
        (0x1C, 7), (0x20, 1), (0x18, 1),
        (0x40, 2), (0x44, 4), (0x48, 6), (0x4C, 0),
        (0x30, 0x61), (0x34, 0x31), (0x38, 0x71), (0x3C, 0x51),
        (0x2C, 8), (8, 0x7FFF), (0x10, 0x100), (0, 1),
    ]:
        await run(addr, data, 1, 1, 1)

    for k in range(7000):
        choice = rng.randrange(100)
        addr = 0
        data = 0
        sel = 0
        enable = 0
        write = 0
        if choice < 15:
            addr = rng.choice([0, 4, 8, 12, 0x10, 0x14, 0x18, 0x1C,
                               0x20, 0x24, 0x2C, 0x30, 0x34, 0x38,
                               0x3C, 0x40, 0x44, 0x48, 0x4C, 0x58])
            sel, enable = 1, 1
        elif choice < 42:
            sel, enable, write = 1, 1, 1
            kind = rng.randrange(10)
            if kind == 0:
                addr = 0
                data = rng.randrange(0x8000)
            elif kind == 1:
                addr = 0x10
                data = rng.choice([0x100, 0x200, 1, 2, 4, 8, 15,
                                   0x1000, 0x2000, 0x4000, 0x8000,
                                   0xF000, 0x103, 0])
            elif kind == 2:
                addr = 0x14
                data = rng.choice([0, 1, 2, 3, 5, 7, 9, 0xFFFFFFFF])
            elif kind == 3:
                addr = 0x1C
                data = rng.randrange(1, 10)
            elif kind == 4:
                addr = 0x18
                data = rng.randrange(4)
            elif kind == 5:
                addr = 0x20
                data = rng.randrange(4)
            elif kind == 6:
                addr = 0x30 + 4 * rng.randrange(4)
                data = (rng.randrange(4) << 8) | (rng.randrange(2) << 7)
                data |= (rng.randrange(8) << 4) | (rng.randrange(2) << 3)
                data |= (rng.randrange(2) << 2) | rng.randrange(2)
            elif kind == 7:
                addr = 0x40 + 4 * rng.randrange(4)
                data = rng.randrange(10)
            elif kind == 8:
                addr = rng.choice([4, 8])
                data = rng.randrange(0x8000)
            else:
                addr = 0x2C
                data = (rng.randrange(16) << 4) | (rng.randrange(2) << 3)
        else:
            addr = rng.choice([0, 4, 8, 12, 0x14, 0x1C, 0x24, 0x30, 0x40])
            if choice < 47:
                sel, enable, write = 1, 0, 1
                data = rng.getrandbits(32)
        addr |= rng.choice([0, 1, 2, 3, 0x1000, 0x80000000])
        await run(addr, data, sel, enable, write)


@cocotb.test()
async def filter_and_trigger_level(dut):
    await reset(dut)
    rng = Random(91231)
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

    for k in range(2200):
        addr = 0x24
        data = 0
        write = 0
        if rng.randrange(8) == 0:
            pins = rng.randrange(16)
        action = rng.randrange(16)
        if action == 0:
            addr = 0
            data = rng.randrange(4) << 8
            write = 1
        elif action == 1:
            addr = 0x28
            data = (rng.randrange(4) << 4) | (rng.randrange(2) << 3)
            write = 1
        elif action < 6:
            n = rng.randrange(4)
            addr = 0x30 + 4 * n
            data = rng.randrange(16) << 16
            write = 1

        expected_mon = sum(flt[n] << n for n in range(4))
        expected_mon |= (flt[tsel] ^ tinv) << 8
        sample = (fdc & ((1 << fdiv) - 1)) == 0
        next_flt = flt[:]
        next_fcnt = fcnt[:]
        if sample:
            for n in range(4):
                if syn[n] == flt[n]:
                    next_fcnt[n] = 0
                elif fcnt[n] >= icf[n]:
                    next_flt[n] = syn[n]
                    next_fcnt[n] = 0
                else:
                    next_fcnt[n] = fcnt[n] + 1
        next_syn = first[:]
        next_first = [(pins >> n) & 1 for n in range(4)]
        value = await tick(dut, addr, data, 1, 1, write, pins)
        if addr == 0x24:
            assert value == expected_mon, (
                "filter cycle %d expected=%x got=%x" % (k, expected_mon, value)
            )
        flt, fcnt, syn, first = next_flt, next_fcnt, next_syn, next_first
        fdc = (fdc + 1) & 7
        if write and addr == 0:
            fdiv = (data >> 8) & 3
        elif write and addr == 0x28:
            tsel = (data >> 4) & 3
            tinv = (data >> 3) & 1
        elif write:
            icf[(addr - 0x30) // 4] = (data >> 16) & 15


@cocotb.test()
async def capture_fifo_and_flags(dut):
    await reset(dut)
    await wr(dut, 0x30, 2)  # Capture mode; software capture does not need CCE.

    for value in [11, 22, 33, 44]:
        await wr(dut, 0x14, value)
        await wr(dut, 0x10, 1)
    assert (await rd(dut, 0x50) & 0x37) == 4
    assert (await rd(dut, 4) & 0x11) == 1

    # Full, overwrite disabled: the fifth capture is lost.
    await wr(dut, 0x14, 55)
    await wr(dut, 0x10, 1)
    assert (await rd(dut, 4) & 0x11) == 0x11
    for i, value in enumerate([11, 22, 33, 44]):
        assert await rd(dut, 0x40) == value
        assert (await rd(dut, 0x50) & 7) == 3 - i
        stat = await rd(dut, 4)
        assert bool(stat & 1) == (i != 3)
    assert (await rd(dut, 4) & 0x10) == 0x10

    # An empty read has no pop and clears the channel flag.
    await rd(dut, 0x40)
    assert (await rd(dut, 0x50) & 7) == 0
    await wr(dut, 4, 0x7FFF)

    # A write to CCR in capture mode is rejected and raises PEF.
    await wr(dut, 0x40, 0xDEADBEEF)
    assert (await rd(dut, 4) & 0x4000) != 0
    await wr(dut, 4, 0x7FFF)

    # Re-enter capture mode to reset the FIFO pointers, then overwrite.
    await wr(dut, 0x30, 0)
    await idle(dut)
    await wr(dut, 0x30, (1 << 20) | 2)
    for value in [101, 102, 103, 104, 105, 106]:
        await wr(dut, 0x14, value)
        await wr(dut, 0x10, 1)
    assert (await rd(dut, 0x50) & 7) == 4
    assert (await rd(dut, 4) & 0x10) != 0
    for value in [103, 104, 105, 106]:
        assert await rd(dut, 0x40) == value
    assert (await rd(dut, 0x50) & 7) == 0

    # Input edge captures, with both edge tags.
    await wr(dut, 0x30, 0)
    await idle(dut)
    await wr(dut, 0x30, 2 | 1 | (3 << 12))
    await wr(dut, 0x14, 0x123)
    await idle(dut, 8, cap=1)
    assert (await rd(dut, 0x50) & 0x17) == 0x11
    assert await rd(dut, 0x40) == 0x123
    await wr(dut, 0x14, 0x456)
    await idle(dut, 8, cap=0)
    assert (await rd(dut, 0x50) & 0x17) == 1
    assert await rd(dut, 0x40) == 0x456


@cocotb.test()
async def lock_break_and_interrupt(dut):
    await reset(dut)
    await wr(dut, 0x30, 0x51)  # enabled, forced high
    await wr(dut, 0x2C, 8)
    await idle(dut, 4)
    assert int(dut.pwm_o.value) & 1

    await wr(dut, 8, 0x400)
    await wr(dut, 0x10, 0x400)
    assert (await rd(dut, 4) & 0x400) != 0
    await idle(dut, 2)
    assert int(dut.IRQ.value) == 1
    assert (int(dut.pwm_o.value) & 1) == 0
    assert (await rd(dut, 0x2C) & 8) == 0

    # BIF blocks a software attempt to re-enable MOE.
    await wr(dut, 0x2C, 8)
    assert (await rd(dut, 0x2C) & 8) == 0
    await wr(dut, 4, 0x400)
    await idle(dut, 2)
    assert int(dut.IRQ.value) == 0
    await wr(dut, 0x2C, 8)
    await idle(dut, 3)
    assert int(dut.pwm_o.value) & 1

    # Lock level 2 freezes BRK safety fields and channel polarity.
    await wr(dut, 0x2C, 0x208)
    await wr(dut, 0x30, 0x55)
    assert (await rd(dut, 0x30) & 4) == 0
    assert (await rd(dut, 4) & 0x4000) != 0
    await wr(dut, 4, 0x4000)
    await wr(dut, 0x2C, 0x3F0)
    assert (await rd(dut, 0x2C) & 0x3F7) == 0x200
    assert (await rd(dut, 4) & 0x4000) != 0


@cocotb.test()
async def watchdog_and_pulse_irq(dut):
    await reset(dut)
    await wr(dut, 8, 0x2000)
    await wr(dut, 0, 0x2000)  # Pulse IRQ mode.
    await wr(dut, 0x54, (2 << 3) | 1)
    assert int(dut.IRQ.value) == 0
    await tick(dut, 0x54)
    assert int(dut.IRQ.value) == 0
    await tick(dut, 0x54)
    assert int(dut.IRQ.value) == 0
    await tick(dut, 0x54)
    assert int(dut.IRQ.value) == 1
    await tick(dut, 0x54)
    assert int(dut.IRQ.value) == 0
    assert (await rd(dut, 4) & 0x2000) != 0
    # Repeated timeout pulses occur even when the sticky flag is already set.
    seen = False
    for unused in range(8):
        await tick(dut)
        if int(dut.IRQ.value):
            seen = True
    assert seen
    await wr(dut, 0x54, 0)
    await wr(dut, 4, 0x2000)
    await idle(dut, 3)
    assert (await rd(dut, 4) & 0x2000) == 0
    assert int(dut.IRQ.value) == 0
