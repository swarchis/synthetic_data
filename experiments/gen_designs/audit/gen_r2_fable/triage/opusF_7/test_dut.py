import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

(CTRL, STATUS, CLKDIV, CSTIME, CMD, ADDR, LEN, REMAIN, TXDATA, RXDATA,
 FIFOCTL, ERRSTAT, POLLCFG, POLLTIME, POLLSTAT, WRENOP, IE, RIS, MIS) = range(19)


def mkcmd(op=0x03, al=0, dummy=0, dirw=0, poll=0, wren=0):
    return ((op & 0xFF) | ((al & 3) << 8) | ((dummy & 0xF) << 10) | ((dirw & 1) << 14)
            | ((poll & 1) << 15) | ((wren & 1) << 16))


# ---------------------------------------------------------------------------
# Reference model
# ---------------------------------------------------------------------------
class Model:
    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.clkdiv = 3
        self.cstime = 0x00030101
        self.cmd = 0
        self.addr = 0
        self.len = 0
        self.cmd_addr = 0
        self.cmd_len = 0
        self.fifoctl = 0
        self.err = 0
        self.pollcfg = 0x00100005
        self.polltime = 0x0000000F
        self.pstatus = 0
        self.pcount = 0
        self.tocnt = 0
        self.wrenop = 6
        self.ie = 0
        self.ris = 0
        self.pend = 0
        self.irq = 0
        self.seq = 0
        self.abortp = 0
        self.state = 0
        self.timer = 0
        self.bitcnt = 0
        self.phase = 0
        self.remain = 0
        self.desel = 0
        self.cs_n = 1
        self.actpol = 0
        self.txbyte = 0
        self.opcode = 0
        self.ftype = 0
        self.tx = []
        self.rx = []
        self.s1 = 0
        self.s2 = 0
        self.rsr = 0
        self.hist = [False, False, False]
        self.ptb = 0
        self.ic = 0
        self.armed = 0

    def texp(self):
        return 1 if (self.armed and self.tocnt == 0) else 0

    def ris_full(self):
        v = self.ris
        if self.err:
            v |= 2
        if len(self.tx) <= (self.fifoctl & 0xF):
            v |= 16
        if len(self.rx) > ((self.fifoctl >> 8) & 0xF):
            v |= 32
        return v

    def status(self):
        txl = len(self.tx)
        rxl = len(self.rx)
        v = 1 if self.seq else 0
        v |= (1 - self.cs_n) << 1
        v |= (1 if self.desel else 0) << 2
        v |= self.abortp << 3
        v |= self.seq << 4
        v |= self.texp() << 7
        v |= self.state << 8
        v |= self.phase << 12
        v |= txl << 16
        v |= rxl << 20
        v |= int(txl == 0) << 24
        v |= int(txl == 8) << 25
        v |= int(rxl == 0) << 26
        v |= int(rxl == 8) << 27
        return v

    def prdata(self, idx):
        if idx == CTRL:
            return self.en | (self.cpol << 1) | (self.nostall << 2)
        if idx == STATUS:
            return self.status()
        if idx == CLKDIV:
            return self.clkdiv
        if idx == CSTIME:
            return self.cstime
        if idx == CMD:
            return self.cmd
        if idx == ADDR:
            return self.addr
        if idx == LEN:
            return self.len
        if idx == REMAIN:
            return self.remain
        if idx == TXDATA:
            return 0
        if idx == RXDATA:
            return self.rx[0] if self.rx else 0
        if idx == FIFOCTL:
            return self.fifoctl
        if idx == ERRSTAT:
            return self.err
        if idx == POLLCFG:
            return self.pollcfg
        if idx == POLLTIME:
            return self.polltime
        if idx == POLLSTAT:
            return self.pstatus | (self.pcount << 8) | (self.tocnt << 16)
        if idx == WRENOP:
            return self.wrenop
        if idx == IE:
            return self.ie
        if idx == RIS:
            return self.ris_full()
        if idx == MIS:
            return self.ris_full() & self.ie
        return 0

    def sck(self):
        if self.state == 3:
            return 1
        if self.state == 2:
            return 0
        return self.actpol

    def mosi(self):
        if self.state not in (2, 3):
            return 0
        b = self.bitcnt
        if self.phase == 0:
            return (self.opcode >> b) & 1
        if self.phase == 1:
            return (self.cmd_addr >> b) & 1
        if self.phase == 3 and self.ftype == 2 and ((self.cmd >> 14) & 1) == 1:
            return (self.txbyte >> b) & 1
        return 0

    def engine(self, seq, abortp, txl, rxl, divv, setup, hold, deselv, txstart):
        n = {"state": self.state, "timer": self.timer, "bitcnt": self.bitcnt,
             "phase": self.phase, "remain": self.remain, "cs_n": self.cs_n,
             "desel": (self.desel - 1) if self.desel else 0,
             "txbyte": self.txbyte, "opcode": self.opcode, "ftype": self.ftype}
        ev = {"pop": False, "push": False, "txstall": False, "rxstall": False, "fe": False}
        c = self.cmd
        ftype = self.ftype
        remain = self.remain
        st = self.state
        tm = self.timer
        bc = self.bitcnt
        writedir = ftype == 2 and ((c >> 14) & 1) == 1
        ndummy = ((c >> 10) & 0xF) if ftype == 2 else 0

        def start_bit():
            n["state"] = 2
            n["timer"] = divv

        def enter_hold():
            n["state"] = 6
            n["timer"] = hold

        def fetch():
            if txl > 0:
                ev["pop"] = True
                n["txbyte"] = self.tx[0]
                n["bitcnt"] = 7
                start_bit()
            else:
                n["state"] = 4
                ev["txstall"] = True

        def store():
            if ftype == 4:
                n["remain"] = (remain - 1) & 0xFFFF
                enter_hold()
            elif rxl < 8:
                ev["push"] = True
                n["remain"] = (remain - 1) & 0xFFFF
                if remain == 1:
                    enter_hold()
                else:
                    n["bitcnt"] = 7
                    start_bit()
            else:
                n["state"] = 5
                ev["rxstall"] = True

        def data_follows():
            n["phase"] = 3
            if writedir:
                fetch()
            else:
                n["bitcnt"] = 7
                start_bit()

        def after_addr():
            if ndummy:
                n["phase"] = 2
                n["bitcnt"] = ndummy - 1
                start_bit()
            elif remain:
                data_follows()
            else:
                enter_hold()

        if st == 0:
            if seq in (1, 2, 4) and not abortp and self.desel == 0:
                ok = True
                if seq == 2 and ((c >> 14) & 1) == 1 and self.cmd_len != 0:
                    ok = txl >= txstart
                if ok:
                    if seq == 1:
                        dl = 0
                        op = self.wrenop & 0xFF
                    elif seq == 2:
                        dl = self.cmd_len
                        op = c & 0xFF
                    else:
                        dl = 1
                        op = self.pollcfg & 0xFF
                    n["cs_n"] = 0
                    n["state"] = 1
                    n["timer"] = setup
                    n["phase"] = 0
                    n["bitcnt"] = 7
                    n["remain"] = dl
                    n["ftype"] = seq
                    n["opcode"] = op
        elif st == 1:
            if abortp:
                enter_hold()
            elif tm == 0:
                start_bit()
            else:
                n["timer"] = tm - 1
        elif st == 2:
            if tm == 0:
                n["state"] = 3
                n["timer"] = divv
            else:
                n["timer"] = tm - 1
        elif st == 3:
            if tm != 0:
                n["timer"] = tm - 1
            elif abortp:
                enter_hold()
            elif bc != 0:
                n["bitcnt"] = bc - 1
                start_bit()
            else:
                ph = self.phase
                if ph == 0:
                    al = (c >> 8) & 3
                    if ftype == 2 and al in (1, 2):
                        n["phase"] = 1
                        n["bitcnt"] = 23 if al == 1 else 31
                        start_bit()
                    else:
                        after_addr()
                elif ph == 1:
                    after_addr()
                elif ph == 2:
                    if remain:
                        data_follows()
                    else:
                        enter_hold()
                else:
                    if writedir:
                        n["remain"] = (remain - 1) & 0xFFFF
                        if remain == 1:
                            enter_hold()
                        else:
                            fetch()
                    else:
                        store()
        elif st == 4:
            if abortp:
                enter_hold()
            else:
                fetch()
        elif st == 5:
            if abortp:
                enter_hold()
            else:
                store()
        elif st == 6:
            if tm == 0:
                n["cs_n"] = 1
                n["state"] = 0
                n["desel"] = deselv
                ev["fe"] = True
            else:
                n["timer"] = tm - 1
        return n, ev

    def step(self, psel, pen, pwrite, paddr, pwdata, miso):
        idx = (paddr >> 2) & 0x3FF
        wr = psel == 1 and pen == 1 and pwrite == 1
        rd = psel == 1 and pen == 1 and pwrite == 0
        seq = self.seq
        busy = seq != 0
        abortp = self.abortp
        txl = len(self.tx)
        rxl = len(self.rx)
        texp = self.texp()
        tick = self.en == 1 and self.ptb == 0
        divv = self.clkdiv & 0xFF
        sdly = (self.clkdiv >> 8) & 3
        cst = self.cstime
        setup = cst & 0xF
        hold = (cst >> 8) & 0xF
        deselv = (cst >> 16) & 0xFF
        txstart = (self.fifoctl >> 16) & 0xF
        n_irq = 1 if (self.ris_full() & self.ie) else 0
        pre_state = self.state
        pre_timer = self.timer

        n, ev = self.engine(seq, abortp, txl, rxl, divv, setup, hold, deselv, txstart)
        fe = ev["fe"]

        # sequencer
        cmd_wr = wr and idx == CMD
        cmd_acc = cmd_wr and self.en == 1 and not busy
        n_seq = seq
        ended = 0
        poll_start = False
        evaluate = False
        to3 = False
        if seq == 0:
            if cmd_acc:
                n_seq = 1 if ((pwdata >> 16) & 1) else 2
        elif seq == 3:
            if abortp:
                ended = 8
            elif texp:
                ended = 4
            elif self.ic == 0:
                n_seq = 4
        else:
            if fe:
                if abortp:
                    ended = 8
                elif seq == 1:
                    n_seq = 2
                elif seq == 2:
                    if (self.cmd >> 15) & 1:
                        n_seq = 3
                        poll_start = True
                    else:
                        ended = 1
                else:
                    evaluate = True
                    bit = (self.pollcfg >> 8) & 7
                    if not ((self.rsr >> bit) & 1):
                        ended = 1
                    elif texp:
                        ended = 4
                    else:
                        n_seq = 3
                        to3 = True
            elif abortp and pre_state == 0:
                ended = 8
        if ended:
            n_seq = 0

        ctrl_wr = wr and idx == CTRL
        abort_req = ctrl_wr and ((pwdata >> 8) & 1) == 1 and busy
        stall_ab = self.nostall == 1 and (ev["txstall"] or ev["rxstall"])
        if ended:
            n_abortp = 0
        elif abort_req or stall_ab:
            n_abortp = 1
        else:
            n_abortp = abortp

        # errors
        eset = 0
        if cmd_wr and busy:
            eset |= 1
        if cmd_wr and self.en == 0:
            eset |= 2
        txdata_wr = wr and idx == TXDATA
        if txdata_wr and txl == 8:
            eset |= 4
        rxrd = rd and idx == RXDATA
        if rxrd and rxl == 0:
            eset |= 8
        if self.nostall == 1 and ev["txstall"]:
            eset |= 16
        if self.nostall == 1 and ev["rxstall"]:
            eset |= 32
        eclr = (pwdata & 0x3F) if (wr and idx == ERRSTAT) else 0
        n_err = (self.err & ~eclr & 0x3F) | eset

        # fifos
        new_tx = list(self.tx)
        if ev["pop"]:
            new_tx.pop(0)
        if txdata_wr and txl < 8:
            new_tx.append(pwdata & 0xFF)
        if ctrl_wr and ((pwdata >> 9) & 1):
            new_tx = []
        new_rx = list(self.rx)
        if rxrd and rxl > 0:
            new_rx.pop(0)
        if ev["push"]:
            new_rx.append(self.rsr)
        if ctrl_wr and ((pwdata >> 10) & 1):
            new_rx = []

        # poll time base
        if self.en == 0 or self.ptb == 0:
            n_ptb = self.polltime & 0xFF
        else:
            n_ptb = self.ptb - 1

        n_ic = self.ic
        if poll_start or to3:
            n_ic = (self.pollcfg >> 16) & 0xFF
        elif tick and seq == 3 and self.ic != 0:
            n_ic = self.ic - 1

        tosel = (self.polltime >> 8) & 1
        n_to = self.tocnt
        n_armed = self.armed
        if poll_start:
            n_to = (self.polltime >> 16) & 0xFFFF
            n_armed = 1 if n_to != 0 else 0
        elif tosel == 0:
            if tick and seq in (3, 4) and self.tocnt != 0:
                n_to = self.tocnt - 1
        else:
            if evaluate and self.tocnt != 0:
                n_to = self.tocnt - 1

        n_pstatus = self.pstatus
        n_pcount = self.pcount
        if cmd_acc:
            n_pcount = 0
        if evaluate:
            n_pstatus = self.rsr
            n_pcount = min(self.pcount + 1, 255)

        rclr = (pwdata & 0xD) if (wr and idx == RIS) else 0
        n_ris = (self.ris & ~rclr & 0xD) | self.pend
        n_pend = ended

        n_actpol = self.cpol if self.cs_n == 1 else self.actpol

        trans = pre_state == 2 and pre_timer == 0
        if sdly == 0:
            sh = trans
        else:
            sh = self.hist[sdly - 1]
        n_rsr = (((self.rsr << 1) | self.s2) & 0xFF) if sh else self.rsr
        n_hist = [trans, self.hist[0], self.hist[1]]
        n_s1 = miso & 1
        n_s2 = self.s1

        # commit
        self.state = n["state"]
        self.timer = n["timer"]
        self.bitcnt = n["bitcnt"]
        self.phase = n["phase"]
        self.remain = n["remain"]
        self.cs_n = n["cs_n"]
        self.desel = n["desel"]
        self.txbyte = n["txbyte"]
        self.opcode = n["opcode"]
        self.ftype = n["ftype"]
        self.seq = n_seq
        self.abortp = n_abortp
        self.err = n_err
        self.tx = new_tx
        self.rx = new_rx
        self.ptb = n_ptb
        self.ic = n_ic
        self.tocnt = n_to
        self.armed = n_armed
        self.pstatus = n_pstatus
        self.pcount = n_pcount
        self.ris = n_ris
        self.pend = n_pend
        self.irq = n_irq
        self.actpol = n_actpol
        self.rsr = n_rsr
        self.hist = n_hist
        self.s1 = n_s1
        self.s2 = n_s2

        if wr:
            if idx == CTRL:
                self.en = pwdata & 1
                self.cpol = (pwdata >> 1) & 1
                self.nostall = (pwdata >> 2) & 1
            elif idx == CLKDIV:
                self.clkdiv = pwdata & 0x3FF
            elif idx == CSTIME:
                self.cstime = pwdata & 0x00FF0F0F
            elif idx == CMD:
                if cmd_acc:
                    self.cmd = pwdata & 0x1FFFF
                    self.cmd_addr = self.addr
                    self.cmd_len = self.len
            elif idx == ADDR:
                self.addr = pwdata & 0xFFFFFFFF
            elif idx == LEN:
                self.len = pwdata & 0xFFFF
            elif idx == FIFOCTL:
                self.fifoctl = pwdata & 0x000F0F0F
            elif idx == POLLCFG:
                self.pollcfg = pwdata & 0x00FF07FF
            elif idx == POLLTIME:
                self.polltime = pwdata & 0xFFFF01FF
            elif idx == WRENOP:
                self.wrenop = pwdata & 0xFF
            elif idx == IE:
                self.ie = pwdata & 0x3F


# ---------------------------------------------------------------------------
# Harness
# ---------------------------------------------------------------------------
class Harness:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.miso_mode = "rand"
        self.in_reset = False
        self.ncycles = 0
        self.last_addr = 0

    def mk_addr(self, idx):
        return ((self.rng.getrandbits(20) << 12) | ((idx & 0x3FF) << 2)
                | self.rng.getrandbits(2))

    def obs_addr(self):
        if self.rng.random() < 0.9:
            idx = self.rng.randrange(19)
        else:
            idx = self.rng.randrange(19, 1024)
        return self.mk_addr(idx)

    def miso(self):
        if self.miso_mode == "one":
            return 1
        if self.miso_mode == "zero":
            return 0
        return self.rng.getrandbits(1)

    def check(self, addr):
        d = self.dut
        m = self.m
        idx = (addr >> 2) & 0x3FF
        exp = m.prdata(idx)
        got = int(d.PRDATA.value)
        assert got == exp, (f"cycle {self.ncycles}: PRDATA idx {idx} got {hex(got)} "
                            f"exp {hex(exp)}")
        for name, sig, e in (("PREADY", d.PREADY, 1), ("IRQ", d.IRQ, m.irq),
                             ("sck_o", d.sck_o, m.sck()), ("cs_n_o", d.cs_n_o, m.cs_n),
                             ("mosi_o", d.mosi_o, m.mosi())):
            g = int(sig.value)
            assert g == e, f"cycle {self.ncycles}: {name} got {g} exp {e}"
        return got

    async def cycle(self, psel=None, pen=0, pwrite=0, addr=None, wdata=None):
        d = self.dut
        rng = self.rng
        if psel is None:
            if rng.random() < 0.85:
                psel = 0
                pen = rng.getrandbits(1)
            else:
                psel = 1
                pen = 0
            pwrite = rng.getrandbits(1)
        if addr is None:
            addr = self.obs_addr()
        if wdata is None:
            wdata = rng.getrandbits(32)
        mi = self.miso()
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwrite
        d.PADDR.value = addr
        d.PWDATA.value = wdata
        d.miso_i.value = mi
        self.last_addr = addr
        await ReadOnly()
        got = self.check(addr)
        if self.in_reset:
            self.m.reset()
        else:
            self.m.step(psel, pen, pwrite, addr, wdata, mi)
        self.ncycles += 1
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        return got

    async def write(self, idx, val):
        a = self.mk_addr(idx)
        val &= 0xFFFFFFFF
        await self.cycle(1, 0, 1, a, val)
        await self.cycle(1, 1, 1, a, val)

    async def read(self, idx):
        a = self.mk_addr(idx)
        await self.cycle(1, 0, 0, a, None)
        return await self.cycle(1, 1, 0, a, None)

    async def idle(self, n):
        for i in range(n):
            await self.cycle()

    async def wait_for(self, cond, maxc=3000):
        n = 0
        while not cond(self.m):
            if n >= maxc:
                return False
            await self.cycle()
            n += 1
        return True

    async def wait_idle(self, maxc=6000):
        n = 0
        while self.m.seq != 0:
            if n == maxc:
                await self.write(CTRL, (self.m.en | (self.m.cpol << 1)) | 0x101)
            await self.cycle()
            n += 1
            if n > maxc + 3000:
                break
        await self.idle(2)

    async def drain_rx(self):
        k = 0
        while self.m.rx and k < 20:
            await self.read(RXDATA)
            k += 1

    async def async_reset(self, hold_cycles=2):
        d = self.dut
        await Timer(3, "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        await ReadOnly()
        self.m.reset()
        self.check(self.last_addr)
        await FallingEdge(d.PCLK)
        self.in_reset = True
        for i in range(hold_cycles):
            await self.cycle()
        self.in_reset = False
        d.PRESETn.value = 1


async def start(dut, seed=1):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.miso_i.value = 0
    dut.PRESETn.value = 0
    await RisingEdge(dut.PCLK)
    await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    h = Harness()
    h.setup(dut, seed)
    return h


async def config(h, div, sdly, setup, hold, desel, junk=True):
    r = h.rng
    jk = r.getrandbits(32) if junk else 0
    await h.write(CLKDIV, (div & 0xFF) | ((sdly & 3) << 8) | (jk & 0xFFFFFC00))
    await h.write(CSTIME, (setup & 0xF) | ((hold & 0xF) << 8) | ((desel & 0xFF) << 16)
                  | (jk & 0xFF00F0F0))


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
@cocotb.test()
async def test_registers(dut):
    h = await start(dut, 11)
    rng = h.rng
    await h.idle(12)
    for idx in range(19):
        await h.read(idx)
    for idx in (19, 20, 63, 100, 1023):
        await h.read(idx)
    for rep in range(4):
        for idx in (CLKDIV, CSTIME, ADDR, LEN, FIFOCTL, POLLCFG, POLLTIME, WRENOP, IE,
                    STATUS, REMAIN, RXDATA, POLLSTAT, MIS, 19, 0x3FF, RIS, ERRSTAT, 40):
            await h.write(idx, rng.getrandbits(32))
            await h.idle(1)
        for idx in range(19):
            await h.read(idx)
    for rep in range(8):
        await h.write(CTRL, rng.getrandbits(32))
        await h.idle(4)
    await h.write(CTRL, 0)
    await h.write(CMD, rng.getrandbits(32))
    await h.idle(3)
    await h.write(ERRSTAT, 0x1)
    await h.idle(3)
    await h.write(ERRSTAT, 0x2)
    await h.write(IE, 0x3F)
    await h.idle(5)
    await h.write(FIFOCTL, 0x00000F00)
    await h.idle(5)
    await h.write(CTRL, 1)
    await h.idle(40)
    await h.write(POLLTIME, 0)
    await h.idle(10)


@cocotb.test()
async def test_read_cmds(dut):
    h = await start(dut, 21)
    rng = h.rng
    await h.write(IE, 0x2F)
    await h.write(CTRL, 1)
    for i in range(14):
        div = rng.choice([0, 0, 1, 1, 2, 3])
        await config(h, div, rng.randrange(4), rng.randrange(4), rng.randrange(4),
                     rng.randrange(6))
        cpol = rng.getrandbits(1)
        await h.write(CTRL, 1 | (cpol << 1))
        al = rng.randrange(4)
        dm = rng.choice([0, 0, 1, 2, rng.randrange(16)])
        ln = rng.randrange(7)
        await h.write(ADDR, rng.getrandbits(32))
        await h.write(LEN, ln | (rng.getrandbits(16) << 16))
        await h.write(FIFOCTL, rng.getrandbits(32))
        await h.write(WRENOP, rng.getrandbits(8))
        await h.write(CMD, mkcmd(rng.getrandbits(8), al, dm, 0, 0, rng.getrandbits(1))
                      | (rng.getrandbits(15) << 17))
        await h.idle(rng.randrange(5))
        await h.write(ADDR, rng.getrandbits(32))
        await h.write(LEN, rng.randrange(100))
        await h.read(REMAIN)
        await h.wait_idle()
        await h.drain_rx()
        await h.read(RXDATA)
        await h.write(ERRSTAT, 0x3F)
        await h.write(RIS, rng.getrandbits(32))
        await h.idle(rng.randrange(6))


@cocotb.test()
async def test_write_cmds(dut):
    h = await start(dut, 31)
    rng = h.rng
    await h.write(IE, 0x11)
    await h.write(CTRL, 1)
    for i in range(13):
        div = rng.choice([0, 0, 1, 2])
        await config(h, div, rng.randrange(4), rng.randrange(3), rng.randrange(3),
                     rng.randrange(5))
        await h.write(CTRL, 1 | (rng.getrandbits(1) << 1))
        ln = rng.randrange(0, 13)
        pre = rng.randrange(0, min(ln, 8) + 1)
        txstart = rng.choice([0, 1, 2, 4, 8, rng.randrange(10)])
        for b in range(pre):
            await h.write(TXDATA, rng.getrandbits(32))
        await h.write(FIFOCTL, (txstart << 16) | rng.randrange(9) | (rng.randrange(9) << 8))
        await h.write(ADDR, rng.getrandbits(32))
        await h.write(LEN, ln)
        await h.write(CMD, mkcmd(rng.getrandbits(8), rng.randrange(4),
                                 rng.choice([0, 0, 3, rng.randrange(16)]), 1, 0,
                                 rng.getrandbits(1)))
        remaining = ln - pre
        cnt = 0
        while h.m.seq != 0 and cnt < 6000:
            m = h.m
            if remaining and len(m.tx) < 8 and rng.random() < 0.25:
                await h.write(TXDATA, rng.getrandbits(8))
                remaining -= 1
            elif (remaining == 0 and m.seq == 2 and m.state == 0 and m.desel == 0
                  and not m.abortp and len(m.tx) < ((m.fifoctl >> 16) & 0xF)):
                await h.write(CTRL, 0x101)
            else:
                await h.cycle()
            cnt += 1
        await h.wait_idle()
        await h.read(STATUS)
        await h.read(REMAIN)
        await h.write(CTRL, 1 | (1 << 9))
        await h.write(RIS, 0xF)
        await h.idle(rng.randrange(4))


@cocotb.test()
async def test_rx_stall(dut):
    h = await start(dut, 41)
    rng = h.rng
    await h.write(IE, 0x20)
    await h.write(CTRL, 1)
    for rep in range(3):
        await config(h, rep % 2, rng.randrange(4), 1, 1, 2)
        await h.write(FIFOCTL, (rng.randrange(9) << 8) | rng.randrange(9))
        await h.write(LEN, 14 + rep * 3)
        await h.write(ADDR, rng.getrandbits(32))
        await h.write(CMD, mkcmd(0x0B, 1 + (rep % 2), 8 * (rep % 2)))
        cnt = 0
        while h.m.seq != 0 and cnt < 4000:
            r = rng.random()
            if h.m.rx and r < 0.04:
                await h.read(RXDATA)
            elif r < 0.046:
                await h.write(CTRL, 1 | (1 << 10))
            else:
                await h.cycle()
            cnt += 1
        await h.wait_idle()
        await h.drain_rx()
    # nostall switched on while waiting in RXWAIT
    await h.write(CLKDIV, 0)
    await h.write(LEN, 12)
    await h.write(CMD, mkcmd(0x03))
    await h.wait_for(lambda m: m.state == 5, 2000)
    await h.idle(5)
    await h.write(CTRL, 1 | 4)
    await h.wait_idle()
    await h.read(ERRSTAT)
    await h.drain_rx()
    await h.write(ERRSTAT, 0x3F)
    await h.idle(4)


@cocotb.test()
async def test_nostall(dut):
    h = await start(dut, 51)
    rng = h.rng
    await h.write(IE, 0x3F)
    await h.write(CTRL, 1 | 4)
    await config(h, 1, 0, 1, 2, 3)
    # TX underrun
    await h.write(TXDATA, 0x5A)
    await h.write(LEN, 3)
    await h.write(CMD, mkcmd(0x02, 1, 0, 1))
    await h.wait_idle()
    await h.read(ERRSTAT)
    await h.write(ERRSTAT, 0x10)
    await h.write(RIS, 0x8)
    await h.idle(4)
    # RX overflow
    await h.write(LEN, 11)
    await h.write(CMD, mkcmd(0x03, 2, 2, 0))
    await h.wait_idle()
    await h.drain_rx()
    await h.write(ERRSTAT, 0x3F)
    await h.write(RIS, 0xF)
    # TX underrun at first data byte (empty fifo, TXSTART 0)
    await h.write(FIFOCTL, 0)
    await h.write(LEN, 2)
    await h.write(CMD, mkcmd(0x12, 0, 0, 1, 1, 1))
    await h.wait_idle()
    # nostall set while in TXWAIT
    await h.write(CTRL, 1)
    await h.write(LEN, 4)
    await h.write(TXDATA, 0xC3)
    await h.write(CMD, mkcmd(0x32, 0, 1, 1))
    await h.wait_for(lambda m: m.state == 4, 2000)
    await h.idle(7)
    await h.write(CTRL, 1 | 4)
    await h.wait_idle()
    await h.write(ERRSTAT, 0x3F)
    await h.write(CTRL, 1 | (3 << 9))
    for i in range(3):
        await h.write(CTRL, 1 | 4 | (rng.getrandbits(1) << 1))
        await h.write(LEN, rng.randrange(1, 4))
        await h.write(CMD, mkcmd(rng.getrandbits(8), rng.randrange(3), rng.randrange(3), 1))
        await h.idle(rng.randrange(10))
        await h.write(TXDATA, rng.getrandbits(8))
        await h.wait_idle()
        await h.write(CTRL, 1 | (3 << 9))
    await h.idle(5)


@cocotb.test()
async def test_poll(dut):
    h = await start(dut, 61)
    rng = h.rng
    await h.write(CTRL, 1)
    await h.write(IE, 0x0D)
    modes = ["rand", "one", "zero", "rand", "one", "rand", "rand", "one",
             "rand", "zero", "rand", "one", "rand"]
    for i, mode in enumerate(modes):
        presc = rng.randrange(4)
        interval = rng.randrange(5)
        timeout = rng.choice([0, 1, 2, 5, 9])
        if mode == "one" and i % 2 == 1:
            timeout = rng.choice([1, 3, 6])
        tosel = rng.getrandbits(1)
        bit = rng.randrange(8)
        await config(h, rng.randrange(2), rng.randrange(4), rng.randrange(3),
                     rng.randrange(3), rng.randrange(4))
        await h.write(POLLCFG, rng.getrandbits(8) | (bit << 8) | (interval << 16)
                      | (rng.getrandbits(8) << 24))
        await h.write(POLLTIME, presc | (tosel << 8) | (timeout << 16) | (rng.getrandbits(7) << 9))
        await h.write(WRENOP, rng.getrandbits(8))
        await h.write(LEN, rng.randrange(3))
        await h.write(ADDR, rng.getrandbits(32))
        h.miso_mode = mode
        await h.write(CMD, mkcmd(rng.getrandbits(8), rng.randrange(3), rng.randrange(3), 0, 1,
                                 rng.getrandbits(1)))
        n = 0
        toggled = False
        while h.m.seq != 0 and n < 5000:
            if n == 1500:
                await h.write(CTRL, 0x101)
            elif (i in (3, 6)) and not toggled and h.m.seq == 3:
                toggled = True
                await h.write(CTRL, 0)
                await h.idle(30)
                await h.read(POLLSTAT)
                await h.write(CTRL, 1)
            elif rng.random() < 0.05:
                await h.read(POLLSTAT)
            else:
                await h.cycle()
            n += 1
        await h.wait_idle()
        h.miso_mode = "rand"
        await h.drain_rx()
        await h.read(POLLSTAT)
        await h.read(STATUS)
        await h.write(RIS, 0xF)
        await h.idle(rng.randrange(5))


@cocotb.test()
async def test_abort(dut):
    h = await start(dut, 71)
    rng = h.rng
    await h.write(CTRL, 1)
    await h.write(IE, 0x08)
    await h.write(CTRL, 0x101)  # abort while idle does nothing
    await h.idle(5)
    for i in range(18):
        await config(h, rng.randrange(3), rng.randrange(4), rng.randrange(4),
                     rng.randrange(4), rng.randrange(6))
        kind = rng.randrange(4)
        h.miso_mode = "rand"
        if kind == 0:
            await h.write(LEN, rng.randrange(11))
            cmd = mkcmd(rng.getrandbits(8), rng.randrange(4), rng.randrange(4), 0, 0,
                        rng.getrandbits(1))
        elif kind == 1:
            ln = rng.randrange(1, 7)
            await h.write(LEN, ln)
            for b in range(rng.randrange(ln + 1)):
                await h.write(TXDATA, rng.getrandbits(8))
            await h.write(FIFOCTL, rng.randrange(10) << 16)
            cmd = mkcmd(rng.getrandbits(8), rng.randrange(4), rng.randrange(3), 1, 0,
                        rng.getrandbits(1))
        elif kind == 2:
            h.miso_mode = "one"
            await h.write(LEN, 0)
            await h.write(POLLCFG, rng.getrandbits(11) | (rng.randrange(4) << 16))
            await h.write(POLLTIME, rng.randrange(3))
            cmd = mkcmd(0x05, 0, 0, 0, 1, 1)
        else:
            await h.write(LEN, rng.randrange(3))
            cmd = mkcmd(rng.getrandbits(8), 1, rng.randrange(1, 16), 0, 0, 1)
        await h.write(ADDR, rng.getrandbits(32))
        await h.write(CMD, cmd)
        delay = rng.choice([0, 1, 2, 3, 5, 8, 13, 20, rng.randrange(300)])
        await h.idle(delay)
        await h.write(CTRL, 1 | (1 << 8) | (rng.getrandbits(1) << 1))
        await h.idle(rng.randrange(4))
        if rng.random() < 0.3:
            await h.write(CTRL, 0x101)
        await h.wait_idle()
        await h.read(REMAIN)
        await h.drain_rx()
        await h.write(CTRL, 1 | (3 << 9))
        await h.write(RIS, 0xF)
    h.miso_mode = "rand"
    await h.idle(5)


@cocotb.test()
async def test_errors_irq(dut):
    h = await start(dut, 81)
    rng = h.rng
    await h.write(IE, 0x3F)
    await h.write(FIFOCTL, 3 | (2 << 8))
    await h.write(CMD, mkcmd(0x9F))  # disabled
    await h.idle(3)
    await h.write(ERRSTAT, 0x2)
    await h.write(CTRL, 1)
    for i in range(10):
        await h.write(TXDATA, (i * 37) & 0xFF)
    await h.write(ERRSTAT, 0x4)
    await h.write(CTRL, 1 | (1 << 9))
    await h.read(RXDATA)
    await h.idle(2)
    await h.write(ERRSTAT, 0x8)
    await h.write(CLKDIV, 0)
    await h.write(LEN, 5)
    await h.write(CMD, mkcmd(0x03, 1))
    await h.write(CMD, mkcmd(0x05))  # busy
    await h.write(CTRL, 0)
    await h.write(CMD, mkcmd(0x06))  # busy and disabled
    await h.wait_idle()
    await h.write(CTRL, 1)
    await h.idle(3)
    await h.write(IE, 0x01)
    await h.idle(3)
    await h.write(RIS, 0x1)
    await h.idle(3)
    await h.write(IE, 0x22)
    await h.idle(3)
    await h.drain_rx()
    await h.read(RXDATA)
    await h.write(ERRSTAT, 0x15)
    await h.write(ERRSTAT, 0x3F)
    await h.write(IE, 0x30)
    for i in range(6):
        await h.write(FIFOCTL, rng.getrandbits(32))
        await h.write(TXDATA, rng.getrandbits(8))
        await h.idle(2)
    await h.write(CTRL, 1 | (3 << 9))
    await h.idle(4)
    await h.write(IE, 0x3F)
    await h.write(RIS, 0x3F)
    await h.idle(4)


@cocotb.test()
async def test_corners(dut):
    h = await start(dut, 91)
    await h.write(CTRL, 1)
    await h.write(IE, 0x3F)
    await config(h, 1, 0, 1, 2, 2, junk=False)
    # abort on the frame-end edge of the command frame: ends DONE
    await h.write(LEN, 0)
    await h.write(CMD, mkcmd(0xAB))
    if await h.wait_for(lambda m: m.seq == 2 and m.state == 6 and m.timer == 1):
        await h.write(CTRL, 0x101)
    await h.wait_idle()
    await h.write(RIS, 0xF)
    # CMD on the end edge: rejected busy
    await h.write(CMD, mkcmd(0xB9))
    if await h.wait_for(lambda m: m.seq == 2 and m.state == 6 and m.timer == 1):
        await h.write(CMD, mkcmd(0x66))
    await h.wait_idle()
    await h.write(ERRSTAT, 0x3F)
    # RIS clear on the set edge
    await h.write(CMD, mkcmd(0xC7))
    if await h.wait_for(lambda m: m.seq == 2 and m.state == 6 and m.timer == 0):
        await h.write(RIS, 0x1)
    await h.idle(3)
    await h.write(RIS, 0x1)
    # CMD immediately after end
    await h.write(CMD, mkcmd(0x11, 0, 0, 0, 0, 1))
    if await h.wait_for(lambda m: m.seq == 0, 2000):
        await h.write(CMD, mkcmd(0x22))
    await h.wait_idle()
    # RXUNF together with push
    await h.write(LEN, 2)
    await h.write(CMD, mkcmd(0x03))
    if await h.wait_for(lambda m: m.state == 3 and m.timer == 1 and m.bitcnt == 0
                        and m.phase == 3 and not m.rx):
        await h.read(RXDATA)
    await h.wait_idle()
    await h.drain_rx()
    await h.write(ERRSTAT, 0x3F)
    # RX flush together with push
    await h.write(LEN, 3)
    await h.write(CMD, mkcmd(0x03))
    if await h.wait_for(lambda m: m.state == 3 and m.timer == 1 and m.bitcnt == 0
                        and m.phase == 3):
        await h.write(CTRL, 1 | (1 << 10))
    await h.wait_idle()
    await h.drain_rx()
    # TXOVF together with fetch
    for i in range(8):
        await h.write(TXDATA, 0x30 + i)
    await h.write(LEN, 3)
    await h.write(CMD, mkcmd(0x02, 0, 0, 1))
    if await h.wait_for(lambda m: m.state == 3 and m.timer == 1 and m.bitcnt == 0
                        and m.phase == 0):
        await h.write(TXDATA, 0x99)
    await h.wait_idle()
    # TX flush together with fetch
    await h.write(CTRL, 1 | (1 << 9))
    for i in range(4):
        await h.write(TXDATA, 0x81 + i)
    await h.write(LEN, 1)
    await h.write(CMD, mkcmd(0x02, 0, 0, 1))
    if await h.wait_for(lambda m: m.state == 3 and m.timer == 1 and m.bitcnt == 0
                        and m.phase == 0):
        await h.write(CTRL, 1 | (1 << 9))
    await h.wait_idle()
    await h.write(ERRSTAT, 0x3F)
    # ERRSTAT clear on the TX stall edge
    await h.write(CTRL, 1 | 4)
    await h.write(TXDATA, 0x77)
    await h.write(LEN, 2)
    await h.write(CMD, mkcmd(0x02, 0, 0, 1))
    if await h.wait_for(lambda m: m.state == 3 and m.timer == 1 and m.bitcnt == 0
                        and m.phase == 3):
        await h.write(ERRSTAT, 0x10)
    await h.wait_idle()
    await h.write(ERRSTAT, 0x3F)
    await h.write(CTRL, 1)
    # abort exactly in SETUP and in desel gap after WREN
    await config(h, 0, 1, 5, 1, 6, junk=False)
    await h.write(CMD, mkcmd(0x20, 1, 0, 0, 0, 1))
    if await h.wait_for(lambda m: m.state == 1 and m.timer == 4):
        await h.write(CTRL, 0x101)
    await h.wait_idle()
    await h.write(CMD, mkcmd(0x20, 1, 0, 0, 0, 1))
    if await h.wait_for(lambda m: m.seq == 2 and m.state == 0 and m.desel == 5):
        await h.write(CTRL, 0x101)
    await h.wait_idle()
    # PRESC 0, interval 0, poll
    await h.write(POLLTIME, (1 << 8) | (2 << 16))
    await h.write(POLLCFG, 0x05 | (7 << 8))
    h.miso_mode = "one"
    await h.write(CMD, mkcmd(0x02, 0, 0, 0, 1, 1))
    await h.wait_idle()
    await h.write(POLLTIME, (3 << 16))
    await h.write(CMD, mkcmd(0x02, 0, 0, 0, 1))
    await h.wait_idle()
    h.miso_mode = "zero"
    await h.write(CMD, mkcmd(0x02, 0, 0, 0, 1))
    await h.wait_idle()
    h.miso_mode = "rand"
    await h.idle(5)


@cocotb.test()
async def test_cpol_en(dut):
    h = await start(dut, 101)
    await h.idle(4)
    await h.write(CTRL, 2)
    await h.idle(4)
    await h.write(CTRL, 3)
    await config(h, 1, 2, 2, 1, 3, junk=False)
    await h.write(LEN, 2)
    await h.write(ADDR, 0xA5C3_0F96)
    await h.write(CMD, mkcmd(0xA5, 2, 2))
    if await h.wait_for(lambda m: m.state == 2):
        await h.write(CTRL, 1)
    await h.idle(20)
    await h.write(CTRL, 0)   # EN cleared mid-operation: keeps running
    await h.wait_idle()
    await h.idle(3)
    await h.write(CTRL, 3)
    await h.write(TXDATA, 0x3C)
    await h.write(LEN, 1)
    await h.write(CMD, mkcmd(0x5A, 1, 0, 1))
    await h.wait_idle()
    await h.write(CTRL, 1)
    await h.idle(3)
    await h.drain_rx()
    await h.idle(3)


@cocotb.test()
async def test_async_reset(dut):
    h = await start(dut, 111)
    rng = h.rng
    await h.write(CTRL, 1)
    await h.write(IE, 0x3F)
    await config(h, 1, 1, 1, 1, 2)
    await h.write(LEN, 4)
    for i in range(3):
        await h.write(TXDATA, rng.getrandbits(8))
    await h.write(ADDR, rng.getrandbits(32))
    await h.write(CMD, mkcmd(0x02, 1, 0, 1, 0, 1))
    await h.idle(60)
    await h.async_reset(3)
    await h.idle(5)
    for idx in range(19):
        await h.read(idx)
    await h.write(CTRL, 1)
    await h.write(LEN, 3)
    await h.write(CMD, mkcmd(0x03, 1))
    await h.idle(25)
    await h.async_reset(2)
    await h.idle(5)
    await h.write(CTRL, 1)
    await h.write(CLKDIV, 0)
    await h.write(LEN, 2)
    await h.write(CMD, mkcmd(0x0B, 2, 4))
    await h.wait_idle()
    await h.drain_rx()
    await h.idle(4)


async def random_run(h, ncyc):
    rng = h.rng
    await h.write(CTRL, 1)
    start_c = h.ncycles
    while h.ncycles - start_c < ncyc:
        r = rng.random()
        if r < 0.28:
            await h.idle(rng.randrange(1, 30))
        elif r < 0.38:
            await h.write(TXDATA, rng.getrandbits(32))
        elif r < 0.46:
            await h.read(RXDATA)
        elif r < 0.53:
            await h.write(CMD, rng.getrandbits(17) | (rng.getrandbits(15) << 17))
        elif r < 0.56:
            await h.write(LEN, rng.randrange(12) | (rng.getrandbits(16) << 16))
        elif r < 0.58:
            await h.write(ADDR, rng.getrandbits(32))
        elif r < 0.62:
            v = (1 if rng.random() < 0.85 else 0) | (rng.getrandbits(1) << 1)
            if rng.random() < 0.15:
                v |= 4
            if rng.random() < 0.2:
                v |= 1 << 8
            if rng.random() < 0.1:
                v |= 1 << 9
            if rng.random() < 0.1:
                v |= 1 << 10
            await h.write(CTRL, v | (rng.getrandbits(5) << 3) & 0xF8)
        elif r < 0.64:
            await h.write(CLKDIV, rng.randrange(3) | (rng.randrange(4) << 8)
                          | (rng.getrandbits(22) << 10))
        elif r < 0.66:
            ds = rng.choice([0, 1, 2, 5, rng.randrange(256)])
            await h.write(CSTIME, rng.randrange(16) | (rng.randrange(16) << 8) | (ds << 16))
        elif r < 0.69:
            await h.write(FIFOCTL, rng.getrandbits(32))
        elif r < 0.72:
            await h.write(ERRSTAT, rng.getrandbits(32))
        elif r < 0.75:
            await h.write(RIS, rng.getrandbits(32))
        elif r < 0.77:
            await h.write(IE, rng.getrandbits(32))
        elif r < 0.79:
            await h.write(POLLCFG, rng.getrandbits(11) | (rng.randrange(6) << 16))
        elif r < 0.81:
            await h.write(POLLTIME, rng.randrange(4) | (rng.getrandbits(1) << 8)
                          | (rng.randrange(20) << 16))
        elif r < 0.82:
            await h.write(WRENOP, rng.getrandbits(32))
        elif r < 0.90:
            await h.read(rng.randrange(19))
        elif r < 0.92:
            await h.write(rng.choice([STATUS, REMAIN, POLLSTAT, MIS, RXDATA,
                                      rng.randrange(19, 1024)]), rng.getrandbits(32))
        else:
            h.miso_mode = rng.choice(["rand", "rand", "one", "zero"])
    h.miso_mode = "rand"
    await h.idle(5)


@cocotb.test()
async def test_random_a(dut):
    h = await start(dut, 1234)
    await random_run(h, 9000)


@cocotb.test()
async def test_random_b(dut):
    h = await start(dut, 98765)
    await h.write(IE, 0x3F)
    await random_run(h, 9000)
