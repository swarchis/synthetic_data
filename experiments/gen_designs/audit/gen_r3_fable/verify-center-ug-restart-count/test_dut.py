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



@cocotb.test()
async def test_center_aligned(dut):
    tb = TB(dut)
    await tb.start()
    await tb.wr(ARR, 3)
    await tb.wr(CTRL, 0x09)
    for i in range(5):
        await tb.tick(1)
        print("tick", i, "cnt", int(dut.PRDATA.value), "rd CNT model n/a")
    tb.dut.PADDR.value = CNT
    await tb.wr(EVT, UG)
    v = await tb.rd(CNT)  # PRDATA = CNT just after the UG edge
    print("CNT after UG edge (read on next edge):", v)
    await tb.reset()
    await tb.wr(ARR, 3)
    await tb.wr(CTRL, 0x09)
    await tb.tick(5)
    await tb.wr(EVT, UG)
    c = await tb.rd(CTRL)
    print("CTRL read", hex(c))
    regs, _, _ = await tb.trace(CNT, 6)
    print("trace", regs)
