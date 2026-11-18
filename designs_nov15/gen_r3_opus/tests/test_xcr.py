"""Directed tests for the rules added or tightened in the Nov 15 version of gen_timer.

Each test names the spec.md section it checks. Only top-level ports are used.

Timing used throughout: every helper starts and ends just after a falling edge of PCLK.
A transfer takes two cycles (setup, access); its effect edge is the rising edge that ends
the access cycle, and the helper returns half a cycle after that edge. So a transfer issued
right after another one has its effect edge two edges later, and `idle(n)` adds n edges.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

CTRL, IER, SR, EGR = 0x00, 0x04, 0x08, 0x0C
CCER, CNT, PSC, ARR = 0x20, 0x24, 0x28, 0x2C
RCR, SMCR, BDTR, CTRL2 = 0x40, 0x44, 0x48, 0x4C
XCR, OCNT, REP = 0x50, 0x54, 0x58


def CCMR(n):
    return 0x10 + 4 * n


# XCR bits
RETRIG, OVFX, UNFX, SAT, PSCIM, RCLR, CFGLK = (1 << i for i in range(7))


class Bus:
    def __init__(self, dut):
        self.dut = dut

    async def start(self):
        d = self.dut
        cocotb.start_soon(Clock(d.PCLK, 10, "ns").start())
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        for _ in range(3):
            await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        d.PRESETn.value = 1
        await FallingEdge(d.PCLK)

    async def _xfer(self, addr, data, write):
        d = self.dut
        d.PSEL.value = 1
        d.PENABLE.value = 0
        d.PWRITE.value = int(write)
        d.PADDR.value = addr
        d.PWDATA.value = data if write else 0
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await Timer(1, "ns")
        val = int(d.PRDATA.value)
        await FallingEdge(d.PCLK)          # passes the effect edge
        d.PSEL.value = 0
        d.PENABLE.value = 0
        return val

    async def wr(self, addr, data):
        await self._xfer(addr, data, True)

    async def rd(self, addr):
        return await self._xfer(addr, 0, False)

    async def idle(self, n):
        for _ in range(n):
            await FallingEdge(self.dut.PCLK)

    async def pin_rise_then(self, bit):
        """Raise cap_i[bit] now and wait so that a transfer issued next has its access cycle
        in the cycle with that pin's rising edge (2 synchronizer edges + 1 filter edge, ICF = 0,
        CKD = 0: the pin edge is in the cycle that ends at the 4th rising edge from now)."""
        d = self.dut
        d.cap_i.value = int(d.cap_i.value) | (1 << bit)
        await self.idle(2)


async def setup(dut):
    b = Bus(dut)
    await b.start()
    return b


@cocotb.test()
async def test_new_registers_reset(dut):
    """Register map: XCR, OCNT and REP reset to 0; OCNT ignores writes; 0x05C is unmapped."""
    b = await setup(dut)
    assert await b.rd(XCR) == 0
    assert await b.rd(OCNT) == 0
    assert await b.rd(REP) == 0
    await b.wr(OCNT, 0xFFFF)
    assert await b.rd(OCNT) == 0
    await b.wr(XCR, 0xFFFFFFFF)
    assert await b.rd(XCR) == 0x7F
    await b.wr(0x5C, 0xFFFFFFFF)
    assert await b.rd(0x5C) == 0


@cocotb.test()
async def test_retrig_restarts_counter(dut):
    """Trigger input and slave modes / Update event and reinitialization:
    SMS = 110 with RETRIG = 1 makes every trigger event a reinitialization."""
    b = await setup(dut)
    await b.wr(ARR, 1000)
    await b.wr(SMCR, 6)                    # trigger mode, TS = 0
    await b.wr(XCR, RETRIG)
    await b.wr(EGR, 0x20)                  # TG at edge E: CEN = 1 and reinit (CNT = 0)
    assert await b.rd(CNT) == 1            # value after E+1
    sr = await b.rd(SR)
    assert sr & 0x21 == 0x21, hex(sr)      # UIF (reinit, URS = 0) and TIF
    await b.idle(20)
    assert await b.rd(CNT) == 25           # value after E+25
    await b.wr(SR, 0x21)
    await b.wr(EGR, 0x20)                  # retrigger: restart from 0
    assert await b.rd(CNT) == 1
    assert (await b.rd(SR)) & 1 == 1
    # RETRIG = 0: a trigger while running only (re)sets CEN, no restart, no UIF
    await b.wr(XCR, 0)
    await b.idle(10)
    await b.wr(SR, 0x21)
    c0 = await b.rd(CNT)
    await b.wr(EGR, 0x20)
    c1 = await b.rd(CNT)
    assert c1 == c0 + 4, (c0, c1)
    assert (await b.rd(SR)) & 0x21 == 0x20


@cocotb.test()
async def test_retrig_one_pulse(dut):
    """One-pulse mode + trigger mode + RETRIG: a trigger during the pulse restarts it, so the
    one-pulse stop comes later; CEN set by the trigger happens whatever RETRIG is."""
    b = await setup(dut)
    await b.wr(ARR, 9)
    await b.wr(SMCR, 6)
    await b.wr(XCR, RETRIG)
    await b.wr(CTRL, 0x0C)                 # OPM, URS, CEN = 0
    await b.wr(EGR, 0x20)                  # E: start, CNT = 0; last wrap would be at E+10
    await b.idle(4)
    await b.wr(EGR, 0x20)                  # E+6: restart, CNT = 0; stop now at E+16
    await b.idle(4)
    # reads return the value before their effect edge
    assert (await b.rd(CTRL)) & 1 == 1     # access ends E+12: without the restart CEN = 0
    assert (await b.rd(CTRL)) & 1 == 1     # E+14
    assert (await b.rd(CTRL)) & 1 == 1     # E+16: the last wrap clears CEN on this edge
    assert (await b.rd(CTRL)) & 1 == 0     # E+18
    assert await b.rd(CNT) == 0


@cocotb.test()
async def test_counted_wraps_center(dut):
    """Repetition counter (counted wraps) + center-aligned counting: OVFX / UNFX remove
    overflows / underflows from the repetition count but not from the counting itself."""
    b = await setup(dut)
    expect = {0: 243, OVFX: 249, UNFX: 249, OVFX | UNFX: 255}
    for x, rep in expect.items():
        await b.wr(XCR, x)
        await b.wr(ARR, 4)
        await b.wr(RCR, 255)
        await b.wr(CTRL, 0x21)             # center-aligned mode 1, CEN
        await b.wr(EGR, 1)                 # UG at E: CNT = 0, DIR = 0, REP = 255
        await b.idle(50)
        got = await b.rd(REP)              # value after E+51: 6 overflows and 6 underflows
        assert got == rep, (x, got, rep)
        assert await b.rd(CNT) == 3        # value after E+53, same for every setting
        await b.wr(CTRL, 0)


@cocotb.test()
async def test_counted_wraps_update_and_opm(dut):
    """Repetition counter / One-pulse mode: only counted wraps are last wraps."""
    b = await setup(dut)
    await b.wr(ARR, 5)
    await b.wr(XCR, OVFX)
    await b.wr(CTRL, 0x09)                 # OPM, CEN, up-counting
    await b.idle(30)
    assert (await b.rd(CTRL)) & 1 == 1     # overflows not counted: never stops
    assert (await b.rd(SR)) & 1 == 0       # and no update event
    await b.wr(XCR, UNFX)                  # up-counting has no underflows to exclude
    await b.idle(10)
    assert (await b.rd(CTRL)) & 1 == 0
    assert (await b.rd(SR)) & 1 == 1
    # center-aligned with UNFX: only overflows give update events
    await b.wr(SR, 1)
    await b.wr(CTRL, 0x25)                 # center mode 1, URS, CEN
    await b.wr(EGR, 1)                     # E: CNT = 0, DIR = 0, no UIF (URS)
    # ARR = 5: overflows (counted) at E+5, E+15; underflow (not counted) at E+10
    await b.idle(3)
    assert (await b.rd(SR)) & 1 == 0       # value after E+4
    assert (await b.rd(SR)) & 1 == 1       # after E+6: overflow at E+5 was a last wrap
    await b.wr(SR, 1)                      # cleared at E+9
    assert (await b.rd(SR)) & 1 == 0       # after E+10: the underflow is not counted
    assert (await b.rd(SR)) & 1 == 0       # after E+12
    await b.idle(2)
    assert (await b.rd(SR)) & 1 == 1       # after E+16: overflow at E+15


@cocotb.test()
async def test_saturating_count(dut):
    """Counter (SAT): edge-aligned counting clamps at AR / 0 and still overflows/underflows."""
    b = await setup(dut)
    await b.wr(ARR, 5)
    await b.wr(XCR, SAT)
    await b.wr(CTRL, 0x01)
    await b.idle(20)
    assert await b.rd(CNT) == 5
    await b.wr(SR, 1)
    await b.idle(2)
    assert (await b.rd(SR)) & 1 == 1       # an overflow at every step at the top
    await b.wr(CNT, 100)                   # CNT above AR: next step clamps to AR
    assert await b.rd(CNT) == 5
    await b.wr(CTRL, 0x11)                 # down-counting
    await b.idle(10)
    assert await b.rd(CNT) == 0
    await b.wr(SR, 1)
    await b.idle(2)
    assert (await b.rd(SR)) & 1 == 1       # underflows at 0
    # SAT = 0: underflow reloads
    await b.wr(XCR, 0)
    await b.wr(CNT, 0)                     # W: CNT = 0; step at W+1 underflows to ARR
    assert await b.rd(CNT) == 5            # value after W+1


@cocotb.test()
async def test_saturating_clamp_uses_old_ar(dut):
    """Counter (SAT) + Preload registers (ARPE): the clamp uses AR before the edge even on the
    update event that loads a new active auto-reload value."""
    b = await setup(dut)
    await b.wr(ARR, 5)
    await b.wr(XCR, SAT)
    await b.wr(CTRL, 0x81)                 # ARPE, CEN (active value = 5 while ARPE was 0)
    await b.idle(12)
    assert await b.rd(CNT) == 5
    await b.wr(ARR, 9)                     # W: preload only
    assert await b.rd(CNT) == 5            # step at W+1: overflow + update, clamp to old 5
    assert await b.rd(CNT) == 7            # value after W+3
    await b.idle(10)
    assert await b.rd(CNT) == 9


@cocotb.test()
async def test_center_ignores_sat(dut):
    """Counter: SAT has no effect on center-aligned counting."""
    b = await setup(dut)
    await b.wr(ARR, 4)
    await b.wr(XCR, SAT)
    await b.wr(CTRL, 0x21)
    await b.wr(EGR, 1)                     # E
    await b.idle(50)
    assert await b.rd(CNT) == 3            # value after E+51 (51 mod 8 = 3)


@cocotb.test()
async def test_psc_immediate_load(dut):
    """Prescaler and counter ticks (immediate prescaler load)."""
    b = await setup(dut)
    await b.wr(ARR, 1000)
    await b.wr(XCR, PSCIM)
    await b.wr(PSC, 3)                     # CEN = 0: active prescaler = 3 now
    await b.wr(CTRL, 1)                    # E
    await b.idle(39)
    assert await b.rd(CNT) == 10           # value after E+40 = 40 / 4
    # PSCIM = 1 but CEN = 1: buffered as usual
    await b.wr(PSC, 0)
    c0 = await b.rd(CNT)
    await b.idle(14)
    c1 = await b.rd(CNT)
    assert c1 - c0 == 4, (c0, c1)          # still dividing by 4 over 16 edges


@cocotb.test()
async def test_psc_buffered_without_pscim(dut):
    """Prescaler: with PSCIM = 0 a PSC write while stopped changes only the PSC register."""
    b = await setup(dut)
    await b.wr(ARR, 1000)
    await b.wr(PSC, 3)
    await b.wr(CTRL, 1)                    # E
    await b.idle(39)
    assert await b.rd(CNT) == 40


@cocotb.test()
async def test_psc_immediate_wins_over_update(dut):
    """Prescaler (immediate load) vs Update event in the same cycle: the PSC write's data wins
    over the update event's copy of the old PSC register."""
    b = await setup(dut)
    await b.wr(ARR, 1000)
    await b.wr(XCR, PSCIM)
    await b.wr(SMCR, 4)                    # reset mode, trigger = pin 0
    await b.pin_rise_then(0)
    await b.wr(PSC, 3)                     # same cycle as the reset-mode trigger (update event)
    sr = await b.rd(SR)
    assert sr & 0x21 == 0x21, hex(sr)      # the trigger and its update event happened
    await b.wr(CTRL, 1)                    # E
    await b.idle(39)
    assert await b.rd(CNT) == 10


@cocotb.test()
async def test_rep_write_vs_last_wrap(dut):
    """Repetition counter: a REP write wins over the reload at a last wrap, and the last-wrap
    decision uses REP before the edge."""
    b = await setup(dut)
    await b.wr(ARR, 9)
    await b.wr(RCR, 3)
    await b.wr(CTRL, 0x05)                 # URS, CEN
    await b.wr(EGR, 1)                     # E: CNT = 0, REP = 3, no UIF
    assert await b.rd(REP) == 3
    await b.wr(REP, 0)                     # E+4
    await b.idle(4)
    await b.wr(REP, 7)                     # E+10: overflow with REP = 0 before the edge
    assert (await b.rd(SR)) & 1 == 1       # last wrap: update event
    assert await b.rd(REP) == 7            # write won over the reload to RCR
    await b.idle(6)
    assert await b.rd(REP) == 6            # counted wrap at E+20


@cocotb.test()
async def test_rep_write_vs_reinit(dut):
    """Repetition counter: a REP write wins over a reinitialization in the same cycle."""
    b = await setup(dut)
    await b.wr(RCR, 5)
    await b.wr(SMCR, 4)
    await b.pin_rise_then(0)
    await b.wr(REP, 2)                     # same cycle as the reset-mode trigger
    assert (await b.rd(SR)) & 0x21 == 0x21
    assert await b.rd(REP) == 2
    await b.wr(EGR, 1)                     # plain reinit
    assert await b.rd(REP) == 5


@cocotb.test()
async def test_overcapture_count(dut):
    """Input capture (overcapture count): saturates at 15, cleared with CCnOF."""
    b = await setup(dut)
    await b.wr(CCMR(0), 1)
    await b.wr(CCMR(3), 1)
    await b.wr(CCER, 0x1001)
    await b.wr(EGR, 0x02)                  # first capture: CC0IF, no overcapture
    assert await b.rd(OCNT) == 0
    for _ in range(3):
        await b.wr(EGR, 0x02)
    assert await b.rd(OCNT) == 3
    for _ in range(17):
        await b.wr(EGR, 0x02)
    assert await b.rd(OCNT) == 15
    assert (await b.rd(SR)) & (1 << 9)
    await b.wr(SR, 1 << 9)
    assert await b.rd(OCNT) == 0
    assert (await b.rd(SR)) & 0x202 == 0x002
    await b.wr(EGR, 0x02)
    assert await b.rd(OCNT) == 1
    await b.wr(EGR, 0x10)                  # channel 3: first capture
    await b.wr(EGR, 0x10)                  # overcapture
    assert await b.rd(OCNT) == 0x1001
    await b.wr(SR, 1 << 12)
    assert await b.rd(OCNT) == 0x0001


@cocotb.test()
async def test_overcapture_count_clear_same_edge(dut):
    """Input capture (overcapture count) + Status flags: an overcapture on the clearing edge
    leaves CCnOF = 1 and a count of 1."""
    b = await setup(dut)
    await b.wr(CCMR(0), 1)
    await b.wr(CCER, 0x0001)               # rising edges of pin 0
    await b.wr(EGR, 0x02)
    await b.wr(EGR, 0x02)
    await b.wr(EGR, 0x02)
    assert await b.rd(OCNT) == 2
    await b.pin_rise_then(0)
    await b.wr(SR, 1 << 9)                 # same edge as the pin capture (CC0IF = 1)
    assert await b.rd(OCNT) == 1
    assert (await b.rd(SR)) & (1 << 9)


@cocotb.test()
async def test_clear_on_read(dut):
    """Status flags (clear on read): RCLR = 1 makes an SR read clear every flag (and OCNT)."""
    b = await setup(dut)
    await b.wr(EGR, 0xE4)                  # CC1G (output mode), TG, COMG, BG
    want = (1 << 2) | (1 << 5) | (1 << 7) | (1 << 8)
    assert await b.rd(SR) == want
    assert await b.rd(SR) == want          # RCLR = 0: no side effect
    await b.wr(XCR, RCLR)
    assert await b.rd(SR) == want          # shows the flags before the clear
    assert await b.rd(SR) == 0
    # overcapture count cleared too
    await b.wr(XCR, 0)
    await b.wr(CCMR(0), 1)
    await b.wr(CCER, 1)
    await b.wr(EGR, 0x02)
    await b.wr(EGR, 0x02)
    assert await b.rd(OCNT) == 1
    await b.wr(XCR, RCLR)
    assert await b.rd(SR) == 0x202
    assert await b.rd(OCNT) == 0
    # IRQ follows the cleared flags one edge later
    await b.wr(IER, 1 << 5)
    await b.wr(EGR, 0x20)
    await b.idle(1)
    assert int(dut.IRQ.value) == 1
    await b.rd(SR)
    await b.idle(1)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_clear_on_read_set_wins(dut):
    """Status flags: a hardware set on the edge of a clearing SR read wins."""
    b = await setup(dut)
    await b.wr(XCR, RCLR)
    await b.wr(SMCR, 4)                    # reset mode: pin trigger sets TIF and UIF
    await b.pin_rise_then(0)
    first = await b.rd(SR)                 # same cycle as the trigger
    assert first & 0x21 == 0, hex(first)
    assert (await b.rd(SR)) & 0x21 == 0x21
    assert await b.rd(SR) == 0


@cocotb.test()
async def test_config_lock(dut):
    """Direction (configuration lock): while CFGLK = 1 and CEN = 1, CTRL writes do not change
    CMS or DIR; the lock uses CEN before the edge."""
    b = await setup(dut)
    await b.wr(XCR, CFGLK)
    await b.wr(CTRL, 0x01)                 # not locked (CEN was 0)
    await b.wr(CTRL, 0x21)                 # locked: CMS stays 00
    assert (await b.rd(CTRL)) == 0x01
    await b.wr(CTRL, 0x11)                 # locked: DIR stays 0
    assert (await b.rd(CTRL)) == 0x01
    await b.wr(CTRL, 0x30)                 # locked (CEN before = 1): CEN -> 0, CMS / DIR kept
    assert (await b.rd(CTRL)) == 0x00
    await b.wr(CTRL, 0x20)                 # CEN was 0: CMS written
    assert (await b.rd(CTRL)) == 0x20
    await b.wr(CTRL, 0x21)
    await b.wr(CTRL, 0x8B)                 # locked: UDIS, OPM, ARPE written, CMS stays 01
    assert (await b.rd(CTRL)) & ~0x10 == 0xAB
    # without the lock CMS follows the write while running
    await b.wr(XCR, 0)
    await b.wr(CTRL, 0x01)
    await b.wr(CTRL, 0x41)
    assert (await b.rd(CTRL)) & ~0x10 == 0x41
