import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10

A_CTRL = 0x00
A_CLKDIV = 0x04
A_CSTIME = 0x08
A_CMD = 0x0C
A_ADDR = 0x10
A_LEN = 0x14
A_TX = 0x18
A_RX = 0x1C
A_STATUS = 0x20
A_POLLCFG = 0x24
A_POLLSTAT = 0x28
A_INTEN = 0x2C
A_INTSTAT = 0x30
A_ERRSRC = 0x34
A_ID = 0x38
ID_VAL = 0x53460102

FRAME_STATES = ("SETUP", "CELL", "PAUSE", "HOLD")


def fifo_after(n, push, pop, flush):
    if flush:
        return 0
    m = n
    if pop and n > 0:
        m -= 1
    if push and n < 8:
        m += 1
    return m


class Model:
    def reset(self):
        self.en = 0
        self.mode = 0
        self.late = 0
        self.div = 4
        self.css = 1
        self.csh = 1
        self.csd = 3
        self.cmd = 0
        self.addr = 0
        self.len = 0
        self.pollcfg = 0x01000000
        self.inten = 0
        self.done = 0
        self.tmo = 0
        self.err = 0
        self.irq = 0
        self.tx = []
        self.rx = []
        self.busy = 0
        self.stall = 0
        self.stall_x = False
        self.dcount = 0
        self.pcount = 0
        self.plast = 0
        self.cs = 1
        self.sck = 0
        self.mosi = 0
        self.m1 = 0
        self.m2 = 0
        self.edge = 0
        self.last_rise = None
        self.last_d = 0
        self.state = "IDLE"
        self.fall_at = 0
        self.next_tick = 0
        self.aborted = False
        self.T = 1
        self.f_css = 0
        self.f_csh = 0
        self.f_csd = 0
        self.f_mode = 0
        self.f_late = 0
        self.setup_left = 0
        self.hold_left = 0
        self.hbits = [0] * 8
        self.hi = 0
        self.nd = 0
        self.di = 0
        self.bi = 0
        self.kind = "H"
        self.half = 0
        self.sample = 0
        self.inbyte = 0
        self.outbyte = 0
        self.c_dir = 0
        self.c_poll = 0
        self.c_bit = 0
        self.c_pol = 0
        self.c_maxpoll = 0
        self.c_interval = 0
        self.frames = 0
        self.ev_err = 0
        self.ev_done = False
        self.ev_tmo = False
        self.tx_take = None
        self.rx_push = None
        self.s_tx0 = []
        self.s_rx0n = 0
        self.s_rxpop = False
        self.s_flush_rx = False
        self.s_m2 = 0
        self.s_mode0 = 0

    # ---------------- register view ----------------
    def status(self):
        t = len(self.tx)
        r = len(self.rx)
        v = self.busy | (self.stall << 1)
        if t == 8:
            v |= 4
        if t == 0:
            v |= 8
        if r == 8:
            v |= 16
        if r == 0:
            v |= 32
        v |= (t << 8) | (r << 12) | (self.dcount << 16)
        return v

    def read(self, addr):
        r = (addr >> 2) & 0x3FF
        if r == 0:
            return self.en | (self.mode << 1) | (self.late << 2)
        if r == 1:
            return self.div
        if r == 2:
            return self.css | (self.csh << 8) | (self.csd << 16)
        if r == 3:
            return self.cmd
        if r == 4:
            return self.addr
        if r == 5:
            return self.len
        if r == 6:
            return 0
        if r == 7:
            return self.rx[0] if self.rx else 0
        if r == 8:
            return self.status()
        if r == 9:
            return self.pollcfg
        if r == 10:
            return self.plast | (self.pcount << 8)
        if r == 11:
            return self.inten
        if r == 12:
            return self.done | ((1 if self.err else 0) << 1) | (self.tmo << 2)
        if r == 13:
            return self.err
        if r == 14:
            return ID_VAL
        return 0

    # ---------------- engine helpers ----------------
    def end_cmd(self):
        self.state = "IDLE"
        self.busy = 0

    def begin_cmd(self, pw, e):
        self.busy = 1
        self.dcount = 0
        self.pcount = 0
        op = pw & 0xFF
        amode = (pw >> 8) & 3
        dummy = (pw >> 12) & 0xF
        self.c_dir = (pw >> 16) & 1
        self.c_poll = (pw >> 17) & 1
        a = self.addr
        bits = [(op >> (7 - i)) & 1 for i in range(8)]
        if amode == 1:
            bits += [(a >> (23 - i)) & 1 for i in range(24)]
        elif amode == 2:
            bits += [(a >> (31 - i)) & 1 for i in range(32)]
        bits += [0] * dummy
        self.hbits = bits
        self.nd = 1 if self.c_poll else self.len
        pc = self.pollcfg
        self.c_bit = pc & 7
        self.c_pol = (pc >> 3) & 1
        self.c_maxpoll = (pc >> 8) & 0xFF
        self.c_interval = (pc >> 16) & 0xFFFF
        self.aborted = False
        self.state = "WAIT"
        if self.last_rise is None:
            self.fall_at = e + 1
        else:
            self.fall_at = max(e + 1, self.last_rise + self.last_d)

    def begin_frame(self, e, div0, css0, csh0, csd0, mode0, late0):
        self.cs = 0
        self.T = div0 + 1
        self.f_css = css0
        self.f_csh = csh0
        self.f_csd = csd0
        self.f_mode = mode0
        self.f_late = late0
        self.sck = mode0
        self.state = "SETUP"
        self.setup_left = css0 + 1
        self.next_tick = e + self.T
        self.hi = 0
        self.di = 0
        self.stall = 0
        self.stall_x = False

    def start_cell(self, kind, bit):
        self.state = "CELL"
        self.kind = kind
        self.half = 0
        self.sck = 0
        self.mosi = bit

    def start_hold(self):
        self.state = "HOLD"
        self.hold_left = self.f_csh + 1
        self.sck = self.f_mode

    def try_byte(self):
        out = 0
        if self.c_poll:
            ok = True
        elif self.c_dir:
            ok = len(self.s_tx0) > 0
            if ok:
                out = self.s_tx0[0]
                self.tx_take = out
        else:
            push = self.rx_push is not None
            ok = fifo_after(self.s_rx0n, push, self.s_rxpop, self.s_flush_rx) < 8
        if ok:
            self.stall = 0
            self.outbyte = out
            self.bi = 0
            self.inbyte = 0
            self.start_cell("D", (out >> 7) & 1)
        else:
            self.state = "PAUSE"
            self.stall = 1
            self.sck = self.f_mode

    def next_data(self):
        if self.di < self.nd:
            self.try_byte()
        else:
            self.start_hold()

    def cs_rise(self, e):
        self.cs = 1
        self.mosi = 0
        self.sck = self.s_mode0
        self.last_rise = e
        self.last_d = (self.f_csd + 1) * self.T
        self.frames += 1
        if self.aborted:
            self.end_cmd()
            self.ev_err |= 16
        elif not self.c_poll:
            self.end_cmd()
            self.ev_done = True
        else:
            if ((self.plast >> self.c_bit) & 1) == self.c_pol:
                self.end_cmd()
                self.ev_done = True
            elif self.c_maxpoll != 0 and self.pcount == self.c_maxpoll:
                self.end_cmd()
                self.ev_tmo = True
            else:
                self.state = "WAIT"
                self.fall_at = e + max(self.last_d, self.c_interval)

    def tick(self, e):
        st = self.state
        if st == "SETUP":
            self.setup_left -= 1
            if self.setup_left == 0:
                self.hi = 0
                self.start_cell("H", self.hbits[0])
        elif st == "CELL":
            if self.half == 0:
                self.sck = 1
                if not self.f_late:
                    self.sample = self.s_m2
                self.half = 1
            else:
                if self.f_late:
                    self.sample = self.s_m2
                if self.kind == "H":
                    self.hi += 1
                    if self.hi < len(self.hbits):
                        self.start_cell("H", self.hbits[self.hi])
                    else:
                        self.next_data()
                else:
                    self.inbyte = ((self.inbyte << 1) | self.sample) & 0xFF
                    self.bi += 1
                    if self.bi < 8:
                        self.start_cell("D", (self.outbyte >> (7 - self.bi)) & 1)
                    else:
                        self.dcount = (self.dcount + 1) & 0xFFFF
                        if self.c_poll:
                            self.plast = self.inbyte
                            self.pcount = (self.pcount + 1) & 0xFF
                        elif not self.c_dir:
                            self.rx_push = self.inbyte
                        self.di += 1
                        self.next_data()
        elif st == "PAUSE":
            self.try_byte()
        elif st == "HOLD":
            self.hold_left -= 1
            if self.hold_left == 0:
                self.cs_rise(e)

    # ---------------- one rising edge ----------------
    def step(self, psel, pen, pwr, paddr, pw, miso):
        self.edge += 1
        e = self.edge
        acc = psel == 1 and pen == 1
        wr = acc and pwr == 1
        rd = acc and pwr == 0
        r = (paddr >> 2) & 0x3FF
        mode0 = self.mode
        late0 = self.late
        div0 = self.div
        css0 = self.css
        csh0 = self.csh
        csd0 = self.csd
        en0 = self.en
        busy0 = self.busy
        tx0 = list(self.tx)
        rx0 = list(self.rx)
        ie = self.inten
        irq_next = 1 if ((self.done and (ie & 1)) or (self.err and (ie & 2)) or (self.tmo and (ie & 4))) else 0
        self.ev_err = 0
        self.ev_done = False
        self.ev_tmo = False
        self.tx_take = None
        self.rx_push = None
        self.s_tx0 = tx0
        self.s_rx0n = len(rx0)
        self.s_m2 = self.m2
        self.s_mode0 = mode0
        abort = False
        txclr = False
        rxclr = False
        tx_push = None
        rx_pop = False
        start_req = None
        clr_done = False
        clr_tmo = False
        clr_err = 0
        if wr:
            if r == 0:
                self.en = pw & 1
                self.mode = (pw >> 1) & 1
                self.late = (pw >> 2) & 1
                txclr = bool(pw & 0x100)
                rxclr = bool(pw & 0x200)
                abort = bool(pw & 0x400)
            elif r == 1:
                self.div = pw & 0xFF
            elif r == 2:
                self.css = pw & 0xF
                self.csh = (pw >> 8) & 0xF
                self.csd = (pw >> 16) & 0xF
            elif r == 3:
                self.cmd = pw & 0x3F3FF
                if (pw >> 31) & 1:
                    start_req = pw
            elif r == 4:
                self.addr = pw & 0xFFFFFFFF
            elif r == 5:
                self.len = pw & 0xFFFF
            elif r == 6:
                tx_push = pw & 0xFF
            elif r == 9:
                self.pollcfg = pw & 0xFFFFFF0F
            elif r == 11:
                self.inten = pw & 7
            elif r == 12:
                clr_done = bool(pw & 1)
                clr_tmo = bool(pw & 4)
            elif r == 13:
                clr_err = pw & 0x1F
        elif rd and r == 7:
            rx_pop = True
        self.s_rxpop = rx_pop
        self.s_flush_rx = rxclr or abort
        flush_tx = txclr or abort
        start = False
        if start_req is not None:
            if busy0:
                self.ev_err |= 4
            elif en0 == 0 or ((start_req >> 8) & 3) == 3:
                self.ev_err |= 8
            else:
                start = True

        st = self.state
        if st == "IDLE":
            self.sck = mode0
            if start:
                self.begin_cmd(start_req, e)
        elif st == "WAIT":
            self.sck = mode0
            if abort:
                self.end_cmd()
                self.ev_err |= 16
            elif e >= self.fall_at:
                self.begin_frame(e, div0, css0, csh0, csd0, mode0, late0)
        else:
            if abort and st != "HOLD":
                if st == "PAUSE":
                    self.stall = 0
                    self.stall_x = True
                self.aborted = True
                self.state = "HOLD"
                self.hold_left = self.f_csh + 1
                self.sck = self.f_mode
                self.next_tick = e + self.T
            else:
                if abort:
                    self.aborted = True
                if e == self.next_tick:
                    self.next_tick = e + self.T
                    self.tick(e)

        ntx = tx0[1:] if self.tx_take is not None else tx0[:]
        if tx_push is not None:
            if len(tx0) == 8:
                self.ev_err |= 1
            else:
                ntx.append(tx_push)
        if flush_tx:
            ntx = []
        self.tx = ntx
        nrx = rx0[:]
        if rx_pop:
            if len(rx0) == 0:
                self.ev_err |= 2
            else:
                nrx = rx0[1:]
        if self.rx_push is not None and len(rx0) < 8:
            nrx.append(self.rx_push)
        if self.s_flush_rx:
            nrx = []
        self.rx = nrx

        self.done = 1 if (self.ev_done or (self.done and not clr_done)) else 0
        self.tmo = 1 if (self.ev_tmo or (self.tmo and not clr_tmo)) else 0
        self.err = ((self.err & ~clr_err) | self.ev_err) & 0x1F
        self.irq = irq_next
        self.m2 = self.m1
        self.m1 = miso


class Env:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.cur_addr = 0
        self.ncyc = 0
        self.miso_const = None
        self.hard_total = 200000

    async def start(self):
        d = self.dut
        cocotb.start_soon(Clock(d.PCLK, CLK_NS, "ns").start())
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.miso_i.value = 0
        d.PRESETn.value = 0
        await ClockCycles(d.PCLK, 2)
        await FallingEdge(d.PCLK)
        d.PRESETn.value = 1
        self.m.reset()
        self.cur_addr = 0

    def read_outs(self):
        d = self.dut
        try:
            got = (int(d.cs_n_o.value), int(d.sck_o.value), int(d.mosi_o.value),
                   int(d.IRQ.value), int(d.PREADY.value), int(d.PRDATA.value))
        except ValueError as ex:
            raise AssertionError(f"unresolved output at cycle {self.ncyc}: {ex}")
        return got

    def check(self):
        m = self.m
        got = self.read_outs()
        exp_pr = m.read(self.cur_addr)
        mask = 0xFFFFFFFF
        if m.stall_x and ((self.cur_addr >> 2) & 0x3FF) == 8:
            mask = 0xFFFFFFFD
        exp = (m.cs, m.sck, m.mosi, m.irq, 1)
        if got[:5] != exp or (got[5] & mask) != (exp_pr & mask):
            raise AssertionError(
                f"mismatch cycle {self.ncyc} edge {m.edge} state {m.state}: "
                f"got cs/sck/mosi/irq/pready={got[:5]} prdata={hex(got[5])}, "
                f"expected {exp} prdata={hex(exp_pr)} (PADDR={hex(self.cur_addr)})")

    def peek(self):
        rng = self.rng
        if rng.random() < 0.9:
            a = rng.randrange(15) * 4
        else:
            a = rng.randrange(15, 1024) * 4
        if rng.random() < 0.3:
            a |= (rng.getrandbits(20) << 12) | rng.randrange(4)
        return a

    def alias(self, a):
        rng = self.rng
        if rng.random() < 0.3:
            a = a | (rng.getrandbits(20) << 12) | rng.randrange(4)
        return a

    async def cycle(self, psel=0, pen=0, pwr=0, addr=None, data=None):
        self.check()
        rng = self.rng
        d = self.dut
        if addr is None:
            addr = self.peek()
            x = rng.random()
            if x < 0.15:
                psel, pen, pwr = 0, 1, rng.getrandbits(1)
            elif x < 0.25:
                psel, pen, pwr = 1, 0, rng.getrandbits(1)
            elif x < 0.35:
                psel, pen, pwr = 0, 0, 1
        if data is None:
            data = rng.getrandbits(32)
        if self.miso_const is not None:
            miso = self.miso_const
        else:
            miso = rng.getrandbits(1)
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.miso_i.value = miso
        self.cur_addr = addr
        await RisingEdge(d.PCLK)
        self.m.step(psel, pen, pwr, addr, data, miso)
        await FallingEdge(d.PCLK)
        self.ncyc += 1
        if self.ncyc > self.hard_total:
            raise AssertionError("cycle budget exceeded")

    async def apb_write(self, addr, data):
        a = self.alias(addr)
        await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)

    async def apb_read(self, addr):
        a = self.alias(addr)
        d = self.rng.getrandbits(32)
        await self.cycle(1, 0, 0, a, d)
        v = self.m.read(a)
        await self.cycle(1, 1, 0, a, d)
        return v

    def ctrl_bits(self):
        m = self.m
        return m.en | (m.mode << 1) | (m.late << 2)

    async def abort(self):
        await self.apb_write(A_CTRL, self.ctrl_bits() | 0x400)

    async def cfg_write(self):
        rng = self.rng
        k = rng.randrange(3)
        if k == 0:
            await self.apb_write(A_CLKDIV, (rng.getrandbits(24) << 8) | rng.choice([0, 1, 2, 3]))
        elif k == 1:
            await self.apb_write(A_CSTIME, rng.getrandbits(32))
        else:
            v = self.m.en | (rng.getrandbits(2) << 1) | (rng.getrandbits(21) << 11)
            await self.apb_write(A_CTRL, v)

    async def aligned_action(self, s):
        rng = self.rng
        opts = ["clrint", "clrerr", "rxrd", "txwr", "cfg"]
        if s.get("flush", 0):
            opts += ["rxclr", "txclr"]
        if s.get("abort", 0):
            opts += ["abort", "abort"]
        a = rng.choice(opts)
        if a == "clrint":
            await self.apb_write(A_INTSTAT, rng.choice([1, 4, 5, 0xFFFFFFFF]))
        elif a == "clrerr":
            await self.apb_write(A_ERRSRC, rng.choice([0x10, 0x1F, 0x2, 0x1, 0xFFFFFFFF]))
        elif a == "rxrd":
            await self.apb_read(A_RX)
        elif a == "txwr":
            await self.apb_write(A_TX, rng.getrandbits(32))
        elif a == "cfg":
            await self.cfg_write()
        elif a == "rxclr":
            await self.apb_write(A_CTRL, self.ctrl_bits() | 0x200)
        elif a == "txclr":
            await self.apb_write(A_CTRL, self.ctrl_bits() | 0x100)
        else:
            await self.abort()

    async def wait_action(self, s):
        rng = self.rng
        opts = ["cfg", "cfg", "clrint"]
        if s.get("abort", 0):
            opts += ["abort"]
        a = rng.choice(opts)
        if a == "cfg":
            await self.cfg_write()
        elif a == "clrint":
            await self.apb_write(A_INTSTAT, 5)
        else:
            await self.abort()

    async def chaos(self):
        rng = self.rng
        k = rng.randrange(14)
        if k == 0:
            await self.apb_write(A_CLKDIV, (rng.getrandbits(24) << 8) | rng.choice([0, 1, 2, 3]))
        elif k == 1:
            await self.apb_write(A_CSTIME, rng.getrandbits(32))
        elif k == 2:
            en = 1 if rng.random() < 0.9 else 0
            v = (rng.getrandbits(32) & 0xFFFFF800) | (rng.getrandbits(5) << 3)
            v |= rng.choice([0, 0, 0, 0x100, 0x200, 0x300]) | en | (rng.getrandbits(2) << 1)
            await self.apb_write(A_CTRL, v)
        elif k == 3:
            await self.apb_write(A_ADDR, rng.getrandbits(32))
        elif k == 4:
            await self.apb_write(A_LEN, (rng.getrandbits(16) << 16) | rng.randrange(30))
        elif k == 5:
            v = (rng.randrange(64) << 16) | (rng.randrange(6) << 8) | rng.getrandbits(8)
            await self.apb_write(A_POLLCFG, v)
        elif k == 6:
            await self.apb_write(A_CMD, rng.getrandbits(31))
        elif k == 7:
            await self.apb_write(A_CMD, rng.getrandbits(31) | (1 << 31))
        elif k == 8:
            await self.apb_write(A_INTSTAT, rng.getrandbits(32))
        elif k == 9:
            await self.apb_write(A_ERRSRC, rng.getrandbits(32))
        elif k == 10:
            await self.apb_write(A_INTEN, rng.getrandbits(32))
        elif k == 11:
            await self.apb_read(A_RX)
        elif k == 12:
            await self.apb_write(A_TX, rng.getrandbits(32))
        else:
            await self.apb_read(rng.randrange(16) * 4)

    async def service(self, s):
        m = self.m
        rng = self.rng
        al = s.get("align", 0)
        if al and rng.random() < al:
            tgt = m.edge + 2
            if m.state in FRAME_STATES and m.next_tick == tgt:
                await self.aligned_action(s)
                return
            if m.state == "WAIT" and m.fall_at == tgt:
                await self.wait_action(s)
                return
        busy_wr = m.busy and m.c_dir and not m.c_poll
        if busy_wr and len(m.tx) < 8 and rng.random() < s.get("tx", 0):
            await self.apb_write(A_TX, rng.getrandbits(32))
            return
        if m.rx and rng.random() < s.get("rx", 0):
            await self.apb_read(A_RX)
            return
        if rng.random() < s.get("chaos", 0):
            await self.chaos()
            return
        if rng.random() < s.get("abort", 0):
            await self.abort()
            return
        await self.cycle()

    async def wait_idle(self, svc, soft=3000, hard=40000):
        n0 = self.ncyc
        last = self.ncyc
        while self.m.state != "IDLE":
            if self.ncyc - n0 > hard:
                raise AssertionError("command did not finish")
            if self.ncyc - last > soft:
                last = self.ncyc
                await self.abort()
                continue
            await self.service(svc)

    async def go(self, cmdw, svc, soft=3000, hard=40000):
        await self.apb_write(A_CMD, cmdw)
        await self.wait_idle(svc, soft, hard)

    def rand_cmd(self, dirv, poll, go=True):
        rng = self.rng
        amode = rng.choice([0, 0, 1, 1, 2])
        dummy = rng.choice([0, 0, 0, 1, 2, rng.randrange(16)])
        w = rng.getrandbits(8) | (amode << 8) | (dummy << 12) | (dirv << 16) | (poll << 17)
        w |= (rng.getrandbits(2) << 10) | (rng.getrandbits(13) << 18)
        if go:
            w |= 1 << 31
        return w

    def rand_pollcfg(self):
        rng = self.rng
        return (rng.randrange(8) | (rng.getrandbits(1) << 3) | (rng.getrandbits(4) << 4)
                | (rng.choice([0, 1, 2, 3, 4, 7]) << 8) | (rng.choice([0, 1, 2, 5, 13, 40]) << 16))

    async def rand_config(self, slow=False):
        rng = self.rng
        if slow:
            div = rng.choice([0, 1, 2, 3, 5, 9])
        else:
            div = rng.choice([0, 0, 0, 1, 1, 2, 3])
        await self.apb_write(A_CLKDIV, (rng.getrandbits(24) << 8) | div)

        def f():
            return rng.choice([0, 0, 1, 1, 2, 3, rng.randrange(16)])

        await self.apb_write(A_CSTIME, f() | (f() << 8) | (f() << 16) | (rng.getrandbits(32) & 0xFFF0F0F0))
        ctrl = 1 | (rng.getrandbits(1) << 1) | (rng.getrandbits(1) << 2) | (rng.getrandbits(5) << 3) | (rng.getrandbits(21) << 11)
        await self.apb_write(A_CTRL, ctrl)
        await self.apb_write(A_ADDR, rng.getrandbits(32))
        if rng.random() < 0.3:
            await self.apb_write(A_INTEN, rng.getrandbits(32))
        if rng.random() < 0.4:
            await self.apb_write(A_INTSTAT, 0xFFFFFFFF)
        if rng.random() < 0.3:
            await self.apb_write(A_ERRSRC, rng.getrandbits(32))

    async def reset_mid(self):
        d = self.dut
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = A_STATUS
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.check_reset()
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        self.check_reset()
        d.PRESETn.value = 1
        self.m.reset()
        self.cur_addr = A_STATUS

    def check_reset(self):
        got = self.read_outs()
        exp = (1, 0, 0, 0, 1, 0x28)
        if got != exp:
            raise AssertionError(f"during reset got {got}, expected {exp}")


async def setup_env(dut, seed):
    env = Env()
    env.setup(dut, seed)
    await env.start()
    return env


@cocotb.test()
async def test_registers(dut):
    env = await setup_env(dut, 1)
    rng = env.rng
    for _ in range(4):
        await env.cycle()
    for a in range(0, 0x44, 4):
        await env.apb_read(a)
    await env.apb_read(0xFFC)
    await env.apb_read(0x1038)
    await env.apb_read(0x7FFF3022)
    for _ in range(4):
        for a in [A_CLKDIV, A_CSTIME, A_ADDR, A_LEN, A_POLLCFG, A_INTEN, A_CMD, A_RX,
                  A_STATUS, A_POLLSTAT, A_ID, 0x3C, 0x40, 0x800, 0xFFC, A_TX, A_INTSTAT, A_ERRSRC]:
            v = rng.getrandbits(32)
            if a == A_CMD:
                v &= 0x7FFFFFFF
            await env.apb_write(a, v)
            await env.apb_read(a)
        await env.apb_write(A_CTRL, rng.getrandbits(32))
        await env.apb_read(A_CTRL)
        for _ in range(5):
            await env.cycle()
    # TX fill and overflow
    await env.apb_write(A_ERRSRC, 0x1F)
    for i in range(10):
        await env.apb_write(A_TX, rng.getrandbits(32))
        await env.apb_read(A_STATUS)
    await env.apb_write(A_INTEN, 2)
    for _ in range(3):
        await env.cycle()
    await env.apb_write(A_ERRSRC, 0x1E)
    await env.apb_write(A_ERRSRC, 0x01)
    await env.apb_write(A_CTRL, 0x100)
    await env.apb_read(A_STATUS)
    # RX underflow
    await env.apb_read(A_RX)
    await env.apb_read(A_RX)
    await env.apb_write(A_INTSTAT, 0xFFFFFFFF)
    await env.apb_write(A_ERRSRC, 0x2)
    # BADCMD with EN=0
    await env.apb_write(A_CTRL, 0)
    await env.apb_write(A_LEN, 0)
    await env.apb_write(A_CMD, 0x80000000 | 0x103)
    await env.apb_write(A_ERRSRC, 0x8)
    # BADCMD with AMODE=3
    await env.apb_write(A_CTRL, 1)
    await env.apb_write(A_CMD, 0x80000000 | 0x300 | 0x5A)
    await env.apb_read(A_CMD)
    await env.apb_write(A_INTEN, 7)
    # valid command then CMDBUSY
    await env.apb_write(A_CLKDIV, 0)
    await env.apb_write(A_CMD, 0x80000000 | 0x9F)
    await env.apb_write(A_CMD, 0x80000000 | 0x03)
    await env.wait_idle({})
    for _ in range(4):
        await env.cycle()
    await env.apb_write(A_INTSTAT, 0x2)
    await env.apb_write(A_INTSTAT, 0x1)
    await env.apb_write(A_ERRSRC, 0x1F)
    for _ in range(4):
        await env.cycle()
    # RXCLR / TXCLR / ABORT when idle
    for i in range(3):
        await env.apb_write(A_TX, i)
    await env.apb_write(A_CTRL, 0x7 | 0x400)
    await env.apb_read(A_STATUS)
    await env.apb_write(A_CTRL, 0x1 | 0x200)
    for _ in range(6):
        await env.cycle()


@cocotb.test()
async def test_read_cmds(dut):
    env = await setup_env(dut, 2)
    rng = env.rng
    while env.ncyc < 20000:
        await env.rand_config(slow=rng.random() < 0.2)
        ln = rng.choice([0, 1, 2, 3, 8, 9, 12, rng.randrange(20)])
        await env.apb_write(A_LEN, (rng.getrandbits(16) << 16) | ln)
        svc = {"rx": rng.choice([0.03, 0.1, 0.4, 0.9]), "align": 0.3}
        await env.go(env.rand_cmd(0, 0), svc)
        for _ in range(rng.randrange(4)):
            await env.cycle()


@cocotb.test()
async def test_write_cmds(dut):
    env = await setup_env(dut, 3)
    rng = env.rng
    while env.ncyc < 20000:
        await env.rand_config(slow=rng.random() < 0.2)
        ln = rng.choice([0, 1, 2, 3, 8, 9, 12, rng.randrange(20)])
        await env.apb_write(A_LEN, ln)
        for _ in range(rng.randrange(9)):
            await env.apb_write(A_TX, rng.getrandbits(32))
        svc = {"tx": rng.choice([0.03, 0.1, 0.4, 0.9]), "rx": 0.3, "align": 0.3}
        await env.go(env.rand_cmd(1, 0), svc)
        for _ in range(rng.randrange(4)):
            await env.cycle()


@cocotb.test()
async def test_poll_cmds(dut):
    env = await setup_env(dut, 4)
    rng = env.rng
    while env.ncyc < 18000:
        await env.rand_config()
        await env.apb_write(A_POLLCFG, env.rand_pollcfg())
        await env.apb_write(A_LEN, rng.randrange(5))
        if rng.random() < 0.3:
            await env.apb_write(A_TX, rng.getrandbits(8))
        if rng.random() < 0.2:
            env.miso_const = rng.getrandbits(1)
        else:
            env.miso_const = None
        svc = {"align": 0.3, "rx": 0.2}
        await env.go(env.rand_cmd(rng.getrandbits(1), 1), svc)
        env.miso_const = None
        for _ in range(rng.randrange(4)):
            await env.cycle()


@cocotb.test()
async def test_poll_long(dut):
    env = await setup_env(dut, 9)
    await env.apb_write(A_CLKDIV, 0)
    await env.apb_write(A_CSTIME, 0)
    await env.apb_write(A_CTRL, 1)
    await env.apb_write(A_INTEN, 4)
    env.miso_const = 0
    await env.apb_write(A_POLLCFG, 3 | 8 | (255 << 8))
    await env.go(0x80020000 | 0x05, {}, soft=20000, hard=25000)
    for _ in range(5):
        await env.cycle()
    await env.apb_write(A_POLLCFG, 5 | 8 | (1 << 16))
    await env.apb_write(A_CMD, 0x80020000 | 0x05)
    f0 = env.m.frames
    n = 0
    while env.m.frames - f0 < 258 and n < 20000:
        await env.cycle()
        n += 1
    await env.abort()
    await env.wait_idle({})
    # immediate match
    await env.apb_write(A_INTSTAT, 7)
    await env.apb_write(A_POLLCFG, 2 | (3 << 8))
    await env.go(0x80020000 | 0x05, {})
    env.miso_const = None
    for _ in range(5):
        await env.cycle()


@cocotb.test()
async def test_abort(dut):
    env = await setup_env(dut, 5)
    rng = env.rng
    while env.ncyc < 20000:
        await env.rand_config()
        kind = rng.randrange(3)
        if kind == 2:
            await env.apb_write(A_POLLCFG, env.rand_pollcfg())
        await env.apb_write(A_LEN, rng.choice([0, 1, 2, 5, 10]))
        for _ in range(rng.randrange(4)):
            await env.apb_write(A_TX, rng.getrandbits(8))
        svc = {"rx": 0.3, "tx": 0.2, "abort": rng.choice([0.01, 0.03, 0.1]), "align": 0.4, "flush": 1}
        if kind == 2:
            cmd = env.rand_cmd(rng.getrandbits(1), 1)
        else:
            cmd = env.rand_cmd(kind, 0)
        await env.go(cmd, svc)
        if rng.random() < 0.2:
            await env.abort()
        for _ in range(rng.randrange(3)):
            await env.cycle()


@cocotb.test()
async def test_mixed(dut):
    env = await setup_env(dut, 6)
    rng = env.rng
    while env.ncyc < 25000:
        await env.rand_config()
        kind = rng.randrange(3)
        if kind == 2 or rng.random() < 0.2:
            await env.apb_write(A_POLLCFG, env.rand_pollcfg())
        await env.apb_write(A_LEN, rng.choice([0, 1, 3, 9, rng.randrange(16)]))
        for _ in range(rng.randrange(5)):
            await env.apb_write(A_TX, rng.getrandbits(8))
        svc = {"rx": rng.choice([0.05, 0.4]), "tx": rng.choice([0.05, 0.4]), "chaos": 0.04,
               "abort": 0.002, "align": 0.2, "flush": 1}
        if kind == 2:
            cmd = env.rand_cmd(rng.getrandbits(1), 1)
        else:
            cmd = env.rand_cmd(kind, 0)
        await env.go(cmd, svc)
        for _ in range(rng.randrange(3)):
            await env.cycle()


@cocotb.test()
async def test_back_to_back(dut):
    env = await setup_env(dut, 8)
    rng = env.rng
    await env.apb_write(A_INTEN, 1)
    await env.apb_write(A_CTRL, 1)
    for _ in range(40):
        if rng.random() < 0.6:
            await env.apb_write(A_CSTIME, rng.getrandbits(32))
            await env.apb_write(A_CLKDIV, rng.choice([0, 1, 2, 3]))
            await env.apb_write(A_CTRL, 1 | (rng.getrandbits(2) << 1))
            await env.apb_write(A_LEN, rng.randrange(3))
            if rng.random() < 0.3:
                await env.apb_write(A_INTSTAT, 1)
        cmd = env.rand_cmd(rng.getrandbits(1), 0)
        for _ in range(rng.choice([0, 0, 1, 2, 5])):
            await env.cycle()
        await env.apb_write(A_CMD, cmd)
        if rng.random() < 0.3:
            await env.apb_write(A_CMD, env.rand_cmd(0, 0))
        await env.wait_idle({"rx": 0.5, "tx": 0.5})
    # very slow clock divider
    await env.apb_write(A_CSTIME, 0)
    await env.apb_write(A_CLKDIV, 255)
    await env.apb_write(A_LEN, 0)
    await env.apb_write(A_CTRL, 1)
    await env.go(0x800000A5, {}, soft=12000, hard=15000)
    await env.apb_write(A_CLKDIV, 0)
    await env.go(0x8000003C, {}, soft=12000, hard=15000)
    for _ in range(5):
        await env.cycle()


@cocotb.test()
async def test_async_reset(dut):
    env = await setup_env(dut, 7)
    rng = env.rng
    for _ in range(4):
        await env.apb_write(A_INTEN, 7)
        await env.apb_write(A_CTRL, 1)
        await env.apb_write(A_CLKDIV, rng.choice([0, 1]))
        await env.apb_write(A_LEN, 0)
        await env.go(0x80000000 | 0x9F, {})
        for i in range(3):
            await env.apb_write(A_TX, 0xF0 | i)
        await env.apb_write(A_CTRL, 3)
        await env.apb_write(A_ADDR, rng.getrandbits(32))
        await env.apb_write(A_LEN, 4)
        await env.apb_write(A_CMD, 0x80010000 | 0x100 | 0xFF)
        for _ in range(rng.randrange(5, 120)):
            await env.cycle()
        await env.reset_mid()
        for _ in range(10):
            await env.cycle()
