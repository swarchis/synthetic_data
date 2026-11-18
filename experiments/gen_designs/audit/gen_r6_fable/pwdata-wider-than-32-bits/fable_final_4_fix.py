import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

CTRL, STAT, KEY, TICKDIV, PRESC, TIME, DATE, SUBSEC = 0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C
TRIM, TRIMS, ALMT, ALMS, WKUP, WKCNT, ADJ, LIVE = 0x20, 0x24, 0x28, 0x2C, 0x30, 0x34, 0x38, 0x3C
KEY1 = 0x3C96
KEY2 = 0xB14D

ALLADDR = [CTRL, STAT, KEY, TICKDIV, PRESC, TIME, DATE, SUBSEC, TRIM, TRIMS, ALMT, ALMS,
           WKUP, WKCNT, ADJ, LIVE, 0x40, 0xFFC]
SCAN = [CTRL, TIME, DATE, SUBSEC, TICKDIV, PRESC, TRIM, TRIMS, ALMT, ALMS, WKUP, WKCNT, ADJ,
        KEY, 0x40, TIME | 0x3, DATE | 0xABCDE001, TRIMS, WKCNT, SUBSEC | 2, 0x114, 0xFFC,
        0x800, 0x404, 0x7C, 0x43C, CTRL | 0x55550000, 0x80]

SECS = [0x00, 0x08, 0x09, 0x19, 0x29, 0x39, 0x49, 0x58, 0x59, 0x5A, 0x5F, 0x69, 0x79, 0x7F, 0x0F, 0x60]
HRS = [0x00, 0x01, 0x09, 0x0A, 0x0F, 0x10, 0x19, 0x1F, 0x20, 0x22, 0x23, 0x24, 0x29, 0x30, 0x39, 0x3F]
DAYS = [0x01, 0x09, 0x0F, 0x10, 0x19, 0x27, 0x28, 0x29, 0x2F, 0x30, 0x31, 0x32, 0x39, 0x3F, 0x00]
MONS = [0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08, 0x09, 0x10, 0x11, 0x12,
        0x00, 0x0A, 0x0F, 0x13, 0x19, 0x1F, 0x14, 0x16]
YEARS = [0x00, 0x01, 0x02, 0x04, 0x08, 0x09, 0x10, 0x12, 0x14, 0x16, 0x19, 0x20, 0x96, 0x98,
         0x99, 0x9A, 0x9F, 0xA0, 0xF9, 0xFF, 0x0A, 0x1C, 0x0E, 0x1E]


def mk_time(h, m, s):
    return (h << 14) | (m << 7) | s


def mk_date(wd, y, mo, d):
    return (wd << 19) | (y << 11) | (mo << 6) | d


# ---------------------------------------------------------------- calendar helpers
def bcd60(v):
    if v == 0x59:
        return 0, 1
    if (v & 15) == 9:
        return (((v >> 4) + 1) & 7) << 4, 0
    return (v & 0x70) | ((v + 1) & 15), 0


def day_step(date):
    day = date & 0x3F
    mon = (date >> 6) & 0x1F
    year = (date >> 11) & 0xFF
    wd = (date >> 19) & 7
    wd = 1 if wd == 7 else (wd + 1) & 7
    leap = ((year & 1) == 0) and (((year >> 1) & 1) == ((year >> 4) & 1))
    if mon in (0x04, 0x06, 0x09, 0x11):
        last = 0x30
    elif mon == 0x02:
        last = 0x29 if leap else 0x28
    else:
        last = 0x31
    if day == last:
        day = 1
        if mon == 0x12:
            mon = 1
            if year == 0x99:
                year = 0
            elif (year & 15) == 9:
                year = (((year >> 4) + 1) & 15) << 4
            else:
                year = (year & 0xF0) | ((year + 1) & 15)
        elif (mon & 15) == 9:
            mon = (mon & 0x10) ^ 0x10
        else:
            mon = (mon & 0x10) | ((mon + 1) & 15)
    elif (day & 15) == 9:
        day = (((day >> 4) + 1) & 3) << 4
    else:
        day = (day & 0x30) | ((day + 1) & 15)
    return (wd << 19) | (year << 11) | (mon << 6) | day


def hour_up(time, date):
    hr = (time >> 14) & 0x3F
    if hr == 0x23:
        hr = 0
        date = day_step(date)
    elif (hr & 15) == 9:
        hr = (((hr >> 4) + 1) & 3) << 4
    else:
        hr = (hr & 0x30) | ((hr + 1) & 15)
    return (time & 0x3FFF) | (hr << 14), date


def hour_down(time):
    hr = (time >> 14) & 0x3F
    if hr == 0:
        pass
    elif (hr & 15) == 0:
        hr = ((((hr >> 4) - 1) & 3) << 4) | 9
    else:
        hr = hr - 1
    return (time & 0x3FFF) | (hr << 14)


def sec_step(time, date):
    sec = time & 0x7F
    mn = (time >> 7) & 0x7F
    sec, c = bcd60(sec)
    time = (time & 0xFFF80) | sec
    if c:
        mn, c2 = bcd60(mn)
        time = (time & 0xFC07F) | (mn << 7)
        if c2:
            time, date = hour_up(time, date)
    return time, date


# ---------------------------------------------------------------- reference model
class Model:
    def reset(self):
        self.s = {
            'init': 0, 'byp': 0, 'alme': 0, 'wken': 0, 'almie': 0, 'wkie': 0,
            'tickdiv': 3, 'ap': 7, 'sp': 15,
            'time': 0, 'date': 0x300041,
            'sh_ss': 15, 'sh_time': 0, 'sh_date': 0x300041,
            'trim': 0, 'act': 0, 'calcnt': 0, 'trimpf': 0, 'trimcnt': 0,
            'almt': 0, 'ass': 0, 'ssm': 0,
            'rl': 0, 'wksel': 0, 'wkc': 0, 'wkd': 0,
            'adj': 0, 'adjpf': 0,
            'ss': 15, 'apc': 7, 'cph': 0, 'tdc': 0,
            'almf': 0, 'wkf': 0, 'syncf': 0, 'initf': 0, 'hincp': 0, 'hdecp': 0,
            'almwf': 0, 'wkwf': 0, 'tlk': 0, 'dlk': 0, 'unlk': 0, 'karm': 0,
            'initcnt': 0, 'almwcnt': 0, 'wkwcnt': 0,
            'apre_o': 0, 'spre_o': 0, 'alarm_o': 0,
        }

    def rd(self, addr):
        s = self.s
        i = (addr >> 2) & 0x3FF
        if i == 0:
            return (s['init'] | (s['byp'] << 1) | (s['alme'] << 2) | (s['wken'] << 3)
                    | (s['almie'] << 4) | (s['wkie'] << 5))
        if i == 1:
            return (s['almf'] | (s['wkf'] << 1) | (s['syncf'] << 2) | (s['initf'] << 3)
                    | (s['trimpf'] << 4) | (s['adjpf'] << 5) | (s['hincp'] << 6)
                    | (s['hdecp'] << 7) | (s['almwf'] << 8) | (s['wkwf'] << 9)
                    | (s['tlk'] << 10) | (s['dlk'] << 11) | (s['unlk'] << 12) | (s['karm'] << 13))
        if i == 3:
            return s['tickdiv']
        if i == 4:
            return s['ap'] | (s['sp'] << 8)
        if i == 5:
            return s['time'] if s['byp'] else s['sh_time']
        if i == 6:
            return s['date'] if s['byp'] else s['sh_date']
        if i == 7:
            return s['ss'] if s['byp'] else s['sh_ss']
        if i == 8:
            return s['trim']
        if i == 9:
            return s['act'] | (s['calcnt'] << 16)
        if i == 10:
            return s['almt']
        if i == 11:
            return s['ass'] | (s['ssm'] << 16)
        if i == 12:
            return s['rl'] | (s['wksel'] << 16)
        if i == 13:
            return s['wkc'] | (s['wkd'] << 20)
        if i == 14:
            return s['adj']
        if i == 15:
            return s['ss'] | (s['apc'] << 16) | (s['cph'] << 23) | (s['tdc'] << 24)
        return 0

    def irq(self):
        s = self.s
        return (s['almf'] & s['almie']) | (s['wkf'] & s['wkie'])

    def step(self, psel, pen, pwrite, addr, data):
        n = self.s
        o = dict(n)
        i = (addr >> 2) & 0x3FF
        wr = bool(psel and pen and pwrite)
        rd = bool(psel and pen and not pwrite)
        initf = o['initf']
        unl = bool(o['unlk'])
        tick = o['tdc'] == o['tickdiv']

        w_ctrl = wr and i == 0 and unl
        w_stat = wr and i == 1
        w_key = wr and i == 2
        w_tdiv = wr and i == 3 and unl and bool(initf)
        w_presc = wr and i == 4 and unl and bool(initf)
        w_time = wr and i == 5 and unl and bool(initf)
        w_date = wr and i == 6 and unl and bool(initf)
        w_trim = wr and i == 8 and unl
        alm_ok = unl and (bool(initf) or (not o['alme'] and bool(o['almwf'])))
        w_almt = wr and i == 10 and alm_ok
        w_alms = wr and i == 11 and alm_ok
        w_wkup = wr and i == 12 and unl and (not o['wken']) and bool(o['wkwf'])
        w_adj = wr and i == 14 and unl and (not initf) and (not o['adjpf'])
        rd_ss = rd and i == 7
        rd_time = rd and i == 5
        rd_date = rd and i == 6

        # write protection
        if w_key:
            k = data & 0xFFFF
            if k == KEY1:
                if not o['unlk']:
                    n['karm'] = 1
            elif k == KEY2:
                if o['karm'] or o['unlk']:
                    n['unlk'] = 1
                    n['karm'] = 0
            else:
                n['unlk'] = 0
                n['karm'] = 0

        # CTRL / TICKDIV / PRESC
        restart = False
        if w_ctrl:
            n['init'] = data & 1
            n['byp'] = (data >> 1) & 1
            n['alme'] = (data >> 2) & 1
            n['wken'] = ((data >> 3) & 1) & (o['wken'] | o['wkwf'])
            n['almie'] = (data >> 4) & 1
            n['wkie'] = (data >> 5) & 1
            if (data & 1) == 0 and o['init'] and initf:
                restart = True
        if w_tdiv:
            n['tickdiv'] = data & 0xFF
            restart = True
        if w_presc:
            n['ap'] = data & 0x7F
            n['sp'] = (data >> 8) & 0x7FFF
        n['tdc'] = 0 if (tick or restart) else (o['tdc'] + 1) & 0xFF

        # pulses
        apre = False
        spre = False
        time = o['time']
        date = o['date']
        ss = o['ss']
        apc = o['apc']
        if tick and not initf:
            act = o['act']
            cal = o['calcnt']
            wsel = act & 3
            msk = (act >> 3) & 0x1FF
            if wsel == 1:
                msk &= 0x1FE
            elif wsel >= 2:
                msk &= 0x1FC
            masked = 0
            for k in range(9):
                if ((msk >> k) & 1) and (cal & ((1 << (12 - k)) - 1)) == (1 << (11 - k)):
                    masked = 1
            insert = 1 if (((act >> 2) & 1) and o['ap'] >= 3 and (cal & 7) == 0) else 0
            pulses = 1 - masked + insert
            for p in range(pulses):
                if apc == 0:
                    apre = True
                    apc = o['ap']
                else:
                    apc -= 1
        if apre:
            if ss == 0:
                ss = o['sp']
                spre = True
            else:
                ss -= 1
            if spre:
                time, date = sec_step(time, date)
            if o['adjpf']:
                ss = (ss + (o['adj'] >> 1)) & 0xFFFF
                if o['adj'] & 1:
                    time, date = sec_step(time, date)
            if spre:
                if o['hincp'] and not o['hdecp']:
                    time, date = hour_up(time, date)
                elif o['hdecp'] and not o['hincp']:
                    time = hour_down(time)

        # shift pending
        if initf:
            n['adjpf'] = 0
        elif w_adj:
            n['adj'] = data & 0xFFFF
            n['adjpf'] = 1
        elif apre and o['adjpf']:
            n['adjpf'] = 0

        # hour command flags
        if initf:
            n['hincp'] = 0
            n['hdecp'] = 0
        else:
            h = o['hincp']
            d = o['hdecp']
            if spre:
                h = 0
                d = 0
            if w_ctrl:
                h |= (data >> 8) & 1
                d |= (data >> 9) & 1
            n['hincp'] = h
            n['hdecp'] = d

        # initialization mode
        if o['init'] == initf:
            n['initcnt'] = 0
        elif tick:
            c = o['initcnt'] + 1
            if c >= (4 if initf else 2):
                n['initf'] = 1 - initf
                n['initcnt'] = 0
                if initf:
                    apc = o['ap']
                    ss = o['sp']
            else:
                n['initcnt'] = c

        if w_time:
            time = data & 0xFFFFF
        if w_date:
            date = data & 0x3FFFFF
        n['time'] = time
        n['date'] = date
        n['ss'] = ss
        n['apc'] = apc

        # calibration registers
        if w_trim:
            n['trim'] = data & 0xFFF
        if initf:
            n['act'] = n['trim']
            n['trimpf'] = 0
        elif o['trimpf']:
            if apre:
                c = o['trimcnt'] + 1
                n['trimcnt'] = c
                if c == 3:
                    n['act'] = n['trim']
                    n['trimpf'] = 0
        elif w_trim:
            n['trimpf'] = 1
            n['trimcnt'] = 0
        if tick:
            ln = (4096, 2048, 1024, 1024)[o['act'] & 3]
            n['calcnt'] = (o['calcnt'] + 1) % ln

        # shadow
        copy = bool(tick and (not initf) and o['cph'])
        if initf:
            n['cph'] = 0
        elif tick:
            n['cph'] = 1 - o['cph']
        if copy:
            n['sh_ss'] = o['ss']
            if not (o['tlk'] or rd_ss):
                n['sh_time'] = o['time']
            if not (o['dlk'] or rd_ss or rd_time):
                n['sh_date'] = o['date']
        if rd_ss:
            n['tlk'] = 1
            n['dlk'] = 1
        elif rd_time:
            n['dlk'] = 1
        elif rd_date:
            n['tlk'] = 0
            n['dlk'] = 0
        if initf or o['byp'] or o['adjpf']:
            n['syncf'] = 0
        elif copy:
            n['syncf'] = 1
        elif w_stat and (data & 4):
            n['syncf'] = 0

        # alarm write flag
        if o['alme'] or initf:
            n['almwf'] = 0
            n['almwcnt'] = 0
        elif (not o['almwf']) and tick:
            c = o['almwcnt'] + 1
            if c >= 2:
                n['almwf'] = 1
                n['almwcnt'] = 0
            else:
                n['almwcnt'] = c

        # alarm comparator
        sample = o['alme'] and (o['apre_o'] if o['ssm'] else o['spre_o'])
        match = False
        if sample:
            a = o['almt']
            t = o['time']
            dd = o['date']
            ok = bool((a >> 27) & 1) or ((t & 0x7F) == (a & 0x7F))
            ok = ok and (bool((a >> 28) & 1) or (((t >> 7) & 0x7F) == ((a >> 7) & 0x7F)))
            ok = ok and (bool((a >> 29) & 1) or (((t >> 14) & 0x3F) == ((a >> 14) & 0x3F)))
            aday = (a >> 20) & 0x3F
            if (a >> 26) & 1:
                dm = ((dd >> 19) & 7) == (aday & 7)
            else:
                dm = (dd & 0x3F) == aday
            ok = ok and (bool((a >> 30) & 1) or dm)
            mask = (1 << o['ssm']) - 1
            ok = ok and ((o['ss'] & mask) == (o['ass'] & mask))
            match = bool(ok)
        if match:
            n['almf'] = 1
        elif w_stat and (data & 1):
            n['almf'] = 0
        n['alarm_o'] = 1 if match else 0
        if w_almt:
            n['almt'] = data & 0x7FFFFFFF
        if w_alms:
            n['ass'] = data & 0x7FFF
            n['ssm'] = (data >> 16) & 15

        # wakeup
        load = o['rl'] + (65536 if o['wksel'] in (5, 7) else 0)
        expire = False
        if not o['wken']:
            n['wkd'] = 0
            n['wkc'] = load
        else:
            if tick:
                n['wkd'] = (o['wkd'] + 1) & 15
            ws = o['wksel']
            if ws < 4:
                mk = (1 << (ws + 1)) - 1
                ev = tick and ((o['wkd'] & mk) == mk)
            else:
                ev = bool(o['spre_o'])
            if ev:
                if o['wkc'] == 0:
                    expire = True
                    n['wkc'] = load
                else:
                    n['wkc'] = o['wkc'] - 1
        if expire:
            n['wkf'] = 1
        elif w_stat and (data & 2):
            n['wkf'] = 0
        if w_wkup:
            n['rl'] = data & 0xFFFF
            n['wksel'] = (data >> 16) & 7
        if o['wkwf'] != o['wken']:
            n['wkwcnt'] = 0
        elif tick:
            c = o['wkwcnt'] + 1
            if c >= 2:
                n['wkwf'] = 1 - o['wken']
                n['wkwcnt'] = 0
            else:
                n['wkwcnt'] = c

        n['apre_o'] = 1 if apre else 0
        n['spre_o'] = 1 if spre else 0


# ---------------------------------------------------------------- environment
class Env:
    def setup(self, dut):
        self.dut = dut
        self.m = Model()
        self.m.reset()
        self.scan = 0
        self.ncyc = 0

    async def begin(self):
        dut = self.dut
        dut.PSEL.value = 0
        dut.PENABLE.value = 0
        dut.PWRITE.value = 0
        dut.PADDR.value = 0
        dut.PWDATA.value = 0
        dut.PRESETn.value = 0
        cocotb.start_soon(Clock(dut.PCLK, 10, "ns").start())
        await RisingEdge(dut.PCLK)
        await RisingEdge(dut.PCLK)
        await FallingEdge(dut.PCLK)
        for a in ALLADDR:
            await self.cyc(addr=a, rstn=0)
        await self.cyc(1, 1, 1, KEY, KEY1, rstn=0)
        await self.cyc(1, 1, 0, SUBSEC, 0, rstn=0)

    def check(self, addr, tag, pins):
        dut = self.dut
        m = self.m
        exp = m.rd(addr)
        got = int(dut.PRDATA.value)
        assert got == exp, "PRDATA mismatch (%s) cyc %d addr 0x%x: got 0x%08x exp 0x%08x" % (
            tag, self.ncyc, addr, got, exp)
        if pins:
            s = m.s
            assert int(dut.PREADY.value) == 1, "PREADY not 1 at cyc %d" % self.ncyc
            g = int(dut.IRQ.value)
            assert g == m.irq(), "IRQ mismatch (%s) cyc %d: got %d" % (tag, self.ncyc, g)
            g = int(dut.apre_o.value)
            assert g == s['apre_o'], "apre_o mismatch (%s) cyc %d: got %d" % (tag, self.ncyc, g)
            g = int(dut.spre_o.value)
            assert g == s['spre_o'], "spre_o mismatch (%s) cyc %d: got %d" % (tag, self.ncyc, g)
            g = int(dut.alarm_o.value)
            assert g == s['alarm_o'], "alarm_o mismatch (%s) cyc %d: got %d" % (tag, self.ncyc, g)
            g = int(dut.wkup_o.value)
            assert g == s['wkf'], "wkup_o mismatch (%s) cyc %d: got %d" % (tag, self.ncyc, g)

    async def cyc(self, psel=0, pen=0, pwrite=0, addr=None, data=0, rstn=1):
        """One clock cycle. Must be called just after a falling edge."""
        dut = self.dut
        m = self.m
        if addr is None:
            addr = SCAN[self.scan % len(SCAN)]
            self.scan += 1
        dut.PSEL.value = psel
        dut.PENABLE.value = pen
        dut.PWRITE.value = pwrite
        dut.PADDR.value = addr
        dut.PWDATA.value = data
        dut.PRESETn.value = rstn
        if not rstn:
            m.reset()
        await ReadOnly()
        self.check(addr, "pre", True)
        await RisingEdge(dut.PCLK)
        if rstn:
            m.step(psel, pen, pwrite, addr, data)
        self.ncyc += 1
        await ReadOnly()
        self.check(addr, "post", True)
        await Timer(1, "ns")
        dut.PADDR.value = STAT
        await ReadOnly()
        self.check(STAT, "stat", False)
        await Timer(1, "ns")
        dut.PADDR.value = LIVE
        await ReadOnly()
        self.check(LIVE, "live", False)
        await FallingEdge(dut.PCLK)

    async def idle(self, n=1, addrs=None):
        for k in range(n):
            if addrs is None:
                await self.cyc()
            else:
                await self.cyc(addr=addrs[k % len(addrs)])

    async def wr(self, addr, data, setup=False):
        if setup:
            await self.cyc(1, 0, 1, addr, data)
        await self.cyc(1, 1, 1, addr, data)

    async def rdx(self, addr, setup=False):
        if setup:
            await self.cyc(1, 0, 0, addr, 0)
        await self.cyc(1, 1, 0, addr, 0)

    async def unlock(self):
        await self.wr(KEY, KEY1)
        await self.wr(KEY, KEY2)

    async def wait(self, key, val, limit=3000, addrs=None):
        k = 0
        while self.m.s[key] != val:
            if addrs is None:
                await self.cyc()
            else:
                await self.cyc(addr=addrs[k % len(addrs)])
            k += 1
            assert k < limit, "model wait limit exceeded for %s" % key

    async def config(self, td=None, ap=None, sp=None, time=None, date=None, ctrl=None, trim=None):
        if not self.m.s['unlk']:
            await self.unlock()
        c = self.m.rd(CTRL) if ctrl is None else ctrl
        c &= 0x3E
        await self.wr(CTRL, c | 1)
        await self.wait('initf', 1)
        if td is not None:
            await self.wr(TICKDIV, td)
        if ap is not None:
            await self.wr(PRESC, ap | (sp << 8))
        if time is not None:
            await self.wr(TIME, time)
        if date is not None:
            await self.wr(DATE, date)
        if trim is not None:
            await self.wr(TRIM, trim)
        await self.wr(CTRL, c)
        await self.wait('initf', 0)


async def mk(dut):
    e = Env()
    e.setup(dut)
    await e.begin()
    return e


async def do_reset(e, n=2):
    for k in range(n):
        await e.cyc(addr=ALLADDR[k % len(ALLADDR)], rstn=0)


# ---------------------------------------------------------------- tests
@cocotb.test()
async def t01_reset_free_run(dut):
    e = await mk(dut)
    await e.idle(1150)
    await e.config(td=0, ap=0, sp=0, ctrl=0x30)
    await e.wr(WKUP, 0)
    await e.wr(ALMT, 0x78000000)
    await e.idle(3)
    await e.wr(ALMT, 0x78000000)
    await e.wr(ALMS, 0x10001)
    await e.wr(CTRL, 0x3E)
    await e.wr(TRIM, 0xFFC)
    await e.wr(ADJ, 0x55)
    await e.idle(20)
    await e.rdx(SUBSEC)
    await e.idle(3)
    await do_reset(e, 1)
    for a in ALLADDR:
        await e.cyc(addr=a, rstn=0)
    await e.cyc(1, 1, 1, KEY, KEY1, rstn=0)
    await e.idle(600)
    await e.unlock()
    await e.wr(CTRL, 0x3F)
    await e.idle(40)
    await do_reset(e, 3)
    await e.idle(100)


@cocotb.test()
async def t02_keylock(dut):
    e = await mk(dut)
    prot = [(CTRL, 0x3E), (TICKDIV, 0x55), (PRESC, 0x123456), (TIME, 0x12345), (DATE, 0x155555),
            (TRIM, 0xFFF), (ALMT, 0x7FFFFFFF), (ALMS, 0xF7FFF), (WKUP, 0x7FFFF), (ADJ, 0xFFFF),
            (CTRL, 0x300), (CTRL, 0x01)]

    async def try_all():
        for a, d in prot:
            await e.wr(a, d)
            await e.idle(1)

    await e.idle(12)
    await try_all()
    await e.wr(KEY, KEY2)
    await try_all()
    await e.wr(KEY, KEY1)
    await try_all()
    await e.wr(KEY, 0x1234)
    await e.wr(KEY, KEY2)
    await e.idle(1)
    await e.wr(KEY, KEY1)
    await e.wr(KEY, KEY1)
    await e.idle(2)
    # things that must not move the state
    await e.cyc(1, 0, 1, KEY, KEY2)
    await e.cyc(0, 1, 1, KEY, KEY2)
    await e.cyc(1, 1, 0, KEY, KEY2)
    await e.cyc(0, 0, 1, KEY, 0)
    await e.cyc(1, 1, 1, 0x48, 0)
    await e.cyc(1, 1, 1, 0x108, KEY2)
    await e.wr(KEY, KEY2 | 0xABCD0000)
    await e.idle(1)
    await e.wr(KEY, KEY1)
    await e.wr(KEY, KEY2)
    await e.wr(TRIM, 0x5A8)
    await e.wr(KEY, KEY2 ^ 0x10)
    await e.wr(TRIM, 0xA50)
    await e.wr(KEY, KEY1 | 0x77770000, setup=True)
    await e.wr(KEY, KEY1 ^ 0x8000)
    await e.wr(KEY, KEY2)
    await e.wr(0xFFFFF008 | 3, KEY1)
    await e.wr(0x1008, KEY2)
    await e.wr(TRIM, 0x124)
    # single-bit key errors
    for b in range(16):
        await e.wr(KEY, 0)
        await e.wr(KEY, KEY1 ^ (1 << b))
        await e.wr(KEY, KEY2)
        await e.wr(TRIM, b << 3)
        await e.wr(KEY, KEY1)
        await e.wr(KEY, KEY2 ^ (1 << b))
        await e.wr(TRIM, (b << 3) | 0x800)
        await e.wr(KEY, KEY2)
        await e.wr(KEY, KEY1)
        await e.wr(KEY, KEY2)
        await e.wr(TRIM, (b << 4) | 0x400)
    await e.wr(KEY, 0xFFFF)
    await try_all()
    await e.unlock()
    await try_all()
    await e.idle(60)
    await e.wr(CTRL, 0)
    await e.idle(60)


@cocotb.test()
async def t03_init_timebase(dut):
    e = await mk(dut)
    await e.unlock()
    for a, d in ((TICKDIV, 0), (PRESC, 0x000101), (TIME, 0x12345), (DATE, 0x155555)):
        await e.wr(a, d)
    for td in (3, 0, 1, 2):
        await e.config(td=td, ap=1, sp=2)
        for k in range(2 * (td + 1) + 3):
            await e.wr(CTRL, 1)
            await e.idle(k)
            await e.wr(CTRL, 0)
            await e.idle(2)
        await e.wr(CTRL, 0)
        await e.wait('initf', 0)
        for k in range(4 * (td + 1) + 3):
            await e.wr(CTRL, 1)
            await e.wait('initf', 1)
            await e.wr(CTRL, 0)
            await e.idle(k)
            await e.wr(PRESC, (k & 3) | ((k % 5) << 8))
            await e.wr(TIME, (k * 0x1111 + 0x59) & 0xFFFFF)
            if k % 3 == 0:
                await e.wr(CTRL, 1)
                await e.idle(1)
                await e.wr(CTRL, 0)
            await e.wait('initf', 0)
            await e.idle(6)
    # divider restarts by TICKDIV writes
    await e.wr(CTRL, 1)
    await e.wait('initf', 1)
    for k in range(9):
        await e.wr(TICKDIV, 5)
        await e.idle(k)
        await e.wr(TICKDIV, 2 | 0xAB00)
        await e.idle(4)
    # CTRL writes that are not restarts
    for k in range(5):
        await e.wr(CTRL, 0x03)
        await e.idle(k)
        await e.wr(CTRL, 0x11)
        await e.idle(2)
    await e.wr(TICKDIV, 0)
    await e.wr(PRESC, 0xFFFFFFFF)
    await e.wr(TIME, 0xFFFFFFFF)
    await e.wr(DATE, 0xFFFFFFFF)
    await e.wr(CTRL, 0x02)
    await e.wait('initf', 0)
    await e.idle(300, addrs=[TIME, DATE, PRESC])
    await e.config(td=0xFF, ap=0, sp=0)
    await e.idle(300)
    await e.config(td=0, ap=2, sp=1)
    await e.idle(30)


@cocotb.test()
async def t04_calendar(dut):
    rng = random.Random(404)
    e = await mk(dut)
    await e.config(td=0, ap=0, sp=0, ctrl=0x02)
    scen = []
    wd = 0
    feb_years = [0x00, 0x01, 0x02, 0x03, 0x04, 0x10, 0x12, 0x14, 0x16, 0x96, 0x99, 0x0A, 0x1C]
    for y in feb_years:
        for day in (0x28, 0x29, 0x30, 0x31):
            scen.append((mk_time(0x23, 0x59, 0x58), mk_date(wd & 7, y, 0x02, day)))
            wd += 1
    k = 0
    for mon in MONS:
        if mon == 0x02:
            continue
        for day in (0x28, 0x29, 0x30, 0x31):
            y = (0x99, 0x09, 0x19, 0x9F, 0xF9, 0x08)[k % 6]
            scen.append((mk_time(0x23, 0x59, 0x58), mk_date(wd & 7, y, mon, day)))
            wd += 1
            k += 1
    for j in range(330):
        r = rng.random()
        if r < 0.75:
            sec = rng.choice(SECS) if rng.random() < 0.5 else rng.choice([0x58, 0x59])
            mn = rng.choice(SECS) if rng.random() < 0.4 else 0x59
            hr = rng.choice(HRS) if rng.random() < 0.5 else 0x23
            t = mk_time(hr, mn, sec)
            d = mk_date(rng.randint(0, 7), rng.choice(YEARS), rng.choice(MONS), rng.choice(DAYS))
        else:
            t = rng.getrandbits(20)
            d = rng.getrandbits(22)
        scen.append((t | (rng.getrandbits(12) << 20), d | (rng.getrandbits(10) << 22)))
    for j, (t, d) in enumerate(scen):
        if j % 5 == 4:
            await e.config(time=t, date=d, ctrl=0x00)
            await e.idle(6, addrs=[DATE, TIME])
        else:
            await e.config(time=t, date=d, ctrl=0x02)
            await e.idle(4, addrs=[DATE, TIME])


@cocotb.test()
async def t05_cal_wsel0(dut):
    e = await mk(dut)
    await e.config(td=0, ap=0, sp=3, ctrl=0x02)
    for trim, n in ((0x001 << 3, 4150), (0x002 << 3, 2100), (0x1FF << 3, 4150)):
        await e.wr(TRIM, trim)
        await e.idle(n, addrs=[TRIMS])


@cocotb.test()
async def t06_cal_windows(dut):
    e = await mk(dut)
    await e.config(td=0, ap=0, sp=2, ctrl=0x02)
    phases = [((0x1FF << 3) | 2, 1080), ((0x1FF << 3) | 3, 1080), ((0x007 << 3) | 2, 1080),
              ((0x1FF << 3) | 1, 2100), ((0x003 << 3) | 1, 2100),
              (0x004 << 3, 1080), (0x008 << 3, 570), (0x010 << 3, 310), (0x020 << 3, 180),
              (0x040 << 3, 120), (0x080 << 3, 90), (0x100 << 3, 70), (0x004, 40)]
    for trim, n in phases:
        await e.wr(TRIM, trim)
        await e.idle(n, addrs=[TRIMS])
    for ap, sp in ((3, 2), (2, 1), (7, 0), (4, 1)):
        await e.config(ap=ap, sp=sp)
        for trim, n in ((0x004, 70), ((0x1FF << 3) | 4, 150), ((0x100 << 3) | 4, 60),
                        (0x0A0 << 3, 60), (0x000, 30)):
            await e.wr(TRIM, trim)
            await e.idle(n, addrs=[TRIMS])


@cocotb.test()
async def t07_trim_pending(dut):
    e = await mk(dut)
    await e.config(td=0, ap=1, sp=3, ctrl=0)
    for off in range(9):
        await e.wr(TRIM, ((0x100 + off * 0x21) << 3 & 0xFF8) | (off & 3) | 0x4)
        await e.idle(off, addrs=[TRIMS, TRIM])
        await e.wr(TRIM, ((0x0F0 ^ (off * 7)) << 3) | ((off + 1) & 3))
        await e.idle(9, addrs=[TRIMS, TRIM])
    # init mode: ACT follows TRIM
    await e.wr(TRIM, 0x7F8)
    await e.wr(CTRL, 1)
    await e.wr(TRIM, 0x80C)
    await e.wait('initf', 1)
    await e.wr(TRIM, 0x555)
    await e.idle(1, addrs=[TRIMS])
    await e.wr(TRIM, 0xAA8)
    await e.wr(CTRL, 0)
    await e.idle(1)
    await e.wr(TRIM, 0x33C)
    await e.idle(2)
    await e.wr(TRIM, 0xCC0)
    await e.wr(TRIM, 0x0F0)
    await e.wait('initf', 0)
    await e.idle(12, addrs=[TRIMS, TRIM])
    # locked writes ignored
    await e.wr(KEY, 0)
    await e.wr(TRIM, 0xFFF)
    await e.idle(8, addrs=[TRIMS, TRIM])
    await e.unlock()
    for off in range(6):
        await e.wr(TRIM, 0x800 | (off << 4))
        await e.idle(off)
        await e.wr(CTRL, 1)
        await e.idle(4)
        await e.wr(CTRL, 0)
        await e.idle(7, addrs=[TRIMS, TRIM])


@cocotb.test()
async def t08_alarm_fields(dut):
    rng = random.Random(808)
    e = await mk(dut)
    starts = [(mk_time(0x23, 0x59, 0x50), mk_date(7, 0x99, 0x12, 0x31)),
              (mk_time(0x09, 0x59, 0x55), mk_date(3, 0x04, 0x02, 0x28)),
              (mk_time(0x19, 0x09, 0x08), mk_date(6, 0x15, 0x09, 0x30)),
              (mk_time(0x12, 0x34, 0x56), mk_date(1, 0x20, 0x06, 0x09)),
              (mk_time(0x23, 0x59, 0x55), mk_date(2, 0x01, 0x02, 0x28)),
              (mk_time(0x00, 0x00, 0x00), mk_date(5, 0x77, 0x11, 0x19)),
              (mk_time(0x3F, 0x7F, 0x7A), mk_date(0, 0xFF, 0x1F, 0x3F)),
              (mk_time(0x20, 0x29, 0x39), mk_date(4, 0x50, 0x10, 0x10))]
    await e.config(td=0, ap=1, sp=3, ctrl=0)
    for j in range(150):
        if j % 19 == 0:
            t, d = starts[(j // 19) % len(starts)]
            await e.config(time=t, date=d, ctrl=0)
        c = (0x10 if rng.random() < 0.7 else 0) | (0x02 if rng.random() < 0.3 else 0)
        await e.wr(CTRL, c)
        await e.idle(3)
        s = e.m.s
        t, d = s['time'], s['date']
        for k in range(rng.randint(1, 3)):
            t, d = sec_step(t, d)
        wds = rng.getrandbits(1)
        if wds:
            aday = ((d >> 19) & 7) | (rng.getrandbits(3) << 3)
        else:
            aday = d & 0x3F
        v = (t & 0xFFFFF) | (aday << 20) | (wds << 26)
        for b in (27, 28, 29, 30):
            if rng.random() < 0.3:
                v |= 1 << b
        if rng.random() < 0.5:
            v ^= 1 << rng.randrange(27)
        v |= rng.getrandbits(1) << 31
        ssm = rng.choice([0, 0, 0, 1, 2, 3])
        ass = rng.getrandbits(15)
        if rng.random() < 0.6:
            ass = (ass & 0x7FFC) | rng.choice([0, 3, 1, 2])
        await e.wr(ALMT, v)
        await e.wr(ALMS, (ass | (ssm << 16) | (rng.getrandbits(13) << 20) | 0x8000) & 0xFFFFFFFF)  # AUDIT FIX: getrandbits(13) << 20 can exceed 32 bits
        await e.wr(CTRL, c | 4)
        if j % 7 == 0:
            await e.wr(ALMT, 0x78000000)
            await e.wr(ALMS, 0)
        n = rng.randint(20, 34)
        cl = rng.randint(0, n - 1)
        for k in range(n):
            if k == cl:
                await e.wr(STAT, 1 | (rng.getrandbits(28) << 3))
            else:
                await e.idle(1, addrs=[STAT])
    # frequent matches with flag clears on the same edges
    for ssm, ass in ((0, 0), (1, 0), (1, 1), (2, 3)):
        await e.wr(CTRL, 0x10)
        await e.idle(3)
        await e.wr(ALMT, 0x78000000)
        await e.wr(ALMS, ass | (ssm << 16))
        await e.wr(CTRL, 0x14)
        await e.idle(5)
        for k in range(22):
            await e.wr(STAT, 1)
        await e.idle(3)
        for k in range(8):
            await e.wr(STAT, 1)
            await e.idle(k % 3)
    # alarm registers in init mode with ALME=1, and sampling in init mode
    await e.wr(CTRL, 0x15)
    await e.wait('initf', 1)
    await e.wr(ALMT, 0x78012345)
    await e.wr(ALMS, 0x30001)
    await e.idle(6)
    await e.wr(STAT, 1)
    await e.idle(4)
    await e.wr(CTRL, 0x14)
    await e.wait('initf', 0)
    await e.wr(ALMT, 0)
    await e.idle(30)


@cocotb.test()
async def t09_alarm_subsec(dut):
    rng = random.Random(909)
    e = await mk(dut)
    await e.config(td=0, ap=0, sp=7, ctrl=0)
    await e.wr(ADJ, 0x2AAA << 1)
    await e.idle(4)
    for rep in range(2):
        for nb in range(16):
            await e.wr(CTRL, 0)
            await e.idle(3)
            ss = e.m.s['ss']
            target = (ss - 14 - rng.randint(0, 5)) & 0xFFFF
            mask = (1 << nb) - 1
            if rep == 0:
                ass = ((target & mask) | ((target ^ 0xFFFF) & (mask ^ 0xFFFF))) & 0x7FFF
            else:
                ass = target & 0x7FFF
                if nb >= 1:
                    ass ^= 1 << (nb - 1)
            await e.wr(ALMT, 0x78000000)
            await e.wr(ALMS, ass | (nb << 16))
            await e.wr(CTRL, 0x14)
            await e.idle(40, addrs=[STAT, ALMS])
            await e.wr(STAT, 1)
    # SS bit 15 set: never compared
    await e.wr(CTRL, 0)
    await e.wr(ADJ, 0xFFFE)
    await e.idle(4)
    for nb in (15, 14, 15, 8):
        await e.wr(CTRL, 0)
        await e.idle(3)
        ss = e.m.s['ss']
        target = (ss - 12) & 0x7FFF
        await e.wr(ALMT, 0x78000000)
        await e.wr(ALMS, target | (nb << 16))
        await e.wr(CTRL, 0x14)
        await e.idle(30, addrs=[STAT, SUBSEC])
        await e.wr(STAT, 1)


@cocotb.test()
async def t10_wakeup(dut):
    e = await mk(dut)
    for td, wss, rls in ((0, range(8), (0, 1, 3, 6)), (2, (0, 1, 2, 4), (0, 2))):
        await e.config(td=td, ap=0, sp=1, ctrl=0)
        j = 0
        for ws in wss:
            for rl in rls:
                j += 1
                await e.wr(CTRL, 0)
                await e.idle(3 * (td + 1))
                await e.wr(WKUP, rl | (ws << 16) | (0x1AB << 19))
                await e.idle(1, addrs=[WKCNT])
                await e.wr(CTRL, 0x08 | (0x20 if j % 3 else 0))
                await e.wr(WKUP, 0x7FFFF)
                if ws < 4:
                    n = (3 * (rl + 1) * (1 << (ws + 1)) + 8) * (td + 1)
                elif ws in (4, 6):
                    n = ((rl + 1) * 6 + 8) * (td + 1)
                else:
                    n = 16
                for k in range(n):
                    if k % 7 == 3:
                        await e.wr(STAT, 2)
                    else:
                        await e.idle(1, addrs=[WKCNT])
    await e.config(td=0, ap=0, sp=1, ctrl=0)
    # expiry and clear on the same edge
    for ws in (0, 4, 1):
        await e.wr(CTRL, 0)
        await e.idle(3)
        await e.wr(WKUP, ws << 16)
        await e.wr(CTRL, 0x28)
        await e.idle(4)
        for k in range(14):
            await e.wr(STAT, 2)
        await e.idle(2)
        for k in range(8):
            await e.wr(STAT, 2)
            await e.idle(k % 3)
    # width of the counter and of the load value
    for ws, rl in ((5, 0xFFFF), (7, 0x8000), (4, 0xFFFF), (0, 0xFFFF), (5, 0), (6, 0x00FF), (3, 0x0100)):
        await e.wr(CTRL, 0)
        await e.idle(3)
        await e.wr(WKUP, rl | (ws << 16))
        await e.idle(2, addrs=[WKCNT])
        await e.wr(CTRL, 0x08)
        await e.idle(40, addrs=[WKCNT])
    # enable rules
    await e.wr(CTRL, 0)
    await e.wr(CTRL, 0x08)
    await e.idle(1)
    await e.wr(CTRL, 0x08)
    await e.idle(3)
    await e.wr(WKUP, 0x00001)
    await e.wr(CTRL, 0x08)
    await e.wr(WKUP, 0x10003)
    await e.wr(CTRL, 0)
    await e.wr(WKUP, 0x20002)
    await e.wr(CTRL, 0x08)
    await e.idle(1)
    await e.wr(CTRL, 0)
    await e.idle(1)
    await e.wr(CTRL, 0x08)
    await e.idle(1)
    await e.wr(CTRL, 0x08)
    await e.idle(6)
    await e.wr(CTRL, 0x28)
    await e.idle(5)
    # the timer keeps running in initialization mode
    await e.wr(CTRL, 0)
    await e.idle(3)
    await e.wr(WKUP, 0x10001)
    await e.wr(CTRL, 0x28)
    await e.idle(5)
    await e.wr(CTRL, 0x29)
    await e.idle(20, addrs=[WKCNT])
    await e.wr(STAT, 2)
    await e.idle(12, addrs=[WKCNT])
    await e.wr(CTRL, 0x21)
    await e.idle(6)
    await e.wr(WKUP, 0x00000)
    await e.wr(CTRL, 0x28)
    await e.idle(20, addrs=[WKCNT])


@cocotb.test()
async def t11_shift(dut):
    e = await mk(dut)
    await e.config(td=1, ap=2, sp=5, ctrl=0x02,
                   time=mk_time(0x23, 0x59, 0x55), date=mk_date(7, 0x99, 0x12, 0x31))
    vals = [0x0001, 0x0002, 0x0003, 0x0000, 0x0007, 0x000A, 0x0005, 0x0011]
    for j in range(80):
        v = vals[j % 8]
        await e.wr(ADJ, v | (0x5A5A << 16))
        if j % 5 == 0:
            await e.wr(ADJ, 0xFFFF)
        await e.idle(4 + (j * 7) % 37, addrs=[SUBSEC, TIME, ADJ, DATE])
    # shift applied on a spre event, with and without hour commands
    for j, v in enumerate((1, 0, 3, 2, 1, 5, 1, 0x0D)):
        await e.wait('ss', 0, addrs=[TIME, SUBSEC])
        await e.idle(j % 6)
        await e.wr(ADJ, v)
        if j % 2 == 1:
            await e.wr(CTRL, 0x102 if j % 4 == 1 else 0x202)
        await e.idle(14, addrs=[TIME, DATE, SUBSEC])
    # shift dropped (or not) by initialization mode
    for off in range(8):
        await e.wr(ADJ, 0x0003)
        await e.idle(off)
        await e.wr(CTRL, 0x03)
        await e.idle(2)
        await e.wr(ADJ, 0x0009)
        await e.wait('initf', 1)
        await e.wr(ADJ, 0x0021)
        await e.wr(CTRL, 0x02)
        await e.wr(ADJ, 0x0041)
        await e.wait('initf', 0)
        await e.idle(8, addrs=[TIME, SUBSEC, ADJ])
    # locked write
    await e.wr(KEY, 0)
    await e.wr(ADJ, 0x0101)
    await e.idle(3)
    await e.unlock()
    # big shifts, wrap of the 16-bit counter
    for v in (0xFFFE, 0xFFFF, 0xFFFE, 0x8001):
        await e.wr(ADJ, v)
        await e.idle(14, addrs=[SUBSEC, TIME, LIVE])
    await e.idle(30, addrs=[SUBSEC, TIME])


@cocotb.test()
async def t12_hour_commands(dut):
    e = await mk(dut)
    await e.config(td=0, ap=0, sp=0, ctrl=0x02)
    hrs = [0x00, 0x01, 0x09, 0x10, 0x19, 0x20, 0x22, 0x23, 0x24, 0x29, 0x30, 0x3F, 0x0F, 0x1A, 0x39, 0x0A]
    j = 0
    for h in hrs:
        for cmd in (0x100, 0x200, 0x300):
            for mn, sc in ((0x30, 0x15), (0x59, 0x57)):
                j += 1
                await e.config(time=mk_time(h, mn, sc), date=mk_date(7 - (j % 3), 0x99, 0x12, 0x31))
                await e.idle(j % 3, addrs=[TIME, DATE])
                await e.wr(CTRL, 0x02 | cmd)
                if j % 4 == 0:
                    await e.wr(CTRL, 0x02 | (cmd ^ 0x300))
                await e.idle(3, addrs=[TIME, DATE])
    await e.config(td=1, ap=1, sp=2, ctrl=0x02)
    for off in range(14):
        await e.config(time=mk_time(0x09 if off % 2 else 0x23, 0x59, 0x58),
                       date=mk_date(7, 0x03, 0x02, 0x28))
        await e.idle(off, addrs=[TIME, DATE])
        await e.wr(CTRL, 0x102)
        await e.idle(5, addrs=[TIME, STAT])
        if off % 3 == 0:
            await e.wr(CTRL, 0x202)
        await e.idle(16, addrs=[TIME, DATE])
        await e.wr(CTRL, 0x202)
        await e.idle(3 + off, addrs=[TIME, DATE])
        await e.wr(CTRL, 0x302)
        await e.idle(14, addrs=[TIME, DATE])
    # pending commands dropped by initialization mode; commands ignored there
    for off in range(6):
        await e.wr(CTRL, 0x102 if off % 2 else 0x202)
        await e.idle(off)
        await e.wr(CTRL, 0x003)
        await e.idle(1)
        await e.wr(CTRL, 0x303)
        await e.wait('initf', 1)
        await e.wr(CTRL, 0x303)
        await e.idle(2)
        await e.wr(CTRL, 0x302)
        await e.wait('initf', 0)
        await e.idle(14, addrs=[TIME, DATE])
    # locked command
    await e.wr(KEY, 0)
    await e.wr(CTRL, 0x302)
    await e.idle(14)


@cocotb.test()
async def t13_shadow_locks(dut):
    rng = random.Random(1313)
    e = await mk(dut)
    lim = 0
    for td, ap, sp in ((1, 0, 1), (0, 0, 0), (2, 1, 1), (0, 1, 2)):
        await e.config(td=td, ap=ap, sp=sp, time=mk_time(0x23, 0x59, 0x50),
                       date=mk_date(7, 0x99, 0x12, 0x31), ctrl=0)
        lim = e.ncyc + 800
        while e.ncyc < lim:
            r = rng.random()
            if r < 0.30:
                await e.idle(rng.randint(1, 4), addrs=[TIME, DATE, SUBSEC])
            elif r < 0.42:
                await e.rdx(SUBSEC, setup=rng.random() < 0.3)
            elif r < 0.54:
                await e.rdx(TIME, setup=rng.random() < 0.3)
            elif r < 0.68:
                await e.rdx(DATE, setup=rng.random() < 0.3)
            elif r < 0.76:
                await e.wr(STAT, 4 | (rng.getrandbits(8) << 3))
            elif r < 0.81:
                await e.wr(CTRL, (e.m.rd(CTRL) ^ 2) & 0x3E)
            elif r < 0.85:
                await e.wr(ADJ, rng.choice([0, 1, 2, 3]))
            elif r < 0.90:
                await e.rdx(rng.choice([CTRL, STAT, LIVE, 0x40, SUBSEC | 0x40, TIME | 0x400,
                                        DATE | 0x100, SUBSEC | 0xFFFFF003, DATE | 2]))
            elif r < 0.94:
                await e.cyc(1, 0, 0, rng.choice([SUBSEC, TIME, DATE]), 0)
            elif r < 0.97:
                await e.cyc(0, 1, 0, rng.choice([SUBSEC, TIME, DATE]), 0)
            elif r < 0.985:
                await e.wr(rng.choice([SUBSEC, TIME, DATE]), rng.getrandbits(22))
            else:
                await e.config()


def rand_time(rng):
    if rng.random() < 0.75:
        sec = rng.choice(SECS) if rng.random() < 0.5 else rng.choice([0x57, 0x58, 0x59])
        mn = rng.choice(SECS) if rng.random() < 0.4 else 0x59
        hr = rng.choice(HRS) if rng.random() < 0.5 else 0x23
        return mk_time(hr, mn, sec)
    return rng.getrandbits(20)


def rand_date(rng):
    if rng.random() < 0.8:
        return mk_date(rng.randint(0, 7), rng.choice(YEARS), rng.choice(MONS), rng.choice(DAYS))
    return rng.getrandbits(22)


def rand_almt(rng, s):
    t, d = s['time'], s['date']
    for k in range(rng.randint(0, 3)):
        t, d = sec_step(t, d)
    wds = rng.getrandbits(1)
    if wds:
        aday = ((d >> 19) & 7) | (rng.getrandbits(3) << 3)
    else:
        aday = d & 0x3F
    v = (t & 0xFFFFF) | (aday << 20) | (wds << 26)
    for b in (27, 28, 29, 30):
        if rng.random() < 0.4:
            v |= 1 << b
    if rng.random() < 0.3:
        v ^= 1 << rng.randrange(27)
    return v | (rng.getrandbits(1) << 31)


async def random_run(dut, seed, ncycles, tds, aps, sps):
    rng = random.Random(seed)
    e = await mk(dut)
    await e.config(td=rng.choice(tds), ap=rng.choice(aps), sp=rng.choice(sps),
                   time=rand_time(rng), date=rand_date(rng), ctrl=rng.getrandbits(5) << 1)

    async def rw(addr, data):
        await e.wr(addr, data, setup=rng.random() < 0.25)

    while e.ncyc < ncycles:
        s = e.m.s
        if not s['unlk'] and rng.random() < 0.5:
            await e.unlock()
            continue
        r = rng.random()
        if r < 0.25:
            await e.idle(rng.randint(1, 8))
        elif r < 0.37:
            c = e.m.rd(CTRL)
            for b in (1, 2, 3, 4, 5):
                if rng.random() < 0.25:
                    c ^= 1 << b
            if rng.random() < (0.3 if (c & 1) else 0.12):
                c ^= 1
            if rng.random() < 0.25:
                c |= 0x100
            if rng.random() < 0.2:
                c |= 0x200
            c |= (rng.getrandbits(22) << 10) | (rng.getrandbits(2) << 6)
            await rw(CTRL, c)
        elif r < 0.42:
            await rw(STAT, rng.getrandbits(3) | (rng.getrandbits(29) << 3))
        elif r < 0.45:
            await rw(KEY, rng.choice([KEY1, KEY2, KEY1, KEY2, 0, KEY1 ^ 4, KEY2 ^ 0x100])
                     | (rng.getrandbits(16) << 16))
        elif r < 0.49:
            await rw(TICKDIV, rng.choice(tds) | (rng.getrandbits(8) << 8))
        elif r < 0.53:
            await rw(PRESC, rng.choice(aps) | (rng.choice(sps) << 8) | (rng.getrandbits(1) << 7)
                     | (rng.getrandbits(9) << 23))
        elif r < 0.57:
            await rw(TIME, rand_time(rng) | (rng.getrandbits(12) << 20))
        elif r < 0.61:
            await rw(DATE, rand_date(rng) | (rng.getrandbits(10) << 22))
        elif r < 0.67:
            w = rng.choice([0, 0, 1, 2, 3])
            ln = (4096, 2048, 1024, 1024)[w]
            if s['calcnt'] + 250 >= ln:
                w = 0
            msk = rng.getrandbits(9)
            if rng.random() < 0.5:
                msk |= 0x180
            await rw(TRIM, w | (rng.getrandbits(1) << 2) | (msk << 3) | (rng.getrandbits(20) << 12))
        elif r < 0.72:
            await rw(ALMT, rand_almt(rng, s))
        elif r < 0.76:
            ssm = rng.choice([0, 0, 1, 1, 2, 3, 4, 15, 8])
            if rng.random() < 0.7:
                ass = (s['ss'] - rng.randint(0, 4)) & 0x7FFF
            else:
                ass = rng.getrandbits(15)
            await rw(ALMS, ass | (ssm << 16) | (rng.getrandbits(1) << 15) | (rng.getrandbits(12) << 20))
        elif r < 0.80:
            await rw(WKUP, rng.choice([0, 0, 1, 2, 3, 4]) | (rng.randint(0, 7) << 16)
                     | (rng.getrandbits(13) << 19))
        elif r < 0.85:
            if rng.random() < 0.04:
                frac = rng.getrandbits(15)
            else:
                frac = rng.choice([0, 0, 1, 1, 2, 3, 5])
            await rw(ADJ, (frac << 1) | rng.getrandbits(1) | (rng.getrandbits(16) << 16))
        elif r < 0.93:
            a = rng.choice([SUBSEC, TIME, DATE, SUBSEC, TIME, DATE, STAT, LIVE, TRIMS, WKCNT, KEY])
            await e.rdx(a, setup=rng.random() < 0.25)
        elif r < 0.95:
            a = rng.choice([SUBSEC, TRIMS, WKCNT, LIVE, 0x40, 0x104, 0x400, 0x808, 0x420, 0x7C])
            await rw(a, rng.getrandbits(32))
        elif r < 0.97:
            a = rng.choice([KEY, CTRL, TRIM, STAT, ADJ, ALMT, WKUP])
            await e.cyc(1, 0, 1, a, rng.choice([0, 0x7, 0x3F, rng.getrandbits(32)]))
        elif r < 0.99:
            a = rng.choice([KEY, CTRL, TRIM, STAT, ADJ, SUBSEC, TIME, DATE])
            await e.cyc(0, 1, rng.getrandbits(1), a, rng.choice([0, 0x7, 0x3F, rng.getrandbits(32)]))
        else:
            if rng.random() < 0.3:
                await do_reset(e, rng.randint(1, 2))
                if rng.random() < 0.7:
                    await e.config(td=rng.choice(tds), ap=rng.choice(aps), sp=rng.choice(sps),
                                   time=rand_time(rng), date=rand_date(rng),
                                   ctrl=rng.getrandbits(5) << 1)
            else:
                await e.idle(rng.randint(10, 40))


@cocotb.test()
async def t20_random_fast_a(dut):
    await random_run(dut, 2001, 6000, [0, 0, 1], [0, 1, 2, 3], [0, 1, 2, 3])


@cocotb.test()
async def t21_random_mixed_a(dut):
    await random_run(dut, 2102, 6000, [0, 1, 2, 3, 5], [0, 1, 3, 4, 7], [0, 1, 2, 5, 9])


@cocotb.test()
async def t22_random_fast_b(dut):
    await random_run(dut, 2203, 6000, [0, 0, 0, 1], [0, 0, 1, 3, 4], [0, 0, 1, 2])


@cocotb.test()
async def t23_random_mixed_b(dut):
    await random_run(dut, 2304, 6000, [0, 1, 2], [0, 1, 2, 3, 8], [0, 1, 3, 4])
