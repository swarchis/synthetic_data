from random import Random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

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

ALL_ADDRS = list(range(0, 0x58, 4)) + [0x58, 0x5C, 0x100, 0xFFC]
OBS_ADDRS = list(range(0, 0x58, 4)) + [0x58, 0xFFC]
GRAY = ((0, 0), (1, 0), (1, 1), (0, 1))


# --------------------------------------------------------------------------
# Reference model
# --------------------------------------------------------------------------
class Model:
    def reset(self):
        self.cen = 0
        self.opm = 0
        self.dir = 0
        self.cms = 0
        self.arpe = 0
        self.udis = 0
        self.urs = 0
        self.fdiv = 0
        self.ocpe = 0
        self.ldm = 0
        self.ldok = 0
        self.irqm = 0
        self.uifr = 0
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
        self.ent = [[0, 0, 0, 0] for _ in range(4)]
        self.etag = [[0, 0, 0, 0] for _ in range(4)]
        self.wtag = [[0, 0, 0, 0] for _ in range(4)]
        self.wp = [0, 0, 0, 0]
        self.rp = [0, 0, 0, 0]
        self.lvl = [0, 0, 0, 0]
        self.prdata = 0
        self.pwm = 0
        self.irq = 0

    def ctrl(self):
        return (self.cen | (self.opm << 1) | (self.dir << 2) | (self.cms << 3)
                | (self.arpe << 5) | (self.udis << 6) | (self.urs << 7)
                | (self.fdiv << 8) | (self.ocpe << 10) | (self.ldm << 11)
                | (self.ldok << 12) | (self.irqm << 13) | (self.uifr << 14))

    def lock(self):
        return (self.brk >> 8) & 3

    def trgl(self):
        s = self.smc
        return self.flt[(s >> 4) & 3] ^ ((s >> 3) & 1)

    def mref(self, n):
        return self.ref[n] & (1 - self.ocl[n])

    def read_val(self, idx):
        if idx == 0:
            return self.ctrl()
        if idx == 1:
            return self.stat
        if idx == 2:
            return self.ien
        if idx == 3:
            return self.stat & self.ien
        if idx == 5:
            if self.uifr:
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
                v |= (self.flt[n] << n) | (self.mref(n) << (4 + n))
            return v | (self.trgl() << 8)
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
        acc = psel == 1 and pen == 1
        W = idx if (acc and pwr == 1) else -1
        R = idx if (acc and pwr == 0) else -1
        d = pwdata & M32
        evt = d if W == 4 else 0
        prd = self.read_val(idx)

        s = self.smc
        sms = s & 7
        tinv = (s >> 3) & 1
        tsel = (s >> 4) & 3
        tps = (s >> 6) & 3
        tbe = (s >> 8) & 1
        encm = (s >> 9) & 3
        b = self.brk
        bke = b & 1
        bkp = (b >> 1) & 1
        aoe = (b >> 2) & 1
        moe = (b >> 3) & 1
        ois = (b >> 4) & 15
        lock = (b >> 8) & 3
        dtg = (b >> 10) & 15
        bkb = (b >> 14) & 15
        rsd = (b >> 18) & 3
        bkq = (b >> 20) & 1
        bkw = (b >> 21) & 1
        bkh = (b >> 22) & 1
        wde = self.wdg & 1
        wds = (self.wdg >> 1) & 3
        wdv = (self.wdg >> 3) & 0x3FF
        cc = self.ccmr
        ccs = [(c >> 1) & 1 for c in cc]
        cce = [c & 1 for c in cc]
        flt = self.flt
        cms = self.cms
        dirr = self.dir

        # input conditioning
        stick = (self.fdc & ((1 << self.fdiv) - 1)) == 0
        n_flt = list(flt)
        n_fcnt = list(self.fcnt)
        if stick:
            for n in range(4):
                icf = (cc[n] >> 16) & 15
                if self.syn[n] == flt[n]:
                    n_fcnt[n] = 0
                elif self.fcnt[n] >= icf:
                    n_flt[n] = self.syn[n]
                    n_fcnt[n] = 0
                else:
                    n_fcnt[n] = self.fcnt[n] + 1

        # trigger
        trgl = flt[tsel] ^ tinv
        tedge = (trgl == 1 and self.tprev == 0) or (tbe == 1 and trgl == 0 and self.tprev == 1)
        tm = (1 << tps) - 1
        trig_ev = (tedge and (self.tpc & tm) == tm) or ((evt >> 9) & 1) == 1

        # quadrature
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
        encmode = sms >= 6
        enc_err = bool(qerr and encmode and encm != 3)

        if sms == 2:
            clk = trgl == 1
        elif sms == 5:
            clk = bool(trig_ev)
        elif sms >= 6:
            clk = bool(estep)
        else:
            clk = True
        tick = self.cen == 1 and clk and self.pcnt == self.psc_a
        D = edir if encmode else dirr
        ovf = tick and D == 0 and self.cnt == self.arr_a
        unf = tick and D == 1 and self.cnt == 0
        ou = ovf or unf
        Mv = (1 - D) if (ou and cms != 0) else D
        pend = ou and self.rcnt == 0
        swupd = ((evt >> 8) & 1) == 1

        mref = [self.mref(n) for n in range(4)]
        X = [0, 0, 0, 0]
        se = [False] * 4
        armed = [False] * 4
        cap_ev = [False] * 4
        for n in range(4):
            c = cc[n]
            m = PAIR[n]
            ics = (c >> 10) & 3
            if ics == 0:
                x = flt[n]
            elif ics == 1:
                x = flt[m]
            elif ics == 2:
                x = trgl
            else:
                x = mref[m]
            X[n] = x
            p = self.prev[n]
            se[n] = ((x == 1 and p == 0 and ((c >> 12) & 1) == 1)
                     or (x == 0 and p == 1 and ((c >> 13) & 1) == 1))
            armed[n] = cce[n] == 1 and ccs[n] == 1
            pm = (1 << ((c >> 14) & 3)) - 1
            pin = armed[n] and se[n] and (self.evc[n] & pm) == pm
            sw = ((evt >> n) & 1) == 1 and ccs[n] == 1
            cap_ev[n] = bool(pin or sw)
        cap_restart = False
        for n in range(4):
            if cap_ev[n] and ((cc[n] >> 22) & 1) == 1:
                cap_restart = True
        restart = swupd or cap_restart or (trig_ev and sms in (1, 4, 7))
        upd = bool((pend or restart) and self.udis == 0)
        load = upd and (self.ldm == 0 or self.ldok == 1)

        # watchdog
        if wds == 0:
            act = bool(tedge)
        elif wds == 1:
            act = bool(qstep)
        elif wds == 2:
            act = any(cap_ev)
        else:
            act = bool(tick)
        wd_to = stick and wde == 1 and (not act) and self.wdc == wdv
        if wde == 0 or act:
            n_wdc = 0
        elif stick:
            n_wdc = 0 if self.wdc == wdv else (self.wdc + 1) & 0x3FF
        else:
            n_wdc = self.wdc

        bif = (self.stat >> 10) & 1
        brk_ev = bool((bke == 1 and flt[3] != bkp and self.blc == 0)
                      or ((evt >> 10) & 1) == 1
                      or (bkq == 1 and enc_err)
                      or (bkw == 1 and wd_to))

        # CTRL
        wctrl = W == 0
        if wctrl:
            n_opm = (d >> 1) & 1
            n_cms = (d >> 3) & 3
            n_arpe = (d >> 5) & 1
            n_udis = (d >> 6) & 1
            n_urs = (d >> 7) & 1
            n_fdiv = (d >> 8) & 3
            n_ocpe = (d >> 10) & 1
            n_ldm = (d >> 11) & 1
            n_irqm = (d >> 13) & 1
            n_uifr = (d >> 14) & 1
            n_ldok = (d >> 12) & 1
        else:
            n_opm = self.opm
            n_cms = self.cms
            n_arpe = self.arpe
            n_udis = self.udis
            n_urs = self.urs
            n_fdiv = self.fdiv
            n_ocpe = self.ocpe
            n_ldm = self.ldm
            n_irqm = self.irqm
            n_uifr = self.uifr
            n_ldok = 0 if upd else self.ldok
        if wctrl:
            n_cen = d & 1
        elif brk_ev and bkh == 1:
            n_cen = 0
        elif trig_ev and sms in (3, 4):
            n_cen = 1
        elif upd and self.opm == 1:
            n_cen = 0
        else:
            n_cen = self.cen
        if wctrl and cms == 0 and not encmode:
            n_dir = (d >> 2) & 1
        elif estep and encmode:
            n_dir = edir
        elif restart and cms != 0:
            n_dir = 0
        elif ou and cms != 0:
            n_dir = 1 - dirr
        else:
            n_dir = dirr

        # time base
        if restart:
            n_pcnt = 0
        elif clk and self.cen == 1:
            n_pcnt = 0 if self.pcnt == self.psc_a else (self.pcnt + 1) & 0xFFFF
        else:
            n_pcnt = self.pcnt
        n_psc_a = self.psc if load else self.psc_a
        if W == 7 and self.arpe == 0:
            n_arr_a = d
        elif load and self.arpe == 1:
            n_arr_a = self.arr
        else:
            n_arr_a = self.arr_a
        rld = self.arr if (load and self.arpe == 1) else self.arr_a
        if restart:
            n_rcnt = self.rcr
        elif ou:
            n_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1
        else:
            n_rcnt = self.rcnt
        if W == 5:
            n_cnt = d
        elif restart:
            n_cnt = 0 if (cms != 0 or dirr == 0) else rld
        elif tick:
            if D == 0:
                if self.cnt == self.arr_a:
                    n_cnt = 0 if cms == 0 else (self.cnt - 1) & M32
                else:
                    n_cnt = (self.cnt + 1) & M32
            else:
                if self.cnt == 0:
                    n_cnt = rld if cms == 0 else 1
                else:
                    n_cnt = self.cnt - 1
        else:
            n_cnt = self.cnt

        # channels (compare side)
        setf = 0
        clrf = 0
        pef = False
        n_ccr_a = list(self.ccr_a)
        n_ocm_a = list(self.ocm_a)
        n_pol_a = list(self.pol_a)
        n_ref = list(self.ref)
        n_ocl = list(self.ocl)
        n_dtc = list(self.dtc)
        pwm = 0
        ocpe = self.ocpe
        for n in range(4):
            c = cc[n]
            m = PAIR[n]
            if ((c >> 7) & 1) == 1 and Mv == 1:
                cv = self.ccr_a[m]
            else:
                cv = self.ccr_a[n]
            match = tick and ccs[n] == 0 and self.cnt == cv
            if match and (cms == 0 or cms == 3 or (cms == 1 and Mv == 1) or (cms == 2 and Mv == 0)):
                setf |= 1 << n
            forced = ((evt >> (12 + n)) & 1) == 1 and ccs[n] == 0
            refev = match or forced
            ccpe = (c >> 3) & 1
            if W == 16 + n and ccs[n] == 0 and ccpe == 0:
                n_ccr_a[n] = d
            elif load and ccs[n] == 0 and ccpe == 1:
                n_ccr_a[n] = self.ent[n][0]
            if W == 12 + n and ocpe == 0 and lock != 3:
                n_ocm_a[n] = (d >> 4) & 7
            elif load and ocpe == 1:
                n_ocm_a[n] = (c >> 4) & 7
            if W == 12 + n and ocpe == 0 and lock < 2:
                n_pol_a[n] = (d >> 2) & 1
            elif load and ocpe == 1:
                n_pol_a[n] = (c >> 2) & 1
            if ccs[n] == 0:
                o = self.ocm_a[n]
                rf = self.ref[n]
                if o == 1:
                    if refev:
                        rf = 1
                elif o == 2:
                    if refev:
                        rf = 0
                elif o == 3:
                    if refev:
                        rf = 1 - rf
                elif o == 4:
                    rf = 0
                elif o == 5:
                    rf = 1
                elif o >= 6:
                    pv = -1
                    if restart:
                        pv = 1 if (cms != 0 or dirr == 0) else 0
                    elif ou and cms == 0:
                        pv = 1 - D
                    elif refev:
                        pv = Mv
                    if pv >= 0:
                        rf = pv if o == 6 else 1 - pv
                n_ref[n] = rf
            occe = (c >> 21) & 1
            if occe == 0:
                n_ocl[n] = 0
            elif trgl == 1:
                n_ocl[n] = 1
            elif upd:
                n_ocl[n] = 0
            ocx = (c >> 8) & 3
            if ocx == 0:
                out = mref[n]
            elif ocx == 1:
                out = mref[n] & mref[m]
            elif ocx == 2:
                out = mref[n] | mref[m]
            else:
                out = 1 - mref[m]
            if out == 0:
                n_dtc[n] = 0
            elif self.dtc[n] < dtg:
                n_dtc[n] = self.dtc[n] + 1
            if cce[n] == 0 or ccs[n] == 1:
                pb = 0
            elif moe == 0 and self.ofc < dtg:
                pb = self.pol_a[n]
            elif moe == 0:
                pb = (ois >> n) & 1
            elif out == 1 and self.dtc[n] >= dtg:
                pb = 1 - self.pol_a[n]
            else:
                pb = self.pol_a[n]
            pwm |= pb << n

        if moe == 1:
            n_ofc = 0
        elif self.ofc < dtg:
            n_ofc = self.ofc + 1
        else:
            n_ofc = self.ofc

        # protection
        if upd:
            n_blc = bkb
        elif self.blc != 0:
            n_blc = self.blc - 1
        else:
            n_blc = 0
        if brk_ev:
            n_moe = 0
        elif W == 11 and bif == 0:
            n_moe = (d >> 3) & 1
        elif upd and aoe == 1 and bif == 0 and self.rsc == 0:
            n_moe = 1
        else:
            n_moe = moe
        if brk_ev:
            n_rsc = rsd
        elif upd and self.rsc != 0:
            n_rsc = self.rsc - 1
        else:
            n_rsc = self.rsc
        BRKM = 0x7FFFF7
        bf = b & BRKM
        if W == 11:
            if lock == 0:
                bf = d & BRKM
            elif ((d ^ b) & BRKM) != 0:
                pef = True
        n_brk = bf | (n_moe << 3)
        n_wdg = self.wdg
        if W == 21:
            if lock == 0:
                n_wdg = d & 0x1FFF
            elif ((d ^ self.wdg) & 0x1FFF) != 0:
                pef = True
        prot = (0x4 if lock >= 2 else 0) | (0x3F8 if lock == 3 else 0)
        n_ccmr = list(cc)
        for n in range(4):
            if W == 12 + n:
                n_ccmr[n] = (d & 0x7FFFFF & ~prot) | (cc[n] & prot)
                if ((d ^ cc[n]) & prot) != 0:
                    pef = True
            if W == 16 + n and ccs[n] == 1:
                pef = True

        # capture FIFO
        n_ent = [list(e) for e in self.ent]
        n_etag = [list(e) for e in self.etag]
        n_wtag = [list(e) for e in self.wtag]
        n_wp = list(self.wp)
        n_rp = list(self.rp)
        n_lvl = list(self.lvl)
        n_wrl = list(self.wrl)
        n_evc = list(self.evc)
        n_prev = list(self.prev)
        for n in range(4):
            c = cc[n]
            lv = self.lvl[n]
            pop = R == 16 + n and ccs[n] == 1 and lv != 0
            if R == 16 + n and ccs[n] == 1 and lv <= 1:
                clrf |= 1 << n
            ovw = (c >> 20) & 1
            ce = cap_ev[n]
            if ce:
                setf |= 1 << n
            stored = ce and (lv < 4 or ovw == 1)
            lost = ce and lv == 4 and ovw == 0
            drop = ce and lv == 4 and ovw == 1 and not pop
            if lost or drop:
                setf |= 1 << (4 + n)
            if stored:
                wpi = self.wp[n]
                n_ent[n][wpi] = self.cnt
                n_etag[n][wpi] = X[n]
                n_wtag[n][wpi] = self.wrl[n]
            if W == 16 + n and ccs[n] == 0:
                n_ent[n][0] = d
            if ccs[n] == 0:
                n_wp[n] = 0
                n_rp[n] = 0
                n_lvl[n] = 0
            else:
                n_wp[n] = (self.wp[n] + (1 if stored else 0)) & 3
                n_rp[n] = (self.rp[n] + (1 if (pop or drop) else 0)) & 3
                if stored and lv < 4 and not pop:
                    n_lvl[n] = lv + 1
                elif pop and not stored:
                    n_lvl[n] = lv - 1
                else:
                    n_lvl[n] = lv
            if ou:
                n_wrl[n] = 1
            elif ce:
                n_wrl[n] = 0
            if not armed[n]:
                n_evc[n] = 0
            elif se[n]:
                n_evc[n] = (self.evc[n] + 1) & 7
            n_prev[n] = X[n]
            if (evt >> n) & 1:
                setf |= 1 << n

        # flags
        if upd and (pend or self.urs == 0):
            setf |= 1 << 8
        if trig_ev:
            setf |= 1 << 9
        if brk_ev:
            setf |= 1 << 10
        if enc_err:
            setf |= 1 << 11
        if estep and encmode and edir != dirr:
            setf |= 1 << 12
        if wd_to:
            setf |= 1 << 13
        if pef:
            setf |= 1 << 14
        if W == 1:
            clrf |= d & 0x7FFF
        n_stat = ((self.stat & ~clrf) | setf) & 0x7FFF
        if self.irqm == 0:
            n_irq = 1 if (self.stat & self.ien) != 0 else 0
        else:
            n_irq = 1 if (setf & self.ien) != 0 else 0

        # plain registers
        n_ien = (d & 0x7FFF) if W == 2 else self.ien
        n_psc = (d & 0xFFFF) if W == 6 else self.psc
        n_arr = d if W == 7 else self.arr
        n_rcr = (d & 0xFF) if W == 8 else self.rcr
        n_smc = (d & 0x7FF) if W == 10 else self.smc

        # commit
        self.cen = n_cen
        self.opm = n_opm
        self.dir = n_dir
        self.cms = n_cms
        self.arpe = n_arpe
        self.udis = n_udis
        self.urs = n_urs
        self.fdiv = n_fdiv
        self.ocpe = n_ocpe
        self.ldm = n_ldm
        self.ldok = n_ldok
        self.irqm = n_irqm
        self.uifr = n_uifr
        self.stat = n_stat
        self.ien = n_ien
        self.cnt = n_cnt
        self.psc = n_psc
        self.arr = n_arr
        self.rcr = n_rcr
        self.smc = n_smc
        self.brk = n_brk
        self.ccmr = n_ccmr
        self.wdg = n_wdg
        self.wdc = n_wdc
        self.psc_a = n_psc_a
        self.pcnt = n_pcnt
        self.arr_a = n_arr_a
        self.rcnt = n_rcnt
        self.ccr_a = n_ccr_a
        self.ocm_a = n_ocm_a
        self.pol_a = n_pol_a
        self.ref = n_ref
        self.ocl = n_ocl
        self.dtc = n_dtc
        self.ofc = n_ofc
        self.blc = n_blc
        self.rsc = n_rsc
        self.syn = list(self.s1)
        self.s1 = [(cap >> n) & 1 for n in range(4)]
        self.flt = n_flt
        self.fcnt = n_fcnt
        self.fdc = (self.fdc + 1) & 7
        self.tprev = trgl
        if tedge:
            self.tpc = (self.tpc + 1) & 7
        self.qap = flt[0]
        self.qbp = flt[1]
        self.prev = n_prev
        self.evc = n_evc
        self.wrl = n_wrl
        self.ent = n_ent
        self.etag = n_etag
        self.wtag = n_wtag
        self.wp = n_wp
        self.rp = n_rp
        self.lvl = n_lvl
        self.prdata = prd
        self.pwm = pwm
        self.irq = n_irq


# --------------------------------------------------------------------------
# Testbench
# --------------------------------------------------------------------------
class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rnd = Random(seed)
        self.cap = 0
        self.cap_fn = None
        self.cyc = 0
        self.last = None
        self.qs = 0
        self.qrate = 0.15
        self.qbias = 0.6

    async def start(self):
        dut = self.dut
        cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 0
        dut.PWDATA.value = 0
        dut.cap_i.value = 0
        dut.PRESETn.value = 0
        for _ in range(3):
            await FallingEdge(dut.PCLK)
        dut.PRESETn.value = 1
        self.m.reset()
        self.cap = 0
        self.check()

    def check(self):
        d = self.dut
        m = self.m
        prd = int(d.PRDATA.value)
        pwm = int(d.pwm_o.value)
        irq = int(d.IRQ.value)
        rdy = int(d.PREADY.value)
        if prd != m.prdata or pwm != m.pwm or irq != m.irq or rdy != 1:
            raise AssertionError(
                f"cycle {self.cyc} last(psel,pen,pwr,addr,data,cap)={self.last}: "
                f"PRDATA got {prd:#010x} exp {m.prdata:#010x}; pwm_o got {pwm:#x} exp {m.pwm:#x}; "
                f"IRQ got {irq} exp {m.irq}; PREADY {rdy}")

    async def cycle(self, psel, pen, pwr, addr, data):
        if self.cap_fn is not None:
            self.cap = self.cap_fn(self) & 0xF
        d = self.dut
        addr &= M32
        data &= M32
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.cap_i.value = self.cap
        self.m.step(psel, pen, pwr, addr, data, self.cap)
        self.last = (psel, pen, pwr, hex(addr), hex(data), self.cap)
        await FallingEdge(d.PCLK)
        self.cyc += 1
        self.check()

    def aliased(self, addr):
        r = self.rnd
        if r.random() < 0.3:
            addr |= (r.getrandbits(20) << 12) | r.randrange(4)
        return addr

    async def write(self, addr, data, setup=None):
        r = self.rnd
        if ((addr >> 2) & 0x3FF) == 11 and self.m.lock() != 0:
            data = (data & ~0x300) | (self.m.lock() << 8)
        a = self.aliased(addr)
        if setup is None:
            setup = r.random() < 0.7
        if setup:
            await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)
        if r.random() < 0.04:
            await self.cycle(1, 1, 1, a, data)

    async def read(self, addr):
        r = self.rnd
        a = self.aliased(addr)
        if r.random() < 0.6:
            await self.cycle(1, 0, 0, a, r.getrandbits(32))
        await self.cycle(1, 1, 0, a, r.getrandbits(32))

    async def idle(self, n=1):
        r = self.rnd
        for _ in range(n):
            a = self.aliased(r.choice(OBS_ADDRS))
            k = r.randrange(4)
            if k == 1:
                ps, pe = 1, 0
            elif k == 2:
                ps, pe = 0, 1
            else:
                ps, pe = 0, 0
            await self.cycle(ps, pe, r.randrange(2), a, r.getrandbits(32))

    async def reset(self):
        dut = self.dut
        r = self.rnd
        dut.PRESETn.value = 0
        await Timer(1, unit="ns")
        self.m.reset()
        self.check()
        for _ in range(3):
            dut.PSEL.value = 1
            dut.PENABLE.value = 1
            dut.PWRITE.value = 1
            dut.PADDR.value = r.choice(OBS_ADDRS)
            dut.PWDATA.value = r.getrandbits(32)
            dut.cap_i.value = r.getrandbits(4)
            await FallingEdge(dut.PCLK)
            self.check()
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.cap_i.value = 0
        self.cap = 0
        self.qs = 0
        dut.PRESETn.value = 1


async def run(tb, ncyc, gen, p_write=0.12, p_read=0.04, read_addrs=None):
    r = tb.rnd
    end = tb.cyc + ncyc
    addrs = read_addrs if read_addrs is not None else OBS_ADDRS
    while tb.cyc < end:
        k = r.random()
        if k < p_write:
            a, dta = gen(tb)
            await tb.write(a, dta)
        elif k < p_write + p_read:
            await tb.read(r.choice(addrs))
        else:
            await tb.idle()


def rb(r, p):
    return 1 if r.random() < p else 0


def toggler(p, mask=0xF):
    def f(tb):
        v = tb.cap
        for n in range(4):
            if (mask >> n) & 1 and tb.rnd.random() < p:
                v ^= 1 << n
        return v
    return f


def enc_cap(tb):
    r = tb.rnd
    if r.random() < tb.qrate:
        if r.random() < 0.06:
            tb.qs = (tb.qs + 2) & 3
        else:
            tb.qs = (tb.qs + (1 if r.random() < tb.qbias else -1)) & 3
    a, b = GRAY[tb.qs]
    hi = tb.cap & 0xC
    if r.random() < 0.02:
        hi ^= 4
    if r.random() < 0.02:
        hi ^= 8
    return a | (b << 1) | hi


def rand_ctrl(r, cen_p=0.9, cms_choices=(0, 0, 0, 1, 2, 3), opm_p=0.1, udis_p=0.08):
    v = (rb(r, cen_p) | (rb(r, opm_p) << 1) | (r.randrange(2) << 2)
         | (r.choice(cms_choices) << 3) | (r.randrange(2) << 5) | (rb(r, udis_p) << 6)
         | (r.randrange(2) << 7) | (r.randrange(4) << 8) | (r.randrange(2) << 10)
         | (rb(r, 0.3) << 11) | (r.randrange(2) << 12) | (r.randrange(2) << 13)
         | (r.randrange(2) << 14))
    if r.random() < 0.2:
        v |= r.getrandbits(17) << 15
    return v


def rand_ccmr_cmp(r):
    return (rb(r, 0.85) | (r.randrange(2) << 2) | (rb(r, 0.4) << 3) | (r.randrange(8) << 4)
            | (rb(r, 0.3) << 7) | (r.choice((0, 0, 1, 2, 3)) << 8) | (r.getrandbits(6) << 10)
            | (r.choice((0, 0, 1, 2)) << 16) | (rb(r, 0.5) << 20) | (rb(r, 0.2) << 21)
            | (rb(r, 0.2) << 22) | ((r.getrandbits(9) << 23) if r.random() < 0.1 else 0))


def rand_ccmr_cap(r):
    ccs = 1 if r.random() < 0.8 else 0
    return (rb(r, 0.85) | (ccs << 1) | (r.randrange(2) << 2) | (r.randrange(2) << 3)
            | (r.randrange(8) << 4) | (rb(r, 0.2) << 7) | (r.randrange(4) << 8)
            | (r.randrange(4) << 10) | (r.randrange(4) << 12) | (r.choice((0, 0, 1, 2, 3)) << 14)
            | (r.choice((0, 0, 1, 2, 4)) << 16) | (rb(r, 0.5) << 20) | (rb(r, 0.1) << 21)
            | (rb(r, 0.1) << 22) | ((r.getrandbits(9) << 23) if r.random() < 0.1 else 0))


def rand_smc(r, sms_choices):
    v = (r.choice(sms_choices) | (rb(r, 0.3) << 3) | (r.randrange(4) << 4)
         | (r.choice((0, 0, 1, 2, 3)) << 6) | (rb(r, 0.3) << 8) | (r.randrange(4) << 9))
    if r.random() < 0.1:
        v |= r.getrandbits(21) << 11
    return v


def simple_brk(r, moe_p=0.85, bkw_p=0.0, bkq_p=0.0):
    return ((rb(r, moe_p) << 3) | (rb(r, 0.5) << 2) | (r.getrandbits(4) << 4)
            | (r.choice((0, 0, 1, 2, 3)) << 10) | (rb(r, bkq_p) << 20) | (rb(r, bkw_p) << 21)
            | (rb(r, 0.2) << 22))


def full_brk(tb):
    r = tb.rnd
    m = tb.m
    v = (rb(r, 0.6) | (r.randrange(2) << 1) | (rb(r, 0.5) << 2) | (rb(r, 0.7) << 3)
         | (r.getrandbits(4) << 4) | (r.choice((0, 0, 1, 2, 3, 4)) << 10)
         | (r.choice((0, 0, 1, 3, 7)) << 14) | (r.randrange(4) << 18) | (rb(r, 0.2) << 20)
         | (rb(r, 0.3) << 21) | (rb(r, 0.3) << 22))
    lk = m.lock()
    if lk == 0:
        lk = r.choice((1, 2, 3)) if r.random() < 0.06 else 0
    else:
        if r.random() < 0.3:
            v = (m.brk & 0x7FFFF7) | (r.randrange(2) << 3)
    v = (v & ~0x300) | (lk << 8)
    if r.random() < 0.1:
        v |= r.getrandbits(9) << 23
    return v


# --------------------------------------------------------------------------
# Write generators
# --------------------------------------------------------------------------
def gen_timebase(tb):
    r = tb.rnd
    k = r.random()
    if k < 0.18:
        return A_CTRL, rand_ctrl(r)
    if k < 0.28:
        return A_PSC, r.choice((0, 0, 1, 2, 3))
    if k < 0.40:
        return A_ARR, r.choice((r.randrange(1, 12), r.randrange(1, 12), r.randrange(1, 12), 0))
    if k < 0.48:
        return A_RCR, r.randrange(4) | (r.getrandbits(24) << 8 if r.random() < 0.1 else 0)
    if k < 0.56:
        return A_CNT, r.choice((r.randrange(0, 13), r.randrange(0, 13), 0xFFFFFFFF))
    if k < 0.74:
        return A_EVT, 0x100 if r.random() < 0.8 else r.getrandbits(32)
    if k < 0.88:
        return A_STAT, r.getrandbits(32)
    return A_IEN, r.getrandbits(32)


def gen_compare(tb):
    r = tb.rnd
    k = r.random()
    if k < 0.2:
        return A_CCR[r.randrange(4)], r.randrange(0, 13)
    if k < 0.32:
        return A_CCMR[r.randrange(4)], rand_ccmr_cmp(r)
    if k < 0.5:
        return A_EVT, r.choice((0x100, r.getrandbits(4) << 12, r.getrandbits(4),
                                0x100 | (r.getrandbits(4) << 12)))
    if k < 0.6:
        return A_CTRL, rand_ctrl(r, cen_p=0.95, opm_p=0.03)
    if k < 0.7:
        return A_BRK, simple_brk(r)
    if k < 0.78:
        return A_ARR, r.randrange(2, 12)
    if k < 0.85:
        return A_SMC, (r.randrange(4) << 4) | (rb(r, 0.5) << 3)
    if k < 0.93:
        return A_STAT, r.getrandbits(32)
    return A_IEN, r.getrandbits(32)


def gen_capture(tb):
    r = tb.rnd
    k = r.random()
    if k < 0.2:
        return A_CCMR[r.randrange(4)], rand_ccmr_cap(r)
    if k < 0.4:
        v = r.getrandbits(4)
        if r.random() < 0.2:
            v |= 0x100
        return A_EVT, v
    if k < 0.5:
        return A_CCR[r.randrange(4)], r.getrandbits(32)
    if k < 0.6:
        return A_CTRL, rand_ctrl(r, cen_p=0.95, cms_choices=(0, 0, 1), opm_p=0.02)
    if k < 0.7:
        return A_ARR, r.randrange(4, 40)
    if k < 0.75:
        return A_PSC, r.choice((0, 0, 1))
    if k < 0.8:
        return A_SMC, rand_smc(r, (0, 0, 1))
    if k < 0.9:
        return A_STAT, r.getrandbits(32)
    return A_IEN, r.getrandbits(32)


def gen_slave(tb):
    r = tb.rnd
    k = r.random()
    if k < 0.15:
        return A_SMC, rand_smc(r, (0, 1, 2, 3, 4, 5))
    if k < 0.35:
        return A_EVT, r.choice((0x200, 0x200, 0x100, r.getrandbits(16)))
    if k < 0.5:
        return A_CTRL, rand_ctrl(r, cen_p=0.5, opm_p=0.3)
    if k < 0.6:
        return A_ARR, r.randrange(2, 10)
    if k < 0.67:
        return A_PSC, r.choice((0, 0, 1, 2))
    if k < 0.73:
        return A_RCR, r.randrange(3)
    if k < 0.8:
        return A_CCMR[r.randrange(4)], rand_ccmr_cmp(r)
    if k < 0.85:
        return A_CCR[r.randrange(4)], r.randrange(0, 10)
    if k < 0.93:
        return A_STAT, r.getrandbits(32)
    return A_BRK, simple_brk(r)


def gen_encoder(tb):
    r = tb.rnd
    k = r.random()
    if k < 0.15:
        return A_SMC, rand_smc(r, (6, 6, 7, 7, 7, 0, 5))
    if k < 0.3:
        return A_CTRL, rand_ctrl(r, cen_p=0.95, cms_choices=(0, 0, 0, 1), opm_p=0.03)
    if k < 0.4:
        return A_ARR, r.randrange(3, 20)
    if k < 0.47:
        return A_CNT, r.randrange(0, 20)
    if k < 0.57:
        return A_EVT, r.choice((0x100, 0x200, r.getrandbits(16)))
    if k < 0.67:
        return A_STAT, r.getrandbits(32)
    if k < 0.77:
        return A_CCMR[r.randrange(4)], rand_ccmr_cap(r)
    if k < 0.87:
        return A_BRK, simple_brk(r, bkq_p=0.5)
    if k < 0.93:
        return A_IEN, r.getrandbits(32)
    return A_PSC, r.choice((0, 0, 1))


def gen_prot(tb):
    r = tb.rnd
    m = tb.m
    k = r.random()
    if k < 0.25:
        return A_BRK, full_brk(tb)
    if k < 0.4:
        n = r.randrange(4)
        v = rand_ccmr_cmp(r) if r.random() < 0.8 else rand_ccmr_cap(r)
        if r.random() < 0.3:
            v = (v & ~0x3FC) | (m.ccmr[n] & 0x3FC)
        return A_CCMR[n], v
    if k < 0.5:
        v = (rb(r, 0.3) | (r.randrange(4) << 1) | (r.randrange(0, 20) << 3)
             | (r.getrandbits(3) << 13))
        if r.random() < 0.3:
            v = m.wdg | (r.getrandbits(19) << 13)
        return A_WDG, v
    if k < 0.62:
        return A_EVT, r.choice((0x400, 0x100, 0x100, r.getrandbits(16)))
    if k < 0.72:
        return A_CTRL, rand_ctrl(r, cen_p=0.9, opm_p=0.05)
    if k < 0.8:
        return A_CCR[r.randrange(4)], r.randrange(0, 12)
    if k < 0.9:
        return A_STAT, r.getrandbits(32)
    if k < 0.95:
        return A_ARR, r.randrange(2, 12)
    return A_IEN, r.getrandbits(32)


def gen_wdg(tb):
    r = tb.rnd
    k = r.random()
    if k < 0.2:
        v = (rb(r, 0.85) | (r.randrange(4) << 1) | (r.choice((0, 1, 2, 3, 5, 8, 12)) << 3)
             | (r.getrandbits(3) << 13))
        if r.random() < 0.3:
            v |= r.getrandbits(16) << 16
        return A_WDG, v
    if k < 0.3:
        return A_CTRL, rand_ctrl(r, cen_p=0.8, opm_p=0.05)
    if k < 0.4:
        return A_SMC, rand_smc(r, (0, 0, 2, 5, 6))
    if k < 0.5:
        return A_EVT, r.choice((0x200, 0xF, 0x100, r.getrandbits(16)))
    if k < 0.6:
        return A_BRK, simple_brk(r, bkw_p=0.5)
    if k < 0.7:
        return A_CCMR[r.randrange(4)], rand_ccmr_cap(r)
    if k < 0.8:
        return A_STAT, r.getrandbits(32)
    if k < 0.85:
        return A_PSC, r.choice((0, 1, 2))
    if k < 0.9:
        return A_ARR, r.randrange(2, 30)
    return A_IEN, r.getrandbits(32)


def gen_irq(tb):
    r = tb.rnd
    k = r.random()
    if k < 0.25:
        return A_IEN, r.getrandbits(32)
    if k < 0.4:
        return A_CTRL, rand_ctrl(r, cen_p=0.9, opm_p=0.05)
    if k < 0.65:
        return A_EVT, r.getrandbits(16) & 0xF3FF if r.random() < 0.8 else r.getrandbits(16)
    if k < 0.85:
        return A_STAT, r.getrandbits(32)
    if k < 0.92:
        return A_ARR, r.randrange(1, 10)
    return A_CCMR[r.randrange(4)], rand_ccmr_cap(r)


GENS = (gen_timebase, gen_compare, gen_capture, gen_slave, gen_encoder, gen_prot,
        gen_wdg, gen_irq)


def gen_mixed(tb):
    return tb.rnd.choice(GENS)(tb)


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------
@cocotb.test()
async def test_reset_and_registers(dut):
    tb = TB()
    tb.setup(dut, 11)
    await tb.start()
    for a in ALL_ADDRS:
        await tb.cycle(0, 0, 0, a, 0)
    for a in ALL_ADDRS:
        await tb.read(a)
    for v in (0x7FFA, 0, 0x08, 0x0C, 0x04, 0x00, 0x04, 0x80000004, 0):
        await tb.write(A_CTRL, v, setup=True)
        await tb.read(A_CTRL)
    for v in (0xFFFFFFFF, 0, 0xA5A5A5A5, 0x5A5A5A5A, 0x12345678, 0xFFFFFFFE):
        for a in ALL_ADDRS:
            if a == A_BRK and tb.m.lock() == 0:
                await tb.write(a, v & ~0x301)
            else:
                await tb.write(a, v)
            await tb.read(a)
        await tb.idle(10)
    await tb.reset()
    for a in ALL_ADDRS:
        await tb.cycle(0, 0, 0, a, 0)
    # make outputs non-zero, then async reset
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_BRK, 0x8)
    await tb.write(A_CCMR[0], 0x51)
    await tb.write(A_CCMR[2], 0x51)
    await tb.write(A_EVT, 0x1)
    for _ in range(4):
        await tb.cycle(0, 0, 0, A_ARR, 0)
    await tb.reset()
    for a in ALL_ADDRS:
        await tb.cycle(0, 0, 0, a, 0)
    await tb.idle(50)


async def scenario(tb, nsub, ncyc, init, gen, cap_fn=None, p_write=0.12, p_read=0.04,
                   read_addrs=None):
    await tb.start()
    for sub in range(nsub):
        if sub > 0:
            await tb.reset()
        tb.cap_fn = None
        tb.cap = 0
        await init(tb)
        tb.cap_fn = cap_fn
        await run(tb, ncyc, gen, p_write=p_write, p_read=p_read, read_addrs=read_addrs)


async def init_timebase(tb):
    r = tb.rnd
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(2, 12))
    await tb.write(A_PSC, r.choice((0, 0, 1, 2)))
    await tb.write(A_RCR, r.randrange(3))
    await tb.write(A_EVT, 0x100)
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=1.0, opm_p=0.1, udis_p=0.0))


@cocotb.test()
async def test_timebase(dut):
    tb = TB()
    tb.setup(dut, 101)
    await scenario(tb, 6, 1500, init_timebase, gen_timebase)


async def init_compare(tb):
    r = tb.rnd
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(4, 12))
    for n in range(4):
        await tb.write(A_CCR[n], r.randrange(0, 12))
        await tb.write(A_CCMR[n], rand_ccmr_cmp(r))
    await tb.write(A_BRK, simple_brk(r, moe_p=1.0))
    await tb.write(A_EVT, 0x100)
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=1.0, opm_p=0.0, udis_p=0.0))


@cocotb.test()
async def test_compare_pwm(dut):
    tb = TB()
    tb.setup(dut, 202)
    await scenario(tb, 5, 1500, init_compare, gen_compare, cap_fn=toggler(0.04))


async def init_capture(tb):
    r = tb.rnd
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(6, 40))
    for n in range(4):
        await tb.write(A_CCMR[n], rand_ccmr_cap(r))
    await tb.write(A_BRK, simple_brk(r, moe_p=1.0))
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=1.0, cms_choices=(0, 0, 1), opm_p=0.0,
                                     udis_p=0.0))


CAP_READS = list(A_CCR) * 4 + [A_CAPS, A_CAPS, A_STAT, A_MON]


@cocotb.test()
async def test_capture(dut):
    tb = TB()
    tb.setup(dut, 303)
    await scenario(tb, 5, 1500, init_capture, gen_capture, cap_fn=toggler(0.12),
                   p_write=0.1, p_read=0.18, read_addrs=CAP_READS)


async def init_slave(tb):
    r = tb.rnd
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(2, 10))
    await tb.write(A_SMC, rand_smc(r, (1, 2, 3, 4, 5)))
    for n in range(4):
        await tb.write(A_CCMR[n], rand_ccmr_cmp(r))
        await tb.write(A_CCR[n], r.randrange(0, 10))
    await tb.write(A_BRK, simple_brk(r, moe_p=1.0))
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=0.6, opm_p=0.3, udis_p=0.0))


@cocotb.test()
async def test_slave_modes(dut):
    tb = TB()
    tb.setup(dut, 404)
    await scenario(tb, 5, 1500, init_slave, gen_slave, cap_fn=toggler(0.08))


async def init_encoder(tb):
    r = tb.rnd
    tb.qbias = r.choice((0.2, 0.5, 0.8))
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(3, 20))
    await tb.write(A_SMC, rand_smc(r, (6, 7)))
    for n in range(4):
        await tb.write(A_CCMR[n], rand_ccmr_cap(r) & ~(0xF << 16) | (r.choice((0, 0, 1)) << 16))
    await tb.write(A_BRK, simple_brk(r, moe_p=1.0, bkq_p=0.5))
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=1.0, cms_choices=(0, 0, 0, 1), opm_p=0.0,
                                     udis_p=0.0))


@cocotb.test()
async def test_encoder(dut):
    tb = TB()
    tb.setup(dut, 505)
    await scenario(tb, 4, 1500, init_encoder, gen_encoder, cap_fn=enc_cap)


async def init_prot(tb):
    r = tb.rnd
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(3, 12))
    for n in range(4):
        await tb.write(A_CCMR[n], rand_ccmr_cmp(r))
        await tb.write(A_CCR[n], r.randrange(0, 12))
    await tb.write(A_BRK, full_brk(tb))
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=1.0, opm_p=0.0, udis_p=0.0))


@cocotb.test()
async def test_protection(dut):
    tb = TB()
    tb.setup(dut, 606)
    await scenario(tb, 5, 1500, init_prot, gen_prot, cap_fn=toggler(0.05))


async def init_wdg(tb):
    r = tb.rnd
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(2, 30))
    await tb.write(A_WDG, 1 | (r.randrange(4) << 1) | (r.choice((0, 1, 3, 6)) << 3))
    await tb.write(A_BRK, simple_brk(r, moe_p=1.0, bkw_p=0.5))
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=0.8, opm_p=0.0, udis_p=0.0))


@cocotb.test()
async def test_watchdog(dut):
    tb = TB()
    tb.setup(dut, 707)
    await scenario(tb, 4, 1200, init_wdg, gen_wdg, cap_fn=toggler(0.03))


async def init_irq(tb):
    r = tb.rnd
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(2, 10))
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=1.0, opm_p=0.0, udis_p=0.0))


@cocotb.test()
async def test_irq(dut):
    tb = TB()
    tb.setup(dut, 808)
    await scenario(tb, 3, 1000, init_irq, gen_irq, cap_fn=toggler(0.05))


async def init_mixed(tb):
    r = tb.rnd
    await tb.write(A_IEN, r.getrandbits(15))
    await tb.write(A_ARR, r.randrange(3, 16))
    for n in range(4):
        v = rand_ccmr_cmp(r) if r.random() < 0.5 else rand_ccmr_cap(r)
        await tb.write(A_CCMR[n], v)
        await tb.write(A_CCR[n], r.randrange(0, 16))
    await tb.write(A_BRK, simple_brk(r, moe_p=1.0))
    await tb.write(A_CTRL, rand_ctrl(r, cen_p=1.0, opm_p=0.0, udis_p=0.0))


@cocotb.test()
async def test_mixed(dut):
    tb = TB()
    tb.setup(dut, 909)
    await scenario(tb, 3, 2000, init_mixed, gen_mixed, cap_fn=toggler(0.07),
                   p_write=0.14, p_read=0.08)
