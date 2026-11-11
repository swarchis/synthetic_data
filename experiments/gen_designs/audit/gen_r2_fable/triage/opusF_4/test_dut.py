import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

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

READ_OFFS = [i * 4 for i in range(19)] + [0x4C, 0x50, 0x80, 0x100, 0x7FC, 0xFFC]


class Model:
    def reset(self):
        self.en = 0
        self.cpol = 0
        self.nostall = 0
        self.clkdiv = 3
        self.cstime = 0x00030101
        self.cmd = 0
        self.addr = 0
        self.lenr = 0
        self.fifoctl = 0
        self.err = 0
        self.pollcfg = 0x00100005
        self.polltime = 0x0000000F
        self.pstatus = 0
        self.pcount = 0
        self.tocnt = 0
        self.wrenop = 6
        self.ie = 0
        self.ris_st = 0
        self.pend = 0
        self.irq = 0
        self.cmd_addr = 0
        self.cmd_len = 0
        self.seq = 0
        self.abortp = 0
        self.state = 0
        self.timer = 0
        self.bitcnt = 0
        self.phase = 0
        self.remain = 0
        self.desel = 0
        self.cs_n = 1
        self.txbyte = 0
        self.opc = 0
        self.fk = 0
        self.shift = 0
        self.s1 = 0
        self.s2 = 0
        self.apol = 0
        self.ptb = 0
        self.interval = 0
        self.armed = 0
        self.tx = []
        self.rx = []
        self.hist = [0, 0, 0]

    def texp(self):
        return 1 if (self.armed and self.tocnt == 0) else 0

    def ris(self):
        txl = len(self.tx)
        rxl = len(self.rx)
        r = self.ris_st
        if self.err:
            r |= 2
        if txl <= (self.fifoctl & 0xF):
            r |= 0x10
        if rxl > ((self.fifoctl >> 8) & 0xF):
            r |= 0x20
        return r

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
        v |= (1 if txl == 0 else 0) << 24
        v |= (1 if txl == 8 else 0) << 25
        v |= (1 if rxl == 0 else 0) << 26
        v |= (1 if rxl == 8 else 0) << 27
        return v

    def read(self, addr):
        off = (addr >> 2) & 0x3FF
        if off == 0:
            return self.en | (self.cpol << 1) | (self.nostall << 2)
        if off == 1:
            return self.status()
        if off == 2:
            return self.clkdiv
        if off == 3:
            return self.cstime
        if off == 4:
            return self.cmd
        if off == 5:
            return self.addr
        if off == 6:
            return self.lenr
        if off == 7:
            return self.remain
        if off == 9:
            return self.rx[0] if self.rx else 0
        if off == 10:
            return self.fifoctl
        if off == 11:
            return self.err
        if off == 12:
            return self.pollcfg
        if off == 13:
            return self.polltime
        if off == 14:
            return self.pstatus | (self.pcount << 8) | (self.tocnt << 16)
        if off == 15:
            return self.wrenop
        if off == 16:
            return self.ie
        if off == 17:
            return self.ris()
        if off == 18:
            return self.ris() & self.ie
        return 0

    def sck(self):
        if self.state == 3:
            return 1
        if self.state == 2:
            return 0
        return self.apol

    def mosi(self):
        if self.state not in (2, 3):
            return 0
        if self.phase == 0:
            return (self.opc >> self.bitcnt) & 1
        if self.phase == 1:
            return (self.cmd_addr >> self.bitcnt) & 1
        if self.phase == 3 and self.fk == 2 and ((self.cmd >> 14) & 1):
            return (self.txbyte >> self.bitcnt) & 1
        return 0

    def step(self, psel, pen, pwr, paddr, pwdata, miso):
        wr = bool(psel) and bool(pen) and bool(pwr)
        rd = bool(psel) and bool(pen) and not pwr
        off = (paddr >> 2) & 0x3FF
        txl = len(self.tx)
        rxl = len(self.rx)
        busy = self.seq != 0
        texp = self.texp()
        tick = self.en == 1 and self.ptb == 0
        presc = self.polltime & 0xFF
        tosel = (self.polltime >> 8) & 1
        timeout = (self.polltime >> 16) & 0xFFFF
        interval_v = (self.pollcfg >> 16) & 0xFF
        pbit = (self.pollcfg >> 8) & 7
        cmd = self.cmd
        dirw = (cmd >> 14) & 1
        alen = (cmd >> 8) & 3
        dummy = (cmd >> 10) & 0xF
        div = self.clkdiv & 0xFF
        sdly = (self.clkdiv >> 8) & 3
        setup_v = self.cstime & 0xF
        hold_v = (self.cstime >> 8) & 0xF
        desel_v = (self.cstime >> 16) & 0xFF
        txstart = (self.fifoctl >> 16) & 0xF

        w_ctrl = wr and off == 0
        cmd_wr = wr and off == 4
        cmd_acc = cmd_wr and self.en == 1 and not busy
        txpush = wr and off == 8
        rxpop = rd and off == 9
        txflush = w_ctrl and ((pwdata >> 9) & 1) == 1
        rxflush = w_ctrl and ((pwdata >> 10) & 1) == 1
        abort_req = w_ctrl and ((pwdata >> 8) & 1) == 1 and busy

        err_set = 0
        if cmd_wr and busy:
            err_set |= 1
        if cmd_wr and self.en == 0:
            err_set |= 2
        if txpush and txl == 8:
            err_set |= 4
        if rxpop and rxl == 0:
            err_set |= 8

        # ---------------- engine ----------------
        st = self.state
        tm = self.timer
        bc = self.bitcnt
        ph = self.phase
        rem = self.remain
        cs = self.cs_n
        txb = self.txbyte
        opc = self.opc
        fk = self.fk
        n_desel = self.desel - 1 if self.desel else 0
        tx_pop = False
        rx_push = -1
        stall_tx = False
        stall_rx = False
        frame_end = False
        old_fk = self.fk
        old_shift = self.shift
        old_tx0 = self.tx[0] if self.tx else 0

        def start_bit():
            nonlocal st, tm
            st = 2
            tm = div

        def enter_hold():
            nonlocal st, tm
            st = 6
            tm = hold_v

        def fetch():
            nonlocal st, bc, txb, tx_pop, stall_tx
            if txl > 0:
                tx_pop = True
                txb = old_tx0
                bc = 7
                start_bit()
            else:
                st = 4
                stall_tx = True

        def store():
            nonlocal st, bc, rem, rx_push, stall_rx
            if old_fk == 4:
                rem = (rem - 1) & 0xFFFF
                enter_hold()
            elif rxl < 8:
                rx_push = old_shift
                was = rem
                rem = (rem - 1) & 0xFFFF
                if was == 1:
                    enter_hold()
                else:
                    bc = 7
                    start_bit()
            else:
                st = 5
                stall_rx = True

        def data_follows():
            nonlocal ph, bc
            ph = 3
            if old_fk == 2 and dirw:
                fetch()
            else:
                bc = 7
                start_bit()

        has_addr = old_fk == 2 and alen in (1, 2)
        has_dummy = old_fk == 2 and dummy > 0

        s0 = self.state
        if s0 == 0:
            req = self.seq in (1, 2, 4)
            lvl_ok = True
            if self.seq == 2 and dirw and self.cmd_len != 0:
                lvl_ok = txl >= txstart
            if req and self.abortp == 0 and self.desel == 0 and lvl_ok:
                cs = 0
                st = 1
                tm = setup_v
                ph = 0
                bc = 7
                fk = self.seq
                if fk == 1:
                    rem = 0
                    opc = self.wrenop & 0xFF
                elif fk == 2:
                    rem = self.cmd_len
                    opc = cmd & 0xFF
                else:
                    rem = 1
                    opc = self.pollcfg & 0xFF
        elif s0 == 1:
            if self.abortp:
                enter_hold()
            elif tm == 0:
                start_bit()
            else:
                tm -= 1
        elif s0 == 2:
            if tm == 0:
                st = 3
                tm = div
            else:
                tm -= 1
        elif s0 == 3:
            if tm != 0:
                tm -= 1
            elif self.abortp:
                enter_hold()
            elif bc != 0:
                bc -= 1
                start_bit()
            else:
                if ph == 0:
                    if has_addr:
                        ph = 1
                        bc = 23 if alen == 1 else 31
                        start_bit()
                    elif has_dummy:
                        ph = 2
                        bc = dummy - 1
                        start_bit()
                    elif rem != 0:
                        data_follows()
                    else:
                        enter_hold()
                elif ph == 1:
                    if has_dummy:
                        ph = 2
                        bc = dummy - 1
                        start_bit()
                    elif rem != 0:
                        data_follows()
                    else:
                        enter_hold()
                elif ph == 2:
                    if rem != 0:
                        data_follows()
                    else:
                        enter_hold()
                else:
                    if old_fk == 2 and dirw:
                        was = rem
                        rem = (rem - 1) & 0xFFFF
                        if was == 1:
                            enter_hold()
                        else:
                            fetch()
                    else:
                        store()
        elif s0 == 4:
            if self.abortp:
                enter_hold()
            else:
                fetch()
        elif s0 == 5:
            if self.abortp:
                enter_hold()
            else:
                store()
        else:
            if tm == 0:
                cs = 1
                st = 0
                n_desel = desel_v
                frame_end = True
            else:
                tm -= 1

        # ---------------- sequencer ----------------
        seq = self.seq
        nseq = seq
        ends = 0
        n_int = self.interval
        n_to = self.tocnt
        n_arm = self.armed
        n_ps = self.pstatus
        n_pc = self.pcount
        evaluated = False
        if seq == 0:
            if cmd_acc:
                nseq = 1 if ((pwdata >> 16) & 1) else 2
        elif seq == 3:
            if self.abortp:
                ends = 8
            elif texp:
                ends = 4
            elif self.interval == 0:
                nseq = 4
            if tick and self.interval != 0:
                n_int = self.interval - 1
        else:
            if frame_end:
                if self.abortp:
                    ends = 8
                elif seq == 1:
                    nseq = 2
                elif seq == 2:
                    if (cmd >> 15) & 1:
                        nseq = 3
                        n_int = interval_v
                        n_to = timeout
                        n_arm = 1 if timeout != 0 else 0
                    else:
                        ends = 1
                else:
                    evaluated = True
                    n_ps = self.shift
                    if self.pcount != 255:
                        n_pc = self.pcount + 1
                    if ((self.shift >> pbit) & 1) == 0:
                        ends = 1
                    elif texp:
                        ends = 4
                    else:
                        nseq = 3
                        n_int = interval_v
            elif self.abortp and s0 == 0:
                ends = 8

        if tosel == 0:
            if tick and seq in (3, 4) and self.tocnt != 0:
                n_to = self.tocnt - 1
        else:
            if evaluated and self.tocnt != 0:
                n_to = self.tocnt - 1

        if ends:
            nseq = 0
            nab = 0
        elif self.abortp:
            nab = 1
        elif abort_req or (self.nostall and (stall_tx or stall_rx)):
            nab = 1
        else:
            nab = 0

        if self.nostall and stall_tx:
            err_set |= 16
        if self.nostall and stall_rx:
            err_set |= 32

        # ---------------- fifos ----------------
        ntx = list(self.tx)
        if tx_pop:
            ntx.pop(0)
        if txpush and txl < 8:
            ntx.append(pwdata & 0xFF)
        if txflush:
            ntx = []
        nrx = list(self.rx)
        if rxpop and rxl > 0:
            nrx.pop(0)
        if rx_push >= 0:
            nrx.append(rx_push)
        if rxflush:
            nrx = []

        # ---------------- irq / ris / err ----------------
        n_irq = 1 if (self.ris() & self.ie) else 0
        n_ris = self.ris_st
        if wr and off == 17:
            n_ris &= ~(pwdata & 0xD)
        n_ris |= self.pend
        n_err = self.err
        if wr and off == 11:
            n_err &= ~(pwdata & 0x3F)
        n_err |= err_set

        # ---------------- misc ----------------
        n_ptb = presc if (self.en == 0 or self.ptb == 0) else self.ptb - 1
        n_apol = self.cpol if self.cs_n == 1 else self.apol
        lh_now = 1 if (s0 == 2 and self.timer == 0) else 0
        flag = lh_now if sdly == 0 else self.hist[sdly - 1]
        n_shift = (((self.shift << 1) | self.s2) & 0xFF) if flag else self.shift
        n_hist = [lh_now, self.hist[0], self.hist[1]]
        n_s1 = miso & 1
        n_s2 = self.s1

        # ---------------- commit ----------------
        if cmd_acc:
            self.cmd = pwdata & 0x1FFFF
            self.cmd_addr = self.addr
            self.cmd_len = self.lenr
            n_pc = 0
        if wr:
            if off == 0:
                self.en = pwdata & 1
                self.cpol = (pwdata >> 1) & 1
                self.nostall = (pwdata >> 2) & 1
            elif off == 2:
                self.clkdiv = pwdata & 0x3FF
            elif off == 3:
                self.cstime = pwdata & 0x00FF0F0F
            elif off == 5:
                self.addr = pwdata & 0xFFFFFFFF
            elif off == 6:
                self.lenr = pwdata & 0xFFFF
            elif off == 10:
                self.fifoctl = pwdata & 0x000F0F0F
            elif off == 12:
                self.pollcfg = pwdata & 0x00FF07FF
            elif off == 13:
                self.polltime = pwdata & 0xFFFF01FF
            elif off == 15:
                self.wrenop = pwdata & 0xFF
            elif off == 16:
                self.ie = pwdata & 0x3F

        self.state = st
        self.timer = tm
        self.bitcnt = bc
        self.phase = ph
        self.remain = rem
        self.cs_n = cs
        self.txbyte = txb
        self.opc = opc
        self.fk = fk
        self.desel = n_desel
        self.seq = nseq
        self.abortp = nab
        self.interval = n_int
        self.tocnt = n_to
        self.armed = n_arm
        self.pstatus = n_ps
        self.pcount = n_pc
        self.tx = ntx
        self.rx = nrx
        self.irq = n_irq
        self.ris_st = n_ris
        self.pend = ends
        self.err = n_err
        self.ptb = n_ptb
        self.apol = n_apol
        self.shift = n_shift
        self.hist = n_hist
        self.s1 = n_s1
        self.s2 = n_s2


class TB:
    def init(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.cyc = 0
        self.miso_mode = 0
        self.miso_const = 0
        self.ridx = 0
        self.ctrl = 0
        self.last = 0

    def check(self, addr):
        d = self.dut
        m = self.m
        got = int(d.PRDATA.value)
        exp = m.read(addr)
        self.last = got
        assert got == exp, "cyc %d PRDATA@%s got %s exp %s" % (self.cyc, hex(addr), hex(got), hex(exp))
        g = int(d.cs_n_o.value)
        assert g == m.cs_n, "cyc %d cs_n_o got %d exp %d" % (self.cyc, g, m.cs_n)
        g = int(d.sck_o.value)
        assert g == m.sck(), "cyc %d sck_o got %d exp %d" % (self.cyc, g, m.sck())
        g = int(d.mosi_o.value)
        assert g == m.mosi(), "cyc %d mosi_o got %d exp %d" % (self.cyc, g, m.mosi())
        g = int(d.IRQ.value)
        assert g == m.irq, "cyc %d IRQ got %d exp %d" % (self.cyc, g, m.irq)
        g = int(d.PREADY.value)
        assert g == 1, "cyc %d PREADY not 1" % self.cyc

    async def tick(self, psel=None, pen=0, pwr=0, addr=None, wdata=None, step=True):
        d = self.dut
        rng = self.rng
        if psel is None:
            if rng.random() < 0.1:
                psel = 1
                pen = 0
            else:
                psel = 0
                pen = rng.getrandbits(1)
            pwr = rng.getrandbits(1)
        if addr is None:
            addr = READ_OFFS[self.ridx % len(READ_OFFS)]
            self.ridx += 1
            if rng.random() < 0.25:
                addr |= (rng.getrandbits(20) << 12) | rng.getrandbits(2)
        if wdata is None:
            wdata = rng.getrandbits(32)
        if self.miso_mode == 0:
            miso = rng.getrandbits(1)
        else:
            miso = self.miso_const
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = wdata
        d.miso_i.value = miso
        await ReadOnly()
        self.check(addr)
        await RisingEdge(d.PCLK)
        if step:
            self.m.step(psel, pen, pwr, addr, wdata, miso)
        self.cyc += 1
        await FallingEdge(d.PCLK)
        return self.last

    async def wr(self, addr, data):
        await self.tick(1, 0, 1, addr, data)
        await self.tick(1, 1, 1, addr, data)

    async def rd(self, addr):
        await self.tick(1, 0, 0, addr, 0)
        return await self.tick(1, 1, 0, addr, 0)

    async def idle(self, n):
        for _ in range(n):
            await self.tick()


async def start(dut):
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


async def make_tb(dut, seed):
    await start(dut)
    tb = TB()
    tb.init(dut, seed)
    return tb


async def set_ctrl(tb, en, cpol, nostall, extra=0):
    tb.ctrl = (en & 1) | ((cpol & 1) << 1) | ((nostall & 1) << 2)
    await tb.wr(A_CTRL, tb.ctrl | extra)


async def wait_idle(tb, cap=8000):
    m = tb.m
    t0 = tb.cyc
    while m.seq != 0 or m.state != 0 or m.desel != 0 or m.pend:
        assert tb.cyc - t0 < cap, "timeout waiting for idle"
        await tb.tick()


async def misc_action(tb, rng, maxlen):
    m = tb.m
    k = rng.randint(0, 12)
    if k == 0:
        tb.ctrl ^= 2
        await tb.wr(A_CTRL, tb.ctrl)
    elif k == 1:
        await tb.wr(A_CMD, rng.getrandbits(32) & ~0x8000)
    elif k == 2:
        await tb.wr(A_ERRSTAT, rng.getrandbits(32))
    elif k == 3:
        await tb.wr(A_RIS, rng.getrandbits(32))
    elif k == 4:
        await tb.wr(A_CLKDIV, (m.clkdiv & 0x300) | rng.choice([0, 1, 2, 3]))
    elif k == 5:
        await tb.wr(A_CSTIME, rng.randint(0, 4) | (rng.randint(0, 4) << 8) | (rng.randint(0, 6) << 16))
    elif k == 6:
        await tb.wr(A_ADDR, rng.getrandbits(32))
    elif k == 7:
        await tb.wr(A_LEN, rng.randint(0, maxlen))
    elif k == 8:
        await tb.wr(A_FIFOCTL, rng.randint(0, 15) | (rng.randint(0, 15) << 8) | (rng.randint(0, 8) << 16))
    elif k == 9:
        await tb.wr(A_WRENOP, rng.getrandbits(32))
    elif k == 10:
        await tb.wr(A_IE, rng.getrandbits(32))
    elif k == 11:
        await tb.wr(A_CTRL, tb.ctrl | rng.choice([0x200, 0x400, 0x600]))
    else:
        await tb.rd(rng.choice(READ_OFFS))


async def drive_op(tb, rng, cap=3000, push_p=0.15, read_p=0.15, abort_p=0.004,
                   misc_p=0.05, hook=None, maxlen=10):
    m = tb.m
    t0 = tb.cyc
    last_abort = -100000
    while m.seq != 0:
        el = tb.cyc - t0
        if hook is not None:
            hook(el)
        assert el < cap + 8000, "operation did not finish"
        if el > cap and tb.cyc - last_abort > 400:
            last_abort = tb.cyc
            await tb.wr(A_CTRL, tb.ctrl | 0x100)
            continue
        r = rng.random()
        if r < push_p:
            if len(m.tx) < 8 or rng.random() < 0.05:
                await tb.wr(A_TXDATA, rng.getrandbits(32))
            else:
                await tb.tick()
        elif r < push_p + read_p:
            if m.rx or rng.random() < 0.05:
                await tb.rd(A_RXDATA)
            else:
                await tb.tick()
        elif r < push_p + read_p + abort_p:
            await tb.wr(A_CTRL, tb.ctrl | 0x100)
        elif r < push_p + read_p + abort_p + misc_p:
            await misc_action(tb, rng, maxlen)
        else:
            await tb.tick()


async def setup_op(tb, rng, nostall=0, poll_p=0.3, wren_p=0.3, maxlen=10):
    m = tb.m
    await wait_idle(tb)
    await tb.idle(rng.randint(4, 7))
    div = rng.choice([0, 0, 1, 1, 2, 3])
    sdly = rng.randint(0, 3)
    await tb.wr(A_CLKDIV, div | (sdly << 8) | (rng.getrandbits(22) << 10))
    cst = rng.choice([0, 1, 2, rng.randint(0, 15)])
    cst |= rng.choice([0, 1, 2, rng.randint(0, 15)]) << 8
    cst |= rng.choice([0, 1, 3, rng.randint(0, 12)]) << 16
    await tb.wr(A_CSTIME, cst | (rng.getrandbits(32) & 0xFF00F0F0))
    await set_ctrl(tb, 1, rng.getrandbits(1), nostall, rng.getrandbits(8) << 3 & 0xF8)
    await tb.wr(A_WRENOP, rng.getrandbits(32))
    await tb.wr(A_POLLCFG, rng.getrandbits(8) | (rng.randint(0, 7) << 8)
                | (rng.choice([0, 1, 2, 5]) << 16) | (rng.getrandbits(32) & 0xFF00F800))
    tmo = rng.choice([0, 0, rng.randint(1, 10)])
    await tb.wr(A_POLLTIME, rng.choice([0, 1, 2, 3]) | (rng.getrandbits(1) << 8) | (tmo << 16)
                | (rng.getrandbits(7) << 9))
    txstart = rng.choice([0, 0, 1, 2, rng.randint(0, 8)])
    await tb.wr(A_FIFOCTL, rng.randint(0, 15) | (rng.randint(0, 15) << 8) | (txstart << 16)
                | (rng.getrandbits(32) & 0xFFF0F0F0))
    await tb.wr(A_IE, rng.getrandbits(32))
    nb = rng.randint(0, 8)
    for _ in range(nb):
        if len(m.tx) < 8 or rng.random() < 0.1:
            await tb.wr(A_TXDATA, rng.getrandbits(32))
    await tb.wr(A_ADDR, rng.getrandbits(32))
    ln = rng.choice([0, 1, 2, rng.randint(0, maxlen)])
    await tb.wr(A_LEN, ln | (rng.getrandbits(16) << 16))
    cmd = rng.getrandbits(8) | (rng.randint(0, 3) << 8)
    cmd |= rng.choice([0, 0, 1, 2, rng.randint(0, 15)]) << 10
    cmd |= rng.getrandbits(1) << 14
    cmd |= (1 if rng.random() < poll_p else 0) << 15
    cmd |= (1 if rng.random() < wren_p else 0) << 16
    cmd |= rng.getrandbits(15) << 17
    await tb.wr(A_CMD, cmd)


async def drain_rx(tb):
    m = tb.m
    n = 0
    while m.rx and n < 20:
        await tb.rd(A_RXDATA)
        n += 1


@cocotb.test()
async def test_reset_and_registers(dut):
    tb = await make_tb(dut, 101)
    rng = tb.rng
    await tb.idle(60)
    # CMD with EN = 0 is refused
    await tb.wr(A_CMD, 0x1FFFF)
    for off in [A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_FIFOCTL, A_POLLCFG, A_POLLTIME,
                A_WRENOP, A_IE, A_STATUS, A_REMAIN, A_POLLSTAT, A_MIS, A_RXDATA,
                0x4C, 0x80, 0xFFC]:
        await tb.wr(off, rng.getrandbits(32))
        await tb.rd(off)
        await tb.wr(off | (rng.getrandbits(20) << 12) | rng.getrandbits(2), rng.getrandbits(32))
        await tb.rd(off)
    await tb.wr(A_CTRL, 0x6)
    await tb.rd(A_CTRL)
    await tb.wr(A_CTRL, 0xFFFFF8FE)
    await tb.rd(A_CTRL)
    await tb.wr(A_CTRL, 0)
    await tb.wr(A_CMD, 0x12345)
    await tb.rd(A_ERRSTAT)
    await tb.wr(A_ERRSTAT, 0x1)
    await tb.rd(A_ERRSTAT)
    await tb.wr(A_ERRSTAT, 0xFFFFFFFF)
    await tb.wr(A_RIS, 0xFFFFFFFF)
    for off in READ_OFFS:
        await tb.rd(off)
    await tb.idle(60)


@cocotb.test()
async def test_fifo_and_errors(dut):
    tb = await make_tb(dut, 202)
    rng = tb.rng
    await tb.wr(A_IE, 0x3F)
    await tb.wr(A_FIFOCTL, 0x00000203)
    for i in range(10):
        await tb.wr(A_TXDATA, 0xA0 + i)
        await tb.tick()
    await tb.idle(30)
    await tb.wr(A_ERRSTAT, 0x4)
    await tb.idle(5)
    await tb.wr(A_CTRL, 0x200)
    await tb.idle(5)
    await tb.rd(A_RXDATA)
    await tb.rd(A_RXDATA)
    await tb.idle(5)
    await tb.wr(A_RIS, 0x3F)
    await tb.wr(A_ERRSTAT, 0x8)
    await tb.idle(5)
    await tb.wr(A_IE, 0x10)
    await tb.idle(5)
    for i in range(5):
        await tb.wr(A_TXDATA, rng.getrandbits(32))
    await tb.wr(A_FIFOCTL, 0x00000004)
    await tb.idle(5)
    await tb.wr(A_FIFOCTL, 0x00000005)
    await tb.idle(5)
    await tb.wr(A_CTRL, 0x601)
    await tb.idle(20)


@cocotb.test()
async def test_random_ops_stall(dut):
    tb = await make_tb(dut, 303)
    rng = tb.rng
    for _ in range(14):
        await setup_op(tb, rng, nostall=0)
        await drive_op(tb, rng)
        await tb.idle(rng.randint(0, 5))
        await drain_rx(tb)
    await wait_idle(tb)
    await tb.idle(20)


@cocotb.test()
async def test_random_ops_nostall(dut):
    tb = await make_tb(dut, 404)
    rng = tb.rng
    for _ in range(14):
        await setup_op(tb, rng, nostall=1)
        await drive_op(tb, rng, push_p=0.12, read_p=0.12)
        await tb.idle(rng.randint(0, 5))
        await drain_rx(tb)
    await wait_idle(tb)
    await tb.idle(20)


@cocotb.test()
async def test_random_ops_mixed(dut):
    tb = await make_tb(dut, 505)
    rng = tb.rng
    for _ in range(14):
        await setup_op(tb, rng, nostall=rng.getrandbits(1), poll_p=0.5, wren_p=0.5)
        await drive_op(tb, rng, push_p=rng.choice([0.05, 0.2, 0.4]),
                       read_p=rng.choice([0.05, 0.2, 0.4]), abort_p=0.006, misc_p=0.08)
        await drain_rx(tb)
    await wait_idle(tb)
    await tb.idle(20)


@cocotb.test()
async def test_poll_sequences(dut):
    tb = await make_tb(dut, 606)
    rng = tb.rng
    m = tb.m
    for i in range(10):
        await wait_idle(tb)
        await tb.idle(6)
        await tb.wr(A_CLKDIV, rng.choice([0, 1]) | (rng.randint(0, 3) << 8))
        await tb.wr(A_CSTIME, rng.randint(0, 2) | (rng.randint(0, 2) << 8) | (rng.randint(0, 3) << 16))
        await set_ctrl(tb, 1, rng.getrandbits(1), 0)
        await tb.wr(A_IE, 0x0D)
        await tb.wr(A_POLLCFG, rng.getrandbits(8) | (rng.randint(0, 7) << 8) | (rng.randint(0, 4) << 16))
        tmo = rng.choice([0, rng.randint(1, 6), rng.randint(1, 3)])
        await tb.wr(A_POLLTIME, rng.randint(0, 3) | ((i & 1) << 8) | (tmo << 16))
        await tb.wr(A_LEN, rng.choice([0, 1]))
        cmd = rng.getrandbits(8) | (1 << 15) | (rng.getrandbits(1) << 16)
        tb.miso_mode = 1
        tb.miso_const = 1
        switch = rng.choice([-1, rng.randint(30, 400)])
        if tmo == 0 and switch < 0:
            switch = 350

        def hook(el, sw=switch):
            if sw >= 0 and el >= sw:
                tb.miso_const = 0

        await tb.wr(A_CMD, cmd)
        await drive_op(tb, rng, cap=4000, push_p=0.0, read_p=0.1, abort_p=0.0, misc_p=0.0, hook=hook)
        tb.miso_mode = 0
        await tb.idle(10)
        await tb.wr(A_RIS, 0xD)
        await drain_rx(tb)
    await tb.idle(20)


@cocotb.test()
async def test_poll_count_saturate(dut):
    tb = await make_tb(dut, 707)
    await tb.wr(A_CLKDIV, 0)
    await tb.wr(A_CSTIME, 0)
    await set_ctrl(tb, 1, 0, 0)
    await tb.wr(A_POLLCFG, 0x05 | (3 << 8) | (0 << 16))
    await tb.wr(A_POLLTIME, 0 | (1 << 8) | (258 << 16))
    await tb.wr(A_LEN, 0)
    tb.miso_mode = 1
    tb.miso_const = 1
    await tb.wr(A_CMD, 0x9F | (1 << 15))
    m = tb.m
    t0 = tb.cyc
    while m.seq != 0:
        assert tb.cyc - t0 < 15000, "poll did not finish"
        await tb.tick()
    tb.miso_mode = 0
    await tb.idle(30)
    # restart: COUNT goes back to 0
    await tb.wr(A_POLLTIME, 1 | (2 << 16))
    await tb.wr(A_CMD, 0x05 | (1 << 15))
    await wait_idle(tb)
    await tb.idle(20)


@cocotb.test()
async def test_abort_sweep(dut):
    tb = await make_tb(dut, 808)
    rng = tb.rng
    m = tb.m
    d = 0
    k = 0
    while d < 260:
        await wait_idle(tb)
        await tb.idle(3)
        await tb.wr(A_CLKDIV, 1 | (1 << 8))
        await tb.wr(A_CSTIME, 2 | (1 << 8) | (2 << 16))
        await set_ctrl(tb, 1, k & 1, 0)
        await tb.wr(A_POLLCFG, 0x05 | (2 << 16))
        await tb.wr(A_POLLTIME, 1)
        await tb.wr(A_IE, 0x08)
        await tb.wr(A_ADDR, 0x00ABCDEF ^ (k * 0x1111))
        await tb.wr(A_LEN, 2)
        tb.miso_mode = 1
        tb.miso_const = 1
        dirw = (k >> 1) & 1
        if dirw:
            await tb.wr(A_TXDATA, 0x5A)
        await tb.wr(A_CMD, 0x0B | (1 << 8) | (3 << 10) | (dirw << 14) | (1 << 15) | (1 << 16))
        await tb.idle(d)
        await tb.wr(A_CTRL, tb.ctrl | 0x100)
        t0 = tb.cyc
        while m.seq != 0:
            assert tb.cyc - t0 < 3000, "abort did not finish"
            await tb.tick()
        tb.miso_mode = 0
        await tb.idle(3)
        await tb.wr(A_RIS, 0xF)
        await drain_rx(tb)
        await tb.wr(A_CTRL, tb.ctrl | 0x600)
        d += 5 + (k % 3)
        k += 1
    await tb.idle(20)


@cocotb.test()
async def test_txstart_flush_stalls(dut):
    tb = await make_tb(dut, 909)
    rng = tb.rng
    m = tb.m
    await tb.wr(A_CLKDIV, 0)
    await tb.wr(A_CSTIME, 0x00020101)
    await set_ctrl(tb, 1, 0, 0)
    await tb.wr(A_IE, 0x3F)
    await tb.wr(A_FIFOCTL, 0x3 | (0x2 << 8) | (5 << 16))
    await tb.wr(A_LEN, 7)
    await tb.wr(A_TXDATA, 0x11)
    await tb.wr(A_CMD, 0x02 | (1 << 8) | (1 << 14))
    await tb.idle(30)
    for i in range(3):
        await tb.wr(A_TXDATA, 0x22 + i)
        await tb.idle(15)
    await tb.wr(A_TXDATA, 0x81)
    await tb.idle(150)
    await tb.wr(A_TXDATA, 0x99)
    await tb.idle(40)
    await tb.wr(A_TXDATA, 0x42)
    await wait_idle(tb)
    # TXSTART beyond reach: abort while waiting
    await tb.wr(A_FIFOCTL, (12 << 16))
    await tb.wr(A_LEN, 1)
    await tb.wr(A_CMD, 0x02 | (1 << 14))
    await tb.idle(40)
    await tb.wr(A_CTRL, tb.ctrl | 0x100)
    await wait_idle(tb)
    await tb.wr(A_CTRL, tb.ctrl | 0x200)
    # Read with RX full stall, then flush during wait
    await tb.wr(A_FIFOCTL, 0x0)
    await tb.wr(A_LEN, 12)
    await tb.wr(A_CMD, 0x03 | (2 << 8) | (2 << 10))
    await tb.idle(400)
    await tb.rd(A_RXDATA)
    await tb.idle(40)
    await tb.wr(A_CTRL, tb.ctrl | 0x400)
    await tb.idle(100)
    for _ in range(4):
        await tb.rd(A_RXDATA)
    await tb.idle(100)
    await tb.wr(A_CTRL, tb.ctrl | 0x400)
    await drive_op(tb, rng, push_p=0.0, read_p=0.3, abort_p=0.0, misc_p=0.0)
    await drain_rx(tb)
    # Write with flush of TX mid-frame and NOSTALL underrun
    await set_ctrl(tb, 1, 1, 1)
    await tb.wr(A_LEN, 4)
    for i in range(3):
        await tb.wr(A_TXDATA, 0xC3 + i)
    await tb.wr(A_CMD, 0x32 | (1 << 8) | (1 << 14) | (1 << 16))
    await tb.idle(30)
    await tb.wr(A_CTRL, tb.ctrl | 0x200)
    await wait_idle(tb)
    await tb.wr(A_ERRSTAT, 0x3F)
    # NOSTALL RX overflow
    await tb.wr(A_LEN, 10)
    await tb.wr(A_CMD, 0x0B)
    await wait_idle(tb)
    await tb.idle(5)
    await drain_rx(tb)
    await tb.idle(20)


@cocotb.test()
async def test_async_reset(dut):
    tb = await make_tb(dut, 1010)
    rng = tb.rng
    for rep in range(4):
        await setup_op(tb, rng, nostall=0, poll_p=0.5, wren_p=0.5)
        await tb.idle(rng.randint(3, 80))
        tb.dut.PRESETn.value = 0
        tb.m.reset()
        tb.ctrl = 0
        for _ in range(25):
            await tb.tick(step=False)
        tb.dut.PRESETn.value = 1
        await tb.idle(10)
    await setup_op(tb, rng)
    await drive_op(tb, rng)
    await wait_idle(tb)
    await tb.idle(10)


@cocotb.test()
async def test_enable_and_cmd_errors(dut):
    tb = await make_tb(dut, 1111)
    rng = tb.rng
    m = tb.m
    await tb.wr(A_CMD, 0x00AB)
    await tb.wr(A_IE, 0x3F)
    await tb.wr(A_CTRL, 0x100)
    await tb.idle(5)
    await tb.wr(A_ERRSTAT, 0x3F)
    await tb.wr(A_CLKDIV, 0x100)
    await set_ctrl(tb, 1, 0, 0)
    await tb.wr(A_POLLCFG, 0x05 | (4 << 16))
    await tb.wr(A_POLLTIME, 3)
    await tb.wr(A_LEN, 0)
    await tb.wr(A_CMD, 0x06 | (1 << 15) | (1 << 16))
    t0 = tb.cyc
    while m.seq != 3:
        assert tb.cyc - t0 < 2000, "did not reach PWAIT"
        await tb.tick()
    await set_ctrl(tb, 0, 0, 0)
    await tb.idle(40)
    await tb.wr(A_CMD, 0x1234)
    await tb.idle(5)
    await set_ctrl(tb, 1, 0, 0)
    await tb.wr(A_CMD, 0x1234)
    await drive_op(tb, rng, push_p=0.0, read_p=0.0, abort_p=0.0, misc_p=0.0)
    await tb.idle(5)
    await tb.wr(A_ERRSTAT, 0x01)
    await tb.wr(A_ERRSTAT, 0x02)
    await tb.wr(A_RIS, 0x01)
    await tb.idle(5)
    # disable during a long frame: operation continues
    await tb.wr(A_CLKDIV, 2)
    await tb.wr(A_LEN, 3)
    await tb.wr(A_CMD, 0x03 | (2 << 8))
    await tb.idle(30)
    await set_ctrl(tb, 0, 1, 0)
    await drive_op(tb, rng, push_p=0.0, read_p=0.2, abort_p=0.0, misc_p=0.0)
    await tb.idle(20)


@cocotb.test()
async def test_slow_timing(dut):
    tb = await make_tb(dut, 1212)
    rng = tb.rng
    await tb.wr(A_CLKDIV, 5 | (3 << 8))
    await tb.wr(A_CSTIME, 15 | (15 << 8) | (40 << 16))
    await set_ctrl(tb, 1, 1, 0)
    await tb.wr(A_POLLCFG, 0x05 | (1 << 8) | (3 << 16))
    await tb.wr(A_POLLTIME, 2 | (5 << 16))
    await tb.wr(A_ADDR, 0x87654321)
    await tb.wr(A_LEN, 3)
    await tb.wr(A_CMD, 0xEB | (2 << 8) | (15 << 10) | (1 << 15) | (1 << 16))
    await drive_op(tb, rng, cap=8000, push_p=0.0, read_p=0.1, abort_p=0.0, misc_p=0.0)
    await wait_idle(tb)
    await drain_rx(tb)
    await tb.wr(A_CLKDIV, 40)
    await tb.wr(A_CSTIME, 0)
    await set_ctrl(tb, 1, 0, 0)
    await tb.wr(A_LEN, 0)
    await tb.wr(A_CMD, 0xC7)
    await wait_idle(tb)
    await tb.idle(10)
