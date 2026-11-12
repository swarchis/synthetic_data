import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

CLK_NS = 10
TARGET = 0x50

# ---------------------------------------------------------------------------
# Cycle-accurate reference model of i2c_sys (master + target + bus)
# ---------------------------------------------------------------------------

NOP, CSTART, CSTOP, CWRITE, CREAD = 0, 1, 2, 3, 4
KEEP = 2
DIN = 3
# (scl_oen, sda_oen, sda_chk) after each step of a bit command
BIT_STEPS = {
    CSTART: ((KEEP, 1, 0), (1, 1, 0), (1, 0, 0), (1, 0, 0), (0, 0, 0)),
    CSTOP: ((0, 0, 0), (1, 0, 0), (1, 0, 0), (1, 1, 0)),
    CREAD: ((0, 1, 0), (1, 1, 0), (1, 1, 0), (0, 1, 0)),
    CWRITE: ((0, DIN, 0), (1, DIN, 0), (1, DIN, 1), (0, DIN, 0)),
}
B_IDLE, B_START, B_WRITE, B_READ, B_ACK, B_STOP = range(6)
T_IDLE, T_ADDR, T_PTR, T_DATA, T_SEND = range(5)


def maj(v):
    n = (v & 1) + ((v >> 1) & 1) + ((v >> 2) & 1)
    return 1 if n >= 2 else 0


def bits8(v):
    return "".join("1" if (v >> (7 - k)) & 1 else "0" for k in range(8))


BIN8 = [bits8(v) for v in range(256)]


class Model:
    def setup(self, hold=24, nack_stretch=True):
        self.hold = hold
        self.nack_stretch = nack_stretch
        self.ack_o = 0
        self.dscl_oen = 1
        self.dout = None
        self.reset_master()
        self.reset_target()
        self.dat_o = self.read_reg(0)
        return self

    def reset_master(self):
        self.prer = 0xFFFF
        self.ctr = 0
        self.txr = 0
        self.cr = 0
        self.al = 0
        self.rxack = 0
        self.tip = 0
        self.irq = 0
        self.inta = 0
        # byte controller
        self.sreg = 0
        self.sreg_x = 0
        self.dcnt = 0
        self.core_cmd = NOP
        self.core_txd = 0
        self.shift = 0
        self.ld = 0
        self.done = 0
        self.ack_out = 0
        self.bst = B_IDLE
        # bit controller
        self.cnt = 0
        self.clk_en = 1
        self.cscl0 = 0
        self.cscl1 = 0
        self.csda0 = 0
        self.csda1 = 0
        self.fcnt = 0
        self.fscl = 7
        self.fsda = 7
        self.sscl = 1
        self.ssda = 1
        self.dscl = 1
        self.dsda = 1
        self.slave_wait = 0
        self.sta_c = 0
        self.sto_c = 0
        self.busy = 0
        self.cmd_stop = 0
        self.al_bit = 0
        self.bit_st = None
        self.core_ack = 0
        self.scl_oen = 1
        self.sda_oen = 1
        self.sda_chk = 0

    def reset_target(self):
        self.scl_d = 1
        self.sda_d = 1
        self.tst = T_IDLE
        self.tcnt = 0
        self.tsr = 0
        self.ptr = 0
        self.tdir = 0
        self.tnack = 0
        self.mem = [0, 0, 0, 0]
        self.t_sda = 0
        self.t_scl = 0
        self.thold = 0
        self.ttx = 0

    def async_reset(self):
        self.reset_master()
        self.reset_target()

    def lines(self, i):
        scl = 1 if (self.scl_oen and not self.t_scl and not i["ext_scl"]) else 0
        sda = 1 if (self.sda_oen and not self.t_sda and not i["ext_sda"]) else 0
        return scl, sda

    def status(self):
        return (self.rxack << 7) | (self.busy << 6) | (self.al << 5) | (self.tip << 1) | self.irq

    def read_reg(self, adr):
        if adr == 0:
            return (self.prer & 0xFF, 0)
        if adr == 1:
            return ((self.prer >> 8) & 0xFF, 0)
        if adr == 2:
            return (self.ctr, 0)
        if adr == 3:
            return (self.sreg, self.sreg_x)
        if adr == 4:
            return (self.status(), 0)
        if adr == 5:
            return (self.txr, 0)
        if adr == 6:
            return (self.cr, 0)
        return (0, 0)

    def write_ambiguous(self, adr):
        # Edges with a register write where CR's automatic update would
        # matter are avoided (the specification does not pin them down).
        if adr == 4 and (self.ctr >> 7) & 1:
            return False
        if self.cr & 0x07:
            return True
        return bool((self.done or self.al_bit) and (self.cr & 0xF0))

    def step(self, i):
        scl, sda = self.lines(i)
        n_ack_o = 1 if (i["cyc"] and i["stb"] and not self.ack_o) else 0
        n_dat_o = self.read_reg(i["adr"])
        n_dscl_oen = self.scl_oen
        n_dout = self.ssda if (self.sscl and not self.dscl) else self.dout
        if not i["rst_n"]:
            self.reset_master()
            self.reset_target()
        else:
            self.step_target(i, scl, sda)
            self.step_master(i, scl, sda)
        self.ack_o = n_ack_o
        self.dat_o = n_dat_o
        self.dscl_oen = n_dscl_oen
        self.dout = n_dout

    def step_target(self, i, scl, sda):
        start_c = scl and self.scl_d and self.sda_d and not sda
        stop_c = scl and self.scl_d and (not self.sda_d) and sda
        rise = scl and not self.scl_d
        fall = (not scl) and self.scl_d
        trig = False
        st = self.tst
        if start_c:
            self.tst = T_ADDR
            self.tcnt = 0
            self.t_sda = 0
        elif stop_c:
            self.tst = T_IDLE
            self.t_sda = 0
        elif st == T_IDLE:
            pass
        elif st != T_SEND:
            if rise and self.tcnt < 8:
                self.tsr = ((self.tsr << 1) | sda) & 0xFF
                self.tcnt += 1
            elif fall and self.tcnt == 8:
                self.tcnt = 9
                if st == T_ADDR:
                    if (self.tsr >> 1) == TARGET:
                        self.t_sda = 1
                        self.tdir = self.tsr & 1
                    else:
                        self.tst = T_IDLE
                elif st == T_PTR:
                    self.ptr = self.tsr & 3
                    self.t_sda = 1
                else:
                    self.mem[self.ptr] = self.tsr
                    self.ptr = (self.ptr + 1) & 3
                    self.t_sda = 1
            elif fall and self.tcnt == 9:
                self.tcnt = 0
                trig = True
                if st == T_ADDR and self.tdir:
                    self.tst = T_SEND
                    self.ttx = self.mem[self.ptr]
                    self.t_sda = 0 if (self.ttx >> 7) & 1 else 1
                else:
                    self.t_sda = 0
                    self.tst = T_PTR if st == T_ADDR else T_DATA
        else:
            if rise:
                if self.tcnt < 8:
                    self.tcnt += 1
                elif self.tcnt == 8:
                    self.tnack = sda
                    self.tcnt = 9
            elif fall:
                if 1 <= self.tcnt <= 7:
                    self.t_sda = 0 if (self.ttx >> (7 - self.tcnt)) & 1 else 1
                elif self.tcnt == 8:
                    self.t_sda = 0
                elif self.tcnt == 9:
                    if self.tnack:
                        self.tst = T_IDLE
                        self.t_sda = 0
                        trig = self.nack_stretch
                    else:
                        trig = True
                        self.ptr = (self.ptr + 1) & 3
                        self.ttx = self.mem[self.ptr]
                        self.t_sda = 0 if (self.ttx >> 7) & 1 else 1
                        self.tcnt = 0
        if self.t_scl:
            self.thold -= 1
            if self.thold <= 0:
                self.t_scl = 0
        if trig and i["stretch_en"]:
            self.t_scl = 1
            self.thold = self.hold
        self.scl_d = scl
        self.sda_d = sda

    def step_master(self, i, scl, sda):
        rst = i["wb_rst"]
        cr = self.cr
        sta = (cr >> 7) & 1
        sto = (cr >> 6) & 1
        rd = (cr >> 5) & 1
        wr = (cr >> 4) & 1
        ack_in = (cr >> 3) & 1
        iack = cr & 1
        ena = (self.ctr >> 7) & 1
        dout = self.dout if self.dout is not None else 0

        # ---- registers of i2c_master_top
        prer, ctr, txr, ncr = self.prer, self.ctr, self.txr, cr
        if i["we"] and self.ack_o:
            a, d = i["adr"], i["dat"]
            if a == 0:
                prer = (prer & 0xFF00) | d
            elif a == 1:
                prer = (prer & 0x00FF) | (d << 8)
            elif a == 2:
                ctr = d
            elif a == 3:
                txr = d
            elif a == 4 and ena:
                ncr = d
        else:
            if self.done or self.al_bit:
                ncr &= 0x0F
            ncr &= 0xF8
        n_al = 1 if (self.al_bit or (self.al and not sta)) else 0
        n_rxack = self.ack_out
        n_tip = 1 if (rd or wr) else 0
        n_irq = 1 if ((self.done or self.al_bit or self.irq) and not iack) else 0
        n_inta = 1 if (self.irq and (self.ctr >> 6) & 1) else 0

        # ---- byte controller
        sreg, sreg_x, dcnt = self.sreg, self.sreg_x, self.dcnt
        if self.ld:
            sreg, sreg_x, dcnt = self.txr, 0, 7
        elif self.shift:
            sreg = ((sreg << 1) & 0xFF) | dout
            sreg_x = ((sreg_x << 1) & 0xFF) | (1 if self.dout is None else 0)
            dcnt = (dcnt - 1) & 7
        bst, ccmd, ackout = self.bst, self.core_cmd, self.ack_out
        txd = (self.sreg >> 7) & 1
        shift = 0
        ld = 0
        done = 0
        if self.al_bit:
            bst, ccmd, ackout, txd = B_IDLE, NOP, 0, 0
        else:
            core_ack = self.core_ack
            cnt_done = self.dcnt == 0
            go = (rd or wr or sto) and not self.done
            if bst == B_IDLE:
                if go:
                    if sta:
                        bst, ccmd = B_START, CSTART
                    elif rd:
                        bst, ccmd = B_READ, CREAD
                    elif wr:
                        bst, ccmd = B_WRITE, CWRITE
                    else:
                        bst, ccmd = B_STOP, CSTOP
                    ld = 1
            elif bst == B_START:
                if core_ack:
                    if rd:
                        bst, ccmd = B_READ, CREAD
                    else:
                        bst, ccmd = B_WRITE, CWRITE
                    ld = 1
            elif bst == B_WRITE:
                if core_ack:
                    if cnt_done:
                        bst, ccmd = B_ACK, CREAD
                    else:
                        bst, ccmd = B_WRITE, CWRITE
                        shift = 1
            elif bst == B_READ:
                if core_ack:
                    if cnt_done:
                        bst, ccmd = B_ACK, CWRITE
                    else:
                        bst, ccmd = B_READ, CREAD
                    shift = 1
                    txd = ack_in
            elif bst == B_ACK:
                if core_ack:
                    if sto:
                        bst, ccmd = B_STOP, CSTOP
                    else:
                        bst, ccmd = B_IDLE, NOP
                        done = 1
                    ackout = dout
                    txd = 1
                else:
                    txd = ack_in
            elif bst == B_STOP:
                if core_ack:
                    bst, ccmd = B_IDLE, NOP
                    done = 1

        # ---- bit controller
        scl_sync = self.dscl and (not self.sscl) and self.scl_oen
        if rst or self.cnt == 0 or not ena or scl_sync:
            n_cnt, n_clk_en = self.prer, 1
        elif self.slave_wait:
            n_cnt, n_clk_en = self.cnt, 0
        else:
            n_cnt, n_clk_en = self.cnt - 1, 0
        n_sw = 1 if ((self.scl_oen and not self.dscl_oen and not self.sscl)
                     or (self.slave_wait and not self.sscl)) else 0
        if not ena:
            n_fcnt = 0
        elif self.fcnt == 0:
            n_fcnt = (self.prer >> 2) & 0x3FFF
        else:
            n_fcnt = self.fcnt - 1
        n_fscl, n_fsda = self.fscl, self.fsda
        if self.fcnt == 0:
            n_fscl = ((self.fscl << 1) & 6) | self.cscl1
            n_fsda = ((self.fsda << 1) & 6) | self.csda1
        n_sscl = maj(self.fscl)
        n_ssda = maj(self.fsda)
        n_sta = 1 if ((not self.ssda) and self.dsda and self.sscl) else 0
        n_sto = 1 if (self.ssda and (not self.dsda) and self.sscl) else 0
        n_busy = 1 if ((self.sta_c or self.busy) and not self.sto_c) else 0
        if self.clk_en:
            n_cmd_stop = 1 if self.core_cmd == CSTOP else 0
        else:
            n_cmd_stop = self.cmd_stop
        n_albit = 1 if ((self.sda_chk and (not self.ssda) and self.sda_oen)
                        or (self.bit_st is not None and self.sto_c and not self.cmd_stop)) else 0
        bit_st, scl_oen, sda_oen, chk, cack = self.bit_st, self.scl_oen, self.sda_oen, self.sda_chk, 0
        if self.al_bit:
            bit_st, scl_oen, sda_oen, chk = None, 1, 1, 0
        elif self.clk_en:
            if bit_st is None:
                if self.core_cmd != NOP:
                    bit_st = (self.core_cmd, 0)
                chk = 0
            else:
                c, k = bit_st
                steps = BIT_STEPS[c]
                s_scl, s_sda, s_chk = steps[k]
                if s_scl != KEEP:
                    scl_oen = s_scl
                sda_oen = self.core_txd if s_sda == DIN else s_sda
                chk = s_chk
                if k == len(steps) - 1:
                    bit_st = None
                    cack = 1
                else:
                    bit_st = (c, k + 1)

        # ---- commit
        self.prer, self.ctr, self.txr, self.cr = prer, ctr, txr, ncr
        self.al, self.rxack, self.tip, self.irq, self.inta = n_al, n_rxack, n_tip, n_irq, n_inta
        self.sreg, self.sreg_x, self.dcnt = sreg, sreg_x, dcnt
        self.bst, self.core_cmd, self.core_txd = bst, ccmd, txd
        self.shift, self.ld, self.done, self.ack_out = shift, ld, done, ackout
        self.cnt, self.clk_en = n_cnt, n_clk_en
        self.slave_wait = n_sw
        self.cscl1, self.cscl0 = self.cscl0, scl
        self.csda1, self.csda0 = self.csda0, sda
        self.fcnt, self.fscl, self.fsda = n_fcnt, n_fscl, n_fsda
        self.dscl, self.dsda, self.sscl, self.ssda = self.sscl, self.ssda, n_sscl, n_ssda
        self.sta_c, self.sto_c, self.busy = n_sta, n_sto, n_busy
        self.cmd_stop, self.al_bit = n_cmd_stop, n_albit
        self.bit_st, self.scl_oen, self.sda_oen, self.sda_chk, self.core_ack = bit_st, scl_oen, sda_oen, chk, cack
        if rst:
            self.reset_master()
            self.cnt = n_cnt
            self.clk_en = 1

    def mismatch(self, i, raw):
        scl, sda = self.lines(i)
        for name, v in (("scl", scl), ("sda", sda), ("wb_ack_o", self.ack_o), ("wb_inta_o", self.inta)):
            if raw[name] != str(v):
                return name + " dut=" + raw[name] + " model=" + str(v)
        if self.dat_o is not None:
            val, xm = self.dat_o
            s = raw["wb_dat_o"]
            if xm == 0:
                if s != BIN8[val]:
                    return "wb_dat_o dut=" + s + " model=" + BIN8[val]
            else:
                for b in range(8):
                    if (xm >> b) & 1:
                        continue
                    if len(s) != 8 or s[7 - b] != str((val >> b) & 1):
                        return "wb_dat_o dut=" + s + " model=" + BIN8[val] + " xmask=" + BIN8[xm]
        return None


# ---------------------------------------------------------------------------
# Test environment
# ---------------------------------------------------------------------------

SPY = (4, 3, 6, 0, 4, 5, 1, 4, 2, 7)


def to_int(s):
    if s and all(c in "01" for c in s):
        return int(s, 2)
    return None


class Env:
    def setup(self, dut, check, variants, seed):
        self.dut = dut
        self.check = check
        self.variants = variants
        self.models = []
        self.rng = random.Random(seed)
        self.inp = dict(rst_n=0, wb_rst=0, adr=0, dat=0, we=0, stb=0, cyc=0,
                        stretch_en=0, ext_scl=0, ext_sda=0)
        self.ports = {
            "rst_n": dut.rst_n, "wb_rst": dut.wb_rst_i, "adr": dut.wb_adr_i,
            "dat": dut.wb_dat_i, "we": dut.wb_we_i, "stb": dut.wb_stb_i,
            "cyc": dut.wb_cyc_i, "stretch_en": dut.stretch_en,
            "ext_scl": dut.ext_scl_low, "ext_sda": dut.ext_sda_low,
        }
        self.written = {}
        self.raw = {}
        self.o = dict(scl=None, sda=None, ack=0, dat=None, inta=None)
        self.ncyc = 0
        self.hook = None
        self.spy = 0
        self.cur_rst = 0
        self.strict = True
        self.limit = 8000
        return self

    def drive(self):
        for k, h in self.ports.items():
            v = int(self.inp[k])
            if self.written.get(k) != v:
                h.value = v
                self.written[k] = v

    def sample(self):
        d = self.dut
        self.raw = {
            "scl": str(d.scl.value), "sda": str(d.sda.value),
            "wb_ack_o": str(d.wb_ack_o.value), "wb_inta_o": str(d.wb_inta_o.value),
            "wb_dat_o": str(d.wb_dat_o.value),
        }
        r = self.raw
        self.o = dict(scl=to_int(r["scl"]), sda=to_int(r["sda"]), ack=to_int(r["wb_ack_o"]),
                      dat=to_int(r["wb_dat_o"]), inta=to_int(r["wb_inta_o"]))

    def compare(self, i):
        keep = []
        first = None
        for m in self.models:
            err = m.mismatch(i, self.raw)
            if err is None:
                keep.append(m)
            elif first is None:
                first = err
        assert keep, "cycle " + str(self.ncyc) + ": mismatch with reference: " + str(first)
        self.models = keep

    async def cycle(self, n=1):
        for _ in range(n):
            if self.hook is not None:
                self.hook(self)
            i = dict(self.inp)
            self.drive()
            if self.check:
                if self.cur_rst and not i["rst_n"]:
                    for m in self.models:
                        m.async_reset()
                    await Timer(1, "ns")
                    self.sample()
                    self.compare(i)
                for m in self.models:
                    m.step(i)
            self.cur_rst = i["rst_n"]
            await FallingEdge(self.dut.clk)
            self.ncyc += 1
            self.sample()
            if self.check:
                self.compare(i)

    def next_spy(self):
        self.spy = (self.spy + 1) % len(SPY)
        return SPY[self.spy]

    async def settle(self):
        if self.inp["stb"] or self.inp["cyc"] or self.inp["we"] or self.o["ack"] != 0:
            self.inp.update(cyc=0, stb=0, we=0, adr=self.next_spy())
            await self.cycle()

    async def wait_ack(self):
        for _ in range(3):
            await self.cycle()
            if self.o["ack"] == 1:
                return
        assert False, "no wb_ack_o"

    async def wb_write(self, adr, dat):
        for _ in range(40):
            await self.settle()
            self.inp.update(cyc=1, stb=1, we=1, adr=adr, dat=dat)
            await self.wait_ack()
            if self.check and any(m.write_ambiguous(adr) for m in self.models):
                self.inp.update(cyc=0, stb=0, we=0)
                await self.cycle()
                continue
            await self.cycle()
            self.inp.update(cyc=0, stb=0, we=0, adr=self.next_spy())
            await self.cycle()
            return
        assert False, "write could not be issued"

    async def wb_read(self, adr):
        await self.settle()
        self.inp.update(cyc=1, stb=1, we=0, adr=adr)
        await self.wait_ack()
        v = self.o["dat"]
        self.inp.update(cyc=0, stb=0, adr=self.next_spy())
        return v

    async def wait_if(self):
        t0 = self.ncyc
        while self.ncyc - t0 < self.limit:
            v = await self.wb_read(4)
            if v is not None and (v & 1):
                return v
        assert not self.strict, "timeout waiting for IF"
        return 0

    async def wait_inta(self, val, limit=4000):
        for _ in range(limit):
            if self.o["inta"] == val:
                return
            await self.cycle()
        assert False, "timeout waiting for wb_inta_o"

    async def cmd(self, crv):
        await self.wb_write(4, crv)
        sr = await self.wait_if()
        await self.wb_write(4, 0x01)
        return sr

    async def setup_core(self, prer, ctr=0x80):
        await self.wb_write(0, prer & 0xFF)
        await self.wb_write(1, (prer >> 8) & 0xFF)
        await self.wb_write(2, ctr)

    async def i2c_write(self, addr7, data, stop=True, rw=0):
        acks = []
        await self.wb_write(3, ((addr7 << 1) | rw) & 0xFF)
        if data:
            sr = await self.cmd(0x90)
        else:
            sr = await self.cmd(0xD0 if stop else 0x90)
        acks.append((sr >> 7) & 1)
        for k, b in enumerate(data):
            await self.wb_write(3, b)
            last = k == len(data) - 1
            sr = await self.cmd(0x50 if (last and stop) else 0x10)
            acks.append((sr >> 7) & 1)
        return acks

    async def i2c_read(self, addr7, n, ptr=None, stop=True):
        if ptr is not None:
            await self.i2c_write(addr7, [ptr], stop=False)
        await self.wb_write(3, ((addr7 << 1) | 1) & 0xFF)
        await self.cmd(0x90)
        out = []
        for k in range(n):
            last = k == n - 1
            if last:
                crv = 0x68 if stop else 0x28
            else:
                crv = 0x20
            await self.cmd(crv)
            out.append(await self.wb_read(3))
        return out

    async def reset_all(self):
        self.inp.update(rst_n=0, cyc=0, stb=0, we=0, ext_scl=0, ext_sda=0)
        await self.cycle(2)
        self.inp["rst_n"] = 1
        await self.cycle(2)

    async def wb_reset(self, n=3):
        self.inp.update(wb_rst=1, cyc=0, stb=0, we=0)
        await self.cycle(n)
        self.inp["wb_rst"] = 0
        await self.cycle()

    async def check_regs(self, exp):
        for a in range(8):
            v = await self.wb_read(a)
            assert v == exp[a], "register " + str(a) + " read " + str(v) + " expected " + str(exp[a])


async def make_env(dut, check=True, variants=((24, True),), seed=1):
    env = Env().setup(dut, check, variants, seed)
    env.drive()
    cocotb.start_soon(Clock(dut.clk, CLK_NS, "ns").start())
    for _ in range(3):
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    if check:
        env.models = [Model().setup(h, ns) for h, ns in variants]
    env.sample()
    if check:
        env.compare(dict(env.inp))
    env.inp["rst_n"] = 1
    await env.cycle()
    return env


STRETCH_VARIANTS = tuple((h, ns) for h in (23, 24, 25) for ns in (True, False))
RESET_REGS = [0xFF, 0xFF, 0, 0, 0, 0, 0, 0]


def make_scl_holder(rng, prob=0.08, lo=2, hi=60):
    st = {"left": 0}

    def hook(env):
        if st["left"] > 0:
            st["left"] -= 1
            if st["left"] == 0:
                env.inp["ext_scl"] = 0
        elif env.o["scl"] == 0 and rng.random() < prob:
            env.inp["ext_scl"] = 1
            st["left"] = rng.randint(lo, hi)
    return hook


def make_noise(rng, p=0.02):
    st = {"scl": 0, "sda": 0}

    def hook(env):
        for k, key in (("scl", "ext_scl"), ("sda", "ext_sda")):
            if st[k] > 0:
                st[k] -= 1
                if st[k] == 0:
                    env.inp[key] = 0
            elif rng.random() < p:
                env.inp[key] = 1
                st[k] = rng.randint(1, 40)
    return hook


# ---------------------------------------------------------------------------
# Scenarios (used with and without the reference model)
# ---------------------------------------------------------------------------

async def scen_write_read(env, prer):
    await env.setup_core(prer)
    data = [env.rng.randrange(256) for _ in range(4)]
    await env.wb_write(3, TARGET << 1)
    await env.wb_write(4, 0x90)
    sr = await env.wb_read(4)
    assert sr is not None and (sr & 0x02), "TIP should be set during a transfer"
    sr = await env.wait_if()
    assert (sr & 0x80) == 0, "address not acknowledged"
    assert sr & 0x40, "BUSY should be set after START"
    await env.wb_write(4, 0x01)
    acks = []
    seq = [1] + data
    for k, b in enumerate(seq):
        await env.wb_write(3, b)
        sr = await env.cmd(0x50 if k == len(seq) - 1 else 0x10)
        acks.append((sr >> 7) & 1)
    assert acks == [0] * 5, "data bytes not acknowledged: " + str(acks)
    mem = [0] * 4
    for k, b in enumerate(data):
        mem[(1 + k) % 4] = b
    await env.cycle(60)
    sr = await env.wb_read(4)
    assert (sr & 0x40) == 0, "BUSY should clear after STOP"
    got = await env.i2c_read(TARGET, 5, ptr=0)
    assert got == mem + [mem[0]], "read back " + str(got) + " expected " + str(mem)
    got = await env.i2c_read(TARGET, 2)
    assert got == mem[0:2], "current-address read " + str(got)


async def scen_nack(env):
    await env.setup_core(2)
    for a in (0x51, 0x52, 0x54, 0x58, 0x40, 0x70, 0x10, 0x28):
        acks = await env.i2c_write(a, [])
        assert acks == [1], "address " + hex(a) + " must not be acknowledged"
    acks = await env.i2c_write(0x51, [0x00])
    assert acks == [1, 1]
    await env.wb_write(3, (0x52 << 1) | 1)
    sr = await env.cmd(0x90)
    assert sr & 0x80
    await env.cmd(0x40)
    acks = await env.i2c_write(TARGET, [2, 0x3C])
    assert acks == [0, 0, 0]
    got = await env.i2c_read(TARGET, 1, ptr=2)
    assert got == [0x3C]


async def scen_irq(env):
    await env.setup_core(2, 0xC0)
    await env.wb_write(3, TARGET << 1)
    await env.wb_write(4, 0x90)
    sr = await env.wb_read(4)
    assert (sr & 1) == 0
    assert env.o["inta"] == 0
    await env.wait_inta(1)
    sr = await env.wb_read(4)
    assert sr & 1
    await env.wb_write(4, 0x01)
    await env.cycle(3)
    assert env.o["inta"] == 0
    sr = await env.wb_read(4)
    assert (sr & 1) == 0
    # IEN off: IF sets but no interrupt
    await env.wb_write(2, 0x80)
    await env.wb_write(3, 0x02)
    await env.wb_write(4, 0x10)
    sr = await env.wait_if()
    await env.cycle(4)
    assert env.o["inta"] == 0
    await env.wb_write(2, 0xC0)
    await env.cycle(2)
    assert env.o["inta"] == 1
    # STOP together with IACK
    await env.wb_write(4, 0x41)
    await env.cycle(3)
    assert env.o["inta"] == 0
    await env.wait_inta(1)
    await env.wb_write(4, 0x01)
    await env.cycle(3)
    assert env.o["inta"] == 0


async def scen_al(env):
    await env.setup_core(2)
    acks = await env.i2c_write(TARGET, [], stop=False)
    assert acks == [0]
    env.inp["ext_sda"] = 1
    await env.cycle(5)
    await env.wb_write(3, 0xFF)
    await env.wb_write(4, 0x10)
    sr = await env.wait_if()
    assert (sr & 0x20) and (sr & 0x01), "arbitration loss expected, SR=" + hex(sr)
    env.inp["ext_sda"] = 0
    await env.cycle(60)
    await env.wb_write(4, 0x01)
    sr = await env.wb_read(4)
    assert sr == 0x20, "AL must stay set until STA, SR=" + str(sr)
    acks = await env.i2c_write(TARGET, [3, 0x5A])
    assert acks == [0, 0, 0]
    sr = await env.wb_read(4)
    assert (sr & 0x20) == 0
    got = await env.i2c_read(TARGET, 1, ptr=3)
    assert got == [0x5A]


async def scen_stretch(env, prer):
    env.inp["stretch_en"] = 1
    await env.setup_core(prer)
    data = [env.rng.randrange(256) for _ in range(4)]
    acks = await env.i2c_write(TARGET, [0] + data)
    assert acks == [0] * 6
    got = await env.i2c_read(TARGET, 5, ptr=1)
    assert got == data[1:] + [data[0], data[1]]
    got = await env.i2c_read(TARGET, 1)
    assert got == [data[1]]


async def random_ops(env, n, prers, noise):
    rng = env.rng
    env.strict = False
    env.limit = 2500
    for _ in range(n):
        if noise and rng.random() < 0.35:
            env.hook = make_noise(rng, 0.02)
        op = rng.randrange(6)
        if op == 0:
            addr = TARGET if rng.random() < 0.8 else rng.randrange(128)
            data = [rng.randrange(256) for _ in range(rng.randint(0, 3))]
            await env.i2c_write(addr, data, stop=rng.random() < 0.8)
        elif op == 1:
            ptr = rng.randrange(4) if rng.random() < 0.7 else None
            await env.i2c_read(TARGET, rng.randint(1, 3), ptr=ptr, stop=rng.random() < 0.8)
        elif op == 2:
            await env.wb_write(3, rng.randrange(256))
            await env.cmd(rng.randrange(256) | rng.choice([0x10, 0x20, 0x40]))
        elif op == 3:
            await env.cmd(0x40)
        elif op == 4:
            await env.setup_core(rng.choice(prers), rng.choice([0x80, 0xC0]))
        else:
            await env.cycle(rng.randint(1, 50))
        env.hook = None
        env.inp["ext_scl"] = 0
        env.inp["ext_sda"] = 0
        await env.cycle(rng.randint(1, 20))
    env.strict = True
    env.limit = 8000


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

@cocotb.test()
async def test_registers(dut):
    env = await make_env(dut, seed=1)
    await env.check_regs(RESET_REGS)
    await env.wb_write(0, 0x34)
    await env.wb_write(1, 0x12)
    await env.wb_write(2, 0x3F)
    await env.wb_write(3, 0xA5)
    exp = [0x34, 0x12, 0x3F, 0x00, 0x00, 0xA5, 0x00, 0x00]
    await env.check_regs(exp)
    for a in (5, 6, 7):
        await env.wb_write(a, 0x5A)
    await env.check_regs(exp)
    await env.wb_write(4, 0x08)  # EN = 0: lost
    assert await env.wb_read(6) == 0x00
    await env.wb_write(2, 0x80)
    await env.wb_write(4, 0x0E)
    assert await env.wb_read(6) == 0x08
    await env.wb_write(4, 0x80)
    assert await env.wb_read(6) == 0x80
    assert await env.wb_read(4) == 0x00
    await env.wb_write(4, 0x09)
    assert await env.wb_read(6) == 0x08
    await env.wb_write(4, 0x00)
    assert await env.wb_read(6) == 0x00
    await env.wb_write(2, 0xFF)
    assert await env.wb_read(2) == 0xFF
    assert env.o["inta"] == 0
    await env.wb_write(2, 0x41)
    assert await env.wb_read(2) == 0x41
    # strobe held high: acknowledge alternates
    env.inp.update(cyc=1, stb=1, we=0, adr=2)
    await env.cycle(7)
    env.inp.update(cyc=1, stb=0)
    await env.cycle(2)
    env.inp.update(cyc=0, stb=1)
    await env.cycle(2)
    env.inp.update(cyc=0, stb=0)
    await env.cycle(2)
    env.inp.update(cyc=1, stb=1, we=1, adr=0, dat=0x77)
    await env.cycle(5)
    env.inp.update(cyc=0, stb=0, we=0)
    await env.cycle()
    assert await env.wb_read(0) == 0x77
    # address sweep without strobes
    for a in range(8):
        env.inp["adr"] = a
        await env.cycle()
    await env.wb_reset(3)
    await env.check_regs(RESET_REGS)
    await env.wb_write(0, 0x11)
    await env.wb_write(1, 0x22)
    await env.wb_write(2, 0x33)
    await env.wb_write(3, 0x44)
    await env.reset_all()
    await env.check_regs(RESET_REGS)


@cocotb.test()
async def test_write_read_model(dut):
    env = await make_env(dut, seed=2)
    await scen_write_read(env, 2)


@cocotb.test()
async def test_write_read_plain(dut):
    env = await make_env(dut, check=False, seed=3)
    await scen_write_read(env, 4)


@cocotb.test()
async def test_prescale_model(dut):
    env = await make_env(dut, seed=4)
    for prer, ptr, val in ((3, 1, 0xC5), (5, 3, 0x3A), (9, 2, 0x96)):
        await env.setup_core(prer)
        acks = await env.i2c_write(TARGET, [ptr, val])
        assert acks == [0, 0, 0]
        got = await env.i2c_read(TARGET, 1, ptr=ptr)
        assert got == [val]


@cocotb.test()
async def test_nack_model(dut):
    env = await make_env(dut, seed=5)
    await scen_nack(env)


@cocotb.test()
async def test_nack_plain(dut):
    env = await make_env(dut, check=False, seed=6)
    await scen_nack(env)


@cocotb.test()
async def test_combined_model(dut):
    env = await make_env(dut, seed=7)
    await env.setup_core(2)
    acks = await env.i2c_write(TARGET, [2, 0x81, 0x7E], stop=False)
    assert acks == [0, 0, 0, 0]
    await env.cmd(0x40)
    await env.i2c_write(TARGET, [2], stop=False)
    await env.wb_write(3, (TARGET << 1) | 1)
    await env.cmd(0x90)
    await env.cmd(0x20)
    a = await env.wb_read(3)
    await env.cmd(0x28)
    b = await env.wb_read(3)
    await env.cmd(0x40)
    assert [a, b] == [0x81, 0x7E]
    acks = await env.i2c_write(TARGET, [])
    assert acks == [0]
    await env.wb_write(3, 0xC3)
    sr = await env.cmd(0x10)
    assert sr & 0x80
    await env.cmd(0x40)
    await env.cmd(0x28)
    assert await env.wb_read(3) == 0xFF
    await env.cmd(0x40)
    await env.cmd(0xA0)
    assert await env.wb_read(3) == 0xFF
    await env.cmd(0x40)
    got = await env.i2c_read(TARGET, 2, ptr=2)
    assert got == [0x81, 0x7E]


@cocotb.test()
async def test_irq_model(dut):
    env = await make_env(dut, seed=8)
    await scen_irq(env)


@cocotb.test()
async def test_irq_plain(dut):
    env = await make_env(dut, check=False, seed=9)
    await scen_irq(env)


@cocotb.test()
async def test_al_model(dut):
    env = await make_env(dut, seed=10)
    await scen_al(env)
    # a STOP on the bus that this master did not command
    await env.setup_core(9)
    env.inp["ext_sda"] = 1
    await env.cycle(40)
    st = {"ph": 0, "n": 0}

    def hook(e):
        if st["ph"] == 0 and e.o["scl"] == 0:
            st["ph"] = 1
        elif st["ph"] == 1 and e.o["scl"] == 1:
            st["n"] += 1
            if st["n"] >= 3:
                e.inp["ext_sda"] = 0
                st["ph"] = 2
    env.hook = hook
    env.strict = False
    env.limit = 3000
    await env.cmd(0x20)
    env.hook = None
    env.inp["ext_sda"] = 0
    await env.cmd(0x40)
    await env.reset_all()


@cocotb.test()
async def test_al_plain(dut):
    env = await make_env(dut, check=False, seed=11)
    await scen_al(env)


@cocotb.test()
async def test_ext_scl_hold_model(dut):
    env = await make_env(dut, seed=12)
    for prer in (3, 4):
        await env.setup_core(prer)
        env.hook = make_scl_holder(env.rng)
        data = [env.rng.randrange(256) for _ in range(4)]
        acks = await env.i2c_write(TARGET, [0] + data)
        assert acks == [0] * 6
        got = await env.i2c_read(TARGET, 4, ptr=0)
        assert got == data
        env.hook = None
        env.inp["ext_scl"] = 0
        await env.cycle(5)


@cocotb.test()
async def test_target_stretch_model(dut):
    env = await make_env(dut, variants=STRETCH_VARIANTS, seed=13)
    await scen_stretch(env, 3)
    await env.cycle(40)
    await scen_stretch(env, 5)


@cocotb.test()
async def test_target_stretch_plain(dut):
    env = await make_env(dut, check=False, seed=14)
    await scen_stretch(env, 4)


@cocotb.test()
async def test_wb_rst_model(dut):
    env = await make_env(dut, seed=15)
    await env.setup_core(2)
    acks = await env.i2c_write(TARGET, [0, 11, 22, 33, 44])
    assert acks == [0] * 6
    await env.cycle(20)
    await env.wb_reset(3)
    await env.check_regs(RESET_REGS)
    await env.setup_core(2)
    got = await env.i2c_read(TARGET, 4, ptr=0)
    assert got == [11, 22, 33, 44], "wb_rst_i must not affect the target"
    # reset in the middle of a transfer
    await env.wb_write(3, TARGET << 1)
    await env.wb_write(4, 0x90)
    await env.cycle(env.rng.randint(20, 400))
    await env.wb_reset(3)
    await env.cycle(30)
    env.strict = False
    env.limit = 3000
    await env.setup_core(2)
    await env.cmd(0x40)
    await env.cmd(0x40)
    env.strict = True
    env.limit = 8000
    await env.reset_all()
    await env.setup_core(2)
    got = await env.i2c_read(TARGET, 4, ptr=0)
    assert got == [0, 0, 0, 0], "rst_n must clear the target registers"


@cocotb.test()
async def test_async_reset_model(dut):
    env = await make_env(dut, seed=16)
    await env.setup_core(3, 0xC0)
    acks = await env.i2c_write(TARGET, [1, 0xAB])
    assert acks == [0, 0, 0]
    await env.wb_write(3, TARGET << 1)
    await env.wb_write(4, 0x90)
    await env.wait_inta(1)
    await env.wb_write(3, 0x55)
    await env.wb_write(4, 0x10)
    await env.cycle(env.rng.randint(10, 150))
    assert env.o["inta"] == 1
    env.inp["rst_n"] = 0
    await env.cycle()
    assert env.o["inta"] == 0 and env.o["scl"] == 1 and env.o["sda"] == 1
    await env.cycle()
    env.inp["rst_n"] = 1
    await env.cycle(3)
    await env.check_regs(RESET_REGS)
    await env.setup_core(3)
    got = await env.i2c_read(TARGET, 2, ptr=1)
    assert got == [0, 0]


@cocotb.test()
async def test_low_prescale_model(dut):
    env = await make_env(dut, seed=17)
    env.strict = False
    env.limit = 2000
    for prer in (1, 0):
        await env.setup_core(prer)
        await env.wb_write(3, TARGET << 1)
        await env.cmd(0x90)
        await env.cmd(0x40)
        await env.cycle(20)
        await env.reset_all()


@cocotb.test()
async def test_prer_high_model(dut):
    env = await make_env(dut, seed=18)
    await env.setup_core(0x0102)
    await env.wb_write(3, TARGET << 1)
    await env.wb_write(4, 0x90)
    await env.cycle(4500)
    await env.reset_all()


@cocotb.test()
async def test_enable_toggle_model(dut):
    env = await make_env(dut, seed=19)
    rng = env.rng
    await env.setup_core(3)
    acks = await env.i2c_write(TARGET, [], stop=False)
    assert acks == [0]
    env.strict = False
    env.limit = 3000
    for _ in range(4):
        await env.wb_write(3, rng.randrange(256))
        await env.wb_write(4, rng.choice([0x10, 0x20, 0x28]))
        await env.cycle(rng.randint(5, 200))
        await env.wb_write(2, 0x00)
        await env.cycle(rng.randint(1, 40))
        await env.wb_write(2, 0x80)
        await env.wait_if()
        await env.wb_write(4, 0x01)
    await env.cmd(0x40)
    await env.reset_all()


@cocotb.test()
async def test_random_model(dut):
    env = await make_env(dut, seed=20)
    await env.setup_core(env.rng.choice([2, 3, 4]), env.rng.choice([0x80, 0xC0]))
    await random_ops(env, 22, (2, 3, 4, 5), True)


@cocotb.test()
async def test_random_stretch_model(dut):
    env = await make_env(dut, variants=STRETCH_VARIANTS, seed=21)
    env.inp["stretch_en"] = 1
    await env.setup_core(env.rng.choice([3, 4]), 0xC0)
    await random_ops(env, 14, (3, 4, 5), False)
