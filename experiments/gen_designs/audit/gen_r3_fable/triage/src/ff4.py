import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF
PAIR = (1, 0, 3, 2)
GRAY = ((0, 0), (1, 0), (1, 1), (0, 1))

OBS = ([1] * 6 + [5] * 6 + [0] * 3 + [9] * 3 + [20] * 3 + [21] * 2 + [11] * 2
       + [16, 17, 18, 19] * 2 + [3] * 2 + [2, 6, 7, 8, 10, 12, 13, 14, 15, 4, 22, 0x3FF, 100])
ALLIDX = list(range(22)) + [22, 23, 0x200, 0x3FF]
BURST_IDX = [1, 4, 5, 16, 17, 18, 19, 16, 17, 18, 19, 2, 7, 6, 0, 12, 13, 14, 15, 3, 20, 9, 30]
RATES = [0, 0.004, 0.02, 0.05, 0.15, 0.4]


# ----------------------------------------------------------------------------
# Reference model (cycle accurate, written from the specification)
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
            tsel = (self.smc >> 4) & 3
            tinv = (self.smc >> 3) & 1
            v |= (self.flt[tsel] ^ tinv) << 8
            return v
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

    def step(self, psel, pen, pwrite, paddr, pwdata, cap):
        idx = (paddr >> 2) & 0x3FF
        acc = bool(psel) and bool(pen)
        wr = acc and bool(pwrite)
        rd = acc and not bool(pwrite)
        prdata_next = self.read_value(idx)

        ctrl = self.ctrl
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

        evt = pwdata if (wr and idx == 4) else 0
        stat = self.stat
        ien = self.ien
        cnt = self.cnt
        flt = self.flt

        # ---- input conditioning
        sample = (self.fdc & ((1 << fdiv) - 1)) == 0
        n_flt = list(flt)
        n_fcnt = list(self.fcnt)
        if sample:
            for n in range(4):
                if self.syn[n] == flt[n]:
                    n_fcnt[n] = 0
                elif self.fcnt[n] >= ((self.ccmr[n] >> 16) & 0xF):
                    n_flt[n] = self.syn[n]
                    n_fcnt[n] = 0
                else:
                    n_fcnt[n] = self.fcnt[n] + 1
        n_syn = list(self.s1)
        n_s1 = [(cap >> n) & 1 for n in range(4)]
        n_fdc = (self.fdc + 1) & 7

        # ---- trigger
        trgl = flt[tsel] ^ tinv
        tprev = self.tprev
        trig_edge = (trgl == 1 and tprev == 0) or (tbe == 1 and trgl == 0 and tprev == 1)
        tmask = (1 << tps) - 1
        sw_trig = bool(evt & 0x200)
        trig_ev = (trig_edge and (self.tpc & tmask) == tmask) or sw_trig
        n_tpc = (self.tpc + 1) & 7 if trig_edge else self.tpc

        # ---- quadrature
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

        # ---- clock event
        if sms == 2:
            clk = trgl == 1
        elif sms == 5:
            clk = trig_ev
        elif sms >= 6:
            clk = estep
        else:
            clk = True

        tick = cen == 1 and clk and self.pcnt == self.psc_a
        D = edir if encmode else dirr
        ovf = tick and D == 0 and cnt == self.arr_a
        unf = tick and D == 1 and cnt == 0
        wrap = ovf or unf
        Mv = (1 - D) if (wrap and cms != 0) else D
        period_end = wrap and self.rcnt == 0
        sw_upd = bool(evt & 0x100)

        # ---- capture events
        mref = [self.ref[n] & (1 - self.ocl[n]) for n in range(4)]
        X = [0, 0, 0, 0]
        cap_ev = [False, False, False, False]
        n_evc = [0, 0, 0, 0]
        cap_restart = False
        for n in range(4):
            c = self.ccmr[n]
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
            e_r = (c >> 12) & 1
            e_f = (c >> 13) & 1
            pv = self.prev[n]
            seledge = (x == 1 and pv == 0 and e_r == 1) or (x == 0 and pv == 1 and e_f == 1)
            armed = (c & 3) == 3
            pm = (1 << ((c >> 14) & 3)) - 1
            pin = armed and seledge and (self.evc[n] & pm) == pm
            sw = ((evt >> n) & 1) == 1 and ((c >> 1) & 1) == 1
            ce = bool(pin or sw)
            cap_ev[n] = ce
            if not armed:
                n_evc[n] = 0
            elif seledge:
                n_evc[n] = (self.evc[n] + 1) & 7
            else:
                n_evc[n] = self.evc[n]
            if ce and ((c >> 22) & 1) == 1:
                cap_restart = True
        n_prev = list(X)

        restart = sw_upd or cap_restart or (trig_ev and sms in (1, 4, 7))
        update = (period_end or restart) and udis == 0
        load = update and (ldm == 0 or ldok == 1)

        # ---- watchdog
        if wds == 0:
            act = trig_edge
        elif wds == 1:
            act = qstep
        elif wds == 2:
            act = cap_ev[0] or cap_ev[1] or cap_ev[2] or cap_ev[3]
        else:
            act = tick
        timeout = sample and wde == 1 and (not act) and self.wdc == wdv
        if wde == 0 or act:
            n_wdc = 0
        elif sample:
            n_wdc = 0 if self.wdc == wdv else (self.wdc + 1) & 0x3FF
        else:
            n_wdc = self.wdc

        # ---- break
        brk_as = ((bke == 1 and flt[3] != bkp and self.blc == 0) or bool(evt & 0x400)
                  or (bkq == 1 and enc_err) or (bkw == 1 and timeout))
        bif = (stat >> 10) & 1
        if update:
            n_blc = bkb
        elif self.blc != 0:
            n_blc = self.blc - 1
        else:
            n_blc = 0
        wr_brk = wr and idx == 11
        if brk_as:
            n_moe = 0
        elif wr_brk and bif == 0:
            n_moe = (pwdata >> 3) & 1
        elif update and aoe == 1 and bif == 0 and self.rsc == 0:
            n_moe = 1
        else:
            n_moe = moe
        if brk_as:
            n_rsc = rsd
        elif update and self.rsc != 0:
            n_rsc = self.rsc - 1
        else:
            n_rsc = self.rsc

        fset = evt & 0xF
        fclr = 0
        pef = False
        if wr and idx == 1:
            fclr |= pwdata & 0x7FFF

        n_brk = brk
        if wr_brk:
            if lock == 0:
                n_brk = pwdata & 0x7FFFFF
            elif ((pwdata ^ brk) & 0x7FFFF7) != 0:
                pef = True
        n_brk = (n_brk & 0x7FFFF7) | (n_moe << 3)

        n_wdg = wdg
        if wr and idx == 21:
            if lock == 0:
                n_wdg = pwdata & 0x1FFF
            elif ((pwdata ^ wdg) & 0x1FFF) != 0:
                pef = True

        if lock < 2:
            lmask = 0
        elif lock == 2:
            lmask = 0x4
        else:
            lmask = 0x3FC

        rld = self.arr if (load and arpe == 1) else self.arr_a

        n_ccmr = list(self.ccmr)
        n_ocm_a = list(self.ocm_a)
        n_pol_a = list(self.pol_a)
        n_ccr_a = list(self.ccr_a)
        n_ref = list(self.ref)
        n_ocl = list(self.ocl)
        n_dtc = list(self.dtc)
        n_wp = list(self.wp)
        n_rp = list(self.rp)
        n_lvl = list(self.lvl)
        n_wrl = list(self.wrl)
        n_pwm = 0

        for n in range(4):
            c = self.ccmr[n]
            m = PAIR[n]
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
            old_e0 = self.ent[n][0]

            if wr_ccmr:
                if ((pwdata ^ c) & lmask) != 0:
                    pef = True
                n_ccmr[n] = (c & lmask) | (pwdata & 0x7FFFFF & (~lmask))

            if wr_ccmr and ocpe == 0 and lock != 3:
                n_ocm_a[n] = (pwdata >> 4) & 7
            elif load and ocpe == 1:
                n_ocm_a[n] = (c >> 4) & 7
            if wr_ccmr and ocpe == 0 and lock < 2:
                n_pol_a[n] = (pwdata >> 2) & 1
            elif load and ocpe == 1:
                n_pol_a[n] = (c >> 2) & 1

            if wr_ccr and ccs == 0 and ccpe == 0:
                n_ccr_a[n] = pwdata
            elif load and ccs == 0 and ccpe == 1:
                n_ccr_a[n] = old_e0

            # compare
            cv = self.ccr_a[m] if (asy == 1 and Mv == 1) else self.ccr_a[n]
            cmatch = tick and ccs == 0 and cnt == cv
            if cmatch and (cms == 0 or cms == 3 or (cms == 1 and Mv == 1) or (cms == 2 and Mv == 0)):
                fset |= 1 << n
            forced = ((evt >> (12 + n)) & 1) == 1 and ccs == 0
            refev = cmatch or forced
            ce = cap_ev[n]
            if ce:
                fset |= 1 << n

            # output reference
            r = self.ref[n]
            if ccs == 0:
                oa = self.ocm_a[n]
                if oa == 1:
                    if refev:
                        r = 1
                elif oa == 2:
                    if refev:
                        r = 0
                elif oa == 3:
                    if refev:
                        r = 1 - r
                elif oa == 4:
                    r = 0
                elif oa == 5:
                    r = 1
                elif oa >= 6:
                    pv = -1
                    if restart:
                        pv = 1 if (cms != 0 or dirr == 0) else 0
                    elif wrap and cms == 0:
                        pv = 1 - D
                    elif refev:
                        pv = Mv
                    if pv >= 0:
                        r = pv if oa == 6 else 1 - pv
            n_ref[n] = r

            # output clear latch
            if occe == 0:
                n_ocl[n] = 0
            elif trgl == 1:
                n_ocl[n] = 1
            elif update:
                n_ocl[n] = 0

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
            elif self.dtc[n] < dtg:
                n_dtc[n] = self.dtc[n] + 1
            pa = self.pol_a[n]
            if cce == 0 or ccs == 1:
                p = 0
            elif moe == 0 and self.ofc < dtg:
                p = pa
            elif moe == 0:
                p = (ois >> n) & 1
            elif out == 1 and self.dtc[n] >= dtg:
                p = 1 - pa
            else:
                p = pa
            n_pwm |= p << n

            # FIFO
            lvl = self.lvl[n]
            pop = rd_ccr and ccs == 1 and lvl != 0
            if rd_ccr and ccs == 1 and lvl <= 1:
                fclr |= 1 << n
            stored = ce and (lvl < 4 or ovw == 1)
            lost = ce and lvl == 4 and ovw == 0
            drop = ce and lvl == 4 and ovw == 1 and not pop
            if lost or drop:
                fset |= 0x10 << n
            if wr_ccr:
                if ccs == 1:
                    pef = True
                else:
                    self.ent[n][0] = pwdata
            if stored:
                w = self.wp[n]
                self.ent[n][w] = cnt
                self.etag[n][w] = X[n]
                self.wtag[n][w] = self.wrl[n]
            if ccs == 0:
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
            if wrap:
                n_wrl[n] = 1
            elif ce:
                n_wrl[n] = 0

        # ---- OFC
        if moe == 1:
            n_ofc = 0
        elif self.ofc < dtg:
            n_ofc = self.ofc + 1
        else:
            n_ofc = self.ofc

        # ---- time base
        wr_ctrl = wr and idx == 0
        if wr_ctrl:
            n_ldok = (pwdata >> 12) & 1
        elif update:
            n_ldok = 0
        else:
            n_ldok = ldok

        if wr_ctrl:
            n_cen = pwdata & 1
        elif brk_as and bkh == 1:
            n_cen = 0
        elif trig_ev and sms in (3, 4):
            n_cen = 1
        elif update and opm == 1:
            n_cen = 0
        else:
            n_cen = cen

        if wr_ctrl and cms == 0 and not encmode:
            n_dir = (pwdata >> 2) & 1
        elif estep and encmode:
            n_dir = edir
        elif restart and cms != 0:
            n_dir = 0
        elif wrap and cms != 0:
            n_dir = 1 - dirr
        else:
            n_dir = dirr

        base = (pwdata if wr_ctrl else ctrl) & 0x6FFA
        n_ctrl = base | n_cen | (n_dir << 2) | (n_ldok << 12)

        if restart:
            n_pcnt = 0
        elif clk and cen == 1:
            n_pcnt = 0 if self.pcnt == self.psc_a else (self.pcnt + 1) & 0xFFFF
        else:
            n_pcnt = self.pcnt

        n_psc_a = self.psc if load else self.psc_a
        n_psc = (pwdata & 0xFFFF) if (wr and idx == 6) else self.psc

        wr_arr = wr and idx == 7
        n_arr = (pwdata & M32) if wr_arr else self.arr
        if wr_arr and arpe == 0:
            n_arr_a = pwdata & M32
        elif load and arpe == 1:
            n_arr_a = self.arr
        else:
            n_arr_a = self.arr_a

        if restart:
            n_rcnt = self.rcr
        elif wrap:
            n_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1
        else:
            n_rcnt = self.rcnt
        n_rcr = (pwdata & 0xFF) if (wr and idx == 8) else self.rcr

        if wr and idx == 5:
            n_cnt = pwdata & M32
        elif restart:
            n_cnt = 0 if (cms != 0 or dirr == 0) else rld
        elif tick:
            if D == 0:
                if cnt == self.arr_a:
                    n_cnt = 0 if cms == 0 else (cnt - 1) & M32
                else:
                    n_cnt = (cnt + 1) & M32
            else:
                if cnt == 0:
                    n_cnt = rld if cms == 0 else 1
                else:
                    n_cnt = (cnt - 1) & M32
        else:
            n_cnt = cnt

        n_ien = (pwdata & 0x7FFF) if (wr and idx == 2) else ien
        n_smc = (pwdata & 0x7FF) if (wr and idx == 10) else smc

        # ---- flags
        if update and (period_end or urs == 0):
            fset |= 0x100
        if trig_ev:
            fset |= 0x200
        if brk_as:
            fset |= 0x400
        if enc_err:
            fset |= 0x800
        if estep and encmode and edir != dirr:
            fset |= 0x1000
        if timeout:
            fset |= 0x2000
        if pef:
            fset |= 0x4000
        n_stat = (stat & (~fclr) & 0x7FFF) | fset
        if irqm == 0:
            n_irq = 1 if (stat & ien) != 0 else 0
        else:
            n_irq = 1 if (fset & ien) != 0 else 0

        # ---- commit
        self.ctrl = n_ctrl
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
        self.s1 = n_s1
        self.syn = n_syn
        self.flt = n_flt
        self.fcnt = n_fcnt
        self.fdc = n_fdc
        self.tprev = trgl
        self.tpc = n_tpc
        self.qap = flt[0]
        self.qbp = flt[1]
        self.prev = n_prev
        self.evc = n_evc
        self.wrl = n_wrl
        self.wp = n_wp
        self.rp = n_rp
        self.lvl = n_lvl
        self.prdata = prdata_next
        self.pwm = n_pwm
        self.irq = n_irq


# ----------------------------------------------------------------------------
# Environment
# ----------------------------------------------------------------------------
class Env:
    def setup(self, dut, seed):
        self.dut = dut
        self.rng = random.Random(seed)
        self.m = Model()
        self.m.reset()
        self.last = {}
        self.sig = {
            "PSEL": dut.PSEL, "PENABLE": dut.PENABLE, "PWRITE": dut.PWRITE,
            "PADDR": dut.PADDR, "PWDATA": dut.PWDATA, "cap": dut.cap_i,
        }
        self.obs = OBS
        self.pt = [0, 0, 0, 0]
        self.quad = False
        self.qper = 2
        self.qflip = 0
        self.qglitch = 0
        self.qpos = 0
        self.qcnt = 0
        self.qdir = 1
        self.base = 0
        self.span = 10
        self.cap = 0
        self.ncyc = 0

    def check_zero(self, where):
        d = self.dut
        prd = int(d.PRDATA.value)
        pw = int(d.pwm_o.value)
        iq = int(d.IRQ.value)
        rdy = int(d.PREADY.value)
        assert prd == 0 and pw == 0 and iq == 0 and rdy == 1, (
            "reset values wrong (%s): PRDATA=%s pwm_o=%s IRQ=%d PREADY=%d" % (where, hex(prd), hex(pw), iq, rdy))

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
        self.check_zero("initial")
        dut.PRESETn.value = 1
        self.m.reset()
        self.last = {}

    async def do_reset(self):
        dut = self.dut
        r = self.rng
        if r.random() < 0.5:
            await Timer(r.randint(1, 3), "ns")
        else:
            await RisingEdge(dut.PCLK)
            await Timer(r.randint(1, 3), "ns")
        dut.PRESETn.value = 0
        await Timer(1, "ns")
        self.check_zero("async assert")
        dut.PSEL.value = 1
        dut.PENABLE.value = 1
        dut.PWRITE.value = 1
        dut.PADDR.value = r.choice([0, 2, 5, 6, 8, 10, 11, 12, 16, 21]) << 2
        dut.PWDATA.value = M32 if r.random() < 0.7 else r.getrandbits(32)
        await ClockCycles(dut.PCLK, r.randint(1, 3))
        await FallingEdge(dut.PCLK)
        self.check_zero("held in reset")
        dut.PRESETn.value = 1
        self.m.reset()
        self.last = {}

    def put(self, name, v):
        if self.last.get(name) != v:
            self.sig[name].value = v
            self.last[name] = v

    def addr(self, idx):
        a = idx << 2
        x = self.rng.random()
        if x < 0.25:
            a |= self.rng.getrandbits(2)
        if x < 0.12 or x > 0.9:
            a |= self.rng.getrandbits(20) << 12
        return a

    def obs_addr(self):
        return self.addr(self.rng.choice(self.obs))

    def next_cap(self):
        r = self.rng
        cap = self.cap
        lo = 0
        if self.quad:
            self.qcnt -= 1
            if self.qcnt <= 0:
                self.qcnt = self.qper
                if r.random() < self.qflip:
                    self.qdir = -self.qdir
                if r.random() < self.qglitch:
                    self.qpos += 2
                else:
                    self.qpos += self.qdir
                ab = GRAY[self.qpos & 3]
                cap = (cap & 0xC) | ab[0] | (ab[1] << 1)
            lo = 2
        for n in range(lo, 4):
            p = self.pt[n]
            if p and r.random() < p:
                cap ^= 1 << n
        self.cap = cap
        return cap

    def check(self, idx):
        d = self.dut
        m = self.m
        prd = int(d.PRDATA.value)
        pw = int(d.pwm_o.value)
        iq = int(d.IRQ.value)
        if prd != m.prdata or pw != m.pwm or iq != m.irq:
            raise AssertionError(
                "mismatch at cycle %d: PRDATA=%s exp %s (reg index %d); pwm_o=%s exp %s; IRQ=%d exp %d"
                % (self.ncyc, hex(prd), hex(m.prdata), idx, hex(pw), hex(m.pwm), iq, m.irq))
        if (self.ncyc & 15) == 0:
            assert int(d.PREADY.value) == 1, "PREADY must be 1"

    async def cycle(self, psel=0, pen=0, pwrite=0, paddr=None, pwdata=None):
        m = self.m
        if paddr is None:
            paddr = self.obs_addr()
        if pwdata is None:
            pwdata = self.rng.getrandbits(32)
        idx = (paddr >> 2) & 0x3FF
        if psel and pen and pwrite and idx == 11:
            lock = (m.brk >> 8) & 3
            if lock:
                pwdata = (pwdata & 0xFFFFFCFF) | (lock << 8)
        cap = self.next_cap()
        self.put("PSEL", psel)
        self.put("PENABLE", pen)
        self.put("PWRITE", pwrite)
        self.put("PADDR", paddr)
        self.put("PWDATA", pwdata)
        self.put("cap", cap)
        await FallingEdge(self.dut.PCLK)
        m.step(psel, pen, pwrite, paddr, pwdata, cap)
        self.ncyc += 1
        self.check(idx)

    async def idle(self, n):
        r = self.rng
        for _ in range(n):
            x = r.random()
            if x < 0.8:
                await self.cycle(0, 0, 0)
            elif x < 0.9:
                await self.cycle(0, 1, r.getrandbits(1))
            else:
                await self.cycle(1, 0, r.getrandbits(1))

    async def write(self, idx, data):
        a = self.addr(idx)
        if self.rng.random() < 0.6:
            await self.cycle(1, 0, 1, a, data)
        await self.cycle(1, 1, 1, a, data)

    async def read(self, idx):
        a = self.addr(idx)
        if self.rng.random() < 0.6:
            await self.cycle(1, 0, 0, a)
        await self.cycle(1, 1, 0, a)

    def val(self):
        r = self.rng
        x = r.random()
        if x < 0.75:
            return (self.base + r.randint(0, self.span + 1)) & M32
        if x < 0.85:
            return r.randint(0, 3)
        if x < 0.92:
            return M32 - r.randint(0, 3)
        return r.getrandbits(32)

    def arrval(self):
        r = self.rng
        if r.random() < 0.88:
            return (self.base + r.randint(1, self.span)) & M32
        return self.val()

    def cntval(self):
        r = self.rng
        if r.random() < 0.75:
            a = self.m.arr
            return (a - r.randint(0, min(self.span, a))) & M32
        return self.val()

    def new_rates(self, k):
        r = self.rng
        rates = k.get("rates", RATES)
        self.pt = [r.choice(rates) for _ in range(4)]
        self.quad = r.random() < k.get("quad", 0.15)
        self.qper = r.choice([1, 2, 3, 4, 6, 9])
        self.qflip = r.choice([0, 0.05, 0.3])
        self.qglitch = r.choice([0, 0.02, 0.1])

    def new_phase(self, k):
        r = self.rng
        self.base = 0
        if r.random() < k.get("base", 0.15):
            if r.random() < 0.5:
                self.base = r.getrandbits(32) & 0xFFFFFFC0
            else:
                self.base = 1 << r.randint(6, 31)
        self.span = r.choice([2, 4, 6, 10, 20, 40])
        self.new_rates(k)


# ----------------------------------------------------------------------------
# Constrained random value generators
# ----------------------------------------------------------------------------
def g_ctrl(r, k):
    v = 1 if r.random() < 0.9 else 0
    if r.random() < k.get("opm", 0.1):
        v |= 2
    if r.random() < 0.5:
        v |= 4
    if r.random() < k.get("cms", 0.4):
        v |= r.randint(1, 3) << 3
    if r.random() < 0.5:
        v |= 0x20
    if r.random() < 0.08:
        v |= 0x40
    if r.random() < 0.4:
        v |= 0x80
    if r.random() < k.get("fdiv", 0.25):
        v |= r.randint(1, 3) << 8
    if r.random() < 0.3:
        v |= 0x400
    if r.random() < 0.3:
        v |= 0x800
    if r.random() < 0.4:
        v |= 0x1000
    if r.random() < 0.4:
        v |= 0x2000
    if r.random() < 0.4:
        v |= 0x4000
    if r.random() < 0.1:
        v |= r.getrandbits(17) << 15
    return v


def g_smc(r, k):
    v = r.choice(k.get("sms", [0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7]))
    if r.random() < 0.3:
        v |= 8
    v |= r.randint(0, 3) << 4
    if r.random() < 0.3:
        v |= r.randint(1, 3) << 6
    if r.random() < 0.4:
        v |= 0x100
    v |= r.randint(0, 3) << 9
    if r.random() < 0.1:
        v |= r.getrandbits(21) << 11
    return v


def g_brk(r, k):
    v = 0
    if r.random() < k.get("bke", 0.25):
        v |= 1
    if r.random() < 0.5:
        v |= 2
    if r.random() < 0.4:
        v |= 4
    if r.random() < 0.9:
        v |= 8
    v |= r.getrandbits(4) << 4
    if r.random() < k.get("lock", 0.12):
        v |= r.randint(1, 3) << 8
    v |= r.choice([0, 0, 0, 1, 2, 3, 5, 9, 15]) << 10
    v |= r.choice([0, 0, 1, 2, 5, 15]) << 14
    v |= r.choice([0, 0, 1, 2, 3]) << 18
    if r.random() < 0.3:
        v |= 1 << 20
    if r.random() < 0.3:
        v |= 1 << 21
    if r.random() < 0.2:
        v |= 1 << 22
    if r.random() < 0.1:
        v |= r.getrandbits(9) << 23
    return v


def g_ccmr(r, k):
    v = 1 if r.random() < 0.9 else 0
    if r.random() < k.get("ccs", 0.3):
        v |= 2
    if r.random() < 0.4:
        v |= 4
    if r.random() < 0.3:
        v |= 8
    v |= r.choice([0, 1, 2, 3, 3, 4, 5, 6, 6, 6, 7, 7]) << 4
    if r.random() < 0.15:
        v |= 0x80
    if r.random() < 0.3:
        v |= r.randint(1, 3) << 8
    if r.random() < 0.4:
        v |= r.randint(1, 3) << 10
    v |= r.choice([1, 2, 3, 3, 3, 0]) << 12
    if r.random() < 0.3:
        v |= r.randint(1, 3) << 14
    if r.random() < k.get("icf", 0.2):
        v |= r.choice([1, 2, 3, 5, 15]) << 16
    if r.random() < 0.4:
        v |= 1 << 20
    if r.random() < 0.15:
        v |= 1 << 21
    if r.random() < k.get("crs", 0.1):
        v |= 1 << 22
    if r.random() < 0.1:
        v |= r.getrandbits(9) << 23
    return v


def g_wdg(r, k):
    v = 1 if r.random() < k.get("wde", 0.3) else 0
    v |= r.randint(0, 3) << 1
    v |= r.choice([0, 1, 2, 3, 5, 8, 16, 32, 37, 64, 128, 256, 512, 7, 12]) << 3
    if r.random() < 0.2:
        v |= r.getrandbits(19) << 13
    return v


def g_psc(r):
    x = r.random()
    if x < 0.5:
        return 0
    if x < 0.85:
        return r.randint(1, 4)
    v = r.choice([7, 16, 255, 256, 0x8000, 0xFFFF, 40])
    if r.random() < 0.3:
        v |= r.getrandbits(16) << 16
    return v


def g_rcr(r):
    v = r.choice([0, 0, 0, 0, 1, 1, 2, 3, 255, 16])
    if r.random() < 0.1:
        v |= r.getrandbits(24) << 8
    return v


def g_ien(r):
    x = r.random()
    if x < 0.3:
        v = 0x7FFF
    elif x < 0.6:
        v = r.getrandbits(15)
    elif x < 0.8:
        v = r.getrandbits(15) & r.getrandbits(15)
    else:
        v = 1 << r.randint(0, 14)
    if r.random() < 0.15:
        v |= r.getrandbits(17) << 15
    return v


def g_statw(r):
    x = r.random()
    if x < 0.3:
        v = 0x7FFF
    elif x < 0.6:
        v = 1 << r.randint(0, 14)
    else:
        v = r.getrandbits(15)
    if r.random() < 0.2:
        v |= r.getrandbits(17) << 15
    return v


def g_evt(r, k):
    x = r.random()
    bg = k.get("bg", 0.05)
    if x < 0.25:
        v = 1 << r.randint(0, 3)
    elif x < 0.45:
        v = 0x100
    elif x < 0.55:
        v = 0x200
    elif x < 0.55 + bg:
        v = 0x400
    elif x < 0.85:
        v = 0x1000 << r.randint(0, 3)
    else:
        v = r.getrandbits(16) & r.getrandbits(16) & 0xFBFF
    if r.random() < 0.2:
        v |= r.getrandbits(32) & 0xFFFF08F0
    return v


def g_any(env, idx, k):
    r = env.rng
    if idx == 0:
        return g_ctrl(r, k)
    if idx == 1:
        return g_statw(r)
    if idx == 2:
        return g_ien(r)
    if idx == 4:
        return g_evt(r, k)
    if idx == 5 or idx == 7 or 16 <= idx <= 19:
        return env.val()
    if idx == 6:
        return g_psc(r)
    if idx == 8:
        return g_rcr(r)
    if idx == 10:
        return g_smc(r, k)
    if idx == 11:
        return g_brk(r, k)
    if 12 <= idx <= 15:
        return g_ccmr(r, k)
    if idx == 21:
        return g_wdg(r, k)
    return r.getrandbits(32)


# ----------------------------------------------------------------------------
# Stimulus sequences
# ----------------------------------------------------------------------------
async def config(env, k):
    r = env.rng
    await env.write(10, g_smc(r, k))
    order = [0, 1, 2, 3]
    r.shuffle(order)
    for n in order:
        await env.write(12 + n, g_ccmr(r, k))
    await env.write(11, g_brk(r, k))
    await env.write(7, env.arrval())
    await env.write(6, g_psc(r))
    await env.write(8, g_rcr(r))
    for n in order:
        await env.write(16 + n, env.val())
    await env.write(2, g_ien(r))
    await env.write(21, g_wdg(r, k))
    await env.write(5, env.cntval())
    await env.write(0, g_ctrl(r, k))
    if r.random() < 0.6:
        await env.write(4, 0x100)
    if r.random() < 0.3:
        await env.write(5, env.cntval())


async def run_ops(env, ncyc, k):
    r = env.rng
    m = env.m
    end = env.ncyc + ncyc
    while env.ncyc < end:
        x = r.random()
        if x < 0.45:
            await env.idle(r.randint(1, 10))
        elif x < 0.53:
            await env.write(4, g_evt(r, k))
        elif x < 0.60:
            await env.write(1, g_statw(r))
        elif x < 0.70:
            if r.random() < 0.65:
                idx = r.choice((16, 17, 18, 19))
            else:
                idx = r.choice(ALLIDX)
            await env.read(idx)
        elif x < 0.74:
            await env.write(5, env.cntval())
        elif x < 0.78:
            await env.write(16 + r.randint(0, 3), env.val())
        elif x < 0.81:
            y = r.random()
            if y < 0.5:
                await env.write(7, env.arrval())
            elif y < 0.8:
                await env.write(6, g_psc(r))
            else:
                await env.write(8, g_rcr(r))
        elif x < 0.85:
            y = r.random()
            if y < 0.6:
                v = m.ctrl ^ (1 << r.randint(0, 14))
            elif y < 0.75:
                v = m.ctrl | 0x1000
            elif y < 0.9:
                v = m.ctrl | 1
            else:
                v = g_ctrl(r, k)
            await env.write(0, v)
        elif x < 0.88:
            n = r.randint(0, 3)
            if r.random() < 0.6:
                v = m.ccmr[n] ^ (1 << r.randint(0, 22))
            else:
                v = g_ccmr(r, k)
            await env.write(12 + n, v)
        elif x < 0.90:
            if r.random() < 0.6:
                v = m.smc ^ (1 << r.randint(0, 10))
            else:
                v = g_smc(r, k)
            await env.write(10, v)
        elif x < 0.92:
            if r.random() < 0.6:
                v = m.brk ^ (1 << r.choice([0, 1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22]))
            else:
                v = g_brk(r, k)
            await env.write(11, v)
        elif x < 0.94:
            await env.write(1, 0x400)
            await env.write(11, m.brk | 8)
        elif x < 0.95:
            await env.write(21, g_wdg(r, k))
        elif x < 0.96:
            await env.write(2, g_ien(r))
        elif x < 0.975:
            idx = r.choice(ALLIDX)
            d = r.getrandbits(32)
            if idx == 11 and r.random() < 0.9:
                d &= 0xFFFFFCFF
            await env.write(idx, d)
        elif x < 0.99:
            for _ in range(r.randint(2, 6)):
                idx = r.choice(BURST_IDX)
                w = 1 if r.random() < 0.6 else 0
                await env.cycle(1, 1, w, env.addr(idx), g_any(env, idx, k))
        else:
            env.new_rates(k)


async def phase(env, k, ncyc):
    r = env.rng
    if r.random() < k.get("rst", 0.5):
        await env.do_reset()
    env.new_phase(k)
    await config(env, k)
    await run_ops(env, ncyc, k)


async def run_profile(dut, seed, k, total):
    env = Env()
    env.setup(dut, seed)
    await env.begin()
    await env.idle(3)
    while env.ncyc < total:
        await phase(env, k, env.rng.randint(150, 600))
    await env.do_reset()
    await env.idle(5)


TOTAL = 11000

K_PWM = dict(sms=[0] * 8 + [1, 2, 3, 4, 5], ccs=0.05, cms=0.45, bke=0.1, wde=0.15, quad=0.05)
K_CAP = dict(sms=[0] * 5 + [1, 4, 5, 2], ccs=0.85, crs=0.15, rates=[0.02, 0.05, 0.15, 0.3, 0.5],
             wde=0.2, icf=0.25)
K_ENC = dict(sms=[6, 6, 7, 7, 7, 6, 0], quad=0.9, ccs=0.3, wde=0.3, bke=0.1, icf=0.1, fdiv=0.1)
K_SLV = dict(sms=[1, 2, 3, 4, 5, 5, 1, 2, 3, 4, 7], ccs=0.2, rates=[0.02, 0.05, 0.15, 0.3, 0.5],
             opm=0.3, fdiv=0.1, icf=0.15)
K_BRK = dict(sms=[0] * 6 + [1, 6, 7, 5], bke=0.6, bg=0.2, lock=0.4, ccs=0.1, wde=0.4, quad=0.3)
K_WDG = dict(wde=0.95, sms=list(range(8)), ccs=0.4, quad=0.4)
K_MIX = dict(sms=list(range(8)), ccs=0.4, quad=0.3, base=0.3)
K_FLT = dict(icf=0.8, fdiv=0.6, ccs=0.6, sms=[0, 1, 2, 5, 6, 7], rates=[0.004, 0.01, 0.03, 0.1, 0.4],
             quad=0.2)
K_BIG = dict(base=0.9, ccs=0.2, sms=[0] * 6 + [1, 4])


@cocotb.test()
async def t00_reset_and_idle(dut):
    """Reset values on every register, PREADY, idle behaviour."""
    env = Env()
    env.setup(dut, 100)
    await env.begin()
    for idx in list(range(24)) + [0x3FF, 0x155]:
        await env.cycle(0, 0, 0, idx << 2, 0)
        await env.cycle(0, 0, 0, idx << 2, 0)
    for idx in range(24):
        await env.cycle(1, 1, 0, idx << 2, 0)
    await env.idle(40)
    await env.do_reset()
    await env.idle(10)


@cocotb.test()
async def t01_register_bash(dut):
    """Write patterns to every register (and unmapped ones) and read back."""
    env = Env()
    env.setup(dut, 101)
    await env.begin()
    r = env.rng
    for rep in range(6):
        env.new_phase({})
        order = list(range(24)) + [0x3FF, 0x100, 22]
        r.shuffle(order)
        pats = [M32, None, 0, None]
        if rep % 2:
            pats = [None, M32, None, 0x55555555, 0xAAAAAAAA]
        for pat in pats:
            for idx in order:
                d = r.getrandbits(32) if pat is None else pat
                await env.cycle(1, 0, 1, idx << 2, d)
                await env.cycle(1, 1, 1, idx << 2, d)
                await env.cycle(0, 0, 0, idx << 2)
                await env.cycle(0, 0, 0, 1 << 2)
                await env.cycle(0, 0, 0, idx << 2)
            for idx in range(24):
                await env.cycle(0, 0, 0, idx << 2)
        await env.do_reset()
    await env.idle(5)


@cocotb.test()
async def t02_watchdog_and_prescaler_long(dut):
    """Watchdog counter wrap / full-width compare, long prescaler."""
    env = Env()
    env.setup(dut, 102)
    await env.begin()
    m = env.m
    env.obs = [21, 21, 21, 21, 1, 1, 5]
    await env.write(2, 0x2000)
    await env.write(21, 1 | (5 << 3))
    await env.idle(30)
    guard = 0
    while m.wdc != 4 and guard < 200:
        await env.cycle(0, 0, 0)
        guard += 1
    await env.cycle(1, 1, 1, 21 << 2, 1 | (2 << 3))
    await env.idle(1100)
    await env.write(1, 0x7FFF)
    await env.write(21, 1 | (1023 << 3))
    await env.idle(1100)
    await env.write(0, 0x2300)
    await env.write(21, 1 | (3 << 3))
    await env.idle(200)
    await env.write(21, 0)
    # long prescaler
    env.obs = [5, 5, 5, 5, 1, 0]
    await env.write(6, 300)
    await env.write(7, 2)
    await env.write(4, 0x100)
    await env.write(0, 1)
    await env.idle(1300)
    await env.write(6, 0)
    await env.idle(700)
    await env.do_reset()
    await env.idle(5)


@cocotb.test()
async def t10_pwm_a(dut):
    await run_profile(dut, 1, K_PWM, TOTAL)


@cocotb.test()
async def t11_pwm_b(dut):
    await run_profile(dut, 2, K_PWM, TOTAL)


@cocotb.test()
async def t12_capture(dut):
    await run_profile(dut, 3, K_CAP, TOTAL)


@cocotb.test()
async def t13_encoder(dut):
    await run_profile(dut, 4, K_ENC, TOTAL)


@cocotb.test()
async def t14_slave_modes(dut):
    await run_profile(dut, 5, K_SLV, TOTAL)


@cocotb.test()
async def t15_break_lock(dut):
    await run_profile(dut, 6, K_BRK, TOTAL)


@cocotb.test()
async def t16_watchdog(dut):
    await run_profile(dut, 7, K_WDG, TOTAL)


@cocotb.test()
async def t17_mixed_a(dut):
    await run_profile(dut, 8, K_MIX, TOTAL)


@cocotb.test()
async def t18_filter(dut):
    await run_profile(dut, 9, K_FLT, TOTAL)


@cocotb.test()
async def t19_big_values(dut):
    await run_profile(dut, 10, K_BIG, TOTAL)


@cocotb.test()
async def t20_mixed_b(dut):
    await run_profile(dut, 11, K_MIX, TOTAL)


@cocotb.test()
async def t21_capture_b(dut):
    await run_profile(dut, 12, K_CAP, TOTAL)
