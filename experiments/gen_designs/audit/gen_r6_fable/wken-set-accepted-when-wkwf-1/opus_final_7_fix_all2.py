import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 40
K1 = 0x3C96
K2 = 0xB14D

A_CTRL = 0x00
A_STAT = 0x04
A_KEY = 0x08
A_TDIV = 0x0C
A_PRESC = 0x10
A_TIME = 0x14
A_DATE = 0x18
A_SUBSEC = 0x1C
A_TRIM = 0x20
A_TRIMS = 0x24
A_ALMT = 0x28
A_ALMS = 0x2C
A_WKUP = 0x30
A_WKCNT = 0x34
A_ADJ = 0x38
A_LIVE = 0x3C
ALL_ADDRS = [i * 4 for i in range(16)]
PROTECTED = [A_CTRL, A_TDIV, A_PRESC, A_TIME, A_DATE, A_TRIM, A_ALMT, A_ALMS, A_WKUP, A_ADJ]


def bcd(n):
    return ((n // 10) << 4) | (n % 10)


def mk_time(h, mi, s):
    return ((h & 0x3F) << 14) | ((mi & 0x7F) << 7) | (s & 0x7F)


def mk_date(wd, y, mo, d):
    return ((wd & 7) << 19) | ((y & 0xFF) << 11) | ((mo & 0x1F) << 6) | (d & 0x3F)


def inc_digit7(v):
    u = v & 0xF
    t = (v >> 4) & 7
    if u == 9:
        u = 0
        t = (t + 1) & 7
    else:
        u = (u + 1) & 0xF
    return (t << 4) | u


def day_step(d):
    day = d & 0x3F
    mon = (d >> 6) & 0x1F
    yr = (d >> 11) & 0xFF
    wd = (d >> 19) & 7
    wd = 1 if wd == 7 else (wd + 1) & 7
    yu = yr & 0xF
    yt = (yr >> 4) & 0xF
    leap = ((yu & 1) == 0) and (((yu >> 1) & 1) == (yt & 1))
    if mon in (0x04, 0x06, 0x09, 0x11):
        last = 0x30
    elif mon == 0x02:
        last = 0x29 if leap else 0x28
    else:
        last = 0x31
    if day == last:
        day = 0x01
        if mon == 0x12:
            mon = 0x01
            if yr == 0x99:
                yr = 0
            elif yu == 9:
                yr = ((yt + 1) & 0xF) << 4
            else:
                yr = (yt << 4) | ((yu + 1) & 0xF)
        else:
            mou = mon & 0xF
            mot = (mon >> 4) & 1
            if mou == 9:
                mou = 0
                mot ^= 1
            else:
                mou = (mou + 1) & 0xF
            mon = (mot << 4) | mou
    else:
        du = day & 0xF
        dt = (day >> 4) & 3
        if du == 9:
            du = 0
            dt = (dt + 1) & 3
        else:
            du = (du + 1) & 0xF
        day = (dt << 4) | du
    return (wd << 19) | (yr << 11) | (mon << 6) | day


def hour_up(t, d):
    hr = (t >> 14) & 0x3F
    if hr == 0x23:
        hr = 0
        d = day_step(d)
    else:
        hu = hr & 0xF
        ht = (hr >> 4) & 3
        if hu == 9:
            hu = 0
            ht = (ht + 1) & 3
        else:
            hu = (hu + 1) & 0xF
        hr = (ht << 4) | hu
    return (t & 0x3FFF) | (hr << 14), d


def hour_down(t):
    hr = (t >> 14) & 0x3F
    if hr == 0:
        return t
    hu = hr & 0xF
    ht = (hr >> 4) & 3
    if hu == 0:
        hu = 9
        ht = (ht - 1) & 3
    else:
        hu -= 1
    return (t & 0x3FFF) | (((ht << 4) | hu) << 14)


def sec_step(t, d):
    sec = t & 0x7F
    mn = (t >> 7) & 0x7F
    if sec != 0x59:
        return (t & 0xFFF80) | inc_digit7(sec), d
    if mn != 0x59:
        return (t & 0xFC000) | (inc_digit7(mn) << 7), d
    return hour_up(t & 0xFC000, d)


class Model:
    def reset(self):
        self.tickdiv = 3
        self.tdc = 0
        self.ap = 7
        self.sp = 15
        self.apc = 7
        self.ss = 15
        self.init = 0
        self.byp = 0
        self.alme = 0
        self.wken = 0
        self.almie = 0
        self.wkie = 0
        self.almf = 0
        self.wkf = 0
        self.syncf = 0
        self.initf = 0
        self.trimpf = 0
        self.adjpf = 0
        self.hincp = 0
        self.hdecp = 0
        self.almwf = 0
        self.wkwf = 0
        self.tlk = 0
        self.dlk = 0
        self.kstate = 0
        self.icnt = 0
        self.acnt = 0
        self.wcnt = 0
        self.tcnt = 0
        self.trim = 0
        self.act = 0
        self.calcnt = 0
        self.time = 0
        self.date = 0x300041
        self.sh_ss = 15
        self.sh_time = 0
        self.sh_date = 0x300041
        self.cph = 0
        self.almt = 0
        self.alms = 0
        self.wkup = 0
        self.wkd = 0
        self.wkc = 0
        self.adj = 0
        self.apre_o = 0
        self.spre_o = 0
        self.alarm_o = 0

    def ctrl(self):
        return (self.init | (self.byp << 1) | (self.alme << 2) | (self.wken << 3)
                | (self.almie << 4) | (self.wkie << 5))

    def stat(self):
        return (self.almf | (self.wkf << 1) | (self.syncf << 2) | (self.initf << 3)
                | (self.trimpf << 4) | (self.adjpf << 5) | (self.hincp << 6) | (self.hdecp << 7)
                | (self.almwf << 8) | (self.wkwf << 9) | (self.tlk << 10) | (self.dlk << 11)
                | ((1 if self.kstate == 2 else 0) << 12) | ((1 if self.kstate == 1 else 0) << 13))

    def irq(self):
        return (self.almf & self.almie) | (self.wkf & self.wkie)

    def read(self, addr):
        idx = (addr >> 2) & 0x3FF
        if idx == 0:
            return self.ctrl()
        if idx == 1:
            return self.stat()
        if idx == 2:
            return 0
        if idx == 3:
            return self.tickdiv
        if idx == 4:
            return self.ap | (self.sp << 8)
        if idx == 5:
            return self.time if self.byp else self.sh_time
        if idx == 6:
            return self.date if self.byp else self.sh_date
        if idx == 7:
            return self.ss if self.byp else self.sh_ss
        if idx == 8:
            return self.trim
        if idx == 9:
            return self.act | (self.calcnt << 16)
        if idx == 10:
            return self.almt
        if idx == 11:
            return self.alms
        if idx == 12:
            return self.wkup
        if idx == 13:
            return self.wkc | (self.wkd << 20)
        if idx == 14:
            return self.adj
        if idx == 15:
            return self.ss | (self.apc << 16) | (self.cph << 23) | (self.tdc << 24)
        return 0

    def step(self, psel, pen, pwr, addr, pw):
        idx = (addr >> 2) & 0x3FF
        wr = psel == 1 and pen == 1 and pwr == 1
        rd = psel == 1 and pen == 1 and pwr == 0
        unlk = self.kstate == 2
        initf = self.initf

        def w(i):
            return wr and idx == i

        r_ss = rd and idx == 7
        r_tm = rd and idx == 5
        r_dt = rd and idx == 6
        acc_ctrl = w(0) and unlk
        acc_stat = w(1)
        acc_key = w(2)
        acc_tdiv = w(3) and unlk and initf == 1
        acc_presc = w(4) and unlk and initf == 1
        acc_time = w(5) and unlk and initf == 1
        acc_date = w(6) and unlk and initf == 1
        acc_trim = w(8) and unlk
        alm_ok = unlk and (initf == 1 or (self.alme == 0 and self.almwf == 1))
        acc_almt = w(10) and alm_ok
        acc_alms = w(11) and alm_ok
        acc_wkup = w(12) and unlk and self.wken == 0 and self.wkwf == 1
        acc_adj = w(14) and unlk and initf == 0 and self.adjpf == 0

        tick = self.tdc == self.tickdiv
        restart = acc_tdiv or (acc_ctrl and (pw & 1) == 0 and self.init == 1 and initf == 1)
        n_tdc = 0 if (tick or restart) else (self.tdc + 1) & 0xFF

        act = self.act
        wsel = act & 3
        plus = (act >> 2) & 1
        msk = (act >> 3) & 0x1FF
        npulse = 0
        if tick and initf == 0:
            mm = msk
            if wsel == 1:
                mm &= 0x1FE
            elif wsel >= 2:
                mm &= 0x1FC
            masked = False
            for k in range(9):
                if (mm >> k) & 1:
                    nb = 12 - k
                    if (self.calcnt & ((1 << nb) - 1)) == (1 << (11 - k)):
                        masked = True
            insert = plus == 1 and self.ap >= 3 and (self.calcnt & 7) == 0
            npulse = 1 - (1 if masked else 0) + (1 if insert else 0)
        clen = 4096 if wsel == 0 else (2048 if wsel == 1 else 1024)
        n_calcnt = (self.calcnt + 1) % clen if tick else self.calcnt

        apc = self.apc
        apre = False
        for i in range(npulse):
            if apc == 0:
                apre = True
                apc = self.ap
            else:
                apc -= 1
        ss = self.ss
        spre = False
        tm = self.time
        dt = self.date
        shift = apre and self.adjpf == 1
        if apre:
            if ss == 0:
                rr = self.sp
                spre = True
            else:
                rr = ss - 1
            if shift:
                rr = (rr + ((self.adj >> 1) & 0x7FFF)) & 0xFFFF
            ss = rr
        if spre:
            tm, dt = sec_step(tm, dt)
        if shift and (self.adj & 1):
            tm, dt = sec_step(tm, dt)
        if spre:
            if self.hincp == 1 and self.hdecp == 0:
                tm, dt = hour_up(tm, dt)
            elif self.hincp == 0 and self.hdecp == 1:
                tm = hour_down(tm)
        if acc_time:
            tm = pw & 0xFFFFF
        if acc_date:
            dt = pw & 0x3FFFFF

        n_initf = initf
        icnt = self.icnt
        if self.init != initf:
            if tick:
                icnt += 1
                if icnt >= (2 if self.init == 1 else 4):
                    n_initf = 1 - initf
                    icnt = 0
        else:
            icnt = 0
        if initf == 1 and n_initf == 0:
            apc = self.ap
            ss = self.sp

        n_init, n_byp, n_alme = self.init, self.byp, self.alme
        n_wken, n_almie, n_wkie = self.wken, self.almie, self.wkie
        if acc_ctrl:
            n_init = pw & 1
            n_byp = (pw >> 1) & 1
            n_alme = (pw >> 2) & 1
            n_wken = ((pw >> 3) & 1) & (self.wken | self.wkwf)
            n_almie = (pw >> 4) & 1
            n_wkie = (pw >> 5) & 1
        hset = 1 if (acc_ctrl and initf == 0 and ((pw >> 8) & 1)) else 0
        dset = 1 if (acc_ctrl and initf == 0 and ((pw >> 9) & 1)) else 0
        if initf == 1:
            n_hincp = 0
            n_hdecp = 0
        else:
            n_hincp = 0 if spre else self.hincp
            n_hdecp = 0 if spre else self.hdecp
        n_hincp |= hset
        n_hdecp |= dset

        n_trim = (pw & 0xFFF) if acc_trim else self.trim
        n_act = self.act
        n_trimpf = self.trimpf
        tcnt = self.tcnt
        if initf == 1:
            n_act = n_trim
            n_trimpf = 0
            tcnt = 0
        else:
            if self.trimpf == 1:
                if apre:
                    tcnt += 1
                    if tcnt >= 3:
                        n_act = n_trim
                        n_trimpf = 0
                        tcnt = 0
            elif acc_trim:
                n_trimpf = 1
                tcnt = 0

        copy = tick and initf == 0 and self.cph == 1
        if initf == 1:
            n_cph = 0
        elif tick:
            n_cph = self.cph ^ 1
        else:
            n_cph = self.cph
        n_sh_ss, n_sh_time, n_sh_date = self.sh_ss, self.sh_time, self.sh_date
        if copy:
            n_sh_ss = self.ss
            if not (self.tlk == 1 or r_ss):
                n_sh_time = self.time
            if not (self.dlk == 1 or r_ss or r_tm):
                n_sh_date = self.date
        n_tlk, n_dlk = self.tlk, self.dlk
        if r_ss:
            n_tlk = 1
            n_dlk = 1
        elif r_tm:
            n_dlk = 1
        elif r_dt:
            n_tlk = 0
            n_dlk = 0

        if initf == 1 or self.byp == 1 or self.adjpf == 1:
            n_syncf = 0
        elif copy:
            n_syncf = 1
        elif acc_stat and (pw & 4):
            n_syncf = 0
        else:
            n_syncf = self.syncf

        n_almwf = self.almwf
        acnt = self.acnt
        if self.alme == 1 or initf == 1:
            n_almwf = 0
            acnt = 0
        elif self.almwf == 0:
            if tick:
                acnt += 1
                if acnt >= 2:
                    n_almwf = 1
                    acnt = 0

        almt = self.almt
        ssm = (self.alms >> 16) & 0xF
        sample = self.alme == 1 and ((ssm != 0 and self.apre_o == 1) or (ssm == 0 and self.spre_o == 1))
        match = False
        if sample:
            t = self.time
            d = self.date
            ok = ((almt >> 27) & 1) == 1 or (t & 0x7F) == (almt & 0x7F)
            ok = ok and (((almt >> 28) & 1) == 1 or ((t >> 7) & 0x7F) == ((almt >> 7) & 0x7F))
            ok = ok and (((almt >> 29) & 1) == 1 or ((t >> 14) & 0x3F) == ((almt >> 14) & 0x3F))
            aday = (almt >> 20) & 0x3F
            wds = (almt >> 26) & 1
            dok = (((almt >> 30) & 1) == 1 or (wds == 0 and (d & 0x3F) == aday)
                   or (wds == 1 and ((d >> 19) & 7) == (aday & 7)))
            ok = ok and dok
            if ssm != 0:
                mask = 0x7FFF if ssm == 15 else (1 << ssm) - 1
                ok = ok and (self.ss & mask) == (self.alms & mask)
            match = ok
        n_alarm_o = 1 if match else 0
        if match:
            n_almf = 1
        elif acc_stat and (pw & 1):
            n_almf = 0
        else:
            n_almf = self.almf

        wks = (self.wkup >> 16) & 7
        rl = self.wkup & 0xFFFF
        load = rl + (65536 if wks in (5, 7) else 0)
        expire = False
        if self.wken == 0:
            n_wkd = 0
            n_wkc = load
        else:
            n_wkd = self.wkd
            n_wkc = self.wkc
            if wks < 4:
                mask = (1 << (wks + 1)) - 1
                ev = tick and (self.wkd & mask) == mask
            else:
                ev = self.spre_o == 1
            if tick:
                n_wkd = (self.wkd + 1) & 0xF
            if ev:
                if self.wkc == 0:
                    expire = True
                    n_wkc = load
                else:
                    n_wkc = self.wkc - 1
        if expire:
            n_wkf = 1
        elif acc_stat and (pw & 2):
            n_wkf = 0
        else:
            n_wkf = self.wkf

        n_wkwf = self.wkwf
        wcnt = self.wcnt
        if self.wkwf == self.wken:
            if tick:
                wcnt += 1
                if wcnt >= 2:
                    n_wkwf = 1 - self.wken
                    wcnt = 0
        else:
            wcnt = 0

        ks = self.kstate
        if acc_key:
            v = pw & 0xFFFF
            if ks == 0:
                ks = 1 if v == K1 else 0
            elif ks == 1:
                ks = 1 if v == K1 else (2 if v == K2 else 0)
            else:
                ks = 2 if (v == K1 or v == K2) else 0

        n_adj = (pw & 0xFFFF) if acc_adj else self.adj
        if initf == 1:
            n_adjpf = 0
        elif acc_adj:
            n_adjpf = 1
        elif shift:
            n_adjpf = 0
        else:
            n_adjpf = self.adjpf

        if acc_tdiv:
            self.tickdiv = pw & 0xFF
        if acc_presc:
            self.ap = pw & 0x7F
            self.sp = (pw >> 8) & 0x7FFF
        if acc_almt:
            self.almt = pw & 0x7FFFFFFF
        if acc_alms:
            self.alms = (pw & 0x7FFF) | (pw & 0xF0000)
        if acc_wkup:
            self.wkup = pw & 0x7FFFF

        self.tdc = n_tdc
        self.calcnt = n_calcnt
        self.apc = apc
        self.ss = ss
        self.time = tm
        self.date = dt
        self.initf = n_initf
        self.icnt = icnt
        self.init, self.byp, self.alme = n_init, n_byp, n_alme
        self.wken, self.almie, self.wkie = n_wken, n_almie, n_wkie
        self.hincp, self.hdecp = n_hincp, n_hdecp
        self.trim, self.act, self.trimpf, self.tcnt = n_trim, n_act, n_trimpf, tcnt
        self.cph = n_cph
        self.sh_ss, self.sh_time, self.sh_date = n_sh_ss, n_sh_time, n_sh_date
        self.tlk, self.dlk = n_tlk, n_dlk
        self.syncf = n_syncf
        self.almwf, self.acnt = n_almwf, acnt
        self.alarm_o = n_alarm_o
        self.almf = n_almf
        self.wkd, self.wkc, self.wkf = n_wkd, n_wkc, n_wkf
        self.wkwf, self.wcnt = n_wkwf, wcnt
        self.kstate = ks
        self.adj, self.adjpf = n_adj, n_adjpf
        self.apre_o = 1 if apre else 0
        self.spre_o = 1 if spre else 0


def noisy(rng, a):
    if rng.random() < 0.2:
        return a | (rng.getrandbits(20) << 12) | rng.randrange(4)
    return a


class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.ncyc = 0
        self.rot = 0
        self.cur_addr = 0
        return self

    def chk_prdata(self, addr, tag):
        got = int(self.dut.PRDATA.value)
        exp = self.m.read(addr)
        assert got == exp, ("PRDATA mismatch (" + tag + ") cycle " + str(self.ncyc) + " addr "
                            + hex(addr) + ": got " + hex(got) + " exp " + hex(exp))

    def chk_out(self, tag):
        d = self.dut
        m = self.m
        pairs = [("IRQ", d.IRQ, m.irq()), ("apre_o", d.apre_o, m.apre_o),
                 ("spre_o", d.spre_o, m.spre_o), ("alarm_o", d.alarm_o, m.alarm_o),
                 ("wkup_o", d.wkup_o, m.wkf), ("PREADY", d.PREADY, 1)]
        for name, h, e in pairs:
            got = int(h.value)
            assert got == e, (name + " mismatch (" + tag + ") cycle " + str(self.ncyc)
                              + ": got " + str(got) + " exp " + str(e))

    async def scan(self):
        for i in range(16):
            a = noisy(self.rng, i * 4)
            self.dut.PADDR.value = a
            await Timer(1, "ns")
            self.chk_prdata(a, "scan")
        a = (self.rng.randrange(16, 1024) << 2) | (self.rng.getrandbits(20) << 12)
        self.dut.PADDR.value = a
        await Timer(1, "ns")
        self.chk_prdata(a, "scan-unmapped")

    def next_idle_addr(self):
        self.rot += 1
        if self.rot % 17 == 0:
            return self.rng.randrange(16, 1024) << 2
        return noisy(self.rng, (self.rot % 16) * 4)

    async def cycle(self, psel=0, pen=0, pwr=0, addr=None, data=0, scan=False, fast=False):
        d = self.dut
        if scan:
            await self.scan()
        if addr is None:
            addr = self.next_idle_addr()
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = data
        self.cur_addr = addr
        if not fast:
            await Timer(1, "ns")
            self.chk_prdata(addr, "pre-edge")
        await RisingEdge(d.PCLK)
        self.m.step(psel, pen, pwr, addr, data)
        await ReadOnly()
        self.chk_out("post-edge")
        self.chk_prdata(addr, "post-edge")
        await FallingEdge(d.PCLK)
        self.ncyc += 1

    async def idle(self, n, scan_every=0, fast=False):
        for i in range(n):
            sc = scan_every > 0 and (self.ncyc % scan_every) == 0
            await self.cycle(scan=sc, fast=fast)

    async def write(self, a, data):
        a = noisy(self.rng, a)
        await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)

    async def read(self, a):
        a = noisy(self.rng, a)
        await self.cycle(1, 0, 0, a, self.rng.getrandbits(32))
        await self.cycle(1, 1, 0, a, self.rng.getrandbits(32))

    async def unlock(self):
        await self.write(A_KEY, K1)
        await self.write(A_KEY, K2)

    async def wait_until(self, pred, maxc, what):
        n = 0
        while not pred(self.m):
            assert n < maxc, "timeout waiting for " + what
            await self.cycle()
            n += 1

    def ctrlval(self, init=None, byp=None, alme=None, wken=None, almie=None, wkie=None,
                hinc=0, hdec=0):
        m = self.m

        def v(x, dflt):
            return dflt if x is None else x
        return (v(init, m.init) | (v(byp, m.byp) << 1) | (v(alme, m.alme) << 2)
                | (v(wken, m.wken) << 3) | (v(almie, m.almie) << 4) | (v(wkie, m.wkie) << 5)
                | (hinc << 8) | (hdec << 9))

    async def enter_init(self, byp=None):
        await self.write(A_CTRL, self.ctrlval(init=1, byp=byp))
        await self.wait_until(lambda m: m.initf == 1, 4 * (self.m.tickdiv + 1) + 20, "INITF=1")

    async def exit_init(self, byp=None):
        await self.write(A_CTRL, self.ctrlval(init=0, byp=byp))
        await self.wait_until(lambda m: m.initf == 0, 6 * (self.m.tickdiv + 1) + 20, "INITF=0")

    async def configure(self, tickdiv, ap, sp, time=None, date=None, byp=None, trim=None):
        await self.unlock()
        await self.enter_init(byp)
        await self.write(A_TDIV, tickdiv)
        await self.write(A_PRESC, (ap & 0x7F) | ((sp & 0x7FFF) << 8))
        if time is not None:
            await self.write(A_TIME, time)
        if date is not None:
            await self.write(A_DATE, date)
        if trim is not None:
            await self.write(A_TRIM, trim)
        await self.exit_init()

    async def async_reset(self, hold):
        d = self.dut
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.chk_out("async-reset")
        self.chk_prdata(self.cur_addr, "async-reset")
        await self.scan()
        d.PADDR.value = self.cur_addr  # AUDIT FIX: scan() leaves PADDR at its last scanned address; restore the address the in-reset checks use
        for i in range(hold):
            await RisingEdge(d.PCLK)
            await ReadOnly()
            self.chk_out("in-reset")
            self.chk_prdata(self.cur_addr, "in-reset")
            await FallingEdge(d.PCLK)
        await self.scan()
        await FallingEdge(d.PCLK)  # AUDIT FIX: release reset at a falling edge so the next scan does not span a counted edge
        d.PRESETn.value = 1


async def setup_tb(dut, seed):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.PRESETn.value = 0
    tb = TB()
    tb.setup(dut, seed)
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    await Timer(1, "ns")
    tb.chk_out("reset")
    await tb.scan()
    await FallingEdge(dut.PCLK)  # AUDIT FIX: release reset at a falling edge so the next scan does not span a counted edge
    dut.PRESETn.value = 1
    return tb


MLAST = {0x01: 0x31, 0x02: 0x28, 0x03: 0x31, 0x04: 0x30, 0x05: 0x31, 0x06: 0x30,
         0x07: 0x31, 0x08: 0x31, 0x09: 0x30, 0x10: 0x31, 0x11: 0x30, 0x12: 0x31}


def rand_time(rng):
    c = rng.random()
    if c < 0.5:
        return mk_time(rng.choice([0x23, 0x09, 0x19, 0x00, 0x12]), rng.choice([0x59, 0x09, 0x00]),
                       rng.choice([0x59, 0x58, 0x55, 0x09]))
    if c < 0.85:
        return mk_time(bcd(rng.randrange(24)), bcd(rng.randrange(60)), bcd(rng.randrange(60)))
    return rng.getrandbits(20)


def rand_date(rng):
    c = rng.random()
    mo = rng.choice(list(MLAST))
    y = bcd(rng.randrange(100))
    wd = rng.randint(1, 7)
    if c < 0.5:
        day = MLAST[mo] if mo != 2 else rng.choice([0x28, 0x29])
    elif c < 0.85:
        day = bcd(rng.randint(1, 28))
    else:
        return rng.getrandbits(22)
    return mk_date(wd, y, mo, day)


def alarm_value(tb, rng):
    m = tb.m
    t = m.time
    d = m.date
    for i in range(rng.randint(0, 3)):
        t, d = sec_step(t, d)
    wds = rng.randint(0, 1)
    if wds:
        aday = ((d >> 19) & 7) | (rng.randint(0, 7) << 3)
    else:
        aday = d & 0x3F
    if rng.random() < 0.15:
        aday = rng.getrandbits(6)
    x = 0
    for b in range(4):
        if rng.random() < 0.35:
            x |= 1 << b
    if rng.random() < 0.1:
        t = rng.getrandbits(20)
    return (t & 0xFFFFF) | (aday << 20) | (wds << 26) | (x << 27) | (rng.randint(0, 1) << 31)


def alms_value(tb, rng):
    ssm = rng.choice([0, 0, 1, 2, 3, 4, 15, rng.randint(0, 15)])
    if rng.random() < 0.3:
        ass = rng.getrandbits(15)
    else:
        ass = (tb.m.ss + rng.randint(0, 3)) & 0x7FFF
    return ass | (rng.randint(0, 1) << 15) | (ssm << 16) | (rng.getrandbits(12) << 20)


def gen_data(tb, rng, a):
    m = tb.m
    if a == A_CTRL:
        if m.initf:
            init = 1 if rng.random() < 0.45 else 0
        else:
            init = 1 if rng.random() < 0.08 else 0
        v = (init | ((1 if rng.random() < 0.3 else 0) << 1) | (rng.randint(0, 1) << 2)
             | ((1 if rng.random() < 0.6 else 0) << 3) | (rng.randint(0, 1) << 4)
             | (rng.randint(0, 1) << 5) | ((1 if rng.random() < 0.25 else 0) << 8)
             | ((1 if rng.random() < 0.25 else 0) << 9))
        if rng.random() < 0.3:
            v |= (rng.getrandbits(2) << 6) | (rng.getrandbits(22) << 10)
        return v
    if a == A_STAT:
        return rng.getrandbits(32) if rng.random() < 0.5 else rng.getrandbits(3)
    if a == A_TDIV:
        v = rng.choice([0, 0, 1, 2, 3])
        if rng.random() < 0.3:
            v |= rng.getrandbits(24) << 8
        return v
    if a == A_PRESC:
        return (rng.choice([0, 1, 2, 3, 3, 4, 5]) | (rng.randint(0, 1) << 7)
                | (rng.randint(0, 6) << 8) | (rng.getrandbits(9) << 23))
    if a == A_TIME:
        return rand_time(rng) | (rng.getrandbits(12) << 20)
    if a == A_DATE:
        return rand_date(rng) | (rng.getrandbits(10) << 22)
    if a == A_TRIM:
        return rng.getrandbits(32)
    if a == A_ALMT:
        return alarm_value(tb, rng)
    if a == A_ALMS:
        return alms_value(tb, rng)
    if a == A_WKUP:
        rl = rng.choice([0, 1, 2, 3, 5]) if rng.random() < 0.9 else rng.getrandbits(16)
        return rl | (rng.randint(0, 7) << 16) | (rng.getrandbits(13) << 19)
    if a == A_ADJ:
        frac = rng.choice([0, 1, 2, 3, 5, 7]) if rng.random() < 0.9 else rng.getrandbits(15)
        return rng.randint(0, 1) | (frac << 1) | (rng.getrandbits(16) << 16)
    if a == A_KEY:
        return rng.choice([K1, K2, rng.getrandbits(32)])
    return rng.getrandbits(32)


async def fuzz_run(tb, rng, ncyc):
    await tb.configure(rng.randint(0, 2), rng.randint(0, 3), rng.randint(0, 5),
                       time=rand_time(rng), date=rand_date(rng))
    end = tb.ncyc + ncyc
    while tb.ncyc < end:
        m = tb.m
        if m.kstate != 2 and rng.random() < 0.6:
            await tb.unlock()
            continue
        r = rng.random()
        if r < 0.22:
            await tb.idle(rng.randint(1, 10), scan_every=8)
        elif r < 0.30:
            for i in range(rng.randint(1, 3)):
                a = rng.choice(ALL_ADDRS + [0x40, 0xFFC])
                if a == A_KEY and rng.random() < 0.7:
                    a = A_STAT
                await tb.cycle(rng.randint(0, 1), rng.randint(0, 1), rng.randint(0, 1),
                               noisy(rng, a), rng.getrandbits(32))
        elif r < 0.42:
            a = rng.choice([A_SUBSEC, A_TIME, A_DATE, A_SUBSEC, A_TIME, A_DATE, A_STAT,
                            A_LIVE, A_WKCNT, A_TRIMS, 0x44])
            await tb.read(a)
        else:
            if m.initf:
                a = rng.choice([A_PRESC, A_TDIV, A_TIME, A_DATE, A_TIME, A_DATE, A_ALMT,
                                A_ALMS, A_TRIM, A_CTRL, A_CTRL, A_ADJ, A_STAT])
            else:
                a = rng.choice([A_CTRL, A_CTRL, A_CTRL, A_STAT, A_STAT, A_TRIM, A_ALMT,
                                A_ALMS, A_WKUP, A_WKUP, A_ADJ, A_ADJ, A_TIME, A_PRESC, A_KEY])
            await tb.write(a, gen_data(tb, rng, a))


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_reset_and_protection(dut):
    tb = await setup_tb(dut, 11)
    await tb.idle(4, scan_every=1)
    for a in [0x40, 0x44, 0x80, 0xFFC, 0x7FC, 0x1040, 0xABCDE040, 0x3D, 0x3E]:
        await tb.read(a)
    for a in PROTECTED:
        await tb.write(a, 0xFFFFFFFF)
        await tb.write(a, 0x12345678)
    await tb.idle(3, scan_every=1)
    for a in [A_SUBSEC, A_TRIMS, A_WKCNT, A_LIVE, 0x40, 0x100, 0xFFC]:
        await tb.write(a, 0xFFFFFFFF)
    await tb.idle(2, scan_every=1)
    seq = [K1, K2, K1, K2, 0x1234, K2, K1, K1, K2, K2, K1 | 0xFFFF0000, K2 | 0x5A5A0000,
           0, K2, K1, 0x3C97, K1, K2, 0x3C96B14D, K1, 0xB14C, K1, K1, K1, K2, K1, K1, 0xFFFF]
    for v in seq:
        await tb.write(A_KEY, v)
        await tb.read(A_STAT)
    # unlocked but not in init mode: init-only writes rejected
    await tb.unlock()
    for a in [A_TDIV, A_PRESC, A_TIME, A_DATE]:
        await tb.write(a, 0x5A5A5A5A)
    await tb.idle(2, scan_every=1)
    await tb.write(A_CTRL, 0xFFFFFFFF)
    await tb.idle(30, scan_every=2)
    await tb.write(A_TIME, 0x123456)
    await tb.write(A_DATE, 0x2A5A5A)
    await tb.write(A_KEY, 0x0)
    await tb.write(A_TIME, 0x000001)
    await tb.write(A_CTRL, 0x0)
    await tb.write(A_PRESC, 0x0)
    await tb.idle(6, scan_every=1)
    await tb.unlock()
    await tb.write(A_CTRL, 0x0)
    await tb.idle(40, scan_every=2)
    await tb.write(A_KEY, K1)
    await tb.write(A_CTRL, 0x1)
    await tb.idle(20, scan_every=2)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_default_run_and_async_reset(dut):
    tb = await setup_tb(dut, 12)
    await tb.idle(1100, scan_every=16)
    await tb.async_reset(2)
    await tb.idle(50, scan_every=5)
    await tb.configure(1, 2, 3, time=mk_time(0x23, 0x59, 0x57), date=mk_date(7, 0x99, 0x12, 0x31))
    await tb.idle(200, scan_every=7)
    await tb.async_reset(1)
    await tb.idle(80, scan_every=4)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_calendar(dut):
    tb = await setup_tb(dut, 13)
    rng = tb.rng
    await tb.configure(0, 0, 0)
    cases = []
    years = [0x00, 0x01, 0x02, 0x03, 0x04, 0x10, 0x12, 0x23, 0x24, 0x96, 0x98, 0x99]
    for mo in MLAST:
        for y in rng.sample(years, 2):
            cases.append((mk_time(0x23, 0x59, 0x59), mk_date(rng.randint(0, 7), y, mo, MLAST[mo])))
    for y in years:
        for d in (0x28, 0x29):
            cases.append((mk_time(0x23, 0x59, 0x59), mk_date(rng.randint(1, 7), y, 0x02, d)))
    for y in [0x99, 0x09, 0x19, 0x9F, 0xF9, 0xFF]:
        cases.append((mk_time(0x23, 0x59, 0x58), mk_date(7, y, 0x12, 0x31)))
    for mo in [0x00, 0x13, 0x1F, 0x0A, 0x0F, 0x19, 0x02, 0x04]:
        cases.append((mk_time(0x23, 0x59, 0x59), mk_date(rng.randint(0, 7), 0x5A, mo, rng.choice([0x30, 0x31, 0x29, 0x3F, 0x09, 0x19, 0x28]))))
    for hr, mi, s in [(0x09, 0x59, 0x59), (0x19, 0x59, 0x58), (0x00, 0x09, 0x59), (0x12, 0x59, 0x59),
                      (0x39, 0x59, 0x59), (0x2F, 0x59, 0x59), (0x3F, 0x5F, 0x59), (0x22, 0x7F, 0x59),
                      (0x05, 0x59, 0x7F), (0x05, 0x4F, 0x5F), (0x23, 0x09, 0x79), (0x24, 0x59, 0x59)]:
        cases.append((mk_time(hr, mi, s), rand_date(rng)))
    for i in range(12):
        cases.append((rng.getrandbits(20), rng.getrandbits(22)))
    for i, (t, d) in enumerate(cases):
        byp = 1 if (i % 3) != 0 else 0
        await tb.enter_init(byp)
        await tb.write(A_TIME, t)
        await tb.write(A_DATE, d)
        await tb.exit_init()
        await tb.idle(4, scan_every=2)
    # long-ish run through minutes with fast clock
    await tb.enter_init(0)
    await tb.write(A_TIME, mk_time(0x23, 0x58, 0x00))
    await tb.exit_init()
    await tb.idle(150, scan_every=10)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_hour_commands(dut):
    tb = await setup_tb(dut, 14)
    rng = tb.rng
    await tb.configure(0, 0, 2, date=mk_date(7, 0x24, 0x02, 0x29))
    hrs = [0x23, 0x00, 0x10, 0x09, 0x19, 0x20, 0x05, 0x01, 0x3F, 0x2A, 0x30, 0x22]
    for hr in hrs:
        for cmd in [(1, 0), (0, 1), (1, 1)]:
            await tb.enter_init(rng.randint(0, 1))
            await tb.write(A_TIME, mk_time(hr, rng.choice([0x59, 0x30]), rng.choice([0x59, 0x10])))
            await tb.write(A_CTRL, tb.ctrlval(hinc=1, hdec=1))  # ignored in init mode
            await tb.exit_init()
            await tb.idle(rng.randint(0, 3))
            await tb.write(A_CTRL, tb.ctrlval(hinc=cmd[0], hdec=cmd[1]))
            if rng.random() < 0.4:
                await tb.write(A_CTRL, tb.ctrlval(hinc=cmd[1], hdec=cmd[0]))
            await tb.idle(8, scan_every=2)
    for i in range(30):
        await tb.write(A_CTRL, tb.ctrlval(hinc=rng.randint(0, 1), hdec=rng.randint(0, 1)))
        await tb.idle(rng.randint(0, 4), scan_every=3)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_shift(dut):
    tb = await setup_tb(dut, 15)
    rng = tb.rng
    await tb.configure(0, 1, 5, time=mk_time(0x23, 0x59, 0x50), date=mk_date(3, 0x23, 0x12, 0x31))
    for i in range(40):
        if tb.m.ss > 40:
            await tb.enter_init()
            await tb.write(A_ADJ, 0x0003)  # rejected in init mode
            await tb.exit_init()
        sel = rng.random()
        if sel < 0.35:
            await tb.wait_until(lambda m: m.ss == 1 and m.apc == 0, 200, "ss=1 apc=0")
        else:
            await tb.idle(rng.randint(0, 12))
        frac = rng.choice([0, 1, 2, 3, 5, 7, 9])
        if rng.random() < 0.08:
            frac = rng.getrandbits(15)
        await tb.write(A_ADJ, rng.randint(0, 1) | (frac << 1) | (rng.getrandbits(16) << 16))
        if rng.random() < 0.4:
            await tb.write(A_ADJ, 0xFFFF)  # pending -> rejected (or accepted if already applied)
        await tb.idle(rng.randint(4, 14), scan_every=3)
    # big frac to make SS exceed SP and wrap
    await tb.write(A_ADJ, 0xFFFF)
    await tb.idle(60, scan_every=6)
    await tb.enter_init()
    await tb.exit_init()
    await tb.idle(30, scan_every=3)


@cocotb.test(timeout_time=60, timeout_unit="ms")
async def test_calibration(dut):
    tb = await setup_tb(dut, 16)
    rng = tb.rng
    await tb.configure(0, 3, 1)
    plan = [((0x1FF << 3) | 4 | 0, 4150), ((0x1FF << 3) | 1, 2100), ((0x0AA << 3) | 4 | 2, 1100),
            ((0x155 << 3) | 3, 1100), ((0x1FF << 3) | 4 | 3, 400), ((0x010 << 3) | 0, 300)]
    for val, n in plan:
        await tb.write(A_TRIM, rng.getrandbits(12))
        await tb.idle(rng.randint(0, 3))
        await tb.write(A_TRIM, val | (rng.getrandbits(20) << 12))
        await tb.idle(40, scan_every=2)
        await tb.idle(n, fast=True, scan_every=97)
    # AP = 2: insertion disabled
    await tb.enter_init()
    await tb.write(A_PRESC, 2 | (1 << 8))
    await tb.write(A_TRIM, (0x0F0 << 3) | 4 | 3)
    await tb.idle(5, scan_every=1)
    await tb.exit_init()
    await tb.idle(300, fast=True, scan_every=37)
    # TRIM writes during pending with various timing
    for i in range(10):
        await tb.write(A_TRIM, rng.getrandbits(12))
        await tb.idle(rng.randint(0, 8), scan_every=2)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_alarm(dut):
    tb = await setup_tb(dut, 17)
    rng = tb.rng
    await tb.configure(0, 1, 3, time=mk_time(0x12, 0x34, 0x50), date=mk_date(5, 0x24, 0x03, 0x15))
    for i in range(30):
        await tb.write(A_CTRL, tb.ctrlval(alme=0, almie=rng.randint(0, 1)))
        await tb.write(A_ALMT, alarm_value(tb, rng))  # usually rejected (ALMWF not yet 1)
        await tb.wait_until(lambda m: m.almwf == 1, 30, "ALMWF")
        await tb.write(A_ALMT, alarm_value(tb, rng))
        await tb.write(A_ALMS, alms_value(tb, rng))
        await tb.write(A_CTRL, tb.ctrlval(alme=1))
        await tb.write(A_ALMT, rng.getrandbits(32))  # rejected, ALME=1
        n = rng.randint(15, 50)
        for j in range(n):
            if rng.random() < 0.05:
                await tb.write(A_STAT, rng.getrandbits(3))
            else:
                await tb.cycle(scan=(j % 6 == 0))
    # alarm writes in init mode
    await tb.enter_init()
    await tb.write(A_ALMT, alarm_value(tb, rng))
    await tb.write(A_ALMS, 0x10003)
    await tb.exit_init()
    await tb.idle(60, scan_every=5)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_wakeup(dut):
    tb = await setup_tb(dut, 18)
    rng = tb.rng
    await tb.configure(0, 0, 3)
    for wksel in [0, 1, 2, 3, 4, 5, 6, 7, 0, 4]:
        await tb.write(A_CTRL, tb.ctrlval(wken=0, wkie=rng.randint(0, 1)))
        await tb.write(A_CTRL, tb.ctrlval(wken=1))  # rejected while WKWF = 0
        if tb.m.wken:  # AUDIT FIX: accepted when WKWF was already 1 (first pass); turn it off again so WKWF can rise
            await tb.write(A_CTRL, tb.ctrlval(wken=0))
        await tb.write(A_WKUP, 0x12345)  # rejected while WKWF = 0
        await tb.wait_until(lambda m: m.wkwf == 1, 40, "WKWF=1")
        rl = rng.choice([0, 1, 2, 3])
        await tb.write(A_WKUP, rl | (wksel << 16) | (rng.getrandbits(13) << 19))
        await tb.idle(3, scan_every=1)
        await tb.write(A_CTRL, tb.ctrlval(wken=1))
        await tb.write(A_WKUP, 0x7FFFF)  # rejected, WKEN=1
        for j in range(110):
            if rng.random() < 0.05:
                await tb.write(A_STAT, rng.choice([2, 7, 0xFFFFFFFF]))
            else:
                await tb.cycle(scan=(j % 9 == 0))
    await tb.write(A_CTRL, tb.ctrlval(wken=0))
    await tb.idle(20, scan_every=2)


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def test_shadow(dut):
    tb = await setup_tb(dut, 19)
    rng = tb.rng
    await tb.configure(1, 1, 3, time=mk_time(0x23, 0x59, 0x52), date=mk_date(2, 0x23, 0x06, 0x30))
    for i in range(110):
        op = rng.randint(0, 6)
        if op == 0:
            await tb.read(A_SUBSEC)
        elif op == 1:
            await tb.read(A_TIME)
        elif op == 2:
            await tb.read(A_DATE)
        elif op == 3:
            await tb.write(A_STAT, rng.choice([4, 7, 0xFFFFFFFB]))
        elif op == 4:
            await tb.write(A_CTRL, tb.ctrlval(byp=rng.randint(0, 1)))
        elif op == 5:
            await tb.cycle(1, 1, 0, rng.choice([A_SUBSEC, A_TIME, A_DATE]))
        await tb.idle(rng.randint(0, 6), scan_every=2)
    await tb.enter_init()
    await tb.read(A_SUBSEC)
    await tb.read(A_DATE)
    await tb.idle(6, scan_every=1)
    await tb.exit_init()
    await tb.idle(40, scan_every=2)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_fuzz_a(dut):
    tb = await setup_tb(dut, 101)
    await fuzz_run(tb, random.Random(1001), 5000)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_fuzz_b(dut):
    tb = await setup_tb(dut, 202)
    await fuzz_run(tb, random.Random(2002), 5000)


@cocotb.test(timeout_time=80, timeout_unit="ms")
async def test_fuzz_c(dut):
    tb = await setup_tb(dut, 303)
    await fuzz_run(tb, random.Random(3003), 5000)
