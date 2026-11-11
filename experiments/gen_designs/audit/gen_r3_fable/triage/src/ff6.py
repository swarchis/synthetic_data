import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF
PAIR = (1, 0, 3, 2)
GRAY = (0, 1, 3, 2)


# ----------------------------------------------------------------------------
# Cycle-accurate reference model (straight transcription of the specification)
# ----------------------------------------------------------------------------
class Model:
    def reset(self):
        s = self
        s.ctrl = 0
        s.stat = 0
        s.ien = 0
        s.cnt = 0
        s.psc = 0
        s.arr = M32
        s.rcr = 0
        s.smc = 0
        s.brk = 0
        s.ccmr = [0, 0, 0, 0]
        s.wdcfg = 0
        s.wdc = 0
        s.psc_a = 0
        s.pcnt = 0
        s.arr_a = M32
        s.rcnt = 0
        s.ccr_a = [0, 0, 0, 0]
        s.ocm_a = [0, 0, 0, 0]
        s.pol_a = [0, 0, 0, 0]
        s.ref = [0, 0, 0, 0]
        s.ocl = [0, 0, 0, 0]
        s.dtc = [0, 0, 0, 0]
        s.ofc = 0
        s.blc = 0
        s.rsc = 0
        s.s1 = [0, 0, 0, 0]
        s.syn = [0, 0, 0, 0]
        s.flt = [0, 0, 0, 0]
        s.fcnt = [0, 0, 0, 0]
        s.fdc = 0
        s.tprev = 0
        s.tpc = 0
        s.qap = 0
        s.qbp = 0
        s.prev = [0, 0, 0, 0]
        s.evc = [0, 0, 0, 0]
        s.wrl = [0, 0, 0, 0]
        s.ent = [[0, 0, 0, 0] for _ in range(4)]
        s.etag = [[0, 0, 0, 0] for _ in range(4)]
        s.wtag = [[0, 0, 0, 0] for _ in range(4)]
        s.wp = [0, 0, 0, 0]
        s.rp = [0, 0, 0, 0]
        s.lvl = [0, 0, 0, 0]
        s.prdata = 0
        s.pwm = 0
        s.irq = 0

    def mref(self):
        return [self.ref[n] & (1 - self.ocl[n]) for n in range(4)]

    def trgl(self):
        return self.flt[(self.smc >> 4) & 3] ^ ((self.smc >> 3) & 1)

    def readval(self, idx):
        s = self
        if idx == 0:
            return s.ctrl
        if idx == 1:
            return s.stat
        if idx == 2:
            return s.ien
        if idx == 3:
            return s.stat & s.ien
        if idx == 4:
            return 0
        if idx == 5:
            if (s.ctrl >> 14) & 1:
                return (s.cnt & 0x7FFFFFFF) | (((s.stat >> 8) & 1) << 31)
            return s.cnt
        if idx == 6:
            return s.psc
        if idx == 7:
            return s.arr
        if idx == 8:
            return s.rcr
        if idx == 9:
            mr = s.mref()
            v = 0
            for n in range(4):
                v |= s.flt[n] << n
                v |= mr[n] << (4 + n)
            v |= s.trgl() << 8
            return v
        if idx == 10:
            return s.smc
        if idx == 11:
            return s.brk
        if 12 <= idx <= 15:
            return s.ccmr[idx - 12]
        if 16 <= idx <= 19:
            n = idx - 16
            if (s.ccmr[n] >> 1) & 1:
                return s.ent[n][s.rp[n]]
            return s.ent[n][0]
        if idx == 20:
            v = 0
            for n in range(4):
                r = s.rp[n]
                v |= (s.lvl[n] | (s.etag[n][r] << 4) | (s.wtag[n][r] << 5)) << (8 * n)
            return v
        if idx == 21:
            return s.wdcfg | (s.wdc << 16)
        return 0

    def step(self, psel, pen, pwr, paddr, wd, cap):
        s = self
        idx = (paddr >> 2) & 0x3FF
        acc = bool(psel) and bool(pen)
        wr = acc and bool(pwr)
        rd = acc and not pwr
        n_prdata = s.readval(idx)

        ctrl = s.ctrl
        cen = ctrl & 1
        opm = (ctrl >> 1) & 1
        dirr = (ctrl >> 2) & 1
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

        stat = s.stat
        bif = (stat >> 10) & 1
        ccm = s.ccmr
        flt = s.flt
        cnt = s.cnt

        evt_w = wr and idx == 4
        evd = wd if evt_w else 0

        # ---- sample tick
        samp = (s.fdc & ((1 << fdiv) - 1)) == 0

        # ---- trigger
        trgl = s.trgl()
        trig_edge = (trgl == 1 and s.tprev == 0) or (tbe == 1 and trgl == 0 and s.tprev == 1)
        tmask = (1 << tps) - 1
        trig_pass = (s.tpc & tmask) == tmask
        sw_trig = bool((evd >> 9) & 1)
        trig_ev = (trig_edge and trig_pass) or sw_trig

        # ---- quadrature / encoder
        a_chg = flt[0] != s.qap
        b_chg = flt[1] != s.qbp
        qstep = a_chg != b_chg
        qerr = a_chg and b_chg
        if (a_chg and flt[0] == flt[1]) or (b_chg and flt[0] != flt[1]):
            qdir = 1
        else:
            qdir = 0
        if encm == 0:
            enc_step = qstep
            edir = qdir
        elif encm == 1:
            enc_step = qstep and a_chg
            edir = qdir
        elif encm == 2:
            enc_step = qstep and b_chg
            edir = qdir
        else:
            enc_step = flt[0] == 1 and s.qap == 0
            edir = flt[1]
        enc_mode = sms >= 6
        enc_err = qerr and enc_mode and encm != 3

        if sms == 2:
            clk_ev = trgl == 1
        elif sms == 5:
            clk_ev = trig_ev
        elif enc_mode:
            clk_ev = enc_step
        else:
            clk_ev = True

        # ---- capture events
        mref = s.mref()
        x = [0, 0, 0, 0]
        sel_edge = [False] * 4
        cap_ev = [False] * 4
        for n in range(4):
            c = ccm[n]
            m = PAIR[n]
            ics = (c >> 10) & 3
            if ics == 0:
                xn = flt[n]
            elif ics == 1:
                xn = flt[m]
            elif ics == 2:
                xn = trgl
            else:
                xn = mref[m]
            x[n] = xn
            se = (xn == 1 and s.prev[n] == 0 and ((c >> 12) & 1) == 1) or \
                 (xn == 0 and s.prev[n] == 1 and ((c >> 13) & 1) == 1)
            sel_edge[n] = se
            armed = (c & 3) == 3
            pm = (1 << ((c >> 14) & 3)) - 1
            pin = armed and se and (s.evc[n] & pm) == pm
            sw = ((evd >> n) & 1) == 1 and ((c >> 1) & 1) == 1
            cap_ev[n] = bool(pin or sw)

        # ---- time base events
        tick = bool(cen == 1 and clk_ev and s.pcnt == s.psc_a)
        d = edir if enc_mode else dirr
        ovf = tick and d == 0 and cnt == s.arr_a
        unf = tick and d == 1 and cnt == 0
        wrap = ovf or unf
        mdir = (1 - d) if (wrap and cms != 0) else d
        period_end = wrap and s.rcnt == 0
        sw_upd = bool((evd >> 8) & 1)
        cap_restart = False
        for n in range(4):
            if cap_ev[n] and ((ccm[n] >> 22) & 1):
                cap_restart = True
        restart = bool(sw_upd or cap_restart or (trig_ev and sms in (1, 4, 7)))
        update = (period_end or restart) and udis == 0
        load = update and (ldm == 0 or ldok == 1)
        rld = s.arr if (load and arpe == 1) else s.arr_a

        # ---- watchdog
        wde = s.wdcfg & 1
        wds = (s.wdcfg >> 1) & 3
        wdv = (s.wdcfg >> 3) & 0x3FF
        if wds == 0:
            activity = trig_edge
        elif wds == 1:
            activity = qstep
        elif wds == 2:
            activity = cap_ev[0] or cap_ev[1] or cap_ev[2] or cap_ev[3]
        else:
            activity = tick
        wd_to = samp and wde == 1 and (not activity) and s.wdc == wdv
        if wde == 0 or activity:
            n_wdc = 0
        elif samp:
            n_wdc = 0 if s.wdc == wdv else ((s.wdc + 1) & 0x3FF)
        else:
            n_wdc = s.wdc

        # ---- break
        brk_as = bool((bke == 1 and flt[3] != bkp and s.blc == 0)
                      or ((evd >> 10) & 1)
                      or (bkq == 1 and enc_err)
                      or (bkw == 1 and wd_to))

        # ---- flags
        fset = 0
        fclr = 0
        pef = False
        ccf_cms = cms == 0 or cms == 3 or (cms == 1 and mdir == 1) or (cms == 2 and mdir == 0)

        # ---- lock protection mask for CCMRn
        prot = 0
        if lock >= 2:
            prot |= 0x4
        if lock == 3:
            prot |= 0x3F8

        n_ccmr = [0] * 4
        n_ccr_a = [0] * 4
        n_ocm_a = [0] * 4
        n_pol_a = [0] * 4
        n_ref = [0] * 4
        n_ocl = [0] * 4
        n_dtc = [0] * 4
        n_evc = [0] * 4
        n_wrl = [0] * 4
        n_wp = [0] * 4
        n_rp = [0] * 4
        n_lvl = [0] * 4
        ent_wr = []
        n_pwm = 0

        for n in range(4):
            c = ccm[n]
            m = PAIR[n]
            cce = c & 1
            ccs = (c >> 1) & 1
            ccpe = (c >> 3) & 1
            asy = (c >> 7) & 1
            ocx = (c >> 8) & 3
            ovw = (c >> 20) & 1
            occe = (c >> 21) & 1

            # CCMRn write
            ccmr_w = wr and idx == 12 + n
            nc = c
            if ccmr_w:
                if (wd ^ c) & prot:
                    pef = True
                nc = (wd & 0x7FFFFF & ~prot) | (c & prot)
            n_ccmr[n] = nc

            if ccmr_w and ocpe == 0 and lock != 3:
                n_ocm_a[n] = (wd >> 4) & 7
            elif load and ocpe == 1:
                n_ocm_a[n] = (c >> 4) & 7
            else:
                n_ocm_a[n] = s.ocm_a[n]

            if ccmr_w and ocpe == 0 and lock < 2:
                n_pol_a[n] = (wd >> 2) & 1
            elif load and ocpe == 1:
                n_pol_a[n] = (c >> 2) & 1
            else:
                n_pol_a[n] = s.pol_a[n]

            # CCRn write / read
            ccr_w = wr and idx == 16 + n
            ccr_r = rd and idx == 16 + n
            if ccr_w and ccs == 0 and ccpe == 0:
                n_ccr_a[n] = wd
            elif load and ccs == 0 and ccpe == 1:
                n_ccr_a[n] = s.ent[n][0]
            else:
                n_ccr_a[n] = s.ccr_a[n]
            if ccr_w:
                if ccs == 1:
                    pef = True
                else:
                    ent_wr.append((n, 0, wd, None, None))

            # compare match
            cv = s.ccr_a[m] if (asy == 1 and mdir == 1) else s.ccr_a[n]
            cmp_m = tick and ccs == 0 and cnt == cv
            forced = ((evd >> (12 + n)) & 1) == 1 and ccs == 0
            ref_ev = cmp_m or forced
            if (cmp_m and ccf_cms) or cap_ev[n] or ((evd >> n) & 1):
                fset |= 1 << n

            # output reference
            r = s.ref[n]
            if ccs == 0:
                oa = s.ocm_a[n]
                if oa == 1:
                    if ref_ev:
                        r = 1
                elif oa == 2:
                    if ref_ev:
                        r = 0
                elif oa == 3:
                    if ref_ev:
                        r = 1 - r
                elif oa == 4:
                    r = 0
                elif oa == 5:
                    r = 1
                elif oa >= 6:
                    pv = None
                    if restart:
                        pv = 1 if (cms != 0 or dirr == 0) else 0
                    elif wrap and cms == 0:
                        pv = 1 - d
                    elif ref_ev:
                        pv = mdir
                    if pv is not None:
                        r = pv if oa == 6 else (1 - pv)
            n_ref[n] = r

            # output clear latch
            if occe == 0:
                n_ocl[n] = 0
            elif trgl == 1:
                n_ocl[n] = 1
            elif update:
                n_ocl[n] = 0
            else:
                n_ocl[n] = s.ocl[n]

            # output pin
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
            elif s.dtc[n] < dtg:
                n_dtc[n] = s.dtc[n] + 1
            else:
                n_dtc[n] = s.dtc[n]
            if cce == 0 or ccs == 1:
                b = 0
            elif moe == 0 and s.ofc < dtg:
                b = s.pol_a[n]
            elif moe == 0:
                b = (ois >> n) & 1
            elif out == 1 and s.dtc[n] >= dtg:
                b = 1 - s.pol_a[n]
            else:
                b = s.pol_a[n]
            n_pwm |= b << n

            # capture edge counter
            armed = cce == 1 and ccs == 1
            if not armed:
                n_evc[n] = 0
            elif sel_edge[n]:
                n_evc[n] = (s.evc[n] + 1) & 7
            else:
                n_evc[n] = s.evc[n]

            # FIFO
            lvl = s.lvl[n]
            wp = s.wp[n]
            rp = s.rp[n]
            ce = cap_ev[n]
            pop = ccr_r and ccs == 1 and lvl != 0
            if ccr_r and ccs == 1 and lvl <= 1:
                fclr |= 1 << n
            stored = ce and (lvl < 4 or ovw == 1)
            lost = ce and lvl == 4 and ovw == 0
            drop = ce and lvl == 4 and ovw == 1 and not pop
            if lost or drop:
                fset |= 1 << (4 + n)
            if stored:
                ent_wr.append((n, wp, cnt, x[n], s.wrl[n]))
            if ccs == 0:
                n_wp[n] = 0
                n_rp[n] = 0
                n_lvl[n] = 0
            else:
                n_wp[n] = ((wp + 1) & 3) if stored else wp
                n_rp[n] = ((rp + 1) & 3) if (pop or drop) else rp
                if stored and lvl < 4 and not pop:
                    n_lvl[n] = lvl + 1
                elif pop and not stored:
                    n_lvl[n] = lvl - 1
                else:
                    n_lvl[n] = lvl
            if wrap:
                n_wrl[n] = 1
            elif ce:
                n_wrl[n] = 0
            else:
                n_wrl[n] = s.wrl[n]

        # ---- CTRL
        ctrl_w = wr and idx == 0
        if ctrl_w:
            nl = (wd >> 12) & 1
        elif update:
            nl = 0
        else:
            nl = ldok
        if ctrl_w:
            ncen = wd & 1
        elif brk_as and bkh == 1:
            ncen = 0
        elif trig_ev and sms in (3, 4):
            ncen = 1
        elif update and opm == 1:
            ncen = 0
        else:
            ncen = cen
        if ctrl_w and cms == 0 and not enc_mode:
            ndir = (wd >> 2) & 1
        elif enc_step and enc_mode:
            ndir = edir
        elif restart and cms != 0:
            ndir = 0
        elif wrap and cms != 0:
            ndir = 1 - dirr
        else:
            ndir = dirr
        base = (wd & 0x7FFF) if ctrl_w else ctrl
        n_ctrl = (base & 0x6FFA) | ncen | (ndir << 2) | (nl << 12)

        # ---- IEN
        n_ien = (wd & 0x7FFF) if (wr and idx == 2) else s.ien

        # ---- CNT
        if wr and idx == 5:
            n_cnt = wd
        elif restart:
            n_cnt = 0 if (cms != 0 or dirr == 0) else rld
        elif tick:
            if d == 0:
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

        # ---- prescaler
        if restart:
            n_pcnt = 0
        elif clk_ev and cen == 1:
            n_pcnt = 0 if s.pcnt == s.psc_a else ((s.pcnt + 1) & 0xFFFF)
        else:
            n_pcnt = s.pcnt
        n_psc_a = s.psc if load else s.psc_a
        n_psc = (wd & 0xFFFF) if (wr and idx == 6) else s.psc

        # ---- auto reload
        arr_w = wr and idx == 7
        if arr_w and arpe == 0:
            n_arr_a = wd
        elif load and arpe == 1:
            n_arr_a = s.arr
        else:
            n_arr_a = s.arr_a
        n_arr = wd if arr_w else s.arr

        # ---- repetition
        if restart:
            n_rcnt = s.rcr
        elif wrap:
            n_rcnt = s.rcr if s.rcnt == 0 else (s.rcnt - 1)
        else:
            n_rcnt = s.rcnt
        n_rcr = (wd & 0xFF) if (wr and idx == 8) else s.rcr

        # ---- SMC
        n_smc = (wd & 0x7FF) if (wr and idx == 10) else smc

        # ---- BRK
        brk_w = wr and idx == 11
        n_bcfg = brk & 0x7FFFF7
        if brk_w:
            if lock == 0:
                n_bcfg = wd & 0x7FFFF7
            elif (wd & 0x7FFFF7) != (brk & 0x7FFFF7):
                pef = True
        if brk_as:
            n_moe = 0
        elif brk_w and bif == 0:
            n_moe = (wd >> 3) & 1
        elif update and aoe == 1 and bif == 0 and s.rsc == 0:
            n_moe = 1
        else:
            n_moe = moe
        n_brk = n_bcfg | (n_moe << 3)
        if brk_as:
            n_rsc = rsd
        elif update and s.rsc != 0:
            n_rsc = s.rsc - 1
        else:
            n_rsc = s.rsc
        if update:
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

        # ---- WDG
        n_wdcfg = s.wdcfg
        if wr and idx == 21:
            if lock == 0:
                n_wdcfg = wd & 0x1FFF
            elif (wd & 0x1FFF) != s.wdcfg:
                pef = True

        # ---- remaining flags
        if update and (period_end or urs == 0):
            fset |= 1 << 8
        if trig_ev:
            fset |= 1 << 9
        if brk_as:
            fset |= 1 << 10
        if enc_err:
            fset |= 1 << 11
        if enc_step and enc_mode and edir != dirr:
            fset |= 1 << 12
        if wd_to:
            fset |= 1 << 13
        if pef:
            fset |= 1 << 14
        clr = fclr
        if wr and idx == 1:
            clr |= wd & 0x7FFF
        n_stat = ((stat & ~clr) & 0x7FFF) | fset

        if irqm == 0:
            n_irq = 1 if (stat & s.ien) != 0 else 0
        else:
            n_irq = 1 if (fset & s.ien) != 0 else 0

        # ---- input conditioning
        n_s1 = [(cap >> n) & 1 for n in range(4)]
        n_syn = list(s.s1)
        n_flt = list(flt)
        n_fcnt = list(s.fcnt)
        if samp:
            for n in range(4):
                icf = (ccm[n] >> 16) & 15
                if s.syn[n] == flt[n]:
                    n_fcnt[n] = 0
                elif s.fcnt[n] >= icf:
                    n_flt[n] = s.syn[n]
                    n_fcnt[n] = 0
                else:
                    n_fcnt[n] = s.fcnt[n] + 1
        n_tpc = ((s.tpc + 1) & 7) if trig_edge else s.tpc
        n_qap = flt[0]
        n_qbp = flt[1]

        # ---- commit
        for (n, i, val, et, wt) in ent_wr:
            s.ent[n][i] = val
            if et is not None:
                s.etag[n][i] = et
                s.wtag[n][i] = wt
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
        s.wdcfg = n_wdcfg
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
        s.fdc = (s.fdc + 1) & 7
        s.tprev = trgl
        s.tpc = n_tpc
        s.qap = n_qap
        s.qbp = n_qbp
        s.prev = x
        s.evc = n_evc
        s.wrl = n_wrl
        s.wp = n_wp
        s.rp = n_rp
        s.lvl = n_lvl
        s.prdata = n_prdata
        s.pwm = n_pwm
        s.irq = n_irq


# ----------------------------------------------------------------------------
# Stimulus helpers
# ----------------------------------------------------------------------------
def pick(rng, pairs):
    tot = 0.0
    for _, w in pairs:
        tot += w
    r = rng.random() * tot
    for v, w in pairs:
        r -= w
        if r < 0:
            return v
    return pairs[-1][0]


def jaddr(rng, a):
    if rng.random() < 0.25:
        a |= rng.getrandbits(2) | (rng.getrandbits(20) << 12)
    return a


class Pins:
    def setup(self, rng, k):
        self.rng = rng
        self.v = 0
        self.p = k['pinp']
        self.quad = k['quad']
        self.qper = k['qper']
        self.qcnt = 0
        self.qdir = 1
        self.qph = 0

    def step(self):
        rng = self.rng
        v = self.v
        for n in range(4):
            if self.quad and n < 2:
                continue
            if rng.random() < self.p[n]:
                v ^= 1 << n
        if self.quad:
            self.qcnt += 1
            if self.qcnt >= self.qper:
                self.qcnt = 0
                r = rng.random()
                if r < 0.06:
                    self.qdir = -self.qdir
                if r > 0.97:
                    self.qph = (self.qph + 2) & 3
                elif r <= 0.9:
                    self.qph = (self.qph + self.qdir) & 3
                v = (v & 0xC) | GRAY[self.qph]
        self.v = v
        return v


class Env:
    def setup(self, dut):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.pins = None
        self.ncyc = 0

    def check(self, what="cycle"):
        d = self.dut
        m = self.m
        rdy = int(d.PREADY.value)
        pr = int(d.PRDATA.value)
        pw = int(d.pwm_o.value)
        iq = int(d.IRQ.value)
        assert rdy == 1, "PREADY not 1 (%s, n=%d)" % (what, self.ncyc)
        assert pr == m.prdata, "PRDATA %s != expected %s (%s, n=%d)" % (hex(pr), hex(m.prdata), what, self.ncyc)
        assert pw == m.pwm, "pwm_o %s != expected %s (%s, n=%d)" % (hex(pw), hex(m.pwm), what, self.ncyc)
        assert iq == m.irq, "IRQ %d != expected %d (%s, n=%d)" % (iq, m.irq, what, self.ncyc)

    async def init(self):
        d = self.dut
        d.PRESETn.value = 0
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        cocotb.start_soon(Clock(d.PCLK, CLK_NS, "ns").start())
        await RisingEdge(d.PCLK)
        await RisingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        self.m.reset()
        self.check("initial reset")
        d.PRESETn.value = 1

    async def cycle(self, psel=0, pen=0, pwr=0, addr=0, data=0):
        d = self.dut
        cap = self.pins.step() if self.pins is not None else 0
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.cap_i.value = cap
        await RisingEdge(d.PCLK)
        self.m.step(psel, pen, pwr, addr, data, cap)
        await FallingEdge(d.PCLK)
        self.ncyc += 1
        self.check()

    async def write(self, addr, data, setup=True):
        if setup:
            await self.cycle(1, 0, 1, addr, data)
        await self.cycle(1, 1, 1, addr, data)

    async def read(self, addr, setup=True):
        if setup:
            await self.cycle(1, 0, 0, addr, 0)
        await self.cycle(1, 1, 0, addr, 0)

    async def reset(self, rng):
        """Asynchronous reset, asserted either in the low or in the high clock phase."""
        d = self.dut
        if rng.random() < 0.5:
            d.PRESETn.value = 0
            self.m.reset()
            await Timer(1, "ns")
            self.check("async reset (low phase)")
        else:
            cap = self.pins.step() if self.pins is not None else 0
            d.PSEL.value = 0
            d.PENABLE.value = 0
            d.PWRITE.value = 0
            d.PADDR.value = 0x14
            d.PWDATA.value = 0
            d.cap_i.value = cap
            await RisingEdge(d.PCLK)
            self.m.step(0, 0, 0, 0x14, 0, cap)
            await Timer(2, "ns")
            d.PRESETn.value = 0
            self.m.reset()
            await Timer(1, "ns")
            self.check("async reset (high phase)")
            await FallingEdge(d.PCLK)
            self.check("reset hold")
        for _ in range(rng.randint(1, 2)):
            d.PSEL.value = 1
            d.PENABLE.value = 1
            d.PWRITE.value = 1
            d.PADDR.value = 4 * rng.randint(0, 21)
            d.PWDATA.value = rng.getrandbits(32)
            d.cap_i.value = rng.getrandbits(4)
            await RisingEdge(d.PCLK)
            await FallingEdge(d.PCLK)
            self.check("write during reset")
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PRESETn.value = 1


# ----------------------------------------------------------------------------
# Constrained-random register value generators
# ----------------------------------------------------------------------------
def make_knobs(rng, mode):
    lng = mode == 'long'
    k = {}
    k['long'] = lng
    if lng:
        k['arr'] = pick(rng, [(1, 2), (2, 2), (3, 2), (5, 1)])
    else:
        k['arr'] = pick(rng, [(0, 1), (1, 2), (2, 3), (3, 3), (4, 3), (6, 3), (9, 3), (15, 2),
                              (30, 1), (M32, 1), (rng.getrandbits(32), 1)])
    k['opm'] = 0.12
    k['cms'] = 0.4
    k['fdiv'] = 0.8 if lng else 0.25
    k['ccs'] = {'cap': 0.7, 'mix': 0.35, 'enc': 0.2, 'long': 0.3}.get(mode, 0.15)
    if mode == 'enc':
        sms = pick(rng, [(6, 5), (7, 4), (0, 1)])
    elif mode == 'slave':
        sms = rng.randint(1, 5)
    elif mode in ('mix', 'long'):
        sms = pick(rng, [(0, 4), (1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1), (7, 1)])
    else:
        sms = pick(rng, [(0, 8), (1, 1), (2, 1), (4, 1), (5, 1)])
    k['sms'] = sms
    isb = mode == 'brk'
    k['lock'] = 0.5 if isb else 0.2
    k['bke'] = 0.8 if isb else 0.3
    k['wde'] = 0.6 if isb else 0.3
    k['bg'] = 2.0 if isb else 0.7
    k['ug'] = 1.5
    if lng:
        k['p_idle'] = 0.95
        k['p_read'] = 0.02
        pp = [(0.0, 1), (0.002, 3), (0.006, 3), (0.02, 1)]
        k['pinp'] = [pick(rng, pp) for _ in range(4)]
        k['qper'] = rng.choice([40, 150, 300])
    else:
        k['p_idle'] = 0.55
        k['p_read'] = 0.15 if mode == 'cap' else 0.12
        pp = [(0.0, 1), (0.01, 2), (0.04, 3), (0.12, 3), (0.3, 2), (0.5, 1)]
        k['pinp'] = [pick(rng, pp) for _ in range(4)]
        if isb:
            k['pinp'][3] = pick(rng, [(0.0, 1), (0.005, 2), (0.02, 2), (0.1, 1)])
        k['qper'] = rng.choice([1, 2, 3, 5, 9, 20])
    k['quad'] = rng.random() < (0.9 if mode == 'enc' else 0.15)
    return k


def g_ctrl(rng, k):
    v = 1 if rng.random() < 0.9 else 0
    if rng.random() < k['opm']:
        v |= 2
    if rng.random() < 0.3:
        v |= 4
    if rng.random() < k['cms']:
        v |= rng.randint(1, 3) << 3
    if rng.random() < 0.5:
        v |= 1 << 5
    if rng.random() < 0.08:
        v |= 1 << 6
    if rng.random() < 0.3:
        v |= 1 << 7
    if rng.random() < k['fdiv']:
        v |= rng.randint(1, 3) << 8
    if rng.random() < 0.3:
        v |= 1 << 10
    if rng.random() < 0.25:
        v |= 1 << 11
    if rng.random() < 0.5:
        v |= 1 << 12
    if rng.random() < 0.3:
        v |= 1 << 13
    if rng.random() < 0.3:
        v |= 1 << 14
    if rng.random() < 0.2:
        v |= rng.getrandbits(17) << 15
    return v


def g_ccmr(rng, k):
    v = 1 if rng.random() < 0.85 else 0
    if rng.random() < k['ccs']:
        v |= 2
    if rng.random() < 0.3:
        v |= 4
    if rng.random() < 0.4:
        v |= 8
    v |= pick(rng, [(0, 1), (1, 2), (2, 2), (3, 3), (4, 1), (5, 1), (6, 4), (7, 3)]) << 4
    if rng.random() < 0.2:
        v |= 0x80
    if rng.random() < 0.35:
        v |= rng.randint(1, 3) << 8
    if rng.random() < 0.4:
        v |= rng.randint(1, 3) << 10
    v |= pick(rng, [(0, 1), (1, 3), (2, 3), (3, 3)]) << 12
    if rng.random() < 0.35:
        v |= rng.randint(1, 3) << 14
    if k['long']:
        v |= pick(rng, [(0, 2), (3, 1), (9, 1), (14, 1), (15, 2)]) << 16
    else:
        v |= pick(rng, [(0, 6), (1, 2), (2, 2), (3, 1), (6, 1)]) << 16
    if rng.random() < 0.4:
        v |= 1 << 20
    if rng.random() < 0.2:
        v |= 1 << 21
    if rng.random() < 0.12:
        v |= 1 << 22
    if rng.random() < 0.15:
        v |= rng.getrandbits(9) << 23
    return v


def g_brk(rng, k):
    v = 0
    if rng.random() < k['bke']:
        v |= 1
    if rng.random() < 0.5:
        v |= 2
    if rng.random() < 0.5:
        v |= 4
    if rng.random() < 0.85:
        v |= 8
    v |= rng.getrandbits(4) << 4
    if rng.random() < k['lock']:
        v |= rng.randint(1, 3) << 8
    v |= pick(rng, [(0, 4), (1, 2), (2, 2), (3, 1), (5, 1), (15, 1)]) << 10
    v |= pick(rng, [(0, 4), (1, 1), (3, 1), (8, 1), (15, 1)]) << 14
    v |= pick(rng, [(0, 3), (1, 1), (2, 1), (3, 1)]) << 18
    if rng.random() < 0.3:
        v |= 1 << 20
    if rng.random() < 0.3:
        v |= 1 << 21
    if rng.random() < 0.3:
        v |= 1 << 22
    if rng.random() < 0.15:
        v |= rng.getrandbits(9) << 23
    return v


def g_smc(rng, k):
    v = k['sms'] if rng.random() < 0.85 else rng.randint(0, 7)
    if rng.random() < 0.25:
        v |= 8
    v |= rng.randint(0, 3) << 4
    if rng.random() < 0.4:
        v |= rng.randint(1, 3) << 6
    if rng.random() < 0.3:
        v |= 1 << 8
    v |= rng.randint(0, 3) << 9
    if rng.random() < 0.15:
        v |= rng.getrandbits(21) << 11
    return v


def g_wdg(rng, k):
    v = 1 if rng.random() < k['wde'] else 0
    v |= rng.randint(0, 3) << 1
    if k['long']:
        v |= pick(rng, [(0x200, 1), (0x3FF, 1), (600, 1), (0x155, 1), (50, 1)]) << 3
    else:
        v |= pick(rng, [(0, 1), (1, 1), (3, 1), (7, 1), (20, 1), (100, 1)]) << 3
    if rng.random() < 0.3:
        v |= rng.getrandbits(19) << 13
    return v


def g_psc(rng, k):
    if k['long']:
        return pick(rng, [(0, 2), (0x100, 1), (0x101, 1), (300, 1), (0x200, 1), (7, 1)])
    v = pick(rng, [(0, 5), (1, 2), (2, 1), (3, 1)])
    if rng.random() < 0.1:
        v |= rng.getrandbits(16) << 16
    return v


def g_rcr(rng, k):
    if k['long']:
        return pick(rng, [(0, 2), (1, 1), (3, 1), (0x40, 1), (0x80, 1), (0xFF, 1)])
    v = pick(rng, [(0, 4), (1, 2), (2, 1), (3, 1)])
    if rng.random() < 0.1:
        v |= rng.getrandbits(24) << 8
    return v


def g_arr(rng, k):
    a = k['arr']
    return pick(rng, [(a, 6), ((a + 1) & M32, 1), ((a - 1) & M32, 1), (rng.randint(0, 12), 1)])


def g_ccr(rng, k):
    a = k['arr']
    return pick(rng, [(0, 2), (1, 2), (a, 2), ((a - 1) & M32, 2), (a // 2, 2),
                      ((a + 1) & M32, 1), (rng.randint(0, min(a, 40) + 1), 4)])


def g_cnt(rng, k):
    a = k['arr']
    return pick(rng, [(0, 2), (1, 1), (a, 2), ((a - 1) & M32, 3), ((a - 2) & M32, 2),
                      ((a + 1) & M32, 2), (rng.randint(0, 40), 2), (M32, 1), (M32 - 1, 1),
                      (0x7FFFFFFF, 1), (0x80000000, 1), (rng.getrandbits(32), 1)])


def g_ien(rng, k):
    v = pick(rng, [(0x7FFF, 3), (0, 1), (rng.getrandbits(15), 5), (1 << rng.randrange(15), 2)])
    if rng.random() < 0.15:
        v |= rng.getrandbits(17) << 15
    return v


def g_evt(rng, k):
    bits = [(0, 2), (1, 2), (2, 2), (3, 2), (8, k['ug']), (9, 3), (10, k['bg']),
            (12, 2), (13, 2), (14, 2), (15, 2), (5, 0.3), (11, 0.3), (20, 0.3)]
    v = 1 << pick(rng, bits)
    r = rng.random()
    if r < 0.35:
        v |= 1 << pick(rng, bits)
    elif r < 0.40:
        v = rng.getrandbits(32)
    return v


def g_statclr(rng):
    v = pick(rng, [(0x7FFF, 4), (rng.getrandbits(15), 3), (1 << rng.randrange(15), 3), (M32, 1)])
    return v


def gen_reg(rng, k, a):
    if a == 0x00:
        return g_ctrl(rng, k)
    if a == 0x04:
        return g_statclr(rng)
    if a == 0x08:
        return g_ien(rng, k)
    if a == 0x10:
        return g_evt(rng, k)
    if a == 0x14:
        return g_cnt(rng, k)
    if a == 0x18:
        return g_psc(rng, k)
    if a == 0x1C:
        return g_arr(rng, k)
    if a == 0x20:
        return g_rcr(rng, k)
    if a == 0x28:
        return g_smc(rng, k)
    if a == 0x2C:
        return g_brk(rng, k)
    if 0x30 <= a <= 0x3C:
        return g_ccmr(rng, k)
    if 0x40 <= a <= 0x4C:
        return g_ccr(rng, k)
    if a == 0x54:
        return g_wdg(rng, k)
    return rng.getrandbits(32)


OBS = [(0x14, 8), (0x04, 6), (0x00, 3), (0x24, 3), (0x50, 3), (0x54, 3), (0x2C, 3),
       (0x40, 2), (0x44, 2), (0x48, 2), (0x4C, 2), (0x0C, 2),
       (0x30, 1), (0x34, 1), (0x38, 1), (0x3C, 1),
       (0x18, 1), (0x1C, 1), (0x20, 1), (0x28, 1), (0x08, 1), (0x10, 1)]

WR = [(0x10, 6), (0x04, 5), ('ccr', 4), (0x14, 2), (0x1C, 2), (0x18, 1), (0x20, 1),
      (0x00, 3), ('ccmr', 2), (0x2C, 3), (0x28, 1), (0x54, 1), (0x08, 1), ('unm', 1)]

CFG_ORDER = [0x28, 0x18, 0x1C, 0x20, 0x30, 0x34, 0x38, 0x3C,
             0x40, 0x44, 0x48, 0x4C, 0x54, 0x2C, 0x08]


def obs_addr(rng):
    if rng.random() < 0.03:
        return 4 * rng.randint(22, 1023)
    return jaddr(rng, pick(rng, OBS))


async def run_op(env, rng, k, cfg):
    r = rng.random()
    if r < k['p_idle']:
        a = obs_addr(rng)
        r2 = rng.random()
        if r2 < 0.85:
            await env.cycle(0, 0, 0, a, 0)
        elif r2 < 0.90:
            await env.cycle(1, 0, 1, a, rng.getrandbits(32))
        elif r2 < 0.95:
            await env.cycle(0, 1, 1, a, rng.getrandbits(32))
        else:
            await env.cycle(0, 1, 0, a, 0)
        return
    if r < k['p_idle'] + k['p_read']:
        if rng.random() < 0.45:
            a = jaddr(rng, 0x40 + 4 * rng.randrange(4))
        else:
            a = obs_addr(rng)
        await env.read(a, rng.random() < 0.5)
        return
    a = pick(rng, WR)
    if a == 'ccr':
        a = 0x40 + 4 * rng.randrange(4)
    elif a == 'ccmr':
        a = 0x30 + 4 * rng.randrange(4)
    elif a == 'unm':
        await env.write(4 * rng.randint(22, 1023), rng.getrandbits(32), True)
        return
    if a in (0x00, 0x2C, 0x28) or 0x30 <= a <= 0x3C:
        r3 = rng.random()
        if r3 < 0.5:
            v = cfg[a] ^ (1 << rng.randrange(15 if a == 0 else 23))
        elif r3 < 0.7:
            v = cfg[a]
        else:
            v = gen_reg(rng, k, a)
        if a == 0x2C and rng.random() < 0.6:
            v |= 8
        if a == 0x00 and rng.random() < 0.8:
            v |= 1
        cfg[a] = v
    else:
        v = gen_reg(rng, k, a)
    await env.write(jaddr(rng, a), v, rng.random() < 0.5)


async def episode(env, rng, mode, ncyc):
    k = make_knobs(rng, mode)
    pins = Pins()
    pins.setup(rng, k)
    env.pins = pins
    await env.reset(rng)
    cfg = {}
    order = list(CFG_ORDER)
    sh = rng.random() < 0.4
    if sh:
        order.append(0x00)
        rng.shuffle(order)
    for a in order:
        v = gen_reg(rng, k, a)
        cfg[a] = v
        await env.write(jaddr(rng, a), v, rng.random() < 0.5)
    if rng.random() < 0.5:
        await env.write(0x10, 0x100, True)
    if not sh:
        v = g_ctrl(rng, k)
        cfg[0x00] = v
        await env.write(0x00, v, True)
    for _ in range(ncyc):
        await run_op(env, rng, k, cfg)


async def run_mode(dut, seed, mode, neps, lens):
    rng = random.Random(seed)
    env = Env()
    env.setup(dut)
    await env.init()
    for _ in range(neps):
        await episode(env, rng, mode, rng.choice(lens))


# ----------------------------------------------------------------------------
# Tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_regs(dut):
    """Register storage, read-back masks, address decoding, unmapped offsets."""
    rng = random.Random(1001)
    env = Env()
    env.setup(dut)
    await env.init()
    # reset values of every mapped register
    for i in range(24):
        await env.cycle(0, 0, 0, 4 * i, 0)
    mapped = [4 * i for i in range(22)]
    pats = [0x55555555 & 0xFFFFFCFF, 0xAAAAAAAA & 0xFFFFFCFF,
            rng.getrandbits(32) & 0xFFFFFCFF, M32, 0, rng.getrandbits(32),
            0x55555555, 0xAAAAAAAA]
    for pat in pats:
        await env.reset(rng)
        for a in mapped:
            await env.write(a, pat, True)
            await env.cycle(0, 0, 0, a, 0)
            await env.cycle(0, 0, 0, a, 0)
        for a in mapped:
            await env.cycle(0, 0, 0, a, 0)
        for a in mapped:
            await env.read(a, True)
    # reverse order writes
    await env.reset(rng)
    for a in reversed(mapped):
        await env.write(a, rng.getrandbits(32) & 0xFFFFFCFF, False)
    for a in mapped:
        await env.cycle(0, 0, 0, a, 0)
    # unmapped offsets: writes do nothing, read 0
    await env.reset(rng)
    for a in mapped:
        if a not in (0x00, 0x2C):
            await env.write(a, rng.getrandbits(32), True)
    unm = list(range(22, 64)) + [64, 65, 69, 76, 80, 85, 128, 133, 256, 261, 512, 517, 533, 1000, 1023]
    for i in unm:
        await env.write(4 * i, M32, True)
        await env.cycle(0, 0, 0, 4 * i, 0)
    for a in mapped:
        await env.cycle(0, 0, 0, a, 0)
    for i in unm:
        await env.write(4 * i, 0, False)
    for a in mapped:
        await env.cycle(0, 0, 0, a, 0)
    # full address sweep (aliases through ignored bits included)
    for i in range(1024):
        await env.cycle(0, 0, 0, 4 * i, 0)
    for a in mapped:
        await env.cycle(0, 0, 0, a | 3 | (rng.getrandbits(20) << 12), 0)
        await env.read(a | rng.getrandbits(2) | (rng.getrandbits(20) << 12), True)


@cocotb.test()
async def test_pwm(dut):
    await run_mode(dut, 11, 'pwm', 22, [150, 300, 600])


@cocotb.test()
async def test_capture(dut):
    await run_mode(dut, 22, 'cap', 22, [150, 300, 600])


@cocotb.test()
async def test_encoder(dut):
    await run_mode(dut, 33, 'enc', 22, [150, 300, 600])


@cocotb.test()
async def test_slave(dut):
    await run_mode(dut, 44, 'slave', 22, [150, 300, 600])


@cocotb.test()
async def test_break(dut):
    await run_mode(dut, 55, 'brk', 22, [150, 300, 600])


@cocotb.test()
async def test_mixed(dut):
    await run_mode(dut, 66, 'mix', 30, [150, 300, 600])


@cocotb.test()
async def test_long(dut):
    await run_mode(dut, 77, 'long', 5, [3000, 4000])


@cocotb.test()
async def test_chaos(dut):
    """Unstructured bus activity on every cycle."""
    rng = random.Random(777)
    env = Env()
    env.setup(dut)
    await env.init()
    for _ in range(16):
        k = make_knobs(rng, 'mix')
        pins = Pins()
        pins.setup(rng, k)
        env.pins = pins
        await env.reset(rng)
        for _ in range(350):
            r = rng.random()
            if r < 0.93:
                i = rng.randint(0, 21)
            else:
                i = rng.randint(22, 1023)
            a = jaddr(rng, 4 * i)
            ds = rng.random()
            if ds < 0.4:
                dv = rng.getrandbits(32)
            elif ds < 0.7:
                dv = rng.getrandbits(32) & rng.getrandbits(32)
            elif ds < 0.8:
                dv = M32
            elif ds < 0.9:
                dv = 0
            else:
                dv = rng.getrandbits(8)
            await env.cycle(1 if rng.random() < 0.8 else 0,
                            1 if rng.random() < 0.8 else 0,
                            1 if rng.random() < 0.6 else 0, a, dv)
