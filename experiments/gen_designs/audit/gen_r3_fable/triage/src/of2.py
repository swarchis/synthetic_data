import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer, with_timeout

CLK_NS = 10
PAIR = (1, 0, 3, 2)
M32 = 0xFFFFFFFF


def b(v, i):
    return (v >> i) & 1


def f(v, lo, w):
    return (v >> lo) & ((1 << w) - 1)


# ---------------------------------------------------------------------------
# Reference model
# ---------------------------------------------------------------------------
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
        self.ccmr = [0] * 4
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
        self.sy1 = [0] * 4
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

    def read_val(self, idx):
        if idx == 0:
            return self.ctrl
        if idx == 1:
            return self.stat
        if idx == 2:
            return self.ien
        if idx == 3:
            return self.stat & self.ien
        if idx == 5:
            if b(self.ctrl, 14):
                return (self.cnt & 0x7FFFFFFF) | (b(self.stat, 8) << 31)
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
            v |= (self.flt[f(self.smc, 4, 2)] ^ b(self.smc, 3)) << 8
            return v
        if idx == 10:
            return self.smc
        if idx == 11:
            return self.brk
        if 12 <= idx <= 15:
            return self.ccmr[idx - 12]
        if 16 <= idx <= 19:
            n = idx - 16
            if b(self.ccmr[n], 1):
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

    def step(self, psel, pen, pwr, paddr, pwdata, cap):
        idx = (paddr >> 2) & 0x3FF
        acc = psel == 1 and pen == 1
        wsel = idx if (acc and pwr == 1) else -1
        rsel = idx if (acc and pwr == 0) else -1
        evt = wsel == 4
        new_prdata = self.read_val(idx)

        ctrl = self.ctrl
        CEN = b(ctrl, 0)
        OPM = b(ctrl, 1)
        DIR = b(ctrl, 2)
        CMS = f(ctrl, 3, 2)
        ARPE = b(ctrl, 5)
        UDIS = b(ctrl, 6)
        URS = b(ctrl, 7)
        FDIV = f(ctrl, 8, 2)
        OCPE = b(ctrl, 10)
        LDM = b(ctrl, 11)
        LDOK = b(ctrl, 12)
        IRQM = b(ctrl, 13)
        smc = self.smc
        SMS = f(smc, 0, 3)
        TINV = b(smc, 3)
        TSEL = f(smc, 4, 2)
        TPS = f(smc, 6, 2)
        TBE = b(smc, 8)
        ENCM = f(smc, 9, 2)
        brk = self.brk
        BKE = b(brk, 0)
        BKP = b(brk, 1)
        AOE = b(brk, 2)
        MOE = b(brk, 3)
        OIS = f(brk, 4, 4)
        LOCK = f(brk, 8, 2)
        DTG = f(brk, 10, 4)
        BKB = f(brk, 14, 4)
        RSD = f(brk, 18, 2)
        BKQ = b(brk, 20)
        BKW = b(brk, 21)
        BKH = b(brk, 22)
        wdg = self.wdg
        WDE = b(wdg, 0)
        WDS = f(wdg, 1, 2)
        WDV = f(wdg, 3, 10)
        cc = self.ccmr
        CCE = [b(c, 0) for c in cc]
        CCS = [b(c, 1) for c in cc]
        POL = [b(c, 2) for c in cc]
        CCPE = [b(c, 3) for c in cc]
        OCM = [f(c, 4, 3) for c in cc]
        ASY = [b(c, 7) for c in cc]
        OCX = [f(c, 8, 2) for c in cc]
        ICS = [f(c, 10, 2) for c in cc]
        ERIS = [b(c, 12) for c in cc]
        EFAL = [b(c, 13) for c in cc]
        ICPSC = [f(c, 14, 2) for c in cc]
        ICF = [f(c, 16, 4) for c in cc]
        OVW = [b(c, 20) for c in cc]
        OCCE = [b(c, 21) for c in cc]
        CRS = [b(c, 22) for c in cc]
        flt = self.flt

        # input conditioning
        stick = (self.fdc & ((1 << FDIV) - 1)) == 0
        n_flt = list(flt)
        n_fcnt = list(self.fcnt)
        if stick:
            for n in range(4):
                if self.syn[n] == flt[n]:
                    n_fcnt[n] = 0
                elif self.fcnt[n] >= ICF[n]:
                    n_flt[n] = self.syn[n]
                    n_fcnt[n] = 0
                else:
                    n_fcnt[n] = self.fcnt[n] + 1
        n_syn = list(self.sy1)
        n_sy1 = [b(cap, n) for n in range(4)]
        n_fdc = (self.fdc + 1) & 7

        # trigger
        trgl = flt[TSEL] ^ TINV
        tedge = (trgl == 1 and self.tprev == 0) or (TBE == 1 and trgl == 0 and self.tprev == 1)
        tm = (1 << TPS) - 1
        tpass = (self.tpc & tm) == tm
        swtrig = evt and b(pwdata, 9) == 1
        trig = (tedge and tpass) or swtrig
        n_tpc = ((self.tpc + 1) & 7) if tedge else self.tpc

        # quadrature
        da = flt[0] != self.qap
        db = flt[1] != self.qbp
        qstep = da != db
        qdir = 1 if ((da and flt[0] == flt[1]) or (db and flt[0] != flt[1])) else 0
        qerr = da and db
        if ENCM == 0:
            estep = qstep
            edir = qdir
        elif ENCM == 1:
            estep = qstep and da
            edir = qdir
        elif ENCM == 2:
            estep = qstep and db
            edir = qdir
        else:
            estep = flt[0] == 1 and self.qap == 0
            edir = flt[1]
        encmode = SMS >= 6
        encerr = qerr and encmode and ENCM != 3

        if SMS == 2:
            clk = trgl == 1
        elif SMS == 5:
            clk = trig
        elif SMS >= 6:
            clk = estep
        else:
            clk = True

        # capture inputs
        mref = [self.ref[n] & (1 - self.ocl[n]) for n in range(4)]
        X = [0] * 4
        capev = [False] * 4
        n_evc = list(self.evc)
        for n in range(4):
            m = PAIR[n]
            s = ICS[n]
            if s == 0:
                x = flt[n]
            elif s == 1:
                x = flt[m]
            elif s == 2:
                x = trgl
            else:
                x = mref[m]
            X[n] = x
            sedge = (x == 1 and self.prev[n] == 0 and ERIS[n] == 1) or \
                    (x == 0 and self.prev[n] == 1 and EFAL[n] == 1)
            armed = CCE[n] == 1 and CCS[n] == 1
            em = (1 << ICPSC[n]) - 1
            pin = armed and sedge and (self.evc[n] & em) == em
            sw = evt and b(pwdata, n) == 1 and CCS[n] == 1
            capev[n] = bool(pin or sw)
            if not armed:
                n_evc[n] = 0
            elif sedge:
                n_evc[n] = (self.evc[n] + 1) & 7
        caprst = any(capev[n] and CRS[n] == 1 for n in range(4))
        swupd = evt and b(pwdata, 8) == 1
        restart = bool(swupd or caprst or (trig and SMS in (1, 4, 7)))

        tick = CEN == 1 and clk and self.pcnt == self.psc_a
        D = edir if encmode else DIR
        ovf = tick and D == 0 and self.cnt == self.arr_a
        unf = tick and D == 1 and self.cnt == 0
        ovun = bool(ovf or unf)
        M = (1 - D) if (ovun and CMS != 0) else D
        pend = ovun and self.rcnt == 0
        upd = bool((pend or restart) and UDIS == 0)
        load = upd and (LDM == 0 or LDOK == 1)

        # watchdog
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
            n_wdc = 0
        elif stick:
            n_wdc = 0 if self.wdc == WDV else (self.wdc + 1) & 0x3FF
        else:
            n_wdc = self.wdc

        # break
        brk_on = (BKE == 1 and flt[3] != BKP and self.blc == 0) or \
                 (evt and b(pwdata, 10) == 1) or (BKQ == 1 and encerr) or (BKW == 1 and wdto)
        BIF = b(self.stat, 10)
        if upd:
            n_blc = BKB
        elif self.blc != 0:
            n_blc = self.blc - 1
        else:
            n_blc = 0
        if brk_on:
            n_moe = 0
        elif wsel == 11 and BIF == 0:
            n_moe = b(pwdata, 3)
        elif upd and AOE == 1 and BIF == 0 and self.rsc == 0:
            n_moe = 1
        else:
            n_moe = MOE
        if brk_on:
            n_rsc = RSD
        elif upd and self.rsc != 0:
            n_rsc = self.rsc - 1
        else:
            n_rsc = self.rsc

        # time base
        if wsel == 0:
            n_ldok = b(pwdata, 12)
        elif upd:
            n_ldok = 0
        else:
            n_ldok = LDOK
        if restart:
            n_pcnt = 0
        elif clk and CEN == 1:
            n_pcnt = 0 if self.pcnt == self.psc_a else (self.pcnt + 1) & 0xFFFF
        else:
            n_pcnt = self.pcnt
        n_psc_a = self.psc if load else self.psc_a
        if wsel == 7 and ARPE == 0:
            n_arr_a = pwdata
        elif load and ARPE == 1:
            n_arr_a = self.arr
        else:
            n_arr_a = self.arr_a
        rld = self.arr if (load and ARPE == 1) else self.arr_a
        if restart:
            n_rcnt = self.rcr
        elif ovun:
            n_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1
        else:
            n_rcnt = self.rcnt
        if wsel == 5:
            n_cnt = pwdata
        elif restart:
            n_cnt = 0 if (CMS != 0 or DIR == 0) else rld
        elif tick:
            if D == 0:
                if self.cnt == self.arr_a:
                    n_cnt = 0 if CMS == 0 else (self.cnt - 1) & M32
                else:
                    n_cnt = (self.cnt + 1) & M32
            else:
                if self.cnt == 0:
                    n_cnt = rld if CMS == 0 else 1
                else:
                    n_cnt = self.cnt - 1
        else:
            n_cnt = self.cnt
        if wsel == 0 and CMS == 0 and not encmode:
            n_dir = b(pwdata, 2)
        elif estep and encmode:
            n_dir = edir
        elif restart and CMS != 0:
            n_dir = 0
        elif ovun and CMS != 0:
            n_dir = 1 - DIR
        else:
            n_dir = DIR
        if wsel == 0:
            n_cen = b(pwdata, 0)
        elif brk_on and BKH == 1:
            n_cen = 0
        elif trig and SMS in (3, 4):
            n_cen = 1
        elif upd and OPM == 1:
            n_cen = 0
        else:
            n_cen = CEN

        setf = 0
        clr = 0
        pe = False
        n_ccr_a = list(self.ccr_a)
        n_ocm_a = list(self.ocm_a)
        n_pol_a = list(self.pol_a)
        n_ref = list(self.ref)
        n_ocl = list(self.ocl)
        n_dtc = list(self.dtc)
        n_pwm = 0
        n_wrl = list(self.wrl)
        n_ent = [list(e) for e in self.ent]
        n_etag = [list(e) for e in self.etag]
        n_wtag = [list(e) for e in self.wtag]
        n_wp = list(self.wp)
        n_rp = list(self.rp)
        n_lvl = list(self.lvl)
        n_ccmr = list(cc)

        for n in range(4):
            m = PAIR[n]
            # compare value
            if wsel == 16 + n and CCS[n] == 0 and CCPE[n] == 0:
                n_ccr_a[n] = pwdata
            elif load and CCS[n] == 0 and CCPE[n] == 1:
                n_ccr_a[n] = self.ent[n][0]
            cv = self.ccr_a[m] if (ASY[n] == 1 and M == 1) else self.ccr_a[n]
            match = tick and CCS[n] == 0 and self.cnt == cv
            if match and (CMS == 0 or CMS == 3 or (CMS == 1 and M == 1) or (CMS == 2 and M == 0)):
                setf |= 1 << n
            forced = evt and b(pwdata, 12 + n) == 1 and CCS[n] == 0
            refev = match or forced
            # output control
            if wsel == 12 + n and OCPE == 0 and LOCK != 3:
                n_ocm_a[n] = f(pwdata, 4, 3)
            elif load and OCPE == 1:
                n_ocm_a[n] = OCM[n]
            if wsel == 12 + n and OCPE == 0 and LOCK < 2:
                n_pol_a[n] = b(pwdata, 2)
            elif load and OCPE == 1:
                n_pol_a[n] = POL[n]
            # reference
            if CCS[n] == 0:
                o = self.ocm_a[n]
                r = self.ref[n]
                if o == 1:
                    if refev:
                        r = 1
                elif o == 2:
                    if refev:
                        r = 0
                elif o == 3:
                    if refev:
                        r = 1 - r
                elif o == 4:
                    r = 0
                elif o == 5:
                    r = 1
                elif o >= 6:
                    pv = -1
                    if restart:
                        pv = 1 if (CMS != 0 or DIR == 0) else 0
                    elif ovun and CMS == 0:
                        pv = 1 - D
                    elif refev:
                        pv = M
                    if pv >= 0:
                        r = pv if o == 6 else 1 - pv
                n_ref[n] = r
            # output clear latch
            if OCCE[n] == 0:
                n_ocl[n] = 0
            elif trgl == 1:
                n_ocl[n] = 1
            elif upd:
                n_ocl[n] = 0
            # output
            ox = OCX[n]
            if ox == 0:
                out = mref[n]
            elif ox == 1:
                out = mref[n] & mref[m]
            elif ox == 2:
                out = mref[n] | mref[m]
            else:
                out = 1 - mref[m]
            if out == 0:
                n_dtc[n] = 0
            elif self.dtc[n] < DTG:
                n_dtc[n] = self.dtc[n] + 1
            if CCE[n] == 0 or CCS[n] == 1:
                p = 0
            elif MOE == 0 and self.ofc < DTG:
                p = self.pol_a[n]
            elif MOE == 0:
                p = b(OIS, n)
            elif out == 1 and self.dtc[n] >= DTG:
                p = 1 - self.pol_a[n]
            else:
                p = self.pol_a[n]
            n_pwm |= p << n
            # FIFO
            if ovun:
                n_wrl[n] = 1
            elif capev[n]:
                n_wrl[n] = 0
            rdc = rsel == 16 + n and CCS[n] == 1
            lvl = self.lvl[n]
            pop = rdc and lvl != 0
            clr_ccf = rdc and lvl <= 1
            stored = capev[n] and (lvl < 4 or OVW[n] == 1)
            lost = capev[n] and lvl == 4 and OVW[n] == 0
            drop = capev[n] and lvl == 4 and OVW[n] == 1 and not pop
            if lost or drop:
                setf |= 1 << (4 + n)
            if capev[n]:
                setf |= 1 << n
            if evt and b(pwdata, n) == 1:
                setf |= 1 << n
            if clr_ccf:
                clr |= 1 << n
            if stored:
                w = self.wp[n]
                n_ent[n][w] = self.cnt
                n_etag[n][w] = X[n]
                n_wtag[n][w] = self.wrl[n]
            if CCS[n] == 0:
                n_wp[n] = 0
                n_rp[n] = 0
                n_lvl[n] = 0
            else:
                if stored:
                    n_wp[n] = (self.wp[n] + 1) & 3
                if pop or drop:
                    n_rp[n] = (self.rp[n] + 1) & 3
                if stored and lvl < 4 and not pop:
                    n_lvl[n] = lvl + 1
                elif pop and not stored:
                    n_lvl[n] = lvl - 1
            if wsel == 16 + n:
                if CCS[n] == 0:
                    n_ent[n][0] = pwdata
                else:
                    pe = True
            if wsel == 12 + n:
                mask = 0
                if LOCK >= 2:
                    mask |= 0x4
                if LOCK == 3:
                    mask |= 0x8 | 0x70 | 0x80 | 0x300
                if (pwdata ^ cc[n]) & mask:
                    pe = True
                n_ccmr[n] = (cc[n] & mask) | (pwdata & 0x7FFFFF & ~mask)

        if MOE == 1:
            n_ofc = 0
        elif self.ofc < DTG:
            n_ofc = self.ofc + 1
        else:
            n_ofc = self.ofc

        n_brk = brk
        if wsel == 11:
            if LOCK == 0:
                n_brk = pwdata & 0x7FFFFF
            elif (pwdata ^ brk) & 0x7FFFF7:
                pe = True
        n_brk = (n_brk & ~0x8) | (n_moe << 3)

        n_wdg = wdg
        if wsel == 21:
            if LOCK == 0:
                n_wdg = pwdata & 0x1FFF
            elif (pwdata ^ wdg) & 0x1FFF:
                pe = True

        if upd and (pend or URS == 0):
            setf |= 1 << 8
        if trig:
            setf |= 1 << 9
        if brk_on:
            setf |= 1 << 10
        if encerr:
            setf |= 1 << 11
        if estep and encmode and edir != DIR:
            setf |= 1 << 12
        if wdto:
            setf |= 1 << 13
        if pe:
            setf |= 1 << 14
        if wsel == 1:
            clr |= pwdata & 0x7FFF
        n_stat = (self.stat & ~clr & 0x7FFF) | setf
        if IRQM == 0:
            n_irq = 1 if (self.stat & self.ien) != 0 else 0
        else:
            n_irq = 1 if (setf & self.ien) != 0 else 0

        base = (pwdata & 0x7FFF) if wsel == 0 else ctrl
        n_ctrl = (base & ~0x1005 & 0x7FFF) | n_cen | (n_dir << 2) | (n_ldok << 12)

        # commit
        self.ctrl = n_ctrl
        self.stat = n_stat
        if wsel == 2:
            self.ien = pwdata & 0x7FFF
        self.cnt = n_cnt
        if wsel == 6:
            self.psc = pwdata & 0xFFFF
        if wsel == 7:
            self.arr = pwdata
        if wsel == 8:
            self.rcr = pwdata & 0xFF
        if wsel == 10:
            self.smc = pwdata & 0x7FF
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
        self.sy1 = n_sy1
        self.syn = n_syn
        self.flt = n_flt
        self.fcnt = n_fcnt
        self.fdc = n_fdc
        self.tprev = trgl
        self.tpc = n_tpc
        self.qap = flt[0]
        self.qbp = flt[1]
        self.prev = X
        self.evc = n_evc
        self.wrl = n_wrl
        self.ent = n_ent
        self.etag = n_etag
        self.wtag = n_wtag
        self.wp = n_wp
        self.rp = n_rp
        self.lvl = n_lvl
        self.prdata = new_prdata
        self.pwm = n_pwm
        self.irq = n_irq


# ---------------------------------------------------------------------------
# Testbench
# ---------------------------------------------------------------------------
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


def default_prof(**kw):
    p = dict(sms=[0], cms=[0, 0, 0, 1, 2, 3], ccs_p=0.25, lock_p=0.0, brk_p=0.05, arr_max=24,
             icf=[0, 0, 1, 2], wdv_max=30, wde_p=0.2, crs_p=0.05, opm_p=0.08,
             fdiv=[0, 0, 1, 2, 3], dtg_max=6, psc=[0, 0, 0, 1, 2], cap="rand", cap_p=0.03,
             qp=0.1, idle_p=0.3, idle_max=6, evt_p=0.25, bkh_p=0.3, ccr_rd=1.0)
    p.update(kw)
    return p


WR_IDX = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 100]
WR_W = [4, 2, 2, 0.2, 4, 1, 1, 2, 1, 0.2, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2, 0.2, 1, 0.3, 0.2]
RD_IDX = list(range(24)) + [0x3FF]


def gen_data(rng, p, idx):
    g = rng.getrandbits(32)
    r = rng.random
    if idx == 0:
        v = int(r() < 0.85) | (int(r() < p["opm_p"]) << 1) | (rng.getrandbits(1) << 2)
        v |= rng.choice(p["cms"]) << 3
        v |= rng.getrandbits(1) << 5
        v |= int(r() < 0.1) << 6
        v |= rng.getrandbits(1) << 7
        v |= rng.choice(p["fdiv"]) << 8
        v |= rng.getrandbits(5) << 10
        return v | (g & 0xFFFF8000)
    if idx == 4:
        v = 0
        if r() < 0.3:
            v |= rng.getrandbits(4)
        if r() < p["evt_p"]:
            v |= 1 << 8
        if r() < p["evt_p"]:
            v |= 1 << 9
        if r() < p["brk_p"] * 0.5:
            v |= 1 << 10
        if r() < 0.3:
            v |= rng.getrandbits(4) << 12
        return v | (g & 0xFFFF08F0)
    if idx == 5:
        x = r()
        if x < 0.85:
            return rng.randint(0, p["arr_max"])
        if x < 0.92:
            return M32
        return g
    if idx == 6:
        return rng.choice(p["psc"]) | (g & 0xFFFF0000)
    if idx == 7:
        x = r()
        if x < 0.9:
            return rng.randint(1, p["arr_max"])
        if x < 0.95:
            return 0
        return rng.randint(p["arr_max"], 2 * p["arr_max"])
    if idx == 8:
        return rng.randint(0, 3) | (g & 0xFFFFFF00)
    if idx == 10:
        v = rng.choice(p["sms"]) | (rng.getrandbits(1) << 3) | (rng.getrandbits(2) << 4)
        v |= rng.choice([0, 0, 1, 2, 3]) << 6
        v |= rng.getrandbits(1) << 8
        v |= rng.getrandbits(2) << 9
        return v | (g & 0xFFFFF800)
    if idx == 11:
        v = int(r() < p["brk_p"]) | (rng.getrandbits(1) << 1) | (rng.getrandbits(1) << 2)
        v |= int(r() < 0.8) << 3
        v |= rng.getrandbits(4) << 4
        if r() < p["lock_p"]:
            v |= rng.choice([1, 2, 3]) << 8
        v |= rng.randint(0, p["dtg_max"]) << 10
        v |= rng.randint(0, 15) << 14
        v |= rng.randint(0, 3) << 18
        v |= int(r() < p["brk_p"]) << 20
        v |= int(r() < p["brk_p"]) << 21
        v |= int(r() < p["bkh_p"]) << 22
        return v | (g & 0xFF800000)
    if 12 <= idx <= 15:
        v = int(r() < 0.8) | (int(r() < p["ccs_p"]) << 1) | (rng.getrandbits(2) << 2)
        v |= rng.randint(0, 7) << 4
        v |= rng.getrandbits(1) << 7
        v |= rng.getrandbits(2) << 8
        v |= rng.getrandbits(2) << 10
        v |= rng.randint(0, 3) << 12
        v |= rng.choice([0, 0, 1, 2, 3]) << 14
        v |= rng.choice(p["icf"]) << 16
        v |= rng.getrandbits(1) << 20
        v |= int(r() < 0.3) << 21
        v |= int(r() < p["crs_p"]) << 22
        return v | (g & 0xFF800000)
    if 16 <= idx <= 19:
        if r() < 0.95:
            return rng.randint(0, p["arr_max"] + 1)
        return g
    if idx == 21:
        v = int(r() < p["wde_p"]) | (rng.getrandbits(2) << 1) | (rng.randint(0, p["wdv_max"]) << 3)
        return v | (g & 0xFFFFE000)
    return g


class TB:
    def setup(self, dut, seed, prof):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.prof = prof
        self.cap = 0
        self.qd = 0
        self.ncyc = 0

    def next_cap(self):
        p = self.prof
        rng = self.rng
        c = self.cap
        if p["cap"] == "rand":
            for n in range(4):
                if rng.random() < p["cap_p"]:
                    c ^= 1 << n
        elif p["cap"] == "quad":
            if rng.random() < p["qp"]:
                if rng.random() < 0.05:
                    c ^= 3
                else:
                    if rng.random() < 0.1:
                        self.qd ^= 1
                    a = c & 1
                    bb = (c >> 1) & 1
                    if (a == bb) == (self.qd == 0):
                        c ^= 1
                    else:
                        c ^= 2
            for n in (2, 3):
                if rng.random() < 0.02:
                    c ^= 1 << n
        self.cap = c

    async def cyc(self, psel=0, pen=0, pwr=0, addr=0, data=0):
        d = self.dut
        self.next_cap()
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.cap_i.value = self.cap
        self.m.step(psel, pen, pwr, addr, data, self.cap)
        await RisingEdge(d.PCLK)
        await ReadOnly()
        self.ncyc += 1
        gp = int(d.PRDATA.value)
        gw = int(d.pwm_o.value)
        gi = int(d.IRQ.value)
        gr = int(d.PREADY.value)
        m = self.m
        assert gp == m.prdata and gw == m.pwm and gi == m.irq and gr == 1, (
            f"cycle {self.ncyc}: addr={addr:#x} psel={psel} pen={pen} pwr={pwr} data={data:#x} cap={self.cap:#x}: "
            f"PRDATA got {gp:#x} exp {m.prdata:#x}; pwm got {gw:#x} exp {m.pwm:#x}; "
            f"IRQ got {gi} exp {m.irq}; PREADY {gr}")
        await FallingEdge(d.PCLK)

    def addr_of(self, idx):
        a = idx << 2
        x = self.rng.random()
        if x < 0.2:
            a |= self.rng.getrandbits(2)
        if x > 0.85:
            a |= self.rng.getrandbits(20) << 12
        return a

    async def write(self, idx, data, plain=False):
        a = self.addr_of(idx) if not plain else idx << 2
        x = 1.0 if plain else self.rng.random()
        if x >= 0.1:
            await self.cyc(1, 0, 1, a, data)
        await self.cyc(1, 1, 1, a, data)
        if x < 0.05:
            await self.cyc(1, 1, 1, a, data)

    async def read(self, idx, plain=False):
        a = self.addr_of(idx) if not plain else idx << 2
        x = 1.0 if plain else self.rng.random()
        if x >= 0.1:
            await self.cyc(1, 0, 0, a, self.rng.getrandbits(32))
        await self.cyc(1, 1, 0, a, self.rng.getrandbits(32))
        if x < 0.05:
            await self.cyc(1, 1, 0, a, self.rng.getrandbits(32))
        return self.m.prdata

    async def idle(self, n):
        rng = self.rng
        for _ in range(n):
            idx = rng.choice(RD_IDX)
            psel = 1 if rng.random() < 0.1 else 0
            await self.cyc(psel, 0, rng.getrandbits(1), self.addr_of(idx), rng.getrandbits(32))

    async def async_reset(self):
        d = self.dut
        await Timer(2, "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.ncyc += 0
        assert int(d.PRDATA.value) == 0, "PRDATA not cleared by async reset"
        assert int(d.pwm_o.value) == 0, "pwm_o not cleared by async reset"
        assert int(d.IRQ.value) == 0, "IRQ not cleared by async reset"
        await FallingEdge(d.PCLK)
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = 0x2C
        d.PWDATA.value = 0x7FFFFF
        d.cap_i.value = 0xF
        await RisingEdge(d.PCLK)
        await ReadOnly()
        assert int(d.PRDATA.value) == 0 and int(d.pwm_o.value) == 0 and int(d.IRQ.value) == 0, \
            "state changed during reset"
        assert int(d.PREADY.value) == 1
        await FallingEdge(d.PCLK)
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.cap_i.value = 0
        self.cap = 0
        d.PRESETn.value = 1


async def random_run(tb, ncyc):
    p = tb.prof
    rng = tb.rng
    end = tb.ncyc + ncyc
    rdw = [1.0] * len(RD_IDX)
    for i in range(16, 21):
        rdw[i] = 3.0 * p["ccr_rd"]
    while tb.ncyc < end:
        x = rng.random()
        if x < p["idle_p"]:
            await tb.idle(rng.randint(1, p["idle_max"]))
        elif x < p["idle_p"] + (1 - p["idle_p"]) * 0.5:
            idx = rng.choices(WR_IDX, WR_W)[0]
            await tb.write(idx, gen_data(rng, p, idx))
        else:
            idx = rng.choices(RD_IDX, rdw)[0]
            await tb.read(idx)


async def init_cfg(tb):
    rng = tb.rng
    p = tb.prof
    await tb.write(2, 0x7FFF, True)
    await tb.write(7, 15, True)
    await tb.write(11, 0x8 | (2 << 10), True)
    for n in range(4):
        await tb.write(12 + n, gen_data(rng, p, 12 + n) & 0x7FFFFF, True)
        await tb.write(16 + n, rng.randint(0, 15), True)
    await tb.write(10, gen_data(rng, p, 10) & 0x7FF, True)
    await tb.write(0, 1, True)


async def random_test(dut, seed, prof, ncyc, resets=1):
    await start(dut)
    tb = TB()
    tb.setup(dut, seed, prof)

    async def body():
        await init_cfg(tb)
        chunk = ncyc // (resets + 1)
        for i in range(resets + 1):
            await random_run(tb, chunk)
            if i < resets:
                await tb.async_reset()
                await init_cfg(tb)

    await with_timeout(body(), 20, "ms")


@cocotb.test()
async def test_registers_reset(dut):
    await start(dut)
    tb = TB()
    tb.setup(dut, 11, default_prof(cap="none"))

    async def body():
        for i in range(23):
            await tb.read(i, True)
        await tb.read(0x3FF, True)
        # PADDR ignored bits
        await tb.cyc(1, 0, 0, 0xABCDE01F, 0)
        await tb.cyc(1, 1, 0, 0xABCDE01F, 0)
        for idx in [2, 6, 7, 8, 10, 12, 13, 14, 15, 16, 17, 18, 19, 21, 3, 9, 20, 22, 100]:
            await tb.write(idx, M32, True)
            for j in range(23):
                await tb.read(j, True)
        await tb.write(0, M32, True)
        await tb.idle(30)
        for j in range(23):
            await tb.read(j, True)
        await tb.write(1, M32, True)
        await tb.write(11, M32, True)
        await tb.write(11, 0, True)
        await tb.write(21, 0, True)
        for j in range(23):
            await tb.read(j, True)
        await tb.async_reset()
        for i in range(23):
            await tb.read(i, True)
        await tb.write(4, M32, True)
        await tb.idle(20)
        for i in range(23):
            await tb.read(i, True)

    await with_timeout(body(), 5, "ms")


@cocotb.test()
async def test_directed_pwm(dut):
    await start(dut)
    tb = TB()
    tb.setup(dut, 12, default_prof(cap="none"))

    async def body():
        await tb.write(2, 0x7FFF, True)
        await tb.write(7, 20, True)
        await tb.write(16, 8, True)
        await tb.write(17, 13, True)
        await tb.write(12, 0x01 | (6 << 4), True)
        await tb.write(13, 0x01 | (3 << 8) | (7 << 4), True)
        await tb.write(14, 0x01 | (3 << 4), True)
        await tb.write(18, 5, True)
        await tb.write(15, 0x05 | (6 << 4) | (2 << 8), True)
        await tb.write(19, 17, True)
        await tb.write(11, 0x8 | 0x4 | (0xA << 4) | (3 << 10) | (2 << 18), True)
        await tb.write(0, 1, True)
        await tb.idle(120)
        await tb.write(4, 1 << 10, True)
        await tb.idle(60)
        await tb.write(1, 1 << 10, True)
        await tb.idle(120)
        await tb.write(0, 1 | (1 << 3) | (1 << 13), True)
        await tb.idle(150)
        await tb.write(0, 1 | (1 << 2) | (1 << 5) | (1 << 14), True)
        await tb.write(7, 12, True)
        await tb.idle(100)
        for j in range(23):
            await tb.read(j, True)

    await with_timeout(body(), 5, "ms")


@cocotb.test()
async def test_directed_capture_fifo(dut):
    await start(dut)
    tb = TB()
    tb.setup(dut, 13, default_prof(cap="none"))

    async def body():
        await tb.write(2, 0x7FFF, True)
        await tb.write(7, 1000, True)
        await tb.write(12, 0x3 | (3 << 12), True)
        await tb.write(13, 0x3 | (1 << 12) | (1 << 20), True)
        await tb.write(14, 0x3 | (1 << 12) | (1 << 14) | (2 << 16), True)
        await tb.write(0, 1, True)
        for k in range(14):
            tb.cap ^= 0xF
            tb.prof["cap"] = "none"
            await tb.idle(7)
            await tb.read(20, True)
        for k in range(6):
            for n in range(4):
                await tb.read(16 + n, True)
            await tb.read(20, True)
            await tb.read(1, True)
        await tb.write(4, 0xF, True)
        await tb.write(4, 0xF, True)
        await tb.write(16, 5, True)
        for j in range(23):
            await tb.read(j, True)

    await with_timeout(body(), 5, "ms")


@cocotb.test()
async def test_random_basic(dut):
    await random_test(dut, 101, default_prof(), 7000)


@cocotb.test()
async def test_random_capture(dut):
    await random_test(dut, 202, default_prof(ccs_p=0.8, crs_p=0.2, cap_p=0.08,
                                             icf=[0, 0, 1, 3], ccr_rd=2.0), 6000)


@cocotb.test()
async def test_random_slave(dut):
    await random_test(dut, 303, default_prof(sms=[0, 1, 2, 3, 4, 5, 6, 7], cap_p=0.05,
                                             ccs_p=0.3, evt_p=0.15), 6000)


@cocotb.test()
async def test_random_encoder(dut):
    await random_test(dut, 404, default_prof(sms=[6, 7, 6, 7, 0, 5], cap="quad", qp=0.12,
                                             icf=[0, 0, 1], fdiv=[0, 0, 1], evt_p=0.1,
                                             brk_p=0.2), 6000)


@cocotb.test()
async def test_random_protection(dut):
    await random_test(dut, 505, default_prof(brk_p=0.4, lock_p=0.12, wde_p=0.5, dtg_max=15,
                                             wdv_max=12, cap_p=0.04), 6000, resets=3)


@cocotb.test()
async def test_random_long_idle(dut):
    await random_test(dut, 606, default_prof(idle_p=0.6, idle_max=40, evt_p=0.08, opm_p=0.03,
                                             cap_p=0.02, dtg_max=4, psc=[0, 0, 1]), 7000)
