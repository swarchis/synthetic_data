import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

CLK_NS = 10

S_IDLE, S_SETUP, S_LOW, S_HIGH, S_TXWAIT, S_RXWAIT, S_HOLD = 0, 1, 2, 3, 4, 5, 6
A_NONE, A_BIT, A_HOLD, A_FETCH, A_STORE, A_DATA = 0, 1, 2, 3, 4, 5


class Model:
    """Cycle-accurate reference model written from the specification."""

    def reset(m):
        m.en = 0
        m.cpol = 0
        m.nostall = 0
        m.clkdiv = 3
        m.cstime = 0x00030101
        m.cmd = 0
        m.addr = 0
        m.length = 0
        m.fifoctl = 0
        m.errstat = 0
        m.pollcfg = 0x00100005
        m.polltime = 0x0000000F
        m.wrenop = 6
        m.ie = 0
        m.sticky = 0
        m.pend = 0
        m.irq = 0
        m.seq = 0
        m.abortp = 0
        m.cmd_addr = 0
        m.cmd_len = 0
        m.state = 0
        m.timer = 0
        m.bitcnt = 0
        m.phase = 0
        m.remain = 0
        m.desel = 0
        m.cs_n = 1
        m.pol = 0
        m.fop = 0
        m.txbyte = 0
        m.ftype = 0
        m.txf = []
        m.rxf = []
        m.s1 = 0
        m.s2 = 0
        m.shreg = 0
        m.d1 = 0
        m.d2 = 0
        m.d3 = 0
        m.presc = 0
        m.interval = 0
        m.tocnt = 0
        m.armed = 0
        m.ps_status = 0
        m.ps_count = 0

    def ris(m):
        v = m.sticky
        if m.errstat != 0:
            v |= 2
        if len(m.txf) <= (m.fifoctl & 0xF):
            v |= 0x10
        if len(m.rxf) > ((m.fifoctl >> 8) & 0xF):
            v |= 0x20
        return v

    def status(m):
        txl = len(m.txf)
        rxl = len(m.rxf)
        v = 1 if m.seq != 0 else 0
        if m.cs_n == 0:
            v |= 2
        if m.desel != 0:
            v |= 4
        if m.abortp:
            v |= 8
        v |= m.seq << 4
        if m.armed and m.tocnt == 0:
            v |= 0x80
        v |= m.state << 8
        v |= m.phase << 12
        v |= txl << 16
        v |= rxl << 20
        if txl == 0:
            v |= 1 << 24
        if txl == 8:
            v |= 1 << 25
        if rxl == 0:
            v |= 1 << 26
        if rxl == 8:
            v |= 1 << 27
        return v

    def read(m, paddr):
        i = (paddr >> 2) & 0x3FF
        if i == 0:
            return m.en | (m.cpol << 1) | (m.nostall << 2)
        if i == 1:
            return m.status()
        if i == 2:
            return m.clkdiv
        if i == 3:
            return m.cstime
        if i == 4:
            return m.cmd
        if i == 5:
            return m.addr
        if i == 6:
            return m.length
        if i == 7:
            return m.remain
        if i == 9:
            return m.rxf[0] if m.rxf else 0
        if i == 10:
            return m.fifoctl
        if i == 11:
            return m.errstat
        if i == 12:
            return m.pollcfg
        if i == 13:
            return m.polltime
        if i == 14:
            return m.ps_status | (m.ps_count << 8) | (m.tocnt << 16)
        if i == 15:
            return m.wrenop
        if i == 16:
            return m.ie
        if i == 17:
            return m.ris()
        if i == 18:
            return m.ris() & m.ie
        return 0

    def outputs(m):
        if m.state == S_HIGH:
            sck = 1
        elif m.state == S_LOW:
            sck = 0
        else:
            sck = m.pol
        mosi = 0
        if m.state == S_LOW or m.state == S_HIGH:
            if m.phase == 0:
                mosi = (m.fop >> m.bitcnt) & 1
            elif m.phase == 1:
                mosi = (m.cmd_addr >> m.bitcnt) & 1
            elif m.phase == 3 and m.ftype == 2 and ((m.cmd >> 14) & 1):
                mosi = (m.txbyte >> m.bitcnt) & 1
        return sck, m.cs_n, mosi, m.irq

    def step(m, psel, pen, pwrite, paddr, pwdata, miso):
        idx = (paddr >> 2) & 0x3FF
        acc = (psel == 1) and (pen == 1)
        widx = idx if (acc and pwrite == 1) else -1
        rx_rd = acc and pwrite == 0 and idx == 9
        busy = m.seq != 0
        txlvl = len(m.txf)
        rxlvl = len(m.rxf)
        texp = (m.armed == 1) and (m.tocnt == 0)
        ptick = (m.en == 1) and (m.presc == 0)
        ris_old = m.ris()

        DIV = m.clkdiv & 0xFF
        SDLY = (m.clkdiv >> 8) & 3
        SETUP = m.cstime & 0xF
        HOLDV = (m.cstime >> 8) & 0xF
        DESEL = (m.cstime >> 16) & 0xFF
        addrlen = (m.cmd >> 8) & 3
        dummy = (m.cmd >> 10) & 0xF
        dirw = (m.cmd >> 14) & 1
        TXSTART = (m.fifoctl >> 16) & 0xF
        PRESC = m.polltime & 0xFF
        TOSEL = (m.polltime >> 8) & 1
        TIMEOUT = (m.polltime >> 16) & 0xFFFF
        INTERVAL = (m.pollcfg >> 16) & 0xFF
        PBIT = (m.pollcfg >> 8) & 7

        # ---------------- frame engine ----------------
        st = m.state
        state = m.state
        timer = m.timer
        bitcnt = m.bitcnt
        phase = m.phase
        remain = m.remain
        cs = m.cs_n
        fop = m.fop
        ftype = m.ftype
        txbyte = m.txbyte
        act = A_NONE
        frame_end = False
        rise = False
        tx_pop = False
        rx_push = False
        tx_stall = False
        rx_stall = False
        is_cmd = m.ftype == 2
        wdir = is_cmd and dirw == 1

        if st == S_IDLE:
            req = m.seq in (1, 2, 4)
            lvl_ok = True
            if m.seq == 2 and dirw == 1 and m.cmd_len != 0:
                lvl_ok = txlvl >= TXSTART
            if req and not m.abortp and m.desel == 0 and lvl_ok:
                cs = 0
                state = S_SETUP
                timer = SETUP
                phase = 0
                bitcnt = 7
                ftype = m.seq
                if m.seq == 1:
                    remain = 0
                    fop = m.wrenop
                elif m.seq == 2:
                    remain = m.cmd_len
                    fop = m.cmd & 0xFF
                else:
                    remain = 1
                    fop = m.pollcfg & 0xFF
        elif st == S_SETUP:
            if m.abortp:
                act = A_HOLD
            elif m.timer == 0:
                act = A_BIT
            else:
                timer = m.timer - 1
        elif st == S_LOW:
            if m.timer == 0:
                state = S_HIGH
                timer = DIV
                rise = True
            else:
                timer = m.timer - 1
        elif st == S_HIGH:
            if m.timer != 0:
                timer = m.timer - 1
            elif m.abortp:
                act = A_HOLD
            elif m.bitcnt != 0:
                bitcnt = m.bitcnt - 1
                act = A_BIT
            else:
                ph = m.phase
                if ph == 0 and is_cmd and addrlen in (1, 2):
                    phase = 1
                    bitcnt = 23 if addrlen == 1 else 31
                    act = A_BIT
                elif ph <= 1 and is_cmd and dummy != 0:
                    phase = 2
                    bitcnt = dummy - 1
                    act = A_BIT
                elif ph <= 2:
                    if m.remain != 0:
                        act = A_DATA
                    else:
                        act = A_HOLD
                else:
                    if wdir:
                        remain = (m.remain - 1) & 0xFFFF
                        act = A_HOLD if m.remain == 1 else A_FETCH
                    else:
                        act = A_STORE
        elif st == S_TXWAIT:
            act = A_HOLD if m.abortp else A_FETCH
        elif st == S_RXWAIT:
            act = A_HOLD if m.abortp else A_STORE
        elif st == S_HOLD:
            if m.timer == 0:
                cs = 1
                state = S_IDLE
                frame_end = True
            else:
                timer = m.timer - 1

        if act == A_DATA:
            phase = 3
            if wdir:
                act = A_FETCH
            else:
                bitcnt = 7
                act = A_BIT
        if act == A_FETCH:
            if txlvl > 0:
                tx_pop = True
                txbyte = m.txf[0]
                bitcnt = 7
                act = A_BIT
            else:
                state = S_TXWAIT
                tx_stall = True
                act = A_NONE
        if act == A_STORE:
            if m.ftype == 4:
                remain = (m.remain - 1) & 0xFFFF
                act = A_HOLD
            elif rxlvl < 8:
                rx_push = True
                remain = (m.remain - 1) & 0xFFFF
                if m.remain == 1:
                    act = A_HOLD
                else:
                    bitcnt = 7
                    act = A_BIT
            else:
                state = S_RXWAIT
                rx_stall = True
                act = A_NONE
        if act == A_BIT:
            state = S_LOW
            timer = DIV
        elif act == A_HOLD:
            state = S_HOLD
            timer = HOLDV

        if frame_end:
            n_desel = DESEL
        else:
            n_desel = m.desel - 1 if m.desel != 0 else 0
        n_pol = m.cpol if m.cs_n == 1 else m.pol

        # ---------------- receive path ----------------
        pulses = (rise, m.d1, m.d2, m.d3)
        n_shreg = m.shreg
        if pulses[SDLY]:
            n_shreg = ((m.shreg << 1) | m.s2) & 0xFF

        # ---------------- sequencer ----------------
        end = 0
        n_seq = m.seq
        poll_start = False
        evalp = False
        cmd_acc = (widx == 4) and m.en == 1 and not busy
        if m.seq == 0:
            if cmd_acc:
                n_seq = 1 if (pwdata >> 16) & 1 else 2
        elif m.seq in (1, 2, 4):
            if frame_end:
                if m.abortp:
                    end = 8
                elif m.seq == 1:
                    n_seq = 2
                elif m.seq == 2:
                    if (m.cmd >> 15) & 1:
                        poll_start = True
                        n_seq = 3
                    else:
                        end = 1
                else:
                    evalp = True
                    if ((m.shreg >> PBIT) & 1) == 0:
                        end = 1
                    elif texp:
                        end = 4
                    else:
                        n_seq = 3
            elif m.abortp and st == S_IDLE:
                end = 8
        else:
            if m.abortp:
                end = 8
            elif texp:
                end = 4
            elif m.interval == 0:
                n_seq = 4
        if end:
            n_seq = 0

        n_interval = m.interval
        if n_seq == 3 and m.seq != 3:
            n_interval = INTERVAL
        elif ptick and m.seq == 3 and m.interval != 0:
            n_interval = m.interval - 1

        n_tocnt = m.tocnt
        n_armed = m.armed
        if poll_start:
            n_tocnt = TIMEOUT
            n_armed = 1 if TIMEOUT != 0 else 0
        elif TOSEL == 0:
            if ptick and m.seq in (3, 4) and m.tocnt != 0:
                n_tocnt = m.tocnt - 1
        else:
            if evalp and m.tocnt != 0:
                n_tocnt = m.tocnt - 1

        n_ps_status = m.ps_status
        n_ps_count = m.ps_count
        if evalp:
            n_ps_status = m.shreg
            if m.ps_count != 255:
                n_ps_count = m.ps_count + 1
        if cmd_acc:
            n_ps_count = 0

        n_presc = PRESC if (m.en == 0 or m.presc == 0) else m.presc - 1

        # ---------------- abort / errors / interrupts ----------------
        n_abortp = m.abortp
        if widx == 0 and ((pwdata >> 8) & 1) and busy:
            n_abortp = 1
        n_err = m.errstat
        if widx == 11:
            n_err &= ~(pwdata & 0x3F)
        if widx == 4:
            if busy:
                n_err |= 1
            if m.en == 0:
                n_err |= 2
        if widx == 8 and txlvl == 8:
            n_err |= 4
        if rx_rd and rxlvl == 0:
            n_err |= 8
        if tx_stall and m.nostall:
            n_err |= 0x10
            n_abortp = 1
        if rx_stall and m.nostall:
            n_err |= 0x20
            n_abortp = 1
        if end:
            n_abortp = 0

        n_sticky = m.sticky
        if widx == 17:
            n_sticky &= ~(pwdata & 0xD)
        n_sticky |= m.pend
        n_pend = end
        n_irq = 1 if (ris_old & m.ie) != 0 else 0

        # ---------------- FIFOs ----------------
        ntx = list(m.txf)
        if tx_pop:
            ntx.pop(0)
        if widx == 8 and txlvl < 8:
            ntx.append(pwdata & 0xFF)
        if widx == 0 and ((pwdata >> 9) & 1):
            ntx = []
        nrx = list(m.rxf)
        if rx_rd and rxlvl > 0:
            nrx.pop(0)
        if rx_push:
            nrx.append(m.shreg)
        if widx == 0 and ((pwdata >> 10) & 1):
            nrx = []

        # ---------------- register writes ----------------
        if widx == 0:
            m.en = pwdata & 1
            m.cpol = (pwdata >> 1) & 1
            m.nostall = (pwdata >> 2) & 1
        elif widx == 2:
            m.clkdiv = pwdata & 0x3FF
        elif widx == 3:
            m.cstime = pwdata & 0x00FF0F0F
        elif widx == 5:
            new_addr = pwdata & 0xFFFFFFFF
        elif widx == 6:
            new_len = pwdata & 0xFFFF
        elif widx == 10:
            m.fifoctl = pwdata & 0x000F0F0F
        elif widx == 12:
            m.pollcfg = pwdata & 0x00FF07FF
        elif widx == 13:
            m.polltime = pwdata & 0xFFFF01FF
        elif widx == 15:
            m.wrenop = pwdata & 0xFF
        elif widx == 16:
            m.ie = pwdata & 0x3F
        if cmd_acc:
            m.cmd = pwdata & 0x1FFFF
            m.cmd_addr = m.addr
            m.cmd_len = m.length
        if widx == 5:
            m.addr = new_addr
        if widx == 6:
            m.length = new_len

        # ---------------- commit ----------------
        m.state = state
        m.timer = timer
        m.bitcnt = bitcnt
        m.phase = phase
        m.remain = remain
        m.cs_n = cs
        m.fop = fop
        m.ftype = ftype
        m.txbyte = txbyte
        m.desel = n_desel
        m.pol = n_pol
        m.shreg = n_shreg
        m.d3 = m.d2
        m.d2 = m.d1
        m.d1 = rise
        m.s2 = m.s1
        m.s1 = miso
        m.seq = n_seq
        m.interval = n_interval
        m.tocnt = n_tocnt
        m.armed = n_armed
        m.ps_status = n_ps_status
        m.ps_count = n_ps_count
        m.presc = n_presc
        m.abortp = n_abortp
        m.errstat = n_err
        m.sticky = n_sticky
        m.pend = n_pend
        m.irq = n_irq
        m.txf = ntx
        m.rxf = nrx


class Env:
    pass


OBS = [0x00, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x1C, 0x20, 0x24, 0x24, 0x28,
       0x2C, 0x2C, 0x30, 0x34, 0x38, 0x38, 0x3C, 0x40, 0x44, 0x44, 0x48]


def check(e):
    dut = e.dut
    m = e.m
    sck, cs, mosi, irq = m.outputs()
    where = "cycle " + str(e.cyc)
    g = int(dut.cs_n_o.value)
    assert g == cs, where + ": cs_n_o got " + str(g) + " exp " + str(cs)
    g = int(dut.sck_o.value)
    assert g == sck, where + ": sck_o got " + str(g) + " exp " + str(sck)
    g = int(dut.mosi_o.value)
    assert g == mosi, where + ": mosi_o got " + str(g) + " exp " + str(mosi)
    g = int(dut.IRQ.value)
    assert g == irq, where + ": IRQ got " + str(g) + " exp " + str(irq)
    g = int(dut.PREADY.value)
    assert g == 1, where + ": PREADY not 1"
    exp = m.read(e.d[3])
    g = int(dut.PRDATA.value)
    assert g == exp, (where + ": PRDATA @" + hex(e.d[3] & 0xFFC) + " got " + hex(g)
                      + " exp " + hex(exp))


async def bring_up(dut, seed):
    e = Env()
    e.dut = dut
    e.m = Model()
    e.m.reset()
    e.rng = random.Random(seed)
    e.miso_mode = 'r'
    e.cyc = 0
    e.d = [0, 0, 0, 0, 0, 0]
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await FallingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    check(e)
    await FallingEdge(dut.PCLK)
    check(e)
    dut.PRESETn.value = 1
    return e


async def do_reset(e, hold=2):
    dut = e.dut
    dut.PRESETn.value = 0
    await Timer(2, "ns")
    e.m.reset()
    check(e)
    for _ in range(hold):
        await FallingEdge(dut.PCLK)
        check(e)
    dut.PRESETn.value = 1


def obs_addr(e):
    r = e.rng.random()
    if r < 0.35:
        return 0x04
    if r < 0.92:
        return e.rng.choice(OBS)
    return e.rng.randrange(0, 0x400) * 4


async def tick(e, psel=0, pen=0, pwrite=0, paddr=None, pwdata=0):
    dut = e.dut
    rng = e.rng
    if paddr is None:
        paddr = obs_addr(e)
    full = (paddr & 0xFFC) | (rng.getrandbits(20) << 12) | rng.getrandbits(2)
    pwdata &= 0xFFFFFFFF
    if e.miso_mode == 'r':
        miso = rng.getrandbits(1)
    else:
        miso = e.miso_mode
    d = e.d
    if d[0] != psel:
        dut.PSEL.value = psel
        d[0] = psel
    if d[1] != pen:
        dut.PENABLE.value = pen
        d[1] = pen
    if d[2] != pwrite:
        dut.PWRITE.value = pwrite
        d[2] = pwrite
    if d[3] != full:
        dut.PADDR.value = full
        d[3] = full
    if d[4] != pwdata:
        dut.PWDATA.value = pwdata
        d[4] = pwdata
    if d[5] != miso:
        dut.miso_i.value = miso
        d[5] = miso
    await FallingEdge(dut.PCLK)
    e.m.step(psel, pen, pwrite, full, pwdata, miso)
    e.cyc += 1
    check(e)


async def wr(e, addr, data):
    await tick(e, 1, 1, 1, addr, data)


async def wr2(e, addr, data):
    await tick(e, 1, 0, 1, addr, data)
    await tick(e, 1, 1, 1, addr, data)


async def rd(e, addr):
    await tick(e, 1, 0, 0, addr)
    await tick(e, 1, 1, 0, addr)


async def idle(e, n=1):
    for _ in range(n):
        await tick(e)


async def sweep(e):
    for off in range(0, 0x50, 4):
        await tick(e, paddr=off)


def ctrl_val(e, extra=0):
    m = e.m
    return m.en | (m.cpol << 1) | (m.nostall << 2) | extra


async def set_ctrl(e, en=1, cpol=0, nostall=0, extra=0):
    await wr(e, 0x00, en | (cpol << 1) | (nostall << 2) | extra)


async def set_timing(e, div, sdly, setup, hold, desel):
    await wr(e, 0x0C, setup | (hold << 8) | (desel << 16))
    await wr(e, 0x08, div | (sdly << 8))


def cmdword(op, addrlen=0, dummy=0, dirw=0, poll=0, wren=0):
    return ((op & 0xFF) | (addrlen << 8) | (dummy << 10) | (dirw << 14)
            | (poll << 15) | (wren << 16))


async def start_op(e, cw, addr=0, length=0):
    await wr(e, 0x14, addr)
    await wr(e, 0x18, length)
    await wr(e, 0x10, cw)


async def service(e, limit, ptx=0.0, prx=0.0):
    n = 0
    while e.m.seq != 0 and n < limit:
        r = e.rng.random()
        if r < prx and len(e.m.rxf) > 0:
            await tick(e, 1, 1, 0, 0x24)
        elif r < prx + ptx:
            await wr(e, 0x20, e.rng.getrandbits(8))
        else:
            await tick(e)
        n += 1


async def wait_idle(e, limit):
    n = 0
    while e.m.seq != 0 and n < limit:
        await tick(e)
        n += 1
    assert e.m.seq == 0, "operation did not end"


async def finish(e, limit=3000, ptx=0.0, prx=0.0):
    await service(e, limit, ptx, prx)
    if e.m.seq != 0:
        await wr(e, 0x00, ctrl_val(e, 0x100))
        await wait_idle(e, 5000)
    await idle(e, 3)


async def hammer(e, addr, data, extra=4, limit=3000):
    n = 0
    while e.m.seq != 0 and n < limit:
        await wr(e, addr, data)
        n += 1
    for _ in range(extra):
        await wr(e, addr, data)


async def clear(e):
    await wr(e, 0x44, 0xD)
    await wr(e, 0x2C, 0x3F)


async def drain_rx(e):
    n = 0
    while e.m.rxf and n < 10:
        await tick(e, 1, 1, 0, 0x24)
        n += 1


# ---------------------------------------------------------------------------


@cocotb.test()
async def test_reset_and_registers(dut):
    e = await bring_up(dut, 11)
    await sweep(e)
    await idle(e, 5)
    for p in (0xFFFFFFFF, 0xAAAAAAAA, 0x55555555, 0x00000000, 0x12345678):
        for off in range(0x04, 0x60, 4):
            await wr(e, off, p)
        await sweep(e)
        await idle(e, 2)
    for off in (0x4C, 0x50, 0x7C, 0x80, 0x100, 0x104, 0x108, 0x10C, 0x114, 0x118,
                0x128, 0x130, 0x134, 0x13C, 0x140, 0x200, 0x408, 0x410, 0x440,
                0x800, 0x80C, 0x814, 0xFFC, 0xC28, 0x230, 0x23C):
        await wr(e, off, 0xEDCBA987)
        await idle(e, 1)
    await sweep(e)
    await wr(e, 0x2C, 0xFFFFFFFF)
    await wr(e, 0x00, 0xFFFFF8FE)
    await sweep(e)
    await wr(e, 0x00, 0x00000006)
    await sweep(e)
    await wr(e, 0x00, 0x00000000)
    # non-transfers must not write / pop
    for off in range(0x00, 0x4C, 4):
        await tick(e, 1, 0, 1, off, 0xA5A5A5A5)
        await tick(e, 0, 1, 1, off, 0x5A5A5A5A)
        await tick(e, 0, 0, 1, off, 0xFFFFFFFF)
    await tick(e, 0, 1, 0, 0x24)
    await tick(e, 1, 0, 0, 0x24)
    await sweep(e)
    # read transfers of every register: only RXDATA has a side effect
    for off in range(0x00, 0x60, 4):
        if off != 0x24:
            await rd(e, off)
    await sweep(e)
    await rd(e, 0x24)
    await sweep(e)
    await wr2(e, 0x40, 0x3F)
    await idle(e, 3)
    await do_reset(e, 2)
    await sweep(e)
    await idle(e, 4)


@cocotb.test()
async def test_basic_frames(dut):
    e = await bring_up(dut, 22)
    rng = e.rng
    timings = [(3, 0, 1, 1, 3, 0), (0, 0, 0, 0, 0, 0), (0, 1, 0, 0, 0, 1),
               (0, 2, 1, 0, 1, 0), (0, 3, 0, 1, 0, 1), (1, 1, 2, 3, 5, 1),
               (2, 3, 3, 0, 1, 0), (5, 2, 1, 2, 0, 1), (1, 0, 0, 1, 2, 0)]
    first = True
    for (div, sdly, su, ho, de, cpol) in timings:
        await set_ctrl(e, 1, cpol, 0)
        if not first:
            await set_timing(e, div, sdly, su, ho, de)
        first = False
        await idle(e, 2)
        ops = [
            (cmdword(0x9F), 0, 0),
            (cmdword(0x03, 1), 0xA5C3F00F, 0),
            (cmdword(0x13, 2), rng.getrandbits(32), 0),
            (cmdword(0xFF, 3, 1), rng.getrandbits(32), 0),
            (cmdword(0x0B, 0, 15), rng.getrandbits(32), 3),
            (cmdword(0x6B, 1, 8), rng.getrandbits(32), 2),
            (cmdword(0x02, 1, 0, 1), rng.getrandbits(32), 3),
            (cmdword(0x32, 2, 0, 1, 0, 1), rng.getrandbits(32), 2),
            (cmdword(0x05), 0, 9),
            (cmdword(rng.getrandbits(8), 0, 0, 0, 0, 1), 0, 0),
        ]
        for cw, addr, ln in ops:
            if (cw >> 14) & 1:
                for _ in range(ln):
                    await wr(e, 0x20, rng.getrandbits(8))
            await start_op(e, cw, addr, ln)
            await finish(e, 4000, 0.0, 0.3)
            await drain_rx(e)
            await idle(e, 2)
        await sweep(e)
        await clear(e)

    # mid-frame register changes
    await set_ctrl(e, 1, 0, 0)
    await set_timing(e, 1, 1, 1, 1, 2)
    await idle(e, 3)
    await start_op(e, cmdword(0x3B, 2, 15), 0x12345678, 2)
    await idle(e, 5)
    await wr(e, 0x14, 0xFEDCBA98)
    await wr(e, 0x18, 7)
    await idle(e, 3)
    await set_ctrl(e, 1, 1, 0)
    await idle(e, 4)
    await wr(e, 0x08, 0 | (1 << 8))
    await idle(e, 6)
    await wr(e, 0x0C, 2 | (2 << 8) | (4 << 16))
    await finish(e, 3000, 0.0, 0.3)
    await drain_rx(e)
    await sweep(e)
    await wr(e, 0x10, cmdword(0x77, 1, 0))
    await finish(e, 3000)
    for dly in range(0, 5):
        await wr(e, 0x10, cmdword(0x11, 0, 0, 0, 0, 1))
        await idle(e, dly)
        await wr(e, 0x3C, rng.getrandbits(8))
        await finish(e, 1000)
    # CTRL.EN cleared during a running operation does not stop it
    await wr(e, 0x10, cmdword(0x5A, 1, 3))
    await idle(e, 4)
    await set_ctrl(e, 0, 1, 0)
    await finish(e, 1000)
    await wr(e, 0x10, cmdword(0x5B))
    await idle(e, 3)
    await set_ctrl(e, 1, 0, 0)
    await sweep(e)


@cocotb.test()
async def test_fifo_errors_irq(dut):
    e = await bring_up(dut, 33)
    rng = e.rng
    await wr(e, 0x40, 0x10)
    for thr in (0, 3, 7, 8, 15):
        await wr(e, 0x28, thr)
        for _ in range(10):
            await wr(e, 0x20, rng.getrandbits(8))
            await idle(e, 1)
        await idle(e, 2)
        await wr(e, 0x00, 0x200)
        await idle(e, 2)
    await wr(e, 0x40, 0x02)
    await idle(e, 2)
    await rd(e, 0x24)
    await idle(e, 2)
    await wr(e, 0x2C, 0x04)
    await idle(e, 2)
    await wr(e, 0x2C, 0x08)
    await idle(e, 2)

    await set_ctrl(e, 1, 0, 0)
    await set_timing(e, 0, 0, 0, 0, 0)
    await idle(e, 3)
    for thr in (0, 3, 7, 8, 12):
        await wr(e, 0x28, thr << 8)
        await wr(e, 0x40, 0x20)
        await start_op(e, cmdword(0x03), 0, 10)
        await service(e, 220)
        n = 0
        while (e.m.seq != 0 or e.m.rxf) and n < 80:
            await rd(e, 0x24)
            await idle(e, rng.randint(0, 4))
            n += 1
        await finish(e, 100)
    await wr(e, 0x28, 0)
    await wr(e, 0x40, 0x3F)

    # push and pop on the same edge
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 20)
    n = 0
    while e.m.seq != 0 and n < 800:
        await wr(e, 0x20, rng.getrandbits(8))
        n += 1
    await finish(e, 100)
    await wr(e, 0x00, ctrl_val(e, 0x600))
    await start_op(e, cmdword(0x03), 0, 20)
    n = 0
    while e.m.seq != 0 and n < 800:
        await tick(e, 1, 1, 0, 0x24)
        n += 1
    await finish(e, 100)
    await clear(e)

    # flushes during operations
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 30)
    n = 0
    while e.m.seq != 0 and n < 1500:
        if n % 5 == 4:
            await wr(e, 0x00, ctrl_val(e, 0x200))
        elif rng.random() < 0.7:
            await wr(e, 0x20, rng.getrandbits(8))
        else:
            await tick(e)
        n += 1
    await finish(e, 100)
    await start_op(e, cmdword(0x03), 0, 30)
    n = 0
    while e.m.seq != 0 and n < 1500:
        if n % 5 == 4:
            await wr(e, 0x00, ctrl_val(e, 0x400))
        elif rng.random() < 0.2:
            await tick(e, 1, 1, 0, 0x24)
        else:
            await tick(e)
        n += 1
    await finish(e, 100)
    await wr(e, 0x00, ctrl_val(e, 0x600))
    await clear(e)

    # TX start level
    await wr(e, 0x28, 3 << 16)
    await start_op(e, cmdword(0x02, 1, 0, 1), 0x00ABCDEF, 5)
    for _ in range(5):
        await idle(e, 6)
        await wr(e, 0x20, rng.getrandbits(8))
    await finish(e, 1500, 0.2, 0.0)
    await start_op(e, cmdword(0x03), 0, 2)
    await finish(e, 500, 0.0, 0.5)
    await drain_rx(e)
    await start_op(e, cmdword(0x04, 0, 0, 1), 0, 0)
    await finish(e, 500)
    await wr(e, 0x28, 9 << 16)
    for _ in range(8):
        await wr(e, 0x20, rng.getrandbits(8))
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 1)
    await service(e, 60)
    await finish(e, 10)
    await wr(e, 0x28, 0)
    await wr(e, 0x00, ctrl_val(e, 0x600))
    await clear(e)

    # waiting with an empty TX FIFO, slow feeding
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 3)
    await service(e, 50)
    for _ in range(3):
        await wr(e, 0x20, rng.getrandbits(8))
        await idle(e, 30)
    await finish(e, 200)

    # NOSTALL
    await set_ctrl(e, 1, 0, 1)
    await wr(e, 0x20, 0x81)
    await wr(e, 0x20, 0x7E)
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 2)
    await finish(e, 500)
    await sweep(e)
    await wr(e, 0x20, 0xC3)
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 3)
    await finish(e, 500)
    await sweep(e)
    await wr(e, 0x20, 0x3C)
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 3)
    await hammer(e, 0x2C, 0x3F)
    await idle(e, 3)
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 2)
    await finish(e, 500)
    await start_op(e, cmdword(0x03), 0, 9)
    await finish(e, 800)
    await sweep(e)
    await start_op(e, cmdword(0x03), 0, 2)
    await hammer(e, 0x2C, 0x3F)
    await idle(e, 3)
    await set_ctrl(e, 1, 0, 0)
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 2)
    await service(e, 60)
    await set_ctrl(e, 1, 0, 1)
    await finish(e, 300)
    await set_ctrl(e, 1, 0, 0)
    await start_op(e, cmdword(0x03), 0, 1)
    await service(e, 60)
    await set_ctrl(e, 1, 0, 1)
    await finish(e, 300)
    await set_ctrl(e, 1, 0, 0)
    await sweep(e)

    # remaining error sources
    await start_op(e, cmdword(0x0B, 1, 15), 0, 0)
    await idle(e, 3)
    await wr(e, 0x10, cmdword(0xEE, 2, 3, 1, 1, 1))
    await idle(e, 2)
    await tick(e, paddr=0x10)
    await wr(e, 0x2C, 0x01)
    await set_ctrl(e, 0, 0, 0)
    await wr(e, 0x10, cmdword(0xDD))
    await finish(e, 600)
    await wr(e, 0x10, cmdword(0xCC))
    await idle(e, 5)
    await set_ctrl(e, 1, 0, 0)
    await wr(e, 0x00, ctrl_val(e, 0x600))
    for _ in range(9):
        await wr(e, 0x20, rng.getrandbits(8))
    await rd(e, 0x24)
    await sweep(e)
    for ie in (1, 2, 4, 8, 16, 32, 0x3F, 0):
        await wr(e, 0x40, ie)
        await idle(e, 2)
    await wr(e, 0x40, 0x02)
    for b in range(6):
        await wr(e, 0x2C, (1 << b) | 0xFFFFFFC0)
        await tick(e, paddr=0x2C)
        await tick(e, paddr=0x44)
    await wr(e, 0x44, 0xFFFFFFFF)
    await sweep(e)


async def abort_sweep(e, cw, dmax, pre=(), flush=0):
    for d in range(dmax):
        if flush:
            await wr(e, 0x00, ctrl_val(e, flush))
        for a, v in pre:
            await wr(e, a, v)
        await wr(e, 0x10, cw)
        await idle(e, d)
        await wr(e, 0x00, ctrl_val(e, 0x100))
        await wait_idle(e, 3000)
        await idle(e, 3)
        if d % 2:
            await wr(e, 0x44, 0xD)


@cocotb.test()
async def test_abort(dut):
    e = await bring_up(dut, 44)
    await set_ctrl(e, 1, 0, 0)
    # abort while idle does nothing
    await wr(e, 0x00, 0x101)
    await sweep(e)
    # A: WREN + command + polling that never completes
    await set_timing(e, 0, 1, 1, 1, 2)
    await wr(e, 0x30, (2 << 16) | (0 << 8) | 0x05)
    await wr(e, 0x34, 0x00000001)
    await wr(e, 0x14, 0x00C0FFEE)
    await wr(e, 0x18, 1)
    e.miso_mode = 1
    await abort_sweep(e, cmdword(0xD8, 0, 2, 0, 1, 1), 125, (), 0x400)
    # E: completes DONE at first poll
    e.miso_mode = 0
    await abort_sweep(e, cmdword(0x06, 0, 0, 0, 1, 0), 70, (), 0x400)
    # F: timeouts
    e.miso_mode = 1
    await wr(e, 0x30, (3 << 16) | (0 << 8) | 0x05)
    await wr(e, 0x34, (40 << 16) | 0)
    await abort_sweep(e, cmdword(0x06, 0, 0, 0, 1, 0), 70, (), 0x400)
    await wr(e, 0x34, (1 << 16) | (1 << 8) | 0)
    await abort_sweep(e, cmdword(0x06, 0, 0, 0, 1, 0), 70, (), 0x400)
    await sweep(e)
    # plain command, covers abort on the DONE edge
    e.miso_mode = 'r'
    await abort_sweep(e, cmdword(0xA7), 28, (), 0)
    # B: TXWAIT
    await set_ctrl(e, 1, 1, 0)
    await set_timing(e, 1, 0, 1, 1, 1)
    await wr(e, 0x18, 2)
    await abort_sweep(e, cmdword(0x02, 0, 0, 1), 45, (), 0x200)
    await abort_sweep(e, cmdword(0x02, 0, 0, 1), 80, ((0x20, 0x9D),), 0x200)
    await wr(e, 0x00, ctrl_val(e, 0x600))
    # C: RXWAIT
    await set_ctrl(e, 1, 0, 0)
    await set_timing(e, 0, 0, 1, 1, 1)
    await idle(e, 3)
    await start_op(e, cmdword(0x03), 0, 8)
    await finish(e, 500)
    await wr(e, 0x18, 2)
    await abort_sweep(e, cmdword(0x03), 45, (), 0)
    await wr(e, 0x00, ctrl_val(e, 0x600))
    # D: start level never met
    await wr(e, 0x28, 9 << 16)
    await wr(e, 0x18, 1)
    await abort_sweep(e, cmdword(0x02, 0, 0, 1), 6, (), 0)
    await wr(e, 0x0C, 1 | (1 << 8) | (10 << 16))
    for d in range(15):
        await wr(e, 0x10, cmdword(0x66))
        print("DBG d", d, "model seq", e.m.seq, "model rxf", len(e.m.rxf), "LEN", hex(e.m.len) if hasattr(e.m,'len') else '?')
        n_ = 0
        while e.m.seq != 0 and n_ < 500:
            await tick(e); n_ += 1
        print("DBG after wait d", d, "seq", e.m.seq, "rxf", len(e.m.rxf), "DUT st", int(e.dut.u_engine.st.value), "DUT rxcount", int(e.dut.u_rxfifo.count.value), "DUT seq", int(e.dut.u_seq.seq.value), "len_r", int(e.dut.u_seq.len_r.value), "dir", int(e.dut.u_seq.cmd_r.value)>>14&1)
        await wait_idle(e, 500)
        await wr(e, 0x10, cmdword(0x02, 0, 0, 1))
        await idle(e, d)
        await wr(e, 0x00, ctrl_val(e, 0x100))
        await wait_idle(e, 500)
        await idle(e, 3)
    await wr(e, 0x28, 0)
    # abort during deselect wait of a startable frame
    for d in range(14):
        await wr(e, 0x10, cmdword(0x66))
        await wait_idle(e, 500)
        await wr(e, 0x10, cmdword(0x67, 0, 0, 0, 0, 1))
        await idle(e, d)
        await wr(e, 0x00, ctrl_val(e, 0x100))
        await wait_idle(e, 500)
        await idle(e, 3)
    # abort written together with EN = 0
    await wr(e, 0x10, cmdword(0x0B, 1, 15))
    await idle(e, 9)
    await wr(e, 0x00, 0x100)
    await wait_idle(e, 500)
    await idle(e, 4)
    await set_ctrl(e, 1, 0, 0)
    # abort hammer: the frame never happens
    await wr(e, 0x10, cmdword(0x99))
    await hammer(e, 0x00, 0x101)
    await idle(e, 3)
    # RIS clear hammer over DONE / ABORTED / TIMEOUT
    await wr(e, 0x40, 0x0D)
    await wr(e, 0x10, cmdword(0x99))
    await hammer(e, 0x44, 0xD)
    await idle(e, 3)
    await wr(e, 0x10, cmdword(0x99, 1, 4))
    await idle(e, 7)
    await wr(e, 0x00, ctrl_val(e, 0x100))
    await hammer(e, 0x44, 0xD)
    await idle(e, 3)
    e.miso_mode = 1
    await wr(e, 0x0C, 0)
    await wr(e, 0x30, (1 << 16) | (0 << 8) | 0x05)
    await wr(e, 0x34, (3 << 16) | 0)
    await wr(e, 0x10, cmdword(0x99, 0, 0, 0, 1))
    await hammer(e, 0x44, 0xD)
    await idle(e, 3)
    await wr(e, 0x10, cmdword(0x99, 0, 0, 0, 1))
    await finish(e, 1000)
    await sweep(e)
    for v in (0x1, 0x4, 0x8):
        await wr(e, 0x44, v)
        await tick(e, paddr=0x44)
        await tick(e, paddr=0x48)
    await sweep(e)


@cocotb.test()
async def test_polling(dut):
    e = await bring_up(dut, 55)
    rng = e.rng
    await set_ctrl(e, 1, 0, 0)
    await wr(e, 0x40, 0x0D)
    # reset poll configuration
    await wr(e, 0x10, cmdword(0x01, 0, 0, 0, 1))
    await finish(e, 3000)
    await sweep(e)
    combos = [(0, 0, 0, 0, 0, 'r', 0, 0), (0, 1, 0, 5, 7, 'r', 0, 1),
              (1, 2, 0, 30, 3, 1, 0, 0), (2, 3, 1, 2, 6, 1, 1, 2),
              (0, 0, 1, 1, 0, 1, 0, 3), (3, 1, 1, 3, 5, 'r', 0, 0),
              (0, 2, 0, 100, 1, 1, 2, 1), (1, 0, 0, 1, 2, 1, 0, 0),
              (0, 5, 1, 0, 4, 'r', 0, 2), (4, 2, 0, 60, 0, 0, 1, 0),
              (0, 0, 1, 4, 7, 1, 0, 0), (2, 1, 0, 9, 1, 'r', 0, 0)]
    for (presc, interval, tosel, timeout, pbit, miso, div, sdly) in combos:
        e.miso_mode = miso
        await wr(e, 0x30, (interval << 16) | (pbit << 8) | rng.getrandbits(8))
        await wr(e, 0x34, (timeout << 16) | (tosel << 8) | presc)
        await set_timing(e, div, sdly, 1, 0, 1)
        await wr(e, 0x10, cmdword(rng.getrandbits(8), 0, 0, 0, 1))
        await finish(e, 2500)
        await start_op(e, cmdword(0x05, 0, 0, 0, 1, 1), 0, 1)
        await finish(e, 2500, 0.0, 0.5)
        await drain_rx(e)
        await sweep(e)
        await wr(e, 0x44, 0xD)

    # EN = 0 freezes the poll time base
    e.miso_mode = 1
    await set_timing(e, 0, 0, 1, 1, 1)
    await wr(e, 0x30, (5 << 16) | (0 << 8) | 0x05)
    await wr(e, 0x34, 0x00000002)
    await wr(e, 0x10, cmdword(0x20, 0, 0, 0, 1))
    n = 0
    while e.m.seq != 3 and n < 500:
        await tick(e)
        n += 1
    await idle(e, 2)
    await set_ctrl(e, 0, 0, 0)
    await idle(e, 40)
    await set_ctrl(e, 1, 0, 0)
    n = 0
    while e.m.seq != 4 and n < 500:
        await tick(e)
        n += 1
    await idle(e, 3)
    await wr(e, 0x30, (5 << 16) | (0 << 8) | 0xA5)
    await idle(e, 60)
    await finish(e, 10)
    await sweep(e)

    # TEXP persists, then clears at the next poll sequence
    await wr(e, 0x30, (1 << 16) | (0 << 8) | 0x05)
    await wr(e, 0x34, (3 << 16) | 0)
    await wr(e, 0x10, cmdword(0x21, 0, 0, 0, 1))
    await finish(e, 1500)
    await sweep(e)
    await wr(e, 0x10, cmdword(0x22))
    await finish(e, 500)
    await sweep(e)
    e.miso_mode = 0
    await wr(e, 0x34, 0)
    await wr(e, 0x10, cmdword(0x23, 0, 0, 0, 1))
    await finish(e, 1500)
    await sweep(e)

    # COUNT saturation
    e.miso_mode = 1
    await set_timing(e, 0, 0, 0, 0, 0)
    await wr(e, 0x30, (0 << 16) | (7 << 8) | 0x05)
    await wr(e, 0x34, 0)
    await wr(e, 0x10, cmdword(0x24, 0, 0, 0, 1))
    await service(e, 10200)
    await finish(e, 10)
    await sweep(e)
    e.miso_mode = 'r'
    await wr(e, 0x10, cmdword(0x25))
    await idle(e, 2)
    await tick(e, paddr=0x38)
    await finish(e, 500)
    await sweep(e)


@cocotb.test()
async def test_large_values(dut):
    e = await bring_up(dut, 66)
    await set_ctrl(e, 1, 0, 0)
    await set_timing(e, 255, 1, 15, 15, 255)
    await wr(e, 0x10, cmdword(0xA5))
    await finish(e, 6000)
    await set_timing(e, 0x80, 2, 0, 0, 0)
    await wr(e, 0x10, cmdword(0x3C))
    await finish(e, 4000)
    await set_timing(e, 0, 0, 10, 5, 0x90)
    await wr(e, 0x10, cmdword(0x12, 0, 0, 0, 0, 1))
    await finish(e, 1500)
    e.miso_mode = 0
    await wr(e, 0x30, (0 << 16) | (3 << 8) | 0x05)
    await wr(e, 0x34, 0)
    await set_timing(e, 0, 0, 15, 15, 255)
    await wr(e, 0x10, cmdword(0x13, 0, 0, 0, 1, 1))
    await finish(e, 2500)
    await sweep(e)
    e.miso_mode = 'r'
    await set_timing(e, 0, 0, 0, 0, 0)
    await idle(e, 300)
    await start_op(e, cmdword(0x03), 0, 0x0103)
    await finish(e, 9000, 0.0, 0.6)
    await drain_rx(e)
    await sweep(e)
    await start_op(e, cmdword(0x02, 0, 0, 1), 0, 0x0102)
    await finish(e, 9000, 0.5, 0.0)
    await wr(e, 0x00, ctrl_val(e, 0x600))
    await wr(e, 0x2C, 0x3F)
    await sweep(e)
    e.miso_mode = 1
    await wr(e, 0x30, (255 << 16) | (6 << 8) | 0x05)
    await wr(e, 0x34, (0x0102 << 16) | 0)
    await wr(e, 0x10, cmdword(0x14, 0, 0, 0, 1))
    await finish(e, 3000)
    await sweep(e)
    await wr(e, 0x30, (1 << 16) | (6 << 8) | 0x05)
    await wr(e, 0x34, (2 << 16) | 255)
    await wr(e, 0x10, cmdword(0x15, 0, 0, 0, 1))
    await finish(e, 3000)
    await sweep(e)


REGS = ['ctrl', 'clkdiv', 'cstime', 'cmd', 'addr', 'len', 'tx', 'rx', 'fifoctl',
        'err', 'pollcfg', 'polltime', 'wrenop', 'ie', 'ris', 'unm', 'read']


async def random_run(e, ncyc, with_reset):
    rng = e.rng
    m = e.m
    await wr(e, 0x00, 1)
    busy_run = 0
    quiet = 0
    i = 0
    while i < ncyc:
        i += 1
        if m.seq != 0:
            busy_run += 1
        else:
            busy_run = 0
        if m.seq == 0 and m.cs_n == 1:
            quiet += 1
        else:
            quiet = 0
        if with_reset and rng.random() < 0.0008:
            await do_reset(e, rng.randint(1, 3))
            await wr(e, 0x00, 1)
            continue
        if busy_run > 300:
            busy_run = 200
            await wr(e, 0x00, ctrl_val(e, 0x100))
            continue
        if rng.random() < 0.5:
            await tick(e)
            continue
        style = rng.random()
        if style < 0.8:
            psel, pen = 1, 1
        elif style < 0.9:
            psel, pen = 1, 0
        else:
            psel, pen = 0, 1
        is_idle = m.seq == 0
        wbusy = (m.seq != 0) and ((m.cmd >> 14) & 1)
        weights = [6, 3, 3, 25 if is_idle else 3, 3, 4, 25 if wbusy else 6, 12,
                   3, 3, 3, 3, 2, 3, 4, 2, 4]
        k = rng.choices(REGS, weights)[0]
        junk = rng.getrandbits(32)
        if k == 'ctrl':
            v = junk & 0xFFFFF8F8
            if rng.random() < 0.9:
                v |= 1
            if rng.random() < 0.5:
                v |= 2
            if rng.random() < 0.2:
                v |= 4
            if rng.random() < 0.1:
                v |= 0x100
            if rng.random() < 0.06:
                v |= 0x200
            if rng.random() < 0.06:
                v |= 0x400
            await tick(e, psel, pen, 1, 0x00, v)
        elif k == 'clkdiv':
            div = rng.choice([0, 0, 0, 1, 1, 2, 3])
            if quiet < 8:
                sdly = (m.clkdiv >> 8) & 3
            else:
                sdly = rng.randrange(4)
            await tick(e, psel, pen, 1, 0x08, (junk & 0xFFFFFC00) | (sdly << 8) | div)
        elif k == 'cstime':
            v = rng.randrange(4) | (rng.randrange(4) << 8) | (rng.randrange(6) << 16)
            await tick(e, psel, pen, 1, 0x0C, (junk & 0xFF00F0F0) | v)
        elif k == 'cmd':
            v = cmdword(rng.getrandbits(8), rng.randrange(4),
                        rng.choice([0, 0, 0, 1, 2, 3, 8, 15]), rng.getrandbits(1),
                        1 if rng.random() < 0.4 else 0, 1 if rng.random() < 0.4 else 0)
            await tick(e, psel, pen, 1, 0x10, (junk & 0xFFFE0000) | v)
        elif k == 'addr':
            await tick(e, psel, pen, 1, 0x14, junk)
        elif k == 'len':
            v = rng.choice([0, 0, 1, 1, 2, 3, 5, 9, 12])
            await tick(e, psel, pen, 1, 0x18, (junk & 0xFFFF0000) | v)
        elif k == 'tx':
            await tick(e, psel, pen, 1, 0x20, junk)
        elif k == 'rx':
            await tick(e, psel, pen, 0, 0x24, junk)
        elif k == 'fifoctl':
            if rng.random() < 0.05:
                ts = 9
            else:
                ts = rng.choice([0, 0, 0, 1, 2, 4])
            v = rng.randrange(10) | (rng.randrange(10) << 8) | (ts << 16)
            await tick(e, psel, pen, 1, 0x28, (junk & 0xFFF0F0F0) | v)
        elif k == 'err':
            await tick(e, psel, pen, 1, 0x2C, junk)
        elif k == 'pollcfg':
            v = rng.getrandbits(8) | (rng.randrange(8) << 8) | (rng.randrange(4) << 16)
            await tick(e, psel, pen, 1, 0x30, (junk & 0xFF00F800) | v)
        elif k == 'polltime':
            v = (rng.randrange(4) | (rng.getrandbits(1) << 8)
                 | (rng.choice([0, 1, 2, 3, 5, 8]) << 16))
            await tick(e, psel, pen, 1, 0x34, (junk & 0x0000FE00) | v)
        elif k == 'wrenop':
            await tick(e, psel, pen, 1, 0x3C, junk)
        elif k == 'ie':
            await tick(e, psel, pen, 1, 0x40, junk)
        elif k == 'ris':
            await tick(e, psel, pen, 1, 0x44, junk)
        elif k == 'unm':
            await tick(e, psel, pen, 1, rng.randrange(0x13, 0x400) * 4, junk)
        else:
            a = rng.choice([0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20,
                            0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48])
            await tick(e, psel, pen, 0, a, junk)
    await finish(e, 600, 0.2, 0.3)
    await sweep(e)


@cocotb.test()
async def test_random_a(dut):
    e = await bring_up(dut, 1001)
    await random_run(e, 10000, False)


@cocotb.test()
async def test_random_b(dut):
    e = await bring_up(dut, 2002)
    await random_run(e, 10000, True)


@cocotb.test()
async def test_random_c(dut):
    e = await bring_up(dut, 3003)
    e.miso_mode = 1
    await random_run(e, 3000, False)
    e.miso_mode = 'r'
    await random_run(e, 7000, False)
