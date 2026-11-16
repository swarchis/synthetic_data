"""Directed cocotb tests for the rules added or changed in the Nov 15 version of gen_spiflash.

Each test names the spec.md section it checks. Only top-level ports are used. All inputs change on
falling PCLK edges; "an edge" is a rising PCLK edge, as in the spec.
"""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

R = dict(CTRL=0x00, CLKDIV=0x04, CSTIME=0x08, CMD=0x0C, ADDR=0x10, LEN=0x14, REMAIN=0x18, TXDATA=0x1C,
         RXDATA=0x20, STATUS=0x24, WMARK=0x28, AUXOP=0x2C, POLLCFG=0x30, POLLIVL=0x34, POLLTMO=0x38,
         POLLSTAT=0x3C, POLLTMR=0x40, ERRSTAT=0x44, RIS=0x48, IE=0x4C, MIS=0x50, XCTRL=0x54, XSTAT=0x58)

CLOCK_RUNNING = [False]

# XCTRL fields
CHAIN, SOFTABT, DIVLOCK, ERRCOR, RXOVW = 1, 2, 4, 8, 16


def awrap(n):
    return n << 5


def pmax(n):
    return n << 8


def stage(st):
    return (st >> 1) & 7


def phase(st):
    return (st >> 8) & 7


class Dut:
    def __init__(self, dut):
        self.d = dut

    async def start(self):
        d = self.d
        if not CLOCK_RUNNING[0]:                          # one clock per test
            cocotb.start_soon(Clock(d.PCLK, 10, unit="ns").start())
            CLOCK_RUNNING[0] = True
            await Timer(1, "ns")
        for s in (d.PSEL, d.PENABLE, d.PWRITE, d.PADDR, d.PWDATA):
            s.value = 0
        d.miso_i.value = 1
        d.PRESETn.value = 0
        for _ in range(3):
            await FallingEdge(d.PCLK)
        d.PRESETn.value = 1
        await FallingEdge(d.PCLK)

    async def write(self, reg, data):
        """A two-cycle APB write; returns at the falling edge after the access edge (bus idle)."""
        d = self.d
        d.PSEL.value, d.PWRITE.value, d.PENABLE.value = 1, 1, 0
        d.PADDR.value, d.PWDATA.value = R[reg], data
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await FallingEdge(d.PCLK)
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 0, 0, 0

    async def read(self, reg):
        """A two-cycle APB read transfer; returns PRDATA of the access cycle (value before the edge)."""
        d = self.d
        d.PSEL.value, d.PWRITE.value, d.PENABLE.value, d.PADDR.value = 1, 0, 0, R[reg]
        await FallingEdge(d.PCLK)
        d.PENABLE.value = 1
        await Timer(1, "ns")
        v = int(d.PRDATA.value)
        await FallingEdge(d.PCLK)
        d.PSEL.value, d.PENABLE.value = 0, 0
        return v

    async def peek(self, reg):
        """PRDATA without a transfer (PSEL = 0): no side effects, no clock edge consumed."""
        d = self.d
        d.PSEL.value, d.PENABLE.value, d.PADDR.value = 0, 0, R[reg]
        await Timer(1, "ns")
        return int(d.PRDATA.value)

    async def cycles(self, n):
        for _ in range(n):
            await FallingEdge(self.d.PCLK)

    async def stream(self, reg, data, write=True, stop=None, max_edges=5000):
        """A transfer on every edge (PSEL = PENABLE = 1 held). After each edge `stop(state)` is called with
        the post-edge port values; the stream ends at the falling edge after the first edge where it returns
        True (or after max_edges). Returns the list of per-edge records."""
        d = self.d
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 1, 1, 1 if write else 0
        d.PADDR.value, d.PWDATA.value = R[reg], data
        recs = []
        prev_cs = int(d.cs_n_o.value)
        for _ in range(max_edges):
            await Timer(1, "ns")
            before = int(d.PRDATA.value)
            await RisingEdge(d.PCLK)
            await ReadOnly()
            cs = int(d.cs_n_o.value)
            rec = dict(prdata_before=before, prdata_after=int(d.PRDATA.value), cs=cs,
                       cs_rose=(prev_cs == 0 and cs == 1), cs_fell=(prev_cs == 1 and cs == 0))
            prev_cs = cs
            recs.append(rec)
            await FallingEdge(d.PCLK)
            if stop is not None and stop(rec):
                break
        d.PSEL.value, d.PENABLE.value, d.PWRITE.value = 0, 0, 0
        return recs

    async def wait_idle(self, limit=20000):
        for _ in range(limit):
            if (await self.peek("STATUS")) & 1 == 0:
                return
            await FallingEdge(self.d.PCLK)
        raise AssertionError("operation did not end")

    async def wait_status(self, cond, limit=5000):
        for _ in range(limit):
            st = await self.peek("STATUS")
            if cond(st):
                return st
            await FallingEdge(self.d.PCLK)
        raise AssertionError("status condition not reached")


async def fresh(dut):
    t = Dut(dut)
    await t.start()
    return t


# ---------------------------------------------------------------------------------------------------------
@cocotb.test()
async def test_chain_on_completion_edge(dut):
    """spec "Operations" / Starting (XCTRL.CHAIN): a CMD write on the completion edge is accepted and the new
    operation starts on that edge; without CHAIN it is rejected; an end by timeout is not a completion."""
    CLOCK_RUNNING[0] = False
    for chain in (1, 0):
        t = await fresh(dut)
        await t.write("XCTRL", CHAIN if chain else 0)
        await t.write("CTRL", 1)
        await t.write("CMD", 0x9F)                         # opcode only, LEN = 0
        recs = await t.stream("CMD", 0xAB, stop=lambda r: r["cs_rose"])
        assert recs[-1]["cs_rose"]
        st = await t.peek("STATUS")
        cmd = await t.peek("CMD")
        ris = await t.peek("RIS")
        assert ris & 1, "RIS.DONE must be set by the completion"
        if chain:
            assert st & 1 and stage(st) == 3, f"chained op should be in STAGE 3, STATUS={st:#x}"
            assert cmd == 0xAB
        else:
            assert stage(st) == 0 and cmd == 0x9F
        assert (await t.peek("ERRSTAT")) & 1, "the writes while busy were rejected"
        await t.wait_idle()

    # Timeout (status byte limit) is not a completion: the chained write is rejected.
    t = await fresh(dut)
    await t.write("XCTRL", CHAIN | pmax(1))
    await t.write("POLLIVL", 2)
    await t.write("CTRL", 1)
    dut.miso_i.value = 1                                    # status 0xFF: never ready (MASK 0x01, MATCH 0)
    await t.write("CMD", 0x20000 | 0x9F)                    # command frame, then polling
    n = [0]

    def second_rise(r):
        n[0] += r["cs_rose"]
        return n[0] == 2
    await t.stream("CMD", 0xAB, stop=second_rise)
    st = await t.peek("STATUS")
    assert stage(st) == 0, f"STATUS={st:#x}"
    assert (await t.peek("CMD")) == 0x20000 | 0x9F
    ris = await t.peek("RIS")
    assert ris & 4 and not ris & 1


@cocotb.test()
async def test_soft_abort_waits_for_frame_end(dut):
    """spec "Abort" (Immediate abort / Soft abort) and the abort-pending rules: with SOFTABT the frame runs to
    its end, then the operation ends with RIS.ABT; without it chip select rises at the next tick."""
    CLOCK_RUNNING[0] = False
    for soft in (1, 0):
        t = await fresh(dut)
        await t.write("XCTRL", SOFTABT if soft else 0)
        await t.write("CLKDIV", 3)
        await t.write("LEN", 3)
        await t.write("CTRL", 1)
        await t.write("CMD", 0x20000 | 0x103)              # READ, 3 address bytes, receive 3, then POLL
        await t.wait_status(lambda s: phase(s) == 3)
        await t.write("CTRL", 0x101)                       # abort request
        st = await t.peek("STATUS")
        assert st & 0x10, "ABORTP set"
        n = 0
        while (await t.peek("STATUS")) & 0x20:             # CSACT
            st = await t.peek("STATUS")
            if soft:
                assert st & 0x10, "pending flag holds while the frame runs"
            n += 1
            await t.cycles(1)
        st = await t.peek("STATUS")
        ris = await t.peek("RIS")
        assert stage(st) == 0 and not st & 0x10
        assert ris & 8 and not ris & 1 and not ris & 4
        rem = await t.peek("REMAIN")
        if soft:
            assert rem == 0 and ((st >> 20) & 0xF) == 3, "all three bytes were received"
            assert n > 50
        else:
            assert rem == 3 and n <= 4

    # Between frames a soft abort is carried out at the next tick.
    t = await fresh(dut)
    await t.write("XCTRL", SOFTABT)
    await t.write("POLLIVL", 300)
    await t.write("CTRL", 1)
    await t.write("CMD", 0x20000 | 0x9F)
    await t.wait_status(lambda s: stage(s) == 4)
    await t.write("CTRL", 0x101)
    await t.cycles(2)
    st = await t.peek("STATUS")
    assert stage(st) == 0 and (await t.peek("RIS")) & 8


@cocotb.test()
async def test_divlock_frame_divider(dut):
    """spec "Ticks" (reload value, frame divider): with DIVLOCK a DIV write during a frame takes effect only
    after the frame; without it the SCK period changes inside the frame."""
    CLOCK_RUNNING[0] = False
    for lock in (1, 0):
        t = await fresh(dut)
        await t.write("XCTRL", DIVLOCK if lock else 0)
        await t.write("CLKDIV", 1)
        await t.write("LEN", 2)
        await t.write("CTRL", 1)
        await t.write("CMD", 0xF00B)                        # opcode, 15 dummy slots, 2 receive bytes
        await t.wait_status(lambda s: phase(s) == 4)
        await t.write("CLKDIV", 5)
        rises, prev, cyc = [], int(dut.sck_o.value), 0
        while int(dut.cs_n_o.value) == 0:
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            cyc += 1
            s = int(dut.sck_o.value)
            if s and not prev:
                rises.append(cyc)
            prev = s
            await FallingEdge(dut.PCLK)
        gaps = [b - a for a, b in zip(rises, rises[1:])]
        if lock:
            assert gaps and all(g == 4 for g in gaps), gaps
        else:
            assert gaps[-1] == 12, gaps
        # the next frame uses the new divider in both cases
        await t.wait_idle()
        await t.write("LEN", 0)
        await t.write("CMD", 0x9F)
        await t.wait_status(lambda s: phase(s) == 2)
        rises, prev, cyc = [], int(dut.sck_o.value), 0
        while int(dut.cs_n_o.value) == 0:
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            cyc += 1
            s = int(dut.sck_o.value)
            if s and not prev:
                rises.append(cyc)
            prev = s
            await FallingEdge(dut.PCLK)
        gaps = [b - a for a, b in zip(rises, rises[1:])]
        assert gaps and all(g == 12 for g in gaps), gaps


async def rx_overflow_setup(t, xctrl):
    """DIV = 0 and RXDLY = 3: the ninth receive byte starts before the eighth completes, so it completes with
    the RX FIFO full (spec "Frames" stall start test, "MISO sampling")."""
    await t.write("XCTRL", xctrl)
    await t.write("CLKDIV", 0x300)
    await t.write("LEN", 9)
    await t.write("CTRL", 1)


async def lfsr_miso(dut, n):
    x = 0xACE1
    for _ in range(n):
        await FallingEdge(dut.PCLK)
        x = ((x >> 1) | ((((x >> 0) ^ (x >> 2) ^ (x >> 3) ^ (x >> 5)) & 1) << 15)) & 0xFFFF
        dut.miso_i.value = x & 1


@cocotb.test()
async def test_errstat_clear_on_read(dut):
    """spec "Errors" (ERRCOR) and "Conventions" (sticky flags: the set wins over a same-edge clear)."""
    CLOCK_RUNNING[0] = False
    for cor in (1, 0):
        t = await fresh(dut)
        await t.write("XCTRL", ERRCOR if cor else 0)
        await t.write("CMD", 0x9F)                          # EN = 0: rejected
        assert (await t.read("ERRSTAT")) == 1
        assert (await t.peek("ERRSTAT")) == (0 if cor else 1)
        assert (await t.peek("RIS")) & 2, "RIS.ERR is not cleared by the ERRSTAT read"

    # Reads on every edge while an RX overflow happens: RXOVF is seen in exactly one cycle.
    t = await fresh(dut)
    await rx_overflow_setup(t, ERRCOR)
    await t.write("CMD", 0x03)
    recs = await t.stream("ERRSTAT", 0, write=False, max_edges=400)
    seen = [r for r in recs if r["prdata_before"] & 8]
    assert len(seen) == 1, len(seen)
    assert (await t.peek("ERRSTAT")) == 0
    assert (await t.peek("XSTAT")) >> 8 == 1


@cocotb.test()
async def test_rx_overwrite_oldest(dut):
    """spec "FIFOs" (overwrite mode, overwrite pop) and "Errors" (RXOVF, lost-byte counter)."""
    CLOCK_RUNNING[0] = False
    got = {}
    for ovw in (0, 1):
        t = await fresh(dut)
        await rx_overflow_setup(t, RXOVW if ovw else 0)
        cocotb.start_soon(lfsr_miso(dut, 600))
        await t.write("CMD", 0x03)
        await t.wait_idle()
        await t.cycles(8)
        st = await t.peek("STATUS")
        assert (st >> 20) & 0xF == 8 and st & 0x8000
        assert (await t.peek("ERRSTAT")) & 8
        assert (await t.peek("XSTAT")) >> 8 == 1
        got[ovw] = [await t.read("RXDATA") for _ in range(8)]
    assert got[1][:7] == got[0][1:], (got[0], got[1])
    assert len(set(got[0])) > 3


@cocotb.test()
async def test_address_wrap(dut):
    """spec "Operations" (Address auto-increment, counted part, Address-wrap flag) and "Conventions"."""
    CLOCK_RUNNING[0] = False
    cases = [(0, 0x123456FE, 0x12345701, 0), (1, 0x123456FE, 0x12345601, 1),
             (2, 0x00ABCFFF, 0x00ABC002, 1), (3, 0x0001FFFE, 0x00010001, 1), (1, 0x000000F0, 0x000000F3, 0)]
    for aw, a0, a1, flag in cases:
        t = await fresh(dut)
        await t.write("XCTRL", awrap(aw))
        for b in (0x11, 0x22, 0x33):
            await t.write("TXDATA", b)
        await t.write("ADDR", a0)
        await t.write("LEN", 3)
        await t.write("CTRL", 5)                            # EN, AINC
        await t.write("CMD", 0x10102)                       # PP, 3 address bytes, transmit
        await t.wait_idle()
        assert (await t.peek("ADDR")) == a1, hex(await t.peek("ADDR"))
        assert (await t.peek("XSTAT")) & 1 == flag
        await t.write("XSTAT", 0x1)
        assert (await t.peek("XSTAT")) & 1 == 0

    # Same-edge W1C clear and wrap: the set wins, so the flag is seen in exactly one cycle.
    t = await fresh(dut)
    await t.write("XCTRL", awrap(1))
    for b in (1, 2, 3):
        await t.write("TXDATA", b)
    await t.write("ADDR", 0xFE)
    await t.write("LEN", 3)
    await t.write("CTRL", 5)
    await t.write("CMD", 0x10002)                           # no address bytes, transmit
    recs = await t.stream("XSTAT", 0x1, stop=lambda r: r["cs_rose"])
    assert sum(1 for r in recs if r["prdata_after"] & 1) == 1
    assert (await t.peek("ADDR")) == 0x01

    # A write to ADDR on the increment edge wins, but the flag is still set from the old counted part.
    t = await fresh(dut)
    await t.write("XCTRL", awrap(1))
    await t.write("TXDATA", 7)
    await t.write("ADDR", 0x1FF)
    await t.write("LEN", 1)
    await t.write("CTRL", 5)
    await t.write("CMD", 0x10002)
    await t.stream("ADDR", 0x1FF, stop=lambda r: r["cs_rose"])
    assert (await t.peek("ADDR")) == 0x1FF
    assert (await t.peek("XSTAT")) & 1 == 1


@cocotb.test()
async def test_status_byte_limit(dut):
    """spec "Status reads" (Evaluation rule 2 with XCTRL.PMAX; ready is tested first)."""
    CLOCK_RUNNING[0] = False
    async def frames_of(xctrl, cmd, miso, limit=6000):
        t = await fresh(dut)
        await t.write("XCTRL", xctrl)
        await t.write("POLLIVL", 4)
        await t.write("POLLTMO", 0)                         # no timeout
        await t.write("CTRL", 1)
        dut.miso_i.value = miso
        await t.write("CMD", cmd)
        n, prev = 0, 1
        for _ in range(limit):
            await RisingEdge(dut.PCLK)
            await ReadOnly()
            cs = int(dut.cs_n_o.value)
            n += (prev == 1 and cs == 0)
            prev = cs
            await FallingEdge(dut.PCLK)
            if (await t.peek("STATUS")) & 1 == 0:
                break
        return t, n

    t, n = await frames_of(pmax(3), 0x20000 | 0x9F, 1)      # command frame + 3 status frames
    assert n == 4, n
    assert (await t.peek("POLLSTAT")) >> 8 & 0xF == 3
    ris = await t.peek("RIS")
    assert ris & 4 and not ris & 1
    t, n = await frames_of(pmax(2), 0x100000 | 0x9F, 1)     # ready wait: 2 status frames, no command frame
    assert n == 2, n
    assert (await t.peek("RIS")) & 4
    t, n = await frames_of(pmax(1), 0x20000 | 0x9F, 0)      # status 0x00 is ready: ready wins
    assert n == 2 and (await t.peek("RIS")) & 1
    t, n = await frames_of(pmax(0), 0x20000 | 0x9F, 1, limit=1500)
    assert (await t.peek("STATUS")) & 1 and n > 10, n      # no limit, no timeout: still polling


@cocotb.test()
async def test_lost_byte_counter(dut):
    """spec "Errors" (Lost-byte counter: per-edge count 0..2, restart, saturation at 255)."""
    CLOCK_RUNNING[0] = False
    t = await fresh(dut)
    await t.write("CTRL", 1)
    for b in range(9):                                      # holding register + 8 entries
        await t.write("TXDATA", b)
    for b in range(3):
        await t.write("TXDATA", 0xEE)
    assert (await t.peek("XSTAT")) == 0x0300
    await t.write("XSTAT", 0x100)
    assert (await t.peek("XSTAT")) == 0
    await t.stream("TXDATA", 0x55, max_edges=260)
    assert (await t.peek("XSTAT")) >> 8 == 255
    await t.write("TXDATA", 0x55)
    assert (await t.peek("XSTAT")) >> 8 == 255

    # A TXOVF and an RXOVF on one edge count 2.
    await t.write("XSTAT", 0x100)
    await rx_overflow_setup(t, 0)
    await t.write("CMD", 0x03)
    recs = await t.stream("TXDATA", 0x55, max_edges=200)
    assert (await t.peek("STATUS")) & 1 == 0
    assert (await t.peek("XSTAT")) >> 8 == len(recs) + 1

    # Restart on every edge while the RX overflow happens: the count is seen as 1 in exactly one cycle.
    t = await fresh(dut)
    await rx_overflow_setup(t, 0)
    await t.write("CMD", 0x03)
    recs = await t.stream("XSTAT", 0x100, max_edges=300)
    assert sum(1 for r in recs if r["prdata_after"] >> 8 == 1) == 1
    assert (await t.peek("XSTAT")) == 0
