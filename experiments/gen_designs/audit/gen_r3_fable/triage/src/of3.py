import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF
PAIR = (1, 0, 3, 2)
PMASK = (0, 1, 3, 7)
GRAY = (0, 1, 3, 2)


# --------------------------------------------------------------------------
# Reference model
# --------------------------------------------------------------------------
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

    def mref(self, n):
        return self.ref[n] & (1 - self.ocl[n])

    def trgl(self):
        s = self.smc
        return self.flt[(s >> 4) & 3] ^ ((s >> 3) & 1)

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
                v |= self.mref(n) << (4 + n)
            return v | (self.trgl() << 8)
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
                r = self.rp[n]
                b = self.lvl[n] | (self.etag[n][r] << 4) | (self.wtag[n][r] << 5)
                v |= b << (8 * n)
            return v
        if idx == 21:
            return self.wdg | (self.wdc << 16)
        return 0

    def step(self, psel, pen, pwr, paddr, pwdata, cap):
        idx = (paddr >> 2) & 0x3FF
        wr = psel == 1 and pen == 1 and pwr == 1
        rd = psel == 1 and pen == 1 and pwr == 0
        wsel = idx if wr else -1
        rsel = idx if rd else -1
        evt = pwdata if wsel == 4 else 0
        new_prdata = self.read_value(idx)

        ctrl = self.ctrl
        cen = ctrl & 1
        opm = (ctrl >> 1) & 1
        dr = (ctrl >> 2) & 1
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
        tps = (smc >> 6) & 3
        tbe = (smc >> 8) & 1
        encm = (smc >> 9) & 3
        b = self.brk
        bke = b & 1
        bkp = (b >> 1) & 1
        aoe = (b >> 2) & 1
        moe = (b >> 3) & 1
        ois = (b >> 4) & 15
        lock = (b >> 8) & 3
        dtg = (b >> 10) & 15
        bkb = (b >> 14) & 15
        rsd = (b >> 18) & 3
        bkq = (b >> 20) & 1
        bkw = (b >> 21) & 1
        bkh = (b >> 22) & 1
        wde = self.wdg & 1
        wds = (self.wdg >> 1) & 3
        wdv = (self.wdg >> 3) & 0x3FF
        flt = self.flt
        ccs = [(c >> 1) & 1 for c in self.ccmr]
        bif = (self.stat >> 10) & 1

        # input conditioning
        new_s1 = [(cap >> n) & 1 for n in range(4)]
        new_syn = list(self.s1)
        stick = (self.fdc & PMASK[fdiv]) == 0
        new_fdc = (self.fdc + 1) & 7
        new_flt = list(flt)
        new_fcnt = list(self.fcnt)
        if stick:
            for n in range(4):
                icf = (self.ccmr[n] >> 16) & 15
                if self.syn[n] == flt[n]:
                    new_fcnt[n] = 0
                elif self.fcnt[n] >= icf:
                    new_flt[n] = self.syn[n]
                    new_fcnt[n] = 0
                else:
                    new_fcnt[n] = self.fcnt[n] + 1

        # trigger
        trgl = self.trgl()
        tedge = (trgl == 1 and self.tprev == 0) or (tbe == 1 and trgl == 0 and self.tprev == 1)
        new_tpc = ((self.tpc + 1) & 7) if tedge else self.tpc
        passes = (self.tpc & PMASK[tps]) == PMASK[tps]
        swtrig = ((evt >> 9) & 1) == 1
        trig_ev = (tedge and passes) or swtrig

        # quadrature
        da = flt[0] != self.qap
        db = flt[1] != self.qbp
        qstep = da != db
        qdir = 1 if ((da and flt[0] == flt[1]) or (db and flt[0] != flt[1])) else 0
        qerr = da and db
        if encm == 0:
            estep = qstep
            edir = qdir
        elif encm == 1:
            estep = qstep and da
            edir = qdir
        elif encm == 2:
            estep = qstep and db
            edir = qdir
        else:
            estep = flt[0] == 1 and self.qap == 0
            edir = flt[1]
        encmode = sms >= 6
        enc_err = bool(qerr and encmode and encm != 3)

        if sms in (0, 1, 3, 4):
            clk = True
        elif sms == 2:
            clk = trgl == 1
        elif sms == 5:
            clk = trig_ev
        else:
            clk = estep

        tick = cen == 1 and clk and self.pcnt == self.psc_a
        D = edir if encmode else dr
        ovf = tick and D == 0 and self.cnt == self.arr_a
        unf = tick and D == 1 and self.cnt == 0
        ou = ovf or unf
        M = (1 - D) if (ou and cms != 0) else D
        pend = ou and self.rcnt == 0
        swupd = ((evt >> 8) & 1) == 1

        # capture events
        mref = [self.mref(n) for n in range(4)]
        X = [0] * 4
        cap_ev = [False] * 4
        new_prev = [0] * 4
        new_evc = [0] * 4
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
            new_prev[n] = x
            sel = (x == 1 and self.prev[n] == 0 and ((c >> 12) & 1) == 1) or \
                  (x == 0 and self.prev[n] == 1 and ((c >> 13) & 1) == 1)
            armed = (c & 1) == 1 and ccs[n] == 1
            if not armed:
                new_evc[n] = 0
            elif sel:
                new_evc[n] = (self.evc[n] + 1) & 7
            else:
                new_evc[n] = self.evc[n]
            pm = PMASK[(c >> 14) & 3]
            pin = armed and sel and (self.evc[n] & pm) == pm
            sw = ((evt >> n) & 1) == 1 and ccs[n] == 1
            cap_ev[n] = bool(pin or sw)
        cap_restart = any(cap_ev[n] and ((self.ccmr[n] >> 22) & 1) == 1 for n in range(4))
        restart = bool(swupd or cap_restart or (trig_ev and sms in (1, 4, 7)))
        upd = bool((pend or restart) and udis == 0)
        load = bool(upd and (ldm == 0 or ldok == 1))

        # watchdog
        act = bool([tedge, qstep, any(cap_ev), tick][wds])
        if wde == 0 or act:
            new_wdc = 0
        elif stick:
            new_wdc = 0 if self.wdc == wdv else (self.wdc + 1) & 0x3FF
        else:
            new_wdc = self.wdc
        wto = bool(stick and wde == 1 and (not act) and self.wdc == wdv)

        # break
        brk_a = (bke == 1 and flt[3] != bkp and self.blc == 0) or ((evt >> 10) & 1) == 1 \
            or (bkq == 1 and enc_err) or (bkw == 1 and wto)

        # time base
        if wsel == 0:
            new_ldok = (pwdata >> 12) & 1
        elif upd:
            new_ldok = 0
        else:
            new_ldok = ldok
        if restart:
            new_pcnt = 0
        elif clk and cen == 1:
            new_pcnt = 0 if self.pcnt == self.psc_a else (self.pcnt + 1) & 0xFFFF
        else:
            new_pcnt = self.pcnt
        new_psc_a = self.psc if load else self.psc_a
        if wsel == 7 and arpe == 0:
            new_arr_a = pwdata
        elif load and arpe == 1:
            new_arr_a = self.arr
        else:
            new_arr_a = self.arr_a
        rld = self.arr if (load and arpe == 1) else self.arr_a
        if restart:
            new_rcnt = self.rcr
        elif ou:
            new_rcnt = self.rcr if self.rcnt == 0 else self.rcnt - 1
        else:
            new_rcnt = self.rcnt
        if wsel == 5:
            new_cnt = pwdata
        elif restart:
            new_cnt = 0 if (cms != 0 or dr == 0) else rld
        elif tick:
            if D == 0:
                if self.cnt == self.arr_a:
                    new_cnt = 0 if cms == 0 else (self.cnt - 1) & M32
                else:
                    new_cnt = (self.cnt + 1) & M32
            else:
                if self.cnt == 0:
                    new_cnt = rld if cms == 0 else 1
                else:
                    new_cnt = (self.cnt - 1) & M32
        else:
            new_cnt = self.cnt
        if wsel == 0 and cms == 0 and not encmode:
            new_dir = (pwdata >> 2) & 1
        elif estep and encmode:
            new_dir = edir
        elif restart and cms != 0:
            new_dir = 0
        elif ou and cms != 0:
            new_dir = 1 - dr
        else:
            new_dir = dr
        if wsel == 0:
            new_cen = pwdata & 1
        elif brk_a and bkh == 1:
            new_cen = 0
        elif trig_ev and sms in (3, 4):
            new_cen = 1
        elif upd and opm == 1:
            new_cen = 0
        else:
            new_cen = cen

        setf = 0
        clrf = (pwdata & 0x7FFF) if wsel == 1 else 0
        pef = False

        # compare channels and outputs
        new_ccr_a = list(self.ccr_a)
        new_ocm_a = list(self.ocm_a)
        new_pol_a = list(self.pol_a)
        new_ref = list(self.ref)
        new_ocl = list(self.ocl)
        new_dtc = list(self.dtc)
        new_ccmr = list(self.ccmr)
        new_ent = [list(e) for e in self.ent]
        new_etag = [list(e) for e in self.etag]
        new_wtag = [list(e) for e in self.wtag]
        new_wp = list(self.wp)
        new_rp = list(self.rp)
        new_lvl = list(self.lvl)
        new_wrl = list(self.wrl)
        npwm = 0
        for n in range(4):
            c = self.ccmr[n]
            m = PAIR[n]
            asy = (c >> 7) & 1
            cv = self.ccr_a[m] if (asy == 1 and M == 1) else self.ccr_a[n]
            match = tick and ccs[n] == 0 and self.cnt == cv
            if match and (cms in (0, 3) or (cms == 1 and M == 1) or (cms == 2 and M == 0)):
                setf |= 1 << n
            forced = ((evt >> (12 + n)) & 1) == 1 and ccs[n] == 0
            refev = bool(match or forced)

            # compare value / preload
            if wsel == 16 + n and ccs[n] == 0:
                new_ent[n][0] = pwdata
            if wsel == 16 + n and ccs[n] == 1:
                pef = True
            if wsel == 16 + n and ccs[n] == 0 and ((c >> 3) & 1) == 0:
                new_ccr_a[n] = pwdata
            elif load and ccs[n] == 0 and ((c >> 3) & 1) == 1:
                new_ccr_a[n] = self.ent[n][0]

            # output control
            if wsel == 12 + n and ocpe == 0 and lock != 3:
                new_ocm_a[n] = (pwdata >> 4) & 7
            elif load and ocpe == 1:
                new_ocm_a[n] = (c >> 4) & 7
            if wsel == 12 + n and ocpe == 0 and lock < 2:
                new_pol_a[n] = (pwdata >> 2) & 1
            elif load and ocpe == 1:
                new_pol_a[n] = (c >> 2) & 1

            # reference
            if ccs[n] == 0:
                o = self.ocm_a[n]
                if restart:
                    pev = True
                    pv = 1 if (cms != 0 or dr == 0) else 0
                elif ou and cms == 0:
                    pev = True
                    pv = 1 - D
                elif refev:
                    pev = True
                    pv = M
                else:
                    pev = False
                    pv = 0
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
                elif o == 6:
                    if pev:
                        r = pv
                elif o == 7:
                    if pev:
                        r = 1 - pv
                new_ref[n] = r

            # output clear
            if ((c >> 21) & 1) == 0:
                new_ocl[n] = 0
            elif trgl == 1:
                new_ocl[n] = 1
            elif upd:
                new_ocl[n] = 0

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
                new_dtc[n] = 0
            elif self.dtc[n] < dtg:
                new_dtc[n] = self.dtc[n] + 1
            pa = self.pol_a[n]
            if (c & 1) == 0 or ccs[n] == 1:
                p = 0
            elif moe == 0 and self.ofc < dtg:
                p = pa
            elif moe == 0:
                p = (ois >> n) & 1
            elif out == 1 and self.dtc[n] >= dtg:
                p = 1 - pa
            else:
                p = pa
            npwm |= p << n

            # CCMR write with lock
            if wsel == 12 + n:
                if lock < 2:
                    prot = 0
                elif lock == 2:
                    prot = 0x4
                else:
                    prot = 0x3FC
                new_ccmr[n] = (pwdata & 0x7FFFFF & ~prot) | (c & prot)
                if (pwdata ^ c) & prot:
                    pef = True

            # FIFO
            ovw = (c >> 20) & 1
            lv = self.lvl[n]
            rdccr = rsel == 16 + n
            pop = rdccr and ccs[n] == 1 and lv != 0
            if rdccr and ccs[n] == 1 and lv <= 1:
                clrf |= 1 << n
            ce = cap_ev[n]
            stored = ce and (lv < 4 or ovw == 1)
            lost = ce and lv == 4 and ovw == 0
            drop = ce and lv == 4 and ovw == 1 and not pop
            if lost or drop:
                setf |= 1 << (4 + n)
            if ce:
                setf |= 1 << n
            if stored:
                w = self.wp[n]
                new_ent[n][w] = self.cnt
                new_etag[n][w] = X[n]
                new_wtag[n][w] = self.wrl[n]
            if ccs[n] == 0:
                new_wp[n] = 0
                new_rp[n] = 0
                new_lvl[n] = 0
            else:
                if stored:
                    new_wp[n] = (self.wp[n] + 1) & 3
                if pop or drop:
                    new_rp[n] = (self.rp[n] + 1) & 3
                if stored and lv < 4 and not pop:
                    new_lvl[n] = lv + 1
                elif pop and not stored:
                    new_lvl[n] = lv - 1
            if ou:
                new_wrl[n] = 1
            elif ce:
                new_wrl[n] = 0

        setf |= evt & 0xF

        if moe == 1:
            new_ofc = 0
        elif self.ofc < dtg:
            new_ofc = self.ofc + 1
        else:
            new_ofc = self.ofc

        if upd:
            new_blc = bkb
        elif self.blc != 0:
            new_blc = self.blc - 1
        else:
            new_blc = self.blc

        if brk_a:
            new_moe = 0
        elif wsel == 11 and bif == 0:
            new_moe = (pwdata >> 3) & 1
        elif upd and aoe == 1 and bif == 0 and self.rsc == 0:
            new_moe = 1
        else:
            new_moe = moe

        if brk_a:
            new_rsc = rsd
        elif upd and self.rsc != 0:
            new_rsc = self.rsc - 1
        else:
            new_rsc = self.rsc

        new_brk = b
        if wsel == 11:
            if lock == 0:
                new_brk = (pwdata & 0x7FFFF7) | (b & 8)
            elif (pwdata ^ b) & 0x7FFFF7:
                pef = True
        new_brk = (new_brk & ~8) | (new_moe << 3)

        new_wdg = self.wdg
        if wsel == 21:
            if lock == 0:
                new_wdg = pwdata & 0x1FFF
            elif (pwdata ^ self.wdg) & 0x1FFF:
                pef = True

        # flags
        if upd and (pend or urs == 0):
            setf |= 1 << 8
        if trig_ev:
            setf |= 1 << 9
        if brk_a:
            setf |= 1 << 10
        if enc_err:
            setf |= 1 << 11
        if estep and encmode and edir != dr:
            setf |= 1 << 12
        if wto:
            setf |= 1 << 13
        if pef:
            setf |= 1 << 14
        new_stat = (self.stat & ~clrf & 0x7FFF) | setf

        if irqm == 0:
            new_irq = 1 if (self.stat & self.ien) != 0 else 0
        else:
            new_irq = 1 if (setf & self.ien) != 0 else 0

        # control register
        base = (pwdata & 0x6FFA) if wsel == 0 else (ctrl & 0x6FFA)
        new_ctrl = base | new_cen | (new_dir << 2) | (new_ldok << 12)

        # commit
        self.ctrl = new_ctrl
        self.stat = new_stat
        if wsel == 2:
            self.ien = pwdata & 0x7FFF
        self.cnt = new_cnt
        if wsel == 6:
            self.psc = pwdata & 0xFFFF
        if wsel == 7:
            self.arr = pwdata
        if wsel == 8:
            self.rcr = pwdata & 0xFF
        if wsel == 10:
            self.smc = pwdata & 0x7FF
        self.brk = new_brk
        self.ccmr = new_ccmr
        self.wdg = new_wdg
        self.wdc = new_wdc
        self.psc_a = new_psc_a
        self.pcnt = new_pcnt
        self.arr_a = new_arr_a
        self.rcnt = new_rcnt
        self.ccr_a = new_ccr_a
        self.ocm_a = new_ocm_a
        self.pol_a = new_pol_a
        self.ref = new_ref
        self.ocl = new_ocl
        self.dtc = new_dtc
        self.ofc = new_ofc
        self.blc = new_blc
        self.rsc = new_rsc
        self.s1 = new_s1
        self.syn = new_syn
        self.flt = new_flt
        self.fcnt = new_fcnt
        self.fdc = new_fdc
        self.tprev = trgl
        self.tpc = new_tpc
        self.qap = flt[0]
        self.qbp = flt[1]
        self.prev = new_prev
        self.evc = new_evc
        self.wrl = new_wrl
        self.ent = new_ent
        self.etag = new_etag
        self.wtag = new_wtag
        self.wp = new_wp
        self.rp = new_rp
        self.lvl = new_lvl
        self.prdata = new_prdata
        self.pwm = npwm
        self.irq = new_irq


# --------------------------------------------------------------------------
# Stimulus
# --------------------------------------------------------------------------
WR_DEF = [(0, 4), (1, 4), (2, 2), (3, 1), (4, 6), (5, 3), (6, 2), (7, 3), (8, 2), (9, 1),
          (10, 2), (11, 3), (12, 2), (13, 2), (14, 2), (15, 2), (16, 3), (17, 3), (18, 3),
          (19, 3), (20, 1), (21, 2), (22, 1)]

DEF = dict(
    cms=[0, 0, 1, 2, 3], cen=0.85, udis0=0.85, opm0=0.85, fdiv0=0.6, sms=[0],
    arr_lo=2, arr_hi=40, ccs=0.5, ocm=list(range(8)), icf=[0, 0, 1, 2, 3, 15],
    lock0=1.0, moe=0.8, bke=0.2, bkq=0.3, bkw=0.3, bkh=0.3, wde=0.3, crs=0.1, occe=0.2,
    bg=0.03, ug=0.08, tg=0.1, ccg=0.15, foc=0.15,
    cp=0.03, capmode='rand', qp=0.15, qerr=0.0,
    rd=0.45, rdw=None, idle=4, hold=0.03, wr=WR_DEF,
)


def mkprof(over):
    p = dict(DEF)
    p.update(over)
    return p


def addr_of(rng, idx):
    a = idx << 2
    if rng.random() < 0.3:
        a |= rng.getrandbits(2)
    if rng.random() < 0.3:
        a |= rng.getrandbits(20) << 12
    return a & M32


def rv(rng, idx, P):
    j = rng.getrandbits(32)
    if idx == 0:
        v = j
        v = (v | 1) if rng.random() < P['cen'] else (v & ~1)
        if rng.random() < P['udis0']:
            v &= ~0x40
        if rng.random() < P['opm0']:
            v &= ~2
        v = (v & ~0x18) | (rng.choice(P['cms']) << 3)
        if rng.random() < P['fdiv0']:
            v &= ~0x300
        return v & M32
    if idx == 2:
        return M32 if rng.random() < 0.3 else j
    if idx == 4:
        v = j & 0xFFFF08F0
        for n in range(4):
            if rng.random() < P['ccg']:
                v |= 1 << n
            if rng.random() < P['foc']:
                v |= 1 << (12 + n)
        if rng.random() < P['ug']:
            v |= 0x100
        if rng.random() < P['tg']:
            v |= 0x200
        if rng.random() < P['bg']:
            v |= 0x400
        return v & M32
    if idx == 5:
        if rng.random() < 0.85:
            return rng.randrange(0, P['arr_hi'] + 4)
        return j
    if idx == 6:
        return (rng.choice([0, 0, 0, 0, 1, 1, 2, 3]) | (j & 0xFFFF0000)) & M32
    if idx == 7:
        if rng.random() < 0.9:
            return rng.randrange(P['arr_lo'], P['arr_hi'])
        return rng.choice([0, 1, M32, j])
    if idx == 8:
        return (rng.choice([0, 0, 1, 2, 3]) | (j & 0xFFFFFF00)) & M32
    if idx == 10:
        v = (j & ~7) | rng.choice(P['sms'])
        if rng.random() < 0.6:
            v &= ~0xC0
        return v & M32
    if idx == 11:
        v = j
        if rng.random() < P['lock0']:
            v &= ~0x300
        v = (v | 8) if rng.random() < P['moe'] else (v & ~8)
        if rng.random() >= P['bke']:
            v &= ~1
        if rng.random() >= P['bkq']:
            v &= ~(1 << 20)
        if rng.random() >= P['bkw']:
            v &= ~(1 << 21)
        if rng.random() >= P['bkh']:
            v &= ~(1 << 22)
        dtg = rng.choice([0, 0, 1, 2, 3, rng.randrange(16)])
        v = (v & ~(0xF << 10)) | (dtg << 10)
        return v & M32
    if 12 <= idx <= 15:
        v = j
        v = (v | 2) if rng.random() < P['ccs'] else (v & ~2)
        v = (v | 1) if rng.random() < 0.85 else (v & ~1)
        v = (v & ~0x70) | (rng.choice(P['ocm']) << 4)
        v = (v & ~(0xF << 16)) | (rng.choice(P['icf']) << 16)
        if rng.random() >= P['crs']:
            v &= ~(1 << 22)
        if rng.random() >= P['occe']:
            v &= ~(1 << 21)
        if rng.random() < 0.5:
            v &= ~(3 << 14)
        return v & M32
    if 16 <= idx <= 19:
        if rng.random() < 0.9:
            return rng.randrange(0, P['arr_hi'] + 2)
        return j
    if idx == 21:
        v = j
        v = (v | 1) if rng.random() < P['wde'] else (v & ~1)
        v = (v & ~(0x3FF << 3)) | (rng.randrange(0, 12) << 3)
        return v & M32
    return j


class Stim:
    def __init__(self, rng, P):
        self.rng = rng
        self.P = P
        self.cyc = []
        self.cap = 0
        self.q = 0
        self.qd = 1

    def nc(self):
        rng = self.rng
        P = self.P
        if P['capmode'] == 'quad':
            if rng.random() < P['qp']:
                if rng.random() < 0.15:
                    self.qd = -self.qd
                self.q = (self.q + self.qd) & 3
            if rng.random() < P['qerr']:
                self.q = (self.q + 2) & 3
            hi = self.cap & 0xC
            for bb in (2, 3):
                if rng.random() < P['cp']:
                    hi ^= 1 << bb
            self.cap = hi | GRAY[self.q]
        else:
            for bb in range(4):
                if rng.random() < P['cp']:
                    self.cap ^= 1 << bb
        return self.cap

    def idle(self, n):
        rng = self.rng
        for _ in range(n):
            if rng.random() < 0.05:
                idx = rng.randrange(22, 1024)
            else:
                idx = rng.randrange(0, 22)
            a = addr_of(rng, idx)
            d = rng.getrandbits(32)
            if rng.random() < 0.85:
                t = (0, rng.getrandbits(1), rng.getrandbits(1), a, d, self.nc())
            else:
                t = (1, 0, rng.getrandbits(1), a, d, self.nc())
            self.cyc.append(t)

    def write(self, idx, data):
        rng = self.rng
        if idx == 22:
            idx = rng.randrange(22, 1024)
        a = addr_of(rng, idx)
        self.cyc.append((1, 0, 1, a, data, self.nc()))
        self.cyc.append((1, 1, 1, a, data, self.nc()))
        if rng.random() < self.P['hold']:
            self.cyc.append((1, 1, 1, a, data, self.nc()))

    def read(self, idx):
        rng = self.rng
        a = addr_of(rng, idx)
        d = rng.getrandbits(32)
        self.cyc.append((1, 0, 0, a, d, self.nc()))
        self.cyc.append((1, 1, 0, a, d, self.nc()))
        if rng.random() < self.P['hold']:
            self.cyc.append((1, 1, 0, a, d, self.nc()))


def pick_read(rng, P):
    if rng.random() < 0.05:
        return rng.randrange(22, 1024)
    if P['rdw'] is not None:
        return rng.choices(range(22), weights=P['rdw'])[0]
    return rng.randrange(0, 22)


def gen(rng, P, ncycles, init):
    s = Stim(rng, P)
    for idx, v in init:
        s.write(idx, v & M32)
        s.idle(rng.randrange(0, 2))
    regs = [w[0] for w in P['wr']]
    wts = [w[1] for w in P['wr']]
    while len(s.cyc) < ncycles:
        if rng.random() < P['rd']:
            s.read(pick_read(rng, P))
        else:
            idx = rng.choices(regs, weights=wts)[0]
            s.write(idx, rv(rng, idx, P))
        s.idle(rng.randrange(0, P['idle'] + 1))
    return s.cyc


# --------------------------------------------------------------------------
# Harness
# --------------------------------------------------------------------------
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
    return Model()


def check(dut, m, cyc):
    rdy = int(dut.PREADY.value)
    pr = int(dut.PRDATA.value)
    pw = int(dut.pwm_o.value)
    irq = int(dut.IRQ.value)
    assert rdy == 1, f"cycle {cyc}: PREADY {rdy}"
    assert pr == m.prdata, f"cycle {cyc}: PRDATA {hex(pr)} expected {hex(m.prdata)}"
    assert pw == m.pwm, f"cycle {cyc}: pwm_o {hex(pw)} expected {hex(m.pwm)}"
    assert irq == m.irq, f"cycle {cyc}: IRQ {irq} expected {m.irq}"


async def run(dut, m, cycles):
    for i, c in enumerate(cycles):
        check(dut, m, i)
        psel, pen, pwr, addr, data, cap = c
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwr
        dut.PADDR.value = addr
        dut.PWDATA.value = data
        dut.cap_i.value = cap
        m.step(psel, pen, pwr, addr, data, cap)
        await FallingEdge(dut.PCLK)
    check(dut, m, len(cycles))


# --------------------------------------------------------------------------
# Profiles
# --------------------------------------------------------------------------
PWM = dict(
    cms=[0, 0, 0, 1, 2, 3], sms=[0], ccs=0.05, ocm=[6, 7, 6, 7, 6, 7, 1, 2, 3, 4, 5, 0],
    bke=0.0, bkq=0.0, bkw=0.0, bkh=0.0, wde=0.0, bg=0.01, ug=0.03, tg=0.05, crs=0.0,
    occe=0.15, arr_lo=4, arr_hi=30, cp=0.02,
    wr=[(0, 2), (1, 3), (2, 1), (4, 4), (5, 1), (6, 1), (7, 2), (8, 1), (11, 2), (12, 2),
        (13, 2), (14, 2), (15, 2), (16, 4), (17, 4), (18, 4), (19, 4), (21, 1), (22, 1)],
)


def init_pwm(rng):
    lst = [(7, 24), (6, 0),
           (11, 8 | 4 | (2 << 10) | (rng.getrandbits(4) << 4)), (2, 0x7FFF)]
    for n in range(4):
        v = 1 | (rng.choice([6, 7]) << 4) | (rng.getrandbits(1) << 2) | \
            (rng.getrandbits(1) << 3) | (rng.choice([0, 0, 1, 2, 3]) << 8)
        lst.append((12 + n, v))
        lst.append((16 + n, rng.randrange(0, 26)))
    lst.append((0, 1 | (rng.choice([0, 1, 2, 3]) << 3)))
    return lst


CAP_RDW = [1] * 22
for _i in (16, 17, 18, 19):
    CAP_RDW[_i] = 6
CAP_RDW[20] = 4
CAP_RDW[1] = 3

CAP = dict(
    ccs=0.9, cp=0.06, sms=[0, 0, 0, 1, 2], arr_lo=20, arr_hi=200, rd=0.6, rdw=CAP_RDW,
    icf=[0, 0, 1, 2], crs=0.08, ug=0.03, ccg=0.15, bke=0.0, bkw=0.0, bkq=0.0,
    wr=[(0, 2), (1, 3), (2, 1), (4, 5), (5, 1), (7, 1), (10, 1), (12, 2), (13, 2), (14, 2),
        (15, 2), (16, 2), (17, 2), (18, 2), (19, 2), (21, 1), (22, 1)],
)


def init_cap(rng):
    lst = [(7, 150), (2, rng.getrandbits(15))]
    for n in range(4):
        v = 1 | 2 | (rng.randrange(1, 4) << 12) | (rng.randrange(4) << 10) | \
            (rng.choice([0, 0, 1, 2]) << 14) | (rng.choice([0, 1, 2]) << 16) | \
            (rng.getrandbits(1) << 20)
        lst.append((12 + n, v))
    lst.append((0, 1))
    return lst


ENC = dict(
    sms=[6, 6, 7], capmode='quad', qp=0.2, qerr=0.02, cp=0.01, cms=[0, 0, 1, 3],
    icf=[0, 0, 0, 1], fdiv0=0.85, bkq=0.3, bkh=0.2, bke=0.0, arr_lo=5, arr_hi=40, wde=0.4,
    wr=[(0, 2), (1, 3), (2, 1), (4, 3), (5, 1), (7, 2), (8, 1), (10, 2), (11, 1), (12, 1),
        (13, 1), (14, 2), (15, 2), (16, 2), (17, 2), (18, 2), (19, 2), (21, 2)],
)


def init_enc(rng):
    return [(10, rng.choice([6, 7]) | (rng.randrange(4) << 9) | (2 << 4)),
            (7, 40), (2, rng.getrandbits(15)), (12, 0x10), (13, 0x10), (0, 1)]


SLV = dict(sms=[1, 2, 3, 4, 5], cp=0.05, opm0=0.6, icf=[0, 0, 1], ug=0.03, tg=0.1,
           arr_lo=3, arr_hi=25)


def init_slv(rng):
    return [(10, rng.choice([1, 2, 3, 4, 5]) | (rng.randrange(4) << 4)), (7, 12),
            (2, rng.getrandbits(15)), (0, 1)]


PROT = dict(
    bke=0.6, bkh=0.3, bkq=0.3, bkw=0.5, lock0=0.92, wde=0.6, cp=0.03, sms=[0, 6],
    ocm=[6, 7, 3, 5], ccs=0.15, bg=0.04, ug=0.05, arr_lo=3, arr_hi=20,
    wr=[(0, 2), (1, 3), (2, 1), (4, 4), (5, 1), (7, 1), (10, 1), (11, 5), (12, 2), (13, 2),
        (14, 2), (15, 2), (16, 2), (17, 2), (18, 2), (19, 2), (21, 4), (22, 1)],
)


def init_prot(rng):
    lst = [(7, 15), (2, rng.getrandbits(15)),
           (11, 1 | 4 | 8 | (rng.getrandbits(4) << 4) | (1 << 10) | (3 << 14) | (1 << 18)),
           (21, 1 | (5 << 3))]
    for n in range(4):
        lst.append((12 + n, 1 | (rng.choice([6, 7]) << 4)))
        lst.append((16 + n, rng.randrange(0, 15)))
    lst.append((0, 1 | (1 << 10)))
    return lst


CHAOS = dict(sms=list(range(8)), cp=0.05)


def init_chaos(rng):
    return [(7, 20), (0, 1)]


async def random_test(dut, seed, over, initf, ncyc):
    m = await start(dut)
    rng = random.Random(seed)
    P = mkprof(over)
    await run(dut, m, gen(rng, P, ncyc, initf(rng)))


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------
@cocotb.test()
async def test_reset_values(dut):
    m = await start(dut)
    rng = random.Random(5)
    P = mkprof({})
    s = Stim(rng, P)
    for idx in list(range(24)) + [0x3FF, 0x100, 0x55]:
        s.read(idx)
        s.idle(1)
    # address aliasing via upper bits / low bits
    for idx in range(22):
        a = (idx << 2) | 3 | (0xABCDE << 12)
        s.cyc.append((0, 0, 0, a, 0, 0))
    await run(dut, m, s.cyc)


@cocotb.test()
async def test_pwm(dut):
    await random_test(dut, 101, PWM, init_pwm, 7000)


@cocotb.test()
async def test_capture(dut):
    await random_test(dut, 202, CAP, init_cap, 7000)


@cocotb.test()
async def test_encoder(dut):
    await random_test(dut, 303, ENC, init_enc, 7000)


@cocotb.test()
async def test_slave(dut):
    await random_test(dut, 404, SLV, init_slv, 6000)


@cocotb.test()
async def test_protection(dut):
    await random_test(dut, 505, PROT, init_prot, 7000)


@cocotb.test()
async def test_chaos(dut):
    await random_test(dut, 606, CHAOS, init_chaos, 7000)


@cocotb.test()
async def test_async_reset(dut):
    m = await start(dut)
    rng = random.Random(707)
    P = mkprof(PWM)
    cyc = gen(rng, P, 1500, init_pwm(rng))
    cyc.append((1, 0, 1, 0x1C, 0xABCD1234, 0))
    cyc.append((1, 1, 1, 0x1C, 0xABCD1234, 0))
    cyc.append((0, 0, 0, 0x1C, 0, 0))
    cyc.append((0, 0, 0, 0x1C, 0, 0))
    await run(dut, m, cyc)
    # hold a write to CTRL on the bus, assert reset away from a rising edge
    dut.PSEL.value = 1
    dut.PENABLE.value = 1
    dut.PWRITE.value = 1
    dut.PADDR.value = 0
    dut.PWDATA.value = 0x7FFF
    dut.cap_i.value = 0xF
    await Timer(2, "ns")
    dut.PRESETn.value = 0
    await Timer(1, "ns")
    assert int(dut.PRDATA.value) == 0, "PRDATA not cleared asynchronously"
    assert int(dut.pwm_o.value) == 0, "pwm_o not cleared asynchronously"
    assert int(dut.IRQ.value) == 0, "IRQ not cleared asynchronously"
    assert int(dut.PREADY.value) == 1
    for _ in range(3):
        await FallingEdge(dut.PCLK)
        assert int(dut.PRDATA.value) == 0
        assert int(dut.pwm_o.value) == 0
        assert int(dut.IRQ.value) == 0
        assert int(dut.PREADY.value) == 1
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.cap_i.value = 0
    dut.PRESETn.value = 1
    m.reset()
    s = Stim(rng, P)
    for idx in range(22):
        s.read(idx)
    s.cyc.extend(gen(rng, mkprof(CHAOS), 2000, init_chaos(rng)))
    await run(dut, m, s.cyc)
