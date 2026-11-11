from random import Random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF
PAIR = (1, 0, 3, 2)

A_CTRL = 0x00
A_STAT = 0x04
A_IEN = 0x08
A_MIS = 0x0C
A_EVT = 0x10
A_CNT = 0x14
A_PSC = 0x18
A_ARR = 0x1C
A_RCR = 0x20
A_MON = 0x24
A_SMC = 0x28
A_BRK = 0x2C
A_CCMR = (0x30, 0x34, 0x38, 0x3C)
A_CCR = (0x40, 0x44, 0x48, 0x4C)
A_CAPS = 0x50
A_WDG = 0x54

ALL_ADDRS = [A_CTRL, A_STAT, A_IEN, A_MIS, A_EVT, A_CNT, A_PSC, A_ARR, A_RCR, A_MON,
             A_SMC, A_BRK, A_CAPS, A_WDG, 0x58, 0x5C, 0xFFC] + list(A_CCMR) + list(A_CCR)

IDLE_DEFAULT = ([A_CNT] * 4 + [A_STAT] * 3 + [A_CTRL, A_CTRL, A_MIS, A_MON, A_MON, A_CAPS,
                A_BRK, A_BRK, A_WDG, A_WDG, A_IEN, A_PSC, A_ARR, A_RCR, A_SMC, A_EVT,
                0x58, 0xFFC] + list(A_CCMR) + list(A_CCR))

JUNK = {0: 0xFFFF8000, 1: 0xFFFF8000, 2: 0xFFFF8000, 4: 0xFFFF08F0, 6: 0xFFFF0000,
        8: 0xFFFFFF00, 10: 0xFFFFF800, 11: 0xFF800000, 12: 0xFF800000, 13: 0xFF800000,
        14: 0xFF800000, 15: 0xFF800000, 21: 0xFFFFE000}


def bit(x, i):
    return (x >> i) & 1


def ctrl_w(cen=0, opm=0, dr=0, cms=0, arpe=0, udis=0, urs=0, fdiv=0, ocpe=0, ldm=0,
           ldok=0, irqm=0, uifr=0):
    return (int(cen) | int(opm) << 1 | int(dr) << 2 | int(cms) << 3 | int(arpe) << 5
            | int(udis) << 6 | int(urs) << 7 | int(fdiv) << 8 | int(ocpe) << 10
            | int(ldm) << 11 | int(ldok) << 12 | int(irqm) << 13 | int(uifr) << 14)


def ccmr_w(cce=0, ccs=0, pol=0, ccpe=0, ocm=0, asy=0, ocx=0, ics=0, edge=0, icpsc=0,
           icf=0, ovw=0, occe=0, crs=0):
    return (int(cce) | int(ccs) << 1 | int(pol) << 2 | int(ccpe) << 3 | int(ocm) << 4
            | int(asy) << 7 | int(ocx) << 8 | int(ics) << 10 | int(edge) << 12
            | int(icpsc) << 14 | int(icf) << 16 | int(ovw) << 20 | int(occe) << 21
            | int(crs) << 22)


def brk_w(bke=0, bkp=0, aoe=0, moe=0, ois=0, lock=0, dtg=0, bkb=0, rsd=0, bkq=0, bkw=0,
          bkh=0):
    return (int(bke) | int(bkp) << 1 | int(aoe) << 2 | int(moe) << 3 | int(ois) << 4
            | int(lock) << 8 | int(dtg) << 10 | int(bkb) << 14 | int(rsd) << 18
            | int(bkq) << 20 | int(bkw) << 21 | int(bkh) << 22)


def smc_w(sms=0, tinv=0, tsel=0, tps=0, tbe=0, encm=0):
    return (int(sms) | int(tinv) << 3 | int(tsel) << 4 | int(tps) << 6 | int(tbe) << 8
            | int(encm) << 9)


def wdg_w(wde=0, wds=0, wdv=0):
    return int(wde) | int(wds) << 1 | int(wdv) << 3


def rb(r):
    return r.randint(0, 1)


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
        self.s1 = [0, 0, 0, 0]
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
        self.ent = [[0, 0, 0, 0] for i in range(4)]
        self.etag = [[0, 0, 0, 0] for i in range(4)]
        self.wtag = [[0, 0, 0, 0] for i in range(4)]
        self.wp = [0, 0, 0, 0]
        self.rp = [0, 0, 0, 0]
        self.lvl = [0, 0, 0, 0]
        self.prdata = 0
        self.pwm = 0
        self.irq = 0

    def trgl(self):
        return self.flt[(self.smc >> 4) & 3] ^ bit(self.smc, 3)

    def mref(self, n):
        return self.ref[n] & (1 - self.ocl[n])

    def read_value(self, idx):
        if idx == 0:
            return self.ctrl
        if idx == 1:
            return self.stat
        if idx == 2:
            return self.ien
        if idx == 3:
            return self.stat & self.ien
        if idx == 5:
            if bit(self.ctrl, 14):
                return (self.cnt & 0x7FFFFFFF) | (bit(self.stat, 8) << 31)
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
                v |= self.mref(n) << (4 + n)
            return v | (self.trgl() << 8)
        if idx == 10:
            return self.smc
        if idx == 11:
            return self.brk
        if 12 <= idx <= 15:
            return self.ccmr[idx - 12]
        if 16 <= idx <= 19:
            n = idx - 16
            if bit(self.ccmr[n], 1):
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
        acc = psel == 1 and pen == 1
        wsel = idx if (acc and pwr == 1) else -1
        rsel = idx if (acc and pwr == 0) else -1
        rv = self.read_value(idx)

        c = self.ctrl
        cen = bit(c, 0)
        opm = bit(c, 1)
        dr = bit(c, 2)
        cms = (c >> 3) & 3
        arpe = bit(c, 5)
        udis = bit(c, 6)
        urs = bit(c, 7)
        fdiv = (c >> 8) & 3
        ocpe = bit(c, 10)
        ldm = bit(c, 11)
        ldok = bit(c, 12)
        irqm = bit(c, 13)
        s = self.smc
        sms = s & 7
        tps = (s >> 6) & 3
        tbe = bit(s, 8)
        encm = (s >> 9) & 3
        b = self.brk
        bke = bit(b, 0)
        bkp = bit(b, 1)
        aoe = bit(b, 2)
        moe = bit(b, 3)
        ois = (b >> 4) & 15
        lock = (b >> 8) & 3
        dtg = (b >> 10) & 15
        bkb = (b >> 14) & 15
        rsd = (b >> 18) & 3
        bkq = bit(b, 20)
        bkw = bit(b, 21)
        bkh = bit(b, 22)
        wde = bit(self.wdg, 0)
        wds = (self.wdg >> 1) & 3
        wdv = (self.wdg >> 3) & 0x3FF
        cm = self.ccmr
        cce = [bit(x, 0) for x in cm]
        ccs = [bit(x, 1) for x in cm]
        ccpe = [bit(x, 3) for x in cm]
        asy = [bit(x, 7) for x in cm]
        ocx = [(x >> 8) & 3 for x in cm]
        ics = [(x >> 10) & 3 for x in cm]
        er = [bit(x, 12) for x in cm]
        ef = [bit(x, 13) for x in cm]
        icpsc = [(x >> 14) & 3 for x in cm]
        icf = [(x >> 16) & 15 for x in cm]
        ovw = [bit(x, 20) for x in cm]
        occe = [bit(x, 21) for x in cm]
        crs = [bit(x, 22) for x in cm]
        stat = self.stat
        bif = bit(stat, 10)

        evt = pwdata if wsel == 4 else 0
        flt = self.flt
        stick = (self.fdc & ((1 << fdiv) - 1)) == 0
        trgl = self.trgl()
        tedge = (trgl == 1 and self.tprev == 0) or (tbe == 1 and trgl == 0 and self.tprev == 1)
        tmask = (1 << tps) - 1
        trig_ev = (tedge and (self.tpc & tmask) == tmask) or bit(evt, 9) == 1

        da = flt[0] != self.qap
        db = flt[1] != self.qbp
        qstep = da != db
        qdir = 1 if ((da and flt[0] == flt[1]) or (db and flt[0] != flt[1])) else 0
        qerr = da and db
        if encm == 0:
            estep = qstep
            edir = qdir
        elif encm == 1:
            estep = qstep and da
            edir = qdir
        elif encm == 2:
            estep = qstep and db
            edir = qdir
        else:
            estep = flt[0] == 1 and self.qap == 0
            edir = flt[1]
        enc_mode = sms >= 6
        enc_err = qerr and enc_mode and encm != 3

        if sms == 2:
            clk_ev = trgl == 1
        elif sms == 5:
            clk_ev = trig_ev
        elif enc_mode:
            clk_ev = estep
        else:
            clk_ev = True
        tick = cen == 1 and clk_ev and self.pcnt == self.psc_a
        D = edir if enc_mode else dr
        cnt = self.cnt
        ovf = tick and D == 0 and cnt == self.arr_a
        unf = tick and D == 1 and cnt == 0
        ou = ovf or unf
        mv = (1 - D) if (ou and cms != 0) else D
        pend = ou and self.rcnt == 0
        swupd = bit(evt, 8) == 1

        mref = [self.mref(n) for n in range(4)]
        X = []
        capev = []
        nevc = []
        for n in range(4):
            m = PAIR[n]
            x = (flt[n], flt[m], trgl, mref[m])[ics[n]]
            X.append(x)
            sel = (x == 1 and self.prev[n] == 0 and er[n] == 1) or \
                  (x == 0 and self.prev[n] == 1 and ef[n] == 1)
            armed = cce[n] == 1 and ccs[n] == 1
            pm = (1 << icpsc[n]) - 1
            pin = armed and sel and (self.evc[n] & pm) == pm
            if not armed:
                nevc.append(0)
            elif sel:
                nevc.append((self.evc[n] + 1) & 7)
            else:
                nevc.append(self.evc[n])
            sw = bit(evt, n) == 1 and ccs[n] == 1
            capev.append(bool(pin or sw))
        crst = any(capev[n] and crs[n] == 1 for n in range(4))
        restart = bool(swupd or crst or (trig_ev and sms in (1, 4, 7)))
        upd = bool((pend or restart) and udis == 0)
        load = upd and (ldm == 0 or ldok == 1)

        act = (tedge, qstep, any(capev), tick)[wds]
        wdto = bool(stick and wde == 1 and not act and self.wdc == wdv)
        brk_on = bool((bke == 1 and flt[3] != bkp and self.blc == 0) or bit(evt, 10) == 1
                      or (bkq == 1 and enc_err) or (bkw == 1 and wdto))

        cmatch = [False] * 4
        refev = [False] * 4
        for n in range(4):
            m = PAIR[n]
            cv = self.ccr_a[m] if (asy[n] == 1 and mv == 1) else self.ccr_a[n]
            cmatch[n] = bool(tick and ccs[n] == 0 and cnt == cv)
            forced = bit(evt, 12 + n) == 1 and ccs[n] == 0
            refev[n] = cmatch[n] or forced
        cmflag = cms == 0 or cms == 3 or (cms == 1 and mv == 1) or (cms == 2 and mv == 0)

        nref = list(self.ref)
        for n in range(4):
            if ccs[n] == 1:
                continue
            if restart:
                pwe = True
                pv = 1 if (cms != 0 or dr == 0) else 0
            elif ou and cms == 0:
                pwe = True
                pv = 1 - D
            elif refev[n]:
                pwe = True
                pv = mv
            else:
                pwe = False
                pv = 0
            o = self.ocm_a[n]
            if o == 1:
                if refev[n]:
                    nref[n] = 1
            elif o == 2:
                if refev[n]:
                    nref[n] = 0
            elif o == 3:
                if refev[n]:
                    nref[n] = 1 - self.ref[n]
            elif o == 4:
                nref[n] = 0
            elif o == 5:
                nref[n] = 1
            elif o == 6:
                if pwe:
                    nref[n] = pv
            elif o == 7:
                if pwe:
                    nref[n] = 1 - pv

        nocl = list(self.ocl)
        for n in range(4):
            if occe[n] == 0:
                nocl[n] = 0
            elif trgl == 1:
                nocl[n] = 1
            elif upd:
                nocl[n] = 0
        out = []
        for n in range(4):
            a = mref[n]
            bb = mref[PAIR[n]]
            o = ocx[n]
            if o == 0:
                out.append(a)
            elif o == 1:
                out.append(a & bb)
            elif o == 2:
                out.append(a | bb)
            else:
                out.append(1 - bb)
        ndtc = []
        for n in range(4):
            if out[n] == 0:
                ndtc.append(0)
            elif self.dtc[n] < dtg:
                ndtc.append(self.dtc[n] + 1)
            else:
                ndtc.append(self.dtc[n])
        if moe == 1:
            nofc = 0
        elif self.ofc < dtg:
            nofc = self.ofc + 1
        else:
            nofc = self.ofc
        npwm = 0
        for n in range(4):
            pol = self.pol_a[n]
            if cce[n] == 0 or ccs[n] == 1:
                v = 0
            elif moe == 0 and self.ofc < dtg:
                v = pol
            elif moe == 0:
                v = (ois >> n) & 1
            elif out[n] == 1 and self.dtc[n] >= dtg:
                v = 1 - pol
            else:
                v = pol
            npwm |= v << n

        # CTRL
        if wsel == 0 and cms == 0 and not enc_mode:
            ndir = bit(pwdata, 2)
        elif estep and enc_mode:
            ndir = edir
        elif restart and cms != 0:
            ndir = 0
        elif ou and cms != 0:
            ndir = 1 - dr
        else:
            ndir = dr
        if wsel == 0:
            ncen = bit(pwdata, 0)
        elif brk_on and bkh == 1:
            ncen = 0
        elif trig_ev and sms in (3, 4):
            ncen = 1
        elif upd and opm == 1:
            ncen = 0
        else:
            ncen = cen
        if wsel == 0:
            nldok = bit(pwdata, 12)
        elif upd:
            nldok = 0
        else:
            nldok = ldok
        base = (pwdata & 0x7FFB) if wsel == 0 else c
        nctrl = (base & ~0x1005 & 0x7FFF) | ncen | (ndir << 2) | (nldok << 12)

        # prescaler
        if restart:
            npcnt = 0
        elif clk_ev and cen == 1:
            npcnt = 0 if self.pcnt == self.psc_a else (self.pcnt + 1) & 0xFFFF
        else:
            npcnt = self.pcnt
        npsc_a = self.psc if load else self.psc_a
        npsc = (pwdata & 0xFFFF) if wsel == 6 else self.psc
        # auto-reload
        if wsel == 7 and arpe == 0:
            narr_a = pwdata
        elif load and arpe == 1:
            narr_a = self.arr
        else:
            narr_a = self.arr_a
        rld = self.arr if (load and arpe == 1) else self.arr_a
        narr = pwdata if wsel == 7 else self.arr
        # repetition
        if restart:
            nrcnt = self.rcr
        elif ou:
            nrcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1
        else:
            nrcnt = self.rcnt
        nrcr = (pwdata & 0xFF) if wsel == 8 else self.rcr
        # counter
        if wsel == 5:
            ncnt = pwdata
        elif restart:
            ncnt = 0 if (cms != 0 or dr == 0) else rld
        elif tick:
            if D == 0:
                if cnt == self.arr_a:
                    ncnt = 0 if cms == 0 else (cnt - 1) & M32
                else:
                    ncnt = (cnt + 1) & M32
            else:
                if cnt == 0:
                    ncnt = rld if cms == 0 else 1
                else:
                    ncnt = (cnt - 1) & M32
        else:
            ncnt = cnt

        # compare actives
        nccr_a = list(self.ccr_a)
        nocm_a = list(self.ocm_a)
        npol_a = list(self.pol_a)
        for n in range(4):
            if wsel == 16 + n and ccs[n] == 0 and ccpe[n] == 0:
                nccr_a[n] = pwdata
            elif load and ccs[n] == 0 and ccpe[n] == 1:
                nccr_a[n] = self.ent[n][0]
            if wsel == 12 + n and ocpe == 0 and lock != 3:
                nocm_a[n] = (pwdata >> 4) & 7
            elif load and ocpe == 1:
                nocm_a[n] = (cm[n] >> 4) & 7
            if wsel == 12 + n and ocpe == 0 and lock < 2:
                npol_a[n] = bit(pwdata, 2)
            elif load and ocpe == 1:
                npol_a[n] = bit(cm[n], 2)

        # lock / registers
        viol = False
        nbrk_wo = b & 0x7FFFF7
        if wsel == 11:
            if lock == 0:
                nbrk_wo = pwdata & 0x7FFFF7
            elif ((pwdata ^ b) & 0x7FFFF7) != 0:
                viol = True
        nwdg = self.wdg
        if wsel == 21:
            if lock == 0:
                nwdg = pwdata & 0x1FFF
            elif ((pwdata ^ self.wdg) & 0x1FFF) != 0:
                viol = True
        nccmr = list(cm)
        for n in range(4):
            if wsel == 12 + n:
                prot = 0
                if lock >= 2:
                    prot |= 0x4
                if lock == 3:
                    prot |= 0x3F8
                nccmr[n] = (pwdata & 0x7FFFFF & ~prot) | (cm[n] & prot)
                if ((pwdata ^ cm[n]) & prot) != 0:
                    viol = True
        if brk_on:
            nmoe = 0
        elif wsel == 11 and bif == 0:
            nmoe = bit(pwdata, 3)
        elif upd and aoe == 1 and bif == 0 and self.rsc == 0:
            nmoe = 1
        else:
            nmoe = moe
        nbrk = nbrk_wo | (nmoe << 3)
        if brk_on:
            nrsc = rsd
        elif upd and self.rsc != 0:
            nrsc = self.rsc - 1
        else:
            nrsc = self.rsc
        if upd:
            nblc = bkb
        elif self.blc != 0:
            nblc = self.blc - 1
        else:
            nblc = self.blc
        if wde == 0 or act:
            nwdc = 0
        elif stick:
            nwdc = 0 if self.wdc == wdv else (self.wdc + 1) & 0x3FF
        else:
            nwdc = self.wdc

        # input conditioning
        nflt = list(flt)
        nfcnt = list(self.fcnt)
        for n in range(4):
            if stick:
                if self.syn[n] == flt[n]:
                    nfcnt[n] = 0
                elif self.fcnt[n] >= icf[n]:
                    nflt[n] = self.syn[n]
                    nfcnt[n] = 0
                else:
                    nfcnt[n] = self.fcnt[n] + 1
        ns1 = [(cap >> n) & 1 for n in range(4)]
        nsyn = list(self.s1)

        # FIFO and flags
        setf = 0
        clr = (pwdata & 0x7FFF) if wsel == 1 else 0
        nent = [list(e) for e in self.ent]
        netag = [list(e) for e in self.etag]
        nwtag = [list(e) for e in self.wtag]
        nwp = list(self.wp)
        nrp = list(self.rp)
        nlvl = list(self.lvl)
        nwrl = list(self.wrl)
        for n in range(4):
            lvl = self.lvl[n]
            rdn = rsel == 16 + n and ccs[n] == 1
            pop = rdn and lvl != 0
            if rdn and lvl <= 1:
                clr |= 1 << n
            ce = capev[n]
            stored = ce and (lvl < 4 or ovw[n] == 1)
            lost = ce and lvl == 4 and ovw[n] == 0
            drop = ce and lvl == 4 and ovw[n] == 1 and not pop
            if lost or drop:
                setf |= 1 << (4 + n)
            if stored:
                w = self.wp[n]
                nent[n][w] = cnt
                netag[n][w] = X[n]
                nwtag[n][w] = self.wrl[n]
            if ccs[n] == 0:
                nwp[n] = 0
                nrp[n] = 0
                nlvl[n] = 0
            else:
                nwp[n] = (self.wp[n] + (1 if stored else 0)) & 3
                nrp[n] = (self.rp[n] + (1 if (pop or drop) else 0)) & 3
                if stored and lvl < 4 and not pop:
                    nlvl[n] = lvl + 1
                elif pop and not stored:
                    nlvl[n] = lvl - 1
            if wsel == 16 + n:
                if ccs[n] == 0:
                    nent[n][0] = pwdata
                else:
                    viol = True
            if ou:
                nwrl[n] = 1
            elif ce:
                nwrl[n] = 0
            if (cmatch[n] and cmflag) or ce or bit(evt, n) == 1:
                setf |= 1 << n
        if upd and (pend or urs == 0):
            setf |= 1 << 8
        if trig_ev:
            setf |= 1 << 9
        if brk_on:
            setf |= 1 << 10
        if enc_err:
            setf |= 1 << 11
        if estep and enc_mode and edir != dr:
            setf |= 1 << 12
        if wdto:
            setf |= 1 << 13
        if viol:
            setf |= 1 << 14
        nstat = (stat & ~clr & 0x7FFF) | setf
        if irqm == 0:
            nirq = 1 if (stat & self.ien) != 0 else 0
        else:
            nirq = 1 if (setf & self.ien) != 0 else 0
        nien = (pwdata & 0x7FFF) if wsel == 2 else self.ien
        nsmc = (pwdata & 0x7FF) if wsel == 10 else self.smc

        # commit
        self.ctrl = nctrl
        self.stat = nstat
        self.ien = nien
        self.cnt = ncnt
        self.psc = npsc
        self.arr = narr
        self.rcr = nrcr
        self.smc = nsmc
        self.brk = nbrk
        self.ccmr = nccmr
        self.wdg = nwdg
        self.wdc = nwdc
        self.psc_a = npsc_a
        self.pcnt = npcnt
        self.arr_a = narr_a
        self.rcnt = nrcnt
        self.ccr_a = nccr_a
        self.ocm_a = nocm_a
        self.pol_a = npol_a
        self.ref = nref
        self.ocl = nocl
        self.dtc = ndtc
        self.ofc = nofc
        self.blc = nblc
        self.rsc = nrsc
        self.s1 = ns1
        self.syn = nsyn
        self.flt = nflt
        self.fcnt = nfcnt
        self.fdc = (self.fdc + 1) & 7
        self.tprev = trgl
        self.tpc = (self.tpc + (1 if tedge else 0)) & 7
        self.qap = flt[0]
        self.qbp = flt[1]
        self.prev = list(X)
        self.evc = nevc
        self.wrl = nwrl
        self.ent = nent
        self.etag = netag
        self.wtag = nwtag
        self.wp = nwp
        self.rp = nrp
        self.lvl = nlvl
        self.prdata = rv
        self.pwm = npwm
        self.irq = nirq


async def start(dut):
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
    dut.PRESETn.value = 1


class TB:
    def init(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = Random(seed)
        self.cap = 0
        self.capmode = "hold"
        self.capmask = 0xF
        self.capp = 0.0
        self.qp = 0.3
        self.qerr = 0.0
        self.qdir = 0
        self.qpos = 0
        self.cycle = 0
        self.idle_list = list(IDLE_DEFAULT)

    def next_cap(self):
        r = self.rng
        if self.capmode == "rand":
            for i in range(4):
                if bit(self.capmask, i) and r.random() < self.capp:
                    self.cap ^= 1 << i
        elif self.capmode == "quad":
            if r.random() < self.qp:
                if r.random() < 0.1:
                    self.qdir ^= 1
                if r.random() < self.qerr:
                    self.qpos = (self.qpos + 2) & 3
                else:
                    self.qpos = (self.qpos + (1 if self.qdir else 3)) & 3
            ab = (0, 1, 3, 2)[self.qpos]
            self.cap = (self.cap & 0xC) | ab
            for i in (2, 3):
                if bit(self.capmask, i) and r.random() < self.capp:
                    self.cap ^= 1 << i
        return self.cap & 0xF

    def idle_addr(self):
        r = self.rng
        a = r.choice(self.idle_list)
        if r.random() < 0.2:
            a = (a & 0xFFC) | (r.getrandbits(20) << 12) | r.randrange(4)
        return a

    def check(self):
        d = self.dut
        m = self.m
        prd = int(d.PRDATA.value)
        pwm = int(d.pwm_o.value)
        irq = int(d.IRQ.value)
        rdy = int(d.PREADY.value)
        if prd != m.prdata or pwm != m.pwm or irq != m.irq or rdy != 1:
            msg = ("cycle %d: PRDATA %08x (exp %08x) pwm_o %x (exp %x) IRQ %d (exp %d) PREADY %d"
                   % (self.cycle, prd, m.prdata, pwm, m.pwm, irq, m.irq, rdy))
            assert False, msg

    async def tick(self, psel=0, pen=0, pwr=0, addr=None, data=0):
        if addr is None:
            addr = self.idle_addr()
        addr &= M32
        data &= M32
        cap = self.next_cap()
        d = self.dut
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.cap_i.value = cap
        self.m.step(psel, pen, pwr, addr, data, cap)
        self.cycle += 1
        await FallingEdge(d.PCLK)
        self.check()

    async def idle(self, n):
        r = self.rng
        for i in range(n):
            ps, pe = r.choice(((0, 0), (0, 0), (0, 0), (0, 1), (1, 0)))
            await self.tick(ps, pe, rb(r), None, r.getrandbits(32))

    async def write(self, addr, data, hold=1, junk=True):
        r = self.rng
        idx = (addr >> 2) & 0x3FF
        data &= M32
        if idx == 11:
            lk = (self.m.brk >> 8) & 3
            if lk:
                data = (data & ~0x300) | (lk << 8)
        if junk and r.random() < 0.3:
            data |= r.getrandbits(32) & JUNK.get(idx, 0)
        if r.random() < 0.3:
            addr = (addr & 0xFFC) | (r.getrandbits(20) << 12) | r.randrange(4)
        await self.tick(1, 0, 1, addr, data)
        for i in range(hold):
            await self.tick(1, 1, 1, addr, data)

    async def read(self, addr, hold=1):
        r = self.rng
        if r.random() < 0.3:
            addr = (addr & 0xFFC) | (r.getrandbits(20) << 12) | r.randrange(4)
        data = r.getrandbits(32)
        await self.tick(1, 0, 0, addr, data)
        for i in range(hold):
            await self.tick(1, 1, 0, addr, data)

    async def async_reset(self):
        d = self.dut
        r = self.rng
        await Timer(r.choice([1, 2, 3]), "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        assert int(d.pwm_o.value) == 0, "pwm_o not cleared asynchronously"
        assert int(d.IRQ.value) == 0, "IRQ not cleared asynchronously"
        assert int(d.PRDATA.value) == 0, "PRDATA not cleared asynchronously"
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = A_CTRL
        d.PWDATA.value = 0x7FFF
        d.cap_i.value = 0xF
        await FallingEdge(d.PCLK)
        assert int(d.pwm_o.value) == 0 and int(d.IRQ.value) == 0 and int(d.PRDATA.value) == 0
        assert int(d.PREADY.value) == 1
        d.PADDR.value = A_ARR
        d.PWDATA.value = 5
        await FallingEdge(d.PCLK)
        d.PADDR.value = A_EVT
        d.PWDATA.value = 0xFFFF
        await FallingEdge(d.PCLK)
        assert int(d.pwm_o.value) == 0 and int(d.IRQ.value) == 0 and int(d.PRDATA.value) == 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        self.cap = 0
        self.qpos = 0
        self.m.reset()
        d.PRESETn.value = 1
        self.check()


async def setup_tb(dut, seed):
    await start(dut)
    tb = TB()
    tb.init(dut, seed)
    tb.check()
    return tb


async def run(tb, ncycles, actions):
    end = tb.cycle + ncycles
    total = sum(w for w, f in actions)
    while tb.cycle < end:
        x = tb.rng.random() * total
        chosen = actions[-1][1]
        for w, f in actions:
            x -= w
            if x <= 0:
                chosen = f
                break
        await chosen()


async def ctrl_mod(tb, **kw):
    c = tb.m.ctrl
    f = dict(cen=bit(c, 0), opm=bit(c, 1), dr=bit(c, 2), cms=(c >> 3) & 3, arpe=bit(c, 5),
             udis=bit(c, 6), urs=bit(c, 7), fdiv=(c >> 8) & 3, ocpe=bit(c, 10),
             ldm=bit(c, 11), ldok=bit(c, 12), irqm=bit(c, 13), uifr=bit(c, 14))
    f.update(kw)
    await tb.write(A_CTRL, ctrl_w(**f))


OCMS = [0, 1, 2, 3, 4, 5, 6, 6, 6, 7, 7, 7]


def common_actions(tb):
    r = tb.rng

    async def idle():
        await tb.idle(r.randint(1, 12))

    async def wstat():
        await tb.write(A_STAT, r.getrandbits(15) if r.random() < 0.7 else 0x7FFF)

    async def wien():
        await tb.write(A_IEN, r.getrandbits(15))

    async def rd():
        await tb.read(r.choice(ALL_ADDRS), hold=r.choice([1, 1, 1, 2]))

    return idle, wstat, wien, rd


async def cfg_timebase(tb, center):
    r = tb.rng
    tb.capmode = "rand"
    tb.capmask = 0xF
    tb.capp = 0.03
    arr = r.randint(3, 24)
    await tb.write(A_CTRL, 0)
    await tb.write(A_SMC, 0)
    await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_PSC, r.choice([0, 0, 0, 1, 2, 3]))
    await tb.write(A_ARR, arr)
    await tb.write(A_RCR, r.choice([0, 0, 0, 1, 2]))
    for n in range(4):
        await tb.write(A_CCR[n], r.randint(0, arr + 1))
        await tb.write(A_CCMR[n], ccmr_w(cce=int(r.random() < 0.85), pol=rb(r), ccpe=rb(r),
                                         ocm=r.choice(OCMS), asy=rb(r) if center else 0,
                                         ocx=r.choice([0, 0, 0, 1, 2, 3]),
                                         occe=int(r.random() < 0.1), icf=r.randint(0, 3)))
    await tb.write(A_BRK, brk_w(moe=1, aoe=rb(r), ois=r.getrandbits(4),
                                dtg=r.choice([0, 0, 1, 2, 3])))
    await tb.write(A_IEN, r.getrandbits(15))
    dr = rb(r)
    await tb.write(A_CTRL, ctrl_w(dr=dr))
    await tb.write(A_CTRL, ctrl_w(cen=1, dr=dr, cms=r.randint(1, 3) if center else 0,
                                  arpe=rb(r), urs=rb(r), ocpe=rb(r), ldm=int(r.random() < 0.3),
                                  ldok=rb(r), irqm=rb(r), uifr=rb(r), fdiv=r.randint(0, 1)))
    await tb.write(A_EVT, 1 << 8)


def timebase_actions(tb, center):
    r = tb.rng
    idle, wstat, wien, rd = common_actions(tb)

    async def wccr():
        n = r.randrange(4)
        await tb.write(A_CCR[n], r.randint(0, min(tb.m.arr_a, 40) + 1))

    async def warr():
        await tb.write(A_ARR, r.randint(3, 30))
        if tb.m.cnt > tb.m.arr_a:
            await tb.write(A_EVT, 1 << 8)

    async def wevt():
        v = 0
        if r.random() < 0.3:
            v |= 1 << 8
        if r.random() < 0.1:
            v |= 1 << 9
        if r.random() < 0.03:
            v |= 1 << 10
        if r.random() < 0.5:
            v |= r.getrandbits(4)
        if r.random() < 0.4:
            v |= r.getrandbits(4) << 12
        await tb.write(A_EVT, v, hold=r.choice([1, 1, 1, 2]))

    async def wcnt():
        await tb.write(A_CNT, r.randint(0, min(tb.m.arr_a, 40)))

    async def wctrl():
        kw = dict(cen=int(r.random() < 0.9))
        for k in ("ldok", "arpe", "urs", "ocpe", "ldm", "irqm", "uifr"):
            if r.random() < 0.25:
                kw[k] = rb(r)
        if r.random() < 0.05:
            kw["udis"] = rb(r)
        if r.random() < 0.1:
            kw["opm"] = rb(r)
        if r.random() < 0.15:
            kw["dr"] = rb(r)
        if center and r.random() < 0.1:
            kw["cms"] = r.randint(1, 3)
        await ctrl_mod(tb, **kw)

    async def wccmr():
        n = r.randrange(4)
        x = tb.m.ccmr[n] ^ (1 << r.choice([0, 2, 3, 4, 5, 6, 7, 8, 9, 21]))
        await tb.write(A_CCMR[n], x)

    async def wrcr():
        await tb.write(A_RCR, r.choice([0, 1, 2, 3]))

    async def wpsc():
        await tb.write(A_PSC, r.choice([0, 0, 1, 2, 3]))

    async def wbrk():
        await tb.write(A_BRK, (tb.m.brk & ~(0xF << 10)) | (r.choice([0, 1, 2, 3, 5]) << 10) | 8)

    return [(10, idle), (3, wccr), (1, warr), (2, wstat), (2, wevt), (1, wcnt), (2, wctrl),
            (1, wccmr), (1, wrcr), (1, wpsc), (1, rd), (1, wbrk), (1, wien)]


@cocotb.test()
async def test_registers(dut):
    tb = await setup_tb(dut, 101)
    r = tb.rng
    for a in range(0, 0x64, 4):
        await tb.read(a)
    await tb.read(0xFFC)
    await tb.read(0x12345058)
    rw = [A_CTRL, A_IEN, A_CNT, A_PSC, A_ARR, A_RCR, A_SMC, A_BRK, A_WDG, A_MIS, A_MON,
          A_CAPS, 0x58, 0x400, 0xFFC] + list(A_CCMR) + list(A_CCR)
    for rnd in range(8):
        r.shuffle(rw)
        for a in rw:
            v = r.getrandbits(32)
            if a == A_BRK and rnd < 4:
                v &= ~0x300
            await tb.write(a, v)
            await tb.idle(r.randint(0, 2))
        for a in range(0, 0x5C, 4):
            await tb.read(a)
        await tb.write(A_STAT, r.getrandbits(32))
        await tb.idle(5)


@cocotb.test()
async def test_edge_aligned(dut):
    tb = await setup_tb(dut, 202)
    for rnd in range(8):
        await cfg_timebase(tb, False)
        await run(tb, 700, timebase_actions(tb, False))


@cocotb.test()
async def test_center_aligned(dut):
    tb = await setup_tb(dut, 303)
    for rnd in range(8):
        await cfg_timebase(tb, True)
        await run(tb, 700, timebase_actions(tb, True))


@cocotb.test()
async def test_encoder(dut):
    tb = await setup_tb(dut, 404)
    r = tb.rng
    idle, wstat, wien, rd = common_actions(tb)
    for rnd in range(8):
        tb.capmode = "quad"
        tb.qp = r.choice([0.1, 0.3, 0.6])
        tb.qerr = r.choice([0.0, 0.03, 0.08])
        tb.capmask = 0xC
        tb.capp = 0.01
        await tb.write(A_CTRL, 0)
        await tb.write(A_STAT, 0x7FFF)
        await tb.write(A_SMC, smc_w(sms=r.choice([6, 7]), encm=r.randint(0, 3), tsel=2,
                                    tinv=rb(r), tbe=rb(r)))
        arr = r.randint(8, 50)
        await tb.write(A_ARR, arr)
        await tb.write(A_PSC, r.choice([0, 0, 1]))
        await tb.write(A_RCR, r.choice([0, 0, 1]))
        for n in range(4):
            await tb.write(A_CCR[n], r.randint(0, arr))
            await tb.write(A_CCMR[n], ccmr_w(cce=1, pol=rb(r), ocm=r.choice(OCMS),
                                             icf=r.randint(0, 2), ocx=r.choice([0, 0, 3])))
        await tb.write(A_BRK, brk_w(moe=1, aoe=1, bkq=rb(r), dtg=r.choice([0, 1])))
        await tb.write(A_IEN, r.getrandbits(15))
        await tb.write(A_CNT, arr // 2)
        await tb.write(A_CTRL, ctrl_w(cen=1, cms=r.choice([0, 0, 1, 3]), fdiv=r.randint(0, 1),
                                      arpe=rb(r), urs=rb(r), irqm=rb(r), uifr=rb(r)))

        async def wsmc():
            await tb.write(A_SMC, (tb.m.smc & ~0x600) | (r.randint(0, 3) << 9))

        async def wevt():
            await tb.write(A_EVT, r.choice([1 << 8, 1 << 9, 0xF, 0xF000]))

        async def wctrl():
            await ctrl_mod(tb, cen=int(r.random() < 0.9), irqm=rb(r), urs=rb(r))

        async def wcnt():
            await tb.write(A_CNT, r.randint(0, tb.m.arr_a if tb.m.arr_a < 60 else 60))

        await run(tb, 600, [(15, idle), (2, wstat), (1, wsmc), (1, wevt), (1, wctrl),
                            (1, rd), (1, wcnt), (1, wien)])


@cocotb.test()
async def test_capture(dut):
    tb = await setup_tb(dut, 505)
    r = tb.rng
    idle, wstat, wien, rd = common_actions(tb)
    tb.idle_list = list(IDLE_DEFAULT) + [A_CAPS] * 6 + list(A_CCR) * 2

    def rand_chan():
        if r.random() < 0.75:
            return ccmr_w(cce=int(r.random() < 0.85), ccs=1, ics=r.randint(0, 3),
                          edge=r.randint(1, 3), icpsc=r.choice([0, 0, 1, 2, 3]),
                          icf=r.randint(0, 3), ovw=rb(r), crs=int(r.random() < 0.1))
        return ccmr_w(cce=1, ocm=r.choice([3, 6, 7]), icf=r.randint(0, 3))

    for rnd in range(8):
        tb.capmode = "rand"
        tb.capmask = 0xF
        tb.capp = r.choice([0.05, 0.15, 0.3])
        await tb.write(A_CTRL, 0)
        await tb.write(A_STAT, 0x7FFF)
        await tb.write(A_SMC, smc_w(tsel=r.randint(0, 3), tinv=rb(r), tbe=rb(r)))
        await tb.write(A_PSC, r.choice([0, 0, 1]))
        arr = r.randint(20, 200)
        await tb.write(A_ARR, arr)
        await tb.write(A_RCR, 0)
        for n in range(4):
            await tb.write(A_CCR[n], r.randint(0, arr))
            await tb.write(A_CCMR[n], rand_chan())
        await tb.write(A_BRK, brk_w(moe=1))
        await tb.write(A_IEN, r.getrandbits(15))
        await tb.write(A_CTRL, ctrl_w(cen=1, cms=r.choice([0, 0, 0, 1]), fdiv=r.randint(0, 2),
                                      irqm=rb(r), uifr=rb(r), urs=rb(r)))

        async def rccr():
            await tb.read(A_CCR[r.randrange(4)], hold=r.choice([1, 1, 1, 2]))

        async def rcaps():
            await tb.read(A_CAPS)

        async def wevt():
            await tb.write(A_EVT, r.getrandbits(4) | (r.getrandbits(4) << 12 if r.random() < 0.2 else 0))

        async def wccr():
            await tb.write(A_CCR[r.randrange(4)], r.getrandbits(32))

        async def wchan():
            await tb.write(A_CCMR[r.randrange(4)], rand_chan())

        await run(tb, 600, [(8, idle), (5, rccr), (2, rcaps), (2, wevt), (1, wccr),
                            (2, wstat), (1, wchan), (1, wien), (1, rd)])


@cocotb.test()
async def test_slave_modes(dut):
    tb = await setup_tb(dut, 606)
    r = tb.rng
    idle, wstat, wien, rd = common_actions(tb)
    for rnd in range(8):
        tb.capmode = "rand"
        tb.capmask = 0xF
        tb.capp = r.choice([0.03, 0.1])
        await tb.write(A_CTRL, 0)
        await tb.write(A_STAT, 0x7FFF)
        await tb.write(A_SMC, smc_w(sms=r.randint(1, 5), tsel=r.randint(0, 3), tinv=rb(r),
                                    tps=r.randint(0, 2), tbe=rb(r)))
        await tb.write(A_PSC, r.choice([0, 0, 1]))
        arr = r.randint(5, 30)
        await tb.write(A_ARR, arr)
        await tb.write(A_RCR, r.choice([0, 0, 1]))
        for n in range(4):
            await tb.write(A_CCR[n], r.randint(0, arr))
            if n == 3 and r.random() < 0.5:
                await tb.write(A_CCMR[n], ccmr_w(cce=1, ccs=1, ics=2, edge=r.randint(1, 3),
                                                 icf=r.randint(0, 2), crs=rb(r)))
            else:
                await tb.write(A_CCMR[n], ccmr_w(cce=1, pol=rb(r), ocm=r.choice(OCMS),
                                                 occe=int(r.random() < 0.3),
                                                 icf=r.randint(0, 2)))
        await tb.write(A_BRK, brk_w(moe=1, aoe=1, dtg=r.choice([0, 1, 2])))
        await tb.write(A_IEN, r.getrandbits(15))
        await tb.write(A_CTRL, ctrl_w(cen=rb(r), opm=int(r.random() < 0.3), dr=rb(r),
                                      fdiv=r.randint(0, 1), irqm=rb(r), urs=rb(r)))

        async def wtg():
            await tb.write(A_EVT, 1 << 9)

        async def wctrl():
            await ctrl_mod(tb, cen=rb(r), opm=int(r.random() < 0.3), irqm=rb(r))

        async def wsmc():
            await tb.write(A_SMC, smc_w(sms=r.randint(0, 5), tsel=r.randint(0, 3), tinv=rb(r),
                                        tps=r.randint(0, 3), tbe=rb(r)))

        await run(tb, 600, [(12, idle), (2, wtg), (2, wctrl), (2, wstat), (1, wsmc),
                            (1, rd), (1, wien)])


async def cfg_protect(tb):
    r = tb.rng
    tb.capmode = "rand"
    tb.capmask = 0xF
    tb.capp = 0.02
    await tb.write(A_CTRL, 0)
    await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_PSC, r.choice([0, 0, 1]))
    arr = r.randint(6, 20)
    await tb.write(A_ARR, arr)
    for n in range(4):
        await tb.write(A_CCR[n], r.randint(0, arr))
        await tb.write(A_CCMR[n], ccmr_w(cce=int(r.random() < 0.9), pol=rb(r),
                                         ocm=r.choice([3, 6, 7, 6, 7]),
                                         ocx=r.randint(0, 3), icf=r.randint(0, 3)))
    await tb.write(A_BRK, brk_w(bke=rb(r), bkp=rb(r), aoe=rb(r), moe=1, ois=r.getrandbits(4),
                                dtg=r.randint(0, 7), bkb=r.randint(0, 6), rsd=r.randint(0, 3),
                                bkh=int(r.random() < 0.3)))
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_CTRL, ctrl_w(cen=1, cms=r.choice([0, 0, 1]), ocpe=rb(r), irqm=rb(r)))


@cocotb.test()
async def test_protection(dut):
    tb = await setup_tb(dut, 707)
    r = tb.rng
    idle, wstat, wien, rd = common_actions(tb)
    tb.idle_list = list(IDLE_DEFAULT) + [A_BRK] * 4 + [A_STAT] * 2

    async def wbrk():
        x = tb.m.brk ^ (1 << r.choice([0, 1, 2, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 16, 17,
                                         18, 19, 22]))
        if r.random() < 0.7:
            x |= 8
        await tb.write(A_BRK, x)

    async def wbg():
        await tb.write(A_EVT, 1 << 10)

    async def wclr():
        await tb.write(A_STAT, 1 << 10)

    async def wlock():
        await tb.write(A_BRK, (tb.m.brk & ~0x300) | (r.randint(1, 3) << 8) | 8)

    async def wccmr():
        n = r.randrange(4)
        x = tb.m.ccmr[n] ^ (1 << r.choice([0, 2, 3, 4, 5, 6, 7, 8, 9, 21]))
        await tb.write(A_CCMR[n], x)

    async def wwdg():
        await tb.write(A_WDG, wdg_w(wde=0, wds=r.randint(0, 3), wdv=r.randint(0, 7)))

    async def wctrl():
        await ctrl_mod(tb, cen=1, ocpe=rb(r))

    async def wug():
        await tb.write(A_EVT, 1 << 8)

    async def areset():
        await tb.async_reset()
        await cfg_protect(tb)

    for rnd in range(3):
        await cfg_protect(tb)
        await run(tb, 1300, [(10, idle), (2, wbrk), (1, wbg), (2, wclr), (1, wstat),
                             (0.4, wlock), (1.5, wccmr), (0.5, wwdg), (1, wctrl), (1, wug),
                             (1, rd), (0.5, wien), (0.15, areset)])
        await tb.async_reset()


@cocotb.test()
async def test_watchdog(dut):
    tb = await setup_tb(dut, 808)
    r = tb.rng
    idle, wstat, wien, rd = common_actions(tb)
    for rnd in range(6):
        tb.capmode = "rand"
        tb.capmask = 0xF
        tb.capp = r.choice([0.005, 0.02])
        await tb.write(A_CTRL, 0)
        await tb.write(A_STAT, 0x7FFF)
        await tb.write(A_SMC, smc_w(tsel=r.randint(0, 3), tbe=rb(r)))
        await tb.write(A_PSC, r.choice([0, 3, 10, 30]))
        await tb.write(A_ARR, r.randint(5, 50))
        await tb.write(A_CCMR[0], ccmr_w(cce=1, ccs=1, edge=3, icf=1, ovw=rb(r)))
        for n in (1, 2, 3):
            await tb.write(A_CCR[n], r.randint(0, 5))
            await tb.write(A_CCMR[n], ccmr_w(cce=1, ocm=r.choice([6, 7, 3])))
        await tb.write(A_BRK, brk_w(moe=1, aoe=rb(r), bkw=rb(r)))
        await tb.write(A_WDG, wdg_w(wde=1, wds=r.randint(0, 3),
                                    wdv=r.choice([0, 1, 2, 5, 10, 30])))
        await tb.write(A_IEN, r.getrandbits(15))
        await tb.write(A_CTRL, ctrl_w(cen=1, fdiv=r.randint(0, 3), irqm=rb(r)))

        async def lidle():
            await tb.idle(r.randint(1, 25))

        async def wwdg():
            await tb.write(A_WDG, wdg_w(wde=int(r.random() < 0.9), wds=r.randint(0, 3),
                                        wdv=r.choice([0, 1, 2, 5, 10, 30, 1023])))

        async def wctrl():
            await ctrl_mod(tb, cen=rb(r), fdiv=r.randint(0, 3))

        async def rccr():
            await tb.read(A_CCR[0])

        await run(tb, 600, [(10, lidle), (1, wwdg), (2, wstat), (1, wctrl), (1, rd),
                            (1, rccr)])


@cocotb.test()
async def test_async_reset(dut):
    tb = await setup_tb(dut, 909)
    r = tb.rng
    for rnd in range(5):
        await cfg_timebase(tb, rnd % 2 == 1)
        await tb.write(A_IEN, 0x7FFF)
        await run(tb, 150, timebase_actions(tb, rnd % 2 == 1))
        await tb.async_reset()
        await tb.idle(5)
        for a in range(0, 0x5C, 4):
            await tb.read(a)


@cocotb.test()
async def test_chaos(dut):
    tb = await setup_tb(dut, 1001)
    r = tb.rng
    tb.capmode = "rand"
    tb.capmask = 0xF
    tb.capp = 0.05
    idle, wstat, wien, rd = common_actions(tb)
    regs = [A_CTRL, A_IEN, A_CNT, A_PSC, A_ARR, A_RCR, A_SMC, A_BRK, A_WDG, A_EVT, A_STAT,
            A_MIS, A_MON, A_CAPS, 0x58, 0x7FC] + list(A_CCMR) * 2 + list(A_CCR) * 2

    async def wrand():
        a = r.choice(regs)
        v = r.getrandbits(32) & r.choice([0xF, 0x3F, 0xFF, 0xFFFF, 0x7FFFFF, M32])
        if a == A_BRK and r.random() < 0.8:
            v &= ~0x300
        if a in (A_PSC, A_ARR, A_CNT) and r.random() < 0.8:
            v &= 0x1F
        await tb.write(a, v, hold=r.choice([1, 1, 1, 2]))

    async def odd():
        a = r.choice(regs)
        v = r.getrandbits(32)
        ps, pe = r.choice(((0, 1), (1, 0), (1, 1)))
        await tb.tick(ps, pe, rb(r), a, v)

    async def capchg():
        tb.capp = r.choice([0.0, 0.02, 0.1, 0.3])

    for rnd in range(3):
        await run(tb, 1500, [(6, idle), (6, wrand), (2, odd), (2, rd), (1, wstat), (0.3, capchg)])
        await tb.async_reset()
