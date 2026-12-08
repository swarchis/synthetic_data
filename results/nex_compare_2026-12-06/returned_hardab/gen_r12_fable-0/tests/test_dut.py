"""Port-only, cycle-accurate tests for the fable watchdog specification."""
import cocotb
from cocotb.triggers import Timer
from random import Random

KEY, CTRL, PRESC, RELOAD = 0x00, 0x04, 0x08, 0x0C
WINDOW, EWARN, STATUS, COUNT = 0x10, 0x14, 0x18, 0x1C
RSTSTAT, INTFLAG, INTEN = 0x20, 0x24, 0x28
START, UNLOCK, REFRESH, RELOCK = 0xB007, 0x0C5A, 0xFEED, 0x10CC


class Model:
    def reset(self):
        self.ctrl = 4
        self.div = 3
        self.rld = 0xFFF
        self.win = 0xFFF
        self.ew = 0
        self.rlde = 0xFFF
        self.wine = 0xFFF
        self.ewte = 0
        self.busy = [0, 0, 0, 0]
        self.run = 0
        self.unlk = 0
        self.timer = 0
        self.pend = 0
        self.cnt = 0xFFF
        self.pc = 0
        self.ff1 = 0
        self.ff2 = 0
        self.causes = 0
        self.req = 0
        self.hold = 0
        self.fcnt = 0
        self.flags = 0
        self.en = 0
        self.irq = 0

    def status(self):
        frz = self.ff2 & (self.ctrl & 1)
        check = self.rlde if self.pend else self.cnt
        opened = self.run and check <= self.wine
        return (self.run | (self.unlk << 1) | (self.pend << 2) |
                (frz << 3) | (self.busy[0] << 4) | (self.busy[1] << 5) |
                (self.busy[2] << 6) | (self.busy[3] << 7) | (int(opened) << 8))

    def read(self, addr):
        a = addr & 0xFFC
        values = {KEY: 0, CTRL: self.ctrl, PRESC: self.div, RELOAD: self.rld,
                  WINDOW: self.win, EWARN: self.ew, STATUS: self.status(), COUNT: self.cnt,
                  RSTSTAT: self.causes | (self.req << 4) | (int(self.hold != 0) << 5) |
                           (self.fcnt << 16), INTFLAG: self.flags, INTEN: self.en}
        return values.get(a, 0)

    def edge(self, sel, enable, write, addr, data, freeze):
        a = addr & 0xFFC
        wr = bool(sel and enable and write)
        kw = wr and a == KEY
        key = data & 0xFFFF
        unlock = kw and key == UNLOCK
        relock = kw and key == RELOCK
        bad = kw and key not in (START, UNLOCK, REFRESH, RELOCK)
        start = kw and key == START and not self.run
        refresh = kw and key == REFRESH and self.run
        protected = wr and a in (CTRL, PRESC, RELOAD, WINDOW, EWARN, RSTSTAT)
        violation = protected and not self.unlk
        strict = bool((self.ctrl & 2) and self.run)
        frz = self.ff2 and (self.ctrl & 1)
        tick = not frz and self.pc == 0
        load = tick and (self.pend or (self.run and self.cnt == 0))
        timeout = bool(tick and not self.pend and self.run and self.cnt == 0)
        check = self.rlde if self.pend else self.cnt
        early = bool(refresh and check > self.wine)
        warning = bool(tick and not self.pend and self.run and self.cnt != 0 and
                       self.cnt - 1 == self.ewte)
        eventbits = (int(timeout) | (int(early) << 1) |
                     (int(bad and strict) << 2) | (int(violation and strict) << 3))
        event = bool(eventbits)
        raises = bool(event and (self.ctrl & 4) and
                      (not (self.ctrl & 8) or (self.flags & 16)))
        oldflags = self.flags
        olden = self.en
        oldcnt = self.cnt
        oldcauses = self.causes
        oldhold = self.hold
        olddiv, oldrld, oldwin, oldew = self.div, self.rld, self.win, self.ew
        oldunlk = self.unlk
        oldbusy = list(self.busy)
        self.irq = int(bool(oldflags & olden))
        self.ff2, self.ff1 = self.ff1, int(bool(freeze))
        if not frz:
            self.pc = olddiv if tick else self.pc - 1
        if tick:
            if self.pend:
                self.cnt = self.rlde
                self.pend = 0
            elif self.run:
                self.cnt = self.rlde if self.cnt == 0 else self.cnt - 1
        if start:
            self.run = 1
            self.pend = 1
        if refresh and not early and not self.statuspend_before:
            # The pre-edge PEND determines whether a request is new.
            self.pend = 1
        if tick:
            self.rlde = oldrld
            self.busy[0] = 0
            self.busy[1] = 0
        if load:
            self.wine, self.ewte = oldwin, oldew
            self.busy[2] = 0
            self.busy[3] = 0
        cfgaddrs = (PRESC, RELOAD, WINDOW, EWARN)
        busyerr = False
        if wr and oldunlk and a in cfgaddrs:
            i = cfgaddrs.index(a)
            if oldbusy[i]:
                busyerr = True
            else:
                self.busy[i] = 1
                if i == 0:
                    self.div = data & 0xFF
                elif i == 1:
                    self.rld = data & 0xFFF
                elif i == 2:
                    self.win = data & 0xFFF
                else:
                    self.ew = data & 0xFFF
        if wr and oldunlk and a == CTRL:
            self.ctrl = data & 15
        if unlock:
            self.timer = 63
        elif self.timer:
            self.timer -= 1
        if event or relock or bad:
            self.unlk = 0
        elif unlock:
            self.unlk = 1
        elif self.timer_before == 0:
            self.unlk = 0
        if wr and oldunlk and a == RSTSTAT:
            self.causes &= ~(data & 15)
            if (data & 16) and oldhold == 0:
                self.req = 0
        self.causes |= eventbits
        if event and oldcauses == 0:
            self.fcnt = oldcnt
        if raises:
            self.req = 1
            self.hold = 4
        elif tick and self.hold:
            self.hold -= 1
        if wr and a == INTFLAG:
            self.flags &= ~(data & 31)
        self.flags |= (int(warning) | (int(bad) << 1) | (int(violation) << 2) |
                       (int(busyerr) << 3) | (int(event) << 4))
        if wr and a == INTEN:
            self.en = data & 31

    def advance(self, sel, enable, write, addr, data, freeze):
        self.statuspend_before = self.pend
        self.timer_before = self.timer
        self.edge(sel, enable, write, addr, data, freeze)


class Bench:
    async def initialize(self, dut):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.cycle = 0
        dut.PCLK.value = 0
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 0
        dut.PWDATA.value = 0
        dut.freeze_i.value = 0
        dut.PRESETn.value = 0
        await Timer(2, unit="ns")
        dut.PCLK.value = 1
        await Timer(2, unit="ns")
        dut.PCLK.value = 0
        await Timer(2, unit="ns")
        dut.PRESETn.value = 1
        await Timer(1, unit="ns")

    async def reset(self):
        self.dut.PRESETn.value = 0
        self.m.reset()
        await Timer(1, unit="ns")
        assert int(self.dut.IRQ.value) == 0
        assert int(self.dut.rst_req_o.value) == 0
        await self.probe(STATUS)
        await self.probe(COUNT)
        self.dut.PRESETn.value = 1
        await Timer(1, unit="ns")

    async def probe(self, addr):
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        got = int(self.dut.PRDATA.value)
        expected = self.m.read(addr)
        assert got == expected, f"cycle {self.cycle} addr {addr:#x}: {got:#x} != {expected:#x}"
        assert int(self.dut.PREADY.value) == 1

    async def step(self, sel=0, enable=0, write=0, addr=0, data=0, freeze=0):
        d = self.dut
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = sel, enable, write
        d.PADDR.value, d.PWDATA.value, d.freeze_i.value = addr, data, freeze
        await Timer(1, unit="ns")
        assert int(d.PREADY.value) == 1
        assert int(d.PRDATA.value) == self.m.read(addr), f"pre-edge read at {addr:#x}"
        d.PCLK.value = 1
        self.m.advance(sel, enable, write, addr, data, freeze)
        self.cycle += 1
        await Timer(1, unit="ns")
        assert int(d.IRQ.value) == self.m.irq, f"IRQ cycle {self.cycle}"
        assert int(d.rst_req_o.value) == self.m.req, f"request cycle {self.cycle}"
        await self.probe(STATUS)
        await self.probe(COUNT)
        regs = (CTRL, PRESC, RELOAD, WINDOW, EWARN, RSTSTAT, INTFLAG, INTEN, KEY, 0x2C)
        await self.probe(regs[self.cycle % len(regs)])
        d.PCLK.value = 0
        await Timer(1, unit="ns")

    async def write(self, addr, data, freeze=0):
        await self.step(1, 0, 1, addr, data, freeze)
        await self.step(1, 1, 1, addr, data, freeze)

    async def idle(self, n, freeze=0):
        for unused in range(n):
            await self.step(freeze=freeze)


@cocotb.test()
async def apb_lock_and_reset(dut):
    b = Bench()
    await b.initialize(dut)
    for a in (KEY, CTRL, PRESC, RELOAD, WINDOW, EWARN, STATUS, COUNT, RSTSTAT, INTFLAG, INTEN, 0x2C, 0xFFC):
        await b.probe(a)
    await b.write(CTRL, 0)
    await b.write(PRESC, 0)
    await b.write(RSTSTAT, 31)
    await b.write(INTEN, 0xFFFFFFFF)
    await b.write(INTFLAG, 0xFFFFFFFF)
    await b.write(KEY, 0x12340C5A)
    await b.write(0xABCD1007, 0xFFFFFFFF)
    await b.write(0xFFFFF00B, 0xFFFFFF9A)
    await b.write(0x100D, 0xFFFFF234)
    await b.write(WINDOW, 0xFFFFF135)
    await b.write(EWARN, 0xFFFFF246)
    await b.write(WINDOW, 0x321)
    await b.write(EWARN, 0x456)
    await b.write(STATUS, 0xFFFFFFFF)
    await b.write(COUNT, 0)
    await b.write(0x2C, 0xFFFFFFFF)
    await b.idle(70)
    await b.write(CTRL, 0)
    await b.write(KEY, UNLOCK)
    await b.idle(60)
    await b.write(KEY, UNLOCK)
    await b.idle(64)
    await b.write(KEY, RELOCK)
    await b.reset()
    await b.idle(8)


@cocotb.test()
async def timing_window_faults_and_freeze(dut):
    b = Bench()
    await b.initialize(dut)
    await b.write(KEY, UNLOCK)
    await b.write(CTRL, 7)
    await b.write(PRESC, 1)
    await b.write(RELOAD, 8)
    await b.write(WINDOW, 3)
    await b.write(EWARN, 2)
    await b.write(INTEN, 31)
    await b.idle(8)
    await b.write(KEY, START)
    await b.idle(3)
    await b.write(KEY, REFRESH)
    await b.write(RSTSTAT, 31)
    await b.write(KEY, UNLOCK)
    await b.write(RSTSTAT, 31)
    await b.idle(8)
    await b.write(KEY, UNLOCK)
    await b.write(RSTSTAT, 31)
    await b.write(INTFLAG, 31)
    await b.idle(25)
    await b.write(KEY, REFRESH)
    await b.idle(8)
    await b.write(KEY, 0x1111)
    await b.write(CTRL, 0)
    await b.write(KEY, UNLOCK)
    await b.write(RSTSTAT, 31)
    await b.idle(12, freeze=1)
    await b.write(KEY, UNLOCK, freeze=1)
    await b.write(PRESC, 9, freeze=1)
    await b.write(PRESC, 7, freeze=1)
    await b.write(RELOAD, 5, freeze=1)
    await b.write(RELOAD, 6, freeze=1)
    await b.idle(70, freeze=1)
    await b.idle(30)
    await b.reset()
    await b.write(KEY, UNLOCK)
    await b.write(CTRL, 12)
    await b.write(PRESC, 0)
    await b.write(RELOAD, 0)
    await b.write(INTEN, 16)
    await b.idle(6)
    await b.write(KEY, START)
    await b.idle(15)
    await b.write(INTFLAG, 16)
    await b.idle(5)


@cocotb.test()
async def window_equality_and_pending_refresh(dut):
    # Exercise the exact window boundary and the PEND-dependent check value.
    b = Bench()
    await b.initialize(dut)
    await b.write(KEY, UNLOCK)
    await b.write(CTRL, 7)
    await b.write(PRESC, 10)
    await b.write(RELOAD, 6)
    await b.write(WINDOW, 3)
    await b.write(EWARN, 3)
    await b.write(INTEN, 31)
    await b.idle(25)
    await b.write(KEY, START)
    for unused in range(150):
        if b.m.cnt == 6 and not b.m.pend:
            break
        await b.idle(1)
    assert b.m.cnt == 6 and not b.m.pend
    await b.write(KEY, REFRESH)
    for unused in range(150):
        if b.m.cnt == 3 and not b.m.pend:
            break
        await b.idle(1)
    assert b.m.cnt == 3 and not b.m.pend
    await b.idle(3, freeze=1)
    assert b.m.cnt == 3 and (b.m.status() & 8)
    await b.write(KEY, REFRESH, freeze=1)
    assert b.m.pend
    await b.write(KEY, REFRESH, freeze=1)
    await b.write(KEY, UNLOCK, freeze=1)
    await b.write(RSTSTAT, 31, freeze=1)
    await b.write(INTFLAG, 31, freeze=1)
    await b.idle(20, freeze=1)
    await b.idle(60)


@cocotb.test()
async def deterministic_mixed_accesses(dut):
    b = Bench()
    await b.initialize(dut)
    r = Random(7461)
    await b.write(KEY, UNLOCK)
    await b.write(CTRL, 5)
    await b.write(PRESC, 2)
    await b.write(RELOAD, 17)
    await b.write(WINDOW, 9)
    await b.write(EWARN, 4)
    await b.idle(8)
    await b.write(KEY, START)
    choices = ((KEY, REFRESH), (KEY, UNLOCK), (KEY, RELOCK), (KEY, 0),
               (INTFLAG, 31), (INTEN, 31), (RSTSTAT, 31), (WINDOW, 12),
               (EWARN, 7), (RELOAD, 20), (PRESC, 3), (0x2C, 123))
    for unused in range(130):
        addr, data = choices[r.randrange(len(choices))]
        await b.write(addr | (r.randrange(4) << 12) | r.randrange(4), data,
                      freeze=int(r.randrange(5) == 0))
        await b.idle(r.randrange(4))
