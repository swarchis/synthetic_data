
import cocotb as _c
from cocotb.triggers import RisingEdge as _RE, ReadOnly as _RO
from cocotb.utils import get_sim_time as _gst
def _dbg_get(dut, name):
    h = dut
    for part in name.split('.'):
        h = getattr(h, part)
    return str(h.value)
async def _dbg_trace(dut, names, n):
    prev = None
    for _ in range(n):
        await _RE(dut.PCLK); await _RO()
        cur = tuple(_dbg_get(dut, x) for x in names)
        if cur != prev:
            dut._log.info("DBG edge@%s " % _gst('ns') + " ".join("%s=%s" % (a, b) for a, b in zip(names, cur)))
        prev = cur

import random
from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import (ClockCycles, FallingEdge, ReadOnly, RisingEdge,
                             Timer, with_timeout)
from cocotb.utils import get_sim_time

CLK_NS = 10

RBR = 0x00
THR = 0x00
DLL = 0x00
IER = 0x04
DLM = 0x04
IIR = 0x08
FCR = 0x08
LCR = 0x0C
MCR = 0x10
LSR = 0x14
MSR = 0x18
SCR = 0x1C
TFL = 0x20
RFL = 0x24
GLF = 0x28
RTO = 0x2C
USR = 0x30
DLF = 0x34
CTL = 0x38
ADR = 0x3C

ST = {"t0": 0, "last": 0}

RESET_VALS = [
    (0x00, 0x00), (0x04, 0x00), (0x08, 0x01), (0x0C, 0x00), (0x10, 0x00),
    (0x14, 0x60), (0x18, 0x00), (0x1C, 0x00), (0x20, 0x00), (0x24, 0x00),
    (0x28, 0x00), (0x2C, 0x04), (0x30, 0x10), (0x34, 0x00), (0x38, 0x00),
    (0x3C, 0x00), (0x40, 0x00), (0x44, 0x00), (0x80, 0x00), (0x100, 0x00),
    (0xFFC, 0x00),
]


def chk(got, exp, msg=""):
    assert got == exp, f"{msg}: got {hex(got)} expected {hex(exp)}"


def cyc():
    return int(round((get_sim_time("ns") - ST["t0"]) / CLK_NS))


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    ST["t0"] = get_sim_time("ns")


async def do_reset(dut):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.rxd_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    ST["t0"] = get_sim_time("ns")


async def wr(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = addr
    dut.PWDATA.value = data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    a = cyc()
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    ST["last"] = a
    return a


async def rd(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    a = cyc()
    await ReadOnly()
    v = int(dut.PRDATA.value)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    ST["last"] = a
    return v


async def peek(dut, addr):
    dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(dut.PRDATA.value)


async def set_baud(dut, d, dlf=0, lcr=0x03):
    await wr(dut, LCR, 0x80)
    await wr(dut, DLF, dlf)
    await wr(dut, DLM, (d >> 8) & 0xFF)
    a = await wr(dut, DLL, d & 0xFF)
    await wr(dut, LCR, lcr)
    return a + 1


def lcr_wps(lcr):
    W = (lcr & 3) + 5
    P = (lcr >> 3) & 1
    if lcr & 4:
        S = 24 if (lcr & 3) == 0 else 32
    else:
        S = 16
    return W, P, S


def par_bit(data, W, lcr):
    eps = (lcr >> 4) & 1
    sp = (lcr >> 5) & 1
    if sp:
        return 1 - eps
    x = bin(data & ((1 << W) - 1)).count("1") & 1
    return x if eps else 1 - x


def tick_set(d, dlf, c_first, c_end):
    ticks = set()
    cnt = 0
    acc = 0
    for c in range(c_first, c_end):
        if cnt == 0:
            cnt = d
        elif cnt == 1:
            ticks.add(c)
            s = acc + dlf
            acc = s % 16
            cnt = d + 1 if s >= 16 else d
        else:
            cnt -= 1
    return ticks


def tx_model(ticks, c_end, lcr, pushes, ctlw, clears, cap):
    exp = []
    fifo = deque()
    sending = False
    brk = False
    j = 0
    E = 0
    line = 1
    htx = 0
    sbrk = 0
    b = 0
    W, P, S = lcr_wps(lcr)
    for c in range(c_end):
        exp.append((line, len(fifo), sending))
        took = False
        bstart = False
        if c in ticks:
            if sending:
                j += 1
            at_end = sending and j == E
            if (not sending or at_end) and htx == 0 and (sbrk or len(fifo) > 0):
                if sbrk:
                    bstart = True
                    brk = True
                    E = 16 * (W + 1 + P) + S + 32
                else:
                    b = fifo.popleft()
                    took = True
                    brk = False
                    E = 16 * (W + 1 + P) + S
                sending = True
                j = 0
                line = 0
            elif at_end:
                sending = False
                line = 1
            elif sending:
                if brk:
                    if j == 16 * (W + 1 + P) + S:
                        line = 1
                else:
                    k = j // 16
                    if j % 16 == 0 and 1 <= k <= W:
                        line = (b >> (k - 1)) & 1
                    elif P and j == 16 * (W + 1):
                        line = par_bit(b, W, lcr)
                    elif j == 16 * (W + 1 + P):
                        line = 1
        lvl = len(fifo) + (1 if took else 0)
        if c in ctlw:
            v = ctlw[c]
            htx = v & 1
            if v & 4:
                sbrk = 1
            elif bstart:
                sbrk = 0
        elif bstart:
            sbrk = 0
        if c in clears:
            fifo.clear()
        elif c in pushes:
            if lvl < cap or took:
                fifo.append(pushes[c])
            elif cap == 1:
                fifo[0] = pushes[c]
    return exp, sbrk, htx


async def monitor(dut, rec):
    while True:
        await FallingEdge(dut.PCLK)
        await ReadOnly()
        rec.append((cyc(), int(dut.txd_o.value), int(dut.PADDR.value) & 0xFFF,
                    int(dut.PRDATA.value), int(dut.IRQ.value), int(dut.PSEL.value)))


async def tx_case(dut, d, dlf, lcr, fifoe, actions, name):
    await do_reset(dut)
    rec = []
    mon = cocotb.start_soon(monitor(dut, rec))
    c_first = await set_baud(dut, d, dlf, lcr)
    if fifoe:
        await wr(dut, FCR, 0x01)
    pushes, ctlw, clears = {}, {}, set()
    nfr = 0
    for act in actions:
        kind = act[0]
        if kind == "thr":
            a = await wr(dut, THR, act[1])
            pushes[a] = act[1]
            nfr += 1
        elif kind == "ctl":
            a = await wr(dut, CTL, act[1])
            ctlw[a] = act[1]
            if act[1] & 4:
                nfr += 1
        elif kind == "fcr":
            a = await wr(dut, FCR, act[1])
            clears.add(a)
        else:
            await ClockCycles(dut.PCLK, act[1])
    per = d + (1 if dlf else 0)
    nwait = (nfr + 1) * 260 * per + 100
    regs = [LSR, TFL, USR]
    for i in range(nwait):
        await FallingEdge(dut.PCLK)
        dut.PADDR.value = regs[i % 3]
    await FallingEdge(dut.PCLK)
    mon.cancel()
    c_end = rec[-1][0] + 1
    ticks = tick_set(d, dlf, c_first, c_end)
    exp, sbrk, htx = tx_model(ticks, c_end, lcr, pushes, ctlw, clears, 16 if fifoe else 1)
    for (c, txd, pa, pr, irq, psel) in rec:
        line, tfl, snd = exp[c]
        assert txd == line, f"{name}: txd_o at cycle {c} got {txd} expected {line}"
        assert irq == 0, f"{name}: IRQ at cycle {c}"
        if psel == 0:
            if pa == LSR:
                e = (0x20 if tfl == 0 else 0) | (0x40 if (tfl == 0 and not snd) else 0)
                chk(pr, e, f"{name}: LSR cycle {c}")
            elif pa == TFL:
                chk(pr, tfl, f"{name}: TFL cycle {c}")
            elif pa == USR:
                e = 0x10 | (1 if (tfl or snd) else 0) | (2 if snd else 0)
                chk(pr, e, f"{name}: USR cycle {c}")
    chk(await rd(dut, CTL), htx | (sbrk << 2), f"{name}: CTL at end")


def frame_levels(data, W, par=None, stop=1, bitc=16, flips=()):
    bits = [0] + [(data >> i) & 1 for i in range(W)]
    if par is not None:
        bits.append(par)
    bits.append(stop)
    lv = []
    for bb in bits:
        lv.extend([bb] * bitc)
    for f in flips:
        lv[f] ^= 1
    return lv


async def drive(dut, levels):
    for v in levels:
        await FallingEdge(dut.PCLK)
        dut.rxd_i.value = v


async def drive_sample(dut, levels, addr):
    dut.PADDR.value = addr
    out = []
    for v in levels:
        await FallingEdge(dut.PCLK)
        out.append((int(dut.PRDATA.value), int(dut.IRQ.value)))
        dut.rxd_i.value = v
    return out


async def rx_char(dut, data, lcr, bitc, par="auto", stop=1, idle=None):
    W, P, S = lcr_wps(lcr)
    p = None
    if P:
        p = par_bit(data, W, lcr) if par == "auto" else par
    lv = frame_levels(data & ((1 << W) - 1), W, p, stop, bitc)
    lv += [1] * (idle if idle is not None else 2 * bitc)
    await drive(dut, lv)


def check_usr_trace(out, lv, busy_rng, brk_rng=None, tout_from=None, name=""):
    for i, (u, _irq) in enumerate(out):
        rxb = 1 if busy_rng[0] <= i < busy_rng[1] else 0
        brk = 1 if (brk_rng is not None and brk_rng[0] <= i < brk_rng[1]) else 0
        rxin = lv[i - 2] if i >= 2 else 1
        tout = 1 if (tout_from is not None and i >= tout_from) else 0
        e = (rxb | brk) | (rxb << 2) | (brk << 3) | (rxin << 4) | (tout << 5)
        chk(u, e, f"{name}: USR at index {i}")


# ---------------------------------------------------------------------------

@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.txd_o.value) == 1
    for a, e in RESET_VALS:
        chk(await peek(dut, a), e, f"reset peek {hex(a)}")
    for a, e in RESET_VALS:
        chk(await rd(dut, a), e, f"reset read {hex(a)}")
    for a, e in RESET_VALS:
        chk(await peek(dut, a), e, f"reset peek2 {hex(a)}")
    await wr(dut, LCR, 0x80)
    chk(await peek(dut, 0x00), 0, "DLL reset")
    chk(await peek(dut, 0x04), 0, "DLM reset")
    chk(await peek(dut, 0x08), 0x01, "IIR with DLAB")
    await wr(dut, LCR, 0x00)

    # asynchronous reset
    await wr(dut, SCR, 0xA5)
    await wr(dut, LCR, 0x5B)
    await wr(dut, RTO, 0x9)
    await wr(dut, GLF, 0x3)
    await wr(dut, ADR, 0x77)
    await wr(dut, IER, 0x02)
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    assert int(dut.txd_o.value) == 0, "BC should force txd_o low"
    assert int(dut.IRQ.value) == 1, "THRE interrupt expected"
    dut.PADDR.value = SCR
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.IRQ.value) == 0, "IRQ not cleared asynchronously"
    assert int(dut.txd_o.value) == 1, "txd_o not reset asynchronously"
    chk(int(dut.PRDATA.value), 0, "SCR async reset")
    for a, e in RESET_VALS:
        chk(await peek(dut, a), e, f"in reset {hex(a)}")
    await ClockCycles(dut.PCLK, 2)
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    ST["t0"] = get_sim_time("ns")
    for a, e in RESET_VALS:
        chk(await peek(dut, a), e, f"after reset {hex(a)}")
    await ClockCycles(dut.PCLK, 3)
    assert int(dut.IRQ.value) == 0
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def test_register_access(dut):
    await start(dut)
    rng = random.Random(1234)
    for _ in range(4):
        v = rng.randrange(256)
        await wr(dut, SCR, v)
        chk(await peek(dut, SCR), v, "SCR")
        v = rng.randrange(256)
        await wr(dut, ADR, v)
        chk(await peek(dut, ADR), v, "ADR")
    for addr, mask in [(GLF, 0x0F), (RTO, 0x0F), (DLF, 0x0F), (MCR, 0x1F)]:
        for v in [0xFF, 0x00, 0xA5, 0x5A, 0x00]:
            await wr(dut, addr, v)
            chk(await peek(dut, addr), v & mask, f"mask {hex(addr)}")
    for v in [0xFF, 0x70, 0x8A, 0x00]:
        await wr(dut, IER, v)
        chk(await peek(dut, IER), v & 0x8F, "IER mask")
    await wr(dut, LCR, 0x5B)
    chk(await peek(dut, LCR), 0x5B, "LCR")
    assert int(dut.txd_o.value) == 0
    await wr(dut, LCR, 0x1B)
    chk(await peek(dut, LCR), 0x1B, "LCR")
    assert int(dut.txd_o.value) == 1
    await wr(dut, MCR, 0x10)
    await wr(dut, LCR, 0x40)
    assert int(dut.txd_o.value) == 1, "loop forces txd_o 1"
    await wr(dut, MCR, 0x00)
    assert int(dut.txd_o.value) == 0
    await wr(dut, LCR, 0x00)
    assert int(dut.txd_o.value) == 1

    # DLAB
    await wr(dut, IER, 0x05)
    await wr(dut, LCR, 0x80)
    chk(await peek(dut, LCR), 0x80, "LCR DLAB")
    await wr(dut, DLL, 0x5A)
    await wr(dut, DLM, 0xA5)
    chk(await peek(dut, 0x00), 0x5A, "DLL")
    chk(await peek(dut, 0x04), 0xA5, "DLM")
    chk(await peek(dut, TFL), 0, "DLL write must not push")
    await wr(dut, LCR, 0x03)
    chk(await peek(dut, 0x04), 0x05, "IER after DLM write")
    chk(await peek(dut, 0x00), 0x00, "RBR")
    await wr(dut, LCR, 0x80)
    chk(await peek(dut, 0x00), 0x5A, "DLL kept")
    chk(await peek(dut, 0x04), 0xA5, "DLM kept")
    await wr(dut, DLL, 0)
    await wr(dut, DLM, 0)
    await wr(dut, LCR, 0x00)
    await wr(dut, IER, 0x00)

    # read-only registers
    await wr(dut, LSR, 0x9E)
    await wr(dut, MSR, 0xFF)
    await wr(dut, TFL, 0x07)
    await wr(dut, RFL, 0x03)
    await wr(dut, USR, 0xFF)
    chk(await peek(dut, LSR), 0x60, "LSR RO")
    chk(await peek(dut, MSR), 0x00, "MSR RO")
    chk(await peek(dut, TFL), 0x00, "TFL RO")
    chk(await peek(dut, RFL), 0x00, "RFL RO")
    chk(await peek(dut, USR), 0x10, "USR RO")

    # unmapped
    await wr(dut, SCR, 0x3C)
    await wr(dut, ADR, 0xC3)
    for a in [0x40, 0x44, 0x7C, 0x100, 0x800, 0xFFC]:
        await wr(dut, a, 0xFF)
    for a in [0x40, 0x44, 0x7C, 0x100, 0x800, 0xFFC, 0x1040]:
        chk(await peek(dut, a), 0, f"unmapped {hex(a)}")
    chk(await peek(dut, SCR), 0x3C, "SCR after unmapped")
    chk(await peek(dut, ADR), 0xC3, "ADR after unmapped")
    chk(await peek(dut, LCR), 0x00, "LCR after unmapped")
    chk(await peek(dut, IER), 0x00, "IER after unmapped")
    chk(await peek(dut, MCR), 0x00, "MCR after unmapped")

    # address aliasing and data width
    await wr(dut, 0xFFFFF01F, 0x77)
    chk(await peek(dut, 0x1C), 0x77, "alias write")
    chk(await peek(dut, 0x5000001F), 0x77, "alias read")
    await wr(dut, 0x103C, 0x99)
    chk(await peek(dut, ADR), 0x99, "alias ADR")
    await wr(dut, SCR, 0xFFFFFF12)
    chk(await peek(dut, SCR), 0x12, "PWDATA upper bits")

    # incomplete transfers do nothing
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 1
    dut.PADDR.value = SCR
    dut.PWDATA.value = 0x99
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    chk(await peek(dut, SCR), 0x12, "no-transfer write")

    # CTL and SBRK
    await wr(dut, CTL, 0x0F)
    chk(await peek(dut, CTL), 0x0F, "CTL")
    await wr(dut, CTL, 0x00)
    chk(await peek(dut, CTL), 0x04, "SBRK holds")
    await wr(dut, CTL, 0x0B)
    chk(await peek(dut, CTL), 0x0F, "CTL")
    await wr(dut, CTL, 0xF8)
    chk(await peek(dut, CTL), 0x0C, "CTL upper bits")
    await wr(dut, CTL, 0x00)
    chk(await peek(dut, CTL), 0x04, "CTL")
    chk(await peek(dut, USR), 0x10, "USR not busy")


@cocotb.test()
async def test_tx_frames_a(dut):
    await start(dut)
    cases = [
        (2, 0, 0x03, 1, [("thr", 0x55), ("thr", 0xA3), ("thr", 0x0F)]),
        (1, 5, 0x1C, 1, [("thr", 0xFF), ("thr", 0x00), ("thr", 0x15)]),
        (3, 0, 0x0E, 1, [("thr", 0x7F), ("thr", 0xAA)]),
        (1, 9, 0x29, 1, [("thr", 0x3F), ("thr", 0x11)]),
        (2, 0, 0x3B, 1, [("thr", 0xC3)]),
        (5, 0, 0x03, 0, [("thr", 0x11), ("thr", 0x22), ("thr", 0x33)]),
    ]
    for k, (d, dlf, lcr, fe, acts) in enumerate(cases):
        await tx_case(dut, d, dlf, lcr, fe, acts, f"txA{k}")


@cocotb.test()
async def test_tx_frames_b(dut):
    await start(dut)
    cases = [
        (1, 0, 0x07, 1, [("ctl", 0x01), ("thr", 0x81), ("thr", 0x42), ("ctl", 0x05),
                         ("wait", 20), ("ctl", 0x00)]),
        (1, 0, 0x03, 1, [("thr", 0x5A), ("thr", 0xC3), ("wait", 40), ("ctl", 0x01),
                         ("wait", 400), ("ctl", 0x00)]),
        (1, 0, 0x03, 1, [("thr", 0x01), ("thr", 0x02), ("thr", 0x03), ("wait", 30),
                         ("fcr", 0x05)]),
        (2, 0, 0x00, 1, [("thr", 0x15), ("wait", 20), ("ctl", 0x04), ("thr", 0x0A)]),
        (1, 15, 0x1F, 1, [("thr", 0x96), ("thr", 0x69)]),
        (4, 3, 0x1D, 0, [("thr", 0x2B)]),
    ]
    for k, (d, dlf, lcr, fe, acts) in enumerate(cases):
        await tx_case(dut, d, dlf, lcr, fe, acts, f"txB{k}")


@cocotb.test()
async def test_tx_long_divisor(dut):
    await start(dut)
    await set_baud(dut, 0x100, 0, 0x00)
    chk(await rd(dut, LCR), 0x00, "LCR")
    await wr(dut, LCR, 0x80)
    chk(await peek(dut, 0x04), 0x01, "DLM")
    chk(await peek(dut, 0x00), 0x00, "DLL")
    await wr(dut, LCR, 0x00)
    await wr(dut, THR, 0x01)
    await with_timeout(FallingEdge(dut.txd_o), 200, "us")
    t1 = get_sim_time("ns")
    await with_timeout(RisingEdge(dut.txd_o), 200, "us")
    t2 = get_sim_time("ns")
    await with_timeout(FallingEdge(dut.txd_o), 200, "us")
    t3 = get_sim_time("ns")
    await with_timeout(RisingEdge(dut.txd_o), 400, "us")
    t4 = get_sim_time("ns")
    chk(int(round(t2 - t1)), 4096 * CLK_NS, "start bit length")
    chk(int(round(t3 - t2)), 4096 * CLK_NS, "data bit length")
    chk(int(round(t4 - t3)), 4 * 4096 * CLK_NS, "zero bits length")


@cocotb.test()
async def test_rx_basic(dut):
    await start(dut)
    await set_baud(dut, 2, 0, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    data = [0x55, 0xA3, 0x00, 0xFF, 0x80]
    for x in data:
        await rx_char(dut, x, 0x03, 32)
    chk(await peek(dut, RFL), 5, "RFL")
    chk(await peek(dut, LSR), 0x61, "LSR")
    chk(await peek(dut, IIR), 0xC1, "IIR")
    chk(await peek(dut, USR), 0x10, "USR")
    # setup-only cycles do not pop
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = RBR
    await ClockCycles(dut.PCLK, 3)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    chk(await peek(dut, RFL), 5, "RFL after setup-only")
    # read at 0 with DLAB = 1 does not pop
    await wr(dut, LCR, 0x83)
    chk(await rd(dut, 0x00), 0x02, "DLL read")
    await wr(dut, LCR, 0x03)
    chk(await peek(dut, RFL), 5, "RFL after DLL read")
    chk(await peek(dut, RBR), 0x55, "peek RBR")
    chk(await peek(dut, RFL), 5, "RFL after peek")
    for k, x in enumerate(data):
        chk(await rd(dut, RBR), x, f"RBR {k}")
        chk(await peek(dut, RFL), 4 - k, "RFL")
    chk(await peek(dut, LSR), 0x60, "LSR empty")
    chk(await rd(dut, RBR), 0x00, "RBR empty")
    chk(await peek(dut, RFL), 0, "RFL empty")


@cocotb.test()
async def test_rx_parity(dut):
    await start(dut)
    await set_baud(dut, 2, 0, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    cfgs = [(0x0B, 0x55, 0xC3, 0x0F), (0x1A, 0x13, 0x6E, 0x01), (0x28, 0x0B, 0x15, 0x1F),
            (0x39, 0x2C, 0x01, 0x3E), (0x09, 0x3F, 0x22, 0x07), (0x3B, 0x96, 0x00, 0xFF)]
    for (lcr, g, bdat, g2) in cfgs:
        await wr(dut, LCR, lcr)
        W, P, S = lcr_wps(lcr)
        m = (1 << W) - 1
        await rx_char(dut, g, lcr, 32)
        await rx_char(dut, bdat, lcr, 32, par=1 - par_bit(bdat, W, lcr))
        await rx_char(dut, g2, lcr, 32)
        n = f"lcr {hex(lcr)}"
        chk(await peek(dut, RFL), 3, n + " RFL")
        chk(await peek(dut, LSR), 0xE1, n + " LSR1")
        chk(await rd(dut, RBR), g & m, n + " data1")
        chk(await rd(dut, LSR), 0xE5, n + " LSR PE")
        chk(await peek(dut, LSR), 0xE1, n + " LSR cleared")
        chk(await rd(dut, RBR), bdat & m, n + " data2")
        chk(await peek(dut, LSR), 0x61, n + " LSR3")
        chk(await rd(dut, RBR), g2 & m, n + " data3")
        chk(await peek(dut, LSR), 0x60, n + " LSR4")


@cocotb.test()
async def test_rx_framing_break(dut):
    await start(dut)
    await set_baud(dut, 2, 0, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    await drive(dut, frame_levels(0x3C, 8, None, 0, 32) + [1] * (12 * 32))
    chk(await peek(dut, RFL), 2, "FE RFL")
    chk(await rd(dut, LSR), 0xE9, "FE LSR")
    chk(await rd(dut, RBR), 0x3C, "FE data")
    chk(await peek(dut, LSR), 0x61, "FE LSR2")
    chk(await rd(dut, RBR), 0xFF, "resync data")
    chk(await peek(dut, USR), 0x10, "USR")
    # near break with parity 1
    await wr(dut, LCR, 0x1B)
    await drive(dut, frame_levels(0x00, 8, 1, 0, 32) + [1] * (13 * 32))
    chk(await peek(dut, RFL), 2, "NB RFL")
    chk(await rd(dut, LSR), 0xED, "NB LSR")
    chk(await rd(dut, RBR), 0x00, "NB data")
    chk(await rd(dut, LSR), 0xE5, "NB LSR2")
    chk(await rd(dut, RBR), 0xFF, "NB data2")
    chk(await peek(dut, LSR), 0x60, "NB LSR3")
    # break
    await wr(dut, LCR, 0x03)
    await drive(dut, [0] * 400)
    chk(await peek(dut, USR), 0x09, "USR break wait")
    chk(await peek(dut, LSR), 0xF9, "LSR break")
    await drive(dut, [1] * 100)
    chk(await peek(dut, USR), 0x10, "USR after break")
    await drive(dut, frame_levels(0x5A, 8, None, 1, 32) + [1] * 64)
    chk(await peek(dut, RFL), 2, "break RFL")
    chk(await rd(dut, LSR), 0xF9, "break LSR")
    chk(await rd(dut, RBR), 0x00, "break data")
    chk(await peek(dut, LSR), 0x61, "LSR")
    chk(await rd(dut, RBR), 0x5A, "data after break")
    chk(await peek(dut, LSR), 0x60, "LSR")


@cocotb.test()
async def test_rx_overrun_nonfifo(dut):
    await start(dut)
    await set_baud(dut, 2, 0, 0x03)
    await wr(dut, RTO, 0)
    await rx_char(dut, 0x11, 0x03, 32)
    await rx_char(dut, 0x22, 0x03, 32)
    chk(await peek(dut, RFL), 1, "RFL")
    chk(await peek(dut, LSR), 0x63, "LSR OE")
    chk(await peek(dut, LSR), 0x63, "LSR OE peek again")
    chk(await rd(dut, LSR), 0x63, "LSR OE read")
    chk(await peek(dut, LSR), 0x61, "LSR cleared")
    chk(await rd(dut, RBR), 0x22, "replaced data")
    chk(await peek(dut, LSR), 0x60, "LSR")
    await drive(dut, frame_levels(0x33, 8, None, 0, 32) + [1] * (12 * 32))
    chk(await peek(dut, RFL), 1, "RFL")
    chk(await rd(dut, LSR), 0x6B, "LSR FE+OE")
    chk(await rd(dut, RBR), 0xFF, "replaced resync data")
    chk(await peek(dut, LSR), 0x60, "LSR")
    await wr(dut, IER, 0x01)
    chk(await peek(dut, IIR), 0x01, "IIR")
    await rx_char(dut, 0x44, 0x03, 32)
    chk(await peek(dut, IIR), 0x04, "IIR RDA")
    assert int(dut.IRQ.value) == 1
    chk(await rd(dut, RBR), 0x44, "data")
    chk(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, IER, 0x05)
    await rx_char(dut, 0x55, 0x03, 32)
    await rx_char(dut, 0x66, 0x03, 32)
    chk(await peek(dut, IIR), 0x06, "IIR RLS")
    chk(await rd(dut, LSR), 0x63, "LSR")
    chk(await peek(dut, IIR), 0x04, "IIR RDA")
    chk(await rd(dut, RBR), 0x66, "data")
    chk(await peek(dut, IIR), 0x01, "IIR none")


@cocotb.test()
async def test_rx_exact_timing(dut):
    await start(dut)
    await set_baud(dut, 1, 0, 0x03)
    await wr(dut, RTO, 0)
    await wr(dut, FCR, 0x01)
    await drive(dut, [1] * 5)
    lv = frame_levels(0xA5, 8, None, 1, 16) + [1] * 40
    out = await drive_sample(dut, lv, USR)
    check_usr_trace(out, lv, (3, 156), name="8N1")
    chk(await rd(dut, RBR), 0xA5, "data")
    lv = frame_levels(0x3C, 8, None, 1, 16) + [1] * 40
    out = await drive_sample(dut, lv, LSR)
    for i, (v, _irq) in enumerate(out):
        chk(v, 0x60 | (1 if i >= 157 else 0), f"DR at {i}")
    chk(await rd(dut, RBR), 0x3C, "data")
    # false start
    lv = [0, 0, 0] + [1] * 30
    out = await drive_sample(dut, lv, USR)
    check_usr_trace(out, lv, (3, 12), name="false start")
    chk(await peek(dut, RFL), 0, "nothing stored")
    # framing error with resync
    lv = frame_levels(0x81, 8, None, 0, 16) + [1] * 200
    out = await drive_sample(dut, lv, USR)
    check_usr_trace(out, lv, (3, 300), name="resync")
    chk(await peek(dut, RFL), 2, "RFL")
    chk(await rd(dut, LSR), 0xE9, "LSR")
    chk(await rd(dut, RBR), 0x81, "data")
    chk(await rd(dut, RBR), 0xFF, "data2")
    # break
    lv = [0] * 200 + [1] * 30
    out = await drive_sample(dut, lv, USR)
    check_usr_trace(out, lv, (3, 156), (156, 203), name="break")
    chk(await peek(dut, RFL), 1, "RFL")
    chk(await rd(dut, LSR), 0xF9, "LSR")
    chk(await rd(dut, RBR), 0x00, "data")
    # 5 bits with parity
    await wr(dut, LCR, 0x18)
    p = par_bit(0x0B, 5, 0x18)
    lv = frame_levels(0x0B, 5, p, 1, 16) + [1] * 40
    out = await drive_sample(dut, lv, USR)
    check_usr_trace(out, lv, (3, 124), name="5E1")
    lv = frame_levels(0x14, 5, par_bit(0x14, 5, 0x18), 1, 16) + [1] * 40
    out = await drive_sample(dut, lv, LSR)
    for i, (v, _irq) in enumerate(out):
        exp = 0x60 | 1 if i >= 125 else 0x61
        chk(v, exp, f"5E1 DR at {i}")
    chk(await rd(dut, RBR), 0x0B, "data")
    chk(await rd(dut, RBR), 0x14, "data")
    chk(await peek(dut, LSR), 0x60, "LSR")


@cocotb.test()
async def test_rx_noise(dut):
    await start(dut)
    await set_baud(dut, 1, 0, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    chars = [
        (0x5A, [], 0x5A, 0),
        (0x5A, [16 * 3 + 7], 0x5A, 1),
        (0x0F, [], 0x0F, 0),
        (0x0F, [8], 0x0F, 1),
        (0x0F, [16 + 8, 16 + 9], 0x0E, 1),
        (0x33, [16 * 9 + 9], 0x33, 1),
        (0x44, [16 * 5 + 7, 16 * 5 + 9], 0x54, 1),
        (0x81, [], 0x81, 0),
    ]
    await drive(dut, [1] * 5)
    for (d, fl, _e, _n) in chars:
        await drive(dut, frame_levels(d, 8, None, 1, 16, fl) + [1] * 24)
    chk(await peek(dut, RFL), len(chars), "RFL")
    chk(await peek(dut, LSR), 0x61, "LSR no errors")
    chk(await rd(dut, USR), 0x10 | (chars[0][3] << 7), "USR first")
    for k in range(len(chars)):
        chk(await rd(dut, RBR), chars[k][2], f"data {k}")
        nxt = chars[k + 1][3] if k + 1 < len(chars) else 0
        chk(await rd(dut, USR), 0x10 | (nxt << 7), f"USR NE after pop {k}")
    chk(await peek(dut, USR), 0x10, "USR final")


@cocotb.test()
async def test_loopback_fifo_trigger_overrun(dut):
    await start(dut)
    rng = random.Random(99)
    await set_baud(dut, 1, 0, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    await wr(dut, MCR, 0x10)
    await wr(dut, IER, 0x01)
    vals = [rng.randrange(256) for _ in range(16)]
    for v in vals:
        await wr(dut, THR, v)
        assert int(dut.txd_o.value) == 1
    await ClockCycles(dut.PCLK, 16 * 176 + 300)
    chk(await peek(dut, RFL), 16, "RFL")
    chk(await peek(dut, LSR), 0x61, "LSR no OE")
    await wr(dut, THR, 0xEE)
    await ClockCycles(dut.PCLK, 400)
    chk(await peek(dut, RFL), 16, "RFL after overrun")
    chk(await rd(dut, LSR), 0x63, "LSR OE")
    chk(await peek(dut, LSR), 0x61, "LSR OE cleared")
    trigs = [1, 4, 8, 14]
    for k in range(16):
        level = 16 - k
        for t in range(4):
            await wr(dut, FCR, (t << 6) | 1)
            exp = 0xC4 if level >= trigs[t] else 0xC1
            chk(await peek(dut, IIR), exp, f"IIR level {level} trig {trigs[t]}")
        chk(await rd(dut, RBR), vals[k], f"data {k}")
    chk(await peek(dut, RFL), 0, "RFL")
    chk(await peek(dut, IIR), 0xC1, "IIR")


@cocotb.test()
async def test_timeout(dut):
    await start(dut)
    await set_baud(dut, 1, 0, 0x03)
    await wr(dut, FCR, 0xC1)
    await wr(dut, RTO, 0x01)
    await wr(dut, IER, 0x01)
    await drive(dut, [1] * 5)
    L = 160
    lv = frame_levels(0x96, 8, None, 1, 16) + [1] * 240
    out = await drive_sample(dut, lv, USR)
    check_usr_trace(out, lv, (3, 156), tout_from=157 + L + 1, name="tout")
    for i, (_u, irq) in enumerate(out):
        chk(irq, 1 if i >= 157 + L + 2 else 0, f"IRQ at {i}")
    chk(await peek(dut, IIR), 0xCC, "IIR CTI")
    chk(await rd(dut, RBR), 0x96, "data")
    chk(await peek(dut, IIR), 0xC1, "IIR after")
    chk(await peek(dut, USR) & 0x20, 0, "TOUT cleared")
    # TOUT stays when a character is pushed
    await drive(dut, frame_levels(0x11, 8, None, 1, 16) + [1] * 200)
    chk(await peek(dut, USR) & 0x20, 0x20, "TOUT set")
    await drive(dut, frame_levels(0x22, 8, None, 1, 16) + [1] * 30)
    chk(await peek(dut, RFL), 2, "RFL")
    chk(await peek(dut, USR) & 0x20, 0x20, "TOUT stays after push")
    chk(await rd(dut, RBR), 0x11, "data")
    r = ST["last"]
    chk(await peek(dut, USR) & 0x20, 0, "TOUT cleared by RBR")
    for _ in range(L + 8):
        await FallingEdge(dut.PCLK)
        c = cyc()
        t = (int(dut.PRDATA.value) >> 5) & 1
        chk(t, 1 if c >= r + L + 2 else 0, f"TOUT restart cycle {c - r}")
    await wr(dut, RTO, 0)
    chk(await peek(dut, USR) & 0x20, 0x20, "TOUT stays after RTO=0")
    await wr(dut, LCR, 0x07)
    chk(await peek(dut, USR) & 0x20, 0x20, "TOUT stays after LCR")
    chk(await rd(dut, RBR), 0x22, "data")
    chk(await peek(dut, USR) & 0x20, 0, "TOUT cleared")
    await wr(dut, LCR, 0x03)
    # RTO = 0: never
    await drive(dut, frame_levels(0x33, 8, None, 1, 16) + [1] * 500)
    chk(await peek(dut, USR) & 0x20, 0, "no TOUT with RTO=0")
    chk(await rd(dut, RBR), 0x33, "data")
    # 5E1.5, RTO=2
    await wr(dut, LCR, 0x1C)
    await wr(dut, RTO, 2)
    L2 = 2 * 136
    lv = frame_levels(0x15, 5, par_bit(0x15, 5, 0x1C), 1, 16) + [1] * 320
    out = await drive_sample(dut, lv, USR)
    check_usr_trace(out, lv, (3, 124), tout_from=125 + L2 + 1, name="tout2")
    chk(await rd(dut, RBR), 0x15, "data")
    # FIFOE = 0: never
    await wr(dut, LCR, 0x03)
    await wr(dut, FCR, 0x00)
    await wr(dut, RTO, 1)
    await drive(dut, frame_levels(0x44, 8, None, 1, 16) + [1] * 500)
    chk(await peek(dut, USR) & 0x20, 0, "no TOUT with FIFOE=0")
    chk(await rd(dut, RBR), 0x44, "data")


@cocotb.test()
async def test_glitch_filter_and_loop_input(dut):
    await start(dut)
    rng = random.Random(7)
    for n in [0, 1, 2, 3, 6, 15]:
        await wr(dut, GLF, n)
        chk(await peek(dut, GLF), n, "GLF")
        await drive(dut, [1] * 6)
        lv = []
        v = 1
        while len(lv) < 300:
            v ^= 1
            lv += [v] * rng.randint(1, n + 2)
        lv += [1] * (n + 6)
        out = await drive_sample(dut, lv, USR)
        f1 = 1
        f2 = 1
        F = 1
        C = 0
        for i in range(len(lv)):
            e = f2 if n == 0 else F
            chk(out[i][0], e << 4, f"GLF {n} RXIN at {i}")
            if n == 0:
                nF, nC = f2, 0
            elif f2 == F:
                nF, nC = F, 0
            elif C >= n - 1:
                nF, nC = f2, 0
            else:
                nF, nC = F, C + 1
            f2 = f1
            f1 = lv[i]
            F = nF
            C = nC
    await wr(dut, GLF, 0)
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 5)
    chk(await peek(dut, USR) & 0x10, 0, "RXIN pin 0")
    await wr(dut, MCR, 0x10)
    chk(await peek(dut, USR) & 0x10, 0x10, "RXIN loop")
    assert int(dut.txd_o.value) == 1
    await wr(dut, LCR, 0x40)
    chk(await peek(dut, USR) & 0x10, 0, "RXIN loop BC")
    assert int(dut.txd_o.value) == 1
    await wr(dut, MCR, 0x00)
    assert int(dut.txd_o.value) == 0
    chk(await peek(dut, USR) & 0x10, 0, "RXIN pin")
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 4)
    chk(await peek(dut, USR) & 0x10, 0x10, "RXIN pin 1")
    assert int(dut.txd_o.value) == 0
    await wr(dut, LCR, 0x00)
    assert int(dut.txd_o.value) == 1


@cocotb.test()
async def test_msr(dut):
    await start(dut)
    chk(await peek(dut, MSR), 0, "MSR")
    await wr(dut, MCR, 0x0F)
    await ClockCycles(dut.PCLK, 2)
    chk(await peek(dut, MSR), 0x00, "MSR no loop")
    await wr(dut, MCR, 0x1F)
    chk(await peek(dut, MSR), 0x00, "MSR one cycle later")
    await FallingEdge(dut.PCLK)
    chk(int(dut.PRDATA.value), 0xFB, "MSR loop")
    chk(await peek(dut, IIR), 0x01, "IIR no EDSSI")
    await wr(dut, IER, 0x08)
    chk(await peek(dut, IIR), 0x00, "IIR MSI")
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    chk(await rd(dut, MSR), 0xFB, "MSR read")
    chk(await peek(dut, MSR), 0xF0, "MSR cleared")
    chk(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, MCR, 0x1B)
    await ClockCycles(dut.PCLK, 2)
    chk(await peek(dut, MSR), 0xB4, "TERI")
    chk(await peek(dut, IIR), 0x00, "IIR")
    chk(await rd(dut, MSR), 0xB4, "MSR")
    chk(await peek(dut, MSR), 0xB0, "MSR")
    await wr(dut, MCR, 0x1A)
    await ClockCycles(dut.PCLK, 2)
    chk(await peek(dut, MSR), 0x92, "DDSR")
    chk(await rd(dut, MSR), 0x92, "MSR")
    chk(await peek(dut, MSR), 0x90, "MSR")
    await wr(dut, MCR, 0x0F)
    await ClockCycles(dut.PCLK, 2)
    chk(await peek(dut, MSR), 0x09, "leave loop")
    chk(await rd(dut, MSR), 0x09, "MSR")
    chk(await peek(dut, MSR), 0x00, "MSR")
    await wr(dut, MCR, 0x14)
    await ClockCycles(dut.PCLK, 2)
    chk(await peek(dut, MSR), 0x40, "RI rise")
    chk(await rd(dut, MSR), 0x40, "MSR")
    await wr(dut, MCR, 0x00)
    await ClockCycles(dut.PCLK, 2)
    chk(await peek(dut, MSR), 0x04, "RI fall")
    chk(await rd(dut, MSR), 0x04, "MSR")
    chk(await peek(dut, MSR), 0x00, "MSR")
    chk(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, MCR, 0xE5)
    chk(await peek(dut, MCR), 0x05, "MCR mask")
    await ClockCycles(dut.PCLK, 2)
    chk(await peek(dut, MSR), 0x00, "MSR")


@cocotb.test()
async def test_lcr_protection(dut):
    await start(dut)
    await set_baud(dut, 1, 0, 0x03)
    await wr(dut, RTO, 0)
    await wr(dut, CTL, 0x02)
    await wr(dut, LCR, 0x83)
    chk(await peek(dut, LCR), 0x83, "LCR accepted")
    dut.rxd_i.value = 0
    await ClockCycles(dut.PCLK, 10)
    chk(await peek(dut, USR), 0x05, "USR receiving")
    await wr(dut, LCR, 0x03)
    chk(await peek(dut, LCR), 0x83, "LCR refused")
    chk(await peek(dut, USR) & 0x40, 0x40, "BDET")
    chk(await peek(dut, IIR), 0x07, "IIR BDI")
    await wr(dut, DLL, 0x05)
    chk(await peek(dut, 0x00), 0x01, "DLL refused")
    chk(await peek(dut, TFL), 0x00, "TFL")
    await wr(dut, DLM, 0x07)
    chk(await peek(dut, 0x04), 0x00, "DLM refused")
    await wr(dut, DLF, 0x03)
    chk(await peek(dut, DLF), 0x00, "DLF refused")
    await wr(dut, SCR, 0x5C)
    chk(await peek(dut, SCR), 0x5C, "SCR")
    await wr(dut, CTL, 0x03)
    chk(await peek(dut, CTL), 0x03, "CTL")
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    u = await rd(dut, USR)
    chk(u & 0x41, 0x41, "USR read BDET")
    chk(await peek(dut, IIR), 0x01, "IIR after USR read")
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    await wr(dut, LCR, 0x03)
    chk(await peek(dut, LCR), 0x83, "LCR refused again")
    await ClockCycles(dut.PCLK, 200)
    chk(await peek(dut, USR) & 0x0F, 0x09, "break wait busy")
    dut.rxd_i.value = 1
    await ClockCycles(dut.PCLK, 10)
    chk(await peek(dut, USR), 0x50, "USR idle with BDET")
    await wr(dut, LCR, 0x03)
    chk(await peek(dut, LCR), 0x03, "LCR accepted when idle")
    chk(await rd(dut, USR), 0x50, "USR")
    chk(await peek(dut, USR), 0x10, "USR")
    await wr(dut, CTL, 0x01)
    await wr(dut, THR, 0x55)
    chk(await peek(dut, USR), 0x11, "USR busy tx fifo")
    await wr(dut, LCR, 0x07)
    chk(await peek(dut, LCR), 0x07, "LCR accepted LCRP=0")
    chk(await peek(dut, USR), 0x11, "no BDET")
    await wr(dut, CTL, 0x03)
    await wr(dut, LCR, 0x03)
    chk(await peek(dut, LCR), 0x07, "LCR refused")
    await wr(dut, DLF, 0x05)
    chk(await peek(dut, DLF), 0x00, "DLF refused")
    chk(await peek(dut, USR), 0x51, "BDET")


@cocotb.test()
async def test_address_detection(dut):
    await start(dut)
    await set_baud(dut, 2, 0, 0x1B)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0)
    await wr(dut, ADR, 0x5A)
    await wr(dut, CTL, 0x08)

    async def send(data, par, W=8):
        await drive(dut, frame_levels(data, W, par, 1, 32) + [1] * 64)

    async def match():
        return (await peek(dut, USR) >> 8) & 1

    await send(0x11, 0)
    chk(await peek(dut, RFL), 0, "1")
    chk(await match(), 0, "m1")
    await send(0x33, 1)
    chk(await peek(dut, RFL), 0, "2")
    chk(await match(), 0, "m2")
    await send(0x5A, 1)
    chk(await peek(dut, RFL), 1, "3")
    chk(await match(), 1, "m3")
    await send(0x22, 0)
    chk(await peek(dut, RFL), 2, "4")
    await send(0x23, 0)
    chk(await peek(dut, RFL), 3, "5")
    await send(0x34, 1)
    chk(await peek(dut, RFL), 3, "6")
    chk(await match(), 0, "m6")
    await send(0x44, 0)
    chk(await peek(dut, RFL), 3, "7")
    chk(await peek(dut, LSR), 0x61, "no PE with AAD")
    for k, x in enumerate([0x5A, 0x22, 0x23]):
        chk(await rd(dut, RBR), x, f"data {k}")
        chk(await peek(dut, LSR), 0x61 if k < 2 else 0x60, "LSR")
    await send(0x5A, 1)
    chk(await peek(dut, RFL), 1, "8")
    chk(await match(), 1, "m8")
    await wr(dut, CTL, 0x00)
    chk(await match(), 1, "m9 CTL write keeps")
    await send(0x34, 1)
    chk(await peek(dut, RFL), 2, "10")
    chk(await match(), 1, "m10")
    await send(0x5A, 1)
    chk(await peek(dut, RFL), 3, "11")
    await wr(dut, CTL, 0x08)
    await wr(dut, LCR, 0x03)
    await send(0x77, None)
    chk(await peek(dut, RFL), 4, "12")
    chk(await peek(dut, LSR), 0xE1, "LSR RXFE")
    chk(await rd(dut, RBR), 0x5A, "d")
    chk(await rd(dut, RBR), 0x34, "d")
    chk(await rd(dut, LSR), 0xE5, "PE latched")
    chk(await rd(dut, RBR), 0x5A, "d")
    chk(await peek(dut, LSR), 0x61, "LSR")
    chk(await rd(dut, RBR), 0x77, "d")
    chk(await peek(dut, LSR), 0x60, "LSR")
    await wr(dut, LCR, 0x1B)
    await send(0x99, 1)
    chk(await peek(dut, RFL), 0, "13")
    chk(await match(), 0, "m13")
    await wr(dut, LCR, 0x03)
    await send(0x55, None)
    chk(await peek(dut, RFL), 0, "13b")
    await wr(dut, LCR, 0x1A)
    await wr(dut, ADR, 0xDA)
    await send(0x5A, 1, 7)
    chk(await peek(dut, RFL), 0, "14 full compare")
    chk(await match(), 0, "m14")
    await wr(dut, ADR, 0x5A)
    chk(await match(), 0, "ADR write keeps")
    await send(0x5A, 1, 7)
    chk(await peek(dut, RFL), 1, "14b")
    chk(await match(), 1, "m14b")
    chk(await rd(dut, RBR), 0x5A, "d")
    await wr(dut, FCR, 0x00)
    await send(0x10, 0, 7)
    chk(await peek(dut, RFL), 1, "15")
    await send(0x33, 1, 7)
    chk(await match(), 0, "m15")
    await send(0x44, 0, 7)
    chk(await peek(dut, RFL), 1, "15b")
    chk(await rd(dut, LSR), 0x61, "no OE for discarded")
    chk(await rd(dut, RBR), 0x10, "d")


@cocotb.test()
async def test_thre_ptime(dut):
    await start(dut)
    chk(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, IER, 0x02)
    chk(await peek(dut, IIR), 0x02, "THRE set by IER")
    assert int(dut.IRQ.value) == 0
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 1
    chk(await rd(dut, IIR), 0x02, "IIR read")
    chk(await peek(dut, IIR), 0x01, "IIR cleared")
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0
    await wr(dut, IER, 0x02)
    chk(await peek(dut, IIR), 0x02, "IIR")
    await wr(dut, THR, 0x11)
    chk(await peek(dut, IIR), 0x01, "THR write clears")
    chk(await peek(dut, LSR), 0x00, "LSR")
    chk(await peek(dut, TFL), 1, "TFL")
    await wr(dut, IER, 0x02)
    chk(await peek(dut, IIR), 0x01, "IER no set when not empty")
    await wr(dut, THR, 0x22)
    chk(await peek(dut, TFL), 1, "TFL cap 1")
    await wr(dut, FCR, 0x01)
    chk(await peek(dut, TFL), 0, "TFL cleared by FIFOE change")
    chk(await peek(dut, IIR), 0xC2, "THRE on clear")
    chk(await rd(dut, IIR), 0xC2, "IIR read")
    chk(await peek(dut, IIR), 0xC1, "cleared")
    await wr(dut, FCR, 0x05)
    chk(await peek(dut, IIR), 0xC1, "no set when already empty")
    for v in [1, 2, 3]:
        await wr(dut, THR, v)
    chk(await peek(dut, TFL), 3, "TFL")
    chk(await peek(dut, IIR), 0xC1, "IIR")
    await wr(dut, FCR, 0x05)
    chk(await peek(dut, TFL), 0, "TFL")
    chk(await peek(dut, IIR), 0xC2, "IIR")
    chk(await rd(dut, IIR), 0xC2, "IIR")
    chk(await peek(dut, IIR), 0xC1, "IIR")
    # PTIME
    await wr(dut, IER, 0x82)
    chk(await peek(dut, IIR), 0xC2, "PTIME empty")
    chk(await peek(dut, LSR), 0x40, "LSR PTIME")
    tets = [0, 2, 4, 8]
    for k in range(1, 17):
        await wr(dut, THR, k)
        for t in range(4):
            await wr(dut, FCR, (t << 4) | 1)
            chk(await peek(dut, IIR), 0xC2 if k <= tets[t] else 0xC1,
                f"PTIME k {k} tet {tets[t]}")
        chk(await peek(dut, TFL), k, "TFL")
        chk(await peek(dut, LSR), 0x20 if k == 16 else 0x00, f"LSR PTIME k {k}")
    await wr(dut, THR, 0x99)
    chk(await peek(dut, TFL), 16, "TFL full")
    await wr(dut, FCR, 0x35)
    chk(await peek(dut, TFL), 0, "TFL")
    chk(await peek(dut, IIR), 0xC2, "IIR")
    chk(await rd(dut, IIR), 0xC2, "IIR read PTIME")
    chk(await peek(dut, IIR), 0xC2, "PTIME ignores flag")
    await wr(dut, FCR, 0x00)
    chk(await peek(dut, IIR), 0x01, "flag was cleared")
    chk(await peek(dut, LSR), 0x60, "LSR")
    # THRE flag vs transmitter
    _c.start_soon(_dbg_trace(dut, ['PADDR', 'PSEL', 'PENABLE', 'PWRITE', 'PWDATA', 'fifoe', 'ptime', 'ier', 'tet', 'tx_count', 'thre_ip', 'iid'], 40))
    await set_baud(dut, 1, 0, 0x03)
    await wr(dut, FCR, 0x01)
    chk(await peek(dut, IIR), 0xC1, "IIR")
    await wr(dut, IER, 0x02)
    for v in [0x55, 0x66, 0x77]:
        await wr(dut, THR, v)
    prev = None
    for k in range(700):
        if k:
            await FallingEdge(dut.PCLK)
        irq = int(dut.IRQ.value)
        iv = await peek(dut, IIR)
        tv = await peek(dut, TFL)
        assert iv in (0xC1, 0xC2), f"IIR {hex(iv)}"
        assert (iv == 0xC2) == (tv == 0), f"IIR {hex(iv)} TFL {tv} at {k}"
        if prev is not None:
            chk(irq, 1 if prev != 0xC1 else 0, f"IRQ at {k}")
        prev = iv
    chk(await peek(dut, LSR), 0x60, "LSR end")


@cocotb.test()
async def test_interrupt_priority(dut):
    await start(dut)
    await set_baud(dut, 1, 0, 0x03)
    await wr(dut, FCR, 0x01)
    await wr(dut, RTO, 0x01)
    await wr(dut, MCR, 0x10)
    await wr(dut, LCR, 0x43)
    await ClockCycles(dut.PCLK, 300)
    await wr(dut, LCR, 0x03)
    await ClockCycles(dut.PCLK, 20)
    chk(await peek(dut, RFL), 1, "break char")
    await wr(dut, MCR, 0x13)
    await wr(dut, CTL, 0x03)
    await wr(dut, THR, 0x41)
    await wr(dut, LCR, 0x07)
    chk(await peek(dut, LCR), 0x03, "refused")
    await wr(dut, FCR, 0x05)
    chk(await peek(dut, TFL), 0, "TFL")
    await wr(dut, IER, 0x0F)
    await ClockCycles(dut.PCLK, 200)
    chk(await peek(dut, USR) & 0x20, 0x20, "TOUT")
    chk(await peek(dut, IIR), 0xC6, "RLS")
    assert int(dut.IRQ.value) == 1
    chk(await rd(dut, LSR), 0xF9, "LSR")
    chk(await peek(dut, IIR), 0xC4, "RDA")
    await wr(dut, FCR, 0xC1)
    chk(await peek(dut, IIR), 0xCC, "CTI")
    chk(await rd(dut, RBR), 0x00, "break data")
    chk(await peek(dut, IIR), 0xC2, "THRE")
    chk(await rd(dut, IIR), 0xC2, "IIR read")
    chk(await peek(dut, IIR), 0xC0, "MSI")
    chk(await rd(dut, MSR), 0x33, "MSR")
    chk(await peek(dut, IIR), 0xC7, "BDI")
    assert int(dut.IRQ.value) == 1
    chk(await rd(dut, USR), 0x50, "USR")
    chk(await peek(dut, IIR), 0xC1, "none")
    assert int(dut.IRQ.value) == 1
    await FallingEdge(dut.PCLK)
    assert int(dut.IRQ.value) == 0


@cocotb.test()
async def test_fcr_control(dut):
    await start(dut)
    await set_baud(dut, 2, 0, 0x03)
    await wr(dut, RTO, 0)
    await wr(dut, CTL, 0x01)
    await wr(dut, FCR, 0x01)
    chk(await peek(dut, IIR), 0xC1, "IIR FIFOE")
    for v in [1, 2, 3]:
        await wr(dut, THR, v)
    chk(await peek(dut, TFL), 3, "TFL")
    await rx_char(dut, 0x31, 0x03, 32)
    await rx_char(dut, 0x32, 0x03, 32)
    chk(await peek(dut, RFL), 2, "RFL")
    await wr(dut, FCR, 0x01)
    chk(await peek(dut, TFL), 3, "TFL kept")
    chk(await peek(dut, RFL), 2, "RFL kept")
    await wr(dut, FCR, 0x03)
    chk(await peek(dut, RFL), 0, "RX cleared")
    chk(await peek(dut, TFL), 3, "TFL kept")
    await rx_char(dut, 0x77, 0x03, 32)
    chk(await peek(dut, RFL), 1, "RFL")
    await wr(dut, FCR, 0x05)
    chk(await peek(dut, TFL), 0, "TX cleared")
    chk(await peek(dut, RFL), 1, "RFL kept")
    await wr(dut, THR, 0x10)
    await wr(dut, THR, 0x20)
    chk(await peek(dut, TFL), 2, "TFL")
    await wr(dut, FCR, 0x00)
    chk(await peek(dut, TFL), 0, "TFL FIFOE off")
    chk(await peek(dut, RFL), 0, "RFL FIFOE off")
    chk(await peek(dut, IIR), 0x01, "IIR")
    await wr(dut, THR, 0x10)
    await wr(dut, THR, 0x20)
    chk(await peek(dut, TFL), 1, "TFL cap1")
    await wr(dut, FCR, 0x06)
    chk(await peek(dut, TFL), 1, "FCR bits ignored with FIFOE=0")
    await rx_char(dut, 0x12, 0x03, 32)
    await rx_char(dut, 0x34, 0x03, 32)
    chk(await peek(dut, RFL), 1, "RFL cap1")
    await wr(dut, FCR, 0x06)
    chk(await peek(dut, RFL), 1, "RFL kept")
    chk(await peek(dut, RBR), 0x34, "RBR")
    await wr(dut, FCR, 0x01)
    chk(await peek(dut, TFL), 0, "TFL")
    chk(await peek(dut, RFL), 0, "RFL")
    chk(await peek(dut, IIR), 0xC1, "IIR")
    chk(await rd(dut, LSR), 0x62, "OE kept after clear")
    chk(await peek(dut, LSR), 0x60, "LSR")
