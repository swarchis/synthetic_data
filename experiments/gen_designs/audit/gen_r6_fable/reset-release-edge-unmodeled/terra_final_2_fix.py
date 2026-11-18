import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


def second_step(t, d):
    sec = t & 127
    minute = (t >> 7) & 127
    hour = (t >> 14) & 63

    if sec == 0x59:
        sec = 0
        if minute == 0x59:
            minute = 0
            hour, d = hour_up(hour, d)
        elif (minute & 15) == 9:
            minute = ((((minute >> 4) + 1) & 7) << 4)
        else:
            minute = (minute & 0x70) | (((minute & 15) + 1) & 15)
    elif (sec & 15) == 9:
        sec = ((((sec >> 4) + 1) & 7) << 4)
    else:
        sec = (sec & 0x70) | (((sec & 15) + 1) & 15)
    return sec | (minute << 7) | (hour << 14), d


def date_up(d):
    day = d & 63
    month = (d >> 6) & 31
    year = (d >> 11) & 255
    weekday = (d >> 19) & 7
    weekday = 1 if weekday == 7 else (weekday + 1) & 7

    if month in (4, 6, 9, 0x11):
        last = 0x30
    elif month == 2:
        yu = year & 15
        yt = year >> 4
        leap = (yu & 1) == 0 and ((yu >> 1) & 1) == (yt & 1)
        last = 0x29 if leap else 0x28
    else:
        last = 0x31

    if day == last:
        day = 1
        if month == 0x12:
            month = 1
            if year == 0x99:
                year = 0
            elif (year & 15) == 9:
                year = ((((year >> 4) + 1) & 15) << 4)
            else:
                year = (year & 0xf0) | (((year & 15) + 1) & 15)
        elif (month & 15) == 9:
            month = ((1 - ((month >> 4) & 1)) << 4)
        else:
            month = (month & 16) | (((month & 15) + 1) & 15)
    elif (day & 15) == 9:
        day = ((((day >> 4) + 1) & 3) << 4)
    else:
        day = (day & 0x30) | (((day & 15) + 1) & 15)

    return day | (month << 6) | (year << 11) | (weekday << 19)


def hour_up(hour, d):
    if hour == 0x23:
        return 0, date_up(d)
    if (hour & 15) == 9:
        return ((((hour >> 4) + 1) & 3) << 4), d
    return (hour & 0x30) | (((hour & 15) + 1) & 15), d


def hour_down(hour):
    if hour == 0:
        return 0
    if (hour & 15) == 0:
        return ((((hour >> 4) - 1) & 3) << 4) | 9
    return (hour & 0x30) | ((hour & 15) - 1)


def make_time(h, m, s):
    return (h << 14) | (m << 7) | s


def make_date(y, m, d, wd):
    return (wd << 19) | (y << 11) | (m << 6) | d


class Model:
    def __init__(self):
        self.s = {
            "ctrl": 0, "key": 0, "div": 3, "presc": 0xf07,
            "time": 0, "date": 0x300041, "ss": 15, "apc": 7,
            "tdc": 0, "cph": 0, "st": 0, "sd": 0x300041, "sss": 15,
            "trim": 0, "act": 0, "cal": 0, "trimp": 0, "trimn": 0,
            "initf": 0, "initn": 0, "sync": 0, "tlk": 0, "dlk": 0,
            "almt": 0, "alms": 0, "almwf": 0, "almn": 0, "almf": 0,
            "wkup": 0, "wkc": 0, "wkd": 0, "wkwf": 0, "wkn": 0,
            "wkf": 0, "adj": 0, "adjp": 0, "hinc": 0, "hdec": 0,
            "apre": 0, "spre": 0, "alarm": 0
        }

    def stat(self):
        s = self.s
        return (s["almf"] | (s["wkf"] << 1) | (s["sync"] << 2) |
                (s["initf"] << 3) | (s["trimp"] << 4) |
                (s["adjp"] << 5) | (s["hinc"] << 6) |
                (s["hdec"] << 7) | (s["almwf"] << 8) |
                (s["wkwf"] << 9) | (s["tlk"] << 10) |
                (s["dlk"] << 11) | ((s["key"] == 2) << 12) |
                ((s["key"] == 1) << 13))

    def read(self, addr):
        s = self.s
        a = addr & 0xffc
        bypass = (s["ctrl"] >> 1) & 1
        vals = {
            0x00: s["ctrl"], 0x04: self.stat(), 0x08: 0,
            0x0c: s["div"], 0x10: s["presc"],
            0x14: s["time"] if bypass else s["st"],
            0x18: s["date"] if bypass else s["sd"],
            0x1c: s["ss"] if bypass else s["sss"],
            0x20: s["trim"], 0x24: s["act"] | (s["cal"] << 16),
            0x28: s["almt"], 0x2c: s["alms"], 0x30: s["wkup"],
            0x34: s["wkc"] | (s["wkd"] << 20), 0x38: s["adj"],
            0x3c: s["ss"] | (s["apc"] << 16) |
                  (s["cph"] << 23) | (s["tdc"] << 24)
        }
        return vals.get(a, 0)

    def step(self, sel, enable, write, addr, data):
        o = self.s.copy()
        n = self.s
        a = addr & 0xffc
        wr = bool(sel and enable and write)
        rd = bool(sel and enable and not write)
        unlocked = o["key"] == 2
        cw = wr and a == 0 and unlocked
        tw = wr and a == 0x20 and unlocked
        dw = wr and a == 0x0c and unlocked and o["initf"]
        pw = wr and a == 0x10 and unlocked and o["initf"]
        timew = wr and a == 0x14 and unlocked and o["initf"]
        datew = wr and a == 0x18 and unlocked and o["initf"]
        aw = wr and a == 0x38 and unlocked and not o["initf"] and not o["adjp"]
        sw = wr and a == 4
        tick = o["tdc"] == o["div"]
        init = o["ctrl"] & 1
        byp = (o["ctrl"] >> 1) & 1
        alme = (o["ctrl"] >> 2) & 1
        wken = (o["ctrl"] >> 3) & 1
        restart = dw or (cw and not (data & 1) and init and o["initf"])
        n["tdc"] = 0 if tick or restart else (o["tdc"] + 1) & 255

        # Initialization handshake.
        if init == o["initf"]:
            n["initn"] = 0
        elif tick:
            limit = 2 if init else 4
            if o["initn"] + 1 == limit:
                n["initf"] = init
                n["initn"] = 0
            else:
                n["initn"] = o["initn"] + 1
        leaving = o["initf"] and not n["initf"]

        # Calibration and pulse generation use the old active setting.
        wsel = o["act"] & 3
        length = 4096 if wsel == 0 else (2048 if wsel == 1 else 1024)
        if tick:
            n["cal"] = (o["cal"] + 1) % length
        msk = (o["act"] >> 3) & 511
        masked = False
        for k in range(9):
            if (wsel == 1 and k == 0) or (wsel >= 2 and k < 2):
                continue
            bits = 12 - k
            if (msk & (1 << k)) and (o["cal"] & ((1 << bits) - 1)) == (1 << (bits - 1)):
                masked = True
        ap = o["presc"] & 127
        sp = (o["presc"] >> 8) & 0x7fff
        insert = bool((o["act"] & 4) and ap >= 3 and (o["cal"] & 7) == 0)
        pulses = 0
        if tick and not o["initf"]:
            pulses = 1 - int(masked) + int(insert)
        apc = o["apc"]
        apre = False
        for unused in range(pulses):
            if apc == 0:
                apre = True
                apc = ap
            else:
                apc -= 1
        n["apc"] = apc
        spre = apre and o["ss"] == 0
        n["apre"] = int(apre)
        n["spre"] = int(spre)

        if apre:
            n["ss"] = sp if o["ss"] == 0 else o["ss"] - 1
        if leaving:
            n["apc"] = ap
            n["ss"] = sp

        if o["initf"]:
            n["act"] = (data & 0xfff) if tw else o["trim"]
            n["trimp"] = 0
            n["trimn"] = 0
        elif o["trimp"] and apre:
            if o["trimn"] == 2:
                n["act"] = (data & 0xfff) if tw else o["trim"]
                n["trimp"] = 0
                n["trimn"] = 0
            else:
                n["trimn"] = o["trimn"] + 1
        if tw:
            n["trim"] = data & 0xfff
            if not o["initf"] and not o["trimp"]:
                n["trimp"] = 1
                n["trimn"] = 0

        # Calendar, shift and hour commands.
        t, d = o["time"], o["date"]
        if spre:
            t, d = second_step(t, d)
        applying = bool(apre and o["adjp"] and not o["initf"])
        if applying:
            n["ss"] = (n["ss"] + (o["adj"] >> 1)) & 0xffff
            if o["adj"] & 1:
                t, d = second_step(t, d)
            n["adjp"] = 0
        if spre:
            h = (t >> 14) & 63
            if o["hinc"] and not o["hdec"]:
                h, d = hour_up(h, d)
            elif o["hdec"] and not o["hinc"]:
                h = hour_down(h)
            t = (t & 0x3fff) | (h << 14)
            n["hinc"] = 0
            n["hdec"] = 0
        if o["initf"]:
            n["adjp"] = 0
            n["hinc"] = 0
            n["hdec"] = 0
        if aw:
            n["adj"] = data & 0xffff
            n["adjp"] = 1
        if timew:
            t = data & 0xfffff
        if datew:
            d = data & 0x3fffff
        n["time"], n["date"] = t, d

        # Shadow copies and locks.
        copy = bool(tick and not o["initf"] and o["cph"])
        if o["initf"]:
            n["cph"] = 0
        elif tick:
            n["cph"] = 1 - o["cph"]
        if copy:
            n["sss"] = o["ss"]
            if not o["tlk"] and not (rd and a == 0x1c):
                n["st"] = o["time"]
            if not o["dlk"] and not (rd and a in (0x1c, 0x14)):
                n["sd"] = o["date"]
        if rd and a == 0x1c:
            n["tlk"], n["dlk"] = 1, 1
        elif rd and a == 0x14:
            n["dlk"] = 1
        elif rd and a == 0x18:
            n["tlk"], n["dlk"] = 0, 0
        if o["initf"] or byp or o["adjp"]:
            n["sync"] = 0
        elif copy:
            n["sync"] = 1
        elif sw and (data & 4):
            n["sync"] = 0

        # Alarm write-ready handshake.
        if alme or o["initf"]:
            n["almwf"] = 0
            n["almn"] = 0
        elif not o["almwf"] and tick:
            if o["almn"] == 1:
                n["almwf"] = 1
            else:
                n["almn"] = 1

        # Alarm comparator samples live values and the previous output pulses.
        ssm = (o["alms"] >> 16) & 15
        sample = alme and (o["apre"] if ssm else o["spre"])
        at = o["almt"]
        sec = o["time"] & 127
        minute = (o["time"] >> 7) & 127
        hour = (o["time"] >> 14) & 63
        day = o["date"] & 63
        wd = (o["date"] >> 19) & 7
        aday = (at >> 20) & 63
        daymatch = (wd == (aday & 7)) if (at & (1 << 26)) else (day == aday)
        submask = (1 << ssm) - 1 if ssm else 0
        match = bool(sample and
                     ((at & (1 << 27)) or sec == (at & 127)) and
                     ((at & (1 << 28)) or minute == ((at >> 7) & 127)) and
                     ((at & (1 << 29)) or hour == ((at >> 14) & 63)) and
                     ((at & (1 << 30)) or daymatch) and
                     ((o["ss"] & submask) == (o["alms"] & submask)))
        n["alarm"] = int(match)
        if sw and (data & 1):
            n["almf"] = 0
        if match:
            n["almf"] = 1

        # Wakeup counter and write-ready handshake.
        wkselect = (o["wkup"] >> 16) & 7
        load = (o["wkup"] & 0xffff) + (65536 if wkselect in (5, 7) else 0)
        expiry = False
        if not wken:
            n["wkd"] = 0
            n["wkc"] = load
        else:
            if tick:
                n["wkd"] = (o["wkd"] + 1) & 15
            if wkselect < 4:
                event = tick and (o["wkd"] & ((1 << (wkselect + 1)) - 1)) == ((1 << (wkselect + 1)) - 1)
            else:
                event = bool(o["spre"])
            if event:
                if o["wkc"] == 0:
                    expiry = True
                    n["wkc"] = load
                else:
                    n["wkc"] = o["wkc"] - 1
        if sw and (data & 2):
            n["wkf"] = 0
        if expiry:
            n["wkf"] = 1
        if o["wkwf"] != wken:
            n["wkn"] = 0
        elif tick:
            if o["wkn"] == 1:
                n["wkwf"] = 1 - wken
                n["wkn"] = 0
            else:
                n["wkn"] = 1

        # APB writes, all conditions evaluated using old state.
        if wr and a == 8:
            key = data & 0xffff
            if key == 0x3c96:
                n["key"] = 2 if o["key"] == 2 else 1
            elif key == 0xb14d:
                n["key"] = 2 if o["key"] in (1, 2) else 0
            else:
                n["key"] = 0
        if cw:
            newctrl = data & 0x37
            if (data & 8) and (wken or o["wkwf"]):
                newctrl |= 8
            n["ctrl"] = newctrl
            if not o["initf"]:
                if data & 0x100:
                    n["hinc"] = 1
                if data & 0x200:
                    n["hdec"] = 1
        if dw:
            n["div"] = data & 255
        if pw:
            n["presc"] = data & 0x7fff7f
        if wr and unlocked and (o["initf"] or (not alme and o["almwf"])):
            if a == 0x28:
                n["almt"] = data & 0x7fffffff
            if a == 0x2c:
                n["alms"] = data & 0xf7fff
        if wr and a == 0x30 and unlocked and not wken and o["wkwf"]:
            n["wkup"] = data & 0x7ffff


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.model = Model()
        self.cycles = 0

    async def cycle(self, addr=0x3c, data=0, sel=0, enable=0, write=0):
        dut = self.dut
        await FallingEdge(dut.PCLK)
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = write
        dut.PADDR.value = addr
        dut.PWDATA.value = data
        await Timer(1, unit="ns")
        assert int(dut.PREADY.value) == 1
        expected = self.model.read(addr)
        actual = int(dut.PRDATA.value)
        assert actual == expected, (
            "pre edge cycle %d addr %08x got %08x expected %08x" %
            (self.cycles, addr, actual, expected))
        await RisingEdge(dut.PCLK)
        self.model.step(sel, enable, write, addr, data)
        await ReadOnly()
        self.cycles += 1
        expected = self.model.read(addr)
        actual = int(dut.PRDATA.value)
        assert actual == expected, (
            "post edge cycle %d addr %08x got %08x expected %08x" %
            (self.cycles, addr, actual, expected))
        s = self.model.s
        assert int(dut.PREADY.value) == 1
        assert int(dut.apre_o.value) == s["apre"], "apre cycle %d" % self.cycles
        assert int(dut.spre_o.value) == s["spre"], "spre cycle %d" % self.cycles
        assert int(dut.alarm_o.value) == s["alarm"], "alarm cycle %d" % self.cycles
        assert int(dut.wkup_o.value) == s["wkf"], "wakeup cycle %d" % self.cycles
        irq = ((s["almf"] and (s["ctrl"] & 0x10)) or
               (s["wkf"] and (s["ctrl"] & 0x20)))
        assert int(dut.IRQ.value) == int(bool(irq)), "irq cycle %d" % self.cycles

    async def wr(self, addr, data):
        await self.cycle(addr, data, 1, 1, 1)

    async def rd(self, addr):
        await self.cycle(addr, 0, 1, 1, 0)

    async def wait(self, count):
        addresses = (0x3c, 0x24, 0x04, 0x34, 0x14, 0x18, 0x1c, 0x00)
        for i in range(count):
            await self.cycle(addresses[i % len(addresses)])

    async def unlock(self):
        await self.wr(8, 0xabcd3c96)
        await self.wr(8, 0x1234b14d)

    async def enter(self, ctrl=2):
        await self.wr(0, ctrl | 1)
        await self.wait(12)

    async def leave(self, ctrl=2):
        await self.wr(0, ctrl & ~1)
        await self.wait(12)


@cocotb.test()
async def rtc_reference_test(dut):
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    await Timer(22, unit="ns")
    await FallingEdge(dut.PCLK)
    await RisingEdge(dut.PCLK)  # AUDIT FIX: release reset after a rising edge, so the edge before cycle()'s FallingEdge is still in reset
    await Timer(1, unit="ns")
    dut.PRESETn.value = 1

    b = Bench(dut)
    rng = Random(724195)

    # Locked writes, key state machine, ignored address bits and APB gating.
    for addr in (0, 0x0c, 0x10, 0x14, 0x18, 0x20, 0x28, 0x2c, 0x30, 0x38):
        await b.wr(addr, 0xffffffff)
    await b.wr(8, 0xb14d)
    await b.wr(8, 0x3c96)
    await b.wr(8, 0x3c96)
    await b.wr(8, 0x1111)
    await b.wr(8, 0xb14d)
    await b.unlock()
    await b.wr(8, 0x3c96)
    await b.wr(8, 0xb14d)
    for i in range(64):
        addr = rng.choice(list(range(0, 0x44, 4))) | rng.randrange(4) | 0xa5000000
        await b.cycle(addr, rng.getrandbits(32), rng.randrange(2), 0, 1)
    await b.wr(0x1000 + 0x20 + 3, 0xabcdef55)
    await b.wr(0x1040, 0xffffffff)

    # Configure a fast timebase. Writes to initialization-only registers
    # before INITF and writes to read-only registers are also exercised.
    await b.enter()
    await b.wr(0x0c, 0)
    await b.wr(0x10, (3 << 8) | 3)
    await b.wr(0x1c, 0xffffffff)
    await b.wr(0x24, 0xffffffff)
    await b.wr(0x34, 0xffffffff)
    await b.wr(0x3c, 0xffffffff)
    await b.wr(0x20, 0)
    await b.leave()

    # Calendar boundaries, including invalid BCD fields and leap-year cases.
    cases = [
        (0x23, 0x59, 0x59, 0x99, 0x12, 0x31, 7),
        (0x23, 0x59, 0x59, 0x00, 0x02, 0x28, 6),
        (0x23, 0x59, 0x59, 0x00, 0x02, 0x29, 7),
        (0x23, 0x59, 0x59, 0x01, 0x02, 0x28, 1),
        (0x23, 0x59, 0x59, 0x04, 0x04, 0x30, 2),
        (0x23, 0x59, 0x59, 0x20, 0x09, 0x30, 3),
        (0x19, 0x59, 0x59, 0x39, 0x11, 0x30, 4),
        (0x09, 0x09, 0x09, 0x99, 0x19, 0x39, 0),
        (0x3f, 0x7f, 0x7f, 0xff, 0x1f, 0x3f, 7),
    ]
    for h, m, s, y, mon, day, wd in cases:
        await b.enter()
        await b.wr(0x14, make_time(h, m, s))
        await b.wr(0x18, make_date(y, mon, day, wd))
        await b.leave()
        await b.wait(40)
        await b.rd(0x1c)
        await b.wait(20)
        await b.rd(0x14)
        await b.wait(20)
        await b.rd(0x18)
        await b.wait(8)

    # Hour commands and shifts, including pending writes and simultaneous bits.
    for command in (0x100, 0x200, 0x300, 0x100, 0x200):
        await b.wr(0, 2 | command)
        await b.wr(0x38, rng.choice((1, 0x0011, 0xfffe, 0x8001)))
        await b.wr(0x38, 0x5555)
        await b.wait(55)
        await b.rd(0x14)
        await b.rd(0x18)

    # Alarm masks, subsecond comparison, sticky flag, interrupt and W1C.
    for ssm in (0, 1, 2, 3, 7, 15):
        await b.wr(0, 2)
        await b.wait(5)
        await b.wr(0x28, 0x78000000)
        await b.wr(0x2c, (ssm << 16) | 3)
        await b.wr(0, 2 | 4 | 0x10)
        await b.wait(90)
        await b.wr(4, 1)
        await b.wait(30)
        await b.wr(0x28, 0)
    await b.wr(0, 2)
    await b.wait(8)
    await b.wr(0x28, (1 << 26) | (7 << 20) | (7 << 27))
    await b.wr(0x2c, 0)
    await b.wr(0, 2 | 4 | 0x10)
    await b.wait(70)

    # All wakeup clock selections, enable/disable delays and reloads.
    for selection in range(8):
        await b.wr(0, 2)
        await b.wait(8)
        await b.wr(0x30, (selection << 16) | (selection % 3))
        await b.wait(3)
        await b.wr(0, 2 | 8 | 0x20)
        await b.wr(0x30, 0x77777)
        await b.wait(100)
        await b.wr(4, 2)
        await b.wait(25)

    # Calibration activation delay and mask/insert points across windows.
    await b.wr(0, 2)
    await b.wr(0x20, (0x1ff << 3) | 4 | 2)
    await b.wr(0x20, (0x155 << 3) | 4 | 3)
    await b.wait(2400)
    await b.wr(0x20, (0x1ff << 3) | 4 | 1)
    await b.wait(2300)
    await b.wr(0x20, (0x1ff << 3) | 4)
    await b.wait(4300)
    await b.wr(0x20, 0)
    await b.wait(100)

    # Mixed bus traffic, read locks, protection transitions and commands.
    addrs = list(range(0, 0x40, 4)) + [0x40, 0xffc]
    for i in range(1800):
        if i % 250 == 0:
            await b.unlock()
        addr = rng.choice(addrs) | rng.randrange(4) | (rng.randrange(16) << 12)
        action = rng.randrange(10)
        if action < 3:
            await b.rd(addr)
        elif action < 6:
            data = rng.getrandbits(32)
            if (addr & 0xffc) == 0:
                data &= 0x337
            await b.wr(addr, data)
        elif action == 6:
            await b.cycle(addr, rng.getrandbits(32), 1, 0, 1)
        else:
            await b.cycle(addr)
