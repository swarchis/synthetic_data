import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF

CTRL, STAT, IEN, MIS, EVT, CNT, PSC, ARR, RCR, MON, SMC, BRK = (
    0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28, 0x2C)
CCMR = [0x30, 0x34, 0x38, 0x3C]
CCR = [0x40, 0x44, 0x48, 0x4C]
CAPS = 0x50
WDG = 0x54


# ----------------------------------------------------------------------------
# Reference model (cycle accurate, written from the specification)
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
        s.wdg = 0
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
        s.ent = [[0, 0, 0, 0] for i in range(4)]
        s.etag = [[0, 0, 0, 0] for i in range(4)]
        s.wtag = [[0, 0, 0, 0] for i in range(4)]
        s.wp = [0, 0, 0, 0]
        s.rp = [0, 0, 0, 0]
        s.lvl = [0, 0, 0, 0]
        s.prdata = 0
        s.pwm = 0
        s.irq = 0

    def step(self, psel, penable, pwrite, paddr, pwdata, cap):
        s = self
        idx = (paddr >> 2) & 0x3FF
        acc = (psel == 1 and penable == 1)
        wr = acc and pwrite == 1
        rd = acc and pwrite == 0

        ctrl = s.ctrl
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
        uifr = (ctrl >> 14) & 1

        smc = s.smc
        sms = smc & 7
        tinv = (smc >> 3) & 1
        tsel = (smc >> 4) & 3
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

        ccm = s.ccmr
        flt = s.flt
        stat = s.stat
        bif = (stat >> 10) & 1
        mref = [s.ref[n] & (1 - s.ocl[n]) for n in range(4)]
        trgl = flt[tsel] ^ tinv

        # ---------------- read value ----------------
        if idx == 0:
            rv = ctrl
        elif idx == 1:
            rv = stat
        elif idx == 2:
            rv = s.ien
        elif idx == 3:
            rv = stat & s.ien
        elif idx == 5:
            if uifr:
                rv = (s.cnt & 0x7FFFFFFF) | (((stat >> 8) & 1) << 31)
            else:
                rv = s.cnt
        elif idx == 6:
            rv = s.psc
        elif idx == 7:
            rv = s.arr
        elif idx == 8:
            rv = s.rcr
        elif idx == 9:
            rv = 0
            for n in range(4):
                rv |= flt[n] << n
                rv |= mref[n] << (4 + n)
            rv |= trgl << 8
        elif idx == 10:
            rv = smc
        elif idx == 11:
            rv = brk
        elif 12 <= idx <= 15:
            rv = ccm[idx - 12]
        elif 16 <= idx <= 19:
            n = idx - 16
            if (ccm[n] >> 1) & 1:
                rv = s.ent[n][s.rp[n]]
            else:
                rv = s.ent[n][0]
        elif idx == 20:
            rv = 0
            for n in range(4):
                b = s.lvl[n] | (s.etag[n][s.rp[n]] << 4) | (s.wtag[n][s.rp[n]] << 5)
                rv |= b << (8 * n)
        elif idx == 21:
            rv = s.wdg | (s.wdc << 16)
        else:
            rv = 0

        evt = pwdata if (wr and idx == 4) else 0
        setm = 0

        # ---------------- sample tick ----------------
        stick = (s.fdc & ((1 << fdiv) - 1)) == 0

        # ---------------- trigger ----------------
        trig_edge = (trgl == 1 and s.tprev == 0) or (tbe == 1 and trgl == 0 and s.tprev == 1)
        tmask = (1 << tps) - 1
        trig_ev = (trig_edge and (s.tpc & tmask) == tmask) or ((evt >> 9) & 1) == 1

        # ---------------- quadrature ----------------
        f0 = flt[0]
        f1 = flt[1]
        a_ch = f0 != s.qap
        b_ch = f1 != s.qbp
        qstep = a_ch != b_ch
        qerr = a_ch and b_ch
        qdir = 1 if ((a_ch and f0 == f1) or (b_ch and f0 != f1)) else 0
        if encm == 0:
            enc_step = qstep
            edir = qdir
        elif encm == 1:
            enc_step = qstep and a_ch
            edir = qdir
        elif encm == 2:
            enc_step = qstep and b_ch
            edir = qdir
        else:
            enc_step = (f0 == 1 and s.qap == 0)
            edir = f1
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

        tick = cen == 1 and clk_ev and s.pcnt == s.psc_a
        D = edir if enc_mode else dirb
        ovf = tick and D == 0 and s.cnt == s.arr_a
        unf = tick and D == 1 and s.cnt == 0
        wrap = ovf or unf
        Mv = (1 - D) if (wrap and cms != 0) else D
        period_end = wrap and s.rcnt == 0

        # ---------------- capture events ----------------
        xs = [0, 0, 0, 0]
        cap_ev = [False, False, False, False]
        sel_edge = [False, False, False, False]
        cap_restart = False
        for n in range(4):
            m = n ^ 1
            c = ccm[n]
            ics = (c >> 10) & 3
            if ics == 0:
                xn = flt[n]
            elif ics == 1:
                xn = flt[m]
            elif ics == 2:
                xn = trgl
            else:
                xn = mref[m]
            xs[n] = xn
            e = (xn == 1 and s.prev[n] == 0 and ((c >> 12) & 1) == 1) or \
                (xn == 0 and s.prev[n] == 1 and ((c >> 13) & 1) == 1)
            sel_edge[n] = e
            armed = (c & 3) == 3
            pm = (1 << ((c >> 14) & 3)) - 1
            pin = armed and e and (s.evc[n] & pm) == pm
            sw = ((evt >> n) & 1) == 1 and ((c >> 1) & 1) == 1
            cap_ev[n] = pin or sw
            if cap_ev[n] and ((c >> 22) & 1) == 1:
                cap_restart = True
        any_cap = cap_ev[0] or cap_ev[1] or cap_ev[2] or cap_ev[3]

        sw_upd = ((evt >> 8) & 1) == 1
        restart = sw_upd or cap_restart or (trig_ev and sms in (1, 4, 7))
        update = (period_end or restart) and udis == 0
        load = update and (ldm == 0 or ldok == 1)

        # ---------------- watchdog ----------------
        if wds == 0:
            act = trig_edge
        elif wds == 1:
            act = qstep
        elif wds == 2:
            act = any_cap
        else:
            act = tick
        wdto = stick and wde == 1 and (not act) and s.wdc == wdv
        if wde == 0 or act:
            n_wdc = 0
        elif stick:
            n_wdc = 0 if s.wdc == wdv else ((s.wdc + 1) & 0x3FF)
        else:
            n_wdc = s.wdc

        # ---------------- break ----------------
        brk_a = (bke == 1 and flt[3] != bkp and s.blc == 0) or ((evt >> 10) & 1) == 1 or \
                (bkq == 1 and enc_err) or (bkw == 1 and wdto)

        if update:
            n_blc = bkb
        elif s.blc != 0:
            n_blc = s.blc - 1
        else:
            n_blc = 0

        w_brk = wr and idx == 11
        n_brk = brk
        if w_brk:
            if lock == 0:
                n_brk = (pwdata & 0x7FFFF7) | (brk & 8)
            elif (pwdata & 0x7FFFF7) != (brk & 0x7FFFF7):
                setm |= 1 << 14
        if brk_a:
            n_moe = 0
        elif w_brk and bif == 0:
            n_moe = (pwdata >> 3) & 1
        elif update and aoe == 1 and bif == 0 and s.rsc == 0:
            n_moe = 1
        else:
            n_moe = moe
        n_brk = (n_brk & 0x7FFFF7) | (n_moe << 3)

        if brk_a:
            n_rsc = rsd
        elif update and s.rsc != 0:
            n_rsc = s.rsc - 1
        else:
            n_rsc = s.rsc

        # ---------------- watchdog register write ----------------
        n_wdg = s.wdg
        if wr and idx == 21:
            if lock == 0:
                n_wdg = pwdata & 0x1FFF
            elif (pwdata & 0x1FFF) != s.wdg:
                setm |= 1 << 14

        # ---------------- time base ----------------
        w_ctrl = wr and idx == 0
        if w_ctrl:
            base = pwdata & 0x7FFB
        else:
            base = ctrl & 0x7FFB
            if brk_a and bkh == 1:
                base &= 0x7FFA
            elif trig_ev and sms in (3, 4):
                base |= 1
            elif update and opm == 1:
                base &= 0x7FFA
            if update:
                base &= 0x6FFF
        if w_ctrl and cms == 0 and not enc_mode:
            n_dir = (pwdata >> 2) & 1
        elif enc_step and enc_mode:
            n_dir = edir
        elif restart and cms != 0:
            n_dir = 0
        elif wrap and cms != 0:
            n_dir = 1 - dirb
        else:
            n_dir = dirb
        n_ctrl = base | (n_dir << 2)

        if restart:
            n_pcnt = 0
        elif clk_ev and cen == 1:
            n_pcnt = 0 if s.pcnt == s.psc_a else ((s.pcnt + 1) & 0xFFFF)
        else:
            n_pcnt = s.pcnt
        n_psc_a = s.psc if load else s.psc_a
        n_psc = (pwdata & 0xFFFF) if (wr and idx == 6) else s.psc

        w_arr = wr and idx == 7
        if w_arr and arpe == 0:
            n_arr_a = pwdata
        elif load and arpe == 1:
            n_arr_a = s.arr
        else:
            n_arr_a = s.arr_a
        n_arr = pwdata if w_arr else s.arr
        rld = s.arr if (load and arpe == 1) else s.arr_a

        if restart:
            n_rcnt = s.rcr
        elif wrap:
            n_rcnt = s.rcr if s.rcnt == 0 else s.rcnt - 1
        else:
            n_rcnt = s.rcnt
        n_rcr = (pwdata & 0xFF) if (wr and idx == 8) else s.rcr

        if wr and idx == 5:
            n_cnt = pwdata
        elif restart:
            n_cnt = 0 if (cms != 0 or dirb == 0) else rld
        elif tick:
            if D == 0:
                if s.cnt == s.arr_a:
                    n_cnt = 0 if cms == 0 else ((s.cnt - 1) & M32)
                else:
                    n_cnt = (s.cnt + 1) & M32
            else:
                if s.cnt == 0:
                    n_cnt = rld if cms == 0 else 1
                else:
                    n_cnt = (s.cnt - 1) & M32
        else:
            n_cnt = s.cnt

        n_smc = (pwdata & 0x7FF) if (wr and idx == 10) else smc
        n_ien = (pwdata & 0x7FFF) if (wr and idx == 2) else s.ien

        # ---------------- channels ----------------
        n_ccmr = list(ccm)
        n_ccr_a = list(s.ccr_a)
        n_ocm_a = list(s.ocm_a)
        n_pol_a = list(s.pol_a)
        n_ref = list(s.ref)
        n_ocl = list(s.ocl)
        n_dtc = list(s.dtc)
        n_evc = list(s.evc)
        n_wrl = list(s.wrl)
        n_wp = list(s.wp)
        n_rp = list(s.rp)
        n_lvl = list(s.lvl)
        n_pwm = 0
        clr = (pwdata & 0x7FFF) if (wr and idx == 1) else 0
        ent_wr = []

        for n in range(4):
            m = n ^ 1
            c = ccm[n]
            cce = c & 1
            ccs = (c >> 1) & 1
            ccpe = (c >> 3) & 1
            w_ccmr = wr and idx == 12 + n
            w_ccr = wr and idx == 16 + n
            r_ccr = rd and idx == 16 + n

            # compare
            if ((c >> 7) & 1) == 1 and Mv == 1:
                cv = s.ccr_a[m]
            else:
                cv = s.ccr_a[n]
            cmatch = tick and ccs == 0 and s.cnt == cv
            if cmatch and (cms == 0 or cms == 3 or (cms == 1 and Mv == 1) or (cms == 2 and Mv == 0)):
                setm |= 1 << n
            forced = ((evt >> (12 + n)) & 1) == 1 and ccs == 0
            ref_ev = cmatch or forced
            if ((evt >> n) & 1) == 1:
                setm |= 1 << n
            if cap_ev[n]:
                setm |= 1 << n

            # output reference
            r0 = s.ref[n]
            if ccs == 0:
                oa = s.ocm_a[n]
                if oa == 1:
                    if ref_ev:
                        r0 = 1
                elif oa == 2:
                    if ref_ev:
                        r0 = 0
                elif oa == 3:
                    if ref_ev:
                        r0 = 1 - r0
                elif oa == 4:
                    r0 = 0
                elif oa == 5:
                    r0 = 1
                elif oa >= 6:
                    pv = None
                    if restart:
                        pv = 1 if (cms != 0 or dirb == 0) else 0
                    elif wrap and cms == 0:
                        pv = 1 - D
                    elif ref_ev:
                        pv = Mv
                    if pv is not None:
                        r0 = pv if oa == 6 else 1 - pv
            n_ref[n] = r0

            # output clear latch
            if ((c >> 21) & 1) == 0:
                n_ocl[n] = 0
            elif trgl == 1:
                n_ocl[n] = 1
            elif update:
                n_ocl[n] = 0

            # output pin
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
            elif s.dtc[n] < dtg:
                n_dtc[n] = s.dtc[n] + 1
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

            # active compare value
            if w_ccr and ccs == 0 and ccpe == 0:
                n_ccr_a[n] = pwdata
            elif load and ccs == 0 and ccpe == 1:
                n_ccr_a[n] = s.ent[n][0]
            if w_ccr and ccs == 0:
                ent_wr.append((n, 0, pwdata, None, None))
            if w_ccr and ccs == 1:
                setm |= 1 << 14

            # output control
            if w_ccmr and ocpe == 0 and lock != 3:
                n_ocm_a[n] = (pwdata >> 4) & 7
            elif load and ocpe == 1:
                n_ocm_a[n] = (c >> 4) & 7
            if w_ccmr and ocpe == 0 and lock < 2:
                n_pol_a[n] = (pwdata >> 2) & 1
            elif load and ocpe == 1:
                n_pol_a[n] = (c >> 2) & 1

            # CCMR write
            if w_ccmr:
                if lock == 3:
                    pmask = 0x3FC
                elif lock == 2:
                    pmask = 0x004
                else:
                    pmask = 0
                new = pwdata & 0x7FFFFF
                if (new & pmask) != (c & pmask):
                    setm |= 1 << 14
                n_ccmr[n] = (new & (0x7FFFFF ^ pmask)) | (c & pmask)

            # capture edge counter
            if (c & 3) != 3:
                n_evc[n] = 0
            elif sel_edge[n]:
                n_evc[n] = (s.evc[n] + 1) & 7

            # wrap latch
            if wrap:
                n_wrl[n] = 1
            elif cap_ev[n]:
                n_wrl[n] = 0

            # FIFO
            lvl = s.lvl[n]
            ovw = (c >> 20) & 1
            pop = r_ccr and ccs == 1 and lvl != 0
            if r_ccr and ccs == 1 and lvl <= 1:
                clr |= 1 << n
            stored = cap_ev[n] and (lvl < 4 or ovw == 1)
            lost = cap_ev[n] and lvl == 4 and ovw == 0
            drop = cap_ev[n] and lvl == 4 and ovw == 1 and not pop
            if lost or drop:
                setm |= 1 << (4 + n)
            if stored:
                ent_wr.append((n, s.wp[n], s.cnt, xs[n], s.wrl[n]))
            if ccs == 0:
                n_wp[n] = 0
                n_rp[n] = 0
                n_lvl[n] = 0
            else:
                if stored:
                    n_wp[n] = (s.wp[n] + 1) & 3
                if pop or drop:
                    n_rp[n] = (s.rp[n] + 1) & 3
                if stored and lvl < 4 and not pop:
                    n_lvl[n] = lvl + 1
                elif pop and not stored:
                    n_lvl[n] = lvl - 1

        # ---------------- flags ----------------
        if update and (period_end or urs == 0):
            setm |= 1 << 8
        if trig_ev:
            setm |= 1 << 9
        if brk_a:
            setm |= 1 << 10
        if enc_err:
            setm |= 1 << 11
        if enc_step and enc_mode and edir != dirb:
            setm |= 1 << 12
        if wdto:
            setm |= 1 << 13
        n_stat = ((stat & (0x7FFF ^ (clr & 0x7FFF))) | setm) & 0x7FFF
        if irqm == 0:
            n_irq = 1 if (stat & s.ien) != 0 else 0
        else:
            n_irq = 1 if (setm & s.ien) != 0 else 0

        # ---------------- input conditioning ----------------
        n_flt = list(flt)
        n_fcnt = list(s.fcnt)
        if stick:
            for n in range(4):
                icf = (ccm[n] >> 16) & 15
                if s.syn[n] == flt[n]:
                    n_fcnt[n] = 0
                elif s.fcnt[n] >= icf:
                    n_flt[n] = s.syn[n]
                    n_fcnt[n] = 0
                else:
                    n_fcnt[n] = s.fcnt[n] + 1
        n_syn = list(s.s1)
        n_s1 = [(cap >> n) & 1 for n in range(4)]

        if moe == 1:
            n_ofc = 0
        elif s.ofc < dtg:
            n_ofc = s.ofc + 1
        else:
            n_ofc = s.ofc

        # ---------------- commit ----------------
        for (n, i, v, et, wt) in ent_wr:
            s.ent[n][i] = v
            if et is not None:
                s.etag[n][i] = et
                s.wtag[n][i] = wt
        s.prev = xs
        s.tprev = trgl
        if trig_edge:
            s.tpc = (s.tpc + 1) & 7
        s.qap = f0
        s.qbp = f1
        s.fdc = (s.fdc + 1) & 7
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
        s.evc = n_evc
        s.wrl = n_wrl
        s.wp = n_wp
        s.rp = n_rp
        s.lvl = n_lvl
        s.prdata = rv
        s.pwm = n_pwm
        s.irq = n_irq


# ----------------------------------------------------------------------------
# Environment
# ----------------------------------------------------------------------------
OBS = [0x04, 0x14, 0x24, 0x50, 0x00, 0x54, 0x2C, 0x40, 0x44, 0x48, 0x4C, 0x04, 0x14,
       0x0C, 0x24, 0x30, 0x34, 0x38, 0x3C, 0x1C, 0x18, 0x20, 0x28, 0x08, 0x50, 0x10, 0x58]


class Env:
    def setup(self, dut):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.cap = 0
        self.k = 0
        self.n = 0
        self.la = 0

    def check(self):
        d = self.dut
        m = self.m
        rdy = int(d.PREADY.value)
        pr = int(d.PRDATA.value)
        pw = int(d.pwm_o.value)
        iq = int(d.IRQ.value)
        assert rdy == 1, "cycle %d: PREADY not 1" % self.n
        assert pr == m.prdata, "cycle %d: PRDATA %08x expected %08x (addr %x)" % (
            self.n, pr, m.prdata, self.la)
        assert pw == m.pwm, "cycle %d: pwm_o %x expected %x" % (self.n, pw, m.pwm)
        assert iq == m.irq, "cycle %d: IRQ %d expected %d" % (self.n, iq, m.irq)

    async def begin(self):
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
        self.check()
        d.PRESETn.value = 1

    async def do_reset(self):
        """Called at a falling edge. Asynchronous reset with a bus write attempt during reset."""
        d = self.dut
        d.PRESETn.value = 0
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = 0x00
        d.PWDATA.value = M32
        await Timer(2, "ns")
        self.m.reset()
        self.check()
        await FallingEdge(d.PCLK)
        self.check()
        d.PADDR.value = 0x1C
        await FallingEdge(d.PCLK)
        self.check()
        d.PRESETn.value = 1

    async def tick(self, psel=0, penable=0, pwrite=0, paddr=0, pwdata=0):
        d = self.dut
        d.PSEL.value = psel
        d.PENABLE.value = penable
        d.PWRITE.value = pwrite
        d.PADDR.value = paddr
        d.PWDATA.value = pwdata
        d.cap_i.value = self.cap
        self.la = paddr
        self.m.step(psel, penable, pwrite, paddr, pwdata, self.cap)
        await FallingEdge(d.PCLK)
        self.n += 1
        self.check()

    async def wr(self, addr, data):
        await self.tick(1, 1, 1, addr, data)

    async def rd(self, addr):
        await self.tick(1, 1, 0, addr, 0)

    async def peek(self, addr, n=1):
        for i in range(n):
            await self.tick(0, 0, 0, addr, 0)

    async def idle(self, n):
        for i in range(n):
            a = OBS[self.k % len(OBS)]
            self.k += 1
            await self.tick(0, 0, 0, a, 0)

    async def pulse(self, mask, hi, lo):
        self.cap |= mask
        await self.idle(hi)
        self.cap &= (0xF ^ mask)
        await self.idle(lo)


async def mk(dut):
    env = Env()
    env.setup(dut)
    await env.begin()
    return env


def ccmr(cce=0, ccs=0, pol=0, ccpe=0, ocm=0, asy=0, ocx=0, ics=0, edge=0, icpsc=0, icf=0,
         ovw=0, occe=0, crs=0):
    return (cce | ccs << 1 | pol << 2 | ccpe << 3 | ocm << 4 | asy << 7 | ocx << 8 | ics << 10 |
            edge << 12 | icpsc << 14 | icf << 16 | ovw << 20 | occe << 21 | crs << 22)


def ctrlv(cen=0, opm=0, dr=0, cms=0, arpe=0, udis=0, urs=0, fdiv=0, ocpe=0, ldm=0, ldok=0,
          irqm=0, uifr=0):
    return (cen | opm << 1 | dr << 2 | cms << 3 | arpe << 5 | udis << 6 | urs << 7 | fdiv << 8 |
            ocpe << 10 | ldm << 11 | ldok << 12 | irqm << 13 | uifr << 14)


def brkv(bke=0, bkp=0, aoe=0, moe=0, ois=0, lock=0, dtg=0, bkb=0, rsd=0, bkq=0, bkw=0, bkh=0):
    return (bke | bkp << 1 | aoe << 2 | moe << 3 | ois << 4 | lock << 8 | dtg << 10 | bkb << 14 |
            rsd << 18 | bkq << 20 | bkw << 21 | bkh << 22)


def smcv(sms=0, tinv=0, tsel=0, tps=0, tbe=0, encm=0):
    return sms | tinv << 3 | tsel << 4 | tps << 6 | tbe << 8 | encm << 9


def wdgv(wde=0, wds=0, wdv=0):
    return wde | wds << 1 | wdv << 3


ALLA = [i * 4 for i in range(22)]
EXTRA = [0x58, 0x5C, 0x100, 0x400, 0x800, 0xFFC, 0x7C, 0x80]


async def peek_all(env):
    for a in ALLA + EXTRA:
        await env.peek(a)


# ----------------------------------------------------------------------------
# Directed tests
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_and_registers(dut):
    env = await mk(dut)
    await peek_all(env)
    for a in ALLA:
        await env.tick(1, 0, 1, a, M32)
        await env.tick(0, 1, 1, a, M32)
        await env.tick(1, 0, 0, a, M32)
    await peek_all(env)
    # address decode: only bits 11:2
    await env.wr(0xABCDE01F, 77)
    await env.peek(ARR)
    await env.wr(0x41C, 5)
    await env.wr(0x81C, 6)
    await env.wr(0x05C, 7)
    await env.wr(0x09C, 8)
    await env.wr(0x11C, 9)
    await env.wr(0x21C, 10)
    await env.peek(ARR)
    await env.peek(0x1F)
    await env.peek(0x1001E)
    await peek_all(env)
    for pat in (M32, 0x00000000, 0xA5A5A5A5, 0x5A5A5A5A, 0x00FF00FF, 0xFF00FF00, 0x0F0F3C3C):
        for a in ALLA + [0x58, 0x400, 0xFFC]:
            await env.wr(a, pat)
            await env.peek(a)
        await peek_all(env)
        await env.idle(20)
        for a in reversed(ALLA):
            await env.wr(a, pat ^ M32)
        await peek_all(env)
        await env.idle(12)
        await env.do_reset()
        await peek_all(env)
    # single-register write/readback after clean reset
    for a in ALLA:
        await env.wr(a, M32)
        await peek_all(env)
        await env.do_reset()


@cocotb.test()
async def test_pwm_edge(dut):
    env = await mk(dut)
    await env.wr(BRK, brkv(moe=1, dtg=2))
    await env.wr(ARR, 9)
    await env.wr(CCR[0], 3)
    await env.wr(CCR[1], 6)
    await env.wr(CCR[2], 0)
    await env.wr(CCR[3], 9)
    await env.wr(CCMR[0], ccmr(cce=1, ocm=6))
    await env.wr(CCMR[1], ccmr(cce=1, ocm=7, pol=1))
    await env.wr(CCMR[2], ccmr(cce=1, ocm=3, ocx=1))
    await env.wr(CCMR[3], ccmr(cce=1, ocm=1, ocx=3))
    await env.wr(IEN, 0x7FFF)
    await env.wr(CTRL, ctrlv(cen=1))
    await env.idle(70)
    await env.wr(STAT, 0x7FFF)
    await env.idle(15)
    await env.wr(EVT, 0xF000)
    await env.idle(5)
    await env.wr(EVT, 0x000F)
    await env.idle(5)
    await env.wr(STAT, 0x0105)
    await env.wr(CTRL, ctrlv(cen=1, dr=1))
    await env.idle(60)
    await env.wr(PSC, 2)
    await env.idle(25)
    await env.wr(EVT, 0x100)
    await env.idle(90)
    await env.wr(PSC, 0)
    await env.wr(EVT, 0x100)
    for dr in (0, 1):
        await env.wr(CTRL, ctrlv(cen=1, dr=dr, irqm=1))
        for ocm in range(8):
            await env.wr(CCMR[0], ccmr(cce=1, ocm=ocm))
            await env.idle(24)
            await env.wr(EVT, 0x1000)
            await env.idle(3)
            await env.wr(STAT, 0x7FFF)
    for ocx in range(4):
        await env.wr(CCMR[1], ccmr(cce=1, ocm=6, ocx=ocx))
        await env.wr(CCMR[0], ccmr(cce=1, ocm=7, ocx=ocx, pol=ocx & 1))
        await env.idle(32)
    for dtg in (0, 1, 5, 15, 3):
        await env.wr(BRK, brkv(moe=1, dtg=dtg))
        await env.idle(45)
    await env.wr(CTRL, ctrlv(cen=1))
    await env.wr(RCR, 2)
    await env.idle(80)
    await env.wr(STAT, 0x100)
    await env.idle(40)
    # compare values at the ends and beyond the period
    for v in (0, 9, 10, 1, 8):
        for n in range(4):
            await env.wr(CCR[n], v)
        await env.idle(25)
    # channel disable / capture mode forces pin low
    await env.wr(CCMR[0], ccmr(cce=0, ocm=5))
    await env.wr(CCMR[1], ccmr(cce=1, ccs=1, ocm=5, pol=1))
    await env.idle(10)
    await env.wr(CCMR[0], ccmr(cce=1, ocm=5, pol=1))
    await env.wr(CCMR[1], ccmr(cce=1, ocm=4, pol=1))
    await env.idle(10)
    # MOE off: off-state delay and idle levels
    await env.wr(BRK, brkv(moe=0, dtg=3, ois=0b0110))
    await env.idle(12)
    await env.wr(BRK, brkv(moe=1, dtg=3, ois=0b1001))
    await env.idle(12)
    await env.wr(CTRL, ctrlv(cen=0))
    await env.idle(8)


@cocotb.test()
async def test_center_aligned(dut):
    env = await mk(dut)
    first = True
    for cms in (1, 2, 3):
        if not first:
            await env.do_reset()
        first = False
        await env.wr(BRK, brkv(moe=1, dtg=1))
        await env.wr(ARR, 6)
        await env.wr(CCR[0], 2)
        await env.wr(CCR[1], 4)
        await env.wr(CCR[2], 0)
        await env.wr(CCR[3], 6)
        await env.wr(CCMR[0], ccmr(cce=1, ocm=6, asy=1))
        await env.wr(CCMR[1], ccmr(cce=1, ocm=7))
        await env.wr(CCMR[2], ccmr(cce=1, ocm=3))
        await env.wr(CCMR[3], ccmr(cce=1, ocm=6, ocx=2))
        await env.wr(IEN, 0x10F)
        await env.wr(CTRL, ctrlv(cen=1, cms=cms))
        await env.idle(70)
        await env.wr(STAT, 0x7FFF)
        await env.idle(20)
        await env.wr(RCR, 1)
        await env.idle(60)
        await env.wr(STAT, 0x7FFF)
        await env.wr(EVT, 0x100)
        await env.idle(30)
        await env.wr(CTRL, ctrlv(cen=1, cms=cms, dr=1))
        await env.idle(20)
        await env.wr(CNT, 3)
        await env.idle(20)
        await env.wr(CNT, 9)
        await env.idle(8)
        await env.wr(CNT, 0)
        await env.idle(20)
        await env.wr(PSC, 1)
        await env.wr(EVT, 0x100)
        await env.idle(60)
        await env.wr(CTRL, ctrlv(cen=1, cms=0, dr=1))
        await env.idle(4)
        await env.wr(CTRL, ctrlv(cen=1, cms=0, dr=1))
        await env.idle(40)
        await env.wr(CTRL, ctrlv(cen=1, cms=cms, dr=1))
        await env.idle(40)
        await env.wr(ARR, 0)
        await env.idle(12)
        await env.wr(ARR, 1)
        await env.idle(12)


@cocotb.test()
async def test_capture(dut):
    env = await mk(dut)
    r = random.Random(11)
    await env.wr(ARR, 0xFF)
    await env.wr(IEN, 0x7FFF)
    await env.wr(CTRL, ctrlv(cen=1))
    await env.wr(CCMR[0], ccmr(cce=1, ccs=1, edge=1))
    await env.wr(CCMR[1], ccmr(cce=1, ccs=1, edge=2, ics=1))
    await env.wr(CCMR[2], ccmr(cce=1, ccs=1, edge=3, icpsc=1, ovw=1))
    await env.wr(CCMR[3], ccmr(cce=1, ccs=1, edge=3, ics=2, ovw=1))
    for i in range(14):
        env.cap ^= 0xF
        await env.idle(5)
        await env.peek(CAPS)
    for n in range(4):
        for i in range(6):
            await env.peek(CAPS)
            await env.peek(CCR[n])
            await env.rd(CCR[n])
            await env.peek(STAT)
    # captures simultaneous with reads
    for i in range(160):
        if r.random() < 0.35:
            env.cap ^= 1 << r.randint(0, 3)
        x = r.random()
        if x < 0.25:
            await env.rd(CCR[r.randint(0, 3)])
        elif x < 0.5:
            await env.peek(CAPS)
        elif x < 0.6:
            await env.wr(STAT, r.getrandbits(15))
        else:
            await env.idle(1)
    # software captures, fill and overflow
    for i in range(7):
        await env.wr(EVT, 0xF)
        await env.peek(CAPS)
        await env.peek(STAT)
    await env.wr(STAT, 0x7FFF)
    for i in range(3):
        await env.tick(1, 1, 0, CCR[0], 0)
        await env.tick(1, 1, 0, CCR[2], 0)
    await env.wr(EVT, 0x5)
    await env.rd(CCR[0])
    await env.wr(EVT, 0xA)
    # held read with captures arriving
    for i in range(8):
        env.cap ^= 0x5
        await env.rd(CCR[0])
        await env.rd(CCR[2])
        await env.rd(CCR[2])
    # write to CCR in capture mode -> PEF, nothing stored
    await env.wr(CCR[0], 0x1234)
    await env.peek(STAT)
    await env.peek(CCR[0])
    await env.wr(STAT, 0x7FFF)
    # leaving capture mode resets the FIFO pointers
    await env.wr(EVT, 0xF)
    await env.wr(EVT, 0xF)
    await env.wr(CCMR[0], ccmr(cce=1, ccs=0))
    await env.peek(CAPS, 2)
    await env.peek(CCR[0])
    await env.rd(CCR[0])
    await env.wr(CCR[0], 0x55)
    await env.peek(CCR[0], 2)
    await env.wr(EVT, 0x1)
    await env.peek(STAT, 2)
    # capture restart
    await env.wr(CCMR[0], ccmr(cce=1, ccs=1, edge=1, crs=1))
    await env.wr(ARR, 20)
    for i in range(8):
        await env.pulse(1, r.randint(2, 9), r.randint(2, 9))
        await env.rd(CCR[0])
    # prescaled captures, edge selects, cce off
    for ps in (1, 2, 3):
        for ed in (1, 2, 3, 0):
            await env.wr(CCMR[1], ccmr(cce=1, ccs=1, edge=ed, icpsc=ps, ovw=ps & 1))
            for i in range(20):
                env.cap ^= 2
                await env.idle(3)
            await env.rd(CCR[1])
            await env.rd(CCR[1])
            await env.rd(CCR[1])
            await env.rd(CCR[1])
            await env.rd(CCR[1])
    await env.wr(CCMR[1], ccmr(cce=0, ccs=1, edge=3))
    for i in range(6):
        env.cap ^= 2
        await env.idle(3)
    await env.wr(EVT, 2)
    await env.peek(CAPS, 2)
    # capture of the paired channel's output reference (ICS=3), wrap tags
    await env.wr(ARR, 7)
    await env.wr(CCMR[3], ccmr(cce=1, ccs=0, ocm=6))
    await env.wr(CCR[3], 3)
    await env.wr(CCMR[2], ccmr(cce=1, ccs=1, edge=3, ics=3, ovw=1))
    await env.wr(CCMR[0], ccmr(cce=1, ccs=1, edge=3, ics=3))
    await env.idle(40)
    for i in range(12):
        await env.rd(CCR[2])
        await env.peek(CAPS)
        await env.idle(5)
    # trigger-level capture with inversion
    await env.wr(SMC, smcv(tsel=1, tinv=1))
    await env.wr(CCMR[2], ccmr(cce=1, ccs=1, edge=1, ics=2))
    for i in range(6):
        await env.pulse(2, 4, 4)
        await env.rd(CCR[2])


async def quad(env, pos, steps, hold, direction):
    for i in range(steps):
        pos += direction
        g = (pos ^ (pos >> 1)) & 3
        env.cap = (env.cap & 0xC) | g
        await env.idle(hold)
    return pos


@cocotb.test()
async def test_encoder(dut):
    env = await mk(dut)
    first = True
    for sms in (6, 7):
        for encm in range(4):
            if not first:
                await env.do_reset()
            first = False
            pos = 0
            await env.wr(ARR, 5)
            await env.wr(IEN, 0x7FFF)
            await env.wr(SMC, smcv(sms=sms, encm=encm, tsel=2))
            await env.wr(BRK, brkv(moe=1, bkq=encm & 1))
            await env.wr(CCMR[2], ccmr(cce=1, ocm=6))
            await env.wr(CCR[2], 2)
            await env.wr(CTRL, ctrlv(cen=1))
            pos = await quad(env, pos, 16, 3, 1)
            await env.wr(STAT, 0x7FFF)
            pos = await quad(env, pos, 16, 2, -1)
            await env.wr(STAT, 0x7FFF)
            pos = await quad(env, pos, 9, 1, 1)
            pos = await quad(env, pos, 5, 1, -1)
            # quadrature error: both change
            env.cap ^= 3
            await env.idle(8)
            await env.wr(STAT, 0x7FFF)
            env.cap ^= 3
            await env.idle(8)
            # index pulse
            await env.pulse(4, 4, 4)
            pos = await quad(env, pos, 6, 2, 1)
            await env.wr(CTRL, ctrlv(cen=1, dr=1))
            await env.idle(3)
            await env.wr(PSC, 1)
            await env.wr(EVT, 0x100)
            pos = await quad(env, pos, 14, 2, 1)
            pos = await quad(env, pos, 14, 2, -1)
            await env.wr(CTRL, ctrlv(cen=1, cms=1))
            pos = await quad(env, pos, 14, 2, 1)
            pos = await quad(env, pos, 10, 2, -1)
            await env.wr(BRK, brkv(moe=1, bkq=1, bkh=1))
            env.cap ^= 3
            await env.idle(8)
            await env.wr(SMC, smcv(sms=0, encm=encm))
            env.cap ^= 3
            await env.idle(8)


@cocotb.test()
async def test_break(dut):
    env = await mk(dut)
    first = True
    for (bkp, bkh, aoe, rsd, bkb) in ((0, 0, 1, 2, 4), (1, 1, 1, 0, 0), (0, 0, 0, 1, 15), (1, 0, 1, 3, 2)):
        if not first:
            await env.do_reset()
        first = False
        env.cap = 8 if bkp else 0
        await env.idle(6)
        await env.wr(ARR, 7)
        for n in range(4):
            await env.wr(CCR[n], 2 + n)
            await env.wr(CCMR[n], ccmr(cce=1, ocm=6 + (n & 1), pol=(n >> 1) & 1))
        await env.wr(IEN, 0x400)
        cfg = brkv(bke=1, bkp=bkp, aoe=aoe, moe=1, ois=0b0101, dtg=3, bkb=bkb, rsd=rsd, bkh=bkh)
        await env.wr(BRK, cfg)
        await env.wr(CTRL, ctrlv(cen=1))
        await env.idle(30)
        # break pulse on cap_i[3]
        env.cap ^= 8
        await env.idle(7)
        env.cap ^= 8
        await env.idle(30)
        await env.wr(BRK, cfg)
        await env.idle(4)
        await env.wr(STAT, 0x400)
        await env.idle(50)
        await env.wr(CTRL, ctrlv(cen=1))
        await env.wr(BRK, cfg)
        await env.idle(20)
        # software break
        await env.wr(EVT, 0x400)
        await env.idle(10)
        await env.wr(BRK, cfg)
        await env.idle(5)
        await env.wr(STAT, 0x400)
        await env.wr(BRK, cfg)
        await env.wr(CTRL, ctrlv(cen=1))
        await env.idle(20)
        await env.wr(EVT, 0x400)
        await env.wr(STAT, 0x400)
        await env.idle(60)
        # short pulses at different phases (blanking)
        for i in range(10):
            env.cap ^= 8
            await env.idle(1)
            env.cap ^= 8
            await env.idle(2 + i)
            await env.wr(STAT, 0x400)
            await env.wr(CTRL, ctrlv(cen=1))
        await env.idle(40)
        # break input disabled
        await env.wr(BRK, brkv(bke=0, bkp=bkp, aoe=aoe, moe=1, ois=0b1010, dtg=1))
        env.cap ^= 8
        await env.idle(10)
        env.cap ^= 8
        await env.idle(10)


@cocotb.test()
async def test_watchdog(dut):
    env = await mk(dut)
    first = True
    for wds in range(4):
        for fdiv in (0, 2):
            if not first:
                await env.do_reset()
            first = False
            await env.wr(ARR, 5)
            await env.wr(PSC, 3)
            await env.wr(EVT, 0x100)
            await env.wr(IEN, 0x2000)
            await env.wr(CCMR[0], ccmr(cce=1, ccs=1, edge=3))
            await env.wr(CCMR[1], ccmr(cce=1, ocm=5))
            await env.wr(BRK, brkv(moe=1, bkw=1, ois=2))
            await env.wr(SMC, smcv(tsel=0, tps=1))
            await env.wr(CTRL, ctrlv(cen=1, fdiv=fdiv))
            await env.wr(WDG, wdgv(wde=1, wds=wds, wdv=5) | 0x03FF0000)
            for i in range(30):
                await env.peek(WDG)
                await env.peek(STAT)
            await env.wr(STAT, 0x7FFF)
            await env.wr(BRK, brkv(moe=1, bkw=0))
            for i in range(6):
                env.cap ^= 1
                await env.peek(WDG, 4 + 3 * i)
                await env.peek(STAT)
            await env.wr(WDG, wdgv(wde=1, wds=wds, wdv=0))
            await env.peek(WDG, 12)
            await env.wr(STAT, 0x7FFF)
            await env.peek(STAT, 3)
            await env.wr(WDG, wdgv(wde=1, wds=wds, wdv=9))
            await env.peek(WDG, 20)
            await env.wr(WDG, wdgv(wde=1, wds=wds, wdv=2))
            await env.peek(WDG, 30)
            await env.wr(CTRL, ctrlv(cen=0, fdiv=fdiv))
            await env.peek(WDG, 30)
            await env.wr(WDG, wdgv(wde=0, wds=wds, wdv=2))
            await env.peek(WDG, 6)
            await env.wr(WDG, wdgv(wde=1, wds=wds, wdv=1023))
            await env.peek(WDG, 20)


@cocotb.test()
async def test_slave_modes(dut):
    env = await mk(dut)
    first = True
    for sms in (1, 2, 3, 4, 5, 0):
        for (tps, tbe, tinv) in ((0, 0, 0), (1, 1, 0), (2, 0, 1), (3, 1, 1)):
            if not first:
                await env.do_reset()
            first = False
            await env.wr(ARR, 9)
            await env.wr(IEN, 0x300)
            await env.wr(BRK, brkv(moe=1))
            await env.wr(CCMR[0], ccmr(cce=1, ocm=6, occe=1))
            await env.wr(CCMR[2], ccmr(cce=1, ocm=7, occe=1, pol=1))
            await env.wr(CCR[0], 4)
            await env.wr(CCR[2], 6)
            await env.wr(SMC, smcv(sms=sms, tsel=1, tps=tps, tbe=tbe, tinv=tinv))
            cenv = 0 if sms in (3, 4) else 1
            await env.wr(CTRL, ctrlv(cen=cenv))
            await env.idle(12)
            for i in range(12):
                await env.pulse(2, 1 + (i % 4), 2 + (i % 5))
            await env.wr(STAT, 0x7FFF)
            await env.wr(EVT, 0x200)
            await env.idle(6)
            await env.wr(CTRL, ctrlv(cen=cenv, opm=1, dr=1))
            for i in range(10):
                await env.pulse(2, 3, 9)
            await env.wr(EVT, 0x200)
            await env.idle(25)
            await env.wr(PSC, 1)
            await env.wr(EVT, 0x300)
            await env.wr(CTRL, ctrlv(cen=cenv, cms=2))
            for i in range(14):
                await env.pulse(2, 2, 3)
            await env.idle(10)


@cocotb.test()
async def test_preload(dut):
    env = await mk(dut)
    await env.wr(BRK, brkv(moe=1))
    await env.wr(ARR, 5)
    await env.wr(CCR[0], 2)
    await env.wr(CCMR[0], ccmr(cce=1, ocm=6))
    await env.wr(CCMR[1], ccmr(cce=1, ocm=3, ccpe=1))
    await env.wr(CTRL, ctrlv(cen=1, arpe=1, ocpe=1))
    await env.idle(10)
    await env.wr(ARR, 9)
    await env.wr(CCR[1], 4)
    await env.wr(CCMR[0], ccmr(cce=1, ocm=7, pol=1))
    await env.wr(CCMR[1], ccmr(cce=1, ocm=6, ccpe=1))
    await env.idle(25)
    await env.wr(PSC, 1)
    await env.idle(50)
    await env.wr(CCMR[0], ccmr(cce=1, ocm=6, ccpe=1))
    await env.wr(CCR[0], 7)
    await env.wr(CCR[1], 1)
    await env.idle(50)
    # LDM = 1: only armed updates load
    await env.wr(CTRL, ctrlv(cen=1, arpe=1, ocpe=1, ldm=1))
    await env.wr(ARR, 3)
    await env.wr(PSC, 0)
    await env.wr(CCR[0], 1)
    await env.wr(CCMR[1], ccmr(cce=1, ocm=7, ccpe=1, pol=1))
    await env.idle(50)
    await env.wr(CTRL, ctrlv(cen=1, arpe=1, ocpe=1, ldm=1, ldok=1))
    await env.peek(CTRL, 30)
    await env.idle(30)
    await env.wr(ARR, 6)
    await env.wr(CTRL, ctrlv(cen=1, arpe=1, ocpe=1, ldm=1, ldok=1))
    await env.wr(EVT, 0x100)
    await env.peek(CTRL, 3)
    await env.idle(30)
    # UDIS
    await env.wr(STAT, 0x7FFF)
    await env.wr(CTRL, ctrlv(cen=1, arpe=1, ocpe=1, udis=1, ldok=1))
    await env.wr(ARR, 4)
    await env.wr(EVT, 0x100)
    await env.idle(40)
    # URS
    await env.wr(CTRL, ctrlv(cen=1, arpe=1, urs=1, uifr=1))
    await env.wr(ARR, 0x80000008)
    await env.wr(EVT, 0x100)
    await env.peek(CNT, 4)
    await env.peek(STAT, 2)
    await env.wr(ARR, 4)
    await env.wr(EVT, 0x100)
    await env.peek(CNT, 12)
    await env.wr(STAT, 0x100)
    await env.peek(CNT, 12)
    await env.wr(CNT, 0x80000002)
    await env.peek(CNT, 4)
    await env.wr(CTRL, ctrlv(cen=1, arpe=0, urs=0, uifr=1))
    await env.wr(STAT, 0x100)
    await env.wr(EVT, 0x100)
    await env.peek(CNT, 4)
    # one-pulse mode, up and down
    for dr in (0, 1):
        await env.wr(STAT, 0x7FFF)
        await env.wr(ARR, 6)
        await env.wr(RCR, 1)
        await env.wr(CTRL, ctrlv(cen=1, opm=1, dr=dr))
        await env.idle(30)
        await env.wr(CTRL, ctrlv(cen=1, opm=1, dr=dr))
        await env.idle(8)
        await env.wr(EVT, 0x100)
        await env.idle(8)
        await env.wr(RCR, 0)
        await env.wr(CTRL, ctrlv(cen=1, opm=1, dr=dr, udis=1))
        await env.idle(20)
    # down-counting reload from preload on the same edge
    await env.wr(CTRL, ctrlv(cen=1, dr=1, arpe=1))
    await env.wr(ARR, 8)
    await env.idle(30)
    await env.wr(ARR, 3)
    await env.idle(30)
    await env.wr(EVT, 0x100)
    await env.wr(ARR, 5)
    await env.wr(EVT, 0x100)
    await env.idle(20)


@cocotb.test()
async def test_wrap32(dut):
    env = await mk(dut)
    await env.wr(IEN, 0x100)
    await env.wr(CNT, M32 - 3)
    await env.wr(CCR[0], M32)
    await env.wr(CCR[1], 0)
    await env.wr(CCMR[0], ccmr(cce=1, ocm=3))
    await env.wr(CCMR[1], ccmr(cce=1, ocm=3))
    await env.wr(BRK, brkv(moe=1))
    await env.wr(CTRL, ctrlv(cen=1))
    await env.peek(CNT, 8)
    await env.peek(STAT, 2)
    await env.wr(STAT, 0x7FFF)
    await env.wr(ARR, 5)
    await env.wr(CNT, M32 - 2)
    await env.peek(CNT, 14)
    await env.peek(STAT, 2)
    await env.wr(ARR, M32)
    await env.wr(CTRL, ctrlv(cen=1, dr=1))
    await env.wr(CNT, 2)
    await env.peek(CNT, 8)
    await env.peek(STAT, 2)
    await env.wr(STAT, 0x7FFF)
    await env.wr(ARR, 5)
    await env.wr(CNT, 8)
    await env.peek(CNT, 20)
    await env.wr(ARR, 0x80000001)
    await env.wr(CNT, 1)
    await env.peek(CNT, 6)
    await env.wr(CTRL, ctrlv(cen=1, dr=1, uifr=1))
    await env.peek(CNT, 6)
    await env.wr(STAT, 0x100)
    await env.peek(CNT, 6)
    for cms in (1, 3):
        await env.wr(CTRL, ctrlv(cen=1, cms=cms))
        await env.wr(ARR, 4)
        await env.wr(CNT, 7)
        await env.peek(CNT, 6)
        await env.wr(CNT, M32)
        await env.peek(CNT, 16)
        await env.wr(ARR, M32)
        await env.wr(CNT, M32 - 2)
        await env.peek(CNT, 8)
        await env.wr(CNT, 2)
        await env.peek(CNT, 3)
        await env.wr(EVT, 0x100)
        await env.peek(CNT, 4)
    # prescaler with active value lowered below the running count
    await env.wr(CTRL, ctrlv(cen=1))
    await env.wr(ARR, 3)
    await env.wr(PSC, 0xFFFF0005)
    await env.wr(EVT, 0x100)
    await env.peek(CNT, 16)
    await env.wr(PSC, 1)
    await env.peek(CNT, 40)
    await env.wr(PSC, 0xFFFF)
    await env.wr(EVT, 0x100)
    await env.peek(CNT, 10)
    await env.wr(PSC, 0)
    await env.wr(EVT, 0x100)
    await env.peek(CNT, 10)
    await env.wr(RCR, 0x1FF)
    await env.peek(RCR, 2)
    await env.wr(RCR, 3)
    await env.wr(EVT, 0x100)
    await env.idle(60)


@cocotb.test()
async def test_filter(dut):
    env = await mk(dut)
    first = True
    for (fdiv, icf) in ((0, 0), (0, 1), (0, 2), (1, 1), (2, 3), (3, 1), (0, 15), (1, 5), (3, 0), (2, 0)):
        if not first:
            await env.do_reset()
        first = False
        await env.wr(CTRL, ctrlv(fdiv=fdiv))
        await env.wr(CCMR[0], ccmr(icf=icf))
        await env.wr(CCMR[1], ccmr(icf=(icf + 1) & 15))
        await env.wr(CCMR[2], ccmr(icf=icf >> 1))
        await env.wr(CCMR[3], ccmr(icf=icf))
        await env.wr(SMC, smcv(tsel=3, tinv=fdiv & 1))
        widths = (1, 2, 3, 4, 5, 7, 9, 13, 18, 26, 40) if icf < 15 else (3, 15, 16, 17, 18, 19, 24)
        for w in widths:
            env.cap = 0xF
            await env.peek(MON, w)
            env.cap = 0
            await env.peek(MON, w + 3)
        env.cap = 0xF
        await env.peek(MON, 60 if fdiv < 2 else 150)
        for w in widths:
            env.cap = 0x0
            await env.peek(MON, w)
            env.cap = 0xF
            await env.peek(MON, w + 2)
        env.cap = 0x5
        await env.peek(MON, 40)
        env.cap = 0xA
        await env.peek(MON, 40)
        env.cap = 0


@cocotb.test()
async def test_lock(dut):
    env = await mk(dut)
    first = True
    for lk in (1, 2, 3):
        if not first:
            await env.do_reset()
        first = False
        await env.wr(ARR, 6)
        await env.wr(WDG, wdgv(wde=0, wds=2, wdv=7))
        for n in range(4):
            await env.wr(CCMR[n], ccmr(cce=1, ocm=6, pol=n & 1, ocx=0, ccpe=0))
            await env.wr(CCR[n], n + 1)
        base = brkv(bke=0, moe=1, ois=3, lock=lk, dtg=1, rsd=1)
        await env.wr(BRK, base)
        await env.wr(CTRL, ctrlv(cen=1))
        await env.peek(BRK, 2)
        await env.idle(20)
        # no violation: same protected values, MOE toggles
        await env.wr(BRK, base ^ 8)
        await env.peek(BRK)
        await env.peek(STAT)
        await env.wr(BRK, base)
        await env.peek(STAT)
        # violations (other protected field differs too)
        await env.wr(BRK, brkv(bke=1, moe=1, ois=0xF, lock=lk, dtg=5))
        await env.peek(BRK)
        await env.peek(STAT)
        await env.wr(STAT, 0x7FFF)
        await env.wr(BRK, brkv(bke=1, moe=0, ois=3, lock=0, dtg=1, rsd=1))
        await env.peek(BRK)
        await env.peek(STAT)
        await env.wr(STAT, 0x7FFF)
        for bit in (1, 2, 4, 5, 6, 7, 10, 13, 14, 17, 18, 19, 20, 21, 22):
            await env.wr(BRK, base ^ (1 << bit))
            await env.peek(STAT)
            await env.wr(STAT, 0x4000)
            await env.peek(BRK)
        # WDG
        await env.wr(WDG, wdgv(wde=0, wds=2, wdv=7))
        await env.peek(STAT)
        for bit in range(13):
            await env.wr(WDG, wdgv(wde=0, wds=2, wdv=7) ^ (1 << bit))
            await env.peek(STAT)
            await env.wr(STAT, 0x4000)
            await env.peek(WDG)
        await env.wr(WDG, wdgv(wde=0, wds=2, wdv=7) | 0xFFFFE000)
        await env.peek(STAT)
        # CCMR
        for n in range(4):
            cur = ccmr(cce=1, ocm=6, pol=n & 1)
            await env.wr(CCMR[n], cur)
            await env.peek(STAT)
            for bit in range(23):
                if bit == 1:
                    continue
                await env.wr(CCMR[n], cur ^ (1 << bit))
                await env.peek(STAT)
                await env.peek(CCMR[n])
                await env.wr(STAT, 0x4000)
                await env.idle(3)
                await env.wr(CCMR[n], cur)
                await env.wr(STAT, 0x4000)
            await env.wr(CCMR[n], ccmr(cce=1, ocm=7, pol=1 - (n & 1), ocx=2, asy=1, ccpe=1, occe=1))
            await env.idle(16)
            await env.wr(STAT, 0x7FFF)
        # preload path of the output controls under lock
        await env.wr(CTRL, ctrlv(cen=1, ocpe=1))
        await env.wr(CCMR[0], ccmr(cce=1, ocm=3, pol=1))
        await env.idle(20)
        await env.wr(CTRL, ctrlv(cen=1, ocpe=0))
        await env.wr(CCMR[0], ccmr(cce=1, ocm=5, pol=0))
        await env.idle(20)


# ----------------------------------------------------------------------------
# Constrained random tests
# ----------------------------------------------------------------------------
def bern(r, p):
    return 1 if r.random() < p else 0


def wchoice(r, weights):
    return r.choices(range(len(weights)), weights)[0]


def g_ccmr(r, p):
    v = bern(r, .85) | bern(r, p["ccs"]) << 1 | bern(r, .3) << 2 | bern(r, .35) << 3
    v |= r.choice([0, 1, 2, 3, 3, 4, 5, 6, 6, 6, 7, 7]) << 4
    v |= bern(r, .2) << 7 | r.choice([0, 0, 0, 0, 1, 2, 3]) << 8 | r.choice([0, 0, 0, 1, 2, 3]) << 10
    v |= r.choice([1, 2, 3, 3, 0]) << 12 | r.choice([0, 0, 0, 1, 2, 3]) << 14
    v |= r.choice(p["icf"]) << 16
    v |= bern(r, .5) << 20 | bern(r, .2) << 21 | bern(r, .12) << 22
    return v


def gen_val(r, p, m, idx):
    junk = r.getrandbits(32) if r.random() < 0.25 else 0
    if idx == 0:
        v = bern(r, p["cen"]) | bern(r, p["opm"]) << 1 | bern(r, .5) << 2
        if r.random() < p["cms"]:
            v |= r.randint(1, 3) << 3
        v |= bern(r, .5) << 5 | bern(r, .08) << 6 | bern(r, .5) << 7 | r.choice(p["fdiv"]) << 8
        v |= bern(r, p["ocpe"]) << 10 | bern(r, .25) << 11 | bern(r, .5) << 12
        v |= bern(r, .4) << 13 | bern(r, .4) << 14
        return v | (junk & 0xFFFF8000)
    if idx == 1:
        x = r.random()
        if x < 0.35:
            v = 0x7FFF
        elif x < 0.7:
            v = r.getrandbits(15)
        else:
            v = r.getrandbits(15) & r.getrandbits(15)
        return v | (junk & 0xFFFF8000)
    if idx == 2:
        v = 0x7FFF if r.random() < 0.4 else r.getrandbits(15)
        return v | (junk & 0xFFFF8000)
    if idx == 4:
        v = 0
        for b in (0, 1, 2, 3, 12, 13, 14, 15):
            if r.random() < 0.2:
                v |= 1 << b
        v |= bern(r, .15) << 8 | bern(r, .2) << 9 | bern(r, p["bg"]) << 10
        return v | (junk & 0xFFFF08F0)
    if idx == 5:
        x = r.random()
        if x < 0.6:
            return r.randint(0, p["arr_hi"] + 2)
        if x < 0.75:
            return r.choice([M32, M32 - 1, 0x80000000 + r.randint(0, 5), 0x7FFFFFFF, 0])
        return r.randint(0, 3)
    if idx == 6:
        v = r.choice([0, 0, 0, 0, 0, 1, 1, 2, 3, 5])
        return v | (junk & 0xFFFF0000)
    if idx == 7:
        x = r.random()
        if x < 0.8:
            return r.randint(0, p["arr_hi"])
        if x < 0.9:
            return r.randint(0, 40)
        if x < 0.95:
            return M32
        return r.getrandbits(32)
    if idx == 8:
        return r.choice([0, 0, 0, 0, 1, 1, 2, 3]) | (junk & 0xFFFFFF00)
    if idx == 10:
        v = wchoice(r, p["sms"]) | bern(r, .3) << 3 | r.randint(0, 3) << 4
        v |= r.choice([0, 0, 0, 0, 1, 1, 2, 3]) << 6 | bern(r, .4) << 8 | r.randint(0, 3) << 9
        return v | (junk & 0xFFFFF800)
    if idx == 11:
        cur_lock = (m.brk >> 8) & 3
        if cur_lock != 0 and r.random() < 0.3:
            return (m.brk & 0x7FFFF7) | bern(r, .7) << 3
        lk = r.randint(1, 3) if r.random() < p["lock"] else 0
        v = bern(r, p["bke"]) | bern(r, .5) << 1 | bern(r, .5) << 2 | bern(r, .85) << 3
        v |= r.getrandbits(4) << 4 | lk << 8
        v |= r.choice([0, 0, 0, 0, 1, 1, 2, 3, 6, 15]) << 10
        v |= r.choice([0, 0, 0, 0, 1, 2, 3, 4, 15]) << 14
        v |= r.choice([0, 0, 0, 1, 1, 2, 3]) << 18
        v |= bern(r, .3) << 20 | bern(r, .3) << 21 | bern(r, .3) << 22
        v |= junk & 0xFF800000
        if cur_lock != 0 and ((v >> 8) & 3) != cur_lock:
            # make sure another protected field differs as well
            v = (v & 0xFFFFFFFE) | (1 - (m.brk & 1))
        return v
    if 12 <= idx <= 15:
        return g_ccmr(r, p) | (junk & 0xFF800000)
    if 16 <= idx <= 19:
        x = r.random()
        if x < 0.85:
            return r.randint(0, p["arr_hi"] + 1)
        if x < 0.92:
            return M32
        return r.getrandbits(32)
    if idx == 21:
        wdv = r.randint(0, 12) if r.random() < 0.8 else r.randint(0, 1023)
        v = bern(r, p["wde"]) | r.randint(0, 3) << 1 | wdv << 3
        return v | (junk & 0xFFFFE000)
    return r.getrandbits(32)


def mkaddr(r, idx):
    a = (idx << 2) | r.getrandbits(2)
    if r.random() < 0.3:
        a |= r.getrandbits(20) << 12
    return a


CFG_ORDER = [7, 6, 8, 16, 17, 18, 19, 12, 13, 14, 15, 10, 11, 21, 2, 5]


def wtable(p):
    c = p["cfgw"]
    t = {1: 3.0, 4: 3.0, 5: 1.5, 16: 1.0, 17: 1.0, 18: 1.0, 19: 1.0, 0: 1.2 * c, 2: 0.5,
         7: 0.7 * c, 6: 0.3 * c, 8: 0.3 * c, 10: 0.4 * c, 11: 0.7 * c, 12: 0.4 * c,
         13: 0.4 * c, 14: 0.4 * c, 15: 0.4 * c, 21: 0.3 * c, 3: 0.1, 9: 0.1, 20: 0.1}
    idxs = list(t.keys())
    return idxs, [t[k] for k in idxs]


def otable(p):
    w = p["crw"]
    t = {1: 4.0, 5: 4.0, 9: 3.0, 20: 3.0, 0: 3.0, 21: 2.0, 11: 2.0, 16: w, 17: w, 18: w, 19: w,
         3: 1.0, 2: 0.5, 7: 0.5, 6: 0.3, 8: 0.3, 10: 0.5, 12: 0.5, 13: 0.5, 14: 0.5, 15: 0.5,
         4: 0.2, 22: 0.2}
    idxs = list(t.keys())
    return idxs, [t[k] for k in idxs]


def unmapped(r):
    return r.choice([22, 23, 31, 32, 0x100, 0x3FF, 64 + r.randint(0, 21), 0x200 + r.randint(0, 21),
                     32 + r.randint(0, 21), 128 + r.randint(0, 21)])


async def episode(env, r, p, length):
    m = env.m
    tog = [r.choice(p["tog"]) for i in range(4)]
    qrate = r.choice([0.1, 0.25, 0.5])
    qdir = 1
    pos = 0
    order = list(CFG_ORDER)
    r.shuffle(order)
    order.append(0)
    if r.random() < 0.5:
        order.append(4)
    widx, ww = wtable(p)
    oidx, ow = otable(p)
    nord = len(order)
    for i in range(nord + length):
        cap = env.cap
        for n in range(4):
            if p["quad"] and n < 2:
                continue
            if r.random() < tog[n]:
                cap ^= 1 << n
        if p["quad"]:
            x = r.random()
            if x < 0.03:
                cap ^= 3
            elif x < 0.03 + qrate:
                if r.random() < 0.08:
                    qdir = -qdir
                pos += qdir
                g = (pos ^ (pos >> 1)) & 3
                cap = (cap & 0xC) | g
        env.cap = cap
        if i < nord:
            idx = order[i]
            await env.tick(1, 1, 1, mkaddr(r, idx), gen_val(r, p, m, idx))
            continue
        x = r.random()
        if x < p["wrate"]:
            if r.random() < 0.04:
                idx = unmapped(r)
            else:
                idx = r.choices(widx, ww)[0]
            val = gen_val(r, p, m, idx)
            addr = mkaddr(r, idx)
            y = r.random()
            if y < 0.06:
                await env.tick(1, 0, 1, addr, val)
            elif y < 0.10:
                await env.tick(0, 1, 1, addr, val)
            else:
                await env.tick(1, 1, 1, addr, val)
        elif x < p["wrate"] + 0.1:
            idx = r.choices(oidx, ow)[0]
            await env.tick(1, 1, 0, mkaddr(r, idx), r.getrandbits(32))
        else:
            if r.random() < 0.03:
                idx = unmapped(r)
            else:
                idx = r.choices(oidx, ow)[0]
            ps, pe = r.choice([(0, 0), (0, 0), (0, 0), (1, 0), (0, 1)])
            await env.tick(ps, pe, r.getrandbits(1), mkaddr(r, idx), r.getrandbits(32))


def profile(**kw):
    p = dict(cen=.9, opm=.08, cms=.4, fdiv=[0, 0, 0, 0, 0, 1, 2, 3], ocpe=.3,
             sms=[8, 1, 1, 1, 1, 1, 1, 1], ccs=.3, bke=.2, lock=.15, tog=[.03, .1, .3],
             wrate=.1, cfgw=1.0, quad=0, arr_hi=10, wde=.4, crw=1.0, bg=.06,
             icf=[0, 0, 0, 0, 1, 1, 2, 3])
    p.update(kw)
    return p


P_PWM = profile(sms=[20, 1, 1, 1, 1, 1, 0, 0], ccs=.05, bke=.08, lock=.1, wrate=.06, cfgw=.5,
                bg=.02, fdiv=[0])
P_CAP = profile(ccs=.85, tog=[.1, .2, .4], crw=4.0, cms=.2, fdiv=[0, 0, 0, 1])
P_ENC = profile(sms=[0, 0, 0, 0, 0, 0, 5, 5], quad=1, fdiv=[0, 0, 0, 1], icf=[0, 0, 0, 1],
                wrate=.07, cfgw=.6)
P_SLV = profile(sms=[1, 3, 3, 3, 3, 3, 0, 0], fdiv=[0, 0, 1], tog=[.05, .1, .2])
P_PROT = profile(bke=.6, lock=.4, wde=.8, bg=.12, sms=[6, 1, 1, 1, 1, 1, 2, 2])
P_MIX = profile(sms=[1, 1, 1, 1, 1, 1, 1, 1], wrate=.15, cfgw=1.5, ccs=.5)
P_FLT = profile(fdiv=[0, 1, 2, 3], tog=[.02, .05, .1], icf=[0, 1, 2, 3, 4, 6, 15], ccs=.6,
                wrate=.05, cfgw=.4, crw=2.0, wde=.7)
P_CALM = profile(wrate=.03, cfgw=.3, sms=[10, 1, 1, 1, 1, 1, 1, 1], opm=.03, bke=.1, bg=.03,
                 lock=.05)


async def run_random(dut, seed, profiles, episodes, length):
    env = await mk(dut)
    r = random.Random(seed)
    for ep in range(episodes):
        p = profiles[ep % len(profiles)]
        if ep > 0 and r.random() < 0.8:
            await env.do_reset()
        await episode(env, r, p, length)


@cocotb.test()
async def test_random_pwm(dut):
    await run_random(dut, 101, [P_PWM, P_CALM], 16, 380)


@cocotb.test()
async def test_random_capture(dut):
    await run_random(dut, 202, [P_CAP], 16, 360)


@cocotb.test()
async def test_random_encoder(dut):
    await run_random(dut, 303, [P_ENC], 16, 360)


@cocotb.test()
async def test_random_slave(dut):
    await run_random(dut, 404, [P_SLV], 16, 360)


@cocotb.test()
async def test_random_protection(dut):
    await run_random(dut, 505, [P_PROT], 16, 360)


@cocotb.test()
async def test_random_mixed(dut):
    await run_random(dut, 606, [P_MIX, P_CALM, P_PWM, P_CAP, P_ENC, P_SLV, P_PROT, P_FLT], 24, 340)


@cocotb.test()
async def test_random_filter(dut):
    await run_random(dut, 707, [P_FLT], 12, 450)


@cocotb.test()
async def test_random_calm(dut):
    await run_random(dut, 808, [P_CALM, P_PWM], 12, 600)
