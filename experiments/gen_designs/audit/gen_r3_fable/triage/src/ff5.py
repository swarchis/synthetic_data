import random
from collections import deque

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, RisingEdge, Timer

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
A_CCMR = [0x30, 0x34, 0x38, 0x3C]
A_CCR = [0x40, 0x44, 0x48, 0x4C]
A_CAPS = 0x50
A_WDG = 0x54

WMASK = {A_CTRL: 0x7FFF, A_STAT: 0x7FFF, A_IEN: 0x7FFF, A_EVT: 0xFFFF, A_CNT: M32, A_PSC: 0xFFFF,
         A_ARR: M32, A_RCR: 0xFF, A_SMC: 0x7FF, A_BRK: 0x7FFFFF, A_WDG: 0x1FFF,
         0x30: 0x7FFFFF, 0x34: 0x7FFFFF, 0x38: 0x7FFFFF, 0x3C: 0x7FFFFF,
         0x40: M32, 0x44: M32, 0x48: M32, 0x4C: M32}

WATCH = ([A_CNT] * 8 + [A_STAT] * 4 + [A_CTRL] * 2 + [A_MON] * 3 + [A_CAPS] * 3 + [A_WDG] * 2 + [A_BRK] * 2
         + A_CCR * 2 + A_CCMR + [A_MIS, A_IEN, A_PSC, A_ARR, A_RCR, A_SMC, A_EVT, 0x58, 0x7FC])

HOLDS = [1, 1, 2, 3, 4, 6, 9, 14, 25, 50]


def bit(v, i):
    return (v >> i) & 1


def f_ctrl(cen=0, opm=0, dr=0, cms=0, arpe=0, udis=0, urs=0, fdiv=0, ocpe=0, ldm=0, ldok=0, irqm=0, uifr=0):
    return (int(cen) | (int(opm) << 1) | (int(dr) << 2) | (int(cms) << 3) | (int(arpe) << 5) | (int(udis) << 6)
            | (int(urs) << 7) | (int(fdiv) << 8) | (int(ocpe) << 10) | (int(ldm) << 11) | (int(ldok) << 12)
            | (int(irqm) << 13) | (int(uifr) << 14))


def f_ccmr(cce=0, ccs=0, pol=0, ccpe=0, ocm=0, asy=0, ocx=0, ics=0, edge=0, icpsc=0, icf=0, ovw=0, occe=0, crs=0):
    return (int(cce) | (int(ccs) << 1) | (int(pol) << 2) | (int(ccpe) << 3) | (int(ocm) << 4) | (int(asy) << 7)
            | (int(ocx) << 8) | (int(ics) << 10) | (int(edge) << 12) | (int(icpsc) << 14) | (int(icf) << 16)
            | (int(ovw) << 20) | (int(occe) << 21) | (int(crs) << 22))


def f_brk(bke=0, bkp=0, aoe=0, moe=0, ois=0, lock=0, dtg=0, bkb=0, rsd=0, bkq=0, bkw=0, bkh=0):
    return (int(bke) | (int(bkp) << 1) | (int(aoe) << 2) | (int(moe) << 3) | (int(ois) << 4) | (int(lock) << 8)
            | (int(dtg) << 10) | (int(bkb) << 14) | (int(rsd) << 18) | (int(bkq) << 20) | (int(bkw) << 21)
            | (int(bkh) << 22))


def f_smc(sms=0, tinv=0, tsel=0, tps=0, tbe=0, encm=0):
    return int(sms) | (int(tinv) << 3) | (int(tsel) << 4) | (int(tps) << 6) | (int(tbe) << 8) | (int(encm) << 9)


def f_wdg(wde=0, wds=0, wdv=0):
    return int(wde) | (int(wds) << 1) | (int(wdv) << 3)


class Model:
    def reset(s):
        s.ctrl = 0
        s.stat = 0
        s.ien = 0
        s.cnt = 0
        s.psc = 0
        s.arr = M32
        s.rcr = 0
        s.smc = 0
        s.brk = 0
        s.ccmr = [0] * 4
        s.wdg = 0
        s.wdc = 0
        s.psc_a = 0
        s.pcnt = 0
        s.arr_a = M32
        s.rcnt = 0
        s.ccr_a = [0] * 4
        s.ocm_a = [0] * 4
        s.pol_a = [0] * 4
        s.ref = [0] * 4
        s.ocl = [0] * 4
        s.dtc = [0] * 4
        s.ofc = 0
        s.blc = 0
        s.rsc = 0
        s.s1 = [0] * 4
        s.syn = [0] * 4
        s.flt = [0] * 4
        s.fcnt = [0] * 4
        s.fdc = 0
        s.tprev = 0
        s.tpc = 0
        s.qap = 0
        s.qbp = 0
        s.prev = [0] * 4
        s.evc = [0] * 4
        s.wrl = [0] * 4
        s.ent = [[0] * 4 for _ in range(4)]
        s.etag = [[0] * 4 for _ in range(4)]
        s.wtag = [[0] * 4 for _ in range(4)]
        s.wp = [0] * 4
        s.rp = [0] * 4
        s.lvl = [0] * 4
        s.prdata = 0
        s.pwm = 0
        s.irq = 0
        return s

    def step(s, psel, pen, pwr, paddr, wd, cap):
        idx = (paddr >> 2) & 0x3FF
        acc = (psel == 1) and (pen == 1)
        wr = acc and (pwr == 1)
        rd = acc and (pwr == 0)
        ctrl = s.ctrl
        stat = s.stat
        ien = s.ien
        cnt = s.cnt
        smc = s.smc
        brk = s.brk
        wdg = s.wdg
        ccmr = s.ccmr
        flt = s.flt

        cen = ctrl & 1
        opm = bit(ctrl, 1)
        dir_ = bit(ctrl, 2)
        cms = (ctrl >> 3) & 3
        arpe = bit(ctrl, 5)
        udis = bit(ctrl, 6)
        urs = bit(ctrl, 7)
        fdiv = (ctrl >> 8) & 3
        ocpe = bit(ctrl, 10)
        ldm = bit(ctrl, 11)
        ldok = bit(ctrl, 12)
        irqm = bit(ctrl, 13)
        uifr = bit(ctrl, 14)

        sms = smc & 7
        tinv = bit(smc, 3)
        tsel = (smc >> 4) & 3
        tps = (smc >> 6) & 3
        tbe = bit(smc, 8)
        encm = (smc >> 9) & 3

        bke = brk & 1
        bkp = bit(brk, 1)
        aoe = bit(brk, 2)
        moe = bit(brk, 3)
        lock = (brk >> 8) & 3
        dtg = (brk >> 10) & 15
        bkb = (brk >> 14) & 15
        rsd = (brk >> 18) & 3
        bkq = bit(brk, 20)
        bkw = bit(brk, 21)
        bkh = bit(brk, 22)

        wde = wdg & 1
        wds = (wdg >> 1) & 3
        wdv = (wdg >> 3) & 0x3FF

        bif = bit(stat, 10)
        ccs = [bit(c, 1) for c in ccmr]
        w_ctrl = wr and idx == 0
        w_stat = wr and idx == 1
        w_evt = wr and idx == 4
        w_brk = wr and idx == 11

        trgl = flt[tsel] ^ tinv
        mref = [s.ref[n] & (1 - s.ocl[n]) for n in range(4)]
        out = [0] * 4
        for n in range(4):
            mm = mref[PAIR[n]]
            ocx = (ccmr[n] >> 8) & 3
            if ocx == 0:
                out[n] = mref[n]
            elif ocx == 1:
                out[n] = mref[n] & mm
            elif ocx == 2:
                out[n] = mref[n] | mm
            else:
                out[n] = 1 - mm

        # ---------------- read value
        if idx == 0:
            rv = ctrl
        elif idx == 1:
            rv = stat
        elif idx == 2:
            rv = ien
        elif idx == 3:
            rv = stat & ien
        elif idx == 5:
            if uifr:
                rv = (cnt & 0x7FFFFFFF) | (bit(stat, 8) << 31)
            else:
                rv = cnt
        elif idx == 6:
            rv = s.psc
        elif idx == 7:
            rv = s.arr
        elif idx == 8:
            rv = s.rcr
        elif idx == 9:
            rv = 0
            for n in range(4):
                rv |= (flt[n] << n) | (mref[n] << (4 + n))
            rv |= trgl << 8
        elif idx == 10:
            rv = smc
        elif idx == 11:
            rv = brk
        elif 12 <= idx <= 15:
            rv = ccmr[idx - 12]
        elif 16 <= idx <= 19:
            n = idx - 16
            rv = s.ent[n][s.rp[n]] if ccs[n] else s.ent[n][0]
        elif idx == 20:
            rv = 0
            for n in range(4):
                rp = s.rp[n]
                rv |= (s.lvl[n] | (s.etag[n][rp] << 4) | (s.wtag[n][rp] << 5)) << (8 * n)
        elif idx == 21:
            rv = wdg | (s.wdc << 16)
        else:
            rv = 0

        # ---------------- events
        stick = (s.fdc & ((1 << fdiv) - 1)) == 0

        trig_edge = (trgl == 1 and s.tprev == 0) or (tbe == 1 and trgl == 0 and s.tprev == 1)
        tmsk = (1 << tps) - 1
        passes = (s.tpc & tmsk) == tmsk
        sw_trig = w_evt and bit(wd, 9) == 1
        trig_ev = (trig_edge and passes) or sw_trig

        a_ch = flt[0] != s.qap
        b_ch = flt[1] != s.qbp
        qstep = a_ch != b_ch
        qdir = 1 if ((a_ch and flt[0] == flt[1]) or (b_ch and flt[0] != flt[1])) else 0
        qerr = a_ch and b_ch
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
            enc_step = (flt[0] == 1 and s.qap == 0)
            edir = flt[1]
        enc_mode = sms >= 6
        enc_err = qerr and enc_mode and encm != 3

        if sms in (0, 1, 3, 4):
            clk_ev = True
        elif sms == 2:
            clk_ev = trgl == 1
        elif sms == 5:
            clk_ev = trig_ev
        else:
            clk_ev = enc_step

        tick = (cen == 1) and clk_ev and (s.pcnt == s.psc_a)
        d = edir if enc_mode else dir_
        ovf = tick and d == 0 and cnt == s.arr_a
        unf = tick and d == 1 and cnt == 0
        wrap = ovf or unf
        m = (1 - d) if (wrap and cms != 0) else d
        period_end = wrap and s.rcnt == 0
        sw_upd = w_evt and bit(wd, 8) == 1

        x = [0] * 4
        cap_ev = [False] * 4
        sel_edge = [False] * 4
        for n in range(4):
            c = ccmr[n]
            mm = PAIR[n]
            ics = (c >> 10) & 3
            if ics == 0:
                xv = flt[n]
            elif ics == 1:
                xv = flt[mm]
            elif ics == 2:
                xv = trgl
            else:
                xv = mref[mm]
            x[n] = xv
            sel = (xv == 1 and s.prev[n] == 0 and bit(c, 12) == 1) or (xv == 0 and s.prev[n] == 1 and bit(c, 13) == 1)
            sel_edge[n] = sel
            armed = (c & 3) == 3
            ic = (c >> 14) & 3
            msk = (1 << ic) - 1
            pin_cap = armed and sel and (s.evc[n] & msk) == msk
            sw_cap = w_evt and bit(wd, n) == 1 and ccs[n] == 1
            cap_ev[n] = pin_cap or sw_cap
        cap_restart = False
        for n in range(4):
            if cap_ev[n] and bit(ccmr[n], 22) == 1:
                cap_restart = True

        restart = sw_upd or cap_restart or (trig_ev and sms in (1, 4, 7))
        update = (period_end or restart) and udis == 0
        load = update and (ldm == 0 or ldok == 1)
        rld = s.arr if (load and arpe == 1) else s.arr_a

        # watchdog
        if wds == 0:
            act = trig_edge
        elif wds == 1:
            act = qstep
        elif wds == 2:
            act = cap_ev[0] or cap_ev[1] or cap_ev[2] or cap_ev[3]
        else:
            act = tick
        wd_to = stick and wde == 1 and (not act) and s.wdc == wdv
        if wde == 0 or act:
            n_wdc = 0
        elif stick:
            n_wdc = 0 if s.wdc == wdv else (s.wdc + 1) & 0x3FF
        else:
            n_wdc = s.wdc

        brk_a = ((bke == 1 and flt[3] != bkp and s.blc == 0) or (w_evt and bit(wd, 10) == 1)
                 or (bkq == 1 and enc_err) or (bkw == 1 and wd_to))

        setf = 0
        clr = 0
        if w_stat:
            clr = wd & 0x7FFF
        if update and (period_end or urs == 0):
            setf |= 1 << 8
        if trig_ev:
            setf |= 1 << 9
        if brk_a:
            setf |= 1 << 10
        if enc_err:
            setf |= 1 << 11
        if enc_step and enc_mode and edir != dir_:
            setf |= 1 << 12
        if wd_to:
            setf |= 1 << 13

        # ---------------- channels
        n_ccmr = list(ccmr)
        n_ccr_a = list(s.ccr_a)
        n_ocm_a = list(s.ocm_a)
        n_pol_a = list(s.pol_a)
        n_ref = list(s.ref)
        n_ocl = [0] * 4
        n_dtc = [0] * 4
        n_evc = [0] * 4
        n_wrl = list(s.wrl)
        n_pwm = 0
        for n in range(4):
            c = ccmr[n]
            cs = ccs[n]
            w_ccmr = wr and idx == 12 + n
            w_ccr = wr and idx == 16 + n
            r_ccr = rd and idx == 16 + n

            if w_ccr and cs == 0 and bit(c, 3) == 0:
                n_ccr_a[n] = wd
            elif load and cs == 0 and bit(c, 3) == 1:
                n_ccr_a[n] = s.ent[n][0]
            if w_ccr and cs == 1:
                setf |= 1 << 14

            if w_ccmr:
                if lock < 2:
                    mask = 0
                elif lock == 2:
                    mask = 0x4
                else:
                    mask = 0x3FC
                if (wd ^ c) & mask:
                    setf |= 1 << 14
                n_ccmr[n] = (c & mask) | (wd & 0x7FFFFF & (0x7FFFFF ^ mask))
            if w_ccmr and ocpe == 0 and lock != 3:
                n_ocm_a[n] = (wd >> 4) & 7
            elif load and ocpe == 1:
                n_ocm_a[n] = (c >> 4) & 7
            if w_ccmr and ocpe == 0 and lock < 2:
                n_pol_a[n] = bit(wd, 2)
            elif load and ocpe == 1:
                n_pol_a[n] = bit(c, 2)

            # compare match
            if bit(c, 7) == 1 and m == 1:
                cv = s.ccr_a[PAIR[n]]
            else:
                cv = s.ccr_a[n]
            cmatch = tick and cs == 0 and cnt == cv
            forced = w_evt and bit(wd, 12 + n) == 1 and cs == 0
            refev = cmatch or forced
            if cmatch and (cms == 0 or cms == 3 or (cms == 1 and m == 1) or (cms == 2 and m == 0)):
                setf |= 1 << n
            if cap_ev[n] or (w_evt and bit(wd, n) == 1):
                setf |= 1 << n

            # output reference
            if cs == 0:
                oa = s.ocm_a[n]
                pe = False
                pv = 0
                if restart:
                    pe = True
                    pv = 1 if (cms != 0 or dir_ == 0) else 0
                elif wrap and cms == 0:
                    pe = True
                    pv = 1 - d
                elif refev:
                    pe = True
                    pv = m
                if oa == 1:
                    if refev:
                        n_ref[n] = 1
                elif oa == 2:
                    if refev:
                        n_ref[n] = 0
                elif oa == 3:
                    if refev:
                        n_ref[n] = 1 - s.ref[n]
                elif oa == 4:
                    n_ref[n] = 0
                elif oa == 5:
                    n_ref[n] = 1
                elif oa == 6:
                    if pe:
                        n_ref[n] = pv
                elif oa == 7:
                    if pe:
                        n_ref[n] = 1 - pv

            # output clear latch
            if bit(c, 21) == 0:
                n_ocl[n] = 0
            elif trgl == 1:
                n_ocl[n] = 1
            elif update:
                n_ocl[n] = 0
            else:
                n_ocl[n] = s.ocl[n]

            # dead time
            if out[n] == 0:
                n_dtc[n] = 0
            elif s.dtc[n] < dtg:
                n_dtc[n] = s.dtc[n] + 1
            else:
                n_dtc[n] = s.dtc[n]

            # pin
            if (c & 1) == 0 or cs == 1:
                p = 0
            elif moe == 0 and s.ofc < dtg:
                p = s.pol_a[n]
            elif moe == 0:
                p = bit(brk, 4 + n)
            elif out[n] == 1 and s.dtc[n] >= dtg:
                p = 1 - s.pol_a[n]
            else:
                p = s.pol_a[n]
            n_pwm |= p << n

            # capture edge counter
            armed = (c & 3) == 3
            if not armed:
                n_evc[n] = 0
            elif sel_edge[n]:
                n_evc[n] = (s.evc[n] + 1) & 7
            else:
                n_evc[n] = s.evc[n]

            # wrap latch
            ce = cap_ev[n]
            if wrap:
                n_wrl[n] = 1
            elif ce:
                n_wrl[n] = 0

            # FIFO
            lvl = s.lvl[n]
            wp = s.wp[n]
            rp = s.rp[n]
            ovw = bit(c, 20)
            pop = r_ccr and cs == 1 and lvl != 0
            if r_ccr and cs == 1 and lvl <= 1:
                clr |= 1 << n
            stored = ce and (lvl < 4 or ovw == 1)
            lost = ce and lvl == 4 and ovw == 0
            drop = ce and lvl == 4 and ovw == 1 and not pop
            if lost or drop:
                setf |= 1 << (4 + n)
            if stored:
                s.ent[n][wp] = cnt
                s.etag[n][wp] = x[n]
                s.wtag[n][wp] = s.wrl[n]
            if w_ccr and cs == 0:
                s.ent[n][0] = wd
            if cs == 0:
                s.wp[n] = 0
                s.rp[n] = 0
                s.lvl[n] = 0
            else:
                if stored:
                    s.wp[n] = (wp + 1) & 3
                if pop or drop:
                    s.rp[n] = (rp + 1) & 3
                if stored and lvl < 4 and not pop:
                    s.lvl[n] = lvl + 1
                elif pop and not stored:
                    s.lvl[n] = lvl - 1

        # ---------------- BRK / WDG writes, lock
        n_brkf = brk & 0x7FFFF7
        if w_brk:
            if lock == 0:
                n_brkf = wd & 0x7FFFF7
            elif (wd ^ brk) & 0x7FFFF7:
                setf |= 1 << 14
        if brk_a:
            n_moe = 0
        elif w_brk and bif == 0:
            n_moe = bit(wd, 3)
        elif update and aoe == 1 and bif == 0 and s.rsc == 0:
            n_moe = 1
        else:
            n_moe = moe
        n_brk = n_brkf | (n_moe << 3)

        n_wdg = wdg
        if wr and idx == 21:
            if lock == 0:
                n_wdg = wd & 0x1FFF
            elif (wd ^ wdg) & 0x1FFF:
                setf |= 1 << 14

        if brk_a:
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

        # ---------------- time base
        if restart:
            n_pcnt = 0
        elif clk_ev and cen == 1:
            n_pcnt = 0 if s.pcnt == s.psc_a else (s.pcnt + 1) & 0xFFFF
        else:
            n_pcnt = s.pcnt
        n_psc_a = s.psc if load else s.psc_a

        if wr and idx == 7 and arpe == 0:
            n_arr_a = wd
        elif load and arpe == 1:
            n_arr_a = s.arr
        else:
            n_arr_a = s.arr_a

        if restart:
            n_rcnt = s.rcr
        elif wrap:
            n_rcnt = s.rcr if s.rcnt == 0 else s.rcnt - 1
        else:
            n_rcnt = s.rcnt

        if wr and idx == 5:
            n_cnt = wd
        elif restart:
            n_cnt = 0 if (cms != 0 or dir_ == 0) else rld
        elif tick:
            if d == 0:
                if cnt == s.arr_a:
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

        if w_ctrl and cms == 0 and not enc_mode:
            n_dir = bit(wd, 2)
        elif enc_step and enc_mode:
            n_dir = edir
        elif restart and cms != 0:
            n_dir = 0
        elif wrap and cms != 0:
            n_dir = 1 - dir_
        else:
            n_dir = dir_

        if w_ctrl:
            n_cen = bit(wd, 0)
        elif brk_a and bkh == 1:
            n_cen = 0
        elif trig_ev and sms in (3, 4):
            n_cen = 1
        elif update and opm == 1:
            n_cen = 0
        else:
            n_cen = cen

        if w_ctrl:
            n_ldok = bit(wd, 12)
        elif update:
            n_ldok = 0
        else:
            n_ldok = ldok

        rest = (wd if w_ctrl else ctrl) & 0x6FFA
        n_ctrl = rest | n_cen | (n_dir << 2) | (n_ldok << 12)

        # ---------------- input conditioning
        n_flt = list(flt)
        n_fcnt = list(s.fcnt)
        if stick:
            for n in range(4):
                icf = (ccmr[n] >> 16) & 15
                if s.syn[n] == flt[n]:
                    n_fcnt[n] = 0
                elif s.fcnt[n] >= icf:
                    n_flt[n] = s.syn[n]
                    n_fcnt[n] = 0
                else:
                    n_fcnt[n] = s.fcnt[n] + 1
        n_syn = list(s.s1)
        n_s1 = [bit(cap, n) for n in range(4)]

        # ---------------- flags / irq
        n_stat = ((stat & (0x7FFF ^ clr)) | setf) & 0x7FFF
        if irqm == 0:
            n_irq = 1 if (stat & ien) != 0 else 0
        else:
            n_irq = 1 if (setf & ien) != 0 else 0

        # ---------------- commit
        s.prdata = rv & M32
        s.pwm = n_pwm
        s.irq = n_irq
        s.ctrl = n_ctrl
        s.stat = n_stat
        if wr and idx == 2:
            s.ien = wd & 0x7FFF
        s.cnt = n_cnt
        if wr and idx == 6:
            s.psc = wd & 0xFFFF
        if wr and idx == 7:
            s.arr = wd & M32
        if wr and idx == 8:
            s.rcr = wd & 0xFF
        if wr and idx == 10:
            s.smc = wd & 0x7FF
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
        s.fdc = (s.fdc + 1) & 7
        s.tprev = trgl
        if trig_edge:
            s.tpc = (s.tpc + 1) & 7
        s.qap = flt[0]
        s.qbp = flt[1]
        s.prev = list(x)
        s.evc = n_evc
        s.wrl = n_wrl


class TB:
    def setup(self, dut, seed):
        self.dut = dut
        self.m = Model().reset()
        self.rng = random.Random(seed)
        self.cap = 0
        self.cycn = 0
        self.watch = WATCH
        self.quad = False
        self.scale = [1, 1, 1, 1]
        self.hold = [5, 5, 5, 5]
        self.qhold = 5
        self.qdir = 1
        self.qscale = 1
        self.last_addr = 0
        return self

    async def begin(self):
        dut = self.dut
        dut.PRESETn.value = 0
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 0
        dut.PWDATA.value = 0
        dut.cap_i.value = 0
        cocotb.start_soon(Clock(dut.PCLK, CLK_NS, "ns").start())
        await RisingEdge(dut.PCLK)
        await RisingEdge(dut.PCLK)
        await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        self.check("initial reset")
        dut.PRESETn.value = 1

    def check(self, what=""):
        dut = self.dut
        m = self.m
        rdy = int(dut.PREADY.value)
        assert rdy == 1, "cycle %d %s: PREADY not 1" % (self.cycn, what)
        pr = int(dut.PRDATA.value)
        pw = int(dut.pwm_o.value)
        iq = int(dut.IRQ.value)
        assert pr == m.prdata, "cycle %d %s: PRDATA %08x expected %08x (addr %x)" % (
            self.cycn, what, pr, m.prdata, self.last_addr)
        assert pw == m.pwm, "cycle %d %s: pwm_o %x expected %x" % (self.cycn, what, pw, m.pwm)
        assert iq == m.irq, "cycle %d %s: IRQ %d expected %d" % (self.cycn, what, iq, m.irq)

    async def cyc(self, psel=0, pen=0, pwr=0, addr=None, data=0):
        dut = self.dut
        if addr is None:
            addr = self.rng.choice(self.watch)
        self.last_addr = addr
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwr
        dut.PADDR.value = addr
        dut.PWDATA.value = data
        dut.cap_i.value = self.cap
        await RisingEdge(dut.PCLK)
        self.m.step(psel, pen, pwr, addr, data, self.cap)
        await FallingEdge(dut.PCLK)
        self.cycn += 1
        self.check()

    async def wr(self, addr, data):
        await self.cyc(1, 0, 1, addr, data)
        await self.cyc(1, 1, 1, addr, data)

    async def rd(self, addr):
        await self.cyc(1, 0, 0, addr, 0)
        await self.cyc(1, 1, 0, addr, 0)

    async def idle(self, n):
        for _ in range(n):
            await self.cyc()

    async def reset(self, hold=2):
        dut = self.dut
        await Timer(2, "ns")
        dut.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.check("reset assert")
        for i in range(hold):
            dut.PSEL.value = 1
            dut.PENABLE.value = 1
            dut.PWRITE.value = 1
            dut.PADDR.value = (A_CTRL, A_IEN, A_CCMR[0], A_CNT)[i % 4]
            dut.PWDATA.value = 0x7FFF
            dut.cap_i.value = 0xF
            await RisingEdge(dut.PCLK)
            await Timer(1, "ns")
            self.check("in reset")
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.cap_i.value = self.cap
        self.check("end reset")
        dut.PRESETn.value = 1

    def pins_cfg(self, P):
        r = self.rng
        self.quad = P['quad']
        self.scale = [r.choice([1, 1, 3, 10]) for _ in range(4)]
        if P['brkquiet']:
            self.scale[3] = 40
        self.hold = [r.randint(1, 20) for _ in range(4)]
        self.qhold = 5
        self.qdir = 1
        self.qscale = r.choice([1, 1, 2, 4])

    def pins_step(self):
        r = self.rng
        for n in range(4):
            if self.quad and n < 2:
                continue
            self.hold[n] -= 1
            if self.hold[n] <= 0:
                self.cap ^= 1 << n
                self.hold[n] = max(1, r.choice(HOLDS) * self.scale[n])
        if self.quad:
            self.qhold -= 1
            if self.qhold <= 0:
                k = r.random()
                if k < 0.04:
                    self.cap ^= 3
                else:
                    if k < 0.2:
                        self.qdir ^= 1
                    a = self.cap & 1
                    b = (self.cap >> 1) & 1
                    if (a == b) == (self.qdir == 1):
                        self.cap ^= 1
                    else:
                        self.cap ^= 2
                self.qhold = r.choice([1, 2, 3, 4, 4, 5, 6, 8, 12]) * self.qscale


# =====================================================================
# directed tests
# =====================================================================

ALL_ADDRS = [4 * i for i in range(24)] + [0x80, 0x400, 0xFFC]


@cocotb.test()
async def test_reset_values(dut):
    tb = TB().setup(dut, 1)
    await tb.begin()
    for a in ALL_ADDRS:
        await tb.cyc(addr=a)
    for a in ALL_ADDRS:
        await tb.rd(a)
    await tb.idle(30)
    await tb.wr(A_CTRL, 1)
    await tb.idle(20)
    await tb.reset(3)
    for a in ALL_ADDRS:
        await tb.cyc(addr=a)
    await tb.idle(10)


@cocotb.test()
async def test_reg_rw(dut):
    tb = TB().setup(dut, 2)
    await tb.begin()
    regs = ([A_CTRL, A_STAT, A_IEN, A_MIS, A_EVT, A_CNT, A_PSC, A_ARR, A_RCR, A_MON, A_SMC] + A_CCMR + A_CCR
            + [A_CAPS, A_WDG, 0x58, 0x5C, 0x80, 0xFFC])
    for pat in (0xFFFFFFFF, 0, 0xAAAAAAAA, 0x55555555, 0, 0x0F0F0F0F, 0xF0F0F0F0, 0):
        for a in regs:
            await tb.wr(a | 0xABCDE000 | (pat & 3), pat)
            await tb.rd(a)
            await tb.cyc(addr=a | 0x5A5A7003)
        await tb.wr(A_BRK, pat & 0xFFFFFCFF)
        await tb.rd(A_BRK)
        tb.cap ^= 0xF
        await tb.idle(12)
    # single-bit walks
    for a in [A_CTRL, A_IEN, A_SMC, A_PSC, A_RCR, A_WDG, A_ARR, A_CNT] + A_CCMR + A_CCR:
        for b in range(0, 32):
            await tb.cyc(1, 1, 1, a, 1 << b)
            await tb.cyc(addr=a)
        await tb.cyc(1, 1, 1, a, 0)
    for b in range(32):
        if b in (8, 9):
            continue
        await tb.cyc(1, 1, 1, A_BRK, 1 << b)
        await tb.cyc(addr=A_BRK)
    await tb.wr(A_STAT, 0x7FFF)
    await tb.wr(A_BRK, 0xFFFFFFFF)
    await tb.rd(A_BRK)
    await tb.wr(A_BRK, 0)
    await tb.rd(A_BRK)
    await tb.rd(A_STAT)
    await tb.idle(10)
    await tb.reset()
    for a in ALL_ADDRS:
        await tb.cyc(addr=a)


async def pwm_scn(tb, cms, dr, arr, ccrs, ocms, pols=(0, 0, 0, 0), asy=(0, 0, 0, 0), ocx=(0, 0, 0, 0), dtg=0,
                  psc=0, rcr=0, run=90):
    await tb.wr(A_BRK, f_brk(moe=1, dtg=dtg))
    await tb.wr(A_ARR, arr)
    await tb.wr(A_PSC, psc)
    await tb.wr(A_RCR, rcr)
    for n in range(4):
        await tb.wr(A_CCR[n], ccrs[n])
        await tb.wr(A_CCMR[n], f_ccmr(cce=1, ocm=ocms[n], pol=pols[n], asy=asy[n], ocx=ocx[n]))
    await tb.wr(A_IEN, 0x10F)
    await tb.wr(A_EVT, 0x100)
    await tb.wr(A_CTRL, f_ctrl(cen=1, dr=dr, cms=cms))
    await tb.idle(run // 2)
    await tb.wr(A_STAT, 0x7FFF)
    await tb.idle(7)
    await tb.wr(A_EVT, 0xF000)
    await tb.idle(run // 2)
    await tb.wr(A_CCR[0], ccrs[1])
    await tb.wr(A_CCR[3], arr)
    await tb.idle(25)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(17)
    await tb.wr(A_EVT, 0x5000)
    await tb.idle(9)
    await tb.wr(A_CTRL, f_ctrl(cen=1, dr=1 - dr, cms=cms))
    await tb.idle(30)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(20)
    for n in range(4):
        await tb.wr(A_CCMR[n], f_ccmr(cce=1, ocm=ocms[(n + 1) % 4], pol=1 - pols[n], asy=asy[n], ocx=ocx[n]))
    await tb.idle(30)
    await tb.wr(A_CCMR[0], f_ccmr(cce=0, ocm=5))
    await tb.wr(A_CCMR[1], f_ccmr(cce=1, ocm=4, pol=1))
    await tb.idle(8)


@cocotb.test()
async def test_pwm_edge(dut):
    tb = TB().setup(dut, 3)
    await tb.begin()
    tb.watch = [A_CNT] * 4 + [A_STAT] * 3 + [A_MON] * 3 + [A_CTRL, A_MIS]
    scn = [
        dict(cms=0, dr=0, arr=6, ccrs=(2, 4, 0, 6), ocms=(6, 7, 3, 1)),
        dict(cms=0, dr=1, arr=6, ccrs=(2, 4, 0, 6), ocms=(6, 7, 3, 2), pols=(0, 1, 0, 1)),
        dict(cms=0, dr=0, arr=5, ccrs=(1, 3, 5, 9), ocms=(2, 3, 6, 7), ocx=(1, 2, 3, 3), dtg=2),
        dict(cms=0, dr=1, arr=7, ccrs=(0, 7, 3, 4), ocms=(7, 6, 6, 1), psc=2, rcr=1, run=160),
        dict(cms=0, dr=0, arr=4, ccrs=(2, 2, 1, 3), ocms=(5, 4, 0, 6), dtg=1, pols=(1, 1, 0, 0)),
        dict(cms=0, dr=0, arr=9, ccrs=(3, 6, 2, 8), ocms=(6, 6, 7, 6), asy=(1, 1, 1, 0), ocx=(2, 1, 0, 3), dtg=3),
        dict(cms=0, dr=1, arr=3, ccrs=(1, 2, 3, 0), ocms=(3, 3, 1, 2), psc=1, rcr=2, ocx=(0, 3, 1, 2)),
    ]
    for sc in scn:
        await tb.reset()
        await pwm_scn(tb, **sc)


@cocotb.test()
async def test_pwm_center(dut):
    tb = TB().setup(dut, 4)
    await tb.begin()
    tb.watch = [A_CNT] * 4 + [A_STAT] * 3 + [A_MON] * 3 + [A_CTRL] * 2 + [A_MIS]
    scn = [
        dict(cms=1, dr=0, arr=6, ccrs=(2, 4, 0, 6), ocms=(6, 7, 3, 1)),
        dict(cms=2, dr=0, arr=5, ccrs=(1, 3, 5, 2), ocms=(6, 7, 6, 3), asy=(1, 0, 1, 1)),
        dict(cms=3, dr=1, arr=7, ccrs=(2, 5, 3, 6), ocms=(6, 6, 7, 7), asy=(1, 1, 0, 0), ocx=(1, 2, 3, 0), dtg=2),
        dict(cms=1, dr=0, arr=4, ccrs=(1, 2, 3, 4), ocms=(3, 1, 2, 6), psc=1, rcr=1, pols=(1, 0, 1, 0), run=150),
        dict(cms=3, dr=0, arr=1, ccrs=(0, 1, 0, 1), ocms=(6, 7, 3, 3)),
        dict(cms=2, dr=0, arr=8, ccrs=(3, 6, 2, 7), ocms=(6, 6, 6, 6), ocx=(3, 1, 2, 2), dtg=3, pols=(0, 0, 1, 1)),
        dict(cms=1, dr=1, arr=5, ccrs=(0, 5, 2, 3), ocms=(7, 7, 1, 2), asy=(0, 1, 1, 1), rcr=2),
        dict(cms=3, dr=0, arr=0, ccrs=(0, 0, 1, 0), ocms=(6, 3, 6, 7)),
    ]
    for sc in scn:
        await tb.reset()
        await pwm_scn(tb, **sc)


@cocotb.test()
async def test_preload(dut):
    tb = TB().setup(dut, 5)
    await tb.begin()
    tb.watch = [A_CNT] * 5 + [A_STAT] * 2 + [A_MON] * 2 + [A_CTRL] * 2 + [A_ARR, A_PSC, A_CCR[0], A_RCR]
    for dr in (0, 1):
        for ldm in (0, 1):
            await tb.reset()
            await tb.wr(A_BRK, f_brk(moe=1))
            await tb.wr(A_ARR, 5)
            await tb.wr(A_CCMR[0], f_ccmr(cce=1, ccpe=1, ocm=6))
            await tb.wr(A_CCMR[1], f_ccmr(cce=1, ccpe=0, ocm=3))
            await tb.wr(A_CCR[0], 2)
            await tb.wr(A_CCR[1], 3)
            base = dict(cen=1, dr=dr, arpe=1, ocpe=1, ldm=ldm)
            await tb.wr(A_CTRL, f_ctrl(**base))
            await tb.idle(25)
            await tb.wr(A_ARR, 9)
            await tb.idle(25)
            await tb.wr(A_CCR[0], 4)
            await tb.wr(A_CCR[1], 1)
            await tb.idle(25)
            await tb.wr(A_CCMR[0], f_ccmr(cce=1, ccpe=1, ocm=7, pol=1))
            await tb.wr(A_CCMR[1], f_ccmr(cce=1, ccpe=1, ocm=6, pol=1))
            await tb.idle(25)
            await tb.wr(A_PSC, 2)
            await tb.wr(A_RCR, 1)
            await tb.idle(50)
            await tb.wr(A_CTRL, f_ctrl(ldok=1, **base))
            await tb.idle(70)
            await tb.wr(A_ARR, 4)
            await tb.wr(A_CCR[0], 1)
            await tb.wr(A_PSC, 0)
            await tb.wr(A_CCMR[0], f_ccmr(cce=1, ccpe=1, ocm=6, pol=0))
            await tb.idle(40)
            await tb.wr(A_EVT, 0x100)
            await tb.idle(30)
            await tb.wr(A_CTRL, f_ctrl(ldok=1, udis=1, **base))
            await tb.wr(A_ARR, 7)
            await tb.wr(A_EVT, 0x100)
            await tb.idle(30)
            await tb.wr(A_CTRL, f_ctrl(ldok=1, **base))
            await tb.idle(5)
            await tb.wr(A_EVT, 0x100)
            await tb.idle(30)
            # switch preload enables off: direct writes
            await tb.wr(A_CTRL, f_ctrl(cen=1, dr=dr))
            await tb.wr(A_ARR, 3)
            await tb.wr(A_CCMR[0], f_ccmr(cce=1, ocm=7))
            await tb.wr(A_CCR[0], 2)
            await tb.idle(30)


@cocotb.test()
async def test_capture(dut):
    tb = TB().setup(dut, 6)
    await tb.begin()
    tb.watch = [A_CAPS] * 4 + A_CCR + [A_STAT] * 3 + [A_CNT, A_MON, A_MIS]
    await tb.wr(A_ARR, 37)
    await tb.wr(A_IEN, 0xFF)
    await tb.wr(A_CCMR[0], f_ccmr(cce=1, ccs=1, edge=1))
    await tb.wr(A_CCMR[1], f_ccmr(cce=1, ccs=1, edge=3, ics=1))
    await tb.wr(A_CCMR[2], f_ccmr(cce=1, ccs=1, edge=2, icpsc=1, ovw=1))
    await tb.wr(A_CCMR[3], f_ccmr(cce=1, ccs=1, edge=3, icpsc=2))
    await tb.wr(A_CTRL, f_ctrl(cen=1))
    for i in range(7):
        tb.cap ^= 0xF
        await tb.idle(6)
    for n in range(4):
        await tb.rd(A_CCR[n])
        await tb.idle(2)
    for i in range(22):
        tb.cap ^= 0xF
        await tb.idle(5)
    for k in range(6):
        for n in range(4):
            await tb.rd(A_CCR[n])
    await tb.idle(5)
    for i in range(120):
        if i % 4 == 0:
            tb.cap ^= 0x5
        if i % 6 == 0:
            tb.cap ^= 0xA
        await tb.cyc(1, 1, 0, A_CCR[(i // 15) % 4])
    for i in range(40):
        tb.cap ^= 0xF
        await tb.idle(4)
    for i in range(80):
        if i % 5 == 0:
            tb.cap ^= 0xF
        await tb.cyc(1, 1, 0, A_CCR[(i // 20) % 4])
    for v in (1, 2, 4, 8, 0xF, 0xF, 0xF, 0xF, 0xF, 0xF):
        await tb.wr(A_EVT, v)
        await tb.idle(1)
    await tb.wr(A_STAT, 0x7FFF)
    for n in range(4):
        await tb.wr(A_CCR[n], 0x1234 + n)
        await tb.idle(2)
    for k in range(5):
        for n in range(4):
            await tb.rd(A_CCR[n])
    # ICPSC 3, software + pin
    await tb.wr(A_CCMR[3], f_ccmr(cce=1, ccs=1, edge=3, icpsc=3, ovw=1))
    await tb.wr(A_CCMR[2], f_ccmr(cce=0, ccs=1, edge=3))
    for i in range(30):
        tb.cap ^= 0xC
        await tb.idle(4)
    await tb.wr(A_EVT, 0x4)
    await tb.idle(3)
    # back to compare and forth
    await tb.wr(A_CCMR[0], f_ccmr(cce=1, ccs=0))
    await tb.wr(A_CCR[0], 0x55)
    await tb.idle(3)
    await tb.wr(A_CCMR[0], f_ccmr(cce=1, ccs=1, edge=2))
    await tb.idle(3)
    tb.cap ^= 1
    await tb.idle(5)
    tb.cap ^= 1
    await tb.idle(5)
    await tb.rd(A_CCR[0])
    await tb.rd(A_CCR[0])
    # ICS 2 and 3
    await tb.wr(A_BRK, f_brk(moe=1))
    await tb.wr(A_SMC, f_smc(tsel=3, tinv=1))
    await tb.wr(A_CCMR[0], f_ccmr(cce=1, ccs=1, edge=3, ics=2))
    await tb.wr(A_CCR[3], 5)
    await tb.wr(A_CCMR[3], f_ccmr(cce=1, ccs=0, ocm=3))
    await tb.wr(A_CCMR[2], f_ccmr(cce=1, ccs=1, edge=3, ics=3, ovw=1))
    for i in range(10):
        tb.cap ^= 8
        await tb.idle(11)
    for k in range(5):
        await tb.rd(A_CCR[0])
        await tb.rd(A_CCR[2])
    # capture restart
    await tb.wr(A_CCMR[1], f_ccmr(cce=1, ccs=1, edge=1, crs=1))
    for i in range(10):
        tb.cap ^= 2
        await tb.idle(7 + i)
    await tb.wr(A_EVT, 0x2)
    await tb.idle(10)
    # filter
    await tb.reset()
    await tb.wr(A_CCMR[0], f_ccmr(cce=1, ccs=1, edge=3, icf=2))
    await tb.wr(A_CCMR[1], f_ccmr(cce=1, ccs=1, edge=3, icf=5, ovw=1))
    await tb.wr(A_CCMR[2], f_ccmr(cce=1, ccs=1, edge=3, icf=15, ovw=1))
    await tb.wr(A_CTRL, f_ctrl(cen=1, fdiv=0))
    tb.watch = [A_MON] * 4 + [A_CAPS] * 2 + A_CCR + [A_STAT]
    for fdiv in (0, 1, 2, 3):
        await tb.wr(A_CTRL, f_ctrl(cen=1, fdiv=fdiv))
        for w in (1, 2, 3, 4, 5, 6, 8, 12, 20, 34):
            tb.cap ^= 7
            await tb.idle(w * (1 + fdiv))
            tb.cap ^= 7
            await tb.idle(w + 3)
    await tb.wr(A_CTRL, f_ctrl(cen=1, fdiv=3))
    tb.cap ^= 7
    await tb.idle(140)
    tb.cap ^= 7
    await tb.idle(140)


@cocotb.test()
async def test_slave_modes(dut):
    tb = TB().setup(dut, 7)
    await tb.begin()
    tb.watch = [A_CNT] * 5 + [A_STAT] * 3 + [A_MON] * 2 + [A_CTRL] * 3
    for sms in (0, 1, 2, 3, 4, 5):
        for var in range(4):
            await tb.reset()
            await tb.wr(A_ARR, 6)
            await tb.wr(A_CCR[0], 3)
            await tb.wr(A_CCMR[0], f_ccmr(cce=1, ocm=6, occe=(var < 2)))
            await tb.wr(A_BRK, f_brk(moe=1))
            await tb.wr(A_IEN, 0x300)
            if var == 0:
                pin = 2
                await tb.wr(A_SMC, f_smc(sms=sms, tsel=2))
            elif var == 1:
                pin = 1
                await tb.wr(A_SMC, f_smc(sms=sms, tsel=1, tinv=1, tbe=1))
            elif var == 2:
                pin = 0
                await tb.wr(A_SMC, f_smc(sms=sms, tsel=0, tps=1 + (sms & 1)))
            else:
                pin = 3
                await tb.wr(A_SMC, f_smc(sms=sms, tsel=3, tps=3, tbe=(sms & 1)))
            cen = 0 if sms in (3, 4) else 1
            await tb.wr(A_CTRL, f_ctrl(cen=cen, dr=(var == 1), opm=(var == 2 and sms in (3, 4)),
                                       cms=(1 if var == 3 else 0)))
            for i in range(12 if var < 3 else 36):
                tb.cap ^= 1 << pin
                await tb.idle(3 + (i * 5) % 11)
            await tb.wr(A_EVT, 0x200)
            await tb.idle(12)
            await tb.wr(A_STAT, 0x7FFF)
            await tb.wr(A_PSC, 1)
            await tb.wr(A_EVT, 0x300)
            await tb.idle(12)
            for i in range(10):
                tb.cap ^= 1 << pin
                await tb.idle(2 + (i * 3) % 7)
            await tb.wr(A_EVT, 0x200)
            await tb.wr(A_EVT, 0x200)
            await tb.idle(15)


@cocotb.test()
async def test_encoder(dut):
    tb = TB().setup(dut, 8)
    await tb.begin()
    tb.watch = [A_CNT] * 5 + [A_STAT] * 3 + [A_MON] * 2 + [A_CTRL] * 3
    Q = [0, 1, 3, 2]
    for sms in (6, 7):
        for encm in range(4):
            await tb.reset()
            tb.cap = 0
            await tb.wr(A_ARR, 5)
            await tb.wr(A_IEN, 0x1B00)
            await tb.wr(A_BRK, f_brk(moe=1, bkq=(encm & 1), bkh=(encm == 1 and sms == 7)))
            await tb.wr(A_CCR[0], 2)
            await tb.wr(A_CCMR[0], f_ccmr(cce=1, ocm=6))
            await tb.wr(A_SMC, f_smc(sms=sms, encm=encm, tsel=2))
            await tb.wr(A_CTRL, f_ctrl(cen=1))
            pos = 0
            for stp in [1] * 10 + [-1] * 14 + [1] * 3 + [-1] * 2 + [1] * 9:
                pos = (pos + stp) % 4
                tb.cap = (tb.cap & 0xC) | Q[pos]
                await tb.idle(4)
            await tb.wr(A_STAT, 0x7FFF)
            tb.cap ^= 3
            await tb.idle(6)
            tb.cap ^= 4
            await tb.idle(5)
            tb.cap ^= 4
            await tb.idle(5)
            await tb.wr(A_CTRL, f_ctrl(cen=1, dr=1))
            await tb.wr(A_PSC, 1)
            await tb.wr(A_EVT, 0x100)
            await tb.wr(A_STAT, 0x7FFF)
            await tb.wr(A_BRK, f_brk(moe=1, bkq=(encm & 1)))
            pos = [0, 1, 3, 2].index(tb.cap & 3)
            for stp in [-1] * 9 + [1] * 15 + [-1] * 4:
                pos = (pos + stp) % 4
                tb.cap = (tb.cap & 0xC) | Q[pos]
                await tb.idle(3)
            tb.cap ^= 3
            await tb.idle(2)
            tb.cap ^= 3
            await tb.idle(6)
            # center-aligned with encoder
            await tb.wr(A_CTRL, f_ctrl(cen=1, cms=1))
            for stp in [1] * 9 + [-1] * 9:
                pos = (pos + stp) % 4
                tb.cap = (tb.cap & 0xC) | Q[pos]
                await tb.idle(3)
            tb.cap ^= 4
            await tb.idle(6)


@cocotb.test()
async def test_break(dut):
    tb = TB().setup(dut, 9)
    await tb.begin()
    tb.watch = [A_CNT] * 3 + [A_STAT] * 3 + [A_BRK] * 4 + [A_MON, A_CTRL, A_CTRL]
    variants = [
        (0, 0, 0, 0, 0, 0, 0x0),
        (1, 0, 0, 0, 1, 0, 0x5),
        (0, 3, 0, 0, 1, 0, 0xA),
        (1, 2, 5, 0, 1, 1, 0x3),
        (0, 1, 15, 2, 1, 0, 0xC),
        (1, 15, 2, 3, 1, 0, 0xF),
        (0, 4, 3, 1, 0, 1, 0x6),
    ]
    for (bkp, dtg, bkb, rsd, aoe, bkh, ois) in variants:
        await tb.reset()
        tb.cap = bkp << 3
        await tb.wr(A_ARR, 5)
        for n in range(4):
            await tb.wr(A_CCR[n], n + 1)
            await tb.wr(A_CCMR[n], f_ccmr(cce=1, ocm=6 + (n & 1), pol=(n >> 1)))
        await tb.wr(A_IEN, 0x400)
        base = dict(bke=1, bkp=bkp, aoe=aoe, ois=ois, dtg=dtg, bkb=bkb, rsd=rsd, bkh=bkh)
        await tb.wr(A_BRK, f_brk(moe=1, **base))
        await tb.wr(A_CTRL, f_ctrl(cen=1))
        await tb.idle(30)
        tb.cap ^= 8
        await tb.idle(4)
        tb.cap ^= 8
        await tb.idle(25)
        await tb.wr(A_BRK, f_brk(moe=1, **base))
        await tb.idle(5)
        await tb.wr(A_CTRL, f_ctrl(cen=1))
        await tb.wr(A_STAT, 0x400)
        await tb.idle(45)
        await tb.wr(A_BRK, f_brk(moe=1, **base))
        await tb.idle(20)
        await tb.wr(A_EVT, 0x400)
        await tb.idle(20)
        await tb.wr(A_CTRL, f_ctrl(cen=1))
        await tb.wr(A_STAT, 0x400)
        await tb.wr(A_BRK, f_brk(moe=1, **base))
        await tb.idle(20)
        tb.cap ^= 8
        await tb.idle(30)
        await tb.wr(A_CTRL, f_ctrl(cen=1))
        await tb.wr(A_STAT, 0x400)
        await tb.idle(30)
        tb.cap ^= 8
        await tb.idle(10)
        await tb.wr(A_CTRL, f_ctrl(cen=1))
        await tb.wr(A_STAT, 0x400)
        await tb.idle(40)
        await tb.wr(A_BRK, f_brk(moe=0, **base))
        await tb.idle(22)
        await tb.wr(A_BRK, f_brk(moe=1, **base))
        await tb.idle(15)
        await tb.wr(A_BRK, f_brk(moe=0, **base))
        await tb.idle(3)
        await tb.wr(A_BRK, f_brk(moe=1, **base))
        await tb.idle(15)
        # break with BKE = 0 is ignored
        await tb.wr(A_BRK, f_brk(moe=1, bkp=bkp, aoe=aoe, ois=ois, dtg=dtg))
        tb.cap ^= 8
        await tb.idle(10)
        tb.cap ^= 8
        await tb.idle(10)


@cocotb.test()
async def test_watchdog(dut):
    tb = TB().setup(dut, 10)
    await tb.begin()
    tb.watch = [A_WDG] * 5 + [A_STAT] * 3 + [A_CNT, A_BRK, A_MON, A_CAPS]
    for wds in range(4):
        for (wdv, fdiv) in ((0, 0), (3, 0), (5, 1), (2, 2), (1, 3)):
            await tb.reset()
            await tb.wr(A_ARR, 4)
            await tb.wr(A_PSC, 2)
            await tb.wr(A_EVT, 0x100)
            await tb.wr(A_STAT, 0x7FFF)
            await tb.wr(A_CCMR[1], f_ccmr(cce=1, ccs=1, edge=3, ovw=1))
            await tb.wr(A_CCR[0], 2)
            await tb.wr(A_CCMR[0], f_ccmr(cce=1, ocm=6))
            await tb.wr(A_IEN, 0x2400)
            await tb.wr(A_BRK, f_brk(moe=1, bkw=(wdv != 3), aoe=1))
            await tb.wr(A_CTRL, f_ctrl(cen=1, fdiv=fdiv))
            await tb.wr(A_WDG, f_wdg(1, wds, wdv))
            await tb.idle(40)
            for i in range(6):
                tb.cap ^= 1
                await tb.idle(3 + i)
            await tb.wr(A_STAT, 0x7FFF)
            await tb.idle(25)
            for i in range(6):
                tb.cap ^= 2
                await tb.idle(2 + 2 * i)
            await tb.wr(A_STAT, 0x7FFF)
            await tb.idle(20)
            await tb.wr(A_WDG, f_wdg(0, wds, wdv))
            await tb.idle(10)
            await tb.wr(A_WDG, f_wdg(1, wds, wdv) | 0x03FF0000)
            await tb.idle(6)
            await tb.wr(A_CTRL, f_ctrl(cen=0, fdiv=fdiv))
            await tb.idle(30)
            await tb.wr(A_WDG, f_wdg(1, wds, 1023))
            await tb.idle(20)
            await tb.wr(A_WDG, f_wdg(1, wds, 2))
            await tb.idle(30)


@cocotb.test()
async def test_flags_irq(dut):
    tb = TB().setup(dut, 11)
    await tb.begin()
    tb.watch = [A_STAT] * 5 + [A_MIS] * 3 + [A_CNT] * 3 + [A_IEN, A_CTRL, A_CTRL]
    await tb.wr(A_ARR, 4)
    await tb.wr(A_RCR, 2)
    await tb.wr(A_CCR[1], 2)
    await tb.wr(A_IEN, 0x7FFF)
    await tb.wr(A_CTRL, f_ctrl(cen=1))
    await tb.idle(40)
    for b in range(15):
        await tb.wr(A_STAT, 1 << b)
    await tb.wr(A_STAT, 0xFFFF8000)
    await tb.wr(A_CTRL, f_ctrl(cen=1, irqm=1))
    await tb.idle(40)
    for irqm in (0, 1):
        await tb.wr(A_CTRL, f_ctrl(cen=1, irqm=irqm))
        for b in range(32):
            await tb.wr(A_EVT, 1 << b)
            await tb.idle(3)
            await tb.wr(A_STAT, 0x7FFF)
        for b in range(15):
            await tb.wr(A_IEN, 1 << b)
            await tb.wr(A_EVT, 0xF70F)
            await tb.idle(2)
            await tb.wr(A_STAT, 0x7FFF)
            await tb.idle(2)
        await tb.wr(A_IEN, 0x7FFF)
    await tb.wr(A_RCR, 0)
    await tb.wr(A_CTRL, f_ctrl(cen=1, urs=1))
    await tb.wr(A_EVT, 0x100)
    await tb.wr(A_STAT, 0x7FFF)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(3)
    await tb.rd(A_STAT)
    await tb.idle(20)
    await tb.wr(A_CTRL, f_ctrl(cen=1, udis=1))
    await tb.wr(A_STAT, 0x7FFF)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(20)
    await tb.wr(A_CTRL, f_ctrl(cen=1, opm=1))
    await tb.idle(20)
    await tb.wr(A_CTRL, f_ctrl(cen=1, opm=1))
    await tb.idle(3)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(10)
    await tb.wr(A_CTRL, f_ctrl(cen=1, opm=1, udis=1))
    await tb.idle(20)
    await tb.wr(A_RCR, 3)
    await tb.wr(A_CTRL, f_ctrl(cen=1, opm=1, dr=1))
    await tb.idle(40)
    await tb.wr(A_RCR, 0)
    await tb.wr(A_STAT, 0x7FFF)
    tb.watch = [A_CNT] * 5 + [A_STAT] * 2
    await tb.wr(A_CTRL, f_ctrl(cen=1, uifr=1))
    await tb.idle(15)
    await tb.wr(A_CNT, 0x80000002)
    await tb.idle(5)
    await tb.wr(A_STAT, 0x100)
    await tb.idle(15)
    # set wins over clear, held access cycles
    await tb.wr(A_ARR, 1)
    await tb.wr(A_CCR[0], 1)
    for i in range(30):
        await tb.cyc(1, 1, 1, A_STAT, 0x7FFF)
    for i in range(10):
        await tb.cyc(1, 1, 1, A_EVT, 0x20F if i & 1 else 0x100)
    for i in range(10):
        await tb.cyc(1, 0, 1, A_STAT, 0x7FFF)
        await tb.cyc(0, 1, 1, A_STAT, 0x7FFF)
        await tb.cyc(0, 1, 1, A_EVT, 0xFFFF)
        await tb.cyc(1, 0, 1, A_CTRL, 0)
    await tb.idle(10)


@cocotb.test()
async def test_lock(dut):
    tb = TB().setup(dut, 12)
    await tb.begin()
    tb.watch = [A_STAT] * 4 + [A_BRK] * 3 + A_CCMR + [A_WDG] * 2 + [A_MON, A_CNT]
    for lk in (1, 2, 3):
        for ocpe in (0, 1):
            await tb.reset()
            cm = [f_ccmr(cce=1, ocm=6, pol=0, ccpe=0), f_ccmr(cce=1, ocm=7, pol=1, asy=1),
                  f_ccmr(cce=1, ocm=3, ocx=1, ccpe=1), f_ccmr(cce=1, ccs=1, edge=3, ocm=1, pol=1)]
            await tb.wr(A_ARR, 5)
            for n in range(4):
                await tb.wr(A_CCMR[n], cm[n])
                await tb.wr(A_CCR[n], n + 1)
            await tb.wr(A_WDG, f_wdg(0, 2, 7))
            await tb.wr(A_IEN, 0x4000)
            b0 = f_brk(moe=1, lock=lk, dtg=2, ois=5, aoe=1)
            await tb.wr(A_BRK, b0)
            await tb.wr(A_CTRL, f_ctrl(cen=1, ocpe=ocpe))
            await tb.idle(10)
            await tb.wr(A_BRK, b0)
            await tb.rd(A_STAT)
            await tb.wr(A_BRK, b0 ^ 8)
            await tb.rd(A_STAT)
            await tb.wr(A_BRK, b0)
            await tb.idle(4)
            for bitn in (0, 1, 2, 4, 7, 10, 13, 14, 17, 18, 19, 20, 21, 22):
                await tb.wr(A_BRK, b0 ^ (1 << bitn))
                await tb.rd(A_STAT)
                await tb.wr(A_STAT, 0x7FFF)
            await tb.wr(A_BRK, f_brk(moe=0, lock=0, dtg=7, ois=0xA, bke=1))
            await tb.rd(A_STAT)
            await tb.wr(A_STAT, 0x7FFF)
            await tb.wr(A_BRK, b0)
            await tb.wr(A_WDG, f_wdg(0, 2, 7))
            await tb.rd(A_STAT)
            for v in (f_wdg(1, 2, 7), f_wdg(0, 3, 7), f_wdg(0, 2, 6), f_wdg(0, 2, 7) | 0x02000000,
                      f_wdg(0, 2, 7) | 0xE000):
                await tb.wr(A_WDG, v)
                await tb.rd(A_STAT)
                await tb.wr(A_STAT, 0x7FFF)
            for n in range(4):
                await tb.wr(A_CCMR[n], cm[n])
                await tb.rd(A_STAT)
                for bitn in range(23):
                    await tb.wr(A_CCMR[n], tb.m.ccmr[n] ^ (1 << bitn))
                    await tb.rd(A_STAT)
                    await tb.wr(A_STAT, 0x7FFF)
                    await tb.idle(2)
                await tb.wr(A_CCMR[n], cm[n])
                await tb.idle(8)
                await tb.wr(A_CCMR[n], cm[n] ^ 0x74)
                await tb.idle(12)
                await tb.wr(A_STAT, 0x7FFF)
            for n in range(4):
                await tb.wr(A_CCR[n], 4 - n)
            await tb.idle(30)


@cocotb.test()
async def test_counter_limits(dut):
    tb = TB().setup(dut, 13)
    await tb.begin()
    tb.watch = [A_CNT] * 6 + [A_STAT] * 2 + [A_CTRL] * 2
    await tb.wr(A_ARR, 5)
    await tb.wr(A_CTRL, f_ctrl(cen=1))
    await tb.wr(A_CNT, 0xFFFFFFFD)
    await tb.idle(14)
    await tb.wr(A_CNT, 9)
    await tb.idle(5)
    await tb.wr(A_CTRL, f_ctrl(cen=1, dr=1))
    await tb.wr(A_CNT, 3)
    await tb.idle(12)
    await tb.wr(A_CNT, 0xFFFFFFFF)
    await tb.idle(4)
    await tb.wr(A_ARR, 0)
    await tb.idle(8)
    await tb.wr(A_CTRL, f_ctrl(cen=1, dr=0))
    await tb.idle(8)
    await tb.wr(A_CNT, 0)
    await tb.idle(8)
    await tb.wr(A_ARR, M32)
    await tb.wr(A_CNT, M32 - 2)
    await tb.idle(8)
    await tb.wr(A_CTRL, f_ctrl(cen=1, dr=1))
    await tb.wr(A_CNT, 2)
    await tb.idle(8)
    await tb.wr(A_CTRL, f_ctrl(cen=1, dr=1, arpe=1))
    await tb.wr(A_ARR, 7)
    await tb.wr(A_CNT, 2)
    await tb.idle(25)
    await tb.wr(A_ARR, 3)
    await tb.idle(25)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(10)
    await tb.wr(A_CTRL, 0)
    for cms in (1, 2, 3):
        await tb.wr(A_CTRL, f_ctrl(cen=1, cms=cms))
        await tb.wr(A_ARR, 0)
        await tb.wr(A_CNT, 0)
        await tb.idle(10)
        await tb.wr(A_ARR, 1)
        await tb.idle(12)
        await tb.wr(A_ARR, 3)
        await tb.wr(A_CNT, 7)
        await tb.idle(14)
        await tb.wr(A_CNT, M32)
        await tb.idle(6)
        await tb.wr(A_CNT, 3)
        await tb.idle(14)
        await tb.wr(A_CTRL, f_ctrl(cen=1, cms=cms, dr=1))
        await tb.idle(10)
        await tb.wr(A_EVT, 0x100)
        await tb.idle(10)
        await tb.wr(A_CTRL, f_ctrl(cen=0, cms=0))
        await tb.wr(A_CTRL, f_ctrl(cen=0, cms=0, dr=0))
    await tb.wr(A_CTRL, f_ctrl(cen=1, uifr=1))
    await tb.wr(A_ARR, M32)
    await tb.wr(A_CNT, 0x80000005)
    await tb.idle(5)
    await tb.wr(A_CNT, 0x7FFFFFFE)
    await tb.idle(6)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(4)
    await tb.wr(A_STAT, 0x100)
    await tb.idle(4)
    await tb.wr(A_CTRL, f_ctrl(cen=1))
    await tb.wr(A_ARR, 3)
    await tb.wr(A_PSC, 0xFFFF)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(12)
    await tb.wr(A_PSC, 2)
    await tb.idle(6)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(40)
    await tb.wr(A_PSC, 0)
    await tb.idle(40)
    await tb.wr(A_RCR, 255)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(30)
    await tb.wr(A_RCR, 1)
    await tb.wr(A_EVT, 0x100)
    await tb.idle(30)
    for i in range(20):
        await tb.cyc(1, 1, 1, A_CNT, (i * 7) & 3)
    for i in range(20):
        await tb.cyc(1, 1, 1, A_ARR, 2 + (i & 1))
    await tb.idle(10)


# =====================================================================
# random tests
# =====================================================================

def junk_addr(r, a):
    if r.random() < 0.3:
        a |= r.getrandbits(2) | (r.getrandbits(20) << 12)
    return a


def g_val(r, P, p_small=0.75):
    k = r.random()
    if k < p_small:
        return r.randint(0, P['amax'])
    k = r.random()
    if k < 0.4:
        return r.randint(0, 40)
    if k < 0.55:
        return M32
    if k < 0.7:
        return M32 - r.randint(0, 3)
    if k < 0.85:
        return r.getrandbits(32)
    return 0


def g_ctrl(r, P):
    return f_ctrl(cen=r.random() < 0.9, opm=r.random() < 0.12, dr=r.getrandbits(1),
                  cms=r.choice([0, 0, 0, 1, 2, 3]), arpe=r.getrandbits(1), udis=r.random() < 0.08,
                  urs=r.getrandbits(1), fdiv=r.choices([0, 1, 2, 3], weights=P['fdivw'])[0],
                  ocpe=r.random() < 0.3, ldm=r.random() < 0.25, ldok=r.getrandbits(1),
                  irqm=r.getrandbits(1), uifr=r.random() < 0.3)


def g_ccmr(r, P):
    return f_ccmr(cce=r.random() < 0.85, ccs=r.random() < P['ccs'], pol=r.getrandbits(1),
                  ccpe=r.random() < 0.3, ocm=r.randrange(8), asy=r.random() < 0.2,
                  ocx=r.choice([0, 0, 0, 1, 2, 3]), ics=r.choice([0, 0, 0, 1, 2, 3]),
                  edge=r.choice([1, 2, 3, 3, 3, 0]), icpsc=r.choice([0, 0, 0, 1, 2, 3]),
                  icf=r.choice([0, 0, 0, 0, 1, 1, 2, 3, r.randrange(16)]), ovw=r.getrandbits(1),
                  occe=r.random() < 0.2, crs=r.random() < 0.12)


def g_brk(r, P):
    return f_brk(bke=r.random() < P['bke'], bkp=r.getrandbits(1), aoe=r.random() < 0.6,
                 moe=r.random() < 0.85, ois=r.getrandbits(4),
                 lock=(r.choice([0, 0, 1, 2, 3]) if P['lock'] else 0),
                 dtg=r.choice([0, 0, 0, 1, 2, 3, 4, r.randrange(16)]),
                 bkb=r.choice([0, 0, 1, 3, r.randrange(16)]), rsd=r.randrange(4),
                 bkq=r.random() < 0.3, bkw=r.random() < 0.3, bkh=r.random() < 0.25)


def g_smc(r, P):
    return f_smc(sms=r.choices(range(8), weights=P['smsw'])[0], tinv=r.getrandbits(1), tsel=r.randrange(4),
                 tps=r.choice([0, 0, 0, 1, 2, 3]), tbe=r.getrandbits(1), encm=r.randrange(4))


def g_wdg(r, P):
    return f_wdg(wde=r.random() < P['wde'], wds=r.randrange(4),
                 wdv=r.choice([0, 1, 2, 3, 5, 8, 13, 30, r.randrange(1024)]))


def g_psc(r):
    return r.choice([0, 0, 0, 0, 1, 1, 2, 3, r.randint(0, 20)])


def g_rcr(r):
    return r.choice([0, 0, 0, 1, 1, 2, 3, 7])


def g_evt(r):
    if r.random() < 0.55:
        b = r.choices([0, 1, 2, 3, 8, 9, 10, 12, 13, 14, 15], weights=[3, 3, 3, 3, 4, 4, 1, 3, 3, 3, 3])[0]
        v = 1 << b
    else:
        v = 0
        for b in (0, 1, 2, 3, 8, 9, 12, 13, 14, 15):
            if r.random() < 0.2:
                v |= 1 << b
        if r.random() < 0.05:
            v |= 1 << 10
    if r.random() < 0.3:
        v |= r.getrandbits(16) & 0x08F0
    return v


def g_mask15(r):
    k = r.random()
    if k < 0.3:
        return 0x7FFF
    if k < 0.7:
        return r.getrandbits(15)
    if k < 0.95:
        return 1 << r.randrange(15)
    return 0


BRK_TWEAK_BITS = [0, 1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22]

OPN = ['ctrl', 'evt', 'stat', 'ien', 'cnt', 'arr', 'psc', 'rcr', 'ccr', 'ccmr', 'smc', 'brk', 'wdg',
       'pop', 'read', 'noacc', 'rowr', 'recover', 'burst']
OPW = [9, 9, 6, 3, 3, 4, 2, 2, 6, 8, 4, 5, 3,
       10, 2, 3, 2, 4, 2]


def rand_op(tb, P, depth=0):
    r = tb.rng
    m = tb.m
    k = r.choices(OPN, weights=OPW)[0]
    ops = []

    def W(a, d):
        if r.random() < 0.3:
            d |= r.getrandbits(32) & (M32 ^ WMASK[a])
        ops.append((1, 1, 1, junk_addr(r, a), d))

    if k == 'ctrl':
        j = r.random()
        if j < 0.4:
            W(A_CTRL, g_ctrl(r, P))
        elif j < 0.8:
            W(A_CTRL, m.ctrl ^ (1 << r.randrange(15)))
        else:
            W(A_CTRL, m.ctrl | 1)
    elif k == 'evt':
        W(A_EVT, g_evt(r))
    elif k == 'stat':
        W(A_STAT, g_mask15(r))
    elif k == 'ien':
        W(A_IEN, g_mask15(r))
    elif k == 'cnt':
        j = r.random()
        if j < 0.4:
            W(A_CNT, g_val(r, P))
        elif j < 0.8:
            W(A_CNT, (m.arr_a + r.randint(-2, 2)) & M32)
        else:
            W(A_CNT, r.choice([0, 1, M32, 0x80000000, 0x7FFFFFFF]))
    elif k == 'arr':
        W(A_ARR, g_val(r, P, 0.88))
    elif k == 'psc':
        W(A_PSC, g_psc(r))
    elif k == 'rcr':
        W(A_RCR, g_rcr(r))
    elif k == 'ccr':
        n = r.randrange(4)
        if r.random() < 0.7:
            W(A_CCR[n], g_val(r, P))
        else:
            W(A_CCR[n], (m.cnt + r.randint(0, 4)) & M32)
    elif k == 'ccmr':
        n = r.randrange(4)
        if r.random() < 0.5:
            W(A_CCMR[n], g_ccmr(r, P))
        else:
            W(A_CCMR[n], m.ccmr[n] ^ (1 << r.randrange(23)))
    elif k == 'smc':
        if r.random() < 0.5:
            W(A_SMC, g_smc(r, P))
        else:
            W(A_SMC, m.smc ^ (1 << r.randrange(11)))
    elif k == 'brk':
        j = r.random()
        locked = ((m.brk >> 8) & 3) != 0
        if locked and j < 0.4:
            W(A_BRK, m.brk ^ (r.getrandbits(1) << 3))
        elif j < 0.7:
            W(A_BRK, m.brk ^ (1 << r.choice(BRK_TWEAK_BITS)))
        else:
            W(A_BRK, g_brk(r, P))
    elif k == 'wdg':
        j = r.random()
        if j < 0.3:
            W(A_WDG, m.wdg)
        elif j < 0.6:
            W(A_WDG, m.wdg ^ (1 << r.randrange(13)))
        else:
            W(A_WDG, g_wdg(r, P))
    elif k == 'pop':
        n = r.randrange(4)
        for _ in range(r.choice([1, 1, 1, 2, 3, 6])):
            ops.append((1, 1, 0, junk_addr(r, A_CCR[n]), r.getrandbits(32)))
    elif k == 'read':
        ops.append((1, 1, 0, junk_addr(r, r.choice(WATCH)), r.getrandbits(32)))
    elif k == 'noacc':
        a = r.choice([A_CTRL, A_STAT, A_EVT, A_CNT, A_ARR, A_BRK, A_IEN, A_SMC] + A_CCMR + A_CCR)
        j = r.randrange(5)
        if j == 0:
            ops.append((1, 0, 1, a, r.getrandbits(32)))
        elif j == 1:
            ops.append((0, 1, 1, a, r.getrandbits(32)))
        elif j == 2:
            ops.append((0, 0, 1, a, r.getrandbits(32)))
        elif j == 3:
            ops.append((1, 0, 0, r.choice(A_CCR), 0))
        else:
            ops.append((0, 1, 0, r.choice(A_CCR), 0))
    elif k == 'rowr':
        a = r.choice([A_MIS, A_MON, A_CAPS, 0x58, 0x5C, 0x400, 0xFFC])
        ops.append((1, 1, 1, a, r.getrandbits(32)))
    elif k == 'recover':
        ops.append((1, 1, 1, A_STAT, 0x400))
        ops.append((1, 1, 1, A_BRK, m.brk | 8))
        if r.random() < 0.5:
            ops.append((1, 1, 1, A_CTRL, m.ctrl | 1))
    else:
        if depth < 2:
            for _ in range(r.randint(3, 7)):
                ops.extend(rand_op(tb, P, depth + 1))
    return ops


def make_profile(r):
    P = {}
    P['amax'] = r.choice([3, 6, 10, 15])
    P['ccs'] = r.choice([0.0, 0.15, 0.5, 0.9])
    si = r.randrange(5)
    P['smsw'] = [[20, 2, 2, 2, 2, 2, 2, 2], [3, 2, 3, 2, 2, 3, 1, 1], [2, 1, 1, 1, 1, 1, 8, 8],
                 [1, 1, 1, 1, 1, 1, 1, 1], [10, 3, 3, 1, 1, 3, 0, 0]][si]
    P['quad'] = r.random() < (0.85 if si == 2 else 0.25)
    P['lock'] = r.random() < 0.25
    P['bke'] = r.choice([0.05, 0.3, 0.6])
    P['wde'] = r.choice([0.1, 0.6])
    P['brkquiet'] = r.random() < 0.6
    P['fdivw'] = r.choice([[1, 0, 0, 0], [6, 2, 1, 1]])
    return P


def init_burst(tb, P):
    r = tb.rng
    ops = []

    def W(a, d):
        ops.append((1, 1, 1, a, d))

    W(A_ARR, g_val(r, P, 0.9))
    W(A_PSC, g_psc(r))
    W(A_RCR, g_rcr(r))
    for n in range(4):
        W(A_CCR[n], g_val(r, P, 0.9))
        W(A_CCMR[n], g_ccmr(r, P))
    W(A_SMC, g_smc(r, P))
    W(A_WDG, g_wdg(r, P))
    W(A_IEN, g_mask15(r))
    W(A_BRK, g_brk(r, P) | 8)
    r.shuffle(ops)
    if r.random() < 0.7:
        W(A_EVT, 0x100)
    W(A_CTRL, g_ctrl(r, P) | 1)
    return ops


async def run_random(dut, seed, epochs=8, cyc_per=2200):
    tb = TB().setup(dut, seed)
    await tb.begin()
    r = tb.rng
    for e in range(epochs):
        if e:
            await tb.reset(r.randint(1, 3))
        P = make_profile(r)
        tb.pins_cfg(P)
        queue = deque(init_burst(tb, P))
        p_op = 0.05
        for t in range(cyc_per):
            tb.pins_step()
            if t % 256 == 0:
                p_op = r.choice([0.02, 0.05, 0.12, 0.3])
            if not queue and r.random() < p_op:
                queue.extend(rand_op(tb, P))
            if queue:
                op = queue.popleft()
                await tb.cyc(*op)
            else:
                await tb.cyc(addr=junk_addr(r, r.choice(WATCH)))


@cocotb.test()
async def test_random_0(dut):
    await run_random(dut, 1001)


@cocotb.test()
async def test_random_1(dut):
    await run_random(dut, 2002)


@cocotb.test()
async def test_random_2(dut):
    await run_random(dut, 3003)


@cocotb.test()
async def test_random_3(dut):
    await run_random(dut, 4004)


@cocotb.test()
async def test_random_4(dut):
    await run_random(dut, 5005)


@cocotb.test()
async def test_random_5(dut):
    await run_random(dut, 6006)
