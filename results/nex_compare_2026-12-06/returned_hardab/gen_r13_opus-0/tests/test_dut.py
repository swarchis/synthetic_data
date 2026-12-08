"""Port-only, cycle-accurate tests for the opus watchdog specification."""

import cocotb
from cocotb.triggers import Timer
from random import Random

KEY = 0x00
CTRL = 0x04
PRESC = 0x08
RELOAD = 0x0C
WINDOW = 0x10
EWARN = 0x14
STATUS = 0x18
COUNT = 0x1C
IFLAG = 0x20
IEN = 0x24
RCAUSE = 0x28
RFCAP = 0x2C
ID = 0x30
START = 0x7A3C
UNLOCK = 0x51C7
REFRESH = 0xB4E2
RELOCK = 0x2D98
ADDRS = (PRESC, RELOAD, WINDOW, EWARN)
MASKS = (7, 4095, 4095, 4095)


class Bench:
    def reset_model(self):
        self.s = dict(ctrl=0, run=0, unlock=0, fs1=0, fs2=0, divcount=0,
                      cnt=4095, rfp=0, cause=0, ien=0, flags=0, irq=0,
                      cap=0, result=0)
        self.holding = [7, 4095, 4095, 0]
        self.active = [7, 4095, 4095, 0]
        self.busy = [0, 0, 0, 0]

    def expected(self, addr):
        s = self.s
        addr &= 0xFFC
        if addr == KEY:
            return 0
        if addr == CTRL:
            return s['ctrl']
        if addr in ADDRS:
            return self.holding[ADDRS.index(addr)]
        if addr == STATUS:
            wopen = s['run'] and s['cnt'] <= self.active[2]
            return (self.busy[0] | (self.busy[1] << 1) | (self.busy[2] << 2)
                    | (self.busy[3] << 3) | (s['rfp'] << 4) | (s['run'] << 5)
                    | (s['unlock'] << 6) | (s['fs2'] << 7) | (int(bool(wopen)) << 8))
        if addr == COUNT:
            return s['cnt']
        if addr == IFLAG:
            return s['flags']
        if addr == IEN:
            return s['ien']
        if addr == RCAUSE:
            return s['cause']
        if addr == RFCAP:
            return s['cap'] | (s['result'] << 12)
        if addr == ID:
            return 0x57440102
        return 0

    def step(self, sel, enable, write, addr, data, freeze):
        old = self.s.copy()
        s = self.s
        addr &= 0xFFC
        wr = bool(sel and enable and write)
        key = data & 0xFFFF
        keywr = wr and addr == KEY
        start = keywr and key == START and not old['run']
        refresh = keywr and key == REFRESH and old['run']
        double = bool(refresh and old['rfp'])
        early = bool(refresh and not old['rfp'] and old['cnt'] > self.active[2])
        accepted = bool(refresh and not old['rfp'] and not early)
        halted = bool(old['fs2'] and old['ctrl'] & 1)
        counting = bool(old['run'] and not halted)
        tick = bool(counting and old['divcount'] == (1 << self.active[0]) - 1)
        apply_refresh = bool(tick and old['rfp'])
        timeout = bool(tick and not old['rfp'] and old['cnt'] == 0)
        decrement = bool(tick and not old['rfp'] and old['cnt'] != 0)
        warning = bool(decrement and old['cnt'] - 1 == self.active[3])
        violation = bool(timeout or early or (double and old['ctrl'] & 2))
        s['fs1'], s['fs2'] = int(bool(freeze)), old['fs1']
        if counting:
            s['divcount'] = 0 if tick else old['divcount'] + 1
        if start or apply_refresh or timeout:
            s['cnt'] = self.active[1]
        elif decrement:
            s['cnt'] = old['cnt'] - 1
        if apply_refresh:
            s['rfp'] = 0
        if accepted:
            s['rfp'] = 1
        if refresh:
            s['cap'] = old['cnt']
            s['result'] = 3 if double else (2 if early else 1)
        flags_set = int(warning) | (int(double) << 1)
        if keywr:
            s['unlock'] = int(key == UNLOCK)
            if key == START:
                s['run'] = 1
            if key not in (START, UNLOCK, REFRESH, RELOCK):
                flags_set |= 4
        old_busy = self.busy[:]
        for i in range(4):
            if old_busy[i] and (not old['run'] or tick):
                self.active[i] = self.holding[i]
                self.busy[i] = 0
        if wr and addr in (CTRL, PRESC, RELOAD, WINDOW, EWARN):
            if not old['unlock']:
                flags_set |= 8
            elif addr == CTRL:
                s['ctrl'] = data & 3
            else:
                i = ADDRS.index(addr)
                if old_busy[i]:
                    flags_set |= 8
                else:
                    self.holding[i] = data & MASKS[i]
                    self.busy[i] = 1
        cause_clear = data & 0x10F if wr and addr == RCAUSE else 0
        cause_set = 0
        if violation:
            cause_set = (int(timeout) | (int(early) << 1)
                         | (int(bool(double and old['ctrl'] & 2)) << 2) | 0x100)
            if old['cause'] & 0x100:
                cause_set |= 8
        s['cause'] = (old['cause'] & ~cause_clear) | cause_set
        if wr and addr == IEN:
            s['ien'] = data & 15
        flag_clear = data & 15 if wr and addr == IFLAG else 0
        s['flags'] = (old['flags'] & ~flag_clear) | flags_set
        s['irq'] = int(bool(old['flags'] & old['ien']))

    async def inspect(self, scan=True):
        dut = self.dut
        assert int(dut.PREADY.value) == 1, 'PREADY must always be high'
        assert int(dut.IRQ.value) == self.s['irq'], 'registered IRQ mismatch'
        assert int(dut.rst_req_o.value) == ((self.s['cause'] >> 8) & 1), 'reset request mismatch'
        if not scan:
            return
        for addr in range(0, 0x38, 4):
            dut.PADDR.value = addr
            await Timer(1, unit='ns')
            actual = int(dut.PRDATA.value)
            expected = self.expected(addr)
            assert actual == expected, f'addr {addr:#x}: got {actual:#x}, expected {expected:#x}'

    async def reset(self):
        dut = self.dut
        dut.PCLK.value = 0
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 0
        dut.PWDATA.value = 0
        dut.freeze_i.value = 0
        dut.PRESETn.value = 0
        self.reset_model()
        await Timer(2, unit='ns')
        await self.inspect()
        dut.PCLK.value = 1
        await Timer(2, unit='ns')
        dut.PCLK.value = 0
        await Timer(2, unit='ns')
        dut.PRESETn.value = 1

    async def cycle(self, addr=0, data=0, sel=0, enable=0, write=0, freeze=0):
        dut = self.dut
        dut.PCLK.value = 0
        dut.PADDR.value = addr
        dut.PWDATA.value = data
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = write
        dut.freeze_i.value = freeze
        await Timer(2, unit='ns')
        actual = int(dut.PRDATA.value)
        expected = self.expected(addr)
        assert actual == expected, f'bus addr {addr:#x}: got {actual:#x}, expected {expected:#x}'
        dut.PCLK.value = 1
        self.step(sel, enable, write, addr, data, freeze)
        await Timer(2, unit='ns')
        if sel and enable:
            dut.PSEL.value = 0
        await self.inspect(not sel or bool(enable))

    async def write(self, addr, data, freeze=0):
        await self.cycle(addr, data, 1, 0, 1, freeze)
        await self.cycle(addr, data, 1, 1, 1, freeze)

    async def read(self, addr, freeze=0):
        await self.cycle(addr, 0, 1, 0, 0, freeze)
        await self.cycle(addr, 0, 1, 1, 0, freeze)

    async def idle(self, count, freeze=0):
        for unused in range(count):
            await self.cycle(freeze=freeze)

    async def config(self, addr, value):
        await self.write(addr, value)
        await self.idle(2)


@cocotb.test()
async def reset_apb_lock_and_shadow(dut):
    b = Bench()
    b.dut = dut
    await b.reset()
    for addr in (CTRL, PRESC, RELOAD, WINDOW, EWARN):
        await b.write(addr, 0xFFFFFFFF)
    await b.write(IEN, 0xFFFFFFFF)
    await b.write(IFLAG, 0xFFFFFFFF)
    await b.write(KEY, 0xFFFF0000 | UNLOCK)
    await b.write(CTRL, 0xFFFFFFFE)
    for addr, value in ((PRESC, 0xFFFFFFFA), (RELOAD, 0xFFFF0123),
                        (WINDOW, 0xFFFF0456), (EWARN, 0xFFFF0789)):
        await b.write(addr, value)
        # While stopped the immediately following edge is a transfer edge;
        # an additional access there must still see the old busy flag.
        await b.cycle(addr, 0xAAAAAAAA, 1, 1, 1)
        await b.idle(2)
    await b.write(KEY, RELOCK)
    await b.write(CTRL, 0)
    await b.write(KEY, UNLOCK)
    await b.write(KEY, 0x1234)
    await b.write(CTRL, 0)
    for addr in (STATUS, COUNT, RFCAP, ID, 0x034, 0xFFC):
        await b.write(addr, 0xFFFFFFFF)
        await b.read(addr | 0xA5A00003)
    await b.cycle(KEY, UNLOCK, 0, 1, 1)
    await b.cycle(KEY, UNLOCK, 1, 1, 1)
    await b.cycle(CTRL | 0xCAFE0003, 1, 1, 1, 1)
    await b.write(KEY, START)
    await b.write(KEY, REFRESH)
    await b.reset()
    await b.idle(4)


@cocotb.test()
async def all_divisors_warning_timeout_and_irq(dut):
    b = Bench()
    b.dut = dut
    for code in range(8):
        await b.reset()
        await b.write(KEY, UNLOCK)
        await b.config(PRESC, code)
        await b.config(RELOAD, 2)
        await b.config(EWARN, 1)
        await b.write(IEN, 1)
        await b.write(IFLAG, 15)
        await b.write(KEY, START)
        await b.idle(3 * (1 << code) + 3)
        await b.write(IFLAG, 15)
        await b.write(RCAUSE, 0x10F)
        await b.idle(5)
    await b.reset()
    await b.write(KEY, UNLOCK)
    await b.config(PRESC, 0)
    await b.config(RELOAD, 0)
    await b.write(KEY, START)
    # Repeated timeout and same-edge W1C collision.
    await b.write(RCAUSE, 0x109)
    await b.idle(6)


@cocotb.test()
async def window_refresh_double_and_freeze(dut):
    b = Bench()
    b.dut = dut
    for double_violation in (0, 1):
        await b.reset()
        await b.write(KEY, UNLOCK)
        await b.config(PRESC, 5)
        await b.config(RELOAD, 9)
        await b.config(WINDOW, 4)
        await b.config(EWARN, 3)
        await b.write(CTRL, 1 | (double_violation << 1))
        await b.write(IEN, 15)
        await b.write(KEY, START)
        await b.idle(4, 1)
        # Count is held above the window: early violation, then clear it.
        await b.write(KEY, REFRESH, 1)
        await b.write(RCAUSE, 0x10F, 1)
        await b.write(IFLAG, 15, 1)
        await b.idle(170, 0)
        # Force a long pending interval by halting the prescaler.
        await b.idle(4, 1)
        await b.write(KEY, REFRESH, 1)
        await b.write(KEY, REFRESH, 1)
        await b.write(KEY, REFRESH, 1)
        await b.write(RCAUSE, 0x100, 1)
        await b.write(KEY, REFRESH, 1)
        await b.write(IFLAG, 15, 1)
        await b.idle(40, 0)
        await b.write(KEY, START)
        await b.idle(8)


@cocotb.test()
async def window_equality_and_pending_update(dut):
    b = Bench()
    b.dut = dut
    for reload_value in (5, 6):
        await b.reset()
        await b.write(KEY, UNLOCK)
        await b.config(PRESC, 5)
        await b.config(RELOAD, reload_value)
        await b.config(WINDOW, 5)
        await b.write(CTRL, 1)
        await b.idle(4, 1)
        await b.write(KEY, START, 1)
        await b.write(KEY, REFRESH, 1)
        await b.write(KEY, REFRESH, 1)
        await b.write(KEY, UNLOCK, 1)
        await b.write(RELOAD, 15, 1)
        await b.write(RELOAD, 12, 1)
        await b.idle(10, 1)
        await b.idle(40, 0)
        await b.write(KEY, REFRESH)
        await b.idle(40)


@cocotb.test()
async def running_update_and_bus_stress(dut):
    b = Bench()
    b.dut = dut
    await b.reset()
    await b.write(KEY, UNLOCK)
    await b.config(PRESC, 7)
    await b.config(RELOAD, 100)
    await b.write(KEY, START)
    await b.write(KEY, UNLOCK)
    await b.write(RELOAD, 27)
    await b.write(RELOAD, 19)
    await b.write(WINDOW, 50)
    await b.write(EWARN, 20)
    await b.idle(130)
    rng = Random(9037)
    for unused in range(250):
        # Avoid reducing the divisor while the division count is nonzero.
        addr = (CTRL, RELOAD, WINDOW, EWARN, IEN, IFLAG,
                RCAUSE, KEY, 0x034, 0xFFC)[rng.randrange(10)]
        data = rng.randrange(1 << 16)
        if addr == KEY:
            data = (UNLOCK, RELOCK, 0x1234, REFRESH, START)[rng.randrange(5)]
        await b.cycle(addr | rng.randrange(4) | (rng.randrange(256) << 12),
                      data, rng.randrange(2), rng.randrange(2), rng.randrange(2))
    await b.reset()
    await b.idle(5)
