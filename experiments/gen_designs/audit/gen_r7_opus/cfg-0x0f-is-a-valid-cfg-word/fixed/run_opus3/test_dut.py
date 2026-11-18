import random
from collections import deque
from itertools import product

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10

A_CMD = 0x00
A_CFG = 0x04
A_DIV = 0x08
A_LINE = 0x0C
A_STATUS = 0x10
A_INTF = 0x14
A_INTE = 0x18
A_TX = 0x1C
A_RX = 0x20
A_BCNT = 0x24
A_CRC = 0x28
A_RDATA = 0x2C
A_CTRL = 0x30

F_DONE = 1
F_PDET = 2
F_SDET = 4
F_TOUT = 8
F_TXUR = 16
F_RXOR = 32
F_ABRT = 64
F_REJ = 128
F_TXOVF = 256
F_RXUF = 512
F_RXNE = 1024
F_TXE = 2048

STD = {"A": 6, "B": 64, "C": 60, "D": 10, "E": 9, "F": 55, "G": 0, "H": 480, "SI": 8, "I": 70, "J": 410}
OD = {"A": 4, "B": 30, "C": 30, "D": 10, "E": 4, "F": 28, "G": 10, "H": 280, "SI": 3, "I": 34, "J": 160}

OTHERS = [A_INTF, A_CMD, A_RDATA, A_CRC, A_CFG, A_BCNT, A_RX, A_DIV, A_LINE, A_INTE,
          A_TX, A_CTRL, 0x34, 0x38, 0x3C, 0x40, 0x8010, 0xFFFF0012, 0x2B, 0x23,
          0x10000, 0x7FD0, 0x15]


def cfgv(v):
    v &= 0xF
    return v | ((~v & 0xF) << 4)


def ival(sig):
    try:
        return int(sig.value)
    except Exception:
        return -1


def bits_of(b):
    return [(b >> i) & 1 for i in range(8)]


def crc8(data, crc=0):
    for byte in data:
        for i in range(8):
            b = (byte >> i) & 1
            f = (crc & 1) ^ b
            crc = (crc >> 1) ^ (0x8C if f else 0)
    return crc


def tdir(i, c, d):
    if i == 0 and c == 0:
        return d & 1
    if i == 0 and c == 1:
        return 0
    return 1


# ---------------------------------------------------------------------------
# Cycle accurate reference model
# ---------------------------------------------------------------------------
class Model:
    def reset(self):
        self.cmd_op = 0
        self.cmd_data = 0
        self.cfg = 0
        self.div = 0x1863
        self.filt = 3
        self.tmo = 64
        self.busy = 0
        self.pres = 0
        self.short = 0
        self.sbr = 0
        self.tsb = 0
        self.dir = 0
        self.spuon = 0
        self.oe = 0
        self.o = 0
        self.tx = []
        self.rx = []
        self.rwait = 0
        self.fstall = 0
        self.intf = 0
        self.inte = 0
        self.irq = 0
        self.pend = 0
        self.bcnt = 0
        self.crc = 0
        self.rdata = 0
        self.s1 = 1
        self.s2 = 1
        self.fl = 1
        self.fcnt = 0
        self.count = 0
        self.phase = "idle"
        self.t = 0
        self.k = 0
        self.idx = 0
        self.byte = 0
        self.prm = STD
        self.rel = 0
        self.samp = 0
        self.endt = 0
        self.apu_off = -1
        self.txpop = False
        self.rxpush = None
        self.unk = 0
        self.p_fl = 1
        self.p_tmo = 0
        self.p_txl = 0
        self.p_rxl = 0
        self.p_head = 0
        self.p_bcnt = 0
        self.p_sbr = 0

    def status(self):
        return (self.busy | (self.pres << 1) | (self.short << 2) | (self.sbr << 3)
                | (self.tsb << 4) | (self.dir << 5) | (self.fl << 6) | (self.spuon << 7)
                | (len(self.tx) << 8) | (len(self.rx) << 12) | (self.rwait << 16)
                | (self.fstall << 17))

    def rd(self, addr):
        if (addr >> 6) & 0x3FF:
            return 0
        w = (addr >> 2) & 0xF
        if w == 0:
            return (self.cmd_data << 8) | self.cmd_op
        if w == 1:
            return self.cfg
        if w == 2:
            return self.div
        if w == 3:
            return (self.tmo << 8) | self.filt
        if w == 4:
            return self.status()
        if w == 5:
            return self.intf
        if w == 6:
            return self.inte
        if w == 8:
            return self.rx[0] if self.rx else 0
        if w == 9:
            return self.bcnt
        if w == 10:
            return self.crc
        if w == 11:
            return self.rdata
        return 0

    def set_drive(self, oe, o, spu):
        self.oe = oe
        self.o = o
        self.spuon = spu

    def end_cmd(self, flags):
        self.busy = 0
        self.phase = "idle"
        self.rwait = 0
        self.fstall = 0
        self.pend |= F_DONE | flags

    def crc_upd(self, b):
        f = (self.crc & 1) ^ b
        self.crc = (self.crc >> 1) ^ (0x8C if f else 0)

    def slot_type(self):
        op = self.cmd_op
        d = self.cmd_data
        if op == 2:
            return "rd" if (d & 1) else "w0"
        if op == 3:
            return "w1" if ((d >> self.idx) & 1) else "w0"
        if op == 4:
            return "rd"
        if op == 5:
            if self.idx < 2:
                return "rd"
            return "w1" if self.dir else "w0"
        return "rd" if ((self.byte >> self.idx) & 1) else "w0"

    def check(self):
        if self.p_fl:
            typ = self.slot_type()
            p = self.prm
            if typ == "w1":
                r, s, e = p["A"], p["A"] + p["E"], p["A"] + p["B"]
            elif typ == "rd":
                r, s, e = p["A"], p["A"] + p["E"], p["A"] + p["E"] + p["F"]
            else:
                r, s, e = p["C"], p["A"] + p["E"], p["C"] + p["D"]
            self.rel = r
            self.samp = s
            self.endt = e
            self.phase = "slot"
            self.t = 0
            self.apu_off = -1
            self.set_drive(1, 0, 0)
            self.rwait = 0
        elif self.k >= self.p_tmo:
            self.end_cmd(F_TOUT)
        else:
            self.phase = "wait"
            self.rwait = 1

    def due(self):
        self.k = 0
        self.check()

    def take(self):
        if self.p_txl == 0:
            if self.cfg & 8:
                self.phase = "take"
                self.fstall = 1
            else:
                self.end_cmd(F_TXUR)
        else:
            self.txpop = True
            self.byte = self.p_head
            self.fstall = 0
            self.idx = 0
            self.due()

    def store(self):
        if self.p_rxl >= 4:
            if self.cfg & 8:
                self.phase = "store"
                self.fstall = 1
            else:
                self.end_cmd(F_RXOR)
        else:
            self.rxpush = self.rdata
            self.bcnt = (self.p_bcnt - 1) & 0xFF
            self.fstall = 0
            if self.p_bcnt == 1:
                self.end_cmd(0)
            else:
                self.take()

    def sample(self, s):
        op = self.cmd_op
        if op == 2:
            self.sbr = s
        elif op == 3:
            self.rdata = (self.rdata >> 1) | (s << 7)
            self.crc_upd((self.cmd_data >> self.idx) & 1)
        elif op == 4 or op == 6:
            self.rdata = (self.rdata >> 1) | (s << 7)
            self.crc_upd(s)
        elif op == 5:
            if self.idx == 0:
                self.sbr = s
            elif self.idx == 1:
                self.tsb = s
                self.dir = tdir(self.p_sbr, s, self.cmd_data)

    def slot_end(self):
        op = self.cmd_op
        self.idx += 1
        if op == 2:
            n = 1
        elif op == 5:
            n = 3
        else:
            n = 8
        if self.idx < n:
            self.due()
        elif op == 6:
            self.store()
        else:
            self.end_cmd(0)

    def slot_ev(self):
        t = self.t
        if t == self.rel:
            op = self.cmd_op
            last = (op == 2) or (op == 3 and self.idx == 7)
            if last and (self.cfg & 2):
                self.set_drive(1, 1, 1)
                self.apu_off = -1
            elif self.cfg & 4:
                self.set_drive(1, 1, 0)
                self.apu_off = t + 2
            else:
                self.set_drive(0, 0, 0)
                self.apu_off = -1
        if t == self.apu_off:
            self.set_drive(0, 0, 0)
            self.apu_off = -1
        if t == self.samp:
            self.sample(self.p_fl)
        if t == self.endt:
            self.slot_end()

    def rst_ev(self):
        p = self.prm
        t = self.t
        g = p["G"]
        gh = g + p["H"]
        if t == g:
            self.set_drive(1, 0, 0)
        if t == gh:
            if self.cfg & 4:
                self.set_drive(1, 1, 0)
            else:
                self.set_drive(0, 0, 0)
        if t == gh + 2:
            self.set_drive(0, 0, 0)
        if t == gh + p["SI"]:
            self.short = 0 if self.p_fl else 1
            if not self.p_fl:
                self.end_cmd(F_SDET)
                return
        if t == gh + p["I"]:
            self.pres = 0 if self.p_fl else 1
            if self.pres:
                self.pend |= F_PDET
        if t == gh + p["I"] + p["J"]:
            self.end_cmd(0)

    def eng(self):
        ph = self.phase
        if ph == "lead":
            op = self.cmd_op
            if op == 1:
                self.phase = "rst"
                self.t = 0
                if self.prm["G"] == 0:
                    self.set_drive(1, 0, 0)
            elif op == 6:
                self.take()
            else:
                self.idx = 0
                self.due()
        elif ph == "rst":
            self.t += 1
            self.rst_ev()
        elif ph == "wait":
            self.k += 1
            self.check()
        elif ph == "slot":
            self.t += 1
            self.slot_ev()
        elif ph == "take":
            self.take()
        elif ph == "store":
            self.store()

    def step(self, psel, pen, pwr, paddr, pwdata, owi):
        busy = self.busy
        cfg = self.cfg
        txl = len(self.tx)
        rxl = len(self.rx)
        fl = self.fl
        spuon = self.spuon
        intf = self.intf
        inte = self.inte
        oe = self.oe
        o = self.o
        bcnt = self.bcnt
        acc = psel == 1 and pen == 1
        mapped = ((paddr >> 6) & 0x3FF) == 0
        word = ((paddr >> 2) & 0xF) if mapped else -1
        wr = acc and pwr == 1
        rdt = acc and pwr == 0
        abort = wr and word == 12 and (pwdata & 1) == 1
        # timebase
        adiv = ((self.div >> 8) & 0xFF) if (cfg & 1) else (self.div & 0xFF)
        tick = False
        if abort or not busy:
            self.count = 0
        elif self.count >= adiv:
            tick = True
            self.count = 0
        else:
            self.count += 1
        # input path
        bus = 1 if (owi == 1 and not (oe == 1 and o == 0)) else 0
        s2 = self.s2
        self.s2 = self.s1
        self.s1 = bus
        if s2 == fl:
            self.fcnt = 0
        elif self.fcnt >= self.filt:
            self.fl = s2
            self.fcnt = 0
        else:
            self.fcnt += 1
        # flags
        setm = self.pend
        self.pend = 0
        if txl == 0:
            setm |= F_TXE
        if rxl > 0:
            setm |= F_RXNE
        self.irq = 1 if (intf & inte) else 0
        # engine
        self.txpop = False
        self.rxpush = None
        self.p_fl = fl
        self.p_tmo = self.tmo
        self.p_txl = txl
        self.p_rxl = rxl
        self.p_head = self.tx[0] if txl else 0
        self.p_bcnt = bcnt
        self.p_sbr = self.sbr
        if busy and abort:
            if self.phase in ("wait", "take", "store"):
                self.unk |= 0x30000
            self.busy = 0
            self.phase = "idle"
            self.rwait = 0
            self.fstall = 0
            self.set_drive(0, 0, 0)
            setm |= F_ABRT
        elif busy and tick:
            self.eng()
        # APB
        clr = 0
        txpush = None
        rxpop = False
        txflush = False
        rxflush = False
        if wr:
            if word == 0:
                op = pwdata & 0xF
                data = (pwdata >> 8) & 0xFF
                if (not busy) and 1 <= op <= 6 and not (op == 6 and bcnt == 0):
                    self.cmd_op = op
                    self.cmd_data = data
                    self.busy = 1
                    self.phase = "lead"
                    self.prm = OD if (cfg & 1) else STD
                    if spuon:
                        self.set_drive(0, 0, 0)
                        self.cfg &= ~2
                    if op == 1:
                        self.pres = 0
                        self.short = 0
                        self.cfg &= ~2
                else:
                    setm |= F_REJ
            elif word == 1:
                if (not busy) and ((pwdata >> 4) & 0xF) == ((~pwdata) & 0xF):
                    self.cfg = pwdata & 0xF
                    if spuon and not (pwdata & 2):
                        self.set_drive(0, 0, 0)
                else:
                    setm |= F_REJ
            elif word == 2:
                self.div = pwdata & 0xFFFF
            elif word == 3:
                self.filt = pwdata & 0xF
                self.tmo = (pwdata >> 8) & 0xFF
            elif word == 5:
                clr = pwdata & 0xFFF
            elif word == 6:
                self.inte = pwdata & 0xFFF
            elif word == 7:
                if txl < 4:
                    txpush = pwdata & 0xFF
                else:
                    setm |= F_TXOVF
            elif word == 9:
                if not busy:
                    self.bcnt = pwdata & 0xFF
            elif word == 10:
                self.crc = pwdata & 0xFF
            elif word == 12:
                if pwdata & 1:
                    self.set_drive(0, 0, 0)
                    self.cfg &= ~2
                    txflush = True
                if pwdata & 2:
                    txflush = True
                if pwdata & 4:
                    rxflush = True
        if rdt and word == 8:
            if rxl > 0:
                rxpop = True
            else:
                setm |= F_RXUF
        tx = self.tx[:]
        if self.txpop:
            tx.pop(0)
        if txpush is not None:
            tx.append(txpush)
        if txflush:
            tx = []
        rx = self.rx[:]
        if rxpop:
            rx.pop(0)
        if self.rxpush is not None:
            rx.append(self.rxpush)
        if rxflush:
            rx = []
        self.tx = tx
        self.rx = rx
        self.intf = ((intf & ~clr) | setm) & 0xFFF


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class Env:
    def init(self, dut):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.errs = []
        self.cyc = 0
        self.fc = 0
        self.lows = []
        self.force_low = False
        self.manual = False
        self.bits = None
        self.hold = 30
        self.dly = 0
        self.presence = None
        self.rst_min = 300
        self.rot = 0
        self.oi = 0
        self.park = None

    def err(self, msg):
        if len(self.errs) < 40:
            full = "cyc " + str(self.cyc) + ": " + msg
            self.errs.append(full)
            self.dut._log.error(full)

    def expect(self, cond, msg):
        if not cond:
            self.err("expect failed: " + msg)

    def compare(self, paddr):
        dut = self.dut
        m = self.m
        exp = m.rd(paddr)
        mask = 0xFFFFFFFF
        if ((paddr >> 6) & 0x3FF) == 0 and ((paddr >> 2) & 0xF) == 4:
            mask &= ~m.unk
        got = ival(dut.PRDATA)
        if got < 0 or ((got ^ exp) & mask):
            self.err("PRDATA @" + hex(paddr) + " got " + hex(got) + " exp " + hex(exp)
                     + " phase " + m.phase)
        for nm, sig, e in (("IRQ", dut.IRQ, m.irq), ("ow_o", dut.ow_o, m.o),
                           ("ow_oe", dut.ow_oe, m.oe), ("spu_o", dut.spu_o, m.spuon),
                           ("PREADY", dut.PREADY, 1)):
            g = ival(sig)
            if g != e:
                self.err(nm + " got " + str(g) + " exp " + str(e) + " phase " + m.phase
                         + " t " + str(m.t))

    async def monitor(self):
        dut = self.dut
        m = self.m
        while True:
            await RisingEdge(dut.PCLK)
            self.cyc += 1
            psel = ival(dut.PSEL)
            pen = ival(dut.PENABLE)
            pwr = ival(dut.PWRITE)
            paddr = ival(dut.PADDR)
            pwdata = ival(dut.PWDATA)
            owi = ival(dut.ow_i)
            if ival(dut.PRESETn) == 0:
                m.reset()
            else:
                m.step(psel, pen, pwr, paddr, pwdata, owi)
            await ReadOnly()
            self.compare(paddr)

    async def device(self):
        dut = self.dut
        prev = 0
        plen = 0
        while True:
            await FallingEdge(dut.PCLK)
            self.fc += 1
            fc = self.fc
            if self.manual:
                prev = 0
                continue
            pd = 1 if (ival(dut.ow_oe) == 1 and ival(dut.ow_o) == 0) else 0
            if pd and not prev:
                plen = 0
                if self.bits is not None:
                    b = self.bits.popleft() if self.bits else 1
                    if b == 0:
                        self.lows.append((fc + self.dly, fc + self.dly + self.hold))
            if pd:
                plen += 1
            if prev and not pd and self.presence is not None and plen >= self.rst_min:
                d, ln = self.presence
                self.lows.append((fc + d, fc + d + ln))
            prev = pd
            self.lows = [iv for iv in self.lows if iv[1] > fc]
            low = self.force_low or any(a <= fc < b for (a, b) in self.lows)
            dut.ow_i.value = 0 if low else 1

    def nxt_addr(self):
        if self.park is not None:
            return self.park
        self.rot += 1
        if self.rot % 3:
            return A_STATUS
        self.oi = (self.oi + 1) % len(OTHERS)
        return OTHERS[self.oi]

    async def idle(self, n):
        for _ in range(n):
            self.dut.PADDR.value = self.nxt_addr()
            await FallingEdge(self.dut.PCLK)

    async def write(self, addr, data):
        dut = self.dut
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 1
        dut.PADDR.value = addr & 0xFFFFFFFF
        dut.PWDATA.value = data & 0xFFFFFFFF
        await FallingEdge(dut.PCLK)
        dut.PENABLE.value = 1
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = self.nxt_addr()

    async def read(self, addr):
        dut = self.dut
        dut.PSEL.value = 1
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = addr & 0xFFFFFFFF
        await FallingEdge(dut.PCLK)
        dut.PENABLE.value = 1
        await ReadOnly()
        v = ival(dut.PRDATA)
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PADDR.value = self.nxt_addr()
        return v

    async def until(self, cond, maxc, what, fail=True):
        n = 0
        while not cond():
            if n >= maxc:
                if fail:
                    self.err("timeout waiting for " + what)
                return False
            await self.idle(1)
            n += 1
        return True

    async def run(self, op, data=0, maxc=20000):
        await self.write(A_CMD, (op & 0xF) | ((data & 0xFF) << 8))
        await self.until(lambda: self.m.busy == 0, maxc, "command end")
        await self.idle(3)

    async def finish(self):
        await self.idle(6)
        assert not self.errs, "\n".join(self.errs[:12])


async def setup(dut, div=None, line=None):
    env = Env()
    env.init(dut)
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.ow_i.value = 1
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    cocotb.start_soon(env.monitor())
    cocotb.start_soon(env.device())
    await FallingEdge(dut.PCLK)
    dut.PRESETn.value = 1
    if div is not None:
        await env.write(A_DIV, div)
    if line is not None:
        await env.write(A_LINE, line)
    return env


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
@cocotb.test()
async def test_registers(dut):
    env = await setup(dut)
    await env.idle(30)
    s = await env.read(A_STATUS)
    env.expect(s == 0x40, "STATUS reset " + hex(s))
    for a, e in ((A_CMD, 0), (A_CFG, 0), (A_DIV, 0x1863), (A_LINE, 0x4003), (A_INTF, 0x800),
                 (A_INTE, 0), (A_TX, 0), (A_BCNT, 0), (A_CRC, 0), (A_RDATA, 0),
                 (A_CTRL, 0), (0x34, 0), (0x38, 0), (0x3C, 0)):
        v = await env.read(a)
        env.expect(v == e, "reset value at " + hex(a) + " = " + hex(v))
    await env.write(A_DIV | 0xFFFF0003, 0x12345678)
    v = await env.read(A_DIV)
    env.expect(v == 0x5678, "DIV alias write " + hex(v))
    await env.write(0x48, 0xFFFF)
    await env.write(0x8008, 0xFFFF)
    await env.write(0x34, 0xFFFF)
    await env.write(0x38, 0xFFFF)
    await env.write(0x3C, 0xFFFF)
    v = await env.read(A_DIV)
    env.expect(v == 0x5678, "unmapped writes " + hex(v))
    v = await env.read(0x10008)
    env.expect(v == 0x5678, "DIV read alias")
    v = await env.read(0x48)
    env.expect(v == 0, "unmapped read")
    await env.write(A_LINE, 0xFFFFFFFF)
    v = await env.read(A_LINE)
    env.expect(v == 0xFF0F, "LINE mask " + hex(v))
    await env.write(A_LINE, 0x4003)
    await env.write(A_DIV, 0x1863)
    await env.write(A_STATUS, 0xFFFFFFFF)
    await env.write(A_RDATA, 0xFF)
    await env.write(A_RX, 0x55)
    await env.write(A_BCNT, 0x1A5)
    v = await env.read(A_BCNT)
    env.expect(v == 0xA5, "BCNT " + hex(v))
    await env.write(A_CRC, 0x1C3)
    v = await env.read(A_CRC)
    env.expect(v == 0xC3, "CRC " + hex(v))
    await env.write(A_CFG, 0x5A)
    v = await env.read(A_CFG)
    env.expect(v == 0xA, "CFG accepted " + hex(v))
    await env.write(A_INTF, 0xFFF)
    await env.write(A_CFG, 0x1F)  # FIX(cfg-0x0f): 0x0F has PWDATA[7:4]=0x0 = ~0xF, a valid complement-checked word (spec 100-101), so it is accepted; 0x1F is not
    v = await env.read(A_CFG)
    env.expect(v == 0xA, "CFG rejected keeps " + hex(v))
    f = await env.read(A_INTF)
    env.expect((f & F_REJ) != 0, "REJ after bad CFG")
    await env.write(A_CFG, cfgv(5) | 0xABCD00)
    v = await env.read(A_CFG)
    env.expect(v == 5, "CFG upper ignored " + hex(v))
    await env.write(A_CFG, cfgv(0))
    for op in (0, 7, 8, 15):
        await env.write(A_INTF, 0xFFF)
        await env.write(A_CMD, op | 0xAB00)
        f = await env.read(A_INTF)
        env.expect((f & F_REJ) != 0, "REJ invalid op " + str(op))
        v = await env.read(A_CMD)
        env.expect(v == 0, "CMD unchanged")
    await env.write(A_BCNT, 0)
    await env.write(A_CMD, 6)
    await env.idle(3)
    await env.write(A_INTF, 0xFFF)
    await env.idle(1)
    f = await env.read(A_INTF)
    env.expect(f == F_TXE, "INTF after clear " + hex(f))
    await env.write(A_INTE, 0xFFFFFFFF)
    v = await env.read(A_INTE)
    env.expect(v == 0xFFF, "INTE " + hex(v))
    await env.idle(3)
    for i in range(5):
        await env.write(A_TX, 0x10 + i)
    s = await env.read(A_STATUS)
    env.expect(((s >> 8) & 7) == 4, "TXLVL 4")
    v = await env.read(A_RX)
    env.expect(v == 0, "RX empty read")
    await env.read(0x60)
    await env.read(0xFFFF0022)
    f = await env.read(A_INTF)
    env.expect((f & (F_TXOVF | F_RXUF)) == (F_TXOVF | F_RXUF), "TXOVF RXUF " + hex(f))
    # PSEL=0 with PENABLE=1 is not a transfer
    dut.PSEL.value = 0
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = A_CMD
    dut.PWDATA.value = 0x0102
    await FallingEdge(dut.PCLK)
    dut.PADDR.value = A_TX
    await FallingEdge(dut.PCLK)
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    await env.idle(3)
    await env.write(A_CTRL, 0)
    await env.write(A_CTRL, 2)
    await env.write(A_TX, 1)
    await env.write(A_TX, 2)
    await env.write(A_INTF, 0xFFF)
    await env.write(A_CTRL, 1)
    await env.idle(2)
    f = await env.read(A_INTF)
    env.expect((f & F_ABRT) == 0, "no ABRT idle")
    await env.write(A_INTE, F_TXE)
    await env.idle(3)
    await env.write(A_INTE, 0)
    await env.idle(3)
    await env.write(A_INTF, 0xFFF)
    await env.idle(20)
    await env.finish()


@cocotb.test()
async def test_bit_std(dut):
    env = await setup(dut, div=0x0201, line=(40 << 8) | 2)
    env.bits = deque()
    env.hold = 50
    for apu in (0, 1):
        await env.write(A_CFG, cfgv(apu << 2))
        env.bits.clear()
        env.bits.append(1)
        await env.run(2, 0x01)
        s = await env.read(A_STATUS)
        env.expect(((s >> 3) & 1) == 1, "SBR 1")
        env.bits.clear()
        env.bits.append(0)
        await env.run(2, 0xFF)
        s = await env.read(A_STATUS)
        env.expect(((s >> 3) & 1) == 0, "SBR 0")
        env.bits.clear()
        env.bits.append(1)
        await env.run(2, 0x03)
        env.bits.clear()
        env.bits.append(1)
        await env.run(2, 0xFE)
        s = await env.read(A_STATUS)
        env.expect(((s >> 3) & 1) == 0, "SBR 0 after write-0")
        c = await env.read(A_CMD)
        env.expect(c == 0xFE02, "CMD readback " + hex(c))
    rng = random.Random(3)
    for dv in (0, 3, 7, 2):
        await env.write(A_DIV, 0x0100 | dv)
        env.bits.clear()
        env.bits.append(rng.getrandbits(1))
        await env.run(2, rng.getrandbits(8))
    await env.finish()


@cocotb.test()
async def test_sample_sweep(dut):
    env = await setup(dut, div=0x0100, line=(64 << 8) | 0)
    env.bits = deque()
    env.hold = 1
    for d in range(9, 16):
        env.bits.clear()
        env.bits.append(0)
        env.dly = d
        await env.run(2, 1)
        await env.idle(4)
    for d in (11, 12, 13):
        env.bits.clear()
        env.bits.extend([0] * 8)
        env.dly = d
        await env.run(3, 0xFF)
        await env.idle(4)
        env.bits.clear()
        env.bits.extend([0, 1] * 4)
        await env.run(4)
        await env.idle(4)
    await env.write(A_CFG, cfgv(1))
    await env.write(A_DIV, 0x0100)
    for d in range(10, 17):
        env.bits.clear()
        env.bits.append(0)
        env.dly = d
        await env.run(2, 1)
        await env.idle(4)
    for d in (12, 13, 14):
        env.bits.clear()
        env.bits.extend([0] * 8)
        env.dly = d
        await env.run(3, 0xFF)
        await env.idle(4)
    await env.finish()


@cocotb.test()
async def test_write_read_crc(dut):
    env = await setup(dut, div=0x0301, line=(40 << 8) | 1)
    await env.write(A_CRC, 0)
    data = [0x02, 0x1C, 0xB8, 0x01, 0xFF, 0x00]
    for d in data:
        await env.run(3, d)
        r = await env.read(A_RDATA)
        env.expect(r == d, "RDATA after WRITE " + hex(r))
    c = await env.read(A_CRC)
    env.expect(c == crc8(data), "CRC after writes " + hex(c))
    env.bits = deque()
    env.hold = 50
    await env.write(A_CRC, 0x5A)
    rd = [0xA5, 0x00, 0xFF, 0x96]
    for d in rd:
        env.bits.clear()
        env.bits.extend(bits_of(d))
        await env.run(4)
        r = await env.read(A_RDATA)
        env.expect(r == d, "RDATA after READ " + hex(r))
    c = await env.read(A_CRC)
    env.expect(c == crc8(rd, 0x5A), "CRC after reads " + hex(c))
    s = await env.read(A_STATUS)
    env.expect((s & 0x3F) == 0, "results untouched " + hex(s))
    await env.finish()


@cocotb.test()
async def test_triplet(dut):
    env = await setup(dut, div=0x0101, line=(40 << 8) | 1)
    env.bits = deque()
    env.hold = 50
    await env.write(A_CRC, 0x37)
    for idb, cmpb, dd in product((0, 1), (0, 1), (0, 1)):
        env.bits.clear()
        env.bits.extend([idb, cmpb, 1])
        await env.run(5, dd | 0xFE)
        s = await env.read(A_STATUS)
        exp = (idb << 3) | (cmpb << 4) | (tdir(idb, cmpb, dd) << 5)
        env.expect((s & 0x38) == exp, "triplet " + str((idb, cmpb, dd)) + " " + hex(s))
    env.bits.clear()
    env.bits.append(0)
    await env.run(2, 1)
    c = await env.read(A_CRC)
    env.expect(c == 0x37, "CRC untouched")
    await env.write(A_CFG, cfgv(4))
    env.bits.clear()
    env.bits.extend([0, 1, 1])
    await env.run(5, 1)
    await env.finish()


async def do_reset(env, pres, short):
    await env.write(A_INTF, 0xFFF)
    await env.run(1, 0xFF, maxc=5000)
    s = await env.read(A_STATUS)
    env.expect(((s >> 1) & 3) == (pres | (short << 1)), "reset result " + hex(s))
    f = await env.read(A_INTF)
    exp = F_DONE | (F_PDET if pres else 0) | (F_SDET if short else 0)
    env.expect((f & 0x3F) == exp, "reset flags " + hex(f))


@cocotb.test()
async def test_reset_std(dut):
    env = await setup(dut, div=0x0101, line=(64 << 8) | 1)
    env.rst_min = 300
    env.presence = (30, 200)
    await do_reset(env, 1, 0)
    env.presence = None
    await do_reset(env, 0, 0)
    env.force_low = True
    await env.idle(10)
    await do_reset(env, 0, 1)
    env.force_low = False
    await env.idle(10)
    await env.write(A_CFG, cfgv(4 | 2))
    env.presence = (30, 200)
    await do_reset(env, 1, 0)
    v = await env.read(A_CFG)
    env.expect(v == 4, "RESET clears SPU " + hex(v))
    await env.finish()


@cocotb.test()
async def test_reset_od(dut):
    env = await setup(dut, div=0x0101, line=(64 << 8) | 1)
    env.rst_min = 300
    await env.write(A_CFG, cfgv(1))
    env.presence = (15, 100)
    await do_reset(env, 1, 0)
    env.presence = None
    await do_reset(env, 0, 0)
    env.force_low = True
    await env.idle(10)
    await do_reset(env, 0, 1)
    env.force_low = False
    await env.idle(10)
    await env.write(A_CFG, cfgv(5))
    env.presence = (15, 100)
    await do_reset(env, 1, 0)
    await env.finish()


@cocotb.test()
async def test_reset_sweep(dut):
    env = await setup(dut, div=0x0100, line=(64 << 8) | 0)
    env.rst_min = 200
    for d in list(range(3, 8)) + list(range(65, 70)):
        env.presence = (d, 1)
        await env.run(1, 0, maxc=3000)
        await env.idle(3)
    await env.write(A_CFG, cfgv(1))
    for d in list(range(1, 6)) + list(range(63, 68)):
        env.presence = (d, 1)
        await env.run(1, 0, maxc=3000)
        await env.idle(3)
    await env.finish()


@cocotb.test()
async def test_od_slots(dut):
    env = await setup(dut, div=0x0105, line=(40 << 8) | 1)
    await env.write(A_CFG, cfgv(1))
    env.bits = deque()
    env.hold = 30
    await env.write(A_CRC, 0)
    await env.run(3, 0xA5)
    r = await env.read(A_RDATA)
    env.expect(r == 0xA5, "OD write RDATA " + hex(r))
    env.bits.extend(bits_of(0x3C))
    await env.run(4)
    r = await env.read(A_RDATA)
    env.expect(r == 0x3C, "OD read RDATA " + hex(r))
    c = await env.read(A_CRC)
    env.expect(c == crc8([0xA5, 0x3C]), "OD CRC")
    env.bits.clear()
    env.bits.append(0)
    await env.run(2, 1)
    await env.run(2, 0)
    env.bits.clear()
    env.bits.extend([1, 0, 1])
    await env.run(5, 0)
    s = await env.read(A_STATUS)
    env.expect((s & 0x38) == 0x28, "OD triplet " + hex(s))
    await env.write(A_CFG, cfgv(5))
    env.bits.clear()
    await env.run(3, 0x0F)
    env.bits.extend(bits_of(0x81))
    await env.run(4)
    await env.finish()


@cocotb.test()
async def test_default_div(dut):
    env = await setup(dut, line=(64 << 8) | 3)
    env.bits = deque([0])
    env.hold = 3000
    await env.run(2, 1, maxc=10000)
    s = await env.read(A_STATUS)
    env.expect(((s >> 3) & 1) == 0, "SBR default div")
    env.bits.clear()
    await env.write(A_CFG, cfgv(1))
    await env.run(3, 0x81, maxc=12000)
    env.hold = 400
    env.bits.extend(bits_of(0x9A))
    await env.run(4, 0, maxc=12000)
    r = await env.read(A_RDATA)
    env.expect(r == 0x9A, "default OD read " + hex(r))
    await env.finish()


@cocotb.test()
async def test_block_basic(dut):
    env = await setup(dut, div=0x0100, line=(30 << 8) | 1)
    env.bits = deque()
    env.hold = 30
    await env.write(A_CRC, 0)
    tx = [0xA5, 0x3C, 0xFF]
    dv = [0xF0, 0xFF, 0x5A]
    for b in tx:
        await env.write(A_TX, b)
    await env.write(A_BCNT, 3)
    for d in dv:
        env.bits.extend(bits_of(d))
    await env.write(A_INTF, 0xFFF)
    await env.run(6, 0x77)
    exp = [t & d for t, d in zip(tx, dv)]
    s = await env.read(A_STATUS)
    env.expect(((s >> 12) & 7) == 3 and ((s >> 8) & 7) == 0, "levels " + hex(s))
    v = await env.read(A_BCNT)
    env.expect(v == 0, "BCNT 0")
    f = await env.read(A_INTF)
    env.expect((f & 0x3F) == F_DONE, "block flags " + hex(f))
    for e in exp:
        r = await env.read(A_RX)
        env.expect(r == e, "RX byte " + hex(r) + " exp " + hex(e))
    c = await env.read(A_CRC)
    env.expect(c == crc8(exp), "block CRC")
    # concurrent pushes during block
    await env.write(A_TX, 0x81)
    await env.write(A_BCNT, 4)
    env.bits.clear()
    await env.write(A_CMD, 6)
    await env.idle(100)
    await env.write(A_TX, 0x42)
    await env.write(A_TX, 0x24)
    await env.idle(300)
    await env.write(A_TX, 0x99)
    await env.until(lambda: env.m.busy == 0, 5000, "block end")
    await env.idle(4)
    for i in range(5):
        await env.read(A_RX)
    await env.finish()


@cocotb.test()
async def test_block_errors(dut):
    env = await setup(dut, div=0x0100, line=(30 << 8) | 1)
    env.bits = deque()
    env.hold = 30
    await env.write(A_CFG, cfgv(0))
    await env.write(A_TX, 0x11)
    await env.write(A_TX, 0x22)
    await env.write(A_BCNT, 3)
    await env.write(A_INTF, 0xFFF)
    await env.run(6)
    f = await env.read(A_INTF)
    env.expect((f & 0x3F) == (F_DONE | F_TXUR), "TXUR flags " + hex(f))
    v = await env.read(A_BCNT)
    env.expect(v == 1, "BCNT after TXUR " + hex(v))
    s = await env.read(A_STATUS)
    env.expect(((s >> 12) & 7) == 2, "RX 2 after TXUR")
    # RXOR
    for b in (0x33, 0x44, 0x55):
        await env.write(A_TX, b)
    await env.write(A_BCNT, 3)
    await env.write(A_INTF, 0xFFF)
    await env.run(6)
    f = await env.read(A_INTF)
    env.expect((f & 0x3F) == (F_DONE | F_RXOR), "RXOR flags " + hex(f))
    v = await env.read(A_BCNT)
    env.expect(v == 1, "BCNT after RXOR " + hex(v))
    s = await env.read(A_STATUS)
    env.expect(((s >> 12) & 7) == 4 and ((s >> 8) & 7) == 0, "levels after RXOR " + hex(s))
    await env.write(A_CTRL, 4)
    # BCNT write while busy ignored
    await env.write(A_TX, 0x66)
    await env.write(A_BCNT, 1)
    await env.write(A_CMD, 6)
    await env.idle(10)
    await env.write(A_BCNT, 9)
    await env.until(lambda: env.m.busy == 0, 2000, "block end")
    await env.idle(3)
    v = await env.read(A_BCNT)
    env.expect(v == 0, "BCNT write ignored while busy")
    # block timeout
    await env.write(A_LINE, (3 << 8) | 1)
    env.force_low = True
    await env.idle(8)
    await env.write(A_TX, 0x77)
    await env.write(A_BCNT, 2)
    await env.write(A_INTF, 0xFFF)
    await env.run(6)
    f = await env.read(A_INTF)
    env.expect((f & 0x3F) == (F_DONE | F_TOUT), "block TOUT " + hex(f))
    env.force_low = False
    await env.idle(8)
    # flushes during a block
    await env.write(A_LINE, (30 << 8) | 1)
    for b in (1, 2, 3, 4):
        await env.write(A_TX, b)
    await env.write(A_BCNT, 4)
    await env.write(A_CMD, 6)
    await env.idle(200)
    await env.write(A_CTRL, 2)
    await env.idle(300)
    await env.write(A_CTRL, 4)
    await env.until(lambda: env.m.busy == 0, 5000, "block end")
    await env.finish()


@cocotb.test()
async def test_block_stall(dut):
    env = await setup(dut, div=0x0100, line=(30 << 8) | 1)
    rng = random.Random(42)
    env.bits = deque(rng.getrandbits(1) for _ in range(200))
    env.hold = 30
    await env.write(A_CFG, cfgv(8))
    await env.write(A_TX, 0x11)
    await env.write(A_BCNT, 6)
    await env.write(A_CMD, 6)
    n = 0
    while env.m.busy and n < 4000:
        if env.m.fstall:
            await env.idle(rng.randint(1, 30))
            if env.m.phase == "take":
                await env.write(A_TX, rng.getrandbits(8))
            elif env.m.phase == "store":
                await env.read(A_RX)
        else:
            await env.idle(1)
        n += 1
    env.expect(env.m.busy == 0, "stall block finished")
    await env.idle(4)
    await env.write(A_CTRL, 4)
    # take stall at command start
    await env.write(A_BCNT, 2)
    await env.write(A_CMD, 6)
    await env.idle(25)
    s = await env.read(A_STATUS)
    env.expect(((s >> 17) & 1) == 1, "FSTALL at start " + hex(s))
    await env.write(A_TX, 0x5A)
    await env.write(A_TX, 0xC3)
    await env.until(lambda: env.m.busy == 0, 4000, "block end")
    await env.idle(4)
    for i in range(3):
        await env.read(A_RX)
    await env.finish()


@cocotb.test()
async def test_spu(dut):
    env = await setup(dut, div=0x0101, line=(64 << 8) | 1)
    await env.write(A_CFG, cfgv(2))
    await env.run(2, 1)
    env.expect(ival(dut.spu_o) == 1, "spu on after BIT")
    v = await env.read(A_CFG)
    env.expect(v == 2, "CFG SPU while on " + hex(v))
    s = await env.read(A_STATUS)
    env.expect(((s >> 7) & 1) == 1, "SPUON")
    await env.write(A_CFG, cfgv(6))
    await env.idle(4)
    env.expect(ival(dut.spu_o) == 1, "spu stays on")
    await env.write(A_CMD, 0x0F)
    await env.write(A_CFG, 0x00)
    await env.idle(4)
    env.expect(ival(dut.spu_o) == 1, "spu stays after rejects")
    await env.write(A_CFG, cfgv(4))
    await env.idle(2)
    env.expect(ival(dut.spu_o) == 0, "spu off by CFG")
    await env.write(A_CFG, cfgv(2))
    await env.run(3, 0x7E)
    env.expect(ival(dut.spu_o) == 1, "spu on after WRITE")
    await env.run(4)
    env.expect(ival(dut.spu_o) == 0, "spu off after READ")
    v = await env.read(A_CFG)
    env.expect(v == 0, "CFG cleared " + hex(v))
    await env.write(A_CFG, cfgv(2))
    await env.run(4)
    await env.run(5, 1)
    await env.write(A_TX, 0x55)
    await env.write(A_BCNT, 1)
    await env.run(6)
    v = await env.read(A_CFG)
    env.expect(v == 2, "still armed " + hex(v))
    env.expect(ival(dut.spu_o) == 0, "not on")
    await env.write(A_CFG, cfgv(6))
    await env.run(2, 0)
    env.expect(ival(dut.spu_o) == 1, "spu on after write-0 BIT")
    await env.write(A_INTF, 0xFFF)
    await env.write(A_CTRL, 1)
    await env.idle(3)
    env.expect(ival(dut.spu_o) == 0, "spu off by abort")
    v = await env.read(A_CFG)
    env.expect(v == 4, "abort clears SPU " + hex(v))
    f = await env.read(A_INTF)
    env.expect((f & F_ABRT) == 0, "no ABRT idle")
    await env.write(A_CFG, cfgv(2))
    await env.run(1, 0, maxc=5000)
    v = await env.read(A_CFG)
    env.expect(v == 0, "RESET clears armed SPU " + hex(v))
    await env.write(A_CFG, cfgv(2))
    env.force_low = True
    await env.idle(8)
    await env.write(A_LINE, (3 << 8) | 1)
    await env.run(3, 0xFF)
    v = await env.read(A_CFG)
    env.expect(v == 2, "timeout keeps SPU " + hex(v))
    env.force_low = False
    await env.idle(8)
    await env.write(A_LINE, (64 << 8) | 1)
    await env.run(2, 1)
    env.expect(ival(dut.spu_o) == 1, "spu on again")
    await env.write(A_CMD, 1)
    env.expect(ival(dut.spu_o) == 0, "spu off at RESET accept")
    await env.until(lambda: env.m.busy == 0, 5000, "reset end")
    await env.finish()


@cocotb.test()
async def test_abort(dut):
    env = await setup(dut, div=0x0101, line=(64 << 8) | 1)
    env.bits = deque()
    env.hold = 40
    cmds = [3 | (0x3C << 8), 4, 2 | 0x100, 2, 5 | 0x100, 3 | (0xFF << 8)]
    offs = [0, 1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14, 15, 20, 28, 29, 30, 31, 40,
            118, 119, 120, 121, 122, 136, 137, 138, 139, 150]
    for i, off in enumerate(offs):
        env.bits.clear()
        env.bits.extend([0, 1, 1, 0, 0, 1, 0, 1])
        cmd = cmds[i % len(cmds)]
        if i % 4 == 0:
            await env.write(A_CFG, cfgv(4))
        elif i % 4 == 2:
            await env.write(A_CFG, cfgv(0))
        await env.write(A_CRC, 0x11)
        await env.write(A_TX, i)
        await env.write(A_CMD, cmd)
        await env.idle(off)
        await env.write(A_CTRL, 1)
        await env.idle(2)
        s = await env.read(A_STATUS)
        env.expect((s & 1) == 0 and ((s >> 8) & 7) == 0, "abort idle " + hex(s))
        f = await env.read(A_INTF)
        if (cmd & 0xF) in (3, 4):
            env.expect((f & F_ABRT) != 0, "ABRT flag")
        await env.write(A_INTF, 0xFFF)
        await env.idle(50)
    env.bits.clear()
    for off in (0, 3, 500, 955, 958, 961, 963, 966, 975, 1000):
        await env.write(A_CFG, cfgv(4 if off % 2 else 0))
        await env.write(A_CMD, 1)
        await env.idle(off)
        await env.write(A_CTRL, 1 | 4)
        await env.idle(5)
    await env.write(A_DIV, 0x013C)
    await env.write(A_CMD, 0x0102)
    await env.idle(20)
    await env.write(A_CTRL, 1)
    await env.write(A_DIV, 0x0102)
    await env.run(2, 1)
    await env.write(A_DIV, 0x0100)
    for b in (1, 2, 3):
        await env.write(A_TX, b)
    await env.write(A_BCNT, 3)
    await env.write(A_CMD, 6)
    await env.idle(200)
    await env.write(A_CTRL, 1)
    await env.idle(4)
    await env.finish()


@cocotb.test()
async def test_timeout(dut):
    env = await setup(dut, div=0x0101, line=(5 << 8) | 1)
    env.force_low = True
    await env.idle(8)
    await env.write(A_INTF, 0xFFF)
    await env.run(2, 1)
    f = await env.read(A_INTF)
    env.expect((f & 0x3F) == (F_DONE | F_TOUT), "TOUT " + hex(f))
    await env.write(A_LINE, 1)
    await env.write(A_INTF, 0xFFF)
    await env.run(4)
    f = await env.read(A_INTF)
    env.expect((f & 0x3F) == (F_DONE | F_TOUT), "TOUT TMO0 " + hex(f))
    await env.write(A_LINE, (30 << 8) | 1)
    await env.write(A_INTF, 0xFFF)
    await env.write(A_CMD, 0x0102)
    await env.idle(20)
    s = await env.read(A_STATUS)
    env.expect(((s >> 16) & 1) == 1, "RWAIT " + hex(s))
    env.force_low = False
    await env.until(lambda: env.m.busy == 0, 3000, "end")
    await env.idle(3)
    f = await env.read(A_INTF)
    env.expect((f & 0x3F) == F_DONE, "no TOUT " + hex(f))
    env.force_low = True
    await env.idle(8)
    await env.write(A_LINE, (100 << 8) | 1)
    await env.write(A_CMD, 4)
    await env.idle(30)
    await env.write(A_LINE, (2 << 8) | 1)
    await env.until(lambda: env.m.busy == 0, 3000, "end")
    env.force_low = False
    await env.idle(10)
    await env.write(A_LINE, (64 << 8) | 1)
    env.bits = deque([1, 0, 1, 1, 1, 1, 1, 1])
    env.hold = 200
    await env.run(4)
    r = await env.read(A_RDATA)
    env.expect(r == 0xFD, "read with recovery " + hex(r))
    await env.write(A_LINE, (10 << 8) | 1)
    env.bits = deque([1, 0])
    env.hold = 300
    await env.write(A_INTF, 0xFFF)
    await env.run(3, 0xFF)
    f = await env.read(A_INTF)
    env.expect((f & 0x3F) == (F_DONE | F_TOUT), "mid TOUT " + hex(f))
    await env.idle(300)
    await env.finish()


@cocotb.test()
async def test_filter(dut):
    env = await setup(dut)
    env.manual = True
    env.park = A_STATUS
    dut.ow_i.value = 1
    await env.idle(5)
    for filt in (0, 1, 2, 3, 6, 15):
        await env.write(A_LINE, (64 << 8) | filt)
        await env.idle(3)
        lens = sorted(set([1, 2, filt, filt + 1, filt + 2, filt + 3]))
        for ln in lens:
            if ln < 1:
                continue
            dut.ow_i.value = 0
            await env.idle(ln)
            dut.ow_i.value = 1
            await env.idle(filt + 6)
        dut.ow_i.value = 0
        await env.idle(filt + 8)
        for ln in lens:
            if ln < 1:
                continue
            dut.ow_i.value = 1
            await env.idle(ln)
            dut.ow_i.value = 0
            await env.idle(filt + 6)
        dut.ow_i.value = 1
        await env.idle(filt + 8)
    await env.write(A_LINE, (64 << 8) | 15)
    dut.ow_i.value = 0
    await env.idle(6)
    await env.write(A_LINE, (64 << 8) | 2)
    await env.idle(10)
    dut.ow_i.value = 1
    await env.idle(5)
    await env.write(A_LINE, (64 << 8) | 9)
    await env.idle(30)
    rng = random.Random(77)
    for i in range(300):
        dut.ow_i.value = rng.getrandbits(1)
        if rng.random() < 0.05:
            await env.write(A_LINE, (64 << 8) | rng.randint(0, 6))
        await env.idle(rng.randint(1, 6))
    dut.ow_i.value = 1
    await env.idle(20)
    await env.finish()


@cocotb.test()
async def test_div_line_midcmd(dut):
    env = await setup(dut, div=0x0303, line=(64 << 8) | 1)
    rng = random.Random(11)
    for rep in range(2):
        for cfg, cmd in ((0, 3 | (0xC3 << 8)), (1, 4), (0, 2 | 0x100), (1, 3 | (0x5A << 8)),
                         (0, 1), (1, 5)):
            await env.write(A_DIV, 0x0202)
            await env.write(A_CFG, cfgv(cfg | (rep << 2)))
            await env.write(A_CMD, cmd)
            n = 0
            while env.m.busy and n < 300:
                await env.idle(rng.randint(0, 25))
                r = rng.random()
                if r < 0.6:
                    await env.write(A_DIV, (rng.randint(0, 3) << 8) | rng.randint(0, 3))
                elif r < 0.8:
                    await env.write(A_LINE, (rng.choice([0, 1, 3, 10, 64, 255]) << 8)
                                    | rng.randint(0, 2))
                else:
                    await env.write(A_CRC, rng.getrandbits(8))
                n += 1
            if env.m.busy:
                await env.write(A_CTRL, 1)
            await env.idle(8)
    await env.finish()


@cocotb.test()
async def test_async_reset(dut):
    env = await setup(dut, div=0x0101, line=(64 << 8) | 1)
    await env.write(A_INTE, 0xFFF)
    await env.write(A_CFG, cfgv(6))
    await env.write(A_DIV, 0x0101)
    await env.run(2, 1)
    await env.idle(3)
    env.expect(ival(dut.spu_o) == 1, "spu on before reset")
    env.expect(ival(dut.IRQ) == 1, "IRQ before reset")
    dut.PADDR.value = A_LINE
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    env.expect(ival(dut.spu_o) == 0, "async spu")
    env.expect(ival(dut.ow_oe) == 0, "async oe")
    env.expect(ival(dut.ow_o) == 0, "async o")
    env.expect(ival(dut.IRQ) == 0, "async IRQ")
    env.expect(ival(dut.PRDATA) == 0x4003, "async LINE")
    dut.PADDR.value = A_STATUS
    await Timer(1, "ns")
    env.expect(ival(dut.PRDATA) == 0x40, "async STATUS")
    await FallingEdge(dut.PCLK)
    await env.idle(3)
    dut.PRESETn.value = 1
    await env.idle(5)
    await env.write(A_DIV, 0x0101)
    await env.write(A_CMD, 3)
    await env.idle(30)
    env.expect(ival(dut.ow_oe) == 1, "pulldown before reset")
    dut.PADDR.value = A_CMD
    await Timer(3, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    env.expect(ival(dut.ow_oe) == 0, "async oe mid command")
    env.expect(ival(dut.PRDATA) == 0, "async CMD")
    await FallingEdge(dut.PCLK)
    await env.idle(2)
    dut.PRESETn.value = 1
    await env.idle(10)
    await env.finish()


@cocotb.test()
async def test_random(dut):
    env = await setup(dut, div=0x0101, line=(40 << 8) | 1)
    rng = random.Random(20240601)
    env.bits = deque()
    env.presence = (20, 80)
    env.rst_min = 300
    while env.cyc < 30000:
        r = rng.random()
        if r < 0.20:
            op = rng.choice([1, 2, 2, 3, 3, 4, 4, 5, 6, 6, 6, 0, 9])
            env.bits.clear()
            env.bits.extend((0 if rng.random() < 0.3 else 1) for _ in range(40))
            env.hold = rng.randint(1, 70)
            env.dly = rng.randint(0, 12)
            await env.write(A_CMD, op | (rng.getrandbits(8) << 8) | (rng.getrandbits(16) << 16))
        elif r < 0.27:
            v = rng.getrandbits(4)
            w = cfgv(v) if rng.random() < 0.85 else rng.getrandbits(8)
            await env.write(A_CFG, w)
        elif r < 0.31:
            await env.write(A_DIV, (rng.randint(0, 3) << 8) | rng.randint(0, 3))
        elif r < 0.35:
            await env.write(A_LINE, (rng.choice([0, 1, 2, 5, 10, 40, 255]) << 8) | rng.randint(0, 3))
        elif r < 0.39:
            await env.write(A_INTF, rng.getrandbits(12))
        elif r < 0.42:
            await env.write(A_INTE, rng.getrandbits(12))
        elif r < 0.52:
            await env.write(A_TX, rng.getrandbits(8))
        elif r < 0.60:
            await env.read(rng.choice([A_RX, A_RX, 0xFFFF0021, A_STATUS, A_CRC]))
        elif r < 0.65:
            await env.write(A_BCNT, rng.randint(0, 5))
        elif r < 0.68:
            await env.write(A_CRC, rng.getrandbits(8))
        elif r < 0.71:
            await env.write(A_CTRL, rng.choice([1, 2, 4, 6, 7, 0]))
        elif r < 0.73:
            env.force_low = True
            await env.idle(rng.randint(3, 120))
            env.force_low = False
        elif r < 0.77:
            await env.until(lambda: env.m.busy == 0, 3000, "idle", fail=False)
        else:
            await env.idle(rng.randint(1, 60))
    await env.write(A_CTRL, 7)
    await env.finish()
