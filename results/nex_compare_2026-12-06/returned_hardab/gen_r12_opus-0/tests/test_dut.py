"""Port-only, cycle-accurate tests for the opus watchdog specification."""
import cocotb
from cocotb.triggers import Timer
from random import Random

KEY, CFG, PR, RLR = 0x00, 0x04, 0x08, 0x0C
WINR, EWR, SR, CNT = 0x10, 0x14, 0x18, 0x1C
IER, IFR, RSTSR, ID = 0x20, 0x24, 0x28, 0xFFC
START, UNLOCK, REFRESH, RELOCK = 0xC3C3, 0x5A5A, 0xA5A5, 0x3C3C


class Model:
    def reset(self):
        self.cfg = 2
        self.active = [255, 4095, 4095, 0]
        self.pending = [0, 0, 0, 0]
        self.busy = [0, 0, 0, 0]
        self.run = 0
        self.unlk = 0
        self.timer = 0
        self.rfp = 0
        self.count = 4095
        self.pc = 0
        self.ff1 = 0
        self.ff2 = 0
        self.en = 0
        self.flags = 0
        self.irq = 0
        self.causes = 0
        self.req = 0
        self.age = 16

    def status(self):
        return (self.busy[0] | (self.busy[1] << 1) | (self.busy[2] << 2) |
                (self.busy[3] << 3) | (self.run << 4) | (self.unlk << 5) |
                (self.rfp << 6) | ((self.ff2 & (self.cfg & 1)) << 7))

    def read(self, addr, sel, write):
        if not sel or write:
            return 0
        a = addr & 0xFFC
        values = {KEY: 0, CFG: self.cfg, PR: self.active[0], RLR: self.active[1],
                  WINR: self.active[2], EWR: self.active[3], SR: self.status(),
                  CNT: self.count, IER: self.en, IFR: self.flags,
                  RSTSR: self.causes | (self.req << 8), ID: 0x57440102}
        return values.get(a, 0)

    def edge(self, sel, enable, write, addr, data, freeze):
        a = addr & 0xFFC
        wr = bool(sel and enable and write)
        kw = wr and a == KEY
        key = data & 0xFFFF
        unlock = kw and key == UNLOCK and not (self.cfg & 16)
        relock = kw and key == RELOCK
        bad = kw and (key not in (START, UNLOCK, REFRESH, RELOCK) or
                      (key == UNLOCK and bool(self.cfg & 16)))
        start = kw and key == START and not self.run
        refresh = kw and key == REFRESH and self.run
        violation = bool(bad or (wr and a in (CFG, PR, RLR, WINR, EWR) and not self.unlk))
        frz = self.ff2 and (self.cfg & 1)
        counting = self.run and not frz
        tick = bool(counting and self.pc == self.active[0])
        update = tick or not self.run
        double = bool(refresh and self.rfp)
        early = bool(refresh and not self.rfp and self.count > self.active[2])
        accept = bool(refresh and not self.rfp and not early)
        timeout = bool(tick and not self.rfp and self.count == 0)
        warning = bool(tick and not self.rfp and self.count != 0 and
                       self.count - 1 == self.active[3])
        causes = (int(timeout) | (int(early and bool(self.cfg & 2)) << 1) |
                  (int(double and bool(self.cfg & 4)) << 2) |
                  (int(violation and bool(self.cfg & 8)) << 3))
        oldflags, olden = self.flags, self.en
        oldbusy = list(self.busy)
        oldpending = list(self.pending)
        oldactive = list(self.active)
        oldunlk = self.unlk
        oldtimer = self.timer
        oldage = self.age
        self.irq = int(bool(oldflags & olden))
        self.ff2, self.ff1 = self.ff1, int(bool(freeze))
        if start:
            self.run = 1
            self.count = oldactive[1]
            self.pc = 0
        elif counting:
            if tick:
                self.pc = 0
                if self.rfp:
                    self.count = oldactive[1]
                    self.rfp = 0
                elif self.count == 0:
                    self.count = oldactive[1]
                else:
                    self.count -= 1
            else:
                self.pc = (self.pc + 1) & 255
        if accept:
            self.rfp = 1
        if update:
            for i in range(4):
                if oldbusy[i]:
                    self.active[i] = oldpending[i]
                    self.busy[i] = 0
        regs = (PR, RLR, WINR, EWR)
        if wr and oldunlk and a in regs:
            i = regs.index(a)
            if not oldbusy[i]:
                self.pending[i] = data & (255 if i == 0 else 4095)
                self.busy[i] = 1
        if wr and oldunlk and a == CFG:
            self.cfg = (self.cfg & 16) | (data & 31)
        if unlock:
            self.unlk = 1
            self.timer = 64
        elif relock or bad:
            self.unlk = 0
            if oldtimer:
                self.timer = oldtimer - 1
        elif oldtimer:
            self.timer = oldtimer - 1
            if oldtimer == 1:
                self.unlk = 0
        if wr and a == IFR:
            self.flags &= ~(data & 15)
        self.flags |= (int(warning) | (int(early) << 1) |
                       (int(double) << 2) | (int(violation) << 3))
        if wr and a == IER:
            self.en = data & 15
        if wr and a == RSTSR:
            self.causes &= ~(data & 15)
            if (data & 256) and oldage >= 15:
                self.req = 0
        self.causes |= causes
        if causes:
            self.req = 1
            self.age = 0
        elif self.age < 16:
            self.age += 1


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
        await self.probe(SR)
        await self.probe(CNT)
        self.dut.PRESETn.value = 1
        await Timer(1, unit="ns")

    async def probe(self, addr):
        self.dut.PSEL.value = 1
        self.dut.PENABLE.value = 0
        self.dut.PWRITE.value = 0
        self.dut.PADDR.value = addr
        await Timer(1, unit="ns")
        got = int(self.dut.PRDATA.value)
        expected = self.m.read(addr, 1, 0)
        assert got == expected, f"cycle {self.cycle} addr {addr:#x}: {got:#x} != {expected:#x}"
        assert int(self.dut.PREADY.value) == 1

    async def step(self, sel=0, enable=0, write=0, addr=0, data=0, freeze=0):
        d = self.dut
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = sel, enable, write
        d.PADDR.value, d.PWDATA.value, d.freeze_i.value = addr, data, freeze
        await Timer(1, unit="ns")
        assert int(d.PREADY.value) == 1
        assert int(d.PRDATA.value) == self.m.read(addr, sel, write), f"pre-edge read at {addr:#x}"
        d.PCLK.value = 1
        self.m.edge(sel, enable, write, addr, data, freeze)
        self.cycle += 1
        await Timer(1, unit="ns")
        assert int(d.IRQ.value) == self.m.irq, f"IRQ cycle {self.cycle}"
        assert int(d.rst_req_o.value) == self.m.req, f"request cycle {self.cycle}"
        await self.probe(SR)
        await self.probe(CNT)
        regs = (CFG, PR, RLR, WINR, EWR, RSTSR, IFR, IER, KEY, ID, 0x2C)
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
async def apb_keys_lock_and_reset(dut):
    b = Bench()
    await b.initialize(dut)
    for a in (KEY, CFG, PR, RLR, WINR, EWR, SR, CNT, IER, IFR, RSTSR, ID, 0x2C):
        await b.probe(a)
    await b.write(CFG, 0)
    await b.write(PR, 0)
    await b.write(IER, 0xFFFFFFFF)
    await b.write(IFR, 0xFFFFFFFF)
    await b.write(KEY, 0x12345A5A)
    await b.write(0xABCD1007, 0xFFFFFFE7)
    await b.write(0xFFFFF00B, 0xFFFFFF9A)
    await b.write(0x100D, 0xFFFFF234)
    await b.write(WINR, 0xFFFFF135)
    await b.write(EWR, 0xFFFFF246)
    await b.write(SR, 0xFFFFFFFF)
    await b.write(CNT, 0)
    await b.write(ID, 0)
    await b.write(0x2C, 0xFFFFFFFF)
    await b.idle(70)
    await b.write(CFG, 0)
    await b.write(KEY, UNLOCK)
    await b.idle(60)
    await b.write(KEY, UNLOCK)
    await b.idle(64)
    await b.write(KEY, UNLOCK)
    await b.write(CFG, 0x1F)
    await b.write(CFG, 0)
    await b.write(KEY, RELOCK)
    await b.write(KEY, UNLOCK)
    await b.write(CFG, 0)
    await b.reset()
    await b.idle(8)


@cocotb.test()
async def counter_window_interrupt_and_freeze(dut):
    b = Bench()
    await b.initialize(dut)
    await b.write(KEY, UNLOCK)
    await b.write(CFG, 15)
    await b.write(PR, 2)
    await b.write(RLR, 8)
    await b.write(WINR, 3)
    await b.write(EWR, 2)
    await b.write(IER, 15)
    await b.idle(3)
    await b.write(KEY, START)
    await b.write(KEY, REFRESH)
    await b.write(RSTSR, 0x10F)
    await b.idle(20)
    await b.write(RSTSR, 0x100)
    await b.write(IFR, 15)
    await b.idle(15)
    await b.write(KEY, REFRESH)
    await b.idle(8)
    await b.write(KEY, UNLOCK)
    await b.idle(4, freeze=1)
    await b.write(PR, 7, freeze=1)
    await b.write(PR, 9, freeze=1)
    await b.write(RLR, 5, freeze=1)
    await b.write(RLR, 6, freeze=1)
    await b.write(KEY, REFRESH, freeze=1)
    await b.write(KEY, REFRESH, freeze=1)
    await b.write(RSTSR, 0x10F, freeze=1)
    await b.idle(70, freeze=1)
    await b.write(RSTSR, 0x10F, freeze=1)
    await b.idle(40)
    await b.reset()
    await b.write(KEY, UNLOCK)
    await b.write(PR, 0)
    await b.write(RLR, 0)
    await b.write(EWR, 0)
    await b.idle(4)
    await b.write(KEY, START)
    await b.idle(20)
    await b.write(RSTSR, 0x10F)
    await b.write(IFR, 15)
    await b.idle(6)


@cocotb.test()
async def window_equality_and_double_refresh(dut):
    # Freeze at WINR to separate acceptance from the pending-refresh fault.
    b = Bench()
    await b.initialize(dut)
    await b.write(KEY, UNLOCK)
    await b.write(CFG, 15)
    await b.write(PR, 10)
    await b.write(RLR, 6)
    await b.write(WINR, 3)
    await b.write(EWR, 3)
    await b.write(IER, 15)
    await b.idle(3)
    await b.write(KEY, START)
    await b.write(KEY, REFRESH)
    for unused in range(150):
        if b.m.count == 3:
            break
        await b.idle(1)
    assert b.m.count == 3
    await b.idle(3, freeze=1)
    assert b.m.count == 3 and (b.m.status() & 128)
    await b.write(KEY, REFRESH, freeze=1)
    assert b.m.rfp
    await b.write(KEY, REFRESH, freeze=1)
    await b.write(RSTSR, 0x10F, freeze=1)
    await b.write(IFR, 15, freeze=1)
    await b.idle(20, freeze=1)
    await b.write(RSTSR, 0x100, freeze=1)
    await b.idle(60)


@cocotb.test()
async def deterministic_mixed_accesses(dut):
    b = Bench()
    await b.initialize(dut)
    r = Random(9217)
    await b.write(KEY, UNLOCK)
    await b.write(CFG, 15)
    await b.write(PR, 3)
    await b.write(RLR, 17)
    await b.write(WINR, 9)
    await b.write(EWR, 4)
    await b.idle(4)
    await b.write(KEY, START)
    choices = ((KEY, REFRESH), (KEY, UNLOCK), (KEY, RELOCK), (KEY, 0),
               (IFR, 15), (IER, 15), (RSTSR, 0x10F), (WINR, 12),
               (EWR, 7), (RLR, 20), (PR, 3), (0x2C, 123))
    for unused in range(130):
        addr, data = choices[r.randrange(len(choices))]
        await b.write(addr | (r.randrange(4) << 12) | r.randrange(4), data,
                      freeze=int(r.randrange(5) == 0))
        await b.idle(r.randrange(4))
