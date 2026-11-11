import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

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
A_CAPS = 0x50
A_WDG = 0x54


def A_CCMR(n):
    return 0x30 + 4 * n


def A_CCR(n):
    return 0x40 + 4 * n


def bit(v, i):
    return (v >> i) & 1


def fld(v, lo, w):
    return (v >> lo) & ((1 << w) - 1)


def ccmrv(cce=0, ccs=0, pol=0, ccpe=0, ocm=0, asy=0, ocx=0, ics=0, edge=0,
          icpsc=0, icf=0, ovw=0, occe=0, crs=0):
    return (cce | (ccs << 1) | (pol << 2) | (ccpe << 3) | (ocm << 4) | (asy << 7)
            | (ocx << 8) | (ics << 10) | (edge << 12) | (icpsc << 14) | (icf << 16)
            | (ovw << 20) | (occe << 21) | (crs << 22))


def brkv(bke=0, bkp=0, aoe=0, moe=0, ois=0, lock=0, dtg=0, bkb=0, rsd=0,
         bkq=0, bkw=0, bkh=0):
    return (bke | (bkp << 1) | (aoe << 2) | (moe << 3) | (ois << 4) | (lock << 8)
            | (dtg << 10) | (bkb << 14) | (rsd << 18) | (bkq << 20) | (bkw << 21)
            | (bkh << 22))


def ctrlv(cen=0, opm=0, dn=0, cms=0, arpe=0, udis=0, urs=0, fdiv=0, ocpe=0,
          ldm=0, ldok=0, irqm=0, uifr=0):
    return (cen | (opm << 1) | (dn << 2) | (cms << 3) | (arpe << 5) | (udis << 6)
            | (urs << 7) | (fdiv << 8) | (ocpe << 10) | (ldm << 11) | (ldok << 12)
            | (irqm << 13) | (uifr << 14))


def smcv(sms=0, tinv=0, tsel=0, tps=0, tbe=0, encm=0):
    return sms | (tinv << 3) | (tsel << 4) | (tps << 6) | (tbe << 8) | (encm << 9)


def wdgv(wde=0, wds=0, wdv=0):
    return wde | (wds << 1) | (wdv << 3)


# ---------------------------------------------------------------------------
# Reference model
# ---------------------------------------------------------------------------
class Model:
    def __init__(self):
        self.reset()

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
        self.ent = [[0, 0, 0, 0] for k in range(4)]
        self.etag = [[0, 0, 0, 0] for k in range(4)]
        self.wtag = [[0, 0, 0, 0] for k in range(4)]
        self.wp = [0, 0, 0, 0]
        self.rp = [0, 0, 0, 0]
        self.lvl = [0, 0, 0, 0]
        self.prdata = 0
        self.pwm = 0
        self.irq = 0

    def lock(self):
        return fld(self.brk, 8, 2)

    def trgl(self):
        return self.flt[fld(self.smc, 4, 2)] ^ bit(self.smc, 3)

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
        if idx == 4:
            return 0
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
            v |= self.trgl() << 8
            return v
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
                r = self.rp[n]
                byte = self.lvl[n] | (self.etag[n][r] << 4) | (self.wtag[n][r] << 5)
                v |= byte << (8 * n)
            return v
        if idx == 21:
            return self.wdg | (self.wdc << 16)
        return 0

    def step(self, psel, pen, pwr, paddr, pwdata, cap):
        acc = (psel == 1 and pen == 1)
        idx = (paddr >> 2) & 0x3FF
        ws = idx if (acc and pwr == 1) else -1
        rs = idx if (acc and pwr == 0) else -1
        prd = self.read_value(idx)

        ctrl = self.ctrl
        CEN = bit(ctrl, 0)
        OPM = bit(ctrl, 1)
        DIR = bit(ctrl, 2)
        CMS = fld(ctrl, 3, 2)
        ARPE = bit(ctrl, 5)
        UDIS = bit(ctrl, 6)
        URS = bit(ctrl, 7)
        FDIV = fld(ctrl, 8, 2)
        OCPE = bit(ctrl, 10)
        LDM = bit(ctrl, 11)
        LDOK = bit(ctrl, 12)
        IRQM = bit(ctrl, 13)
        smc = self.smc
        SMS = fld(smc, 0, 3)
        TINV = bit(smc, 3)
        TSEL = fld(smc, 4, 2)
        TPS = fld(smc, 6, 2)
        TBE = bit(smc, 8)
        ENCM = fld(smc, 9, 2)
        b = self.brk
        BKE = bit(b, 0)
        BKP = bit(b, 1)
        AOE = bit(b, 2)
        MOE = bit(b, 3)
        OIS = fld(b, 4, 4)
        LOCK = fld(b, 8, 2)
        DTG = fld(b, 10, 4)
        BKB = fld(b, 14, 4)
        RSD = fld(b, 18, 2)
        BKQ = bit(b, 20)
        BKW = bit(b, 21)
        BKH = bit(b, 22)
        WDE = bit(self.wdg, 0)
        WDS = fld(self.wdg, 1, 2)
        WDV = fld(self.wdg, 3, 10)
        BIF = bit(self.stat, 10)
        evt = pwdata if ws == 4 else 0
        ccm = self.ccmr
        cce = [bit(ccm[n], 0) for n in range(4)]
        ccs = [bit(ccm[n], 1) for n in range(4)]

        # ---- input conditioning
        s1_n = [bit(cap, n) for n in range(4)]
        syn_n = list(self.s1)
        stick = (self.fdc & ((1 << FDIV) - 1)) == 0
        flt_n = list(self.flt)
        fcnt_n = list(self.fcnt)
        if stick:
            for n in range(4):
                icf = fld(ccm[n], 16, 4)
                if self.syn[n] == self.flt[n]:
                    fcnt_n[n] = 0
                elif self.fcnt[n] >= icf:
                    flt_n[n] = self.syn[n]
                    fcnt_n[n] = 0
                else:
                    fcnt_n[n] = self.fcnt[n] + 1
        fdc_n = (self.fdc + 1) & 7

        # ---- trigger
        trgl = self.flt[TSEL] ^ TINV
        tedge = (trgl == 1 and self.tprev == 0) or (TBE == 1 and trgl == 0 and self.tprev == 1)
        tmask = (1 << TPS) - 1
        tpass = tedge and ((self.tpc & tmask) == tmask)
        tev = bool(tpass or bit(evt, 9) == 1)
        tpc_n = ((self.tpc + 1) & 7) if tedge else self.tpc

        # ---- quadrature
        f0 = self.flt[0]
        f1 = self.flt[1]
        da = f0 != self.qap
        db = f1 != self.qbp
        qstep = da != db
        qdir = 1 if ((da and f0 == f1) or (db and f0 != f1)) else 0
        qerr = da and db
        if ENCM == 0:
            estep, edir = qstep, qdir
        elif ENCM == 1:
            estep, edir = (qstep and da), qdir
        elif ENCM == 2:
            estep, edir = (qstep and db), qdir
        else:
            estep, edir = (f0 == 1 and self.qap == 0), f1
        encm = SMS >= 6
        encerr = qerr and encm and ENCM != 3

        if SMS == 2:
            clkev = trgl == 1
        elif SMS == 5:
            clkev = tev
        elif SMS >= 6:
            clkev = estep
        else:
            clkev = True

        tick = CEN == 1 and clkev and self.pcnt == self.psc_a
        D = edir if encm else DIR
        ovf = tick and D == 0 and self.cnt == self.arr_a
        unf = tick and D == 1 and self.cnt == 0
        ou = ovf or unf
        M = (1 - D) if (ou and CMS != 0) else D
        pend = ou and self.rcnt == 0
        swupd = bit(evt, 8) == 1

        # ---- capture edges
        mref = [self.mref(n) for n in range(4)]
        X = [0, 0, 0, 0]
        sel = [False] * 4
        capev = [False] * 4
        for n in range(4):
            c = ccm[n]
            m = PAIR[n]
            ics = fld(c, 10, 2)
            if ics == 0:
                x = self.flt[n]
            elif ics == 1:
                x = self.flt[m]
            elif ics == 2:
                x = trgl
            else:
                x = mref[m]
            X[n] = x
            se = (x == 1 and self.prev[n] == 0 and bit(c, 12) == 1) or \
                 (x == 0 and self.prev[n] == 1 and bit(c, 13) == 1)
            sel[n] = se
            armed = cce[n] == 1 and ccs[n] == 1
            pm = (1 << fld(c, 14, 2)) - 1
            pincap = armed and se and ((self.evc[n] & pm) == pm)
            swcap = bit(evt, n) == 1 and ccs[n] == 1
            capev[n] = bool(pincap or swcap)
        caprst = any(capev[n] and bit(ccm[n], 22) == 1 for n in range(4))
        restart = bool(swupd or caprst or (tev and SMS in (1, 4, 7)))
        update = bool((pend or restart) and UDIS == 0)
        load = update and (LDM == 0 or LDOK == 1)

        # ---- watchdog
        if WDS == 0:
            act = tedge
        elif WDS == 1:
            act = qstep
        elif WDS == 2:
            act = any(capev)
        else:
            act = tick
        wdto = stick and WDE == 1 and (not act) and self.wdc == WDV
        if WDE == 0 or act:
            wdc_n = 0
        elif stick:
            wdc_n = 0 if self.wdc == WDV else ((self.wdc + 1) & 0x3FF)
        else:
            wdc_n = self.wdc

        brkon = (BKE == 1 and self.flt[3] != BKP and self.blc == 0) or bit(evt, 10) == 1 \
            or (BKQ == 1 and encerr) or (BKW == 1 and wdto)
        brkon = bool(brkon)

        # ---- CTRL fields
        if ws == 0:
            ldok_n = bit(pwdata, 12)
        elif update:
            ldok_n = 0
        else:
            ldok_n = LDOK
        if ws == 0 and CMS == 0 and not encm:
            dir_n = bit(pwdata, 2)
        elif estep and encm:
            dir_n = edir
        elif restart and CMS != 0:
            dir_n = 0
        elif ou and CMS != 0:
            dir_n = 1 - DIR
        else:
            dir_n = DIR
        if ws == 0:
            cen_n = bit(pwdata, 0)
        elif brkon and BKH == 1:
            cen_n = 0
        elif tev and SMS in (3, 4):
            cen_n = 1
        elif update and OPM == 1:
            cen_n = 0
        else:
            cen_n = CEN
        other = (pwdata & 0x6FFA) if ws == 0 else (ctrl & 0x6FFA)
        ctrl_n = other | cen_n | (dir_n << 2) | (ldok_n << 12)

        # ---- prescaler / reload / repetition / counter
        if restart:
            pcnt_n = 0
        elif clkev and CEN == 1:
            pcnt_n = 0 if self.pcnt == self.psc_a else ((self.pcnt + 1) & 0xFFFF)
        else:
            pcnt_n = self.pcnt
        psc_a_n = self.psc if load else self.psc_a
        if ws == 7 and ARPE == 0:
            arr_a_n = pwdata
        elif load and ARPE == 1:
            arr_a_n = self.arr
        else:
            arr_a_n = self.arr_a
        rld = self.arr if (load and ARPE == 1) else self.arr_a
        if restart:
            rcnt_n = self.rcr
        elif ou:
            rcnt_n = self.rcr if self.rcnt == 0 else self.rcnt - 1
        else:
            rcnt_n = self.rcnt
        cnt = self.cnt
        if ws == 5:
            cnt_n = pwdata
        elif restart:
            cnt_n = 0 if (CMS != 0 or DIR == 0) else rld
        elif tick:
            if D == 0:
                if cnt == self.arr_a:
                    cnt_n = 0 if CMS == 0 else ((cnt - 1) & M32)
                else:
                    cnt_n = (cnt + 1) & M32
            else:
                if cnt == 0:
                    cnt_n = rld if CMS == 0 else 1
                else:
                    cnt_n = (cnt - 1) & M32
        else:
            cnt_n = cnt

        # ---- channels
        setv = 0
        pe = False
        ccr_a_n = list(self.ccr_a)
        ocm_a_n = list(self.ocm_a)
        pol_a_n = list(self.pol_a)
        ref_n = list(self.ref)
        ocl_n = list(self.ocl)
        dtc_n = list(self.dtc)
        prev_n = list(X)
        evc_n = list(self.evc)
        wrl_n = list(self.wrl)
        ent_n = [list(e) for e in self.ent]
        etag_n = [list(e) for e in self.etag]
        wtag_n = [list(e) for e in self.wtag]
        wp_n = list(self.wp)
        rp_n = list(self.rp)
        lvl_n = list(self.lvl)
        ccmr_n = list(ccm)
        pwm_n = 0
        clr = 0
        cmsok = CMS in (0, 3) or (CMS == 1 and M == 1) or (CMS == 2 and M == 0)
        out = [0, 0, 0, 0]
        for n in range(4):
            m = PAIR[n]
            ocx = fld(ccm[n], 8, 2)
            if ocx == 0:
                out[n] = mref[n]
            elif ocx == 1:
                out[n] = mref[n] & mref[m]
            elif ocx == 2:
                out[n] = mref[n] | mref[m]
            else:
                out[n] = 1 - mref[m]
        for n in range(4):
            c = ccm[n]
            m = PAIR[n]
            CCPE = bit(c, 3)
            cv = self.ccr_a[m] if (bit(c, 7) == 1 and M == 1) else self.ccr_a[n]
            cmatch = tick and ccs[n] == 0 and cnt == cv
            forced = bit(evt, 12 + n) == 1 and ccs[n] == 0
            refev = cmatch or forced
            if (cmatch and cmsok) or capev[n] or bit(evt, n) == 1:
                setv |= 1 << n
            # compare value
            if ws == 16 + n and ccs[n] == 0:
                ent_n[n][0] = pwdata
            if ws == 16 + n and ccs[n] == 0 and CCPE == 0:
                ccr_a_n[n] = pwdata
            elif load and ccs[n] == 0 and CCPE == 1:
                ccr_a_n[n] = self.ent[n][0]
            if ws == 16 + n and ccs[n] == 1:
                pe = True
            # output control
            if ws == 12 + n and OCPE == 0 and LOCK != 3:
                ocm_a_n[n] = fld(pwdata, 4, 3)
            elif load and OCPE == 1:
                ocm_a_n[n] = fld(c, 4, 3)
            if ws == 12 + n and OCPE == 0 and LOCK < 2:
                pol_a_n[n] = bit(pwdata, 2)
            elif load and OCPE == 1:
                pol_a_n[n] = bit(c, 2)
            # CCMR write with lock
            if ws == 12 + n:
                prot = 0
                if LOCK >= 2:
                    prot |= 0x4
                if LOCK == 3:
                    prot |= 0x3F8
                if (pwdata ^ c) & prot:
                    pe = True
                ccmr_n[n] = (c & prot) | (pwdata & 0x7FFFFF & ~prot)
            # reference
            if ccs[n] == 0:
                o = self.ocm_a[n]
                ev = True
                pv = 0
                if restart:
                    pv = 1 if (CMS != 0 or DIR == 0) else 0
                elif ou and CMS == 0:
                    pv = 1 - D
                elif refev:
                    pv = M
                else:
                    ev = False
                if o == 1 and refev:
                    ref_n[n] = 1
                elif o == 2 and refev:
                    ref_n[n] = 0
                elif o == 3 and refev:
                    ref_n[n] = 1 - self.ref[n]
                elif o == 4:
                    ref_n[n] = 0
                elif o == 5:
                    ref_n[n] = 1
                elif o == 6 and ev:
                    ref_n[n] = pv
                elif o == 7 and ev:
                    ref_n[n] = 1 - pv
            # output clear latch
            if bit(c, 21) == 0:
                ocl_n[n] = 0
            elif trgl == 1:
                ocl_n[n] = 1
            elif update:
                ocl_n[n] = 0
            # dead time
            if out[n] == 0:
                dtc_n[n] = 0
            elif self.dtc[n] < DTG:
                dtc_n[n] = self.dtc[n] + 1
            # pin
            if cce[n] == 0 or ccs[n] == 1:
                p = 0
            elif MOE == 0 and self.ofc < DTG:
                p = self.pol_a[n]
            elif MOE == 0:
                p = bit(OIS, n)
            elif out[n] == 1 and self.dtc[n] >= DTG:
                p = 1 - self.pol_a[n]
            else:
                p = self.pol_a[n]
            pwm_n |= p << n
            # capture counters
            armed = cce[n] == 1 and ccs[n] == 1
            if not armed:
                evc_n[n] = 0
            elif sel[n]:
                evc_n[n] = (self.evc[n] + 1) & 7
            if ou:
                wrl_n[n] = 1
            elif capev[n]:
                wrl_n[n] = 0
            # FIFO
            lvl = self.lvl[n]
            ovw = bit(c, 20)
            pop = rs == 16 + n and ccs[n] == 1 and lvl != 0
            if rs == 16 + n and ccs[n] == 1 and lvl <= 1:
                clr |= 1 << n
            stored = capev[n] and (lvl < 4 or ovw == 1)
            lost = capev[n] and lvl == 4 and ovw == 0
            drop = capev[n] and lvl == 4 and ovw == 1 and not pop
            if lost or drop:
                setv |= 1 << (4 + n)
            if stored:
                w = self.wp[n]
                ent_n[n][w] = cnt
                etag_n[n][w] = X[n]
                wtag_n[n][w] = self.wrl[n]
            if ccs[n] == 0:
                wp_n[n] = 0
                rp_n[n] = 0
                lvl_n[n] = 0
            else:
                if stored:
                    wp_n[n] = (self.wp[n] + 1) & 3
                if pop or drop:
                    rp_n[n] = (self.rp[n] + 1) & 3
                if stored and lvl < 4 and not pop:
                    lvl_n[n] = lvl + 1
                elif pop and not stored:
                    lvl_n[n] = lvl - 1

        # ---- OFC / BLC / MOE / RSC / BRK
        if MOE == 1:
            ofc_n = 0
        elif self.ofc < DTG:
            ofc_n = self.ofc + 1
        else:
            ofc_n = self.ofc
        if update:
            blc_n = BKB
        elif self.blc != 0:
            blc_n = self.blc - 1
        else:
            blc_n = 0
        if brkon:
            moe_n = 0
        elif ws == 11 and BIF == 0:
            moe_n = bit(pwdata, 3)
        elif update and AOE == 1 and BIF == 0 and self.rsc == 0:
            moe_n = 1
        else:
            moe_n = MOE
        if brkon:
            rsc_n = RSD
        elif update and self.rsc != 0:
            rsc_n = self.rsc - 1
        else:
            rsc_n = self.rsc
        if ws == 11 and LOCK == 0:
            brk_n = (pwdata & 0x7FFFF7) | (moe_n << 3)
        else:
            brk_n = (b & 0x7FFFF7) | (moe_n << 3)
        if ws == 11 and LOCK != 0:
            mask = 0x7FFFF7
            if (pwdata & mask) != (b & mask):
                pe = True
        if ws == 21:
            if LOCK == 0:
                wdg_n = pwdata & 0x1FFF
            else:
                wdg_n = self.wdg
                if (pwdata & 0x1FFF) != (self.wdg & 0x1FFF):
                    pe = True
        else:
            wdg_n = self.wdg

        # ---- flags
        if update and (pend or URS == 0):
            setv |= 1 << 8
        if tev:
            setv |= 1 << 9
        if brkon:
            setv |= 1 << 10
        if encerr:
            setv |= 1 << 11
        if estep and encm and edir != DIR:
            setv |= 1 << 12
        if wdto:
            setv |= 1 << 13
        if pe:
            setv |= 1 << 14
        if ws == 1:
            clr |= pwdata & 0x7FFF
        stat_n = ((self.stat & ~clr) | setv) & 0x7FFF
        if IRQM == 0:
            irq_n = 1 if (self.stat & self.ien) != 0 else 0
        else:
            irq_n = 1 if (setv & self.ien) != 0 else 0
        ien_n = (pwdata & 0x7FFF) if ws == 2 else self.ien

        # ---- commit
        self.ctrl = ctrl_n
        self.stat = stat_n
        self.ien = ien_n
        self.cnt = cnt_n
        if ws == 6:
            self.psc = pwdata & 0xFFFF
        if ws == 7:
            self.arr = pwdata
        if ws == 8:
            self.rcr = pwdata & 0xFF
        if ws == 10:
            self.smc = pwdata & 0x7FF
        self.brk = brk_n
        self.ccmr = ccmr_n
        self.wdg = wdg_n
        self.wdc = wdc_n
        self.psc_a = psc_a_n
        self.pcnt = pcnt_n
        self.arr_a = arr_a_n
        self.rcnt = rcnt_n
        self.ccr_a = ccr_a_n
        self.ocm_a = ocm_a_n
        self.pol_a = pol_a_n
        self.ref = ref_n
        self.ocl = ocl_n
        self.dtc = dtc_n
        self.ofc = ofc_n
        self.blc = blc_n
        self.rsc = rsc_n
        self.s1 = s1_n
        self.syn = syn_n
        self.flt = flt_n
        self.fcnt = fcnt_n
        self.fdc = fdc_n
        self.tprev = trgl
        self.tpc = tpc_n
        self.qap = f0
        self.qbp = f1
        self.prev = prev_n
        self.evc = evc_n
        self.wrl = wrl_n
        self.ent = ent_n
        self.etag = etag_n
        self.wtag = wtag_n
        self.wp = wp_n
        self.rp = rp_n
        self.lvl = lvl_n
        self.prdata = prd
        self.pwm = pwm_n
        self.irq = irq_n


# ---------------------------------------------------------------------------
# Testbench
# ---------------------------------------------------------------------------
OBS_DEFAULT = [A_CNT, A_STAT, A_CNT, A_MON, A_CNT, A_CAPS, A_CNT, A_CTRL, A_CNT,
               A_BRK, A_CNT, A_WDG, A_CNT, A_CCR(0), A_MIS, A_CCR(1), A_CNT,
               A_CCR(2), A_CCR(3), A_ARR, A_PSC, A_RCR, A_SMC, A_IEN, A_EVT, 0x58]


def sval(sig):
    try:
        return int(sig.value)
    except Exception:
        return -1


class Tb:
    def __init__(self, dut, seed=1):
        self.dut = dut
        self.m = Model()
        self.cap = 0
        self.rng = random.Random(seed)
        self.obs = list(OBS_DEFAULT)
        self.oi = 0
        self.cyc = 0

    async def start(self):
        d = self.dut
        cocotb.start_soon(Clock(d.PCLK, CLK_NS, "ns").start())
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        d.PRESETn.value = 0
        await ClockCycles(d.PCLK, 2)
        await FallingEdge(d.PCLK)
        self.check_reset()
        d.PRESETn.value = 1
        self.m.reset()

    def check_reset(self):
        d = self.dut
        assert sval(d.PRDATA) == 0, "PRDATA not 0 in reset"
        assert sval(d.pwm_o) == 0, "pwm_o not 0 in reset"
        assert sval(d.IRQ) == 0, "IRQ not 0 in reset"
        assert sval(d.PREADY) == 1, "PREADY not 1 in reset"

    def check(self, addr):
        d = self.dut
        m = self.m
        g = sval(d.PRDATA)
        assert g == m.prdata, ("cycle " + str(self.cyc) + " PADDR " + hex(addr)
                               + ": PRDATA " + hex(g) + " expected " + hex(m.prdata))
        g = sval(d.pwm_o)
        assert g == m.pwm, ("cycle " + str(self.cyc) + ": pwm_o " + hex(g)
                            + " expected " + hex(m.pwm))
        g = sval(d.IRQ)
        assert g == m.irq, ("cycle " + str(self.cyc) + ": IRQ " + str(g)
                            + " expected " + str(m.irq))
        assert sval(d.PREADY) == 1, "PREADY not 1"

    async def tick(self, psel=0, pen=0, pwr=0, addr=None, data=0):
        if addr is None:
            addr = self.obs[self.oi % len(self.obs)]
            self.oi += 1
            if self.rng.random() < 0.25:
                addr |= (self.rng.getrandbits(20) << 12) | self.rng.randrange(4)
        addr &= M32
        data &= M32
        d = self.dut
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.cap_i.value = self.cap & 0xF
        self.m.step(psel, pen, pwr, addr, data, self.cap & 0xF)
        await FallingEdge(d.PCLK)
        self.cyc += 1
        self.check(addr)

    def sanitize(self, addr, data):
        if ((addr >> 2) & 0x3FF) == 11 and self.m.lock() != 0:
            data = (data & ~0x300) | (self.m.lock() << 8)
        return data & M32

    async def write(self, addr, data, setup=True):
        data = self.sanitize(addr, data)
        if setup:
            await self.tick(1, 0, 1, addr, data)
        await self.tick(1, 1, 1, addr, data)

    async def read(self, addr, setup=True):
        if setup:
            await self.tick(1, 0, 0, addr, 0)
        await self.tick(1, 1, 0, addr, 0)
        return self.m.prdata

    async def idle(self, n):
        for k in range(n):
            await self.tick()

    async def async_reset(self, hold=2):
        d = self.dut
        await Timer(2, "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.check_reset()
        # bus transfers during reset must have no effect
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = A_CTRL
        d.PWDATA.value = 0x7FFF
        for k in range(hold):
            await FallingEdge(d.PCLK)
            self.check_reset()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PRESETn.value = 1

    async def set_cap(self, n, v):
        if v:
            self.cap |= (1 << n)
        else:
            self.cap &= ~(1 << n)

    async def pulse(self, n, width, gap):
        await self.set_cap(n, 1)
        await self.idle(width)
        await self.set_cap(n, 0)
        await self.idle(gap)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------
ALL_OFFS = list(range(0, 0x60, 4)) + [0x100, 0xFFC, 0x7F0]


@cocotb.test()
async def test_reset_and_registers(dut):
    tb = Tb(dut, 1)
    await tb.start()
    for a in ALL_OFFS:
        await tb.read(a)
    await tb.read(A_ARR | 0xABCDE000 | 3)
    rw = [A_IEN, A_PSC, A_ARR, A_RCR, A_SMC, A_CNT, A_WDG]
    for v in (0xFFFFFFFF, 0, 0xA5A5A5A5, 0x5A5A5A5A):
        for a in rw:
            await tb.write(a, v)
            await tb.read(a)
    for n in range(4):
        await tb.write(A_CCR(n), 0x12345678 + n)
        await tb.read(A_CCR(n))
        await tb.write(A_CCMR(n), 0xFFFFFFFF & ~0x2)
        await tb.read(A_CCMR(n))
        await tb.write(A_CCMR(n), 0)
    for a in (A_STAT, A_MIS, A_MON, A_CAPS, 0x58, 0x200):
        await tb.write(a, 0xFFFFFFFF)
        await tb.read(a)
    await tb.write(A_CTRL, 0xFFFFFFFF & ~0x41)
    await tb.read(A_CTRL)
    await tb.write(A_CTRL, 0)
    await tb.read(A_CTRL)
    await tb.write(A_CTRL, ctrlv(dn=1))
    await tb.read(A_CTRL)
    await tb.write(A_CTRL, 0)
    # high/low address bits ignored on writes
    await tb.write(A_PSC | 0xFFFFF000 | 2, 0x1234)
    await tb.read(A_PSC)
    await tb.write(A_BRK, 0xFFFFFFFF & ~0x300 & ~0x1)
    await tb.read(A_BRK)
    for a in ALL_OFFS:
        await tb.read(a)
    for k in range(40):
        a = tb.rng.choice(ALL_OFFS)
        await tb.write(a | (tb.rng.getrandbits(20) << 12), tb.rng.getrandbits(32) & ~0x300)
        await tb.read(tb.rng.choice(ALL_OFFS))
    await tb.idle(20)


@cocotb.test()
async def test_upcount_pwm(dut):
    tb = Tb(dut, 11)
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_PSC, 1)
    await tb.write(A_ARR, 9)
    for n, v in enumerate((4, 0, 9, 6)):
        await tb.write(A_CCR(n), v)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=6))
    await tb.write(A_CCMR(1), ccmrv(cce=1, ocm=3))
    await tb.write(A_CCMR(2), ccmrv(cce=1, ocm=1))
    await tb.write(A_CCMR(3), ccmrv(cce=1, ocm=7, pol=1))
    await tb.write(A_BRK, brkv(moe=1, ois=0xA))
    await tb.write(A_EVT, 0x100)
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.idle(50)
    await tb.write(A_CCMR(2), ccmrv(cce=1, ocm=2))
    await tb.idle(25)
    await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_RCR, 2)
    await tb.write(A_EVT, 0x100)
    await tb.idle(70)
    await tb.write(A_CTRL, ctrlv(cen=1, urs=1))
    await tb.write(A_EVT, 0x100)
    await tb.idle(30)
    await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_CTRL, ctrlv(cen=1, udis=1))
    await tb.idle(30)
    await tb.write(A_EVT, 0x100)
    await tb.idle(5)
    await tb.write(A_CTRL, ctrlv(cen=1, uifr=1))
    await tb.idle(40)
    await tb.write(A_STAT, 0x100)
    await tb.idle(10)
    await tb.write(A_RCR, 0)
    await tb.write(A_CCR(1), 7)
    await tb.write(A_CCMR(1), ccmrv(cce=1, ocm=6, ocx=1))
    await tb.write(A_CCMR(2), ccmrv(cce=1, ocm=6, ocx=2))
    await tb.write(A_CCMR(3), ccmrv(cce=1, ocm=6, ocx=3))
    await tb.idle(50)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=3))
    await tb.write(A_EVT, 0xF00F)
    await tb.idle(5)
    await tb.write(A_EVT, 0x5000)
    await tb.idle(5)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=5))
    await tb.idle(5)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=4, pol=1))
    await tb.idle(5)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=0))
    await tb.idle(5)
    await tb.write(A_ARR, 0)
    await tb.idle(20)
    await tb.write(A_PSC, 0)
    await tb.write(A_ARR, 9)
    await tb.write(A_EVT, 0x100)
    await tb.write(A_CNT, 0xFFFFFFF0)
    await tb.idle(30)
    await tb.write(A_CTRL, ctrlv(cen=1, opm=1))
    await tb.idle(30)
    await tb.write(A_CTRL, ctrlv(cen=1, opm=1))
    await tb.idle(20)
    # held access: three software updates in a row
    await tb.tick(1, 0, 1, A_EVT, 0x100)
    for k in range(3):
        await tb.tick(1, 1, 1, A_EVT, 0x100)
    await tb.idle(10)
    # no access without PENABLE / PSEL
    await tb.tick(1, 0, 1, A_CTRL, 0x7FFF)
    await tb.tick(0, 1, 1, A_CTRL, 0x7FFF)
    await tb.tick(0, 1, 1, A_EVT, 0xFFFF)
    await tb.idle(10)


@cocotb.test()
async def test_center_aligned(dut):
    tb = Tb(dut, 12)
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 6)
    for n, v in enumerate((2, 4, 3, 0)):
        await tb.write(A_CCR(n), v)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=6))
    await tb.write(A_CCMR(1), ccmrv(cce=1, ocm=6, asy=1))
    await tb.write(A_CCMR(2), ccmrv(cce=1, ocm=3))
    await tb.write(A_CCMR(3), ccmrv(cce=1, ocm=7, asy=1))
    await tb.write(A_BRK, brkv(moe=1))
    for cms in (1, 2, 3):
        await tb.write(A_CTRL, ctrlv(cen=1, cms=cms))
        await tb.idle(40)
        await tb.write(A_STAT, 0x7FFF)
        await tb.idle(3)
    await tb.write(A_CTRL, ctrlv(cen=1, cms=1, dn=1))
    await tb.idle(10)
    await tb.write(A_RCR, 1)
    await tb.write(A_EVT, 0x100)
    await tb.idle(40)
    await tb.write(A_CTRL, ctrlv(cen=1, cms=0, dn=1))
    await tb.idle(5)
    await tb.write(A_CTRL, ctrlv(cen=1, cms=0, dn=1))
    await tb.idle(25)
    await tb.write(A_CTRL, ctrlv(cen=1, cms=2, dn=1))
    await tb.idle(25)
    await tb.write(A_ARR, 0)
    await tb.idle(15)
    await tb.write(A_ARR, 5)
    await tb.write(A_PSC, 1)
    await tb.write(A_CTRL, ctrlv(cen=1, cms=3, arpe=1))
    await tb.write(A_EVT, 0x100)
    await tb.idle(50)


@cocotb.test()
async def test_downcount(dut):
    tb = Tb(dut, 13)
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 7)
    await tb.write(A_CCR(0), 3)
    await tb.write(A_CCR(1), 5)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=6))
    await tb.write(A_CCMR(1), ccmrv(cce=1, ocm=7))
    await tb.write(A_CCMR(2), ccmrv(cce=1, ocm=3))
    await tb.write(A_BRK, brkv(moe=1))
    await tb.write(A_CTRL, ctrlv(cen=1, dn=1))
    await tb.write(A_EVT, 0x100)
    await tb.idle(40)
    await tb.write(A_CTRL, ctrlv(cen=1, dn=1, arpe=1))
    await tb.write(A_ARR, 12)
    await tb.idle(5)
    await tb.write(A_EVT, 0x100)
    await tb.idle(40)
    await tb.write(A_RCR, 2)
    await tb.idle(60)
    await tb.write(A_CTRL, ctrlv(cen=1, dn=1, arpe=1, udis=1))
    await tb.write(A_ARR, 4)
    await tb.write(A_EVT, 0x100)
    await tb.idle(30)
    await tb.write(A_PSC, 2)
    await tb.write(A_CTRL, ctrlv(cen=1, dn=1, arpe=1))
    await tb.write(A_EVT, 0x100)
    await tb.idle(60)
    await tb.write(A_CNT, 1)
    await tb.idle(20)
    await tb.write(A_CTRL, ctrlv(cen=1, dn=1, opm=1))
    await tb.idle(50)


@cocotb.test()
async def test_preload(dut):
    tb = Tb(dut, 14)
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 9)
    await tb.write(A_BRK, brkv(moe=1))
    await tb.write(A_CTRL, ctrlv(arpe=1, ocpe=1, ldm=1))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccpe=1, ocm=6))
    await tb.write(A_CCMR(1), ccmrv(cce=1, ccpe=0, ocm=3, pol=1))
    await tb.write(A_CCR(0), 5)
    await tb.write(A_CCR(1), 2)
    await tb.write(A_CTRL, ctrlv(cen=1, arpe=1, ocpe=1, ldm=1))
    await tb.idle(30)
    await tb.write(A_CTRL, ctrlv(cen=1, arpe=1, ocpe=1, ldm=1, ldok=1))
    await tb.idle(30)
    await tb.write(A_ARR, 4)
    await tb.write(A_CCR(0), 2)
    await tb.write(A_PSC, 1)
    await tb.idle(30)
    await tb.write(A_CTRL, ctrlv(cen=1, arpe=1, ocpe=1, ldm=1, ldok=1))
    await tb.idle(30)
    await tb.write(A_CTRL, ctrlv(cen=1, arpe=1, ocpe=1))
    await tb.write(A_ARR, 15)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccpe=1, ocm=7, pol=1))
    await tb.idle(40)
    await tb.write(A_PSC, 0)
    await tb.write(A_CCR(0), 11)
    await tb.idle(40)
    await tb.write(A_CTRL, ctrlv(cen=1, ocpe=0))
    await tb.write(A_ARR, 6)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccpe=1, ocm=6))
    await tb.idle(30)
    await tb.write(A_CTRL, ctrlv(cen=1, arpe=1, ldm=1, udis=1, ldok=1))
    await tb.write(A_ARR, 3)
    await tb.idle(30)
    await tb.write(A_EVT, 0x100)
    await tb.idle(20)


@cocotb.test()
async def test_capture_fifo(dut):
    tb = Tb(dut, 15)
    tb.obs = [A_CAPS, A_CCR(0), A_CNT, A_STAT, A_CAPS, A_CCR(1), A_MON, A_CCR(2),
              A_CCR(3), A_CAPS]
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 40)
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccs=1, edge=3))
    await tb.write(A_CCMR(1), ccmrv(cce=1, ccs=1, ics=1, edge=1))
    await tb.write(A_CCMR(2), ccmrv(cce=1, ccs=1, ics=2, edge=2))
    for k in range(7):
        tb.cap ^= 1
        await tb.idle(tb.rng.randint(3, 15))
    for k in range(5):
        await tb.read(A_CCR(0))
        await tb.read(A_CAPS)
    for k in range(3):
        await tb.read(A_CCR(1))
        await tb.read(A_CCR(2))
    await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccs=1, edge=3, ovw=1))
    for k in range(7):
        tb.cap ^= 1
        await tb.idle(tb.rng.randint(3, 20))
    await tb.read(A_CAPS)
    for k in range(5):
        await tb.read(A_CCR(0))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccs=1, edge=1, icpsc=2))
    for k in range(20):
        tb.cap ^= 1
        await tb.idle(tb.rng.randint(3, 6))
    for k in range(3):
        await tb.read(A_CCR(0))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccs=1, edge=3, icpsc=1))
    for k in range(12):
        tb.cap ^= 1
        await tb.idle(tb.rng.randint(3, 6))
    # held read: several pops
    await tb.tick(1, 0, 0, A_CCR(0))
    for k in range(4):
        await tb.tick(1, 1, 0, A_CCR(0))
    await tb.idle(3)
    # software capture on all channels
    await tb.write(A_EVT, 0x000F)
    await tb.idle(3)
    await tb.write(A_EVT, 0x0005)
    await tb.idle(3)
    # write to CCR in capture mode
    await tb.write(A_CCR(0), 0xDEAD)
    await tb.read(A_CCR(0))
    await tb.write(A_STAT, 0x7FFF)
    # capture restart
    await tb.write(A_CCMR(1), ccmrv(cce=1, ccs=1, ics=1, edge=1, crs=1))
    for k in range(6):
        tb.cap ^= 1
        await tb.idle(tb.rng.randint(4, 12))
    # disarmed capture channel
    await tb.write(A_CCMR(1), ccmrv(cce=0, ccs=1, ics=1, edge=3))
    for k in range(4):
        tb.cap ^= 1
        await tb.idle(5)
    await tb.write(A_EVT, 0x2)
    await tb.idle(3)
    # back to compare and to capture
    await tb.write(A_CCMR(0), ccmrv())
    await tb.read(A_CCR(0))
    await tb.read(A_CAPS)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccs=1, edge=3))
    await tb.read(A_CCR(0))
    await tb.read(A_CAPS)
    # ICS = 3 from the paired compare channel
    await tb.write(A_CCMR(2), ccmrv(cce=1, ocm=3))
    await tb.write(A_CCR(2), 10)
    await tb.write(A_CCMR(3), ccmrv(cce=1, ccs=1, ics=3, edge=3))
    await tb.idle(120)
    for k in range(5):
        await tb.read(A_CCR(3))
        await tb.read(A_CAPS)
    await tb.write(A_CCMR(3), ccmrv(cce=1, ccs=1, ics=3, edge=1, ovw=1))
    await tb.idle(150)
    for k in range(5):
        await tb.read(A_CCR(3))
    await tb.idle(10)


@cocotb.test()
async def test_filter(dut):
    tb = Tb(dut, 16)
    tb.obs = [A_MON, A_MON, A_STAT, A_MON, A_CAPS]
    await tb.start()
    icfs = (0, 1, 4, 9)
    for fdiv in range(4):
        await tb.write(A_CTRL, ctrlv(fdiv=fdiv))
        for n in range(4):
            await tb.write(A_CCMR(n), ccmrv(icf=icfs[(n + fdiv) % 4], ccs=1, cce=1, edge=3))
        for k in range(350):
            if tb.rng.random() < 0.12:
                tb.cap ^= 1 << tb.rng.randrange(4)
            await tb.tick()
        for n in range(4):
            await tb.read(A_CCR(n))
    await tb.write(A_CTRL, ctrlv(fdiv=1))
    for n in range(4):
        await tb.write(A_CCMR(n), ccmrv(icf=15))
    for w in (10, 25, 31, 32, 33, 40):
        tb.cap = 0xF
        await tb.idle(w)
        tb.cap = 0
        await tb.idle(45)


@cocotb.test()
async def test_slave_modes(dut):
    tb = Tb(dut, 17)
    tb.obs = [A_CNT, A_CTRL, A_STAT, A_CNT, A_MON]
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 15)
    await tb.write(A_BRK, brkv(moe=1))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=6, occe=1))
    await tb.write(A_CCR(0), 5)
    for sms in (1, 2, 3, 4, 5, 0):
        for var in range(2):
            tsel = (sms + var) % 4
            if var == 0:
                cfg = smcv(sms=sms, tsel=tsel)
            else:
                cfg = smcv(sms=sms, tsel=tsel, tinv=1, tbe=1, tps=tb.rng.randrange(1, 4))
            await tb.write(A_CTRL, 0)
            await tb.write(A_CNT, 0)
            await tb.write(A_SMC, cfg)
            if sms in (3, 4):
                await tb.write(A_CTRL, ctrlv(opm=var))
            else:
                await tb.write(A_CTRL, ctrlv(cen=1))
            for k in range(8):
                await tb.pulse(tsel, tb.rng.randint(1, 8), tb.rng.randint(2, 12))
            await tb.write(A_EVT, 0x200)
            await tb.idle(5)
            await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_SMC, smcv(sms=1, tsel=0, tps=3))
    await tb.write(A_CTRL, ctrlv(cen=1, dn=1))
    for k in range(18):
        await tb.pulse(0, 2, 3)
    await tb.write(A_CTRL, ctrlv(cen=1, cms=1))
    for k in range(10):
        await tb.pulse(0, 3, 6)


async def quad(tb, pos, steps, fwd, spacing):
    seq = (0, 1, 3, 2)
    for k in range(steps):
        pos = (pos + (1 if fwd else -1)) & 3
        tb.cap = (tb.cap & ~3) | seq[pos]
        await tb.idle(spacing)
    return pos


@cocotb.test()
async def test_encoder(dut):
    tb = Tb(dut, 18)
    tb.obs = [A_CNT, A_CTRL, A_STAT, A_CNT, A_MON, A_BRK]
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 9)
    pos = 0
    for encm in range(4):
        await tb.write(A_SMC, smcv(sms=6, encm=encm))
        await tb.write(A_CTRL, ctrlv(cen=1))
        pos = await quad(tb, pos, 14, True, 3)
        pos = await quad(tb, pos, 14, False, 3)
        pos = await quad(tb, pos, 5, True, 2)
        # error: both inputs change together
        tb.cap ^= 3
        pos ^= 2
        await tb.idle(4)
        await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_BRK, brkv(moe=1, bkq=1, bkh=1))
    await tb.write(A_CCMR(0), ccmrv(cce=0, ocm=5))
    await tb.write(A_CCMR(2), ccmrv(cce=1, ocm=5))
    await tb.write(A_SMC, smcv(sms=7, encm=0, tsel=2))
    await tb.write(A_CTRL, ctrlv(cen=1))
    pos = await quad(tb, pos, 6, True, 3)
    await tb.pulse(2, 2, 3)
    pos = await quad(tb, pos, 6, False, 3)
    tb.cap ^= 3
    pos ^= 2
    await tb.idle(6)
    await tb.write(A_CTRL, ctrlv(cen=1, cms=1))
    await tb.write(A_PSC, 1)
    await tb.write(A_EVT, 0x100)
    pos = await quad(tb, pos, 30, True, 2)
    pos = await quad(tb, pos, 30, False, 2)
    await tb.write(A_SMC, smcv(sms=6, encm=3))
    pos = await quad(tb, pos, 20, True, 3)
    pos = await quad(tb, pos, 20, False, 3)


@cocotb.test()
async def test_break_deadtime(dut):
    tb = Tb(dut, 19)
    tb.obs = [A_BRK, A_STAT, A_CNT, A_MON, A_CTRL]
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 11)
    await tb.write(A_CCR(0), 5)
    await tb.write(A_CCR(2), 3)
    await tb.write(A_CCR(3), 8)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=6))
    await tb.write(A_CCMR(1), ccmrv(cce=1, ocm=6, ocx=3))
    await tb.write(A_CCMR(2), ccmrv(cce=1, ocm=6, pol=1))
    await tb.write(A_CCMR(3), ccmrv(cce=1, ocm=7, ocx=1))
    await tb.write(A_BRK, brkv(moe=1, dtg=3, ois=0x5))
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.idle(40)
    await tb.write(A_BRK, brkv(moe=1, dtg=3, ois=0x5, bke=1))
    await tb.idle(10)
    await tb.set_cap(3, 1)
    await tb.idle(20)
    await tb.set_cap(3, 0)
    await tb.idle(5)
    await tb.write(A_BRK, brkv(moe=1, dtg=3, ois=0x5, bke=1))
    await tb.idle(5)
    await tb.write(A_STAT, 0x400)
    await tb.write(A_BRK, brkv(moe=1, dtg=3, ois=0x6, bke=1))
    await tb.idle(30)
    await tb.write(A_BRK, brkv(moe=1, dtg=2, ois=0x3, bke=1, aoe=1, rsd=2, bkb=4))
    await tb.idle(10)
    await tb.pulse(3, 3, 10)
    await tb.write(A_STAT, 0x400)
    await tb.idle(80)
    await tb.pulse(3, 2, 2)
    await tb.idle(40)
    await tb.write(A_BRK, brkv(moe=1, dtg=1, bkp=1, bke=1, bkb=15))
    await tb.idle(30)
    await tb.write(A_BRK, brkv(moe=0, dtg=15, bkh=1))
    await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_BRK, brkv(moe=1, dtg=15, bkh=1))
    await tb.idle(40)
    await tb.write(A_EVT, 0x400)
    await tb.idle(25)
    await tb.write(A_STAT, 0x400)
    await tb.write(A_BRK, brkv(moe=1, dtg=0, ois=0xF))
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.write(A_SMC, smcv(tsel=2))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=6, occe=1))
    await tb.idle(15)
    await tb.pulse(2, 6, 20)
    await tb.pulse(2, 30, 20)
    await tb.write(A_EVT, 0x400)
    await tb.idle(5)
    await tb.write(A_BRK, brkv(moe=1))
    await tb.write(A_BRK, brkv(moe=0))
    await tb.idle(10)


@cocotb.test()
async def test_lock(dut):
    tb = Tb(dut, 20)
    tb.obs = [A_BRK, A_STAT, A_WDG, A_CCMR(0), A_MON]
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 7)
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=5))
    await tb.write(A_WDG, wdgv(wds=1, wdv=5))
    await tb.write(A_BRK, brkv(moe=1, lock=1, dtg=2, ois=3))
    await tb.idle(5)
    await tb.write(A_BRK, brkv(moe=1, lock=1, dtg=5, ois=3))
    await tb.write(A_STAT, 0x4000)
    await tb.write(A_BRK, brkv(moe=0, lock=1, dtg=2, ois=3))
    await tb.idle(5)
    await tb.write(A_BRK, brkv(moe=1, lock=1, dtg=2, ois=3))
    await tb.write(A_BRK, brkv(moe=1, lock=1, dtg=2, ois=3, bke=1))
    await tb.write(A_STAT, 0x4000)
    await tb.write(A_WDG, wdgv(wds=1, wdv=5) | 0xFFFFE000)
    await tb.write(A_WDG, wdgv(wde=1, wds=1, wdv=5))
    await tb.write(A_STAT, 0x4000)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=6, pol=1))
    await tb.idle(10)
    await tb.async_reset()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 7)
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=5))
    await tb.write(A_BRK, brkv(moe=1, lock=2))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=5, pol=1))
    await tb.idle(3)
    await tb.write(A_STAT, 0x4000)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=6, ocx=1, ccpe=1, asy=1))
    await tb.idle(15)
    await tb.async_reset()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 7)
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=5))
    await tb.write(A_BRK, brkv(moe=1, lock=3))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=4))
    await tb.idle(3)
    await tb.write(A_STAT, 0x4000)
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=5, icf=2, edge=1))
    await tb.idle(3)
    for v in (ccmrv(cce=1, ocm=5, ccpe=1), ccmrv(cce=1, ocm=5, asy=1),
              ccmrv(cce=1, ocm=5, ocx=2), ccmrv(cce=1, ocm=5, pol=1)):
        await tb.write(A_CCMR(0), v)
        await tb.idle(2)
        await tb.write(A_STAT, 0x4000)
    await tb.write(A_CCMR(1), ccmrv(cce=1, ccs=1))
    await tb.write(A_CCR(1), 5)
    await tb.idle(3)
    await tb.async_reset()
    await tb.write(A_EVT, 0x400)
    await tb.write(A_BRK, brkv(moe=1))
    await tb.idle(3)
    await tb.write(A_STAT, 0x400)
    await tb.write(A_BRK, brkv(moe=1))
    await tb.idle(5)


@cocotb.test()
async def test_watchdog(dut):
    tb = Tb(dut, 21)
    tb.obs = [A_WDG, A_STAT, A_WDG, A_BRK, A_CNT]
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_PSC, 7)
    await tb.write(A_ARR, 30)
    await tb.write(A_EVT, 0x100)
    await tb.write(A_CTRL, ctrlv(cen=1, fdiv=1))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ccs=1, edge=1))
    for wds in range(4):
        await tb.write(A_WDG, wdgv(wde=1, wds=wds, wdv=4))
        for k in range(150):
            if tb.rng.random() < 0.05:
                tb.cap ^= 1 << tb.rng.randrange(2)
            await tb.tick()
        await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_BRK, brkv(moe=1, bkw=1))
    await tb.write(A_WDG, wdgv(wde=1, wds=2, wdv=3))
    await tb.idle(40)
    await tb.write(A_WDG, wdgv(wde=1, wds=0, wdv=0))
    await tb.idle(20)
    await tb.write(A_WDG, wdgv(wde=0, wds=0, wdv=0))
    await tb.idle(10)
    await tb.write(A_BRK, 0)
    await tb.write(A_CTRL, ctrlv(cen=0, fdiv=0))
    await tb.write(A_WDG, wdgv(wde=1, wds=3, wdv=200))
    await tb.idle(120)
    await tb.write(A_WDG, wdgv(wde=1, wds=3, wdv=5))
    await tb.idle(950)


@cocotb.test()
async def test_irq(dut):
    tb = Tb(dut, 22)
    tb.obs = [A_STAT, A_MIS, A_IEN]
    await tb.start()
    await tb.write(A_IEN, 0x0001)
    await tb.write(A_EVT, 0x0001)
    await tb.idle(4)
    await tb.write(A_STAT, 0x0001)
    await tb.idle(3)
    await tb.write(A_IEN, 0)
    await tb.write(A_EVT, 0x0002)
    await tb.idle(3)
    await tb.write(A_IEN, 0x0002)
    await tb.idle(3)
    await tb.write(A_CTRL, ctrlv(irqm=1))
    await tb.idle(3)
    await tb.write(A_EVT, 0x0002)
    await tb.idle(3)
    await tb.write(A_EVT, 0x000D)
    await tb.idle(3)
    await tb.write(A_IEN, 0x7FFF)
    for v in (0x0100, 0x0200, 0x0400, 0x0008, 0xF000):
        await tb.write(A_EVT, v)
        await tb.idle(2)
    await tb.write(A_CTRL, ctrlv(irqm=0))
    await tb.idle(3)
    await tb.write(A_STAT, 0x7FFF)
    await tb.idle(3)
    for b in range(15):
        await tb.write(A_IEN, 1 << b)
        await tb.write(A_EVT, 0x070F)
        await tb.idle(2)
        await tb.write(A_STAT, 0x7FFF)
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 3)
    await tb.write(A_CTRL, ctrlv(cen=1, irqm=1))
    await tb.idle(20)


@cocotb.test()
async def test_async_reset(dut):
    tb = Tb(dut, 23)
    await tb.start()
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 5)
    await tb.write(A_BRK, brkv(moe=1, lock=1))
    await tb.write(A_CCMR(0), ccmrv(cce=1, ocm=5))
    await tb.write(A_CCMR(3), ccmrv(cce=1, ocm=5))
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.write(A_EVT, 0x0001)
    tb.cap = 0xF
    tb.obs = [A_ARR]
    await tb.idle(10)
    assert tb.m.pwm != 0 and tb.m.irq == 1 and tb.m.prdata != 0
    await tb.async_reset(3)
    tb.obs = list(OBS_DEFAULT)
    for a in ALL_OFFS:
        await tb.read(a)
    await tb.write(A_BRK, brkv(moe=1, dtg=2))
    await tb.write(A_CTRL, ctrlv(cen=1))
    await tb.idle(30)


FUZZ_REGS = [A_CTRL, A_STAT, A_IEN, A_MIS, A_EVT, A_EVT, A_CNT, A_PSC, A_ARR, A_RCR,
             A_MON, A_SMC, A_BRK, A_CCMR(0), A_CCMR(1), A_CCMR(2), A_CCMR(3),
             A_CCR(0), A_CCR(1), A_CCR(2), A_CCR(3), A_CAPS, A_WDG, 0x58, 0x300]


def fuzz_val(rng, a):
    r = rng.random()
    if a == A_CTRL:
        v = rng.getrandbits(15)
        if rng.random() < 0.85:
            v |= 1
        if rng.random() < 0.8:
            v &= ~0x40
        if rng.random() < 0.8:
            v &= ~0x2
        return v
    if a in (A_STAT, A_IEN):
        return rng.getrandbits(32)
    if a == A_EVT:
        return rng.choice([1 << rng.randrange(16), rng.getrandbits(16), 0x100, 0x200,
                           rng.getrandbits(32)])
    if a == A_CNT:
        return rng.randint(0, 20) if r < 0.85 else rng.getrandbits(32)
    if a == A_PSC:
        return rng.randint(0, 3) | (rng.getrandbits(16) << 16)
    if a == A_ARR:
        return rng.randint(0, 24) if r < 0.9 else rng.getrandbits(32)
    if a == A_RCR:
        return rng.randint(0, 3)
    if a == A_SMC:
        v = rng.getrandbits(32)
        if rng.random() < 0.4:
            v &= ~7
        return v
    if a == A_BRK:
        v = rng.getrandbits(32)
        if rng.random() < 0.95:
            v &= ~0x300
        v = (v & ~(0xF << 10)) | (rng.randint(0, 4) << 10)
        v = (v & ~(0xF << 14)) | (rng.randint(0, 5) << 14)
        if rng.random() < 0.5:
            v &= ~1
        return v
    if 0x30 <= a <= 0x3C:
        v = rng.getrandbits(32)
        return (v & ~(0xF << 16)) | (rng.randint(0, 3) << 16)
    if 0x40 <= a <= 0x4C:
        return rng.randint(0, 24)
    if a == A_WDG:
        return wdgv(rng.randint(0, 1), rng.randrange(4), rng.randint(0, 6)) | \
            (rng.getrandbits(16) << 13)
    return rng.getrandbits(32)


async def run_fuzz(tb, nops):
    rng = tb.rng
    await tb.write(A_IEN, 0x7FFF)
    await tb.write(A_ARR, 15)
    await tb.write(A_BRK, brkv(moe=1))
    await tb.write(A_CTRL, ctrlv(cen=1))
    for k in range(nops):
        r = rng.random()
        if r < 0.22:
            await tb.idle(rng.randint(1, 6))
        elif r < 0.34:
            tb.cap ^= 1 << rng.randrange(4)
            await tb.tick()
        elif r < 0.46:
            a = rng.choice(FUZZ_REGS)
            await tb.read(a | (rng.getrandbits(20) << 12) | rng.randrange(4),
                          setup=rng.random() < 0.7)
        elif r < 0.50:
            a = rng.choice(FUZZ_REGS)
            await tb.tick(rng.randrange(2), 0, 1, a, rng.getrandbits(32))
            await tb.tick(0, 1, rng.randrange(2), a, rng.getrandbits(32))
        elif r < 0.53:
            a = rng.choice([A_EVT, A_CCR(rng.randrange(4))])
            pw = 1 if a == A_EVT else rng.randrange(2)
            d = fuzz_val(rng, a)
            await tb.tick(1, 0, pw, a, d)
            for j in range(rng.randint(2, 4)):
                await tb.tick(1, 1, pw, a, d)
        else:
            a = rng.choice(FUZZ_REGS)
            await tb.write(a | (rng.getrandbits(20) << 12) | rng.randrange(4),
                           fuzz_val(rng, a), setup=rng.random() < 0.7)


@cocotb.test()
async def test_fuzz_a(dut):
    tb = Tb(dut, 101)
    await tb.start()
    await run_fuzz(tb, 1500)


@cocotb.test()
async def test_fuzz_b(dut):
    tb = Tb(dut, 202)
    await tb.start()
    await run_fuzz(tb, 1500)


@cocotb.test()
async def test_fuzz_c(dut):
    tb = Tb(dut, 303)
    await tb.start()
    await run_fuzz(tb, 1500)
