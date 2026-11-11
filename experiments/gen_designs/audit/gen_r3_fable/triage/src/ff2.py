import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF

CTRL = 0x00
STAT = 0x04
IEN = 0x08
MIS = 0x0C
EVT = 0x10
CNT = 0x14
PSC = 0x18
ARR = 0x1C
RCR = 0x20
MON = 0x24
SMC = 0x28
BRK = 0x2C
CCMR0 = 0x30
CCR0 = 0x40
CAPS = 0x50
WDG = 0x54

ALLREG = [4 * i for i in range(22)]

RMASK = {
    CTRL: 0x7FFF, STAT: 0x7FFF, IEN: 0x7FFF, EVT: 0xF70F, PSC: 0xFFFF, RCR: 0xFF,
    SMC: 0x7FF, BRK: 0x7FFFFF, 0x30: 0x7FFFFF, 0x34: 0x7FFFFF, 0x38: 0x7FFFFF,
    0x3C: 0x7FFFFF, WDG: 0x1FFF,
}

DEF_OBS = ([CNT] * 6 + [STAT] * 4 + [MON] * 3 + [CAPS] * 3 + [WDG] * 2 + [CTRL] * 3 + [BRK] * 2 +
           [0x40, 0x44, 0x48, 0x4C, MIS, IEN, PSC, ARR, RCR, SMC, 0x30, 0x34, 0x38, 0x3C,
            EVT, 0x58, 0x7FC])


# ----------------------------------------------------------------------------
# Reference model (one call of step() per clock edge, old-state semantics)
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

    def readval(self, idx):
        if idx == 0:
            return self.ctrl
        if idx == 1:
            return self.stat
        if idx == 2:
            return self.ien
        if idx == 3:
            return self.stat & self.ien
        if idx == 5:
            if ((self.ctrl >> 14) & 1) == 1:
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
                v |= (self.ref[n] & (1 ^ self.ocl[n])) << (4 + n)
            tr = self.flt[(self.smc >> 4) & 3] ^ ((self.smc >> 3) & 1)
            return v | (tr << 8)
        if idx == 10:
            return self.smc
        if idx == 11:
            return self.brk
        if 12 <= idx <= 15:
            return self.ccmr[idx - 12]
        if 16 <= idx <= 19:
            n = idx - 16
            if ((self.ccmr[n] >> 1) & 1) == 1:
                return self.ent[n][self.rp[n]]
            return self.ent[n][0]
        if idx == 20:
            v = 0
            for n in range(4):
                rp = self.rp[n]
                b = self.lvl[n] | (self.etag[n][rp] << 4) | (self.wtag[n][rp] << 5)
                v |= b << (8 * n)
            return v
        if idx == 21:
            return self.wdg | (self.wdc << 16)
        return 0

    def step(self, psel, pen, pwrite, paddr, pwdata, cap):
        s = self
        idx = (paddr >> 2) & 0x3FF
        wr = bool(psel and pen and pwrite)
        rd = bool(psel and pen and (not pwrite))
        wd = pwdata & M32

        ctrl = s.ctrl
        cen = ctrl & 1
        opm = (ctrl >> 1) & 1
        dir_ = (ctrl >> 2) & 1
        cms = (ctrl >> 3) & 3
        arpe = (ctrl >> 5) & 1
        udis = (ctrl >> 6) & 1
        urs = (ctrl >> 7) & 1
        fdiv = (ctrl >> 8) & 3
        ocpe = (ctrl >> 10) & 1
        ldm = (ctrl >> 11) & 1
        ldok = (ctrl >> 12) & 1
        irqm = (ctrl >> 13) & 1

        smc = s.smc
        sms = smc & 7
        tps = (smc >> 6) & 3
        tbe = (smc >> 8) & 1
        encm = (smc >> 9) & 3

        brk = s.brk
        bke = brk & 1
        bkp = (brk >> 1) & 1
        aoe = (brk >> 2) & 1
        moe = (brk >> 3) & 1
        ois = (brk >> 4) & 15
        lock = (brk >> 8) & 3
        dtg = (brk >> 10) & 15
        bkb = (brk >> 14) & 15
        rsd = (brk >> 18) & 3
        bkq = (brk >> 20) & 1
        bkw = (brk >> 21) & 1
        bkh = (brk >> 22) & 1

        wde = s.wdg & 1
        wds = (s.wdg >> 1) & 3
        wdv = (s.wdg >> 3) & 0x3FF

        stat = s.stat
        bif = (stat >> 10) & 1
        flt = s.flt
        ccmr = s.ccmr
        cnt = s.cnt

        evt = wd if (wr and idx == 4) else 0
        n_prdata = s.readval(idx)

        stick = (s.fdc & ((1 << fdiv) - 1)) == 0

        # trigger
        trgl = flt[(smc >> 4) & 3] ^ ((smc >> 3) & 1)
        tedge = (trgl == 1 and s.tprev == 0) or (tbe == 1 and trgl == 0 and s.tprev == 1)
        tm = (1 << tps) - 1
        trig = (tedge and (s.tpc & tm) == tm) or (((evt >> 9) & 1) == 1)

        # quadrature
        a_ch = flt[0] != s.qap
        b_ch = flt[1] != s.qbp
        qstep = a_ch != b_ch
        qerr = a_ch and b_ch
        if (a_ch and flt[0] == flt[1]) or (b_ch and flt[0] != flt[1]):
            qdir = 1
        else:
            qdir = 0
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
            estep = (flt[0] == 1 and s.qap == 0)
            edir = flt[1]
        encmode = sms >= 6
        enc_err = qerr and encmode and encm != 3

        # capture input path
        mref = [s.ref[n] & (1 ^ s.ocl[n]) for n in range(4)]
        X = [0, 0, 0, 0]
        sedge = [False, False, False, False]
        armed = [False, False, False, False]
        capev = [False, False, False, False]
        for n in range(4):
            c = ccmr[n]
            ics = (c >> 10) & 3
            if ics == 0:
                x = flt[n]
            elif ics == 1:
                x = flt[n ^ 1]
            elif ics == 2:
                x = trgl
            else:
                x = mref[n ^ 1]
            X[n] = x
            se = ((x == 1 and s.prev[n] == 0 and ((c >> 12) & 1) == 1) or
                  (x == 0 and s.prev[n] == 1 and ((c >> 13) & 1) == 1))
            arm = (c & 3) == 3
            pm = (1 << ((c >> 14) & 3)) - 1
            pc = arm and se and (s.evc[n] & pm) == pm
            sc = (((evt >> n) & 1) == 1) and (((c >> 1) & 1) == 1)
            sedge[n] = se
            armed[n] = arm
            capev[n] = bool(pc or sc)
        cap_restart = False
        for n in range(4):
            if capev[n] and ((ccmr[n] >> 22) & 1) == 1:
                cap_restart = True

        # clock event / time base events
        if sms == 2:
            clk = trgl == 1
        elif sms == 5:
            clk = trig
        elif sms >= 6:
            clk = estep
        else:
            clk = True
        tick = (cen == 1) and clk and (s.pcnt == s.psc_a)
        D = edir if encmode else dir_
        ovf = tick and D == 0 and cnt == s.arr_a
        unf = tick and D == 1 and cnt == 0
        wrap = ovf or unf
        if wrap and cms != 0:
            M = 1 ^ D
        else:
            M = D
        pend = wrap and s.rcnt == 0
        restart = (((evt >> 8) & 1) == 1) or cap_restart or (trig and sms in (1, 4, 7))
        upd = (pend or restart) and udis == 0
        load = upd and (ldm == 0 or ldok == 1)

        # watchdog
        if wds == 0:
            act = tedge
        elif wds == 1:
            act = qstep
        elif wds == 2:
            act = capev[0] or capev[1] or capev[2] or capev[3]
        else:
            act = tick
        wto = stick and wde == 1 and (not act) and s.wdc == wdv

        # break
        brk_as = ((bke == 1 and flt[3] != bkp and s.blc == 0) or (((evt >> 10) & 1) == 1) or
                  (bkq == 1 and enc_err) or (bkw == 1 and wto))

        sets = 0
        clr = 0
        pef = False
        if wr and idx == 1:
            clr |= wd & 0x7FFF

        rld = s.arr if (load and arpe == 1) else s.arr_a

        # ---- CTRL ----
        wr_ctrl = wr and idx == 0
        if wr_ctrl and cms == 0 and not encmode:
            n_dir = (wd >> 2) & 1
        elif estep and encmode:
            n_dir = edir
        elif restart and cms != 0:
            n_dir = 0
        elif wrap and cms != 0:
            n_dir = dir_ ^ 1
        else:
            n_dir = dir_
        if wr_ctrl:
            n_cen = wd & 1
        elif brk_as and bkh == 1:
            n_cen = 0
        elif trig and sms in (3, 4):
            n_cen = 1
        elif upd and opm == 1:
            n_cen = 0
        else:
            n_cen = cen
        if wr_ctrl:
            n_ldok = (wd >> 12) & 1
        elif upd:
            n_ldok = 0
        else:
            n_ldok = ldok
        n_oth = (wd & 0x6FFA) if wr_ctrl else (ctrl & 0x6FFA)
        n_ctrl = n_oth | n_cen | (n_dir << 2) | (n_ldok << 12)

        # ---- simple registers ----
        n_ien = (wd & 0x7FFF) if (wr and idx == 2) else s.ien
        n_psc = (wd & 0xFFFF) if (wr and idx == 6) else s.psc
        n_arr = wd if (wr and idx == 7) else s.arr
        n_rcr = (wd & 0xFF) if (wr and idx == 8) else s.rcr
        n_smc = (wd & 0x7FF) if (wr and idx == 10) else s.smc

        # ---- counter ----
        if wr and idx == 5:
            n_cnt = wd
        elif restart:
            n_cnt = 0 if (cms != 0 or dir_ == 0) else rld
        elif tick:
            if D == 0:
                if cnt == s.arr_a:
                    n_cnt = 0 if cms == 0 else ((cnt - 1) & M32)
                else:
                    n_cnt = (cnt + 1) & M32
            else:
                if cnt == 0:
                    n_cnt = rld if cms == 0 else 1
                else:
                    n_cnt = (cnt - 1) & M32
        else:
            n_cnt = cnt

        n_psc_a = s.psc if load else s.psc_a
        if restart:
            n_pcnt = 0
        elif clk and cen == 1:
            n_pcnt = 0 if s.pcnt == s.psc_a else ((s.pcnt + 1) & 0xFFFF)
        else:
            n_pcnt = s.pcnt
        if wr and idx == 7 and arpe == 0:
            n_arr_a = wd
        elif load and arpe == 1:
            n_arr_a = s.arr
        else:
            n_arr_a = s.arr_a
        if restart:
            n_rcnt = s.rcr
        elif wrap:
            n_rcnt = s.rcr if s.rcnt == 0 else (s.rcnt - 1)
        else:
            n_rcnt = s.rcnt

        # ---- BRK / protection ----
        wr_brk = wr and idx == 11
        n_brk_oth = brk & 0x7FFFF7
        if wr_brk:
            if lock == 0:
                n_brk_oth = wd & 0x7FFFF7
            elif ((wd ^ brk) & 0x7FFFF7) != 0:
                pef = True
        if brk_as:
            n_moe = 0
        elif wr_brk and bif == 0:
            n_moe = (wd >> 3) & 1
        elif upd and aoe == 1 and bif == 0 and s.rsc == 0:
            n_moe = 1
        else:
            n_moe = moe
        n_brk = n_brk_oth | (n_moe << 3)
        if brk_as:
            n_rsc = rsd
        elif upd and s.rsc != 0:
            n_rsc = s.rsc - 1
        else:
            n_rsc = s.rsc
        if upd:
            n_blc = bkb
        elif s.blc != 0:
            n_blc = s.blc - 1
        else:
            n_blc = 0
        if moe == 1:
            n_ofc = 0
        elif s.ofc < dtg:
            n_ofc = s.ofc + 1
        else:
            n_ofc = s.ofc

        # ---- WDG ----
        n_wdg = s.wdg
        if wr and idx == 21:
            if lock == 0:
                n_wdg = wd & 0x1FFF
            elif ((wd ^ s.wdg) & 0x1FFF) != 0:
                pef = True
        if wde == 0 or act:
            n_wdc = 0
        elif stick:
            n_wdc = 0 if s.wdc == wdv else ((s.wdc + 1) & 0x3FF)
        else:
            n_wdc = s.wdc

        # ---- channels ----
        n_ccmr = list(ccmr)
        n_ref = list(s.ref)
        n_ocl = list(s.ocl)
        n_dtc = list(s.dtc)
        n_ccr_a = list(s.ccr_a)
        n_ocm_a = list(s.ocm_a)
        n_pol_a = list(s.pol_a)
        n_wp = list(s.wp)
        n_rp = list(s.rp)
        n_lvl = list(s.lvl)
        n_evc = list(s.evc)
        n_wrl = list(s.wrl)
        ent_wr = []
        n_pwm = 0
        for n in range(4):
            c = ccmr[n]
            mm = n ^ 1
            cce = c & 1
            ccs = (c >> 1) & 1
            ccpe = (c >> 3) & 1
            wr_ccmr = wr and idx == 12 + n
            wr_ccr = wr and idx == 16 + n
            rd_ccr = rd and idx == 16 + n

            if ((c >> 7) & 1) == 1 and M == 1:
                cv = s.ccr_a[mm]
            else:
                cv = s.ccr_a[n]
            match = tick and ccs == 0 and cnt == cv
            forced = (((evt >> (12 + n)) & 1) == 1) and ccs == 0
            refev = match or forced
            if match and (cms == 0 or cms == 3 or (cms == 1 and M == 1) or (cms == 2 and M == 0)):
                sets |= 1 << n
            if capev[n] or ((evt >> n) & 1) == 1:
                sets |= 1 << n

            if wr_ccmr:
                if lock < 2:
                    prot = 0
                elif lock == 2:
                    prot = 0x4
                else:
                    prot = 0x3FC
                n_ccmr[n] = (wd & 0x7FFFFF & (M32 ^ prot)) | (c & prot)
                if ((wd ^ c) & prot) != 0:
                    pef = True

            if wr_ccmr and ocpe == 0 and lock != 3:
                n_ocm_a[n] = (wd >> 4) & 7
            elif load and ocpe == 1:
                n_ocm_a[n] = (c >> 4) & 7
            if wr_ccmr and ocpe == 0 and lock < 2:
                n_pol_a[n] = (wd >> 2) & 1
            elif load and ocpe == 1:
                n_pol_a[n] = (c >> 2) & 1

            if wr_ccr:
                if ccs == 0:
                    ent_wr.append((n, 0, wd, None, None))
                else:
                    pef = True
            if wr_ccr and ccs == 0 and ccpe == 0:
                n_ccr_a[n] = wd
            elif load and ccs == 0 and ccpe == 1:
                n_ccr_a[n] = s.ent[n][0]

            if ccs == 0:
                oa = s.ocm_a[n]
                rv = s.ref[n]
                if oa == 1:
                    if refev:
                        rv = 1
                elif oa == 2:
                    if refev:
                        rv = 0
                elif oa == 3:
                    if refev:
                        rv = rv ^ 1
                elif oa == 4:
                    rv = 0
                elif oa == 5:
                    rv = 1
                elif oa >= 6:
                    pv = None
                    if restart:
                        pv = 1 if (cms != 0 or dir_ == 0) else 0
                    elif wrap and cms == 0:
                        pv = 1 ^ D
                    elif refev:
                        pv = M
                    if pv is not None:
                        rv = pv if oa == 6 else (1 ^ pv)
                n_ref[n] = rv

            if ((c >> 21) & 1) == 0:
                n_ocl[n] = 0
            elif trgl == 1:
                n_ocl[n] = 1
            elif upd:
                n_ocl[n] = 0

            ocx = (c >> 8) & 3
            if ocx == 0:
                out = mref[n]
            elif ocx == 1:
                out = mref[n] & mref[mm]
            elif ocx == 2:
                out = mref[n] | mref[mm]
            else:
                out = 1 ^ mref[mm]
            if out == 0:
                n_dtc[n] = 0
            elif s.dtc[n] < dtg:
                n_dtc[n] = s.dtc[n] + 1

            if cce == 0 or ccs == 1:
                pb = 0
            elif moe == 0 and s.ofc < dtg:
                pb = s.pol_a[n]
            elif moe == 0:
                pb = (ois >> n) & 1
            elif out == 1 and s.dtc[n] >= dtg:
                pb = 1 ^ s.pol_a[n]
            else:
                pb = s.pol_a[n]
            n_pwm |= pb << n

            if not armed[n]:
                n_evc[n] = 0
            elif sedge[n]:
                n_evc[n] = (s.evc[n] + 1) & 7
            if wrap:
                n_wrl[n] = 1
            elif capev[n]:
                n_wrl[n] = 0

            lvl = s.lvl[n]
            ovw = (c >> 20) & 1
            pop = rd_ccr and ccs == 1 and lvl != 0
            if rd_ccr and ccs == 1 and lvl <= 1:
                clr |= 1 << n
            stored = capev[n] and (lvl < 4 or ovw == 1)
            lost = capev[n] and lvl == 4 and ovw == 0
            drop = capev[n] and lvl == 4 and ovw == 1 and (not pop)
            if lost or drop:
                sets |= 1 << (4 + n)
            if stored:
                ent_wr.append((n, s.wp[n], cnt, X[n], s.wrl[n]))
            if ccs == 0:
                n_wp[n] = 0
                n_rp[n] = 0
                n_lvl[n] = 0
            else:
                if stored:
                    n_wp[n] = (s.wp[n] + 1) & 3
                if pop or drop:
                    n_rp[n] = (s.rp[n] + 1) & 3
                if stored and lvl < 4 and (not pop):
                    n_lvl[n] = lvl + 1
                elif pop and (not stored):
                    n_lvl[n] = lvl - 1

        # ---- flags ----
        if upd and (pend or urs == 0):
            sets |= 0x100
        if trig:
            sets |= 0x200
        if brk_as:
            sets |= 0x400
        if enc_err:
            sets |= 0x800
        if estep and encmode and edir != dir_:
            sets |= 0x1000
        if wto:
            sets |= 0x2000
        if pef:
            sets |= 0x4000
        n_stat = (stat & (0x7FFF ^ clr)) | sets
        if irqm == 0:
            n_irq = 1 if (stat & s.ien) != 0 else 0
        else:
            n_irq = 1 if (sets & s.ien) != 0 else 0

        # ---- input conditioning ----
        n_s1 = [(cap >> n) & 1 for n in range(4)]
        n_syn = list(s.s1)
        n_flt = list(flt)
        n_fcnt = list(s.fcnt)
        if stick:
            for n in range(4):
                if s.syn[n] == flt[n]:
                    n_fcnt[n] = 0
                elif s.fcnt[n] >= ((ccmr[n] >> 16) & 15):
                    n_flt[n] = s.syn[n]
                    n_fcnt[n] = 0
                else:
                    n_fcnt[n] = s.fcnt[n] + 1
        n_fdc = (s.fdc + 1) & 7
        n_tpc = ((s.tpc + 1) & 7) if tedge else s.tpc
        n_qap = flt[0]
        n_qbp = flt[1]

        # ---- commit ----
        s.ctrl = n_ctrl
        s.stat = n_stat
        s.ien = n_ien
        s.cnt = n_cnt
        s.psc = n_psc
        s.arr = n_arr
        s.rcr = n_rcr
        s.smc = n_smc
        s.brk = n_brk
        s.ccmr = n_ccmr
        s.wdg = n_wdg
        s.wdc = n_wdc
        s.psc_a = n_psc_a
        s.pcnt = n_pcnt
        s.arr_a = n_arr_a
        s.rcnt = n_rcnt
        s.ccr_a = n_ccr_a
        s.ocm_a = n_ocm_a
        s.pol_a = n_pol_a
        s.ref = n_ref
        s.ocl = n_ocl
        s.dtc = n_dtc
        s.ofc = n_ofc
        s.blc = n_blc
        s.rsc = n_rsc
        s.s1 = n_s1
        s.syn = n_syn
        s.flt = n_flt
        s.fcnt = n_fcnt
        s.fdc = n_fdc
        s.tprev = trgl
        s.tpc = n_tpc
        s.qap = n_qap
        s.qbp = n_qbp
        s.prev = X
        s.evc = n_evc
        s.wrl = n_wrl
        for (n, i, v, et, wt) in ent_wr:
            s.ent[n][i] = v
            if et is not None:
                s.etag[n][i] = et
                s.wtag[n][i] = wt
        s.wp = n_wp
        s.rp = n_rp
        s.lvl = n_lvl
        s.prdata = n_prdata
        s.pwm = n_pwm
        s.irq = n_irq


# ----------------------------------------------------------------------------
# cap_i stimulus generator
# ----------------------------------------------------------------------------
class CapGen:
    def setup(self, r, ranges, quad, init):
        self.r = r
        self.rg = ranges
        self.quad = quad
        self.val = init & 0xF
        self.c = [0, 0, 0, 0]
        for n in range(4):
            if ranges[n] is not None:
                self.c[n] = r.randint(1, ranges[n][1])
        self.ph = 0
        self.qd = 1
        self.qc = 3

    def next(self):
        r = self.r
        v = self.val
        first = 0
        if self.quad is not None:
            first = 2
            self.qc -= 1
            if self.qc <= 0:
                lo, hi, qflip, qerr = self.quad
                if r.random() < qflip:
                    self.qd = -self.qd
                st = self.qd * 2 if r.random() < qerr else self.qd
                self.ph = (self.ph + st) & 3
                self.qc = r.randint(lo, hi)
            a = 1 if self.ph in (1, 2) else 0
            b = 1 if self.ph in (2, 3) else 0
            v = (v & 0xC) | a | (b << 1)
        for n in range(first, 4):
            rg = self.rg[n]
            if rg is None:
                continue
            self.c[n] -= 1
            if self.c[n] <= 0:
                v ^= 1 << n
                self.c[n] = r.randint(rg[0], rg[1])
        self.val = v
        return v


# ----------------------------------------------------------------------------
# Testbench driver / checker
# ----------------------------------------------------------------------------
class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.rng = random.Random(seed)
        self.cap = 0
        self.capgen = None
        self.obs = DEF_OBS
        self.n = 0

    def drive(self, psel, pen, pwrite, paddr, pwdata, cap):
        d = self.dut
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwrite
        d.PADDR.value = paddr
        d.PWDATA.value = pwdata
        d.cap_i.value = cap

    def check(self):
        d = self.dut
        m = self.m
        pr = int(d.PRDATA.value)
        pw = int(d.pwm_o.value)
        iq = int(d.IRQ.value)
        rdy = int(d.PREADY.value)
        assert pr == m.prdata, "PRDATA %08x expected %08x (cycle %d)" % (pr, m.prdata, self.n)
        assert pw == m.pwm, "pwm_o %x expected %x (cycle %d)" % (pw, m.pwm, self.n)
        assert iq == m.irq, "IRQ %d expected %d (cycle %d)" % (iq, m.irq, self.n)
        assert rdy == 1, "PREADY not 1"

    def check_zero(self, what):
        d = self.dut
        assert int(d.PRDATA.value) == 0, "PRDATA not 0 in reset (%s)" % what
        assert int(d.pwm_o.value) == 0, "pwm_o not 0 in reset (%s)" % what
        assert int(d.IRQ.value) == 0, "IRQ not 0 in reset (%s)" % what
        assert int(d.PREADY.value) == 1, "PREADY not 1 in reset (%s)" % what

    async def reset(self, first=False, after_rise=False):
        d = self.dut
        if not first:
            if after_rise:
                await RisingEdge(d.PCLK)
                await Timer(2, "ns")
            else:
                await FallingEdge(d.PCLK)
                self.check()
                await Timer(self.rng.choice([1, 2, 3]), "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        if not first:
            self.check_zero("async")
        self.m.reset()
        self.drive(1, 1, 1, IEN, 0x7FFF, 0xF)
        await RisingEdge(d.PCLK)
        await Timer(1, "ns")
        self.check_zero("edge1")
        self.drive(1, 1, 0, ARR, 0, 0xF)
        await RisingEdge(d.PCLK)
        await Timer(1, "ns")
        self.check_zero("edge2")
        self.drive(1, 1, 1, CTRL, 0x1, 0xF)
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        self.check_zero("pre-release")
        self.drive(0, 0, 0, 0, 0, self.cap)
        d.PRESETn.value = 1
        self.m.step(0, 0, 0, 0, 0, self.cap)

    async def cyc(self, psel=0, pen=0, pwrite=0, paddr=0, pwdata=0):
        await FallingEdge(self.dut.PCLK)
        self.check()
        if self.capgen is not None:
            self.cap = self.capgen.next()
        self.drive(psel, pen, pwrite, paddr, pwdata, self.cap)
        self.m.step(psel, pen, pwrite, paddr, pwdata, self.cap)
        self.n += 1

    def addr(self, a):
        r = self.rng
        if r.random() < 0.5:
            return a
        return (r.getrandbits(20) << 12) | (a & 0xFFC) | r.getrandbits(2)

    async def write(self, a, data, hold=1):
        r = self.rng
        data &= M32
        mk = RMASK.get(a & 0xFFC)
        if mk is not None and r.random() < 0.5:
            data |= r.getrandbits(32) & (M32 ^ mk)
        if (a & 0xFFC) == BRK:
            lk = (self.m.brk >> 8) & 3
            if lk != 0:
                data = (data & (M32 ^ 0x300)) | (lk << 8)
        pa = self.addr(a)
        await self.cyc(1, 0, 1, pa, data)
        for _ in range(hold):
            await self.cyc(1, 1, 1, pa, data)

    async def read(self, a, hold=1):
        pa = self.addr(a)
        junk = self.rng.getrandbits(32)
        await self.cyc(1, 0, 0, pa, junk)
        for _ in range(hold):
            await self.cyc(1, 1, 0, pa, junk)

    async def idle(self, n=1, obs=None):
        r = self.rng
        lst = obs if obs is not None else self.obs
        for _ in range(n):
            a = self.addr(r.choice(lst))
            if r.random() < 0.25:
                await self.cyc(0, 1, r.getrandbits(1), a, r.getrandbits(32))
            else:
                await self.cyc(0, 0, r.getrandbits(1), a, r.getrandbits(32))


async def new_tb(dut, seed):
    tb = TB()
    tb.setup(dut, seed)
    tb.drive(0, 0, 0, 0, 0, 0)
    dut.PRESETn.value = 0
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    await tb.reset(first=True)
    return tb


# ----------------------------------------------------------------------------
# Random configuration helpers
# ----------------------------------------------------------------------------
def rb(r, p):
    return 1 if r.random() < p else 0


def gen_ccmr(r, focus):
    if focus == "cap":
        pc = 0.85
    elif focus == "pwm":
        pc = 0.08
    else:
        pc = 0.4
    icf = r.choice([0, 0, 0, 0, 1, 1, 2, 3, r.randint(4, 15)])
    v = rb(r, 0.88)
    v |= rb(r, pc) << 1
    v |= rb(r, 0.5) << 2
    v |= rb(r, 0.5) << 3
    v |= r.choice([0, 1, 2, 3, 3, 4, 5, 6, 6, 6, 7, 7]) << 4
    v |= rb(r, 0.25) << 7
    v |= r.choice([0, 0, 0, 0, 1, 2, 3]) << 8
    v |= r.choice([0, 0, 0, 1, 2, 3]) << 10
    v |= r.choice([1, 2, 3, 3, 3, 0]) << 12
    v |= r.choice([0, 0, 0, 1, 2, 3]) << 14
    v |= icf << 16
    v |= rb(r, 0.5) << 20
    v |= rb(r, 0.2) << 21
    v |= rb(r, 0.12) << 22
    return v


def gen_brk(r, focus):
    v = rb(r, 0.7 if focus == "brk" else 0.3)
    v |= rb(r, 0.5) << 1
    v |= rb(r, 0.5) << 2
    v |= rb(r, 0.85) << 3
    v |= r.getrandbits(4) << 4
    v |= r.choice([0, 0, 0, 1, 1, 2, 3, r.randint(4, 15)]) << 10
    v |= r.choice([0, 0, 0, 1, 2, r.randint(3, 15)]) << 14
    v |= r.choice([0, 0, 1, 2, 3]) << 18
    v |= rb(r, 0.5) << 20
    v |= rb(r, 0.5) << 21
    v |= rb(r, 0.25) << 22
    return v


def gen_smc(r, focus):
    if focus == "enc":
        sms = r.choice([6, 7])
    else:
        sms = r.choice([0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7])
    v = sms | (rb(r, 0.5) << 3) | (r.randint(0, 3) << 4)
    v |= r.choice([0, 0, 0, 1, 2, 3]) << 6
    v |= rb(r, 0.5) << 8
    v |= r.randint(0, 3) << 9
    return v


def gen_wdg(r):
    return rb(r, 0.5) | (r.randint(0, 3) << 1) | (r.choice([0, 1, 2, 3, 5, 8, r.randint(0, 40)]) << 3)


def gen_ctrl(r):
    v = rb(r, 0.92)
    v |= rb(r, 0.12) << 1
    v |= rb(r, 0.5) << 2
    v |= r.choice([0, 0, 0, 1, 2, 3]) << 3
    v |= rb(r, 0.5) << 5
    v |= rb(r, 0.1) << 6
    v |= rb(r, 0.5) << 7
    v |= r.choice([0, 0, 0, 1, 2, 3]) << 8
    v |= rb(r, 0.4) << 10
    v |= rb(r, 0.3) << 11
    v |= rb(r, 0.5) << 12
    v |= rb(r, 0.3) << 13
    v |= rb(r, 0.3) << 14
    return v


def make_capgen(r, ccm, fdiv, sms, init):
    ranges = []
    needs = []
    for n in range(4):
        need = (((ccm[n] >> 16) & 15) + 1) << fdiv
        needs.append(need)
        cls = r.choice([(1, 4), (2, 12), (5, 40), (30, 120), None])
        if cls is None:
            ranges.append(None)
            if r.random() < 0.5:
                init ^= 1 << n
        elif r.random() < 0.6:
            ranges.append((need + cls[0], need * 2 + cls[1]))
        else:
            ranges.append(cls)
    quad = None
    pq = 0.85 if sms >= 6 else 0.15
    if r.random() < pq:
        nd = max(needs[0], needs[1]) + 1
        if r.random() < 0.2:
            lo, hi = 1, 3
        else:
            lo, hi = nd, nd + r.choice([2, 6, 20])
        quad = (lo, hi, r.choice([0, 0.05, 0.3]), r.choice([0, 0.03, 0.1]))
    g = CapGen()
    g.setup(r, ranges, quad, init)
    return g


EVB = [0, 1, 2, 3, 8, 8, 9, 9, 10, 12, 13, 14, 15]
NLB = [0, 1, 2, 3, 4, 5, 6, 7] + list(range(10, 23))
OPS = ["idle", "evt", "stat", "rdccr", "wrccr", "cnt", "arr", "psc", "rcr", "ctrl", "ccmr",
       "smc", "brk", "wdg", "ien", "misc"]


async def epoch(tb, focus, ncyc, do_reset):
    r = tb.rng
    m = tb.m
    if do_reset:
        await tb.reset(after_rise=(r.random() < 0.3))
    base = r.choice([0] * 7 + [0x80000000, 0xFFFFFFF0, 0x7FFFFFFA, 0xFFFC])
    if focus == "pwm":
        span = r.randint(4, 40)
    else:
        span = r.choice([0, 1, 2, 3, 5, 8, 12, 20])
    arr = min(base + span, M32)

    def val():
        if r.random() < 0.08:
            return r.choice([0, M32, arr, r.getrandbits(32)])
        return (base + r.randint(0, span + 1)) & M32

    ctrl = gen_ctrl(r)
    smc = gen_smc(r, focus)
    ccm = [gen_ccmr(r, focus) for _ in range(4)]
    cfg = [(PSC, r.choice([0, 0, 0, 1, 1, 2, 3, 5])), (ARR, arr),
           (RCR, r.choice([0, 0, 0, 1, 2, 3])), (SMC, smc), (BRK, gen_brk(r, focus)),
           (WDG, gen_wdg(r)),
           (IEN, r.choice([0x7FFF, r.getrandbits(15), r.getrandbits(15), 0]))]
    for n in range(4):
        cfg.append((CCMR0 + 4 * n, ccm[n]))
        cfg.append((CCR0 + 4 * n, val()))
    if base != 0 or r.random() < 0.3:
        cfg.append((CNT, val()))
    r.shuffle(cfg)
    late = r.random() < 0.7
    if not late:
        cfg.insert(r.randint(0, len(cfg)), (CTRL, ctrl))
    for (a, d) in cfg:
        await tb.write(a, d)
    tb.capgen = make_capgen(r, ccm, (ctrl >> 8) & 3, smc & 7, tb.cap)
    if late:
        await tb.write(CTRL, ctrl)
    if r.random() < 0.5:
        await tb.write(EVT, 0x100)

    wts = [r.choice([10, 25, 60]), 3, 2, 3, 2, 0.5, 1, 0.5, 0.5, 1.5, 1.5, 0.7, 1.5, 0.7, 0.7, 1]
    for i in range(1, len(wts)):
        wts[i] = wts[i] * r.choice([0, 0.5, 1, 1, 2])
    if focus == "cap":
        wts[3] += 2
        wts[1] += 1

    end = tb.n + ncyc
    while tb.n < end:
        op = r.choices(OPS, weights=wts)[0]
        if op == "idle":
            if r.random() < 0.9:
                await tb.idle(r.randint(1, 12))
            else:
                await tb.idle(r.randint(20, 70))
        elif op == "evt":
            d = 0
            for _ in range(r.choice([1, 1, 1, 2, 3])):
                d |= 1 << r.choice(EVB)
            if r.random() < 0.02:
                d = 0xFFFF
            await tb.write(EVT, d, hold=(2 if r.random() < 0.1 else 1))
        elif op == "stat":
            d = r.choice([0x7FFF, r.getrandbits(15), 1 << r.randint(0, 14), 0x400, 0xF])
            await tb.write(STAT, d)
        elif op == "rdccr":
            await tb.read(CCR0 + 4 * r.randint(0, 3), hold=r.choice([1, 1, 1, 2, 3, 5]))
        elif op == "wrccr":
            await tb.write(CCR0 + 4 * r.randint(0, 3), val())
        elif op == "cnt":
            await tb.write(CNT, val())
        elif op == "arr":
            await tb.write(ARR, val())
        elif op == "psc":
            await tb.write(PSC, r.choice([0, 0, 1, 2, 3, 4]))
        elif op == "rcr":
            await tb.write(RCR, r.choice([0, 0, 1, 2, 3]))
        elif op == "ctrl":
            d = m.ctrl ^ (1 << r.randint(0, 14))
            if r.random() < 0.3:
                d ^= 1 << r.randint(0, 14)
            if r.random() < 0.45:
                d |= 1
            if r.random() < 0.3:
                d |= 0x1000
            await tb.write(CTRL, d)
        elif op == "ccmr":
            n = r.randint(0, 3)
            if r.random() < 0.25:
                d = gen_ccmr(r, focus)
            else:
                d = m.ccmr[n] ^ (1 << r.randint(0, 22))
                if r.random() < 0.3:
                    d ^= 1 << r.randint(0, 22)
            await tb.write(CCMR0 + 4 * n, d)
        elif op == "smc":
            if r.random() < 0.3:
                d = gen_smc(r, focus)
            else:
                d = m.smc ^ (1 << r.randint(0, 10))
            await tb.write(SMC, d)
        elif op == "brk":
            x = r.random()
            cur = m.brk
            if x < 0.4:
                d = cur | 8
            elif x < 0.7:
                d = cur ^ (1 << r.choice(NLB))
            elif x < 0.8:
                d = cur | (r.randint(1, 3) << 8)
            else:
                d = gen_brk(r, focus)
            await tb.write(BRK, d)
        elif op == "wdg":
            if r.random() < 0.5:
                d = gen_wdg(r)
            else:
                d = m.wdg ^ (1 << r.randint(0, 12))
            await tb.write(WDG, d)
        elif op == "ien":
            await tb.write(IEN, r.choice([0x7FFF, r.getrandbits(15), r.getrandbits(15), 0]))
        else:
            if r.random() < 0.4:
                a = r.choice([MIS, MON, CAPS, 0x58, 0x5C, 0x7C, 0xFFC,
                              (1 << r.randint(7, 11)) | r.choice(ALLREG)])
                await tb.write(a, r.getrandbits(32))
            else:
                a = r.choice(ALLREG + [0x58, 0x100, 0xFFC])
                await tb.read(a, hold=r.choice([1, 1, 2]))
    await tb.idle(2)


async def run_epochs(dut, seed, focus, count, ncyc):
    tb = await new_tb(dut, seed)
    for i in range(count):
        dr = (i != 0) and (tb.rng.random() < 0.75)
        await epoch(tb, focus, ncyc, dr)
    tb.capgen = None
    await tb.idle(3)


# ----------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_and_registers(dut):
    """Reset values, masks, walking ones, all ones, unmapped offsets."""
    tb = await new_tb(dut, 11)
    for a in ALLREG:
        await tb.read(a)
    for a in [0x58, 0x5C, 0x80, 0x100, 0x114, 0x400, 0x800, 0xFFC]:
        await tb.read(a)
    await tb.idle(2)
    # ascending walking ones
    for a in ALLREG:
        for b in range(32):
            await tb.write(a, 1 << b)
            await tb.idle(1, obs=[a])
    await tb.idle(3)
    await tb.reset()
    # all ones
    for a in ALLREG:
        await tb.write(a, M32)
        await tb.read(a)
        await tb.idle(2, obs=[a, STAT])
    for a in ALLREG:
        await tb.idle(1, obs=[a])
    await tb.idle(20)
    await tb.reset(after_rise=True)
    # descending walking ones, registers in reverse order
    for a in reversed(ALLREG):
        for b in range(31, -1, -1):
            await tb.write(a, 1 << b)
            await tb.idle(1, obs=[a])
    await tb.idle(3)
    await tb.reset()
    for a in reversed(ALLREG):
        await tb.write(a, M32)
        await tb.idle(2, obs=[a, STAT])
        await tb.write(a, 0)
        await tb.idle(2, obs=[a, STAT])
    # writes to unmapped / aliased offsets must do nothing
    await tb.reset()
    for a in [0x58, 0x5C, 0x80, 0x100, 0x108, 0x214, 0x41C, 0x82C, 0xFFC, MIS, MON, CAPS]:
        await tb.write(a, M32)
    for a in ALLREG:
        await tb.idle(1, obs=[a])
    await tb.idle(3)


@cocotb.test()
async def test_timebase_directed(dut):
    """Counting modes, prescaler, repetition, preload, compare outputs."""
    tb = await new_tb(dut, 101)
    m = tb.m
    ob = [CNT, STAT, CNT, MON]
    k = 0
    for cms in range(4):
        for d in range(2):
            for var in range(4):
                if k:
                    await tb.reset(after_rise=(k % 3 == 0))
                k += 1
                arr = [5, 3, 1, 6][var]
                await tb.write(ARR, arr)
                await tb.write(PSC, [0, 1, 0, 2][var])
                await tb.write(RCR, [0, 0, 2, 1][var])
                for n in range(4):
                    await tb.write(CCR0 + 4 * n, [0, 2, arr, arr + 2][(n + var) % 4])
                    ocm = [6, 7, 3, 1, 2, 5, 4, 6][(n + k) % 8]
                    asy = ((n + var) & 1) if cms else 0
                    cc = 1 | (((var >> 1) & 1) << 2) | ((var & 1) << 3) | (ocm << 4) | (asy << 7)
                    await tb.write(CCMR0 + 4 * n, cc)
                await tb.write(BRK, 0x8 | ((var & 1) << 10))
                await tb.write(IEN, 0x7FFF)
                await tb.write(EVT, 0x100)
                cv = 1 | (d << 2) | (cms << 3) | ((var & 1) << 5) | (((var >> 1) & 1) << 7)
                cv |= ((k & 1) << 13) | (((k >> 1) & 1) << 14) | (((k >> 2) & 1) << 10)
                await tb.write(CTRL, cv)
                await tb.idle(70, obs=ob)
                await tb.write(ARR, 3)
                await tb.write(CCR0, 1)
                await tb.idle(30, obs=ob)
                await tb.write(PSC, 1)
                await tb.write(STAT, 0x7FFF)
                await tb.write(EVT, 0x100 | (0x1000 << (k & 3)))
                await tb.idle(40, obs=ob)
                await tb.write(CTRL, m.ctrl | 2)
                await tb.idle(30, obs=ob)
    # wide prescaler
    await tb.reset()
    await tb.write(PSC, 260)
    await tb.write(ARR, 2)
    await tb.write(EVT, 0x100)
    await tb.write(IEN, 0x100)
    await tb.write(CTRL, 1)
    await tb.idle(1300, obs=[CNT, CNT, STAT])
    # counter wrap without overflow, and large values
    await tb.reset()
    await tb.write(ARR, 5)
    await tb.write(CNT, 0xFFFFFFFC)
    await tb.write(CTRL, 1)
    await tb.idle(20, obs=[CNT, STAT])
    await tb.write(CTRL, 1 | 4)
    await tb.write(CNT, 0x10002)
    await tb.idle(12, obs=[CNT, STAT])
    await tb.write(CTRL, 1 | (1 << 14))
    await tb.write(ARR, 0x80000003)
    await tb.write(CNT, 0x7FFFFFFE)
    await tb.idle(14, obs=[CNT, STAT])
    await tb.write(STAT, 0x100)
    await tb.idle(6, obs=[CNT, STAT])


@cocotb.test()
async def test_filter(dut):
    """Synchronizer, sample divider and digital filter, seen through MON."""
    tb = await new_tb(dut, 303)
    r = tb.rng
    ob = [MON, MON, MON, CAPS, STAT, WDG]
    for ep in range(11):
        if ep:
            await tb.reset()
        fdiv = ep % 4
        if ep < 4:
            icfs = [[0, 1, 7, 15], [15, 3, 0, 8], [2, 15, 5, 1], [1, 0, 15, 4]][ep]
        else:
            icfs = [r.choice([0, 1, 2, 3, 4, 7, 8, 15]) for _ in range(4)]
        for n in range(4):
            await tb.write(CCMR0 + 4 * n, (icfs[n] << 16) | 3 | (3 << 12))
        await tb.write(SMC, (r.randint(0, 3) << 4) | (rb(r, 0.5) << 3) | (1 << 8))
        await tb.write(WDG, 1 | (r.randint(0, 2) << 1) | (r.randint(1, 6) << 3))
        await tb.write(IEN, 0x7FFF)
        await tb.write(CTRL, 1 | (fdiv << 8))
        ranges = []
        for n in range(4):
            need = (icfs[n] + 1) << fdiv
            lo = max(1, need - r.randint(0, 2 << fdiv))
            hi = need + 2 + r.randint(1, 4 << fdiv)
            ranges.append((lo, hi))
        g = CapGen()
        g.setup(r, ranges, None, tb.cap)
        tb.capgen = g
        await tb.idle(800, obs=ob)
        await tb.write(CTRL, 1 | (((fdiv + 1 + (ep & 1)) & 3) << 8))
        await tb.idle(200, obs=ob)
    tb.capgen = None
    await tb.idle(3)


@cocotb.test()
async def test_watchdog_and_fifo(dut):
    """Watchdog counter wrap, timeout break; capture FIFO with software captures."""
    tb = await new_tb(dut, 404)
    r = tb.rng
    await tb.write(BRK, 0x8 | (1 << 21))
    await tb.write(CCMR0, 1 | (5 << 4))
    await tb.write(IEN, 0x2000)
    await tb.write(WDG, 1 | (10 << 3))
    await tb.idle(6, obs=[WDG, STAT])
    await tb.write(WDG, 1 | (2 << 3))
    await tb.idle(1080, obs=[WDG, STAT, BRK])
    await tb.write(STAT, 0x7FFF)
    await tb.write(WDG, 1 | (0x3FF << 3))
    await tb.idle(30, obs=[WDG])
    await tb.write(WDG, 1 | (3 << 1) | (4 << 3))
    await tb.write(PSC, 3)
    await tb.write(EVT, 0x100)
    await tb.write(CTRL, 1)
    await tb.idle(40, obs=[WDG, STAT, CNT])
    await tb.write(PSC, 7)
    await tb.write(EVT, 0x100)
    await tb.idle(60, obs=[WDG, STAT, CNT])

    # FIFO with software captures
    await tb.reset()
    fo = [CAPS, STAT, CAPS, 0x40, 0x44, 0x48, 0x4C]
    await tb.write(ARR, 9)
    await tb.write(IEN, 0xFF)
    for n in range(4):
        await tb.write(CCMR0 + 4 * n, 3 | ((n & 1) << 20))
    await tb.write(CTRL, 1)
    for i in range(40):
        if r.random() < 0.5:
            await tb.write(EVT, r.getrandbits(4))
        else:
            await tb.idle(r.randint(1, 3), obs=fo)
    for i in range(420):
        x = r.random()
        if x < 0.3:
            await tb.write(EVT, r.getrandbits(4), hold=r.choice([1, 1, 2]))
        elif x < 0.62:
            await tb.read(CCR0 + 4 * r.randint(0, 3), hold=r.choice([1, 1, 2, 5]))
        elif x < 0.68:
            await tb.write(STAT, r.choice([0xFF, 0xF0, 0x0F, r.getrandbits(8)]))
        elif x < 0.72:
            await tb.write(CCR0 + 4 * r.randint(0, 3), r.getrandbits(32))
        elif x < 0.75:
            n = r.randint(0, 3)
            await tb.write(CCMR0 + 4 * n, tb.m.ccmr[n] ^ r.choice([2, 1 << 20]))
        else:
            await tb.idle(r.randint(1, 3), obs=fo)
    await tb.idle(3)


@cocotb.test()
async def test_random_general(dut):
    await run_epochs(dut, 1001, "gen", 40, 500)


@cocotb.test()
async def test_random_pwm(dut):
    await run_epochs(dut, 2002, "pwm", 30, 600)


@cocotb.test()
async def test_random_capture(dut):
    await run_epochs(dut, 3003, "cap", 30, 500)


@cocotb.test()
async def test_random_encoder(dut):
    await run_epochs(dut, 4004, "enc", 30, 500)


@cocotb.test()
async def test_random_break(dut):
    await run_epochs(dut, 5005, "brk", 24, 500)


@cocotb.test()
async def test_random_general2(dut):
    await run_epochs(dut, 6006, "gen", 30, 500)
