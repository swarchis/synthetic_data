import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF
PEF = 1 << 14
WIDTH = (15, 15, 15, 15, 16, 32, 16, 32, 8, 9, 11, 23, 23, 23, 23, 23, 32, 32, 32, 32, 30, 13)


# ----------------------------------------------------------------------------
# Cycle-accurate reference model of the specification
# ----------------------------------------------------------------------------
class Model:
    def reset(self):
        self.ctrl = 0
        self.stat = 0
        self.ien = 0
        self.cnt = 0
        self.psc = 0
        self.arr = M32
        self.rcr = 0
        self.smc = 0
        self.brk = 0
        self.ccmr = [0, 0, 0, 0]
        self.wdg = 0
        self.wdc = 0
        self.psc_a = 0
        self.pcnt = 0
        self.arr_a = M32
        self.rcnt = 0
        self.ccr_a = [0, 0, 0, 0]
        self.ocm_a = [0, 0, 0, 0]
        self.pol_a = [0, 0, 0, 0]
        self.ref = [0, 0, 0, 0]
        self.ocl = [0, 0, 0, 0]
        self.dtc = [0, 0, 0, 0]
        self.ofc = 0
        self.blc = 0
        self.rsc = 0
        self.syn0 = [0, 0, 0, 0]
        self.syn = [0, 0, 0, 0]
        self.flt = [0, 0, 0, 0]
        self.fcnt = [0, 0, 0, 0]
        self.fdc = 0
        self.tprev = 0
        self.tpc = 0
        self.qap = 0
        self.qbp = 0
        self.prev = [0, 0, 0, 0]
        self.evc = [0, 0, 0, 0]
        self.wrl = [0, 0, 0, 0]
        self.ent = [[0, 0, 0, 0] for _ in range(4)]
        self.etag = [[0, 0, 0, 0] for _ in range(4)]
        self.wtag = [[0, 0, 0, 0] for _ in range(4)]
        self.wp = [0, 0, 0, 0]
        self.rp = [0, 0, 0, 0]
        self.lvl = [0, 0, 0, 0]
        self.prdata = 0
        self.pwm = 0
        self.irq = 0

    def read_value(self, idx):
        if idx == 0:
            return self.ctrl
        if idx == 1:
            return self.stat
        if idx == 2:
            return self.ien
        if idx == 3:
            return self.stat & self.ien
        if idx == 4:
            return 0
        if idx == 5:
            if (self.ctrl >> 14) & 1:
                return (self.cnt & 0x7FFFFFFF) | (((self.stat >> 8) & 1) << 31)
            return self.cnt
        if idx == 6:
            return self.psc
        if idx == 7:
            return self.arr
        if idx == 8:
            return self.rcr
        if idx == 9:
            v = 0
            for n in range(4):
                v |= self.flt[n] << n
                v |= (self.ref[n] & (1 - self.ocl[n])) << (4 + n)
            trgl = self.flt[(self.smc >> 4) & 3] ^ ((self.smc >> 3) & 1)
            return v | (trgl << 8)
        if idx == 10:
            return self.smc
        if idx == 11:
            return self.brk
        if 12 <= idx <= 15:
            return self.ccmr[idx - 12]
        if 16 <= idx <= 19:
            n = idx - 16
            if (self.ccmr[n] >> 1) & 1:
                return self.ent[n][self.rp[n]]
            return self.ent[n][0]
        if idx == 20:
            v = 0
            for n in range(4):
                rp = self.rp[n]
                v |= (self.lvl[n] | (self.etag[n][rp] << 4) | (self.wtag[n][rp] << 5)) << (8 * n)
            return v
        if idx == 21:
            return self.wdg | (self.wdc << 16)
        return 0

    def step(self, psel, pen, pwr, paddr, pwdata, cap):
        idx = (paddr >> 2) & 0x3FF
        acc = (psel == 1 and pen == 1)
        wr = acc and pwr == 1
        rd = acc and pwr == 0
        wd = pwdata & M32
        nprdata = self.read_value(idx)

        ctrl = self.ctrl
        cen = ctrl & 1
        opm = (ctrl >> 1) & 1
        dirb = (ctrl >> 2) & 1
        cms = (ctrl >> 3) & 3
        arpe = (ctrl >> 5) & 1
        udis = (ctrl >> 6) & 1
        urs = (ctrl >> 7) & 1
        fdiv = (ctrl >> 8) & 3
        ocpe = (ctrl >> 10) & 1
        ldm = (ctrl >> 11) & 1
        ldok = (ctrl >> 12) & 1
        irqm = (ctrl >> 13) & 1

        smc = self.smc
        sms = smc & 7
        tinv = (smc >> 3) & 1
        tsel = (smc >> 4) & 3
        tps = (smc >> 6) & 3
        tbe = (smc >> 8) & 1
        encm = (smc >> 9) & 3

        brk = self.brk
        bke = brk & 1
        bkp = (brk >> 1) & 1
        aoe = (brk >> 2) & 1
        moe = (brk >> 3) & 1
        ois = (brk >> 4) & 0xF
        lock = (brk >> 8) & 3
        dtg = (brk >> 10) & 0xF
        bkb = (brk >> 14) & 0xF
        rsd = (brk >> 18) & 3
        bkq = (brk >> 20) & 1
        bkw = (brk >> 21) & 1
        bkh = (brk >> 22) & 1

        wdg = self.wdg
        wde = wdg & 1
        wds = (wdg >> 1) & 3
        wdv = (wdg >> 3) & 0x3FF

        stat = self.stat
        ien = self.ien
        bif = (stat >> 10) & 1
        flt = self.flt
        cnt = self.cnt
        arr = self.arr
        arr_a = self.arr_a
        pcnt = self.pcnt
        psc_a = self.psc_a
        rcnt = self.rcnt
        evt = wd if (wr and idx == 4) else 0

        # sample tick
        stick = (self.fdc & ((1 << fdiv) - 1)) == 0

        # trigger
        trgl = flt[tsel] ^ tinv
        tprev = self.tprev
        trig_edge = (trgl == 1 and tprev == 0) or (tbe == 1 and trgl == 0 and tprev == 1)
        tpm = (1 << tps) - 1
        trig_event = (trig_edge and (self.tpc & tpm) == tpm) or (((evt >> 9) & 1) == 1)

        # quadrature
        a_ch = flt[0] != self.qap
        b_ch = flt[1] != self.qbp
        qstep = a_ch != b_ch
        qerr = a_ch and b_ch
        qdir = 1 if ((a_ch and flt[0] == flt[1]) or (b_ch and flt[0] != flt[1])) else 0
        if encm == 0:
            estep = qstep
            edir = qdir
        elif encm == 1:
            estep = qstep and a_ch
            edir = qdir
        elif encm == 2:
            estep = qstep and b_ch
            edir = qdir
        else:
            estep = (flt[0] == 1 and self.qap == 0)
            edir = flt[1]
        encmode = sms >= 6
        enc_err = qerr and encmode and encm != 3

        # clock event
        if sms == 2:
            clk = (trgl == 1)
        elif sms == 5:
            clk = trig_event
        elif encmode:
            clk = estep
        else:
            clk = True

        tick = (cen == 1) and clk and (pcnt == psc_a)
        dd = edir if encmode else dirb
        ovf = tick and dd == 0 and cnt == arr_a
        unf = tick and dd == 1 and cnt == 0
        wrap = ovf or unf
        mv = (1 - dd) if (wrap and cms != 0) else dd
        period_end = wrap and rcnt == 0
        sw_upd = ((evt >> 8) & 1) == 1

        # capture events (first pass, old values only)
        mref = [self.ref[i] & (1 - self.ocl[i]) for i in range(4)]
        xs = [0, 0, 0, 0]
        seledge = [False, False, False, False]
        capev = [False, False, False, False]
        cap_restart = False
        anycap = False
        for n in range(4):
            c = self.ccmr[n]
            ics = (c >> 10) & 3
            if ics == 0:
                x = flt[n]
            elif ics == 1:
                x = flt[n ^ 1]
            elif ics == 2:
                x = trgl
            else:
                x = mref[n ^ 1]
            xs[n] = x
            pv0 = self.prev[n]
            se = (x == 1 and pv0 == 0 and ((c >> 12) & 1) == 1) or \
                 (x == 0 and pv0 == 1 and ((c >> 13) & 1) == 1)
            seledge[n] = se
            ccs = (c >> 1) & 1
            armed = (c & 1) == 1 and ccs == 1
            pm = (1 << ((c >> 14) & 3)) - 1
            pin = armed and se and (self.evc[n] & pm) == pm
            swc = ((evt >> n) & 1) == 1 and ccs == 1
            ce = pin or swc
            capev[n] = ce
            if ce:
                anycap = True
                if (c >> 22) & 1:
                    cap_restart = True

        restart = sw_upd or cap_restart or (trig_event and (sms == 1 or sms == 4 or sms == 7))
        update = (period_end or restart) and udis == 0
        load = update and (ldm == 0 or ldok == 1)

        # watchdog
        if wds == 0:
            activity = trig_edge
        elif wds == 1:
            activity = qstep
        elif wds == 2:
            activity = anycap
        else:
            activity = tick
        timeout = stick and wde == 1 and (not activity) and self.wdc == wdv
        if wde == 0 or activity:
            nwdc = 0
        elif stick:
            nwdc = 0 if self.wdc == wdv else ((self.wdc + 1) & 0x3FF)
        else:
            nwdc = self.wdc

        # break
        brk_assert = (bke == 1 and flt[3] != bkp and self.blc == 0) or \
                     (((evt >> 10) & 1) == 1) or (bkq == 1 and enc_err) or (bkw == 1 and timeout)

        fset = 0
        fclr = 0
        if wr and idx == 1:
            fclr = wd & 0x7FFF

        # CTRL
        nctrl = ctrl
        dir_written = False
        if wr and idx == 0:
            nctrl = (wd & 0x7FFB) | (ctrl & 4)
            if cms == 0 and not encmode:
                nctrl = wd & 0x7FFF
                dir_written = True
        else:
            if brk_assert and bkh == 1:
                nctrl &= ~1
            elif trig_event and (sms == 3 or sms == 4):
                nctrl |= 1
            elif update and opm == 1:
                nctrl &= ~1
            if update:
                nctrl &= ~(1 << 12)
        if not dir_written:
            if estep and encmode:
                nctrl = (nctrl & ~4) | (edir << 2)
            elif restart and cms != 0:
                nctrl &= ~4
            elif wrap and cms != 0:
                nctrl ^= 4

        # prescaler
        if restart:
            npcnt = 0
        elif clk and cen == 1:
            npcnt = 0 if pcnt == psc_a else ((pcnt + 1) & 0xFFFF)
        else:
            npcnt = pcnt
        npsc_a = self.psc if load else psc_a
        npsc = (wd & 0xFFFF) if (wr and idx == 6) else self.psc

        # auto reload
        rld = arr if (load and arpe == 1) else arr_a
        if wr and idx == 7 and arpe == 0:
            narr_a = wd
        elif load and arpe == 1:
            narr_a = arr
        else:
            narr_a = arr_a
        narr = wd if (wr and idx == 7) else arr

        # repetition
        if restart:
            nrcnt = self.rcr
        elif wrap:
            nrcnt = self.rcr if rcnt == 0 else rcnt - 1
        else:
            nrcnt = rcnt
        nrcr = (wd & 0xFF) if (wr and idx == 8) else self.rcr

        # counter
        if wr and idx == 5:
            ncnt = wd
        elif restart:
            ncnt = 0 if (cms != 0 or dirb == 0) else rld
        elif tick:
            if dd == 0:
                if cnt == arr_a:
                    ncnt = 0 if cms == 0 else ((cnt - 1) & M32)
                else:
                    ncnt = (cnt + 1) & M32
            else:
                if cnt == 0:
                    ncnt = rld if cms == 0 else 1
                else:
                    ncnt = cnt - 1
        else:
            ncnt = cnt

        # filter (uses old ccmr)
        nflt = list(flt)
        nfcnt = list(self.fcnt)
        if stick:
            for n in range(4):
                s = self.syn[n]
                if s == flt[n]:
                    nfcnt[n] = 0
                elif self.fcnt[n] >= ((self.ccmr[n] >> 16) & 0xF):
                    nflt[n] = s
                    nfcnt[n] = 0
                else:
                    nfcnt[n] = self.fcnt[n] + 1

        # channels
        ccr_a_old = list(self.ccr_a)
        npwm = 0
        for n in range(4):
            m = n ^ 1
            c = self.ccmr[n]
            cce = c & 1
            ccs = (c >> 1) & 1
            ccpe = (c >> 3) & 1
            asy = (c >> 7) & 1
            ocx = (c >> 8) & 3
            ovw = (c >> 20) & 1
            occe = (c >> 21) & 1
            wr_ccmr = wr and idx == 12 + n
            wr_ccr = wr and idx == 16 + n
            rd_ccr = rd and idx == 16 + n
            cev = capev[n]

            # compare match
            cv = ccr_a_old[m] if (asy == 1 and mv == 1) else ccr_a_old[n]
            cmpm = tick and ccs == 0 and cnt == cv
            if cmpm and (cms == 0 or cms == 3 or (cms == 1 and mv == 1) or (cms == 2 and mv == 0)):
                fset |= 1 << n
            forced = ((evt >> (12 + n)) & 1) == 1 and ccs == 0
            refev = cmpm or forced
            if (evt >> n) & 1:
                fset |= 1 << n
            if cev:
                fset |= 1 << n

            # pin (old values)
            mr = mref[n]
            mm = mref[m]
            if ocx == 0:
                out = mr
            elif ocx == 1:
                out = mr & mm
            elif ocx == 2:
                out = mr | mm
            else:
                out = 1 - mm
            pol = self.pol_a[n]
            if cce == 0 or ccs == 1:
                p = 0
            elif moe == 0 and self.ofc < dtg:
                p = pol
            elif moe == 0:
                p = (ois >> n) & 1
            elif out == 1 and self.dtc[n] >= dtg:
                p = 1 - pol
            else:
                p = pol
            npwm |= p << n

            # dead time counter
            if out == 0:
                self.dtc[n] = 0
            elif self.dtc[n] < dtg:
                self.dtc[n] += 1

            # output reference
            if ccs == 0:
                oa = self.ocm_a[n]
                if oa == 1:
                    if refev:
                        self.ref[n] = 1
                elif oa == 2:
                    if refev:
                        self.ref[n] = 0
                elif oa == 3:
                    if refev:
                        self.ref[n] ^= 1
                elif oa == 4:
                    self.ref[n] = 0
                elif oa == 5:
                    self.ref[n] = 1
                elif oa >= 6:
                    pev = False
                    pval = 0
                    if restart:
                        pev = True
                        pval = 1 if (cms != 0 or dirb == 0) else 0
                    elif wrap and cms == 0:
                        pev = True
                        pval = 1 - dd
                    elif refev:
                        pev = True
                        pval = mv
                    if pev:
                        self.ref[n] = pval if oa == 6 else (1 - pval)

            # output clear latch
            if occe == 0:
                self.ocl[n] = 0
            elif trgl == 1:
                self.ocl[n] = 1
            elif update:
                self.ocl[n] = 0

            # active compare value
            if wr_ccr and ccs == 0 and ccpe == 0:
                self.ccr_a[n] = wd
            elif load and ccs == 0 and ccpe == 1:
                self.ccr_a[n] = self.ent[n][0]

            # active output control
            if wr_ccmr and ocpe == 0 and lock != 3:
                self.ocm_a[n] = (wd >> 4) & 7
            elif load and ocpe == 1:
                self.ocm_a[n] = (c >> 4) & 7
            if wr_ccmr and ocpe == 0 and lock < 2:
                self.pol_a[n] = (wd >> 2) & 1
            elif load and ocpe == 1:
                self.pol_a[n] = (c >> 2) & 1

            # CCMR write
            if wr_ccmr:
                prot = 0x3FC if lock == 3 else (0x004 if lock == 2 else 0)
                if (wd ^ c) & prot:
                    fset |= PEF
                self.ccmr[n] = (wd & 0x7FFFFF & ~prot) | (c & prot)

            # FIFO
            lvl = self.lvl[n]
            wp = self.wp[n]
            rp = self.rp[n]
            pop = rd_ccr and ccs == 1 and lvl != 0
            if rd_ccr and ccs == 1 and lvl <= 1:
                fclr |= 1 << n
            stored = cev and (lvl < 4 or ovw == 1)
            lost = cev and lvl == 4 and ovw == 0
            drop = cev and lvl == 4 and ovw == 1 and not pop
            if lost or drop:
                fset |= 1 << (4 + n)
            if stored:
                self.ent[n][wp] = cnt
                self.etag[n][wp] = xs[n]
                self.wtag[n][wp] = self.wrl[n]
            if wr_ccr:
                if ccs == 1:
                    fset |= PEF
                else:
                    self.ent[n][0] = wd
            if ccs == 0:
                self.wp[n] = 0
                self.rp[n] = 0
                self.lvl[n] = 0
            else:
                if stored:
                    self.wp[n] = (wp + 1) & 3
                if pop or drop:
                    self.rp[n] = (rp + 1) & 3
                if stored and lvl < 4 and not pop:
                    self.lvl[n] = lvl + 1
                elif pop and not stored:
                    self.lvl[n] = lvl - 1

            # wrap latch
            if wrap:
                self.wrl[n] = 1
            elif cev:
                self.wrl[n] = 0

            # edge counter / previous value
            if not (cce == 1 and ccs == 1):
                self.evc[n] = 0
            elif seledge[n]:
                self.evc[n] = (self.evc[n] + 1) & 7
            self.prev[n] = xs[n]

        # BRK register, lock, MOE
        nbrk = brk
        wr_brk = wr and idx == 11
        if wr_brk:
            if lock == 0:
                nbrk = (wd & 0x7FFFF7) | (brk & 8)
            elif (wd ^ brk) & 0x7FFFF7:
                fset |= PEF
        if brk_assert:
            nbrk &= ~8
        elif wr_brk and bif == 0:
            nbrk = (nbrk & ~8) | (wd & 8)
        elif update and aoe == 1 and bif == 0 and self.rsc == 0:
            nbrk |= 8

        # WDG register
        nwdg = wdg
        if wr and idx == 21:
            if lock == 0:
                nwdg = wd & 0x1FFF
            elif (wd ^ wdg) & 0x1FFF:
                fset |= PEF

        # counters of the protection block
        if update:
            nblc = bkb
        elif self.blc != 0:
            nblc = self.blc - 1
        else:
            nblc = 0
        if brk_assert:
            nrsc = rsd
        elif update and self.rsc != 0:
            nrsc = self.rsc - 1
        else:
            nrsc = self.rsc
        if moe == 1:
            nofc = 0
        elif self.ofc < dtg:
            nofc = self.ofc + 1
        else:
            nofc = self.ofc

        # flags
        if update and (period_end or urs == 0):
            fset |= 1 << 8
        if trig_event:
            fset |= 1 << 9
        if brk_assert:
            fset |= 1 << 10
        if enc_err:
            fset |= 1 << 11
        if estep and encmode and edir != dirb:
            fset |= 1 << 12
        if timeout:
            fset |= 1 << 13

        if irqm == 0:
            nirq = 1 if (stat & ien) != 0 else 0
        else:
            nirq = 1 if (fset & ien) != 0 else 0

        # commit
        self.stat = (stat & ~fclr & 0x7FFF) | fset
        if wr and idx == 2:
            self.ien = wd & 0x7FFF
        if wr and idx == 10:
            self.smc = wd & 0x7FF
        self.ctrl = nctrl & 0x7FFF
        self.cnt = ncnt
        self.psc = npsc
        self.psc_a = npsc_a
        self.pcnt = npcnt
        self.arr = narr
        self.arr_a = narr_a
        self.rcnt = nrcnt
        self.rcr = nrcr
        self.brk = nbrk
        self.wdg = nwdg
        self.wdc = nwdc
        self.blc = nblc
        self.rsc = nrsc
        self.ofc = nofc
        self.tprev = trgl
        if trig_edge:
            self.tpc = (self.tpc + 1) & 7
        self.qap = flt[0]
        self.qbp = flt[1]
        self.fdc = (self.fdc + 1) & 7
        self.flt = nflt
        self.fcnt = nfcnt
        self.syn = self.syn0
        self.syn0 = [(cap >> i) & 1 for i in range(4)]
        self.prdata = nprdata
        self.pwm = npwm
        self.irq = nirq


# ----------------------------------------------------------------------------
# Testbench
# ----------------------------------------------------------------------------
DEF = {
    "cen": 0.9, "opm": 0.08, "cms0": 0.5, "udis": 0.08, "urs": 0.3, "fdiv0": 0.7,
    "ocpe": 0.3, "ldm": 0.2, "irqm": 0.3, "sms": (0,), "cce": 0.85, "ccs": 0.0,
    "ocm": (0, 1, 2, 3, 3, 4, 5, 6, 6, 6, 7, 7), "asy": 0.2, "ocx0": 0.6, "ics0": 0.5,
    "icf0": 0.6, "occe": 0.1, "crs": 0.0, "lock0": 1.0, "bke": 0.0, "moe": 0.9,
    "dtg0": 0.5, "bkq": 0.3, "bkw": 0.0, "bkh": 0.2, "wde": 0.0, "amax": 10,
    "evt": (8, 8, 8, 12, 13, 14, 15, 0, 1, 2, 3, 9),
    "W": {}, "R": {},
    "pcaps": (0.02, 0.1, 0.3),
    "pops": (0.02, 0.05, 0.15, 0.4),
    "capmasks": (1, 2, 4, 8),
}


class TB:
    def setup(self, dut, seed, prof):
        self.dut = dut
        self.rng = random.Random(seed)
        self.m = Model()
        self.m.reset()
        self.cap = 0
        self.pcap = 0.05
        self.cyc = 0
        self.P = dict(DEF)
        self.P.update(prof)
        self.capmasks = self.P["capmasks"]
        ow = (3, 4, 1, 2, 1, 5, 1, 1, 1, 3, 1, 3, 1, 1, 1, 1, 2, 2, 2, 2, 3, 2, 1, 1)
        obs = []
        for i in range(24):
            obs += [i] * ow[i]
        obs += [1023, 64 + 5, 512 + 1]
        self.obs = obs
        wts = [6, 6, 2, 1, 5, 3, 2, 3, 1, 1, 2, 3, 2, 2, 2, 2, 2, 2, 2, 2, 1, 1]
        rts = [1, 1, 1, 1, 1, 1, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 2, 2, 2, 2, 1, 1]
        for k in self.P["W"]:
            wts[k] = self.P["W"][k]
        for k in self.P["R"]:
            rts[k] = self.P["R"][k]
        ops = []
        for i in range(22):
            ops += [(0, i)] * wts[i]
            ops += [(1, i)] * rts[i]
        ops += [(0, -1), (1, -1), (2, 0), (2, 0), (2, 0)]
        self.ops = ops

    # ---------------- low level ----------------
    def check(self, what):
        dut = self.dut
        m = self.m
        got_rd = int(dut.PRDATA.value)
        got_pwm = int(dut.pwm_o.value)
        got_irq = int(dut.IRQ.value)
        assert got_rd == m.prdata, f"{what} cyc {self.cyc}: PRDATA {got_rd:#x} expected {m.prdata:#x}"
        assert got_pwm == m.pwm, f"{what} cyc {self.cyc}: pwm_o {got_pwm:#x} expected {m.pwm:#x}"
        assert got_irq == m.irq, f"{what} cyc {self.cyc}: IRQ {got_irq} expected {m.irq}"

    def check_ready(self, what):
        assert int(self.dut.PREADY.value) == 1, f"{what}: PREADY not 1"

    async def begin(self):
        dut = self.dut
        cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 0
        dut.PWDATA.value = 0
        dut.cap_i.value = 0
        dut.PRESETn.value = 0
        await ClockCycles(dut.PCLK, 2)
        await FallingEdge(dut.PCLK)
        self.m.reset()
        self.check("initial reset")
        self.check_ready("initial reset")
        dut.PRESETn.value = 1

    async def reset(self):
        dut = self.dut
        dut.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.check("async reset")
        self.check_ready("async reset")
        dut.PSEL.value = 1
        dut.PENABLE.value = 1
        dut.PWRITE.value = 1
        dut.PADDR.value = 0x08
        dut.PWDATA.value = 0x7FFF
        await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        self.check("held in reset")
        self.check_ready("held in reset")
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PRESETn.value = 1
        await self.step(0, 0, 0, 0x08, 0)
        await self.step(0, 0, 0, 0x1C, 0)

    def mkaddr(self, idx):
        a = idx * 4
        if self.rng.random() < 0.15:
            a |= self.rng.getrandbits(2) | (self.rng.getrandbits(20) << 12)
        return a

    def obs_addr(self):
        r = self.rng
        x = r.random()
        if x < 0.03:
            return r.randrange(22, 1024) * 4
        return self.mkaddr(r.choice(self.obs))

    async def step(self, psel=0, pen=0, pwr=0, addr=None, wdata=0):
        dut = self.dut
        rng = self.rng
        if addr is None:
            addr = self.obs_addr()
        if rng.random() < self.pcap:
            self.cap ^= rng.choice(self.capmasks)
        cap = self.cap
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwr
        dut.PADDR.value = addr
        dut.PWDATA.value = wdata
        dut.cap_i.value = cap
        await RisingEdge(dut.PCLK)
        self.m.step(psel, pen, pwr, addr, wdata, cap)
        await FallingEdge(dut.PCLK)
        self.cyc += 1
        self.check("step")
        if (self.cyc & 7) == 0:
            self.check_ready("step")

    async def wr(self, idx, data, setup=True):
        addr = self.mkaddr(idx)
        if setup:
            await self.step(1, 0, 1, addr, data)
        await self.step(1, 1, 1, addr, data)

    async def rd(self, idx, setup=True):
        addr = self.mkaddr(idx)
        if setup:
            await self.step(1, 0, 0, addr, 0)
        await self.step(1, 1, 0, addr, 0)

    async def sweep(self):
        for i in range(24):
            await self.step(0, 0, 0, i * 4, 0)
        for a in (0x058, 0x05C, 0x100, 0x414, 0x800, 0xFFC, 0x1014, 0x17, 0xABCDE004, 0x7FC, 0x204):
            await self.step(0, 0, 0, a, 0)

    # ---------------- value generators ----------------
    def small(self):
        return self.rng.randint(0, self.P["amax"] + 1)

    def g_ctrl(self):
        r = self.rng
        P = self.P
        v = 0
        if r.random() < P["cen"]:
            v |= 1
        if r.random() < P["opm"]:
            v |= 2
        if r.random() < 0.5:
            v |= 4
        if r.random() >= P["cms0"]:
            v |= r.randint(1, 3) << 3
        if r.random() < 0.5:
            v |= 1 << 5
        if r.random() < P["udis"]:
            v |= 1 << 6
        if r.random() < P["urs"]:
            v |= 1 << 7
        if r.random() >= P["fdiv0"]:
            v |= r.randint(1, 3) << 8
        if r.random() < P["ocpe"]:
            v |= 1 << 10
        if r.random() < P["ldm"]:
            v |= 1 << 11
        if r.random() < 0.5:
            v |= 1 << 12
        if r.random() < P["irqm"]:
            v |= 1 << 13
        if r.random() < 0.3:
            v |= 1 << 14
        return v

    def g_cnt(self):
        r = self.rng
        x = r.random()
        if x < 0.8:
            return self.small()
        if x < 0.92:
            return r.choice((M32, M32 - 1, M32 - 2))
        return r.getrandbits(32)

    def g_arr(self):
        r = self.rng
        x = r.random()
        if x < 0.9:
            return r.randint(0, self.P["amax"])
        if x < 0.95:
            return M32
        return r.getrandbits(32)

    def g_psc(self):
        r = self.rng
        x = r.random()
        if x < 0.5:
            return 0
        if x < 0.9:
            return r.randint(1, 3)
        if x < 0.98:
            return r.randint(4, 9)
        return r.getrandbits(16)

    def g_rcr(self):
        r = self.rng
        x = r.random()
        if x < 0.5:
            return 0
        if x < 0.95:
            return r.randint(1, 3)
        return r.getrandbits(8)

    def g_smc(self):
        r = self.rng
        v = r.choice(self.P["sms"])
        if r.random() < 0.2:
            v |= 1 << 3
        v |= r.randint(0, 3) << 4
        if r.random() >= 0.7:
            v |= r.randint(1, 3) << 6
        if r.random() < 0.4:
            v |= 1 << 8
        v |= r.randint(0, 3) << 9
        return v

    def g_brk(self):
        r = self.rng
        P = self.P
        v = 0
        if r.random() < P["bke"]:
            v |= 1
        if r.random() < 0.5:
            v |= 2
        if r.random() < 0.5:
            v |= 4
        if r.random() < P["moe"]:
            v |= 8
        v |= r.getrandbits(4) << 4
        if r.random() >= P["lock0"]:
            v |= r.randint(1, 3) << 8
        x = r.random()
        if x >= P["dtg0"]:
            if r.random() < 0.8:
                v |= r.randint(1, 4) << 10
            else:
                v |= r.randint(5, 15) << 10
        x = r.random()
        if x >= 0.5:
            if x < 0.93:
                v |= r.randint(1, 6) << 14
            else:
                v |= r.randint(7, 15) << 14
        if r.random() < 0.5:
            v |= r.getrandbits(2) << 18
        if r.random() < P["bkq"]:
            v |= 1 << 20
        if r.random() < P["bkw"]:
            v |= 1 << 21
        if r.random() < P["bkh"]:
            v |= 1 << 22
        return v

    def g_ccmr(self):
        r = self.rng
        P = self.P
        v = 0
        if r.random() < P["cce"]:
            v |= 1
        if r.random() < P["ccs"]:
            v |= 2
        if r.random() < 0.3:
            v |= 4
        if r.random() < 0.4:
            v |= 8
        v |= r.choice(P["ocm"]) << 4
        if r.random() < P["asy"]:
            v |= 1 << 7
        if r.random() >= P["ocx0"]:
            v |= r.randint(1, 3) << 8
        if r.random() >= P["ics0"]:
            v |= r.randint(1, 3) << 10
        v |= r.choice((1, 2, 3, 3, 0, 1)) << 12
        if r.random() >= 0.7:
            v |= r.randint(1, 3) << 14
        x = r.random()
        if x >= P["icf0"]:
            if r.random() < 0.8:
                v |= r.randint(1, 3) << 16
            else:
                v |= r.randint(4, 15) << 16
        if r.random() < 0.5:
            v |= 1 << 20
        if r.random() < P["occe"]:
            v |= 1 << 21
        if r.random() < P["crs"]:
            v |= 1 << 22
        return v

    def g_ccr(self):
        r = self.rng
        x = r.random()
        if x < 0.88:
            return self.small()
        if x < 0.92:
            return M32
        return r.getrandbits(32)

    def g_wdg(self):
        r = self.rng
        v = 0
        if r.random() < self.P["wde"]:
            v |= 1
        v |= r.randint(0, 3) << 1
        if r.random() < 0.75:
            v |= r.randint(0, 12) << 3
        else:
            v |= r.getrandbits(10) << 3
        return v

    def g_evt(self):
        r = self.rng
        x = r.random()
        if x < 0.06:
            return r.getrandbits(32)
        v = 1 << r.choice(self.P["evt"])
        if x > 0.7:
            v |= 1 << r.choice(self.P["evt"])
        if x > 0.93:
            v |= r.choice((0x10, 0x20, 0x40, 0x80, 0x800))
        return v

    def g_stat(self):
        r = self.rng
        x = r.random()
        if x < 0.45:
            return 0x7FFF
        if x < 0.75:
            return r.getrandbits(15)
        return 1 << r.randint(0, 14)

    def g_ien(self):
        r = self.rng
        x = r.random()
        if x < 0.15:
            return 0
        if x < 0.4:
            return 0x7FFF
        if x < 0.6:
            return 1 << r.randint(0, 14)
        return r.getrandbits(15)

    def gen(self, idx):
        r = self.rng
        if idx < 0 or idx > 21:
            return r.getrandbits(32)
        if idx == 0:
            v = self.g_ctrl()
        elif idx == 1:
            v = self.g_stat()
        elif idx == 2:
            v = self.g_ien()
        elif idx == 4:
            v = self.g_evt()
        elif idx == 5:
            v = self.g_cnt()
        elif idx == 6:
            v = self.g_psc()
        elif idx == 7:
            v = self.g_arr()
        elif idx == 8:
            v = self.g_rcr()
        elif idx == 10:
            v = self.g_smc()
        elif idx == 11:
            v = self.g_brk()
        elif 12 <= idx <= 15:
            v = self.g_ccmr()
        elif 16 <= idx <= 19:
            v = self.g_ccr()
        elif idx == 21:
            v = self.g_wdg()
        else:
            v = r.getrandbits(32)
        w = WIDTH[idx]
        if w < 32 and r.random() < 0.15:
            v |= r.getrandbits(32 - w) << w
        return v & M32

    # ---------------- sequences ----------------
    async def config(self):
        order = [0, 2, 5, 6, 7, 8, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 21]
        self.rng.shuffle(order)
        for idx in order:
            await self.wr(idx, self.gen(idx), self.rng.random() < 0.5)
        # make sure the preload values get loaded at least once in most runs
        if self.rng.random() < 0.7:
            await self.wr(4, 0x100)

    async def fuzz(self, ncyc, p_op):
        rng = self.rng
        end = self.cyc + ncyc
        ops = self.ops
        while self.cyc < end:
            if rng.random() < p_op:
                kind, idx = rng.choice(ops)
                if idx < 0:
                    idx = rng.randrange(22, 1024)
                setup = rng.random() < 0.6
                if kind == 0:
                    await self.wr(idx, self.gen(idx), setup)
                elif kind == 1:
                    await self.rd(idx, setup)
                else:
                    i2 = rng.randrange(0, 22)
                    ps, pe = rng.choice(((0, 1), (1, 0), (0, 0)))
                    await self.step(ps, pe, rng.randint(0, 1), self.mkaddr(i2), self.gen(i2))
            else:
                await self.step()

    async def fuzz_raw(self, ncyc):
        rng = self.rng
        end = self.cyc + ncyc
        while self.cyc < end:
            ps = 1 if rng.random() < 0.7 else 0
            pe = 1 if rng.random() < 0.7 else 0
            pw = 1 if rng.random() < 0.6 else 0
            if rng.random() < 0.05:
                idx = rng.randrange(22, 1024)
            else:
                idx = rng.choice(self.obs)
            data = self.gen(idx) if rng.random() < 0.7 else rng.getrandbits(32)
            await self.step(ps, pe, pw, self.mkaddr(idx), data)


async def run_rounds(dut, seed, prof, rounds, ncyc):
    tb = TB()
    tb.setup(dut, seed, prof)
    await tb.begin()
    for r in range(rounds):
        if r:
            await tb.reset()
        tb.pcap = tb.rng.choice(tb.P["pcaps"])
        await tb.config()
        await tb.fuzz(250, 0.0)
        await tb.fuzz(ncyc, tb.rng.choice(tb.P["pops"]))
        await tb.sweep()


ALL_SMS = (0, 0, 1, 2, 3, 4, 5, 6, 7)
ALL_EVT = (8, 8, 12, 13, 14, 15, 0, 1, 2, 3, 9, 9, 10)


# ----------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_and_readback(dut):
    tb = TB()
    tb.setup(dut, 101, {"sms": ALL_SMS})
    tb.pcap = 0.05
    await tb.begin()
    await tb.sweep()
    await tb.fuzz(20, 0.0)
    for rev in (False, True):
        for pat in (M32, 0xAAAAAAAA, 0x55555555, 0):
            order = list(range(22))
            if rev:
                order.reverse()
            for idx in order:
                await tb.wr(idx, pat)
            await tb.sweep()
            await tb.fuzz(40, 0.0)
            await tb.sweep()
            await tb.reset()
            await tb.sweep()


@cocotb.test()
async def test_walking_ones(dut):
    tb = TB()
    tb.setup(dut, 202, {})
    tb.pcap = 0.02
    await tb.begin()
    for b in range(32):
        for idx in range(22):
            await tb.wr(idx, 1 << b, False)
            await tb.step(0, 0, 0, idx * 4, 0)
        await tb.sweep()
    await tb.reset()
    for b in range(32):
        for idx in (21, 20, 19, 18, 17, 16, 15, 14, 13, 12, 10, 9, 8, 7, 6, 5, 3, 2, 1, 0):
            await tb.wr(idx, M32 ^ (1 << b), False)
            await tb.step(0, 0, 0, idx * 4, 0)
        await tb.sweep()


@cocotb.test()
async def test_raw_bus_fuzz(dut):
    tb = TB()
    tb.setup(dut, 303, {"sms": ALL_SMS, "ccs": 0.35, "lock0": 0.9, "bke": 0.2, "wde": 0.4,
                        "crs": 0.1, "evt": ALL_EVT, "bkw": 0.3})
    await tb.begin()
    for r in range(7):
        if r:
            await tb.reset()
        tb.pcap = tb.rng.choice((0.05, 0.2))
        await tb.fuzz_raw(1400)
        await tb.sweep()


@cocotb.test()
async def test_timebase(dut):
    await run_rounds(dut, 404, {"W": {0: 5, 4: 4, 1: 5}}, 8, 1800)


@cocotb.test()
async def test_timebase_quiet(dut):
    await run_rounds(dut, 405, {"pops": (0.01, 0.02, 0.04), "cen": 0.97, "opm": 0.04,
                                "udis": 0.04, "amax": 7}, 7, 1500)


@cocotb.test()
async def test_pwm_and_break(dut):
    prof = {"bke": 0.25, "lock0": 0.8, "dtg0": 0.3, "occe": 0.3, "moe": 0.85,
            "evt": (8, 8, 12, 13, 14, 15, 0, 1, 2, 3, 9, 10), "ocx0": 0.45,
            "W": {11: 5, 1: 8}, "pcaps": (0.01, 0.03, 0.1), "cen": 0.95}
    await run_rounds(dut, 505, prof, 8, 1800)


@cocotb.test()
async def test_capture(dut):
    prof = {"ccs": 0.7, "crs": 0.12, "evt": (0, 1, 2, 3, 0, 1, 2, 3, 8, 9, 12, 13),
            "W": {4: 8, 12: 3, 13: 3, 14: 3, 15: 3}, "R": {16: 5, 17: 5, 18: 5, 19: 5, 20: 2},
            "pcaps": (0.005, 0.03, 0.1, 0.3), "occe": 0.2}
    await run_rounds(dut, 606, prof, 8, 1800)


@cocotb.test()
async def test_capture_fill(dut):
    prof = {"ccs": 0.85, "crs": 0.05, "evt": (0, 1, 2, 3),
            "W": {4: 12, 0: 3, 12: 1, 13: 1, 14: 1, 15: 1, 1: 3},
            "R": {16: 3, 17: 3, 18: 3, 19: 3, 20: 1},
            "pcaps": (0.05, 0.2), "pops": (0.1, 0.3), "icf0": 0.8}
    await run_rounds(dut, 607, prof, 5, 1500)


@cocotb.test()
async def test_slave_modes(dut):
    prof = {"sms": (1, 2, 3, 4, 5, 0, 1, 4, 5), "ccs": 0.25,
            "evt": (9, 9, 9, 8, 12, 13, 0, 1, 2, 3, 14, 15),
            "W": {10: 5}, "pcaps": (0.01, 0.05, 0.2, 0.4), "occe": 0.3, "cen": 0.75}
    await run_rounds(dut, 707, prof, 8, 1800)


@cocotb.test()
async def test_encoder(dut):
    prof = {"sms": (6, 7, 6, 7, 6, 0, 5), "ccs": 0.2, "bkq": 0.4,
            "evt": (9, 8, 12, 13, 0, 1, 10, 9),
            "capmasks": (1, 2, 1, 2, 1, 2, 1, 2, 3, 4, 8),
            "W": {10: 4, 1: 8}, "pcaps": (0.05, 0.2, 0.4), "icf0": 0.75, "fdiv0": 0.8,
            "amax": 6}
    await run_rounds(dut, 808, prof, 7, 1700)


@cocotb.test()
async def test_watchdog_and_lock(dut):
    prof = {"sms": ALL_SMS, "wde": 0.8, "lock0": 0.5, "bkw": 0.5, "bke": 0.15, "ccs": 0.3,
            "evt": ALL_EVT, "W": {21: 5, 11: 5, 1: 8}, "pcaps": (0.01, 0.05, 0.2)}
    await run_rounds(dut, 909, prof, 7, 1700)


@cocotb.test()
async def test_everything(dut):
    prof = {"sms": ALL_SMS, "ccs": 0.35, "lock0": 0.8, "bke": 0.2, "wde": 0.4, "crs": 0.1,
            "evt": ALL_EVT, "bkw": 0.3, "occe": 0.2, "W": {1: 8},
            "pcaps": (0.005, 0.03, 0.1, 0.3)}
    await run_rounds(dut, 1010, prof, 8, 1800)
