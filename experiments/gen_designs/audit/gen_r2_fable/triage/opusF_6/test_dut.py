import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

CLK_NS = 10

S_IDLE, S_SETUP, S_LOW, S_HIGH, S_TXWAIT, S_RXWAIT, S_HOLD = 0, 1, 2, 3, 4, 5, 6

A_CTRL = 0x00
A_STATUS = 0x04
A_CLKDIV = 0x08
A_CSTIME = 0x0C
A_CMD = 0x10
A_ADDR = 0x14
A_LEN = 0x18
A_REMAIN = 0x1C
A_TXDATA = 0x20
A_RXDATA = 0x24
A_FIFOCTL = 0x28
A_ERRSTAT = 0x2C
A_POLLCFG = 0x30
A_POLLTIME = 0x34
A_POLLSTAT = 0x38
A_WRENOP = 0x3C
A_IE = 0x40
A_RIS = 0x44
A_MIS = 0x48

MAPPED = [i * 4 for i in range(19)]

RW_MASK = {
    A_CLKDIV: 0x3FF,
    A_CSTIME: 0x00FF0F0F,
    A_ADDR: 0xFFFFFFFF,
    A_LEN: 0xFFFF,
    A_FIFOCTL: 0x000F0F0F,
    A_POLLCFG: 0x00FF07FF,
    A_POLLTIME: 0xFFFF01FF,
    A_WRENOP: 0xFF,
    A_IE: 0x3F,
}

RW_RESET = {
    A_CLKDIV: 3,
    A_CSTIME: 0x00030101,
    A_ADDR: 0,
    A_LEN: 0,
    A_FIFOCTL: 0,
    A_POLLCFG: 0x00100005,
    A_POLLTIME: 0x0000000F,
    A_WRENOP: 6,
    A_IE: 0,
}

CFG_OFFS = [A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_FIFOCTL, A_POLLCFG, A_POLLTIME, A_WRENOP, A_IE]
JUNK_OFFS = [A_STATUS, A_REMAIN, A_RXDATA, A_POLLSTAT, A_MIS, 0x4C, 0x50, 0x80, 0x100, 0xFFC]
OBS_OFFS = MAPPED + [A_STATUS] * 6 + [A_REMAIN, A_POLLSTAT, A_RIS, A_ERRSTAT, A_RXDATA] + [0x4C, 0x7C, 0xFFC]


async def start(dut):
    """Start the clock, drive inputs to idle, hold reset for 2 cycles, then release it."""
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


# ---------------------------------------------------------------------------
# Reference model
# ---------------------------------------------------------------------------
class Model:
    def __init__(self):
        self.reset()

    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.regs = dict(RW_RESET)
        self.cmd = 0
        self.cmd_addr = 0
        self.cmd_len = 0
        self.errstat = 0
        self.sticky = 0
        self.pending = 0
        self.irq = 0
        self.seq = 0
        self.abortp = 0
        self.state = S_IDLE
        self.phase = 0
        self.remain = 0
        self.ptimer = 0
        self.bitcnt = 0
        self.desel = 0
        self.cs_n = 1
        self.apol = 0
        self.opc = 0
        self.txbyte = 0
        self.tx = []
        self.rx = []
        self.s1 = 0
        self.s2 = 0
        self.rxsr = 0
        self.hist = [0, 0, 0]
        self.presc = 0
        self.interval = 0
        self.tocnt = 0
        self.armed = 0
        self.pstat = 0
        self.count = 0

    def texp(self):
        return 1 if (self.armed and self.tocnt == 0) else 0

    def ris(self):
        txl = len(self.tx)
        rxl = len(self.rx)
        f = self.regs[A_FIFOCTL]
        v = self.sticky
        if self.errstat:
            v |= 2
        if txl <= (f & 0xF):
            v |= 0x10
        if rxl > ((f >> 8) & 0xF):
            v |= 0x20
        return v

    def status(self):
        txl = len(self.tx)
        rxl = len(self.rx)
        v = 1 if self.seq != 0 else 0
        v |= (1 - self.cs_n) << 1
        v |= (1 if self.desel != 0 else 0) << 2
        v |= self.abortp << 3
        v |= self.seq << 4
        v |= self.texp() << 7
        v |= self.state << 8
        v |= self.phase << 12
        v |= txl << 16
        v |= rxl << 20
        v |= (1 if txl == 0 else 0) << 24
        v |= (1 if txl == 8 else 0) << 25
        v |= (1 if rxl == 0 else 0) << 26
        v |= (1 if rxl == 8 else 0) << 27
        return v

    def read(self, off):
        off = off & 0xFFC
        if off == A_CTRL:
            return self.en | (self.cpol << 1) | (self.nostall << 2)
        if off == A_STATUS:
            return self.status()
        if off in RW_MASK:
            return self.regs[off]
        if off == A_CMD:
            return self.cmd
        if off == A_REMAIN:
            return self.remain
        if off == A_TXDATA:
            return 0
        if off == A_RXDATA:
            return self.rx[0] if self.rx else 0
        if off == A_ERRSTAT:
            return self.errstat
        if off == A_POLLSTAT:
            return self.pstat | (self.count << 8) | (self.tocnt << 16)
        if off == A_RIS:
            return self.ris()
        if off == A_MIS:
            return self.ris() & self.regs[A_IE]
        return 0

    def sck(self):
        if self.state == S_HIGH:
            return 1
        if self.state == S_LOW:
            return 0
        return self.apol

    def mosi(self):
        if self.state not in (S_LOW, S_HIGH):
            return 0
        if self.phase == 0:
            return (self.opc >> self.bitcnt) & 1
        if self.phase == 1:
            return (self.cmd_addr >> self.bitcnt) & 1
        if self.phase == 3 and self.seq == 2 and ((self.cmd >> 14) & 1):
            return (self.txbyte >> self.bitcnt) & 1
        return 0

    def compute(self, psel, pen, pwr, paddr, pwdata, miso):
        wr = bool(psel and pen and pwr)
        rd = bool(psel and pen and not pwr)
        off = paddr & 0xFFC
        d = pwdata & 0xFFFFFFFF
        regs = self.regs
        div = regs[A_CLKDIV] & 0xFF
        sdly = (regs[A_CLKDIV] >> 8) & 3
        cst = regs[A_CSTIME]
        setup = cst & 0xF
        hold = (cst >> 8) & 0xF
        deselv = (cst >> 16) & 0xFF
        txstart = (regs[A_FIFOCTL] >> 16) & 0xF
        pollcfg = regs[A_POLLCFG]
        ptime = regs[A_POLLTIME]
        cmd = self.cmd
        addrlen = (cmd >> 8) & 3
        dummy = (cmd >> 10) & 0xF
        dirw = (cmd >> 14) & 1
        pollf = (cmd >> 15) & 1
        seq = self.seq
        abortp = self.abortp
        state = self.state
        remain = self.remain
        txl = len(self.tx)
        rxl = len(self.rx)
        texp = self.texp()
        is_cmd = seq == 2
        wdir = is_cmd and dirw == 1
        fdummy = dummy if is_cmd else 0
        txq = self.tx

        e = {
            'state': state, 'pt': self.ptimer, 'bc': self.bitcnt, 'phase': self.phase,
            'remain': remain, 'cs': self.cs_n,
            'desel': (self.desel - 1) if self.desel != 0 else 0,
            'opc': self.opc, 'txbyte': self.txbyte,
            'tx_pop': False, 'rx_push': False, 'txstall': False, 'rxstall': False,
            'frame_end': False,
        }

        def start_bit():
            e['state'] = S_LOW
            e['pt'] = div

        def enter_hold():
            e['state'] = S_HOLD
            e['pt'] = hold

        def fetch():
            if txl > 0:
                e['tx_pop'] = True
                e['txbyte'] = txq[0]
                e['bc'] = 7
                start_bit()
            else:
                e['state'] = S_TXWAIT
                e['txstall'] = True

        def store():
            if seq == 4:
                e['remain'] = (remain - 1) & 0xFFFF
                enter_hold()
            elif rxl < 8:
                e['rx_push'] = True
                e['remain'] = (remain - 1) & 0xFFFF
                if remain == 1:
                    enter_hold()
                else:
                    e['bc'] = 7
                    start_bit()
            else:
                e['state'] = S_RXWAIT
                e['rxstall'] = True

        def data_follows():
            e['phase'] = 3
            if wdir:
                fetch()
            else:
                e['bc'] = 7
                start_bit()

        def dummy_follows():
            e['phase'] = 2
            e['bc'] = fdummy - 1
            start_bit()

        def field_end():
            ph = self.phase
            if ph == 0:
                if is_cmd and addrlen in (1, 2):
                    e['phase'] = 1
                    e['bc'] = 23 if addrlen == 1 else 31
                    start_bit()
                elif fdummy > 0:
                    dummy_follows()
                elif remain != 0:
                    data_follows()
                else:
                    enter_hold()
            elif ph == 1:
                if fdummy > 0:
                    dummy_follows()
                elif remain != 0:
                    data_follows()
                else:
                    enter_hold()
            elif ph == 2:
                if remain != 0:
                    data_follows()
                else:
                    enter_hold()
            else:
                if wdir:
                    e['remain'] = (remain - 1) & 0xFFFF
                    if remain == 1:
                        enter_hold()
                    else:
                        fetch()
                else:
                    store()

        if state == S_IDLE:
            req = seq in (1, 2, 4)
            startok = True
            if is_cmd and dirw == 1 and self.cmd_len != 0:
                startok = txl >= txstart
            if req and not abortp and self.desel == 0 and startok:
                e['cs'] = 0
                e['state'] = S_SETUP
                e['pt'] = setup
                e['phase'] = 0
                e['bc'] = 7
                if seq == 1:
                    e['remain'] = 0
                    e['opc'] = regs[A_WRENOP] & 0xFF
                elif seq == 2:
                    e['remain'] = self.cmd_len
                    e['opc'] = cmd & 0xFF
                else:
                    e['remain'] = 1
                    e['opc'] = pollcfg & 0xFF
        elif state == S_SETUP:
            if abortp:
                enter_hold()
            elif self.ptimer == 0:
                start_bit()
            else:
                e['pt'] = self.ptimer - 1
        elif state == S_LOW:
            if self.ptimer == 0:
                e['state'] = S_HIGH
                e['pt'] = div
            else:
                e['pt'] = self.ptimer - 1
        elif state == S_HIGH:
            if self.ptimer != 0:
                e['pt'] = self.ptimer - 1
            elif abortp:
                enter_hold()
            elif self.bitcnt != 0:
                e['bc'] = self.bitcnt - 1
                start_bit()
            else:
                field_end()
        elif state == S_TXWAIT:
            if abortp:
                enter_hold()
            else:
                fetch()
        elif state == S_RXWAIT:
            if abortp:
                enter_hold()
            else:
                store()
        elif state == S_HOLD:
            if self.ptimer == 0:
                e['cs'] = 1
                e['state'] = S_IDLE
                e['desel'] = deselv
                e['frame_end'] = True
            else:
                e['pt'] = self.ptimer - 1

        # receive path
        trans = (state == S_LOW and e['state'] == S_HIGH)
        if sdly == 0:
            shift = trans
        else:
            shift = self.hist[sdly - 1] != 0
        rxsr = (((self.rxsr << 1) | self.s2) & 0xFF) if shift else self.rxsr
        hist = [1 if trans else 0, self.hist[0], self.hist[1]]

        err_set = 0
        abort_stall = False
        if e['txstall'] and self.nostall:
            err_set |= 0x10
            abort_stall = True
        if e['rxstall'] and self.nostall:
            err_set |= 0x20
            abort_stall = True

        cmd_wr = wr and off == A_CMD
        accepted = cmd_wr and self.en == 1 and seq == 0
        if cmd_wr and not accepted:
            if seq != 0:
                err_set |= 1
            if not self.en:
                err_set |= 2

        tx = list(self.tx)
        if e['tx_pop']:
            tx.pop(0)
        if wr and off == A_TXDATA:
            if txl < 8:
                tx.append(d & 0xFF)
            else:
                err_set |= 4
        if wr and off == A_CTRL and ((d >> 9) & 1):
            tx = []

        rx = list(self.rx)
        if rd and off == A_RXDATA:
            if rxl > 0:
                rx.pop(0)
            else:
                err_set |= 8
        if e['rx_push']:
            rx.append(self.rxsr)
        if wr and off == A_CTRL and ((d >> 10) & 1):
            rx = []

        # poll time base
        en = self.en
        tick = (en == 1) and self.presc == 0
        presc = (ptime & 0xFF) if (en == 0 or self.presc == 0) else self.presc - 1
        tosel = (ptime >> 8) & 1

        nseq = seq
        endb = 0
        interval = self.interval
        tocnt = self.tocnt
        armed = self.armed
        pstat = self.pstat
        count = self.count
        becomes3 = False
        evaluate = False
        pstart = False
        if seq == 0:
            if accepted:
                nseq = 1 if ((d >> 16) & 1) else 2
        elif seq == 1:
            if e['frame_end']:
                if abortp:
                    endb = 8
                else:
                    nseq = 2
            elif abortp and state == S_IDLE:
                endb = 8
        elif seq == 2:
            if e['frame_end']:
                if abortp:
                    endb = 8
                elif pollf:
                    nseq = 3
                    becomes3 = True
                    pstart = True
                else:
                    endb = 1
            elif abortp and state == S_IDLE:
                endb = 8
        elif seq == 3:
            if abortp:
                endb = 8
            elif texp:
                endb = 4
            elif self.interval == 0:
                nseq = 4
        elif seq == 4:
            if e['frame_end']:
                if abortp:
                    endb = 8
                else:
                    evaluate = True
                    pstat = self.rxsr
                    count = (self.count + 1) if self.count < 255 else 255
                    pbit = (pollcfg >> 8) & 7
                    if ((self.rxsr >> pbit) & 1) == 0:
                        endb = 1
                    elif texp:
                        endb = 4
                    else:
                        nseq = 3
                        becomes3 = True
            elif abortp and state == S_IDLE:
                endb = 8
        if endb:
            nseq = 0
        if accepted:
            count = 0
        if becomes3:
            interval = (pollcfg >> 16) & 0xFF
        elif tick and seq == 3 and self.interval != 0:
            interval = self.interval - 1
        if pstart:
            tocnt = (ptime >> 16) & 0xFFFF
            armed = 1 if tocnt != 0 else 0
        elif tosel == 0:
            if tick and seq in (3, 4) and self.tocnt != 0:
                tocnt = self.tocnt - 1
        else:
            if evaluate and self.tocnt != 0:
                tocnt = self.tocnt - 1

        abort_req = wr and off == A_CTRL and ((d >> 8) & 1) == 1 and seq != 0
        if endb:
            nabortp = 0
        elif abortp or abort_req or abort_stall:
            nabortp = 1
        else:
            nabortp = 0

        nregs = dict(regs)
        nen = self.en
        ncpol = self.cpol
        nns = self.nostall
        if wr:
            if off in RW_MASK:
                nregs[off] = d & RW_MASK[off]
            elif off == A_CTRL:
                nen = d & 1
                ncpol = (d >> 1) & 1
                nns = (d >> 2) & 1
        ncmd = self.cmd
        ncaddr = self.cmd_addr
        nclen = self.cmd_len
        if accepted:
            ncmd = d & 0x1FFFF
            ncaddr = regs[A_ADDR]
            nclen = regs[A_LEN]
        errclr = (d & 0x3F) if (wr and off == A_ERRSTAT) else 0
        errstat = (self.errstat & ~errclr) | err_set
        risclr = (d & 0xD) if (wr and off == A_RIS) else 0
        sticky = (self.sticky & ~risclr) | self.pending
        irq = 1 if (self.ris() & regs[A_IE]) else 0
        apol = self.cpol if self.cs_n else self.apol

        return {
            'en': nen, 'cpol': ncpol, 'nostall': nns, 'regs': nregs,
            'cmd': ncmd, 'cmd_addr': ncaddr, 'cmd_len': nclen,
            'errstat': errstat, 'sticky': sticky, 'pending': endb, 'irq': irq,
            'seq': nseq, 'abortp': nabortp,
            'state': e['state'], 'phase': e['phase'], 'remain': e['remain'],
            'ptimer': e['pt'], 'bitcnt': e['bc'], 'desel': e['desel'], 'cs_n': e['cs'],
            'apol': apol, 'opc': e['opc'], 'txbyte': e['txbyte'],
            'tx': tx, 'rx': rx, 's1': miso & 1, 's2': self.s1, 'rxsr': rxsr, 'hist': hist,
            'presc': presc, 'interval': interval, 'tocnt': tocnt, 'armed': armed,
            'pstat': pstat, 'count': count,
            'ev': {
                'tx_pop': e['tx_pop'], 'rx_push': e['rx_push'], 'txstall': e['txstall'],
                'rxstall': e['rxstall'], 'frame_end': e['frame_end'], 'end': endb,
            },
        }

    def apply(self, n):
        self.en = n['en']
        self.cpol = n['cpol']
        self.nostall = n['nostall']
        self.regs = n['regs']
        self.cmd = n['cmd']
        self.cmd_addr = n['cmd_addr']
        self.cmd_len = n['cmd_len']
        self.errstat = n['errstat']
        self.sticky = n['sticky']
        self.pending = n['pending']
        self.irq = n['irq']
        self.seq = n['seq']
        self.abortp = n['abortp']
        self.state = n['state']
        self.phase = n['phase']
        self.remain = n['remain']
        self.ptimer = n['ptimer']
        self.bitcnt = n['bitcnt']
        self.desel = n['desel']
        self.cs_n = n['cs_n']
        self.apol = n['apol']
        self.opc = n['opc']
        self.txbyte = n['txbyte']
        self.tx = n['tx']
        self.rx = n['rx']
        self.s1 = n['s1']
        self.s2 = n['s2']
        self.rxsr = n['rxsr']
        self.hist = n['hist']
        self.presc = n['presc']
        self.interval = n['interval']
        self.tocnt = n['tocnt']
        self.armed = n['armed']
        self.pstat = n['pstat']
        self.count = n['count']


# ---------------------------------------------------------------------------
# Random value generators
# ---------------------------------------------------------------------------
def rnd_cmd(r):
    v = r.getrandbits(8)
    v |= r.randrange(4) << 8
    v |= r.choice([0, 0, 0, 0, 1, 2, 3, 7, 8, 15]) << 10
    v |= r.randrange(2) << 14
    if r.random() < 0.35:
        v |= 1 << 15
    if r.random() < 0.3:
        v |= 1 << 16
    if r.random() < 0.3:
        v |= r.getrandbits(15) << 17
    return v


def rnd_len(r):
    v = r.choice([0, 0, 1, 1, 2, 3, 4, 5, 6, 8, 9, 12, 16])
    if r.random() < 0.02:
        v = r.randrange(17, 300)
    if r.random() < 0.2:
        v |= r.getrandbits(16) << 16
    return v


def rnd_cfg(r, off, prof):
    junk = r.getrandbits(32) if r.random() < 0.3 else 0
    if off == A_CLKDIV:
        return r.choice(prof['divs']) | (r.randrange(4) << 8) | (junk & 0xFFFFFC00)
    if off == A_CSTIME:
        b = prof['big']
        return (r.randrange(b + 1) | (r.randrange(b + 1) << 8)
                | (r.choice([0, 0, 1, 2, 3, b + 2]) << 16) | (junk & 0xFF00F0F0))
    if off == A_ADDR:
        return r.getrandbits(32)
    if off == A_LEN:
        return rnd_len(r)
    if off == A_FIFOCTL:
        if r.random() < 0.5:
            ts = 0
        elif r.random() < 0.95:
            ts = r.randrange(9)
        else:
            ts = r.randrange(9, 16)
        return r.randrange(16) | (r.randrange(16) << 8) | (ts << 16) | (junk & 0xFFF0F0F0)
    if off == A_POLLCFG:
        return (r.getrandbits(8) | (r.randrange(8) << 8)
                | (r.choice([0, 0, 1, 2, 3, 5]) << 16) | (junk & 0xFF00F800))
    if off == A_POLLTIME:
        return (r.choice([0, 0, 1, 2, 3]) | (r.randrange(2) << 8)
                | (r.choice([0, 0, 1, 2, 3, 4, 6, 10]) << 16) | (junk & 0x0000FE00))
    if off == A_WRENOP:
        return r.getrandbits(8) | (junk & 0xFFFFFF00)
    return r.getrandbits(6) | (junk & 0xFFFFFFC0)


DEFAULT_PROF = {
    'p_idle': 0.45, 'p_target': 0.25, 'p_en': 0.93, 'p_nostall': 0.2,
    'miso_p': 0.5, 'stuck': 1500, 'w_tx': 5.0, 'w_rx': 5.0,
    'divs': [0, 0, 1, 1, 2, 3], 'big': 3,
}


# ---------------------------------------------------------------------------
# Harness: drives the DUT cycle by cycle, checks it against the model
# ---------------------------------------------------------------------------
class Harness:
    def __init__(self, dut, seed, prof=None):
        self.dut = dut
        self.m = Model()
        self.rng = random.Random(seed)
        self.prof = dict(DEFAULT_PROF)
        if prof:
            self.prof.update(prof)
        self.miso_p = self.prof['miso_p']
        self.cyc = 0
        self.in_reset = False

    def check(self, paddr):
        dut = self.dut
        m = self.m
        exp = m.read(paddr & 0xFFC)
        got = int(dut.PRDATA.value)
        assert got == exp, (
            f"cycle {self.cyc}: PRDATA at offset {hex(paddr & 0xFFC)} is {hex(got)}, "
            f"expected {hex(exp)} (model STATUS {hex(m.status())})")
        checks = (
            ("PREADY", dut.PREADY, 1),
            ("IRQ", dut.IRQ, m.irq),
            ("sck_o", dut.sck_o, m.sck()),
            ("cs_n_o", dut.cs_n_o, m.cs_n),
            ("mosi_o", dut.mosi_o, m.mosi()),
        )
        for name, sig, ev in checks:
            g = int(sig.value)
            assert g == ev, (
                f"cycle {self.cyc}: {name} is {g}, expected {ev} "
                f"(model STATUS {hex(m.status())})")
        return got

    async def cycle(self, psel, pen, pwr, paddr, pwdata):
        dut = self.dut
        psel = int(psel)
        pen = int(pen)
        pwr = int(pwr)
        paddr = paddr & 0xFFFFFFFF
        pwdata = pwdata & 0xFFFFFFFF
        miso = 1 if self.rng.random() < self.miso_p else 0
        dut.PRESETn.value = 0 if self.in_reset else 1
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwr
        dut.PADDR.value = paddr
        dut.PWDATA.value = pwdata
        dut.miso_i.value = miso
        await ReadOnly()
        got = self.check(paddr)
        await RisingEdge(dut.PCLK)
        if not self.in_reset:
            self.m.apply(self.m.compute(psel, pen, pwr, paddr, pwdata, miso))
        await FallingEdge(dut.PCLK)
        self.cyc += 1
        return got

    def vary(self, off):
        r = self.rng
        a = off
        if r.random() < 0.25:
            a |= r.getrandbits(20) << 12
        if r.random() < 0.25:
            a |= r.randrange(4)
        return a

    async def idle(self, n=1):
        r = self.rng
        for _ in range(n):
            off = r.choice(OBS_OFFS)
            await self.cycle(0, r.random() < 0.3, r.random() < 0.5, self.vary(off), r.getrandbits(32))

    async def peek(self, off):
        r = self.rng
        return await self.cycle(0, r.random() < 0.3, r.random() < 0.5, self.vary(off), r.getrandbits(32))

    async def peek_all(self):
        for off in MAPPED:
            await self.peek(off)

    async def write(self, off, data):
        a = self.vary(off)
        await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)

    async def read(self, off):
        a = self.vary(off)
        d = self.rng.getrandbits(32)
        await self.cycle(1, 0, 0, a, d)
        return await self.cycle(1, 1, 0, a, d)

    async def access1(self, pwr, off, data):
        return await self.cycle(1, 1, pwr, self.vary(off), data)

    def ctrl(self, abort=0, txf=0, rxf=0, en=None, cpol=None, ns=None):
        m = self.m
        r = self.rng
        if en is None:
            en = m.en
        if cpol is None:
            cpol = m.cpol
        if ns is None:
            ns = m.nostall
        v = en | (cpol << 1) | (ns << 2) | (abort << 8) | (txf << 9) | (rxf << 10)
        if r.random() < 0.3:
            v |= r.getrandbits(32) & 0xFFFFF8F8
        return v

    def busy(self):
        return not (self.m.seq == 0 and self.m.state == S_IDLE)

    async def wait_idle(self, limit=4000):
        for _ in range(limit):
            if not self.busy():
                return
            await self.idle()
        await self.write(A_CTRL, self.ctrl(abort=1, en=1))
        for _ in range(4000):
            if not self.busy():
                return
            await self.idle()
        assert False, f"cycle {self.cyc}: operation did not end even after an abort"

    async def service(self, limit=6000, rxp=0.3, txp=0.3):
        r = self.rng
        for _ in range(limit):
            m = self.m
            if not self.busy():
                return
            if m.rx and r.random() < rxp:
                await self.read(A_RXDATA)
            elif m.seq == 2 and ((m.cmd >> 14) & 1) and len(m.tx) < 8 and r.random() < txp:
                await self.write(A_TXDATA, r.getrandbits(8))
            else:
                await self.idle()
        await self.wait_idle()

    async def drain_rx(self):
        while self.m.rx:
            await self.read(A_RXDATA)

    async def wait_ev(self, pred, limit=4000):
        for _ in range(limit):
            n = self.m.compute(0, 0, 0, 0, 0, 0)
            if pred(n):
                return True
            await self.idle()
        return False

    async def do_reset(self, ncycles):
        r = self.rng
        self.in_reset = True
        self.m.reset()
        for _ in range(ncycles):
            off = r.choice(MAPPED)
            await self.cycle(r.randrange(2), r.randrange(2), r.randrange(2), self.vary(off), r.getrandbits(32))
        self.in_reset = False

    # ---------------- random agent ----------------
    async def targeted(self):
        m = self.m
        r = self.rng
        n = m.compute(0, 0, 0, 0, 0, 0)
        ev = n['ev']
        opts = []
        if ev['tx_pop']:
            opts += ['txw', 'txw', 'txflush']
        if ev['rx_push']:
            opts += ['rxr', 'rxr', 'rxflush']
        if ev['end']:
            opts += ['abort', 'cmd', 'risclr']
        if ev['frame_end']:
            opts += ['abort']
        if m.pending:
            opts += ['risclr', 'risclr']
        if ev['txstall'] or ev['rxstall']:
            opts += ['errclr', 'nstog']
        if not opts:
            return False
        a = r.choice(opts)
        if a == 'txw':
            await self.access1(1, A_TXDATA, r.getrandbits(32))
        elif a == 'txflush':
            await self.access1(1, A_CTRL, self.ctrl(txf=1))
        elif a == 'rxr':
            await self.access1(0, A_RXDATA, r.getrandbits(32))
        elif a == 'rxflush':
            await self.access1(1, A_CTRL, self.ctrl(rxf=1))
        elif a == 'abort':
            await self.access1(1, A_CTRL, self.ctrl(abort=1))
        elif a == 'cmd':
            await self.access1(1, A_CMD, rnd_cmd(r))
        elif a == 'risclr':
            await self.access1(1, A_RIS, 0xD | (r.getrandbits(32) & 0xFFFFFFF2))
        elif a == 'errclr':
            await self.access1(1, A_ERRSTAT, r.choice([0x3F, 0x30, 0x10, 0x20]))
        else:
            await self.access1(1, A_CTRL, self.ctrl(ns=1 - m.nostall))
        return True

    async def xfer(self, pwr, off, data):
        if self.rng.random() < 0.2:
            return await self.access1(pwr, off, data)
        if pwr:
            return await self.write(off, data)
        return await self.read(off)

    async def rand_step(self):
        m = self.m
        r = self.rng
        p = self.prof
        if r.random() < p['p_idle']:
            await self.idle()
            return
        if r.random() < p['p_target']:
            if await self.targeted():
                return
        busy = m.seq != 0
        txl = len(m.tx)
        rxl = len(m.rx)
        acts = ['tx', 'rx', 'cmd', 'ctrl', 'cfg', 'clr', 'rd', 'junk']
        w = [
            p['w_tx'] if txl < 8 else 0.4,
            p['w_rx'] if rxl > 0 else 0.3,
            ((4.0 if m.en else 0.5) if not busy else 0.15),
            0.6, 1.5, 0.6, 1.0, 0.3,
        ]
        a = r.choices(acts, weights=w)[0]
        if a == 'tx':
            await self.xfer(1, A_TXDATA, r.getrandbits(32))
        elif a == 'rx':
            await self.xfer(0, A_RXDATA, r.getrandbits(32))
        elif a == 'cmd':
            await self.xfer(1, A_CMD, rnd_cmd(r))
        elif a == 'ctrl':
            en = 1 if r.random() < p['p_en'] else 0
            ns = 1 if r.random() < p['p_nostall'] else 0
            v = self.ctrl(abort=1 if r.random() < 0.08 else 0,
                          txf=1 if r.random() < 0.06 else 0,
                          rxf=1 if r.random() < 0.06 else 0,
                          en=en, cpol=r.randrange(2), ns=ns)
            await self.xfer(1, A_CTRL, v)
        elif a == 'cfg':
            off = r.choice(CFG_OFFS)
            await self.xfer(1, off, rnd_cfg(r, off, p))
        elif a == 'clr':
            off = r.choice([A_ERRSTAT, A_RIS])
            await self.xfer(1, off, r.getrandbits(32))
        elif a == 'rd':
            await self.xfer(0, r.choice(MAPPED + [0x4C, 0xFFC]), r.getrandbits(32))
        else:
            await self.xfer(r.randrange(2), r.choice(JUNK_OFFS), r.getrandbits(32))

    async def run_random(self, ncycles):
        end = self.cyc + ncycles
        busy = 0
        while self.cyc < end:
            if self.m.seq != 0:
                busy += 1
            else:
                busy = 0
            if busy > self.prof['stuck']:
                busy = 0
                await self.write(A_CTRL, self.ctrl(abort=1, en=1))
                continue
            await self.rand_step()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
@cocotb.test()
async def test_reset_values_and_registers(dut):
    await start(dut)
    h = Harness(dut, 1)
    exp = {
        0x00: 0, 0x04: 0x05000000, 0x08: 3, 0x0C: 0x00030101, 0x10: 0, 0x14: 0,
        0x18: 0, 0x1C: 0, 0x20: 0, 0x24: 0, 0x28: 0, 0x2C: 0, 0x30: 0x00100005,
        0x34: 0xF, 0x38: 0, 0x3C: 6, 0x40: 0, 0x44: 0x10, 0x48: 0,
    }
    for off in sorted(exp):
        got = await h.peek(off)
        assert got == exp[off], f"reset value of {hex(off)}: {hex(got)} != {hex(exp[off])}"
    for off in (0x4C, 0x50, 0x400, 0xFFC):
        got = await h.peek(off)
        assert got == 0
    r = h.rng
    for off in [A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_FIFOCTL, A_POLLCFG, A_POLLTIME, A_WRENOP, A_IE, A_CTRL]:
        for v in (0xFFFFFFFF, 0, r.getrandbits(32), 0xFFFFFFFF, r.getrandbits(32)):
            await h.write(off, v)
            await h.read(off)
            await h.peek_all()
    await h.write(A_CTRL, 0)
    for off in JUNK_OFFS:
        await h.write(off, 0xFFFFFFFF)
        await h.peek_all()
    # CMD with EN=0 -> CMDDIS
    await h.write(A_CMD, 0x1FFFF)
    await h.peek_all()
    await h.write(A_ERRSTAT, 0x2)
    # RX underflow
    await h.read(A_RXDATA)
    await h.peek_all()
    await h.write(A_ERRSTAT, 0x37)
    await h.write(A_ERRSTAT, 0x08)
    # TX FIFO fill + overflow, thresholds
    await h.write(A_IE, 0x3F)
    for thr in (0, 3, 8, 15):
        await h.write(A_FIFOCTL, thr | (thr << 8))
        await h.peek(A_RIS)
    for i in range(10):
        await h.write(A_TXDATA, 0x100 * i + i + 0xA0)
        await h.peek(A_STATUS)
        await h.peek(A_RIS)
    await h.peek_all()
    await h.write(A_ERRSTAT, 0xFFFFFFFF)
    await h.write(A_CTRL, 1 << 9)
    await h.peek_all()
    await h.write(A_RIS, 0xFFFFFFFF)
    await h.idle(5)


@cocotb.test()
async def test_basic_frames(dut):
    await start(dut)
    h = Harness(dut, 11)
    r = h.rng
    await h.write(A_IE, 0x0F)
    await h.write(A_CTRL, 1)
    await h.write(A_CLKDIV, 0x001)
    await h.write(A_CSTIME, 0x00020102)
    await h.write(A_POLLTIME, 0x00000002)
    await h.write(A_POLLCFG, 0x00020005)
    await h.write(A_ADDR, 0x89ABCDEF)
    await h.write(A_LEN, 3)
    await h.write(A_CMD, 0x03 | (1 << 8) | (8 << 10))
    await h.wait_idle(3000)
    for _ in range(4):
        await h.read(A_RXDATA)
    await h.peek_all()
    # 4-byte address write with WREN + POLL
    for b in (0x11, 0x22, 0x33):
        await h.write(A_TXDATA, b)
    await h.write(A_WRENOP, 0xA5)
    await h.write(A_CMD, 0x12 | (2 << 8) | (1 << 14) | (1 << 15) | (1 << 16))
    await h.write(A_ADDR, 0x12345678)
    await h.wait_idle(8000)
    await h.peek_all()
    await h.write(A_RIS, 0xF)
    # every address length / dummy / direction
    for addrlen in range(4):
        for dummy in (0, 1, 5, 15):
            for dirw in (0, 1):
                await h.write(A_ADDR, r.getrandbits(32))
                await h.write(A_LEN, r.choice([0, 1, 2, 3]))
                await h.write(A_CLKDIV, r.choice([0, 1]) | (r.randrange(4) << 8))
                await h.write(A_CSTIME, r.randrange(3) | (r.randrange(3) << 8) | (r.randrange(3) << 16))
                await h.write(A_CMD, r.getrandbits(8) | (addrlen << 8) | (dummy << 10) | (dirw << 14))
                await h.service(4000)
                await h.drain_rx()
    # long read, remain counter
    await h.write(A_LEN, 20)
    await h.write(A_CLKDIV, 0)
    await h.write(A_CMD, 0x0B | (3 << 8))
    await h.service(6000, rxp=0.2)
    await h.drain_rx()
    # long write
    await h.write(A_FIFOCTL, 4 << 16)
    await h.write(A_LEN, 13)
    await h.write(A_CMD, 0x02 | (1 << 8) | (1 << 14) | (1 << 16))
    await h.service(6000, txp=0.15)
    await h.peek_all()


@cocotb.test()
async def test_modes_and_sample_delay(dut):
    await start(dut)
    h = Harness(dut, 21)
    r = h.rng
    await h.write(A_CSTIME, 0x00010000)
    for cpol in (0, 1):
        await h.write(A_CTRL, 1 | (cpol << 1))
        for sdly in range(4):
            for div in (0, 1, 2):
                await h.write(A_CLKDIV, div | (sdly << 8))
                await h.write(A_LEN, 2)
                await h.write(A_CMD, r.getrandbits(8) | (r.choice([0, 1, 2]) << 10))
                await h.wait_idle(3000)
                await h.idle(4)
                await h.drain_rx()
                # poll frame captures with each sample delay
                await h.write(A_POLLTIME, 0x00000000)
                await h.write(A_POLLCFG, r.getrandbits(8) | (r.randrange(8) << 8))
                await h.write(A_CMD, 0x8000 | r.getrandbits(8))
                await h.wait_idle(3000)
                await h.peek(A_POLLSTAT)
        await h.write(A_CTRL, 1 | ((1 - cpol) << 1))
        await h.idle(3)


@cocotb.test()
async def test_polling(dut):
    await start(dut)
    h = Harness(dut, 31, {'miso_p': 1.0})
    r = h.rng
    await h.write(A_CTRL, 1)
    await h.write(A_CLKDIV, 0)
    await h.write(A_CSTIME, 0x00010000)
    await h.write(A_IE, 0x0D)
    # timeout, TOSEL = 0
    await h.write(A_POLLCFG, 0x00020305)
    await h.write(A_POLLTIME, 0x00060001)
    await h.write(A_CMD, 0x8000 | 0x9F)
    await h.wait_idle(5000)
    await h.peek_all()
    await h.write(A_RIS, 0x4)
    # timeout, TOSEL = 1, with WREN and address
    await h.write(A_POLLTIME, 0x00030102)
    await h.write(A_CMD, 0x18000 | 0x20 | (1 << 8))
    await h.wait_idle(5000)
    await h.peek_all()
    # done immediately
    h.miso_p = 0.0
    await h.write(A_CMD, 0x8000 | 0x01)
    await h.wait_idle(3000)
    await h.peek_all()
    # random polls
    h.miso_p = 0.6
    for bit in range(8):
        await h.write(A_POLLCFG, r.getrandbits(8) | (bit << 8) | (r.randrange(4) << 16))
        await h.write(A_POLLTIME, r.randrange(3) | (r.randrange(2) << 8) | (r.randrange(6) << 16))
        await h.write(A_CMD, 0x8000 | r.getrandbits(8) | (r.randrange(2) << 16))
        await h.wait_idle(5000)
        await h.peek_all()
    # EN cleared while polling: time base stops
    h.miso_p = 1.0
    await h.write(A_POLLTIME, 0x00000003)
    await h.write(A_POLLCFG, 0x00040005)
    await h.write(A_CMD, 0x8000 | 0x05)
    for _ in range(400):
        if h.m.seq == 3:
            break
        await h.idle()
    await h.write(A_CTRL, 0)
    await h.idle(60)
    await h.write(A_CMD, 0x05)
    await h.peek_all()
    await h.write(A_CTRL, 1)
    await h.idle(150)
    await h.write(A_CMD, 0x05)
    await h.idle(20)
    await h.write(A_CTRL, 0x101)
    await h.wait_idle(3000)
    await h.peek_all()
    await h.write(A_ERRSTAT, 0x3F)
    # TOSEL=0 with zero prescaler: tick each edge
    await h.write(A_POLLTIME, 0x00140000)
    await h.write(A_POLLCFG, 0x00030005)
    await h.write(A_CMD, 0x8000 | 0x05)
    await h.wait_idle(5000)
    await h.peek_all()


@cocotb.test()
async def test_poll_count_saturation(dut):
    await start(dut)
    h = Harness(dut, 41, {'miso_p': 1.0})
    await h.write(A_CTRL, 1)
    await h.write(A_CLKDIV, 0)
    await h.write(A_CSTIME, 0)
    await h.write(A_POLLCFG, 0x00000005)
    await h.write(A_POLLTIME, 0x00000000)
    await h.write(A_CMD, 0x8000 | 0x05)
    for _ in range(14000):
        if h.m.count >= 255:
            break
        await h.idle()
    await h.idle(120)
    await h.write(A_CTRL, 0x101)
    await h.wait_idle(3000)
    await h.peek_all()
    await h.write(A_CMD, 0x01)
    await h.wait_idle(3000)
    await h.peek_all()


@cocotb.test()
async def test_abort_sweep(dut):
    await start(dut)
    h = Harness(dut, 51, {'miso_p': 0.7})
    r = h.rng
    await h.write(A_IE, 0x08)
    await h.write(A_CTRL, 1)
    await h.write(A_CLKDIV, 0x100)
    await h.write(A_CSTIME, 0x00020302)
    await h.write(A_POLLCFG, 0x00010005)
    await h.write(A_POLLTIME, 0x00000000)
    await h.write(A_LEN, 1)
    await h.write(A_ADDR, 0x00C3A5F0)
    for dly in range(0, 135, 3):
        dirw = (dly // 3) & 1
        await h.write(A_CMD, 0x18000 | 0x0B | (1 << 8) | (2 << 10) | (dirw << 14))
        await h.idle(dly)
        await h.write(A_CTRL, 1 | (1 << 8))
        await h.wait_idle(2000)
        await h.peek(A_STATUS)
        await h.peek(A_RIS)
        await h.write(A_RIS, 0xD)
        if h.m.rx:
            await h.write(A_CTRL, 1 | (1 << 10))
        if dly % 9 == 0:
            await h.write(A_TXDATA, r.getrandbits(8))
    # abort while waiting for start level
    await h.write(A_FIFOCTL, 9 << 16)
    await h.write(A_CMD, 0x02 | (1 << 14))
    await h.idle(30)
    await h.peek_all()
    await h.write(A_CTRL, 0x101)
    await h.wait_idle(2000)
    await h.peek_all()


@cocotb.test()
async def test_fifo_corner_cases(dut):
    await start(dut)
    h = Harness(dut, 61)
    r = h.rng
    await h.write(A_IE, 0x3F)
    await h.write(A_CTRL, 1)
    await h.write(A_CLKDIV, 0)
    await h.write(A_CSTIME, 0x00010000)
    # TX overflow on a pop edge, then flush on a fetch edge
    await h.write(A_FIFOCTL, (8 << 16) | 0x0203)
    for i in range(8):
        await h.write(A_TXDATA, 0x30 + i * 7)
    await h.write(A_LEN, 5)
    await h.write(A_CMD, 0x02 | (1 << 14))
    if await h.wait_ev(lambda n: n['ev']['tx_pop']):
        await h.access1(1, A_TXDATA, 0x5A)
    if await h.wait_ev(lambda n: n['ev']['tx_pop']):
        await h.access1(1, A_CTRL, 1 | (1 << 9))
    await h.idle(40)
    for _ in range(4):
        await h.write(A_TXDATA, r.getrandbits(8))
        await h.idle(10)
    await h.wait_idle(3000)
    await h.peek_all()
    await h.write(A_ERRSTAT, 0x3F)
    await h.write(A_CTRL, 1 | (3 << 9))
    # RX underflow on a push edge, then flush on a push edge
    await h.write(A_LEN, 4)
    await h.write(A_CMD, 0x03)
    if await h.wait_ev(lambda n: n['ev']['rx_push']):
        await h.access1(0, A_RXDATA, 0)
    if await h.wait_ev(lambda n: n['ev']['rx_push']):
        await h.access1(1, A_CTRL, 1 | (1 << 10))
    await h.wait_idle(3000)
    await h.drain_rx()
    await h.peek_all()
    # RX full -> RXWAIT
    await h.write(A_LEN, 12)
    await h.write(A_CMD, 0x03)
    for _ in range(600):
        if h.m.state == S_RXWAIT:
            break
        await h.idle()
    await h.idle(30)
    for _ in range(4):
        await h.read(A_RXDATA)
        await h.idle(7)
    await h.service(4000, rxp=0.2)
    await h.drain_rx()
    # NOSTALL: TX underrun, with an ERRSTAT clear on the stall edge
    await h.write(A_ERRSTAT, 0x3F)
    await h.write(A_FIFOCTL, 0)
    await h.write(A_CTRL, 1 | (1 << 2) | (1 << 9))
    await h.write(A_LEN, 2)
    await h.write(A_CMD, 0x02 | (1 << 14))
    if await h.wait_ev(lambda n: n['ev']['txstall']):
        await h.access1(1, A_ERRSTAT, 0x3F)
    await h.wait_idle(3000)
    await h.peek_all()
    # NOSTALL: RX overrun
    await h.write(A_CTRL, 1)
    await h.write(A_LEN, 8)
    await h.write(A_CMD, 0x03)
    await h.wait_idle(3000)
    await h.write(A_CTRL, 1 | (1 << 2))
    await h.write(A_LEN, 2)
    await h.write(A_CMD, 0x0B | (1 << 10))
    await h.wait_idle(3000)
    await h.peek_all()
    await h.write(A_CTRL, 1 | (1 << 10))
    await h.write(A_ERRSTAT, 0x3F)
    # RIS clear on the set edge
    await h.write(A_LEN, 0)
    await h.write(A_CMD, 0x06)
    if await h.wait_ev(lambda n: h.m.pending != 0):
        await h.access1(1, A_RIS, 0xD)
    await h.idle(3)
    await h.peek_all()
    # abort on the ending edge (no effect), CMD on the ending edge (CMDBUSY)
    await h.write(A_CMD, 0x06)
    if await h.wait_ev(lambda n: n['ev']['end'] != 0):
        await h.access1(1, A_CTRL, 1 | (1 << 8))
    await h.idle(3)
    await h.peek_all()
    await h.write(A_CMD, 0x06)
    if await h.wait_ev(lambda n: n['ev']['end'] != 0):
        await h.access1(1, A_CMD, 0x9F)
    await h.idle(3)
    await h.peek_all()
    # abort on the frame-end edge of a WREN frame
    await h.write(A_CMD, 0x10006)
    if await h.wait_ev(lambda n: n['ev']['frame_end']):
        await h.access1(1, A_CTRL, 1 | (1 << 8))
    await h.wait_idle(3000)
    await h.peek_all()
    # abort while the deselect counter blocks the next frame
    await h.write(A_CSTIME, 0x00200000)
    await h.write(A_CMD, 0x10006)
    if await h.wait_ev(lambda n: n['ev']['frame_end']):
        await h.idle(3)
        await h.write(A_CTRL, 1 | (1 << 8))
    await h.wait_idle(3000)
    await h.idle(40)
    await h.peek_all()


@cocotb.test()
async def test_async_reset_midop(dut):
    await start(dut)
    h = Harness(dut, 71)
    r = h.rng
    for i in range(7):
        await h.write(A_CTRL, 1 | (r.randrange(2) << 1))
        await h.run_random(r.randrange(200, 1100))
        await h.do_reset(r.randrange(1, 4))
        await h.peek_all()


@cocotb.test()
async def test_random_a(dut):
    await start(dut)
    h = Harness(dut, 1001)
    await h.write(A_CTRL, 1)
    await h.run_random(9000)


@cocotb.test()
async def test_random_b(dut):
    await start(dut)
    h = Harness(dut, 2002, {'miso_p': 0.85, 'p_nostall': 0.4, 'p_target': 0.4})
    await h.write(A_CTRL, 1)
    await h.run_random(9000)


@cocotb.test()
async def test_random_c(dut):
    await start(dut)
    h = Harness(dut, 3003, {'miso_p': 0.15, 'w_rx': 1.5, 'w_tx': 1.5, 'p_idle': 0.55})
    await h.write(A_CTRL, 1)
    await h.run_random(9000)


@cocotb.test()
async def test_random_slow(dut):
    await start(dut)
    h = Harness(dut, 4004, {'divs': [0, 2, 4, 6, 9], 'big': 7, 'p_idle': 0.6})
    await h.write(A_CTRL, 1)
    await h.run_random(9000)


@cocotb.test()
async def test_random_fast_targeted(dut):
    await start(dut)
    h = Harness(dut, 5005, {'divs': [0, 0, 0, 1], 'big': 1, 'p_target': 0.6, 'p_idle': 0.35})
    await h.write(A_CTRL, 1)
    await h.run_random(9000)
