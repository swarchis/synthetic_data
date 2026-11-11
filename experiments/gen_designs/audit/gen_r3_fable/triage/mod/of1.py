from random import Random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

CTRL = 0x00
STAT = 0x04
IEN = 0x08
MIS = 0x0C
EVT = 0x10
CNT = 0x14
PSC = 0x18
ARR = 0x1C
RCR = 0x20
MON = 0x24
SMC = 0x28
BRK = 0x2C
CAPS = 0x50
WDG = 0x54

UG = 0x100
TG = 0x200
BG = 0x400

PAIR = [1, 0, 3, 2]


def CCMR(n):
    return 0x30 + 4 * n


def CCR(n):
    return 0x40 + 4 * n


class TB:
    def __init__(self, dut):
        self.dut = dut
        self.edges = 0

    def idle(self):
        d = self.dut
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0

    async def start(self):
        d = self.dut
        cocotb.start_soon(Clock(d.PCLK, CLK_NS, "ns").start())
        self.idle()
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        d.PRESETn.value = 0
        await ClockCycles(d.PCLK, 2)
        await FallingEdge(d.PCLK)
        d.PRESETn.value = 1
        self.edges = 0

    async def reset(self):
        d = self.dut
        d.PRESETn.value = 0
        self.idle()
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        await self.tick(2)
        d.PRESETn.value = 1
        self.edges = 0

    async def tick(self, n=1):
        for _ in range(n):
            await RisingEdge(self.dut.PCLK)
            await FallingEdge(self.dut.PCLK)
            self.edges += 1

    async def wr(self, addr, data):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = addr & 0xFFFFFFFF
        d.PWDATA.value = data & 0xFFFFFFFF
        await self.tick()
        self.idle()

    async def rd(self, addr):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 0
        d.PADDR.value = addr & 0xFFFFFFFF
        await self.tick()
        v = int(d.PRDATA.value)
        self.idle()
        return v

    async def trace(self, addr, n, stim=None):
        """regs[i], pwm[i], irq[i] = values after edge c+i (c = edge before the call)."""
        d = self.dut
        d.PADDR.value = addr
        regs, pw, iq = [], [], []
        for i in range(n):
            pw.append(int(d.pwm_o.value))
            iq.append(int(d.IRQ.value))
            if stim is not None and i in stim:
                d.cap_i.value = stim[i]
            await self.tick()
            regs.append(int(d.PRDATA.value))
        return regs, pw, iq


async def expect(tb, addr, exp, msg="", mask=0xFFFFFFFF):
    v = await tb.rd(addr)
    assert (v & mask) == (exp & mask), (
        f"{msg} read {hex(addr)}: got {hex(v & mask)} expected {hex(exp & mask)}"
    )


def pins(dut):
    return int(dut.pwm_o.value)


def irq(dut):
    return int(dut.IRQ.value)


def out_stage(mref, ocx, pol, dtg, n):
    """Expected pwm_o after each edge from MREF after each edge (steady before)."""

    def out(ch, j):
        a = mref[ch][j]
        b = mref[PAIR[ch]][j]
        return [a, a & b, a | b, 1 - b][ocx[ch]]

    dtc = [dtg if out(ch, 0) else 0 for ch in range(4)]
    res = []
    for i in range(n):
        j = i - 1 if i > 0 else 0
        v = 0
        for ch in range(4):
            o = out(ch, j)
            active = (o == 1) and (dtc[ch] >= dtg)
            bit = (1 - pol[ch]) if active else pol[ch]
            v |= bit << ch
            dtc[ch] = 0 if o == 0 else min(dtc[ch] + 1, dtg)
        res.append(v)
    return res


# ---------------------------------------------------------------- registers


@cocotb.test(skip=True)
async def test_reset_values(dut):
    tb = TB(dut)
    await tb.start()
    assert int(dut.PREADY.value) == 1
    assert pins(dut) == 0
    assert irq(dut) == 0
    assert int(dut.PRDATA.value) == 0
    exp = [(CTRL, 0), (STAT, 0), (IEN, 0), (MIS, 0), (EVT, 0), (CNT, 0), (PSC, 0),
           (ARR, 0xFFFFFFFF), (RCR, 0), (MON, 0), (SMC, 0), (BRK, 0)]
    exp += [(CCMR(n), 0) for n in range(4)]
    exp += [(CCR(n), 0) for n in range(4)]
    exp += [(CAPS, 0), (WDG, 0), (0x58, 0), (0x5C, 0), (0xFFC, 0), (0x41C, 0),
            (0xABC0001F, 0xFFFFFFFF), (0x1F, 0xFFFFFFFF), (0x101C, 0xFFFFFFFF)]
    for a, e in exp:
        await expect(tb, a, e)
    assert int(dut.PREADY.value) == 1
    assert pins(dut) == 0 and irq(dut) == 0
    # reset again with PADDR selecting ARR
    dut.PRESETn.value = 0
    dut.PADDR.value = ARR
    await tb.tick(2)
    assert int(dut.PREADY.value) == 1
    assert int(dut.PRDATA.value) == 0
    dut.PRESETn.value = 1
    tb.edges = 0
    await expect(tb, ARR, 0xFFFFFFFF)


@cocotb.test(skip=True)
async def test_async_reset(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(IEN, 1)
    await tb.wr(EVT, 1)
    await tb.wr(CCMR(0), 0x51)
    await tb.wr(BRK, 0x8)
    await tb.wr(ARR, 0x55)
    await tb.wr(CTRL, 1)
    await tb.wr(PSC, 7)
    dut.PADDR.value = ARR
    await tb.tick(3)
    assert pins(dut) & 1 == 1
    assert irq(dut) == 1
    assert int(dut.PRDATA.value) == 0x55
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    assert pins(dut) == 0
    assert irq(dut) == 0
    await FallingEdge(dut.PCLK)
    await tb.tick(2)
    assert int(dut.PRDATA.value) == 0
    assert pins(dut) == 0
    assert irq(dut) == 0
    dut.PRESETn.value = 1
    tb.edges = 0
    for a, e in [(ARR, 0xFFFFFFFF), (IEN, 0), (STAT, 0), (CCMR(0), 0), (BRK, 0),
                 (CTRL, 0), (CNT, 0), (PSC, 0)]:
        await expect(tb, a, e, "after async reset")


@cocotb.test(skip=True)
async def test_register_masks(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(EVT, 0xFFFF08F0)
    await expect(tb, STAT, 0)
    await expect(tb, CNT, 0)
    await expect(tb, MON, 0)
    await expect(tb, BRK, 0)
    await expect(tb, CTRL, 0)
    await tb.wr(IEN, 0xFFFFFFFF)
    await expect(tb, IEN, 0x7FFF)
    await expect(tb, MIS, 0)
    await tb.wr(IEN, 0)
    await tb.wr(PSC, 0xFFFFFFFF)
    await expect(tb, PSC, 0xFFFF)
    await tb.wr(PSC, 0x1234)
    await expect(tb, PSC, 0x1234)
    await tb.wr(ARR, 0x12345678)
    await expect(tb, ARR, 0x12345678)
    await tb.wr(ARR, 0)
    await expect(tb, ARR, 0)
    await tb.wr(RCR, 0xFFFFFFFF)
    await expect(tb, RCR, 0xFF)
    await tb.wr(SMC, 0xFFFFFFFF)
    await expect(tb, SMC, 0x7FF)
    await tb.wr(SMC, 0)
    await expect(tb, SMC, 0)
    for n in range(4):
        await tb.wr(CCMR(n), 0xFFFFFFFF)
        await expect(tb, CCMR(n), 0x7FFFFF)
    for n in range(4):
        await tb.wr(CCMR(n), 0)
        await expect(tb, CCMR(n), 0)
    await tb.wr(WDG, 0xFFFFFFFF)
    await expect(tb, WDG, 0x1FFF)
    await tb.wr(WDG, 0)
    await tb.wr(CNT, 0xDEADBEEF)
    await expect(tb, CNT, 0xDEADBEEF)
    # CTRL and DIR rule
    await tb.wr(CTRL, 0x4)
    await expect(tb, CTRL, 0x4)
    await tb.wr(CTRL, 0xFFFFFFFA)
    await expect(tb, CTRL, 0x7FFA)
    await tb.wr(CTRL, 0xFFFFFFFE)
    await expect(tb, CTRL, 0x7FFA)
    await tb.wr(CTRL, 0x4)
    await expect(tb, CTRL, 0x0)
    await tb.wr(CTRL, 0x4)
    await expect(tb, CTRL, 0x4)
    await tb.wr(CTRL, 0)
    await expect(tb, CTRL, 0)
    # read-only / no-store registers
    await tb.wr(STAT, 0xFFFFFFFF)
    await expect(tb, STAT, 0)
    for a in (MIS, MON, CAPS):
        await tb.wr(a, 0xFFFFFFFF)
        await expect(tb, a, 0)
    await tb.wr(EVT, 0)
    await expect(tb, EVT, 0)
    await expect(tb, STAT, 0)
    # unmapped / aliasing
    await tb.wr(0x58, 0xFFFFFFFF)
    await tb.wr(0x400, 0x7FFE)
    await tb.wr(0x408, 0x7FFF)
    await tb.wr(0x81C, 5)
    await expect(tb, CTRL, 0)
    await expect(tb, IEN, 0)
    await expect(tb, ARR, 0)
    await tb.wr(0x1000 | ARR, 7)
    await expect(tb, ARR, 7)
    await tb.wr(0x1F, 9)
    await expect(tb, ARR, 9)
    await expect(tb, 0x41C, 0)
    await expect(tb, 0x101C, 9)
    await expect(tb, 0x58, 0)
    # BRK full write, then break input activates (BKP=1, FLT[3]=0)
    await tb.wr(BRK, 0xFFFFFFFF)
    await expect(tb, BRK, 0x7FFFFF)
    await expect(tb, BRK, 0x7FFFF7)


# ---------------------------------------------------------------- flags / irq


@cocotb.test(skip=True)
async def test_flags_irq(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(EVT, 0xF)
    await expect(tb, STAT, 0xF)
    await expect(tb, MON, 0)
    await tb.wr(STAT, 0x5)
    await expect(tb, STAT, 0xA)
    await expect(tb, MIS, 0)
    await tb.wr(IEN, 0x2)
    assert irq(dut) == 0
    await tb.tick()
    assert irq(dut) == 1
    await expect(tb, MIS, 0x2)
    await tb.wr(STAT, 0x2)
    assert irq(dut) == 1
    await tb.tick()
    assert irq(dut) == 0
    await expect(tb, STAT, 0x8)
    # pulse mode
    await tb.wr(CTRL, 0x2000)
    await tb.wr(IEN, 0xA)
    assert irq(dut) == 0
    await tb.tick()
    assert irq(dut) == 0
    await tb.wr(EVT, 0x2)
    assert irq(dut) == 1
    await tb.tick()
    assert irq(dut) == 0
    await tb.wr(EVT, 0x8)
    assert irq(dut) == 1
    await tb.tick()
    assert irq(dut) == 0
    await tb.wr(EVT, 0x1)
    assert irq(dut) == 0
    await tb.tick()
    assert irq(dut) == 0
    await expect(tb, STAT, 0xB)
    await expect(tb, MIS, 0xA)
    await tb.wr(CTRL, 0)
    assert irq(dut) == 0
    await tb.tick()
    assert irq(dut) == 1
    # set wins over clear
    await tb.wr(ARR, 0)
    await tb.wr(CTRL, 1)
    await tb.tick(2)
    await tb.wr(STAT, 0x7FFF)
    await expect(tb, STAT, 0x10F)
    await tb.wr(CTRL, 0)


# ---------------------------------------------------------------- time base


@cocotb.test(skip=True)
async def test_up_count_prescaler(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(PSC, 2)
    await tb.wr(ARR, 9)
    await tb.wr(CTRL, 1)
    regs, _, _ = await tb.trace(CNT, 6)
    assert regs == [0, 1, 2, 3, 4, 5], regs
    await tb.wr(CNT, 100)
    regs, _, _ = await tb.trace(CNT, 3)
    assert regs == [100, 101, 102], regs
    await tb.wr(CTRL, 0)
    await tb.wr(EVT, UG)
    await expect(tb, CNT, 0)
    await expect(tb, PSC, 2)
    await expect(tb, STAT, 0x100, mask=0x100)
    await tb.wr(STAT, 0x7FFF)
    await tb.wr(IEN, 0x100)
    await tb.wr(CTRL, 1)
    regs, _, iq = await tb.trace(CNT, 36)
    assert regs == [(i // 3) % 10 for i in range(36)], regs
    assert iq == [1 if i >= 31 else 0 for i in range(36)], iq


@cocotb.test(skip=True)
async def test_down_count(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(ARR, 5)
    await tb.wr(CNT, 3)
    await tb.wr(CTRL, 5)
    regs, _, _ = await tb.trace(CNT, 12)
    assert regs == [(3 - i) % 6 for i in range(12)], regs
    await expect(tb, CTRL, 5)
    await tb.reset()
    await tb.wr(ARR, 7)
    await tb.wr(CTRL, 4)
    await tb.wr(EVT, UG)
    await expect(tb, CNT, 7)
    await tb.wr(CTRL, 0x24)
    await tb.wr(ARR, 12)
    await tb.wr(EVT, UG)
    await expect(tb, CNT, 12)
    await expect(tb, CTRL, 0x24)


@cocotb.test(skip=True)
async def test_arr_preload(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(ARR, 3)
    await tb.wr(CTRL, 0x20)
    await tb.wr(ARR, 6)
    await expect(tb, ARR, 6)
    await tb.wr(CTRL, 0x21)
    regs, _, _ = await tb.trace(CNT, 14)
    assert regs == [0, 1, 2, 3, 0, 1, 2, 3, 4, 5, 6, 0, 1, 2], regs
    await tb.reset()
    await tb.wr(ARR, 10)
    await tb.wr(CTRL, 1)
    regs, _, _ = await tb.trace(CNT, 3)
    assert regs == [0, 1, 2], regs
    await tb.wr(ARR, 4)
    regs, _, _ = await tb.trace(CNT, 4)
    assert regs == [4, 0, 1, 2], regs


@cocotb.test(skip=True)
async def test_load_mode(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(ARR, 3)
    await tb.wr(CTRL, 0x820)
    await tb.wr(ARR, 5)
    await tb.wr(CTRL, 0x821)
    regs, _, _ = await tb.trace(CNT, 12)
    assert regs == [0, 1, 2, 3] * 3, regs
    await tb.wr(CTRL, 0x820)
    await tb.wr(CNT, 0)
    await tb.wr(CTRL, 0x1821)
    regs, _, _ = await tb.trace(CNT, 12)
    assert regs == [0, 1, 2, 3, 0, 1, 2, 3, 4, 5, 0, 1], regs
    await expect(tb, CTRL, 0x821)


@cocotb.test(skip=True)
async def test_update_control(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CTRL, 0x80)
    await tb.wr(EVT, UG)
    await expect(tb, STAT, 0)
    await tb.wr(CTRL, 0)
    await tb.wr(EVT, UG)
    await expect(tb, STAT, 0x100)
    await tb.wr(STAT, 0x100)
    await tb.wr(CTRL, 0x40)
    await tb.wr(PSC, 3)
    await tb.wr(ARR, 2)
    await tb.wr(EVT, UG)
    await expect(tb, STAT, 0)
    await tb.wr(CTRL, 0x41)
    regs, _, _ = await tb.trace(CNT, 8)
    assert regs == [0, 1, 2, 0, 1, 2, 0, 1], regs
    await expect(tb, STAT, 0, mask=0x100)
    await tb.wr(CTRL, 0x81)
    await tb.tick(4)
    await expect(tb, STAT, 0x100, mask=0x100)
    await tb.wr(CTRL, 0x4000)
    await tb.wr(CNT, 5)
    await expect(tb, CNT, 0x80000005)
    await tb.wr(STAT, 0x7FFF)
    await expect(tb, CNT, 5)
    await tb.wr(CNT, 0xFFFFFFFF)
    await expect(tb, CNT, 0x7FFFFFFF)
    await tb.wr(EVT, UG)
    await expect(tb, CNT, 0x80000000)
    await tb.wr(CTRL, 0)
    await expect(tb, CNT, 0)


@cocotb.test(skip=True)
async def test_repetition(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(RCR, 2)
    await tb.wr(ARR, 1)
    await tb.wr(EVT, UG)
    await tb.wr(STAT, 0x7FFF)
    await tb.wr(IEN, 0x100)
    await tb.wr(CTRL, 0x2001)
    regs, _, iq = await tb.trace(STAT, 20)
    assert [(r >> 8) & 1 for r in regs] == [1 if i >= 6 else 0 for i in range(20)], regs
    assert iq == [1 if i in (6, 12, 18) else 0 for i in range(20)], iq
    await expect(tb, RCR, 2)


@cocotb.test(skip=False)
async def test_center_aligned(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(ARR, 3)
    await tb.wr(CTRL, 0x09)
    regs, _, _ = await tb.trace(CNT, 14)
    assert regs == [0, 1, 2, 3, 2, 1, 0, 1, 2, 3, 2, 1, 0, 1], regs
    await tb.reset()
    await tb.wr(ARR, 3)
    await tb.wr(IEN, 0x100)
    await tb.wr(CTRL, 0x2009)
    regs, _, iq = await tb.trace(CTRL, 14)
    dirs = [0, 0, 0, 0, 1, 1, 1, 0, 0, 0, 1, 1, 1, 0]
    assert regs == [0x2009 | (d << 2) for d in dirs], regs
    assert iq == [1 if i in (4, 7, 10, 13) else 0 for i in range(14)], iq
    await tb.reset()
    await tb.wr(ARR, 3)
    await tb.wr(CTRL, 0x09)
    def st(tag): print("ST", tag, "edges", tb.edges, "cnt", int(dut.u_base.cnt_q.value), "dir", int(dut.u_base.dir_r.value), "pcnt", int(dut.u_base.psc_cnt.value))
    st("after CTRL wr")
    for _ in range(5):
        await tb.tick(1); st("tick")
    await tb.wr(EVT, UG); st("after UG")
    await expect(tb, CTRL, 0x09); st("after rd CTRL")
    regs, _, _ = await tb.trace(CNT, 4)
    st("after trace"); print("REGS", regs)
    assert regs[0] == 2 and regs[1] == 3 and regs[2] == 2, regs


@cocotb.test(skip=True)
async def test_one_pulse(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(ARR, 3)
    await tb.wr(CTRL, 3)
    regs, _, _ = await tb.trace(CNT, 8)
    assert regs == [0, 1, 2, 3, 0, 0, 0, 0], regs
    await expect(tb, CTRL, 2)
    await tb.wr(RCR, 1)
    await tb.wr(EVT, UG)
    await tb.wr(CTRL, 3)
    regs, _, _ = await tb.trace(CNT, 12)
    assert regs == [0, 1, 2, 3, 0, 1, 2, 3, 0, 0, 0, 0], regs
    await expect(tb, CTRL, 2)


# ---------------------------------------------------------------- compare


@cocotb.test(skip=True)
async def test_pwm_modes(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(BRK, 0x8)
    await tb.wr(CCMR(0), 0x61)
    await tb.wr(CCMR(1), 0x75)
    await tb.wr(CCMR(2), 0x31)
    await tb.wr(CCMR(3), 0x51)
    await tb.wr(CCR(0), 2)
    await tb.wr(CCR(1), 3)
    await tb.wr(CCR(2), 1)
    await tb.wr(ARR, 4)
    await tb.wr(CTRL, 1)
    regs, pw, _ = await tb.trace(MON, 14)
    ref0 = [0, 0, 0, 0, 0, 1, 1, 1, 0, 0, 1, 1, 1, 0]
    ref1 = [0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0]
    ref2 = [0, 0, 1, 1, 1, 1, 1, 0, 0, 0, 0, 0, 1, 1]
    ref3 = [1] * 14
    exp_mon = [(ref0[i] << 4) | (ref1[i] << 5) | (ref2[i] << 6) | (ref3[i] << 7) for i in range(14)]
    assert regs == exp_mon, (regs, exp_mon)
    exp_pw = out_stage([ref0, ref1, ref2, ref3], [0, 0, 0, 0], [0, 1, 0, 0], 0, 14)
    assert pw == exp_pw, (pw, exp_pw)
    await expect(tb, STAT, 0x10F)


@cocotb.test(skip=True)
async def test_dead_time_combine(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x61)
    await tb.wr(CCMR(1), 0x301)
    await tb.wr(CCMR(2), 0x161)
    await tb.wr(CCMR(3), 0x265)
    await tb.wr(BRK, 0x808)
    await tb.wr(CCR(0), 3)
    await tb.wr(CCR(2), 2)
    await tb.wr(CCR(3), 5)
    await tb.wr(ARR, 7)
    await tb.wr(CTRL, 1)
    n = 26
    regs, pw, _ = await tb.trace(MON, n)

    def r(i, c):
        return 1 if (i >= 8 and (i % 8) <= c) else 0

    ref = [[r(i, 3) for i in range(n)], [0] * n, [r(i, 2) for i in range(n)], [r(i, 5) for i in range(n)]]
    exp_mon = [sum(ref[ch][i] << (4 + ch) for ch in range(4)) for i in range(n)]
    assert regs == exp_mon, (regs, exp_mon)
    exp_pw = out_stage(ref, [0, 3, 1, 2], [0, 0, 0, 1], 2, n)
    assert pw == exp_pw, (pw, exp_pw)


@cocotb.test(skip=True)
async def test_center_flags(dut):
    tb = TB(dut)
    await tb.start()
    firsts = {
        1: [7, None, 5, 6],
        2: [3, 1, None, 4],
        3: [3, 1, 5, 4],
    }
    for cms in (1, 2, 3):
        await tb.reset()
        await tb.wr(ARR, 4)
        await tb.wr(CCR(0), 2)
        await tb.wr(CCR(1), 0)
        await tb.wr(CCR(2), 4)
        await tb.wr(CCR(3), 3)
        await tb.wr(CTRL, (cms << 3) | 1)
        regs, _, _ = await tb.trace(STAT, 12)
        for b in range(4):
            f = firsts[cms][b]
            exp = [1 if (f is not None and i >= f) else 0 for i in range(12)]
            got = [(x >> b) & 1 for x in regs]
            assert got == exp, (cms, b, got, exp)


@cocotb.test(skip=True)
async def test_asymmetric(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(ARR, 4)
    await tb.wr(CCMR(0), 0xE0)
    await tb.wr(CCR(0), 1)
    await tb.wr(CCR(1), 3)
    await tb.wr(CTRL, 0x19)
    regs, _, _ = await tb.trace(MON, 16)
    exp = [0] * 6 + [1] * 4 + [0] * 4 + [1] * 2
    assert [(x >> 4) & 1 for x in regs] == exp, regs
    await tb.reset()
    await tb.wr(ARR, 4)
    await tb.wr(CCMR(0), 0x60)
    await tb.wr(CCR(0), 1)
    await tb.wr(CCR(1), 3)
    await tb.wr(CTRL, 0x19)
    regs, _, _ = await tb.trace(MON, 16)
    exp = [0] * 8 + [1] * 2 + [0] * 6
    assert [(x >> 4) & 1 for x in regs] == exp, regs


@cocotb.test(skip=True)
async def test_forced_and_modes(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x10)
    await tb.tick()
    await tb.wr(EVT, 0x1000)
    await expect(tb, MON, 0x10)
    await expect(tb, STAT, 0)
    await tb.wr(CCMR(0), 0x20)
    await tb.tick()
    await expect(tb, MON, 0x10)
    await tb.wr(EVT, 0x1000)
    await expect(tb, MON, 0x00)
    await tb.wr(CCMR(0), 0x30)
    await tb.wr(EVT, 0x1000)
    await expect(tb, MON, 0x10)
    await tb.wr(EVT, 0x1000)
    await expect(tb, MON, 0x00)
    await tb.wr(CCMR(0), 0x60)
    await tb.wr(EVT, 0x1000)
    await expect(tb, MON, 0x00)
    await tb.wr(CCMR(0), 0x70)
    await tb.wr(EVT, 0x1000)
    await expect(tb, MON, 0x10)
    await tb.wr(CCMR(0), 0x40)
    await expect(tb, MON, 0x10)
    await expect(tb, MON, 0x00)
    await tb.wr(CCMR(0), 0x50)
    await expect(tb, MON, 0x00)
    await expect(tb, MON, 0x10)
    await tb.wr(CCMR(0), 0x00)
    await tb.tick()
    await expect(tb, MON, 0x10)
    await tb.wr(EVT, 0x1000)
    await expect(tb, MON, 0x10)
    await tb.wr(CCMR(0), 0x22)
    await tb.wr(EVT, 0x1000)
    await expect(tb, MON, 0x10)
    await tb.wr(CCMR(1), 0x10)
    await tb.wr(CCMR(2), 0x10)
    await tb.wr(CCMR(3), 0x10)
    await tb.wr(EVT, 0xA000)
    await expect(tb, MON, 0xB0)
    await expect(tb, STAT, 0)
    await tb.wr(CTRL, 0x4)
    await tb.wr(CCMR(1), 0x40)
    await tb.tick()
    await tb.wr(CCMR(1), 0x60)
    await expect(tb, MON, 0x00, mask=0x20)
    await tb.wr(EVT, 0x2000)
    await expect(tb, MON, 0x20, mask=0x20)


@cocotb.test(skip=True)
async def test_output_preload(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(BRK, 0x8)
    await tb.wr(CTRL, 0x400)
    await tb.wr(CCMR(0), 0x55)
    await tb.tick(3)
    await expect(tb, MON, 0)
    assert pins(dut) & 1 == 0
    await expect(tb, CCMR(0), 0x55)
    await tb.wr(EVT, UG)
    regs, pw, _ = await tb.trace(MON, 4)
    assert regs == [0, 0x10, 0x10, 0x10], regs
    assert [p & 1 for p in pw] == [0, 1, 0, 0], pw
    await tb.wr(CTRL, 0xC00)
    await tb.wr(CCMR(0), 0x41)
    await tb.wr(EVT, UG)
    regs, _, _ = await tb.trace(MON, 3)
    assert regs == [0x10, 0x10, 0x10], regs
    await tb.wr(CTRL, 0x1C00)
    await tb.wr(EVT, UG)
    await tb.tick()
    await expect(tb, MON, 0)
    await expect(tb, CTRL, 0xC00)


@cocotb.test(skip=True)
async def test_compare_preload(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x8)
    await tb.wr(CCR(0), 5)
    await expect(tb, CCR(0), 5)
    await tb.wr(ARR, 9)
    await tb.wr(CTRL, 1)
    regs, _, _ = await tb.trace(STAT, 8)
    assert [x & 1 for x in regs] == [0] + [1] * 7, regs
    await tb.wr(CTRL, 0)
    await tb.wr(EVT, UG)
    await tb.wr(STAT, 0x7FFF)
    await tb.wr(CTRL, 1)
    regs, _, _ = await tb.trace(STAT, 8)
    assert [x & 1 for x in regs] == [1 if i >= 6 else 0 for i in range(8)], regs


@cocotb.test(skip=True)
async def test_output_clear(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(BRK, 0x8)
    await tb.wr(CCMR(0), 0x200051)
    await tb.tick(3)
    await expect(tb, MON, 0x10)
    await tb.wr(SMC, 0x8)
    await expect(tb, MON, 0x110)
    await expect(tb, MON, 0x100)
    await tb.wr(SMC, 0)
    await expect(tb, MON, 0x000)
    await tb.tick(2)
    await expect(tb, MON, 0x000)
    await tb.wr(EVT, UG)
    await expect(tb, MON, 0x10)


# ---------------------------------------------------------------- protection


@cocotb.test(skip=True)
async def test_soft_break(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x55)
    await tb.wr(CCMR(1), 0x41)
    await tb.wr(BRK, 0xC28)
    await tb.tick(6)
    assert pins(dut) & 3 == 0
    await tb.wr(EVT, BG)
    regs, pw, _ = await tb.trace(BRK, 6)
    assert regs == [0xC20] * 6, regs
    assert [p & 3 for p in pw] == [0, 1, 1, 1, 2, 2], pw
    await expect(tb, STAT, 0x400)
    await tb.wr(BRK, 0xC28)
    await expect(tb, BRK, 0xC20)
    await tb.wr(STAT, 0x400)
    await tb.wr(BRK, 0xC28)
    assert pins(dut) & 3 == 2
    await tb.tick()
    assert pins(dut) & 3 == 0
    await expect(tb, BRK, 0xC28)


@cocotb.test(skip=True)
async def test_break_halt(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(BRK, 0x400000)
    await tb.wr(CTRL, 1)
    await tb.tick(3)
    await tb.wr(EVT, BG)
    await expect(tb, CTRL, 0)
    await expect(tb, BRK, 0x400000)
    await tb.reset()
    await tb.wr(CTRL, 1)
    await tb.wr(EVT, BG)
    await expect(tb, CTRL, 1)


@cocotb.test(skip=True)
async def test_auto_output_enable(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(BRK, 0x8000C)
    await expect(tb, BRK, 0x8000C)
    await tb.wr(EVT, BG)
    await expect(tb, BRK, 0x80004)
    await tb.wr(STAT, 0x400)
    await tb.wr(EVT, UG)
    await expect(tb, BRK, 0x80004)
    await tb.wr(EVT, UG)
    await expect(tb, BRK, 0x80004)
    await tb.wr(EVT, UG)
    await expect(tb, BRK, 0x8000C)
    await tb.wr(EVT, BG)
    await expect(tb, BRK, 0x80004)
    for _ in range(3):
        await tb.wr(EVT, UG)
    await expect(tb, BRK, 0x80004)
    await tb.wr(STAT, 0x400)
    await tb.wr(EVT, UG)
    await expect(tb, BRK, 0x8000C)


@cocotb.test(skip=True)
async def test_break_input(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(BRK, 0x9)
    await tb.tick(2)
    await expect(tb, BRK, 0x9)
    regs, _, _ = await tb.trace(BRK, 7, {0: 0x8})
    assert regs == [9, 9, 9, 9, 1, 1, 1], regs
    await expect(tb, MON, 0x8, mask=0xF)
    await tb.wr(BRK, 0x3)
    await tb.wr(STAT, 0x400)
    await expect(tb, STAT, 0)
    await tb.wr(BRK, 0xB)
    await expect(tb, BRK, 0xB)
    await tb.tick(3)
    await expect(tb, BRK, 0xB)
    dut.cap_i.value = 0
    await tb.tick(5)
    await expect(tb, BRK, 0x3)
    await tb.wr(BRK, 0x10003)
    await tb.wr(EVT, UG)
    await tb.wr(STAT, 0x400)
    regs, _, _ = await tb.trace(STAT, 6)
    assert [(x >> 10) & 1 for x in regs] == [0, 0, 0, 0, 1, 1], regs


@cocotb.test(skip=True)
async def test_lock_levels(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(BRK, 0x518)
    await expect(tb, BRK, 0x518)
    await tb.wr(BRK, 0x510)
    await expect(tb, BRK, 0x510)
    await expect(tb, STAT, 0)
    await tb.wr(BRK, 0x910)
    await expect(tb, BRK, 0x510)
    await expect(tb, STAT, 0x4000)
    await tb.wr(STAT, 0x4000)
    await tb.wr(BRK, 0x018)
    await expect(tb, BRK, 0x518)
    await expect(tb, STAT, 0x4000)
    await tb.wr(STAT, 0x4000)
    await tb.wr(WDG, 0x29)
    await expect(tb, WDG, 0)
    await expect(tb, STAT, 0x4000)
    await tb.wr(STAT, 0x4000)
    await tb.wr(WDG, 0)
    await expect(tb, STAT, 0)
    await tb.wr(CCMR(0), 0x7FFFFF)
    await expect(tb, CCMR(0), 0x7FFFFF)
    await expect(tb, STAT, 0, mask=0x4000)
    await tb.wr(CCMR(0), 0)
    # level 1: POL writable
    await tb.reset()
    await tb.wr(BRK, 0x108)
    await tb.wr(CCMR(0), 0x45)
    await tb.tick(2)
    assert pins(dut) & 1 == 1
    # level 2
    await tb.reset()
    await tb.wr(BRK, 0x200)
    await tb.wr(CCMR(0), 0x7FFFFF)
    await expect(tb, CCMR(0), 0x7FFFFB)
    await expect(tb, STAT, 0x4000, mask=0x4000)
    await tb.wr(STAT, 0x4000)
    await tb.wr(CCMR(0), 0x45)
    await expect(tb, CCMR(0), 0x41)
    await expect(tb, STAT, 0x4000, mask=0x4000)
    await tb.wr(STAT, 0x4000)
    await tb.wr(BRK, 0x208)
    await expect(tb, BRK, 0x208)
    await expect(tb, STAT, 0, mask=0x4000)
    await tb.tick(2)
    assert pins(dut) & 1 == 0
    # level 3
    await tb.reset()
    await tb.wr(BRK, 0x308)
    await tb.wr(CCMR(0), 0x7FFFFF)
    await expect(tb, CCMR(0), 0x7FFC03)
    await expect(tb, STAT, 0x4000, mask=0x4000)
    await tb.wr(CCMR(0), 0x51)
    await expect(tb, CCMR(0), 0x01)
    await tb.tick(3)
    await expect(tb, MON, 0)
    assert pins(dut) & 1 == 0


# ---------------------------------------------------------------- capture


@cocotb.test(skip=True)
async def test_capture_fifo(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x2)
    for v in (100, 200, 300, 400):
        await tb.wr(CNT, v)
        await tb.wr(EVT, 1)
    await expect(tb, CAPS, 4)
    await expect(tb, STAT, 0x1)
    await tb.wr(CNT, 500)
    await tb.wr(EVT, 1)
    await expect(tb, STAT, 0x11)
    await expect(tb, CAPS, 4)
    await tb.wr(CCR(0), 0x77)
    await expect(tb, STAT, 0x4011)
    await tb.wr(STAT, 0x4010)
    await expect(tb, STAT, 0x1)
    await expect(tb, CCR(0), 100)
    await expect(tb, CAPS, 3)
    await expect(tb, STAT, 0x1)
    await expect(tb, CCR(0), 200)
    await expect(tb, CCR(0), 300)
    await expect(tb, CAPS, 1)
    await expect(tb, STAT, 0x1)
    await expect(tb, CCR(0), 400)
    await expect(tb, STAT, 0)
    await expect(tb, CAPS, 0)
    await expect(tb, CCR(0), 100)
    await expect(tb, CAPS, 0)
    await tb.wr(CNT, 600)
    await tb.wr(EVT, 1)
    await expect(tb, STAT, 1)
    await expect(tb, CAPS, 1)
    await expect(tb, CCR(0), 600)
    await expect(tb, STAT, 0)
    await expect(tb, CAPS, 0)


@cocotb.test(skip=True)
async def test_capture_overwrite(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x100002)
    for v in (10, 20, 30, 40, 50):
        await tb.wr(CNT, v)
        await tb.wr(EVT, 1)
    await expect(tb, CAPS, 4)
    await expect(tb, STAT, 0x11)
    for v in (20, 30, 40, 50):
        await expect(tb, CCR(0), v)
    await expect(tb, CAPS, 0)
    await tb.wr(CNT, 60)
    await tb.wr(EVT, 1)
    await tb.wr(CNT, 70)
    await tb.wr(EVT, 1)
    await expect(tb, CAPS, 2)
    await tb.wr(CCMR(0), 0)
    await tb.wr(CCMR(0), 0x100002)
    await expect(tb, CAPS, 0)
    await expect(tb, CCR(0), 50)
    await tb.wr(CCMR(0), 0)
    await tb.wr(CCR(0), 0x1234)
    await expect(tb, CCR(0), 0x1234)
    await tb.wr(CCMR(0), 0x2)
    await expect(tb, CCR(0), 0x1234)
    await expect(tb, CAPS, 0)


@cocotb.test(skip=True)
async def test_pin_capture(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x1003)
    await tb.wr(CCMR(1), 0x1403)
    await tb.wr(CCMR(2), 0x1803)
    await tb.wr(CTRL, 1)
    dut.cap_i.value = 1
    await tb.tick(10)
    dut.cap_i.value = 0
    await tb.tick(5)
    await expect(tb, CAPS, 0x111111)
    await expect(tb, STAT, 0x7, mask=0x7)
    await expect(tb, CCR(0), 3)
    await expect(tb, CCR(1), 3)
    await expect(tb, CCR(2), 3)
    await expect(tb, CAPS, 0)
    await expect(tb, STAT, 0, mask=0x7)


@cocotb.test(skip=True)
async def test_capture_prescaler(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x7003)
    await tb.wr(CCMR(1), 0x2403)
    await tb.wr(CCMR(2), 0xB803)
    await tb.wr(CTRL, 1)
    for lvl in (1, 0, 1, 0):
        dut.cap_i.value = lvl
        await tb.tick(10)
    await expect(tb, CAPS, 0x010202)
    await expect(tb, CCR(0), 13)
    await expect(tb, CCR(0), 33)
    await expect(tb, CCR(1), 13)
    await expect(tb, CCR(1), 33)
    await expect(tb, CCR(2), 33)
    await expect(tb, CAPS, 0)


@cocotb.test(skip=True)
async def test_capture_tags_restart(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(CCMR(0), 0x2)
    await tb.wr(ARR, 3)
    await tb.wr(CTRL, 1)
    await tb.tick(10)
    await tb.wr(CTRL, 0)
    await tb.wr(EVT, 1)
    await tb.wr(EVT, 1)
    await expect(tb, CAPS, 0x22)
    await tb.rd(CCR(0))
    await expect(tb, CAPS, 0x01)
    await tb.reset()
    await tb.wr(CCMR(0), 0x400002)
    await tb.wr(CNT, 50)
    await tb.wr(EVT, 1)
    await expect(tb, CNT, 0)
    await expect(tb, STAT, 0x101)
    await expect(tb, CCR(0), 50)


# ---------------------------------------------------------------- input filter model


@cocotb.test(skip=True)
async def test_filter_model(dut):
    tb = TB(dut)
    await tb.start()
    rng = Random(4321)
    configs = [
        (0, [0, 1, 3, 15], 2, 1),
        (1, [2, 0, 4, 1], 1, 0),
        (3, [1, 2, 0, 3], 3, 1),
        (2, [5, 0, 1, 2], 0, 0),
    ]
    lens = [1, 1, 2, 2, 3, 4, 6, 9, 14, 20, 30]
    for fdiv, icf, tsel, tinv in configs:
        await tb.reset()
        await tb.wr(CTRL, fdiv << 8)
        for n in range(4):
            await tb.wr(CCMR(n), icf[n] << 16)
        await tb.wr(SMC, (tsel << 4) | (tinv << 3))
        mask = [0, 1, 3, 7][fdiv]
        s1 = [0] * 4
        syn = [0] * 4
        flt = [0] * 4
        fc = [0] * 4
        runs = [0] * 4
        lv = [0] * 4
        dut.PADDR.value = MON
        for i in range(400):
            for b in range(4):
                if runs[b] == 0:
                    lv[b] ^= 1
                    runs[b] = rng.choice(lens)
                runs[b] -= 1
            val = lv[0] | (lv[1] << 1) | (lv[2] << 2) | (lv[3] << 3)
            dut.cap_i.value = val
            await tb.tick()
            got = int(dut.PRDATA.value)
            exp = flt[0] | (flt[1] << 1) | (flt[2] << 2) | (flt[3] << 3) | ((flt[tsel] ^ tinv) << 8)
            assert got == exp, f"fdiv={fdiv} i={i} got {hex(got)} exp {hex(exp)}"
            sample = ((tb.edges - 1) & mask) == 0
            for b in range(4):
                if sample:
                    if syn[b] == flt[b]:
                        fc[b] = 0
                    elif fc[b] >= icf[b]:
                        flt[b] = syn[b]
                        fc[b] = 0
                    else:
                        fc[b] += 1
                syn[b] = s1[b]
                s1[b] = (val >> b) & 1


# ---------------------------------------------------------------- trigger / slave


@cocotb.test(skip=True)
async def test_trigger_basic(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(SMC, 0x8)
    await expect(tb, STAT, 0)
    await expect(tb, STAT, 0x200)
    await expect(tb, MON, 0x100)
    await tb.wr(STAT, 0x200)
    await tb.wr(EVT, TG)
    await expect(tb, STAT, 0x200)
    await tb.wr(STAT, 0x7FFF)
    await tb.wr(SMC, 0x1)
    await tb.wr(CNT, 77)
    await tb.wr(EVT, TG)
    await expect(tb, CNT, 0)
    await expect(tb, STAT, 0x300)
    await tb.wr(SMC, 0)
    await tb.wr(CNT, 77)
    await tb.wr(STAT, 0x7FFF)
    await tb.wr(EVT, TG)
    await expect(tb, CNT, 77)
    await expect(tb, STAT, 0x200)


@cocotb.test(skip=True)
async def test_ext_clock(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(SMC, 5)
    await tb.wr(CTRL, 1)
    regs, _, _ = await tb.trace(CNT, 10, {0: 1, 5: 0})
    assert regs == [0, 0, 0, 0, 1, 1, 1, 1, 1, 1], regs
    for _ in range(6):
        dut.cap_i.value = 1
        await tb.tick(4)
        dut.cap_i.value = 0
        await tb.tick(4)
    await expect(tb, CNT, 7)
    await tb.wr(SMC, 0x105)
    for _ in range(3):
        dut.cap_i.value = 1
        await tb.tick(4)
        dut.cap_i.value = 0
        await tb.tick(4)
    await expect(tb, CNT, 13)
    await tb.wr(SMC, 0x145)
    for lvl in (1, 0, 1):
        dut.cap_i.value = lvl
        await tb.tick(4)
    await expect(tb, CNT, 15)
    await tb.wr(SMC, 0x1C5)
    for k in range(8):
        dut.cap_i.value = 0 if k % 2 == 0 else 1
        await tb.tick(4)
    await expect(tb, CNT, 16)


@cocotb.test(skip=True)
async def test_slave_modes(dut):
    tb = TB(dut)
    await tb.start()
    # gated
    await tb.wr(SMC, 2)
    await tb.wr(CTRL, 1)
    regs, _, _ = await tb.trace(CNT, 12, {0: 1, 6: 0})
    assert regs == [0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 6, 6], regs
    # start
    await tb.reset()
    await tb.wr(SMC, 3)
    regs, _, _ = await tb.trace(CNT, 8, {0: 1})
    assert regs == [0, 0, 0, 0, 0, 1, 2, 3], regs
    await expect(tb, CTRL, 1)
    # reset
    await tb.reset()
    await tb.wr(SMC, 1)
    await tb.wr(CTRL, 1)
    regs, _, _ = await tb.trace(CNT, 8, {0: 1})
    assert regs == [0, 1, 2, 3, 0, 1, 2, 3], regs
    await expect(tb, STAT, 0x300, mask=0x300)
    # reset and start
    await tb.reset()
    await tb.wr(SMC, 4)
    await tb.wr(CNT, 9)
    regs, _, _ = await tb.trace(CNT, 8, {0: 1})
    assert regs == [9, 9, 9, 9, 0, 1, 2, 3], regs
    await expect(tb, CTRL, 1)


@cocotb.test(skip=True)
async def test_encoder(dut):
    tb = TB(dut)
    await tb.start()

    async def ab(a, b):
        dut.cap_i.value = a | (b << 1)
        await tb.tick(5)

    await tb.wr(SMC, 0x6)
    await tb.wr(CTRL, 1)
    for a, b in ((1, 0), (1, 1), (0, 1), (0, 0)):
        await ab(a, b)
    await expect(tb, CNT, 4)
    await expect(tb, CTRL, 1)
    await expect(tb, STAT, 0, mask=0x1800)
    await ab(0, 1)
    await ab(1, 1)
    await expect(tb, CNT, 2)
    await expect(tb, CTRL, 5)
    await expect(tb, STAT, 0x1000, mask=0x1800)
    await ab(0, 0)
    await expect(tb, CNT, 2)
    await expect(tb, STAT, 0x800, mask=0x800)
    await tb.wr(BRK, 0x100008)
    await expect(tb, BRK, 0x100008)
    await ab(1, 1)
    await expect(tb, BRK, 0x100000)
    await expect(tb, STAT, 0x400, mask=0x400)
    await expect(tb, CNT, 2)
    # ENCM = 1
    await tb.wr(SMC, 0x206)
    await tb.wr(CNT, 0)
    for a, b in ((0, 1), (0, 0), (1, 0), (1, 1)):
        await ab(a, b)
    await expect(tb, CNT, 2)
    # ENCM = 2
    await tb.wr(SMC, 0x406)
    for a, b in ((0, 1), (0, 0), (1, 0), (1, 1)):
        await ab(a, b)
    await expect(tb, CNT, 4)
    # ENCM = 3
    await tb.wr(SMC, 0x606)
    for a, b in ((0, 1), (0, 0), (1, 0), (1, 1)):
        await ab(a, b)
    await expect(tb, CNT, 5)
    await ab(0, 1)
    await ab(1, 1)
    await expect(tb, CNT, 4)
    await tb.wr(CTRL, 1)
    await expect(tb, CTRL, 5)
    await tb.wr(STAT, 0x7FFF)
    await ab(0, 0)
    await expect(tb, STAT, 0, mask=0x800)
    await ab(1, 1)
    await expect(tb, CNT, 3)
    await expect(tb, STAT, 0, mask=0x800)


# ---------------------------------------------------------------- watchdog


@cocotb.test(skip=True)
async def test_watchdog(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(IEN, 0x2000)
    await tb.wr(WDG, 0x2F)
    regs, _, iq = await tb.trace(WDG, 14)
    assert regs == [0x2F | ((i % 6) << 16) for i in range(14)], regs
    assert iq == [1 if i >= 7 else 0 for i in range(14)], iq
    await tb.wr(CTRL, 1)
    await tb.tick(3)
    await expect(tb, WDG, 0x2F)
    # with sample divider
    await tb.reset()
    await tb.wr(CTRL, 0x100)
    await tb.wr(WDG, 0x2F)
    e0 = tb.edges
    n = 30
    exp = [0]
    wdc = 0
    for i in range(1, n):
        k = e0 + i
        if ((k - 1) & 1) == 0:
            wdc = 0 if wdc == 5 else wdc + 1
        exp.append(wdc)
    regs, _, _ = await tb.trace(WDG, n)
    assert regs == [0x2F | (w << 16) for w in exp], (regs, exp)
    # timeout as break source
    await tb.reset()
    await tb.wr(BRK, 0x200008)
    await tb.wr(WDG, 0x1)
    await tb.tick(2)
    await expect(tb, BRK, 0x200000)
    await expect(tb, STAT, 0x2400, mask=0x2400)
