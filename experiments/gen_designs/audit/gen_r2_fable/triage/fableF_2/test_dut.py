import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

A_CTRL = 0x00
A_STATUS = 0x04
A_CLKDIV = 0x08
A_CSTIME = 0x0C
A_CMD = 0x10
A_ADDR = 0x14
A_LEN = 0x18
A_REMAIN = 0x1C
A_TX = 0x20
A_RX = 0x24
A_FIFOCTL = 0x28
A_ERR = 0x2C
A_POLLCFG = 0x30
A_POLLTIME = 0x34
A_POLLSTAT = 0x38
A_WRENOP = 0x3C
A_IE = 0x40
A_RIS = 0x44
A_MIS = 0x48

ALLREGS = list(range(0, 0x50, 4)) + [0x50, 0x84, 0x104, 0x244, 0x404, 0x804, 0xFFC]
SCAN = [0x1C, 0x38, 0x44, 0x2C, 0x24, 0x48, 0x1C, 0x38, 0x44, 0x2C, 0x24, 0x48,
        0x00, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x20, 0x28, 0x30, 0x34, 0x3C, 0x40,
        0x4C, 0x50, 0x84, 0x104, 0x244, 0x404, 0x804, 0xFFC, 0x1004, 0x1038,
        0xFFFF0044, 0x1E, 0x3B, 0x2D]


# ----------------------------------------------------------------------------
# Reference model (cycle accurate, derived from the specification)
# ----------------------------------------------------------------------------
def m_reset():
    return dict(en=0, cpol=0, nostall=0, clkdiv=3, cstime=0x00030101, cmd=0, addr=0, ln=0,
                fifoctl=0, err=0, pollcfg=0x00100005, polltime=0x0000000F, pstatus=0,
                pcount=0, tocnt=0, wrenop=6, ie=0, ris=0, irq=0,
                seq=0, abortp=0, caddr=0, clen=0, ivl=0, armed=0, pend=0,
                state=0, timer=0, bitcnt=0, phase=0, remain=0, desel=0, cs_n=1, actpol=0,
                opc=0, txbyte=0, shreg=0, s1=0, s2=0, rd1=0, rd2=0, rd3=0, presc=0,
                txf=[], rxf=[])


def m_ris(s):
    r = s['ris'] & 0xD
    if s['err']:
        r |= 2
    if len(s['txf']) <= (s['fifoctl'] & 0xF):
        r |= 0x10
    if len(s['rxf']) > ((s['fifoctl'] >> 8) & 0xF):
        r |= 0x20
    return r


def m_status(s):
    tl = len(s['txf'])
    rl = len(s['rxf'])
    v = 1 if s['seq'] else 0
    if s['cs_n'] == 0:
        v |= 2
    if s['desel']:
        v |= 4
    if s['abortp']:
        v |= 8
    v |= s['seq'] << 4
    if s['armed'] and s['tocnt'] == 0:
        v |= 0x80
    v |= (s['state'] << 8) | (s['phase'] << 12) | (tl << 16) | (rl << 20)
    if tl == 0:
        v |= 1 << 24
    if tl == 8:
        v |= 1 << 25
    if rl == 0:
        v |= 1 << 26
    if rl == 8:
        v |= 1 << 27
    return v


def m_read(s, idx):
    if idx == 0:
        return s['en'] | (s['cpol'] << 1) | (s['nostall'] << 2)
    if idx == 1:
        return m_status(s)
    if idx == 2:
        return s['clkdiv']
    if idx == 3:
        return s['cstime']
    if idx == 4:
        return s['cmd']
    if idx == 5:
        return s['addr']
    if idx == 6:
        return s['ln']
    if idx == 7:
        return s['remain']
    if idx == 9:
        return s['rxf'][0] if s['rxf'] else 0
    if idx == 10:
        return s['fifoctl']
    if idx == 11:
        return s['err']
    if idx == 12:
        return s['pollcfg']
    if idx == 13:
        return s['polltime']
    if idx == 14:
        return s['pstatus'] | (s['pcount'] << 8) | (s['tocnt'] << 16)
    if idx == 15:
        return s['wrenop']
    if idx == 16:
        return s['ie']
    if idx == 17:
        return m_ris(s)
    if idx == 18:
        return m_ris(s) & s['ie']
    return 0


def m_outs(s):
    st = s['state']
    if st == 3:
        sck = 1
    elif st == 2:
        sck = 0
    else:
        sck = s['actpol']
    mosi = 0
    if st in (2, 3):
        ph = s['phase']
        bc = s['bitcnt']
        if ph == 0:
            mosi = (s['opc'] >> bc) & 1
        elif ph == 1:
            mosi = (s['caddr'] >> bc) & 1
        elif ph == 3 and s['seq'] == 2 and ((s['cmd'] >> 14) & 1):
            mosi = (s['txbyte'] >> bc) & 1
    return sck, s['cs_n'], mosi, s['irq']


def m_step(s, psel, pen, pwrite, paddr, pwdata, miso):
    n = s
    o = dict(s)
    wr = bool(psel and pen and pwrite)
    rd = bool(psel and pen and not pwrite)
    idx = (paddr >> 2) & 0x3FF
    seq = o['seq']
    busy = seq != 0
    state = o['state']
    abortp = o['abortp']
    txlvl = len(o['txf'])
    rxlvl = len(o['rxf'])
    div = o['clkdiv'] & 0xFF
    sdly = (o['clkdiv'] >> 8) & 3
    setup = o['cstime'] & 0xF
    hold = (o['cstime'] >> 8) & 0xF
    deselv = (o['cstime'] >> 16) & 0xFF
    cmd = o['cmd']
    is_cmd = seq == 2
    is_poll = seq == 4
    addrlen = (cmd >> 8) & 3
    has_addr = is_cmd and addrlen in (1, 2)
    dummy = ((cmd >> 10) & 0xF) if is_cmd else 0
    dirw = is_cmd and ((cmd >> 14) & 1) == 1
    interval = (o['pollcfg'] >> 16) & 0xFF
    pbit = (o['pollcfg'] >> 8) & 7
    ev = dict(fe=False, pop=False, push=None, txs=False, rxs=False, rise=False)

    def start_bit():
        n['state'] = 2
        n['timer'] = div

    def enter_hold():
        n['state'] = 6
        n['timer'] = hold

    def fetch():
        if txlvl > 0:
            ev['pop'] = True
            n['txbyte'] = o['txf'][0]
            n['bitcnt'] = 7
            start_bit()
        else:
            n['state'] = 4
            ev['txs'] = True

    def store():
        if is_poll:
            n['remain'] = (o['remain'] - 1) & 0xFFFF
            enter_hold()
        elif rxlvl < 8:
            ev['push'] = o['shreg']
            n['remain'] = (o['remain'] - 1) & 0xFFFF
            if o['remain'] == 1:
                enter_hold()
            else:
                n['bitcnt'] = 7
                start_bit()
        else:
            n['state'] = 5
            ev['rxs'] = True

    def follow_data():
        n['phase'] = 3
        if dirw:
            fetch()
        else:
            n['bitcnt'] = 7
            start_bit()

    def after_addr():
        if dummy > 0:
            n['phase'] = 2
            n['bitcnt'] = dummy - 1
            start_bit()
        elif o['remain'] != 0:
            follow_data()
        else:
            enter_hold()

    # ---------------- frame engine ----------------
    if state == 0:
        req = seq in (1, 2, 4)
        lvl_ok = True
        if is_cmd and dirw and o['clen'] != 0:
            lvl_ok = txlvl >= ((o['fifoctl'] >> 16) & 0xF)
        if req and not abortp and o['desel'] == 0 and lvl_ok:
            n['cs_n'] = 0
            n['state'] = 1
            n['timer'] = setup
            n['phase'] = 0
            n['bitcnt'] = 7
            if seq == 1:
                n['remain'] = 0
                n['opc'] = o['wrenop']
            elif seq == 2:
                n['remain'] = o['clen']
                n['opc'] = cmd & 0xFF
            else:
                n['remain'] = 1
                n['opc'] = o['pollcfg'] & 0xFF
    elif state == 1:
        if abortp:
            enter_hold()
        elif o['timer'] == 0:
            start_bit()
        else:
            n['timer'] = o['timer'] - 1
    elif state == 2:
        if o['timer'] == 0:
            n['state'] = 3
            n['timer'] = div
            ev['rise'] = True
        else:
            n['timer'] = o['timer'] - 1
    elif state == 3:
        if o['timer'] != 0:
            n['timer'] = o['timer'] - 1
        elif abortp:
            enter_hold()
        elif o['bitcnt'] != 0:
            n['bitcnt'] = o['bitcnt'] - 1
            start_bit()
        else:
            ph = o['phase']
            if ph == 0:
                if has_addr:
                    n['phase'] = 1
                    n['bitcnt'] = 23 if addrlen == 1 else 31
                    start_bit()
                else:
                    after_addr()
            elif ph == 1:
                after_addr()
            elif ph == 2:
                if o['remain'] != 0:
                    follow_data()
                else:
                    enter_hold()
            else:
                if dirw:
                    n['remain'] = (o['remain'] - 1) & 0xFFFF
                    if o['remain'] == 1:
                        enter_hold()
                    else:
                        fetch()
                else:
                    store()
    elif state == 4:
        if abortp:
            enter_hold()
        else:
            fetch()
    elif state == 5:
        if abortp:
            enter_hold()
        else:
            store()
    elif state == 6:
        if o['timer'] == 0:
            n['cs_n'] = 1
            n['state'] = 0
            n['desel'] = deselv
            ev['fe'] = True
        else:
            n['timer'] = o['timer'] - 1

    fe = ev['fe']
    if (not fe) and o['desel'] != 0:
        n['desel'] = o['desel'] - 1

    # ---------------- receive path ----------------
    rise = 1 if ev['rise'] else 0
    if sdly == 0:
        sh = rise
    elif sdly == 1:
        sh = o['rd1']
    elif sdly == 2:
        sh = o['rd2']
    else:
        sh = o['rd3']
    if sh:
        n['shreg'] = ((o['shreg'] << 1) | o['s2']) & 0xFF
    n['rd1'] = rise
    n['rd2'] = o['rd1']
    n['rd3'] = o['rd2']
    n['s2'] = o['s1']
    n['s1'] = miso

    # ---------------- polarity ----------------
    if o['cs_n'] == 1:
        n['actpol'] = o['cpol']

    # ---------------- poll time base ----------------
    tick = (o['en'] == 1) and (o['presc'] == 0)
    if o['en'] == 0 or o['presc'] == 0:
        n['presc'] = o['polltime'] & 0xFF
    else:
        n['presc'] = o['presc'] - 1

    # ---------------- sequencer ----------------
    texp = bool(o['armed']) and o['tocnt'] == 0
    end = 0
    errset = 0
    evald = False
    is_cmdwr = wr and idx == 4
    if is_cmdwr:
        if busy:
            errset |= 1
        if o['en'] == 0:
            errset |= 2
    if seq == 0:
        if is_cmdwr and o['en'] == 1:
            n['cmd'] = pwdata & 0x1FFFF
            n['caddr'] = o['addr']
            n['clen'] = o['ln']
            n['pcount'] = 0
            n['seq'] = 1 if ((pwdata >> 16) & 1) else 2
    elif seq in (1, 2, 4):
        if fe:
            if abortp:
                end = 8
            elif seq == 1:
                n['seq'] = 2
            elif seq == 2:
                if (cmd >> 15) & 1:
                    tmo = (o['polltime'] >> 16) & 0xFFFF
                    n['seq'] = 3
                    n['ivl'] = interval
                    n['tocnt'] = tmo
                    n['armed'] = 1 if tmo != 0 else 0
                else:
                    end = 1
            else:
                evald = True
                byte = o['shreg']
                n['pstatus'] = byte
                if o['pcount'] != 255:
                    n['pcount'] = o['pcount'] + 1
                if ((byte >> pbit) & 1) == 0:
                    end = 1
                elif texp:
                    end = 4
                else:
                    n['seq'] = 3
                    n['ivl'] = interval
        elif abortp and state == 0:
            end = 8
    else:
        if abortp:
            end = 8
        elif texp:
            end = 4
        elif o['ivl'] == 0:
            n['seq'] = 4
        if tick and o['ivl'] != 0:
            n['ivl'] = o['ivl'] - 1

    tosel = (o['polltime'] >> 8) & 1
    if tosel == 0:
        if tick and seq in (3, 4) and o['tocnt'] != 0:
            n['tocnt'] = o['tocnt'] - 1
    else:
        if evald and o['tocnt'] != 0:
            n['tocnt'] = o['tocnt'] - 1

    # ---------------- abort pending ----------------
    na = abortp
    if wr and idx == 0 and ((pwdata >> 8) & 1) and busy:
        na = 1
    if o['nostall']:
        if ev['txs']:
            na = 1
            errset |= 0x10
        if ev['rxs']:
            na = 1
            errset |= 0x20
    if end:
        na = 0
        n['seq'] = 0
    n['abortp'] = na
    n['pend'] = end

    # ---------------- sticky interrupts / IRQ ----------------
    ris = o['ris']
    if wr and idx == 0x11:
        ris &= ~(pwdata & 0xD)
    ris |= o['pend']
    n['ris'] = ris & 0xD
    n['irq'] = 1 if (m_ris(o) & o['ie']) else 0

    # ---------------- FIFOs ----------------
    tx = o['txf']
    if ev['pop']:
        tx = tx[1:]
    if wr and idx == 8:
        if txlvl < 8:
            tx = tx + [pwdata & 0xFF]
        else:
            errset |= 4
    if wr and idx == 0 and ((pwdata >> 9) & 1):
        tx = []
    n['txf'] = tx

    rx = o['rxf']
    if rd and idx == 9:
        if rxlvl > 0:
            rx = rx[1:]
        else:
            errset |= 8
    if ev['push'] is not None:
        rx = rx + [ev['push']]
    if wr and idx == 0 and ((pwdata >> 10) & 1):
        rx = []
    n['rxf'] = rx

    # ---------------- errors ----------------
    e = o['err']
    if wr and idx == 0xB:
        e &= ~(pwdata & 0x3F)
    n['err'] = (e | errset) & 0x3F

    # ---------------- plain register writes ----------------
    if wr:
        if idx == 0:
            n['en'] = pwdata & 1
            n['cpol'] = (pwdata >> 1) & 1
            n['nostall'] = (pwdata >> 2) & 1
        elif idx == 2:
            n['clkdiv'] = pwdata & 0x3FF
        elif idx == 3:
            n['cstime'] = pwdata & 0x00FF0F0F
        elif idx == 5:
            n['addr'] = pwdata & 0xFFFFFFFF
        elif idx == 6:
            n['ln'] = pwdata & 0xFFFF
        elif idx == 10:
            n['fifoctl'] = pwdata & 0x000F0F0F
        elif idx == 12:
            n['pollcfg'] = pwdata & 0x00FF07FF
        elif idx == 13:
            n['polltime'] = pwdata & 0xFFFF01FF
        elif idx == 15:
            n['wrenop'] = pwdata & 0xFF
        elif idx == 16:
            n['ie'] = pwdata & 0x3F


# ----------------------------------------------------------------------------
# Environment
# ----------------------------------------------------------------------------
class Env:
    pass


def check_outs(env):
    dut = env.dut
    sck, cs, mosi, irq = m_outs(env.s)
    c = env.cyc
    assert int(dut.cs_n_o.value) == cs, "cs_n_o mismatch (exp %d) at cycle %d" % (cs, c)
    assert int(dut.sck_o.value) == sck, "sck_o mismatch (exp %d) at cycle %d" % (sck, c)
    assert int(dut.mosi_o.value) == mosi, "mosi_o mismatch (exp %d) at cycle %d" % (mosi, c)
    assert int(dut.IRQ.value) == irq, "IRQ mismatch (exp %d) at cycle %d" % (irq, c)
    assert int(dut.PREADY.value) == 1, "PREADY not 1 at cycle %d" % c


def check_prdata(env, a):
    exp = m_read(env.s, (a >> 2) & 0x3FF)
    got = int(env.dut.PRDATA.value)
    assert got == exp, "PRDATA mismatch addr 0x%x: got 0x%08x exp 0x%08x at cycle %d" % (
        a, got, exp, env.cyc)


async def setup(dut, seed):
    env = Env()
    env.dut = dut
    env.s = m_reset()
    env.rng = random.Random(seed)
    env.cyc = 0
    env.miso_mode = 2
    env.miso_last = 0
    env.quiet_cnt = 100
    env.busy_cnt = 0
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
    check_outs(env)
    check_prdata(env, 0)
    dut.PRESETn.value = 1
    return env


async def cycle(env, psel=0, pen=0, pwrite=0, paddr=0, pwdata=0, scan=None):
    """One clock cycle, starting and ending just after a falling edge."""
    dut = env.dut
    s = env.s
    rng = env.rng
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = A_STATUS
    mm = env.miso_mode
    if mm == 2:
        miso = rng.getrandbits(1)
    elif mm == 3:
        if rng.random() < 0.2:
            env.miso_last ^= 1
        miso = env.miso_last
    else:
        miso = mm
    dut.miso_i.value = miso
    await Timer(1, "ns")
    check_outs(env)
    check_prdata(env, A_STATUS)
    a = scan if scan is not None else rng.choice(SCAN)
    dut.PADDR.value = a
    await Timer(1, "ns")
    check_prdata(env, a)
    if psel or pen or pwrite:
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwrite
        dut.PADDR.value = paddr
        dut.PWDATA.value = pwdata
        await Timer(1, "ns")
        check_prdata(env, paddr)
        a = paddr
    await RisingEdge(dut.PCLK)
    m_step(s, psel, pen, pwrite, a, pwdata, miso)
    env.cyc += 1
    if s['seq'] == 0 and s['state'] == 0:
        env.quiet_cnt += 1
    else:
        env.quiet_cnt = 0
    if s['seq'] != 0:
        env.busy_cnt += 1
    else:
        env.busy_cnt = 0
    await FallingEdge(dut.PCLK)


async def idle(env, n):
    for _ in range(n):
        await cycle(env)


def garble(env, addr):
    rng = env.rng
    if rng.random() < 0.3:
        return addr | (rng.getrandbits(20) << 12) | rng.getrandbits(2)
    return addr


async def wr(env, addr, data, setup_ph=None):
    rng = env.rng
    a = garble(env, addr)
    if setup_ph is None:
        setup_ph = rng.random() < 0.5
    if setup_ph:
        await cycle(env, 1, 0, 1, a, data)
    await cycle(env, 1, 1, 1, a, data)


async def rd(env, addr, setup_ph=None):
    rng = env.rng
    a = garble(env, addr)
    d = rng.getrandbits(32)
    if setup_ph is None:
        setup_ph = rng.random() < 0.5
    if setup_ph:
        await cycle(env, 1, 0, 0, a, d)
    await cycle(env, 1, 1, 0, a, d)


def ctrlv(s):
    return s['en'] | (s['cpol'] << 1) | (s['nostall'] << 2)


def is_quiet(s):
    return s['seq'] == 0 and s['state'] == 0


async def settle(env):
    for _ in range(3000):
        if env.quiet_cnt >= 8:
            return
        await cycle(env)


async def set_clkdiv(env, div, sdly):
    s = env.s
    if env.quiet_cnt < 6:
        sdly = (s['clkdiv'] >> 8) & 3
    await wr(env, A_CLKDIV, div | (sdly << 8))


def cmdword(opcode, addrlen=0, dummy=0, dirw=0, poll=0, wren=0):
    return (opcode & 0xFF) | (addrlen << 8) | (dummy << 10) | (dirw << 14) | (poll << 15) | (wren << 16)


async def start_op(env, opcode, addrlen=0, dummy=0, dirw=0, poll=0, wren=0, addr=0, length=0,
                   tx=(), setup_ph=None):
    await wr(env, A_ADDR, addr)
    await wr(env, A_LEN, length)
    for b in tx:
        await wr(env, A_TX, b)
    await wr(env, A_CMD, cmdword(opcode, addrlen, dummy, dirw, poll, wren), setup_ph)


async def wait_idle(env, maxc=2000, service=True):
    s = env.s
    rng = env.rng
    for _ in range(maxc):
        if is_quiet(s):
            return
        r = rng.random()
        if service and r < 0.15 and len(s['rxf']) > 0:
            await rd(env, A_RX)
        elif (service and r < 0.35 and s['seq'] in (1, 2) and ((s['cmd'] >> 14) & 1)
              and len(s['txf']) < 3):
            await wr(env, A_TX, rng.getrandbits(8))
        else:
            await cycle(env)
    if not is_quiet(s):
        await wr(env, A_CTRL, ctrlv(s) | 0x100)
        for _ in range(1500):
            if is_quiet(s):
                return
            await cycle(env)


async def drain(env, extra=False):
    for _ in range(9):
        if not env.s['rxf']:
            break
        await rd(env, A_RX)
    if extra:
        await rd(env, A_RX)


async def scan_all(env):
    for a in ALLREGS:
        await cycle(env, scan=a)


async def do_reset(env, hold=2):
    dut = env.dut
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PRESETn.value = 0
    env.s.clear()
    env.s.update(m_reset())
    env.quiet_cnt = 100
    env.busy_cnt = 0
    dut.PADDR.value = A_STATUS
    await Timer(1, "ns")
    check_outs(env)
    check_prdata(env, A_STATUS)
    for a in ALLREGS:
        dut.PADDR.value = a
        await Timer(1, "ns")
        check_prdata(env, a)
        check_outs(env)
    for _ in range(hold):
        await FallingEdge(dut.PCLK)
        check_outs(env)
    dut.PRESETn.value = 1


async def rand_config(env, allow_dis=True):
    rng = env.rng
    cnt = rng.randint(1, 5)
    for _ in range(cnt):
        k = rng.randint(0, 9)
        if k == 0:
            en = 1 if (rng.random() < 0.92 or not allow_dis) else 0
            v = en | (rng.getrandbits(1) << 1) | ((1 if rng.random() < 0.25 else 0) << 2)
            if rng.random() < 0.1:
                v |= rng.choice([0x200, 0x400, 0x600])
            v |= rng.getrandbits(5) << 3
            v |= rng.getrandbits(8) << 11
            await wr(env, A_CTRL, v)
        elif k == 1:
            await set_clkdiv(env, rng.choice([0, 0, 0, 1, 1, 2, 3, 6]), rng.randint(0, 3))
        elif k == 2:
            v = rng.choice([0, 0, 1, 2, 3, 7, 15])
            v |= rng.choice([0, 0, 1, 2, 3, 7, 15]) << 8
            v |= rng.choice([0, 0, 1, 2, 4, 9, 30]) << 16
            v |= rng.getrandbits(32) & 0xFF00F0F0
            await wr(env, A_CSTIME, v)
        elif k == 3:
            v = rng.randint(0, 9) | (rng.randint(0, 9) << 8)
            v |= rng.choice([0, 0, 0, 0, 1, 2, 3, 5, 8, 9]) << 16
            v |= rng.getrandbits(32) & 0xFFF0F0F0
            await wr(env, A_FIFOCTL, v)
        elif k == 4:
            v = rng.getrandbits(8) | (rng.randint(0, 7) << 8)
            v |= rng.choice([0, 0, 1, 2, 3, 6]) << 16
            v |= rng.getrandbits(32) & 0xFF00F800
            await wr(env, A_POLLCFG, v)
        elif k == 5:
            v = rng.choice([0, 0, 1, 2, 3, 7]) | (rng.getrandbits(1) << 8)
            v |= rng.choice([0, 1, 2, 3, 4, 8, 20, 60]) << 16
            v |= rng.getrandbits(32) & 0x0000FE00
            await wr(env, A_POLLTIME, v)
        elif k == 6:
            await wr(env, A_WRENOP, rng.getrandbits(32))
        elif k == 7:
            await wr(env, A_IE, rng.getrandbits(32))
        elif k == 8:
            env.miso_mode = rng.choice([2, 2, 2, 2, 3, 3, 1, 0])
            await cycle(env)
        else:
            if rng.getrandbits(1):
                await wr(env, A_ADDR, rng.getrandbits(32))
            else:
                await wr(env, A_LEN, rng.randint(0, 6))


async def rand_start(env):
    rng = env.rng
    await wr(env, A_ADDR, rng.getrandbits(32))
    ln = rng.choice([0, 0, 1, 1, 2, 3, 4, 6, 9, 11])
    await wr(env, A_LEN, ln | (rng.getrandbits(16) << 16))
    dirw = rng.getrandbits(1)
    if dirw:
        ntx = rng.randint(0, min(ln, 8) + 1)
    else:
        ntx = rng.choice([0, 0, 0, 2])
    for _ in range(ntx):
        await wr(env, A_TX, rng.getrandbits(32))
    cw = cmdword(rng.getrandbits(8), rng.randint(0, 3), rng.choice([0, 0, 1, 2, 8, 15]), dirw,
                 1 if rng.random() < 0.4 else 0, 1 if rng.random() < 0.3 else 0)
    cw |= rng.getrandbits(15) << 17
    await wr(env, A_CMD, cw)


async def noise(env):
    rng = env.rng
    a = rng.choice(ALLREGS)
    d = rng.getrandbits(32)
    k = rng.randint(0, 2)
    if k == 0:
        await cycle(env, 0, 1, 1, a, d)
    elif k == 1:
        await cycle(env, 1, 0, rng.getrandbits(1), a, d)
    else:
        await cycle(env, 0, 1, 0, a, d)


async def chaos(env, ncyc):
    rng = env.rng
    s = env.s
    end = env.cyc + ncyc
    while env.cyc < end:
        if s['seq'] == 0:
            if rng.random() < 0.3:
                await idle(env, rng.randint(0, 3))
            if s['en'] == 0 and rng.random() < 0.7:
                await wr(env, A_CTRL, ctrlv(s) | 1)
            if rng.random() < 0.5:
                await rand_config(env)
            if rng.random() < 0.3:
                await drain(env, rng.random() < 0.3)
            await rand_start(env)
            continue
        if env.busy_cnt > 900 and not s['abortp']:
            await wr(env, A_CTRL, ctrlv(s) | 0x100)
            continue
        r = rng.random()
        if r < 0.45:
            await idle(env, rng.randint(1, 8))
        elif r < 0.58:
            await wr(env, A_TX, rng.getrandbits(8))
        elif r < 0.70:
            await rd(env, A_RX)
        elif r < 0.704:
            await wr(env, A_CTRL, ctrlv(s) | 0x100)
        elif r < 0.72:
            await wr(env, A_CTRL, ctrlv(s) | rng.choice([0x200, 0x400]))
        elif r < 0.75:
            await wr(env, A_RIS, rng.getrandbits(6))
        elif r < 0.78:
            await wr(env, A_ERR, rng.getrandbits(6))
        elif r < 0.83:
            await rand_config(env)
        elif r < 0.85:
            await wr(env, A_CMD, rng.getrandbits(17))
        elif r < 0.88:
            await noise(env)
        elif r < 0.90:
            await wr(env, A_CTRL, ctrlv(s) ^ rng.choice([1, 2, 4]))
        else:
            await rd(env, rng.choice(ALLREGS))


# ----------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_01_reset_and_registers(dut):
    env = await setup(dut, 101)
    s = env.s
    rng = env.rng
    await idle(env, 3)
    await scan_all(env)
    for a in ALLREGS:
        await rd(env, a)
        await cycle(env, scan=A_ERR)
    await wr(env, A_ERR, 0x3F)
    pats = [0xFFFFFFFF, 0x00000000, 0xAAAAAAAA, 0x55555555, rng.getrandbits(32),
            rng.getrandbits(32), 0x0000FFFF, 0xFFFF0000]
    for p in pats:
        for a in ALLREGS:
            if (a >> 2) == 4 and s['en']:
                continue
            await wr(env, a, p)
            await cycle(env, scan=a)
            await cycle(env, scan=A_ERR)
        await scan_all(env)
        await wr(env, A_CTRL, 0x600)
        await wr(env, A_ERR, p)
        await wr(env, A_ERR, 0x3F)
    # writes that must have no effect
    await wr(env, A_CTRL, 0)
    for a in ALLREGS:
        await cycle(env, 0, 1, 1, a, 0xFFFFFFFF)
        await cycle(env, 1, 0, 1, a, 0xFFFFFFFF)
        await cycle(env, 0, 0, 1, a, 0xFFFFFFFF)
        await cycle(env, 0, 1, 0, a, 0)
        await cycle(env, 1, 0, 0, a, 0)
    await scan_all(env)
    # each error bit cleared on its own
    await wr(env, A_CMD, 0x9F)          # CMDDIS (EN=0)
    await rd(env, A_RX)                 # RXUNF
    for i in range(10):
        await wr(env, A_TX, 0x10 + i)   # TXOVF
    for b in (2, 8, 4, 1, 16, 32):
        await wr(env, A_ERR, b)
        await cycle(env, scan=A_ERR)
        await cycle(env, scan=A_RIS)
    await scan_all(env)


@cocotb.test()
async def test_02_fifo_levels_irq(dut):
    env = await setup(dut, 202)
    for ie in (0x10, 0x20, 0x02, 0x3F):
        await wr(env, A_IE, ie)
        for thr in (0, 3, 8, 15):
            await wr(env, A_FIFOCTL, thr | (thr << 8))
            for i in range(10):
                await wr(env, A_TX, 0xA0 + i)
                await cycle(env, scan=A_RIS)
                await cycle(env, scan=A_MIS)
            await wr(env, A_CTRL, 0x200)
            await idle(env, 2)
            await wr(env, A_ERR, 0x3F)
            await idle(env, 2)
    # fill the RX FIFO with a read command and play with RX thresholds
    await wr(env, A_CTRL, 1)
    await set_clkdiv(env, 0, 0)
    await start_op(env, 0x03, addrlen=1, addr=0x123456, length=8)
    await wait_idle(env, 600, service=False)
    for thr in (0, 2, 7, 8, 5):
        await wr(env, A_FIFOCTL, thr << 8)
        await idle(env, 2)
        await rd(env, A_RX)
        await rd(env, A_RX, setup_ph=False)
    await wr(env, A_CTRL, 1 | 0x400)
    await idle(env, 3)
    await drain(env, extra=True)
    await scan_all(env)


@cocotb.test()
async def test_03_ops_sweep(dut):
    env = await setup(dut, 303)
    await wr(env, A_CTRL, 1)
    # a few fixed, fully serviced operations first
    await start_op(env, 0x0B, addrlen=1, dummy=8, addr=0xA5C3F0, length=3)
    await wait_idle(env, 1500)
    await drain(env)
    await settle(env)
    await set_clkdiv(env, 1, 1)
    await wr(env, A_CTRL, 3)
    await start_op(env, 0x12, addrlen=2, dummy=0, dirw=1, wren=1, addr=0x89ABCDEF, length=4,
                   tx=[0x5A, 0xC3, 0x0F, 0x81])
    await wait_idle(env, 1500)
    await settle(env)
    await start_op(env, 0x5A, addrlen=3, dummy=15, addr=0xFFFFFFFF, length=2)
    await wait_idle(env, 1500)
    await drain(env)
    for _ in range(24):
        await settle(env)
        await rand_config(env, allow_dis=False)
        if env.s['en'] == 0:
            await wr(env, A_CTRL, ctrlv(env.s) | 1)
        await rand_start(env)
        await wait_idle(env, 1200)
        await drain(env, env.rng.random() < 0.2)
        await wr(env, A_RIS, env.rng.getrandbits(4))


async def poll_case(env, presc, interval, timeout, tosel, bit, mm, maxc, wren=0, length=0):
    await wr(env, A_POLLCFG, 0x05 | (bit << 8) | (interval << 16))
    await wr(env, A_POLLTIME, presc | (tosel << 8) | (timeout << 16))
    env.miso_mode = mm
    await start_op(env, 0x20, poll=1, wren=wren, length=length)
    await wait_idle(env, maxc)
    await cycle(env, scan=A_POLLSTAT)
    await cycle(env, scan=A_RIS)
    if env.rng.getrandbits(1):
        await wr(env, A_RIS, 0xD)
    await drain(env)


@cocotb.test()
async def test_04_polling(dut):
    env = await setup(dut, 404)
    rng = env.rng
    await wr(env, A_CTRL, 1)
    await wr(env, A_IE, 0x0D)
    # default configuration first
    env.miso_mode = 0
    await start_op(env, 0x02, poll=1, wren=1)
    await wait_idle(env, 1500)
    await settle(env)
    await set_clkdiv(env, 0, 0)
    await wr(env, A_CSTIME, 0x00010000)
    cases = [
        (0, 0, 0, 0, 0, 0, 300),
        (0, 0, 0, 0, 7, 1, 200),
        (2, 1, 3, 0, 0, 1, 500),
        (0, 0, 1, 0, 3, 1, 300),
        (1, 2, 3, 1, 0, 1, 700),
        (0, 0, 1, 1, 5, 1, 300),
        (0, 0, 0, 0, 2, 0, 300),
        (3, 5, 40, 0, 2, 2, 800),
        (0, 255, 0, 0, 0, 0, 700),
        (255, 1, 0, 0, 0, 0, 900),
        (0, 0, 0x0105, 0, 1, 1, 900),
        (1, 1, 2, 1, 6, 3, 600),
        (0, 1, 5, 0, 4, 2, 600),
    ]
    for (presc, interval, timeout, tosel, bit, mm, maxc) in cases:
        await poll_case(env, presc, interval, timeout, tosel, bit, mm, maxc,
                        wren=rng.getrandbits(1), length=rng.choice([0, 0, 1]))
    # EN dropped while waiting: time base stops
    await wr(env, A_POLLCFG, 0x05 | (4 << 16))
    await wr(env, A_POLLTIME, 3 | (6 << 16))
    env.miso_mode = 1
    await start_op(env, 0x77, poll=1)
    await idle(env, 45)
    await wr(env, A_CTRL, 0)
    await idle(env, 80)
    await wr(env, A_CMD, 0x11)
    await wr(env, A_CTRL, 1)
    await wait_idle(env, 400)
    await wr(env, A_RIS, 0xF)
    # random poll parameters
    for _ in range(12):
        await settle(env)
        await set_clkdiv(env, rng.choice([0, 0, 1, 2]), rng.randint(0, 3))
        await poll_case(env, rng.choice([0, 0, 1, 2, 5]), rng.choice([0, 0, 1, 3]),
                        rng.choice([0, 1, 2, 3, 6, 15]), rng.getrandbits(1), rng.randint(0, 7),
                        rng.choice([1, 1, 2, 2, 3, 0]), 500, wren=rng.getrandbits(1),
                        length=rng.choice([0, 0, 2]))


@cocotb.test()
async def test_05_poll_count_saturation(dut):
    env = await setup(dut, 505)
    s = env.s
    await wr(env, A_CTRL, 1)
    await set_clkdiv(env, 0, 0)
    await wr(env, A_CSTIME, 0)
    await wr(env, A_POLLCFG, 0x05)
    await wr(env, A_POLLTIME, 0)
    env.miso_mode = 1
    await start_op(env, 0x01, poll=1)
    for _ in range(11000):
        if s['pcount'] == 255:
            break
        await cycle(env)
    await idle(env, 90)
    await cycle(env, scan=A_POLLSTAT)
    await wr(env, A_CTRL, 1 | 0x100)
    await wait_idle(env, 300, service=False)
    await idle(env, 3)
    env.miso_mode = 0
    await start_op(env, 0x01, poll=1)
    await wait_idle(env, 300)
    await cycle(env, scan=A_POLLSTAT)
    await idle(env, 3)


async def abort_sweep(env, dirw, kmax):
    rng = env.rng
    await wr(env, A_CTRL, 1)
    await set_clkdiv(env, 0, 1)
    await wr(env, A_CSTIME, 1 | (1 << 8) | (2 << 16))
    await wr(env, A_POLLCFG, 0x05 | (2 << 16))
    await wr(env, A_POLLTIME, 1)
    await wr(env, A_IE, 0x3F)
    for k in range(kmax):
        env.miso_mode = 1 if (k % 3 == 0) else 2
        tx = []
        if dirw:
            tx = [rng.getrandbits(8)] if (k % 5 == 0) else [rng.getrandbits(8), rng.getrandbits(8)]
        await start_op(env, 0x9F ^ (k & 0xFF), addrlen=1 + (k & 1), dummy=3, dirw=dirw, poll=1,
                       wren=1 if (k % 4 < 2) else 0, addr=rng.getrandbits(32), length=2, tx=tx,
                       setup_ph=False)
        await idle(env, k)
        await wr(env, A_CTRL, 1 | 0x100, setup_ph=False)
        await wait_idle(env, 400, service=False)
        await idle(env, 2)
        await wr(env, A_RIS, 0xF)
        if dirw and env.s['txf']:
            await wr(env, A_CTRL, 1 | 0x200)
        await drain(env)


@cocotb.test()
async def test_06_abort_sweep_read(dut):
    env = await setup(dut, 606)
    await abort_sweep(env, 0, 110)


@cocotb.test()
async def test_07_abort_sweep_write(dut):
    env = await setup(dut, 707)
    await abort_sweep(env, 1, 110)


@cocotb.test()
async def test_08_stalls(dut):
    env = await setup(dut, 808)
    s = env.s
    await wr(env, A_CTRL, 1)
    await set_clkdiv(env, 0, 0)
    await wr(env, A_IE, 0x02)
    # TX stall with waiting
    await start_op(env, 0x02, addrlen=1, dirw=1, addr=0x00FF10, length=3)
    await idle(env, 110)
    await wr(env, A_TX, 0xA5)
    await idle(env, 30)
    await wr(env, A_TX, 0x3C, setup_ph=False)
    await wr(env, A_TX, 0x81, setup_ph=False)
    await wait_idle(env, 300, service=False)
    # TXSTART gating
    await wr(env, A_FIFOCTL, 3 << 16)
    await start_op(env, 0x02, dirw=1, length=4)
    await idle(env, 10)
    for _ in range(3):
        await wr(env, A_TX, env.rng.getrandbits(8))
        await idle(env, 6)
    await idle(env, 90)
    await wr(env, A_TX, 0x7E)
    await wait_idle(env, 300, service=False)
    # TXSTART does not gate read frames / len 0 write frames
    await start_op(env, 0x05, dirw=0, length=1)
    await wait_idle(env, 200, service=False)
    await start_op(env, 0x06, dirw=1, length=0)
    await wait_idle(env, 200, service=False)
    await drain(env)
    await wr(env, A_FIFOCTL, 0)
    # RX stall with waiting
    await start_op(env, 0x03, addrlen=1, addr=0x112233, length=11)
    await idle(env, 260)
    for _ in range(11):
        await rd(env, A_RX)
        await idle(env, 9)
    await wait_idle(env, 300, service=False)
    await drain(env, extra=True)
    await wr(env, A_ERR, 0x3F)
    # NOSTALL: TX underrun
    await wr(env, A_CTRL, 5)
    await start_op(env, 0x02, dirw=1, length=2, tx=[0x55])
    await wait_idle(env, 300, service=False)
    await idle(env, 3)
    await wr(env, A_ERR, 0x10)
    await wr(env, A_RIS, 0x8)
    # NOSTALL: RX overrun
    await start_op(env, 0x03, length=10)
    await wait_idle(env, 400, service=False)
    await idle(env, 3)
    await drain(env)
    await wr(env, A_ERR, 0x3F)
    await wr(env, A_RIS, 0xF)
    # NOSTALL switched on while waiting in TXWAIT
    await wr(env, A_CTRL, 1)
    await start_op(env, 0x02, dirw=1, length=2)
    await idle(env, 50)
    await wr(env, A_CTRL, 5)
    await wait_idle(env, 200, service=False)
    await wr(env, A_ERR, 0x3F)
    # NOSTALL switched on while waiting in RXWAIT
    await wr(env, A_CTRL, 1)
    await start_op(env, 0x03, length=10)
    await idle(env, 200)
    await wr(env, A_CTRL, 5)
    await wait_idle(env, 200, service=False)
    await drain(env)
    await wr(env, A_ERR, 0x3F)
    await wr(env, A_CTRL, 1)
    # TX pushes on every cycle while the engine pops (overflow together with pop)
    for i in range(8):
        await wr(env, A_TX, 0x30 + i)
    await start_op(env, 0x02, dirw=1, length=12)
    for i in range(110):
        await wr(env, A_TX, (i * 7 + 3) & 0xFF, setup_ph=False)
    await wait_idle(env, 400)
    await wr(env, A_CTRL, 1 | 0x200)
    await wr(env, A_ERR, 0x3F)
    # RX reads on every cycle while the engine pushes (underflow together with push)
    await start_op(env, 0x03, length=6)
    for i in range(130):
        await rd(env, A_RX, setup_ph=False)
    await wait_idle(env, 300)
    await drain(env)
    # flushes during frames
    await start_op(env, 0x02, dirw=1, length=5, tx=[1, 2, 3, 4, 5])
    await idle(env, 30)
    await wr(env, A_CTRL, 1 | 0x200)
    await idle(env, 30)
    for b in (9, 8, 7, 6, 5):
        await wr(env, A_TX, b)
    await wait_idle(env, 400)
    await start_op(env, 0x03, length=9)
    await idle(env, 70)
    await wr(env, A_CTRL, 1 | 0x400)
    await idle(env, 40)
    await wr(env, A_CTRL, 1 | 0x600)
    await wait_idle(env, 400)
    await drain(env)
    assert s is env.s


@cocotb.test()
async def test_09_timing_extremes(dut):
    env = await setup(dut, 909)
    await wr(env, A_CTRL, 1)
    await wr(env, A_IE, 0x0F)
    # long chip-select times
    await wr(env, A_CSTIME, 15 | (15 << 8) | (255 << 16))
    await set_clkdiv(env, 1, 2)
    await start_op(env, 0x05, wren=1, length=1)
    await wait_idle(env, 1200)
    await idle(env, 270)
    await drain(env)
    # deselect time must also hold off the next operation
    await start_op(env, 0x04)
    await wait_idle(env, 400)
    await start_op(env, 0x04)
    await wait_idle(env, 600)
    await settle(env)
    # zero chip-select times, mode 3
    await wr(env, A_CSTIME, 0)
    await wr(env, A_CTRL, 3)
    await set_clkdiv(env, 0, 0)
    await start_op(env, 0xC7, wren=1)
    await wait_idle(env, 300)
    await start_op(env, 0x3B, addrlen=1, dummy=1, addr=0x800001, length=2)
    await wait_idle(env, 400)
    await drain(env)
    # CPOL changed during a frame: active polarity holds while selected
    await start_op(env, 0x3B, addrlen=2, dummy=5, addr=0x7FFFFFFE, length=1)
    await idle(env, 20)
    await wr(env, A_CTRL, 1)
    await wait_idle(env, 400)
    await drain(env)
    await settle(env)
    # very slow clock, aborted
    await set_clkdiv(env, 200, 0)
    await start_op(env, 0xAB)
    await idle(env, 900)
    await wr(env, A_CTRL, 1 | 0x100)
    await wait_idle(env, 1500, service=False)
    await settle(env)
    # divider changed in the middle of a frame
    await set_clkdiv(env, 3, 3)
    await start_op(env, 0x9F, length=2)
    await idle(env, 30)
    await set_clkdiv(env, 1, 3)
    await idle(env, 30)
    await set_clkdiv(env, 0, 3)
    await wait_idle(env, 600)
    await drain(env)
    await settle(env)
    # long data lengths (16-bit REMAIN)
    await set_clkdiv(env, 0, 0)
    await start_op(env, 0x03, addrlen=2, addr=0xDEADBEEF, length=0x1234)
    await wait_idle(env, 450)
    await drain(env)
    await start_op(env, 0x02, addrlen=1, dirw=1, addr=0x00ABCDEF, length=0xFFFF,
                   tx=[0xDE, 0xAD, 0xBE, 0xEF])
    # ADDR/LEN changed during the operation must not affect it
    await wr(env, A_ADDR, 0x11111111)
    await wr(env, A_LEN, 1)
    await wait_idle(env, 400)
    await wr(env, A_CTRL, 1 | 0x200)
    await idle(env, 5)
    await scan_all(env)


@cocotb.test()
async def test_10_reset_mid_operation(dut):
    env = await setup(dut, 1010)
    rng = env.rng
    for k in (0, 3, 17, 40, 77, 120, 200):
        await wr(env, A_CTRL, 3)
        for _ in range(3):
            await rand_config(env, allow_dis=False)
        if env.s['en'] == 0:
            await wr(env, A_CTRL, 1)
        await wr(env, A_IE, 0x3F)
        env.miso_mode = 1
        await start_op(env, 0xD8, addrlen=1, dummy=2, dirw=k & 1, poll=1, wren=1,
                       addr=rng.getrandbits(32), length=3,
                       tx=[rng.getrandbits(8), rng.getrandbits(8), rng.getrandbits(8),
                           rng.getrandbits(8)])
        await idle(env, k)
        await do_reset(env, hold=1 + (k % 3))
        await scan_all(env)
        await idle(env, 5)
        env.miso_mode = 2
    await chaos(env, 1500)


@cocotb.test()
async def test_11_chaos_a(dut):
    env = await setup(dut, 1111)
    await wr(env, A_CTRL, 1)
    await chaos(env, 6000)


@cocotb.test()
async def test_12_chaos_b(dut):
    env = await setup(dut, 1212)
    await wr(env, A_CTRL, 3)
    await set_clkdiv(env, 0, 0)
    await chaos(env, 6000)


@cocotb.test()
async def test_13_chaos_c(dut):
    env = await setup(dut, 1313)
    await wr(env, A_CTRL, 1)
    await set_clkdiv(env, 1, 2)
    await wr(env, A_CSTIME, 0)
    await chaos(env, 6000)
