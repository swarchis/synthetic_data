import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF

CTRL, STAT, IEN, MIS, EVT, CNT, PSC, ARR, RCR, MON, SMC, BRK = (
    0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24, 0x28, 0x2C)
CCMR = [0x30, 0x34, 0x38, 0x3C]
CCR = [0x40, 0x44, 0x48, 0x4C]
CAPS = 0x50
WDG = 0x54

ALLREGS = list(range(0, 0x58, 4))
RWREGS = [CTRL, STAT, IEN, EVT, CNT, PSC, ARR, RCR, SMC, BRK, WDG] + CCMR + CCR
OBS = ([STAT] * 4 + [CNT] * 5 + [MON] * 3 + [CAPS] * 2 + [CTRL] * 2 + [BRK] * 2
       + [WDG, MIS, MIS] + CCR + CCMR + [PSC, ARR, RCR, SMC, IEN, EVT, 0x58, 0xFFC, 0x104, 0x814])
WREGS = [EVT, STAT, CNT, ARR, PSC, RCR, CTRL, SMC, BRK, WDG, IEN] + CCR + CCMR + [-1]
WWEIGHTS = [12, 8, 6, 3, 2, 1, 3, 2, 3, 1, 2] + [2] * 4 + [1.5] * 4 + [1.5]


# ----------------------------------------------------------------------------
# Reference model (written directly from the specification)
# ----------------------------------------------------------------------------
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
        s.ent = [[0, 0, 0, 0] for _ in range(4)]
        s.etag = [[0, 0, 0, 0] for _ in range(4)]
        s.wtag = [[0, 0, 0, 0] for _ in range(4)]
        s.wp = [0, 0, 0, 0]
        s.rp = [0, 0, 0, 0]
        s.lvl = [0, 0, 0, 0]
        s.prdata = 0
        s.pwm = 0
        s.irq = 0

    def trgl(s):
        return s.flt[(s.smc >> 4) & 3] ^ ((s.smc >> 3) & 1)

    def mref(s, n):
        return s.ref[n] & (1 - s.ocl[n])

    def read_value(s, idx):
        off = idx * 4
        if off == 0x00:
            return s.ctrl
        if off == 0x04:
            return s.stat
        if off == 0x08:
            return s.ien
        if off == 0x0C:
            return s.stat & s.ien
        if off == 0x14:
            if (s.ctrl >> 14) & 1:
                return (s.cnt & 0x7FFFFFFF) | (((s.stat >> 8) & 1) << 31)
            return s.cnt
        if off == 0x18:
            return s.psc
        if off == 0x1C:
            return s.arr
        if off == 0x20:
            return s.rcr
        if off == 0x24:
            v = 0
            for n in range(4):
                v |= s.flt[n] << n
                v |= s.mref(n) << (4 + n)
            return v | (s.trgl() << 8)
        if off == 0x28:
            return s.smc
        if off == 0x2C:
            return s.brk
        if 0x30 <= off <= 0x3C:
            return s.ccmr[(off - 0x30) >> 2]
        if 0x40 <= off <= 0x4C:
            n = (off - 0x40) >> 2
            if (s.ccmr[n] >> 1) & 1:
                return s.ent[n][s.rp[n]]
            return s.ent[n][0]
        if off == 0x50:
            v = 0
            for n in range(4):
                r = s.rp[n]
                v |= (s.lvl[n] | (s.etag[n][r] << 4) | (s.wtag[n][r] << 5)) << (8 * n)
            return v
        if off == 0x54:
            return s.wdg | (s.wdc << 16)
        return 0

    def step(s, psel, pen, pwrite, paddr, pwdata, cap):
        idx = (paddr >> 2) & 0x3FF
        off = idx * 4
        wr = bool(psel and pen and pwrite)
        rd = bool(psel and pen and not pwrite)
        n_prdata = s.read_value(idx)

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
        ev = pwdata if (wr and off == 0x10) else 0
        flt = s.flt
        setm = 0
        clr = (pwdata & 0x7FFF) if (wr and off == 0x04) else 0

        # sample tick
        stick = (s.fdc & ((1 << fdiv) - 1)) == 0

        # trigger
        trgl = s.trgl()
        tedge = (trgl == 1 and s.tprev == 0) or (tbe == 1 and trgl == 0 and s.tprev == 1)
        tmask = (1 << tps) - 1
        tevent = (tedge and (s.tpc & tmask) == tmask) or (((ev >> 9) & 1) == 1)

        # quadrature
        a_ch = flt[0] != s.qap
        b_ch = flt[1] != s.qbp
        qstep = a_ch != b_ch
        qdir = 1 if ((a_ch and flt[0] == flt[1]) or (b_ch and flt[0] != flt[1])) else 0
        qerr = a_ch and b_ch
        if encm == 0:
            estep, edir = qstep, qdir
        elif encm == 1:
            estep, edir = (qstep and a_ch), qdir
        elif encm == 2:
            estep, edir = (qstep and b_ch), qdir
        else:
            estep, edir = (flt[0] == 1 and s.qap == 0), flt[1]
        encmode = sms >= 6
        encerr = qerr and encmode and encm != 3

        if sms == 2:
            clk = trgl == 1
        elif sms == 5:
            clk = tevent
        elif encmode:
            clk = estep
        else:
            clk = True

        tick = (cen == 1) and clk and (s.pcnt == s.psc_a)
        D = edir if encmode else dir_
        ovf = tick and D == 0 and s.cnt == s.arr_a
        unf = tick and D == 1 and s.cnt == 0
        wrap = ovf or unf
        Mv = (1 - D) if (wrap and cms != 0) else D
        pend = wrap and s.rcnt == 0

        # capture input path
        mref = [s.mref(n) for n in range(4)]
        X = [0, 0, 0, 0]
        capev = [False, False, False, False]
        n_evc = list(s.evc)
        for n in range(4):
            c = s.ccmr[n]
            m = n ^ 1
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
            se = ((x == 1 and s.prev[n] == 0 and ((c >> 12) & 1) == 1)
                  or (x == 0 and s.prev[n] == 1 and ((c >> 13) & 1) == 1))
            armed = (c & 3) == 3
            pm = (1 << ((c >> 14) & 3)) - 1
            pin = armed and se and (s.evc[n] & pm) == pm
            sw = ((ev >> n) & 1) == 1 and ((c >> 1) & 1) == 1
            capev[n] = pin or sw
            if not armed:
                n_evc[n] = 0
            elif se:
                n_evc[n] = (s.evc[n] + 1) & 7

        caprst = False
        for n in range(4):
            if capev[n] and ((s.ccmr[n] >> 22) & 1):
                caprst = True
        restart = (((ev >> 8) & 1) == 1) or caprst or (tevent and sms in (1, 4, 7))
        update = (pend or restart) and udis == 0
        load = update and (ldm == 0 or ldok == 1)
        rld = s.arr if (load and arpe == 1) else s.arr_a

        # watchdog
        anycap = capev[0] or capev[1] or capev[2] or capev[3]
        act = [tedge, qstep, anycap, tick][wds]
        wdto = stick and wde == 1 and (not act) and s.wdc == wdv

        # break
        brkas = ((bke == 1 and flt[3] != bkp and s.blc == 0)
                 or (((ev >> 10) & 1) == 1)
                 or (bkq == 1 and encerr)
                 or (bkw == 1 and wdto))

        cmscond = cms in (0, 3) or (cms == 1 and Mv == 1) or (cms == 2 and Mv == 0)

        n_ccmr = list(s.ccmr)
        n_ccr_a = list(s.ccr_a)
        n_ocm_a = list(s.ocm_a)
        n_pol_a = list(s.pol_a)
        n_ref = list(s.ref)
        n_ocl = list(s.ocl)
        n_dtc = list(s.dtc)
        n_wp = list(s.wp)
        n_rp = list(s.rp)
        n_lvl = list(s.lvl)
        n_wrl = list(s.wrl)
        n_pwm = 0

        for n in range(4):
            c = s.ccmr[n]
            m = n ^ 1
            cce = c & 1
            ccs = (c >> 1) & 1
            ccpe = (c >> 3) & 1
            wr_ccr = wr and off == 0x40 + 4 * n
            rd_ccr = rd and off == 0x40 + 4 * n
            wr_ccmr = wr and off == 0x30 + 4 * n

            cv = s.ccr_a[m] if (((c >> 7) & 1) == 1 and Mv == 1) else s.ccr_a[n]
            match = tick and ccs == 0 and s.cnt == cv
            forced = (((ev >> (12 + n)) & 1) == 1) and ccs == 0
            refev = match or forced
            if (match and cmscond) or capev[n] or ((ev >> n) & 1):
                setm |= 1 << n

            # active compare value
            if wr_ccr and ccs == 0 and ccpe == 0:
                n_ccr_a[n] = pwdata
            elif load and ccs == 0 and ccpe == 1:
                n_ccr_a[n] = s.ent[n][0]

            # output control
            if wr_ccmr and ocpe == 0 and lock != 3:
                n_ocm_a[n] = (pwdata >> 4) & 7
            elif load and ocpe == 1:
                n_ocm_a[n] = (c >> 4) & 7
            if wr_ccmr and ocpe == 0 and lock < 2:
                n_pol_a[n] = (pwdata >> 2) & 1
            elif load and ocpe == 1:
                n_pol_a[n] = (c >> 2) & 1

            # output reference
            if ccs == 0:
                oa = s.ocm_a[n]
                r = s.ref[n]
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
                        pv = 1 if (cms != 0 or dir_ == 0) else 0
                    elif wrap and cms == 0:
                        pv = 1 - D
                    elif refev:
                        pv = Mv
                    if pv >= 0:
                        r = pv if oa == 6 else 1 - pv
                n_ref[n] = r

            # output clear latch
            if ((c >> 21) & 1) == 0:
                n_ocl[n] = 0
            elif trgl == 1:
                n_ocl[n] = 1
            elif update:
                n_ocl[n] = 0

            # pin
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
            pa = s.pol_a[n]
            if cce == 0 or ccs == 1:
                pp = 0
            elif moe == 0 and s.ofc < dtg:
                pp = pa
            elif moe == 0:
                pp = (ois >> n) & 1
            elif out == 1 and s.dtc[n] >= dtg:
                pp = 1 - pa
            else:
                pp = pa
            n_pwm |= pp << n

            # CCMR write with lock
            if wr_ccmr:
                if lock < 2:
                    prot = 0
                elif lock == 2:
                    prot = 0x4
                else:
                    prot = 0x3FC
                d = pwdata & 0x7FFFFF
                if (d ^ c) & prot:
                    setm |= 1 << 14
                n_ccmr[n] = (c & prot) | (d & (0x7FFFFF ^ prot))
            if wr_ccr and ccs == 1:
                setm |= 1 << 14

            # capture FIFO
            lv = s.lvl[n]
            ovw = (c >> 20) & 1
            ce = capev[n]
            pop = rd_ccr and ccs == 1 and lv != 0
            if rd_ccr and ccs == 1 and lv <= 1:
                clr |= 1 << n
            stored = ce and (lv < 4 or ovw == 1)
            lost = ce and lv == 4 and ovw == 0
            drop = ce and lv == 4 and ovw == 1 and not pop
            if lost or drop:
                setm |= 1 << (4 + n)
            if stored:
                w = s.wp[n]
                s.ent[n][w] = s.cnt
                s.etag[n][w] = X[n]
                s.wtag[n][w] = s.wrl[n]
            if wr_ccr and ccs == 0:
                s.ent[n][0] = pwdata
            if ccs == 0:
                n_wp[n] = 0
                n_rp[n] = 0
                n_lvl[n] = 0
            else:
                if stored:
                    n_wp[n] = (s.wp[n] + 1) & 3
                if pop or drop:
                    n_rp[n] = (s.rp[n] + 1) & 3
                if stored and lv < 4 and not pop:
                    n_lvl[n] = lv + 1
                elif pop and not stored:
                    n_lvl[n] = lv - 1

            # wrap latch
            if wrap:
                n_wrl[n] = 1
            elif ce:
                n_wrl[n] = 0

        # CTRL (CEN, LDOK, DIR)
        wr_ctrl = wr and off == 0x00
        if wr_ctrl:
            n_ctrl = (pwdata & 0x7FFB) | (ctrl & 4)
        else:
            n_ctrl = ctrl
            if update:
                n_ctrl &= 0x7FFF ^ 0x1000
            if brkas and bkh == 1:
                n_ctrl &= 0x7FFE
            elif tevent and sms in (3, 4):
                n_ctrl |= 1
            elif update and opm == 1:
                n_ctrl &= 0x7FFE
        nd = dir_
        if wr_ctrl and cms == 0 and not encmode:
            nd = (pwdata >> 2) & 1
        elif estep and encmode:
            nd = edir
        elif restart and cms != 0:
            nd = 0
        elif wrap and cms != 0:
            nd = 1 - dir_
        n_ctrl = (n_ctrl & 0x7FFB) | (nd << 2)

        # prescaler
        n_pcnt = s.pcnt
        if restart:
            n_pcnt = 0
        elif clk and cen == 1:
            n_pcnt = 0 if s.pcnt == s.psc_a else (s.pcnt + 1) & 0xFFFF
        n_psc_a = s.psc if load else s.psc_a

        # auto reload
        wr_arr = wr and off == 0x1C
        n_arr_a = s.arr_a
        if wr_arr and arpe == 0:
            n_arr_a = pwdata
        elif load and arpe == 1:
            n_arr_a = s.arr

        # repetition counter
        n_rcnt = s.rcnt
        if restart:
            n_rcnt = s.rcr
        elif wrap:
            n_rcnt = s.rcr if s.rcnt == 0 else s.rcnt - 1

        # counter
        cnt = s.cnt
        if wr and off == 0x14:
            n_cnt = pwdata
        elif restart:
            n_cnt = 0 if (cms != 0 or dir_ == 0) else rld
        elif tick:
            if D == 0:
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

        # BRK register, lock, MOE, RSC, BLC, OFC
        wr_brk = wr and off == 0x2C
        n_brk = brk
        if wr_brk:
            d = pwdata & 0x7FFFFF
            if lock == 0:
                n_brk = (d & 0x7FFFF7) | (brk & 8)
            elif (d ^ brk) & 0x7FFFF7:
                setm |= 1 << 14
        if brkas:
            n_moe = 0
        elif wr_brk and bif == 0:
            n_moe = (pwdata >> 3) & 1
        elif update and aoe == 1 and bif == 0 and s.rsc == 0:
            n_moe = 1
        else:
            n_moe = moe
        n_brk = (n_brk & 0x7FFFF7) | (n_moe << 3)

        n_rsc = s.rsc
        if brkas:
            n_rsc = rsd
        elif update and s.rsc != 0:
            n_rsc = s.rsc - 1

        n_blc = s.blc
        if update:
            n_blc = bkb
        elif s.blc != 0:
            n_blc = s.blc - 1

        n_ofc = s.ofc
        if moe == 1:
            n_ofc = 0
        elif s.ofc < dtg:
            n_ofc = s.ofc + 1

        # WDG
        n_wdg = s.wdg
        if wr and off == 0x54:
            if lock == 0:
                n_wdg = pwdata & 0x1FFF
            elif (pwdata ^ s.wdg) & 0x1FFF:
                setm |= 1 << 14
        n_wdc = s.wdc
        if wde == 0 or act:
            n_wdc = 0
        elif stick:
            n_wdc = 0 if s.wdc == wdv else (s.wdc + 1) & 0x3FF

        # flags
        if update and (pend or urs == 0):
            setm |= 1 << 8
        if tevent:
            setm |= 1 << 9
        if brkas:
            setm |= 1 << 10
        if encerr:
            setm |= 1 << 11
        if estep and encmode and edir != dir_:
            setm |= 1 << 12
        if wdto:
            setm |= 1 << 13
        n_stat = (stat & (0x7FFF ^ clr)) | setm
        if irqm == 0:
            n_irq = 1 if (stat & s.ien) != 0 else 0
        else:
            n_irq = 1 if (setm & s.ien) != 0 else 0

        # input conditioning
        n_flt = list(s.flt)
        n_fcnt = list(s.fcnt)
        if stick:
            for n in range(4):
                icf = (s.ccmr[n] >> 16) & 15
                if s.syn[n] == s.flt[n]:
                    n_fcnt[n] = 0
                elif s.fcnt[n] >= icf:
                    n_flt[n] = s.syn[n]
                    n_fcnt[n] = 0
                else:
                    n_fcnt[n] = s.fcnt[n] + 1
        n_syn = list(s.s1)
        n_s1 = [(cap >> n) & 1 for n in range(4)]

        # commit
        s.tprev = trgl
        if tedge:
            s.tpc = (s.tpc + 1) & 7
        s.qap = flt[0]
        s.qbp = flt[1]
        s.prev = X
        s.evc = n_evc
        s.fdc = (s.fdc + 1) & 7
        s.flt = n_flt
        s.fcnt = n_fcnt
        s.syn = n_syn
        s.s1 = n_s1
        s.ctrl = n_ctrl
        s.stat = n_stat
        s.irq = n_irq
        s.pwm = n_pwm
        s.prdata = n_prdata
        s.cnt = n_cnt
        s.pcnt = n_pcnt
        s.psc_a = n_psc_a
        s.arr_a = n_arr_a
        s.rcnt = n_rcnt
        s.brk = n_brk
        s.rsc = n_rsc
        s.blc = n_blc
        s.ofc = n_ofc
        s.wdg = n_wdg
        s.wdc = n_wdc
        s.ccmr = n_ccmr
        s.ccr_a = n_ccr_a
        s.ocm_a = n_ocm_a
        s.pol_a = n_pol_a
        s.ref = n_ref
        s.ocl = n_ocl
        s.dtc = n_dtc
        s.wp = n_wp
        s.rp = n_rp
        s.lvl = n_lvl
        s.wrl = n_wrl
        if wr:
            if off == 0x08:
                s.ien = pwdata & 0x7FFF
            elif off == 0x18:
                s.psc = pwdata & 0xFFFF
            elif off == 0x1C:
                s.arr = pwdata
            elif off == 0x20:
                s.rcr = pwdata & 0xFF
            elif off == 0x28:
                s.smc = pwdata & 0x7FF


def new_model():
    m = Model()
    m.reset()
    return m


# ----------------------------------------------------------------------------
# Profiles and stimulus generation
# ----------------------------------------------------------------------------
def prof(**kw):
    p = dict(cen=0.9, cms=[0], sms=[0], ccs=0.0, arr_max=9, psc_max=1,
             ocm=[0, 1, 2, 3, 4, 5, 6, 6, 7, 7], icf=[0, 0, 0, 1, 2], fdiv=[0, 0, 0, 1],
             lock=0.0, bke=0.1, bg=0.03, wde=0.1, dtg=[0, 0, 0, 1, 2, 3],
             captog=0.05, captogs=[0.02, 0.05, 0.15, 0.4], capmode='rand',
             wprob=0.08, rprob=0.03, tps=[0, 0, 0, 1, 2, 3], icpsc=[0, 0, 0, 1, 2, 3],
             opm=0.1, udis=0.1, crs=0.05, occe=0.1, ocx=[0, 0, 0, 1, 2, 3], asy=0.15,
             bkflags=0.2, big=0.03, qrate=0.3, qerr=0.02)
    p.update(kw)
    return p


def bit(rng, pr):
    return 1 if rng.random() < pr else 0


def gen(tb, off, p):
    rng = tb.rng
    junk = rng.getrandbits(32) if rng.random() < 0.3 else 0
    if off > 0x54:
        off = off & 0x7C
    if off == CTRL:
        v = (bit(rng, p['cen']) | (bit(rng, p['opm']) << 1) | (bit(rng, 0.5) << 2)
             | (rng.choice(p['cms']) << 3) | (bit(rng, 0.4) << 5) | (bit(rng, p['udis']) << 6)
             | (bit(rng, 0.4) << 7) | (rng.choice(p['fdiv']) << 8) | (bit(rng, 0.3) << 10)
             | (bit(rng, 0.25) << 11) | (bit(rng, 0.5) << 12) | (bit(rng, 0.3) << 13)
             | (bit(rng, 0.3) << 14))
        return v | (junk & 0xFFFF8000)
    if off == STAT:
        r = rng.random()
        if r < 0.3:
            return 0x7FFF | (junk & 0xFFFF8000)
        if r < 0.6:
            return 1 << rng.randrange(15)
        return rng.getrandbits(32) & rng.getrandbits(32)
    if off == IEN:
        r = rng.random()
        if r < 0.35:
            return 0x7FFF
        if r < 0.45:
            return 0
        return rng.getrandbits(32)
    if off == EVT:
        v = (bit(rng, 0.3) << 8) | (bit(rng, 0.15) << 9) | (bit(rng, p['bg']) << 10)
        for n in range(4):
            v |= bit(rng, 0.15) << n
            v |= bit(rng, 0.15) << (12 + n)
        return v | (junk & 0xFFFF08F0)
    if off == CNT or off in CCR:
        if rng.random() < p['big']:
            return rng.choice([0xFFFFFFFF, 0xFFFFFFFE, 0x80000000, 0x7FFFFFFF, 0x10000])
        return rng.randint(0, p['arr_max'] + 1)
    if off == PSC:
        return rng.randint(0, p['psc_max']) | (junk & 0xFFFF0000)
    if off == ARR:
        if rng.random() < p['big']:
            return rng.choice([0xFFFFFFFF, rng.getrandbits(32)])
        return rng.randint(0, p['arr_max'])
    if off == RCR:
        return rng.choice([0, 0, 1, 2, 3]) | (junk & 0xFFFFFF00)
    if off == SMC:
        v = (rng.choice(p['sms']) | (bit(rng, 0.3) << 3) | (rng.randrange(4) << 4)
             | (rng.choice(p['tps']) << 6) | (bit(rng, 0.3) << 8) | (rng.randrange(4) << 9))
        return v | (junk & 0xFFFFF800)
    if off == BRK:
        lock = rng.randint(1, 3) if rng.random() < p['lock'] else 0
        v = (bit(rng, p['bke']) | (bit(rng, 0.3) << 1) | (bit(rng, 0.4) << 2)
             | (bit(rng, 0.85) << 3) | (rng.randrange(16) << 4) | (lock << 8)
             | (rng.choice(p['dtg']) << 10) | (rng.choice([0, 0, 0, 1, 3, 6]) << 14)
             | (rng.choice([0, 0, 1, 2, 3]) << 18) | (bit(rng, p['bkflags']) << 20)
             | (bit(rng, p['bkflags']) << 21) | (bit(rng, p['bkflags']) << 22))
        return v | (junk & 0xFF800000)
    if off in CCMR:
        v = (bit(rng, 0.85) | (bit(rng, p['ccs']) << 1) | (bit(rng, 0.3) << 2)
             | (bit(rng, 0.3) << 3) | (rng.choice(p['ocm']) << 4) | (bit(rng, p['asy']) << 7)
             | (rng.choice(p['ocx']) << 8) | (rng.choice([0, 0, 0, 1, 2, 3]) << 10)
             | (rng.choice([1, 2, 3, 3, 0]) << 12) | (rng.choice(p['icpsc']) << 14)
             | (rng.choice(p['icf']) << 16) | (bit(rng, 0.4) << 20)
             | (bit(rng, p['occe']) << 21) | (bit(rng, p['crs']) << 22))
        return v | (junk & 0xFF800000)
    if off == WDG:
        v = (bit(rng, p['wde']) | (rng.randrange(4) << 1)
             | (rng.choice([0, 1, 2, 3, 5, 9, 17]) << 3))
        return v | (junk & 0xFFFFE000)
    return rng.getrandbits(32)


# ----------------------------------------------------------------------------
# Testbench harness: drives at falling edges, steps the model, compares outputs
# ----------------------------------------------------------------------------
class TB:
    def scr(self, off):
        return off | self.rng.getrandbits(2) | (self.rng.getrandbits(20) << 12)

    def check(self):
        d = self.dut
        m = self.m
        got_rdy = int(d.PREADY.value)
        got_pr = int(d.PRDATA.value)
        got_pwm = int(d.pwm_o.value)
        got_irq = int(d.IRQ.value)
        assert got_rdy == 1, "PREADY not 1 at cycle %d" % self.ncyc
        assert got_pr == m.prdata, "PRDATA mismatch cycle %d addr 0x%x: got 0x%08x exp 0x%08x" % (
            self.ncyc, self.last & 0xFFC, got_pr, m.prdata)
        assert got_pwm == m.pwm, "pwm_o mismatch cycle %d: got 0x%x exp 0x%x" % (
            self.ncyc, got_pwm, m.pwm)
        assert got_irq == m.irq, "IRQ mismatch cycle %d: got %d exp %d" % (
            self.ncyc, got_irq, m.irq)

    def next_cap(self):
        rng = self.rng
        p = self.p
        if self.capmode == 'hold':
            return
        if self.capmode == 'quad':
            if rng.random() < p['qrate']:
                if rng.random() < 0.15:
                    self.qdirn = -self.qdirn
                self.qpos = (self.qpos + self.qdirn) & 3
            if rng.random() < p['qerr']:
                self.qpos = (self.qpos + 2) & 3
            ab = (0, 1, 3, 2)[self.qpos]
            hi = self.cap & 0xC
            for b in (2, 3):
                if rng.random() < p['captog']:
                    hi ^= 1 << b
            self.cap = ab | hi
        else:
            for b in range(4):
                if rng.random() < p['captog']:
                    self.cap ^= 1 << b

    async def init(self):
        d = self.dut
        cocotb.start_soon(Clock(d.PCLK, CLK_NS, "ns").start())
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.PWDATA.value = 0
        d.cap_i.value = 0
        d.PRESETn.value = 0
        await FallingEdge(d.PCLK)
        await FallingEdge(d.PCLK)
        self.m.reset()
        self.check()
        d.PRESETn.value = 1

    async def reset(self, hold=2):
        d = self.dut
        rng = self.rng
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.m.reset()
        self.last = 0
        self.check()
        for _ in range(hold):
            d.PSEL.value = 1
            d.PENABLE.value = 1
            d.PWRITE.value = 1
            d.PADDR.value = rng.choice(RWREGS)
            d.PWDATA.value = rng.getrandbits(32)
            self.cap = rng.getrandbits(4)
            d.cap_i.value = self.cap
            await FallingEdge(d.PCLK)
            self.check()
        if self.capmode == 'hold':
            self.cap = 0
        d.PRESETn.value = 1

    async def cyc(self, psel, pen, pwrite, addr, data):
        d = self.dut
        self.next_cap()
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwrite
        d.PADDR.value = addr
        d.PWDATA.value = data
        d.cap_i.value = self.cap
        self.m.step(psel, pen, pwrite, addr, data, self.cap)
        self.last = addr
        await FallingEdge(d.PCLK)
        self.ncyc += 1
        self.check()

    async def wr(self, off, data, setup=True, hold=1):
        a = self.scr(off)
        if setup:
            await self.cyc(1, 0, 1, a, data)
        for _ in range(hold):
            await self.cyc(1, 1, 1, a, data)

    async def rd(self, off, setup=True, hold=1):
        a = self.scr(off)
        if setup:
            await self.cyc(1, 0, 0, a, self.rng.getrandbits(32))
        for _ in range(hold):
            await self.cyc(1, 1, 0, a, self.rng.getrandbits(32))

    async def idle(self, n=1):
        rng = self.rng
        for _ in range(n):
            o = rng.choice(OBS)
            await self.cyc(0, rng.getrandbits(1), rng.getrandbits(1), self.scr(o),
                           rng.getrandbits(32))

    async def watch(self, n, offs):
        k = len(offs)
        for i in range(n):
            await self.cyc(0, 0, 0, self.scr(offs[i % k]), 0)


def make_tb(dut, seed):
    tb = TB()
    tb.dut = dut
    tb.m = new_model()
    tb.rng = random.Random(seed)
    tb.cap = 0
    tb.ncyc = 0
    tb.last = 0
    tb.p = prof()
    tb.capmode = 'hold'
    tb.qpos = 0
    tb.qdirn = 1
    return tb


async def config(tb, p):
    rng = tb.rng
    o1 = [ARR, PSC, RCR] + CCR
    o2 = [SMC, BRK, WDG, IEN] + CCMR
    rng.shuffle(o1)
    rng.shuffle(o2)
    for off in o1 + o2:
        await tb.wr(off, gen(tb, off, p))
    await tb.wr(EVT, 0x100)
    await tb.wr(CTRL, gen(tb, CTRL, p))


async def random_run(tb, n, p):
    rng = tb.rng
    end = tb.ncyc + n
    while tb.ncyc < end:
        r = rng.random()
        if r < p['wprob']:
            off = rng.choices(WREGS, WWEIGHTS)[0]
            if off < 0:
                off = rng.choice([MIS, MON, CAPS, 0x58, 0xFFC,
                                  rng.choice(RWREGS) | rng.choice([0x80, 0x100, 0x200, 0x400, 0x800])])
            await tb.wr(off, gen(tb, off, p), setup=rng.random() < 0.7,
                        hold=2 if rng.random() < 0.05 else 1)
        elif r < p['wprob'] + p['rprob']:
            off = rng.choice(CCR) if rng.random() < 0.7 else rng.choice(ALLREGS)
            await tb.rd(off, setup=rng.random() < 0.7, hold=2 if rng.random() < 0.1 else 1)
        else:
            await tb.idle(1)


async def run_profile(dut, seed, episodes, ncyc, **kw):
    tb = make_tb(dut, seed)
    await tb.init()
    rng = tb.rng
    for e in range(episodes):
        p = prof(**kw)
        p['wprob'] = rng.choice([0.04, 0.08, 0.15])
        p['rprob'] = rng.choice([0.02, 0.06, 0.2])
        p['arr_max'] = rng.choice([3, 6, 9, 14])
        p['psc_max'] = rng.choice([0, 0, 1, 2])
        p['captog'] = rng.choice(p['captogs'])
        p['qrate'] = rng.choice([0.1, 0.3, 0.6])
        mode = p['capmode']
        if mode == 'any':
            mode = rng.choice(['rand', 'rand', 'quad'])
        tb.p = p
        tb.capmode = mode
        if e > 0 and (((tb.m.brk >> 8) & 3) != 0 or rng.random() < 0.75):
            await tb.reset(hold=rng.randint(1, 3))
        await config(tb, p)
        await random_run(tb, ncyc, p)


# ----------------------------------------------------------------------------
# Directed tests (all checked cycle by cycle against the model)
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_reset_and_readback(dut):
    tb = make_tb(dut, 101)
    await tb.init()
    sweep = ALLREGS + [0x58, 0x5C, 0x60, 0x80, 0x100, 0x104, 0x200, 0x414, 0x800, 0xFFC]
    await tb.watch(len(sweep), sweep)
    for pat in (0xFFFFFFFF, 0x00000000, 0xAAAAAAAA, 0x55555555, 0xFFFFFCFF, 0x0F0F0CF0):
        for rep in range(3):
            await tb.reset()
            await tb.watch(len(sweep), sweep)
            order = list(ALLREGS) + [0x58, 0x100, 0x82C, 0xFFC]
            tb.rng.shuffle(order)
            for off in order:
                await tb.wr(off, pat)
            await tb.watch(len(sweep), sweep)
            for off in ALLREGS:
                await tb.rd(off)
            await tb.watch(len(sweep), sweep)
            tb.rng.shuffle(order)
            for off in order:
                await tb.wr(off, pat ^ 0xFFFFFFFF, setup=False)
            await tb.watch(len(sweep), sweep)


@cocotb.test()
async def test_counter_bits(dut):
    tb = make_tb(dut, 102)
    await tb.init()
    offs = [CNT, STAT, CNT, MON]
    for b in (4, 8, 12, 16, 20, 24, 28, 31):
        await tb.reset()
        base = 1 << b
        await tb.wr(ARR, base + 2)
        await tb.wr(CCR[0], base + 1)
        await tb.wr(CCR[1], 1)
        await tb.wr(CCR[2], base)
        await tb.wr(CCR[3], 0)
        for n in range(4):
            await tb.wr(CCMR[n], 0x31)
        await tb.wr(BRK, 0x8)
        await tb.wr(IEN, 0x7FFF)
        await tb.wr(CNT, (base - 2) & M32)
        await tb.wr(CTRL, 0x1)
        await tb.watch(12, offs)
        await tb.wr(STAT, 0x7FFF)
        await tb.wr(CTRL, 0x0)
        await tb.wr(CNT, base + 1)
        await tb.wr(CTRL, 0x5)
        await tb.watch(8, offs)
        await tb.wr(CNT, 2)
        await tb.watch(8, offs)
        await tb.wr(STAT, 0x7FFF)
        await tb.wr(CTRL, 0x0)
        await tb.wr(CNT, base)
        await tb.wr(CTRL, 0x19)
        await tb.watch(12, offs)
        await tb.wr(CNT, 2)
        await tb.watch(10, offs)
        await tb.wr(CTRL, 0x4001)
        await tb.wr(CNT, 0xFFFFFFFE)
        await tb.watch(6, offs)
        await tb.wr(EVT, 0x100)
        await tb.watch(4, offs)


@cocotb.test()
async def test_prescaler_repetition(dut):
    tb = make_tb(dut, 103)
    await tb.init()
    for b in range(16):
        await tb.wr(CTRL, 0)
        await tb.wr(PSC, 1 << b)
        await tb.wr(EVT, 0x100)
        await tb.wr(CTRL, 1)
        await tb.watch(10, [CNT])
    await tb.reset()
    await tb.wr(PSC, 300)
    await tb.wr(EVT, 0x100)
    await tb.wr(CTRL, 1)
    await tb.watch(950, [CNT, STAT])
    await tb.wr(PSC, 0)
    await tb.watch(320, [CNT, PSC])
    await tb.wr(CTRL, 0x801)
    await tb.wr(PSC, 2)
    await tb.wr(EVT, 0x100)
    await tb.watch(320, [CNT, CTRL])
    await tb.wr(CTRL, 0x1801)
    await tb.wr(EVT, 0x100)
    await tb.watch(20, [CNT, CTRL, STAT])
    # repetition counter, 8 bits
    await tb.reset()
    await tb.wr(ARR, 0)
    await tb.wr(RCR, 0xFF)
    await tb.wr(IEN, 0x100)
    await tb.wr(EVT, 0x100)
    await tb.wr(STAT, 0x7FFF)
    await tb.wr(CTRL, 1)
    await tb.watch(540, [STAT, CNT])
    await tb.wr(STAT, 0x100)
    await tb.wr(RCR, 0x80)
    await tb.watch(420, [STAT, CNT])
    await tb.wr(STAT, 0x100)
    await tb.wr(ARR, 1)
    await tb.wr(CTRL, 5)
    await tb.watch(300, [STAT, CNT])


@cocotb.test()
async def test_filter(dut):
    tb = make_tb(dut, 104)
    await tb.init()
    offs = [MON, CAPS, STAT, MON, CCR[0]]
    for fdiv in range(4):
        for icf in (15, 6, 1, 0):
            await tb.reset()
            tb.cap = 0
            await tb.wr(CTRL, (fdiv << 8) | 1)
            await tb.wr(CCMR[0], (icf << 16) | 0x3003)
            await tb.wr(CCMR[1], ((icf >> 1) << 16) | 0x1003)
            await tb.wr(CCMR[2], 0x2003)
            await tb.wr(CCMR[3], (icf << 16) | 0x3403)
            await tb.wr(SMC, 0x100)
            await tb.wr(IEN, 0x7FFF)
            per = 1 << fdiv
            lng = (icf + 4) * per + 4
            tb.cap = 0xF
            await tb.watch(lng, offs)
            if icf:
                tb.cap = 0
                await tb.watch(icf * per - 1, offs)
                tb.cap = 0xF
                await tb.watch(lng, offs)
            tb.cap = 0x5
            await tb.watch(lng, offs)
            tb.cap = 0xA
            await tb.watch((icf + 1) * per, offs)
            tb.cap = 0
            await tb.watch(lng, offs)


@cocotb.test()
async def test_watchdog(dut):
    tb = make_tb(dut, 105)
    await tb.init()
    offs = [WDG, STAT, WDG, BRK]
    await tb.wr(BRK, (1 << 21) | 0x8)
    await tb.wr(IEN, 0x7FFF)
    await tb.wr(WDG, 1 | (1000 << 3))
    await tb.watch(60, offs)
    await tb.wr(WDG, 1 | (10 << 3))
    await tb.watch(1080, offs)
    await tb.wr(STAT, 0x7FFF)
    await tb.wr(WDG, 1 | (1023 << 3))
    await tb.watch(1100, offs)
    await tb.wr(STAT, 0x7FFF)
    await tb.wr(BRK, (1 << 21) | 0x8)
    for fdiv in (1, 2, 3):
        await tb.wr(CTRL, fdiv << 8)
        await tb.wr(WDG, 1 | (5 << 3))
        await tb.watch(120, offs)
        await tb.wr(STAT, 0x7FFF)
    # activity sources
    await tb.wr(CTRL, 1)
    await tb.wr(PSC, 6)
    await tb.wr(EVT, 0x100)
    await tb.wr(WDG, 1 | (3 << 1) | (4 << 3))
    await tb.watch(60, offs)
    await tb.wr(WDG, 1 | (3 << 1) | (9 << 3))
    await tb.watch(60, offs)
    await tb.wr(WDG, 0)
    await tb.watch(10, offs)
    tb.capmode = 'rand'
    tb.p = prof(captog=0.08)
    for wds in range(4):
        await tb.wr(CCMR[0], 0x3003)
        await tb.wr(WDG, 1 | (wds << 1) | (6 << 3))
        await tb.watch(200, offs + [MON, CAPS])
        await tb.wr(STAT, 0x7FFF)


@cocotb.test()
async def test_outputs_break(dut):
    tb = make_tb(dut, 106)
    await tb.init()
    offs = [STAT, CNT, MON, BRK]
    for dtg in (15, 7, 1, 0):
        await tb.reset()
        tb.cap = 0
        await tb.wr(ARR, 49)
        await tb.wr(CCR[0], 20)
        await tb.wr(CCR[1], 35)
        await tb.wr(CCR[2], 10)
        await tb.wr(CCR[3], 40)
        await tb.wr(CCMR[0], 0x061)
        await tb.wr(CCMR[1], 0x361)
        await tb.wr(CCMR[2], 0x171)
        await tb.wr(CCMR[3], 0x265)
        brk = 0x8 | (0xA << 4) | (dtg << 10) | (15 << 14) | (3 << 18) | 0x4 | 0x1
        await tb.wr(BRK, brk)
        await tb.wr(IEN, 0x7FFF)
        await tb.wr(EVT, 0x100)
        await tb.wr(CTRL, 1)
        await tb.watch(130, offs)
        await tb.wr(EVT, 0x400)
        await tb.watch(40, offs)
        await tb.wr(STAT, 0x400)
        await tb.watch(220, offs)
        tb.cap = 8
        await tb.watch(30, offs)
        tb.cap = 0
        await tb.watch(10, offs)
        await tb.wr(STAT, 0x400)
        await tb.watch(120, offs)
        await tb.wr(BRK, brk)
        await tb.watch(60, offs)
        tb.cap = 8
        await tb.watch(70, offs)
        tb.cap = 0
        await tb.wr(BRK, brk)
        await tb.wr(STAT, 0x7FFF)
        await tb.wr(BRK, brk ^ 0x2)
        await tb.watch(80, offs)


@cocotb.test()
async def test_fifo(dut):
    tb = make_tb(dut, 107)
    await tb.init()
    offs = [CAPS, CCR[0], STAT, CCR[2]]
    await tb.wr(ARR, 0xFFFF)
    await tb.wr(IEN, 0x7FFF)
    await tb.wr(CTRL, 1)
    for ovw in (0, 1):
        await tb.wr(CCMR[0], 0x3003 | (ovw << 20))
        await tb.wr(CCMR[2], 0x3403 | (ovw << 20))
        for i in range(7):
            await tb.wr(EVT, 0x5)
            await tb.watch(3, offs)
        await tb.wr(CCR[0], 0x1234)
        await tb.watch(3, offs)
        for i in range(6):
            await tb.rd(CCR[0])
            await tb.watch(2, offs)
        await tb.rd(CCR[2], hold=6)
        await tb.watch(3, offs)
        await tb.wr(EVT, 0x5, hold=3)
        await tb.rd(CCR[0], setup=False, hold=2)
        await tb.watch(3, offs)
        await tb.wr(STAT, 0x7FFF)
        # pin captures on every cycle, with pops on the same edges
        tb.capmode = 'rand'
        tb.p = prof(captog=1.0)
        await tb.watch(12, offs)
        await tb.rd(CCR[0], hold=8)
        await tb.watch(6, offs)
        await tb.rd(CCR[2], hold=3)
        tb.p = prof(captog=0.3)
        for i in range(40):
            await tb.watch(tb.rng.randint(1, 5), offs)
            await tb.rd(tb.rng.choice([CCR[0], CCR[2]]), hold=tb.rng.randint(1, 2))
        tb.capmode = 'hold'
        await tb.wr(CCMR[0], 0x3001)
        await tb.watch(4, offs)
        await tb.wr(CCR[0], 0x77)
        await tb.watch(4, offs)


# ----------------------------------------------------------------------------
# Constrained-random tests (model-checked every cycle)
# ----------------------------------------------------------------------------
@cocotb.test()
async def test_rand_pwm_edge(dut):
    await run_profile(dut, 201, 22, 450, cms=[0], sms=[0, 0, 0, 1], ccs=0.05)


@cocotb.test()
async def test_rand_pwm_center(dut):
    await run_profile(dut, 202, 22, 450, cms=[1, 2, 3], sms=[0], ccs=0.05, asy=0.4)


@cocotb.test()
async def test_rand_capture(dut):
    await run_profile(dut, 203, 22, 450, ccs=0.75, cms=[0, 0, 1], sms=[0, 0, 1, 4], crs=0.1)


@cocotb.test()
async def test_rand_slave(dut):
    await run_profile(dut, 204, 22, 450, sms=[1, 2, 3, 4, 5], cms=[0, 0, 3], ccs=0.2, occe=0.3,
                      captogs=[0.05, 0.15, 0.4])


@cocotb.test()
async def test_rand_encoder(dut):
    await run_profile(dut, 205, 22, 450, sms=[6, 7, 6, 7, 0], capmode='quad', cms=[0, 0, 0, 1],
                      ccs=0.2, bkflags=0.4, icf=[0, 0, 0, 1], fdiv=[0, 0, 0, 1])


@cocotb.test()
async def test_rand_protect(dut):
    await run_profile(dut, 206, 22, 450, bke=0.6, lock=0.35, wde=0.6, bkflags=0.5, bg=0.15,
                      dtg=[0, 1, 2, 3, 5, 15], sms=[0, 0, 5, 6], ccs=0.15, capmode='any')


@cocotb.test()
async def test_rand_all(dut):
    await run_profile(dut, 207, 26, 450, cms=[0, 0, 1, 2, 3], sms=list(range(8)), ccs=0.4,
                      lock=0.1, bke=0.3, wde=0.3, capmode='any', fdiv=[0, 0, 1, 2, 3],
                      icf=[0, 0, 0, 1, 2, 4])
