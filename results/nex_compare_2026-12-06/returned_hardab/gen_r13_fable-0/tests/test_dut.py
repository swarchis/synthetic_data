"""Port-only, cycle-accurate tests for the fable watchdog specification."""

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
CAUSE = 0x20
INTEN = 0x24
INTSTAT = 0x28
RFCAP = 0x2C
EVCNT = 0x30
UNLOCK = 0x3C96
RELOCK = 0xC369
START = 0xA5E1
REFRESH = 0x6D2B
RATIOS = (2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 256)
ADDRS = (PRESC, RELOAD, WINDOW, EWARN)
MASKS = (15, 4095, 4095, 4095)


class Bench:
    def reset_model(self):
        self.s = dict(ctrl=2, run=0, unlock=0, fs1=0, fs2=0, psc=0,
                      cnt=4095, rfp=0, cause=0, ien=0, flags=0, irq=0,
                      cap=0, ok=0, nref=0, nevt=0)
        self.pending = [4, 4095, 4095, 0]
        self.active = [4, 4095, 4095, 0]
        self.busy = [0, 0, 0, 0]
        self.age = [0, 0, 0, 0]
        self.clear = [0, 0, 0, 0]

    def expected(self, addr):
        s = self.s
        addr = addr & 0xFFC
        if addr == KEY:
            return 0
        if addr == CTRL:
            return s['ctrl']
        if addr in ADDRS:
            i = ADDRS.index(addr)
            return self.pending[i] | (self.active[i] << 16)
        if addr == STATUS:
            frozen = s['fs2'] and (s['ctrl'] & 1)
            win = s['cnt'] <= self.active[2]
            return (s['run'] | (s['unlock'] << 1) | (int(bool(frozen)) << 2)
                    | (int(s['rfp'] != 0) << 3) | (int(win) << 4)
                    | (self.busy[0] << 8) | (self.busy[1] << 9)
                    | (self.busy[2] << 10) | (self.busy[3] << 11))
        if addr == COUNT:
            return s['cnt'] | (s['psc'] << 16)
        if addr == CAUSE:
            return s['cause']
        if addr == INTEN:
            return s['ien']
        if addr == INTSTAT:
            return s['flags']
        if addr == RFCAP:
            return s['cap'] | (s['ok'] << 16)
        if addr == EVCNT:
            return s['nref'] | (s['nevt'] << 8)
        return 0

    def step(self, sel, enable, write, addr, data, freeze):
        old = self.s.copy()
        s = self.s
        addr = addr & 0xFFC
        wr = bool(sel and enable and write)
        rd = bool(sel and enable and not write)
        key = data & 0xFFFF
        keywr = wr and addr == KEY
        start = keywr and key == START and not old['run']
        issue = keywr and key == REFRESH and old['run'] and not old['rfp']
        duplicate = keywr and key == REFRESH and old['run'] and old['rfp']
        execute = old['rfp'] == 1
        window_open = old['cnt'] <= self.active[2]
        accepted = execute and window_open
        early = execute and not window_open
        frozen = bool(old['fs2'] and (old['ctrl'] & 1))
        ticking = bool(old['run'] and not frozen and old['psc'] >= RATIOS[self.active[0]] - 1)
        timeout = bool(ticking and old['cnt'] == 0 and not start and not accepted)
        decrement = bool(ticking and old['cnt'] != 0 and not start and not accepted)
        reload_event = bool(start or accepted or timeout)
        warning = bool(decrement and old['cnt'] - 1 == self.active[3])
        event = bool(early or timeout)

        s['fs1'], s['fs2'] = int(bool(freeze)), old['fs1']
        if old['run'] and not frozen:
            s['psc'] = 0 if ticking else old['psc'] + 1
        if reload_event:
            s['cnt'] = self.active[1]
        elif decrement:
            s['cnt'] = old['cnt'] - 1
        if old['rfp']:
            s['rfp'] = old['rfp'] - 1
        if issue:
            s['rfp'] = 3
        if execute:
            s['cap'] = old['cnt']
            s['ok'] = int(window_open)

        flags_set = (int(warning) | (int(event) << 2) | (int(bool(duplicate)) << 3))
        if keywr:
            if key == UNLOCK:
                s['unlock'] = 1
            elif key == RELOCK:
                s['unlock'] = 0
            elif key == START:
                s['run'] = 1
            elif key != REFRESH:
                s['unlock'] = 0
                flags_set |= 0x10

        conditions = (True, not old['run'] or ticking,
                      not old['run'] or ticking, not old['run'] or reload_event)
        old_busy = self.busy[:]
        for i in range(4):
            if self.busy[i]:
                if self.clear[i]:
                    self.clear[i] -= 1
                    if self.clear[i] == 0:
                        self.busy[i] = 0
                        flags_set |= 2
                else:
                    self.age[i] += 1
                    if self.age[i] >= 3 and conditions[i]:
                        self.active[i] = self.pending[i]
                        self.clear[i] = 2

        cause_clear = 0
        protected = addr in (CTRL, PRESC, RELOAD, WINDOW, EWARN, CAUSE)
        if wr and protected:
            if not old['unlock']:
                flags_set |= 0x20
            elif addr == CTRL:
                s['ctrl'] = data & 7
            elif addr == CAUSE:
                cause_clear = data & 15
            else:
                i = ADDRS.index(addr)
                # A write coincident with clearing sees the old busy value.
                if old_busy[i]:
                    flags_set |= 0x20
                else:
                    self.pending[i] = data & MASKS[i]
                    self.busy[i] = 1
                    self.age[i] = 0
                    self.clear[i] = 0
        cause_set = 0
        if event:
            cause_set |= int(timeout) | (int(early) << 1)
            if old['cause'] & 3:
                cause_set |= 4
            mode = (old['ctrl'] >> 1) & 3
            if mode in (1, 3) or (mode == 2 and old['cause'] & 3):
                cause_set |= 8
        s['cause'] = (old['cause'] & ~cause_clear) | cause_set
        if wr and addr == INTEN:
            s['ien'] = data & 0x3F
        flag_clear = data & 0x3F if wr and addr == INTSTAT else 0
        s['flags'] = (old['flags'] & ~flag_clear) | flags_set
        s['irq'] = int(bool(old['flags'] & old['ien']))
        clear_events = rd and addr == EVCNT
        s['nref'] = min(255, (0 if clear_events else old['nref']) + int(accepted))
        s['nevt'] = min(255, (0 if clear_events else old['nevt']) + int(event))

    async def inspect(self, scan=True):
        dut = self.dut
        assert int(dut.PREADY.value) == 1, 'PREADY must always be high'
        assert int(dut.IRQ.value) == self.s['irq'], 'registered IRQ mismatch'
        assert int(dut.rst_req_o.value) == ((self.s['cause'] >> 3) & 1), 'reset request mismatch'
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
        await self.idle(6)


@cocotb.test()
async def apb_lock_shadow_and_reset(dut):
    b = Bench()
    b.dut = dut
    await b.reset()
    for addr in (CTRL, PRESC, RELOAD, WINDOW, EWARN, CAUSE):
        await b.write(addr, 0xFFFFFFFF)
    await b.write(INTEN, 0xFFFFFFFF)
    await b.write(INTSTAT, 0xFFFFFFFF)
    await b.write(KEY, 0xFEED0000 | UNLOCK)
    await b.write(CTRL, 0xFFFFFFFD)
    for addr, value in ((PRESC, 0xFFFFFFFB), (RELOAD, 0xFFFF0123),
                        (WINDOW, 0xFFFF0456), (EWARN, 0xFFFF0789)):
        await b.write(addr, value)
        # Direct access edges are legal; hit W+1 and the busy-clear edge.
        await b.cycle(addr, 0, 1, 1, 1)
        await b.idle(3)
        await b.cycle(addr, 0xAAAAAAAA, 1, 1, 1)
        await b.idle(6)
    await b.write(KEY, RELOCK)
    await b.write(CTRL, 0)
    await b.write(KEY, UNLOCK)
    await b.write(KEY, 0x1234)
    await b.write(CTRL, 0)
    for addr in (STATUS, COUNT, RFCAP, EVCNT, 0x034, 0xFFC):
        await b.write(addr, 0xFFFFFFFF)
        await b.read(addr | 0xA5A00003)
    # Access without setup and select-low writes are explicitly defined.
    await b.cycle(KEY, UNLOCK, 0, 1, 1)
    await b.cycle(KEY, UNLOCK, 1, 1, 1)
    await b.cycle(CTRL | 0xCAFE0003, 2, 1, 1, 1)
    await b.write(KEY, START)
    await b.write(KEY, REFRESH)
    await b.reset()
    await b.idle(4)


@cocotb.test()
async def prescaler_counter_and_warning(dut):
    b = Bench()
    b.dut = dut
    for code in range(16):
        await b.reset()
        await b.write(KEY, UNLOCK)
        await b.config(PRESC, code)
        await b.config(RELOAD, 2)
        await b.config(EWARN, 1)
        await b.write(INTSTAT, 0x3F)
        await b.write(INTEN, 5)
        await b.write(KEY, START)
        # Three ticks visit warning, zero and timeout, with exact PSC checked.
        await b.idle(3 * RATIOS[code] + 3)
        await b.read(EVCNT)
        await b.read(EVCNT)
        await b.write(INTSTAT, 0x3F)
    await b.reset()
    await b.write(KEY, UNLOCK)
    await b.config(PRESC, 0)
    await b.config(RELOAD, 0)
    await b.write(KEY, START)
    await b.idle(530)
    await b.read(EVCNT)
    await b.read(EVCNT)


@cocotb.test()
async def refresh_freeze_faults_and_collisions(dut):
    b = Bench()
    b.dut = dut
    await b.reset()
    await b.write(KEY, UNLOCK)
    await b.config(PRESC, 7)
    await b.config(RELOAD, 9)
    await b.config(WINDOW, 4)
    await b.config(EWARN, 3)
    await b.write(CTRL, 3)
    await b.write(INTEN, 0x3F)
    await b.write(INTSTAT, 0x3F)
    await b.write(KEY, START)
    # Synchronize freeze and keep the early request at a stable count.
    await b.idle(4, 1)
    await b.write(KEY, REFRESH, 1)
    await b.cycle(KEY, REFRESH, 1, 1, 1, 1)
    await b.idle(4, 1)
    await b.read(EVCNT, 1)
    await b.write(CAUSE, 8, 1)
    await b.write(KEY, REFRESH, 1)
    await b.idle(4, 1)
    await b.read(EVCNT, 1)
    await b.write(CAUSE, 15, 1)
    await b.idle(140, 0)
    # Refresh when in the open window; sample and reload are checked per edge.
    await b.write(KEY, REFRESH)
    await b.idle(5)
    await b.read(EVCNT)
    await b.write(KEY, REFRESH)
    # Collision with execution edge is a duplicate.
    await b.cycle(freeze=0)
    await b.cycle(freeze=0)
    await b.cycle(KEY, REFRESH, 1, 1, 1)
    await b.idle(4)
    await b.write(INTSTAT, 0x3F)
    await b.idle(4)
    # Reset cancels both an outstanding refresh and update.
    await b.write(PRESC, 5)
    await b.write(KEY, REFRESH)
    await b.reset()
    await b.idle(5)


@cocotb.test()
async def window_equality_and_event_read_collision(dut):
    b = Bench()
    b.dut = dut
    for reload_value in (5, 6):
        await b.reset()
        await b.write(KEY, UNLOCK)
        await b.config(PRESC, 7)
        await b.config(RELOAD, reload_value)
        await b.config(WINDOW, 5)
        await b.write(CTRL, 3)
        await b.idle(4, 1)
        await b.write(KEY, START, 1)
        await b.write(KEY, REFRESH, 1)
        await b.cycle(freeze=1)
        await b.cycle(freeze=1)
        # The event and RC read edge coincide; increment wins over clear.
        await b.cycle(EVCNT, 0, 1, 1, 0, 1)
        await b.read(EVCNT, 1)
        await b.read(EVCNT, 1)
        # A duplicate on the execution edge must not issue a new refresh.
        await b.write(KEY, REFRESH, 1)
        await b.cycle(freeze=1)
        await b.cycle(freeze=1)
        await b.cycle(KEY, REFRESH, 1, 1, 1, 1)
        await b.idle(5, 1)


@cocotb.test()
async def rstmode_and_deterministic_bus_stress(dut):
    b = Bench()
    b.dut = dut
    for mode in range(4):
        await b.reset()
        await b.write(KEY, UNLOCK)
        await b.config(PRESC, 2)
        await b.config(RELOAD, 0)
        await b.write(CTRL, mode << 1)
        await b.write(KEY, START)
        await b.idle(20)
        await b.write(CAUSE, 15)
        await b.idle(12)
        await b.read(EVCNT)
    await b.reset()
    rng = Random(4815)
    await b.write(KEY, UNLOCK)
    for unused in range(250):
        addr = (CTRL, PRESC, RELOAD, WINDOW, EWARN, INTEN, INTSTAT,
                KEY, 0x034, 0xFFC)[rng.randrange(10)]
        data = rng.randrange(1 << 16)
        if addr == KEY:
            data = (UNLOCK, RELOCK, 0x1234, REFRESH)[rng.randrange(4)]
        await b.cycle(addr | (rng.randrange(4)) | (rng.randrange(256) << 12),
                      data, rng.randrange(2), rng.randrange(2), rng.randrange(2))
