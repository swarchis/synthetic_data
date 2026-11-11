import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

CLK_NS = 10
M32 = 0xFFFFFFFF
PAIR = (1, 0, 3, 2)

CTRL, STAT, IEN, MIS, EVT, CNT, PSC, ARR, RCR, MON, SMC, BRK = range(12)
CCMR0 = 12
CCR0 = 16
CAPS = 20
WDG = 21


# --------------------------------------------------------------------------
# Reference model
# --------------------------------------------------------------------------
class Model:
    def __init__(self):
        self.reset()

    def reset(self):
        self.CEN = 0
        self.OPM = 0
        self.DIR = 0
        self.CMS = 0
        self.ARPE = 0
        self.UDIS = 0
        self.URS = 0
        self.FDIV = 0
        self.OCPE = 0
        self.LDM = 0
        self.LDOK = 0
        self.IRQM = 0
        self.UIFR = 0
        self.STAT = 0
        self.IEN = 0
        self.CNT = 0
        self.PSC = 0
        self.ARR = M32
        self.RCR = 0
        self.SMC = 0
        self.BRK = 0
        self.CCMR = [0, 0, 0, 0]
        self.WDGC = 0
        self.WDC = 0
        self.PSC_A = 0
        self.PCNT = 0
        self.ARR_A = M32
        self.RCNT = 0
        self.CCR_A = [0, 0, 0, 0]
        self.OCM_A = [0, 0, 0, 0]
        self.POL_A = [0, 0, 0, 0]
        self.REF = [0, 0, 0, 0]
        self.OCL = [0, 0, 0, 0]
        self.DTC = [0, 0, 0, 0]
        self.OFC = 0
        self.BLC = 0
        self.RSC = 0
        self.S1 = [0, 0, 0, 0]
        self.SYN = [0, 0, 0, 0]
        self.FLT = [0, 0, 0, 0]
        self.FCNT = [0, 0, 0, 0]
        self.FDC = 0
        self.TPREV = 0
        self.TPC = 0
        self.QAP = 0
        self.QBP = 0
        self.PREV = [0, 0, 0, 0]
        self.EVC = [0, 0, 0, 0]
        self.WRL = [0, 0, 0, 0]
        self.ENT = [[0, 0, 0, 0] for _ in range(4)]
        self.ETAG = [[0, 0, 0, 0] for _ in range(4)]
        self.WTAG = [[0, 0, 0, 0] for _ in range(4)]
        self.WP = [0, 0, 0, 0]
        self.RP = [0, 0, 0, 0]
        self.LVL = [0, 0, 0, 0]
        self.PRDATA = 0
        self.PWM = 0
        self.IRQ = 0

    def ctrl(self):
        return (self.CEN | (self.OPM << 1) | (self.DIR << 2) | (self.CMS << 3)
                | (self.ARPE << 5) | (self.UDIS << 6) | (self.URS << 7)
                | (self.FDIV << 8) | (self.OCPE << 10) | (self.LDM << 11)
                | (self.LDOK << 12) | (self.IRQM << 13) | (self.UIFR << 14))

    def mref(self, n):
        return self.REF[n] & (1 - self.OCL[n])

    def trgl(self):
        tsel = (self.SMC >> 4) & 3
        tinv = (self.SMC >> 3) & 1
        return self.FLT[tsel] ^ tinv

    def read_value(self, idx):
        if idx == CTRL:
            return self.ctrl()
        if idx == STAT:
            return self.STAT
        if idx == IEN:
            return self.IEN
        if idx == MIS:
            return self.STAT & self.IEN
        if idx == EVT:
            return 0
        if idx == CNT:
            if self.UIFR:
                return (self.CNT & 0x7FFFFFFF) | (((self.STAT >> 8) & 1) << 31)
            return self.CNT
        if idx == PSC:
            return self.PSC
        if idx == ARR:
            return self.ARR
        if idx == RCR:
            return self.RCR
        if idx == MON:
            v = 0
            for n in range(4):
                v |= self.FLT[n] << n
                v |= self.mref(n) << (4 + n)
            v |= self.trgl() << 8
            return v
        if idx == SMC:
            return self.SMC
        if idx == BRK:
            return self.BRK
        if CCMR0 <= idx < CCMR0 + 4:
            return self.CCMR[idx - CCMR0]
        if CCR0 <= idx < CCR0 + 4:
            n = idx - CCR0
            if (self.CCMR[n] >> 1) & 1:
                return self.ENT[n][self.RP[n]]
            return self.ENT[n][0]
        if idx == CAPS:
            v = 0
            for n in range(4):
                rp = self.RP[n]
                b = self.LVL[n] | (self.ETAG[n][rp] << 4) | (self.WTAG[n][rp] << 5)
                v |= b << (8 * n)
            return v
        if idx == WDG:
            return self.WDGC | (self.WDC << 16)
        return 0

    def step(self, psel, pen, pwr, paddr, pw, cap):
        idx = (paddr >> 2) & 0x3FF
        acc = bool(psel) and bool(pen)
        wr = acc and bool(pwr)
        rd = acc and not pwr

        def W(i):
            return wr and idx == i

        w_ctrl = W(CTRL)
        w_stat = W(STAT)
        w_ien = W(IEN)
        w_evt = W(EVT)
        w_cnt = W(CNT)
        w_psc = W(PSC)
        w_arr = W(ARR)
        w_rcr = W(RCR)
        w_smc = W(SMC)
        w_brk = W(BRK)
        w_wdg = W(WDG)
        w_ccmr = [W(CCMR0 + n) for n in range(4)]
        w_ccr = [W(CCR0 + n) for n in range(4)]
        r_ccr = [rd and idx == CCR0 + n for n in range(4)]
        evt = pw if w_evt else 0
        prd = self.read_value(idx)

        b = self.BRK
        BKE = b & 1
        BKP = (b >> 1) & 1
        AOE = (b >> 2) & 1
        MOE = (b >> 3) & 1
        OIS = (b >> 4) & 15
        LOCK = (b >> 8) & 3
        DTG = (b >> 10) & 15
        BKB = (b >> 14) & 15
        RSD = (b >> 18) & 3
        BKQ = (b >> 20) & 1
        BKW = (b >> 21) & 1
        BKH = (b >> 22) & 1
        s = self.SMC
        SMS = s & 7
        TINV = (s >> 3) & 1
        TSEL = (s >> 4) & 3
        TPS = (s >> 6) & 3
        TBE = (s >> 8) & 1
        ENCM = (s >> 9) & 3
        cc = self.CCMR
        CCE = [c & 1 for c in cc]
        CCS = [(c >> 1) & 1 for c in cc]
        POL = [(c >> 2) & 1 for c in cc]
        CCPE = [(c >> 3) & 1 for c in cc]
        OCM = [(c >> 4) & 7 for c in cc]
        ASY = [(c >> 7) & 1 for c in cc]
        OCX = [(c >> 8) & 3 for c in cc]
        ICS = [(c >> 10) & 3 for c in cc]
        ER = [(c >> 12) & 1 for c in cc]
        EF = [(c >> 13) & 1 for c in cc]
        ICPSC = [(c >> 14) & 3 for c in cc]
        ICF = [(c >> 16) & 15 for c in cc]
        OVW = [(c >> 20) & 1 for c in cc]
        OCCE = [(c >> 21) & 1 for c in cc]
        CRS = [(c >> 22) & 1 for c in cc]
        WDE = self.WDGC & 1
        WDS = (self.WDGC >> 1) & 3
        WDV = (self.WDGC >> 3) & 0x3FF
        BIF = (self.STAT >> 10) & 1
        FLT = self.FLT

        # ---- input conditioning
        fm = (1 << self.FDIV) - 1
        stick = (self.FDC & fm) == 0
        nFLT = list(FLT)
        nFCNT = list(self.FCNT)
        if stick:
            for n in range(4):
                if self.SYN[n] == FLT[n]:
                    nFCNT[n] = 0
                elif self.FCNT[n] >= ICF[n]:
                    nFLT[n] = self.SYN[n]
                    nFCNT[n] = 0
                else:
                    nFCNT[n] = self.FCNT[n] + 1
        nS1 = [(cap >> n) & 1 for n in range(4)]
        nSYN = list(self.S1)
        nFDC = (self.FDC + 1) & 7

        # ---- trigger
        trgl = FLT[TSEL] ^ TINV
        tedge = (trgl == 1 and self.TPREV == 0) or (TBE == 1 and trgl == 0 and self.TPREV == 1)
        tmask = (1 << TPS) - 1
        tpass = (self.TPC & tmask) == tmask
        swtrig = ((evt >> 9) & 1) == 1
        trig_ev = (tedge and tpass) or swtrig
        nTPC = ((self.TPC + 1) & 7) if tedge else self.TPC

        # ---- quadrature / encoder
        ach = FLT[0] != self.QAP
        bch = FLT[1] != self.QBP
        qstep = ach != bch
        qdir = 1 if ((ach and FLT[0] == FLT[1]) or (bch and FLT[0] != FLT[1])) else 0
        qerr = ach and bch
        if ENCM == 0:
            estep = qstep
            edir = qdir
        elif ENCM == 1:
            estep = qstep and ach
            edir = qdir
        elif ENCM == 2:
            estep = qstep and bch
            edir = qdir
        else:
            estep = FLT[0] == 1 and self.QAP == 0
            edir = FLT[1]
        encm = SMS >= 6
        enc_err = qerr and encm and ENCM != 3

        if SMS == 2:
            clk = trgl == 1
        elif SMS == 5:
            clk = trig_ev
        elif SMS >= 6:
            clk = estep
        else:
            clk = True

        # ---- capture edge detection
        mref = [self.mref(n) for n in range(4)]
        X = []
        for n in range(4):
            m = PAIR[n]
            if ICS[n] == 0:
                X.append(FLT[n])
            elif ICS[n] == 1:
                X.append(FLT[m])
            elif ICS[n] == 2:
                X.append(trgl)
            else:
                X.append(mref[m])
        sel = [(X[n] == 1 and self.PREV[n] == 0 and ER[n] == 1)
               or (X[n] == 0 and self.PREV[n] == 1 and EF[n] == 1) for n in range(4)]
        nEVC = []
        capev = []
        for n in range(4):
            armed = CCE[n] == 1 and CCS[n] == 1
            if not armed:
                nEVC.append(0)
            elif sel[n]:
                nEVC.append((self.EVC[n] + 1) & 7)
            else:
                nEVC.append(self.EVC[n])
            pm = (1 << ICPSC[n]) - 1
            pin = armed and sel[n] and (self.EVC[n] & pm) == pm
            swc = ((evt >> n) & 1) == 1 and CCS[n] == 1
            capev.append(bool(pin or swc))
        nPREV = list(X)

        # ---- time base events
        tick = self.CEN == 1 and clk and self.PCNT == self.PSC_A
        D = edir if encm else self.DIR
        ovf = tick and D == 0 and self.CNT == self.ARR_A
        unf = tick and D == 1 and self.CNT == 0
        ou = ovf or unf
        M = (1 - D) if (ou and self.CMS != 0) else D
        pend = ou and self.RCNT == 0
        swupd = ((evt >> 8) & 1) == 1
        crst = any(capev[n] and CRS[n] == 1 for n in range(4))
        restart = swupd or crst or (trig_ev and SMS in (1, 4, 7))
        upd = (pend or restart) and self.UDIS == 0
        load = upd and (self.LDM == 0 or self.LDOK == 1)

        # ---- watchdog
        act = [tedge, qstep, any(capev), tick][WDS]
        if WDE == 0 or act:
            nWDC = 0
        elif stick:
            nWDC = 0 if self.WDC == WDV else (self.WDC + 1) & 0x3FF
        else:
            nWDC = self.WDC
        wto = stick and WDE == 1 and not act and self.WDC == WDV

        # ---- break
        brk = ((BKE == 1 and FLT[3] != BKP and self.BLC == 0)
               or ((evt >> 10) & 1) == 1
               or (BKQ == 1 and enc_err)
               or (BKW == 1 and wto))

        # ---- CTRL
        nOPM, nCMS, nARPE, nUDIS, nURS = self.OPM, self.CMS, self.ARPE, self.UDIS, self.URS
        nFDIV, nOCPE, nLDM, nIRQM, nUIFR = self.FDIV, self.OCPE, self.LDM, self.IRQM, self.UIFR
        if w_ctrl:
            nOPM = (pw >> 1) & 1
            nCMS = (pw >> 3) & 3
            nARPE = (pw >> 5) & 1
            nUDIS = (pw >> 6) & 1
            nURS = (pw >> 7) & 1
            nFDIV = (pw >> 8) & 3
            nOCPE = (pw >> 10) & 1
            nLDM = (pw >> 11) & 1
            nIRQM = (pw >> 13) & 1
            nUIFR = (pw >> 14) & 1
        if w_ctrl:
            nLDOK = (pw >> 12) & 1
        elif upd:
            nLDOK = 0
        else:
            nLDOK = self.LDOK
        if w_ctrl:
            nCEN = pw & 1
        elif brk and BKH == 1:
            nCEN = 0
        elif trig_ev and SMS in (3, 4):
            nCEN = 1
        elif upd and self.OPM == 1:
            nCEN = 0
        else:
            nCEN = self.CEN
        if w_ctrl and self.CMS == 0 and not encm:
            nDIR = (pw >> 2) & 1
        elif estep and encm:
            nDIR = edir
        elif restart and self.CMS != 0:
            nDIR = 0
        elif ou and self.CMS != 0:
            nDIR = 1 - self.DIR
        else:
            nDIR = self.DIR

        # ---- prescaler / reload / repetition / counter
        if restart:
            nPCNT = 0
        elif clk and self.CEN == 1:
            nPCNT = 0 if self.PCNT == self.PSC_A else (self.PCNT + 1) & 0xFFFF
        else:
            nPCNT = self.PCNT
        nPSC_A = self.PSC if load else self.PSC_A
        nPSC = (pw & 0xFFFF) if w_psc else self.PSC
        nARR = (pw & M32) if w_arr else self.ARR
        if w_arr and self.ARPE == 0:
            nARR_A = pw & M32
        elif load and self.ARPE == 1:
            nARR_A = self.ARR
        else:
            nARR_A = self.ARR_A
        RLD = self.ARR if (load and self.ARPE == 1) else self.ARR_A
        if restart:
            nRCNT = self.RCR
        elif ou:
            nRCNT = self.RCR if self.RCNT == 0 else self.RCNT - 1
        else:
            nRCNT = self.RCNT
        nRCR = (pw & 0xFF) if w_rcr else self.RCR
        if w_cnt:
            nCNT = pw & M32
        elif restart:
            nCNT = 0 if (self.CMS != 0 or self.DIR == 0) else RLD
        elif tick:
            if D == 0:
                if self.CNT == self.ARR_A:
                    nCNT = 0 if self.CMS == 0 else (self.CNT - 1) & M32
                else:
                    nCNT = (self.CNT + 1) & M32
            else:
                if self.CNT == 0:
                    nCNT = RLD if self.CMS == 0 else 1
                else:
                    nCNT = (self.CNT - 1) & M32
        else:
            nCNT = self.CNT

        # ---- compare
        CV = [self.CCR_A[PAIR[n]] if (ASY[n] == 1 and M == 1) else self.CCR_A[n] for n in range(4)]
        cm = [tick and CCS[n] == 0 and self.CNT == CV[n] for n in range(4)]
        ccf_ok = (self.CMS in (0, 3)) or (self.CMS == 1 and M == 1) or (self.CMS == 2 and M == 0)
        fmt = [((evt >> (12 + n)) & 1) == 1 and CCS[n] == 0 for n in range(4)]
        refev = [cm[n] or fmt[n] for n in range(4)]

        nCCR_A = list(self.CCR_A)
        nOCM_A = list(self.OCM_A)
        nPOL_A = list(self.POL_A)
        nREF = list(self.REF)
        nOCL = list(self.OCL)
        for n in range(4):
            if w_ccr[n] and CCS[n] == 0 and CCPE[n] == 0:
                nCCR_A[n] = pw & M32
            elif load and CCS[n] == 0 and CCPE[n] == 1:
                nCCR_A[n] = self.ENT[n][0]
            if w_ccmr[n] and self.OCPE == 0 and LOCK != 3:
                nOCM_A[n] = (pw >> 4) & 7
            elif load and self.OCPE == 1:
                nOCM_A[n] = OCM[n]
            if w_ccmr[n] and self.OCPE == 0 and LOCK < 2:
                nPOL_A[n] = (pw >> 2) & 1
            elif load and self.OCPE == 1:
                nPOL_A[n] = POL[n]
            if CCS[n] == 0:
                o = self.OCM_A[n]
                if restart:
                    pwmev = True
                    pv = 1 if (self.CMS != 0 or self.DIR == 0) else 0
                elif ou and self.CMS == 0:
                    pwmev = True
                    pv = 1 - D
                elif refev[n]:
                    pwmev = True
                    pv = M
                else:
                    pwmev = False
                    pv = 0
                if o == 1:
                    if refev[n]:
                        nREF[n] = 1
                elif o == 2:
                    if refev[n]:
                        nREF[n] = 0
                elif o == 3:
                    if refev[n]:
                        nREF[n] = 1 - self.REF[n]
                elif o == 4:
                    nREF[n] = 0
                elif o == 5:
                    nREF[n] = 1
                elif o == 6:
                    if pwmev:
                        nREF[n] = pv
                elif o == 7:
                    if pwmev:
                        nREF[n] = 1 - pv
            if OCCE[n] == 0:
                nOCL[n] = 0
            elif trgl == 1:
                nOCL[n] = 1
            elif upd:
                nOCL[n] = 0

        OUT = []
        for n in range(4):
            m = PAIR[n]
            if OCX[n] == 0:
                OUT.append(mref[n])
            elif OCX[n] == 1:
                OUT.append(mref[n] & mref[m])
            elif OCX[n] == 2:
                OUT.append(mref[n] | mref[m])
            else:
                OUT.append(1 - mref[m])
        nDTC = []
        for n in range(4):
            if OUT[n] == 0:
                nDTC.append(0)
            elif self.DTC[n] < DTG:
                nDTC.append(self.DTC[n] + 1)
            else:
                nDTC.append(self.DTC[n])
        if MOE == 1:
            nOFC = 0
        elif self.OFC < DTG:
            nOFC = self.OFC + 1
        else:
            nOFC = self.OFC
        pwm = 0
        for n in range(4):
            if CCE[n] == 0 or CCS[n] == 1:
                v = 0
            elif MOE == 0 and self.OFC < DTG:
                v = self.POL_A[n]
            elif MOE == 0:
                v = (OIS >> n) & 1
            elif OUT[n] == 1 and self.DTC[n] >= DTG:
                v = 1 - self.POL_A[n]
            else:
                v = self.POL_A[n]
            pwm |= v << n

        # ---- protection
        pef = False
        nb = b
        if w_brk:
            if LOCK == 0:
                nb = (pw & 0x7FFFF7) | (b & 8)
            elif (pw ^ b) & 0x7FFFF7:
                pef = True
        if brk:
            nMOE = 0
        elif w_brk and BIF == 0:
            nMOE = (pw >> 3) & 1
        elif upd and AOE == 1 and BIF == 0 and self.RSC == 0:
            nMOE = 1
        else:
            nMOE = MOE
        nb = (nb & ~8) | (nMOE << 3)
        if upd:
            nBLC = BKB
        elif self.BLC != 0:
            nBLC = self.BLC - 1
        else:
            nBLC = 0
        if brk:
            nRSC = RSD
        elif upd and self.RSC != 0:
            nRSC = self.RSC - 1
        else:
            nRSC = self.RSC

        nWDGC = self.WDGC
        if w_wdg:
            if LOCK >= 1:
                if (pw & 0x1FFF) != self.WDGC:
                    pef = True
            else:
                nWDGC = pw & 0x1FFF

        if LOCK < 2:
            lm = 0
        elif LOCK == 2:
            lm = 0x4
        else:
            lm = 0x3FC
        nCCMR = list(cc)
        for n in range(4):
            if w_ccmr[n]:
                nCCMR[n] = (pw & 0x7FFFFF & ~lm) | (cc[n] & lm)
                if (pw ^ cc[n]) & lm:
                    pef = True
            if w_ccr[n] and CCS[n] == 1:
                pef = True

        # ---- capture FIFO
        setb = 0
        clr = (pw & 0x7FFF) if w_stat else 0
        nWP = list(self.WP)
        nRP = list(self.RP)
        nLVL = list(self.LVL)
        nWRL = list(self.WRL)
        stores = []
        for n in range(4):
            lvl = self.LVL[n]
            pop = r_ccr[n] and CCS[n] == 1 and lvl != 0
            if r_ccr[n] and CCS[n] == 1 and lvl <= 1:
                clr |= 1 << n
            stored = capev[n] and (lvl < 4 or OVW[n] == 1)
            lost = capev[n] and lvl == 4 and OVW[n] == 0
            drop = capev[n] and lvl == 4 and OVW[n] == 1 and not pop
            if stored:
                stores.append((n, self.WP[n], self.CNT, X[n], self.WRL[n]))
            if CCS[n] == 0:
                nWP[n] = 0
                nRP[n] = 0
                nLVL[n] = 0
            else:
                if stored:
                    nWP[n] = (self.WP[n] + 1) & 3
                if pop or drop:
                    nRP[n] = (self.RP[n] + 1) & 3
                if stored and lvl < 4 and not pop:
                    nLVL[n] = lvl + 1
                elif pop and not stored:
                    nLVL[n] = lvl - 1
            if ou:
                nWRL[n] = 1
            elif capev[n]:
                nWRL[n] = 0
            if (cm[n] and ccf_ok) or capev[n] or ((evt >> n) & 1) == 1:
                setb |= 1 << n
            if lost or drop:
                setb |= 1 << (4 + n)

        # ---- flags
        if upd and (pend or self.URS == 0):
            setb |= 1 << 8
        if trig_ev:
            setb |= 1 << 9
        if brk:
            setb |= 1 << 10
        if enc_err:
            setb |= 1 << 11
        if estep and encm and edir != self.DIR:
            setb |= 1 << 12
        if wto:
            setb |= 1 << 13
        if pef:
            setb |= 1 << 14
        nSTAT = (self.STAT & ~clr & 0x7FFF) | setb
        if self.IRQM == 0:
            nIRQ = 1 if (self.STAT & self.IEN) != 0 else 0
        else:
            nIRQ = 1 if (setb & self.IEN) != 0 else 0
        nIEN = (pw & 0x7FFF) if w_ien else self.IEN
        nSMC = (pw & 0x7FF) if w_smc else self.SMC

        # ---- commit
        for n in range(4):
            if w_ccr[n] and CCS[n] == 0:
                self.ENT[n][0] = pw & M32
        for (n, wp, cv, x, wrl) in stores:
            self.ENT[n][wp] = cv
            self.ETAG[n][wp] = x
            self.WTAG[n][wp] = wrl
        self.CEN, self.OPM, self.DIR, self.CMS, self.ARPE = nCEN, nOPM, nDIR, nCMS, nARPE
        self.UDIS, self.URS, self.FDIV, self.OCPE, self.LDM = nUDIS, nURS, nFDIV, nOCPE, nLDM
        self.LDOK, self.IRQM, self.UIFR = nLDOK, nIRQM, nUIFR
        self.STAT, self.IEN = nSTAT, nIEN
        self.CNT, self.PSC, self.ARR, self.RCR = nCNT, nPSC, nARR, nRCR
        self.SMC, self.BRK, self.CCMR, self.WDGC, self.WDC = nSMC, nb, nCCMR, nWDGC, nWDC
        self.PSC_A, self.PCNT, self.ARR_A, self.RCNT = nPSC_A, nPCNT, nARR_A, nRCNT
        self.CCR_A, self.OCM_A, self.POL_A = nCCR_A, nOCM_A, nPOL_A
        self.REF, self.OCL, self.DTC = nREF, nOCL, nDTC
        self.OFC, self.BLC, self.RSC = nOFC, nBLC, nRSC
        self.S1, self.SYN, self.FLT, self.FCNT, self.FDC = nS1, nSYN, nFLT, nFCNT, nFDC
        self.TPREV, self.TPC = trgl, nTPC
        self.QAP, self.QBP = FLT[0], FLT[1]
        self.PREV, self.EVC, self.WRL = nPREV, nEVC, nWRL
        self.WP, self.RP, self.LVL = nWP, nRP, nLVL
        self.PRDATA, self.PWM, self.IRQ = prd, pwm, nIRQ


# --------------------------------------------------------------------------
# Testbench
# --------------------------------------------------------------------------
MON_LIST = ([CNT] * 4 + [STAT] * 3 + [CTRL] * 2 + [CAPS] * 2 + [MON] * 2
            + [CCR0, CCR0 + 1, CCR0 + 2, CCR0 + 3, BRK, WDG, MIS, IEN, PSC, ARR, RCR, SMC,
               CCMR0, CCMR0 + 1, CCMR0 + 2, CCMR0 + 3, EVT, WDG, BRK])


class TB:
    def __init__(self, dut, seed):
        self.dut = dut
        self.m = Model()
        self.rng = random.Random(seed)
        self.cap = 0
        self.cap_fn = None
        self.ncyc = 0
        self.qph = 0
        self.qdir = 1

    def check(self):
        d = self.dut
        m = self.m
        assert int(d.PREADY.value) == 1, "PREADY not 1 at cycle %d" % self.ncyc
        pr = int(d.PRDATA.value)
        pwm = int(d.pwm_o.value)
        irq = int(d.IRQ.value)
        if pr != m.PRDATA or pwm != m.PWM or irq != m.IRQ:
            assert False, ("mismatch at cycle %d: PRDATA got %s exp %s, pwm_o got %s exp %s, IRQ got %d exp %d"
                           % (self.ncyc, hex(pr), hex(m.PRDATA), hex(pwm), hex(m.PWM), irq, m.IRQ))

    def check_zero(self):
        d = self.dut
        assert int(d.PREADY.value) == 1, "PREADY not 1 during reset"
        assert int(d.PRDATA.value) == 0, "PRDATA not 0 during reset"
        assert int(d.pwm_o.value) == 0, "pwm_o not 0 during reset"
        assert int(d.IRQ.value) == 0, "IRQ not 0 during reset"

    def addr(self, idx):
        a = (idx << 2) | self.rng.getrandbits(2)
        if self.rng.random() < 0.3:
            a |= self.rng.getrandbits(20) << 12
        return a

    def mon_idx(self):
        r = self.rng.random()
        if r < 0.03:
            return self.rng.randint(22, 1023)
        return self.rng.choice(MON_LIST)

    async def cycle(self, psel=0, pen=0, pwr=0, idx=None, pw=0):
        self.check()
        if idx is None:
            idx = self.mon_idx()
        paddr = self.addr(idx)
        if self.cap_fn is not None:
            self.cap = self.cap_fn(self) & 0xF
        d = self.dut
        d.PSEL.value = psel
        d.PENABLE.value = pen
        d.PWRITE.value = pwr
        d.PADDR.value = paddr
        d.PWDATA.value = pw & M32
        d.cap_i.value = self.cap
        await FallingEdge(d.PCLK)
        self.m.step(psel, pen, pwr, paddr, pw & M32, self.cap)
        self.ncyc += 1

    async def write(self, idx, data, fast=None):
        if fast is None:
            fast = self.rng.random() < 0.2
        if not fast:
            await self.cycle(1, 0, 1, idx, data)
        await self.cycle(1, 1, 1, idx, data)

    async def read(self, idx, hold=1):
        await self.cycle(1, 0, 0, idx, self.rng.getrandbits(32))
        for _ in range(hold):
            await self.cycle(1, 1, 0, idx, self.rng.getrandbits(32))

    async def idle(self, n):
        for _ in range(n):
            await self.cycle()

    async def async_reset(self):
        d = self.dut
        self.check()
        await Timer(2, "ns")
        d.PRESETn.value = 0
        await Timer(1, "ns")
        self.check_zero()
        d.PSEL.value = 1
        d.PENABLE.value = 1
        d.PWRITE.value = 1
        d.PADDR.value = CTRL << 2
        d.PWDATA.value = 0x7FFF
        d.cap_i.value = 0xF
        for _ in range(3):
            await FallingEdge(d.PCLK)
            self.check_zero()
        d.PSEL.value = 0
        d.PENABLE.value = 0
        d.PWRITE.value = 0
        d.PADDR.value = 0
        d.cap_i.value = 0
        self.cap = 0
        await FallingEdge(d.PCLK)
        self.check_zero()
        d.PRESETn.value = 1
        self.m.reset()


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


# --------------------------------------------------------------------------
# Random value generators
# --------------------------------------------------------------------------
def bit(rng, p):
    return 1 if rng.random() < p else 0


def r_ctrl(rng, cen=None):
    v = bit(rng, 0.9) if cen is None else cen
    v |= bit(rng, 0.15) << 1
    v |= rng.getrandbits(1) << 2
    v |= rng.choice([0, 0, 0, 1, 2, 3]) << 3
    v |= rng.getrandbits(1) << 5
    v |= bit(rng, 0.1) << 6
    v |= rng.getrandbits(1) << 7
    v |= rng.getrandbits(2) << 8
    v |= rng.getrandbits(1) << 10
    v |= bit(rng, 0.3) << 11
    v |= rng.getrandbits(1) << 12
    v |= rng.getrandbits(1) << 13
    v |= rng.getrandbits(1) << 14
    v |= rng.getrandbits(17) << 15
    return v


def r_ccmr_cmp(rng):
    v = bit(rng, 0.85)
    v |= rng.getrandbits(1) << 2
    v |= rng.getrandbits(1) << 3
    v |= rng.randint(0, 7) << 4
    v |= bit(rng, 0.25) << 7
    v |= rng.choice([0, 0, 0, 1, 2, 3]) << 8
    v |= rng.getrandbits(2) << 10
    v |= rng.getrandbits(2) << 12
    v |= rng.getrandbits(2) << 14
    v |= rng.randint(0, 3) << 16
    v |= rng.getrandbits(1) << 20
    v |= bit(rng, 0.15) << 21
    v |= rng.getrandbits(1) << 22
    v |= rng.getrandbits(9) << 23
    return v


def r_ccmr_cap(rng):
    v = bit(rng, 0.85) | 2
    v |= rng.getrandbits(1) << 2
    v |= rng.getrandbits(1) << 3
    v |= rng.randint(0, 7) << 4
    v |= rng.getrandbits(1) << 7
    v |= rng.getrandbits(2) << 8
    v |= rng.choice([0, 0, 1, 2, 3]) << 10
    v |= rng.choice([1, 2, 3, 1, 3, 0]) << 12
    v |= rng.choice([0, 0, 1, 2, 3]) << 14
    v |= rng.randint(0, 3) << 16
    v |= rng.getrandbits(1) << 20
    v |= bit(rng, 0.1) << 21
    v |= bit(rng, 0.15) << 22
    v |= rng.getrandbits(9) << 23
    return v


def r_brk(rng, lock=0, bke=0.3, moe=1):
    v = bit(rng, bke)
    v |= rng.getrandbits(1) << 1
    v |= rng.getrandbits(1) << 2
    v |= moe << 3
    v |= rng.getrandbits(4) << 4
    v |= lock << 8
    v |= rng.choice([0, 0, 1, 2, 3, 5]) << 10
    v |= rng.randint(0, 5) << 14
    v |= rng.randint(0, 3) << 18
    v |= rng.getrandbits(1) << 20
    v |= rng.getrandbits(1) << 21
    v |= bit(rng, 0.3) << 22
    v |= rng.getrandbits(9) << 23
    return v


def r_smc(rng, sms=None):
    v = rng.randint(0, 7) if sms is None else sms
    v |= rng.getrandbits(1) << 3
    v |= rng.getrandbits(2) << 4
    v |= rng.choice([0, 0, 1, 2, 3]) << 6
    v |= rng.getrandbits(1) << 8
    v |= rng.getrandbits(2) << 9
    v |= rng.getrandbits(21) << 11
    return v


def r_wdg(rng):
    v = bit(rng, 0.8)
    v |= rng.getrandbits(2) << 1
    v |= rng.randint(0, 12) << 3
    v |= rng.getrandbits(19) << 13
    return v


def evt_noise(rng):
    return (rng.getrandbits(4) << 4) | (rng.getrandbits(1) << 11) | (rng.getrandbits(16) << 16)


def cap_rand_fn(p):
    def f(tb):
        v = tb.cap
        for b in range(4):
            if tb.rng.random() < p:
                v ^= 1 << b
        return v
    return f


def cap_quad(tb):
    r = tb.rng
    if r.random() < 0.02:
        tb.qdir = -tb.qdir
    p = r.random()
    if p < 0.1:
        tb.qph = (tb.qph + tb.qdir) & 3
    elif p < 0.11:
        tb.qph = (tb.qph + 2) & 3
    gray = (0, 1, 3, 2)[tb.qph]
    hi = tb.cap & 0xC
    for b in (2, 3):
        if r.random() < 0.04:
            hi ^= 1 << b
    return hi | gray


# --------------------------------------------------------------------------
# Actions
# --------------------------------------------------------------------------
async def a_idle(tb):
    await tb.idle(tb.rng.randint(1, 12))


async def a_long_idle(tb):
    await tb.idle(tb.rng.randint(20, 80))


async def a_stat(tb):
    await tb.write(STAT, tb.rng.getrandbits(32))


async def a_ien(tb):
    await tb.write(IEN, tb.rng.getrandbits(32))


async def a_ug(tb):
    await tb.write(EVT, (1 << 8) | evt_noise(tb.rng))


async def a_tg(tb):
    await tb.write(EVT, (1 << 9) | evt_noise(tb.rng))


async def a_cen(tb):
    v = tb.m.ctrl() | 1
    if tb.rng.random() < 0.5:
        v |= 1 << 12
    await tb.write(CTRL, v | (tb.rng.getrandbits(17) << 15))


async def a_ctrl(tb):
    await tb.write(CTRL, r_ctrl(tb.rng))


async def a_ctrl_tweak(tb):
    v = tb.m.ctrl() | 1
    r = tb.rng
    if r.random() < 0.5:
        v |= 1 << 12
    if r.random() < 0.3:
        v ^= 1 << 10
    if r.random() < 0.3:
        v ^= 1 << 5
    if r.random() < 0.2:
        v ^= 1 << 4
    if r.random() < 0.2:
        v ^= 1 << 2
    if r.random() < 0.2:
        v ^= 1 << 13
    await tb.write(CTRL, v)


async def a_arr(tb):
    await tb.write(ARR, tb.rng.randint(1, 30))


async def a_psc(tb):
    await tb.write(PSC, tb.rng.choice([0, 0, 1, 2, 3]) | (tb.rng.getrandbits(16) << 16))


async def a_rcr(tb):
    await tb.write(RCR, tb.rng.randint(0, 3) | (tb.rng.getrandbits(24) << 8))


async def a_cnt(tb):
    hi = min(tb.m.ARR_A, 40)
    await tb.write(CNT, tb.rng.randint(0, hi))


async def a_read(tb):
    idx = tb.rng.choice([CTRL, STAT, IEN, MIS, EVT, CNT, PSC, ARR, RCR, MON, SMC, BRK,
                         CCMR0, CCMR0 + 1, CCMR0 + 2, CCMR0 + 3, CAPS, WDG, 30, 1023])
    await tb.read(idx, tb.rng.choice([1, 1, 2]))


async def a_ccr(tb):
    n = tb.rng.randint(0, 3)
    await tb.write(CCR0 + n, tb.rng.randint(0, 32))


async def a_ccmr_cmp(tb):
    n = tb.rng.randint(0, 3)
    await tb.write(CCMR0 + n, r_ccmr_cmp(tb.rng))


async def a_ccmr_cap(tb):
    n = tb.rng.randint(0, 3)
    if tb.rng.random() < 0.2:
        await tb.write(CCMR0 + n, r_ccmr_cmp(tb.rng))
    else:
        await tb.write(CCMR0 + n, r_ccmr_cap(tb.rng))


async def a_evt_cmp(tb):
    r = tb.rng
    v = r.getrandbits(4) << 12
    if r.random() < 0.3:
        v |= r.getrandbits(4)
    if r.random() < 0.1:
        v |= 1 << 8
    await tb.write(EVT, v | evt_noise(r))


async def a_evt_cap(tb):
    r = tb.rng
    v = r.getrandbits(4)
    if r.random() < 0.2:
        v |= r.getrandbits(4) << 12
    await tb.write(EVT, v | evt_noise(r))


async def a_rd_ccr(tb):
    n = tb.rng.randint(0, 3)
    await tb.read(CCR0 + n, tb.rng.choice([1, 1, 1, 2, 3]))


async def a_brk_nolock(tb):
    await tb.write(BRK, r_brk(tb.rng, lock=0, bke=0.0))


async def a_brk_bke(tb):
    await tb.write(BRK, r_brk(tb.rng, lock=0, bke=0.5, moe=bit(tb.rng, 0.8)))


async def a_moe(tb):
    await tb.write(BRK, tb.m.BRK | 8)


async def a_bg(tb):
    await tb.write(EVT, (1 << 10) | evt_noise(tb.rng))


async def a_clr_bif(tb):
    await tb.write(STAT, (1 << 10) | (tb.rng.getrandbits(15) if tb.rng.random() < 0.3 else 0))


async def a_smc(tb):
    await tb.write(SMC, r_smc(tb.rng))


async def a_wdg(tb):
    await tb.write(WDG, r_wdg(tb.rng))


async def run(tb, n, actions):
    weights = [a[0] for a in actions]
    fns = [a[1] for a in actions]
    end = tb.ncyc + n
    while tb.ncyc < end:
        f = tb.rng.choices(fns, weights)[0]
        await f(tb)


async def base_setup(tb, cms=None, arr_lo=3, arr_hi=25):
    r = tb.rng
    await tb.write(IEN, r.getrandbits(15))
    await tb.write(PSC, r.choice([0, 0, 1, 2, 3]))
    await tb.write(ARR, r.randint(arr_lo, arr_hi))
    await tb.write(RCR, r.choice([0, 0, 1, 2]))
    c = r_ctrl(r, cen=1)
    if cms is not None:
        c = (c & ~(3 << 3)) | (cms << 3)
    await tb.write(CTRL, c)
    await tb.write(EVT, 1 << 8)


TB_ACTIONS = [
    (12, a_idle), (2, a_long_idle), (2, a_stat), (1, a_ien), (1, a_ug), (2, a_cen),
    (1, a_ctrl), (2, a_ctrl_tweak), (2, a_arr), (1, a_psc), (1, a_rcr), (2, a_cnt), (1, a_read),
]


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------
@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_reset_and_registers(dut):
    await start(dut)
    tb = TB(dut, 101)
    # read every register right after reset
    for idx in list(range(23)) + [100, 1023]:
        await tb.read(idx)
    # write random values everywhere (counter stopped), read back
    r = tb.rng
    for rep in range(3):
        await tb.write(CTRL, r_ctrl(r, cen=0))
        await tb.write(IEN, r.getrandbits(32))
        await tb.write(PSC, r.getrandbits(32))
        await tb.write(ARR, r.getrandbits(32))
        await tb.write(RCR, r.getrandbits(32))
        await tb.write(CNT, r.getrandbits(32))
        await tb.write(SMC, r.getrandbits(32) & ~7)
        await tb.write(CCMR0 + rep, r.getrandbits(32))
        await tb.write(CCR0 + rep, r.getrandbits(32))
        await tb.write(WDG, r.getrandbits(32) & ~1)
        await tb.write(MIS, r.getrandbits(32))
        await tb.write(MON, r.getrandbits(32))
        await tb.write(CAPS, r.getrandbits(32))
        await tb.write(r.randint(22, 1023), r.getrandbits(32))
        for idx in list(range(23)):
            await tb.read(idx)
    # make outputs non-zero, then reset asynchronously
    await tb.write(CTRL, 0)
    await tb.write(IEN, 0x7FFF)
    await tb.write(CCMR0, 1 | (5 << 4))
    await tb.write(BRK, 8)
    await tb.write(EVT, 0x1)
    await tb.idle(5)
    await tb.cycle(0, 0, 0, IEN)
    await tb.async_reset()
    for idx in list(range(23)):
        await tb.read(idx)
    await base_setup(tb)
    await run(tb, 600, TB_ACTIONS)
    await tb.async_reset()
    await tb.idle(20)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_timebase(dut):
    await start(dut)
    tb = TB(dut, 202)
    for k in range(3):
        await base_setup(tb, cms=[0, None, 1][k])
        await run(tb, 1100, TB_ACTIONS)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_compare_pwm(dut):
    await start(dut)
    tb = TB(dut, 303)
    tb.cap_fn = cap_rand_fn(0.01)
    r = tb.rng
    await base_setup(tb)
    await tb.write(SMC, r_smc(r, sms=0))
    for n in range(4):
        await tb.write(CCMR0 + n, r_ccmr_cmp(r))
        await tb.write(CCR0 + n, r.randint(0, 26))
    await tb.write(BRK, r_brk(r, lock=0, bke=0.0))
    await tb.write(EVT, 1 << 8)
    acts = TB_ACTIONS + [
        (4, a_ccr), (3, a_ccmr_cmp), (3, a_evt_cmp), (1, a_brk_nolock), (2, a_moe),
        (3, a_long_idle),
    ]
    await run(tb, 4500, acts)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_capture(dut):
    await start(dut)
    tb = TB(dut, 404)
    tb.cap_fn = cap_rand_fn(0.08)
    r = tb.rng
    await base_setup(tb)
    await tb.write(SMC, r_smc(r, sms=0))
    for n in range(4):
        await tb.write(CCMR0 + n, r_ccmr_cap(r))
    await tb.write(BRK, r_brk(r, lock=0, bke=0.0))
    acts = TB_ACTIONS + [
        (6, a_rd_ccr), (3, a_evt_cap), (2, a_ccmr_cap), (1, a_ccr), (2, a_long_idle),
    ]
    await run(tb, 4500, acts)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_slave_modes(dut):
    await start(dut)
    tb = TB(dut, 505)
    tb.cap_fn = cap_quad
    r = tb.rng
    await base_setup(tb)
    for n in range(4):
        v = r_ccmr_cmp(r) & ~(0xF << 16)
        v |= r.choice([0, 0, 1, 2]) << 16
        await tb.write(CCMR0 + n, v)
        await tb.write(CCR0 + n, r.randint(0, 20))
    await tb.write(BRK, r_brk(r, lock=0, bke=0.0))
    await tb.write(SMC, r_smc(r))
    acts = TB_ACTIONS + [
        (4, a_smc), (2, a_tg), (2, a_long_idle), (1, a_ccmr_cmp), (1, a_evt_cmp),
    ]
    await run(tb, 4500, acts)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_break_protection(dut):
    await start(dut)
    tb = TB(dut, 606)
    tb.cap_fn = cap_rand_fn(0.03)
    r = tb.rng
    await base_setup(tb)
    for n in range(4):
        v = (r_ccmr_cmp(r) & ~(0xF << 16)) | (r.choice([0, 1]) << 16)
        await tb.write(CCMR0 + n, v)
        await tb.write(CCR0 + n, r.randint(0, 20))
    await tb.write(SMC, r_smc(r, sms=r.choice([0, 6, 7, 1])))
    await tb.write(WDG, r_wdg(r))
    await tb.write(BRK, r_brk(r, lock=0, bke=0.5))
    acts = TB_ACTIONS + [
        (3, a_brk_bke), (2, a_bg), (3, a_clr_bif), (4, a_moe), (1, a_wdg), (1, a_smc),
        (1, a_ccmr_cmp), (1, a_evt_cmp), (2, a_long_idle),
    ]
    await run(tb, 3500, acts)
    # finally lock and keep going
    await tb.write(BRK, (tb.m.BRK & ~(3 << 8)) | (r.randint(1, 3) << 8))
    await run(tb, 600, acts)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_watchdog(dut):
    await start(dut)
    tb = TB(dut, 707)
    tb.cap_fn = cap_rand_fn(0.01)
    r = tb.rng
    await base_setup(tb)
    await tb.write(SMC, r_smc(r))
    for n in range(4):
        if r.random() < 0.5:
            await tb.write(CCMR0 + n, r_ccmr_cap(r))
        else:
            await tb.write(CCMR0 + n, r_ccmr_cmp(r))
    await tb.write(WDG, r_wdg(r))
    await tb.write(BRK, r_brk(r, lock=0, bke=0.0))
    acts = TB_ACTIONS + [
        (5, a_wdg), (2, a_long_idle), (1, a_evt_cap), (1, a_clr_bif), (1, a_moe), (1, a_smc),
        (1, a_rd_ccr),
    ]
    await run(tb, 3000, acts)


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_lock(dut):
    await start(dut)
    tb = TB(dut, 808)
    tb.cap_fn = cap_rand_fn(0.01)
    r = tb.rng

    async def w_brk(tb):
        c = r.random()
        v = tb.m.BRK
        if c < 0.3:
            pass
        elif c < 0.5:
            v ^= 8
        elif c < 0.8:
            v ^= 1 << r.randint(0, 22)
        else:
            v = r.getrandbits(23)
        await tb.write(BRK, v | (r.getrandbits(9) << 23))

    async def w_wdg(tb):
        c = r.random()
        v = tb.m.WDGC
        if c < 0.4:
            pass
        elif c < 0.8:
            v ^= 1 << r.randint(0, 12)
        else:
            v = r.getrandbits(13)
        await tb.write(WDG, v | (r.getrandbits(19) << 13))

    async def w_ccmr(tb):
        n = r.randint(0, 3)
        c = r.random()
        v = tb.m.CCMR[n]
        if c < 0.3:
            pass
        elif c < 0.8:
            v ^= 1 << r.choice([0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 16, 20, 21])
        else:
            v = r_ccmr_cmp(r)
        await tb.write(CCMR0 + n, v | (r.getrandbits(9) << 23))

    async def clr_pef(tb):
        await tb.write(STAT, 1 << 14)

    acts = [(8, a_idle), (4, w_brk), (3, w_wdg), (5, w_ccmr), (2, clr_pef), (1, a_ccr),
            (1, a_evt_cmp), (1, a_ctrl_tweak), (1, a_ug), (1, a_cen), (1, a_stat)]
    for lv in (1, 2, 3):
        await base_setup(tb)
        await tb.write(IEN, 0x7FFF)
        for n in range(4):
            await tb.write(CCMR0 + n, r_ccmr_cmp(r))
            await tb.write(CCR0 + n, r.randint(0, 20))
        await tb.write(WDG, r_wdg(r))
        await tb.write(BRK, r_brk(r, lock=0, bke=0.0))
        await run(tb, 150, acts)
        await tb.write(BRK, r_brk(r, lock=lv, bke=0.0))
        await run(tb, 800, acts)
        await tb.async_reset()


@cocotb.test(timeout_time=20, timeout_unit="ms")
async def test_full_random(dut):
    await start(dut)
    tb = TB(dut, 909)
    tb.cap_fn = cap_rand_fn(0.05)
    r = tb.rng

    async def w_any(tb):
        idx = r.randint(0, 23)
        if idx == CTRL:
            v = r_ctrl(r)
        elif idx == EVT:
            v = r.getrandbits(32)
            if r.random() < 0.7:
                v &= ~(1 << 10)
        elif idx == CNT:
            v = r.randint(0, min(tb.m.ARR_A, 40))
        elif idx == PSC:
            v = r.choice([0, 0, 1, 2]) | (r.getrandbits(16) << 16)
        elif idx == ARR:
            v = r.randint(1, 30)
        elif idx == RCR:
            v = r.randint(0, 3) | (r.getrandbits(24) << 8)
        elif idx == SMC:
            v = r_smc(r)
        elif idx == BRK:
            v = r_brk(r, lock=(r.randint(1, 3) if r.random() < 0.02 else 0), bke=0.3)
        elif CCMR0 <= idx < CCMR0 + 4:
            v = r_ccmr_cap(r) if r.random() < 0.5 else r_ccmr_cmp(r)
        elif CCR0 <= idx < CCR0 + 4:
            v = r.randint(0, 30)
        elif idx == WDG:
            v = r_wdg(r)
        elif idx == 22:
            idx = r.randint(22, 1023)
            v = r.getrandbits(32)
        elif idx == 23:
            idx = CTRL
            v = tb.m.ctrl() | 1
        else:
            v = r.getrandbits(32)
        await tb.write(idx, v)

    async def r_any(tb):
        await tb.read(r.randint(0, 22), r.choice([1, 1, 2]))

    await base_setup(tb)
    await tb.write(BRK, 8)
    acts = [(10, a_idle), (8, w_any), (3, r_any), (2, a_rd_ccr), (1, a_moe), (1, a_clr_bif),
            (2, a_long_idle)]
    await run(tb, 4500, acts)
