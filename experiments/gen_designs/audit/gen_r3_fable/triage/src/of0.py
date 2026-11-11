import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

CLK_NS = 10
TMO = 200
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


def a_ccmr(n):
    return 0x30 + 4 * n


def a_ccr(n):
    return 0x40 + 4 * n


# CTRL bits
C_CEN = 1
C_OPM = 2
C_DIR = 4
C_ARPE = 0x20
C_UDIS = 0x40
C_URS = 0x80
C_OCPE = 0x400
C_LDM = 0x800
C_LDOK = 0x1000
C_IRQM = 0x2000
C_UIFR = 0x4000


def cms(x):
    return x << 3


def fdiv(x):
    return x << 8


# CCMR bits
CCE = 1
CCS = 2
POL = 4
CCPE = 8
ASY = 0x80
ER = 0x1000
EF = 0x2000
OVW = 1 << 20
OCCE = 1 << 21
CRS = 1 << 22


def ocm(x):
    return x << 4


def ocx(x):
    return x << 8


def ics(x):
    return x << 10


def icpsc(x):
    return x << 14


def icf(x):
    return x << 16


# BRK bits
B_BKE = 1
B_BKP = 2
B_AOE = 4
B_MOE = 8
B_BKQ = 1 << 20
B_BKW = 1 << 21
B_BKH = 1 << 22


def ois(x):
    return x << 4


def lockv(x):
    return x << 8


def dtg(x):
    return x << 10


def bkb(x):
    return x << 14


def rsd(x):
    return x << 18


# SMC
S_TINV = 8
S_TBE = 0x100


def tsel(x):
    return x << 4


def tps(x):
    return x << 6


def encm(x):
    return x << 9


# EVT
E_UG = 0x100
E_TG = 0x200
E_BG = 0x400


def wdgv(wde, wds, wdv):
    return (wde & 1) | ((wds & 3) << 1) | ((wdv & 0x3FF) << 3)


def bit(v, i):
    return (v >> i) & 1


def fld(v, lo, w):
    return (v >> lo) & ((1 << w) - 1)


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
        self.ccr_a = [0] * 4
        self.ocm_a = [0] * 4
        self.pol_a = [0] * 4
        self.ref = [0] * 4
        self.ocl = [0] * 4
        self.dtc = [0] * 4
        self.ofc = 0
        self.blc = 0
        self.rsc = 0
        self.s1 = [0] * 4
        self.syn = [0] * 4
        self.flt = [0] * 4
        self.fcnt = [0] * 4
        self.fdc = 0
        self.tprev = 0
        self.tpc = 0
        self.qap = 0
        self.qbp = 0
        self.prev = [0] * 4
        self.evc = [0] * 4
        self.wrl = [0] * 4
        self.ent = [[0] * 4 for _ in range(4)]
        self.etag = [[0] * 4 for _ in range(4)]
        self.wtag = [[0] * 4 for _ in range(4)]
        self.wp = [0] * 4
        self.rp = [0] * 4
        self.lvl = [0] * 4
        self.prdata = 0
        self.pwm = 0
        self.irq = 0

    def mref(self, n):
        return self.ref[n] & (1 - self.ocl[n])

    def trgl(self):
        return self.flt[fld(self.smc, 4, 2)] ^ bit(self.smc, 3)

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
                v |= (self.lvl[n] | (self.etag[n][r] << 4) | (self.wtag[n][r] << 5)) << (8 * n)
            return v
        if idx == 21:
            return self.wdg | (self.wdc << 16)
        return 0

    def step(self, psel, pen, pwr, paddr, wd, cap):
        acc = psel == 1 and pen == 1
        idx = (paddr >> 2) & 0x3FF
        wsel = idx if (acc and pwr == 1) else -1
        rsel = idx if (acc and pwr == 0) else -1
        wd &= M32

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
        SMS = smc & 7
        TINV = bit(smc, 3)
        TSEL = fld(smc, 4, 2)
        TPS = fld(smc, 6, 2)
        TBE = bit(smc, 8)
        ENCM = fld(smc, 9, 2)

        brk = self.brk
        BKE = bit(brk, 0)
        BKP = bit(brk, 1)
        AOE = bit(brk, 2)
        MOE = bit(brk, 3)
        OIS = fld(brk, 4, 4)
        LOCK = fld(brk, 8, 2)
        DTG = fld(brk, 10, 4)
        BKB = fld(brk, 14, 4)
        RSD = fld(brk, 18, 2)
        BKQ = bit(brk, 20)
        BKW = bit(brk, 21)
        BKH = bit(brk, 22)

        stat = self.stat
        BIF = bit(stat, 10)
        cc = list(self.ccmr)
        ccs = [bit(c, 1) for c in cc]
        cce = [bit(c, 0) for c in cc]
        evt = wd if wsel == 4 else 0
        flt = self.flt
        cnt = self.cnt

        prdata_n = self.read_value(idx)

        # ---------------- input conditioning
        s1_n = [bit(cap, n) for n in range(4)]
        syn_n = list(self.s1)
        fdc_n = (self.fdc + 1) & 7
        stick = (self.fdc & ((1 << FDIV) - 1)) == 0
        flt_n = list(flt)
        fcnt_n = list(self.fcnt)
        if stick:
            for n in range(4):
                lim = fld(cc[n], 16, 4)
                if self.syn[n] == flt[n]:
                    fcnt_n[n] = 0
                elif self.fcnt[n] >= lim:
                    flt_n[n] = self.syn[n]
                    fcnt_n[n] = 0
                else:
                    fcnt_n[n] = self.fcnt[n] + 1

        # ---------------- trigger
        TRGL = flt[TSEL] ^ TINV
        tedge = (TRGL == 1 and self.tprev == 0) or (TBE == 1 and TRGL == 0 and self.tprev == 1)
        tpc_n = (self.tpc + 1) & 7 if tedge else self.tpc
        tmask = (1 << TPS) - 1
        tpass = (self.tpc & tmask) == tmask
        trig_ev = (tedge and tpass) or bit(evt, 9) == 1

        # ---------------- quadrature / encoder
        a_ch = flt[0] != self.qap
        b_ch = flt[1] != self.qbp
        qstep = a_ch != b_ch
        qdir = 1 if ((a_ch and flt[0] == flt[1]) or (b_ch and flt[0] != flt[1])) else 0
        qerr = a_ch and b_ch
        if ENCM == 0:
            estep = qstep
            edir = qdir
        elif ENCM == 1:
            estep = qstep and a_ch
            edir = qdir
        elif ENCM == 2:
            estep = qstep and b_ch
            edir = qdir
        else:
            estep = flt[0] == 1 and self.qap == 0
            edir = flt[1]
        enc_mode = SMS >= 6
        enc_err = qerr and enc_mode and ENCM != 3

        if SMS == 2:
            clk_ev = TRGL == 1
        elif SMS == 5:
            clk_ev = trig_ev
        elif enc_mode:
            clk_ev = estep
        else:
            clk_ev = True

        tick = CEN == 1 and clk_ev and self.pcnt == self.psc_a
        D = edir if enc_mode else DIR
        ovf = tick and D == 0 and cnt == self.arr_a
        unf = tick and D == 1 and cnt == 0
        ou = ovf or unf
        Mv = (1 - D) if (ou and CMS != 0) else D
        pend = ou and self.rcnt == 0

        # ---------------- capture events
        mref = [self.mref(n) for n in range(4)]
        X = [0] * 4
        evc_n = list(self.evc)
        cap_ev = [False] * 4
        for n in range(4):
            m = PAIR[n]
            c = cc[n]
            s = fld(c, 10, 2)
            if s == 0:
                x = flt[n]
            elif s == 1:
                x = flt[m]
            elif s == 2:
                x = TRGL
            else:
                x = mref[m]
            X[n] = x
            pv = self.prev[n]
            se = (x == 1 and pv == 0 and bit(c, 12) == 1) or (x == 0 and pv == 1 and bit(c, 13) == 1)
            armed = cce[n] == 1 and ccs[n] == 1
            if not armed:
                evc_n[n] = 0
            elif se:
                evc_n[n] = (self.evc[n] + 1) & 7
            pm = (1 << fld(c, 14, 2)) - 1
            pin = armed and se and (self.evc[n] & pm) == pm
            sw = bit(evt, n) == 1 and ccs[n] == 1
            cap_ev[n] = pin or sw
        cap_restart = False
        for n in range(4):
            if cap_ev[n] and bit(cc[n], 22) == 1:
                cap_restart = True

        restart = bit(evt, 8) == 1 or cap_restart or (trig_ev and SMS in (1, 4, 7))
        update = (pend or restart) and UDIS == 0
        load = update and (LDM == 0 or LDOK == 1)

        # ---------------- watchdog
        WDE = bit(self.wdg, 0)
        WDS = fld(self.wdg, 1, 2)
        WDV = fld(self.wdg, 3, 10)
        if WDS == 0:
            act = tedge
        elif WDS == 1:
            act = qstep
        elif WDS == 2:
            act = cap_ev[0] or cap_ev[1] or cap_ev[2] or cap_ev[3]
        else:
            act = tick
        if WDE == 0 or act:
            wdc_n = 0
        elif stick:
            wdc_n = 0 if self.wdc == WDV else (self.wdc + 1) & 0x3FF
        else:
            wdc_n = self.wdc
        timeout = stick and WDE == 1 and (not act) and self.wdc == WDV

        # ---------------- break
        brk_on = ((BKE == 1 and flt[3] != BKP and self.blc == 0) or bit(evt, 10) == 1
                  or (BKQ == 1 and enc_err) or (BKW == 1 and timeout))
        if update:
            blc_n = BKB
        elif self.blc != 0:
            blc_n = self.blc - 1
        else:
            blc_n = 0
        if brk_on:
            moe_n = 0
        elif wsel == 11 and BIF == 0:
            moe_n = bit(wd, 3)
        elif update and AOE == 1 and BIF == 0 and self.rsc == 0:
            moe_n = 1
        else:
            moe_n = MOE
        if brk_on:
            rsc_n = RSD
        elif update and self.rsc != 0:
            rsc_n = self.rsc - 1
        else:
            rsc_n = self.rsc

        # ---------------- time base
        if wsel == 0:
            ldok_n = bit(wd, 12)
        elif update:
            ldok_n = 0
        else:
            ldok_n = LDOK
        if restart:
            pcnt_n = 0
        elif clk_ev and CEN == 1:
            pcnt_n = 0 if self.pcnt == self.psc_a else (self.pcnt + 1) & 0xFFFF
        else:
            pcnt_n = self.pcnt
        psc_a_n = self.psc if load else self.psc_a
        if wsel == 7 and ARPE == 0:
            arr_a_n = wd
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
        if wsel == 5:
            cnt_n = wd
        elif restart:
            cnt_n = 0 if (CMS != 0 or DIR == 0) else rld
        elif tick:
            if D == 0:
                if cnt == self.arr_a:
                    cnt_n = 0 if CMS == 0 else (cnt - 1) & M32
                else:
                    cnt_n = (cnt + 1) & M32
            else:
                if cnt == 0:
                    cnt_n = rld if CMS == 0 else 1
                else:
                    cnt_n = (cnt - 1) & M32
        else:
            cnt_n = cnt
        if wsel == 0 and CMS == 0 and not enc_mode:
            dir_n = bit(wd, 2)
        elif estep and enc_mode:
            dir_n = edir
        elif restart and CMS != 0:
            dir_n = 0
        elif ou and CMS != 0:
            dir_n = 1 - DIR
        else:
            dir_n = DIR
        if wsel == 0:
            cen_n = bit(wd, 0)
        elif brk_on and BKH == 1:
            cen_n = 0
        elif trig_ev and SMS in (3, 4):
            cen_n = 1
        elif update and OPM == 1:
            cen_n = 0
        else:
            cen_n = CEN

        # ---------------- lock violation
        viol = False
        if wsel == 11 and LOCK >= 1:
            mk = 0x7FFFF7
            if (wd & mk) != (brk & mk):
                viol = True
        if wsel == 21 and LOCK >= 1:
            if (wd & 0x1FFF) != (self.wdg & 0x1FFF):
                viol = True
        if LOCK < 2:
            pmask = 0
        elif LOCK == 2:
            pmask = 0x4
        else:
            pmask = 0x3FC

        setf = 0
        clr = 0

        # ---------------- channels
        ccmr_n = list(cc)
        ccr_a_n = list(self.ccr_a)
        ocm_a_n = list(self.ocm_a)
        pol_a_n = list(self.pol_a)
        ref_n = list(self.ref)
        ocl_n = list(self.ocl)
        dtc_n = list(self.dtc)
        ent_n = [list(r) for r in self.ent]
        etag_n = [list(r) for r in self.etag]
        wtag_n = [list(r) for r in self.wtag]
        wp_n = list(self.wp)
        rp_n = list(self.rp)
        lvl_n = list(self.lvl)
        wrl_n = list(self.wrl)
        pwm_n = 0
        for n in range(4):
            c = cc[n]
            m = PAIR[n]
            if wsel == 12 + n:
                if (wd & pmask) != (c & pmask):
                    viol = True
                ccmr_n[n] = (wd & 0x7FFFFF & ~pmask) | (c & pmask)
            cv = self.ccr_a[m] if (bit(c, 7) == 1 and Mv == 1) else self.ccr_a[n]
            cm = tick and ccs[n] == 0 and cnt == cv
            if cm and (CMS in (0, 3) or (CMS == 1 and Mv == 1) or (CMS == 2 and Mv == 0)):
                setf |= 1 << n
            fm = bit(evt, 12 + n) == 1 and ccs[n] == 0
            refev = cm or fm
            pwe = True
            pvv = 0
            if restart:
                pvv = 1 if (CMS != 0 or DIR == 0) else 0
            elif ou and CMS == 0:
                pvv = 1 - D
            elif refev:
                pvv = Mv
            else:
                pwe = False
            om = self.ocm_a[n]
            r = self.ref[n]
            if ccs[n] == 0:
                if om == 1:
                    if refev:
                        r = 1
                elif om == 2:
                    if refev:
                        r = 0
                elif om == 3:
                    if refev:
                        r = 1 - r
                elif om == 4:
                    r = 0
                elif om == 5:
                    r = 1
                elif om == 6:
                    if pwe:
                        r = pvv
                elif om == 7:
                    if pwe:
                        r = 1 - pvv
            ref_n[n] = r
            if wsel == 12 + n and OCPE == 0 and LOCK != 3:
                ocm_a_n[n] = fld(wd, 4, 3)
            elif load and OCPE == 1:
                ocm_a_n[n] = fld(c, 4, 3)
            if wsel == 12 + n and OCPE == 0 and LOCK < 2:
                pol_a_n[n] = bit(wd, 2)
            elif load and OCPE == 1:
                pol_a_n[n] = bit(c, 2)
            if wsel == 16 + n and ccs[n] == 0 and bit(c, 3) == 0:
                ccr_a_n[n] = wd
            elif load and ccs[n] == 0 and bit(c, 3) == 1:
                ccr_a_n[n] = self.ent[n][0]
            if bit(c, 21) == 0:
                ocl_n[n] = 0
            elif TRGL == 1:
                ocl_n[n] = 1
            elif update:
                ocl_n[n] = 0
            ox = fld(c, 8, 2)
            if ox == 0:
                out = mref[n]
            elif ox == 1:
                out = mref[n] & mref[m]
            elif ox == 2:
                out = mref[n] | mref[m]
            else:
                out = 1 - mref[m]
            if out == 0:
                dtc_n[n] = 0
            elif self.dtc[n] < DTG:
                dtc_n[n] = self.dtc[n] + 1
            pol = self.pol_a[n]
            if cce[n] == 0 or ccs[n] == 1:
                p = 0
            elif MOE == 0 and self.ofc < DTG:
                p = pol
            elif MOE == 0:
                p = bit(OIS, n)
            elif out == 1 and self.dtc[n] >= DTG:
                p = 1 - pol
            else:
                p = pol
            pwm_n |= p << n

            # FIFO
            lv = self.lvl[n]
            isread = rsel == 16 + n and ccs[n] == 1
            pop = isread and lv != 0
            if isread and lv <= 1:
                clr |= 1 << n
            ow = bit(c, 20)
            ce = cap_ev[n]
            stored = ce and (lv < 4 or ow == 1)
            lost = ce and lv == 4 and ow == 0
            drop = ce and lv == 4 and ow == 1 and not pop
            if lost or drop:
                setf |= 1 << (4 + n)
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
                if stored and lv < 4 and not pop:
                    lvl_n[n] = lv + 1
                elif pop and not stored:
                    lvl_n[n] = lv - 1
            if ou:
                wrl_n[n] = 1
            elif ce:
                wrl_n[n] = 0
            if wsel == 16 + n:
                if ccs[n] == 0:
                    ent_n[n][0] = wd
                else:
                    setf |= 1 << 14
            if ce:
                setf |= 1 << n
            if bit(evt, n):
                setf |= 1 << n

        if MOE == 1:
            ofc_n = 0
        elif self.ofc < DTG:
            ofc_n = self.ofc + 1
        else:
            ofc_n = self.ofc

        # ---------------- flags
        if update and (pend or URS == 0):
            setf |= 1 << 8
        if trig_ev:
            setf |= 1 << 9
        if brk_on:
            setf |= 1 << 10
        if enc_err:
            setf |= 1 << 11
        if estep and enc_mode and edir != DIR:
            setf |= 1 << 12
        if timeout:
            setf |= 1 << 13
        if viol:
            setf |= 1 << 14
        if wsel == 1:
            clr |= wd & 0x7FFF
        stat_n = ((stat & ~clr) | setf) & 0x7FFF
        if IRQM == 0:
            irq_n = 1 if (stat & self.ien) != 0 else 0
        else:
            irq_n = 1 if (setf & self.ien) != 0 else 0

        # ---------------- register writes
        base = (wd if wsel == 0 else ctrl) & 0x6FFA
        ctrl_n = base | cen_n | (dir_n << 2) | (ldok_n << 12)
        other = (wd if (wsel == 11 and LOCK == 0) else brk) & 0x7FFFF7
        brk_n = other | (moe_n << 3)
        wdg_n = (wd & 0x1FFF) if (wsel == 21 and LOCK == 0) else self.wdg

        # ---------------- commit
        self.ctrl = ctrl_n
        self.stat = stat_n
        if wsel == 2:
            self.ien = wd & 0x7FFF
        self.cnt = cnt_n
        if wsel == 6:
            self.psc = wd & 0xFFFF
        if wsel == 7:
            self.arr = wd
        if wsel == 8:
            self.rcr = wd & 0xFF
        if wsel == 10:
            self.smc = wd & 0x7FF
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
        self.tprev = TRGL
        self.tpc = tpc_n
        self.qap = flt[0]
        self.qbp = flt[1]
        self.prev = X
        self.evc = evc_n
        self.wrl = wrl_n
        self.ent = ent_n
        self.etag = etag_n
        self.wtag = wtag_n
        self.wp = wp_n
        self.rp = rp_n
        self.lvl = lvl_n
        self.prdata = prdata_n
        self.pwm = pwm_n
        self.irq = irq_n


ROT = [i * 4 for i in range(23)] + [0xFFC, 0x5A5A5014, 0xFFFFF007, 0x1053, 0x80000026, 0x12345050]


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.m = Model()
        self.psel = 0
        self.pen = 0
        self.pwr = 0
        self.paddr = 0
        self.pwdata = 0
        self.cap = 0
        self.ncyc = 0
        self.mon_i = 0

    def drive(self):
        d = self.dut
        d.PSEL.value = self.psel
        d.PENABLE.value = self.pen
        d.PWRITE.value = self.pwr
        d.PADDR.value = self.paddr & M32
        d.PWDATA.value = self.pwdata & M32
        d.cap_i.value = self.cap & 0xF

    def check(self):
        d = self.dut
        got = (int(d.PRDATA.value), int(d.pwm_o.value), int(d.IRQ.value), int(d.PREADY.value))
        exp = (self.m.prdata, self.m.pwm, self.m.irq, 1)
        assert got == exp, (
            "cycle " + str(self.ncyc) + " PADDR " + hex(self.paddr)
            + ": got (PRDATA,pwm_o,IRQ,PREADY)=(" + hex(got[0]) + "," + hex(got[1]) + ","
            + str(got[2]) + "," + str(got[3]) + ") expected (" + hex(exp[0]) + "," + hex(exp[1])
            + "," + str(exp[2]) + ",1)"
        )

    async def cyc(self, n=1):
        for _ in range(n):
            self.drive()
            await RisingEdge(self.dut.PCLK)
            self.m.step(self.psel, self.pen, self.pwr, self.paddr, self.pwdata, self.cap)
            await FallingEdge(self.dut.PCLK)
            self.ncyc += 1
            self.check()

    async def idle(self, n=1):
        for _ in range(n):
            self.psel = 0
            self.pen = 0
            self.pwr = 0
            if self.mon_i % 2 == 0:
                self.paddr = A_CNT
            else:
                self.paddr = ROT[(self.mon_i // 2) % len(ROT)]
            self.mon_i += 1
            await self.cyc()

    async def peek(self, addr):
        self.psel = 0
        self.pen = 0
        self.pwr = 0
        self.paddr = addr
        await self.cyc()

    async def write(self, addr, data):
        self.psel, self.pen, self.pwr, self.paddr, self.pwdata = 1, 0, 1, addr, data & M32
        await self.cyc()
        self.pen = 1
        await self.cyc()
        self.psel, self.pen, self.pwr = 0, 0, 0

    async def fast_write(self, addr, data):
        self.psel, self.pen, self.pwr, self.paddr, self.pwdata = 1, 1, 1, addr, data & M32
        await self.cyc()
        self.psel, self.pen, self.pwr = 0, 0, 0

    async def read(self, addr):
        self.psel, self.pen, self.pwr, self.paddr = 1, 0, 0, addr
        await self.cyc()
        self.pen = 1
        await self.cyc()
        self.psel, self.pen = 0, 0
        return self.m.prdata

    async def hold_read(self, addr, k):
        self.psel, self.pen, self.pwr, self.paddr = 1, 0, 0, addr
        await self.cyc()
        self.pen = 1
        await self.cyc(k)
        self.psel, self.pen = 0, 0


async def setup(dut):
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    dut.cap_i.value = 0
    dut.PRESETn.value = 0
    for _ in range(2):
        await RisingEdge(dut.PCLK)
    await FallingEdge(dut.PCLK)
    assert int(dut.PRDATA.value) == 0
    assert int(dut.pwm_o.value) == 0
    assert int(dut.IRQ.value) == 0
    assert int(dut.PREADY.value) == 1
    dut.PRESETn.value = 1
    b = Bench(dut)
    b.check()
    return b


async def async_reset(b):
    d = b.dut
    await Timer(2, "ns")
    d.PRESETn.value = 0
    await Timer(1, "ns")
    b.m.reset()
    b.check()
    b.psel, b.pen, b.pwr, b.paddr, b.pwdata = 1, 1, 1, A_CTRL, 0x7FFF
    for _ in range(3):
        b.drive()
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        b.check()
    b.psel, b.pen, b.pwr = 0, 0, 0
    b.drive()
    d.PRESETn.value = 1
    await Timer(1, "ns")
    b.check()


async def pulses(b, mask, high, low, count):
    for _ in range(count):
        b.cap |= mask
        await b.idle(high)
        b.cap &= ~mask
        await b.idle(low)


async def quad(b, states, hold):
    for s in states:
        b.cap = (b.cap & ~3) | s
        await b.idle(hold)


FWD = [1, 3, 2, 0]
BWD = [2, 3, 1, 0]


# =====================================================================
@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_reset_values(dut):
    b = await setup(dut)
    for a in range(0, 0x60, 4):
        await b.peek(a)
    for a in range(0, 0x60, 4):
        await b.peek(a | 0xFFFFF000 | (a % 3 + 1))
    await b.peek(0xFFC)
    await b.idle(10)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_register_rw(dut):
    b = await setup(dut)
    rng = random.Random(11)
    regs = [A_IEN, A_PSC, A_ARR, A_RCR, A_SMC, A_WDG, A_CNT,
            a_ccmr(0), a_ccmr(1), a_ccmr(2), a_ccmr(3), a_ccr(0), a_ccr(1), a_ccr(2), a_ccr(3)]
    for rnd in range(4):
        for a in regs:
            v = rng.getrandbits(32)
            if rnd == 3:
                v = M32
            alias = a | (rng.getrandbits(20) << 12) | rng.getrandbits(2)
            await b.write(alias, v)
            await b.read(a | (rng.getrandbits(20) << 12) | rng.getrandbits(2))
        for a in regs:
            await b.read(a)
        for a in (A_MIS, A_MON, A_CAPS, 0x58, 0x5C, 0x100, 0xFFC):
            await b.write(a, M32)
            await b.read(a)
        await b.write(A_EVT, 0)
        await b.read(A_EVT)
        await b.idle(8)
    # CTRL and BRK
    await b.write(A_CTRL, 0xFFFFFFFF & ~C_CEN)
    await b.read(A_CTRL)
    await b.write(A_CTRL, 0)
    await b.read(A_CTRL)
    await b.write(A_CTRL, C_DIR | C_CEN | 0xFFFF8000)
    await b.read(A_CTRL)
    await b.write(A_BRK, 0xFFFFFCFF & ~B_BKE)
    await b.read(A_BRK)
    await b.write(A_STAT, M32)
    await b.write(A_BRK, 0x55AA00F6 & ~0x300)
    await b.read(A_BRK)
    await b.write(A_IEN, M32)
    await b.idle(30)
    await b.write(A_STAT, 0x5555)
    await b.idle(10)
    await b.write(A_STAT, M32)
    await b.idle(10)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_apb_protocol(dut):
    b = await setup(dut)
    # setup phase only: no write
    b.psel, b.pen, b.pwr, b.paddr, b.pwdata = 1, 0, 1, A_IEN, 0x7FFF
    await b.cyc(3)
    # penable without psel: no write
    b.psel, b.pen = 0, 1
    await b.cyc(2)
    await b.peek(A_IEN)
    # single cycle access counts
    await b.fast_write(A_IEN, 0x1234)
    await b.peek(A_IEN)
    await b.fast_write(A_IEN | 3, 0x00FF)
    await b.peek(A_IEN)
    # read access does not write
    b.psel, b.pen, b.pwr, b.paddr, b.pwdata = 1, 1, 0, A_IEN, 0x7FFF
    await b.cyc(2)
    await b.peek(A_IEN)
    # held write: each edge counts (software triggers)
    await b.write(A_SMC, 5)  # external clock: counts trigger events
    await b.write(A_CTRL, C_CEN)
    b.psel, b.pen, b.pwr, b.paddr, b.pwdata = 1, 0, 1, A_EVT, E_TG
    await b.cyc()
    b.pen = 1
    await b.cyc(5)
    b.psel, b.pen, b.pwr = 0, 0, 0
    await b.idle(6)
    await b.read(A_CNT)
    await b.read(A_STAT)
    # back-to-back fast writes
    await b.fast_write(A_PSC, 3)
    await b.fast_write(A_RCR, 0x1FF)
    await b.fast_write(A_ARR, 0xABCD)
    await b.idle(8)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_up_count_pwm(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 9)
    await b.write(A_PSC, 1)
    for n, v in enumerate([4, 0, 9, 10]):
        await b.write(a_ccr(n), v)
    await b.write(a_ccmr(0), CCE | ocm(6))
    await b.write(a_ccmr(1), CCE | POL | ocm(7))
    await b.write(a_ccmr(2), CCE | ocm(3))
    await b.write(a_ccmr(3), CCE | ocm(6))
    await b.write(A_BRK, B_MOE)
    await b.write(A_EVT, E_UG)
    await b.write(A_CTRL, C_CEN)
    await b.idle(70)
    await b.write(a_ccr(0), 7)
    await b.idle(30)
    await b.write(A_ARR, 4)
    await b.idle(30)
    await b.write(A_PSC, 0)
    await b.idle(30)
    await b.write(A_STAT, 0x7FFF)
    await b.idle(4)
    for mode in (1, 2, 4, 5, 0, 3, 7):
        await b.write(a_ccmr(2), CCE | ocm(mode))
        await b.idle(12)
    await b.write(A_EVT, 0xF000)
    await b.idle(4)
    await b.write(A_EVT, 0x5000 | 0x00F0)
    await b.idle(4)
    await b.write(a_ccmr(0), CCE | ocm(1))
    await b.write(A_EVT, 0x1000)
    await b.idle(3)
    await b.write(a_ccmr(0), CCE | ocm(2))
    await b.write(A_EVT, 0x1000)
    await b.idle(3)
    await b.write(a_ccmr(0), CCE | ocm(6))
    await b.write(A_ARR, 0)
    await b.idle(10)
    await b.write(A_ARR, 0xFFFFFFFF)
    await b.write(A_CNT, 0xFFFFFFFB)
    await b.idle(12)
    await b.write(A_CTRL, 0)
    await b.idle(5)
    await b.write(A_PSC, 3)
    await b.write(A_ARR, 5)
    await b.write(a_ccr(0), 2)
    await b.write(A_EVT, E_UG)
    await b.write(A_CTRL, C_CEN)
    await b.idle(60)
    await b.write(a_ccmr(0), ocm(6))  # CCE off
    await b.idle(10)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_down_center(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 6)
    for n, v in enumerate([2, 5, 0, 6]):
        await b.write(a_ccr(n), v)
    await b.write(a_ccmr(0), CCE | ocm(6))
    await b.write(a_ccmr(1), CCE | POL | ocm(7))
    await b.write(a_ccmr(2), CCE | ocm(3))
    await b.write(a_ccmr(3), CCE | ocm(6))
    await b.write(A_BRK, B_MOE)
    await b.write(A_CTRL, C_CEN | C_DIR)
    await b.write(A_EVT, E_UG)
    await b.idle(40)
    for c in (1, 2, 3):
        await b.write(A_CTRL, C_CEN | cms(c))
        await b.write(A_EVT, E_UG)
        await b.idle(40)
        await b.write(A_STAT, 0x7FFF)
    await b.write(a_ccmr(0), CCE | ocm(6) | ASY)
    await b.write(a_ccmr(2), CCE | ocm(6) | ASY)
    await b.write(a_ccr(1), 4)
    await b.write(a_ccr(3), 1)
    await b.write(A_CTRL, C_CEN | cms(1))
    await b.idle(40)
    await b.write(A_CTRL, C_CEN | cms(2) | C_DIR)
    await b.idle(30)
    await b.write(A_RCR, 2)
    await b.write(A_EVT, E_UG)
    await b.idle(60)
    await b.write(A_CTRL, C_CEN | C_DIR)
    await b.idle(10)
    await b.write(A_CTRL, C_CEN | C_DIR)
    await b.idle(30)
    await b.write(A_PSC, 2)
    await b.write(A_EVT, E_UG)
    await b.idle(50)
    await b.write(A_CTRL, C_CEN | cms(3))
    await b.write(A_RCR, 0)
    await b.write(A_PSC, 0)
    await b.write(A_ARR, 0)
    await b.write(A_EVT, E_UG)
    await b.idle(20)
    await b.write(A_ARR, 3)
    await b.write(A_CNT, 0)
    await b.idle(30)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_preload_update(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_BRK, B_MOE)
    await b.write(A_CTRL, C_ARPE)
    await b.write(A_ARR, 5)
    await b.write(a_ccmr(0), CCE | ocm(6) | CCPE)
    await b.write(a_ccr(0), 3)
    await b.write(a_ccmr(1), CCE | ocm(6))
    await b.write(a_ccr(1), 2)
    await b.write(A_CTRL, C_ARPE | C_CEN)
    await b.idle(10)
    await b.write(A_EVT, E_UG)
    await b.idle(30)
    await b.write(A_ARR, 8)
    await b.write(a_ccr(0), 6)
    await b.idle(30)
    await b.write(A_CTRL, C_ARPE | C_CEN | C_LDM)
    await b.write(A_ARR, 3)
    await b.write(a_ccr(0), 1)
    await b.write(A_PSC, 1)
    await b.idle(30)
    await b.write(A_CTRL, C_ARPE | C_CEN | C_LDM | C_LDOK)
    await b.idle(30)
    await b.write(A_CTRL, C_ARPE | C_CEN | C_OCPE)
    await b.write(a_ccmr(0), CCE | ocm(7) | POL | CCPE)
    await b.write(a_ccmr(1), CCE | ocm(3))
    await b.idle(20)
    await b.write(A_CTRL, C_ARPE | C_CEN | C_UDIS)
    await b.write(A_ARR, 6)
    await b.idle(20)
    await b.write(A_EVT, E_UG)
    await b.idle(10)
    await b.write(A_CTRL, C_ARPE | C_CEN | C_URS)
    await b.idle(20)
    await b.write(A_STAT, 0x7FFF)
    await b.write(A_EVT, E_UG)
    await b.idle(10)
    await b.write(A_RCR, 3)
    await b.write(A_CTRL, C_ARPE | C_CEN)
    await b.write(A_PSC, 0)
    await b.write(A_EVT, E_UG)
    await b.idle(70)
    await b.write(A_RCR, 0)
    await b.write(A_CTRL, C_ARPE | C_CEN | C_OPM)
    await b.idle(30)
    await b.write(A_CTRL, C_ARPE | C_CEN | C_OPM | C_DIR)
    await b.idle(30)
    await b.write(A_CTRL, C_CEN | C_UIFR)
    await b.write(A_ARR, 0x7FFFFFFF)
    await b.write(A_CNT, 0x7FFFFFFD)
    for _ in range(6):
        await b.read(A_CNT)
    await b.write(A_STAT, 0x100)
    await b.read(A_CNT)
    await b.write(A_CTRL, C_CEN | C_LDM)
    await b.write(A_ARR, 4)
    await b.write(A_CNT, 0)
    await b.idle(20)
    await b.write(A_CNT, 2)
    await b.idle(20)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_slave_modes(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 12)
    await b.write(a_ccr(0), 5)
    await b.write(a_ccmr(0), CCE | ocm(6))
    await b.write(A_BRK, B_MOE)
    cfgs = [
        (1, 0, 0, 0, 0, C_CEN),
        (1, 1, 1, 0, 0, C_CEN),
        (2, 2, 0, 0, 0, C_CEN),
        (2, 3, 1, 0, 0, C_CEN),
        (3, 0, 0, 0, 0, C_OPM),
        (4, 1, 0, 1, 0, C_OPM),
        (4, 2, 0, 0, 1, 0),
        (5, 2, 0, 0, 1, C_CEN),
        (5, 3, 0, 2, 0, C_CEN),
        (5, 0, 1, 3, 1, C_CEN),
        (0, 0, 0, 0, 1, C_CEN),
        (1, 2, 0, 1, 1, C_CEN | cms(1)),
    ]
    for (sms, ts, ti, tp, tb, ctl) in cfgs:
        await b.write(A_SMC, sms | tsel(ts) | (S_TINV if ti else 0) | tps(tp) | (S_TBE if tb else 0))
        await b.write(A_CTRL, ctl)
        await pulses(b, 1 << ts, 4, 7, 4)
        await pulses(b, 1 << ts, 1, 2, 3)
        await b.write(A_EVT, E_TG)
        await b.idle(12)
        await pulses(b, 1 << ts, 9, 5, 2)
        await b.write(A_STAT, 0x7FFF)
        b.cap = 0
        await b.idle(6)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_encoder(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 9)
    await b.write(a_ccr(2), 4)
    await b.write(a_ccmr(2), CCE | ocm(6))
    await b.write(A_BRK, B_MOE)
    for em in range(4):
        await b.write(A_SMC, 6 | encm(em))
        await b.write(A_CTRL, C_CEN)
        await quad(b, [FWD[i % 4] for i in range(14)], 3)
        await quad(b, [BWD[i % 4] for i in range(14)], 2)
        await quad(b, [3, 0, 1, 2], 4)  # errors
        await quad(b, [1, 0, 1, 0, 1, 0], 2)
        await b.write(A_STAT, 0x7FFF)
        b.cap = 0
        await b.idle(5)
    await b.write(A_PSC, 1)
    await b.write(A_SMC, 7 | tsel(2) | encm(0))
    await b.write(A_EVT, E_UG)
    await quad(b, [FWD[i % 4] for i in range(10)], 2)
    b.cap |= 4
    await b.idle(3)
    b.cap &= ~4
    await quad(b, [FWD[i % 4] for i in range(10)], 2)
    await quad(b, [BWD[i % 4] for i in range(12)], 1)
    await b.write(A_SMC, 6 | encm(0))
    await b.write(A_PSC, 0)
    await b.write(A_CTRL, C_CEN | cms(1))
    await quad(b, [FWD[i % 4] for i in range(12)], 2)
    await b.write(A_BRK, B_MOE | B_BKQ | B_AOE)
    await b.write(A_STAT, 0x7FFF)
    b.cap = 0
    await b.idle(4)
    await quad(b, [3, 3], 4)
    await quad(b, [FWD[i % 4] for i in range(20)], 2)
    await b.write(A_STAT, 0x7FFF)
    await quad(b, [FWD[i % 4] for i in range(20)], 2)
    await b.write(A_SMC, 6 | encm(3))
    await quad(b, [0, 3, 0, 3], 3)
    await b.idle(10)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_capture_fifo(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 0x3F)
    await b.write(A_CTRL, C_CEN)
    await b.write(a_ccmr(0), CCE | CCS | ER)
    await b.write(a_ccmr(1), CCE | CCS | ER | EF | OVW)
    await b.write(a_ccmr(2), CCE | CCS | ER | icpsc(2))
    await b.write(a_ccmr(3), CCS | ER)
    await pulses(b, 0xF, 3, 5, 6)
    await b.read(A_CAPS)
    for _ in range(5):
        await b.read(a_ccr(0))
        await b.read(A_CAPS)
    for _ in range(5):
        await b.read(a_ccr(1))
        await b.read(A_CAPS)
    for n in (2, 3):
        for _ in range(3):
            await b.read(a_ccr(n))
    await pulses(b, 0x3, 4, 30, 6)
    await b.read(A_CAPS)
    await b.hold_read(a_ccr(1), 3)
    await b.hold_read(a_ccr(0), 6)
    await b.read(A_CAPS)
    await b.write(A_EVT, 0xF)
    await b.write(A_EVT, 0x3)
    await b.read(A_CAPS)
    await b.write(a_ccr(0), 0x1234)
    await b.write(a_ccr(3), 0x55)
    await b.read(A_STAT)
    for off in range(6):
        b.cap = 1
        await b.idle(off)
        await b.read(a_ccr(0))
        b.cap = 0
        await b.idle(5)
        await b.read(a_ccr(0))
    # pop together with capture at full FIFO
    for off in range(6):
        b.cap |= 2
        await b.idle(off)
        await b.read(a_ccr(1))
        b.cap &= ~2
        await b.idle(4)
    await b.write(A_CTRL, C_CEN | cms(1))
    await pulses(b, 0x3, 2, 9, 8)
    for _ in range(4):
        await b.read(A_CAPS)
        await b.read(a_ccr(1))
    # switch to compare mode and back
    await b.write(a_ccmr(0), CCE | ocm(6))
    await b.write(a_ccr(0), 0x21)
    await b.idle(5)
    await b.write(a_ccmr(0), CCE | CCS | ER | EF)
    await b.read(a_ccr(0))
    await b.read(A_CAPS)
    await pulses(b, 0x1, 2, 3, 2)
    await b.read(a_ccr(0))
    await b.read(a_ccr(0))
    await b.read(a_ccr(0))
    await b.write(A_STAT, 0x7FFF)
    await b.idle(10)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_capture_inputs(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 0xFF)
    await b.write(A_CTRL, C_CEN)
    await b.write(A_SMC, tsel(2) | S_TINV)
    await b.write(a_ccmr(0), CCE | CCS | ER | EF | ics(1))
    await b.write(a_ccmr(1), CCE | CCS | ER | ics(2))
    await b.write(a_ccmr(2), CCE | CCS | ER | EF | ics(3))
    await b.write(a_ccr(3), 3)
    await b.write(a_ccmr(3), CCE | ocm(3))
    await pulses(b, 0x6, 3, 6, 5)
    for n in range(3):
        for _ in range(4):
            await b.read(a_ccr(n))
            await b.read(A_CAPS)
    # filters with several sample dividers
    for fd in range(4):
        await b.write(A_CTRL, C_CEN | fdiv(fd))
        await b.write(a_ccmr(0), CCE | CCS | ER | EF | icf(3))
        await b.write(a_ccmr(1), CCE | CCS | ER | icf(1) | icpsc(1))
        for w in range(1, 8):
            await pulses(b, 0x3, w, w + 2, 1)
        await b.read(A_CAPS)
        for _ in range(4):
            await b.read(a_ccr(0))
            await b.read(a_ccr(1))
    await b.write(A_CTRL, C_CEN)
    await b.write(a_ccmr(0), CCE | CCS | ER | icf(15))
    await pulses(b, 0x1, 20, 20, 2)
    await pulses(b, 0x1, 10, 3, 2)
    # capture restart
    await b.write(A_SMC, 0)
    await b.write(A_ARR, 40)
    await b.write(a_ccmr(1), CCE | CCS | ER | CRS)
    await b.write(a_ccmr(2), CCE | ocm(6) | OCCE)
    await b.write(a_ccr(2), 5)
    await pulses(b, 0x2, 3, 15, 4)
    await b.write(A_CTRL, C_CEN | cms(2))
    await pulses(b, 0x2, 3, 15, 3)
    await b.write(A_CTRL, C_CEN | C_DIR)
    await pulses(b, 0x2, 3, 15, 3)
    for _ in range(4):
        await b.read(a_ccr(1))
    await b.write(A_CTRL, C_CEN | C_UDIS)
    await pulses(b, 0x2, 3, 10, 2)
    await b.idle(10)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_break_deadtime(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 9)
    await b.write(a_ccr(0), 4)
    await b.write(a_ccr(2), 3)
    await b.write(a_ccr(3), 6)
    await b.write(a_ccmr(0), CCE | ocm(6))
    await b.write(a_ccmr(1), CCE | ocx(3) | ocm(6))
    await b.write(a_ccmr(2), CCE | ocm(7) | POL)
    await b.write(a_ccmr(3), CCE | ocx(1) | ocm(6))
    await b.write(A_BRK, B_MOE | dtg(3) | ois(0xA))
    await b.write(A_CTRL, C_CEN)
    await b.idle(40)
    for d in (0, 1, 6, 15):
        await b.write(A_BRK, B_MOE | dtg(d) | ois(0xA))
        await b.idle(30)
    await b.write(a_ccmr(3), CCE | ocx(2) | ocm(6))
    await b.idle(25)
    await b.write(A_BRK, B_MOE | dtg(4) | ois(5))
    await b.idle(10)
    await b.write(A_EVT, E_BG)
    await b.idle(20)
    await b.write(A_BRK, B_MOE | dtg(4) | ois(5))
    await b.idle(5)
    await b.write(A_STAT, 0x400)
    await b.write(A_BRK, B_MOE | dtg(4) | ois(5))
    await b.idle(20)
    await b.write(A_BRK, B_MOE | B_BKE | B_BKP | dtg(1))
    await b.idle(10)
    await b.write(A_BRK, B_BKE)
    await b.write(A_STAT, 0x400)
    await b.write(A_BRK, B_BKE | B_MOE)
    await b.idle(10)
    await pulses(b, 0x8, 4, 10, 1)
    await b.idle(10)
    await b.write(A_STAT, 0x400)
    await b.write(A_BRK, B_BKE | B_AOE | B_MOE | bkb(6) | rsd(2) | ois(3))
    await b.idle(20)
    await pulses(b, 0x8, 3, 5, 1)
    await b.idle(30)
    await b.write(A_STAT, 0x400)
    await b.idle(60)
    for off in range(0, 12, 2):
        await pulses(b, 0x8, 2, off + 1, 1)
        await b.write(A_STAT, 0x400)
    b.cap |= 8
    await b.idle(40)
    b.cap &= ~8
    await b.idle(10)
    await b.write(A_STAT, 0x7FFF)
    await b.idle(40)
    await b.write(A_BRK, B_MOE | B_BKH)
    await b.write(A_EVT, E_BG)
    await b.idle(10)
    await b.write(A_CTRL, C_CEN)
    await b.write(A_STAT, 0x400)
    await b.write(A_BRK, B_MOE)
    await b.write(A_SMC, tsel(2))
    await b.write(a_ccmr(0), CCE | ocm(6) | OCCE)
    await b.write(a_ccmr(2), CCE | ocm(5) | OCCE)
    await pulses(b, 0x4, 3, 9, 4)
    await b.idle(10)
    await b.write(a_ccmr(1), CCE | ocm(6) | ocx(2))
    await b.write(a_ccr(1), 7)
    await b.write(A_BRK, B_MOE | dtg(2))
    await b.idle(30)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_lock(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 7)
    await b.write(a_ccr(0), 3)
    await b.write(A_CTRL, C_CEN)
    base = dtg(2) | ois(5) | lockv(1) | bkb(3)
    await b.write(A_BRK, B_MOE | base)
    await b.write(A_WDG, wdgv(1, 2, 7))
    await b.read(A_WDG)
    await b.write(A_STAT, 0x4000)
    await b.write(A_WDG, 0)
    await b.write(A_BRK, base)
    await b.write(A_BRK, B_MOE | base)
    await b.write(A_BRK, B_MOE | (base & ~dtg(3)) | dtg(7))
    await b.read(A_BRK)
    await b.write(A_STAT, 0x4000)
    await b.write(A_BRK, B_MOE | base | 0xFF800000)
    await b.write(a_ccmr(0), CCE | POL | ocm(6) | CCPE | ASY | ocx(1))
    await b.read(a_ccmr(0))
    await b.idle(10)
    await async_reset(b)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 7)
    await b.write(a_ccr(0), 3)
    await b.write(A_CTRL, C_CEN)
    await b.write(A_BRK, lockv(2) | B_MOE)
    await b.write(a_ccmr(0), CCE | POL | ocm(6))
    await b.read(a_ccmr(0))
    await b.write(A_STAT, 0x4000)
    await b.write(a_ccmr(0), CCE | ocm(6) | icf(2) | ocx(1))
    await b.idle(10)
    await b.write(A_WDG, wdgv(1, 3, 2))
    await b.idle(5)
    await async_reset(b)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 7)
    await b.write(a_ccr(0), 3)
    await b.write(A_CTRL, C_CEN)
    await b.write(a_ccmr(0), CCE | ocm(6) | POL)
    await b.write(A_BRK, lockv(3) | B_MOE)
    await b.idle(10)
    await b.write(a_ccmr(0), CCE | ocm(3) | ocx(2) | icf(5) | ASY | CCPE)
    await b.read(a_ccmr(0))
    await b.idle(20)
    await b.write(A_STAT, 0x4000)
    await b.write(a_ccmr(0), ocm(6) | POL | OCCE)
    await b.idle(10)
    await b.write(a_ccmr(1), CCS | CCE)
    await b.write(a_ccr(1), 0x77)
    await b.read(a_ccr(1))
    await b.write(A_STAT, 0x4000)
    await b.write(A_BRK, lockv(3))
    await b.write(A_BRK, lockv(3) | B_MOE)
    await b.idle(10)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_watchdog(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_WDG, wdgv(1, 3, 5))
    await b.idle(40)
    await b.write(A_CTRL, C_CEN)
    await b.idle(20)
    await b.write(A_PSC, 3)
    await b.write(A_EVT, E_UG)
    await b.idle(30)
    await b.write(A_PSC, 9)
    await b.write(A_EVT, E_UG)
    await b.idle(60)
    await b.write(A_CTRL, C_CEN | fdiv(2))
    await b.idle(60)
    await b.write(A_CTRL, fdiv(1))
    await b.write(A_WDG, wdgv(1, 0, 4))
    for g in (3, 6, 10, 15, 20):
        await pulses(b, 1, 2, g, 1)
    await b.write(A_CTRL, 0)
    await b.write(A_WDG, wdgv(1, 1, 3))
    for h in (2, 4, 6, 8, 12):
        await quad(b, [FWD[i % 4] for i in range(3)], h)
    await b.write(A_WDG, wdgv(1, 2, 6))
    await b.write(a_ccmr(0), CCE | CCS | ER)
    for g in (4, 8, 12, 16):
        await pulses(b, 1, 2, g, 1)
    await b.write(A_WDG, wdgv(1, 2, 0))
    await b.idle(10)
    await b.write(a_ccmr(1), CCE | ocm(5))
    await b.write(A_BRK, B_MOE | B_BKW)
    await b.idle(10)
    await b.write(A_WDG, 0)
    await b.idle(10)
    await b.write(A_WDG, wdgv(1, 3, 100))
    await b.idle(60)
    await b.write(A_WDG, wdgv(1, 3, 10))
    await b.idle(1000)
    await b.read(A_WDG)
    await b.idle(30)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_irq(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x100)
    await b.write(A_ARR, 5)
    await b.write(A_CTRL, C_CEN)
    await b.idle(20)
    await b.read(A_MIS)
    await b.write(A_STAT, 0x100)
    await b.idle(3)
    await b.write(A_IEN, 0)
    await b.idle(10)
    await b.read(A_MIS)
    await b.write(A_IEN, 0x7FFF)
    await b.idle(3)
    await b.write(A_CTRL, C_CEN | C_IRQM)
    await b.idle(30)
    await b.write(A_STAT, 0x7FFF)
    await b.idle(10)
    await b.write(A_ARR, 0)
    await b.idle(5)
    await b.write(A_STAT, 0x100)
    await b.read(A_STAT)
    await b.write(A_CTRL, C_CEN)
    await b.write(A_STAT, 0x100)
    await b.read(A_STAT)
    await b.write(A_CTRL, C_IRQM)
    await b.write(A_STAT, 0x7FFF)
    await b.write(A_IEN, 0x200)
    await b.write(A_EVT, E_TG)
    await b.idle(4)
    await b.write(A_EVT, 0xF)
    await b.write(A_IEN, 0x5)
    await b.write(A_EVT, 0xA)
    await b.idle(3)
    await b.write(A_EVT, 0x5)
    await b.idle(3)
    await b.write(A_CTRL, 0)
    await b.idle(3)
    await b.write(A_IEN, 0x8)
    await b.idle(3)
    await b.write(A_STAT, 0x7FFF)
    await b.idle(5)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_async_reset(dut):
    b = await setup(dut)
    await b.write(A_IEN, 0x7FFF)
    await b.write(A_ARR, 5)
    await b.write(a_ccmr(0), CCE | ocm(5))
    await b.write(a_ccmr(1), CCE | CCS | ER)
    await b.write(A_BRK, B_MOE)
    await b.write(A_PSC, 2)
    await b.write(A_RCR, 1)
    await b.write(A_CTRL, C_CEN)
    b.cap = 0x2
    await b.idle(20)
    b.paddr = A_ARR
    await b.cyc()
    await async_reset(b)
    await b.idle(5)
    for a in range(0, 0x58, 4):
        await b.peek(a)
    b.cap = 0
    await b.idle(10)
    await b.write(A_CTRL, C_CEN)
    await b.idle(10)


async def run_fuzz(dut, seed, nops):
    rng = random.Random(seed)
    b = await setup(dut)
    await b.write(A_IEN, rng.getrandbits(15))
    await b.write(A_ARR, rng.randint(2, 15))
    await b.write(A_BRK, B_MOE | dtg(rng.randint(0, 3)))
    await b.write(A_CTRL, C_CEN)
    regs_fast = [A_IEN, A_CCR0 if False else a_ccr(0), a_ccr(1), A_STAT, A_CNT]
    for _ in range(nops):
        if rng.random() < 0.35:
            b.cap ^= 1 << rng.randrange(4)
        r = rng.random()
        if r < 0.30:
            await b.idle(rng.randint(1, 6))
        elif r < 0.36:
            v = rng.getrandbits(15)
            if rng.random() < 0.8:
                v |= 1
            if rng.random() < 0.6:
                v &= ~C_UDIS
            await b.write(A_CTRL, v)
        elif r < 0.39:
            await b.write(A_PSC, rng.randint(0, 3))
        elif r < 0.43:
            if rng.random() < 0.9:
                await b.write(A_ARR, rng.randint(0, 24))
            else:
                await b.write(A_ARR, rng.getrandbits(32))
        elif r < 0.45:
            await b.write(A_RCR, rng.randint(0, 3))
        elif r < 0.48:
            if rng.random() < 0.8:
                await b.write(A_CNT, rng.randint(0, 24))
            else:
                await b.write(A_CNT, M32 - rng.randint(0, 3))
        elif r < 0.56:
            v = (rng.getrandbits(32) & ~(0xF << 16)) | (rng.randint(0, 3) << 16)
            await b.write(a_ccmr(rng.randrange(4)), v)
        elif r < 0.62:
            await b.write(a_ccr(rng.randrange(4)), rng.randint(0, 24))
        elif r < 0.65:
            await b.write(A_SMC, rng.getrandbits(32))
        elif r < 0.68:
            v = rng.getrandbits(32)
            lk = fld(b.m.brk, 8, 2)
            if lk:
                v = (v & ~0x300) | (lk << 8)
            elif rng.random() < 0.92:
                v &= ~0x300
            if rng.random() < 0.6:
                v &= ~B_BKE
            if rng.random() < 0.7:
                v |= B_MOE
            await b.write(A_BRK, v)
        elif r < 0.70:
            v = rng.getrandbits(32)
            if rng.random() < 0.7:
                v = (v & ~(0x3FF << 3)) | (rng.randint(0, 12) << 3)
            await b.write(A_WDG, v)
        elif r < 0.76:
            v = 0
            for i in range(16):
                if rng.random() < 0.12:
                    v |= 1 << i
            if rng.random() < 0.3:
                v |= rng.getrandbits(16) << 16
            await b.write(A_EVT, v)
        elif r < 0.79:
            await b.write(A_STAT, rng.getrandbits(32))
        elif r < 0.81:
            await b.write(A_IEN, rng.getrandbits(32))
        elif r < 0.93:
            if rng.random() < 0.6:
                a = rng.choice([a_ccr(0), a_ccr(1), a_ccr(2), a_ccr(3), A_CAPS, A_MON, A_STAT])
            else:
                a = rng.randrange(0x60) & ~3
            a |= rng.getrandbits(2) | (rng.getrandbits(4) << 12)
            await b.read(a)
        elif r < 0.97:
            a = rng.choice(regs_fast)
            await b.fast_write(a, rng.randint(0, 24))
        else:
            await b.hold_read(a_ccr(rng.randrange(4)), rng.randint(2, 4))
    await b.idle(10)


A_CCR0 = 0x40


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_fuzz_1(dut):
    await run_fuzz(dut, 101, 700)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_fuzz_2(dut):
    await run_fuzz(dut, 202, 700)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_fuzz_3(dut):
    await run_fuzz(dut, 303, 700)


@cocotb.test(timeout_time=TMO, timeout_unit="ms")
async def test_fuzz_4(dut):
    await run_fuzz(dut, 404, 700)
