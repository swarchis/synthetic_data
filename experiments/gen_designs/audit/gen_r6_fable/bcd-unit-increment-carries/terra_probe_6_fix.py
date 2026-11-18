import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer
from random import Random


def time_word(sec, minute, hour):
    return sec | (minute << 7) | (hour << 14)


def date_word(day, month, year, weekday):
    return day | (month << 6) | (year << 11) | (weekday << 19)


def day_step(date):
    day = date & 63
    month = (date >> 6) & 31
    year = (date >> 11) & 255
    wd = (date >> 19) & 7

    wd = 1 if wd == 7 else (wd + 1) & 7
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
                year = (((year >> 4) + 1) & 15) << 4
            else:
                year = (year & 0xF0) | ((year + 1) & 15)  # AUDIT FIX: YU + 1 mod 16
        elif (month & 15) == 9:
            month = ((month ^ 16) & 16)
        else:
            month = (month & 16) | ((month + 1) & 15)  # AUDIT FIX: MOU + 1 mod 16
    elif (day & 15) == 9:
        day = (((day >> 4) + 1) & 3) << 4
    else:
        day = (day & 0x30) | ((day + 1) & 15)  # AUDIT FIX: DU + 1 mod 16
    return date_word(day, month, year, wd)


def hour_up(t, d):
    hour = (t >> 14) & 63
    if hour == 0x23:
        hour = 0
        d = day_step(d)
    elif (hour & 15) == 9:
        hour = (((hour >> 4) + 1) & 3) << 4
    else:
        hour = (hour & 0x30) | ((hour + 1) & 15)  # AUDIT FIX: HU + 1 mod 16
    return (t & 0x3fff) | (hour << 14), d


def hour_down(t):
    hour = (t >> 14) & 63
    if hour == 0:
        return t
    if (hour & 15) == 0:
        hour = ((((hour >> 4) - 1) & 3) << 4) | 9
    else:
        hour = (hour - 1) & 63
    return (t & 0x3fff) | (hour << 14)


def second_step(t, d):
    sec = t & 127
    minute = (t >> 7) & 127
    if sec == 0x59:
        sec = 0
        if minute == 0x59:
            minute = 0
            t = (t & ~0x3fff) | sec | (minute << 7)
            return hour_up(t, d)
        if (minute & 15) == 9:
            minute = (((minute >> 4) + 1) & 7) << 4
        else:
            minute = (minute & 0x70) | ((minute + 1) & 15)  # AUDIT FIX: MIU + 1 mod 16
    elif (sec & 15) == 9:
        sec = (((sec >> 4) + 1) & 7) << 4
    else:
        sec = (sec & 0x70) | ((sec + 1) & 15)  # AUDIT FIX: SU + 1 mod 16, no carry into ST
    return (t & ~0x3fff) | sec | (minute << 7), d


class Model:
    def __init__(self):
        self.s = {
            "ctrl": 0, "initf": 0, "initcount": 0,
            "key": 0, "tickdiv": 3, "presc": 0x0f07,
            "tdc": 0, "apc": 7, "ss": 15, "cph": 0,
            "time": 0, "date": 0x300041,
            "stime": 0, "sdate": 0x300041, "sss": 15,
            "tlk": 0, "dlk": 0, "sync": 0,
            "trim": 0, "act": 0, "calc": 0, "trimp": 0, "trimcount": 0,
            "almt": 0, "alms": 0, "almwf": 0, "almcount": 0,
            "almf": 0, "alarm": 0,
            "wkup": 0, "wkc": 0, "wkd": 0, "wkwf": 0, "wkcount": 0,
            "wkf": 0, "adj": 0, "adjp": 0, "hinc": 0, "hdec": 0,
            "apre": 0, "spre": 0,
        }

    def status(self):
        s = self.s
        return (
            s["almf"] | (s["wkf"] << 1) | (s["sync"] << 2)
            | (s["initf"] << 3) | (s["trimp"] << 4)
            | (s["adjp"] << 5) | (s["hinc"] << 6) | (s["hdec"] << 7)
            | (s["almwf"] << 8) | (s["wkwf"] << 9)
            | (s["tlk"] << 10) | (s["dlk"] << 11)
            | ((s["key"] == 2) << 12) | ((s["key"] == 1) << 13)
        )

    def read(self, addr):
        s = self.s
        a = addr & 0xffc
        byp = (s["ctrl"] >> 1) & 1
        values = {
            0x00: s["ctrl"],
            0x04: self.status(),
            0x08: 0,
            0x0c: s["tickdiv"],
            0x10: s["presc"],
            0x14: s["time"] if byp else s["stime"],
            0x18: s["date"] if byp else s["sdate"],
            0x1c: s["ss"] if byp else s["sss"],
            0x20: s["trim"],
            0x24: s["act"] | (s["calc"] << 16),
            0x28: s["almt"],
            0x2c: s["alms"],
            0x30: s["wkup"],
            0x34: s["wkc"] | (s["wkd"] << 20),
            0x38: s["adj"],
            0x3c: s["ss"] | (s["apc"] << 16) | (s["cph"] << 23)
                    | (s["tdc"] << 24),
        }
        return values.get(a, 0)

    def edge(self, sel, enable, write, addr, data):
        o = self.s
        n = o.copy()
        a = addr & 0xffc
        we = bool(sel and enable and write)
        re = bool(sel and enable and not write)
        unlocked = o["key"] == 2
        ctrl_write = we and a == 0 and unlocked
        init = o["ctrl"] & 1
        byp = (o["ctrl"] >> 1) & 1
        alme = (o["ctrl"] >> 2) & 1
        wken = (o["ctrl"] >> 3) & 1
        tick = o["tdc"] == o["tickdiv"]
        ap = o["presc"] & 127
        sp = (o["presc"] >> 8) & 0x7fff

        if we and a == 8:
            key = data & 0xffff
            if key == 0x3c96:
                n["key"] = 2 if o["key"] == 2 else 1
            elif key == 0xb14d:
                n["key"] = 2 if o["key"] in (1, 2) else 0
            else:
                n["key"] = 0

        if ctrl_write:
            new_wken = ((data >> 3) & 1) and (wken or o["wkwf"])
            n["ctrl"] = (data & 0x37) | (int(bool(new_wken)) << 3)

        div_write = we and a == 0x0c and unlocked and o["initf"]
        restart = div_write or (ctrl_write and not (data & 1) and init and o["initf"])
        if div_write:
            n["tickdiv"] = data & 255
        n["tdc"] = 0 if tick or restart else (o["tdc"] + 1) & 255

        if init == o["initf"]:
            n["initcount"] = 0
        elif tick:
            count = o["initcount"] + 1
            threshold = 2 if init else 4
            if count == threshold:
                n["initf"] = init
                n["initcount"] = 0
            else:
                n["initcount"] = count

        if we and a == 0x10 and unlocked and o["initf"]:
            n["presc"] = data & 0x7fff7f
        if we and a == 0x14 and unlocked and o["initf"]:
            n["time"] = data & 0xfffff
        if we and a == 0x18 and unlocked and o["initf"]:
            n["date"] = data & 0x3fffff

        wsel = o["act"] & 3
        length = 4096 if wsel == 0 else (2048 if wsel == 1 else 1024)
        if tick:
            n["calc"] = (o["calc"] + 1) % length

        msk = (o["act"] >> 3) & 511
        masked = False
        for k in range(9):
            if (wsel == 1 and k == 0) or (wsel >= 2 and k < 2):
                continue
            bits = 12 - k
            if (msk >> k) & 1 and (o["calc"] & ((1 << bits) - 1)) == (1 << (bits - 1)):
                masked = True
        insert = bool((o["act"] & 4) and ap >= 3 and (o["calc"] & 7) == 0)
        pulses = 0
        if tick and not o["initf"]:
            pulses = 1 - int(masked) + int(insert)

        apre = False
        apc = o["apc"]
        for unused in range(pulses):
            if apc == 0:
                apre = True
                apc = ap
            else:
                apc -= 1
        n["apc"] = apc
        spre = bool(apre and o["ss"] == 0)
        n["apre"] = int(apre)
        n["spre"] = int(spre)

        if apre:
            n["ss"] = sp if o["ss"] == 0 else o["ss"] - 1
            if o["adjp"]:
                n["ss"] = (n["ss"] + (o["adj"] >> 1)) & 0xffff
                n["adjp"] = 0

        if o["initf"] and not n["initf"]:
            n["apc"] = ap
            n["ss"] = sp

        t, d = n["time"], n["date"]
        if spre:
            t, d = second_step(t, d)
        if apre and o["adjp"] and (o["adj"] & 1):
            t, d = second_step(t, d)
        if spre:
            if o["hinc"] and not o["hdec"]:
                t, d = hour_up(t, d)
            elif o["hdec"] and not o["hinc"]:
                t = hour_down(t)
            n["hinc"] = 0
            n["hdec"] = 0
        n["time"], n["date"] = t, d

        trim_write = we and a == 0x20 and unlocked
        if trim_write:
            n["trim"] = data & 0xfff
        if o["initf"]:
            n["act"] = n["trim"]
            n["trimp"] = 0
            n["trimcount"] = 0
        else:
            if o["trimp"] and apre:
                if o["trimcount"] == 2:
                    n["act"] = n["trim"]
                    n["trimp"] = 0
                    n["trimcount"] = 0
                else:
                    n["trimcount"] = o["trimcount"] + 1
            if trim_write and not o["trimp"]:
                n["trimp"] = 1
                n["trimcount"] = 0

        if o["initf"]:
            n["adjp"] = 0
            n["hinc"] = 0
            n["hdec"] = 0
        else:
            if we and a == 0x38 and unlocked and not o["adjp"]:
                n["adj"] = data & 0xffff
                n["adjp"] = 1
            if ctrl_write:
                if data & 0x100:
                    n["hinc"] = 1
                if data & 0x200:
                    n["hdec"] = 1

        copy = bool(tick and not o["initf"] and o["cph"])
        if o["initf"]:
            n["cph"] = 0
        elif tick:
            n["cph"] = 1 - o["cph"]
        if copy:
            n["sss"] = o["ss"]
            if not o["tlk"] and not (re and a == 0x1c):
                n["stime"] = o["time"]
            if not o["dlk"] and not (re and a in (0x14, 0x1c)):
                n["sdate"] = o["date"]

        if re and a == 0x1c:
            n["tlk"] = 1
            n["dlk"] = 1
        elif re and a == 0x14:
            n["dlk"] = 1
        elif re and a == 0x18:
            n["tlk"] = 0
            n["dlk"] = 0

        if o["initf"] or byp or o["adjp"]:
            n["sync"] = 0
        elif copy:
            n["sync"] = 1
        elif we and a == 4 and (data & 4):
            n["sync"] = 0

        if alme or o["initf"]:
            n["almwf"] = 0
            n["almcount"] = 0
        elif not o["almwf"] and tick:
            if o["almcount"] == 1:
                n["almwf"] = 1
                n["almcount"] = 0
            else:
                n["almcount"] = o["almcount"] + 1

        if we and unlocked and (o["initf"] or (not alme and o["almwf"])):
            if a == 0x28:
                n["almt"] = data & 0x7fffffff
            elif a == 0x2c:
                n["alms"] = data & 0xf7fff

        if we and a == 0x30 and unlocked and not wken and o["wkwf"]:
            n["wkup"] = data & 0x7ffff

        if o["wkwf"] != wken:
            n["wkcount"] = 0
        elif tick:
            if o["wkcount"] == 1:
                n["wkwf"] = 1 - wken
                n["wkcount"] = 0
            else:
                n["wkcount"] = o["wkcount"] + 1

        wksel = (o["wkup"] >> 16) & 7
        load = (o["wkup"] & 0xffff) + (65536 if wksel in (5, 7) else 0)
        expiry = False
        if not wken:
            n["wkd"] = 0
            n["wkc"] = load
        else:
            if tick:
                n["wkd"] = (o["wkd"] + 1) & 15
            if wksel < 4:
                divmask = (1 << (wksel + 1)) - 1
                wake_event = tick and (o["wkd"] & divmask) == divmask
            else:
                wake_event = bool(o["spre"])
            if wake_event:
                if o["wkc"] == 0:
                    expiry = True
                    n["wkc"] = load
                else:
                    n["wkc"] = o["wkc"] - 1

        if we and a == 4 and (data & 2):
            n["wkf"] = 0
        if expiry:
            n["wkf"] = 1

        almt = o["almt"]
        alms = o["alms"]
        ssm = (alms >> 16) & 15
        sample = alme and (o["apre"] if ssm else o["spre"])
        match = False
        if sample:
            sec = o["time"] & 127
            minute = (o["time"] >> 7) & 127
            hour = (o["time"] >> 14) & 63
            day = o["date"] & 63
            wd = (o["date"] >> 19) & 7
            aday = (almt >> 20) & 63
            daymatch = ((wd == (aday & 7)) if (almt & (1 << 26))
                        else (day == aday))
            submask = (1 << ssm) - 1 if ssm else 0
            match = (
                ((almt & (1 << 27)) or sec == (almt & 127))
                and ((almt & (1 << 28)) or minute == ((almt >> 7) & 127))
                and ((almt & (1 << 29)) or hour == ((almt >> 14) & 63))
                and ((almt & (1 << 30)) or daymatch)
                and ((o["ss"] & submask) == (alms & submask))
            )
        n["alarm"] = int(bool(match))
        if we and a == 4 and (data & 1):
            n["almf"] = 0
        if match:
            n["almf"] = 1

        self.s = n


class Bench:
    def __init__(self, dut):
        self.dut = dut
        self.model = Model()
        self.count = 0
        self.release = True

    async def cycle(self, addr=0, data=0, sel=0, enable=0, write=0):
        dut = self.dut
        await FallingEdge(dut.PCLK)
        if self.release:
            dut.PRESETn.value = 1
            self.release = False
        dut.PADDR.value = addr & 0xffffffff
        dut.PWDATA.value = data & 0xffffffff
        dut.PSEL.value = sel
        dut.PENABLE.value = enable
        dut.PWRITE.value = write
        await Timer(1, unit="ns")
        expected = self.model.read(addr)
        actual = int(dut.PRDATA.value)
        assert actual == expected, (
            f"cycle {self.count} read {addr:08x}: got {actual:08x}, expected {expected:08x}"
        )
        assert int(dut.PREADY.value) == 1
        self.model.edge(sel, enable, write, addr, data)
        await RisingEdge(dut.PCLK)
        await ReadOnly()
        s = self.model.s
        irq = ((s["almf"] and (s["ctrl"] & 0x10))
               or (s["wkf"] and (s["ctrl"] & 0x20)))
        assert int(dut.PREADY.value) == 1
        assert int(dut.apre_o.value) == s["apre"], f"apre cycle {self.count}"
        assert int(dut.spre_o.value) == s["spre"], f"spre cycle {self.count}"
        assert int(dut.alarm_o.value) == s["alarm"], f"alarm cycle {self.count}"
        assert int(dut.wkup_o.value) == s["wkf"], f"wkup cycle {self.count}"
        assert int(dut.IRQ.value) == int(bool(irq)), f"IRQ cycle {self.count}"
        self.count += 1

    async def wr(self, addr, data):
        await self.cycle(addr, data, 1, 1, 1)

    async def rd(self, addr):
        await self.cycle(addr, 0, 1, 1, 0)

    async def idle(self, count):
        for i in range(count):
            await self.cycle((i % 16) * 4)

    async def unlock(self):
        await self.wr(8, 0x3c96)
        await self.wr(8, 0xb14d)

    async def enter(self, ctrl=2):
        await self.wr(0, ctrl | 1)
        for i in range(1100):
            if self.model.s["initf"]:
                return
            await self.cycle((i % 16) * 4)
        assert False, "initialization entry timed out"

    async def leave(self, ctrl=2):
        await self.wr(0, ctrl & ~1)
        for i in range(1100):
            if not self.model.s["initf"]:
                return
            await self.cycle((i % 16) * 4)
        assert False, "initialization exit timed out"


@cocotb.test()
async def rtc_exercise(dut):
    cocotb.start_soon(Clock(dut.PCLK, 10, unit="ns").start())
    dut.PRESETn.value = 0
    dut.PSEL.value = 0
    dut.PENABLE.value = 0
    dut.PWRITE.value = 0
    dut.PADDR.value = 0
    dut.PWDATA.value = 0
    await ClockCycles(dut.PCLK, 3)
    b = Bench(dut)
    rng = Random(0x59c031)

    # Reset state, write protection, ignored setup cycles, and address aliases.
    await b.cycle(0x3c)
    for addr in range(0, 0x50, 4):
        await b.cycle(addr)
    for addr in (0, 0x0c, 0x10, 0x14, 0x18, 0x20, 0x28, 0x2c, 0x30, 0x38):
        await b.wr(addr, 0xffffffff)
    await b.wr(8, 0xb14d)
    await b.wr(8, 0xabcd3c96)
    await b.wr(8, 0x12343c96)
    await b.wr(8, 0)
    await b.unlock()
    await b.wr(0x1000, 0xc0)
    await b.cycle(0x1003, 0xffffffff, 1, 0, 1)
    await b.cycle(0x40, 0xffffffff, 1, 1, 1)
    await b.idle(30)

    # Program the clock in initialization mode. Fast ticking makes event
    # coincidences, flag priorities, and shadow locks easy to exercise.
    await b.enter()
    await b.wr(0x0c, 0)
    await b.wr(0x10, 0x00000300)
    await b.wr(0x14, time_word(0x58, 0x59, 0x23))
    await b.wr(0x18, date_word(0x28, 2, 0x24, 7))
    await b.wr(0x28, 0x78000000)
    await b.wr(0x2c, 0)
    await b.wr(0x20, 0)
    await b.leave()
    await b.idle(50)

    # Lock/unlock shadows while the live calendar and subseconds run.
    for addr in (0x1c, 0x14, 0x18, 0x14, 0x1c, 0x18):
        await b.rd(addr)
        await b.idle(8)
    await b.wr(0, 0)
    await b.rd(0x1c)
    await b.idle(24)
    await b.rd(0x18)
    await b.idle(24)
    await b.wr(4, 7)

    # Alarm and wakeup, including repeated set/clear coincidences.
    await b.wr(0x30, 0)
    await b.wr(0, 0x3e)
    for i in range(240):
        if i % 11 == 0:
            await b.wr(4, 7)
        else:
            await b.cycle((i % 16) * 4)
    await b.wr(0, 2)
    await b.idle(8)

    for sel in range(8):
        await b.wr(0x30, (sel << 16) | (sel % 3))
        await b.wr(4, 7)
        await b.wr(0, 0x2a)
        await b.idle(80)
        await b.wr(0, 2)
        await b.idle(8)

    # Vary calendar edge cases, including non-BCD values. The model applies
    # the specified field operations rather than assuming valid dates.
    cases = [
        (0x59, 0x59, 0x23, 0x31, 0x12, 0x99, 7),
        (0x59, 0x59, 0x23, 0x28, 0x02, 0x23, 6),
        (0x59, 0x59, 0x23, 0x29, 0x02, 0x24, 7),
        (0x59, 0x59, 0x23, 0x30, 0x04, 0x00, 0),
        (0x59, 0x59, 0x23, 0x31, 0x11, 0x12, 5),
        (0x19, 0x29, 0x19, 0x19, 0x09, 0x19, 3),
        (0x79, 0x79, 0x39, 0x39, 0x19, 0xf9, 7),
        (0x5f, 0x7f, 0x3f, 0x3f, 0x1f, 0xff, 0),
    ]
    for sec, minute, hour, day, month, year, wd in cases:
        await b.enter()
        await b.wr(0x10, 0)
        await b.wr(0x14, time_word(sec, minute, hour))
        await b.wr(0x18, date_word(day, month, year, wd))
        await b.leave()
        await b.idle(12)
        await b.wr(0, 0x102)
        await b.idle(5)
        await b.wr(0, 0x202)
        await b.idle(5)
        await b.wr(0, 0x302)
        await b.idle(5)
        await b.wr(0x38, 1)
        await b.idle(10)

    # Exercise calibration masks and insertion through complete windows.
    await b.enter()
    await b.wr(0x10, 0x00000703)
    await b.wr(0x20, (0x1ff << 3) | 4 | 2)
    await b.leave()
    for i in range(2300):
        if i == 1050:
            await b.wr(0x20, (0x155 << 3) | 4 | 1)
        elif i == 1051:
            await b.wr(0x20, (0x0aa << 3) | 3)
        else:
            await b.cycle((i % 16) * 4)

    # Mixed traffic: reads, non-access cycles, protected writes, shifts,
    # alarm settings, commands and flag clearing.
    addresses = [0, 4, 8, 0x0c, 0x10, 0x14, 0x18, 0x1c,
                 0x20, 0x24, 0x28, 0x2c, 0x30, 0x34, 0x38, 0x3c]
    for i in range(5000):
        r = rng.randrange(100)
        if r < 35:
            addr = rng.choice(addresses)
            await b.cycle(addr | rng.randrange(4) | (rng.randrange(16) << 12))
        elif r < 46:
            await b.rd(rng.choice([0x14, 0x18, 0x1c, 4, 0x34, 0x3c]))
        elif r < 57:
            await b.wr(4, rng.randrange(8))
        elif r < 66:
            await b.wr(0x38, rng.randrange(0x10000))
        elif r < 76:
            await b.wr(0, rng.choice([0, 2, 6, 0x12, 0x22, 0x32,
                                     0x102, 0x202, 0x302, 0x3e]))
        elif r < 81:
            await b.wr(0x20, rng.randrange(0x1000))
        elif r < 86:
            await b.wr(0x28, rng.getrandbits(32))
        elif r < 90:
            await b.wr(0x2c, rng.getrandbits(32))
        elif r < 94:
            await b.wr(0x30, rng.randrange(0x80000))
        elif r < 97:
            await b.cycle(rng.choice(addresses), rng.getrandbits(32), 1, 0, 1)
        else:
            await b.cycle(0x100 + 4 * rng.randrange(100), rng.getrandbits(32),
                          1, 1, rng.randrange(2))

    # End with explicit key transitions and attempts to write while locked.
    await b.wr(8, 0x1234)
    await b.wr(0, 0xffffffff)
    await b.wr(0x20, 0xfff)
    await b.wr(8, 0x3c96)
    await b.wr(8, 0)
    await b.unlock()
    await b.idle(40)
