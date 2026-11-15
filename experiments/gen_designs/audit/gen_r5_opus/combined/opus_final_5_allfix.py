from random import Random
from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from cocotb.utils import get_sim_time

CLK_NS = 10
HALF = 4  # bclk half period in PCLK cycles
PRE = 16

(CTRL, CMD, FMT, FRAME, SLOTEN, MUTE, WMARK, STATUS, LEVEL, TXDATA, RXDATA,
 RIS, IE, MIS, ID) = range(0, 0x3C, 4)
ID_VAL = 0x49325331
FMT_MASK = 0x1F1F077F


def now():
    return int(round(get_sim_time("ns")))


async def start(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.bclk_i.value = 0
    dut.fs_i.value = 0
    dut.sd_i.value = 0
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1


async def apb_write(dut, addr, data):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 1
    dut.PADDR.value, dut.PWDATA.value = addr, data
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await RisingEdge(dut.PCLK)
    t = now()
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 0, 0, 0
    return t


async def apb_read(dut, addr):
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value, dut.PWRITE.value = 1, 0, 0
    dut.PADDR.value = addr
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 1
    await ReadOnly()
    value = int(dut.PRDATA.value)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PSEL.value, dut.PENABLE.value = 0, 0
    return value


async def watch(dut, addrs, ncyc):
    rec = []
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    for i in range(ncyc):
        if i:
            await FallingEdge(dut.PCLK)
        t = now()
        sig = (int(dut.sd_oe.value), int(dut.sd_o.value), int(dut.IRQ.value))
        vals = []
        for a in addrs:
            dut.PADDR.value = a
            await Timer(1, "ns")
            vals.append(int(dut.PRDATA.value))
        rec.append((t, vals, sig))
    dut.PSEL.value = 0
    return rec


class Master:
    def __init__(self, dut):
        self.dut = dut
        self.oe = []
        self.o = []
        self.rt = []
        self.n = 0
        self.done = False
        self.tfall = 0

    async def play(self, fs, sd, a=0, b=None):
        dut = self.dut
        if b is None:
            b = len(fs)
        self.done = False
        await FallingEdge(dut.PCLK)
        for n in range(a, b):
            dut.fs_i.value = fs[n]
            dut.sd_i.value = sd[n]
            await Timer(HALF * CLK_NS, "ns")
            self.oe.append(int(dut.sd_oe.value))
            self.o.append(int(dut.sd_o.value))
            dut.bclk_i.value = 1
            self.rt.append(now())
            await Timer(HALF * CLK_NS, "ns")
            dut.bclk_i.value = 0
            self.n = n + 1
        self.tfall = now()
        self.done = True


def mkcfg(**kw):
    c = dict(tdm=0, dly=1, fspol=0, fslvl=0, lsbf=0, sext=0, mskz=0, nslot=1,
             slotw=15, dataw=15, flen=31, txm=3, rxm=3, mute=0, h=16, lvl=0)
    c.update(kw)
    return c


def fmt_word(c):
    return (c['tdm'] | (c['dly'] << 1) | (c['fspol'] << 2) | (c['fslvl'] << 3)
            | (c['lsbf'] << 4) | (c['sext'] << 5) | (c['mskz'] << 6)
            | (c['nslot'] << 8) | (c['slotw'] << 16) | (c['dataw'] << 24))


def derive(c):
    L = max(c['flen'], 7) + 1
    if c['tdm']:
        N = c['nslot'] + 1
        W = c['slotw'] + 1
        DW = min(c['dataw'], c['slotw']) + 1
        lay = []
        for s in range(N):
            st = s * W
            if st >= L:
                break
            lay.append((s, st, min(W, L - st)))
        msbf = not c['lsbf']
    else:
        DW = c['dataw'] + 1
        h = c['h']
        lay = [(0, 0, h), (1, h, L - h)]
        msbf = True
    return L, lay, DW, msbf


def gen_stream(c, nframes, rng, pre=PRE):
    L, lay, DW, msbf = derive(c)
    if c['tdm']:
        act = 0 if c['fspol'] else 1
    else:
        act = 0
    ina = 1 - act
    fs = [ina] * pre
    for m in range(nframes * L):
        k = m % L
        if c['tdm']:
            sb = L - 1 if c['dly'] else 0
            if c['fslvl']:
                ln = c['lvl'] if c['lvl'] else L // 2
                a = m >= sb and ((m - sb) % L) < ln
            else:
                a = (k == sb)
        else:
            a = m >= L - 1 and ((m - (L - 1)) % L) < c['h']
        fs.append(act if a else ina)
    sd = [rng.getrandbits(1) for _ in range(len(fs))]
    return fs, sd


def model(c, nbits, sd, pre, txwords, mask_fn=None, events=(), rx_inf=False, rx_init=0):
    L, lay, DW, msbf = derive(c)
    last = nbits - 1
    if mask_fn is None:
        def mask_fn(f):
            return (c['txm'], c['rxm'])
    ops = []
    f = 2
    while pre + f * L - 1 <= last:
        txm, rxm = mask_fn(f)
        for (s, st, ln) in lay:
            nl = pre + f * L + st - 1
            if nl <= last and (txm >> s) & 1:
                ops.append((nl, 1, ('load', f, s)))
            nc = pre + f * L + st + ln - 1
            if nc <= last and (rxm >> s) & 1:
                w = 0
                for j in range(min(DW, ln)):
                    b = sd[pre + f * L + st + j]
                    pos = (DW - 1 - j) if msbf else j
                    w |= b << pos
                if c['sext'] and DW < 32 and (w >> (DW - 1)) & 1:
                    w |= (0xFFFFFFFF << DW) & 0xFFFFFFFF
                ops.append((nc, 1, ('commit', f, s, w)))
        f += 1
    for e in events:
        ops.append((e[0], 0, tuple(e[1:])))
    ops.sort(key=lambda o: (o[0], o[1]))
    r = dict(uract=0, urslot=0, oract=0, orslot=0, txur=0, rxor=0, pops=0)
    txq = deque(txwords)
    rxcnt = rx_init
    rx_list = []
    rx_all = []
    words = {}
    mute = c['mute']
    for n, _, op in ops:
        kind = op[0]
        if kind == 'txadd':
            txq.extend(op[1])
        elif kind == 'rxflush':
            rxcnt = 0
            rx_list = []
        elif kind == 'clear':
            r['uract'] = 0
            r['oract'] = 0
        elif kind == 'load':
            f, s = op[1], op[2]
            if r['uract'] and s != r['urslot']:
                w = mute
            elif txq:
                w = txq.popleft()
                r['uract'] = 0
                r['pops'] += 1
            else:
                w = mute
                if not r['uract']:
                    r['uract'] = 1
                    r['urslot'] = s
                    r['txur'] = 1
            words[(f, s)] = w
        elif kind == 'commit':
            f, s, w = op[1], op[2], op[3]
            if r['oract'] and s != r['orslot']:
                pass
            elif rx_inf or rxcnt < 8:
                rxcnt += 1
                rx_list.append(w)
                rx_all.append((n, w))
                r['oract'] = 0
            else:
                if not r['oract']:
                    r['oract'] = 1
                    r['orslot'] = s
                    r['rxor'] = 1
    oe = [0] * nbits
    o = [0] * nbits
    for n in range(nbits):
        m = n - pre
        if m < 2 * L:
            continue
        f, k = divmod(m, L)
        txm, _ = mask_fn(f)
        slot = None
        for (s, st, ln) in lay:
            if st <= k < st + ln:
                slot = (s, st)
        if slot is None:
            oe[n] = c['mskz']
            continue
        s, st = slot
        if not (txm >> s) & 1:
            oe[n] = c['mskz']
            continue
        j = k - st
        oe[n] = 1
        if j < DW:
            w = words[(f, s)]
            o[n] = (w >> ((DW - 1 - j) if msbf else j)) & 1
    r['oe'] = oe
    r['o'] = o
    r['rx'] = rx_list
    r['rx_all'] = rx_all
    return r


def check_bits(M, res, a=0, b=None):
    if b is None:
        b = len(M.oe)
    for n in range(a, b):
        if M.oe[n] != res['oe'][n] or M.o[n] != res['o'][n]:
            assert False, ("bit " + str(n) + ": got oe/o " + str(M.oe[n]) + "/" + str(M.o[n])
                           + " expected " + str(res['oe'][n]) + "/" + str(res['o'][n]))


async def check_end(dut, res, txlvl, rx_list, wm=(4, 4), fsacq=1, extra=0):
    st = await apb_read(dut, STATUS)
    exp = 7 | (res['uract'] << 4) | (res['urslot'] << 5) | (res['oract'] << 8) | (res['orslot'] << 9)
    assert st == exp, "STATUS " + hex(st) + " exp " + hex(exp)
    lv = await apb_read(dut, LEVEL)
    n = len(rx_list)
    assert lv == (txlvl | (n << 8)), "LEVEL " + hex(lv) + " exp tx " + str(txlvl) + " rx " + str(n)
    ris = await apb_read(dut, RIS)
    er = (int(txlvl <= wm[0]) | (int(n >= wm[1]) << 1) | (res['txur'] << 2)
          | (res['rxor'] << 3) | (fsacq << 7) | extra)  # AUDIT FIX: extra sticky bits
    assert ris == er, "RIS " + hex(ris) + " exp " + hex(er)
    for i in range(n):
        got = await apb_read(dut, RXDATA)
        assert got == rx_list[i], "RX word " + str(i) + " " + hex(got) + " exp " + hex(rx_list[i])
    got = await apb_read(dut, RXDATA)
    assert got == 0
    lv = await apb_read(dut, LEVEL)
    assert lv == txlvl


async def configure(dut, c):
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, FMT, fmt_word(c))
    await apb_write(dut, FRAME, c['flen'])
    await apb_write(dut, SLOTEN, (c['rxm'] << 8) | c['txm'])
    await apb_write(dut, MUTE, c['mute'])


async def run_cfg(dut, c, nframes, seed, reset_check=False):
    await start(dut)
    rng = Random(seed)
    await configure(dut, c)
    assert await apb_read(dut, FMT) == fmt_word(c)
    words = [rng.getrandbits(32) for _ in range(8)]
    for w in words:
        await apb_write(dut, TXDATA, w)
    await apb_write(dut, CTRL, 1)
    fs, sd = gen_stream(c, nframes, rng)
    M = Master(dut)
    await M.play(fs, sd)
    await ClockCycles(dut.PCLK, 10)
    res = model(c, len(fs), sd, PRE, words)
    check_bits(M, res)
    await check_end(dut, res, 8 - res['pops'], res['rx'])
    if reset_check:
        assert int(dut.sd_oe.value) == 1
        assert int(dut.sd_o.value) == 1
        await FallingEdge(dut.PCLK)
        dut.PRESETn.value = 0
        await Timer(1, "ns")
        assert int(dut.sd_oe.value) == 0
        assert int(dut.sd_o.value) == 0
        assert int(dut.IRQ.value) == 0
        await ClockCycles(dut.PCLK, 2)
        await FallingEdge(dut.PCLK)
        dut.PRESETn.value = 1
        assert await apb_read(dut, STATUS) == 0
        assert await apb_read(dut, LEVEL) == 0
        assert await apb_read(dut, RIS) == 1
        assert int(dut.sd_oe.value) == 0


@cocotb.test()
async def test_reset_values(dut):
    await start(dut)
    await Timer(1, "ns")
    assert int(dut.PREADY.value) == 1
    assert int(dut.IRQ.value) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.sd_oe.value) == 0
    assert int(dut.PRDATA.value) == 0
    exp = [(STATUS, 0), (RIS, 1), (MIS, 0), (CTRL, 0x2000), (CMD, 0), (FMT, 0x0F0F0102),
           (FRAME, 0x1F), (SLOTEN, 0x0303), (MUTE, 0), (WMARK, 0x0404), (LEVEL, 0),
           (TXDATA, 0), (RXDATA, 0), (IE, 0), (ID, ID_VAL), (0x3C, 0)]
    for a, v in exp:
        got = await apb_read(dut, a)
        assert got == v, "reg " + hex(a) + " got " + hex(got)
    assert int(dut.PREADY.value) == 1


@cocotb.test()
async def test_registers(dut):
    await start(dut)
    await apb_write(dut, CTRL, 0)
    assert await apb_read(dut, CTRL) == 0
    await apb_write(dut, CTRL, 0xFFFFFFFF)
    assert await apb_read(dut, CTRL) == 0xFF03
    await apb_write(dut, CTRL, 0x5A02)
    assert await apb_read(dut, CTRL) == 0x5A02
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, FMT, 0xFFFFFFFF)
    assert await apb_read(dut, FMT) == FMT_MASK
    await apb_write(dut, FMT, 0x12345678)
    assert await apb_read(dut, FMT) == (0x12345678 & FMT_MASK)
    await apb_write(dut, FRAME, 0xFFFFFF5A)
    assert await apb_read(dut, FRAME) == 0x5A
    await apb_write(dut, MUTE, 0xDEADBEEF)
    assert await apb_read(dut, MUTE) == 0xDEADBEEF
    await apb_write(dut, WMARK, 0xFFFFFFFF)
    assert await apb_read(dut, WMARK) == 0xF0F
    await apb_write(dut, IE, 0xFFFFFFFF)
    assert await apb_read(dut, IE) == 0x3FF
    assert await apb_read(dut, RIS) == 1
    assert await apb_read(dut, MIS) == 1
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, IE, 0)
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, SLOTEN, 0xABCD1234)
    assert await apb_read(dut, SLOTEN) == 0x1234
    assert await apb_read(dut, STATUS) == 0x1000
    await apb_write(dut, SLOTEN, 0x5555)
    assert await apb_read(dut, SLOTEN) == 0x1234
    await apb_write(dut, ID, 0)
    assert await apb_read(dut, ID) == ID_VAL
    await apb_write(dut, STATUS, 0xFFFFFFFF)
    assert await apb_read(dut, STATUS) == 0x1000
    await apb_write(dut, LEVEL, 0xFFF)
    assert await apb_read(dut, LEVEL) == 0
    await apb_write(dut, MIS, 0x3FF)
    assert await apb_read(dut, MIS) == 0
    await apb_write(dut, RXDATA, 0x1234)
    assert await apb_read(dut, LEVEL) == 0
    assert await apb_read(dut, RXDATA) == 0
    await apb_write(dut, 0x3C, 0xFFFFFFFF)
    for a in (0x3C, 0x40, 0x100, 0xFFC):
        assert await apb_read(dut, a) == 0
    assert await apb_read(dut, FRAME) == 0x5A
    await apb_write(dut, 0x7000000E, 0x77)
    assert await apb_read(dut, FRAME) == 0x77
    assert await apb_read(dut, 0xFFFFF03B) == ID_VAL
    assert await apb_read(dut, 0x00001000) == 0
    await apb_write(dut, 0x00001001, 0x0002)
    assert await apb_read(dut, CTRL) == 0x0002
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, TXDATA, 0xCAFEBABE)
    assert await apb_read(dut, TXDATA) == 0
    assert await apb_read(dut, LEVEL) == 1
    assert await apb_read(dut, CMD) == 0
    # EN protection
    await apb_write(dut, CTRL, 1)
    fmt_before = await apb_read(dut, FMT)
    await apb_write(dut, FMT, 0)
    assert await apb_read(dut, FMT) == fmt_before
    await apb_write(dut, FRAME, 0)
    assert await apb_read(dut, FRAME) == 0x77
    await apb_write(dut, MUTE, 0)
    assert await apb_read(dut, MUTE) == 0xDEADBEEF
    await apb_write(dut, WMARK, 0x0102)
    assert await apb_read(dut, WMARK) == 0x0102
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, FMT, 0x0F0F0102)
    assert await apb_read(dut, FMT) == 0x0F0F0102
    await apb_write(dut, MUTE, 0x13579BDF)
    assert await apb_read(dut, MUTE) == 0x13579BDF
    # PRDATA with PSEL=0 and in setup phase
    await FallingEdge(dut.PCLK)
    dut.PSEL.value = 0
    dut.PADDR.value = ID
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0
    assert int(dut.PREADY.value) == 1
    dut.PSEL.value = 1
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == ID_VAL
    dut.PSEL.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0


@cocotb.test()
async def test_fifo_irq(dut):
    await start(dut)
    await apb_write(dut, CTRL, 0)
    await apb_write(dut, WMARK, 0x0004)
    for i in range(8):
        await apb_write(dut, TXDATA, 0x1000 + i)
        assert await apb_read(dut, LEVEL) == i + 1
        ris = await apb_read(dut, RIS)
        assert ris == ((1 if i + 1 <= 4 else 0) | 2), hex(ris)
    await apb_write(dut, TXDATA, 0x9999)
    assert await apb_read(dut, LEVEL) == 8
    assert await apb_read(dut, RIS) == 0x202
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, IE, 0x200)
    assert int(dut.IRQ.value) == 1
    assert await apb_read(dut, MIS) == 0x200
    await apb_write(dut, IE, 0x001)
    assert int(dut.IRQ.value) == 0
    assert await apb_read(dut, MIS) == 0
    await apb_write(dut, IE, 0x002)
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, RIS, 0x003)
    assert await apb_read(dut, RIS) == 0x202
    await apb_write(dut, RIS, 0x200)
    assert await apb_read(dut, RIS) == 0x002
    await apb_write(dut, IE, 0x200)
    assert int(dut.IRQ.value) == 0
    await apb_write(dut, WMARK, 0x0008)
    assert await apb_read(dut, RIS) == 0x003
    await apb_write(dut, WMARK, 0x0007)
    assert await apb_read(dut, RIS) == 0x002
    await apb_write(dut, WMARK, 0x0907)
    assert await apb_read(dut, RIS) == 0x000
    await apb_write(dut, WMARK, 0x0807)
    assert await apb_read(dut, RIS) == 0x000
    await apb_write(dut, WMARK, 0x0F0F)
    assert await apb_read(dut, RIS) == 0x001
    await apb_write(dut, CMD, 2)
    assert await apb_read(dut, LEVEL) == 8
    await apb_write(dut, CMD, 0)
    assert await apb_read(dut, LEVEL) == 8
    await apb_write(dut, CMD, 1)
    assert await apb_read(dut, LEVEL) == 0
    await apb_write(dut, WMARK, 0x0400)
    assert await apb_read(dut, RIS) == 0x001
    await apb_write(dut, TXDATA, 5)
    assert await apb_read(dut, LEVEL) == 1
    assert await apb_read(dut, RIS) == 0x000
    await apb_write(dut, TXDATA, 6)
    await apb_write(dut, CMD, 3)
    assert await apb_read(dut, LEVEL) == 0


@cocotb.test()
async def test_clock_loss(dut):
    await start(dut)
    t0 = now()
    rec = await watch(dut, [STATUS, RIS], 40)
    for t, v, sig in rec:
        k = (t - t0) // CLK_NS
        e = 1 if k >= 33 else 0
        assert (v[0] >> 13) & 1 == e, "CLKLOST at k=" + str(k)
        assert (v[1] >> 8) & 1 == e, "CLKLOSS at k=" + str(k)
        assert sig[2] == 0
    await apb_write(dut, CTRL, 0x0500)
    await apb_write(dut, RIS, 0x100)
    assert (await apb_read(dut, RIS)) & 0x100 == 0
    assert ((await apb_read(dut, STATUS)) >> 13) & 1 == 1
    await FallingEdge(dut.PCLK)
    tc = now()
    dut.bclk_i.value = 1
    rec = await watch(dut, [STATUS, RIS], 15)
    for t, v, sig in rec:
        ecl = 0 if (tc + 30 <= t < tc + 90) else 1
        er = 1 if t >= tc + 90 else 0
        assert (v[0] >> 13) & 1 == ecl, "CLKLOST t-tc=" + str(t - tc)
        assert (v[1] >> 8) & 1 == er, "CLKLOSS t-tc=" + str(t - tc)
    await apb_write(dut, CTRL, 0)
    assert ((await apb_read(dut, STATUS)) >> 13) & 1 == 0
    await apb_write(dut, RIS, 0x100)
    assert (await apb_read(dut, RIS)) & 0x100 == 0
    await apb_write(dut, CTRL, 0x0100)
    assert ((await apb_read(dut, STATUS)) >> 13) & 1 == 1
    assert (await apb_read(dut, RIS)) & 0x100 == 0x100
    await apb_write(dut, IE, 0x100)
    assert int(dut.IRQ.value) == 1


@cocotb.test()
async def test_cfg_i2s_default(dut):
    await run_cfg(dut, mkcfg(mute=0x1234A5C3), 7, 101, reset_check=True)


@cocotb.test()
async def test_cfg_i2s_asym(dut):
    c = mkcfg(flen=39, h=14, dataw=23, dly=0, fspol=1, lsbf=1, sext=1, mskz=1,
              txm=0x02, rxm=0x03, nslot=5, slotw=3, mute=0x00F0F0F0)
    await run_cfg(dut, c, 6, 102)


@cocotb.test()
async def test_cfg_tdm_a(dut):
    c = mkcfg(tdm=1, dly=0, lsbf=1, sext=1, nslot=3, slotw=7, dataw=5, flen=39,
              txm=0x2D, rxm=0x46, mute=0xFFFFFFC5)
    await run_cfg(dut, c, 7, 103)


@cocotb.test()
async def test_cfg_tdm_b(dut):
    c = mkcfg(tdm=1, dly=1, fspol=1, fslvl=1, mskz=1, nslot=7, slotw=7, dataw=7,
              flen=35, txm=0xF1, rxm=0x18, mute=0x96)
    await run_cfg(dut, c, 6, 104)


@cocotb.test()
async def test_cfg_tdm_c(dut):
    c = mkcfg(tdm=1, dly=1, lsbf=1, sext=1, mskz=1, nslot=2, slotw=11, dataw=31,
              flen=40, txm=7, rxm=5, mute=0xABC)
    await run_cfg(dut, c, 4, 105)


@cocotb.test()
async def test_cfg_tdm_w1(dut):
    c = mkcfg(tdm=1, dly=0, fslvl=1, lvl=3, sext=1, nslot=7, slotw=0, dataw=0,
              flen=3, txm=0xA5, rxm=0x5A, mute=1)
    await run_cfg(dut, c, 4, 106)


@cocotb.test()
async def test_cfg_tdm_one_slot(dut):
    c = mkcfg(tdm=1, dly=1, fspol=1, mskz=1, nslot=0, slotw=31, dataw=19, flen=47,
              txm=1, rxm=0, mute=0x80001)
    await run_cfg(dut, c, 6, 107)


@cocotb.test()
async def test_stream_i2s(dut):
    await start(dut)
    rng = Random(201)
    c = mkcfg(dataw=31, flen=63, h=32)
    await configure(dut, c)
    words = [rng.getrandbits(32) for _ in range(30)]
    for w in words[:8]:
        await apb_write(dut, TXDATA, w)
    wi = 8
    await apb_write(dut, CTRL, 1)
    fs, sd = gen_stream(c, 12, rng)
    M = Master(dut)
    task = cocotb.start_soon(M.play(fs, sd))
    got = []
    while not M.done:
        lv = await apb_read(dut, LEVEL)
        if (lv & 0xF) < 8 and wi < len(words):
            await apb_write(dut, TXDATA, words[wi])
            wi += 1
        if (lv >> 8) & 0xF:
            got.append(await apb_read(dut, RXDATA))
    await task
    await ClockCycles(dut.PCLK, 10)
    lv = await apb_read(dut, LEVEL)
    for i in range((lv >> 8) & 0xF):
        got.append(await apb_read(dut, RXDATA))
    res = model(c, len(fs), sd, PRE, words, rx_inf=True)
    check_bits(M, res)
    assert len(got) == len(res['rx'])
    for i in range(len(got)):
        assert got[i] == res['rx'][i], "rx " + str(i)
    st = await apb_read(dut, STATUS)
    assert st == 7, hex(st)
    ris = await apb_read(dut, RIS)
    assert (ris & 0x3FC) == 0x80, hex(ris)


@cocotb.test()
async def test_timing_i2s(dut):
    await start(dut)
    c = mkcfg(mute=0x5555)
    await configure(dut, c)
    await apb_write(dut, TXDATA, 0x0000BEEF)
    rng = Random(11)
    pre = 40
    L = 32
    fs, sd = gen_stream(c, 4, rng, pre)
    M = Master(dut)
    task = cocotb.start_soon(M.play(fs, sd))
    while M.n < 10:
        await FallingEdge(dut.PCLK)
    tP = await apb_write(dut, CTRL, 1)
    ncyc = (len(fs) - M.n) * 2 * HALF + 40
    rec = await watch(dut, [STATUS, RIS, LEVEL], ncyc)
    await task
    rt = M.rt
    after = [n for n in range(len(rt)) if rt[n] > tP]
    nh = after[2]
    nl = pre + L - 1
    nr = pre + 2 * L - 1
    nw = pre + 2 * L + 15
    assert nh < nl
    commits = [pre + 2 * L + 15, pre + 3 * L - 1, pre + 3 * L + 15, pre + 4 * L - 1]
    for t, v, sig in rec:
        state = 0
        if t >= rt[nh] + 20:
            state = 1
        if t >= rt[nl] + 20:
            state = 2
        if t >= rt[nr] + 20:
            state = 3
        xfer = int(t >= rt[nr] + 20)
        ur = int(t >= rt[nw] + 20)
        est = state | (xfer << 2) | (ur << 4) | (ur << 5)
        assert v[0] == est, "STATUS at " + str(t) + " got " + hex(v[0]) + " exp " + hex(est)
        txl = 0 if t >= rt[nr] + 20 else 1
        rxl = sum(1 for n in commits if t >= rt[n] + 20)
        assert v[2] == (txl | (rxl << 8)), "LEVEL at " + str(t) + " got " + hex(v[2])
        er = 1 | (int(rxl >= 4) << 1) | (int(t >= rt[nw] + 30) << 2) | (int(t >= rt[nr] + 30) << 7)
        assert v[1] == er, "RIS at " + str(t) + " got " + hex(v[1]) + " exp " + hex(er)
    res = model(c, len(fs), sd, pre, [0x0000BEEF])
    check_bits(M, res)
    await check_end(dut, res, 0, res['rx'])


async def run_err(dut, case):
    await start(dut)
    c = mkcfg(tdm=1, dly=1, txm=1, rxm=1, mute=0x0F0F)
    L = 32
    rng = Random(77)
    await configure(dut, c)
    words = [rng.getrandbits(32) for _ in range(8)]
    for w in words:
        await apb_write(dut, TXDATA, w)
    await apb_write(dut, CTRL, 1)
    fs, sd = gen_stream(c, 12, rng)
    if case in ('miss1', 'miss2', 'late'):
        fs[PRE + 5 * L - 1] = 0
    if case == 'miss2':
        fs[PRE + 6 * L - 1] = 0
    if case == 'early':
        fs[PRE + 5 * L + 10] = 1
    if case == 'late':
        fs[PRE + 5 * L + 5] = 1
    M = Master(dut)
    task = cocotb.start_soon(M.play(fs, sd))
    while M.n < PRE + 3 * L:
        await FallingEdge(dut.PCLK)
    await apb_write(dut, RIS, 0x3FC)
    if case == 'miss1':
        mid, est = PRE + 5 * L + 3, 0xF
    elif case == 'miss2':
        mid, est = PRE + 6 * L + 3, 0x1
    elif case == 'early':
        mid, est = PRE + 5 * L + 14, 0x2
    else:
        mid, est = PRE + 5 * L + 9, 0x2
    while M.n < mid:
        await FallingEdge(dut.PCLK)
    st = await apb_read(dut, STATUS)
    assert st & 0xF == est, "mid STATUS " + hex(st)
    await task
    await ClockCycles(dut.PCLK, 10)
    st = await apb_read(dut, STATUS)
    assert st & 0xF == 7, "end STATUS " + hex(st)
    ris = await apb_read(dut, RIS)
    exp = {'miss1': 0x4, 'miss2': 0xC, 'early': 0x9, 'late': 0xE}[case]
    assert (ris >> 4) & 0xF == exp, "RIS " + hex(ris)
    if case == 'miss1':
        res = model(c, len(fs), sd, PRE, words)
        check_bits(M, res)
        await check_end(dut, res, 8 - res['pops'], res['rx'], fsacq=0, extra=0x40)  # AUDIT FIX: FSMISS still set (asserted above)


@cocotb.test()
async def test_fs_miss_once(dut):
    await run_err(dut, 'miss1')


@cocotb.test()
async def test_fs_miss_twice(dut):
    await run_err(dut, 'miss2')


@cocotb.test()
async def test_fs_early(dut):
    await run_err(dut, 'early')


@cocotb.test()
async def test_fs_late(dut):
    await run_err(dut, 'late')


@cocotb.test()
async def test_disable(dut):
    await start(dut)
    c = mkcfg(mute=0x3C3C)
    L = 32
    rng = Random(31)
    await configure(dut, c)
    words = [rng.getrandbits(32) for _ in range(8)]
    for w in words:
        await apb_write(dut, TXDATA, w)
    await apb_write(dut, CTRL, 1)
    fs, sd = gen_stream(c, 8, rng)
    M = Master(dut)
    task = cocotb.start_soon(M.play(fs, sd))
    while M.n < PRE + 3 * L + 5:
        await FallingEdge(dut.PCLK)
    tP = await apb_write(dut, CTRL, 0)
    await task
    await ClockCycles(dut.PCLK, 10)
    after = [n for n in range(len(M.rt)) if M.rt[n] > tP]
    nd = after[2]
    noff = nd
    while (noff - PRE + 1) % L != 0:
        noff += 1
    res = model(c, noff + 1, sd, PRE, words)
    check_bits(M, res, 0, noff + 1)
    for n in range(noff + 1, len(M.oe)):
        assert M.oe[n] == 0 and M.o[n] == 0, "bit after disable " + str(n)
    assert await apb_read(dut, STATUS) == 0
    lv = await apb_read(dut, LEVEL)
    assert (lv >> 8) & 0xF == len(res['rx'])
    for w in res['rx']:
        assert await apb_read(dut, RXDATA) == w


@cocotb.test()
async def test_slot_update(dut):
    await start(dut)
    c = mkcfg(mute=0x1111)
    L = 32
    rng = Random(41)
    await configure(dut, c)
    words = [rng.getrandbits(32) for _ in range(8)]
    for w in words:
        await apb_write(dut, TXDATA, w)
    await apb_write(dut, CTRL, 1)
    fs, sd = gen_stream(c, 7, rng)
    M = Master(dut)
    task = cocotb.start_soon(M.play(fs, sd))
    while M.n < PRE + 3 * L + 3:
        await FallingEdge(dut.PCLK)
    tP = await apb_write(dut, SLOTEN, 0x0101)
    await apb_write(dut, SLOTEN, 0x0303)
    st = await apb_read(dut, STATUS)
    assert (st >> 12) & 1 == 1
    assert await apb_read(dut, SLOTEN) == 0x0101
    ncyc = (len(fs) - M.n) * 2 * HALF + 30
    rec = await watch(dut, [STATUS], ncyc)
    await task
    after = [n for n in range(len(M.rt)) if M.rt[n] > tP]
    n3 = after[2]
    na = n3
    while (na - PRE + 1) % L != 0:
        na += 1
    fnew = (na - PRE + 1) // L
    for t, v, sig in rec:
        ep = 1 if t < M.rt[na] + 20 else 0
        assert (v[0] >> 12) & 1 == ep, "PEND at " + str(t)
        assert v[0] & 3 == 3
    assert await apb_read(dut, SLOTEN) == 0x0101

    def mask_fn(f):
        return (1, 1) if f >= fnew else (3, 3)
    res = model(c, len(fs), sd, PRE, words, mask_fn=mask_fn, events=[(na, 'clear')])
    check_bits(M, res)
    await check_end(dut, res, 8 - res['pops'], res['rx'])


@cocotb.test()
async def test_srst(dut):
    await start(dut)
    c = mkcfg(mute=0x5A5A0F0F)
    L = 32
    rng = Random(51)
    await configure(dut, c)
    await apb_write(dut, CTRL, 2)
    await apb_write(dut, WMARK, 0x0302)
    await apb_write(dut, IE, 0x0F0)
    words = [rng.getrandbits(32) for _ in range(8)]
    for w in words:
        await apb_write(dut, TXDATA, w)
    await apb_write(dut, CTRL, 3)
    fs, sd = gen_stream(c, 6, rng)
    stop = PRE + 3 * L + 5
    M = Master(dut)
    await M.play(fs, sd, 0, stop)
    await ClockCycles(dut.PCLK, 5)
    res = model(c, stop, sd, PRE, words)
    check_bits(M, res)
    assert int(dut.sd_oe.value) == 1
    st = await apb_read(dut, STATUS)
    assert st & 7 == 7
    assert int(dut.IRQ.value) == 1
    await apb_write(dut, SLOTEN, 0x0201)
    st = await apb_read(dut, STATUS)
    assert (st >> 12) & 1 == 1
    await apb_write(dut, CMD, 4)
    assert int(dut.sd_oe.value) == 0
    assert int(dut.sd_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert await apb_read(dut, CTRL) == 2
    assert await apb_read(dut, STATUS) == 0
    assert await apb_read(dut, LEVEL) == 0
    assert await apb_read(dut, RIS) == 1
    assert await apb_read(dut, FMT) == fmt_word(c)
    assert await apb_read(dut, FRAME) == c['flen']
    assert await apb_read(dut, SLOTEN) == 0x0201
    assert await apb_read(dut, MUTE) == c['mute']
    assert await apb_read(dut, WMARK) == 0x0302
    assert await apb_read(dut, IE) == 0x0F0
    await M.play(fs, sd, stop, len(fs))
    await ClockCycles(dut.PCLK, 10)
    for n in range(stop, len(M.oe)):
        assert M.oe[n] == 0 and M.o[n] == 0
    assert await apb_read(dut, STATUS) == 0
    assert await apb_read(dut, RIS) == 1
    # relock with new words and SLOTEN 0x0201
    c2 = mkcfg(mute=0x5A5A0F0F, txm=1, rxm=2)
    words2 = [rng.getrandbits(32) for _ in range(8)]
    for w in words2:
        await apb_write(dut, TXDATA, w)
    await apb_write(dut, CTRL, 3)
    fs2, sd2 = gen_stream(c2, 5, rng)
    M2 = Master(dut)
    await M2.play(fs2, sd2)
    await ClockCycles(dut.PCLK, 10)
    res2 = model(c2, len(fs2), sd2, PRE, words2)
    check_bits(M2, res2)
    await check_end(dut, res2, 8 - res2['pops'], res2['rx'], wm=(2, 3))


@cocotb.test()
async def test_flush(dut):
    await start(dut)
    c = mkcfg(mute=0x0000C3A5)
    L = 32
    rng = Random(61)
    await configure(dut, c)
    for i in range(3):
        await apb_write(dut, TXDATA, 0xDEAD0000 + i)
    assert await apb_read(dut, LEVEL) == 3
    await apb_write(dut, CMD, 1)
    assert await apb_read(dut, LEVEL) == 0
    words = [rng.getrandbits(32) for _ in range(8)]
    for w in words:
        await apb_write(dut, TXDATA, w)
    assert await apb_read(dut, LEVEL) == 8
    await apb_write(dut, CTRL, 1)
    fs, sd = gen_stream(c, 9, rng)
    stop = PRE + 6 * L + 5
    M = Master(dut)
    await M.play(fs, sd, 0, stop)
    await ClockCycles(dut.PCLK, 10)
    words2 = [rng.getrandbits(32) for _ in range(4)]
    res = model(c, len(fs), sd, PRE, words,
                events=[(stop, 'txadd', words2), (stop, 'rxflush')])
    pre_rx = [w for (n, w) in res['rx_all'] if n < stop]
    assert len(pre_rx) == 8
    assert await apb_read(dut, LEVEL) == 0x800
    assert await apb_read(dut, RXDATA) == pre_rx[0]
    assert await apb_read(dut, RXDATA) == pre_rx[1]
    assert await apb_read(dut, LEVEL) == 0x600
    await apb_write(dut, CMD, 2)
    assert await apb_read(dut, LEVEL) == 0
    assert await apb_read(dut, RXDATA) == 0
    assert await apb_read(dut, LEVEL) == 0
    for w in words2:
        await apb_write(dut, TXDATA, w)
    assert await apb_read(dut, LEVEL) == 4
    await apb_write(dut, RIS, 0x3FC)
    await M.play(fs, sd, stop, len(fs))
    await ClockCycles(dut.PCLK, 10)
    check_bits(M, res)
    await check_end(dut, res, 12 - res['pops'], res['rx'], fsacq=0)


@cocotb.test()
async def test_lossrst_hold(dut):
    await start(dut)
    c = mkcfg(mute=0x7E7E)
    L = 32
    rng = Random(71)
    await configure(dut, c)
    words = [rng.getrandbits(32) for _ in range(8)]
    for w in words:
        await apb_write(dut, TXDATA, w)
    await apb_write(dut, CTRL, 0x0803)
    fs, sd = gen_stream(c, 5, rng)
    stop = PRE + 3 * L + 5
    M = Master(dut)
    # AUDIT FIX: CLKLOSS was set (sticky) while bclk sat idle since reset; clear it once bclk runs
    _t = cocotb.start_soon(M.play(fs, sd, 0, stop))
    while M.n < 4:
        await FallingEdge(dut.PCLK)
    await apb_write(dut, RIS, 0x100)
    await _t
    tc = M.tfall
    rec = await watch(dut, [STATUS, RIS], 22)
    for t, v, sig in rec:
        cl = 1 if t >= tc + 120 else 0
        assert (v[0] >> 13) & 1 == cl, "CLKLOST t-tc=" + str(t - tc)
        assert (v[1] >> 8) & 1 == cl, "CLKLOSS t-tc=" + str(t - tc)
        eoe = 1 if t < tc + 130 else 0
        assert sig[0] == eoe, "sd_oe t-tc=" + str(t - tc)
        if t < tc + 150:
            assert v[0] & 0xFFF == 7, "STATUS t-tc=" + str(t - tc)
        else:
            assert v[0] & 0xFFF == 0, "STATUS t-tc=" + str(t - tc)
    res1 = model(c, stop, sd, PRE, words)
    check_bits(M, res1)
    assert await apb_read(dut, CTRL) == 0x0803
    await apb_write(dut, RIS, 0x3FC)
    fs2, sd2 = gen_stream(c, 5, rng)
    M2 = Master(dut)
    task = cocotb.start_soon(M2.play(fs2, sd2))
    while M2.n < 20:
        await FallingEdge(dut.PCLK)
    await apb_write(dut, CTRL, 0x0001)
    await task
    await ClockCycles(dut.PCLK, 10)
    res2 = model(c, len(fs2), sd2, PRE, words[res1['pops']:], rx_init=len(res1['rx']))
    check_bits(M2, res2)
    await check_end(dut, res2, 8 - res1['pops'] - res2['pops'], res1['rx'] + res2['rx'])


@cocotb.test()
async def test_loss_no_lossrst(dut):
    await start(dut)
    c = mkcfg()
    L = 32
    rng = Random(81)
    await configure(dut, c)
    for i in range(8):
        await apb_write(dut, TXDATA, rng.getrandbits(32))
    await apb_write(dut, CTRL, 0x0801)
    fs, sd = gen_stream(c, 5, rng)
    stop = PRE + 3 * L + 5
    M = Master(dut)
    # AUDIT FIX: CLKLOSS was set (sticky) while bclk sat idle since reset; clear it once bclk runs
    _t = cocotb.start_soon(M.play(fs, sd, 0, stop))
    while M.n < 4:
        await FallingEdge(dut.PCLK)
    await apb_write(dut, RIS, 0x100)
    await _t
    tc = M.tfall
    rec = await watch(dut, [STATUS, RIS], 40)
    for t, v, sig in rec:
        cl = 1 if t >= tc + 120 else 0
        assert (v[0] >> 13) & 1 == cl, "CLKLOST t-tc=" + str(t - tc)
        assert (v[1] >> 8) & 1 == cl
        assert sig[0] == 1
        assert v[0] & 0xFFF == 7
