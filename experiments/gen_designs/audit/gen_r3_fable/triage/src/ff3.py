import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF
PAIR = (1, 0, 3, 2)
GRAY = (0, 1, 3, 2)

CTRL, STAT, IEN, MIS, EVT, CNT, PSC, ARR, RCR, MON, SMC, BRK = (
    0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28, 0x2C)
CCMR0, CCR0, CAPS, WDG = 0x30, 0x40, 0x50, 0x54

OBS = [CTRL, STAT, CNT, MON, CAPS, 0x40, 0x44, 0x48, 0x4C, STAT, CNT, MIS, BRK, WDG,
       CTRL, 0x30, 0x34, 0x38, 0x3C, IEN, PSC, ARR, RCR, SMC, EVT, 0x58,
       STAT, CNT, MON, CAPS, WDG, 0x40, 0x44, 0x48, 0x4C, 0x114, CTRL, STAT, CNT,
       0x5C, MON, 0x400, CAPS, 0x804, BRK, 0xFFC, 0x60, 0x21C, 0x80]
IDLE = [(0, 0, 0), (0, 0, 0), (0, 0, 0), (0, 1, 1), (1, 0, 1), (0, 1, 0), (1, 0, 0), (0, 0, 1)]
SMALL = [0, 0, 1, 1, 2, 2, 3, 4, 5, 6, 8, 11]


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

    def readval(self, idx):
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
                v |= (self.ref[n] & (1 ^ self.ocl[n])) << (4 + n)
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

    def step(self, psel, pen, pwr, paddr, W, cap):
        idx = (paddr >> 2) & 0x3FF
        acc = bool(psel and pen)
        wr = acc and bool(pwr)
        rd = acc and not pwr
        W &= M32

        ctrl = self.ctrl
        smc = self.smc
        brk = self.brk
        wdg = self.wdg
        stat = self.stat
        ien = self.ien
        cnt = self.cnt
        arr = self.arr
        arr_a = self.arr_a
        pcnt = self.pcnt
        psc_a = self.psc_a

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

        sms = smc & 7
        tinv = (smc >> 3) & 1
        tsel = (smc >> 4) & 3
        tps = (smc >> 6) & 3
        tbe = (smc >> 8) & 1
        encm = (smc >> 9) & 3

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

        wde = wdg & 1
        wds = (wdg >> 1) & 3
        wdv = (wdg >> 3) & 0x3FF

        evt = W if (wr and idx == 4) else 0
        prdata_n = self.readval(idx)

        # ---------------- events (all from old state)
        flt = self.flt
        stick = (self.fdc & ((1 << fdiv) - 1)) == 0
        trgl = flt[tsel] ^ tinv
        tprev = self.tprev
        tedge = (trgl == 1 and tprev == 0) or (tbe == 1 and trgl == 0 and tprev == 1)
        tmask = (1 << tps) - 1
        trig_ev = (tedge and (self.tpc & tmask) == tmask) or ((evt >> 9) & 1) == 1

        a = flt[0]
        b = flt[1]
        ca = a != self.qap
        cb = b != self.qbp
        qstep = ca != cb
        qdir = 1 if ((ca and a == b) or (cb and a != b)) else 0
        qerr = ca and cb
        if encm == 0:
            estep = qstep
            edir = qdir
        elif encm == 1:
            estep = qstep and ca
            edir = qdir
        elif encm == 2:
            estep = qstep and cb
            edir = qdir
        else:
            estep = (a == 1 and self.qap == 0)
            edir = b
        encmode = sms >= 6
        enc_err = qerr and encmode and encm != 3

        mref = [self.ref[n] & (1 ^ self.ocl[n]) for n in range(4)]
        ccs = [(c >> 1) & 1 for c in self.ccmr]
        xs = []
        seledge = []
        armedl = []
        capev = []
        for n in range(4):
            cc = self.ccmr[n]
            m_ = PAIR[n]
            ics = (cc >> 10) & 3
            if ics == 0:
                x = flt[n]
            elif ics == 1:
                x = flt[m_]
            elif ics == 2:
                x = trgl
            else:
                x = mref[m_]
            pv = self.prev[n]
            sel = (x == 1 and pv == 0 and ((cc >> 12) & 1) == 1) or \
                  (x == 0 and pv == 1 and ((cc >> 13) & 1) == 1)
            armed = (cc & 3) == 3
            pm = (1 << ((cc >> 14) & 3)) - 1
            pin = armed and sel and (self.evc[n] & pm) == pm
            sw = ((evt >> n) & 1) == 1 and ccs[n] == 1
            xs.append(x)
            seledge.append(sel)
            armedl.append(armed)
            capev.append(pin or sw)
        cap_rst = False
        anycap = False
        for n in range(4):
            if capev[n]:
                anycap = True
                if (self.ccmr[n] >> 22) & 1:
                    cap_rst = True

        if sms == 2:
            clk = trgl == 1
        elif sms == 5:
            clk = trig_ev
        elif sms >= 6:
            clk = estep
        else:
            clk = True
        tick = cen == 1 and clk and pcnt == psc_a
        D = edir if encmode else dir_
        ovf = tick and D == 0 and cnt == arr_a
        unf = tick and D == 1 and cnt == 0
        wrap = ovf or unf
        Mv = (1 ^ D) if (wrap and cms != 0) else D
        pend = wrap and self.rcnt == 0
        sw_upd = ((evt >> 8) & 1) == 1
        restart = sw_upd or cap_rst or (trig_ev and sms in (1, 4, 7))
        upd = (pend or restart) and udis == 0
        load = upd and (ldm == 0 or ldok == 1)

        if wds == 0:
            act = tedge
        elif wds == 1:
            act = qstep
        elif wds == 2:
            act = anycap
        else:
            act = tick
        wd_to = stick and wde == 1 and (not act) and self.wdc == wdv
        brk_as = (bke == 1 and flt[3] != bkp and self.blc == 0) or ((evt >> 10) & 1) == 1 \
            or (bkq == 1 and enc_err) or (bkw == 1 and wd_to)

        cmatch = []
        forced = []
        for n in range(4):
            cc = self.ccmr[n]
            if ((cc >> 7) & 1) == 1 and Mv == 1:
                cv = self.ccr_a[PAIR[n]]
            else:
                cv = self.ccr_a[n]
            cmatch.append(tick and ccs[n] == 0 and cnt == cv)
            forced.append(((evt >> (12 + n)) & 1) == 1 and ccs[n] == 0)
        ccf_cond = cms == 0 or cms == 3 or (cms == 1 and Mv == 1) or (cms == 2 and Mv == 0)

        # ---------------- next state
        setm = 0
        clr = (W & 0x7FFF) if (wr and idx == 1) else 0
        pef = False

        s1_n = [(cap >> n) & 1 for n in range(4)]
        syn_n = list(self.s1)
        flt_n = list(flt)
        fcnt_n = list(self.fcnt)
        if stick:
            for n in range(4):
                if self.syn[n] == flt[n]:
                    fcnt_n[n] = 0
                elif self.fcnt[n] >= ((self.ccmr[n] >> 16) & 15):
                    flt_n[n] = self.syn[n]
                    fcnt_n[n] = 0
                else:
                    fcnt_n[n] = self.fcnt[n] + 1
        fdc_n = (self.fdc + 1) & 7
        tpc_n = ((self.tpc + 1) & 7) if tedge else self.tpc

        wr_ctrl = wr and idx == 0
        ctrl_n = ctrl
        if wr_ctrl:
            ctrl_n = (W & 0x7FFB) | (ctrl & 4)
        if wr_ctrl and cms == 0 and not encmode:
            d_n = (W >> 2) & 1
        elif estep and encmode:
            d_n = edir
        elif restart and cms != 0:
            d_n = 0
        elif wrap and cms != 0:
            d_n = 1 ^ dir_
        else:
            d_n = dir_
        if wr_ctrl:
            c_n = W & 1
        elif brk_as and bkh == 1:
            c_n = 0
        elif trig_ev and sms in (3, 4):
            c_n = 1
        elif upd and opm == 1:
            c_n = 0
        else:
            c_n = cen
        if wr_ctrl:
            l_n = (W >> 12) & 1
        elif upd:
            l_n = 0
        else:
            l_n = ldok
        ctrl_n = (ctrl_n & 0x6FFA) | c_n | (d_n << 2) | (l_n << 12)

        if restart:
            pcnt_n = 0
        elif clk and cen == 1:
            pcnt_n = 0 if pcnt == psc_a else ((pcnt + 1) & 0xFFFF)
        else:
            pcnt_n = pcnt
        psc_a_n = self.psc if load else psc_a
        psc_n = (W & 0xFFFF) if (wr and idx == 6) else self.psc
        wr_arr = wr and idx == 7
        arr_n = W if wr_arr else arr
        if wr_arr and arpe == 0:
            arr_a_n = W
        elif load and arpe == 1:
            arr_a_n = arr
        else:
            arr_a_n = arr_a
        rld = arr if (load and arpe == 1) else arr_a
        rcnt = self.rcnt
        if restart:
            rcnt_n = self.rcr
        elif wrap:
            rcnt_n = self.rcr if rcnt == 0 else rcnt - 1
        else:
            rcnt_n = rcnt
        rcr_n = (W & 0xFF) if (wr and idx == 8) else self.rcr

        if wr and idx == 5:
            cnt_n = W
        elif restart:
            cnt_n = 0 if (cms != 0 or dir_ == 0) else rld
        elif tick:
            if D == 0:
                if cnt == arr_a:
                    cnt_n = 0 if cms == 0 else ((cnt - 1) & M32)
                else:
                    cnt_n = (cnt + 1) & M32
            else:
                if cnt == 0:
                    cnt_n = rld if cms == 0 else 1
                else:
                    cnt_n = (cnt - 1) & M32
        else:
            cnt_n = cnt

        ccmr_n = list(self.ccmr)
        ocm_a_n = list(self.ocm_a)
        pol_a_n = list(self.pol_a)
        ccr_a_n = list(self.ccr_a)
        ref_n = list(self.ref)
        ocl_n = list(self.ocl)
        dtc_n = list(self.dtc)
        prev_n = list(xs)
        evc_n = list(self.evc)
        wrl_n = list(self.wrl)
        wp_n = list(self.wp)
        rp_n = list(self.rp)
        lvl_n = list(self.lvl)
        pwm_n = 0
        entw = []
        ofc = self.ofc

        for n in range(4):
            cc = self.ccmr[n]
            m_ = PAIR[n]
            cs = ccs[n]
            wr_ccmr = wr and idx == 12 + n
            wr_ccr = wr and idx == 16 + n
            rd_ccr = rd and idx == 16 + n
            if wr_ccmr:
                if lock < 2:
                    mask = 0
                elif lock == 2:
                    mask = 0x4
                else:
                    mask = 0x3FC
                if (W ^ cc) & mask:
                    pef = True
                ccmr_n[n] = ((W & (M32 ^ mask)) | (cc & mask)) & 0x7FFFFF
            if wr_ccmr and ocpe == 0 and lock != 3:
                ocm_a_n[n] = (W >> 4) & 7
            elif load and ocpe == 1:
                ocm_a_n[n] = (cc >> 4) & 7
            if wr_ccmr and ocpe == 0 and lock < 2:
                pol_a_n[n] = (W >> 2) & 1
            elif load and ocpe == 1:
                pol_a_n[n] = (cc >> 2) & 1

            ccpe = (cc >> 3) & 1
            if wr_ccr:
                if cs == 1:
                    pef = True
                else:
                    entw.append((n, 0, W, None, None))
            if wr_ccr and cs == 0 and ccpe == 0:
                ccr_a_n[n] = W
            elif load and cs == 0 and ccpe == 1:
                ccr_a_n[n] = self.ent[n][0]

            r_ = self.ref[n]
            if cs == 0:
                oc = self.ocm_a[n]
                refev = cmatch[n] or forced[n]
                if oc == 1:
                    if refev:
                        r_ = 1
                elif oc == 2:
                    if refev:
                        r_ = 0
                elif oc == 3:
                    if refev:
                        r_ ^= 1
                elif oc == 4:
                    r_ = 0
                elif oc == 5:
                    r_ = 1
                elif oc >= 6:
                    pvv = None
                    if restart:
                        pvv = 1 if (cms != 0 or dir_ == 0) else 0
                    elif wrap and cms == 0:
                        pvv = 1 ^ D
                    elif refev:
                        pvv = Mv
                    if pvv is not None:
                        r_ = pvv if oc == 6 else (1 ^ pvv)
            ref_n[n] = r_

            if ((cc >> 21) & 1) == 0:
                ocl_n[n] = 0
            elif trgl == 1:
                ocl_n[n] = 1
            elif upd:
                ocl_n[n] = 0

            ocx = (cc >> 8) & 3
            if ocx == 0:
                out = mref[n]
            elif ocx == 1:
                out = mref[n] & mref[m_]
            elif ocx == 2:
                out = mref[n] | mref[m_]
            else:
                out = 1 ^ mref[m_]
            dtc = self.dtc[n]
            if out == 0:
                dtc_n[n] = 0
            elif dtc < dtg:
                dtc_n[n] = dtc + 1
            pa = self.pol_a[n]
            if (cc & 1) == 0 or cs == 1:
                pb = 0
            elif moe == 0 and ofc < dtg:
                pb = pa
            elif moe == 0:
                pb = (ois >> n) & 1
            elif out == 1 and dtc >= dtg:
                pb = 1 ^ pa
            else:
                pb = pa
            pwm_n |= pb << n

            if not armedl[n]:
                evc_n[n] = 0
            elif seledge[n]:
                evc_n[n] = (self.evc[n] + 1) & 7
            if wrap:
                wrl_n[n] = 1
            elif capev[n]:
                wrl_n[n] = 0
            lvl = self.lvl[n]
            wp = self.wp[n]
            rp = self.rp[n]
            ovw = (cc >> 20) & 1
            pop = rd_ccr and cs == 1 and lvl != 0
            if rd_ccr and cs == 1 and lvl <= 1:
                clr |= 1 << n
            stored = capev[n] and (lvl < 4 or ovw == 1)
            lost = capev[n] and lvl == 4 and ovw == 0
            drop = capev[n] and lvl == 4 and ovw == 1 and not pop
            if stored:
                entw.append((n, wp, cnt, xs[n], self.wrl[n]))
            if lost or drop:
                setm |= 1 << (4 + n)
            if cs == 0:
                wp_n[n] = 0
                rp_n[n] = 0
                lvl_n[n] = 0
            else:
                if stored:
                    wp_n[n] = (wp + 1) & 3
                if pop or drop:
                    rp_n[n] = (rp + 1) & 3
                if stored and lvl < 4 and not pop:
                    lvl_n[n] = lvl + 1
                elif pop and not stored:
                    lvl_n[n] = lvl - 1
            if (cmatch[n] and ccf_cond) or capev[n] or ((evt >> n) & 1) == 1:
                setm |= 1 << n

        if moe == 1:
            ofc_n = 0
        elif ofc < dtg:
            ofc_n = ofc + 1
        else:
            ofc_n = ofc

        blc = self.blc
        if upd:
            blc_n = bkb
        elif blc != 0:
            blc_n = blc - 1
        else:
            blc_n = blc
        rsc = self.rsc
        if brk_as:
            rsc_n = rsd
        elif upd and rsc != 0:
            rsc_n = rsc - 1
        else:
            rsc_n = rsc

        wr_brk = wr and idx == 11
        brk_n = brk
        if wr_brk:
            if lock == 0:
                brk_n = (W & 0x7FFFF7) | (brk & 8)
            elif (W ^ brk) & 0x7FFFF7:
                pef = True
        bif = (stat >> 10) & 1
        if brk_as:
            moe_n = 0
        elif wr_brk and bif == 0:
            moe_n = (W >> 3) & 1
        elif upd and aoe == 1 and bif == 0 and rsc == 0:
            moe_n = 1
        else:
            moe_n = moe
        brk_n = (brk_n & 0x7FFFF7) | (moe_n << 3)

        wdg_n = wdg
        if wr and idx == 21:
            if lock == 0:
                wdg_n = W & 0x1FFF
            elif (W ^ wdg) & 0x1FFF:
                pef = True
        wdc = self.wdc
        if wde == 0 or act:
            wdc_n = 0
        elif stick:
            wdc_n = 0 if wdc == wdv else ((wdc + 1) & 0x3FF)
        else:
            wdc_n = wdc

        smc_n = (W & 0x7FF) if (wr and idx == 10) else smc
        ien_n = (W & 0x7FFF) if (wr and idx == 2) else ien

        if upd and (pend or urs == 0):
            setm |= 1 << 8
        if trig_ev:
            setm |= 1 << 9
        if brk_as:
            setm |= 1 << 10
        if enc_err:
            setm |= 1 << 11
        if estep and encmode and edir != dir_:
            setm |= 1 << 12
        if wd_to:
            setm |= 1 << 13
        if pef:
            setm |= 1 << 14
        stat_n = (stat & (0x7FFF ^ clr)) | setm
        if irqm == 0:
            irq_n = 1 if (stat & ien) != 0 else 0
        else:
            irq_n = 1 if (setm & ien) != 0 else 0

        # ---------------- commit
        self.ctrl = ctrl_n
        self.stat = stat_n
        self.ien = ien_n
        self.cnt = cnt_n
        self.psc = psc_n
        self.arr = arr_n
        self.rcr = rcr_n
        self.smc = smc_n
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
        self.qap = a
        self.qbp = b
        self.prev = prev_n
        self.evc = evc_n
        self.wrl = wrl_n
        for (n, i, val, et, wt) in entw:
            self.ent[n][i] = val
            if et is not None:
                self.etag[n][i] = et
                self.wtag[n][i] = wt
        self.wp = wp_n
        self.rp = rp_n
        self.lvl = lvl_n
        self.prdata = prdata_n
        self.pwm = pwm_n
        self.irq = irq_n


class Env:
    def __init__(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.r = random.Random(seed)
        self.cap = 0
        self.capd = None
        self.last = None
        self.n = 0
        self.oi = 0
        self.manual = True
        self.pinp = [0.0] * 4
        self.quad = False
        self.qph = 0
        self.qdir = 1
        self.qcnt = 0
        self.qper = 3
        self.p = None
        self.what = "start"

    def drive(self, psel, pen, pwr, addr, data):
        d = self.dut
        l = self.last
        if l is None or l[0] != psel:
            d.PSEL.value = psel
        if l is None or l[1] != pen:
            d.PENABLE.value = pen
        if l is None or l[2] != pwr:
            d.PWRITE.value = pwr
        if l is None or l[3] != addr:
            d.PADDR.value = addr
        if l is None or l[4] != data:
            d.PWDATA.value = data
        self.last = (psel, pen, pwr, addr, data)
        if self.capd != self.cap:
            d.cap_i.value = self.cap
            self.capd = self.cap

    def check(self):
        d = self.dut
        m = self.m
        pr = int(d.PRDATA.value)
        pw = int(d.pwm_o.value)
        iq = int(d.IRQ.value)
        rdy = int(d.PREADY.value)
        assert rdy == 1, "PREADY not 1 at cycle " + str(self.n)
        assert pr == m.prdata, ("PRDATA mismatch cycle " + str(self.n) + " got " + hex(pr)
                                + " exp " + hex(m.prdata) + " after " + self.what)
        assert pw == m.pwm, ("pwm_o mismatch cycle " + str(self.n) + " got " + hex(pw)
                             + " exp " + hex(m.pwm) + " after " + self.what)
        assert iq == m.irq, ("IRQ mismatch cycle " + str(self.n) + " got " + str(iq)
                             + " exp " + str(m.irq) + " after " + self.what)

    def pin_step(self):
        if self.manual:
            return
        r = self.r
        c = self.cap
        lo = 0
        if self.quad:
            lo = 2
            self.qcnt += 1
            if self.qcnt >= self.qper:
                self.qcnt = 0
                x = r.random()
                if x < 0.04:
                    c ^= 3
                    self.qph ^= 2
                elif x < 0.12:
                    self.qdir = -self.qdir
                elif x < 0.18:
                    pass
                else:
                    self.qph = (self.qph + self.qdir) & 3
                    c = (c & 0xC) | GRAY[self.qph]
        for n in range(lo, 4):
            if r.random() < self.pinp[n]:
                c ^= 1 << n
        self.cap = c

    async def cycle(self, psel, pen, pwr, off, data):
        self.pin_step()
        r = self.r
        addr = off | (r.getrandbits(20) << 12) | r.getrandbits(2)
        self.drive(psel, pen, pwr, addr, data)
        await FallingEdge(self.dut.PCLK)
        self.m.step(psel, pen, pwr, addr, data, self.cap)
        self.n += 1
        self.what = ("psel=" + str(psel) + " pen=" + str(pen) + " pwr=" + str(pwr)
                     + " off=" + hex(off) + " data=" + hex(data) + " cap=" + hex(self.cap))
        self.check()

    async def idle(self, n=1, focus=None):
        r = self.r
        for _ in range(n):
            if focus is None:
                a = OBS[self.oi]
                self.oi = (self.oi + 1) % len(OBS)
            else:
                a = focus
            psel, pen, pwr = r.choice(IDLE)
            await self.cycle(psel, pen, pwr, a, r.getrandbits(32))

    async def access(self, pwr, off, data, setup=None, hold=0):
        if setup is None:
            setup = self.r.random() < 0.5
        if setup:
            await self.cycle(1, 0, pwr, off, data)
        await self.cycle(1, 1, pwr, off, data)
        for _ in range(hold):
            await self.cycle(1, 1, pwr, off, data)

    async def write(self, off, data, setup=None, hold=0):
        await self.access(1, off, data & M32, setup, hold)

    async def read(self, off, setup=None, hold=0):
        await self.access(0, off, self.r.getrandbits(32), setup, hold)

    async def reset_mid(self, high=False):
        d = self.dut
        if high:
            await RisingEdge(d.PCLK)
            await Timer(2, "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.what = "async reset"
        self.check()
        self.cap = 0
        self.qph = 0
        self.drive(1, 1, 1, ARR, 0x1234)
        await ClockCycles(d.PCLK, 2)
        self.check()
        self.drive(1, 1, 1, CTRL, 0x7FFF)
        await ClockCycles(d.PCLK, 1)
        await FallingEdge(d.PCLK)
        self.check()
        d.PRESETn.value = 1


async def setup(dut, seed):
    env = Env(dut, seed)
    cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
    env.drive(0, 0, 0, 0, 0)
    dut.PRESETn.value = 0
    await ClockCycles(dut.PCLK, 2)
    await FallingEdge(dut.PCLK)
    env.what = "initial reset"
    env.check()
    dut.PRESETn.value = 1
    return env


# ------------------------------------------------------------------ random generation

def g_small(env):
    return (env.p["base"] + env.r.choice(SMALL)) & M32


def gen(env, off, init=False):
    r = env.r
    p = env.p
    if off == CTRL:
        v = 1 if r.random() < 0.9 else 0
        if r.random() < 0.12:
            v |= 2
        v |= r.getrandbits(1) << 2
        if r.random() < 0.5:
            v |= r.randrange(4) << 3
        v |= r.getrandbits(1) << 5
        if r.random() < 0.08:
            v |= 1 << 6
        v |= r.getrandbits(1) << 7
        if r.random() < 0.2:
            v |= r.randrange(4) << 8
        if r.random() < 0.3:
            v |= 1 << 10
        if r.random() < 0.25:
            v |= 1 << 11
        v |= r.getrandbits(3) << 12
        v |= r.getrandbits(17) << 15
        return v
    if off == STAT:
        if r.random() < 0.4:
            return 0x7FFF | (r.getrandbits(17) << 15)
        return r.getrandbits(32)
    if off == IEN:
        x = r.random()
        if x < 0.15:
            return 0
        if x < 0.35:
            return 0x7FFF
        if x < 0.6:
            return 1 << r.randrange(15)
        return r.getrandbits(32)
    if off == EVT:
        v = 0
        for b in (0, 1, 2, 3, 12, 13, 14, 15):
            if r.random() < 0.25:
                v |= 1 << b
        if r.random() < 0.2:
            v |= 1 << 8
        if r.random() < 0.25:
            v |= 1 << 9
        if r.random() < 0.07:
            v |= 1 << 10
        v |= (r.getrandbits(4) << 4) | (r.getrandbits(1) << 11) | (r.getrandbits(16) << 16)
        return v
    if off == CNT:
        if r.random() < 0.06:
            return r.choice([M32, M32 - 1, 0x80000000, r.getrandbits(32)])
        return g_small(env)
    if off == PSC:
        return r.choice([0, 0, 0, 1, 1, 2, 3, 5]) | (r.getrandbits(16) << 16)
    if off == ARR:
        if r.random() < 0.05:
            return M32
        return g_small(env)
    if off == RCR:
        return r.choice([0, 0, 0, 1, 2, 3]) | (r.getrandbits(24) << 8)
    if off == SMC:
        v = r.choices(range(8), weights=p["sms"])[0]
        v |= r.getrandbits(1) << 3
        v |= r.randrange(4) << 4
        if r.random() < 0.4:
            v |= r.randrange(4) << 6
        v |= r.getrandbits(1) << 8
        v |= r.randrange(4) << 9
        v |= r.getrandbits(21) << 11
        return v
    if off == BRK:
        v = 1 if r.random() < p["bke"] else 0
        v |= r.getrandbits(1) << 1
        v |= r.getrandbits(1) << 2
        if r.random() < 0.8:
            v |= 8
        v |= r.getrandbits(4) << 4
        if r.random() < (0.04 if init else p["lock"]):
            v |= r.randrange(1, 4) << 8
        v |= r.choice([0, 0, 0, 1, 2, 3, 5, 15]) << 10
        v |= r.choice([0, 0, 1, 2, 4, 9, 15]) << 14
        if r.random() < 0.5:
            v |= r.randrange(4) << 18
        if r.random() < 0.3:
            v |= 1 << 20
        if r.random() < 0.3:
            v |= 1 << 21
        if r.random() < 0.25:
            v |= 1 << 22
        v |= r.getrandbits(9) << 23
        return v
    if CCMR0 <= off < CCMR0 + 16:
        v = 1 if r.random() < 0.85 else 0
        if r.random() < p["cap"]:
            v |= 2
        v |= r.getrandbits(1) << 2
        if r.random() < 0.4:
            v |= 8
        v |= r.choice([0, 1, 2, 3, 3, 4, 5, 6, 6, 6, 7, 7]) << 4
        if r.random() < 0.2:
            v |= 1 << 7
        if r.random() < 0.4:
            v |= r.randrange(4) << 8
        if r.random() < 0.4:
            v |= r.randrange(4) << 10
        v |= r.choice([0, 1, 1, 2, 3, 3, 3]) << 12
        if r.random() < 0.4:
            v |= r.randrange(4) << 14
        v |= r.choice([0, 0, 0, 0, 1, 2, 3, 7, 15]) << 16
        v |= r.getrandbits(1) << 20
        if r.random() < 0.2:
            v |= 1 << 21
        if r.random() < 0.15:
            v |= 1 << 22
        v |= r.getrandbits(9) << 23
        return v
    if CCR0 <= off < CCR0 + 16:
        return g_small(env)
    if off == WDG:
        v = 1 if r.random() < p["wde"] else 0
        v |= r.randrange(4) << 1
        v |= r.choice([0, 1, 2, 3, 5, 9, 20, 40]) << 3
        v |= r.getrandbits(19) << 13
        return v
    return r.getrandbits(32)


OPS = ["rccr", "stat", "evt", "ccr", "cnt", "arr", "psc", "rcr", "ctrl", "smc", "brk",
       "ccmr", "wdg", "ien", "unm", "ro", "rd"]
OPW = [16, 10, 12, 10, 3, 4, 2, 2, 4, 2, 3, 5, 2, 3, 1, 1, 2]
ALLREGS = [CTRL, STAT, IEN, MIS, EVT, CNT, PSC, ARR, RCR, MON, SMC, BRK,
           0x30, 0x34, 0x38, 0x3C, 0x40, 0x44, 0x48, 0x4C, CAPS, WDG]
UNM = [0x58, 0x5C, 0x60, 0x7C, 0x80, 0x100, 0x114, 0x200, 0x404, 0x800, 0xFFC, 0x12C,
       0x240, 0x430, 0x81C, 0x454, 0x94]


async def random_op(env):
    r = env.r
    op = r.choices(OPS, weights=OPW)[0]
    hold = 1 if r.random() < 0.08 else 0
    if op == "rccr":
        await env.read(CCR0 + 4 * r.randrange(4), hold=hold)
    elif op == "rd":
        await env.read(r.choice(ALLREGS), hold=hold)
    elif op == "unm":
        await env.write(r.choice(UNM), r.getrandbits(32), hold=hold)
    elif op == "ro":
        await env.write(r.choice([MIS, MON, CAPS]), r.getrandbits(32), hold=hold)
    else:
        if op == "stat":
            off = STAT
        elif op == "evt":
            off = EVT
        elif op == "ccr":
            off = CCR0 + 4 * r.randrange(4)
        elif op == "cnt":
            off = CNT
        elif op == "arr":
            off = ARR
        elif op == "psc":
            off = PSC
        elif op == "rcr":
            off = RCR
        elif op == "ctrl":
            off = CTRL
        elif op == "smc":
            off = SMC
        elif op == "brk":
            off = BRK
        elif op == "ccmr":
            off = CCMR0 + 4 * r.randrange(4)
        elif op == "wdg":
            off = WDG
        else:
            off = IEN
        await env.write(off, gen(env, off), hold=hold)


PROFILES = {
    "pwm": {"cap": 0.05, "sms": [10, 1, 1, 1, 1, 1, 0, 0], "quad": 0.0, "bke": 0.15,
            "wde": 0.1, "lock": 0.1, "rate": 0.3},
    "cap": {"cap": 0.85, "sms": [6, 1, 1, 1, 1, 1, 1, 1], "quad": 0.2, "bke": 0.1,
            "wde": 0.2, "lock": 0.05, "rate": 0.4},
    "enc": {"cap": 0.3, "sms": [0, 0, 0, 0, 0, 0, 1, 1], "quad": 0.9, "bke": 0.15,
            "wde": 0.3, "lock": 0.05, "rate": 0.25},
    "slave": {"cap": 0.3, "sms": [0, 2, 2, 2, 2, 2, 0, 1], "quad": 0.2, "bke": 0.1,
              "wde": 0.2, "lock": 0.05, "rate": 0.3},
    "brk": {"cap": 0.1, "sms": [5, 1, 1, 1, 1, 1, 1, 1], "quad": 0.2, "bke": 0.8,
            "wde": 0.5, "lock": 0.3, "rate": 0.35},
    "mix": {"cap": 0.5, "sms": [1, 1, 1, 1, 1, 1, 1, 1], "quad": 0.4, "bke": 0.3,
            "wde": 0.3, "lock": 0.1, "rate": 0.4},
}


async def segment(env, prof, ncyc, do_reset):
    r = env.r
    if do_reset:
        await env.reset_mid(high=r.random() < 0.3)
    p = dict(PROFILES[prof])
    if r.random() < 0.75:
        p["base"] = 0
    else:
        p["base"] = r.choice([0xFFFFFFF8, 0x7FFFFFFC, 0x7FFFFFFD, 0xFFFC, r.getrandbits(32),
                              0xFFFFFFF4, 0x00FFFFFE])
    env.p = p
    env.manual = False
    env.quad = r.random() < p["quad"]
    env.qper = r.randrange(2, 7)
    env.qcnt = 0
    env.qph = GRAY.index(env.cap & 3)
    env.pinp = [r.choice([0.0, 0.02, 0.05, 0.1, 0.15, 0.3, 0.5]) for _ in range(4)]
    regs = [IEN, CNT, PSC, ARR, RCR, SMC, BRK, 0x30, 0x34, 0x38, 0x3C,
            0x40, 0x44, 0x48, 0x4C, WDG, CTRL]
    r.shuffle(regs)
    for off in regs:
        await env.write(off, gen(env, off, init=True))
    if r.random() < 0.5:
        await env.write(EVT, 0x100)
    end = env.n + ncyc
    rate = p["rate"]
    while env.n < end:
        if r.random() < rate:
            await random_op(env)
        else:
            await env.idle(1)


async def run_profile(dut, prof, seed, nseg=26, ncyc=450):
    env = await setup(dut, seed)
    for i in range(nseg):
        await segment(env, prof, ncyc, do_reset=(i > 0 and env.r.random() < 0.85))


# ------------------------------------------------------------------ tests

@cocotb.test()
async def t_reset_values(dut):
    env = await setup(dut, 101)
    await env.idle(2 * len(OBS))
    for off in ALLREGS + UNM:
        await env.idle(1, focus=off)
    env.cap = 0xF
    await env.idle(12, focus=MON)
    env.cap = 0x5
    await env.idle(12, focus=MON)
    for off in ALLREGS:
        await env.read(off)
    await env.idle(len(OBS))


@cocotb.test()
async def t_walk_bits(dut):
    env = await setup(dut, 102)
    for off in ALLREGS:
        if off == BRK:
            continue
        for bit in range(32):
            await env.write(off, 1 << bit, setup=False)
            await env.idle(2, focus=off)
        await env.write(off, M32)
        await env.idle(2, focus=off)
        await env.write(off, 0)
        await env.idle(2, focus=off)
    await env.idle(len(OBS))
    await env.reset_mid()
    for bit in range(32):
        if bit in (8, 9):
            continue
        await env.write(BRK, 1 << bit, setup=False)
        await env.idle(2, focus=BRK)
    await env.write(BRK, 0xFFFFFCFF)
    await env.idle(3, focus=BRK)
    await env.write(BRK, 0)
    await env.idle(3, focus=BRK)
    for lk in (1, 2, 3):
        await env.write(BRK, (lk << 8) | 0x8)
        await env.idle(2, focus=BRK)
        for n in range(4):
            await env.write(CCMR0 + 4 * n, 0x7FFFFF)
            await env.idle(2, focus=CCMR0 + 4 * n)
        await env.write(WDG, 0x1FFF)
        await env.write(BRK, 0x7FFFFF)
        await env.idle(2, focus=BRK)
        await env.idle(2, focus=STAT)
        await env.write(STAT, 0x7FFF)
        await env.write(BRK, lk << 8)
        await env.write(WDG, 0)
        await env.idle(len(OBS))
        await env.reset_mid()
    await env.idle(len(OBS))


@cocotb.test()
async def t_counter_wide(dut):
    env = await setup(dut, 103)
    await env.write(CTRL, 1)
    for k in range(33):
        await env.write(CNT, ((1 << k) - 1) & M32, setup=False)
        await env.idle(3, focus=CNT)
    await env.write(CTRL, 5)
    for k in range(32):
        await env.write(CNT, 1 << k, setup=False)
        await env.idle(3, focus=CNT)
    await env.write(CNT, 1)
    await env.idle(4, focus=CNT)
    await env.write(CTRL, 1)
    for k in range(2, 32):
        await env.write(ARR, 3 | (1 << k), setup=False)
        await env.write(CNT, 2, setup=False)
        await env.idle(4, focus=CNT)
    await env.write(ARR, 3)
    for k in range(2, 32):
        await env.write(CNT, 3 | (1 << k), setup=False)
        await env.idle(3, focus=CNT)
    await env.write(CNT, 0)
    await env.write(CCMR0, 0x31)
    await env.write(BRK, 8)
    for k in range(32):
        await env.write(CCR0, 2 ^ (1 << k), setup=False)
        await env.write(STAT, 0x7FFF, setup=False)
        await env.idle(7, focus=STAT)
    # center-aligned with wide values, UIF remap
    for cms in (1, 2, 3):
        await env.write(CTRL, 0)
        await env.write(CTRL, 1 | (cms << 3) | (1 << 14))
        await env.write(ARR, 0x80000003)
        await env.write(CCR0, 0x80000001)
        await env.write(CCR1 if False else CCR0 + 4, 0x80000002)
        await env.write(CCMR0, 0x61 | (1 << 7))
        await env.write(CCMR0 + 4, 0x71)
        await env.write(CNT, 0x7FFFFFFE)
        await env.write(STAT, 0x7FFF)
        await env.idle(30)
        await env.write(CNT, 2)
        await env.idle(20)
        await env.write(ARR, 0)
        await env.idle(12, focus=CNT)
        await env.write(CNT, 0)
        await env.idle(12, focus=CNT)


@cocotb.test()
async def t_prescaler_rcr(dut):
    env = await setup(dut, 104)
    await env.write(CTRL, 1)
    for k in range(1, 16):
        await env.write(PSC, (1 << k) | 1, setup=False)
        await env.write(EVT, 0x100, setup=False)
        await env.idle(6, focus=CNT)
    await env.write(PSC, 0x100)
    await env.write(EVT, 0x100)
    await env.idle(540)
    await env.write(PSC, 0x3FF)
    await env.write(EVT, 0x100)
    await env.idle(2070)
    await env.write(PSC, 0)
    await env.write(EVT, 0x100)
    await env.write(ARR, 0)
    await env.write(IEN, 0x100)
    for v in (1, 2, 4, 8, 16, 32, 64, 128, 255):
        await env.write(RCR, v)
        await env.write(EVT, 0x100)
        await env.write(STAT, 0x7FFF)
        await env.idle(v + 6, focus=STAT)
    await env.write(CTRL, 1 | (1 << 13) | 4)
    await env.write(ARR, 2)
    await env.write(RCR, 2)
    await env.idle(60)


@cocotb.test()
async def t_watchdog(dut):
    env = await setup(dut, 105)
    for k in range(1, 10):
        await env.write(WDG, 1 | (((1 << k) | 1) << 3), setup=False)
        await env.idle(6, focus=WDG)
        await env.write(WDG, 0, setup=False)
        await env.idle(1, focus=WDG)
    await env.write(IEN, 1 << 13)
    await env.write(WDG, 1 | (1023 << 3))
    for _ in range(260):
        await env.idle(3, focus=WDG)
        await env.idle(1, focus=STAT)
    await env.write(STAT, 0x7FFF)
    await env.write(WDG, 1 | (600 << 3))
    await env.idle(300, focus=WDG)
    await env.write(WDG, 1 | (100 << 3))
    await env.idle(900, focus=WDG)
    await env.idle(4, focus=STAT)
    await env.write(CTRL, 0x300)
    await env.write(WDG, 1 | (3 << 1) | (5 << 3))
    await env.write(BRK, 8 | (1 << 21))
    await env.write(STAT, 0x7FFF)
    await env.idle(130)
    await env.write(CTRL, 0x301)
    await env.idle(30)
    await env.write(PSC, 7)
    await env.write(EVT, 0x100)
    await env.idle(150)


@cocotb.test()
async def t_filter(dut):
    env = await setup(dut, 106)
    for fdiv in range(4):
        await env.write(CTRL, fdiv << 8)
        for icf in (0, 1, 5, 14, 15):
            for n in range(4):
                await env.write(CCMR0 + 4 * n, icf << 16, setup=False)
            need = (icf + 1) * (1 << fdiv)
            env.cap = 0xF
            await env.idle(need + 10, focus=MON)
            env.cap = 0xA
            await env.idle(max(1, need - 2), focus=MON)
            env.cap = 0xF
            await env.idle(need + 10, focus=MON)
            env.cap = 0x0
            await env.idle(need + 10, focus=MON)


@cocotb.test()
async def t_deadtime_break(dut):
    env = await setup(dut, 107)
    await env.write(ARR, 30)
    await env.write(CCR0, 10)
    await env.write(CCR0 + 4, 20)
    await env.write(CCR0 + 8, 5)
    await env.write(CCR0 + 12, 25)
    await env.write(CCMR0, 0x61)
    await env.write(CCMR0 + 4, 0x71 | (3 << 8))
    await env.write(CCMR0 + 8, 0x61 | (1 << 8) | 4)
    await env.write(CCMR0 + 12, 0x31 | (2 << 8))
    await env.write(IEN, 0x400)
    for dtg in (15, 4, 1, 0):
        base = (dtg << 10) | (0xA << 4)
        await env.write(BRK, 8 | base)
        await env.write(CTRL, 1)
        await env.idle(100)
        await env.write(EVT, 1 << 10)
        await env.idle(25)
        await env.write(BRK, 8 | base)
        await env.idle(4)
        await env.write(STAT, 0x7FFF)
        await env.write(BRK, 8 | base)
        await env.idle(45)
        # automatic restart with delay
        await env.write(BRK, 8 | 4 | base | (2 << 18) | (3 << 14))
        await env.write(EVT, 1 << 10)
        await env.idle(10)
        await env.write(STAT, 0x7FFF)
        await env.idle(150)
        # break input with blanking
        await env.write(BRK, 8 | 4 | 1 | base | (1 << 18) | (9 << 14) | (1 << 22))
        env.cap = 0x8
        await env.idle(12)
        env.cap = 0
        await env.idle(10)
        await env.write(STAT, 0x7FFF)
        await env.write(CTRL, 1)
        await env.idle(80)
        await env.write(BRK, 0)


@cocotb.test()
async def t_fifo(dut):
    env = await setup(dut, 108)
    await env.write(CTRL, 1)
    await env.write(ARR, 50)
    await env.write(IEN, 0x55)
    for ovw in (0, 1):
        await env.write(CCMR0, 3 | (3 << 12) | (ovw << 20))
        await env.write(CCMR0 + 8, 3 | (1 << 12) | (ovw << 20) | (1 << 10))
        for (tp, rp) in ((3, 7), (5, 2), (4, 4), (2, 3), (1, 5), (6, 1), (3, 13), (1, 1)):
            for i in range(70):
                if i % tp == 0:
                    env.cap ^= 0x9
                if i % rp == 0:
                    await env.read(CCR0 if (i // rp) % 3 != 2 else CCR0 + 8, setup=False)
                elif i % 11 == 5:
                    await env.write(EVT, 0x5, setup=False)
                elif i % 17 == 3:
                    await env.write(STAT, 0xFF, setup=False)
                else:
                    await env.idle(1, focus=(CAPS if i % 2 else STAT))
            for _ in range(6):
                await env.read(CCR0, setup=False)
                await env.read(CCR0 + 8, setup=False)
                await env.idle(1, focus=CAPS)
        await env.write(CCR0, 0x1234)
        await env.idle(2, focus=STAT)
        await env.write(CCMR0, 0)
        await env.write(CCMR0 + 8, 0)
        await env.idle(4, focus=CAPS)
        await env.write(STAT, 0x7FFF)


def qmove(env, d):
    env.qph = (env.qph + d) & 3
    env.cap = (env.cap & 0xC) | GRAY[env.qph]


@cocotb.test()
async def t_encoder(dut):
    env = await setup(dut, 109)
    first = True
    for sms in (6, 7):
        for encm in range(4):
            if not first:
                await env.reset_mid()
            first = False
            await env.write(ARR, 5)
            await env.write(SMC, sms | (encm << 9) | (2 << 4))
            await env.write(IEN, 0x1800)
            await env.write(BRK, 8 | (1 << 20))
            await env.write(CCMR0, 0x61)
            await env.write(CCR0, 2)
            await env.write(CTRL, 1 | ((encm & 1) << 3))
            for i in range(14):
                qmove(env, 1)
                await env.idle(3, focus=(CNT, CTRL, STAT)[i % 3])
            await env.write(STAT, 0x7FFF)
            for i in range(14):
                qmove(env, -1)
                await env.idle(3, focus=(CNT, CTRL, STAT)[i % 3])
            env.cap ^= 3
            env.qph ^= 2
            await env.idle(6, focus=STAT)
            env.cap ^= 4
            await env.idle(5, focus=CNT)
            for i in range(5):
                qmove(env, 1)
                await env.idle(4, focus=(CNT, STAT)[i % 2])
            env.cap ^= 4
            await env.idle(len(OBS))


@cocotb.test()
async def t_slave_modes(dut):
    env = await setup(dut, 110)
    await env.write(ARR, 6)
    await env.write(PSC, 1)
    await env.write(EVT, 0x100)
    await env.write(IEN, 0x200)
    for sms in range(1, 6):
        for tps in range(4):
            for tbe in (0, 1):
                await env.write(CTRL, 0 if sms in (3, 4) else 1, setup=False)
                await env.write(SMC, sms | (tps << 6) | (tbe << 8) | ((tps & 1) << 3),
                                setup=False)
                await env.write(STAT, 0x7FFF, setup=False)
                for i in range(18):
                    env.cap ^= 1
                    await env.idle(3, focus=(CNT, CTRL, STAT, MON)[i % 4])
                await env.write(EVT, 0x200, setup=False)
                await env.idle(3, focus=CNT)


@cocotb.test()
async def t_async_reset(dut):
    env = await setup(dut, 111)
    for it in range(4):
        await env.write(ARR, 4)
        await env.write(CCR0, 1)
        await env.write(CCMR0, 0x61)
        await env.write(CCMR0 + 4, 0x55)
        await env.write(CCMR0 + 8, 0x51)
        await env.write(BRK, 8)
        await env.write(IEN, 0x7FFF)
        await env.write(PSC, 3)
        await env.write(RCR, 7)
        await env.write(SMC, 0x18)
        await env.write(WDG, 0x29)
        await env.write(CTRL, 1 | (it << 3))
        env.cap = 0xF
        await env.idle(20 + it)
        await env.idle(3, focus=ARR)
        await env.reset_mid(high=(it % 2 == 1))
        await env.idle(len(OBS) + 5)
        env.cap = 0x6
        await env.idle(10, focus=MON)


@cocotb.test()
async def t_random_pwm(dut):
    await run_profile(dut, "pwm", 201)


@cocotb.test()
async def t_random_cap(dut):
    await run_profile(dut, "cap", 202)


@cocotb.test()
async def t_random_enc(dut):
    await run_profile(dut, "enc", 203)


@cocotb.test()
async def t_random_slave(dut):
    await run_profile(dut, "slave", 204)


@cocotb.test()
async def t_random_brk(dut):
    await run_profile(dut, "brk", 205)


@cocotb.test()
async def t_random_mix(dut):
    await run_profile(dut, "mix", 206)
