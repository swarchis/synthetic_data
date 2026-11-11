import random
from collections import Counter, defaultdict

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout
from cocotb.utils import get_sim_time

CLK_NS = 10

A_CTRL = 0x00
A_CLKDIV = 0x04
A_CSTIME = 0x08
A_CMD = 0x0C
A_ADDR = 0x10
A_LEN = 0x14
A_TXDATA = 0x18
A_RXDATA = 0x1C
A_STATUS = 0x20
A_POLLCFG = 0x24
A_POLLSTAT = 0x28
A_INTEN = 0x2C
A_INTSTAT = 0x30
A_ERRSRC = 0x34
A_ID = 0x38
GO = 1 << 31
ID_VAL = 0x53460102

RESET_VALS = [
    (A_CTRL, 0), (A_CLKDIV, 4), (A_CSTIME, 0x00030101), (A_CMD, 0), (A_ADDR, 0), (A_LEN, 0),
    (A_TXDATA, 0), (A_RXDATA, 0), (A_STATUS, 0x28), (A_POLLCFG, 0x01000000), (A_POLLSTAT, 0),
    (A_INTEN, 0), (A_INTSTAT, 0), (A_ERRSRC, 0), (A_ID, ID_VAL),
]


class TB:
    pass


def cyc(tb):
    return (int(get_sim_time("ns")) - tb.t0) // CLK_NS


async def monitor(tb):
    d = tb.dut
    while True:
        await FallingEdge(d.PCLK)
        k = cyc(tb)
        try:
            tb.log[k] = (int(d.cs_n_o.value), int(d.sck_o.value), int(d.mosi_o.value),
                         int(d.IRQ.value), int(d.PADDR.value), int(d.PRDATA.value))
            if int(d.PREADY.value) != 1:
                tb.errors.append("PREADY not 1 at %d" % k)
        except ValueError:
            tb.errors.append("X/Z value at %d" % k)
        if getattr(tb, 'dbg', False):
            u = d.u_eng
            print("AUDIT k=%d cs=%d sck=%d state=%d stall=%d txlvl=%d psel=%d pen=%d pwr=%d paddr=%x" % (k, int(d.cs_n_o.value), int(d.sck_o.value), int(u.state.value), int(u.stall.value), int(d.u_txf.level.value), int(d.PSEL.value), int(d.PENABLE.value), int(d.PWRITE.value), int(d.PADDR.value)))
        b = None
        if tb.fn is not None:
            b = tb.fn(k)
        if b is None:
            b = tb.rng.getrandbits(1)
        d.miso_i.value = b
        tb.miso[k] = b


async def setup(dut, seed=1):
    tb = TB()
    tb.dut = dut
    tb.log = {}
    tb.miso = {}
    tb.fn = None
    tb.rng = random.Random(seed)
    tb.errors = []
    tb.Rprev = None
    tb.Dprev = 0
    tb.last = 0
    tb.watch = None
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    tb.t0 = int(get_sim_time("ns"))
    cocotb.start_soon(monitor(tb))
    await FallingEdge(dut.PCLK)
    return tb


def fin(tb):
    assert not tb.errors, "monitor errors: %s" % (tb.errors[:5],)


async def goto(tb, k):
    while cyc(tb) < k:
        await FallingEdge(tb.dut.PCLK)


async def wr(tb, addr, data):
    d = tb.dut
    d.PSEL.value = 1
    d.PENABLE.value = 0
    d.PWRITE.value = 1
    d.PADDR.value = addr
    d.PWDATA.value = data & 0xFFFFFFFF
    await FallingEdge(d.PCLK)
    d.PENABLE.value = 1
    await FallingEdge(d.PCLK)
    d.PSEL.value = 0
    d.PENABLE.value = 0
    d.PWRITE.value = 0
    if tb.watch is not None:
        d.PADDR.value = tb.watch
    return cyc(tb)


async def wr_at(tb, e, addr, data):
    await goto(tb, e - 2)
    r = await wr(tb, addr, data)
    assert r == e, "testbench scheduling error (write) %d != %d" % (r, e)
    return r


async def rdx(tb, addr):
    d = tb.dut
    d.PSEL.value = 1
    d.PENABLE.value = 0
    d.PWRITE.value = 0
    d.PADDR.value = addr
    await FallingEdge(d.PCLK)
    d.PENABLE.value = 1
    await Timer(1, "ns")
    v = int(d.PRDATA.value)
    await FallingEdge(d.PCLK)
    d.PSEL.value = 0
    d.PENABLE.value = 0
    if tb.watch is not None:
        d.PADDR.value = tb.watch
    return v, cyc(tb)


async def rdx_at(tb, e, addr):
    await goto(tb, e - 2)
    v, r = await rdx(tb, addr)
    assert r == e, "testbench scheduling error (read) %d != %d" % (r, e)
    return v


async def peek(tb, addr):
    tb.dut.PADDR.value = addr
    await Timer(1, "ns")
    return int(tb.dut.PRDATA.value)


async def rdq(tb, addr):
    await FallingEdge(tb.dut.PCLK)
    return await peek(tb, addr)


def mk(**kw):
    c = dict(en=1, mode=0, late=0, div=0, css=0, csh=0, csd=0, opcode=0x9F, amode=0, addr=0,
             dummy=0, dir=0, poll=0, length=0, bit=0, pol=0, maxpoll=0, interval=0, inten=0)
    c.update(kw)
    return c


def ctrlw(c):
    return c['en'] | (c['mode'] << 1) | (c['late'] << 2)


def cmdw(c):
    return c['opcode'] | (c['amode'] << 8) | (c['dummy'] << 12) | (c['dir'] << 16) | (c['poll'] << 17)


def cstw(c):
    return c['css'] | (c['csh'] << 8) | (c['csd'] << 16)


def pollw(c):
    return c['bit'] | (c['pol'] << 3) | (c['maxpoll'] << 8) | (c['interval'] << 16)


def is_wr(c):
    return c['dir'] == 1 and not c['poll']


async def program(tb, c):
    r = tb.rng
    await wr(tb, A_CTRL, ctrlw(c) | (r.getrandbits(32) & 0xFFFFF8F8))
    await wr(tb, A_CLKDIV, c['div'] | (r.getrandbits(24) << 8))
    await wr(tb, A_CSTIME, cstw(c) | (r.getrandbits(32) & 0xFFF0F0F0))
    await wr(tb, A_ADDR, c['addr'])
    await wr(tb, A_LEN, c['length'] | (r.getrandbits(16) << 16))
    await wr(tb, A_POLLCFG, pollw(c) | (r.getrandbits(8) & 0xF0))
    await wr(tb, A_INTEN, c['inten'] | (r.getrandbits(29) << 3))


async def push_tx(tb, txb):
    for b in txb:
        await wr(tb, A_TXDATA, b | (tb.rng.getrandbits(24) << 8))


def new_model(tb, c, L):
    return {'L': L, 'end': None, 'exp': {}, 'dc': [], 'tx0': 0, 'tx_ev': [], 'rx0': 0, 'rx_ev': [],
            'poll_ev': [], 'last0': tb.last, 'done': None, 'timeout': None, 'aborted': None,
            'err0': 0, 'inten': c['inten'], 'mode0': c['mode'], 'mode_sw': None,
            'cmdrd': cmdw(c), 'nostall': set()}


async def go(tb, c, watch=A_STATUS, L_at=None):
    word = cmdw(c) | GO | (tb.rng.getrandbits(32) & 0x7FFC0C00)
    if L_at is not None:
        await goto(tb, L_at - 2)
    tb.watch = watch
    L = await wr(tb, A_CMD, word)
    if tb.Rprev is None:
        F = L + 1
    else:
        F = max(L + 1, tb.Rprev + tb.Dprev)
    return L, F, new_model(tb, c, L)


def build_frame(F, c, txbytes=(), pauses=None, maxbytes=None):
    T = c['div'] + 1
    idle = c['mode']
    exp = {}
    t = F
    for e in range(t, t + (c['css'] + 1) * T):
        exp[e] = (0, idle, 0, 0)
    t += (c['css'] + 1) * T
    hdr = [(c['opcode'] >> i) & 1 for i in range(7, -1, -1)]
    if c['amode'] == 1:
        hdr += [(c['addr'] >> i) & 1 for i in range(23, -1, -1)]
    elif c['amode'] == 2:
        hdr += [(c['addr'] >> i) & 1 for i in range(31, -1, -1)]
    hdr += [0] * c['dummy']
    nd = 1 if c['poll'] else c['length']
    if maxbytes is not None:
        nd = min(nd, maxbytes)
    wrcmd = is_wr(c)
    mosi = 0
    starts = []
    ends = []
    samp = []
    for b in hdr:
        for e in range(t, t + T):
            exp[e] = (0, 0, b, 0)
        for e in range(t + T, t + 2 * T):
            exp[e] = (0, 1, b, 0)
        mosi = b
        t += 2 * T
    for i in range(nd):
        p = pauses.get(i, 0) if pauses else 0
        for e in range(t, t + p * T):
            exp[e] = (0, idle, mosi, 1)
        t += p * T
        starts.append(t)
        se = []
        byte = txbytes[i] if (wrcmd and i < len(txbytes)) else 0
        for j in range(8):
            b = (byte >> (7 - j)) & 1
            for e in range(t, t + T):
                exp[e] = (0, 0, b, 0)
            for e in range(t + T, t + 2 * T):
                exp[e] = (0, 1, b, 0)
            mosi = b
            se.append(t + 2 * T if c['late'] else t + T)
            t += 2 * T
        samp.append(se)
        ends.append(t)
    for e in range(t, t + (c['csh'] + 1) * T):
        exp[e] = (0, idle, mosi, 0)
    R = t + (c['csh'] + 1) * T
    return {'exp': exp, 'R': R, 'starts': starts, 'ends': ends, 'samp': samp, 'T': T,
            'D': (c['csd'] + 1) * T, 'F': F}


def rxbyte(tb, se):
    v = 0
    for e in se:
        v = (v << 1) | tb.miso[e - 3]
    return v


def step(level, ds):
    if not ds:
        return level
    for x in ds:
        level += x
    if 0 in ds:
        level = 0
    return level


def verify(tb, m, lo, hi):
    L = m['L']
    end = m['end']
    dcs = Counter(m['dc'])
    txe = defaultdict(list)
    rxe = defaultdict(list)
    for e, x in m['tx_ev']:
        txe[e].append(x)
    for e, x in m['rx_ev']:
        rxe[e].append(x)
    pe = dict(m['poll_ev'])
    exp = m['exp']
    dcount = 0
    count = 0
    last = m['last0']
    tx = m['tx0']
    rx = m['rx0']
    prev_int = 2 if m['err0'] else 0
    for k in range(L, hi + 1):
        dcount = (dcount + dcs.get(k, 0)) & 0xFFFF
        if k in pe:
            count = (count + 1) & 0xFF
            last = pe[k]
        tx = step(tx, txe.get(k))
        rx = step(rx, rxe.get(k))
        errsrc = m['err0'] | (0x10 if (m['aborted'] is not None and k >= m['aborted']) else 0)
        intstat = 0
        if m['done'] is not None and k >= m['done']:
            intstat |= 1
        if errsrc:
            intstat |= 2
        if m['timeout'] is not None and k >= m['timeout']:
            intstat |= 4
        irq_e = 1 if (prev_int & m['inten']) else 0
        prev_int = intstat
        if k < lo:
            continue
        ent = tb.log.get(k)
        assert ent is not None, "no sample at edge %d" % k
        cs, sck, mosi, irq, paddr, prd = ent
        if k in exp:
            ecs, esck, emosi, est = exp[k]
        else:
            md = m['mode0']
            if m['mode_sw'] is not None and k >= m['mode_sw'][0] + 1:
                md = m['mode_sw'][1]
            ecs, esck, emosi, est = 1, md, 0, 0
        rel = k - L
        assert cs == ecs, "cs_n_o=%d expected %d at L+%d" % (cs, ecs, rel)
        assert sck == esck, "sck_o=%d expected %d at L+%d" % (sck, esck, rel)
        assert mosi == emosi, "mosi_o=%d expected %d at L+%d" % (mosi, emosi, rel)
        assert irq == irq_e, "IRQ=%d expected %d at L+%d" % (irq, irq_e, rel)
        word = (paddr >> 2) & 0x3FF
        if word == 8:
            busy = 1 if (k < end) else 0
            st = (busy | (est << 1) | ((1 if tx == 8 else 0) << 2) | ((1 if tx == 0 else 0) << 3)
                  | ((1 if rx == 8 else 0) << 4) | ((1 if rx == 0 else 0) << 5)
                  | (tx << 8) | (rx << 12) | (dcount << 16))
            msk = 0xFFFFFFFF
            if k in m['nostall']:
                msk = 0xFFFFFFFD
            assert (prd & msk) == (st & msk), "STATUS=%08x expected %08x at L+%d" % (prd, st, rel)
        elif word == 10:
            ps = last | (count << 8)
            assert prd == ps, "POLLSTAT=%08x expected %08x at L+%d" % (prd, ps, rel)
        elif word == 12:
            assert prd == intstat, "INTSTAT=%x expected %x at L+%d" % (prd, intstat, rel)
        elif word == 13:
            assert prd == errsrc, "ERRSRC=%x expected %x at L+%d" % (prd, errsrc, rel)
        elif word == 14:
            assert prd == ID_VAL
        elif word == 3 and m['cmdrd'] is not None:
            assert prd == m['cmdrd'], "CMD=%08x expected %08x at L+%d" % (prd, m['cmdrd'], rel)


async def post(tb, m, rxb, tx_left=0, errs=0):
    ei = (1 if m['done'] is not None else 0) | (4 if m['timeout'] is not None else 0)
    es = errs | (0x10 if m['aborted'] is not None else 0)
    if es:
        ei |= 2
    v = await rdq(tb, A_INTSTAT)
    assert v == ei, "INTSTAT=%x expected %x" % (v, ei)
    v = await rdq(tb, A_ERRSRC)
    assert v == es, "ERRSRC=%x expected %x" % (v, es)
    for b in rxb:
        v = await rdq(tb, A_RXDATA)
        assert v == b, "RXDATA=%x expected %x" % (v, b)
        v, _ = await rdx(tb, A_RXDATA)
        assert v == b, "RXDATA=%x expected %x" % (v, b)
    v = await rdq(tb, A_RXDATA)
    assert v == 0, "RXDATA when empty = %x" % v
    st = (0x20 | (8 if tx_left == 0 else 0) | (4 if tx_left == 8 else 0) | (tx_left << 8)
          | ((len(m['dc']) & 0xFFFF) << 16))
    v = await rdq(tb, A_STATUS)
    assert v == st, "STATUS=%08x expected %08x" % (v, st)
    tb.watch = None
    await wr(tb, A_INTSTAT, 5)
    if es:
        await wr(tb, A_ERRSRC, 0x1F)


async def run_cmd(tb, c, prog=True, L_at=None, watch=A_STATUS, txb=None, push=True, steer=None,
                  cfgs=None, hook=None, do_post=True, tx0=None):
    wrcmd = is_wr(c)
    if txb is None:
        txb = [tb.rng.getrandbits(8) for _ in range(c['length'])] if wrcmd else []
    if prog:
        await program(tb, c)
    if push:
        await push_tx(tb, txb)
    L, F, m = await go(tb, c, watch, L_at)
    m['tx0'] = len(txb) if tx0 is None else tx0  # AUDIT FIX: allow bytes already in the TX FIFO
    fcs = cfgs if cfgs else [c]
    if steer is not None:
        sched = {}
        Fj = F
        for j, b in enumerate(steer):
            frj = build_frame(Fj, fcs[min(j, len(fcs) - 1)], ())
            for i, e in enumerate(frj['samp'][0]):
                sched[e - 3] = (b >> (7 - i)) & 1
            Fj = frj['R'] + max(frj['D'], c['interval'])
        tb.fn = sched.get
    if hook is not None:
        await hook(tb, m, F)
    count = 0
    fi = 0
    rxb = []
    while True:
        fr = build_frame(F, fcs[min(fi, len(fcs) - 1)], txb)
        m['exp'].update(fr['exp'])
        await goto(tb, fr['R'] + 1)
        m['dc'] += fr['ends']
        tb.Rprev = fr['R']
        tb.Dprev = fr['D']
        if c['poll']:
            b = rxbyte(tb, fr['samp'][0])
            m['poll_ev'].append((fr['ends'][0], b))
            count = (count + 1) & 0xFF
            if ((b >> c['bit']) & 1) == c['pol']:
                m['done'] = fr['R']
                break
            if c['maxpoll'] and count == c['maxpoll']:
                m['timeout'] = fr['R']
                break
            F = fr['R'] + max(fr['D'], c['interval'])
            fi += 1
        else:
            if wrcmd:
                m['tx_ev'] += [(s, -1) for s in fr['starts']]
            else:
                rxb = [rxbyte(tb, se) for se in fr['samp']]
                m['rx_ev'] += [(e, 1) for e in fr['ends']]
            m['done'] = fr['R']
            break
    m['end'] = fr['R']
    tail = 4
    if c['poll']:
        tail = min(max(fr['D'], c['interval']), 60) + 6
    await goto(tb, m['end'] + tail + 1)
    tb.fn = None
    verify(tb, m, L, m['end'] + tail)
    if m['poll_ev']:
        tb.last = m['poll_ev'][-1][1]
    if do_post:
        await post(tb, m, rxb, tx_left=len(txb) - (c['length'] if wrcmd else 0))
    return m, rxb


async def run_scn(tb, c, txb_pre, txb_all, pauses, actions):
    await program(tb, c)
    await push_tx(tb, txb_pre)
    L, F, m = await go(tb, c)
    m['tx0'] = len(txb_pre)
    fr = build_frame(F, c, txb_all, pauses)
    acts, tx_extra, rx_extra = actions(fr)
    results = []
    for (e, kind, a, dta) in acts:
        if kind == 'w':
            await wr_at(tb, e, a, dta)
        else:
            results.append(await rdx_at(tb, e, a))
    await goto(tb, fr['R'] + 6)
    m['exp'] = fr['exp']
    m['dc'] = list(fr['ends'])
    m['done'] = fr['R']
    m['end'] = fr['R']
    rxb = []
    if is_wr(c):
        m['tx_ev'] = [(s, -1) for s in fr['starts']] + tx_extra
    else:
        m['tx_ev'] = list(tx_extra)
        if not c['poll']:
            m['rx_ev'] = [(e, 1) for e in fr['ends']] + rx_extra
            rxb = [rxbyte(tb, se) for se in fr['samp']]
    tb.Rprev = fr['R']
    tb.Dprev = fr['D']
    verify(tb, m, L, fr['R'] + 5)
    return m, fr, results, rxb


async def abort_case(tb, c, xf, txb=(), pauses=None, tail=6, clr_at_end=False, maxbytes=None):
    wrcmd = is_wr(c)
    await program(tb, c)
    await push_tx(tb, txb)
    L, F, m = await go(tb, c)
    fr = build_frame(F, c, txb, pauses, maxbytes)
    exp = fr['exp']
    X = xf(fr)
    hold0 = fr['R'] - (c['csh'] + 1) * fr['T']
    await wr_at(tb, X, A_CTRL, ctrlw(c) | 0x400)
    if X <= hold0:
        stalled = exp[X - 1][3] == 1
        keep = exp[X - 1][2]
        for e in [e for e in exp if e >= X]:
            del exp[e]
        Rn = X + (c['csh'] + 1) * fr['T']
        for e in range(X, Rn):
            exp[e] = (0, c['mode'], keep, 0)
        if stalled:
            m['nostall'] = set(range(X, Rn))
    else:
        Rn = fr['R']
    if clr_at_end:
        await wr_at(tb, Rn, A_ERRSRC, 0x10)
    await goto(tb, Rn + tail + 1)
    m['exp'] = exp
    m['dc'] = [e for e in fr['ends'] if e < X]
    m['tx0'] = len(txb)
    m['tx_ev'] = [(X, 0)]
    m['rx_ev'] = [(X, 0)]
    if wrcmd:
        m['tx_ev'] += [(s, -1) for s in fr['starts'] if s < X]
    elif c['poll']:
        m['poll_ev'] = [(e, rxbyte(tb, fr['samp'][i])) for i, e in enumerate(fr['ends']) if e < X]
    else:
        m['rx_ev'] += [(e, 1) for e in fr['ends'] if e < X]
    m['aborted'] = Rn
    m['end'] = Rn
    tb.Rprev = Rn
    tb.Dprev = fr['D']
    verify(tb, m, L, Rn + tail)
    if m['poll_ev']:
        tb.last = m['poll_ev'][-1][1]
    v = await rdq(tb, A_ERRSRC)
    assert v == 0x10, "ERRSRC=%x after abort" % v
    v = await rdq(tb, A_INTSTAT)
    assert v == 2, "INTSTAT=%x after abort" % v
    v = await rdq(tb, A_STATUS)
    assert v == (0x28 | (len(m['dc']) << 16)), "STATUS=%08x after abort" % v
    tb.watch = None
    await wr(tb, A_ERRSRC, 0x1F)
    return m, fr


# ----------------------------------------------------------------------------------------------


@cocotb.test()
async def test_reset_and_registers(dut):
    tb = await setup(dut, 11)
    d = dut
    assert int(d.cs_n_o.value) == 1 and int(d.sck_o.value) == 0 and int(d.mosi_o.value) == 0
    assert int(d.IRQ.value) == 0 and int(d.PREADY.value) == 1
    for a, v in RESET_VALS:
        r = await rdq(tb, a)
        assert r == v, "reset value of %x: %x expected %x" % (a, r, v)
    # proper APB reads give the same values
    for a, v in RESET_VALS:
        if a == A_RXDATA:
            continue
        r, _ = await rdx(tb, a)
        assert r == v
    for a in (0x3C, 0x40, 0x44, 0x7C, 0x80, 0x100, 0x200, 0x400, 0x800, 0xFFC, 0xF38, 0x13C):
        assert (await rdq(tb, a)) == 0, "unmapped %x" % a
    for b in range(6, 12):
        for off in range(0, 0x3C, 4):
            assert (await rdq(tb, (1 << b) | off)) == 0, "unmapped %x" % ((1 << b) | off)
    assert (await rdq(tb, 0xABCDE038)) == ID_VAL
    assert (await rdq(tb, 0x1004)) == 4
    assert (await rdq(tb, 0x3B)) == ID_VAL
    assert (await rdq(tb, 0x07)) == 4
    assert (await rdq(tb, 0xFFFFF00A)) == 0x30101
    assert (await rdq(tb, 0x27)) == 0x01000000

    # sck follows MODE one cycle late while deselected
    W = await wr(tb, A_CTRL, 2)
    await goto(tb, W + 3)
    assert tb.log[W][1] == 0 and tb.log[W + 1][1] == 1 and tb.log[W + 2][1] == 1
    W = await wr(tb, A_CTRL, 0)
    await goto(tb, W + 3)
    assert tb.log[W][1] == 1 and tb.log[W + 1][1] == 0 and tb.log[W + 2][1] == 0

    masks = [(A_CTRL, 0x7), (A_CLKDIV, 0xFF), (A_CSTIME, 0xF0F0F), (A_CMD, 0x3F3FF),
             (A_ADDR, 0xFFFFFFFF), (A_LEN, 0xFFFF), (A_POLLCFG, 0xFFFFFF0F), (A_INTEN, 0x7)]
    for a, msk in masks:
        w = 0xFFFFFFFF if a != A_CMD else 0x7FFFFFFF
        await wr(tb, a, w)
        r = await rdq(tb, a)
        assert r == msk, "reg %x all-ones readback %x" % (a, r)
    assert (await rdq(tb, A_ERRSRC)) == 0
    assert (await rdq(tb, A_INTSTAT)) == 0
    assert ((await rdq(tb, A_STATUS)) & 0xFFFF) == 0x28
    for a, msk in masks:
        await wr(tb, a, 0)
        r = await rdq(tb, a)
        assert r == 0, "reg %x zero readback %x" % (a, r)
    for _ in range(8):
        for a, msk in masks:
            w = tb.rng.getrandbits(32)
            if a == A_CMD:
                w &= 0x7FFFFFFF
            if a == A_CTRL:
                w &= 0xFFFFF8FF
            await wr(tb, a, w)
            r = await rdq(tb, a)
            assert r == (w & msk), "reg %x readback %x expected %x" % (a, r, w & msk)
    # each register is independent
    vals = {}
    for a, msk in masks:
        w = tb.rng.getrandbits(32) & msk
        if a == A_CTRL:
            w = 5
        if a == A_INTEN:
            w = 0
        vals[a] = w
        await wr(tb, a, w)
    for a, msk in masks:
        assert (await rdq(tb, a)) == vals[a]
    # aliases and unaligned writes
    await wr(tb, 0x7007, 0xAB)
    assert (await rdq(tb, A_CLKDIV)) == 0xAB
    await wr(tb, 0xFFFF0016, 0x1234)
    assert (await rdq(tb, A_LEN)) == 0x1234
    vals[A_CLKDIV] = 0xAB
    vals[A_LEN] = 0x1234

    async def snapshot():
        out = []
        for a, _v in RESET_VALS:
            out.append(await rdq(tb, a))
        return out

    snap = await snapshot()
    # read-only registers
    for a in (A_STATUS, A_POLLSTAT, A_ID, A_RXDATA):
        await wr(tb, a, 0xFFFFFFFF)
        await wr(tb, a, 0)
    assert (await snapshot()) == snap
    # unmapped offsets (EN = 1 here, so a mis-decoded GO would be visible)
    await wr(tb, 0x3C, 0xFFFFFFFF)
    for b in range(6, 12):
        for off in range(0, 0x3C, 4):
            await wr(tb, (1 << b) | off, 0xFFFFFFFF)
    await wr(tb, 0xFFC, 0xFFFFFFFF)
    assert (await snapshot()) == snap
    assert int(d.cs_n_o.value) == 1
    # incomplete transfers do nothing
    d.PSEL.value = 1
    d.PWRITE.value = 1
    d.PENABLE.value = 0
    d.PADDR.value = A_CLKDIV
    d.PWDATA.value = 0x77
    await FallingEdge(d.PCLK)
    await FallingEdge(d.PCLK)
    d.PSEL.value = 0
    d.PENABLE.value = 1
    await FallingEdge(d.PCLK)
    await FallingEdge(d.PCLK)
    d.PSEL.value = 1
    d.PENABLE.value = 1
    d.PWRITE.value = 0
    await FallingEdge(d.PCLK)
    await FallingEdge(d.PCLK)
    d.PSEL.value = 0
    d.PENABLE.value = 0
    d.PWRITE.value = 0
    assert (await snapshot()) == snap
    # TXDATA is write-only
    await wr(tb, A_TXDATA, 0xFF)
    assert (await rdq(tb, A_TXDATA)) == 0
    assert ((await rdq(tb, A_STATUS)) & 0xFFFF) == 0x0120
    # reading INTSTAT / ERRSRC has no side effect; ID constant
    assert (await rdq(tb, A_ID)) == ID_VAL
    await ClockCycles(d.PCLK, 3)
    fin(tb)


@cocotb.test()
async def test_fifo_flags(dut):
    tb = await setup(dut, 22)
    d = dut
    await wr(tb, A_CTRL, 1)
    for i in range(1, 9):
        await wr(tb, A_TXDATA, 0x10 + i)
        st = await rdq(tb, A_STATUS)
        e = 0x20 | (i << 8) | (4 if i == 8 else 0)
        assert st == e, "STATUS %x expected %x" % (st, e)
    assert (await rdq(tb, A_ERRSRC)) == 0
    await wr(tb, A_TXDATA, 0x99)
    assert (await rdq(tb, A_STATUS)) == 0x824
    assert (await rdq(tb, A_ERRSRC)) == 1
    assert (await rdq(tb, A_INTSTAT)) == 2
    await wr(tb, A_ERRSRC, 1)
    assert (await rdq(tb, A_ERRSRC)) == 0
    assert (await rdq(tb, A_INTSTAT)) == 0
    # writes with bits 8..10 clear do not flush
    await wr(tb, A_CTRL, 0xFFFFF801)
    assert (await rdq(tb, A_STATUS)) == 0x824
    await wr(tb, A_CTRL, 0x201)
    assert (await rdq(tb, A_STATUS)) == 0x824
    await wr(tb, A_CTRL, 0x105)
    assert (await rdq(tb, A_STATUS)) == 0x28
    assert (await rdq(tb, A_CTRL)) == 5
    await wr(tb, A_CTRL, 0x1)
    assert (await rdq(tb, A_CTRL)) == 1
    # RX underflow
    v, _ = await rdx(tb, A_RXDATA)
    assert v == 0
    assert (await rdq(tb, A_ERRSRC)) == 2
    assert (await rdq(tb, A_STATUS)) == 0x28
    await wr(tb, A_ERRSRC, 2)
    assert (await rdq(tb, A_ERRSRC)) == 0
    # fill RX
    c = mk(length=8, div=0, late=1, opcode=0x03)
    m, rxb = await run_cmd(tb, c, do_post=False)
    tb.watch = None
    st = await rdq(tb, A_STATUS)
    assert st == (0x8018 | (8 << 16)), "STATUS %x" % st
    assert (await rdq(tb, A_RXDATA)) == rxb[0]
    # non-transfers do not pop
    d.PSEL.value = 1
    d.PENABLE.value = 0
    d.PWRITE.value = 0
    d.PADDR.value = A_RXDATA
    await FallingEdge(d.PCLK)
    await FallingEdge(d.PCLK)
    d.PSEL.value = 0
    d.PENABLE.value = 1
    await FallingEdge(d.PCLK)
    await FallingEdge(d.PCLK)
    d.PENABLE.value = 0
    await wr(tb, A_RXDATA, 0xFFFFFFFF)
    assert ((await rdq(tb, A_STATUS)) & 0xFFFF) == 0x8018
    for i in range(8):
        assert (await rdq(tb, A_RXDATA)) == rxb[i]
        v, _ = await rdx(tb, A_RXDATA)
        assert v == rxb[i]
        st = (await rdq(tb, A_STATUS)) & 0xFFFF
        lv = 7 - i
        e = 0x08 | (lv << 12) | (0x20 if lv == 0 else 0)
        assert st == e, "STATUS %x expected %x" % (st, e)
    assert (await rdq(tb, A_RXDATA)) == 0
    assert (await rdq(tb, A_ERRSRC)) == 0
    await wr(tb, A_INTSTAT, 5)
    # RXCLR flushes RX only, TXCLR flushes TX only
    c = mk(length=3, div=1, opcode=0x0B)
    m, rxb = await run_cmd(tb, c, do_post=False)
    tb.watch = None
    await push_tx(tb, [1, 2])
    assert ((await rdq(tb, A_STATUS)) & 0xFFFF) == 0x3200
    await wr(tb, A_CTRL, 0x201)
    assert ((await rdq(tb, A_STATUS)) & 0xFFFF) == 0x0220
    assert (await rdq(tb, A_RXDATA)) == 0
    c = mk(length=2, div=0, opcode=0x0B)
    m, rxb = await run_cmd(tb, c, do_post=False, txb=[], push=False, tx0=2)  # AUDIT FIX: TX FIFO still holds [1, 2]
    tb.watch = None
    assert ((await rdq(tb, A_STATUS)) & 0xFFFF) == 0x2200
    await wr(tb, A_CTRL, 0x101)
    assert ((await rdq(tb, A_STATUS)) & 0xFFFF) == 0x2008
    assert (await rdq(tb, A_RXDATA)) == rxb[0]
    await push_tx(tb, [7, 8, 9])
    # ABORT while idle: flush both, nothing else
    await wr(tb, A_CTRL, 0x401)
    st = await rdq(tb, A_STATUS)
    assert st == (0x28 | (2 << 16)), "STATUS %x" % st
    assert (await rdq(tb, A_ERRSRC)) == 0
    assert (await rdq(tb, A_INTSTAT)) == 1
    assert (await rdq(tb, A_CTRL)) == 1
    await wr(tb, A_INTSTAT, 1)
    # FIFOs still work after flushes (order kept)
    c = mk(length=5, dir=1, div=0, opcode=0x02)
    await run_cmd(tb, c)
    c = mk(length=4, dir=0, div=0, opcode=0x03)
    await run_cmd(tb, c)
    fin(tb)


@cocotb.test()
async def test_errors_and_irq(dut):
    tb = await setup(dut, 33)
    d = dut
    await wr(tb, A_CTRL, 0)
    await wr(tb, A_INTEN, 2)
    W = await wr(tb, A_CMD, GO | 0x9F)
    assert ((await peek(tb, A_STATUS)) & 3) == 0
    assert (await peek(tb, A_ERRSRC)) == 8
    assert (await peek(tb, A_INTSTAT)) == 2
    await goto(tb, W + 40)
    assert tb.log[W][3] == 0 and tb.log[W + 1][3] == 1
    for k in range(W, W + 39):
        assert tb.log[k][0] == 1, "cs fell after rejected start"
    assert (await rdq(tb, A_CMD)) == 0x9F
    assert (await rdq(tb, A_STATUS)) == 0x28
    # clears that must not work
    await wr(tb, A_ERRSRC, 0x17)
    assert (await rdq(tb, A_ERRSRC)) == 8
    await wr(tb, A_ERRSRC, 0)
    assert (await rdq(tb, A_ERRSRC)) == 8
    await wr(tb, A_INTSTAT, 7)
    assert (await rdq(tb, A_ERRSRC)) == 8
    assert (await rdq(tb, A_INTSTAT)) == 2
    W2 = await wr(tb, A_ERRSRC, 8)
    assert (await peek(tb, A_ERRSRC)) == 0
    assert (await peek(tb, A_INTSTAT)) == 0
    await goto(tb, W2 + 3)
    assert tb.log[W2 - 1][3] == 1 and tb.log[W2][3] == 1 and tb.log[W2 + 1][3] == 0
    # INTEN gating
    await wr(tb, A_INTEN, 5)
    Wb = await wr(tb, A_CMD, GO | 0x05)
    assert (await peek(tb, A_ERRSRC)) == 8
    W3 = await wr(tb, A_INTEN, 2)
    await goto(tb, W3 + 3)
    for k in range(Wb, W3 + 1):
        assert tb.log[k][3] == 0
    assert tb.log[W3 + 1][3] == 1 and tb.log[W3 + 2][3] == 1
    W4 = await wr(tb, A_INTEN, 5)
    await goto(tb, W4 + 3)
    assert tb.log[W4][3] == 1 and tb.log[W4 + 1][3] == 0
    await wr(tb, A_ERRSRC, 8)
    # AMODE = 3 with EN = 1
    await wr(tb, A_CTRL, 1)
    await wr(tb, A_INTEN, 0)
    W = await wr(tb, A_CMD, GO | 0x3AB)
    assert ((await peek(tb, A_STATUS)) & 3) == 0
    assert (await peek(tb, A_ERRSRC)) == 8
    await goto(tb, W + 30)
    for k in range(W, W + 29):
        assert tb.log[k][0] == 1
    assert (await rdq(tb, A_CMD)) == 0x3AB
    await wr(tb, A_ERRSRC, 8)
    # rejected start keeps DCOUNT / COUNT
    c = mk(length=2, div=0, inten=1)
    await run_cmd(tb, c)
    await wr(tb, A_CTRL, 0)
    await wr(tb, A_CMD, GO | 0x9F)
    assert (await rdq(tb, A_STATUS)) == (0x28 | (2 << 16))
    assert (await rdq(tb, A_ERRSRC)) == 8
    await wr(tb, A_CTRL, 1)
    await wr(tb, A_CMD, GO | 0x39F)
    assert (await rdq(tb, A_STATUS)) == (0x28 | (2 << 16))
    await wr(tb, A_ERRSRC, 8)
    assert (await rdq(tb, A_ERRSRC)) == 0

    # all five error sources, then individual clears
    v, _ = await rdx(tb, A_RXDATA)
    assert v == 0
    await wr(tb, A_CTRL, 0)
    await wr(tb, A_CMD, GO | 0x9F)
    c = mk(length=20, div=0)
    await program(tb, c)
    await push_tx(tb, [1, 2, 3, 4, 5, 6, 7, 8, 9])
    assert (await rdq(tb, A_ERRSRC)) == 0xB
    L, F, m = await go(tb, c)
    tb.watch = None
    assert ((await peek(tb, A_STATUS)) & 1) == 1
    await wr(tb, A_CMD, GO | 0x9F)
    assert (await rdq(tb, A_ERRSRC)) == 0xF
    await ClockCycles(d.PCLK, 12)
    await FallingEdge(d.PCLK)
    await wr(tb, A_CTRL, 0x401)
    await ClockCycles(d.PCLK, 8)
    await FallingEdge(d.PCLK)
    assert int(d.cs_n_o.value) == 1
    assert (await rdq(tb, A_ERRSRC)) == 0x1F
    assert (await rdq(tb, A_INTSTAT)) == 2
    assert ((await rdq(tb, A_STATUS)) & 0xFFFF) == 0x28
    await wr(tb, A_INTSTAT, 7)
    await wr(tb, A_ERRSRC, 0xFFFFFFE0)
    assert (await rdq(tb, A_ERRSRC)) == 0x1F
    rem = 0x1F
    for b in (2, 0, 4, 1, 3):
        await wr(tb, A_ERRSRC, 1 << b)
        rem &= ~(1 << b)
        assert (await rdq(tb, A_ERRSRC)) == rem
        assert (await rdq(tb, A_INTSTAT)) == (2 if rem else 0)
    tb.Rprev = None
    await ClockCycles(d.PCLK, 4)
    await FallingEdge(d.PCLK)

    # DONE and TIMEOUT clear individually
    for first in (4, 1):
        tb.fn = lambda k: 0
        cp = mk(poll=1, bit=2, pol=1, maxpoll=1, div=0)
        await run_cmd(tb, cp, do_post=False)
        tb.watch = None
        assert (await rdq(tb, A_INTSTAT)) == 4
        cr = mk(length=0, div=0)
        await run_cmd(tb, cr, do_post=False)
        tb.watch = None
        assert (await rdq(tb, A_INTSTAT)) == 5
        await wr(tb, A_INTSTAT, 0)
        await wr(tb, A_INTSTAT, 2)
        await wr(tb, A_ERRSRC, 0x1F)
        assert (await rdq(tb, A_INTSTAT)) == 5
        await wr(tb, A_INTSTAT, first)
        assert (await rdq(tb, A_INTSTAT)) == (5 & ~first)
        await wr(tb, A_INTSTAT, 5 & ~first)
        assert (await rdq(tb, A_INTSTAT)) == 0
    # IRQ for each enable combination
    for inten in range(8):
        c = mk(length=1, div=0, inten=inten)
        await run_cmd(tb, c, watch=A_INTSTAT)
        tb.fn = lambda k: 0
        cp = mk(poll=1, bit=7, pol=1, maxpoll=2, div=0, inten=inten, interval=2)
        await run_cmd(tb, cp, watch=A_INTSTAT)
    fin(tb)


@cocotb.test()
async def test_generic_random(dut):
    tb = await setup(dut, 44)
    r = tb.rng
    for it in range(46):
        c = mk(mode=r.getrandbits(1), late=r.getrandbits(1),
               div=r.choice([0, 0, 1, 1, 2, 3]),
               css=r.choice([0, 1, 2, 3, r.randint(0, 15)]),
               csh=r.choice([0, 1, 2, 3, r.randint(0, 15)]),
               csd=r.choice([0, 1, 2, r.randint(0, 15)]),
               opcode=r.getrandbits(8), amode=r.randint(0, 2), addr=r.getrandbits(32),
               dummy=r.choice([0, 0, 1, 2, 7, 8, 15, r.randint(0, 15)]),
               dir=r.getrandbits(1), poll=1 if r.random() < 0.25 else 0,
               length=r.randint(0, 8), bit=r.randint(0, 7), pol=r.getrandbits(1),
               maxpoll=r.randint(1, 3), interval=r.choice([0, 1, 5, 17, 40]),
               inten=r.getrandbits(3))
        watch = r.choice([A_STATUS, A_STATUS, A_STATUS, A_POLLSTAT, A_INTSTAT, A_ERRSRC])
        await run_cmd(tb, c, watch=watch)
    fin(tb)


@cocotb.test()
async def test_deselect(dut):
    tb = await setup(dut, 55)
    for div, csd in ((0, 0), (0, 3), (1, 15), (3, 9), (2, 0), (0, 15), (2, 6)):
        c = mk(div=div, csd=csd, length=1, opcode=0x3C, inten=1, mode=div & 1)
        await run_cmd(tb, c)
        await run_cmd(tb, c, prog=False)
        await run_cmd(tb, c, prog=False, watch=A_INTSTAT)
    c = mk(div=3, csd=9, length=1, opcode=0xC3, inten=1, late=1)
    await run_cmd(tb, c)
    for off in (-2, -1, 0, 1, -3):
        await run_cmd(tb, c, prog=False, L_at=tb.Rprev + 40 + off)
    c = mk(div=1, csd=15, css=1, length=0, dir=1, opcode=0x06, inten=1)
    await run_cmd(tb, c)
    for off in (-1, 0, -2, -6):
        await run_cmd(tb, c, prog=False, L_at=tb.Rprev + 32 + off)
    fin(tb)


@cocotb.test()
async def test_capture_at_frame_start(dut):
    tb = await setup(dut, 66)
    c = mk(div=1, css=1, csh=1, csd=15, length=1, opcode=0x5A, inten=1)
    await run_cmd(tb, c)

    # CLKDIV written exactly at F: not captured
    async def h1(tb, m, F):
        await wr_at(tb, F, A_CLKDIV, 2)
    await run_cmd(tb, c, prog=False, hook=h1)
    # now register DIV = 2; this frame captured DIV = 1 -> Dprev = 32
    # CLKDIV written at F - 1: captured
    c3 = dict(c)
    c3['div'] = 3

    async def h2(tb, m, F):
        await wr_at(tb, F - 1, A_CLKDIV, 3)
    await run_cmd(tb, c3, prog=False, hook=h2)

    # CTRL (EN=0, MODE=1, LATE=1) written at F: not captured, EN change ignored
    async def h3(tb, m, F):
        await wr_at(tb, F, A_CTRL, 6)
        m['mode_sw'] = (F, 1)
    await run_cmd(tb, c3, prog=False, hook=h3)
    await wr(tb, A_CTRL, 7)
    c4 = dict(c3)
    c4['mode'] = 1
    c4['late'] = 1

    # CSTIME written at F: not captured
    async def h4(tb, m, F):
        await wr_at(tb, F, A_CSTIME, 3 | (0 << 8) | (15 << 16))
    await run_cmd(tb, c4, prog=False, hook=h4)
    c5 = dict(c4)
    c5['css'] = 3
    c5['csh'] = 0
    # CTRL written at F - 1: captured
    c6 = dict(c5)
    c6['mode'] = 0
    c6['late'] = 0

    async def h5(tb, m, F):
        await wr_at(tb, F - 1, A_CTRL, 1)
        m['mode0'] = 1
        m['mode_sw'] = (F - 1, 0)
    await run_cmd(tb, c6, prog=False, hook=h5)

    # CSTIME written at F - 1: captured
    c7 = dict(c6)
    c7['css'] = 0
    c7['csh'] = 4
    c7['csd'] = 2

    async def h6(tb, m, F):
        await wr_at(tb, F - 1, A_CSTIME, 0 | (4 << 8) | (2 << 16))
    await run_cmd(tb, c7, prog=False, hook=h6)
    await run_cmd(tb, c7, prog=False)

    # mid-frame writes of CLKDIV / CSTIME / CTRL do not change the running frame
    c8 = mk(div=2, css=2, csh=2, csd=3, length=2, opcode=0x77, inten=1, amode=1, addr=0xA5C3F0)

    async def h7(tb, m, F):
        await wr_at(tb, F + 7, A_CLKDIV, 0)
        await wr(tb, A_CSTIME, 0)
        W = await wr(tb, A_CTRL, 7)
        m['mode_sw'] = (W, 1)
    await run_cmd(tb, c8, hook=h7)
    c9 = dict(c8)
    c9.update(div=0, css=0, csh=0, csd=0, mode=1, late=1)
    await run_cmd(tb, c9, prog=False)
    fin(tb)


@cocotb.test()
async def test_post_start_writes_and_cmdbusy(dut):
    tb = await setup(dut, 77)
    c = mk(div=1, css=0, csh=1, amode=2, addr=0x12345678, dummy=2, length=2, opcode=0x0C, inten=1)

    async def h(tb, m, F):
        m['cmdrd'] = None
        await wr(tb, A_ADDR, 0xEDCBA987)
        await wr(tb, A_LEN, 5)
        await wr(tb, A_CMD, 0x1F1FF)
        await wr(tb, A_POLLCFG, 0x00050F0F)
    m, rxb = await run_cmd(tb, c, hook=h)
    assert (await rdq(tb, A_ADDR)) == 0xEDCBA987
    assert (await rdq(tb, A_LEN)) == 5
    assert (await rdq(tb, A_CMD)) == 0x1F1FF
    assert (await rdq(tb, A_POLLCFG)) == 0x00050F0F

    # same for a write command (data bytes come from the TX FIFO, LEN from start time)
    c = mk(div=0, amode=1, addr=0xABCDEF, dummy=0, length=3, dir=1, opcode=0x02, inten=1)

    async def hw(tb, m, F):
        m['cmdrd'] = None
        await wr(tb, A_ADDR, 0)
        await wr(tb, A_LEN, 1)
        await wr(tb, A_CMD, 0x0003)
    await run_cmd(tb, c, hook=hw)
    assert (await rdq(tb, A_CMD)) == 0x0003

    # polling command: POLLCFG captured at start
    c = mk(div=0, poll=1, bit=4, pol=1, maxpoll=2, interval=6, opcode=0x05, inten=4)

    async def hp(tb, m, F):
        m['cmdrd'] = None
        await wr(tb, A_POLLCFG, (1 << 8) | (40 << 16) | 4)
        await wr(tb, A_CMD, 0x0005)
        await wr(tb, A_LEN, 3)
    m, _ = await run_cmd(tb, c, hook=hp, steer=[0xEF, 0xEF], watch=A_POLLSTAT)
    assert m['timeout'] is not None

    # CMDBUSY: start request while busy (even with AMODE = 3) only sets CMDBUSY
    c = mk(div=1, amode=1, addr=0x00FF55, length=2, opcode=0x13, inten=1)

    async def hb(tb, m, F):
        m['cmdrd'] = None
        await wr_at(tb, F + 5, A_CMD, GO | 0x3F3A5)
    m, rxb = await run_cmd(tb, c, hook=hb, do_post=False)
    await post(tb, m, rxb, errs=4)
    assert (await rdq(tb, A_CMD)) == 0x3F3A5

    # start request while waiting for the first frame (BUSY = 1, cs high)
    c = mk(div=3, csd=15, length=1, opcode=0x31, inten=1)
    await run_cmd(tb, c)

    async def hb2(tb, m, F):
        m['cmdrd'] = None
        await wr(tb, A_CMD, GO | cmdw(c))
    m, rxb = await run_cmd(tb, c, prog=False, hook=hb2, do_post=False)
    await post(tb, m, rxb, errs=4)

    # DONE set at the same edge as a clearing write: stays set
    c = mk(div=1, length=1, opcode=0x44, inten=1, csh=1)

    async def hd(tb, m, F):
        fr = build_frame(F, c)
        await wr_at(tb, fr['R'], A_INTSTAT, 1)
    await run_cmd(tb, c, hook=hd, watch=A_INTSTAT)

    # TIMEOUT set at the same edge as a clearing write: stays set
    cp = mk(div=1, poll=1, bit=0, pol=1, maxpoll=1, opcode=0x05, inten=4, csh=1)

    async def ht(tb, m, F):
        fr = build_frame(F, cp)
        await wr_at(tb, fr['R'], A_INTSTAT, 4)
    m, _ = await run_cmd(tb, cp, hook=ht, steer=[0xFE], watch=A_INTSTAT)
    assert m['timeout'] is not None
    fin(tb)


@cocotb.test()
async def test_read_backpressure(dut):
    tb = await setup(dut, 88)
    c = mk(div=2, css=1, csh=1, length=11, late=1, opcode=0x03, inten=1)

    def acts(fr):
        e7 = fr['ends'][7]
        x1 = e7 + 7
        x2 = fr['ends'][8] + 6
        x3 = fr['ends'][9]
        return ([(x1, 'r', A_RXDATA, 0), (x2, 'r', A_RXDATA, 0), (x3, 'r', A_RXDATA, 0)], [],
                [(x1, -1), (x2, -1), (x3, -1)])
    m, fr, res, rxb = await run_scn(tb, c, [], [], {8: 3, 9: 2}, acts)
    assert res == rxb[0:3], "popped %s expected %s" % (res, rxb[0:3])
    await post(tb, m, rxb[3:])

    # same in mode 3 / LATE = 0 with pops well inside the pause
    c = mk(div=1, css=0, csh=0, mode=1, length=10, late=0, opcode=0x0B, dummy=8, amode=1,
           addr=0x102030, inten=1)

    def acts1(fr):
        x1 = fr['ends'][7] + 13
        x2 = fr['ends'][8] + 2
        return ([(x1, 'r', A_RXDATA, 0), (x2, 'r', A_RXDATA, 0)], [], [(x1, -1), (x2, -1)])
    m, fr, res, rxb = await run_scn(tb, c, [], [], {8: 7, 9: 1}, acts1)
    assert res == rxb[0:2]
    await post(tb, m, rxb[2:])

    # RXCLR at the decision edge: flush overrides the write, no pause
    c = mk(div=1, css=0, csh=0, length=10, opcode=0x03, inten=1)

    def acts2(fr):
        e7 = fr['ends'][7]
        return ([(e7, 'w', A_CTRL, ctrlw(c) | 0x200)], [], [(e7, 0)])
    m, fr, res, rxb = await run_scn(tb, c, [], [], None, acts2)
    await post(tb, m, rxb[8:])

    # RXCLR during a pause resumes the frame
    c = mk(div=2, css=0, csh=0, length=9, opcode=0x03, inten=1)

    def acts3(fr):
        x = fr['ends'][7] + 4
        return ([(x, 'w', A_CTRL, ctrlw(c) | 0x200)], [], [(x, 0)])
    m, fr, res, rxb = await run_scn(tb, c, [], [], {8: 2}, acts3)
    await post(tb, m, rxb[8:])

    # RXDATA read while empty at the edge a byte is written: RXUNF, byte stays
    c = mk(div=1, length=1, opcode=0x03, inten=1)

    def acts4(fr):
        return ([(fr['ends'][0], 'r', A_RXDATA, 0)], [], [])
    m, fr, res, rxb = await run_scn(tb, c, [], [], None, acts4)
    assert res == [0]
    await post(tb, m, rxb, errs=2)

    # pop and push at the same edge in the middle of the FIFO
    c = mk(div=0, length=4, opcode=0x03, inten=1)

    def acts5(fr):
        x = fr['ends'][2]
        return ([(x, 'r', A_RXDATA, 0)], [], [(x, -1)])
    m, fr, res, rxb = await run_scn(tb, c, [], [], None, acts5)
    assert res == rxb[0:1]
    await post(tb, m, rxb[1:])
    fin(tb)


@cocotb.test()
async def test_write_backpressure(dut):
    tb = await setup(dut, 99)
    r = tb.rng
    b = [r.getrandbits(8) for _ in range(4)]
    b[0] |= 1
    c = mk(div=2, css=0, csh=2, mode=1, amode=1, addr=r.getrandbits(32), dummy=3, dir=1,
           length=4, opcode=0x02, inten=1)

    def acts(fr):
        x1 = fr['ends'][0] + 6
        x2 = fr['ends'][1] + 4
        x3 = fr['ends'][2]
        return ([(x1, 'w', A_TXDATA, b[1]), (x2, 'w', A_TXDATA, b[2]), (x3, 'w', A_TXDATA, b[3])],
                [(x1, 1), (x2, 1), (x3, 1)], [])
    m, fr, res, rxb = await run_scn(tb, c, b[0:1], b, {1: 3, 2: 2, 3: 1}, acts)
    await post(tb, m, [])

    # pause before the very first data byte (TX empty at start), mode 0
    b = [0xC3, 0x5A]
    c = mk(div=1, css=1, csh=0, mode=0, amode=0, dummy=0, dir=1, length=2, opcode=0x81, inten=1)

    def acts1(fr):
        p0 = fr['starts'][0] - 4 * fr['T']
        print("AUDIT F=%d p0=%d starts=%s x1=%d" % (fr['F'], p0, fr['starts'], p0 + 7))
        tb.dbg = True
        x1 = p0 + 7
        return ([(x1, 'w', A_TXDATA, b[0]), (x1 + 2, 'w', A_TXDATA, b[1])],
                [(x1, 1), (x1 + 2, 1)], [])
    m, fr, res, rxb = await run_scn(tb, c, [], b, {0: 4}, acts1)  # AUDIT FIX: write at p0+7 is seen at tick p0+8 (T=2)
    await post(tb, m, [])

    # push and take at the same edge, FIFO neither full nor empty
    b = [0x12, 0xE7, 0x3C]
    c = mk(div=1, dir=1, length=3, opcode=0x02, inten=1)

    def acts2(fr):
        s = fr['starts'][0]
        return ([(s, 'w', A_TXDATA, b[2])], [(s, 1)], [])
    m, fr, res, rxb = await run_scn(tb, c, b[0:2], b, None, acts2)
    await post(tb, m, [])

    # TXDATA write while full at the edge the controller takes a byte: TXOVF, byte lost
    p = [r.getrandbits(8) for _ in range(8)]
    c = mk(div=1, dir=1, length=1, opcode=0x02, inten=1)

    def acts3(fr):
        return ([(fr['starts'][0], 'w', A_TXDATA, 0x5D)], [], [])
    m, fr, res, rxb = await run_scn(tb, c, p, p, None, acts3)
    await post(tb, m, [], tx_left=7, errs=1)
    c = mk(div=0, dir=1, length=7, opcode=0x02, inten=1)
    await run_cmd(tb, c, txb=p[1:], push=False)

    # TXCLR at the edge the controller takes a byte: the byte is still sent
    b = [0xB7, 0x01, 0x02]
    c = mk(div=1, dir=1, length=1, opcode=0x02, inten=1)

    def acts4(fr):
        s = fr['starts'][0]
        return ([(s, 'w', A_CTRL, ctrlw(c) | 0x100)], [(s, 0)], [])
    m, fr, res, rxb = await run_scn(tb, c, b, b, None, acts4)
    await post(tb, m, [])

    # TXCLR during a write pause keeps the frame paused; a later byte resumes it
    b = [0x6E, 0x91]
    c = mk(div=1, dir=1, length=2, opcode=0x02, inten=1)

    def acts5(fr):
        e0 = fr['ends'][0]
        return ([(e0 + 1, 'w', A_TXDATA, 0x33), (e0 + 3, 'w', A_CTRL, ctrlw(c) | 0x100),
                 (e0 + 9, 'w', A_TXDATA, b[1])],
                [(e0 + 1, 1), (e0 + 3, 0), (e0 + 9, 1)], [])
    # ticks at e0+2 would start the byte with 0x33 -> avoid: flush must come first
    # so use a variant where the flush happens before any tick sees the byte
    def acts5b(fr):
        e0 = fr['ends'][0]
        return ([(e0 + 4, 'w', A_CTRL, ctrlw(c) | 0x100), (e0 + 9, 'w', A_TXDATA, b[1])],
                [(e0 + 4, 0), (e0 + 9, 1)], [])
    m, fr, res, rxb = await run_scn(tb, c, b[0:1], b, {1: 5}, acts5b)
    await post(tb, m, [])
    fin(tb)


@cocotb.test()
async def test_abort(dut):
    tb = await setup(dut, 111)
    # abort inside cells at a non-tick edge, read command, TX bytes flushed
    c = mk(div=2, css=0, csh=1, csd=9, mode=1, length=3, inten=2, opcode=0x03)
    await abort_case(tb, c, lambda fr: fr['ends'][0] + 10, txb=[0x11, 0x22])
    # minimum deselect applies after an aborted frame
    m, rxb = await run_cmd(tb, c, prog=False)
    # ABORTED set at the same edge as a clearing write stays set
    await abort_case(tb, c, lambda fr: fr['ends'][0] + 10, clr_at_end=True)
    # abort at a cell-start edge of a write command: mosi keeps its value
    c = mk(div=1, css=0, csh=0, mode=1, dir=1, length=2, opcode=0xA5, inten=7)
    await abort_case(tb, c, lambda fr: fr['F'] + 6, txb=[0xFF, 0x00])
    c = mk(div=1, css=0, csh=2, mode=0, dir=1, length=2, opcode=0xA5, inten=7)
    await abort_case(tb, c, lambda fr: fr['starts'][0] + 4, txb=[0x80, 0x55])
    # abort at the edge that would start a data byte (no TX take happens)
    await abort_case(tb, c, lambda fr: fr['starts'][0], txb=[0x80, 0x55])
    # abort at the byte-end edge: no DCOUNT increment
    c = mk(div=1, css=1, csh=1, length=1, late=1, opcode=0x03, inten=2)
    await abort_case(tb, c, lambda fr: fr['ends'][0])
    c = mk(div=1, css=1, csh=1, length=2, late=0, opcode=0x03, inten=2)
    await abort_case(tb, c, lambda fr: fr['ends'][0])
    await abort_case(tb, c, lambda fr: fr['ends'][0] + 1)
    # abort during a write pause; also checks LEN upper bits
    for ln in (0x100, 0x1000, 0x8000):
        c = mk(div=2, csh=1, dir=1, length=ln, mode=(ln >> 12) & 1, opcode=0x02, inten=2)
        await abort_case(tb, c, lambda fr: fr['starts'][0] - 500 * 3 + 4, pauses={0: 500},
                         maxbytes=1)
        assert (await rdq(tb, A_LEN)) == ln
    # abort during a read pause (RX full)
    c = mk(div=1, csh=1, length=12, opcode=0x03, inten=2)
    await abort_case(tb, c, lambda fr: fr['ends'][7] + 5, pauses={8: 300}, maxbytes=9)
    # abort during hold: hold continues, command ends with ABORTED, no DONE
    c = mk(div=2, csh=3, length=1, opcode=0x03, inten=7)
    await abort_case(tb, c, lambda fr: fr['ends'][0] + 4)
    # abort exactly at the edge cs rises
    c = mk(div=1, csh=1, length=1, opcode=0x03, inten=7)
    await abort_case(tb, c, lambda fr: fr['R'])
    c = mk(div=0, csh=0, length=0, dir=1, opcode=0x06, inten=7)
    await abort_case(tb, c, lambda fr: fr['R'])
    # abort during setup
    c = mk(div=1, css=3, csh=1, length=1, mode=1, opcode=0xFF, inten=2)
    await abort_case(tb, c, lambda fr: fr['F'] + 3)
    # polling command aborted in its cells / in its hold: no further read
    tb.fn = lambda k: 0
    c = mk(div=1, csh=1, poll=1, bit=0, pol=1, maxpoll=0, interval=3, opcode=0x05, inten=7)
    await abort_case(tb, c, lambda fr: fr['starts'][0] + 5, tail=30)
    c = mk(div=1, csh=2, poll=1, bit=0, pol=1, maxpoll=0, interval=3, opcode=0x05, inten=7)
    await abort_case(tb, c, lambda fr: fr['ends'][0] + 1, tail=30)
    c = mk(div=1, csh=2, poll=1, bit=0, pol=0, maxpoll=0, interval=3, opcode=0x05, inten=7)
    await abort_case(tb, c, lambda fr: fr['ends'][0] + 2, tail=30)
    tb.fn = None

    # abort while waiting for the first frame (deselect time running)
    c = mk(div=1, csd=15, length=0, inten=2, opcode=0x04)
    for at_f in (False, True):
        await run_cmd(tb, c)
        R = tb.Rprev
        L, F, m = await go(tb, c)
        assert F == R + 32
        X = F if at_f else R + 25
        await wr_at(tb, X, A_CTRL, ctrlw(c) | 0x400)
        m['aborted'] = X
        m['end'] = X
        await goto(tb, R + 70)
        verify(tb, m, L, R + 68)
        tb.watch = None
        assert (await rdq(tb, A_ERRSRC)) == 0x10
        assert (await rdq(tb, A_INTSTAT)) == 2
        assert (await rdq(tb, A_STATUS)) == 0x28
        await wr(tb, A_ERRSRC, 0x10)
    # the command after a waiting-abort works normally
    await run_cmd(tb, c)

    # abort while a polling command waits between reads
    for interval, dx in ((20, 20), (0xC000, 400), (0x4000, 300)):
        tb.fn = lambda k: 0
        c = mk(div=0, poll=1, bit=1, pol=1, maxpoll=0, interval=interval, opcode=0x05, inten=2)
        await program(tb, c)
        L, F, m = await go(tb, c)
        fr = build_frame(F, c)
        X = fr['R'] + dx
        await wr_at(tb, X, A_CTRL, ctrlw(c) | 0x400)
        m['exp'] = fr['exp']
        m['dc'] = list(fr['ends'])
        m['poll_ev'] = [(fr['ends'][0], 0)]
        m['aborted'] = X
        m['end'] = X
        tb.Rprev = fr['R']
        tb.Dprev = fr['D']
        await goto(tb, X + 62)
        verify(tb, m, L, X + 60)
        tb.last = 0
        tb.fn = None
        tb.watch = None
        assert (await rdq(tb, A_ERRSRC)) == 0x10
        assert (await rdq(tb, A_INTSTAT)) == 2
        assert (await rdq(tb, A_POLLSTAT)) == 0x0100
        assert (await rdq(tb, A_STATUS)) == (0x28 | (1 << 16))
        await wr(tb, A_ERRSRC, 0x10)
    c = mk(div=0, length=3, opcode=0x03, inten=1)
    await run_cmd(tb, c)
    fin(tb)


@cocotb.test()
async def test_div255(dut):
    tb = await setup(dut, 122)
    c = mk(div=255, mode=1, css=0, csh=0, opcode=0x80, length=1, inten=2)
    await abort_case(tb, c, lambda fr: fr['F'] + 520)
    c = mk(div=0x80, mode=0, css=0, csh=0, opcode=0x80, length=1, inten=2)
    await abort_case(tb, c, lambda fr: fr['F'] + 129 + 5)
    c = mk(div=0, length=2, opcode=0x03, inten=1)
    await run_cmd(tb, c)
    fin(tb)


@cocotb.test()
async def test_poll_directed(dut):
    tb = await setup(dut, 133)
    r = tb.rng
    n = 0
    for bit in range(8):
        for pol in (0, 1):
            if pol:
                steer = [0xFF ^ (1 << bit), 1 << bit]
            else:
                steer = [1 << bit, 0xFF ^ (1 << bit)]
            c = mk(poll=1, bit=bit, pol=pol, maxpoll=2 + (n & 1), interval=r.choice([0, 3, 9]),
                   div=r.choice([0, 1]), amode=r.choice([0, 1, 2]), addr=r.getrandbits(32),
                   dummy=r.choice([0, 1, 3]), late=r.getrandbits(1), mode=r.getrandbits(1),
                   css=r.randint(0, 2), csh=r.randint(0, 2), csd=r.randint(0, 3), inten=7,
                   dir=r.getrandbits(1), length=r.randint(0, 9), opcode=0x05 + n)
            watch = (A_POLLSTAT, A_STATUS, A_INTSTAT)[n % 3]
            m, _ = await run_cmd(tb, c, steer=steer, watch=watch)
            assert m['done'] is not None and len(m['dc']) == 2
            n += 1
    # timeouts
    for maxpoll in (1, 2, 3, 5):
        c = mk(poll=1, bit=5, pol=1, maxpoll=maxpoll, interval=4 * maxpoll, div=1, inten=4,
               opcode=0x35, csd=maxpoll)
        m, _ = await run_cmd(tb, c, steer=[0xDF] * maxpoll, watch=A_POLLSTAT)
        assert m['timeout'] is not None and len(m['dc']) == maxpoll
    # match on the last allowed read: DONE, not TIMEOUT
    c = mk(poll=1, bit=6, pol=0, maxpoll=3, interval=2, div=0, inten=7, opcode=0x70)
    m, _ = await run_cmd(tb, c, steer=[0x40, 0xFF, 0xBF], watch=A_INTSTAT)
    assert m['done'] is not None and m['timeout'] is None
    # LAST survives a non-polling command, COUNT is cleared
    cr = mk(length=1, div=0, opcode=0x03)
    await run_cmd(tb, cr, watch=A_POLLSTAT)
    assert (await rdq(tb, A_POLLSTAT)) == 0xBF
    # polling ignores DIR / LEN and the FIFOs
    c = mk(poll=1, bit=0, pol=1, maxpoll=2, interval=5, div=1, inten=5, opcode=0x05, dir=1,
           length=5, amode=1, addr=0x800001)
    m, _ = await run_cmd(tb, c, steer=[0xFE, 0xFE], txb=[0xFF, 0xFF])
    await wr(tb, A_CTRL, ctrlw(c) | 0x100)
    c = mk(poll=1, bit=0, pol=1, maxpoll=0, interval=0, div=0, inten=5, opcode=0x05, dir=1,
           length=0)
    m, _ = await run_cmd(tb, c, steer=[0xFE, 0xFE, 0xFE, 0xFE, 0x01])
    assert m['done'] is not None and len(m['dc']) == 5
    # each status read captures the frame configuration again
    c0 = mk(poll=1, bit=2, pol=1, maxpoll=3, interval=7, div=1, css=1, csh=1, csd=1, inten=4,
            opcode=0x05, late=0)
    c1 = dict(c0)
    c1.update(div=0, css=2, csh=0, csd=11, late=1)

    async def h(tb, m, F):
        await goto(tb, F + 1)
        await wr(tb, A_CLKDIV, 0)
        await wr(tb, A_CSTIME, cstw(c1))
        await wr(tb, A_CTRL, ctrlw(c1))
    m, _ = await run_cmd(tb, c0, steer=[0xFB, 0xFB, 0xFB], cfgs=[c0, c1], hook=h)
    assert m['timeout'] is not None
    # long intervals
    for interval in (0x0105, 0x1003):
        c = mk(poll=1, bit=7, pol=1, maxpoll=2, interval=interval, div=0, inten=4, opcode=0x05,
               csd=3)
        m, _ = await run_cmd(tb, c, steer=[0x7F, 0x7F], watch=A_STATUS)
        assert m['timeout'] is not None
    fin(tb)


@cocotb.test()
async def test_poll_count_wrap(dut):
    tb = await setup(dut, 144)
    c = mk(poll=1, bit=3, pol=1, maxpoll=0, interval=1, div=0, inten=5, opcode=0x05)
    m, _ = await run_cmd(tb, c, steer=[0xF7] * 257 + [0x08], watch=A_POLLSTAT, do_post=False)
    tb.watch = None
    assert m['done'] is not None and len(m['dc']) == 258
    assert (await rdq(tb, A_POLLSTAT)) == 0x0208
    assert (await rdq(tb, A_STATUS)) == (0x28 | (258 << 16))
    assert (await rdq(tb, A_INTSTAT)) == 1
    await wr(tb, A_INTSTAT, 1)
    # MAXPOLL = 255 is reachable only before the wrap; use a small check of MAXPOLL upper bits
    c = mk(poll=1, bit=3, pol=1, maxpoll=0x82, interval=0, div=0, inten=5, opcode=0x05)
    m, _ = await run_cmd(tb, c, steer=[0xF7] * 0x82, watch=A_STATUS)
    assert m['timeout'] is not None and len(m['dc']) == 0x82
    fin(tb)


@cocotb.test()
async def test_async_reset(dut):
    tb = await setup(dut, 155)
    d = dut
    await wr(tb, A_CTRL, 0)
    await wr(tb, A_INTEN, 2)
    await wr(tb, A_CMD, GO | 0x9F)
    c = mk(mode=1, div=1, css=2, csh=3, csd=5, opcode=0xFF, amode=2, addr=0xFFFFFFFF, dir=0,
           length=4, inten=2, bit=3, pol=1, maxpoll=7, interval=9)
    await program(tb, c)
    await push_tx(tb, [0xAA, 0xBB])
    L, F, m = await go(tb, c)
    tb.watch = None
    await goto(tb, F + 6 + 12 + 1)
    assert int(d.cs_n_o.value) == 0
    assert int(d.mosi_o.value) == 1
    assert int(d.IRQ.value) == 1
    await Timer(2, "ns")
    d.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(d.cs_n_o.value) == 1, "cs_n_o not reset asynchronously"
    assert int(d.sck_o.value) == 0, "sck_o not reset asynchronously"
    assert int(d.mosi_o.value) == 0, "mosi_o not reset asynchronously"
    assert int(d.IRQ.value) == 0, "IRQ not reset asynchronously"
    assert int(d.PREADY.value) == 1
    v = await peek(tb, A_STATUS)
    assert v == 0x28, "STATUS not reset asynchronously: %x" % v
    for a, v in RESET_VALS:
        r = await rdq(tb, a)
        assert r == v, "in reset: reg %x = %x expected %x" % (a, r, v)
    await wr(tb, A_CLKDIV, 0x55)
    await wr(tb, A_TXDATA, 0x12)
    await wr(tb, A_CTRL, 7)
    await wr(tb, A_CMD, GO | 0x9F)
    await wr(tb, A_INTEN, 7)
    for a, v in RESET_VALS:
        r = await rdq(tb, a)
        assert r == v, "held in reset: reg %x = %x expected %x" % (a, r, v)
    assert int(d.cs_n_o.value) == 1 and int(d.sck_o.value) == 0 and int(d.mosi_o.value) == 0
    assert int(d.IRQ.value) == 0
    await FallingEdge(d.PCLK)
    d.PRESETn.value = 1
    for _ in range(3):
        await FallingEdge(d.PCLK)
        assert int(d.cs_n_o.value) == 1 and int(d.sck_o.value) == 0 and int(d.mosi_o.value) == 0
        assert int(d.IRQ.value) == 0
    for a, v in RESET_VALS:
        r = await rdq(tb, a)
        assert r == v, "after reset: reg %x = %x expected %x" % (a, r, v)
    tb.Rprev = None
    tb.Dprev = 0
    tb.last = 0
    # default CLKDIV / CSTIME (DIV = 4, CSS = 1, CSH = 1, CSD = 3) are really used
    cd = mk(div=4, css=1, csh=1, csd=3, length=1, opcode=0x9F, inten=0)
    await wr(tb, A_CTRL, 1)
    await wr(tb, A_LEN, 1)
    L, F, m = await go(tb, cd)
    fr = build_frame(F, cd)
    await goto(tb, fr['R'] + 6)
    m['exp'] = fr['exp']
    m['dc'] = list(fr['ends'])
    m['rx_ev'] = [(e, 1) for e in fr['ends']]
    m['done'] = fr['R']
    m['end'] = fr['R']
    tb.Rprev = fr['R']
    tb.Dprev = fr['D']
    verify(tb, m, L, fr['R'] + 5)
    rxb = [rxbyte(tb, se) for se in fr['samp']]
    await post(tb, m, rxb)
    # second start right away: default CSD gives D = 20
    L, F, m = await go(tb, cd)
    fr = build_frame(F, cd)
    await goto(tb, fr['R'] + 6)
    m['exp'] = fr['exp']
    m['dc'] = list(fr['ends'])
    m['rx_ev'] = [(e, 1) for e in fr['ends']]
    m['done'] = fr['R']
    m['end'] = fr['R']
    tb.Rprev = fr['R']
    tb.Dprev = fr['D']
    verify(tb, m, L, fr['R'] + 5)
    rxb = [rxbyte(tb, se) for se in fr['samp']]
    await post(tb, m, rxb)
    c = mk(div=1, length=3, dir=1, opcode=0x02, amode=1, addr=0x123456, inten=1)
    await run_cmd(tb, c)
    c = mk(div=0, length=3, dir=0, opcode=0x03, amode=2, addr=0x89ABCDEF, inten=1, mode=1)
    await run_cmd(tb, c)
    fin(tb)
